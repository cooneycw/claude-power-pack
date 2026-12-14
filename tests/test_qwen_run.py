"""Tests for read-only local Qwen runner (lib/qwen_run.py, scripts/qwen-run.py, #2062)."""
from __future__ import annotations

import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "qwen-run.py"
FAKE_TMPL = (ROOT / "controls" / "qwen-run" / "fake-qwen.py.tmpl").read_text(encoding="utf-8")
sys.path.insert(0, str(ROOT))

from lib import qwen_run  # noqa: E402


def _git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    proc = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return proc.stdout.strip()


def _make_repo(tmp_path: Path, name: str = "repo") -> Path:
    repo = tmp_path / name
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.invalid")
    (repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-qm", "base")
    return repo


def _make_fake_qwen(tmp_path: Path, scenario: dict, name: str = "fakeqwen") -> Path:
    d = tmp_path / name
    d.mkdir(exist_ok=True)
    exe = d / "qwen"
    exe.write_text(FAKE_TMPL.replace("{python}", sys.executable, 1), encoding="utf-8")
    exe.chmod(0o755)
    (d / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
    return d


class _StubOllama:
    def __init__(
        self,
        *,
        version_status: int = 200,
        version_body: bytes = b'{"version":"0.40.21"}',
        tags_status: int = 200,
        tags_body: bytes | None = None,
        models: list[str] | None = None,
    ) -> None:
        if tags_body is None:
            names = ["qwen4-code:latest", "qwen4:35b-a3b"] if models is None else models
            tags_body = json.dumps({"models": [{"name": m} for m in names]}).encode("utf-8")
        self._v_status = version_status
        self._v_body = version_body
        self._t_status = tags_status
        self._t_body = tags_body
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path.startswith("/api/version"):
                    status, body = outer._v_status, outer._v_body
                else:
                    status, body = outer._t_status, outer._t_body
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def port(self) -> int:
        return int(self.server.server_address[1])

    def __enter__(self) -> _StubOllama:
        self.thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.server.shutdown()


def _closed_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run_cli(
    args: list[str],
    *,
    stdin: str = "question\n",
    env: dict[str, str],
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        input=stdin,
        text=True,
        capture_output=True,
        env=env,
        cwd=cwd or ROOT,
        check=False,
        timeout=30,
    )


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_ask_succeeds_withholds_endpoint_and_filters_child_env(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    fake_dir = _make_fake_qwen(
        tmp_path, {"actions": [{"tool": "read_file"}], "answer": "Safe read-only answer."}
    )
    out = tmp_path / "packet.json"
    marker = "secret-qwen-userinfo-marker"
    with _StubOllama() as stub:
        endpoint = f"http://user:{marker}@127.0.0.1:{stub.port}"
        env = {
            "PATH": f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(tmp_path / "home"),
            "QWEN_OLLAMA_URL": endpoint,
            "QWEN_MODEL": "qwen4-code:latest",
            "QWEN_FORCE_SANDBOX": "0",
            "ANTHROPIC_API_KEY": "sk-ant-never-leak",
            "OPENAI_API_KEY": "sk-openai-never-leak",
            "GH_TOKEN": "ghp_never_leak",
        }
        (tmp_path / "home").mkdir()
        proc = _run_cli(
            ["ask", "--root", str(repo), "--file", "app.py", "--output", str(out)],
            stdin="What does app.py do?\n",
            env=env,
            cwd=tmp_path,
        )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "QWEN_RUN: answered;" in proc.stdout
    assert "local-only (no-web)" in proc.stdout
    combined = proc.stdout + proc.stderr + out.read_text(encoding="utf-8")
    assert marker not in combined
    assert f"127.0.0.1:{stub.port}" not in combined

    pkt = json.loads(out.read_text(encoding="utf-8"))
    assert pkt["schema"] == "qwen-run/1"
    assert pkt["model"] == "qwen4-code:latest"
    assert pkt["server"] == "configured QWEN_OLLAMA_URL (value withheld)"
    assert pkt["network"] == "local-only (no-web)"
    assert pkt["provenance"] == "local-ollama-advisory"
    assert pkt["read_only_proof"]["checkout_unchanged"] is True
    assert pkt["read_only_proof"]["snapshot_unchanged"] is True
    assert (out.stat().st_mode & 0o777) == 0o600

    # Verify child env allowlist stripped all unrelated credentials.
    rec = json.loads((fake_dir / "record.json").read_text(encoding="utf-8"))
    for secret_var in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GH_TOKEN", "QWEN_OLLAMA_URL"):
        assert secret_var not in rec["env"]
    assert "--bare" in rec["argv"]
    assert "--chat-recording=false" in rec["argv"]
    assert "--approval-mode" in rec["argv"] and "plan" in rec["argv"]

    # Validate subcommand accepts the packet cleanly.
    val = _run_cli(["validate", "--input", str(out)], env=env)
    assert val.returncode == 0 and "QWEN_RUN: packet valid" in val.stdout


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_unreachable_server_and_missing_model_fail_fast_and_withhold_url(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    fake_dir = _make_fake_qwen(tmp_path, {"answer": "NEVER"})
    home = tmp_path / "home"
    home.mkdir()
    marker = "secret-unreachable-2062"

    # 1. Unreachable server fails fast (< 3s) without launching qwen or leaking URL.
    closed = _closed_port()
    ep_closed = f"http://user:{marker}@127.0.0.1:{closed}"
    env_closed = {
        "PATH": f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "HOME": str(home),
        "QWEN_OLLAMA_URL": ep_closed,
        "QWEN_MODEL": "qwen4-code:latest",
    }
    t0 = time.monotonic()
    p1 = _run_cli(
        ["ask", "--root", str(repo), "--output", str(tmp_path / "p1.json"), "--health-timeout", "2"],
        env=env_closed,
    )
    elapsed = time.monotonic() - t0
    assert p1.returncode == 3
    assert elapsed < 4.0, f"unreachable refusal took too long: {elapsed:.2f}s"
    assert "Ollama server is unreachable" in p1.stderr
    assert marker not in (p1.stdout + p1.stderr)
    assert f"127.0.0.1:{closed}" not in (p1.stdout + p1.stderr)
    assert not (fake_dir / "record.json").exists(), "qwen must not launch when server is unreachable"

    # 2. Missing model fails fast by name, lists served models, withholds URL.
    with _StubOllama(models=["qwen4:35b-a3b"]) as stub:
        ep = f"http://user:{marker}@127.0.0.1:{stub.port}"
        env_miss = {**env_closed, "QWEN_OLLAMA_URL": ep, "QWEN_MODEL": "qwen-missing:latest"}
        p2 = _run_cli(
            ["ask", "--root", str(repo), "--output", str(tmp_path / "p2.json")],
            env=env_miss,
        )
    assert p2.returncode == 3
    assert "model 'qwen-missing:latest' is missing" in p2.stderr
    assert "qwen4:35b-a3b" in p2.stderr
    assert marker not in (p2.stdout + p2.stderr)
    assert f"127.0.0.1:{stub.port}" not in (p2.stdout + p2.stderr)

    # 3. Malformed /api/tags JSON fails closed under PYTHONOPTIMIZE=1.
    with _StubOllama(tags_body=b'{"models": [null, {"name": 42}]}') as stub:
        ep = f"http://user:{marker}@127.0.0.1:{stub.port}"
        env_bad = {**env_closed, "QWEN_OLLAMA_URL": ep, "PYTHONOPTIMIZE": "1"}
        p3 = _run_cli(
            ["ask", "--root", str(repo), "--output", str(tmp_path / "p3.json")],
            env=env_bad,
        )
    assert p3.returncode == 3
    assert "malformed model entry" in p3.stderr
    assert marker not in (p3.stdout + p3.stderr)


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_code_review_validates_findings_schema_and_refuses_dirty_checkout(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    _git(repo, "checkout", "-qb", "feature")
    (repo / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "introduce bug")

    review_answer = (
        "## Findings\n\n"
        "### [HIGH] add subtracts instead of adding\n\n"
        "- Kind: correctness\n"
        "- File: app.py:2\n"
        "- Issue: `add(a, b)` returns `a - b` instead of `a + b`.\n"
        "- Suggestion: Restore `return a + b`.\n"
    )
    fake_dir = _make_fake_qwen(tmp_path, {"actions": [{"tool": "read_file"}], "answer": review_answer})
    home = tmp_path / "home"
    home.mkdir()
    with _StubOllama() as stub:
        env = {
            "PATH": f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(home),
            "QWEN_OLLAMA_URL": f"http://127.0.0.1:{stub.port}",
            "QWEN_FORCE_SANDBOX": "0",
        }
        out = tmp_path / "review.json"
        proc = _run_cli(
            ["code-review", "--root", str(repo), "--base", "main", "--output", str(out)],
            stdin="Issue: ensure add sums inputs.\n",
            env=env,
        )
        assert proc.returncode == 0, proc.stderr
        pkt = json.loads(out.read_text(encoding="utf-8"))
        assert qwen_run.validate_findings_format(pkt["answer"])
        assert qwen_run.validate_findings_format("## Findings\n\nNone - no defects found.\n")
        # Same heading anchor checked by scripts/counter-model-receipt.py.
        assert re.search(r"^## Findings[ \t]*$", pkt["answer"], re.M)
        assert pkt["source"]["base"] == "main" and pkt["source"]["patch_sha256"]

        # Dirty checkout is refused for code-review.
        (repo / "app.py").write_text("dirty\n", encoding="utf-8")
        p_dirty = _run_cli(
            ["code-review", "--root", str(repo), "--base", "main", "--output", str(tmp_path / "dirty.json")],
            stdin="context\n",
            env=env,
        )
        assert p_dirty.returncode == 3
        assert "uncommitted or untracked" in p_dirty.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_scratch_and_output_physical_first_and_lexical_containment(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    sub = repo / "sub"
    sub.mkdir()
    alias = tmp_path / "alias-to-sub"
    alias.symlink_to(sub, target_is_directory=True)

    # Physical-first check catches `alias/..` (normpath collapses to tmp_path, realpath lands inside repo!).
    with pytest.raises(qwen_run.Refused, match="inside the checkout"):
        qwen_run.scratch_parent(repo, parent_env={"TMPDIR": f"{alias}/.."})
    with pytest.raises(qwen_run.Refused, match="inside the checkout"):
        qwen_run.scratch_parent(repo, parent_env={"TMPDIR": str(repo / ".git")})

    # When cwd is inside repo and no safe fallback exists, scratch_parent refuses WITHOUT probing cwd!
    before_mtime = repo.stat().st_mtime_ns
    old_cwd = os.getcwd()
    try:
        os.chdir(repo)
        with pytest.raises(qwen_run.Refused, match="no safe writable scratch directory"):
            qwen_run.scratch_parent(repo, parent_env={}, fallbacks=())
    finally:
        os.chdir(old_cwd)
    assert repo.stat().st_mtime_ns == before_mtime

    # Output path inside checkout, git dir, or via symlink alias is refused.
    for bad_out in (repo / "out.json", repo / ".git" / "out.json", alias / "out.json"):
        with pytest.raises(qwen_run.Refused, match="inside the checkout"):
            qwen_run.check_output(bad_out, repo)


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_read_only_layers_refuse_planted_write_and_stream_violations(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    with _StubOllama() as stub:
        ep = f"http://127.0.0.1:{stub.port}"
        # 1. Policy layer disabled + planted write -> observation layer still refuses!
        fake_w = _make_fake_qwen(
            tmp_path,
            {
                "actions": [
                    {
                        "tool": "read_file",
                        "write_path": str(repo / "app.py"),
                        "ignore_policy": True,
                        "content": "MUTATED",
                    }
                ],
                "answer": "WROTE",
            },
            name="fake-write",
        )
        plan = qwen_run.Plan(
            command="ask",
            root=repo,
            prompt_text="question",
            qwen=str(fake_w / "qwen"),
            endpoint=ep,
            model="qwen4-code:latest",
            layers=frozenset({"observation", "stream"}),
        )
        with pytest.raises(qwen_run.Refused, match="source checkout changed"):
            qwen_run.run(plan, parent_env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)})
        assert (repo / "app.py").read_text(encoding="utf-8") == "MUTATED"
        _git(repo, "checkout", "--", "app.py")

        # 2. Stream layer catches completed non-read tool even with observation layer removed.
        fake_nr = _make_fake_qwen(
            tmp_path,
            {"actions": [{"tool": "write_file", "ignore_policy": True, "is_error": False}], "answer": "OK"},
            name="fake-nonread",
        )
        plan_nr = qwen_run.Plan(
            command="ask",
            root=repo,
            prompt_text="question",
            qwen=str(fake_nr / "qwen"),
            endpoint=ep,
            model="qwen4-code:latest",
            layers=frozenset({"stream"}),
        )
        with pytest.raises(qwen_run.Refused, match="write_file: non-read tool completed"):
            qwen_run.run(plan_nr, parent_env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)})


def test_parse_stream_hardening_and_recursion_error_under_pythonoptimize() -> None:
    # Deeply nested JSON must raise Refused (not RecursionError).
    deep = "[" * 5000 + "]" * 5000
    with pytest.raises(qwen_run.Refused, match="not valid JSON lines"):
        qwen_run.parse_stream(deep, expected_model="qwen4-code:latest")

    # Model mismatch refused.
    stream_mismatch = "\n".join(
        [
            json.dumps(
                {
                    "type": "system",
                    "subtype": "init",
                    "session_id": "s1",
                    "model": "other-model:latest",
                    "permission_mode": "plan",
                }
            ),
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "session_id": "s1",
                    "is_error": False,
                    "result": "ok",
                }
            ),
        ]
    )
    with pytest.raises(qwen_run.Refused, match="does not match requested"):
        qwen_run.parse_stream(stream_mismatch, expected_model="qwen4-code:latest")

    # Unfinished tool call refused.
    stream_unfinished = "\n".join(
        [
            json.dumps(
                {
                    "type": "system",
                    "subtype": "init",
                    "session_id": "s1",
                    "model": "qwen4-code:latest",
                    "permission_mode": "plan",
                }
            ),
            json.dumps(
                {
                    "type": "assistant",
                    "session_id": "s1",
                    "message": {
                        "model": "qwen4-code:latest",
                        "content": [{"type": "tool_use", "id": "t1", "name": "read_file", "input": {}}],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "session_id": "s1",
                    "is_error": False,
                    "result": "ok",
                }
            ),
        ]
    )
    with pytest.raises(qwen_run.Refused, match="never finished"):
        qwen_run.parse_stream(stream_unfinished, expected_model="qwen4-code:latest")


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_missing_qwen_binary_and_receipt_and_bad_timeout_refused(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    assert shutil.which("qwen", path=str(empty_bin)) is None
    env = {"PATH": str(empty_bin), "HOME": str(tmp_path)}

    # Missing qwen refused cleanly.
    with pytest.raises(qwen_run.Refused, match="qwen CLI not found"):
        qwen_run.resolve_qwen(None, env)

    # --receipt refused by name before anything runs.
    p_rec = _run_cli(["ask", "--root", str(repo), "--output", str(tmp_path / "r.json"), "--receipt"], env=env)
    assert p_rec.returncode == 3 and "--receipt:" in p_rec.stderr

    # Non-finite --health-timeout nan refused.
    p_nan = _run_cli(
        ["ask", "--root", str(repo), "--output", str(tmp_path / "n.json"), "--health-timeout", "nan"], env=env
    )
    assert p_nan.returncode == 3 and "finite" in p_nan.stderr

    # --file traversal refused.
    with pytest.raises(qwen_run.Refused, match="invalid --file path"):
        qwen_run._validate_context_files(("../secret.txt",))


def test_qwen_ask_code_review_and_help_command_docs_contract() -> None:
    ask_doc = (ROOT / ".claude/commands/qwen/ask.md").read_text(encoding="utf-8")
    rev_doc = (ROOT / ".claude/commands/qwen/code_review.md").read_text(encoding="utf-8")
    help_doc = (ROOT / ".claude/commands/qwen/help.md").read_text(encoding="utf-8")

    assert "qwen-run.py ask" in ask_doc and "no-web" in ask_doc and "value withheld" in ask_doc
    assert "qwen-run.py code-review" in rev_doc and "## Findings" in rev_doc and "no-web" in rev_doc
    assert "/qwen:ask" in help_doc and "/qwen:code_review" in help_doc
