"""Tests for scripts/flow-helpers-install.sh - host helper installation.

Contract:
- Install the flow helper family into $HOME/.claude/scripts/, idempotently.
- SYMLINK when the source is a CPP checkout (follows `git pull`); COPY when the
  source is a legacy plugin cache during the #662/#663 migration.
- `--check` is read-only and reports ok / missing / stale, exit 1 on the latter
  two, so /flow:doctor can call it without mutating the host.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_permissions_template_link_parity import installer_helper_names

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts" / "flow-helpers-install.sh"

# DERIVED from the script, never duplicated (issue #677). This list used to be a
# hardcoded 9-entry copy beside a 13-entry array - missing flow-worktree-claim.sh,
# flow-wave-registry.sh, flow-wave-plan.py and flow-finish-gate.sh - so it could
# not detect an omission from the thing it was testing; it only proved the copy
# matched itself, and stayed green while two required helpers were missing from
# the array. Parsing the array is what makes these tests cover the real family.
HELPERS = installer_helper_names()
REPO_ROOT = Path(__file__).resolve().parent.parent


def _run(
    *args: str,
    home: Path,
    source: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["FLOW_HELPERS_HOME"] = str(home)
    if source is not None:
        env["FLOW_HELPERS_SOURCE"] = str(source)
    else:
        env.pop("FLOW_HELPERS_SOURCE", None)
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return subprocess.run(
        [str(INSTALLER), *args],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


def _verdict(proc: subprocess.CompletedProcess[str]) -> str:
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("FLOW_HELPERS:")]
    assert lines, f"no verdict line in output:\n{proc.stdout}\n{proc.stderr}"
    return lines[-1].split(":", 1)[1].strip()


@pytest.fixture
def plugin_source(tmp_path: Path) -> Path:
    """A legacy-cache-shaped source: scripts/ with paired lib/counter_model/ and no CLAUDE.md."""
    src = tmp_path / "plugin" / "scripts"
    src.mkdir(parents=True)
    for name in HELPERS:
        dest = src / name
        dest.write_bytes((ROOT / "scripts" / name).read_bytes())
        dest.chmod(0o644 if name.endswith(".json") else 0o755)
    shutil.copytree(ROOT / "lib" / "counter_model", tmp_path / "plugin" / "lib" / "counter_model")
    for paired in (
        "claude_run.py", "claude_run.MANIFEST.sha256",
        "agy_run.py", "agy_run.MANIFEST.sha256",
        "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
        "qwen_run.py", "qwen_run.MANIFEST.sha256",
    ):
        shutil.copy2(ROOT / "lib" / paired, tmp_path / "plugin" / "lib" / paired)
    return src


def test_script_is_executable():
    assert INSTALLER.exists()
    assert os.access(INSTALLER, os.X_OK), "flow-helpers-install.sh must be executable"


def test_installs_the_whole_family(tmp_path: Path, plugin_source: Path):
    home = tmp_path / "home"
    proc = _run(home=home, source=plugin_source)
    assert proc.returncode == 0, proc.stderr
    assert _verdict(proc) == "installed"
    for name in HELPERS:
        installed = home / ".claude" / "scripts" / name
        assert installed.is_file(), f"{name} not installed"
        assert bool(installed.stat().st_mode & 0o111) == (not name.endswith(".json")), name


def test_install_is_idempotent(tmp_path: Path, plugin_source: Path):
    home = tmp_path / "home"
    _run(home=home, source=plugin_source)
    second = _run(home=home, source=plugin_source)
    assert second.returncode == 0
    assert _verdict(second) == "ok", "re-running must be a no-op, not a rewrite"


def test_plugin_source_copies_rather_than_symlinks(tmp_path: Path, plugin_source: Path):
    # A symlink into a version-stamped legacy cache dangles on uninstall; the copy
    # keeps working (and goes "stale", which --check reports).
    home = tmp_path / "home"
    _run(home=home, source=plugin_source)
    installed = home / ".claude" / "scripts" / "flow-start-resolve.sh"
    assert not installed.is_symlink(), "plugin-sourced helpers must be copied, not linked"


def test_checkout_source_symlinks(tmp_path: Path):
    # A checkout-shaped source: CLAUDE.md + .claude/commands one level above scripts/.
    checkout = tmp_path / "cpp"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "lib").mkdir(parents=True)
    (checkout / ".claude" / "commands").mkdir(parents=True)
    (checkout / "CLAUDE.md").write_text("# CPP\n")
    for name in HELPERS:
        dest = checkout / "scripts" / name
        dest.write_bytes((ROOT / "scripts" / name).read_bytes())
        dest.chmod(0o755)
    for paired in (
        "claude_run.py", "claude_run.MANIFEST.sha256",
        "agy_run.py", "agy_run.MANIFEST.sha256",
        "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
        "qwen_run.py", "qwen_run.MANIFEST.sha256",
    ):
        (checkout / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
    shutil.copytree(ROOT / "lib" / "counter_model", checkout / "lib" / "counter_model")

    home = tmp_path / "home"
    proc = _run(home=home, source=checkout / "scripts")
    assert proc.returncode == 0, proc.stderr
    installed = home / ".claude" / "scripts" / "flow-start-resolve.sh"
    assert installed.is_symlink(), "checkout-sourced helpers must be symlinked to follow git pull"
    assert installed.resolve() == (checkout / "scripts" / "flow-start-resolve.sh").resolve()


def test_check_reports_missing_on_a_fresh_host(tmp_path: Path, plugin_source: Path):
    home = tmp_path / "home"
    proc = _run("--check", home=home, source=plugin_source)
    assert proc.returncode == 1
    assert _verdict(proc) == "missing"
    assert not (home / ".claude" / "scripts").exists(), "--check must not write anything"


def test_check_reports_ok_after_install(tmp_path: Path, plugin_source: Path):
    home = tmp_path / "home"
    _run(home=home, source=plugin_source)
    proc = _run("--check", home=home, source=plugin_source)
    assert proc.returncode == 0
    assert _verdict(proc) == "ok"


def test_check_detects_stale_legacy_cache_copies(tmp_path: Path, plugin_source: Path):
    home = tmp_path / "home"
    _run(home=home, source=plugin_source)
    # Simulate the upgrade: the bundled source moves on, the installed copy does not.
    upgraded = plugin_source / "gh-pr-merge.sh"
    upgraded.write_text(upgraded.read_text() + "\n# v2\n")

    proc = _run("--check", home=home, source=plugin_source)
    assert proc.returncode == 1
    assert _verdict(proc) == "stale"
    assert "STALE gh-pr-merge.sh" in proc.stdout

    # And repair brings it back.
    fixed = _run(home=home, source=plugin_source)
    assert _verdict(fixed) == "installed"
    assert _verdict(_run("--check", home=home, source=plugin_source)) == "ok"


def test_check_treats_a_dangling_symlink_as_missing(tmp_path: Path, plugin_source: Path):
    # The failure mode a naive symlink-into-plugin-cache install would produce.
    home = tmp_path / "home"
    scripts = home / ".claude" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "flow-start-resolve.sh").symlink_to(tmp_path / "gone" / "flow-start-resolve.sh")

    proc = _run("--check", home=home, source=plugin_source)
    assert proc.returncode == 1
    assert _verdict(proc) == "missing"
    assert "dangling symlink" in proc.stdout


def test_install_replaces_a_dangling_symlink(tmp_path: Path, plugin_source: Path):
    home = tmp_path / "home"
    scripts = home / ".claude" / "scripts"
    scripts.mkdir(parents=True)
    stale_link = scripts / "flow-start-resolve.sh"
    stale_link.symlink_to(tmp_path / "gone" / "flow-start-resolve.sh")

    proc = _run(home=home, source=plugin_source)
    assert proc.returncode == 0, proc.stderr
    assert not stale_link.is_symlink()
    assert stale_link.is_file() and stale_link.stat().st_mode & 0o111


def test_unknown_argument_is_rejected(tmp_path: Path, plugin_source: Path):
    proc = _run("--nope", home=tmp_path / "home", source=plugin_source)
    assert proc.returncode == 2
    assert "unknown argument" in proc.stderr


def test_help_stops_at_the_doc_block(tmp_path: Path):
    """--help must print the header and nothing after it (issue #686).

    The extractor is a hardcoded `sed -n '2,Np'` range, so it silently drifts
    whenever the header grows or shrinks - it was `2,37p` against a block ending
    at line 28, spilling `set -uo pipefail`, three variable assignments and two
    stray comment lines into user-visible output. Asserting on the CODE that
    must not appear (rather than on an exact line count) survives the header
    being edited, which is the thing that will happen next.
    """
    proc = _run("--help", home=tmp_path / "home")
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout

    # The real help text is present...
    assert "flow-helpers-install.sh - Install the flow helper family" in out
    assert "FLOW_HELPERS_SOURCE" in out, "the last Env entry is the doc block's end"

    # ...and no executable code leaked past it.
    for leaked in ("set -uo pipefail", "SELF_DIR=", "HOME_DIR=", "TARGET_DIR=",
                   "HELPERS=("):
        assert leaked not in out, (
            f"--help leaked {leaked!r} - the sed range extends past the doc "
            f"block, which ends at the last `# Env:` entry (issue #686)"
        )


# --------------------------------------------------------------------------- #
# #927: `unverifiable` is not a lesser `ok`
#
# The installer already DETECTED that no source of truth was reachable - it
# printed "cannot compare" - and then emitted `FLOW_HELPERS: ok`. The honest
# sentence went to a human channel and the machine-readable verdict said
# success, which is the same shape as a refusal that exits 0. These tests pin
# the distinction from BOTH sides: a test that only checks the new word appears
# cannot tell you the old one stopped being emitted.
# --------------------------------------------------------------------------- #


def _stale_installed_copy(home: Path, drop: int = 2) -> Path:
    """An installed installer whose own allowlist is short by `drop` names.

    This is the container shape: `~/.claude/scripts/flow-helpers-install.sh` as
    a COPY rather than a symlink, so it can fall behind. On a host where it is a
    symlink into the checkout it cannot, which is why this is constructed rather
    than observed.
    """
    target = home / ".claude" / "scripts"
    target.mkdir(parents=True, exist_ok=True)
    text = INSTALLER.read_text(encoding="utf-8")
    for name in list(HELPERS)[-drop:]:
        line = f"    {name}\n"
        assert text.count(line) == 1, f"allowlist entry {name!r} appears {text.count(line)}x"
        text = text.replace(line, "")
    copy = target / "flow-helpers-install.sh"
    copy.write_text(text, encoding="utf-8")
    copy.chmod(0o755)
    return copy


def _run_installed(copy: Path, home: Path) -> subprocess.CompletedProcess[str]:
    """Run the INSTALLED copy with nothing else reachable - the container case.

    PRECONDITION ASSERTED (the #697 rule, landed as #933/#995 while this branch
    was open). This fixture's entire premise is that NO upstream is reachable -
    that is what makes it the container case rather than an ordinary run. The
    premise was never checked: had any of the searched locations existed under
    the fake HOME, the installer would have found a checkout and this would have
    been measuring something else while still passing. The absence is the
    fixture, so the absence gets asserted.
    """
    for candidate in ("Projects/claude-power-pack", ".claude-power-pack"):
        assert not (home / candidate).exists(), (
            f"{candidate} exists under the fake HOME, so an upstream IS reachable "
            f"and this is no longer the no-upstream case"
        )
    return subprocess.run(
        ["bash", str(copy)], check=False, capture_output=True, text=True,
        # negative-fixture: allow absence is a missing checkout, asserted above
        env={"HOME": str(home), "PATH": "/usr/bin:/bin",
             "FLOW_HELPERS_HOME": str(home)},
    )


def test_no_reachable_source_reports_unverifiable_and_not_ok(tmp_path: Path) -> None:
    """Both sides of the word, in one assertion pair.

    `unverifiable` must APPEAR and `ok` must be ABSENT. Asserting only the first
    would still pass if the installer emitted both, or if `ok` were left on a
    later line - and "the new word shows up" is not the claim. The claim is that
    this state no longer reports success.
    """
    home = tmp_path / "home"
    proc = _run_installed(_stale_installed_copy(home), home)
    verdicts = [ln for ln in proc.stdout.splitlines() if ln.startswith("FLOW_HELPERS:")]
    assert verdicts == ["FLOW_HELPERS: unverifiable"], (
        f"expected exactly the unverifiable verdict, got {verdicts}\n{proc.stdout}"
    )
    assert proc.returncode == 0, (
        "exit stays 0: a container that cannot reach a checkout is not an error, "
        "and this verdict is read by a person deciding whether to repair rather "
        "than by a gate letting work through"
    )


def test_a_reachable_source_still_reports_ok(tmp_path: Path) -> None:
    """The other side. Without this, an installer wedged at `unverifiable`
    passes the test above and nothing notices that `ok` has stopped existing."""
    home = tmp_path / "home"
    _run(home=home)  # install everything current
    proc = _run(home=home)
    assert _verdict(proc) == "ok", f"a current install must still report ok: {proc.stdout}"


def test_every_verdict_carries_its_allowlist_length(tmp_path: Path) -> None:
    """The denominator (#952) applied to this script's own output.

    `ok` from a 22-entry allowlist and `ok` from a 24-entry one were the same
    line. A verdict that cannot be read against what produced it is the defect
    #927 was measured through.
    """
    home = tmp_path / "home"
    proc = _run(home=home)
    lines = dict(
        ln.split(":", 1) for ln in proc.stdout.splitlines() if ln.startswith("FLOW_HELPERS_")
    )
    assert "FLOW_HELPERS_ALLOWLIST" in lines, f"no allowlist length reported:\n{proc.stdout}"
    assert int(lines["FLOW_HELPERS_ALLOWLIST"].strip()) == len(HELPERS)
    assert "FLOW_HELPERS_INSTALLER" in lines, "the verdict does not say which installer ran"


def test_a_stale_installed_copy_reports_a_SHORTER_allowlist(tmp_path: Path) -> None:
    """The provenance line must actually discriminate, not merely exist.

    This is the positive control on the denominator: a 22 where main has 24 is
    what makes a stale install legible to a reader. Without it, asserting the
    line is present cannot tell a real count from a constant.
    """
    home = tmp_path / "home"
    proc = _run_installed(_stale_installed_copy(home, drop=2), home)
    reported = [ln for ln in proc.stdout.splitlines() if ln.startswith("FLOW_HELPERS_ALLOWLIST")]
    assert reported, f"no allowlist length on the unverifiable path:\n{proc.stdout}"
    assert int(reported[0].split(":", 1)[1]) == len(HELPERS) - 2, (
        f"the stale copy should report {len(HELPERS) - 2}, not {reported[0]}"
    )


def test_an_empty_source_reports_unverifiable_not_ok(tmp_path: Path) -> None:
    """Codex, MEDIUM: scanned nothing, reported clean - inside this change.

    A source directory holding none of the helper names skipped all 24 and
    emitted `ok` with `FLOW_HELPERS_ALLOWLIST: 24`. The allowlist length says
    what the installer KNOWS, not what it COMPARED, and only the first was
    printed. That directly contradicted the guarantee this same change added,
    that `ok` means a comparison happened.
    """
    home = tmp_path / "home"
    src = tmp_path / "src"
    src.mkdir()
    (src / "unrelated.txt").write_text("not a helper\n", encoding="utf-8")
    proc = _run(home=home, source=src)
    assert _verdict(proc) == "unverifiable", proc.stdout
    lines = dict(
        ln.split(":", 1) for ln in proc.stdout.splitlines() if ln.startswith("FLOW_HELPERS_")
    )
    assert int(lines["FLOW_HELPERS_EXAMINED"].strip()) == 0
    assert lines["FLOW_HELPERS_REASON"].strip() == "empty-source"


def test_a_populated_source_reports_a_NONZERO_examined_count(tmp_path: Path) -> None:
    """The other side of the examined denominator.

    Without this, an installer wedged at EXAMINED=0 passes the test above and
    nothing notices that real comparisons stopped happening.
    """
    home = tmp_path / "home"
    proc = _run(home=home)
    lines = dict(
        ln.split(":", 1) for ln in proc.stdout.splitlines() if ln.startswith("FLOW_HELPERS_")
    )
    assert int(lines["FLOW_HELPERS_EXAMINED"].strip()) == len(HELPERS), (
        f"a full source must examine all {len(HELPERS)} helpers: {proc.stdout}"
    )


@pytest.mark.parametrize("verdict_case", ["missing", "error"])
def test_provenance_is_present_on_the_non_success_verdicts(
    verdict_case: str, tmp_path: Path
) -> None:
    """Codex, MEDIUM: `emit_provenance` was defined BELOW the error exit.

    So "provenance on every verdict" held for the paths I was looking at and
    not for the ones I was not - the missing-source error fired before the
    function existed. Both non-success verdicts are checked here rather than
    trusting the claim.
    """
    home = tmp_path / "home"
    if verdict_case == "missing":
        proc = _run("--check", home=home)          # nothing installed yet
    else:
        proc = _run(home=home, source=tmp_path / "does-not-exist")
    assert _verdict(proc) == verdict_case, proc.stdout
    assert "FLOW_HELPERS_INSTALLER" in proc.stdout, (
        f"the {verdict_case} verdict carries no provenance:\n{proc.stdout}"
    )
    assert "FLOW_HELPERS_REASON" in proc.stdout


def test_repair_resolves_a_checkout_by_known_location_not_only_by_cwd() -> None:
    """Codex, MEDIUM: `scripts/...` is cwd-relative.

    Preferring a source of truth only works if one can be FOUND. Invoked from
    any repository other than the CPP checkout, the relative path misses, the
    chain falls through to the installed copy, and the stale installer then
    finds the checkout by its own upstream search and processes it with its own
    shortened allowlist - mechanism B, reproduced through the fix for it.
    """
    text = (REPO_ROOT / ".claude" / "commands" / "flow" / "repair.md").read_text(encoding="utf-8")
    assert "~/Projects/claude-power-pack/scripts/flow-helpers-install.sh" in text, (
        "repair.md resolves a checkout only relative to the cwd"
    )
    # The installed copy must remain LAST - that is the whole ordering fix.
    checkout_at = text.index("scripts/flow-helpers-install.sh")
    installed_at = text.index("~/.claude/scripts/flow-helpers-install.sh\n```")
    assert checkout_at < installed_at, (
        "the installed copy is no longer last in the chain; a repair must not "
        "prefer the artifact it repairs"
    )


def test_every_error_exit_in_the_script_is_preceded_by_provenance() -> None:
    """Codex pass 2: THREE error exits still bypassed it after the first fix.

    Moving `emit_provenance` above the exits made it AVAILABLE everywhere; it
    did not make it CALLED everywhere, and my error-path test exercised only
    the one branch I had looked at. This counts the population instead of
    sampling it, so a new error exit added without provenance fails here
    rather than being found by the next reviewer.
    """
    text = INSTALLER.read_text(encoding="utf-8")
    lines = text.splitlines()
    exits = [i for i, ln in enumerate(lines) if ln.strip() == 'echo "FLOW_HELPERS: error"']
    assert exits, "no error verdict found - this test has stopped measuring anything"
    unguarded = [
        i + 1 for i in exits
        if not any("emit_provenance" in lines[j] for j in range(max(0, i - 3), i))
    ]
    assert not unguarded, (
        f"error verdicts at line(s) {unguarded} emit no provenance, so a reader "
        f"cannot tell which installer failed or what its allowlist was"
    )


def test_repair_lists_every_upstream_location_the_installer_searches() -> None:
    """Codex pass 2: I documented TWO of the installer's three locations.

    And the prose said "the same three locations", so the text asserted a
    completeness it did not deliver. This derives the list from the installer
    rather than restating it, which is the only version that cannot drift.
    """
    installer = INSTALLER.read_text(encoding="utf-8")
    search = [ln for ln in installer.splitlines() if "for dir in" in ln and "claude-power-pack" in ln]
    assert len(search) == 1, f"the upstream search line has moved: {search}"
    locations = re.findall(r'(?:\$HOME_DIR/|/)([A-Za-z0-9_.-]*claude-power-pack)', search[0])
    assert locations, "could not derive the searched locations from the installer"

    repair = (REPO_ROOT / ".claude" / "commands" / "flow" / "repair.md").read_text(encoding="utf-8")
    missing = [loc for loc in locations if loc not in repair]
    assert not missing, (
        f"repair.md does not offer every checkout location the installer itself "
        f"searches: {missing}. A chain that finds fewer checkouts than the stale "
        f"installer does falls through to the stale installer."
    )


# --- Source integrity of a bundled helper (issue #1185) ---------------------
#
# Everything above this line tests INSTALLED-COPY-vs-SOURCE, which is drift.
# These test SOURCE-vs-ITS-RECORDED-DIGEST, which is a different question, and
# the one a Codex host installed from a bundle cannot otherwise answer.
#
# The bound is asserted as prose in `limits` and in the script; what these tests
# pin is narrower and checkable: a source that disagrees with its manifest is
# REFUSED and installs NOTHING, and "cannot verify" never reports as "verified".

MANIFEST_NAME = "SHA256SUMS"


def _sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_manifest(scripts_dir: Path) -> None:
    rows = [
        f"{_sha256(f)}  {f.name}\n"
        for f in sorted(scripts_dir.iterdir())
        if f.is_file() and f.name != MANIFEST_NAME
    ]
    (scripts_dir / MANIFEST_NAME).write_text("# generated by the test fixture\n" + "".join(rows))


@pytest.fixture
def bundle_source(tmp_path: Path) -> Path:
    """A Codex-bundle-shaped source: SKILL.md beside scripts/, with a manifest.

    The SKILL.md sibling is what marks this a BUNDLE rather than a legacy plugin
    cache, and the distinction is load-bearing: a bundle with no manifest is
    refused, a legacy cache with no manifest is not.
    """
    bundle = tmp_path / "bundle"
    src = bundle / "scripts"
    src.mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# a generated skill\n")
    for name in HELPERS:
        dest = src / name
        dest.write_bytes((ROOT / "scripts" / name).read_bytes())
        dest.chmod(0o755)
    lib_dest = bundle / "lib" / "counter_model"
    lib_dest.mkdir(parents=True)
    cr_dest = bundle / "lib" / "claude_run.py"
    shutil.copy2(ROOT / "lib" / "claude_run.py", cr_dest)
    prov_lines = ["# Mirror provenance\n\n"]
    prov_lines.append("- `lib/claude_run.py`\n")
    (bundle / "lib" / "claude_run.MANIFEST.sha256").write_text(
        f"# generated by the test fixture\n{_sha256(cr_dest)}  claude_run.py\n",
        encoding="utf-8",
    )
    prov_lines.append("- `lib/claude_run.MANIFEST.sha256`\n")
    lib_manifest_rows = ["# generated by the test fixture\n"]
    for mod in ("__init__.py", "adapter.py", "agy.py", "claude.py", "codex.py"):
        mod_path = lib_dest / mod
        mod_path.write_bytes((ROOT / "lib" / "counter_model" / mod).read_bytes())
        prov_lines.append(f"- `lib/counter_model/{mod}`\n")
        lib_manifest_rows.append(f"{_sha256(mod_path)}  {mod}\n")
    (lib_dest / "MANIFEST.sha256").write_text("".join(lib_manifest_rows), encoding="utf-8")
    prov_lines.append("- `lib/counter_model/MANIFEST.sha256`\n")
    agy_lib = bundle / "lib" / "agy_run.py"
    agy_lib.write_bytes((ROOT / "lib" / "agy_run.py").read_bytes())
    (bundle / "lib" / "agy_run.MANIFEST.sha256").write_text(
        f"{_sha256(agy_lib)}  agy_run.py\n", encoding="utf-8"
    )
    prov_lines.append("- `lib/agy_run.py`\n")
    prov_lines.append("- `lib/agy_run.MANIFEST.sha256`\n")
    sf_lib = bundle / "lib" / "source_fingerprint.py"
    sf_lib.write_bytes((ROOT / "lib" / "source_fingerprint.py").read_bytes())
    (bundle / "lib" / "source_fingerprint.MANIFEST.sha256").write_text(
        f"{_sha256(sf_lib)}  source_fingerprint.py\n", encoding="utf-8"
    )
    prov_lines.append("- `lib/source_fingerprint.py`\n")
    prov_lines.append("- `lib/source_fingerprint.MANIFEST.sha256`\n")
    qwen_lib = bundle / "lib" / "qwen_run.py"
    qwen_lib.write_bytes((ROOT / "lib" / "qwen_run.py").read_bytes())
    (bundle / "lib" / "qwen_run.MANIFEST.sha256").write_text(
        f"# generated by the test fixture\n{_sha256(qwen_lib)}  qwen_run.py\n",
        encoding="utf-8",
    )
    prov_lines.append("- `lib/qwen_run.py`\n")
    prov_lines.append("- `lib/qwen_run.MANIFEST.sha256`\n")
    (bundle / "PROVENANCE.md").write_text("".join(prov_lines), encoding="utf-8")
    _write_manifest(src)
    return src


def _manifest_state(proc: subprocess.CompletedProcess[str]) -> str:
    lines = [
        ln for ln in proc.stdout.splitlines() if ln.startswith("FLOW_HELPERS_MANIFEST:")
    ]
    assert lines, f"no manifest line in output:\n{proc.stdout}\n{proc.stderr}"
    return lines[-1].split(":", 1)[1].strip()


def _installed(home: Path) -> list[str]:
    target = home / ".claude" / "scripts"
    return sorted(p.name for p in target.iterdir()) if target.is_dir() else []


def test_an_intact_bundle_installs(tmp_path: Path, bundle_source: Path):
    home = tmp_path / "home"
    proc = _run(home=home, source=bundle_source)
    assert _verdict(proc) == "installed"
    assert _manifest_state(proc) == "verified"
    assert proc.returncode == 0
    assert _installed(home), "an intact bundle must still install"


def test_a_tampered_source_is_refused_and_installs_nothing(
    tmp_path: Path, bundle_source: Path
):
    """The issue's own case: before #1185 this installed and reported success."""
    victim = bundle_source / "worktree-remove.sh"
    victim.write_bytes(victim.read_bytes() + b"\n# injected\n")
    home = tmp_path / "home"
    proc = _run(home=home, source=bundle_source)
    assert _verdict(proc) == "tampered"
    assert _manifest_state(proc) == "mismatch"
    assert proc.returncode == 5
    # THE LOAD-BEARING HALF. A refusal that still installed would be a warning.
    assert _installed(home) == []


def _sf_tamper(case: str, lib: Path, bundle: Path) -> None:
    module = lib / "source_fingerprint.py"
    manifest = lib / "source_fingerprint.MANIFEST.sha256"
    prov = bundle / "PROVENANCE.md"
    assert module.is_file() and manifest.is_file()  # precondition: an intact pair to break
    if case == "edited":
        module.write_bytes(module.read_bytes() + b"\n# injected\n")
    elif case == "missing-module":
        module.unlink()
    elif case == "missing-manifest":
        manifest.unlink()
    elif case == "unlisted-row":
        manifest.write_text(manifest.read_text() + "0" * 64 + "  extra.py\n")
    elif case == "edited-manifest":
        text = manifest.read_text()
        row = next(line for line in text.splitlines() if line.endswith("  source_fingerprint.py"))
        flipped = ("1" if row[0] == "0" else "0") + row[1:]
        manifest.write_text(text.replace(row, flipped))
        assert manifest.read_text() != text  # precondition: the recorded digest changed
    elif case == "not-in-provenance":
        prov.write_text(prov.read_text().replace("- `lib/source_fingerprint.py`\n", ""))
        assert "lib/source_fingerprint.py" not in prov.read_text()


@pytest.mark.parametrize(
    ("case", "named"),
    [
        ("edited", "TAMPERED lib/source_fingerprint.py (recorded"),
        ("missing-module", "TAMPERED lib/source_fingerprint.py (required paired module absent from bundle)"),
        ("missing-manifest", "TAMPERED lib/source_fingerprint.MANIFEST.sha256 (required paired digest manifest"),
        ("edited-manifest", "TAMPERED lib/source_fingerprint.py (recorded"),
        ("unlisted-row", "TAMPERED lib/extra.py (unlisted module in lib/source_fingerprint.MANIFEST.sha256)"),
        ("not-in-provenance", "TAMPERED lib/source_fingerprint.py (absent from bundle PROVENANCE.md)"),
    ],
)
def test_the_shared_source_fingerprint_is_verified_or_nothing_installs(
    tmp_path: Path, bundle_source: Path, case: str, named: str
):
    """#2227 part 2: both runners import lib/source_fingerprint.py, so a bundle
    carrying either one ships it only verified - never unlisted, edited or absent."""
    bundle = bundle_source.parent
    _sf_tamper(case, bundle / "lib", bundle)
    home = tmp_path / "home"
    proc = _run(home=home, source=bundle_source)
    assert _verdict(proc) == "tampered", proc.stdout + proc.stderr
    assert named in proc.stderr
    assert proc.returncode == 5
    assert _installed(home) == []


def test_the_shared_source_fingerprint_installs_beside_both_runners(tmp_path: Path, bundle_source: Path):
    home = tmp_path / "home"
    proc = _run(home=home, source=bundle_source)
    assert _verdict(proc) == "installed", proc.stdout + proc.stderr
    lib = home / ".claude" / "lib"
    for name in ("source_fingerprint.py", "source_fingerprint.MANIFEST.sha256"):
        assert (lib / name).read_bytes() == (bundle_source.parent / "lib" / name).read_bytes()
        assert not (lib / name).is_symlink()
    check = _run("--check", home=home, source=bundle_source)
    assert "OK lib/source_fingerprint.py" in check.stdout
    (lib / "source_fingerprint.py").write_text("# drifted\n")
    check = _run("--check", home=home, source=bundle_source)
    assert "STALE lib/source_fingerprint.py (installed copy differs from source)" in check.stdout


def test_deleting_the_manifest_is_not_a_way_past_the_check(
    tmp_path: Path, bundle_source: Path
):
    (bundle_source / MANIFEST_NAME).unlink()
    home = tmp_path / "home"
    proc = _run(home=home, source=bundle_source)
    assert _verdict(proc) == "unverifiable-source"
    assert _manifest_state(proc) == "absent-on-bundle"
    assert proc.returncode == 6
    assert _installed(home) == []


def test_a_file_ADDED_to_a_bundle_is_refused(tmp_path: Path, bundle_source: Path):
    """The other direction, which a digest check usually forgets.

    Verifying only the rows the manifest lists is bypassed by ADDING a file
    rather than modifying one - an unlisted script named in HELPERS would be
    installed without ever being compared to anything.
    """
    (bundle_source / "friction-log.sh").unlink(missing_ok=True)
    _write_manifest(bundle_source)
    (bundle_source / "friction-log.sh").write_text("#!/bin/sh\necho added\n")
    home = tmp_path / "home"
    proc = _run(home=home, source=bundle_source)
    assert _verdict(proc) == "tampered"
    assert proc.returncode == 5
    assert _installed(home) == []


def test_a_file_REMOVED_from_a_bundle_is_refused(tmp_path: Path, bundle_source: Path):
    (bundle_source / "worktree-remove.sh").unlink()
    home = tmp_path / "home"
    proc = _run(home=home, source=bundle_source)
    assert _verdict(proc) == "tampered"
    assert proc.returncode == 5
    assert _installed(home) == []


def test_an_empty_manifest_is_not_a_clean_one(tmp_path: Path, bundle_source: Path):
    (bundle_source / MANIFEST_NAME).write_text("# rows removed\n")
    home = tmp_path / "home"
    proc = _run(home=home, source=bundle_source)
    assert _verdict(proc) == "unverifiable-source"
    assert _manifest_state(proc) == "empty"
    assert proc.returncode == 6
    assert _installed(home) == []


def test_tampered_and_unverifiable_source_stay_distinct_through_the_exit_code(
    tmp_path: Path, bundle_source: Path
):
    """Two different facts, never one word.

    `tampered` says the source DISAGREES with its manifest; `unverifiable-source`
    says this run COULD NOT ASK. Collapsing them into one verdict is the failure
    this issue is about one level up - and a caller reading only `$?` must be
    able to tell them apart too, so the distinction goes all the way to the
    exit code rather than living only in the printed word.
    """
    tampered_src = bundle_source
    victim = tampered_src / "worktree-remove.sh"
    victim.write_bytes(victim.read_bytes() + b"\n# injected\n")
    tampered = _run(home=tmp_path / "h1", source=tampered_src)

    unverifiable_src = tmp_path / "b2" / "scripts"
    unverifiable_src.mkdir(parents=True)
    (unverifiable_src.parent / "SKILL.md").write_text("# a generated skill\n")
    for name in HELPERS:
        dest = unverifiable_src / name
        dest.write_bytes((ROOT / "scripts" / name).read_bytes())
        dest.chmod(0o755)
    unverifiable = _run(home=tmp_path / "h2", source=unverifiable_src)

    assert _verdict(tampered) != _verdict(unverifiable)
    assert tampered.returncode != unverifiable.returncode
    assert {tampered.returncode, unverifiable.returncode} == {5, 6}


def test_a_source_with_no_manifest_and_no_bundle_marker_is_unaffected(
    tmp_path: Path, plugin_source: Path
):
    """Risk (b): the legacy CLAUDE_PLUGIN_ROOT cache must not be refused.

    The bundle test is a sibling SKILL.md, NOT `SOURCE_KIND=plugin` - the broader
    test would refuse the legacy migration cache for a reason that has nothing
    to do with it.
    """
    home = tmp_path / "home"
    proc = _run(home=home, source=plugin_source)
    assert _verdict(proc) == "installed"
    assert _manifest_state(proc) == "absent"
    assert proc.returncode == 0
    assert _installed(home)


def test_the_manifest_state_is_reported_on_every_verdict(
    tmp_path: Path, bundle_source: Path
):
    """"No manifest" must be REPORTED, never silently read as verified.

    An absent guard that looks like a guard that passed is the failure shape this
    repository refuses; the provenance line is what makes the two distinguishable
    without reading the script.
    """
    assert _manifest_state(_run(home=tmp_path / "a", source=bundle_source)) == "verified"
    (bundle_source / MANIFEST_NAME).unlink()
    assert (
        _manifest_state(_run(home=tmp_path / "b", source=bundle_source))
        == "absent-on-bundle"
    )


def test_the_GENERATED_manifest_is_accepted_by_the_INSTALLER(tmp_path: Path):
    """Closes the loop between the two halves of this change.

    The fixture above writes its own manifest, so it proves the installer reads
    THAT format. It does not prove codex-skill-sync.py WRITES that format. This
    copies a real generated bundle out of the checkout and installs from it: if
    the generator and the reader ever disagree on the format, every bundled host
    refuses every helper, and only a test spanning both would see it.
    """
    generated = ROOT / "codex" / "skills" / "flow-doctor"
    if not (generated / "scripts" / MANIFEST_NAME).is_file():
        pytest.skip(f"no generated manifest at {generated} - run codex-skill-sync.py --write")
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "SKILL.md").write_bytes((generated / "SKILL.md").read_bytes())
    if (generated / "PROVENANCE.md").is_file():
        (bundle / "PROVENANCE.md").write_bytes((generated / "PROVENANCE.md").read_bytes())
    import shutil

    shutil.copytree(generated / "scripts", bundle / "scripts")
    if (generated / "lib").is_dir():
        shutil.copytree(generated / "lib", bundle / "lib")
    proc = _run(home=tmp_path / "home", source=bundle / "scripts")
    assert _manifest_state(proc) == "verified", (
        "the generated manifest was not accepted by the installer - the writer "
        "and the reader disagree on the format"
    )
    assert _verdict(proc) == "installed"


def test_a_failing_digest_tool_is_UNVERIFIABLE_not_TAMPERED(
    tmp_path: Path, bundle_source: Path
):
    """Counter-model review (codex, MEDIUM), reproduced before fixing.

    `_digest_of` swallowed its exit status, so an unreadable file or a failing
    digest executable produced an empty string, compared unequal to every
    recorded digest, and reported `tampered` with exit 5 over an INTACT bundle.
    That is a false accusation AND the exact collapse this change exists to
    prevent: "the bytes disagree" and "I could not ask" are different facts.
    """
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for tool in ("sha256sum", "shasum"):
        stub = fake_bin / tool
        stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        stub.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
    env["FLOW_HELPERS_HOME"] = str(tmp_path / "home")
    env["FLOW_HELPERS_SOURCE"] = str(bundle_source)
    proc = subprocess.run(
        [str(INSTALLER)], check=False, capture_output=True, text=True, env=env
    )

    assert _verdict(proc) == "unverifiable-source", proc.stdout + proc.stderr
    assert proc.returncode == 6
    assert _installed(tmp_path / "home") == []


def test_a_truncated_digest_is_not_compared(tmp_path: Path, bundle_source: Path):
    """The other direction of the same fix.

    A tool that succeeds but prints something that is not a digest must not have
    its output compared either - it would differ from the recorded value and
    read as tampering for a reason that is not tampering.
    """
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for tool in ("sha256sum", "shasum"):
        stub = fake_bin / tool
        stub.write_text("#!/bin/sh\necho 'deadbeef  x'\n", encoding="utf-8")
        stub.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
    env["FLOW_HELPERS_HOME"] = str(tmp_path / "home")
    env["FLOW_HELPERS_SOURCE"] = str(bundle_source)
    proc = subprocess.run(
        [str(INSTALLER)], check=False, capture_output=True, text=True, env=env
    )

    assert _verdict(proc) == "unverifiable-source", proc.stdout + proc.stderr
    assert proc.returncode == 6


@pytest.mark.skipif(shutil.which("bash") is None, reason="installer requires bash")
def test_checkout_engine_dependency_reaches_preflight_and_cli(tmp_path: Path):
    """Use preflight's real engine requirement, not a copy of HELPERS."""
    home = tmp_path / "host"
    proc = _run(home=home, source=ROOT / "scripts")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _verdict(proc) == "installed"
    env = {**os.environ, "HOME": str(home)}
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    observer = home / ".claude/scripts/flow-preflight.py"
    check = subprocess.run(
        [sys.executable, str(observer), "--json", "--harness", "claude", "--checks", "engine"],
        cwd=tmp_path, env=env, capture_output=True, text=True, check=False,
    )
    assert check.returncode == 0, check.stdout + check.stderr
    report = json.loads(check.stdout)
    assert report["selected_checks"] == ["engine"]
    assert [(item["id"], item["status"]) for item in report["checks"]] == [("engine", "ok")]
    fixture = tmp_path / "state.json"
    fixture.write_text(json.dumps({"repository": "fixture/project", "issues": []}))
    engine = home / ".claude/scripts/project-next.py"
    run = subprocess.run(
        [sys.executable, str(engine), "--input", str(fixture), "--json"],
        cwd=tmp_path, env=env, capture_output=True, text=True, check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert json.loads(run.stdout)["repository"] == "fixture/project"


@pytest.mark.skipif(shutil.which("bash") is None, reason="installer requires bash")
def test_preflight_detects_installer_omitting_its_required_engine(tmp_path: Path, monkeypatch):
    """Committed negative control: successful helper install is not readiness."""
    source = INSTALLER.read_text()
    required = _preflight_claude_script_names()
    for name in required:
        assert f"    {name}\n" in source
    blind = tmp_path / "blind-installer.sh"
    for name in required:
        source = source.replace(f"    {name}\n", "", 1)
    blind.write_text(source)
    blind.chmod(0o755)
    monkeypatch.setattr("tests.test_flow_helpers_install.INSTALLER", blind)
    home = tmp_path / "host"
    proc = _run(home=home, source=ROOT / "scripts")
    assert proc.returncode == 0 and _verdict(proc) == "installed"
    assert not (home / ".claude/scripts/project-next.py").exists()
    check = subprocess.run(
        [sys.executable, str(home / ".claude/scripts/flow-preflight.py"),
         "--json", "--harness", "claude", "--checks", "engine"],
        cwd=tmp_path, env={**os.environ, "HOME": str(home)},
        capture_output=True, text=True, check=False,
    )
    assert check.returncode == 1, check.stdout + check.stderr
    assert json.loads(check.stdout)["checks"][0]["status"] == "missing"


def _preflight_claude_script_names() -> set[str]:
    """Derive literal home / '.claude/scripts/...' dependencies in the observer."""
    tree = ast.parse((ROOT / "scripts/flow-preflight.py").read_text())
    paths = {
        Path(node.right.value).name
        for node in ast.walk(tree)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
        and isinstance(node.left, ast.Name) and node.left.id == "home"
        and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str)
        and node.right.value.startswith(".claude/scripts/")
    }
    assert paths, "preflight Claude script-path extraction found nothing; update the extractor"
    return paths


def test_preflight_claude_script_paths_are_in_the_installer():
    required = _preflight_claude_script_names()
    assert required <= set(installer_helper_names()), f"uninstalled preflight paths: {required - set(HELPERS)}"


# --- Sibling files an installed helper loads (issue #2021) ------------------
# `gh-pr-merge.sh` execs `gh-pr-merge-coordination.py` from its OWN directory.
# The installer's curated array omitted it, so an installed merger under
# coordination admission found no coordinator and exited 75 on every merge,
# while `--check` reported ok (it checks only its own array). The coordination
# tests could not see it: they copy the coordinator beside the merger by hand.
# This pin derives the dependency from the helpers' text instead.

# A variable assigned from the script's own location: `dirname "${BASH_SOURCE[0]}"`,
# `dirname "$0"` or `dirname "$SELF"` (SELF being the script path).
_SELF_DIR_ASSIGN = re.compile(
    r'^\s*(?:local\s+)?(\w+)=.*dirname\s+"?\$(?:\{BASH_SOURCE\[0\]\}|0|SELF|\{0\})',
    re.MULTILINE,
)
_SIBLING_REF = r'\$\{{?{var}\}}?/([A-Za-z0-9_.-]+\.(?:sh|py|json))'


def _sibling_references(text: str) -> set[str]:
    """Files a helper reaches through a directory derived from its own path.

    Coverage is syntactic: a variable assigned from `dirname` of the script's
    own path, then `$var/<file>.{sh,py,json}` on a non-comment line. A helper
    that reaches a sibling any other way is not seen; the real-merger pin below
    is what proves the one known dependency IS seen.
    """
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    found: set[str] = set()
    for var in set(_SELF_DIR_ASSIGN.findall(code)):
        found.update(re.findall(_SIBLING_REF.format(var=re.escape(var)), code))
    return found


def _missing_siblings(helpers: list[str], read) -> dict[str, set[str]]:
    installed = set(helpers)
    missing: dict[str, set[str]] = {}
    for name in helpers:
        if not name.endswith(".sh"):
            continue
        gap = _sibling_references(read(name)) - installed
        if gap:
            missing[name] = gap
    return missing


# Siblings that are deliberately NOT installed, each with why the helper
# survives without them. An entry here is a reviewed decision, not a silencer.
_UNINSTALLED_SIBLINGS_OK = {
    # Advisory provenance line only; the registry resolves its own symlink
    # (readlink -f) and falls back to ~/.claude/scripts/ - no verdict moves.
    ("flow-wave-registry.sh", "toolchain-provenance.sh"),
}


def test_every_sibling_an_installed_helper_loads_is_installed():
    missing = _missing_siblings(HELPERS, lambda n: (ROOT / "scripts" / n).read_text())
    unexplained = {
        name: sorted(f for f in files if (name, f) not in _UNINSTALLED_SIBLINGS_OK)
        for name, files in missing.items()
    }
    unexplained = {k: v for k, v in unexplained.items() if v}
    assert not unexplained, (
        "installed helpers load siblings the installer does not install "
        f"(add them to HELPERS in flow-helpers-install.sh): {unexplained}"
    )


def test_the_sibling_scan_can_report_a_missing_sibling():
    # Negative control: the scan above passing is only evidence if it can fail.
    fake = {
        "merger.sh": (
            '_coordination_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\n'
            'exec python3 "$_coordination_dir/coordinator.py" run\n'
            'cat "$WAVE_DIR/verdicts.json"\n'
        ),
    }
    assert _missing_siblings(["merger.sh"], fake.__getitem__) == {"merger.sh": {"coordinator.py"}}
    assert _missing_siblings(["merger.sh", "coordinator.py"], fake.__getitem__) == {}


def test_the_sibling_scan_ignores_comment_examples():
    text = (
        'D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"\n'
        '# Example: "$D/neighbour.py" is what a caller might add\n'
        'exec python3 "$D/real.py"\n'
    )
    assert _sibling_references(text) == {"real.py"}


def test_the_sibling_scan_sees_the_real_merger_dependency():
    # The population pin: green above means nothing if the scan stopped seeing
    # the one real dependency this pin exists for.
    merger = (ROOT / "scripts" / "gh-pr-merge.sh").read_text()
    assert "gh-pr-merge-coordination.py" in _sibling_references(merger)
    without = [h for h in HELPERS if h != "gh-pr-merge-coordination.py"]
    assert len(without) == len(HELPERS) - 1
    missing = _missing_siblings(without, lambda n: (ROOT / "scripts" / n).read_text())
    assert "gh-pr-merge-coordination.py" in missing.get("gh-pr-merge.sh", set())


def test_checkout_install_with_tracked_modes_checks_ok(tmp_path: Path):
    # The symlink lane keeps the checkout's tracked modes, and --check requires
    # every non-JSON helper to be executable. A helper tracked 100644 is
    # installed, then reported stale forever (#2021 counter-model review).
    checkout = tmp_path / "cpp"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "lib").mkdir(parents=True)
    (checkout / ".claude" / "commands").mkdir(parents=True)
    (checkout / "CLAUDE.md").write_text("# CPP\n")
    for name in HELPERS:
        src = ROOT / "scripts" / name
        dest = checkout / "scripts" / name
        dest.write_bytes(src.read_bytes())
        dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
    for paired in (
        "claude_run.py", "claude_run.MANIFEST.sha256",
        "agy_run.py", "agy_run.MANIFEST.sha256",
        "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
        "qwen_run.py", "qwen_run.MANIFEST.sha256",
    ):
        (checkout / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
    shutil.copytree(ROOT / "lib" / "counter_model", checkout / "lib" / "counter_model")
    home = tmp_path / "home"
    assert _run(home=home, source=checkout / "scripts").returncode == 0
    check = _run("--check", home=home, source=checkout / "scripts")
    assert _verdict(check) == "ok", check.stdout


@pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("python3") is None,
    reason="the installed merger needs bash and python3",
)
@pytest.mark.parametrize(
    "coordinator_present,scenario,expected",
    [(True, "success", 0), (True, "release-unconfirmed", 75), (False, "success", 75)],
)
def test_installed_merger_runs_the_coordinated_lifecycle(
    tmp_path: Path, plugin_source: Path, monkeypatch, coordinator_present, scenario, expected
):
    from tests import test_gh_pr_merge as merge
    from tests import test_gh_pr_merge_coordination as coordination

    home = tmp_path / "home"
    assert _run(home=home, source=plugin_source).returncode == 0
    installed = home / ".claude" / "scripts"
    if not coordinator_present:
        (installed / "gh-pr-merge-coordination.py").unlink()
        assert not (installed / "gh-pr-merge-coordination.py").exists()
    monkeypatch.setattr(merge, "SCRIPT", installed / "gh-pr-merge.sh")
    run = tmp_path / "case"
    run.mkdir()
    result, calls = coordination.invoke(run, scenario)
    assert result.returncode == expected, result.stderr
    if coordinator_present:
        coordination.assert_barrier_order(calls)
        assert "GH_PR_MERGE_MAIN_CI: success" in result.stdout
        if scenario == "release-unconfirmed":
            assert "wait (release unconfirmed)" in result.stderr
    else:
        assert result.returncode == 75, result.stderr
        assert "coordinator runtime unavailable" in result.stderr
        assert "merge" not in coordination.actions(calls), "no merge without the coordinator"


def _make_flow_auto_bundle(tmp_path: Path) -> Path:
    from tests.test_codex_skill_sync import codex_skill_sync

    command = codex_skill_sync.SOURCE_ROOT / "flow" / "auto.md"
    bundle = tmp_path / "flow-auto"
    for relative, contents in codex_skill_sync.generate_skill(command, "flow", {}).items():
        destination = bundle / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(contents, encoding="utf-8")
    return bundle


@pytest.mark.parametrize(
    "defect",
    [
        "missing-codex-module",
        "missing-package",
        "extra-module",
        "corrupted-codex-module",
        "missing-lib-manifest",
    ],
)
def test_incomplete_or_extra_counter_model_lib_in_bundle_is_refused(tmp_path: Path, defect: str):
    """Codex Pass 1 #2 + Pass 2 #2 (#1929): a bundle shipping counter-model-receipt.py with
    missing, corrupted, unlisted, or unmanifested lib/counter_model/ files must fail closed
    on both install and --check, never installing partially."""
    bundle = _make_flow_auto_bundle(tmp_path)
    lib_dir = bundle / "lib" / "counter_model"
    assert (lib_dir / "codex.py").is_file(), "precondition: generated bundle includes lib/counter_model/codex.py"
    assert (lib_dir / "MANIFEST.sha256").is_file(), (
        "precondition: generated bundle includes lib/counter_model/MANIFEST.sha256"
    )
    if defect == "missing-codex-module":
        (lib_dir / "codex.py").unlink()
    elif defect == "missing-package":
        shutil.rmtree(lib_dir)
    elif defect == "corrupted-codex-module":
        (lib_dir / "codex.py").write_text("# truncated\n", encoding="utf-8")
    elif defect == "missing-lib-manifest":
        (lib_dir / "MANIFEST.sha256").unlink()
    else:
        (lib_dir / "rogue.py").write_text("# unlisted\n", encoding="utf-8")

    home = tmp_path / "home"
    proc = _run(home=home, source=bundle / "scripts")
    assert proc.returncode == 5, proc.stdout + proc.stderr
    assert _verdict(proc) == "tampered"
    assert "TAMPERED lib/counter_model/" in proc.stderr
    assert not (home / ".claude" / "scripts" / "counter-model-receipt.py").exists()

    checked = _run("--check", home=home, source=bundle / "scripts")
    assert checked.returncode == 5, checked.stdout + checked.stderr
    assert _verdict(checked) == "tampered"
    assert "TAMPERED lib/counter_model/" in checked.stderr


def test_check_detects_missing_installed_counter_model_lib_module(tmp_path: Path):
    """--check must detect a missing installed lib/counter_model/ module and report missing."""
    bundle = _make_flow_auto_bundle(tmp_path)
    home = tmp_path / "home"
    installed = _run(home=home, source=bundle / "scripts")
    assert installed.returncode == 0, installed.stdout + installed.stderr
    assert _verdict(installed) == "installed"
    assert _run("--check", home=home, source=bundle / "scripts").returncode == 0

    (home / ".claude" / "lib" / "counter_model" / "codex.py").unlink()
    checked = _run("--check", home=home, source=bundle / "scripts")
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert _verdict(checked) == "missing"
    assert "MISSING lib/counter_model/codex.py" in checked.stdout


def test_plugin_source_missing_counter_model_lib_fails_closed(tmp_path: Path, plugin_source: Path):
    """Codex Pass 2 finding #3: even without a bundle manifest, missing lib/counter_model/codex.py
    fails closed BEFORE touching the destination, preserving any existing working install."""
    home = tmp_path / "home"
    first = _run(home=home, source=plugin_source)
    assert first.returncode == 0, first.stdout + first.stderr
    original_helper = (home / ".claude" / "scripts" / "flow-start-resolve.sh").read_bytes()
    original_codex = (home / ".claude" / "lib" / "counter_model" / "codex.py").read_bytes()

    # Mutate a helper AND drop codex.py from the legacy source; existing install must stay untouched.
    (plugin_source / "flow-start-resolve.sh").write_bytes(original_helper + b"\n# mutated-in-broken-source\n")
    (plugin_source.parent / "lib" / "counter_model" / "codex.py").unlink()

    proc = _run(home=home, source=plugin_source)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert _verdict(proc) == "error"
    assert "codex.py missing" in proc.stderr
    assert (home / ".claude" / "scripts" / "flow-start-resolve.sh").read_bytes() == original_helper
    assert (home / ".claude" / "lib" / "counter_model" / "codex.py").read_bytes() == original_codex


def test_plugin_source_missing_claude_run_lib_and_check_missing_installed(
    tmp_path: Path, plugin_source: Path
):
    """Plugin/bundle installs copy lib/claude_run.py + manifest and detect removal on --check (#2061)."""
    home = tmp_path / "home"
    proc = _run(home=home, source=plugin_source)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    installed_lib = home / ".claude" / "lib" / "claude_run.py"
    installed_manifest = home / ".claude" / "lib" / "claude_run.MANIFEST.sha256"
    assert installed_lib.is_file()
    assert installed_manifest.is_file()
    installed_lib.unlink()
    checked = _run("--check", home=home, source=plugin_source)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert _verdict(checked) == "missing"
    assert "MISSING lib/claude_run.py" in checked.stdout

    # Re-install then delete source lib/claude_run.py -> fails closed without mutating target.
    assert _run(home=home, source=plugin_source).returncode == 0
    original = installed_lib.read_bytes()
    (plugin_source.parent / "lib" / "claude_run.py").unlink()
    failed = _run(home=home, source=plugin_source)
    assert failed.returncode == 2, failed.stdout + failed.stderr
    assert _verdict(failed) == "error"
    assert installed_lib.read_bytes() == original


@pytest.mark.parametrize(
    "defect",
    ["missing-module", "tampered-module", "missing-manifest", "missing-provenance"],
)
def test_incomplete_or_tampered_agy_run_lib_in_bundle_is_refused(
    tmp_path: Path, bundle_source: Path, defect: str
):
    """#2064: missing, tampered, or unmanifested lib/agy_run.py in a bundle fails closed."""
    src = bundle_source
    bundle = src.parent
    lib_dir = bundle / "lib"
    assert (lib_dir / "agy_run.py").is_file()
    assert (lib_dir / "agy_run.MANIFEST.sha256").is_file()
    if defect == "missing-module":
        (lib_dir / "agy_run.py").unlink()
    elif defect == "tampered-module":
        (lib_dir / "agy_run.py").write_text("# tampered\n", encoding="utf-8")
    elif defect == "missing-manifest":
        (lib_dir / "agy_run.MANIFEST.sha256").unlink()
    elif defect == "missing-provenance":
        prov = (bundle / "PROVENANCE.md").read_text(encoding="utf-8")
        (bundle / "PROVENANCE.md").write_text(
            prov.replace("- `lib/agy_run.py`\n", ""), encoding="utf-8"
        )
    home = tmp_path / "home"
    proc = _run(home=home, source=src)
    assert proc.returncode == 5, proc.stdout + proc.stderr
    assert _verdict(proc) == "tampered"
    assert "TAMPERED lib/agy_run" in proc.stderr
    assert not (home / ".claude" / "lib" / "agy_run.py").exists()


@pytest.mark.parametrize(
    "defect",
    ["missing-module", "tampered-module", "missing-manifest", "missing-provenance"],
)
def test_incomplete_or_tampered_qwen_run_lib_in_bundle_is_refused(
    tmp_path: Path, bundle_source: Path, defect: str
):
    """#2079 Pass 2 #5: missing, tampered, or unmanifested lib/qwen_run.py in a bundle fails closed."""
    src = bundle_source
    bundle = src.parent
    lib_dir = bundle / "lib"
    assert (lib_dir / "qwen_run.py").is_file()
    assert (lib_dir / "qwen_run.MANIFEST.sha256").is_file()
    if defect == "missing-module":
        (lib_dir / "qwen_run.py").unlink()
    elif defect == "tampered-module":
        (lib_dir / "qwen_run.py").write_text("# tampered\n", encoding="utf-8")
    elif defect == "missing-manifest":
        (lib_dir / "qwen_run.MANIFEST.sha256").unlink()
    elif defect == "missing-provenance":
        prov = (bundle / "PROVENANCE.md").read_text(encoding="utf-8")
        (bundle / "PROVENANCE.md").write_text(
            prov.replace("- `lib/qwen_run.py`\n", ""), encoding="utf-8"
        )
    home = tmp_path / "home"
    proc = _run(home=home, source=src)
    assert proc.returncode == 5, proc.stdout + proc.stderr
    assert _verdict(proc) == "tampered"
    assert "TAMPERED lib/qwen_run" in proc.stderr
    assert not (home / ".claude" / "lib" / "qwen_run.py").exists()


def test_plugin_source_missing_agy_run_lib_and_check_missing_installed(
    tmp_path: Path, plugin_source: Path
):
    """#2064: plugin copies lib/agy_run.py + manifest, --check flags missing, absent fails closed."""
    home = tmp_path / "home"
    proc = _run(home=home, source=plugin_source)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    installed_lib = home / ".claude" / "lib" / "agy_run.py"
    assert installed_lib.is_file()
    assert (home / ".claude" / "lib" / "agy_run.MANIFEST.sha256").is_file()
    installed_lib.unlink()
    checked = _run("--check", home=home, source=plugin_source)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert _verdict(checked) == "missing"
    assert "MISSING lib/agy_run.py" in checked.stdout

    assert _run(home=home, source=plugin_source).returncode == 0
    original = installed_lib.read_bytes()
    (plugin_source.parent / "lib" / "agy_run.py").unlink()
    failed = _run(home=home, source=plugin_source)
    assert failed.returncode == 2, failed.stdout + failed.stderr
    assert _verdict(failed) == "error"
    assert installed_lib.read_bytes() == original


def test_plugin_source_missing_qwen_run_lib_and_check_missing_installed(
    tmp_path: Path, plugin_source: Path
):
    """#2079 Pass 2 #5: plugin copies lib/qwen_run.py, --check flags missing, absent fails closed."""
    home = tmp_path / "home"
    proc = _run(home=home, source=plugin_source)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    installed_lib = home / ".claude" / "lib" / "qwen_run.py"
    assert installed_lib.is_file()
    installed_lib.unlink()
    checked = _run("--check", home=home, source=plugin_source)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert _verdict(checked) == "missing"
    assert "MISSING lib/qwen_run.py" in checked.stdout

    # Re-install then delete source lib/qwen_run.py -> fails closed without mutating target
    assert _run(home=home, source=plugin_source).returncode == 0
    original = installed_lib.read_bytes()
    (plugin_source.parent / "lib" / "qwen_run.py").unlink()
    failed = _run(home=home, source=plugin_source)
    assert failed.returncode == 2, failed.stdout + failed.stderr
    assert _verdict(failed) == "error"
    assert installed_lib.read_bytes() == original


@pytest.mark.parametrize("missing_file", ["claude_run.py", "claude_run.MANIFEST.sha256"])
def test_checkout_source_missing_claude_run_lib_or_manifest_fails_closed(
    tmp_path: Path, missing_file: str
):
    """Checkout symlink install and --check require lib/claude_run.py and manifest (#2061)."""
    checkout = tmp_path / "cpp"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "lib").mkdir(parents=True)
    (checkout / ".claude" / "commands").mkdir(parents=True)
    (checkout / "CLAUDE.md").write_text("# CPP\n", encoding="utf-8")
    for name in HELPERS:
        src = ROOT / "scripts" / name
        dest = checkout / "scripts" / name
        dest.write_bytes(src.read_bytes())
        dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
    for paired in (
        "claude_run.py", "claude_run.MANIFEST.sha256",
        "agy_run.py", "agy_run.MANIFEST.sha256",
        "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
        "qwen_run.py", "qwen_run.MANIFEST.sha256",
    ):
        (checkout / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
    shutil.copytree(ROOT / "lib" / "counter_model", checkout / "lib" / "counter_model")

    (checkout / "lib" / missing_file).unlink()
    home = tmp_path / "home"
    proc = _run(home=home, source=checkout / "scripts")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert _verdict(proc) == "error"
    assert missing_file in proc.stderr
    assert not (home / ".claude" / "scripts" / "claude-run.py").exists()

    checked = _run("--check", home=home, source=checkout / "scripts")
    assert checked.returncode == 2, checked.stdout + checked.stderr
    assert _verdict(checked) == "error"
    assert missing_file in checked.stderr


@pytest.mark.parametrize("missing_file", ["agy_run.py", "agy_run.MANIFEST.sha256"])
def test_checkout_source_missing_agy_run_lib_or_manifest_fails_closed(
    tmp_path: Path, missing_file: str
):
    """#2064: checkout symlink install and --check require lib/agy_run.py and manifest."""
    checkout = tmp_path / "cpp"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "lib").mkdir(parents=True)
    (checkout / ".claude" / "commands").mkdir(parents=True)
    (checkout / "CLAUDE.md").write_text("# CPP\n", encoding="utf-8")
    for name in HELPERS:
        src = ROOT / "scripts" / name
        dest = checkout / "scripts" / name
        dest.write_bytes(src.read_bytes())
        dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
    for paired in (
        "claude_run.py", "claude_run.MANIFEST.sha256",
        "agy_run.py", "agy_run.MANIFEST.sha256",
        "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
        "qwen_run.py", "qwen_run.MANIFEST.sha256",
    ):
        (checkout / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
    shutil.copytree(ROOT / "lib" / "counter_model", checkout / "lib" / "counter_model")

    (checkout / "lib" / missing_file).unlink()
    home = tmp_path / "home"
    proc = _run(home=home, source=checkout / "scripts")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert _verdict(proc) == "error"
    assert missing_file in proc.stderr
    assert not (home / ".claude" / "scripts" / "agy-run.py").exists()

    checked = _run("--check", home=home, source=checkout / "scripts")
    assert checked.returncode == 2, checked.stdout + checked.stderr
    assert _verdict(checked) == "error"
    assert missing_file in checked.stderr


@pytest.mark.parametrize("missing_file", ["qwen_run.py", "qwen_run.MANIFEST.sha256"])
def test_checkout_source_missing_qwen_run_lib_or_manifest_fails_closed(
    tmp_path: Path, missing_file: str
):
    """#2079 Pass 3 #3: checkout symlink install and --check require lib/qwen_run.py and manifest."""
    checkout = tmp_path / "cpp"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "lib").mkdir(parents=True)
    (checkout / ".claude" / "commands").mkdir(parents=True)
    (checkout / "CLAUDE.md").write_text("# CPP\n", encoding="utf-8")
    for name in HELPERS:
        src = ROOT / "scripts" / name
        dest = checkout / "scripts" / name
        dest.write_bytes(src.read_bytes())
        dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
    for paired in (
        "claude_run.py", "claude_run.MANIFEST.sha256",
        "agy_run.py", "agy_run.MANIFEST.sha256",
        "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
        "qwen_run.py", "qwen_run.MANIFEST.sha256",
    ):
        (checkout / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
    shutil.copytree(ROOT / "lib" / "counter_model", checkout / "lib" / "counter_model")

    (checkout / "lib" / missing_file).unlink()
    home = tmp_path / "home"
    proc = _run(home=home, source=checkout / "scripts")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert _verdict(proc) == "error"
    assert missing_file in proc.stderr
    assert not (home / ".claude" / "scripts" / "qwen-run.py").exists()

    checked = _run("--check", home=home, source=checkout / "scripts")
    assert checked.returncode == 2, checked.stdout + checked.stderr
    assert _verdict(checked) == "error"
    assert missing_file in checked.stderr


@pytest.mark.parametrize("defect", ["missing-lib", "missing-manifest", "stale-lib"])
def test_checkout_check_from_intact_checkout_b_detects_broken_installed_agy_checkout_a(
    tmp_path: Path, defect: str
):
    """#2064: checking from intact checkout B inspects installed agy-run.py's resolved checkout A lib."""

    def _make_checkout(name: str) -> Path:
        co = tmp_path / name
        (co / "scripts").mkdir(parents=True)
        (co / "lib").mkdir(parents=True)
        (co / ".claude" / "commands").mkdir(parents=True)
        (co / "CLAUDE.md").write_text("# CPP\n", encoding="utf-8")
        for helper in HELPERS:
            src = ROOT / "scripts" / helper
            dest = co / "scripts" / helper
            dest.write_bytes(src.read_bytes())
            dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
        for paired in (
            "claude_run.py", "claude_run.MANIFEST.sha256",
            "agy_run.py", "agy_run.MANIFEST.sha256",
            "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
            "qwen_run.py", "qwen_run.MANIFEST.sha256",
        ):
            (co / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
        shutil.copytree(ROOT / "lib" / "counter_model", co / "lib" / "counter_model")
        return co

    checkout_a = _make_checkout("checkout-a")
    checkout_b = _make_checkout("checkout-b")
    home = tmp_path / "home"
    installed = _run(home=home, source=checkout_a / "scripts")
    assert installed.returncode == 0, installed.stdout + installed.stderr
    baseline = _run("--check", home=home, source=checkout_b / "scripts")
    assert baseline.returncode == 0 and _verdict(baseline) == "ok", baseline.stdout + baseline.stderr

    if defect == "missing-lib":
        (checkout_a / "lib" / "agy_run.py").unlink()
        expected_verdict, expected_line = "missing", "MISSING lib/agy_run.py"
    elif defect == "missing-manifest":
        (checkout_a / "lib" / "agy_run.MANIFEST.sha256").unlink()
        expected_verdict, expected_line = "missing", "MISSING lib/agy_run.MANIFEST.sha256"
    else:
        (checkout_a / "lib" / "agy_run.py").write_text(
            (checkout_a / "lib" / "agy_run.py").read_text(encoding="utf-8") + "\n# drift\n",
            encoding="utf-8",
        )
        expected_verdict, expected_line = "stale", "STALE lib/agy_run.py"

    checked = _run("--check", home=home, source=checkout_b / "scripts")
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert _verdict(checked) == expected_verdict, checked.stdout + checked.stderr
    assert expected_line in checked.stdout, checked.stdout


@pytest.mark.parametrize("runner_kind", ["claude", "qwen"])
@pytest.mark.parametrize("defect", ["missing-lib", "missing-manifest", "stale-lib"])
def test_checkout_check_from_intact_checkout_b_detects_broken_installed_checkout_a(
    tmp_path: Path, runner_kind: str, defect: str
):
    """Checking from intact checkout B must inspect installed claude-run.py / qwen-run.py's
    resolved checkout A paired lib and manifest, never reporting ok on a broken install (#2061, #2079)."""

    def _make_checkout(name: str) -> Path:
        co = tmp_path / name
        (co / "scripts").mkdir(parents=True)
        (co / "lib").mkdir(parents=True)
        (co / ".claude" / "commands").mkdir(parents=True)
        (co / "CLAUDE.md").write_text("# CPP\n", encoding="utf-8")
        for helper in HELPERS:
            src = ROOT / "scripts" / helper
            dest = co / "scripts" / helper
            dest.write_bytes(src.read_bytes())
            dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
        for paired in (
            "claude_run.py", "claude_run.MANIFEST.sha256",
            "agy_run.py", "agy_run.MANIFEST.sha256",
            "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
            "qwen_run.py", "qwen_run.MANIFEST.sha256",
        ):
            (co / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
        shutil.copytree(ROOT / "lib" / "counter_model", co / "lib" / "counter_model")
        return co

    checkout_a = _make_checkout("checkout-a")
    checkout_b = _make_checkout("checkout-b")
    home = tmp_path / "home"
    installed = _run(home=home, source=checkout_a / "scripts")
    assert installed.returncode == 0, installed.stdout + installed.stderr
    baseline = _run("--check", home=home, source=checkout_b / "scripts")
    assert baseline.returncode == 0 and _verdict(baseline) == "ok", baseline.stdout + baseline.stderr

    mod_name = f"{runner_kind}_run.py"
    man_name = f"{runner_kind}_run.MANIFEST.sha256"
    if defect == "missing-lib":
        (checkout_a / "lib" / mod_name).unlink()
        expected_verdict, expected_line = "missing", f"MISSING lib/{mod_name}"
    elif defect == "missing-manifest":
        (checkout_a / "lib" / man_name).unlink()
        expected_verdict, expected_line = "missing", f"MISSING lib/{man_name}"
    else:
        (checkout_a / "lib" / mod_name).write_text(
            (checkout_a / "lib" / mod_name).read_text(encoding="utf-8") + "\n# drift\n",
            encoding="utf-8",
        )
        expected_verdict, expected_line = "stale", f"STALE lib/{mod_name}"

    checked = _run("--check", home=home, source=checkout_b / "scripts")
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert _verdict(checked) == expected_verdict, checked.stdout + checked.stderr
    assert expected_line in checked.stdout, checked.stdout


@pytest.mark.parametrize(
    "defect",
    ["missing-adapter", "missing-cm-manifest", "tampered-adapter"],
)
def test_checkout_check_from_intact_checkout_b_detects_broken_counter_model_in_checkout_a(
    tmp_path: Path, defect: str
):
    """Codex Pass 7 HIGH (#2061): removing or mutating lib/counter_model/ in checkout A must
    fail --check from intact checkout B (and fail checkout install preflight), never report ok."""

    def _make_checkout(name: str) -> Path:
        co = tmp_path / name
        (co / "scripts").mkdir(parents=True)
        (co / "lib").mkdir(parents=True)
        (co / ".claude" / "commands").mkdir(parents=True)
        (co / "CLAUDE.md").write_text("# CPP\n", encoding="utf-8")
        for helper in HELPERS:
            src = ROOT / "scripts" / helper
            dest = co / "scripts" / helper
            dest.write_bytes(src.read_bytes())
            dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
        for paired in (
            "claude_run.py", "claude_run.MANIFEST.sha256",
            "agy_run.py", "agy_run.MANIFEST.sha256",
            "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
            "qwen_run.py", "qwen_run.MANIFEST.sha256",
        ):
            (co / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
        shutil.copytree(ROOT / "lib" / "counter_model", co / "lib" / "counter_model")
        return co

    checkout_a = _make_checkout("checkout-a")
    checkout_b = _make_checkout("checkout-b")
    home = tmp_path / "home"
    installed = _run(home=home, source=checkout_a / "scripts")
    assert installed.returncode == 0, installed.stdout + installed.stderr
    baseline = _run("--check", home=home, source=checkout_b / "scripts")
    assert baseline.returncode == 0 and _verdict(baseline) == "ok", baseline.stdout + baseline.stderr

    if defect == "missing-adapter":
        (checkout_a / "lib" / "counter_model" / "adapter.py").unlink()
        expected_verdict, expected_line = "missing", "MISSING lib/counter_model/adapter.py"
    elif defect == "missing-cm-manifest":
        (checkout_a / "lib" / "counter_model" / "MANIFEST.sha256").unlink()
        expected_verdict, expected_line = "missing", "MISSING lib/counter_model/MANIFEST.sha256"
    else:
        (checkout_a / "lib" / "counter_model" / "adapter.py").write_text(
            (checkout_a / "lib" / "counter_model" / "adapter.py").read_text(encoding="utf-8") + "\n# drift\n",
            encoding="utf-8",
        )
        expected_verdict, expected_line = "stale", "STALE lib/counter_model/adapter.py"

    checked = _run("--check", home=home, source=checkout_b / "scripts")
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert _verdict(checked) == expected_verdict, checked.stdout + checked.stderr
    assert expected_line in checked.stdout, checked.stdout

    # Installing directly from the broken checkout A must also fail closed before mutating target.
    fresh_home = tmp_path / "fresh-home"
    broken_install = _run(home=fresh_home, source=checkout_a / "scripts")
    assert broken_install.returncode == 2, broken_install.stdout + broken_install.stderr
    assert _verdict(broken_install) == "error", broken_install.stdout + broken_install.stderr
    assert not (fresh_home / ".claude" / "scripts" / "claude-run.py").exists()


def test_counter_model_verification_fails_closed_without_digest_tool(tmp_path: Path):
    """Codex Pass 8 HIGH (#2061): when both sha256sum and shasum are absent from PATH, both
    install and --check must fail closed with exit 6 (unverifiable-source), never ok."""
    checkout = tmp_path / "cpp"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "lib").mkdir(parents=True)
    (checkout / ".claude" / "commands").mkdir(parents=True)
    (checkout / "CLAUDE.md").write_text("# CPP\n", encoding="utf-8")
    for helper in HELPERS:
        src = ROOT / "scripts" / helper
        dest = checkout / "scripts" / helper
        dest.write_bytes(src.read_bytes())
        dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
    for paired in (
        "claude_run.py", "claude_run.MANIFEST.sha256",
        "agy_run.py", "agy_run.MANIFEST.sha256",
        "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
        "qwen_run.py", "qwen_run.MANIFEST.sha256",
    ):
        (checkout / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
    shutil.copytree(ROOT / "lib" / "counter_model", checkout / "lib" / "counter_model")

    # Install cleanly first while digest tools exist, then mutate adapter.py and strip digest tools.
    home = tmp_path / "home"
    assert _run(home=home, source=checkout / "scripts").returncode == 0
    (checkout / "lib" / "counter_model" / "adapter.py").write_text(
        (checkout / "lib" / "counter_model" / "adapter.py").read_text(encoding="utf-8") + "\n# drift\n",
        encoding="utf-8",
    )

    nodigest_bin = tmp_path / "nodigest-bin"
    nodigest_bin.mkdir()
    for tool in (
        "bash", "sh", "dirname", "basename", "readlink", "diff",
        "mkdir", "cp", "rm", "ln", "chmod", "grep", "awk",
    ):
        found = shutil.which(tool)
        if found:
            (nodigest_bin / tool).symlink_to(found)

    env = {
        "HOME": str(home),
        "PATH": str(nodigest_bin),
        "FLOW_HELPERS_HOME": str(home),
        "FLOW_HELPERS_SOURCE": str(checkout / "scripts"),
    }
    assert shutil.which("sha256sum", path=env["PATH"]) is None, "fixture must lack sha256sum"
    assert shutil.which("shasum", path=env["PATH"]) is None, "fixture must lack shasum"
    bash_path = shutil.which("bash") or "/bin/bash"
    for extra_args in ([], ["--check"]):
        proc = subprocess.run(
            [bash_path, str(INSTALLER), *extra_args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 6, (extra_args, proc.stdout, proc.stderr)
        assert _verdict(proc) == "unverifiable-source", (extra_args, proc.stdout, proc.stderr)


def test_external_symlinked_counter_model_dir_is_refused_by_install_and_check(tmp_path: Path):
    """Codex Pass 8 MEDIUM (#2061): moving lib/counter_model outside the checkout and symlinking
    it back must be refused by both --check (stale, exit 1) and install (error, exit 2)."""

    def _make_checkout(name: str) -> Path:
        co = tmp_path / name
        (co / "scripts").mkdir(parents=True)
        (co / "lib").mkdir(parents=True)
        (co / ".claude" / "commands").mkdir(parents=True)
        (co / "CLAUDE.md").write_text("# CPP\n", encoding="utf-8")
        for helper in HELPERS:
            src = ROOT / "scripts" / helper
            dest = co / "scripts" / helper
            dest.write_bytes(src.read_bytes())
            dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
        for paired in (
            "claude_run.py", "claude_run.MANIFEST.sha256",
            "agy_run.py", "agy_run.MANIFEST.sha256",
            "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
            "qwen_run.py", "qwen_run.MANIFEST.sha256",
        ):
            (co / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
        shutil.copytree(ROOT / "lib" / "counter_model", co / "lib" / "counter_model")
        return co

    checkout_a = _make_checkout("checkout-a")
    checkout_b = _make_checkout("checkout-b")
    home = tmp_path / "home"
    assert _run(home=home, source=checkout_a / "scripts").returncode == 0

    external_cm = tmp_path / "external-counter-model"
    shutil.move(str(checkout_a / "lib" / "counter_model"), str(external_cm))
    (checkout_a / "lib" / "counter_model").symlink_to(external_cm, target_is_directory=True)

    checked = _run("--check", home=home, source=checkout_b / "scripts")
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert _verdict(checked) == "stale", checked.stdout + checked.stderr
    assert "symlink" in checked.stdout.lower(), checked.stdout

    fresh_home = tmp_path / "fresh-home"
    failed_install = _run(home=fresh_home, source=checkout_a / "scripts")
    assert failed_install.returncode == 2, failed_install.stdout + failed_install.stderr
    assert _verdict(failed_install) == "error", failed_install.stdout + failed_install.stderr
    assert not (fresh_home / ".claude" / "scripts" / "claude-run.py").exists()


@pytest.mark.parametrize(
    "symlink_kind",
    [
        "claude-dir",
        "scripts-dir",
        "lib-dir",
        "counter-model-dir",
        "counter-model-adapter-file",
        "claude-run-lib-file",
    ],
)
def test_copied_install_refuses_destination_symlinks_without_external_writes(
    tmp_path: Path, plugin_source: Path, symlink_kind: str
):
    """Codex Pass 9 HIGH (#2061): copied install must refuse symlinked destination directories
    or files BEFORE mutating any target, leaving external targets completely untouched."""
    home = tmp_path / "home"
    home.mkdir()
    external_dir = tmp_path / "external-target"
    external_dir.mkdir()
    external_file = external_dir / "sentinel.py"
    external_file.write_text("# external-original\n", encoding="utf-8")

    if symlink_kind == "claude-dir":
        (home / ".claude").symlink_to(external_dir, target_is_directory=True)
    elif symlink_kind == "scripts-dir":
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "scripts").symlink_to(external_dir, target_is_directory=True)
    elif symlink_kind == "lib-dir":
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "lib").symlink_to(external_dir, target_is_directory=True)
    elif symlink_kind == "counter-model-dir":
        (home / ".claude" / "lib").mkdir(parents=True)
        (home / ".claude" / "lib" / "counter_model").symlink_to(
            external_dir, target_is_directory=True
        )
    elif symlink_kind == "counter-model-adapter-file":
        (home / ".claude" / "lib" / "counter_model").mkdir(parents=True)
        (home / ".claude" / "lib" / "counter_model" / "adapter.py").symlink_to(external_file)
    else:
        (home / ".claude" / "lib").mkdir(parents=True)
        (home / ".claude" / "lib" / "claude_run.py").symlink_to(external_file)

    proc = _run(home=home, source=plugin_source)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert _verdict(proc) == "error", proc.stdout + proc.stderr
    assert "symlink" in proc.stderr.lower(), proc.stderr
    # Zero writes to external directory or file, and zero helper files written into scripts/.
    assert sorted(p.name for p in external_dir.iterdir()) == ["sentinel.py"]
    assert external_file.read_text(encoding="utf-8") == "# external-original\n"
    if symlink_kind not in ("claude-dir", "scripts-dir"):
        assert not (home / ".claude" / "scripts" / "claude-run.py").exists()

    # --check must also never report ok on the symlinked destination.
    checked = _run("--check", home=home, source=plugin_source)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert _verdict(checked) in ("missing", "stale"), checked.stdout + checked.stderr


# --- the shared source fingerprint: one verifier, the loaders' grammar (#2227) ---


def _sf_checkout(path: Path) -> Path:
    """A checkout-shaped source (no bundle manifest), as in the tracked-modes test above."""
    (path / "scripts").mkdir(parents=True)
    (path / "lib").mkdir(parents=True)
    (path / ".claude" / "commands").mkdir(parents=True)
    (path / "CLAUDE.md").write_text("# CPP\n")
    for name in HELPERS:
        src = ROOT / "scripts" / name
        dest = path / "scripts" / name
        dest.write_bytes(src.read_bytes())
        dest.chmod(0o755 if os.access(src, os.X_OK) else 0o644)
    for paired in (
        "claude_run.py", "claude_run.MANIFEST.sha256",
        "agy_run.py", "agy_run.MANIFEST.sha256",
        "source_fingerprint.py", "source_fingerprint.MANIFEST.sha256",
        "qwen_run.py", "qwen_run.MANIFEST.sha256",
    ):
        (path / "lib" / paired).write_bytes((ROOT / "lib" / paired).read_bytes())
    shutil.copytree(ROOT / "lib" / "counter_model", path / "lib" / "counter_model")
    return path


def _loader_accepts(lib_dir: Path) -> bool:
    """What scripts/agy-run.py's own verifying loader says about the pair under ``lib_dir``."""
    probe = (
        "import importlib.util, sys\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "import lib\n"
        f"spec = importlib.util.spec_from_file_location('agy_run_cli', {str(ROOT / 'scripts' / 'agy-run.py')!r})\n"
        "cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)\n"
        "from pathlib import Path\n"
        "try:\n"
        f"    cli._load_verified_source_fingerprint(Path({str(lib_dir)!r}))\n"
        "except ImportError as exc:\n"
        "    print('REFUSED', exc)\n"
        "else:\n"
        "    print('LOADED')\n"
    )
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.startswith("LOADED")


def test_a_plugin_source_with_an_edited_shared_module_installs_nothing(tmp_path: Path, plugin_source: Path):
    """Codex #2227 single-PR pass 1: with no bundle manifest nothing compared the digest."""
    lib = plugin_source.parent / "lib"
    module = lib / "source_fingerprint.py"
    module.write_bytes(module.read_bytes() + b"\n# injected\n")
    assert not _loader_accepts(lib)  # precondition: the runners would refuse this pair
    home = tmp_path / "home"
    proc = _run(home=home, source=plugin_source)
    assert _verdict(proc) == "tampered", proc.stdout + proc.stderr
    assert "TAMPERED lib/source_fingerprint.py (lib/source_fingerprint.py digest mismatch" in proc.stderr
    assert proc.returncode == 5
    assert _installed(home) == []


@pytest.mark.parametrize(
    ("variant", "accepted"),
    [("single-space", False), ("extra-bare-line", True), ("no-final-newline", True),
     ("comment-line", True), ("two-rows", False),
     # Codex pass 2: one LF-only grammar - a bare CR is a byte, not a line break
     ("bare-cr-in-comment", True), ("crlf-row", False), ("whitespace-only-line", False),
     ("nul-in-row", False)],
)
def test_the_installer_and_the_loaders_agree_on_the_manifest_grammar(
    tmp_path: Path, plugin_source: Path, variant: str, accepted: bool
):
    """Codex #2227 single-PR pass 1: `read -r` accepted rows the loaders refuse."""
    lib = plugin_source.parent / "lib"
    manifest = lib / "source_fingerprint.MANIFEST.sha256"
    row = next(ln for ln in manifest.read_text().splitlines() if ln.endswith("  source_fingerprint.py"))
    digest = row.split()[0]
    text = {
        "single-space": f"{digest} source_fingerprint.py\n",
        "extra-bare-line": f"\n{row}\n\n",
        "no-final-newline": row,
        "comment-line": f"# the shared fingerprint\n{row}\n",
        "two-rows": f"{row}\n{row}\n",
        "bare-cr-in-comment": f"# note\runexpected\n{row}\n",
        "crlf-row": f"{row}\r\n",
        "whitespace-only-line": f" \n{row}\n",
        "nul-in-row": f"{row}\0\n",
    }[variant]
    manifest.write_bytes(text.encode())
    assert _loader_accepts(lib) is accepted  # the loader's verdict is the reference
    home = tmp_path / "home"
    proc = _run(home=home, source=plugin_source)
    assert (_verdict(proc) == "installed") is accepted, proc.stdout + proc.stderr


def test_check_verifies_the_shared_pair_under_every_installed_root(tmp_path: Path):
    """Codex #2227 single-PR pass 1: --check stopped at the first runner's root."""
    first = _sf_checkout(tmp_path / "cpp-a")
    second = _sf_checkout(tmp_path / "cpp-b")
    home = tmp_path / "home"
    assert _run(home=home, source=first / "scripts").returncode == 0
    assert _verdict(_run("--check", home=home, source=first / "scripts")) == "ok"  # precondition
    installed = home / ".claude" / "scripts" / "agy-run.py"
    assert installed.is_symlink()  # precondition: the checkout lane links its runners
    installed.unlink()
    installed.symlink_to(second / "scripts" / "agy-run.py")
    stale = second / "lib" / "source_fingerprint.py"
    stale.write_bytes(stale.read_bytes() + b"\n# drift\n")
    assert not _loader_accepts(second / "lib")  # precondition: the second runner would refuse
    check = _run("--check", home=home, source=first / "scripts")
    assert _verdict(check) != "ok", check.stdout
    assert "STALE lib/source_fingerprint.py (lib/source_fingerprint.py digest mismatch" in check.stdout
    assert str(second) in check.stdout


@pytest.mark.parametrize(("case", "verdict", "code"), [
    ("missing-module", "error", 2), ("symlinked-module", "error", 2), ("edited-module", "tampered", 5),
])
def test_a_plugin_sources_shared_pair_failures_are_classified_by_kind(
    tmp_path: Path, plugin_source: Path, case: str, verdict: str, code: int
):
    """Codex #2227 single-PR pass 2: an incomplete pair is an error (as each runner's own
    paired module is); a pair present but wrong is tampered. Documented, and pinned here."""
    module = plugin_source.parent / "lib" / "source_fingerprint.py"
    assert module.is_file()  # precondition: an intact pair to break
    if case == "missing-module":
        module.unlink()
    elif case == "symlinked-module":
        real = tmp_path / "elsewhere.py"
        real.write_bytes(module.read_bytes())
        module.unlink()
        module.symlink_to(real)
    else:
        module.write_bytes(module.read_bytes() + b"\n# injected\n")
    home = tmp_path / "home"
    proc = _run(home=home, source=plugin_source)
    assert _verdict(proc) == verdict, proc.stdout + proc.stderr
    assert proc.returncode == code
    assert _installed(home) == []


@pytest.mark.parametrize("mode", ["install", "check"])
def test_a_shared_pair_the_installer_cannot_check_is_unverifiable_not_tampered(
    tmp_path: Path, plugin_source: Path, mode: str
):
    """Native #2227 review: a failing `cmp` read as "holds a NUL byte", so tampered (exit 5); the
    check now counts NULs with `tr`, so a failing `tr` stands in for the tool that cannot run.
    "Could not ask" is unverifiable-source (exit 6) on install and unverifiable on --check."""
    if shutil.which("tr") is None:
        pytest.skip("tr is required to build the shim")
    home = tmp_path / "home"
    if mode == "check":
        assert _verdict(_run(home=home, source=plugin_source)) == "installed"  # precondition
    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "tr").write_text("#!/bin/sh\nexit 2\n")
    (shims / "tr").chmod(0o755)
    env_path = f"{shims}{os.pathsep}{os.environ['PATH']}"
    assert shutil.which("tr", path=env_path) == str(shims / "tr")  # precondition: the shim wins
    env = os.environ.copy()
    env.update(FLOW_HELPERS_HOME=str(home), FLOW_HELPERS_SOURCE=str(plugin_source), PATH=env_path)
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    args = [str(INSTALLER)] + (["--check"] if mode == "check" else [])
    proc = subprocess.run(args, check=False, capture_output=True, text=True, env=env)
    out = proc.stdout + proc.stderr
    assert "tampered" not in _verdict(proc) and "TAMPERED" not in out, out
    if mode == "install":
        assert _verdict(proc) == "unverifiable-source" and proc.returncode == 6, out
        assert "could not check lib/source_fingerprint.MANIFEST.sha256 for NUL bytes" in out
        assert _installed(home) == []
    else:
        assert _verdict(proc) == "unverifiable", out
        assert "UNVERIFIABLE lib/source_fingerprint.py (could not check" in proc.stdout


def test_a_bundle_the_installer_cannot_check_for_nul_is_unverifiable_not_tampered(
    tmp_path: Path, bundle_source: Path
):
    """Codex #2227 structural pass 1 MEDIUM: the bundle verifier reads a failing `tr` as
    "no NUL"; the pair check after it asks again, so the outcome is still unverifiable-source
    (exit 6) with nothing installed and nothing called tampered. Pinned here for a bundle."""
    if shutil.which("tr") is None:
        pytest.skip("tr is required to build the shim")
    home = tmp_path / "home"
    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "tr").write_text("#!/bin/sh\nexit 2\n")
    (shims / "tr").chmod(0o755)
    env_path = f"{shims}{os.pathsep}{os.environ['PATH']}"
    assert shutil.which("tr", path=env_path) == str(shims / "tr")  # precondition: the shim wins
    assert (bundle_source.parent / "PROVENANCE.md").is_file()  # precondition: the bundle verifier runs
    env = os.environ.copy()
    env.update(FLOW_HELPERS_HOME=str(home), FLOW_HELPERS_SOURCE=str(bundle_source), PATH=env_path)
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    proc = subprocess.run([str(INSTALLER)], check=False, capture_output=True, text=True, env=env)
    out = proc.stdout + proc.stderr
    assert _verdict(proc) == "unverifiable-source" and proc.returncode == 6, out
    assert "TAMPERED" not in out and _installed(home) == []

