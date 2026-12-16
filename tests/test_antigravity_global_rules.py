"""Tests for Antigravity Option B global rules sync/check (#1890)."""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "antigravity-global-rules.py"
HOST_UPDATE_CLI = ROOT / "scripts" / "cpp-host-update.py"
sys.path.insert(0, str(ROOT))

from lib.antigravity_global_rules import (  # noqa: E402
    AGY_RULE_MAX_BYTES,
    EXTRAS_HEADING,
    MARKER,
    OversizeRuleError,
    _write_atomic,
    build,
    check,
    classify,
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
    return subprocess.run(cmd, cwd=cwd or ROOT, env=env, capture_output=True, text=True, check=False, timeout=15)


def _setup_home(
    tmp_path: Path, claude_text: str = "# Global Rules\n\nAlways verify.\n", *, with_agy: bool = True
) -> Path:
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text(claude_text, encoding="utf-8")
    if with_agy:
        (home / ".gemini" / "config").mkdir(parents=True)
    return home


def test_exact_23800_byte_boundary_pinned_and_enforced_at_build_and_install(tmp_path: Path) -> None:
    """Hard literal 23,800B ceiling cannot be raised and is enforced independently at build and install time."""
    assert AGY_RULE_MAX_BYTES == 23_800
    with pytest.raises(ValueError):
        build("# rule\n", None, max_bytes=24_000)
    with pytest.raises(ValueError):
        build("# rule\n", None, max_bytes=23_801)
    with pytest.raises(ValueError):
        build("# rule\n", None, max_bytes=0)

    ok_src = _make_exact_source(23_800, tail="TAIL_23800_INTACT")
    built = build(ok_src, None)
    assert len(built.encode("utf-8")) == 23_800
    assert "TAIL_23800_INTACT" in built
    assert MARKER in built

    over_src = _make_exact_source(23_801, tail="TAIL_23801_OVER")
    with pytest.raises(OversizeRuleError) as exc_info:
        build(over_src, None)
    assert exc_info.value.actual_bytes == 23_801
    assert exc_info.value.max_bytes == 23_800

    home = _setup_home(tmp_path, ok_src)
    w_ok = _run_cli(home, "--write")
    assert w_ok.returncode == 0, w_ok.stdout + w_ok.stderr
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: wrote" in w_ok.stdout
    target = home / ".gemini" / "config" / "GEMINI.md"
    assert len(target.read_bytes()) == 23_800
    assert "TAIL_23800_INTACT" in target.read_text(encoding="utf-8")

    # Exercise the install-time writer guard independently with pre-rendered 23,801-byte payload.
    before_bytes = target.read_bytes()
    pre_rendered_over = render(over_src, None)
    assert len(pre_rendered_over.encode("utf-8")) == 23_801
    with pytest.raises(OversizeRuleError) as install_exc:
        _write_atomic(target, pre_rendered_over)
    assert install_exc.value.actual_bytes == 23_801
    assert target.read_bytes() == before_bytes, "install-time oversize refusal must not mutate existing target"

    c_ok = _run_cli(home, "--check")
    assert c_ok.returncode == 0
    assert "ANTIGRAVITY_GLOBAL_RULES: current" in c_ok.stdout

    # Grow source to 23,801B -> check reports oversize (exit 3), write refuses without clobbering target.
    (home / ".claude" / "CLAUDE.md").write_text(over_src, encoding="utf-8")
    c_over = _run_cli(home, "--check")
    assert c_over.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES: oversize" in c_over.stdout

    w_over = _run_cli(home, "--write")
    assert w_over.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: refused-oversize" in w_over.stdout
    assert target.read_bytes() == before_bytes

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

    c_absent = _run_cli(home, "--check")
    assert c_absent.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES: absent" in c_absent.stdout
    assert "GLOBAL_AGENTS_MD:" in c_absent.stdout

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

    again = _run_cli(home, "--write")
    assert again.returncode == 0
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: unchanged" in again.stdout

    (home / ".claude" / "CLAUDE.md").write_text("# Global Rules\n\nRule 1.\nRule 2.\n", encoding="utf-8")
    c_stale = _run_cli(home, "--check")
    assert c_stale.returncode == 3
    assert "ANTIGRAVITY_GLOBAL_RULES: stale" in c_stale.stdout

    w_refresh = _run_cli(home, "--write")
    assert w_refresh.returncode == 0
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: wrote" in w_refresh.stdout
    assert "Rule 2." in target.read_text(encoding="utf-8")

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


def test_first_line_header_user_edits_classified_hand_edited_and_preserved(tmp_path: Path) -> None:
    """Prepending or appending user text on the generated header line must classify hand-edited, never stale."""
    home = _setup_home(tmp_path)
    assert _run_cli(home, "--write").returncode == 0
    target = home / ".gemini" / "config" / "GEMINI.md"
    original = target.read_text(encoding="utf-8")

    # 1. Prepend personal instruction to line 1 (body hash still matches!).
    prepended = "PERSONAL_RULE: always keep this. " + original
    assert classify(prepended, original) == "hand-edited"
    target.write_text(prepended, encoding="utf-8")
    c1 = _run_cli(home, "--check")
    assert c1.returncode == 3 and "ANTIGRAVITY_GLOBAL_RULES: hand-edited" in c1.stdout
    w1 = _run_cli(home, "--write")
    assert w1.returncode == 3 and "ANTIGRAVITY_GLOBAL_RULES_WRITE: refused" in w1.stdout
    assert target.read_text(encoding="utf-8") == prepended

    # 2. Append trailing user text on line 1 after `-->`.
    first, sep, rest = original.partition("\n")
    appended = first + " EXTRA_USER_NOTE" + sep + rest
    assert classify(appended, original) == "hand-edited"
    target.write_text(appended, encoding="utf-8")
    c2 = _run_cli(home, "--check")
    assert c2.returncode == 3 and "ANTIGRAVITY_GLOBAL_RULES: hand-edited" in c2.stdout
    w2 = _run_cli(home, "--write")
    assert w2.returncode == 3 and "ANTIGRAVITY_GLOBAL_RULES_WRITE: refused" in w2.stdout
    assert target.read_text(encoding="utf-8") == appended

    # Explicit --adopt backs up the header-edited file before writing.
    adopted = _run_cli(home, "--write", "--adopt")
    assert adopted.returncode == 0
    backups = sorted((home / ".gemini" / "config").glob("GEMINI.md.pre-cpp-*"))
    assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == appended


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

    local.write_bytes(b"\xff\xfeinvalid-local")
    c_bad = _run_cli(home, "--check")
    assert c_bad.returncode == 4
    assert "ANTIGRAVITY_GLOBAL_RULES: unknown" in c_bad.stdout
    w_bad = _run_cli(home, "--write")
    assert w_bad.returncode == 4
    assert "ANTIGRAVITY_GLOBAL_RULES_WRITE: unknown" in w_bad.stdout


def test_complete_no_symlink_confinement_home_claude_external_config_and_leaves(tmp_path: Path) -> None:
    """Refuse symlinked --home, .claude, external --agy-config ancestor, .gemini, GEMINI.md, local, and lock."""
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "secret.md"
    outside_file.write_text("secret\n", encoding="utf-8")

    # 1. Symlinked --home itself.
    real_home = _setup_home(tmp_path / "real-home")
    home_link = tmp_path / "home-link"
    home_link.symlink_to(real_home, target_is_directory=True)
    assert check(home_link).exit_code == 4
    assert write(home_link).exit_code == 4

    # 2. Symlinked .claude parent directory.
    h_claude = tmp_path / "h-claude"
    (h_claude / ".gemini" / "config").mkdir(parents=True)
    ext_claude = tmp_path / "ext-claude"
    ext_claude.mkdir()
    (ext_claude / "CLAUDE.md").write_text("# External\n", encoding="utf-8")
    (h_claude / ".claude").symlink_to(ext_claude, target_is_directory=True)
    assert check(h_claude).exit_code == 4
    assert write(h_claude).exit_code == 4

    # 3. External --agy-config beneath a symlinked directory.
    h_ext = _setup_home(tmp_path / "h-ext", with_agy=False)
    real_ext_parent = tmp_path / "real-ext-parent"
    (real_ext_parent / "cfg").mkdir(parents=True)
    link_ext_parent = tmp_path / "link-ext-parent"
    link_ext_parent.symlink_to(real_ext_parent, target_is_directory=True)
    ext_cfg = link_ext_parent / "cfg"
    assert check(h_ext, agy_config=ext_cfg).exit_code == 4
    assert write(h_ext, agy_config=ext_cfg).exit_code == 4

    # 4. ~/.gemini symlinked.
    h1 = _setup_home(tmp_path / "s1", with_agy=False)
    (h1 / ".gemini").symlink_to(outside, target_is_directory=True)
    assert check(h1).exit_code == 4
    assert write(h1).exit_code == 4

    # 5. ~/.gemini/config/GEMINI.md symlinked.
    h2 = _setup_home(tmp_path / "s2")
    (h2 / ".gemini" / "config" / "GEMINI.md").symlink_to(outside_file)
    assert check(h2).exit_code == 4
    assert write(h2, adopt=True).exit_code == 4
    assert outside_file.read_text(encoding="utf-8") == "secret\n"

    # 6. ~/.gemini/config/GEMINI.local.md symlinked.
    h3 = _setup_home(tmp_path / "s3")
    (h3 / ".gemini" / "config" / "GEMINI.local.md").symlink_to(outside_file)
    assert check(h3).exit_code == 4
    assert write(h3).exit_code == 4

    # 7. Lock file symlinked.
    h4 = _setup_home(tmp_path / "s4")
    (h4 / ".gemini" / "config" / ".cpp-skill-install.lock").symlink_to(outside_file)
    assert check(h4).exit_code == 4
    assert write(h4).exit_code == 4


@pytest.mark.parametrize("fifo_target", ["CLAUDE.md", "GEMINI.local.md", "GEMINI.md"])
def test_non_regular_fifo_inputs_fail_closed_without_hanging(tmp_path: Path, fifo_target: str) -> None:
    """FIFOs at CLAUDE.md, GEMINI.local.md, or GEMINI.md must return unknown (4) immediately without blocking."""
    home = _setup_home(tmp_path)
    if fifo_target == "CLAUDE.md":
        path = home / ".claude" / "CLAUDE.md"
        path.unlink()
    elif fifo_target == "GEMINI.local.md":
        path = home / ".gemini" / "config" / "GEMINI.local.md"
    else:
        path = home / ".gemini" / "config" / "GEMINI.md"
    os.mkfifo(path)

    c = _run_cli(home, "--check")
    assert c.returncode == 4 and "ANTIGRAVITY_GLOBAL_RULES: unknown" in c.stdout
    w = _run_cli(home, "--write")
    assert w.returncode == 4 and "ANTIGRAVITY_GLOBAL_RULES_WRITE: unknown" in w.stdout


def test_inaccessible_config_dir_and_looping_home_return_unknown_never_na_or_absent(tmp_path: Path) -> None:
    """chmod 000 .gemini and looping --home symlink must return unknown (4), never not-applicable (5) or absent (3)."""
    loop_home = tmp_path / "home-loop"
    loop_home.symlink_to(loop_home)
    for sel in ("auto", "yes"):
        assert check(loop_home, selected=sel).exit_code == 4
        assert write(loop_home, selected=sel).exit_code == 4

    if os.geteuid() != 0:
        home = _setup_home(tmp_path / "perm-home")
        gemini_dir = home / ".gemini"
        os.chmod(gemini_dir, 0o000)
        try:
            for sel in ("auto", "yes"):
                res_c = check(home, selected=sel)
                assert res_c.exit_code == 4 and res_c.verdict == "unknown", (sel, res_c)
                res_w = write(home, selected=sel)
                assert res_w.exit_code == 4 and res_w.verdict == "unknown", (sel, res_w)
        finally:
            os.chmod(gemini_dir, 0o755)


def test_source_read_occurs_after_acquiring_advisory_lock(tmp_path: Path) -> None:
    """Mutating CLAUDE.md while LOCK_EX is held must be observed by waiting check() and write()."""
    home = _setup_home(tmp_path, "# Global Rules\n\nVersion 1.\n")
    assert write(home).exit_code == 0
    claude_md = home / ".claude" / "CLAUDE.md"
    lock_file = home / ".gemini" / "config" / ".cpp-skill-install.lock"

    # Hold LOCK_EX, start check(), mutate CLAUDE.md, then release lock -> check() must see `stale`.
    results: dict[str, object] = {}
    with lock_file.open("r+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        t_check = threading.Thread(target=lambda: results.__setitem__("check", check(home, lock_timeout=5.0)))
        t_check.start()
        time.sleep(0.08)
        claude_md.write_text("# Global Rules\n\nVersion 2 updated under lock.\n", encoding="utf-8")
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        t_check.join(timeout=5.0)
    assert results["check"].verdict == "stale"  # type: ignore[attr-defined]
    assert results["check"].exit_code == 3  # type: ignore[attr-defined]

    # Hold LOCK_EX, start write(), mutate CLAUDE.md again, then release -> write() must publish Version 3!
    with lock_file.open("r+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        t_write = threading.Thread(target=lambda: results.__setitem__("write", write(home, lock_timeout=5.0)))
        t_write.start()
        time.sleep(0.08)
        claude_md.write_text("# Global Rules\n\nVersion 3 updated under lock.\n", encoding="utf-8")
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        t_write.join(timeout=5.0)
    assert results["write"].verdict == "wrote"  # type: ignore[attr-defined]
    assert results["write"].exit_code == 0  # type: ignore[attr-defined]
    assert "Version 3 updated under lock." in (home / ".gemini" / "config" / "GEMINI.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("bad_timeout", ["nan", "inf", "-inf", "-1", "3601"])
def test_non_finite_or_out_of_range_lock_timeout_rejected(tmp_path: Path, bad_timeout: str) -> None:
    home = _setup_home(tmp_path)
    proc = _run_cli(home, "--check", "--lock-timeout", bad_timeout)
    assert proc.returncode == 2, (bad_timeout, proc.stdout, proc.stderr)
    val = float(bad_timeout)
    assert check(home, lock_timeout=val).exit_code == 4
    assert write(home, lock_timeout=val).exit_code == 4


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


def test_permissions_preserved_on_adopt_backup_and_umask_077_respected(tmp_path: Path) -> None:
    """Adopting a 0600 file creates a 0600 backup, and --write under umask 077 writes 0600 target."""
    home = _setup_home(tmp_path)
    target = home / ".gemini" / "config" / "GEMINI.md"
    target.write_text("# Private unmanaged rules\n", encoding="utf-8")
    os.chmod(target, 0o600)

    # Run --write --adopt in a child process with umask 077.
    code = (
        "import os, subprocess, sys\n"
        "os.umask(0o077)\n"
        f"rc = subprocess.call([sys.executable, {str(SCRIPT)!r}, '--write', '--adopt', '--home', {str(home)!r}])\n"
        "sys.exit(rc)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr

    backups = sorted((home / ".gemini" / "config").glob("GEMINI.md.pre-cpp-*"))
    assert len(backups) == 1
    assert stat.S_IMODE(backups[0].stat().st_mode) == 0o600
    assert stat.S_IMODE(target.stat().st_mode) == 0o600

    # Also verify under standard umask 022 that adopting a 0600 file STILL keeps backup at 0600.
    home2 = _setup_home(tmp_path / "h2")
    target2 = home2 / ".gemini" / "config" / "GEMINI.md"
    target2.write_text("# Private 0600 file\n", encoding="utf-8")
    os.chmod(target2, 0o600)
    code2 = (
        "import os, subprocess, sys\n"
        "os.umask(0o022)\n"
        f"rc = subprocess.call([sys.executable, {str(SCRIPT)!r}, '--write', '--adopt', '--home', {str(home2)!r}])\n"
        "sys.exit(rc)\n"
    )
    proc2 = subprocess.run([sys.executable, "-c", code2], capture_output=True, text=True, check=False)
    assert proc2.returncode == 0, proc2.stdout + proc2.stderr
    backups2 = sorted((home2 / ".gemini" / "config").glob("GEMINI.md.pre-cpp-*"))
    assert len(backups2) == 1
    assert stat.S_IMODE(backups2[0].stat().st_mode) == 0o600


def test_unreadable_source_and_target_return_unknown_exit_4(tmp_path: Path) -> None:
    home = _setup_home(tmp_path)
    claude_md = home / ".claude" / "CLAUDE.md"
    gemini_md = home / ".gemini" / "config" / "GEMINI.md"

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
    assert check_out.max_bytes == 23_800

    proc = _run_cli(home, "--check", "--json", cwd=ext_cwd)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["verdict"] == "current"
    assert data["exit_code"] == 0
    assert data["max_bytes"] == 23_800
    assert data["aggregate_budget_measured"] is False


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
# Measured bound, a hang guard (issue #2108). CI call durations (s), 2026-12-16:
# 191.3 on pipeline 4345 (slow runner; suite 26:59), 133.7 on 4340, 107.1 on
# 4344. 191.3 s used 80% of the former 240 s mark; 300 s is about 1.6x that
# worst run and 2.8x the 107.1 s of a normal-load run.
@pytest.mark.timeout(300)
def test_cpp_host_update_end_to_end_verifies_and_refreshes_antigravity_global_rules(tmp_path: Path) -> None:
    """Production cpp-host-update.py verify/refresh integrates AGY global rules while preserving HostReport schema 2."""
    from lib.disposable_git import isolated_git_environment

    source = tmp_path / "source"
    env_git = isolated_git_environment()
    clone = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "clone", "--shared", "-q", str(ROOT), str(source)],
        env=env_git,
        capture_output=True,
        text=True,
        check=False,
    )
    assert clone.returncode == 0, clone.stderr
    # Sync uncommitted edits during authoring so the disposable source has the exact code under test.
    dirty = False
    for rel in (
        "lib/antigravity_global_rules.py",
        "lib/host_update/antigravity.py",
        "lib/host_update/host.py",
        "scripts/cpp-host-update.py",
    ):
        src_bytes = (ROOT / rel).read_bytes()
        dst = source / rel
        if not dst.exists() or dst.read_bytes() != src_bytes:
            dst.write_bytes(src_bytes)
            if rel.startswith("scripts/"):
                dst.chmod(0o755)
            dirty = True
    if dirty:
        subprocess.run(["git", "-C", str(source), "add", "."], env=env_git, check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(source),
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "-qm",
                "sync working tree",
            ],
            env=env_git,
            check=True,
        )

    def run_updater(home: Path, *args: str, defer_env: str | None = None) -> tuple[int, dict[str, object]]:
        env = {k: v for k, v in os.environ.items() if k != "CPP_DEFER_SURFACES"}
        if defer_env is not None:
            env["CPP_DEFER_SURFACES"] = defer_env
        proc = subprocess.run(
            [
                sys.executable,
                str(HOST_UPDATE_CLI),
                *args,
                "--source-root",
                str(source),
                "--home",
                str(home),
                "--json",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        assert proc.stdout, proc.stderr
        return proc.returncode, json.loads(proc.stdout)

    home = _setup_home(tmp_path / "main-flow", "# Global Rules\n\nRule A.\n", with_agy=False)

    # 1. Refresh --select antigravity installs skills AND writes GEMINI.md; schema stays 2 with len(INCLUDED) rows.
    from lib.host_update.host import INCLUDED

    rc, rep = run_updater(home, "refresh", "--select", "antigravity")
    assert rc == 0, rep
    assert rep["schema"] == 2
    assert len(rep["results"]) == len(INCLUDED)  # type: ignore[arg-type]
    gemini_md = home / ".gemini" / "config" / "GEMINI.md"
    assert gemini_md.is_file() and "Rule A." in gemini_md.read_text(encoding="utf-8")

    # 2. Verify passes when both skills and global rules are current.
    rc, rep = run_updater(home, "verify", "--select", "antigravity")
    assert rc == 0, rep

    # 3. Mutate CLAUDE.md -> verify detects stale global rules (exit 1) even though skills are current!
    (home / ".claude" / "CLAUDE.md").write_text("# Global Rules\n\nRule A.\nRule B.\n", encoding="utf-8")
    rc, rep = run_updater(home, "verify", "--select", "antigravity")
    assert rc == 1, rep
    agy_row = next(r for r in rep["results"] if r["harness"] == "antigravity")  # type: ignore[union-attr]
    assert agy_row["after"]["state"] == "stale", agy_row
    assert any(
        c["package"] == "global-rules" and c["relative_path"] == "GEMINI.md"
        for c in agy_row["after"]["conflicts"]
    )

    # 3b. Deferring GEMINI.md via CPP_DEFER_SURFACES prevents overwriting stale GEMINI.md.
    stale_before = gemini_md.read_bytes()
    rc, rep = run_updater(home, "refresh", "--select", "antigravity", defer_env="~/.gemini/config/GEMINI.md")
    assert rc == 1, rep
    assert gemini_md.read_bytes() == stale_before

    # 4. Refresh brings GEMINI.md back to current and reports action=refreshed.
    rc, rep = run_updater(home, "refresh", "--select", "antigravity")
    assert rc == 0, rep
    agy_row = next(r for r in rep["results"] if r["harness"] == "antigravity")  # type: ignore[union-attr]
    assert agy_row["action"] == "refreshed"
    assert "Rule B." in gemini_md.read_text(encoding="utf-8")

    # 5. Hand-edited GEMINI.md is refused by refresh until --adopt antigravity:GEMINI.md is passed.
    hand_edited = gemini_md.read_text(encoding="utf-8") + "\n# User edit\n"
    gemini_md.write_text(hand_edited, encoding="utf-8")
    rc, rep = run_updater(home, "refresh", "--select", "antigravity")
    assert rc == 1, rep
    assert gemini_md.read_text(encoding="utf-8") == hand_edited

    rc, rep = run_updater(home, "refresh", "--select", "antigravity", "--adopt", "antigravity:GEMINI.md")
    assert rc == 0, rep
    assert "# User edit" not in gemini_md.read_text(encoding="utf-8")
    backups = sorted((home / ".gemini" / "config").glob("GEMINI.md.pre-cpp-*"))
    assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == hand_edited

    # 6. Removing CLAUDE.md while managed GEMINI.md exists MUST report unknown (exit 4), never current (0).
    (home / ".claude" / "CLAUDE.md").unlink()
    gemini_md.write_text(gemini_md.read_text(encoding="utf-8") + "\n# Tampered without source\n", encoding="utf-8")
    rc, rep = run_updater(home, "verify", "--select", "antigravity")
    assert rc == 4, rep
    agy_row = next(r for r in rep["results"] if r["harness"] == "antigravity")  # type: ignore[union-attr]
    assert agy_row["after"]["state"] == "unknown", agy_row

    # 7. Fresh home with --defer-surface ~/.gemini/config/GEMINI.md does NOT create GEMINI.md.
    home_defer = _setup_home(tmp_path / "defer-fresh", "# Global Rules\n\nRule D.\n", with_agy=False)
    rc, rep = run_updater(
        home_defer, "refresh", "--select", "antigravity", "--defer-surface", "~/.gemini/config/GEMINI.md"
    )
    assert rc == 1, rep
    assert not (home_defer / ".gemini" / "config" / "GEMINI.md").exists()

    # 8. Fresh home with solo --adopt antigravity:GEMINI.md installs skills AND adopts GEMINI.md (exit 0).
    home_solo = _setup_home(tmp_path / "solo-adopt", "# Global Rules\n\nRule S.\n", with_agy=True)
    solo_target = home_solo / ".gemini" / "config" / "GEMINI.md"
    solo_target.write_text("# Unmanaged user GEMINI.md\n", encoding="utf-8")
    rc, rep = run_updater(home_solo, "refresh", "--adopt", "antigravity:GEMINI.md")
    assert rc == 0, rep
    assert (home_solo / ".gemini" / "config" / "skills" / "boot" / "SKILL.md").is_file()
    assert "Rule S." in solo_target.read_text(encoding="utf-8")
    assert len(list((home_solo / ".gemini" / "config").glob("GEMINI.md.pre-cpp-*"))) == 1

    # 9. Combined skill + global-rules adoption succeeds cleanly for BOTH (exit 0).
    home_combo = _setup_home(tmp_path / "combo-adopt", "# Global Rules\n\nRule C.\n", with_agy=True)
    combo_target = home_combo / ".gemini" / "config" / "GEMINI.md"
    combo_target.write_text("# Unmanaged combo GEMINI.md\n", encoding="utf-8")
    unmanaged_skill = home_combo / ".gemini" / "config" / "skills" / "boot" / "SKILL.md"
    unmanaged_skill.parent.mkdir(parents=True)
    unmanaged_skill.write_text("# Unmanaged boot skill\n", encoding="utf-8")
    rc, rep = run_updater(
        home_combo, "refresh", "--adopt", "antigravity:boot", "--adopt", "antigravity:GEMINI.md"
    )
    assert rc == 0, rep
    assert "Rule C." in combo_target.read_text(encoding="utf-8")
    assert "Unmanaged boot skill" not in unmanaged_skill.read_text(encoding="utf-8")

    # 10. Invalid UTF-8 in CLAUDE.md or GEMINI.local.md yields valid schema-2 JSON + exit 4 + diagnostic.
    for bad_kind in ("claude", "local"):
        h_bad = _setup_home(tmp_path / f"bad-utf8-{bad_kind}", "# Valid\n", with_agy=True)
        if bad_kind == "claude":
            (h_bad / ".claude" / "CLAUDE.md").write_bytes(b"\xff\xfeinvalid-claude")
        else:
            (h_bad / ".gemini" / "config" / "GEMINI.local.md").write_bytes(b"\xff\xfeinvalid-local")
        rc, rep = run_updater(h_bad, "refresh", "--select", "antigravity")
        assert rc == 4, (bad_kind, rc, rep)
        assert rep["schema"] == 2
        agy_row = next(r for r in rep["results"] if r["harness"] == "antigravity")  # type: ignore[union-attr]
        assert agy_row["exit_code"] == 4
        assert agy_row["after"]["state"] == "unknown"
        assert "cannot read" in agy_row["reason"] or "cannot be read" in agy_row["reason"]

    # 11. Equivalent deferral spellings (.. normalization + symlink alias via flag and env) protect GEMINI.md.
    home_eq = _setup_home(tmp_path / "defer-equiv", "# Global Rules\n\nRule Eq1.\n", with_agy=False)
    rc, rep = run_updater(home_eq, "refresh", "--select", "antigravity")
    assert rc == 0, rep
    eq_gemini = home_eq / ".gemini" / "config" / "GEMINI.md"
    eq_before = eq_gemini.read_bytes()
    (home_eq / ".claude" / "CLAUDE.md").write_text("# Global Rules\n\nRule Eq2.\n", encoding="utf-8")
    cfg_alias = tmp_path / "agy-cfg-alias"
    cfg_alias.symlink_to(home_eq / ".gemini" / "config", target_is_directory=True)

    # (a) --defer-surface with .. spelling
    rc, rep = run_updater(
        home_eq, "refresh", "--select", "antigravity", "--defer-surface", "~/.gemini/config/../config/GEMINI.md"
    )
    assert rc == 1, rep
    assert eq_gemini.read_bytes() == eq_before

    # (b) --defer-surface with symlink alias to config dir
    rc, rep = run_updater(
        home_eq, "refresh", "--select", "antigravity", "--defer-surface", str(cfg_alias / "GEMINI.md")
    )
    assert rc == 1, rep
    assert eq_gemini.read_bytes() == eq_before

    # (c) CPP_DEFER_SURFACES with symlink alias to config dir
    rc, rep = run_updater(
        home_eq, "refresh", "--select", "antigravity", defer_env=str(cfg_alias / "GEMINI.md")
    )
    assert rc == 1, rep
    assert eq_gemini.read_bytes() == eq_before

    # (d) Symlink alias followed by `../config/GEMINI.md` (realpath BEFORE normpath!) via flag & env.
    home_alias_sub = home_eq / "cfg-alias"
    home_alias_sub.symlink_to(home_eq / ".gemini" / "config", target_is_directory=True)
    rc, rep = run_updater(
        home_eq, "refresh", "--select", "antigravity", "--defer-surface", "~/cfg-alias/../config/GEMINI.md"
    )
    assert rc == 1, rep
    assert eq_gemini.read_bytes() == eq_before
    rc, rep = run_updater(
        home_eq, "refresh", "--select", "antigravity", defer_env="~/cfg-alias/../config/GEMINI.md"
    )
    assert rc == 1, rep
    assert eq_gemini.read_bytes() == eq_before

    # 12. Partial refresh: skills mutate on disk, then read-only config dir blocks GEMINI.md write.
    # Report must NOT return action=not-attempted; must emit valid schema-2 action=failed (exit 1) with diagnostic.
    if os.geteuid() != 0:
        home_part = _setup_home(tmp_path / "partial-ro-cfg", "# Global Rules\n\nRule P1.\n", with_agy=False)
        rc, rep = run_updater(home_part, "refresh", "--select", "antigravity")
        assert rc == 0, rep
        # Trigger both a skill refresh (remove boot/SKILL.md) and a global-rules write (update CLAUDE.md).
        boot_skill = home_part / ".gemini" / "config" / "skills" / "boot" / "SKILL.md"
        boot_skill.unlink()
        (home_part / ".claude" / "CLAUDE.md").write_text("# Global Rules\n\nRule P2.\n", encoding="utf-8")
        cfg_dir = home_part / ".gemini" / "config"
        os.chmod(cfg_dir, 0o555)
        try:
            rc, rep = run_updater(home_part, "refresh", "--select", "antigravity")
            assert rc == 1, rep
            assert rep["schema"] == 2
            assert boot_skill.is_file(), "skills refresh should have restored boot/SKILL.md"
            agy_row = next(r for r in rep["results"] if r["harness"] == "antigravity")  # type: ignore[union-attr]
            assert agy_row["action"] == "failed", agy_row
            assert agy_row["exit_code"] == 1, agy_row
            assert "skills refreshed on disk" in agy_row["reason"], agy_row
            assert "global rules write failed" in agy_row["reason"], agy_row
        finally:
            os.chmod(cfg_dir, 0o755)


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
