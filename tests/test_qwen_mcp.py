"""Unit and CLI integration tests for Qwen Code global MCP merge and drift (#2078)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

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
    planted_foreign = "-".join(["PLANTED", "FOREIGN", "SECRET", "11"])
    planted_env = "-".join(["PLANTED", "ENV", "SECRET", "22"])
    planted_url_pass = "-".join(["PLANTED", "URL", "PASS", "33"])
    planted_query = "-".join(["PLANTED", "QUERY", "44"])
    planted_header = "-".join(["PLANTED", "HEADER", "SECRET", "55"])
    planted_arg = "-".join(["PLANTED", "ARG", "SECRET", "66"])
    planted_stdio_env = "-".join(["PLANTED", "STDIO", "ENV", "77"])
    foreign_server = {
        "command": "custom-tool",
        "args": ["--api-key", planted_foreign],
        "env": {"SECRET_TOKEN": planted_env},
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
            "httpUrl": f"https://secretuser:{planted_url_pass}@secret.host.invalid:8443/mcp?token={planted_query}",
            "headers": {"Authorization": f"Bearer {planted_header}"},
        },
        "playwright": {
            "command": "npx",
            "args": ["-y", "@playwright/mcp@latest", f"--token={planted_arg}"],
            "env": {"API_KEY": planted_stdio_env},
        },
    }
    spec_file = tmp_path / "desired.json"
    spec_file.write_text(json.dumps(desired), encoding="utf-8")

    merge_proc = _run_cli("--merge", "--home", str(home), "--spec-json", str(spec_file), "--json")
    assert merge_proc.returncode == EXIT_CURRENT, merge_proc.stdout + merge_proc.stderr
    assert "QWEN_MCP: current" in merge_proc.stderr

    combined = merge_proc.stdout + "\n" + merge_proc.stderr
    for leaked in (
        planted_foreign,
        planted_env,
        planted_url_pass,
        "secret.host.invalid",
        "8443",
        planted_query,
        planted_header,
        planted_arg,
        planted_stdio_env,
    ):
        assert leaked not in combined, f"leaked secret/endpoint {leaked!r} in CLI output"

    payload = json.loads(merge_proc.stdout)
    assert payload["verdict"] == "current"
    assert payload["harness"] == "qwen"
    assert payload["foreign_entries_preserved"] == 1
    assert payload["foreign_top_level_keys_preserved"] == 3
    assert "security" not in combined and "telemetry" not in combined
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


def test_redaction_blocks_transport_type_duplicate_keys_and_foreign_top_keys(tmp_path: Path):
    """Codex Pass 1 F1: malformed transport types, duplicate keys, and foreign top-level keys never leak."""
    desired = default_desired_servers(env={})

    # 1. Malformed transport type marker
    home_t = tmp_path / "home-type"
    (home_t / ".qwen").mkdir(parents=True)
    (home_t / ".qwen" / "settings.json").write_text(
        json.dumps(
            {
                "$version": 4,
                "MARKER_FOREIGN_TOP_KEY_AAA": {"enabled": True},
                "mcpServers": {
                    "second-opinion": {"type": "MARKER_BAD_TRANSPORT_BBB", "httpUrl": "http://127.0.0.1:8080/mcp"},
                    "playwright": desired["playwright"],
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    for extra in (("--json",), ()):
        proc = _run_cli("--check", "--home", str(home_t), *extra)
        assert proc.returncode == EXIT_DRIFT
        out = proc.stdout + "\n" + proc.stderr
        assert "MARKER_BAD_TRANSPORT_BBB" not in out
        assert "MARKER_FOREIGN_TOP_KEY_AAA" not in out

    # 2. Duplicate JSON key marker
    home_d = tmp_path / "home-dup"
    (home_d / ".qwen").mkdir(parents=True)
    (home_d / ".qwen" / "settings.json").write_text(
        '{"MARKER_DUP_KEY_CCC": 1, "MARKER_DUP_KEY_CCC": 2, "mcpServers": {}}\n',
        encoding="utf-8",
    )
    for extra in (("--json",), ()):
        proc = _run_cli("--check", "--home", str(home_d), *extra)
        assert proc.returncode == EXIT_UNKNOWN
        out = proc.stdout + "\n" + proc.stderr
        assert "MARKER_DUP_KEY_CCC" not in out

    # 3. Foreign top-level key name marker on valid merge/check
    home_f = tmp_path / "home-foreign"
    (home_f / ".qwen").mkdir(parents=True)
    (home_f / ".qwen" / "settings.json").write_text(
        json.dumps({"$version": 4, "MARKER_SECRET_TOP_KEY_DDD": {"a": 1}, "mcpServers": {}}) + "\n",
        encoding="utf-8",
    )
    for op in ("--merge", "--check"):
        for extra in (("--json",), ()):
            proc = _run_cli(op, "--home", str(home_f), *extra)
            assert proc.returncode == EXIT_CURRENT
            out = proc.stdout + "\n" + proc.stderr
            assert "MARKER_SECRET_TOP_KEY_DDD" not in out


def test_corrupt_ownership_ledger_schema_bool_transport_and_mode_fail_closed(tmp_path: Path):
    """Codex Pass 1 F3: schema=true, invalid transport, and permissive 0644 ledger fail closed."""
    desired = default_desired_servers(env={})

    def _setup_valid(name: str) -> tuple[Path, Path]:
        home = tmp_path / name
        home.mkdir()
        res = merge_qwen_mcp(home, desired)
        assert res.exit_code == EXIT_CURRENT
        return home, home / ".qwen" / ".cpp-managed" / "mcp-ownership.json"

    # (a) schema: true (bool is subclass of int in Python)
    home_bool, ledger_bool = _setup_valid("bool-schema")
    doc = json.loads(ledger_bool.read_text(encoding="utf-8"))
    doc["schema"] = True
    ledger_bool.write_text(json.dumps(doc) + "\n", encoding="utf-8")
    ledger_bool.chmod(0o600)
    assert check_qwen_mcp(home_bool, desired).exit_code == EXIT_UNKNOWN
    assert merge_qwen_mcp(home_bool, desired).exit_code == EXIT_UNKNOWN

    # (b) invalid transport string in ledger
    home_tr, ledger_tr = _setup_valid("bad-transport")
    doc = json.loads(ledger_tr.read_text(encoding="utf-8"))
    doc["entries"]["playwright"]["transport"] = "invalid-transport-kind"
    ledger_tr.write_text(json.dumps(doc) + "\n", encoding="utf-8")
    ledger_tr.chmod(0o600)
    assert check_qwen_mcp(home_tr, desired).exit_code == EXIT_UNKNOWN
    assert merge_qwen_mcp(home_tr, desired).exit_code == EXIT_UNKNOWN

    # (c) swapped valid transport disagreeing with actual entry
    home_sw, ledger_sw = _setup_valid("swapped-transport")
    doc = json.loads(ledger_sw.read_text(encoding="utf-8"))
    doc["entries"]["playwright"]["transport"] = "streamable-http"
    ledger_sw.write_text(json.dumps(doc) + "\n", encoding="utf-8")
    ledger_sw.chmod(0o600)
    assert check_qwen_mcp(home_sw, desired).exit_code == EXIT_UNKNOWN

    # (d) permissive 0644 mode on ownership ledger
    home_perm, ledger_perm = _setup_valid("perm-0644")
    ledger_perm.chmod(0o644)
    assert check_qwen_mcp(home_perm, desired).exit_code == EXIT_UNKNOWN
    assert merge_qwen_mcp(home_perm, desired).exit_code == EXIT_UNKNOWN


def test_default_desired_servers_preserves_query_bearing_second_opinion_url():
    """Codex Pass 1 F4: query-bearing SECOND_OPINION_URL appends /mcp only to path."""
    with_mcp = default_desired_servers(env={"SECOND_OPINION_URL": "https://example.invalid/mcp?tenant=demo"})
    assert with_mcp["second-opinion"]["httpUrl"] == "https://example.invalid/mcp?tenant=demo"

    root_query = default_desired_servers(env={"SECOND_OPINION_URL": "https://example.invalid?tenant=demo"})
    assert root_query["second-opinion"]["httpUrl"] == "https://example.invalid/mcp?tenant=demo"

    sub_query = default_desired_servers(env={"SECOND_OPINION_URL": "https://example.invalid/api/?tenant=demo"})
    assert sub_query["second-opinion"]["httpUrl"] == "https://example.invalid/api/mcp?tenant=demo"


def test_spec_json_refuses_symlinked_ancestor_directory(tmp_path: Path):
    """Codex Pass 1 F5: --spec-json refuses regular files under symlinked ancestor directories."""
    real_dir = tmp_path / "real-specs"
    real_dir.mkdir()
    spec_real = real_dir / "desired.json"
    spec_real.write_text(json.dumps(default_desired_servers(env={})), encoding="utf-8")
    link_dir = tmp_path / "link-specs"
    link_dir.symlink_to(real_dir, target_is_directory=True)
    home = tmp_path / "home"
    home.mkdir()

    proc = _run_cli("--merge", "--home", str(home), "--spec-json", str(link_dir / "desired.json"), "--json")
    assert proc.returncode == EXIT_UNKNOWN, proc.stdout + proc.stderr
    assert json.loads(proc.stdout)["verdict"] == "unknown"
    assert not (home / ".qwen").exists()


@pytest.mark.parametrize("bad_timeout", [float("inf"), float("-inf"), float("nan"), -1.0, True, 10**400])
def test_python_api_and_adapter_validate_lock_timeout_before_fs(tmp_path: Path, bad_timeout: object):
    """Codex Pass 1 F6: non-finite, negative, bool, and huge lock_timeout fail closed before FS access."""
    home = tmp_path / "home"
    home.mkdir()
    desired = default_desired_servers(env={})
    adapter = QwenAdapter(home, selected=True)

    for res in (
        check_qwen_mcp(home, desired, lock_timeout=bad_timeout),  # type: ignore[arg-type]
        merge_qwen_mcp(home, desired, lock_timeout=bad_timeout),  # type: ignore[arg-type]
        adapter.mcp_check(desired=desired, lock_timeout=bad_timeout),  # type: ignore[arg-type]
        adapter.mcp_merge(desired=desired, lock_timeout=bad_timeout),  # type: ignore[arg-type]
    ):
        assert res.exit_code == EXIT_UNKNOWN
        assert res.verdict == "unknown"
    assert not (home / ".qwen").exists()


def test_qwen_mcp_control_rejects_wrong_exit_and_non_bool_owned(tmp_path: Path):
    """Codex Pass 1 F7: controls/qwen-mcp/run-case.py rejects exit-3 BAD/UNKNOWN and string owned."""
    runner = ROOT / "controls" / "qwen-mcp" / "run-case.py"
    env = {**os.environ, "PYTHONOPTIMIZE": "1"}

    # Mutant 1: returns exit 3 for BAD/UNKNOWN cases
    bad_exit_mutant = tmp_path / "mutant_exit3.py"
    bad_exit_mutant.write_text(
        "import json, sys\n"
        "print(json.dumps({'schema': 1, 'harness': 'qwen', 'verdict': 'stale', 'exit_code': 3, 'servers': []}))\n"
        "print('QWEN_MCP: stale', file=sys.stderr)\n"
        "raise SystemExit(3)\n",
        encoding="utf-8",
    )
    cases_dir = ROOT / "controls" / "qwen-mcp" / "cases"
    for case_name in ("bad-missing-owned-key", "unknown-corrupt-or-symlink"):
        proc = subprocess.run(
            [sys.executable, str(runner), str(bad_exit_mutant), str(cases_dir / case_name)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode != 3, (case_name, proc.returncode, proc.stdout, proc.stderr)
        assert proc.returncode != 0

    # Mutant 2: returns string "false" for owned in GOOD case
    str_owned_mutant = tmp_path / "mutant_str_owned.py"
    str_owned_mutant.write_text(
        "import json, sys\n"
        "payload = {\n"
        "  'schema': 1, 'harness': 'qwen', 'operation': 'check', 'verdict': 'current', 'exit_code': 0,\n"
        "  'config_path': '~/.qwen/settings.json', 'health': 'unknown', 'foreign_entries_preserved': 1,\n"
        "  'foreign_top_level_keys_preserved': 2, 'backup_path': None, 'reason': '',\n"
        "  'servers': [\n"
        "    {'name': 'second-opinion', 'state': 'current', 'owned': 'false',\n"
        "     'transport': 'streamable-http', 'endpoint': 'http http://(value withheld)', 'reason': ''},\n"
        "    {'name': 'playwright', 'state': 'current', 'owned': 'false',\n"
        "     'transport': 'stdio', 'endpoint': 'stdio npx', 'reason': ''},\n"
        "  ],\n"
        "}\n"
        "print(json.dumps(payload))\n"
        "print('QWEN_MCP: current', file=sys.stderr)\n",
        encoding="utf-8",
    )
    proc_good = subprocess.run(
        [sys.executable, str(runner), str(str_owned_mutant), str(cases_dir / "good-valid-registration")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_good.returncode != 0, proc_good.stdout + proc_good.stderr


@pytest.mark.skipif(shutil.which("make") is None, reason="make absent")
def test_makefile_qwen_mcp_adopt_target():
    """Codex Pass 1 F8: make qwen-mcp passes explicit server names via --adopt and rejects bare ADOPT=1."""
    dry_multi = subprocess.run(
        ["make", "-C", str(ROOT), "-n", "qwen-mcp", "ADOPT_SERVERS=second-opinion playwright"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_multi.returncode == 0, dry_multi.stderr
    assert "--adopt 'second-opinion'" in dry_multi.stdout
    assert "--adopt 'playwright'" in dry_multi.stdout

    dry_single = subprocess.run(
        ["make", "-C", str(ROOT), "-n", "qwen-mcp", "ADOPT=second-opinion"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_single.returncode == 0, dry_single.stderr
    assert "--adopt 'second-opinion'" in dry_single.stdout

    bare_adopt = subprocess.run(
        ["make", "-C", str(ROOT), "qwen-mcp", "ADOPT=1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bare_adopt.returncode == 2
    assert "ADOPT_SERVERS" in bare_adopt.stderr


def test_merge_preserves_foreign_high_precision_and_subnormal_floats(tmp_path: Path):
    """Codex Pass 1 F9: foreign float tokens (0.1234567890123456789 and 1e-400) survive merge verbatim."""
    home = tmp_path / "home"
    qwen_dir = home / ".qwen"
    qwen_dir.mkdir(parents=True)
    settings_path = qwen_dir / "settings.json"
    settings_path.write_text(
        '{\n'
        '  "$version": 4,\n'
        '  "foreignPrecision": 0.1234567890123456789,\n'
        '  "foreignTiny": 1e-400,\n'
        '  "mcpServers": {\n'
        '    "foreign-num": {\n'
        '      "command": "echo",\n'
        '      "customWeight": 0.1234567890123456789,\n'
        '      "customEpsilon": 1e-400\n'
        '    }\n'
        '  }\n'
        '}\n',
        encoding="utf-8",
    )
    settings_path.chmod(0o600)

    res = merge_qwen_mcp(home, default_desired_servers(env={}))
    assert res.exit_code == EXIT_CURRENT, res
    raw_after = settings_path.read_text(encoding="utf-8")
    assert '"foreignPrecision": 0.1234567890123456789' in raw_after
    assert '"foreignTiny": 1e-400' in raw_after
    assert '"customWeight": 0.1234567890123456789' in raw_after
    assert '"customEpsilon": 1e-400' in raw_after


def test_contradictory_ownership_transport_fails_closed_before_any_merge_mutation(tmp_path: Path):
    """Codex Pass 2 F1: contradictory ledger transport aborts merge with ZERO writes to settings or ledger."""
    desired = default_desired_servers(env={})

    for case_name, updated_desired in (
        (
            "changed-second-opinion",
            {
                **desired,
                "second-opinion": {"httpUrl": "https://updated.example.invalid/mcp"},
            },
        ),
        (
            "changed-playwright",
            {
                **desired,
                "playwright": {"command": "npx", "args": ["-y", "@playwright/mcp@2.0.0"]},
            },
        ),
    ):
        home = tmp_path / case_name
        home.mkdir()
        init_res = merge_qwen_mcp(home, desired)
        assert init_res.exit_code == EXIT_CURRENT

        settings_path = home / ".qwen" / "settings.json"
        ledger_path = home / ".qwen" / ".cpp-managed" / "mcp-ownership.json"
        ledger_doc = json.loads(ledger_path.read_text(encoding="utf-8"))
        ledger_doc["entries"]["playwright"]["transport"] = "streamable-http"
        ledger_path.write_text(json.dumps(ledger_doc, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        ledger_path.chmod(0o600)

        before_settings = settings_path.read_bytes()
        before_ledger = ledger_path.read_bytes()

        res = merge_qwen_mcp(home, updated_desired)
        assert res.exit_code == EXIT_UNKNOWN, (case_name, res)
        assert res.verdict == "unknown", (case_name, res)
        assert settings_path.read_bytes() == before_settings, f"{case_name}: settings.json mutated!"
        assert ledger_path.read_bytes() == before_ledger, f"{case_name}: mcp-ownership.json mutated!"


def test_large_integer_server_timeout_returns_structured_refusal_without_traceback(tmp_path: Path):
    """Codex Pass 2 F2: 10**400 server timeout produces structured exit-1 JSON report with no OverflowError."""
    huge_int = "1" + ("0" * 400)

    # 1. Huge integer timeout in existing settings.json -> check returns structured exit 1, zero traceback
    home_cfg = tmp_path / "home-cfg"
    (home_cfg / ".qwen").mkdir(parents=True)
    (home_cfg / ".qwen" / "settings.json").write_text(
        '{"$version": 4, "mcpServers": {"second-opinion": {"httpUrl": "http://127.0.0.1:8080/mcp", "timeout": '
        + huge_int
        + '}}}\n',
        encoding="utf-8",
    )
    chk = _run_cli("--check", "--home", str(home_cfg), "--json")
    assert chk.returncode == EXIT_DRIFT, chk.stdout + chk.stderr
    assert "Traceback" not in chk.stderr
    assert "OverflowError" not in chk.stderr
    assert json.loads(chk.stdout)["verdict"] == "unsupported-transport"

    # 2. Huge integer timeout in --spec-json -> merge returns structured exit 1, zero traceback, zero FS writes
    home_spec = tmp_path / "home-spec"
    home_spec.mkdir()
    spec_file = tmp_path / "huge-timeout-spec.json"
    spec_file.write_text(
        '{"second-opinion": {"httpUrl": "http://127.0.0.1:8080/mcp", "timeout": ' + huge_int + "}}\n",
        encoding="utf-8",
    )
    mrg = _run_cli("--merge", "--home", str(home_spec), "--spec-json", str(spec_file), "--json")
    assert mrg.returncode == EXIT_DRIFT, mrg.stdout + mrg.stderr
    assert "Traceback" not in mrg.stderr
    assert "OverflowError" not in mrg.stderr
    assert json.loads(mrg.stdout)["verdict"] == "unsupported-transport"
    assert not (home_spec / ".qwen").exists()
