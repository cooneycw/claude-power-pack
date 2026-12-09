"""Paired synthetic controls for delegated-launch.py and its Landlock primitive."""

from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import os
import platform
import runpy
import shutil
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread

import pytest

from tests.isolated_env import ISOLATED_PATH, stage_python3

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
LAUNCHER = SCRIPTS / "delegated-launch.py"
THREAD = "12345678-1234-1234-1234-123456789abc"
TRUSTED_DRIVER = r"""
import dataclasses, importlib.util, json, os, runpy, socket, subprocess, sys
from pathlib import Path
from threading import Event, Thread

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
def replace_projection(projection, fault):
    path = projection.path
    original = path / "permitted.txt"
    assert original.read_bytes() == b"permitted"
    if fault == "directory":
        prior = path.with_name("renamed-projection")
        path.rename(prior)
        path.mkdir(mode=0o700)
        (path / original.name).write_bytes(b"permitted")
        (path / "foreign-owner-marker").write_bytes(b"leave this substitute alone")
        assert path.stat().st_ino != prior.stat().st_ino
        assert (path / original.name).read_bytes() == (prior / original.name).read_bytes()
    elif fault == "bytes":
        original_info = original.stat()
        original.write_bytes(b"different")
        updated = original.stat()
        assert (updated.st_ino, updated.st_size) == (original_info.st_ino, original_info.st_size)
        assert original.read_bytes() == b"different"
    elif fault == "extra":
        foreign = path / "AGENTS.md"
        foreign.write_text("synthetic injected instructions")
        assert foreign.read_text() == "synthetic injected instructions"
    else:
        raise AssertionError("unknown projection negative fixture")

adapter = module.ADAPTERS["codex"]
stage = adapter.stage_state
def staged(plan, projection):
    if os.environ.get("FIXTURE_SWAP_SOURCE") == "yes":
        source = plan.source / "auth.json"
        old = source.read_bytes()
        source.write_bytes(old + b" ")
        assert module.digest(old) == plan.credential.source_sha256
        assert module.digest(source.read_bytes()) != plan.credential.source_sha256
    if os.environ.get("FIXTURE_REPLACE_SOURCE") == "yes":
        source = plan.source / "auth.json"
        prior = source.with_name("previous-auth.json")
        source.rename(prior)
        source.write_bytes(prior.read_bytes())
        source.chmod(0o600)
        assert source.stat().st_ino != prior.stat().st_ino
        assert module.digest(source.read_bytes()) == plan.credential.source_sha256
    private, config, digest = stage(plan, projection)
    if projection_fault := os.environ.get("FIXTURE_PROJECTION_PRE_SPAWN"):
        replace_projection(projection, projection_fault)
    if os.environ.get("FIXTURE_TAMPER_STAGE") == "yes":
        copied = private / "codex" / "auth.json"
        old = copied.read_bytes()
        assert module.digest(old) == digest
        copied.chmod(0o600)
        copied.write_bytes(old + b" ")
        copied.chmod(0o400)
        assert module.digest(copied.read_bytes()) != digest
    if os.environ.get("FIXTURE_SWAP_STATE_BEFORE_SPAWN") == "yes":
        previous = plan.state.with_name("old-publication")
        plan.state.rename(previous)
        plan.state.mkdir(mode=0o700)
        assert plan.state.stat().st_ino != previous.stat().st_ino
    return private, config, digest
module.ADAPTERS["codex"] = dataclasses.replace(adapter, stage_state=staged)

run = module.run_provider
popen = module.subprocess.Popen
fault = os.environ.get("FIXTURE_MUTANT")
if fault in ("files", "fds"):
    def mutant(*args, **kwargs):
        if kwargs.get("start_new_session"):
            if fault == "files":
                kwargs["preexec_fn"] = None
            else:
                kwargs["close_fds"] = False
        return popen(*args, **kwargs)
    module.subprocess.Popen = mutant

def with_socket(command, environment, projection, policy):
    if peer := os.environ.get("FIXTURE_SIGNAL_PEER"):
        targets = [os.getpid(), os.getppid(), int(peer)]
        assert len(set(targets)) == 3
        grants = {"FIXTURE_SIGNAL_TARGETS": json.dumps(targets)}
        raw = subprocess.run(
            command, env={**os.environ, **grants}, check=True, capture_output=True, text=True, timeout=5,
        )
        print("raw-signals:" + raw.stdout.strip(), flush=True)
        if fixture := os.environ.get("FIXTURE_SIGNAL_FILTER"):
            probe = runpy.run_path(fixture)
            ancestors = probe["ancestor_chain"](os.getpid())
            landlock = module.PRIMITIVES["landlock"]
            def filtered(current):
                landlock(current)
                probe["install"](ancestors)
            module.PRIMITIVES["landlock"] = filtered
        return run(command, {**environment, **grants}, projection, policy)
    if fault == "env":
        environment["GH_TOKEN"] = os.environ["GH_TOKEN"]
    if not os.environ.get("FIXTURE_SOCKET"):
        status = run(command, environment, projection, policy)
        if projection_fault := os.environ.get("FIXTURE_PROJECTION_POST_SPAWN"):
            assert status == 0
            replace_projection(projection, projection_fault)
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
        os.fchdir(projection.fd)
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


def fixture_token(audience: str, **extra: str) -> str:
    # The adapter checks schema and provenance, not a fabricated signature.
    def encode(value: dict[str, str]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    claims = {"iss": "https://auth.openai.com", "aud": audience, **extra}
    return f'{encode({"alg": "RS256"})}.{encode(claims)}.c2ln'


def fixture_login() -> dict[str, object]:
    return {
        "auth_mode": "chatgpt",
        "OPENAI_API_KEY": None,
        "tokens": {
            "access_token": fixture_token("https://api.openai.com/v1"),
            "id_token": fixture_token("app_EMoamEEZ73f0CkXaXp7hrann"),
            "refresh_token": "rt_fixture-refresh",
        },
    }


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
    state.mkdir(mode=0o700, parents=True)
    (state / "sessions").mkdir()
    (state / "sessions" / "current").write_text("fixture-unrelated-session")
    auth = state / "auth.json"
    auth.write_text(json.dumps(fixture_login()))
    auth.chmod(0o600)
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
    state_info = publication.stat()
    registry = tmp_path / "trusted.json"
    registry.write_text(json.dumps({"schema": 1, "workspaces": {"fixture": {
        "uid": os.geteuid(), "harness": "codex", "modes": ["auto", "code_review", "ask", "exec"],
        "profile": "interim-landlock-synthetic", "workspace": str(workspace), "provider_home": str(state),
        "state": str(publication), "workspace_identity": [info.st_dev, info.st_ino],
        "state_identity": [state_info.st_dev, state_info.st_ino],
        "executable": str(provider), "executable_sha256": hashlib.sha256(provider.read_bytes()).hexdigest(),
        "revision": "fixture-revision", "outputs": [], "credential_scope": "model-only",
        "credential_uid": os.geteuid(), "credential_sha256": hashlib.sha256(auth.read_bytes()).hexdigest(),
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
    if fault == "protected":
        assert "only credential-free synthetic tests" in result.stderr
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


@pytest.mark.parametrize(
    "fault", ["forge-bearer", "jwt-claim-bearer", "non-provider-key", "extra-key", "non-object",
              "provider-shaped-live", "duplicate-key", "source-swap", "same-bytes-replacement",
              "staged-swap", "symlink"],
)
def test_credential_refuses_before_provider(
    venue: tuple[Path, Path, dict[str, str]], fault: str,
) -> None:
    provider, workspace, env = venue
    write_provider(provider, env, "print('credential-provider-started', flush=True)\n")
    path = Path(env["CODEX_HOME"]) / "auth.json"
    known_good = path.read_bytes()
    expected = hashlib.sha256(known_good).hexdigest()
    changed = fixture_login()
    tokens = changed["tokens"]
    assert isinstance(tokens, dict)
    if fault == "source-swap":
        env = {**env, "FIXTURE_SWAP_SOURCE": "yes"}
    elif fault == "same-bytes-replacement":
        env = {**env, "FIXTURE_REPLACE_SOURCE": "yes"}
    elif fault == "staged-swap":
        env = {**env, "FIXTURE_TAMPER_STAGE": "yes"}
    elif fault == "symlink":
        target = path.with_name("also-auth.json")
        path.rename(target)
        path.symlink_to(target)
        assert path.is_symlink() and path.read_bytes() == known_good
    else:
        if fault == "forge-bearer":
            tokens["access_token"] = "ghp_" + "fixture" * 6
        elif fault == "jwt-claim-bearer":
            tokens["access_token"] = fixture_token("https://api.openai.com/v1", unrelated="ghp_" + "fixture" * 6)
        elif fault == "non-provider-key":
            changed = {"auth_mode": "apikey", "OPENAI_API_KEY": "sk-or-v1-" + "fixture" * 6}
        elif fault == "provider-shaped-live":
            changed = {"auth_mode": "apikey", "OPENAI_API_KEY": "sk-" + "Z" * 32}
        elif fault == "extra-key":
            changed["another_service_token"] = "fixture-other-authority"
        if fault == "non-object":
            payload = b"[]"
        elif fault == "duplicate-key":
            payload = known_good[:-1] + b', "auth_mode":"chatgpt"}'
        else:
            payload = json.dumps(changed).encode()
        assert payload != known_good
        path.write_bytes(payload)
        expected = hashlib.sha256(payload).hexdigest()
    installed = edit_registry(env, credential_sha256=expected)
    assert installed["credential_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()

    result = invoke(workspace, env)
    assert result.returncode == 78, result.stderr
    assert "credential-provider-started" not in result.stdout
    assert not list((workspace.parent / "publication").glob("result-*.json"))


@pytest.mark.parametrize("credential_mode", ["chatgpt", "apikey"])
def test_receipt_binds_exact_input_and_serialized_credential(
    venue: tuple[Path, Path, dict[str, str]], credential_mode: str,
) -> None:
    if linux_landlock_abi() < 3:
        pytest.skip("runtime Landlock filesystem ABI is unavailable")
    provider, workspace, env = venue
    write_provider(
        provider, env, "import hashlib, os\nfrom pathlib import Path\n"
        "print(hashlib.sha256((Path(os.environ['CODEX_HOME']) / 'auth.json').read_bytes()).hexdigest())\n",
    )
    path = Path(env["CODEX_HOME"]) / "auth.json"
    if credential_mode == "apikey":
        path.write_text(json.dumps({"auth_mode": "apikey", "OPENAI_API_KEY": "sk-proj-" + "x" * 32}))
    sha_source = hashlib.sha256(path.read_bytes()).hexdigest()
    edit_registry(env, credential_sha256=sha_source)
    result = invoke(workspace, env)
    assert result.returncode == 0, result.stderr
    receipt, = (workspace.parent / "publication").glob("result-*.json")
    observed = json.loads(receipt.read_text())["credential"]
    assert observed == {"source_sha256": sha_source, "serialized_sha256": result.stdout.strip()}
    assert observed["source_sha256"] != observed["serialized_sha256"]


SIGNAL_PROBE = """
import ctypes, json, os, platform

libc = ctypes.CDLL(None, use_errno=True)
libc.syscall.restype = ctypes.c_long
tgkill, pidfd_open, pidfd_signal = (234, 434, 424) if platform.machine() == "x86_64" else (131, 434, 424)

def signal_zero(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        direct = False
    else:
        direct = True
    thread = libc.syscall(tgkill, pid, pid, 0) == 0
    descriptor = libc.syscall(pidfd_open, pid, 0)
    pidfd = False
    if descriptor >= 0:
        try:
            pidfd = libc.syscall(pidfd_signal, descriptor, 0, 0, 0) == 0
        finally:
            os.close(descriptor)
    return [direct, thread, pidfd]

print(json.dumps([signal_zero(pid) for pid in json.loads(os.environ['FIXTURE_SIGNAL_TARGETS'])]), flush=True)
"""


class ReachableSignal(AssertionError):
    """Signal-zero permissions included all three synthetic targets."""


@pytest.mark.xfail(
    strict=True, raises=ReachableSignal,
    reason="EXPECTED_RED_LANDLOCK_ABI4: same-UID signalling remains possible",
)
@pytest.mark.parametrize(
    "filtered", [False, pytest.param(True, marks=pytest.mark.skipif(
        sys.platform != "linux" or platform.machine() != "x86_64", reason="seccomp fixture pins x86_64 Linux",
    ))], ids=["landlock", "landlock-plus-seccomp"],
)
def test_same_uid_signal_permission_canary(
    venue: tuple[Path, Path, dict[str, str]], pytestconfig: pytest.Config, filtered: bool,
) -> None:
    provider, workspace, env = venue
    write_provider(provider, env, SIGNAL_PROBE)
    if filtered:
        env = {**env, "FIXTURE_SIGNAL_FILTER": str(Path(__file__).parent / "fixtures" / "delegated_signal_seccomp.py")}
    with subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(10)"]) as sleeper:
        try:
            assert sleeper.poll() is None
            result = invoke(workspace, {**env, "FIXTURE_SIGNAL_PEER": str(sleeper.pid)})
            assert sleeper.poll() is None
        finally:
            sleeper.terminate()
    assert result.returncode == 0, result.stderr
    raw, confined = result.stdout.splitlines()
    assert raw.startswith("raw-signals:")
    assert json.loads(raw.removeprefix("raw-signals:")) == [[True] * 3] * 3
    observed = json.loads(confined)
    assert len(observed) == 3 and all(len(row) == 3 for row in observed)
    residual = [[False] * 3, [False] * 3, [True, True, False]] if filtered else [[True] * 3] * 3
    if observed == residual:
        terminal = pytestconfig.pluginmanager.get_plugin("terminalreporter")
        if terminal is not None:
            terminal.write_line("EXPECTED_RED_LANDLOCK_ABI4: same-UID signal-zero canary reachable")
        raise ReachableSignal("a same-UID target remains signal-addressable")
    assert observed == [[False] * 3] * 3, observed


@pytest.mark.parametrize("before_spawn", [False, True], ids=["two-supervisors", "post-stage-pre-spawn"])
def test_state_anchor_rejects_replaced_reservation_directory(
    venue: tuple[Path, Path, dict[str, str]], before_spawn: bool,
) -> None:
    if linux_landlock_abi() < 3:
        pytest.skip("runtime Landlock filesystem ABI is unavailable")
    provider, workspace, env = venue
    state = workspace.parent / "publication"
    renamed = state.with_name("old-publication")
    write_provider(
        provider, env, "import time\nprint('anchor-provider-started', flush=True)\ntime.sleep(1.5)\n",
    )
    if before_spawn:
        result = invoke(workspace, {**env, "FIXTURE_SWAP_STATE_BEFORE_SPAWN": "yes"})
        assert result.returncode == 78 and "anchor-provider-started" not in result.stdout
    else:
        with spawn_fixture(workspace, env) as primary:
            assert primary.stdout is not None
            first = primary.stdout.readline()
            assert first == "anchor-provider-started\n", primary.communicate(timeout=5)
            assert (state / "fixture.lease").is_file()
            state.rename(renamed)
            state.mkdir(mode=0o700)
            assert state.stat().st_ino != renamed.stat().st_ino
            assert (renamed / "fixture.lease").is_file() and not (state / "fixture.lease").exists()
            second = invoke(workspace, env)
            assert second.returncode == 78 and "anchor-provider-started" not in second.stdout
            stdout, stderr = primary.communicate(timeout=5)
            assert primary.returncode == 78 and "anchor-provider-started" not in stdout, stderr
    assert state.is_dir() and renamed.is_dir()
    assert not any(state.iterdir())
    assert not list(renamed.glob("result-*.json"))
    assert not (renamed / "fixture.lease").exists()


@pytest.mark.parametrize(
    ("phase", "fault"),
    [("pre-spawn", "directory"), ("pre-spawn", "bytes"), ("pre-spawn", "extra"),
     ("post-spawn", "directory"), ("post-spawn", "bytes")],
)
def test_projection_refuses_substitution_or_modified_input(
    venue: tuple[Path, Path, dict[str, str]], phase: str, fault: str,
) -> None:
    if linux_landlock_abi() < 3:
        pytest.skip("runtime Landlock filesystem ABI is unavailable")
    provider, workspace, env = venue
    write_provider(
        provider, env,
        "from pathlib import Path\n"
        "print('projection-provider-started', flush=True)\n"
        "assert Path('permitted.txt').read_bytes() == b'permitted'\n"
        "Path('fresh.txt').write_bytes(b'valid provider output')\n",
    )
    edit_registry(env, outputs=["fresh.txt"])
    state = workspace.parent / "publication"
    state_before = state.stat()
    key = "FIXTURE_PROJECTION_PRE_SPAWN" if phase == "pre-spawn" else "FIXTURE_PROJECTION_POST_SPAWN"
    result = invoke(workspace, {**env, key: fault})
    assert result.returncode == 78, result.stderr
    assert ("projection-provider-started" in result.stdout) is (phase == "post-spawn")
    assert state.stat().st_ino == state_before.st_ino
    assert (workspace / "permitted.txt").read_bytes() == b"permitted"
    assert not list(state.glob("result-*.json"))
    assert not (state / "fixture.lease").exists()
    if fault == "directory":
        substitute, = state.glob("input-*")
        assert (substitute / "foreign-owner-marker").read_bytes() == b"leave this substitute alone"
        assert not list((state / "renamed-projection").iterdir())


@pytest.mark.parametrize("filename", ["AGENTS.md", "nested/AGENTS.override.md"])
def test_confirmed_agent_instructions_are_excluded(
    venue: tuple[Path, Path, dict[str, str]], filename: str,
) -> None:
    provider, workspace, env = venue
    write_provider(provider, env, "print('agent-file-provider-started', flush=True)\n")
    instruction = workspace / filename
    instruction.parent.mkdir(exist_ok=True)
    instruction.write_text("synthetic embedded instructions")
    given = hashlib.sha256(instruction.read_bytes()).hexdigest()
    edit_registry(env, inputs={filename: given})
    assert instruction.is_file() and edit_registry(env)["inputs"] == {filename: given}

    result = invoke(workspace, env)
    assert result.returncode == 78, result.stderr
    assert "agent-file-provider-started" not in result.stdout


@pytest.mark.skipif(shutil.which("codex") is None, reason="pinned Codex is needed for the argv startup control")
def test_pinned_codex_real_argv_reaches_loopback_without_git_or_auth(tmp_path: Path) -> None:
    executable = shutil.which("codex")
    assert executable is not None
    command = runpy.run_path(str(LAUNCHER))["codex_command"]
    if shutil.which("bash") is None or shutil.which("git") is None:
        pytest.skip("bash and Git are needed to distinguish missing repo metadata with the actual adapter arguments")
    config = subprocess.check_output(
        ["bash", "-c", r'source "$1"; printf "%s\0" "${CODEX_CHILD_CONFIG[@]}"',
         "fixture", str(SCRIPTS / "codex-child-env.sh")], text=True,
    ).rstrip("\0").split("\0")
    assert config and any(option.startswith("approval_policy=") for option in config)
    home = tmp_path / "home"
    projection = tmp_path / "project"
    home.mkdir()
    projection.mkdir()
    assert not (projection / ".git").exists()
    assert not (home / "auth.json").exists()

    requests = []
    request_seen = Event()

    class ModelEndpoint(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization")))
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            try:
                self.wfile.write(b'{"error":{"message":"fixture provider reached","type":"unauthorized"}}')
            except OSError:
                pass
            if self.path.startswith("/v1/responses"):
                request_seen.set()

        do_POST = do_GET

        def log_message(self, *_args):
            return

    with ThreadingHTTPServer(("127.0.0.1", 0), ModelEndpoint) as mock:
        url = f"http://127.0.0.1:{mock.server_port}"
        (home / "config.toml").write_text(f'openai_base_url="{url}/v1"\n')
        env = {
            "PATH": ISOLATED_PATH, "HOME": str(home), "CODEX_HOME": str(home),
            "HTTP_PROXY": url, "HTTPS_PROXY": url, "ALL_PROXY": url, "NO_PROXY": "127.0.0.1",
        }
        assert shutil.which("git", path=env["PATH"]) is not None
        version = subprocess.run([executable, "--version"], env=env, capture_output=True, text=True, check=True)
        if version.stdout.strip() != "codex-cli 0.167.1":
            pytest.skip("real argv evidence is pinned to Codex 0.167.1")

        def start(argv: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                argv, cwd=projection, env=env, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, check=False, timeout=10,
            )

        worker = Thread(target=mock.serve_forever, daemon=True)
        worker.start()
        try:
            for mode in ("ask", "exec", "auto", "code_review"):
                options = argparse.Namespace(mode=mode, prompt="synthetic startup control", resume=None)
                argv = command(options, Path(executable), home / "answer.txt", config)
                assert argv.count("--skip-git-repo-check") == 1
                count = len(requests)
                refused = start([entry for entry in argv if entry != "--skip-git-repo-check"])
                assert refused.returncode != 0
                assert "--skip-git-repo-check was not specified" in refused.stderr
                assert len(requests) == count
                request_seen.clear()
                with subprocess.Popen(
                    argv, cwd=projection, env=env, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                ) as process:
                    try:
                        seen = request_seen.wait(timeout=8)
                    finally:
                        if process.poll() is None:
                            process.terminate()
                        try:
                            _, stderr = process.communicate(timeout=3)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            _, stderr = process.communicate(timeout=3)
                assert seen, stderr
                assert "--skip-git-repo-check was not specified" not in stderr
                assert any(path.startswith("/v1/responses") for path, _auth in requests[count:])
                assert all(not bearer for _path, bearer in requests[count:])
            resume = argparse.Namespace(mode="ask", prompt="synthetic startup control", resume=THREAD)
            resumed = start(command(resume, Path(executable), home / "answer.txt", config))
            assert "no rollout found for thread id" in resumed.stderr
            assert "--skip-git-repo-check was not specified" not in resumed.stderr
        finally:
            mock.shutdown()
            worker.join(timeout=3)


@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64", reason="seccomp fixture pins x86_64 Linux",
)
def test_unprivileged_seccomp_defense_has_separate_raw_and_filtered_controls() -> None:
    probe = Path(__file__).parent / "fixtures" / "delegated_signal_seccomp.py"
    observed = subprocess.run(
        [sys.executable, "-I", str(probe)], capture_output=True, text=True, check=False, timeout=10,
    )
    assert observed.returncode == 0, observed.stderr
    assert "unfiltered parent" in observed.stdout
    assert "filtered parent" in observed.stdout
    assert "filtered unrelated synthetic peer" in observed.stdout
    assert "fork descendant inherited identical filter verdicts" in observed.stdout
