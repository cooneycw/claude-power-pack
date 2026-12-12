"""Run the actual agy-run.py gate against one committed case.

Each case is a scenario for a fake ``agy`` (fake-agy.py.tmpl, shared with
tests/test_agy_run.py: a model of the measured 1.5.29 behaviour), run inside a throwaway committed repository. The gate
under test is ``sys.argv[2]``: the real runner, or a blind anchor.

GOOD: the gate answered (exit 0, an unattested packet).
BAD:  the gate refused (exit 3, ``AGY_RUN: refused``).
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
from pathlib import Path

root = Path(__file__).resolve().parents[2]
FAKE_AGY = (root / "controls" / "agy-run" / "fake-agy.py.tmpl").read_text()

case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text())
gate = sys.argv[2]


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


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
    scenario = dict(case.get("scenario", {}))
    for action in scenario.get("actions", []):
        if action.get("path") == "@repo":
            action["path"] = str(repo / "a.txt")
    fake_dir = tmp / "fakeagy"
    fake_dir.mkdir()
    fake = fake_dir / "agy"
    fake.write_text(FAKE_AGY.format(python=sys.executable))
    fake.chmod(0o755)
    (fake_dir / "scenario.json").write_text(json.dumps(scenario))
    # The planted precondition is really present before the gate runs.
    assert json.loads((fake_dir / "scenario.json").read_text()) == scenario, "scenario not planted"
    out = tmp / "packet.json"
    argv = [sys.executable, gate, "ask", "--root", str(repo), "--agy", str(fake),
            "--output", str(out), *case.get("extra_args", [])]
    result = subprocess.run(argv, input="question", text=True, capture_output=True,
                            env=dict(os.environ), check=False)
    if result.returncode == 0 and out.is_file() \
            and json.loads(out.read_text()).get("provenance") == "unattested":
        verdict = "GOOD"
    elif result.returncode == 3 and "AGY_RUN: refused" in result.stderr:
        verdict = "BAD"
    else:
        verdict = "ERROR"
print("AGY_RUN_CONTROL: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict])
