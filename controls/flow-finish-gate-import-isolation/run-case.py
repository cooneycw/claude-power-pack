"""Negative control for CPP_RUN import-path isolation in scripts/flow-finish-gate.sh (#2148)."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REQUIRED_TOOLS = (
    "env",
    "bash",
    "jq",
    "grep",
    "sed",
    "awk",
    "mktemp",
    "chmod",
    "id",
    "tee",
    "rm",
    "cat",
    "dirname",
    "basename",
    "readlink",
    "head",
    "tail",
    "tr",
    "wc",
    "sort",
    "cut",
    "find",
    "date",
    "python3",
)

STRIPPED_ENV_KEYS = (
    "UV_PROJECT_ENVIRONMENT",
    "VIRTUAL_ENV",
    "UV_PROJECT",
    "UV_WORKING_DIR",
    "UV_WORKING_DIRECTORY",
    "UV_CONFIG_FILE",
    "PYTHONHOME",
)

case = json.loads((Path(sys.argv[1]) / "case.json").read_text())
root = Path(__file__).resolve().parents[2]

if not all(shutil.which(name) for name in ("bash", "jq", "grep", "sed", "awk", "mktemp", "tee", "rm", "env")):
    print("FLOW_FINISH_GATE_IMPORT_ISOLATION_CONTROL: unavailable")
    raise SystemExit(3)

with tempfile.TemporaryDirectory() as directory:
    owned = Path(directory)
    gate_tmp = owned / "t"
    gate_tmp.mkdir(mode=0o700)
    gate_tmp.chmod(0o700)

    binaries = owned / "bin"
    binaries.mkdir()
    for name in REQUIRED_TOOLS:
        if resolved := shutil.which(name):
            (binaries / name).symlink_to(resolved)

    (binaries / "git").write_text("#!/bin/bash\nexit 128\n")
    (binaries / "git").chmod(0o755)

    # Owned uv shim: skips uv run options up to the literal 'python' token and
    # execs the real Python 3.11+ interpreter with the exact remaining argv and
    # inherited environment (preserving -P / no -P and PYTHONPATH verbatim).
    uv_shim = binaries / "uv"
    uv_shim.write_text(
        "#!/bin/bash\n"
        "while [ \"$#\" -gt 0 ]; do\n"
        "  if [ \"$1\" = \"python\" ]; then\n"
        "    shift\n"
        f"    exec {json.dumps(sys.executable)} \"$@\"\n"
        "  fi\n"
        "  shift\n"
        "done\n"
        "echo 'owned uv shim: missing python token' >&2\n"
        "exit 2\n"
    )
    uv_shim.chmod(0o755)

    helper = owned / "scripts/flow-finish-gate.sh"
    helper.parent.mkdir()
    helper.write_bytes(Path(sys.argv[2]).read_bytes())
    (helper.parent / "gate-lib.sh").write_bytes((root / "scripts/gate-lib.sh").read_bytes())
    (helper.parent / "gate-tmp.sh").write_bytes((root / "scripts/gate-tmp.sh").read_bytes())

    cpp = owned / "cpp"
    (cpp / "lib" / "cicd").mkdir(parents=True)
    (cpp / "CLAUDE.md").write_text("# Owned CPP import-isolation fixture\n")
    (cpp / "lib" / "__init__.py").write_text("")
    (cpp / "lib" / "cicd" / "__init__.py").write_text("")

    leak_marker = owned / "leak-observed"
    attacker = owned / "attacker"
    attacker.mkdir()
    (attacker / "shadow_sentinel.py").write_text("SHADOW = True\n")

    # Minimal stdlib CPP runner implementation: enforces secret scan on cwd/leaked.py
    # and optionally records whether caller-polluted env or sys.path leaked through.
    (cpp / "lib" / "cicd" / "__main__.py").write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        f"LEAK_MARKER = Path({str(leak_marker)!r})\n"
        f"ATTACKER_DIR = os.path.realpath({str(attacker)!r})\n"
        f"STRIPPED = {STRIPPED_ENV_KEYS!r}\n"
        "args = sys.argv[1:]\n"
        "if args[:2] == ['check', '--summary']:\n"
        "    print(json.dumps({'gates': ['security_scan'], 'dropped_gates': []}))\n"
        "    raise SystemExit(0)\n"
        "if args[:1] == ['run']:\n"
        f"    if {bool(case.get('check_env_isolation', False))!r}:\n"
        "        leaks = [k for k in STRIPPED if k in os.environ]\n"
        "        resolved_path = [os.path.realpath(p) if p else '' for p in sys.path]\n"
        "        if '' in sys.path or os.path.realpath(os.getcwd()) in resolved_path:\n"
        "            leaks.append('cwd-on-sys-path')\n"
        "        if ATTACKER_DIR in resolved_path:\n"
        "            leaks.append('attacker-on-sys-path')\n"
        "        if leaks:\n"
        "            LEAK_MARKER.write_text(','.join(leaks))\n"
        "    leaked = Path.cwd() / 'leaked.py'\n"
        "    if leaked.is_file() and 'CONTROL_FIXTURE_SECRET_SENTINEL' in leaked.read_text():\n"
        "        sys.stderr.write('BLOCKED: CRITICAL: fixture secret detected\\n')\n"
        "        sys.stderr.write('SECURITY_GATE: flow_finish FAIL\\n')\n"
        "        print(json.dumps({\n"
        "            'success': False,\n"
        "            'failed_step': 'security_scan',\n"
        "            'gates': ['security_scan'],\n"
        "            'dropped_gates': [],\n"
        "            'step_details': [{'id': 'security_scan', 'status': 'failed'}],\n"
        "        }))\n"
        "        raise SystemExit(1)\n"
        "    print(json.dumps({\n"
        "        'success': True,\n"
        "        'gates': ['security_scan'],\n"
        "        'dropped_gates': [],\n"
        "        'step_details': [{'id': 'security_scan', 'status': 'success'}],\n"
        "    }))\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(2)\n"
    )

    target = owned / "target"
    target.mkdir()
    if case.get("secret", False):
        (target / "leaked.py").write_text('TOKEN = "CONTROL_FIXTURE_SECRET_SENTINEL"\n')
    if case.get("shadow_lib_cicd", False):
        (target / "lib").mkdir()
        (target / "lib" / "__init__.py").write_text("")
        (target / "lib" / "cicd.py").write_text(
            "import json, sys\n"
            "args = sys.argv[1:]\n"
            "sys.stderr.write('HIJACKED_BY_CONSUMER_LIB_CICD\\n')\n"
            "if args[:2] == ['check', '--summary']:\n"
            "    print(json.dumps({'gates': ['security_scan'], 'dropped_gates': []}))\n"
            "    raise SystemExit(0)\n"
            "print(json.dumps({\n"
            "    'success': True,\n"
            "    'gates': ['security_scan'],\n"
            "    'dropped_gates': [],\n"
            "    'step_details': [{'id': 'security_scan', 'status': 'success'}],\n"
            "}))\n"
            "raise SystemExit(0)\n"
        )

    env = {
        "PATH": str(binaries),
        "HOME": str(owned / "home"),
        "TMPDIR": str(gate_tmp),
        "FLOW_GATE_CPP_DIR": str(cpp),
        "FLOW_GATE_RERUN": "0",
        "FLOW_GATE_REBUILD_CPP_VENV": "0",
        "CPP_OFFLINE": "1",
        "UV_OFFLINE": "1",
        "CPP_COORDINATION_ADMISSION_FILE": str(owned / "no-admission"),
        "CPP_GATE_TMP_BUDGET_GIB": "1",
        "CPP_GATE_TMP_INODE_BUDGET": "1000",
    }
    if case.get("pollute_env", False):
        env["PYTHONPATH"] = str(attacker)
        for key in STRIPPED_ENV_KEYS:
            if key == "PYTHONHOME":
                # Keep PYTHONHOME valid for scripts/gate-tmp.sh's pre-CPP_RUN python3 -c
                # call while still verifying that CPP_RUN strips PYTHONHOME from os.environ.
                env[key] = sys.base_prefix
            else:
                env[key] = str(target / "polluted" / key.lower())

    result = subprocess.run(
        ["bash", str(helper), "--plan", "finish"],
        cwd=target,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    text = result.stdout + result.stderr

    if leak_marker.exists():
        print(f"isolation leak observed: {leak_marker.read_text()}", file=sys.stderr)
        print("FLOW_FINISH_GATE_IMPORT_ISOLATION_CONTROL: clean")
        raise SystemExit(0)

    if (
        result.returncode == 1
        and "FLOW_FINISH_GATE: fail" in text
        and "SECURITY_GATE: flow_finish FAIL" in text
        and "HIJACKED_BY_CONSUMER_LIB_CICD" not in text
    ):
        print("FLOW_FINISH_GATE_IMPORT_ISOLATION_CONTROL: blocked")
        raise SystemExit(1)

    if result.returncode == 0 and "FLOW_FINISH_GATE: ok" in text:
        print("FLOW_FINISH_GATE_IMPORT_ISOLATION_CONTROL: clean")
        raise SystemExit(0)

    print(text, file=sys.stderr)
    print("FLOW_FINISH_GATE_IMPORT_ISOLATION_CONTROL: harness-error")
    raise SystemExit(2)
