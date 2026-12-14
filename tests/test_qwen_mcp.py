"""Unit and CLI integration tests for Qwen Code global MCP merge and drift (#2078)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from lib.host_update.qwen import QwenAdapter
from lib.qwen_mcp import (
    EXIT_CURRENT,
    EXIT_DRIFT,
    EXIT_NOT_APPLICABLE,
    EXIT_UNKNOWN,
    McpConfigUnknown,
    canonical_entry_sha256,
    check_qwen_mcp,
    classify_transport,
    default_desired_servers,
    merge_qwen_mcp,
    redact_server_entry,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "qwen-mcp.py"


def _run_cli(*args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL")
    }
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_classify_transport_accepts_stdio_and_http_url_and_rejects_sse_and_legacy():
    assert classify_transport({"command": "npx", "args": ["-y", "pkg"], "env": {"K": "V"}})[0] == "stdio"
    assert classify_transport({"httpUrl": "http://127.0.0.1:8080/mcp", "headers": {"X-A": "1"}})[0] == "streamable-http"
    assert (
        classify_transport({"httpUrl": "https://example.invalid/mcp", "timeout": 5000, "trust": False})[0]
        == "streamable-http"
    )

    bad_cases = [
        {"url": "http://127.0.0.1:8080/sse"},
        {"url": "http://127.0.0.1:8080/mcp"},
        {"serverUrl": "http://127.0.0.1:8080/mcp"},
        {"httpUrl": "http://127.0.0.1:8080/sse"},
        {"type": "sse", "httpUrl": "http://127.0.0.1:8080/mcp"},
        {"command": "npx", "httpUrl": "http://127.0.0.1:8080/mcp"},
        {"command": "  "},
        {"command": "npx", "args": [123]},
        {"command": "npx", "env": {"K": 1}},
        {"httpUrl": "ftp://127.0.0.1:8080/mcp"},
        {"httpUrl": "http://bad host/mcp"},
        {"httpUrl": "http://127.0.0.1:8080/mcp", "headers": {"X": 1}},
        {"httpUrl": "http://127.0.0.1:8080/mcp", "timeout": -1},
        {"httpUrl": "http://127.0.0.1:8080/mcp", "trust": "yes"},
        {"httpUrl": "http://127.0.0.1:8080/mcp", "includeTools": "tool"},
        "not-an-object",
    ]
    for entry in bad_cases:
        kind, reason = classify_transport(entry)
        assert kind == "unsupported-transport", (entry, kind, reason)
        assert reason


def test_merge_and_check_preserve_foreign_keys_and_redact_secrets(tmp_path: Path):
    home = tmp_path / "home"
    qwen_dir = home / ".qwen"
    qwen_dir.mkdir(parents=True)
    settings_path = qwen_dir / "settings.json"
    foreign_server = {
        "command": "custom-tool",
        "args": ["--api-key", "PLANTED-FOREIGN-SECRET-11"],
        "env": {"SECRET_TOKEN": "PLANTED-ENV-SECRET-22"},
    }
    settings_path.write_text(
        json.dumps(
            {
                "$version": 4,
                "security": {"auth": {"selectedType": "openai"}},
                "telemetry": {"enabled": False},
                "mcpServers": {"foreign-custom": foreign_server},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    settings_path.chmod(0o600)

    desired = {
        "second-opinion": {
            "httpUrl": "https://secretuser:PLANTED-URL-PASS-33@secret.host.invalid:8443/mcp?token=PLANTED-QUERY-44",
            "headers": {"Authorization": "Bearer PLANTED-HEADER-SECRET-55"},
        },
        "playwright": {
            "command": "npx",
            "args": ["-y", "@playwright/mcp@latest", "--token=PLANTED-ARG-SECRET-66"],
            "env": {"API_KEY": "PLANTED-STDIO-ENV-77"},
        },
    }
    spec_file = tmp_path / "desired.json"
    spec_file.write_text(json.dumps(desired), encoding="utf-8")

    merge_proc = _run_cli("--merge", "--home", str(home), "--spec-json", str(spec_file), "--json")
    assert merge_proc.returncode == EXIT_CURRENT, merge_proc.stdout + merge_proc.stderr
    assert "QWEN_MCP: current" in merge_proc.stderr

    combined = merge_proc.stdout + "\n" + merge_proc.stderr
    for leaked in (
        "PLANTED-FOREIGN-SECRET-11",
        "PLANTED-ENV-SECRET-22",
        "PLANTED-URL-PASS-33",
        "secret.host.invalid",
        "8443",
        "PLANTED-QUERY-44",
        "PLANTED-HEADER-SECRET-55",
        "PLANTED-ARG-SECRET-66",
        "PLANTED-STDIO-ENV-77",
    ):
        assert leaked not in combined, f"leaked secret/endpoint {leaked!r} in CLI output"

    payload = json.loads(merge_proc.stdout)
    assert payload["verdict"] == "current"
    assert payload["harness"] == "qwen"
    assert payload["foreign_entries_preserved"] == 1
    assert payload["foreign_top_level_keys"] == ["$version", "security", "telemetry"]
    assert "unknown" in payload["health"].lower()

    on_disk = json.loads(settings_path.read_text(encoding="utf-8"))
    assert on_disk["$version"] == 4
    assert on_disk["security"] == {"auth": {"selectedType": "openai"}}
    assert on_disk["telemetry"] == {"enabled": False}
    assert on_disk["mcpServers"]["foreign-custom"] == foreign_server
    assert on_disk["mcpServers"]["second-opinion"] == desired["second-opinion"]
    assert on_disk["mcpServers"]["playwright"] == desired["playwright"]
    assert (settings_path.stat().st_mode & 0o777) == 0o600

    check_proc = _run_cli("--check", "--home", str(home), "--spec-json", str(spec_file), "--json")
    assert check_proc.returncode == EXIT_CURRENT, check_proc.stdout + check_proc.stderr
    assert json.loads(check_proc.stdout)["verdict"] == "current"


def test_hand_edit_and_unowned_collision_require_adopt_and_create_restrictive_backup(tmp_path: Path):
    home = tmp_path / "home"
    qwen_dir = home / ".qwen"
    qwen_dir.mkdir(parents=True)
    settings_path = qwen_dir / "settings.json"
    desired = default_desired_servers(env={})

    # Unowned collision on second-opinion with permissive 0644 mode on existing file
    settings_path.write_text(
        json.dumps(
            {
                "$version": 4,
                "mcpServers": {
                    "second-opinion": {"httpUrl": "http://127.0.0.1:9999/mcp"},
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    settings_path.chmod(0o644)

    # Without --adopt: unmanaged collision stays preserved and exits 1
    res = merge_qwen_mcp(home, desired)
    assert res.exit_code == EXIT_DRIFT
    assert res.verdict == "unmanaged"
    assert res.backup_path is None
    on_disk = json.loads(settings_path.read_text(encoding="utf-8"))
    assert on_disk["mcpServers"]["second-opinion"]["httpUrl"] == "http://127.0.0.1:9999/mcp"
    assert "playwright" in on_disk["mcpServers"]

    # With --adopt: backs up with restrictive mode (0644 & 0600 == 0600) and adopts
    adopted = merge_qwen_mcp(home, desired, adopt=frozenset({"second-opinion"}))
    assert adopted.exit_code == EXIT_CURRENT
    assert adopted.verdict == "current"
    assert adopted.backup_path is not None
    backup_file = qwen_dir / adopted.backup_path
    assert backup_file.is_file()
    assert (backup_file.stat().st_mode & 0o777) == 0o600

    # Hand-edit owned entry -> check reports hand-edited, merge without adopt preserves edit
    doc = json.loads(settings_path.read_text(encoding="utf-8"))
    doc["mcpServers"]["playwright"]["args"] = ["-y", "@playwright/mcp@0.0.1"]
    settings_path.write_text(json.dumps(doc) + "\n", encoding="utf-8")

    chk = check_qwen_mcp(home, desired)
    assert chk.exit_code == EXIT_DRIFT
    assert chk.verdict == "hand-edited"

    no_adopt = merge_qwen_mcp(home, desired)
    assert no_adopt.exit_code == EXIT_DRIFT
    assert no_adopt.verdict == "hand-edited"

    re_adopted = merge_qwen_mcp(home, desired, adopt=frozenset({"playwright"}))
    assert re_adopted.exit_code == EXIT_CURRENT
    assert re_adopted.verdict == "current"
    assert re_adopted.backup_path is not None


def test_symlinks_malformed_json_duplicate_keys_and_fifo_fail_closed(tmp_path: Path):
    desired = default_desired_servers(env={})

    # 1. Symlinked settings.json
    home_sym = tmp_path / "home-sym"
    (home_sym / ".qwen").mkdir(parents=True)
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"mcpServers": desired}), encoding="utf-8")
    (home_sym / ".qwen" / "settings.json").symlink_to(outside)
    for report in (check_qwen_mcp(home_sym, desired), merge_qwen_mcp(home_sym, desired)):
        assert report.exit_code == EXIT_UNKNOWN
        assert report.verdict == "unknown"

    # 2. Symlinked ~/.qwen directory
    home_dirsym = tmp_path / "home-dirsym"
    home_dirsym.mkdir()
    ext_dir = tmp_path / "ext-qwen"
    ext_dir.mkdir()
    (home_dirsym / ".qwen").symlink_to(ext_dir, target_is_directory=True)
    assert merge_qwen_mcp(home_dirsym, desired).exit_code == EXIT_UNKNOWN
    assert list(ext_dir.iterdir()) == []

    # 3. Duplicate JSON keys
    home_dup = tmp_path / "home-dup"
    (home_dup / ".qwen").mkdir(parents=True)
    (home_dup / ".qwen" / "settings.json").write_text(
        '{"mcpServers": {}, "mcpServers": {}}\n', encoding="utf-8"
    )
    assert check_qwen_mcp(home_dup, desired).exit_code == EXIT_UNKNOWN

    # 4. Malformed JSON
    home_bad = tmp_path / "home-bad"
    (home_bad / ".qwen").mkdir(parents=True)
    (home_bad / ".qwen" / "settings.json").write_text("{not valid json", encoding="utf-8")
    assert check_qwen_mcp(home_bad, desired).exit_code == EXIT_UNKNOWN
    assert merge_qwen_mcp(home_bad, desired).exit_code == EXIT_UNKNOWN

    # 5. FIFO does not hang
    home_fifo = tmp_path / "home-fifo"
    (home_fifo / ".qwen").mkdir(parents=True)
    os.mkfifo(home_fifo / ".qwen" / "settings.json")
    assert check_qwen_mcp(home_fifo, desired).exit_code == EXIT_UNKNOWN


def test_selection_and_deferral_and_rollback(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    desired = default_desired_servers(env={})

    # Unselected absent -> not-applicable (exit 5), zero files created
    na = check_qwen_mcp(home, desired, selected=False)
    assert na.exit_code == EXIT_NOT_APPLICABLE
    assert na.verdict == "not-applicable"
    assert not (home / ".qwen").exists()

    # Selected absent -> absent (exit 1), zero files created
    ab = check_qwen_mcp(home, desired, selected=True)
    assert ab.exit_code == EXIT_DRIFT
    assert ab.verdict == "absent"
    assert not (home / ".qwen").exists()

    # Deferred surface refuses both check and merge without touching disk
    deferred = ("~/.qwen/settings.json",)
    def_res = merge_qwen_mcp(home, desired, deferred=deferred)
    assert def_res.exit_code == EXIT_DRIFT
    assert def_res.verdict == "unmanaged"
    assert not (home / ".qwen").exists()

    # Rollback when ledger commit fails restores settings.json cleanly
    from lib import qwen_mcp as qm

    real_commit = qm._commit_staged_file

    def _fail_ledger_commit(dir_fd: int, tmp_name: str, name: str) -> None:
        if name == "mcp-ownership.json":
            raise McpConfigUnknown("injected ledger commit failure")
        real_commit(dir_fd, tmp_name, name)

    with mock.patch.object(qm, "_commit_staged_file", side_effect=_fail_ledger_commit):
        rb = merge_qwen_mcp(home, desired)
    assert rb.exit_code == EXIT_UNKNOWN
    assert rb.verdict == "unknown"
    assert not (home / ".qwen" / "settings.json").exists()


def test_qwen_adapter_mcp_check_and_merge_integration(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    adapter = QwenAdapter(home, selected=True)
    before = adapter.mcp_check(desired=default_desired_servers(env={}))
    assert before.exit_code == EXIT_DRIFT
    assert before.verdict == "absent"

    merged = adapter.mcp_merge(desired=default_desired_servers(env={}))
    assert merged.exit_code == EXIT_CURRENT
    assert merged.verdict == "current"

    after = adapter.mcp_check(desired=default_desired_servers(env={}))
    assert after.exit_code == EXIT_CURRENT
    assert after.verdict == "current"
    assert canonical_entry_sha256(default_desired_servers(env={})["playwright"])
    assert (
        redact_server_entry({"command": "/usr/local/bin/x", "args": ["secret"]})
        == "stdio <redacted> (1 arg(s), redacted)"
    )
