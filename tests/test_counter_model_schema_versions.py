"""Historical shape compatibility is distinct from current quota permission (#1818).

Schema 1 follows CPP b6117e7b, before #1515: a positive integer count, with
a nonempty reason above two and no reason at or below two. Schema 2 retains
the current bounded escalation rules. These synthetic cases prove neither
the producer revision nor authorization of any historical consumer receipt.
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_counter_model_review import _RAN_BASE, CM

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests/fixtures/counter_model/schema_versions.json").read_text())


def _receipt(case: dict) -> dict:
    receipt = dict(copy.deepcopy(_RAN_BASE), passes=2)
    receipt.update(case["update"])
    for key in case["omit"]:
        receipt.pop(key, None)
    return receipt


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_schema_contract(case: dict) -> None:
    receipt = _receipt(case)
    assert receipt["schema"] == case["update"]["schema"]
    if case["error"] and "reason" in case["name"]:
        assert not isinstance(receipt.get("extra_passes_reason"), str) or (
            not receipt["extra_passes_reason"].strip() or receipt["passes"] <= 2
        ), "precondition: reason is missing, malformed, or present without an extra pass"
    problems = CM.validate(receipt, case["name"])
    if case["error"] is None:
        assert problems == []
    else:
        assert any(case["error"] in problem for problem in problems), problems


def test_corpus_cli_reads_both_versions_and_reports_a_bad_current_receipt(tmp_path: Path) -> None:
    legacy = _receipt(next(case for case in CASES if case["name"] == "legacy-reason-9"))
    current = _receipt(next(case for case in CASES if case["name"] == "current-five-ruled"))
    for name, receipt in [("legacy", legacy), ("current", current)]:
        (tmp_path / f"{name}.json").write_text(json.dumps(receipt))
    command = [sys.executable, str(ROOT / "scripts/counter-model-receipt.py"),
               "validate", "--dir", str(tmp_path)]
    good = subprocess.run(command, capture_output=True, text=True, check=False)
    assert good.returncode == 0, good.stdout + good.stderr
    assert "COUNTER_MODEL_EXAMINED: 2" in good.stdout
    del current["escalation"]
    assert "escalation" not in current and current["passes"] > 3
    (tmp_path / "current.json").write_text(json.dumps(current))
    bad = subprocess.run(command, capture_output=True, text=True, check=False)
    assert bad.returncode == 1
    assert "no recorded ruling" in bad.stdout
    assert "COUNTER_MODEL_RECEIPTS: invalid" in bad.stdout


def test_scalar_extra_pass_writer_still_emits_schema_two() -> None:
    args = argparse.Namespace(
        implementer="claude/y", reviewer="codex/x", at="2026-10-16T00:00:00Z",
        issue="1818", branch="fixture", status="ran", head=None,
        scope="unverified", network="blocked", local_credentials="unknown",
        passes=3, extra_pass_reason="Requested.", accepted=0, rejected=0,
        deferred=0, red_cases_proposed=0, red_cases_already_covered=0,
    )
    receipt = CM.build(args)
    assert receipt["schema"] == 2
    assert CM.validate(receipt) == []


def test_unknown_schema_diagnostic_does_not_deny_the_historical_reason_contract() -> None:
    receipt = _receipt(next(case for case in CASES if case["name"] == "legacy-reason-9"))
    assert CM.validate(receipt) == []
    receipt["schema"] = 99
    assert receipt["schema"] not in range(1, 6)
    problems = CM.validate(receipt)
    assert any("expected 2" in problem and "historical schema 1" in problem for problem in problems), problems
    assert not any("schema 1 does not describe" in problem for problem in problems)


@pytest.mark.skipif(shutil.which("git") is None, reason="enrolment reads a real Git history")
@pytest.mark.parametrize("with_ruling", [False, True])
def test_legacy_shape_and_current_enrolment_have_independent_contracts(tmp_path: Path, with_ruling: bool) -> None:
    import os

    from lib.disposable_git import init_disposable_repository

    repo_dir = tmp_path / "repo"
    g_env = init_disposable_repository(repo_dir, initial_branch="fixture")

    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=repo_dir, env=g_env, text=True).strip()

    git("commit", "-qm", "initial", "--allow-empty")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    receipt = _receipt(next(case for case in CASES if case["name"] == "legacy-reason-9"))
    receipt.update(branch="fixture", head=git("rev-parse", "HEAD"), scope="full")
    assert "escalation" not in receipt and receipt["passes"] > 3
    if with_ruling:
        receipt["escalation"] = dict(ruled_by="Fixture authority", reference="Synthetic fixture only.", raised_cap=9)
        assert any("requires a current schema" in problem for problem in CM.validate(receipt))
    else:
        assert CM.validate(receipt) == []
    # Shape assertions above remain historical. The independently exercised
    # branch gate gets a neutral modern carrier, preserving the ruling itself.
    from tests.counter_model_fixtures import modern_receipt

    receipt = modern_receipt(receipt, repo=repo_dir)
    receipts = repo_dir / "docs/measurements/counter-model"
    receipts.mkdir(parents=True)
    (receipts / "legacy.json").write_text(json.dumps(receipt))
    old_git_env = {k: os.environ.pop(k) for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE") if k in os.environ}
    try:
        answer = CM.evaluate_enrolment(repo_dir, "fixture", "enrolment")
    finally:
        os.environ.update(old_git_env)
    if with_ruling:
        assert answer.state == "escalated"
        assert "9 passes, ruled by Fixture authority" in answer.line
    else:
        assert answer.state == "unknown"
        assert "no recorded ruling" in answer.line


# --- #2170: a lower schema cannot carry a partial review past live checks -----

_ARCHIVAL_PARTIAL_RECEIPTS = (
    # Committed, schema-5, scope=unverified receipts WITH a tree observation that
    # validate --required accepts on main today: the population this tightening
    # touches. Their default-branch copies must keep validating as archival.
    "2026-12-12T015549Z-issue-1939.json",
    "2026-12-16T110855Z-issue-2105.json",
    "2026-12-17T123217Z-issue-2136.json",
)


def _forgery_repo(tmp_path: Path) -> tuple[Path, dict[str, str], str]:
    from lib.disposable_git import init_disposable_repository

    repo = tmp_path / "repo"
    env = init_disposable_repository(repo, initial_branch="issue-2170-fixture")
    (repo / "f.txt").write_text("x\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, env=env, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, env=env, text=True).strip()
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", head], cwd=repo, env=env, check=True)
    return repo, env, head


def _assert_forgery_preconditions(repo: Path, env: dict[str, str], receipt: dict) -> None:
    """The forgery must be a forgery in THIS repository before anything judges it."""
    obs = receipt["reviewed_artifact"]["tree_observation"]
    for sha in (obs["after"]["head"], obs["merge_base"]):
        missing = subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=repo, env=env,
                                 capture_output=True, check=False)
        assert missing.returncode != 0, f"precondition: {sha} is not a commit here"
    ref = subprocess.run(["git", "show-ref", "--verify", "--quiet", obs["default_ref"]], cwd=repo, env=env,
                         capture_output=True, check=False)
    assert ref.returncode != 0, "precondition: the claimed default ref does not exist"
    assert receipt["scope"] != "full" and receipt["required_review_skip_reason"].strip()


@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
@pytest.mark.parametrize("schema", [1, 2, 3, 4])
def test_lower_schema_partial_receipt_with_forged_tree_observation_is_refused(
        tmp_path: Path, schema: int) -> None:
    from tests.counter_model_fixtures import fabricated_partial_receipt

    repo, env, head = _forgery_repo(tmp_path)
    receipt = fabricated_partial_receipt(head, "issue-2170-fixture", schema=schema)
    _assert_forgery_preconditions(repo, env, receipt)
    problems = CM.required_review_problems(receipt, repo_root=repo)
    assert problems == ["required review: reviewed_artifact.tree_observation requires schema 5"], problems


@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
def test_schema_five_partial_receipt_with_forged_tree_observation_is_refused(tmp_path: Path) -> None:
    """Upgrading the forgery to schema 5 must not buy it a pass either.

    Its artifact identities are well formed and real (head, base and merge base
    are HEAD), so only the tree observation is false - the half that the full-
    scope-only live check never looked at for a partial review.
    """
    import hashlib

    from tests.counter_model_fixtures import fabricated_partial_receipt

    repo, env, head = _forgery_repo(tmp_path)
    receipt = fabricated_partial_receipt(head, "issue-2170-fixture", schema=5)
    receipt["reviewed_artifact"].update(
        target_head=head, base_sha=head, merge_base=head, patch_sha256=hashlib.sha256(b"").hexdigest())
    _assert_forgery_preconditions(repo, env, receipt)
    problems = CM.required_review_problems(receipt, repo_root=repo)
    assert len(problems) == 1 and "tree_observation.before.head" in problems[0], problems
    assert "unavailable in git history" in problems[0]


@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
@pytest.mark.parametrize("forge", ["tree", "merge_base", "default_ref"])
def test_schema_five_partial_receipt_with_one_forged_field_is_refused(tmp_path: Path, forge: str) -> None:
    """Each forged field is caught on its own, once the others are made true."""
    import hashlib

    from tests.counter_model_fixtures import fabricated_partial_receipt

    repo, env, head = _forgery_repo(tmp_path)
    tree = subprocess.check_output(["git", "rev-parse", f"{head}^{{tree}}"], cwd=repo, env=env, text=True).strip()
    receipt = fabricated_partial_receipt(head, "issue-2170-fixture", schema=5)
    receipt["reviewed_artifact"].update(
        target_head=head, base_sha=head, merge_base=head, patch_sha256=hashlib.sha256(b"").hexdigest())
    obs = receipt["reviewed_artifact"]["tree_observation"]
    for side in ("before", "after"):
        obs[side].update(head=head, tree=tree)
    obs["merge_base"] = head
    obs["default_ref"] = "refs/remotes/origin/main"
    if forge == "tree":
        for side in ("before", "after"):
            obs[side]["tree"] = "2" * 40
    elif forge == "merge_base":
        obs["merge_base"] = "0" * 40
    else:
        obs["default_ref"] = "refs/remotes/origin/does-not-exist"
    expected = {"tree": "disagrees with committed tree", "merge_base": "tree_observation.merge_base",
                "default_ref": "does not exist in this checkout"}[forge]
    problems = CM.required_review_problems(receipt, repo_root=repo)
    assert len(problems) == 1 and expected in problems[0], problems


@pytest.mark.skipif(shutil.which("git") is None, reason="enrolment reads a real Git history")
def test_forged_schema_one_receipt_fails_validate_required_and_enrolment(tmp_path: Path) -> None:
    import os

    from tests.counter_model_fixtures import fabricated_partial_receipt

    repo, env, head = _forgery_repo(tmp_path)
    receipt = fabricated_partial_receipt(head, "issue-2170-fixture")
    _assert_forgery_preconditions(repo, env, receipt)
    receipts = repo / "docs/measurements/counter-model"
    receipts.mkdir(parents=True)
    (receipts / "forged.json").write_text(json.dumps(receipt, indent=2))

    validated = subprocess.run(
        [sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "validate", "--required",
         "--dir", str(receipts)],
        cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert validated.returncode == 1, validated.stdout + validated.stderr
    assert "tree_observation requires schema 5" in validated.stdout
    assert "COUNTER_MODEL_RECEIPTS: invalid" in validated.stdout

    old_git_env = {k: os.environ.pop(k) for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE") if k in os.environ}
    try:
        for mode in ("enrolment", "gate"):
            answer = CM.evaluate_enrolment(repo, "issue-2170-fixture", mode)
            assert answer.state == "unknown", (mode, answer.line)
            assert "tree_observation requires schema 5" in answer.line
    finally:
        os.environ.update(old_git_env)


@pytest.mark.skipif(shutil.which("git") is None, reason="archival records are matched against a real default branch")
def test_genuine_partial_scope_records_on_the_default_branch_still_validate(tmp_path: Path) -> None:
    import shutil as _shutil

    from lib.disposable_git import init_disposable_repository

    repo = tmp_path / "archive"
    env = init_disposable_repository(repo, initial_branch="main")
    receipts = repo / "docs/measurements/counter-model"
    receipts.mkdir(parents=True)
    for name in _ARCHIVAL_PARTIAL_RECEIPTS:
        source = ROOT / "docs/measurements/counter-model" / name
        record = json.loads(source.read_text(encoding="utf-8"))
        assert record["schema"] == 5 and record["scope"] != "full", "precondition: a partial schema-5 record"
        assert "tree_observation" in record["reviewed_artifact"], "precondition: it carries an observation"
        _shutil.copy2(source, receipts / name)
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-qm", "historical receipts"], cwd=repo, env=env, check=True)
    tip = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, env=env, text=True).strip()
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", tip], cwd=repo, env=env, check=True)
    subprocess.run(["git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"],
                   cwd=repo, env=env, check=True)
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "validate", "--required",
         "--dir", str(receipts)],
        cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"COUNTER_MODEL_ARCHIVAL_EXAMINED: {len(_ARCHIVAL_PARTIAL_RECEIPTS)}" in result.stdout
    assert "COUNTER_MODEL_RECEIPTS: archival-ok" in result.stdout
