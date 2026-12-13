"""State isolation and executable witnesses for the bounded parser migration."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.cli_inprocess import invoke, script_module

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


@pytest.mark.parametrize("ending", ["return 0", "raise SystemExit(2)", "raise RuntimeError('boom')"])
def test_invocation_restores_state(tmp_path: Path, ending: str) -> None:
    script = tmp_path / "toy.py"
    script.write_text(
        "import os, sys, types\n"
        "def main(argv):\n"
        "    os.environ['CLI_LEAK'] = 'yes'\n"
        "    sys.argv.append('leaked')\n"
        "    sys.modules['cli_leaked_module'] = types.ModuleType('cli_leaked_module')\n"
        "    print('payload')\n"
        f"    {ending}\n"
    )
    cwd, environment, argv, modules = Path.cwd(), dict(os.environ), sys.argv[:], sys.modules.copy()
    stdout, stderr = sys.stdout, sys.stderr
    try:
        if "RuntimeError" in ending:
            with pytest.raises(RuntimeError, match="boom"):
                invoke(script, tmp_path, [])
        else:
            result = invoke(script, tmp_path, [])
            assert result.returncode == (2 if "SystemExit" in ending else 0)
            assert result.stdout == "payload\n"
        assert Path.cwd() == cwd
        assert dict(os.environ) == environment
        assert sys.argv == argv
        assert sys.modules == modules
        assert sys.stdout is stdout and sys.stderr is stderr
    finally:
        os.chdir(cwd)
        os.environ.clear()
        os.environ.update(environment)
        sys.argv[:] = argv
        for key in set(sys.modules) - modules.keys():
            del sys.modules[key]
        sys.modules.update(modules)


@pytest.mark.skipif(shutil.which("git") is None, reason="requires git")
@pytest.mark.parametrize("linked", [False, True])
def test_real_repository_caches_are_isolated_a_b_a(tmp_path: Path, linked: bool) -> None:
    first = tmp_path / "a"
    second = tmp_path / "b"
    subprocess.run(["git", "init", "-q", str(first)], check=True)
    if linked:
        subprocess.run(["git", "-C", str(first), "-c", "user.name=fixture",
                        "-c", "user.email=fixture@example.test", "commit",
                        "--allow-empty", "-qm", "fixture"], check=True)
        subprocess.run(["git", "-C", str(first), "worktree", "add", "--detach",
                        str(second)], check=True, capture_output=True)
    else:
        subprocess.run(["git", "init", "-q", str(second)], check=True)
    for repo in (first, second, first):
        expected_git_dir = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--absolute-git-dir"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        with script_module(SCRIPTS / "flow-plan-record.py", repo, []) as module:
            assert module.git_dir() == Path(expected_git_dir)
            assert module.toplevel() == repo
            assert module.git_dir.cache_info().currsize == 1


@pytest.mark.parametrize("script", ["check-negative-controls.py", "flow-plan-record.py",
                                   "counter-model-receipt.py"])
def test_real_executable_starts_from_external_cwd(tmp_path: Path, script: str) -> None:
    if shutil.which("python3") is None:
        pytest.skip("python3 required by executable shebang")
    path = SCRIPTS / script
    assert os.access(path, os.X_OK)
    assert path.read_text().startswith("#!/usr/bin/env python3\n")
    result = subprocess.run([str(path), "--help"], cwd=tmp_path, capture_output=True,
                            text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
    if script != "check-negative-controls.py":
        prefix = "FLOW_PLAN_RECORD" if script == "flow-plan-record.py" else "COUNTER_MODEL"
        assert result.stderr.splitlines()[-1] == f"{prefix}_EXIT=0"
        assert f"{prefix}_EXIT=" not in result.stdout


def test_schema_mutation_is_detected_by_the_moved_test(tmp_path: Path, monkeypatch) -> None:
    from tests import test_negative_controls as cases

    source = (SCRIPTS / "check-negative-controls.py").read_text()
    needle = "if not isinstance(raw_exit, int) or isinstance(raw_exit, bool):"
    assert source.count(needle) == 1
    helper_scripts = tmp_path / "helper" / "scripts"
    helper_scripts.mkdir(parents=True)
    shutil.copyfile(SCRIPTS / "instrument-census-check.py",
                    helper_scripts / "instrument-census-check.py")
    mutant = helper_scripts / "check-negative-controls.py"
    mutant.write_text(source)
    monkeypatch.setattr(cases, "HARNESS", mutant)
    clean_fixture = tmp_path / "clean-fixture"
    clean_fixture.mkdir()
    cases.test_expected_exit_must_be_an_int(clean_fixture)

    mutant.write_text(source.replace(needle, "if False:  # injected type-validation bypass"))
    assert "if False:  # injected type-validation bypass" in mutant.read_text()
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    with pytest.raises(AssertionError, match="BLIND"):
        cases.test_expected_exit_must_be_an_int(fixture)


@pytest.mark.skipif(shutil.which("git") is None, reason="flow-plan-record imports repository context")
def test_footer_channel_mutant_is_seen_only_by_the_executable(tmp_path: Path) -> None:
    source = (SCRIPTS / "flow-plan-record.py").read_text()
    needle = 'file=sys.stderr'
    assert needle in source
    # Only the footer's stream changes.
    lines = source.splitlines(keepends=True)
    indices = [i for i, line in enumerate(lines) if "FLOW_PLAN_RECORD_EXIT=" in line and needle in line]
    assert len(indices) == 1
    lines[indices[0]] = lines[indices[0]].replace(needle, "file=sys.stdout")
    mutant = tmp_path / "flow-plan-record.py"
    mutant.write_text("".join(lines))
    assert "FLOW_PLAN_RECORD_EXIT=" in lines[indices[0]] and "file=sys.stdout" in lines[indices[0]]
    parsed = invoke(mutant, tmp_path, ["--help"], includes_program_name=True)
    assert parsed.returncode == 0 and "usage:" in parsed.stdout
    assert "FLOW_PLAN_RECORD_EXIT" not in parsed.stdout + parsed.stderr
    result = subprocess.run([sys.executable, str(mutant), "--help"], capture_output=True,
                            text=True, check=False)
    assert result.returncode == 0
    with pytest.raises(AssertionError):
        assert result.stderr.splitlines()[-1:] == ["FLOW_PLAN_RECORD_EXIT=0"]
    assert result.stdout.splitlines()[-1] == "FLOW_PLAN_RECORD_EXIT=0"


@pytest.mark.parametrize("restoration", [
    "        os.chdir(previous_cwd)\n",
    "        os.environ.update(previous_environment)\n",
    "        sys.argv = previous_argv\n",
    "        sys.modules.update(previous_modules)\n",
])
def test_restoration_controls_reject_deliberate_leaks(tmp_path: Path, restoration: str) -> None:
    """Run the real restoration assertion against a disabled restoration step."""
    import types

    from tests import cli_inprocess

    source = Path(cli_inprocess.__file__).read_text()
    assert source.count(restoration) == 1
    damaged = source.replace(restoration, "        pass  # injected restoration leak\n")
    # Module addition removal is the relevant modules restoration for this fixture.
    if "sys.modules.update" in restoration:
        damaged = damaged.replace("            del sys.modules[name]", "            pass")
    assert restoration not in damaged
    module = types.ModuleType("damaged_adapter")
    exec(compile(damaged, "damaged_adapter.py", "exec"), module.__dict__)
    original = globals()["invoke"]
    globals()["invoke"] = module.invoke
    try:
        with pytest.raises(AssertionError):
            test_invocation_restores_state(tmp_path, "return 0")
    finally:
        globals()["invoke"] = original


@pytest.mark.skipif(shutil.which("strace") is None, reason="requires strace")
def test_measurement_extractor_distinguishes_launches_and_creations() -> None:
    """Check the report's actual extractor on known launches and file operations."""
    document = (ROOT / "docs/measurements/issue-2042-cli-inprocess.md").read_text()
    source = document.split("```python\n", 1)[1].split("```", 1)[0]
    namespace: dict[str, object] = {"__name__": "_measurement_controls"}
    exec(compile(source, "issue-2042-measurement", "exec"), namespace)
    controls = namespace["controls"]
    assert callable(controls)
    controls()
