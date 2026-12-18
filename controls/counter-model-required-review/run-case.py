"""Use real CLI validation and both finish/CI enrolment modes on one owned receipt."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if shutil.which("git") is None:
    print("CM_GUARD: unavailable - git")
    raise SystemExit(3)
case = json.loads((Path(sys.argv[1]) / "case.json").read_text())
gate = str(Path(sys.argv[2]).resolve())
with tempfile.TemporaryDirectory(prefix="cm-required-case-") as tmp:
    repo = Path(tmp) / "repo"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, stderr=subprocess.PIPE)

    git("init", "-q", "-b", "case-review")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "commit.gpgsign", "false")
    (repo / "base").write_text("base\n")
    git("add", "base")
    git("commit", "-qm", "base")
    base_sha = git("rev-parse", "HEAD").decode().strip()
    git("update-ref", "refs/remotes/origin/main", base_sha)
    receipts = repo / "docs/measurements/counter-model"
    receipts.mkdir(parents=True)
    path = receipts / "receipt.json"
    if case.get("malformed"):
        path.write_bytes((Path(sys.argv[1]) / "receipt.json").read_bytes())
    else:
        import hashlib

        receipt = json.loads((Path(sys.argv[1]) / "receipt.json").read_text())
        receipt.update(branch="case-review", head=base_sha)
        if case.get("receipt_fixture"):
            artifact = receipt["reviewed_artifact"]
            artifact["target_head"] = receipt["head"]
            artifact["base_sha"] = base_sha
            artifact["merge_base"] = base_sha
            artifact["patch_sha256"] = hashlib.sha256(b"").hexdigest()
            for when in ("before", "after"):
                artifact["tree_observation"][when]["head"] = receipt["head"]
        path.write_text(json.dumps(receipt))
    if case.get("malformed"):
        try:
            json.loads(path.read_text())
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
    for args in commands:
        result = subprocess.run([sys.executable, gate, *args], cwd=repo, capture_output=True, text=True)
        expected = 10 if args[0] == "enrolment" else 0
        if result.returncode == expected:
            if args[0] == "render" and case.get("render_contains"):
                assert case["render_contains"] in result.stdout, result.stdout
                assert "Scope: " + receipt["scope"] in result.stdout
                assert "Network: unverified" in result.stdout
            outcomes.append("GOOD")
        elif "required review" in (result.stdout + result.stderr).lower():
            outcomes.append("BAD")
        else:
            outcomes.append("UNKNOWN")
    verdict = outcomes[0] if len(set(outcomes)) == 1 else "UNKNOWN"
print("CM_GUARD: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "UNKNOWN": 2}[verdict])
