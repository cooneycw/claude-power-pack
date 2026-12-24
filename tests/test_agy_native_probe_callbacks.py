"""#1889 B2b-2b: the measured native callbacks, against a FAKE agy on PATH.

No real agy, no GitHub and no real HOME: every test points PATH at a fixture
``agy`` script and HOME at a fixture directory. The fake records each argv it
receives so the exact measured syntax is asserted, and answers from files the
test writes (version, help text, stream). The last test runs the real entry
script's ``check`` mode in a subprocess under an audit hook and shows it opens
nothing under HOME (item 12).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib.host_update import probe_native as pn  # noqa: E402
from lib.host_update.probe_authority import Binding  # noqa: E402

BINDING = Binding(head="a" * 40, lane="ambient-session", operation="version", run="r",
                  now=datetime(2026, 12, 11, tzinfo=timezone.utc))

FAKE = """#!{python}
import json, os, sys
state = os.environ["FAKE_AGY_STATE"]
with open(os.path.join(state, "argv.jsonl"), "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
if args == ["--version"]:
    print(open(os.path.join(state, "version")).read().strip())
    exit_path = os.path.join(state, "version_exit")
    sys.exit(int(open(exit_path).read()) if os.path.exists(exit_path) else 0)
if args == ["--help"]:
    sys.stdout.write(open(os.path.join(state, "help")).read())
    sys.exit(int(open(os.path.join(state, "help_exit")).read()))
if args[:1] == ["-p"]:
    sys.stdout.write(open(os.path.join(state, "stream")).read())
    sys.exit(0)
sys.exit(64)
"""

HELP = """Usage of agy:
  --version  x

Available subcommands:
  login           Sign in to your account
  logout          Sign out and clear saved credentials
  mcp             Manage MCP servers
  plugin          Manage plugins
  update          Update CLI
"""

SKILL = """---
name: code-quality
description: fixture
---

# Code Quality Skill

The fixture body line that only the installed file holds.

More text.
"""
EXPECTED_LINE = "The fixture body line that only the installed file holds."


def stream(answer: str, tools=()) -> str:
    events = [{"event": "init", "conversation_id": "A", "init": {"permission_mode": "request-review"}}]
    for index, (name, state) in enumerate(tools):
        events.append({"event": "step_update", "step_update": {
            "conversation_id": "A", "step_index": index, "state": state, "step_type": "tool",
            "tool_name": name}})
    events.append({"event": "result", "result": {"conversation_id": "A", "status": "SUCCESS",
                                                 "response": answer}})
    return "".join(json.dumps(event) + "\n" for event in events)


def _bump_patch(version: str, delta: int) -> str:
    core = version.split("-", 1)[0].split("+", 1)[0]
    parts = core.split(".")
    assert len(parts) >= 3 and all(p.isdigit() for p in parts[:3]), f"non-semver version: {version!r}"
    return f"{parts[0]}.{parts[1]}.{int(parts[2]) + delta}"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    agy = bindir / "agy"
    agy.write_text(FAKE.format(python=sys.executable))
    agy.chmod(0o755)
    newest = pn.agy_run.AGY_MEASURED_VERSIONS[-1]
    (state / "version").write_text(f"{newest}\n")
    (state / "help").write_text(HELP)
    (state / "help_exit").write_text("0")
    (state / "stream").write_text(stream(EXPECTED_LINE))
    home = tmp_path / "home"
    skill = home / ".gemini" / "config" / "skills" / "code-quality" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(SKILL)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    assert shutil.which("agy") == str(agy)  # precondition: the fixture agy is the one found
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("FAKE_AGY_STATE", str(state))
    # FAKE_AGY_STATE is outside agy_run's child-env allowlist; pass it through for the fixture only.
    real_env = pn._env
    monkeypatch.setattr(pn, "_env", lambda: {**real_env(), "FAKE_AGY_STATE": str(state)})
    assert len(pn.agy_run.AGY_MEASURED_VERSIONS) >= 1

    class Fake:
        def __init__(self):
            self.state, self.home, self.skill = state, home, skill

        def argv(self):
            path = state / "argv.jsonl"
            return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    return Fake()


def test_version_runs_exactly_agy_version(fake):
    newest = pn.agy_run.AGY_MEASURED_VERSIONS[-1]
    assert pn.version(BINDING) == {"version": newest, "measured": True}
    assert fake.argv() == [["--version"]]


def test_unmeasured_version_is_reported_not_failed(fake, capfd):
    """#2220 D2: the probe follows agy-run; an unmeasured version runs, flagged."""
    next_ver = _bump_patch(pn.agy_run.AGY_MEASURED_VERSIONS[-1], 1)
    assert next_ver not in pn.agy_run.AGY_MEASURED_VERSIONS
    (fake.state / "version").write_text(f"{next_ver}\n")
    assert pn.version(BINDING) == {"version": next_ver, "measured": False}
    assert f"'{next_ver}' is not in measured versions" in capfd.readouterr().err
    assert fake.argv() == [["--version"]]


def test_nonzero_version_exit_is_named_apart_from_malformed_output(fake):
    """#2220 Codex pass 1: a measured version printed by a failing --version is an
    unsuccessful run, not format drift; both diagnostics stay closed text."""
    newest = pn.agy_run.AGY_MEASURED_VERSIONS[-1]
    (fake.state / "version").write_text(f"{newest}\n")
    (fake.state / "version_exit").write_text("1")
    label = re.escape(pn.agy_run.measured_versions_label())
    with pytest.raises(pn.ProbeFailed, match=rf"\Aagy --version exited non-zero \(measured: {label}\)\Z"):
        pn.version(BINDING)
    assert fake.argv() == [["--version"]]


def test_malformed_version_fails_and_runs_nothing_else(fake):
    expected_label = re.escape(pn.agy_run.measured_versions_label())
    (fake.state / "version").write_text("not-a-version\n")
    for step in (pn.version, pn.help_text, pn.skill_run):
        with pytest.raises(pn.ProbeFailed,
                           match=rf"did not report a well-formed version \(measured: {expected_label}\)"):
            step(BINDING)
    assert fake.argv() == [["--version"], ["--version"], ["--version"]]


def test_multi_member_measured_set_accepts_each_member(fake, monkeypatch):
    newest = pn.agy_run.AGY_MEASURED_VERSIONS[-1]
    next_ver = _bump_patch(newest, 1)
    next2_ver = _bump_patch(newest, 2)
    multi = (newest, next_ver)
    monkeypatch.setattr(pn.agy_run, "AGY_MEASURED_VERSIONS", multi)
    for ver in multi:
        (fake.state / "version").write_text(f"{ver}\n")
        assert pn.version(BINDING) == {"version": ver, "measured": True}
    (fake.state / "version").write_text(f"{next2_ver}\n")
    assert next2_ver not in multi
    assert pn.version(BINDING) == {"version": next2_ver, "measured": False}


def test_help_hashes_and_checks_measured_subcommands(fake):
    facts = pn.help_text(BINDING)
    assert facts["exit"] == 0 and facts["subcommands"] == list(pn.MEASURED_SUBCOMMANDS)
    assert len(facts["sha256"]) == 64 and "Sign in" not in json.dumps(facts)
    assert fake.argv() == [["--version"], ["--help"]]


@pytest.mark.parametrize("change", ["drop-login", "nonzero"])
def test_help_without_measured_shape_fails(fake, change):
    if change == "drop-login":
        (fake.state / "help").write_text(HELP.replace("  login ", "  signin "))
    else:
        (fake.state / "help_exit").write_text("2")
    with pytest.raises(pn.ProbeFailed, match="agy --help exited"):
        pn.help_text(BINDING)


def test_skill_run_argv_is_the_measured_read_only_turn(fake):
    facts = pn.skill_run(BINDING)
    assert facts["matched"] is True and facts["skill"] == "code-quality"
    turn = fake.argv()[-1]
    assert turn[0] == "-p" and EXPECTED_LINE not in turn[1]  # the answer is never in the prompt
    assert turn[2:6] == ["--output-format", "stream-json", "--print-timeout", f"{pn.TURN_TIMEOUT}s"]
    assert turn[6] == "--settings" and turn[8] == "--sandbox"
    # Skill expansion must stay ON: that is what is being tested.
    assert "--disable-slash-commands" not in turn
    assert EXPECTED_LINE not in json.dumps(facts)  # sanitized: a boolean, not the text


@pytest.mark.parametrize("answer,tools,why", [
    ("Something else entirely.", (), "skill not demonstrated"),
    (pn.NOT_VISIBLE, (), "skill not demonstrated"),
    (EXPECTED_LINE, (("run_command", "DONE"),), "completed a non-read tool: run_command"),
    (EXPECTED_LINE, (("brand_new_tool", "ERROR"),), r"used 1 unmeasured tool\(s\)"),
])
def test_skill_run_negative_evidence_fails(fake, answer, tools, why):
    (fake.state / "stream").write_text(stream(answer, tools))
    with pytest.raises(pn.ProbeFailed, match=why):
        pn.skill_run(BINDING)


def test_skill_run_unexaminable_stream_fails(fake):
    (fake.state / "stream").write_text("not json\n")
    with pytest.raises(pn.ProbeFailed, match="not examinable"):
        pn.skill_run(BINDING)


def test_skill_run_without_an_install_fails_before_any_turn(fake):
    fake.skill.unlink()
    assert not fake.skill.exists()
    with pytest.raises(pn.ProbeFailed, match="not installed for agy"):
        pn.skill_run(BINDING)
    assert fake.argv() == []


def test_first_body_line_skips_frontmatter_and_title():
    assert pn.first_body_line(SKILL) == EXPECTED_LINE
    assert pn.first_body_line("---\nname: x\n---\nno title\n") is None
    assert pn.first_body_line(SKILL.replace(EXPECTED_LINE, "").replace("More text.", "")) is None


AUDIT = """
import runpy, sys
home = sys.argv[1]
touched = []
def hook(event, args):
    if event in ("open", "os.listdir", "os.scandir") and args and isinstance(args[0], (str, bytes)):
        path = args[0].decode() if isinstance(args[0], bytes) else args[0]
        if path.startswith(home):
            touched.append(event + " " + path)
sys.addaudithook(hook)
sys.argv = sys.argv[2:]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit as done:
    code = done.code
print("TOUCHED:" + repr(touched))
sys.exit(code)
"""


def test_check_mode_opens_nothing_under_home(tmp_path):
    """Item 12: a real subprocess of the entry; check opens no HOME path (open/listdir/scandir audited)."""
    home = tmp_path / "home"
    (home / ".gemini" / "config" / "skills").mkdir(parents=True)
    (home / ".config" / "antigravity").mkdir(parents=True)
    ruling = tmp_path / "ruling.json"
    ruling.write_text("{}")
    env = {**os.environ, "HOME": str(home)}
    argv = [sys.executable, "-c", AUDIT, str(home), str(ROOT / "scripts/agy-native-probe.py"), "check",
            "--lane", "ambient-session", "--operation", "version", "--run", "r",
            "--head", "a" * 40, "--now", "2026-12-11T12:00:00Z", "--ruling", str(ruling)]
    result = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=tmp_path)
    assert result.stdout.splitlines()[0].startswith("AGY_PROBE_GATE: refused - incomplete record")
    assert result.stdout.splitlines()[-1] == "TOUCHED:[]", result.stdout
    # The hook can see a HOME open: the same harness reports one when the script reads HOME.
    probe = tmp_path / "reads_home.py"
    probe.write_text("import os\nopen(os.path.join(os.environ['HOME'], 'x'), 'w').close()\n")
    seen = subprocess.run([sys.executable, "-c", AUDIT, str(home), str(probe)],
                          capture_output=True, text=True, env=env, cwd=tmp_path)
    assert seen.stdout.strip().startswith("TOUCHED:['open ") and str(home) in seen.stdout


SENTINEL = "SENTINEL-native-text-7f3a"


@pytest.mark.parametrize("where", ["version", "stream-event", "unknown-tool"])
def test_failure_reasons_never_carry_native_text(fake, where):
    """Pass-1 F2: failure reasons are fixed text; agy output never reaches them."""
    if where == "version":
        (fake.state / "version").write_text(SENTINEL + "\n")
        step = pn.version
    elif where == "stream-event":
        (fake.state / "stream").write_text(json.dumps({"event": SENTINEL, SENTINEL: {}}) + "\n")
        step = pn.skill_run
    else:
        (fake.state / "stream").write_text(stream(EXPECTED_LINE, ((SENTINEL, "ERROR"),)))
        step = pn.skill_run
    with pytest.raises(pn.ProbeFailed) as failure:
        step(BINDING)
    assert SENTINEL not in str(failure.value)


@pytest.mark.parametrize("status", ["FAILURE", "CANCELLED", None])
def test_skill_run_requires_success_status(fake, status):
    """Pass-1 F5: a matching answer from a non-SUCCESS result is not evidence."""
    events = [json.loads(line) for line in stream(EXPECTED_LINE).splitlines()]
    if status is None:
        events[-1]["result"].pop("status")
    else:
        events[-1]["result"]["status"] = status
    (fake.state / "stream").write_text("".join(json.dumps(e) + "\n" for e in events))
    with pytest.raises(pn.ProbeFailed, match="skill not demonstrated"):
        pn.skill_run(BINDING)



@pytest.mark.parametrize("line", ['{"event": []}', '{"event": "init", "init": []}', "[]"])
def test_malformed_stream_shapes_fail_closed_with_fixed_text(fake, line):
    """Pass-2 F3: parse_stream assumes types it does not check; the step still fails cleanly."""
    (fake.state / "stream").write_text(line + "\n")
    with pytest.raises(pn.ProbeFailed, match="^agy stream not examinable$"):
        pn.skill_run(BINDING)
