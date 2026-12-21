"""Validate real CPP-writer output, then planted retained-evidence defects."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
if str(root) not in sys.path:
    sys.path.insert(0, str(root))

from lib.disposable_git import init_disposable_repository, isolated_git_environment  # noqa: E402
from tests.counter_model_fixtures import _canonical_patch_sha256  # noqa: E402

EXPECTED_DIAGNOSTICS = {
    "upstream-model": "gateway upstream identity unavailable or mismatched",
    "foreign-session": "gateway upstream identity unavailable or mismatched",
    "unsealed": "gateway upstream identity unavailable or mismatched",
    "snapshot-mismatch": "reviewed gateway snapshot disagrees with its evidence",
    "observation-changed": "reviewed tree changed during review (HEAD, tree or content hash)",
    "identity-mismatch": "gateway evidence models disagree with receipt identities",
    "observation-head-moved": "gateway review observations must both name the reviewed artifact's target head",
    "legacy-schema-bypass": "gateway evidence requires schema 5",
}


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    ).strip()


if shutil.which("git") is None:
    print("COPILOT_RECEIPT_CONTROL: unavailable - git")
    raise SystemExit(3)

case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text(encoding="utf-8"))["case"]
gate = str(Path(sys.argv[2]).resolve())
value = json.loads((root / "tests/fixtures/copilot/receipt.fixture").read_text(encoding="utf-8"))

with tempfile.TemporaryDirectory(prefix="copilot-receipt-control-", dir="/tmp") as raw_tmp:
    tmp = Path(raw_tmp)
    repo = tmp / "repo"
    home = tmp / "home"
    home.mkdir()
    env = init_disposable_repository(
        repo,
        initial_branch="main",
        environment=isolated_git_environment({
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(home),
            "TMPDIR": str(tmp),
        }),
    )
    (repo / "tracked.txt").write_text("base\n", encoding="utf-8")
    _git(repo, env, "add", "tracked.txt")
    _git(repo, env, "commit", "-qm", "base")
    m0 = _git(repo, env, "rev-parse", "HEAD")
    _git(repo, env, "update-ref", "refs/remotes/origin/main", m0)
    branch = str(value.get("branch", "fixture"))
    _git(repo, env, "checkout", "-qb", branch)
    (repo / "tracked.txt").write_text("reviewed\n", encoding="utf-8")
    _git(repo, env, "commit", "-qam", "reviewed")
    c1 = _git(repo, env, "rev-parse", "HEAD")
    tree = _git(repo, env, "rev-parse", f"{c1}^{{tree}}")
    patch_sha256 = _canonical_patch_sha256(repo, m0, c1)

    value["head"] = c1
    art = value["reviewed_artifact"]
    art["target_head"] = c1
    art["base_sha"] = m0
    art["merge_base"] = m0
    art["patch_sha256"] = patch_sha256
    for when in ("before", "after"):
        art["tree_observation"][when]["head"] = c1
        art["tree_observation"][when]["tree"] = tree

    if case != "good":
        mutation = json.loads(
            (root / "tests/fixtures/copilot/receipt-bad-cases.fixture").read_text(encoding="utf-8")
        )[case]
        # One {path, value}, or several under "mutations" when a case must change
        # values together to reach the one guard it names (#2038).
        for change in mutation.get("mutations", [mutation]):
            target = value
            for key in change["path"][:-1]:
                target = target[key]
            if change.get("delete"):
                del target[change["path"][-1]]
                assert change["path"][-1] not in target, "bad precondition not planted"
            else:
                target[change["path"][-1]] = change["value"]
                assert target[change["path"][-1]] == change["value"], "bad precondition not planted"

    rdir = repo / "docs" / "measurements" / "counter-model"
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / "receipt.json").write_text(json.dumps(value), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, gate, "validate", "--required", "--dir", str(rdir)],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    out = result.stdout + result.stderr
    if result.returncode == 0 and "COUNTER_MODEL_RECEIPTS: ok" in result.stdout:
        verdict = "GOOD"
    elif result.returncode == 1 and "COUNTER_MODEL_RECEIPTS: invalid" in result.stdout:
        expected = EXPECTED_DIAGNOSTICS.get(case)
        if expected and expected in out:
            verdict = "BAD"
        elif any(
            phrase in out
            for phrase in (
                "unavailable in git history",
                "outside an available git repository",
                "cannot determine default-branch",
                "cannot compute",
                "cannot verify",
            )
        ):
            verdict = "UNKNOWN"
        else:
            verdict = "ERROR"
    else:
        verdict = "ERROR"
print("COPILOT_RECEIPT_CONTROL: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "UNKNOWN": 2, "ERROR": 3}[verdict])
