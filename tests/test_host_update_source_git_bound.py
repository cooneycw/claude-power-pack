"""Issue #2108: a slow pinned-source checkout must not turn into exit 4 (unknown).

Measured on a 16-CPU runner at 2x oversubscription, the private snapshot's
`git checkout --detach` took 9.7 s (p50) to 12.2 s (max). A fixed 10 s source
git bound therefore failed about half of loaded refreshes with TimeoutExpired.
This case makes the checkout deterministically slower than that old bound,
through a real `git` shim on PATH, and requires the snapshot to complete.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lib.host_update import driver
from lib.host_update.source import pinned_source

GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(GIT is None, reason="git required")

# The fixed source-Git bound before #2108. The delay must exceed it, and the
# precondition measures against THIS number, not against the delay itself.
FORMER_BOUND_SECONDS = 10
# Strictly above the former bound and far below the measured new one.
SLOW_CHECKOUT_SECONDS = 11


def _fixture_repo(root: Path) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    root.mkdir()
    (root / "README.md").write_text("fixture\n")

    git_bin = GIT
    assert git_bin is not None, "precondition: git is on PATH (the module skips otherwise)"

    def git(*args: str) -> str:
        return subprocess.run([git_bin, "-C", str(root), *args], env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    git("add", "README.md")
    git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
    return git("rev-parse", "HEAD")


def _slow_checkout_shim(bin_dir: Path) -> Path:
    """A `git` that sleeps before `checkout` and records the delay it really took.

    Written in the test's own Python (no Bash version floor), timed with a
    monotonic clock; paths reach it through the environment, never its source.
    """
    bin_dir.mkdir()
    shim = bin_dir / "git"
    shim.write_text(
        "#!" + sys.executable + "\n"
        "import os, sys, time\n"
        "if 'checkout' in sys.argv[1:]:\n"
        "    start = time.monotonic()\n"
        "    time.sleep(float(os.environ['SLOW_CHECKOUT_SECONDS']))\n"
        "    with open(os.environ['SLOW_CHECKOUT_MARKER'], 'w') as marker:\n"
        "        marker.write(repr(time.monotonic() - start))\n"
        "real = os.environ['SLOW_CHECKOUT_REAL_GIT']\n"
        "os.execv(real, [real, *sys.argv[1:]])\n"
    )
    shim.chmod(0o755)
    return bin_dir / "checkout-delay"


def test_pinned_source_survives_a_checkout_slower_than_ten_seconds(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "source"
    commit = _fixture_repo(source)
    marker = _slow_checkout_shim(tmp_path / "bin")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SLOW_CHECKOUT_SECONDS", str(SLOW_CHECKOUT_SECONDS))
    monkeypatch.setenv("SLOW_CHECKOUT_MARKER", str(marker))
    monkeypatch.setenv("SLOW_CHECKOUT_REAL_GIT", str(GIT))
    assert shutil.which("git") == str(tmp_path / "bin" / "git"), "precondition: the shim is the git on PATH"
    assert not marker.exists()

    with pinned_source(source) as revision:
        assert marker.exists(), "precondition: the snapshot checkout went through the shim"
        delayed = float(marker.read_text())
        assert delayed > FORMER_BOUND_SECONDS, (
            f"precondition: the checkout itself was delayed past the former {FORMER_BOUND_SECONDS} s bound "
            f"({delayed:.1f}s)"
        )
        assert revision.commit == commit
        assert (revision.snapshot_root / "README.md").read_text() == "fixture\n"


# The measured worst `checkout --detach` under 2x CPU load (issue #2108).
MEASURED_MAX_CHECKOUT_SECONDS = 12.22


def test_source_git_keeps_a_finite_measured_hang_guard(tmp_path: Path, monkeypatch) -> None:
    """The snapshot checkout keeps a hang guard: finite, well above the measured max, at most 120 s."""
    source = tmp_path / "source"
    _fixture_repo(source)
    calls: list[tuple[list[str], object]] = []
    real_run = subprocess.run

    def recording_run(argv, *args, **kwargs):
        calls.append((list(argv), kwargs.get("timeout")))
        return real_run(argv, *args, **kwargs)

    # Installed after fixture setup, so only pinned_source's own Git calls are seen.
    monkeypatch.setattr(driver.subprocess, "run", recording_run)
    with pinned_source(source):
        pass
    checkouts = [timeout for argv, timeout in calls if "checkout" in argv and "--detach" in argv]
    assert len(checkouts) == 1, f"precondition: pinned_source ran one snapshot checkout ({calls!r})"
    timeout = checkouts[0]
    assert isinstance(timeout, (int, float)), f"the snapshot checkout has no finite bound ({timeout!r})"
    assert 5 * MEASURED_MAX_CHECKOUT_SECONDS <= timeout <= 120, timeout
