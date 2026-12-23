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
from typing import Any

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


# --- #2197 / #2198: every identity a receipt carries is verified on BOTH scopes ---
#
# The full-scope live check verified reviewed_artifact but never the
# tree_observation's default_ref or merge_base (#2197); the partial-scope check
# verified the observation but never recomputed reviewed_artifact.patch_sha256
# or checked reviewed_artifact.default_ref (#2198), and accepted an observed
# merge_base that was a real ancestor but not the merge base (extra finding).
# Each row forges ONE field on an otherwise true receipt.


def _identity_repo(tmp_path: Path) -> dict[str, Any]:
    """main -> c1 -> head on the branch, plus a commit off to the side."""
    from lib.disposable_git import init_disposable_repository

    repo = tmp_path / "repo"
    env = init_disposable_repository(repo, initial_branch="main")

    def git(*argv: str) -> str:
        return subprocess.check_output(["git", *argv], cwd=repo, env=env, text=True).strip()

    (repo / "f.txt").write_text("base\n")
    git("add", "-A")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", base)
    git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git("checkout", "-qb", "issue-2197-fixture")
    (repo / "f.txt").write_text("one\n")
    git("commit", "-qam", "first fix")
    c1 = git("rev-parse", "HEAD")
    (repo / "f.txt").write_text("two\n")
    git("commit", "-qam", "second fix")
    head = git("rev-parse", "HEAD")
    git("checkout", "-q", "--detach", base)
    (repo / "side.txt").write_text("side\n")
    git("add", "-A")
    git("commit", "-qm", "off to the side")
    offside = git("rev-parse", "HEAD")
    git("checkout", "-q", "issue-2197-fixture")
    return {"repo": repo, "env": env, "base": base, "c1": c1, "head": head, "offside": offside}


def _true_receipt(fx: dict, scope: str, *, delta: bool = False) -> dict:
    """A receipt whose every identity, including the optional ones, is true."""
    from tests.counter_model_fixtures import _canonical_patch_sha256, modern_receipt

    repo, head = fx["repo"], fx["head"]
    receipt = dict(copy.deepcopy(_RAN_BASE), head=head, branch="issue-2197-fixture", scope=scope)
    receipt.pop("reviewed_artifact", None)
    if delta:
        merge_base = fx["c1"]
        receipt["reviewed_artifact"] = {
            "base_sha": fx["c1"], "merge_base": merge_base, "review_delta": True,
            "patch_sha256": _canonical_patch_sha256(repo, merge_base, head),
        }
    receipt = modern_receipt(receipt, repo=repo)
    artifact = receipt["reviewed_artifact"]
    artifact["default_ref"] = "refs/remotes/origin/main"
    obs = artifact["tree_observation"]
    obs["default_ref"] = "refs/remotes/origin/main"
    obs["merge_base"] = artifact["merge_base"]
    if delta:
        obs["review_delta"] = True
    return receipt


_IDENTITY_FORGERIES = {
    # name: (where, field, value-key or literal, substring the refusal names)
    "obs-default-ref-missing": ("obs", "default_ref", "refs/remotes/origin/bogus", "tree_observation.default_ref"),
    "obs-default-ref-not-default": ("obs", "default_ref", "refs/heads/issue-2197-fixture",
                                    "tree_observation.default_ref"),
    "obs-merge-base-zeros": ("obs", "merge_base", "0" * 40, "tree_observation.merge_base"),
    "obs-merge-base-not-ancestor": ("obs", "merge_base", "@offside", "tree_observation.merge_base"),
    "obs-merge-base-ancestor-not-merge-base": ("obs", "merge_base", "@head", "tree_observation.merge_base"),
    "artifact-patch": ("artifact", "patch_sha256", "f" * 64, "patch_sha256"),
    "artifact-default-ref-missing": ("artifact", "default_ref", "refs/remotes/origin/bogus",
                                     "reviewed_artifact.default_ref"),
    "artifact-default-ref-not-default": ("artifact", "default_ref", "refs/heads/issue-2197-fixture",
                                         "reviewed_artifact.default_ref"),
}


def _assert_identity_forgery_precondition(fx: dict, receipt: dict, name: str) -> None:
    """The forged field is false in THIS repository, and nothing else is."""
    repo, env = fx["repo"], fx["env"]
    artifact = receipt["reviewed_artifact"]
    obs = artifact["tree_observation"]
    real_mb = subprocess.check_output(["git", "merge-base", artifact["base_sha"], fx["head"]], cwd=repo, env=env,
                                      text=True).strip()
    if name.startswith("obs-default-ref") or name.startswith("artifact-default-ref"):
        claimed = (obs if name.startswith("obs") else artifact)["default_ref"]
        assert claimed != "refs/remotes/origin/main", "precondition: the claimed ref is not the default branch"
        exists = subprocess.run(["git", "show-ref", "--verify", "--quiet", claimed], cwd=repo, env=env,
                                check=False).returncode == 0
        assert exists == name.endswith("not-default"), "precondition: the ref exists only for the not-default row"
    if name.startswith("obs-merge-base"):
        assert obs["merge_base"] != real_mb, "precondition: the observed merge base is not the merge base"
        if name.endswith("ancestor-not-merge-base"):
            assert subprocess.run(["git", "merge-base", "--is-ancestor", obs["merge_base"], fx["head"]],
                                  cwd=repo, env=env, check=False).returncode == 0
        if name.endswith("not-ancestor"):
            assert subprocess.run(["git", "merge-base", "--is-ancestor", obs["merge_base"], fx["head"]],
                                  cwd=repo, env=env, check=False).returncode == 1
    if name == "artifact-patch":
        from tests.counter_model_fixtures import _canonical_patch_sha256

        assert artifact["patch_sha256"] != _canonical_patch_sha256(repo, real_mb, fx["head"])
    assert artifact["merge_base"] == real_mb, "precondition: the artifact merge base itself is true"


@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
@pytest.mark.parametrize("delta", [False, True], ids=["default-base", "delta-since"])
@pytest.mark.parametrize("scope", ["full", "diff-only"])
def test_a_receipt_with_every_identity_true_is_accepted(tmp_path: Path, scope: str, delta: bool) -> None:
    fx = _identity_repo(tmp_path)
    if delta and scope == "full":
        pytest.skip("a delta (--since) review cannot claim scope=full; that refusal is pinned elsewhere")
    receipt = _true_receipt(fx, scope, delta=delta)
    assert CM.required_review_problems(receipt, repo_root=fx["repo"]) == []


@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
@pytest.mark.parametrize("scope", ["full", "diff-only"])
def test_a_receipt_without_the_optional_identities_is_still_accepted(tmp_path: Path, scope: str) -> None:
    """Absent optional fields are unchecked, not refused: older writers omit them."""
    fx = _identity_repo(tmp_path)
    receipt = _true_receipt(fx, scope)
    artifact = receipt["reviewed_artifact"]
    for holder, key in ((artifact, "default_ref"), (artifact["tree_observation"], "default_ref"),
                        (artifact["tree_observation"], "merge_base")):
        holder.pop(key)
    assert CM.required_review_problems(receipt, repo_root=fx["repo"]) == []


@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
@pytest.mark.parametrize("delta", [False, True], ids=["default-base", "delta-since"])
@pytest.mark.parametrize("name", sorted(_IDENTITY_FORGERIES))
@pytest.mark.parametrize("scope", ["full", "diff-only"])
def test_one_forged_identity_is_refused_on_either_scope(tmp_path: Path, scope: str, name: str, delta: bool) -> None:
    if delta and scope == "full":
        pytest.skip("a delta (--since) review cannot claim scope=full; that refusal is pinned elsewhere")
    fx = _identity_repo(tmp_path)
    receipt = _true_receipt(fx, scope, delta=delta)
    assert CM.required_review_problems(receipt, repo_root=fx["repo"]) == [], "precondition: the true receipt passes"
    where, field, value, expected = _IDENTITY_FORGERIES[name]
    if value.startswith("@"):
        value = fx[value[1:]]
    if delta and name == "obs-merge-base-ancestor-not-merge-base":
        value = fx["base"]  # an ancestor of head that is not the delta merge base c1
    artifact = receipt["reviewed_artifact"]
    (artifact["tree_observation"] if where == "obs" else artifact)[field] = value
    _assert_identity_forgery_precondition(fx, receipt, name)
    problems = CM.required_review_problems(receipt, repo_root=fx["repo"])
    assert len(problems) == 1 and expected in problems[0], problems


_DELTA_FORGERIES = {
    # name: (scope, delta receipt?, [(holder, value)]) - a claim that is FALSE in this repo
    "partial-artifact-says-default-on-a-delta": ("diff-only", True, [("artifact", False)]),
    "partial-artifact-says-delta-on-a-default-base": ("diff-only", False, [("artifact", True)]),
    "partial-observation-says-default-on-a-delta": ("diff-only", True, [("obs", False)]),
    "partial-measurement-says-delta-on-a-default-base": ("diff-only", False, [("measurements", True)]),
    "partial-artifact-and-observation-agree-on-a-false-default": (
        "diff-only", True, [("artifact", False), ("obs", False)]),
    "partial-artifact-claims-integer-zero": ("diff-only", True, [("artifact", 0)]),
    "partial-observation-claims-integer-one": ("diff-only", True, [("obs", 1)]),
    "full-observation-says-delta-on-a-default-base": ("full", False, [("obs", True)]),
    "full-measurement-says-delta-on-a-default-base": ("full", False, [("measurements", True)]),
}
# A full receipt claiming a delta is refused by the older full-scope rule
# before the identity check runs; either refusal names the delta claim.
_DELTA_REFUSALS = ("review_delta", "delta review observation cannot satisfy full review scope")


@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
@pytest.mark.parametrize("name", sorted(_DELTA_FORGERIES))
def test_a_false_review_delta_is_refused(tmp_path: Path, name: str) -> None:
    """agy second review of #2197/#2198 (HIGH): every recorded review_delta is a
    claim about the reviewed range and is checked like the other identities."""
    fx = _identity_repo(tmp_path)
    scope, delta, claims = _DELTA_FORGERIES[name]
    receipt = _true_receipt(fx, scope, delta=delta)
    artifact = receipt["reviewed_artifact"]
    obs = artifact["tree_observation"]
    if not delta:
        artifact["review_delta"] = False
    assert CM.required_review_problems(receipt, repo_root=fx["repo"]) == [], "precondition: the true receipt passes"
    default_mb = subprocess.check_output(["git", "merge-base", "refs/remotes/origin/main", fx["head"]],
                                         cwd=fx["repo"], env=fx["env"], text=True).strip()
    actual_delta = artifact["merge_base"] != default_mb
    assert actual_delta is delta, "precondition: the fixture's delta-ness is what the row assumes"
    before = {"artifact": artifact.get("review_delta"), "obs": obs.get("review_delta"),
              "measurements": obs.get("measurements", {}).get("review_delta")}
    for holder, value in claims:
        target = {"artifact": artifact, "obs": obs, "measurements": obs.setdefault("measurements", {})}[holder]
        target["review_delta"] = value
        assert value is not actual_delta, "precondition: the forged claim is not the true boolean"
    after = {"artifact": artifact.get("review_delta"), "obs": obs.get("review_delta"),
             "measurements": obs.get("measurements", {}).get("review_delta")}
    assert json.dumps(after) != json.dumps(before), "precondition: the row changes the receipt (type-aware)"
    problems = CM.required_review_problems(receipt, repo_root=fx["repo"])
    # Only a FULL row may be refused by the older full-scope delta rule; a
    # partial row must be refused by the identity check itself (Codex pass 2).
    allowed = _DELTA_REFUSALS if scope == "full" else ("review_delta",)
    assert len(problems) == 1 and any(r in problems[0] for r in allowed), problems



@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
def test_a_partial_artifact_merge_base_is_recomputed_before_the_observation_is_compared(tmp_path: Path) -> None:
    """Codex pass 1: the observation is compared with a merge base recomputed
    from git, so an artifact and observation that agree on a false merge base
    are refused for the artifact's own disagreement."""
    fx = _identity_repo(tmp_path)
    receipt = _true_receipt(fx, "diff-only")
    artifact = receipt["reviewed_artifact"]
    real_mb = artifact["merge_base"]
    assert real_mb == fx["base"] and fx["c1"] != real_mb, "precondition: c1 is an ancestor that is not the merge base"
    artifact["merge_base"] = fx["c1"]
    artifact["tree_observation"]["merge_base"] = fx["c1"]
    problems = CM.required_review_problems(receipt, repo_root=fx["repo"])
    assert len(problems) == 1 and "recorded merge_base" in problems[0] and "git merge-base" in problems[0], problems


@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
def test_a_legacy_patch_form_that_cannot_be_computed_is_unverifiable_not_forged(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex pass 1: a legacy-eligible receipt whose abbreviated diff forms
    cannot be computed is "cannot verify", never "disagrees"."""
    fx = _identity_repo(tmp_path)
    receipt = _true_receipt(fx, "diff-only")
    assert "review_delta" not in receipt["reviewed_artifact"], "precondition: legacy forms are eligible"
    receipt["reviewed_artifact"]["patch_sha256"] = "f" * 64
    real_diff = CM._canonical_git_diff

    def diff(*args, **kwargs):  # type: ignore[no-untyped-def]
        if kwargs.get("full_index") is False:
            raise subprocess.CalledProcessError(128, ["git", "diff"])
        return real_diff(*args, **kwargs)

    monkeypatch.setattr(CM, "_canonical_git_diff", diff)
    problems = CM.required_review_problems(receipt, repo_root=fx["repo"])
    assert len(problems) == 1 and "cannot verify recorded patch_sha256" in problems[0], problems


@pytest.mark.skipif(shutil.which("git") is None, reason="the live checks read a real Git history")
def test_a_show_ref_error_is_unverifiable_not_a_missing_branch(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex pass 1: only show-ref exit 1 means the ref does not exist."""
    fx = _identity_repo(tmp_path)
    receipt = _true_receipt(fx, "diff-only")
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(cmd, list) and "show-ref" in cmd and "refs/remotes/origin/main" in cmd and "--quiet" in cmd:
            return subprocess.CompletedProcess(cmd, 128, b"", b"fatal: simulated")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(CM.subprocess, "run", run)
    problems = CM.required_review_problems(receipt, repo_root=fx["repo"])
    assert len(problems) == 1 and "cannot verify" in problems[0] and "default_ref" in problems[0], problems
    assert "does not exist" not in problems[0]


@pytest.mark.skipif(shutil.which("git") is None, reason="the CI preparation reads a real Git history")
def test_a_delta_partial_receipt_verifies_offline_after_the_real_ci_preparation(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex pass 1 (Clone shape lane): CI clones depth-1 with filter=tree:0,
    deepens with --unshallow, and runs `prepare-default-ref --fetch`. A complete
    delta partial receipt must verify offline only after that real preparation."""
    fx = _identity_repo(tmp_path)
    origin, env = fx["repo"], fx["env"]
    receipt = _true_receipt(fx, "diff-only", delta=True)
    receipts = origin / "docs/measurements/counter-model"
    receipts.mkdir(parents=True)
    (receipts / "2026-12-23T000000Z-issue-2197.json").write_text(json.dumps(receipt, indent=2))
    subprocess.run(["git", "add", "-A"], cwd=origin, env=env, check=True)
    subprocess.run(["git", "commit", "-qm", "receipt"], cwd=origin, env=env, check=True)
    subprocess.run(["git", "config", "uploadpack.allowFilter", "true"], cwd=origin, env=env, check=True)
    # origin advertises main as its default branch, as GitHub does
    subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/main"], cwd=origin, env=env, check=True)
    file_env = {**env, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "protocol.file.allow",
                "GIT_CONFIG_VALUE_0": "always"}
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--depth=1", "--filter=tree:0", "--branch", "issue-2197-fixture",
                    origin.resolve().as_uri(), str(clone)], env=file_env, check=True, capture_output=True)
    shallow = subprocess.check_output(["git", "rev-parse", "--is-shallow-repository"], cwd=clone, env=env,
                                      text=True).strip()
    assert shallow == "true", "precondition: a depth-1 clone"
    subprocess.run(["git", "fetch", "-q", "--unshallow", "origin"], cwd=clone, env=file_env, check=True,
                   capture_output=True)
    assert CM.required_review_problems(receipt, repo_root=clone), \
        "precondition: before preparation the treeless clone cannot verify the receipt offline"
    prepared = subprocess.run([sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "prepare-default-ref",
                               "--fetch", "--branch", "issue-2197-fixture"],
                              cwd=clone, env=file_env, capture_output=True, text=True, check=False)
    assert prepared.returncode == 0, prepared.stdout + prepared.stderr
    monkeypatch.delenv("GIT_DIR", raising=False)
    assert CM.required_review_problems(receipt, repo_root=clone) == []
