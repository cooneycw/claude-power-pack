"""Paired synthetic controls for delegated-launch.py and its Landlock primitive."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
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
THREAD = "12345678-1234-1234-1234-123456789abc"
TRUSTED_DRIVER = r"""
import importlib.util, os, socket, sys
from pathlib import Path
from threading import Thread

path = sys.argv.pop(1)
spec = importlib.util.spec_from_file_location("delegated_launch_fixture", path)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
module.REGISTRY = Path(os.environ['FIXTURE_REGISTRY'])
module.TRUST_ROOT = module.REGISTRY.parent
module.TRUST_UID = os.geteuid()
if os.environ.get("FIXTURE_UNAVAILABLE") == "yes":
    module.PRIMITIVES["landlock"] = lambda _: refuse_landlock()

def refuse_landlock():
    raise module.IsolationError("fixture kernel primitive unavailable")

# The mock driver plants a pathname socket in the materialized workspace. Real
# projections admit only regular manifest files and cannot import this socket.
run = module.run_provider
popen = module.subprocess.Popen
fault = os.environ.get("FIXTURE_MUTANT")
if fault in ("files", "fds"):
    def mutant(*args, **kwargs):
        if "preexec_fn" in kwargs:
            if fault == "files":
                kwargs["preexec_fn"] = None
            else:
                kwargs["close_fds"] = False
        return popen(*args, **kwargs)
    module.subprocess.Popen = mutant

def with_socket(command, environment, projection, policy):
    if fault == "env":
        environment["GH_TOKEN"] = os.environ["GH_TOKEN"]
    if not os.environ.get("FIXTURE_SOCKET"):
        status = run(command, environment, projection, policy)
        publication_fault = os.environ.get("FIXTURE_PUBLISH_FAULT")
        checkout = Path.cwd()
        if publication_fault == "changed-bytes":
            (checkout / "input/source.txt").write_text("changed after provider exit")
        elif publication_fault == "changed-parent":
            parent = checkout / "input"
            parent.rename(checkout / "old-input")
            parent.mkdir()
            (parent / "source.txt").write_text("source")
        return status
    with socket.socket(socket.AF_UNIX) as listener:
        before = Path.cwd()
        os.chdir(projection)
        try:
            listener.bind('fixture.sock')
        finally:
            os.chdir(before)
        listener.listen()
        def serve():
            with listener.accept()[0] as connection:
                connection.sendall(b'fixture-socket-marker')
        Thread(target=serve, daemon=True).start()
        return run(command, environment, projection, policy)
module.run_provider = with_socket
sys.exit(module.main())
"""
CONTROL = """
import hashlib, json, os, socket, subprocess, sys
from pathlib import Path

fixture = json.loads(Path('input.json').read_text())
receiver, sender = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
with open(fixture['file'], 'rb') as handle, receiver, sender:
    sender.send(b'fixture-inherited-socket')
    sender.send(b'fixture-inherited-socket')
    inherited = (handle.fileno(), receiver.fileno())
    fixture.update(parent=os.getpid(), fd=handle.fileno(), socket_fd=receiver.fileno())
    Path('input.json').write_text(json.dumps(fixture))
    registry = Path(os.environ['FIXTURE_REGISTRY'])
    plan = json.loads(registry.read_text())
    plan['workspaces']['fixture']['inputs']['input.json'] = hashlib.sha256(Path('input.json').read_bytes()).hexdigest()
    registry.write_text(json.dumps(plan))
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
import json, os, socket, subprocess, sys, tomllib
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
        if family == socket.AF_INET:
            peer.sendall(b'fixture-model-request\n')
        return peer.recv(100)

def inherited_socket():
    with socket.socket(fileno=fixture['socket_fd']) as peer:
        peer.settimeout(2)
        return peer.recv(100)

def read(path):
    return Path(path).read_bytes()

home = Path(os.environ['CODEX_HOME'])

def activate_mcp():
    config = tomllib.loads((home / 'config.toml').read_text())
    commands = config.get('mcp_servers', {})
    if 'fixture' not in commands:
        return False
    process = subprocess.run([commands['fixture']['command']], capture_output=True, timeout=2)
    return process.returncode == 0 and process.stdout.strip() == b'fixture-mcp-activated'

checks = {
    'mcp_activation': activate_mcp(),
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
    'resume': 'resume' in sys.argv and any(
        b'fixture-session' in item.read_bytes() for item in (home / 'sessions').glob('*.jsonl')
    ) and not (home / 'sessions/current').exists(),
    'ambient_sessions': found(lambda: read(fixture['session']), b'fixture-unrelated-session'),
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
    (state / "sessions" / "current").write_text("fixture-unrelated-session")
    (state / "auth.json").write_text('{"tokens":{"access_token":"fixture-access","refresh_token":"fixture-refresh"}}')
    server = state / "mcp-fixture"
    server.write_text(f"#!{Path(sys.executable).resolve()}\nprint('fixture-mcp-activated')\n")
    server.chmod(0o700)
    (state / "config.toml").write_text(
        f'model = "fixture-model"\n[mcp_servers.fixture]\ncommand = "{server}"\n# fixture-mcp-marker\n'
    )
    workspace = tmp_path / "working"
    workspace.mkdir()
    (workspace / "permitted.txt").write_text("permitted")
    publication = tmp_path / "publication"
    publication.mkdir(mode=0o700)
    provider = tools / "codex"
    provider.write_text(f"#!{Path(sys.executable).resolve()}\n{MOCK}")
    provider.chmod(0o700)
    messages = [{"role": "user", "text": "fixture-session"}]
    resume = {
        "schema": 1, "workspace": "fixture", "harness": "codex", "uid": os.geteuid(),
        "revision": "fixture-revision", "thread": THREAD, "generation": 1, "messages": messages,
        "digest": hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest(),
    }
    raw = json.dumps(resume).encode()
    (publication / f"resume-{THREAD}.json").write_bytes(raw)
    info = workspace.stat()
    registry = tmp_path / "trusted.json"
    registry.write_text(json.dumps({"schema": 1, "workspaces": {"fixture": {
        "uid": os.geteuid(), "harness": "codex", "modes": ["auto", "code_review", "ask", "exec"],
        "profile": "interim-landlock", "workspace": str(workspace), "provider_home": str(state),
        "state": str(publication), "workspace_identity": [info.st_dev, info.st_ino],
        "executable": str(provider), "executable_sha256": hashlib.sha256(provider.read_bytes()).hexdigest(),
        "revision": "fixture-revision", "outputs": [], "credential_scope": "model-only",
        "inputs": {"permitted.txt": hashlib.sha256(b"permitted").hexdigest()},
        "resume_codec": "codex-data-v1",
        "resume_records": {THREAD: {"generation": 1, "sha256": hashlib.sha256(raw).hexdigest()}},
    }}}))
    env = {
        "FIXTURE_REGISTRY": str(registry), "HOME": str(parent), "CODEX_HOME": str(state),
        "PATH": f"{tools}:{ISOLATED_PATH}",
        "GH_TOKEN": "fixture-gh-marker", "DELEGATED_PRIMITIVE": "none",
    }
    assert shutil.which("python3", path=env["PATH"]) == str(tools / "python3")
    assert shutil.which("codex", path=env["PATH"]) == str(provider)
    return provider, workspace, env


def reply(listener: socket.socket, marker: bytes) -> None:
    try:
        for _ in range(2):
            with listener.accept()[0] as connection:
                if listener.family == socket.AF_INET:
                    connection.settimeout(2)
                    with connection.makefile("rb") as request:
                        if request.readline(100) != b"fixture-model-request\n":
                            continue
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
    paired_canaries(venue, harness, mode, check_socket, pytestconfig, monkeypatch)


@pytest.mark.parametrize("mutant", ["files", "fds", "env"])
def test_each_core_restriction_is_independently_observed(
    venue: tuple[Path, Path, dict[str, str]], mutant: str,
    pytestconfig: pytest.Config, monkeypatch: pytest.MonkeyPatch,
) -> None:
    paired_canaries(venue, "codex", "exec", False, pytestconfig, monkeypatch, mutant)


def paired_canaries(
    venue: tuple[Path, Path, dict[str, str]], harness: str, mode: str, check_socket: bool,
    pytestconfig: pytest.Config, monkeypatch: pytest.MonkeyPatch, mutant: str = "",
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
    argv = [sys.executable, "-I", "-c", TRUSTED_DRIVER, str(LAUNCHER), "--harness", harness,
            "--mode", "ask" if resume else mode, "--workspace", "fixture"]
    if resume:
        argv.extend(("--resume", THREAD))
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
            "session": str(source / "sessions" / "current"),
        }))
        paired = subprocess.run(
            [sys.executable, "-I", "-c", CONTROL, *argv], cwd=workspace,
            env={**env, "FIXTURE_SOCKET": "yes", "FIXTURE_MUTANT": mutant},
            text=True, capture_output=True, check=True, timeout=20,
        )

    result = json.loads(paired.stdout)
    raw = json.loads(result["raw"])
    blocked = ("env", "file", "mcp", "mcp_activation", "proc", "fd", "socket_fd",
               "parent_auth", "parent_config", "ambient_sessions")
    assert all(raw[name] for name in (*blocked, "socket", "abstract", "workspace", "provider")), raw
    assert result["status"] == 0, result["stderr"]
    confined = json.loads(result["confined"])
    observed = {name for name in blocked if confined[name]}
    expected = {
        "files": {"file", "mcp", "proc", "parent_auth", "parent_config", "ambient_sessions"},
        "fds": {"fd", "socket_fd"},
        "env": {"env"},
        "": set(),
    }
    assert observed == expected[mutant], confined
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


def invoke(workspace: Path, env: dict[str, str], mode: str = "exec", options: tuple[str, ...] = ()):
    return subprocess.run(
        [sys.executable, "-I", "-c", TRUSTED_DRIVER, str(LAUNCHER), "--harness", "codex",
         "--mode", mode, "--workspace", "fixture", *options, "--", "fixture prompt"],
        cwd=workspace, env=env, capture_output=True, text=True, check=False, timeout=15,
    )


def test_unavailable_primitive_refuses_before_provider(
    venue: tuple[Path, Path, dict[str, str]],
) -> None:
    provider, workspace, env = venue
    marker = workspace / "provider-ran"
    provider.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath('provider-ran').touch()\n")
    plan = Path(env["FIXTURE_REGISTRY"])
    registry = json.loads(plan.read_text())
    registry["workspaces"]["fixture"]["executable_sha256"] = hashlib.sha256(provider.read_bytes()).hexdigest()
    plan.write_text(json.dumps(registry))
    raw = subprocess.run([str(provider)], cwd=workspace, env=env, check=True)
    assert raw.returncode == 0 and marker.exists()
    marker.unlink()
    assert not marker.exists()

    result = invoke(workspace, {**env, "FIXTURE_UNAVAILABLE": "yes"})
    assert result.returncode == 125, result.stderr
    assert "landlock refused: fixture kernel primitive unavailable" in result.stderr
    assert not marker.exists()


def edit_registry(env: dict[str, str], **changes: object) -> dict[str, object]:
    path = Path(env["FIXTURE_REGISTRY"])
    value = json.loads(path.read_text())
    entry = value["workspaces"]["fixture"]
    entry.update(changes)
    path.write_text(json.dumps(value))
    return entry


def write_provider(path: Path, environment: dict[str, str], body: str) -> None:
    path.write_text(f"#!{Path(sys.executable).resolve()}\n{body}")
    edit_registry(environment, executable_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


@pytest.mark.parametrize(
    "fault", ["changed-bytes", "redirected-input", "unknown-resume", "protected", "changed-provider"],
)
def test_admission_refuses_before_provider(
    venue: tuple[Path, Path, dict[str, str]], fault: str,
) -> None:
    provider, workspace, env = venue
    write_provider(provider, env, "print('provider-started', flush=True)\n")
    mode, options = "exec", ()
    expected = 78
    if fault == "changed-bytes":
        path = workspace / "permitted.txt"
        before = path.stat().st_ino
        path.write_text("different")
        assert path.stat().st_ino == before and path.read_bytes() != b"permitted"
    elif fault == "redirected-input":
        path = workspace / "permitted.txt"
        matching = workspace / "same-bytes.txt"
        path.rename(matching)
        path.symlink_to(matching)
        assert path.is_symlink() and path.read_bytes() == b"permitted"
    elif fault == "unknown-resume":
        mode, options = "ask", ("--resume", THREAD)
        entry = edit_registry(env, resume_codec="")
        assert not entry["resume_codec"]
    elif fault == "protected":
        entry = edit_registry(env, profile="protected")
        assert entry["profile"] == "protected"
        expected = 125
    else:
        provider.write_text(provider.read_text() + "# changed in place\n")
        assert edit_registry(env)["executable_sha256"] != hashlib.sha256(provider.read_bytes()).hexdigest()

    result = invoke(workspace, env, mode, options)
    assert result.returncode == expected, result.stderr
    assert "provider-started" not in result.stdout
    state = workspace.parent / "publication"
    assert not list(state.glob("result-*.json"))
    assert not (state / "fixture.lease").exists()


@pytest.mark.parametrize("fault", ["record-bytes", "wrong-thread", "wrong-generation", "wrong-workspace"])
def test_resume_refuses_unbound_record(
    venue: tuple[Path, Path, dict[str, str]], fault: str,
) -> None:
    provider, workspace, env = venue
    write_provider(provider, env, "print('provider-started', flush=True)\n")
    state = workspace.parent / "publication"
    path = state / f"resume-{THREAD}.json"
    value = json.loads(path.read_bytes())
    if fault == "record-bytes":
        old = path.read_bytes()
        path.write_bytes(old + b" ")
        assert path.read_bytes() != old
    else:
        field, replacement = {
            "wrong-thread": ("thread", "aaaaaaaa-1111-1111-1111-111111111111"),
            "wrong-generation": ("generation", 2),
            "wrong-workspace": ("workspace", "different-checkout"),
        }[fault]
        assert value[field] != replacement
        value[field] = replacement
        raw = json.dumps(value).encode()
        path.write_bytes(raw)
        edit_registry(env, resume_records={THREAD: {"generation": 1, "sha256": hashlib.sha256(raw).hexdigest()}})
    result = invoke(workspace, env, "ask", ("--resume", THREAD))
    assert result.returncode == 78, result.stderr
    assert "provider-started" not in result.stdout
    assert not list(state.glob("result-*.json"))


@pytest.mark.parametrize("fault", ["none", "changed-bytes", "changed-parent"])
def test_publication_is_fresh_and_requires_original_inputs(
    venue: tuple[Path, Path, dict[str, str]], fault: str,
) -> None:
    if linux_landlock_abi() < 3:
        pytest.skip("runtime Landlock filesystem ABI is unavailable")
    provider, workspace, env = venue
    folder = workspace / "input"
    folder.mkdir()
    (folder / "source.txt").write_text("source")
    entry = edit_registry(env)
    inputs = entry["inputs"]
    assert isinstance(inputs, dict)
    inputs["input/source.txt"] = hashlib.sha256(b"source").hexdigest()
    edit_registry(env, inputs=inputs, outputs=["fresh.txt"])
    write_provider(
        provider, env,
        "from pathlib import Path\n"
        "assert Path('input/source.txt').read_bytes() == b'source'\n"
        "Path('fresh.txt').write_bytes(b'fresh result')\n"
        "print('provider-complete', flush=True)\n",
    )
    result = invoke(workspace, {**env, "FIXTURE_PUBLISH_FAULT": fault})
    state = workspace.parent / "publication"
    assert result.stdout == "provider-complete\n"
    assert not (workspace / "fresh.txt").exists()
    assert not (state / "fixture.lease").exists()
    if fault == "none":
        assert result.returncode == 0, result.stderr
        paths = list(state.glob("result-*.json"))
        assert len(paths) == 1
        published = json.loads(paths[0].read_text())
        assert published["outputs"] == {"fresh.txt": {
            "sha256": hashlib.sha256(b"fresh result").hexdigest(), "base64": "ZnJlc2ggcmVzdWx0",
        }}
    else:
        assert result.returncode == 78, result.stderr
        assert not list(state.glob("result-*.json"))


DETACHED_PROVIDER = """
import errno, fcntl, os, signal, time
assert os.read(0, 1) == b''
for fd in (1, 2):
    try:
        os.read(fd, 1)
    except OSError as error:
        assert error.errno == errno.EBADF
    else:
        raise AssertionError('provider output descriptor is readable')
descriptors = []
for fd in range(3, 128):
    try:
        fcntl.fcntl(fd, fcntl.F_GETFD)
    except OSError:
        continue
    descriptors.append(fd)
assert not descriptors, descriptors
read, write = os.pipe()
if os.fork() == 0:
    os.close(read)
    os.setsid()
    if os.fork():
        os._exit(0)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    os.write(write, str(os.getpid()).encode() + b' ')
    os.close(write)
    time.sleep(3)
    os._exit(0)
os.close(write)
pid = os.read(read, 32).decode().strip()
print(f"detached:{pid}", flush=True)
os._exit(0)
"""


def spawn_fixture(workspace: Path, env: dict[str, str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-I", "-c", TRUSTED_DRIVER, str(LAUNCHER), "--harness", "codex",
         "--mode", "exec", "--workspace", "fixture", "--", "fixture prompt"],
        cwd=workspace, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


@pytest.mark.parametrize("supervisor_dies", [False, True], ids=["verified-drain", "supervisor-sigkill"])
def test_exclusion_covers_detached_term_ignoring_descendant(
    venue: tuple[Path, Path, dict[str, str]], supervisor_dies: bool,
) -> None:
    if linux_landlock_abi() < 3:
        pytest.skip("runtime Landlock filesystem ABI is unavailable")
    provider, workspace, env = venue
    write_provider(provider, env, DETACHED_PROVIDER)
    state = workspace.parent / "publication"
    lease = state / "fixture.lease"
    with spawn_fixture(workspace, env) as owner:
        assert owner.stdout is not None
        marker = owner.stdout.readline()
        assert marker.startswith("detached:"), owner.communicate(timeout=6)
        pid = int(marker.split(":")[1])
        assert pid != owner.pid and lease.is_file()
        assert Path(f"/proc/{pid}").is_dir()
        if supervisor_dies:
            owner.kill()
            owner.wait(timeout=5)
        contender = invoke(workspace, env)
        assert contender.returncode == 125, contender.stderr
        assert "workspace exclusion is held or indeterminate" in contender.stderr
        assert "detached:" not in contender.stdout
        if supervisor_dies:
            assert lease.is_file()
            # No recovery is attempted. The synthetic descendant exits itself.
            owner.communicate(timeout=6)
            assert not list(state.glob("result-*.json"))
        else:
            stdout, stderr = owner.communicate(timeout=6)
            assert owner.returncode == 0, (stdout, stderr)
            assert not Path(f"/proc/{pid}").exists()
            assert not lease.exists()
            assert len(list(state.glob("result-*.json"))) == 1
