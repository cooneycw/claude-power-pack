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
from pathlib import Path

import pytest

from lib.host_update.source import pinned_source

GIT = shutil.which("git")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(GIT is None or BASH is None, reason="git and bash required")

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

    def git(*args: str) -> str:
        return subprocess.run([GIT, "-C", str(root), *args], env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    git("add", "README.md")
    git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
    return git("rev-parse", "HEAD")


def _slow_checkout_shim(bin_dir: Path) -> Path:
    """A `git` that sleeps before `checkout` and records the delay it really took.

    Paths reach the shim through the environment, never through its source.
    """
    bin_dir.mkdir()
    shim = bin_dir / "git"
    shim.write_text(
        "#!" + str(BASH) + "\n"
        "for a in \"$@\"; do\n"
        "  if [ \"$a\" = checkout ]; then\n"
        "    [ -n \"$EPOCHREALTIME\" ] || exit 98\n"
        "    start=$EPOCHREALTIME\n"
        "    sleep \"$SLOW_CHECKOUT_SECONDS\" || exit 97\n"
        "    printf '%s %s\\n' \"$start\" \"$EPOCHREALTIME\" > \"$SLOW_CHECKOUT_MARKER\"\n"
        "    break\n"
        "  fi\n"
        "done\n"
        "exec \"$SLOW_CHECKOUT_REAL_GIT\" \"$@\"\n"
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
        start, end = (float(value) for value in marker.read_text().split())
        delayed = end - start
        assert delayed > FORMER_BOUND_SECONDS, (
            f"precondition: the checkout itself was delayed past the former {FORMER_BOUND_SECONDS} s bound "
            f"({delayed:.1f}s)"
        )
        assert revision.commit == commit
        assert (revision.snapshot_root / "README.md").read_text() == "fixture\n"
