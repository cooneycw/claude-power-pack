"""Owner option A: authoritative authenticated fetch at write, offline CI."""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_counter_model_facts import FIXTURES, PROJECTION, SCRIPT, facts_receipt, load, packet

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


@requires_git
def test_enrolment_policy_checks_facts_shape_and_digest_without_fetch(tmp_path, monkeypatch):
    for git_var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        monkeypatch.delenv(git_var, raising=False)
    module = load()

    def no_fetch(*args):
        raise AssertionError("CI must not fetch")

    monkeypatch.setattr(module, "verify_rollout_facts_origin", no_fetch)
    receipt = facts_receipt(tmp_path)
    facts_repo = tmp_path / "facts-repo"
    assert module.required_review_problems(receipt, repo_root=facts_repo) == []
    receipt["implementer_evidence"]["observation"]["envelope_sha256"] = "0" * 64
    assert receipt["implementer_evidence"]["observation"]["envelope_sha256"] == "0" * 64
    assert any("digest mismatch" in issue for issue in module.required_review_problems(receipt, repo_root=facts_repo))


@requires_git
def test_actual_writer_without_fetch_guard_accepts_forged_uuid(tmp_path):
    tree = ast.parse(SCRIPT.read_text())
    guards = [node for node in tree.body
              if isinstance(node, ast.FunctionDef) and node.name == "verify_rollout_facts_origin"]
    assert len(guards) == 1
    guards[0].body = [ast.Return(value=ast.Constant(value=None))]
    mutant = tmp_path / "scripts" / "skip-fetch.py"
    mutant.parent.mkdir()
    shutil.copytree(ROOT / "lib" / "counter_model", tmp_path / "lib" / "counter_model", dirs_exist_ok=True)
    shutil.copyfile(PROJECTION, mutant.with_name(PROJECTION.name))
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


@pytest.fixture
def projection(tmp_path):
    approved = (FIXTURES / "model-projection.json").read_bytes()
    digest = hashlib.sha256(approved).hexdigest()

    def bind(payload=approved, expected=digest):
        directory = tmp_path / "consumer" / "scripts"
        directory.mkdir(parents=True)
        shutil.copytree(
            ROOT / "lib" / "counter_model",
            tmp_path / "consumer" / "lib" / "counter_model",
            dirs_exist_ok=True,
        )
        writer = directory / SCRIPT.name
        source = SCRIPT.read_bytes()
        prefix = b"CODEX_MODEL_PROJECTION_SHA256: str | None = "
        declaration, = (line for line in source.splitlines() if line.startswith(prefix))
        writer.write_bytes(source.replace(declaration, prefix + repr(expected).encode("ascii"), 1))
        if payload is not None:
            (directory / "counter-model-codex-projection.json").write_bytes(payload)
        return writer

    return approved, digest, bind


def _projected_packet(model="gpt-6.2-sol", effort="medium"):
    source = json.loads((FIXTURES / "persisted-metadata-fix" / "available.json").read_bytes())
    turns = source["envelope"]["observation"]["facts"]["turns"]
    old, = (turn for turn in turns if turn["model"] == "gpt-6.1-sol")
    old.update(model=model, effort=effort)
    return source


@requires_git
def test_projection_reader_seal_requires_authenticated_fetch(tmp_path):
    pin = json.loads((FIXTURES / "pin.json").read_bytes())["projection_reader"]
    source = _projected_packet()
    facts = source["envelope"]["observation"]["facts"]
    assert facts["reader_sha256"] != pin["reader_sha256"]
    # Construct the new seal carrier. The owned server fixture reseals this
    # packet and exercises matching fetch without claiming a live Kyle capture.
    facts["reader_sha256"] = pin["reader_sha256"]
    with support.writer_case(tmp_path, SCRIPT, source) as context:
        written = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert written.returncode == 0, written.stdout + written.stderr
        receipt, = context.receipts.glob("*.json")
        observation = json.loads(receipt.read_bytes())["implementer_evidence"]["observation"]
        assert observation["envelope"]["observation"]["facts"]["reader_sha256"] == pin["reader_sha256"]
        assert len(context.events) == 1 and context.events[0]["authenticated"] is True


@requires_git
def test_projection_writer_authenticates_gpt_6_2_sol_and_validates_offline(tmp_path, projection):
    _, _, bind = projection
    writer = bind()
    with support.writer_case(tmp_path, writer, _projected_packet()) as context:
        written = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert written.returncode == 0, written.stderr
        receipt, = context.receipts.glob("*.json")
        data = json.loads(receipt.read_bytes())
        assert data["implementers"] == ["codex/gpt-6-astra", "codex/gpt-6.2-sol"]
        assert len(context.events) == 1 and context.events[0]["authenticated"] is True
        offline = {key: value for key, value in context.env.items() if not key.startswith("KYLE_")}
        validated = subprocess.run([sys.executable, str(writer), "validate", "--required",
                                    "--dir", str(context.receipts)],
                                   cwd=context.repo, env=offline, capture_output=True, text=True)
        assert validated.returncode == 0, validated.stdout + validated.stderr
        assert len(context.events) == 1


@requires_git
def test_projection_writer_records_both_known_models_in_mixed_rollout(tmp_path, projection):
    _, _, bind = projection
    source = _projected_packet()
    turns = source["envelope"]["observation"]["facts"]["turns"]
    turns[0].update(model="gpt-6.1-sol", effort="medium")
    turns[1].update(model="gpt-6.2-sol", effort="medium")
    with support.writer_case(tmp_path, bind(), source) as context:
        written = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert written.returncode == 0, written.stderr
        receipt, = context.receipts.glob("*.json")
        assert json.loads(receipt.read_bytes())["implementers"] == ["codex/gpt-6.1-sol", "codex/gpt-6.2-sol"]
        assert len(context.events) == 1 and context.events[0]["authenticated"] is True


@pytest.mark.parametrize(("model", "effort", "diagnostic"), [
    ("fixture-unlisted", "medium", "codex_model_not_projected"),
    ("gpt-6.2-sol", "high", "codex_effort_not_projected"),
])
@requires_git
def test_projection_writer_refuses_unlisted_model_or_effort(tmp_path, projection, model, effort, diagnostic):
    approved, _, bind = projection
    rows = json.loads(approved)["model_efforts"]
    assert model not in rows or effort not in rows[model]
    with support.writer_case(tmp_path, bind(), _projected_packet(model, effort)) as context:
        refused = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert refused.returncode == 1, refused.stdout + refused.stderr
        assert f"COUNTER_MODEL_EVIDENCE: REFUSED - {diagnostic}" in refused.stderr
        assert not list(context.receipts.glob("*.json"))
        assert context.events == []


@pytest.mark.parametrize("location", ["missing", "unreadable"])
@requires_git
def test_projection_writer_reports_unavailable_data_before_fetch(tmp_path, projection, location):
    _, _, bind = projection
    writer = bind(payload=None)
    projection_path = writer.with_name(PROJECTION.name)
    assert not projection_path.exists()
    if location == "unreadable":
        projection_path.mkdir()
        with pytest.raises(OSError):
            projection_path.read_bytes()
    with support.writer_case(tmp_path, writer, _projected_packet()) as context:
        result = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert result.returncode == 1, result.stdout + result.stderr
        assert "COUNTER_MODEL_EVIDENCE: UNKNOWN - codex_model_projection_unavailable" in result.stderr
        assert str(projection_path) not in result.stderr
        assert not list(context.receipts.glob("*.json"))
        assert context.events == []


@pytest.mark.parametrize("defect", ["missing-pin", "wrong-digest", "tampered-list", "duplicate-key", "malformed-json"])
@requires_git
def test_projection_writer_refuses_invalid_binding_before_fetch(tmp_path, projection, defect):
    approved, digest, bind = projection
    payload, expected = approved, digest
    if defect == "missing-pin":
        expected = None
    elif defect == "wrong-digest":
        expected = "0" * 64
        assert expected != digest
    elif defect == "tampered-list":
        payload = approved.replace(b'"gpt-6.2-sol":["medium"]', b'"gpt-6.2-sol":["high","medium"]')
        assert hashlib.sha256(payload).hexdigest() != expected
    elif defect == "duplicate-key":
        payload = approved.replace(b'"schema_version":1', b'"schema_version":1,"schema_version":1')
        assert payload.count(b'"schema_version"') == 2
        expected = hashlib.sha256(payload).hexdigest()
    elif defect == "malformed-json":
        payload = approved[:-2]
        with pytest.raises(json.JSONDecodeError):
            json.loads(payload)
        expected = hashlib.sha256(payload).hexdigest()
    with support.writer_case(tmp_path, bind(payload, expected), _projected_packet()) as context:
        refused = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert refused.returncode == 1, refused.stdout + refused.stderr
        assert "COUNTER_MODEL_EVIDENCE: REFUSED - codex_model_projection_mismatch" in refused.stderr
        assert not list(context.receipts.glob("*.json"))
        assert context.events == []


@pytest.mark.parametrize("location", ["checkout", "installed-bundle"])
@requires_git
def test_vendored_projection_reaches_real_writer(tmp_path, location):
    writer = SCRIPT
    if location == "installed-bundle":
        if shutil.which("bash") is None:
            pytest.skip("helper installation requires bash")
        from tests.test_codex_skill_sync import codex_skill_sync

        command = codex_skill_sync.SOURCE_ROOT / "flow" / "auto.md"
        bundle = tmp_path / "flow-auto"
        for relative, contents in codex_skill_sync.generate_skill(command, "flow", {}).items():
            destination = bundle / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(contents, encoding="utf-8")
        assert (bundle / "scripts" / PROJECTION.name).read_bytes() == PROJECTION.read_bytes()
        home = tmp_path / "home"
        installed = subprocess.run(
            ["bash", str(ROOT / "scripts/flow-helpers-install.sh")],
            env={**os.environ, "FLOW_HELPERS_HOME": str(home), "FLOW_HELPERS_SOURCE": str(bundle / "scripts")},
            capture_output=True, text=True,
        )
        assert installed.returncode == 0, installed.stdout + installed.stderr
        assert "FLOW_HELPERS_MANIFEST: verified" in installed.stdout
        writer = home / ".claude" / "scripts" / SCRIPT.name
        assert writer.read_bytes() == SCRIPT.read_bytes()
        assert writer.with_name(PROJECTION.name).read_bytes() == PROJECTION.read_bytes()

    with support.writer_case(tmp_path, writer, _projected_packet()) as context:
        written = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert written.returncode == 0, written.stdout + written.stderr
        receipt, = context.receipts.glob("*.json")
        assert json.loads(receipt.read_bytes())["implementers"] == ["codex/gpt-6-astra", "codex/gpt-6.2-sol"]
        assert len(context.events) == 1 and context.events[0]["authenticated"] is True
        if location == "installed-bundle":
            installed_projection = writer.with_name(PROJECTION.name)
            installed_projection.write_bytes(installed_projection.read_bytes() + b"\n")
            assert installed_projection.read_bytes() != PROJECTION.read_bytes()
            refused = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
            assert refused.returncode == 1, refused.stdout + refused.stderr
            assert "COUNTER_MODEL_EVIDENCE: REFUSED - codex_model_projection_mismatch" in refused.stderr
            assert len(context.events) == 1
            assert list(context.receipts.glob("*.json")) == [receipt]


@requires_git
def test_authenticated_write_with_unmeasured_cli_version_warns_records_and_validates_offline(tmp_path):
    source = packet()
    source["envelope"]["observation"]["facts"]["cli_version"] = "9.9.9"
    with support.writer_case(tmp_path, SCRIPT, source) as context:
        written = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert written.returncode == 0, written.stdout + written.stderr
        assert "COUNTER_MODEL_FACTS_WARNING" not in written.stdout
        warnings = [ln for ln in written.stderr.splitlines() if ln.startswith("COUNTER_MODEL_FACTS_WARNING:")]
        assert len(warnings) == 1, written.stderr
        assert "9.9.9" in warnings[0]
        assert "measured set is evidence, not a gate" in warnings[0]
        receipt_path, = context.receipts.glob("*.json")
        receipt = json.loads(receipt_path.read_text())
        evidence = receipt["implementer_evidence"]
        assert evidence["cli_version"] == "9.9.9"
        assert evidence["cli_version_measured"] is False
        assert evidence["observation"] == context.packet
        assert len(context.events) == 1 and context.events[0]["authenticated"] is True

        offline = {key: value for key, value in context.env.items() if not key.startswith("KYLE_")}
        validated = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--dir", str(context.receipts)],
            cwd=context.repo, env=offline, capture_output=True, text=True,
        )
        assert validated.returncode == 0, validated.stdout + validated.stderr
        rendered = subprocess.run(
            [sys.executable, str(SCRIPT), "render", "--required", "--receipt", str(receipt_path)],
            cwd=context.repo, env=offline, capture_output=True, text=True,
        )
        assert rendered.returncode == 0, rendered.stderr
        assert "unmeasured codex cli_version=9.9.9" in rendered.stdout

        # Commit the unmeasured receipt and exercise offline enrolment before tampering.
        context.git("add", "docs")
        context.git("commit", "-qm", "unmeasured-facts-receipt")
        for mode in ("gate", "enrolment"):
            enrolled = subprocess.run(
                [sys.executable, str(SCRIPT), "enrolment", "--root", str(context.repo),
                 "--branch", "case-review", "--mode", mode],
                env=offline, capture_output=True, text=True,
            )
            assert enrolled.returncode == 10, enrolled.stdout + enrolled.stderr
            assert receipt_path.name in enrolled.stdout
            assert "shape/digests only" in enrolled.stdout
        assert len(context.events) == 1, "offline enrolment must not repeat the write-time GET"

        # Forging cli_version_measured=True in the stored receipt must fail offline validation.
        receipt["implementer_evidence"]["cli_version_measured"] = True
        receipt_path.write_text(json.dumps(receipt))
        forged = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--dir", str(context.receipts)],
            cwd=context.repo, env=offline, capture_output=True, text=True,
        )
        assert forged.returncode == 1, forged.stdout + forged.stderr
        assert "unmeasured" in (forged.stdout + forged.stderr)

        # Stripping both version fields from a 9.9.9 receipt must fail offline validation.
        del receipt["implementer_evidence"]["cli_version"]
        del receipt["implementer_evidence"]["cli_version_measured"]
        receipt_path.write_text(json.dumps(receipt))
        stripped = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--required", "--dir", str(context.receipts)],
            cwd=context.repo, env=offline, capture_output=True, text=True,
        )
        assert stripped.returncode == 1, stripped.stdout + stripped.stderr
        assert "requires cli_version and cli_version_measured" in (stripped.stdout + stripped.stderr)


@requires_git
def test_generated_codex_skill_helper_handles_unmeasured_facts_write_and_offline_read(tmp_path):
    if shutil.which("bash") is None:
        pytest.skip("helper installation requires bash")
    from tests.test_codex_skill_sync import codex_skill_sync

    command = codex_skill_sync.SOURCE_ROOT / "flow" / "auto.md"
    bundle = tmp_path / "flow-auto"
    for relative, contents in codex_skill_sync.generate_skill(command, "flow", {}).items():
        destination = bundle / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(contents, encoding="utf-8")
    home = tmp_path / "home"
    installed = subprocess.run(
        ["bash", str(ROOT / "scripts/flow-helpers-install.sh")],
        env={**os.environ, "FLOW_HELPERS_HOME": str(home), "FLOW_HELPERS_SOURCE": str(bundle / "scripts")},
        capture_output=True, text=True,
    )
    assert installed.returncode == 0, installed.stdout + installed.stderr
    writer = home / ".claude" / "scripts" / SCRIPT.name
    source = packet()
    source["envelope"]["observation"]["facts"]["cli_version"] = "9.9.9"
    with support.writer_case(tmp_path, writer, source) as context:
        written = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert written.returncode == 0, written.stdout + written.stderr
        warnings = [ln for ln in written.stderr.splitlines() if ln.startswith("COUNTER_MODEL_FACTS_WARNING:")]
        assert len(warnings) == 1 and "9.9.9" in warnings[0]
        assert "COUNTER_MODEL_FACTS_WARNING" not in written.stdout
        receipt_path, = context.receipts.glob("*.json")
        evidence = json.loads(receipt_path.read_text())["implementer_evidence"]
        assert evidence["cli_version"] == "9.9.9" and evidence["cli_version_measured"] is False
        offline = {key: value for key, value in context.env.items() if not key.startswith("KYLE_")}
        validated = subprocess.run(
            [sys.executable, str(writer), "validate", "--required", "--dir", str(context.receipts)],
            cwd=context.repo, env=offline, capture_output=True, text=True,
        )
        assert validated.returncode == 0, validated.stdout + validated.stderr


@requires_git
def test_fetch_control_enforces_unmeasured_warning_under_python_optimize(tmp_path):
    """Ensure python -O cannot bypass unmeasured warning/evidence checks in run-case.py."""
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir(parents=True)
    shutil.copytree(ROOT / "lib" / "counter_model", tmp_path / "lib" / "counter_model", dirs_exist_ok=True)
    shutil.copyfile(PROJECTION, scripts_dir / PROJECTION.name)
    original = SCRIPT.read_text(encoding="utf-8")
    warn_line = 'print(_facts_unmeasured_warning(facts_evidence["cli_version"]), file=sys.stderr)'
    assert original.count(warn_line) == 1
    run_case = CONTROL / "run-case.py"
    case_dir = CONTROL / "cases/good-unmeasured-cli-version"

    # Positive control: the exact same copied layout with the warning intact yields GOOD under python -O.
    intact_writer = scripts_dir / "intact-writer.py"
    intact_writer.write_text(original, encoding="utf-8")
    ok_res = subprocess.run(
        [sys.executable, "-O", str(run_case), str(case_dir), str(intact_writer)],
        capture_output=True, text=True,
    )
    assert ok_res.returncode == 0 and "CM_FETCH: GOOD" in ok_res.stdout, ok_res.stdout + ok_res.stderr

    # Negative control: suppressing the warning must produce ERROR even under python -O.
    silent_writer = scripts_dir / "silent-writer.py"
    silent_writer.write_text(original.replace(warn_line, "pass", 1), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-O", str(run_case), str(case_dir), str(silent_writer)],
        capture_output=True, text=True,
    )
    assert result.returncode == 3 and "CM_FETCH: ERROR" in result.stdout, result.stdout + result.stderr


@requires_git
def test_unmeasured_facts_refused_on_later_reviewer_error_emits_no_warning(tmp_path):
    source = packet()
    source["envelope"]["observation"]["facts"]["cli_version"] = "9.9.9"
    with support.writer_case(tmp_path, SCRIPT, source) as context:
        bad_args = list(context.args)
        bad_args[bad_args.index("fixture-reviewer")] = "missing-reviewer-session"
        refused = subprocess.run(bad_args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert refused.returncode == 1, refused.stdout + refused.stderr
        assert not list(context.receipts.glob("*.json"))
        assert "COUNTER_MODEL_FACTS_WARNING" not in refused.stdout
        assert "COUNTER_MODEL_FACTS_WARNING" not in refused.stderr


@requires_git
def test_authenticated_write_with_measured_cli_version_emits_no_warning_and_marks_measured(tmp_path):
    with support.writer_case(tmp_path, SCRIPT, packet()) as context:
        written = subprocess.run(context.args, cwd=context.repo, env=context.env, capture_output=True, text=True)
        assert written.returncode == 0, written.stdout + written.stderr
        assert "COUNTER_MODEL_FACTS_WARNING" not in written.stdout
        assert "COUNTER_MODEL_FACTS_WARNING" not in written.stderr
        receipt_path, = context.receipts.glob("*.json")
        evidence = json.loads(receipt_path.read_text())["implementer_evidence"]
        assert evidence["cli_version"] == "0.167.1"
        assert evidence["cli_version_measured"] is True
