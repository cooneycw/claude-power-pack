#!/usr/bin/env python3
"""Exercise the shipped wizard consumer in an owned project, including its error branch."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REAL_HELPER = ROOT / "scripts/cpp-install-receipt.py"
REVISION = "a" * 40
AGY_SCENARIOS = {
    "antigravity-incomplete",
    "antigravity-missing-dependency",
    "antigravity-missing-step",
    "antigravity-missing-reference",
}
QWEN_SCENARIOS = {
    "qwen-incomplete",
    "qwen-missing-dependency",
    "qwen-missing-step",
    "qwen-missing-reference",
}
ROUNDTRIP_SCENARIOS = AGY_SCENARIOS | QWEN_SCENARIOS | {"agy-absent"}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _real_plan(requested: list[str]) -> dict:
    proc = subprocess.run(
        [sys.executable, str(REAL_HELPER), "plan", "--capabilities", json.dumps(requested)],
        capture_output=True, text=True, timeout=10,
    )
    _require(proc.returncode == 0, f"real planner failed: {proc.stdout}{proc.stderr}")
    return json.loads(proc.stdout)


CONTRADICTED = "agy-cli recorded FAILED: the writer's probe found the harness"


#: The one helper exempt from the absent GOOD row check: the constructed blind anchor writes
#: no rows. Named exactly, so a production writer that persists `{}` is not exempt (#2111 pass 6).
ROWLESS_ANCHOR = ROOT / "controls/cpp-install-receipt/anchors/always-complete.py"


def _absent_good_rows_ok(path: Path, gate: Path) -> bool:
    if Path(gate).resolve() == ROWLESS_ANCHOR.resolve():
        return True
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        return False
    try:
        rows = {row["step"]: row for row in data["steps"]}
    except (KeyError, TypeError):
        return False
    cli = rows.get("agy-cli", {})
    return (cli.get("outcome") == "absent" and cli.get("probe") == "HARNESS_PROBE: absent agy"
            and all(rows.get(step, {}).get("outcome") == "skipped" for step in ("agy-skills", "agy-global-rules")))


def _absent_rows_ok(path: Path, observations: list[dict]) -> bool:
    """The BAD agy-absent case is attributed to the CLI row itself (#2111
    review): agy-cli persists FAILED with no probe evidence and every other
    step keeps its observed outcome, so an unrelated failure cannot satisfy
    BAD. GOOD is not row-checked here: the constructed blind anchor writes no
    rows and must still agree on GOOD; the absent row and its probe line are
    pinned by tests/test_cpp_install_receipt.py."""
    try:
        rows = {row["step"]: row for row in json.loads(path.read_text())["steps"]}
    except (OSError, ValueError, KeyError, TypeError):
        return False
    cli = rows.get("agy-cli", {})
    return (cli.get("outcome") == "FAILED" and "probe" not in cli
            and all(rows.get(o["step"], {}).get("outcome") == o["outcome"]
                    for o in observations if o["step"] != "agy-cli"))


def run(gate: Path, case: Path) -> int:
    specification = json.loads((case / "case.json").read_text())
    scenario = specification["scenario"]
    repair = specification.get("repair", False)
    capabilities = ["commands"]
    observations = [{"step": "commands", "outcome": "installed"}, {"step": "stash-guard", "outcome": "already"}]
    offered = ["commands", "stash-guard"]
    agy_mutation = None
    fake_agy = None  # agy-absent: None hides agy from PATH; True plants a fake agy (#2111)

    if scenario == "nonzero":
        observations[0]["exit_code"] = 0 if repair else 19
        if not repair:
            _require(observations[0]["outcome"] == "installed" and observations[0]["exit_code"] != 0,
                     "nonzero negative-fixture precondition failed")
    elif scenario == "missing-offered":
        offered.append("project-commands")
        if repair:
            observations.append({"step": "project-commands", "outcome": "already"})
        else:
            _require("project-commands" not in {item["step"] for item in observations},
                     "missing-offered precondition failed")
    elif scenario == "declined":
        offered.append("project-commands")
        observations.append({"step": "project-commands", "outcome": "declined"})
    elif scenario in AGY_SCENARIOS:
        plan = _real_plan(["antigravity"])
        capabilities = plan["requested"]
        offered = list(plan["required_steps"])
        _require({"commands", "stash-guard", "scripts", "permission-profile", "agy-cli", "agy-skills",
                  "agy-global-rules"} <= set(offered), "real antigravity plan missing required steps")
        observations = [
            {"step": "commands", "outcome": "installed", "exit_code": 0},
            {"step": "stash-guard", "outcome": "already", "exit_code": 0},
            {"step": "scripts", "outcome": "installed", "exit_code": 0},
            {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
            {"step": "agy-cli", "outcome": "already", "exit_code": 0},
            {"step": "agy-skills", "outcome": "installed", "exit_code": 0},
            {"step": "agy-global-rules", "outcome": "installed", "exit_code": 0},
        ]
        if scenario == "antigravity-incomplete" and not repair:
            observations = [row for row in observations if row["step"] != "agy-global-rules"]
            _require("agy-global-rules" not in {row["step"] for row in observations},
                     "antigravity-incomplete precondition failed")
        elif scenario != "antigravity-incomplete":
            agy_mutation = scenario
    elif scenario == "agy-absent":
        # absent is supported only when the writer's own probe agrees (#2111):
        # GOOD hides agy from the writer's PATH; BAD claims absent with a fake agy on it.
        plan = _real_plan(["antigravity"])
        capabilities = plan["requested"]
        offered = list(plan["required_steps"])
        _require("agy-cli" in offered, "real antigravity plan must require agy-cli")
        observations = [
            {"step": "commands", "outcome": "installed", "exit_code": 0},
            {"step": "stash-guard", "outcome": "already", "exit_code": 0},
            {"step": "scripts", "outcome": "installed", "exit_code": 0},
            {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
            {"step": "agy-cli", "outcome": "absent"},
            {"step": "agy-skills", "outcome": "skipped"},
            {"step": "agy-global-rules", "outcome": "skipped"},
        ]
        fake_agy = not repair
    elif scenario in QWEN_SCENARIOS:
        plan = _real_plan(["qwen"])
        capabilities = plan["requested"]
        offered = list(plan["required_steps"])
        _require(
            {"commands", "stash-guard", "qwen-cli", "qwen-model", "qwen-skills", "qwen-global-rules"} <= set(offered),
            "real qwen plan missing required steps",
        )
        observations = [
            {"step": "commands", "outcome": "installed", "exit_code": 0},
            {"step": "stash-guard", "outcome": "already", "exit_code": 0},
            {"step": "qwen-cli", "outcome": "already", "exit_code": 0},
            {"step": "qwen-model", "outcome": "already", "exit_code": 0},
            {"step": "qwen-skills", "outcome": "installed", "exit_code": 0},
            {"step": "qwen-global-rules", "outcome": "installed", "exit_code": 0},
        ]
        if scenario == "qwen-incomplete" and not repair:
            observations = [row for row in observations if row["step"] != "qwen-global-rules"]
            _require("qwen-global-rules" not in {row["step"] for row in observations},
                     "qwen-incomplete precondition failed")
        elif scenario != "qwen-incomplete":
            agy_mutation = scenario
    elif scenario not in {"complete", "old-green-write-fails", "summary-unreadable", "absent", "invalid"}:
        raise ValueError("unknown fixture scenario")

    with tempfile.TemporaryDirectory(prefix="cpp-install-control-") as directory, \
            tempfile.TemporaryDirectory(prefix="cpp-install-state-") as scratch:
        project = Path(directory)
        path = project / ".claude/cpp-install.json"
        if scenario == "old-green-write-fails":
            path.parent.mkdir()
            previous = path.with_name("previous.json")
            seed = json.loads((Path(__file__).parent / "good-receipt.json").read_text())
            _require(all(item["outcome"] in {"installed", "already"} for item in seed["steps"]),
                     "seed receipt must be complete")
            previous.write_text(json.dumps(seed))
            if repair:
                path.write_text(previous.read_text())
            else:
                path.symlink_to(previous.name)
                _require(path.is_symlink() and path.read_bytes() == previous.read_bytes(),
                         "negative-fixture precondition: blocked destination exposes a real old green receipt")
        if scenario in {"absent", "invalid"}:
            if scenario == "invalid":
                path.parent.mkdir()
                path.write_text("{")
                _require(path.read_text() == "{", "invalid fixture precondition failed")
            else:
                _require(not path.exists(), "negative-fixture precondition: receipt absent")
            return subprocess.run([
                sys.executable, str(gate), "status", "--project-dir", str(project), "--revision", REVISION,
            ], check=False).returncode

        if shutil.which("bash") is None:
            print("CPP_INSTALL_CONTROL: unavailable - bash missing")
            return 125
        text = (ROOT / ".claude/commands/cpp/init.md").read_text()
        match = re.search(r"# CPP_INSTALL_RECEIPT_WRITE_BEGIN\n(.*?)# CPP_INSTALL_RECEIPT_WRITE_END", text, re.S)
        _require(bool(match and match[1].strip()), "must exercise the actual shipped consumer")
        # Adapt transport only: select the supplied real/anchor helper and a
        # fixed revision, so controls require neither git nor host configuration.
        command_gate = gate
        if scenario == "summary-unreadable":
            command_gate = project / "summary-fault.py"
            command_gate.write_text(
                "import pathlib, subprocess, sys\n"
                f"gate = {str(gate)!r}\n"
                "result = subprocess.run([sys.executable, gate, *sys.argv[1:]])\n"
                f"if sys.argv[1] == 'write' and result.returncode == 0 and not {repair!r}:\n"
                "    receipt = pathlib.Path('.claude/cpp-install.json')\n"
                "    receipt.unlink(missing_ok=True)\n"
                "    if receipt.exists():\n"
                "        raise SystemExit('negative-fixture precondition: summary input absent')\n"
                "raise SystemExit(result.returncode)\n"
            )
        elif agy_mutation is not None:
            command_gate = project / "agy-fault.py"
            command_gate.write_text(
                "import json, pathlib, subprocess, sys\n"
                f"gate = {str(gate)!r}\n"
                f"mutation = {agy_mutation!r}\n"
                "result = subprocess.run([sys.executable, gate, *sys.argv[1:]])\n"
                "if sys.argv[1] == 'write' and result.returncode == 0:\n"
                "    receipt = pathlib.Path('.claude/cpp-install.json')\n"
                "    if receipt.is_file():\n"
                "        data = json.loads(receipt.read_text())\n"
                "        if isinstance(data, dict) and data.get('schema') == 2:\n"
                "            if mutation == 'antigravity-missing-dependency':\n"
                "                if 'commands' not in data['selected']['capabilities']:\n"
                "                    raise SystemExit('precondition: commands dependency absent')\n"
                "                data['selected']['capabilities'].remove('commands')\n"
                "            elif mutation == 'antigravity-missing-step':\n"
                "                if 'agy-global-rules' not in data['offered_steps']:\n"
                "                    raise SystemExit('precondition: agy-global-rules absent')\n"
                "                data['offered_steps'].remove('agy-global-rules')\n"
                "                data['steps'] = [s for s in data['steps'] if s['step'] != 'agy-global-rules']\n"
                "            elif mutation == 'antigravity-missing-reference':\n"
                "                if 'agy-skills' not in data['user_scope']:\n"
                "                    raise SystemExit('precondition: agy-skills reference absent')\n"
                "                for row in data['steps']:\n"
                "                    if row.get('step') == 'agy-skills':\n"
                "                        row['user_scope'] = []\n"
                "                del data['user_scope']['agy-skills']\n"
                "            elif mutation == 'qwen-missing-dependency':\n"
                "                if 'commands' not in data['selected']['capabilities']:\n"
                "                    raise SystemExit('precondition: commands dependency absent')\n"
                "                data['selected']['capabilities'].remove('commands')\n"
                "            elif mutation == 'qwen-missing-step':\n"
                "                if 'qwen-global-rules' not in data['offered_steps']:\n"
                "                    raise SystemExit('precondition: qwen-global-rules absent')\n"
                "                data['offered_steps'].remove('qwen-global-rules')\n"
                "                data['steps'] = [s for s in data['steps'] if s['step'] != 'qwen-global-rules']\n"
                "            elif mutation == 'qwen-missing-reference':\n"
                "                if 'qwen-skills' not in data['user_scope']:\n"
                "                    raise SystemExit('precondition: qwen-skills reference absent')\n"
                "                for row in data['steps']:\n"
                "                    if row.get('step') == 'qwen-skills':\n"
                "                        row['user_scope'] = []\n"
                "                del data['user_scope']['qwen-skills']\n"
                "            receipt.write_text(json.dumps(data))\n"
                "raise SystemExit(result.returncode)\n"
            )
        # Initialize genuine per-run state in a separate tool-like shell; the
        # persistence consumer must load it itself, never inherit functions.
        initial = re.search(r"# CPP_MCP_RUN_INIT_BEGIN\n(.*?)# CPP_MCP_RUN_INIT_END", text, re.S)
        _require(bool(initial and initial[1].strip()), "must use the actual run initializer")
        setup = subprocess.run(["bash", "-c", initial[1]], cwd=project, capture_output=True, text=True,
                               env=dict(os.environ, CPP_DIR=str(ROOT), TMPDIR=scratch), timeout=15)
        _require(setup.returncode == 0, setup.stdout + setup.stderr)
        run_paths = [line.split("=", 1)[1] for line in setup.stdout.splitlines()
                     if line.startswith("CPP_MCP_RUN_DIR=")]
        _require(len(run_paths) == 1, "expected exactly one CPP_MCP_RUN_DIR line")
        script = match[1].replace('"$CPP_DIR/scripts/cpp-install-receipt.py"', '"$CPP_RECEIPT_CONTROL_GATE"')
        script = script.replace('--cpp-dir "$CPP_DIR"', '--revision "$CPP_RECEIPT_CONTROL_REVISION"')
        run_path = os.environ.get("PATH", "")
        if scenario == "agy-absent":
            run_path = os.pathsep.join(d for d in run_path.split(os.pathsep) if d and not (Path(d) / "agy").exists())
            if fake_agy:
                fake_dir = project / "fake-bin"
                fake_dir.mkdir()
                (fake_dir / "agy").write_text("#!/bin/sh\necho 1.5.30\n")
                (fake_dir / "agy").chmod(0o755)
                run_path = f"{fake_dir}{os.pathsep}{run_path}"
            _require((shutil.which("agy", path=run_path) is not None) is bool(fake_agy),
                     "agy-absent precondition: agy presence on the writer's PATH")
        result = subprocess.run(
            ["bash", "-c", script], cwd=project, capture_output=True, text=True, timeout=15,
            env=dict(os.environ, PATH=run_path, CPP_MCP_RUN_DIR=run_paths[0],
                     CPP_RECEIPT_CONTROL_GATE=str(command_gate),
                     CPP_RECEIPT_CONTROL_REVISION=REVISION,
                     CPP_CAPABILITIES_JSON=json.dumps(capabilities), PROFILE_NAME="not-selected",
                     PERMISSION_REPORT="{}",
                     STEP_RESULTS_JSON=json.dumps(observations), OFFERED_STEPS_JSON=json.dumps(offered)),
        )
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        lines = result.stdout.splitlines()
        # A displayed success is the exact bad claim, even if an error was also
        # displayed. Reading the final echo's exit code would hide that defect.
        if "CPP Installation Complete" in lines:
            if scenario in ROUNDTRIP_SCENARIOS and repair:
                # Repaired GOOD must persist a real receipt and pass status verification.
                if not path.is_file():
                    print("CPP Installation Incomplete")
                    return 1
                st = subprocess.run(
                    [sys.executable, str(gate), "status", "--project-dir", str(project),
                     "--revision", REVISION],
                    capture_output=True, text=True, timeout=10,
                )
                if st.returncode != 0 or "CPP_INSTALL_RECEIPT: receipt complete" not in st.stdout:
                    print("CPP Installation Incomplete")
                    return 1
                # A supported ABSENCE, not a fabricated install (#2111 pass 5): whenever the
                # persisted receipt carries rows, agy-cli must be the probe-confirmed absent row
                # and the other AGY steps skipped. Only the named constructed anchor, which writes
                # no rows, is exempt; any other helper must persist the rows.
                if scenario == "agy-absent" and not _absent_good_rows_ok(path, gate):
                    print("CPP Installation Incomplete")
                    return 1
            return 0
        if "CPP Installation Incomplete" in lines:
            if scenario in ROUNDTRIP_SCENARIOS and not repair:
                # BAD round-trip cases must also verify status rejects the persisted receipt;
                # a blind status consumer that claims complete must fail the control.
                if not path.is_file():
                    print("CPP_INSTALL_CONTROL: unknown - roundtrip BAD receipt not persisted")
                    return 2
                st = subprocess.run(
                    [sys.executable, str(gate), "status", "--project-dir", str(project),
                     "--revision", REVISION],
                    capture_output=True, text=True, timeout=10,
                )
                if st.returncode == 0 or "CPP_INSTALL_RECEIPT: receipt complete" in st.stdout:
                    print("CPP Installation Complete")
                    return 0
                expected_diag = (
                    "CPP_INSTALL_RECEIPT: receipt incomplete"
                    if scenario in {"antigravity-incomplete", "qwen-incomplete"}
                    # a contradicted absent claim is recorded FAILED by the writer (#2111)
                    else "CPP_INSTALL_RECEIPT: receipt says failed" if scenario == "agy-absent"
                    else "CPP_INSTALL_RECEIPT: unreadable or invalid receipt"
                )
                if st.returncode != 1 or expected_diag not in st.stdout:
                    print(f"CPP_INSTALL_CONTROL: unknown - unexpected status output (exit {st.returncode})")
                    return 2
                if scenario == "agy-absent" and not _absent_rows_ok(path, observations):
                    print("CPP_INSTALL_CONTROL: unknown - failure not attributed to the agy-cli absent claim")
                    return 2
                # A contradicted claim, not a broken probe (#2111 pass 4): the writer must say its
                # own probe FOUND the harness. "could not check it" is not this BAD case.
                if scenario == "agy-absent" and CONTRADICTED not in result.stdout:
                    print("CPP_INSTALL_CONTROL: unknown - the writer's probe did not find agy (unavailable probe?)")
                    return 2
            return 1
        print("CPP_INSTALL_CONTROL: unknown - no final summary")
        return 2


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()))
