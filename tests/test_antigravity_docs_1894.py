"""Documentation integrity and executable bounded walkthrough verification (#1894).

Verifies that:
1. Every script, control directory, committed receipt, and relative markdown
   link named in the #1894 AGY documentation resolves (with a negative check
   proving a broken relative link is rejected).
2. docs/ANTIGRAVITY_SETUP.md accurately states measured Option B paths, safe
   uninstall ordering, CPP_DEFER_SURFACES enforcement scope, and parity limits.
3. Every fenced bash block in docs/measurements/antigravity-walkthrough-1894.md
   executes verbatim in a disposable HOME and unrelated repository, running
   real prerequisite steps and rejecting every documented failure input.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SETUP_DOC = ROOT / "docs/ANTIGRAVITY_SETUP.md"
HOST_DOC = ROOT / "docs/HOST_MANAGED_ARTIFACTS.md"
CM_DOC = ROOT / "docs/agents/counter-model-evidence.md"
WALKTHROUGH_DOC = ROOT / "docs/measurements/antigravity-walkthrough-1894.md"
README_DOC = ROOT / "README.md"
ALL_DOCS = (SETUP_DOC, HOST_DOC, CM_DOC, WALKTHROUGH_DOC, README_DOC)

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="requires git")
requires_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash")


def _extract_relative_links(md_path: Path) -> list[str]:
    """Return all relative markdown link targets outside fenced code blocks."""
    text = re.sub(r"```.*?```", "", md_path.read_text(encoding="utf-8"), flags=re.DOTALL)
    targets: list[str] = []
    for raw in re.findall(r"!?\[[^\]]*\]\(([^)]+)\)", text):
        target = raw.strip().split()[0].strip("<>")
        if not target or target.startswith(("#", "http://", "https://", "mailto:")):
            continue
        targets.append(target.split("#", 1)[0])
    return [t for t in targets if t]


def _broken_relative_links(md_path: Path) -> list[str]:
    return [t for t in _extract_relative_links(md_path) if not (md_path.parent / t).exists()]


def _extract_bash_blocks(md_path: Path) -> list[str]:
    return re.findall(r"```bash\n(.*?)\n```", md_path.read_text(encoding="utf-8"), flags=re.DOTALL)


def _run_bash_block(
    block: str, *, cwd: Path, env: dict[str, str], timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", block],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
    )


def test_documented_agy_scripts_controls_and_receipts_exist() -> None:
    """Every script, control directory, and receipt referenced by #1894 docs resolves."""
    for doc in ALL_DOCS:
        assert doc.is_file(), f"missing doc: {doc}"
    combined = "\n".join(p.read_text(encoding="utf-8") for p in (SETUP_DOC, HOST_DOC, CM_DOC, WALKTHROUGH_DOC))
    for script_rel in sorted(set(re.findall(r"\bscripts/[a-zA-Z0-9._-]+\.(?:py|sh)\b", combined))):
        assert (ROOT / script_rel).is_file(), f"documented script missing: {script_rel}"
    for control_rel in sorted(set(re.findall(r"\bcontrols/[a-zA-Z0-9._-]+\b", combined))):
        assert (ROOT / control_rel / "control.json").is_file(), f"documented control missing: {control_rel}"
    for receipt_rel in sorted(set(re.findall(r"\bdocs/measurements/counter-model/[a-zA-Z0-9._-]+\.json\b", combined))):
        assert (ROOT / receipt_rel).is_file(), f"documented receipt missing: {receipt_rel}"


def test_relative_markdown_links_resolve_and_broken_link_is_rejected(tmp_path: Path) -> None:
    """All relative links in #1894 docs resolve, and a broken link in a copy is caught."""
    for doc in ALL_DOCS:
        broken = _broken_relative_links(doc)
        assert not broken, f"broken relative links in {doc.relative_to(ROOT)}: {broken}"

    mutated = tmp_path / "ANTIGRAVITY_SETUP.md"
    mutated.write_text(
        SETUP_DOC.read_text(encoding="utf-8") + "\nSee [broken](does-not-exist-1894.md).\n",
        encoding="utf-8",
    )
    assert "does-not-exist-1894.md" in _broken_relative_links(mutated)


def test_setup_doc_names_measured_option_b_paths_failure_inputs_and_parity_limits() -> None:
    """ANTIGRAVITY_SETUP.md covers Option B paths, safe uninstall, deferral scope, and parity limits."""
    text = SETUP_DOC.read_text(encoding="utf-8")
    for required in (
        "~/.gemini/config/skills/",
        "~/.gemini/config/GEMINI.md",
        "~/.gemini/config/GEMINI.local.md",
        "~/.gemini/config/mcp_config.json",
        "~/.gemini/config/.cpp-skill-install.lock",
        "23,800",
        "CPP_DEFER_SURFACES",
        "--only-selected",
        "--agy-selected yes",
        "refused-oversize",
        "hand-edited",
        ".cpp-managed/backups/mcp_config.<timestamp>.<suffix>.json",
        "receipt says failed",
        "Demonstrated Failure Input",
        "## 5. Failure Recovery",
        "## 6. Uninstall Behavior",
        "## 7. Honest Parity Limits and Deferred Items",
    ):
        assert required in text, f"docs/ANTIGRAVITY_SETUP.md missing required section/fact: {required}"
    assert "docs/ANTIGRAVITY_SETUP.md" in README_DOC.read_text(encoding="utf-8")
    assert "ANTIGRAVITY_SETUP.md" in HOST_DOC.read_text(encoding="utf-8")


@requires_git
@requires_bash
def test_bounded_walkthrough_executes_actual_fenced_blocks_and_rejects_failures(tmp_path: Path) -> None:
    """Execute every fenced bash block from antigravity-walkthrough-1894.md verbatim."""
    blocks = _extract_bash_blocks(WALKTHROUGH_DOC)
    assert len(blocks) == 13, f"expected 13 runnable walkthrough bash blocks, found {len(blocks)}"

    src = tmp_path / "cpp-src"
    git_env = {
        k: v for k, v in os.environ.items()
        if k not in ("GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT")
    }
    git_env["GIT_CONFIG_GLOBAL"] = os.devnull
    git_env["GIT_CONFIG_NOSYSTEM"] = "1"
    subprocess.run(["git", "clone", "-q", "--shared", str(ROOT), str(src)], env=git_env, check=True)
    snap_rev = subprocess.check_output(["git", "-C", str(src), "rev-parse", "HEAD"], env=git_env, text=True).strip()

    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\nKeep edits scoped.\n", encoding="utf-8")
    (home / ".gemini/config").mkdir(parents=True)
    (home / ".gemini/config/GEMINI.local.md").write_text("Prefer focused checks.\n", encoding="utf-8")

    unrelated = tmp_path / "unrelated-repo"
    unrelated.mkdir()
    subprocess.run(["git", "-C", str(unrelated), "init", "-q", "-b", "main"], env=git_env, check=True)

    env = {
        k: v for k, v in os.environ.items()
        if k not in (
            "CPP_DEFER_SURFACES",
            "SECOND_OPINION_URL",
            "CPP_INSTALL_DRIFT_AGY_SELECTED",
            "GIT_CONFIG_PARAMETERS",
            "GIT_CONFIG_COUNT",
        )
    }
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    # Hermetic agy (#2111 pass 3 LOW): never the host's real vendor CLI. Directories holding an
    # `agy` are dropped and a fixture-owned one that prints the pinned version is put first.
    fake_bin = tmp_path / "fake-agy-bin"
    fake_bin.mkdir()
    (fake_bin / "agy").write_text("#!/bin/sh\necho 1.5.30\n")
    (fake_bin / "agy").chmod(0o755)
    inherited = [d for d in env.get("PATH", "").split(os.pathsep) if d and not (Path(d) / "agy").exists()]
    env["PATH"] = os.pathsep.join([str(fake_bin), str(Path(sys.executable).parent), *inherited])
    assert shutil.which("agy", path=env["PATH"]) == str(fake_bin / "agy"), "precondition: only the fixture agy"
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmp_path)
    env["TMP"] = str(tmp_path)
    env["TMP_HOME"] = str(home)
    env["CPP_SRC"] = str(src)
    env["SNAP_REV"] = snap_rev
    env["UNRELATED"] = str(unrelated)

    # Block 1: Fresh Option B install (--select antigravity --only-selected)
    r1 = _run_bash_block(blocks[0], cwd=tmp_path, env=env)
    assert r1.returncode == 0, r1.stdout + r1.stderr
    b1_data = json.loads(r1.stdout)
    agy_row = next(r for r in b1_data["results"] if r["harness"] == "antigravity")
    assert agy_row["action"] == "refreshed" and agy_row["after"]["state"] == "current"
    assert agy_row["after"]["expected_packages"] >= 31
    assert agy_row["after"]["examined_members"] == agy_row["after"]["expected_members"]
    assert agy_row["after"]["expected_members"] >= 45

    # Block 2: Verify self-contained Option B packaging from unrelated repo
    r2 = _run_bash_block(blocks[1], cwd=tmp_path, env=env)
    assert r2.returncode == 0, r2.stdout + r2.stderr

    # Block 3: Foreign skill + managed drift check (expected exit 1)
    r3 = _run_bash_block(blocks[2], cwd=tmp_path, env=env)
    assert r3.returncode == 1, r3.stdout + r3.stderr
    b3_data = json.loads(r3.stdout)
    b3_row = b3_data["results"][0]
    assert b3_row["after"]["state"] == "absent" and len(b3_row["after"]["conflicts"]) >= 1

    # Block 4: Recovery refresh restoring boot/SKILL.md and preserving foreign skill byte-for-byte
    r4 = _run_bash_block(blocks[3], cwd=tmp_path, env=env)
    assert r4.returncode == 0, r4.stdout + r4.stderr
    assert "OK" in r4.stdout

    # Block 5: Global rules positive check
    r5 = _run_bash_block(blocks[4], cwd=tmp_path, env=env)
    assert r5.returncode == 0, r5.stdout + r5.stderr
    assert json.loads(r5.stdout)["verdict"] == "current"
    assert "Prefer focused checks." in (home / ".gemini/config/GEMINI.md").read_text(encoding="utf-8")

    # Block 6: Global rules oversize negative --check (expected exit 3, verdict=oversize)
    r6 = _run_bash_block(blocks[5], cwd=tmp_path, env=env)
    assert r6.returncode == 3, r6.stdout + r6.stderr
    assert json.loads(r6.stdout)["verdict"] == "oversize"

    # Block 7: Global rules oversize negative --write (expected exit 3, verdict=refused-oversize)
    r7 = _run_bash_block(blocks[6], cwd=tmp_path, env=env)
    assert r7.returncode == 3, r7.stdout + r7.stderr
    assert json.loads(r7.stdout)["verdict"] == "refused-oversize"

    # Block 8: Global MCP key-scoped merge preserving foreign server + read-only check
    r8 = _run_bash_block(blocks[7], cwd=tmp_path, env=env)
    assert r8.returncode == 0, r8.stdout + r8.stderr
    merged = json.loads((home / ".gemini/config/mcp_config.json").read_text(encoding="utf-8"))
    assert merged["mcpServers"]["foreign-tool"] == {"command": "echo", "args": ["mine"]}
    assert {"foreign-tool", "second-opinion", "playwright"} <= set(merged["mcpServers"])

    # Block 9: Global MCP legacy /sse negative (expected exit 1, verdict=unsupported-transport)
    r9 = _run_bash_block(blocks[8], cwd=tmp_path, env=env)
    assert r9.returncode == 1, r9.stdout + r9.stderr
    assert json.loads(r9.stdout)["verdict"] == "unsupported-transport"

    # Block 10: Real prerequisite steps (commands, stash-guard, scripts, permission-profile, agy-cli,
    # agy-skills, agy-global-rules) -> receipt write -> status
    r10 = _run_bash_block(blocks[9], cwd=tmp_path, env=env)
    assert r10.returncode == 0, r10.stdout + r10.stderr
    assert "CPP_INSTALL_RECEIPT: receipt complete" in r10.stdout
    assert (home / ".claude/commands/cpp").is_symlink()
    assert (unrelated / ".git/hooks/reference-transaction").is_file()
    receipt = json.loads((unrelated / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    stash_step = next(s for s in receipt["steps"] if s["step"] == "stash-guard")
    assert stash_step["outcome"] in {"installed", "already"} and stash_step["exit_code"] == 0
    # #2111: the scripts step is what puts agy-run.py where /agy:* commands look for it.
    assert (home / ".claude/scripts/agy-run.py").is_symlink()
    agy_cli = next(s for s in receipt["steps"] if s["step"] == "agy-cli")
    assert agy_cli["outcome"] == "already", "the fixture agy was detected, not the host's"
    scripts_step = next(s for s in receipt["steps"] if s["step"] == "scripts")
    assert scripts_step["outcome"] == "installed" and scripts_step["exit_code"] == 0

    # Block 11: Incomplete AGY install receipt negative (omitting agy-global-rules -> exit 1)
    r11 = _run_bash_block(blocks[10], cwd=tmp_path, env=env)
    assert r11.returncode == 1, r11.stdout + r11.stderr
    assert "CPP_INSTALL_RECEIPT: receipt incomplete" in r11.stdout

    # Block 12: Counter-model schema-5 AGY+Codex stored receipt validation
    r12 = _run_bash_block(blocks[11], cwd=tmp_path, env=env)
    assert r12.returncode == 0, r12.stdout + r12.stderr
    assert "COUNTER_MODEL_EXAMINED: 1" in r12.stdout
    assert "COUNTER_MODEL_RECEIPTS: ok" in r12.stdout

    # Block 13: Counter-model negative tampered same-model overlap (expected exit 1)
    r13 = _run_bash_block(blocks[12], cwd=tmp_path, env=env)
    assert r13.returncode == 1, r13.stdout + r13.stderr
    assert "COUNTER_MODEL_RECEIPTS: invalid" in r13.stdout


def _walkthrough_agy_parse() -> str:
    text = WALKTHROUGH_DOC.read_text()
    start = text.index('agy_probe="$(python3 "$CPP_SRC/scripts/cpp-harness-probe.py" detect agy)"')
    end = text.index("\nesac\n", start) + len("\nesac")
    return text[start:end]


@pytest.mark.skipif(shutil.which("bash") is None, reason="the walkthrough block is bash")
@pytest.mark.parametrize(("canned", "expected"), [
    ("HARNESS_PROBE: present agy 1.5.30\n", "already"),
    ("HARNESS_PROBE: present agy\n", "unverified"),
    ("HARNESS_PROBE: absent agy\nAntigravity CLI (agy) is not installed.\n", "absent"),
    ("HARNESS_PROBE: present agy 1.5.30\nHARNESS_PROBE: absent agy\n", "unverified"),
    ("", "unverified"),
    ("HARNESS_PROBE: present agy-other 1.0\n", "unverified"),
    ("HARNESS_PROBE: absent agy-other\n", "unverified"),
    ("HARNESS_PROBE: present agy invalid verdict\n", "unverified"),
    ("HARNESS_PROBE: present agy unknown\n", "already"),
    ("FAIL:HARNESS_PROBE: present agy 1.5.30\n", "unverified"),
], ids=["present", "present-no-version", "absent", "contradictory", "empty", "other-present", "other-absent",
        "malformed-suffix", "present-unknown", "probe-fails"])
def test_the_walkthrough_agy_parse_takes_one_exact_verdict(tmp_path, canned, expected):
    """#2111 fresh-eyes LOW and pass 6: the walkthrough's agy-cli observation calls the probe's own
    `classify`, as /cpp:init does, and a failed probe or malformed verdict is unverified."""
    src = tmp_path / "src/scripts"
    src.mkdir(parents=True)
    # `classify` is the real probe's (the one grammar); `detect` is canned, and a FAIL: prefix makes
    # the canned probe print its verdict and then exit 3.
    (src / "cpp-harness-probe.py").write_text(
        "import os, runpy, sys\n"
        "if sys.argv[1:2] == ['classify']:\n"
        f"    sys.argv[0] = {str(ROOT / 'scripts/cpp-harness-probe.py')!r}\n"
        f"    runpy.run_path({str(ROOT / 'scripts/cpp-harness-probe.py')!r}, run_name='__main__')\n"
        "out = os.environ['CANNED']\n"
        "sys.stdout.write(out.removeprefix('FAIL:'))\n"
        "sys.exit(3 if out.startswith('FAIL:') else 0)\n")
    script = _walkthrough_agy_parse() + '\nprintf "%s" "$agy_outcome"\n'
    result = subprocess.run(  # binary-guard: allow skipif guards bash
        ["bash", "-c", script], env={"PATH": os.environ.get("PATH", ""), "CANNED": canned,
                                     "CPP_SRC": str(tmp_path / "src")},
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout == expected



def test_the_walkthrough_and_the_scripts_fence_call_one_runner_verification():
    """#2111 pass 6 (g): the walkthrough's scripts step and /cpp:init's Scripts Execution fence run
    the same runner check (`cpp-harness-probe.py runner-links`), not two copies; neither keeps a
    hand-written symlink or readlink test for the runners. The check's own behaviour (stale,
    dangling, non-executable, another checkout) is pinned by tests/test_cpp_capability_plan.py."""
    call = 'cpp-harness-probe.py" runner-links --cpp-dir'
    walkthrough = WALKTHROUGH_DOC.read_text()
    init = (ROOT / ".claude/commands/cpp/init.md").read_text()
    fence = init.split("### Scripts Execution", 1)[1].split("```bash\n", 1)[1].split("```", 1)[0]
    assert call in walkthrough and call in fence
    for text in (walkthrough, fence):
        assert '-L "$TMP_HOME/.claude/scripts/agy-run.py"' not in text
        assert "readlink -" not in text
