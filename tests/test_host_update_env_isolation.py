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
import xml.etree.ElementTree as ET
from contextlib import ExitStack
from pathlib import Path

import pytest

from lib.disposable_git import init_disposable_repository, isolated_git_environment
from tests.install_home import SHM, scratch_home
from tests.test_host_update_adapters import cli as adapters_cli
from tests.test_host_update_adapters import isolated_host_update_env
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

DECOY_SUITE_NODES: tuple[str, ...] = (
    "tests/test_host_update_cli.py::test_source_binding_supports_linked_worktree_and_shallow_clone[shallow]",
    "tests/test_host_update_transactions.py::test_same_package_two_revisions_end_in_one_complete_revision[False]",
    "tests/test_host_update_links.py::test_script_data_files_matches_flow_helpers_install_nonexec_helpers",
    "tests/test_host_update_permissions.py::test_unwritable_destination_other_real_adapters_refresh",
    "tests/test_host_update_ci_shape.py::test_stable_helper_symlink_bootstraps_physical_repository",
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
    # Use --no-optional-locks so read-only snapshot checks never refresh .git/index.
    index_bytes = (decoy / ".git/index").read_bytes()
    head_sha = _decoy_git(decoy, "--no-optional-locks", "rev-parse", "HEAD").strip()
    cached_diff = _decoy_git(decoy, "--no-optional-locks", "diff", "--cached")
    status = _decoy_git(decoy, "--no-optional-locks", "status", "--porcelain")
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


def _install_exclusive_hostile_git_vars(
    monkeypatch: pytest.MonkeyPatch,
    decoy: Path,
    mode: str,
) -> dict[str, str]:
    """Strip every inherited GIT_* variable and install only the decoy routing vars."""
    for key in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(key, raising=False)
    hostile = _hostile_git_vars(decoy, mode)
    for key, value in hostile.items():
        monkeypatch.setenv(key, value)
    active_git = {k: v for k, v in os.environ.items() if k.startswith("GIT_")}
    assert active_git == hostile
    decoy_prefix = str(decoy)
    for key, value in active_git.items():
        if key != "GIT_CONFIG_PARAMETERS":
            assert value == decoy_prefix or value.startswith(decoy_prefix + os.sep), (
                f"{key}={value!r} does not point inside decoy {decoy_prefix!r}"
            )
    return hostile


def _run_nested_pytest(
    tmp_path: Path,
    label: str,
    nodeids: tuple[str, ...],
    *,
    extra_env: dict[str, str],
    timeout: int = 240,
) -> None:
    """Run selected pytest nodes in an isolated child and prove every node executed and passed."""
    basetemp = tmp_path / f"nested-basetemp-{label}"
    junit_xml = tmp_path / f"nested-junit-{label}.xml"
    nested_env = isolated_host_update_env(**extra_env)
    nested_env.pop("PYTEST_ADDOPTS", None)
    nested = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-o",
            "addopts=",
            f"--basetemp={basetemp}",
            f"--junitxml={junit_xml}",
            *nodeids,
        ],
        cwd=ROOT,
        env=nested_env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    assert nested.returncode == 0, nested.stdout + nested.stderr
    assert junit_xml.exists(), f"missing JUnit XML report at {junit_xml}"
    root = ET.fromstring(junit_xml.read_text(encoding="utf-8"))
    cases = list(root.iter("testcase"))
    assert len(cases) == len(nodeids), (
        f"expected {len(nodeids)} executed testcase(s), got {len(cases)}: "
        f"{[c.attrib.get('name') for c in cases]}"
    )
    expected_names = [nodeid.rsplit("::", 1)[-1] for nodeid in nodeids]
    actual_names = [c.attrib.get("name", "") for c in cases]
    assert sorted(actual_names) == sorted(expected_names), (
        f"executed testcase names {actual_names!r} != expected {expected_names!r}"
    )
    for case in cases:
        assert case.find("skipped") is None, f"testcase {case.attrib.get('name')} was skipped"
        assert case.find("failure") is None, f"testcase {case.attrib.get('name')} failed"
        assert case.find("error") is None, f"testcase {case.attrib.get('name')} errored"


def test_isolated_host_update_env_strips_git_endpoint_and_defer_defaults() -> None:
    """isolated_host_update_env removes ambient GIT_* routing, SECOND_OPINION_URL, and CPP_DEFER_SURFACES."""
    hostile_base = {
        "PATH": os.environ.get("PATH", ""),
        "GIT_INDEX_FILE": "/tmp/decoy/.git/index",
        "GIT_DIR": "/tmp/decoy/.git",
        "GIT_WORK_TREE": "/tmp/decoy",
        "SECOND_OPINION_URL": "http://localhost:8080/sse",
        "CPP_DEFER_SURFACES": "codex",
    }
    expected_git_fences = {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    cleaned = isolated_host_update_env(hostile_base)
    assert {k: v for k, v in cleaned.items() if k.startswith("GIT_")} == expected_git_fences
    assert "SECOND_OPINION_URL" not in cleaned
    assert "CPP_DEFER_SURFACES" not in cleaned

    explicit_defer = isolated_host_update_env(hostile_base, defer_surfaces="codex")
    assert explicit_defer["CPP_DEFER_SURFACES"] == "codex"
    assert {k: v for k, v in explicit_defer.items() if k.startswith("GIT_")} == expected_git_fences
    assert "SECOND_OPINION_URL" not in explicit_defer


def _assert_scratch_home_route(home: Path, route: str, fallback_base: Path) -> None:
    """Verify scratch_home selected either a tmpfs holder under /dev/shm or the on-disk fallback."""
    if route.startswith("tmpfs "):
        assert home.is_relative_to(SHM), f"tmpfs route {route!r} produced non-SHM home {home}"
    else:
        assert route.startswith("pytest tmp_path ("), f"unexpected scratch_home route: {route!r}"
        assert home == fallback_base / "home", f"disk fallback {route!r} produced {home} != {fallback_base / 'home'}"


@pytest.mark.timeout(300)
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

    hostile = _install_exclusive_hostile_git_vars(monkeypatch, decoy, mode)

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

    with ExitStack() as stack:
        cli_base = tmp_path / f"home-cli-{mode}"
        home_cli, route_cli = stack.enter_context(scratch_home(cli_base))
        _assert_scratch_home_route(home_cli, route_cli, cli_base)
        home_cli.mkdir(parents=True)
        cli_proc, cli_report = adapters_cli(cloned, home_cli, "refresh", "--select", "codex")
        assert cli_proc.returncode == 0, cli_report
        assert _decoy_snapshot(decoy) == before, f"adapters.cli mutated decoy under {mode}"

        # 3. Exercise run_maintained (maintained /cpp:update bash fences) on an enrolled home.
        maint_base = tmp_path / f"home-maint-{mode}"
        home_maint, route_maint = stack.enter_context(scratch_home(maint_base))
        _assert_scratch_home_route(home_maint, route_maint, maint_base)
        home_maint.mkdir(parents=True)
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

    # 5. Exercise real test nodes across the importing suites (shallow clone,
    #    transaction clone + Worker Popen, links helper + ls-tree, permissions
    #    subprocess env, ci-shape helper --help) under the exact decoy GIT_* env.
    _run_nested_pytest(
        tmp_path,
        f"decoy-suites-{mode}",
        DECOY_SUITE_NODES,
        extra_env=hostile,
        timeout=240,
    )
    assert _decoy_snapshot(decoy) == before, f"importing suite nodes mutated decoy under {mode}"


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
    sse_base = tmp_path / "home-sse-cli"
    with scratch_home(sse_base) as (home_cli, route_sse):
        _assert_scratch_home_route(home_cli, route_sse, sse_base)
        home_cli.mkdir(parents=True)
        proc, report = adapters_cli(cloned, home_cli, "refresh", "--select", "antigravity", "--select", "qwen")
        assert proc.returncode == 0, report
        by_harness = {row["harness"]: row for row in report["results"]}
        assert by_harness["antigravity"]["after"]["state"] == "current"
        assert by_harness["qwen"]["after"]["state"] == "current"

        # 2. Subprocess run_maintained() with antigravity + qwen enrolled.
        maint = run_maintained(cloned, home_cli, finish=True)
        assert "CPP_REFRESH_EXIT=0" in maint.stdout, maint.stdout + maint.stderr

    # 3. Focused in-process adapter regression run via isolated nested pytest with
    #    SECOND_OPINION_URL=/sse, proving conftest.py autouse isolation and verifying
    #    via JUnit XML that the selected node actually executed without skipping.
    _run_nested_pytest(
        tmp_path,
        "sse-inprocess",
        ("tests/test_host_update_adapters.py::test_legacy_exact_match_bootstrap_or_stale_unknown[False]",),
        extra_env={"SECOND_OPINION_URL": sse_url},
        timeout=180,
    )
