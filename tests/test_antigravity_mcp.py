"""Comprehensive tests for Antigravity (AGY 1.5.30) MCP merge, drift, and health (#1891)."""
from __future__ import annotations

import fcntl
import http.client
import http.server
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import lib.antigravity_mcp as agy_mcp
from lib.antigravity_mcp import (
    EXIT_CURRENT,
    EXIT_DRIFT,
    EXIT_NOT_APPLICABLE,
    EXIT_UNKNOWN,
    MAX_CONFIG_BYTES,
    check_agy_mcp,
    classify_transport,
    default_desired_servers,
    merge_agy_mcp,
    redact_server_entry,
    render_report,
    verify_stdio_nonce,
    verify_streamable_http_nonce,
)
from lib.host_update.host import HostReport, check_antigravity_mcp, merge_antigravity_mcp, registry

ROOT = Path(__file__).resolve().parents[1]
MCP_DRIFT = ROOT / "scripts/mcp-drift.py"
MCP_STATE = ROOT / "scripts/cpp-mcp-state.py"
INIT_DOC = ROOT / ".claude/commands/cpp/init.md"
STATUS_DOC = ROOT / ".claude/commands/cpp/status.md"


def test_default_catalog_uses_measured_agy_transports_and_respects_second_opinion_url():
    desired = default_desired_servers(env={"SECOND_OPINION_URL": "http://127.0.0.1:18080"})
    assert desired["second-opinion"] == {"disabled": False, "serverUrl": "http://127.0.0.1:18080/mcp"}
    assert desired["playwright"] == {"args": ["-y", "@playwright/mcp@latest"], "command": "npx", "disabled": False}
    assert classify_transport(desired["second-opinion"]) == ("streamable-http", "")
    assert classify_transport(desired["playwright"]) == ("stdio", "")

    already_mcp = default_desired_servers(("second-opinion",), env={"SECOND_OPINION_URL": "https://example.test/mcp"})
    assert already_mcp["second-opinion"]["serverUrl"] == "https://example.test/mcp"


@pytest.mark.parametrize(
    "entry,fragment",
    [
        ({"serverUrl": "http://127.0.0.1:8080/sse"}, "legacy SSE (/sse)"),
        ({"url": "http://127.0.0.1:8080/sse"}, "legacy SSE (/sse)"),
        ({"url": "http://127.0.0.1:8080/mcp"}, "legacy 'url' key"),
        ({"type": "sse", "serverUrl": "http://127.0.0.1:8080/mcp"}, "type: sse"),
        ({"type": "stdio", "serverUrl": "http://127.0.0.1:8080/mcp"}, "requires 'command'"),
        ({"type": "http", "command": "npx", "args": []}, "requires 'serverUrl'"),
        ({"type": "streamable-http", "command": "npx"}, "requires 'serverUrl'"),
        ({"command": "npx", "serverUrl": "http://127.0.0.1:8080/mcp"}, "ambiguous"),
        ({"serverUrl": "ftp://127.0.0.1:8080/mcp"}, "http(s) scheme"),
        ({"serverUrl": "http://bad host:8080/mcp"}, "whitespace"),
        ({"serverUrl": "http://bad\thost:8080/mcp"}, "whitespace"),
        ({"serverUrl": "http://host<bad>:8080/mcp"}, "valid hostname"),
        ({"command": ""}, "non-empty string"),
        ({}, "missing valid"),
    ],
)
def test_transport_policy_rejects_legacy_sse_and_malformed_entries(entry: dict, fragment: str):
    kind, reason = classify_transport(entry)
    assert kind == "unsupported-transport"
    assert fragment in reason


@pytest.mark.parametrize(
    "bad_spec",
    [
        {"serverUrl": "http://127.0.0.1:8080/sse"},
        {"type": "sse", "serverUrl": "http://127.0.0.1:8080/mcp"},
        {"url": "http://127.0.0.1:8080/mcp"},
        {"type": "stdio", "serverUrl": "http://127.0.0.1:8080/mcp"},
        {"type": "http", "command": "npx"},
    ],
)
def test_desired_unsupported_transport_returns_unsupported_transport_verdict(tmp_path: Path, bad_spec: dict):
    home = tmp_path / "home"
    r_chk = check_agy_mcp(home, {"second-opinion": bad_spec}, selected=True)
    r_mrg = merge_agy_mcp(home, {"second-opinion": bad_spec})
    assert r_chk.exit_code == EXIT_DRIFT and r_chk.verdict == "unsupported-transport"
    assert r_mrg.exit_code == EXIT_DRIFT and r_mrg.verdict == "unsupported-transport"
    assert not home.exists()


def test_redaction_and_endpoint_privacy_withhold_host_path_secrets_and_stdio_timeout_args(tmp_path: Path):
    secret = "tok-super-secret-value-999"
    mixed_host = "InternalHost-XyZ.example.invalid"
    secret_path = "SecretPathSegment"
    stdio_marker = "STDIO_SECRET_ARG_TOKEN_999"
    entry_http = {
        "serverUrl": f"https://admin:{secret}@{mixed_host}:8443/{secret_path}/mcp?api_key={secret}",
        "headers": {"Authorization": f"Bearer {secret}"},
    }
    entry_stdio = {
        "command": "npx",
        "args": ["-y", "@pkg/server", "--synthetic-marker", stdio_marker],
        "env": {"API_KEY": secret},
    }
    http_summary = redact_server_entry(entry_http)
    stdio_summary = redact_server_entry(entry_stdio)
    assert http_summary == "http https://(value withheld)"
    assert stdio_summary == "stdio npx (4 arg(s), redacted)"
    for forbidden in (secret, mixed_host, mixed_host.lower(), "8443", secret_path, "admin"):
        assert forbidden not in http_summary
    for forbidden in (secret, stdio_marker, "--synthetic-marker", "-y", "@pkg/server"):
        assert forbidden not in stdio_summary

    # Verify full check/merge/render/CLI outputs never emit the synthetic host/path/arg markers
    home = tmp_path / "home"
    desired = {"second-opinion": entry_http, "playwright": entry_stdio}
    merged = merge_agy_mcp(home, desired)
    checked = check_agy_mcp(home, desired)
    for blob in (
        json.dumps(merged.to_dict()),
        render_report(merged),
        json.dumps(checked.to_dict()),
        render_report(checked),
    ):
        for forbidden in (
            secret, mixed_host, mixed_host.lower(), "8443", secret_path, stdio_marker, "--synthetic-marker"
        ):
            assert forbidden not in blob

    # Verify stdio timeout diagnostic never leaks subprocess argv
    slow_entry = {
        "command": sys.executable,
        "args": ["-c", "import time; time.sleep(5)", stdio_marker],
    }
    res = verify_stdio_nonce("slow", slow_entry, tool_name="ping", expected_nonce="abc", timeout=0.05)
    assert not res.healthy
    assert "timed out" in res.detail
    assert stdio_marker not in res.detail


def test_absent_unselected_is_not_applicable_and_selected_is_absent(tmp_path: Path):
    home = tmp_path / "home"
    desired = default_desired_servers(env={})
    r_unselected = check_agy_mcp(home, desired, selected=False)
    assert r_unselected.exit_code == EXIT_NOT_APPLICABLE and r_unselected.verdict == "not-applicable"
    assert not home.exists()
    r_selected = check_agy_mcp(home, desired, selected=True)
    assert r_selected.exit_code == EXIT_DRIFT and r_selected.verdict == "absent"
    assert not home.exists()


def test_key_scoped_merge_preserves_foreign_entries_extra_keys_and_0600_mode(tmp_path: Path):
    home = tmp_path / "home"
    cfg_dir = home / ".gemini" / "config"
    cfg_dir.mkdir(parents=True)
    cfg = cfg_dir / "mcp_config.json"
    foreign_entry = {"command": "python3", "args": ["my_mcp.py"], "env": {"USER_VAR": "keep"}, "disabled": False}
    cfg.write_text(json.dumps({
        "foreignSection": {"enabled": True},
        "mcpServers": {"my-custom-server": foreign_entry},
    }, indent=2) + "\n", encoding="utf-8")
    cfg.chmod(0o600)

    desired = default_desired_servers(env={})
    merged = merge_agy_mcp(home, desired)
    assert merged.exit_code == EXIT_CURRENT and merged.verdict == "current"
    assert merged.foreign_entries_preserved == 1
    assert merged.foreign_top_level_keys == ("foreignSection",)
    assert "unknown" in merged.health.lower()
    assert (cfg.stat().st_mode & 0o777) == 0o600

    on_disk = json.loads(cfg.read_text(encoding="utf-8"))
    assert on_disk["foreignSection"] == {"enabled": True}
    assert on_disk["mcpServers"]["my-custom-server"] == foreign_entry
    assert on_disk["mcpServers"]["second-opinion"] == desired["second-opinion"]
    assert on_disk["mcpServers"]["playwright"] == desired["playwright"]

    checked = check_agy_mcp(home, desired)
    assert checked.exit_code == EXIT_CURRENT and checked.verdict == "current"


def test_collision_and_hand_edit_preserved_until_explicit_adopt_with_backup(tmp_path: Path):
    home = tmp_path / "home"
    desired = default_desired_servers(env={})
    assert merge_agy_mcp(home, {"playwright": desired["playwright"]}).exit_code == EXIT_CURRENT

    cfg = home / ".gemini/config/mcp_config.json"
    doc = json.loads(cfg.read_text(encoding="utf-8"))
    custom_so = {"serverUrl": "http://127.0.0.1:9999/mcp", "disabled": False}
    edited_pw = {"command": "npx", "args": ["-y", "@playwright/mcp@pinned"], "disabled": False}
    doc["mcpServers"]["second-opinion"] = custom_so
    doc["mcpServers"]["playwright"] = edited_pw
    cfg.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

    refused = merge_agy_mcp(home, desired)
    assert refused.exit_code == EXIT_DRIFT
    by_name = {s.name: s.state for s in refused.servers}
    assert by_name["second-opinion"] == "unmanaged"
    assert by_name["playwright"] == "hand-edited"
    after_refuse = json.loads(cfg.read_text(encoding="utf-8"))
    assert after_refuse["mcpServers"]["second-opinion"] == custom_so
    assert after_refuse["mcpServers"]["playwright"] == edited_pw

    adopted = merge_agy_mcp(home, desired, adopt=frozenset({"second-opinion", "playwright"}))
    assert adopted.exit_code == EXIT_CURRENT and adopted.verdict == "current"
    assert adopted.backup_path is not None
    backup_file = home / ".gemini/config" / adopted.backup_path
    assert backup_file.is_file() and (backup_file.stat().st_mode & 0o777) == 0o600
    backup_doc = json.loads(backup_file.read_text(encoding="utf-8"))
    assert backup_doc["mcpServers"]["second-opinion"] == custom_so


def test_adopt_backup_preserves_restrictive_0400_mode(tmp_path: Path):
    home = tmp_path / "home"
    cfg_dir = home / ".gemini/config"
    cfg_dir.mkdir(parents=True)
    cfg = cfg_dir / "mcp_config.json"
    cfg.write_text(json.dumps({
        "mcpServers": {"second-opinion": {"serverUrl": "http://127.0.0.1:9999/mcp", "disabled": False}}
    }) + "\n", encoding="utf-8")
    cfg.chmod(0o400)
    try:
        desired = default_desired_servers(("second-opinion",), env={})
        adopted = merge_agy_mcp(home, desired, adopt=frozenset({"second-opinion"}))
        assert adopted.exit_code == EXIT_CURRENT and adopted.backup_path is not None
        backup_file = cfg_dir / adopted.backup_path
        assert (backup_file.stat().st_mode & 0o777) == 0o400
    finally:
        cfg.chmod(0o600)


def test_symlinked_home_and_symlinked_ancestor_refused_without_touching_target(tmp_path: Path):
    desired = default_desired_servers(env={})
    real_home = tmp_path / "real-home"
    real_home.mkdir()
    symlink_home = tmp_path / "symlink-home"
    symlink_home.symlink_to(real_home, target_is_directory=True)

    r_chk = check_agy_mcp(symlink_home, desired, selected=True)
    r_mrg = merge_agy_mcp(symlink_home, desired)
    assert r_chk.exit_code == EXIT_UNKNOWN and r_chk.verdict == "unknown"
    assert r_mrg.exit_code == EXIT_UNKNOWN and r_mrg.verdict == "unknown"
    assert not (real_home / ".gemini").exists()

    # Symlinked ancestor above home
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    link_parent = tmp_path / "link-parent"
    link_parent.symlink_to(real_parent, target_is_directory=True)
    nested_home = link_parent / "user-home"

    r_anc_chk = check_agy_mcp(nested_home, desired, selected=True)
    r_anc_mrg = merge_agy_mcp(nested_home, desired)
    assert r_anc_chk.exit_code == EXIT_UNKNOWN and r_anc_chk.verdict == "unknown"
    assert r_anc_mrg.exit_code == EXIT_UNKNOWN and r_anc_mrg.verdict == "unknown"
    assert not (real_parent / "user-home").exists()


def test_unwritable_managed_and_config_dirs_fail_atomically_as_structured_unknown(tmp_path: Path):
    if os.geteuid() == 0:
        pytest.skip("root bypasses POSIX chmod 0500 permission checks")
    desired = default_desired_servers(env={})

    # Case 1: unwritable .cpp-managed leaves mcp_config.json completely unchanged + zero traceback
    home1 = tmp_path / "home-unwritable-managed"
    cfg_dir1 = home1 / ".gemini/config"
    managed1 = cfg_dir1 / ".cpp-managed"
    managed1.mkdir(parents=True)
    cfg1 = cfg_dir1 / "mcp_config.json"
    orig_bytes = json.dumps({"mcpServers": {"foreign": {"command": "echo"}}}, indent=2).encode("utf-8") + b"\n"
    cfg1.write_bytes(orig_bytes)
    managed1.chmod(0o500)
    try:
        res = merge_agy_mcp(home1, desired)
        assert res.exit_code == EXIT_UNKNOWN and res.verdict == "unknown"
        assert cfg1.read_bytes() == orig_bytes

        cli = subprocess.run(
            [sys.executable, str(MCP_DRIFT), "--antigravity", "--agy-merge", "--agy-home", str(home1), "--json"],
            capture_output=True, text=True, timeout=30,
        )
        assert cli.returncode == EXIT_UNKNOWN
        assert "Traceback" not in cli.stderr and "AGY_MCP: unknown" in cli.stderr
        assert json.loads(cli.stdout)["verdict"] == "unknown"
        assert cfg1.read_bytes() == orig_bytes
    finally:
        managed1.chmod(0o700)

    # Case 2: unwritable config dir returns structured unknown with zero traceback
    home2 = tmp_path / "home-unwritable-cfg"
    cfg_dir2 = home2 / ".gemini/config"
    cfg_dir2.mkdir(parents=True)
    cfg_dir2.chmod(0o500)
    try:
        res2 = merge_agy_mcp(home2, desired)
        assert res2.exit_code == EXIT_UNKNOWN and res2.verdict == "unknown"
        cli2 = subprocess.run(
            [sys.executable, str(MCP_DRIFT), "--antigravity", "--agy-merge", "--agy-home", str(home2), "--json"],
            capture_output=True, text=True, timeout=30,
        )
        assert cli2.returncode == EXIT_UNKNOWN
        assert "Traceback" not in cli2.stderr and "AGY_MCP: unknown" in cli2.stderr
        assert json.loads(cli2.stdout)["verdict"] == "unknown"
    finally:
        cfg_dir2.chmod(0o755)


def test_unlocked_read_detects_concurrent_mutation_and_never_reports_false_hand_edited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    home = tmp_path / "home"
    cfg_dir = home / ".gemini/config"
    cfg_dir.mkdir(parents=True)
    desired = default_desired_servers(("playwright",), env={})
    old_pw = {"command": "npx", "args": ["-y", "@playwright/mcp@0.1.0"], "disabled": False}
    (cfg_dir / "mcp_config.json").write_text(
        json.dumps({"mcpServers": {"playwright": old_pw}}, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )

    real_read_ownership = agy_mcp._read_ownership
    calls = {"n": 0, "in_merge": False}

    def interleaved_merge_once(config_fd: int) -> dict[str, dict[str, str]]:
        if calls["in_merge"]:
            return real_read_ownership(config_fd)
        calls["n"] += 1
        if calls["n"] == 1:
            # Simulate a writer completing a merge + creating the lock between config read and ledger read
            calls["in_merge"] = True
            try:
                merge_agy_mcp(home, desired, adopt=frozenset({"playwright"}))
            finally:
                calls["in_merge"] = False
        return real_read_ownership(config_fd)

    monkeypatch.setattr(agy_mcp, "_read_ownership", interleaved_merge_once)
    res = check_agy_mcp(home, desired, selected=True)
    # Must retry under LOCK_SH and observe consistent current state, NEVER false hand-edited
    assert calls["n"] == 2
    assert res.exit_code == EXIT_CURRENT and res.verdict == "current"

    # Persistent mutation across both unlocked attempts returns unknown (exit 4), never false hand-edited
    (cfg_dir / ".cpp-skill-install.lock").unlink()
    calls["n"] = 0

    def always_mutating(config_fd: int) -> dict[str, dict[str, str]]:
        calls["n"] += 1
        (cfg_dir / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"playwright": desired["playwright"]}, "tick": calls["n"]}) + "\n",
            encoding="utf-8",
        )
        return real_read_ownership(config_fd)

    monkeypatch.setattr(agy_mcp, "_read_ownership", always_mutating)
    res_race = check_agy_mcp(home, desired, selected=True)
    assert res_race.exit_code == EXIT_UNKNOWN and res_race.verdict == "unknown"

    # If unlocked snapshot observes lock_present=True (even if before==after), never accept unlocked pair
    monkeypatch.setattr(agy_mcp, "_read_ownership", real_read_ownership)
    real_snap = agy_mcp._snapshot_meta

    def lock_present_snap(config_fd: int):
        cfg_sig, ledger_sig, _lp = real_snap(config_fd)
        return (cfg_sig, ledger_sig, True)

    monkeypatch.setattr(agy_mcp, "_snapshot_meta", lock_present_snap)
    res_lock_race = check_agy_mcp(home, desired, selected=True)
    assert res_lock_race.exit_code == EXIT_UNKNOWN and res_lock_race.verdict == "unknown"


def test_ledger_commit_and_rollback_failure_reports_both_explicitly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    home = tmp_path / "home"
    cfg_dir = home / ".gemini/config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "mcp_config.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")

    real_commit = agy_mcp._commit_staged_file

    def fail_ledger_commit(dir_fd: int, tmp_name: str, name: str) -> None:
        if name == "mcp-ownership.json":
            raise agy_mcp.McpConfigUnknown("simulated ledger rename EIO")
        real_commit(dir_fd, tmp_name, name)

    def fail_rollback(*args, **kwargs) -> None:
        raise agy_mcp.McpConfigUnknown("simulated rollback EROFS")

    monkeypatch.setattr(agy_mcp, "_commit_staged_file", fail_ledger_commit)
    monkeypatch.setattr(agy_mcp, "_write_atomic_file", fail_rollback)
    res = merge_agy_mcp(home, default_desired_servers(("playwright",), env={}))
    assert res.exit_code == EXIT_UNKNOWN and res.verdict == "unknown"
    assert "ledger commit failed" in res.reason
    assert "rollback" in res.reason and "manual recovery required" in res.reason


def test_post_merge_validation_rejects_4mb_depth64_null_servers_and_nan(tmp_path: Path):
    desired = default_desired_servers(("playwright",), env={})

    # 1. mcpServers: null refused as unknown (exit 4)
    home_null = tmp_path / "home-null"
    (home_null / ".gemini/config").mkdir(parents=True)
    (home_null / ".gemini/config/mcp_config.json").write_text('{"mcpServers": null}\n', encoding="utf-8")
    r_null = check_agy_mcp(home_null, desired, selected=True)
    assert r_null.exit_code == EXIT_UNKNOWN and r_null.verdict == "unknown"
    r_null_m = merge_agy_mcp(home_null, desired)
    assert r_null_m.exit_code == EXIT_UNKNOWN and r_null_m.verdict == "unknown"

    # 2. NaN / Infinity rejected on read and in desired spec
    home_nan = tmp_path / "home-nan"
    (home_nan / ".gemini/config").mkdir(parents=True)
    (home_nan / ".gemini/config/mcp_config.json").write_text('{"x": NaN, "mcpServers": {}}\n', encoding="utf-8")
    assert check_agy_mcp(home_nan, desired, selected=True).exit_code == EXIT_UNKNOWN
    nan_spec = {"playwright": {"command": "npx", "args": [], "extra": float("nan")}}
    assert merge_agy_mcp(tmp_path / "home-nan-spec", nan_spec).exit_code == EXIT_UNKNOWN

    # 3. Post-merge serialized file exceeding 4MB refused without mutating original file
    home_big = tmp_path / "home-big"
    (home_big / ".gemini/config").mkdir(parents=True)
    big_cfg = home_big / ".gemini/config/mcp_config.json"
    filler = "a" * (MAX_CONFIG_BYTES - 80)
    orig_big = json.dumps({"pad": filler, "mcpServers": {}}).encode("utf-8")
    assert len(orig_big) < MAX_CONFIG_BYTES
    big_cfg.write_bytes(orig_big)
    r_big = merge_agy_mcp(home_big, desired)
    assert r_big.exit_code == EXIT_UNKNOWN and r_big.verdict == "unknown"
    assert big_cfg.read_bytes() == orig_big

    # 4. Post-merge serialized depth > 64 refused without mutating original file
    home_deep = tmp_path / "home-deep"
    (home_deep / ".gemini/config").mkdir(parents=True)
    deep_cfg = home_deep / ".gemini/config/mcp_config.json"
    orig_deep = b'{"mcpServers": {}}\n'
    deep_cfg.write_bytes(orig_deep)
    nested: dict = {"leaf": "ok"}
    for _ in range(63):
        nested = {"n": nested}
    # Inside out_doc["mcpServers"]["playwright"]["meta"] this exceeds MAX_JSON_DEPTH (64)
    deep_spec = {"playwright": {"command": "npx", "args": ["-y"], "meta": nested}}
    r_deep = merge_agy_mcp(home_deep, deep_spec)
    assert r_deep.exit_code == EXIT_UNKNOWN and r_deep.verdict == "unknown"
    assert deep_cfg.read_bytes() == orig_deep


@pytest.mark.parametrize(
    "defect", ["symlink-prefix", "symlink-config", "corrupt-json", "dup-keys", "fifo", "lock-busy"]
)
def test_unexaminable_surfaces_return_unknown_exit_4_without_hanging(tmp_path: Path, defect: str):
    home = tmp_path / "home"
    desired = default_desired_servers(env={})
    if defect == "symlink-prefix":
        outside = tmp_path / "outside"
        outside.mkdir()
        home.mkdir()
        (home / ".gemini").symlink_to(outside, target_is_directory=True)
        res = check_agy_mcp(home, desired, selected=True)
    elif defect == "symlink-config":
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        outside = tmp_path / "outside.json"
        outside.write_text('{"mcpServers":{}}\n', encoding="utf-8")
        (cfg_dir / "mcp_config.json").symlink_to(outside)
        res = check_agy_mcp(home, desired, selected=True)
    elif defect == "corrupt-json":
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "mcp_config.json").write_text('{"mcpServers": {', encoding="utf-8")
        res = check_agy_mcp(home, desired, selected=True)
    elif defect == "dup-keys":
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "mcp_config.json").write_text(
            '{"mcpServers": {"second-opinion": {"serverUrl": "http://127.0.0.1:8080/mcp"}, '
            '"second-opinion": {"serverUrl": "http://127.0.0.1:8081/mcp"}}}\n',
            encoding="utf-8",
        )
        res = check_agy_mcp(home, desired, selected=True)
    elif defect == "fifo":
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        os.mkfifo(cfg_dir / "mcp_config.json")
        res = check_agy_mcp(home, desired, selected=True)
    else:
        cfg_dir = home / ".gemini/config"
        cfg_dir.mkdir(parents=True)
        lock = cfg_dir / ".cpp-skill-install.lock"
        lock.write_bytes(b"")
        with lock.open("r+b") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            res = check_agy_mcp(home, desired, selected=True, lock_timeout=0.05)
    assert res.exit_code == EXIT_UNKNOWN and res.verdict == "unknown"


@pytest.mark.parametrize("kind", ["lexical", "symlink"])
def test_equivalent_deferred_paths_refuse_merge_and_preserve_config(tmp_path: Path, kind: str):
    home = tmp_path / "home"
    (home / ".gemini/config").mkdir(parents=True)
    if kind == "lexical":
        deferred = ("~/.gemini/../.gemini/config/mcp_config.json",)
    else:
        (home / "shortcut").symlink_to(home / ".gemini/config", target_is_directory=True)
        deferred = ("~/shortcut/../config/mcp_config.json",)
    res = merge_agy_mcp(home, default_desired_servers(env={}), deferred=deferred)
    assert res.exit_code == EXIT_DRIFT and "deferred" in res.reason.lower()
    assert not (home / ".gemini/config/mcp_config.json").exists()


def test_live_stdio_http_nonce_dead_server_and_compatible_sse_contrast(tmp_path: Path):
    """End-to-end local loopback proof including notifications/initialized on HTTP."""
    stdio_nonce = secrets.token_hex(8)
    stub = tmp_path / "stdio_srv.py"
    stub.write_text(
        "import json, sys\n"
        f"NONCE = {stdio_nonce!r}\n"
        "for line in sys.stdin:\n"
        "    line = line.strip()\n"
        "    if not line: continue\n"
        "    msg = json.loads(line)\n"
        "    mid = msg.get('id')\n"
        "    if msg.get('method') == 'initialize':\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':mid,'result':{'protocolVersion':'2025-11-25'}}), flush=True)\n"
        "    elif msg.get('method') == 'tools/call':\n"
        "        reply = {'jsonrpc':'2.0','id':mid,'result':{'content':[{'type':'text','text':'nonce=' + NONCE}]}}\n"
        "        print(json.dumps(reply), flush=True)\n",
        encoding="utf-8",
    )

    http_nonce = secrets.token_hex(8)
    http_methods: list[str] = []

    class StreamableHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_POST(self):
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
            method = msg.get("method", "")
            http_methods.append(method)
            mid = msg.get("id")
            if method == "initialize":
                body = json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2025-11-25"}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Mcp-Session-Id", "s-test")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif method == "notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif method == "tools/call":
                body = json.dumps({
                    "jsonrpc": "2.0", "id": mid,
                    "result": {"content": [{"type": "text", "text": f"nonce={http_nonce}"}]},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    sse_nonce = secrets.token_hex(8)

    class LegacySseHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            body = f"event: endpoint\ndata: /messages?nonce={sse_nonce}\n\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.send_response(405)
            self.send_header("Allow", "GET")
            self.end_headers()

    http_srv = http.server.HTTPServer(("127.0.0.1", 0), StreamableHandler)
    sse_srv = http.server.HTTPServer(("127.0.0.1", 0), LegacySseHandler)
    threading.Thread(target=http_srv.serve_forever, daemon=True).start()
    threading.Thread(target=sse_srv.serve_forever, daemon=True).start()
    dead_sock = socket.socket()
    dead_sock.bind(("127.0.0.1", 0))
    dead_port = dead_sock.getsockname()[1]
    dead_sock.close()

    try:
        home = tmp_path / "home"
        desired = {
            "live-stdio": {"command": sys.executable, "args": [str(stub)], "disabled": False},
            "live-http": {"serverUrl": f"http://127.0.0.1:{http_srv.server_address[1]}/mcp", "disabled": False},
            "dead-http": {"serverUrl": f"http://127.0.0.1:{dead_port}/mcp", "disabled": False},
        }
        merged = merge_agy_mcp(home, desired)
        assert merged.exit_code == EXIT_CURRENT and "unknown" in merged.health.lower()

        emitted = json.loads((home / ".gemini/config/mcp_config.json").read_text(encoding="utf-8"))["mcpServers"]
        r_stdio = verify_stdio_nonce("live-stdio", emitted["live-stdio"], tool_name="ping", expected_nonce=stdio_nonce)
        r_http = verify_streamable_http_nonce(
            "live-http", emitted["live-http"], tool_name="ping", expected_nonce=http_nonce
        )
        r_dead = verify_streamable_http_nonce(
            "dead-http", emitted["dead-http"], tool_name="ping", expected_nonce="nope"
        )
        r_wrong = verify_stdio_nonce(
            "live-stdio", emitted["live-stdio"], tool_name="ping", expected_nonce="wrong-nonce"
        )
        assert r_stdio.healthy and r_stdio.observed_nonce == stdio_nonce
        assert r_http.healthy and r_http.observed_nonce == http_nonce
        assert http_methods == ["initialize", "notifications/initialized", "tools/call"]
        assert not r_dead.healthy and r_dead.observed_nonce is None
        assert not r_wrong.healthy

        conn = http.client.HTTPConnection("127.0.0.1", sse_srv.server_address[1], timeout=5)
        conn.request("GET", "/sse")
        resp = conn.getresponse()
        assert resp.status == 200 and sse_nonce in resp.read().decode("utf-8")
        conn.close()

        sse_home = tmp_path / "sse-home"
        (sse_home / ".gemini/config").mkdir(parents=True)
        (sse_home / ".gemini/config/mcp_config.json").write_text(json.dumps({
            "mcpServers": {"live-http": {"serverUrl": f"http://127.0.0.1:{sse_srv.server_address[1]}/sse"}}
        }), encoding="utf-8")
        sse_check = check_agy_mcp(sse_home, {"live-http": desired["live-http"]})
        assert sse_check.exit_code == EXIT_DRIFT and sse_check.verdict == "unsupported-transport"
    finally:
        http_srv.shutdown()
        http_srv.server_close()
        sse_srv.shutdown()
        sse_srv.server_close()


def test_live_health_rejects_is_error_wrong_id_rpc_error_and_nonzero_stdio_exit(tmp_path: Path):
    nonce = "n-strict-1234"
    # 1. Stdio isError=true rejected
    is_err_reply = json.dumps({
        "jsonrpc": "2.0", "id": 2,
        "result": {"isError": True, "content": [{"type": "text", "text": f"nonce={nonce}"}]},
    })
    stub_is_err = tmp_path / "stdio_is_err.py"
    stub_is_err.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    m = json.loads(line)\n"
        "    if m.get('method') == 'initialize':\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':1,'result':{'protocolVersion':'2025-11-25'}}), flush=True)\n"
        "    elif m.get('method') == 'tools/call':\n"
        f"        print({is_err_reply!r}, flush=True)\n",
        encoding="utf-8",
    )
    r_err = verify_stdio_nonce(
        "err-stdio", {"command": sys.executable, "args": [str(stub_is_err)]},
        tool_name="ping", expected_nonce=nonce,
    )
    assert not r_err.healthy and "isError" in r_err.detail

    # 2. Stdio non-zero exit code rejected even with valid nonce output
    ok_reply = json.dumps({
        "jsonrpc": "2.0", "id": 2,
        "result": {"content": [{"type": "text", "text": f"nonce={nonce}"}]},
    })
    stub_exit1 = tmp_path / "stdio_exit1.py"
    stub_exit1.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    m = json.loads(line)\n"
        "    if m.get('method') == 'initialize':\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':1,'result':{'protocolVersion':'2025-11-25'}}), flush=True)\n"
        "    elif m.get('method') == 'tools/call':\n"
        f"        print({ok_reply!r}, flush=True)\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    r_exit1 = verify_stdio_nonce(
        "exit1-stdio", {"command": sys.executable, "args": [str(stub_exit1)]},
        tool_name="ping", expected_nonce=nonce,
    )
    assert not r_exit1.healthy and "exited non-zero" in r_exit1.detail

    # 3 & 4. HTTP isError=true, wrong JSON-RPC id, and JSON-RPC error all rejected
    mode = {"case": "isError"}

    class BadHttpHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_POST(self):
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
            method = msg.get("method", "")
            if method == "initialize":
                reply_id = 999 if mode["case"] == "bad-init-id" else 1
                body = json.dumps({"jsonrpc": "2.0", "id": reply_id, "result": {}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif method == "notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif method == "tools/call":
                if mode["case"] == "isError":
                    payload = {"jsonrpc": "2.0", "id": 2, "result": {"isError": True, "nonce": nonce}}
                elif mode["case"] == "bad-call-id":
                    payload = {"jsonrpc": "2.0", "id": 999, "result": {"nonce": nonce}}
                else:
                    payload = {"jsonrpc": "2.0", "id": 2, "error": {"code": -32000, "message": "boom"}}
                body = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    srv = http.server.HTTPServer(("127.0.0.1", 0), BadHttpHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        entry = {"serverUrl": f"http://127.0.0.1:{srv.server_address[1]}/mcp"}
        for case, fragment in (
            ("isError", "isError"),
            ("bad-init-id", "id mismatch"),
            ("bad-call-id", "id mismatch"),
            ("rpc-error", "JSON-RPC error"),
        ):
            mode["case"] = case
            r = verify_streamable_http_nonce("bad-http", entry, tool_name="ping", expected_nonce=nonce)
            assert not r.healthy and fragment in r.detail
    finally:
        srv.shutdown()
        srv.server_close()


def test_live_health_rejects_jsonrpc_v1_string_is_error_and_prefix_nonce(tmp_path: Path):
    # Stdio cases: jsonrpc 1.0, string "isError": "true", and prefix-only nonce "demo.other"
    cases = [
        (
            {"jsonrpc": "1.0", "id": 1, "result": {}},
            {"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": "nonce=demo"}]}},
            "jsonrpc '2.0'",
        ),
        (
            {"jsonrpc": "2.0", "id": 1, "result": {}},
            {"jsonrpc": "2.0", "id": 2, "result": {"isError": "true", "nonce": "demo"}},
            "isError",
        ),
        (
            {"jsonrpc": "2.0", "id": 1, "result": {}},
            {"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": "nonce=demo.other"}]}},
            "malformed nonce",
        ),
        (
            {"jsonrpc": "2.0", "id": 1, "result": {}},
            {"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": "nonce=demo nonce="}]}},
            "malformed nonce",
        ),
        (
            {"jsonrpc": "2.0", "id": 1, "result": {}},
            {"jsonrpc": "2.0", "id": 2, "result": {"content": [
                {"type": "text", "text": "nonce=demo nonce=different"},
            ]}},
            "contradictory nonces",
        ),
        (
            {"jsonrpc": "2.0", "id": 1, "result": {}},
            {"jsonrpc": "2.0", "id": 2, "result": {"content": [
                {"type": "text", "text": "demo"},
                {"type": "text", "text": "nonce=different"},
            ]}},
            "nonce mismatch",
        ),
    ]
    good_multi = (
        {"jsonrpc": "2.0", "id": 1, "result": {}},
        {"jsonrpc": "2.0", "id": 2, "result": {"content": [
            {"type": "text", "text": "Probe completed successfully."},
            {"type": "text", "text": "nonce=demo"},
        ]}},
    )
    for idx, (init_reply, call_reply, fragment) in enumerate(cases):
        stub = tmp_path / f"strict_stdio_{idx}.py"
        stub.write_text(
            "import json, sys\n"
            "for line in sys.stdin:\n"
            "    m = json.loads(line)\n"
            "    if m.get('method') == 'initialize':\n"
            f"        print({json.dumps(init_reply)!r}, flush=True)\n"
            "    elif m.get('method') == 'tools/call':\n"
            f"        print({json.dumps(call_reply)!r}, flush=True)\n",
            encoding="utf-8",
        )
        res = verify_stdio_nonce(
            f"s-{idx}", {"command": sys.executable, "args": [str(stub)]}, tool_name="ping", expected_nonce="demo",
        )
        assert not res.healthy and fragment in res.detail

    stub_ok = tmp_path / "strict_stdio_multiblock_ok.py"
    stub_ok.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    m = json.loads(line)\n"
        "    if m.get('method') == 'initialize':\n"
        f"        print({json.dumps(good_multi[0])!r}, flush=True)\n"
        "    elif m.get('method') == 'tools/call':\n"
        f"        print({json.dumps(good_multi[1])!r}, flush=True)\n",
        encoding="utf-8",
    )
    res_multi_stdio = verify_stdio_nonce(
        "s-multi-ok", {"command": sys.executable, "args": [str(stub_ok)]}, tool_name="ping", expected_nonce="demo",
    )
    assert res_multi_stdio.healthy and res_multi_stdio.observed_nonce == "demo"

    # HTTP cases: jsonrpc 1.0, string "isError": "true", prefix-only, contradictory, and multi-block ok
    active = {"init": cases[0][0], "call": cases[0][1]}

    class StrictHttpHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_POST(self):
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
            method = msg.get("method", "")
            if method == "notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            payload = active["init"] if method == "initialize" else active["call"]
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.HTTPServer(("127.0.0.1", 0), StrictHttpHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        entry = {"serverUrl": f"http://127.0.0.1:{srv.server_address[1]}/mcp"}
        for init_reply, call_reply, fragment in cases:
            active["init"] = init_reply
            active["call"] = call_reply
            r = verify_streamable_http_nonce("strict-http", entry, tool_name="ping", expected_nonce="demo")
            assert not r.healthy and fragment in r.detail
        active["init"], active["call"] = good_multi
        r_multi_http = verify_streamable_http_nonce("strict-http", entry, tool_name="ping", expected_nonce="demo")
        assert r_multi_http.healthy and r_multi_http.observed_nonce == "demo"
    finally:
        srv.shutdown()
        srv.server_close()


def test_cli_fail_closed_empty_args_fifo_and_invalid_spec_json(tmp_path: Path):
    env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL")}
    env["PYTHONOPTIMIZE"] = "1"

    # Empty --agy-home and empty --agy-spec-json fail closed with exit 2 (usage error)
    r_empty_home = subprocess.run(
        [sys.executable, str(MCP_DRIFT), "--antigravity", "--agy-home", ""],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15,
    )
    assert r_empty_home.returncode == 2
    r_empty_spec = subprocess.run(
        [sys.executable, str(MCP_DRIFT), "--antigravity", "--agy-home", str(tmp_path / "h"), "--agy-spec-json", ""],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15,
    )
    assert r_empty_spec.returncode == 2

    # FIFO passed to --agy-spec-json fails cleanly without hanging, emitting structured JSON + AGY_MCP: unknown
    fifo = tmp_path / "spec.fifo"
    os.mkfifo(fifo)
    r_fifo = subprocess.run(
        [
            sys.executable, str(MCP_DRIFT), "--antigravity", "--agy-home", str(tmp_path / "h"),
            "--agy-spec-json", str(fifo), "--json",
        ],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15,
    )
    assert r_fifo.returncode == EXIT_UNKNOWN
    assert "AGY_MCP: unknown" in r_fifo.stderr
    assert json.loads(r_fifo.stdout)["verdict"] == "unknown"

    # Invalid JSON passed to --agy-spec-json emits structured JSON + AGY_MCP: unknown
    bad_spec = tmp_path / "bad.json"
    bad_spec.write_text("{not valid json", encoding="utf-8")
    r_bad = subprocess.run(
        [
            sys.executable, str(MCP_DRIFT), "--antigravity", "--agy-home", str(tmp_path / "h"),
            "--agy-spec-json", str(bad_spec), "--json",
        ],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=15,
    )
    assert r_bad.returncode == EXIT_UNKNOWN
    assert "AGY_MCP: unknown" in r_bad.stderr
    assert json.loads(r_bad.stdout)["verdict"] == "unknown"


def test_real_downstream_handoff_init_status_and_host_update(tmp_path: Path):
    """Execute the real init.md routines, status.md AGY MCP check, and lib/host_update hooks."""
    home = tmp_path / "home"
    home.mkdir()
    scratch = tmp_path / "mcp-tmp"
    scratch.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL")}
    env.update(HOME=str(home), CPP_DIR=str(ROOT), TMPDIR=str(scratch), PYTHONOPTIMIZE="1")

    # 1. Real init.md CPP_MCP_ROUTINES -> cpp-mcp-state.py -> scripts/mcp-drift.py --antigravity
    run_dir = subprocess.check_output(
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)],
        env=env, text=True, timeout=15,
    ).strip()
    script = (
        'source "$CPP_MCP_RUN_DIR/routines.sh" || exit 3\n'
        "cpp_register_agy_mcp second-opinion || exit $?\n"
        "cpp_register_agy_mcp playwright || exit $?\n"
    )
    first = subprocess.run(
        ["bash", "-c", script], cwd=tmp_path, env=dict(env, CPP_MCP_RUN_DIR=run_dir),
        capture_output=True, text=True, timeout=30,
    )
    def load_rows() -> dict[str, dict]:
        loaded = subprocess.check_output(
            [sys.executable, str(MCP_STATE), "load", "--run-dir", run_dir], env=env, text=True
        )
        return {line.split("\t", 1)[0]: json.loads(line.split("\t", 1)[1]) for line in loaded.splitlines() if line}

    assert first.returncode == 0, first.stdout + first.stderr
    assert "✓ AGY second-opinion MCP registered" in first.stdout
    assert "✓ second-opinion MCP registered" not in first.stdout
    rows1 = load_rows()
    assert rows1["agy-second-opinion"] == {"step": "agy-second-opinion", "outcome": "installed", "exit_code": 0}
    assert rows1["agy-playwright"] == {"step": "agy-playwright", "outcome": "installed", "exit_code": 0}

    # Re-running records "already" without overwriting
    second = subprocess.run(
        ["bash", "-c", script], cwd=tmp_path, env=dict(env, CPP_MCP_RUN_DIR=run_dir),
        capture_output=True, text=True, timeout=30,
    )
    assert second.returncode == 0, second.stdout + second.stderr
    rows2 = load_rows()
    assert rows2["agy-second-opinion"]["outcome"] == "already"
    assert rows2["agy-playwright"]["outcome"] == "already"

    # Removing unrelated owned playwright does NOT cause agy-second-opinion to record FAILED
    cfg_path = home / ".gemini/config/mcp_config.json"
    cfg_doc = json.loads(cfg_path.read_text(encoding="utf-8"))
    del cfg_doc["mcpServers"]["playwright"]
    cfg_path.write_text(json.dumps(cfg_doc, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    so_only = subprocess.run(
        ["bash", "-c", 'source "$CPP_MCP_RUN_DIR/routines.sh" && cpp_register_agy_mcp second-opinion'],
        cwd=tmp_path, env=dict(env, CPP_MCP_RUN_DIR=run_dir),
        capture_output=True, text=True, timeout=30,
    )
    assert so_only.returncode == 0, so_only.stdout + so_only.stderr
    assert load_rows()["agy-second-opinion"]["outcome"] == "already"

    # Consent inventory in init.md discloses all three AGY MCP destinations
    init_text = INIT_DOC.read_text(encoding="utf-8")
    for disclosed in (
        "~/.gemini/config/mcp_config.json",
        "~/.gemini/config/.cpp-managed/mcp-ownership.json",
        "~/.gemini/config/.cpp-skill-install.lock",
    ):
        assert disclosed in init_text

    # Corrupt config records "unverified" (never silently overwrites)
    (home / ".gemini/config/mcp_config.json").write_text("{corrupt", encoding="utf-8")
    corrupt_run = subprocess.run(
        ["bash", "-c", 'source "$CPP_MCP_RUN_DIR/routines.sh" && cpp_register_agy_mcp second-opinion'],
        cwd=tmp_path, env=dict(env, CPP_MCP_RUN_DIR=run_dir),
        capture_output=True, text=True, timeout=30,
    )
    assert corrupt_run.returncode == EXIT_UNKNOWN
    rows3 = load_rows()
    assert rows3["agy-second-opinion"]["outcome"] == "unverified"
    assert subprocess.run([sys.executable, str(MCP_STATE), "cleanup", "--run-dir", run_dir], env=env).returncode == 0

    # 2. Real status.md Antigravity MCP drift block executed against clean, current, drift, and unknown homes
    status_text = STATUS_DOC.read_text(encoding="utf-8")
    m = re.search(
        r'(echo "Antigravity MCP \(~/.gemini/config/mcp_config\.json\):".*?^fi)',
        status_text,
        re.M | re.S,
    )
    assert m is not None, "status.md must contain the Antigravity MCP drift block"
    agy_status_snippet = m.group(1)

    empty_home = tmp_path / "status-empty"
    empty_home.mkdir()
    r_na = subprocess.run(
        ["bash", "-c", agy_status_snippet], env=dict(env, HOME=str(empty_home)),
        capture_output=True, text=True, timeout=15,
    )
    assert r_na.returncode == 0 and "not-applicable" in r_na.stdout

    # 3. Real lib/host_update/antigravity.py + lib/host_update/host.py downstream hooks (HostReport schema 2 intact)
    hu_home = tmp_path / "host-update-home"
    adapters = registry(hu_home)
    hu_merge = merge_antigravity_mcp(adapters, desired=default_desired_servers(env={}))
    assert hu_merge is not None and hu_merge.exit_code == EXIT_CURRENT and hu_merge.verdict == "current"
    hu_check = check_antigravity_mcp(adapters, desired=default_desired_servers(env={}))
    assert hu_check is not None and hu_check.exit_code == EXIT_CURRENT and hu_check.verdict == "current"
    assert HostReport("", (), 0).schema == 2

    # Run status.md snippet against current home and unknown (corrupt) home
    r_ok = subprocess.run(
        ["bash", "-c", agy_status_snippet], env=dict(env, HOME=str(hu_home)),
        capture_output=True, text=True, timeout=15,
    )
    assert r_ok.returncode == 0 and "current (static config only" in r_ok.stdout
    r_unk = subprocess.run(
        ["bash", "-c", agy_status_snippet], env=dict(env, HOME=str(home)),
        capture_output=True, text=True, timeout=15,
    )
    assert r_unk.returncode == 0 and "UNKNOWN - unreadable" in r_unk.stdout


def test_cpp_install_receipt_persists_installed_skipped_and_absent_agy_rows(tmp_path: Path):
    """Derive OFFERED_STEPS_JSON directly from cpp-install-receipt.py plan and run init.md Step 3c -> Step 7."""
    receipt_script = ROOT / "scripts/cpp-install-receipt.py"
    init_text = INIT_DOC.read_text(encoding="utf-8")
    write_match = re.search(
        r"# CPP_INSTALL_RECEIPT_WRITE_BEGIN\n(.*?)# CPP_INSTALL_RECEIPT_WRITE_END", init_text, re.S
    )
    assert write_match is not None
    step7_block = write_match.group(1).replace('--cpp-dir "$CPP_DIR"', "--revision " + "a" * 40)

    plan = json.loads(subprocess.check_output(
        [sys.executable, str(receipt_script), "plan", "--capabilities", '["commands","mcp"]'], text=True, timeout=15
    ))
    base_offered = plan["required_steps"]  # NOT manually pre-populating agy-* IDs!
    assert "agy-second-opinion" not in base_offered and "agy-playwright" not in base_offered

    base_steps = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "installed", "exit_code": 0},
        {"step": "uv", "outcome": "already", "exit_code": 0},
        {"step": "second-opinion", "outcome": "installed", "exit_code": 0},
        {"step": "playwright", "outcome": "installed", "exit_code": 0},
        {"step": "tavily", "outcome": "skipped"},
    ]
    perm_json = json.dumps({
        "profile": "Standard", "verification": "verified",
        "counts": {"allow": 1, "ask": 0, "deny": 0},
    })

    for mode in ("installed", "skipped"):
        proj = tmp_path / f"proj-{mode}"
        proj.mkdir()
        home = tmp_path / f"home-{mode}"
        home.mkdir()
        scratch = tmp_path / f"scratch-{mode}"
        scratch.mkdir()
        env = {
            k: v for k, v in os.environ.items()
            if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL", "CPP_CAPABILITIES_JSON")
        }
        env.update(
            HOME=str(home), CPP_DIR=str(ROOT), TMPDIR=str(scratch),
            PROFILE_NAME="Standard",
            PERMISSION_REPORT=perm_json,
            STEP_RESULTS_JSON=json.dumps(base_steps),
            OFFERED_STEPS_JSON=json.dumps(base_offered),
        )
        run_dir = subprocess.check_output(
            [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)], env=env, text=True, timeout=15
        ).strip()
        env["CPP_MCP_RUN_DIR"] = run_dir
        # Assign CPP_CAPABILITIES_JSON as a plain non-exported shell variable (matching init.md:215).
        shell_caps = "CPP_CAPABILITIES_JSON='[\"commands\",\"mcp\"]'\n"
        if mode == "installed":
            step3c_agy = (
                shell_caps
                + 'source "$CPP_MCP_RUN_DIR/routines.sh" || exit 1\n'
                "cpp_register_agy_mcp second-opinion || exit $?\n"
                "cpp_register_agy_mcp playwright || exit $?\n"
            )
        else:
            step3c_agy = (
                shell_caps
                + 'source "$CPP_MCP_RUN_DIR/routines.sh" || exit 1\n'
                "cpp_mcp_record agy-second-opinion skipped || exit 1\n"
                "cpp_mcp_record agy-playwright skipped || exit 1\n"
            )
        r3c = subprocess.run(["bash", "-c", step3c_agy], cwd=proj, env=env, capture_output=True, text=True, timeout=30)
        assert r3c.returncode == 0, r3c.stdout + r3c.stderr
        r7 = subprocess.run(
            ["bash", "-c", shell_caps + step7_block], cwd=proj, env=env, capture_output=True, text=True, timeout=30
        )
        assert r7.returncode == 0, r7.stdout + r7.stderr
        assert "CPP Installation Complete" in r7.stdout, r7.stdout + r7.stderr
        saved = json.loads((proj / ".claude/cpp-install.json").read_text(encoding="utf-8"))
        by_step = {s["step"]: s for s in saved["steps"]}
        assert by_step["agy-second-opinion"]["outcome"] == mode
        assert by_step["agy-playwright"]["outcome"] == mode
        assert by_step["agy-second-opinion"]["user_scope"] == ["agy-second-opinion"]
        assert by_step["agy-playwright"]["user_scope"] == ["agy-playwright"]

    # Unselected mcp capability persists cleanly with absent AGY rows
    proj_absent = tmp_path / "proj-absent"
    proj_absent.mkdir()
    res_absent = subprocess.run(
        [
            sys.executable, str(receipt_script), "write",
            "--project-dir", str(proj_absent),
            "--revision", "a" * 40,
            "--capabilities", '["commands"]',
            "--profile", "Standard",
            "--offered-steps", '["commands","stash-guard"]',
            "--permission-report", perm_json,
        ],
        input=json.dumps(base_steps[:2]),
        capture_output=True, text=True, timeout=15,
    )
    assert res_absent.returncode == 0, res_absent.stdout + res_absent.stderr
    saved_absent = json.loads((proj_absent / ".claude/cpp-install.json").read_text(encoding="utf-8"))
    step_names = {s["step"] for s in saved_absent["steps"]}
    assert "agy-second-opinion" not in step_names and "agy-playwright" not in step_names


@pytest.mark.skipif(shutil.which("git") is None, reason="requires git")
def test_cpp_host_update_verify_and_refresh_surface_corrupt_agy_mcp_and_respect_defer(tmp_path: Path):
    # Clone a clean committed snapshot containing the worktree's current updater files
    # so cpp-host-update.py succeeds even when the outer checkout has uncommitted edits.
    src = tmp_path / "src"
    git_env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "clone", "-q", "--shared", str(ROOT), str(src)], env=git_env, check=True)
    for rel in ("lib/antigravity_mcp.py", "lib/host_update/antigravity.py", "lib/host_update/host.py"):
        (src / rel).write_bytes((ROOT / rel).read_bytes())
    status = subprocess.check_output(["git", "-C", str(src), "status", "--porcelain"], env=git_env, text=True)
    if status.strip():
        subprocess.run(["git", "-C", str(src), "add", "-A"], env=git_env, check=True)
        subprocess.run(
            [
                "git", "-C", str(src), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "commit", "-q", "--no-verify", "-m", "snapshot",
            ],
            env=git_env, check=True,
        )
    host_update = src / "scripts/cpp-host-update.py"
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL")}

    # 1. Skills-only Antigravity refresh succeeds when no mcp_config.json exists
    r_init = subprocess.run(
        [
            sys.executable, str(host_update), "refresh",
            "--source-root", str(src), "--home", str(home), "--select", "antigravity", "--json",
        ],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert r_init.returncode == 0, r_init.stdout + r_init.stderr
    p_init = json.loads(r_init.stdout)
    assert p_init["schema"] == 2

    # 2a. Intact skills + corrupt mcp_config.json makes BOTH verify and refresh exit 4 (unknown, schema 2)
    cfg_path = home / ".gemini/config/mcp_config.json"
    cfg_path.write_text("{corrupt", encoding="utf-8")
    for op in ("verify", "refresh"):
        r_bad = subprocess.run(
            [
                sys.executable, str(host_update), op,
                "--source-root", str(src), "--home", str(home), "--select", "antigravity", "--json",
            ],
            env=env, capture_output=True, text=True, timeout=60,
        )
        assert r_bad.returncode == EXIT_UNKNOWN, r_bad.stdout + r_bad.stderr
        assert "HOST_UPDATE: unknown" in r_bad.stderr
        payload = json.loads(r_bad.stdout)
        assert payload["schema"] == 2 and payload["exit_code"] == EXIT_UNKNOWN
        agy_row = next(r for r in payload["results"] if r["harness"] == "antigravity")
        assert agy_row["exit_code"] == EXIT_UNKNOWN and agy_row["after"]["state"] == "unknown"
        assert agy_row["action"] == "not-attempted"

    # 2b. --defer-surface ~/.gemini/config/mcp_config.json refuses cleanly before reading corrupt file
    r_def = subprocess.run(
        [
            sys.executable, str(host_update), "verify",
            "--source-root", str(src), "--home", str(home), "--select", "antigravity",
            "--defer-surface", "~/.gemini/config/mcp_config.json", "--json",
        ],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert r_def.returncode == EXIT_DRIFT, r_def.stdout + r_def.stderr
    p_def = json.loads(r_def.stdout)
    agy_def = next(r for r in p_def["results"] if r["harness"] == "antigravity")
    assert agy_def["after"]["state"] == "unmanaged" and "deferred" in agy_def["reason"].lower()

    # 3. Missing boot/SKILL.md + corrupt mcp_config.json: refresh preflights MCP before mutating skills
    #    so schema-2 action is never "refreshed" alongside exit 4 / unknown and skills are not partially mutated.
    boot_skill = home / ".gemini/config/skills/boot/SKILL.md"
    assert boot_skill.is_file()
    boot_skill.unlink()
    r_preflight = subprocess.run(
        [
            sys.executable, str(host_update), "refresh",
            "--source-root", str(src), "--home", str(home), "--select", "antigravity", "--json",
        ],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert r_preflight.returncode == EXIT_UNKNOWN, r_preflight.stdout + r_preflight.stderr
    assert "HOST_UPDATE: unknown" in r_preflight.stderr
    p_pre = json.loads(r_preflight.stdout)
    assert p_pre["schema"] == 2 and p_pre["exit_code"] == EXIT_UNKNOWN
    agy_pre = next(r for r in p_pre["results"] if r["harness"] == "antigravity")
    assert agy_pre["exit_code"] == EXIT_UNKNOWN and agy_pre["after"]["state"] == "unknown"
    assert agy_pre["action"] == "not-attempted"
    assert not boot_skill.exists()
