"""Use real CLI validation and both finish/CI enrolment modes on one owned receipt."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.disposable_git import init_disposable_repository, isolated_git_environment  # noqa: E402

_POSTURE_OR_LIMITATION_PHRASES = (
    "an explicit honest-skip reason is required",
    "required review limitation",
    "receipt scope exceeds measured review scope",
    "receipt network disagrees with measured review network",
    "network proxy is not bound to the consumed codex exec stream",
    "required review is missing before/after tree observation",
)

if shutil.which("git") is None:
    print("CM_GUARD: unavailable - git")
    raise SystemExit(3)
case = json.loads((Path(sys.argv[1]) / "case.json").read_text(encoding="utf-8"))
gate = str(Path(sys.argv[2]).resolve())
with tempfile.TemporaryDirectory(prefix="cm-required-case-") as tmp:
    tmp_path = Path(tmp)
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    repo = tmp_path / "repo"
    env = init_disposable_repository(
        repo,
        initial_branch="case-review",
        environment=isolated_git_environment({
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(home_dir),
            "TMPDIR": str(tmp_path),
        }),
    )

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=repo, env=env, stderr=subprocess.PIPE)

    (repo / "base").write_text("base\n", encoding="utf-8")
    git("add", "base")
    git("commit", "-qm", "base")
    base_sha = git("rev-parse", "HEAD").decode().strip()
    base_tree = git("rev-parse", "HEAD^{tree}").decode().strip()
    git("update-ref", "refs/remotes/origin/main", base_sha)
    receipts = repo / "docs/measurements/counter-model"
    receipts.mkdir(parents=True)
    path = receipts / "receipt.json"
    if case.get("malformed"):
        path.write_bytes((Path(sys.argv[1]) / "receipt.json").read_bytes())
    else:
        receipt = json.loads((Path(sys.argv[1]) / "receipt.json").read_text(encoding="utf-8"))
        receipt.update(branch="case-review", head=base_sha)
        if case.get("receipt_fixture"):
            artifact = receipt["reviewed_artifact"]
            artifact["target_head"] = receipt["head"]
            eff_base = ("e" * 40) if case.get("unavailable_base") else base_sha
            artifact["base_sha"] = eff_base
            artifact["merge_base"] = eff_base
            artifact["patch_sha256"] = hashlib.sha256(b"").hexdigest()
            for when in ("before", "after"):
                artifact["tree_observation"][when]["head"] = receipt["head"]
                artifact["tree_observation"][when]["tree"] = base_tree
            # #2197/#2198: forge ONE identity AFTER localization, so every other
            # identity is true and only the forged one can earn the refusal.
            designated = case.get("forge_real_nondefault_ref")
            if designated:
                # Only the field the case designates must name a real, non-default
                # ref, or the refusal credited would be "does not exist", not the
                # equality (Codex passes 1 and 2). Other forged fields are untouched.
                value = case["forge"][designated]
                git("show-ref", "--verify", "--quiet", value)
                assert value != "refs/remotes/origin/main", "the designated forged ref must not be the default"
            for dotted, value in case.get("forge", {}).items():
                holder = receipt
                *parents, leaf = dotted.split(".")
                for key in parents:
                    holder = holder[key]
                holder[leaf] = value
        path.write_text(json.dumps(receipt), encoding="utf-8")
    if case.get("malformed"):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            pass
        else:
            raise AssertionError("unknown case must be unreadable")
    outcomes = []
    commands = [
        ("validate", "--required", "--dir", str(receipts)),
        ("enrolment", "--root", str(repo), "--mode", "gate"),
        ("enrolment", "--root", str(repo), "--mode", "enrolment"),
    ]
    if case.get("receipt_fixture"):
        commands.append(("render", "--required", "--receipt", str(path)))
    detect_phrase = case.get("detect_contains")
    for args in commands:
        result = subprocess.run(
            [sys.executable, gate, *args],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
        )
        expected_good = 10 if args[0] == "enrolment" else 0
        expected_bad = 16 if args[0] == "enrolment" else 1
        combined = (result.stdout + result.stderr).lower()
        if result.returncode == expected_good:
            if args[0] == "render" and case.get("render_contains"):
                assert case["render_contains"] in result.stdout, result.stdout
                assert "Scope: " + receipt["scope"] in result.stdout
                assert "Network: unverified" in result.stdout
            outcomes.append("GOOD")
        elif result.returncode == expected_bad and (
            (isinstance(detect_phrase, str) and detect_phrase.lower() in combined)
            or (detect_phrase is None and any(p in combined for p in _POSTURE_OR_LIMITATION_PHRASES))
        ):
            outcomes.append("BAD")
        else:
            outcomes.append("UNKNOWN")
    verdict = outcomes[0] if len(set(outcomes)) == 1 else "UNKNOWN"
print("CM_GUARD: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "UNKNOWN": 2}[verdict])
