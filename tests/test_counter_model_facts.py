"""Draft facts metadata is checked, never mistaken for verified server evidence."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get("CPP_FACTS_TEST_SCRIPT", ROOT / "scripts/counter-model-receipt.py"))
FIXTURES = ROOT / "tests/fixtures/counter_model/facts"
CONTROLS = json.loads((FIXTURES / "contract-cases.json").read_text())


def load():
    spec = importlib.util.spec_from_file_location("facts_receipt", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def packet(name="available"):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def seal(value):
    value["envelope_sha256"] = hashlib.sha256(json.dumps(
        value["envelope"], sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()
    return value


def test_actual_pinned_reader_and_typed_reply_supply_every_implementing_model():
    value = packet()
    assert value["envelope"]["observation"]["facts"]["sha_count"] == 4
    assert load().rollout_facts_models(value, "a" * 40) == ["codex/gpt-6-astra", "codex/gpt-6.1-sol"]


@pytest.mark.parametrize("control", CONTROLS, ids=[row["name"] for row in CONTROLS])
def test_receiver_refuses_pinned_contract_mutations_after_resealing(control):
    value = packet()
    where = value["envelope"]["observation"]
    for key in control["path"][:-1]:
        where = where[key]
    where[control["path"][-1]] = control["value"]
    assert where[control["path"][-1]] == control["value"]
    seal(value)  # A stale digest must not be what catches the shape defect.
    module = load()
    with pytest.raises(module.EvidenceRefused) as caught:
        module.rollout_facts_models(value, "a" * 40)
    assert "PRIVATE_CONTENT_MUST_NOT_EXPORT" not in str(caught.value)


def test_real_absent_sha_observation_cannot_bind_a_review():
    value = packet("absent-sha")
    facts = value["envelope"]["observation"]["facts"]
    assert facts["sha_count"] == 0 and facts["sha_present"] is False
    module = load()
    with pytest.raises(module.EvidenceRefused, match="reviewed SHA has no occurrences"):
        module.rollout_facts_models(value, "b" * 40)


def test_actual_incomplete_core_observation_never_supplies_partial_models():
    value = packet("unknown")
    assert value["envelope"]["observation"]["facts"]["attribution_complete"] is False
    assert value["envelope"]["observation"]["facts"]["turns"] == []
    module = load()
    with pytest.raises(module.EvidenceUnknown, match="attribution is unavailable"):
        module.rollout_facts_models(value, "a" * 40)


def test_core_corpus_bytes_match_the_capture_manifest():
    manifest = json.loads((FIXTURES / "core-manifest.json").read_text())
    for upstream, local in (("available.json", "available.json"), ("zero-sha.json", "absent-sha.json"),
                            ("unknown.json", "unknown.json")):
        assert hashlib.sha256((FIXTURES / local).read_bytes()).hexdigest() == manifest["files"][upstream]["sha256"]


def test_mcp_session_id_is_not_the_executor_managed_session_id():
    value = packet()
    # The core capture happens to give both numeric IDs value 2. Deliberately
    # separate them in this constructed structural carrier to catch a swap.
    value["envelope"]["target_session_id"] = 93
    assert value["envelope"]["target_managed_session_id"] != value["envelope"]["target_session_id"]
    seal(value)
    assert load().rollout_facts_models(value, "a" * 40)
    value["envelope"]["observation"]["session_id"] = 93
    seal(value)
    module = load()
    with pytest.raises(module.EvidenceRefused):
        module.rollout_facts_models(value, "a" * 40)


def test_a_positive_count_for_another_sha_does_not_bind_this_review():
    module = load()
    with pytest.raises(module.EvidenceRefused, match="reviewed SHA binding mismatch"):
        module.rollout_facts_models(packet(), "c" * 40)


@pytest.mark.parametrize("change", ["reader", "digest", "source-trust", "extra-envelope", "binding"])
def test_core_envelope_constraints_are_checked_independently(change):
    value = packet()
    envelope = value["envelope"]
    if change == "reader":
        envelope["observation"]["facts"]["reader_sha256"] = "0" * 64
    elif change == "source-trust":
        envelope["source_trust"] = "tamperproof"
    elif change == "extra-envelope":
        envelope["reasoning"] = "PRIVATE_CONTENT_MUST_NOT_EXPORT"
    elif change == "binding":
        envelope["generation"] += 1
    if change == "digest":
        value["envelope_sha256"] = "0" * 64
    else:
        seal(value)
    module = load()
    with pytest.raises(module.EvidenceRefused):
        module.rollout_facts_models(value, "a" * 40)


def write_args(tmp_path, value):
    source = tmp_path / "facts.json"
    source.write_text(json.dumps(value))
    target = tmp_path / "receipts"
    return [sys.executable, str(SCRIPT), "write", "--dir", str(target), "--issue", "2863",
            "--branch", "facts-fixture", "--status", "ran", "--head", "a" * 40,
            "--implementer-facts", str(source), "--reviewer-session-id", "unread-reviewer"], target


def test_valid_facts_stop_at_pending_origin_verification_and_write_no_receipt(tmp_path):
    args, target = write_args(tmp_path, packet())
    result = subprocess.run(args, text=True, capture_output=True)
    assert result.returncode == 1, result.stderr
    assert "COUNTER_MODEL_EVIDENCE: UNKNOWN" in result.stderr
    assert "immutable server record verification is pending" in result.stderr
    assert not target.exists() or not list(target.iterdir())


def test_duplicate_json_keys_are_not_accepted_as_canonical_facts(tmp_path):
    args, target = write_args(tmp_path, packet())
    source = Path(args[args.index("--implementer-facts") + 1])
    source.write_text(source.read_text().replace('"outcome": "available"',
                                               '"outcome": "available", "outcome": "available"', 1))
    assert source.read_text().count('"outcome": "available"') == 3
    result = subprocess.run(args, text=True, capture_output=True)
    assert result.returncode == 1
    assert "REFUSED" in result.stderr and "duplicate" in result.stderr
    assert not target.exists()


def test_existing_rollout_receipt_shape_is_unchanged():
    receipt = json.loads((ROOT / "docs/measurements/counter-model/2026-12-01T054545Z-issue-2013.json").read_text())
    assert load().validate(receipt) == []


def pending_receipt():
    # Deliberately constructed untrusted metadata, not a writer-produced receipt.
    receipt = json.loads((ROOT / "docs/measurements/counter-model/2026-12-01T054545Z-issue-2013.json").read_text())
    value = packet()
    raw = json.dumps(value).encode()
    receipt.pop("implementer")
    receipt["implementers"] = ["codex/gpt-6-astra", "codex/gpt-6.1-sol"]
    receipt["head"] = "a" * 40
    artifact = receipt["reviewed_artifact"]
    artifact["target_head"] = receipt["head"]
    for state in ("before", "after"):
        artifact["tree_observation"][state]["head"] = receipt["head"]
    receipt["implementer_evidence"] = {
        "kind": "rollout_facts", "runtime": "codex", "models": receipt["implementers"],
        "facts_file": "facts.json", "observation": value,
        "sources": [{"path": "facts.json", "sha256": hashlib.sha256(raw).hexdigest(),
                     "bytes": len(raw), "format": "kyle-rollout-facts-v1"}],
    }
    return receipt


def test_a_constructed_pending_receipt_is_refused_by_shape_validation_and_renderer(tmp_path):
    receipt = pending_receipt()
    errors = load().validate(receipt)
    assert any("immutable server record verification is pending" in item for item in errors), errors
    source = tmp_path / "pending.json"
    source.write_text(json.dumps(receipt))
    result = subprocess.run([sys.executable, str(SCRIPT), "render", "--required", "--receipt", str(source)],
                            text=True, capture_output=True)
    assert result.returncode == 1
    assert "accepted" not in result.stdout.lower()


def test_an_agent_supplied_verified_flag_cannot_clear_the_pending_interface():
    receipt = copy.deepcopy(pending_receipt())
    receipt["implementer_evidence"]["server_verified"] = True
    assert load().validate(receipt)
