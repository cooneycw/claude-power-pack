"""Exercise the project receipt and the summary/status its consumers read."""

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.isolated_env import ISOLATED_PATH
from tests.negative_control_structure import assert_structure
from tests.test_cpp_init_mcp_registration import initialize_mcp

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts" / "cpp-install-receipt.py"
CASES = json.loads((ROOT / "tests/fixtures/cpp-install-receipt/cases.json").read_text())
REVISION = "a" * 40


def run(project, command, *args, data=None):
    if command == "write" and "--offered-steps" not in args:
        args = (*args, "--offered-steps", json.dumps([item["step"] for item in data or []]))
    return subprocess.run(  # binary-guard: allow explicit --revision bypasses git
        [sys.executable, str(HELPER), command, "--project-dir", str(project),
         "--revision", REVISION, *args],
        input=json.dumps(data) if data is not None else None,
        capture_output=True, text=True, timeout=10,
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_committed_outcomes_survive_receipt_and_summary(tmp_path, case):
    result = run(tmp_path, "write", "--tier", "1", "--profile", "not-selected", data=case["steps"])
    assert result.returncode == 0, result.stdout + result.stderr
    receipt = json.loads((tmp_path / ".claude/cpp-install.json").read_text())
    assert receipt["schema"] == 1 and receipt["cpp_revision"] == REVISION
    assert receipt["selected"] == {"tier": 1, "profile": "not-selected", "capabilities": ["commands"]}
    assert receipt["steps"][0]["outcome"] == case["outcome"]
    assert all(step["recorded_at"].endswith("Z") for step in receipt["steps"])
    summary = run(tmp_path, "summary")
    assert case["summary"] in summary.stdout
    assert (summary.returncode == 0) is case["complete"]
    if case["outcome"] == "FAILED":
        assert "commands: FAILED" in summary.stdout
        assert "commands: installed" not in summary.stdout
    status = run(tmp_path, "status")
    assert case["status"] in status.stdout


@pytest.mark.parametrize("mode,verdict", [
    ("absent", "no receipt"), ("directory", "unreadable or invalid receipt"),
    ("invalid-json", "unreadable or invalid receipt"), ("invalid-schema", "unreadable or invalid receipt"),
])
def test_missing_and_invalid_are_distinct_from_failed(tmp_path, mode, verdict):
    path = tmp_path / ".claude/cpp-install.json"
    if mode == "directory":
        path.mkdir(parents=True)
        assert path.is_dir(), "the unreadable input must be a directory"
    elif mode != "absent":
        path.parent.mkdir()
        path.write_text("{" if mode == "invalid-json" else '{"schema":999}')
        assert path.exists()
    else:
        assert not path.exists()
    result = run(tmp_path, "status")
    assert result.returncode != 0
    assert verdict in result.stdout
    assert "receipt says failed" not in result.stdout


def test_write_failure_is_not_a_successful_installation(tmp_path):
    (tmp_path / ".claude").write_text("not a directory")
    assert (tmp_path / ".claude").is_file(), "receipt parent must really be blocked"
    result = run(tmp_path, "write", "--tier", "1", "--profile", "not-selected", data=CASES[0]["steps"])
    assert result.returncode != 0
    assert "receipt write FAILED" in result.stdout
    assert "CPP Installation Complete" not in result.stdout


def test_revision_difference_does_not_hide_failed_steps(tmp_path):
    assert run(tmp_path, "write", "--tier", "1", "--profile", "not-selected", data=CASES[1]["steps"]).returncode == 0
    path = tmp_path / ".claude/cpp-install.json"
    receipt = json.loads(path.read_text())
    receipt["cpp_revision"] = "b" * 40
    path.write_text(json.dumps(receipt))
    assert receipt["cpp_revision"] != REVISION
    status = run(tmp_path, "status")
    assert "receipt stale (CPP revision differs)" in status.stdout
    assert "receipt says failed" in status.stdout


def test_user_scope_is_metadata_not_configuration_values(tmp_path):
    data = [{"step": "commands", "outcome": "installed", "user_scope": ["claude-commands"]},
            {"step": "stash-guard", "outcome": "already"}]
    assert run(tmp_path, "write", "--tier", "1", "--profile", "not-selected", data=data).returncode == 0
    path = tmp_path / ".claude/cpp-install.json"
    assert "~/.claude/commands" in path.read_text()
    data[0]["user_scope"] = ["PRIVATE_VALUE_DO_NOT_SAVE"]
    result = run(tmp_path, "write", "--tier", "1", "--profile", "not-selected", data=data)
    assert result.returncode != 0
    assert "PRIVATE_VALUE_DO_NOT_SAVE" not in result.stdout + result.stderr + path.read_text()


def test_missing_required_outcome_is_unverified_not_complete(tmp_path):
    result = run(tmp_path, "write", "--tier", "5", "--profile", "Standard", data=[])
    assert result.returncode == 0
    summary = run(tmp_path, "summary")
    assert summary.returncode != 0 and "unverified" in summary.stdout
    assert "CPP Installation Complete" not in summary.stdout


def test_wizard_and_status_use_the_same_receipt_helper():
    init = (ROOT / ".claude/commands/cpp/init.md").read_text()
    status = (ROOT / ".claude/commands/cpp/status.md").read_text()
    assert "CPP_INSTALL_RECEIPT_WRITE_BEGIN" in init
    assert "cpp-install-receipt.py\" write" in init
    assert "cpp-install-receipt.py\" summary" in init
    assert "cpp-install-receipt.py\" status" in status


def test_observed_nonzero_exit_overrides_an_accidental_success_label(tmp_path):
    data = [{"step": "commands", "outcome": "installed", "exit_code": 19},
            {"step": "stash-guard", "outcome": "already"}]
    assert run(tmp_path, "write", "--tier", "1", "--profile", "not-selected", data=data).returncode == 0
    receipt = json.loads((tmp_path / ".claude/cpp-install.json").read_text())
    assert receipt["steps"][0]["outcome"] == "FAILED"
    assert "commands: FAILED" in run(tmp_path, "summary").stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash")
@pytest.mark.skipif(shutil.which("python3") is None, reason="requires python3")
@pytest.mark.skipif(shutil.which("git") is None, reason="shipped summary derives checkout revision with git")
@pytest.mark.parametrize("write_fails", [False, True])
def test_shipped_summary_reads_saved_outcomes_and_never_reuses_old_receipt(tmp_path, write_fails):
    text = (ROOT / ".claude/commands/cpp/init.md").read_text()
    match = re.search(r"# CPP_INSTALL_RECEIPT_WRITE_BEGIN\n(.*?)# CPP_INSTALL_RECEIPT_WRITE_END", text, re.S)
    assert match and match[1].strip(), "must execute the actual shipped integration"
    # An old green receipt must not hide this run's failing write.
    assert run(tmp_path, "write", "--tier", "1", "--profile", "not-selected", data=CASES[0]["steps"]).returncode == 0
    data = CASES[1]["steps"]
    if write_fails:
        data = [{"step": "commands", "outcome": "invalid-outcome"}]
        assert data[0]["outcome"] not in {"installed", "already", "skipped", "declined", "FAILED", "unverified"}
    result = subprocess.run(
        ["bash", "-c", match[1]], cwd=tmp_path,
        env=dict(os.environ, CPP_DIR=str(ROOT), CPP_MCP_RUN_DIR=initialize_mcp(tmp_path, os.environ),
                 CPP_CAPABILITIES_JSON='["commands"]' , PROFILE_NAME="not-selected",
                 STEP_RESULTS_JSON=json.dumps(data), OFFERED_STEPS_JSON=json.dumps(["commands", "stash-guard"]),
                 PERMISSION_REPORT="{}"),
        capture_output=True, text=True, timeout=10,
    )
    assert "CPP Installation Incomplete" in result.stdout
    assert "CPP Installation Complete" not in result.stdout
    if write_fails:
        assert "Receipt write FAILED" in result.stdout
    else:
        assert "commands: FAILED" in result.stdout
        assert json.loads((tmp_path / ".claude/cpp-install.json").read_text())["steps"][0]["outcome"] == "FAILED"


def test_checkout_helper_is_not_in_executable_host_link_population():
    assert not HELPER.stat().st_mode & 0o111
    source = (ROOT / ".claude/commands/cpp/init.md").read_text()
    assert '[ -f "$script" ] && [ -x "$script" ] || continue' in source


def test_missing_offered_observation_cannot_make_a_complete_receipt(monkeypatch):
    spec = importlib.util.spec_from_file_location("install_receipt", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    offered = ["commands", "stash-guard", "project-commands"]
    observations = CASES[0]["steps"]
    assert "project-commands" not in {item["step"] for item in observations}, \
        "negative-fixture precondition: an explicitly offered step has no observation"
    args = SimpleNamespace(tier=1, profile="not-selected", permission_report="{}", offered_steps=json.dumps(offered))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(observations)))
    receipt = module.make_receipt(args, REVISION)
    assert not module.complete(receipt), "missing offered observation was silently reported complete"
    assert next(item for item in receipt["steps"] if item["step"] == "project-commands")["outcome"] == "unverified"


def test_receipt_project_write_is_disclosed_before_installation_confirmation():
    source = (ROOT / ".claude/commands/cpp/init.md").read_text()
    execution = source.index("## Step 5:")
    disclosure = source[:execution]
    assert ".claude/cpp-install.json" in disclosure, "the project write must be disclosed before confirmation"


def test_cli_missing_offered_observation_is_recorded_unverified(tmp_path):
    result = run(tmp_path, "write", "--tier", "1", "--profile", "not-selected",
                 "--offered-steps", json.dumps(["commands", "stash-guard", "project-commands"]),
                 data=CASES[0]["steps"])
    assert result.returncode == 0, result.stdout
    receipt = json.loads((tmp_path / ".claude/cpp-install.json").read_text())
    assert set(receipt["offered_steps"]) == {"commands", "stash-guard", "project-commands"}
    assert next(item for item in receipt["steps"] if item["step"] == "project-commands")["outcome"] == "unverified"
    summary = run(tmp_path, "summary")
    assert summary.returncode == 1 and "CPP Installation Incomplete" in summary.stdout
    assert "project-commands: unverified" in summary.stdout


@pytest.mark.parametrize("offered", ["null", "{}", '["commands","commands"]', '["PRIVATE_VALUE_DO_NOT_SAVE"]'])
def test_invalid_offered_population_never_overwrites_an_old_receipt(tmp_path, offered):
    assert run(tmp_path, "write", "--tier", "1", "--profile", "not-selected", data=CASES[0]["steps"]).returncode == 0
    path = tmp_path / ".claude/cpp-install.json"
    before = path.read_bytes()
    result = run(tmp_path, "write", "--tier", "1", "--profile", "not-selected",
                 "--offered-steps", offered, data=CASES[0]["steps"])
    assert result.returncode == 1
    assert path.read_bytes() == before
    assert "PRIVATE_VALUE_DO_NOT_SAVE" not in result.stdout + result.stderr + path.read_text()


@pytest.mark.parametrize("tier,expected", [
    (1, ["commands"]), (5, ["commands", "scripts", "mcp", "cicd", "codex"]),
    (6, ["commands", "qwen"]), (7, ["commands", "gemma"]),
])
def test_preset_capabilities_are_selections_not_success_observations(tmp_path, tier, expected):
    assert run(tmp_path, "write", "--tier", str(tier), "--profile", "not-selected", data=[]).returncode == 0
    receipt = json.loads((tmp_path / ".claude/cpp-install.json").read_text())
    assert receipt["selected"]["capabilities"] == expected
    assert all(item["outcome"] == "unverified" for item in receipt["steps"])
    assert run(tmp_path, "summary").returncode == 1


def test_registered_control_keeps_its_bad_and_repaired_cases():
    """The control's end-to-end PASS - every bad case BAD and missed by the
    blind anchor, every repaired case GOOD - is the maintained
    `negative-controls` gate's job (#2041). This pins that it stays registered
    on this script and still declares exactly its cases, each with its
    expectation and its own `cases/<name>` input."""
    assert_structure("controls/cpp-install-receipt", "scripts/cpp-install-receipt.py", good_signal=True, cases={
        **dict.fromkeys(("bad-nonzero", "bad-missing-offered", "bad-old-green-write-fails",
                         "bad-summary-read", "bad-antigravity-incomplete",
                         "bad-antigravity-missing-dependency", "bad-antigravity-missing-step",
                         "bad-antigravity-missing-reference", "bad-qwen-incomplete",
                         "bad-qwen-missing-dependency", "bad-qwen-missing-step",
                         "bad-qwen-missing-reference", "bad-claimed-absent-agy"), "BAD"),
        **dict.fromkeys(("good-complete", "good-declined", "good-repaired-nonzero", "good-repaired-offered",
                         "good-repaired-write", "good-repaired-summary", "good-repaired-antigravity",
                         "good-repaired-qwen", "good-absent-agy"), "GOOD"),
        **dict.fromkeys(("unknown-absent", "unknown-invalid"), "UNKNOWN"),
    })


def test_explicit_revision_does_not_invoke_git(monkeypatch):
    spec = importlib.util.spec_from_file_location("install_receipt", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def refuse_command(*args, **kwargs):
        raise AssertionError("explicit revision must bypass subprocess execution")

    monkeypatch.setattr(module.subprocess, "run", refuse_command)
    assert module.revision(SimpleNamespace(revision=REVISION, cpp_dir=ROOT)) == REVISION


def test_conditional_tavily_skip_and_stash_opt_out_are_not_install_failures():
    spec = importlib.util.spec_from_file_location("install_receipt", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # These choices are conditional/optional in the existing wizard. They have
    # an explicit observation, unlike an omitted offered step.
    data = {"steps": [{"step": "commands", "outcome": "installed"},
                      {"step": "stash-guard", "outcome": "declined"},
                      {"step": "tavily", "outcome": "skipped"}]}
    assert module.complete(data), "an explicit conditional skip must remain distinct from missing evidence"


@pytest.mark.skipif(any(shutil.which(tool) is None for tool in ("bash", "python3", "git")),
                    reason="real helper and shipped shell consumer require bash/python3/git")
@pytest.mark.parametrize("fault", ["absent", "invalid", "revision-unavailable"])
def test_failed_summary_read_always_emits_incomplete_verdict(tmp_path, fault):
    text = (ROOT / ".claude/commands/cpp/init.md").read_text()
    match = re.search(r"# CPP_INSTALL_RECEIPT_WRITE_BEGIN\n(.*?)# CPP_INSTALL_RECEIPT_WRITE_END", text, re.S)
    assert match
    wrapper = tmp_path / "receipt-fault.py"
    missing_cpp = tmp_path / "missing-cpp-checkout"
    assert not missing_cpp.exists(), "negative-fixture precondition: owned revision lookup target absent"
    wrapper.write_text(
        "import pathlib, subprocess, sys\n"
        f"helper = {str(HELPER)!r}\n"
        "args = sys.argv[1:]\n"
        f"fault = {fault!r}\n"
        "if args[0] == 'summary' and fault == 'revision-unavailable':\n"
        f"    args += ['--cpp-dir', {str(missing_cpp)!r}]\n"
        "result = subprocess.run([sys.executable, helper, *args])\n"
        "if args[0] == 'write' and result.returncode == 0:\n"
        "    receipt = pathlib.Path('.claude/cpp-install.json')\n"
        "    if fault == 'absent':\n"
        "        receipt.unlink()\n"
        "        assert not receipt.exists()\n"
        "    if fault == 'invalid':\n"
        "        receipt.write_text('{')\n"
        "        assert receipt.read_text() == '{'\n"
        "raise SystemExit(result.returncode)\n"
    )
    script = match[1].replace('"$CPP_DIR/scripts/cpp-install-receipt.py"', '"$CPP_TEST_RECEIPT_HELPER"')
    result = subprocess.run(
        ["bash", "-c", script], cwd=tmp_path, capture_output=True, text=True, timeout=15,
        env=dict(os.environ, CPP_DIR=str(ROOT), CPP_TEST_RECEIPT_HELPER=str(wrapper),
                 CPP_MCP_RUN_DIR=initialize_mcp(tmp_path, os.environ),
                 CPP_CAPABILITIES_JSON='["commands"]' , PROFILE_NAME="not-selected", PERMISSION_REPORT="{}",
                 STEP_RESULTS_JSON=json.dumps(CASES[0]["steps"]),
                 OFFERED_STEPS_JSON=json.dumps(["commands", "stash-guard"])),
    )
    assert "CPP_INSTALL_RECEIPT: saved" in result.stdout, "precondition: persistence succeeded before summary fault"
    assert "CPP Installation Incomplete" in result.stdout, result.stdout + result.stderr
    assert "CPP Installation Complete" not in result.stdout


@pytest.mark.parametrize("incomplete_outcome", ["FAILED", "unverified", "skipped", "declined"])
def test_selected_antigravity_with_incomplete_required_step_cannot_be_complete(tmp_path, incomplete_outcome):
    """Only the global-rules row is incomplete: the CLI and every other required step are
    recorded, so the verdict cannot come from an unrelated missing row (#2111 pass 2 LOW)."""
    rows = [
        {"step": "commands", "outcome": "installed", "exit_code": 0},
        {"step": "stash-guard", "outcome": "already", "exit_code": 0},
        {"step": "scripts", "outcome": "installed", "exit_code": 0},
        {"step": "permission-profile", "outcome": "installed", "exit_code": 0},
        {"step": "agy-cli", "outcome": "already", "exit_code": 0},
        {"step": "agy-skills", "outcome": "installed", "exit_code": 0},
        {"step": "agy-global-rules", "outcome": incomplete_outcome},
    ]
    res = run(
        tmp_path,
        "write",
        "--capabilities",
        '["antigravity"]',
        "--profile",
        "not-selected",
        "--offered-steps",
        json.dumps([row["step"] for row in rows]),
        data=rows,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    receipt = json.loads((tmp_path / ".claude/cpp-install.json").read_text())
    incomplete = [r["step"] for r in receipt["steps"] if r["outcome"] not in {"installed", "already"}]
    assert incomplete == ["agy-global-rules"], incomplete
    summary = run(tmp_path, "summary")
    assert summary.returncode == 1
    assert "CPP Installation Incomplete" in summary.stdout
    assert "CPP Installation Complete" not in summary.stdout
    status = run(tmp_path, "status")
    assert status.returncode == 1
    expected_status = "receipt says failed" if incomplete_outcome == "FAILED" else "receipt incomplete"
    assert expected_status in status.stdout


# --- #2111: evidence-backed `absent` for harness CLI/gateway steps -------------------------

# capability -> (its CLI/gateway step, the binary the writer's probe looks for, probe absent label)
HARNESS_STEPS = {
    "codex": ("codex-cli", "codex", "codex"),
    "qwen": ("qwen-cli", "qwen", "qwen"),
    "gemma": ("gemma-cli", "opencode", "opencode"),
    "antigravity": ("agy-cli", "agy", "agy"),
    "copilot": ("copilot-gateway", "claude", "copilot-gateway"),
}


def _plan(capability):
    result = subprocess.run(  # binary-guard: allow plan is a pure helper call
        [sys.executable, str(HELPER), "plan", "--capabilities", json.dumps([capability])],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stdout
    return json.loads(result.stdout)


def _harness_env(tmp_path, capability, present):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    env = {"PATH": str(bin_dir), "HOME": str(tmp_path / "home"), "LANG": "C.UTF-8"}
    binary = HARNESS_STEPS[capability][1]
    if present:
        (bin_dir / binary).write_text("#!/bin/sh\necho 1.0.0\n")
        (bin_dir / binary).chmod(0o755)
        if capability == "copilot":
            env.update(ANTHROPIC_BASE_URL="https://gw.example.invalid", ANTHROPIC_AUTH_TOKEN="x")
    assert (shutil.which(binary, path=env["PATH"]) is not None) is present, \
        "precondition: harness presence on the writer's PATH"
    return env


def _write_harness(tmp_path, capability, overrides, env):
    plan = _plan(capability)
    steps = [{"step": step, "outcome": overrides.get(step, "installed")} for step in plan["required_steps"]]
    project = tmp_path / "project"
    write = subprocess.run(  # binary-guard: allow explicit --revision bypasses git
        [sys.executable, str(HELPER), "write", "--project-dir", str(project), "--revision", REVISION,
         "--capabilities", json.dumps([capability]), "--profile", "Standard",
         "--offered-steps", json.dumps([item["step"] for item in steps])],
        input=json.dumps(steps), env=env, capture_output=True, text=True, timeout=20,
    )
    return write, project


def _summary(project):
    return run(project, "summary")


# absent is narrowed to the two harnesses #2111 installs; Codex, Qwen and Gemma are #2116.
ABSENT_CAPABILITIES = ["antigravity", "copilot"]
NOT_ABSENT_CAPABILITIES = ["codex", "gemma", "qwen"]


def test_absent_capabilities_partition_the_harnesses():
    assert sorted(ABSENT_CAPABILITIES + NOT_ABSENT_CAPABILITIES) == sorted(HARNESS_STEPS)


@pytest.mark.parametrize("capability", NOT_ABSENT_CAPABILITIES)
def test_absent_claim_for_a_harness_without_an_absent_branch_is_rejected(tmp_path, capability):
    """#2111 HIGH-3 narrowing: codex/qwen/gemma blocks still write after a declined CLI, so their
    CLI step may not read absent even when the writer's probe would agree."""
    cli = HARNESS_STEPS[capability][0]
    own = [s for s in _module().CAPABILITY_REQUIRED[capability] if s != cli]
    overrides = {cli: "absent", **{step: "skipped" for step in own}}
    write, project = _write_harness(tmp_path, capability, overrides, _harness_env(tmp_path, capability, False))
    assert write.returncode != 0
    assert "receipt write FAILED" in write.stdout
    assert not (project / ".claude/cpp-install.json").exists()


@pytest.mark.parametrize("capability", ABSENT_CAPABILITIES)
def test_absent_harness_with_no_binary_on_writer_path_completes_as_absent(tmp_path, capability):
    """G1: absent is a supported outcome only when the writer's own probe agrees."""
    cli = HARNESS_STEPS[capability][0]
    plan = _plan(capability)
    own = [s for s in plan["required_steps"] if s != cli and s in _module().CAPABILITY_REQUIRED[capability]]
    overrides = {cli: "absent", **{step: "skipped" for step in own}}
    write, project = _write_harness(tmp_path, capability, overrides, _harness_env(tmp_path, capability, False))
    assert write.returncode == 0, write.stdout + write.stderr
    receipt = json.loads((project / ".claude/cpp-install.json").read_text())
    row = next(item for item in receipt["steps"] if item["step"] == cli)
    assert row["outcome"] == "absent"
    assert row["probe"] == f"HARNESS_PROBE: absent {HARNESS_STEPS[capability][2]}"
    summary = _summary(project)
    assert summary.returncode == 0, summary.stdout
    assert f"{capability}: absent (supported)" in summary.stdout


@pytest.mark.parametrize("capability", ABSENT_CAPABILITIES)
def test_claimed_absent_with_the_binary_on_writer_path_is_failed(tmp_path, capability):
    """R1: a self-asserted absent is overruled by the writer's own probe."""
    cli = HARNESS_STEPS[capability][0]
    own = [s for s in _module().CAPABILITY_REQUIRED[capability] if s != cli]
    overrides = {cli: "absent", **{step: "skipped" for step in own}}
    write, project = _write_harness(tmp_path, capability, overrides, _harness_env(tmp_path, capability, True))
    assert write.returncode == 0, write.stdout + write.stderr
    receipt = json.loads((project / ".claude/cpp-install.json").read_text())
    row = next(item for item in receipt["steps"] if item["step"] == cli)
    assert row["outcome"] == "FAILED" and "probe" not in row
    assert "step outcomes unchanged" not in write.stdout, write.stdout
    assert f"{cli} recorded FAILED: the writer's probe found the harness" in write.stdout, write.stdout
    summary = _summary(project)
    assert summary.returncode != 0 and "CPP Installation Complete" not in summary.stdout


def test_absent_on_a_step_outside_the_closed_list_is_rejected(tmp_path):
    write, project = _write_harness(tmp_path, "antigravity", {"agy-skills": "absent"},
                                    _harness_env(tmp_path, "antigravity", False))
    assert write.returncode != 0
    assert "receipt write FAILED" in write.stdout
    assert not (project / ".claude/cpp-install.json").exists()


def test_absent_probe_line_must_name_that_steps_harness(tmp_path):
    """Steward note 1: agy-cli carrying codex's absent line is not evidence for agy."""
    write, project = _write_harness(tmp_path, "antigravity",
                                    {"agy-cli": "absent", "agy-skills": "skipped", "agy-global-rules": "skipped"},
                                    _harness_env(tmp_path, "antigravity", False))
    assert write.returncode == 0, write.stdout
    path = project / ".claude/cpp-install.json"
    receipt = json.loads(path.read_text())
    row = next(item for item in receipt["steps"] if item["step"] == "agy-cli")
    assert row["probe"] == "HARNESS_PROBE: absent agy"
    row["probe"] = "HARNESS_PROBE: absent codex"
    path.write_text(json.dumps(receipt))
    status = run(project, "status")
    assert status.returncode != 0
    assert "receipt complete" not in status.stdout


def test_hand_written_absent_without_probe_line_is_invalid(tmp_path):
    write, project = _write_harness(tmp_path, "antigravity",
                                    {"agy-cli": "absent", "agy-skills": "skipped", "agy-global-rules": "skipped"},
                                    _harness_env(tmp_path, "antigravity", False))
    assert write.returncode == 0, write.stdout
    path = project / ".claude/cpp-install.json"
    receipt = json.loads(path.read_text())
    row = next(item for item in receipt["steps"] if item["step"] == "agy-cli")
    del row["probe"]
    path.write_text(json.dumps(receipt))
    assert "receipt complete" not in run(project, "status").stdout


def _module():
    spec = importlib.util.spec_from_file_location("cpp_install_receipt_2111", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _r2_receipt(tmp_path, capability, outcome_for_one):
    cli = HARNESS_STEPS[capability][0]
    own = [s for s in _module().CAPABILITY_REQUIRED[capability] if s != cli]
    assert own, f"{capability} must have a required step besides {cli}"
    write, project = _write_harness(tmp_path, capability, {cli: "installed", own[0]: outcome_for_one},
                                    _harness_env(tmp_path, capability, True))
    assert write.returncode == 0, write.stdout
    return json.loads((project / ".claude/cpp-install.json").read_text()), project


R2_CAPABILITIES = ["codex", "qwen", "gemma", "antigravity", "copilot"]


@pytest.mark.parametrize("capability", R2_CAPABILITIES)
def test_installed_cli_with_a_skipped_required_step_stays_incomplete(tmp_path, capability):
    """R2: the absent relaxation never applies while the CLI/gateway is present."""
    if capability == "copilot":
        # copilot's only required step is the gateway; exercise its required dependency instead.
        write, project = _write_harness(tmp_path, capability, {"copilot-gateway": "installed", "scripts": "skipped"},
                                        _harness_env(tmp_path, capability, True))
        assert write.returncode == 0, write.stdout
        receipt = json.loads((project / ".claude/cpp-install.json").read_text())
    else:
        receipt, project = _r2_receipt(tmp_path, capability, "skipped")
    module = _module()
    assert not module.complete(module.validate(receipt))
    assert _summary(project).returncode != 0


@pytest.mark.parametrize("capability", R2_CAPABILITIES)
def test_installed_cli_with_every_required_step_installed_is_complete(tmp_path, capability):
    """G2: the other direction - nothing absent, nothing skipped."""
    write, project = _write_harness(tmp_path, capability, {}, _harness_env(tmp_path, capability, True))
    assert write.returncode == 0, write.stdout
    assert _summary(project).returncode == 0


@pytest.mark.parametrize("capability", R2_CAPABILITIES)
def test_r2_goes_red_against_a_mutant_that_relaxes_every_skipped_step(tmp_path, capability):
    """The R2 cases can fail: a complete() that accepts any skipped step calls them complete."""
    module = _module()
    if capability == "copilot":
        write, project = _write_harness(tmp_path, capability, {"copilot-gateway": "installed", "scripts": "skipped"},
                                        _harness_env(tmp_path, capability, True))
        receipt = json.loads((project / ".claude/cpp-install.json").read_text())
    else:
        receipt, _ = _r2_receipt(tmp_path, capability, "skipped")

    def mutant(data):
        return all(item["outcome"] in {"installed", "already", "absent", "skipped", "declined"}
                   or (item["step"] == "host-ci" and item["outcome"] == "written") for item in data["steps"])

    data = module.validate(receipt)
    assert mutant(data), "the mutant must accept this receipt, or the case proves nothing"
    assert not module.complete(data)


def test_presets_8_and_9_require_the_probe_backed_step():
    module = _module()
    assert "agy-cli" in module.capability_plan(preset=8)["required_steps"]
    assert "copilot-gateway" in module.capability_plan(preset=9)["required_steps"]


def test_preset_9_cannot_complete_on_an_absent_claim_while_the_gateway_is_set(tmp_path):
    env = _harness_env(tmp_path, "copilot", True)
    plan = _module().capability_plan(preset=9)
    steps = [{"step": s, "outcome": "absent" if s == "copilot-gateway" else "installed"}
             for s in plan["required_steps"]]
    project = tmp_path / "project"
    write = subprocess.run(  # binary-guard: allow explicit --revision bypasses git
        [sys.executable, str(HELPER), "write", "--project-dir", str(project), "--revision", REVISION,
         "--preset", "9", "--profile", "Standard", "--offered-steps", json.dumps([s["step"] for s in steps])],
        input=json.dumps(steps), env=env, capture_output=True, text=True, timeout=20,
    )
    assert write.returncode == 0, write.stdout
    receipt = json.loads((project / ".claude/cpp-install.json").read_text())
    assert next(i for i in receipt["steps"] if i["step"] == "copilot-gateway")["outcome"] == "FAILED"
    assert run(project, "summary").returncode != 0


PRE_2111 = ROOT / "tests/fixtures/cpp-install-receipt/pre-2111-antigravity.json"


def _plant(tmp_path, data):
    project = tmp_path / "project"
    (project / ".claude").mkdir(parents=True)
    (project / ".claude/cpp-install.json").write_text(json.dumps(data))
    return project


def test_a_genuine_pre_2111_antigravity_receipt_still_reads_complete(tmp_path):
    """#2111 review: the fixture was written by the writer as of the base commit
    (before agy-cli was required); its recorded outcomes stand, no CLI row is invented."""
    data = json.loads(PRE_2111.read_text())
    assert data["schema"] == 2 and "agy-cli" not in data["offered_steps"], "precondition: a pre-#2111 receipt"
    project = _plant(tmp_path, data)
    result = run(project, "status")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CPP_INSTALL_RECEIPT: receipt complete" in result.stdout
    assert "agy-cli" not in (project / ".claude/cpp-install.json").read_text()


@pytest.mark.parametrize("mutation", ["offers-agy-status", "selects-copilot", "drops-agy-skills", "carries-absent"])
def test_the_pre_2111_reader_is_bounded(tmp_path, mutation):
    """Only the agy-cli requirement is waived, and only for a receipt carrying nothing #2111 added."""
    data = json.loads(PRE_2111.read_text())
    if mutation == "offers-agy-status":
        data["offered_steps"].append("agy-status")
        data["steps"].append({**data["steps"][-1], "step": "agy-status", "outcome": "skipped",
                              "exit_code": None, "user_scope": []})
    elif mutation == "selects-copilot":
        data["selected"]["requested"].append("copilot")
        data["selected"]["capabilities"].append("copilot")
    elif mutation == "carries-absent":
        data["steps"][2]["outcome"] = "absent"
        data["steps"][2]["probe"] = "HARNESS_PROBE: absent agy"
    else:
        data["offered_steps"].remove("agy-skills")
        data["steps"] = [s for s in data["steps"] if s["step"] != "agy-skills"]
    result = run(_plant(tmp_path, data), "status")
    assert result.returncode == 1
    assert "unreadable or invalid receipt" in result.stdout


def test_a_current_receipt_missing_its_cli_observation_is_incomplete(tmp_path):
    """Every other required step is recorded, so agy-cli is the sole incomplete row (#2111 pass 4)."""
    steps = [{"step": s, "outcome": "installed", "exit_code": 0}
             for s in ("commands", "stash-guard", "scripts", "permission-profile", "agy-skills", "agy-global-rules")]
    project = tmp_path / "project"
    write = run(project, "write", "--capabilities", '["antigravity"]', "--profile", "Standard", data=steps)
    assert write.returncode == 0, write.stdout + write.stderr
    rows = {r["step"]: r["outcome"] for r in json.loads((project / ".claude/cpp-install.json").read_text())["steps"]}
    assert [s for s, o in rows.items() if o not in {"installed", "already"}] == ["agy-cli"], rows
    assert rows["agy-cli"] == "unverified"
    result = run(project, "status")
    assert result.returncode == 1 and "CPP_INSTALL_RECEIPT: receipt incomplete" in result.stdout


def _no_harness_path(tmp_path):
    """A PATH with python3 but none of the harness CLIs, so an absent claim is confirmed."""
    bin_dir = tmp_path / "nobin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "python3").symlink_to(sys.executable)
    return str(bin_dir)


def _write_with_env(project, capabilities, steps, env):
    return subprocess.run(  # binary-guard: allow explicit --revision bypasses git
        [sys.executable, str(HELPER), "write", "--project-dir", str(project), "--revision", REVISION,
         "--capabilities", json.dumps(capabilities), "--profile", "Standard",
         "--offered-steps", json.dumps([s["step"] for s in steps])],
        input=json.dumps(steps), env=env, capture_output=True, text=True, timeout=30,
    )


BASE_STEPS = [{"step": "commands", "outcome": "installed"}, {"step": "stash-guard", "outcome": "already"}]
SCRIPT_STEPS = [{"step": "scripts", "outcome": "installed"}, {"step": "permission-profile", "outcome": "installed"}]


def _harness_out(project):
    return subprocess.run(  # binary-guard: allow runs the repo helper with sys.executable
        [sys.executable, str(HELPER), "harness", "--project-dir", str(project)],
        capture_output=True, text=True, timeout=10,
    ).stdout.splitlines()


@pytest.mark.parametrize(("name", "steps", "expected"), [
    ("r1-claimed-absent-overruled", [{"step": "copilot-gateway", "outcome": "absent"},
                                     {"step": "copilot-status", "outcome": "skipped"}], "failed managed=n/a"),
    ("failed-gateway-installed-status", [{"step": "copilot-gateway", "outcome": "FAILED"},
                                         {"step": "copilot-status", "outcome": "installed"}], "failed managed=n/a"),
])
def test_harness_lines_put_a_failed_cli_row_before_any_status_outcome(tmp_path, name, steps, expected):
    """#2111 pass 2 (b): the real writer turns a contradicted absence claim into FAILED; the
    harness line must say failed, not the status step's skipped or installed."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    (bin_dir / "claude").write_text("#!/bin/sh\necho 1.0.0\n")
    (bin_dir / "claude").chmod(0o755)
    env = dict(os.environ, PATH=str(bin_dir), ANTHROPIC_BASE_URL="https://gw.example.invalid",
               ANTHROPIC_AUTH_TOKEN="x")
    project = tmp_path / "project"
    assert _write_with_env(project, ["copilot"], BASE_STEPS + SCRIPT_STEPS + steps, env).returncode == 0
    receipt = json.loads((project / ".claude/cpp-install.json").read_text())
    assert next(r for r in receipt["steps"] if r["step"] == "copilot-gateway")["outcome"] == "FAILED"
    got = {line.split()[1]: " ".join(line.split()[2:]) for line in _harness_out(project)}
    assert got["copilot"] == expected, got


@pytest.mark.parametrize(("name", "capabilities", "extra", "expected"), [
    ("copilot-verified", ["copilot"], [{"step": "copilot-gateway", "outcome": "already"},
                                       {"step": "copilot-status", "outcome": "installed"}],
     {"copilot": "verified managed=n/a", "antigravity": "unselected managed=no"}),
    ("copilot-skipped", ["copilot"], [{"step": "copilot-gateway", "outcome": "already"},
                                      {"step": "copilot-status", "outcome": "skipped"}],
     {"copilot": "skipped managed=n/a"}),
    ("copilot-absent", ["copilot"], [{"step": "copilot-gateway", "outcome": "absent"},
                                     {"step": "copilot-status", "outcome": "skipped"}],
     {"copilot": "absent managed=n/a"}),
    ("agy-absent", ["antigravity"], [{"step": "agy-cli", "outcome": "absent"},
                                     {"step": "agy-skills", "outcome": "skipped"},
                                     {"step": "agy-global-rules", "outcome": "skipped"}],
     {"antigravity": "absent managed=no", "copilot": "unselected managed=n/a"}),
    ("agy-absent-skills-only", ["antigravity"], [{"step": "agy-cli", "outcome": "absent"},
                                                 {"step": "agy-skills", "outcome": "installed"},
                                                 {"step": "agy-global-rules", "outcome": "installed"}],
     {"antigravity": "absent managed=yes"}),
    ("agy-present-no-status", ["antigravity"], [{"step": "agy-cli", "outcome": "already"},
                                                {"step": "agy-skills", "outcome": "installed"},
                                                {"step": "agy-global-rules", "outcome": "installed"}],
     {"antigravity": "present managed=yes"}),
])
def test_harness_lines_distinguish_each_recorded_state(tmp_path, name, capabilities, extra, expected):
    """#2111 review: /cpp:status reads these lines; one aggregate verdict could not tell them apart."""
    steps = BASE_STEPS + (SCRIPT_STEPS if "copilot" in capabilities else []) + extra
    env = dict(os.environ, PATH=_no_harness_path(tmp_path))
    project = tmp_path / "project"
    assert _write_with_env(project, capabilities, steps, env).returncode == 0
    out = subprocess.run(  # binary-guard: allow runs the repo helper with sys.executable
        [sys.executable, str(HELPER), "harness", "--project-dir", str(project)],
        capture_output=True, text=True, timeout=10,
    ).stdout.splitlines()
    got = {line.split()[1]: " ".join(line.split()[2:]) for line in out}
    assert set(got) == {"codex", "qwen", "gemma", "antigravity", "copilot"}
    for cap, value in expected.items():
        assert got[cap] == value, (cap, got)


STATUS_DOC = ROOT / ".claude/commands/cpp/status.md"


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not on PATH")
@pytest.mark.parametrize(("skills", "selected", "rules_line"), [
    ("skipped", "no", "[-] Antigravity global rules: not-applicable"),
    ("installed", "yes", "[!] Antigravity global rules:"),
], ids=["absent-nothing-managed", "skills-only"])
def test_status_drift_selection_skips_a_supported_agy_absence(tmp_path, skills, selected, rules_line):
    """Step 8b, run through the real global-rules reader: absent agy with nothing managed is
    explicitly unselected, so a leftover empty ~/.gemini/config and a readable ~/.claude/CLAUDE.md
    give not-applicable, never drift (#2111 pass 2 (a)); skills-only, where the managed files WERE
    recorded installed, still expects them and reports the missing rules."""
    text = STATUS_DOC.read_text()
    start = "AGY_SELECTED=auto"
    stop = 'if [ -n "$CPP_DIR" ] && [ -f "$CPP_DIR/scripts/qwen-global-rules.py" ]; then'
    block = start + text.split(start, 1)[1].split(stop, 1)[0]
    assert "# CPP_STATUS_HARNESS_SELECTED_END" in block and "antigravity-global-rules.py" in block
    project = tmp_path / "project"
    home = tmp_path / "home"
    (home / ".gemini/config").mkdir(parents=True)
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\n", encoding="utf-8")
    assert not any((home / ".gemini/config").iterdir()), "precondition: a leftover EMPTY config directory"
    steps = BASE_STEPS + SCRIPT_STEPS + [{"step": "agy-cli", "outcome": "absent"},
                                         {"step": "agy-skills", "outcome": skills},
                                         {"step": "agy-global-rules", "outcome": skills}]
    env = {k: v for k, v in os.environ.items()
           if k not in ("CPP_INSTALL_DRIFT_AGY_SELECTED", "CPP_INSTALL_DRIFT_QWEN_SELECTED")}
    env.update(PATH=_no_harness_path(tmp_path) + os.pathsep + ISOLATED_PATH, HOME=str(home))
    assert shutil.which("agy", path=env["PATH"]) is None, "precondition: agy must be absent"
    assert _write_with_env(project, ["antigravity"], steps, env).returncode == 0
    result = subprocess.run(  # binary-guard: allow skipif guards bash
        ["bash", "-c", block + '\nprintf "AGY_SELECTED=%s DRIFT_ARGS=%s\\n" "$AGY_SELECTED" "${DRIFT_ARGS[*]}"'],
        cwd=project, env=dict(env, CPP_DIR=str(ROOT)), capture_output=True, text=True, timeout=120,
    )
    out = result.stdout + result.stderr
    # The real install-drift.sh ran (no stub) and received the explicit selection.
    assert f"AGY_SELECTED={selected} DRIFT_ARGS=--agy-selected {selected}" in out, out
    assert "antigravity skills " in out, "precondition: the real skills checker reported"
    agy_section = out.split("antigravity skills ", 1)[1].split("\n\n", 1)[0]
    assert rules_line in out, out
    if selected == "no":
        assert "[!] Antigravity global rules" not in out, out
        assert "not installed or unselected" in agy_section, agy_section
        assert "Reconcile Antigravity skills" not in out, out
    else:
        # skills-only: the checker examines the managed root (drift, or UNKNOWN on a dirty snapshot).
        assert "not installed or unselected" not in agy_section, agy_section


def _write_preset(project, preset, steps, env):
    return subprocess.run(  # binary-guard: allow explicit --revision bypasses git
        [sys.executable, str(HELPER), "write", "--project-dir", str(project), "--revision", REVISION,
         "--preset", str(preset), "--profile", "Standard", "--offered-steps", json.dumps([s["step"] for s in steps])],
        input=json.dumps(steps), env=env, capture_output=True, text=True, timeout=30,
    )


def test_preset_8_without_the_scripts_step_cannot_complete(tmp_path):
    """#2111 pass 2 (c): on a fresh host the scripts step is what installs ~/.claude/scripts/agy-run.py,
    which /agy:ask and /agy:status run. A preset-8 install that never ran it is not complete."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    (bin_dir / "agy").write_text("#!/bin/sh\necho 1.5.30\n")
    (bin_dir / "agy").chmod(0o755)
    env = dict(os.environ, PATH=str(bin_dir))
    agy_steps = [{"step": "agy-cli", "outcome": "already"}, {"step": "agy-skills", "outcome": "installed"},
                 {"step": "agy-global-rules", "outcome": "installed"}]
    project = tmp_path / "fresh"
    profile_only = [{"step": "permission-profile", "outcome": "installed"}]
    write = _write_preset(project, 8, BASE_STEPS + profile_only + agy_steps, env)
    assert write.returncode == 0, write.stdout + write.stderr
    receipt = json.loads((project / ".claude/cpp-install.json").read_text())
    incomplete = [r["step"] for r in receipt["steps"] if r["outcome"] not in {"installed", "already"}]
    assert incomplete == ["scripts"], f"scripts must be the sole missing step (#2111 pass 4): {incomplete}"
    summary = run(project, "summary")
    assert summary.returncode != 0 and "CPP Installation Complete" not in summary.stdout, summary.stdout
    done = tmp_path / "with-scripts"
    assert _write_preset(done, 8, BASE_STEPS + SCRIPT_STEPS + agy_steps, env).returncode == 0
    complete = run(done, "summary")
    assert complete.returncode == 0 and "CPP Installation Complete" in complete.stdout, complete.stdout


@pytest.mark.parametrize("strip", [("agy-cli",), ("agy-cli", "agy-status")], ids=["cli", "cli-and-status"])
def test_a_current_receipt_stripped_of_its_agy_rows_never_reads_as_pre_2111(tmp_path, strip):
    """#2111 pass 3 H2: the historical reader keys off a persisted writer marker, never off which
    steps are missing. A current custom ["scripts","antigravity"] receipt whose agy-cli FAILED,
    with agy-cli (and agy-status) stripped from both populations, must not read complete."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    env = dict(os.environ, PATH=str(bin_dir))
    steps = BASE_STEPS + SCRIPT_STEPS + [
        {"step": "agy-cli", "outcome": "FAILED", "exit_code": 1},
        {"step": "agy-status", "outcome": "skipped"},
        {"step": "agy-skills", "outcome": "installed"},
        {"step": "agy-global-rules", "outcome": "installed"},
    ]
    project = tmp_path / "project"
    assert _write_with_env(project, ["scripts", "antigravity"], steps, env).returncode == 0
    path = project / ".claude/cpp-install.json"
    data = json.loads(path.read_text())
    assert data["writer"] == _module().RECEIPT_WRITER, "precondition: the current writer marks its receipts"
    data["offered_steps"] = [s for s in data["offered_steps"] if s not in strip]
    data["steps"] = [row for row in data["steps"] if row["step"] not in strip]
    assert not set(strip) & {row["step"] for row in data["steps"]}, "precondition: rows stripped"
    path.write_text(json.dumps(data))
    summary = run(project, "summary")
    assert summary.returncode != 0 and "CPP Installation Complete" not in summary.stdout, summary.stdout
    module = _module()
    assert not module.pre_2111_population(data)


def test_a_writer_marker_on_a_schema_1_or_with_another_value_is_refused(tmp_path):
    module = _module()
    project = tmp_path / "project"
    assert _write_with_env(project, ["scripts", "antigravity"], BASE_STEPS + SCRIPT_STEPS,
                           dict(os.environ)).returncode == 0
    data = json.loads((project / ".claude/cpp-install.json").read_text())
    module.validate(json.loads(json.dumps(data)))
    with pytest.raises(ValueError, match="writer marker"):
        module.validate({**data, "writer": "1999"})
    # A GENUINE schema-1 tier receipt, valid as written, refused only for carrying the marker.
    tier = tmp_path / "tier"
    assert run(tier, "write", "--tier", "1", "--profile", "not-selected",
               data=[{"step": "commands", "outcome": "installed"},
                     {"step": "stash-guard", "outcome": "already"}]).returncode == 0
    legacy = json.loads((tier / ".claude/cpp-install.json").read_text())
    assert legacy["schema"] == 1 and "writer" not in legacy
    module.validate(json.loads(json.dumps(legacy)))
    with pytest.raises(ValueError, match="writer marker"):
        module.validate({**legacy, "writer": module.RECEIPT_WRITER})


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("git") is None, reason="bash and git required")
@pytest.mark.parametrize(("case", "expected_rc"), [("complete", 0), ("failed", 1), ("incomplete", 1),
                                                   ("stale", 1)])
def test_status_step_1c_keeps_the_receipt_verdict_exit_code(tmp_path, case, expected_rc):
    """#2111 pass 3 M2: Step 1c prints the harness lines after the status verdict, but the block
    exits with the verdict's code - a failed, incomplete or stale receipt never reads as success."""
    text = STATUS_DOC.read_text()
    block = text.split("# CPP_STATUS_RECEIPT_BEGIN", 1)[1].split("# CPP_STATUS_RECEIPT_END", 1)[0]
    head = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    steps = BASE_STEPS + [{"step": "copilot-gateway", "outcome": "already"}] + SCRIPT_STEPS
    if case == "failed":
        steps = [dict(s, outcome="FAILED", exit_code=1) if s["step"] == "scripts" else s for s in steps]
    elif case == "incomplete":
        steps = [s for s in steps if s["step"] != "scripts"]
    project = tmp_path / "project"
    write = subprocess.run(  # binary-guard: allow explicit --revision bypasses git
        [sys.executable, str(HELPER), "write", "--project-dir", str(project),
         "--revision", "b" * 40 if case == "stale" else head, "--capabilities", '["copilot"]',
         "--profile", "Standard", "--offered-steps", json.dumps([s["step"] for s in BASE_STEPS + SCRIPT_STEPS]
                                                               + ["copilot-gateway"])],
        input=json.dumps(steps), capture_output=True, text=True, timeout=30,
    )
    assert write.returncode == 0, write.stdout + write.stderr
    result = subprocess.run(  # binary-guard: allow skipif guards bash
        ["bash", "-c", block], cwd=project, env=dict(os.environ, CPP_DIR=str(ROOT)),
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == expected_rc, result.stdout + result.stderr
    assert "CPP_INSTALL_HARNESS: copilot " in result.stdout, "the harness lines are still printed"


def test_an_absent_claim_the_probe_cannot_check_says_so(tmp_path):
    """#2111 pass 3 M4: a probe that cannot answer is not evidence the harness was found. The row is
    still FAILED (conservative), but the message says the claim could not be checked."""
    checkout = tmp_path / "cpp"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "scripts/cpp-install-receipt.py").write_text(HELPER.read_text())
    (checkout / "scripts/cpp-harness-probe.py").write_text("import sys\nsys.exit(3)\n")
    project = tmp_path / "project"
    steps = BASE_STEPS + SCRIPT_STEPS + [{"step": "copilot-gateway", "outcome": "absent"}]
    write = subprocess.run(  # binary-guard: allow explicit --revision bypasses git
        [sys.executable, str(checkout / "scripts/cpp-install-receipt.py"), "write", "--project-dir", str(project),
         "--revision", REVISION, "--capabilities", '["copilot"]', "--profile", "Standard",
         "--offered-steps", json.dumps([s["step"] for s in steps])],
        input=json.dumps(steps), capture_output=True, text=True, timeout=30,
    )
    assert write.returncode == 0, write.stdout + write.stderr
    row = next(r for r in json.loads((project / ".claude/cpp-install.json").read_text())["steps"]
               if r["step"] == "copilot-gateway")
    assert row["outcome"] == "FAILED" and "probe" not in row
    assert "copilot-gateway recorded FAILED: the writer's probe could not check it" in write.stdout, write.stdout
    assert "found the harness" not in write.stdout


def test_the_pre_2111_reader_refuses_a_preset_8_receipt_missing_only_agy_cli(tmp_path):
    """#2111 pass 3 M6: start from a REAL preset-8 receipt with every prerequisite installed, drop the
    writer marker (as a hand-made or pre-marker file would lack it) and remove only agy-cli. The
    selection itself stays valid, so only the preset bound in the historical reader refuses it."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    (bin_dir / "agy").write_text("#!/bin/sh\necho 1.5.30\n")
    (bin_dir / "agy").chmod(0o755)
    steps = BASE_STEPS + SCRIPT_STEPS + [{"step": "agy-cli", "outcome": "already"},
                                         {"step": "agy-skills", "outcome": "installed"},
                                         {"step": "agy-global-rules", "outcome": "installed"}]
    project = tmp_path / "project"
    assert _write_preset(project, 8, steps, dict(os.environ, PATH=str(bin_dir))).returncode == 0
    path = project / ".claude/cpp-install.json"
    data = json.loads(path.read_text())
    assert data["selected"]["preset"] == 8 and "scripts" in data["selected"]["capabilities"]
    del data["writer"]
    data["offered_steps"].remove("agy-cli")
    data["steps"] = [row for row in data["steps"] if row["step"] != "agy-cli"]
    assert not {"agy-status", "copilot-gateway", "copilot-status"} & set(data["offered_steps"]), \
        "precondition: nothing else #2111 added remains, so only the preset bound can refuse it"
    path.write_text(json.dumps(data))
    result = run(project, "status")
    assert result.returncode == 1
    assert "unreadable or invalid receipt" in result.stdout, result.stdout


@pytest.mark.skipif(shutil.which("git") is None, reason="git required to stage a CI-shaped toolchain")
@pytest.mark.parametrize("git_staged", [True, False], ids=["ci-bin-git", "no-git"])
def test_writer_resolves_the_revision_under_a_ci_shaped_path(tmp_path, git_staged):
    """#2111 pass 4 HIGH: CI's image has no system git; .woodpecker.yml stages one in .ci-bin. A fixture
    PATH must carry that staged directory, and the real writer then resolves the checkout revision
    from it. Without git on PATH the writer cannot, which is what the old /usr/bin:/bin fixtures hit."""
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "python3").symlink_to(sys.executable)
    ci_bin = tmp_path / ".ci-bin"
    ci_bin.mkdir()
    if git_staged:
        (ci_bin / "git").symlink_to(shutil.which("git"))
    path = os.pathsep.join([str(tools), str(ci_bin)])
    assert (shutil.which("git", path=path) is not None) is git_staged, "precondition: git only where staged"
    assert shutil.which("python3", path=path) == str(tools / "python3")
    project = tmp_path / "project"
    steps = BASE_STEPS + SCRIPT_STEPS + [{"step": "copilot-gateway", "outcome": "already"}]
    write = subprocess.run(  # binary-guard: allow runs the repo helper with sys.executable only
        [sys.executable, str(HELPER), "write", "--project-dir", str(project), "--cpp-dir", str(ROOT),
         "--capabilities", '["copilot"]', "--profile", "Standard",
         "--offered-steps", json.dumps([s["step"] for s in steps])],
        input=json.dumps(steps), env=dict(os.environ, PATH=path), capture_output=True, text=True, timeout=30,
    )
    head = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    if git_staged:
        assert write.returncode == 0, write.stdout + write.stderr
        receipt = json.loads((project / ".claude/cpp-install.json").read_text())
        assert receipt["cpp_revision"] == head
    else:
        assert write.returncode != 0 and not (project / ".claude/cpp-install.json").exists(), write.stdout



@pytest.mark.parametrize(("gateway", "status", "expected"), [
    ("skipped", "installed", "skipped"),
    ("declined", "installed", "skipped"),
    ("already", "FAILED", "failed"),
    ("already", "unverified", "failed"),
    ("already", "installed", "verified"),
    ("already", "skipped", "skipped"),
], ids=["skipped-cli-installed-status", "declined-cli-installed-status", "present-cli-failed-status",
        "present-cli-unverified-status", "present-cli-verified", "present-cli-skipped-status"])
def test_harness_state_never_claims_more_than_the_cli_row_supports(tmp_path, gateway, status, expected):
    """#2111 pass 4 MEDIUM (3): a status row can only refine a present CLI - a skipped gateway with an
    installed status is not verified, and a present gateway with a FAILED status is not present."""
    steps = BASE_STEPS + SCRIPT_STEPS + [{"step": "copilot-gateway", "outcome": gateway},
                                         {"step": "copilot-status", "outcome": status}]
    project = tmp_path / "project"
    write = _write_with_env(project, ["copilot"], steps, dict(os.environ))
    assert write.returncode == 0, write.stdout + write.stderr
    got = {line.split()[1]: line.split()[2] for line in _harness_out(project)}
    assert got["copilot"] == expected, got


@pytest.mark.parametrize("extra", [
    [{"step": "copilot-gateway", "outcome": "absent"}, {"step": "copilot-status", "outcome": "skipped"}],
    [{"step": "agy-cli", "outcome": "already"}],
    [{"step": "agy-status", "outcome": "skipped"}],
], ids=["copilot", "agy-cli", "agy-status"])
def test_tier_receipts_refuse_the_new_harness_steps(tmp_path, extra):
    """#2111 pass 4 MEDIUM (4): no historical tier selected Copilot or the new AGY CLI steps, so the
    schema-1 tier interface refuses them at write and a planted tier receipt carrying them is invalid."""
    data = [{"step": "commands", "outcome": "installed"}, {"step": "stash-guard", "outcome": "already"},
            {"step": "scripts", "outcome": "installed"}, {"step": "permission-profile", "outcome": "installed"}]
    write = run(tmp_path / "w", "write", "--tier", "2", "--profile", "Standard", data=data + extra)
    assert write.returncode != 0 and not (tmp_path / "w/.claude/cpp-install.json").exists(), write.stdout
    ok = run(tmp_path / "p", "write", "--tier", "2", "--profile", "Standard", data=data)
    assert ok.returncode == 0, ok.stdout
    path = tmp_path / "p/.claude/cpp-install.json"
    receipt = json.loads(path.read_text())
    assert receipt["schema"] == 1, "precondition: a genuine tier receipt"
    template = receipt["steps"][0]
    for row in extra:
        receipt["offered_steps"].append(row["step"])
        receipt["steps"].append({**template, "step": row["step"], "outcome": row["outcome"],
                                 "exit_code": None, "user_scope": []})
        if row["outcome"] == "absent":
            receipt["steps"][-1]["probe"] = "HARNESS_PROBE: absent copilot-gateway"
    path.write_text(json.dumps(receipt))
    status = run(tmp_path / "p", "status")
    assert status.returncode == 1 and "unreadable or invalid receipt" in status.stdout, status.stdout


def test_an_unavailable_probe_never_satisfies_the_contradicted_absent_bad_case(tmp_path):
    """#2111 pass 4 MEDIUM (5): the control's bad-claimed-absent-agy case is a CONTRADICTED claim.
    A writer whose own probe cannot run still records agy-cli FAILED with no probe line - the same
    rows - but its message says it could not check, so the control must answer unknown, not BAD."""
    gate_dir = tmp_path / "gate"
    gate_dir.mkdir()
    gate = gate_dir / "cpp-install-receipt.py"
    gate.write_text(HELPER.read_text())
    assert not (gate_dir / "cpp-harness-probe.py").exists(), "precondition: no probe beside the writer"
    case = ROOT / "controls/cpp-install-receipt/cases/bad-claimed-absent-agy"
    result = subprocess.run(  # binary-guard: allow runs the repo control runner with sys.executable only
        [sys.executable, str(ROOT / "controls/cpp-install-receipt/run-case.py"), str(gate), str(case)],
        capture_output=True, text=True, timeout=120,
    )
    assert "could not check it" in result.stdout, "precondition: the writer's probe was unavailable"
    assert result.returncode == 2, result.stdout + result.stderr
    assert "the writer's probe did not find agy" in result.stdout


def _status_8b(home, project, env):
    text = STATUS_DOC.read_text()
    start = "AGY_SELECTED=auto"
    stop = 'if [ -n "$CPP_DIR" ] && [ -f "$CPP_DIR/scripts/qwen-global-rules.py" ]; then'
    block = start + text.split(start, 1)[1].split(stop, 1)[0]
    result = subprocess.run(  # binary-guard: allow skipif guards bash
        ["bash", "-c", block + '\nprintf "AGY_SELECTED=%s\\n" "$AGY_SELECTED"'],
        cwd=project, env=dict(env, CPP_DIR=str(ROOT)), capture_output=True, text=True, timeout=120,
    )
    return result.stdout + result.stderr


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not on PATH")
def test_an_absent_receipt_never_hides_drift_another_project_installed_into_the_home(tmp_path):
    """#2111 pass 4 MEDIUM (2): project A recorded agy absent with nothing managed; project B then
    installed CPP's managed GEMINI.md into the same HOME, and it was later damaged. Status from A
    must judge the HOME (auto) and report the drift - the receipt describes A's run, not the HOME."""
    home = tmp_path / "home"
    (home / ".gemini/config").mkdir(parents=True)
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\nKeep edits scoped.\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if k not in ("CPP_INSTALL_DRIFT_AGY_SELECTED", "CPP_INSTALL_DRIFT_QWEN_SELECTED")}
    env.update(PATH=_no_harness_path(tmp_path) + os.pathsep + ISOLATED_PATH, HOME=str(home))
    project_a = tmp_path / "project-a"
    steps = BASE_STEPS + SCRIPT_STEPS + [{"step": "agy-cli", "outcome": "absent"},
                                         {"step": "agy-skills", "outcome": "skipped"},
                                         {"step": "agy-global-rules", "outcome": "skipped"}]
    assert _write_with_env(project_a, ["antigravity"], steps, env).returncode == 0
    # Project B: the real writer installs CPP's managed GEMINI.md into the shared HOME.
    written = subprocess.run(  # binary-guard: allow runs the repo helper with sys.executable only
        [sys.executable, "-B", str(ROOT / "scripts/antigravity-global-rules.py"), "--write", "--selected", "yes",
         "--home", str(home)], env=env, capture_output=True, text=True, timeout=60)
    assert written.returncode == 0, written.stdout + written.stderr
    rules = home / ".gemini/config/GEMINI.md"
    assert "cpp-antigravity-global-rules" in rules.read_text().splitlines()[0], "precondition: CPP-managed"
    assert "[x] ~/.gemini/config/GEMINI.md: current" in _status_8b(home, project_a, env), "precondition: current"
    rules.write_text(rules.read_text() + "\nhand edit after install\n")
    out = _status_8b(home, project_a, env)
    assert "AGY_SELECTED=auto" in out, out
    assert "[!] Antigravity global rules:" in out and "not-applicable" not in out, out
