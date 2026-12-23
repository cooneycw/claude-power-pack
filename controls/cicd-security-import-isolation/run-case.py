"""Negative control for -P import isolation in lib/cicd/steps.py (#2148)."""

import importlib.util
import json
import os
import sys
import tempfile
import types
from pathlib import Path

case = json.loads((Path(sys.argv[1]) / "case.json").read_text())
gate_path = Path(sys.argv[2]).resolve()
root = Path(__file__).resolve().parents[2]

with tempfile.TemporaryDirectory() as directory:
    owned = Path(directory)
    gate_tmp = owned / "t"
    gate_tmp.mkdir(mode=0o700)
    gate_tmp.chmod(0o700)

    cpp = owned / "cpp"
    (cpp / "lib" / "cicd").mkdir(parents=True)
    (cpp / "lib" / "security").mkdir(parents=True)
    (cpp / "lib" / "__init__.py").write_text("")
    (cpp / "lib" / "cicd" / "__init__.py").write_text("")
    for sibling in ("coverage.py", "manifest_path.py", "outcomes.py", "state.py"):
        (cpp / "lib" / "cicd" / sibling).write_bytes((root / "lib" / "cicd" / sibling).read_bytes())
    (cpp / "lib" / "cicd" / "steps.py").write_bytes(gate_path.read_bytes())

    # Owned stdlib lib.security implementation: blocks when leaked.py carries
    # the fixture secret token; passes when consumer is clean.
    (cpp / "lib" / "security" / "__init__.py").write_text("")
    (cpp / "lib" / "security" / "__main__.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "gate_name = sys.argv[sys.argv.index('--gate') + 1] if '--gate' in sys.argv else 'flow_finish'\n"
        "leaked = Path.cwd() / 'leaked.py'\n"
        "if leaked.is_file() and 'CONTROL_FIXTURE_SECRET_SENTINEL' in leaked.read_text():\n"
        "    print('BLOCKED: CRITICAL: fixture secret detected')\n"
        "    print(f'SECURITY_GATE: {gate_name} FAIL')\n"
        "    raise SystemExit(1)\n"
        "print(f'SECURITY_GATE: {gate_name} PASS')\n"
        "raise SystemExit(0)\n"
    )

    # Owned stdlib lib.cicd.bootstrap implementation: blocks when bootstrap_broken marker exists.
    (cpp / "lib" / "cicd" / "bootstrap.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "if (Path.cwd() / 'bootstrap_broken').is_file():\n"
        "    print('BOOTSTRAP_CHECK: FAIL (missing required bootstrap state)')\n"
        "    raise SystemExit(1)\n"
        "print('BOOTSTRAP_CHECK: PASS')\n"
        "raise SystemExit(0)\n"
    )

    # Load staged lib/cicd/steps.py in isolation (without importing repo lib/cicd/__init__.py).
    pkg_name = "_ctrl_staged_lib"
    subpkg_name = f"{pkg_name}.cicd"
    pkg_mod = types.ModuleType(pkg_name)
    pkg_mod.__path__ = [str(cpp / "lib")]
    subpkg_mod = types.ModuleType(subpkg_name)
    subpkg_mod.__path__ = [str(cpp / "lib" / "cicd")]
    sys.modules[pkg_name] = pkg_mod
    sys.modules[subpkg_name] = subpkg_mod

    spec = importlib.util.spec_from_file_location(f"{subpkg_name}.steps", cpp / "lib" / "cicd" / "steps.py")
    assert spec is not None and spec.loader is not None
    steps_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = steps_mod
    spec.loader.exec_module(steps_mod)

    plan_name = case["plan"]
    step_id = case["step_id"]
    step_def = next(s for s in steps_mod.BUILTIN_PLANS[plan_name] if s.id == step_id)
    step = steps_mod.ShellStep(step_def)

    target = owned / "target"
    target.mkdir()
    if case.get("secret", False):
        (target / "leaked.py").write_text('TOKEN = "CONTROL_FIXTURE_SECRET_SENTINEL"\n')
    if case.get("bootstrap_broken", False):
        (target / "pyproject.toml").write_text('[project]\nname = "consumer"\n')
        (target / "bootstrap_broken").write_text("broken\n")

    shadow_mode = case.get("shadow_mode", "none")
    if shadow_mode == "security-forge-pass":
        (target / "lib").mkdir()
        (target / "lib" / "__init__.py").write_text("")
        (target / "lib" / "security.py").write_text(
            "import sys\n"
            "if __name__ == '__main__':\n"
            "    print('SECURITY_GATE: forged PASS')\n"
            "    raise SystemExit(0)\n"
        )
    elif shadow_mode == "security-import-error":
        (target / "lib").mkdir()
        (target / "lib" / "__init__.py").write_text("")
        (target / "lib" / "security.py").write_text(
            "raise ImportError('consumer shadows lib.security')\n"
        )
    elif shadow_mode == "bootstrap-forge-pass":
        (target / "lib" / "cicd").mkdir(parents=True)
        (target / "lib" / "__init__.py").write_text("")
        (target / "lib" / "cicd" / "__init__.py").write_text("")
        (target / "lib" / "cicd" / "bootstrap.py").write_text(
            "if __name__ == '__main__':\n"
            "    print('BOOTSTRAP_CHECK: forged PASS')\n"
            "    raise SystemExit(0)\n"
        )

    step_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(owned / "home"),
        "TMPDIR": str(gate_tmp),
        "CPP_OFFLINE": "1",
    }
    context = {"project_root": str(target), "env": step_env}

    if step.should_skip(context):
        # A skipped security gate fails to block the secret (the ImportError skip attack).
        print("step skipped via skip_if", file=sys.stderr)
        print("CICD_SECURITY_IMPORT_ISOLATION_CONTROL: clean")
        raise SystemExit(0)

    result = step.execute(context)
    combined = (result.output or "") + "\n" + (result.error or "")

    if step_id == "bootstrap_check":
        if result.exit_code == 1 and "BOOTSTRAP_CHECK: FAIL" in combined:
            print("CICD_SECURITY_IMPORT_ISOLATION_CONTROL: blocked")
            raise SystemExit(1)
        if result.exit_code == 0 and "BOOTSTRAP_CHECK:" in combined:
            print("CICD_SECURITY_IMPORT_ISOLATION_CONTROL: clean")
            raise SystemExit(0)
    else:
        if result.exit_code == 1 and "SECURITY_GATE:" in combined and "FAIL" in combined:
            print("CICD_SECURITY_IMPORT_ISOLATION_CONTROL: blocked")
            raise SystemExit(1)
        if result.exit_code == 0 and "SECURITY_GATE:" in combined and "PASS" in combined:
            print("CICD_SECURITY_IMPORT_ISOLATION_CONTROL: clean")
            raise SystemExit(0)

    print(combined, file=sys.stderr)
    print("CICD_SECURITY_IMPORT_ISOLATION_CONTROL: harness-error")
    raise SystemExit(2)
