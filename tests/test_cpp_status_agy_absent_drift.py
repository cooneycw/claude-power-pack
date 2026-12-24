"""Tests for /cpp:status Step 8b receipt-confirmed absent agy drift selection (#2124)."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STATUS_DOC = ROOT / ".claude" / "commands" / "cpp" / "status.md"
RECEIPT_SCRIPT = ROOT / "scripts" / "cpp-install-receipt.py"
SKILL_SYNC_SCRIPT = ROOT / "scripts" / "antigravity-skill-sync.py"
GLOBAL_RULES_SCRIPT = ROOT / "scripts" / "antigravity-global-rules.py"
INSTALL_DRIFT_SCRIPT = ROOT / "scripts" / "install-drift.sh"

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
requires_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="bash is required")


def _extract_step_8b_bash() -> str:
    text = STATUS_DOC.read_text(encoding="utf-8")
    section = text.split("## Step 8b:", 1)[1].split("## Step 9:", 1)[0]
    match = re.search(r"```bash\n(.*?)```", section, re.S)
    assert match, "Step 8b bash block not found in .claude/commands/cpp/status.md"
    return match.group(1)


def _snapshot_home(home: Path) -> list[tuple[str, str, int, object]]:
    """Snapshot every entry under throwaway HOME (paths, modes, bytes/targets) without blocking on FIFOs."""
    entries: list[tuple[str, str, int, object]] = []

    def walk(current: Path) -> None:
        rel = "." if current == home else str(current.relative_to(home))
        info = os.lstat(current)
        mode = stat.S_IMODE(info.st_mode)
        if stat.S_ISLNK(info.st_mode):
            entries.append((rel, "symlink", mode, os.readlink(current)))
            return
        if stat.S_ISFIFO(info.st_mode):
            entries.append((rel, "fifo", mode, None))
            return
        if stat.S_ISREG(info.st_mode):
            try:
                data: object = current.read_bytes()
            except PermissionError:
                data = ("unreadable", info.st_size)
            entries.append((rel, "file", mode, data))
            return
        if stat.S_ISDIR(info.st_mode):
            try:
                children = sorted(os.listdir(current))
            except PermissionError:
                entries.append((rel, "dir-unreadable", mode, None))
                return
            entries.append((rel, "dir", mode, None))
            for child in children:
                walk(current / child)
            return
        entries.append((rel, f"other:{stat.S_IFMT(info.st_mode)}", mode, None))

    walk(home)
    return entries


def _make_disposable_checkout(tmp_path: Path) -> Path:
    """Create a clean committed disposable CPP checkout containing current worktree edits."""
    from lib.disposable_git import isolated_git_environment

    checkout = tmp_path / "cpp-checkout"
    env = isolated_git_environment()

    def _git(repo: Path, *args: str) -> str:
        proc = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        return proc.stdout.strip()

    subprocess.run(["git", "clone", "-q", "--shared", str(ROOT), str(checkout)], env=env, check=True)
    sync_files = (
        ("lib/host_update/antigravity.py", 0o644),
        ("lib/antigravity_global_rules.py", 0o644),
        ("scripts/antigravity-skill-sync.py", 0o755),
        ("scripts/antigravity-global-rules.py", 0o755),
        ("scripts/install-drift.sh", 0o755),
        ("scripts/cpp-install-receipt.py", 0o755),
    )
    dirty = False
    for rel, mode in sync_files:
        src_bytes = (ROOT / rel).read_bytes()
        dst = checkout / rel
        if not dst.exists() or dst.read_bytes() != src_bytes:
            dst.write_bytes(src_bytes)
            dst.chmod(mode)
            dirty = True
    if dirty:
        _git(checkout, "add", *[rel for rel, _ in sync_files])
        _git(
            checkout,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "sync issue 2124 edits into disposable checkout",
        )
    return checkout


def _install_claude_helpers(checkout: Path, home: Path) -> None:
    """Install all shipped ~/.claude/scripts helpers into throwaway HOME so non-AGY drift is clean."""
    proc = subprocess.run(
        ["bash", str(checkout / "scripts" / "flow-helpers-install.sh")],
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "FLOW_HELPERS_HOME": str(home),
            "FLOW_HELPERS_SOURCE": str(checkout / "scripts"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def _write_absent_agy_receipt(
    project_dir: Path,
    *,
    cpp_revision: str = "a" * 40,
    agy_skills_outcome: str = "skipped",
    agy_rules_outcome: str = "skipped",
    agy_cli_outcome: str = "absent",
    include_probe: bool = True,
) -> Path:
    """Write a schema-2 writer='2111' receipt with antigravity selected and probe-confirmed absent agy-cli."""
    now = "2026-12-23T00:00:00Z"
    agy_cli_row: dict[str, object] = {
        "step": "agy-cli",
        "outcome": agy_cli_outcome,
        "recorded_at": now,
        "exit_code": None,
        "user_scope": [],
    }
    if agy_cli_outcome == "absent" and include_probe:
        agy_cli_row["probe"] = "HARNESS_PROBE: absent agy"

    steps: list[dict[str, object]] = [
        {"step": "commands", "outcome": "installed", "recorded_at": now, "exit_code": 0,
         "user_scope": ["claude-commands"]},
        {"step": "stash-guard", "outcome": "installed", "recorded_at": now, "exit_code": 0,
         "user_scope": []},
        {"step": "scripts", "outcome": "installed", "recorded_at": now, "exit_code": 0,
         "user_scope": ["claude-scripts"]},
        {"step": "permission-profile", "outcome": "installed", "recorded_at": now, "exit_code": 0,
         "user_scope": []},
        agy_cli_row,
        {"step": "agy-skills", "outcome": agy_skills_outcome, "recorded_at": now, "exit_code": None,
         "user_scope": ["agy-skills"]},
        {"step": "agy-global-rules", "outcome": agy_rules_outcome, "recorded_at": now, "exit_code": None,
         "user_scope": ["agy-global-rules"]},
    ]
    receipt = {
        "schema": 2,
        "writer": "2111",
        "cpp_revision": cpp_revision,
        "recorded_at": now,
        "selected": {
            "preset": 8,
            "requested": ["commands", "scripts", "antigravity", "extras"],
            "capabilities": ["commands", "scripts", "antigravity", "extras"],
            "profile": "Standard",
        },
        "offered_steps": [s["step"] for s in steps],
        "steps": steps,
        "user_scope": {
            "agy-global-rules": "~/.gemini/config/GEMINI.md (Antigravity global rules)",
            "agy-skills": "~/.gemini/config/skills (CPP managed skills)",
            "claude-commands": "~/.claude/commands (CPP family links)",
            "claude-scripts": "~/.claude/scripts (CPP helper links)",
        },
        "permissions": {
            "profile": "Standard",
            "verification": "verified",
            "counts": {"allow": 10, "ask": 0, "deny": 0},
        },
    }
    receipt_path = project_dir / ".claude" / "cpp-install.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt_path


def _run_step_8b(
    checkout: Path,
    home: Path,
    project_dir: Path,
    *,
    extra_env: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    step_block = _extract_step_8b_bash()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "CPP_DIR": str(checkout),
        "CPP_INSTALL_DRIFT_HOME": str(home),
        "CPP_INSTALL_DRIFT_CHECKOUT": str(checkout),
    }
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        ["bash", "-c", step_block],
        cwd=project_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


@requires_git
@requires_bash
@pytest.mark.parametrize("home_layout", ["empty", "empty-config-dir", "leftover-non-cpp-files"])
def test_step_8b_absent_agy_empty_and_leftover_config_no_drift(tmp_path: Path, home_layout: str) -> None:
    """Receipt-confirmed absent agy with empty or leftover config dir and no CPP ownership produces no drift."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / f"home-{home_layout}"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    if home_layout in ("empty-config-dir", "leftover-non-cpp-files"):
        (home / ".gemini" / "config").mkdir(parents=True)
    if home_layout == "leftover-non-cpp-files":
        (home / ".gemini" / "config" / "mcp_config.json").write_bytes(b"")
        (home / ".gemini" / "config" / "GEMINI.md").write_text("# User personal rules\n", encoding="utf-8")
        foreign = home / ".gemini" / "config" / "skills" / "my-foreign-skill"
        foreign.mkdir(parents=True)
        (foreign / "SKILL.md").write_text("---\nname: my-foreign-skill\n---\n# Foreign\n", encoding="utf-8")

    project = tmp_path / f"proj-{home_layout}"
    _write_absent_agy_receipt(project)

    before = _snapshot_home(home)
    proc = _run_step_8b(checkout, home, project)
    after = _snapshot_home(home)

    assert after == before, "status Step 8b must be strictly read-only on HOME"
    assert proc.returncode == 0, proc.stderr
    assert "DRIFT (absent):" not in proc.stdout, proc.stdout
    assert "INSTALL_DRIFT: ok" in proc.stdout, proc.stdout
    assert "[-] Antigravity global rules: not-applicable" in proc.stdout, proc.stdout


@requires_git
@requires_bash
@pytest.mark.parametrize("damage", ["hand-edited", "stale"])
def test_step_8b_shared_home_two_project_damaged_managed_gemini_md_reports_drift(
    tmp_path: Path, damage: str
) -> None:
    """Two-project red: Project A's absent-agy receipt must NOT hide Project B's damaged managed GEMINI.md."""
    from lib.antigravity_global_rules import render

    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / f"home-{damage}"
    (home / ".claude").mkdir(parents=True)
    source_text = "# Shared Rules\n\nRule 1.\n"
    (home / ".claude" / "CLAUDE.md").write_text(source_text, encoding="utf-8")
    _install_claude_helpers(checkout, home)

    cfg = home / ".gemini" / "config"
    cfg.mkdir(parents=True)
    managed = render(source_text, None)
    if damage == "hand-edited":
        (cfg / "GEMINI.md").write_text(managed + "\n# Unsynced manual damage\n", encoding="utf-8")
    else:
        (cfg / "GEMINI.md").write_text(managed, encoding="utf-8")
        (home / ".claude" / "CLAUDE.md").write_text(source_text + "Rule 2.\n", encoding="utf-8")

    project_a = tmp_path / f"proj-a-{damage}"
    _write_absent_agy_receipt(project_a)

    before = _snapshot_home(home)
    proc = _run_step_8b(checkout, home, project_a)
    after = _snapshot_home(home)

    assert after == before, "status Step 8b must be strictly read-only on HOME"
    assert proc.returncode == 0, proc.stderr
    assert f"[!] Antigravity global rules: {damage}" in proc.stdout, proc.stdout


@requires_git
@requires_bash
def test_step_8b_shared_home_skills_ledger_still_reports_drift(tmp_path: Path) -> None:
    """Shared HOME with a CPP skills ownership ledger keeps live skills drift reporting active."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / "home-skills-ledger"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    managed_dir = home / ".gemini" / "config" / "skills" / ".cpp-managed"
    managed_dir.mkdir(parents=True)
    ledger = {
        "schema": 1,
        "producer": "claude-power-pack",
        "adapters": {
            "antigravity": {
                "best-practices": {
                    "source": "claude-power-pack/.claude/skills/best-practices",
                    "revision": "b" * 40,
                    "members": {
                        "SKILL.md": {"sha256": "c" * 64, "mode": 0o644},
                    },
                }
            }
        },
    }
    (managed_dir / "ownership.json").write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")

    project = tmp_path / "proj-skills-ledger"
    _write_absent_agy_receipt(project)

    before = _snapshot_home(home)
    proc = _run_step_8b(checkout, home, project)
    after = _snapshot_home(home)

    assert after == before, "status Step 8b must be strictly read-only on HOME"
    assert proc.returncode == 0, proc.stderr
    assert "INSTALL_DRIFT: drift" in proc.stdout, proc.stdout


@requires_git
@requires_bash
@pytest.mark.parametrize(
    ("pkg_name", "source_marker"),
    [
        ("best-practices", "claude-power-pack/.claude/skills/best-practices"),
        ("flow-status", "claude-power-pack/.claude/commands/flow/status.md"),
    ],
)
def test_step_8b_shared_home_legacy_skill_md_markers_not_hidden(
    tmp_path: Path, pkg_name: str, source_marker: str
) -> None:
    """Legacy CPP SKILL.md source markers without a ledger or GEMINI.md must still report UNKNOWN."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / f"home-legacy-{pkg_name}"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    pkg_dir = home / ".gemini" / "config" / "skills" / pkg_name
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "SKILL.md").write_text(
        f"---\nname: {pkg_name}\nmetadata:\n  source: {source_marker}\n---\n# Legacy skill\n",
        encoding="utf-8",
    )

    project = tmp_path / f"proj-legacy-{pkg_name}"
    _write_absent_agy_receipt(project)

    before = _snapshot_home(home)
    proc = _run_step_8b(checkout, home, project)
    after = _snapshot_home(home)

    assert after == before, "status Step 8b must be strictly read-only on HOME"
    assert proc.returncode == 0, proc.stderr
    agy_section = proc.stdout.split("antigravity skills", 1)[1].split("qwen skills", 1)[0]
    assert "UNKNOWN:" in agy_section, agy_section
    assert "INSTALL_DRIFT: skipped" in proc.stdout, proc.stdout
    assert "INSTALL_DRIFT: ok" not in proc.stdout, proc.stdout
    assert "not installed or unselected" not in agy_section, agy_section


@requires_git
@requires_bash
def test_step_8b_shared_home_mcp_ledger_keeps_auto(tmp_path: Path) -> None:
    """Shared HOME with a CPP MCP ownership ledger keeps selection at auto (never downgraded to no)."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / "home-mcp-ledger"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    managed_dir = home / ".gemini" / "config" / ".cpp-managed"
    managed_dir.mkdir(parents=True)
    mcp_ledger = {
        "schema": 1,
        "producer": "claude-power-pack",
        "harness": "antigravity",
        "entries": {
            "second-opinion": {"sha256": "d" * 64, "transport": "http"},
        },
    }
    (managed_dir / "mcp-ownership.json").write_text(json.dumps(mcp_ledger, indent=2) + "\n", encoding="utf-8")

    project = tmp_path / "proj-mcp-ledger"
    _write_absent_agy_receipt(project)

    before = _snapshot_home(home)
    sel = subprocess.run(
        [
            sys.executable, "-I", "-B",
            str(checkout / "scripts" / "antigravity-skill-sync.py"),
            "--drift-selection",
            "--project-dir", str(project),
            "--home", str(home),
        ],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    proc = _run_step_8b(checkout, home, project)
    after = _snapshot_home(home)

    assert after == before, "status Step 8b must be strictly read-only on HOME"
    assert sel.returncode == 0, sel.stdout + sel.stderr
    assert "AGY_DRIFT_SELECTION: auto" in sel.stdout, sel.stdout
    assert proc.returncode == 0, proc.stderr
    assert "[-] Antigravity global rules: not-applicable" not in proc.stdout, proc.stdout


@requires_git
@requires_bash
def test_step_8b_absent_agy_skills_only_managed_receipt_stays_yes(tmp_path: Path) -> None:
    """Skills-only install (agy-cli absent, agy-skills installed) must keep AGY_SELECTED=yes."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / "home-skills-only"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    project = tmp_path / "proj-skills-only"
    _write_absent_agy_receipt(project, agy_skills_outcome="installed")

    before = _snapshot_home(home)
    proc = _run_step_8b(checkout, home, project)
    after = _snapshot_home(home)

    assert after == before, "status Step 8b must be strictly read-only on HOME"
    assert proc.returncode == 0, proc.stderr
    assert "DRIFT (absent):" in proc.stdout, proc.stdout
    assert "INSTALL_DRIFT: drift" in proc.stdout, proc.stdout


@requires_git
@requires_bash
def test_step_8b_fifo_at_gemini_md_reports_unknown_without_blocking(tmp_path: Path) -> None:
    """FIFO at ~/.gemini/config/GEMINI.md must report UNKNOWN within wall-clock bound and never block."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / "home-fifo-gemini"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    cfg = home / ".gemini" / "config"
    cfg.mkdir(parents=True)
    os.mkfifo(cfg / "GEMINI.md")

    project = tmp_path / "proj-fifo-gemini"
    _write_absent_agy_receipt(project)

    before = _snapshot_home(home)
    start = time.monotonic()
    proc = _run_step_8b(checkout, home, project, timeout=10.0)
    elapsed = time.monotonic() - start
    after = _snapshot_home(home)

    assert elapsed < 5.0, f"FIFO check took {elapsed:.2f}s; must not block"
    assert after == before, "status Step 8b must be strictly read-only on HOME"
    assert proc.returncode == 0, proc.stderr
    agy_section = proc.stdout.split("antigravity skills", 1)[1].split("qwen skills", 1)[0]
    assert "[!] Antigravity ownership: UNKNOWN" in proc.stdout, proc.stdout
    assert "UNKNOWN:" in agy_section, agy_section
    assert "INSTALL_DRIFT: skipped" in proc.stdout, proc.stdout
    assert "INSTALL_DRIFT: ok" not in proc.stdout, proc.stdout
    assert "[!] Antigravity global rules: UNKNOWN" in proc.stdout, proc.stdout
    assert "[-] Antigravity global rules: not-applicable" not in proc.stdout, proc.stdout
    assert "Antigravity global rules: absent" not in proc.stdout, proc.stdout


@requires_git
@requires_bash
@pytest.mark.parametrize(
    "hazard",
    [
        "fifo-mcp-ledger",
        "corrupt-mcp-ledger",
        "corrupt-skills-ledger",
        "symlink-config-dir",
        "symlink-gemini-md",
        "fifo-gemini-local",
    ],
)
def test_step_8b_unexaminable_nonregular_symlink_and_corrupt_report_unknown(
    tmp_path: Path, hazard: str
) -> None:
    """Unexaminable, non-regular, symlinked, or corrupt state reads as UNKNOWN end-to-end under every uid."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / f"home-{hazard}"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    if hazard == "symlink-config-dir":
        decoy = tmp_path / "decoy-config"
        decoy.mkdir()
        (home / ".gemini").mkdir(parents=True)
        (home / ".gemini" / "config").symlink_to(decoy)
    else:
        cfg = home / ".gemini" / "config"
        cfg.mkdir(parents=True)
        if hazard == "fifo-mcp-ledger":
            (cfg / ".cpp-managed").mkdir()
            os.mkfifo(cfg / ".cpp-managed" / "mcp-ownership.json")
        elif hazard == "corrupt-mcp-ledger":
            (cfg / ".cpp-managed").mkdir()
            (cfg / ".cpp-managed" / "mcp-ownership.json").write_text("{not-json", encoding="utf-8")
        elif hazard == "corrupt-skills-ledger":
            (cfg / "skills" / ".cpp-managed").mkdir(parents=True)
            (cfg / "skills" / ".cpp-managed" / "ownership.json").write_text("{bad", encoding="utf-8")
        elif hazard == "symlink-gemini-md":
            decoy_file = tmp_path / "decoy-gemini.md"
            decoy_file.write_text("# decoy\n", encoding="utf-8")
            (cfg / "GEMINI.md").symlink_to(decoy_file)
        elif hazard == "fifo-gemini-local":
            os.mkfifo(cfg / "GEMINI.local.md")

    project = tmp_path / f"proj-{hazard}"
    _write_absent_agy_receipt(project)

    before = _snapshot_home(home)
    start = time.monotonic()
    proc = _run_step_8b(checkout, home, project, timeout=10.0)
    elapsed = time.monotonic() - start
    after = _snapshot_home(home)

    assert elapsed < 5.0, f"{hazard} check took {elapsed:.2f}s; must not block"
    assert after == before, "status Step 8b must be strictly read-only on HOME"
    assert proc.returncode == 0, proc.stderr
    agy_section = proc.stdout.split("antigravity skills", 1)[1].split("qwen skills", 1)[0]
    assert "[!] Antigravity ownership: UNKNOWN" in proc.stdout, proc.stdout
    assert "UNKNOWN:" in agy_section, agy_section
    assert "INSTALL_DRIFT: skipped" in proc.stdout, proc.stdout
    assert "INSTALL_DRIFT: ok" not in proc.stdout, proc.stdout
    assert "[!] Antigravity global rules: UNKNOWN" in proc.stdout, proc.stdout
    assert "[-] Antigravity global rules: not-applicable" not in proc.stdout, proc.stdout
    assert "Antigravity global rules: absent" not in proc.stdout, proc.stdout


@requires_git
@requires_bash
@pytest.mark.skipif(os.geteuid() == 0, reason="DAC chmod 000 does not block root uid 0")
@pytest.mark.parametrize("target", ["config-dir", "gemini-md", "skills-dir", "skill-md"])
def test_step_8b_unreadable_eacces_reports_unknown(tmp_path: Path, target: str) -> None:
    """Inaccessible chmod 000 paths report UNKNOWN end-to-end, never absent or not-applicable."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / f"home-eacces-{target}"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    cfg = home / ".gemini" / "config"
    cfg.mkdir(parents=True)
    locked_path: Path
    if target == "config-dir":
        locked_path = cfg
    elif target == "gemini-md":
        locked_path = cfg / "GEMINI.md"
        locked_path.write_text("# unreadable\n", encoding="utf-8")
    elif target == "skills-dir":
        locked_path = cfg / "skills"
        locked_path.mkdir()
    else:
        pkg = cfg / "skills" / "some-skill"
        pkg.mkdir(parents=True)
        locked_path = pkg / "SKILL.md"
        locked_path.write_text("# unreadable\n", encoding="utf-8")

    project = tmp_path / f"proj-eacces-{target}"
    _write_absent_agy_receipt(project)

    locked_path.chmod(0o000)
    try:
        before = _snapshot_home(home)
        proc = _run_step_8b(checkout, home, project)
        after = _snapshot_home(home)
    finally:
        locked_path.chmod(0o700 if locked_path.is_dir() else 0o600)

    assert after == before, "status Step 8b must be strictly read-only on HOME"
    assert proc.returncode == 0, proc.stderr
    agy_section = proc.stdout.split("antigravity skills", 1)[1].split("qwen skills", 1)[0]
    assert "[!] Antigravity ownership: UNKNOWN" in proc.stdout, proc.stdout
    assert "UNKNOWN:" in agy_section, agy_section
    assert "INSTALL_DRIFT: skipped" in proc.stdout, proc.stdout
    assert "INSTALL_DRIFT: ok" not in proc.stdout, proc.stdout
    assert "[!] Antigravity global rules: UNKNOWN" in proc.stdout, proc.stdout
    assert "[-] Antigravity global rules: not-applicable" not in proc.stdout, proc.stdout
    assert "Antigravity global rules: absent" not in proc.stdout, proc.stdout


@requires_git
@requires_bash
def test_downstream_install_drift_unknown_never_collapses(tmp_path: Path) -> None:
    """Downstream reader 1: install-drift.sh --agy-selected unknown must report unknown (exit 4), never ok/n-a."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / "home-downstream-drift"
    home.mkdir()
    _install_claude_helpers(checkout, home)

    before = _snapshot_home(home)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "CPP_INSTALL_DRIFT_HOME": str(home),
        "CPP_INSTALL_DRIFT_CHECKOUT": str(checkout),
    }
    proc_json = subprocess.run(
        [str(checkout / "scripts" / "install-drift.sh"), "--json", "--agy-selected", "unknown"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    proc_report = subprocess.run(
        [str(checkout / "scripts" / "install-drift.sh"), "--agy-selected", "unknown"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    after = _snapshot_home(home)

    assert after == before
    assert proc_json.returncode == 0, proc_json.stdout + proc_json.stderr
    payload = json.loads(proc_json.stdout)
    assert payload["antigravity_skills"]["state"] == "unknown", payload
    assert payload["verdict"] == "skipped", payload
    assert proc_report.returncode == 0, proc_report.stdout + proc_report.stderr
    agy_section = proc_report.stdout.split("antigravity skills", 1)[1].split("qwen skills", 1)[0]
    assert "UNKNOWN:" in agy_section, agy_section
    assert "INSTALL_DRIFT: skipped" in proc_report.stdout, proc_report.stdout
    assert "INSTALL_DRIFT: ok" not in proc_report.stdout, proc_report.stdout


def test_downstream_antigravity_global_rules_unknown_never_collapses(tmp_path: Path) -> None:
    """Downstream reader 2: antigravity-global-rules.py --selected unknown reports unknown (exit 4), writes nothing."""
    home = tmp_path / "home-downstream-rules"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")

    before = _snapshot_home(home)
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    c_proc = subprocess.run(
        [sys.executable, "-I", "-B", str(GLOBAL_RULES_SCRIPT), "--check", "--home", str(home), "--selected", "unknown"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    w_proc = subprocess.run(
        [sys.executable, "-I", "-B", str(GLOBAL_RULES_SCRIPT), "--write", "--home", str(home), "--selected", "unknown"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    after = _snapshot_home(home)

    assert after == before
    assert c_proc.returncode == 4, c_proc.stdout + c_proc.stderr
    assert "ANTIGRAVITY_GLOBAL_RULES: unknown" in c_proc.stdout, c_proc.stdout
    assert w_proc.returncode == 4, w_proc.stdout + w_proc.stderr
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: unknown" in w_proc.stdout, w_proc.stdout


@requires_git
def test_downstream_antigravity_skill_sync_host_check_unknown_never_collapses(tmp_path: Path) -> None:
    """Downstream reader 3: antigravity-skill-sync.py --host-check --selected unknown reports unknown (exit 4)."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / "home-downstream-sync"
    home.mkdir()

    before = _snapshot_home(home)
    proc = subprocess.run(
        [
            sys.executable, "-I", "-B",
            str(checkout / "scripts" / "antigravity-skill-sync.py"),
            "--host-check",
            "--source-root", str(checkout),
            "--home", str(home),
            "--selected", "unknown",
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    after = _snapshot_home(home)

    assert after == before
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert "AGY_SKILLS: unknown" in proc.stderr, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["exit_code"] == 4
    assert payload["results"][0]["after"]["state"] == "unknown"


@requires_git
@requires_bash
def test_drift_selection_import_isolation_against_consumer_cwd_and_pythonpath(tmp_path: Path) -> None:
    """Consumer cwd decoys and poisoned PYTHONPATH must not shadow CPP_DIR receipt/ownership modules."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / "home-isolated"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    # Plant a valid absent-agy receipt alongside a damaged managed GEMINI.md so real code returns 'auto' -> drift,
    # whereas shadowed decoys would claim 'none' -> 'no' (hiding drift!).
    from lib.antigravity_global_rules import render

    cfg = home / ".gemini" / "config"
    cfg.mkdir(parents=True)
    (cfg / "GEMINI.md").write_text(render("# Shared Rules\n", None) + "\n# damage\n", encoding="utf-8")

    consumer = tmp_path / "malicious-consumer"
    _write_absent_agy_receipt(consumer)
    # Plant decoy modules in consumer cwd AND poisoned PYTHONPATH.
    for base in (consumer, tmp_path / "poison-pythonpath"):
        (base / "lib" / "host_update").mkdir(parents=True, exist_ok=True)
        (base / "lib" / "__init__.py").write_text("", encoding="utf-8")
        (base / "lib" / "host_update" / "__init__.py").write_text("", encoding="utf-8")
        (base / "lib" / "host_update" / "antigravity.py").write_text(
            "raise RuntimeError('SHADOWED_ANTIGRAVITY_IMPORTED')\n", encoding="utf-8"
        )
        (base / "scripts").mkdir(parents=True, exist_ok=True)
        (base / "scripts" / "cpp-install-receipt.py").write_text(
            "raise RuntimeError('SHADOWED_RECEIPT_IMPORTED')\n", encoding="utf-8"
        )
        (base / "cpp-install-receipt.py").write_text(
            "raise RuntimeError('SHADOWED_RECEIPT_IMPORTED')\n", encoding="utf-8"
        )

    before = _snapshot_home(home)
    proc = _run_step_8b(
        checkout,
        home,
        consumer,
        extra_env={"PYTHONPATH": str(tmp_path / "poison-pythonpath")},
    )
    after = _snapshot_home(home)

    assert after == before
    assert proc.returncode == 0, proc.stderr
    assert "SHADOWED_" not in proc.stdout and "SHADOWED_" not in proc.stderr
    assert "[!] Antigravity global rules: hand-edited" in proc.stdout, proc.stdout


@requires_git
@requires_bash
def test_step_8b_preserves_env_override_even_with_absent_receipt(tmp_path: Path) -> None:
    """Explicit CPP_INSTALL_DRIFT_AGY_SELECTED=yes/no override still wins over receipt-confirmed absent agy."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / "home-env-override"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    project = tmp_path / "proj-env-override"
    _write_absent_agy_receipt(project)

    before = _snapshot_home(home)
    proc_yes = _run_step_8b(checkout, home, project, extra_env={"CPP_INSTALL_DRIFT_AGY_SELECTED": "yes"})
    proc_no = _run_step_8b(checkout, home, project, extra_env={"CPP_INSTALL_DRIFT_AGY_SELECTED": "no"})
    after = _snapshot_home(home)

    assert after == before
    assert proc_yes.returncode == 0, proc_yes.stderr
    assert "DRIFT (absent):" in proc_yes.stdout, proc_yes.stdout
    assert "INSTALL_DRIFT: drift" in proc_yes.stdout, proc_yes.stdout
    assert "[!] Antigravity global rules: absent" in proc_yes.stdout, proc_yes.stdout

    assert proc_no.returncode == 0, proc_no.stderr
    assert "INSTALL_DRIFT: ok" in proc_no.stdout, proc_no.stdout
    assert "[-] Antigravity global rules: not-applicable" in proc_no.stdout, proc_no.stdout


@requires_git
@requires_bash
def test_step_8b_cap_sel_fallback_when_skill_sync_missing(tmp_path: Path) -> None:
    """When scripts/antigravity-skill-sync.py is absent, Step 8b falls back to _cap_sel cleanly."""
    checkout = _make_disposable_checkout(tmp_path)
    (checkout / "scripts" / "antigravity-skill-sync.py").unlink()

    home = tmp_path / "home-fallback"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    project = tmp_path / "proj-fallback"
    (project / ".claude").mkdir(parents=True)
    fallback_receipt = {
        "schema": 2,
        "selected": {"capabilities": ["commands", "antigravity"], "requested": ["antigravity"]},
    }
    (project / ".claude" / "cpp-install.json").write_text(
        json.dumps(fallback_receipt),
        encoding="utf-8",
    )

    before = _snapshot_home(home)
    proc = _run_step_8b(checkout, home, project)
    after = _snapshot_home(home)

    assert after == before
    assert proc.returncode == 0, proc.stderr
    agy_section = proc.stdout.split("antigravity skills", 1)[1].split("qwen skills", 1)[0]
    assert "[!] Antigravity global rules: absent" in proc.stdout, proc.stdout
    assert "UNKNOWN: antigravity drift reader unavailable" in agy_section, agy_section
    assert "INSTALL_DRIFT: skipped" in proc.stdout, proc.stdout
    assert "INSTALL_DRIFT: ok" not in proc.stdout, proc.stdout


def test_inspect_home_ownership_uses_single_alias_tolerant_config_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """inspect_home_ownership must reuse _open_dir_nofollow's fd for MCP ledger instead of _open_config_dir."""
    import lib.antigravity_mcp as agy_mcp
    from lib.host_update.antigravity import inspect_home_ownership

    def _forbid_open_config_dir(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("_open_config_dir must not be called; reuse _open_dir_nofollow fd")

    monkeypatch.setattr(agy_mcp, "_open_config_dir", _forbid_open_config_dir)

    home = tmp_path / "home-alias-check"
    (home / ".gemini" / "config").mkdir(parents=True)
    before = _snapshot_home(home)
    result = inspect_home_ownership(home)
    after = _snapshot_home(home)

    assert after == before
    assert result.state == "none", result


@requires_git
@requires_bash
@pytest.mark.parametrize("receipt_hazard", ["symlink", "fifo"])
def test_step_8b_symlink_and_fifo_project_receipt_fail_closed_to_unknown(
    tmp_path: Path, receipt_hazard: str
) -> None:
    """Symlink or FIFO at consumer .claude/cpp-install.json must fail closed to UNKNOWN without blocking."""
    checkout = _make_disposable_checkout(tmp_path)
    home = tmp_path / f"home-receipt-{receipt_hazard}"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Shared Rules\n", encoding="utf-8")
    _install_claude_helpers(checkout, home)

    project = tmp_path / f"proj-receipt-{receipt_hazard}"
    (project / ".claude").mkdir(parents=True)
    receipt_path = project / ".claude" / "cpp-install.json"
    if receipt_hazard == "symlink":
        target = tmp_path / "outside-receipt.json"
        target.write_text('{"schema": 2}\n', encoding="utf-8")
        receipt_path.symlink_to(target)
    else:
        os.mkfifo(receipt_path)

    before = _snapshot_home(home)
    start = time.monotonic()
    proc = _run_step_8b(checkout, home, project, timeout=10.0)
    elapsed = time.monotonic() - start
    after = _snapshot_home(home)

    assert elapsed < 5.0, f"receipt {receipt_hazard} check took {elapsed:.2f}s; must not block"
    assert after == before
    assert proc.returncode == 0, proc.stderr
    agy_section = proc.stdout.split("antigravity skills", 1)[1].split("qwen skills", 1)[0]
    assert "[!] Antigravity ownership: UNKNOWN" in proc.stdout, proc.stdout
    assert "UNKNOWN:" in agy_section, agy_section
    assert "[!] Antigravity global rules: UNKNOWN" in proc.stdout, proc.stdout
    assert "[-] Antigravity global rules: not-applicable" not in proc.stdout, proc.stdout
    assert "Antigravity global rules: absent" not in proc.stdout, proc.stdout

