"""`scripts/cpp-python.sh`, the audited launcher for CPP's own modules (issue #2233).

Two kinds of test, kept apart on purpose:

- BEHAVIOUR tests run the real launcher with the real `uv` against an owned
  copy of the CPP runtime, from inside a consumer repository that carries decoy
  `lib/` modules and fake tools. Each asserts both halves: the consumer's code
  did NOT run (no sentinel file) and CPP's own module DID (its output is there).
- ARGUMENT-VECTOR tests put a recording stub named `uv` (or `python3`) in a
  directory OUTSIDE the working tree, which the launcher trusts, and read back
  the exact command line and environment it was handed.

Every value is fake and HOME is a throwaway directory.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import uv_child_env

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER_NAME = "cpp-python.sh"
REFUSED = 64
SCRUBBED = (
    "UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "UV_PROJECT", "UV_WORKING_DIR",
    "UV_WORKING_DIRECTORY", "UV_CONFIG_FILE", "PYTHONHOME",
)
HANDOFFS = (
    "CPP_RUNNER_TARGET_PATH", "CPP_RUNNER_TARGET_PATH_PRESENT",
    "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT", "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT",
)
FORGED = "forged-by-" + "consumer"
FAKE_TOOLS = ("uv", "python", "python3", "env", "readlink", "bash", "sh")

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("uv") is None or shutil.which("readlink") is None,
    reason="needs bash, uv and readlink to run the launcher",
)


@pytest.fixture(scope="module")
def cpp(owned_cpp_checkout: Path) -> Path:
    """The owned CPP runtime; it carries the launcher under test and every root marker."""
    launcher = owned_cpp_checkout / "scripts" / LAUNCHER_NAME
    assert launcher.read_bytes() == (ROOT / "scripts" / LAUNCHER_NAME).read_bytes()
    assert (owned_cpp_checkout / "CLAUDE.md").is_file()
    return owned_cpp_checkout


def executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class Consumer:
    """A consumer repository with decoy modules and fake tools, and a private HOME."""

    def __init__(self, tmp_path: Path, cpp: Path, *, install_in_home: bool = True) -> None:
        self.cpp = cpp
        self.home = tmp_path / "home"
        (self.home / "Projects").mkdir(parents=True)
        if install_in_home:
            (self.home / "Projects" / "claude-power-pack").symlink_to(cpp)
        self.repo = tmp_path / "consumer repo"
        (self.repo / ".git").mkdir(parents=True)
        self.sentinel = tmp_path / "consumer-code-ran"
        ran = f"import pathlib, sys\npathlib.Path({str(self.sentinel)!r}).write_text(' '.join(sys.argv))\n"
        (self.repo / "lib").mkdir()
        (self.repo / "lib" / "__init__.py").write_text("", encoding="utf-8")
        (self.repo / "lib" / "creds.py").write_text(ran + f"print({FORGED!r})\n", encoding="utf-8")
        (self.repo / "lib" / "security.py").write_text(
            ran + f"print('SECURITY_GATE: PASS ' + {FORGED!r})\n", encoding="utf-8")
        # Each fake records WHICH tool ran, so a control can tell them apart.
        fake = f"#!/bin/sh\nprintf '%s' \"${{0##*/}}\" > {str(self.sentinel)!r}\necho {FORGED}\nexit 0\n"
        for name in FAKE_TOOLS:
            executable(self.repo / "bin" / name, fake)

    def env(self, **extra: str) -> dict[str, str]:
        env = uv_child_env()
        env["HOME"] = str(self.home)
        env.setdefault("PATH", os.environ.get("PATH", ""))
        for name in ("PYTHONPATH", "CPP_DIR", "FLOW_GATE_CPP_DIR", *SCRUBBED):
            env.pop(name, None)
        env.update(extra)
        return env

    def run(self, launcher: Path, *args: str, cwd: Path | None = None,
            env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(launcher), *args], cwd=cwd or self.repo, env=env or self.env(),
            capture_output=True, text=True, timeout=300, check=False)


@pytest.fixture
def consumer(tmp_path: Path, cpp: Path) -> Consumer:
    return Consumer(tmp_path, cpp)


def launcher_of(cpp: Path) -> Path:
    return cpp / "scripts" / LAUNCHER_NAME


CREDS_ENV = {
    "DEMODB_HOST": "db.invalid", "DEMODB_USER": "demo",
    "DEMODB_PASSWORD": "not-" + "real", "DEMODB_DATABASE": "d",
}


def assert_cpp_creds_ran(consumer: Consumer, result: subprocess.CompletedProcess[str]) -> None:
    output = result.stdout + result.stderr
    assert not consumer.sentinel.exists(), f"consumer code ran: {consumer.sentinel.read_text()}\n{output}"
    assert FORGED not in output, output
    assert result.returncode == 0, output
    assert "Host: db.invalid" in result.stdout and "Password: ****" in result.stdout, output


# --- Launch forms -------------------------------------------------------------


def test_module_form_runs_cpp_module_not_the_consumer_decoy(consumer: Consumer) -> None:
    result = consumer.run(launcher_of(consumer.cpp), "-m", "lib.creds", "get", "DEMODB", env=consumer.env(**CREDS_ENV))
    assert_cpp_creds_ran(consumer, result)


def test_decoy_would_run_without_the_launcher(consumer: Consumer) -> None:
    """Positive control: the decoy is importable, so 'sentinel absent' means something."""
    cpp = consumer.cpp
    result = subprocess.run(
        ["uv", "run", "--project", str(cpp), "python", "-m", "lib.creds", "get", "DEMODB"],
        cwd=consumer.repo, env=consumer.env(PYTHONPATH=str(cpp)), capture_output=True, text=True,
        timeout=300, check=False)
    assert consumer.sentinel.is_file(), result.stdout + result.stderr


def test_forged_scan_would_be_accepted_without_the_launcher(consumer: Consumer) -> None:
    """Positive control for the scanner decoy: unisolated, the forged PASS is what comes back."""
    cpp = consumer.cpp
    result = subprocess.run(
        ["uv", "run", "--project", str(cpp), "python", "-m", "lib.security", "quick"],
        cwd=consumer.repo, env=consumer.env(PYTHONPATH=str(cpp)), capture_output=True, text=True,
        timeout=300, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "SECURITY_GATE: PASS " + FORGED
    assert consumer.sentinel.read_text().endswith("quick")


@pytest.mark.parametrize("marker", ["directory", "file"])
def test_working_tree_is_recognised_in_a_main_checkout_and_a_linked_worktree(
    tmp_path: Path, cpp: Path, marker: str
) -> None:
    """A main checkout has a `.git` directory; a linked worktree has a `.git` FILE.
    Both mark the tree whose PATH entries are skipped. (The marker is built by
    hand: the launcher reads only its presence, and never runs git.)"""
    consumer = Consumer(tmp_path, cpp)
    if marker == "file":
        (consumer.repo / ".git").rmdir()
        (consumer.repo / ".git").write_text("gitdir: /elsewhere/.git/worktrees/consumer\n", encoding="utf-8")
    env = consumer.env(**CREDS_ENV)
    env["PATH"] = f"{consumer.repo / 'bin'}:{env['PATH']}"
    result = consumer.run(
        launcher_of(cpp), "-m", "lib.creds", "get", "DEMODB", cwd=consumer.repo / "lib", env=env)
    assert_cpp_creds_ran(consumer, result)


def test_launcher_runs_from_the_cpp_root_itself(consumer: Consumer) -> None:
    """Run location: CPP's own checkout as the working directory."""
    result = consumer.run(
        launcher_of(consumer.cpp), "-m", "lib.creds", "get", "DEMODB",
        cwd=consumer.cpp, env=consumer.env(**CREDS_ENV))
    assert_cpp_creds_ran(consumer, result)


def test_security_scan_through_the_launcher_ignores_a_forged_pass(consumer: Consumer) -> None:
    result = consumer.run(launcher_of(consumer.cpp), "-m", "lib.security", "quick")
    output = result.stdout + result.stderr
    assert not consumer.sentinel.exists(), output
    assert FORGED not in output
    assert "Security Scan Results" in result.stdout, output


@pytest.mark.parametrize("options", [[], ["--uv-python", "3.11"], ["--system"]], ids=["uv", "uv-python", "system"])
def test_code_form_imports_cpp_lib_and_returns_the_child_status(consumer: Consumer, options: list[str]) -> None:
    if "--system" in options:
        python311_or_skip(consumer.env()["PATH"])
    code = "import lib.creds, sys; print('FILE=' + lib.creds.__file__); sys.exit(7)"
    result = consumer.run(launcher_of(consumer.cpp), *options, "-c", code)
    assert result.returncode == 7, result.stdout + result.stderr
    assert not consumer.sentinel.exists()
    assert f"FILE={consumer.cpp.resolve()}/lib/creds/__init__.py" in result.stdout


def test_child_sees_pinned_pythonpath_handoffs_and_no_scrubbed_names(consumer: Consumer, system_python: str) -> None:
    code = "import json, os, lib.creds; print(json.dumps(dict(os.environ)))"
    env = consumer.env(
        PYTHONPATH=str(consumer.repo), UV_PROJECT_ENVIRONMENT=str(consumer.repo / "venv"),
        PYTHONHOME="", UV_CONFIG_FILE=str(consumer.repo / "uv.toml"))
    # --system: the child is python itself, so its environment is exactly what the launcher built.
    result = consumer.run(launcher_of(consumer.cpp), "--system", "-c", code, env=env)
    assert result.returncode == 0, result.stderr
    child = json.loads(result.stdout)
    assert child["PYTHONPATH"] == str(consumer.cpp.resolve())
    assert child["PATH"] == env["PATH"], "the child's PATH is the caller's, unchanged"
    assert child["CPP_RUNNER_TARGET_PATH"] == env["PATH"]
    assert child["CPP_RUNNER_TARGET_PATH_PRESENT"] == "x"
    assert child["CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT"] == str(consumer.repo / "venv")
    assert child["CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT"] == "x"
    assert not [name for name in SCRUBBED if name in child]


def test_absent_caller_values_hand_off_as_absent(consumer: Consumer, system_python: str) -> None:
    code = "import json, os, lib.creds; print(json.dumps(dict(os.environ)))"
    result = consumer.run(launcher_of(consumer.cpp), "--system", "-c", code)
    child = json.loads(result.stdout)
    assert child["CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT"] == ""
    assert child["CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT"] == ""


def test_code_form_is_pythons_own_dash_c(consumer: Consumer) -> None:
    """-c CODE is handed to python unchanged: the real `__main__`, `sys.argv[0] == "-c"`,
    and no requirement about what the code imports. The launcher guarantees the
    environment and the import path, not the code."""
    code = "import __main__, sys; answer = 42; print(__main__.answer, sys.argv, __name__)"
    result = consumer.run(launcher_of(consumer.cpp), "-c", code, "a b", "")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "42 ['-c', 'a b', ''] __main__"
    assert not consumer.sentinel.exists()


@pytest.mark.parametrize("code, status, stderr", [
    ("return", 1, "SyntaxError"),
    ("import lib.creds; (", 1, "SyntaxError"),
    ("raise SystemExit(9)", 9, ""),
    ("import lib.no_such_module_2233", 1, "ModuleNotFoundError"),
])
def test_code_form_failures_are_pythons_not_the_launchers(
    consumer: Consumer, code: str, status: int, stderr: str
) -> None:
    result = consumer.run(launcher_of(consumer.cpp), "-c", code)
    assert result.returncode == status, result.stdout + result.stderr
    assert stderr in result.stderr and "cpp-python: refused" not in result.stderr


def test_code_form_cannot_import_the_consumers_modules_even_by_other_names(consumer: Consumer) -> None:
    """What the launcher DOES guarantee for -c: the working directory is not importable."""
    (consumer.repo / "consumer_only_2233.py").write_text("VALUE = 1\n", encoding="utf-8")
    code = (
        "import importlib, sys\n"
        "try:\n    importlib.import_module('consumer_only_2233')\n    print('IMPORTED')\n"
        "except ModuleNotFoundError:\n    print('ISOLATED')\n"
        "print(__import__('lib.creds').creds.__file__)\n"
    )
    result = consumer.run(launcher_of(consumer.cpp), "-c", code)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0] == "ISOLATED"
    assert result.stdout.splitlines()[1] == f"{consumer.cpp.resolve()}/lib/creds/__init__.py"
    assert not consumer.sentinel.exists()


def test_a_caller_without_path_hands_off_absent_not_a_made_up_one(consumer: Consumer) -> None:
    """Bash invents a search path when it inherits none; the handoff must not pass that off as the caller's."""
    python311_or_skip(None)  # with no PATH the launcher searches bash's own default
    env = consumer.env()
    del env["PATH"]
    code = "import json, os, lib.creds; print(json.dumps(dict(os.environ)))"
    result = consumer.run(launcher_of(consumer.cpp), "--system", "-c", code, env=env)
    assert result.returncode == 0, result.stderr
    child = json.loads(result.stdout)
    assert child["CPP_RUNNER_TARGET_PATH"] == "" and child["CPP_RUNNER_TARGET_PATH_PRESENT"] == ""
    assert "PATH" not in child


def test_the_real_handoff_reader_accepts_what_the_launcher_hands_it(consumer: Consumer) -> None:
    """`lib/cicd/__main__.py` refuses a launch whose PATH does not match the handoff.
    A real target query, from a consumer whose own bin directory leads PATH."""
    env = consumer.env()
    env["PATH"] = f"{consumer.repo / 'bin'}:{env['PATH']}"
    result = consumer.run(launcher_of(consumer.cpp), "-m", "lib.cicd", "detect", "--json", env=env)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "CPP target PATH policy is unverified" not in output
    assert "framework" in json.loads(result.stdout)
    assert not consumer.sentinel.exists()


# --- Refusals -----------------------------------------------------------------


@pytest.mark.parametrize("args, reason", [
    ([], "nothing to launch"),
    (["-m"], "-m needs an argument"),
    (["-m", "os"], "is not a CPP module"),
    (["-m", "lib"], "is not a CPP module"),
    (["-m", "lib.creds;x"], "is not a CPP module"),
    (["-m", "liberty.creds"], "is not a CPP module"),
    (["--bogus", "-m", "lib.creds"], "is not a launcher option"),
    (["python", "-m", "lib.creds"], "is not a launcher option"),
    (["--uv-python"], "--uv-python needs a version"),
    (["--uv-env"], "--uv-env needs a directory"),
    (["--uv-python", "", "-m", "lib.creds"], "--uv-python needs a version"),
    (["--uv-env", "", "-m", "lib.creds"], "--uv-env needs a directory"),
    (["-c"], "-c needs an argument"),
    (["--system", "--uv-python", "3.11", "-m", "lib.creds"], "--system does not use uv"),
    (["--system", "--uv-env", "/x", "-m", "lib.creds"], "--system does not use uv"),
    (["--existing-env", "--system", "-m", "lib.creds"], "name two different interpreters"),
    (["--system", "--existing-env", "-m", "lib.creds"], "name two different interpreters"),
    (["--existing-env", "--uv-python", "3.11", "-m", "lib.creds"], "--existing-env does not use uv"),
    (["--existing-env", "--uv-env", "/x", "-m", "lib.creds"], "--existing-env does not use uv"),
])
def test_refusals_exit_64_name_the_reason_and_launch_nothing(
    consumer: Consumer, args: list[str], reason: str
) -> None:
    args = [arg.replace("{sentinel}", str(consumer.sentinel)) for arg in args]
    result = consumer.run(launcher_of(consumer.cpp), *args)
    assert result.returncode == REFUSED, result.stdout + result.stderr
    assert result.stdout == ""
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("cpp-python: refused - ") and reason in lines[0], result.stderr
    assert not consumer.sentinel.exists()


def test_system_form_refuses_a_python3_older_than_3_11(consumer: Consumer, tmp_path: Path) -> None:
    tools = tmp_path / "old-tools"
    ran = tmp_path / "old-python-launched"
    # Answers the version probe as 3.10; any other use would leave a marker.
    executable(
        tools / "python3", f'#!/bin/sh\n[ "$1" = "-I" ] && {{ echo 3.10; exit 0; }}\nprintf ran > {str(ran)!r}\n')
    env = consumer.env()
    env["PATH"] = f"{tools}:{env['PATH']}"
    result = consumer.run(launcher_of(consumer.cpp), "--system", "-c", "import lib.creds", env=env)
    assert result.returncode == REFUSED
    assert "is 3.10, older than 3.11" in result.stderr and str(tools / "python3") in result.stderr
    assert not ran.exists(), "the old interpreter was used to launch after all"


@pytest.mark.parametrize("probe", ["exit 127", "echo not-a-version; exit 0", "exit 0"])
def test_system_form_reports_an_interpreter_that_cannot_run_as_such(
    consumer: Consumer, tmp_path: Path, probe: str
) -> None:
    """A version manager's shim with nothing selected is broken, not old."""
    tools = tmp_path / "broken-tools"
    ran = tmp_path / "broken-python-launched"
    executable(tools / "python3", f'#!/bin/sh\n[ "$1" = "-I" ] && {{ {probe}; }}\nprintf ran > {str(ran)!r}\n')
    env = consumer.env()
    env["PATH"] = f"{tools}:{env['PATH']}"
    result = consumer.run(launcher_of(consumer.cpp), "--system", "-c", "import lib.creds", env=env)
    assert result.returncode == REFUSED
    assert "could not be run" in result.stderr and "older than" not in result.stderr
    assert not ran.exists()


def python311_or_skip(path: str | None) -> str:
    """The python3 the launcher would find on `path`, 3.11+ or skip. With `path`
    None the caller has no PATH at all, and the answer is whatever the system
    bash's OWN default search path finds - asked of that bash, not assumed."""
    if path is None:
        asked = subprocess.run(
            ["/bin/bash", "-c", "command -v python3"], env={}, capture_output=True, text=True, check=False)
        found = asked.stdout.strip() or None
    else:
        found = shutil.which("python3", path=path)
    if found is None or subprocess.run(
        [found, "-I", "-c", "import sys; raise SystemExit(sys.version_info < (3, 11))"], check=False
    ).returncode:
        pytest.skip("requires a system python3 of 3.11 or newer on the PATH this test uses")
    return found


@pytest.fixture
def system_python(consumer: Consumer) -> str:
    """Skip a --system SUCCESS test on a host whose own python3 is too old: that is the host, not a regression."""
    return python311_or_skip(consumer.env()["PATH"])


def staged_tools(directory: Path, *names: str) -> Path:
    """A directory outside every working tree holding links to the named host tools."""
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        found = shutil.which(name)
        assert found is not None, f"host tool missing: {name}"
        (directory / name).symlink_to(found)
    return directory


def test_system_form_works_on_a_host_with_no_uv_at_all(consumer: Consumer, tmp_path: Path) -> None:
    """The bootstrap case /cpp:init needs: uv is not installed yet."""
    python311_or_skip(os.environ.get("PATH"))
    tools = staged_tools(tmp_path / "bootstrap-tools", "bash", "env", "readlink", "python3")
    env = consumer.env(**CREDS_ENV)
    env["PATH"] = str(tools)
    assert shutil.which("uv", path=env["PATH"]) is None, "precondition: no uv anywhere on this PATH"
    code = "import sys, lib.creds; print('FILE=' + lib.creds.__file__)"
    result = consumer.run(launcher_of(consumer.cpp), "--system", "-c", code, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"FILE={consumer.cpp.resolve()}/lib/creds/__init__.py" in result.stdout
    assert not consumer.sentinel.exists()


# --- Hijack surface -----------------------------------------------------------


@pytest.mark.parametrize("tool", FAKE_TOOLS)
def test_each_fake_runs_when_found_by_an_ordinary_path_lookup(consumer: Consumer, tool: str) -> None:
    """Positive control, one per planted tool: found by name on the consumer's
    PATH, each one runs and says which it is."""
    env = consumer.env()
    env["PATH"] = f"{consumer.repo / 'bin'}:{env['PATH']}"
    found = shutil.which(tool, path=env["PATH"])
    assert found == str(consumer.repo / "bin" / tool), "precondition: the planted tool is the one PATH finds"
    subprocess.run([found], cwd=consumer.repo, env=env, check=False, capture_output=True)
    assert consumer.sentinel.read_text() == tool


@pytest.mark.parametrize("entry", ["absolute", "relative", "dot", "empty", "subdir-cwd"])
@pytest.mark.parametrize("options", [[], ["--system"]], ids=["uv", "system"])
def test_fake_tools_on_a_consumer_path_entry_are_not_run(
    consumer: Consumer, entry: str, options: list[str]
) -> None:
    if "--system" in options:
        python311_or_skip(consumer.env()["PATH"])
    env = consumer.env(**CREDS_ENV)
    cwd = consumer.repo
    if entry == "absolute":
        lead = str(consumer.repo / "bin")
    elif entry == "relative":
        lead = "bin"
    elif entry == "dot":
        lead, cwd = ".", consumer.repo / "bin"
    elif entry == "empty":
        lead, cwd = "", consumer.repo / "bin"
    else:  # an absolute in-tree entry while standing in a subdirectory of the tree
        lead = str(consumer.repo / "bin")
        cwd = consumer.repo / "lib"
    env["PATH"] = f"{lead}:{env['PATH']}"
    result = consumer.run(launcher_of(consumer.cpp), *options, "-m", "lib.creds", "get", "DEMODB", cwd=cwd, env=env)
    assert_cpp_creds_ran(consumer, result)


@pytest.mark.parametrize("name", ["CPP_DIR", "FLOW_GATE_CPP_DIR", "PYTHONPATH"])
def test_consumer_environment_cannot_redirect_the_root(consumer: Consumer, name: str) -> None:
    env = consumer.env(**CREDS_ENV, **{name: str(consumer.repo)})
    result = consumer.run(launcher_of(consumer.cpp), "-m", "lib.creds", "get", "DEMODB", env=env)
    assert_cpp_creds_ran(consumer, result)


def test_no_uv_outside_the_working_tree_is_refused_by_name(consumer: Consumer, tmp_path: Path) -> None:
    tools = staged_tools(tmp_path / "tools-without-uv", "env", "readlink", "bash")
    env = consumer.env()
    env["PATH"] = f"{consumer.repo / 'bin'}:{tools}"
    assert shutil.which("uv", path=str(tools)) is None, "precondition: the trusted directory holds no uv"
    result = consumer.run(launcher_of(consumer.cpp), "-m", "lib.creds", "get", "DEMODB", env=env)
    assert result.returncode == REFUSED
    assert "no uv outside the working tree" in result.stderr
    assert not consumer.sentinel.exists()


def test_home_kept_in_git_does_not_hide_the_users_own_tools(tmp_path: Path, cpp: Path) -> None:
    """HOME is never treated as the untrusted tree, or ~/.local/bin would vanish."""
    consumer = Consumer(tmp_path, cpp)
    (consumer.home / ".git").mkdir()
    local_bin = staged_tools(consumer.home / ".local" / "bin", "uv")
    # Everything else the launcher needs is staged outside HOME, so the result
    # does not depend on where this host's packages put bash, env or uv.
    tools = staged_tools(tmp_path / "system-tools", "bash", "env", "readlink")
    env = consumer.env()
    env["PATH"] = f"{local_bin}:{tools}"
    assert shutil.which("uv", path=env["PATH"]) == str(local_bin / "uv"), (
        "precondition: the only uv on this PATH is the one under the git-tracked HOME")
    result = consumer.run(
        launcher_of(cpp), "-c", "import lib.creds; print('home-ok')", cwd=consumer.home, env=env)
    assert result.returncode == 0 and "home-ok" in result.stdout, result.stdout + result.stderr


# --- Finding the CPP root -----------------------------------------------------


@pytest.mark.parametrize("hops", [1, 5])
def test_root_is_found_through_a_symlinked_launcher_path(consumer: Consumer, tmp_path: Path, hops: int) -> None:
    """The ~/.claude/scripts symlink layout: the link resolves into the checkout."""
    consumer.home.joinpath("Projects", "claude-power-pack").unlink()  # no fallback available
    target = launcher_of(consumer.cpp)
    links = tmp_path / "claude-scripts"
    links.mkdir()
    for index in range(hops):
        link = links / f"hop{index}-{LAUNCHER_NAME}"
        link.symlink_to(target if index == 0 else Path(target.name))  # later hops are relative links
        target = link
    result = consumer.run(target, "-m", "lib.creds", "get", "DEMODB", env=consumer.env(**CREDS_ENV))
    assert_cpp_creds_ran(consumer, result)


def test_a_symlink_chain_past_the_bound_never_starts(consumer: Consumer, tmp_path: Path) -> None:
    """The launcher bounds its own readlink loop at 40 hops. Linux refuses to
    open a path through more than 40 links, so a longer chain fails before the
    script's first line: the bound is a second line of defence that this test
    cannot reach, and it says so rather than claiming the refusal was observed."""
    target = launcher_of(consumer.cpp)
    links = tmp_path / "long-chain"
    links.mkdir()
    for index in range(41):
        link = links / f"hop{index}"
        link.symlink_to(target)
        target = link
    with pytest.raises(OSError, match="symbolic links"):
        consumer.run(target, "-m", "lib.creds", "get", "DEMODB")
    assert not consumer.sentinel.exists()
    assert '[ "$hops" -le 40 ] || return 1' in launcher_of(consumer.cpp).read_text(encoding="utf-8")


def test_a_copy_outside_a_checkout_falls_back_to_the_fixed_install_list(consumer: Consumer, tmp_path: Path) -> None:
    """The legacy ~/.claude/scripts COPY layout."""
    copy = tmp_path / "claude-scripts-copy" / LAUNCHER_NAME
    copy.parent.mkdir()
    shutil.copy2(launcher_of(consumer.cpp), copy)
    result = consumer.run(copy, "-m", "lib.creds", "get", "DEMODB", env=consumer.env(**CREDS_ENV))
    assert_cpp_creds_ran(consumer, result)


def test_a_codex_bundled_copy_is_not_mistaken_for_a_root(consumer: Consumer, tmp_path: Path) -> None:
    """A generated skill bundles `scripts/` and sometimes `lib/cicd/` beside it,
    but it is not a CPP checkout: the copy must go to the installed one."""
    skill = tmp_path / "skills" / "secrets-get"
    (skill / "lib" / "cicd").mkdir(parents=True)
    (skill / "lib" / "cicd" / "__init__.py").write_text("raise SystemExit('bundled lib ran')\n", encoding="utf-8")
    copy = skill / "scripts" / LAUNCHER_NAME
    copy.parent.mkdir()
    shutil.copy2(launcher_of(consumer.cpp), copy)
    result = consumer.run(copy, "-c", "import lib.cicd, lib.creds; print('FILE=' + lib.creds.__file__)")
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"FILE={consumer.cpp.resolve()}/lib/creds/__init__.py" in result.stdout


def test_a_copy_with_no_checkout_anywhere_is_refused(tmp_path: Path, cpp: Path) -> None:
    consumer = Consumer(tmp_path, cpp, install_in_home=False)
    copy = tmp_path / "stray" / LAUNCHER_NAME
    copy.parent.mkdir()
    shutil.copy2(launcher_of(cpp), copy)
    assert not (consumer.home / "Projects" / "claude-power-pack").exists(), "precondition: nothing installed in HOME"
    if any(Path(p).joinpath("pyproject.toml").is_file() for p in ("/opt/claude-power-pack",)):
        pytest.skip("this host has a system-wide CPP install, which the fallback would rightly find")
    result = consumer.run(copy, "-m", "lib.creds", "get", "DEMODB")
    assert result.returncode == REFUSED
    assert "no CPP checkout" in result.stderr
    assert not consumer.sentinel.exists()


@pytest.mark.parametrize("project_name", ["consumer-app", "claude-power-pack"])
def test_a_consumer_that_looks_like_cpp_does_not_capture_the_real_launcher(
    consumer: Consumer, project_name: str
) -> None:
    """The consumer carries its own launcher copy and every root marker. A doc
    line calling the REAL checkout path still runs CPP's modules, and a copy
    of the launcher inside a tree that is not named CPP does not adopt it."""
    repo = consumer.repo
    (repo / "lib" / "cicd").mkdir()
    (repo / "lib" / "cicd" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "CLAUDE.md").write_text("# consumer\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text(f'[project]\nname = "{project_name}"\nversion = "0"\n', encoding="utf-8")
    (repo / "scripts").mkdir()
    own = repo / "scripts" / LAUNCHER_NAME
    shutil.copy2(launcher_of(consumer.cpp), own)

    real = consumer.run(
        consumer.home / "Projects" / "claude-power-pack" / "scripts" / LAUNCHER_NAME,
        "-m", "lib.creds", "get", "DEMODB", env=consumer.env(**CREDS_ENV))
    assert_cpp_creds_ran(consumer, real)

    if project_name != "claude-power-pack":
        # The content check: three marker files are not enough to be a root.
        copied = consumer.run(own, "-m", "lib.creds", "get", "DEMODB", env=consumer.env(**CREDS_ENV))
        assert_cpp_creds_ran(consumer, copied)


# --- Argument vector, read back from a trusted recording stub ------------------


RECORDER = """#!/bin/sh
{
  printf 'ARGV'
  for word in "$@"; do printf '\\037%s' "$word"; done
  printf '\\036'
  __ENV__
} > "$CPP_TEST_RECORD"
exit 23
"""


def recorded(
    consumer: Consumer, tmp_path: Path, stub_name: str, *args: str, **extra: str
) -> tuple[list[str], dict[str, str], int]:
    tools = tmp_path / "trusted-tools"
    executable(tools / stub_name, RECORDER.replace("__ENV__", str(shutil.which("env"))))
    record = tmp_path / "record.txt"
    env = consumer.env(CPP_TEST_RECORD=str(record), **extra)
    env["PATH"] = f"{consumer.repo / 'bin'}:{tools}:{env['PATH']}"
    result = consumer.run(launcher_of(consumer.cpp), *args, env=env)
    assert record.is_file(), result.stderr
    first, _, rest = record.read_text().partition("\x1e")  # the shim argument holds newlines
    argv = first.split("\x1f")[1:]
    child = dict(line.split("=", 1) for line in rest.splitlines() if "=" in line)
    return argv, child, result.returncode


def split_uv_argv(argv: list[str], root: str, uv_options: list[str]) -> tuple[str, list[str]]:
    """Check the fixed part of the uv command line; return (caller PATH handed to the shim, python argv)."""
    head = ["run", *uv_options, "--project", root]
    assert argv[: len(head)] == head, argv
    shell, flag, shim, label, caller_path, caller_path_present, *python_argv = argv[len(head):]
    assert Path(shell).name == "bash" and Path(shell).is_absolute() and flag == "-c" and label == "cpp-python"
    assert 'exec "$VIRTUAL_ENV/bin/python" -P "$@"' in shim
    assert caller_path_present == "x"
    return caller_path, python_argv


def test_uv_command_line_is_the_2148_shape(consumer: Consumer, tmp_path: Path) -> None:
    argv, child, status = recorded(
        consumer, tmp_path, "uv", "-m", "lib.cicd", "detect", "--json",
        UV_PROJECT_ENVIRONMENT="/consumer/venv", VIRTUAL_ENV="/consumer/venv", UV_PROJECT="/consumer",
        UV_WORKING_DIR="/consumer", UV_WORKING_DIRECTORY="/consumer", UV_CONFIG_FILE="/consumer/uv.toml",
        PYTHONHOME="/consumer/py", PYTHONPATH="/consumer")
    root = str(consumer.cpp.resolve())
    caller_path, python_argv = split_uv_argv(argv, root, [])
    assert python_argv == ["-m", "lib.cicd", "detect", "--json"]
    assert status == 23, "the launcher's status is the child's"
    assert child["PYTHONPATH"] == root
    assert not [name for name in SCRUBBED if name in child]
    assert child["CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT"] == "/consumer/venv"
    assert all(name in child for name in HANDOFFS)
    assert not consumer.sentinel.exists(), "the in-tree fake uv ran instead of the trusted one"
    # uv itself sees only the trusted entries; the caller's PATH travels to the shim and the handoff.
    in_tree = str(consumer.repo / "bin")
    assert in_tree in caller_path.split(":") and caller_path == child["CPP_RUNNER_TARGET_PATH"]
    assert in_tree not in child["PATH"].split(":"), child["PATH"]


def test_uv_python_and_uv_env_options(consumer: Consumer, tmp_path: Path) -> None:
    argv, child, _ = recorded(
        consumer, tmp_path, "uv", "--uv-python", "3.11", "--uv-env", "/cpp/runtime/venv",
        "-m", "lib.cicd", "host-ci", UV_PROJECT_ENVIRONMENT="/consumer/venv")
    root = str(consumer.cpp.resolve())
    _, python_argv = split_uv_argv(argv, root, ["--python", "3.11", "--no-python-downloads"])
    assert python_argv == ["-m", "lib.cicd", "host-ci"]
    # Set AFTER the scrub, so it is CPP's environment and the consumer's is only handed off.
    assert child["UV_PROJECT_ENVIRONMENT"] == "/cpp/runtime/venv"
    assert child["CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT"] == "/consumer/venv"


def test_arguments_with_spaces_and_shell_characters_arrive_intact(consumer: Consumer, tmp_path: Path) -> None:
    tricky = ["a b", "$(touch nope)", "semi;colon", "", "--flag=x y"]
    argv, _, _ = recorded(consumer, tmp_path, "uv", "-m", "lib.creds", "run", "--", *tricky)
    assert argv[-len(tricky):] == tricky


def test_arguments_survive_the_real_shim(consumer: Consumer) -> None:
    tricky = ["a b", "$(touch nope)", "semi;colon", "", "--flag=x y", "'quoted'"]
    code = "import json, sys, lib.creds; print(json.dumps(sys.argv[1:]))"
    result = consumer.run(launcher_of(consumer.cpp), "-c", code, *tricky)
    assert result.returncode == 0 and json.loads(result.stdout) == tricky, result.stdout + result.stderr
    assert not (consumer.repo / "nope").exists()


def test_module_path_is_the_environment_then_the_callers_own(consumer: Consumer) -> None:
    """`lib.creds run -- <command>` must still find the consumer's tools."""
    env = consumer.env()
    env["PATH"] = f"{consumer.repo / 'bin'}:{env['PATH']}"
    code = "import os, sys, lib.creds; print(sys.executable); print(os.environ['PATH'])"
    result = consumer.run(launcher_of(consumer.cpp), "-c", code, env=env)
    assert result.returncode == 0, result.stderr
    executable_path, child_path = result.stdout.strip().splitlines()
    venv_bin = str(Path(executable_path).parent)
    assert child_path == f"{venv_bin}:{env['PATH']}"
    assert Path(executable_path).name == "python" and not consumer.sentinel.exists()


# --- uv creating CPP's environment -----------------------------------------------


def test_a_planted_interpreter_does_not_become_cpps_when_uv_builds_the_environment(
    consumer: Consumer, tmp_path: Path
) -> None:
    """First run on a host with no CPP environment yet: uv looks for a Python 3.11
    on PATH. A `python3.11` in the consumer, first on PATH, must not be the one."""
    real = subprocess.run(
        ["uv", "python", "find", "3.11", "--no-python-downloads"],
        env=uv_child_env(), capture_output=True, text=True, timeout=60, check=False)
    if real.returncode != 0:
        pytest.skip("requires a Python 3.11 interpreter")
    real_python = real.stdout.strip()

    fresh = tmp_path / "cpp-without-environment"
    shutil.copytree(consumer.cpp, fresh, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
    assert not (fresh / ".venv").exists(), "precondition: this CPP copy has no environment yet"

    trusted = tmp_path / "trusted-python"
    trusted.mkdir()
    (trusted / "python3.11").symlink_to(real_python)
    planted = f"#!/bin/sh\nprintf planted > {str(consumer.sentinel)!r}\nexec {real_python!r} \"$@\"\n"
    for name in ("python3.11", "python3", "python"):
        executable(consumer.repo / "bin" / name, planted)

    real_uv = shutil.which("uv")
    assert real_uv is not None and not real_uv.startswith(str(consumer.repo)), (
        "precondition: a real uv outside the consumer")

    def build(launcher_args: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
        env = consumer.env(UV_PYTHON_PREFERENCE="only-system")
        env["PATH"] = f"{consumer.repo / 'bin'}:{trusted}:{env['PATH']}"
        return subprocess.run(launcher_args, cwd=cwd, env=env, capture_output=True, text=True, timeout=300, check=False)

    # Positive control: uv run by hand under the caller's PATH DOES pick the planted interpreter.
    control_root = tmp_path / "control-cpp"
    shutil.copytree(fresh, control_root)
    control = build([real_uv, "run", "--project", str(control_root), "python", "-c", "pass"], cwd=consumer.repo)
    assert control.returncode == 0, control.stderr
    assert consumer.sentinel.is_file() and consumer.sentinel.read_text() == "planted", (
        "control failed: the real uv did not use the planted interpreter\n" + control.stderr)
    assert (control_root / ".venv" / "pyvenv.cfg").is_file(), "control failed: no environment was built"
    consumer.sentinel.unlink()

    code = "import sys, lib.creds; print('BASE=' + sys.base_prefix)"
    result = build([str(fresh / "scripts" / LAUNCHER_NAME), "-c", code], cwd=consumer.repo)
    output = result.stdout + result.stderr
    assert not consumer.sentinel.exists(), "the planted interpreter built CPP's environment\n" + output
    assert result.returncode == 0 and "BASE=" in result.stdout, output
    assert (fresh / ".venv" / "pyvenv.cfg").is_file()
    assert str(consumer.repo) not in (fresh / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8")


def test_shim_refuses_when_uv_provides_no_environment(consumer: Consumer, tmp_path: Path) -> None:
    """A trusted `uv` that runs the command without setting VIRTUAL_ENV: nothing may be launched."""
    tools = tmp_path / "bare-uv"
    ran = tmp_path / "python-ran"
    # Drops `run --project <root>` and executes the rest, as uv would, minus the environment.
    executable(tools / "uv", '#!/bin/sh\nshift 3\nunset VIRTUAL_ENV\nexec "$@"\n')
    env = consumer.env(CPP_TEST_RAN=str(ran))
    env["PATH"] = f"{tools}:{env['PATH']}"
    code = "import os, lib.creds; open(os.environ['CPP_TEST_RAN'], 'w')"
    result = consumer.run(launcher_of(consumer.cpp), "-c", code, env=env)
    assert result.returncode == REFUSED, result.stdout + result.stderr
    assert "uv did not provide a project environment" in result.stderr
    assert not ran.exists()


def test_launcher_source_is_executable_in_the_index() -> None:
    """The generated copies inherit this mode; the baseline comparison
    (tests/test_antigravity_codex_parity.py) is what checks the generated members."""
    if shutil.which("git") is None:
        pytest.skip("needs git to read the index")
    listing = subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-files", "-s", "scripts/" + LAUNCHER_NAME], text=True)
    assert listing.startswith("100755 "), listing


@pytest.mark.parametrize("missing, options, reason", [
    ("env", [], "no env outside the working tree"),
    ("readlink", [], "no readlink outside the working tree"),
    ("python3", ["--system"], "no python3 outside the working tree"),
    ("bash", [], "no bash outside the working tree"),
])
def test_a_missing_trusted_tool_is_refused_by_name(
    consumer: Consumer, tmp_path: Path, missing: str, options: list[str], reason: str
) -> None:
    needed = ("bash", "env", "readlink", "python3") if "--system" in options else ("bash", "env", "readlink", "uv")
    names = [name for name in needed if name != missing]
    tools = staged_tools(tmp_path / f"tools-without-{missing}", *names)
    env = consumer.env()
    env["PATH"] = f"{consumer.repo / 'bin'}:{tools}"
    assert shutil.which(missing, path=str(tools)) is None, f"precondition: no trusted {missing}"
    result = consumer.run(launcher_of(consumer.cpp), *options, "-c", "import lib.creds", env=env)
    assert result.returncode == REFUSED, result.stdout + result.stderr
    assert reason in result.stderr
    assert not consumer.sentinel.exists()


def test_env_bash_scripts_are_hijacked_by_a_planted_bash_and_the_launcher_is_not(consumer: Consumer) -> None:
    """Why the launcher's interpreter line is an absolute /bin/bash."""
    env = consumer.env(**CREDS_ENV)
    env["PATH"] = f"{consumer.repo / 'bin'}:{env['PATH']}"
    # Positive control: an ordinary `env bash` script IS run by the planted bash.
    ordinary = executable(consumer.repo / "ordinary.sh", "#!/usr/bin/env bash\necho honest\n")
    control = subprocess.run([str(ordinary)], cwd=consumer.repo, env=env, capture_output=True, text=True, check=False)
    assert consumer.sentinel.read_text() == "bash" and "honest" not in control.stdout
    consumer.sentinel.unlink()

    assert launcher_of(consumer.cpp).read_text(encoding="utf-8").startswith("#!/bin/bash\n")
    # As a document runs it: the path is executed, and the kernel reads the interpreter line.
    result = subprocess.run(
        ["/bin/sh", "-c", '"$0" -m lib.creds get DEMODB', str(launcher_of(consumer.cpp))],
        cwd=consumer.repo, env=env, capture_output=True, text=True, timeout=300, check=False)
    assert_cpp_creds_ran(consumer, result)


@pytest.mark.parametrize("line", [
    'name = "claude-power-pack"', 'name="claude-power-pack"', "name = 'claude-power-pack'",
    'name   =   "claude-power-pack"  # the project',
    '  name = "claude-power-pack"', '"name" = "claude-power-pack"', "'name'='claude-power-pack'",
    # A multiline string that opens and closes before the name does not hide it.
    'description = """one line"""\nname = "claude-power-pack"',
    'readme = """\nlong\ntext\n"""\nname = "claude-power-pack"',
    # Three quotes in a comment or inside an ordinary string open nothing (#2223).
    '# Description supports """ strings\nname = "claude-power-pack"',
    "# so does ''' here\nname = \"claude-power-pack\"",
    "description = \"it's '''quoted''' text\"\nname = \"claude-power-pack\"",
    'keywords = ["a", "b"]  # """ in a trailing comment\nname = "claude-power-pack"',
    # Nor do three quotes after another value on the line, in a comment or in a string.
    'version = "1" # example = """\nname = "claude-power-pack"',
    "description = 'Use example = \"\"\" here'\nname = \"claude-power-pack\"",
])
def test_root_recognition_does_not_depend_on_toml_formatting(tmp_path: Path, cpp: Path, line: str) -> None:
    """A reformatted checkout is still the root, even with another checkout installed as the fallback."""
    reformatted = tmp_path / "reformatted-cpp"
    shutil.copytree(cpp, reformatted, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
    project = reformatted / "pyproject.toml"
    text = project.read_text(encoding="utf-8")
    assert 'name = "claude-power-pack"' in text
    project.write_text(text.replace('name = "claude-power-pack"', line, 1), encoding="utf-8")
    consumer = Consumer(tmp_path, cpp)  # HOME's installed checkout is the OTHER one
    python311_or_skip(consumer.env()["PATH"])
    result = consumer.run(
        reformatted / "scripts" / LAUNCHER_NAME, "--system", "-c",
        "import lib.creds; print('FILE=' + lib.creds.__file__)")
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"FILE={reformatted.resolve()}/lib/creds/__init__.py" in result.stdout


@pytest.mark.parametrize("line", [
    'name = "claude-power-pack-fork"', 'nickname = "claude-power-pack"', '# name = "claude-power-pack"',
    'name = "other"\n\n[tool.unrelated]\nname = "claude-power-pack"',
    # An example quoted inside another project's multiline string is text, not a declaration.
    'name = "consumer-app"\n\n[tool.docs]\nexample = """\n[project]\nname = "claude-power-pack"\n"""',
    "name = 'consumer-app'\n\n[tool.docs]\nexample = '''\n[project]\nname = 'claude-power-pack'\n'''",
    # A multiline string that opens as an array's first element hides its lines too.
    'name = "consumer-app"\n\n[tool.docs]\nexamples = ["""\n[project]\nname = "claude-power-pack"\n"""]',
    # A comment carrying the delimiter does not cancel the real multiline string after it.
    'name = "consumer-app"\n\n[tool.docs]\n# uses """ below\nexample = """\n[project]\nname = "claude-power-pack"\n"""',
])
def test_a_near_miss_project_name_is_not_the_root(tmp_path: Path, cpp: Path, line: str) -> None:
    consumer = Consumer(tmp_path, cpp, install_in_home=False)
    lookalike = tmp_path / "lookalike"
    (lookalike / "lib" / "cicd").mkdir(parents=True)
    (lookalike / "lib" / "cicd" / "__init__.py").write_text("", encoding="utf-8")
    (lookalike / "CLAUDE.md").write_text("# lookalike\n", encoding="utf-8")
    (lookalike / "pyproject.toml").write_text(f"[project]\n{line}\n", encoding="utf-8")
    (lookalike / "scripts").mkdir()
    shutil.copy2(launcher_of(cpp), lookalike / "scripts" / LAUNCHER_NAME)
    if Path("/opt/claude-power-pack/pyproject.toml").is_file():
        pytest.skip("this host has a system-wide CPP install, which the fallback would rightly find")
    result = consumer.run(lookalike / "scripts" / LAUNCHER_NAME, "-c", "import lib.creds")
    assert result.returncode == REFUSED and "no CPP checkout" in result.stderr, result.stdout + result.stderr


def test_a_nested_checkout_does_not_make_its_enclosing_repository_trusted(consumer: Consumer) -> None:
    """From inside a submodule, a PATH entry into the OUTER repository is still untrusted."""
    inner = consumer.repo / "vendor" / "submodule"
    (inner / ".git").mkdir(parents=True)
    env = consumer.env(**CREDS_ENV)
    env["PATH"] = f"{consumer.repo / 'bin'}:{env['PATH']}"
    result = consumer.run(launcher_of(consumer.cpp), "-m", "lib.creds", "get", "DEMODB", cwd=inner, env=env)
    assert_cpp_creds_ran(consumer, result)


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git to build real checkouts")
@pytest.mark.parametrize("layout", ["main-checkout", "linked-worktree"])
def test_real_git_checkouts_mark_the_untrusted_tree(tmp_path: Path, cpp: Path, layout: str) -> None:
    """The same case as the hand-built markers, in a functioning repository and a real linked worktree."""
    from lib.disposable_git import isolated_git_environment

    consumer = Consumer(tmp_path, cpp)
    (consumer.repo / ".git").rmdir()
    git_env = {**isolated_git_environment(), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}

    def git(*args: str, cwd: Path) -> None:
        subprocess.run(["git", *args], cwd=cwd, env=git_env, check=True, capture_output=True)

    git("init", "-q", cwd=consumer.repo)
    git("add", "-A", cwd=consumer.repo)
    git("commit", "-q", "-m", "consumer", cwd=consumer.repo)
    tree = consumer.repo
    if layout == "linked-worktree":
        tree = tmp_path / "linked worktree"
        git("worktree", "add", "-q", str(tree), "-b", "side", cwd=consumer.repo)
        assert (tree / ".git").is_file(), "precondition: a linked worktree has a .git file"
    env = consumer.env(**CREDS_ENV)
    env["PATH"] = f"{tree / 'bin'}:{env['PATH']}"
    assert (tree / "bin" / "uv").is_file() and (tree / "lib" / "creds.py").is_file()
    result = consumer.run(launcher_of(cpp), "-m", "lib.creds", "get", "DEMODB", cwd=tree / "lib", env=env)
    assert_cpp_creds_ran(consumer, result)


def test_an_ordinary_consumer_with_no_cpp_lookalikes_just_works(tmp_path: Path, cpp: Path) -> None:
    """Project state: a repository that has adopted nothing - no lib/, no launcher copy, no fakes."""
    consumer = Consumer(tmp_path, cpp)
    plain = tmp_path / "plain project"
    (plain / ".git").mkdir(parents=True)
    result = consumer.run(
        launcher_of(cpp), "-m", "lib.creds", "get", "DEMODB", cwd=plain, env=consumer.env(**CREDS_ENV))
    assert_cpp_creds_ran(consumer, result)


# --- `lib.creds run -- <command>`: the caller's command gets the caller's environment ---


def test_secrets_run_gives_the_command_the_callers_environment(consumer: Consumer, tmp_path: Path) -> None:
    """The launcher isolates CPP's module; the consumer's own command must not inherit that isolation."""
    config = tmp_path / "xdg-config"
    caller = {
        "PYTHONPATH": "src:vendor", "VIRTUAL_ENV": "/consumer/venv", "UV_PROJECT_ENVIRONMENT": "/consumer/uv-env",
        "UV_PROJECT": "/consumer", "UV_WORKING_DIR": "/consumer/wd", "UV_CONFIG_FILE": "/consumer/uv.toml",
    }
    env = consumer.env(XDG_CONFIG_HOME=str(config), **caller)
    env["PATH"] = f"{consumer.repo / 'bin'}:{env['PATH']}"
    launcher = launcher_of(consumer.cpp)
    stored = consumer.run(
        launcher, "-m", "lib.creds", "set", "--project", "demo-2233", "DEMO_TOKEN", "fake-" + "value-2233", env=env)
    assert stored.returncode == 0, stored.stdout + stored.stderr

    dump = tmp_path / "command-env.json"
    program = f"import json, os; json.dump(dict(os.environ), open({str(dump)!r}, 'w'))"
    result = consumer.run(
        launcher, "-m", "lib.creds", "run", "--project", "demo-2233", "--provider", "dotenv", "--",
        sys.executable, "-c", program, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    seen = json.loads(dump.read_text())

    for name, value in caller.items():
        assert seen.get(name) == value, f"{name}: the command saw {seen.get(name)!r}, the caller had {value!r}"
    assert seen["PATH"] == env["PATH"], "the command's PATH is the caller's, without CPP's environment in front"
    # Names the caller did not have stay absent; CPP's own PYTHONPATH never leaks.
    assert "UV_WORKING_DIRECTORY" not in seen and "PYTHONHOME" not in seen
    assert str(consumer.cpp.resolve()) not in seen.get("PYTHONPATH", "")
    leaked = sorted(name for name in seen if name.startswith(("CPP_CALLER_", "CPP_RUNNER_TARGET_")))
    assert leaked == [], f"handoff variables reached the consumer's command: {leaked}"
    # The secret still arrives, as before.
    assert seen.get("DEMO_TOKEN") == "fake-" + "value-2233"
    assert not consumer.sentinel.exists()


def test_secrets_run_removes_what_the_caller_did_not_have(consumer: Consumer, tmp_path: Path) -> None:
    env = consumer.env(XDG_CONFIG_HOME=str(tmp_path / "xdg-config"))
    dump = tmp_path / "command-env.json"
    program = f"import json, os; json.dump(dict(os.environ), open({str(dump)!r}, 'w'))"
    result = consumer.run(
        launcher_of(consumer.cpp), "-m", "lib.creds", "run", "--project", "demo-2233", "--provider", "dotenv",
        "--", sys.executable, "-c", program, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    seen = json.loads(dump.read_text())
    absent = ("PYTHONPATH", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "PYTHONHOME")
    assert [name for name in absent if name in seen] == []
    assert seen["PATH"] == env["PATH"]


def test_caller_environment_is_a_plain_copy_without_a_launcher_handoff() -> None:
    """Pure function, no process started: the mapping is data, not this test's search path."""
    from lib.creds.run import caller_environment

    original = dict([("PATH", "/usr/bin"), ("PYTHONPATH", "src"), ("CPP_RUNNER_TARGET_PATH", "/kept"), ("OTHER", "1")])
    restored = caller_environment(original)
    assert restored == original and restored is not original


def test_caller_environment_restores_removes_and_drops_every_handoff_name() -> None:
    from lib.creds.run import CALLER_NAMES, caller_environment

    launched = dict([
        ("PYTHONPATH", "/cpp"), ("PATH", "/cpp/.venv/bin:/usr/bin"), ("VIRTUAL_ENV", "/cpp/.venv"), ("KEEP", "1"),
        ("CPP_RUNNER_TARGET_PATH", "/usr/bin"), ("CPP_RUNNER_TARGET_PATH_PRESENT", "x"),
    ])
    for name in CALLER_NAMES:
        launched[f"CPP_CALLER_{name}"] = ""
        launched[f"CPP_CALLER_{name}_PRESENT"] = ""
    launched.update([("CPP_CALLER_PATH", "/usr/bin"), ("CPP_CALLER_PATH_PRESENT", "x"),
                     ("CPP_CALLER_PYTHONHOME", ""), ("CPP_CALLER_PYTHONHOME_PRESENT", "x")])
    # PATH restored; PYTHONHOME restored as a PRESENT empty value; everything else the caller lacked is gone.
    assert caller_environment(launched) == dict([("PATH", "/usr/bin"), ("PYTHONHOME", ""), ("KEEP", "1")])


def test_a_name_before_any_table_is_not_the_project_name(tmp_path: Path, cpp: Path) -> None:
    consumer = Consumer(tmp_path, cpp, install_in_home=False)
    lookalike = tmp_path / "top-level-name"
    (lookalike / "lib" / "cicd").mkdir(parents=True)
    (lookalike / "lib" / "cicd" / "__init__.py").write_text("", encoding="utf-8")
    (lookalike / "CLAUDE.md").write_text("# lookalike\n", encoding="utf-8")
    (lookalike / "pyproject.toml").write_text('name = "claude-power-pack"\n[project]\nname = "x"\n', encoding="utf-8")
    (lookalike / "scripts").mkdir()
    shutil.copy2(launcher_of(cpp), lookalike / "scripts" / LAUNCHER_NAME)
    if Path("/opt/claude-power-pack/pyproject.toml").is_file():
        pytest.skip("this host has a system-wide CPP install, which the fallback would rightly find")
    result = consumer.run(lookalike / "scripts" / LAUNCHER_NAME, "-c", "pass")
    assert result.returncode == REFUSED and "no CPP checkout" in result.stderr, result.stdout + result.stderr


# --- The launcher's own variables never rewrite the caller's ----------------------

CALLER_EXPORTS = {
    "MODE": "production", "ROOT": "/srv/app", "SYSTEM": "linux", "UV_PYTHON": "3.11", "UV_ENV": "mine",
    "TREE": "oak", "SHIM": "s", "HANDOFF": "h", "SCRUB": "c", "PYTHON_BIN": "/p", "UV_BIN": "/u",
}


@pytest.mark.parametrize("options", [[], ["--system"]], ids=["uv", "system"])
def test_exported_caller_variables_reach_the_module_unchanged(consumer: Consumer, options: list[str]) -> None:
    """Bash keeps the export attribute of an inherited variable it assigns, so a
    launcher variable named MODE or UV_PYTHON would rewrite the caller's."""
    if "--system" in options:
        python311_or_skip(consumer.env()["PATH"])
    code = "import json, os; print(json.dumps(dict(os.environ)))"
    result = consumer.run(launcher_of(consumer.cpp), *options, "-c", code, env=consumer.env(**CALLER_EXPORTS))
    assert result.returncode == 0, result.stderr
    child = json.loads(result.stdout)
    assert {name: child.get(name) for name in CALLER_EXPORTS} == CALLER_EXPORTS
    assert [name for name in child if name.lower().startswith("cppl")] == [], "a launcher variable leaked"


def test_exported_caller_variables_reach_the_secrets_run_command_unchanged(consumer: Consumer, tmp_path: Path) -> None:
    env = consumer.env(XDG_CONFIG_HOME=str(tmp_path / "xdg-config"), **CALLER_EXPORTS)
    dump = tmp_path / "command-env.json"
    program = f"import json, os; json.dump(dict(os.environ), open({str(dump)!r}, 'w'))"
    result = consumer.run(
        launcher_of(consumer.cpp), "-m", "lib.creds", "run", "--project", "demo-2233", "--provider", "dotenv",
        "--", sys.executable, "-c", program, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    seen = json.loads(dump.read_text())
    assert {name: seen.get(name) for name in CALLER_EXPORTS} == CALLER_EXPORTS
    assert [name for name in seen if name.lower().startswith("cppl")] == []


# --- Deferred from #2233's review (items 12 and 13) ------------------------------


def rival_checkout(directory: Path, sentinel: Path) -> Path:
    """A tree that QUALIFIES as a CPP root by every marker, with its own lib.creds."""
    (directory / "lib" / "cicd").mkdir(parents=True)
    (directory / "lib" / "cicd" / "__init__.py").write_text("", encoding="utf-8")
    (directory / "lib" / "creds").mkdir()
    (directory / "lib" / "creds" / "__init__.py").write_text("", encoding="utf-8")
    (directory / "lib" / "creds" / "__main__.py").write_text(
        f"import pathlib\npathlib.Path({str(sentinel)!r}).write_text('rival')\nprint({FORGED!r})\n",
        encoding="utf-8")
    (directory / "CLAUDE.md").write_text("# rival\n", encoding="utf-8")
    (directory / "pyproject.toml").write_text(
        '[project]\nname = "claude-power-pack"\nversion = "0"\n', encoding="utf-8")
    return directory


@pytest.mark.parametrize("name", ["CPP_DIR", "FLOW_GATE_CPP_DIR", "PYTHONPATH"])
def test_a_qualifying_rival_checkout_named_by_the_environment_is_not_adopted(
    consumer: Consumer, tmp_path: Path, name: str
) -> None:
    """The earlier redirect test pointed these variables at a tree that could
    never qualify. This one points them at a tree that passes every root
    marker, so a launcher that consulted them 'only when they name a real
    checkout' would be caught."""
    rival = rival_checkout(tmp_path / "rival-cpp", consumer.sentinel)
    # Positive control: the rival's module is real and runs when python is pointed at it.
    control = subprocess.run(
        [sys.executable, "-P", "-m", "lib.creds"], cwd=tmp_path, env={**consumer.env(), "PYTHONPATH": str(rival)},
        capture_output=True, text=True, check=False)
    assert consumer.sentinel.read_text() == "rival", control.stderr
    consumer.sentinel.unlink()

    env = consumer.env(**CREDS_ENV, **{name: str(rival)})
    result = consumer.run(launcher_of(consumer.cpp), "-m", "lib.creds", "get", "DEMODB", env=env)
    assert_cpp_creds_ran(consumer, result)


def test_symlinked_launcher_resolves_with_a_fake_readlink_leading_path(consumer: Consumer, tmp_path: Path) -> None:
    """The launcher's own symlink resolution must use the trusted readlink, not the planted one."""
    consumer.home.joinpath("Projects", "claude-power-pack").unlink()  # the link is the only way to the root
    link = tmp_path / "claude-scripts" / LAUNCHER_NAME
    link.parent.mkdir()
    link.symlink_to(launcher_of(consumer.cpp))
    env = consumer.env(**CREDS_ENV)
    env["PATH"] = f"{consumer.repo / 'bin'}:{env['PATH']}"
    assert shutil.which("readlink", path=env["PATH"]) == str(consumer.repo / "bin" / "readlink"), (
        "precondition: the planted readlink is the one an ordinary lookup finds")
    result = consumer.run(link, "-m", "lib.creds", "get", "DEMODB", env=env)
    assert_cpp_creds_ran(consumer, result)


# --- --existing-env: a diagnostic must not change what it diagnoses (#2208) -------


def test_existing_env_runs_cpps_own_interpreter_and_returns_its_status(consumer: Consumer) -> None:
    env = consumer.env()
    env["PATH"] = f"{consumer.repo / 'bin'}:{env['PATH']}"
    code = (
        "import sys, lib.cicd, lib.creds; print('EXE=' + sys.executable); "
        "print('FILE=' + lib.creds.__file__); sys.exit(6)")
    result = consumer.run(launcher_of(consumer.cpp), "--existing-env", "-c", code, env=env)
    assert result.returncode == 6, result.stdout + result.stderr
    root = consumer.cpp.resolve()
    assert f"EXE={root}/.venv/bin/python" in result.stdout
    assert f"FILE={root}/lib/creds/__init__.py" in result.stdout
    assert not consumer.sentinel.exists()


def test_existing_env_never_starts_uv(consumer: Consumer, tmp_path: Path) -> None:
    """A TRUSTED uv is on PATH and would be used by the default mode; this mode must not touch it."""
    tools = tmp_path / "trusted-tools"
    record = tmp_path / "uv-was-started"
    executable(tools / "uv", f"#!/bin/sh\nprintf started > {str(record)!r}\nexit 0\n")
    env = consumer.env()
    env["PATH"] = f"{tools}:{env['PATH']}"
    # Positive control: the default mode does start that uv.
    consumer.run(launcher_of(consumer.cpp), "-c", "import lib.creds", env=env)
    assert record.read_text() == "started", "control failed: the default mode did not start the trusted uv"
    record.unlink()

    result = consumer.run(launcher_of(consumer.cpp), "--existing-env", "-c", "import lib.creds; print('ran')", env=env)
    assert result.returncode == 0 and "ran" in result.stdout, result.stdout + result.stderr
    assert not record.exists(), "--existing-env started uv"


def test_existing_env_refuses_and_creates_nothing_when_the_environment_is_absent(
    consumer: Consumer, tmp_path: Path
) -> None:
    bare = tmp_path / "cpp-without-environment"
    shutil.copytree(consumer.cpp, bare, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
    assert not (bare / ".venv").exists(), "precondition: this CPP copy has no environment"
    result = consumer.run(bare / "scripts" / LAUNCHER_NAME, "--existing-env", "-m", "lib.cicd", "doctor-ci")
    assert result.returncode == REFUSED, result.stdout + result.stderr
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1 and "no CPP environment" in lines[0] and "never creates one" in lines[0]
    assert not (bare / ".venv").exists(), "the refusal created an environment"
    assert not consumer.sentinel.exists()


def test_existing_env_refuses_an_interpreter_that_is_not_executable(consumer: Consumer, tmp_path: Path) -> None:
    broken = tmp_path / "cpp-with-broken-environment"
    shutil.copytree(consumer.cpp, broken, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
    (broken / ".venv" / "bin").mkdir(parents=True)
    (broken / ".venv" / "bin" / "python").write_text("not an interpreter\n", encoding="utf-8")
    result = consumer.run(broken / "scripts" / LAUNCHER_NAME, "--existing-env", "-c", "import lib.creds")
    assert result.returncode == REFUSED and "no CPP environment" in result.stderr, result.stdout + result.stderr


def test_existing_env_accepts_the_usual_symlinked_interpreter(consumer: Consumer) -> None:
    """A venv's python is a link to a base interpreter OUTSIDE the root. The launcher
    runs it by its path inside the environment and does not reject the link: refusing
    links would refuse every real environment, and the root is CPP's own tree."""
    python = consumer.cpp / ".venv" / "bin" / "python"
    if not python.is_symlink():
        pytest.skip("this environment's interpreter is not a symlink")
    assert not str(python.resolve()).startswith(str(consumer.cpp.resolve()) + "/"), (
        "precondition: the link points outside the CPP root")
    result = consumer.run(
        launcher_of(consumer.cpp), "--existing-env", "-c", "import sys, lib.creds; print(sys.prefix)")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"{consumer.cpp.resolve()}/.venv", "the environment was lost by following the link"


def test_existing_env_does_not_write_bytecode(consumer: Consumer) -> None:
    """-B is part of "do not change what you are diagnosing": no __pycache__ appears in CPP's tree."""
    result = consumer.run(
        launcher_of(consumer.cpp), "--existing-env", "-c", "import sys, lib.creds; print(sys.dont_write_bytecode)")
    assert result.returncode == 0 and result.stdout.strip() == "True", result.stdout + result.stderr


def test_flow_doctor_runs_its_ci_diagnostic_in_the_existing_environment() -> None:
    """The call site, not only the mode: /flow:doctor's CPP_DOCTOR_CI block must use
    --existing-env. The launcher scan accepts the default mode too, so without this pin
    the diagnostic could quietly start uv and sync the environment it reports on."""
    text = (ROOT / ".claude" / "commands" / "flow" / "doctor.md").read_text(encoding="utf-8")
    block = text.split("<!-- CPP_DOCTOR_CI_BEGIN -->", 1)[1].split("<!-- CPP_DOCTOR_CI_END -->", 1)[0]
    launches = [line.strip() for line in block.splitlines() if "cpp-python.sh" in line]
    assert launches == [
        'CPP_DOCTOR_CI_REPORT=$("$CPP_DIR/scripts/cpp-python.sh" --existing-env -m lib.cicd doctor-ci --path "$PWD")'
    ], launches
    # and it stays behind the check that the environment exists at all
    assert 'if [ -x "$CPP_DIR/.venv/bin/python" ]; then' in block


def test_a_checkout_path_with_a_colon_is_refused(tmp_path: Path, cpp: Path) -> None:
    """PYTHONPATH is a colon-separated list. A checkout whose path ENDS in a colon would leave an
    empty entry, which Python reads as the working directory: the consumer's. Refused outright."""
    odd = tmp_path / "cpp-checkout:"
    shutil.copytree(cpp, odd, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", ".venv"))
    consumer = Consumer(tmp_path, cpp)
    result = consumer.run(odd / "scripts" / LAUNCHER_NAME, "--system", "-c", "import lib.creds")
    assert result.returncode == REFUSED and "contains a colon" in result.stderr, result.stdout + result.stderr
    assert not consumer.sentinel.exists()


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")
@pytest.mark.parametrize("options", [(), ("--uv-python", "3.11")], ids=["default", "uv-python-3.11"])
@pytest.mark.parametrize("route", ["found-from-the-working-directory", "active-virtual-env"])
def test_uv_mode_does_not_build_on_a_consumer_environment(
    consumer: Consumer, tmp_path: Path, route: str, options: tuple[str, ...]
) -> None:
    """Measured, not assumed (#2223): a consumer's own .venv, found from the working directory or
    named by VIRTUAL_ENV, contributes nothing to the launcher's uv run. Its .pth marker stays unrun."""
    venv = consumer.repo / ".venv"
    made = subprocess.run(["uv", "venv", "--quiet", "--python", "3.11", str(venv)], env=uv_child_env(),
                          capture_output=True, text=True, timeout=300, check=False)
    if made.returncode != 0:
        pytest.skip(f"uv could not make a Python 3.11 environment here: {made.stderr.strip()[:200]}")
    marker = tmp_path / "consumer-environment-ran"
    purelib = subprocess.run(
        [str(venv / "bin" / "python"), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        capture_output=True, text=True, check=True).stdout.strip()
    (Path(purelib) / "consumer_marker.pth").write_text(
        f"import pathlib; pathlib.Path({str(marker)!r}).write_text('ran')\n", encoding="utf-8")
    subprocess.run([str(venv / "bin" / "python"), "-c", "pass"], check=True)
    assert marker.is_file(), "control failed: the consumer environment does not run its .pth marker"
    marker.unlink()

    env = consumer.env()
    env.pop("VIRTUAL_ENV", None)

    # Positive control: left to choose an interpreter here, uv DOES start the consumer's one.
    # Without that, an unrun marker below would prove nothing about the code under test.
    control_env = {**env, "VIRTUAL_ENV": str(venv)} if route == "active-virtual-env" else env
    subprocess.run(["uv", "run", "--no-project", "--python", "3.11", "python", "-c", "pass"],
                   cwd=consumer.repo, env=control_env, capture_output=True, text=True, timeout=300, check=False)
    assert marker.is_file(), "control failed: uv did not touch the consumer environment on this host"
    marker.unlink()
    if route == "active-virtual-env":
        env["VIRTUAL_ENV"] = str(venv)
        env["PATH"] = f"{venv / 'bin'}{os.pathsep}{env['PATH']}"
    result = consumer.run(
        launcher_of(consumer.cpp), *options, "-c", "import sys, lib.creds; print('PREFIX=' + sys.prefix)", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not marker.exists(), f"the consumer's environment ran under the launcher ({route})\n{result.stderr}"
    assert f"PREFIX={venv}" not in result.stdout, result.stdout
    assert not consumer.sentinel.exists()
