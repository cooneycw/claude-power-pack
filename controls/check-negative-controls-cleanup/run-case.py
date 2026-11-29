"""Run a committed cleanup scenario through the real harness entry point."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    gate, case = map(Path, sys.argv[1:])
    wrapper = next(case.glob("wrapper.*"))
    with tempfile.TemporaryDirectory(prefix="cleanup-control-") as owned:
        root = Path(owned)
        (root / "scripts").mkdir()
        toy = root / "scripts" / wrapper.name
        shutil.copyfile(wrapper, toy)
        toy.write_text("#: NEGATIVE-CONTROL: controls/toy\n" + toy.read_text())
        control = root / "controls/toy"
        for name in ("bad", "good"):
            (control / "cases" / name).mkdir(parents=True)
        (control / "cases/bad/BAD").touch()
        (control / "anchors").mkdir()
        anchor = control / "anchors/blind.py"
        anchor.write_text("print('TOY: clean')\n")
        spec = {
            "gate": str(toy.relative_to(root)),
            "invocation": ["sh" if wrapper.suffix == ".sh" else sys.executable,
                           "{gate}", "--root", "{case}"],
            "good_exit": 0, "good_signal": "^TOY: clean$", "detect_signal": "^TOY: finding$",
            "cases": [{"name": name, "input": "cases/" + name, "expect": verdict}
                      for name, verdict in (("bad", "BAD"), ("good", "GOOD"))],
            "anchors": [{"kind": "constructed", "path": "anchors/blind.py",
                         "sha256": hashlib.sha256(anchor.read_bytes()).hexdigest(),
                         "why": "Always claims clean and misses the finding."}],
        }
        # The invocation interpreter is shared by the toy and its blind artifact.
        if wrapper.suffix == ".sh":
            anchor.write_text("echo 'TOY: clean'\n")
            spec["anchors"][0]["sha256"] = hashlib.sha256(anchor.read_bytes()).hexdigest()
        (control / "control.json").write_text(json.dumps(spec))
        result = subprocess.run([sys.executable, str(gate), "--root", str(root),
                                 "--control", "controls/toy", "--strict"],
                                env=dict(os.environ, TMPDIR=owned), capture_output=True, text=True,
                                timeout=30)
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
