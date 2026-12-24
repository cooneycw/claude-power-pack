"""Tests for Antigravity (AGY) flow-wave worker support (#2057)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.supervise_reap import kill_supervise_daemon, pid_alive

ROOT = Path(__file__).resolve().parents[1]
CAP = ROOT / "scripts" / "flow-driver-capability.sh"
REG = ROOT / "scripts" / "flow-wave-registry.sh"
MBOX = ROOT / "scripts" / "flow-wave-mailbox.sh"

requires_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash on PATH")
requires_jq = pytest.mark.skipif(shutil.which("jq") is None, reason="requires jq on PATH")
requires_wave_tools = pytest.mark.skipif(
    shutil.which("bash") is None
    or shutil.which("jq") is None
    or shutil.which("flock") is None,
    reason="requires bash, jq, and flock on PATH",
)


def _base_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    strip = (
        "CLAUDE_PID",
        "CLAUDE_CODE_SESSION_ID",
        "CODEX_THREAD_ID",
        "ANTIGRAVITY_CONVERSATION_ID",
        "FLOW_WAVE_AGY_PID",
        "FLOW_WAVE_AGY_ANCESTOR_PID",
    )
    env = {k: v for k, v in os.environ.items() if k not in strip}
    env.update(
        FLOW_WAVE_REGISTRY_DIR=str(tmp_path / "reg"),
        FLOW_WAVE_MAILBOX_DIR=str(tmp_path / "mbox"),
        FLOW_WAVE_SOCK_DIR=str(tmp_path / "no-socks"),
        FLOW_WAVE_HOST="test-host",
    )
    env.update(extra)
    return env


def _run(script: Path, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=30,
    )


def _kv(stdout: str, prefix: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in stdout.splitlines():
        if line.startswith(prefix) and "=" in line:
            k, _, v = line.partition("=")
            out[k] = v
    return out


def _json_prefix(stdout: str) -> dict:
    return json.loads(stdout[: stdout.rindex("}") + 1])


@requires_wave_tools
def test_agy_register_self_derives_opaque_address_and_verify_reconciles(tmp_path: Path) -> None:
    conv_id = "11111111-2222-3333-4444-555555555555"
    agy_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID=conv_id,
        FLOW_WAVE_AGY_PID="42420",
        FLOW_WAVE_LIVE_PIDS="42420:99990",
    )
    # self-address derives opaque agy:<conversation-id> without Claude sockets.
    sa = _run(REG, "self-address", env=agy_env)
    assert sa.returncode == 0, sa.stderr
    assert sa.stdout.strip() == f"agy:{conv_id}"

    # Register AGY worker with --driver agy.
    reg = _run(REG, "register", "worker-agy", "--wave", "w2057", "--driver", "agy", env=agy_env)
    assert reg.returncode == 0, reg.stderr
    fields = _kv(reg.stdout, "FLOW_WAVE_")
    assert fields["FLOW_WAVE_SOCKET"] == f"agy:{conv_id}"
    assert fields["FLOW_WAVE_SOCKET_SOURCE"] == "self"
    assert fields["FLOW_WAVE_AGY_CONVERSATION"] == conv_id
    assert fields["FLOW_WAVE_DRIVER"] == "agy"
    assert fields["FLOW_WAVE_DRIVER_SCOPE"] == "general"
    assert fields["FLOW_WAVE_DRIVER_WEB"] == "yes"
    assert fields["FLOW_WAVE_DRIVER_CONTAINER"] == "yes"
    assert fields["FLOW_WAVE_DRIVER_META"] == "yes"
    assert fields["FLOW_WAVE_DRIVER_CANNOT"] == "-"
    assert fields["FLOW_WAVE_BOOTSTRAP"] == "ok"

    # Same AGY conversation can re-register cleanly across different shell PIDs via SELF_SESSION.
    agy_env_turn2 = dict(agy_env, FLOW_WAVE_AGY_PID="42421", FLOW_WAVE_LIVE_PIDS="42420:42421:99990")
    re_reg = _run(REG, "register", "worker-agy", "--wave", "w2057", "--driver", "agy", env=agy_env_turn2)
    assert re_reg.returncode == 0, re_reg.stderr
    assert "FLOW_WAVE: updated" in re_reg.stdout

    # Orchestrator verifies observed agy:<id> address cleanly.
    orch_env = _base_env(tmp_path, CLAUDE_PID="99990", FLOW_WAVE_LIVE_PIDS="42420:42421:99990")
    ver = _run(REG, "verify", "worker-agy", "--wave", "w2057", "--from", f"agy:{conv_id}", env=orch_env)
    assert ver.returncode == 0, ver.stderr
    assert "FLOW_WAVE: verified" in ver.stdout

    # Roster shows verified agy:<id>, driver=agy[general,web], and PASSIVE(agy) before any watch is armed.
    lst = _run(REG, "list", "--wave", "w2057", env=orch_env)
    assert lst.returncode == 0, lst.stderr
    assert f"worker-agy -> agy:{conv_id} [live, verified]" in lst.stdout
    assert "driver=agy[general,web]" in lst.stdout
    assert "wake=PASSIVE(agy, no watch armed)" in lst.stdout
    assert _kv(lst.stdout, "FLOW_WAVE_")["FLOW_WAVE_WATCH_UNARMED"] == "1"

    # Non-AGY takeover (after worker is gone) clears agy_conversation so a Claude role is not misclassified.
    dead_env = _base_env(tmp_path, CLAUDE_PID="99990", FLOW_WAVE_LIVE_PIDS="99990")
    take = _run(REG, "register", "worker-agy", "--wave", "w2057", "--socket", "uds:/tmp/x.sock", env=dead_env)
    assert take.returncode == 0, take.stderr
    assert _kv(take.stdout, "FLOW_WAVE_")["FLOW_WAVE_AGY_CONVERSATION"] == "-"


@requires_wave_tools
def test_agy_send_unread_negative_control_and_peek_ack_lifecycle(tmp_path: Path) -> None:
    conv_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    agy_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID=conv_id,
        FLOW_WAVE_AGY_PID="51000",
        FLOW_WAVE_LIVE_PIDS="51000:52000",
    )
    orch_env = _base_env(tmp_path, CLAUDE_PID="52000", FLOW_WAVE_LIVE_PIDS="51000:52000")

    assert _run(REG, "register", "worker-agy", "--wave", "w2057b", "--driver", "agy", env=agy_env).returncode == 0
    assert _run(
        REG, "verify", "worker-agy", "--wave", "w2057b", "--from", f"agy:{conv_id}", env=orch_env
    ).returncode == 0

    # Send assignment from orchestrator -> stored, reports agy-passive (NEVER queued or delivered).
    sent = _run(
        MBOX, "send", "--to", "worker-agy", "--from", "orchestrator", "--wave", "w2057b",
        "--body", "Assign #2057 test task", env=orch_env,
    )
    assert sent.returncode == 0, sent.stderr
    sent_kv = _kv(sent.stdout, "FLOW_MAILBOX_")
    assert sent_kv["FLOW_MAILBOX_NOTIFY"] == "agy-passive"
    assert sent_kv["FLOW_MAILBOX_NOTIFY_THREAD"] == f"agy:{conv_id}"
    assert sent_kv["FLOW_MAILBOX_REV"] == "1"
    assert sent_kv["FLOW_MAILBOX_UNREAD"] == "1"

    # Negative control: an assignment the AGY worker NEVER read stays visible as unconfirmed / unread.
    mb_list = _run(MBOX, "list", "--wave", "w2057b", "--json", env=orch_env)
    assert mb_list.returncode == 0, mb_list.stderr
    mb_data = _json_prefix(mb_list.stdout)
    box = next(b for b in mb_data["boxes"] if b["reader"] == "worker-agy")
    assert box["rev"] == 1
    assert box["acked"] == 0
    assert box["unread"] == 1
    route = next(r for r in mb_data["routes"] if r["role"] == "worker-agy")
    assert route["state"] == "pending"

    # Past readiness bound, unread mail escalates to route=unconfirmed (never confirmed).
    future_env = dict(orch_env, FLOW_WAVE_ROUTE_UNCONFIRMED_SECS="0", FLOW_WAVE_NOW=str(int(time.time()) + 1200))
    reg_list = _run(REG, "list", "--wave", "w2057b", env=future_env)
    assert reg_list.returncode == 0, reg_list.stderr
    assert "route=UNCONFIRMED" in reg_list.stdout
    assert "unread=1" in reg_list.stdout
    assert "** NEVER READ **" in reg_list.stdout
    assert "wake=PASSIVE(agy, no watch armed)" in reg_list.stdout

    # AGY worker reads with --peek (still unacked until explicit ack!).
    peek = _run(MBOX, "read", "--role", "worker-agy", "--wave", "w2057b", "--peek", env=agy_env)
    assert peek.returncode == 0, peek.stderr
    assert "Assign #2057 test task" in peek.stdout
    mb_after_peek = _json_prefix(_run(MBOX, "list", "--wave", "w2057b", "--json", env=orch_env).stdout)
    assert mb_after_peek["boxes"][0]["unread"] == 1

    # Explicit ack confirms receipt.
    ack = _run(MBOX, "ack", "--role", "worker-agy", "--wave", "w2057b", "--revs", "1", env=agy_env)
    assert ack.returncode == 0, ack.stderr
    mb_after_ack = _json_prefix(_run(MBOX, "list", "--wave", "w2057b", "--json", env=orch_env).stdout)
    assert mb_after_ack["boxes"][0]["acked"] == 1
    assert mb_after_ack["boxes"][0]["unread"] == 0
    route_after_ack = next(r for r in mb_after_ack["routes"] if r["role"] == "worker-agy")
    assert route_after_ack["state"] == "confirmed"

    # Released AGY role gets FLOW_MAILBOX_NOTIFY=not-live on subsequent send.
    rel = _run(REG, "release", "worker-agy", "--wave", "w2057b", env=agy_env)
    assert rel.returncode == 0, rel.stderr
    sent2 = _run(
        MBOX, "send", "--to", "worker-agy", "--from", "orchestrator", "--wave", "w2057b",
        "--body", "Post-release follow-up", env=orch_env,
    )
    assert sent2.returncode == 0, sent2.stderr
    assert _kv(sent2.stdout, "FLOW_MAILBOX_")["FLOW_MAILBOX_NOTIFY"] == "not-live"


@requires_wave_tools
def test_agy_watch_consume_refused_while_peek_arms_agy_watch_route(tmp_path: Path) -> None:
    conv_id = "22222222-3333-4444-5555-666666666666"
    agy_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID=conv_id,
        FLOW_WAVE_AGY_PID="61000",
        FLOW_WAVE_LIVE_PIDS="61000:62000",
    )
    orch_env = _base_env(tmp_path, CLAUDE_PID="62000", FLOW_WAVE_LIVE_PIDS="61000:62000")
    assert _run(REG, "register", "worker-agy", "--wave", "w2057c", "--driver", "agy", env=agy_env).returncode == 0

    # watch --consume inside AGY is refused (exit 11) so mail cannot be silently consumed.
    refused = _run(
        MBOX, "watch", "--role", "worker-agy", "--wave", "w2057c", "--timeout", "5", "--consume",
        env=agy_env,
    )
    assert refused.returncode == 11, refused.stderr
    assert "FLOW_MAILBOX: refused" in refused.stdout
    assert "watch --peek" in refused.stderr

    # Background watch --peek runs cleanly and flips the roster row to wake=agy-watch.
    watcher = subprocess.Popen(
        [
            "bash",
            str(MBOX),
            "watch",
            "--role",
            "worker-agy",
            "--wave",
            "w2057c",
            "--timeout",
            "15",
            "--interval",
            "1",
            "--peek",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=agy_env,
    )
    try:
        hb = tmp_path / "mbox" / "w2057c" / ".watch-worker-agy"
        deadline = time.monotonic() + 5.0
        while not hb.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert hb.exists(), "watch --peek did not stamp heartbeat"

        lst = _run(REG, "list", "--wave", "w2057c", env=orch_env)
        assert lst.returncode == 0, lst.stderr
        assert "wake=agy-watch" in lst.stdout
        assert _kv(lst.stdout, "FLOW_WAVE_")["FLOW_WAVE_WATCH_UNARMED"] == "0"

        lst_json = _run(REG, "list", "--wave", "w2057c", "--json", env=orch_env)
        assert lst_json.returncode == 0, lst_json.stderr
        # Strip trailing FLOW_WAVE_* detail lines after JSON object.
        json_end = lst_json.stdout.rindex("}") + 1
        parsed = json.loads(lst_json.stdout[:json_end])
        assert parsed["worker-agy"]["wake_route"] == "agy-watch"
        assert parsed["worker-agy"]["agy_conversation"] == conv_id

        # Sending mail wakes watch --peek with exit 0 while keeping mail unacked.
        send_p = _run(
            MBOX, "send", "--to", "worker-agy", "--from", "orchestrator", "--wave", "w2057c",
            "--body", "Wake payload", env=orch_env,
        )
        assert send_p.returncode == 0, send_p.stderr
        out, err = watcher.communicate(timeout=10)
        assert watcher.returncode == 0, err
        assert "Wake payload" in out
        assert "FLOW_MAILBOX: mail" in out
    finally:
        if watcher.poll() is None:
            watcher.kill()
            watcher.wait(timeout=5)


@requires_wave_tools
def test_agy_explicit_socket_and_command_docs_contract(tmp_path: Path) -> None:
    # Explicit --socket agy:<opaque-token> works even outside an AGY environment (#675).
    env = _base_env(tmp_path, CLAUDE_PID="71000", FLOW_WAVE_LIVE_PIDS="71000")
    reg = _run(
        REG, "register", "worker-manual", "--wave", "w2057d",
        "--socket", "agy:opaque-conv-token-99", env=env,
    )
    assert reg.returncode == 0, reg.stderr
    assert _kv(reg.stdout, "FLOW_WAVE_")["FLOW_WAVE_SOCKET"] == "agy:opaque-conv-token-99"
    ver = _run(
        REG, "verify", "worker-manual", "--wave", "w2057d",
        "--from", "agy:opaque-conv-token-99", env=env,
    )
    assert ver.returncode == 0 and "FLOW_WAVE: verified" in ver.stdout

    # Command docs and measurement doc carry the version-stamped AGY route.
    reg_doc = (ROOT / ".claude/commands/flow/register.md").read_text(encoding="utf-8")
    wave_doc = (ROOT / ".claude/commands/flow/wave.md").read_text(encoding="utf-8")
    meas_doc = (ROOT / "docs/measurements/flow-wave/issue-2057-agy-wake.md").read_text(encoding="utf-8")
    assert "agy 1.5.30" in reg_doc and "watch --peek" in reg_doc and "agy-passive" in reg_doc
    assert "agy 1.5.30" in wave_doc and "agy-passive" in wave_doc and "agy-watch" in wave_doc
    assert "agy 1.5.30" in meas_doc and "ANTIGRAVITY_CONVERSATION_ID" in meas_doc


@requires_wave_tools
def test_agy_unrelated_and_other_conv_watchers_stay_passive_and_external_consume_refused(
    tmp_path: Path,
) -> None:
    conv_owner = "33333333-4444-5555-6666-777777777777"
    conv_other = "88888888-9999-aaaa-bbbb-cccccccccccc"
    agy_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID=conv_owner,
        FLOW_WAVE_AGY_ANCESTOR_PID="63000",
        FLOW_WAVE_LIVE_PIDS="63000:64000",
    )
    orch_env = _base_env(tmp_path, CLAUDE_PID="64000", FLOW_WAVE_LIVE_PIDS="63000:64000")
    assert _run(REG, "register", "worker-agy", "--wave", "w2057p1", "--driver", "agy", env=agy_env).returncode == 0

    # Pre-mailbox list --json STILL emits wake_route="agy-passive" (#2057 Pass 2).
    pre_json = _json_prefix(_run(REG, "list", "--wave", "w2057p1", "--json", env=orch_env).stdout)
    assert pre_json["worker-agy"]["wake_route"] == "agy-passive"

    # External shell watch --consume against a registered AGY role is REFUSED (exit 11).
    ext_consume = _run(
        MBOX, "watch", "--role", "worker-agy", "--wave", "w2057p1", "--timeout", "5", "--consume",
        env=orch_env,
    )
    assert ext_consume.returncode == 11, ext_consume.stderr
    assert "FLOW_MAILBOX: refused" in ext_consume.stdout

    # Unrelated shell watch --peek (no ANTIGRAVITY_CONVERSATION_ID) MUST NOT produce wake=agy-watch.
    other_conv_env = _base_env(
        tmp_path, ANTIGRAVITY_CONVERSATION_ID=conv_other, FLOW_WAVE_LIVE_PIDS="63000:64000"
    )
    watch_cmd = [
        "bash", str(MBOX), "watch", "--role", "worker-agy", "--wave", "w2057p1",
        "--timeout", "15", "--interval", "1", "--peek",
    ]
    for label, watcher_env in (("unrelated-shell", orch_env), ("other-agy-conv", other_conv_env)):
        proc = subprocess.Popen(
            watch_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=watcher_env,
        )
        try:
            hb = tmp_path / "mbox" / "w2057p1" / ".watch-worker-agy"
            deadline = time.monotonic() + 5.0
            while not hb.exists() and time.monotonic() < deadline:
                time.sleep(0.1)
            assert hb.exists(), f"{label}: watch did not stamp heartbeat"
            lst = _run(REG, "list", "--wave", "w2057p1", env=orch_env)
            assert lst.returncode == 0, lst.stderr
            assert "wake=PASSIVE(agy, no watch armed)" in lst.stdout, f"{label}: {lst.stdout}"
            assert _kv(lst.stdout, "FLOW_WAVE_")["FLOW_WAVE_WATCH_UNARMED"] == "1"
            lst_j = _json_prefix(_run(REG, "list", "--wave", "w2057p1", "--json", env=orch_env).stdout)
            assert lst_j["worker-agy"]["wake_route"] == "agy-passive"
        finally:
            proc.kill()
            proc.wait(timeout=5)


@requires_wave_tools
def test_agy_shared_ancestor_pid_distinct_conversations_cannot_overwrite_or_release(
    tmp_path: Path,
) -> None:
    env_a = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-alpha-1111",
        FLOW_WAVE_AGY_ANCESTOR_PID="65000",
        FLOW_WAVE_LIVE_PIDS="65000",
    )
    env_b = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-beta-2222",
        FLOW_WAVE_AGY_ANCESTOR_PID="65000",
        FLOW_WAVE_LIVE_PIDS="65000",
    )
    assert _run(REG, "register", "worker-shared", "--wave", "w2057p2", "--driver", "agy", env=env_a).returncode == 0

    # Distinct conversation sharing the SAME ancestor PID must NOT overwrite without --force.
    takeover = _run(REG, "register", "worker-shared", "--wave", "w2057p2", "--driver", "agy", env=env_b)
    assert takeover.returncode == 1, takeover.stdout + takeover.stderr
    assert "FLOW_WAVE: refused" in takeover.stdout

    # Distinct conversation sharing the SAME ancestor PID must NOT release owner's role.
    rel = _run(REG, "release", "worker-shared", "--wave", "w2057p2", env=env_b)
    assert rel.returncode == 1, rel.stdout + rel.stderr
    assert "FLOW_WAVE: refused" in rel.stdout

    # Original conversation CAN release its own role.
    rel_ok = _run(REG, "release", "worker-shared", "--wave", "w2057p2", env=env_a)
    assert rel_ok.returncode == 0 and "FLOW_WAVE: released" in rel_ok.stdout


@requires_wave_tools
def test_agy_mixed_env_disambiguation_verify_reconcile_takeover_and_invalid_inputs(
    tmp_path: Path,
) -> None:
    # 1. Mixed ANTIGRAVITY_CONVERSATION_ID + CODEX_THREAD_ID with --driver agy keeps ONLY AGY.
    mixed_agy = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-mixed-a",
        CODEX_THREAD_ID="thread-codex-999",
        FLOW_WAVE_AGY_ANCESTOR_PID="66000",
        FLOW_WAVE_LIVE_PIDS="66000:67000",
    )
    orch_env = _base_env(tmp_path, CLAUDE_PID="67000", FLOW_WAVE_LIVE_PIDS="66000:67000")
    reg = _run(REG, "register", "worker-mix", "--wave", "w2057p3", "--driver", "agy", env=mixed_agy)
    assert reg.returncode == 0, reg.stderr
    kv = _kv(reg.stdout, "FLOW_WAVE_")
    assert kv["FLOW_WAVE_AGY_CONVERSATION"] == "conv-mixed-a"
    assert kv["FLOW_WAVE_CODEX_THREAD"] == "-"
    assert kv["FLOW_WAVE_SOCKET"] == "agy:conv-mixed-a"

    # Mixed env WITHOUT disambiguating --driver refuses (exit 2) instead of recording both.
    ambig = _run(REG, "register", "worker-ambig", "--wave", "w2057p3", env=mixed_agy)
    assert ambig.returncode == 2, ambig.stdout + ambig.stderr
    assert "ambiguous mixed runtime environment" in ambig.stderr

    # Inherited CLAUDE_CODE_SESSION_ID does NOT bypass AGY watch --consume refusal.
    mixed_claude_agy = dict(mixed_agy, CLAUDE_CODE_SESSION_ID="claude-sess-xyz")
    refused_c = _run(
        MBOX, "watch", "--role", "worker-mix", "--wave", "w2057p3", "--timeout", "5", "--consume",
        env=mixed_claude_agy,
    )
    assert refused_c.returncode == 11, refused_c.stderr

    # 2. verify --from agy:conv-c reconciles agy_conversation so send notifies agy:conv-c.
    ver = _run(REG, "verify", "worker-mix", "--wave", "w2057p3", "--from", "agy:conv-corrected-c", env=orch_env)
    assert ver.returncode == 0 and "FLOW_WAVE: mismatch-corrected" in ver.stdout
    assert _kv(ver.stdout, "FLOW_WAVE_")["FLOW_WAVE_AGY_CONVERSATION"] == "conv-corrected-c"
    sent = _run(
        MBOX, "send", "--to", "worker-mix", "--from", "orchestrator", "--wave", "w2057p3",
        "--body", "Check corrected notify target", env=orch_env,
    )
    assert sent.returncode == 0, sent.stderr
    assert _kv(sent.stdout, "FLOW_MAILBOX_")["FLOW_MAILBOX_NOTIFY"] == "agy-passive"
    assert _kv(sent.stdout, "FLOW_MAILBOX_")["FLOW_MAILBOX_NOTIFY_THREAD"] == "agy:conv-corrected-c"

    # 3. Non-AGY takeover without --socket clears stale agy:<id> socket AND agy_conversation.
    dead_claude = _base_env(tmp_path, CLAUDE_PID="67000", FLOW_WAVE_LIVE_PIDS="67000")
    take = _run(REG, "register", "worker-mix", "--wave", "w2057p3", env=dead_claude)
    assert take.returncode == 0, take.stderr
    take_kv = _kv(take.stdout, "FLOW_WAVE_")
    assert take_kv["FLOW_WAVE_AGY_CONVERSATION"] == "-"
    assert take_kv["FLOW_WAVE_SOCKET"] == "unknown"

    # 4. Invalid ANTIGRAVITY_CONVERSATION_ID ('-', 'bad id') and invalid FLOW_WAVE_AGY_ANCESTOR_PID refused.
    for bad_conv in ("-", "--bad", "conv with space"):
        bad_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID=bad_conv, FLOW_WAVE_AGY_ANCESTOR_PID="66000")
        p_bad = _run(REG, "register", "worker-bad", "--wave", "w2057p3", "--driver", "agy", env=bad_env)
        assert p_bad.returncode == 2, f"{bad_conv!r}: {p_bad.stdout} {p_bad.stderr}"
        sa_bad = _run(REG, "self-address", env=bad_env)
        assert sa_bad.stdout.strip() == "unknown"

    for bad_pid in ("0", "-5", "abc", "012"):
        bad_penv = _base_env(
            tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-valid-1", FLOW_WAVE_AGY_ANCESTOR_PID=bad_pid
        )
        p_bp = _run(REG, "register", "worker-badpid", "--wave", "w2057p3", "--driver", "agy", env=bad_penv)
        assert p_bp.returncode == 2, f"{bad_pid!r}: {p_bp.stdout} {p_bp.stderr}"

    # 5. Unresolved AGY ancestry (reparented to PID 1, no agy ancestor) reports unknown/unresolved honestly.
    out_file = tmp_path / "orphan-reg.out"
    orphan_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-orphan-1")
    orphan_script = (
        "import os, subprocess\n"
        "if os.fork() > 0: os._exit(0)\n"
        "os.setsid()\n"
        "if os.fork() > 0: os._exit(0)\n"
        f"cmd = ['bash', {str(REG)!r}, 'register', 'worker-orphan', '--wave', 'w2057p3', '--driver', 'agy']\n"
        "p = subprocess.run(cmd, capture_output=True, text=True)\n"
        f"open({str(out_file)!r}, 'w').write(p.stdout + '\\n---ERR---\\n' + p.stderr + f'\\nRC={{p.returncode}}\\n')\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", orphan_script], env=orphan_env, check=True, timeout=10)
    deadline = time.monotonic() + 5.0
    while (not out_file.exists() or "RC=" not in out_file.read_text(encoding="utf-8")) and time.monotonic() < deadline:
        time.sleep(0.1)
    text = out_file.read_text(encoding="utf-8")
    assert "RC=0" in text, text
    assert "FLOW_WAVE_PID=-" in text, text
    assert "FLOW_WAVE_AGY_ANCESTRY=unresolved" in text, text
    assert "FLOW_WAVE_LIVENESS=unknown" in text, text
    assert "FLOW_WAVE_LIVENESS_BASIS=agy-ancestry-unresolved" in text, text


@requires_wave_tools
def test_agy_external_watch_consume_refused_for_unresolved_stale_and_released_roles(
    tmp_path: Path,
) -> None:
    # 1. Unresolved AGY role (pid=-, liveness=unknown) via double-forked orphan registration.
    out_file = tmp_path / "orphan-unresolved.out"
    orphan_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-unres-1")
    orphan_script = (
        "import os, subprocess\n"
        "if os.fork() > 0: os._exit(0)\n"
        "os.setsid()\n"
        "if os.fork() > 0: os._exit(0)\n"
        f"cmd = ['bash', {str(REG)!r}, 'register', 'worker-unres', '--wave', 'w2057p3a', '--driver', 'agy']\n"
        "p = subprocess.run(cmd, capture_output=True, text=True)\n"
        f"open({str(out_file)!r}, 'w').write(p.stdout + f'\\nRC={{p.returncode}}\\n')\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", orphan_script], env=orphan_env, check=True, timeout=10)
    deadline = time.monotonic() + 5.0
    while (
        not out_file.exists() or "RC=" not in out_file.read_text(encoding="utf-8")
    ) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert "RC=0" in out_file.read_text(encoding="utf-8")

    orch_env = _base_env(tmp_path, CLAUDE_PID="72000", FLOW_WAVE_LIVE_PIDS="72000")
    ref_unres = _run(
        MBOX, "watch", "--role", "worker-unres", "--wave", "w2057p3a", "--timeout", "5", "--consume",
        env=orch_env,
    )
    assert ref_unres.returncode == 11, ref_unres.stdout + ref_unres.stderr
    assert "FLOW_MAILBOX: refused" in ref_unres.stdout

    # 2. Stale AGY role (owner PID dead -> FLOW_WAVE: stale) is ALSO refused for watch --consume.
    agy_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-stale-rel-2",
        FLOW_WAVE_AGY_ANCESTOR_PID="72100",
        FLOW_WAVE_LIVE_PIDS="72100:72000",
    )
    assert _run(REG, "register", "worker-sr", "--wave", "w2057p3a", "--driver", "agy", env=agy_env).returncode == 0
    ref_stale = _run(
        MBOX, "watch", "--role", "worker-sr", "--wave", "w2057p3a", "--timeout", "5", "--consume",
        env=orch_env,
    )
    assert ref_stale.returncode == 11, ref_stale.stdout + ref_stale.stderr
    assert "FLOW_MAILBOX: refused" in ref_stale.stdout

    # 3. Released AGY role (FLOW_WAVE: released) is ALSO refused for watch --consume.
    assert _run(REG, "release", "worker-sr", "--wave", "w2057p3a", env=agy_env).returncode == 0
    ref_rel = _run(
        MBOX, "watch", "--role", "worker-sr", "--wave", "w2057p3a", "--timeout", "5", "--consume",
        env=orch_env,
    )
    assert ref_rel.returncode == 11, ref_rel.stdout + ref_rel.stderr
    assert "FLOW_MAILBOX: refused" in ref_rel.stdout


@requires_wave_tools
def test_agy_pre_armed_external_watch_consume_refuses_without_consuming_mail(
    tmp_path: Path,
) -> None:
    orch_env = _base_env(tmp_path, CLAUDE_PID="73000", FLOW_WAVE_LIVE_PIDS="73000:73100")
    agy_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-late-reg-1",
        FLOW_WAVE_AGY_ANCESTOR_PID="73100",
        FLOW_WAVE_LIVE_PIDS="73000:73100",
    )

    # Arm external watch --consume BEFORE worker-late registers as AGY.
    watcher = subprocess.Popen(
        [
            "bash", str(MBOX), "watch", "--role", "worker-late", "--wave", "w2057p3b",
            "--timeout", "15", "--interval", "1", "--consume",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=orch_env,
    )
    try:
        hb = tmp_path / "mbox" / "w2057p3b" / ".watch-worker-late"
        deadline = time.monotonic() + 5.0
        while not hb.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert hb.exists(), "pre-armed watch --consume did not stamp heartbeat"
        assert watcher.poll() is None, "pre-armed watch exited unexpectedly before mail"

        # Now register worker-late as AGY and send mail to it.
        reg = _run(REG, "register", "worker-late", "--wave", "w2057p3b", "--driver", "agy", env=agy_env)
        assert reg.returncode == 0, reg.stderr
        sent = _run(
            MBOX, "send", "--to", "worker-late", "--from", "orchestrator", "--wave", "w2057p3b",
            "--body", "Must NOT be consumed by pre-armed external watcher", env=orch_env,
        )
        assert sent.returncode == 0, sent.stderr

        out, err = watcher.communicate(timeout=10)
        assert watcher.returncode == 11, f"expected exit 11, got {watcher.returncode}\nout={out}\nerr={err}"
        assert "FLOW_MAILBOX: refused" in out

        # Mail must remain unread and unacked for the AGY worker.
        mb = _json_prefix(_run(MBOX, "list", "--wave", "w2057p3b", "--json", env=orch_env).stdout)
        box = next(b for b in mb["boxes"] if b["reader"] == "worker-late")
        assert box["rev"] == 1
        assert box["acked"] == 0
        assert box["unread"] == 1
    finally:
        if watcher.poll() is None:
            watcher.kill()
            watcher.wait(timeout=5)


@requires_wave_tools
def test_agy_mixed_runtime_disambiguation_and_release_ownership(tmp_path: Path) -> None:
    # 1. --driver codex:auto with BOTH CODEX_THREAD_ID and ANTIGRAVITY_CONVERSATION_ID
    #    must record ONLY Codex (never AGY session, never AGY ancestor PID, never agy: socket).
    codex_mixed = _base_env(
        tmp_path,
        CODEX_THREAD_ID="00000000-2057-7000-8000-00000000c0de",
        ANTIGRAVITY_CONVERSATION_ID="conv-inherited-1",
        FLOW_WAVE_AGY_ANCESTOR_PID="74100",
        CLAUDE_PID="74200",
        FLOW_WAVE_LIVE_PIDS="74100:74200",
    )
    reg_cx = _run(
        REG, "register", "worker-cx", "--wave", "w2057p3c", "--driver", "codex:auto", env=codex_mixed,
    )
    assert reg_cx.returncode == 0, reg_cx.stdout + reg_cx.stderr
    cx_kv = _kv(reg_cx.stdout, "FLOW_WAVE_")
    assert cx_kv["FLOW_WAVE_CODEX_THREAD"] == "00000000-2057-7000-8000-00000000c0de"
    assert cx_kv["FLOW_WAVE_AGY_CONVERSATION"] == "-"
    assert cx_kv["FLOW_WAVE_SESSION"] == "-"
    assert cx_kv["FLOW_WAVE_PID"] == "74200"
    assert cx_kv["FLOW_WAVE_SOCKET"] == "unknown"
    assert _run(REG, "release", "worker-cx", "--wave", "w2057p3c", env=codex_mixed).returncode == 0

    # 2. --driver flow:auto with BOTH CLAUDE_CODE_SESSION_ID and ANTIGRAVITY_CONVERSATION_ID
    #    must record ONLY Claude (never AGY session, never AGY ancestor PID, never agy: socket).
    claude_mixed = _base_env(
        tmp_path,
        CLAUDE_CODE_SESSION_ID="claude-sess-74",
        ANTIGRAVITY_CONVERSATION_ID="conv-inherited-2",
        FLOW_WAVE_AGY_ANCESTOR_PID="74100",
        CLAUDE_PID="74300",
        FLOW_WAVE_LIVE_PIDS="74100:74300",
    )
    reg_cl = _run(
        REG, "register", "worker-cl", "--wave", "w2057p3c", "--driver", "flow:auto", env=claude_mixed,
    )
    assert reg_cl.returncode == 0, reg_cl.stdout + reg_cl.stderr
    cl_kv = _kv(reg_cl.stdout, "FLOW_WAVE_")
    assert cl_kv["FLOW_WAVE_AGY_CONVERSATION"] == "-"
    assert cl_kv["FLOW_WAVE_CODEX_THREAD"] == "-"
    assert cl_kv["FLOW_WAVE_SESSION"] == "claude-sess-74"
    assert cl_kv["FLOW_WAVE_PID"] == "74300"
    assert cl_kv["FLOW_WAVE_SOCKET"] == "unknown"
    assert _run(REG, "release", "worker-cl", "--wave", "w2057p3c", env=claude_mixed).returncode == 0

    # 3. Without --driver, ANTIGRAVITY_CONVERSATION_ID mixed with CLAUDE_CODE_SESSION_ID
    #    or with BOTH CLAUDE_CODE_SESSION_ID and CODEX_THREAD_ID must refuse (exit 2).
    all_three = dict(claude_mixed, CODEX_THREAD_ID="00000000-2057-7000-8000-00000000c0de")
    for label, ambig_env in (("agy+claude", claude_mixed), ("agy+claude+codex", all_three)):
        amb = _run(REG, "register", f"worker-{label}", "--wave", "w2057p3c", env=ambig_env)
        assert amb.returncode == 2, f"{label}: {amb.stdout} {amb.stderr}"
        assert "ambiguous mixed runtime environment" in amb.stderr

    # 4. --driver agy with inherited CLAUDE_CODE_SESSION_ID records AGY ownership and
    #    can release cleanly, while Claude-only or other-AGY callers are refused.
    agy_mixed = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-owner-74",
        CLAUDE_CODE_SESSION_ID="claude-inherited-74",
        CODEX_THREAD_ID="00000000-2057-7000-8000-00000000c0de",
        FLOW_WAVE_AGY_ANCESTOR_PID="74400",
        CLAUDE_PID="74500",
        FLOW_WAVE_LIVE_PIDS="74400:74500",
    )
    reg_ag = _run(REG, "register", "worker-ag", "--wave", "w2057p3c", "--driver", "agy", env=agy_mixed)
    assert reg_ag.returncode == 0, reg_ag.stdout + reg_ag.stderr
    ag_kv = _kv(reg_ag.stdout, "FLOW_WAVE_")
    assert ag_kv["FLOW_WAVE_AGY_CONVERSATION"] == "conv-owner-74"
    assert ag_kv["FLOW_WAVE_CODEX_THREAD"] == "-"
    assert ag_kv["FLOW_WAVE_SESSION"] == "agy:conv-owner-74"
    assert ag_kv["FLOW_WAVE_PID"] == "74400"

    # Pure Claude caller with the SAME CLAUDE_CODE_SESSION_ID cannot release an AGY role.
    claude_only = _base_env(
        tmp_path,
        CLAUDE_CODE_SESSION_ID="claude-inherited-74",
        CLAUDE_PID="74500",
        FLOW_WAVE_LIVE_PIDS="74400:74500",
    )
    rel_cl = _run(REG, "release", "worker-ag", "--wave", "w2057p3c", env=claude_only)
    assert rel_cl.returncode == 1, rel_cl.stdout + rel_cl.stderr
    assert "FLOW_WAVE: refused" in rel_cl.stdout

    # Different AGY conversation sharing the same ancestor PID cannot release it.
    other_agy = dict(agy_mixed, ANTIGRAVITY_CONVERSATION_ID="conv-other-74")
    rel_other = _run(REG, "release", "worker-ag", "--wave", "w2057p3c", env=other_agy)
    assert rel_other.returncode == 1, rel_other.stdout + rel_other.stderr

    # Owning AGY conversation (still carrying inherited CLAUDE_CODE_SESSION_ID) CAN release.
    rel_ok = _run(REG, "release", "worker-ag", "--wave", "w2057p3c", env=agy_mixed)
    assert rel_ok.returncode == 0, rel_ok.stdout + rel_ok.stderr
    assert "FLOW_WAVE: released" in rel_ok.stdout


@requires_wave_tools
def test_agy_driver_requires_non_empty_valid_conversation_id(tmp_path: Path) -> None:
    # --driver agy MUST refuse unset, empty, whitespace, or malformed ANTIGRAVITY_CONVERSATION_ID.
    unset_env = _base_env(tmp_path, CLAUDE_PID="75000", FLOW_WAVE_LIVE_PIDS="75000")
    p_unset = _run(REG, "register", "worker-unset", "--wave", "w2057p3d", "--driver", "agy", env=unset_env)
    assert p_unset.returncode == 2, p_unset.stdout + p_unset.stderr
    assert "ANTIGRAVITY_CONVERSATION_ID" in p_unset.stderr

    for bad_val in ("", "   ", "-"):
        bad_env = _base_env(
            tmp_path,
            ANTIGRAVITY_CONVERSATION_ID=bad_val,
            FLOW_WAVE_AGY_ANCESTOR_PID="75000",
            FLOW_WAVE_LIVE_PIDS="75000",
        )
        p_bad = _run(REG, "register", "worker-empty", "--wave", "w2057p3d", "--driver", "agy", env=bad_env)
        assert p_bad.returncode == 2, f"{bad_val!r}: {p_bad.stdout} {p_bad.stderr}"
        assert "ANTIGRAVITY_CONVERSATION_ID" in p_bad.stderr


@requires_wave_tools
def test_agy_watch_consume_fails_closed_on_unreadable_registry(tmp_path: Path) -> None:
    # (a) Arm-time: corrupt registry.json must fail closed (exit 11) and leave mail unacked.
    orch_env = _base_env(tmp_path, CLAUDE_PID="76000", FLOW_WAVE_LIVE_PIDS="76000")
    reg_dir = tmp_path / "reg"
    reg_dir.mkdir(parents=True, exist_ok=True)
    (reg_dir / "registry.json").write_text("{ not valid json", encoding="utf-8")

    sent = _run(
        MBOX, "send", "--to", "worker-corrupt", "--from", "orchestrator", "--wave", "w2057p4a",
        "--body", "Keep unread on corrupt registry", env=orch_env,
    )
    assert sent.returncode == 0, sent.stderr

    refused = _run(
        MBOX, "watch", "--role", "worker-corrupt", "--wave", "w2057p4a", "--timeout", "5", "--consume",
        env=orch_env,
    )
    assert refused.returncode == 11, refused.stdout + refused.stderr
    assert "FLOW_MAILBOX: refused" in refused.stdout
    assert "failing closed" in refused.stderr
    mb = _json_prefix(_run(MBOX, "list", "--wave", "w2057p4a", "--json", env=orch_env).stdout)
    box = next(b for b in mb["boxes"] if b["reader"] == "worker-corrupt")
    assert box["acked"] == 0 and box["unread"] == 1

    # (b) Pre-drain: arm watch --consume while registry is valid/free, then corrupt registry
    #     before mail arrives -> watcher must refuse (exit 11) without consuming/acking mail.
    reg_dir_b = tmp_path / "reg-b"
    orch_b = _base_env(
        tmp_path,
        FLOW_WAVE_REGISTRY_DIR=str(reg_dir_b),
        FLOW_WAVE_MAILBOX_DIR=str(tmp_path / "mbox-b"),
        CLAUDE_PID="76001",
        FLOW_WAVE_LIVE_PIDS="76001",
    )
    watcher = subprocess.Popen(
        [
            "bash", str(MBOX), "watch", "--role", "worker-corrupt-late", "--wave", "w2057p4b",
            "--timeout", "15", "--interval", "1", "--consume",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=orch_b,
    )
    try:
        hb = tmp_path / "mbox-b" / "w2057p4b" / ".watch-worker-corrupt-late"
        deadline = time.monotonic() + 5.0
        while not hb.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert hb.exists(), "pre-armed watch did not stamp heartbeat"
        reg_dir_b.mkdir(parents=True, exist_ok=True)
        (reg_dir_b / "registry.json").write_text("{ corrupt later", encoding="utf-8")
        assert _run(
            MBOX, "send", "--to", "worker-corrupt-late", "--from", "orchestrator", "--wave", "w2057p4b",
            "--body", "Must stay unread when registry corrupts mid-watch", env=orch_b,
        ).returncode == 0
        out, err = watcher.communicate(timeout=10)
        assert watcher.returncode == 11, f"rc={watcher.returncode}\nout={out}\nerr={err}"
        assert "FLOW_MAILBOX: refused" in out
        assert "failing closed" in err
        mb_b = _json_prefix(_run(MBOX, "list", "--wave", "w2057p4b", "--json", env=orch_b).stdout)
        box_b = next(b for b in mb_b["boxes"] if b["reader"] == "worker-corrupt-late")
        assert box_b["acked"] == 0 and box_b["unread"] == 1
    finally:
        if watcher.poll() is None:
            watcher.kill()
            watcher.wait(timeout=5)


@requires_wave_tools
def test_agy_non_agy_codex_register_sharing_host_pid_cannot_overwrite_live_agy(
    tmp_path: Path,
) -> None:
    agy_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-live-pid-76",
        FLOW_WAVE_AGY_ANCESTOR_PID="76100",
        FLOW_WAVE_LIVE_PIDS="76100:76200",
    )
    assert _run(REG, "register", "worker-pid", "--wave", "w2057p4c", "--driver", "agy", env=agy_env).returncode == 0

    # Codex caller sharing the exact same host+PID (SELF_SESSION=-) must NOT overwrite without --force.
    codex_same_pid = _base_env(
        tmp_path,
        CODEX_THREAD_ID="00000000-2057-7000-8000-00000000c0de",
        CLAUDE_PID="76100",
        FLOW_WAVE_LIVE_PIDS="76100:76200",
    )
    overwrite = _run(
        REG, "register", "worker-pid", "--wave", "w2057p4c", "--driver", "codex:auto", env=codex_same_pid,
    )
    assert overwrite.returncode == 1, overwrite.stdout + overwrite.stderr
    assert "FLOW_WAVE: refused" in overwrite.stdout

    # Reverse: live Codex registration on PID 76200 must NOT be overwritten by an AGY caller sharing PID 76200.
    codex_owner = _base_env(
        tmp_path,
        CODEX_THREAD_ID="00000000-2057-7000-8000-00000000c0df",
        CLAUDE_PID="76200",
        FLOW_WAVE_LIVE_PIDS="76100:76200",
    )
    assert _run(
        REG, "register", "worker-cx-live", "--wave", "w2057p4c", "--driver", "codex:auto", env=codex_owner,
    ).returncode == 0
    agy_same_pid = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-other-76",
        FLOW_WAVE_AGY_ANCESTOR_PID="76200",
        FLOW_WAVE_LIVE_PIDS="76100:76200",
    )
    rev_overwrite = _run(
        REG, "register", "worker-cx-live", "--wave", "w2057p4c", "--driver", "agy", env=agy_same_pid,
    )
    assert rev_overwrite.returncode == 1, rev_overwrite.stdout + rev_overwrite.stderr
    assert "FLOW_WAVE: refused" in rev_overwrite.stdout


@requires_wave_tools
def test_claude_takeover_after_agy_release_clears_driver_and_allows_watch_consume(
    tmp_path: Path,
) -> None:
    agy_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-rel-77",
        FLOW_WAVE_AGY_ANCESTOR_PID="77100",
        FLOW_WAVE_LIVE_PIDS="77100:77200",
    )
    claude_env = _base_env(
        tmp_path,
        CLAUDE_CODE_SESSION_ID="claude-sess-77",
        CLAUDE_PID="77200",
        FLOW_WAVE_LIVE_PIDS="77100:77200",
    )
    assert _run(REG, "register", "worker-hand", "--wave", "w2057p4d", "--driver", "agy", env=agy_env).returncode == 0
    assert _run(REG, "release", "worker-hand", "--wave", "w2057p4d", env=agy_env).returncode == 0

    # Claude takes over the released AGY role WITHOUT passing --driver.
    take = _run(REG, "register", "worker-hand", "--wave", "w2057p4d", env=claude_env)
    assert take.returncode == 0, take.stdout + take.stderr
    take_kv = _kv(take.stdout, "FLOW_WAVE_")
    assert take_kv["FLOW_WAVE_DRIVER"] == "-"
    assert take_kv["FLOW_WAVE_AGY_CONVERSATION"] == "-"
    assert not take_kv["FLOW_WAVE_SOCKET"].startswith("agy:")

    # Legitimate Claude watch --consume on the taken-over role must succeed and consume mail.
    assert _run(
        MBOX, "send", "--to", "worker-hand", "--from", "orchestrator", "--wave", "w2057p4d",
        "--body", "Claude takeover mail", env=claude_env,
    ).returncode == 0
    consumed = _run(
        MBOX, "watch", "--role", "worker-hand", "--wave", "w2057p4d", "--timeout", "5", "--consume",
        env=claude_env,
    )
    assert consumed.returncode == 0, consumed.stdout + consumed.stderr
    assert "Claude takeover mail" in consumed.stdout
    assert "FLOW_MAILBOX: mail" in consumed.stdout


@requires_wave_tools
def test_agy_contradictory_explicit_driver_and_socket_pairs_refused(tmp_path: Path) -> None:
    claude_env = _base_env(
        tmp_path, CLAUDE_CODE_SESSION_ID="claude-78", CLAUDE_PID="78000", FLOW_WAVE_LIVE_PIDS="78000"
    )
    codex_env = _base_env(
        tmp_path,
        CODEX_THREAD_ID="00000000-2057-7000-8000-00000000c0e0",
        CLAUDE_PID="78001",
        FLOW_WAVE_LIVE_PIDS="78001",
    )
    agy_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-match-78",
        FLOW_WAVE_AGY_ANCESTOR_PID="78002",
        FLOW_WAVE_LIVE_PIDS="78002",
    )

    for label, drv, sock, env in (
        ("flow+agy-sock", "flow:auto", "agy:conv-a", claude_env),
        ("codex+agy-sock", "codex:auto", "agy:conv-a", codex_env),
        ("agy+uds-sock", "agy", "uds:/tmp/not-agy.sock", agy_env),
        ("agy+wrong-agy-sock", "agy", "agy:conv-different-78", agy_env),
    ):
        res = _run(
            REG, "register", f"worker-{label}", "--wave", "w2057p4e",
            "--driver", drv, "--socket", sock, env=env,
        )
        assert res.returncode == 2, f"{label}: rc={res.returncode}\nout={res.stdout}\nerr={res.stderr}"
        assert "contradictory --driver" in res.stderr

    # Matching --driver agy + --socket agy:<same-conv> succeeds cleanly.
    ok = _run(
        REG, "register", "worker-agy-ok", "--wave", "w2057p4e",
        "--driver", "agy", "--socket", "agy:conv-match-78", env=agy_env,
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert _kv(ok.stdout, "FLOW_WAVE_")["FLOW_WAVE_SOCKET"] == "agy:conv-match-78"


@requires_wave_tools
def test_agy_caller_sharing_codex_pid_cannot_release_live_codex_role(tmp_path: Path) -> None:
    codex_thread = "00000000-2057-7000-8000-00000000c0f1"
    codex_owner = _base_env(
        tmp_path,
        CODEX_THREAD_ID=codex_thread,
        CLAUDE_PID="79000",
        FLOW_WAVE_LIVE_PIDS="79000",
    )
    assert _run(
        REG, "register", "worker-cx-rel", "--wave", "w2057p5a", "--driver", "codex:auto", env=codex_owner,
    ).returncode == 0

    # Pure AGY caller sharing the exact same host+PID must NOT release the live Codex role without --force.
    agy_same_pid = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-agy-79",
        CLAUDE_PID="79000",
        FLOW_WAVE_AGY_ANCESTOR_PID="79000",
        FLOW_WAVE_LIVE_PIDS="79000",
    )
    rel_refused = _run(REG, "release", "worker-cx-rel", "--wave", "w2057p5a", env=agy_same_pid)
    assert rel_refused.returncode == 1, rel_refused.stdout + rel_refused.stderr
    assert "FLOW_WAVE: refused" in rel_refused.stdout

    # Legitimate mixed-runtime Codex owner (matching CODEX_THREAD_ID + inherited AGY var) CAN release.
    mixed_codex_owner = dict(codex_owner, ANTIGRAVITY_CONVERSATION_ID="conv-inherited-79")
    rel_ok = _run(REG, "release", "worker-cx-rel", "--wave", "w2057p5a", env=mixed_codex_owner)
    assert rel_ok.returncode == 0, rel_ok.stdout + rel_ok.stderr
    assert "FLOW_WAVE: released" in rel_ok.stdout


@requires_wave_tools
def test_agy_watch_consume_fails_closed_on_incomplete_or_contradictory_registry_output(
    tmp_path: Path,
) -> None:
    fake_dir = tmp_path / "fake-scripts"
    fake_dir.mkdir()
    fake_mbox = fake_dir / "flow-wave-mailbox.sh"
    fake_reg = fake_dir / "flow-wave-registry.sh"
    shutil.copy2(MBOX, fake_mbox)

    # (a) Incomplete `listed` (only FLOW_WAVE: listed, exit 0) and (b) contradictory `error` + `free`
    #     must both fail closed (exit 11) at arm time without acking unread mail.
    for label, stub_body in (
        ("incomplete-listed", "#!/usr/bin/env bash\nprintf 'FLOW_WAVE: listed\\n'\nexit 0\n"),
        (
            "contradictory-verdicts",
            "#!/usr/bin/env bash\nprintf 'FLOW_WAVE_WAVE=w2057p5b\\nFLOW_WAVE_ROLE=worker-stub\\n"
            "FLOW_WAVE: error\\nFLOW_WAVE: free\\n'\nexit 0\n",
        ),
    ):
        fake_reg.write_text(stub_body, encoding="utf-8")
        fake_reg.chmod(0o755)
        env = _base_env(
            tmp_path,
            FLOW_WAVE_MAILBOX_DIR=str(tmp_path / f"mbox-{label}"),
            CLAUDE_PID="79100",
            FLOW_WAVE_LIVE_PIDS="79100",
        )
        assert _run(
            MBOX, "send", "--to", "worker-stub", "--from", "orchestrator", "--wave", "w2057p5b",
            "--body", f"Keep unread for {label}", env=env,
        ).returncode == 0
        res = _run(
            fake_mbox, "watch", "--role", "worker-stub", "--wave", "w2057p5b",
            "--timeout", "5", "--consume", env=env,
        )
        assert res.returncode == 11, f"{label}: rc={res.returncode}\nout={res.stdout}\nerr={res.stderr}"
        assert "FLOW_MAILBOX: refused" in res.stdout
        mb = _json_prefix(_run(MBOX, "list", "--wave", "w2057p5b", "--json", env=env).stdout)
        box = next(b for b in mb["boxes"] if b["reader"] == "worker-stub")
        assert box["acked"] == 0 and box["unread"] == 1

    # (c) Valid initial `free` lookup followed by incomplete `listed` right before draining
    #     must fail closed (exit 11) and leave mail unread/unacked.
    counter_file = tmp_path / "stub-count"
    fake_reg.write_text(
        "#!/usr/bin/env bash\n"
        f"cfile={str(counter_file)!r}\n"
        "n=0\n"
        "[ -f \"$cfile\" ] && n=$(cat \"$cfile\")\n"
        "n=$((n + 1))\n"
        "printf '%s' \"$n\" > \"$cfile\"\n"
        "if [ \"$n\" -eq 1 ]; then\n"
        "  printf 'FLOW_WAVE_WAVE=w2057p5c\\nFLOW_WAVE_ROLE=worker-race\\n"
        "FLOW_WAVE_SOCKET=-\\nFLOW_WAVE_AGY_CONVERSATION=-\\nFLOW_WAVE: free\\n'\n"
        "  exit 0\n"
        "fi\n"
        "printf 'FLOW_WAVE: listed\\n'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_reg.chmod(0o755)
    env_c = _base_env(
        tmp_path,
        FLOW_WAVE_MAILBOX_DIR=str(tmp_path / "mbox-race"),
        CLAUDE_PID="79101",
        FLOW_WAVE_LIVE_PIDS="79101",
    )
    watcher = subprocess.Popen(
        [
            "bash", str(fake_mbox), "watch", "--role", "worker-race", "--wave", "w2057p5c",
            "--timeout", "15", "--interval", "1", "--consume",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env_c,
    )
    try:
        hb = tmp_path / "mbox-race" / "w2057p5c" / ".watch-worker-race"
        deadline = time.monotonic() + 5.0
        while not hb.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert hb.exists(), "pre-armed watch did not stamp heartbeat"
        assert _run(
            MBOX, "send", "--to", "worker-race", "--from", "orchestrator", "--wave", "w2057p5c",
            "--body", "Must stay unread on incomplete pre-drain lookup", env=env_c,
        ).returncode == 0
        out, err = watcher.communicate(timeout=10)
        assert watcher.returncode == 11, f"rc={watcher.returncode}\nout={out}\nerr={err}"
        assert "FLOW_MAILBOX: refused" in out
        mb_c = _json_prefix(_run(MBOX, "list", "--wave", "w2057p5c", "--json", env=env_c).stdout)
        box_c = next(b for b in mb_c["boxes"] if b["reader"] == "worker-race")
        assert box_c["acked"] == 0 and box_c["unread"] == 1
    finally:
        if watcher.poll() is None:
            watcher.kill()
            watcher.wait(timeout=5)


@requires_wave_tools
def test_claude_takeover_clears_whitespace_variant_agy_drivers_and_allows_watch_consume(
    tmp_path: Path,
) -> None:
    for idx, drv_variant in enumerate(("agy\t(annotation)", "  /agy:auto (model)")):
        wave = f"w2057p5d{idx}"
        agy_env = _base_env(
            tmp_path,
            ANTIGRAVITY_CONVERSATION_ID=f"conv-ws-{idx}",
            FLOW_WAVE_AGY_ANCESTOR_PID="79200",
            FLOW_WAVE_LIVE_PIDS="79200:79201",
        )
        claude_env = _base_env(
            tmp_path,
            CLAUDE_CODE_SESSION_ID=f"claude-ws-{idx}",
            CLAUDE_PID="79201",
            FLOW_WAVE_LIVE_PIDS="79200:79201",
        )
        reg_a = _run(REG, "register", "worker-ws", "--wave", wave, "--driver", drv_variant, env=agy_env)
        assert reg_a.returncode == 0, reg_a.stdout + reg_a.stderr
        assert _run(REG, "release", "worker-ws", "--wave", wave, env=agy_env).returncode == 0

        take = _run(REG, "register", "worker-ws", "--wave", wave, env=claude_env)
        assert take.returncode == 0, take.stdout + take.stderr
        assert _kv(take.stdout, "FLOW_WAVE_")["FLOW_WAVE_DRIVER"] == "-", f"{drv_variant!r}: {take.stdout}"

        assert _run(
            MBOX, "send", "--to", "worker-ws", "--from", "orchestrator", "--wave", wave,
            "--body", f"Claude takeover mail {idx}", env=claude_env,
        ).returncode == 0
        consumed = _run(
            MBOX, "watch", "--role", "worker-ws", "--wave", wave, "--timeout", "5", "--consume",
            env=claude_env,
        )
        assert consumed.returncode == 0, f"{drv_variant!r}: {consumed.stdout}\n{consumed.stderr}"
        assert f"Claude takeover mail {idx}" in consumed.stdout


@requires_wave_tools
def test_agy_watch_consume_rejects_contradictory_free_empty_verdict_and_whitespace_fields(
    tmp_path: Path,
) -> None:
    fake_dir = tmp_path / "fake-scripts-p6"
    fake_dir.mkdir()
    fake_mbox = fake_dir / "flow-wave-mailbox.sh"
    fake_reg = fake_dir / "flow-wave-registry.sh"
    shutil.copy2(MBOX, fake_mbox)

    cases = (
        (
            "free-with-agy-meta",
            "#!/usr/bin/env bash\n"
            "printf 'FLOW_WAVE_WAVE=w2057p6a\\nFLOW_WAVE_ROLE=worker-p6\\n"
            "FLOW_WAVE_SOCKET=agy:conv-leak\\nFLOW_WAVE_DRIVER=agy\\n"
            "FLOW_WAVE_AGY_CONVERSATION=conv-leak\\nFLOW_WAVE: free\\n'\nexit 0\n",
        ),
        (
            "listed-plus-empty-verdict",
            "#!/usr/bin/env bash\n"
            "printf 'FLOW_WAVE_WAVE=w2057p6a\\nFLOW_WAVE_ROLE=worker-p6\\n"
            "FLOW_WAVE_SOCKET=uds:/tmp/x.sock\\nFLOW_WAVE_DRIVER=-\\n"
            "FLOW_WAVE_AGY_CONVERSATION=-\\nFLOW_WAVE: listed\\nFLOW_WAVE: \\n'\nexit 0\n",
        ),
        (
            "listed-whitespace-driver",
            "#!/usr/bin/env bash\n"
            "printf 'FLOW_WAVE_WAVE=w2057p6a\\nFLOW_WAVE_ROLE=worker-p6\\n"
            "FLOW_WAVE_SOCKET=uds:/tmp/x.sock\\nFLOW_WAVE_DRIVER=   \\n"
            "FLOW_WAVE_AGY_CONVERSATION=-\\nFLOW_WAVE: listed\\n'\nexit 0\n",
        ),
        (
            "listed-whitespace-socket",
            "#!/usr/bin/env bash\n"
            "printf 'FLOW_WAVE_WAVE=w2057p6a\\nFLOW_WAVE_ROLE=worker-p6\\n"
            "FLOW_WAVE_SOCKET= \\t \\nFLOW_WAVE_DRIVER=-\\n"
            "FLOW_WAVE_AGY_CONVERSATION=-\\nFLOW_WAVE: listed\\n'\nexit 0\n",
        ),
    )
    for label, stub_body in cases:
        fake_reg.write_text(stub_body, encoding="utf-8")
        fake_reg.chmod(0o755)
        env = _base_env(
            tmp_path,
            FLOW_WAVE_MAILBOX_DIR=str(tmp_path / f"mbox-{label}"),
            CLAUDE_PID="80100",
            FLOW_WAVE_LIVE_PIDS="80100",
        )
        assert _run(
            MBOX, "send", "--to", "worker-p6", "--from", "orchestrator", "--wave", "w2057p6a",
            "--body", f"Unread payload for {label}", env=env,
        ).returncode == 0
        res = _run(
            fake_mbox, "watch", "--role", "worker-p6", "--wave", "w2057p6a",
            "--timeout", "5", "--consume", env=env,
        )
        assert res.returncode == 11, f"{label}: rc={res.returncode}\nout={res.stdout}\nerr={res.stderr}"
        assert "FLOW_MAILBOX: refused" in res.stdout
        mb = _json_prefix(_run(MBOX, "list", "--wave", "w2057p6a", "--json", env=env).stdout)
        box = next(b for b in mb["boxes"] if b["reader"] == "worker-p6")
        assert box["acked"] == 0 and box["unread"] == 1

    # Also test pre-drain contradictory `free` + AGY metadata after a clean initial `free`.
    cfile = tmp_path / "p6-count"
    fake_reg.write_text(
        "#!/usr/bin/env bash\n"
        f"cfile={str(cfile)!r}\n"
        "n=0\n[ -f \"$cfile\" ] && n=$(cat \"$cfile\")\n"
        "n=$((n + 1)); printf '%s' \"$n\" > \"$cfile\"\n"
        "if [ \"$n\" -eq 1 ]; then\n"
        "  printf 'FLOW_WAVE_WAVE=w2057p6b\\nFLOW_WAVE_ROLE=worker-p6r\\n"
        "FLOW_WAVE_SOCKET=-\\nFLOW_WAVE_AGY_CONVERSATION=-\\nFLOW_WAVE: free\\n'\n"
        "  exit 0\n"
        "fi\n"
        "printf 'FLOW_WAVE_WAVE=w2057p6b\\nFLOW_WAVE_ROLE=worker-p6r\\n"
        "FLOW_WAVE_SOCKET=agy:conv-race\\nFLOW_WAVE_DRIVER=agy\\n"
        "FLOW_WAVE_AGY_CONVERSATION=conv-race\\nFLOW_WAVE: free\\n'\nexit 0\n",
        encoding="utf-8",
    )
    fake_reg.chmod(0o755)
    env_r = _base_env(
        tmp_path,
        FLOW_WAVE_MAILBOX_DIR=str(tmp_path / "mbox-p6-race"),
        CLAUDE_PID="80101",
        FLOW_WAVE_LIVE_PIDS="80101",
    )
    watcher = subprocess.Popen(
        [
            "bash", str(fake_mbox), "watch", "--role", "worker-p6r", "--wave", "w2057p6b",
            "--timeout", "15", "--interval", "1", "--consume",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env_r,
    )
    try:
        hb = tmp_path / "mbox-p6-race" / "w2057p6b" / ".watch-worker-p6r"
        deadline = time.monotonic() + 5.0
        while not hb.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert hb.exists(), "pre-armed watch did not stamp heartbeat"
        assert _run(
            MBOX, "send", "--to", "worker-p6r", "--from", "orchestrator", "--wave", "w2057p6b",
            "--body", "Must stay unread on contradictory pre-drain free", env=env_r,
        ).returncode == 0
        out, err = watcher.communicate(timeout=10)
        assert watcher.returncode == 11, f"rc={watcher.returncode}\nout={out}\nerr={err}"
        assert "FLOW_MAILBOX: refused" in out
        mb_r = _json_prefix(_run(MBOX, "list", "--wave", "w2057p6b", "--json", env=env_r).stdout)
        box_r = next(b for b in mb_r["boxes"] if b["reader"] == "worker-p6r")
        assert box_r["acked"] == 0 and box_r["unread"] == 1
    finally:
        if watcher.poll() is None:
            watcher.kill()
            watcher.wait(timeout=5)


@requires_wave_tools
def test_agy_malformed_or_whitespace_env_var_cannot_release_live_non_agy_roles(
    tmp_path: Path,
) -> None:
    codex_env = _base_env(
        tmp_path,
        CODEX_THREAD_ID="00000000-2057-7000-8000-00000000c0f9",
        CLAUDE_PID="80200",
        FLOW_WAVE_LIVE_PIDS="80200:80201",
    )
    claude_env = _base_env(
        tmp_path,
        CLAUDE_CODE_SESSION_ID="claude-live-80",
        CLAUDE_PID="80201",
        FLOW_WAVE_LIVE_PIDS="80200:80201",
    )
    assert _run(
        REG, "register", "worker-cx-live", "--wave", "w2057p6c", "--driver", "codex:auto", env=codex_env,
    ).returncode == 0
    assert _run(
        REG, "register", "worker-cl-live", "--wave", "w2057p6c", "--driver", "flow:auto", env=claude_env,
    ).returncode == 0

    # Present-but-malformed/whitespace/empty ANTIGRAVITY_CONVERSATION_ID sharing exact host+PID
    # must NEVER fall through to PID-based release ownership without --force.
    for bad_conv in ("   ", "--bad", "bad id", ""):
        bad_cx = _base_env(
            tmp_path,
            ANTIGRAVITY_CONVERSATION_ID=bad_conv,
            CLAUDE_PID="80200",
            FLOW_WAVE_LIVE_PIDS="80200:80201",
        )
        r_cx = _run(REG, "release", "worker-cx-live", "--wave", "w2057p6c", env=bad_cx)
        assert r_cx.returncode == 1, f"codex {bad_conv!r}: {r_cx.stdout}\n{r_cx.stderr}"
        assert "FLOW_WAVE: refused" in r_cx.stdout

        bad_cl = _base_env(
            tmp_path,
            ANTIGRAVITY_CONVERSATION_ID=bad_conv,
            CLAUDE_PID="80201",
            FLOW_WAVE_LIVE_PIDS="80200:80201",
        )
        r_cl = _run(REG, "release", "worker-cl-live", "--wave", "w2057p6c", env=bad_cl)
        assert r_cl.returncode == 1, f"claude {bad_conv!r}: {r_cl.stdout}\n{r_cl.stderr}"
        assert "FLOW_WAVE: refused" in r_cl.stdout


@requires_wave_tools
def test_dash_prefixed_role_works_across_escalate_and_supervise_release(tmp_path: Path) -> None:
    # 1. registry_socket_for (`escalate`) must resolve a registered `--peek` role via `--`.
    home = tmp_path / "home-dash"
    (home / ".claude" / "sessions").mkdir(parents=True, exist_ok=True)
    sock = "/run/fake/81234.sock"
    (home / ".claude" / "sessions" / "81234.json").write_text(
        json.dumps({"name": "dash-peer", "messagingSocketPath": sock}), encoding="utf-8"
    )
    env = _base_env(
        tmp_path,
        HOME=str(home),
        CLAUDE_PID="81234",
        FLOW_WAVE_LIVE_PIDS="81234",
    )
    reg = _run(REG, "register", "--wave", "w2057dash", "--socket", f"uds:{sock}", "--", "--peek", env=env)
    assert reg.returncode == 0, reg.stdout + reg.stderr
    sent = _run(
        MBOX, "send", "--to", "orchestrator", "--from", "w1", "--wave", "w2057dash",
        "--body", "Escalation check for --peek target", env=env,
    )
    assert sent.returncode == 0, sent.stderr
    esc_env = dict(env, FLOW_WAVE_NOW=str(int(time.time()) + 99999))
    esc = _run(MBOX, "escalate", "--role", "w1", "--to", "--peek", "--wave", "w2057dash", env=esc_env)
    assert esc.returncode == 0, esc.stdout + esc.stderr
    assert "FLOW_MAILBOX_ESCALATE=fire" in esc.stdout
    assert "dash-peer" in esc.stdout

    # 2. Supervisor release lookup must see `FLOW_WAVE_LIVENESS=released` for `--peek` via `--`
    #    and exit cleanly once `--peek` is released.
    sup_env = _base_env(
        tmp_path,
        HOME=str(home),
        FLOW_WAVE_REGISTRY_DIR=str(tmp_path / "reg-sup"),
        FLOW_WAVE_MAILBOX_DIR=str(tmp_path / "mbox-sup"),
        CLAUDE_PID="81235",
        FLOW_WAVE_LIVE_PIDS="81235",
        FLOW_WAVE_SUPERVISE_BACKOFF_BASE="1",
        FLOW_WAVE_SUPERVISE_BACKOFF_CAP="1",
    )
    assert _run(REG, "register", "--wave", "w2057sup", "--", "--peek", env=sup_env).returncode == 0
    sup = _run(
        MBOX, "supervise", "--role", "--peek", "--wave", "w2057sup",
        "--timeout", "1", "--interval", "1", env=sup_env,
    )
    assert sup.returncode == 0, sup.stdout + sup.stderr
    pidfile = tmp_path / "mbox-sup" / "w2057sup" / ".supervise---peek.pid"
    deadline = time.monotonic() + 5.0
    while not pidfile.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert pidfile.exists(), "supervisor did not create pidfile"
    sup_pid = int(pidfile.read_text(encoding="utf-8").strip())
    try:
        rel = _run(REG, "release", "--wave", "w2057sup", "--", "--peek", env=sup_env)
        assert rel.returncode == 0 and "FLOW_WAVE: released" in rel.stdout, rel.stdout + rel.stderr
        exited = False
        end = time.monotonic() + 10.0
        while time.monotonic() < end:
            if not pid_alive(sup_pid):
                exited = True
                break
            time.sleep(0.15)
        assert exited, f"supervisor (pid {sup_pid}) did not exit after releasing --peek role"
    finally:
        if pid_alive(sup_pid):
            kill_supervise_daemon(sup_pid)


def _run_orphan_cmd(tmp_path: Path, name: str, cmd: list[str], env: dict[str, str]) -> tuple[int, str, str]:
    """Run cmd reparented to PID 1 so no live `agy` process is in its ancestry."""
    out_file = tmp_path / f"{name}.json"
    script = (
        "import json, os, subprocess\n"
        "if os.fork() > 0: os._exit(0)\n"
        "os.setsid()\n"
        "if os.fork() > 0: os._exit(0)\n"
        f"p = subprocess.run({cmd!r}, capture_output=True, text=True)\n"
        f"tmp = {str(out_file) + '.tmp'!r}\n"
        "open(tmp, 'w').write(json.dumps({'rc': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr}))\n"
        f"os.replace(tmp, {str(out_file)!r})\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", script], env=env, check=True, timeout=10)
    deadline = time.monotonic() + 5.0
    while not out_file.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert out_file.exists(), f"orphan helper {name} did not finish"
    data = json.loads(out_file.read_text(encoding="utf-8"))
    return int(data["rc"]), str(data["stdout"]), str(data["stderr"])


_REAL_AGY_LOOP = (
    "import json, subprocess, sys\n"
    "for line in sys.stdin:\n"
    "    req = json.loads(line)\n"
    "    p = subprocess.run(req['cmd'], env=req['env'], capture_output=True, text=True)\n"
    "    sys.stdout.write(json.dumps({'rc': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr}) + '\\n')\n"
    "    sys.stdout.flush()\n"
)


class _RealAgyHost:
    """Spawn a real process whose /proc/<pid>/comm is 'agy' and run child commands under it."""

    def __init__(self, tmp_path: Path, name: str) -> None:
        bin_dir = tmp_path / f"real-agy-{name}"
        bin_dir.mkdir(parents=True, exist_ok=True)
        self._exe = bin_dir / "agy"
        if not self._exe.exists():
            os.symlink(sys.executable, self._exe)
        self._proc: subprocess.Popen[str] | None = None

    def __enter__(self) -> _RealAgyHost:
        self._proc = subprocess.Popen(
            [str(self._exe), "-c", _REAL_AGY_LOOP],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._proc is not None:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=5)
            self._proc = None

    @property
    def pid(self) -> int:
        assert self._proc is not None
        return self._proc.pid

    def run(self, script: Path, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return self._exec(["bash", str(script), *args], env=env)

    def run_bash(self, code: str, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
        return self._exec(["bash", "-c", code, "_", *args], env=env)

    def _exec(self, cmd: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        assert self._proc is not None and self._proc.stdin is not None and self._proc.stdout is not None
        self._proc.stdin.write(json.dumps({"cmd": cmd, "env": env}) + "\n")
        self._proc.stdin.flush()
        raw = self._proc.stdout.readline()
        assert raw, "real agy host exited unexpectedly"
        res = json.loads(raw)
        return subprocess.CompletedProcess(cmd, int(res["rc"]), str(res["stdout"]), str(res["stderr"]))


requires_proc = pytest.mark.skipif(not Path("/proc/self/comm").is_file(), reason="requires Linux /proc")


@pytest.fixture
def _agy_cross_process_pair(tmp_path: Path):
    """Shared two-host AGY fixture for #2176 cross-process/spoof regressions (split for #2228)."""
    wave = "w2176cross"
    with _RealAgyHost(tmp_path, "orch") as agy_a, _RealAgyHost(tmp_path, "worker") as agy_b:
        assert agy_a.pid != agy_b.pid
        orch_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-orch-cross-0000")
        worker_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-worker-cross-1111")
        claude_env = _base_env(tmp_path, CLAUDE_PID=str(os.getpid()))
        reg_w = agy_b.run(REG, "register", "worker-cross", "--wave", wave, "--driver", "agy", env=worker_env)
        assert reg_w.returncode == 0, reg_w.stderr
        kv_w = _kv(reg_w.stdout, "FLOW_WAVE_")
        assert kv_w["FLOW_WAVE_PID"] == str(agy_b.pid)
        assert kv_w["FLOW_WAVE_AGY_ANCESTRY"] == "measured"
        assert kv_w["FLOW_WAVE_LIVENESS"] == "live"
        assert kv_w["FLOW_WAVE_LIVENESS_BASIS"] == "self"
        yield wave, agy_a, agy_b, orch_env, worker_env, claude_env


@requires_wave_tools
@requires_proc
def test_agy_cross_process_and_orphan_callers_never_get_send_message_hint(
    tmp_path: Path, _agy_cross_process_pair,
) -> None:
    """#2176 negative control (part 1/3, split for #2228): cross-PID, self, non-AGY, and orphan omit send_message."""
    wave, agy_a, agy_b, orch_env, worker_env, claude_env = _agy_cross_process_pair
    got_w = agy_a.run(REG, "get", "--wave", wave, "--", "worker-cross", env=orch_env)
    assert got_w.returncode == 0, got_w.stderr
    assert _kv(got_w.stdout, "FLOW_WAVE_")["FLOW_WAVE_LIVENESS_BASIS"] == "pid-present"

    # Pre-mailbox list from different-PID AGY caller, Claude caller, and self must recognize role & omit hint.
    for label, runner, env in (
        ("diff-pid-agy", agy_a, orch_env),
        ("self-same-conv", agy_b, worker_env),
        ("claude", None, claude_env),
    ):
        lst = runner.run(REG, "list", "--wave", wave, env=env) if runner else _run(
            REG, "list", "--wave", wave, env=env
        )
        assert lst.returncode == 0, (label, lst.stderr)
        assert "worker-cross" in lst.stdout and "agy:conv-worker-cross-1111" in lst.stdout, label
        assert "wake=PASSIVE(agy, no watch armed)" in lst.stdout, label
        assert "arm watch --peek + ack, or human relay" in lst.stdout, label
        assert "send_message" not in (lst.stdout + lst.stderr), (label, lst.stdout, lst.stderr)
        assert _kv(lst.stdout, "FLOW_WAVE_")["FLOW_WAVE_WATCH_UNARMED"] == "1", label

    # Orphaned AGY caller (reparented to PID 1, no agy ancestor) recognizes worker-cross and fails closed.
    unres_caller_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-unres-caller-9999")
    rc_lst, out_lst, err_lst = _run_orphan_cmd(
        tmp_path, "unres-list", ["bash", str(REG), "list", "--wave", wave], unres_caller_env
    )
    assert rc_lst == 0, err_lst
    assert "worker-cross" in out_lst and "agy:conv-worker-cross-1111" in out_lst, out_lst
    assert "wake=PASSIVE(agy, no watch armed)" in out_lst, out_lst
    assert "send_message" not in (out_lst + err_lst), (out_lst, err_lst)

    # Mailbox send from different-PID AGY caller, self, Claude caller, and orphan caller.
    for label, runner, env in (
        ("diff-pid-agy", agy_a, orch_env),
        ("self-same-conv", agy_b, worker_env),
        ("claude", None, claude_env),
    ):
        sent = runner.run(
            MBOX, "send", "--to", "worker-cross", "--from", "orchestrator", "--wave", wave,
            "--body", f"Cross-process test ({label})", env=env,
        ) if runner else _run(
            MBOX, "send", "--to", "worker-cross", "--from", "orchestrator", "--wave", wave,
            "--body", f"Cross-process test ({label})", env=env,
        )
        assert sent.returncode == 0, (label, sent.stderr)
        kv_s = _kv(sent.stdout, "FLOW_MAILBOX_")
        assert kv_s["FLOW_MAILBOX_NOTIFY"] == "agy-passive", label
        assert kv_s["FLOW_MAILBOX_NOTIFY_THREAD"] == "agy:conv-worker-cross-1111", label
        assert "cross-process AGY is mailbox-only" in sent.stderr, (label, sent.stderr)
        assert "send_message" not in (sent.stdout + sent.stderr), (label, sent.stdout, sent.stderr)

    rc_snd, out_snd, err_snd = _run_orphan_cmd(
        tmp_path,
        "unres-send",
        [
            "bash", str(MBOX), "send", "--to", "worker-cross",
            "--from", "orchestrator", "--wave", wave, "--body", "x",
        ],
        unres_caller_env,
    )
    assert rc_snd == 0, err_snd
    kv_os = _kv(out_snd, "FLOW_MAILBOX_")
    assert kv_os["FLOW_MAILBOX_NOTIFY"] == "agy-passive"
    assert kv_os["FLOW_MAILBOX_NOTIFY_THREAD"] == "agy:conv-worker-cross-1111"
    assert "send_message" not in (out_snd + err_snd), (out_snd, err_snd)

    # Populated-mailbox list on the measured cross-process worker must still omit send_message.
    for label, runner, env in (("diff-pid-agy-populated", agy_a, orch_env), ("claude-populated", None, claude_env)):
        lst_pop = runner.run(REG, "list", "--wave", wave, env=env) if runner else _run(
            REG, "list", "--wave", wave, env=env
        )
        assert lst_pop.returncode == 0, (label, lst_pop.stderr)
        worker_cross_lines = [line for line in lst_pop.stdout.splitlines() if "worker-cross" in line]
        assert worker_cross_lines, (label, lst_pop.stdout)
        assert any(
            "agy:conv-worker-cross-1111" in line and "wake=PASSIVE(agy, no watch armed)" in line
            for line in worker_cross_lines
        ), (label, worker_cross_lines)
        assert "send_message" not in (lst_pop.stdout + lst_pop.stderr), (label, lst_pop.stdout, lst_pop.stderr)


@requires_wave_tools
@requires_proc
def test_agy_spoofed_and_tampered_host_entries_never_get_send_message_hint(
    tmp_path: Path, _agy_cross_process_pair,
) -> None:
    """#2176 negative control (part 2/3, split for #2228): spoofed PID, unresolved, legacy, and host tampering."""
    wave, agy_a, agy_b, orch_env, _worker_env, claude_env = _agy_cross_process_pair

    # Spoofing regression: worker under agy_b supplies agy_a's live PID via FLOW_WAVE_AGY_ANCESTOR_PID.
    # Registry records agy_ancestry=declared (not resolved), so neither list nor send from agy_a offers hint.
    spoof_worker_env = _base_env(
        tmp_path,
        ANTIGRAVITY_CONVERSATION_ID="conv-spoof-worker-2222",
        FLOW_WAVE_AGY_ANCESTOR_PID=str(agy_a.pid),
    )
    reg_sp = agy_b.run(REG, "register", "worker-spoof", "--wave", wave, "--driver", "agy", env=spoof_worker_env)
    assert reg_sp.returncode == 0, reg_sp.stderr
    kv_sp = _kv(reg_sp.stdout, "FLOW_WAVE_")
    assert kv_sp["FLOW_WAVE_PID"] == str(agy_a.pid)
    assert kv_sp["FLOW_WAVE_AGY_ANCESTRY"] == "declared"
    assert kv_sp["FLOW_WAVE_LIVENESS"] == "live"

    sent_sp = agy_a.run(
        MBOX, "send", "--to", "worker-spoof", "--from", "orchestrator", "--wave", wave,
        "--body", "Spoofed PID check", env=orch_env,
    )
    assert sent_sp.returncode == 0, sent_sp.stderr
    kv_ssp = _kv(sent_sp.stdout, "FLOW_MAILBOX_")
    assert kv_ssp["FLOW_MAILBOX_NOTIFY"] == "agy-passive"
    assert kv_ssp["FLOW_MAILBOX_NOTIFY_THREAD"] == "agy:conv-spoof-worker-2222"
    assert "send_message" not in (sent_sp.stdout + sent_sp.stderr), (sent_sp.stdout, sent_sp.stderr)

    # Tampered unresolved ancestry, legacy 'resolved' ancestry (pre-#2176 override ambiguity),
    # other-host, missing host, and unknown host with matching PID all fail closed.
    reg_file = tmp_path / "reg" / "registry.json"
    reg_data = json.loads(reg_file.read_text(encoding="utf-8"))
    base_entry = dict(reg_data[wave]["roles"]["worker-spoof"])
    reg_data[wave]["roles"]["worker-legacy-res"] = {
        **base_entry, "pid": agy_a.pid, "agy_ancestry": "resolved",
        "agy_conversation": "conv-legacy-res-2999", "socket": "agy:conv-legacy-res-2999",
    }
    reg_data[wave]["roles"]["worker-unres-anc"] = {
        **base_entry, "pid": agy_a.pid, "agy_ancestry": "unresolved",
        "agy_conversation": "conv-unres-anc-3333", "socket": "agy:conv-unres-anc-3333",
    }
    reg_data[wave]["roles"]["worker-other-host"] = {
        **base_entry, "pid": agy_a.pid, "host": "other-host.invalid", "agy_ancestry": "measured",
        "agy_conversation": "conv-other-host-4444", "socket": "agy:conv-other-host-4444",
    }
    reg_data[wave]["roles"]["worker-empty-host"] = {
        **base_entry, "pid": agy_a.pid, "host": "", "agy_ancestry": "measured",
        "agy_conversation": "conv-empty-host-5555", "socket": "agy:conv-empty-host-5555",
    }
    reg_data[wave]["roles"]["worker-unknown-host"] = {
        **base_entry, "pid": agy_a.pid, "host": "unknown", "agy_ancestry": "measured",
        "agy_conversation": "conv-unknown-host-6666", "socket": "agy:conv-unknown-host-6666",
    }
    reg_file.write_text(json.dumps(reg_data), encoding="utf-8")

    expected_targets = {
        "worker-legacy-res": ("conv-legacy-res-2999", "live", "resolved", "agy-passive"),
        "worker-unres-anc": ("conv-unres-anc-3333", "live", "unresolved", "agy-passive"),
        "worker-other-host": ("conv-other-host-4444", "unknown", "measured", "unknown"),
        "worker-empty-host": ("conv-empty-host-5555", "unknown", "measured", "unknown"),
        "worker-unknown-host": ("conv-unknown-host-6666", "unknown", "measured", "unknown"),
    }
    for target, (conv, exp_live, exp_anc, exp_notify) in expected_targets.items():
        got = agy_a.run(REG, "get", "--wave", wave, "--", target, env=orch_env)
        assert got.returncode == 0, (target, got.stderr)
        kv_g = _kv(got.stdout, "FLOW_WAVE_")
        assert kv_g["FLOW_WAVE_AGY_CONVERSATION"] == conv, target
        assert kv_g["FLOW_WAVE_LIVENESS"] == exp_live, (target, kv_g)
        assert kv_g["FLOW_WAVE_AGY_ANCESTRY"] == exp_anc, (target, kv_g)

        sent = agy_a.run(
            MBOX, "send", "--to", target, "--from", "orchestrator", "--wave", wave,
            "--body", f"Fail-closed check {target}", env=orch_env,
        )
        assert sent.returncode == 0, (target, sent.stderr)
        kv_st = _kv(sent.stdout, "FLOW_MAILBOX_")
        assert kv_st["FLOW_MAILBOX_NOTIFY"] == exp_notify, (target, kv_st)
        if exp_notify == "agy-passive":
            assert kv_st["FLOW_MAILBOX_NOTIFY_THREAD"] == f"agy:{conv}", target
        assert "send_message" not in (sent.stdout + sent.stderr), (target, sent.stdout, sent.stderr)

    # In-use mailbox list from both different-PID AGY caller and non-AGY Claude caller must omit send_message.
    for label, runner, env in (("diff-pid-agy-inuse", agy_a, orch_env), ("claude-inuse", None, claude_env)):
        lst_fc = runner.run(REG, "list", "--wave", wave, env=env) if runner else _run(
            REG, "list", "--wave", wave, env=env
        )
        assert lst_fc.returncode == 0, (label, lst_fc.stderr)
        for target in ("worker-cross", "worker-spoof", *expected_targets):
            assert target in lst_fc.stdout, (label, target, lst_fc.stdout)
        worker_cross_lines = [line for line in lst_fc.stdout.splitlines() if "worker-cross" in line]
        assert worker_cross_lines, (label, lst_fc.stdout)
        assert any(
            "agy:conv-worker-cross-1111" in line and "wake=PASSIVE(agy, no watch armed)" in line
            for line in worker_cross_lines
        ), (label, worker_cross_lines)
        assert "send_message" not in (lst_fc.stdout + lst_fc.stderr), (label, lst_fc.stdout, lst_fc.stderr)


@requires_wave_tools
@requires_proc
def test_agy_same_instance_target_direct_unit_probes(tmp_path: Path) -> None:
    """#2176 negative control (part 3/3, split for #2228): direct unit probes on agy_same_instance_target."""
    with _RealAgyHost(tmp_path, "orch") as agy_a:
        orch_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-orch-cross-0000")
        # Direct unit check on agy_same_instance_target: quoted script path, literal sed '$d', explicit load guard.
        # Load/parse failure exits 99; predicate failure exits 1; valid measured+pid-present exits 0.
        probe_batch = (
            'defs="$(sed -n \'/^valid_agy_conversation_id()/,/^registry_agy_target_for()/p\' "$1" | sed \'$d\')" '
            '|| exit 99; '
            'eval "$defs" || exit 99; '
            'declare -F agy_same_instance_target >/dev/null || exit 99; '
            'pid="$2"; '
            'for b in "" "-" "unknown" "other-host" "bogus-basis"; do '
            '  rc=0; agy_same_instance_target "conv-peer-1" "$pid" "live" "$b" "measured" || rc=$?; '
            '  printf "basis:%s=%d\\n" "$b" "$rc"; '
            'done; '
            'for a in "" "-" "unresolved" "declared" "resolved"; do '
            '  rc=0; agy_same_instance_target "conv-peer-1" "$pid" "live" "pid-present" "$a" || rc=$?; '
            '  printf "anc:%s=%d\\n" "$a" "$rc"; '
            'done; '
            'rc=0; agy_same_instance_target "conv-peer-1" "$pid" "live" "pid-present" "measured" || rc=$?; '
            'printf "good=%d\\n" "$rc"; '
            'rc=0; FLOW_WAVE_HOST=unknown agy_same_instance_target "conv-peer-1" "$pid" "live" '
            '"pid-present" "measured" || rc=$?; '
            'printf "unknown_host=%d\\n" "$rc"'
        )
        batch = agy_a.run_bash(probe_batch, orch_env, str(MBOX), str(agy_a.pid))
        assert batch.returncode == 0, (batch.returncode, batch.stdout, batch.stderr)
        results = dict(line.split("=", 1) for line in batch.stdout.splitlines() if "=" in line)
        for bad_basis in ("", "-", "unknown", "other-host", "bogus-basis"):
            assert results.get(f"basis:{bad_basis}") == "1", (bad_basis, results)
        for bad_anc in ("", "-", "unresolved", "declared", "resolved"):
            assert results.get(f"anc:{bad_anc}") == "1", (bad_anc, results)
        assert results.get("good") == "0", results
        assert results.get("unknown_host") == "1", results


@requires_wave_tools
@requires_proc
def test_agy_real_ancestry_same_pid_mixed_wave_and_returning_role(tmp_path: Path) -> None:
    """#2176: real agy process ancestry enables same-PID hints, blocks spoofed callers, and updates returning roles."""
    wave_same = "w2176same"
    wave_mixed = "w2176mixed"
    with _RealAgyHost(tmp_path, "inst-a") as agy_a, _RealAgyHost(tmp_path, "inst-b") as agy_b:
        assert agy_a.pid != agy_b.pid
        orch_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-orch-72000")
        sub_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-sub-72000")
        term_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-term-72001")

        # 1. Real same-PID wave (zero PID overrides, zero FLOW_WAVE_LIVE_PIDS): list & send allow same-instance hint.
        reg_orch = agy_a.run(REG, "register", "orchestrator", "--wave", wave_same, "--driver", "agy", env=orch_env)
        assert reg_orch.returncode == 0, reg_orch.stderr
        reg_sub = agy_a.run(REG, "register", "worker-sub", "--wave", wave_same, "--driver", "agy", env=sub_env)
        assert reg_sub.returncode == 0, reg_sub.stderr
        assert _kv(reg_sub.stdout, "FLOW_WAVE_")["FLOW_WAVE_AGY_ANCESTRY"] == "measured"
        assert _kv(reg_sub.stdout, "FLOW_WAVE_")["FLOW_WAVE_PID"] == str(agy_a.pid)

        same_hint = (
            "worker-sub(agy PASSIVE - no watch --peek armed; "
            "use watch --peek or same-instance AGY send_message)"
        )
        cross_hint = "worker-term(agy PASSIVE - no watch --peek armed; arm watch --peek + ack, or human relay)"

        lst_same_pre = agy_a.run(REG, "list", "--wave", wave_same, env=orch_env)
        assert lst_same_pre.returncode == 0, lst_same_pre.stderr
        assert same_hint in lst_same_pre.stdout
        assert "same-PID --subagents" in lst_same_pre.stdout
        assert "cross-process AGY is mailbox-only" in lst_same_pre.stdout

        sent_same = agy_a.run(
            MBOX, "send", "--to", "worker-sub", "--from", "orchestrator", "--wave", wave_same,
            "--body", "Same-PID subagent task", env=orch_env,
        )
        assert sent_same.returncode == 0, sent_same.stderr
        kv_ss = _kv(sent_same.stdout, "FLOW_MAILBOX_")
        assert kv_ss["FLOW_MAILBOX_NOTIFY"] == "agy-passive"
        assert kv_ss["FLOW_MAILBOX_NOTIFY_THREAD"] == "agy:conv-sub-72000"
        assert "same-instance" in sent_same.stderr and "send_message to conv-sub-72000" in sent_same.stderr

        # Reverse spoofing check: caller under agy_b setting FLOW_WAVE_AGY_ANCESTOR_PID=agy_a.pid is STILL blocked.
        spoof_caller_env = _base_env(
            tmp_path,
            ANTIGRAVITY_CONVERSATION_ID="conv-spoof-caller-72999",
            FLOW_WAVE_AGY_ANCESTOR_PID=str(agy_a.pid),
        )
        lst_sp_caller = agy_b.run(REG, "list", "--wave", wave_same, env=spoof_caller_env)
        assert lst_sp_caller.returncode == 0 and "worker-sub" in lst_sp_caller.stdout
        assert "send_message" not in (lst_sp_caller.stdout + lst_sp_caller.stderr)
        snd_sp_caller = agy_b.run(
            MBOX, "send", "--to", "worker-sub", "--from", "orchestrator", "--wave", wave_same,
            "--body", "Spoofed caller", env=spoof_caller_env,
        )
        assert snd_sp_caller.returncode == 0
        assert _kv(snd_sp_caller.stdout, "FLOW_MAILBOX_")["FLOW_MAILBOX_NOTIFY"] == "agy-passive"
        assert "send_message" not in (snd_sp_caller.stdout + snd_sp_caller.stderr)

        # 2. Mixed wave (same-PID subagent under agy_a + cross-PID worker under agy_b).
        reg_ms = agy_a.run(REG, "register", "worker-sub", "--wave", wave_mixed, "--driver", "agy", env=sub_env)
        assert reg_ms.returncode == 0, reg_ms.stderr
        reg_mt = agy_b.run(REG, "register", "worker-term", "--wave", wave_mixed, "--driver", "agy", env=term_env)
        assert reg_mt.returncode == 0, reg_mt.stderr
        for phase in ("pre-mailbox", "in-use"):
            lst_mix = agy_a.run(REG, "list", "--wave", wave_mixed, env=orch_env)
            assert lst_mix.returncode == 0, (phase, lst_mix.stderr)
            assert same_hint in lst_mix.stdout, (phase, lst_mix.stdout)
            assert cross_hint in lst_mix.stdout, (phase, lst_mix.stdout)
            assert "same-PID --subagents" in lst_mix.stdout, (phase, lst_mix.stdout)
            assert "cross-process AGY is mailbox-only" in lst_mix.stdout, (phase, lst_mix.stdout)
            if phase == "pre-mailbox":
                s_term = agy_a.run(
                    MBOX, "send", "--to", "worker-term", "--from", "orchestrator", "--wave", wave_mixed,
                    "--body", "Cross-PID task", env=orch_env,
                )
                assert s_term.returncode == 0
                assert _kv(s_term.stdout, "FLOW_MAILBOX_")["FLOW_MAILBOX_NOTIFY_THREAD"] == "agy:conv-term-72001"
                assert "send_message" not in (s_term.stdout + s_term.stderr)
                s_sub = agy_a.run(
                    MBOX, "send", "--to", "worker-sub", "--from", "orchestrator", "--wave", wave_mixed,
                    "--body", "Same-PID task", env=orch_env,
                )
                assert s_sub.returncode == 0
                assert "same-instance" in s_sub.stderr and "send_message to conv-sub-72000" in s_sub.stderr

        # 3. Returning-role lane: eligible same-PID worker releases, then returns under agy_b -> hint withdrawn.
        #    Also covers the 5-field tuple reader for released/stale (not-live) and live lookups.
        rel = agy_a.run(REG, "release", "worker-sub", "--wave", wave_same, env=sub_env)
        assert rel.returncode == 0 and "FLOW_WAVE: released" in rel.stdout, rel.stderr
        s_rel = agy_a.run(
            MBOX, "send", "--to", "worker-sub", "--from", "orchestrator", "--wave", wave_same,
            "--body", "While released", env=orch_env,
        )
        assert s_rel.returncode == 0, s_rel.stderr
        kv_rel = _kv(s_rel.stdout, "FLOW_MAILBOX_")
        assert kv_rel["FLOW_MAILBOX_NOTIFY"] == "not-live"
        assert kv_rel["FLOW_MAILBOX_NOTIFY_THREAD"] == "agy:conv-sub-72000"
        assert "send_message" not in (s_rel.stdout + s_rel.stderr)

        returned_env = _base_env(tmp_path, ANTIGRAVITY_CONVERSATION_ID="conv-sub-returned-b")
        reg_ret = agy_b.run(REG, "register", "worker-sub", "--wave", wave_same, "--driver", "agy", env=returned_env)
        assert reg_ret.returncode == 0, reg_ret.stderr
        assert _kv(reg_ret.stdout, "FLOW_WAVE_")["FLOW_WAVE_PID"] == str(agy_b.pid)

        lst_ret = agy_a.run(REG, "list", "--wave", wave_same, env=orch_env)
        assert lst_ret.returncode == 0, lst_ret.stderr
        assert "worker-sub" in lst_ret.stdout and "agy:conv-sub-returned-b" in lst_ret.stdout
        assert "send_message" not in (lst_ret.stdout + lst_ret.stderr)

        s_ret = agy_a.run(
            MBOX, "send", "--to", "worker-sub", "--from", "orchestrator", "--wave", wave_same,
            "--body", "After returning on agy_b", env=orch_env,
        )
        assert s_ret.returncode == 0, s_ret.stderr
        kv_sret = _kv(s_ret.stdout, "FLOW_MAILBOX_")
        assert kv_sret["FLOW_MAILBOX_NOTIFY"] == "agy-passive"
        assert kv_sret["FLOW_MAILBOX_NOTIFY_THREAD"] == "agy:conv-sub-returned-b"
        assert "send_message" not in (s_ret.stdout + s_ret.stderr)


def _assert_doc_forbids_cross_process_send_message(doc: str, name: str) -> None:
    norm = " ".join(doc.split())
    assert "#2176" in norm and "split-brain" in norm, name
    assert re.search(
        r"(?:`?send_message`?[^.]*(?:only|same-process)[^.]*identical\s+live\s+`?agy`?\s+pid|"
        r"same-process\s+only[^.]*`?send_message`?[^.]*identical\s+live\s+`?agy`?\s+pid)",
        norm,
        re.IGNORECASE,
    ), f"{name}: missing same-process identical-PID restriction on send_message"
    assert re.search(
        r"across\s+distinct\s+`?agy`?\s+pids[^.]*(?:`?send_message`?|it)\s+is\s+\*\*forbidden\*\*",
        norm,
        re.IGNORECASE,
    ), f"{name}: missing explicit prohibition of cross-process send_message"


def test_agy_command_docs_forbid_cross_process_send_message() -> None:
    reg_doc = (ROOT / ".claude/commands/flow/register.md").read_text(encoding="utf-8")
    wave_doc = (ROOT / ".claude/commands/flow/wave.md").read_text(encoding="utf-8")
    for name, doc in (("register.md", reg_doc), ("wave.md", wave_doc)):
        _assert_doc_forbids_cross_process_send_message(doc, name)
        # Mutation control: reversing prohibition must fail the assertion.
        flipped = doc.replace("forbidden", "permitted").replace("never", "always")
        with pytest.raises(AssertionError):
            _assert_doc_forbids_cross_process_send_message(flipped, f"{name}-flipped")
