"""Tests for the read-only Glimmer runner, lib/glimmer_run.py and scripts/glimmer-run.py (#2255).

Nothing here talks to a real Glimmer endpoint or a real Claude Code binary. The
child is the fake from controls/glimmer-run, the endpoint is a loopback stub,
and the stream checks also run over the real streams captured in #2254
(tests/fixtures/delegated-streams/glimmer-*). Live evidence is in
docs/measurements/glimmer.
"""
from __future__ import annotations

import ast
import inspect
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lib import claude_run, glimmer_run  # noqa: E402

SCRIPT = ROOT / "scripts" / "glimmer-run.py"
FAKE_CLAUDE = (ROOT / "controls" / "glimmer-run" / "fake-claude.py.tmpl").read_text()
STREAMS = ROOT / "tests" / "fixtures" / "delegated-streams"

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
pytestmark = requires_git

REVIEW_OK = (
    "## Findings\n\n### [HIGH] total multiplies instead of adding\n- Kind: correctness\n- File: pricing.py:2\n"
    "- Issue: the change replaces addition with multiplication, so total(2, 3) is 6.\n"
    "- Suggestion: restore `a + b`.\n\n## Red cases\n\nNone - no instrument changed.\n"
)
REVIEW_CLEAN = "## Findings\n\nNone - no defects found.\n\n## Red cases\n\nNone - no instrument changed.\n"
COMMITTED = "def total(a, b):\n    return a * b\n"
READ = {"tool": "Read", "input": {"file_path": "pricing.py"}}
PLANTED = {
    "ANTHROPIC_API_KEY": "PLANTED-ANTHROPIC-API-KEY",
    "ANTHROPIC_BASE_URL": "http://planted.invalid:1",
    "AWS_SECRET_ACCESS_KEY": "PLANTED-AWS-SECRET",
    "GITHUB_TOKEN": "PLANTED-GITHUB-TOKEN",
}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True,
    ).stdout.strip()


class _Models(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        mode = self.server.mode  # type: ignore[attr-defined]
        if mode == "hang":
            self.server.release.wait(10)  # type: ignore[attr-defined]
            return
        self.server.requests.append(self.path)  # type: ignore[attr-defined]
        if mode in ("short-200", "short-200-padded-header"):
            data = json.dumps({"object": "list", "data": [{"id": "glimmer"}]}).encode()
            self.send_response(200)
            # Declares more than it sends; the second form adds the trailing space HTTP allows.
            self.send_header("content-length", str(len(data) + 50) + (" " if mode.endswith("header") else ""))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path != "/v1/models":
            self.send_error(404)
            return
        if mode == "503-held-body":
            self.send_response(503)
            self.send_header("content-length", "100")
            self.end_headers()
            self.wfile.flush()
            self.server.release.wait(10)  # type: ignore[attr-defined]
            return
        if mode == "drip":
            # A valid list, delivered one byte at a time: every read succeeds, so only an
            # absolute deadline can stop it.
            data = json.dumps({"object": "list", "data": [{"id": "glimmer"}]}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            try:
                for index in range(len(data)):
                    self.wfile.write(data[index:index + 1])
                    self.wfile.flush()
                    if self.server.release.wait(0.2):  # type: ignore[attr-defined]
                        return
            except OSError:
                return
            return
        ids = {"ok": ["glimmer"], "empty": [], "other": ["some-other-model"], "custom": ["custom-model"],
               "echo": ["glimmer", f"http://127.0.0.1:{self.server.server_port}"]}.get(mode, [])
        data = b"not json" if mode == "garbage" else json.dumps(
            {"object": "list", "data": [{"id": name} for name in ids]}).encode()
        self.send_response(503 if mode == "503" else 200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def endpoint():
    servers = []

    def start(mode: str = "ok") -> str:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Models)
        server.mode = mode  # type: ignore[attr-defined]
        server.release = threading.Event()  # type: ignore[attr-defined]
        server.requests = []  # type: ignore[attr-defined]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    start.servers = servers  # type: ignore[attr-defined]
    yield start
    for server in servers:
        server.release.set()  # type: ignore[attr-defined]
        server.shutdown()
        server.server_close()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "test@example.invalid")
    git(path, "config", "user.name", "test")
    (path / "pricing.py").write_text("def total(a, b):\n    return a + b\n")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "base")
    (path / "pricing.py").write_text(COMMITTED)
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "change")
    return path


@pytest.fixture
def fake(tmp_path: Path):
    directory = tmp_path / "bin"
    directory.mkdir()
    binary = directory / "claude"
    binary.write_text(FAKE_CLAUDE.replace("@PYTHON@", sys.executable))
    binary.chmod(0o755)

    def configure(**behaviour: Any) -> Path:
        (directory / "behaviour.json").write_text(json.dumps(behaviour))
        return directory

    configure(answer="OK")
    return configure


def parent_env(fake_dir: Path, url: str, **extra: str) -> dict[str, str]:
    env = dict(PLANTED)
    env.update({"PATH": f"{fake_dir}{os.pathsep}{os.environ['PATH']}", "GLIMMER_BASE_URL": url, "HOME": "/caller-home"})
    env.update(extra)
    return env


def run(repo: Path, env: dict[str, str], command: str = "ask", **plan: Any) -> dict[str, Any]:
    if command == "code-review":
        plan.setdefault("base", "HEAD~1")
    return glimmer_run.run(
        glimmer_run.GlimmerPlan(command=command, root=repo, prompt_text="What does total() return?", **plan), env,
    )


def refused(name: str):
    return pytest.raises(glimmer_run.Refused, match=rf"^{name}: ")


# --- the dependency on lib/claude_run.py -------------------------------------------------

EXPECTED_SIGNATURES = {
    "build_prompt": ["plan", "head"],
    "check_output": ["output", "root"],
    "materialize_snapshot": ["root", "dest", "read_only", "extra", "commit"],
    "parse_timeout": ["raw"],
    "repo_root": ["path"],
    "scratch_parent": ["root"],
    "source_fingerprint": ["root"],
    "strict_json_loads": ["text"],
    "tree_fingerprint": ["top"],
    "validate_review_answer": ["answer"],
    "write_packet": ["packet", "output", "root"],
}
APPROVED_NON_FUNCTIONS = {"READ_ONLY_TOOLS", "REVIEW_SCHEMA", "Plan", "Refused"}
# Names in lib/claude_run.py that assume Claude as the model or its login; never to be imported.
CLAUDE_SPECIFIC = {"parse_stream", "check_login", "check_version", "child_env", "_run_claude_process",
                   "_is_valid_claude_model", "run", "_judge", "_launch_and_judge", "resolve_claude"}


def _names_imported_from_claude_run(source: str) -> set[str]:
    """Every name the module takes from lib.claude_run, read from its syntax tree, not from its own list."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module == "lib.claude_run":
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level > 0 and node.module == "claude_run":
            names.update(alias.name for alias in node.names)          # from .claude_run import x
        elif isinstance(node, ast.ImportFrom) and node.module in ("lib", None) \
                and any(alias.name == "claude_run" for alias in node.names):
            # `from lib import claude_run [as x]`, `from . import claude_run`: every attribute
            # of the module would be reachable without being listed.
            names.add("<the whole module>")
        elif isinstance(node, ast.Import) and any(alias.name == "lib.claude_run" for alias in node.names):
            names.add("<the whole module>")
    return names


def test_every_name_imported_from_claude_run_is_approved_and_still_has_its_signature():
    imported = _names_imported_from_claude_run((ROOT / "lib" / "glimmer_run.py").read_text())
    assert imported == set(EXPECTED_SIGNATURES) | APPROVED_NON_FUNCTIONS
    assert imported == set(glimmer_run.IMPORTED_FROM_CLAUDE_RUN)
    assert not imported & CLAUDE_SPECIFIC
    for name in imported:
        assert hasattr(claude_run, name), f"lib/claude_run.py no longer provides {name}; glimmer_run imports it"
        assert getattr(glimmer_run, name) is getattr(claude_run, name)
    for name, parameters in EXPECTED_SIGNATURES.items():
        assert list(inspect.signature(getattr(claude_run, name)).parameters) == parameters, name
    assert claude_run.READ_ONLY_TOOLS == frozenset({"Read", "Grep", "Glob"})
    assert issubclass(claude_run.Refused, Exception)
    assert {"command", "root", "prompt_text", "base"} <= set(claude_run.Plan.__dataclass_fields__)
    assert claude_run.REVIEW_SCHEMA.startswith(claude_run.REVIEW_POLICY)


def test_the_import_reader_sees_an_undeclared_dependency():
    source = "from lib.claude_run import Refused, check_login\n"
    assert _names_imported_from_claude_run(source) & CLAUDE_SPECIFIC == {"check_login"}


def test_the_import_reader_sees_a_relative_import_and_ignores_a_neighbour():
    assert _names_imported_from_claude_run("from .claude_run import check_login\n") == {"check_login"}
    assert _names_imported_from_claude_run("import unrelated_claude_run\nfrom lib import other_run\n") == set()


@pytest.mark.parametrize("source", [
    "from lib import claude_run as shared\nshared.check_login()\n",
    "from lib import claude_run\n",
    "import lib.claude_run as shared\n",
    "import lib.claude_run\n",
    "from . import claude_run\n",
])
def test_the_import_reader_refuses_a_module_level_import(source: str):
    # Importing the module itself would make every name in it reachable without being listed.
    assert "<the whole module>" in _names_imported_from_claude_run(source)


def test_the_review_policy_carried_here_is_the_shared_one():
    assert glimmer_run.REVIEW_POLICY == claude_run.REVIEW_POLICY
    assert glimmer_run.REVIEW_CONTRACT.startswith(glimmer_run.REVIEW_POLICY)
    for heading in ("## Findings", "## Red cases", "- Kind:", "- File:", "- Issue:", "- Suggestion:"):
        assert heading in glimmer_run.REVIEW_CONTRACT


# --- the endpoint -------------------------------------------------------------------------

def test_the_endpoint_comes_from_glimmer_base_url_and_never_from_the_session():
    with refused("endpoint-unset"):
        glimmer_run.resolve_endpoint({"ANTHROPIC_BASE_URL": "http://127.0.0.1:9"}, allow_non_loopback=False)


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000", "http://[::1]:8000", "http://127.9.9.9:1"])
def test_loopback_addresses_are_accepted(url: str):
    assert glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": url}, allow_non_loopback=False).loopback is True


def test_a_name_that_cannot_be_resolved_is_its_own_refusal_and_does_not_recommend_the_override():
    url = "http://example.invalid:8000"
    for allow in (False, True):
        with pytest.raises(glimmer_run.Refused) as caught:
            glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": url}, allow_non_loopback=allow, timeout=3.0)
        assert str(caught.value).startswith("endpoint-unresolved: ")
        assert "example" not in str(caught.value) and "--allow-non-loopback" not in str(caught.value)


@pytest.mark.parametrize("url", ["http://192.0.2.1:8000", "http://0.0.0.0:8000"])
def test_a_non_loopback_address_is_refused_and_never_echoed(url: str):
    with pytest.raises(glimmer_run.Refused) as caught:
        glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": url}, allow_non_loopback=False)
    assert str(caught.value).startswith("endpoint-not-loopback: ")
    assert url not in str(caught.value) and url.split("//")[1].split(":")[0] not in str(caught.value)


@pytest.mark.parametrize("addresses, expected", [
    (["127.0.0.1"], "127.0.0.1"),
    (["::1"], "::1"),
    (["::1", "127.0.0.1"], "127.0.0.1"),        # an ssh -L forward listens on IPv4 only
    (["127.0.0.1", "192.0.2.7"], None),          # one address outside loopback is enough
    (["192.0.2.7"], None),
    ([], None),
    (["not-an-address"], None),
])
def test_a_name_is_loopback_only_if_every_address_it_resolves_to_is(addresses, expected):
    assert glimmer_run.choose_loopback(addresses) == expected


def test_a_name_is_replaced_by_the_address_it_resolved_to(monkeypatch):
    monkeypatch.setattr(glimmer_run, "run_probe", lambda request, deadline: {"pinned": "127.0.0.1"})
    pinned = glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": "http://localhost:8000"}, allow_non_loopback=False)
    # The preflight and the child are both given the number, so they cannot resolve the name differently.
    assert pinned.loopback is True and pinned.host == "127.0.0.1" and pinned.base_url == "http://127.0.0.1:8000"
    monkeypatch.setattr(glimmer_run, "run_probe", lambda request, deadline: {"pinned": None})
    with refused("endpoint-not-loopback"):
        glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": "http://localhost:8000"}, allow_non_loopback=False)


def test_the_real_probe_resolves_localhost_to_loopback():
    endpoint = glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": "http://localhost:8000"}, allow_non_loopback=False)
    assert endpoint.loopback is True and endpoint.host in ("127.0.0.1", "::1")


@pytest.mark.parametrize("answer", [None, {"error": "gaierror"}])   # the probe was killed, or resolution failed
def test_a_resolver_that_gives_no_answer_is_unresolved_not_non_loopback(monkeypatch, answer):
    monkeypatch.setattr(glimmer_run, "run_probe", lambda request, deadline: answer)
    with refused("endpoint-unresolved"):
        glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": "http://localhost:8000"}, allow_non_loopback=False)


def test_the_probe_process_does_not_write_bytecode_into_the_checkout(monkeypatch, endpoint):
    seen = {}
    real = subprocess.run

    def recording(argv, **kwargs):
        seen.update(argv=argv, env=kwargs.get("env"))
        return real(argv, **kwargs)

    monkeypatch.setattr(glimmer_run.subprocess, "run", recording)
    glimmer_run.preflight(_endpoint(endpoint("ok")), "glimmer", 3.0)
    assert "-B" in seen["argv"] and "-I" in seen["argv"] and seen["env"]["PYTHONDONTWRITEBYTECODE"] == "1"


def test_the_probe_is_killed_at_the_deadline_and_never_started_after_it(endpoint):
    url = endpoint("hang")
    request = {"host": "127.0.0.1", "port": int(url.rsplit(":", 1)[1]), "scheme": "http", "fetch": True,
               "allow_non_loopback": False}
    started = time.monotonic()
    assert glimmer_run.run_probe(request, time.monotonic() + 0.7) is None
    assert time.monotonic() - started < 3.0
    assert glimmer_run.run_probe(request, time.monotonic() - 1) is None


def test_resolution_and_the_model_list_share_one_deadline(repo, fake, endpoint, monkeypatch):
    seen = []
    real = glimmer_run.run_probe

    def recording(request, deadline):
        seen.append(deadline)
        return real(request, deadline)

    monkeypatch.setattr(glimmer_run, "run_probe", recording)
    url = endpoint("ok").replace("127.0.0.1", "localhost")
    run(repo, parent_env(fake(answer="OK"), url))
    assert len(seen) == 2 and seen[0] == seen[1]   # the name, then the list: one budget, not two


def test_the_override_is_a_flag_not_an_environment_variable():
    env = {"GLIMMER_BASE_URL": "http://192.0.2.1:8000", "GLIMMER_ALLOW_NON_LOOPBACK": "1",
           "ALLOW_NON_LOOPBACK": "1"}
    with refused("endpoint-not-loopback"):
        glimmer_run.resolve_endpoint(env, allow_non_loopback=False)
    assert glimmer_run.resolve_endpoint(env, allow_non_loopback=True).loopback is False


@pytest.mark.parametrize("url", [
    "ftp://127.0.0.1:1", "http://user:pw@127.0.0.1:1", "http://127.0.0.1:1/v1", "http://127.0.0.1:1?x=1",
    "http://127.0.0.1:notaport", "127.0.0.1:8000", "http://127.0.0.1:0", "https://localhost:8443",
])
def test_a_malformed_endpoint_is_refused(url: str):
    with refused("endpoint-invalid"):
        glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": url}, allow_non_loopback=True)


def test_effort_is_validated_before_launch():
    for value in glimmer_run.EFFORTS:
        assert glimmer_run.resolve_effort(value) == value
    assert glimmer_run.resolve_effort(None) is None
    for value in ("max", "HIGH", "bogus", ""):
        with refused("effort-invalid"):
            glimmer_run.resolve_effort(value)


# --- the preflight: three distinct refusals -------------------------------------------------

def _endpoint(url: str) -> glimmer_run.Endpoint:
    return glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": url}, allow_non_loopback=False)


def test_preflight_returns_how_many_ids_the_endpoint_listed(endpoint):
    assert glimmer_run.preflight(_endpoint(endpoint("ok")), "glimmer", 3.0) == 1


def test_preflight_unreachable_when_nothing_listens():
    probe = ThreadingHTTPServer(("127.0.0.1", 0), _Models)
    url = f"http://127.0.0.1:{probe.server_address[1]}"
    probe.server_close()
    with refused("unreachable"):
        glimmer_run.preflight(_endpoint(url), "glimmer", 2.0)


def test_preflight_unreachable_when_the_deadline_passes(endpoint):
    with refused("unreachable"):
        glimmer_run.preflight(_endpoint(endpoint("hang")), "glimmer", 0.5)


def test_preflight_deadline_is_absolute_against_a_server_that_drips_bytes(endpoint):
    url = endpoint("drip")  # a valid list that takes about eight seconds to arrive
    started = time.monotonic()
    with refused("unreachable"):
        glimmer_run.preflight(_endpoint(url), "glimmer", 1.0)
    assert time.monotonic() - started < 3.0


def test_a_response_that_never_completes_is_unreachable_by_definition(endpoint):
    # A 503 status line with a body that never arrives: until a response is complete nothing is
    # known about it, so it is unreachable, not not-ready. The script reference says so.
    started = time.monotonic()
    with refused("unreachable"):
        glimmer_run.preflight(_endpoint(endpoint("503-held-body")), "glimmer", 1.0)
    assert time.monotonic() - started < 3.0


@pytest.mark.parametrize("mode", ["short-200", "short-200-padded-header"])
def test_a_model_list_shorter_than_it_declares_is_not_ready(endpoint, mode: str):
    with refused("not-ready"):
        glimmer_run.preflight(_endpoint(endpoint(mode)), "glimmer", 3.0)


def test_what_the_endpoint_lists_goes_no_further_than_the_preflight(repo, fake, endpoint):
    # The other entry in this list is the endpoint's own URL. Nothing the server lists is repeated.
    url = endpoint("echo")
    assert glimmer_run.preflight(_endpoint(url), "glimmer", 3.0) == 2
    packet = run(repo, parent_env(fake(answer="OK"), url))
    assert packet["model"] == {"requested": "glimmer", "listed_by_endpoint": True, "endpoint_listed_count": 2,
                               "in_stream": "glimmer"}
    assert url not in json.dumps(packet)
    with pytest.raises(glimmer_run.Refused) as caught:
        glimmer_run.preflight(_endpoint(url), "some-other-model", 3.0)
    assert str(caught.value).startswith("model-not-served: ") and url not in str(caught.value)


def test_preflight_makes_exactly_one_request_for_the_models_path(endpoint):
    url = endpoint("ok")
    assert glimmer_run.preflight(_endpoint(url), "glimmer", 3.0) == 1
    assert endpoint.servers[-1].requests == ["/v1/models"]


def test_slow_local_work_on_the_repository_does_not_use_up_the_endpoint_deadline(repo, fake, endpoint, monkeypatch):
    real = glimmer_run.source_fingerprint
    calls = []

    def slow(root):
        calls.append(root)
        if len(calls) == 1:
            time.sleep(1.5)   # longer than the whole preflight budget below
        return real(root)

    monkeypatch.setattr(glimmer_run, "source_fingerprint", slow)
    assert run(repo, parent_env(fake(answer="OK"), endpoint("ok")), preflight_timeout=1.0)["answer"] == "OK"


@pytest.mark.parametrize("mode", ["503", "empty", "garbage"])
def test_preflight_not_ready_when_the_endpoint_answers_without_a_usable_list(endpoint, mode: str):
    with refused("not-ready"):
        glimmer_run.preflight(_endpoint(endpoint(mode)), "glimmer", 3.0)


def test_preflight_model_not_served(endpoint):
    with refused("model-not-served"):
        glimmer_run.preflight(_endpoint(endpoint("other")), "glimmer", 3.0)


# --- stream validation over the real #2254 captures ----------------------------------------------

def _captured(name: str) -> tuple[str, str]:
    text = (STREAMS / f"glimmer-claude-code-2.1.358.{name}.stream.jsonl").read_text()
    init = next(json.loads(line) for line in text.splitlines() if '"subtype":"init"' in line)
    return text, init["session_id"]


@pytest.mark.parametrize("name", ["live.readonly", "live.findings", "live.compact", "stub.readonly"])
def test_a_captured_read_only_run_is_accepted(name: str):
    text, session = _captured(name)
    parsed = glimmer_run.parse_stream(text, model="glimmer", session_id=session)
    assert parsed["answer"].strip()
    # And under the production checks: the working directory the recording reports, and the whole
    # argument allowlist. A key or a path shape the real harness sends and the allowlist refuses
    # would fail here.
    cwd = next(json.loads(line) for line in text.splitlines() if '"subtype":"init"' in line)["cwd"]
    checked = glimmer_run.parse_stream(text, model="glimmer", session_id=session, workspace=Path(cwd))
    assert checked["answer"] == parsed["answer"] and checked["tools"] == parsed["tools"]
    assert {tool["name"] for tool in parsed["tools"]} <= glimmer_run.READ_ONLY_TOOLS


@pytest.mark.parametrize("name", ["live.write-refused", "stub.write-refused"])
def test_a_captured_run_where_the_model_asked_for_a_removed_tool_is_refused_whole(name: str):
    # In these recordings the harness answered every such call with an error and nothing was
    # written. The runner does not try to prove that from the error's text: it refuses the run.
    text, session = _captured(name)
    with pytest.raises(glimmer_run.Refused) as caught:
        glimmer_run.parse_stream(text, model="glimmer", session_id=session)
    assert str(caught.value).startswith("tool-not-offered: ") and "ask again" in str(caught.value)


@pytest.mark.parametrize("name", ["live.http400-effort-max", "stub.http400"])
def test_a_captured_api_error_is_refused_by_name_with_the_servers_message(name: str):
    text, session = _captured(name)
    with pytest.raises(glimmer_run.Refused) as caught:
        glimmer_run.parse_stream(text, model="glimmer", session_id=session)
    assert str(caught.value).startswith("api-error: ") and "400" in str(caught.value)
    if name.startswith("live"):
        assert "Unsupported reasoning_effort: max" in str(caught.value)


@pytest.mark.parametrize("name", ["live.multifile", "live.subagent", "live.write-control", "stub.exec",
                                  "stub.write-control", "stub.exec-write-denied"])
def test_a_captured_run_under_a_write_capable_argv_is_refused(name: str):
    text, session = _captured(name)
    with pytest.raises(glimmer_run.Refused) as caught:
        glimmer_run.parse_stream(text, model="glimmer", session_id=session)
    # Refused at the first thing that is not as qualified: the permission mode, or the tool list.
    assert str(caught.value).split(": ")[0] in ("harness-state-unexpected", "tools-not-read-only")


def test_a_captured_run_is_refused_for_another_model_or_another_session():
    text, session = _captured("live.readonly")
    with refused("model-mismatch"):
        glimmer_run.parse_stream(text, model="some-other-model", session_id=session)
    with refused("session-mismatch"):
        glimmer_run.parse_stream(text, model="glimmer", session_id="11111111-1111-4111-8111-111111111111")


def test_a_truncated_stream_is_refused():
    text, session = _captured("live.readonly")
    without_result = "\n".join(text.splitlines()[:-1])
    with refused("stream-incomplete"):
        glimmer_run.parse_stream(without_result, model="glimmer", session_id=session)
    with refused("stream-malformed"):
        glimmer_run.parse_stream(text + "not json\n", model="glimmer", session_id=session)


# --- end to end against the fake child ---------------------------------------------------------

def test_ask_answers_with_a_packet_that_states_its_limits(repo, fake, endpoint):
    url = endpoint("ok")
    fake_dir = fake(actions=[READ], answer="It returns a * b.")
    packet = run(repo, parent_env(fake_dir, url))
    assert "attempted_refused" not in packet and packet["tools"] == [{"name": "Read", "error": False}]
    glimmer_run.validate_packet(packet)
    assert packet["schema"] == "glimmer-run/1" and packet["answer"] == "It returns a * b."
    assert packet["network"] == "local endpoint, unattested"
    assert packet["model"] == {"requested": "glimmer", "listed_by_endpoint": True, "endpoint_listed_count": 1,
                               "in_stream": "glimmer"}
    assert packet["endpoint"] == {"label": "GLIMMER_BASE_URL (value withheld)", "loopback": True,
                                  "non_loopback_override": False}
    proof = packet["read_only_proof"]
    assert proof["sandbox"] is False and "Neither is a sandbox" in proof["statement"]
    # The statement says what was shown and names what the fingerprint leaves out.
    for phrase in ("What was shown, and no more", "gitignored", "packed-refs", "object store", "would not be seen",
                   "best-effort refusal, not confinement"):
        assert phrase in proof["statement"], phrase
    assert "not scanned" in packet["provenance"]
    assert url not in json.dumps(packet) and url.rsplit(":", 1)[1] not in json.dumps(packet["endpoint"])


def test_planted_parent_environment_names_do_not_reach_the_child(repo, fake, endpoint, tmp_path):
    url = endpoint("ok")
    fake_dir = fake(answer="OK")
    run(repo, parent_env(fake_dir, url))
    seen = json.loads((fake_dir / "seen.json").read_text())
    child = seen["env"]
    for name in ("ANTHROPIC_API_KEY", "AWS_SECRET_ACCESS_KEY", "GITHUB_TOKEN", "GLIMMER_BASE_URL"):
        assert name not in child, name
    for value in PLANTED.values():
        assert value not in json.dumps(child)
    # The Anthropic endpoint variable is set for the child alone, from GLIMMER_BASE_URL.
    assert child["ANTHROPIC_BASE_URL"] == url
    assert child["ANTHROPIC_AUTH_TOKEN"] not in ("", "placeholder") and len(child["ANTHROPIC_AUTH_TOKEN"]) >= 32
    assert child["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "262144"
    assert "MAX_THINKING_TOKENS" not in child and "CLAUDE_CODE_EFFORT_LEVEL" not in child
    assert child["HOME"] != "/caller-home" and seen["home_mode"] == "0o700"
    assert Path(seen["cwd"]).resolve() != repo.resolve()
    argv = seen["argv"]
    assert argv[argv.index("--tools") + 1] == "Glob,Grep,Read"
    denied = argv[argv.index("--disallowedTools") + 1:]
    assert {"Edit", "MultiEdit", "Write", "NotebookEdit", "Bash", "WebFetch", "WebSearch", "Task"} <= set(denied)


def test_effort_reaches_the_child_only_when_asked_for(repo, fake, endpoint):
    fake_dir = fake(answer="OK")
    packet = run(repo, parent_env(fake_dir, endpoint("ok")), effort="xhigh")
    assert json.loads((fake_dir / "seen.json").read_text())["env"]["CLAUDE_CODE_EFFORT_LEVEL"] == "xhigh"
    assert packet["effort"] == "xhigh"
    with refused("effort-invalid"):
        run(repo, parent_env(fake_dir, endpoint("ok")), effort="max")


@pytest.mark.parametrize("action", [
    {"tool": "Write", "error": True},                                           # the harness refused it
    {"tool": "Bash", "error": True, "content": "command exited with status 1"},  # it ran and failed
    {"tool": "Bash", "error": True, "content": "command failed after running: No such tool available"},
    {"tool": "Bash", "error": True, "content": [{"type": "text", "text": "<tool_use_error>Error: No such tool "
                                                "available: Bash</tool_use_error>"}, {"type": "image"}]},
    {"tool": "Edit"},                                                           # it completed
])
def test_any_call_to_a_tool_outside_the_three_refuses_the_run_whatever_its_result(repo, fake, endpoint, action):
    fake_dir = fake(actions=[action], answer="Done or not.")
    with pytest.raises(glimmer_run.Refused) as caught:
        run(repo, parent_env(fake_dir, endpoint("ok")))
    assert str(caught.value).startswith("tool-not-offered: ") and "Nothing is claimed" in str(caught.value)


@pytest.mark.parametrize("tool, arguments", [
    ("Read", {"file_path": "/etc/hostname"}),
    ("Read", {"file_path": "../../outside.txt"}),
    ("Grep", {"pattern": "secret", "path": "/"}),
    ("Grep", {"pattern": "secret", "path": "../.."}),
    ("Glob", {"pattern": "/etc/*"}),
    ("Glob", {"pattern": "../home/*"}),
    ("Glob", {"pattern": "sub/../../*"}),
    ("Glob", {"pattern": "*.py", "path": "/etc"}),
    ("Glob", {"pattern": "/**/*.py"}),            # absolute, and no fixed part before the wildcard
    ("Glob", {"pattern": "/*"}),
    ("Glob", {}),                                  # no pattern at all
    ("Read", {}),                                  # no file_path: nothing to account for it
    ("Read", {"file_path": 7}),
    ("Grep", {"pattern": "x", "path": ""}),
])
def test_a_read_call_that_does_not_plainly_address_the_snapshot_refuses(repo, fake, endpoint, tool, arguments):
    for errored in (False, True):   # a failed read of something outside is still unaccounted for
        fake_dir = fake(actions=[{"tool": tool, "input": arguments, "error": errored, "content": "x"}])
        with refused("read-call-not-accounted-for"):
            run(repo, parent_env(fake_dir, endpoint("ok")))


@pytest.mark.parametrize("tool, arguments", [
    ("Read", {"file_path": "pricing.py"}),
    ("Glob", {"pattern": "**/*.py"}),
    ("Glob", {"pattern": "*.py", "path": "."}),
    # A regular expression is not a path, whatever it starts with.
    ("Grep", {"pattern": "/v1/models", "path": "."}),
    ("Grep", {"pattern": "../etc/passwd"}),
])
def test_a_read_inside_the_snapshot_is_accepted(repo, fake, endpoint, tool: str, arguments: dict[str, str]):
    fake_dir = fake(actions=[{"tool": tool, "input": arguments}], answer="OK")
    assert run(repo, parent_env(fake_dir, endpoint("ok")))["tools"] == [{"name": tool, "error": False}]


@pytest.mark.parametrize("tool, arguments", [
    ("Read", {"file_path": "~/.ssh/id_ed25519"}),                 # a tilde may be expanded
    ("Read", {"file_path": "notes~.txt"}),
    ("Glob", {"pattern": "{/etc/passwd,*.py}"}),                    # a brace may expand into another path
    ("Glob", {"pattern": "{..,.}/x"}),
    ("Glob", {"pattern": "*.py", "path": "{a,b}"}),
    ("Grep", {"pattern": "x", "glob": "src/*.{ts,tsx}"}),           # a brace filter with a slash
    ("Grep", {"pattern": "x", "glob": "../*.py"}),
    ("Grep", {"pattern": "x", "glob": "~/*.py"}),
    ("Grep", {"pattern": "x", "glob": "/etc/*"}),
    ("Grep", {}),                                                   # no pattern
    ("Grep", {"pattern": "x", "unheard_of": True}),                 # an argument nobody listed
    ("Read", {"file_path": "pricing.py", "follow_symlinks": True}),
    ("Glob", {"pattern": "*.py", "root": "/"}),
    ("Read", {"file_path": "pricing.py\x00/etc/passwd"}),
])
def test_a_read_call_with_arguments_the_runner_does_not_account_for_refuses(repo, fake, endpoint, tool, arguments):
    fake_dir = fake(actions=[{"tool": tool, "input": arguments}], answer="OK")
    with refused("read-call-not-accounted-for"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


@pytest.mark.parametrize("arguments", [
    {"pattern": "total", "glob": "*.{py,pyi}"},     # names only: a filter with no slash cannot leave the search
    {"pattern": "a{2,3}", "path": "."},             # a regular expression may hold braces
    {"pattern": "~tilde in a regex", "output_mode": "content", "-n": True, "-i": True, "head_limit": 5},
])
def test_ordinary_grep_calls_are_accepted(repo, fake, endpoint, arguments):
    fake_dir = fake(actions=[{"tool": "Grep", "input": arguments}], answer="OK")
    assert run(repo, parent_env(fake_dir, endpoint("ok")))["tools"] == [{"name": "Grep", "error": False}]


@pytest.mark.parametrize("arguments", ["pricing.py", ["pricing.py"], None, 7])
def test_tool_arguments_that_are_not_an_object_refuse(repo, fake, endpoint, arguments):
    fake_dir = fake(actions=[{"tool": "Read", "input": arguments}], answer="OK")
    with refused("stream-malformed"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


@pytest.mark.parametrize("behaviour, name", [
    ({"served_by_anthropic": True}, "harness-state-unexpected"),
    ({"api_key_source": "ANTHROPIC_API_KEY"}, "harness-state-unexpected"),
    ({"permission_mode": "acceptEdits"}, "harness-state-unexpected"),
    ({"extra_records": [{"type": "system", "subtype": "something_new"}]}, "stream-malformed"),
    ({"extra_records": [{"type": "system", "subtype": "permission_denied", "tool_name": "Read"}]},
     "permission-denied"),
    ({"web_searches": 1}, "tool-not-offered"),
    ({"web_fetches": 2}, "tool-not-offered"),
    ({"extra_records": [{"type": "user", "message": {"role": "user", "content": [{"type": "image"}]}}]},
     "stream-malformed"),
    ({"extra_records": [{"type": "assistant", "parent_tool_use_id": None,
                         "message": {"model": "glimmer", "content": [{"type": "text", "text": 7}]}}]},
     "stream-malformed"),
    ({"extra_records": [{"type": "rate_limit_event"}]}, "stream-malformed"),
])
def test_anything_the_stream_check_does_not_recognise_refuses(repo, fake, endpoint, behaviour, name):
    fake_dir = fake(**{"answer": "OK", **behaviour})
    with refused(name):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_a_user_text_block_as_after_a_compaction_is_accepted(repo, fake, endpoint):
    record = {"type": "user", "parent_tool_use_id": None,
              "message": {"role": "user", "content": [{"type": "text", "text": "summary of the conversation so far"}]}}
    assert run(repo, parent_env(fake(extra_records=[record], answer="OK"), endpoint("ok")))["answer"] == "OK"


def test_a_usage_record_that_is_not_an_object_refuses():
    text, session = _captured("stub.readonly")
    lines = text.splitlines()
    result = json.loads(lines[-1])
    result["modelUsage"]["glimmer"] = None
    lines[-1] = json.dumps(result)
    with refused("stream-malformed"):
        glimmer_run.parse_stream("\n".join(lines), model="glimmer", session_id=session)


def test_an_answer_may_name_the_endpoint_and_the_runner_says_so(repo, fake, endpoint):
    # Not a claim any more: the answer is the model's text and is relayed as it is. What the runner
    # does promise is that its OWN fields and messages never hold the address.
    url = endpoint("ok")
    packet = run(repo, parent_env(fake(answer=f"The endpoint is {url}"), url))
    assert url in packet["answer"] and "not scanned" in packet["provenance"]
    without_answer = {key: value for key, value in packet.items() if key != "answer"}
    assert url not in json.dumps(without_answer) and url.split("//")[1] not in json.dumps(without_answer)


def test_a_child_that_closes_stdin_early_is_refused_and_does_not_spin(tmp_path):
    script = tmp_path / "closes-stdin.py"
    script.write_text("import os, time\nos.close(0)\ntime.sleep(1.5)\nprint('done', flush=True)\n")
    started = time.process_time()
    with refused("child-exited-early"):
        glimmer_run.run_child([sys.executable, str(script)], cwd=tmp_path, env={"PATH": os.environ["PATH"]},
                              stdin_bytes=b"x" * 2_000_000, timeout=20.0)
    assert time.process_time() - started < 1.0   # it waited for the child; it did not burn CPU on a dead pipe


def test_an_answer_that_is_not_the_models_last_reply_is_refused(repo, fake, endpoint):
    fake_dir = fake(actions=[READ], answer="The model said this.", result_text="Something else.")
    with refused("answer-not-from-model"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_the_child_is_given_the_committed_bytes_even_when_the_checkout_differs(repo, fake, endpoint):
    (repo / "pricing.py").write_text("def total(a, b):\n    return 'UNCOMMITTED'\n")
    fake_dir = fake(answer="OK")
    assert run(repo, parent_env(fake_dir, endpoint("ok")))["source"]["dirty"] is True
    seen = json.loads((fake_dir / "seen.json").read_text())
    assert seen["pricing_py"] == COMMITTED
    assert seen["pricing_py_mode"] == "0o444" and seen["cwd_mode"] == "0o500"


def test_an_answer_with_unicode_line_separators_is_one_record(repo, fake, endpoint):
    answer = "first\u2028second\u2029third"
    fake_dir = fake(answer=answer, raw_unicode=True)
    assert run(repo, parent_env(fake_dir, endpoint("ok")))["answer"] == answer


def test_a_run_needs_a_staged_claude_and_nothing_else_on_path(repo, fake, endpoint):
    fake_dir = fake(answer="OK")
    env = {"PATH": str(fake_dir), "GLIMMER_BASE_URL": endpoint("ok")}
    assert shutil.which("claude", path=env["PATH"]) == str(fake_dir / "claude")
    assert run(repo, env)["answer"] == "OK"
    assert json.loads((fake_dir / "seen.json").read_text())["env"]["PATH"] == str(fake_dir)


def test_a_relative_claude_path_still_works_after_the_runner_changes_directory(repo, fake, endpoint, monkeypatch):
    fake_dir = fake(answer="OK")
    monkeypatch.chdir(fake_dir)
    env = {"PATH": os.environ["PATH"], "GLIMMER_BASE_URL": endpoint("ok")}
    assert run(repo, env, claude="./claude")["answer"] == "OK"


def test_the_model_can_be_chosen_and_must_be_served(repo, fake, endpoint):
    fake_dir = fake(answer="OK")
    packet = run(repo, parent_env(fake_dir, endpoint("custom"), GLIMMER_MODEL="custom-model"))
    assert packet["model"]["requested"] == "custom-model"
    with refused("model-not-served"):
        run(repo, parent_env(fake_dir, endpoint("custom")))


def test_a_permission_denial_in_the_result_refuses_the_run(repo, fake, endpoint):
    # A denial says a permission was denied and nothing about which tools were offered: it may name Read.
    fake_dir = fake(denials=[{"tool_name": "Read", "tool_use_id": "toolu_x"}], answer="OK")
    with pytest.raises(glimmer_run.Refused) as caught:
        run(repo, parent_env(fake_dir, endpoint("ok")))
    assert str(caught.value).startswith("permission-denied: ") and "does not offer" not in str(caught.value)


def _records(*extra, answer="done"):
    init = {"type": "system", "subtype": "init", "session_id": "s", "model": "glimmer", "cwd": "/w",
            "tools": ["Read", "Grep", "Glob"], "permissionMode": "default", "apiKeySource": "none",
            "served_by_anthropic": False}
    result = {"type": "result", "subtype": "success", "is_error": False, "session_id": "s", "result": answer,
              "terminal_reason": "completed", "permission_denials": [], "usage": {},
              "modelUsage": {"glimmer": {"inputTokens": 1, "outputTokens": 1, "contextWindow": 262144}}}
    return [init, *extra, result]


def _said(text=None, tool=None, role="assistant"):
    content = ([{"type": "text", "text": text}] if text is not None else []) + (
        [{"type": "tool_use", "id": tool, "name": "Read", "input": {"file_path": "a.py"}}] if tool else [])
    return {"type": "assistant", "parent_tool_use_id": None, "session_id": "s",
            "message": {"role": role, "model": "glimmer", "content": content}}


def _returned(tool):
    return {"type": "user", "parent_tool_use_id": None, "session_id": "s",
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool, "content": "x"}]}}


def _parse(records):
    text = "".join(json.dumps(record) + "\n" for record in records)
    return glimmer_run.parse_stream(text, model="glimmer", session_id="s")


def test_the_hand_built_stream_these_cases_vary_is_itself_accepted():
    assert _parse(_records(_said("I will check"), _said(tool="t1"), _returned("t1"), _said("done")))["answer"] == "done"


def test_an_answer_that_repeats_an_earlier_remark_is_not_the_models_final_reply():
    # Text, then a tool call, then a result repeating the text from before the call: no concluding reply.
    records = _records(_said("I will check"), _said(tool="t1"), _returned("t1"), answer="I will check")
    with refused("answer-not-from-model"):
        _parse(records)
    with refused("answer-not-from-model"):   # the same remark and the call in one reply
        _parse(_records(_said("I will check", tool="t1"), _returned("t1"), answer="I will check"))


def test_a_conversation_record_before_the_init_record_refuses():
    init, *rest = _records(_said("done"))
    with refused("stream-malformed"):
        _parse([rest[0], init, rest[1]])


@pytest.mark.parametrize("role", ["user", None, "system"])
def test_an_assistant_record_whose_message_has_another_role_refuses(role):
    with refused("stream-malformed"):
        _parse(_records(_said("done", role=role)))


def test_a_child_that_reports_another_working_directory_is_refused(repo, fake, endpoint):
    fake_dir = fake(init_cwd="/", actions=[READ], answer="OK")
    with refused("read-call-not-accounted-for"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_several_result_records_in_one_run_are_refused_not_resolved(repo, fake, endpoint):
    # Seen with background subagents: two empty and two interim result records before the real one.
    fake_dir = fake(interim_results=3, answer="OK")
    with refused("stream-incomplete"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_a_child_that_unlocks_and_changes_its_own_snapshot_is_refused(repo, fake, endpoint):
    action = {"tool": "Read", "input": {"file_path": "pricing.py"}, "unlock_and_write": "planted.txt"}
    fake_dir = fake(actions=[action], answer="OK")
    with refused("snapshot-changed"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_the_version_checked_before_the_run_must_be_the_version_that_ran(repo, fake, endpoint):
    fake_dir = fake(version="2.1.400", answer="OK")   # --version says 2.1.400; the stream says 2.1.358
    with refused("version-mismatch"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_the_child_is_started_with_hooks_mcp_and_slash_commands_off(repo, fake, endpoint):
    fake_dir = fake(answer="OK")
    run(repo, parent_env(fake_dir, endpoint("ok")))
    argv = json.loads((fake_dir / "seen.json").read_text())["argv"]
    assert json.loads(argv[argv.index("--settings") + 1]) == {"disableAllHooks": True}
    assert json.loads(argv[argv.index("--mcp-config") + 1]) == {"mcpServers": {}}
    assert argv[argv.index("--setting-sources") + 1] == ""
    for flag in ("--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--print"):
        assert flag in argv


def test_the_whole_process_group_is_stopped_even_a_descendant_that_ignores_sigterm(tmp_path):
    beat = tmp_path / "heartbeat"
    descendant = (
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"path = {str(beat)!r}\n"
        "while True:\n"
        "    open(path, 'w').write(str(time.time()))\n"
        "    time.sleep(0.05)\n"
    )
    script = tmp_path / "leader.py"
    script.write_text(
        "import os, subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, '-c', {descendant!r}])\n"
        f"while not os.path.exists({str(beat)!r}):\n"
        "    time.sleep(0.02)\n"
        "print('leader exits; the descendant ignores SIGTERM and keeps the pipes open', flush=True)\n"
    )
    with refused("timeout"):
        glimmer_run.run_child([sys.executable, str(script)], cwd=tmp_path, env={"PATH": os.environ["PATH"]},
                              stdin_bytes=b"", timeout=2.0)
    # A process that is only a zombie writes nothing, so the heartbeat tells living from dead.
    time.sleep(0.3)
    first = beat.read_text()
    time.sleep(0.5)
    assert beat.read_text() == first, "a descendant that ignores SIGTERM was still running after the refusal"


@pytest.mark.parametrize("behaviour, name", [
    ({"model": "some-other-model"}, "model-mismatch"),
    ({"api_error": {"status": 400, "message": "Unsupported reasoning_effort: max."}}, "api-error"),
    ({"thrash": True}, "context-thrashing"),
    ({"drop_result": True}, "stream-incomplete"),
    ({"echo_token": True}, "credential-echo"),
    ({"offer_tools": ["Read", "Write"]}, "tools-not-read-only"),
    ({"offer_tools": ["Read"]}, "tools-not-read-only"),
    ({"offer_tools": []}, "tools-not-read-only"),
    ({"no_reply": True}, "no-model-reply"),
    ({"actions": [{"tool": "Read", "no_result": True}]}, "unpaired-tool"),
    ({"version": "2.1.352"}, "claude-too-old"),
    ({"exit": 7}, "run-failed"),
])
def test_named_refusals(repo, fake, endpoint, behaviour: dict[str, Any], name: str):
    fake_dir = fake(**{"answer": "OK", **behaviour})
    with refused(name):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_the_api_error_refusal_carries_the_servers_message(repo, fake, endpoint):
    fake_dir = fake(api_error={"status": 400, "message": "Unsupported reasoning_effort: max."})
    with pytest.raises(glimmer_run.Refused, match="Unsupported reasoning_effort: max"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_claude_absent_is_refused_by_name(repo, endpoint, tmp_path):
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    env = {"PATH": str(empty), "GLIMMER_BASE_URL": endpoint("ok")}
    assert shutil.which("claude", path=env["PATH"]) is None
    with refused("claude-absent"):
        run(repo, env)


# --- code review -------------------------------------------------------------------------------

def test_code_review_validates_against_the_shared_schema(repo, fake, endpoint):
    fake_dir = fake(actions=[READ], answer=REVIEW_OK)
    packet = run(repo, parent_env(fake_dir, endpoint("ok")), "code-review")
    assert packet["review"] == {"schema": glimmer_run.REVIEW_CONTRACT_NAME, "validated": True}
    assert packet["source"]["base"] == "HEAD~1" and len(packet["source"]["patch_sha256"]) == 64
    prompt = json.loads((fake_dir / "seen.json").read_text())["prompt"]
    assert "return a * b" in prompt and prompt.rstrip().endswith("None - no instrument changed.")
    # The /codex:code_review contract, and not the shorter one lib/claude_run.py sends for Claude.
    for expected in ("## Findings", "## Red cases", "- Kind:", "- File:", "- Issue:", "- Suggestion:"):
        assert expected in prompt
    assert "- Location:" not in prompt and "- Detail:" not in prompt


@pytest.mark.parametrize("answer, name", [
    ("Looks fine to me, ship it.", "review-malformed"),
    (REVIEW_OK.replace("- Kind: correctness\n", ""), "review-malformed"),
    (REVIEW_OK.replace("- Kind: correctness", "- Kind: vibes"), "review-malformed"),
    (REVIEW_OK.split("## Red cases")[0], "review-missing-red-cases"),
    (REVIEW_OK.replace("None - no instrument changed.\n", ""), "review-missing-red-cases"),
    (REVIEW_OK + "\n## Red cases\n\nAgain.\n", "review-missing-red-cases"),
    (REVIEW_OK.replace("- File: pricing.py:2\n", ""), "review-missing-field"),
    (REVIEW_OK.replace("- Issue: the change", "- Problem: the change"), "review-missing-field"),
    (REVIEW_OK.replace("- Suggestion: restore `a + b`.", "- Suggestion:"), "review-missing-field"),
    (REVIEW_OK.replace("- File: pricing.py:2", "- File: unknown"), "review-missing-field"),
    (REVIEW_OK.replace("- File: pricing.py:2", "- File: pricing.py:zero"), "review-missing-field"),
    (REVIEW_OK.replace("- File: pricing.py:2", "- File: pricing.py:0"), "review-missing-field"),
    (REVIEW_OK.replace("- File: pricing.py:2", "- File: `pricing.py:2"), "review-missing-field"),
    (REVIEW_OK.replace("- File: pricing.py:2", "- File: pricing.py:2`"), "review-missing-field"),
    (REVIEW_OK.replace("- File: pricing.py:2", "- File: pricing.py:9-2"), "review-missing-field"),
    (REVIEW_OK.replace("- File: pricing.py:2\n", "- File:\n- File: pricing.py:2\n"), "review-missing-field"),
    (REVIEW_OK.replace("- File: pricing.py:2\n", "- File: pricing.py:2\n- File: other.py:9\n"), "review-missing-field"),
    # The shorter shape /claude:code_review asks for is not this contract.
    ("## Findings\n\n### [HIGH] total multiplies\n- Location: `pricing.py:2`\n- Kind: correctness\n"
     "- Detail: wrong operator.\n- Fix: undo.\n", "review-missing-red-cases"),
])
def test_a_review_answer_outside_the_contract_refuses_by_name(repo, fake, endpoint, answer: str, name: str):
    fake_dir = fake(answer=answer)
    with refused(name):
        run(repo, parent_env(fake_dir, endpoint("ok")), "code-review")


def test_fenced_examples_are_not_read_as_report_structure(repo, fake, endpoint):
    example = "\n```markdown\n## Red cases\n- File: other.py:9\n```\n"
    with_example = REVIEW_OK.replace("- Suggestion: restore `a + b`.\n", "- Suggestion: restore `a + b`." + example)
    fake_dir = fake(answer=with_example)
    assert run(repo, parent_env(fake_dir, endpoint("ok")), "code-review")["review"]["validated"] is True
    # ...and an example cannot supply a field the finding lacks.
    missing = REVIEW_OK.replace("- File: pricing.py:2\n", "") + "\n```\n- File: pricing.py:2\n```\n"
    with refused("review-missing-field"):
        run(repo, parent_env(fake(answer=missing), endpoint("ok")), "code-review")


@pytest.mark.parametrize("location", ["`pricing.py:2`", "lib/pricing.py:2-4", "pricing.py:12",
                                      "`src/order total.py:12`", "`src/order total.py:12-14`"])
def test_a_finding_location_may_be_quoted_or_a_range(repo, fake, endpoint, location: str):
    fake_dir = fake(answer=REVIEW_OK.replace("pricing.py:2", location))
    assert run(repo, parent_env(fake_dir, endpoint("ok")), "code-review")["review"]["validated"] is True


def test_a_clean_review_is_accepted(repo, fake, endpoint):
    fake_dir = fake(answer=REVIEW_CLEAN)
    assert run(repo, parent_env(fake_dir, endpoint("ok")), "code-review")["review"]["validated"] is True


def test_code_review_refuses_a_dirty_tree_and_ask_does_not(repo, fake, endpoint):
    (repo / "uncommitted.txt").write_text("not committed\n")
    fake_dir = fake(answer=REVIEW_OK)
    with refused("dirty-tree"):
        run(repo, parent_env(fake_dir, endpoint("ok")), "code-review")
    assert run(repo, parent_env(fake_dir, endpoint("ok")))["source"]["dirty"] is True


# --- the packet ----------------------------------------------------------------------------------

def test_validate_packet_refuses_a_packet_that_claims_more(repo, fake, endpoint):
    packet = run(repo, parent_env(fake(actions=[READ], answer="OK"), endpoint("ok")))
    glimmer_run.validate_packet(packet)
    for mutate in (
        lambda p: p.__setitem__("network", "verified local model"),
        lambda p: p.__setitem__("network", glimmer_run.NETWORK_LABEL_OVERRIDE),
        lambda p: p["read_only_proof"].__setitem__("sandbox", True),
        lambda p: p["read_only_proof"].pop("snapshot_sha256"),
        lambda p: p["read_only_proof"].__setitem__("snapshot_sha256", "abc"),
        lambda p: p["read_only_proof"].__setitem__("tools_offered", ["Read", "Write"]),
        lambda p: p["read_only_proof"].__setitem__("tools_removed", []),
        lambda p: p["tools"].append({"name": "Write", "error": False}),
        lambda p: p["tools"].append({"name": ["Read"], "error": False}),
        lambda p: p["tools"].append({"name": "Write", "error": True}),   # an attempt is not acceptable either
        lambda p: p.__setitem__("claude_code_version", "1.0.0"),         # below the qualified floor
        lambda p: p.__setitem__("claude_code_version", "02.01.0358"),    # not how the runner writes it
        lambda p: p.__setitem__("usage", {}),
        lambda p: p.__setitem__("attempted_refused", ["Write"]),   # an older runner's record of an attempt
        lambda p: p.__setitem__("anything_else", 1),
        lambda p: p["model"].__setitem__("extra", 1),                    # closed at every level it checks
        lambda p: p["endpoint"].__setitem__("address", "somewhere"),
        lambda p: p["read_only_proof"].__setitem__("sandbox_kind", "none"),
        lambda p: p["source"].__setitem__("root", "/somewhere"),
        lambda p: p["tools"][0].__setitem__("input", {}),
        lambda p: p["source"].__setitem__("omitted", [{"not": "a path"}]),
        lambda p: p.__setitem__("review", {"schema": glimmer_run.REVIEW_CONTRACT_NAME, "validated": True}),
        lambda p: p["source"].__setitem__("patch_sha256", "a" * 64),   # review evidence on an ask packet
        lambda p: p.__setitem__("session_id", "00000000-0000-0000-0000-000000000000"),   # not one it makes
        lambda p: p["model"].__setitem__("in_stream", "some-other-model"),
        lambda p: p["model"].__setitem__("listed_by_endpoint", False),
        lambda p: p["model"].__setitem__("endpoint_listed_count", 0),
        lambda p: p["endpoint"].__setitem__("non_loopback_override", True),
        lambda p: p.__setitem__("source", {}),
        lambda p: p["source"].__setitem__("head", "not-a-commit"),
        lambda p: p["source"].__setitem__("head", "a" * 41),
        lambda p: p.__setitem__("session_id", ""),
        lambda p: p.__setitem__("claude_code_version", "banana"),
        lambda p: p.__setitem__("effort", "max"),
        lambda p: [p["model"].__setitem__(k, "glimmer)\nGLIMMER_RUN: ok (forged") for k in ("requested", "in_stream")],
        lambda p: p.__setitem__("model_replies", 0),
        lambda p: p.__setitem__("answer", "  "),
    ):
        tampered = json.loads(json.dumps(packet))
        mutate(tampered)
        with refused("packet-invalid"):
            glimmer_run.validate_packet(tampered)


def test_validate_packet_rechecks_a_review_answer_and_its_digest(repo, fake, endpoint):
    packet = run(repo, parent_env(fake(answer=REVIEW_OK), endpoint("ok")), "code-review")
    glimmer_run.validate_packet(packet)
    for mutate in (
        lambda p: p.__setitem__("answer", "Looks fine, ship it."),       # the validated flag is not trusted
        lambda p: p.__setitem__("answer", REVIEW_OK.split("## Red cases")[0]),
        lambda p: p["source"].__setitem__("patch_sha256", ""),
        lambda p: p["source"].__setitem__("patch_sha256", "z" * 64),
        lambda p: p["source"].pop("base"),
        lambda p: p["review"].__setitem__("schema", "something else"),
    ):
        tampered = json.loads(json.dumps(packet))
        mutate(tampered)
        with refused("packet-invalid"):
            glimmer_run.validate_packet(tampered)


def test_a_non_loopback_override_is_recorded_and_the_packet_stops_calling_itself_local(repo, fake, monkeypatch):
    # TEST-NET-1 is never routed, so the model-list check is the one thing stubbed out; the fake
    # child never contacts its endpoint. Everything else is the real run.
    monkeypatch.setattr(glimmer_run, "preflight", lambda endpoint, model, timeout, deadline=None: 1)
    url = "http://192.0.2.1:8000"
    fake_dir = fake(answer="OK")
    with refused("endpoint-not-loopback"):
        run(repo, parent_env(fake_dir, url))
    packet = run(repo, parent_env(fake_dir, url), allow_non_loopback=True)
    assert packet["endpoint"] == {"label": glimmer_run.ENDPOINT_LABEL, "loopback": False,
                                  "non_loopback_override": True}
    assert packet["network"] == glimmer_run.NETWORK_LABEL_OVERRIDE and "local endpoint" not in packet["network"]
    glimmer_run.validate_packet(packet)
    assert json.loads((fake_dir / "seen.json").read_text())["env"]["ANTHROPIC_BASE_URL"] == url
    assert "192.0.2.1" not in json.dumps(packet)


@pytest.mark.parametrize("tools", [[["Read"]], [{"name": "Read"}], "Read"])
def test_an_init_record_with_unusable_tool_entries_is_a_named_refusal(tools):
    text, session = _captured("stub.readonly")
    lines = text.splitlines()
    init = json.loads(lines[1])
    assert init["subtype"] == "init"
    init["tools"] = tools
    lines[1] = json.dumps(init)
    with refused("tools-not-read-only"):
        glimmer_run.parse_stream("\n".join(lines), model="glimmer", session_id=session)


@pytest.mark.parametrize("kind", ["assistant", "user", "result"])
def test_a_conversation_record_without_the_session_is_refused(kind: str):
    text, session = _captured("stub.readonly")
    lines = text.splitlines()
    index = next(i for i, line in enumerate(lines) if json.loads(line)["type"] == kind)
    record = json.loads(lines[index])
    del record["session_id"]
    lines[index] = json.dumps(record)
    with refused("session-mismatch"):
        glimmer_run.parse_stream("\n".join(lines), model="glimmer", session_id=session)


# --- the command-line script, from two checkout shapes and two run locations -------------------------

def cli(args: list[str], *, cwd: Path, env: dict[str, str], stdin: str = "What does total() return?\n"):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, text=True, capture_output=True,
                          cwd=cwd, env=env, timeout=120, check=False)


def _cli_env(fake_dir: Path, url: str) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("GLIMMER_MODEL", None)  # the operator's own model choice must not decide a test
    env.update(PLANTED)
    env["PATH"] = f"{fake_dir}{os.pathsep}{env['PATH']}"
    env["GLIMMER_BASE_URL"] = url
    return env


@pytest.mark.parametrize("where", ["another-directory", "cpp-root"])
def test_the_script_answers_from_the_cpp_root_and_from_another_directory(repo, fake, endpoint, tmp_path, where):
    url = endpoint("ok")
    output = tmp_path / "out.json"
    cwd = ROOT if where == "cpp-root" else tmp_path
    proc = cli(["ask", "--root", str(repo), "--output", str(output)], cwd=cwd, env=_cli_env(fake(answer="OK"), url))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.startswith("GLIMMER_RUN: ok (") and proc.stderr.rstrip().endswith("GLIMMER_RUN_EXIT=0")
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert url not in proc.stdout + proc.stderr + output.read_text()
    check = cli(["validate", "--input", str(output)], cwd=tmp_path, env=dict(os.environ))
    assert check.returncode == 0 and check.stdout.startswith("GLIMMER_RUN: valid (ask, model glimmer)")
    # The standalone validator is a reader of the packet: it must refuse one that was altered.
    packet = json.loads(output.read_text())
    packet["tools"].append({"name": "Write", "error": False})
    altered = tmp_path / f"altered-{where}.json"
    altered.write_text(json.dumps(packet))
    check = cli(["validate", "--input", str(altered)], cwd=tmp_path, env=dict(os.environ))
    assert check.returncode == 3 and check.stdout.startswith("GLIMMER_RUN: refused (packet-invalid: ")


def test_the_script_reviews_a_linked_worktree_and_not_the_main_checkout(repo, fake, endpoint, tmp_path):
    linked = tmp_path / "linked"
    git(repo, "worktree", "add", "-q", str(linked), "-b", "feature")
    only_here = "def total(a, b):\n    return a - b  # only on the linked worktree's branch\n"
    (linked / "pricing.py").write_text(only_here)
    git(linked, "add", "-A")
    git(linked, "commit", "-q", "-m", "a commit the main checkout does not have")
    assert git(linked, "rev-parse", "HEAD") != git(repo, "rev-parse", "HEAD")
    output = tmp_path / "review.json"
    fake_dir = fake(answer=REVIEW_OK)
    proc = cli(["code-review", "--root", str(linked), "--base", "HEAD~1", "--output", str(output)], cwd=tmp_path,
               env=_cli_env(fake_dir, endpoint("ok")))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    packet = json.loads(output.read_text())
    assert packet["source"]["head"] == git(linked, "rev-parse", "HEAD")
    seen = json.loads((fake_dir / "seen.json").read_text())
    assert seen["pricing_py"] == only_here and "return a - b" in seen["prompt"]


def test_the_script_runs_with_only_a_staged_claude_and_git_on_path(repo, fake, endpoint, tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "git").symlink_to(shutil.which("git"))  # type: ignore[arg-type]
    fake_dir = fake(answer="OK")
    env = _cli_env(fake_dir, endpoint("ok"))
    env["PATH"] = f"{fake_dir}{os.pathsep}{tools}"
    assert shutil.which("claude", path=env["PATH"]) == str(fake_dir / "claude")
    assert sorted(os.listdir(tools)) == ["git"]
    output = tmp_path / "out.json"
    proc = cli(["ask", "--root", str(repo), "--output", str(output)], cwd=tmp_path, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads((fake_dir / "seen.json").read_text())["env"]["PATH"] == env["PATH"]


def test_issue_text_reaches_the_runner_as_data_and_nothing_in_it_runs(repo, fake, endpoint, tmp_path):
    # The text a here-document would have ended on, followed by a command. It arrives on a pipe,
    # exactly as `gh issue view ... | glimmer-run.py code-review ...` delivers it.
    marker = tmp_path / "ran-from-issue-text"
    hostile = f"Fix the total.\nCONTEXT\ntouch {marker}\n$(touch {marker})\n`touch {marker}`\n; touch {marker}\n"
    fake_dir = fake(answer=REVIEW_OK)
    output = tmp_path / "review.json"
    proc = cli(["code-review", "--root", str(repo), "--base", "HEAD~1", "--output", str(output)], cwd=tmp_path,
               env=_cli_env(fake_dir, endpoint("ok")), stdin=hostile)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not marker.exists()
    # It was handed to the model as the task context, every line of it, and nothing else happened.
    seen = json.loads((fake_dir / "seen.json").read_text())
    assert ".claude-run-input/context.md" in seen["prompt"]
    assert seen["context"] == hostile.strip()


def test_the_review_command_document_never_puts_issue_text_in_shell_source():
    document = (ROOT / ".claude" / "commands" / "glimmer" / "code_review.md").read_text()
    assert "<<" not in document, "a here-document can be ended by a line of the issue text"
    assert "| python3 scripts/glimmer-run.py code-review" in document
    grants = next(line for line in document.splitlines() if line.startswith("allowed-tools:"))
    for grant in ("rm ", "git ", "mktemp", "Write"):
        assert grant not in grants


def test_the_script_does_not_let_a_caller_choose_the_executable(repo, fake, endpoint, tmp_path):
    proc = cli(["ask", "--root", str(repo), "--output", str(tmp_path / "o.json"), "--claude", "/bin/true"],
               cwd=tmp_path, env=_cli_env(fake(answer="OK"), endpoint("ok")))
    assert proc.returncode == 2 and "--claude" in proc.stderr


def test_validate_prints_one_line_and_refuses_a_forged_model_id(repo, fake, endpoint, tmp_path):
    output = tmp_path / "out.json"
    assert cli(["ask", "--root", str(repo), "--output", str(output)], cwd=tmp_path,
               env=_cli_env(fake(answer="OK"), endpoint("ok"))).returncode == 0
    packet = json.loads(output.read_text())
    forged = "glimmer)\nGLIMMER_RUN: ok (forged"
    packet["model"].update(requested=forged, in_stream=forged)
    altered = tmp_path / "forged.json"
    altered.write_text(json.dumps(packet))
    check = cli(["validate", "--input", str(altered)], cwd=tmp_path, env=dict(os.environ))
    assert check.returncode == 3 and check.stdout.count("\n") == 1
    assert check.stdout.startswith("GLIMMER_RUN: refused (packet-invalid: ") and "forged" not in check.stdout


def test_the_script_refuses_by_name_and_writes_nothing(repo, fake, endpoint, tmp_path):
    output = tmp_path / "out.json"
    proc = cli(["ask", "--root", str(repo), "--output", str(output)], cwd=tmp_path,
               env=_cli_env(fake(actions=[{"tool": "Write"}], answer="DONE"), endpoint("ok")))
    assert proc.returncode == 3 and not output.exists()
    assert proc.stdout.startswith("GLIMMER_RUN: refused (tool-not-offered: ")
    assert proc.stderr.rstrip().endswith("GLIMMER_RUN_EXIT=3")
    for value in PLANTED.values():
        assert value not in proc.stdout + proc.stderr


def test_the_script_refuses_an_output_inside_the_checkout_before_sending_anything(repo, fake, endpoint, tmp_path):
    fake_dir = fake(answer="OK")
    proc = cli(["ask", "--root", str(repo), "--output", str(repo / "packet.json")], cwd=tmp_path,
               env=_cli_env(fake_dir, endpoint("ok")))
    assert proc.returncode == 3 and not (repo / "packet.json").exists()
    assert not (fake_dir / "seen.json").exists()  # the child was never started


def test_the_script_has_no_environment_override_for_the_loopback_check(repo, fake, tmp_path):
    env = _cli_env(fake(answer="OK"), "http://192.0.2.1:8000")
    env["GLIMMER_ALLOW_NON_LOOPBACK"] = "1"
    proc = cli(["ask", "--root", str(repo), "--output", str(tmp_path / "o.json")], cwd=tmp_path, env=env)
    assert proc.returncode == 3 and proc.stdout.startswith("GLIMMER_RUN: refused (endpoint-not-loopback: ")
    assert "192.0.2.1" not in proc.stdout + proc.stderr
