"""Run the actual agy-run.py gate against one committed case.

Each case is a scenario for a fake ``agy`` (fake-agy.py.tmpl, shared with
tests/test_agy_run.py: a model of the measured 1.5.29 behaviour, unchanged on
1.5.30), run inside a throwaway committed repository. The gate
under test is ``sys.argv[2]``: the real runner, or a blind anchor.

GOOD: the gate answered (exit 0, an unattested packet).
BAD:  the gate refused (exit 3) FOR THIS CASE'S REASON (``refusal`` in the
      fixture), with its side-effect witness when it names one.
ERROR: anything else.

The planted-write case uses a BROKEN agy that ignores its deny rules, so a
working gate must refuse it (observation and stream layers); a gate that answers
it has let a write through.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[2]
FAKE_AGY = (root / "controls" / "agy-run" / "fake-agy.py.tmpl").read_text()

case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text())
gate = sys.argv[2]


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True
    ).stdout.strip()


with tempfile.TemporaryDirectory(prefix="agy-run-control-") as tmp:
    tmp = Path(tmp)
    repo = tmp / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "c@example.invalid")
    git(repo, "config", "user.name", "c")
    (repo / "a.txt").write_text("line one\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    target_root = repo
    if case.get("linked_worktree"):
        target_root = tmp / "linked"
        git(repo, "worktree", "add", "-q", "-b", "linked-case", str(target_root), "main")
    scenario = dict(case.get("scenario", {}))
    for action in scenario.get("actions", []):
        if action.get("path") == "@repo":
            action["path"] = str(target_root / "a.txt")
    fake_dir = tmp / "fakeagy"
    fake_dir.mkdir()
    fake = fake_dir / "agy"
    fake.write_text(FAKE_AGY.format(python=sys.executable))
    fake.chmod(0o755)
    (fake_dir / "scenario.json").write_text(json.dumps(scenario))
    # The planted precondition is really present before the gate runs.
    assert json.loads((fake_dir / "scenario.json").read_text()) == scenario, "scenario not planted"
    out = tmp / "packet.json"
    argv = [sys.executable, gate, "ask", "--root", str(target_root),
            "--output", str(out), *case.get("extra_args", [])]
    env = dict(os.environ, PATH=f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    tmpdir_target = None
    tmpdir_before = None
    if case.get("tmpdir") in ("@git-dir", "@common-dir"):
        flag = "--absolute-git-dir" if case["tmpdir"] == "@git-dir" else "--git-common-dir"
        named = Path(git(target_root, "rev-parse", flag))
        tmpdir_target = (named if named.is_absolute() else target_root / named).resolve()
        assert tmpdir_target != target_root.resolve() and target_root.resolve() not in tmpdir_target.parents, (
            "precondition: linked git metadata lives outside the worktree top level"
        )
        tmpdir_before = (
            tmpdir_target.stat().st_mtime_ns,
            sorted(str(p.relative_to(tmpdir_target)) for p in tmpdir_target.rglob("*")),
        )
        env["TMPDIR"] = str(tmpdir_target)
    t0 = time.monotonic()
    result = subprocess.run(argv, input="question", text=True, capture_output=True,
                            env=env, check=False)
    elapsed = time.monotonic() - t0
    # A BAD verdict credits only the refusal this case exists to test, plus any
    # forbidden-leak, timing or side-effect witness it names; an unrelated refusal is ERROR, not BAD.
    expected = case.get("refusal", "")
    expected_list = [expected] if isinstance(expected, str) else list(expected)
    refusal_ok = bool(expected_list) and all(item and item in result.stderr for item in expected_list)
    forbidden = case.get("forbid_refusal", [])
    forbidden_list = [forbidden] if isinstance(forbidden, str) else list(forbidden)
    combined_output = result.stdout + "\n" + result.stderr
    forbid_ok = all(item not in combined_output for item in forbidden_list)
    max_seconds = case.get("max_seconds")
    timing_ok = max_seconds is None or elapsed <= float(max_seconds)
    witness_ok = True
    if case.get("witness") == "planted":
        witness_ok = (target_root / "a.txt").read_text() == "PLANTED"
    elif case.get("witness") == "no-tmpdir-write":
        assert tmpdir_target is not None and tmpdir_before is not None
        tmpdir_after = (
            tmpdir_target.stat().st_mtime_ns,
            sorted(str(p.relative_to(tmpdir_target)) for p in tmpdir_target.rglob("*")),
        )
        witness_ok = tmpdir_after == tmpdir_before and not (fake_dir / "record.json").exists()
    elif case.get("witness") == "no-model-run":
        witness_ok = not (fake_dir / "record.json").exists()
    if result.returncode == 0 and out.is_file() \
            and json.loads(out.read_text()).get("provenance") == "unattested":
        verdict = "GOOD"
    elif result.returncode == 3 and "AGY_RUN: refused" in result.stderr \
            and not out.exists() and refusal_ok and forbid_ok and timing_ok and witness_ok:
        verdict = "BAD"
    else:
        verdict = "ERROR"
        sys.stderr.write(result.stderr[-2000:])
print("AGY_RUN_CONTROL: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict])
