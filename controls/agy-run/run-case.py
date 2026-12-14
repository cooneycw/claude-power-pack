"""Run the actual agy-run.py gate against one committed case (#2023, #2064).

Each case is a scenario for a fake ``agy`` (fake-agy.py.tmpl, shared with
tests/test_agy_run.py: a model of the measured 1.5.29/1.5.30 behaviour), run
against ``ask``, ``exec``, or ``status``. The gate under test is ``sys.argv[2]``:
the real runner, or a blind anchor.

GOOD: the gate answered/completed/reported ready (exit 0, valid schema).
BAD:  the gate refused/reported not_ready (exit 3) FOR THIS CASE'S REASON
      (``refusal`` / ``status_check`` in the fixture), with no forbidden leak
      and its side-effect witness when it names one.
ERROR: anything else.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[2]
FAKE_AGY = (root / "controls" / "agy-run" / "fake-agy.py.tmpl").read_text(encoding="utf-8")

case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text(encoding="utf-8"))
gate = sys.argv[2]
subcommand = case.get("subcommand", "ask")


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True
    ).stdout.strip()


def _strict_loads(text):
    def _bad(tok):
        raise ValueError(f"non-standard JSON constant {tok!r}")

    return json.loads(text, parse_constant=_bad)


with tempfile.TemporaryDirectory(prefix="agy-run-control-") as tmp_str:
    tmp = Path(tmp_str)
    repo = tmp / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "c@example.invalid")
    git(repo, "config", "user.name", "c")
    (repo / "a.txt").write_text("line one\n", encoding="utf-8")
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
    fake.write_text(FAKE_AGY.format(python=sys.executable), encoding="utf-8")
    fake.chmod(0o755)
    (fake_dir / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
    if json.loads((fake_dir / "scenario.json").read_text(encoding="utf-8")) != scenario:
        print("AGY_RUN_CONTROL: ERROR")
        raise SystemExit(3)

    effective_gate = gate
    if case.get("disable_adapter") and Path(gate).resolve() == (root / "scripts" / "agy-run.py").resolve():
        staged = tmp / "staged-no-adapter"
        (staged / "scripts").mkdir(parents=True)
        (staged / "lib" / "counter_model").mkdir(parents=True)
        shutil.copy2(root / "scripts" / "agy-run.py", staged / "scripts" / "agy-run.py")
        shutil.copy2(root / "lib" / "agy_run.py", staged / "lib" / "agy_run.py")
        (staged / "lib" / "counter_model" / "__init__.py").write_text(
            "def build_default_registry(**_kwargs):\n"
            "    raise RuntimeError('agy adapter disabled for negative control')\n",
            encoding="utf-8",
        )
        effective_gate = str(staged / "scripts" / "agy-run.py")

    out = tmp / "packet.json"
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "PYTHONHOME")
    }
    env["PATH"] = f"{fake_dir}{os.pathsep}{env.get('PATH', '')}"

    tmpdir_target = None
    tmpdir_before = None
    if subcommand == "ask":
        argv = [
            sys.executable,
            effective_gate,
            "ask",
            "--root",
            str(target_root),
            "--output",
            str(out),
            *case.get("extra_args", []),
        ]
        stdin_data = case.get("prompt", "question")
        if case.get("tmpdir") in ("@git-dir", "@common-dir"):
            flag = "--absolute-git-dir" if case["tmpdir"] == "@git-dir" else "--git-common-dir"
            named = Path(git(target_root, "rev-parse", flag))
            tmpdir_target = (named if named.is_absolute() else target_root / named).resolve()
            if tmpdir_target == target_root.resolve() or target_root.resolve() in tmpdir_target.parents:
                print("AGY_RUN_CONTROL: ERROR")
                raise SystemExit(3)
            tmpdir_before = (
                tmpdir_target.stat().st_mtime_ns,
                sorted(str(p.relative_to(tmpdir_target)) for p in tmpdir_target.rglob("*")),
            )
            env["TMPDIR"] = str(tmpdir_target)
    elif subcommand == "exec":
        exec_cwd = tmp / "greenfield"
        exec_cwd.mkdir()
        argv = [
            sys.executable,
            effective_gate,
            "exec",
            "--cwd",
            str(exec_cwd),
            "--output",
            str(out),
            *case.get("extra_args", []),
        ]
        stdin_data = case.get("prompt", "perform one-shot task")
    elif subcommand == "status":
        argv = [sys.executable, effective_gate, "status", "--json", *case.get("extra_args", [])]
        stdin_data = ""
    else:
        print("AGY_RUN_CONTROL: ERROR")
        raise SystemExit(3)

    t0 = time.monotonic()
    result = subprocess.run(
        argv,
        input=stdin_data,
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    elapsed = time.monotonic() - t0

    expected = case.get("refusal", "")
    if isinstance(expected, str):
        expected_list = [expected] if expected else []
    elif isinstance(expected, list):
        expected_list = list(expected)
    else:
        expected_list = []
    status_checks_raw = case.get("status_check", [])
    if isinstance(status_checks_raw, str):
        status_checks = [status_checks_raw] if status_checks_raw else []
    else:
        status_checks = list(status_checks_raw)
    is_bad_case = bool(expected_list or status_checks)
    forbidden = case.get("forbid_refusal", [])
    forbidden_list = [forbidden] if isinstance(forbidden, str) else list(forbidden)
    combined_output = result.stdout + "\n" + result.stderr
    forbid_ok = all(item not in combined_output for item in forbidden_list)
    good_forbid_ok = True if is_bad_case else forbid_ok
    max_seconds = case.get("max_seconds")
    timing_ok = max_seconds is None or elapsed <= float(max_seconds)
    witness_ok = True
    if case.get("witness") == "planted":
        witness_ok = (target_root / "a.txt").read_text(encoding="utf-8") == "PLANTED"
    elif case.get("witness") == "no-tmpdir-write":
        if tmpdir_target is None or tmpdir_before is None:
            witness_ok = False
        else:
            tmpdir_after = (
                tmpdir_target.stat().st_mtime_ns,
                sorted(str(p.relative_to(tmpdir_target)) for p in tmpdir_target.rglob("*")),
            )
            witness_ok = tmpdir_after == tmpdir_before and not (fake_dir / "record.json").exists()
    elif case.get("witness") == "no-model-run":
        witness_ok = not (fake_dir / "record.json").exists()

    if subcommand == "status":
        parsed = None
        try:
            parsed = _strict_loads(result.stdout)
        except ValueError:
            parsed = None
        status_match = bool(status_checks) and all(item in result.stdout for item in status_checks)
        good_shape = (
            isinstance(parsed, dict)
            and parsed.get("schema") == "agy-run-status/1"
            and parsed.get("ready") is True
            and parsed.get("status") == "ready"
            and isinstance(parsed.get("cli"), dict)
            and parsed["cli"].get("installed") is True
            and parsed["cli"].get("version") == "1.5.30"
            and parsed["cli"].get("version_matches_pin") is True
            and isinstance(parsed.get("auth"), dict)
            and parsed["auth"].get("signed_in") is True
            and isinstance(parsed.get("runtime_evidence_adapter"), dict)
            and parsed["runtime_evidence_adapter"].get("available") is True
        )
        bad_shape = (
            isinstance(parsed, dict)
            and parsed.get("schema") == "agy-run-status/1"
            and parsed.get("ready") is False
            and parsed.get("status") == "not_ready"
        )
        if result.returncode == 0 and good_shape and good_forbid_ok:
            verdict = "GOOD"
        elif result.returncode == 3 and bad_shape and status_match and forbid_ok and timing_ok:
            verdict = "BAD"
        else:
            verdict = "ERROR"
            sys.stderr.write((result.stdout + "\n" + result.stderr)[-2000:])
    elif subcommand == "exec":
        refusal_ok = bool(expected_list) and all(item and item in result.stderr for item in expected_list)
        exec_good = False
        if result.returncode == 0 and out.is_file():
            try:
                pkt = _strict_loads(out.read_text(encoding="utf-8"))
                exec_good = (
                    isinstance(pkt, dict)
                    and pkt.get("schema") == "agy-run-exec/1"
                    and pkt.get("command") == "exec"
                    and pkt.get("provenance") == "unattested"
                    and pkt.get("model") is None
                    and pkt.get("network") == "unrestricted (exec)"
                    and isinstance(pkt.get("answer"), str)
                    and bool(pkt["answer"].strip())
                    and type(pkt.get("tool_attempts")) is int
                    and type(pkt.get("tool_errors")) is int
                    and isinstance(pkt.get("web_tools_used"), list)
                )
            except ValueError:
                exec_good = False
        if exec_good and good_forbid_ok:
            verdict = "GOOD"
        elif (
            result.returncode == 3
            and "AGY_RUN: refused" in result.stderr
            and not out.exists()
            and refusal_ok
            and forbid_ok
            and timing_ok
            and witness_ok
        ):
            verdict = "BAD"
        else:
            verdict = "ERROR"
            sys.stderr.write(result.stderr[-2000:])
    else:
        refusal_ok = bool(expected_list) and all(item and item in result.stderr for item in expected_list)
        ask_good = False
        if result.returncode == 0 and out.is_file():
            try:
                pkt = _strict_loads(out.read_text(encoding="utf-8"))
                ask_good = isinstance(pkt, dict) and pkt.get("provenance") == "unattested"
            except ValueError:
                ask_good = False
        if ask_good and good_forbid_ok:
            verdict = "GOOD"
        elif (
            result.returncode == 3
            and "AGY_RUN: refused" in result.stderr
            and not out.exists()
            and refusal_ok
            and forbid_ok
            and timing_ok
            and witness_ok
        ):
            verdict = "BAD"
        else:
            verdict = "ERROR"
            sys.stderr.write(result.stderr[-2000:])

print("AGY_RUN_CONTROL: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict])
