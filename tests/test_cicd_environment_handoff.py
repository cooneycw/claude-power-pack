"""CPP uv selection restores caller target-environment policy only after boot."""

import builtins
import os
import runpy
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from lib.cicd import __main__ as entry

REPO_ROOT = Path(__file__).resolve().parents[1]
VALUE = "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT"
PRESENT = VALUE + "_PRESENT"


class _EnvBaseline:
    """Opaque holder for os.environ baseline so pytest tracebacks never dump unrelated env vars."""

    def __init__(self, snapshot: dict[str, str]) -> None:
        self.snapshot = snapshot

    def __repr__(self) -> str:
        return f"<_EnvBaseline({len(self.snapshot)} keys)>"


def _environ_snapshot() -> dict[str, str]:
    """Snapshot os.environ excluding pytest's own phase marker PYTEST_CURRENT_TEST."""
    return {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}


def _environ_diff(before: dict[str, str], after: dict[str, str]) -> str:
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(k for k in set(before) & set(after) if before[k] != after[k])
    return f"added={added!r}, removed={removed!r}, changed={changed!r}"


def _live_environ_diff(baseline: _EnvBaseline) -> str | None:
    after = _environ_snapshot()
    if after == baseline.snapshot:
        return None
    return _environ_diff(baseline.snapshot, after)


@pytest.fixture(scope="module", autouse=True)
def _guard_module_environ_and_no_stray_target_env():
    baseline = _EnvBaseline(_environ_snapshot())
    yield baseline
    diff = _live_environ_diff(baseline)
    if diff is not None:
        pytest.fail(f"module leaked os.environ changes: {diff}")
    stray = sorted(p.name for p in REPO_ROOT.glob(".target env*"))
    assert not stray, f"stray .target env* path(s) created in checkout root: {stray}"


@pytest.fixture(autouse=True)
def _guard_each_test_os_environ(_guard_module_environ_and_no_stray_target_env, monkeypatch):
    baseline = _guard_module_environ_and_no_stray_target_env
    yield
    monkeypatch.undo()
    diff = _live_environ_diff(baseline)
    if diff is not None:
        pytest.fail(f"test leaked os.environ changes: {diff}")


@contextmanager
def _restore_os_environ():
    snapshot = dict(os.environ)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(snapshot)


@pytest.mark.parametrize("original", [None, "", ".target-env", "/owned target/.venv", ".env $literal $(not-eval)"])
def test_handoff_restores_exact_value_and_presence(original):
    environment = {
        VALUE: original or "",
        PRESENT: "" if original is None else "x",
        "UV_PROJECT_ENVIRONMENT": "/wrong-cpp-env",
        "UNRELATED": "keep",
    }
    entry.restore_target_environment(environment)
    assert ("UV_PROJECT_ENVIRONMENT" in environment) is (original is not None)
    if original is not None:
        assert environment["UV_PROJECT_ENVIRONMENT"] == original
    assert VALUE not in environment and PRESENT not in environment
    assert environment["UNRELATED"] == "keep"


def test_unmarked_direct_cli_caller_keeps_its_policy():
    environment = {"UV_PROJECT_ENVIRONMENT": ".direct-user-env"}
    entry.restore_target_environment(environment)
    assert environment == {"UV_PROJECT_ENVIRONMENT": ".direct-user-env"}


@pytest.mark.parametrize(
    "metadata",
    [{VALUE: "orphan"}, {PRESENT: "x"}, {PRESENT: "invalid", VALUE: "value"}, {PRESENT: "", VALUE: "inconsistent"}],
)
def test_incomplete_or_invalid_handoff_is_not_readiness(metadata):
    with pytest.raises(ValueError, match="environment policy"):
        entry.restore_target_environment(metadata)


def test_invalid_launch_refuses_before_cli_import_or_dispatch(monkeypatch, capsys):
    original = builtins.__import__
    imported = []

    def observe(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "cli" and level == 1:
            imported.append(True)
        return original(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", observe)
    monkeypatch.setenv(VALUE, "private-fixture-value")
    monkeypatch.setenv(PRESENT, "invalid-fixture-status")
    monkeypatch.setattr(sys, "argv", ["lib.cicd", "detect", "--json"])
    monkeypatch.delitem(sys.modules, "lib.cicd.__main__", raising=False)
    with _restore_os_environ():
        with pytest.raises(SystemExit) as exc:
            runpy.run_module("lib.cicd", run_name="__main__")
    assert exc.value.code == 1 and not imported
    output = capsys.readouterr()
    assert not output.out
    assert "environment policy is unverified" in output.err
    assert "private-fixture-value" not in output.err
    assert "invalid-fixture-status" not in output.err


@pytest.mark.parametrize("command", ["detect", "check", "run", "verify", "pipeline", "container"])
def test_all_commands_restore_before_import_and_dispatch(monkeypatch, command):
    original = builtins.__import__
    observed = []
    policy = ".target env $literal $(not-eval)"

    def record():
        observed.append((os.environ.get("UV_PROJECT_ENVIRONMENT"), VALUE in os.environ, PRESENT in os.environ))

    def observe(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "cli" and level == 1:
            record()
            return SimpleNamespace(run=record)
        return original(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", observe)
    monkeypatch.setenv(VALUE, policy)
    monkeypatch.setenv(PRESENT, "x")
    monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)
    monkeypatch.setattr(sys, "argv", ["lib.cicd", command])
    monkeypatch.delitem(sys.modules, "lib.cicd.__main__", raising=False)
    with _restore_os_environ():
        runpy.run_module("lib.cicd", run_name="__main__")
    assert observed == [(policy, False, False), (policy, False, False)]


def test_environ_diff_reports_key_names_only_without_values():
    before = {
        "UNCHANGED_KEY": "SENTINEL_UNCHANGED_SECRET",
        "REMOVED_KEY": "SENTINEL_REMOVED_SECRET",
        "CHANGED_KEY": "SENTINEL_OLD_SECRET",
    }
    after = {
        "UNCHANGED_KEY": "SENTINEL_UNCHANGED_SECRET",
        "CHANGED_KEY": "SENTINEL_NEW_SECRET",
        "ADDED_KEY": "SENTINEL_ADDED_SECRET",
    }
    message = _environ_diff(before, after)
    assert message == "added=['ADDED_KEY'], removed=['REMOVED_KEY'], changed=['CHANGED_KEY']"
    for sentinel in (
        "SENTINEL_UNCHANGED_SECRET",
        "SENTINEL_REMOVED_SECRET",
        "SENTINEL_OLD_SECRET",
        "SENTINEL_NEW_SECRET",
        "SENTINEL_ADDED_SECRET",
    ):
        assert sentinel not in message
