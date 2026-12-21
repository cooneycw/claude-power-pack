"""The five #2015 verdicts exercise real REQUIRED policy, renderer and enrolment."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests import test_counter_model_adapters as adapters

CASES = Path(__file__).resolve().parents[1] / "controls/counter-model-required-review/cases"
VERDICTS = (
    "good-full-unprobed-limitation",
    "good-diff-honest-skip",
    "bad-diff-limitation-only",
    "bad-full-unverified-neither",
    "bad-forged-probe-limitation",
)
evidence = adapters.evidence
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="real enrolled consumer requires git")


@requires_git
@pytest.mark.parametrize("case_name", VERDICTS)
def test_five_required_limitation_verdicts(evidence, case_name, monkeypatch):
    import hashlib

    case = CASES / case_name
    descriptor = json.loads((case / "case.json").read_text())
    receipt = json.loads((case / "receipt.json").read_text())
    module = adapters.load()
    head = evidence["head"]
    head_tree = adapters.git(evidence["repo"], "rev-parse", f"{head}^{{tree}}")
    base_sha = adapters.git(evidence["repo"], "rev-parse", "origin/main")
    receipt.update(branch="feature", head=head)
    artifact = receipt["reviewed_artifact"]
    artifact["target_head"] = head
    artifact["base_sha"] = base_sha
    artifact["merge_base"] = base_sha
    artifact["patch_sha256"] = hashlib.sha256(
        module._canonical_git_diff(base_sha, head, cwd=evidence["repo"])
    ).hexdigest()
    for when in ("before", "after"):
        artifact["tree_observation"][when]["head"] = head
        artifact["tree_observation"][when]["tree"] = head_tree
    monkeypatch.chdir(evidence["repo"])
    directory = evidence["repo"] / "docs/measurements/counter-model"
    directory.mkdir(parents=True)
    (directory / "case.json").write_text(json.dumps(receipt))
    if descriptor["expected"] == "GOOD":
        assert module.validate(receipt, required=True) == []
        block = module.render_receipt(receipt, required=True)
        assert descriptor["render_contains"] in block
        assert "Scope: " + receipt["scope"] in block and "Network: unverified" in block
        assert module.evaluate_enrolment(evidence["repo"], "feature", "gate").state == "receipt"
    else:
        assert module.validate(receipt, required=True), "REQUIRED policy accepted " + case_name
        assert module.evaluate_enrolment(evidence["repo"], "feature", "gate").state == "unknown"
        with pytest.raises(ValueError):
            module.render_receipt(receipt, required=True)


@requires_git
def test_shipping_writer_records_full_native_limitation(evidence):
    e = evidence
    args = adapters.runtime(e, "implementer", "codex", "model-a")
    args += adapters.runtime(e, "reviewer", "claude", "model-b", probe=e["head"])
    result = adapters.write(e, *args, "--scope", "full", "--required",
                            "--review-limitation", "network-unprobed")
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["review_limitations"] == ["network-unprobed"]
    assert receipt["scope"] == "full" and receipt["network"] == "unverified"
    assert not receipt.get("required_review_skip_reason")


@pytest.mark.parametrize("invalid", [None, [], "network-unprobed", ["unknown"],
                                     ["network-unprobed", "network-unprobed"]])
def test_limitation_field_is_a_closed_nonempty_set(invalid):
    receipt = json.loads((CASES / "good-full-unprobed-limitation/receipt.json").read_text())
    receipt["review_limitations"] = invalid
    assert adapters.load().validate(receipt, required=True)


@requires_git
def test_limitation_cannot_excuse_a_skipped_review(evidence):
    receipt = json.loads((CASES / "good-full-unprobed-limitation/receipt.json").read_text())
    receipt.update(status="skipped", skip_reason="reviewer-unavailable", branch="feature", head=evidence["head"])
    directory = evidence["repo"] / "docs/measurements/counter-model"
    directory.mkdir(parents=True)
    (directory / "skipped.json").write_text(json.dumps(receipt))
    answer = adapters.load().evaluate_enrolment(evidence["repo"], "feature", "gate")
    assert answer.state == "unknown" and "limitation" in answer.line
