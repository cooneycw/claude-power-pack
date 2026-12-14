"""Exercise the shipped section, round-trip, and receipt boundaries with fixed metadata."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

REVISION = "a" * 40


def run(gate, case):
    spec = json.loads((case / "case.json").read_text())
    selection = json.dumps(spec["requested"])
    with tempfile.TemporaryDirectory(prefix="cpp-capability-control-") as directory:
        mode = spec["mode"]
        if mode == "section":
            command = ["section", "--capabilities", selection, "--section", spec["section"]]
            payload = None
        elif mode == "roundtrip":
            planned = subprocess.run(
                [sys.executable, str(gate), "plan", "--capabilities", selection],
                capture_output=True, text=True, timeout=10,
            )
            if planned.returncode != 0:
                print("CPP_CAPABILITY_CONTROL: refused")
                return 1
            plan = json.loads(planned.stdout)
            required = plan.get("required_steps")
            if not isinstance(required, list) or not required:
                print("CPP_CAPABILITY_CONTROL: unavailable")
                return 125
            rows = [{"step": step, "outcome": "installed", "exit_code": 0} for step in required]
            wrote = subprocess.run(
                [sys.executable, str(gate), "write", "--capabilities", selection,
                 "--profile", "not-selected", "--project-dir", directory, "--revision", REVISION,
                 "--offered-steps", json.dumps(required)],
                input=json.dumps(rows), capture_output=True, text=True, timeout=10,
            )
            if wrote.returncode != 0:
                print("CPP_CAPABILITY_CONTROL: refused")
                return 1
            checked = subprocess.run(
                [sys.executable, str(gate), "status", "--project-dir", directory, "--revision", REVISION],
                capture_output=True, text=True, timeout=10,
            )
            if checked.returncode == 0 and "CPP_INSTALL_RECEIPT: receipt complete" in checked.stdout:
                print("CPP_CAPABILITY_CONTROL: allowed")
                return 0
            print("CPP_CAPABILITY_CONTROL: refused")
            return 1
        else:
            offered = spec.get("offered_steps", ["host-ci"])
            rows = spec.get("payload", [{"step": "host-ci", "outcome": "written", "exit_code": 0}])
            command = ["write", "--capabilities", selection, "--profile", "not-selected",
                       "--project-dir", directory, "--revision", REVISION,
                       "--offered-steps", json.dumps(offered)]
            payload = json.dumps(rows)
        result = subprocess.run([sys.executable, str(gate), *command], input=payload,
                                capture_output=True, text=True, timeout=10)
        if result.returncode in {1, 3}:
            print("CPP_CAPABILITY_CONTROL: refused")
            return 1
        if result.returncode == 0:
            print("CPP_CAPABILITY_CONTROL: allowed")
            return 0
        print("CPP_CAPABILITY_CONTROL: unavailable")
        return 125


if __name__ == "__main__":
    raise SystemExit(run(Path(sys.argv[1]), Path(sys.argv[2])))
