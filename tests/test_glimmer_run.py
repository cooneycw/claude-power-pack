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
import socket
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
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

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
        elif isinstance(node, ast.Import):
            assert not any(alias.name == "lib.claude_run" for alias in node.names), "import the names, not the module"
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "claude_run":
            names.add(node.attr)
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


@pytest.mark.parametrize("url", ["http://192.0.2.1:8000", "http://example.invalid:8000", "http://0.0.0.0:8000"])
def test_a_non_loopback_address_is_refused_and_never_echoed(url: str):
    with pytest.raises(glimmer_run.Refused) as caught:
        glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": url}, allow_non_loopback=False)
    assert str(caught.value).startswith("endpoint-not-loopback: ")
    assert url not in str(caught.value) and url.split("//")[1].split(":")[0] not in str(caught.value)


def test_a_name_counts_as_loopback_only_if_every_address_it_resolves_to_is(monkeypatch):
    def resolver(addresses):
        return lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in addresses]

    monkeypatch.setattr(socket, "getaddrinfo", resolver(["127.0.0.1"]))
    pinned = glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": "http://localhost:8000"}, allow_non_loopback=False)
    # The name is replaced by the address it resolved to, so the preflight and the child cannot differ.
    assert pinned.loopback is True and pinned.host == "127.0.0.1" and pinned.base_url == "http://127.0.0.1:8000"
    for addresses in (["192.0.2.7"], ["127.0.0.1", "192.0.2.7"], []):
        monkeypatch.setattr(socket, "getaddrinfo", resolver(addresses))
        with refused("endpoint-not-loopback"):
            glimmer_run.resolve_endpoint({"GLIMMER_BASE_URL": "http://localhost:8000"}, allow_non_loopback=False)


def test_the_override_is_a_flag_not_an_environment_variable():
    env = {"GLIMMER_BASE_URL": "http://192.0.2.1:8000", "GLIMMER_ALLOW_NON_LOOPBACK": "1",
           "ALLOW_NON_LOOPBACK": "1"}
    with refused("endpoint-not-loopback"):
        glimmer_run.resolve_endpoint(env, allow_non_loopback=False)
    assert glimmer_run.resolve_endpoint(env, allow_non_loopback=True).loopback is False


@pytest.mark.parametrize("url", [
    "ftp://127.0.0.1:1", "http://user:pw@127.0.0.1:1", "http://127.0.0.1:1/v1", "http://127.0.0.1:1?x=1",
    "http://127.0.0.1:notaport", "127.0.0.1:8000",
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


def test_preflight_returns_the_served_ids(endpoint):
    assert glimmer_run.preflight(_endpoint(endpoint("ok")), "glimmer", 3.0) == ["glimmer"]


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


def test_a_model_list_that_contains_the_endpoint_address_is_refused(endpoint):
    url = endpoint("echo")
    with pytest.raises(glimmer_run.Refused) as caught:
        glimmer_run.preflight(_endpoint(url), "glimmer", 3.0)
    assert str(caught.value).startswith("endpoint-echo: ") and url not in str(caught.value)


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
    assert parsed["answer"].strip() and parsed["attempted_refused"] == []
    assert {tool["name"] for tool in parsed["tools"]} <= glimmer_run.READ_ONLY_TOOLS


def test_a_captured_run_where_the_model_tried_to_write_and_was_refused_is_accepted():
    text, session = _captured("live.write-refused")
    parsed = glimmer_run.parse_stream(text, model="glimmer", session_id=session)
    # Judged by the result, not the attempt: every one of these was answered with an error.
    assert {"Write", "Bash", "Edit"} <= set(parsed["attempted_refused"])
    assert all(tool["error"] for tool in parsed["tools"] if tool["name"] not in glimmer_run.READ_ONLY_TOOLS)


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
    with refused("tools-not-read-only"):
        glimmer_run.parse_stream(text, model="glimmer", session_id=session)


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
    fake_dir = fake(actions=[{"tool": "Read"}], answer="It returns a * b.")
    packet = run(repo, parent_env(fake_dir, url))
    glimmer_run.validate_packet(packet)
    assert packet["schema"] == "glimmer-run/1" and packet["answer"] == "It returns a * b."
    assert packet["network"] == "local endpoint, unattested"
    assert packet["model"] == {"requested": "glimmer", "served_ids": ["glimmer"], "in_stream": "glimmer"}
    assert packet["endpoint"] == {"label": "GLIMMER_BASE_URL (value withheld)", "loopback": True,
                                  "non_loopback_override": False}
    proof = packet["read_only_proof"]
    assert proof["sandbox"] is False and "neither of them a sandbox" in proof["statement"]
    assert "would not be seen by the fingerprints" in proof["statement"]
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


def test_a_write_the_harness_refused_is_recorded_and_the_run_is_answered(repo, fake, endpoint):
    fake_dir = fake(actions=[{"tool": "Write", "error": True}], answer="I could not write.")
    packet = run(repo, parent_env(fake_dir, endpoint("ok")))
    assert packet["attempted_refused"] == ["Write"]


@pytest.mark.parametrize("content", ["command exited with status 1", "Permission denied", ""])
def test_a_non_read_tool_that_errored_for_another_reason_may_have_run_and_refuses(repo, fake, endpoint, content):
    fake_dir = fake(actions=[{"tool": "Bash", "error": True, "content": content}], answer="It failed.")
    with refused("non-read-tool-unproven"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


@pytest.mark.parametrize("arguments", [{"file_path": "/etc/hostname"}, {"file_path": "../../outside.txt"},
                                       {"path": "/"}, {"pattern": "/etc/*"}])
def test_a_read_outside_the_snapshot_refuses(repo, fake, endpoint, arguments):
    fake_dir = fake(actions=[{"tool": "Read" if "file_path" in arguments else "Glob", "input": arguments}])
    with refused("read-outside-snapshot"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_a_read_inside_the_snapshot_is_accepted(repo, fake, endpoint):
    fake_dir = fake(actions=[{"tool": "Read", "input": {"file_path": "pricing.py"}},
                             {"tool": "Glob", "input": {"pattern": "**/*.py"}}], answer="OK")
    assert len(run(repo, parent_env(fake_dir, endpoint("ok")))["tools"]) == 2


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


def test_an_answer_containing_the_endpoint_address_is_refused(repo, fake, endpoint):
    url = endpoint("ok")
    fake_dir = fake(answer=f"The endpoint is {url}")
    with pytest.raises(glimmer_run.Refused) as caught:
        run(repo, parent_env(fake_dir, url))
    assert str(caught.value).startswith("endpoint-echo: ") and url not in str(caught.value)


def test_a_servers_error_message_never_carries_the_endpoint_address_out(repo, fake, endpoint):
    url = endpoint("ok")
    fake_dir = fake(api_error={"status": 400, "message": f"bad request to {url}/v1/messages"})
    with pytest.raises(glimmer_run.Refused) as caught:
        run(repo, parent_env(fake_dir, url))
    assert str(caught.value).startswith("api-error: ") and "[endpoint withheld]" in str(caught.value)
    assert url not in str(caught.value) and url.split("//")[1] not in str(caught.value)


def test_the_whole_process_group_is_stopped_not_only_the_leader(tmp_path):
    marker = tmp_path / "descendant.pid"
    script = tmp_path / "leader.py"
    script.write_text(
        "import subprocess, sys\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(marker)!r}, 'w').write(str(child.pid))\n"
        "print('leader exits; the descendant keeps the pipes open', flush=True)\n"
    )
    with refused("timeout"):
        glimmer_run.run_child([sys.executable, str(script)], cwd=tmp_path, env={"PATH": os.environ["PATH"]},
                              stdin_bytes=b"", timeout=2.0)
    pid = int(marker.read_text())
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        pytest.fail("a descendant of the child outlived the refusal")


@pytest.mark.parametrize("tool", ["Write", "Edit", "Bash", "NotebookEdit", "SomeUnknownTool"])
def test_a_completed_non_read_tool_refuses_the_run(repo, fake, endpoint, tool: str):
    fake_dir = fake(actions=[{"tool": tool}], answer="DONE")
    with refused("non-read-tool-completed"):
        run(repo, parent_env(fake_dir, endpoint("ok")))


def test_a_write_into_the_checkout_by_a_broken_child_refuses_the_run(repo, fake, endpoint):
    planted = repo / "planted-by-child.txt"
    fake_dir = fake(mutate=str(planted), answer="OK")
    with refused("source-changed"):
        run(repo, parent_env(fake_dir, endpoint("ok")))
    assert planted.exists()  # the precondition really happened; the refusal is not vacuous


def test_the_snapshot_is_read_only_to_the_child(repo, fake, endpoint):
    fake_dir = fake(actions=[{"tool": "Read", "perform_write": "planted-in-snapshot.txt"}], answer="OK")
    if os.geteuid() == 0:
        # Mode bits do not stop uid 0, so the write lands and the second layer has to catch it.
        with refused("snapshot-changed"):
            run(repo, parent_env(fake_dir, endpoint("ok")))
    else:
        run(repo, parent_env(fake_dir, endpoint("ok")))  # the write fails inside the 0500 snapshot


@pytest.mark.parametrize("behaviour, name", [
    ({"model": "some-other-model"}, "model-mismatch"),
    ({"api_error": {"status": 400, "message": "Unsupported reasoning_effort: max."}}, "api-error"),
    ({"thrash": True}, "context-thrashing"),
    ({"drop_result": True}, "stream-incomplete"),
    ({"echo_token": True}, "credential-echo"),
    ({"offer_tools": ["Read", "Write"]}, "tools-not-read-only"),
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
    fake_dir = fake(actions=[{"tool": "Read"}], answer=REVIEW_OK)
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
    # The shorter shape /claude:code_review asks for is not this contract.
    ("## Findings\n\n### [HIGH] total multiplies\n- Location: `pricing.py:2`\n- Kind: correctness\n"
     "- Detail: wrong operator.\n- Fix: undo.\n", "review-missing-red-cases"),
])
def test_a_review_answer_outside_the_contract_refuses_by_name(repo, fake, endpoint, answer: str, name: str):
    fake_dir = fake(answer=answer)
    with refused(name):
        run(repo, parent_env(fake_dir, endpoint("ok")), "code-review")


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
    packet = run(repo, parent_env(fake(actions=[{"tool": "Write", "error": True}], answer="OK"), endpoint("ok")))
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
        lambda p: p.__setitem__("attempted_refused", []),
        lambda p: p["model"].__setitem__("in_stream", "some-other-model"),
        lambda p: p["model"].__setitem__("served_ids", "not-glimmer-but-contains-glimmer"),
        lambda p: p["endpoint"].__setitem__("non_loopback_override", True),
        lambda p: p.__setitem__("source", {}),
        lambda p: p["source"].__setitem__("head", "not-a-commit"),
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
    monkeypatch.setattr(glimmer_run, "preflight", lambda endpoint, model, timeout: [model])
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


def test_the_script_reviews_a_linked_worktree(repo, fake, endpoint, tmp_path):
    linked = tmp_path / "linked"
    git(repo, "worktree", "add", "-q", str(linked), "-b", "feature")
    output = tmp_path / "review.json"
    proc = cli(["code-review", "--root", str(linked), "--base", "HEAD~1", "--output", str(output)], cwd=tmp_path,
               env=_cli_env(fake(answer=REVIEW_OK), endpoint("ok")))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(output.read_text())["review"]["validated"] is True


def test_the_script_refuses_by_name_and_writes_nothing(repo, fake, endpoint, tmp_path):
    output = tmp_path / "out.json"
    proc = cli(["ask", "--root", str(repo), "--output", str(output)], cwd=tmp_path,
               env=_cli_env(fake(actions=[{"tool": "Write"}], answer="DONE"), endpoint("ok")))
    assert proc.returncode == 3 and not output.exists()
    assert proc.stdout.startswith("GLIMMER_RUN: refused (non-read-tool-completed: ")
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
