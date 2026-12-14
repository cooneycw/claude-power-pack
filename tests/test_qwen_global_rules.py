"""Comprehensive tests for Qwen Code global rules (`~/.qwen/QWEN.md`) (#2078 Slice 2)."""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import lib.qwen_global_rules as qgr
from lib.qwen_global_rules import (
    EXIT_DRIFT,
    EXIT_NA,
    EXIT_OK,
    EXIT_UNKNOWN,
    EXTRAS_HEADING,
    build_rules,
    check_qwen_global_rules,
    classify_rules,
    write_qwen_global_rules,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/qwen-global-rules.py"


def _seed_home(tmp_path: Path, source: str = "# Shared Rules\n- Be honest.\n", extras: str | None = None) -> Path:
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".qwen").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text(source, encoding="utf-8")
    if extras is not None:
        (home / ".qwen/QWEN.local.md").write_text(extras, encoding="utf-8")
    return home


def test_build_and_classify_strict_canonical_header_and_hand_edit_precedence():
    src = "# Shared\n- Rule one.\n"
    extras = "- Qwen local preference.\n"
    built = build_rules(src, extras)
    assert src.strip() in built
    assert EXTRAS_HEADING in built and extras.strip() in built
    assert classify_rules(built, built) == "current"

    # Blank/absent extras omit the Qwen-only additions heading
    no_extras = build_rules(src, None)
    blank_extras = build_rules(src, "   \n\t\n")
    assert EXTRAS_HEADING not in no_extras
    assert EXTRAS_HEADING not in blank_extras

    # Source change -> stale
    newer = build_rules(src + "- Rule two.\n", extras)
    assert classify_rules(built, newer) == "stale"

    # Body edit -> hand-edited (takes precedence over stale!)
    edited_body = built + "\n- Hand edit\n"
    assert classify_rules(edited_body, built) == "hand-edited"
    assert classify_rules(edited_body, newer) == "hand-edited"

    # First-line canonical header tampering -> hand-edited (never stale!)
    first, _, body = built.partition("\n")
    assert classify_rules(first + " extra\n" + body, built) == "hand-edited"
    altered_script = first.replace("scripts/qwen-global-rules.py", "other.py") + "\n" + body
    assert classify_rules(altered_script, built) == "hand-edited"
    assert classify_rules(first, built) == "hand-edited"

    # Single valid hex-digit edit in source-sha256 or extras-sha256 -> hand-edited (never stale!)
    def flip_field_hex(header_line: str, field: str) -> str:
        prefix = f"{field}="
        idx = header_line.index(prefix) + len(prefix)
        ch = header_line[idx]
        flipped = "1" if ch == "0" else "0"
        return header_line[:idx] + flipped + header_line[idx + 1:]

    flipped_source = flip_field_hex(first, "source-sha256") + "\n" + body
    flipped_extras = flip_field_hex(first, "extras-sha256") + "\n" + body
    assert classify_rules(flipped_source, built) == "hand-edited"
    assert classify_rules(flipped_extras, built) == "hand-edited"

    # Missing marker -> unmanaged
    assert classify_rules("# Personal rules\n", built) == "unmanaged"


def test_selection_modes_auto_yes_no_and_absent_source_preflight(tmp_path: Path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Shared\n", encoding="utf-8")

    # selected=no -> not-applicable (5), zero writes
    r_no_chk = check_qwen_global_rules(home, selected="no")
    r_no_wr = write_qwen_global_rules(home, selected="no")
    assert r_no_chk.exit_code == EXIT_NA and r_no_chk.verdict == "not-applicable"
    assert r_no_wr.exit_code == EXIT_NA and r_no_wr.verdict == "not-applicable"
    assert not (home / ".qwen").exists()

    # selected=auto with absent ~/.qwen -> not-applicable (5), never creates ~/.qwen
    r_auto_chk = check_qwen_global_rules(home, selected="auto")
    r_auto_wr = write_qwen_global_rules(home, selected="auto")
    assert r_auto_chk.exit_code == EXIT_NA and r_auto_chk.verdict == "not-applicable"
    assert r_auto_wr.exit_code == EXIT_NA and r_auto_wr.verdict == "not-applicable"
    assert not (home / ".qwen").exists()

    # selected=yes with absent ~/.qwen -> check says absent (3); write creates ~/.qwen and writes QWEN.md (0)
    r_yes_chk = check_qwen_global_rules(home, selected="yes")
    assert r_yes_chk.exit_code == EXIT_DRIFT and r_yes_chk.verdict == "absent"
    assert not (home / ".qwen").exists()

    r_yes_wr = write_qwen_global_rules(home, selected="yes")
    assert r_yes_wr.exit_code == EXIT_OK and r_yes_wr.verdict == "current" and r_yes_wr.action == "wrote"
    assert (home / ".qwen/QWEN.md").is_file()

    # selected=yes with missing CLAUDE.md must fail unknown (4) WITHOUT creating ~/.qwen
    home_nosrc = tmp_path / "home-nosrc"
    home_nosrc.mkdir()
    r_nosrc = write_qwen_global_rules(home_nosrc, selected="yes")
    assert r_nosrc.exit_code == EXIT_UNKNOWN and r_nosrc.verdict == "unknown"
    assert not (home_nosrc / ".qwen").exists()


def test_write_refuses_unmanaged_and_header_edits_until_adopt_with_restrictive_0400_backup(tmp_path: Path):
    home = _seed_home(tmp_path, source="# Shared\n- Keep clean.\n", extras="- Local note.\n")
    target = home / ".qwen/QWEN.md"

    # Plant unmanaged 0400 file
    unmanaged_text = "# Personal unmanaged QWEN rules\n"
    target.write_text(unmanaged_text, encoding="utf-8")
    target.chmod(0o400)
    try:
        refused = write_qwen_global_rules(home, adopt=False)
        assert refused.exit_code == EXIT_DRIFT and refused.verdict == "unmanaged" and refused.action == "refused"
        assert target.read_text(encoding="utf-8") == unmanaged_text

        adopted = write_qwen_global_rules(home, adopt=True)
        assert adopted.exit_code == EXIT_OK and adopted.verdict == "current" and adopted.action == "wrote"
        assert adopted.backup_path is not None
        backup_name = Path(adopted.backup_path).name
        backup_file = home / ".qwen" / backup_name
        assert backup_file.is_file()
        assert backup_file.read_text(encoding="utf-8") == unmanaged_text
        # Restrictive 0400 source produces restrictive 0400 backup (existing_mode & 0o600)
        assert (backup_file.stat().st_mode & 0o777) == 0o400
        # Target preserves restrictive owner mode (existing_mode & 0o644 == 0o400)
        assert (target.stat().st_mode & 0o777) == 0o400
    finally:
        target.chmod(0o600)

    # Re-writing unchanged returns action="unchanged"
    unchanged = write_qwen_global_rules(home)
    assert unchanged.exit_code == EXIT_OK and unchanged.action == "unchanged"

    # First-line header tamper refused without --adopt
    first, _, body = target.read_text(encoding="utf-8").partition("\n")
    tampered = first + " hand-edit\n" + body
    target.write_text(tampered, encoding="utf-8")
    target.chmod(0o644)
    ref_hdr = write_qwen_global_rules(home, adopt=False)
    assert ref_hdr.exit_code == EXIT_DRIFT and ref_hdr.verdict == "hand-edited" and ref_hdr.action == "refused"
    assert target.read_text(encoding="utf-8") == tampered

    # Adopting 0644 file caps backup at 0600
    adopt_hdr = write_qwen_global_rules(home, adopt=True)
    assert adopt_hdr.exit_code == EXIT_OK and adopt_hdr.backup_path is not None
    b2 = home / ".qwen" / Path(adopt_hdr.backup_path).name
    assert (b2.stat().st_mode & 0o777) == 0o600

    # Single hex-digit edit in source-sha256 or extras-sha256 is refused on --write without --adopt
    cur = target.read_text(encoding="utf-8")
    h1, _, b_rest = cur.partition("\n")
    for field in ("source-sha256", "extras-sha256"):
        idx = h1.index(f"{field}=") + len(f"{field}=")
        bad_hdr = h1[:idx] + ("1" if h1[idx] == "0" else "0") + h1[idx + 1:]
        tampered_hex = bad_hdr + "\n" + b_rest
        target.write_text(tampered_hex, encoding="utf-8")
        ref = write_qwen_global_rules(home, adopt=False)
        assert ref.exit_code == EXIT_DRIFT and ref.verdict == "hand-edited" and ref.action == "refused"
        assert target.read_text(encoding="utf-8") == tampered_hex


def test_umask_respected_on_new_create_stale_refresh_and_adopt_replacement(tmp_path: Path):
    home = _seed_home(tmp_path)
    prev = os.umask(0o077)
    try:
        res = write_qwen_global_rules(home)
        assert res.exit_code == EXIT_OK
        assert ((home / ".qwen/QWEN.md").stat().st_mode & 0o777) == 0o600
    finally:
        os.umask(prev)

    home2 = _seed_home(tmp_path / "u2")
    prev2 = os.umask(0o022)
    try:
        res2 = write_qwen_global_rules(home2)
        assert res2.exit_code == EXIT_OK
        assert ((home2 / ".qwen/QWEN.md").stat().st_mode & 0o777) == 0o644
    finally:
        os.umask(prev2)

    # Under umask 077, stale refresh of an existing 0644 target tightens it to 0600
    (home2 / ".claude/CLAUDE.md").write_text("# Shared Rules v2\n", encoding="utf-8")
    prev3 = os.umask(0o077)
    try:
        ref = write_qwen_global_rules(home2)
        assert ref.exit_code == EXIT_OK and ref.action == "wrote"
        assert ((home2 / ".qwen/QWEN.md").stat().st_mode & 0o777) == 0o600
        # Under umask 077, adopting an existing 0644 unmanaged file also tightens to 0600
        (home2 / ".qwen/QWEN.md").write_text("# Unmanaged\n", encoding="utf-8")
        (home2 / ".qwen/QWEN.md").chmod(0o644)
        ad = write_qwen_global_rules(home2, adopt=True)
        assert ad.exit_code == EXIT_OK and ad.action == "wrote"
        assert ((home2 / ".qwen/QWEN.md").stat().st_mode & 0o777) == 0o600
    finally:
        os.umask(prev3)


def test_symlinked_home_and_ancestors_and_targets_refused_as_unknown(tmp_path: Path):
    real_home = _seed_home(tmp_path / "real")
    sym_home = tmp_path / "sym-home"
    sym_home.symlink_to(real_home, target_is_directory=True)
    assert check_qwen_global_rules(sym_home).exit_code == EXIT_UNKNOWN
    assert write_qwen_global_rules(sym_home).exit_code == EXIT_UNKNOWN
    assert not (real_home / ".qwen/QWEN.md").exists()

    # Symlinked ancestor above home
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    link_parent = tmp_path / "link-parent"
    link_parent.symlink_to(real_parent, target_is_directory=True)
    nested_home = link_parent / "u"
    assert check_qwen_global_rules(nested_home, selected="yes").exit_code == EXIT_UNKNOWN
    assert write_qwen_global_rules(nested_home, selected="yes").exit_code == EXIT_UNKNOWN
    assert not (real_parent / "u").exists()

    # Symlinked .qwen, .claude, CLAUDE.md, QWEN.md, dangling QWEN.local.md, dangling AGENTS.md, symlinked lock
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    for kind in ("qwen-dir", "claude-dir", "source", "target", "dangling-local", "dangling-agents", "lock"):
        h = _seed_home(tmp_path / f"case-{kind}")
        if kind == "qwen-dir":
            (h / ".qwen").rmdir()
            out_dir = tmp_path / f"out-{kind}"
            out_dir.mkdir()
            (h / ".qwen").symlink_to(out_dir, target_is_directory=True)
        elif kind == "claude-dir":
            (h / ".claude/CLAUDE.md").unlink()
            (h / ".claude").rmdir()
            out_dir = tmp_path / f"out-{kind}"
            out_dir.mkdir()
            (out_dir / "CLAUDE.md").write_text("# Out\n", encoding="utf-8")
            (h / ".claude").symlink_to(out_dir, target_is_directory=True)
        elif kind == "source":
            (h / ".claude/CLAUDE.md").unlink()
            (h / ".claude/CLAUDE.md").symlink_to(outside)
        elif kind == "target":
            (h / ".qwen/QWEN.md").symlink_to(outside)
        elif kind == "dangling-local":
            (h / ".qwen/QWEN.local.md").symlink_to(tmp_path / "missing-local.md")
        elif kind == "dangling-agents":
            (h / ".qwen/AGENTS.md").symlink_to(tmp_path / "missing-agents.md")
        elif kind == "lock":
            (h / ".qwen/.cpp-skill-install.lock").symlink_to(outside)
        assert check_qwen_global_rules(h).exit_code == EXIT_UNKNOWN, kind
        assert write_qwen_global_rules(h).exit_code == EXIT_UNKNOWN, kind


@pytest.mark.parametrize("which", ["source", "target", "local", "agents", "lock"])
def test_fifo_inputs_refused_without_hanging(tmp_path: Path, which: str):
    home = _seed_home(tmp_path)
    if which == "source":
        (home / ".claude/CLAUDE.md").unlink()
        os.mkfifo(home / ".claude/CLAUDE.md")
    elif which == "target":
        os.mkfifo(home / ".qwen/QWEN.md")
    elif which == "local":
        os.mkfifo(home / ".qwen/QWEN.local.md")
    elif which == "agents":
        os.mkfifo(home / ".qwen/AGENTS.md")
    else:
        os.mkfifo(home / ".qwen/.cpp-skill-install.lock")
    assert check_qwen_global_rules(home).exit_code == EXIT_UNKNOWN
    assert write_qwen_global_rules(home).exit_code == EXIT_UNKNOWN


def test_unreadable_and_unwritable_surfaces_distinguished_from_enoent(tmp_path: Path):
    if os.geteuid() == 0:
        pytest.skip("root bypasses POSIX chmod checks")
    # Unreadable QWEN.local.md -> unknown (4), never treated as absent!
    home = _seed_home(tmp_path / "u1", extras="- secret local\n")
    local = home / ".qwen/QWEN.local.md"
    local.chmod(0o000)
    try:
        assert check_qwen_global_rules(home).exit_code == EXIT_UNKNOWN
        assert write_qwen_global_rules(home).exit_code == EXIT_UNKNOWN
    finally:
        local.chmod(0o600)

    # Unreadable ~/.qwen directory -> unknown (4), never not-applicable (5)!
    home2 = _seed_home(tmp_path / "u2")
    qdir2 = home2 / ".qwen"
    qdir2.chmod(0o000)
    try:
        r = check_qwen_global_rules(home2)
        assert r.exit_code == EXIT_UNKNOWN and r.verdict == "unknown"
    finally:
        qdir2.chmod(0o755)

    # Unwritable ~/.qwen directory on --write -> structured unknown (4), zero traceback
    home3 = _seed_home(tmp_path / "u3")
    qdir3 = home3 / ".qwen"
    qdir3.chmod(0o500)
    try:
        r3 = write_qwen_global_rules(home3)
        assert r3.exit_code == EXIT_UNKNOWN and r3.verdict == "unknown"
        cli = subprocess.run(
            [sys.executable, str(SCRIPT), "--write", "--home", str(home3), "--json"],
            capture_output=True, text=True, timeout=30,
        )
        assert cli.returncode == EXIT_UNKNOWN
        assert "Traceback" not in cli.stderr and "QWEN_GLOBAL_RULES: unknown" in cli.stderr
        assert json.loads(cli.stdout)["verdict"] == "unknown"
    finally:
        qdir3.chmod(0o755)


def test_lock_acquired_before_reads_contention_and_unlocked_snapshot_race(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    home = _seed_home(tmp_path)
    lock = home / ".qwen/.cpp-skill-install.lock"
    lock.write_bytes(b"")
    with lock.open("r+b") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert check_qwen_global_rules(home, lock_timeout=0.05).exit_code == EXIT_UNKNOWN
        assert write_qwen_global_rules(home, lock_timeout=0.05).exit_code == EXIT_UNKNOWN
        assert write_qwen_global_rules(home, selected="yes", lock_timeout=0.05).exit_code == EXIT_UNKNOWN

    # Verify --write AND --write --selected yes acquire lock BEFORE reading CLAUDE.md
    events: list[str] = []
    real_lock = qgr._coordination_lock
    real_read_locked = qgr._read_inputs_locked

    from contextlib import contextmanager

    @contextmanager
    def tracked_lock(qwen_fd: int, *, write: bool, timeout: float = 5.0):
        with real_lock(qwen_fd, write=write, timeout=timeout) as acquired:
            events.append("lock")
            yield acquired

    def tracked_read(h: Path, qfd: int):
        events.append("read")
        return real_read_locked(h, qfd)

    monkeypatch.setattr(qgr, "_coordination_lock", tracked_lock)
    monkeypatch.setattr(qgr, "_read_inputs_locked", tracked_read)
    assert write_qwen_global_rules(home).exit_code == EXIT_OK
    assert events == ["lock", "read"]
    events.clear()
    assert write_qwen_global_rules(home, selected="yes").exit_code == EXIT_OK
    assert events == ["lock", "read"]

    monkeypatch.setattr(qgr, "_coordination_lock", real_lock)
    monkeypatch.setattr(qgr, "_read_inputs_locked", real_read_locked)

    # Real lock-order discrimination for --write --selected yes: hold LOCK_EX while CLAUDE.md
    # temporarily has invalid UTF-8, repair CLAUDE.md before releasing LOCK_EX, and verify the
    # waiter blocks on the lock and succeeds (exit 0) against the repaired source (fails on dfa74306).
    claude_file = home / ".claude/CLAUDE.md"
    repaired_src = "# Repaired under lock\n- Fresh rule.\n"
    result_box: list[qgr.QwenGlobalRulesReport] = []
    with lock.open("r+b") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        claude_file.write_bytes(b"\xff\xfeinvalid-utf8")
        worker = threading.Thread(
            target=lambda: result_box.append(write_qwen_global_rules(home, selected="yes", lock_timeout=2.0)),
            daemon=True,
        )
        worker.start()
        time.sleep(0.1)
        claude_file.write_text(repaired_src, encoding="utf-8")
        fcntl.flock(held, fcntl.LOCK_UN)
    worker.join(timeout=5.0)
    assert len(result_box) == 1
    assert result_box[0].exit_code == EXIT_OK and result_box[0].verdict == "current"
    assert repaired_src.strip() in (home / ".qwen/QWEN.md").read_text(encoding="utf-8")

    # Unlocked check never creates lock and retries if lock_present appears mid-read
    lock.unlink()
    assert check_qwen_global_rules(home).exit_code == EXIT_OK
    assert not lock.exists()

    real_snap = qgr._snapshot_meta
    monkeypatch.setattr(qgr, "_snapshot_meta", lambda cfd, qfd: (*real_snap(cfd, qfd)[:4], True))
    assert check_qwen_global_rules(home).exit_code == EXIT_UNKNOWN


@pytest.mark.parametrize("kind", ["lexical", "symlink", "env"])
def test_defer_surface_lexical_physical_and_env_refuse_without_writing(tmp_path: Path, kind: str):
    home = _seed_home(tmp_path)
    if kind == "lexical":
        res = write_qwen_global_rules(home, deferred=("~/.qwen/../.qwen/QWEN.md",))
        assert res.exit_code == EXIT_DRIFT and "deferred" in res.reason.lower()
    elif kind == "symlink":
        (home / "shortcut").symlink_to(home / ".qwen", target_is_directory=True)
        res = write_qwen_global_rules(home, deferred=("~/shortcut/QWEN.md",))
        assert res.exit_code == EXIT_DRIFT and "deferred" in res.reason.lower()
    else:
        env = {k: v for k, v in os.environ.items() if k != "QWEN_HOME"}
        env["CPP_DEFER_SURFACES"] = "~/.qwen/QWEN.md"
        cli = subprocess.run(
            [sys.executable, str(SCRIPT), "--write", "--home", str(home), "--json"],
            env=env, capture_output=True, text=True, timeout=30,
        )
        assert cli.returncode == EXIT_DRIFT
        assert "deferred" in json.loads(cli.stdout)["reason"].lower()
    assert not (home / ".qwen/QWEN.md").exists()


def test_coexisting_agents_md_flagged_informational_without_overriding_current(tmp_path: Path):
    home = _seed_home(tmp_path)
    assert write_qwen_global_rules(home).exit_code == EXIT_OK
    (home / ".qwen/AGENTS.md").write_text("# Extra agents rules\n", encoding="utf-8")
    res = check_qwen_global_rules(home)
    assert res.exit_code == EXIT_OK and res.verdict == "current" and res.coexisting_agents_md is True
    assert "AGENTS.md" in qgr.render_human(res)

    # Whitespace-only AGENTS.md does not warn
    (home / ".qwen/AGENTS.md").write_text("   \n", encoding="utf-8")
    res_blank = check_qwen_global_rules(home)
    assert res_blank.exit_code == EXIT_OK and res_blank.coexisting_agents_md is False


def test_cli_validation_qwen_home_isolation_and_pythonoptimize_from_other_cwd(tmp_path: Path):
    home = _seed_home(tmp_path)
    other_cwd = tmp_path / "elsewhere"
    other_cwd.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "QWEN_HOME")}
    env["PYTHONOPTIMIZE"] = "1"
    # Ambient QWEN_HOME must NOT hijack explicit --home
    hijack_env = dict(env, QWEN_HOME=str(tmp_path / "hijack-qwen"))

    r_wr = subprocess.run(
        [sys.executable, str(SCRIPT), "--write", "--home", str(home), "--json"],
        cwd=other_cwd, env=hijack_env, capture_output=True, text=True, timeout=30,
    )
    assert r_wr.returncode == EXIT_OK, r_wr.stdout + r_wr.stderr
    assert "QWEN_GLOBAL_RULES: current" in r_wr.stderr
    payload = json.loads(r_wr.stdout)
    assert payload["verdict"] == "current" and payload["action"] == "wrote"
    assert not (tmp_path / "hijack-qwen").exists()

    # --quiet prints only verdict line
    r_q = subprocess.run(
        [sys.executable, str(SCRIPT), "--check", "--home", str(home), "--quiet"],
        cwd=other_cwd, env=env, capture_output=True, text=True, timeout=30,
    )
    assert r_q.returncode == EXIT_OK and r_q.stdout.strip() == "QWEN_GLOBAL_RULES: current"

    # Fail-closed CLI argument errors (exit 2)
    for bad_args in (
        ["--adopt"],
        ["--home", ""],
        ["--qwen-config", ""],
        ["--write", "--home", str(home), "--defer-surface", ""],
        ["--write", "--home", str(home), "--defer-surface", "   "],
        ["--lock-timeout", "nan"],
        ["--lock-timeout", "inf"],
        ["--lock-timeout", "-1"],
        ["--lock-timeout", "3601"],
    ):
        r_bad = subprocess.run(
            [sys.executable, str(SCRIPT), *bad_args],
            cwd=other_cwd, env=env, capture_output=True, text=True, timeout=15,
        )
        assert r_bad.returncode == 2, (bad_args, r_bad.returncode, r_bad.stderr)


def test_library_api_rejects_invalid_lock_timeout_as_structured_unknown(tmp_path: Path):
    home = _seed_home(tmp_path)
    for bad_timeout in (float("nan"), float("inf"), float("-inf"), -1.0, 3601.0, 10**400):
        r_chk = check_qwen_global_rules(home, lock_timeout=bad_timeout)
        r_wr = write_qwen_global_rules(home, lock_timeout=bad_timeout)
        assert r_chk.exit_code == EXIT_UNKNOWN and r_chk.verdict == "unknown"
        assert r_wr.exit_code == EXIT_UNKNOWN and r_wr.verdict == "unknown"
    assert not (home / ".qwen/QWEN.md").exists()


def test_custom_qwen_config_reports_effective_target_and_backup_paths(tmp_path: Path):
    home = _seed_home(tmp_path / "h")

    # 1. Under-home custom --qwen-config -> home-redacted ~/custom-qwen/...
    under_home = home / "custom-qwen"
    under_home.mkdir()
    (under_home / "QWEN.md").write_text("# Unmanaged\n", encoding="utf-8")
    r_under = write_qwen_global_rules(home, qwen_dir=under_home, adopt=True)
    assert r_under.exit_code == EXIT_OK
    assert r_under.target_path == "~/custom-qwen/QWEN.md"
    assert r_under.backup_path is not None and r_under.backup_path.startswith("~/custom-qwen/QWEN.md.pre-cpp-")

    # 2. External --qwen-config (outside home) -> effective path, not hardcoded ~/.qwen
    external = tmp_path / "ext-qwen"
    external.mkdir()
    (external / "QWEN.md").write_text("# Unmanaged ext\n", encoding="utf-8")
    r_ext = write_qwen_global_rules(home, qwen_dir=external, adopt=True)
    assert r_ext.exit_code == EXIT_OK
    assert r_ext.target_path == str(external / "QWEN.md")
    assert r_ext.backup_path is not None and r_ext.backup_path.startswith(str(external / "QWEN.md.pre-cpp-"))
    assert str(external / "QWEN.md") in qgr.render_human(r_ext)
