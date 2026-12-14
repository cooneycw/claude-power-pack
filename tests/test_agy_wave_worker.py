"""Tests for Antigravity (AGY) flow-wave worker support (#2057)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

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
        "--socket", "agy:opaque-conv-token-99", "--driver", "agy", env=env,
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
