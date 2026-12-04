"""Owner option A: authoritative authenticated fetch at write, offline CI."""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_counter_model_facts import SCRIPT, facts_receipt, load, packet

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "controls/counter-model-facts-fetch"
spec = importlib.util.spec_from_file_location("facts_fetch_fixture", CONTROL / "fixture.py")
assert spec is not None and spec.loader is not None
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="receipt artifact binding requires git")


@pytest.fixture(autouse=True)
def no_live_credentials(monkeypatch):
    for key in ("KYLE_SUBSTRATE", "KYLE_SESSION_ID", "KYLE_MCP_TOKEN"):
        monkeypatch.delenv(key, raising=False)
        assert not os.environ.get(key)


@requires_git
def test_authenticated_get_emits_real_receipt_then_render_and_ci_are_offline(tmp_path):
    with support.writer_case(tmp_path, SCRIPT, packet()) as context:
        result = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        paths = list(context.receipts.glob("*.json"))
        assert len(paths) == 1
        receipt = json.loads(paths[0].read_text())
        assert receipt["implementer_evidence"]["kind"] == "rollout_facts"
        assert receipt["implementers"] == ["codex/gpt-6-astra", "codex/gpt-6.1-sol"]
        assert len(context.events) == 1 and context.events[0]["authenticated"] is True
        assert context.events[0]["session_id"] == support.AUTH_ID
        assert support.AUTH_ID != str(context.packet["envelope"]["caller_session_id"])
        assert context.events[0]["internal_header"] is None
        offline = {key: value for key, value in context.env.items() if not key.startswith("KYLE_")}
        rendered = subprocess.run([sys.executable, str(SCRIPT), "render", "--required", "--receipt", str(paths[0])],
                                  cwd=context.repo, env=offline, capture_output=True, text=True)
        assert rendered.returncode == 0, rendered.stderr
        assert "write-time authenticated fetch required" in rendered.stdout
        assert "retained shape/digests only" in rendered.stdout
        context.git("add", "docs")
        context.git("commit", "-qm", "receipt")
        for mode in ("gate", "enrolment"):
            checked = subprocess.run([sys.executable, str(SCRIPT), "enrolment", "--root", str(context.repo),
                                      "--branch", "case-review", "--mode", mode],
                                     env=offline, capture_output=True, text=True)
            assert checked.returncode == 10, checked.stdout + checked.stderr
            assert "shape/digests only" in checked.stdout
        assert len(context.events) == 1, "offline readers must not repeat the authoritative write-time GET"


@pytest.mark.parametrize("behavior,diagnostic", [
    ("forged-uuid", "HTTP 404"), ("forged-digest", "immutable evidence record mismatch"),
    ("wrong-response-id", "immutable evidence record mismatch"),
    ("wrong-response-digest", "immutable evidence record mismatch"),
    ("boolean-response", "immutable evidence record mismatch"),
    ("float-response", "immutable evidence record mismatch"),
    ("status-401", "HTTP 401"), ("status-403", "HTTP 403"), ("status-503", "HTTP 503"),
    ("redirect", "HTTP 302"), ("connection-refused", "immutable evidence fetch failed"),
    ("oversize-response", "exceeds the bounded reply size"),
    ("duplicate-response", "duplicate JSON key"), ("extra-response-field", "closed schema"),
])
@requires_git
def test_forged_or_unavailable_server_evidence_is_refused_at_actual_write(tmp_path, behavior, diagnostic):
    with support.writer_case(tmp_path, SCRIPT, packet(), behavior) as context:
        result = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert result.returncode == 1, result.stdout + result.stderr
        assert "COUNTER_MODEL_EVIDENCE: REFUSED" in result.stderr
        assert diagnostic in result.stderr
        assert "PRIVATE_SERVER_ERROR_MUST_NOT_ESCAPE" not in result.stdout + result.stderr
        assert not list(context.receipts.glob("*.json"))
        assert not context.traps


@requires_git
def test_existing_http_proxy_variables_do_not_receive_session_credentials(tmp_path):
    with support.writer_case(tmp_path, SCRIPT, packet()) as context:
        context.env.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1", NO_PROXY="")
        result = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert len(context.events) == 1 and context.events[0]["authenticated"]
        assert not context.traps


def test_enrolment_policy_checks_facts_shape_and_digest_without_fetch(monkeypatch):
    module = load()

    def no_fetch(*args):
        raise AssertionError("CI must not fetch")

    monkeypatch.setattr(module, "verify_rollout_facts_origin", no_fetch)
    receipt = facts_receipt()
    assert module.required_review_problems(receipt) == []
    receipt["implementer_evidence"]["observation"]["envelope_sha256"] = "0" * 64
    assert receipt["implementer_evidence"]["observation"]["envelope_sha256"] == "0" * 64
    assert any("digest mismatch" in issue for issue in module.required_review_problems(receipt))


@requires_git
def test_actual_writer_without_fetch_guard_accepts_forged_uuid(tmp_path):
    tree = ast.parse(SCRIPT.read_text())
    guards = [node for node in tree.body
              if isinstance(node, ast.FunctionDef) and node.name == "verify_rollout_facts_origin"]
    assert len(guards) == 1
    guards[0].body = [ast.Return(value=ast.Constant(value=None))]
    mutant = tmp_path / "skip-fetch.py"
    mutant.write_text(ast.unparse(ast.fix_missing_locations(tree)))
    with support.writer_case(tmp_path, mutant, packet(), "forged-uuid") as context:
        result = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert len(list(context.receipts.glob("*.json"))) == 1
        assert context.events == [], "the planted defect must actually skip the GET"


@requires_git
def test_new_reviewed_seal_writes_receipt_only_after_authenticated_matching_fetch(tmp_path):
    source = json.loads((ROOT / 'tests/fixtures/counter_model/facts/persisted-metadata-fix/available.json').read_text())
    with support.writer_case(tmp_path, SCRIPT, source) as context:
        result = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert len(list(context.receipts.glob('*.json'))) == 1
        assert len(context.events) == 1 and context.events[0]['authenticated'] is True
