"""Observed T6 posture reaches real policy consumers, not an invented receipt history."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests import test_counter_model_adapters as adapters
from tests.test_counter_model_adapters import git, load, runtime, write

evidence = adapters.evidence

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
@pytest.mark.parametrize("mode", ["gate", "enrolment"])
def test_t6_required_posture_is_refused_by_real_enrolment(evidence, mode):
    e = evidence
    receipt = t6_receipt(e)
    directory = e["repo"] / "docs/measurements/counter-model"
    directory.mkdir(parents=True)
    (directory / "t6-derived-required.json").write_text(json.dumps(receipt))
    assert receipt["branch"] == "feature" and receipt["head"] == git(e["repo"], "rev-parse", "HEAD")
    answer = load().evaluate_enrolment(e["repo"], "feature", mode)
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

    rendered = load().render_receipt(receipt)
    assert "Scope: diff-only" in rendered
    assert "Network: unverified" in rendered
    assert "advisory; not merge approval" in rendered


@requires_git
@pytest.mark.parametrize("mutation", ["head", "content", "hidden-content", "mode", "index", "tree-field"])
def test_tree_guard_detects_each_fixed_artifact_boundary(evidence, mutation):
    e = evidence
    module = load()
    before = module.review_tree_state(e["repo"])
    assert before["clean"] is True
    if mutation == "head":
        git(e["repo"], "commit", "--allow-empty", "-qm", "metadata changed")
    elif mutation in ("content", "hidden-content"):
        if mutation == "hidden-content":
            git(e["repo"], "update-index", "--assume-unchanged", "file")
        (e["repo"] / "file").write_text("planted changed content\n")
        if mutation == "hidden-content":
            assert git(e["repo"], "status", "--porcelain") == ""
    elif mutation == "mode":
        (e["repo"] / "file").chmod(0o755)
    elif mutation == "index":
        git(e["repo"], "update-index", "--chmod=+x", "file")
    after = module.review_tree_state(e["repo"])
    if mutation == "tree-field":
        after["tree"] = "f" * 40
    assert any(before[key] != after[key] for key in module.TREE_FIELDS)
    problems = module.review_tree_problems({"version": 1, "before": before, "after": after})
    assert any("changed" in problem for problem in problems), problems
    if mutation == "head":
        assert before["tree"] == after["tree"] and before["content_hash"] == after["content_hash"]
    if mutation in ("content", "hidden-content", "mode", "index"):
        assert before["head"] == after["head"] and before["tree"] == after["tree"]


@requires_git
def test_endpoint_guard_does_not_claim_continuous_monitoring(evidence):
    module = load()
    e = evidence
    before = module.review_tree_state(e["repo"])
    original = (e["repo"] / "file").read_bytes()
    (e["repo"] / "file").write_bytes(b"temporary change between observations\n")
    (e["repo"] / "file").write_bytes(original)
    after = module.review_tree_state(e["repo"])
    assert before == after
    assert module.review_tree_problems({"version": 1, "before": before, "after": after}) == []


@requires_git
def test_t6_honest_skip_satisfies_policy_without_upgrading_labels(evidence):
    e = evidence
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "codex", "model-b", patch=e["patch"])
    failed = write(e, *args, "--scope", "diff-only", "--required")
    assert failed.returncode != 0 and "required review" in failed.stderr.lower()
    reason = "The sandbox could not start; surrounding code and network posture were not verified."
    passed = write(e, *args, "--scope", "diff-only", "--required", "--required-review-skip-reason", reason)
    assert passed.returncode == 0, passed.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["scope"] == "diff-only" and receipt["network"] == "unverified"
    # Live required checks verify a partial review against ITS repository (#2170).
    assert load().validate(receipt, required=True, repo_root=e["repo"]) == []
    block = load().render_receipt(receipt, required=True, repo_root=e["repo"])
    assert "honestly skipped: " + reason in block
    assert "Scope: diff-only" in block and "Network: unverified" in block


@requires_git
def test_historical_shape_and_required_policy_remain_distinct(evidence):
    receipt = t6_receipt(evidence)
    assert load().validate(receipt) == []
    assert any("required review" in issue for issue in load().validate(receipt, required=True))


requires_review_tools = pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("bash") is None or shutil.which("python3") is None,
    reason="review entry control needs git, bash and python3",
)


@requires_review_tools
def test_real_review_entry_refuses_planted_mutation_and_accepts_removed_plant(tmp_path):
    from tests.test_codex_review_run import _cleanup_stream, _fixture, _review

    work, env = _fixture(tmp_path)
    stub = tmp_path / "stub/codex-child"
    original_stub = stub.read_text()
    marker = 'if [ "$1" = exec ]; then\n'
    assert original_stub.count(marker) == 1
    original_file = (work / "a.txt").read_text()
    stub.write_text(original_stub.replace(marker, marker + '    printf "planted mutation\\n" >> a.txt\n'))
    assert stub.read_text() != original_stub
    bad, _ = _review(work, env)
    try:
        assert bad.returncode != 0
        assert "reviewed tree changed" in bad.stderr
        assert "CODEX_REVIEW: ran" not in bad.stdout
    finally:
        _cleanup_stream(bad.stdout + bad.stderr)
    stub.write_text(original_stub)
    (work / "a.txt").write_text(original_file)
    good, _ = _review(work, env)
    try:
        assert good.returncode == 0, good.stdout + good.stderr
        assert "CODEX_REVIEW: ran" in good.stdout
        assert "CODEX_REVIEW_TREE_STATE:" in good.stdout
    finally:
        _cleanup_stream(good.stdout + good.stderr)


@requires_git
@pytest.mark.parametrize("forgery", ["scope", "network", "proxy-source"])
def test_required_consumer_and_renderer_refuse_stronger_claims(evidence, forgery):
    receipt = t6_receipt(evidence)
    receipt["required_review_skip_reason"] = "Surrounding code and network were not verified."
    if forgery == "scope":
        receipt["scope"] = "full"
        receipt["reviewed_artifact"]["method"] = "runtime-head"
    elif forgery == "network":
        receipt["network"] = "blocked"
    else:
        labels = receipt["reviewed_artifact"]["tree_observation"]["measurements"]
        labels.update(network_source="sandbox-probe-proxy", exec_log_sha256="a" * 64)
    module = load()
    assert module.validate(receipt, required=True)
    directory = evidence["repo"] / "docs/measurements/counter-model"
    directory.mkdir(parents=True)
    (directory / "forged.json").write_text(json.dumps(receipt))
    assert module.evaluate_enrolment(evidence["repo"], "feature", "gate").state == "unknown"
    with pytest.raises(ValueError):
        module.render_receipt(receipt, required=True)


@requires_review_tools
def test_real_entry_downgrades_full_scope_without_command_population(tmp_path):
    from tests.test_codex_review_run import _cleanup_stream, _fixture, _review

    work, env = _fixture(tmp_path)
    result, _ = _review(work, env, STUB_SKIP_COMMAND_EVIDENCE="1")
    try:
        assert result.returncode == 0, result.stdout + result.stderr
        assert "CODEX_REVIEW_SCOPE: unverified" in result.stdout
        capsule = next(line.partition(": ")[2] for line in result.stdout.splitlines()
                       if line.startswith("CODEX_REVIEW_TREE_STATE:"))
        assert json.loads(capsule)["measurements"]["scope"] == "unverified"
    finally:
        _cleanup_stream(result.stdout + result.stderr)
