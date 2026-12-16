"""#2112: an empty or whitespace-only ~/.gemini/config/mcp_config.json means "no MCP configured",
never invalid JSON. Genuinely invalid JSON stays exit 4. Every case runs the real CLI against a
private HOME."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import lib.antigravity_mcp as agy_mcp
from lib.antigravity_mcp import default_desired_servers

ROOT = Path(__file__).resolve().parents[1]
MCP_DRIFT = ROOT / "scripts" / "mcp-drift.py"
EXIT_OK, EXIT_DRIFT, EXIT_UNKNOWN, EXIT_NA = 0, 1, 4, 5
VALID = {"mcpServers": {"foreign-tool": {"command": "echo", "args": ["mine"]}}}


def _env(home: Path) -> dict[str, str]:
    """Hermetic child env: no host defer list or endpoint override can change a verdict."""
    env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL")}
    env["HOME"] = str(home)
    return env


def _drift(home: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # binary-guard: allow runs the repo checker with sys.executable only
        [sys.executable, str(MCP_DRIFT), "--antigravity", "--agy-home", str(home), "--json", *args],
        capture_output=True, text=True, timeout=60, env=_env(home),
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
    # Only JSON whitespace (space, tab, CR, LF) is empty: Python's wider strip set is not.
    ("vertical-tab", b"\x0b", EXIT_UNKNOWN, EXIT_UNKNOWN),
    ("form-feed", b"\x0c", EXIT_UNKNOWN, EXIT_UNKNOWN),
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
        if case in {"invalid", "vertical-tab", "form-feed"}:
            reason = json.loads(result.stdout)["reason"]
            assert verdict == "unknown" and reason.startswith("mcp_config.json: invalid JSON"), result.stdout
        if case == "zero-bytes" and not args:
            assert "is empty (no MCP configured)" in json.loads(result.stdout)["reason"], result.stdout
    if content is not None:
        assert path.read_bytes() == content, "a check never rewrites the config"


@pytest.mark.parametrize("content", [b"", b"  \n\t "], ids=["zero-bytes", "whitespace"])
def test_merge_into_an_empty_config_writes_valid_json_with_only_cpp_entries(tmp_path, content):
    home, path = _home(tmp_path, content)
    merged = _drift(home, "--agy-merge")
    assert merged.returncode == EXIT_OK, merged.stdout + merged.stderr
    assert json.loads(path.read_text()) == {"mcpServers": default_desired_servers(env={})}
    assert _drift(home, "--agy-select").returncode == EXIT_OK


@pytest.mark.parametrize("content", [b'{"mcpServers":', b"\x0b", b"\x0c"], ids=["truncated", "vt", "ff"])
def test_merge_never_overwrites_genuinely_invalid_json(tmp_path, content):
    home, path = _home(tmp_path, content)
    merged = _drift(home, "--agy-merge")
    assert merged.returncode == EXIT_UNKNOWN, merged.stdout + merged.stderr
    assert path.read_bytes() == content


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o600, 0o400])
def test_merge_into_an_empty_stub_never_widens_access_beyond_owner(tmp_path, mode):
    """#2112 review HIGH: a world-readable empty stub held nothing; what CPP writes into it may be
    private, so it is written at existing & 0600 - never left at the stub's 0644."""
    home, path = _home(tmp_path, b"")
    path.chmod(mode)
    assert stat.S_IMODE(path.stat().st_mode) == mode, "precondition: the stub's mode"
    assert _drift(home, "--agy-merge").returncode == EXIT_OK
    assert stat.S_IMODE(path.stat().st_mode) == mode & 0o600


@pytest.mark.parametrize("content", [b"", b" \r\n"], ids=["zero-bytes", "whitespace"])
def test_a_failed_ledger_commit_restores_the_original_empty_bytes(tmp_path, monkeypatch, content):
    """#2112 review: rollback restores what was on disk, so an empty stub survives a failed ledger
    commit unchanged instead of being unlinked as if it had never existed."""
    home, path = _home(tmp_path, content)
    real_commit = agy_mcp._commit_staged_file
    committed: list[str] = []

    def failing_commit(dir_fd, tmp_name, name):
        committed.append(name)
        if name == "mcp-ownership.json":
            raise OSError("simulated ledger commit failure")
        return real_commit(dir_fd, tmp_name, name)

    monkeypatch.setattr(agy_mcp, "_commit_staged_file", failing_commit)
    report = agy_mcp.merge_agy_mcp(home, default_desired_servers(env={}))
    assert committed[:2] == ["mcp_config.json", "mcp-ownership.json"], "precondition: config committed, ledger failed"
    assert report.exit_code == EXIT_UNKNOWN, report
    assert path.exists() and path.read_bytes() == content


def test_an_empty_config_with_an_ownership_ledger_reports_missing_owned_entries(tmp_path):
    """The empty file is an absent config, not a clean one: owned entries are still expected."""
    home, path = _home(tmp_path, b"")
    assert _drift(home, "--agy-merge").returncode == EXIT_OK
    ledger = home / ".gemini/config/.cpp-managed/mcp-ownership.json"
    assert ledger.is_file(), "precondition: CPP owns entries"
    path.write_bytes(b"")
    for args in ((), ("--agy-select",)):
        result = _drift(home, *args)
        assert result.returncode == EXIT_DRIFT, result.stdout
        assert json.loads(result.stdout)["verdict"] == "stale", result.stdout


def _git_env() -> dict[str, str]:
    """Fixture git env: every inherited GIT_* variable stripped (as lib/host_update/driver.py
    does), so a caller's GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE can never redirect it."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return env


def _clean_snapshot(src: Path) -> Path:
    """A clean committed clone of this checkout carrying the worktree's updater files."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], env=_git_env(), check=True, capture_output=True, text=True).stdout

    git("clone", "-q", "--shared", str(ROOT), str(src))
    for rel in ("lib/antigravity_mcp.py", "lib/host_update/antigravity.py", "lib/host_update/host.py"):
        (src / rel).write_bytes((ROOT / rel).read_bytes())
    if git("-C", str(src), "status", "--porcelain").strip():
        git("-C", str(src), "add", "-A")
        git("-C", str(src), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-q", "--no-verify", "-m", "snapshot")
    return src


@pytest.mark.skipif(shutil.which("git") is None, reason="git required for a decoy repository")
def test_the_snapshot_fixture_never_touches_a_repository_named_by_inherited_git_variables(tmp_path, monkeypatch):
    """#2112 pass 3 HIGH: with GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE pointing at a decoy repo that
    has staged changes, building the snapshot leaves the decoy's index and HEAD byte-for-byte unchanged."""
    decoy = tmp_path / "decoy"
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    base.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def decoy_git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(decoy), *args], env=base, check=True,
                              capture_output=True, text=True).stdout

    decoy.mkdir()
    decoy_git("init", "-q", "-b", "main")
    (decoy / "tracked.txt").write_text("v1\n")
    decoy_git("add", "tracked.txt")
    decoy_git("-c", "user.name=Decoy", "-c", "user.email=decoy@example.invalid", "commit", "-q", "-m", "decoy")
    (decoy / "tracked.txt").write_text("v2 staged\n")
    decoy_git("add", "tracked.txt")
    index = decoy / ".git/index"
    before = (index.read_bytes(), decoy_git("rev-parse", "HEAD"), decoy_git("diff", "--cached", "--name-only"))
    assert before[2].strip() == "tracked.txt", "precondition: the decoy has a staged change"
    monkeypatch.setenv("GIT_DIR", str(decoy / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(decoy))
    monkeypatch.setenv("GIT_INDEX_FILE", str(index))
    _clean_snapshot(tmp_path / "src")
    after = (index.read_bytes(), decoy_git("rev-parse", "HEAD"), decoy_git("diff", "--cached", "--name-only"))
    assert after == before, "the snapshot fixture wrote into the decoy repository"


@pytest.mark.skipif(shutil.which("git") is None, reason="git required for a clean source snapshot")
def test_host_refresh_and_init_routines_proceed_over_a_zero_byte_config(tmp_path):
    """Readers: the real host updater refreshes AGY over a pre-existing 0-byte config, and the real
    /cpp:init AGY MCP routine registers into it."""
    src = _clean_snapshot(tmp_path / "src")
    home, path = _home(tmp_path, b"")
    refresh = subprocess.run(  # binary-guard: allow runs the repo updater with sys.executable only
        [sys.executable, str(src / "scripts/cpp-host-update.py"), "refresh", "--source-root", str(src),
         "--home", str(home), "--select", "antigravity", "--json"],
        env=_env(home), capture_output=True, text=True, timeout=120,
    )
    assert refresh.returncode == 0, refresh.stdout + refresh.stderr
    assert path.read_bytes() == b"", "a skills refresh leaves the empty MCP config alone"
    scratch = tmp_path / "mcp-tmp"
    scratch.mkdir()
    env = dict(_env(home), CPP_DIR=str(ROOT), TMPDIR=str(scratch), PYTHONOPTIMIZE="1")
    run_dir = subprocess.check_output(  # binary-guard: allow runs the repo helper with sys.executable only
        [sys.executable, str(ROOT / "scripts/cpp-mcp-state.py"), "begin", "--document",
         str(ROOT / ".claude/commands/cpp/init.md")], env=env, text=True, timeout=15,
    ).strip()
    try:
        init = subprocess.run(  # binary-guard: allow bash runs the real init routines
            ["bash", "-c", 'source "$CPP_MCP_RUN_DIR/routines.sh" || exit 3\n'
             "cpp_register_agy_mcp second-opinion || exit $?\ncpp_register_agy_mcp playwright || exit $?\n"],
            cwd=tmp_path, env=dict(env, CPP_MCP_RUN_DIR=run_dir), capture_output=True, text=True, timeout=60,
        )
    finally:
        subprocess.run([sys.executable, str(ROOT / "scripts/cpp-mcp-state.py"), "cleanup",  # binary-guard: allow
                        "--run-dir", run_dir], env=env, timeout=15)
    assert init.returncode == 0, init.stdout + init.stderr
    assert set(json.loads(path.read_text())["mcpServers"]) == {"second-opinion", "playwright"}


@pytest.mark.parametrize(("exit_code", "reason"), [(3, "mcp_config.json: invalid JSON (x)"), (4, "something else"),
                                               (4, "mcp-ownership.json: invalid JSON (x)")],
                         ids=["wrong-exit", "wrong-reason", "wrong-file"])
def test_the_invalid_json_control_refuses_a_wrong_unknown(tmp_path, exit_code, reason):
    """#2112 review: the control's invalid-json case accepts only exit 4 for invalid JSON, not any
    nonzero exit that prints the unknown signal."""
    mutant = tmp_path / "mutant-gate.py"
    report = {"verdict": "unknown", "exit_code": exit_code, "reason": reason}
    mutant.write_text(
        "import json, sys\n"
        f"print(json.dumps({report!r}))\n"
        "print('AGY_MCP: unknown', file=sys.stderr)\n"
        f"sys.exit({exit_code})\n"
    )
    case = ROOT / "controls/antigravity-mcp/cases/unknown-invalid-json"
    assert json.loads((case / "case.json").read_text())["scenario"] == "invalid-json", "precondition: the case"
    result = subprocess.run(  # binary-guard: allow runs the repo control runner with sys.executable only
        [sys.executable, str(ROOT / "controls/antigravity-mcp/run-case.py"), str(mutant), str(case)],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode != 0 and "RuntimeError" in result.stderr, result.stdout + result.stderr


def test_an_empty_config_with_an_empty_ledger_says_cpp_owns_nothing(tmp_path):
    """#2112 review: a valid ledger with no entries is not an absent ledger; the reason claims only
    what the check established."""
    home, _ = _home(tmp_path, b"")
    managed = home / ".gemini/config/.cpp-managed"
    managed.mkdir()
    (managed / "mcp-ownership.json").write_text(json.dumps(
        {"schema": 1, "producer": "claude-power-pack", "harness": "antigravity", "entries": {}}) + "\n")
    (managed / "mcp-ownership.json").chmod(0o600)
    result = _drift(home)
    assert result.returncode == EXIT_NA, result.stdout
    reason = json.loads(result.stdout)["reason"]
    assert reason == "mcp_config.json is empty (no MCP configured) and CPP owns no MCP entries", reason
    assert "ledger is absent" not in reason


def test_the_host_adapter_merge_populates_a_zero_byte_config(tmp_path):
    """Reader: AntigravityAdapter.mcp_merge via the host updater's merge_antigravity_mcp, not the
    mcp-drift CLI, merges into a pre-existing 0-byte config."""
    from lib.host_update.host import merge_antigravity_mcp, registry

    home, path = _home(tmp_path, b"")
    report = merge_antigravity_mcp(registry(home), desired=default_desired_servers(env={}))
    assert report is not None and report.exit_code == EXIT_OK, report
    assert json.loads(path.read_text()) == {"mcpServers": default_desired_servers(env={})}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize(("size", "expected"), [
    (agy_mcp.MAX_CONFIG_BYTES, EXIT_NA),
    (agy_mcp.MAX_CONFIG_BYTES + 1, EXIT_UNKNOWN),
], ids=["at-limit", "over-limit"])
def test_whitespace_only_config_obeys_the_existing_read_limit(tmp_path, size, expected):
    """#2112 pass 3 LOW: empty-by-whitespace holds within the 4 MiB read cap; one byte over is still
    refused by the size guard (exit 4). The cap is kept."""
    home, path = _home(tmp_path, b" " * size)
    assert path.stat().st_size == size, "precondition: the planted size"
    result = _drift(home)
    assert result.returncode == expected, result.stdout[-500:]
    if expected == EXIT_UNKNOWN:
        assert "exceeds maximum supported size" in json.loads(result.stdout)["reason"]


def test_setup_guidance_does_not_send_an_empty_config_to_merge():
    """#2112 pass 3 MEDIUM: the setup doc's merge-first instruction exempts empty configs, so an
    operator is not told to register servers they never selected."""
    text = " ".join((ROOT / "docs/ANTIGRAVITY_SETUP.md").read_text().split())
    assert "already exists with content but without CPP's MCP keys, and the preflight reports drift" in text
    assert ("An empty file, or one holding only JSON whitespace (space, tab, CR, LF) within the 4 MiB read limit, "
            "with no CPP-owned entries needs nothing") in text
    assert ("Invalid JSON (including a vertical tab or form feed on its own) and a file over the limit are still "
            "refused (exit 4); valid JSON is checked as usual") in text
    assert "already exists without CPP's MCP keys, run" not in text


def test_the_empty_merge_control_refuses_a_registration_without_ownership(tmp_path):
    """#2112 pass 4 LOW: a gate that writes CPP's entries into the empty stub but records no ledger
    and reports no server rows - exit 0, 'current' - must not satisfy the GOOD empty-merge case."""
    mutant = tmp_path / "mutant-gate.py"
    mutant.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from lib.antigravity_mcp import default_desired_servers\n"
        "home = Path(sys.argv[sys.argv.index('--agy-home') + 1])\n"
        "cfg = home / '.gemini/config/mcp_config.json'\n"
        "cfg.write_text(json.dumps({'mcpServers': default_desired_servers(env={})}))\n"
        "print(json.dumps({'operation': 'merge', 'verdict': 'current', 'exit_code': 0, 'servers': [],\n"
        "                  'foreign_entries_preserved': 0, 'foreign_top_level_keys': []}))\n"
        "print('AGY_MCP: current', file=sys.stderr)\n"
    )
    case = ROOT / "controls/antigravity-mcp/cases/good-merge-into-empty-config"
    assert json.loads((case / "case.json").read_text())["scenario"] == "merge-into-empty", "precondition"
    result = subprocess.run(  # binary-guard: allow runs the repo control runner with sys.executable only
        [sys.executable, str(ROOT / "controls/antigravity-mcp/run-case.py"), str(mutant), str(case)],
        capture_output=True, text=True, timeout=60, env=_env(tmp_path),
    )
    assert result.returncode != 0 and "RuntimeError" in result.stderr, result.stdout + result.stderr


AGY_REFILL = json.dumps({"mcpServers": {"agy-own": {"command": "echo", "args": ["agy"]}}}).encode()


@pytest.mark.parametrize("replace_file", [False, True], ids=["refilled-in-place", "replaced-by-rename"])
def test_a_concurrent_refill_between_read_and_commit_is_never_overwritten(tmp_path, monkeypatch, replace_file):
    """#2112 pass 5: agy writes this file itself. If it refills the empty stub after CPP read it and
    before CPP commits, the merge refuses (exit 4) and agy's bytes survive - in place or by rename."""
    home, path = _home(tmp_path, b"")
    real_stage = agy_mcp._stage_temp_file
    refilled: list[str] = []

    def stage_then_agy_writes(dir_fd, name, content, mode=0o600):
        staged = real_stage(dir_fd, name, content, mode)
        if name == "mcp_config.json":
            if replace_file:
                other = path.with_name("agy-tmp")
                other.write_bytes(AGY_REFILL)
                os.replace(other, path)
            else:
                path.write_bytes(AGY_REFILL)
            refilled.append(name)
        return staged

    monkeypatch.setattr(agy_mcp, "_stage_temp_file", stage_then_agy_writes)
    report = agy_mcp.merge_agy_mcp(home, default_desired_servers(env={}))
    assert refilled == ["mcp_config.json"], "precondition: agy wrote between CPP's read and its commit"
    assert report.exit_code == EXIT_UNKNOWN and "changed while CPP was merging" in report.reason, report
    assert path.read_bytes() == AGY_REFILL, "agy's concurrent write must survive"
    assert not (home / ".gemini/config/.cpp-managed/mcp-ownership.json").exists(), "no ledger for a refused merge"
    assert not [p for p in path.parent.iterdir() if ".cpp-tmp-" in p.name], "no staged temp left behind"


def test_an_unchanged_config_still_merges_through_the_recheck(tmp_path):
    """The recheck refuses only a real change: an untouched empty stub merges as before."""
    home, path = _home(tmp_path, b"")
    report = agy_mcp.merge_agy_mcp(home, default_desired_servers(env={}))
    assert report.exit_code == EXIT_OK, report
    assert json.loads(path.read_text()) == {"mcpServers": default_desired_servers(env={})}
