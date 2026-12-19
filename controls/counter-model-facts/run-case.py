"""Exercise actual writer refusals; positive copied facts remain UNKNOWN."""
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


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    ).strip()


case = Path(sys.argv[1])
gate = str(Path(sys.argv[2]).resolve())
config = json.loads((case / "case.json").read_text(encoding="utf-8"))
if config["mode"] == "validate" and shutil.which("git") is None:
    print("CM_FACTS: unavailable - git")
    raise SystemExit(3)

with tempfile.TemporaryDirectory(prefix="cm-facts-") as tmp:
    tmp_path = Path(tmp)
    target = tmp_path / "receipts"
    run_cwd: Path | None = None
    base_env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("KYLE_SUBSTRATE", "KYLE_SESSION_ID", "KYLE_MCP_TOKEN")
    }
    if config["mode"] == "validate":
        repo = tmp_path / "repo"
        home = tmp_path / "home"
        home.mkdir()
        env = init_disposable_repository(
            repo,
            initial_branch="main",
            environment=isolated_git_environment({
                **base_env,
                "HOME": str(home),
                "TMPDIR": str(tmp_path),
            }),
        )
        (repo / "tracked.txt").write_text("base\n", encoding="utf-8")
        _git(repo, env, "add", "tracked.txt")
        _git(repo, env, "commit", "-qm", "base")
        m0 = _git(repo, env, "rev-parse", "HEAD")
        _git(repo, env, "update-ref", "refs/remotes/origin/main", m0)
        rec = json.loads((case / "receipt.json").read_text(encoding="utf-8"))
        branch = str(rec.get("branch", "facts-fixture"))
        _git(repo, env, "checkout", "-qb", branch)
        (repo / "tracked.txt").write_text("reviewed\n", encoding="utf-8")
        _git(repo, env, "commit", "-qam", "reviewed")
        c1 = _git(repo, env, "rev-parse", "HEAD")
        tree = _git(repo, env, "rev-parse", f"{c1}^{{tree}}")
        patch_sha256 = _canonical_patch_sha256(repo, m0, c1)
        rec["head"] = c1
        art = rec["reviewed_artifact"]
        art["target_head"] = c1
        art["base_sha"] = m0
        art["merge_base"] = m0
        art["patch_sha256"] = patch_sha256
        for when in ("before", "after"):
            art["tree_observation"][when]["head"] = c1
            art["tree_observation"][when]["tree"] = tree
        target = repo / "docs" / "measurements" / "counter-model"
        target.mkdir(parents=True, exist_ok=True)
        (target / "receipt.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
        args = ["validate", "--required", "--dir", str(target)]
        run_cwd = repo
    else:
        env = isolated_git_environment(base_env)
        value = json.loads((case / "packet.json").read_text(encoding="utf-8"))
        if "plant" in config:
            cursor = value
            for key in config["plant"]:
                cursor = cursor[key]
            assert cursor == config["value"], "negative precondition was not planted"
        if config.get("different_sha"):
            assert value["envelope"]["observation"]["sha"] != config["head"]
        reviewers = tmp_path / "reviewers"
        reviewers.mkdir()
        args = [
            "write",
            "--dir",
            str(target),
            "--issue",
            "2863",
            "--branch",
            "facts-fixture",
            "--status",
            "ran",
            "--head",
            config["head"],
            "--implementer-facts",
            str(case / "packet.json"),
            "--reviewer-session-id",
            "unread-reviewer",
            "--claude-projects-dir",
            str(reviewers),
        ]
    result = subprocess.run([sys.executable, gate, *args], cwd=run_cwd, text=True, capture_output=True, env=env)
    output = result.stdout + result.stderr
    if result.returncode == 0:
        verdict = "GOOD"
    elif (
        config["mode"] == "facts"
        and result.returncode == 1
        and "COUNTER_MODEL_EVIDENCE: REFUSED" in output
        and config.get("diagnostic", "facts do not match the closed schema") in output
    ):
        verdict = "BAD"
    elif (
        result.returncode == 1
        and "COUNTER_MODEL_EVIDENCE: UNKNOWN" in output
        and config.get("unknown_diagnostic")
        and config["unknown_diagnostic"] in output
    ):
        verdict = "UNKNOWN"
    else:
        verdict = "ERROR"
    if config["mode"] == "facts" and result.returncode:
        assert not target.exists() or not list(target.iterdir()), "a refusal emitted a receipt"
print("CM_FACTS: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "UNKNOWN": 2, "ERROR": 3}[verdict])
