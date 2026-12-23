"""Construct neutral modern policy carriers; these are not live review captures.

Selection/enrolment fixtures simulate a stable committed review with fixed
observation values. Actual Git byte capture is exercised by review-guard tests.
This adds no commits and changes neither receipt head/branch nor caller counts.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from lib.disposable_git import isolated_git_environment  # noqa: E402


def _canonical_patch_sha256(repo: Path, merge_base: str, target: str) -> str:
    clean_env = isolated_git_environment()
    clean_env.pop("GIT_DIFF_OPTS", None)
    clean_env.pop("GIT_EXTERNAL_DIFF", None)
    patch = subprocess.check_output(
        [
            "git",
            "-c",
            "core.quotePath=true",
            "-c",
            "diff.noprefix=false",
            "-c",
            "diff.mnemonicPrefix=false",
            "-c",
            "diff.indentHeuristic=true",
            "-c",
            "diff.suppressBlankEmpty=false",
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-renames",
            "--no-relative",
            "--ignore-submodules=none",
            "--submodule=short",
            "--unified=3",
            "--inter-hunk-context=0",
            f"-O{os.devnull}",
            "--diff-algorithm=myers",
            "--full-index",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--binary",
            merge_base,
            target,
            "--",
        ],
        cwd=repo,
        env=clean_env,
        stderr=subprocess.PIPE,
    )
    return hashlib.sha256(patch).hexdigest()


def modern_receipt(
    receipt: dict,
    *,
    scope_if_missing: str | None = "full",
    repo: Path | None = None,
) -> dict:
    receipt = copy.deepcopy(receipt)
    if receipt.get("status") != "ran":
        return receipt
    if "scope" not in receipt and scope_if_missing is not None and os.environ.get("NO_SCOPE") != "1":
        receipt["scope"] = scope_if_missing
    scope = receipt.get("scope")
    measured_scope = scope if scope in ("full", "diff-only", "unverified") else "full"
    raw_head = receipt.get("head")
    valid_head = isinstance(raw_head, str) and bool(re.fullmatch("[0-9a-f]{40}", raw_head))
    head = raw_head if valid_head else "1" * 40
    state = {"head": head, "tree": "2" * 40, "content_hash": "3" * 64, "paths": 1, "clean": True}
    receipt.setdefault("network", "unverified")
    artifact = receipt.setdefault("reviewed_artifact", {})
    artifact["tree_observation"] = {
        "version": 1, "before": state, "after": copy.deepcopy(state),
        "measurements": {"scope": measured_scope, "network": receipt["network"],
                         "network_source": "unverified", "exec_log_sha256": None},
    }
    # EVERY ran carrier is schema 5 with identities read from the repository
    # (#2170). A partial scope used to stay at the input schema with placeholder
    # trees - the exact shape #2170 closes, and one no writer produces: every
    # committed receipt carrying a tree observation is schema 5. Partial
    # carriers differ from full ones only in their limitation and skip reason.
    receipt["schema"] = 5
    if scope == "full":
        receipt.setdefault("review_limitations", ["network-unprobed"])
    base_sha = head
    merge_base = head
    patch_sha = hashlib.sha256(b"").hexdigest()
    git_cwd = Path(repo) if repo is not None else Path.cwd()
    git_env = isolated_git_environment()
    if valid_head:
        try:
            head_ok = subprocess.run(
                ["git", "cat-file", "-e", f"{head}^{{commit}}"],
                cwd=git_cwd,
                env=git_env,
                capture_output=True,
                check=False,
            ).returncode == 0
            if head_ok:
                actual_tree = subprocess.check_output(
                    ["git", "rev-parse", f"{head}^{{tree}}"],
                    cwd=git_cwd,
                    env=git_env,
                    stderr=subprocess.PIPE,
                    text=True,
                ).strip()
                for when in ("before", "after"):
                    artifact["tree_observation"][when]["tree"] = actual_tree
                for cand in (
                    "refs/remotes/origin/main",
                    "refs/remotes/origin/master",
                    "refs/heads/main",
                    "refs/heads/master",
                ):
                    sr = subprocess.run(
                        ["git", "show-ref", "--verify", "--quiet", cand],
                        cwd=git_cwd,
                        env=git_env,
                        capture_output=True,
                        check=False,
                    )
                    if sr.returncode == 0:
                        base_sha = subprocess.check_output(
                            ["git", "rev-parse", f"{cand}^{{commit}}"],
                            cwd=git_cwd,
                            env=git_env,
                            stderr=subprocess.PIPE,
                            text=True,
                        ).strip()
                        break
                merge_base = subprocess.check_output(
                    ["git", "merge-base", str(base_sha), str(head)],
                    cwd=git_cwd,
                    env=git_env,
                    stderr=subprocess.PIPE,
                    text=True,
                ).strip()
                patch_sha = _canonical_patch_sha256(git_cwd, merge_base, str(head))
        except (OSError, subprocess.SubprocessError):
            pass
    artifact.setdefault("target_head", head)
    artifact.setdefault("base_sha", base_sha)
    artifact.setdefault("merge_base", merge_base)
    artifact.setdefault("patch_sha256", patch_sha)
    artifact.setdefault("method", "runtime-head")
    if scope != "full":
        receipt.setdefault("required_review_skip_reason", "Fixture review intentionally covers partial scope.")
    return receipt


def fixture_graph_shape(row: dict) -> dict:
    """Read recorded Git graphs by parent edges/ref roles, independent of IDs."""
    nodes = []
    for line in row["commits"].splitlines():
        fields = line.split()
        sha = fields.pop(0)
        parents = []
        while fields and re.fullmatch("[0-9a-f]{40}", fields[0]):
            parents.append(fields.pop(0))
        nodes.append((sha, parents, " ".join(fields)))
    ids = {sha: i for i, (sha, _, _) in enumerate(nodes)}
    try:
        return {
            "nodes": [(message, [ids[parent] for parent in parents]) for _, parents, message in nodes],
            "refs": [(name, ids[sha]) for name, sha in (line.split() for line in row["refs"].splitlines())],
            "HEAD": ids[row["head"]], "symbolic_head": row["symbolic_head"],
        }
    except KeyError as exc:
        raise ValueError("fixture graph has an unresolved parent/ref/head") from exc


if __name__ == "__main__":
    print(json.dumps(modern_receipt(json.load(sys.stdin)), indent=2))


# --- #2170: forged partial receipts and receipt-path component defects --------

#: The three components between a checkout root and its receipts, outermost first.
RECEIPT_COMPONENTS = ("docs", "docs/measurements", "docs/measurements/counter-model")
#: Defects that must read UNKNOWN, never not-enrolled. ``symlink`` points at a real
#: directory OUTSIDE the checkout (the read-from-elsewhere case); ``non-dir`` puts a
#: regular file in the component's place; ``unsearchable`` drops every mode bit.
COMPONENT_DEFECTS = ("symlink", "non-dir", "unsearchable")


def fabricated_partial_receipt(head: str, branch: str, *, schema: int = 1) -> dict:
    """The #2170 forgery: a partial review whose tree observation names nothing real.

    The observed head does not exist, the tree OID was never committed, the
    default ref is absent and the merge base is all zeros. ``head`` is a real,
    reachable commit, so selection and ancestry checks accept the receipt and
    only the tree-observation policy stands between it and enrolment.
    """
    side = {"head": "1" * 40, "tree": "2" * 40, "content_hash": "3" * 64, "paths": 1, "clean": True}
    return {
        "schema": schema, "recorded_at": "2026-12-21T00:00:00Z", "issue": "2170",
        "branch": branch, "head": head, "status": "ran",
        "reviewer": "codex/gpt-6-astra", "implementer": "claude/claude-opus-5",
        "passes": 1, "scope": "diff-only", "network": "unverified",
        "required_review_skip_reason": "partial review: diff only",
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
        "reviewed_artifact": {"tree_observation": {
            "version": 1, "before": dict(side), "after": dict(side),
            "default_ref": "refs/remotes/origin/does-not-exist", "merge_base": "0" * 40,
            "measurements": {"scope": "diff-only", "network": "unverified",
                             "network_source": "unverified", "exec_log_sha256": None},
        }},
    }


def apply_component_defect(repo: Path, component: str, defect: str, outside: Path) -> None:
    """Turn one existing receipt-path component into ``defect`` and assert it took.

    ``outside`` is a scratch directory that is NOT inside ``repo``; a symlinked
    component points into it, carrying the original contents along, so the
    receipts are still reachable THROUGH the link. Every branch asserts its own
    precondition before returning (the negative-fixture rule).
    """
    path = repo / component
    assert path.is_dir() and not path.is_symlink(), f"precondition: {component} starts as a real directory"
    if defect == "symlink":
        target = outside / component.replace("/", "-")
        os.rename(path, target)
        path.symlink_to(target, target_is_directory=True)
        assert path.is_symlink() and path.resolve() == target.resolve() and target.is_dir()
        assert not str(path.resolve()).startswith(str(repo.resolve()) + os.sep), \
            "precondition: the symlink leaves the checkout"
    elif defect == "non-dir":
        target = outside / (component.replace("/", "-") + "-moved")
        os.rename(path, target)
        path.write_text("not a directory\n")
        assert path.is_file() and not path.is_symlink()
    elif defect == "unsearchable":
        path.chmod(0)
        assert not os.access(path, os.X_OK), "precondition: the component cannot be searched"
    else:  # pragma: no cover - a typo in a parametrization
        raise ValueError(defect)


def restore_component_modes(repo: Path) -> None:
    """Give every component its search bit back so tmp_path cleanup can remove it."""
    for component in RECEIPT_COMPONENTS:
        path = repo / component
        if path.is_dir() and not path.is_symlink():
            path.chmod(0o755)
