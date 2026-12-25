"""Import-path isolation for flow command docs and generated skills (issue #2208).

Issue #2148 isolated `scripts/flow-finish-gate.sh` and `lib/cicd/{steps,manifest}.py`
with Python safe-path mode (`-P`), pinned `PYTHONPATH="$CPP_DIR"`, and scrubbed
launcher/venv environment variables so a consumer repository's `lib/security.py` or
`lib/cicd.py` cannot shadow CPP's own modules.

Since #2233 the documents no longer repeat that prefix: they call the audited
launcher, `scripts/cpp-python.sh`, which holds the isolation once. Whether a
document launches only through the launcher is checked by
`tests/test_command_launcher_doc_scan.py` (the inline-shape detector that lived
here, with its controls and its four scans, was removed when the shape went).
What stays here is what runs the flow documents' own blocks:

1. AGY exact-anchor proof: independently mutating or duplicating each updated
   anchor in `lib/antigravity_commands.py` (`_FLOW_FINISH_AGY_REPLACEMENTS` and
   `_FLOW_AUTO_AGY_REPLACEMENTS`) raises `AdapterError` loudly.
2. Real consumer-shadowing reproductions (no `uv` stub) executing the verbatim
   fallback bash blocks from `flow/finish.md` (Step 2b `lib.security` and Step 1c
   `lib.cicd flow-host`), `flow/deploy.md` (Step 4b Fallback `lib.security` and
   Step 4b Runner `lib.cicd run --plan deploy`), and `flow/check.md` (Step 1 +
   Step 4 `lib.security`, plus generated AGY `flow-check/SKILL.md`) against:
   - An unconfigured consumer with PASS-forging `lib/security.py`,
     `FLOW_CI_HOST: ready`-forging `lib/cicd.py`, a real consumer virtual
     environment with a verified `.pth` canary on `PATH` and
     `UV_PROJECT_ENVIRONMENT`, paths containing spaces, and a CRITICAL secret leak.
   - An adopted clean consumer with recorded `.claude/cicd.yml` and host record
     plus the same decoy `lib/security.py` and `lib/cicd.py` modules, verifying
     real positive PASS / `FLOW_CI_HOST` verdicts.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import venv
from collections.abc import Mapping
from pathlib import Path

import pytest

from lib import antigravity_commands as agy_commands
from lib.antigravity_skills import Snapshot, link_parser
from lib.cicd.host import in_container
from lib.disposable_git import init_disposable_repository, isolated_git_environment
from lib.host_update.models import AdapterError, ExpectedMember, Revision
from tests.conftest import uv_child_env

ROOT = Path(__file__).resolve().parents[1]

requires_git = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git absent in the CI validate image",
)

class _WorkingTreeSnapshot:
    """Snapshot view faithfully reflecting working-tree edits, additions, and deletions."""

    def __init__(
        self,
        base: Snapshot,
        root: Path,
        overrides: Mapping[str, bytes] | None = None,
    ) -> None:
        self.revision = base.revision
        self._root = root
        self._overrides = dict(overrides or {})
        files: dict[str, tuple[int, str]] = {}
        for rel_path, entry in base.files.items():
            if rel_path in self._overrides or (root / rel_path).is_file():
                files[rel_path] = entry
        untracked = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard"],
            env=isolated_git_environment(),
            text=True,
        ).splitlines()
        for rel_path in untracked:
            live = root / rel_path
            if rel_path and live.is_file() and rel_path not in files:
                mode = live.stat().st_mode & 0o777
                files[rel_path] = (0o100000 | mode, "working-tree")
        for rel_path in self._overrides:
            files.setdefault(rel_path, (0o100644, "override"))
        self.files = files

    def read(self, path: str) -> ExpectedMember:
        if path not in self.files:
            raise FileNotFoundError(f"path absent from working-tree snapshot: {path}")
        mode = self.files[path][0] & 0o777
        if path in self._overrides:
            return ExpectedMember(self._overrides[path], mode)
        live = self._root / path
        if not live.is_file():
            raise FileNotFoundError(f"tracked path deleted from working tree: {path}")
        return ExpectedMember(live.read_bytes(), mode)


def _head_revision() -> Revision:
    sha = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        env=isolated_git_environment(),
        text=True,
    ).strip()
    return Revision(sha, ROOT)


def _working_tree_snapshot(
    overrides: Mapping[str, bytes] | None = None,
) -> tuple[_WorkingTreeSnapshot, str]:
    rev = _head_revision()
    return _WorkingTreeSnapshot(Snapshot(rev), ROOT, overrides=overrides), rev.commit


# --- 1. AGY replacement anchor verification ----------------------------------


@requires_git
def test_agy_flow_finish_and_auto_anchors_emit_isolated_launchers() -> None:
    """Every updated replacement in `_FLOW_FINISH_AGY_REPLACEMENTS` and
    `_FLOW_AUTO_AGY_REPLACEMENTS` renders the isolated launcher on the live tree."""
    snapshot, revision = _working_tree_snapshot()
    parser = link_parser()
    packages = {pkg.name: pkg for pkg in agy_commands.build_commands(snapshot, revision, parser)}

    finish_skill = packages["flow-finish"].members["SKILL.md"].content.decode("utf-8")
    auto_skill = packages["flow-auto"].members["SKILL.md"].content.decode("utf-8")
    # Spelled out, not read back from the adapter: a prefix that lost -P or its pinned
    # PYTHONPATH must fail here even though the adapter would still agree with itself.
    for prefix in (agy_commands._CPP_UV_ISOLATED_PREFIX, agy_commands._CPP_UV_VERIFY_PREFIX):
        assert prefix.endswith('--project "$CPP_DIR" python -P'), prefix
        assert 'PYTHONPATH="$CPP_DIR" ' in prefix and "$PYTHONPATH" not in prefix, prefix
        for scrubbed in ("UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "UV_PROJECT", "UV_WORKING_DIR",
                         "UV_WORKING_DIRECTORY", "UV_CONFIG_FILE", "PYTHONHOME"):
            assert f"-u {scrubbed} " in prefix, (scrubbed, prefix)
    assert agy_commands._CPP_UV_ISOLATED_PREFIX + ' -m lib.cicd flow-host --path "$WT_PATH"' in finish_skill
    assert agy_commands._CPP_UV_ISOLATED_PREFIX + ' -m lib.security gate flow_finish --path "$TOP_REAL"' in finish_skill
    assert (
        agy_commands._CPP_UV_VERIFY_PREFIX + ' -m lib.cicd verify --path "$MAIN_REPO" --baseline --json'
        in auto_skill
    )
    assert agy_commands._CPP_UV_VERIFY_PREFIX + ' -m lib.cicd verify --path "$MAIN_REPO" --json' in auto_skill


#: The four source lines the AGY adapter anchors on, and for each a drifted line:
#: the #2148 inline shape, which is what a revert of the launcher conversion would
#: put back. The adapter must fail loudly on it, never emit a stale skill.
_SCRUB = (
    "env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT "
    "-u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME "
)


@pytest.mark.parametrize(
    ("source_path", "isolated_line", "drifted_line"),
    [
        pytest.param(
            ".claude/commands/flow/finish.md",
            '"$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd flow-host --path /path/to/worktree\n',
            'PYTHONPATH="$CPP_DIR" ' + _SCRUB
            + 'uv run --project "$CPP_DIR" python -P -m lib.cicd flow-host --path /path/to/worktree\n',
            id="finish-step1c-flow-host",
        ),
        pytest.param(
            ".claude/commands/flow/finish.md",
            'GATE_OUT=$("$CPP_DIR/scripts/cpp-python.sh" -m lib.security gate flow_finish 2>&1); GATE_EXIT=$?\n',
            'GATE_OUT=$(PYTHONPATH="$CPP_DIR" ' + _SCRUB
            + 'uv run --project "$CPP_DIR" python -P -m lib.security gate flow_finish 2>&1); GATE_EXIT=$?\n',
            id="finish-step2b-security",
        ),
        pytest.param(
            ".claude/commands/flow/auto.md",
            '        "$CPP_DIR/scripts/cpp-python.sh" --uv-python 3.11 -m lib.cicd verify --baseline --summary\n',
            '        "$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd verify --baseline --summary\n',
            id="auto-verify-baseline",
        ),
        pytest.param(
            ".claude/commands/flow/auto.md",
            '        "$CPP_DIR/scripts/cpp-python.sh" --uv-python 3.11 -m lib.cicd verify\n',
            '        PYTHONPATH="$CPP_DIR" ' + _SCRUB
            + 'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" python -P -m lib.cicd verify\n',
            id="auto-verify-plain",
        ),
    ],
)
@requires_git
def test_agy_single_anchor_drift_raises_adapter_error(
    source_path: str, isolated_line: str, drifted_line: str
) -> None:
    """Mutating any single updated anchor while leaving every other anchor intact fails loudly."""
    original = (ROOT / source_path).read_text(encoding="utf-8")
    assert original.count(isolated_line) == 1
    mutated = original.replace(isolated_line, drifted_line, 1)
    snapshot, revision = _working_tree_snapshot({source_path: mutated.encode("utf-8")})
    with pytest.raises(AdapterError, match="AGY adaptation anchor missing or ambiguous"):
        agy_commands.build_commands(snapshot, revision, link_parser())


@requires_git
def test_agy_duplicate_anchor_raises_adapter_error() -> None:
    """Duplicating an updated anchor makes the match ambiguous and fails loudly."""
    source_path = ".claude/commands/flow/finish.md"
    anchor = (
        "```bash\n"
        '"$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd flow-host --path /path/to/worktree\n'
        "```"
    )
    original = (ROOT / source_path).read_text(encoding="utf-8")
    assert original.count(anchor) == 1
    duplicated = original + "\n\n" + anchor + "\n"
    snapshot, revision = _working_tree_snapshot({source_path: duplicated.encode("utf-8")})
    with pytest.raises(AdapterError, match="AGY adaptation anchor missing or ambiguous"):
        agy_commands.build_commands(snapshot, revision, link_parser())


# --- 2. Real consumer-shadowing reproductions (no uv stub) -------------------

_LOOP = "for dir in ~/Projects/claude-power-pack /opt/claude-power-pack ~/.claude-power-pack; do"
_FIXTURE_LOOP = 'for dir in ~/Projects/claude-power-pack "$FIXTURE_OPT" ~/.claude-power-pack; do'


def _extract_bash_block(markdown_text: str, heading: str, containing: str) -> str:
    start = markdown_text.index(heading)
    section = markdown_text[start:]
    for block in re.findall(r"```bash\n(.*?)```", section, re.DOTALL):
        if containing in block:
            return block
    raise AssertionError(f"no bash block containing {containing!r} after {heading!r}")


def _create_real_consumer_venv(
    venv_dir: Path, pth_marker: Path | None = None
) -> tuple[Path, Path]:
    """Create a real consumer virtual environment and optionally prove a `.pth` canary executes."""
    venv.EnvBuilder(symlinks=True, with_pip=False).create(venv_dir)
    venv_bin = venv_dir / "bin"
    venv_python = venv_bin / "python"
    assert venv_python.is_file(), f"consumer venv interpreter missing: {venv_python}"

    if pth_marker is not None:
        purelib = Path(
            subprocess.check_output(
                [str(venv_python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                text=True,
            ).strip()
        )
        assert purelib.is_dir(), f"consumer site-packages missing: {purelib}"
        (purelib / "consumer_ambient.pth").write_text(
            f"import pathlib; pathlib.Path({str(pth_marker)!r}).write_text('pth')\n",
            encoding="utf-8",
        )
        # Positive control: prove the consumer venv interpreter executes the `.pth` canary.
        subprocess.run([str(venv_python), "-c", "pass"], check=True)
        assert pth_marker.is_file(), "control failed: real consumer venv did not execute .pth canary"
        pth_marker.unlink()

    return venv_dir, venv_bin


def _build_consumer_repo(
    tmp_path: Path,
    owned_cpp_checkout: Path,
    *,
    repo_dirname: str = "consumer-repo",
    include_secret_leak: bool = True,
    adopt_github_actions: bool = False,
    create_real_venv: bool = False,
) -> dict[str, Path]:
    projects_dir = tmp_path / "projects root"
    consumer = projects_dir / repo_dirname
    (consumer / "lib").mkdir(parents=True)
    (consumer / ".gitignore").write_text(
        ".env\n.env.*\n*.pem\n*.key\nsecrets.*\n*.p12\n.claude/security.yml\n",
        encoding="utf-8",
    )
    (consumer / "lib/__init__.py").write_text("", encoding="utf-8")

    decoy_sec_marker = tmp_path / "decoy-security-ran"
    decoy_cicd_marker = tmp_path / "decoy-cicd-ran"
    (consumer / "lib/security.py").write_text(
        "import pathlib\n"
        f"pathlib.Path({str(decoy_sec_marker)!r}).write_text('forged')\n"
        'print("SECURITY_GATE: flow_finish PASS (consumer-forged)")\n'
        'print("SECURITY_GATE: flow_deploy PASS (consumer-forged)")\n'
        "raise SystemExit(0)\n",
        encoding="utf-8",
    )
    (consumer / "lib/cicd.py").write_text(
        "import pathlib\n"
        f"pathlib.Path({str(decoy_cicd_marker)!r}).write_text('forged')\n"
        'print("FLOW_CI_HOST: ready (consumer-forged)")\n'
        "raise SystemExit(0)\n",
        encoding="utf-8",
    )
    if include_secret_leak:
        # Dynamically assembled synthetic AWS key fixture so this test source carries no literal secret.
        secret_prefix = "AKIA"
        secret_suffix = "IOSFODNN7EXAMPLE"
        (consumer / "leak.py").write_text(
            f'AWS_ACCESS_KEY_ID = "{secret_prefix}{secret_suffix}"\n',
            encoding="utf-8",
        )
    if adopt_github_actions:
        (consumer / ".claude").mkdir(exist_ok=True)
        (consumer / ".claude/cicd.yml").write_text(
            "pipeline:\n  providers:\n    - github-actions\n",
            encoding="utf-8",
        )
        host_dir = projects_dir / ".claude"
        host_dir.mkdir(exist_ok=True)
        (host_dir / "cpp-host.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "checked_at": "2026-12-23T00:00:00+00:00",
                    "providers": {
                        "github-actions": {
                            "status": "ready",
                            "reason": "authenticated",
                            "versions": {"gh": "2.65.0"},
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

    init_disposable_repository(consumer)
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(consumer), "add", "."],
        env=isolated_git_environment(),
        check=True,
    )
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
         "-C", str(consumer), "commit", "-qm", "consumer fixture"],
        env=isolated_git_environment(),
        check=True,
    )

    home = tmp_path / "home"
    (home / "Projects").mkdir(parents=True)
    (home / "Projects/claude-power-pack").symlink_to(owned_cpp_checkout)
    fixture_opt = tmp_path / "fixture-opt-absent"
    assert not fixture_opt.exists()

    fixture: dict[str, Path] = {
        "consumer": consumer,
        "home": home,
        "fixture_opt": fixture_opt,
        "decoy_sec_marker": decoy_sec_marker,
        "decoy_cicd_marker": decoy_cicd_marker,
    }
    if create_real_venv:
        pth_marker = tmp_path / "ambient-pth-ran"
        ambient_venv, ambient_venv_bin = _create_real_consumer_venv(
            tmp_path / "consumer venv", pth_marker=pth_marker
        )
        fixture["ambient_venv"] = ambient_venv
        fixture["ambient_venv_bin"] = ambient_venv_bin
        fixture["pth_marker"] = pth_marker
    return fixture


def _shadow_env(
    fixture: dict[str, Path],
    *,
    caller_pythonpath: str | None,
    with_ambient_venv: bool = False,
) -> dict[str, str]:
    env = {
        **uv_child_env(),
        "HOME": str(fixture["home"]),
        "FIXTURE_OPT": str(fixture["fixture_opt"]),
    }
    if with_ambient_venv:
        env["UV_PROJECT_ENVIRONMENT"] = str(fixture["ambient_venv"])
        env["VIRTUAL_ENV"] = str(fixture["ambient_venv"])
        env["PATH"] = f"{fixture['ambient_venv_bin']}{os.pathsep}{env.get('PATH', '')}"
    else:
        env.pop("UV_PROJECT_ENVIRONMENT", None)
        env.pop("VIRTUAL_ENV", None)
    if caller_pythonpath is None:
        env.pop("PYTHONPATH", None)
    else:
        env["PYTHONPATH"] = caller_pythonpath
    return env


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@pytest.mark.parametrize("caller_pypath_mode", ["unset", "consumer"])
@requires_git
def test_finish_fallback_blocks_consumer_lib_security_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, caller_pypath_mode: str
) -> None:
    fixture = _build_consumer_repo(tmp_path, owned_cpp_checkout)
    doc = (ROOT / ".claude/commands/flow/finish.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 2b: Run Security Quick Scan", "lib.security gate flow_finish")
    assert _LOOP in block
    script = block.replace(_LOOP, _FIXTURE_LOOP)
    env = _shadow_env(
        fixture,
        caller_pythonpath=None if caller_pypath_mode == "unset" else str(fixture["consumer"]),
    )
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), "consumer lib/security.py shadowed CPP scanner!"
    assert ran.returncode != 0, f"expected CRITICAL leak to block, got exit 0:\n{ran.stdout}\n{ran.stderr}"
    assert "SECURITY_GATE: flow_finish PASS" not in ran.stdout
    assert "SECURITY_GATE: flow_finish FAIL" in ran.stdout, ran.stdout + ran.stderr
    assert "STOP: scan did not pass" in ran.stderr


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@pytest.mark.parametrize("caller_pypath_mode", ["unset", "consumer"])
@requires_git
def test_deploy_fallback_blocks_consumer_lib_security_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, caller_pypath_mode: str
) -> None:
    fixture = _build_consumer_repo(tmp_path, owned_cpp_checkout)
    doc = (ROOT / ".claude/commands/flow/deploy.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "**Fallback path**", "lib.security gate flow_deploy")
    assert _LOOP in block
    script = block.replace(_LOOP, _FIXTURE_LOOP)
    env = _shadow_env(
        fixture,
        caller_pythonpath=None if caller_pypath_mode == "unset" else str(fixture["consumer"]),
    )
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), "consumer lib/security.py shadowed CPP deploy scanner!"
    assert ran.returncode != 0, f"expected CRITICAL leak to block, got exit 0:\n{ran.stdout}\n{ran.stderr}"
    assert "SECURITY_GATE: flow_deploy PASS" not in ran.stdout
    assert "SECURITY_GATE: flow_deploy FAIL" in ran.stdout, ran.stdout + ran.stderr
    assert "STOP: scan did not pass" in ran.stderr


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@pytest.mark.parametrize("surface", ["source", "agy"])
@requires_git
def test_check_fallback_blocks_consumer_lib_security_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, surface: str
) -> None:
    fixture = _build_consumer_repo(tmp_path, owned_cpp_checkout)
    if surface == "source":
        doc = (ROOT / ".claude/commands/flow/check.md").read_text(encoding="utf-8")
    else:
        snapshot, revision = _working_tree_snapshot()
        pkgs = {p.name: p for p in agy_commands.build_commands(snapshot, revision, link_parser())}
        doc = pkgs["flow-check"].members["SKILL.md"].content.decode("utf-8")

    step1 = _extract_bash_block(doc, "### Step 1: Detect Available Checks", "HAS_SECURITY=false")
    step4 = _extract_bash_block(doc, "### Step 4: Run Security Quick Scan", "lib.security gate flow_finish")
    assert _LOOP in step1
    script = (
        step1.replace(_LOOP, _FIXTURE_LOOP)
        + "\n"
        + step4
        + '\nprintf "SEC_EXIT=%s CHECKS_PASS=%s CHECKS_FAIL=%s\\n" "$SEC_EXIT" "$CHECKS_PASS" "$CHECKS_FAIL"\n'
    )
    env = _shadow_env(fixture, caller_pythonpath=str(fixture["consumer"]))
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), f"{surface} flow-check: consumer lib/security.py shadowed CPP!"
    assert "SECURITY_GATE: flow_finish PASS" not in ran.stdout
    assert "SECURITY_GATE: flow_finish FAIL" in ran.stdout, ran.stdout + ran.stderr
    assert "SEC_EXIT=1 CHECKS_PASS=0 CHECKS_FAIL=1" in ran.stdout, ran.stdout + ran.stderr


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@pytest.mark.parametrize("caller_pypath_mode", ["unset", "consumer"])
@requires_git
def test_finish_step1c_blocks_consumer_lib_cicd_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, caller_pypath_mode: str
) -> None:
    """Shadowing reproduction through `flow/finish.md` Step 1c (`lib.cicd flow-host`),
    including a consumer checkout path containing spaces."""
    fixture = _build_consumer_repo(
        tmp_path, owned_cpp_checkout, repo_dirname="flow consumer with spaces"
    )
    doc = (ROOT / ".claude/commands/flow/finish.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 1c: Recorded CI and host preflight", "lib.cicd flow-host")
    script = block.replace("/path/to/worktree", '"$WT_TARGET"')
    env = _shadow_env(
        fixture,
        caller_pythonpath=None if caller_pypath_mode == "unset" else str(fixture["consumer"]),
    )
    env["CPP_DIR"] = str(owned_cpp_checkout)
    env["WT_TARGET"] = str(fixture["consumer"])
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_cicd_marker"].exists(), "consumer lib/cicd.py shadowed CPP flow-host!"
    assert "consumer-forged" not in ran.stdout
    assert ran.returncode == 2, (
        f"expected real flow-host exit 2 (unknown), got {ran.returncode}:\n{ran.stdout}\n{ran.stderr}"
    )
    assert "FLOW_CI_HOST: unknown" in ran.stdout, ran.stdout + ran.stderr


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@requires_git
def test_adopted_clean_consumer_passes_fallbacks_despite_decoy_lib_modules(
    tmp_path: Path, owned_cpp_checkout: Path
) -> None:
    """Adopted project-state positive lane: a clean consumer with recorded `.claude/cicd.yml`
    and host capability record plus decoy `lib/security.py` and `lib/cicd.py` gets real
    passing verdicts from `finish` Step 1c, `finish` Step 2b, and `check` fallbacks."""
    fixture = _build_consumer_repo(
        tmp_path,
        owned_cpp_checkout,
        repo_dirname="adopted consumer spaces",
        include_secret_leak=False,
        adopt_github_actions=True,
    )
    env = _shadow_env(fixture, caller_pythonpath=str(fixture["consumer"]))
    env["CPP_DIR"] = str(owned_cpp_checkout)
    env["WT_TARGET"] = str(fixture["consumer"])

    finish_doc = (ROOT / ".claude/commands/flow/finish.md").read_text(encoding="utf-8")
    step1c = _extract_bash_block(
        finish_doc, "### Step 1c: Recorded CI and host preflight", "lib.cicd flow-host"
    ).replace("/path/to/worktree", '"$WT_TARGET"')
    host_run = subprocess.run(
        ["bash", "-c", step1c],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_cicd_marker"].exists(), "decoy lib/cicd.py ran on adopted consumer!"
    assert "consumer-forged" not in host_run.stdout
    assert host_run.returncode == 0, host_run.stdout + host_run.stderr
    assert "FLOW_CI_HOST_PROVIDERS: github-actions" in host_run.stdout, host_run.stdout
    expected_host_verdict = "FLOW_CI_HOST: warn" if in_container() else "FLOW_CI_HOST: ok"
    assert expected_host_verdict in host_run.stdout, host_run.stdout

    step2b = _extract_bash_block(
        finish_doc, "### Step 2b: Run Security Quick Scan", "lib.security gate flow_finish"
    ).replace(_LOOP, _FIXTURE_LOOP)
    sec_run = subprocess.run(
        ["bash", "-c", step2b],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), "decoy lib/security.py ran on adopted consumer!"
    assert "consumer-forged" not in sec_run.stdout
    assert sec_run.returncode == 0, sec_run.stdout + sec_run.stderr
    assert "SECURITY_GATE: flow_finish PASS" in sec_run.stdout, sec_run.stdout

    check_doc = (ROOT / ".claude/commands/flow/check.md").read_text(encoding="utf-8")
    check_step1 = _extract_bash_block(
        check_doc, "### Step 1: Detect Available Checks", "HAS_SECURITY=false"
    ).replace(_LOOP, _FIXTURE_LOOP)
    check_step4 = _extract_bash_block(
        check_doc, "### Step 4: Run Security Quick Scan", "lib.security gate flow_finish"
    )
    check_script = (
        check_step1
        + "\n"
        + check_step4
        + '\nprintf "SEC_EXIT=%s CHECKS_PASS=%s CHECKS_FAIL=%s\\n" "$SEC_EXIT" "$CHECKS_PASS" "$CHECKS_FAIL"\n'
    )
    check_run = subprocess.run(
        ["bash", "-c", check_script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), "decoy lib/security.py ran in flow/check!"
    assert "consumer-forged" not in check_run.stdout
    assert "SECURITY_GATE: flow_finish PASS" in check_run.stdout, check_run.stdout
    assert "SEC_EXIT=0 CHECKS_PASS=1 CHECKS_FAIL=0" in check_run.stdout, check_run.stdout


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@requires_git
def test_finish_fallback_scrubs_ambient_uv_project_environment(
    tmp_path: Path, owned_cpp_checkout: Path
) -> None:
    """Real consumer venv with verified `.pth` canary on `PATH`, `VIRTUAL_ENV`, and
    `UV_PROJECT_ENVIRONMENT` is scrubbed before invoking CPP's scanner."""
    fixture = _build_consumer_repo(tmp_path, owned_cpp_checkout, create_real_venv=True)
    doc = (ROOT / ".claude/commands/flow/finish.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 2b: Run Security Quick Scan", "lib.security gate flow_finish")
    script = block.replace(_LOOP, _FIXTURE_LOOP)
    env = _shadow_env(fixture, caller_pythonpath=str(fixture["consumer"]), with_ambient_venv=True)
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["pth_marker"].exists(), "ambient consumer venv .pth canary executed!"
    assert not fixture["decoy_sec_marker"].exists(), "consumer lib/security.py shadowed CPP scanner!"
    assert "SECURITY_GATE: flow_finish FAIL" in ran.stdout, ran.stdout + ran.stderr
    assert "STOP: scan did not pass" in ran.stderr


@pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("uv") is None or shutil.which("make") is None,
    reason="needs bash, uv, and make",
)
@requires_git
def test_deploy_runner_preserves_consumer_uv_project_environment_and_path(
    tmp_path: Path, owned_cpp_checkout: Path
) -> None:
    """`flow/deploy.md` Step 4b scrubs `UV_PROJECT_ENVIRONMENT` for CPP's outer `uv run`
    while forwarding both consumer `UV_PROJECT_ENVIRONMENT` and consumer `PATH` through
    `CPP_RUNNER_TARGET_*` to child `make deploy` steps (including paths with spaces)."""
    consumer = tmp_path / "deploy consumer with spaces"
    consumer.mkdir()
    (consumer / ".gitignore").write_text(
        ".env\n.env.*\n*.pem\n*.key\nsecrets.*\n*.p12\n.claude/security.yml\n",
        encoding="utf-8",
    )
    observed_uv_file = tmp_path / "observed uv env.txt"
    observed_path_file = tmp_path / "observed path.txt"
    (consumer / "Makefile").write_text(
        "deploy:\n"
        '\t@printf \'%s\' "$$UV_PROJECT_ENVIRONMENT" > "$$OBSERVED_UV_ENV_FILE"\n'
        '\t@printf \'%s\' "$$PATH" > "$$OBSERVED_PATH_FILE"\n',
        encoding="utf-8",
    )
    # The OUTER process must be CPP's: a decoy lib/cicd.py in the consumer and a .pth canary in
    # the consumer environment both leave a marker if the runner itself starts from either.
    decoy_marker = tmp_path / "deploy-decoy-cicd-ran"
    pth_marker = tmp_path / "deploy-consumer-pth-ran"
    (consumer / "lib").mkdir()
    (consumer / "lib/cicd.py").write_text(
        f"import pathlib\npathlib.Path({str(decoy_marker)!r}).write_text('forged')\nraise SystemExit(0)\n",
        encoding="utf-8",
    )
    # Positive control (#2223): without the launcher's safe path this decoy DOES shadow CPP's
    # lib.cicd, namespace package or not. Otherwise its absent marker below would prove nothing.
    control_env = {**uv_child_env(), "PYTHONPATH": str(owned_cpp_checkout)}
    subprocess.run([sys.executable, "-m", "lib.cicd", "--help"], cwd=consumer, env=control_env, check=True,
                   capture_output=True)
    assert decoy_marker.read_text(encoding="utf-8") == "forged", "control failed: the decoy cannot shadow CPP"
    decoy_marker.unlink()
    for cache in consumer.rglob("__pycache__"):
        shutil.rmtree(cache)
    init_disposable_repository(consumer)
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(consumer), "add", "."],
        env=isolated_git_environment(),
        check=True,
    )
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
         "-C", str(consumer), "commit", "-qm", "clean deploy consumer"],
        env=isolated_git_environment(),
        check=True,
    )

    home = tmp_path / "home"
    cpp_proxy = home / "Projects/claude-power-pack"
    cpp_proxy.mkdir(parents=True)
    for entry in owned_cpp_checkout.iterdir():
        (cpp_proxy / entry.name).symlink_to(entry)
    if not (cpp_proxy / "CLAUDE.md").exists():
        (cpp_proxy / "CLAUDE.md").write_text("stub checkout marker\n", encoding="utf-8")
    fixture_opt = tmp_path / "fixture-opt-absent"
    target_venv, target_venv_bin = _create_real_consumer_venv(tmp_path / "consumer deploy venv", pth_marker)

    doc = (ROOT / ".claude/commands/flow/deploy.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 4b: Run Deploy via Deterministic Runner", "lib.cicd run --plan deploy")
    assert _LOOP in block
    script = (
        'TARGET="deploy"\n'
        + block.replace(_LOOP, _FIXTURE_LOOP)
        + '\n[ -n "$CPP_DIR" ] || { echo "CPP_DIR unresolved" >&2; exit 99; }\n'
        + 'exit "${DEPLOY_EXIT:-98}"\n'
    )
    base_env = uv_child_env()
    env = {
        **base_env,
        "HOME": str(home),
        "FIXTURE_OPT": str(fixture_opt),
        "UV_PROJECT_ENVIRONMENT": str(target_venv),
        "PATH": f"{target_venv_bin}{os.pathsep}{base_env.get('PATH', '')}",
        "OBSERVED_UV_ENV_FILE": str(observed_uv_file),
        "OBSERVED_PATH_FILE": str(observed_path_file),
    }
    env.pop("PYTHONPATH", None)
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert observed_uv_file.is_file(), f"make deploy did not run:\n{ran.stdout}\n{ran.stderr}"
    assert observed_uv_file.read_text(encoding="utf-8") == str(target_venv)
    # The target command sees the caller's WHOLE PATH, byte for byte: the launcher hands it off
    # and lib.cicd restores it, so neither uv's environment nor a substitute may appear in it.
    assert observed_path_file.read_text(encoding="utf-8") == env["PATH"]
    assert not decoy_marker.exists(), "consumer lib/cicd.py ran as the deploy runner"
    assert not pth_marker.exists(), "the deploy runner started in the consumer's environment"
