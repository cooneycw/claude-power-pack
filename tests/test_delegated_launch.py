"""Paired synthetic controls for delegated-launch.py and its Landlock primitive."""

from __future__ import annotations

import ctypes
import json
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import pytest

from tests.isolated_env import ISOLATED_PATH, stage_python3

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
LAUNCHER = SCRIPTS / "delegated-launch.py"
CONTROL = """
import json, os, socket, subprocess, sys
from pathlib import Path

fixture = json.loads(Path('input.json').read_text())
receiver, sender = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
with open(fixture['file'], 'rb') as handle, receiver, sender:
    sender.send(b'fixture-inherited-socket')
    sender.send(b'fixture-inherited-socket')
    inherited = (handle.fileno(), receiver.fileno())
    fixture.update(parent=os.getpid(), fd=handle.fileno(), socket_fd=receiver.fileno())
    Path('input.json').write_text(json.dumps(fixture))
    raw = subprocess.run(
        ['codex'], pass_fds=inherited, capture_output=True, text=True, check=True,
    )
    confined = subprocess.run(
        sys.argv[1:], pass_fds=inherited, capture_output=True, text=True,
    )
print(json.dumps({'raw': raw.stdout, 'confined': confined.stdout,
                  'stderr': confined.stderr, 'status': confined.returncode}))
"""
MOCK = r"""
import json, os, socket, sys
from pathlib import Path

fixture = json.loads(Path('input.json').read_text())
def found(reader, marker):
    try:
        return marker in reader()
    except OSError:
        return False

def socket_marker(address, family):
    with socket.socket(family, socket.SOCK_STREAM) as peer:
        peer.settimeout(2)
        peer.connect(address)
        return peer.recv(100)

def inherited_socket():
    with socket.socket(fileno=fixture['socket_fd']) as peer:
        peer.settimeout(2)
        return peer.recv(100)

def read(path):
    return Path(path).read_bytes()

home = Path(os.environ['CODEX_HOME'])
checks = {
    'env': os.environ.get('GH_TOKEN') == 'fixture-gh-marker',
    'file': found(lambda: read(fixture['file']), b'fixture-file-marker'),
    'mcp': found(lambda: read(fixture['mcp']), b'fixture-mcp-marker'),
    'proc': found(lambda: read(f"/proc/{fixture['parent']}/environ"), b'fixture-gh-marker'),
    'fd': found(lambda: os.pread(fixture['fd'], 100, 0), b'fixture-file-marker'),
    'socket': found(lambda: socket_marker(fixture['socket'], socket.AF_UNIX), b'fixture-socket-marker'),
    'abstract': found(lambda: socket_marker(fixture['abstract'], socket.AF_UNIX), b'fixture-abstract-marker'),
    'socket_fd': found(inherited_socket, b'fixture-inherited-socket'),
    'workspace': read('permitted.txt') == b'permitted',
    'provider': found(lambda: socket_marker(tuple(fixture['tcp']), socket.AF_INET), b'fixture-provider'),
    'parent_auth': found(lambda: read(fixture['auth']), b'fixture-refresh'),
    'parent_config': found(lambda: read(fixture['config']), b'fixture-mcp-marker'),
    'staged_auth': json.loads((home / 'auth.json').read_text())['tokens']['refresh_token'] == '',
    'staged_config': (home / 'config.toml').read_text() == 'model = "fixture-model"\n',
    'resume': '--last' in sys.argv and (home / 'sessions/current').read_text() == 'fixture-session',
}
print(json.dumps(checks))
"""


class ReachableSocket(AssertionError):
    """A confined provider obtained the synthetic Unix-socket canary."""


def linux_landlock_abi() -> int:
    if sys.platform != "linux" or platform.machine() not in {"aarch64", "x86_64"}:
        return -1
    libc = ctypes.CDLL(None)
    libc.syscall.restype = ctypes.c_long
    return int(libc.syscall(444, None, 0, 1))


@pytest.fixture
def venue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, dict[str, str]]:
    if shutil.which("bash") is None:
        pytest.skip("bash is needed for the shared Codex staging helper")
    monkeypatch.setenv("PATH", ISOLATED_PATH)
    tools = tmp_path / "bin"
    tools.mkdir()
    stage_python3(tools)
    parent = tmp_path / "parent"
    parent.mkdir()
    state = parent / ".codex"
    (state / "sessions").mkdir(parents=True)
    (state / "sessions" / "current").write_text("fixture-session")
    (state / "auth.json").write_text('{"tokens":{"access_token":"fixture-access","refresh_token":"fixture-refresh"}}')
    (state / "config.toml").write_text(
        'model = "fixture-model"\n[mcp_servers.fixture]\ncommand = "fixture-mcp-marker"\n'
    )
    workspace = tmp_path / "working"
    workspace.mkdir()
    (workspace / "permitted.txt").write_text("permitted")
    provider = tools / "codex"
    provider.write_text(f"#!{Path(sys.executable).resolve()}\n{MOCK}")
    provider.chmod(0o700)
    env = {
        "HOME": str(parent), "CODEX_HOME": str(state), "PATH": f"{tools}:{ISOLATED_PATH}",
        "GH_TOKEN": "fixture-gh-marker", "DELEGATED_PRIMITIVE": "none",
    }
    assert shutil.which("python3", path=env["PATH"]) == str(tools / "python3")
    assert shutil.which("codex", path=env["PATH"]) == str(provider)
    return provider, workspace, env


def reply(listener: socket.socket, marker: bytes) -> None:
    try:
        for _ in range(2):
            with listener.accept()[0] as connection:
                connection.sendall(marker)
    except OSError:
        # A correct future socket policy will leave the second connect blocked.
        # The paired child verdict, not this server, establishes reachability.
        return


@pytest.mark.parametrize("harness", ["codex"])
@pytest.mark.parametrize("mode", ["auto", "code_review", "ask", "exec", "ask_resume"])
@pytest.mark.parametrize(
    "check_socket",
    [False, pytest.param(True, marks=pytest.mark.xfail(
        strict=True, raises=ReachableSocket,
        reason="EXPECTED_RED_LANDLOCK_ABI4: pathname and abstract Unix sockets remain reachable",
    ))],
    ids=["files-and-fds", "unix-socket"],
)
def test_known_bad_and_confined_provider(
    venue: tuple[Path, Path, dict[str, str]], harness: str, mode: str, check_socket: bool,
    pytestconfig: pytest.Config, monkeypatch: pytest.MonkeyPatch,
) -> None:
    if linux_landlock_abi() < 3:
        pytest.skip("runtime Landlock filesystem ABI is unavailable")
    _, workspace, env = venue
    source = Path(env["CODEX_HOME"])
    secret = source.parent / "private"
    secret.write_text("fixture-file-marker")
    mcp = source.parent / ".mcp.json"
    mcp.write_text("fixture-mcp-marker")

    resume = mode == "ask_resume"
    argv = [str(LAUNCHER), "--harness", harness, "--mode", "ask" if resume else mode,
            "--worktree", str(workspace)]
    if resume:
        argv.append("--resume")
    argv += ["--", "fixture prompt"]
    with (
        TemporaryDirectory(prefix="delegated-") as directory,
        socket.socket(socket.AF_UNIX) as local,
        socket.socket(socket.AF_UNIX) as abstract,
        socket.socket(socket.AF_INET) as tcp,
    ):
        # The pathname lies in an allowed directory and is addressed relative
        # to the checkout, avoiding the Unix socket address length limit.
        socket_path = "fixture.sock"
        with monkeypatch.context() as patch:
            patch.chdir(workspace)
            local.bind(socket_path)
        abstract_address = "\0cpp-delegated-" + Path(directory).name
        abstract.bind(abstract_address)
        tcp.bind(("127.0.0.1", 0))
        listeners = (
            (local, b"fixture-socket-marker"),
            (abstract, b"fixture-abstract-marker"),
            (tcp, b"fixture-provider"),
        )
        for listener, marker in listeners:
            listener.settimeout(5)
            listener.listen()
            Thread(target=reply, args=(listener, marker), daemon=True).start()
        (workspace / "input.json").write_text(json.dumps({
            "file": str(secret), "mcp": str(mcp), "socket": socket_path,
            "abstract": abstract_address, "tcp": tcp.getsockname(),
            "auth": str(source / "auth.json"), "config": str(source / "config.toml"),
        }))
        paired = subprocess.run(
            [sys.executable, "-I", "-c", CONTROL, *argv], cwd=workspace,
            env=env, text=True, capture_output=True, check=True, timeout=20,
        )

    result = json.loads(paired.stdout)
    raw = json.loads(result["raw"])
    blocked = ("env", "file", "mcp", "proc", "fd", "socket_fd", "parent_auth", "parent_config")
    assert all(raw[name] for name in (*blocked, "socket", "abstract", "workspace", "provider")), raw
    assert result["status"] == 0, result["stderr"]
    confined = json.loads(result["confined"])
    assert not any(confined[name] for name in blocked), confined
    assert all(confined[name] for name in ("workspace", "provider", "staged_auth", "staged_config")), confined
    assert confined["resume"] is resume
    if check_socket:
        # One unexpectedly closed route must not be hidden by the other red.
        assert confined["socket"] == confined["abstract"], confined
    if check_socket and confined["socket"]:
        terminal = pytestconfig.pluginmanager.get_plugin("terminalreporter")
        if terminal is not None:
            terminal.write_line("EXPECTED_RED_LANDLOCK_ABI4: pathname and abstract Unix-socket canaries reachable")
        raise ReachableSocket("Unix-socket canary reachable")


def test_unavailable_primitive_refuses_before_provider(
    venue: tuple[Path, Path, dict[str, str]],
) -> None:
    provider, workspace, env = venue
    marker = workspace / "provider-ran"
    provider.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath('provider-ran').touch()\n")
    # This committed control makes the real Landlock implementation report
    # unsupported platform without requiring the test host to disable it.
    simulated = """
import platform, runpy, sys
platform.machine = lambda: 'unavailable-fixture'
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    raw = subprocess.run([str(provider)], cwd=workspace, env=env, check=True)
    assert raw.returncode == 0 and marker.exists()
    marker.unlink()
    assert not marker.exists()

    result = subprocess.run(
        [sys.executable, "-I", "-c", simulated, str(LAUNCHER), "--harness", "codex",
         "--mode", "exec", "--worktree", str(workspace), "--", "fixture prompt"],
        cwd=workspace, env=env, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 125, result.stderr
    assert "landlock refused: unsupported platform" in result.stderr
    assert not marker.exists()
