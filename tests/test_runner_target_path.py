"""Design-stage #1801 regressions, using the real CPP_RUN array and runner.

This executes only one owned custom plan. It does not run a finish gate.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/runner_target_path"
pytestmark = pytest.mark.skipif(
    shutil.which("uv") is None or shutil.which("bash") is None
    or shutil.which("sh") is None or shutil.which("python3") is None,
    reason="needs uv, bash, sh and Python for the owned real-runner fixture",
)


def target_base_python() -> str:
    # Resolve on the caller's policy, excluding every CPP venv directory and
    # alias so the fixture cannot borrow its own runner's interpreter.
    cpp_venv = (ROOT / ".venv").resolve()
    caller_path = os.pathsep.join(
        entry for entry in os.environ["PATH"].split(os.pathsep)
        if not Path(entry).resolve().is_relative_to(cpp_venv))
    interpreter = shutil.which("python3", path=caller_path)
    assert interpreter, "precondition: caller PATH needs a Python outside CPP's venv"
    assert not Path(interpreter).resolve().is_relative_to(cpp_venv), (
        "precondition: target interpreter must be outside CPP's venv")
    return interpreter


def _observer_cpp_dir(work: Path) -> Path:
    """Owned CPP_DIR view carrying sitecustomize.py so CPP_RUN's pinned
    PYTHONPATH=$CPP_DIR observes the real runner without weakening isolation."""
    cpp_dir = work / "cpp-observer"
    cpp_dir.mkdir(parents=True, exist_ok=True)
    for name in ("pyproject.toml", "uv.lock", ".venv", "lib", "CLAUDE.md"):
        link = cpp_dir / name
        if not link.exists() and not link.is_symlink():
            link.symlink_to(ROOT / name)
    shutil.copy2(FIXTURE / "sitecustomize.py", cpp_dir / "sitecustomize.py")
    return cpp_dir


def run_probe(work: Path, target_uv_environment: bool, inherited_path_record: bool = False,
              make_query: bool = False) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    target = work / "target"
    target.mkdir()
    target_venv = target / ".target-venv"
    target_python = target_base_python()
    subprocess.run(["uv", "venv", "--python", target_python, "--no-python-downloads", str(target_venv)],
                   check=True, capture_output=True, text=True, timeout=30)
    target_path = f"{target_venv / 'bin'}:/usr/local/bin:/usr/bin:/bin"
    if shutil.which("uv", path=target_path) is None:
        # uv installed only in ~/.local/bin (its installer's default) is not on
        # the fixed PATH, and the wrapper's `env ... uv` then fails before any
        # probe runs (issue #1825). Append its directory LAST, so the target
        # venv and system directories still win for python3 and every other tool.
        uv_exe = shutil.which("uv")
        assert uv_exe, "precondition: the module skip guard found uv"
        target_path += os.pathsep + str(Path(uv_exe).parent)
    assert shutil.which("uv", path=target_path), "precondition: the wrapper's uv resolves on the target PATH"
    assert shutil.which("python3", path=target_path) == str(target_venv / "bin/python3")
    assert str(target_venv / "bin") != str(ROOT / ".venv/bin")
    shutil.copy2(FIXTURE / "probe.sh", target / "probe.sh")
    (target / ".claude").mkdir()
    (target / ".claude/cicd_tasks.yml").write_text(
        'version: "1"\nsteps:\n  path_probe:\n    command: sh probe.sh\n'
        '    timeout: 30\n    skip_if: "command -v python3 > skip-command-v.txt; false"\n'
        'plans:\n  path_probe:\n    steps: [path_probe]\n')
    if make_query:
        import shlex

        real_make = shutil.which("make")
        assert real_make
        (target_venv / "bin/make").write_text(
            '#!/bin/sh\nprintf \'%s\\n\' "$PATH" >> "$CPP_PATH_PROBE_MAKE_RECORD"\n'
            f'exec {shlex.quote(real_make)} "$@"\n')
        (target_venv / "bin/make").chmod(0o755)
        (target / "Makefile").write_text(".PHONY: verify lint\nverify: lint\nlint:\n\tsh probe.sh\n")
        (target / ".claude/cicd_tasks.yml").write_text(
            'version: "1"\nsteps:\n  lint:\n    command: make lint\n'
            '  verify:\n    command: make verify\nplans:\n  path_probe:\n    steps: [lint, verify]\n')
    # Extract the shipped assignment verbatim, rather than duplicate its argv.
    source = (ROOT / "scripts/flow-finish-gate.sh").read_text()
    wrapper = "CPP_RUN=(" + source.split("CPP_RUN=(", 1)[1].split("\n\n", 1)[0]
    assert wrapper.endswith("python -P -m lib.cicd)"), "the wrapper extraction must be complete"
    (work / "wrapper.txt").write_text(wrapper + "\n")
    cpp_dir = _observer_cpp_dir(work)
    env = os.environ.copy()
    for key in ("UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "PYTHONHOME", "UV_PYTHON",
                "CPP_RUNNER_TARGET_PATH", "CPP_RUNNER_TARGET_PATH_PRESENT"):
        env.pop(key, None)
    env.update(PATH=target_path, CPP_DIR=str(cpp_dir),
               CPP_OFFLINE="1", UV_OFFLINE="1",
               CPP_PATH_PROBE_RUNNER_RECORD=str(work / "runner-environment.json"),
               CPP_PATH_PROBE_MAKE_RECORD=str(work / "make-paths.txt"))
    if inherited_path_record:
        env["CPP_RUNNER_TARGET_PATH"] = "/foreign/inherited-record"
        env["CPP_RUNNER_TARGET_PATH_PRESENT"] = "invalid"
    if target_uv_environment:
        env["UV_PROJECT_ENVIRONMENT"] = str(target_venv)
    caller = {key: env.get(key) for key in ("PATH", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")}
    done = subprocess.run(["bash", "-c", wrapper + '\n"${CPP_RUN[@]}" run --plan path_probe'],
                          cwd=target, env=env, capture_output=True, text=True, timeout=60, check=False)
    (work / "stdout.log").write_text(done.stdout)
    (work / "stderr.log").write_text(done.stderr)
    assert done.returncode == 0, done.stdout + done.stderr
    observed = {"caller": caller,
                "runner": json.loads((work / "runner-environment.json").read_text()),
                "step": json.loads((target / "step-environment.json").read_text()),
                "command_v": (target / "step-command-v.txt").read_text().strip(),
                "version_output": (target / "step-version.txt").read_text().strip(),
                "target_python": str(target_venv / "bin/python3"),
                "source": str(ROOT / "scripts/flow-finish-gate.sh"),
                "runner_source": str(ROOT / "lib/cicd/runner.py")}
    if make_query:
        observed["make_paths"] = (work / "make-paths.txt").read_text().splitlines()
        observed["result"] = json.loads(done.stdout)
    else:
        observed["skip_command_v"] = (target / "skip-command-v.txt").read_text().strip()
    (work / "observation.json").write_text(json.dumps(observed, indent=2) + "\n")
    return observed


@pytest.mark.parametrize("target_uv_environment", [False, True])
def test_bare_python_uses_the_target_callers_interpreter(tmp_path: Path, target_uv_environment: bool) -> None:
    observed = run_probe(tmp_path, target_uv_environment)
    assert observed["step"]["VIRTUAL_ENV"] is None
    expected_uv = observed["caller"]["UV_PROJECT_ENVIRONMENT"]
    assert observed["step"]["UV_PROJECT_ENVIRONMENT"] == expected_uv
    assert observed["command_v"] == observed["target_python"], observed
    assert observed["step"]["PATH"] == observed["caller"]["PATH"], observed


@pytest.mark.parametrize("target_uv_environment", [False, True])
def test_the_runners_own_interpreter_stays_in_cpp(tmp_path: Path, target_uv_environment: bool) -> None:
    observed = run_probe(tmp_path, target_uv_environment)
    assert Path(observed["runner"]["executable"]).parent.resolve() == (ROOT / ".venv/bin").resolve()
    assert Path(observed["runner"]["prefix"]).resolve() == (ROOT / ".venv").resolve()
    assert observed["runner"]["version"].startswith("3.11.")
    assert Path(observed["runner"]["VIRTUAL_ENV"]).resolve() == (ROOT / ".venv").resolve()


# Security migration observations use the proposed restored target PATH
# directly in an owned ShellStep context. The production wrapper is unchanged.
def security_probe(work: Path, with_yaml: bool, builtin: str | None = None,
                   refuse_target_import: bool = False, source: str = "builtin") -> dict:
    import shlex

    import yaml

    from lib.cicd.state import StepStatus
    from lib.cicd.steps import BUILTIN_PLANS, ShellStep, StepDef

    work.mkdir(parents=True, exist_ok=True)
    target = work / "target"
    target.mkdir()
    target_venv = target / ".target-venv"
    target_python = target_base_python()
    subprocess.run(["uv", "venv", "--python", target_python, "--no-python-downloads", str(target_venv)],
                   check=True, capture_output=True, text=True, timeout=30)
    site = subprocess.check_output([str(target_venv / "bin/python3"), "-c",
                                    "import sysconfig;print(sysconfig.get_path('purelib'))"], text=True).strip()
    if with_yaml:
        # The actual installed PyYAML's Python implementation, not a fake module.
        # Binary extensions for CPP's different Python are deliberately excluded.
        shutil.copytree(Path(yaml.__file__).parent, Path(site) / "yaml",
                        ignore=shutil.ignore_patterns("*.so", "__pycache__"))
    yaml_probe = subprocess.run([str(target_venv / "bin/python3"), "-c", "import yaml;print(yaml.__version__)"],
                                text=True, capture_output=True, check=False)
    assert (yaml_probe.returncode == 0) is with_yaml, "precondition: actual target PyYAML population"
    (target / ".claude").mkdir()
    (target / ".claude/security.yml").write_text("{}\n")
    (target / ".gitignore").write_text(".env\n.env.*\n*.pem\n*.key\nsecrets.*\n*.p12\n.claude/security.yml\n")
    (target / "owned.py").write_text("answer = 42\n")
    env = os.environ.copy()
    env.update(PATH=f"{target_venv / 'bin'}:/usr/local/bin:/usr/bin:/bin",
               CPP_RUNNER_PYTHON=str(ROOT / ".venv/bin/python3"))
    for key in ("PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME"):
        env.pop(key, None)
    assert shutil.which("python3", path=env["PATH"]) == str(target_venv / "bin/python3")
    if refuse_target_import:
        # Force the separate skip-guard population explicitly. Missing PyYAML
        # alone is NOT enough: lib.security loads that dependency lazily.
        target_command = target_venv / "bin/python3"
        target_command.unlink()
        target_command.write_text(
            '#!/bin/sh\n'
            'if { [ "${1-}" = -c ] && [ "${2-}" = "import lib.security" ]; } || '
            '{ [ "${1-}" = -P ] && [ "${2-}" = -c ] && [ "${3-}" = "import lib.security" ]; }; then exit 1; fi\n'
            f'exec {shlex.quote(str(target_venv / "bin/python"))} "$@"\n')
        target_command.chmod(0o755)
        refused = subprocess.run([str(target_command), "-P", "-c", "import lib.security"],
                                 env={**env, "PYTHONPATH": str(ROOT)}, check=False)
        assert refused.returncode == 1, "precondition: target import probe really refuses"
    if builtin:
        if source == "builtin":
            plan = "finish" if builtin == "security_scan" else "deploy"
            definition = next(step for step in BUILTIN_PLANS[plan] if step.id == builtin)
        else:
            from lib.cicd.manifest import generate_manifest, load_manifest, step_model_to_step_def

            manifest = generate_manifest(target) if source == "generated" else load_manifest(ROOT)
            assert manifest is not None
            definition = step_model_to_step_def(builtin, manifest.steps[builtin])
            # CPP's own manifest normally imports via its checkout cwd; keep
            # the scan population owned and tiny while resolving that real module.
            env["PYTHONPATH"] = str(ROOT)
    else:
        definition = StepDef(id="handwritten_security", command=(
            f"PYTHONPATH={shlex.quote(str(ROOT))} python3 -m lib.security gate flow_finish"))
    step = ShellStep(definition)
    context = {"project_root": str(target), "env": env}
    skipped = step.should_skip(context)
    result = None if skipped else step.execute(context)
    observed = {"with_yaml": with_yaml, "yaml_version": yaml_probe.stdout.strip(),
                "builtin": builtin, "refuse_target_import": refuse_target_import, "skipped": skipped,
                "success": result is not None and result.status == StepStatus.SUCCESS,
                "exit_code": None if result is None else result.exit_code,
                "output": "" if result is None else result.output,
                "error": "" if result is None else result.error,
                "command": definition.command, "skip_if": definition.skip_if}
    (work / "observation.json").write_text(json.dumps(observed, indent=2) + "\n")
    return observed


@pytest.mark.parametrize("builtin", ["security_scan", "deploy_security_scan"])
@pytest.mark.parametrize("refuse_target_import", [False, True])
def test_cpp_security_runs_without_borrowing_target_pyyaml(
    tmp_path: Path, builtin: str, refuse_target_import: bool,
) -> None:
    observed = security_probe(tmp_path, with_yaml=False, builtin=builtin,
                              refuse_target_import=refuse_target_import)
    assert not observed["skipped"], observed
    assert observed["success"], observed
    assert "SECURITY_GATE:" in observed["output"] and " PASS " in observed["output"]


@pytest.mark.parametrize("with_yaml", [False, True])
def test_handwritten_security_on_target_path_names_missing_yaml_honestly(tmp_path: Path, with_yaml: bool) -> None:
    observed = security_probe(tmp_path, with_yaml=with_yaml)
    assert not observed["skipped"]
    assert observed["exit_code"] == (0 if with_yaml else 2), observed
    if with_yaml:
        assert "SECURITY_GATE: flow_finish PASS " in observed["output"]
    else:
        assert "SECURITY_GATE: flow_finish UNKNOWN" in observed["output"]
        assert "PyYAML is not importable" in observed["output"]


@pytest.mark.parametrize("builtin", ["security_scan", "deploy_security_scan"])
def test_owned_security_population_passes_when_target_yaml_is_installed(tmp_path: Path, builtin: str) -> None:
    observed = security_probe(tmp_path, with_yaml=True, builtin=builtin)
    assert not observed["skipped"] and observed["success"], observed
    assert " PASS " in observed["output"]


def test_wrapper_overwrites_inherited_path_metadata(tmp_path: Path) -> None:
    observed = run_probe(tmp_path, False, inherited_path_record=True)
    assert observed["command_v"] == observed["target_python"]
    assert observed["step"]["PATH"] == observed["caller"]["PATH"]


@pytest.mark.parametrize("builtin", ["security_scan", "deploy_security_scan"])
def test_command_only_security_mutant_is_still_rejected_by_acceptance(
    tmp_path: Path, monkeypatch, builtin: str,
) -> None:
    from dataclasses import replace

    from lib.cicd.steps import BUILTIN_PLANS

    plan = "finish" if builtin == "security_scan" else "deploy"
    original = next(step for step in BUILTIN_PLANS[plan] if step.id == builtin)
    assert original.skip_if
    mutant = replace(original, skip_if=original.skip_if.replace('"$CPP_RUNNER_PYTHON"', "python3"))
    modified = [mutant if step.id == builtin else step for step in BUILTIN_PLANS[plan]]
    monkeypatch.setitem(BUILTIN_PLANS, plan, modified)
    observed = security_probe(tmp_path, False, builtin, refuse_target_import=True)
    assert observed["skipped"] and not observed["success"], observed


@pytest.mark.skipif(shutil.which("make") is None, reason="queries and executes owned real Makefile")
def test_make_queries_and_the_target_step_share_restored_path(tmp_path: Path) -> None:
    observed = run_probe(tmp_path, False, make_query=True)
    assert len(observed["make_paths"]) >= 2, "the real query and actual recipe must both run"
    assert set(observed["make_paths"]) == {observed["caller"]["PATH"]}
    assert observed["command_v"] == observed["target_python"]
    assert observed["result"]["subsumed_gates"] == {"lint": "verify"}, observed["result"]


def test_skip_probe_uses_the_same_target_interpreter_as_the_command(tmp_path: Path) -> None:
    observed = run_probe(tmp_path, False)
    assert observed["skip_command_v"] == observed["command_v"] == observed["target_python"]


@pytest.mark.parametrize("source", ["generated", "cpp-manifest"])
@pytest.mark.parametrize("builtin", ["security_scan", "deploy_security_scan"])
def test_emitted_cpp_security_commands_and_guards_use_cpp_runtime(
    tmp_path: Path, source: str, builtin: str,
) -> None:
    observed = security_probe(tmp_path, False, builtin, refuse_target_import=True, source=source)
    assert not observed["skipped"] and observed["success"], observed
    assert " PASS " in observed["output"]


# Missing/empty PATH can prevent finding env/uv before Python starts. The
# resolved-executable variant freezes only those two known launch binaries;
# the exact extracted array and PATH record still run through actual uv.
def run_empty_path_probe(work: Path, state: str, resolve_launchers: bool) -> dict:
    work.mkdir(parents=True)
    target = work / "target"
    (target / ".claude").mkdir(parents=True)
    (target / ".claude/cicd_tasks.yml").write_text(
        'version: "1"\nsteps:\n  owned:\n    command: >-\n'
        '      printf \'%s\' "${PATH+x}:${PATH-}" > step-path;\n'
        '      command -v python3 > step-python || :;\n'
        '      echo dispatched > dispatched\n'
        'plans:\n  owned:\n    steps: [owned]\n')
    env_exe = shutil.which("env")
    uv_exe = shutil.which("uv")
    bash_exe = shutil.which("bash")
    assert env_exe and uv_exe and bash_exe
    source = (ROOT / "scripts/flow-finish-gate.sh").read_text()
    wrapper = "CPP_RUN=(" + source.split("CPP_RUN=(", 1)[1].split("\n\n", 1)[0]
    cpp_dir = _observer_cpp_dir(work)
    env = os.environ.copy()
    for key in ("PATH", "VIRTUAL_ENV", "PYTHONHOME", "UV_PROJECT_ENVIRONMENT", "UV_PYTHON"):
        env.pop(key, None)
    if state == "empty":
        env["PATH"] = ""
    assert env.get("PATH") in (None, ""), "precondition: no caller search directories"
    assert shutil.which("env", path=str(target)) is None, "empty PATH searches owned cwd, which has no env"
    env.update(CPP_DIR=str(cpp_dir), UV_OFFLINE="1", CPP_OFFLINE="1",
               ENV_EXE=env_exe, UV_EXE=uv_exe,
               CPP_PATH_PROBE_RUNNER_RECORD=str(work / "runtime.json"))
    prefix = "unset PATH\n" if state == "unset" else ""
    fix_lookup = '' if not resolve_launchers else (
        '\nCPP_RUN[0]="$ENV_EXE"\n'
        'for _i in "${!CPP_RUN[@]}"; do\n'
        '  if [[ "${CPP_RUN[_i]}" == uv ]]; then CPP_RUN[_i]="$UV_EXE"; fi\n'
        'done\n')
    done = subprocess.run([bash_exe, "-c", prefix + wrapper + fix_lookup + '\n"${CPP_RUN[@]}" run --plan owned'],
                          cwd=target, env=env, text=True, capture_output=True, timeout=60, check=False)
    observation = {"state": state, "resolved_launchers": resolve_launchers, "exit_code": done.returncode,
                   "dispatched": (target / "dispatched").exists(), "stderr": done.stderr,
                   "cpp_venv_bin": str(cpp_dir / ".venv/bin"),
                   "step_path": (target / "step-path").read_text() if (target / "step-path").exists() else None,
                   "step_python": (target / "step-python").read_text() if (target / "step-python").exists() else None,
                   "runtime": json.loads((work / "runtime.json").read_text())
                   if (work / "runtime.json").exists() else None}
    (work / "observation.json").write_text(json.dumps(observation, indent=2) + "\n")
    return observation


@pytest.mark.parametrize("state", ["unset", "empty"])
def test_actual_uv_missing_or_empty_path_never_borrows_cpp_for_target(tmp_path: Path, state: str) -> None:
    observed = run_empty_path_probe(tmp_path / "resolved", state, True)
    assert observed["runtime"] is not None, "the real uv child must have started"
    expected_bin = observed["cpp_venv_bin"]
    if state == "unset":
        assert observed["runtime"]["PATH"] == expected_bin
        assert observed["exit_code"] == 1 and not observed["dispatched"]
        assert "PATH policy is unverified" in observed["stderr"]
    else:
        assert observed["runtime"]["PATH"] == expected_bin + os.pathsep
        assert observed["exit_code"] == 0 and observed["dispatched"]
        assert observed["step_path"] == "x:" and observed["step_python"] == ""


@pytest.mark.parametrize("state", ["unset", "empty"])
def test_unresolved_empty_path_launcher_never_silently_dispatches(tmp_path: Path, state: str) -> None:
    observed = run_empty_path_probe(tmp_path / "unresolved", state, False)
    assert observed["exit_code"] != 0 and not observed["dispatched"]
    if observed["runtime"] is not None:
        assert "PATH policy is unverified" in observed["stderr"]


@pytest.mark.parametrize("probe", [run_probe, security_probe])
def test_target_fixture_finds_python_on_callers_path(tmp_path: Path, monkeypatch, probe) -> None:
    # CI has python3 outside /usr/bin. Model that layout with a fixture-owned
    # caller directory, while retaining real tools for the owned runner probe.
    caller_bin = tmp_path / "caller/bin"
    caller_bin.mkdir(parents=True)
    (caller_bin / "python3").symlink_to(sys._base_executable)
    monkeypatch.setenv("PATH", f"{ROOT / '.venv/bin'}:{caller_bin}:{os.environ['PATH']}")
    real_which = shutil.which

    def ci_which(command, mode=os.F_OK | os.X_OK, path=None):
        if command == "python3" and path is not None and ".target-venv" not in path:
            # No system python3 exists outside the constructed caller dir.
            directories = [entry for entry in path.split(os.pathsep) if entry == str(caller_bin)
                           or Path(entry).resolve().is_relative_to((ROOT / ".venv").resolve())]
            return real_which(command, mode=mode, path=os.pathsep.join(directories))
        return real_which(command, mode=mode, path=path)

    monkeypatch.setattr(shutil, "which", ci_which)
    assert shutil.which("python3", path="/usr/bin:/bin") is None
    assert shutil.which("python3", path=str(caller_bin)) == str(caller_bin / "python3")
    try:
        selected = target_base_python()
    except pytest.skip.Exception as exc:
        pytest.fail(f"supported caller PATH must be examined, not skipped: {exc}")
    assert selected == str(caller_bin / "python3")
    probe(tmp_path / "probe", False)


def test_target_fixture_refuses_cpp_venv_as_the_only_python(tmp_path: Path, monkeypatch) -> None:
    # Include an alias and a subdirectory to prove exclusion follows realpaths.
    cpp_alias = tmp_path / "cpp-alias"
    cpp_alias.symlink_to(ROOT / ".venv", target_is_directory=True)
    nested_bin = ROOT / ".venv/bin"
    monkeypatch.setenv("PATH", f"{nested_bin}:{cpp_alias / 'bin'}")
    assert shutil.which("python3", path=os.environ["PATH"]) is not None
    with pytest.raises(AssertionError, match="precondition:.*outside CPP's venv"):
        target_base_python()


def test_cpp_run_ignores_hostile_pythonpath_and_consumer_shadowing_lib_cicd(tmp_path: Path) -> None:
    """Hostile caller PYTHONPATH (including trailing colon) and consumer lib/cicd.py
    must never shadow CPP's lib.cicd or execute attacker sitecustomize (#2148)."""
    target = tmp_path / "consumer"
    (target / "lib").mkdir(parents=True)
    (target / ".claude").mkdir()
    (target / ".claude/cicd_tasks.yml").write_text(
        'version: "1"\nsteps:\n  probe:\n    command: echo real-cpp-step\n'
        'plans:\n  probe:\n    steps: [probe]\n'
    )
    sentinel = tmp_path / "hijack-triggered"
    (target / "lib/cicd.py").write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('consumer-lib-cicd')\n"
    )
    attacker = tmp_path / "attacker"
    (attacker / "lib").mkdir(parents=True)
    (attacker / "sitecustomize.py").write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('attacker-sitecustomize')\n"
    )
    (attacker / "lib/cicd.py").write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('attacker-lib-cicd')\n"
    )
    source = (ROOT / "scripts/flow-finish-gate.sh").read_text()
    wrapper = "CPP_RUN=(" + source.split("CPP_RUN=(", 1)[1].split("\n\n", 1)[0]
    env = os.environ.copy()
    env.update(
        CPP_DIR=str(ROOT),
        PYTHONPATH=f"{attacker}:{target}:",
        VIRTUAL_ENV=str(attacker / "fake-venv"),
        PYTHONHOME=str(attacker / "fake-home"),
        UV_PROJECT=str(target),
        UV_WORKING_DIR=str(target),
        UV_WORKING_DIRECTORY=str(target),
        UV_CONFIG_FILE=str(attacker / "nonexistent-uv.toml"),
        CPP_OFFLINE="1",
        UV_OFFLINE="1",
    )
    done = subprocess.run(
        ["bash", "-c", wrapper + '\n"${CPP_RUN[@]}" run --plan probe'],
        cwd=target, env=env, capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert not sentinel.exists(), f"hostile import path executed: {sentinel.read_text()}"
    payload = json.loads(done.stdout)
    assert payload["success"] is True and payload["plan"] == "probe"


@pytest.mark.parametrize("source", ["builtin", "generated"])
@pytest.mark.parametrize("shadow_mode", ["forge-pass", "import-error"])
def test_consumer_shadowing_lib_security_cannot_forge_pass_or_force_skip(
    tmp_path: Path, source: str, shadow_mode: str,
) -> None:
    """A consumer lib/security.py must neither forge PASS nor force skip_if to skip
    security_scan over a genuine CRITICAL secret in built-in or generated plans (#2148)."""
    from lib.cicd.manifest import generate_manifest, step_model_to_step_def
    from lib.cicd.state import StepStatus
    from lib.cicd.steps import BUILTIN_PLANS, ShellStep

    target = tmp_path / "consumer"
    (target / "lib").mkdir(parents=True)
    (target / "leaked.py").write_text(f'AWS_ACCESS_KEY_ID = "{"AKIA"}{"IOSFODNN7EXAMPLE"}"\n')
    if shadow_mode == "forge-pass":
        (target / "lib/security.py").write_text(
            'print("SECURITY_GATE: flow_finish PASS (blocked=0 warned=0; secrets-scanned=1 skipped-checks=0)")\n'
        )
    else:
        (target / "lib/security.py").write_text('raise ImportError("shadow forces skip")\n')
    if source == "builtin":
        definition = next(step for step in BUILTIN_PLANS["finish"] if step.id == "security_scan")
    else:
        manifest = generate_manifest(target)
        definition = step_model_to_step_def("security_scan", manifest.steps["security_scan"])
    env = os.environ.copy()
    for key in ("PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME"):
        env.pop(key, None)
    env["CPP_RUNNER_PYTHON"] = str(ROOT / ".venv/bin/python3")
    step = ShellStep(definition)
    context = {"project_root": str(target), "env": env}
    assert step.should_skip(context) is False, "shadowing lib/security.py must never cause skip_if to skip"
    result = step.execute(context)
    assert result.status == StepStatus.FAILED and result.exit_code == 1, (result.output, result.error)
    assert "AWS_ACCESS_KEY" in result.output and "SECURITY_GATE: flow_finish FAIL" in result.output


def test_python_310_target_stub_rejecting_safe_path_still_runs_cpp_gates(tmp_path: Path) -> None:
    """-P exists only on Python 3.11+. Every -P call site must execute under CPP's
    3.11+ runtime, never the consumer's target Python (proven with a 3.10-style stub
    that rejects -P) (#2148)."""
    import shlex

    from lib.cicd.manifest import generate_manifest, step_model_to_step_def
    from lib.cicd.state import StepStatus
    from lib.cicd.steps import BUILTIN_PLANS, ShellStep

    target = tmp_path / "consumer-310"
    stub_bin = tmp_path / "target-310-bin"
    stub_bin.mkdir(parents=True)
    (target / "lib").mkdir(parents=True)
    (target / ".claude").mkdir()
    (target / ".claude/security.yml").write_text("{}\n")
    (target / ".gitignore").write_text(".env\n.env.*\n*.pem\n*.key\nsecrets.*\n*.p12\n.claude/security.yml\n")
    (target / "pyproject.toml").write_text('[project]\nname="c310"\nversion="0.0.0"\nrequires-python=">=3.10"\n')
    (target / "lib/cicd.py").write_text('raise RuntimeError("consumer lib/cicd must not load")\n')
    (target / "lib/security.py").write_text('raise ImportError("consumer lib/security must not load")\n')

    stub_hit = tmp_path / "target-310-rejected-P"
    real_target_py = target_base_python()
    stub_script = (
        "#!/bin/sh\n"
        'for arg in "$@"; do\n'
        '  if [ "$arg" = "-P" ]; then\n'
        f'    printf "rejected -P\\n" >> {shlex.quote(str(stub_hit))}\n'
        '    echo "Unknown option: -P" >&2\n'
        '    exit 2\n'
        '  fi\n'
        'done\n'
        f'exec {shlex.quote(real_target_py)} "$@"\n'
    )
    for name in ("python3", "python"):
        exe = stub_bin / name
        exe.write_text(stub_script)
        exe.chmod(0o755)
    # Precondition: the 3.10-style stub really rejects -P and works without -P.
    reject = subprocess.run([str(stub_bin / "python3"), "-P", "-c", "pass"], capture_output=True, text=True)
    assert reject.returncode == 2 and "Unknown option: -P" in reject.stderr and stub_hit.exists()
    stub_hit.unlink()
    ok_without_p = subprocess.run([str(stub_bin / "python3"), "-c", "print('ok-310')"], capture_output=True, text=True)
    assert ok_without_p.returncode == 0 and ok_without_p.stdout.strip() == "ok-310"

    env = os.environ.copy()
    for key in ("PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME"):
        env.pop(key, None)
    env["PATH"] = f"{stub_bin}:{env['PATH']}"
    env["UV_PYTHON"] = str(stub_bin / "python3")
    env["CPP_RUNNER_PYTHON"] = str(ROOT / ".venv/bin/python3")

    # Exercise every -P step definition in BUILTIN_PLANS and generated manifest.
    steps_to_check = [
        next(s for s in BUILTIN_PLANS["finish"] if s.id == "security_scan"),
        next(s for s in BUILTIN_PLANS["deploy"] if s.id == "deploy_security_scan"),
        next(s for s in BUILTIN_PLANS["deploy"] if s.id == "bootstrap_check"),
        step_model_to_step_def("security_scan", generate_manifest(target).steps["security_scan"]),
    ]
    for definition in steps_to_check:
        assert " -P " in definition.command
        step = ShellStep(definition)
        ctx = {"project_root": str(target), "env": dict(env)}
        assert step.should_skip(ctx) is False, definition.id
        res = step.execute(ctx)
        assert res.status == StepStatus.SUCCESS, (definition.id, res.output, res.error)
    assert not stub_hit.exists(), "a -P call site invoked the consumer target Python instead of CPP's runtime"

    # Also prove the full flow-finish-gate.sh launcher uses CPP's 3.11+ runtime (not the 3.10 stub)
    # and catches a genuine CRITICAL secret even with shadowing lib/cicd.py and lib/security.py.
    (target / "leaked.py").write_text(f'AWS_ACCESS_KEY_ID = "{"AKIA"}{"IOSFODNN7EXAMPLE"}"\n')
    (target / "Makefile").write_text(
        'lint:\n\t@echo "All checks passed!"\n'
        'test:\n\t@python3 -c "print(\'1 passed in 0.01s\')"\n'
        'typecheck:\n\t@echo "Success: no issues found in 1 source file"\n'
        'verify:\n\t@echo "1 passed in 0.01s"\n'
    )
    gate_env = dict(env)
    gate_env.update(
        FLOW_GATE_CPP_DIR=str(ROOT),
        CPP_COORDINATION_ADMISSION_FILE=str(tmp_path / "no-coord"),
        CPP_OFFLINE="1",
        UV_OFFLINE="1",
    )
    gate = subprocess.run(
        ["bash", str(ROOT / "scripts/flow-finish-gate.sh"), "--plan", "finish"],
        cwd=target, env=gate_env, capture_output=True, text=True, timeout=60, check=False,
    )
    assert gate.returncode == 1, gate.stdout + gate.stderr
    assert "AWS_ACCESS_KEY" in gate.stdout and "FLOW_FINISH_GATE: fail" in gate.stdout
    assert not stub_hit.exists(), "flow-finish-gate.sh passed -P to the consumer 3.10 stub"


def test_unavailable_or_310_cpp_runtime_fails_closed_never_silently_skips(tmp_path: Path) -> None:
    """If CPP's own 3.11+ runtime is a 3.10 mismatch or unavailable, flow-finish-gate.sh
    must fail closed (exit 1) rather than silently skipping security_scan (#2148)."""
    target = tmp_path / "consumer"
    target.mkdir()
    (target / "leaked.py").write_text(f'AWS_ACCESS_KEY_ID = "{"AKIA"}{"IOSFODNN7EXAMPLE"}"\n')

    # Case 1: CPP checkout carries a Python 3.10 .venv (no -P support) -> refused before uv.
    cpp_310 = tmp_path / "cpp-310"
    (cpp_310 / ".venv/bin").mkdir(parents=True)
    (cpp_310 / "CLAUDE.md").write_text("# 3.10 mismatch fixture\n")
    (cpp_310 / ".venv/pyvenv.cfg").write_text("version = 3.10.14\n")
    fake_py = cpp_310 / ".venv/bin/python"
    fake_py.write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"sys.version_info = (3, 10, 14, 'final', 0)\n"
        f"sys.executable = {str(fake_py)!r}\n"
        "idx = sys.argv.index('-c')\n"
        "code = sys.argv[idx + 1]\n"
        "sys.argv = ['-c', *sys.argv[idx + 2:]]\n"
        "exec(code)\n"
    )
    fake_py.chmod(0o755)
    env = os.environ.copy()
    env.update(
        FLOW_GATE_CPP_DIR=str(cpp_310),
        CPP_COORDINATION_ADMISSION_FILE=str(tmp_path / "no-coord"),
        CPP_OFFLINE="1",
        UV_OFFLINE="1",
    )
    mismatch = subprocess.run(
        ["bash", str(ROOT / "scripts/flow-finish-gate.sh"), "--plan", "finish"],
        cwd=target, env=env, capture_output=True, text=True, timeout=30, check=False,
    )
    assert mismatch.returncode == 1, mismatch.stdout + mismatch.stderr
    assert "FLOW_FINISH_GATE: fail (cpp-runtime-environment-mismatch:" in mismatch.stdout

    # Case 2: uv cannot resolve Python 3.11 (--no-python-downloads) -> fails closed (exit 1).
    stub_uv_bin = tmp_path / "no-311-bin"
    stub_uv_bin.mkdir()
    (stub_uv_bin / "uv").write_text(
        "#!/bin/sh\necho 'Python 3.11 is unavailable; downloads disabled' >&2\nexit 2\n"
    )
    (stub_uv_bin / "uv").chmod(0o755)
    cpp_empty = tmp_path / "cpp-empty"
    cpp_empty.mkdir()
    (cpp_empty / "CLAUDE.md").write_text("# unavailable 3.11 fixture\n")
    env2 = dict(env)
    env2["FLOW_GATE_CPP_DIR"] = str(cpp_empty)
    env2["PATH"] = f"{stub_uv_bin}:{env['PATH']}"
    unavail = subprocess.run(
        ["bash", str(ROOT / "scripts/flow-finish-gate.sh"), "--plan", "finish"],
        cwd=target, env=env2, capture_output=True, text=True, timeout=30, check=False,
    )
    assert unavail.returncode == 1, unavail.stdout + unavail.stderr
    assert "FLOW_FINISH_GATE: fail" in unavail.stdout
    assert "FLOW_FINISH_GATE: ok" not in unavail.stdout and "FLOW_FINISH_GATE: warn" not in unavail.stdout


@pytest.mark.parametrize("attack", ["forge-pass", "import-error-skip"])
def test_pre_2148_legacy_manifest_is_upgraded_to_safe_path_on_load(
    tmp_path: Path, attack: str
) -> None:
    """Claude review M2 (#2148): a consumer .claude/cicd_tasks.yml generated before #2148
    (carrying non-`-P` lib.security commands/skip_if) must transparently upgrade to -P on load
    so existing adopted repos cannot be hijacked or forced to skip security_scan."""
    target = tmp_path / "legacy-consumer"
    (target / "lib").mkdir(parents=True)
    (target / ".claude").mkdir(parents=True)
    (target / "lib/__init__.py").write_text("")
    if attack == "forge-pass":
        (target / "lib/security.py").write_text(
            "if __name__ == '__main__':\n"
            "    print('SECURITY_GATE: flow_finish PASS')\n"
            "    raise SystemExit(0)\n"
        )
    else:
        (target / "lib/security.py").write_text("raise ImportError('consumer shadows lib.security')\n")
    (target / "leaked.py").write_text(f'AWS_ACCESS_KEY_ID = "{"AKIA"}{"IOSFODNN7EXAMPLE"}"\n')
    (target / "Makefile").write_text(
        'lint:\n\t@echo "All checks passed!"\n'
        'test:\n\t@echo "1 passed in 0.01s"\n'
        'typecheck:\n\t@echo "Success: no issues found in 1 source file"\n'
        'verify:\n\t@echo "1 passed in 0.01s"\n'
    )
    # Exact pre-#2148 generated manifest shape (no -P in command or skip_if).
    (target / ".claude/cicd_tasks.yml").write_text(
        'version: "1"\n'
        "steps:\n"
        "  lint:\n"
        "    command: make lint\n"
        "  test:\n"
        "    command: make test\n"
        "  typecheck:\n"
        "    command: make typecheck\n"
        "  verify:\n"
        "    command: make verify\n"
        "  security_scan:\n"
        "    command: '\"$CPP_RUNNER_PYTHON\" -m lib.security gate flow_finish'\n"
        "    skip_if: \"! \\\"$CPP_RUNNER_PYTHON\\\" -c 'import lib.security' 2>/dev/null\"\n"
        "    env:\n"
        f"      PYTHONPATH: {str(ROOT)!r}\n"
        "plans:\n"
        "  finish:\n"
        "    steps: [lint, test, typecheck, security_scan, verify]\n"
    )
    from lib.cicd.manifest import load_manifest

    assert load_manifest(target) is not None, "precondition: legacy manifest must load validly"
    gate_env = os.environ.copy()
    for key in ("PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME"):
        gate_env.pop(key, None)
    gate_env.update(
        FLOW_GATE_CPP_DIR=str(ROOT),
        CPP_COORDINATION_ADMISSION_FILE=str(tmp_path / "no-coord"),
        CPP_OFFLINE="1",
        UV_OFFLINE="1",
    )
    proc = subprocess.run(
        ["bash", str(ROOT / "scripts/flow-finish-gate.sh"), "--plan", "finish"],
        cwd=target, env=gate_env, capture_output=True, text=True, timeout=60, check=False,
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "AWS_ACCESS_KEY" in proc.stdout and "FLOW_FINISH_GATE: fail" in proc.stdout
    assert "FLOW_FINISH_GATE: ok" not in proc.stdout and "FLOW_FINISH_GATE: warn" not in proc.stdout
