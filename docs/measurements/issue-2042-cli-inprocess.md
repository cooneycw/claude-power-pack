# Issue 2042 CLI migration measurements

The exact 20-node population below ran in alternating A/B/A/B/A/B order. A uses the two original test modules at da6a0ccb. B uses the migrated modules. Each sample runs one worker (-n 0), PYTHONDONTWRITEBYTECODE=1, Python 3.11.16, the same uv-managed development environment and host PATH. Each uses a fresh, initially absent /tmp fixture root. Worker-02 ran its timing series concurrently, as authorized by the orchestrator.

Elapsed times include make, uv, pytest controller startup, the normal conftest generation and strace overhead. These measurements describe the focused traced batch under the recorded host load. They do not estimate whole-suite savings or physical SSD bytes written.

| Pair | Original seconds | Migrated seconds | Original load1 before/after | Migrated load1 before/after |
|---|---|---|---|---|
| 1 | 19.911 | 15.421 | 13.607 / 15.529 | 15.529 / 18.672 |
| 2 | 22.812 | 16.785 | 18.672 / 20.863 | 20.863 / 24.902 |
| 3 | 23.554 | 14.079 | 24.902 / 24.131 | 24.131 / 24.463 |

Median elapsed time fell from 22.812 to 15.421 seconds (32.4% for this traced batch).

| Event count, identical in each sample of its side | Original | Migrated |
|---|---|---|
| Outer check-negative-controls.py launches | 15 | 0 |
| Outer flow-plan-record.py launches | 9 | 4 |
| Outer counter-model-receipt.py launches | 0 | 0 |
| Explicit Git execs | 90 | 90 |
| Explicit shell execs | 0 | 0 |
| Pytest controllers | 1 | 1 |
| Descendant pytest launches | 0 | 0 |
| Temporary file creations | 286 | 286 |
| Successful temporary O_CREAT opens | 296 | 296 |

The batch removes 20 outer interpreter launches. Temporary-file creation is unchanged because the same fixtures are constructed. The measured outcome supports reduced process startup overhead. It provides no evidence of reduced temporary-file creation or SSD write volume. Four retained start calls still launch flow-plan-record, whose child gh/Git behavior remains a real process path.

The trace extractor processes successful execve calls by executable and script path. Within the initially empty fixture root it counts a first successful O_CREAT open as creation, follows successful renames/deletions, and counts O_EXCL success as creation. Reopening an existing file is counted separately. The scoped fixtures create regular files through these operations. This extractor does not establish creation counts for unobserved hard-link or symlink operations. The schema fixtures use write_text and Git writes.

The committed controls pin one observed CLI launch versus zero after changing its path, and two actual creations across four create-opens, including a rename and delete/recreate sequence. Initial traces with truncated argv were discarded. An overlapping mutation/baseline attempt was also discarded. The earlier three-run baseline is superseded by this alternating series.

## Frozen population

```text
tests/test_negative_controls.py::test_an_unknown_top_level_key_is_refused
tests/test_negative_controls.py::test_a_near_miss_spelling_of_combinations_is_still_refused
tests/test_negative_controls.py::test_an_anchor_kind_is_validated[unknown-kind]
tests/test_negative_controls.py::test_an_anchor_kind_is_validated[historical-without-sha]
tests/test_negative_controls.py::test_an_anchor_kind_is_validated[historical-without-origin]
tests/test_negative_controls.py::test_an_anchor_kind_is_validated[kind-list]
tests/test_negative_controls.py::test_an_anchor_kind_is_validated[kind-object]
tests/test_negative_controls.py::test_expected_exit_must_be_an_int
tests/test_negative_controls.py::test_expected_exit_on_a_good_case_must_agree_with_good_exit
tests/test_negative_controls.py::test_expected_exit_on_a_bad_case_must_not_equal_good_exit
tests/test_negative_controls.py::test_case_good_signal_is_refused_on_a_non_good_case
tests/test_negative_controls.py::test_case_good_signal_bad_pattern_is_unresolved_not_a_silent_fallback[(unclosed-uncompilable]
tests/test_negative_controls.py::test_case_good_signal_bad_pattern_is_unresolved_not_a_silent_fallback[.*-dot-star]
tests/test_negative_controls.py::test_case_good_signal_bad_pattern_is_unresolved_not_a_silent_fallback[-empty]
tests/test_negative_controls.py::test_case_good_signal_must_be_a_string
tests/test_flow_plan_record_wrappers.py::test_a_malformed_plan_is_refused_and_writes_nothing[unparseable-line]
tests/test_flow_plan_record_wrappers.py::test_a_malformed_plan_is_refused_and_writes_nothing[no-numbered-line]
tests/test_flow_plan_record_wrappers.py::test_a_malformed_plan_is_refused_and_writes_nothing[no-section-c]
tests/test_flow_plan_record_wrappers.py::test_a_malformed_plan_is_refused_and_writes_nothing[injected-marker]
tests/test_flow_plan_record_wrappers.py::test_approve_plan_without_a_run_identity_is_refused
```

## Negative controls and focused validation

Before migration, bypassing expected_exit type validation made test_expected_exit_must_be_an_int fail with BLIND versus UNRESOLVED. The original source was restored. The committed moved-test mutation reproduces that failure. The footer mutation sends FLOW_PLAN_RECORD_EXIT to stdout, which fails the real subprocess channel assertion while the in-process parser call stays green. Disabling cwd, environment, argv or module restoration makes the adapter state assertions fail. Each mutant has an asserted precondition.

make lint passed. The initial focused run passed 34 tests in 2.96 seconds. The second focused run, including the committed report-extractor control, passed all 35 tests in 4.82 seconds. Full verification and cross-model review await the orchestrator execution window.

## Readers of the changed test output

| Reader | Result |
|---|---|
| Pytest | Real main return values and captured diagnostics passed the 20 migrated nodes. |
| Executable callers | Real external-cwd launches passed for all three scripts. The footer mutation demonstrates the subprocess channel assertion can fail. |
| flow-provenance-test | The retained real-process successful approval witness passed, with 45 unrelated cases deselected. |
| Strict control gate, census and verify-coverage | Production script and declared consumer bytes are unchanged. Broad gate execution is pending. |
| Measurement reviewer | The embedded extractor ran against known one/zero-launch traces and the create/rewrite/rename/delete/recreate control in the 35-test pass. |
| Plan-compliance reader | The file-set comparison agrees with the approved plan. The separate demonstrated-lanes record supplies the three promised lanes. |

## Reproduce and check the extractor

Save the frozen population above to /tmp/2042-nodes.txt, save the following program to /tmp/2042-series.py, and run it from the worktree after obtaining a timing window. It restores the migrated test files in finally. The baseline is pinned to da6a0ccb. The trace uses a newly minted, initially absent fixture root and tracks successful create opens, renames and deletions within that root. It counts a reopen as a new creation only after a deletion or rename has removed the prior file. O_EXCL successes always create a file. The committed test executes the embedded controls against the same extractor.

```python
"""Matched alternating series. Run only with the wave's timing authorization."""
import ast
import json
import os
import re
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path.cwd()
TESTS = ["tests/test_negative_controls.py", "tests/test_flow_plan_record_wrappers.py"]


def parse_trace(path, base):
    """Count successful execs and creations inside an initially absent fixture root."""
    records = []
    pending = {}
    parents = {}
    for line in path.read_text().splitlines():
        match = re.match(r"(\d+)\s+(\d+\.\d+)\s+(.*)", line)
        if not match:
            continue
        pid, stamp, call = int(match[1]), float(match[2]), match[3]
        if "<unfinished ...>" in call:
            pending[pid] = call.replace("<unfinished ...>", "")
            continue
        resumed = re.match(r"<\.\.\. (\w+) resumed>(.*)", call)
        if resumed:
            assert pid in pending, line
            call = pending.pop(pid) + resumed[2]
        if re.match(r"(clone|clone3|fork|vfork)\(", call):
            child = re.search(r"= (\d+)$", call)
            if child and int(child[1]) > 0:
                parents[int(child[1])] = pid
        records.append((stamp, pid, call))
    assert not pending, pending
    records.sort()
    changes = {}
    for stamp, pid, call in records:
        if call.startswith("chdir(") and call.endswith("= 0"):
            arg = re.findall(r'"(?:[^"\\]|\\.)*"', call)[0]
            changes.setdefault(pid, []).append((stamp, ast.literal_eval(arg)))

    def cwd(pid, stamp):
        own = [value for when, value in changes.get(pid, []) if when <= stamp]
        if own:
            value = own[-1]
            assert value.startswith("/"), value
            return value
        if pid in parents:
            return cwd(parents[pid], stamp)
        return str(ROOT)

    def absolute(value, pid, stamp):
        return os.path.normpath(os.path.join(cwd(pid, stamp), value))

    exists = set()
    creations = 0
    create_opens = 0
    execs = []
    for stamp, pid, call in records:
        if call.startswith("execve(") and re.search(r"= 0$", call):
            execs.append(call)
        strings = re.findall(r'"(?:[^"\\]|\\.)*"', call)
        if call.startswith(("openat(", "open(")) and "O_CREAT" in call:
            result = re.search(r"= \d+<([^>]+)>$", call)
            if not result:
                continue
            file = result[1]
            if file.startswith(str(base) + "/"):
                create_opens += 1
                if "O_EXCL" in call or file not in exists:
                    creations += 1
                exists.add(file)
        if call.startswith(("unlink(", "unlinkat(", "rename(", "renameat(", "renameat2(")) and call.endswith("= 0"):
            paths = [absolute(ast.literal_eval(s), pid, stamp) for s in strings]
            if call.startswith("unlink"):
                exists.discard(paths[0])
            else:
                assert len(paths) == 2, call
                exists.discard(paths[0])
                exists.add(paths[1])
    counts = {script: sum("/" + script + '"' in call for call in execs)
              for script in ["check-negative-controls.py", "flow-plan-record.py", "counter-model-receipt.py"]}
    executable_names = [Path(ast.literal_eval(re.findall(r'"(?:[^"\\]|\\.)*"', call)[0])).name for call in execs]
    return dict(outer=counts, git=executable_names.count("git"),
                shell=sum(executable_names.count(s) for s in ["sh", "bash", "dash"]),
                pytest_controllers=executable_names.count("pytest"),
                temp_creation_events=creations, temp_create_opens=create_opens)


def controls():
    with tempfile.TemporaryDirectory(prefix="2042-control-", dir="/dev/shm") as scratch:
        root = Path(scratch)
        base = root / "fixture"
        base.mkdir()
        script = root / "check-negative-controls.py"
        script.write_text(
            "from pathlib import Path\n"
            f"p=Path({str(base)!r})\n"
            "(p/'one').write_text('a')\n(p/'one').write_text('b')\n"
            "(p/'one').rename(p/'two')\n(p/'two').write_text('c')\n"
            "(p/'two').unlink()\n(p/'two').write_text('d')\n"
        )
        trace = root / "trace"
        subprocess.run(trace_command(trace) + [os.sys.executable, str(script)], check=True)
        result = parse_trace(trace, base)
        assert result["outer"]["check-negative-controls.py"] == 1, result
        assert result["temp_creation_events"] == 2, result
        assert result["temp_create_opens"] == 4, result
        assert "check-negative-controls.py" in trace.read_text()
        damaged = trace.read_text().replace("check-negative-controls.py", "other.py")
        assert "check-negative-controls.py" not in damaged
        (root / "damaged").write_text(damaged)
        assert parse_trace(root / "damaged", base)["outer"]["check-negative-controls.py"] == 0
        print("Trace controls PASS: 1/0 launch, 2 creations across 4 create-opens", flush=True)


def trace_command(trace):
    return ["strace", "-s", "4096", "-f", "-ttt", "-yy", "-qq", "-e",
            "trace=execve,openat,open,chdir,clone,clone3,fork,vfork,unlink,unlinkat,rename,renameat,renameat2",
            "-o", str(trace)]


if __name__ == "__main__":
    controls()
    MIGRATED = {name: (ROOT / name).read_bytes() for name in TESTS}
    ORIGINAL = {name: subprocess.check_output(["git", "show", os.environ.get("MEASUREMENT_BASE", "da6a0ccb") + ":" + name]) for name in TESTS}
    NODES = Path("/tmp/2042-nodes.txt").read_text().splitlines()
    results = []
    try:
        for index, label in enumerate(["before", "after"] * 3):
            for name, value in (ORIGINAL if label == "before" else MIGRATED).items():
                (ROOT / name).write_bytes(value)
            with tempfile.TemporaryDirectory(prefix="2042-series-", dir="/dev/shm") as scratch:
                trace = Path(scratch) / "trace"
                # Separate, initially absent root on the ordinary /tmp filesystem.
                base = Path("/tmp") / Path(scratch).name
                assert not base.exists()
                load = os.getloadavg()[0]
                command = trace_command(trace) + [
                    "make", "test-cli-inprocess",
                    "CLI_TEST_NODES=" + " ".join(shlex.quote(n) for n in NODES),
                    "PYTEST_ARGS=--basetemp=" + str(base)]
                started = time.monotonic()
                process = subprocess.run(command, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                                         text=True, capture_output=True)
                elapsed = time.monotonic() - started
                assert process.returncode == 0, process.stdout + process.stderr
                assert "20 passed" in process.stdout, process.stdout
                result = dict(label=label, seconds=elapsed, load1_before=load,
                              load1_after=os.getloadavg()[0], concurrent="worker-02 timing series",
                              **parse_trace(trace, base))
                results.append(result)
                Path("/tmp/2042-alternating.json").write_text(json.dumps(results, indent=2))
                print(result, flush=True)
                # The newly minted base was absent before this exact run.
                import shutil
                for item in base.rglob("*"):
                    if not item.is_symlink():
                        item.chmod(item.stat().st_mode | 0o700)
                shutil.rmtree(base)
    finally:
        for name, value in MIGRATED.items():
            (ROOT / name).write_bytes(value)
```
