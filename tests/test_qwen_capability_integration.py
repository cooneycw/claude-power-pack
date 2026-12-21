"""End-to-end Qwen capability planning, receipt, update, and status integration (#2078).

Exercises real producer-to-consumer round-trips across:
- scripts/cpp-install-receipt.py (plan -> section -> write -> summary -> status)
- .claude/commands/cpp/init.md (#### 6f Qwen Option B -> fresh-shell Step 7 receipt write)
- .claude/commands/cpp/status.md (Step 4 Qwen MCP, Step 7 dynamic commands, Step 8b drift + QWEN.md)
- .claude/commands/cpp/update.md (unified 4-harness delegation via scripts/cpp-host-update.py)
- scripts/cpp-host-update.py --select qwen --only-selected isolation
- controls/cpp-install-receipt/run-case.py Qwen status consumer discrimination

No live Qwen CLI invocation, no real $HOME writes, and no network access.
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
RECEIPT_CONTROL_RUNNER = ROOT / "controls/cpp-install-receipt/run-case.py"

requires_bash_git = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="requires bash and git",
)


def _extract_block(doc: Path, start_marker: str, end_marker: str) -> str:
    text = doc.read_text(encoding="utf-8")
    match = re.search(rf"{re.escape(start_marker)}\n(.*?){re.escape(end_marker)}", text, re.S)
    assert match and match.group(1).strip(), f"missing marker block {start_marker}..{end_marker} in {doc}"
    return match.group(1)


def _extract_handoff_results(stdout: str) -> str:
    matches = [
        line.removeprefix("CPP_INSTALL_STEP_RESULTS: ")
        for line in stdout.splitlines()
        if line.startswith("CPP_INSTALL_STEP_RESULTS: ")
    ]
    assert len(matches) == 1, f"expected one CPP_INSTALL_STEP_RESULTS handoff line, got {stdout!r}"
    return matches[0]


def _make_clean_cpp_snapshot(tmp_path: Path) -> tuple[Path, str]:
    """Build a clean committed clone containing the worktree's current Phase 2 files."""
    src = tmp_path / "cpp-src"
    git_env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "clone", "-q", "--shared", str(ROOT), str(src)], env=git_env, check=True)
    for rel in (
        "scripts/cpp-install-receipt.py",
        "scripts/qwen-skill-sync.py",
        "scripts/qwen-global-rules.py",
        "scripts/qwen-mcp.py",
        "scripts/install-drift.sh",
        "scripts/cpp-host-update.py",
        "lib/host_update/host.py",
        "lib/host_update/qwen.py",
        "lib/qwen_mcp.py",
        "lib/qwen_commands.py",
        "lib/antigravity_commands.py",
        ".claude/commands/cpp/init.md",
        ".claude/commands/cpp/update.md",
        ".claude/commands/cpp/status.md",
    ):
        (src / rel).write_bytes((ROOT / rel).read_bytes())
        (src / rel).chmod((ROOT / rel).stat().st_mode & 0o777)
    dirty = subprocess.check_output(["git", "-C", str(src), "status", "--porcelain"], env=git_env, text=True)
    if dirty.strip():
        subprocess.run(["git", "-C", str(src), "add", "-A"], env=git_env, check=True)
        subprocess.run(
            [
                "git", "-C", str(src), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "commit", "-q", "--no-verify", "-m", "snapshot",
            ],
            env=git_env,
            check=True,
        )
    rev = subprocess.check_output(["git", "-C", str(src), "rev-parse", "HEAD"], env=git_env, text=True).strip()
    return src, rev


def _clean_env(home: Path, scratch: Path, cpp_dir: Path, **extra: str) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items()
        if k not in (
            "CPP_DEFER_SURFACES",
            "SECOND_OPINION_URL",
            "CPP_CAPABILITIES_JSON",
            "CPP_INSTALL_DRIFT_QWEN_SELECTED",
            "CPP_QWEN_RULES_ADOPT",
            "CPP_QWEN_ADOPT",
        )
    }
    env.update(HOME=str(home), TMPDIR=str(scratch), CPP_DIR=str(cpp_dir), **extra)
    return env


def _base_qwen_steps() -> list[dict[str, object]]:
    return [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "qwen-cli", "outcome": "already", "exit_code": 0},
        {"step": "qwen-model", "outcome": "already", "exit_code": 0},
    ]


def _run_two_shell_qwen_init(
    project: Path,
    home: Path,
    scratch: Path,
    cpp_src: Path,
    rev: str,
    plan: dict,
    base_steps: list[dict[str, object]],
    *,
    expect_shell1_ok: bool = True,
    **extra_env: str,
) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str] | None]:
    """Run #### 6f Qwen Option B block and Step 7 receipt write in TWO SEPARATE FRESH SHELLS."""
    qwen_exec = _extract_block(INIT_DOC, "# CPP_QWEN_EXEC_BEGIN", "# CPP_QWEN_EXEC_END")
    step7 = _extract_block(INIT_DOC, "# CPP_INSTALL_RECEIPT_WRITE_BEGIN", "# CPP_INSTALL_RECEIPT_WRITE_END")
    env1 = _clean_env(
        home, scratch, cpp_src,
        CPP_CAPABILITIES_JSON='["qwen"]',
        CPP_QWEN_REVISION=rev,
        STEP_RESULTS_JSON=json.dumps(base_steps),
        **extra_env,
    )
    shell1 = subprocess.run(
        ["bash", "-c", qwen_exec], cwd=project, env=env1, capture_output=True, text=True, timeout=120
    )
    if not expect_shell1_ok:
        return shell1, None
    assert shell1.returncode == 0, shell1.stdout + shell1.stderr
    handed_off = _extract_handoff_results(shell1.stdout)

    env2 = _clean_env(
        home, scratch, cpp_src,
        CPP_CAPABILITIES_JSON='["qwen"]',
        PROFILE_NAME="not-selected",
        PERMISSION_REPORT="{}",
        STEP_RESULTS_JSON=handed_off,
        OFFERED_STEPS_JSON=json.dumps(plan["required_steps"]),
    )
    run_dir = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)],
        env=env2, text=True, timeout=15,
    ).strip()
    env2["CPP_MCP_RUN_DIR"] = run_dir
    shell2 = subprocess.run(
        ["bash", "-c", step7], cwd=project, env=env2, capture_output=True, text=True, timeout=60
    )
    return shell1, shell2


@requires_bash_git
def test_qwen_two_shell_roundtrip_and_claude_md_only_change_keeps_skills_already(tmp_path: Path) -> None:
    """Real plan -> Shell 1 Qwen Execution -> Shell 2 Step 7 -> status; CLAUDE.md edit leaves skills already."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\nKeep edits scoped.\n", encoding="utf-8")
    # Seed foreign AGY & Codex directories to verify --only-selected isolation
    agy_sentinel = home / ".gemini/config/skills/foreign-agy/SKILL.md"
    agy_sentinel.parent.mkdir(parents=True)
    agy_sentinel.write_text("do not touch agy\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"), "plan", "--capabilities", '["qwen"]'],
        text=True, timeout=15,
    ))
    _, shell2 = _run_two_shell_qwen_init(project, home, scratch, cpp_src, rev, plan, _base_qwen_steps())
    assert shell2 is not None and shell2.returncode == 0, shell2
    assert "CPP Installation Complete" in shell2.stdout
    assert (home / ".qwen/QWEN.md").is_file()
    assert (home / ".qwen/skills/boot/SKILL.md").is_file()
    assert agy_sentinel.read_text(encoding="utf-8") == "do not touch agy\n"
    assert not (home / ".gemini/config/GEMINI.md").exists()
    assert not (home / ".codex").exists()

    rcpt = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {row["step"]: row["outcome"] for row in rcpt["steps"]}
    assert by_step["qwen-skills"] == "installed"
    assert by_step["qwen-global-rules"] == "installed"
    assert "qwen-skills" in rcpt["user_scope"] and "qwen-global-rules" in rcpt["user_scope"]

    status = subprocess.run(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "status", "--project-dir", str(project), "--cpp-dir", str(cpp_src)],
        capture_output=True, text=True, timeout=15,
    )
    assert status.returncode == 0
    assert "CPP_INSTALL_RECEIPT: receipt complete" in status.stdout

    # Mutate ONLY ~/.claude/CLAUDE.md -> re-run keeps qwen-skills=already and refreshes qwen-global-rules=installed
    (home / ".claude/CLAUDE.md").write_text("# Global rules\nUpdated body.\n", encoding="utf-8")
    _, shell2_re = _run_two_shell_qwen_init(project, home, scratch, cpp_src, rev, plan, _base_qwen_steps())
    assert shell2_re is not None and shell2_re.returncode == 0
    assert "CPP Installation Complete" in shell2_re.stdout
    rcpt2 = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step2 = {row["step"]: row["outcome"] for row in rcpt2["steps"]}
    assert by_step2["qwen-skills"] == "already"
    assert by_step2["qwen-global-rules"] == "installed"


@requires_bash_git
def test_qwen_init_unmanaged_rules_refused_then_adopted_and_non_mutating_skills_stay_already(tmp_path: Path) -> None:
    """Unmanaged QWEN.md fails closed (keeping current skills as 'already') until CPP_QWEN_RULES_ADOPT=1."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Source CLAUDE.md\n", encoding="utf-8")
    (home / ".qwen").mkdir(parents=True)
    unmanaged = home / ".qwen/QWEN.md"
    unmanaged.write_text("# User hand-authored QWEN.md\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"), "plan", "--capabilities", '["qwen"]'],
        text=True, timeout=15,
    ))
    # First run: skills installed, QWEN.md refused (unmanaged)
    _, shell2_first = _run_two_shell_qwen_init(project, home, scratch, cpp_src, rev, plan, _base_qwen_steps())
    assert shell2_first is not None
    assert "CPP Installation Incomplete" in shell2_first.stdout
    assert unmanaged.read_text(encoding="utf-8") == "# User hand-authored QWEN.md\n"
    rcpt1 = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by1 = {row["step"]: row["outcome"] for row in rcpt1["steps"]}
    assert by1["qwen-skills"] == "installed"
    assert by1["qwen-global-rules"] == "FAILED"

    # Second run without adopt: skills already current -> non-mutating failure must record 'already', NOT 'installed'
    _, shell2_second = _run_two_shell_qwen_init(project, home, scratch, cpp_src, rev, plan, _base_qwen_steps())
    assert shell2_second is not None
    assert "CPP Installation Incomplete" in shell2_second.stdout
    rcpt2 = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by2 = {row["step"]: row["outcome"] for row in rcpt2["steps"]}
    assert by2["qwen-skills"] == "already"
    assert by2["qwen-global-rules"] == "FAILED"

    # Third run with CPP_QWEN_RULES_ADOPT=1: backs up QWEN.md and completes receipt
    _, shell2_adopt = _run_two_shell_qwen_init(
        project, home, scratch, cpp_src, rev, plan, _base_qwen_steps(), CPP_QWEN_RULES_ADOPT="1"
    )
    assert shell2_adopt is not None
    assert "CPP Installation Complete" in shell2_adopt.stdout
    backups = list((home / ".qwen").glob("QWEN.md.pre-cpp-*"))
    assert len(backups) == 1
    assert (backups[0].stat().st_mode & 0o077) == 0


@requires_bash_git
def test_qwen_init_deferral_and_cross_harness_adopt_refusal(tmp_path: Path) -> None:
    """CPP_DEFER_SURFACES prevents mutation & fails closed; cross-harness CPP_QWEN_ADOPT is refused."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Source CLAUDE.md\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"), "plan", "--capabilities", '["qwen"]'],
        text=True, timeout=15,
    ))

    # 1. Cross-harness CPP_QWEN_ADOPT refusal (must abort exit 1 before touching ~/.qwen)
    bad_shell, _ = _run_two_shell_qwen_init(
        project, home, scratch, cpp_src, rev, plan, _base_qwen_steps(),
        expect_shell1_ok=False,
        CPP_QWEN_ADOPT="antigravity:GEMINI.md",
    )
    assert bad_shell.returncode == 1
    assert "CPP_QWEN_ADOPT must target qwen:" in bad_shell.stderr
    assert not (home / ".qwen").exists()

    # 2. Deferred ~/.qwen/skills and ~/.qwen/QWEN.md -> no writes, incomplete receipt
    _, shell2_def = _run_two_shell_qwen_init(
        project, home, scratch, cpp_src, rev, plan, _base_qwen_steps(),
        CPP_DEFER_SURFACES=f"{home / '.qwen/skills'}:{home / '.qwen/QWEN.md'}",
    )
    assert shell2_def is not None
    assert "CPP Installation Incomplete" in shell2_def.stdout
    assert not (home / ".qwen/skills").exists()
    assert not (home / ".qwen/QWEN.md").exists()
    rcpt = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {row["step"]: row["outcome"] for row in rcpt["steps"]}
    assert by_step["qwen-skills"] == "FAILED"
    assert by_step["qwen-global-rules"] == "FAILED"


@requires_bash_git
def test_qwen_mcp_registration_and_step7_receipt_merge(tmp_path: Path) -> None:
    """cpp_register_qwen_mcp records qwen-second-opinion/qwen-playwright and merges into Step 7 receipt."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Source CLAUDE.md\n", encoding="utf-8")
    (home / ".qwen").mkdir(parents=True)
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    env = _clean_env(home, scratch, cpp_src)
    run_dir = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)],
        env=env, text=True, timeout=15,
    ).strip()
    reg = subprocess.run(
        [
            "bash",
            "-c",
            'source "$CPP_MCP_RUN_DIR/routines.sh"'
            " && cpp_register_qwen_mcp second-opinion"
            " && cpp_register_qwen_mcp playwright",
        ],
        cwd=project,
        env={**env, "CPP_MCP_RUN_DIR": run_dir},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr
    assert (home / ".qwen/settings.json").is_file()

    # Merge into Step 7 receipt under ["qwen"]
    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"), "plan", "--capabilities", '["qwen"]'],
        text=True, timeout=15,
    ))
    all_req = [
        *_base_qwen_steps(),
        {"step": "qwen-skills", "outcome": "installed", "exit_code": 0},
        {"step": "qwen-global-rules", "outcome": "installed", "exit_code": 0},
    ]
    step7 = _extract_block(INIT_DOC, "# CPP_INSTALL_RECEIPT_WRITE_BEGIN", "# CPP_INSTALL_RECEIPT_WRITE_END")
    env2 = _clean_env(
        home, scratch, cpp_src,
        CPP_MCP_RUN_DIR=run_dir,
        CPP_CAPABILITIES_JSON='["qwen"]',
        PROFILE_NAME="not-selected",
        PERMISSION_REPORT="{}",
        STEP_RESULTS_JSON=json.dumps(all_req),
        OFFERED_STEPS_JSON=json.dumps(plan["required_steps"]),
    )
    res7 = subprocess.run(["bash", "-c", step7], cwd=project, env=env2, capture_output=True, text=True, timeout=30)
    assert res7.returncode == 0, res7.stdout + res7.stderr
    assert "CPP Installation Complete" in res7.stdout
    rcpt = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {row["step"]: row["outcome"] for row in rcpt["steps"]}
    assert by_step["qwen-second-opinion"] == "installed"
    assert by_step["qwen-playwright"] == "installed"
    assert "qwen-second-opinion" in rcpt["user_scope"] and "qwen-playwright" in rcpt["user_scope"]


def test_update_and_status_docs_cover_four_harness_qwen_uniformity() -> None:
    """/cpp:update delegates 4 harnesses through cpp-host-update.py; /cpp:status checks Qwen MCP/rules/cmds."""
    update_text = UPDATE_DOC.read_text(encoding="utf-8")
    assert "scripts/cpp-host-update.py" in update_text
    assert "Codex, Antigravity, and Qwen" in update_text
    assert "qwen-skill-sync.py --write" not in update_text

    status_text = STATUS_DOC.read_text(encoding="utf-8")
    assert "scripts/qwen-mcp.py" in status_text
    assert "scripts/qwen-global-rules.py" in status_text
    assert "--qwen-selected yes" in status_text
    assert "QWEN_GLOBAL_RULES" in status_text


def test_qwen_receipt_control_rejects_blind_status_under_pythonoptimize(tmp_path: Path) -> None:
    """controls/cpp-install-receipt/run-case.py discriminates Qwen BAD receipts under PYTHONOPTIMIZE=1."""
    blind = tmp_path / "blind_status.py"
    blind.write_text(
        "import subprocess, sys\n"
        f"real = {str(RECEIPT_HELPER)!r}\n"
        "if sys.argv[1] == 'status':\n"
        "    print('CPP_INSTALL_RECEIPT: receipt complete')\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(subprocess.call([sys.executable, real, *sys.argv[1:]]))\n",
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONOPTIMIZE": "1"}
    case_dir = ROOT / "controls/cpp-install-receipt/cases/bad-qwen-incomplete"
    real_proc = subprocess.run(
        [sys.executable, str(RECEIPT_CONTROL_RUNNER), str(RECEIPT_HELPER), str(case_dir)],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert real_proc.returncode == 1
    assert "CPP Installation Incomplete" in real_proc.stdout

    blind_proc = subprocess.run(
        [sys.executable, str(RECEIPT_CONTROL_RUNNER), str(blind), str(case_dir)],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert blind_proc.returncode == 0
    assert "CPP Installation Complete" in blind_proc.stdout


@requires_bash_git
def test_qwen_init_succeeds_with_preexisting_foreign_only_settings_json(tmp_path: Path) -> None:
    """Codex Pass 3 F1: foreign-only ~/.qwen/settings.json never blocks Qwen skills/global-rules install."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Source CLAUDE.md\n", encoding="utf-8")
    (home / ".qwen").mkdir(parents=True)
    foreign_raw = '{"theme": "default"}\n'
    (home / ".qwen/settings.json").write_text(foreign_raw, encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"), "plan", "--capabilities", '["qwen"]'],
        text=True, timeout=15,
    ))
    _, shell2 = _run_two_shell_qwen_init(project, home, scratch, cpp_src, rev, plan, _base_qwen_steps())
    assert shell2 is not None and shell2.returncode == 0, shell2
    assert "CPP Installation Complete" in shell2.stdout
    rcpt = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {row["step"]: row["outcome"] for row in rcpt["steps"]}
    assert by_step["qwen-skills"] == "installed"
    assert by_step["qwen-global-rules"] == "installed"
    assert (home / ".qwen/settings.json").read_text(encoding="utf-8") == foreign_raw


@requires_bash_git
def test_status_md_executes_qwen_mcp_commands_and_global_rules_blocks(tmp_path: Path) -> None:
    """Codex Pass 3 F3: extracted status.md Qwen global-rules & MCP blocks render exact verdicts cleanly."""
    from lib.qwen_global_rules import write_qwen_global_rules
    from lib.qwen_mcp import default_desired_servers, merge_qwen_mcp

    status_text = STATUS_DOC.read_text(encoding="utf-8")
    step4_block = re.search(
        r'echo "Qwen MCP \(~/.qwen/settings\.json\):"\n(.*?)```',
        status_text,
        re.S,
    )
    assert step4_block, "missing Qwen MCP check block in status.md"
    qwen_mcp_snippet = 'echo "Qwen MCP (~/.qwen/settings.json):"\n' + step4_block.group(1)

    step8b_match = re.search(
        r"## Step 8b:.*?```bash\n(.*?)```",
        status_text,
        re.S,
    )
    assert step8b_match, "missing Step 8b block in status.md"
    rules_match = re.search(
        r'(if \[ -n "\$CPP_DIR" \] && \[ -f "\$CPP_DIR/scripts/qwen-global-rules\.py" \]; then.*?fi)',
        step8b_match.group(1),
        re.S,
    )
    assert rules_match, "missing Qwen global-rules block in status.md Step 8b"
    qwen_rules_snippet = rules_match.group(1)

    # 1. Unselected & absent -> not-applicable for both global rules and MCP
    home_na = tmp_path / "home-na"
    home_na.mkdir()
    env_na = _clean_env(home_na, tmp_path, ROOT, QWEN_SELECTED="auto")
    r_na = subprocess.run(["bash", "-c", qwen_rules_snippet], env=env_na, capture_output=True, text=True, timeout=15)
    assert r_na.returncode == 0, r_na.stderr
    assert "[-] Qwen global rules: not-applicable" in r_na.stdout, r_na.stdout

    m_na = subprocess.run(["bash", "-c", qwen_mcp_snippet], env=env_na, capture_output=True, text=True, timeout=15)
    assert m_na.returncode == 0, m_na.stderr
    assert "[-] not-applicable" in m_na.stdout, m_na.stdout

    # 2. Installed current QWEN.md + Qwen MCP -> [x] current (NOT warning!)
    home_ok = tmp_path / "home-ok"
    (home_ok / ".claude").mkdir(parents=True)
    (home_ok / ".claude/CLAUDE.md").write_text("# Rules\n", encoding="utf-8")
    assert write_qwen_global_rules(home_ok, selected="yes").exit_code == 0
    assert merge_qwen_mcp(home_ok, default_desired_servers(env={})).exit_code == 0

    env_ok = _clean_env(home_ok, tmp_path, ROOT, QWEN_SELECTED="yes")
    r_ok = subprocess.run(["bash", "-c", qwen_rules_snippet], env=env_ok, capture_output=True, text=True, timeout=15)
    assert r_ok.returncode == 0, r_ok.stderr
    assert "[x] ~/.qwen/QWEN.md: current" in r_ok.stdout, r_ok.stdout
    assert "[!]" not in r_ok.stdout, r_ok.stdout

    m_ok = subprocess.run(["bash", "-c", qwen_mcp_snippet], env=env_ok, capture_output=True, text=True, timeout=15)
    assert m_ok.returncode == 0, m_ok.stderr
    assert "[x] current (static config only; live server not probed)" in m_ok.stdout, m_ok.stdout

    # 3. Stale QWEN.md -> warning line naming stale
    (home_ok / ".claude/CLAUDE.md").write_text("# Updated Rules\n", encoding="utf-8")
    r_stale = subprocess.run(["bash", "-c", qwen_rules_snippet], env=env_ok, capture_output=True, text=True, timeout=15)
    assert r_stale.returncode == 0
    assert "[!] Qwen global rules: stale" in r_stale.stdout, r_stale.stdout
