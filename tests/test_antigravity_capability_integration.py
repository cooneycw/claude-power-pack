"""End-to-end Antigravity capability planning, receipt, update, and status integration (#1893).

Exercises real producer-to-consumer round-trips across:
- scripts/cpp-install-receipt.py (plan -> section -> write -> summary -> status)
- .claude/commands/cpp/init.md (### Antigravity Execution, CPP_MCP_RUN_INIT, CPP_INSTALL_RECEIPT_WRITE)
- .claude/commands/cpp/status.md (Step 1c receipt, Step 4 AGY MCP, Step 8b drift + global rules)
- .claude/commands/cpp/update.md (delegation to scripts/cpp-host-update.py with no per-CLI AGY block)
- scripts/antigravity-skill-sync.py, scripts/cpp-host-update.py, scripts/host-surface-check.py

No live AGY CLI invocation, no real $HOME writes, and no network access.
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
INIT_DOC = ROOT / ".claude/commands/cpp/init.md"
UPDATE_DOC = ROOT / ".claude/commands/cpp/update.md"
STATUS_DOC = ROOT / ".claude/commands/cpp/status.md"
RECEIPT_HELPER = ROOT / "scripts/cpp-install-receipt.py"
MCP_STATE = ROOT / "scripts/cpp-mcp-state.py"

requires_bash_git = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="requires bash and git",
)


def _extract_block(doc: Path, start_marker: str, end_marker: str) -> str:
    text = doc.read_text(encoding="utf-8")
    m = re.search(rf"{re.escape(start_marker)}\n(.*?){re.escape(end_marker)}", text, re.S)
    assert m and m.group(1).strip(), f"missing marker block {start_marker}..{end_marker} in {doc}"
    return m.group(1)


def _make_clean_cpp_snapshot(tmp_path: Path) -> tuple[Path, str]:
    """Build a clean committed clone containing the worktree's current tracked files."""
    src = tmp_path / "cpp-src"
    git_env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "clone", "-q", "--shared", str(ROOT), str(src)], env=git_env, check=True)
    for rel in (
        "scripts/cpp-install-receipt.py",
        "scripts/antigravity-skill-sync.py",
        "scripts/cpp-host-update.py",
        "scripts/antigravity-global-rules.py",
        "scripts/mcp-drift.py",
        ".claude/commands/cpp/init.md",
        ".claude/commands/cpp/update.md",
        ".claude/commands/cpp/status.md",
        ".claude/commands/cpp/help.md",
    ):
        (src / rel).write_bytes((ROOT / rel).read_bytes())
    dirty = subprocess.check_output(["git", "-C", str(src), "status", "--porcelain"], env=git_env, text=True)
    if dirty.strip():
        subprocess.run(["git", "-C", str(src), "add", "-A"], env=git_env, check=True)
        subprocess.run(
            [
                "git", "-C", str(src), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "commit", "-q", "--no-verify", "-m", "snapshot",
            ],
            env=git_env, check=True,
        )
    rev = subprocess.check_output(["git", "-C", str(src), "rev-parse", "HEAD"], env=git_env, text=True).strip()
    return src, rev


def _clean_env(home: Path, scratch: Path, cpp_dir: Path, **extra: str) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items()
        if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL", "CPP_CAPABILITIES_JSON",
                     "CPP_INSTALL_DRIFT_AGY_SELECTED", "CPP_AGY_RULES_ADOPT", "CPP_AGY_ADOPT")
    }
    env.update(HOME=str(home), TMPDIR=str(scratch), CPP_DIR=str(cpp_dir), **extra)
    return env


@requires_bash_git
def test_antigravity_end_to_end_roundtrip_adopted_and_second_run_already(tmp_path: Path) -> None:
    """Real plan -> real init.md Antigravity Execution -> real receipt write -> real status.md read."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\nKeep edits scoped.\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    # 1. Real planner output
    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "plan", "--capabilities", '["antigravity"]'],
        text=True, timeout=15,
    ))
    assert plan["capabilities"] == ["commands", "antigravity"]
    assert plan["required_steps"] == ["commands", "stash-guard", "agy-skills", "agy-global-rules"]

    # 2. Execute real init.md ### Antigravity Execution block (first run: installs skills + GEMINI.md)
    agy_exec = _extract_block(INIT_DOC, "# CPP_ANTIGRAVITY_EXEC_BEGIN", "# CPP_ANTIGRAVITY_EXEC_END")
    step7 = _extract_block(INIT_DOC, "# CPP_INSTALL_RECEIPT_WRITE_BEGIN", "# CPP_INSTALL_RECEIPT_WRITE_END")
    base_steps = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
    ]
    env = _clean_env(
        home, scratch, cpp_src,
        CPP_CAPABILITIES_JSON='["antigravity"]',
        CPP_AGY_REVISION=rev,
        PROFILE_NAME="not-selected",
        PERMISSION_REPORT="{}",
        STEP_RESULTS_JSON=json.dumps(base_steps),
        OFFERED_STEPS_JSON=json.dumps(plan["required_steps"]),
    )
    run_dir = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)],
        env=env, text=True, timeout=15,
    ).strip()
    env["CPP_MCP_RUN_DIR"] = run_dir

    combined = (
        agy_exec
        + "\nexport STEP_RESULTS_JSON\n"
        + step7
    )
    first = subprocess.run(["bash", "-c", combined], cwd=project, env=env, capture_output=True, text=True, timeout=120)
    assert first.returncode == 0, first.stdout + first.stderr
    assert "CPP Installation Complete" in first.stdout, first.stdout + first.stderr
    receipt = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {row["step"]: row for row in receipt["steps"]}
    assert by_step["agy-skills"]["outcome"] == "installed"
    assert by_step["agy-global-rules"]["outcome"] == "installed"
    assert receipt["user_scope"]["agy-skills"] == "~/.gemini/config/skills (CPP managed skills)"
    assert receipt["user_scope"]["agy-global-rules"] == "~/.gemini/config/GEMINI.md (Antigravity global rules)"
    assert (home / ".gemini/config/GEMINI.md").is_file()
    assert (home / ".gemini/config/skills").is_dir()

    # 3. Read back through real status.md Step 1c + Step 8b
    status_text = STATUS_DOC.read_text(encoding="utf-8")
    step8b = re.search(r"## Step 8b:.*?```bash\n(.*?)```", status_text, re.S)
    assert step8b is not None
    status_receipt = subprocess.run(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "status", "--project-dir", str(project), "--cpp-dir", str(cpp_src)],
        capture_output=True, text=True, timeout=15,
    )
    assert status_receipt.returncode == 0
    assert "CPP_INSTALL_RECEIPT: receipt complete" in status_receipt.stdout

    status_drift = subprocess.run(
        ["bash", "-c", step8b.group(1)], cwd=project,
        env=_clean_env(home, scratch, cpp_src),
        capture_output=True, text=True, timeout=60,
    )
    assert status_drift.returncode == 0, status_drift.stdout + status_drift.stderr
    assert "~/.gemini/config/GEMINI.md: current" in status_drift.stdout
    assert "Antigravity commands:" in status_drift.stdout

    # 4. Second run records both AGY steps as "already"
    run_dir2 = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)],
        env=env, text=True, timeout=15,
    ).strip()
    env2 = {**env, "CPP_MCP_RUN_DIR": run_dir2}
    second = subprocess.run(
        ["bash", "-c", combined], cwd=project, env=env2, capture_output=True, text=True, timeout=120
    )
    assert second.returncode == 0, second.stdout + second.stderr
    assert "CPP Installation Complete" in second.stdout
    receipt2 = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step2 = {row["step"]: row for row in receipt2["steps"]}
    assert by_step2["agy-skills"]["outcome"] == "already"
    assert by_step2["agy-global-rules"]["outcome"] == "already"


@requires_bash_git
def test_selected_antigravity_unmanaged_gemini_md_refused_until_explicit_adopt(tmp_path: Path) -> None:
    """Unmanaged GEMINI.md refuses without --adopt (receipt incomplete), then succeeds with explicit adopt."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\nStay scoped.\n", encoding="utf-8")
    (home / ".gemini/config").mkdir(parents=True)
    (home / ".gemini/config/GEMINI.md").write_text("# My hand-authored rules\nDo not clobber.\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "plan", "--capabilities", '["antigravity"]'],
        text=True, timeout=15,
    ))
    agy_exec = _extract_block(INIT_DOC, "# CPP_ANTIGRAVITY_EXEC_BEGIN", "# CPP_ANTIGRAVITY_EXEC_END")
    step7 = _extract_block(INIT_DOC, "# CPP_INSTALL_RECEIPT_WRITE_BEGIN", "# CPP_INSTALL_RECEIPT_WRITE_END")
    base_steps = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
    ]
    env = _clean_env(
        home, scratch, cpp_src,
        CPP_CAPABILITIES_JSON='["antigravity"]',
        CPP_AGY_REVISION=rev,
        PROFILE_NAME="not-selected",
        PERMISSION_REPORT="{}",
        STEP_RESULTS_JSON=json.dumps(base_steps),
        OFFERED_STEPS_JSON=json.dumps(plan["required_steps"]),
    )
    env["CPP_MCP_RUN_DIR"] = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)],
        env=env, text=True, timeout=15,
    ).strip()

    # Unadopted run: must refuse and record INCOMPLETE receipt
    res_refused = subprocess.run(
        ["bash", "-c", agy_exec + "\nexport STEP_RESULTS_JSON\n" + step7],
        cwd=project, env=env, capture_output=True, text=True, timeout=120,
    )
    assert "CPP Installation Incomplete" in res_refused.stdout, res_refused.stdout + res_refused.stderr
    assert "CPP Installation Complete" not in res_refused.stdout
    assert "My hand-authored rules" in (home / ".gemini/config/GEMINI.md").read_text(encoding="utf-8")
    st_inc = subprocess.run(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "status", "--project-dir", str(project), "--cpp-dir", str(cpp_src)],
        capture_output=True, text=True, timeout=15,
    )
    assert st_inc.returncode == 1
    assert "receipt says failed" in st_inc.stdout or "receipt incomplete" in st_inc.stdout

    # Explicit adoption run: backs up unmanaged GEMINI.md and reaches Complete
    env_adopt = {**env, "CPP_AGY_RULES_ADOPT": "1"}
    env_adopt["CPP_MCP_RUN_DIR"] = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)],
        env=env_adopt, text=True, timeout=15,
    ).strip()
    res_adopted = subprocess.run(
        ["bash", "-c", agy_exec + "\nexport STEP_RESULTS_JSON\n" + step7],
        cwd=project, env=env_adopt, capture_output=True, text=True, timeout=120,
    )
    assert res_adopted.returncode == 0, res_adopted.stdout + res_adopted.stderr
    assert "CPP Installation Complete" in res_adopted.stdout, res_adopted.stdout + res_adopted.stderr
    backups = list((home / ".gemini/config").glob("GEMINI.md.pre-cpp-*"))
    assert backups, "explicit adopt must retain a non-clobbering backup of unmanaged GEMINI.md"
    assert "My hand-authored rules" in backups[0].read_text(encoding="utf-8")


@requires_bash_git
def test_unselected_unadopted_status_reports_not_applicable_not_error(tmp_path: Path) -> None:
    """Without antigravity in receipt and without ~/.gemini/config, status reports not-applicable cleanly."""
    home = tmp_path / "home"
    home.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    # Write a commands-only receipt (antigravity NOT selected)
    res = subprocess.run(
        [
            sys.executable, str(RECEIPT_HELPER), "write",
            "--project-dir", str(project), "--revision", "a" * 40,
            "--capabilities", '["commands"]', "--profile", "not-selected",
            "--offered-steps", '["commands","stash-guard"]',
        ],
        input=json.dumps([
            {"step": "commands", "outcome": "installed", "exit_code": 0},
            {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        ]),
        capture_output=True, text=True, timeout=15,
    )
    assert res.returncode == 0, res.stdout + res.stderr

    status_text = STATUS_DOC.read_text(encoding="utf-8")
    step8b = re.search(r"## Step 8b:.*?```bash\n(.*?)```", status_text, re.S)
    assert step8b is not None
    out = subprocess.run(
        ["bash", "-c", step8b.group(1)], cwd=project,
        env=_clean_env(home, scratch, ROOT),
        capture_output=True, text=True, timeout=60,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Antigravity global rules: not-applicable" in out.stdout


@requires_bash_git
def test_antigravity_without_mcp_merges_optional_agy_mcp_into_receipt(tmp_path: Path) -> None:
    """Selecting antigravity without mcp still merges optional agy-second-opinion/agy-playwright observations."""
    home = tmp_path / "home"
    home.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(RECEIPT_HELPER), "plan", "--capabilities", '["antigravity"]'],
        text=True, timeout=15,
    ))
    step7 = _extract_block(INIT_DOC, "# CPP_INSTALL_RECEIPT_WRITE_BEGIN", "# CPP_INSTALL_RECEIPT_WRITE_END")
    step7 = step7.replace('--cpp-dir "$CPP_DIR"', "--revision " + "a" * 40)
    env = _clean_env(
        home, scratch, ROOT,
        PROFILE_NAME="not-selected",
        PERMISSION_REPORT="{}",
        STEP_RESULTS_JSON=json.dumps([
            {"step": "commands", "outcome": "installed", "exit_code": 0},
            {"step": "stash-guard", "outcome": "already", "exit_code": 0},
            {"step": "agy-skills", "outcome": "installed", "exit_code": 0},
            {"step": "agy-global-rules", "outcome": "installed", "exit_code": 0},
        ]),
        OFFERED_STEPS_JSON=json.dumps(plan["required_steps"]),
    )
    run_dir = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)],
        env=env, text=True, timeout=15,
    ).strip()
    env["CPP_MCP_RUN_DIR"] = run_dir
    script = (
        "CPP_CAPABILITIES_JSON='[\"antigravity\"]'\n"
        'source "$CPP_MCP_RUN_DIR/routines.sh" || exit 1\n'
        "cpp_register_agy_mcp second-opinion || exit $?\n"
        "cpp_register_agy_mcp playwright || exit $?\n"
        + step7
    )
    proc = subprocess.run(["bash", "-c", script], cwd=project, env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "CPP Installation Complete" in proc.stdout
    saved = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {s["step"]: s for s in saved["steps"]}
    assert by_step["agy-second-opinion"]["outcome"] == "installed"
    assert by_step["agy-playwright"]["outcome"] == "installed"


def test_cpp_update_delegates_to_shared_host_update_with_no_separate_agy_block() -> None:
    """cpp/update.md delegates AGY refresh to scripts/cpp-host-update.py (#1889) without a per-CLI AGY block."""
    text = UPDATE_DOC.read_text(encoding="utf-8")
    fences = re.findall(r"```bash\n(.*?)```", text, re.S)
    assert any("scripts/cpp-host-update.py" in b and "# CPP_SHARED_REFRESH" in b for b in fences)
    # Must NOT invoke per-CLI AGY writers directly in update.md bash blocks.
    assert not any("antigravity-skill-sync.py" in b for b in fences)
    assert not any("antigravity-global-rules.py" in b for b in fences)
    assert not any("--agy-merge" in b for b in fences)
    assert "no separate per-CLI AGY" in text


def test_antigravity_scripts_carry_host_surface_declarations() -> None:
    """Every AGY-related script declares HOST-SURFACE metadata explicitly."""
    for rel in (
        "scripts/antigravity-skill-sync.py",
        "scripts/antigravity-global-rules.py",
        "scripts/cpp-host-update.py",
        "scripts/mcp-drift.py",
        "scripts/cpp-install-receipt.py",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "#: HOST-SURFACE:" in text, f"{rel} missing #: HOST-SURFACE: declaration"


@requires_bash_git
def test_selected_antigravity_missing_claude_md_records_incomplete_receipt(tmp_path: Path) -> None:
    """When antigravity is selected but ~/.claude/CLAUDE.md is absent, agy-global-rules is unverified -> incomplete."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    assert not (home / ".claude/CLAUDE.md").exists()
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "plan", "--capabilities", '["antigravity"]'],
        text=True, timeout=15,
    ))
    agy_exec = _extract_block(INIT_DOC, "# CPP_ANTIGRAVITY_EXEC_BEGIN", "# CPP_ANTIGRAVITY_EXEC_END")
    step7 = _extract_block(INIT_DOC, "# CPP_INSTALL_RECEIPT_WRITE_BEGIN", "# CPP_INSTALL_RECEIPT_WRITE_END")
    env = _clean_env(
        home, scratch, cpp_src,
        CPP_CAPABILITIES_JSON='["antigravity"]',
        CPP_AGY_REVISION=rev,
        PROFILE_NAME="not-selected",
        PERMISSION_REPORT="{}",
        STEP_RESULTS_JSON=json.dumps([
            {"step": "commands", "outcome": "installed", "exit_code": 0},
            {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        ]),
        OFFERED_STEPS_JSON=json.dumps(plan["required_steps"]),
    )
    env["CPP_MCP_RUN_DIR"] = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)],
        env=env, text=True, timeout=15,
    ).strip()

    res = subprocess.run(
        ["bash", "-c", agy_exec + "\nexport STEP_RESULTS_JSON\n" + step7],
        cwd=project, env=env, capture_output=True, text=True, timeout=120,
    )
    assert "CPP Installation Incomplete" in res.stdout, res.stdout + res.stderr
    assert "CPP Installation Complete" not in res.stdout
    saved = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {s["step"]: s for s in saved["steps"]}
    assert by_step["agy-skills"]["outcome"] == "installed"
    assert by_step["agy-global-rules"]["outcome"] == "unverified"


@requires_bash_git
def test_selected_in_receipt_with_absent_gemini_config_reports_drift_not_na_in_status(tmp_path: Path) -> None:
    """When receipt selects antigravity with absent ~/.gemini/config, status must not say not-applicable."""
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    # Write a valid schema-2 receipt selecting antigravity (even with absent host ~/.gemini/config)
    res = subprocess.run(
        [
            sys.executable, str(RECEIPT_HELPER), "write",
            "--project-dir", str(project), "--revision", "a" * 40,
            "--capabilities", '["antigravity"]', "--profile", "not-selected",
            "--offered-steps", '["commands","stash-guard","agy-skills","agy-global-rules"]',
        ],
        input=json.dumps([
            {"step": "commands", "outcome": "installed", "exit_code": 0},
            {"step": "stash-guard", "outcome": "already", "exit_code": 0},
            {"step": "agy-skills", "outcome": "installed", "exit_code": 0},
            {"step": "agy-global-rules", "outcome": "installed", "exit_code": 0},
        ]),
        capture_output=True, text=True, timeout=15,
    )
    assert res.returncode == 0, res.stdout + res.stderr

    status_text = STATUS_DOC.read_text(encoding="utf-8")
    step8b = re.search(r"## Step 8b:.*?```bash\n(.*?)```", status_text, re.S)
    assert step8b is not None
    out = subprocess.run(
        ["bash", "-c", step8b.group(1)], cwd=project,
        env=_clean_env(home, scratch, ROOT),
        capture_output=True, text=True, timeout=60,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Antigravity global rules: not-applicable" not in out.stdout
    assert "[!] Antigravity global rules: absent" in out.stdout

