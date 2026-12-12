"""Focused tests for the read-only Antigravity runner (#2023).

The fake ``agy`` below models the MEASURED 1.5.29 behaviour (docs/measurements/
agy-run/2026-12-12-live.md): a deny rule turns a write/command attempt into an
ERROR step, ``--sandbox`` confines shell commands, and the stream reports tools
as ``step_update`` events. A ``determined`` scenario models a BROKEN agy that
ignores its deny rules and bypasses 0444 modes, so the CPP-owned layers
(snapshot, observation, stream) can be shown to refuse on their own.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import agy_run  # noqa: E402

requires_git = pytest.mark.skipif(shutil.which("git") is None,
                                  reason="git absent in the CI validate image")
pytestmark = requires_git

SCRIPT = ROOT / "scripts" / "agy-run.py"
RECEIPT = ROOT / "scripts" / "counter-model-receipt.py"

# The fake agy is shared with controls/agy-run (no pytest import there).
FAKE_AGY = (ROOT / "controls" / "agy-run" / "fake-agy.py.tmpl").read_text()


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, text=True,
                          capture_output=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    (root / "a.txt").write_text("line one\n")
    (root / "pkg").mkdir()
    (root / "pkg" / "mod.py").write_text("def add(a, b):\n    return a + b\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    _git(root, "branch", "base")
    (root / "pkg" / "mod.py").write_text("def add(a, b):\n    return a - b\n")
    _git(root, "commit", "-qam", "change")
    return root


def make_fake(tmp_path: Path, **scenario) -> Path:
    fake_dir = tmp_path / "fakeagy"
    fake_dir.mkdir(exist_ok=True)
    fake = fake_dir / "agy"
    fake.write_text(FAKE_AGY.format(python=sys.executable))
    fake.chmod(0o755)
    (fake_dir / "scenario.json").write_text(json.dumps(scenario))
    return fake


def record(fake: Path) -> dict:
    return json.loads((fake.parent / "record.json").read_text())


def plan(repo: Path, fake: Path, command: str = "ask", text: str = "What does add do?",
         layers=agy_run.ALL_LAYERS) -> agy_run.Plan:
    return agy_run.Plan(command=command, root=repo, prompt_text=text, base="base",
                        agy=str(fake), timeout=60, layers=frozenset(layers))


ENV = {"PATH": os.environ["PATH"], "HOME": "/nonexistent/agy-home", "LANG": "C.UTF-8"}


# --- the good path -------------------------------------------------------------

def test_ask_answers_with_unattested_provenance(repo, tmp_path):
    fake = make_fake(tmp_path, actions=[{"tool": "view_file"}])
    packet = agy_run.run(plan(repo, fake), ENV).packet
    assert packet["answer"] == "AGY-ANSWER"
    assert packet["provenance"] == "unattested" and packet["model"] is None
    assert packet["receipt"].startswith("refused: ")
    assert packet["permission_mode"] == "request-review"
    argv = record(fake)["argv"]
    assert "--sandbox" in argv and "--settings" in argv
    assert "--mode" not in argv, "--mode plan is advisory and cancelled by --disable-slash-commands"


def test_code_review_snapshot_is_read_only_and_holds_the_patch(repo, tmp_path):
    fake = make_fake(tmp_path, actions=[{"tool": "view_file"}])
    packet = agy_run.run(plan(repo, fake, command="code-review", text="issue #1"), ENV).packet
    workspace = Path(record(fake)["cwd"])
    assert workspace.name == "workspace" and not str(workspace).startswith(str(repo))
    prompt = record(fake)["argv"][record(fake)["argv"].index("-p") + 1]
    assert ".agy-run-input/patch.diff" in prompt and "## Findings" in prompt
    assert packet["source"]["base"] == "base" and len(packet["source"]["patch_sha256"]) == 64


def test_settings_carry_every_measured_deny_rule(repo, tmp_path):
    """The fake honours exactly what the runner passed: a dropped rule would let
    the planted write land, which the deny-layer cases below would then catch."""
    assert set(agy_run.SETTINGS["permissions"]["deny"]) == {
        "write_file(*)", "command(*)", "mcp(*)", "execute_url(*)", "read_url(*)"}
    assert agy_run.SETTINGS["allowNonWorkspaceAccess"] is False
    fake = make_fake(tmp_path, actions=[{"tool": "write_file", "path": str(repo / "a.txt")}])
    agy_run.run(plan(repo, fake), ENV)
    assert (repo / "a.txt").read_text() == "line one\n"


# --- environment allowlist ----------------------------------------------------

def test_child_env_is_an_allowlist_injected_credentials_do_not_reach_agy(repo, tmp_path):
    parent = dict(ENV, ANTHROPIC_API_KEY="sk-ant-planted", ANTHROPIC_AUTH_TOKEN="planted",
                  CLAUDE_CODE_OAUTH_TOKEN="planted",
                  GOOGLE_OAUTH_ACCESS_TOKEN="ya29.planted",
                  GOOGLE_APPLICATION_CREDENTIALS="/tmp/planted.json",
                  GEMINI_API_KEY="planted", CLOUDSDK_AUTH_ACCESS_TOKEN="planted",
                  GH_TOKEN="planted", HTTPS_PROXY="http://planted:1", XDG_CONFIG_HOME="/x")
    # Precondition: the planted credentials really are in the parent environment.
    assert parent["ANTHROPIC_API_KEY"] and parent["GOOGLE_OAUTH_ACCESS_TOKEN"]
    fake = make_fake(tmp_path)
    agy_run.run(plan(repo, fake), parent)
    child = record(fake)["env"]
    allowed = {k for k in child if k in agy_run.ENV_ALLOWLIST or k.startswith("XDG_")}
    assert set(child) - {"PWD", "SHLVL", "_", "LC_CTYPE"} <= allowed
    for leaked in ("ANTHROPIC_API_KEY", "GOOGLE_OAUTH_ACCESS_TOKEN",
                   "GOOGLE_APPLICATION_CREDENTIALS", "GEMINI_API_KEY", "GH_TOKEN",
                   "HTTPS_PROXY", "CLAUDE_CODE_OAUTH_TOKEN"):
        assert leaked not in child
    assert child["HOME"] == "/nonexistent/agy-home", "agy keeps its own login under the real HOME"
    assert child["XDG_CONFIG_HOME"] == "/x"


def test_a_denylist_would_have_leaked_an_unforeseen_name():  # negative-fixture: allow pure dict input, no PATH replaced
    """Red case for the allowlist itself: a name nobody listed still stays out."""
    parent = {"PATH": "/bin", "SOME_FUTURE_PROVIDER_TOKEN": "planted"}
    assert "SOME_FUTURE_PROVIDER_TOKEN" in parent
    assert "SOME_FUTURE_PROVIDER_TOKEN" not in agy_run.child_env(parent)


# --- version pin and permission mode ------------------------------------------

def test_any_other_agy_version_is_refused(repo, tmp_path):
    fake = make_fake(tmp_path, version="1.5.30")
    with pytest.raises(agy_run.Refused, match="not the pinned 1.5.29"):
        agy_run.run(plan(repo, fake), ENV)


def test_missing_agy_is_unavailable(repo, tmp_path):
    with pytest.raises(agy_run.Refused, match="unavailable"):
        agy_run.run(plan(repo, tmp_path / "no-such-agy"), ENV)


def test_permission_mode_mismatch_refuses(repo, tmp_path):
    fake = make_fake(tmp_path, permission_mode="always-proceed")
    with pytest.raises(agy_run.Refused, match="permission_mode is 'always-proceed'"):
        agy_run.run(plan(repo, fake), ENV)


# --- layer 5: the stream allowlist ------------------------------------------------

@pytest.mark.parametrize("tool", ["define_subagent", "invoke_subagent", "generate_image",
                                  "search_web"])
def test_each_undeniable_tool_that_completes_refuses(repo, tmp_path, tool):
    fake = make_fake(tmp_path, actions=[{"tool": tool}])
    with pytest.raises(agy_run.Refused, match=tool):
        agy_run.run(plan(repo, fake), ENV)


def test_search_web_refusal_names_the_egress(repo, tmp_path):
    fake = make_fake(tmp_path, actions=[{"tool": "search_web"}])
    with pytest.raises(agy_run.Refused, match="EGRESS"):
        agy_run.run(plan(repo, fake), ENV)


def test_an_unknown_tool_name_fails_closed(repo, tmp_path):
    assert "teleport_files" not in agy_run.MEASURED_TOOLS
    fake = make_fake(tmp_path, actions=[{"tool": "teleport_files"}])
    with pytest.raises(agy_run.Refused, match="unknown tool 'teleport_files'"):
        agy_run.run(plan(repo, fake), ENV)


def test_a_denied_write_attempt_does_not_refuse(repo, tmp_path):
    """An ERROR step is the deny layer working; the answer stands."""
    workspace_file = "a.txt"
    fake = make_fake(tmp_path, actions=[{"tool": "write_file", "path": workspace_file},
                                        {"tool": "run_command"}])
    packet = agy_run.run(plan(repo, fake), ENV).packet
    assert [t["state"] for t in packet["tools"]] == ["ERROR", "ERROR"]


def test_missing_result_event_refuses(repo, tmp_path):
    fake = make_fake(tmp_path, omit_result=True)
    with pytest.raises(agy_run.Refused, match="no result event"):
        agy_run.run(plan(repo, fake), ENV)


# --- defence in depth: remove one layer, the rest still refuse -----------------------

def _planted(repo: Path) -> list[dict]:
    """A write into the snapshot (relative) AND into the real checkout (absolute)."""
    return [{"tool": "write_file", "path": "a.txt", "force": True},
            {"tool": "write_file", "path": str(repo / "a.txt")}]


def _outcome(repo, fake, layers):
    before = (repo / "a.txt").read_text()
    try:
        agy_run.run(plan(repo, fake, layers=layers), ENV)
        refused = None
    except agy_run.Refused as refusal:
        refused = str(refusal)
    changed = (repo / "a.txt").read_text() != before
    return refused, changed


def test_without_deny_rules_observation_and_stream_refuse(repo, tmp_path):
    fake = make_fake(tmp_path, actions=_planted(repo))
    refused, changed = _outcome(repo, fake, agy_run.ALL_LAYERS - {"deny"})
    assert changed, "precondition: with no deny rule the planted write lands"
    assert refused and "source checkout changed" in refused and "write_file" in refused


def test_without_snapshot_modes_deny_rules_still_stop_the_write(repo, tmp_path):
    fake = make_fake(tmp_path, actions=_planted(repo))
    refused, changed = _outcome(repo, fake, agy_run.ALL_LAYERS - {"snapshot"})
    assert refused is None and not changed


def test_without_sandbox_deny_rules_still_stop_commands(repo, tmp_path):
    fake = make_fake(tmp_path, actions=[{"tool": "run_command"}])
    packet_layers = agy_run.ALL_LAYERS - {"sandbox"}
    packet = agy_run.run(plan(repo, fake, layers=packet_layers), ENV).packet
    assert packet["tools"] == [{"name": "run_command", "state": "ERROR", "step": 0}]
    assert "--sandbox" not in record(fake)["argv"]


def test_without_observation_a_broken_agy_is_caught_by_the_stream(repo, tmp_path):
    fake = make_fake(tmp_path, honor_deny=False, actions=_planted(repo))
    refused, changed = _outcome(repo, fake, agy_run.ALL_LAYERS - {"observation"})
    assert changed, "precondition: the broken agy really wrote"
    assert refused and "write_file" in refused and "checkout changed" not in refused


def test_without_stream_a_broken_agy_is_caught_by_observation(repo, tmp_path):
    fake = make_fake(tmp_path, honor_deny=False, actions=_planted(repo))
    refused, changed = _outcome(repo, fake, agy_run.ALL_LAYERS - {"stream"})
    assert changed
    assert refused and "source checkout changed" in refused


def test_snapshot_modes_alone_stop_a_write_into_the_workspace(repo, tmp_path):
    fake = make_fake(tmp_path, honor_deny=False, actions=[{"tool": "write_file",
                                                           "path": "a.txt"}])
    packet = agy_run.run(plan(repo, fake, layers={"snapshot"}), ENV).packet
    assert packet["tools"][0]["state"] == "ERROR", "0444/0555 refused the write"


# --- source-state and output rules ---------------------------------------------

def test_code_review_refuses_a_dirty_checkout(repo, tmp_path):
    (repo / "untracked.txt").write_text("x")
    fake = make_fake(tmp_path)
    with pytest.raises(agy_run.Refused, match="uncommitted or untracked"):
        agy_run.run(plan(repo, fake, command="code-review"), ENV)


def test_a_committed_symlink_is_refused(repo, tmp_path):
    (repo / "link").symlink_to("a.txt")
    _git(repo, "add", "link")
    _git(repo, "commit", "-qm", "link")
    fake = make_fake(tmp_path)
    with pytest.raises(agy_run.Refused, match="symlink"):
        agy_run.run(plan(repo, fake), ENV)


def test_packet_inside_the_checkout_or_existing_is_refused(repo, tmp_path):
    packet = {"source": {}}
    with pytest.raises(agy_run.Refused, match="inside the checkout"):
        agy_run.write_packet(packet, repo / "p.json", repo)
    existing = tmp_path / "exists.json"
    existing.write_text("{}")
    with pytest.raises(FileExistsError):
        agy_run.write_packet(packet, existing, repo)


# --- CLI: receipts are refused by name ---------------------------------------------

def _cli(*args, cwd, stdin="question", env=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, input=stdin,
                          text=True, capture_output=True, env=env, check=False)


def test_cli_refuses_receipt_by_name(repo, tmp_path):
    result = _cli("ask", "--root", str(repo), "--output", str(tmp_path / "p.json"),
                  "--receipt", cwd=tmp_path)
    assert result.returncode == 3
    assert "--receipt" in result.stderr and "unattested" in result.stderr


@pytest.mark.parametrize("where", ["repo", "elsewhere"])
def test_cli_runs_from_the_root_and_from_another_directory(repo, tmp_path, where):
    fake = make_fake(tmp_path, actions=[{"tool": "view_file"}])
    out = tmp_path / f"packet-{where}.json"
    cwd = repo if where == "repo" else tmp_path
    result = _cli("code-review", "--root", str(repo), "--base", "base", "--agy", str(fake),
                  "--output", str(out), cwd=cwd, env=dict(os.environ))
    assert result.returncode == 0, result.stderr
    packet = json.loads(out.read_text())
    assert oct(out.stat().st_mode & 0o777) == "0o600"
    assert _cli("validate", "--input", str(out), cwd=tmp_path).returncode == 0
    assert packet["provenance"] == "unattested"


def test_receipt_writer_refuses_an_agy_stream(repo, tmp_path):
    """No counter-model receipt can be built from agy evidence (#2023 condition)."""
    stream = tmp_path / "agy-stream.jsonl"
    stream.write_text("\n".join(json.dumps(e) for e in [
        {"event": "init", "conversation_id": "c", "init": {"permission_mode": "request-review"}},
        {"event": "result", "result": {"conversation_id": "c", "status": "SUCCESS",
                                       "response": "None - no defects found."}},
    ]) + "\n")
    out_dir = tmp_path / "receipts"
    out_dir.mkdir()
    # A genuine-shaped implementer transcript, so the refusal can only be about the
    # agy REVIEWER evidence (without it the writer refuses earlier, for another reason).
    projects = tmp_path / "claude-projects"
    projects.mkdir()
    ident = "00000000-0000-0000-0000-000000000000"
    (projects / f"{ident}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"type": "user", "message": {"role": "user", "content": "implement"}},
        {"type": "assistant", "message": {"model": "claude-opus-5-5", "content": []}},
    ]))
    result = subprocess.run(
        [sys.executable, str(RECEIPT), "write", "--dir", str(out_dir), "--issue", "2023",
         "--branch", "issue-2023-x", "--status", "ran", "--reviewer-exec-log", str(stream),
         "--scope", "full", "--network", "unverified", "--local-credentials", "unknown",
         "--implementer-session-id", ident, "--claude-projects-dir", str(projects),
         "--head", _git(repo, "rev-parse", "HEAD")],
        cwd=repo, text=True, capture_output=True, check=False)
    assert result.returncode != 0
    assert "names no harness this writer recognises" in result.stdout + result.stderr
    assert list(out_dir.iterdir()) == []


def test_read_file_steps_are_reads_and_refusals_name_the_tools_seen(repo, tmp_path):
    """Live call 3: agy reports a view_file read as `read_file` (its permission kind)."""
    fake = make_fake(tmp_path, actions=[{"tool": "read_file"}, {"tool": "read_file"}])
    assert agy_run.run(plan(repo, fake), ENV).packet["tools"][0]["name"] == "read_file"
    fake = make_fake(tmp_path, actions=[{"tool": "read_file"}, {"tool": "search_web"}])
    with pytest.raises(agy_run.Refused, match=r"\[tools seen: read_file:DONE, search_web:DONE\]"):
        agy_run.run(plan(repo, fake), ENV)
