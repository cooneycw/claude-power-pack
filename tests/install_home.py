"""Where a host-update test's private HOME lives (#2039).

A host refresh publishes durably: every written file and its parent directory
is fsynced (lib/host_update/scope.py). Measured on a loaded shared disk, one
refresh made about 1000 fsyncs and took 63-69 s; the same refresh with HOME on
tmpfs took 8-10 s, with identical actions and installed bytes. The production
code is unchanged; only a test's SCRATCH install target moves, and only when
the host can afford it.

The choice is guarded, because /dev/shm is RAM that other services share and
CI containers give it 64 MB:

* the root must exist, be a directory, and be mounted as tmpfs;
* it must be mounted read-write and have at least ``FLOOR_BYTES`` free;
* otherwise the test's on-disk ``tmp_path`` is used, and the reason is said;
* creating the private holder there can still fail (a sandbox, a race for
  space), and that falls back to disk too.

Source clones, templates and the pytest basetemp stay on disk. Tests that
assert durability, fsync or crash behaviour do not use this fixture.
"""
from __future__ import annotations

import os
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

SHM = Path("/dev/shm")
MOUNTS = Path("/proc/self/mounts")
FLOOR_BYTES = 2 * 1024 ** 3
PREFIX = "cpp-test-home-"


def tmpfs_root(root: Path = SHM, *, mounts: Path = MOUNTS,
               floor: int = FLOOR_BYTES) -> tuple[Path | None, str]:
    """Return ``(root, reason)`` when ``root`` qualifies, else ``(None, reason)``."""
    if not root.is_dir():
        return None, f"{root} does not exist"
    real = os.path.realpath(root)
    try:
        rows = mounts.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        return None, f"{mounts} unreadable ({error.strerror}); not assuming tmpfs"
    mounted = [(fields[2], fields[3].split(",") if len(fields) >= 4 else [])
               for fields in (row.split() for row in rows) if len(fields) >= 3 and fields[1] == real]
    if not mounted:
        return None, f"{root} is not a mount point"
    kind, options = mounted[-1]  # the last mount at a point is the visible one
    if kind != "tmpfs":
        return None, f"{root} is {kind}, not tmpfs"
    if "ro" in options:
        return None, f"{root} is mounted read-only"
    try:
        view = os.statvfs(root)
    except OSError as error:
        return None, f"{root} free space unreadable ({error.strerror}); not assuming room"
    free = view.f_bavail * view.f_frsize
    if free < floor:
        return None, f"{root} has {free} bytes free, under the {floor}-byte floor"
    return root, f"{root} is tmpfs with {free} bytes free"


def remove_tree(path: Path) -> None:
    """Delete ``path`` even when a test left directories read-only (chmod 0o555)."""
    if not os.path.lexists(path):
        return

    def _writable_retry(function, target, _info):
        parent = os.path.dirname(target)
        for each in (parent, target):
            try:
                if not os.path.islink(each):
                    os.chmod(each, stat.S_IMODE(os.lstat(each).st_mode) | stat.S_IWUSR | stat.S_IXUSR)
            except OSError:
                pass
        function(target)

    shutil.rmtree(path, onerror=_writable_retry)


@contextmanager
def scratch_home(base: Path, *, floor: int = FLOOR_BYTES, prefix: str = PREFIX, label: str = "install_home"):
    """Yield ``(home, route)``: a private HOME path (not yet created) and how it was chosen.

    The one guard and fallback shared by the pytest ``install_home`` fixture
    (2 GiB floor) and controls/antigravity-skill-install-fidelity's
    run-case.py (a 32 MiB floor, #2052). On tmpfs when ``tmpfs_root`` accepts
    the root at ``floor`` AND a private holder can be created there;
    otherwise ``base / "home"``. Everything created on tmpfs is removed on exit
    and the removal is asserted. ``route`` names the choice for a caller that
    may print it; this helper prints nothing, because a control case's own
    streams feed its verdict."""
    root, reason = tmpfs_root(floor=floor)
    if root is None:
        yield base / "home", f"pytest tmp_path ({reason})"
        return
    try:
        holder = Path(tempfile.mkdtemp(prefix=prefix, dir=root))
    except OSError as error:
        yield base / "home", f"pytest tmp_path ({root} accepted, but no holder could be created there: {error})"
        return
    try:
        yield holder / "home", f"tmpfs {holder} ({reason})"
    finally:
        remove_tree(holder)
        assert not os.path.lexists(holder), f"{label} left {holder} behind on tmpfs"
