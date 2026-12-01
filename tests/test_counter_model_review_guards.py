"""Observed T6 posture reaches real policy consumers, not an invented receipt history."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.test_counter_model_adapters import evidence, git, load, runtime, write

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/counter_model/review_guards"
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="review guards require git")


def t6_receipt(e):
    observed = json.loads((FIXTURES / "t6-policy-case.json").read_text())
    assert observed["observed_required"] is False and observed["observed_json_written"] is False
    assert observed["scope"] == "diff-only" and observed["network"] == "unverified"
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "codex", "model-b", patch=e["patch"])
    done = write(e, *args, "--scope", observed["scope"], "--network", observed["network"])
    assert done.returncode == 0, done.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["scope"] == observed["scope"] and receipt["network"] == observed["network"]
    assert not receipt.get("skip_reason") and not receipt.get("required_review_skip_reason")
    assert load().validate(receipt) == [], "historical shape validation is not REQUIRED policy"
    return receipt


@requires_git
def test_t6_required_posture_is_refused_by_real_enrolment(evidence):
    e = evidence
    receipt = t6_receipt(e)
    directory = e["repo"] / "docs/measurements/counter-model"
    directory.mkdir(parents=True)
    (directory / "t6-derived-required.json").write_text(json.dumps(receipt))
    assert receipt["branch"] == "feature" and receipt["head"] == git(e["repo"], "rev-parse", "HEAD")
    answer = load().evaluate_enrolment(e["repo"], "feature", "enrolment")
    assert answer.state == "unknown", "REQUIRED consumer accepted T6 partial posture: " + answer.line
    assert "required review" in answer.line.lower(), answer.line


@requires_git
def test_writer_refuses_working_content_changed_since_review(evidence):
    e = evidence
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "codex", "model-b", probe=e["head"])
    before = (e["repo"] / "file").read_text()
    (e["repo"] / "file").write_text("changed after the reviewed checkpoint\n")
    assert (e["repo"] / "file").read_text() != before
    assert git(e["repo"], "rev-parse", "HEAD") == e["head"]
    done = write(e, *args, "--scope", "full", "--network", "unverified")
    assert done.returncode != 0, "writer accepted changed working content under unchanged HEAD"
    assert "review" in done.stderr.lower() and "chang" in done.stderr.lower(), done.stderr


@requires_git
def test_t6_advisory_pr_template_carries_real_receipt_labels(evidence):
    receipt = t6_receipt(evidence)
    source = (ROOT / ".claude/commands/flow/auto.md").read_text()
    block = source.split("## Counter-model review\n", 1)[1].split("```", 1)[0]
    # This is the actual shipping template, not a hand-written copy of it.
    assert "Scope:" in block, "PR block drops the real advisory scope " + receipt["scope"]
    assert "Network:" in block, "PR block drops the real advisory network " + receipt["network"]
