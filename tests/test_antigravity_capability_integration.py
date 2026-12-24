"""End-to-end Antigravity capability planning, receipt, update, and status integration (#1893).

Exercises real producer-to-consumer round-trips across:
- scripts/cpp-install-receipt.py (plan -> section -> write -> summary -> status)
- .claude/commands/cpp/init.md (### Antigravity Execution -> fresh-shell Step 7 receipt write)
- .claude/commands/cpp/status.md (Step 1c receipt, Step 4 AGY MCP, Step 8b drift + global rules + commands)
- .claude/commands/cpp/update.md (delegation to scripts/cpp-host-update.py with no per-CLI AGY block)
- scripts/cpp-host-update.py --only-selected isolation
- controls/cpp-install-receipt/run-case.py status consumer discrimination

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

from tests.isolated_env import path_without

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
    m = re.search(rf"{re.escape(start_marker)}\n(.*?){re.escape(end_marker)}", text, re.S)
    assert m and m.group(1).strip(), f"missing marker block {start_marker}..{end_marker} in {doc}"
    return m.group(1)


def _extract_handoff_results(stdout: str) -> str:
    matches = [
        line.removeprefix("CPP_INSTALL_STEP_RESULTS: ")
        for line in stdout.splitlines()
        if line.startswith("CPP_INSTALL_STEP_RESULTS: ")
    ]
    assert len(matches) == 1, f"expected one CPP_INSTALL_STEP_RESULTS handoff line, got {stdout!r}"
    return matches[0]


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
        "lib/host_update/host.py",
        "lib/host_update/links.py",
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
    # Hermetic per #2110: hide any host `agy` so the probe never measures this machine.
    # These cases exercise the skills install, so they opt into skills-only explicitly.
    path = path_without("agy", env.get("PATH", ""))
    env.update(HOME=str(home), TMPDIR=str(scratch), CPP_DIR=str(cpp_dir), PATH=path, CPP_AGY_SKILLS_ONLY="1")
    env.update(extra)
    return env


def _run_two_shell_agy_init(
    project: Path,
    home: Path,
    scratch: Path,
    cpp_src: Path,
    rev: str,
    plan: dict,
    base_steps: list[dict],
    **extra_env: str,
) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    """Run ### Antigravity Execution and Step 7 receipt write in TWO SEPARATE FRESH SHELLS."""
    agy_exec = _extract_block(INIT_DOC, "# CPP_ANTIGRAVITY_EXEC_BEGIN", "# CPP_ANTIGRAVITY_EXEC_END")
    step7 = _extract_block(INIT_DOC, "# CPP_INSTALL_RECEIPT_WRITE_BEGIN", "# CPP_INSTALL_RECEIPT_WRITE_END")
    env1 = _clean_env(
        home, scratch, cpp_src,
        CPP_CAPABILITIES_JSON='["antigravity"]',
        CPP_AGY_REVISION=rev,
        STEP_RESULTS_JSON=json.dumps(base_steps),
        **extra_env,
    )
    shell1 = subprocess.run(
        ["bash", "-c", agy_exec], cwd=project, env=env1, capture_output=True, text=True, timeout=120
    )
    assert shell1.returncode == 0, shell1.stdout + shell1.stderr
    handed_off = _extract_handoff_results(shell1.stdout)

    env2 = _clean_env(
        home, scratch, cpp_src,
        CPP_CAPABILITIES_JSON='["antigravity"]',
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
def test_antigravity_two_shell_roundtrip_and_claude_md_only_change_keeps_skills_already(tmp_path: Path) -> None:
    """Real plan -> Shell 1 Antigravity Execution -> Shell 2 Step 7 -> status; CLAUDE.md edit leaves skills already."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\nKeep edits scoped.\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "plan", "--capabilities", '["antigravity"]'],
        text=True, timeout=15,
    ))
    assert plan["capabilities"] == ["commands", "scripts", "antigravity"]
    assert plan["required_steps"] == ["commands", "stash-guard", "scripts", "permission-profile", "agy-cli",
                                      "agy-skills", "agy-global-rules"]
    base_steps = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "scripts", "outcome": "installed", "exit_code": 0},
        {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
    ]

    # 1. Fresh two-shell install
    _, shell2 = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert shell2.returncode == 0, shell2.stdout + shell2.stderr
    assert "CPP Installation Complete" in shell2.stdout, shell2.stdout + shell2.stderr
    receipt = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {row["step"]: row for row in receipt["steps"]}
    assert by_step["agy-skills"]["outcome"] == "installed"
    assert by_step["agy-global-rules"]["outcome"] == "installed"
    assert receipt["user_scope"]["agy-skills"] == "~/.gemini/config/skills (CPP managed skills)"
    assert receipt["user_scope"]["agy-global-rules"] == "~/.gemini/config/GEMINI.md (Antigravity global rules)"
    assert (home / ".gemini/config/GEMINI.md").is_file()
    assert (home / ".gemini/config/skills").is_dir()

    # 2. Second two-shell run records both AGY steps as "already"
    _, shell2_again = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert shell2_again.returncode == 0, shell2_again.stdout + shell2_again.stderr
    receipt2 = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step2 = {row["step"]: row for row in receipt2["steps"]}
    assert by_step2["agy-skills"]["outcome"] == "already"
    assert by_step2["agy-global-rules"]["outcome"] == "already"

    # 3. Changing ONLY ~/.claude/CLAUDE.md keeps agy-skills="already" while agy-global-rules="installed"
    (home / ".claude/CLAUDE.md").write_text("# Global rules\nUpdated rule line.\n", encoding="utf-8")
    _, shell2_rules = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert shell2_rules.returncode == 0, shell2_rules.stdout + shell2_rules.stderr
    receipt3 = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step3 = {row["step"]: row for row in receipt3["steps"]}
    assert by_step3["agy-skills"]["outcome"] == "already"
    assert by_step3["agy-global-rules"]["outcome"] == "installed"


@requires_bash_git
def test_antigravity_only_init_never_modifies_unrelated_qwen_harness_or_fails_on_qwen_conflict(tmp_path: Path) -> None:
    """AGY-only init (--only-selected) must leave missing/conflicting Qwen files untouched and keep AGY green."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    # Seed a managed Qwen install, then delete its boot/SKILL.md and drop a foreign conflict file
    qwen_init = subprocess.run(
        [
            sys.executable, "-B", str(cpp_src / "scripts/cpp-host-update.py"),
            "refresh", "--source-root", str(cpp_src), "--home", str(home),
            "--revision", rev, "--select", "qwen", "--only-selected", "--json",
        ],
        capture_output=True, text=True, timeout=120,
    )
    assert qwen_init.returncode == 0, qwen_init.stdout + qwen_init.stderr
    qwen_boot = home / ".qwen/skills/boot/SKILL.md"
    assert qwen_boot.is_file()
    qwen_boot.unlink()
    assert not qwen_boot.exists()
    qwen_conflict = home / ".qwen/skills/secrets/SKILL.md"
    if qwen_conflict.is_file():
        qwen_conflict.write_text("# hand-edited qwen conflict\n", encoding="utf-8")

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "plan", "--capabilities", '["antigravity"]'],
        text=True, timeout=15,
    ))
    base_steps = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "scripts", "outcome": "installed", "exit_code": 0},
        {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
    ]
    _, shell2 = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert shell2.returncode == 0, shell2.stdout + shell2.stderr
    assert "CPP Installation Complete" in shell2.stdout, shell2.stdout + shell2.stderr
    # Qwen must remain completely untouched
    assert not qwen_boot.exists(), "AGY-only init must never restore unrelated Qwen files"
    if qwen_conflict.is_file():
        assert qwen_conflict.read_text(encoding="utf-8") == "# hand-edited qwen conflict\n"
    receipt = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {row["step"]: row for row in receipt["steps"]}
    assert by_step["agy-skills"]["outcome"] == "installed"
    assert by_step["agy-global-rules"]["outcome"] == "installed"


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
    base_steps = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "scripts", "outcome": "installed", "exit_code": 0},
        {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
    ]

    # Unadopted two-shell run: must refuse GEMINI.md and record INCOMPLETE receipt,
    # while independently verifying that agy-skills itself installed cleanly.
    _, shell2_refused = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert "CPP Installation Incomplete" in shell2_refused.stdout, shell2_refused.stdout + shell2_refused.stderr
    assert "CPP Installation Complete" not in shell2_refused.stdout
    assert "My hand-authored rules" in (home / ".gemini/config/GEMINI.md").read_text(encoding="utf-8")
    rec_refused = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_refused = {row["step"]: row for row in rec_refused["steps"]}
    assert by_refused["agy-skills"]["outcome"] == "installed"
    assert by_refused["agy-global-rules"]["outcome"] == "FAILED"
    st_inc = subprocess.run(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "status", "--project-dir", str(project), "--cpp-dir", str(cpp_src)],
        capture_output=True, text=True, timeout=15,
    )
    assert st_inc.returncode == 1
    assert "receipt says failed" in st_inc.stdout or "receipt incomplete" in st_inc.stdout

    # Second run while GEMINI.md is still hand-edited/unmanaged: skills are now "already" (not FAILED)
    _, shell2_still = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert "CPP Installation Incomplete" in shell2_still.stdout
    rec_still = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_still = {row["step"]: row for row in rec_still["steps"]}
    assert by_still["agy-skills"]["outcome"] == "already"
    assert by_still["agy-global-rules"]["outcome"] == "FAILED"

    # Explicit adoption two-shell run: backs up unmanaged GEMINI.md and reaches Complete
    _, shell2_adopted = _run_two_shell_agy_init(
        project, home, scratch, cpp_src, rev, plan, base_steps, CPP_AGY_RULES_ADOPT="1"
    )
    assert shell2_adopted.returncode == 0, shell2_adopted.stdout + shell2_adopted.stderr
    assert "CPP Installation Complete" in shell2_adopted.stdout, shell2_adopted.stdout + shell2_adopted.stderr
    backups = list((home / ".gemini/config").glob("GEMINI.md.pre-cpp-*"))
    assert backups, "explicit adopt must retain a non-clobbering backup of unmanaged GEMINI.md"
    assert "My hand-authored rules" in backups[0].read_text(encoding="utf-8")


@requires_bash_git
def test_empty_user_scope_for_required_agy_references_is_rejected_at_write_summary_and_status(tmp_path: Path) -> None:
    """Passing user_scope: [] for AGY steps must fail closed at write, summary, and status."""
    bad_rows = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "scripts", "outcome": "installed", "exit_code": 0},
        {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
        {"step": "agy-skills", "outcome": "installed", "exit_code": 0, "user_scope": []},
        {"step": "agy-global-rules", "outcome": "installed", "exit_code": 0, "user_scope": []},
    ]
    res = subprocess.run(
        [
            sys.executable, str(RECEIPT_HELPER), "write",
            "--project-dir", str(tmp_path), "--revision", "a" * 40,
            "--capabilities", '["antigravity"]', "--profile", "not-selected",
            "--offered-steps", '["commands","stash-guard","agy-skills","agy-global-rules"]',
        ],
        input=json.dumps(bad_rows), capture_output=True, text=True, timeout=15,
    )
    assert res.returncode == 1
    assert "receipt write FAILED" in res.stdout

    # Also verify a tampered on-disk receipt with empty user_scope on AGY steps fails summary and status
    good_rows = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "scripts", "outcome": "installed", "exit_code": 0},
        {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
        {"step": "agy-skills", "outcome": "installed", "exit_code": 0},
        {"step": "agy-global-rules", "outcome": "installed", "exit_code": 0},
    ]
    ok = subprocess.run(
        [
            sys.executable, str(RECEIPT_HELPER), "write",
            "--project-dir", str(tmp_path), "--revision", "a" * 40,
            "--capabilities", '["antigravity"]', "--profile", "not-selected",
            "--offered-steps", '["commands","stash-guard","agy-skills","agy-global-rules"]',
        ],
        input=json.dumps(good_rows), capture_output=True, text=True, timeout=15,
    )
    assert ok.returncode == 0
    receipt_path = tmp_path / ".claude/cpp-install.json"
    data = json.loads(receipt_path.read_text(encoding="utf-8"))
    for row in data["steps"]:
        if row["step"] in ("agy-skills", "agy-global-rules"):
            row["user_scope"] = []
    data["user_scope"].pop("agy-skills")
    data["user_scope"].pop("agy-global-rules")
    receipt_path.write_text(json.dumps(data), encoding="utf-8")

    for cmd in ("summary", "status"):
        chk = subprocess.run(
            [sys.executable, str(RECEIPT_HELPER), cmd, "--project-dir", str(tmp_path), "--revision", "a" * 40],
            capture_output=True, text=True, timeout=15,
        )
        assert chk.returncode == 1
        assert "unreadable or invalid receipt" in chk.stdout


@requires_bash_git
def test_status_step8b_checks_shipped_agy_commands_across_user_and_project_scopes(tmp_path: Path) -> None:
    """status.md Step 8b checks actual shipped .claude/commands/agy/*.md across user and project scopes."""
    status_text = STATUS_DOC.read_text(encoding="utf-8")
    step8b = re.search(r"## Step 8b:.*?```bash\n(.*?)```", status_text, re.S)
    assert step8b is not None
    shipped = sorted(p.name for p in (ROOT / ".claude/commands/agy").glob("*.md"))
    assert shipped, "expected at least one shipped AGY command"
    total = len(shipped)

    home = tmp_path / "home"
    home.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    # 1. Absent in both scopes -> [ ] 0/N installed
    r0 = subprocess.run(
        ["bash", "-c", step8b.group(1)], cwd=project,
        env=_clean_env(home, scratch, ROOT), capture_output=True, text=True, timeout=60,
    )
    assert r0.returncode == 0, r0.stdout + r0.stderr
    assert f"[ ] Antigravity commands: 0/{total} installed" in r0.stdout
    assert "Antigravity global rules: not-applicable" in r0.stdout

    # 2. Partial (1 command in user scope) -> [~] 1/N available
    if total >= 2:
        (home / ".claude/commands/agy").mkdir(parents=True)
        (home / ".claude/commands/agy" / shipped[0]).write_text("# cmd\n", encoding="utf-8")
        r1 = subprocess.run(
            ["bash", "-c", step8b.group(1)], cwd=project,
            env=_clean_env(home, scratch, ROOT), capture_output=True, text=True, timeout=60,
        )
        assert r1.returncode == 0
        assert f"[~] Antigravity commands: 1/{total} available (user=1, project=0)" in r1.stdout

    # 3. Complete via user-scope family symlink -> [x] N/N available (user=N, project=0)
    agy_user_dir = home / ".claude/commands/agy"
    if agy_user_dir.exists():
        shutil.rmtree(agy_user_dir)
    agy_user_dir.parent.mkdir(parents=True, exist_ok=True)
    agy_user_dir.symlink_to(ROOT / ".claude/commands/agy")
    r2 = subprocess.run(
        ["bash", "-c", step8b.group(1)], cwd=project,
        env=_clean_env(home, scratch, ROOT), capture_output=True, text=True, timeout=60,
    )
    assert r2.returncode == 0
    assert f"[x] Antigravity commands: {total}/{total} available (user={total}, project=0)" in r2.stdout


@requires_bash_git
def test_receipt_control_rejects_blind_status_consumer_and_noop_writer(tmp_path: Path) -> None:
    """controls/cpp-install-receipt/run-case.py must fail a blind status consumer and a no-op writer."""
    blind_status = tmp_path / "blind-status.py"
    blind_status.write_text(
        "import subprocess, sys\n"
        f"real = {str(RECEIPT_HELPER)!r}\n"
        "if sys.argv[1] == 'status':\n"
        "    print('CPP_INSTALL_RECEIPT: receipt complete')\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(subprocess.run([sys.executable, real, *sys.argv[1:]]).returncode)\n",
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONOPTIMIZE": "1"}
    for bad_case in (
        "bad-antigravity-incomplete",
        "bad-antigravity-missing-dependency",
        "bad-antigravity-missing-step",
        "bad-antigravity-missing-reference",
    ):
        proc = subprocess.run(
            [sys.executable, str(RECEIPT_CONTROL_RUNNER), str(blind_status),
             str(ROOT / "controls/cpp-install-receipt/cases" / bad_case)],
            env=env, capture_output=True, text=True, timeout=30,
        )
        assert proc.returncode == 0 and "CPP Installation Complete" in proc.stdout, (
            f"{bad_case} failed to expose blind status consumer: {proc.stdout}{proc.stderr}"
        )

    noop_writer = tmp_path / "noop-writer.py"
    noop_writer.write_text(
        "print('CPP_INSTALL_RECEIPT: receipt complete')\n"
        "print('CPP Installation Complete')\n",
        encoding="utf-8",
    )
    proc_good = subprocess.run(
        [sys.executable, str(RECEIPT_CONTROL_RUNNER), str(noop_writer),
         str(ROOT / "controls/cpp-install-receipt/cases/good-repaired-antigravity")],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert proc_good.returncode == 1 and "CPP Installation Incomplete" in proc_good.stdout

    # Silent exit-77 status consumer must fail every BAD AGY case as unknown (not BAD)
    silent77 = tmp_path / "silent-77-status.py"
    silent77.write_text(
        "import subprocess, sys\n"
        f"real = {str(RECEIPT_HELPER)!r}\n"
        "if sys.argv[1] == 'status':\n"
        "    raise SystemExit(77)\n"
        "raise SystemExit(subprocess.run([sys.executable, real, *sys.argv[1:]]).returncode)\n",
        encoding="utf-8",
    )
    for bad_case in (
        "bad-antigravity-incomplete",
        "bad-antigravity-missing-dependency",
        "bad-antigravity-missing-step",
        "bad-antigravity-missing-reference",
    ):
        proc77 = subprocess.run(
            [sys.executable, str(RECEIPT_CONTROL_RUNNER), str(silent77),
             str(ROOT / "controls/cpp-install-receipt/cases" / bad_case)],
            env=env, capture_output=True, text=True, timeout=30,
        )
        assert proc77.returncode == 2, f"{bad_case} accepted exit-77 silent status: {proc77.stdout}{proc77.stderr}"
        assert "CPP_INSTALL_CONTROL: unknown - unexpected status output (exit 77)" in proc77.stdout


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
            {"step": "scripts", "outcome": "installed", "exit_code": 0},
            {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
            # agy is hidden from this PATH, so the writer's own probe confirms absent (#2111).
            {"step": "agy-cli", "outcome": "absent"},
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
    assert not any("antigravity-skill-sync.py" in b for b in fences)
    assert not any("antigravity-global-rules.py" in b for b in fences)
    assert not any("--agy-merge" in b for b in fences)
    assert "no separate per-CLI AGY" in text


def test_init_capability_picker_uses_valid_four_option_questions() -> None:
    """Step 3 AskUserQuestion splits the 10 capabilities across 3 questions with 2-4 options each."""
    step3 = INIT_DOC.read_text(encoding="utf-8").split("## Step 3: Select Capabilities", 1)[1]
    step3 = step3.split("## Step 3b:", 1)[0]
    assert "three multi-select questions" in step3
    groups = re.findall(r"\([1-3]\)\s+([^.;]+)", step3)
    assert len(groups) == 3
    all_opts: list[str] = []
    for grp in groups:
        opts = re.findall(r"\*\*([^*]+)\*\*", grp)
        assert 2 <= len(opts) <= 4, f"question option count must be 2..4, got {opts}"
        all_opts.extend(opts)
    assert set(all_opts) == {
        "commands", "scripts", "MCP servers", "CI/CD host checks",
        "Codex", "Qwen", "Gemma", "Antigravity", "Copilot", "optional extras",
    }
    status_text = STATUS_DOC.read_text(encoding="utf-8")
    assert "Antigravity: [x] skills, GEMINI.md, MCP, {FOUND}/{TOTAL} commands" in status_text


@requires_bash_git
def test_cross_harness_adopt_is_refused_by_both_init_and_host_update(tmp_path: Path) -> None:
    """CPP_AGY_ADOPT=qwen:boot must fail closed in init.md and cpp-host-update.py without touching Qwen."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    # Seed Qwen and hand-edit qwen boot/SKILL.md
    qwen_init = subprocess.run(
        [
            sys.executable, "-B", str(cpp_src / "scripts/cpp-host-update.py"),
            "refresh", "--source-root", str(cpp_src), "--home", str(home),
            "--revision", rev, "--select", "qwen", "--only-selected", "--json",
        ],
        capture_output=True, text=True, timeout=120,
    )
    assert qwen_init.returncode == 0, qwen_init.stdout + qwen_init.stderr
    qwen_boot = home / ".qwen/skills/boot/SKILL.md"
    qwen_boot.write_text("# hand-edited qwen boot\n", encoding="utf-8")

    # 1. init.md ### Antigravity Execution rejects CPP_AGY_ADOPT=qwen:boot
    agy_exec = _extract_block(INIT_DOC, "# CPP_ANTIGRAVITY_EXEC_BEGIN", "# CPP_ANTIGRAVITY_EXEC_END")
    env = _clean_env(
        home, scratch, cpp_src,
        CPP_CAPABILITIES_JSON='["antigravity"]',
        CPP_AGY_REVISION=rev,
        CPP_AGY_ADOPT="qwen:boot",
        STEP_RESULTS_JSON="[]",
    )
    r_init = subprocess.run(["bash", "-c", agy_exec], cwd=project, env=env, capture_output=True, text=True, timeout=30)
    assert r_init.returncode == 1
    assert "must target antigravity:" in r_init.stderr
    assert qwen_boot.read_text(encoding="utf-8") == "# hand-edited qwen boot\n"

    # 2. scripts/cpp-host-update.py --select antigravity --only-selected --adopt qwen:boot refuses before mutation
    r_cli = subprocess.run(
        [
            sys.executable, "-B", str(cpp_src / "scripts/cpp-host-update.py"),
            "refresh", "--source-root", str(cpp_src), "--home", str(home),
            "--revision", rev, "--select", "antigravity", "--only-selected",
            "--adopt", "qwen:boot", "--json",
        ],
        capture_output=True, text=True, timeout=30,
    )
    assert r_cli.returncode == 2
    assert "--adopt harness must be in --select" in r_cli.stderr
    assert qwen_boot.read_text(encoding="utf-8") == "# hand-edited qwen boot\n"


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
    base_steps = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "scripts", "outcome": "installed", "exit_code": 0},
        {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
    ]
    _, shell2 = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert "CPP Installation Incomplete" in shell2.stdout, shell2.stdout + shell2.stderr
    assert "CPP Installation Complete" not in shell2.stdout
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
            {"step": "scripts", "outcome": "installed", "exit_code": 0},
            {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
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


@requires_bash_git
def test_deferred_skills_surface_records_failed_and_incomplete_receipt(tmp_path: Path) -> None:
    """CPP_DEFER_SURFACES=~/.gemini/config/skills must refuse fallback and keep receipt incomplete."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "plan", "--capabilities", '["antigravity"]'],
        text=True, timeout=15,
    ))
    base_steps = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "scripts", "outcome": "installed", "exit_code": 0},
        {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
    ]

    # First install cleanly so skills ARE current on disk (the exact case that tricked an undeferred fallback)
    _, ok = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert ok.returncode == 0 and "CPP Installation Complete" in ok.stdout

    # Now defer ~/.gemini/config/skills: fallback must respect CPP_DEFER_SURFACES and record FAILED -> Incomplete
    _, deferred_run = _run_two_shell_agy_init(
        project, home, scratch, cpp_src, rev, plan, base_steps,
        CPP_DEFER_SURFACES="~/.gemini/config/skills",
    )
    assert "CPP Installation Incomplete" in deferred_run.stdout, deferred_run.stdout + deferred_run.stderr
    assert "CPP Installation Complete" not in deferred_run.stdout
    saved = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {s["step"]: s for s in saved["steps"]}
    assert by_step["agy-skills"]["outcome"] == "FAILED"


@requires_bash_git
def test_non_mutating_preflight_failure_with_invalid_utf8_claude_md_records_skills_already(tmp_path: Path) -> None:
    """Current skills + invalid UTF-8 CLAUDE.md (non-mutating exit 4) must record agy-skills=already."""
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(cpp_src / "scripts/cpp-install-receipt.py"),
         "plan", "--capabilities", '["antigravity"]'],
        text=True, timeout=15,
    ))
    base_steps = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "scripts", "outcome": "installed", "exit_code": 0},
        {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
    ]

    # Seed current AGY skills + GEMINI.md
    _, ok = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert ok.returncode == 0 and "CPP Installation Complete" in ok.stdout

    # Corrupt CLAUDE.md with invalid UTF-8 -> preflight fails (exit 4, action=not-attempted)
    (home / ".claude/CLAUDE.md").write_bytes(b"\xff\xfe\xfd")
    _, res = _run_two_shell_agy_init(project, home, scratch, cpp_src, rev, plan, base_steps)
    assert "CPP Installation Incomplete" in res.stdout, res.stdout + res.stderr
    assert "CPP Installation Complete" not in res.stdout
    saved = json.loads((project / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    by_step = {s["step"]: s for s in saved["steps"]}
    assert by_step["agy-skills"]["outcome"] == "already"
    assert by_step["agy-global-rules"]["outcome"] in ("unverified", "FAILED")


def _agy_block_rows(tmp_path: Path, *, fake_agy: bool, skills_only: bool,
                    login_rc: int = 9) -> tuple[list[dict], Path]:
    home = tmp_path / "home"
    home.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    cpp_src, rev = _make_clean_cpp_snapshot(tmp_path)
    env = _clean_env(home, scratch, cpp_src, CPP_CAPABILITIES_JSON='["antigravity"]', CPP_AGY_REVISION=rev)
    if not skills_only:
        env.pop("CPP_AGY_SKILLS_ONLY")
    if fake_agy:
        from lib import agy_run

        measured_ver = agy_run.AGY_MEASURED_VERSIONS[-1]
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        calls = tmp_path / "agy-calls"
        (bin_dir / "agy").write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$*\" >> '{calls}'\n"
            f"[ \"$1\" = --version ] && echo {measured_ver} && exit 0\n"
            f"[ \"$1 $2\" = 'login --status' ] && exit {login_rc}\n"
            "exit 9\n")
        (bin_dir / "agy").chmod(0o755)
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    block = _extract_block(INIT_DOC, "# CPP_ANTIGRAVITY_EXEC_BEGIN", "# CPP_ANTIGRAVITY_EXEC_END")
    result = subprocess.run(["bash", "-c", block], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(_extract_handoff_results(result.stdout)), home


@requires_bash_git
def test_absent_agy_without_skills_only_records_absent_and_writes_nothing(tmp_path: Path) -> None:
    """#2111: absent agy is a supported outcome; skills need an explicit skills-only choice."""
    rows, home = _agy_block_rows(tmp_path, fake_agy=False, skills_only=False)
    by_step = {row["step"]: row["outcome"] for row in rows}
    assert by_step == {"agy-cli": "absent", "agy-skills": "skipped", "agy-global-rules": "skipped",
                       "agy-status": "skipped"}
    assert not (home / ".gemini").exists()


@requires_bash_git
@pytest.mark.parametrize(("login_rc", "status"), [(0, "installed"), (9, "skipped")],
                         ids=["signed-in", "not-signed-in"])
def test_present_agy_records_cli_already_and_its_exact_status_verdict(tmp_path: Path, login_rc: int,
                                                                       status: str) -> None:
    """#2111: a fake agy (pinned version) on PATH reads present, and agy-status is the real
    agy-run.py status verdict: signed in -> installed, refused login -> skipped, never init failure."""
    rows, _ = _agy_block_rows(tmp_path, fake_agy=True, skills_only=False, login_rc=login_rc)
    by_step = {row["step"]: row["outcome"] for row in rows}
    assert by_step["agy-cli"] == "already"
    assert by_step["agy-status"] == status
    assert by_step["agy-skills"] in {"installed", "already"}
    assert "login --status" in (tmp_path / "agy-calls").read_text().splitlines(), "status must probe login"
