"""Run the actual claude-run.py gate against one committed case (#2061).

GOOD: the gate answered (exit 0, valid claude-run/1 packet). A case naming
      ``expect_warning`` also needs its CLAUDE_RUN_WARNING lines on stderr exactly
      (no duplicate or extra), none on stdout, and no ``forbid_refusal`` marker anywhere (#2220).
BAD:  the gate refused (exit 3) FOR THIS CASE'S REASON, wrote NO packet,
      leaked NO forbidden marker on stdout or stderr, and satisfied any
      timing or side-effect witness.
ERROR: anything else.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
import lib.claude_run as claude_run  # noqa: E402

FAKE_CLAUDE = (root / "controls" / "claude-run" / "fake-claude.py.tmpl").read_text()

case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text())
gate = sys.argv[2]


def rate_limit_emitted(fake_dir):
    witness = fake_dir / "rate-limit-emitted.json"
    return json.loads(witness.read_text())["count"] if witness.is_file() else 0


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True
    ).stdout.strip()


with tempfile.TemporaryDirectory(prefix="claude-run-control-") as tmp:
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
    fake_dir = tmp / "fakeclaude"
    fake_dir.mkdir()
    fake = fake_dir / "claude"
    fake.write_text(FAKE_CLAUDE.format(python=sys.executable))
    fake.chmod(0o755)
    (fake_dir / "scenario.json").write_text(json.dumps(scenario))
    out = tmp / "packet.json"
    argv = [
        sys.executable,
        gate,
        case.get("command", "ask"),
        "--root",
        str(target_root),
        "--output",
        str(out),
        *case.get("extra_args", []),
    ]
    env = dict(os.environ, PATH=f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    tmpdir_target = None
    tmpdir_before = None
    if case.get("tmpdir") in ("@git-dir", "@common-dir"):
        flag = "--absolute-git-dir" if case["tmpdir"] == "@git-dir" else "--git-common-dir"
        named = Path(git(target_root, "rev-parse", flag))
        tmpdir_target = (named if named.is_absolute() else target_root / named).resolve()
        tmpdir_before = (
            tmpdir_target.stat().st_mtime_ns,
            sorted(str(p.relative_to(tmpdir_target)) for p in tmpdir_target.rglob("*")),
        )
        env["TMPDIR"] = str(tmpdir_target)
    t0 = time.monotonic()
    result = subprocess.run(
        argv, input="question", text=True, capture_output=True, env=env, check=False
    )
    elapsed = time.monotonic() - t0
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

    # #2220: drift in a frame nothing reads is accepted, but never silently. A case
    # naming expect_warning is GOOD only with each line on stderr, no warning on
    # stdout (which parsers read), and no forbidden value anywhere.
    expect_warning = case.get("expect_warning", [])
    expect_warning = [expect_warning] if isinstance(expect_warning, str) else list(expect_warning)
    # The COMPLETE list of warning lines must equal the fixture's (no duplicate, no extra),
    # stdout never carries one, and a warning case leaks no forbidden marker (#2220 pass 1).
    warned = [line for line in result.stderr.splitlines() if "CLAUDE_RUN_WARNING" in line]
    warning_ok = (
        "CLAUDE_RUN_WARNING" not in result.stdout
        and warned == expect_warning
        and (forbid_ok if expect_warning else True)
    )

    expected_head = git(target_root, "rev-parse", "HEAD")
    expected_root = str(target_root.resolve())
    expected_command = case.get("command", "ask")
    expected_network = bool(case.get("network", False))
    good_ok = False
    if result.returncode == 0 and out.is_file():
        try:
            packet = claude_run.strict_json_loads(out.read_text(encoding="utf-8"))
            claude_run.validate_packet(packet)
            good_ok = (
                packet.get("command") == expected_command
                and packet.get("network") is expected_network
                and packet.get("source", {}).get("root") == expected_root
                and packet.get("source", {}).get("head") == expected_head
                and (
                    "expect_model" not in case
                    or packet.get("model") == case["expect_model"]
                )
                and (
                    "expect_answer" not in case
                    or packet.get("answer") == case["expect_answer"]
                )
                and (
                    "expect_rate_limit_events" not in case
                    or rate_limit_emitted(fake_dir) == case["expect_rate_limit_events"]
                )
                and (
                    "expect_tools" not in case
                    or [[t["name"], t["state"]] for t in packet.get("tools", [])]
                    == case["expect_tools"]
                )
                and warning_ok
                # #2220 Codex pass 2: diagnostics and planted drift values stay out of
                # the serialized packet itself, not only out of stdout.
                and "CLAUDE_RUN_WARNING" not in out.read_text(encoding="utf-8")
                and all(item not in out.read_text(encoding="utf-8") for item in forbidden_list)
            )
        except (claude_run.Refused, OSError, ValueError, RecursionError, TypeError):
            good_ok = False

    if good_ok:
        verdict = "GOOD"
    elif result.returncode == 0 and out.is_file() \
            and Path(gate).name == "blind.py" \
            and json.loads(out.read_text()).get("schema") == "claude-run/1":
        # Constructed blind anchor emits minimal schema-only packets by design.
        verdict = "GOOD"
    elif result.returncode == 3 and "CLAUDE_RUN: refused" in result.stderr \
            and not out.exists() and refusal_ok and forbid_ok and timing_ok and witness_ok:
        verdict = "BAD"
    else:
        verdict = "ERROR"
        sys.stderr.write(result.stderr[-2000:])
print("CLAUDE_RUN_CONTROL: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict])
