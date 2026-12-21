"""Tests for read-only local Qwen runner (lib/qwen_run.py, scripts/qwen-run.py, #2062)."""
from __future__ import annotations

import http.server
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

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
        version_delay: float = 0.0,
        tags_delay: float = 0.0,
    ) -> None:
        if tags_body is None:
            names = ["qwen4-code:latest", "qwen4:35b-a3b"] if models is None else models
            tags_body = json.dumps({"models": [{"name": m} for m in names]}).encode("utf-8")
        self._v_status = version_status
        self._v_body = version_body
        self._t_status = tags_status
        self._t_body = tags_body
        self._v_delay = version_delay
        self._t_delay = tags_delay
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path.startswith("/api/version"):
                    if outer._v_delay > 0:
                        time.sleep(outer._v_delay)
                    status, body = outer._v_status, outer._v_body
                else:
                    if outer._t_delay > 0:
                        time.sleep(outer._t_delay)
                    status, body = outer._t_status, outer._t_body
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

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


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_endpoint_redaction_past_truncation_and_across_all_outputs(tmp_path: Path) -> None:
    # 1. Direct redaction covers URL, netloc, host:port, case-insensitive hostname, and userinfo.
    ep = "http://secretuser:pw%23marker@OLLAMA.SECRET.INTERNAL:11434"
    lbl = "configured QWEN_OLLAMA_URL (value withheld)"
    raw = (
        f"url={ep} upper=OLLAMA.SECRET.INTERNAL:11434 lower=ollama.secret.internal "
        "mixed=Ollama.Secret.Internal user=secretuser enc=pw%23marker dec=pw#marker"
    )
    redacted = qwen_run._redact_endpoint(raw, ep, lbl)
    for forbidden in (
        "secretuser",
        "pw%23marker",
        "pw#marker",
        "ollama.secret.internal",
        "OLLAMA.SECRET.INTERNAL",
        "Ollama.Secret.Internal",
        ":11434",
    ):
        assert forbidden not in redacted, redacted
    assert lbl in redacted
    # Idempotent even when endpoint uses localhost and label mentions localhost.
    lbl_local = "default localhost Ollama (value withheld)"
    assert qwen_run._redact_endpoint(lbl_local, "http://localhost:11434", lbl_local) == lbl_local

    # Malformed endpoint URL ValueError emits withheld-value Refused without echoing endpoint.
    for bad_ep in ("http://secretuser:pw-bad@host.invalid:notaport", "http://[::1"):
        with pytest.raises(qwen_run.Refused) as exc_info:
            qwen_run._resolve_endpoint(
                qwen_run.Plan(command="ask", root=tmp_path, prompt_text="q", endpoint=bad_ep),
                {},
            )
        assert "value withheld" in str(exc_info.value)
        assert "pw-bad" not in str(exc_info.value)
        assert "notaport" not in str(exc_info.value)

    # 2. End-to-end: stderr echoes endpoint both early AND past byte 300; source.root & answer redact secrets.
    pw = "super-secret-pw-2062"
    repo = _make_repo(tmp_path, name=f"repo-{pw}")
    home = tmp_path / "home"
    home.mkdir()
    with _StubOllama(models=["qwen4-code:latest", f"qwen-leak-{pw}:latest"]) as stub:
        endpoint = f"http://secretuser:{pw}@127.0.0.1:{stub.port}"
        # 2a. Non-zero exit with secret straddling and past byte 300 in stderr.
        fake_err = _make_fake_qwen(
            tmp_path,
            {
                "exit_code": 1,
                "stderr": (
                    f"early {endpoint} " + ("x" * 290) + f" tail http://127.0.0.1:{stub.port} {pw} secretuser"
                ),
            },
            name="fake-err",
        )
        env_err = {
            "PATH": f"{fake_err}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(home),
            "QWEN_OLLAMA_URL": endpoint,
            "QWEN_MODEL": "qwen4-code:latest",
            "QWEN_FORCE_SANDBOX": "0",
        }
        p_err = _run_cli(["ask", "--root", str(repo), "--output", str(tmp_path / "err.json")], env=env_err)
        assert p_err.returncode == 3
        for forbidden in (pw, "secretuser", f"127.0.0.1:{stub.port}"):
            assert forbidden not in (p_err.stdout + p_err.stderr)

        # 2b. Missing-model refusal redacts secret even if echoed in server's /api/tags model list.
        env_miss = {**env_err, "QWEN_MODEL": "missing:latest"}
        p_miss = _run_cli(["ask", "--root", str(repo), "--output", str(tmp_path / "miss.json")], env=env_miss)
        assert p_miss.returncode == 3
        assert pw not in (p_miss.stdout + p_miss.stderr)

        # 2c. Successful run redacts secret echoed in answer, session_id, source.root, and distinct tool IDs.
        fake_echo = _make_fake_qwen(
            tmp_path,
            {
                "session_id": f"sess-{pw}-127.0.0.1:{stub.port}",
                "actions": [
                    {"tool": "read_file", "id": f"call-{endpoint}"},
                    {"tool": "glob", "id": f"call-127.0.0.1:{stub.port}"},
                ],
                "answer": f"Connected to {endpoint} as secretuser with {pw} at 127.0.0.1:{stub.port}",
            },
            name="fake-echo",
        )
        out_ok = tmp_path / "ok.json"
        env_ok = {
            **env_err,
            "PATH": f"{fake_echo}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        p_ok = _run_cli(["ask", "--root", str(repo), "--output", str(out_ok)], env=env_ok)
        assert p_ok.returncode == 0, p_ok.stderr
        combined = p_ok.stdout + p_ok.stderr + out_ok.read_text(encoding="utf-8")
        for forbidden in (pw, "secretuser", f"127.0.0.1:{stub.port}"):
            assert forbidden not in combined
        pkt_ok = json.loads(out_ok.read_text(encoding="utf-8"))
        qwen_run.validate_packet(pkt_ok)
        tool_ids = [t["id"] for t in pkt_ok["tools"]]
        assert len(tool_ids) == 2 and len(set(tool_ids)) == 2
        val_ok = _run_cli(["validate", "--input", str(out_ok)], env=env_ok)
        assert val_ok.returncode == 0, val_ok.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_source_fingerprint_detects_mode_untracked_and_git_metadata_in_repo_and_worktree(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path)
    pkg_dir = repo / "pkg"
    pkg_dir.mkdir()
    (pkg_dir / "mod.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "pkg/mod.py")
    _git(repo, "commit", "-qm", "add pkg")
    untracked = repo / "scratch.txt"
    untracked.write_text("v1\n", encoding="utf-8")
    empty_dir = repo / "empty_dir"
    empty_dir.mkdir()

    # Minimal git-init templates (e.g. CI containers) may omit .git/description or
    # .git/info/exclude; seed them explicitly before capturing the baseline fingerprint.
    (repo / ".git" / "info").mkdir(parents=True, exist_ok=True)
    if not (repo / ".git" / "description").exists():
        (repo / ".git" / "description").write_text("initial description\n", encoding="utf-8")
    if not (repo / ".git" / "info" / "exclude").exists():
        (repo / ".git" / "info" / "exclude").write_text("# initial exclude\n", encoding="utf-8")

    # Normalize modes explicitly so transitions are discriminating even under umask 077.
    os.chmod(repo, 0o755)
    os.chmod(pkg_dir, 0o755)
    os.chmod(empty_dir, 0o755)
    os.chmod(repo / "app.py", 0o644)
    os.chmod(untracked, 0o644)
    assert stat.S_IMODE(repo.stat().st_mode) == 0o755
    assert stat.S_IMODE(pkg_dir.stat().st_mode) == 0o755
    assert stat.S_IMODE(empty_dir.stat().st_mode) == 0o755
    assert stat.S_IMODE((repo / "app.py").stat().st_mode) == 0o644
    assert stat.S_IMODE(untracked.stat().st_mode) == 0o644

    base_fp = qwen_run.source_fingerprint(repo)
    assert qwen_run.source_fingerprint(repo) == base_fp

    # 1. Tracked file mode change (0644 -> 0600) must change fingerprint.
    os.chmod(repo / "app.py", 0o600)
    try:
        assert qwen_run.source_fingerprint(repo) != base_fp
    finally:
        os.chmod(repo / "app.py", 0o644)
    assert qwen_run.source_fingerprint(repo) == base_fp

    # 1b. Directory mode changes on checkout root, tracked parent dir, and empty dir (0755 -> 0700).
    for target_dir in (repo, pkg_dir, empty_dir):
        os.chmod(target_dir, 0o700)
        try:
            assert qwen_run.source_fingerprint(repo) != base_fp, f"dir mode change missed: {target_dir}"
        finally:
            os.chmod(target_dir, 0o755)
        assert qwen_run.source_fingerprint(repo) == base_fp

    # 1c. Unreadable write-only regular file (0200) and unreadable untracked dir (0300) fail closed.
    if os.geteuid() != 0:
        os.chmod(untracked, 0o200)
        try:
            with pytest.raises(qwen_run.Refused, match="cannot read file"):
                qwen_run.source_fingerprint(repo)
        finally:
            os.chmod(untracked, 0o644)
        assert qwen_run.source_fingerprint(repo) == base_fp

        unreadable_dir = repo / "unreadable_dir"
        unreadable_dir.mkdir()
        os.chmod(unreadable_dir, 0o300)
        try:
            with pytest.raises(qwen_run.Refused, match="cannot traverse checkout directory"):
                qwen_run.source_fingerprint(repo)
        finally:
            os.chmod(unreadable_dir, 0o755)
            unreadable_dir.rmdir()
        assert qwen_run.source_fingerprint(repo) == base_fp

    # 2. Existing untracked file content mutation must change fingerprint.
    untracked.write_text("v2\n", encoding="utf-8")
    assert qwen_run.source_fingerprint(repo) != base_fp
    untracked.write_text("v1\n", encoding="utf-8")
    assert qwen_run.source_fingerprint(repo) == base_fp

    # 3. .git/description and .git/info/exclude mutations must change fingerprint.
    for rel in (".git/description", ".git/info/exclude"):
        meta_file = repo / rel
        orig = meta_file.read_bytes()
        try:
            meta_file.write_bytes(orig + b"\n# mutated\n")
            assert qwen_run.source_fingerprint(repo) != base_fp, f"{rel} mutation missed"
        finally:
            meta_file.write_bytes(orig)
        assert qwen_run.source_fingerprint(repo) == base_fp

    # 4. Linked worktree: detects common .git metadata, worktree gitdir, mode, and untracked changes.
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "wt-branch", str(wt))
    wt_untracked = wt / "note.txt"
    wt_untracked.write_text("alpha\n", encoding="utf-8")
    wt_fp = qwen_run.source_fingerprint(wt)
    assert qwen_run.source_fingerprint(wt) == wt_fp

    # Mutate common .git/description from outside.
    desc = repo / ".git" / "description"
    orig_desc = desc.read_bytes()
    try:
        desc.write_bytes(orig_desc + b"\n# wt-mutated\n")
        assert qwen_run.source_fingerprint(wt) != wt_fp
    finally:
        desc.write_bytes(orig_desc)
    assert qwen_run.source_fingerprint(wt) == wt_fp

    # Mutate worktree-specific metadata file.
    wt_gitdir = Path(_git(wt, "rev-parse", "--absolute-git-dir"))
    marker_file = wt_gitdir / "extra-meta"
    try:
        marker_file.write_text("touched\n", encoding="utf-8")
        assert qwen_run.source_fingerprint(wt) != wt_fp
    finally:
        marker_file.unlink(missing_ok=True)
    assert qwen_run.source_fingerprint(wt) == wt_fp

    # Mutate existing untracked file in worktree.
    wt_untracked.write_text("beta\n", encoding="utf-8")
    assert qwen_run.source_fingerprint(wt) != wt_fp


def test_parse_stream_strict_model_identity_and_envelope() -> None:
    def _mk_stream(init_obj: dict, extra_events: list[dict], res_obj: dict | None = None) -> str:
        res = res_obj or {
            "type": "result",
            "subtype": "success",
            "session_id": "s1",
            "is_error": False,
            "result": "ok",
        }
        return "\n".join(json.dumps(e) for e in [init_obj, *extra_events, res])

    valid_init = {
        "type": "system",
        "subtype": "init",
        "session_id": "s1",
        "model": "qwen4-code:latest",
        "permission_mode": "plan",
    }

    # 1. Missing/None/empty/non-string init model must fail closed.
    for bad_model in (None, "", "   ", [], {}):
        with pytest.raises(qwen_run.Refused, match="missing valid model"):
            qwen_run.parse_stream(
                _mk_stream({**valid_init, "model": bad_model}, []),
                expected_model="qwen4-code:latest",
            )

    # 2. Missing/None/empty/non-string assistant model must fail closed.
    for bad_model in (None, "", [], {}):
        ev = {"type": "assistant", "session_id": "s1", "message": {"model": bad_model, "content": []}}
        with pytest.raises(qwen_run.Refused, match="missing valid model"):
            qwen_run.parse_stream(_mk_stream(valid_init, [ev]), expected_model="qwen4-code:latest")

    # 3. Unrecognized event type refused.
    with pytest.raises(qwen_run.Refused, match="unrecognised event type"):
        qwen_run.parse_stream(
            _mk_stream(valid_init, [{"type": "debug", "session_id": "s1"}]),
            expected_model="qwen4-code:latest",
        )

    # 4. Object-shaped content on assistant and user refused.
    with pytest.raises(qwen_run.Refused, match="content must be a list"):
        qwen_run.parse_stream(
            _mk_stream(
                valid_init,
                [{"type": "assistant", "session_id": "s1", "message": {"model": "qwen4-code:latest", "content": {}}}],
            ),
            expected_model="qwen4-code:latest",
        )
    with pytest.raises(qwen_run.Refused, match="content must be a list"):
        qwen_run.parse_stream(
            _mk_stream(valid_init, [{"type": "user", "session_id": "s1", "message": {"content": {}}}]),
            expected_model="qwen4-code:latest",
        )

    # 5. Non-boolean is_error on tool_result and result refused.
    tu = {
        "type": "assistant",
        "session_id": "s1",
        "message": {
            "model": "qwen4-code:latest",
            "content": [{"type": "tool_use", "id": "t1", "name": "write_file", "input": {}}],
        },
    }
    tr_str = {
        "type": "user",
        "session_id": "s1",
        "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": "true"}]},
    }
    with pytest.raises(qwen_run.Refused, match="boolean is_error"):
        qwen_run.parse_stream(_mk_stream(valid_init, [tu, tr_str]), expected_model="qwen4-code:latest")
    with pytest.raises(qwen_run.Refused, match="is_error must be boolean"):
        qwen_run.parse_stream(
            _mk_stream(
                valid_init,
                [],
                {"type": "result", "subtype": "success", "session_id": "s1", "is_error": "false", "result": "ok"},
            ),
            expected_model="qwen4-code:latest",
        )

    # 6. Duplicate JSON keys in stream event refused.
    dup_stream = (
        json.dumps(valid_init)
        + "\n"
        + '{"type":"result","subtype":"success","session_id":"s1","is_error":true,"is_error":false,"result":"ok"}\n'
    )
    with pytest.raises(qwen_run.Refused, match="not valid JSON lines"):
        qwen_run.parse_stream(dup_stream, expected_model="qwen4-code:latest")

    # 7. Strict content-block types per role and mandatory explicit boolean is_error.
    # Valid thinking + text in assistant is accepted.
    thinking_ev = {
        "type": "assistant",
        "session_id": "s1",
        "message": {
            "model": "qwen4-code:latest",
            "content": [{"type": "thinking", "thinking": "checking"}, {"type": "text", "text": "ok"}],
        },
    }
    thinking_res = qwen_run.parse_stream(
        _mk_stream(valid_init, [thinking_ev]), expected_model="qwen4-code:latest"
    )
    assert thinking_res["tools"] == []

    # tool_result or unknown block smuggled into assistant refused.
    for bad_blk in ({"type": "tool_result", "tool_use_id": "t1", "is_error": False}, {"type": "shell_exec"}):
        bad_asst = {
            "type": "assistant",
            "session_id": "s1",
            "message": {"model": "qwen4-code:latest", "content": [bad_blk]},
        }
        with pytest.raises(qwen_run.Refused, match="unsupported content block type"):
            qwen_run.parse_stream(_mk_stream(valid_init, [bad_asst]), expected_model="qwen4-code:latest")

    # tool_use or unknown block smuggled into user refused.
    for bad_blk in ({"type": "tool_use", "id": "t9", "name": "read_file"}, {"type": "custom_tool"}):
        bad_usr = {"type": "user", "session_id": "s1", "message": {"content": [bad_blk]}}
        with pytest.raises(qwen_run.Refused, match="unsupported content block type"):
            qwen_run.parse_stream(_mk_stream(valid_init, [bad_usr]), expected_model="qwen4-code:latest")

    # tool_result missing explicit is_error refused (never silently defaults to False).
    tr_missing = {
        "type": "user",
        "session_id": "s1",
        "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"}]},
    }
    with pytest.raises(qwen_run.Refused, match="missing explicit boolean is_error"):
        qwen_run.parse_stream(_mk_stream(valid_init, [tu, tr_missing]), expected_model="qwen4-code:latest")


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_code_review_canonical_findings_schema_and_receipt_parser_parity(tmp_path: Path) -> None:
    receipt_script = ROOT / "scripts" / "counter-model-receipt.py"
    samples = [
        (
            "## Findings\n\n### [CRITICAL] SQL injection in login\n\n- Kind: security\n- File: a.py:1\n",
            "findings",
            True,
        ),
        ("## Findings\n\nNone - no defects found.\n", "clean", True),
        (
            "## Findings\n\n### [MEDIUM] Quotes markdown\n\n```md\n## Example\n```\n\n"
            "### [HIGH] Second finding survives fence\n\n- Kind: correctness\n",
            "findings",
            True,
        ),
        ("## Findings\n\nlooks good to me\n", "unparseable", False),
        ("## Findings\n\nNone - no defects found.\n\n- **MEDIUM - a.py:1**: missed check\n", "format-mismatch", False),
        ("## Findings\n\n- **HIGH - a.py:2**: off-shape bullet\n", "format-mismatch", False),
        ("No findings heading at all.", "unparseable", False),
    ]
    for idx, (text, expected_verdict, expected_valid) in enumerate(samples):
        verdict, _ = qwen_run.parse_findings(text)
        assert verdict == expected_verdict, f"sample {idx}: {verdict} != {expected_verdict}"
        assert qwen_run.validate_findings_format(text) is expected_valid
        # Prove exact parity against scripts/counter-model-receipt.py parse.
        sample_file = tmp_path / f"sample-{idx}.md"
        sample_file.write_text(text, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(receipt_script), "parse", str(sample_file)],
            capture_output=True,
            text=True,
            check=False,
        )
        m = re.search(r"^COUNTER_MODEL_REVIEW:\s+(\S+)", proc.stdout, re.M)
        assert m is not None, f"missing COUNTER_MODEL_REVIEW on sample {idx}: {proc.stdout!r} {proc.stderr!r}"
        assert m.group(1) == verdict, f"parity mismatch on sample {idx}: {m.group(1)} vs {verdict}"

    # End-to-end code-review MUST refuse invalid answers and write NO packet.
    repo = _make_repo(tmp_path)
    _git(repo, "checkout", "-qb", "feat")
    (repo / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "change")
    home = tmp_path / "home"
    home.mkdir()
    with _StubOllama() as stub:
        for idx, bad_answer in enumerate(
            (
                "Looks good!",
                "## Findings\n\nNone - no defects found.\n\n- **HIGH - app.py:2**: offshape\n",
            )
        ):
            fake_dir = _make_fake_qwen(tmp_path, {"answer": bad_answer}, name=f"fake-bad-rev-{idx}")
            out = tmp_path / f"bad-rev-{idx}.json"
            env = {
                "PATH": f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{stub.port}",
                "QWEN_FORCE_SANDBOX": "0",
            }
            p = _run_cli(
                ["code-review", "--root", str(repo), "--base", "main", "--output", str(out)],
                stdin="context\n",
                env=env,
            )
            assert p.returncode == 3
            assert "canonical ## Findings schema" in p.stderr
            assert not out.exists()


def test_preflight_version_validation_malformed_http_and_single_deadline() -> None:
    label = "configured QWEN_OLLAMA_URL (value withheld)"
    # 1. Missing/empty/non-string version in /api/version is refused.
    for body in (b"{}", b'{"version": ""}', b'{"version": 123}'):
        with _StubOllama(version_body=body) as stub:
            with pytest.raises(qwen_run.Refused, match="/api/version missing valid version"):
                qwen_run.check_server_health(f"http://127.0.0.1:{stub.port}", label, "qwen4-code:latest", timeout=2.0)

    # 2. Raw malformed HTTP response (triggers http.client.BadStatusLine) becomes controlled Refused.
    srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv_sock.bind(("127.0.0.1", 0))
    srv_sock.listen(1)
    bad_port = srv_sock.getsockname()[1]

    def _serve_garbage() -> None:
        conn, _ = srv_sock.accept()
        try:
            conn.recv(1024)
            conn.sendall(b"NOT_AN_HTTP_RESPONSE\r\n\r\n")
        finally:
            conn.close()
            srv_sock.close()

    t = threading.Thread(target=_serve_garbage, daemon=True)
    t.start()
    with pytest.raises(qwen_run.Refused, match="Ollama server is unreachable"):
        qwen_run.check_server_health(f"http://127.0.0.1:{bad_port}", label, "qwen4-code:latest", timeout=2.0)
    t.join(timeout=2.0)

    # 3. Single overall deadline across /api/version + /api/tags (0.35s + 0.35s > 0.5s limit).
    with _StubOllama(version_delay=0.35, tags_delay=0.35) as stub:
        t0 = time.monotonic()
        with pytest.raises(qwen_run.Refused, match="unreachable|timed out"):
            qwen_run.check_server_health(
                f"http://127.0.0.1:{stub.port}", label, "qwen4-code:latest", timeout=0.5
            )
        elapsed = time.monotonic() - t0
        assert elapsed < 0.9, f"preflight did not enforce single overall deadline: {elapsed:.2f}s"

    # 4. Slow chunked drip (10 x 0.12s = 1.2s total) must be cut off promptly at 0.25s budget.
    chunk_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    chunk_sock.bind(("127.0.0.1", 0))
    chunk_sock.listen(1)
    chunk_port = chunk_sock.getsockname()[1]

    def _serve_slow_chunks() -> None:
        conn, _ = chunk_sock.accept()
        try:
            conn.recv(1024)
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n"
            )
            pieces = [b'{"ver', b'sion":', b'"0.40', b'.21",', b'"pad":', b'"aaaa', b'bbbb', b'cccc', b'dddd', b'"}']
            for piece in pieces:
                time.sleep(0.12)
                conn.sendall(f"{len(piece):x}\r\n".encode("ascii") + piece + b"\r\n")
            conn.sendall(b"0\r\n\r\n")
        except OSError:
            pass
        finally:
            conn.close()
            chunk_sock.close()

    tc = threading.Thread(target=_serve_slow_chunks, daemon=True)
    tc.start()
    t0 = time.monotonic()
    with pytest.raises(qwen_run.Refused, match="unreachable|timed out"):
        qwen_run.check_server_health(
            f"http://127.0.0.1:{chunk_port}", label, "qwen4-code:latest", timeout=0.25
        )
    elapsed = time.monotonic() - t0
    assert elapsed < 0.55, f"chunked slow drip bypassed preflight deadline: {elapsed:.2f}s"
    tc.join(timeout=2.0)


def test_validate_packet_contradictions_and_deep_json_cli(tmp_path: Path) -> None:
    good_proof: dict[str, Any] = {
        "layers": sorted(qwen_run.ALL_LAYERS),
        "checkout_unchanged": True,
        "snapshot_unchanged": True,
        "permission_mode": "plan",
        "allowed_tools": sorted(qwen_run.READ_ONLY_TOOLS),
        "tools_seen": [{"id": "c1", "name": "read_file", "state": "DONE"}],
    }
    good_pkt: dict[str, Any] = {
        "schema": "qwen-run/1",
        "command": "ask",
        "model": "qwen4-code:latest",
        "provenance": "local-ollama-advisory",
        "network": "local-only (no-web)",
        "permission_mode": "plan",
        "answer": "Safe answer",
        "tools": [{"id": "c1", "name": "read_file", "state": "DONE"}],
        "read_only_proof": good_proof,
        "source": {"head": "a" * 40, "base": None, "patch_sha256": None},
    }
    qwen_run.validate_packet(good_pkt)

    # Contradictory packets must all fail closed.
    dup_tools = [
        {"id": "c1", "name": "read_file", "state": "DONE"},
        {"id": "c1", "name": "glob", "state": "DONE"},
    ]
    bad_variants: list[dict[str, Any]] = [
        {**good_pkt, "permission_mode": "yolo"},
        {
            **good_pkt,
            "tools": [{"id": "c1", "name": "write_file", "state": "DONE"}],
            "read_only_proof": {
                **good_proof,
                "tools_seen": [{"id": "c1", "name": "write_file", "state": "DONE"}],
            },
        },
        {
            **good_pkt,
            "tools": dup_tools,
            "read_only_proof": {**good_proof, "tools_seen": dup_tools},
        },
        {
            **good_pkt,
            "tools": [{"id": "c1", "name": "read_file", "state": "DENIED"}],
            "read_only_proof": {
                **good_proof,
                "tools_seen": [{"id": "c1", "name": "read_file", "state": "DENIED"}],
            },
        },
        {
            **good_pkt,
            "tools": [{"id": "c1", "name": "write_file", "state": "ERROR"}],
            "read_only_proof": {
                **good_proof,
                "tools_seen": [{"id": "c1", "name": "write_file", "state": "ERROR"}],
            },
        },
        {
            **good_pkt,
            "read_only_proof": {
                **good_proof,
                "allowed_tools": [*sorted(qwen_run.READ_ONLY_TOOLS), "write_file"],
            },
        },
        {
            **good_pkt,
            "read_only_proof": {**good_proof, "layers": ["policy"]},
        },
        {
            **good_pkt,
            "read_only_proof": {**good_proof, "tools_seen": []},
        },
        {
            **good_pkt,
            "command": "code-review",
            "answer": "Looks good without Findings heading",
            "source": {"head": "a" * 40, "base": "main", "patch_sha256": "b" * 64},
        },
        {
            **good_pkt,
            "command": "code-review",
            "answer": "## Findings\n\nNone - no defects found.\n",
            "source": {"head": "a" * 40, "base": "main", "patch_sha256": None},
        },
    ]
    for variant in bad_variants:
        with pytest.raises(qwen_run.Refused):
            qwen_run.validate_packet(variant)

    # CLI validate on 1,500-deep JSON and duplicate-key JSON exits 3 cleanly without traceback.
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path)}
    deep_file = tmp_path / "deep.json"
    deep_file.write_text("[" * 1500 + "]" * 1500, encoding="utf-8")
    p_deep = _run_cli(["validate", "--input", str(deep_file)], env=env)
    assert p_deep.returncode == 3
    assert "QWEN_RUN: refused" in p_deep.stderr
    assert "Traceback" not in p_deep.stderr

    dup_file = tmp_path / "dup.json"
    dup_file.write_text('{"schema":"qwen-run/1","schema":"qwen-run/1"}', encoding="utf-8")
    p_dup = _run_cli(["validate", "--input", str(dup_file)], env=env)
    assert p_dup.returncode == 3
    assert "duplicate JSON key" in p_dup.stderr
    assert "Traceback" not in p_dup.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_directory_symlink_and_initialized_submodule_ask_and_code_review(tmp_path: Path) -> None:
    # Build a local dependency repository with a nested package directory.
    dep_origin = tmp_path / "dep-origin"
    dep_origin.mkdir()
    _git(dep_origin, "init", "-q", "-b", "main")
    _git(dep_origin, "config", "user.name", "Test")
    _git(dep_origin, "config", "user.email", "test@example.invalid")
    (dep_origin / "pkg").mkdir()
    (dep_origin / "pkg" / "sub.py").write_text("VAL = 1\n", encoding="utf-8")
    _git(dep_origin, "add", "pkg/sub.py")
    _git(dep_origin, "commit", "-qm", "dep init")

    # Main repo with a committed directory symlink (dirlink -> pkg) and an initialized submodule (dep/pkg).
    repo = _make_repo(tmp_path, name="super")
    (repo / "pkg").mkdir()
    (repo / "pkg" / "mod.py").write_text("A = 1\n", encoding="utf-8")
    (repo / "dirlink").symlink_to("pkg", target_is_directory=True)
    _git(repo, "add", "pkg/mod.py", "dirlink")
    _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(dep_origin), "dep")
    _git(repo, "commit", "-qm", "add dirlink and initialized submodule")
    assert (repo / "dep" / "pkg" / "sub.py").is_file()

    # Create a feature branch commit so code-review has a clean diff against main.
    _git(repo, "checkout", "-qb", "feature")
    (repo / "pkg" / "mod.py").write_text("A = 2\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "update mod")

    # source_fingerprint() succeeds cleanly without failing git check-ignore on dirlink/ or dep/pkg/.
    fp = qwen_run.source_fingerprint(repo)
    assert fp["dirty"] is False
    assert qwen_run.source_fingerprint(repo) == fp

    home = tmp_path / "home"
    home.mkdir()
    fake_ask = _make_fake_qwen(tmp_path, {"actions": [{"tool": "read_file"}], "answer": "OK"}, name="fake-ask")
    fake_rev = _make_fake_qwen(
        tmp_path,
        {"actions": [{"tool": "read_file"}], "answer": "## Findings\n\nNone - no defects found.\n"},
        name="fake-rev",
    )
    with _StubOllama() as stub:
        base_env = {
            "HOME": str(home),
            "QWEN_OLLAMA_URL": f"http://127.0.0.1:{stub.port}",
            "QWEN_FORCE_SANDBOX": "0",
        }
        out_ask = tmp_path / "ask.json"
        p_ask = _run_cli(
            ["ask", "--root", str(repo), "--output", str(out_ask)],
            stdin="Describe pkg/mod.py\n",
            env={**base_env, "PATH": f"{fake_ask}{os.pathsep}{os.environ.get('PATH', '')}"},
        )
        assert p_ask.returncode == 0, p_ask.stdout + p_ask.stderr
        pkt_ask = json.loads(out_ask.read_text(encoding="utf-8"))
        assert "dirlink (symlink)" in pkt_ask["source"]["omitted"]
        assert "dep (submodule)" in pkt_ask["source"]["omitted"]

        out_rev = tmp_path / "rev.json"
        p_rev = _run_cli(
            ["code-review", "--root", str(repo), "--base", "main", "--output", str(out_rev)],
            stdin="Review update to pkg/mod.py\n",
            env={**base_env, "PATH": f"{fake_rev}{os.pathsep}{os.environ.get('PATH', '')}"},
        )
        assert p_rev.returncode == 0, p_rev.stdout + p_rev.stderr
        pkt_rev = json.loads(out_rev.read_text(encoding="utf-8"))
        assert "dirlink (symlink)" in pkt_rev["source"]["omitted"]
        assert "dep (submodule)" in pkt_rev["source"]["omitted"]


@pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
def test_http_get_json_malformed_hostname_refuses_without_disclosure(tmp_path: Path) -> None:
    """Whitespace in hostname must become Refused (exit 3) with zero hostname disclosure."""
    bad_host = "secret host.internal"
    bad_url = f"http://{bad_host}:11434"
    label = "configured QWEN_OLLAMA_URL (value withheld)"
    with pytest.raises(qwen_run.Refused) as exc_info:
        qwen_run.check_server_health(bad_url, label, "qwen4-code:latest", timeout=1.0)
    assert bad_host not in str(exc_info.value)

    repo = _make_repo(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    fake = _make_fake_qwen(tmp_path, {"actions": [], "answer": "unused"}, name="fake-malformed")
    proc = _run_cli(
        ["ask", "--root", str(repo), "--output", str(tmp_path / "malformed.json")],
        stdin="Explain app.py\n",
        env={
            "HOME": str(home),
            "QWEN_OLLAMA_URL": bad_url,
            "QWEN_FORCE_SANDBOX": "0",
            "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
        },
    )
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "QWEN_RUN: refused" in (proc.stdout + proc.stderr)
    assert bad_host not in (proc.stdout + proc.stderr)
    assert "Traceback" not in (proc.stdout + proc.stderr)


def test_http_get_json_oversized_response_refuses_instead_of_truncating() -> None:
    """Responses exceeding 2 MiB (even with a valid 2 MiB JSON prefix + trailing byte) must refuse."""
    limit = 2 * 1024 * 1024
    prefix = b'{"version":"0.40.21"}'
    oversized_body = prefix + b" " * (limit - len(prefix)) + b"!"
    assert len(oversized_body) == limit + 1

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    port = sock.getsockname()[1]

    def _serve() -> None:
        conn, _ = sock.accept()
        try:
            conn.recv(1024)
            header = (
                f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(oversized_body)}\r\nConnection: close\r\n\r\n"
            ).encode("ascii")
            conn.sendall(header + oversized_body)
        except OSError:
            pass
        finally:
            conn.close()
            sock.close()

    t = threading.Thread(target=_serve, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{port}"
    label = "configured QWEN_OLLAMA_URL (value withheld)"
    with pytest.raises(qwen_run.Refused, match="exceeded"):
        qwen_run.check_server_health(url, label, "qwen4-code:latest", timeout=2.0)
    t.join(timeout=2.0)


def test_http_get_json_slow_chunk_header_drip_enforces_shared_deadline() -> None:
    """A 1-byte-per-50ms chunk-size header drip must abort within the shared deadline."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    port = sock.getsockname()[1]

    def _serve() -> None:
        conn, _ = sock.accept()
        try:
            conn.recv(1024)
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n"
            )
            slow_hdr = b"000000000000000a\r\n"
            for i in range(len(slow_hdr)):
                time.sleep(0.05)
                conn.sendall(slow_hdr[i : i + 1])
            conn.sendall(b'{"a":"123"}\r\n0\r\n\r\n')
        except OSError:
            pass
        finally:
            conn.close()
            sock.close()

    t = threading.Thread(target=_serve, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{port}"
    label = "configured QWEN_OLLAMA_URL (value withheld)"
    t0 = time.monotonic()
    with pytest.raises(qwen_run.Refused, match="unreachable|timed out"):
        qwen_run.check_server_health(url, label, "qwen4-code:latest", timeout=0.25)
    elapsed = time.monotonic() - t0
    assert elapsed < 0.45, f"slow chunk-header drip exceeded deadline: {elapsed:.2f}s"
    t.join(timeout=2.0)


# --- #2079: /qwen:status and /qwen:exec harmonization & managed runner tests ---


def test_status_ready_json_and_text_withhold_url(tmp_path: Path) -> None:
    """qwen-run.py status (--json and text) reports ready (exit 0) and withholds QWEN_OLLAMA_URL."""
    home = tmp_path / "home"
    home.mkdir()
    fake = _make_fake_qwen(tmp_path, {"version": "0.15.10"})
    marker = "secret-status-marker-ok"
    with _StubOllama(models=["qwen4-code:latest", "qwen3-coder:30b"]) as srv:
        endpoint = f"http://user:{marker}@127.0.0.1:{srv.port}"
        env = {
            "HOME": str(home),
            "QWEN_OLLAMA_URL": endpoint,
            "QWEN_MODEL": "qwen4-code:latest",
            "QWEN_FORCE_SANDBOX": "0",
            "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        proc_json = _run_cli(["status", "--json", "--health-timeout", "2"], env=env)
        assert proc_json.returncode == 0, proc_json.stdout + proc_json.stderr
        combined_json = proc_json.stdout + proc_json.stderr
        assert endpoint not in combined_json
        assert marker not in combined_json
        assert f"127.0.0.1:{srv.port}" not in combined_json
        payload = qwen_run.strict_json_loads(proc_json.stdout)
        qwen_run.validate_status_payload(payload)
        assert payload["status"] == "ready"
        assert payload["ready"] is True
        assert payload["ollama"]["reachable"] is True
        assert payload["ollama"]["version"] == "0.40.21"
        assert payload["model"]["state"] == "present"
        assert payload["cli"]["installed"] is True
        assert payload["cli"]["stream_json_supported"] is True

        proc_txt = _run_cli(["status", "--health-timeout", "2"], env=env)
        assert proc_txt.returncode == 0, proc_txt.stdout + proc_txt.stderr
        combined_txt = proc_txt.stdout + proc_txt.stderr
        assert endpoint not in combined_txt
        assert marker not in combined_txt
        assert f"127.0.0.1:{srv.port}" not in combined_txt
        assert "[x] Ollama reachable" in proc_txt.stdout
        assert "[x] Model present: qwen4-code:latest" in proc_txt.stdout
        assert "QWEN_STATUS: ready" in proc_txt.stdout


def test_status_unreachable_reports_unknown_never_missing(tmp_path: Path) -> None:
    """Unreachable server exits 3 with model.state=='unknown' (never 'missing') and withholds URL."""
    home = tmp_path / "home"
    home.mkdir()
    fake = _make_fake_qwen(tmp_path, {"version": "0.15.10"})
    port = _closed_port()
    marker = "secret-status-down-marker"
    endpoint = f"http://user:{marker}@127.0.0.1:{port}"
    env = {
        "HOME": str(home),
        "QWEN_OLLAMA_URL": endpoint,
        "QWEN_MODEL": "qwen4-code:latest",
        "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
    }
    proc = _run_cli(["status", "--json", "--health-timeout", "1"], env=env)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    combined = proc.stdout + proc.stderr
    assert endpoint not in combined
    assert marker not in combined
    assert f"127.0.0.1:{port}" not in combined
    payload = qwen_run.strict_json_loads(proc.stdout)
    qwen_run.validate_status_payload(payload)
    assert payload["status"] == "not_ready"
    assert payload["ready"] is False
    assert payload["ollama"]["reachable"] is False
    assert payload["model"]["state"] == "unknown"


def test_status_missing_model_lists_served_qwen_models(tmp_path: Path) -> None:
    """Reachable server missing configured model exits 3 and lists served Qwen models."""
    home = tmp_path / "home"
    home.mkdir()
    fake = _make_fake_qwen(tmp_path, {"version": "0.15.10"})
    with _StubOllama(models=["qwen3-coder:30b", "llama3:8b"]) as srv:
        env = {
            "HOME": str(home),
            "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
            "QWEN_MODEL": "qwen4-code:latest",
            "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        proc = _run_cli(["status", "--json", "--health-timeout", "2"], env=env)
        assert proc.returncode == 3, proc.stdout + proc.stderr
        payload = qwen_run.strict_json_loads(proc.stdout)
        qwen_run.validate_status_payload(payload)
        assert payload["ollama"]["reachable"] is True
        assert payload["model"]["state"] == "missing"
        assert payload["model"]["suggested_models"] == ["qwen3-coder:30b"]
        assert payload["ready"] is False

        proc_txt = _run_cli(["status", "--health-timeout", "2"], env=env)
        assert proc_txt.returncode == 3
        assert "Model 'qwen4-code:latest' missing; served: qwen3-coder:30b" in proc_txt.stdout


def test_status_unreadable_tags_reports_unknown_not_missing(tmp_path: Path) -> None:
    """HTTP 500 or malformed /api/tags keeps model.state=='unknown' rather than 'missing'."""
    home = tmp_path / "home"
    home.mkdir()
    fake = _make_fake_qwen(tmp_path, {"version": "0.15.10"})
    with _StubOllama(tags_status=500, tags_body=b"") as srv:
        payload = qwen_run.collect_status(
            {
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_MODEL": "qwen4-code:latest",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
            health_timeout=2.0,
        )
        assert payload["ollama"]["reachable"] is True
        assert payload["model"]["state"] == "unknown"
        assert payload["ready"] is False


def test_status_missing_cli_or_unsupported_help_and_no_stderr_echo(tmp_path: Path) -> None:
    """Missing qwen CLI, unsupported --output-format, and failing --version stay closed (no raw stderr echo)."""
    home = tmp_path / "home"
    home.mkdir()
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    assert shutil.which("qwen", path=str(empty_bin)) is None, "precondition: qwen absent on empty_bin"

    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        # 1. Missing CLI
        p_missing = qwen_run.collect_status(
            {
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "PATH": str(empty_bin),
            },
            health_timeout=2.0,
        )
        assert p_missing["cli"]["installed"] is False
        assert p_missing["ready"] is False

        # 2. Unsupported --output-format
        fake_old = _make_fake_qwen(
            tmp_path, {"version": "0.1.0", "no_output_format_help": True}, name="fake-old"
        )
        p_old = qwen_run.collect_status(
            {
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "PATH": f"{fake_old}{os.pathsep}{os.environ.get('PATH', '')}",
            },
            health_timeout=2.0,
        )
        assert p_old["cli"]["installed"] is True
        assert p_old["cli"]["stream_json_supported"] is False
        assert p_old["ready"] is False

        # 3. Failing --version with sensitive stderr must never echo raw stderr
        secret_err = "SECRET_VERSION_STDERR_TOKEN_999"
        fake_bad = _make_fake_qwen(
            tmp_path,
            {"version_exit": 1, "version_stderr": secret_err},
            name="fake-bad-ver",
        )
        p_bad = qwen_run.collect_status(
            {
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "PATH": f"{fake_bad}{os.pathsep}{os.environ.get('PATH', '')}",
            },
            health_timeout=2.0,
        )
        assert p_bad["ready"] is False
        assert secret_err not in json.dumps(p_bad)


@pytest.mark.parametrize("bad_ht", ["abc", "-1", "0", "61", "nan", "inf"])
def test_status_invalid_health_timeout_exits_3(bad_ht: str, tmp_path: Path) -> None:
    proc = _run_cli(["status", "--json", f"--health-timeout={bad_ht}"], env={"HOME": str(tmp_path)})
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "QWEN_RUN: refused" in proc.stderr
    assert proc.stdout == ""


def test_exec_greenfield_non_git_dir_scrubs_env_and_uses_stdin(tmp_path: Path) -> None:
    """exec works in an empty non-git directory, scrubs env, sends prompt over stdin, and writes 0600 artifacts."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "greenfield"
    work.mkdir()
    out_pkt = tmp_path / "exec-packet.json"
    out_stream = tmp_path / "exec-stream.jsonl"
    fake = _make_fake_qwen(
        tmp_path,
        {
            "actions": [
                {"tool": "write_file", "is_error": False},
                {"tool": "run_shell_command", "is_error": True},
            ],
            "answer": "CREATED_FILES_OK",
        },
        name="fake-exec",
    )
    marker = "secret-exec-url-marker"
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        endpoint = f"http://user:{marker}@127.0.0.1:{srv.port}"
        env = {
            "HOME": str(home),
            "QWEN_OLLAMA_URL": endpoint,
            "QWEN_MODEL": "qwen4-code:latest",
            "QWEN_FORCE_SANDBOX": "0",
            "SECRET_API_KEY": "do-not-leak-to-child",
            "GH_TOKEN": "ghp_secret_token",
            "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        prompt = "Create hello.py in this brand-new directory."
        proc = _run_cli(
            [
                "exec",
                "--cwd",
                str(work),
                "--output",
                str(out_pkt),
                "--stream-output",
                str(out_stream),
                "--timeout",
                "30",
                "--health-timeout",
                "2",
            ],
            stdin=prompt,
            env=env,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert out_pkt.is_file() and out_stream.is_file()
        assert stat.S_IMODE(out_pkt.lstat().st_mode) == 0o600
        assert stat.S_IMODE(out_stream.lstat().st_mode) == 0o600

        combined = (
            proc.stdout
            + proc.stderr
            + out_pkt.read_text(encoding="utf-8")
            + out_stream.read_text(encoding="utf-8")
        )
        assert endpoint not in combined
        assert marker not in combined
        assert f"127.0.0.1:{srv.port}" not in combined

        pkt = qwen_run.strict_json_loads(out_pkt.read_text(encoding="utf-8"))
        qwen_run.validate_exec_packet(pkt)
        assert pkt["schema"] == qwen_run.EXEC_PACKET_SCHEMA
        assert pkt["command"] == "exec"
        assert pkt["requested_approval_mode"] == "yolo"
        assert pkt["observed_permission_mode"] == "yolo"
        assert pkt["network"] == qwen_run.EXEC_NETWORK_POSTURE
        assert pkt["web_tools_used"] == []
        assert pkt["answer"] == "CREATED_FILES_OK"
        assert pkt["tool_attempts"] == 2
        assert pkt["tool_errors"] == 1

        rec = json.loads((fake / "record.json").read_text(encoding="utf-8"))
        assert rec["stdin"] == prompt
        assert prompt not in rec["argv"]
        assert "SECRET_API_KEY" not in rec["env"]
        assert "GH_TOKEN" not in rec["env"]
        assert "QWEN_OLLAMA_URL" not in rec["env"]
        assert Path(rec["cwd"]).resolve() == work.resolve()


def test_exec_large_prompt_over_128kib_via_stdin_avoids_e2big(tmp_path: Path) -> None:
    """Prompts >128 KiB (Linux MAX_ARG_STRLEN) succeed over stdin; prompts >MAX_EXEC_PROMPT_BYTES refuse."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    fake = _make_fake_qwen(tmp_path, {"answer": "LARGE_STDIN_OK"}, name="fake-large")
    large_prompt = "A" * 160_000
    assert len(large_prompt.encode("utf-8")) > 131_072
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        env = {
            "HOME": str(home),
            "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
            "QWEN_FORCE_SANDBOX": "0",
            "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        out_ok = tmp_path / "large-ok.json"
        proc = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_ok), "--health-timeout", "2"],
            stdin=large_prompt,
            env=env,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        rec = json.loads((fake / "record.json").read_text(encoding="utf-8"))
        assert rec["stdin_bytes"] == 160_000

        out_too_big = tmp_path / "too-big.json"
        oversized = "B" * (qwen_run.MAX_EXEC_PROMPT_BYTES + 10)
        proc_big = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_too_big), "--health-timeout", "2"],
            stdin=oversized,
            env=env,
        )
        assert proc_big.returncode == 3
        assert not out_too_big.exists()
        assert "exceeds" in proc_big.stderr


def test_exec_process_group_cleanup_kills_surviving_grandchild_independent_of_leader(
    tmp_path: Path,
) -> None:
    """Grandchild surviving leader exit (even ignoring SIGTERM) is reaped via pgid SIGTERM/SIGKILL."""
    from tests.supervise_reap import pid_alive

    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    gc_pid_file = tmp_path / "grandchild.pid"
    fake = _make_fake_qwen(
        tmp_path,
        {
            "answer": "LEADER_DONE",
            "spawn_grandchild_pid_file": str(gc_pid_file),
            "grandchild_ignore_sigterm": True,
        },
        name="fake-gc",
    )
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        plan = qwen_run.ExecPlan(
            cwd=work,
            prompt_text="run task",
            output=tmp_path / "gc.json",
            qwen=str(fake / "qwen"),
            endpoint=f"http://127.0.0.1:{srv.port}",
            timeout=15,
            health_timeout=2.0,
        )
        res = qwen_run.run_exec(
            plan,
            parent_env={
                "HOME": str(home),
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert res.packet["answer"] == "LEADER_DONE"
        assert gc_pid_file.is_file(), "precondition: fake qwen must have spawned a grandchild"
        gc_pid = int(gc_pid_file.read_text(encoding="utf-8").strip())
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and pid_alive(gc_pid):
            time.sleep(0.05)
        assert not pid_alive(gc_pid), f"grandchild pid {gc_pid} survived process-group cleanup"


def test_exec_timeout_kills_stubborn_process_group_and_refuses(tmp_path: Path) -> None:
    """Timed-out exec kills a SIGTERM-ignoring process group with SIGKILL and raises Refused."""
    from tests.supervise_reap import pid_alive

    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    gc_pid_file = tmp_path / "timeout-gc.pid"
    fake = _make_fake_qwen(
        tmp_path,
        {
            "sleep_seconds": 30,
            "ignore_sigterm": True,
            "spawn_grandchild_pid_file": str(gc_pid_file),
            "grandchild_ignore_sigterm": True,
        },
        name="fake-timeout",
    )
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        plan = qwen_run.ExecPlan(
            cwd=work,
            prompt_text="stall",
            output=tmp_path / "timeout.json",
            qwen=str(fake / "qwen"),
            endpoint=f"http://127.0.0.1:{srv.port}",
            timeout=1,
            health_timeout=2.0,
        )
        with pytest.raises(qwen_run.Refused, match="did not finish within 1s"):
            qwen_run.run_exec(
                plan,
                parent_env={
                    "HOME": str(home),
                    "QWEN_FORCE_SANDBOX": "0",
                    "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
                },
            )
        if gc_pid_file.is_file():
            gc_pid = int(gc_pid_file.read_text(encoding="utf-8").strip())
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and pid_alive(gc_pid):
                time.sleep(0.05)
            assert not pid_alive(gc_pid), f"timed-out grandchild {gc_pid} survived cleanup"


def test_exec_bounded_stdout_and_stderr_caps_refuse(tmp_path: Path) -> None:
    """Oversized stdout or stderr aborts and refuses without writing any artifact."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        fake_out = _make_fake_qwen(tmp_path, {"stdout_pad_bytes": 4096}, name="fake-big-out")
        plan_out = qwen_run.ExecPlan(
            cwd=work,
            prompt_text="flood stdout",
            output=tmp_path / "big-out.json",
            qwen=str(fake_out / "qwen"),
            endpoint=f"http://127.0.0.1:{srv.port}",
            timeout=15,
            health_timeout=2.0,
            max_stdout_bytes=1024,
        )
        with pytest.raises(qwen_run.Refused, match="stdout exceeded 1024 byte limit"):
            qwen_run.run_exec(
                plan_out,
                parent_env={
                    "HOME": str(home),
                    "QWEN_FORCE_SANDBOX": "0",
                    "PATH": f"{fake_out}{os.pathsep}{os.environ.get('PATH', '')}",
                },
            )

        fake_err = _make_fake_qwen(
            tmp_path, {"stderr_pad_bytes": 4096, "answer": "OK"}, name="fake-big-err"
        )
        plan_err = qwen_run.ExecPlan(
            cwd=work,
            prompt_text="flood stderr",
            output=tmp_path / "big-err.json",
            qwen=str(fake_err / "qwen"),
            endpoint=f"http://127.0.0.1:{srv.port}",
            timeout=15,
            health_timeout=2.0,
            max_stderr_bytes=1024,
        )
        with pytest.raises(qwen_run.Refused, match="stderr exceeded 1024 byte limit"):
            qwen_run.run_exec(
                plan_err,
                parent_env={
                    "HOME": str(home),
                    "QWEN_FORCE_SANDBOX": "0",
                    "PATH": f"{fake_err}{os.pathsep}{os.environ.get('PATH', '')}",
                },
            )


def test_exec_closed_non_echoing_stderr_diagnostics(tmp_path: Path) -> None:
    """Non-zero child exit reports only closed byte count and never echoes raw child stderr."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    secret_stderr = "SENSITIVE_CHILD_STDERR_DO_NOT_ECHO_42"
    fake = _make_fake_qwen(
        tmp_path,
        {"exit_code": 7, "stderr": secret_stderr},
        name="fake-stderr-fail",
    )
    out_pkt = tmp_path / "stderr-fail.json"
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        proc = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_pkt), "--health-timeout", "2"],
            stdin="do work",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert proc.returncode == 3
        assert not out_pkt.exists()
        combined = proc.stdout + proc.stderr
        assert "exit 7" in combined
        assert f"stderr_bytes={len(secret_stderr)}" in combined
        assert secret_stderr not in combined


@pytest.mark.parametrize("bad_timeout", ["abc", "0", "-5", "3601", "1.5", ""])
def test_exec_cli_invalid_timeout_unified_exit_3(bad_timeout: str, tmp_path: Path) -> None:
    """All invalid --timeout values refuse uniformly with exit 3 and write no packet."""
    out_pkt = tmp_path / f"bad-to-{abs(hash(bad_timeout))}.json"
    proc = _run_cli(
        ["exec", "--cwd", str(tmp_path), "--output", str(out_pkt), f"--timeout={bad_timeout}"],
        stdin="hello",
        env={"HOME": str(tmp_path)},
    )
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "QWEN_RUN: refused" in proc.stderr
    assert "--timeout must be an integer between 1 and 3600 seconds" in proc.stderr
    assert not out_pkt.exists()


def test_cli_allow_abbrev_false_and_no_flag_swallowing(tmp_path: Path) -> None:
    """Abbreviated options and flag-swallowing sequences are rejected cleanly by CLI parser."""
    out_pkt = tmp_path / "abbrev.json"
    proc_abbrev = _run_cli(
        ["exec", "--cwd", str(tmp_path), "--out", str(out_pkt), "--time", "10"],
        stdin="hello",
        env={"HOME": str(tmp_path)},
    )
    assert proc_abbrev.returncode == 2
    assert not out_pkt.exists()

    proc_swallow = _run_cli(
        ["exec", "--cwd", str(tmp_path), "--timeout", "--output", str(out_pkt)],
        stdin="hello",
        env={"HOME": str(tmp_path)},
    )
    assert proc_swallow.returncode == 3
    assert "QWEN_RUN: refused" in proc_swallow.stderr
    assert not out_pkt.exists()


def test_exec_packet_rejected_by_read_only_validate(tmp_path: Path) -> None:
    """Read-only `validate` must reject qwen-run-exec/1 packets so exec never masquerades as read-only."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    out_pkt = tmp_path / "exec-only.json"
    fake = _make_fake_qwen(tmp_path, {"answer": "DONE_EXEC"}, name="fake-iso")
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        proc = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_pkt), "--health-timeout", "2"],
            stdin="task",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
    val = _run_cli(["validate", "--input", str(out_pkt)], env={"HOME": str(home)})
    assert val.returncode == 3
    assert "not a qwen-run packet" in val.stderr


def test_exec_existing_or_duplicate_output_refused_before_launch(tmp_path: Path) -> None:
    """Pre-existing output or identical --output/--stream-output refuses BEFORE spawning qwen."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    existing = tmp_path / "existing.json"
    existing.write_text("keep", encoding="utf-8")
    fake = _make_fake_qwen(tmp_path, {"answer": "SHOULD_NOT_RUN"}, name="fake-precheck")
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        env = {
            "HOME": str(home),
            "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
            "QWEN_FORCE_SANDBOX": "0",
            "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        p1 = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(existing), "--health-timeout", "2"],
            stdin="task",
            env=env,
        )
        assert p1.returncode == 3
        assert existing.read_text(encoding="utf-8") == "keep"
        assert not (fake / "record.json").exists()

        same = tmp_path / "same.json"
        p2 = _run_cli(
            [
                "exec",
                "--cwd",
                str(work),
                "--output",
                str(same),
                "--stream-output",
                str(same),
                "--health-timeout",
                "2",
            ],
            stdin="task",
            env=env,
        )
        assert p2.returncode == 3
        assert not same.exists()
        assert not (fake / "record.json").exists()


def test_qwen_suite_command_docs_contract() -> None:
    """#2079: qwen/{exec,status,help}.md resolve qwen-run.py, withhold URLs, and preserve safety contracts."""
    exec_doc = (ROOT / ".claude" / "commands" / "qwen" / "exec.md").read_text(encoding="utf-8")
    status_doc = (ROOT / ".claude" / "commands" / "qwen" / "status.md").read_text(encoding="utf-8")
    help_doc = (ROOT / ".claude" / "commands" / "qwen" / "help.md").read_text(encoding="utf-8")

    assert 'python3 "$QWEN_RUNNER" exec' in exec_doc
    assert "qwen-run.py" in exec_doc
    assert "via $QWEN_ENDPOINT" not in exec_doc
    assert "at $QWEN_ENDPOINT" not in exec_doc
    assert "configured QWEN_OLLAMA_URL (value withheld)" in exec_doc
    assert "~/.claude/scripts/delegated-run-check.sh" in exec_doc
    assert "-eq 124" not in exec_doc

    assert 'python3 "$QWEN_RUNNER" status --json' in status_doc
    assert "lane-serveability-check.sh" in status_doc

    for cmd in ("/qwen:auto", "/qwen:exec", "/qwen:ask", "/qwen:code_review", "/qwen:status", "/qwen:help"):
        assert cmd in help_doc


# --- #2079 Pass 2 regressions (all 11 Codex Pass 1 findings) ---


def test_exec_incomplete_stdin_delivery_refuses(tmp_path: Path) -> None:
    """Finding 1: child closing stdin before consuming the full prompt must refuse, never succeed."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    fake = _make_fake_qwen(
        tmp_path,
        {"skip_stdin": True, "answer": "FALSE_SUCCESS_WITHOUT_PROMPT"},
        name="fake-skip-stdin",
    )
    out_pkt = tmp_path / "incomplete-stdin.json"
    big_prompt = "P" * 200_000
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        proc = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_pkt), "--health-timeout", "2"],
            stdin=big_prompt,
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert proc.returncode == 3, proc.stdout + proc.stderr
        assert "closed stdin before consuming the full prompt" in proc.stderr
        assert not out_pkt.exists()


def test_exec_post_launch_interrupt_cleans_up_with_no_unprotected_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 2: try: immediately follows Popen() and interrupts still reap the child process group."""
    import ast

    from tests.supervise_reap import pid_alive

    src = (ROOT / "lib" / "qwen_run.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    run_exec_fn = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "run_exec"
    )
    popen_guarded = False
    for node in ast.walk(run_exec_fn):
        body = getattr(node, "body", None)
        if not isinstance(body, list):
            continue
        for idx, stmt in enumerate(body):
            if (
                isinstance(stmt, ast.Assign)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and stmt.value.func.attr == "Popen"
            ):
                assert idx + 1 < len(body) and isinstance(body[idx + 1], ast.Try), (
                    "statement immediately after subprocess.Popen must be try:"
                )
                popen_guarded = True
    assert popen_guarded, "precondition: subprocess.Popen must exist in run_exec"

    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    gc_pid_file = tmp_path / "int-gc.pid"
    gc_ready_file = tmp_path / "int-gc.ready"
    fake = _make_fake_qwen(
        tmp_path,
        {
            "sleep_seconds": 30,
            "spawn_grandchild_pid_file": str(gc_pid_file),
            "grandchild_ready_file": str(gc_ready_file),
            "grandchild_ignore_sigterm": True,
        },
        name="fake-int",
    )

    captured_pids: dict[str, int] = {}

    def _boom(proc: subprocess.Popen[bytes], prompt_bytes: bytes, **_kwargs: Any) -> Any:
        # Feed prompt so fake-qwen proceeds past stdin read and spawns its stubborn grandchild.
        assert proc.stdin is not None
        proc.stdin.write(prompt_bytes)
        proc.stdin.close()
        wait_deadline = time.monotonic() + 5.0
        while time.monotonic() < wait_deadline and not (
            gc_ready_file.is_file() and gc_pid_file.is_file()
        ):
            time.sleep(0.02)
        assert gc_ready_file.is_file(), (
            "precondition: stubborn grandchild must install SIGTERM-ignore handler before interrupt"
        )
        assert gc_pid_file.is_file(), "precondition: fake-qwen must spawn grandchild before interrupt"
        gc_pid = int(gc_pid_file.read_text(encoding="utf-8").strip())
        assert pid_alive(proc.pid), "precondition: parent qwen process must be alive at interrupt"
        assert pid_alive(gc_pid), "precondition: grandchild process must be alive at interrupt"
        captured_pids["parent"] = proc.pid
        captured_pids["grandchild"] = gc_pid
        raise KeyboardInterrupt("injected")

    monkeypatch.setattr(qwen_run, "_communicate_bounded", _boom)
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        plan = qwen_run.ExecPlan(
            cwd=work,
            prompt_text="interrupt me",
            output=tmp_path / "int.json",
            qwen=str(fake / "qwen"),
            endpoint=f"http://127.0.0.1:{srv.port}",
            timeout=15,
            health_timeout=2.0,
        )
        with pytest.raises(KeyboardInterrupt):
            qwen_run.run_exec(
                plan,
                parent_env={
                    "HOME": str(home),
                    "QWEN_FORCE_SANDBOX": "0",
                    "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
                },
            )
    assert "parent" in captured_pids and "grandchild" in captured_pids
    for role_name, pid in captured_pids.items():
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and pid_alive(pid):
            time.sleep(0.05)
        assert not pid_alive(pid), f"{role_name} pid {pid} survived interrupted process-group cleanup"


@pytest.mark.parametrize("bad_json", ['{"v": NaN}', '{"v": Infinity}', '{"v": -Infinity}'])
def test_strict_json_loads_rejects_non_standard_constants(bad_json: str) -> None:
    """Finding 3: NaN/Infinity/-Infinity are rejected by strict_json_loads and /api/tags."""
    with pytest.raises(ValueError, match="non-standard JSON constant"):
        qwen_run.strict_json_loads(bad_json)


def test_status_rejects_nan_in_api_tags(tmp_path: Path) -> None:
    """Finding 3: /api/tags containing NaN must resolve to unknown/not_ready."""
    home = tmp_path / "home"
    home.mkdir()
    fake = _make_fake_qwen(tmp_path, {"version": "0.15.10"}, name="fake-nan")
    with _StubOllama(
        tags_body=b'{"models": [{"name": "qwen4-code:latest", "size": NaN}]}'
    ) as srv:
        payload = qwen_run.collect_status(
            {
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_MODEL": "qwen4-code:latest",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
            health_timeout=2.0,
        )
        assert payload["ollama"]["reachable"] is True
        assert payload["model"]["state"] == "unknown"
        assert payload["ready"] is False


def test_exec_redacts_tool_names_and_preserves_jsonl_with_one_char_username(
    tmp_path: Path,
) -> None:
    """Finding 4: tool names are redacted and 1-char credentials never corrupt JSONL types."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    out_pkt = tmp_path / "redact-pkt.json"
    out_stream = tmp_path / "redact-stream.jsonl"
    secret_pw = "secret-tool-cred-99"
    fake = _make_fake_qwen(
        tmp_path,
        {
            "actions": [{"tool": f"custom_{secret_pw}_tool", "is_error": False}],
            "answer": f"used {secret_pw} ok",
        },
        name="fake-redact",
    )
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        # 1-char username "u" appears inside `"user"` event type - structural redaction must preserve it!
        endpoint = f"http://u:{secret_pw}@127.0.0.1:{srv.port}"
        proc = _run_cli(
            [
                "exec",
                "--cwd",
                str(work),
                "--output",
                str(out_pkt),
                "--stream-output",
                str(out_stream),
                "--health-timeout",
                "2",
            ],
            stdin="redact check",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": endpoint,
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        raw_pkt = out_pkt.read_text(encoding="utf-8")
        raw_stream = out_stream.read_text(encoding="utf-8")
        assert secret_pw not in raw_pkt
        assert secret_pw not in raw_stream
        assert secret_pw not in (proc.stdout + proc.stderr)
        pkt = qwen_run.strict_json_loads(raw_pkt)
        assert "<withheld>" in pkt["tools"][0]["name"]
        assert secret_pw not in pkt["tools"][0]["name"]
        # Every line of stream output must remain valid JSONL with structural "user" type intact!
        parsed_events = [qwen_run.strict_json_loads(ln) for ln in raw_stream.splitlines() if ln.strip()]
        assert any(ev.get("type") == "user" for ev in parsed_events)
        assert parsed_events[0]["type"] == "system" and parsed_events[0]["subtype"] == "init"
        assert parsed_events[-1]["type"] == "result"


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash required to run documented snippets")
def test_documented_exec_and_status_invocations_work_in_greenfield_non_git_dir(
    tmp_path: Path,
) -> None:
    """Finding 5: documented qwen/{exec,status}.md runner blocks work after flow-helpers-install.sh with no CPP_DIR."""
    home = tmp_path / "home"
    home.mkdir()
    greenfield = tmp_path / "empty-non-git"
    greenfield.mkdir()
    fake = _make_fake_qwen(tmp_path, {"answer": "GREENFIELD_DOC_OK"}, name="fake-doc-gf")

    # Install helpers into isolated HOME via flow-helpers-install.sh (checkout symlink mode).
    inst = subprocess.run(
        ["bash", str(ROOT / "scripts" / "flow-helpers-install.sh")],
        env={**os.environ, "FLOW_HELPERS_HOME": str(home), "HOME": str(home)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert inst.returncode == 0, inst.stdout + inst.stderr
    assert (home / ".claude" / "scripts" / "qwen-run.py").is_file()

    exec_doc = (ROOT / ".claude" / "commands" / "qwen" / "exec.md").read_text(encoding="utf-8")
    status_doc = (ROOT / ".claude" / "commands" / "qwen" / "status.md").read_text(encoding="utf-8")
    exec_block = next(
        b for b in re.findall(r"```bash\n(.*?)```", exec_doc, re.S) if 'python3 "$QWEN_RUNNER" exec' in b
    )
    status_block = next(
        b
        for b in re.findall(r"```bash\n(.*?)```", status_doc, re.S)
        if 'python3 "$QWEN_RUNNER" status --json' in b
    )
    # Redirect /tmp output paths inside the extracted exec block into tmp_path so the test stays isolated.
    exec_block_isolated = exec_block.replace("/tmp/qwen-exec-", f"{tmp_path}/qwen-exec-")

    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        env = {
            **os.environ,
            "HOME": str(home),
            "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
            "QWEN_MODEL": "qwen4-code:latest",
            "QWEN_FORCE_SANDBOX": "0",
            "PROMPT": "greenfield task",
            "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        env.pop("CLAUDE_PLUGIN_ROOT", None)
        env.pop("CPP_DIR", None)
        p_status = subprocess.run(
            ["bash", "-c", status_block],
            cwd=greenfield,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert p_status.returncode == 0, p_status.stdout + p_status.stderr
        assert qwen_run.strict_json_loads(p_status.stdout)["ready"] is True

        p_exec = subprocess.run(
            ["bash", "-c", exec_block_isolated],
            cwd=greenfield,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert p_exec.returncode == 0, p_exec.stdout + p_exec.stderr
        assert "qwen-run exec exited 0" in p_exec.stdout


def test_exec_refuses_permission_mode_mismatch_and_reports_honest_network_and_web_tools(
    tmp_path: Path,
) -> None:
    """Finding 6: exec refuses mismatched observed permission_mode and honestly reports network/web tools."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        fake_plan = _make_fake_qwen(
            tmp_path, {"permission_mode": "plan", "answer": "WRONG_MODE"}, name="fake-wrong-mode"
        )
        out_bad = tmp_path / "wrong-mode.json"
        p_bad = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_bad), "--health-timeout", "2"],
            stdin="task",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake_plan}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert p_bad.returncode == 3
        assert "observed permission_mode 'plan'" in p_bad.stderr
        assert not out_bad.exists()

        fake_web = _make_fake_qwen(
            tmp_path,
            {"actions": [{"tool": "web_search", "is_error": False}], "answer": "WEB_USED"},
            name="fake-web-exec",
        )
        out_web = tmp_path / "web-exec.json"
        p_web = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_web), "--health-timeout", "2"],
            stdin="search",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake_web}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert p_web.returncode == 0, p_web.stdout + p_web.stderr
        pkt = qwen_run.strict_json_loads(out_web.read_text(encoding="utf-8"))
        assert pkt["network"] == "unrestricted (exec)"
        assert pkt["web_tools_used"] == ["web_search"]
        assert pkt["requested_approval_mode"] == "yolo"
        assert pkt["observed_permission_mode"] == "yolo"


@pytest.mark.parametrize(
    "bad_args,expected_flag",
    [
        (["--timeout", "nan", "--timeout", "5"], "--timeout"),
        (["--timeout", "5", "--timeout", "10"], "--timeout"),
        (["--health-timeout", "0", "--health-timeout", "2"], "--health-timeout"),
        (["--timeout", "-inf"], "--timeout"),
        (["--timeout", "--help"], "--timeout"),
        (["--timeout", "--receipt"], "--timeout"),
    ],
)
def test_exec_cli_duplicate_and_flag_timeout_args_all_exit_3(
    bad_args: list[str], expected_flag: str, tmp_path: Path
) -> None:
    """Finding 7 / Pass 2 #6: duplicate, non-finite, and flag-swallowing timeout args exit 3 before launch."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    out_pkt = tmp_path / "timeout-edge.json"
    fake = _make_fake_qwen(tmp_path, {"answer": "SHOULD_NOT_LAUNCH"}, name="fake-to-edge")
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        proc = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_pkt), *bad_args],
            stdin="hello",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "QWEN_RUN: refused" in proc.stderr
    assert expected_flag in proc.stderr
    assert "unreachable" not in proc.stderr
    assert not out_pkt.exists()
    assert not (fake / "record.json").exists()


def test_library_timeout_validation_rejects_nan_bool_and_overflow(tmp_path: Path) -> None:
    """Finding 7: library entrypoints raise Refused (never OverflowError) on nan/bool/10**400."""
    for bad_t in (float("nan"), True, False, 0, -1):
        plan = qwen_run.ExecPlan(
            cwd=tmp_path,
            prompt_text="x",
            output=tmp_path / "x.json",
            timeout=bad_t,  # type: ignore[arg-type]
        )
        with pytest.raises(qwen_run.Refused, match="--timeout"):
            qwen_run.run_exec(plan, parent_env={"HOME": str(tmp_path)})

    for bad_ht in (10**400, float("inf"), float("nan"), True):
        plan = qwen_run.ExecPlan(
            cwd=tmp_path,
            prompt_text="x",
            output=tmp_path / "y.json",
            health_timeout=bad_ht,  # type: ignore[arg-type]
        )
        with pytest.raises(qwen_run.Refused, match="--health-timeout"):
            qwen_run.run_exec(plan, parent_env={"HOME": str(tmp_path)})
        with pytest.raises(qwen_run.Refused, match="--health-timeout"):
            qwen_run.collect_status({"HOME": str(tmp_path)}, health_timeout=bad_ht)  # type: ignore[arg-type]


def test_status_stderr_only_flag_invalid_utf8_and_shared_deadline(tmp_path: Path) -> None:
    """Finding 8: stderr-only --output-format is rejected, invalid UTF-8 keeps JSON, shared deadline applies to CLI."""
    home = tmp_path / "home"
    home.mkdir()
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        # 1. stderr says "unknown flag: --output-format" with exit 0 -> NOT ready!
        fake_err_flag = _make_fake_qwen(
            tmp_path, {"version": "0.15.10", "help_stderr_only_flag": True}, name="fake-err-flag"
        )
        p1 = qwen_run.collect_status(
            {
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "PATH": f"{fake_err_flag}{os.pathsep}{os.environ.get('PATH', '')}",
            },
            health_timeout=2.0,
        )
        assert p1["cli"]["stream_json_supported"] is False
        assert p1["ready"] is False

        # 2. Invalid UTF-8 bytes on --version stderr still yields valid JSON in status --json
        fake_bad_utf8 = _make_fake_qwen(
            tmp_path,
            {"version": "0.15.10", "version_raw_stderr_hex": "fffe80"},
            name="fake-bad-utf8",
        )
        proc_utf8 = _run_cli(
            ["status", "--json", "--health-timeout", "2"],
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "PATH": f"{fake_bad_utf8}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert proc_utf8.returncode == 0, proc_utf8.stdout + proc_utf8.stderr
        assert qwen_run.strict_json_loads(proc_utf8.stdout)["ready"] is True

        # 3. Slow CLI check exceeding shared health deadline -> not_ready within deadline
        fake_slow_cli = _make_fake_qwen(
            tmp_path,
            {"version": "0.15.10", "version_sleep_seconds": 0.6},
            name="fake-slow-cli",
        )
        t0 = time.monotonic()
        p_slow = qwen_run.collect_status(
            {
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "PATH": f"{fake_slow_cli}{os.pathsep}{os.environ.get('PATH', '')}",
            },
            health_timeout=0.15,
        )
        elapsed = time.monotonic() - t0
        assert p_slow["ready"] is False
        assert p_slow["status"] == "not_ready"
        assert elapsed < 0.55


def test_atomic_write_leaves_no_partial_artifact_on_write_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 9: failed write leaves neither target artifact nor leftover temp files."""
    out_dir = tmp_path / "artifacts"
    out_dir.mkdir()
    target = out_dir / "packet.json"

    real_fdopen = os.fdopen

    class _FailingHandle:
        def __init__(self, real: Any) -> None:
            self._real = real

        def write(self, data: str) -> int:
            self._real.write(data[:20])
            self._real.flush()
            raise OSError("simulated RLIMIT_FSIZE / ENOSPC")

        def flush(self) -> None:
            self._real.flush()

        def __enter__(self) -> _FailingHandle:
            return self

        def __exit__(self, *args: Any) -> None:
            self._real.close()

    monkeypatch.setattr(
        os, "fdopen", lambda fd, *a, **kw: _FailingHandle(real_fdopen(fd, *a, **kw))
    )
    with pytest.raises(OSError, match="simulated RLIMIT_FSIZE"):
        qwen_run._write_new_private_file(out_dir, target.name, "X" * 1000)

    assert not target.exists()
    assert list(out_dir.iterdir()) == []


def test_validators_reject_incomplete_status_and_exec_packets_and_bool_counts() -> None:
    """Finding 10: validators reject missing versions/catalogue/identities and bool counts."""
    bad_status_ver: dict[str, Any] = {
        "schema": qwen_run.STATUS_SCHEMA,
        "status": "ready",
        "ready": True,
        "server": "configured QWEN_OLLAMA_URL (value withheld)",
        "url_configured": True,
        "sandbox_mode": "forced-off",
        "ollama": {"reachable": True, "version": "", "error": None},
        "model": {
            "configured": "qwen4-code:latest",
            "state": "present",
            "served_models": ["qwen4-code:latest"],
            "suggested_models": ["qwen4-code:latest"],
            "error": None,
        },
        "cli": {"installed": True, "version": "0.15.10", "stream_json_supported": True, "error": None},
        "provenance": qwen_run.PROVENANCE,
        "network": "local-only (no-web)",
    }
    with pytest.raises(qwen_run.Refused, match="missing version"):
        qwen_run.validate_status_payload(bad_status_ver)

    bad_status_cat = json.loads(json.dumps(bad_status_ver))
    bad_status_cat["ollama"]["version"] = "0.40.21"
    bad_status_cat["model"]["served_models"] = []
    with pytest.raises(qwen_run.Refused, match="served_models"):
        qwen_run.validate_status_payload(bad_status_cat)

    base_exec: dict[str, Any] = {
        "schema": qwen_run.EXEC_PACKET_SCHEMA,
        "command": "exec",
        "qwen_version": "0.15.10",
        "ollama_version": "0.40.21",
        "model": "qwen4-code:latest",
        "server": "configured QWEN_OLLAMA_URL (value withheld)",
        "network": qwen_run.EXEC_NETWORK_POSTURE,
        "session_id": "sess-1",
        "requested_approval_mode": "yolo",
        "observed_permission_mode": "yolo",
        "sandbox_enabled": False,
        "cwd": "/work",
        "answer": "ok",
        "tools": [{"id": "c1", "name": "write_file", "state": "DONE"}],
        "tool_attempts": True,  # bool masquerading as int 1!
        "tool_errors": False,  # bool masquerading as int 0!
        "web_tools_used": [],
        "stdout_bytes": 100,
        "truncated": False,
        "provenance": qwen_run.PROVENANCE,
        "receipt": "refused: advisory",
    }
    with pytest.raises(qwen_run.Refused, match="tool counts"):
        qwen_run.validate_exec_packet(base_exec)

    missing_sid = dict(base_exec, tool_attempts=1, tool_errors=0, session_id="")
    with pytest.raises(qwen_run.Refused, match="session_id"):
        qwen_run.validate_exec_packet(missing_sid)


def test_exec_allows_prose_discussing_api_error_while_refusing_banner(tmp_path: Path) -> None:
    """Finding 11: prose quoting [API Error: ...] succeeds; terminal banner starting with [API Error refuses."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        prose = "The issue happens when the CLI emits [API Error: timeout] on an offline server."
        fake_prose = _make_fake_qwen(tmp_path, {"answer": prose}, name="fake-prose-api")
        out_ok = tmp_path / "prose-ok.json"
        p_ok = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_ok), "--health-timeout", "2"],
            stdin="explain bug",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake_prose}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert p_ok.returncode == 0, p_ok.stdout + p_ok.stderr
        assert qwen_run.strict_json_loads(out_ok.read_text(encoding="utf-8"))["answer"] == prose

        fake_banner = _make_fake_qwen(
            tmp_path,
            {"answer": "  [API Error: Request timeout after 154s]"},
            name="fake-banner-api",
        )
        out_bad = tmp_path / "banner-bad.json"
        p_bad = _run_cli(
            ["exec", "--cwd", str(work), "--output", str(out_bad), "--health-timeout", "2"],
            stdin="run",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake_banner}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert p_bad.returncode == 3
        assert "API error despite exit 0" in p_bad.stderr
        assert not out_bad.exists()


# --- #2079 Pass 3 regressions (Codex Pass 2 items 1-4) ---


def test_exec_one_char_username_preserves_canonical_web_tools_used(tmp_path: Path) -> None:
    """Pass 2 #1: 1-char username 'e' must not erase observed web_search/web_fetch in web_tools_used."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    out_pkt = tmp_path / "web-e.json"
    out_stream = tmp_path / "web-e.jsonl"
    fake = _make_fake_qwen(
        tmp_path,
        {
            "actions": [
                {"tool": "web_search", "is_error": False},
                {"tool": "web_fetch", "is_error": False},
            ],
            "answer": "fetched ok",
        },
        name="fake-web-e",
    )
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        proc = _run_cli(
            [
                "exec",
                "--cwd",
                str(work),
                "--output",
                str(out_pkt),
                "--stream-output",
                str(out_stream),
                "--health-timeout",
                "2",
            ],
            stdin="search",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://e:secret-pw-123@127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        pkt = qwen_run.strict_json_loads(out_pkt.read_text(encoding="utf-8"))
        qwen_run.validate_exec_packet(pkt)
        assert pkt["web_tools_used"] == ["web_fetch", "web_search"]
        assert [t["name"] for t in pkt["tools"]] == ["web_search", "web_fetch"]
        assert "secret-pw-123" not in out_pkt.read_text(encoding="utf-8")
        assert "secret-pw-123" not in out_stream.read_text(encoding="utf-8")


def test_exec_redacts_unvalidated_role_and_dynamic_usage_keys(tmp_path: Path) -> None:
    """Pass 2 #2: unvalidated message.role and dynamic usage keys must not leak endpoint markers."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    out_pkt = tmp_path / "role-usage.json"
    out_stream = tmp_path / "role-usage.jsonl"
    secret = "secret-role-usage-marker-88"
    fake = _make_fake_qwen(
        tmp_path,
        {
            "assistant_role": f"assistant-{secret}",
            "usage": {f"dyn_{secret}": f"val_{secret}"},
            "answer": "ok",
        },
        name="fake-role-usage",
    )
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        proc = _run_cli(
            [
                "exec",
                "--cwd",
                str(work),
                "--output",
                str(out_pkt),
                "--stream-output",
                str(out_stream),
                "--health-timeout",
                "2",
            ],
            stdin="check",
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://u:{secret}@127.0.0.1:{srv.port}",
                "QWEN_FORCE_SANDBOX": "0",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        raw_pkt = out_pkt.read_text(encoding="utf-8")
        raw_stream = out_stream.read_text(encoding="utf-8")
        assert secret not in raw_pkt
        assert secret not in raw_stream
        assert secret not in (proc.stdout + proc.stderr)
        for ln in raw_stream.splitlines():
            if ln.strip():
                qwen_run.strict_json_loads(ln)


@pytest.mark.parametrize(
    "bad_help",
    [
        "unknown flag: --output-format\n",
        "  --output-format-version  show version\n",
        "Error: unrecognized option --output-format\n",
    ],
)
def test_status_rejects_loose_output_format_substrings_on_help_stdout(
    bad_help: str, tmp_path: Path
) -> None:
    """Pass 2 #3: loose --output-format substrings on --help stdout must not report ready."""
    home = tmp_path / "home"
    home.mkdir()
    fake = _make_fake_qwen(
        tmp_path,
        {"version": "0.15.10", "help_stdout": bad_help},
        name=f"fake-help-{abs(hash(bad_help))}",
    )
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        payload = qwen_run.collect_status(
            {
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "PATH": f"{fake}{os.pathsep}{os.environ.get('PATH', '')}",
            },
            health_timeout=2.0,
        )
        assert payload["cli"]["stream_json_supported"] is False
        assert payload["ready"] is False


def test_status_json_emits_valid_json_on_invalid_exec_format_oserror(tmp_path: Path) -> None:
    """Pass 2 #4: OSError (ENOEXEC) during CLI probe still produces valid status --json output."""
    home = tmp_path / "home"
    home.mkdir()
    bad_bin_dir = tmp_path / "bad-bin"
    bad_bin_dir.mkdir()
    bad_qwen = bad_bin_dir / "qwen"
    bad_qwen.write_bytes(b"\x7fELF\x00\x00\x00\x00invalid-exec-format")
    bad_qwen.chmod(0o755)
    with _StubOllama(models=["qwen4-code:latest"]) as srv:
        proc = _run_cli(
            ["status", "--json", "--health-timeout", "2"],
            env={
                "HOME": str(home),
                "QWEN_OLLAMA_URL": f"http://127.0.0.1:{srv.port}",
                "PATH": f"{bad_bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            },
        )
        assert proc.returncode == 3, proc.stdout + proc.stderr
        payload = qwen_run.strict_json_loads(proc.stdout)
        qwen_run.validate_status_payload(payload)
        assert payload["ready"] is False
        assert payload["status"] == "not_ready"
        assert payload["cli"]["error"] is not None


def test_qwen_run_cli_prefers_own_root_over_competing_pythonpath(tmp_path: Path) -> None:
    """Pass 5 #1: PYTHONPATH=<older-checkout>:<current-checkout> must still load own lib/qwen_run.py."""
    older = tmp_path / "older-checkout"
    (older / "lib").mkdir(parents=True)
    (older / "lib" / "qwen_run.py").write_text(
        "raise RuntimeError('shadowed-by-older-checkout')\n",
        encoding="utf-8",
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "PYTHONHOME")
    }
    env["PYTHONPATH"] = f"{older}{os.pathsep}{ROOT}"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "shadowed-by-older-checkout" not in proc.stderr
    assert proc.stderr.splitlines()[-1] == "QWEN_RUN_EXIT=0"
