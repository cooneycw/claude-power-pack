"""Hermetic present/absent cases for cpp-harness-probe.py (#2111, #2110).

Presence comes only from fake binaries on a private PATH and named
environment variables; nothing here reads what the test host has installed.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.isolated_env import ISOLATED_PATH, stage_python3
from tests.test_copilot import fake_gateway  # noqa: F401,F811 - pytest fixture

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "scripts" / "cpp-harness-probe.py"
INIT_DOC = ROOT / ".claude/commands/cpp/init.md"

# harness -> (binary the probe looks for, the name its absent line carries)
HARNESSES = {
    "codex": ("codex", "codex"),
    "qwen": ("qwen", "qwen"),
    "gemma": ("opencode", "opencode"),
    "agy": ("agy", "agy"),
    "copilot": ("claude", "copilot-gateway"),
}
URL_CANARY = "PATHCANARY7f3a"
QUERY_CANARY = "QUERYCANARY91bc"
TOKEN_CANARY = "TOKENCANARY55de"


def fake_bin(directory: Path, name: str, version: str = "1.2.3") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(f"#!/bin/sh\necho '{name} {version}'\n")
    path.chmod(0o755)
    return path


def hermetic_env(tmp_path: Path, bin_dir: Path, **extra: str) -> dict[str, str]:
    bin_dir.mkdir(parents=True, exist_ok=True)
    env = {"PATH": str(bin_dir), "HOME": str(tmp_path / "home"), "LANG": "C.UTF-8"}
    env.update(extra)
    # Precondition: no harness binary is reachable except one the fixture itself planted.
    assert all(shutil.which(name, path=env["PATH"]) in (None, str(bin_dir / name))
               for name in ("agy", "codex", "qwen", "opencode", "claude")), "only fixture harness binaries"
    return env


def probe(env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # binary-guard: allow runs the repo probe with sys.executable only
        [sys.executable, str(PROBE), *args], env=env, capture_output=True, text=True, timeout=20,
    )


@pytest.mark.parametrize("harness", sorted(HARNESSES))
def test_absent_harness_is_a_clean_supported_outcome(tmp_path, harness):
    binary, label = HARNESSES[harness]
    bin_dir = tmp_path / "bin"
    env = hermetic_env(tmp_path, bin_dir)
    assert not (bin_dir / binary).exists(), "precondition: the harness binary must be absent"
    result = probe(env, "detect", harness)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert f"HARNESS_PROBE: absent {label}" in lines
    assert any(line.startswith("HARNESS_INSTALL: ") for line in lines)


def test_absent_agy_shows_guidance_and_never_runs_an_installer(tmp_path):
    bin_dir = tmp_path / "bin"
    marker = tmp_path / "installer-ran"
    for tool in ("curl", "wget", "npm", "npx", "sh", "bash"):
        fake = bin_dir / tool
        bin_dir.mkdir(parents=True, exist_ok=True)
        # Shell redirection, not `touch`: the private PATH holds only these fakes.
        fake.write_text(f"#!/bin/sh\n: > '{marker}'\n")
        fake.chmod(0o755)
    env = hermetic_env(tmp_path, bin_dir)
    assert not (bin_dir / "agy").exists()
    # Precondition: a fake installer, once invoked, does leave the marker.
    subprocess.run([str(bin_dir / "npm")], env=env, check=True)  # binary-guard: allow runs a fixture-owned fake
    assert marker.exists(), "the marker fixture must be able to record an invocation"
    marker.unlink()
    result = probe(env, "detect", "agy")
    assert "HARNESS_PROBE: absent agy" in result.stdout.splitlines()
    assert_real_agy_guidance(result.stdout)
    assert not marker.exists(), "the probe must never run a vendor installer"


@pytest.mark.parametrize("harness", sorted(HARNESSES))
def test_present_harness_reports_present_from_a_fake_binary(tmp_path, harness):
    binary, label = HARNESSES[harness]
    bin_dir = tmp_path / "bin"
    fake_bin(bin_dir, binary)
    extra = {}
    if harness == "copilot":
        extra = {"ANTHROPIC_BASE_URL": "https://gateway.example.invalid", "ANTHROPIC_AUTH_TOKEN": "x"}
    result = probe(hermetic_env(tmp_path, bin_dir, **extra), "detect", harness)
    assert result.returncode == 0, result.stdout + result.stderr
    assert any(line.startswith(f"HARNESS_PROBE: present {label}") for line in result.stdout.splitlines())


def test_present_harness_reports_its_version_and_survives_undecodable_output(tmp_path):
    bin_dir = tmp_path / "bin"
    fake_bin(bin_dir, "codex", "9.8.7")
    bad = bin_dir / "qwen"
    bad.write_bytes(b"#!/bin/sh\nprintf '\\377\\376 qwen\\n'\n")
    bad.chmod(0o755)
    env = hermetic_env(tmp_path, bin_dir)
    env["PATH"] = f"{bin_dir}{os.pathsep}{ISOLATED_PATH}"
    assert shutil.which("codex", path=env["PATH"]) == str(bin_dir / "codex"), "precondition: the fixture codex"
    assert probe(env, "detect", "codex").stdout.splitlines()[0] == "HARNESS_PROBE: present codex codex 9.8.7"
    result = probe(env, "detect", "qwen")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0].startswith("HARNESS_PROBE: present qwen ")


@pytest.mark.parametrize("missing", ["ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "claude"])
def test_copilot_gateway_needs_claude_and_both_names(tmp_path, missing):
    bin_dir = tmp_path / "bin"
    if missing != "claude":
        fake_bin(bin_dir, "claude")
    extra = {"ANTHROPIC_BASE_URL": "https://gateway.example.invalid", "ANTHROPIC_AUTH_TOKEN": "x"}
    extra.pop(missing, None)
    result = probe(hermetic_env(tmp_path, bin_dir, **extra), "detect", "copilot")
    assert "HARNESS_PROBE: absent copilot-gateway" in result.stdout.splitlines()


def test_copilot_set_but_empty_names_still_count_as_present(tmp_path):
    """Presence is `name in os.environ`; the probe never inspects a value."""
    bin_dir = tmp_path / "bin"
    fake_bin(bin_dir, "claude")
    env = hermetic_env(tmp_path, bin_dir, ANTHROPIC_BASE_URL="", ANTHROPIC_AUTH_TOKEN="")
    result = probe(env, "detect", "copilot")
    assert any(line.startswith("HARNESS_PROBE: present copilot-gateway") for line in result.stdout.splitlines())


def _extract(start: str, end: str) -> str:
    text = INIT_DOC.read_text()
    assert start in text and end in text, f"init.md must carry {start}..{end}"
    return text.split(start, 1)[1].split(end, 1)[0]


def _copilot_block_env(tmp_path: Path, url: str, *, real_checkout: bool = False) -> tuple[dict[str, str], Path]:
    """The block runs the checkout's own copilot-run.py (#2111 review), never a
    copy under HOME. A fixture checkout holds the real probe and a call-recording
    stand-in runner; HOME holds a foreign runner that must never be executed."""
    bin_dir = tmp_path / "bin"
    fake_bin(bin_dir, "claude")
    for tool in ("python3", "sh", "cat", "touch", "printf", "echo"):
        found = next((Path(p) / tool for p in os.environ.get("PATH", "").split(os.pathsep)
                      if (Path(p) / tool).is_file()), None)
        if found is not None and not (bin_dir / tool).exists():
            (bin_dir / tool).symlink_to(found)
    home = tmp_path / "home"
    foreign = home / ".claude/scripts"
    foreign.mkdir(parents=True)
    foreign_marker = tmp_path / "foreign-runner-ran"
    (foreign / "copilot-run.py").write_text(f"open({str(foreign_marker)!r}, 'w').write('ran')\n")
    calls = tmp_path / "status-calls"
    if real_checkout:
        checkout = ROOT
    else:
        checkout = tmp_path / "checkout"
        (checkout / "scripts").mkdir(parents=True)
        (checkout / "scripts/cpp-harness-probe.py").write_text(PROBE.read_text())
        (checkout / "scripts/copilot-run.py").write_text(
            "import sys\n"
            f"open({str(calls)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "print('COPILOT_STATUS: ready')\n"
        )
    env = hermetic_env(tmp_path, bin_dir, ANTHROPIC_BASE_URL=url, ANTHROPIC_AUTH_TOKEN=TOKEN_CANARY,
                       CPP_DIR=str(checkout), CPP_CAPABILITIES_JSON=json.dumps(["copilot"]))
    env["HOME"] = str(home)
    env["FOREIGN_MARKER"] = str(foreign_marker)
    return env, calls


def _run_copilot_block(env: dict[str, str]) -> subprocess.CompletedProcess:
    block = _extract("# CPP_COPILOT_EXEC_BEGIN", "# CPP_COPILOT_EXEC_END")
    return subprocess.run(  # binary-guard: allow bash runs the extracted init block
        ["/bin/bash", "-c", block], env=env, capture_output=True, text=True, timeout=30,
    )


@pytest.mark.parametrize("url", [
    "https://gw.example.invalid/" + URL_CANARY + "?k=" + QUERY_CANARY,
    "http://127.0.0.1:4141/" + URL_CANARY,
    "http://gw.example.invalid/" + URL_CANARY + "?k=" + QUERY_CANARY,
], ids=["https", "loopback", "other"])
def test_init_copilot_block_never_contacts_the_gateway(tmp_path, url):
    """#2111 narrowing (pass 6): /cpp:init records a configured gateway as present and
    copilot-status as skipped, whatever the endpoint; no runner (checkout or HOME copy) is run and
    no value is echoed. /copilot:status is how the user verifies the gateway."""
    env, calls = _copilot_block_env(tmp_path, url)
    result = _run_copilot_block(env)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert not calls.exists(), "/cpp:init must not run the gateway status check"
    assert not Path(env["FOREIGN_MARKER"]).exists(), "a runner under HOME must never be executed"
    assert "run /copilot:status to check it" in output
    for canary in (URL_CANARY, QUERY_CANARY, TOKEN_CANARY):
        assert canary not in output
    assert _block_rows(result) == {"copilot-gateway": "already", "copilot-status": "skipped"}


def test_copilot_canaries_never_reach_probe_output_or_receipt(tmp_path):
    bin_dir = tmp_path / "bin"
    fake_bin(bin_dir, "claude")
    url = "https://gw.example.invalid/" + URL_CANARY + "?k=" + QUERY_CANARY
    env = hermetic_env(tmp_path, bin_dir, ANTHROPIC_BASE_URL=url, ANTHROPIC_AUTH_TOKEN=TOKEN_CANARY)
    seen = probe(env, "detect", "copilot").stdout
    project = tmp_path / "project"
    steps = [{"step": s, "outcome": "installed"} for s in
             ("commands", "stash-guard", "scripts", "permission-profile", "copilot-gateway")]
    write = subprocess.run(  # binary-guard: allow explicit --revision bypasses git
        [sys.executable, str(ROOT / "scripts/cpp-install-receipt.py"), "write", "--project-dir", str(project),
         "--revision", "a" * 40, "--capabilities", json.dumps(["copilot"]), "--profile", "Standard",
         "--offered-steps", json.dumps([s["step"] for s in steps])],
        input=json.dumps(steps), env=env, capture_output=True, text=True, timeout=20,
    )
    assert write.returncode == 0, write.stdout + write.stderr
    seen += write.stdout + write.stderr + (project / ".claude/cpp-install.json").read_text()
    for canary in (URL_CANARY, QUERY_CANARY, TOKEN_CANARY):
        assert canary not in seen


def test_init_copilot_block_with_an_empty_base_url_skips_status_without_asking(tmp_path):
    env, calls = _copilot_block_env(tmp_path, "")
    result = _run_copilot_block(env)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert not calls.exists()
    assert "COPILOT_ENDPOINT_SKIPPED" not in output
    assert '"copilot-status", "outcome": "skipped"' in output


def _block_rows(result: subprocess.CompletedProcess) -> dict[str, str]:
    output = result.stdout + result.stderr
    rows = json.loads(next(line.split(": ", 1)[1] for line in output.splitlines()
                           if line.startswith("CPP_INSTALL_STEP_RESULTS: ")))
    return {row["step"]: row["outcome"] for row in rows}


def test_init_copilot_block_records_an_absent_gateway(tmp_path):
    env, calls = _copilot_block_env(tmp_path, "https://gw.example.invalid")
    del env["ANTHROPIC_AUTH_TOKEN"]
    result = _run_copilot_block(env)
    assert "HARNESS_PROBE: absent copilot-gateway" in result.stdout
    assert _block_rows(result) == {"copilot-gateway": "absent", "copilot-status": "skipped"}
    assert not calls.exists() and not Path(env["FOREIGN_MARKER"]).exists()


MCP_STATE = ROOT / "scripts" / "cpp-mcp-state.py"


@pytest.mark.parametrize(("agy", "config_dir", "skills_only", "wanted"), [
    ("executable", False, False, True),
    ("probe-fails", True, True, "unverified"),
    ("non-executable", False, False, False),
    ("absent", True, False, False),
    ("absent", True, True, True),
    ("absent", False, True, False),
    ("absent", False, False, False),
])
def test_step_3c_writes_agy_mcp_only_for_a_present_cli_or_explicit_skills_only(tmp_path, agy, config_dir,
                                                                               skills_only, wanted):
    """#2111 review: the whole production Step 3c AGY branch, run with the real MCP routines and a
    private HOME. A leftover ~/.gemini/config with agy absent gets no AGY MCP writes, and "agy
    present" is the probe's definition: a non-executable `agy` on PATH reads absent (pass 2 H5)."""
    branch = _extract("# CPP_MCP_AGY_GATE_BEGIN", "# CPP_MCP_AGY_GATE_END")
    assert 'if [ "$AGY_MCP" = register ]; then' in branch and "command -v agy" not in branch
    home, bin_dir, scratch = tmp_path / "home", tmp_path / "bin", tmp_path / "mcp-tmp"
    home.mkdir()
    scratch.mkdir()
    bin_dir.mkdir()
    cpp_dir = ROOT
    if agy == "probe-fails":
        # A checkout whose probe exits nonzero with no verdict, beside the real Step 3c inputs.
        cpp_dir = tmp_path / "broken-cpp"
        shutil.copytree(ROOT / "scripts", cpp_dir / "scripts", symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "lib", cpp_dir / "lib", symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        (cpp_dir / "scripts/cpp-harness-probe.py").write_text("import sys\nsys.exit(3)\n")
    if agy not in ("absent", "probe-fails"):
        fake = fake_bin(bin_dir, "agy")
        if agy == "non-executable":
            fake.chmod(0o644)
    if config_dir:
        (home / ".gemini/config").mkdir(parents=True)
    stage_python3(bin_dir)
    # Only the fixture directory (#2111 fresh-eyes LOW): a host agy on a shared PATH entry must not
    # stand in for "absent".
    path = str(bin_dir)
    on_path = shutil.which("agy", path=path)
    assert (on_path is not None) is (agy == "executable"), "precondition: agy executability on PATH"
    if agy == "probe-fails":
        broken = cpp_dir / "scripts/cpp-harness-probe.py"
        probe_run = subprocess.run(  # binary-guard: allow runs the fixture probe with sys.executable
            [sys.executable, str(broken), "detect", "agy"], capture_output=True, text=True, timeout=10)
        assert probe_run.returncode != 0 and "HARNESS_PROBE" not in probe_run.stdout, "precondition: no verdict"
    if agy == "non-executable":
        assert (bin_dir / "agy").exists(), "precondition: a non-executable agy entry sits on PATH"
    env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL")}
    env.update(HOME=str(home), CPP_DIR=str(cpp_dir), TMPDIR=str(scratch), PATH=path, PYTHONOPTIMIZE="1")
    env.pop("CPP_AGY_SKILLS_ONLY", None)
    if skills_only:
        env["CPP_AGY_SKILLS_ONLY"] = "1"
    run_dir = subprocess.check_output(  # binary-guard: allow runs the repo state helper with sys.executable
        [sys.executable, str(MCP_STATE), "begin", "--document", str(INIT_DOC)], env=env, text=True, timeout=15,
    ).strip()
    try:
        result = subprocess.run(  # binary-guard: allow bash runs the extracted init branch
            ["/bin/bash", "-c", 'source "$CPP_MCP_RUN_DIR/routines.sh" || exit 3\n' + branch],
            cwd=tmp_path, env=dict(env, CPP_MCP_RUN_DIR=run_dir), capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        loaded = subprocess.check_output(  # binary-guard: allow runs the repo state helper with sys.executable
            [sys.executable, str(MCP_STATE), "load", "--run-dir", run_dir], env=env, text=True, timeout=15,
        )
    finally:
        subprocess.run([sys.executable, str(MCP_STATE), "cleanup", "--run-dir", run_dir],  # binary-guard: allow
                       env=env, timeout=15)
    rows = {line.split("\t", 1)[0]: json.loads(line.split("\t", 1)[1])["outcome"]
            for line in loaded.splitlines() if line}
    config = home / ".gemini/config/mcp_config.json"
    ownership = home / ".gemini/config/.cpp-managed/mcp-ownership.json"
    if wanted == "unverified":
        assert rows["agy-second-opinion"] == "unverified" and rows["agy-playwright"] == "unverified", rows
        assert not config.exists() and not ownership.exists(), "no AGY MCP write on a failed probe"
    elif wanted:
        assert rows["agy-second-opinion"] == "installed" and rows["agy-playwright"] == "installed", rows
        assert config.is_file()
    else:
        assert rows["agy-second-opinion"] == "skipped" and rows["agy-playwright"] == "skipped", rows
        assert not config.exists() and not ownership.exists(), "no AGY MCP write without consent"


def assert_real_agy_guidance(stdout: str) -> None:
    """The owner's install text (#2111 Q1), not a placeholder."""
    assert "placeholder" not in stdout and "AGY_INSTALL_GUIDANCE" not in stdout
    lines = stdout.splitlines()
    assert ("HARNESS_INSTALL: Antigravity CLI (agy) is not installed. Install it with Google's official installer:"
            in lines)
    assert "   macOS/Linux:  curl -fsSL https://antigravity.google/cli/install.sh | bash" in lines
    assert "   Windows:      see https://antigravity.google/docs/cli/overview" in lines
    assert "Then run `agy` once to sign in (Google Sign-In; on SSH it prints a login URL), and re-run /cpp:init." \
        in stdout


def test_agy_guidance_names_the_pin_the_status_check_uses(tmp_path):
    spec = importlib.util.spec_from_file_location("agy_run_pin", ROOT / "lib" / "agy_run.py")
    agy_run = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = agy_run  # dataclasses resolve their module by name
    try:
        spec.loader.exec_module(agy_run)
    finally:
        sys.modules.pop(spec.name, None)
    qualified = agy_run.measured_versions_label()
    result = probe(hermetic_env(tmp_path, tmp_path / "bin"), "detect", "agy")
    assert f"CPP is qualified against agy {qualified}." in result.stdout.splitlines()
    assert "{version}" not in result.stdout


def test_agy_qualified_versions_formats_multi_member_set(monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("cpp_harness_probe_mod", PROBE)
    probe_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe_mod)
    agy_run = probe_mod._agy_run()
    newest = agy_run.AGY_MEASURED_VERSIONS[-1]
    parts = newest.split("-", 1)[0].split("+", 1)[0].split(".")
    next_ver = f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"
    multi = (newest, next_ver)
    multi_label = f"{newest}, {next_ver}"
    monkeypatch.setattr(agy_run, "AGY_MEASURED_VERSIONS", multi)
    monkeypatch.setattr(probe_mod, "_agy_run", lambda: agy_run)
    assert probe_mod.agy_measured_versions() == multi
    assert probe_mod.agy_qualified_versions() == multi_label

    monkeypatch.setattr(probe_mod.shutil, "which", lambda _binary: None)
    assert probe_mod.detect("agy") == 0
    stdout = capsys.readouterr().out
    assert "HARNESS_PROBE: absent agy" in stdout.splitlines()
    assert f"CPP is qualified against agy {multi_label}." in stdout.splitlines()
    assert "{version}" not in stdout


def test_old_placeholder_text_fails_the_guidance_assertion():
    old = ("HARNESS_PROBE: absent agy\nHARNESS_INSTALL: AGY_INSTALL_GUIDANCE placeholder - install Antigravity "
           "(agy) from the vendor's documentation; CPP never runs the vendor installer\n")
    with pytest.raises(AssertionError):
        assert_real_agy_guidance(old)


@pytest.mark.parametrize("harness", sorted(HARNESSES))
def test_present_harness_prints_no_install_guidance(tmp_path, harness):
    binary, _ = HARNESSES[harness]
    bin_dir = tmp_path / "bin"
    fake_bin(bin_dir, binary)
    extra = {}
    if harness == "copilot":
        extra = {"ANTHROPIC_BASE_URL": "https://gateway.example.invalid", "ANTHROPIC_AUTH_TOKEN": "x"}
    result = probe(hermetic_env(tmp_path, bin_dir, **extra), "detect", harness)
    assert result.returncode == 0
    assert "HARNESS_INSTALL:" not in result.stdout


SECRET_CANARY = "PROBEENVCANARY3e9d"


def _recording_agy(bin_dir: Path, record: Path, stdout: str) -> Path:
    """A fake agy that records its environment, cwd and stdin, then prints `stdout`."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    agy = bin_dir / "agy"
    agy.write_text(
        "#!/bin/sh\n"
        f"env > '{record}.env'\n"
        f"pwd > '{record}.cwd'\n"
        f"if [ -t 0 ]; then echo tty > '{record}.stdin'; else cat > '{record}.stdin'; fi\n"
        f"printf '%s' '{stdout}'\n"
    )
    agy.chmod(0o755)
    return agy


@pytest.mark.parametrize("stdout, shown", [
    ("1.5.30\n", "1.5.30"),
    ("agy 1.5.30\n", "unknown"),
    ("1.5.30\nupdate available: 1.6.0\n", "unknown"),
    ("PROMPT: sign in\n", "unknown"),
], ids=["token", "prefixed", "extra-line", "junk"])
def test_agy_version_uses_the_agy_run_child_env_and_only_a_recognised_token(tmp_path, stdout, shown):
    """#2111 pass 2 H4: the probe observes agy as agy-run does - restricted env with automatic
    updates disabled, a private cwd, no stdin - and prints only a lone version token."""
    bin_dir = tmp_path / "bin"
    record = tmp_path / "agy-record"
    _recording_agy(bin_dir, record, stdout)
    env = hermetic_env(tmp_path, bin_dir, CPP_PROBE_SECRET=SECRET_CANARY, AGY_CLI_DISABLE_AUTO_UPDATE="false")
    env["PATH"] = f"{bin_dir}{os.pathsep}{ISOLATED_PATH}"
    assert shutil.which("agy", path=env["PATH"]) == str(bin_dir / "agy"), "precondition: the recording agy"
    result = probe(env, "detect", "agy")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0] == f"HARNESS_PROBE: present agy {shown}"
    child_env = record.with_suffix(".env").read_text()
    assert SECRET_CANARY not in child_env, "the probe must not hand agy its whole environment"
    assert "AGY_CLI_DISABLE_AUTO_UPDATE=true" in child_env.splitlines()
    assert Path(record.with_suffix(".cwd").read_text().strip()) != Path.cwd()
    assert record.with_suffix(".stdin").read_text() == ""
    assert "update available" not in result.stdout and "PROMPT" not in result.stdout


FORBIDDEN_RUNNER = "~/.claude/scripts/copilot-run.py"


def test_copilot_section_names_one_runner_and_never_the_home_copy():
    """#2111 narrowing: the Copilot section runs no Copilot runner at all - neither the checkout's
    nor the HOME copy - and parses no endpoint."""
    text = INIT_DOC.read_text()
    section = text.split("### Copilot Execution", 1)[1].split("\n## ", 1)[0]
    assert FORBIDDEN_RUNNER not in section and "$HOME/.claude/scripts/copilot-run.py" not in section
    block = _extract("# CPP_COPILOT_EXEC_BEGIN", "# CPP_COPILOT_EXEC_END")
    assert "copilot-run.py" not in block and "copilot-endpoint" not in block and "COPILOT_ENDPOINT" not in block
    for gone in ("CPP_COPILOT_CONFIRMED_HOST", "COPILOT_ENDPOINT_CONFIRM"):
        assert gone not in text, f"per-host confirmation was removed (#2111 pass 3): {gone}"


MCP_STATE_HELPER = ROOT / "scripts" / "cpp-mcp-state.py"


@pytest.mark.skipif(shutil.which("git") is None, reason="git required for the receipt revision")
@pytest.mark.parametrize(("case", "expected_status", "complete"), [
    ("configured", "skipped", True),
    ("absent", "skipped", True),
])
def test_copilot_block_hands_off_through_step_7_into_the_receipt(tmp_path, fake_gateway, case,  # noqa: F811
                                                                 expected_status, complete):
    """#2111 pass 2 (e): the real Copilot block (real checkout) in one shell, its handoff fed to the
    real Step 7 in a fresh shell; the persisted rows, the summary and the absence of every supplied
    value are read back from the receipt. The block never contacts the gateway (pass 6)."""
    env, _ = _copilot_block_env(tmp_path, fake_gateway["environment"]["ANTHROPIC_BASE_URL"], real_checkout=True)
    env["ANTHROPIC_AUTH_TOKEN"] = fake_gateway["environment"]["ANTHROPIC_AUTH_TOKEN"]
    if case == "absent":
        del env["ANTHROPIC_AUTH_TOKEN"]
    env["PATH"] = f"{env['PATH']}{os.pathsep}{ISOLATED_PATH}"
    project = tmp_path / "project"
    project.mkdir()
    base = [{"step": s, "outcome": "installed", "exit_code": 0}
            for s in ("commands", "stash-guard", "scripts", "permission-profile")]
    shell1 = subprocess.run(  # binary-guard: allow bash runs the extracted init block
        ["/bin/bash", "-c", _extract("# CPP_COPILOT_EXEC_BEGIN", "# CPP_COPILOT_EXEC_END")],
        cwd=project, env=dict(env, STEP_RESULTS_JSON=json.dumps(base)), capture_output=True, text=True, timeout=60,
    )
    assert shell1.returncode == 0, shell1.stdout + shell1.stderr
    handoff = next(line.split(": ", 1)[1] for line in shell1.stdout.splitlines()
                   if line.startswith("CPP_INSTALL_STEP_RESULTS: "))
    plan = json.loads(subprocess.check_output(  # binary-guard: allow runs the repo helper with sys.executable
        [sys.executable, str(ROOT / "scripts/cpp-install-receipt.py"), "plan", "--capabilities", '["copilot"]'],
        text=True, timeout=15))
    env2 = dict(env, STEP_RESULTS_JSON=handoff, OFFERED_STEPS_JSON=json.dumps(plan["required_steps"]),
                PROFILE_NAME="not-selected", PERMISSION_REPORT="{}")
    env2["CPP_MCP_RUN_DIR"] = subprocess.check_output(  # binary-guard: allow runs the repo helper
        [sys.executable, str(MCP_STATE_HELPER), "begin", "--document", str(INIT_DOC)],
        env=env2, text=True, timeout=15).strip()
    shell2 = subprocess.run(  # binary-guard: allow bash runs the extracted init block
        ["/bin/bash", "-c", _extract("# CPP_INSTALL_RECEIPT_WRITE_BEGIN", "# CPP_INSTALL_RECEIPT_WRITE_END")],
        cwd=project, env=env2, capture_output=True, text=True, timeout=60,
    )
    output = shell1.stdout + shell1.stderr + shell2.stdout + shell2.stderr
    receipt_text = (project / ".claude/cpp-install.json").read_text()
    rows = {r["step"]: r["outcome"] for r in json.loads(receipt_text)["steps"]}
    assert rows["copilot-gateway"] == ("absent" if case == "absent" else "already"), output
    assert rows["copilot-status"] == expected_status, output
    assert ("CPP Installation Complete" in shell2.stdout) is complete, output
    # The values this run actually supplied (#2111 pass 5): the full gateway URL (only its host may
    # appear) and the real token must reach neither the output nor the receipt.
    supplied = [fake_gateway["environment"]["ANTHROPIC_BASE_URL"].rstrip("/")]
    if case != "absent":
        supplied.append(fake_gateway["environment"]["ANTHROPIC_AUTH_TOKEN"])
    assert all(value and value in str(env.values()) for value in supplied), "precondition: values were supplied"
    for value in supplied:
        assert value not in output + receipt_text, value
    assert not Path(env["FOREIGN_MARKER"]).exists()


def test_agy_version_survives_a_relative_path_entry(tmp_path):
    """#2111 pass 3 LOW: shutil.which() can return `bin/agy` for PATH=bin; the probe must resolve
    it before running agy from its private cwd, or a working pinned CLI reads `unknown`."""
    bin_dir = tmp_path / "bin"
    _recording_agy(bin_dir, tmp_path / "rec", "1.5.30\n")
    env = hermetic_env(tmp_path, bin_dir)
    env["PATH"] = f"bin{os.pathsep}{ISOLATED_PATH}"
    assert env["PATH"].split(os.pathsep)[0] == "bin" and (tmp_path / "bin/agy").is_file(), \
        "precondition: agy is reachable only through a relative PATH entry"
    assert shutil.which("agy", path=str(bin_dir)) == str(bin_dir / "agy"), "precondition: the fixture agy"
    result = subprocess.run(  # binary-guard: allow runs the repo probe with sys.executable only
        [sys.executable, str(PROBE), "detect", "agy"], env=env, cwd=tmp_path,
        capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0] == "HARNESS_PROBE: present agy 1.5.30", result.stdout


UNVERDICTED_PROBES = {
    "empty": "import sys\nsys.exit(0)\n",
    "unexpected": "print('HARNESS_PROBE: maybe agy and copilot-gateway')\nprint('HARNESS_INSTALL: ?')\n",
    # #2111 pass 5: a neighbouring label and contradictory verdicts are no answer either.
    "neighbouring-agy": "print('HARNESS_PROBE: present agy-other 1.5.30')\n",
    "neighbouring-copilot": "print('HARNESS_PROBE: present copilot-gateway-other')\n",
    "contradictory": "print('HARNESS_PROBE: present agy 1.5.30')\nprint('HARNESS_PROBE: absent agy')\n"
                     "print('HARNESS_PROBE: present copilot-gateway')\n"
                     "print('HARNESS_PROBE: absent copilot-gateway')\n",
    # #2111 pass 6 (b): outside the producer's grammar - a malformed suffix, or a bare agy line.
    # One line each, so only the grammar (not the line count) can refuse it.
    "malformed-agy": "print('HARNESS_PROBE: present agy invalid verdict')\n",
    "malformed-copilot": "print('HARNESS_PROBE: present copilot-gateway extra')\n",
    "bare-agy": "print('HARNESS_PROBE: present agy')\n",
    # #2111 pass 6 (c): a well-formed verdict from a probe that then fails is no answer.
    "failing-probe": "import sys\nprint('HARNESS_PROBE: present agy 1.5.30')\n"
                     "print('HARNESS_PROBE: present copilot-gateway')\nsys.exit(3)\n",
}


def _fixture_checkout_with_probe(tmp_path: Path, probe_code: str) -> tuple[Path, Path]:
    """A fixture checkout whose probe exits 0 without an explicit verdict, beside call-recording
    stand-ins for every install the blocks could reach. Nothing of the real checkout runs."""
    checkout = tmp_path / "unverdicted-checkout"
    (checkout / "scripts").mkdir(parents=True)
    # `classify` is the real probe's (the one grammar); only `detect` answers are canned.
    (checkout / "scripts/cpp-harness-probe.py").write_text(
        "import runpy, sys\n"
        "if sys.argv[1:2] == ['classify']:\n"
        f"    sys.argv[0] = {str(PROBE)!r}\n"
        f"    runpy.run_path({str(PROBE)!r}, run_name='__main__')\n"
        + probe_code)
    calls = tmp_path / "install-calls"
    for name in ("cpp-host-update.py", "agy-run.py", "copilot-run.py"):
        (checkout / "scripts" / name).write_text(
            f"import sys\nopen({str(calls)!r}, 'a').write({name!r} + ' ' + ' '.join(sys.argv[1:]) + '\\n')\n")
    return checkout, calls


@pytest.mark.parametrize("probe", sorted(UNVERDICTED_PROBES))
def test_agy_block_installs_nothing_without_an_explicit_probe_verdict(tmp_path, probe):
    """#2111 pass 4 MEDIUM (1): an empty or unexpected probe answer is not presence. The block
    records agy-cli unverified, skips every AGY step and never reaches the installer - even with
    skills-only set."""
    checkout, calls = _fixture_checkout_with_probe(tmp_path, UNVERDICTED_PROBES[probe])
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stage_python3(bin_dir)
    env = hermetic_env(tmp_path, bin_dir, CPP_DIR=str(checkout), CPP_AGY_SKILLS_ONLY="1")
    env["PATH"] = str(bin_dir)  # only the fixture directory (#2111 fresh-eyes LOW)
    assert shutil.which("agy", path=env["PATH"]) is None, "precondition: no agy at all, only the probe's answer"
    block = _extract("# CPP_ANTIGRAVITY_EXEC_BEGIN", "# CPP_ANTIGRAVITY_EXEC_END")
    result = subprocess.run(  # binary-guard: allow bash runs the extracted init block
        ["/bin/bash", "-c", block], env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert _block_rows(result) == {"agy-cli": "unverified", "agy-skills": "skipped",
                                   "agy-global-rules": "skipped", "agy-status": "skipped"}
    assert not calls.exists(), "no installer or runner may run without a verdict"


@pytest.mark.parametrize("probe", sorted(UNVERDICTED_PROBES))
def test_copilot_block_runs_nothing_without_an_explicit_probe_verdict(tmp_path, probe):
    """#2111 pass 4 MEDIUM (1): the same for Copilot: the gateway row is unverified, never
    already, and the status runner is not called."""
    checkout, calls = _fixture_checkout_with_probe(tmp_path, UNVERDICTED_PROBES[probe])
    env, _ = _copilot_block_env(tmp_path, "https://gw.example.invalid")
    env["CPP_DIR"] = str(checkout)
    result = _run_copilot_block(env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _block_rows(result) == {"copilot-gateway": "unverified", "copilot-status": "skipped"}
    assert not calls.exists() and not Path(env["FOREIGN_MARKER"]).exists()
