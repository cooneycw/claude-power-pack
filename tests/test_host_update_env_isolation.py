"""Decoy-repository and SECOND_OPINION_URL environment isolation tests (issue #2123).

Verifies that host_update test fixtures and command runners never write into a
caller's Git repository when GIT_INDEX_FILE or GIT_DIR/GIT_WORK_TREE/etc. are
inherited (such as during a git hook), and that an ambient
SECOND_OPINION_URL=http://localhost:8080/sse never alters host_update verdicts.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lib.disposable_git import init_disposable_repository, isolated_git_environment
from tests.test_host_update_adapters import cli as adapters_cli
from tests.test_host_update_adapters import source as source_fixture
from tests.test_host_update_adapters import source_template as source_template_fixture
from tests.test_host_update_cli import cli as fixture_cli
from tests.test_host_update_command import run_maintained
from tests.test_host_update_core import Case

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not shutil.which("git") or not shutil.which("bash"),
    reason="git and bash required for host_update environment isolation tests",
)


def _decoy_git(decoy: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(decoy), *args],
        env=isolated_git_environment(),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return result.stdout


def _make_decoy_repo(path: Path) -> Path:
    """Create a decoy Git repository with one commit and one staged change."""
    init_disposable_repository(path, name="Decoy", email="decoy@example.invalid")
    tracked = path / "tracked.txt"
    tracked.write_text("initial decoy content\n", encoding="utf-8")
    _decoy_git(path, "add", "tracked.txt")
    _decoy_git(path, "commit", "-qm", "decoy initial commit")
    # Stage a distinct change so .git/index and `git diff --cached` are non-empty.
    tracked.write_text("initial decoy content\nstaged decoy line\n", encoding="utf-8")
    staged_new = path / "staged-only.txt"
    staged_new.write_text("precious staged decoy work\n", encoding="utf-8")
    _decoy_git(path, "add", "tracked.txt", "staged-only.txt")
    return path


def _decoy_snapshot(decoy: Path) -> tuple[bytes, str, str, str]:
    index_bytes = (decoy / ".git/index").read_bytes()
    head_sha = _decoy_git(decoy, "rev-parse", "HEAD").strip()
    cached_diff = _decoy_git(decoy, "diff", "--cached")
    status = _decoy_git(decoy, "status", "--porcelain")
    return index_bytes, head_sha, cached_diff, status


def _hostile_git_vars(decoy: Path, mode: str) -> dict[str, str]:
    if mode == "index-only":
        return {"GIT_INDEX_FILE": str(decoy / ".git/index")}
    assert mode == "dir-and-worktree"
    return {
        "GIT_DIR": str(decoy / ".git"),
        "GIT_WORK_TREE": str(decoy),
        "GIT_COMMON_DIR": str(decoy / ".git"),
        "GIT_OBJECT_DIRECTORY": str(decoy / ".git/objects"),
        "GIT_CONFIG_PARAMETERS": "'user.name=HostileDecoy'",
    }


@pytest.mark.parametrize("mode", ["index-only", "dir-and-worktree"])
def test_host_update_fixtures_and_runners_leave_decoy_repo_byte_identical(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    """Decoy repo index, HEAD, staged diff, and status stay byte-identical under hostile GIT_*."""
    decoy = _make_decoy_repo(tmp_path / f"decoy-{mode}")
    before = _decoy_snapshot(decoy)
    assert before[2], "precondition: decoy repo must have a non-empty staged diff"

    for key, value in _hostile_git_vars(decoy, mode).items():
        monkeypatch.setenv(key, value)

    class _Factory:
        def mktemp(self, name: str) -> Path:
            dest = tmp_path / f"factory-{mode}-{name}"
            dest.mkdir(parents=True, exist_ok=True)
            return dest

    # 1. Exercise source_template (git archive, init, config, add, commit).
    template = source_template_fixture.__wrapped__(_Factory())
    assert _decoy_snapshot(decoy) == before, f"source_template mutated decoy under {mode}"

    # 2. Exercise source fixture (git clone, config) and adapters cli().
    clone_tmp = tmp_path / f"clone-{mode}"
    clone_tmp.mkdir()
    cloned = source_fixture.__wrapped__(clone_tmp, template)
    assert _decoy_snapshot(decoy) == before, f"source fixture mutated decoy under {mode}"

    home_cli = tmp_path / f"home-cli-{mode}"
    home_cli.mkdir()
    cli_proc, cli_report = adapters_cli(cloned, home_cli, "refresh", "--select", "codex")
    assert cli_proc.returncode == 0, cli_report
    assert _decoy_snapshot(decoy) == before, f"adapters.cli mutated decoy under {mode}"

    # 3. Exercise run_maintained (maintained /cpp:update bash fences) on an enrolled home.
    home_maint = tmp_path / f"home-maint-{mode}"
    home_maint.mkdir()
    seed_proc, seed_report = adapters_cli(cloned, home_maint, "refresh", "--select", "codex")
    assert seed_proc.returncode == 0, seed_report
    maint = run_maintained(cloned, home_maint, finish=True)
    assert "CPP_REFRESH_EXIT=0" in maint.stdout, maint.stdout + maint.stderr
    assert _decoy_snapshot(decoy) == before, f"run_maintained mutated decoy under {mode}"

    # 4. Exercise fixture CLI (test_host_update_cli.cli).
    case = Case(tmp_path / f"fixture-case-{mode}")
    case.descriptor()
    fx = fixture_cli(case, "refresh")
    assert fx.returncode == 0, fx.stderr + fx.stdout
    assert _decoy_snapshot(decoy) == before, f"test_host_update_cli.cli mutated decoy under {mode}"


def test_second_opinion_sse_env_does_not_alter_host_update_verdicts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SECOND_OPINION_URL=http://localhost:8080/sse must not change host_update test verdicts."""
    sse_url = "http://localhost:8080/sse"
    monkeypatch.setenv("SECOND_OPINION_URL", sse_url)

    class _Factory:
        def mktemp(self, name: str) -> Path:
            dest = tmp_path / f"sse-{name}"
            dest.mkdir(parents=True, exist_ok=True)
            return dest

    template = source_template_fixture.__wrapped__(_Factory())
    clone_tmp = tmp_path / "sse-clone"
    clone_tmp.mkdir()
    cloned = source_fixture.__wrapped__(clone_tmp, template)

    # 1. Subprocess cli() selecting antigravity + qwen (both read SECOND_OPINION_URL).
    home_cli = tmp_path / "home-sse-cli"
    home_cli.mkdir()
    proc, report = adapters_cli(cloned, home_cli, "refresh", "--select", "antigravity", "--select", "qwen")
    assert proc.returncode == 0, report
    by_harness = {row["harness"]: row for row in report["results"]}
    assert by_harness["antigravity"]["after"]["state"] == "current"
    assert by_harness["qwen"]["after"]["state"] == "current"

    # 2. Subprocess run_maintained() with antigravity + qwen enrolled.
    maint = run_maintained(cloned, home_cli, finish=True)
    assert "CPP_REFRESH_EXIT=0" in maint.stdout, maint.stdout + maint.stderr

    # 3. Real nested pytest subprocess with SECOND_OPINION_URL=/sse in caller env
    #    verifies in-process run_host() tests via conftest.py autouse isolation.
    basetemp = tmp_path / "nested-basetemp"
    nested_env = dict(os.environ, SECOND_OPINION_URL=sse_url)
    nested = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            f"--basetemp={basetemp}",
            "tests/test_host_update_adapters.py::test_real_adapters_and_claude_checker",
        ],
        cwd=ROOT,
        env=nested_env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert nested.returncode == 0, nested.stdout + nested.stderr
