"""#2112: an empty or whitespace-only ~/.gemini/config/mcp_config.json means "no MCP configured",
never invalid JSON. Genuinely invalid JSON stays exit 4. Every case runs the real CLI against a
private HOME."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MCP_DRIFT = ROOT / "scripts" / "mcp-drift.py"
EXIT_OK, EXIT_DRIFT, EXIT_UNKNOWN, EXIT_NA = 0, 1, 4, 5
VALID = {"mcpServers": {"foreign-tool": {"command": "echo", "args": ["mine"]}}}


def _drift(home: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # binary-guard: allow runs the repo checker with sys.executable only
        [sys.executable, str(MCP_DRIFT), "--antigravity", "--agy-home", str(home), "--json", *args],
        capture_output=True, text=True, timeout=60,
    )


def _home(tmp_path: Path, content: bytes | None) -> tuple[Path, Path]:
    home = tmp_path / "home"
    config = home / ".gemini/config"
    config.mkdir(parents=True)
    path = config / "mcp_config.json"
    if content is not None:
        path.write_bytes(content)
    assert path.exists() is (content is not None), "precondition: the planted config state"
    return home, path


# (case, file bytes, expected exit without --agy-select, expected exit with --agy-select)
CASES = [
    ("absent", None, EXIT_NA, EXIT_DRIFT),
    ("zero-bytes", b"", EXIT_NA, EXIT_DRIFT),
    ("whitespace", b" \n\t\r\n  ", EXIT_NA, EXIT_DRIFT),
    ("empty-object", b"{}", EXIT_DRIFT, EXIT_DRIFT),
    ("valid-with-servers", json.dumps(VALID).encode(), EXIT_DRIFT, EXIT_DRIFT),
    ("invalid", b'{"mcpServers":', EXIT_UNKNOWN, EXIT_UNKNOWN),
]


@pytest.mark.parametrize(("case", "content", "unselected", "selected"), CASES, ids=[c[0] for c in CASES])
def test_agy_mcp_config_case_table(tmp_path, case, content, unselected, selected):
    home, path = _home(tmp_path, content)
    for args, expected in (((), unselected), (("--agy-select",), selected)):
        result = _drift(home, *args)
        assert result.returncode == expected, (case, args, result.stdout, result.stderr)
        verdict = json.loads(result.stdout)["verdict"]
        if case in {"absent", "zero-bytes", "whitespace"}:
            assert verdict == ("absent" if args else "not-applicable"), (case, args, verdict)
            assert "invalid JSON" not in result.stdout
        if case == "invalid":
            assert verdict == "unknown" and "invalid JSON" in result.stdout, result.stdout
    if content is not None:
        assert path.read_bytes() == content, "a check never rewrites the config"


@pytest.mark.parametrize("content", [b"", b"  \n\t "], ids=["zero-bytes", "whitespace"])
def test_merge_into_an_empty_config_writes_valid_json_with_only_cpp_entries(tmp_path, content):
    home, path = _home(tmp_path, content)
    merged = _drift(home, "--agy-merge")
    assert merged.returncode == EXIT_OK, merged.stdout + merged.stderr
    doc = json.loads(path.read_text())
    assert set(doc) == {"mcpServers"} and doc["mcpServers"], doc
    assert _drift(home, "--agy-select").returncode == EXIT_OK


def test_merge_never_overwrites_genuinely_invalid_json(tmp_path):
    home, path = _home(tmp_path, b'{"mcpServers":')
    merged = _drift(home, "--agy-merge")
    assert merged.returncode == EXIT_UNKNOWN, merged.stdout + merged.stderr
    assert path.read_bytes() == b'{"mcpServers":'
