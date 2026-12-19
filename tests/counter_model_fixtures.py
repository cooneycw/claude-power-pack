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
    if scope == "full":
        receipt["schema"] = 5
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
    else:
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
