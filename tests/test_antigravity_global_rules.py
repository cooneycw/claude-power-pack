"""Tests for Antigravity Option B global rules sync/check (#1890)."""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "antigravity-global-rules.py"
sys.path.insert(0, str(ROOT))

from lib.antigravity_global_rules import (  # noqa: E402
    AGY_RULE_MAX_BYTES,
    EXTRAS_HEADING,
    MARKER,
    OversizeRuleError,
    build,
    check,
    render,
    write,
)
from lib.host_update.antigravity import AntigravityAdapter  # noqa: E402


def _make_exact_source(target_total_bytes: int, *, tail: str = "TAIL_MARKER") -> str:
    head = "# Global Rules\n\nHEAD_MARKER\n\n"
    suffix = f"\n{tail}\n"
    overhead = len(render(head + suffix, None).encode("utf-8"))
    pad = target_total_bytes - overhead
    assert pad >= 0
    src = head + ("x" * pad) + suffix
    assert len(render(src, None).encode("utf-8")) == target_total_bytes
    return src


def _run_cli(
    home: Path,
    *args: str,
    cwd: Path | None = None,
    agy_config: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPT), "--home", str(home)]
    if agy_config is not None:
        cmd += ["--agy-config", str(agy_config)]
    cmd += list(args)
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home)}
    return subprocess.run(cmd, cwd=cwd or ROOT, env=env, capture_output=True, text=True, check=False)


def _setup_home(
    tmp_path: Path, claude_text: str = "# Global Rules\n\nAlways verify.\n", *, with_agy: bool = True
) -> Path:
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text(claude_text, encoding="utf-8")
    if with_agy:
        (home / ".gemini" / "config").mkdir(parents=True)
    return home


def test_exact_23800_byte_boundary_succeeds_and_23801_fails_closed_at_build_and_install(tmp_path: Path) -> None:
    """Hard 23,800-byte ceiling enforced at both build() and write()/check() with zero silent truncation."""
    ok_src = _make_exact_source(AGY_RULE_MAX_BYTES, tail="TAIL_23800_INTACT")
    built = build(ok_src, None)
    assert len(built.encode("utf-8")) == AGY_RULE_MAX_BYTES
    assert "TAIL_23800_INTACT" in built
    assert MARKER in built

    over_src = _make_exact_source(AGY_RULE_MAX_BYTES + 1, tail="TAIL_23801_OVER")
    with pytest.raises(OversizeRuleError) as exc_info:
        build(over_src, None)
    assert exc_info.value.actual_bytes == AGY_RULE_MAX_BYTES + 1
    assert exc_info.value.max_bytes == AGY_RULE_MAX_BYTES

    home = _setup_home(tmp_path, ok_src)
    w_ok = _run_cli(home, "--write")
    assert w_ok.returncode == 0, w_ok.stdout + w_ok.stderr
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: wrote" in w_ok.stdout
    target = home / ".gemini" / "config" / "GEMINI.md"
    assert len(target.read_bytes()) == AGY_RULE_MAX_BYTES
    assert "TAIL_23800_INTACT" in target.read_text(encoding="utf-8")

    c_ok = _run_cli(home, "--check")
    assert c_ok.returncode == 0
    assert "ANTIGRAVITY_GLOBAL_RULES: current" in c_ok.stdout

    # Grow source by 1 byte -> check reports oversize (exit 3), write refuses without clobbering existing target.
    before_bytes = target.read_bytes()
    (home / ".claude" / "CLAUDE.md").write_text(over_src, encoding="utf-8")
    c_over = _run_cli(home, "--check")
    assert c_over.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES: oversize" in c_over.stdout

    w_over = _run_cli(home, "--write")
    assert w_over.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: refused-oversize" in w_over.stdout
    assert target.read_bytes() == before_bytes, "refused oversize write must not alter or truncate existing target"

    # Fresh target with oversize source writes zero files.
    fresh_home = _setup_home(tmp_path / "fresh", over_src)
    w_fresh = _run_cli(fresh_home, "--write")
    assert w_fresh.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: refused-oversize" in w_fresh.stdout
    assert not (fresh_home / ".gemini" / "config" / "GEMINI.md").exists()


def test_not_applicable_unselected_vs_selected_yes_and_no(tmp_path: Path) -> None:
    home = _setup_home(tmp_path, with_agy=False)
    c_auto = _run_cli(home, "--check")
    assert c_auto.returncode == 5
    assert "ANTIGRAVITY_GLOBAL_RULES: not-applicable" in c_auto.stdout
    assert not (home / ".gemini").exists()

    w_auto = _run_cli(home, "--write")
    assert w_auto.returncode == 5
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: not-applicable" in w_auto.stdout
    assert not (home / ".gemini").exists()

    c_yes = _run_cli(home, "--check", "--selected", "yes")
    assert c_yes.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES: absent" in c_yes.stdout
    assert not (home / ".gemini").exists()

    w_yes = _run_cli(home, "--write", "--selected", "yes")
    assert w_yes.returncode == 0
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: wrote" in w_yes.stdout
    assert (home / ".gemini" / "config" / "GEMINI.md").is_file()

    c_no = _run_cli(home, "--check", "--selected", "no")
    assert c_no.returncode == 5
    assert "ANTIGRAVITY_GLOBAL_RULES: not-applicable" in c_no.stdout


def test_lifecycle_verdicts_absent_written_current_stale_hand_edited_and_unmanaged_adopt(tmp_path: Path) -> None:
    home = _setup_home(tmp_path)
    target = home / ".gemini" / "config" / "GEMINI.md"
    agents = home / ".gemini" / "config" / "AGENTS.md"
    agents_bytes = b"# User global AGENTS.md\nDo not modify or remove.\n"
    agents.write_bytes(agents_bytes)

    # Absent when config dir exists without GEMINI.md.
    c_absent = _run_cli(home, "--check")
    assert c_absent.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES: absent" in c_absent.stdout
    assert "GLOBAL_AGENTS_MD:" in c_absent.stdout

    # Unmanaged file refused without --adopt, backed up cleanly with --adopt.
    unmanaged_text = "# Hand-written AGY rules\nNever clobber.\n"
    target.write_text(unmanaged_text, encoding="utf-8")
    assert _run_cli(home, "--check").returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES: unmanaged" in _run_cli(home, "--check").stdout

    refused = _run_cli(home, "--write")
    assert refused.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: refused" in refused.stdout
    assert target.read_text(encoding="utf-8") == unmanaged_text

    adopted = _run_cli(home, "--write", "--adopt")
    assert adopted.returncode == 0
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: wrote" in adopted.stdout
    backups = sorted((home / ".gemini" / "config").glob("GEMINI.md.pre-cpp-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == unmanaged_text
    assert agents.read_bytes() == agents_bytes

    # Re-writing when current is idempotent.
    again = _run_cli(home, "--write")
    assert again.returncode == 0
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: unchanged" in again.stdout

    # Source change -> stale -> --write updates without --adopt.
    (home / ".claude" / "CLAUDE.md").write_text("# Global Rules\n\nRule 1.\nRule 2.\n", encoding="utf-8")
    c_stale = _run_cli(home, "--check")
    assert c_stale.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES: stale" in c_stale.stdout

    w_refresh = _run_cli(home, "--write")
    assert w_refresh.returncode == 0
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: wrote" in w_refresh.stdout
    assert "Rule 2." in target.read_text(encoding="utf-8")

    # Hand edit -> hand-edited -> refused without --adopt, new non-clobbering backup with --adopt.
    edited = target.read_text(encoding="utf-8") + "\n# Manual edit\n"
    target.write_text(edited, encoding="utf-8")
    c_edited = _run_cli(home, "--check")
    assert c_edited.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES: hand-edited" in c_edited.stdout

    refused_edit = _run_cli(home, "--write")
    assert refused_edit.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: refused" in refused_edit.stdout
    assert target.read_text(encoding="utf-8") == edited

    adopted_edit = _run_cli(home, "--write", "--adopt")
    assert adopted_edit.returncode == 0
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: wrote" in adopted_edit.stdout
    backups_after = sorted((home / ".gemini" / "config").glob("GEMINI.md.pre-cpp-*"))
    assert len(backups_after) == 2
    assert any(b.read_text(encoding="utf-8") == edited for b in backups_after)
    assert agents.read_bytes() == agents_bytes


def test_local_additions_included_and_unreadable_local_fails_closed(tmp_path: Path) -> None:
    home = _setup_home(tmp_path)
    local = home / ".gemini" / "config" / "GEMINI.local.md"
    local.write_text("Prefer explicit worktree isolation.\n", encoding="utf-8")

    w = _run_cli(home, "--write")
    assert w.returncode == 0
    text = (home / ".gemini" / "config" / "GEMINI.md").read_text(encoding="utf-8")
    assert EXTRAS_HEADING in text
    assert "Prefer explicit worktree isolation." in text
    assert _run_cli(home, "--check").returncode == 0

    # Invalid UTF-8 in GEMINI.local.md must fail closed as unknown (exit 4), never silently drop additions.
    local.write_bytes(b"\xff\xfeinvalid-local")
    c_bad = _run_cli(home, "--check")
    assert c_bad.returncode == 4
    assert "ANTIGRAVITY_GLOBAL_RULES: unknown" in c_bad.stdout
    w_bad = _run_cli(home, "--write")
    assert w_bad.returncode == 4
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: unknown" in w_bad.stdout


def test_symlink_refusal_under_option_b_no_symlink_policy(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "secret.md"
    outside_file.write_text("secret\n", encoding="utf-8")

    # 1. ~/.gemini symlinked.
    h1 = _setup_home(tmp_path / "s1", with_agy=False)
    (h1 / ".gemini").symlink_to(outside, target_is_directory=True)
    assert check(h1).exit_code == 4
    assert write(h1).exit_code == 4

    # 2. ~/.gemini/config/GEMINI.md symlinked.
    h2 = _setup_home(tmp_path / "s2")
    (h2 / ".gemini" / "config" / "GEMINI.md").symlink_to(outside_file)
    assert check(h2).exit_code == 4
    assert write(h2, adopt=True).exit_code == 4
    assert outside_file.read_text(encoding="utf-8") == "secret\n"

    # 3. ~/.gemini/config/GEMINI.local.md symlinked.
    h3 = _setup_home(tmp_path / "s3")
    (h3 / ".gemini" / "config" / "GEMINI.local.md").symlink_to(outside_file)
    assert check(h3).exit_code == 4
    assert write(h3).exit_code == 4

    # 4. Lock file symlinked.
    h4 = _setup_home(tmp_path / "s4")
    (h4 / ".gemini" / "config" / ".cpp-skill-install.lock").symlink_to(outside_file)
    assert check(h4).exit_code == 4
    assert write(h4).exit_code == 4


def test_advisory_lock_contention_returns_unknown_exit_4(tmp_path: Path) -> None:
    home = _setup_home(tmp_path)
    lock_file = home / ".gemini" / "config" / ".cpp-skill-install.lock"
    lock_file.write_text("", encoding="utf-8")
    with lock_file.open("r+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            res_check = check(home, lock_timeout=0.05)
            assert res_check.exit_code == 4 and res_check.verdict == "unknown"
            res_write = write(home, lock_timeout=0.05)
            assert res_write.exit_code == 4 and res_write.verdict == "unknown"
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def test_unreadable_source_and_target_return_unknown_exit_4(tmp_path: Path) -> None:
    home = _setup_home(tmp_path)
    claude_md = home / ".claude" / "CLAUDE.md"
    gemini_md = home / ".gemini" / "config" / "GEMINI.md"

    # Invalid UTF-8 works under every uid (including root).
    gemini_md.write_bytes(b"\xff\xfe\x00bad")
    assert check(home).exit_code == 4
    assert write(home, adopt=True).exit_code == 4

    if os.geteuid() != 0:
        gemini_md.unlink()
        os.chmod(claude_md, 0o000)
        try:
            assert check(home).exit_code == 4
            assert write(home).exit_code == 4
        finally:
            os.chmod(claude_md, 0o644)

        assert write(home).exit_code == 0
        os.chmod(gemini_md, 0o000)
        try:
            assert check(home).exit_code == 4
            assert write(home, adopt=True).exit_code == 4
        finally:
            os.chmod(gemini_md, 0o644)


def test_json_output_external_cwd_and_antigravity_adapter_integration(tmp_path: Path) -> None:
    home = _setup_home(tmp_path)
    ext_cwd = tmp_path / "external-cwd"
    ext_cwd.mkdir()

    adapter = AntigravityAdapter(home, selected=True)
    sync_out = adapter.global_rules_sync()
    assert sync_out.exit_code == 0 and sync_out.verdict == "wrote"
    check_out = adapter.global_rules_check()
    assert check_out.exit_code == 0 and check_out.verdict == "current"
    assert check_out.aggregate_budget_measured is False
    assert check_out.max_bytes == AGY_RULE_MAX_BYTES

    proc = _run_cli(home, "--check", "--json", cwd=ext_cwd)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["verdict"] == "current"
    assert data["exit_code"] == 0
    assert data["max_bytes"] == AGY_RULE_MAX_BYTES
    assert data["aggregate_budget_measured"] is False


@pytest.mark.skipif(shutil.which("make") is None, reason="make is required")
def test_makefile_antigravity_global_rules_targets_dry_run() -> None:
    p_write = subprocess.run(
        ["make", "-n", "antigravity-global-rules"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_write.returncode == 0
    assert "scripts/antigravity-global-rules.py --write" in p_write.stdout
    assert "--adopt" not in p_write.stdout

    p_adopt = subprocess.run(
        ["make", "-n", "antigravity-global-rules", "ADOPT=1"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_adopt.returncode == 0
    assert "scripts/antigravity-global-rules.py --write --adopt" in p_adopt.stdout

    p_check = subprocess.run(
        ["make", "-n", "antigravity-global-rules-check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_check.returncode == 0
    assert "scripts/antigravity-global-rules.py --check" in p_check.stdout
