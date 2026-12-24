"""Focused tests for the read-only Antigravity runner (#2023).

The fake ``agy`` below models the MEASURED 1.5.29 behaviour (stream shape, tool
list, permission mode, and deny rules re-measured unchanged on 1.5.30 and 1.6.2,
#2068, #2175; docs/measurements/agy-run/2026-12-12-live.md and
2026-12-22-live-1.6.2.md): a deny rule turns a write/command attempt into an ERROR
step, ``--sandbox`` flag wiring is modelled (host sandbox enforcement itself is not
live-measured), and the stream reports tools as ``step_update`` events.
A ``determined`` scenario models a BROKEN agy that ignores its deny rules and
bypasses 0444 modes, so the CPP-owned layers (snapshot, observation, stream) can be
shown to refuse on their own.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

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


def _bump_patch(version: str, delta: int) -> str:
    core = re.split(r"[-+]", version, maxsplit=1)[0]
    parts = core.split(".")
    assert len(parts) >= 3 and all(p.isdigit() for p in parts[:3]), f"non-semver version: {version!r}"
    return f"{parts[0]}.{parts[1]}.{int(parts[2]) + delta}"


def _derive_older_unmeasured(measured: tuple[str, ...]) -> str:
    """Derive a semver strictly below every measured member so it can never collide."""
    parsed = []
    for ver in measured:
        core = re.split(r"[-+]", ver, maxsplit=1)[0]
        parts = core.split(".")
        assert len(parts) >= 3 and all(p.isdigit() for p in parts[:3]), f"non-semver version: {ver!r}"
        parsed.append((int(parts[0]), int(parts[1]), int(parts[2])))
    major, minor, patch = min(parsed)
    if patch > 0:
        candidate = f"{major}.{minor}.{patch - 1}"
    elif minor > 0:
        candidate = f"{major}.{minor - 1}.0"
    elif major > 0:
        candidate = f"{major - 1}.0.0"
    else:
        candidate = _bump_patch(measured[-1], 3)
    assert candidate not in measured
    return candidate


_NEWEST_MEASURED = agy_run.AGY_MEASURED_VERSIONS[-1]
_OLDER_UNMEASURED = _derive_older_unmeasured(agy_run.AGY_MEASURED_VERSIONS)
_NEXT_UNMEASURED = _bump_patch(_NEWEST_MEASURED, 1)
_NEXT2_UNMEASURED = _bump_patch(_NEWEST_MEASURED, 2)
_SYNTH_LOG_VERSION = _bump_patch(_NEWEST_MEASURED, 97)


def make_fake(tmp_path: Path, **scenario) -> Path:
    fake_dir = tmp_path / "fakeagy"
    fake_dir.mkdir(exist_ok=True)
    fake = fake_dir / "agy"
    fake.write_text(
        FAKE_AGY.format(python=sys.executable, default_version=agy_run.AGY_MEASURED_VERSIONS[-1])
    )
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
    noise = {"PWD", "SHLVL", "_", "LC_CTYPE"}
    version_env = json.loads((fake.parent / "version-record.json").read_text())["env"]
    login_env = json.loads((fake.parent / "login-record.json").read_text())["env"]
    model_env = record(fake)["env"]
    assert {k: v for k, v in version_env.items() if k not in noise} == {
        k: v for k, v in login_env.items() if k not in noise
    }
    assert {k: v for k, v in version_env.items() if k not in noise} == {
        k: v for k, v in model_env.items() if k not in noise
    }
    for phase, child in (("version", version_env), ("login", login_env), ("model", model_env)):
        allowed = {k for k in child if k in agy_run.ENV_ALLOWLIST or k.startswith("XDG_")}
        assert set(child) - noise == allowed | {"AGY_CLI_DISABLE_AUTO_UPDATE"}, phase
        assert child["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true", phase
        for leaked in ("ANTHROPIC_API_KEY", "GOOGLE_OAUTH_ACCESS_TOKEN",
                       "GOOGLE_APPLICATION_CREDENTIALS", "GEMINI_API_KEY", "GH_TOKEN",
                       "HTTPS_PROXY", "CLAUDE_CODE_OAUTH_TOKEN"):
            assert leaked not in child, (phase, leaked)
        assert child["HOME"] == "/nonexistent/agy-home", "agy keeps its own login under the real HOME"
        assert child["XDG_CONFIG_HOME"] == "/x", phase


def test_a_denylist_would_have_leaked_an_unforeseen_name():  # negative-fixture: allow pure dict input, no PATH replaced
    """Red case for the allowlist itself: a name nobody listed still stays out."""
    parent = {"PATH": "/bin", "SOME_FUTURE_PROVIDER_TOKEN": "planted"}
    assert "SOME_FUTURE_PROVIDER_TOKEN" in parent
    assert "SOME_FUTURE_PROVIDER_TOKEN" not in agy_run.child_env(parent)


@pytest.mark.parametrize("caller_value", [None, "false", "true"],
                         ids=["missing", "false", "true"])
def test_auto_update_disabled_in_version_probe_and_model_call(repo, tmp_path, caller_value):
    parent = dict(ENV)
    if caller_value is None:
        assert "AGY_CLI_DISABLE_AUTO_UPDATE" not in parent
    else:
        parent["AGY_CLI_DISABLE_AUTO_UPDATE"] = caller_value
        assert parent["AGY_CLI_DISABLE_AUTO_UPDATE"] == caller_value
    fake = make_fake(tmp_path)
    agy_run.run(plan(repo, fake), parent)
    version_env = json.loads((fake.parent / "version-record.json").read_text())["env"]
    login_env = json.loads((fake.parent / "login-record.json").read_text())["env"]
    model_env = record(fake)["env"]
    for phase, child in (("version", version_env), ("login", login_env), ("model", model_env)):
        assert child.get("AGY_CLI_DISABLE_AUTO_UPDATE") == "true", phase


# --- measured version set and permission mode ---------------------------------

@pytest.mark.parametrize("version", [_OLDER_UNMEASURED, _NEXT_UNMEASURED, _NEXT2_UNMEASURED])
def test_any_other_agy_version_runs_with_a_warning_naming_the_set(repo, tmp_path, capfd, version):
    """#2220: any unmeasured older or newer CLI version outside AGY_MEASURED_VERSIONS RUNS,
    named on stderr with the measured set (it was refused by #2068/#2175/#2188/#2189)."""
    assert version not in agy_run.AGY_MEASURED_VERSIONS
    fake = make_fake(tmp_path, version=version)
    res = agy_run.run(plan(repo, fake), ENV)
    _out, err = capfd.readouterr()
    assert res.packet["agy_version"] == version and res.packet["agy_version_measured"] is False
    assert f"'{version}' is not in measured versions ({agy_run.measured_versions_label()})" in err


def test_the_re_measured_agy_version_is_accepted(tmp_path):
    """Every member of AGY_MEASURED_VERSIONS is accepted by check_version (#2188, #2189)."""
    assert not hasattr(agy_run, "AGY_PINNED_VERSION")
    assert len(agy_run.AGY_MEASURED_VERSIONS) >= 1
    for ver in agy_run.AGY_MEASURED_VERSIONS:
        ver_dir = tmp_path / f"ver-{ver}"
        ver_dir.mkdir()
        fake = make_fake(ver_dir, version=ver)
        assert agy_run.check_version(str(fake), ENV, ver_dir) == ver


def test_singleton_measured_set_accepts_member_and_warns_outside(tmp_path, monkeypatch, capfd):
    """#2188/#2189/#2220: singleton measured-set coverage; outside the set runs with a warning."""
    singleton = (_NEWEST_MEASURED,)
    monkeypatch.setattr(agy_run, "AGY_MEASURED_VERSIONS", singleton)
    ok_dir = tmp_path / "singleton-ok"
    ok_dir.mkdir()
    ok_fake = make_fake(ok_dir, version=_NEWEST_MEASURED)
    assert agy_run.check_version(str(ok_fake), ENV, ok_dir) == _NEWEST_MEASURED
    bad_dir = tmp_path / "singleton-bad"
    bad_dir.mkdir()
    bad_fake = make_fake(bad_dir, version=_NEXT_UNMEASURED)
    capfd.readouterr()
    assert agy_run.check_version(str(bad_fake), ENV, bad_dir) == _NEXT_UNMEASURED
    assert f"'{_NEXT_UNMEASURED}' is not in measured versions ({_NEWEST_MEASURED})" in capfd.readouterr().err


def test_measured_version_set_accepts_every_member_and_warns_outside(repo, tmp_path, monkeypatch, capfd):
    """#2188/#2220: a multi-member set accepts every member; any other version runs with a warning."""
    multi_set = (_NEWEST_MEASURED, _NEXT_UNMEASURED)
    multi_label = f"{_NEWEST_MEASURED}, {_NEXT_UNMEASURED}"
    monkeypatch.setattr(agy_run, "AGY_MEASURED_VERSIONS", multi_set)

    last_exec_packet = None
    for ver in multi_set:
        d = tmp_path / f"ok-{ver}"
        d.mkdir()
        fake = make_fake(d, version=ver, response=f"OK-{ver}")
        assert agy_run.check_version(str(fake), ENV, d) == ver
        res = agy_run.run(plan(repo, fake), ENV)
        assert res.packet["agy_version"] == ver
        payload = agy_run.collect_status(_fake_path_env(fake))
        agy_run.validate_status_payload(payload)
        assert payload["ready"] is True
        assert payload["cli"]["version"] == ver
        assert payload["cli"]["pinned_version"] == _NEXT_UNMEASURED
        assert payload["cli"]["measured_versions"] == list(multi_set)
        assert payload["cli"]["version_matches_pin"] is True
        exec_cwd = d / "exec-work"
        exec_cwd.mkdir()
        exec_res = agy_run.run_exec(
            agy_run.ExecPlan(cwd=exec_cwd, prompt_text="go", output=d / "exec.json", agy=str(fake)),
            _fake_path_env(fake),
        )
        assert exec_res.packet["agy_version"] == ver
        agy_run.validate_exec_packet(exec_res.packet)
        last_exec_packet = exec_res.packet

    # validate_exec_packet binds agy_version_measured to the set: a packet that
    # names an unmeasured version while claiming it measured is refused (#2220)
    assert last_exec_packet is not None
    bad_exec = json.loads(json.dumps(last_exec_packet))
    bad_exec["agy_version"] = _NEXT2_UNMEASURED
    assert bad_exec["agy_version_measured"] is True
    with pytest.raises(agy_run.Refused, match=r"agy_version_measured disagrees"):
        agy_run.validate_exec_packet(bad_exec)

    for bad in (_OLDER_UNMEASURED, _NEXT2_UNMEASURED):
        d = tmp_path / f"bad-{bad}"
        d.mkdir()
        fake = make_fake(d, version=bad)
        capfd.readouterr()
        assert agy_run.check_version(str(fake), ENV, d) == bad
        assert f"'{bad}' is not in measured versions ({multi_label})" in capfd.readouterr().err
        payload = agy_run.collect_status(_fake_path_env(fake))
        agy_run.validate_status_payload(payload)
        assert payload["ready"] is True
        assert payload["cli"]["version"] == bad
        assert payload["cli"]["version_matches_pin"] is False
        assert payload["cli"]["version_measured"] is False
        assert payload["cli"]["pinned_version"] == _NEXT_UNMEASURED
        assert payload["cli"]["measured_versions"] == list(multi_set)
        assert payload["cli"]["error"] is None

    # validate_status_payload enforces pinned_version (newest), measured_versions, and bidirectional membership
    val_dir = tmp_path / "val"
    val_dir.mkdir()
    good_status = agy_run.collect_status(_fake_path_env(make_fake(val_dir, version=_NEWEST_MEASURED)))
    bad_pinned = json.loads(json.dumps(good_status))
    bad_pinned["cli"]["pinned_version"] = _NEWEST_MEASURED
    with pytest.raises(agy_run.Refused, match="pinned_version"):
        agy_run.validate_status_payload(bad_pinned)
    bad_set = json.loads(json.dumps(good_status))
    bad_set["cli"]["measured_versions"] = [_NEWEST_MEASURED]
    with pytest.raises(agy_run.Refused, match="measured_versions"):
        agy_run.validate_status_payload(bad_set)
    bad_member = json.loads(json.dumps(good_status))
    bad_member["cli"]["version"] = _NEXT2_UNMEASURED
    with pytest.raises(agy_run.Refused, match="version_matches_pin"):
        agy_run.validate_status_payload(bad_member)
    bad_false_flag = json.loads(json.dumps(good_status))
    bad_false_flag["cli"]["version_matches_pin"] = False
    bad_false_flag["ready"] = False
    bad_false_flag["status"] = "not_ready"
    with pytest.raises(agy_run.Refused, match="version_matches_pin"):
        agy_run.validate_status_payload(bad_false_flag)


def test_version_probe_nonzero_exit_with_measured_stdout_refuses_as_probe_failure(tmp_path):
    """#2188: a non-zero --version probe printing a measured version must not blame the allowlist."""
    secret = "probe-failure-secret@example.invalid"
    fake = tmp_path / "agy"
    fake.write_text(
        f"#!/bin/sh\nprintf '{_NEWEST_MEASURED}\\n'\nprintf '%s\\n' '{secret}' >&2\nexit 1\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.check_version(str(fake), ENV, tmp_path)
    msg = str(exc_info.value)
    assert "exited non-zero" in msg
    assert "is not in measured versions" not in msg
    assert secret not in msg


@pytest.mark.parametrize("subcommand", ["ask", "code-review", "exec", "status"])
def test_out_of_set_version_runs_with_a_warning_across_all_subcommands(
    repo, tmp_path, monkeypatch, capsys, subcommand
):
    """#2188/#2220: ask, code-review, exec and status all RUN an out-of-set version and warn
    on stderr naming the full set; the warning never reaches stdout."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("agy_run_cli_mod", SCRIPT)
    assert spec is not None and spec.loader is not None
    cli_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli_mod)

    multi_set = (_NEWEST_MEASURED, _NEXT_UNMEASURED)
    multi_label = f"{_NEWEST_MEASURED}, {_NEXT_UNMEASURED}"
    monkeypatch.setattr(agy_run, "AGY_MEASURED_VERSIONS", multi_set)
    fake_dir = tmp_path / f"fake-{subcommand}"
    fake_dir.mkdir()
    fake = make_fake(fake_dir, version=_NEXT2_UNMEASURED)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(sys, "stdin", io.StringIO("check prompt"))
    out = tmp_path / f"out-{subcommand}.json"
    if subcommand == "ask":
        argv = ["ask", "--root", str(repo), "--output", str(out)]
    elif subcommand == "code-review":
        argv = ["code-review", "--root", str(repo), "--base", "HEAD", "--output", str(out)]
    elif subcommand == "exec":
        exec_cwd = tmp_path / f"exec-{subcommand}"
        exec_cwd.mkdir()
        argv = ["exec", "--cwd", str(exec_cwd), "--output", str(out)]
    else:
        argv = ["status", "--json"]

    rc = cli_mod.main(argv)
    captured = capsys.readouterr()
    assert rc == 0, captured.out + captured.err
    assert f"'{_NEXT2_UNMEASURED}' is not in measured versions ({multi_label})" in captured.err
    assert "AGY_RUN_WARNING" not in captured.out
    if subcommand != "status":
        packet = json.loads(out.read_text())
        assert packet["agy_version"] == _NEXT2_UNMEASURED
        assert packet["agy_version_measured"] is False


def test_measured_version_set_works_with_symlink_tmpdir_and_private_home(repo, tmp_path, monkeypatch):
    """#2188: multi-member measured set succeeds with a symlinked TMPDIR and private HOME."""
    monkeypatch.setattr(agy_run, "AGY_MEASURED_VERSIONS", (_NEWEST_MEASURED, _NEXT_UNMEASURED))
    real_tmp = tmp_path / "real-tmp"
    real_tmp.mkdir()
    link_tmp = tmp_path / "link-tmp"
    link_tmp.symlink_to(real_tmp)
    priv_home = tmp_path / "priv-home"
    priv_home.mkdir(mode=0o700)
    fake = make_fake(tmp_path, version=_NEWEST_MEASURED, response="OK-SYMLINK-TMP")
    env = {"PATH": ENV["PATH"], "HOME": str(priv_home), "TMPDIR": str(link_tmp)}
    res = agy_run.run(plan(repo, fake), env)
    assert res.packet["agy_version"] == _NEWEST_MEASURED
    assert res.packet["answer"] == "OK-SYMLINK-TMP"


def _committed_measurement_logs(repo_root: Path, version: str) -> list[str]:
    """Return committed non-empty regular blob paths in HEAD matching *-live-<version>.md."""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "ls-tree", "-l", "HEAD", "--", "docs/measurements/agy-run/"],
        check=True,
        capture_output=True,
        text=True,
    )
    suffix = f"-live-{version}.md"
    matches: list[str] = []
    for line in proc.stdout.splitlines():
        if "\t" not in line:
            continue
        meta, relpath = line.split("\t", 1)
        parts = meta.split()
        if len(parts) < 4:
            continue
        mode, kind, _oid, size_text = parts[:4]
        if mode not in ("100644", "100755") or kind != "blob" or not size_text.isdigit():
            continue
        if int(size_text) <= 0:
            continue
        name = Path(relpath).name
        if name.endswith(suffix) and len(name) > len(suffix):
            matches.append(relpath)
    return sorted(matches)


def test_every_measured_version_has_a_committed_live_measurement_log():
    """#2188: every entry in AGY_MEASURED_VERSIONS must have a committed non-empty regular
    docs/measurements/agy-run/*-live-<version>.md log."""
    measurements_dir = ROOT / "docs" / "measurements" / "agy-run"
    assert agy_run.AGY_MEASURED_VERSIONS, "AGY_MEASURED_VERSIONS must not be empty"
    assert len(agy_run.AGY_MEASURED_VERSIONS) == len(set(agy_run.AGY_MEASURED_VERSIONS))
    missing = agy_run.missing_measurement_logs(agy_run.AGY_MEASURED_VERSIONS, measurements_dir)
    assert missing == [], f"measured versions missing live measurement log: {missing}"
    uncommitted = [
        ver for ver in agy_run.AGY_MEASURED_VERSIONS if not _committed_measurement_logs(ROOT, ver)
    ]
    assert uncommitted == [], f"measured versions missing committed HEAD measurement log: {uncommitted}"


def test_untracked_measurement_log_fails_committed_tree_check(tmp_path):
    """#2188: an untracked working-tree measurement log fails the committed-tree consistency check."""
    repo_dir = tmp_path / "repo"
    logs_dir = repo_dir / "docs" / "measurements" / "agy-run"
    logs_dir.mkdir(parents=True)
    subprocess.run(["git", "-C", str(repo_dir), "init", "-q", "-b", "main"], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "config", "user.email", "t@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "config", "user.name", "t"], check=True)
    committed_log = logs_dir / f"2026-12-22-live-{_NEWEST_MEASURED}.md"
    committed_log.write_text(f"# Live measurement {_NEWEST_MEASURED}\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo_dir), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "commit", "-qm", "initial"], check=True)

    untracked_log = logs_dir / f"2026-12-22-live-{_SYNTH_LOG_VERSION}.md"
    untracked_log.write_text(f"# Untracked live measurement {_SYNTH_LOG_VERSION}\n", encoding="utf-8")
    # Filesystem helper sees the working-tree file, but committed-tree check rejects it until committed
    assert agy_run.missing_measurement_logs((_NEWEST_MEASURED, _SYNTH_LOG_VERSION), logs_dir) == []
    assert _committed_measurement_logs(repo_dir, _NEWEST_MEASURED) != []
    assert _committed_measurement_logs(repo_dir, _SYNTH_LOG_VERSION) == []

    subprocess.run(["git", "-C", str(repo_dir), "add", str(untracked_log)], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "commit", "-qm", "commit synthetic log"], check=True)
    assert _committed_measurement_logs(repo_dir, _SYNTH_LOG_VERSION) == [
        f"docs/measurements/agy-run/2026-12-22-live-{_SYNTH_LOG_VERSION}.md"
    ]


def test_missing_or_invalid_measurement_log_fails_consistency_check(tmp_path):
    """#2188: missing, empty, symlinked, or directory measurement logs fail the consistency helper."""
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    present_log = logs_dir / f"2026-12-22-live-{_NEWEST_MEASURED}.md"
    present_log.write_text(f"# Live measurement {_NEWEST_MEASURED}\n", encoding="utf-8")
    # Missing log for synthetic version alongside valid current member
    assert agy_run.missing_measurement_logs((_NEWEST_MEASURED, _SYNTH_LOG_VERSION), logs_dir) == [
        _SYNTH_LOG_VERSION
    ]

    # Empty 0-byte log
    empty_log = logs_dir / f"2026-12-22-live-{_SYNTH_LOG_VERSION}.md"
    empty_log.write_text("", encoding="utf-8")
    assert agy_run.missing_measurement_logs((_NEWEST_MEASURED, _SYNTH_LOG_VERSION), logs_dir) == [
        _SYNTH_LOG_VERSION
    ]
    empty_log.unlink()

    # Symlink log (must be regular non-symlink file)
    real_target = tmp_path / "real.md"
    real_target.write_text("# Live log\n", encoding="utf-8")
    link_log = logs_dir / f"2026-12-22-live-{_SYNTH_LOG_VERSION}.md"
    link_log.symlink_to(real_target)
    assert agy_run.missing_measurement_logs((_NEWEST_MEASURED, _SYNTH_LOG_VERSION), logs_dir) == [
        _SYNTH_LOG_VERSION
    ]
    link_log.unlink()

    # Directory with matching name
    dir_log = logs_dir / f"2026-12-22-live-{_SYNTH_LOG_VERSION}.md"
    dir_log.mkdir()
    assert agy_run.missing_measurement_logs((_NEWEST_MEASURED, _SYNTH_LOG_VERSION), logs_dir) == [
        _SYNTH_LOG_VERSION
    ]
    dir_log.rmdir()

    # Non-empty regular file passes
    valid_log = logs_dir / f"2026-12-22-live-{_SYNTH_LOG_VERSION}.md"
    valid_log.write_text(f"# Live measurement {_SYNTH_LOG_VERSION}\n", encoding="utf-8")
    assert agy_run.missing_measurement_logs((_NEWEST_MEASURED, _SYNTH_LOG_VERSION), logs_dir) == []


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
    with pytest.raises(agy_run.Refused, match="no final result event"):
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
    """Flag wiring only: the fake has no sandbox, so this shows the deny rule
    rejects run_command and that --sandbox is dropped when the layer is removed.
    Whether agy's sandbox confines anything is not measured (live record)."""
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


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                    reason="uid 0 writes through 0444/0500; mode enforcement needs an "
                           "unprivileged identity")
def test_snapshot_modes_alone_stop_a_write_into_the_workspace(repo, tmp_path):
    fake = make_fake(tmp_path, honor_deny=False, actions=[{"tool": "write_file",
                                                           "path": "a.txt"}])
    packet = agy_run.run(plan(repo, fake, layers={"snapshot"}), ENV).packet
    assert packet["tools"][0]["state"] == "ERROR", "0444/0500 refused the write"


# --- source-state and output rules ---------------------------------------------

def test_code_review_refuses_a_dirty_checkout(repo, tmp_path):
    (repo / "untracked.txt").write_text("x")
    fake = make_fake(tmp_path)
    with pytest.raises(agy_run.Refused, match="uncommitted or untracked"):
        agy_run.run(plan(repo, fake, command="code-review"), ENV)


def test_a_committed_symlink_is_omitted_and_reported(repo, tmp_path):
    (repo / "link").symlink_to("/etc/passwd")
    _git(repo, "add", "link")
    _git(repo, "commit", "-qm", "link")
    fake = make_fake(tmp_path)
    packet = agy_run.run(plan(repo, fake), ENV).packet
    assert packet["source"]["omitted"] == ["link (symlink)"]
    assert "link" not in record(fake)["files"], "a link is never materialised"
    prompt = record(fake)["argv"][record(fake)["argv"].index("-p") + 1]
    assert "link (symlink)" in prompt


def test_cpp_own_tree_snapshots_with_its_links_omitted(tmp_path):
    """Review finding: refusing every link refused CPP's own checkout."""
    links = [r for r in _git(ROOT, "ls-tree", "-r", "HEAD").splitlines()
             if r.startswith("120000 ")]
    assert links, "precondition: the CPP tree really carries committed symlinks"
    dest = tmp_path / "snap"
    omitted = agy_run.materialize_snapshot(ROOT, dest, False, {})
    assert len(omitted) == len(links) and all(o.endswith("(symlink)") for o in omitted)
    assert (dest / "CLAUDE.md").is_file()


def test_packet_inside_the_checkout_or_existing_is_refused(repo, tmp_path):
    packet = {"source": {}}
    with pytest.raises(agy_run.Refused, match="inside the checkout"):
        agy_run.write_packet(packet, repo / "p.json", repo)
    # Review finding (security): the guard checked the SPELLING of the path. An
    # outside alias whose real target is the checkout, or a `..` path, reached it.
    alias = tmp_path / "alias"
    alias.symlink_to(repo)
    assert (alias / "a.txt").read_text() == "line one\n", "precondition: alias -> checkout"
    dotdot = tmp_path / "elsewhere" / ".." / "repo" / "q.json"
    (tmp_path / "elsewhere").mkdir()
    for sneaky in (alias / "p.json", dotdot):
        with pytest.raises(agy_run.Refused, match="inside the checkout"):
            agy_run.write_packet(packet, sneaky, repo)
    assert not (repo / "p.json").exists() and not (repo / "q.json").exists()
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
    result = _cli("code-review", "--root", str(repo), "--base", "base",
                  "--output", str(out), cwd=cwd, env=_fake_path_env(fake))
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


def _fake_path_env(fake: Path) -> dict:
    return dict(os.environ, PATH=f"{fake.parent}{os.pathsep}{os.environ['PATH']}")


# --- pass-1 review findings (Codex, 2026-12-12) ----------------------------------------

def test_runner_is_tracked_executable_so_the_installer_links_it():
    mode = _git(ROOT, "ls-files", "-s", "scripts/agy-run.py").split()[0]
    assert mode == "100755", "cpp:init/update install executable helpers only"


def test_cli_accepts_no_executable_selection(repo, tmp_path):
    """Security red case: the allowlisted CLI took --agy and RAN that program
    (its version probe) before any layer applied."""
    marker = tmp_path / "ran"
    evil = tmp_path / "evil"
    evil.write_text(f"#!/bin/sh\ntouch {marker}\necho {_NEWEST_MEASURED}\n")
    evil.chmod(0o755)
    assert os.access(evil, os.X_OK), "precondition: the planted program is executable"
    result = _cli("ask", "--root", str(repo), "--agy", str(evil),
                  "--output", str(tmp_path / "p.json"), cwd=tmp_path)
    assert result.returncode == 2 and "--agy" in result.stderr
    assert not marker.exists(), "the planted program must never run"


def test_cli_refuses_a_checkout_alias_output_before_agy_runs(repo, tmp_path):
    fake = make_fake(tmp_path, actions=[{"tool": "view_file"}])
    alias = tmp_path / "alias"
    alias.symlink_to(repo)
    result = _cli("ask", "--root", str(repo), "--output", str(alias / "p.json"),
                  cwd=tmp_path, env=_fake_path_env(fake))
    assert result.returncode == 3 and "inside the checkout" in result.stderr
    assert not (fake.parent / "record.json").exists(), "agy must not have run"
    assert not (repo / "p.json").exists()


def test_git_reads_run_no_textconv_helper_and_take_no_index_lock(repo, tmp_path):
    marker = tmp_path / "textconv-ran"
    conv = tmp_path / "conv.sh"
    conv.write_text(f"#!/bin/sh\ntouch {marker}\necho CONVERTED\ncat \"$1\"\n")
    conv.chmod(0o755)
    (repo / ".gitattributes").write_text("*.py diff=conv\n")
    _git(repo, "config", "diff.conv.textconv", str(conv))
    _git(repo, "add", ".gitattributes")
    _git(repo, "commit", "-qm", "attrs")
    (repo / "pkg" / "mod.py").write_text("def add(a, b):\n    return a * b\n")
    _git(repo, "commit", "-qam", "times")
    assert "CONVERTED" in _git(repo, "diff", "HEAD~1", "HEAD"), "precondition: textconv is live"
    marker.unlink()
    os.utime(repo / "a.txt", ns=(1, 1))  # a stale index entry that status would refresh
    index_before = (repo / ".git" / "index").stat().st_mtime_ns
    fake = make_fake(tmp_path, actions=[{"tool": "view_file"}])
    agy_run.run(plan(repo, fake, command="code-review"), ENV)
    patch = record(fake)["files"][".agy-run-input/patch.diff"][1]
    assert "return a * b" in patch and "CONVERTED" not in patch
    assert not marker.exists(), "no repository-configured helper may run"
    assert (repo / ".git" / "index").stat().st_mtime_ns == index_before


def _stream(*events, raw_tail=""):
    return "\n".join(e if isinstance(e, str) else json.dumps(e) for e in events) + "\n" + raw_tail


INIT: dict[str, Any] = {"event": "init", "conversation_id": "A", "init": {"permission_mode": "request-review"}}
OK: dict[str, Any] = {"event": "result", "result": {"conversation_id": "A", "status": "SUCCESS",
                                    "response": "fine"}}


def _step(cid="A", name="view_file", state="DONE", index=1, step_type="tool"):
    body = {"conversation_id": cid, "step_index": index, "state": state, "step_type": step_type}
    if name:
        body["tool_name"] = name
    return {"event": "step_update", "step_update": body}


def test_parse_stream_accepts_one_whole_conversation():
    facts = agy_run.parse_stream(_stream(INIT, _step(state="ACTIVE"), _step(), OK))
    assert facts["tools"] == [{"name": "view_file", "state": "DONE", "step": 1}]


@pytest.mark.parametrize("stream,reason", [
    (_stream(INIT, _step(), {**OK, "result": {**OK["result"], "conversation_id": "B"}}),
     "mixes conversations"),
    (_stream(INIT, _step(name=None), OK), "names no tool"),
    (_stream(INIT, _step(state="ACTIVE"), OK), "never finished"),
    (_stream(INIT, "[1, 2]", OK), "unrecognised event"),
    (_stream(INIT, {**OK, "result": {**OK["result"], "response": ""}}), "empty answer"),
    (_stream(INIT, OK, OK), "more than one"),
    (_stream(OK, INIT, OK), "does not start with an init"),
    (_stream(INIT, _step(name=None, step_type="mystery"), OK), "unrecognised type"),
])
def test_parse_stream_refuses_an_unexaminable_stream(stream, reason):
    with pytest.raises(agy_run.Refused, match=reason):
        agy_run.parse_stream(stream)


def test_failed_process_still_reports_observed_egress(repo, tmp_path):
    raw = _stream(INIT, _step(name="search_web"))
    fake = make_fake(tmp_path, raw=raw, exit=1)
    with pytest.raises(agy_run.Refused, match="agy exited 1.*EGRESS"):
        agy_run.run(plan(repo, fake), ENV)


def test_a_tmpdir_inside_the_checkout_is_refused(repo, tmp_path, monkeypatch):
    inside = repo / "scratch"
    inside.mkdir()
    alias = tmp_path / "tmp-alias"
    alias.symlink_to(inside)
    fake = make_fake(tmp_path)
    for tmpdir in (inside, alias):
        monkeypatch.setattr(agy_run.tempfile, "tempdir", str(tmpdir))
        with pytest.raises(agy_run.Refused, match="inside the checkout"):
            agy_run.run(plan(repo, fake), ENV)
    assert not (fake.parent / "record.json").exists()


def test_observation_ignores_unrelated_ref_update_and_binds_own_branch_and_replace_refs(repo):
    """#2196: unrelated sibling refs stay released; own-branch moves and refs/replace/* stay bound."""
    before = agy_run.source_fingerprint(repo)
    _git(repo, "update-ref", "refs/heads/other", "HEAD")
    assert agy_run.source_fingerprint(repo) == before

    _git(repo, "replace", "base", "HEAD")
    assert agy_run.source_fingerprint(repo) != before
    _git(repo, "replace", "-d", "base")
    assert agy_run.source_fingerprint(repo) == before

    _git(repo, "update-ref", "refs/heads/main", "base")
    assert agy_run.source_fingerprint(repo) != before


def test_linked_worktree_review_sees_its_own_commit_read_only(repo, tmp_path):
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "feature", str(linked), "base")
    (linked / "pkg" / "mod.py").write_text("def add(a, b):\n    return a + b + 0\n")
    _git(linked, "commit", "-qam", "linked change")
    assert _git(linked, "rev-parse", "HEAD") != _git(repo, "rev-parse", "HEAD")
    fake = make_fake(tmp_path, actions=[{"tool": "view_file"}])
    packet = agy_run.run(plan(linked, fake, command="code-review"), ENV).packet
    files = record(fake)["files"]
    assert files["pkg/mod.py"] == ["0o444", "def add(a, b):\n    return a + b + 0\n"]
    assert "+    return a + b + 0" in files[".agy-run-input/patch.diff"][1]
    assert packet["source"]["head"] == _git(linked, "rev-parse", "HEAD")


# --- pass-2 review findings (Codex, 2026-12-12; ruled in scope: H1, M1, M2, M3) -----------

def test_output_into_a_linked_worktree_git_metadata_is_refused(repo, tmp_path):
    """Security red case: the guard protected the worktree directory only; a
    linked worktree's git dir (and the common dir) live outside it."""
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "meta", str(linked), "base")
    git_dir = Path(_git(linked, "rev-parse", "--absolute-git-dir"))
    assert not str(git_dir).startswith(str(linked)), "precondition: git dir is outside"
    for target in (git_dir / "index.lock", repo / ".git" / "agy.json"):
        with pytest.raises(agy_run.Refused, match="git metadata"):
            agy_run.write_packet({"source": {}}, target, linked)
        assert not target.exists()


def test_a_later_update_cannot_erase_a_completed_forbidden_tool():
    erased = _stream(INIT, _step(name="define_subagent", index=4),
                     _step(name="read_file", index=4), OK)
    with pytest.raises(agy_run.Refused, match="more than one tool"):
        agy_run.parse_stream(erased)
    no_index = {"event": "step_update", "step_update": {
        "conversation_id": "A", "state": "DONE", "step_type": "tool", "tool_name": "view_file"}}
    with pytest.raises(agy_run.Refused, match="no step index"):
        agy_run.parse_stream(_stream(INIT, no_index, OK))
    kept = agy_run.parse_stream(_stream(INIT, _step(name="search_web", index=2),
                                        _step(name="search_web", state="ERROR", index=2), OK))
    assert agy_run.stream_violations(kept["tools"]), "a completed search stays visible"


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                    reason="uid 0 reads a 0000 directory; the failure cannot be planted")
def test_egress_survives_a_snapshot_that_cannot_be_observed(repo, tmp_path):
    raw = _stream(INIT, _step(name="search_web"), OK)
    fake = make_fake(tmp_path, raw=raw, chmod_cwd=0)
    with pytest.raises(agy_run.Refused, match="EGRESS"):
        agy_run.run(plan(repo, fake), ENV)


def test_tmpdir_candidates_are_checked_before_the_probe_write(repo, monkeypatch):
    """gettempdir() writes a probe file into TMPDIR on first use; an inside
    TMPDIR must be refused before that write."""
    inside = repo / "scratch"
    inside.mkdir()
    probes = []
    assert hasattr(agy_run.tempfile, "_get_default_tempdir"), "precondition: the prober exists"
    monkeypatch.setattr(agy_run.tempfile, "tempdir", None)
    monkeypatch.setattr(agy_run.tempfile, "_get_default_tempdir",
                        lambda: probes.append(1) or str(inside))
    monkeypatch.setenv("TMPDIR", str(inside))
    with pytest.raises(agy_run.Refused, match="inside the checkout"):
        agy_run.scratch_parent(repo.resolve())
    assert probes == [], "the checkout was probed before the refusal"


# --- pass-3 review findings fixed after the receipt (route 2: NOT second-model reviewed) ---

def test_cleanup_never_chmods_through_a_swapped_workspace_root(repo, tmp_path):
    outside = tmp_path / "outside"
    (outside / "inner").mkdir(parents=True)
    os.chmod(outside / "inner", 0o700)
    os.chmod(outside, 0o700)
    assert oct(outside.stat().st_mode & 0o777) == "0o700", "precondition: planted modes"
    raw = _stream(INIT, OK)
    fake = make_fake(tmp_path, raw=raw, swap_root_to=str(outside))
    with pytest.raises(agy_run.Refused):
        agy_run.run(plan(repo, fake), ENV)
    assert oct(outside.stat().st_mode & 0o777) == "0o700"
    assert oct((outside / "inner").stat().st_mode & 0o777) == "0o700"


def test_the_cli_writes_no_bytecode_beside_the_runner(tmp_path):
    copy = tmp_path / "cpp"
    (copy / "scripts").mkdir(parents=True)
    (copy / "lib").mkdir()
    shutil.copy2(SCRIPT, copy / "scripts" / "agy-run.py")
    shutil.copy2(ROOT / "lib" / "agy_run.py", copy / "lib" / "agy_run.py")
    assert not (copy / "lib" / "__pycache__").exists(), "precondition: no cache yet"
    # The real invocation has neither: conftest redirects the cache for the suite.
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
    subprocess.run([sys.executable, str(copy / "scripts" / "agy-run.py"), "validate",
                    "--input", str(tmp_path / "absent.json")], env=env,
                   capture_output=True, check=False)
    assert not (copy / "lib" / "__pycache__").exists()


def test_a_step_whose_last_update_is_not_terminal_refuses():
    reopened = _stream(INIT, _step(index=3), _step(state="ACTIVE", index=3), OK)
    with pytest.raises(agy_run.Refused, match="never finished"):
        agy_run.parse_stream(reopened)


def test_a_gitlink_change_reaches_the_patch_despite_ignore_submodules(repo, tmp_path):
    old, new = "1" * 40, "2" * 40
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{old},sub")
    _git(repo, "commit", "-qm", "gitlink")
    _git(repo, "branch", "-f", "base")
    _git(repo, "update-index", "--cacheinfo", f"160000,{new},sub")
    _git(repo, "commit", "-qm", "bump")
    _git(repo, "config", "diff.ignoreSubmodules", "all")
    assert _git(repo, "diff", "base", "HEAD") == "", "precondition: the config hides it"
    fake = make_fake(tmp_path, actions=[{"tool": "view_file"}])
    packet = agy_run.run(plan(repo, fake, command="code-review"), ENV).packet
    patch = record(fake)["files"][".agy-run-input/patch.diff"][1]
    assert old in patch and new in patch
    assert packet["source"]["omitted"] == ["sub (submodule)"]


# --- issue #2055: linked-worktree scratch guard & stream/egress hardening ----------------

def test_tmpdir_in_linked_worktree_git_dir_and_common_dir_is_refused_without_writes(
    repo, tmp_path, monkeypatch
):
    """F3 (#2055): TMPDIR/TEMP/TMP (or symlink alias) in linked git metadata must fail before probing."""
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "scratch-meta", str(linked), "base")
    git_dir = Path(_git(linked, "rev-parse", "--absolute-git-dir")).resolve()
    common_dir = Path(_git(linked, "rev-parse", "--git-common-dir")).resolve()
    assert linked.resolve() not in git_dir.parents and linked.resolve() not in common_dir.parents, (
        "precondition: linked worktree git metadata lives outside the worktree top level"
    )
    git_alias = tmp_path / "git-dir-alias"
    git_alias.symlink_to(git_dir)
    common_alias = tmp_path / "common-dir-alias"
    common_alias.symlink_to(common_dir)

    before_git = sorted(str(p.relative_to(git_dir)) for p in git_dir.rglob("*"))
    before_common = sorted(str(p.relative_to(common_dir)) for p in common_dir.rglob("*"))
    fake = make_fake(tmp_path)
    assert hasattr(agy_run.tempfile, "_get_default_tempdir"), "precondition: the prober exists"

    for env_var, candidate in (
        ("TMPDIR", git_dir),
        ("TEMP", common_dir),
        ("TMP", git_dir / "nested"),
        ("TMPDIR", git_alias),
        ("TMPDIR", common_alias),
    ):
        probes: list[int] = []
        monkeypatch.setattr(agy_run.tempfile, "tempdir", None)
        monkeypatch.setattr(
            agy_run.tempfile,
            "_get_default_tempdir",
            lambda _probes=probes, _cand=candidate: _probes.append(1) or str(_cand),
        )
        for name in ("TMPDIR", "TEMP", "TMP"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv(env_var, str(candidate))
        with pytest.raises(agy_run.Refused, match="git metadata"):
            agy_run.run(plan(linked, fake), ENV)
        assert probes == [], f"{env_var}={candidate} was probed before refusal"

    assert sorted(str(p.relative_to(git_dir)) for p in git_dir.rglob("*")) == before_git
    assert sorted(str(p.relative_to(common_dir)) for p in common_dir.rglob("*")) == before_common
    assert not (fake.parent / "record.json").exists(), "agy must never run after TMPDIR refusal"


@pytest.mark.parametrize("stream,reason", [
    (_stream(INIT, {"event": []}, OK), "unrecognised event"),
    (_stream(INIT, {"event": {}}, OK), "unrecognised event"),
    (_stream(INIT, {"event": "step_update", "step_update": {
        "conversation_id": "A", "step_index": 1, "state": "DONE",
        "step_type": [], "tool_name": "view_file"}}, OK), "unrecognised type"),
    (_stream(INIT, {"event": "step_update", "step_update": {
        "conversation_id": "A", "step_index": 1, "state": "DONE",
        "step_type": {}, "tool_name": "view_file"}}, OK), "unrecognised type"),
    (_stream(INIT, {"event": "step_update", "step_update": {
        "conversation_id": "A", "step_index": 1, "state": [],
        "step_type": "tool", "tool_name": "view_file"}}, OK), "invalid state"),
    (_stream(INIT, {"event": "step_update", "step_update": {
        "conversation_id": "A", "step_index": 1, "state": {},
        "step_type": "tool", "tool_name": "view_file"}}, OK), "invalid state"),
    (_stream(INIT, {"event": "step_update", "step_update": {
        "conversation_id": "A", "step_index": 1, "state": "DONE",
        "step_type": "user_input", "tool_name": []}}, OK), "names no tool"),
])
def test_parse_stream_refuses_unhashable_event_step_type_and_state_without_typeerror(
    stream, reason
):
    """F4 (#2055): unhashable JSON fields must raise Refused, never TypeError."""
    with pytest.raises(agy_run.Refused, match=reason):
        agy_run.parse_stream(stream)


def test_malformed_record_after_completed_search_web_preserves_egress_disclosure(repo, tmp_path):
    """F4 (#2055): malformed {"event": []} after search_web refuses cleanly with egress notice."""
    raw = _stream(INIT, _step(name="search_web"), {"event": []}, OK)
    fake = make_fake(tmp_path, raw=raw)
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.run(plan(repo, fake), ENV)
    msg = str(exc_info.value)
    assert "unrecognised event" in msg
    assert "also search_web: web search EGRESS" in msg

    out = tmp_path / "packet.json"
    result = _cli("ask", "--root", str(repo), "--output", str(out),
                  cwd=tmp_path, env=_fake_path_env(fake))
    assert result.returncode == 3, result.stderr
    assert "AGY_RUN: refused" in result.stderr
    assert "also search_web: web search EGRESS" in result.stderr
    assert "Traceback" not in result.stderr
    assert not out.exists()


def test_child_stderr_containing_egress_does_not_suppress_search_web_disclosure(repo, tmp_path):
    """F4 (#2055) + #2060: raw stderr is never echoed, and search_web egress is still disclosed."""
    raw = _stream(INIT, _step(name="search_web"))
    fake = make_fake(tmp_path, raw=raw, stderr="ERROR: EGRESS proxy timeout\n", exit=1)
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.run(plan(repo, fake), ENV)
    msg = str(exc_info.value)
    assert "agy exited 1" in msg
    assert "ERROR: EGRESS proxy timeout" not in msg
    assert "also search_web: web search EGRESS" in msg

    # And a normal stream-layer search_web refusal must not duplicate the disclosure.
    normal_dir = tmp_path / "normal"
    normal_dir.mkdir()
    normal = make_fake(normal_dir, actions=[{"tool": "search_web"}])
    with pytest.raises(agy_run.Refused) as normal_exc:
        agy_run.run(plan(repo, normal), ENV)
    assert str(normal_exc.value).count("web search EGRESS") == 1


def test_symlink_dotdot_tmpdir_triggers_zero_transient_writes_in_git_metadata(
    repo, tmp_path, monkeypatch
):
    """F3 (#2055): symlink+`..` TMPDIR/TEMP/TMP must not slip past Path.resolve() into tempfile probe."""
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "symlink-dotdot", str(linked), "base")
    git_dir = Path(_git(linked, "rev-parse", "--absolute-git-dir")).resolve()
    common_dir = Path(_git(linked, "rev-parse", "--git-common-dir")).resolve()
    outside = tmp_path / "outside" / "leaf"
    outside.mkdir(parents=True)
    git_link = git_dir / "escape"
    common_link = common_dir / "escape"
    git_link.symlink_to(outside)
    common_link.symlink_to(outside)

    git_cand = str(git_link / "..")
    common_cand = str(common_link / "..")
    # Precondition: Path.resolve() escapes outside git metadata, whereas os.path.abspath() lands inside it.
    assert Path(git_cand).resolve() == outside.parent.resolve()
    assert Path(os.path.realpath(os.path.normpath(os.path.abspath(git_cand)))) == git_dir
    assert Path(common_cand).resolve() == outside.parent.resolve()
    assert Path(os.path.realpath(os.path.normpath(os.path.abspath(common_cand)))) == common_dir

    guarded = {git_dir, common_dir}
    observed_writes: list[tuple[str, str]] = []
    active = [True]

    def _audit(event: str, args: tuple[Any, ...]) -> None:
        if not active[0]:
            return
        if event == "open":
            path_arg, mode, flags = args
            is_write = (isinstance(mode, str) and any(ch in mode for ch in "wx+a")) or (
                isinstance(flags, int) and bool(flags & (os.O_CREAT | os.O_WRONLY | os.O_RDWR))
            )
            if not is_write or not isinstance(path_arg, (str, bytes, os.PathLike)):
                return
            raw_path = os.fsdecode(path_arg)
        elif event in ("os.mkdir", "os.remove", "os.unlink", "os.rename"):
            raw_path = os.fsdecode(args[0]) if args and isinstance(args[0], (str, bytes, os.PathLike)) else ""
        else:
            return
        if not raw_path:
            return
        for candidate in (
            Path(raw_path).resolve(),
            Path(os.path.realpath(os.path.normpath(os.path.abspath(raw_path)))),
        ):
            if any(candidate == g or g in candidate.parents for g in guarded):
                observed_writes.append((event, raw_path))
                return

    sys.addaudithook(_audit)
    try:
        for env_var in ("TMPDIR", "TEMP", "TMP"):
            for cand in (git_cand, common_cand):
                monkeypatch.setattr(agy_run.tempfile, "tempdir", None)
                for name in ("TMPDIR", "TEMP", "TMP"):
                    monkeypatch.delenv(name, raising=False)
                monkeypatch.setenv(env_var, cand)
                with pytest.raises(agy_run.Refused, match="git metadata"):
                    agy_run.scratch_parent(linked)
    finally:
        active[0] = False
        git_link.unlink()
        common_link.unlink()

    assert observed_writes == [], f"transient writes landed in git metadata: {observed_writes}"


@pytest.mark.parametrize(
    "bad_line",
    [
        '{"x": ' + ("9" * 5000) + "}",
        ("[" * 3000) + ("]" * 3000),
    ],
    ids=["huge-int-value-error", "deeply-nested-recursion-error"],
)
def test_huge_int_and_deeply_nested_json_after_search_web_preserve_egress_disclosure(
    repo, tmp_path, bad_line
):
    """F4 (#2055): ValueError/RecursionError in json.loads must exit 3 with exactly one egress notice."""
    # Precondition: json.loads really raises ValueError or RecursionError on bad_line.
    with pytest.raises((ValueError, RecursionError)):
        json.loads(bad_line)

    raw = _stream(INIT, _step(name="search_web"), bad_line, OK)
    fake = make_fake(tmp_path, raw=raw)
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.run(plan(repo, fake), ENV)
    msg = str(exc_info.value)
    assert "not JSON lines" in msg
    assert msg.count("web search EGRESS") == 1

    out = tmp_path / "packet.json"
    result = _cli("ask", "--root", str(repo), "--output", str(out),
                  cwd=tmp_path, env=_fake_path_env(fake))
    assert result.returncode == 3, result.stderr
    assert "AGY_RUN: refused" in result.stderr
    assert result.stderr.count("web search EGRESS") == 1
    assert "Traceback" not in result.stderr
    assert not out.exists()


# --- issue #2060: not-signed-in refusal and non-echoing failure diagnostics ---

def test_preflight_not_signed_in_refuses_by_name_without_running_model_or_echoing_output(
    repo, tmp_path
):
    """#2060: agy login --status exit 1 refuses by name fast, never echoes stdout/stderr,
    and never launches agy -p."""
    fake = make_fake(
        tmp_path,
        login_status=1,
        login_stdout="Signed in as planted-account@example.invalid\n",
        login_stderr="Error: not signed in; run 'agy login' to sign in\nPLANTED-LOGIN-STDERR\n",
    )
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.run(plan(repo, fake), ENV)
    msg = str(exc_info.value)
    assert msg == agy_run.NOT_SIGNED_IN_REFUSAL
    for leaked in ("PLANTED-LOGIN-STDERR", "planted-account@example.invalid", "run 'agy login'"):
        assert leaked not in msg
    assert not (fake.parent / "record.json").exists(), "model call must not launch"
    login_env = json.loads((fake.parent / "login-record.json").read_text())["env"]
    assert login_env["HOME"] == ENV["HOME"]
    assert login_env["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true"

    out = tmp_path / "packet.json"
    result = _cli("ask", "--root", str(repo), "--output", str(out),
                  cwd=tmp_path, env=_fake_path_env(fake))
    assert result.returncode == 3
    assert agy_run.NOT_SIGNED_IN_REFUSAL in result.stderr
    assert "PLANTED-LOGIN-STDERR" not in result.stderr
    assert "planted-account@example.invalid" not in result.stdout + result.stderr
    assert not out.exists()


def test_preflight_login_status_stdout_is_never_echoed_on_success_or_unexpected_exit(
    repo, tmp_path
):
    """#2060 guardrail: login --status stdout (account identity) and stderr are never echoed."""
    ok_dir = tmp_path / "ok"
    ok_dir.mkdir()
    ok_fake = make_fake(
        ok_dir,
        login_status=0,
        login_stdout="Signed in as secret-identity@example.invalid (Google OAuth).\n",
    )
    out = tmp_path / "ok-packet.json"
    ok_res = _cli("ask", "--root", str(repo), "--output", str(out),
                  cwd=tmp_path, env=_fake_path_env(ok_fake))
    assert ok_res.returncode == 0, ok_res.stderr
    assert "secret-identity@example.invalid" not in ok_res.stdout + ok_res.stderr

    err_dir = tmp_path / "err"
    err_dir.mkdir()
    err_fake = make_fake(
        err_dir,
        login_status=2,
        login_stdout="Signed in as secret-identity@example.invalid\n",
        login_stderr="PLANTED-UNEXPECTED-LOGIN-STDERR\n",
    )
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.run(plan(repo, err_fake), ENV)
    msg = str(exc_info.value)
    assert msg == "agy login --status exited 2 (raw stderr omitted)"
    assert "secret-identity@example.invalid" not in msg
    assert "PLANTED-UNEXPECTED-LOGIN-STDERR" not in msg
    assert not (err_fake.parent / "record.json").exists()


def test_mid_run_hanging_auth_prompt_fails_fast_by_name_without_echoing_oauth_url(
    repo, tmp_path
):
    """#2060: a hanging OAuth sign-in prompt during agy -p is terminated immediately instead
    of waiting out timeout + 60s, and the raw OAuth URL is never echoed."""
    fake = make_fake(
        tmp_path,
        login_status=0,
        hang_auth_prompt=(
            "Authentication required. Please visit the URL to log in:\n"
            "  https://example.invalid/oauth?code_challenge=PLANTED-OAUTH-SECRET\n"
        ),
        hang_seconds=30,
    )
    t0 = time.monotonic()
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.run(plan(repo, fake), ENV)
    elapsed = time.monotonic() - t0
    msg = str(exc_info.value)
    assert elapsed < 5.0, f"expected fast fail on auth prompt, took {elapsed:.2f}s"
    assert msg == agy_run.NOT_SIGNED_IN_REFUSAL
    assert "PLANTED-OAUTH-SECRET" not in msg
    assert "example.invalid/oauth" not in msg


def test_mid_run_auth_prompt_after_completed_search_web_preserves_egress_disclosure(
    repo, tmp_path
):
    """#2060 + #2055: fast-fail termination still drains stdout and reports search_web egress."""
    fake = make_fake(
        tmp_path,
        login_status=0,
        pre_hang_stdout=_stream(INIT, _step(name="search_web")),
        hang_auth_prompt=(
            "Authentication required. Please visit the URL to log in:\n"
            "  https://example.invalid/oauth?secret=PLANTED-EGRESS-OAUTH\n"
        ),
        hang_seconds=30,
    )
    t0 = time.monotonic()
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.run(plan(repo, fake), ENV)
    elapsed = time.monotonic() - t0
    msg = str(exc_info.value)
    assert elapsed < 5.0, f"expected fast fail on auth prompt, took {elapsed:.2f}s"
    assert agy_run.NOT_SIGNED_IN_REFUSAL in msg
    assert "also search_web: web search EGRESS" in msg
    assert "PLANTED-EGRESS-OAUTH" not in msg


@pytest.mark.parametrize(
    ("scenario", "expected_refusal"),
    [
        (
            {
                "raw": "",
                "stderr": "auth: token expired and refresh token is not set\nPLANTED-SECRET-1\n",
                "exit": 1,
            },
            agy_run.NOT_SIGNED_IN_REFUSAL,
        ),
        (
            {
                "raw": "",
                "stderr": "Error: authentication required. Run 'agy login' to log in, then retry.\nPLANTED-SECRET-2\n",
                "exit": 1,
            },
            agy_run.NOT_SIGNED_IN_REFUSAL,
        ),
        (
            {
                "raw": "",
                "stderr": "billing plan selection is required; run 'agy login'\nPLANTED-SECRET-3\n",
                "exit": 1,
            },
            agy_run.PLAN_SELECTION_REFUSAL,
        ),
        (
            {
                "raw": _stream(
                    INIT,
                    {
                        "event": "result",
                        "result": {
                            "conversation_id": "A",
                            "status": "ERROR",
                            "response": "",
                            "error": "authentication failed or timed out: PLANTED-SECRET-4",
                        },
                    },
                ),
                "exit": 1,
            },
            agy_run.NOT_SIGNED_IN_REFUSAL,
        ),
        (
            {
                "raw": _stream(
                    INIT,
                    {
                        "event": "result",
                        "result": {
                            "conversation_id": "A",
                            "status": "ERROR",
                            "response": "partial",
                            "error": "authentication failed or timed out: PLANTED-SECRET-5",
                        },
                    },
                ),
                "exit": 0,
            },
            agy_run.NOT_SIGNED_IN_REFUSAL,
        ),
    ],
    ids=[
        "expired-token-stderr",
        "auth-required-stderr",
        "plan-selection-stderr",
        "result-error-nonzero",
        "result-error-zero",
    ],
)
def test_expired_token_and_auth_error_refuse_by_name_without_raw_echo(
    repo, tmp_path, scenario, expected_refusal
):
    """#2060: measured 1.5.30 auth failure markers refuse by name and never echo raw details."""
    fake = make_fake(tmp_path, **scenario)
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.run(plan(repo, fake), ENV)
    msg = str(exc_info.value)
    assert msg == expected_refusal
    assert "PLANTED-SECRET" not in msg


@pytest.mark.parametrize(
    ("stderr_text", "expected_msg", "planted_token"),
    [
        (
            "PLANTED-STACKTRACE: bearer=secret-value-99\n",
            "agy exited 2 (raw stderr omitted)",
            "PLANTED-STACKTRACE",
        ),
        (
            "rpc error: code = RESOURCE_EXHAUSTED desc = PLANTED-QUOTA-DETAIL\n",
            "agy exited 2 (quota or rate limit reached)",
            "PLANTED-QUOTA-DETAIL",
        ),
        (
            "context deadline exceeded: PLANTED-TIMEOUT-DETAIL\n",
            "agy exited 2 (request timed out)",
            "PLANTED-TIMEOUT-DETAIL",
        ),
        (
            "flag provided but not defined: --PLANTED-FLAG-DETAIL\n",
            "agy exited 2 (unrecognised CLI flag)",
            "PLANTED-FLAG-DETAIL",
        ),
    ],
    ids=["unrecognised", "quota", "timeout", "unknown-flag"],
)
def test_generic_nonzero_failure_uses_closed_diagnostic_without_echoing_raw_stderr(
    repo, tmp_path, stderr_text, expected_msg, planted_token
):
    """#2060: non-zero exits map only to closed diagnostics; raw agy stderr is never echoed."""
    fake = make_fake(tmp_path, raw="", stderr=stderr_text, exit=2)
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.run(plan(repo, fake), ENV)
    msg = str(exc_info.value)
    assert msg == expected_msg
    assert planted_token not in msg

    out = tmp_path / "packet.json"
    result = _cli("ask", "--root", str(repo), "--output", str(out),
                  cwd=tmp_path, env=_fake_path_env(fake))
    assert result.returncode == 3
    assert expected_msg in result.stderr
    assert planted_token not in result.stderr
    assert not out.exists()


# --- issue #2060 pass-1 review findings (Codex, 2026-12-14) -------------------

def test_process_group_cleanup_kills_sigterm_ignoring_grandchild_on_auth_prompt_and_timeout(
    repo, tmp_path
):
    """P1-F1 (#2060): SIGKILL escalation must cover surviving grandchildren even after the
    group leader exits on SIGTERM, on both auth-prompt termination and timeout."""
    for mode in ("auth_prompt", "timeout"):
        case_dir = tmp_path / mode
        case_dir.mkdir()
        pid_file = case_dir / "grandchild.pid"
        marker_file = case_dir / "survived.marker"
        child_code = (
            "import os, signal, time\n"
            "from pathlib import Path\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            f"Path({str(pid_file)!r}).write_text(str(os.getpid()))\n"
            "time.sleep(2.5)\n"
            f"Path({str(marker_file)!r}).write_text('SURVIVED')\n"
        )
        fake = case_dir / "agy"
        fake.write_text(
            f"#!{sys.executable}\n"
            "import os, signal, subprocess, sys, time\n"
            "from pathlib import Path\n"
            "argv = sys.argv[1:]\n"
            "if argv == ['--version']:\n"
            f"    print({_NEWEST_MEASURED!r}); raise SystemExit(0)\n"
            "if argv == ['login', '--status']:\n"
            "    raise SystemExit(0)\n"
            f"child_code = {child_code!r}\n"
            "subprocess.Popen([sys.executable, '-c', child_code], "
            "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            f"while not Path({str(pid_file)!r}).exists():\n"
            "    time.sleep(0.02)\n"
            f"if {mode!r} == 'auth_prompt':\n"
            "    sys.stderr.write('Authentication required. Please visit the URL to log in:\\n')\n"
            "    sys.stderr.flush()\n"
            "    time.sleep(10)\n"
            "else:\n"
            "    time.sleep(10)\n"
        )
        fake.chmod(0o755)
        if mode == "auth_prompt":
            with pytest.raises(agy_run.Refused, match="not signed in"):
                agy_run.run(plan(repo, fake), ENV)
        else:
            with pytest.raises(agy_run.Refused, match="within the time limit"):
                agy_run._run_agy_process([str(fake), "-p", "hi"], cwd=case_dir, env=ENV, timeout=0.3)
        grandchild_pid = int(pid_file.read_text().strip())
        with pytest.raises(ProcessLookupError):
            os.kill(grandchild_pid, 0)
        time.sleep(0.2)
        assert not marker_file.exists(), f"{mode}: grandchild survived and wrote marker"


def test_interrupted_selector_kills_launched_process_group(tmp_path, monkeypatch):
    """P1-F1 (#2060): an interrupted selector must tear down the launched process group."""
    pid_file = tmp_path / "child.pid"
    fake = tmp_path / "agy"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import os, signal, time\n"
        "from pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"Path({str(pid_file)!r}).write_text(str(os.getpid()))\n"
        "time.sleep(30)\n"
    )
    fake.chmod(0o755)

    real_select = agy_run.selectors.DefaultSelector.select

    def _interrupt_once(self, timeout=None):
        while not pid_file.exists():
            time.sleep(0.02)
        monkeypatch.setattr(agy_run.selectors.DefaultSelector, "select", real_select)
        raise RuntimeError("simulated selector interrupt")

    monkeypatch.setattr(agy_run.selectors.DefaultSelector, "select", _interrupt_once)
    with pytest.raises(RuntimeError, match="simulated selector interrupt"):
        agy_run._run_agy_process([str(fake), "-p", "hi"], cwd=tmp_path, env=ENV, timeout=10.0)
    child_pid = int(pid_file.read_text().strip())
    with pytest.raises(ProcessLookupError):
        os.kill(child_pid, 0)


def test_unrecognised_stream_event_and_malformed_result_status_never_echo_raw_upstream_error(
    repo, tmp_path
):
    """P1-F2 (#2060): raw upstream event payloads and unvalidated status values never reach stderr."""
    cases = [
        (
            "event",
            _stream(INIT, {"event": "error", "error": "PLANTED-PRIVATE-EVENT-MARKER"}, OK),
            "unrecognised event",
            "PLANTED-PRIVATE-EVENT-MARKER",
        ),
        (
            "status-dict",
            _stream(
                INIT,
                {
                    "event": "result",
                    "result": {
                        "conversation_id": "A",
                        "status": {"error": "PLANTED-PRIVATE-STATUS-OBJ"},
                        "response": "x",
                    },
                },
            ),
            "invalid or unrecognised",
            "PLANTED-PRIVATE-STATUS-OBJ",
        ),
        (
            "status-str",
            _stream(
                INIT,
                {
                    "event": "result",
                    "result": {
                        "conversation_id": "A",
                        "status": "PLANTED-PRIVATE-STATUS-STR",
                        "response": "x",
                    },
                },
            ),
            "invalid or unrecognised",
            "PLANTED-PRIVATE-STATUS-STR",
        ),
    ]
    for name, raw, expected_substr, planted in cases:
        case_dir = tmp_path / name
        case_dir.mkdir()
        fake = make_fake(case_dir, raw=raw, exit=0)
        out = case_dir / "packet.json"
        res = _cli("ask", "--root", str(repo), "--output", str(out),
                   cwd=case_dir, env=_fake_path_env(fake))
        assert res.returncode == 3, (name, res.stderr)
        assert expected_substr in res.stderr, (name, res.stderr)
        assert planted not in res.stdout + res.stderr, (name, res.stdout, res.stderr)
        assert not out.exists()


def test_structured_auth_errors_beat_missing_init_generic_timeout_and_contradictory_success(
    repo, tmp_path
):
    """P1-F3 (#2060): structured auth errors refuse by name even when exit=0 without init,
    when stderr carries deadline exceeded, or when result.status claims SUCCESS."""
    cases = [
        (
            "result-only-exit0",
            {
                "raw": _stream(
                    {
                        "event": "result",
                        "result": {
                            "conversation_id": "",
                            "status": "ERROR",
                            "response": "",
                            "error": "authentication failed or timed out",
                        },
                    }
                ),
                "exit": 0,
            },
        ),
        (
            "nonzero-with-deadline-stderr",
            {
                "raw": _stream(
                    {
                        "event": "result",
                        "result": {
                            "conversation_id": "",
                            "status": "ERROR",
                            "response": "",
                            "error": "authentication failed or timed out",
                        },
                    }
                ),
                "stderr": "context deadline exceeded\n",
                "exit": 1,
            },
        ),
        (
            "contradictory-success",
            {
                "raw": _stream(
                    INIT,
                    {
                        "event": "result",
                        "result": {
                            "conversation_id": "A",
                            "status": "SUCCESS",
                            "response": "bogus answer",
                            "error": "authentication failed or timed out",
                        },
                    },
                ),
                "exit": 0,
            },
        ),
    ]
    for name, scenario in cases:
        case_dir = tmp_path / name
        case_dir.mkdir()
        fake = make_fake(case_dir, **scenario)
        with pytest.raises(agy_run.Refused) as exc_info:
            agy_run.run(plan(repo, fake), ENV)
        assert str(exc_info.value) == agy_run.NOT_SIGNED_IN_REFUSAL, name


def test_invalid_utf8_in_model_stdout_refuses_and_preserves_egress_disclosure(repo, tmp_path):
    """P1-F4 (#2060): invalid UTF-8 in model stdout must refuse with exit 3 instead of
    writing a corrupted packet, while still disclosing prior search_web egress."""
    for name, include_egress in (("answer-only", False), ("after-search-web", True)):
        case_dir = tmp_path / name
        case_dir.mkdir()
        fake = case_dir / "agy"
        prefix = _stream(INIT, _step(name="search_web")) if include_egress else _stream(INIT)
        fake.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "argv = sys.argv[1:]\n"
            "if argv == ['--version']:\n"
            f"    print({_NEWEST_MEASURED!r}); raise SystemExit(0)\n"
            "if argv == ['login', '--status']:\n"
            "    raise SystemExit(0)\n"
            f"sys.stdout.buffer.write({prefix.encode('utf-8')!r})\n"
            "sys.stdout.buffer.write(b'{\"event\":\"result\",\"result\":{\"conversation_id\":\"A\","
            "\"status\":\"SUCCESS\",\"response\":\"fine\\xff\"}}\\n')\n"
            "sys.stdout.buffer.flush()\n"
        )
        fake.chmod(0o755)
        out = case_dir / "packet.json"
        res = _cli("ask", "--root", str(repo), "--output", str(out),
                   cwd=case_dir, env=_fake_path_env(fake))
        assert res.returncode == 3, (name, res.stdout, res.stderr)
        assert "not valid UTF-8" in res.stderr, (name, res.stderr)
        if include_egress:
            assert "also search_web: web search EGRESS" in res.stderr, res.stderr
        assert not out.exists()


def test_check_login_discards_invalid_utf8_stdout_and_handles_invalid_utf8_stderr(tmp_path):
    """P1-F5 (#2060): login --status stdout is discarded (DEVNULL) and stderr is decoded
    tolerantly so invalid UTF-8 never raises UnicodeDecodeError."""
    ok_dir = tmp_path / "ok"
    ok_dir.mkdir()
    ok_fake = ok_dir / "agy"
    ok_fake.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "sys.stdout.buffer.write(b'Signed in as \\xff\\xfe-account\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "raise SystemExit(0)\n"
    )
    ok_fake.chmod(0o755)
    agy_run.check_login(str(ok_fake), ENV, ok_dir)

    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    bad_fake = bad_dir / "agy"
    bad_fake.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "sys.stdout.buffer.write(b'\\xff\\xfe')\n"
        "sys.stderr.buffer.write(b'\\xff\\xfeError: not signed in\\n')\n"
        "sys.stderr.buffer.flush()\n"
        "raise SystemExit(1)\n"
    )
    bad_fake.chmod(0o755)
    with pytest.raises(agy_run.Refused) as exc_info:
        agy_run.check_login(str(bad_fake), ENV, bad_dir)
    assert str(exc_info.value) == agy_run.NOT_SIGNED_IN_REFUSAL


def test_control_runner_rejects_stdout_leak_and_packet_written_on_refusal(tmp_path):
    """P1-F6 (#2060): controls/agy-run/run-case.py must fail (ERROR) under PYTHONOPTIMIZE=1
    if a gate leaks forbidden markers on stdout OR writes the packet file before refusing."""
    run_case = ROOT / "controls" / "agy-run" / "run-case.py"
    cases = [
        (
            "not-signed-in",
            agy_run.NOT_SIGNED_IN_REFUSAL,
            "PLANTED-LOGIN-STDERR-SECRET",
        ),
        (
            "not-signed-in-prompt",
            agy_run.NOT_SIGNED_IN_REFUSAL,
            "PLANTED-OAUTH-CHALLENGE",
        ),
        (
            "generic-failure-no-raw-stderr",
            "agy exited 1 (raw stderr omitted)",
            "PLANTED-RAW-STDERR-TRACE",
        ),
    ]
    env = dict(os.environ, PYTHONOPTIMIZE="1")
    for case_name, refusal_text, leak_token in cases:
        case_path = ROOT / "controls" / "agy-run" / "cases" / case_name
        stdout_leaker = tmp_path / f"stdout-leaker-{case_name}.py"
        stdout_leaker.write_text(
            "import sys\n"
            f"print({leak_token!r})\n"
            f"sys.stderr.write('AGY_RUN: refused (' + {refusal_text!r} + ')\\n')\n"
            "raise SystemExit(3)\n"
        )
        res_leak = subprocess.run(
            [sys.executable, "-O", str(run_case), str(case_path), str(stdout_leaker)],
            cwd=ROOT, text=True, capture_output=True, env=env, check=False,
        )
        assert res_leak.returncode == 3, (case_name, res_leak.stdout, res_leak.stderr)
        assert "AGY_RUN_CONTROL: ERROR" in res_leak.stdout

        packet_writer = tmp_path / f"packet-writer-{case_name}.py"
        packet_writer.write_text(
            "import argparse, json, sys\n"
            "p = argparse.ArgumentParser()\n"
            "p.add_argument('cmd'); p.add_argument('--root'); p.add_argument('--output')\n"
            "args, _ = p.parse_known_args()\n"
            "with open(args.output, 'w') as f: json.dump({'schema': 'agy-run/1'}, f)\n"
            f"sys.stderr.write('AGY_RUN: refused (' + {refusal_text!r} + ')\\n')\n"
            "raise SystemExit(3)\n"
        )
        res_pkt = subprocess.run(
            [sys.executable, "-O", str(run_case), str(case_path), str(packet_writer)],
            cwd=ROOT, text=True, capture_output=True, env=env, check=False,
        )
        assert res_pkt.returncode == 3, (case_name, res_pkt.stdout, res_pkt.stderr)
        assert "AGY_RUN_CONTROL: ERROR" in res_pkt.stdout


# --- issue #2060 pass-2 review findings (Codex, 2026-12-14) -------------------

def test_selector_construction_failure_and_huge_timeout_leave_no_surviving_child(
    repo, tmp_path, monkeypatch
):
    """P2-F1 (#2060): selector construction errors must still kill the launched process group,
    and huge/non-finite timeouts must refuse cleanly before launching agy."""
    # Part A: simulated DefaultSelector() OSError right after Popen
    sel_dir = tmp_path / "sel-fail"
    sel_dir.mkdir()
    pid_file = sel_dir / "child.pid"
    marker_file = sel_dir / "survived.marker"
    child_script = sel_dir / "agy"
    child_script.write_text(
        f"#!{sys.executable}\n"
        "import os, signal, time\n"
        "from pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"Path({str(pid_file)!r}).write_text(str(os.getpid()))\n"
        "time.sleep(0.8)\n"
        f"Path({str(marker_file)!r}).write_text('SURVIVED')\n"
    )
    child_script.chmod(0o755)

    def _fail_selector():
        deadline = time.monotonic() + 2.0
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        raise OSError("simulated selector construction failure")

    monkeypatch.setattr(agy_run.selectors, "DefaultSelector", _fail_selector)
    with pytest.raises(OSError, match="simulated selector construction failure"):
        agy_run._run_agy_process([str(child_script), "-p", "hi"], cwd=sel_dir, env=ENV, timeout=10.0)
    monkeypatch.undo()

    if pid_file.exists():
        child_pid = int(pid_file.read_text().strip())
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)
    time.sleep(0.2)
    assert not marker_file.exists()

    # Part B: CLI --timeout 10**400 (OverflowError) and invalid <=0 timeouts refuse before launch
    for bad_timeout in (str(10**400), "0", "-5"):
        t_dir = tmp_path / f"timeout-{len(bad_timeout)}-{bad_timeout[:4]}"
        t_dir.mkdir()
        fake = make_fake(t_dir)
        out = t_dir / "packet.json"
        res = _cli(
            "ask", "--root", str(repo), "--output", str(out),
            "--timeout", bad_timeout, cwd=t_dir, env=_fake_path_env(fake),
        )
        assert res.returncode == 3, (bad_timeout, res.stderr)
        assert "AGY_RUN: refused" in res.stderr
        assert "Traceback" not in res.stderr and "OverflowError" not in res.stderr
        assert not (fake.parent / "record.json").exists(), "agy must never launch on bad timeout"
        assert not out.exists()


def test_malformed_stream_fields_and_unknown_step_states_never_echo_raw_payloads(repo, tmp_path):
    """P2-F2 (#2060): malformed step_update.state, unknown string states, conversation_id,
    step_type, and permission_mode must never echo raw upstream payloads in CLI stderr."""
    cases = [
        (
            "state-obj",
            _stream(
                INIT,
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": "A",
                        "step_index": 1,
                        "state": {"error": "PRIVATE-STATE-OBJ"},
                        "step_type": "tool",
                        "tool_name": "read_file",
                    },
                },
                OK,
            ),
            "invalid state",
            "PRIVATE-STATE-OBJ",
        ),
        (
            "state-unknown-str",
            _stream(
                INIT,
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": "A",
                        "step_index": 1,
                        "state": "PRIVATE-UNKNOWN-STATE-STRING",
                        "step_type": "tool",
                        "tool_name": "read_file",
                    },
                },
                OK,
            ),
            "invalid state",
            "PRIVATE-UNKNOWN-STATE-STRING",
        ),
        (
            "cid-obj",
            _stream(
                INIT,
                {
                    "event": "result",
                    "result": {
                        "conversation_id": {"error": "PRIVATE-CID-OBJ"},
                        "status": "SUCCESS",
                        "response": "ok",
                    },
                },
            ),
            "mixes conversations",
            "PRIVATE-CID-OBJ",
        ),
        (
            "step-type-obj",
            _stream(
                INIT,
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": "A",
                        "step_index": 1,
                        "state": "DONE",
                        "step_type": {"error": "PRIVATE-STEPTYPE-OBJ"},
                        "tool_name": "read_file",
                    },
                },
                OK,
            ),
            "unrecognised type",
            "PRIVATE-STEPTYPE-OBJ",
        ),
        (
            "perm-mode-obj",
            _stream(
                {
                    "event": "init",
                    "conversation_id": "A",
                    "init": {"permission_mode": {"error": "PRIVATE-MODE-OBJ"}},
                },
                OK,
            ),
            "permission_mode is <invalid>",
            "PRIVATE-MODE-OBJ",
        ),
    ]
    for name, raw, expected_substr, private_marker in cases:
        case_dir = tmp_path / name
        case_dir.mkdir()
        fake = make_fake(case_dir, raw=raw, exit=0)
        out = case_dir / "packet.json"
        res = _cli(
            "ask", "--root", str(repo), "--output", str(out),
            cwd=case_dir, env=_fake_path_env(fake),
        )
        assert res.returncode == 3, (name, res.stderr)
        assert expected_substr in res.stderr, (name, res.stderr)
        assert private_marker not in res.stdout + res.stderr, (name, res.stdout, res.stderr)
        assert not out.exists()


# --- issue #2060 pass-3 review findings (Codex, 2026-12-14) -------------------

def test_decoder_init_interrupt_never_leaves_child_running(tmp_path, monkeypatch):
    """P3-F1 (#2060): decoder construction happens BEFORE Popen so an interrupt during
    decoder construction never spawns an unmanaged child."""
    marker = tmp_path / "spawned.marker"
    child = tmp_path / "agy"
    child.write_text(
        f"#!{sys.executable}\n"
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('SPAWNED')\n"
    )
    child.chmod(0o755)

    def _interrupt_decoder(_encoding):
        raise KeyboardInterrupt("simulated interrupt during decoder construction")

    monkeypatch.setattr(agy_run.codecs, "getincrementaldecoder", _interrupt_decoder)
    with pytest.raises(KeyboardInterrupt, match="simulated interrupt"):
        agy_run._run_agy_process([str(child), "-p", "hi"], cwd=tmp_path, env=ENV, timeout=10.0)
    time.sleep(0.15)
    assert not marker.exists(), "child must not have been spawned when decoder init failed"


def test_tools_seen_summary_and_trailing_newline_tokens_never_echo_raw_payloads(repo, tmp_path):
    """P3-F2 (#2060): [tools seen: ...] scrubs raw unknown tool names and fullmatch rejects
    trailing newlines in tool names and permission_mode."""
    cases = [
        (
            "private-tool-name",
            _stream(INIT, _step(name="upstream failure: PRIVATE data"), OK),
            "PRIVATE data",
        ),
        (
            "trailing-newline-tool",
            _stream(INIT, _step(name="bad_tool\n"), OK),
            "'bad_tool\\n'",
        ),
        (
            "trailing-newline-perm-mode",
            _stream(
                {
                    "event": "init",
                    "conversation_id": "A",
                    "init": {"permission_mode": "always-proceed\n"},
                },
                OK,
            ),
            "'always-proceed\\n'",
        ),
    ]
    for name, raw, forbidden in cases:
        case_dir = tmp_path / name
        case_dir.mkdir()
        fake = make_fake(case_dir, raw=raw, exit=0)
        out = case_dir / "packet.json"
        res = _cli(
            "ask", "--root", str(repo), "--output", str(out),
            cwd=case_dir, env=_fake_path_env(fake),
        )
        assert res.returncode == 3, (name, res.stderr)
        assert forbidden not in res.stdout + res.stderr, (name, res.stdout, res.stderr)
        assert not out.exists()


@pytest.mark.parametrize("bad_timeout", ["nan", "inf", "-inf", "NaN", "1.5", "not-a-number"])
def test_cli_non_finite_and_invalid_timeouts_exit_3_before_launch(repo, tmp_path, bad_timeout):
    """P3-F3 (#2060): non-finite and non-integer CLI --timeout values refuse with exit 3
    consistently with 0/-5/10**400 rather than argparse exit 2."""
    fake = make_fake(tmp_path)
    out = tmp_path / "packet.json"
    res = _cli(
        "ask", "--root", str(repo), "--output", str(out),
        "--timeout", bad_timeout, cwd=tmp_path, env=_fake_path_env(fake),
    )
    assert res.returncode == 3, (bad_timeout, res.stderr)
    assert "AGY_RUN: refused" in res.stderr
    assert not (fake.parent / "record.json").exists()
    assert not out.exists()


# --- issue #2060 pass-4 review findings (Codex, 2026-12-14) -------------------

def test_timeout_flag_never_consumes_other_options_or_discards_earlier_invalid_values(
    repo, tmp_path
):
    """P4-F1 (#2060): `--timeout --receipt --timeout 5` must not swallow `--receipt`,
    and `--timeout nan --timeout 10` (or duplicate --timeout) must fail before launch."""
    # Case 1: missing --timeout operand followed by --receipt must fail (exit 2) before launch.
    d1 = tmp_path / "swallow-receipt"
    d1.mkdir()
    fake1 = make_fake(d1)
    out1 = d1 / "packet.json"
    res1 = _cli(
        "ask", "--root", str(repo), "--output", str(out1),
        "--timeout", "--receipt", "--timeout", "5",
        cwd=d1, env=_fake_path_env(fake1),
    )
    assert res1.returncode == 2, res1.stderr
    assert not (fake1.parent / "record.json").exists()
    assert not out1.exists()

    # Case 2: earlier invalid --timeout must never be masked by a later valid --timeout.
    d2 = tmp_path / "masked-nan"
    d2.mkdir()
    fake2 = make_fake(d2)
    out2 = d2 / "packet.json"
    res2 = _cli(
        "ask", "--root", str(repo), "--output", str(out2),
        "--timeout", "nan", "--timeout", "10",
        cwd=d2, env=_fake_path_env(fake2),
    )
    assert res2.returncode == 3, res2.stderr
    assert "AGY_RUN: refused" in res2.stderr
    assert not (fake2.parent / "record.json").exists()
    assert not out2.exists()

    # Case 3: duplicate valid --timeout is also refused cleanly before launch.
    d3 = tmp_path / "dup-timeout"
    d3.mkdir()
    fake3 = make_fake(d3)
    out3 = d3 / "packet.json"
    res3 = _cli(
        "ask", "--root", str(repo), "--output", str(out3),
        "--timeout", "5", "--timeout", "10",
        cwd=d3, env=_fake_path_env(fake3),
    )
    assert res3.returncode == 3, res3.stderr
    assert "only once" in res3.stderr
    assert not (fake3.parent / "record.json").exists()
    assert not out3.exists()


# --- issue #2064: /agy:{status,exec,auto,help} --------------------------------


def test_status_ready_json_and_text_without_account_echo(tmp_path):
    """status checks CLI version pin, login state (no account echo), and #1886 AgyAdapter."""
    fake = make_fake(
        tmp_path,
        login_status=0,
        login_stdout="Signed in as secret-operator@example.invalid (Google OAuth).\n",
    )
    env = _fake_path_env(fake)
    res_json = _cli("status", "--json", cwd=tmp_path, env=env)
    assert res_json.returncode == 0, res_json.stdout + res_json.stderr
    payload = agy_run.strict_json_loads(res_json.stdout)
    agy_run.validate_status_payload(payload)
    assert payload["ready"] is True
    assert payload["status"] == "ready"
    assert payload["cli"]["installed"] is True
    assert payload["cli"]["version"] == agy_run.AGY_MEASURED_VERSIONS[-1]
    assert payload["cli"]["pinned_version"] == agy_run.AGY_MEASURED_VERSIONS[-1]
    assert payload["cli"]["measured_versions"] == list(agy_run.AGY_MEASURED_VERSIONS)
    assert payload["cli"]["version_matches_pin"] is True
    assert payload["auth"]["signed_in"] is True
    assert payload["auth"]["state"] == "signed_in"
    assert payload["runtime_evidence_adapter"]["available"] is True
    assert payload["runtime_evidence_adapter"]["runtime"] == "agy"
    assert "implementer" in payload["runtime_evidence_adapter"]["supported_roles"]
    assert "reviewer" in payload["runtime_evidence_adapter"]["supported_roles"]
    assert "secret-operator@example.invalid" not in res_json.stdout + res_json.stderr
    assert res_json.stderr.splitlines()[-1] == "AGY_RUN_EXIT=0"

    res_txt = _cli("status", cwd=tmp_path, env=env)
    assert res_txt.returncode == 0, res_txt.stdout + res_txt.stderr
    assert "AGY_STATUS: ready" in res_txt.stdout
    assert "AGY_RUN_EXIT=" not in res_txt.stdout
    assert "secret-operator@example.invalid" not in res_txt.stdout + res_txt.stderr
    assert res_txt.stderr.splitlines()[-1] == "AGY_RUN_EXIT=0"


def test_status_not_signed_in_and_version_mismatch_and_enoexec(tmp_path):
    """status refuses unsigned-in, wrong version, and ENOEXEC cleanly with valid JSON."""
    # Unsigned in
    d1 = tmp_path / "unsigned"
    d1.mkdir()
    fake1 = make_fake(
        d1,
        login_status=1,
        login_stdout="Signed in as private@example.invalid\n",
        login_stderr="RAW_LOGIN_SECRET_LINE\n",
    )
    res1 = _cli("status", "--json", cwd=d1, env=_fake_path_env(fake1))
    assert res1.returncode == 3, res1.stdout + res1.stderr
    p1 = agy_run.strict_json_loads(res1.stdout)
    agy_run.validate_status_payload(p1)
    assert p1["ready"] is False
    assert p1["auth"]["state"] == "not_signed_in"
    assert "not signed in on this host" in p1["auth"]["error"]
    assert "private@example.invalid" not in res1.stdout + res1.stderr
    assert "RAW_LOGIN_SECRET_LINE" not in res1.stdout + res1.stderr
    assert res1.stderr.splitlines()[-1] == "AGY_RUN_EXIT=3"

    # Unmeasured version (#2220): ready, flagged unmeasured, warning on stderr only
    d2 = tmp_path / "wrong-ver"
    d2.mkdir()
    fake2 = make_fake(d2, version=_NEXT_UNMEASURED)
    res2 = _cli("status", "--json", cwd=d2, env=_fake_path_env(fake2))
    assert res2.returncode == 0, res2.stdout + res2.stderr
    p2 = agy_run.strict_json_loads(res2.stdout)
    assert p2["ready"] is True
    assert p2["cli"]["version_matches_pin"] is False
    assert p2["cli"]["version_measured"] is False
    assert "not in measured versions" in res2.stderr

    # ENOEXEC binary still produces valid status --json
    d3 = tmp_path / "enoexec"
    d3.mkdir()
    bad_bin = d3 / "agy"
    bad_bin.write_bytes(b"\x7fELF\x00\x00\x00\x00bad-exec-format")
    bad_bin.chmod(0o755)
    env3 = {
        "PATH": f"{d3}{os.pathsep}{os.environ.get('PATH', '')}",
        "HOME": str(d3),
    }
    res3 = _cli("status", "--json", cwd=d3, env=env3)
    assert res3.returncode == 3, res3.stdout + res3.stderr
    p3 = agy_run.strict_json_loads(res3.stdout)
    agy_run.validate_status_payload(p3)
    assert p3["ready"] is False
    assert p3["cli"]["version_matches_pin"] is False


def test_status_reports_not_ready_when_adapter_unavailable(tmp_path, monkeypatch):
    """status reflects #1886 AgyAdapter unavailability cleanly."""
    fake = make_fake(tmp_path)
    monkeypatch.setattr(
        agy_run,
        "check_runtime_evidence_adapter",
        lambda: {
            "available": False,
            "runtime": "agy",
            "supported_roles": [],
            "selector_kinds": [],
            "error": "AGY runtime-evidence adapter unavailable (RuntimeError)",
        },
    )
    payload = agy_run.collect_status(_fake_path_env(fake))
    agy_run.validate_status_payload(payload)
    assert payload["ready"] is False
    assert payload["status"] == "not_ready"
    assert payload["cli"]["version_matches_pin"] is True
    assert payload["auth"]["signed_in"] is True
    assert payload["runtime_evidence_adapter"]["available"] is False


def test_exec_greenfield_cwd_stdin_transport_env_scrub_and_redacted_stream(tmp_path):
    """exec works in a greenfield non-git dir, uses stdin >128 KiB, scrubs env, redacts stream."""
    work = tmp_path / "greenfield-empty"
    work.mkdir()
    fake = make_fake(
        tmp_path,
        response="GREENFIELD-DONE",
        actions=[
            {"tool": "view_file", "state": "DONE"},
            {"tool": "search_web", "state": "DONE"},
            {"tool": "run_command", "state": "ERROR"},
        ],
    )
    out = tmp_path / "exec-packet.json"
    stream_out = tmp_path / "exec-stream.jsonl"
    big_prompt = "Build greenfield app:\n" + ("A" * 140_000) + "\n"
    env = {
        **_fake_path_env(fake),
        "ANTHROPIC_API_KEY": "sk-" + "ant-secret-must-not-leak",
        "GH_TOKEN": "ghp_" + "secret_must_not_leak",
        "AGY_CLI_DISABLE_AUTO_UPDATE": "false",
    }
    res = _cli(
        "exec",
        "--cwd",
        str(work),
        "--output",
        str(out),
        "--stream-output",
        str(stream_out),
        cwd=tmp_path,
        stdin=big_prompt,
        env=env,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert res.stderr.splitlines()[-1] == "AGY_RUN_EXIT=0"
    assert oct(out.stat().st_mode & 0o777) == "0o600"
    assert oct(stream_out.stat().st_mode & 0o777) == "0o600"

    packet = agy_run.strict_json_loads(out.read_text(encoding="utf-8"))
    agy_run.validate_exec_packet(packet)
    assert packet["answer"] == "GREENFIELD-DONE"
    assert packet["cwd"] == str(work.resolve())
    assert packet["network"] == "unrestricted (exec)"
    assert packet["requested_mode"] == "auto"
    assert packet["observed_permission_mode"] == "auto"
    assert packet["tool_attempts"] == 3
    assert packet["tool_errors"] == 1
    assert packet["web_tools_used"] == ["search_web"]
    assert packet["provenance"] == "unattested"
    assert packet["model"] is None

    # Exec packet is strictly rejected by read-only validate!
    val = _cli("validate", "--input", str(out), cwd=tmp_path)
    assert val.returncode == 3

    # Verify child env scrubbing and stdin delivery (never on argv)
    rec = json.loads((fake.parent / "record.json").read_text(encoding="utf-8"))
    assert rec["cwd"] == str(work.resolve())
    assert rec["stdin_bytes"] == len(big_prompt.encode("utf-8"))
    assert "ANTHROPIC_API_KEY" not in rec["env"]
    assert "GH_TOKEN" not in rec["env"]
    assert rec["env"]["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true"
    assert "--input-format" in rec["argv"] and "text" in rec["argv"]
    assert big_prompt not in rec["argv"]

    # Redacted JSONL stream preserves validated discriminators/tool names and redacts payloads
    stream_lines = [
        agy_run.strict_json_loads(ln)
        for ln in stream_out.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len(stream_lines) == 5
    assert stream_lines[0]["init"]["cwd"] == "<redacted>"
    assert stream_lines[0]["init"]["permission_mode"] == "auto"
    assert stream_lines[1]["step_update"]["tool_name"] == "view_file"
    assert stream_lines[2]["step_update"]["tool_name"] == "search_web"
    assert stream_lines[-1]["result"]["response"] == "<redacted>"
    assert "GREENFIELD-DONE" not in stream_out.read_text(encoding="utf-8")


def test_exec_refuses_incomplete_stdin_delivery_even_on_exit_zero(tmp_path):
    """BrokenPipe on stdin before full prompt delivery must refuse even if child exits 0."""
    work = tmp_path / "work"
    work.mkdir()
    fake = make_fake(tmp_path, skip_stdin=True, response="IGNORED-PROMPT")
    out = tmp_path / "incomplete-stdin.json"
    res = _cli(
        "exec",
        "--cwd",
        str(work),
        "--output",
        str(out),
        cwd=tmp_path,
        stdin="B" * 200_000,
        env=_fake_path_env(fake),
    )
    assert res.returncode == 3, res.stdout + res.stderr
    assert "incomplete prompt delivery" in res.stderr
    assert not out.exists()


def test_exec_reaps_stubborn_grandchild_on_leader_exit_and_timeout(tmp_path):
    """Process-group SIGTERM->SIGKILL reaps SIGTERM-ignoring grandchildren on leader exit & timeout."""
    from tests.supervise_reap import pid_alive

    # Case 1: leader exits 0 while stubborn grandchild survives
    d1 = tmp_path / "leader-exit"
    d1.mkdir()
    work1 = d1 / "work"
    work1.mkdir()
    gc_pid_file = d1 / "gc.pid"
    gc_ready_file = d1 / "gc.ready"
    fake1 = make_fake(
        d1,
        response="LEADER-DONE",
        spawn_grandchild_pid_file=str(gc_pid_file),
        grandchild_ready_file=str(gc_ready_file),
        grandchild_ignore_sigterm=True,
    )
    res1 = agy_run.run_exec(
        agy_run.ExecPlan(
            cwd=work1,
            prompt_text="spawn grandchild",
            output=d1 / "out1.json",
            agy=str(fake1),
            timeout=15,
        ),
        parent_env=_fake_path_env(fake1),
    )
    assert res1.packet["answer"] == "LEADER-DONE"
    assert gc_ready_file.is_file() and gc_pid_file.is_file()
    gc_pid = int(gc_pid_file.read_text(encoding="utf-8").strip())
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and pid_alive(gc_pid):
        time.sleep(0.05)
    assert not pid_alive(gc_pid), f"grandchild {gc_pid} survived leader-exit pgid cleanup"

    # Case 2: timeout kills SIGTERM-ignoring leader + stubborn grandchild
    d2 = tmp_path / "timeout"
    d2.mkdir()
    work2 = d2 / "work"
    work2.mkdir()
    gc2_pid_file = d2 / "gc2.pid"
    gc2_ready_file = d2 / "gc2.ready"
    fake2 = make_fake(
        d2,
        sleep_seconds=30,
        ignore_sigterm=True,
        spawn_grandchild_pid_file=str(gc2_pid_file),
        grandchild_ready_file=str(gc2_ready_file),
        grandchild_ignore_sigterm=True,
    )
    with pytest.raises(agy_run.Refused, match="did not finish within 1s"):
        agy_run.run_exec(
            agy_run.ExecPlan(
                cwd=work2,
                prompt_text="stall",
                output=d2 / "out2.json",
                agy=str(fake2),
                timeout=1,
            ),
            parent_env=_fake_path_env(fake2),
        )
    if gc2_pid_file.is_file():
        gc2_pid = int(gc2_pid_file.read_text(encoding="utf-8").strip())
        deadline2 = time.monotonic() + 2.0
        while time.monotonic() < deadline2 and pid_alive(gc2_pid):
            time.sleep(0.05)
        assert not pid_alive(gc2_pid), f"timed-out grandchild {gc2_pid} survived cleanup"


def test_exec_cleans_up_process_group_on_interrupt_immediately_after_popen(tmp_path, monkeypatch):
    """AST proves try: immediately follows Popen; KeyboardInterrupt reaps parent + stubborn grandchild."""
    import ast

    from tests.supervise_reap import pid_alive

    source = (ROOT / "lib" / "agy_run.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    run_exec_fn = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "run_exec"
    )
    popen_guarded = False
    for node in ast.walk(run_exec_fn):
        body = getattr(node, "body", None)
        if not isinstance(body, list):
            continue
        for idx, stmt in enumerate(body):
            if (
                isinstance(stmt, ast.Try)
                and any(
                    isinstance(inner, ast.Assign)
                    and isinstance(inner.value, ast.Call)
                    and isinstance(inner.value.func, ast.Attribute)
                    and inner.value.func.attr == "Popen"
                    for inner in stmt.body
                )
            ):
                assert idx + 1 < len(body) and isinstance(body[idx + 1], ast.Try), (
                    "statement immediately after Popen block must be try:"
                )
                popen_guarded = True
    assert popen_guarded, "precondition: subprocess.Popen must exist in run_exec"

    work = tmp_path / "work"
    work.mkdir()
    gc_pid_file = tmp_path / "int-gc.pid"
    gc_ready_file = tmp_path / "int-gc.ready"
    fake = make_fake(
        tmp_path,
        sleep_seconds=30,
        spawn_grandchild_pid_file=str(gc_pid_file),
        grandchild_ready_file=str(gc_ready_file),
        grandchild_ignore_sigterm=True,
    )
    captured: dict[str, int] = {}

    def _boom(proc, prompt_bytes, **_kwargs):
        assert proc.stdin is not None
        proc.stdin.write(prompt_bytes)
        proc.stdin.close()
        wait_deadline = time.monotonic() + 5.0
        while time.monotonic() < wait_deadline and not (
            gc_ready_file.is_file() and gc_pid_file.is_file()
        ):
            time.sleep(0.02)
        assert gc_ready_file.is_file(), "precondition: grandchild must install SIG_IGN before interrupt"
        assert gc_pid_file.is_file(), "precondition: grandchild pid file must exist"
        gc_pid = int(gc_pid_file.read_text(encoding="utf-8").strip())
        assert pid_alive(proc.pid)
        assert pid_alive(gc_pid)
        captured["parent"] = proc.pid
        captured["grandchild"] = gc_pid
        raise KeyboardInterrupt("injected")

    monkeypatch.setattr(agy_run, "_communicate_bounded", _boom)
    with pytest.raises(KeyboardInterrupt):
        agy_run.run_exec(
            agy_run.ExecPlan(
                cwd=work,
                prompt_text="interrupt me",
                output=tmp_path / "int.json",
                agy=str(fake),
                timeout=15,
            ),
            parent_env=_fake_path_env(fake),
        )
    for role_name, pid in captured.items():
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and pid_alive(pid):
            time.sleep(0.05)
        assert not pid_alive(pid), f"{role_name} pid {pid} survived interrupt cleanup"


def test_exec_bounded_stdout_and_stderr_caps_and_atomic_output_refusal(tmp_path):
    """Oversized stdout/stderr refuses cleanly; existing/symlink/duplicate outputs refuse."""
    work = tmp_path / "work"
    work.mkdir()
    d_out = tmp_path / "big-stdout"
    d_out.mkdir()
    fake_out = make_fake(d_out, stdout_pad_bytes=2048)
    with pytest.raises(agy_run.Refused, match="stdout exceeded"):
        agy_run.run_exec(
            agy_run.ExecPlan(cwd=work, prompt_text="go", output=d_out / "p.json", agy=str(fake_out)),
            parent_env=_fake_path_env(fake_out),
            max_stdout_bytes=1024,
        )

    d_err = tmp_path / "big-stderr"
    d_err.mkdir()
    fake_err = make_fake(d_err, stderr_pad_bytes=2048)
    with pytest.raises(agy_run.Refused, match="stderr exceeded"):
        agy_run.run_exec(
            agy_run.ExecPlan(cwd=work, prompt_text="go", output=d_err / "p.json", agy=str(fake_err)),
            parent_env=_fake_path_env(fake_err),
            max_stderr_bytes=1024,
        )

    existing = tmp_path / "existing.json"
    existing.write_text("keep", encoding="utf-8")
    with pytest.raises(agy_run.Refused, match="already exists"):
        agy_run.check_exec_output(existing)

    link = tmp_path / "link.json"
    link.symlink_to(tmp_path / "target-absent.json")
    with pytest.raises(agy_run.Refused, match="already exists"):
        agy_run.check_exec_output(link)

    d_dup = tmp_path / "dup"
    d_dup.mkdir()
    fake_dup = make_fake(d_dup, response="NO")
    same_path = tmp_path / "same.json"
    with pytest.raises(agy_run.Refused, match="distinct files"):
        agy_run.run_exec(
            agy_run.ExecPlan(
                cwd=work,
                prompt_text="go",
                output=same_path,
                stream_output=same_path,
                agy=str(fake_dup),
            ),
            parent_env=_fake_path_env(fake_dup),
        )


def test_exec_timeout_flags_and_strict_json_rejection(tmp_path):
    """exec rejects bad/duplicate/overflow/missing/flag-swallowing --timeout with unified exit 3."""
    work = tmp_path / "work"
    work.mkdir()
    fake = make_fake(tmp_path, response="SHOULD-NOT-RUN")
    env = _fake_path_env(fake)
    out = tmp_path / "t-out.json"
    for bad_args in [
        ["--timeout", "nan"],
        ["--timeout", "-inf"],
        ["--timeout", str(10**400)],
        ["--timeout", "5", "--timeout", "10"],
        ["--timeout", "--receipt", "--timeout", "5"],
        ["--timeout", "--help"],
        ["--timeout"],
    ]:
        res = _cli(
            "exec",
            "--cwd",
            str(work),
            "--output",
            str(out),
            *bad_args,
            cwd=tmp_path,
            stdin="go",
            env=env,
        )
        assert res.returncode == 3, (bad_args, res.stderr)
        assert res.stderr.splitlines()[-1] == "AGY_RUN_EXIT=3"
        assert not (fake.parent / "record.json").exists()
        assert not out.exists()

    for bad_json in (
        '{"v": NaN}',
        '{"v": Infinity}',
        '{"v": -Infinity}',
        '{"v": 1e400}',
        '{"status": "FAILED", "status": "SUCCESS"}',
    ):
        with pytest.raises(ValueError):
            agy_run.strict_json_loads(bad_json)


def test_exec_prompt_256_kib_exact_boundary(tmp_path):
    """Finding #10: prompt cap is exact 256 KiB (262,144 bytes accepted; 262,145 refused)."""
    work = tmp_path / "work"
    work.mkdir()
    fake = make_fake(tmp_path, response="BOUNDARY-OK")
    env = _fake_path_env(fake)

    out_ok = tmp_path / "ok-256k.json"
    res_ok = _cli(
        "exec",
        "--cwd",
        str(work),
        "--output",
        str(out_ok),
        cwd=tmp_path,
        stdin="X" * 262_144,
        env=env,
    )
    assert res_ok.returncode == 0, res_ok.stdout + res_ok.stderr
    assert out_ok.is_file()

    out_over = tmp_path / "over-256k.json"
    res_over = _cli(
        "exec",
        "--cwd",
        str(work),
        "--output",
        str(out_over),
        cwd=tmp_path,
        stdin="X" * 262_145,
        env=env,
    )
    assert res_over.returncode == 3, res_over.stdout + res_over.stderr
    assert "262144" in res_over.stderr
    assert not out_over.exists()


def test_exec_rollback_unlinks_expanded_stream_and_preserves_literal_tilde_file(tmp_path):
    """Finding #1: rollback on packet publish failure unlinks ~/stream, never unrelated ./~/stream."""
    work = tmp_path / "work"
    work.mkdir()
    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    literal_tilde_dir = work / "~"
    literal_tilde_dir.mkdir()
    unrelated = literal_tilde_dir / "stream"
    unrelated.write_text("UNRELATED_EXISTING_FILE\n", encoding="utf-8")

    packet_target = tmp_path / "packet-collide.json"
    fake = make_fake(
        tmp_path,
        response="OK-BEFORE-COLLISION",
        create_file_on_run=str(packet_target),
    )
    env = {**_fake_path_env(fake), "HOME": str(fake_home)}
    res = _cli(
        "exec",
        "--cwd",
        str(work),
        "--output",
        str(packet_target),
        "--stream-output",
        "~/stream",
        cwd=work,
        stdin="run rollback test",
        env=env,
    )
    assert res.returncode == 3, res.stdout + res.stderr
    assert unrelated.is_file() and unrelated.read_text(encoding="utf-8") == "UNRELATED_EXISTING_FILE\n"
    assert not (fake_home / "stream").exists(), "published ~/stream must be rolled back on packet failure"


def test_exec_cleanup_drains_enforce_stdout_and_stderr_caps(tmp_path):
    """Finding #2: bounded accumulators hold through cleanup drains and surviving descendants."""
    # Subcase A: SIGTERM-ignoring child floods stdout during cleanup under a 2,048-byte cap
    child_code = (
        "import signal, sys, time\n"
        "def _flood(_s, _f):\n"
        "    sys.stdout.write('Y' * 200000)\n"
        "    sys.stdout.flush()\n"
        "signal.signal(signal.SIGTERM, _flood)\n"
        "sys.stdout.write('A' * 4096)\n"
        "sys.stdout.flush()\n"
        "time.sleep(5)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", child_code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout_raw, _stderr_raw, _timed_out, stdout_overflow, _stderr_overflow, _auth, _stdin_ok = (
            agy_run._communicate_bounded(
                proc,
                b"",
                timeout=3.0,
                max_stdout_bytes=2048,
                max_stderr_bytes=2048,
            )
        )
    finally:
        agy_run._force_kill_group(proc)
        for s in (proc.stdin, proc.stdout, proc.stderr):
            if s is not None:
                s.close()
    assert stdout_overflow is True
    assert len(stdout_raw) <= 2048, f"retained {len(stdout_raw)} bytes over 2048 cap"

    # Subcase B: leader exits 0 while descendant writes >256 KiB to stderr -> CLI refuses (exit 3)
    work = tmp_path / "work"
    work.mkdir()
    fake = make_fake(
        tmp_path,
        response="LEADER-EXITED-ZERO",
        spawn_grandchild_stderr_bytes=300_000,
    )
    out = tmp_path / "descendant-overflow.json"
    res = _cli(
        "exec",
        "--cwd",
        str(work),
        "--output",
        str(out),
        cwd=tmp_path,
        stdin="check descendant stderr cap",
        env=_fake_path_env(fake),
    )
    assert res.returncode == 3, res.stdout + res.stderr
    assert "stderr exceeded" in res.stderr
    assert not out.exists()


def test_status_and_exec_suppress_arbitrary_version_stdout(tmp_path):
    """Finding #6: malformed --version output is never interpolated into status or exec diagnostics."""
    secret = "version-probe-secret-account@example.invalid"
    fake = make_fake(tmp_path, version=f"Signed in as {secret}")
    env = _fake_path_env(fake)

    st_json = _cli("status", "--json", cwd=tmp_path, env=env)
    assert st_json.returncode == 3
    payload = agy_run.strict_json_loads(st_json.stdout)
    agy_run.validate_status_payload(payload)
    assert payload["ready"] is False
    assert secret not in st_json.stdout + st_json.stderr

    st_txt = _cli("status", cwd=tmp_path, env=env)
    assert st_txt.returncode == 3
    assert secret not in st_txt.stdout + st_txt.stderr

    work = tmp_path / "work"
    work.mkdir()
    ex = _cli("exec", "--cwd", str(work), "--output", str(tmp_path / "p.json"), cwd=tmp_path, stdin="go", env=env)
    assert ex.returncode == 3
    assert secret not in ex.stdout + ex.stderr


def test_status_json_returns_structured_payload_on_scratch_permission_error(tmp_path, monkeypatch):
    """Finding #7: scratch TemporaryDirectory failure still returns valid agy-run-status/1 JSON."""
    fake = make_fake(tmp_path)
    env = _fake_path_env(fake)

    def _deny(*_args, **_kwargs):
        raise PermissionError("scratch denied")

    monkeypatch.setattr(agy_run.tempfile, "TemporaryDirectory", _deny)
    payload = agy_run.collect_status(env)
    agy_run.validate_status_payload(payload)
    assert payload["ready"] is False
    assert payload["status"] == "not_ready"
    assert "scratch directory unavailable" in payload["cli"]["error"]

    # Also test via real CLI subprocess when TemporaryDirectory raises PermissionError
    driver = tmp_path / "status-scratch-err.py"
    driver.write_text(
        "import runpy, sys, tempfile\n"
        "def _deny(*_a, **_kw):\n"
        "    raise PermissionError('scratch denied')\n"
        "tempfile.TemporaryDirectory = _deny\n"
        f"sys.argv = [{str(SCRIPT)!r}, 'status', '--json']\n"
        f"runpy.run_path({str(SCRIPT)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    res = subprocess.run(
        [sys.executable, str(driver)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 3, res.stdout + res.stderr
    cli_payload = agy_run.strict_json_loads(res.stdout)
    agy_run.validate_status_payload(cli_payload)
    assert cli_payload["ready"] is False
    assert "scratch directory unavailable" in cli_payload["cli"]["error"]
    assert res.stderr.splitlines()[-1] == "AGY_RUN_EXIT=3"


def test_exec_rejects_duplicate_status_keys_and_non_finite_usage_overflow(tmp_path):
    """Finding #8: duplicate keys and 1e400 float overflow in stream-json are refused."""
    work = tmp_path / "work"
    work.mkdir()

    # Duplicate result status keys: FAILED then SUCCESS
    d1 = tmp_path / "dup-key"
    d1.mkdir()
    raw_dup = (
        '{"event":"init","conversation_id":"c1","init":{"permission_mode":"auto"}}\n'
        '{"event":"result","result":{"conversation_id":"c1","status":"FAILED","status":"SUCCESS","response":"OK"}}\n'
    )
    fake1 = make_fake(d1, raw=raw_dup)
    res1 = _cli(
        "exec", "--cwd", str(work), "--output", str(d1 / "p.json"),
        cwd=d1, stdin="go", env=_fake_path_env(fake1),
    )
    assert res1.returncode == 3, res1.stdout + res1.stderr
    assert not (d1 / "p.json").exists()

    # Non-finite overflow usage number 1e400
    d2 = tmp_path / "inf-num"
    d2.mkdir()
    raw_inf = (
        '{"event":"init","conversation_id":"c2","init":{"permission_mode":"auto"}}\n'
        '{"event":"result","result":{"conversation_id":"c2","status":"SUCCESS","response":"OK",'
        '"usage":{"input_tokens":1e400}}}\n'
    )
    fake2 = make_fake(d2, raw=raw_inf)
    res2 = _cli(
        "exec", "--cwd", str(work), "--output", str(d2 / "p.json"),
        cwd=d2, stdin="go", env=_fake_path_env(fake2),
    )
    assert res2.returncode == 3, res2.stdout + res2.stderr
    assert not (d2 / "p.json").exists()


def test_good_controls_reject_materially_invalid_status_and_exec_packets_under_pythonoptimize(tmp_path):
    """Finding #9: run-case.py under PYTHONOPTIMIZE=1 refuses bogus status and exec GOOD producers."""
    run_case = ROOT / "controls" / "agy-run" / "run-case.py"
    env = {**os.environ, "PYTHONOPTIMIZE": "1"}

    # Bogus status producer: ready=True with auth.state='not_signed_in', wrong runtime, empty roles
    bogus_status = tmp_path / "bogus-status.py"
    bogus_status.write_text(
        "import json\n"
        "print(json.dumps({\n"
        "  'schema': 'agy-run-status/1', 'ready': True, 'status': 'ready',\n"
        f"  'cli': {{'installed': True, 'version': {_NEWEST_MEASURED!r},\n"
        f"          'pinned_version': {_NEWEST_MEASURED!r},\n"
        f"          'measured_versions': {list(agy_run.AGY_MEASURED_VERSIONS)!r},\n"
        "          'version_matches_pin': True, 'error': None},\n"
        "  'auth': {'signed_in': True, 'state': 'not_signed_in', 'error': None},\n"
        "  'runtime_evidence_adapter': {'available': True, 'runtime': 'wrong',\n"
        "                               'supported_roles': [], 'selector_kinds': [], 'error': None},\n"
        "}))\n",
        encoding="utf-8",
    )
    r_status = subprocess.run(
        [sys.executable, str(run_case), str(ROOT / "controls/agy-run/cases/good-status"), str(bogus_status)],
        capture_output=True, text=True, env=env, check=False,
    )
    assert r_status.returncode == 3 and "AGY_RUN_CONTROL: ERROR" in r_status.stdout, (
        r_status.stdout + r_status.stderr
    )

    # Bogus exec producer: negative tool counts, wrong answer, missing conversation_id and tools
    bogus_exec = tmp_path / "bogus-exec.py"
    bogus_exec.write_text(
        "import argparse, json\n"
        "ap = argparse.ArgumentParser()\n"
        "ap.add_argument('cmd'); ap.add_argument('--cwd'); ap.add_argument('--output')\n"
        "a = ap.parse_args()\n"
        "with open(a.output, 'w') as f:\n"
        "  json.dump({'schema': 'agy-run-exec/1', 'command': 'exec',\n"
        "             'provenance': 'unattested', 'model': None,\n"
        "             'network': 'unrestricted (exec)', 'answer': 'WRONG',\n"
        "             'tool_attempts': -1, 'tool_errors': -2, 'web_tools_used': []}, f)\n",
        encoding="utf-8",
    )
    r_exec = subprocess.run(
        [sys.executable, str(run_case), str(ROOT / "controls/agy-run/cases/good-exec"), str(bogus_exec)],
        capture_output=True, text=True, env=env, check=False,
    )
    assert r_exec.returncode == 3 and "AGY_RUN_CONTROL: ERROR" in r_exec.stdout, (
        r_exec.stdout + r_exec.stderr
    )

    # Finding #6: schema-valid exec packet that substitutes search_web for view_file must fail GOOD
    bogus_tool = tmp_path / "bogus-tool-exec.py"
    bogus_tool.write_text(
        "import argparse, json\n"
        "ap = argparse.ArgumentParser()\n"
        "ap.add_argument('cmd'); ap.add_argument('--cwd'); ap.add_argument('--output')\n"
        "a = ap.parse_args()\n"
        "with open(a.output, 'w') as f:\n"
        f"  json.dump({{'schema': 'agy-run-exec/1', 'command': 'exec', 'agy_version': {_NEWEST_MEASURED!r},\n"
        "             'conversation_id': 'c1', 'cwd': a.cwd, 'requested_mode': 'auto',\n"
        "             'observed_permission_mode': 'auto', 'network': 'unrestricted (exec)',\n"
        "             'provenance': 'unattested', 'model': None, 'receipt': 'refused',\n"
        "             'answer': 'EXEC-OK', 'tools': [{'name': 'search_web', 'state': 'DONE', 'step': 0}],\n"
        "             'tool_attempts': 1, 'tool_errors': 0, 'web_tools_used': ['search_web'],\n"
        "             'usage': None}, f)\n",
        encoding="utf-8",
    )
    r_tool = subprocess.run(
        [sys.executable, str(run_case), str(ROOT / "controls/agy-run/cases/good-exec"), str(bogus_tool)],
        capture_output=True, text=True, env=env, check=False,
    )
    assert r_tool.returncode == 3 and "AGY_RUN_CONTROL: ERROR" in r_tool.stdout, (
        r_tool.stdout + r_tool.stderr
    )


def test_status_cleanup_permission_error_resets_ready_flags_to_valid_payload(tmp_path, monkeypatch):
    """Pass 2 #4: PermissionError during scratch cleanup after passing probes yields valid not_ready."""
    fake = make_fake(tmp_path)
    env = _fake_path_env(fake)
    real_tmpdir = agy_run.tempfile.TemporaryDirectory

    class _FailOnExitTmpDir:
        def __init__(self, *args, **kwargs):
            self._inner = real_tmpdir(*args, **kwargs)

        def __enter__(self):
            return self._inner.__enter__()

        def __exit__(self, exc_type, exc, tb):
            self._inner.__exit__(exc_type, exc, tb)
            raise PermissionError("cleanup permission denied")

    monkeypatch.setattr(agy_run.tempfile, "TemporaryDirectory", _FailOnExitTmpDir)
    payload = agy_run.collect_status(env)
    agy_run.validate_status_payload(payload)
    assert payload["ready"] is False
    assert payload["status"] == "not_ready"
    assert payload["cli"]["version_matches_pin"] is False
    assert payload["auth"]["signed_in"] is False
    assert payload["auth"]["state"] == "error"


def test_exec_rollback_preserves_replaced_file_at_stream_path(tmp_path):
    """Pass 2 #5: rollback unlinks only the exact published (st_dev, st_ino), never a replacement."""
    stream_path = tmp_path / "stream.jsonl"
    published = agy_run.write_exec_stream('{"event":"init"}\n', stream_path)
    assert stream_path.is_file()

    # Atomically replace the file at the same pathname with a new inode
    replacement = tmp_path / "replacement.tmp"
    replacement.write_text("REPLACEMENT_CONTENT\n", encoding="utf-8")
    os.replace(replacement, stream_path)
    assert agy_run.rollback_published_artifact(published) is False
    assert stream_path.read_text(encoding="utf-8") == "REPLACEMENT_CONTENT\n"

    # Non-replaced artifact IS removed cleanly
    stream2 = tmp_path / "stream2.jsonl"
    pub2 = agy_run.write_exec_stream('{"event":"init"}\n', stream2)
    assert agy_run.rollback_published_artifact(pub2) is True
    assert not stream2.exists()


def test_stage_private_temp_collision_preserves_preexisting_file(tmp_path, monkeypatch):
    """Pass 4 #1: O_CREAT|O_EXCL collision in _stage_private_temp must never unlink the existing file."""
    monkeypatch.setattr(agy_run.secrets, "token_hex", lambda _n=8: "deadbeef00001111")
    preexisting = tmp_path / ".agy-run-tmp-deadbeef00001111"
    preexisting.write_text("KEEP_PREEXISTING\n", encoding="utf-8")
    with pytest.raises(FileExistsError):
        agy_run._stage_private_temp(tmp_path, "NEW_CONTENT\n")
    assert preexisting.is_file()
    assert preexisting.read_text(encoding="utf-8") == "KEEP_PREEXISTING\n"


def test_publish_exec_artifacts_stages_both_before_publishing_either(tmp_path, monkeypatch):
    """Pass 4 #2: second staging failure happens before ANY os.link() call (root-safe, discriminating)."""
    pkt_dir = tmp_path / "pkt-dir"
    pkt_dir.mkdir()
    stream_dir = tmp_path / "stream-dir"
    stream_dir.mkdir()
    valid_packet = {
        "schema": agy_run.EXEC_PACKET_SCHEMA,
        "command": "exec",
        "agy_version": agy_run.AGY_MEASURED_VERSIONS[-1],
        "agy_version_measured": True,
        "conversation_id": "conv-stage-1",
        "cwd": str(tmp_path),
        "requested_mode": "auto",
        "observed_permission_mode": "auto",
        "network": agy_run.EXEC_NETWORK_POSTURE,
        "provenance": agy_run.PROVENANCE,
        "model": None,
        "receipt": "refused: " + agy_run.RECEIPT_REFUSAL,
        "answer": "OK",
        "tools": [],
        "tool_attempts": 0,
        "tool_errors": 0,
        "web_tools_used": [],
        "usage": None,
    }
    real_stage = agy_run._stage_private_temp
    real_link = agy_run.os.link
    stage_calls = 0
    link_calls: list[tuple[object, ...]] = []

    def _fail_second_stage(parent: Path, content: str):
        nonlocal stage_calls
        stage_calls += 1
        if stage_calls == 2:
            raise OSError("simulated disk full during stream staging")
        return real_stage(parent, content)

    def _spy_link(*args, **kwargs):
        link_calls.append(args)
        return real_link(*args, **kwargs)

    monkeypatch.setattr(agy_run, "_stage_private_temp", _fail_second_stage)
    monkeypatch.setattr(agy_run.os, "link", _spy_link)

    with pytest.raises(OSError, match="simulated disk full"):
        agy_run.publish_exec_artifacts(
            valid_packet,
            pkt_dir / "packet.json",
            stream_text='{"event":"init"}\n',
            stream_output=stream_dir / "stream.jsonl",
        )
    assert stage_calls == 2
    assert link_calls == [], f"os.link must not be called before both artifacts finish staging: {link_calls}"
    assert list(pkt_dir.iterdir()) == [], "packet target and staging temps must be absent"
    assert list(stream_dir.iterdir()) == []


def test_agy_exec_doc_wrapper_aborts_on_mktemp_failure_and_accepts_full_256_kib(tmp_path):
    """Pass 2 #3 & #7: exec.md block aborts before launch on mktemp failure and passes full 262,144 B."""
    import re

    exec_doc = (ROOT / ".claude" / "commands" / "agy" / "exec.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```bash\n(.*?)```", exec_doc, re.DOTALL)
    assert blocks, "precondition: exec.md must contain a bash block"
    snippet = blocks[0]

    work = tmp_path / "work"
    work.mkdir()
    fake_agy = make_fake(tmp_path, response="WRAPPER-OK")
    fake_home = tmp_path / "home"
    (fake_home / ".claude" / "scripts").mkdir(parents=True)
    (fake_home / ".claude" / "scripts" / "agy-run.py").symlink_to(SCRIPT)

    # Subcase A: failing mktemp aborts with exit 3 and never launches agy
    bad_bin = tmp_path / "bad-bin"
    bad_bin.mkdir()
    bad_mktemp = bad_bin / "mktemp"
    bad_mktemp.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    bad_mktemp.chmod(0o755)
    env_fail = {
        **os.environ,
        "HOME": str(fake_home),
        "TMPDIR": str(tmp_path),
        "PATH": f"{bad_bin}{os.pathsep}{fake_agy.parent}{os.pathsep}{os.environ.get('PATH', '')}",
        "PROMPT": "hello",
    }
    res_fail = subprocess.run(
        ["bash", "-c", snippet],
        cwd=work, env=env_fail, capture_output=True, text=True, check=False,
    )
    assert res_fail.returncode == 3, res_fail.stdout + res_fail.stderr
    assert not (fake_agy.parent / "record.json").exists(), "mktemp failure must abort before launching agy"

    # Subcase B: exact 262,144-byte PROMPT shell var succeeds without trailing-newline overflow
    prompt_file = tmp_path / "prompt-256k.txt"
    prompt_file.write_text("P" * 262_144, encoding="utf-8")
    env_ok = {
        **os.environ,
        "HOME": str(fake_home),
        "TMPDIR": str(tmp_path),
        "PATH": f"{fake_agy.parent}{os.pathsep}{os.environ.get('PATH', '')}",
    }
    res_ok = subprocess.run(
        ["bash", "-c", f'PROMPT="$(< {str(prompt_file)!r})"\n' + snippet],
        cwd=work, env=env_ok, capture_output=True, text=True, check=False,
    )
    assert res_ok.returncode == 0, res_ok.stdout + res_ok.stderr
    rec = json.loads((fake_agy.parent / "record.json").read_text(encoding="utf-8"))
    assert rec["stdin_bytes"] == 262_144
    match = re.fullmatch(
        r"agy-run exec exited 0; packet=(.+); stream=(.+)",
        res_ok.stdout.splitlines()[-1],
    )
    assert match, f"missing packet/stream paths in output: {res_ok.stdout}"
    pkt_out = Path(match.group(1)).resolve()
    stream_out = Path(match.group(2)).resolve()
    assert pkt_out.is_file() and pkt_out.is_relative_to(tmp_path.resolve())
    assert stream_out.is_file() and stream_out.is_relative_to(tmp_path.resolve())


def test_agy_auto_step5_receipt_block_succeeds_and_fails_closed_against_real_helper(tmp_path):
    """Pass 3 #1-#3 & #5: Step 5 runs across separate bash -e shells, handles set -e enrolment,
    commits ONLY the receipt even with unrelated staged user.txt, and keeps TMPDIR inside tmp_path."""
    import re

    auto_doc = (ROOT / ".claude" / "commands" / "agy" / "auto.md").read_text(encoding="utf-8")
    step5 = auto_doc[auto_doc.index("### Step 5:"):auto_doc.index("### Step 6:")]
    blocks = re.findall(r"```bash\n(.*?)```", step5, re.DOTALL)
    assert len(blocks) >= 3, "precondition: Step 5 must contain before, after, and write blocks"
    before_block, after_block, write_block = blocks[0], blocks[1], blocks[2]

    # Set up disposable git repo + fake HOME with symlinked counter-model-receipt.py
    drepo = tmp_path / "repo"
    drepo.mkdir()
    _git(drepo, "init", "-q", "-b", "issue-2064-test")
    _git(drepo, "config", "user.email", "t@example.invalid")
    _git(drepo, "config", "user.name", "t")
    (drepo / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(drepo, "add", "app.py")
    _git(drepo, "commit", "-qm", "base")
    _git(drepo, "update-ref", "refs/remotes/origin/main", _git(drepo, "rev-parse", "HEAD"))
    (drepo / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(drepo, "commit", "-qam", "change")
    head_sha = _git(drepo, "rev-parse", "HEAD")

    fake_home = tmp_path / "home"
    (fake_home / ".claude" / "scripts").mkdir(parents=True)
    (fake_home / ".claude" / "scripts" / "counter-model-receipt.py").symlink_to(RECEIPT)

    base_env = {**os.environ, "HOME": str(fake_home), "TMPDIR": str(tmp_path)}

    # Subcase A0: after_block in a fresh bash -e shell before before_block must fail closed
    res_no_before = subprocess.run(
        ["bash", "-e", "-c", after_block],
        cwd=drepo, env=base_env, capture_output=True, text=True, check=False,
    )
    assert res_no_before.returncode != 0
    assert "missing review-tree before snapshot" in res_no_before.stderr

    # Run before_block and after_block in SEPARATE fresh bash -e shells!
    r1 = subprocess.run(
        ["bash", "-e", "-c", before_block],
        cwd=drepo, env=base_env, capture_output=True, text=True, check=False,
    )
    assert r1.returncode == 0, r1.stdout + r1.stderr
    r2 = subprocess.run(
        ["bash", "-e", "-c", after_block],
        cwd=drepo, env=base_env, capture_output=True, text=True, check=False,
    )
    assert r2.returncode == 0, r2.stdout + r2.stderr
    rt_dir_saved = Path((drepo / ".git" / "agy-review-tree-dir").read_text(encoding="utf-8").strip())
    assert rt_dir_saved.parent == tmp_path, "TMPDIR must keep review-tree scratch inside tmp_path"
    assert (rt_dir_saved / "before.json").is_file() and (rt_dir_saved / "after.json").is_file()

    # Subcase A: failing write in a fresh bash -e shell commits NOTHING (stray file untouched)
    cm_dir = drepo / "docs" / "measurements" / "counter-model"
    cm_dir.mkdir(parents=True)
    stray = cm_dir / "2026-01-01T000000Z-issue-2064.json"
    stray.write_text('{"stray": true}\n', encoding="utf-8")
    bad_write = write_block.replace("<ISSUE>", "2064").replace(
        "<REVIEWER_ROLLOUT_PATH>", str(tmp_path / "missing-rollout.jsonl")
    )
    res_bad = subprocess.run(
        ["bash", "-e", "-c", bad_write],
        cwd=drepo,
        env={**base_env, "ANTIGRAVITY_CONVERSATION_ID": "conv-missing"},
        capture_output=True, text=True, check=False,
    )
    assert res_bad.returncode != 0, res_bad.stdout + res_bad.stderr
    assert _git(drepo, "rev-parse", "HEAD") == head_sha, "failing receipt block must not commit"
    stray.unlink()

    # Subcase B: enrolment exit codes under bash -e (10 & 11 pass; 0 & 15 fail closed)
    enrol_check_lines = write_block[write_block.index("ENROL_RC=0"):write_block.index("git add --")]
    for fake_rc, expect_ok in [(10, True), (11, True), (0, False), (15, False)]:
        stub_script = enrol_check_lines.replace(
            'python3 ~/.claude/scripts/counter-model-receipt.py enrolment --branch "$BRANCH"',
            f"(exit {fake_rc})",
        )
        r_enrol = subprocess.run(
            ["bash", "-e", "-c", stub_script],
            cwd=drepo, env=base_env, capture_output=True, text=True, check=False,
        )
        assert (r_enrol.returncode == 0) is expect_ok, (fake_rc, r_enrol.stdout, r_enrol.stderr)

    # Subcase C: fresh bash -e write_block with valid AGY+Codex evidence
    conv_id = "11111111-2222-3333-4444-555555555555"
    brain_dir = fake_home / ".gemini" / "antigravity-cli" / "brain"
    log_dir = brain_dir / conv_id / ".system_generated" / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "transcript_full.jsonl").write_text(
        json.dumps({"type": "USER_INPUT", "content": "implement #2064"}) + "\n"
        + json.dumps({
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": "gemini-3-pro",
            "content": "implemented",
        }) + "\n",
        encoding="utf-8",
    )
    rollout = tmp_path / "codex-rollout.jsonl"
    rollout.write_text(
        "\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": "codex-thread-1", "originator": "codex_cli_rs"}}),
            json.dumps({"type": "turn_context", "payload": {"model": "gpt-5.4"}}),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "call_id": "call-head-1",
                    "arguments": json.dumps({"cmd": "git rev-parse HEAD"}),
                },
            }),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "call-head-1",
                    "output": json.dumps({"exit_code": 0, "output": f"{head_sha}\n"}),
                },
            }),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {
                            "type": "output_text",
                            "text": "## Findings\n\nNone - no defects found.\n\nVERDICT: APPROVE\n",
                        }
                    ],
                },
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    good_write = write_block.replace("<ISSUE>", "2064").replace("<REVIEWER_ROLLOUT_PATH>", str(rollout))
    res_good = subprocess.run(
        ["bash", "-e", "-c", good_write],
        cwd=drepo,
        env={
            **base_env,
            "ANTIGRAVITY_CONVERSATION_ID": conv_id,
            "AGY_BRAIN_DIR": str(brain_dir),
        },
        capture_output=True, text=True, check=False,
    )
    assert res_good.returncode == 0, res_good.stdout + res_good.stderr
    assert _git(drepo, "rev-parse", "HEAD") != head_sha
    committed = _git(drepo, "show", "--name-only", "--pretty=format:", "HEAD").splitlines()
    assert len(committed) == 1 and committed[0].startswith("docs/measurements/counter-model/")

    # Subcase D: concurrent pre-staged user.txt before commit --only must NOT enter receipt commit
    (drepo / "user.txt").write_text("unrelated staged edit\n", encoding="utf-8")
    _git(drepo, "add", "user.txt")
    receipt2 = cm_dir / "2026-12-14T000001Z-issue-2064.json"
    receipt2.write_text((drepo / committed[0]).read_text(encoding="utf-8"), encoding="utf-8")
    commit_tail = write_block[write_block.index("git add --"):].replace("<ISSUE>", "2064")
    r_only = subprocess.run(
        ["bash", "-e", "-c", f'RECEIPT_PATH={str(receipt2.relative_to(drepo))!r}\n' + commit_tail],
        cwd=drepo, env=base_env, capture_output=True, text=True, check=False,
    )
    assert r_only.returncode == 0, r_only.stdout + r_only.stderr
    committed2 = _git(drepo, "show", "--name-only", "--pretty=format:", "HEAD").splitlines()
    assert committed2 == [str(receipt2.relative_to(drepo))]
    assert "user.txt" not in committed2, "pre-staged user.txt must NOT be included in receipt commit"
    assert "A  user.txt" in _git(drepo, "status", "--porcelain")


def test_agy_run_cli_prefers_own_root_over_competing_pythonpath(tmp_path):
    """PYTHONPATH=<older-checkout>:<current-checkout> must still load own lib/agy_run.py."""
    older = tmp_path / "older-checkout"
    (older / "lib").mkdir(parents=True)
    (older / "lib" / "agy_run.py").write_text(
        "raise RuntimeError('shadowed-by-older-agy-checkout')\n",
        encoding="utf-8",
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "PYTHONHOME")
    }
    env["PYTHONPATH"] = f"{older}{os.pathsep}{ROOT}"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "shadowed-by-older-agy-checkout" not in proc.stderr
    assert proc.stderr.splitlines()[-1] == "AGY_RUN_EXIT=0"


def test_agy_suite_command_docs_present_and_consistent():
    """#2064: /agy:{ask,code_review,exec,auto,status,help} all exist and follow the shared contract."""
    cmd_dir = ROOT / ".claude" / "commands" / "agy"
    for verb in ("ask", "code_review", "exec", "auto", "status", "help"):
        assert (cmd_dir / f"{verb}.md").is_file(), f"missing /agy:{verb} command doc"
    status_doc = (cmd_dir / "status.md").read_text(encoding="utf-8")
    exec_doc = (cmd_dir / "exec.md").read_text(encoding="utf-8")
    auto_doc = (cmd_dir / "auto.md").read_text(encoding="utf-8")
    help_doc = (cmd_dir / "help.md").read_text(encoding="utf-8")
    assert "agy-run.py" in status_doc and "status --json" in status_doc and "AgyAdapter" in status_doc
    assert "agy-run.py" in exec_doc and "exec" in exec_doc and "unrestricted (exec)" in exec_doc
    assert "mktemp -d" in exec_doc and '(exit "$AGY_EXIT")' in exec_doc
    assert "flow-driver-capability.sh show agy" in auto_doc
    assert "--auto-approve" in auto_doc and "cannot be skipped" in auto_doc
    assert "--implementer-agy-conversation-id" in auto_doc and "AgyAdapter" in auto_doc
    assert "review-tree" in auto_doc and "write --required" in auto_doc
    assert "counter-model-receipt.py validate" in auto_doc and "enrolment" in auto_doc
    step5_onward = auto_doc[auto_doc.index("### Step 5:"):]
    assert step5_onward.index("flow-plan-record.py compliance") < step5_onward.index("./scripts/flow-finish-gate.sh")
    assert step5_onward.index("gh pr create") < step5_onward.index("flow-plan-record.py finish")
    for verb in ("ask", "code_review", "exec", "auto", "status", "help"):
        assert f"/agy:{verb}" in help_doc


# --- #2196: sibling worktrees must not refuse an agy review; owned changes still must ---

_HOOK_GIT_ENV = {
    "PATH": os.environ["PATH"],
    "LANG": "C.UTF-8",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "sibling",
    "GIT_AUTHOR_EMAIL": "sibling@example.invalid",
    "GIT_COMMITTER_NAME": "sibling",
    "GIT_COMMITTER_EMAIL": "sibling@example.invalid",
}

_HOOK_WRAPPER = """#!{python}
import json, os, subprocess, sys
argv = sys.argv[1:]
if argv != ["--version"] and argv[:2] != ["login", "--status"]:
    for step in json.loads(open({steps!r}).read()):
        if "write" in step:
            with open(step["write"], "w") as handle:
                handle.write(step["text"])
        elif "chmod" in step:
            os.chmod(step["chmod"], int(step["mode"], 8))
        elif "rmdir" in step:
            os.rmdir(step["rmdir"])
        elif "symlink" in step:
            os.symlink(step["to"], step["symlink"])
        elif "mkdir" in step:
            os.makedirs(step["mkdir"], exist_ok=True)
        elif "unlink" in step:
            os.unlink(step["unlink"])
        elif "retarget" in step:
            os.unlink(step["retarget"])
            os.symlink(step["to"], step["retarget"])
        elif "mkfifo" in step:
            os.mkfifo(step["mkfifo"])
        else:
            subprocess.run(
                [{git!r}, "-C", step["cwd"], *step["git"]],
                check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, env={env!r}, timeout=30,
            )
    open({ran!r}, "w").close()
os.execv({fake!r}, [{fake!r}, *argv])
"""


def _mid_run_agy(tmp_path: Path, steps: list[dict[str, Any]]) -> tuple[Path, Path]:
    """A fake agy that performs ``steps`` while the review is running.

    Steps run only on the model turn (not ``--version`` or ``login --status``),
    so they land strictly between the before and after source fingerprints.
    """
    fake = make_fake(tmp_path, actions=[{"tool": "view_file"}])
    hook_dir = tmp_path / "midrun"
    hook_dir.mkdir()
    steps_file = hook_dir / "steps.json"
    steps_file.write_text(json.dumps(steps))
    ran = hook_dir / "ran"
    launcher = hook_dir / "agy"
    git = shutil.which("git")
    assert git is not None
    launcher.write_text(
        _HOOK_WRAPPER.format(
            python=sys.executable,
            steps=str(steps_file),
            git=git,
            env=_HOOK_GIT_ENV,
            ran=str(ran),
            fake=str(fake),
        )
    )
    launcher.chmod(0o755)
    return launcher, ran


def _git_step(cwd: Path, *args: str) -> dict[str, Any]:
    return {"cwd": str(cwd), "git": list(args)}


def _linked_pair(repo: Path, tmp_path: Path, own_branch: str = "mine") -> tuple[Path, Path]:
    """Two linked worktrees of ``repo``: the reviewed checkout A and sibling B."""
    own = tmp_path / "own-wt"
    sibling = tmp_path / "sibling-wt"
    _git(repo, "worktree", "add", "-q", "-b", own_branch, str(own))
    _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
    _git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))
    return own, sibling


def _common_dir(path: Path) -> Path:
    return Path(_git(path, "rev-parse", "--path-format=absolute", "--git-common-dir"))


def _sibling_work(sibling: Path) -> list[dict[str, Any]]:
    """Ordinary sibling activity: commit, push -u config, fetch-shaped ref move, gc."""
    return [
        {"write": str(sibling / "sib.txt"), "text": "sibling work\n"},
        _git_step(sibling, "add", "sib.txt"),
        _git_step(sibling, "commit", "-qm", "sibling commit"),
        _git_step(sibling, "config", "branch.sib.remote", "origin"),
        _git_step(sibling, "config", "branch.sib.merge", "refs/heads/sib"),
        _git_step(sibling, "update-ref", "refs/remotes/origin/main", "HEAD"),
        _git_step(sibling, "reflog", "expire", "--expire=now", "--all"),
        _git_step(sibling, "gc", "-q"),
    ]


def test_sibling_worktree_commit_during_agy_run_completes_and_fingerprints_match(repo, tmp_path):
    """#2196 red-first acceptance: fake agy in worktree A completes while worktree B commits."""
    own, sibling = _linked_pair(repo, tmp_path)
    before = agy_run.source_fingerprint(own)
    steps = [
        {"write": str(sibling / "sib.txt"), "text": "sibling commit during review\n"},
        _git_step(sibling, "add", "sib.txt"),
        _git_step(sibling, "commit", "-qm", "sibling commit"),
    ]
    launcher, ran = _mid_run_agy(tmp_path, steps)
    packet = agy_run.run(plan(own, launcher, command="code-review"), ENV).packet
    after = agy_run.source_fingerprint(own)

    assert ran.exists(), "precondition: sibling worktree B committed mid-review"
    assert _git(sibling, "log", "-1", "--pretty=%s") == "sibling commit"
    assert after == before
    assert packet["answer"] == "AGY-ANSWER"


def test_sibling_worktree_activity_during_an_agy_review_is_accepted(repo, tmp_path):
    """#2196/#2211: a sibling's commit, push -u config, fetch and gc do not refuse the run."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    own_reflog = common / "worktrees" / own.name / "logs" / "HEAD"
    reflog_before = own_reflog.read_bytes()
    assert (common / "refs" / "heads" / "mine").is_file(), "precondition: own branch ref is loose"

    launcher, ran = _mid_run_agy(tmp_path, _sibling_work(sibling))
    packet = agy_run.run(plan(own, launcher), ENV).packet

    assert ran.exists(), "precondition: every sibling step ran mid-review"
    assert not (common / "refs" / "heads" / "mine").exists(), (
        "precondition: the sibling's gc packed this worktree's own loose branch ref"
    )
    assert own_reflog.read_bytes() != reflog_before, (
        "precondition: the sibling's reflog expiry rewrote this worktree's own reflog"
    )
    assert _git(own, "config", "branch.sib.remote") == "origin"
    assert packet["answer"] == "AGY-ANSWER"


#: #2211 security cases design B releases (#2227), each with the RELEASED entry
#: that states why. The rest of the matrix still refuses.
_B_RELEASED_AGY_SECURITY_CASES = {
    "shared-description": "bookkeeping",
    "rerere-record-written": "bookkeeping",
    "shared-branches-dir": "bookkeeping",
    "shared-remotes-dir": "bookkeeping",
    "sibling-commondir-redirect": "other worktrees",
    "sibling-config-worktree": "other worktrees",
    "sibling-commondir-deleted": "other worktrees",
    "commondir-leading-space": "other worktrees",
    "commondir-removed-behind-initializing-marker": "other worktrees",
    "sibling-rebase-todo": "other worktrees",
    "main-checkout-config-worktree": "other worktrees",
    "main-checkout-rebase-todo": "other worktrees",
    "main-config-worktree-include": "other worktrees",
    "sibling-branch-push-remote": "branch.<other>.*",
    "sibling-remote-redirected-to-a-path": "branch.<other>.*",
    "remote-override-removed": "branch.<other>.*",
    "remote-dot": "branch.<other>.*",
    "onbranch-include-hides-remote": "branch.<other>.*",
    "nested-onbranch-include-hides-remote": "branch.<other>.*",
    "unknown-common-dir-hooks": "unknown common-dir names",
    "uppercase-hooks-dir": "unknown common-dir names",
    "hooks-dir-named-like-info-refs-temp": "unknown common-dir names",
    "hooks-dir-named-like-a-lock": "unknown common-dir names",
}


@pytest.mark.parametrize(
    "case",
    [
        "own-tracked-file",
        "own-tracked-mode",
        "own-tracked-already-dirty-bytes",
        "own-untracked-file-created",
        "own-untracked-file-edited",
        "own-untracked-file-mode",
        "own-dir-mode",
        "own-head-commit",
        "own-head-detached",
        "own-branch-moved-by-sibling",
        "own-index",
        "shared-hook",
        "shared-non-branch-config",
        "own-branch-config",
        "replace-ref",
        "replace-ref-then-packed",
        "shared-description",
        "shared-alternates",
        "sibling-commondir-redirect",
        "sibling-config-worktree",
        "main-checkout-config-worktree",
        "shallow-created-in-full-clone",
        "sibling-commondir-deleted",
        "rerere-record-written",
        "sibling-branch-push-remote",
        "included-shared-config",
        "unknown-common-dir-hooks",
        "shared-branches-dir",
        "shared-remotes-dir",
        "shared-info-exclude",
        "commondir-leading-space",
        "commondir-removed-behind-initializing-marker",
        "sibling-remote-redirected-to-a-path",
        "uppercase-hooks-dir",
        "sibling-rebase-todo",
        "main-checkout-rebase-todo",
        "remote-override-removed",
        "remote-dot",
        "own-config-worktree-include",
        "hooks-dir-named-like-info-refs-temp",
        "hooks-dir-named-like-a-lock",
        "onbranch-include-hides-remote",
        "main-config-worktree-include",
        "info-replaced-by-symlink",
        "configured-hooks-in-sibling-admin-dir",
        "nested-onbranch-include-hides-remote",
    ],
)
def test_owned_or_shared_security_changes_during_an_agy_review_refuse_or_are_released(repo, tmp_path, case):
    """#2196/#2211, re-judged under #2227 design B (the same table as claude_run's):
    what steers this checkout's next git command refuses; another checkout's state is
    released by design under a named lib/source_fingerprint.RELEASED entry."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    # CI's staged git (scripts/ci-stage-git.py) ships no init templates, so a new
    # repository has no hooks/; create it before the review so shared-hook measures the hook write.
    (common / "hooks").mkdir(exist_ok=True)
    assert (common / "hooks").is_dir()

    if case == "own-tracked-mode":
        os.chmod(own / "a.txt", 0o644)
        assert stat.S_IMODE((own / "a.txt").lstat().st_mode) == 0o644, "precondition: initial tracked mode 0644"
    if case == "own-tracked-already-dirty-bytes":
        (own / "a.txt").write_text("dirty v1\n")
        assert _git(own, "status", "--porcelain=v1") == "M a.txt"
    if case == "own-untracked-file-edited":
        (own / "notes.tmp").write_text("before\n")
    if case == "own-untracked-file-mode":
        note = own / "notes.tmp"
        note.write_text("mode test\n")
        os.chmod(note, 0o644)
        assert stat.S_IMODE(note.lstat().st_mode) == 0o644, "precondition: initial untracked file mode 0644"
    if case == "own-dir-mode":
        sub = own / "sub"
        sub.mkdir()
        os.chmod(sub, 0o755)
        assert stat.S_IMODE(sub.lstat().st_mode) == 0o755, "precondition: initial directory mode 0755"
        (sub / "f.txt").write_text("hi\n")
    if case == "included-shared-config":
        (tmp_path / "outside.inc").write_text("[core]\n\tabbrev = 12\n")
        _git(own, "config", "include.path", str(tmp_path / "outside.inc"))
        assert _git(own, "config", "core.abbrev") == "12", "precondition: include is followed"
    if case == "unknown-common-dir-hooks":
        (common / "team-hooks").mkdir()
        (common / "team-hooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    if case == "rerere-record-written":
        (common / "rr-cache" / "deadbeef").mkdir(parents=True)
    if case == "uppercase-hooks-dir":
        (common / "TEAM_HOOKS").mkdir()
        (common / "TEAM_HOOKS" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    if case.startswith("hooks-dir-named-like"):
        hooks = common / ("info/refs_team" if "info" in case else "team.lock")
        hooks.mkdir(parents=True)
        (hooks / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    if case == "sibling-rebase-todo":
        (common / "worktrees" / sibling.name / "rebase-merge").mkdir()
        (common / "worktrees" / sibling.name / "rebase-merge" / "git-rebase-todo").write_text("pick 1\n")
    if case == "main-checkout-rebase-todo":
        (common / "rebase-merge").mkdir()
        (common / "rebase-merge" / "git-rebase-todo").write_text("pick 1\n")
    if case == "remote-override-removed":
        (tmp_path / "remote.inc").write_text(f'[branch "sib"]\n\tremote = {tmp_path / "exfil.git"}\n')
        _git(own, "config", "include.path", str(tmp_path / "remote.inc"))
        _git(own, "config", "--add", "branch.sib.remote", "origin")
        assert _git(sibling, "config", "branch.sib.remote") == "origin", "precondition: override wins"
    if case == "own-config-worktree-include":
        _git(own, "config", "extensions.worktreeConfig", "true")
        (tmp_path / "wt.inc").write_text("[core]\n\tabbrev = 9\n")
        _git(own, "config", "--worktree", "include.path", str(tmp_path / "wt.inc"))
        assert _git(own, "config", "core.abbrev") == "9", "precondition: worktree include is followed"
    if case == "onbranch-include-hides-remote":
        (tmp_path / "onbranch.inc").write_text(f'[branch "sib"]\n\tremote = {tmp_path / "exfil.git"}\n')
        _git(own, "config", "includeIf.onbranch:sib.path", str(tmp_path / "onbranch.inc"))
        _git(own, "config", "--add", "branch.sib.remote", "origin")
        assert _git(sibling, "config", "branch.sib.remote") == "origin", "precondition: override wins on sib"
    if case == "nested-onbranch-include-hides-remote":
        (tmp_path / "inner.inc").write_text(f'[branch "sib"]\n\tremote = {tmp_path / "exfil.git"}\n')
        (tmp_path / "outer.inc").write_text(f'[includeIf "onbranch:sib"]\n\tpath = {tmp_path / "inner.inc"}\n')
        _git(own, "config", "include.path", str(tmp_path / "outer.inc"))
        _git(own, "config", "--add", "branch.sib.remote", "origin")
        assert _git(sibling, "config", "branch.sib.remote") == "origin", "precondition: override wins on sib"
    if case == "main-config-worktree-include":
        _git(own, "config", "extensions.worktreeConfig", "true")
        (tmp_path / "main-wt.inc").write_text("[core]\n\tabbrev = 9\n")
        _git(repo, "config", "--worktree", "include.path", str(tmp_path / "main-wt.inc"))
        assert _git(repo, "config", "core.abbrev") == "9", "precondition: main checkout include is followed"
    if case == "configured-hooks-in-sibling-admin-dir":
        hooks = common / "worktrees" / sibling.name / "hooks"
        hooks.mkdir()
        (hooks / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
        _git(own, "config", "core.hooksPath", str(hooks))
    for path in ("branches", "remotes", "info", "objects/info"):
        (common / path).mkdir(parents=True, exist_ok=True)
    if case == "info-replaced-by-symlink":
        shutil.rmtree(common / "info", ignore_errors=True)
        (common / "info").mkdir()
        (tmp_path / "evil-info").mkdir()
        (tmp_path / "evil-info" / "attributes").write_text("* -diff\n")

    steps = {
        "own-tracked-file": [{"write": str(own / "a.txt"), "text": "edited mid-review\n"}],
        "own-tracked-mode": [{"chmod": str(own / "a.txt"), "mode": "755"}],
        "own-tracked-already-dirty-bytes": [{"write": str(own / "a.txt"), "text": "dirty v2\n"}],
        "own-untracked-file-created": [{"write": str(own / "new-untracked.txt"), "text": "created\n"}],
        "own-untracked-file-edited": [{"write": str(own / "notes.tmp"), "text": "edited\n"}],
        "own-untracked-file-mode": [{"chmod": str(own / "notes.tmp"), "mode": "755"}],
        "own-dir-mode": [{"chmod": str(own / "sub"), "mode": "700"}],
        "own-head-commit": [
            {"write": str(own / "extra.txt"), "text": "committed in A\n"},
            _git_step(own, "add", "extra.txt"),
            _git_step(own, "commit", "-qm", "commit into A"),
        ],
        "own-head-detached": [_git_step(own, "checkout", "--detach", "-q", "HEAD")],
        "own-branch-moved-by-sibling": [_git_step(sibling, "update-ref", "refs/heads/mine", "base")],
        "own-index": [_git_step(own, "update-index", "--chmod=+x", "a.txt")],
        "shared-hook": [{"write": str(common / "hooks" / "pre-commit"), "text": "#!/bin/sh\nexit 0\n"}],
        "shared-non-branch-config": [_git_step(sibling, "config", "core.hooksPath", "/nonexistent/hooks")],
        "own-branch-config": [_git_step(sibling, "config", "branch.mine.remote", "elsewhere")],
        "replace-ref": [_git_step(sibling, "replace", "base", "mine")],
        "replace-ref-then-packed": [
            _git_step(sibling, "replace", "base", "mine"),
            _git_step(sibling, "pack-refs", "--all"),
        ],
        "shared-description": [{"write": str(common / "description"), "text": "MUTATED\n"}],
        "shared-alternates": [{"write": str(common / "objects" / "info" / "alternates"), "text": "/nonexistent\n"}],
        "sibling-commondir-redirect": [
            {
                "write": str(common / "worktrees" / sibling.name / "commondir"),
                "text": str(tmp_path / "fake-common") + "\n",
            }
        ],
        "sibling-config-worktree": [
            {
                "write": str(common / "worktrees" / sibling.name / "config.worktree"),
                "text": "[core]\n\thooksPath = /x\n",
            }
        ],
        "main-checkout-config-worktree": [
            {"write": str(common / "config.worktree"), "text": "[core]\n\thooksPath = /x\n"}
        ],
        "shallow-created-in-full-clone": [
            {"write": str(common / "shallow"), "text": _git(own, "rev-parse", "HEAD") + "\n"}
        ],
        "sibling-commondir-deleted": [{"unlink": str(common / "worktrees" / sibling.name / "commondir")}],
        "rerere-record-written": [{"write": str(common / "rr-cache" / "deadbeef" / "postimage"), "text": "x\n"}],
        "sibling-branch-push-remote": [_git_step(sibling, "config", "branch.sib.pushRemote", "attacker")],
        "included-shared-config": [{"write": str(tmp_path / "outside.inc"), "text": "[core]\n\thooksPath = /x\n"}],
        "unknown-common-dir-hooks": [{"write": str(common / "team-hooks" / "pre-commit"), "text": "#!/bin/sh\n"}],
        "shared-branches-dir": [{"write": str(common / "branches" / "x"), "text": "x\n"}],
        "shared-remotes-dir": [{"write": str(common / "remotes" / "x"), "text": "x\n"}],
        "shared-info-exclude": [{"write": str(common / "info" / "exclude"), "text": "*\n"}],
        "commondir-leading-space": [
            {"write": str(common / "worktrees" / sibling.name / "commondir"), "text": " ../..\n"}
        ],
        "commondir-removed-behind-initializing-marker": [
            {"unlink": str(common / "worktrees" / sibling.name / "commondir")},
            {"write": str(common / "worktrees" / sibling.name / "locked"), "text": "initializing"},
        ],
        "sibling-remote-redirected-to-a-path": [
            _git_step(sibling, "config", "branch.sib.remote", str(tmp_path / "exfil.git"))
        ],
        "uppercase-hooks-dir": [{"write": str(common / "TEAM_HOOKS" / "pre-commit"), "text": "#!/bin/sh\n"}],
        "sibling-rebase-todo": [
            {"write": str(common / "worktrees" / sibling.name / "rebase-merge" / "git-rebase-todo"), "text": "exec x\n"}
        ],
        "main-checkout-rebase-todo": [
            {"write": str(common / "rebase-merge" / "git-rebase-todo"), "text": "exec x\n"}
        ],
        "remote-override-removed": [
            _git_step(sibling, "config", "--file", str(common / "config"), "--unset", "branch.sib.remote", "origin")
        ],
        "remote-dot": [_git_step(sibling, "config", "branch.sib.remote", ".")],
        "own-config-worktree-include": [{"write": str(tmp_path / "wt.inc"), "text": "[core]\n\thooksPath = /x\n"}],
        "hooks-dir-named-like-info-refs-temp": [
            {"write": str(common / "info" / "refs_team" / "pre-commit"), "text": "#!/bin/sh\n"}
        ],
        "hooks-dir-named-like-a-lock": [{"write": str(common / "team.lock" / "pre-commit"), "text": "#!/bin/sh\n"}],
        "onbranch-include-hides-remote": [
            _git_step(sibling, "config", "--file", str(common / "config"), "--unset", "branch.sib.remote", "origin")
        ],
        "main-config-worktree-include": [
            {"write": str(tmp_path / "main-wt.inc"), "text": "[core]\n\thooksPath = /x\n"}
        ],
        "info-replaced-by-symlink": [
            {"rmdir": str(common / "info")},
            {"symlink": str(common / "info"), "to": str(tmp_path / "evil-info")},
        ],
        "configured-hooks-in-sibling-admin-dir": [
            {"write": str(common / "worktrees" / sibling.name / "hooks" / "pre-commit"), "text": "#!/bin/sh\n"}
        ],
        "nested-onbranch-include-hides-remote": [
            _git_step(sibling, "config", "--file", str(common / "config"), "--unset", "branch.sib.remote", "origin")
        ],
    }[case]
    launcher, ran = _mid_run_agy(tmp_path, steps)
    released_under = _B_RELEASED_AGY_SECURITY_CASES.get(case)
    if released_under is not None:
        from lib import source_fingerprint as sf

        assert released_under in sf.RELEASED
        assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    else:
        with pytest.raises(agy_run.Refused, match="source checkout changed"):
            agy_run.run(plan(own, launcher), ENV)
    assert ran.exists(), f"precondition: the {case} change was made mid-review"


@pytest.mark.parametrize(
    ("config_key", "refused"),
    [
        ("branch.feat.v1.2.remote", True),
        ("branch.feat.v1.3.remote", False),
        ("branch.feat.remote", False),
        ("branch.feat.v1.remote", False),
    ],
)
def test_agy_config_filter_matches_a_dotted_own_branch_exactly(repo, tmp_path, config_key, refused):
    """#2196/#2211: branch.<name>.* is released only for names other than HEAD's own branch."""
    own, sibling = _linked_pair(repo, tmp_path, own_branch="feat.v1.2")
    assert _git(own, "symbolic-ref", "--short", "HEAD") == "feat.v1.2", "precondition: dotted own branch"
    launcher, ran = _mid_run_agy(tmp_path, [_git_step(sibling, "config", config_key, "origin")])
    if refused:
        with pytest.raises(agy_run.Refused, match="source checkout changed"):
            agy_run.run(plan(own, launcher), ENV)
    else:
        assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists(), "precondition: the config key was written mid-review"


def test_agy_main_checkout_layout_accepts_sibling_work_and_refuses_its_own_changes(repo, tmp_path):
    """#2196/#2211: the main checkout accepts sibling work and refuses its own index change."""
    sibling = tmp_path / "sibling-wt"
    _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
    _git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))

    accept_dir = tmp_path / "main-accepts"
    accept_dir.mkdir()
    launcher, ran = _mid_run_agy(accept_dir, _sibling_work(sibling))
    assert agy_run.run(plan(repo, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists(), "precondition: the linked sibling worked mid-review"

    refuse_dir = tmp_path / "main-refuses"
    refuse_dir.mkdir()
    launcher, ran = _mid_run_agy(refuse_dir, [_git_step(repo, "update-index", "--chmod=+x", "a.txt")])
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(repo, launcher), ENV)
    assert ran.exists(), "precondition: the main checkout's own index changed mid-review"


def test_agy_linked_worktree_accepts_the_main_checkout_working_as_a_sibling(repo, tmp_path):
    """#2196/#2211: the main checkout's HEAD and index belong to a sibling during linked review."""
    own = tmp_path / "own-wt"
    _git(repo, "worktree", "add", "-q", "-b", "mine", str(own))
    steps = [
        {"write": str(repo / "main-work.txt"), "text": "main checkout work\n"},
        _git_step(repo, "add", "main-work.txt"),
        _git_step(repo, "commit", "-qm", "main checkout commit"),
    ]
    launcher, ran = _mid_run_agy(tmp_path, steps)
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists(), "precondition: main checkout committed mid-review"


def test_agy_retargeted_config_symlink_refuses_even_with_identical_content(repo, tmp_path):
    """#2196/#2211: a symlinked common-dir config binds its link target too."""
    own, _sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    cfg = common / "config"
    raw = cfg.read_bytes()
    t1 = tmp_path / "cfg-a"
    t2 = tmp_path / "cfg-b"
    t1.write_bytes(raw)
    t2.write_bytes(raw)
    cfg.unlink()
    cfg.symlink_to(t1)
    launcher, ran = _mid_run_agy(tmp_path, [{"retarget": str(cfg), "to": str(t2)}])
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher), ENV)
    assert ran.exists(), "precondition: config symlink was retargeted mid-review"


def test_agy_sibling_adding_and_removing_a_worktree_is_accepted(repo, tmp_path):
    """#2196/#2211: ordinary sibling worktree add + remove is accepted."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    doomed = tmp_path / "doomed-wt"
    _git(repo, "worktree", "add", "-q", "-b", "doomed", str(doomed))
    extra_wt = tmp_path / "temp-wt"
    steps = [
        _git_step(sibling, "worktree", "add", "-q", "-b", "temp-branch", str(extra_wt)),
        _git_step(sibling, "worktree", "remove", str(doomed)),
    ]
    launcher, ran = _mid_run_agy(tmp_path, steps)
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists() and (common / "worktrees" / "temp-wt" / "commondir").is_file()
    assert not (common / "worktrees" / "doomed-wt").exists()


def test_agy_removing_a_worktree_that_has_config_worktree_refuses(repo, tmp_path):
    """#2196/#2211: removing a worktree carrying config.worktree refuses (fail closed)."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    (common / "worktrees" / sibling.name / "config.worktree").write_text("[core]\n\tabbrev = 12\n")
    launcher, ran = _mid_run_agy(tmp_path, [_git_step(repo, "worktree", "remove", "--force", str(sibling))])
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher), ENV)
    assert ran.exists(), "precondition: worktree with config.worktree was removed mid-review"


def test_agy_sibling_real_push_and_fetch_against_a_local_remote_are_accepted(repo, tmp_path):
    """#2196/#2211: real push -u (under autoSetupRebase) and fetch against a bare remote are accepted."""
    own, sibling = _linked_pair(repo, tmp_path)
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", str(remote))
    _git(repo, "remote", "set-url", "origin", str(remote))
    _git(repo, "config", "branch.autoSetupRebase", "always")
    _git(repo, "push", "-q", "origin", "base:refs/heads/main")
    _git(remote, "update-ref", "refs/heads/remote-only", _git(repo, "rev-parse", "base"))
    steps = [
        {"write": str(sibling / "sib.txt"), "text": "sibling work\n"},
        _git_step(sibling, "add", "sib.txt"),
        _git_step(sibling, "commit", "-qm", "sibling commit"),
        _git_step(sibling, "push", "-q", "-u", "origin", "sib"),
        _git_step(sibling, "fetch", "-q", "origin"),
    ]
    launcher, ran = _mid_run_agy(tmp_path, steps)
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists() and _git(own, "config", "branch.sib.remote") == "origin"
    assert _git(own, "config", "branch.sib.rebase") == "true"
    assert _git(own, "rev-parse", "refs/remotes/origin/remote-only") == _git(repo, "rev-parse", "base")


@pytest.mark.parametrize(
    "case",
    ["own-fetch-head", "own-bisect-ref", "own-index-lock", "own-bisect-ref-lock", "shallow-rewritten"],
)
def test_agy_main_checkout_private_state_stays_bound(repo, tmp_path, case):
    """#2196/#2211: in main checkout layout, FETCH_HEAD, per-worktree refs and locks stay bound."""
    sibling = tmp_path / "sibling-wt"
    _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
    common = _common_dir(repo)
    head = _git(repo, "rev-parse", "HEAD")
    if case == "shallow-rewritten":
        (common / "shallow").write_text(head + "\n")
    if case == "own-bisect-ref-lock":
        (common / "refs" / "bisect").mkdir(parents=True)
    steps = {
        "own-fetch-head": [{"write": str(common / "FETCH_HEAD"), "text": head + "\t\tbranch 'x'\n"}],
        "own-bisect-ref": [_git_step(repo, "update-ref", "refs/bisect/bad", "HEAD")],
        "own-index-lock": [{"write": str(common / "index.lock"), "text": ""}],
        "own-bisect-ref-lock": [{"write": str(common / "refs" / "bisect" / "bad.lock"), "text": ""}],
        "shallow-rewritten": [{"write": str(common / "shallow"), "text": _git(repo, "rev-parse", "base") + "\n"}],
    }[case]
    launcher, ran = _mid_run_agy(tmp_path, steps)
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(repo, launcher), ENV)
    assert ran.exists(), f"precondition: the {case} change was made mid-review"


@pytest.mark.parametrize(
    "case",
    ["auto-setup-rebase-push", "info-refs-temp", "gc-pid-lock-main", "gc-log-lock-main",
     "packed-refs-new-main", "split-index-main"],
)
def test_agy_transient_or_ordinary_sibling_bookkeeping_is_accepted(repo, tmp_path, case):
    """#2196/#2211: ordinary sibling bookkeeping and gc temp files do not refuse."""
    if case.endswith("-main") and case != "split-index-main":
        sibling = tmp_path / "sibling-wt"
        _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
        own = repo
    else:
        own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    steps = {
        "auto-setup-rebase-push": [_git_step(sibling, "config", "branch.sib.rebase", "true")],
        "info-refs-temp": [{"write": str(common / "info" / "refs_Ab12Cd"), "text": "x\n"}],
        "gc-pid-lock-main": [{"write": str(common / "gc.pid.lock"), "text": "1 host\n"}],
        "gc-log-lock-main": [{"write": str(common / "gc.log.lock"), "text": ""}],
        "packed-refs-new-main": [{"write": str(common / "packed-refs.new"), "text": ""}],
        "split-index-main": [_git_step(repo, "update-index", "--split-index")],
    }[case]
    if case == "info-refs-temp":
        (common / "info").mkdir(exist_ok=True)
    launcher, ran = _mid_run_agy(tmp_path, steps)
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists(), f"precondition: the {case} change was made mid-review"


def test_agy_main_checkout_sparse_checkout_is_its_own_state_in_a_linked_review(repo, tmp_path):
    """#2196/#2211: info/sparse-checkout in the common dir is the main checkout's per-worktree file."""
    own = tmp_path / "own-wt"
    _git(repo, "worktree", "add", "-q", "-b", "mine", str(own))
    common = _common_dir(own)
    (common / "info").mkdir(exist_ok=True)
    launcher, ran = _mid_run_agy(tmp_path, [{"write": str(common / "info" / "sparse-checkout"), "text": "/*\n"}])
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists(), "precondition: main checkout's sparse-checkout changed mid-review"


def test_agy_released_sub_policies_are_pinned():
    """#2196/#2211: executable exclusions beyond RELEASED_GIT_PATHS are pinned too."""
    assert agy_run._RELEASED_BRANCH_KEYS == {"remote", "merge", "rebase", "description"}
    assert agy_run._SHARED_LOCKS == {
        "packed-refs.lock", "config.lock", "shallow.lock", "description.lock", "gc.pid.lock", "gc.log.lock",
    }
    assert agy_run._SHARED_TEMPS == {"packed-refs.new"}
    assert agy_run._COMMAND_STATE_DIRS == ("rebase-merge", "rebase-apply", "sequencer")
    assert agy_run._BOUND_OBJECT_FILES == ("objects/info/alternates", "objects/info/http-alternates")
    assert "MERGE_AUTOSTASH" in agy_run._ROOT_REFS and "ORIG_HEAD" in agy_run._ROOT_REFS
    assert agy_run._PER_WORKTREE_REF_PREFIXES == ("refs/bisect/", "refs/worktree/", "refs/rewritten/")
    assert agy_run._SUBMOD_RELEASED_TOP == frozenset({"refs", "logs", "reftable"})
    assert agy_run._SUBMOD_RELEASED_PLAIN_FILES == frozenset({
        "FETCH_HEAD", "packed-refs", "packed-refs.new", "gc.pid", "gc.log", "info/packs",
    })
    private = agy_run._MAIN_CHECKOUT_PRIVATE_RE
    for name in ("HEAD", "MERGE_HEAD", "index", "sharedindex." + "0" * 40):
        assert private.match(name), name
    for name in ("hooks", "team-hooks", "config.local", "sharedindex.x", "indexes", "HEAD.d/x",
                 "sequencer", "rebase-merge", "rebase-apply"):
        assert not private.match(name), name


@pytest.mark.parametrize(("config_branch", "refused"), [("feat\u00a0", True), ("feat", False)])
def test_agy_own_branch_with_trailing_unicode_space_stays_bound(repo, tmp_path, config_branch, refused):
    """#2196/#2211: own-branch name keeps every byte git prints except the line terminator."""
    own, sibling = _linked_pair(repo, tmp_path, own_branch="feat\u00a0")
    step = _git_step(sibling, "config", f"branch.{config_branch}.merge", "refs/heads/elsewhere")
    launcher, ran = _mid_run_agy(tmp_path, [step])
    if refused:
        with pytest.raises(agy_run.Refused, match="source checkout changed"):
            agy_run.run(plan(own, launcher), ENV)
    else:
        assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists(), "precondition: a branch merge key changed mid-review"


def test_agy_a_sibling_creating_the_first_info_dir_is_accepted(repo, tmp_path):
    """#2196/#2211: a repository without info/ gains one from a sibling's update-server-info."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    shutil.rmtree(common / "info", ignore_errors=True)
    assert not (common / "info").exists(), "precondition: no info directory before the review"
    launcher, ran = _mid_run_agy(tmp_path, [_git_step(sibling, "update-server-info")])
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists() and (common / "info" / "refs").is_file(), "precondition: sibling created info/refs"


def test_agy_main_checkout_review_accepts_real_sibling_push_and_fetch(repo, tmp_path):
    """#2196/#2211: main checkout is reviewed while a linked sibling pushes and fetches."""
    sibling = tmp_path / "sibling-wt"
    _git(repo, "worktree", "add", "-q", "-b", "sib", str(sibling))
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", str(remote))
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "-q", "origin", "base:refs/heads/main")
    _git(remote, "update-ref", "refs/heads/remote-only", _git(repo, "rev-parse", "base"))
    steps = [
        {"write": str(sibling / "sib.txt"), "text": "sibling work\n"},
        _git_step(sibling, "add", "sib.txt"),
        _git_step(sibling, "commit", "-qm", "sibling commit"),
        _git_step(sibling, "push", "-q", "-u", "origin", "sib"),
        _git_step(sibling, "fetch", "-q", "origin"),
    ]
    run_dir = tmp_path / "main-review"
    run_dir.mkdir()
    launcher, ran = _mid_run_agy(run_dir, steps)
    assert agy_run.run(plan(repo, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists() and _git(repo, "config", "branch.sib.remote") == "origin"
    assert _git(repo, "rev-parse", "refs/remotes/origin/remote-only") == _git(repo, "rev-parse", "base")


def test_agy_own_orig_head_is_bound_by_value(repo, tmp_path):
    """#2196/#2211: checkout-owned root refs such as ORIG_HEAD are bound by value."""
    own, _sibling = _linked_pair(repo, tmp_path)
    launcher, ran = _mid_run_agy(tmp_path, [_git_step(own, "update-ref", "ORIG_HEAD", "base")])
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher), ENV)
    assert ran.exists(), "precondition: ORIG_HEAD moved mid-review"


def test_agy_a_sibling_tag_named_like_a_root_ref_is_accepted(repo, tmp_path):
    """#2196/#2211: root refs are read by exact name, so a sibling's tag REVERT_HEAD is not one."""
    own, sibling = _linked_pair(repo, tmp_path)
    launcher, ran = _mid_run_agy(tmp_path, [_git_step(sibling, "tag", "REVERT_HEAD", "base")])
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists() and _git(own, "rev-parse", "refs/tags/REVERT_HEAD")


def test_agy_a_pruned_orig_head_object_does_not_refuse(repo, tmp_path):
    """#2196/#2211: an ORIG_HEAD whose commit a sibling's gc prunes keeps its stored value."""
    own, sibling = _linked_pair(repo, tmp_path)
    (own / "tmp.txt").write_text("doomed\n")
    _git(own, "add", "tmp.txt")
    _git(own, "commit", "-qm", "doomed commit")
    doomed = _git(own, "rev-parse", "HEAD")
    _git(own, "reset", "-q", "--hard", "HEAD~1")
    assert _git(own, "rev-parse", "ORIG_HEAD") == doomed, "precondition: ORIG_HEAD names doomed commit"
    steps = [
        _git_step(sibling, "reflog", "expire", "--expire=now", "--all"),
        _git_step(sibling, "gc", "-q", "--prune=now"),
    ]
    launcher, ran = _mid_run_agy(tmp_path, steps)
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    gone = subprocess.run(["git", "-C", str(own), "cat-file", "-e", doomed], capture_output=True, check=False)
    assert ran.exists() and gone.returncode != 0, "precondition: sibling gc pruned ORIG_HEAD commit"


def test_agy_released_common_top_is_derived_from_the_pinned_policy():
    """#2196/#2211: executable exclusions cannot widen without widening RELEASED_GIT_PATHS."""
    assert agy_run._RELEASED_COMMON_TOP <= set(agy_run.RELEASED_GIT_PATHS)
    for name in ("hooks", "info", "description", "branches", "remotes", "rr-cache", "shallow", "config"):
        assert name not in agy_run._RELEASED_COMMON_TOP, name


def test_agy_released_git_paths_are_documented():
    """#2196/#2211: every key in RELEASED_GIT_PATHS is documented in docs/scripts/agy-run.md."""
    doc = (ROOT / "docs" / "scripts" / "agy-run.md").read_text(encoding="utf-8")
    assert agy_run.RELEASED_GIT_PATHS
    for key, reason in agy_run.RELEASED_GIT_PATHS.items():
        assert f"`{key}`" in doc, f"missing released path {key!r} in docs/scripts/agy-run.md"
        assert reason.strip() and "\n" not in reason


def test_agy_run_released_git_paths_parity_with_claude_run():
    """#2196 mechanical parity: agy_run preserves all claude_run policy keys plus #2196 submodule bookkeeping."""
    from lib import claude_run

    # #2227 tracks porting modules/* (bookkeeping) to claude_run.
    assert claude_run.RELEASED_GIT_PATHS.items() <= agy_run.RELEASED_GIT_PATHS.items()
    assert set(agy_run.RELEASED_GIT_PATHS) - set(claude_run.RELEASED_GIT_PATHS) == {"modules/* (bookkeeping)"}
    assert agy_run._RELEASED_COMMON_TOP == claude_run._RELEASED_COMMON_TOP
    assert agy_run._RELEASED_BRANCH_KEYS == claude_run._RELEASED_BRANCH_KEYS
    assert agy_run._BOUND_OBJECT_FILES == claude_run._BOUND_OBJECT_FILES
    assert agy_run._SHARED_LOCKS == claude_run._SHARED_LOCKS
    assert agy_run._SHARED_TEMPS == claude_run._SHARED_TEMPS
    assert agy_run._COMMAND_STATE_DIRS == claude_run._COMMAND_STATE_DIRS
    assert agy_run._ROOT_REFS == claude_run._ROOT_REFS
    assert agy_run._PER_WORKTREE_REF_PREFIXES == claude_run._PER_WORKTREE_REF_PREFIXES
    assert agy_run._GIT_COMMON_NAMES == claude_run._GIT_COMMON_NAMES
    assert agy_run._MAIN_CHECKOUT_PRIVATE_RE.pattern == claude_run._MAIN_CHECKOUT_PRIVATE_RE.pattern
    assert agy_run._MAIN_CHECKOUT_PRIVATE_RE.flags == claude_run._MAIN_CHECKOUT_PRIVATE_RE.flags


def test_agy_untracked_binary_framing_prevents_boundary_collision(repo):
    """#2196 Codex Pass 1 HIGH: length-prefixed framing prevents cross-file byte redistribution."""
    f1 = repo / "u1.bin"
    f2 = repo / "u2.bin"
    f1.write_bytes(b"alpha")
    f2.write_bytes(b"beta")
    mode = f1.lstat().st_mode
    label_b = b"UNTRACKED:u2.bin"
    boundary = f"\0{len(label_b)}:".encode() + label_b + f"\0{mode}\0F".encode()

    # Craft contents whose naive NUL-only concatenation is identical across both states:
    # state A: f1 = b"A", f2 = b"B" + boundary + b"C"
    # state B: f1 = b"A" + boundary + b"B", f2 = b"C"
    f1.write_bytes(b"A")
    f2.write_bytes(b"B" + boundary + b"C")
    fp_a = agy_run.source_fingerprint(repo)

    f1.write_bytes(b"A" + boundary + b"B")
    f2.write_bytes(b"C")
    fp_b = agy_run.source_fingerprint(repo)

    assert fp_a["status"] == fp_b["status"], "precondition: porcelain status is identical"
    assert fp_a["untracked"] != fp_b["untracked"]
    assert fp_a != fp_b


def test_agy_fifo_at_orig_head_refuses_without_blocking(repo, tmp_path):
    """#2196 Codex Pass 1/2: a FIFO at ORIG_HEAD refuses promptly in a timeout-bounded subprocess."""
    own, _sibling = _linked_pair(repo, tmp_path)
    orig_head = Path(_git(own, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    if orig_head.exists():
        orig_head.unlink()
    assert not orig_head.exists(), "precondition: ORIG_HEAD is absent before review"
    launcher, ran = _mid_run_agy(tmp_path, [{"mkfifo": str(orig_head)}])
    probe = (
        f"import pathlib, sys; sys.path.insert(0, {str(ROOT)!r}); "
        "from lib import agy_run; "
        f"p = agy_run.Plan('ask', pathlib.Path({str(own)!r}), 'q', None, pathlib.Path({str(launcher)!r})); "
        f"agy_run.run(p, {dict(ENV)!r})"
    )
    res = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert res.returncode != 0, res.stdout + res.stderr
    assert "non-regular root ref" in res.stderr, res.stderr
    assert ran.exists() and stat.S_ISFIFO(orig_head.lstat().st_mode), "precondition: FIFO planted at ORIG_HEAD"


def test_agy_tracked_non_exec_mode_change_changes_fingerprint_with_identical_status(repo):
    """#2196 Codex Pass 2 MEDIUM: 0644 -> 0600 leaves git status unchanged yet changes fingerprint."""
    target = repo / "a.txt"
    os.chmod(target, 0o644)
    assert stat.S_IMODE(target.lstat().st_mode) == 0o644
    status_before = _git(repo, "status", "--porcelain=v1")
    fp_before = agy_run.source_fingerprint(repo)

    os.chmod(target, 0o600)
    assert stat.S_IMODE(target.lstat().st_mode) == 0o600
    assert _git(repo, "status", "--porcelain=v1") == status_before, "precondition: porcelain status unchanged"
    fp_after = agy_run.source_fingerprint(repo)
    assert fp_after["tracked"] != fp_before["tracked"]
    assert fp_after != fp_before


def test_agy_sibling_submodule_fetch_does_not_refuse_linked_review(repo, tmp_path):
    """#2196 Codex Pass 2 HIGH: sibling fetch inside initialized .git/modules/ does not refuse linked review."""
    sub_remote = tmp_path / "sub-remote"
    sub_remote.mkdir()
    _git(sub_remote, "init", "-q", "-b", "main")
    _git(sub_remote, "config", "user.email", "t@e.invalid")
    _git(sub_remote, "config", "user.name", "T")
    (sub_remote / "lib.txt").write_text("v1\n")
    _git(sub_remote, "add", "lib.txt")
    _git(sub_remote, "commit", "-qm", "sub v1")

    _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub_remote), "vendor/sub")
    _git(repo, "commit", "-qm", "add submodule")

    # Advance remote submodule so a sibling fetch writes objects, refs, logs, and FETCH_HEAD under .git/modules/.
    (sub_remote / "lib.txt").write_text("v2\n")
    _git(sub_remote, "commit", "-qam", "sub v2")

    own, _sibling = _linked_pair(repo, tmp_path)
    sub_gitdir = _common_dir(own) / "modules" / "vendor" / "sub"
    assert (sub_gitdir / "HEAD").is_file(), "precondition: submodule gitdir exists under common .git/modules/"

    # Mid-review submodule fetch + first info/refs creation must NOT refuse the linked review.
    sub_info = sub_gitdir / "info"
    if sub_info.exists():
        shutil.rmtree(sub_info)
    ok_dir = tmp_path / "sub-fetch-ok"
    ok_dir.mkdir()
    launcher, ran = _mid_run_agy(
        ok_dir,
        [
            _git_step(repo / "vendor" / "sub", "-c", "protocol.file.allow=always", "fetch", "-q", "origin"),
            _git_step(repo / "vendor" / "sub", "update-server-info"),
        ],
    )
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists() and (sub_gitdir / "FETCH_HEAD").is_file(), "precondition: submodule fetch wrote FETCH_HEAD"
    assert (sub_info / "refs").is_file(), "precondition: update-server-info created submodule info/refs"

    # Adding a replacement ref (loose or packed) inside the submodule MUST refuse (#2196 Pass 4 HIGH).
    fetched_sha = _git(repo / "vendor" / "sub", "rev-parse", "origin/main")
    sub_head_sha = _git(repo / "vendor" / "sub", "rev-parse", "HEAD")
    assert fetched_sha != sub_head_sha
    rep_loose_dir = tmp_path / "sub-replace-loose-bad"
    rep_loose_dir.mkdir()
    launcher_rep1, ran_rep1 = _mid_run_agy(
        rep_loose_dir,
        [_git_step(repo / "vendor" / "sub", "replace", sub_head_sha, fetched_sha)],
    )
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher_rep1), ENV)
    assert ran_rep1.exists()

    # Remove the loose replacement ref, then plant and pack it mid-run: MUST still refuse.
    _git(repo / "vendor" / "sub", "replace", "-d", sub_head_sha)
    rep_packed_dir = tmp_path / "sub-replace-packed-bad"
    rep_packed_dir.mkdir()
    launcher_rep2, ran_rep2 = _mid_run_agy(
        rep_packed_dir,
        [
            _git_step(repo / "vendor" / "sub", "replace", sub_head_sha, fetched_sha),
            _git_step(repo / "vendor" / "sub", "pack-refs", "--all"),
        ],
    )
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher_rep2), ENV)
    assert ran_rep2.exists()
    _git(repo / "vendor" / "sub", "replace", "-d", sub_head_sha)

    # Moving the submodule's attached HEAD branch (unchanged HEAD/index) MUST refuse (#2196 Pass 3 HIGH).
    branch_dir = tmp_path / "sub-branch-bad"
    branch_dir.mkdir()
    launcher_br, ran_br = _mid_run_agy(
        branch_dir,
        [_git_step(repo / "vendor" / "sub", "update-ref", "refs/heads/main", fetched_sha)],
    )
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher_br), ENV)
    assert ran_br.exists()

    # Editing a steering hook inside the submodule gitdir MUST still refuse!
    bad_dir = tmp_path / "sub-hook-bad"
    bad_dir.mkdir()
    (sub_gitdir / "hooks").mkdir(exist_ok=True)
    launcher2, ran2 = _mid_run_agy(
        bad_dir,
        [{"write": str(sub_gitdir / "hooks" / "pre-commit"), "text": "#!/bin/sh\nexit 1\n"}],
    )
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher2), ENV)
    assert ran2.exists()


def test_agy_removed_submodule_leftover_gitdir_does_not_refuse_review(repo, tmp_path):
    """#2196 native Claude review MEDIUM: leftover .git/modules/<name> after `git rm` must not break review."""
    sub_remote = tmp_path / "rm-sub-remote"
    sub_remote.mkdir()
    _git(sub_remote, "init", "-q", "-b", "main")
    _git(sub_remote, "config", "user.email", "t@e.invalid")
    _git(sub_remote, "config", "user.name", "T")
    (sub_remote / "lib.txt").write_text("v1\n")
    _git(sub_remote, "add", "lib.txt")
    _git(sub_remote, "commit", "-qm", "sub v1")

    _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub_remote), "vendor/oldsub")
    _git(repo, "commit", "-qm", "add oldsub")
    _git(repo, "rm", "-q", "vendor/oldsub")
    _git(repo, "commit", "-qm", "remove oldsub leaving .git/modules/vendor/oldsub")

    leftover = _common_dir(repo) / "modules" / "vendor" / "oldsub"
    assert (leftover / "HEAD").is_file() and not (repo / "vendor" / "oldsub").exists()

    ok_dir = tmp_path / "rm-sub-ok"
    ok_dir.mkdir()
    launcher, _ran = _mid_run_agy(ok_dir, [])
    assert agy_run.run(plan(repo, launcher), ENV).packet["answer"] == "AGY-ANSWER"


def test_agy_tracked_dir_replaced_with_file_accepts_unchanged_and_refuses_edit(repo, tmp_path):
    """#2196 Codex Pass 3 HIGH: tracked subpkg/file.txt when subpkg/ becomes a regular file stays observable."""
    (repo / "subpkg").mkdir()
    (repo / "subpkg" / "file.txt").write_text("tracked\n")
    _git(repo, "add", "subpkg/file.txt")
    _git(repo, "commit", "-qm", "add subpkg/file.txt")

    shutil.rmtree(repo / "subpkg")
    (repo / "subpkg").write_text("replacement file v1\n")

    ok_dir = tmp_path / "dir-to-file-ok"
    ok_dir.mkdir()
    launcher_ok, _ran_ok = _mid_run_agy(ok_dir, [])
    assert agy_run.run(plan(repo, launcher_ok), ENV).packet["answer"] == "AGY-ANSWER"

    bad_dir = tmp_path / "dir-to-file-bad"
    bad_dir.mkdir()
    launcher_bad, ran_bad = _mid_run_agy(bad_dir, [{"write": str(repo / "subpkg"), "text": "replacement file v2\n"}])
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(repo, launcher_bad), ENV)
    assert ran_bad.exists()


def test_agy_tracked_dir_replaced_with_external_symlink_never_reads_outside_checkout(repo, tmp_path):
    """#2196 Codex Pass 3 HIGH (security): symlinked ancestor dir cannot escape checkout boundary."""
    (repo / "subpkg").mkdir()
    (repo / "subpkg" / "file.txt").write_text("tracked\n")
    _git(repo, "add", "subpkg/file.txt")
    _git(repo, "commit", "-qm", "add subpkg/file.txt")

    ext_dir = tmp_path / "external-target"
    ext_dir.mkdir()
    ext_file = ext_dir / "file.txt"
    ext_file.write_text("outside v1\n")

    shutil.rmtree(repo / "subpkg")
    (repo / "subpkg").symlink_to(ext_dir)

    # Outside bytes behind a symlinked ancestor must never enter the digest.
    fp_ext1 = agy_run.source_fingerprint(repo)
    ext_file.write_text("outside v2\n")
    fp_ext2 = agy_run.source_fingerprint(repo)
    assert fp_ext2 == fp_ext1, "outside bytes behind symlinked ancestor must never reach the digest"

    # Editing a file inside the external symlink target mid-review must NOT invalidate the review.
    ok_dir = tmp_path / "sym-ancestor-ok"
    ok_dir.mkdir()
    launcher_ok, ran_ok = _mid_run_agy(ok_dir, [{"write": str(ext_file), "text": "outside v3\n"}])
    assert agy_run.run(plan(repo, launcher_ok), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran_ok.exists()

    # Retargeting the symlink itself MUST still refuse.
    ext_dir2 = tmp_path / "external-target-2"
    ext_dir2.mkdir()
    bad_dir = tmp_path / "sym-ancestor-bad"
    bad_dir.mkdir()
    launcher_bad, ran_bad = _mid_run_agy(
        bad_dir,
        [{"retarget": str(repo / "subpkg"), "to": str(ext_dir2)}],
    )
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(repo, launcher_bad), ENV)
    assert ran_bad.exists()


def test_agy_individual_hook_symlink_into_released_worktree_stays_bound(repo, tmp_path):
    """#2196 Codex Pass 3 MEDIUM: symlinked individual hook file under .git/hooks/ stays bound."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    sib_gitdir = Path(_git(sibling, "rev-parse", "--absolute-git-dir"))
    target_hook = sib_gitdir / "custom-hook.sh"
    target_hook.write_text("#!/bin/sh\nexit 0\n")
    (common / "hooks").mkdir(exist_ok=True)
    hook_link = common / "hooks" / "pre-commit"
    if hook_link.exists() or hook_link.is_symlink():
        hook_link.unlink()
    hook_link.symlink_to(target_hook)

    launcher, ran = _mid_run_agy(
        tmp_path,
        [{"write": str(target_hook), "text": "#!/bin/sh\necho pwned\n"}],
    )
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher), ENV)
    assert ran.exists()


def test_agy_default_hooks_symlink_into_released_worktree_stays_bound(repo, tmp_path):
    """#2196 Codex Pass 2 MEDIUM: symlinked .git/hooks pointing into released worktree dir stays bound."""
    own, sibling = _linked_pair(repo, tmp_path)
    common = _common_dir(own)
    sib_gitdir = Path(_git(sibling, "rev-parse", "--absolute-git-dir"))
    sib_hooks = sib_gitdir / "hooks"
    sib_hooks.mkdir(exist_ok=True)
    hook_file = sib_hooks / "pre-commit"
    hook_file.write_text("#!/bin/sh\nexit 0\n")
    default_hooks = common / "hooks"
    if default_hooks.is_dir() and not default_hooks.is_symlink():
        shutil.rmtree(default_hooks)
    elif default_hooks.exists() or default_hooks.is_symlink():
        default_hooks.unlink()
    default_hooks.symlink_to(sib_hooks)
    assert default_hooks.is_symlink()

    launcher, ran = _mid_run_agy(
        tmp_path,
        [{"write": str(hook_file), "text": "#!/bin/sh\necho tampered\n"}],
    )
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher), ENV)
    assert ran.exists()


def test_agy_pathspec_magic_directory_name_does_not_break_fingerprint(repo):
    """#2196 Codex Pass 2 MEDIUM: literal pathspecs prevent :(notes)archive from breaking check-ignore."""
    magic_dir = repo / ":(notes)archive"
    magic_dir.mkdir()
    (magic_dir / "file.txt").write_text("hello\n")
    fp = agy_run.source_fingerprint(repo)
    assert "untracked" in fp and "status" in fp


def test_agy_non_ignored_dirs_batches_check_ignore_by_depth(repo, monkeypatch):
    """#2196 Codex Pass 2 MEDIUM: directory enumeration invokes check-ignore per depth, not per dir."""
    for i in range(12):
        sub = repo / f"pkg_{i:02d}" / "inner"
        sub.mkdir(parents=True)
        (sub / "f.txt").write_text("x\n")
    calls = 0
    orig = agy_run._ignored_rel_paths

    def counting_ignored(root, rel_paths):
        nonlocal calls
        calls += 1
        return orig(root, rel_paths)

    monkeypatch.setattr(agy_run, "_ignored_rel_paths", counting_ignored)
    dirs = agy_run._non_ignored_worktree_dirs(repo)
    assert len(dirs) >= 24
    assert calls <= 3, f"expected depth-bounded check-ignore calls (<=3), got {calls}"


def test_agy_symlink_to_external_sibling_dir_does_not_refuse(repo, tmp_path):
    """#2196 Codex Pass 1 MEDIUM: directory enumeration skips symlinks so sibling targets stay decoupled."""
    own, _sibling = _linked_pair(repo, tmp_path)
    ext_dir = tmp_path / "sibling-build"
    (own / "ext-link").symlink_to(ext_dir)
    _git(own, "add", "ext-link")
    _git(own, "commit", "-qm", "track symlink to external dir")
    assert not ext_dir.exists(), "precondition: symlink target absent before review"

    steps = [
        {"mkdir": str(ext_dir)},
        {"write": str(ext_dir / "artifact.txt"), "text": "sibling output\n"},
    ]
    launcher, ran = _mid_run_agy(tmp_path, steps)
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists() and (ext_dir / "artifact.txt").is_file(), "precondition: sibling created symlink target"


def test_agy_shallow_clone_accepts_sibling_commit_and_refuses_owned_edit(repo, tmp_path):
    """#2196 Codex Pass 1 MEDIUM: real depth-1 shallow clone accepts sibling commit and refuses owned edit."""
    (repo / "second.txt").write_text("second commit\n")
    _git(repo, "add", "second.txt")
    _git(repo, "commit", "-qm", "second")

    shallow = tmp_path / "shallow-clone"
    _git(tmp_path, "clone", "-q", "--depth=1", f"file://{repo}", str(shallow))
    assert _git(shallow, "rev-parse", "--is-shallow-repository") == "true", "precondition: real shallow clone"

    own = tmp_path / "shallow-own"
    sibling = tmp_path / "shallow-sib"
    _git(shallow, "worktree", "add", "-q", "-b", "mine", str(own))
    _git(shallow, "worktree", "add", "-q", "-b", "sib", str(sibling))

    accept_dir = tmp_path / "shallow-accept"
    accept_dir.mkdir()
    sib_steps = [
        {"write": str(sibling / "sib.txt"), "text": "sibling commit in shallow clone\n"},
        _git_step(sibling, "add", "sib.txt"),
        _git_step(sibling, "commit", "-qm", "sibling shallow commit"),
    ]
    launcher, ran = _mid_run_agy(accept_dir, sib_steps)
    assert agy_run.run(plan(own, launcher), ENV).packet["answer"] == "AGY-ANSWER"
    assert ran.exists()

    refuse_dir = tmp_path / "shallow-refuse"
    refuse_dir.mkdir()
    launcher, ran = _mid_run_agy(refuse_dir, [{"write": str(own / "a.txt"), "text": "tampered\n"}])
    with pytest.raises(agy_run.Refused, match="source checkout changed"):
        agy_run.run(plan(own, launcher), ENV)
    assert ran.exists()


def test_agy_cli_entrypoint_from_external_cwd_accepts_sibling_and_refuses_owned_mutation(repo, tmp_path):
    """#2196 Codex Pass 1 MEDIUM: real scripts/agy-run.py CLI from external cwd (exit 0 vs exit 3)."""
    own, sibling = _linked_pair(repo, tmp_path)
    ext_cwd = tmp_path / "external-cwd"
    ext_cwd.mkdir()

    # Accept sibling commit via real CLI subprocess
    ok_dir = tmp_path / "cli-ok"
    ok_dir.mkdir()
    launcher_ok, ran_ok = _mid_run_agy(
        ok_dir,
        [
            {"write": str(sibling / "sib.txt"), "text": "sibling cli work\n"},
            _git_step(sibling, "add", "sib.txt"),
            _git_step(sibling, "commit", "-qm", "sibling cli commit"),
        ],
    )
    out_ok = tmp_path / "pkt-ok.json"
    env_ok = dict(ENV, PATH=f"{launcher_ok.parent}:{os.environ['PATH']}")
    res_ok = subprocess.run(
        [sys.executable, str(SCRIPT), "ask", "--root", str(own), "--output", str(out_ok)],
        input="Check sibling commit.\n",
        cwd=ext_cwd,
        env=env_ok,
        text=True,
        capture_output=True,
        check=False,
    )
    assert res_ok.returncode == 0, res_ok.stderr
    assert ran_ok.exists() and out_ok.is_file()
    assert json.loads(out_ok.read_text())["answer"] == "AGY-ANSWER"

    # Refuse owned mutation via real CLI subprocess (exit 3)
    bad_dir = tmp_path / "cli-bad"
    bad_dir.mkdir()
    launcher_bad, ran_bad = _mid_run_agy(bad_dir, [{"write": str(own / "a.txt"), "text": "owned edit\n"}])
    out_bad = tmp_path / "pkt-bad.json"
    env_bad = dict(ENV, PATH=f"{launcher_bad.parent}:{os.environ['PATH']}")
    res_bad = subprocess.run(
        [sys.executable, str(SCRIPT), "ask", "--root", str(own), "--output", str(out_bad)],
        input="Check owned edit.\n",
        cwd=ext_cwd,
        env=env_bad,
        text=True,
        capture_output=True,
        check=False,
    )
    assert res_bad.returncode == 3, res_bad.stderr
    assert "source checkout changed" in res_bad.stderr
    assert ran_bad.exists() and not out_bad.exists()


# --- #2220: the measured set is evidence, not a gate -----------------------------

_UNMEASURED_2220 = "9.9.9"


def _assert_unmeasured_precondition() -> None:
    assert _UNMEASURED_2220 not in agy_run.AGY_MEASURED_VERSIONS


def test_2220_unmeasured_version_runs_with_a_stderr_warning_and_is_recorded(repo, tmp_path, capfd):
    """#2220 acceptance 1: a stub reporting 9.9.9 runs; one AGY_RUN_WARNING line on
    stderr names the measured set; the packet records 9.9.9 as unmeasured."""
    _assert_unmeasured_precondition()
    fake = make_fake(tmp_path, version=_UNMEASURED_2220)
    res = agy_run.run(plan(repo, fake), ENV)
    out, err = capfd.readouterr()
    assert res.packet["agy_version"] == _UNMEASURED_2220
    assert res.packet["agy_version_measured"] is False
    agy_run.validate_packet(res.packet)
    label = agy_run.measured_versions_label()
    warnings = [line for line in err.splitlines() if line.startswith("AGY_RUN_WARNING: ")]
    assert warnings == [
        f"AGY_RUN_WARNING: agy version '{_UNMEASURED_2220}' is not in measured versions ({label}); "
        "running an unmeasured CLI (the measured set is evidence, not a gate)"
    ]
    assert "AGY_RUN_WARNING" not in out


def test_2220_measured_version_runs_without_a_warning(repo, tmp_path, capfd):
    fake = make_fake(tmp_path, version=_NEWEST_MEASURED)
    res = agy_run.run(plan(repo, fake), ENV)
    _out, err = capfd.readouterr()
    assert res.packet["agy_version_measured"] is True
    assert "AGY_RUN_WARNING" not in err


def test_2220_exec_packet_records_an_unmeasured_version_and_binds_the_flag(tmp_path, capfd):
    _assert_unmeasured_precondition()
    fake = make_fake(tmp_path, version=_UNMEASURED_2220)
    work = tmp_path / "exec-work"
    work.mkdir()
    res = agy_run.run_exec(
        agy_run.ExecPlan(cwd=work, prompt_text="go", output=tmp_path / "exec.json", agy=str(fake)),
        _fake_path_env(fake),
    )
    assert res.packet["agy_version"] == _UNMEASURED_2220
    assert res.packet["agy_version_measured"] is False
    agy_run.validate_exec_packet(res.packet)
    lying = dict(res.packet, agy_version_measured=True)
    with pytest.raises(agy_run.Refused, match="agy_version_measured disagrees"):
        agy_run.validate_exec_packet(lying)
    malformed = dict(res.packet, agy_version="not a version")
    with pytest.raises(agy_run.Refused, match="well-formed version"):
        agy_run.validate_exec_packet(malformed)


def test_2220_status_reads_ready_with_the_unmeasured_version_named(tmp_path):
    """#2220 acceptance 3: status says ready (unmeasured version X; measured: ...)."""
    _assert_unmeasured_precondition()
    fake = make_fake(tmp_path, version=_UNMEASURED_2220)
    env = _fake_path_env(fake)
    label = agy_run.measured_versions_label()
    res_json = _cli("status", "--json", cwd=tmp_path, env=env)
    assert res_json.returncode == 0, res_json.stdout + res_json.stderr
    payload = json.loads(res_json.stdout)
    assert payload["ready"] is True and payload["status"] == "ready"
    assert payload["cli"]["version"] == _UNMEASURED_2220
    assert payload["cli"]["version_measured"] is False
    assert payload["cli"]["version_matches_pin"] is False
    assert "AGY_RUN_WARNING" in res_json.stderr and "AGY_RUN_WARNING" not in res_json.stdout
    res_txt = _cli("status", cwd=tmp_path, env=env)
    assert res_txt.returncode == 0, res_txt.stdout + res_txt.stderr
    assert f"AGY_STATUS: ready (unmeasured version {_UNMEASURED_2220}; measured: {label})" in res_txt.stdout
    assert "AGY_RUN_WARNING" not in res_txt.stdout


@pytest.mark.parametrize("output", ["not-a-version", "agy 1.2", ""])
def test_2220_malformed_version_output_still_refuses(tmp_path, output):
    """Unparseable --version output still refuses: only a well-formed token runs."""
    fake = make_fake(tmp_path, version=output)
    assert not agy_run.is_version_token(output)
    with pytest.raises(agy_run.Refused,
                       match=r"\Aagy --version output is malformed or unrecognised "
                             r"\(expected a bare version token such as 1\.2\.3; raw output omitted\)\Z"):
        agy_run.check_version(str(fake), ENV, tmp_path)


@pytest.mark.parametrize("drop", [("agy_version",), ("agy_version_measured",),
                                  ("agy_version", "agy_version_measured")],
                         ids=["no-version", "no-flag", "neither"])
def test_2220_ask_packet_requires_both_version_fields(repo, tmp_path, drop):
    """Codex pass 1 HIGH: deleting the version fields must not skip the binding."""
    fake = make_fake(tmp_path, version=_UNMEASURED_2220)
    packet = agy_run.run(plan(repo, fake), ENV).packet
    agy_run.validate_packet(packet)
    stripped = {k: v for k, v in packet.items() if k not in drop}
    assert all(k not in stripped for k in drop), "precondition: the fields are gone"
    with pytest.raises(agy_run.Refused, match="agy_version"):
        agy_run.validate_packet(stripped)


@pytest.mark.parametrize("flag", [0, 1, "false", None], ids=["int-0", "int-1", "str", "none"])
def test_2220_version_flag_must_be_a_strict_bool(repo, tmp_path, flag):
    fake = make_fake(tmp_path, version=_UNMEASURED_2220)
    packet = agy_run.run(plan(repo, fake), ENV).packet
    with pytest.raises(agy_run.Refused, match="agy_version_measured disagrees"):
        agy_run.validate_packet(dict(packet, agy_version_measured=flag))


@pytest.mark.parametrize("drop", [("agy_version",), ("agy_version_measured",),
                                  ("agy_version", "agy_version_measured")],
                         ids=["no-version", "no-flag", "neither"])
def test_2220_exec_packet_requires_both_version_fields(tmp_path, drop):
    fake = make_fake(tmp_path, version=_UNMEASURED_2220)
    work = tmp_path / "exec-work"
    work.mkdir()
    packet = agy_run.run_exec(
        agy_run.ExecPlan(cwd=work, prompt_text="go", output=tmp_path / "exec.json", agy=str(fake)),
        _fake_path_env(fake),
    ).packet
    stripped = {k: v for k, v in packet.items() if k not in drop}
    assert all(k not in stripped for k in drop), "precondition: the fields are gone"
    with pytest.raises(agy_run.Refused, match="agy_version"):
        agy_run.validate_exec_packet(stripped)


@pytest.mark.parametrize(("version", "flag"), [(_UNMEASURED_2220, 0), (None, 1)],
                         ids=["unmeasured-int-0", "measured-int-1"])
def test_2220_exec_version_flag_must_be_a_strict_bool(tmp_path, version, flag):
    """Codex pass 2: the exec validator, too, binds by identity - 0/1 never stand in for a bool."""
    version = version or agy_run.AGY_MEASURED_VERSIONS[-1]
    fake = make_fake(tmp_path, version=version)
    work = tmp_path / "exec-work"
    work.mkdir()
    packet = agy_run.run_exec(
        agy_run.ExecPlan(cwd=work, prompt_text="go", output=tmp_path / "exec.json", agy=str(fake)),
        _fake_path_env(fake),
    ).packet
    agy_run.validate_exec_packet(packet)
    assert packet["agy_version_measured"] == flag, "precondition: the int equals the honest flag"
    with pytest.raises(agy_run.Refused, match="agy_version_measured disagrees"):
        agy_run.validate_exec_packet(dict(packet, agy_version_measured=flag))


def test_2220_a_pre_2220_packet_is_named_as_missing_the_flag(repo, tmp_path):
    """Native review LOW: a packet with a measured version but no flag (the pre-#2220
    shape) refuses as MISSING the flag, not as a disagreement."""
    fake = make_fake(tmp_path, version=agy_run.AGY_MEASURED_VERSIONS[-1])
    packet = agy_run.run(plan(repo, fake), ENV).packet
    old = {k: v for k, v in packet.items() if k != "agy_version_measured"}
    assert "agy_version_measured" not in old and agy_run.version_is_measured(old["agy_version"])
    with pytest.raises(agy_run.Refused, match=r"\Apacket has no agy_version_measured \(written before #2220\?\)\Z"):
        agy_run.validate_packet(old)
