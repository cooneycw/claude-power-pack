"""Tests for the wave delivery lane (issue #676).

Covers ``scripts/flow-wave-mailbox.sh``, the mailbox + wake lane that carries
orchestrator <-> worker traffic when the harness cannot route a ``SendMessage``.

Contract:
- ``send`` addresses by ROLE, the same declared identity the #638 registry keys
  on: ``--to <worker>`` writes ``outbox-<worker>.md``, ``--to orchestrator``
  writes ``inbox-<from>.md`` and REQUIRES ``--from`` (one box per writer, so two
  workers reporting at once never contend).
- Sends APPEND. This is the gate-ruled deviation from the issue's
  "rewrite-in-place": an assignment followed by a verdict before the worker
  wakes must not lose the assignment, which is the delivery-loss failure the
  whole issue exists to remove. ``--replace`` opts into overwrite and still
  BUMPS the rev, so a replaced box can never read as already-consumed.
- Revs are per-box and monotonic under flock: concurrent senders each get a
  distinct rev and no message is lost.
- ``read`` yields every message not yet ACKNOWLEDGED (issue #815); ``--all``
  additionally re-shows already-acknowledged history; ``--peek`` reads without
  acknowledging anything, so an armed watch still fires AND a dropped response
  leaves the message recoverable through the next ordinary read.
- ``watch`` is the WAKE, and is the half that makes this a lane rather than the
  ad-hoc 2026-08-11 workaround: it BLOCKS until mail lands, prints it, exits 0.
  A timeout is exit 5 and is explicitly not evidence the counterpart is gone.
- ``ack`` (issue #815) is the durable receipt, bound to exact rev identities -
  not a watermark, so an out-of-order or partial batch cannot silently imply
  an earlier, unseen message was received. Surfacing output (``read``/``watch``
  printing a message) and acknowledging it are two different events; only
  ``ack`` - and the named legacy ``read``/``watch --consume`` convenience that
  still does both at once - ever records a receipt. Refuses to acknowledge a
  rev that does not exist yet in the box.
- Role and wave names are validated, not merely quoted: they become path
  components, so ``../`` must be refused rather than addressed.

Timing-sensitive assertions use short, bounded waits and assert on OUTPUT
(the delivered body, the verdict line), never on how long a poll took.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from tests.supervise_reap import (
    _argv,
    _descendants,
    kill_supervise_daemon,
    reap_supervise_daemons,
)
from tests.supervise_reap import pid_alive as _pid_not_zombie
from tests.wave_namespace import unique_wave

ROOT = Path(__file__).resolve().parents[1]
MAILBOX = ROOT / "scripts" / "flow-wave-mailbox.sh"
REGISTRY = ROOT / "scripts" / "flow-wave-registry.sh"

# Refs #1506: these ceilings are NOT "measured max plus margin" - say so
# plainly, because the honest derivation differs from #1501's. 20 direct
# subprocess samples per path were taken while the full tests/ suite (7905
# items, pytest -n 4) ran concurrently: owner-kill-to-event max 1.233249s
# (watch) / 4.736162s (supervise), nearest-rank p95 0.837985s / 2.856626s.
# The ONE real failure this fix answers to exceeded the OLD bound (>10s for
# watch), and these 20 samples never got anywhere near that - the sampled
# tail does not reach the failure's own magnitude, so there is no honest
# "max observed, plus a margin" number to report here.
# What IS true: a larger ceiling on this half costs nothing on the pass
# path (the log line it waits for ends the wait the moment it appears, so
# a healthy run is unaffected by how high the ceiling is set), and the one
# event this must survive is a report of ">10s". 27s and 30s give at least
# 2.5x that single data point, not a percentile of these particular
# samples. Only the SEPARATE, tight 3s exit-after-event bound below is
# actually backed by measurement: observed event-to-exit maxima were
# 0.010280s (watch) and 0.000089s (supervise), so 3s (the same bound
# #1501 used for the release path) is already generous on its own terms.
OWNER_GONE_DETECTION_TIMEOUT = {"watch": 27, "supervise": 30}

# Drives a real `bash` subprocess; the CI validate container may not ship one,
# so skip there (CPP core directive, same shape as the other flow suites).
requires_bash = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("flock") is None,
    reason="requires bash and flock on PATH (watch arming serializes retirement)",
)

# The no-/proc watcher lane shells out to `ps`, which the CI validate container
# does not ship - and there the helper correctly answers `unknown` rather than
# guessing, which is the #801 contract, not a failure. Only the test that FORCES
# that lane needs this guard; the auto-selected /proc lane needs no `ps` at all.
requires_ps = pytest.mark.skipif(
    shutil.which("ps") is None, reason="requires ps on PATH (procps)"
)

# The escalate FIRE path resolves a target through `jq` (the session record) and
# claims under `flock`. Without both, resolution correctly answers "cannot
# resolve" and the fire path is never reached - so these tests would pass having
# exercised nothing, which is the vacuous green the #970 battery exists to catch.
# Spelled as explicit `shutil.which(...)` calls rather than a loop over a tuple:
# check-test-binary-guards.py reads the guard with an AST matcher, and a
# comprehension it cannot read is indistinguishable from no guard at all. The
# generator form skipped correctly and still failed the check, which is the
# check doing its job - the binary it cannot see named is the one nobody
# thought about.
requires_escalate_tools = pytest.mark.skipif(
    shutil.which("bash") is None
    or shutil.which("jq") is None
    or shutil.which("flock") is None,
    reason="requires bash, jq and flock on PATH",
)

#: Unique per pytest INVOCATION, not the shared literal it used to be (#881,
#: #882). The `ps` fallback lane filters whole-host scan results by this exact
#: string, so a concurrent worktree's watcher used to match and turn "no
#: watcher for this mailbox" into "a match I cannot verify" - a correct
#: `unknown` from the lane, against an assertion expecting `dead`. See
#: `tests/wave_namespace.py` for why the fix belongs here and not in the lane.
WAVE = unique_wave()

#: How long a test waits for a supervise daemon to log "surfaced" after mail is
#: sent. Seven sites wait on exactly this, so it is ONE setting, not seven.
#:
#: HISTORY: 60 -> 10 -> 20 across c6c20acf and abcbb61f, with no record of either
#: swing (flagged by scripts/check-oscillation.py, Nit Store #864; issue #1271).
#: 10 was too tight under `pytest -n` load; 60 made a genuinely broken
#: supervisor cost a minute per test before it said so.
#:
#: REVERSAL TRIGGER (ADR 0009): raise it only on a timeout failure whose daemon
#: log shows it DID surface, late - that is a slow host, and this bound is what
#: is wrong. A failure whose log never says "surfaced" is a supervisor defect,
#: and a longer wait would only make it slower to report. Lower it only if the
#: slowest observed surfacing, measured under the parallel suite, is well under
#: half of it.
SURFACE_WAIT = 20


def _run(
    tmp: Path,
    *args: str,
    stdin: str | None = None,
    timeout: int = 60,
    env_extra: dict[str, str] | None = None,
):
    env = os.environ.copy()
    env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp / "mb")
    env.update(env_extra or {})
    return subprocess.run(
        ["bash", str(MAILBOX), *args],
        capture_output=True,
        text=True,
        env=env,
        input=stdin,
        check=False,
        timeout=timeout,
    )


def _verdict(proc: subprocess.CompletedProcess[str]) -> str:
    for line in proc.stdout.splitlines():
        if line.startswith("FLOW_MAILBOX: "):
            return line.removeprefix("FLOW_MAILBOX: ")
    return ""


def _detail(proc: subprocess.CompletedProcess[str], key: str) -> str:
    for line in proc.stdout.splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1]
    return ""


def _body(proc: subprocess.CompletedProcess[str]) -> str:
    """Message text only - everything before the trailing contract block.

    Split on the ``FLOW_MAILBOX`` prefix rather than a fixed offset, so adding
    a detail line to the contract cannot silently break the parse.
    """
    out: list[str] = []
    for line in proc.stdout.splitlines():
        if line.startswith("FLOW_MAILBOX_") or line.startswith("FLOW_MAILBOX: "):
            break
        out.append(line)
    return "\n".join(out)


def _send(tmp: Path, to: str, body: str, *extra: str, frm: str | None = None):
    args = ["send", "--wave", WAVE, "--to", to, "--body", body]
    if frm:
        args += ["--from", frm]
    return _run(tmp, *args, *extra)


# --------------------------------------------------------------------------
# Addressing
# --------------------------------------------------------------------------


@requires_bash
class TestAddressing:
    def test_send_to_worker_writes_that_workers_outbox(self, tmp_path: Path):
        proc = _send(tmp_path, "1", "wave brief")
        assert _verdict(proc) == "sent"
        assert _detail(proc, "FLOW_MAILBOX_BOX") == "outbox-1.md"
        assert (tmp_path / "mb" / WAVE / "outbox-1.md").exists()

    def test_send_to_orchestrator_writes_the_writers_own_inbox(self, tmp_path: Path):
        """One box per WRITER: two workers reporting at once never contend."""
        proc = _send(tmp_path, "orchestrator", "hello from 1", frm="1")
        assert _verdict(proc) == "sent"
        assert _detail(proc, "FLOW_MAILBOX_BOX") == "inbox-1.md"

        other = _send(tmp_path, "orchestrator", "hello from 2", frm="2")
        assert _detail(other, "FLOW_MAILBOX_BOX") == "inbox-2.md"

    def test_send_to_orchestrator_without_from_is_a_usage_error(self, tmp_path: Path):
        proc = _send(tmp_path, "orchestrator", "hello")
        assert proc.returncode == 2
        assert "--from" in proc.stderr

    def test_orchestrator_reads_every_worker_inbox_at_once(self, tmp_path: Path):
        """A full drain requires an explicit destination non-interactively
        (issue #792 item 7) - --out keeps the durable copy this test asserts
        against, in addition to the stdout body.
        """
        _send(tmp_path, "orchestrator", "report from 1", frm="1")
        _send(tmp_path, "orchestrator", "report from 2", frm="2")
        out_file = tmp_path / "drain.txt"
        proc = _run(
            tmp_path, "read", "--role", "orchestrator", "--wave", WAVE,
            "--out", str(out_file),
        )
        assert _verdict(proc) == "read"
        body = _body(proc)
        assert "report from 1" in body
        assert "report from 2" in body
        saved = out_file.read_text()
        assert "report from 1" in saved
        assert "report from 2" in saved

    def test_worker_reads_only_its_own_outbox(self, tmp_path: Path):
        _send(tmp_path, "1", "for worker one")
        _send(tmp_path, "2", "for worker two")
        proc = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        body = _body(proc)
        assert "for worker one" in body
        assert "for worker two" not in body

    @pytest.mark.parametrize("bad", ["../../etc", "a/b", ".hidden", "with space"])
    def test_path_shaped_role_names_are_refused_not_addressed(
        self, tmp_path: Path, bad: str
    ):
        """Role names become path components - validate, do not merely quote."""
        proc = _send(tmp_path, bad, "payload")
        assert proc.returncode == 2
        assert "invalid" in proc.stderr

    def test_path_shaped_wave_name_is_refused(self, tmp_path: Path):
        proc = _run(
            tmp_path, "send", "--wave", "../escape", "--to", "1", "--body", "x"
        )
        assert proc.returncode == 2
        assert "invalid wave name" in proc.stderr


# --------------------------------------------------------------------------
# Append semantics - the gate-ruled deviation from the issue text
# --------------------------------------------------------------------------


@requires_bash
class TestAppendNeverDropsUnreadMail:
    def test_second_send_does_not_overwrite_the_first(self, tmp_path: Path):
        """The #676 failure in miniature: an assignment then a verdict, both
        landing before the worker wakes. Rewrite-in-place loses the assignment.
        """
        _send(tmp_path, "1", "ASSIGNMENT issue 42")
        _send(tmp_path, "1", "VERDICT approved")
        proc = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        body = _body(proc)
        assert "ASSIGNMENT issue 42" in body
        assert "VERDICT approved" in body

    def test_rev_increments_per_box(self, tmp_path: Path):
        first = _send(tmp_path, "1", "one")
        second = _send(tmp_path, "1", "two")
        assert _detail(first, "FLOW_MAILBOX_REV") == "1"
        assert _detail(second, "FLOW_MAILBOX_REV") == "2"

    def test_rev_is_per_box_not_global(self, tmp_path: Path):
        _send(tmp_path, "1", "one")
        other = _send(tmp_path, "2", "one")
        assert _detail(other, "FLOW_MAILBOX_REV") == "1"

    def test_replace_drops_history_but_still_bumps_the_rev(self, tmp_path: Path):
        """A replace that reused or lowered the rev would read as already
        consumed by a reader whose cursor had passed it - i.e. silently undelivered.
        """
        _send(tmp_path, "1", "stale brief")
        replaced = _send(tmp_path, "1", "CURRENT brief", "--replace")
        assert _detail(replaced, "FLOW_MAILBOX_REV") == "2"

        proc = _run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--all")
        body = _body(proc)
        assert "CURRENT brief" in body
        assert "stale brief" not in body

    def test_replace_after_a_read_is_still_unread(self, tmp_path: Path):
        _send(tmp_path, "1", "first")
        _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        _send(tmp_path, "1", "second", "--replace")
        proc = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        assert _verdict(proc) == "read"
        assert "second" in _body(proc)

    def test_concurrent_senders_all_land_with_distinct_revs(self, tmp_path: Path):
        """Eight writers on one box: flock must serialize the read-modify-write,
        or two sends share a rev and one message is lost.
        """
        results: list[subprocess.CompletedProcess[str]] = []
        lock = threading.Lock()

        def fire(i: int) -> None:
            proc = _send(tmp_path, "1", f"msg {i}")
            with lock:
                results.append(proc)

        threads = [threading.Thread(target=fire, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert all(_verdict(p) == "sent" for p in results)
        revs = sorted(int(_detail(p, "FLOW_MAILBOX_REV")) for p in results)
        assert revs == list(range(1, 9)), "a shared rev means a dropped message"

        box = (tmp_path / "mb" / WAVE / "outbox-1.md").read_text()
        for i in range(8):
            assert f"msg {i}" in box

    def test_empty_body_is_refused(self, tmp_path: Path):
        """A delivered blank is indistinguishable from no delivery."""
        proc = _send(tmp_path, "1", "")
        assert proc.returncode == 2

    def test_body_can_come_from_stdin(self, tmp_path: Path):
        proc = _run(
            tmp_path, "send", "--wave", WAVE, "--to", "1", stdin="piped brief\n"
        )
        assert _verdict(proc) == "sent"
        read = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        assert "piped brief" in _body(read)

    def test_body_can_come_from_a_file(self, tmp_path: Path):
        src = tmp_path / "brief.md"
        src.write_text("brief from a file\n")
        proc = _run(
            tmp_path,
            "send",
            "--wave",
            WAVE,
            "--to",
            "1",
            "--body-file",
            str(src),
        )
        assert _verdict(proc) == "sent"
        read = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        assert "brief from a file" in _body(read)


# --------------------------------------------------------------------------
# Read cursor
# --------------------------------------------------------------------------


@requires_bash
class TestReadCursor:
    def test_read_consumes_so_a_second_read_is_empty(self, tmp_path: Path):
        _send(tmp_path, "1", "only message")
        first = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        assert _verdict(first) == "read"
        second = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        assert _verdict(second) == "empty"
        assert _detail(second, "FLOW_MAILBOX_UNREAD") == "0"

    def test_read_yields_only_what_is_new(self, tmp_path: Path):
        _send(tmp_path, "1", "already seen")
        _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        _send(tmp_path, "1", "brand new")
        proc = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        body = _body(proc)
        assert "brand new" in body
        assert "already seen" not in body

    def test_all_re_reads_history_after_a_compaction(self, tmp_path: Path):
        _send(tmp_path, "1", "the wave brief")
        _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        proc = _run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--all")
        assert "the wave brief" in _body(proc)

    def test_peek_does_not_consume_so_a_watch_still_fires(self, tmp_path: Path):
        _send(tmp_path, "1", "peeked message")
        peek = _run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek")
        assert "peeked message" in _body(peek)
        again = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        assert _verdict(again) == "read"
        assert "peeked message" in _body(again)

    def test_read_with_no_box_at_all_is_empty_not_an_error(self, tmp_path: Path):
        proc = _run(tmp_path, "read", "--role", "9", "--wave", WAVE)
        assert proc.returncode == 0
        assert _verdict(proc) == "empty"


# --------------------------------------------------------------------------
# The wake - the half that makes this a lane
# --------------------------------------------------------------------------


@requires_bash
class TestWatchIsTheWake:
    def test_watch_blocks_then_wakes_on_delivery(self, tmp_path: Path):
        """The whole point of #676: a worker standing by learns an assignment
        exists without a human typing anything.
        """
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        watcher = subprocess.Popen(
            [
                "bash",
                str(MAILBOX),
                "watch",
                "--role",
                "1",
                "--wave",
                WAVE,
                "--timeout",
                "30",
                "--interval",
                "1",
                "--consume",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        try:
            # Still blocking with no mail: a watch that returned immediately
            # would be a poll, and a poll is what an idle session never runs.
            # Wait for a COMPLETED empty poll (issue #2040), not a fixed 2 s:
            # the heartbeat is stamped before the unread check, so only the
            # watch's `sleep` between polls proves the send below is fresh.
            assert _wait_for(
                lambda: watcher.poll() is not None or _watch_between_polls(watcher.pid),
                timeout=15,
            ), "the watch never finished its first poll"
            assert watcher.poll() is None, "watch returned before any mail arrived"

            _send(tmp_path, "1", "ASSIGNMENT issue 676")
            out, _ = watcher.communicate(timeout=30)
        finally:
            if watcher.poll() is None:
                watcher.kill()
                watcher.communicate()

        assert watcher.returncode == 0
        assert "ASSIGNMENT issue 676" in out
        assert "FLOW_MAILBOX: mail" in out
        # This is a FRESH wake - mail arrived after the watch was already
        # blocking - so the #792 "already unread when armed" note must NOT
        # appear (it would misreport a fresh wake as a stale backlog).
        assert "NOTE - mail was already unread" not in out

    def test_watch_times_out_with_a_distinct_exit_code(self, tmp_path: Path):
        proc = _run(
            tmp_path,
            "watch",
            "--role",
            "1",
            "--wave",
            WAVE,
            "--timeout",
            "0",
            "--interval",
            "1",
            "--consume",
        )
        assert proc.returncode == 5, "a timeout must be distinguishable from mail"
        assert _verdict(proc) == "timeout"

    def test_timeout_message_refuses_to_call_the_counterpart_dead(
        self, tmp_path: Path
    ):
        """Reading a timeout as 'the other session is gone' is how a healthy
        wave gets torn down; the helper says so rather than leaving it implied.
        """
        proc = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0",
            "--consume",
        )
        assert "NOT proof" in proc.stderr
        assert "flow-wave-registry.sh list" in proc.stderr

    def test_watch_returns_mail_already_waiting(self, tmp_path: Path):
        """A watch armed after the send still delivers - the race a worker hits
        when it re-arms between wakes. Because the mail was ALREADY unread the
        instant this watch armed, #792 requires the NOTE line up front too.
        """
        _send(tmp_path, "1", "sent before the watch was armed")
        proc = _run(
            tmp_path,
            "watch",
            "--role",
            "1",
            "--wave",
            WAVE,
            "--timeout",
            "5",
            "--interval",
            "1",
            "--consume",
        )
        assert proc.returncode == 0
        assert _verdict(proc) == "mail"
        assert "sent before the watch was armed" in _body(proc)
        assert "NOTE - mail was already unread" in proc.stdout

    def test_watch_consumes_so_a_re_armed_watch_does_not_re_fire(
        self, tmp_path: Path
    ):
        _send(tmp_path, "1", "handled once")
        first = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "5",
            "--consume",
        )
        assert _verdict(first) == "mail"
        second = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0",
            "--consume",
        )
        assert _verdict(second) == "timeout"

    def test_peek_does_not_consume_so_a_re_armed_watch_re_fires(
        self, tmp_path: Path
    ):
        """The other half of #792 item 1: --peek must NOT advance the cursor,
        or a re-armed peek watch would spin-fire on the very message it just
        showed - which is exactly the ordering hazard item 2 describes.
        """
        _send(tmp_path, "1", "still unread")
        first = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "5",
            "--peek",
        )
        assert _verdict(first) == "mail"
        second = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0",
            "--peek",
        )
        assert _verdict(second) == "mail", "peek must not consume the message"

    def test_orchestrator_watch_covers_every_inbox(self, tmp_path: Path):
        _send(tmp_path, "orchestrator", "pushback from worker 3", frm="3")
        proc = _run(
            tmp_path,
            "watch",
            "--role",
            "orchestrator",
            "--wave",
            WAVE,
            "--timeout",
            "5",
            "--consume",
        )
        assert _verdict(proc) == "mail"
        assert "pushback from worker 3" in _body(proc)


# --------------------------------------------------------------------------
# Explicit --peek/--consume (issue #792 item 1) - no more silent default
# --------------------------------------------------------------------------


@requires_bash
class TestWatchRequiresExplicitChoice:
    def test_watch_without_peek_or_consume_is_a_usage_error(self, tmp_path: Path):
        """A bare `watch` used to consume by default, which marked mail read
        that the caller never saw. There is no default left.
        """
        proc = _run(tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0")
        assert proc.returncode == 2
        assert "--peek" in proc.stderr
        assert "--consume" in proc.stderr

    def test_watch_with_both_peek_and_consume_is_a_usage_error(self, tmp_path: Path):
        proc = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0",
            "--peek", "--consume",
        )
        assert proc.returncode == 2
        assert "mutually exclusive" in proc.stderr


# --------------------------------------------------------------------------
# list - the orchestrator's undelivered-mail view
# --------------------------------------------------------------------------


@requires_bash
class TestList:
    def test_list_surfaces_unread_mail(self, tmp_path: Path):
        """An assignment the worker has not consumed must be VISIBLE, or the
        2026-08-11 'both sessions healthy' misread reproduces.
        """
        _send(tmp_path, "1", "undelivered assignment")
        proc = _run(tmp_path, "list", "--wave", WAVE)
        assert _verdict(proc) == "listed"
        assert _detail(proc, "FLOW_MAILBOX_UNREAD") == "1"
        assert "outbox-1.md" in proc.stdout

    def test_list_unread_drops_to_zero_once_read(self, tmp_path: Path):
        _send(tmp_path, "1", "assignment")
        _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        proc = _run(tmp_path, "list", "--wave", WAVE)
        assert _detail(proc, "FLOW_MAILBOX_UNREAD") == "0"

    def test_list_json_is_parseable(self, tmp_path: Path):
        _send(tmp_path, "1", "one")
        _send(tmp_path, "orchestrator", "two", frm="2")
        proc = _run(tmp_path, "list", "--wave", WAVE, "--json")
        payload = json.loads(_body(proc))
        assert payload["wave"] == WAVE
        boxes = {b["box"]: b for b in payload["boxes"]}
        assert boxes["outbox-1.md"]["unread"] == 1
        assert boxes["inbox-2.md"]["rev"] == 1

    def test_list_on_an_untouched_wave_is_not_an_error(self, tmp_path: Path):
        # Still not an error - but no longer `listed` (issue #1260): a wave with
        # no directory is reported `absent`, and `list` does not create it.
        proc = _run(tmp_path, "list", "--wave", WAVE)
        assert proc.returncode == 0
        assert _verdict(proc) == "absent"


# --------------------------------------------------------------------------
# Wave namespacing + usage
# --------------------------------------------------------------------------


@requires_bash
class TestNamespacingAndUsage:
    def test_waves_are_isolated(self, tmp_path: Path):
        _run(tmp_path, "send", "--wave", "alpha", "--to", "1", "--body", "for alpha")
        proc = _run(tmp_path, "read", "--role", "1", "--wave", "beta")
        assert _verdict(proc) == "empty"

    def test_unknown_verb_is_a_usage_error(self, tmp_path: Path):
        proc = _run(tmp_path, "deliver", "--wave", WAVE)
        assert proc.returncode == 2
        assert "unknown verb" in proc.stderr

    def test_help_documents_the_verbs(self, tmp_path: Path):
        proc = _run(tmp_path, "--help")
        assert proc.returncode == 0
        for verb in ("send", "read", "watch", "list"):
            assert verb in proc.stdout

    def test_mailbox_shares_the_registry_wave_root(self, tmp_path: Path):
        """The lane lives BESIDE the #638 registry - same dir, same lifetime -
        so FLOW_WAVE_REGISTRY_DIR alone must place both.
        """
        env = os.environ.copy()
        env.pop("FLOW_WAVE_MAILBOX_DIR", None)
        env["FLOW_WAVE_REGISTRY_DIR"] = str(tmp_path / "shared")
        proc = subprocess.run(
            ["bash", str(MAILBOX), "send", "--wave", WAVE, "--to", "1", "--body", "x"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=60,
        )
        assert _verdict(proc) == "sent"
        assert (tmp_path / "shared" / WAVE / "outbox-1.md").exists()


# --------------------------------------------------------------------------
# The watch heartbeat (issue #778)
# --------------------------------------------------------------------------


def _watch_file(tmp: Path, wave: str, role: str) -> Path:
    return tmp / "mb" / wave / f".watch-{role}"


def _watch_states(proc: subprocess.CompletedProcess[str]) -> dict[str, str]:
    """Parse the text ``list`` watch table into ``{role: state}``.

    Parsed rather than substring-matched: the helper prints the wave DIR, and a
    pytest tmp path derived from the test's own name can contain the very word
    the assertion looks for (CPP directive - a pattern-matching fixture must not
    interpolate an absolute path it does not control).
    """
    return {role: cols[0] for role, cols in _watch_rows(proc).items()}


def _watch_rows(proc: subprocess.CompletedProcess[str]) -> dict[str, list[str]]:
    """``{role: [state, watchers]}`` from the text ``list`` watch table.

    The WATCHERS column arrived with #801, printed beside the state so the
    derivation is checkable rather than taken on trust; tests read both from one
    parse for the same reason.
    """
    rows: dict[str, list[str]] = {}
    in_table = False
    for line in proc.stdout.splitlines():
        if line.startswith("ROLE") and "WATCH" in line:
            in_table = True
            continue
        if not in_table:
            continue
        if line.startswith(("FLOW_MAILBOX", "NOT LISTENING:", "UNKNOWN:")) or not line.strip():
            break
        parts = line.split()
        if len(parts) >= 3:
            rows[parts[0]] = [parts[1], parts[2]]
    return rows


def _session_lineage() -> dict[str, str]:
    """Declare THIS pytest process the Claude Code session, for one call (#1253).

    Since #1228 a live watcher reads `armed` only when a session is in its
    ancestry; with no session it is a confirmed `no-wake`. Tests that expect
    `armed`/`stale` from a watcher they Popen themselves must therefore SAY who
    the session is - otherwise the verdict depends on whether pytest happened to
    be launched from inside a session that owns a socket: green on one box, red
    on another, on the same commit. ``os.getpid()`` is the xdist worker, which is
    the direct parent of every watcher these fixtures start.

    Opt-in per call, never a suite default: the orphan and unknown-lineage cases
    (``TestWakeability``) must keep asking the real question.
    """
    return {"FLOW_WAVE_SESSION_PIDS": str(os.getpid())}


def _live_watcher(
    tmp: Path,
    role: str,
    wave: str,
    timeout: int = 30,
    env_extra: dict[str, str] | None = None,
):
    """Start a REAL blocking watcher and wait until its heartbeat exists.

    The #801 state is fused from the live process table, so a test that wants
    ``armed`` must run an actual process - a stamped heartbeat alone is exactly
    what no longer means armed.
    """
    env = os.environ.copy()
    env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp / "mb")
    env.update(env_extra or {})
    proc = subprocess.Popen(
        ["bash", str(MAILBOX), "watch", "--role", role, "--wave", wave,
         "--timeout", str(timeout), "--interval", "1", "--consume"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
    )
    wf = _watch_file(tmp, wave, role)
    deadline = time.time() + 15
    while not wf.exists() and time.time() < deadline:
        time.sleep(0.05)
    assert wf.exists(), "watch never armed"
    return proc


def _run_at(tmp: Path, now: str, *args: str, timeout: int = 60, **envextra: str):
    """``_run`` with the clock pinned, so heartbeat ages are deterministic."""
    env = os.environ.copy()
    env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp / "mb")
    env["FLOW_WAVE_NOW"] = now
    env.update(envextra)
    return subprocess.run(
        ["bash", str(MAILBOX), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=timeout,
    )


@requires_bash
class TestWatchHeartbeat:
    """Arming the watch was the one element of participation that left NO trace
    (#778): a worker could be live, verified and brief-current in the #638
    roster and still be completely deaf. The heartbeat is that trace.
    """

    def test_no_watch_leaves_no_heartbeat(self, tmp_path: Path) -> None:
        """The negative precondition the rest of the suite rests on: sending
        alone must not stamp anything, or `absent` could never mean anything.
        """
        _run(tmp_path, "send", "--wave", WAVE, "--to", "1", "--body", "assignment")
        assert not _watch_file(tmp_path, WAVE, "1").exists()

    def test_watch_stamps_a_heartbeat_on_arm(self, tmp_path: Path) -> None:
        wf = _watch_file(tmp_path, WAVE, "1")
        assert not wf.exists()  # precondition: nothing armed yet
        _run(tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        assert wf.exists()
        assert wf.read_text().strip().isdigit()

    def test_watch_stamps_even_when_mail_is_already_waiting(self, tmp_path: Path) -> None:
        """The stamp happens BEFORE the unread check, so an arm that fires on
        its first poll still leaves the trace.
        """
        _run(tmp_path, "send", "--wave", WAVE, "--to", "1", "--body", "waiting")
        proc = _run(tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        assert _verdict(proc) == "mail"
        assert _watch_file(tmp_path, WAVE, "1").exists()

    def test_heartbeat_refreshes_while_the_watch_blocks(self, tmp_path: Path) -> None:
        """A KILLED watch must decay while a blocking one stays fresh - only a
        REFRESHING stamp separates those two, which is why the stamp is on every
        poll and re-reads the clock rather than reusing the arm-time value.
        """
        wf = _watch_file(tmp_path, WAVE, "1")
        proc = subprocess.Popen(
            [
                "bash", str(MAILBOX), "watch", "--role", "1", "--wave", WAVE,
                "--timeout", "30", "--interval", "1", "--consume",
            ],
            env={**os.environ, "FLOW_WAVE_MAILBOX_DIR": str(tmp_path / "mb")},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.time() + 10
            while not wf.exists() and time.time() < deadline:
                time.sleep(0.1)
            assert wf.exists(), "watch never stamped a heartbeat"
            first = wf.read_text().strip()
            # Wait for a stamp that is strictly newer than the first one.
            deadline = time.time() + 10
            while wf.read_text().strip() == first and time.time() < deadline:
                time.sleep(0.2)
            assert wf.read_text().strip() != first, "heartbeat froze at arm time"
        finally:
            proc.kill()
            proc.wait(timeout=10)

    def test_heartbeat_survives_the_watch_exiting(self, tmp_path: Path) -> None:
        """'died' and 'never armed' are operationally different answers, so the
        stamp is deliberately NOT removed on exit - erasing it would flatten
        them back into the one state #778 exists to split apart.
        """
        _run(tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        assert _watch_file(tmp_path, WAVE, "1").exists()


@requires_bash
class TestListWatchState:
    def test_list_reports_absent_before_any_watch(self, tmp_path: Path) -> None:
        _run(tmp_path, "send", "--wave", WAVE, "--to", "1", "--body", "assignment")
        proc = _run(tmp_path, "list", "--wave", WAVE)
        assert _watch_states(proc) == {"1": "absent"}
        assert "never armed" in proc.stdout

    def test_list_reports_armed_while_a_watcher_is_live(self, tmp_path: Path) -> None:
        """The positive control for the whole #801 fusion.

        A fix that reported `dead` unconditionally would satisfy every negative
        case in this file, so the direction that must still read `armed` is
        asserted with a REAL blocking watcher rather than a stamped heartbeat.
        """
        watcher = _live_watcher(tmp_path, "1", WAVE, env_extra=_session_lineage())
        try:
            proc = _run(tmp_path, "list", "--wave", WAVE, env_extra=_session_lineage())
            assert _watch_rows(proc)["1"] == ["armed", "1"]
            assert "NOT LISTENING:" not in proc.stdout
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_list_reports_dead_once_the_watcher_has_exited(self, tmp_path: Path) -> None:
        """The #801 regression, at the surface an orchestrator actually sweeps.

        `--timeout 0` arms, stamps, and exits - which is precisely the shape of
        a one-shot watch that has just delivered. The heartbeat is 10s old and
        looks perfectly healthy; nothing is listening.
        """
        _run_at(tmp_path, "1700000000", "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        proc = _run_at(tmp_path, "1700000010", "list", "--wave", WAVE)
        assert _watch_rows(proc)["1"] == ["dead", "0"]
        assert "10s ago" in proc.stdout  # the age is still reported, not hidden
        assert "NOT LISTENING:" in proc.stdout

    def test_list_roster_reports_WAKE_UNKNOWN_without_the_word_confirmed(
        self, tmp_path: Path
    ) -> None:
        """Direct pin for the roster line this is actually on, not just the
        incidental catch (issue #1402, CI PR #1415's first real run against
        this fix): `confirmed` is route_state's word alone (issue #814), and
        the WAKE-UNKNOWN roster line must never borrow it to mean "lineage
        unproven" - `TestSupervisorNeverAcknowledges.
        test_route_does_not_read_confirmed_on_a_supervisor_ack` caught this by
        accident, in an environment where SOCK_DIR happened to be missing; a
        direct test should not depend on that accident."""
        env = _wake_env(tmp_path, None)
        env["FLOW_WAVE_SOCK_DIR"] = str(tmp_path / "no-such-socket-dir")
        assert not (tmp_path / "no-such-socket-dir").exists()  # precondition
        orphan = _spawn_orphan_watch(env, "1", WAVE, tmp_path)
        try:
            proc = subprocess.run(
                ["bash", str(MAILBOX), "list", "--wave", WAVE],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert _watch_rows(proc)["1"][0] == "wake-unknown", proc.stdout
            assert "WAKE-UNKNOWN:" in proc.stdout
            assert "confirmed" not in proc.stdout
        finally:
            os.kill(orphan, 9)

    def test_a_fresh_heartbeat_alone_never_reads_armed(self, tmp_path: Path) -> None:
        """The bug in one assertion: age is not evidence anyone is listening.

        Pinned across the whole freshness range - at 0s, and just inside the
        stale threshold - because the defect was that ANY sub-threshold age
        rendered `armed`.
        """
        _run_at(tmp_path, "1700000000", "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        for now in ("1700000000", "1700000299"):
            proc = _run_at(tmp_path, now, "list", "--wave", WAVE)
            assert _watch_states(proc) == {"1": "dead"}, f"read as armed at {now}"

    def test_stale_needs_a_live_watcher_that_stopped_refreshing(
        self, tmp_path: Path
    ) -> None:
        """`stale` narrowed under #801 and is no longer reachable by age alone.

        A watch refreshes every poll, so an old heartbeat behind a LIVE process
        means hung or stopped - a different repair from a process that is simply
        gone, which is why the two words stayed distinct.
        """
        watcher = _live_watcher(tmp_path, "1", WAVE, env_extra=_session_lineage())
        try:
            # A far-future reader clock ages the live watcher's real stamp past
            # the 300s threshold without stopping the process.
            future = str(int(time.time()) + 9000)
            proc = _run_at(tmp_path, future, "list", "--wave", WAVE,
                           **_session_lineage())
            assert _watch_rows(proc)["1"] == ["stale", "1"]
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_stale_threshold_is_configurable(self, tmp_path: Path) -> None:
        """The #778 knob still moves the armed/stale line - for a LIVE watcher,
        the only case where that line still decides anything.
        """
        watcher = _live_watcher(tmp_path, "1", WAVE, env_extra=_session_lineage())
        try:
            future = str(int(time.time()) + 9000)
            proc = _run_at(tmp_path, future, "list", "--wave", WAVE,
                           FLOW_WAVE_WATCH_STALE_SECS="99999", **_session_lineage())
            assert _watch_states(proc) == {"1": "armed"}
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_unknown_watcher_count_is_never_rendered_as_clean(
        self, tmp_path: Path
    ) -> None:
        """A process table that cannot be read is UNCHECKED, not clean (#800).

        Rounding it to zero would report `dead` for healthy watches - this same
        bug wearing the opposite sign - so it gets its own state and its own
        advisory, kept apart from DEAF because it claims nothing either way.
        """
        _run_at(tmp_path, "1700000000", "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        proc = _run_at(tmp_path, "1700000010", "list", "--wave", WAVE,
                       FLOW_WAVE_WATCHER_SCAN="none")
        assert _watch_rows(proc)["1"] == ["unknown", "unknown"]
        assert "UNKNOWN:" in proc.stdout
        assert "NOT LISTENING:" not in proc.stdout

    @requires_ps
    def test_ps_fallback_lane_agrees_only_where_it_can_verify(self, tmp_path: Path) -> None:
        """The no-/proc lane is dead code on every host the suite runs on, so it
        would otherwise ship unexercised. Forced here.

        This test used to assert the two lanes ALWAYS "reach the same
        verdict" - the name issue #845 singled out as the assumption that
        made its own gap invisible: while a real watcher is armed, the
        `ps` lane cannot verify the match belongs to THIS mailbox
        (`FLOW_WAVE_MAILBOX_DIR` travels in the environment, which `ps -eo
        args` cannot see), so it now honestly answers `unknown` rather than
        a count it cannot back up - a DIFFERENT, correct verdict from the
        `/proc` lane's verified `armed`/`1`, not an agreement. The two
        lanes agree only in the one case that needs no verification: no
        match at all, which stays a confident `dead`.

        Skipped where `ps` is absent (the CI validate container): there the
        lane answers `unknown` for a different reason (`seen` never becomes
        1 - the `test_unknown_watcher_count_is_never_rendered_as_clean`
        case), not this one.
        """
        watcher = _live_watcher(tmp_path, "1", WAVE)
        try:
            proc = _run_at(tmp_path, str(int(time.time())), "list", "--wave", WAVE,
                           FLOW_WAVE_WATCHER_SCAN="ps")
            assert _watch_rows(proc)["1"] == ["unknown", "unknown"], (
                "a real watcher's match cannot be verified as OURS by this lane - "
                "it must not be reported as a confident 'armed' (issue #845)"
            )
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)
        proc = _run_at(tmp_path, str(int(time.time())), "list", "--wave", WAVE,
                       FLOW_WAVE_WATCHER_SCAN="ps")
        assert _watch_states(proc) == {"1": "dead"}, (
            "zero matches needs no verification - the one case where the lanes "
            "genuinely agree"
        )

    def test_json_carries_reader_mtime_and_watches(self, tmp_path: Path) -> None:
        """The registry joins on `reader` and reads `watches`, so both are part
        of the contract rather than incidental output (#778). `watchers` joined
        them in #801 - the roster renders the state, and a consumer checking the
        fusion needs the count it was derived from.
        """
        _run(tmp_path, "send", "--wave", WAVE, "--to", "1", "--body", "assignment")
        _run(tmp_path, "send", "--wave", WAVE, "--to", "orchestrator", "--from", "1", "--body", "hello")
        _run_at(tmp_path, "1700000000", "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        proc = _run_at(tmp_path, "1700000000", "list", "--wave", WAVE, "--json")
        payload = json.loads(proc.stdout.split("FLOW_MAILBOX")[0])
        by_box = {b["box"]: b for b in payload["boxes"]}
        assert by_box["outbox-1.md"]["reader"] == "1"
        assert by_box["inbox-1.md"]["reader"] == "orchestrator"
        assert by_box["outbox-1.md"]["mtime"] != "-"
        watches = {w["role"]: w for w in payload["watches"]}
        assert watches["1"]["state"] == "dead"
        assert watches["1"]["age_secs"] == 0
        assert watches["1"]["watchers"] == 0
        assert watches["orchestrator"]["state"] == "absent"
        assert watches["orchestrator"]["age_secs"] is None
        assert watches["orchestrator"]["watchers"] == 0

    def test_json_watchers_is_null_when_unknown(self, tmp_path: Path) -> None:
        """`null`, never 0 - the JSON consumer must be able to tell "nobody is
        listening" from "could not look" (#801).
        """
        _run_at(tmp_path, "1700000000", "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        proc = _run_at(tmp_path, "1700000000", "list", "--wave", WAVE, "--json",
                       FLOW_WAVE_WATCHER_SCAN="none")
        payload = json.loads(proc.stdout.split("FLOW_MAILBOX")[0])
        watches = {w["role"]: w for w in payload["watches"]}
        assert watches["1"]["watchers"] is None
        assert watches["1"]["state"] == "unknown"

    def test_a_role_that_armed_before_any_box_exists_is_still_reported(
        self, tmp_path: Path
    ) -> None:
        """Arming before the orchestrator sends anything is the HEALTHY order
        (worker step 4 runs at registration), so a box-only scan would miss
        exactly the roles doing it right.
        """
        watcher = _live_watcher(tmp_path, "1", WAVE, env_extra=_session_lineage())
        try:
            proc = _run(tmp_path, "list", "--wave", WAVE, env_extra=_session_lineage())
            assert "No mailboxes" in proc.stdout  # precondition: no box exists yet
            assert _watch_states(proc) == {"1": "armed"}
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_declared_lineage_decides_armed_not_the_host(self, tmp_path: Path) -> None:
        """The control for ``_session_lineage()`` itself (#1253).

        The same live watcher, with the declared session a LIVE process that is
        not in its ancestry, must read `no-wake`. Without this, the armed cases
        above could be passing through the unknown-lineage fallback (or a host
        socket) rather than because the declared session is their ancestor.
        """
        sibling = subprocess.Popen(["sleep", "60"])
        not_an_ancestor = {"FLOW_WAVE_SESSION_PIDS": str(sibling.pid)}
        watcher = _live_watcher(tmp_path, "1", WAVE, env_extra=not_an_ancestor)
        try:
            assert _pid_alive(sibling.pid)  # precondition: a real, live pid
            proc = _run(tmp_path, "list", "--wave", WAVE, env_extra=not_an_ancestor)
            assert _watch_rows(proc)["1"] == ["no-wake", "1"], proc.stdout
            proc = _run(tmp_path, "list", "--wave", WAVE, env_extra=_session_lineage())
            assert _watch_rows(proc)["1"] == ["armed", "1"], proc.stdout
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)
            sibling.kill()
            sibling.wait(timeout=10)


# --------------------------------------------------------------------------
# `watch --status` (issue #792 item 3) - a one-shot watch makes a bare
# unread count undiagnosable; --status reports the heartbeat plus whether a
# live watcher process currently holds the role.
# --------------------------------------------------------------------------


@requires_bash
class TestWatchStatus:
    def test_status_before_any_watch_is_absent_and_not_rearmed(
        self, tmp_path: Path
    ) -> None:
        proc = _run(tmp_path, "watch", "--status", "--role", "1", "--wave", WAVE)
        assert proc.returncode == 0
        assert _verdict(proc) == "status"
        assert _detail(proc, "FLOW_MAILBOX_WATCH_STATE") == "absent"
        assert _detail(proc, "FLOW_MAILBOX_REARMED") == "no"
        assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "0"
        assert "never armed" in proc.stdout

    def test_status_reports_rearmed_yes_while_a_watcher_is_live(
        self, tmp_path: Path
    ) -> None:
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env.update(_session_lineage())
        watcher = subprocess.Popen(
            [
                "bash", str(MAILBOX), "watch", "--role", "1", "--wave", WAVE,
                "--timeout", "30", "--interval", "1", "--consume",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        try:
            wf = _watch_file(tmp_path, WAVE, "1")
            deadline = time.time() + 10
            while not wf.exists() and time.time() < deadline:
                time.sleep(0.1)
            assert wf.exists(), "watch never armed"

            proc = _run(tmp_path, "watch", "--status", "--role", "1", "--wave", WAVE,
                        env_extra=_session_lineage())
            assert _detail(proc, "FLOW_MAILBOX_REARMED") == "yes"
            assert int(_detail(proc, "FLOW_MAILBOX_WATCHER_COUNT")) >= 1
            assert _detail(proc, "FLOW_MAILBOX_WATCH_STATE") == "armed"
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_status_reports_dead_after_the_watcher_exits(
        self, tmp_path: Path
    ) -> None:
        """The #801 regression test, and the exact line from the live wave.

        This assertion previously read ``WATCH_STATE == "armed"`` alongside
        ``WATCHER_COUNT == 0`` - the contradiction shipped as the contract. On
        the `docker-list` wave an orchestrator read that word and told three
        workers to do nothing; all three were deaf, one for ~50 minutes. The
        state is now fused from the count, so the word cannot disagree with the
        number beside it.
        """
        _run(tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        proc = _run(tmp_path, "watch", "--status", "--role", "1", "--wave", WAVE)
        assert _detail(proc, "FLOW_MAILBOX_REARMED") == "no"
        assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "0"
        assert _detail(proc, "FLOW_MAILBOX_WATCH_STATE") == "dead"
        # The heartbeat age survives the change - it is what separates "died
        # just now" from "died an hour ago", and it is all the stamp was ever
        # trustworthy for.
        assert _detail(proc, "FLOW_MAILBOX_WATCH_AGE").isdigit()
        # The human line must not bury the verdict behind a reassuring age.
        assert "DEAD" in proc.stdout
        assert "NOTHING is listening" in proc.stdout

    def test_status_reports_unknown_when_the_process_table_is_unreadable(
        self, tmp_path: Path
    ) -> None:
        """An unknowable answer is never rendered as a clean one (#800/#801)."""
        _run(tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0", "--consume")
        proc = _run_at(tmp_path, "1700000000", "watch", "--status", "--role", "1",
                       "--wave", WAVE, FLOW_WAVE_WATCHER_SCAN="none")
        assert _detail(proc, "FLOW_MAILBOX_WATCH_STATE") == "unknown"
        assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "unknown"
        assert _detail(proc, "FLOW_MAILBOX_REARMED") == "unknown"
        assert _verdict(proc) == "status"
        assert proc.returncode == 0  # advisory: it reports, it never blocks

    def test_a_status_query_is_not_itself_counted_as_a_watcher(
        self, tmp_path: Path
    ) -> None:
        """`watch --status` shares the watcher argv shape but watches nothing.

        Counting it made the instrument perturb its own reading: a status check
        running while a real watch armed made that arm refuse as a duplicate
        against a "watcher" that was only a query. Asserted through the arm
        guard, which is where the false positive actually bit.
        """
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        # A status query held open for the duration of the arm below.
        status = subprocess.Popen(
            ["bash", str(MAILBOX), "watch", "--status", "--role", "1", "--wave", WAVE],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
        )
        try:
            proc = _run(tmp_path, "watch", "--role", "1", "--wave", WAVE,
                        "--timeout", "0", "--consume")
            assert proc.returncode != 4, "a --status query was counted as a live watcher"
            assert _verdict(proc) != "duplicate"
        finally:
            status.kill()
            status.communicate(timeout=10)

    def test_one_watcher_counts_once_despite_its_own_subshells(
        self, tmp_path: Path
    ) -> None:
        """A command-substitution subshell is FORKED, so it inherits the
        watcher's argv verbatim and is indistinguishable from it by argv alone.

        One live watcher read as up to four while it ran its own poll - #792
        item 5's failure arriving by fork instead of by `bash -c`. Sampled
        repeatedly because the subshells are transient: a single sample can miss
        the window and pass against a broken count.
        """
        watcher = _live_watcher(tmp_path, "1", WAVE, env_extra=_session_lineage())
        try:
            for _ in range(12):
                proc = _run(tmp_path, "watch", "--status", "--role", "1", "--wave", WAVE,
                            env_extra=_session_lineage())
                assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "1"
                assert _detail(proc, "FLOW_MAILBOX_WATCH_STATE") == "armed"
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)


# --------------------------------------------------------------------------
# Duplicate watchers (issue #792 item 4) - a role is single-owner, so a
# second live watcher on the same role+wave is always a mistake.
# --------------------------------------------------------------------------


@requires_bash
class TestDuplicateWatchers:
    def _start_watcher(self, tmp_path: Path, role: str, wave: str):
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        proc = subprocess.Popen(
            [
                "bash", str(MAILBOX), "watch", "--role", role, "--wave", wave,
                "--timeout", "30", "--interval", "1", "--consume",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        wf = _watch_file(tmp_path, wave, role)
        deadline = time.time() + 10
        while not wf.exists() and time.time() < deadline:
            time.sleep(0.1)
        assert wf.exists(), "watcher never armed"
        return proc

    def test_second_watch_on_the_same_role_and_wave_is_refused(
        self, tmp_path: Path
    ) -> None:
        watcher = self._start_watcher(tmp_path, "1", WAVE)
        try:
            proc = _run(
                tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0",
                "--consume",
            )
            assert proc.returncode == 4
            assert _verdict(proc) == "duplicate"
            assert "already hold role '1'" in proc.stderr
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_watch_on_a_different_wave_is_not_a_duplicate(
        self, tmp_path: Path
    ) -> None:
        watcher = self._start_watcher(tmp_path, "1", "alpha")
        try:
            proc = _run(
                tmp_path, "watch", "--role", "1", "--wave", "beta", "--timeout", "0",
                "--consume",
            )
            assert proc.returncode == 5  # a plain timeout, not a duplicate refusal
            assert _verdict(proc) == "timeout"
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_watch_for_a_different_role_is_not_a_duplicate(
        self, tmp_path: Path
    ) -> None:
        watcher = self._start_watcher(tmp_path, "1", WAVE)
        try:
            proc = _run(
                tmp_path, "watch", "--role", "2", "--wave", WAVE, "--timeout", "0",
                "--consume",
            )
            assert proc.returncode == 5
            assert _verdict(proc) == "timeout"
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_after_the_watcher_dies_a_new_one_may_start(
        self, tmp_path: Path
    ) -> None:
        watcher = self._start_watcher(tmp_path, "1", WAVE)
        watcher.kill()
        watcher.communicate(timeout=10)
        proc = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0",
            "--consume",
        )
        assert proc.returncode == 5
        assert _verdict(proc) == "timeout"


# --------------------------------------------------------------------------
# `read --from` and the non-interactive destination requirement
# (issue #792 item 7).
# --------------------------------------------------------------------------


@requires_bash
class TestReadFromAndDestination:
    def test_from_narrows_to_one_correspondents_inbox(self, tmp_path: Path) -> None:
        _send(tmp_path, "orchestrator", "from worker 1", frm="1")
        _send(tmp_path, "orchestrator", "from worker 2", frm="2")
        proc = _run(
            tmp_path, "read", "--role", "orchestrator", "--wave", WAVE, "--from", "1",
        )
        assert _verdict(proc) == "read"
        body = _body(proc)
        assert "from worker 1" in body
        assert "from worker 2" not in body

        # The OTHER inbox is untouched - --from must not consume it too.
        other = _run(
            tmp_path, "read", "--role", "orchestrator", "--wave", WAVE, "--from", "2",
        )
        assert "from worker 2" in _body(other)

    def test_from_on_a_non_orchestrator_role_is_a_usage_error(
        self, tmp_path: Path
    ) -> None:
        proc = _run(
            tmp_path, "read", "--role", "1", "--wave", WAVE, "--from", "2",
        )
        assert proc.returncode == 2
        assert "--from" in proc.stderr

    def test_from_with_an_invalid_role_name_is_refused(self, tmp_path: Path) -> None:
        proc = _run(
            tmp_path, "read", "--role", "orchestrator", "--wave", WAVE,
            "--from", "../escape",
        )
        assert proc.returncode == 2
        assert "invalid" in proc.stderr

    def test_full_drain_non_interactively_without_a_destination_is_refused(
        self, tmp_path: Path
    ) -> None:
        """The undiscoverable hazard itself: draining every inbox at once with
        no copy anywhere but the terminal has destroyed message content when
        piped through a filter. subprocess-captured stdout is never a tty, so
        this exercises the same non-interactive path a real pipeline hits.
        """
        _send(tmp_path, "orchestrator", "one", frm="1")
        proc = _run(tmp_path, "read", "--role", "orchestrator", "--wave", WAVE)
        assert proc.returncode == 2
        assert "--out" in proc.stderr
        assert "--from" in proc.stderr
        assert "--peek" in proc.stderr
        # Refused before consuming: the mail must still be there afterward.
        proc2 = _run(tmp_path, "list", "--wave", WAVE)
        assert _detail(proc2, "FLOW_MAILBOX_UNREAD") == "1"

    def test_full_drain_with_peek_does_not_require_a_destination(
        self, tmp_path: Path
    ) -> None:
        _send(tmp_path, "orchestrator", "one", frm="1")
        proc = _run(
            tmp_path, "read", "--role", "orchestrator", "--wave", WAVE, "--peek",
        )
        assert _verdict(proc) == "read"
        assert "one" in _body(proc)

    def test_worker_read_is_unaffected_by_the_destination_requirement(
        self, tmp_path: Path
    ) -> None:
        """Only the orchestrator's multi-box drain is destructive-and-wide; a
        worker has exactly one box, so its everyday `read --role 1` must keep
        working non-interactively with no new flag, or #792 breaks scripts
        that never had this hazard in the first place.
        """
        _send(tmp_path, "1", "assignment")
        proc = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        assert _verdict(proc) == "read"
        assert "assignment" in _body(proc)


# --------------------------------------------------------------------------
# Explicit acknowledgement (issue #815)
#
# Cursor-on-output conflated SURFACING a message (printing it) with a
# recipient's confirmed RECEIPT of it - the same instant, driven by the same
# read/watch call. A dropped tool response, a truncated batch, or a `--out`
# destination that failed to write all silently and permanently lost the
# message: printing had already "consumed" it. These tests pin the fix:
# `--peek` never acknowledges anything, the durable receipt is the separate
# explicit `ack` verb bound to exact rev identities, and `--out` writes its
# destination BEFORE anything is acknowledged.
# --------------------------------------------------------------------------


@requires_bash
class TestAckIsSeparateFromSurfacing:
    def test_peek_never_acknowledges_so_a_dropped_response_still_replays(
        self, tmp_path: Path
    ) -> None:
        """The core #815 regression pin. A peek shows the message - simulating
        a tool call whose OUTPUT reached this test process - but the durable
        receipt (`ack`) is never called, simulating the response being lost
        before the calling agent acted on it. The message must still be
        recoverable through perfectly normal, repeated delivery - not through
        any special recovery path.
        """
        _send(tmp_path, "1", "assignment issue 815")
        first_peek = _run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek")
        assert "assignment issue 815" in _body(first_peek)

        second_peek = _run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek")
        assert _verdict(second_peek) == "read"
        assert "assignment issue 815" in _body(second_peek), (
            "a peeked-but-never-acked message must still be there - "
            "surfacing output must not itself be a receipt"
        )

        third_peek = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0",
            "--peek",
        )
        assert _verdict(third_peek) == "mail"
        assert "assignment issue 815" in _body(third_peek)

    def test_explicit_ack_after_a_peek_makes_the_message_stop_replaying(
        self, tmp_path: Path
    ) -> None:
        """The other half: once the caller genuinely has the content and acks
        it BY REV, it stops being replayed - the safe pattern this issue asks
        for (peek, confirm receipt, then ack)."""
        _send(tmp_path, "1", "assignment")
        peek = _run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek")
        rev = _detail(_run(tmp_path, "list", "--wave", WAVE), "FLOW_MAILBOX_UNREAD")
        assert rev == "1"
        assert "assignment" in _body(peek)

        ack = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "1")
        assert _verdict(ack) == "acked"
        assert _detail(ack, "FLOW_MAILBOX_ACKED") == "1"

        again = _run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek")
        assert _verdict(again) == "empty"

    def test_bare_read_still_acknowledges_as_the_named_legacy_mode(
        self, tmp_path: Path
    ) -> None:
        """Unchanged from before #815: a bare (non-peek) read is the
        documented legacy convenience and keeps acknowledging what it prints,
        so routine callers that never adopt explicit ack are not broken."""
        _send(tmp_path, "1", "routine")
        first = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        assert "routine" in _body(first)
        second = _run(tmp_path, "read", "--role", "1", "--wave", WAVE)
        assert _verdict(second) == "empty"

    def test_watch_consume_still_acknowledges_as_the_named_legacy_mode(
        self, tmp_path: Path
    ) -> None:
        _send(tmp_path, "1", "routine")
        first = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0",
            "--consume",
        )
        assert _verdict(first) == "mail"
        second = _run(
            tmp_path, "watch", "--role", "1", "--wave", WAVE, "--timeout", "0",
            "--consume",
        )
        assert _verdict(second) == "timeout"


@requires_bash
class TestAckBindsToExactIdentity:
    def test_ack_a_middle_rev_leaves_the_others_unread(self, tmp_path: Path) -> None:
        """Out-of-order / partial-batch receipt (#815 acceptance item 2): a
        later ack must not be able to silently imply an earlier, unseen one."""
        _send(tmp_path, "1", "one")
        _send(tmp_path, "1", "two")
        _send(tmp_path, "1", "three")

        ack = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "2")
        assert _verdict(ack) == "acked"

        remaining = _body(_run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek"))
        assert "one" in remaining
        assert "three" in remaining
        assert "two" not in remaining

    def test_ack_accepts_a_comma_separated_list(self, tmp_path: Path) -> None:
        _send(tmp_path, "1", "one")
        _send(tmp_path, "1", "two")
        _send(tmp_path, "1", "three")
        ack = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "1,3")
        assert _detail(ack, "FLOW_MAILBOX_ACKED") == "2"
        remaining = _body(_run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek"))
        assert "two" in remaining
        assert "one" not in remaining
        assert "three" not in remaining

    def test_ack_is_idempotent(self, tmp_path: Path) -> None:
        _send(tmp_path, "1", "one")
        first = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "1")
        assert _verdict(first) == "acked"
        second = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "1")
        assert _verdict(second) == "acked"
        # Still exactly one entry recorded, not two - re-acking must not
        # grow the ack set or otherwise misbehave on repetition.
        ack_file = tmp_path / "mb" / WAVE / ".ack-outbox-1.md"
        assert ack_file.read_text().split() == ["1"]

    def test_ack_refuses_a_rev_that_does_not_exist_yet(self, tmp_path: Path) -> None:
        """Acknowledging a message you could not have received is refused,
        not silently accepted and ignored (#815 acceptance item 1's mirror:
        an ack must correspond to something that was actually sent)."""
        _send(tmp_path, "1", "only message")
        proc = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "99")
        assert proc.returncode == 2
        assert "99" in proc.stderr
        # Refused, not partially applied: rev 1 must remain unaffected either.
        still_there = _body(_run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek"))
        assert "only message" in still_there

    def test_ack_refuses_when_the_batch_contains_one_bad_rev(
        self, tmp_path: Path
    ) -> None:
        """A batch ack is all-or-nothing: one invalid rev in the list must not
        silently apply the valid ones and drop the bad one."""
        _send(tmp_path, "1", "one")
        proc = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "1,99")
        assert proc.returncode == 2
        remaining = _body(_run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek"))
        assert "one" in remaining, "rev 1 must not have been acked by a refused batch"

    def test_ack_revs_are_not_pathname_expanded(self, tmp_path: Path) -> None:
        """`[1]` is not a revision, whatever the cwd holds (#972 counter-model review).

        The rev list used to be split with an unquoted expansion, which also
        GLOBBED each token: with a file named `1` in the cwd, `--revs '[1]'`
        reached the validator as `1` and acked a message nobody named.
        """
        _send(tmp_path, "1", "only message")
        cwd = tmp_path / "cwd"
        cwd.mkdir()
        (cwd / "1").write_text("")
        assert (cwd / "1").exists(), "precondition: the glob needs a file to match"
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        proc = subprocess.run(
            ["bash", str(MAILBOX), "ack", "--role", "1", "--wave", WAVE, "--revs", "[1]"],
            capture_output=True, text=True, env=env, cwd=cwd, check=False, timeout=60,
        )
        assert proc.returncode == 2, proc.stdout + proc.stderr
        still_there = _body(_run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek"))
        assert "only message" in still_there, "rev 1 must not have been acked via a glob"

    def test_ack_refuses_a_bad_rev_after_a_newline(self, tmp_path: Path) -> None:
        """Every rev reaches the all-or-nothing validator, across newlines too.

        A line-bounded split read only `1` from `1,<newline>999`, acked it and
        reported success - the batch guarantee bypassed (#972 review, pass 2).
        """
        _send(tmp_path, "1", "one")
        proc = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "1,\n999")
        assert proc.returncode == 2, proc.stdout + proc.stderr
        remaining = _body(_run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek"))
        assert "one" in remaining, "rev 1 must not have been acked by a refused batch"

    def test_reader_of_box_keeps_an_option_like_reader_name(self) -> None:
        """A reader named `-n` is a name, not an `echo` flag (#972 counter-model review)."""
        script = (
            'source <(sed -n "/^reader_of_box() {/,/^}/p" "$1"); '
            'reader_of_box /x/outbox--n.md; reader_of_box /x/outbox--e.md'
        )
        proc = subprocess.run(
            ["bash", "-c", script, "_", str(MAILBOX)],
            capture_output=True, text=True, check=False, timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.splitlines() == ["-n", "-e"]

    def test_ack_all_unacked_acks_everything_currently_unread(
        self, tmp_path: Path
    ) -> None:
        _send(tmp_path, "1", "one")
        _send(tmp_path, "1", "two")
        proc = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--all-unacked")
        assert _detail(proc, "FLOW_MAILBOX_ACKED") == "2"
        assert _verdict(_run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek")) == "empty"

    def test_ack_with_no_box_yet_is_empty_not_an_error(self, tmp_path: Path) -> None:
        proc = _run(tmp_path, "ack", "--role", "9", "--wave", WAVE, "--all-unacked")
        assert proc.returncode == 0
        assert _verdict(proc) == "empty"

    def test_ack_requires_revs_or_all_unacked(self, tmp_path: Path) -> None:
        _send(tmp_path, "1", "one")
        proc = _run(tmp_path, "ack", "--role", "1", "--wave", WAVE)
        assert proc.returncode == 2
        assert "--revs" in proc.stderr
        assert "--all-unacked" in proc.stderr


@requires_bash
class TestAckOnOrchestratorMultiBox:
    def test_revs_without_disambiguation_is_a_usage_error(
        self, tmp_path: Path
    ) -> None:
        _send(tmp_path, "orchestrator", "from A", frm="A")
        proc = _run(
            tmp_path, "ack", "--role", "orchestrator", "--wave", WAVE, "--revs", "1",
        )
        assert proc.returncode == 2
        assert "--from" in proc.stderr

    def test_from_disambiguates_which_inbox(self, tmp_path: Path) -> None:
        _send(tmp_path, "orchestrator", "from A", frm="A")
        _send(tmp_path, "orchestrator", "from B", frm="B")
        ack = _run(
            tmp_path, "ack", "--role", "orchestrator", "--wave", WAVE,
            "--from", "A", "--revs", "1",
        )
        assert _verdict(ack) == "acked"
        a_peek = _body(_run(
            tmp_path, "read", "--role", "orchestrator", "--wave", WAVE,
            "--from", "A", "--peek",
        ))
        b_peek = _body(_run(
            tmp_path, "read", "--role", "orchestrator", "--wave", WAVE,
            "--from", "B", "--peek",
        ))
        assert "from A" not in a_peek
        assert "from B" in b_peek

    def test_box_disambiguates_which_inbox(self, tmp_path: Path) -> None:
        _send(tmp_path, "orchestrator", "from A", frm="A")
        ack = _run(
            tmp_path, "ack", "--role", "orchestrator", "--wave", WAVE,
            "--box", "inbox-A.md", "--revs", "1",
        )
        assert _verdict(ack) == "acked"

    def test_all_unacked_spans_every_inbox(self, tmp_path: Path) -> None:
        _send(tmp_path, "orchestrator", "from A", frm="A")
        _send(tmp_path, "orchestrator", "from B", frm="B")
        ack = _run(
            tmp_path, "ack", "--role", "orchestrator", "--wave", WAVE, "--all-unacked",
        )
        assert _detail(ack, "FLOW_MAILBOX_ACKED") == "2"
        proc = _run(tmp_path, "read", "--role", "orchestrator", "--wave", WAVE, "--peek")
        assert _verdict(proc) == "empty"


@requires_bash
class TestOutWriteBeforeAck:
    def test_a_failed_out_destination_leaves_mail_unacknowledged(
        self, tmp_path: Path
    ) -> None:
        """Reproduces the exact #815 evidence: a --out destination that
        cannot be written must not consume the message it failed to durably
        copy. Using an existing directory as the destination path forces the
        write to fail the same way the issue's repro did.
        """
        _send(tmp_path, "1", "must survive a failed --out")
        bad_dest = tmp_path / "not_a_file"
        bad_dest.mkdir()
        proc = _run(
            tmp_path, "read", "--role", "1", "--wave", WAVE, "--out", str(bad_dest),
        )
        assert proc.returncode == 2
        assert "--out" in proc.stderr

        still_unread = _run(tmp_path, "list", "--wave", WAVE)
        assert _detail(still_unread, "FLOW_MAILBOX_UNREAD") == "1"
        recovered = _body(_run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek"))
        assert "must survive a failed --out" in recovered

    def test_a_successful_out_destination_does_acknowledge(
        self, tmp_path: Path
    ) -> None:
        """The positive control - --out is not disabled, it is reordered: a
        SUCCESSFUL write still lets a non-peek read acknowledge afterward."""
        _send(tmp_path, "1", "goes to disk")
        dest = tmp_path / "copy.md"
        proc = _run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--out", str(dest))
        assert _verdict(proc) == "read"
        assert "goes to disk" in dest.read_text()
        assert _verdict(_run(tmp_path, "read", "--role", "1", "--wave", WAVE)) == "empty"

    def test_orchestrator_wide_out_write_failure_leaves_all_boxes_unacknowledged(
        self, tmp_path: Path
    ) -> None:
        _send(tmp_path, "orchestrator", "from A", frm="A")
        _send(tmp_path, "orchestrator", "from B", frm="B")
        bad_dest = tmp_path / "not_a_file2"
        bad_dest.mkdir()
        proc = _run(
            tmp_path, "read", "--role", "orchestrator", "--wave", WAVE,
            "--out", str(bad_dest),
        )
        assert proc.returncode == 2
        listing = _run(tmp_path, "list", "--wave", WAVE)
        assert _detail(listing, "FLOW_MAILBOX_UNREAD") == "2"


@requires_bash
class TestListReportsAcked:
    def test_list_shows_acked_count_distinct_from_unread(self, tmp_path: Path) -> None:
        _send(tmp_path, "1", "one")
        _send(tmp_path, "1", "two")
        _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "1")
        proc = _run(tmp_path, "list", "--wave", WAVE, "--json")
        payload = json.loads(_body(proc))
        box = next(b for b in payload["boxes"] if b["box"] == "outbox-1.md")
        assert box["acked"] == 1
        assert box["unread"] == 1
        assert box["rev"] == 2

    def test_acked_count_survives_across_processes(self, tmp_path: Path) -> None:
        """Acknowledgement is durable state, not per-invocation - a later,
        independent process must see what an earlier one acked."""
        _send(tmp_path, "1", "one")
        _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "1")
        proc = _run(tmp_path, "list", "--wave", WAVE)
        assert _detail(proc, "FLOW_MAILBOX_UNREAD") == "0"


@requires_bash
class TestAckMigrationIsConservative:
    def test_a_wave_dir_with_no_ack_file_yet_treats_everything_as_unacknowledged(
        self, tmp_path: Path
    ) -> None:
        """A box that predates #815 has no `.ack-<box>` file at all. Its
        absence must mean 'nothing acknowledged', never 'everything up to
        some old cursor was implicitly acknowledged' - the compatible,
        non-silent migration direction the issue requires."""
        _send(tmp_path, "1", "pre-existing message")
        ack_dir = tmp_path / "mb" / WAVE
        assert not (ack_dir / ".ack-outbox-1.md").exists()  # precondition
        proc = _run(tmp_path, "list", "--wave", WAVE)
        assert _detail(proc, "FLOW_MAILBOX_UNREAD") == "1"


# --------------------------------------------------------------------------
# Route readiness (issue #814)
#
# "Is a watcher process polling" (#801's fused state) answers a different
# question from "has anything actually been received" - and #821 already
# proved the first cannot be trusted as a proxy for the second. `route`
# answers the second from ack evidence (#815) instead: FOUR states, not
# three, because an empty box must never read as `confirmed` - that would be
# reporting success by checking nothing, the same defect found the same day
# in #816/#821/#828.
# --------------------------------------------------------------------------


def _routes(proc: subprocess.CompletedProcess[str]) -> dict[str, str]:
    """``{role: route_state}`` from the text ``list`` ROUTE table."""
    lines = proc.stdout.splitlines()
    try:
        header = [line for line in lines if line.startswith("ROLE") and "ROUTE" in line][0]
        start = lines.index(header) + 1
    except IndexError:
        return {}
    out: dict[str, str] = {}
    for line in lines[start:]:
        if not line.strip() or line.startswith(("NOT LISTENING", "UNKNOWN", "UNCONFIRMED", "FLOW_MAILBOX")):
            break
        parts = line.split()
        if len(parts) >= 2:
            out[parts[0]] = parts[1]
    return out


@requires_bash
class TestRouteReadiness:
    def test_a_box_with_no_messages_is_unknown_never_confirmed(
        self, tmp_path: Path
    ) -> None:
        """The core #814 correction: an empty box is not evidence the route
        works, only evidence nothing has tested it."""
        _send(tmp_path, "1", "for role 1")
        _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--all-unacked")
        # role "2" has never been sent to at all.
        proc = _run(tmp_path, "list", "--wave", WAVE)
        routes = _routes(proc)
        assert routes.get("1") == "confirmed"
        assert "2" not in routes  # never sent to - not even a row, let alone confirmed

    def test_an_unacked_message_younger_than_the_bound_is_pending(
        self, tmp_path: Path
    ) -> None:
        _send(tmp_path, "1", "fresh")
        proc = _run(tmp_path, "list", "--wave", WAVE)
        assert _routes(proc)["1"] == "pending"

    def test_an_unacked_message_older_than_the_bound_is_unconfirmed(
        self, tmp_path: Path
    ) -> None:
        _send(tmp_path, "1", "stale")
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_NOW"] = str(int(time.time()) + 1000)
        env["FLOW_WAVE_ROUTE_UNCONFIRMED_SECS"] = "900"
        proc = subprocess.run(
            ["bash", str(MAILBOX), "list", "--wave", WAVE],
            capture_output=True, text=True, env=env, check=False,
        )
        assert _routes(proc)["1"] == "unconfirmed"
        assert "UNCONFIRMED" in proc.stdout

    def test_a_fully_acked_box_is_confirmed(self, tmp_path: Path) -> None:
        _send(tmp_path, "1", "received")
        _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--all-unacked")
        proc = _run(tmp_path, "list", "--wave", WAVE)
        assert _routes(proc)["1"] == "confirmed"

    def test_the_bound_is_env_overridable(self, tmp_path: Path) -> None:
        """Testable without sleeping - the same pattern
        FLOW_WAVE_WATCH_STALE_SECS already uses for the watch heartbeat."""
        _send(tmp_path, "1", "borderline")
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_NOW"] = str(int(time.time()) + 5)
        env["FLOW_WAVE_ROUTE_UNCONFIRMED_SECS"] = "1"
        proc = subprocess.run(
            ["bash", str(MAILBOX), "list", "--wave", WAVE],
            capture_output=True, text=True, env=env, check=False,
        )
        assert _routes(proc)["1"] == "unconfirmed"

    def test_orchestrator_route_is_the_worst_across_every_inbox(
        self, tmp_path: Path
    ) -> None:
        """A role reading multiple boxes (the orchestrator) needs the box
        that is FAILING, not the box that is not."""
        _send(tmp_path, "orchestrator", "from A - will be acked", frm="A")
        _run(
            tmp_path, "ack", "--role", "orchestrator", "--wave", WAVE,
            "--from", "A", "--all-unacked",
        )
        _send(tmp_path, "orchestrator", "from B - stays unacked", frm="B")
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_NOW"] = str(int(time.time()) + 1000)
        proc = subprocess.run(
            ["bash", str(MAILBOX), "list", "--wave", WAVE],
            capture_output=True, text=True, env=env, check=False,
        )
        assert _routes(proc)["orchestrator"] == "unconfirmed"

    def test_json_carries_route_as_a_sibling_of_watch_not_merged_into_it(
        self, tmp_path: Path
    ) -> None:
        """The #801 lesson enforced in the schema: watch.state answers 'is a
        process polling', route.state answers 'has anything been
        acknowledged since' - fusing them reproduces #801's contradictory
        one-liner in a new shape."""
        _send(tmp_path, "1", "one")
        proc = _run(tmp_path, "list", "--wave", WAVE, "--json")
        payload = json.loads(_body(proc))
        assert "routes" in payload
        assert "watches" in payload
        route_row = next(r for r in payload["routes"] if r["role"] == "1")
        assert route_row["state"] == "pending"
        assert "state" in route_row and set(route_row.keys()) == {"role", "state"}


# --------------------------------------------------------------------------
# Supervision (issue #814)
#
# A detached daemon that keeps a `watch` listening for a role continuously,
# so nothing conversational has to remember to re-arm it after every wake -
# the "forgotten re-arm" failure (documented on issue #815's own incident
# comment: a 25-minute deafness, caught only because a DIFFERENT session
# noticed the silence from outside) becomes structurally impossible for
# whatever owns this process.
# --------------------------------------------------------------------------


def _supervise_pidfile(tmp: Path, wave: str, role: str) -> Path:
    return tmp / "mb" / wave / f".supervise-{role}.pid"


def _supervise_log(tmp: Path, wave: str, role: str) -> Path:
    return tmp / "mb" / wave / f".supervise-{role}.log"


def _wait_for(predicate, timeout: float = 10.0, interval: float = 0.1) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except FileNotFoundError:
            # A predicate that reads a file racing its own creation (several
            # callers do `lambda: "..." in some_path.read_text()` without a
            # prior `.exists()` guard) must read as "not yet", not as a
            # reason to abort before the caller's own timeout (issue #1404,
            # Nit Store #864 comment 5982428923). The file genuinely not
            # existing YET is exactly the condition this function exists to
            # wait out - a predicate that still cannot read it once the
            # deadline passes raises normally from the final call below,
            # which is NOT swallowed, so a predicate that is simply wrong
            # (a typo'd path, for instance) still surfaces its own error
            # rather than silently reading as "timed out".
            pass
        time.sleep(interval)
    return predicate()


def test_wait_for_treats_a_file_racing_its_own_creation_as_not_yet(
    tmp_path: Path,
) -> None:
    """The exact bug issue #1404 (Nit Store #864 comment 5982428923) names:
    `_wait_for(lambda: "..." in log.read_text())` aborted on the FIRST poll
    when the file did not exist yet, rather than waiting out the timeout it
    was given - observed in CI (pipeline 2984) as a `FileNotFoundError`
    reading a supervise daemon's own log, 1 of 7126 tests, on a PR that
    never touched the mailbox.

    Deterministic, no daemon or timing luck involved: the file genuinely
    does not exist for the first ~0.2s of the wait, on a background thread
    this test controls directly."""
    target = tmp_path / "appears-after-a-delay.txt"
    assert not target.exists()  # precondition: the race this reproduces

    def write_after_delay() -> None:
        time.sleep(0.2)
        target.write_text("ready")

    writer = threading.Thread(target=write_after_delay)
    writer.start()
    try:
        assert _wait_for(lambda: target.read_text() == "ready", timeout=2)
    finally:
        writer.join(timeout=5)


def test_wait_for_still_raises_a_predicate_that_never_finds_its_file(
    tmp_path: Path,
) -> None:
    """The other half: catching `FileNotFoundError` during polling must not
    turn into silently swallowing a predicate that is simply WRONG (a
    typo'd path, a file nothing ever creates). The final, post-deadline
    call is deliberately not wrapped, so a file that never appears still
    raises - never reads as an ordinary `False` timeout."""
    target = tmp_path / "nothing-ever-creates-this.txt"
    with pytest.raises(FileNotFoundError):
        _wait_for(lambda: target.read_text() == "ready", timeout=0.3)


def _pid_from(path: Path, timeout: float = 10.0) -> int:
    """The pid written to `path`, once it has actually been WRITTEN (issue #1685).

    `echo $pid > file` creates the file - the redirect opens and truncates it -
    BEFORE it writes the pid, so "the file exists" is true for a short window
    in which the file is empty. A reader that waits for existence and then
    reads lands in that window some of the time, and `int('')` raises: that
    redded `main` on an unrelated merge (push pipeline 3663). The readiness
    condition is the CONTENT, so this waits for digits. A missing file and an
    empty one both mean "not yet"; a file that never holds a pid fails here,
    naming what it held, rather than returning something.
    """

    def _written() -> bool:
        return path.read_text().strip().isdigit()

    held = "<missing>"
    try:
        ready = _wait_for(_written, timeout=timeout)
    except FileNotFoundError:
        ready = False
    if not ready:
        try:
            held = repr(path.read_text())
        except FileNotFoundError:
            pass
        raise AssertionError(f"{path} never held a pid within {timeout}s (held {held})")
    return int(path.read_text().strip())


def test_pid_from_does_not_accept_a_pidfile_that_exists_but_is_still_empty(tmp_path):
    """THE RED CASE for #1685: the file exists, and the pid is not in it yet.

    This is the window `echo $pid > file` opens. Waiting for `path.exists` and
    then reading raises `ValueError` here - measured against that logic before
    this helper replaced it. The writer is released only after the reader has
    had time to poll the empty file, so the window is certain, not raced for.
    """
    pidfile = tmp_path / "child.pid"
    pidfile.write_text("")
    assert pidfile.exists() and pidfile.read_text() == "", "precondition: present and empty"

    writer = threading.Timer(0.4, lambda: pidfile.write_text("4242\n"))
    writer.start()
    try:
        assert _pid_from(pidfile, timeout=5) == 4242
    finally:
        writer.join()


def test_pid_from_fails_at_the_deadline_when_no_pid_is_ever_written(tmp_path):
    """The other half: an empty file, or none at all, must not return a pid."""
    empty = tmp_path / "empty.pid"
    empty.write_text("")
    with pytest.raises(AssertionError, match="never held a pid"):
        _pid_from(empty, timeout=0.3)
    absent = tmp_path / "absent.pid"
    assert not absent.exists(), "precondition: nothing creates this file"
    with pytest.raises(AssertionError, match="never held a pid"):
        _pid_from(absent, timeout=0.3)


def _daemon_pid(tmp: Path, wave: str, role: str) -> int:
    return _pid_from(_supervise_pidfile(tmp, wave, role), timeout=10)


def _inner_watch(daemon: int) -> int | None:
    """The pid of the `watch` a supervise daemon is blocked in, or None.

    Read from the kernel's process tree and the child's POSITIONAL verb
    (`bash <script> watch ...`), so the registry `get` the daemon also forks is
    never mistaken for it.
    """
    for child in _descendants(daemon):
        argv = _argv(child)
        if len(argv) >= 3 and argv[1].endswith("/flow-wave-mailbox.sh") and argv[2] == "watch":
            return child
    return None


def _pid_alive(pid: int) -> bool:
    """Alive meaning "a running process holds this pid" - a ZOMBIE IS DEAD.

    This was `os.kill(pid, 0)`, which also succeeds for a zombie: a daemon that
    had exited but not yet been reaped by whatever it was reparented to read as
    alive. `kill_supervise_daemon` waits with the zombie-excluding check, so a
    test that asserted death with this one straight after it was racing the
    REAPER, not the daemon - pipeline 2815's `assert not True` (issue #1311),
    reproduced with an unreaped child. One definition, the reaper's own.
    """
    return _pid_not_zombie(pid)


def test_an_unreaped_zombie_is_not_alive() -> None:
    """THE #1311 RED CASE for `_pid_alive`: a killed-but-unreaped child.

    The child is ours and deliberately NOT waited on, so it stays a zombie - the
    state a reparented daemon sits in until its new parent reaps it, which a
    loaded host delays. The kill(0) definition answered True here (pipeline
    2815's `assert not True`); the reaper's own verdict says gone.
    """
    child = subprocess.Popen(["sleep", "300"], start_new_session=True)
    try:
        assert kill_supervise_daemon(child.pid) is True
        state = Path(f"/proc/{child.pid}/stat").read_text().rsplit(") ", 1)[1][0]
        assert state == "Z", f"precondition: the child is an unreaped zombie (state {state})"
        assert not _pid_alive(child.pid)
    finally:
        child.wait(timeout=10)


def _children_of(pid: int) -> list[int]:
    """Direct child PIDs of ``pid``, read from the kernel - no `pgrep`, no
    PATH dependency (issue #814: the CI image ships no procps, and this
    needs no binary guard because it needs no binary at all)."""
    try:
        raw = Path(f"/proc/{pid}/task/{pid}/children").read_text()
    except OSError:
        return []
    return [int(p) for p in raw.split()]


def _cmdline(pid: int) -> list[str]:
    """A process's real argv, NUL-separated in /proc - never a flattened
    command line to `pgrep -f`-style substring-match against, which is the
    anti-pattern issue #821 documents (a wrapper's own text can contain the
    pattern it is searching for)."""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    return [p.decode(errors="replace") for p in raw.split(b"\0") if p]


# --------------------------------------------------------------------------
# Transition witnesses (issue #2040)
#
# A fixed `time.sleep(N)` before an assertion is a GUESS that the process under
# test has reached the step the assertion depends on: wasted time on a quiet
# host, and on a loaded one an assertion that runs too early - and passes or
# fails for a reason that is not the one it names. These wait for the step
# itself, bounded. None of them can be satisfied by a timeout, by the process
# dying first, or by a different process: each answers short of its target,
# and the caller's assert says what was missing.
#
# Every one of them reads the kernel's process tree (/proc), as `_children_of`
# above already does (issue #814: no procps in the CI image).


def _flag(argv: list[str], name: str) -> str | None:
    """The value after `name` in an argv, or None when it is absent."""
    for i, arg in enumerate(argv[:-1]):
        if arg == name:
            return argv[i + 1]
    return None


def _inner_watch_child(daemon: int) -> int | None:
    """The supervise daemon's inner `watch`, as a DIRECT child only.

    `_inner_watch` walks every descendant, which answers "is a watch there".
    It cannot COUNT cycles: the watch's own command-substitution subshells
    carry its argv byte for byte, so one cycle can show several `watch` pids
    below the daemon. The daemon starts exactly one direct `watch` child per
    loop iteration (`bash "$0" watch --role R --wave W ... &`), for its OWN
    role and wave, so a child is that watch only when its `--role` and
    `--wave` match the daemon's.
    """
    daemon_argv = _cmdline(daemon)
    role, wave = _flag(daemon_argv, "--role"), _flag(daemon_argv, "--wave")
    if role is None:
        return None
    for child in _children_of(daemon):
        argv = _cmdline(child)
        if (len(argv) >= 3 and argv[1].endswith("flow-wave-mailbox.sh") and argv[2] == "watch"
                and _flag(argv, "--role") == role and _flag(argv, "--wave") == wave):
            return child
    return None


def _await_daemon_cycles(
    daemon: int, cycles: int, *, after_trigger: bool = False, timeout: float = 30.0,
) -> int:
    """Wait for `cycles` supervise-daemon loop iterations; return how many were seen.

    One iteration runs the top-of-loop checks (owner, wave-gone, release,
    wave-wide liveness) and only THEN starts its inner watch, so each distinct
    inner-watch pid is one completed pass through those checks that decided
    to keep supervising. The previous inner watch's exit has also run
    `check_awaiting_reply` by then.

    `after_trigger=True` counts only iterations whose checks provably ran
    after this call, so call it straight after the trigger (a send, a wipe).
    An inner watch already running at the call began its checks before the
    trigger and never counts. With none running, the daemon may be inside its
    checks at this very moment, so the first new one does not count either.

    Returns at once, short of `cycles`, when the daemon is gone: a daemon
    that exited never "kept supervising", however many cycles it ran first.
    """
    seen: set[int] = set()
    uncounted = 0
    if after_trigger:
        current = _inner_watch_child(daemon)
        if current is None:
            uncounted = 1
        else:
            seen.add(current)
    counted = 0
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_alive(daemon):
            return counted
        child = _inner_watch_child(daemon)
        if child is not None and child not in seen:
            seen.add(child)
            if uncounted:
                uncounted -= 1
            else:
                counted += 1
                if counted >= cycles:
                    return counted
        # Every inner watch here lives >= 1 s (--interval 1, --timeout >= 1),
        # so 50 ms polling cannot step over one.
        time.sleep(0.05)
    return counted


def _watch_between_polls(watch: int) -> bool:
    """True once `watch` has finished a poll that found nothing and is in its
    `sleep "$INTERVAL"`.

    The heartbeat cannot say this: `watch` stamps it BEFORE the unread check
    (so an arm that fires at once still leaves a trace, #778), so a stamp can
    exist before the first poll has any answer. A `sleep` child exists only
    after the loop passed its unread check and its timeout check.
    """
    return any(
        os.path.basename((_cmdline(c) or [""])[0]) == "sleep" for c in _children_of(watch)
    )


def _await_heartbeat_stamps(
    wf: Path, watch: int, stamps: int, *, timeout: float = 15.0, baseline: str | None = None,
) -> int:
    """Wait for `stamps` NEW heartbeat values from a live `watch`; return the count.

    After its first poll, a watch stamps only once it has slept, bumped
    WAITED and passed its owner-gone check, so each new value after the one
    read here is one completed owner check that let it keep polling. Stamps
    are whole epoch seconds and polls are at least --interval (1 s) apart,
    so consecutive polls never write the same value. Short when the watch
    dies first.

    `baseline` is the stamp to count from. Pass it when the stamp was read
    BEFORE a trigger: read here instead, a poll that lands between the
    trigger and this call would silently become the baseline.
    """
    if baseline is not None:
        last = baseline
    else:
        try:
            last = wf.read_text().strip()
        except FileNotFoundError:
            last = ""
    seen = 0
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_not_zombie(watch):
            return seen
        try:
            now = wf.read_text().strip()
        except FileNotFoundError:
            now = last
        if now and now != last:
            last = now
            seen += 1
            if seen >= stamps:
                return seen
        time.sleep(0.05)
    return seen


def _daemon_stand_in(tmp_path: Path, child_cmd: str) -> subprocess.Popen:
    """A real bash parent whose argv carries a daemon's `--role 1 --wave
    standin`, running `child_cmd` as its one direct child and recording the
    child's pid in `stand-in-child.pid`. Its own session, so the caller's
    cleanup is one `killpg` - entered straight after this returns, before the
    marker is read, so a setup failure cannot leak the group."""
    marker = tmp_path / "stand-in-child.pid"
    env = {**os.environ, "FLOW_WAVE_MAILBOX_DIR": str(tmp_path / "mb")}
    return subprocess.Popen(
        ["bash", "-c", f'{child_cmd} & echo $! > "{marker}"; wait', "stand-in",
         "__supervise_daemon", "--role", "1", "--wave", "standin"],
        start_new_session=True, env=env,
    )


def _reap_stand_in(parent: subprocess.Popen) -> None:
    try:
        os.killpg(parent.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    parent.wait(timeout=10)


def _stand_in_child(tmp_path: Path, argv0: str, timeout: float = 10.0) -> int:
    """The stand-in's child pid, once that child has EXEC'D `argv0` (issue #2107).

    `cmd & echo $! > file` writes the pid of a forked bash subshell, which only
    becomes `cmd` when it execs. A reader that checks `/proc/<pid>/cmdline` as
    soon as the pid is written can land between the fork and the exec and see
    `bash`: that redded main push pipelines 4269 and 4317 under load. The
    readiness condition is the exec itself, so this waits for it, bounded, and
    a child that never becomes `argv0` fails here naming what it was.
    """
    child = _pid_from(tmp_path / "stand-in-child.pid", timeout=timeout)
    assert _wait_for(lambda: _cmdline(child)[:1] == [argv0], timeout=timeout, interval=0.02), (
        f"precondition: the stand-in child exec'd {argv0!r}; its argv0 is {_cmdline(child)[:1]}"
    )
    return child


@requires_bash
def test_stand_in_child_waits_out_a_slow_exec(tmp_path: Path, monkeypatch) -> None:
    """Red case for issue #2107: the fork-to-exec window, held open on purpose.

    The child cannot exec `sleep` until `go` exists, so when its pid is read
    it is still `bash` - deterministically, not by losing a race. The gate is
    released only by the helper's OWN first look at the held child, never by
    a timer, so a reader that checks argv0 once has always seen `bash` and
    fails here every time, however the host schedules the test."""
    go = tmp_path / "go"
    parent = _daemon_stand_in(
        tmp_path, f'{{ until [ -e "{go}" ]; do sleep 0.05; done; exec sleep 60; }}'
    )
    try:
        held = _pid_from(tmp_path / "stand-in-child.pid", timeout=10)
        real_cmdline = _cmdline
        assert real_cmdline(held)[:1] == ["bash"], "precondition: the exec is held open"
        observed_held: list[list[str]] = []

        def _observe_then_release(pid: int) -> list[str]:
            argv = real_cmdline(pid)
            if pid == held and argv[:1] == ["bash"] and not observed_held:
                observed_held.append(argv)
                go.touch()
            return argv

        monkeypatch.setattr(sys.modules[__name__], "_cmdline", _observe_then_release)
        child = _stand_in_child(tmp_path, "sleep")
        monkeypatch.undo()
        assert observed_held, "precondition: the helper saw the child before its exec"
        assert child == held, "the pid is the same process before and after its exec"
        assert real_cmdline(child)[:1] == ["sleep"], "the child has really exec'd sleep"
        assert _children_of(parent.pid) == [child]
    finally:
        _reap_stand_in(parent)


@requires_bash
def test_stand_in_child_treats_an_empty_cmdline_as_not_yet(tmp_path: Path, monkeypatch) -> None:
    """Red case for issue #2107, the earlier instant: main push pipeline 4344
    read `/proc/<pid>/cmdline` EMPTY (`assert [] == ['sleep']`), before the
    forked child had any argv at all. An empty read is "not yet", not "not
    bash": a readiness check of `argv0 != bash` would accept it and hand back
    a pid the caller trusts as `sleep`. The first reads of the child are served
    empty on purpose; the helper must keep polling until the real argv."""
    parent = _daemon_stand_in(tmp_path, "sleep 60")
    try:
        held = _pid_from(tmp_path / "stand-in-child.pid", timeout=10)
        real_cmdline = _cmdline
        empty_reads: list[int] = []

        def _empty_first(pid: int) -> list[str]:
            if pid == held and len(empty_reads) < 5:
                empty_reads.append(pid)
                return []
            return real_cmdline(pid)

        monkeypatch.setattr(sys.modules[__name__], "_cmdline", _empty_first)
        child = _stand_in_child(tmp_path, "sleep")
        monkeypatch.undo()
        assert len(empty_reads) == 5, "precondition: the helper was served the empty reads"
        assert child == held
        assert real_cmdline(child)[:1] == ["sleep"], "the child has really exec'd sleep"
    finally:
        _reap_stand_in(parent)


@requires_bash
def test_stand_in_child_fails_naming_a_child_that_never_execs(tmp_path: Path) -> None:
    """The helper's deadline branch (issue #2107): a child whose exec is never
    released must fail the precondition, naming the argv0 it is stuck at,
    rather than hand back a pid the caller would trust as `sleep`."""
    go = tmp_path / "go"
    parent = _daemon_stand_in(
        tmp_path, f'{{ until [ -e "{go}" ]; do sleep 0.05; done; exec sleep 60; }}'
    )
    try:
        held = _pid_from(tmp_path / "stand-in-child.pid", timeout=10)
        assert _cmdline(held)[:1] == ["bash"], "precondition: the exec is held open"
        assert not go.exists(), "precondition: nothing ever releases the exec"
        with pytest.raises(AssertionError, match=r"its argv0 is \['bash'\]"):
            _stand_in_child(tmp_path, "sleep", timeout=1)
    finally:
        _reap_stand_in(parent)


@requires_bash
def test_daemon_cycles_never_count_a_process_that_is_not_an_inner_watch(tmp_path: Path) -> None:
    """Wrong process: a parent with a live child that is not `bash <mailbox>
    watch` has run no supervise cycle, so the count stays 0 until the deadline."""
    parent = _daemon_stand_in(tmp_path, "sleep 60")
    try:
        # Waits for the exec: reading argv0 straight off the pid file raced
        # fork/exec under CI load (issue #2107).
        child = _stand_in_child(tmp_path, "sleep")
        assert _children_of(parent.pid) == [child], "precondition: one direct child"
        assert _cmdline(child)[:1] == ["sleep"], "precondition: the child is not a watch"
        assert _flag(_cmdline(parent.pid), "--role") == "1", "precondition: daemon-shaped argv"
        assert _await_daemon_cycles(parent.pid, 1, timeout=0.5) == 0
        assert _await_daemon_cycles(parent.pid, 1, after_trigger=True, timeout=0.5) == 0
    finally:
        _reap_stand_in(parent)


@requires_bash
@pytest.mark.parametrize(("watch_role", "counted"), [("2", 0), ("1", 1)])
def test_daemon_cycles_count_only_a_watch_for_the_daemons_own_role(
    tmp_path: Path, watch_role: str, counted: int,
) -> None:
    """Wrong role: a REAL `watch` child for another role is not this daemon's
    cycle. The same fixture with the daemon's own role counts, so the zero is
    the role match speaking, not a scan that cannot see a watch at all."""
    parent = _daemon_stand_in(
        tmp_path,
        f'bash "{MAILBOX}" watch --role {watch_role} --wave standin --peek '
        "--timeout 30 --interval 1 >/dev/null 2>&1",
    )
    try:
        child = _pid_from(tmp_path / "stand-in-child.pid", timeout=10)
        assert _wait_for(lambda: _cmdline(child)[2:3] == ["watch"], timeout=10), (
            "precondition: the child is a real mailbox watch"
        )
        assert _flag(_cmdline(child), "--role") == watch_role, "precondition: its role"
        assert _await_daemon_cycles(parent.pid, 1, timeout=1.0) == counted
    finally:
        _reap_stand_in(parent)


def test_daemon_cycles_stop_short_the_moment_the_daemon_is_gone(tmp_path: Path) -> None:
    """Early exit: a dead daemon answers at once, short of its target, rather
    than waiting out the deadline or counting anything."""
    gone = subprocess.Popen(["true"])
    gone.wait(timeout=10)
    assert not _pid_alive(gone.pid), "precondition: the process has exited"
    started = time.monotonic()
    assert _await_daemon_cycles(gone.pid, 2, timeout=10) == 0
    assert time.monotonic() - started < 5, "a gone daemon must not wait out the deadline"


def test_watch_between_polls_is_false_for_a_process_with_no_sleep_child(
    tmp_path: Path,
) -> None:
    """`_watch_between_polls` answers only about the pid it is given (the
    caller passes the watch it launched itself), and a process with no
    `sleep` child is never between polls."""
    childless = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        assert _children_of(childless.pid) == [], "precondition: no children at all"
        assert not _watch_between_polls(childless.pid)
    finally:
        _kill_quietly(childless.pid)
        childless.wait(timeout=10)


def test_heartbeat_stamps_need_a_new_value_from_a_live_watch(tmp_path: Path) -> None:
    """A frozen stamp is not a poll, and a dead writer's stamp is not either."""
    wf = tmp_path / ".watch-1"
    wf.write_text("1000\n")
    holder = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        assert _await_heartbeat_stamps(wf, holder.pid, 1, timeout=0.5) == 0
        # The new value is published before the call, against an explicit
        # baseline, so no timer races the helper's own first read.
        wf.write_text("1001\n")
        assert _await_heartbeat_stamps(wf, holder.pid, 1, timeout=5, baseline="1000") == 1
    finally:
        _kill_quietly(holder.pid)
        holder.wait(timeout=10)
    assert not _pid_not_zombie(holder.pid), "precondition: the writer is gone"
    wf.write_text("1002\n")
    started = time.monotonic()
    assert _await_heartbeat_stamps(wf, holder.pid, 1, timeout=5, baseline="1001") == 0, (
        "a new value is not a poll once the watch that would have written it is dead"
    )
    assert time.monotonic() - started < 2, "a dead watch must not wait out the deadline"


@requires_bash
class TestSupervise:
    def _launch(
        self, tmp_path: Path, role: str = "1", wave: str = WAVE,
        timeout: str = "10", interval: str = "1", extra_env: dict | None = None,
        extra_args: tuple[str, ...] = (),
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [
                "bash", str(MAILBOX), "supervise", "--role", role, "--wave", wave,
                "--timeout", timeout, "--interval", interval, *extra_args,
            ],
            capture_output=True, text=True, env=env, check=False, timeout=30,
            # The daemon inherits this cwd and holds it for its whole life
            # (issue #1116). Unset, that is pytest's cwd - the repository
            # worktree - and a leaked daemon then pins the worktree open, so
            # `worktree-remove.sh`'s #888 occupancy guard refuses to remove it
            # at the end of a `/flow:auto` run. Rooting it in the test's own
            # tmp_path means even a daemon that escapes every reaper below
            # cannot block flow cleanup. That matters because one leak path -
            # an xdist worker dying outright - runs no teardown at all, so no
            # in-process reaper can cover it.
            cwd=str(tmp_path),
        )

    def _kill_daemon(self, pid: int) -> bool:
        """The fast path: kill this daemon now rather than waiting for the
        `autouse` reaper in tests/conftest.py to do it at teardown.

        It delegates so that the fast path and the backstop cannot diverge.
        The previous implementation SIGTERMed the pid alone and then waited
        10s, discarding the result - which leaked two ways at once: bash
        defers the trap until the blocking inner `watch` returns (measured
        7.30s at `--timeout 10`, against 0.10s for the process group), and
        the two tests that launch with `--timeout 30` therefore outran that
        10s waiter every time. Neither the timeout nor the surviving inner
        `watch` was ever reported.

        Returns the reaper's verdict - True when nothing of the subtree is left -
        so a caller asserting death asserts THIS, not a separate read (#1311).
        """
        return kill_supervise_daemon(pid)

    @pytest.mark.parametrize("mode", ["waiting", "reply", "ordinary", "backlog"])
    def test_still_waiting_signal(self, tmp_path: Path, mode: str) -> None:
        wave = unique_wave()
        marker = tmp_path / "mb" / wave / ".supervise-1.awaiting-reply"
        inbox = tmp_path / "mb" / wave / "inbox-1.md"
        if mode == "backlog":
            # Unacked mail that predates the flagged send - a status note or
            # assignment the role never acked. A --peek watch never consumes,
            # so this stays unacked straight through the daemon's first cycle.
            backlog = _run(tmp_path, "send", "--wave", wave, "--to", "1", "--body", "earlier note")
            assert backlog.returncode == 0, backlog.stderr
        flagged = () if mode == "ordinary" else ("--awaiting-reply",)
        sent = _run(
            tmp_path, "send", "--wave", wave, "--to", "orchestrator",
            "--from", "1", "--body", "Step 2 plan", *flagged,
        )
        assert sent.returncode == 0, sent.stderr
        sent_at = time.monotonic()
        threshold = 5 if mode == "reply" else 2
        assert marker.exists() == (mode != "ordinary")
        if mode == "waiting":
            original = marker.read_text()
            update = _run(
                tmp_path, "send", "--wave", wave, "--to", "orchestrator",
                "--from", "1", "--body", "status update",
            )
            assert update.returncode == 0, update.stderr
            assert marker.read_text() == original
        launched = self._launch(
            tmp_path, wave=wave, timeout="1", interval="1",
            extra_env={"FLOW_MAILBOX_STILL_WAITING_AFTER": str(threshold)},
        )
        assert launched.returncode == 0, launched.stderr
        pid = _daemon_pid(tmp_path, wave, "1")
        notifies = mode in ("waiting", "backlog")
        try:
            if mode == "reply":
                reply = _run(tmp_path, "send", "--wave", wave, "--to", "1", "--body", "approved")
                assert reply.returncode == 0, reply.stderr
                assert _wait_for(lambda: not marker.exists(), timeout=4)
            if notifies:
                assert _wait_for(lambda: "Still waiting" in inbox.read_text(), timeout=15)
                assert marker.exists()
            # Several more real daemon cycles catch repeated notifications
            # (issue #2040: counted cycles, not a fixed 7 s). They must also
            # begin after the still-waiting threshold has elapsed since the
            # send - before it, `check_awaiting_reply` stays quiet for every
            # mode, so a cycle there proves nothing about a notification that
            # should NOT happen (`reply`, `ordinary`). That deadline is the
            # one timed wait left here, and it is the threshold under test.
            remaining = threshold - (time.monotonic() - sent_at)
            if remaining > 0:
                time.sleep(remaining)
            assert _await_daemon_cycles(pid, 2, after_trigger=True) == 2, (
                _supervise_log(tmp_path, wave, "1").read_text()
            )
            assert _pid_alive(pid)
            assert inbox.read_text().count("Still waiting") == notifies
            assert marker.exists() == notifies
        finally:
            self._kill_daemon(pid)

    def test_supervise_returns_promptly_with_its_own_verdict_line(
        self, tmp_path: Path
    ) -> None:
        """The invocation must exit and report, like every other verb - the
        DAEMON is what persists, not this process (ratified requirement)."""
        proc = self._launch(tmp_path)
        try:
            assert proc.returncode == 0
            assert _verdict(proc) == "supervising"
        finally:
            self._kill_daemon(_daemon_pid(tmp_path, WAVE, "1"))

    def test_a_message_is_surfaced_without_any_conversational_rearm(
        self, tmp_path: Path
    ) -> None:
        """#814's acceptance property, restated after #867/#873 removed the
        half of it that was never true.

        What `supervise` guarantees is that a LISTENER keeps existing with no
        further command from this test - that half stands and is what this
        asserts. The old name and body claimed the message was "acknowledged",
        which was the defect: the daemon wrote a receipt on behalf of an agent
        that had received nothing, and every deafness tell went quiet with it.
        Renamed rather than merely re-bodied, because a name that states the
        wrong contract is read long before the body is."""
        self._launch(tmp_path)
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            _send(tmp_path, "1", "assignment issue 814")
            assert _wait_for(
                lambda: "surfaced" in _supervise_log(tmp_path, WAVE, "1").read_text(),
                timeout=SURFACE_WAIT,
            ), "supervise never surfaced the message"
            # And it stays the agent's to receive.
            assert _detail(_run(tmp_path, "list", "--wave", WAVE), "FLOW_MAILBOX_UNREAD") == "1"
        finally:
            self._kill_daemon(pid)

    def test_a_second_supervise_for_the_same_role_is_refused_while_the_first_lives(
        self, tmp_path: Path
    ) -> None:
        self._launch(tmp_path)
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            second = self._launch(tmp_path)
            assert second.returncode == 4
            assert _verdict(second) == "duplicate"
        finally:
            self._kill_daemon(pid)

    def test_ownership_is_the_flock_not_the_pid_file(self, tmp_path: Path) -> None:
        """Required correction from review: a PID-file + kill -0 guard
        reintroduces #821 one layer up (PIDs are reused by the kernel). This
        pins the actual mechanism - overwriting the pidfile with a bogus,
        unrelated value must NOT let a second supervise through, and must
        not block it either once the real daemon is gone: the LOCK, not the
        file, decides."""
        self._launch(tmp_path)
        pid = _daemon_pid(tmp_path, WAVE, "1")
        pidfile = _supervise_pidfile(tmp_path, WAVE, "1")
        pidfile.write_text("999999999\n")  # a PID that (almost certainly) never existed
        try:
            still_refused = self._launch(tmp_path)
            assert still_refused.returncode == 4, (
                "a corrupted pidfile must not let a duplicate through - "
                "the flock, held by the real daemon, is what refuses this"
            )
        finally:
            self._kill_daemon(pid)

    def test_after_the_daemon_dies_a_new_supervise_may_start(
        self, tmp_path: Path
    ) -> None:
        """The kernel releases a flock the instant its holder dies - no
        stale-PID reclaim logic needed or present."""
        self._launch(tmp_path)
        pid = _daemon_pid(tmp_path, WAVE, "1")
        assert self._kill_daemon(pid), "the reaper could not confirm the daemon's subtree gone"
        assert not _pid_alive(pid)
        second = self._launch(tmp_path)
        try:
            assert second.returncode == 0
            assert _verdict(second) == "supervising"
        finally:
            self._kill_daemon(_daemon_pid(tmp_path, WAVE, "1"))

    @staticmethod
    def _inner_watch_pid_of(daemon_pid: int) -> int | None:
        """The daemon's OWN inner `watch` child, identified by parentage
        then confirmed by argv STRUCTURE (argv[1] is the script, argv[2] is
        `watch`) - never `pgrep -f`'s flattened-line matching (issue #821's
        documented anti-pattern)."""
        for child in _children_of(daemon_pid):
            argv = _cmdline(child)
            if (
                len(argv) >= 3
                and argv[1].endswith("flow-wave-mailbox.sh")
                and argv[2] == "watch"
            ):
                return child
        return None

    def test_sigkill_orphans_a_child_but_the_flock_still_releases(
        self, tmp_path: Path
    ) -> None:
        """issue #1033 item 1: a SIGKILLed daemon's still-running inner
        `watch` child used to inherit the lifetime flock (fd 8) like any
        other backgrounded subprocess, so it kept the lock held after the
        daemon itself was already dead - a fresh `supervise` refused as
        `duplicate` against a lock whose owner no longer existed. Confirmed
        RED against the pre-fix script: the orphan holds the lock until it
        exits on its own (up to a full `--timeout` later). The proof here is
        deliberately the strong one - re-arm succeeds immediately WITH the
        orphan still alive - showing the orphan no longer MATTERS, not
        merely that it is eventually gone."""
        self._launch(tmp_path, timeout="10", interval="1")
        pid = _daemon_pid(tmp_path, WAVE, "1")
        assert _wait_for(lambda: self._inner_watch_pid_of(pid) is not None, timeout=10), (
            "the daemon never armed its first inner watch"
        )
        child_pid = self._inner_watch_pid_of(pid)
        try:
            os.kill(pid, signal.SIGKILL)
            assert _wait_for(lambda: not _pid_alive(pid), timeout=5), (
                "SIGKILL must kill the daemon itself immediately"
            )
            assert _pid_alive(child_pid), (
                "the orphaned inner watch should still be alive here - "
                "that is the whole point of this test"
            )
            second = self._launch(tmp_path)
            try:
                assert second.returncode == 0, second.stderr
                assert _verdict(second) == "supervising"
            finally:
                self._kill_daemon(_daemon_pid(tmp_path, WAVE, "1"))
        finally:
            if _pid_alive(child_pid):
                os.kill(child_pid, signal.SIGKILL)

    def test_daemon_pinned_at_the_cap_with_a_constant_rc_exits_and_releases_the_lock(
        self, tmp_path: Path
    ) -> None:
        """issue #1033 item 2 (deliberate behaviour change): a backoff cap
        reached with a CONSTANT rc, cycle after cycle, cannot self-heal by
        retrying longer - the #0-relative-path incident this issue reports
        (rc=127, pinned at the cap, for 13h48m) is exactly this shape.
        Confirmed RED against the pre-fix script: it loops on this
        signature forever and never releases the lock. The control asserts
        BOTH halves the review asked for - the loop stops AND the flock is
        actually released - because a daemon that stops looping while still
        holding fd 8 would reproduce item 1 by a different route."""
        self._launch(
            tmp_path, timeout="30", interval="1",
            extra_env={
                "FLOW_WAVE_SUPERVISE_BACKOFF_BASE": "1",
                "FLOW_WAVE_SUPERVISE_BACKOFF_CAP": "1",
                "FLOW_WAVE_SUPERVISE_TERMINAL_STREAK": "2",
            },
        )
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            # Force a CONSTANT rc every cycle by SIGKILLing every inner
            # watch child as soon as it appears - a SIGKILLed child reports
            # the same rc (128+SIGKILL) every single time, which is the
            # "unchanging cause" signature the fix looks for.
            killed = 0
            deadline = time.time() + 25
            while time.time() < deadline and _pid_alive(pid) and killed < 8:
                if _wait_for(lambda: self._inner_watch_pid_of(pid) is not None, timeout=5):
                    child = self._inner_watch_pid_of(pid)
                    if child is not None:
                        os.kill(child, signal.SIGKILL)
                        killed += 1
                        # Count each child once (issue #2040): wait until the
                        # daemon has reaped it, not a fixed 0.2 s guess.
                        _wait_for(
                            lambda c=child: self._inner_watch_pid_of(pid) != c, timeout=5
                        )

            assert _wait_for(lambda: not _pid_alive(pid), timeout=10), (
                "a constant rc pinned at the backoff cap must terminate the daemon"
            )
            assert "cannot self-heal" in _supervise_log(tmp_path, WAVE, "1").read_text()

            # The lock, not merely the loop, must be released.
            second = self._launch(tmp_path)
            try:
                assert second.returncode == 0, second.stderr
                assert _verdict(second) == "supervising"
            finally:
                self._kill_daemon(_daemon_pid(tmp_path, WAVE, "1"))
        finally:
            if _pid_alive(pid):
                self._kill_daemon(pid)

    def test_evidence_log_never_carries_a_message_body(self, tmp_path: Path) -> None:
        self._launch(tmp_path)
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            secret_body = "SECRET-PAYLOAD-MUST-NOT-LEAK-INTO-THE-LOG"
            _send(tmp_path, "1", secret_body)
            # Wait on the SURFACED marker, not on unread reaching 0 - the
            # daemon no longer consumes (#867/#873), so the old wait condition
            # would never be met and the body assertion below - the actual
            # point of this test - would never be reached.
            assert _wait_for(
                lambda: "surfaced" in _supervise_log(tmp_path, WAVE, "1").read_text(),
                timeout=SURFACE_WAIT,
            )
            log_text = _supervise_log(tmp_path, WAVE, "1").read_text()
            # Still the binding claim, and it matters MORE now: the surfacing
            # drain prints bodies to the inner watch's stdout, which the daemon
            # discards. This is what pins that discard.
            assert secret_body not in log_text
            assert "surfaced rc=0" in log_text
            assert "NOT acknowledged" in log_text
        finally:
            self._kill_daemon(pid)

    def test_a_killed_inner_watch_gets_a_replacement_after_backoff(
        self, tmp_path: Path
    ) -> None:
        """Crash-restart, not a tight loop: killing the daemon's OWN inner
        `watch` child (not the daemon) must produce a NEW inner watch after
        a bounded backoff, recorded in the sanitized log."""
        self._launch(
            tmp_path, timeout="30",
            extra_env={
                "FLOW_WAVE_SUPERVISE_BACKOFF_BASE": "1",
                "FLOW_WAVE_SUPERVISE_BACKOFF_CAP": "2",
            },
        )
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            def _inner_watch_pid() -> int | None:
                # Read the kernel directly rather than shelling out to
                # `pgrep` (issue #814 CI fix - the CI image ships no
                # procps) - and, having learned that lesson once already
                # for `count_watchers`/#821, do it the SAME way that fix
                # does: children by PARENTAGE, then confirmed by argv
                # STRUCTURE (argv[1] is the script, argv[2] is `watch`),
                # never `pgrep -f`'s flattened-line matching, which is the
                # exact anti-pattern #821 documents.
                for child in _children_of(pid):
                    argv = _cmdline(child)
                    if (
                        len(argv) >= 3
                        and argv[1].endswith("flow-wave-mailbox.sh")
                        and argv[2] == "watch"
                    ):
                        return child
                return None

            first_inner = _wait_for(lambda: _inner_watch_pid() is not None, timeout=10)
            assert first_inner, "the daemon never armed its first inner watch"
            inner_pid = _inner_watch_pid()
            os.kill(inner_pid, signal.SIGKILL)

            assert _wait_for(
                lambda: "backing off" in _supervise_log(tmp_path, WAVE, "1").read_text(),
                timeout=10,
            ), "no backoff was recorded after the inner watch was killed"
            assert _wait_for(lambda: _pid_alive(pid), timeout=1), "the daemon itself must survive"
        finally:
            self._kill_daemon(pid)

    def test_invalid_role_name_exits_immediately_without_a_restart_loop(
        self, tmp_path: Path
    ) -> None:
        """Argument validation happens ONCE, at start - a bad role/wave name
        must be a clean, immediate failure, never a restart storm."""
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        proc = subprocess.run(
            ["bash", str(MAILBOX), "supervise", "--role", "../escape", "--wave", WAVE],
            capture_output=True, text=True, env=env, check=False, timeout=10,
            cwd=str(tmp_path),  # never the worktree (issue #1116)
        )
        assert proc.returncode == 2
        # An OBSERVATION WINDOW, not an ordering guess (issue #2040 audit):
        # there is no transition to wait for when the claim is that nothing
        # happens. The 1 s gives a daemon a broken front end had detached
        # anyway the time to write its pidfile or log before the absence
        # check below reads.
        time.sleep(1)
        # No daemon was ever launched for this role - no pidfile, no log.
        assert not _supervise_pidfile(tmp_path, WAVE, "../escape").exists()
        assert not _supervise_log(tmp_path, WAVE, "../escape").exists()

    @pytest.mark.skipif(
        shutil.which("jq") is None, reason="requires jq (flow-wave-registry.sh)"
    )
    def test_shuts_down_when_the_role_is_released(self, tmp_path: Path) -> None:
        registry = ROOT / "scripts" / "flow-wave-registry.sh"
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_REGISTRY_DIR"] = str(tmp_path / "mb")
        subprocess.run(
            ["bash", str(registry), "register", "1", "--wave", WAVE, "--socket", "uds:/tmp/x.sock"],
            capture_output=True, text=True, env=env, check=False,
        )
        self._launch(tmp_path, timeout="2", extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb")})
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            subprocess.run(
                ["bash", str(registry), "release", "1", "--wave", WAVE, "--force"],
                capture_output=True, text=True, env=env, check=False,
            )
            assert _wait_for(lambda: not _pid_alive(pid), timeout=15), (
                "the daemon must shut down once the role is released"
            )
            log_text = _supervise_log(tmp_path, WAVE, "1").read_text()
            assert "released" in log_text.lower() or "shutting down" in log_text.lower()
        finally:
            if _pid_alive(pid):
                self._kill_daemon(pid)

    @pytest.mark.skipif(
        shutil.which("jq") is None, reason="requires jq (flow-wave-registry.sh)"
    )
    def test_shutdown_after_release_takes_up_to_one_timeout_not_instant(
        self, tmp_path: Path
    ) -> None:
        """issue #1033 item 4: shutdown-on-release happens WITHIN one
        `--timeout` of the release, not the moment it happens - the
        registry check sits at the top of the daemon's loop and the loop
        body then blocks in the inner watch call. A measurement, not a
        fixture, per the issue's own framing: release, then confirm the
        daemon is STILL alive shortly after (the latency genuinely exists,
        so a documentation fix claiming instant shutdown would be wrong),
        and separately bound release detection under CPU contention and the
        prompt exit once the daemon has recorded that detection (#1483)."""
        registry = ROOT / "scripts" / "flow-wave-registry.sh"
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_REGISTRY_DIR"] = str(tmp_path / "mb")
        subprocess.run(
            ["bash", str(registry), "register", "1", "--wave", WAVE, "--socket", "uds:/tmp/x.sock"],
            capture_output=True, text=True, env=env, check=False,
        )
        self._launch(
            tmp_path, timeout="6", interval="1",
            extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb")},
        )
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            # The release must land MID-CYCLE - after this cycle's registry
            # check has passed - or the daemon sees `released` on its very
            # first check and exits at once, and the "still alive" assertion
            # below fails for a reason that has nothing to do with the latency
            # it pins. This used to be `time.sleep(1)`, a guess that held
            # serially and failed about 1 run in 4 under `pytest -n 4` (issue
            # #1271; Nit Store #864). The inner `watch` child is spawned only
            # AFTER the registry check, so its existence is the observable.
            assert _wait_for(lambda: _inner_watch_child(pid) is not None, timeout=15), (
                "the daemon never reached its first blocking watch cycle"
            )
            inner = _inner_watch_child(pid)
            # Released only once that watch has COMPLETED an empty poll, so
            # its first (arming) stamp is already written and cannot be
            # mistaken below for a poll that happened after the release.
            assert inner is not None and _wait_for(
                lambda: not _pid_alive(inner) or _watch_between_polls(inner), timeout=15
            ) and _pid_alive(inner), "the inner watch never finished its first poll"
            released = subprocess.run(
                ["bash", str(registry), "release", "1", "--wave", WAVE, "--force"],
                capture_output=True, text=True, env=env, check=False,
            )
            assert released.returncode == 0, released.stdout + released.stderr
            # Baseline read only AFTER `release` returned: a stamp written
            # while the release was still in flight becomes the baseline, so
            # the next new value is a poll that began once the registry
            # already said released.
            stamp_before = _watch_file(tmp_path, WAVE, "1").read_text().strip()
            # The latency: still alive after release. Not a fixed 1.5 s
            # (issue #2040): wait until the inner watch that was blocking at
            # release has polled again - a whole poll interval in which an
            # instant shutdown would already have taken it down (`stop_inner`)
            # - and then require the daemon and that SAME watch both alive.
            assert _await_heartbeat_stamps(
                _watch_file(tmp_path, WAVE, "1"), inner, 1, baseline=stamp_before
            ) == 1, "the watch that was blocking at release never polled again"
            assert _pid_alive(pid) and _inner_watch_child(pid) == inner, (
                "shutdown-on-release is bounded by one --timeout, not instant - "
                "this pins that the latency is real, not merely documented"
            )
            # Issue #1483: release-to-log max 9.433s (p95 8.511s), 20 samples
            # under concurrent TestSupervise -n 4 on a 2-core cgroup. Round
            # max up to 9.5s + 5.5s scheduling margin = 15s detection ceiling.
            assert _wait_for(
                lambda: "role released - shutting down" in
                _supervise_log(tmp_path, WAVE, "1").read_text(),
                timeout=15,
            ), "the daemon never recorded that it noticed the role release"
            # Once detection is logged, only log_event and exit remain.
            assert _wait_for(lambda: not _pid_alive(pid), timeout=3), (
                "the daemon must exit promptly after noticing the role release"
            )
        finally:
            if _pid_alive(pid):
                self._kill_daemon(pid)

    def test_registry_data_unreadable_fails_open_and_keeps_supervising(
        self, tmp_path: Path
    ) -> None:
        """A supervisor that cannot check for release is not worse than
        none - it just keeps supervising (matches the #701 lexicon-gate
        precedent for a helper this script depends on but does not own).

        What this breaks is the registry's DATA (FLOW_WAVE_REGISTRY_DIR at a
        missing dir), not the registry SCRIPT: SUP_REGISTRY is resolved from
        $0's directory and is still present. The name used to say "sibling
        unavailable", which this fixture never constructs (#1273)."""
        self._launch(
            tmp_path, timeout="2",
            extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "definitely-missing-xyz")},
        )
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            # Two completed daemon cycles (issue #2040), not a fixed 3 s: each
            # inner watch starts only after the shutdown checks decided to stay.
            assert _await_daemon_cycles(pid, 2) == 2, (
                _supervise_log(tmp_path, WAVE, "1").read_text()
            )
            assert _pid_alive(pid), "an unreadable registry sibling must not be treated as release"
        finally:
            self._kill_daemon(pid)

    @pytest.mark.skipif(shutil.which("jq") is None, reason="requires jq (registry)")
    def test_unknown_owner_keeps_supervising(self, tmp_path: Path) -> None:
        registry = ROOT / "scripts" / "flow-wave-registry.sh"
        env = {
            **os.environ,
            "FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb"),
            "CLAUDE_PID": "4242",
            "FLOW_WAVE_LIVE_PIDS": "4242",
            "FLOW_WAVE_PID_STARTTIMES": "4242=witness",
        }
        registered = subprocess.run(
            ["bash", str(registry), "register", "1", "--wave", WAVE],
            env=env, capture_output=True, text=True, check=False, timeout=15,
        )
        assert registered.returncode == 0, registered.stderr
        env.update(FLOW_WAVE_UNKNOWN_PIDS="4242", FLOW_WAVE_LIVE_PIDS="none")
        owner = subprocess.run(
            ["bash", str(registry), "get", "1", "--wave", WAVE],
            env=env, capture_output=True, text=True, check=False, timeout=15,
        )
        assert "FLOW_WAVE_LIVENESS=unknown" in owner.stdout
        launched = self._launch(tmp_path, timeout="30", extra_env=env)
        assert launched.returncode == 0, launched.stderr
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            # A watch can only start AFTER the aggregate shutdown check.
            assert _wait_for(lambda: _inner_watch(pid) is not None, timeout=15), (
                _supervise_log(tmp_path, WAVE, "1").read_text()
            )
            assert _pid_alive(pid)
        finally:
            self._kill_daemon(pid)

    @pytest.mark.skipif(
        shutil.which("jq") is None, reason="requires jq (flow-wave-registry.sh)"
    )
    def test_a_live_role_elsewhere_in_the_wave_keeps_it_supervising(
        self, tmp_path: Path
    ) -> None:
        """issue #1095, negative case: the wave has a genuinely live role
        (this supervisor's own registration, never released, and never
        pinned dead) - `--any-live` must answer `yes` and the daemon must
        keep polling exactly as it does today, with no wave-wide check at
        all."""
        registry = ROOT / "scripts" / "flow-wave-registry.sh"
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_REGISTRY_DIR"] = str(tmp_path / "mb")
        subprocess.run(
            ["bash", str(registry), "register", "1", "--wave", WAVE, "--socket", "uds:/tmp/x.sock"],
            capture_output=True, text=True, env={**env, "CLAUDE_PID": str(os.getpid())}, check=False,
        )
        self._launch(
            tmp_path, timeout="2",
            extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb")},
        )
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            # Two completed daemon cycles (issue #2040), not a fixed 3 s: each
            # inner watch starts only after the shutdown checks decided to stay.
            assert _await_daemon_cycles(pid, 2) == 2, (
                _supervise_log(tmp_path, WAVE, "1").read_text()
            )
            assert _pid_alive(pid), "a wave with a live role must not be treated as having none"
        finally:
            self._kill_daemon(pid)

    @pytest.mark.skipif(
        shutil.which("jq") is None, reason="requires jq (flow-wave-registry.sh)"
    )
    def test_shuts_down_when_every_role_in_the_wave_has_ended(
        self, tmp_path: Path
    ) -> None:
        """issue #1095: the release check alone only ever asks about THIS
        role. Register it, then pin the whole process table dead
        (`FLOW_WAVE_LIVE_PIDS=none` - the same "no real pid ever matches"
        sentinel `tests/test_flow_wave_registry.py` uses) so the role reads
        `stale`, never explicitly released. RED against the pre-#1095
        daemon (see the discrimination test below); GREEN here."""
        registry = ROOT / "scripts" / "flow-wave-registry.sh"
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_REGISTRY_DIR"] = str(tmp_path / "mb")
        subprocess.run(
            ["bash", str(registry), "register", "1", "--wave", WAVE, "--socket", "uds:/tmp/x.sock"],
            capture_output=True, text=True, env={**env, "FLOW_WAVE_LIVE_PIDS": "none"}, check=False,
        )
        self._launch(
            tmp_path, timeout="2",
            extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb"), "FLOW_WAVE_LIVE_PIDS": "none"},
        )
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            assert _wait_for(lambda: not _pid_alive(pid), timeout=15), (
                "a wave whose every registered role has ended must shut the daemon down"
            )
            log_text = _supervise_log(tmp_path, WAVE, "1").read_text()
            assert "no live roles" in log_text.lower() and "ended" in log_text.lower()
        finally:
            if _pid_alive(pid):
                self._kill_daemon(pid)

    def test_a_role_that_was_never_registered_at_all_keeps_supervising(
        self, tmp_path: Path
    ) -> None:
        """issue #1095, the boundary this PR deliberately did NOT cross:
        `--wave` pointed at somewhere nothing was ever registered is
        OBSERVATIONALLY IDENTICAL to `supervise` deliberately never using
        the registry at all (the `free`-verdict case just above, #814's own
        ratified boundary - "a LEGITIMATE, independent way to use
        supervise"). There is no signal here that distinguishes "this is a
        --wave typo" from "this session was never meant to touch the
        registry", so the wave-wide check is gated on THIS role having a
        real entry (`get`'s verdict is not `-`) before it runs at all -
        proven here by confirming the daemon does NOT exit, matching
        pre-#1095 behavior exactly. See the code comment at the gate for
        why the broader case is left to a future, explicit opt-in rather
        than inferred here."""
        self._launch(
            tmp_path, timeout="2",
            extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb")},
        )
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            # Two completed daemon cycles (issue #2040), not a fixed 3 s: each
            # inner watch starts only after the shutdown checks decided to stay.
            assert _await_daemon_cycles(pid, 2) == 2, (
                _supervise_log(tmp_path, WAVE, "1").read_text()
            )
            assert _pid_alive(pid), (
                "a role that was never registered at all must keep supervising - "
                "this is indistinguishable from legitimate registry-optional usage (#814)"
            )
        finally:
            self._kill_daemon(pid)

    @pytest.mark.skipif(
        shutil.which("jq") is None, reason="requires jq (flow-wave-registry.sh)"
    )
    def test_registry_required_refuses_a_wave_nothing_was_ever_registered_in(
        self, tmp_path: Path
    ) -> None:
        """issue #1107: the SAME never-registered wave the test above keeps
        supervising is refused once the caller opts in with
        `--registry-required`. Refused at LAUNCH, before the lifetime lock is
        taken, so nothing is left behind: no daemon, no pidfile, no log. RED
        before #1107, where the flag was an unknown option (exit 2)."""
        proc = self._launch(
            tmp_path, timeout="2",
            extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb")},
            extra_args=("--registry-required",),
        )
        assert proc.returncode == 7, proc.stderr
        assert _verdict(proc) == "misconfigured"
        assert "no role has ever been registered" in proc.stderr
        assert not _supervise_pidfile(tmp_path, WAVE, "1").exists()
        assert not _supervise_log(tmp_path, WAVE, "1").exists()

    @pytest.mark.skipif(
        shutil.which("jq") is None, reason="requires jq (flow-wave-registry.sh)"
    )
    def test_registry_required_still_reads_an_ended_wave_as_no_roles_ended(
        self, tmp_path: Path
    ) -> None:
        """issue #1107's third negative control: a wave that WAS registered
        and whose every role has ended is the #1095 case, not the new
        misconfigured one. The two must not collapse into each other now that
        both exist: the launch succeeds, and the daemon then exits on its own
        with #1095's reason."""
        registry = ROOT / "scripts" / "flow-wave-registry.sh"
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_REGISTRY_DIR"] = str(tmp_path / "mb")
        subprocess.run(
            ["bash", str(registry), "register", "1", "--wave", WAVE, "--socket", "uds:/tmp/x.sock"],
            capture_output=True, text=True, env={**env, "FLOW_WAVE_LIVE_PIDS": "none"}, check=False,
        )
        proc = self._launch(
            tmp_path, timeout="2",
            extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb"), "FLOW_WAVE_LIVE_PIDS": "none"},
            extra_args=("--registry-required",),
        )
        assert proc.returncode == 0, proc.stderr
        assert _verdict(proc) == "supervising"
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            assert _wait_for(lambda: not _pid_alive(pid), timeout=15)
            log_text = _supervise_log(tmp_path, WAVE, "1").read_text().lower()
            assert "no live roles" in log_text and "ended" in log_text
        finally:
            if _pid_alive(pid):
                self._kill_daemon(pid)

    @pytest.mark.parametrize(
        "content", ["not json\n", "  \n"], ids=["corrupt", "whitespace-only"]
    )
    def test_registry_required_refuses_as_unverified_when_the_registry_cannot_answer(
        self, tmp_path: Path, content: str
    ) -> None:
        """A corrupt registry reads `undeterminable`, which is NOT evidence
        that the wave is empty. Under `--registry-required` it is refused
        with its own word and exit code, never folded into `misconfigured`
        (which would claim a finding nobody made) nor launched (which would
        treat an unchecked precondition as one that held). Whitespace-only is
        the counter-model case: jq exits 0 on it having read nothing, and it
        read `misconfigured` until the registry required an object."""
        mb = tmp_path / "mb"
        mb.mkdir(parents=True)
        (mb / "registry.json").write_text(content)
        proc = self._launch(
            tmp_path, timeout="2",
            extra_env={"FLOW_WAVE_REGISTRY_DIR": str(mb)},
            extra_args=("--registry-required",),
        )
        assert proc.returncode == 8, proc.stderr
        assert _verdict(proc) == "unverified"
        assert "NOT a finding that the wave is empty" in proc.stderr
        assert not _supervise_pidfile(tmp_path, WAVE, "1").exists()

    @pytest.mark.skipif(
        shutil.which("jq") is None, reason="requires jq (flow-wave-registry.sh)"
    )
    def test_a_registry_wiped_out_from_under_a_registered_role_still_keeps_supervising(
        self, tmp_path: Path
    ) -> None:
        """The consequence of the #814 gate worth pinning explicitly: once
        the registry file is wiped, `get` reads THIS role back as `-`
        (free) on the very next cycle, same as if it had never been
        registered - and the gate correctly stops checking wave-wide
        liveness at that point. A wipe is therefore NOT distinguishable
        from "never used the registry" once it has happened, and falls back
        to keep-supervising rather than a phantom exit - the only behavior
        consistent with #814 once this role's own entry is gone too."""
        registry = ROOT / "scripts" / "flow-wave-registry.sh"
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_REGISTRY_DIR"] = str(tmp_path / "mb")
        subprocess.run(
            ["bash", str(registry), "register", "1", "--wave", WAVE, "--socket", "uds:/tmp/x.sock"],
            capture_output=True, text=True, env={**env, "CLAUDE_PID": str(os.getpid())}, check=False,
        )
        self._launch(
            tmp_path, timeout="2",
            extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb")},
        )
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            # Issue #2040: witness the REGISTERED state - the registry holds
            # this role as live AND a daemon cycle ran its checks under it -
            # rather than a fixed 1 s, then a cycle that provably began AFTER
            # the wipe rather than a fixed 3 s.
            got = subprocess.run(
                ["bash", str(registry), "get", "1", "--wave", WAVE],
                capture_output=True, text=True, env=env, check=False, timeout=15,
            )
            assert "FLOW_WAVE_LIVENESS=live" in got.stdout, got.stdout + got.stderr
            assert _await_daemon_cycles(pid, 1) == 1, "must not exit before the registry is wiped"
            (tmp_path / "mb" / "registry.json").write_text("{}")
            assert _await_daemon_cycles(pid, 1, after_trigger=True) == 1, (
                _supervise_log(tmp_path, WAVE, "1").read_text()
            )
            assert _pid_alive(pid), (
                "a wiped registry reads identically to 'never registered' from the next "
                "cycle onward, and must not be misread as a proven wind-down"
            )
        finally:
            self._kill_daemon(pid)

    @pytest.mark.skipif(
        shutil.which("jq") is None, reason="requires jq (flow-wave-registry.sh)"
    )
    def test_a_witness_absent_legacy_role_is_live_and_does_not_trigger_the_exit(
        self, tmp_path: Path
    ) -> None:
        """issue #1095 x #1094: a role registered before the start-time
        witness existed has no `pid_started` at all and reads `live` with
        basis `pid-present-witness-absent` (#1094's own ruling - absence of
        a witness is not evidence of recycling, and every consumer of
        `liveness_of` must keep treating it as live). A wave-any-live check
        that could not tell this apart from a genuinely dead role would
        silently reclassify every pre-#1094 registration as 'wave has no
        live roles' the moment #1095 shipped - exactly the fleet-wide
        regression #1094's mapping ruling exists to prevent, one consumer
        further downstream."""
        registry = ROOT / "scripts" / "flow-wave-registry.sh"
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_REGISTRY_DIR"] = str(tmp_path / "mb")
        holder = subprocess.Popen(["sleep", "30"])
        try:
            subprocess.run(
                ["bash", str(registry), "register", "1", "--wave", WAVE, "--socket", "uds:/tmp/x.sock"],
                capture_output=True, text=True, env={**env, "CLAUDE_PID": str(holder.pid)}, check=False,
            )
            entry_path = tmp_path / "mb" / "registry.json"
            data = json.loads(entry_path.read_text())
            role = data[WAVE]["roles"]["1"]
            assert "pid_started" in role, "register must always write the field, even if blank"
            role["pid_started"] = "-"
            entry_path.write_text(json.dumps(data))

            self._launch(
                tmp_path, timeout="2",
                extra_env={"FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "mb")},
            )
            pid = _daemon_pid(tmp_path, WAVE, "1")
            try:
                # Two completed daemon cycles (issue #2040), not a fixed 3 s: each
                # inner watch starts only after the shutdown checks decided to stay.
                assert _await_daemon_cycles(pid, 2) == 2, (
                    _supervise_log(tmp_path, WAVE, "1").read_text()
                )
                assert _pid_alive(pid), (
                    "a witness-absent legacy role is LIVE and must not be read as "
                    "'no live roles in the wave'"
                )
            finally:
                self._kill_daemon(pid)
        finally:
            holder.terminate()
            holder.wait(timeout=5)

    @pytest.mark.skipif(
        shutil.which("jq") is None, reason="requires jq (flow-wave-registry.sh)"
    )
    def test_the_old_release_only_logic_does_not_catch_the_same_ended_wave(
        self, tmp_path: Path
    ) -> None:
        """Proves the new wave-any-live check is LOAD-BEARING rather than
        the fixture being odd: substitute the pre-#1095 daemon body (the
        release check only, no wave-wide check) back in, run it against the
        IDENTICAL all-roles-ended fixture
        `test_shuts_down_when_every_role_in_the_wave_has_ended` uses, and
        confirm it does NOT shut down - it must still just keep polling,
        which is exactly the false negative #1095 exists to close."""
        current = MAILBOX.read_text()
        marker_start = '        # issue #1095: the check above answers'
        marker_end = (
            '        if [ "$REL_LIVENESS" != "-" ]; then\n'
            '          WAVE_ANY_LIVE="$(bash "$SUP_REGISTRY" list --wave "$WAVE" --any-live '
            '2>/dev/null | sed -n \'s/^FLOW_WAVE_ANY_LIVE=//p\')"\n'
            '          if [ "$WAVE_ANY_LIVE" = "no-roles-ended" ]; then\n'
            '            log_event "wave has no live roles left (every registered role has ended) - shutting down"\n'
            '            exit 0\n'
            '          fi\n'
            '        fi\n'
        )
        # .index() raises ValueError, failing loudly, if either marker no
        # longer matches the source - the substitution cannot silently no-op.
        start = current.index(marker_start)
        end = current.index(marker_end, start) + len(marker_end)
        patched = current[:start] + current[end:]
        # Scoped to the DAEMON's case body, which is what "old logic" means
        # here. `supervise --registry-required` (#1107) reads the same
        # `FLOW_WAVE_ANY_LIVE=` line at launch, in the `supervise)` case above
        # it, and is not part of the #1095 block this proof removes.
        daemon_body = patched[patched.index("\n  __supervise_daemon)\n"):]
        assert "WAVE_ANY_LIVE" not in daemon_body, (
            "the #1095 block was not fully removed - the old-logic proof "
            "would still exercise the new code"
        )

        patched_dir = tmp_path / "old-logic"
        patched_dir.mkdir()
        patched_script = patched_dir / "flow-wave-mailbox.sh"
        patched_script.write_text(patched)
        patched_script.chmod(0o755)
        # `__supervise_daemon` resolves its registry sibling relative to its
        # OWN script's directory (issue #1033 item 2) - the patched copy
        # needs the real registry alongside it for that resolution to land
        # anywhere at all.
        shutil.copy(REGISTRY, patched_dir / "flow-wave-registry.sh")

        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        env["FLOW_WAVE_REGISTRY_DIR"] = str(tmp_path / "mb")
        subprocess.run(
            ["bash", str(patched_dir / "flow-wave-registry.sh"), "register", "1", "--wave", WAVE,
             "--socket", "uds:/tmp/x.sock"],
            capture_output=True, text=True, env={**env, "FLOW_WAVE_LIVE_PIDS": "none"}, check=False,
        )
        proc = subprocess.run(
            [
                "bash", str(patched_script), "supervise", "--role", "1", "--wave", WAVE,
                "--timeout", "2", "--interval", "1",
            ],
            capture_output=True, text=True,
            env={**env, "FLOW_WAVE_LIVE_PIDS": "none"}, check=False, timeout=30,
            cwd=str(tmp_path),  # never the worktree (issue #1116)
        )
        assert proc.returncode == 0
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            # Two completed cycles of the OLD loop (issue #2040), not a fixed
            # 5 s: the fixture's state is static, so each cycle is the old
            # release-only check looking at the same ended wave and staying.
            assert _await_daemon_cycles(pid, 2) == 2, (
                _supervise_log(tmp_path, WAVE, "1").read_text()
            )
            assert _pid_alive(pid), (
                "the OLD logic must still be fooled by this fixture - if it "
                "is not, the fixture no longer isolates what the new "
                "check adds"
            )
        finally:
            self._kill_daemon(pid)


# --------------------------------------------------------------------------
# Watcher identity across wave directories (issue #821)
#
# count_watchers() could not distinguish a live watcher from an orphaned
# command-substitution subshell of a dead one - measured, not inferred: one
# killed watcher leaves 4-5 orphaned forks, byte-identical argv, unreached
# by a signal to the parent, alive until their own --timeout. This suite's
# own shape is what surfaced it: every test shares the literal wave name
# "testwave" while getting a fresh FLOW_WAVE_MAILBOX_DIR per test, so an
# orphan from one test's watcher has exactly the right argv to be counted
# as a live watcher in the NEXT test.
#
# The fix keys the scan on the resolved wave DIRECTORY (read from each
# candidate's own /proc/<pid>/environ), not the wave name string. This is a
# CROSS-context fix, verified as exactly that - both halves are pinned
# below, not just the one that looks good.
    def test_a_supervise_daemon_never_inherits_the_repository_as_its_cwd(
        self, tmp_path: Path
    ) -> None:
        """A daemon that escapes every reaper must still not block flow
        cleanup (issue #1116).

        The reapers stop daemons leaking; this stops a leak that gets through
        from mattering. A detached process holds its working directory open
        for its whole life, so a daemon started with pytest's cwd pins the
        REPOSITORY WORKTREE - and `worktree-remove.sh`'s #888 occupancy guard
        then refuses, correctly, to remove it. Measured on this host: one
        leaked test daemon held the `issue-962` worktree from a run hours
        earlier. The refusal firing routinely is the real damage, because its
        documented escape hatch (`--steal`) kills the occupant, and a guard
        that cries wolf on our litter is one people learn to walk past.

        This is also the only cover for the one leak path no fixture can
        reach: an xdist worker dying outright runs no teardown at all.
        """
        self._launch(tmp_path)
        pid = _daemon_pid(tmp_path, WAVE, "1")
        try:
            cwd = Path(os.readlink(f"/proc/{pid}/cwd")).resolve()
            assert cwd != ROOT and ROOT not in cwd.parents, (
                f"daemon {pid} holds {cwd}, inside the repository at {ROOT} - "
                "a leak here pins the worktree and blocks flow cleanup"
            )
            tmp = tmp_path.resolve()
            assert cwd == tmp or tmp in cwd.parents, (
                f"daemon {pid} holds {cwd}, which is not under this test's "
                f"tmp_path {tmp}"
            )
        finally:
            self._kill_daemon(pid)


# --------------------------------------------------------------------------


@requires_bash
class TestWatcherIdentityAcrossDirectories:
    def test_a_live_watcher_in_a_different_directory_is_not_counted(
        self, tmp_path: Path
    ) -> None:
        """The actual fix, demonstrated directly with two real processes
        rather than a timing-dependent race: same role, same literal wave
        NAME, two different FLOW_WAVE_MAILBOX_DIR values. B's scan must not
        see A's process - and A's own scan must still see it, so the fix
        does not overcorrect into hiding a genuinely live watcher from
        itself."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        env_a = os.environ.copy()
        env_a["FLOW_WAVE_MAILBOX_DIR"] = str(dir_a)
        env_a.update(_session_lineage())
        watcher = subprocess.Popen(
            [
                "bash", str(MAILBOX), "watch", "--role", "1", "--wave", WAVE,
                "--timeout", "30", "--interval", "5", "--peek",
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env_a,
        )
        try:
            wf = dir_a / WAVE / ".watch-1"
            assert _wait_for(wf.exists, timeout=10), "watcher never armed"

            env_b = os.environ.copy()
            env_b["FLOW_WAVE_MAILBOX_DIR"] = str(dir_b)
            env_b.update(_session_lineage())
            from_b = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--status", "--role", "1", "--wave", WAVE],
                capture_output=True, text=True, env=env_b, check=False,
            )
            assert _detail(from_b, "FLOW_MAILBOX_WATCHER_COUNT") == "0", (
                "a live watcher in a DIFFERENT wave directory must not be "
                "counted, even sharing the same wave name - the identity "
                "hole issue #821 is about"
            )
            assert _detail(from_b, "FLOW_MAILBOX_WATCH_STATE") in ("absent", "dead")

            from_a = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--status", "--role", "1", "--wave", WAVE],
                capture_output=True, text=True, env=env_a, check=False,
            )
            assert _detail(from_a, "FLOW_MAILBOX_WATCHER_COUNT") == "1", (
                "the fix must not ALSO hide a watcher from its own wave's scan"
            )
            assert _detail(from_a, "FLOW_MAILBOX_WATCH_STATE") == "armed"
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_a_same_wave_orphan_would_not_be_excluded_by_directory_alone(
        self, tmp_path: Path
    ) -> None:
        """Required experiment before this fix shipped (see the PR/issue):
        IF an orphan forms on the SAME wave directory as the process it was
        forked from, does directory-keying exclude it? No - environment
        inheritance at fork time has no mechanism to diverge, so such an
        orphan is indistinguishable from a live watcher on that wave by
        this measure alone.

        This pins the MECHANISM as a proven fact, deliberately independent
        of whether same-wave orphans have been OBSERVED in any specific
        consumer's kill path - they have not, in real-process trials
        targeting `supervise`'s own crash-restart kill (16 combined trials,
        0 occurrences, considered-and-not-observed rather than a known
        gap - see the PR). A minimal, DETERMINISTIC model of environment
        inheritance across orphaning (real orphan-timing is at best a
        2-in-12 race per the issue's own measurement, useless for a
        reliable CI assertion): fork a child that itself backgrounds a
        grandchild sharing its environment, kill only the middle process,
        and confirm the grandchild - now reparented, exactly like a real
        orphaned subshell would be - still carries the identical
        `FLOW_WAVE_MAILBOX_DIR` its dead parent had.
        """
        wave_dir = tmp_path / "w"
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(wave_dir)
        # Precondition: this fixture is only a valid demonstration if the
        # directory it asserts inheritance for is the one actually in use.
        assert env["FLOW_WAVE_MAILBOX_DIR"] == str(wave_dir)

        marker = tmp_path / "child.pid"
        parent = subprocess.Popen(
            ["bash", "-c", f'exec bash -c "sleep 100" & echo $! > {marker}; sleep 100'],
            env=env,
        )
        try:
            child_pid = _pid_from(marker, timeout=10)
            assert _pid_alive(child_pid)  # precondition: the child is actually alive

            parent.kill()
            _wait_for(lambda: not _pid_alive(parent.pid), timeout=10)
            assert _pid_alive(child_pid), (
                "the orphaned grandchild must survive its parent's death - "
                "this is the mechanism issue #821 documents, reproduced "
                "deterministically rather than raced for"
            )

            child_env = Path(f"/proc/{child_pid}/environ").read_bytes()
            assert f"FLOW_WAVE_MAILBOX_DIR={wave_dir}".encode() in child_env, (
                "an orphan inherits its dead parent's environment byte for "
                "byte - it did not lose FLOW_WAVE_MAILBOX_DIR by being "
                "orphaned, so directory-keying computes the SAME resolved "
                "wave directory for it as for a live watcher on that wave. "
                "This is the stated residual: a cross-context fix, not a "
                "within-wave one."
            )
        finally:
            if _pid_alive(parent.pid):
                parent.kill()
                parent.wait(timeout=10)
            try:
                os.kill(int(marker.read_text().strip()), signal.SIGKILL)
            except (OSError, ValueError, FileNotFoundError):
                pass


# --------------------------------------------------------------------------
# The SAME identity hole, in the OTHER watcher-enumeration lane (issue #845)
#
# #821 closed this for watcher_roles_proc() by keying on the resolved wave
# DIRECTORY, read from each candidate's own /proc/<pid>/environ. That fix
# landed in the /proc lane only - watcher_roles_ps_fallback() (used on hosts
# with no /proc) still matches on wave NAME and role alone, because
# FLOW_WAVE_MAILBOX_DIR travels in the environment and `ps -eo args` cannot
# see it, and there is no portable non-/proc way to read another process's
# environment at all. The fix here is not "port #821's mechanism" - it
# cannot be ported - it is to admit the ambiguity: this lane now answers
# `unknown` rather than a count it cannot verify, deliberately NOT trying to
# force the two lanes to "reach the same verdict" (the assumption issue #845
# names as what made this gap invisible in the first place).
# --------------------------------------------------------------------------


@requires_bash
@requires_ps
class TestPsLaneArgvTruncation:
    """`ps` truncates argv, so a watcher can be invisible to the lane (issue #904).

    Without `-ww`, `ps` caps every line at the terminal width - or at ``$COLUMNS``,
    which a Claude Code session SETS AND EXPORTS (120 on the host this was found
    on). A watcher's argv carries the absolute path of `flow-wave-mailbox.sh`, so
    whether the `--role` and `--wave` fields survive the cut depends on how long
    the checkout path is.

    The failure direction is the dangerous one. A cut landing before `--role`
    leaves a line the scan never recognises as watcher-shaped, so it is skipped
    and the lane reports a CONFIDENT zero rather than `unknown`. #917 reports
    `unknown` when the `--wave` field is unreadable, and cannot help here: there
    is nothing left to flag. An armed worker reads as deaf, and
    ``watch=DEAD(0 watchers)`` is a BLOCKER signal in /flow:wave's own hazards.

    DETERMINISM, which is the hard part of testing this. The cut width is not a
    property of the runner's terminal that a test must hope for - it is
    ``$COLUMNS``, and a test can set it. These force ``COLUMNS=60``, far below any
    realistic path length, so the cut lands before `--role` on every host and the
    result does not depend on where the suite runs or how long ``tmp_path`` is.
    A test that relied on the ambient width would be INERT wherever ``COLUMNS`` is
    unset, because `ps` then does not truncate at all - measured: max line 2576
    with ``COLUMNS`` unset versus 120 with it set to 120.

    REAL `ps`, NOT A STUB, and that is a reasoned choice rather than convenience.
    `self_chain_ps()` walks the ancestry with ``ps -o ppid= -p <pid>`` until pid 1,
    so a stub answering every invocation identically never terminates - the script
    calls `ps` in two different SHAPES and a stub would have to be
    argument-aware to avoid testing itself. Driving the real binary with a
    controlled ``COLUMNS`` tests the actual truncation rather than a model of it.
    """

    @staticmethod
    def _without_ww(tmp: Path, pids: list[int]) -> Path:
        """The pre-fix scan, restricted to explicitly owned process IDs.

        Keep the real script's truncation and verdict logic. Only its input
        population changes: neighbours must not poison the control (#1092).
        Require a nonempty allowlist so future callers cannot scan the host by
        accident. Drop `-e`: ps selectors are additive, so `-e --pid` still
        selects every process rather than restricting the scan.
        """
        if not pids:
            raise ValueError("the control requires a nonempty PID allowlist")
        src = MAILBOX.read_text(encoding="utf-8")
        scan = "ps -ww -eo pid,ppid,args --no-headers"
        assert scan in src, (
            "the -ww invocation is gone from flow-wave-mailbox.sh - if the scan "
            "was rewritten, update this control; do NOT delete it (issue #904)"
        )
        copy = tmp / "mailbox-without-ww.sh"
        copy.write_text(
            src.replace(
                scan,
                "ps -o pid,ppid,args --no-headers --pid "
                + ",".join(str(pid) for pid in pids),
                1,
            ),
            encoding="utf-8",
        )
        copy.chmod(0o755)
        return copy

    def test_without_ww_requires_a_nonempty_pid_allowlist(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="nonempty PID allowlist"):
            self._without_ww(tmp_path, [])

    def test_scoped_ps_still_cuts_the_watcher_line_before_role(
        self, tmp_path: Path
    ) -> None:
        """Selecting only our PID must preserve the #904 truncation defect."""
        watcher = _live_watcher(tmp_path, "1", WAVE)
        try:
            env = os.environ.copy()
            env["COLUMNS"] = "60"
            out = subprocess.run(
                ["ps", "-o", "pid,ppid,args", "--no-headers",
                 "--pid", str(watcher.pid)],
                capture_output=True, text=True, env=env, check=True, timeout=10,
            ).stdout
            lines = out.splitlines()
            assert [line.split()[0] for line in lines] == [str(watcher.pid)], (
                f"the PID allowlist did not select exactly our watcher: {out!r}"
            )
            assert "--role" not in lines[0], (
                f"scoping ps erased the #904 truncation precondition: {lines[0]!r}"
            )
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_a_narrow_COLUMNS_cuts_the_watcher_line_before_role(
        self, tmp_path: Path
    ) -> None:
        """Precondition for the two tests below, asserted rather than assumed.

        If the cut did not land before `--role`, both would pass for the wrong
        reason and the control would prove nothing (CLAUDE.md: a fixture that
        constructs a NEGATIVE condition must assert that precondition).
        """
        watcher = _live_watcher(tmp_path, "1", WAVE)
        try:
            env = os.environ.copy()
            env["COLUMNS"] = "60"
            out = subprocess.run(
                ["ps", "-eo", "pid,ppid,args", "--no-headers"],
                capture_output=True, text=True, env=env, check=False,
            ).stdout
            lines = [ln for ln in out.splitlines()
                     if ln.split()[:1] == [str(watcher.pid)]]
            assert lines, "the watcher was not in the process table at all"
            assert "--role" not in lines[0], (
                f"COLUMNS=60 did not cut before --role; this host does not "
                f"reproduce the #904 condition and the control below is inert: "
                f"{lines[0]!r}"
            )
            # And with -ww the same process IS fully visible.
            wide = subprocess.run(
                ["ps", "-ww", "-eo", "pid,ppid,args", "--no-headers"],
                capture_output=True, text=True, env=env, check=False,
            ).stdout
            wide_lines = [ln for ln in wide.splitlines()
                          if ln.split()[:1] == [str(watcher.pid)]]
            assert wide_lines and "--role" in wide_lines[0], (
                "-ww did not restore the full argv"
            )
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_without_ww_a_live_watcher_reads_as_a_confident_zero(
        self, tmp_path: Path
    ) -> None:
        """THE CONTROL: the pre-fix script, and the answer it gives is wrong.

        Not merely a lower count - a CONFIDENT one. The watcher is live and
        armed, and the lane says nothing is there. A neighbour whose truncated
        argv would poison a host-wide scan must not change that answer (#1092).
        """
        watcher = _live_watcher(tmp_path, "1", WAVE)
        try:
            decoy_role = "d"
            decoy_wave = "neighbour-1092-decoy-wave"
            decoy_dir = tmp_path / "decoy"
            decoy_env = os.environ.copy()
            decoy_env["FLOW_WAVE_MAILBOX_DIR"] = str(decoy_dir)
            # Measured at COLUMNS=60: "... watch --role d --w". Starting in
            # ROOT with scripts/ in argv cuts before the role on this host.
            decoy = subprocess.Popen(
                ["bash", "flow-wave-mailbox.sh", "watch", "--role", decoy_role,
                 "--wave", decoy_wave, "--timeout", "30", "--interval", "1", "--peek"],
                cwd=ROOT / "scripts", env=decoy_env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            try:
                heartbeat = decoy_dir / decoy_wave / f".watch-{decoy_role}"
                assert _wait_for(heartbeat.exists), "decoy never armed"

                env = os.environ.copy()
                env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
                env["FLOW_WAVE_NOW"] = str(int(time.time()))
                env["FLOW_WAVE_WATCHER_SCAN"] = "ps"
                env["COLUMNS"] = "60"

                # PROVE the decoy is genuinely poisoning-shaped before trusting
                # its exclusion below. Same scoped scan, decoy PID INCLUDED:
                # if this does not flip away from "0", the decoy never reached
                # the truncation danger zone and the isolation check beneath it
                # would pass for the wrong reason - proving nothing (#1092,
                # same discipline as the class's own COLUMNS precondition test).
                poisoned = subprocess.run(
                    ["bash", str(self._without_ww(tmp_path, [watcher.pid, decoy.pid])),
                     "list", "--wave", WAVE],
                    capture_output=True, text=True, env=env, check=False, timeout=60,
                )
                assert decoy.poll() is None, "decoy exited before the poisoning check ran"
                poisoned_row = _watch_rows(poisoned)["1"]
                assert poisoned_row[1] != "0", (
                    f"the decoy did not land in the truncation danger zone, so "
                    f"including it did not poison the scan - this fixture does "
                    f"not reproduce #1092 and the isolation check below proves "
                    f"nothing: {poisoned_row!r}:\n{poisoned.stdout}"
                )

                proc = subprocess.run(
                    ["bash", str(self._without_ww(tmp_path, [watcher.pid])),
                     "list", "--wave", WAVE],
                    capture_output=True, text=True, env=env, check=False, timeout=60,
                )
                assert decoy.poll() is None, "decoy exited before the isolated scan finished"
                row = _watch_rows(proc)["1"]
                assert row[1] == "0", (
                    f"expected the pre-fix confident zero despite a live neighbour "
                    f"outside the PID allowlist, got {row!r}:\n{proc.stdout}"
                )
            finally:
                decoy.kill()
                decoy.communicate(timeout=10)
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_with_ww_the_same_watcher_is_seen(self, tmp_path: Path) -> None:
        """The fix: the same live watcher, the same narrow COLUMNS, now matched.

        The lane answers `unknown` rather than a count, and that is CORRECT and
        unrelated to #904: a real watcher's match cannot be verified as OURS by
        this lane, because `FLOW_WAVE_MAILBOX_DIR` travels in the environment and
        `ps -eo args` cannot see it (issue #845). The point here is that the
        watcher is SEEN at all - `unknown` means "matched, cannot attribute",
        where the control's `0` means "nothing is there".
        """
        watcher = _live_watcher(tmp_path, "1", WAVE)
        try:
            proc = _run_at(
                tmp_path, str(int(time.time())), "list", "--wave", WAVE,
                FLOW_WAVE_WATCHER_SCAN="ps", COLUMNS="60",
            )
            row = _watch_rows(proc)["1"]
            assert row[1] == "unknown", (
                f"the watcher was not seen even with -ww, so #904 is not fixed "
                f"or this lane changed: got {row!r}\n{proc.stdout}"
            )
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)


# Guarded HERE rather than inherited from above. #923 inserted a class directly
# above this one, Python applied the decorator pair to whichever class came next,
# and this one was displaced out from under its own guards. The tell was a
# DOUBLED decorator stack three lines up - harmless at runtime, so no linter,
# gate or test flagged it, and it survived until someone measured.
#
# Measured cost, which is worse than the red pipeline #926 records: with `ps`
# absent this class PASSED. It forces the ps lane via FLOW_WAVE_WATCHER_SCAN and
# asserts the lane reports `unknown`; without ps the lane reports `unknown` for
# an unrelated reason, so its green established nothing about the collision it
# exists to reproduce.
@requires_bash
@requires_ps
class TestPsFallbackWatcherIdentityAcrossDirectories:
    def test_a_live_watcher_in_a_different_directory_is_unknown_not_a_false_count(
        self, tmp_path: Path
    ) -> None:
        """The deterministic reproduction issue #845 asked for, mirroring
        `TestWatcherIdentityAcrossDirectories` above but forcing the `ps`
        fallback lane specifically: same role, same literal wave NAME, two
        different `FLOW_WAVE_MAILBOX_DIR` values, one real watcher process
        in directory B only.

        Before the fix, A's query saw B's process and reported
        `FLOW_MAILBOX_WATCHER_COUNT=1` / `armed` - a real live watcher, just
        for the WRONG mailbox, exactly the collision #821 fixed for the
        `/proc` lane. After the fix, A's query cannot verify the match and
        reports `unknown` - not a false `1` (over-claims a watcher A does
        not have), and not a false `0` either (the opposite wrong answer:
        silently discarding the ambiguity and claiming nothing is there,
        which the module docstring is explicit is NOT what `unknown` means -
        `unknown` is "cannot tell", never rounded to zero).
        """
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        env_b = os.environ.copy()
        env_b["FLOW_WAVE_MAILBOX_DIR"] = str(dir_b)
        watcher = subprocess.Popen(
            [
                "bash", str(MAILBOX), "watch", "--role", "1", "--wave", WAVE,
                "--timeout", "30", "--interval", "5", "--peek",
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env_b,
        )
        try:
            wf = dir_b / WAVE / ".watch-1"
            assert _wait_for(wf.exists, timeout=10), "watcher never armed"

            env_a = os.environ.copy()
            env_a["FLOW_WAVE_MAILBOX_DIR"] = str(dir_a)
            env_a["FLOW_WAVE_WATCHER_SCAN"] = "ps"
            from_a = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--status", "--role", "1", "--wave", WAVE],
                capture_output=True, text=True, env=env_a, check=False,
            )
            assert _detail(from_a, "FLOW_MAILBOX_WATCHER_COUNT") == "unknown", (
                "the ps-fallback lane cannot verify a matched process belongs to "
                "THIS mailbox and must say so - not falsely claim B's watcher as "
                "A's (the pre-#845 bug), and not silently claim 0 either"
            )
            assert _detail(from_a, "FLOW_MAILBOX_WATCH_STATE") == "unknown"

            # B's OWN scan cannot verify identity via this lane either - the
            # fix does not selectively trust the mailbox that happens to be
            # right; it withholds confidence from every candidate equally,
            # because nothing observable tells B's scan it is the OWNER of
            # the match rather than another bystander.
            env_b_query = os.environ.copy()
            env_b_query["FLOW_WAVE_MAILBOX_DIR"] = str(dir_b)
            env_b_query["FLOW_WAVE_WATCHER_SCAN"] = "ps"
            from_b = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--status", "--role", "1", "--wave", WAVE],
                capture_output=True, text=True, env=env_b_query, check=False,
            )
            assert _detail(from_b, "FLOW_MAILBOX_WATCHER_COUNT") == "unknown"
        finally:
            watcher.kill()
            watcher.communicate(timeout=10)

    def test_no_match_at_all_still_reads_a_confident_dead(self, tmp_path: Path) -> None:
        """The one case that needs no verification: nothing in the process
        table matches this wave and role at all, so there is no candidate to
        be ambiguous ABOUT. This must stay a real `dead`/`0`, not `unknown` -
        the fix narrows confidence only where an actual unverifiable match
        exists, it does not make the whole lane universally unknown.

        STUBBED, and it has to be (#904 / PR #923). The first version ran the
        real `ps` against the host process table and asserted a confident zero
        - a property of the whole machine, which a test cannot control. It
        passed on a developer host and failed in CI, because the `*)` branch of
        the wave match sets `unreadable=1` for ANY watcher-shaped line carrying
        `--role` and no `--wave` while we ask about a named wave. One such
        process anywhere on the box - a default-wave watcher, or a leaked one
        from an earlier suite - turns this lane's answer into `unknown` for
        reasons that have nothing to do with the code under test.

        Reproduced deliberately: planting `bash <dir>/flow-wave-mailbox.sh
        watch --role 9` and re-running the original produced exactly the CI
        failure, `assert 'unknown' == '0'`. So the stub is not tidiness - it is
        the difference between asserting something about this lane and
        asserting something about whoever else is on the host.

        The table below is the truest statement of the docstring's claim: a
        watcher-shaped line that WAS read and says "not you" (a different,
        non-prefix wave), plus an unrelated process. Nothing matches, nothing
        is ambiguous, so the verdict must be a confident zero."""
        bin_dir = _stub_ps(
            tmp_path,
            "    1     0 /sbin/init\n"
            "  500     1 sshd: /usr/sbin/sshd\n"
            "  999     1 bash /a/long/path/scripts/flow-wave-mailbox.sh watch"
            " --role 7 --wave someoneelse-entirely",
        )
        proc = _run_with_ps(
            tmp_path, bin_dir, "watch", "--status", "--role", "1", "--wave", WAVE,
        )
        assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "0", proc.stdout
        assert _detail(proc, "FLOW_MAILBOX_WATCH_STATE") in ("absent", "dead")


def _ack_file(tmp: Path, wave: str, box: str) -> Path:
    return tmp / "mb" / wave / f".ack-{box}"


def _surfaced_file(tmp: Path, wave: str, role: str) -> Path:
    return tmp / "mb" / wave / f".supervise-{role}.surfaced"


@requires_bash
class TestSupervisorNeverAcknowledges:
    """The ack must not be producible by the watcher (issues #867, #873).

    `supervise` armed `watch --consume`, so the daemon acknowledged every
    message it printed - into a log, from a detached process that is not the
    recipient. Measured on a live wave: 7 of 7 assignments acked, 0 delivered,
    for most of a working session (#873).

    The damage was not the delivery gap, which #814 documented as a residual.
    It was that all four tells an orchestrator is told to steer by went quiet
    at once, so a worker that had received nothing rendered as a healthy row -
    and a wrong receipt is worse than no receipt, because it removes the reason
    to check.

    It also inverted the separation #814 built deliberately: `route_state`
    reads ack evidence precisely so it fails INDEPENDENTLY of `watch`'s process
    check. The polling process became the source of the ack evidence, so one
    instrument manufactured the other's.
    """

    def _launch(self, tmp_path: Path, role: str = "1", timeout: str = "2",
                interval: str = "1") -> None:
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        subprocess.run(
            ["bash", str(MAILBOX), "supervise", "--role", role, "--wave", WAVE,
             "--timeout", timeout, "--interval", interval],
            capture_output=True, text=True, env=env, check=False, timeout=30,
            # Never the repository worktree - see TestSupervise._launch
            # (issue #1116).
            cwd=str(tmp_path),
        )

    def _teardown(self, tmp_path: Path, role: str = "1") -> None:
        """Same fast path as TestSupervise._kill_daemon, same reason it
        delegates (issue #1116): this used to SIGTERM the pid alone and wait
        10s without checking, so it leaked on exactly the daemons that were
        slowest to die."""
        result = reap_supervise_daemons(tmp_path)
        assert not result.survivors, (
            f"supervise daemon(s) {result.survivors} survived SIGKILL"
        )

    def test_its_daemon_also_never_inherits_the_repository_as_its_cwd(
        self, tmp_path: Path
    ) -> None:
        """The same property as TestSupervise's, pinned on THIS class's own
        launcher (issue #1116).

        Two classes in this module start supervise daemons, each through its
        own `_launch`. A control that covered only one would leave the other
        free to regress silently, and the whole point of the property is that
        no leaked daemon anywhere in this suite can pin the worktree.
        """
        self._launch(tmp_path)
        pf = _supervise_pidfile(tmp_path, WAVE, "1")
        pid = _pid_from(pf, timeout=10)
        try:
            cwd = Path(os.readlink(f"/proc/{pid}/cwd")).resolve()
            assert cwd != ROOT and ROOT not in cwd.parents, (
                f"daemon {pid} holds {cwd}, inside the repository at {ROOT}"
            )
        finally:
            self._teardown(tmp_path)

    def test_supervised_mail_stays_unread_until_the_agent_acks(
        self, tmp_path: Path
    ) -> None:
        """#867's probe, end to end. It used to end with `empty`."""
        self._launch(tmp_path)
        try:
            _run(tmp_path, "send", "--to", "1", "--wave", WAVE, "--body", "ASSIGNMENT: take #999")
            # Give the daemon several re-arm cycles to do its worst.
            assert _wait_for(
                lambda: "surfaced" in _supervise_log(tmp_path, WAVE, "1").read_text(),
                timeout=SURFACE_WAIT,
            ), "the supervisor never surfaced the message"

            listed = _run(tmp_path, "list", "--wave", WAVE)
            assert _detail(listed, "FLOW_MAILBOX_UNREAD") == "1"

            # The ack set is the agent's alone. Not merely empty of this rev -
            # the supervisor had no reason to create the file at all.
            assert not _ack_file(tmp_path, WAVE, "outbox-1.md").exists()

            # And the content is still there for the agent to actually read.
            peeked = _run(tmp_path, "read", "--role", "1", "--wave", WAVE, "--peek")
            assert "ASSIGNMENT: take #999" in peeked.stdout
        finally:
            self._teardown(tmp_path)

    def test_route_does_not_read_confirmed_on_a_supervisor_ack(
        self, tmp_path: Path
    ) -> None:
        """`route=confirmed` is documented as positive evidence the route
        works. Under the old daemon it was positive evidence that *something*
        acknowledged, and #814 introduced the something."""
        self._launch(tmp_path)
        try:
            _run(tmp_path, "send", "--to", "1", "--wave", WAVE, "--body", "hello")
            assert _wait_for(
                lambda: "surfaced" in _supervise_log(tmp_path, WAVE, "1").read_text(),
                timeout=SURFACE_WAIT,
            )
            listed = _run(tmp_path, "list", "--wave", WAVE)
            assert "confirmed" not in listed.stdout

            # Positive control: an AGENT ack does confirm it, so this test
            # cannot pass on a route_state that never says `confirmed`.
            _run(tmp_path, "ack", "--role", "1", "--wave", WAVE, "--revs", "1")
            after = _run(tmp_path, "list", "--wave", WAVE)
            assert "confirmed" in after.stdout
        finally:
            self._teardown(tmp_path)

    def test_the_supervisor_does_not_spin_on_mail_it_has_surfaced(
        self, tmp_path: Path
    ) -> None:
        """The failure mode #867 names in its own proposed approach: with
        `--peek` nothing moves, so a naive daemon re-fires on the same mail
        forever. The watermark is what makes peeking viable."""
        self._launch(tmp_path, timeout="1", interval="1")
        try:
            _run(tmp_path, "send", "--to", "1", "--wave", WAVE, "--body", "one")
            assert _wait_for(
                lambda: "surfaced" in _supervise_log(tmp_path, WAVE, "1").read_text(),
                timeout=SURFACE_WAIT,
            )
            # Several re-arm cycles on the same unread message - counted
            # (issue #2040), not a fixed 6 s. A launch proves only that the
            # PREVIOUS inner watch finished (and its surface, if any, was
            # logged), so four post-trigger launches are three COMPLETED
            # cycles that re-armed against that mail. The spin check reads
            # first: a spinning daemon's inner watches exit on their first
            # poll and can be too short-lived to count, and the failure that
            # matters is the spin, not the count.
            cycles = _await_daemon_cycles(
                _daemon_pid(tmp_path, WAVE, "1"), 4, after_trigger=True,
                timeout=SURFACE_WAIT,
            )
            surfaced = [
                ln for ln in _supervise_log(tmp_path, WAVE, "1").read_text().splitlines()
                if "surfaced" in ln
            ]
            assert len(surfaced) == 1, f"spun: {len(surfaced)} surfaces for one message"
            assert cycles == 4, f"only {cycles} re-arm launch(es) after the first surface"

            # A HIGHER rev must still wake it - the watermark suppresses
            # repeats, never new mail.
            _run(tmp_path, "send", "--to", "1", "--wave", WAVE, "--body", "two")
            assert _wait_for(
                lambda: len([
                    ln for ln in
                    _supervise_log(tmp_path, WAVE, "1").read_text().splitlines()
                    if "surfaced" in ln
                ]) == 2,
                timeout=SURFACE_WAIT,
            ), "a second message did not wake the supervisor"
            # ...and that second surface was the NEW revision, not a late
            # repeat of the first: the daemon's watermark reached rev 2.
            watermark = (tmp_path / "mb" / WAVE / ".supervise-1.surfaced").read_text()
            revs = [int(ln.split()[1]) for ln in watermark.splitlines() if len(ln.split()) == 2]
            assert revs and max(revs) == 2, f"watermark never reached rev 2: {watermark!r}"
        finally:
            self._teardown(tmp_path)

    def test_the_watermark_is_daemon_local_and_never_the_ack_set(
        self, tmp_path: Path
    ) -> None:
        """The two files must stay distinct. If the watermark were ever read
        by the reporting side, this whole fix would be the original defect
        wearing a different filename."""
        self._launch(tmp_path)
        try:
            _run(tmp_path, "send", "--to", "1", "--wave", WAVE, "--body", "x")
            assert _wait_for(_surfaced_file(tmp_path, WAVE, "1").exists, timeout=SURFACE_WAIT)
            assert _surfaced_file(tmp_path, WAVE, "1").read_text().strip() == "outbox-1.md 1"
            assert not _ack_file(tmp_path, WAVE, "outbox-1.md").exists()
            assert _detail(_run(tmp_path, "list", "--wave", WAVE), "FLOW_MAILBOX_UNREAD") == "1"
        finally:
            self._teardown(tmp_path)

    def test_surfaced_state_requires_peek(self, tmp_path: Path) -> None:
        """Refused, not ignored: the two flags express opposite intentions
        about who may acknowledge."""
        p = _run(tmp_path, "watch", "--role", "1", "--wave", WAVE, "--consume",
                 "--surfaced-state", str(tmp_path / "s"), "--timeout", "0")
        assert p.returncode == 2
        assert "requires --peek" in p.stderr

    def test_the_daemon_never_arms_a_consuming_watch(self) -> None:
        """A structural guard on the regression path itself.

        Every behavioural test above needs a running daemon and real timing.
        This one reads the source, because the defect was a single word - the
        daemon armed `--consume` - and it survived review, shipped, and ran a
        whole live wave before anyone noticed. A one-word regression deserves a
        check that cannot be flaky.

        Asserted on the daemon's OWN invocation only: `--consume` remains a
        valid, documented option for a caller who is genuinely the recipient.
        """
        src = MAILBOX.read_text()
        start = src.index("__supervise_daemon)")
        daemon = src[start:]
        arm = [
            ln for ln in daemon.splitlines()
            if 'bash "$0" watch' in ln
        ]
        assert len(arm) == 1, f"expected exactly one inner-watch arm, found {len(arm)}"
        block = daemon[daemon.index(arm[0]):]
        block = block[: block.index("INNER_RC=")]
        assert "--peek" in block, "the daemon must peek"
        assert "--surfaced-state" in block, "peeking without a watermark spins (#867)"
        assert "--consume" not in block, (
            "the supervisor daemon must never acknowledge on an agent's behalf "
            "(#867, #873) - an ack is a receipt, and a detached daemon is not a recipient"
        )


# ---------------------------------------------------------------------------
# Issue #904: `ps` truncates argv, and the lane answered a confident ZERO.
#
# `ps` clips the `args` column to the OUTPUT WIDTH when stdout is not a
# terminal - inside tmux, the pane's width, i.e. whatever `-x` the session was
# spawned with. So whether a watcher is visible depends on the product of two
# incidental facts: how long the checkout path is, and how wide someone's
# terminal is. Neither is a property of the watcher, the mailbox or the wave.
#
# The direction is what makes it dangerous. A truncated view matches nothing,
# `surviving` stays empty, and the lane returns a confident zero rather than
# `unknown`. `watch=DEAD(0 watchers)` is a blocker signal in /flow:wave, so a
# live, correctly-armed worker reads as deaf - and #845's guard for
# unverifiable matches is BYPASSED rather than triggered, because truncation
# removes the candidate that would have raised the ambiguity.
#
# These drive the lane with a STUB `ps` on PATH rather than a real long-argv
# process, because the truncation width is the terminal's and a test cannot
# rely on the harness running at any particular one. The stub reproduces the
# shape the real tool produces; the width it would have chosen is not the
# property under test.
# ---------------------------------------------------------------------------


def _stub_ps(tmp: Path, lines: str) -> Path:
    """A `ps` that prints exactly `lines` for a full-table query.

    ARGUMENT-AWARE, and it has to be: `self_chain_ps()` walks the ancestry with
    `ps -o ppid= -p <pid>` until it reaches pid 1, so a stub that answers every
    invocation with the same table never terminates that walk. The first draft
    of this helper did exactly that and hung all four tests to their 60s
    timeout - the stub, not the lane. Answering the ancestry query with `1` ends
    the walk on its first step.
    """
    bin_dir = tmp / "stubbin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "ps"
    stub.write_text(
        "#!/bin/bash\n"
        "case \"$*\" in\n"
        "  *'-o ppid='*) echo 1 ;;\n"
        "  *) cat <<'PSEOF'\n" + lines + "\nPSEOF\n"
        "  ;;\n"
        "esac\n"
    )
    stub.chmod(0o755)
    return bin_dir


def _run_with_ps(tmp: Path, bin_dir: Path, *args: str):
    env = os.environ.copy()
    env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp / "mb")
    env["FLOW_WAVE_WATCHER_SCAN"] = "ps"
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    return subprocess.run(
        ["bash", str(MAILBOX), *args],
        capture_output=True, text=True, env=env, check=False, timeout=60,
    )


@requires_bash
def test_a_wave_value_severed_mid_token_reads_unknown_not_zero(tmp_path: Path) -> None:
    """The measured failure: the cut lands inside the `--wave` value.

    `--wave testwave-abc` clipped to `--wave testwave-a` is a watcher-shaped
    line whose wave this scan cannot read. It used to fall through the
    "different wave" branch and be discarded silently, leaving a confident
    zero. A field that could not be READ is not a field that said "not you".
    """
    wave = "testwave-abcdef"
    bin_dir = _stub_ps(
        tmp_path,
        f"    1     0 /sbin/init\n"
        f"  999     1 bash /a/very/long/checkout/path/scripts/flow-wave-mailbox.sh watch --role 1 --wave {wave[:10]}",
    )
    proc = _run_with_ps(tmp_path, bin_dir, "watch", "--status", "--role", "1", "--wave", wave)
    assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "unknown", (
        "a wave value severed mid-token must be undecidable, never a confident "
        f"zero - a live worker reads as deaf:\n{proc.stdout}"
    )


@requires_bash
def test_a_watcher_shaped_line_with_no_wave_field_reads_unknown(tmp_path: Path) -> None:
    """Cut before `--wave` entirely: still watcher-shaped, still unreadable.

    The `--wave`-absent branch legitimately means "the default wave" for a
    watcher that passed no `--wave`. It cannot also mean "I could not see the
    one it passed" while we are asking about a NAMED wave.

    KEPT DELIBERATELY by the #937 ruling (owner, 2026-09-16), not left
    untouched by omission. That issue asked whether #904's `-ww` retires this
    conservatism; the answer is no, because `-ww` is a procps-ng guarantee and
    this lane runs only where `/proc` is absent - i.e. where `ps` is not
    procps-ng. The decision and its reversal trigger are recorded beside the
    branch in `scripts/flow-wave-mailbox.sh`.

    This is the load-bearing assertion that issue names: deleting the
    `unreadable=1` on that branch turns this direction into a confident zero,
    and `watch=DEAD(0 watchers)` is a blocker signal in /flow:wave. Its
    sibling below pins the other direction.
    """
    bin_dir = _stub_ps(
        tmp_path,
        "    1     0 /sbin/init\n"
        "  999     1 bash /a/long/path/scripts/flow-wave-mailbox.sh watch --role 1",
    )
    proc = _run_with_ps(tmp_path, bin_dir, "watch", "--status", "--role", "1", "--wave", "testwave-x")
    assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "unknown", proc.stdout


@requires_bash
def test_a_no_wave_watcher_on_the_default_wave_is_also_unknown(tmp_path: Path) -> None:
    """The OTHER direction of the same branch - uncommitted until #937.

    A watcher-shaped line with no `--wave`, asked about while WE are on the
    default wave, takes the opposite route: it falls through as a match
    candidate rather than raising `unreadable`. Measured output is `unknown`
    all the same, because #845's guard turns any surviving match into
    `unknown` - this lane cannot verify that a genuine match is OURS, since
    `FLOW_WAVE_MAILBOX_DIR` travels in the environment and `ps` cannot read it.

    Two routes, one answer, and only one of them was pinned before this test.

    THE RED CASE, run rather than asserted (2026-09-16). Change the branch at
    `scripts/flow-wave-mailbox.sh` to take the default-wave direction as a
    confident non-match while leaving the named-wave conservatism intact::

        *) if [ "$wave" = "default" ]; then continue; else unreadable=1; continue; fi ;;

    That reds THIS test and nothing else in the ps-lane battery - measured: 1
    failed, 4 passed. Before this case existed it reded nothing at all, which
    is the gap being closed: "resolve the asymmetry" is the obvious edit for
    the next reader to make, and the suite had no way to answer back.

    The coarser mutation - dropping the branch to a bare `continue`, so
    absence never matches in either direction - reds this and its named-wave
    sibling together (2 failed, 3 passed), and deleting only the named-wave
    `unreadable=1` reds the sibling alone (1 failed, 4 passed). Three
    mutations, three distinct signatures: the battery discriminates between
    them rather than merely going red.

    It also pins the lane's two-valued shape: `0` or `unknown`, never a
    positive count.
    """
    bin_dir = _stub_ps(
        tmp_path,
        "    1     0 /sbin/init\n"
        "  999     1 bash /a/long/path/scripts/flow-wave-mailbox.sh watch --role 1",
    )
    proc = _run_with_ps(tmp_path, bin_dir, "watch", "--status", "--role", "1")
    assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "unknown", (
        "a no-`--wave` watcher seen while we are on the default wave must not "
        "read as a confident zero - the ps lane cannot verify the match is "
        f"ours (#845), so `unknown` is the only honest answer:\n{proc.stdout}"
    )


@requires_bash
def test_a_genuinely_different_wave_is_still_a_confident_zero(tmp_path: Path) -> None:
    """The narrowing must not swallow the `dead` verdict it sits next to.

    This is the mirror failure, and the issue is explicit about it: the fix
    narrows confidence only where an ambiguity actually exists. A wave name
    that is not a prefix of ours was READ, and it said "not you" - that is a
    real answer and must stay a confident zero.
    """
    bin_dir = _stub_ps(
        tmp_path,
        "    1     0 /sbin/init\n"
        "  999     1 bash /p/scripts/flow-wave-mailbox.sh watch --role 1 --wave someoneelse --consume",
    )
    proc = _run_with_ps(tmp_path, bin_dir, "watch", "--status", "--role", "1", "--wave", "testwave-x")
    assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "0", (
        "a wave name that was READ and differs is a real answer, not an "
        f"ambiguity - this must stay a confident zero:\n{proc.stdout}"
    )


@requires_bash
def test_an_empty_process_table_is_still_a_confident_zero(tmp_path: Path) -> None:
    """No watcher-shaped line at all: nothing to be ambiguous about."""
    bin_dir = _stub_ps(tmp_path, "    1     0 /sbin/init\n  500     1 sshd: /usr/sbin/sshd")
    proc = _run_with_ps(tmp_path, bin_dir, "watch", "--status", "--role", "1", "--wave", "testwave-x")
    assert _detail(proc, "FLOW_MAILBOX_WATCHER_COUNT") == "0", proc.stdout


# --------------------------------------------------------------------------- #
# #971 - out-of-band acknowledgement, and escalating an unanswered message
# --------------------------------------------------------------------------- #


@requires_bash
def test_an_ordinary_ack_records_no_channel(tmp_path: Path) -> None:
    _run(tmp_path, "send", "--to", "w1", "--from", "orchestrator", "--wave", "zz", "--body", "x")
    _run(tmp_path, "ack", "--role", "w1", "--wave", "zz", "--revs", "1")
    assert not (tmp_path / "mb" / "zz" / ".ackob-outbox-w1.md").exists()


@requires_bash
def test_answered_elsewhere_records_the_channel(tmp_path: Path) -> None:
    """Half one of #971, and the reason half two is safe.

    `/flow:wave` recommends lane 1 as the fast path, so an orchestrator answering
    in real time while the durable copies sit unacked is the ORDINARY healthy
    shape - measured in this wave as `route=UNCONFIRMED unread=8` on a row that
    was replying to everything. An escalation keyed on `unconfirmed` without this
    would fire spuriously all day on a wave where nothing is wrong.
    """
    _run(tmp_path, "send", "--to", "w2", "--from", "orchestrator", "--wave", "zz", "--body", "x")
    out = _run(tmp_path, "ack", "--role", "w2", "--wave", "zz", "--revs", "1", "--answered-elsewhere")
    assert _verdict(out) == "acked", out.stdout
    rec = tmp_path / "mb" / "zz" / ".ackob-outbox-w2.md"
    assert rec.exists() and rec.read_text(encoding="utf-8").strip() == "1"


@requires_bash
def test_escalate_does_not_fire_when_nothing_was_sent(tmp_path: Path) -> None:
    out = _run(tmp_path, "escalate", "--role", "w1", "--wave", "zz")
    assert "FLOW_MAILBOX_ESCALATE=none" in out.stdout, out.stdout
    # The verdict must say what it EXAMINED. "nothing to escalate" and "nothing to
    # escalate, having examined 0 messages" are different claims, and only the
    # second can be told from a check that looked at nothing at all.
    assert "FLOW_MAILBOX_ESCALATE_EXAMINED=0" in out.stdout, out.stdout


@requires_bash
def test_escalate_does_not_fire_inside_the_bound(tmp_path: Path) -> None:
    _run(tmp_path, "send", "--to", "orchestrator", "--from", "w1", "--wave", "zz", "--body", "recent")
    out = _run(tmp_path, "escalate", "--role", "w1", "--wave", "zz")
    assert "FLOW_MAILBOX_ESCALATE=pending" in out.stdout, out.stdout
    assert "FLOW_MAILBOX_ESCALATE_EXAMINED=1" in out.stdout, out.stdout


@requires_bash
def test_escalate_does_not_fire_when_acknowledged(tmp_path: Path) -> None:
    """Aged well past the bound, but answered. Silence ALONE never escalates."""
    _run(tmp_path, "send", "--to", "orchestrator", "--from", "w1", "--wave", "zz", "--body", "x")
    _run(tmp_path, "ack", "--role", "orchestrator", "--wave", "zz", "--from", "w1", "--revs", "1")
    out = _run_at(tmp_path, str(int(time.time()) + 99999), "escalate", "--role", "w1", "--wave", "zz")
    assert "FLOW_MAILBOX_ESCALATE=acked" in out.stdout, out.stdout
    assert "FLOW_MAILBOX_ESCALATE_EXAMINED=1" in out.stdout, out.stdout


@requires_bash
def test_escalate_fires_once_then_refuses_the_same_rev(tmp_path: Path) -> None:
    """The firing case, and the guard that keeps it from becoming a timer.

    All three conditions hold: unacked, past the bound, never escalated. The
    second call has the identical state and must refuse - one wake per
    outstanding rev, or the reminder becomes the periodic ping the ticket
    excludes, and a signal that fires when nothing is new is how a signal dies.
    """
    _run(tmp_path, "send", "--to", "orchestrator", "--from", "w1", "--wave", "zz", "--body", "x")
    later = str(int(time.time()) + 99999)

    # The prior escalation is SEEDED rather than produced by a first call.
    #
    # An earlier version of this test called escalate twice and guarded the second
    # assertion behind `if the first fired`. Resolution needs a live session
    # record, which a bare test environment has not got, so the first call
    # returned `unresolved`, the guard never ran, and the test passed having
    # exercised nothing. The #970 mutation battery caught it: disabling the
    # already-escalated check left every test green.
    #
    # Seeding makes the guard reachable with no dependency on resolution - and the
    # guard runs BEFORE resolution, so this is the real code path.
    (tmp_path / "mb" / "zz" / ".esc-inbox-w1.md").write_text("1\n", encoding="utf-8")
    out = _run_at(tmp_path, later, "escalate", "--role", "w1", "--wave", "zz")
    assert "FLOW_MAILBOX_ESCALATE=already" in out.stdout, out.stdout
    assert "FLOW_MAILBOX_ESCALATE_REV=1" in out.stdout, out.stdout


def _resolvable(tmp: Path, target: str = "orchestrator", pid: str = "4242") -> dict[str, str]:
    """Make `escalate` able to RESOLVE a target, so the fire path is reachable.

    Resolution runs before the lock and needs a registry socket plus a matching
    session record, neither of which a bare environment has - so every escalate
    test until now stopped at `unresolved` and the whole firing path, the printed
    instruction included, was never executed by anything.
    """
    home = tmp / "home"
    (home / ".claude" / "sessions").mkdir(parents=True, exist_ok=True)
    sock = f"/run/fake/{pid}.sock"
    (home / ".claude" / "sessions" / f"{pid}.json").write_text(
        json.dumps({"name": "peer-session", "messagingSocketPath": sock}), encoding="utf-8")
    env = {
        "HOME": str(home),
        "FLOW_WAVE_MAILBOX_DIR": str(tmp / "mb"),
        "FLOW_WAVE_REGISTRY_DIR": str(tmp / "reg"),
        "FLOW_WAVE_SOCK_DIR": str(tmp / "socks"),
        "FLOW_WAVE_HOST": "testhost",
    }
    subprocess.run(
        ["bash", str(REGISTRY), "register", target, "--wave", "zz", "--socket", f"uds:{sock}"],
        capture_output=True, text=True, env={**os.environ, **env}, check=False)
    return env


def _esc(tmp: Path, env: dict[str, str], *args: str, now: str | None = None):
    e = {**os.environ, **env}
    if now is not None:
        e["FLOW_WAVE_NOW"] = now
    return subprocess.run(["bash", str(MAILBOX), *args], capture_output=True,
                          text=True, env=e, check=False, timeout=60)


@requires_escalate_tools
def test_the_printed_ack_command_actually_clears_the_message(tmp_path: Path) -> None:
    """Run the instruction verbatim instead of asserting on its text.

    The escalation's whole value is the command it prints: if that command does
    not clear the message, the loop only LOOKS closed, which is worse than no
    instruction at all. Asserting on the wording cannot tell the difference, so
    this executes the printed line exactly as a reader would paste it.
    """
    env = _resolvable(tmp_path)
    _esc(tmp_path, env, "send", "--to", "orchestrator", "--from", "w1", "--wave", "zz", "--body", "x")
    later = str(int(time.time()) + 99999)
    fired = _esc(tmp_path, env, "escalate", "--role", "w1", "--wave", "zz", now=later)
    assert "FLOW_MAILBOX_ESCALATE=fire" in fired.stdout, (fired.stdout, fired.stderr)

    printed = [ln for ln in fired.stdout.splitlines() if "flow-wave-mailbox.sh ack " in ln]
    assert len(printed) == 1, printed
    argv = printed[0].split("flow-wave-mailbox.sh ", 1)[1].split()
    acked = _esc(tmp_path, env, *argv)
    assert acked.returncode == 0, (acked.returncode, acked.stdout, acked.stderr)
    assert "FLOW_MAILBOX_ACKED=1" in acked.stdout, acked.stdout

    after = _esc(tmp_path, env, "escalate", "--role", "w1", "--wave", "zz", now=later)
    assert "FLOW_MAILBOX_ESCALATE=acked" in after.stdout, (
        "the printed command must actually clear the thing it names", after.stdout)


@requires_escalate_tools
def test_the_ack_names_the_box_reader_not_the_escalation_target(tmp_path: Path) -> None:
    """Codex pass 2. `--to reviewer` printed an ack against the wrong box.

    The durable copy lives in `inbox-<role>.md` and only the orchestrator reads
    inbox boxes. `ack` accepts `--from` for the orchestrator alone, so
    `ack --role reviewer --from w2` is REJECTED (exit 2). It fails loudly, which
    is the good case - but the reader who pastes the printed line gets an error
    instead of an ack, and the message stays unacked while the escalation has
    already reported the loop closed. Who we WOKE never changes who must ack.
    """
    env = _resolvable(tmp_path, target="reviewer")
    _esc(tmp_path, env, "send", "--to", "orchestrator", "--from", "w2", "--wave", "zz", "--body", "y")
    later = str(int(time.time()) + 99999)
    out = _esc(tmp_path, env, "escalate", "--role", "w2", "--wave", "zz", "--to", "reviewer", now=later)
    assert "FLOW_MAILBOX_ESCALATE=fire" in out.stdout, (out.stdout, out.stderr)
    line = [ln for ln in out.stdout.splitlines() if "flow-wave-mailbox.sh ack " in ln][0]
    assert "--role orchestrator" in line, (line,)
    assert "--role reviewer" not in line, ("the woken session is not the box reader", line)


@requires_escalate_tools
def test_an_ack_landing_during_the_claim_cancels_the_escalation(tmp_path: Path) -> None:
    """Codex pass 2. The claim re-validates under the lock, not just dedup.

    Everything before the lock is read unlocked, so an `ack` can land between
    deciding and claiming. Re-checking only "have I escalated this rev" still
    fires, waking somebody about a message that was answered while we looked.
    Held deterministically: the lock is taken from outside, escalate blocks on
    it, the ack lands underneath, and only then is the lock released.
    """
    env = _resolvable(tmp_path)
    _esc(tmp_path, env, "send", "--to", "orchestrator", "--from", "w1", "--wave", "zz", "--body", "z")
    later = str(int(time.time()) + 99999)
    lock = tmp_path / "mb" / "zz" / ".mailbox.lock"
    lock.touch()

    held = tmp_path / "claim-lock-held"
    output = tmp_path / "escalate-output"
    errors = tmp_path / "escalate-errors"
    holder = subprocess.Popen(
        ["flock", str(lock), "bash", "-c",
         'printf locked > "$1"; IFS= read -r _ || true', "lock-holder", str(held)],
        stdin=subprocess.PIPE,
    )
    esc = None
    try:
        assert _wait_for(held.exists, timeout=10), "the fixture never acquired the claim lock"
        with output.open("w") as stdout, errors.open("w") as stderr:
            esc = subprocess.Popen(
                ["bash", str(MAILBOX), "escalate", "--role", "w1", "--wave", "zz"],
                stdout=stdout, stderr=stderr, text=True,
                env={**os.environ, **env, "FLOW_WAVE_NOW": later},
            )
            # This verdict precedes the lock and proves the caller observed
            # the unacked revision. An ack before this event would not test
            # the under-lock recheck at all.
            assert _wait_for(
                lambda: "FLOW_MAILBOX_ESCALATE_REV=1" in output.read_text(), timeout=10,
            ), "escalate never observed the unacked revision before claiming"
            assert holder.poll() is None, "the fixture released its lock before the ack"
            # Direct write: the ack command itself would need the held lock.
            ackfile = tmp_path / "mb" / "zz" / ".ack-inbox-w1.md"
            ackfile.write_text("1\n", encoding="utf-8")
    finally:
        # The holder's lifetime is controlled by this pipe, not a four-second
        # sleep that can expire while the test process is descheduled.
        assert holder.stdin is not None
        holder.stdin.close()
        holder.wait(timeout=10)
        if esc is not None:
            esc.wait(timeout=30)
    out, err = output.read_text(), errors.read_text()
    assert "FLOW_MAILBOX_ESCALATE=fire" not in out, (
        "an escalation claimed after the message was acked wakes someone for nothing", out, err)
    assert "FLOW_MAILBOX_ESCALATE=acked" in out, (out, err)


@requires_bash
def test_escalate_refuses_to_guess_an_unresolvable_target(tmp_path: Path) -> None:
    """A send to a plausible neighbour succeeds against the WRONG session.

    That is worse than a refusal by exactly the amount a false success is worse
    than an error, so an address with no matching session record fails loudly.
    """
    # The message must land in inbox-w1.md, which is where escalate looks, so it
    # is addressed to the orchestrator. The UNRESOLVABLE thing is the escalation
    # TARGET, which is what this test is about.
    _run(tmp_path, "send", "--to", "orchestrator", "--from", "w1", "--wave", "zz", "--body", "x")
    out = _run_at(tmp_path, str(int(time.time()) + 99999),
                  "escalate", "--role", "w1", "--wave", "zz", "--to", "ghost")
    assert "FLOW_MAILBOX_ESCALATE=unresolved" in out.stdout, out.stdout
    assert out.returncode == 3, (out.returncode, out.stdout, out.stderr)


# --------------------------------------------------------------------------
# Leaked-daemon reaping (issue #1116)
#
# `supervise` detaches by construction (#814), so a test that starts a daemon
# owns a process pytest will never clean up. Left behind, it is reparented to
# `systemd --user` and holds its working directory open - which, before this
# fix, was the per-issue worktree, so `worktree-remove.sh`'s #888 occupancy
# guard refused to remove it at the end of nearly every `/flow:auto` run in
# this repo.
#
# The two controls below answer the two separable questions, because passing
# one while failing the other is exactly how this defect survived: the
# per-test kill calls WERE present and did run - they just could not finish
# the job.
# --------------------------------------------------------------------------


def test_an_irrelevant_child_cannot_satisfy_inner_watch_readiness() -> None:
    """A transient helper is a child, but is not the blocking watch (#1506)."""
    parent = subprocess.Popen(
        [sys.executable, "-c",
         "import subprocess, sys; subprocess.run([sys.executable, '-c', "
         "'import time; time.sleep(300)'])"],
        start_new_session=True,
    )
    try:
        assert _wait_for(lambda: bool(_children_of(parent.pid)), timeout=5), (
            "precondition: the unrelated parent must have a live child"
        )
        assert _inner_watch(parent.pid) is None
    finally:
        kill_supervise_daemon(parent.pid)
        parent.wait(timeout=10)


@requires_bash
class TestLeakedSuperviseDaemonsAreReaped:
    def _launch(
        self, tmp_path: Path, timeout: str = "30", role: str = "1"
    ) -> None:
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        subprocess.run(
            [
                "bash", str(MAILBOX), "supervise", "--role", role, "--wave", WAVE,
                "--timeout", timeout, "--interval", "1",
            ],
            capture_output=True, text=True, env=env, check=False, timeout=30,
            cwd=str(tmp_path),
        )

    def test_reaping_kills_the_daemon_and_the_inner_watch_it_blocks_on(
        self, tmp_path: Path
    ) -> None:
        """The kill MECHANISM, bounded so that the old one cannot pass it.

        The previous `_kill_daemon` sent SIGTERM to the daemon's pid alone and
        waited 10s, discarding the result. bash defers a trapped signal until
        its blocking foreground child returns, and that child is the inner
        `watch`, which blocks for its full `--timeout`. Measured on this host
        at `--timeout 10`: 7.30s for the pid, 0.10s for the process group.
        This test launches at `--timeout 30` and asserts the reap completes in
        under 5s, so a pid-only SIGTERM - which would have to wait out roughly
        28 remaining seconds - cannot satisfy it. The bound is the assertion;
        "it eventually died" would have passed on the broken version too.

        The inner `watch` is asserted dead separately because it shares the
        daemon's working directory: reaping the parent alone can leave the
        directory pinned by the child that outlived it.
        """
        self._launch(tmp_path)
        pid = _daemon_pid(tmp_path, WAVE, "1")

        # Preconditions. The whole point is to reap a daemon that is WEDGED
        # inside its blocking window, so the test must establish that it is
        # there before measuring how long it takes to die.
        watch_pid: int | None = None

        def inner_watch_ready() -> bool:
            nonlocal watch_pid
            watch_pid = _inner_watch(pid)
            return watch_pid is not None and _pid_not_zombie(watch_pid)

        assert _wait_for(inner_watch_ready, timeout=15), (
            "the daemon never spawned a live inner watch - nothing to block on, so "
            "this test would time a case it does not mean to exercise"
        )
        assert watch_pid is not None and _pid_not_zombie(watch_pid), (
            "the identified inner watch exited before the reap was timed"
        )
        children = [watch_pid]
        assert _pid_alive(pid)

        started = time.monotonic()
        result = reap_supervise_daemons(tmp_path)
        elapsed = time.monotonic() - started

        assert pid in result.leaked, (
            f"the reaper did not recognise {pid} as a live leaked daemon; it "
            f"reported {result.leaked}"
        )
        assert not result.survivors, f"the reap gave up on {result.survivors}"
        # A zombie holds no working directory. Both this helper and
        # _pid_alive exclude zombies since #1323; the older kill(pid, 0)
        # predicate could mistake a successful kill for a surviving process.
        assert not _pid_not_zombie(pid), f"daemon {pid} survived the reap"
        for child in children:
            assert not _pid_not_zombie(child), (
                f"inner watch {child} survived the reap and still holds the "
                "daemon's working directory"
            )
        assert elapsed < 5.0, (
            f"the reap took {elapsed:.2f}s - slow enough that it waited out the "
            "inner watch instead of killing the process group, which is the "
            "defect this replaced"
        )

    def test_a_failing_test_still_gets_its_leaked_daemon_reaped(
        self, pytester: pytest.Pytester, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The WIRING, exercised through a real pytest teardown.

        The mechanism above can be perfect and still never run. The failure
        this issue is about is a test that does not reach its own kill call,
        so the only honest way to check the backstop is to run a test that
        fails and then look at what survived it.

        Nothing here is hand-copied: the sub-run gets the REAL
        `tests/conftest.py` file and imports the REAL `tests.supervise_reap`
        off `PYTHONPATH`. Delete `autouse=True` from that conftest, or break
        the reaper, and this goes red - which is the property that makes it a
        control rather than a restatement.
        """
        pid_out = tmp_path / "leaked.pid"
        inner_out = tmp_path / "leaked-inner.pid"
        shutil.copy(ROOT / "tests" / "conftest.py", pytester.path / "conftest.py")
        monkeypatch.setenv("PYTHONPATH", str(ROOT))
        pytester.makepyfile(
            test_leaks_a_daemon=f"""
            import os, subprocess, time
            from pathlib import Path

            MAILBOX = {str(MAILBOX)!r}
            PID_OUT = {str(pid_out)!r}
            INNER_OUT = {str(inner_out)!r}

            def test_leaks_a_supervise_daemon_then_fails(tmp_path):
                env = os.environ.copy()
                env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
                subprocess.run(
                    ["bash", MAILBOX, "supervise", "--role", "1",
                     "--wave", "reapprobe", "--timeout", "30", "--interval", "1"],
                    capture_output=True, text=True, env=env, check=False,
                    timeout=30, cwd=str(tmp_path),
                )
                pf = tmp_path / "mb" / "reapprobe" / ".supervise-1.pid"
                deadline = time.time() + 15
                while time.time() < deadline and not pf.exists():
                    time.sleep(0.1)
                assert pf.exists(), "supervise never wrote a pidfile"
                while time.time() < deadline and not pf.read_text().strip().isdigit():
                    time.sleep(0.1)
                daemon = int(pf.read_text().strip())
                Path(PID_OUT).write_text(str(daemon))

                # The inner watch, as a direct child of the daemon (issue
                # #2040): wait until it is ACTIVE, not a fixed 2 s, so the
                # reaper below is shown taking down a daemon mid-watch.
                def inner_watch():
                    try:
                        kids = Path(f"/proc/{{daemon}}/task/{{daemon}}/children").read_text().split()
                    except OSError:
                        return None
                    for kid in kids:
                        try:
                            argv = Path(f"/proc/{{kid}}/cmdline").read_bytes().split(b"\\0")
                        except OSError:
                            continue
                        if (len(argv) >= 5 and argv[1] == MAILBOX.encode()
                                and argv[2] == b"watch" and b"reapprobe" in argv):
                            return int(kid)
                    return None

                def between_polls(pid):
                    # BLOCKED, not merely exec'd: a completed empty poll and
                    # the watch now in its `sleep "$INTERVAL"`.
                    try:
                        kids = Path(f"/proc/{{pid}}/task/{{pid}}/children").read_text().split()
                    except OSError:
                        return False
                    for kid in kids:
                        try:
                            argv0 = Path(f"/proc/{{kid}}/cmdline").read_bytes().split(b"\\0")[0]
                        except OSError:
                            continue
                        if os.path.basename(argv0) == b"sleep":
                            return True
                    return False

                inner = None
                while time.time() < deadline:
                    inner = inner_watch()
                    if inner is not None and between_polls(inner):
                        break
                    time.sleep(0.05)
                assert inner is not None and between_polls(inner), (
                    "the daemon's inner watch never blocked between polls"
                )
                Path(INNER_OUT).write_text(str(inner))
                # The leak this suite actually suffers: the test ends without
                # ever reaching a kill call.
                assert False, "deliberate failure - this test never kills its daemon"
            """
        )

        result = pytester.runpytest_subprocess("-p", "no:cacheprovider", "-q")
        pid = int(pid_out.read_text().strip()) if pid_out.exists() else None
        inner = int(inner_out.read_text().strip()) if inner_out.exists() else None
        try:
            result.assert_outcomes(failed=1)
            # Failed for the INTENDED reason, past a BLOCKED inner watch -
            # not on a setup precondition before the daemon was mid-watch
            # (issue #2040).
            result.stdout.fnmatch_lines(["*deliberate failure - this test never kills its daemon*"])
            assert pid is not None, "the sub-run never recorded a daemon pid"
            assert inner is not None, "the sub-run never saw the daemon's inner watch block"
            assert not _pid_not_zombie(pid), (
                f"daemon {pid} survived a failing test's teardown - the autouse "
                "reaper in tests/conftest.py did not run, or did not finish"
            )
            assert _wait_for(lambda: not _pid_not_zombie(inner), timeout=5), (
                f"inner watch {inner} outlived its reaped daemon {pid}"
            )
        finally:
            # Never let THIS test become the leak it is about. Only the daemon
            # is signalled, through the identity-checked reaper. The inner
            # watch is deliberately NOT killed by pid: argv alone cannot tell
            # it from the same test running in another checkout, and if it
            # outlives its daemon it ends on its own at --timeout 30.
            if pid is not None:
                kill_supervise_daemon(pid)

    def test_a_recycled_pid_is_not_reaped_just_because_a_pidfile_names_it(
        self, tmp_path: Path
    ) -> None:
        """Negative membership: the reaper must be able to say NO.

        Pids are recycled - the space wraps every few hours on a busy host -
        so a pidfile written by a daemon that died an hour ago can name a
        completely unrelated LIVE process today. These pidfiles outlive their
        daemons by design (they are diagnostic, not the liveness test, see
        #814), so a reaper that signalled on the strength of the file alone
        would eventually SIGKILL a stranger. Reaping is the one thing here
        that is not undoable, so the guard that refuses gets its own case.

        The impostor is a plain `python -c sleep`, deliberately NOT this
        process: `reap_supervise_daemons` skips its own pid outright, so
        using ours would pass on the self-guard without ever reaching the
        identity check this test is about.
        """
        victim = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"]
        )
        try:
            pidfile = tmp_path / "mb" / WAVE / ".supervise-1.pid"
            pidfile.parent.mkdir(parents=True)
            pidfile.write_text(f"{victim.pid}\n")
            # Precondition: an impostor that is already dead would let a
            # reaper that kills indiscriminately pass this test anyway.
            assert victim.poll() is None, "the impostor died before the reap"
            assert _pid_alive(victim.pid)

            result = reap_supervise_daemons(tmp_path)

            assert result.leaked == [], (
                f"the reaper reported {result.leaked} as leaked daemons - it "
                "trusted the pidfile without asking whether that pid is ours"
            )
            assert victim.poll() is None, (
                f"the reaper killed pid {victim.pid}: an unrelated live process "
                "that merely inherited a pid named in a stale pidfile"
            )
        finally:
            victim.kill()
            victim.wait(timeout=10)

    def test_a_different_role_in_the_same_wave_is_not_mistaken_for_ours(
        self, tmp_path: Path
    ) -> None:
        """Token membership is not identity (counter-model review, #1116).

        Every supervise daemon carries `--interval 1`, so the bare token "1"
        appears in the argv of EVERY daemon regardless of its role. A reaper
        that asked `role in argv` therefore matched a role-2 daemon against a
        role-1 pidfile - and reaped a live sibling supervisor. The reviewer
        reproduced exactly this; the fix reads `--role` positionally, and this
        is the case that keeps it read that way.
        """
        self._launch(tmp_path, role="2")
        victim = _daemon_pid(tmp_path, WAVE, "2")
        try:
            # Precondition: the impostor must be alive, or a reaper that kills
            # indiscriminately would pass this test anyway.
            assert _pid_not_zombie(victim)
            # Remove the daemon's OWN pidfile first. Without this the reaper
            # finds `.supervise-2.pid` as well and reaps the daemon through
            # it - legitimately - so the test could not tell a correct match
            # from the role-1 mismatch it exists to forbid. (It failed exactly
            # that way on first run.) The pidfile is diagnostic only; #814
            # makes the flock the liveness test, and nothing reads this file
            # back. What remains is same mailbox root, same wave, DIFFERENT
            # role - which isolates the role comparison and nothing else.
            _supervise_pidfile(tmp_path, WAVE, "2").unlink()
            role_one = _supervise_pidfile(tmp_path, WAVE, "1")
            role_one.write_text(f"{victim}\n")

            result = reap_supervise_daemons(tmp_path)

            assert victim not in result.leaked, (
                f"the reaper claimed the role-2 daemon {victim} for a role-1 "
                "pidfile - it matched the token '1' from '--interval 1'"
            )
            assert _pid_not_zombie(victim), (
                f"the reaper killed role-2 daemon {victim}, a live sibling "
                "supervisor it does not own"
            )
        finally:
            kill_supervise_daemon(victim)

    def test_a_daemon_serving_another_mailbox_is_not_mistaken_for_ours(
        self, tmp_path: Path
    ) -> None:
        """Role and wave can legitimately coincide across two mailbox roots
        (counter-model review, #1116), so they do not identify a daemon on
        their own. The mailbox directory the process is ACTUALLY serving -
        read from its own environment, not from the name of the file that
        claims it - is what settles ownership.
        """
        theirs = tmp_path / "theirs"
        ours = tmp_path / "ours"
        theirs.mkdir()
        ours.mkdir()

        self._launch(theirs)
        victim = _daemon_pid(theirs, WAVE, "1")
        try:
            assert _pid_not_zombie(victim)
            # Same wave, same role, DIFFERENT mailbox root.
            impostor = _supervise_pidfile(ours, WAVE, "1")
            impostor.parent.mkdir(parents=True)
            impostor.write_text(f"{victim}\n")

            result = reap_supervise_daemons(ours)

            assert result.leaked == [], (
                f"the reaper claimed {result.leaked} from another mailbox "
                "root - matching role and wave is not ownership"
            )
            assert _pid_not_zombie(victim), (
                f"the reaper killed {victim}, a daemon serving {theirs / 'mb'}"
            )
        finally:
            kill_supervise_daemon(victim)

    def test_an_ordinary_watch_is_not_mistaken_for_a_daemon_by_its_wave_name(
        self, tmp_path: Path
    ) -> None:
        """The verb is read at its POSITION, not looked for in the argv
        (counter-model re-review, issue #1116).

        `valid_name` accepts `__supervise_daemon` as a wave name - letters and
        underscores only - so this is reachable, not hypothetical. An ordinary
        `watch --wave __supervise_daemon` contains the token the identity
        check was looking for, so a membership test accepted it as a daemon
        and a stale pidfile naming it would have SIGKILLed a live watcher: the
        very deafness `supervise` exists to prevent, caused by its own reaper.
        """
        env = os.environ.copy()
        env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp_path / "mb")
        watcher = subprocess.Popen(
            [
                "bash", str(MAILBOX), "watch", "--role", "1",
                "--wave", "__supervise_daemon", "--peek",
                "--timeout", "30", "--interval", "1",
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=env, cwd=str(tmp_path),
        )
        try:
            pidfile = _supervise_pidfile(tmp_path, "__supervise_daemon", "1")
            assert _wait_for(pidfile.parent.is_dir, timeout=10), (
                "the watch never created its wave directory"
            )
            # Precondition: an impostor that is already dead would let a
            # reaper that kills indiscriminately pass this test anyway.
            assert watcher.poll() is None and _pid_not_zombie(watcher.pid)
            pidfile.write_text(f"{watcher.pid}\n")

            result = reap_supervise_daemons(tmp_path)

            assert result.leaked == [], (
                f"the reaper claimed {result.leaked}: an ordinary `watch` "
                "matched only because its WAVE is named __supervise_daemon"
            )
            assert watcher.poll() is None, (
                f"the reaper killed watcher {watcher.pid} - a live listener, "
                "which is precisely what supervision exists to keep alive"
            )
        finally:
            watcher.kill()
            watcher.wait(timeout=10)


# --------------------------------------------------------------------------
# Wakeability (issue #1228)
#
# The harness re-invokes a session only when a process THAT SESSION OWNS exits
# (#868 measured it: 5/5 delivered from a chain reaching the session, 0/4 from
# one reparented to init). A `supervise` daemon is reparented by construction,
# so it polls, surfaces and keeps the heartbeat fresh while the session hears
# nothing - and the roster read `armed, 0s ago` over three deaf waves.
#
# Every test here pins lineage through FLOW_WAVE_SESSION_PIDS, naming THIS
# pytest process as "the session". Without the hook the answer would depend on
# whether the suite was launched from inside Claude Code - load-bearing on a
# developer box, inert in CI.
# --------------------------------------------------------------------------


def _ancestors(pid: int) -> list[int]:
    """``pid``'s parent chain from /proc - no `ps`, no PATH dependency."""
    chain: list[int] = []
    while pid > 1:
        try:
            status = Path(f"/proc/{pid}/status").read_text()
        except OSError:
            break
        ppid = next(
            (int(line.split()[1]) for line in status.splitlines() if line.startswith("PPid:")),
            0,
        )
        chain.append(ppid)
        pid = ppid
    return chain


def _wake_env(tmp: Path, session_pids: str | None) -> dict[str, str]:
    env = os.environ.copy()
    env["FLOW_WAVE_MAILBOX_DIR"] = str(tmp / "mb")
    env.pop("FLOW_WAVE_NOW", None)
    if session_pids is None:
        env.pop("FLOW_WAVE_SESSION_PIDS", None)
    else:
        env["FLOW_WAVE_SESSION_PIDS"] = session_pids
    return env


def _spawn_orphan_watch(
    env: dict[str, str], role: str, wave: str, cwd: Path, mode: str = "--peek"
) -> int:
    """A REAL watch whose ancestry no longer contains this pytest process.

    The intermediate `bash -c` backgrounds the watch and exits at once, so the
    kernel reparents it - exactly the shape of a `supervise` daemon's inner
    watch, and of a watch started with a trailing `&` in a tool call that has
    since returned. It is a real process, not a stubbed classification.
    """
    out = subprocess.run(
        [
            "bash", "-c",
            'bash "$0" watch --role "$1" --wave "$2" --timeout 60 --interval 1 "$3" '
            '</dev/null >/dev/null 2>&1 & echo $!',
            str(MAILBOX), role, wave, mode,
        ],
        capture_output=True, text=True, env=env, check=True, timeout=30, cwd=str(cwd),
    )
    pid = int(out.stdout.strip())
    wf = cwd / "mb" / wave / f".watch-{role}"
    assert _wait_for(wf.exists, timeout=15), "orphan watch never armed"
    # PRECONDITION (the negative fixture must BE negative): the watch is alive
    # and this pytest process is nowhere in its ancestry. If this host
    # reparents orphans to pytest itself, the case below would prove nothing.
    assert _pid_alive(pid), "orphan watch exited before the test could ask about it"
    assert os.getpid() not in _ancestors(pid), (
        f"pid {pid} still descends from pytest - the orphan fixture is not orphaned"
    )
    return pid


def _kill_quietly(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


@requires_bash
class TestWakeability:
    def test_negative_control_daemon_poller_is_no_wake_session_watch_is_armed(
        self, tmp_path: Path
    ) -> None:
        """The issue's committed negative control, as one sequence.

        Known-bad: a role polled ONLY by a process with no session in its
        ancestry must NOT read armed - the 2026-09-23 shape. Known-good: the
        same role with a session-parented watch added reads armed. A version
        that renders both as `armed` is the pre-#1228 instrument, and fails the
        first assertion.
        """
        wave = unique_wave()
        env = _wake_env(tmp_path, str(os.getpid()))
        orphan = _spawn_orphan_watch(env, "1", wave, tmp_path)
        session_watch = None
        try:
            st = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--status", "--role", "1", "--wave", wave],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert _detail(st, "FLOW_MAILBOX_WATCHER_COUNT") == "1"
            assert _detail(st, "FLOW_MAILBOX_WATCH_STATE") == "no-wake", st.stdout
            assert _detail(st, "FLOW_MAILBOX_SESSION_WATCHERS") == "0"
            assert f"{orphan}:" in _detail(st, "FLOW_MAILBOX_WATCHER_HOLDERS")
            assert ":orphan" in _detail(st, "FLOW_MAILBOX_WATCHER_HOLDERS")

            listed = subprocess.run(
                ["bash", str(MAILBOX), "list", "--wave", wave, "--json"],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            row = json.loads(listed.stdout.splitlines()[0])["watches"][0]
            assert row["state"] == "no-wake" and row["session_watchers"] == 0

            # The session arms its own watch. The orphan must NOT block it -
            # refusing the one process that can wake anyone is how the field
            # sessions stayed deaf after trying to re-arm.
            session_watch = subprocess.Popen(
                ["bash", str(MAILBOX), "watch", "--role", "1", "--wave", wave,
                 "--timeout", "6", "--interval", "1", "--peek"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                cwd=str(tmp_path),
            )

            def _armed() -> bool:
                p = subprocess.run(
                    ["bash", str(MAILBOX), "watch", "--status", "--role", "1", "--wave", wave],
                    capture_output=True, text=True, env=env, check=False, timeout=60,
                )
                return _detail(p, "FLOW_MAILBOX_WATCH_STATE") == "armed"

            assert _wait_for(_armed, timeout=15), "session watch never made the role armed"
            assert session_watch.poll() is None, "the session's watch was refused"
            _, err = session_watch.communicate(timeout=30)
            assert session_watch.returncode == 5, err  # timed out: it ran, it was not refused
            assert "arming anyway" in err and f"{orphan}:" in err
        finally:
            if session_watch and session_watch.poll() is None:
                session_watch.kill()
                session_watch.communicate(timeout=10)
            _kill_quietly(orphan)

    def test_a_session_parented_holder_still_refuses_and_is_named(
        self, tmp_path: Path
    ) -> None:
        """#792's single-owner rule survives #1228 where it matters: two
        watchers that can each wake the session compete for its mail."""
        wave = unique_wave()
        env = _wake_env(tmp_path, str(os.getpid()))
        holder = subprocess.Popen(
            ["bash", str(MAILBOX), "watch", "--role", "1", "--wave", wave,
             "--timeout", "30", "--interval", "1", "--peek"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, cwd=str(tmp_path),
        )
        try:
            assert _wait_for((tmp_path / "mb" / wave / ".watch-1").exists, timeout=15)
            second = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--role", "1", "--wave", wave,
                 "--timeout", "3", "--interval", "1", "--peek"],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert second.returncode == 4, second.stderr
            assert _verdict(second) == "duplicate"
            assert f"{holder.pid}:" in second.stderr and ":session" in second.stderr
        finally:
            holder.kill()
            holder.wait(timeout=10)

    def test_a_consuming_orphan_still_refuses_the_session_watch(
        self, tmp_path: Path
    ) -> None:
        """Counter-model review: an orphan that CONSUMES would acknowledge mail
        before the session's watch saw it - the session sleeps behind an
        `armed` roster. Only a peeking orphan may coexist; this one refuses,
        and names itself so it can be killed."""
        wave = unique_wave()
        env = _wake_env(tmp_path, str(os.getpid()))
        orphan = _spawn_orphan_watch(env, "1", wave, tmp_path, mode="--consume")
        try:
            second = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--role", "1", "--wave", wave,
                 "--timeout", "3", "--interval", "1", "--peek"],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert second.returncode == 4, second.stderr
            assert f"{orphan}:" in second.stderr and ":orphan:consume" in second.stderr
        finally:
            _kill_quietly(orphan)

    def test_an_option_value_cannot_disguise_a_consuming_orphan(
        self, tmp_path: Path
    ) -> None:
        """Counter-model review, pass 2: `--consume --role --peek` is a
        CONSUMING watch whose role is `--peek`. A token scan read it as peeking
        and let it coexist with - and steal mail from - the session's watch."""
        wave = unique_wave()
        env = _wake_env(tmp_path, str(os.getpid()))
        out = subprocess.run(
            [
                "bash", "-c",
                'bash "$0" watch --consume --role --peek --wave "$1" --timeout 60 '
                '--interval 1 </dev/null >/dev/null 2>&1 & echo $!',
                str(MAILBOX), wave,
            ],
            capture_output=True, text=True, env=env, check=True, timeout=30, cwd=str(tmp_path),
        )
        orphan = int(out.stdout.strip())
        try:
            assert _wait_for((tmp_path / "mb" / wave / ".watch---peek").exists, timeout=15)
            assert os.getpid() not in _ancestors(orphan)  # precondition: orphaned
            second = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--role=--peek", "--wave", wave,
                 "--timeout", "3", "--interval", "1", "--peek"],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert second.returncode == 4, second.stderr
            assert ":orphan:consume" in second.stderr
        finally:
            _kill_quietly(orphan)

    def test_numeric_looking_roles_stay_distinct(self, tmp_path: Path) -> None:
        """Counter-model review: awk compares `1` and `01` numerically, so a
        bare `$1 == r` filter counted role 01's watcher as role 1's. The
        `grep -cxF` it replaced compared strings; the filters must too."""
        wave = unique_wave()
        env = _wake_env(tmp_path, str(os.getpid()))
        holder = subprocess.Popen(
            ["bash", str(MAILBOX), "watch", "--role", "01", "--wave", wave,
             "--timeout", "30", "--interval", "1", "--peek"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, cwd=str(tmp_path),
        )
        try:
            assert _wait_for((tmp_path / "mb" / wave / ".watch-01").exists, timeout=15)
            other = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--status", "--role", "1", "--wave", wave],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert _detail(other, "FLOW_MAILBOX_WATCHER_COUNT") == "0", other.stdout
            own = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--status", "--role", "01", "--wave", wave],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert _detail(own, "FLOW_MAILBOX_WATCHER_COUNT") == "1", own.stdout
            arm = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--role", "1", "--wave", wave,
                 "--timeout", "2", "--interval", "1", "--peek"],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert arm.returncode == 5, arm.stderr  # timed out: not refused as a duplicate
        finally:
            holder.kill()
            holder.wait(timeout=10)

    def test_unreadable_lineage_never_reads_no_wake(self, tmp_path: Path) -> None:
        """No socket directory and no hook: parentage is UNKNOWN. That must
        never read a confident `no-wake` built on an instrument that could not
        look (#800) - and, since issue #1402, must not read a confident
        `armed` either. Before #1402 this fell through to the pre-#1228
        reading (`armed`), which claimed wakeability the instrument never
        established; it now reads its own state, `wake-unknown`, distinct
        from both. The duplicate-arm guard is unaffected (#792 item 4 fails
        open on unknown COUNT, a different axis from unknown SESSION
        lineage): a second arm attempt is still refused, because a live
        watcher genuinely exists here whatever its lineage."""
        wave = unique_wave()
        env = _wake_env(tmp_path, None)
        env["FLOW_WAVE_SOCK_DIR"] = str(tmp_path / "no-such-socket-dir")
        assert not (tmp_path / "no-such-socket-dir").exists()  # precondition
        orphan = _spawn_orphan_watch(env, "1", wave, tmp_path)
        try:
            st = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--status", "--role", "1", "--wave", wave],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert _detail(st, "FLOW_MAILBOX_WATCH_STATE") == "wake-unknown", st.stdout
            assert _detail(st, "FLOW_MAILBOX_SESSION_WATCHERS") == "unknown"
            # `confirmed` is reserved for route_state (issue #814) - an
            # ack actually recorded. The wake-unknown prose must not use it
            # to mean "lineage unproven", or TestSupervisorNeverAcknowledges'
            # invariant that `list` output never says `confirmed` without an
            # agent ack breaks on a wave whose daemon lineage is unreadable
            # (caught in CI on PR #1415's first real run against this fix,
            # not locally - this repo's container can read SOCK_DIR, CI's
            # cannot).
            assert "confirmed" not in st.stdout
            second = subprocess.run(
                ["bash", str(MAILBOX), "watch", "--role", "1", "--wave", wave,
                 "--timeout", "3", "--interval", "1", "--peek"],
                capture_output=True, text=True, env=env, check=False, timeout=60,
            )
            assert second.returncode == 4 and ":unknown" in second.stderr
        finally:
            _kill_quietly(orphan)

    def test_supervise_exits_owner_gone_when_its_arming_session_dies(
        self, tmp_path: Path
    ) -> None:
        """The field case: a daemon polling 18h after its session died, role
        never released. The stand-in session is a real process that launches
        `supervise` and then execs `sleep`, so its pid and start time survive
        the launch unchanged - exactly what the daemon records."""
        wave = unique_wave()
        env = _wake_env(tmp_path, None)
        session = subprocess.Popen(
            [
                "bash", "-c",
                'export FLOW_WAVE_SESSION_PIDS=$$; '
                'bash "$0" supervise --role 1 --wave "$1" --timeout 2 --interval 1 '
                '>/dev/null 2>&1; exec sleep 120',
                str(MAILBOX), wave,
            ],
            env=env, cwd=str(tmp_path),
        )
        daemon = None
        try:
            daemon = _daemon_pid(tmp_path, wave, "1")
            log = _supervise_log(tmp_path, wave, "1")
            assert _wait_for(lambda: f"owner={session.pid}:" in log.read_text(), timeout=10)
            # CONTROL: with its owner alive the daemon stays up across several
            # re-arm cycles, so the exit below is caused by the owner's death
            # and not by anything else that ends a daemon. Counted (issue
            # #2040), not a fixed 5 s: every cycle starts with the owner check,
            # and the owner is recorded in the start line before the first.
            assert _await_daemon_cycles(daemon, 2) == 2, log.read_text()
            assert _pid_alive(daemon), log.read_text()
            # Killed but deliberately NOT reaped until the daemon has exited:
            # an unreaped owner is a zombie whose /proc entry and start time
            # both survive, and it must still read as gone (counter-model
            # review). Reaping first would hide exactly that case.
            session.kill()
            assert _wait_for(
                lambda: "State:\tZ" in Path(f"/proc/{session.pid}/status").read_text(),
                timeout=10,
            ), "precondition: the stand-in session is not a zombie"
            assert _wait_for(
                lambda: "daemon exiting: owner-gone" in log.read_text(),
                timeout=OWNER_GONE_DETECTION_TIMEOUT["supervise"],
            ), f"daemon never detected its dead arming session:\n{log.read_text()}"
            assert _wait_for(lambda: not _pid_not_zombie(daemon), timeout=3), (
                f"daemon {daemon} did not exit promptly after owner-gone:\n{log.read_text()}"
            )
            assert "owner-gone" in log.read_text()
            session.wait(timeout=10)
        finally:
            if session.poll() is None:
                session.kill()
                session.wait(timeout=10)
            if daemon and _pid_not_zombie(daemon):
                kill_supervise_daemon(daemon)

    def test_supervise_with_no_session_in_its_ancestry_has_no_owner(
        self, tmp_path: Path
    ) -> None:
        """Standalone `supervise` (not launched from Claude Code) is unchanged:
        no owner is recorded, so nothing can end it on an owner check."""
        wave = unique_wave()
        env = _wake_env(tmp_path, "")  # hook set, naming no session at all
        p = subprocess.run(
            ["bash", str(MAILBOX), "supervise", "--role", "1", "--wave", wave,
             "--timeout", "2", "--interval", "1"],
            capture_output=True, text=True, env=env, check=False, timeout=30,
            cwd=str(tmp_path),
        )
        assert p.returncode == 0, p.stderr
        daemon = _daemon_pid(tmp_path, wave, "1")
        try:
            log = _supervise_log(tmp_path, wave, "1")
            assert _wait_for(lambda: "owner=none" in log.read_text(), timeout=10)
            assert "NEVER wake a session" in p.stderr
        finally:
            kill_supervise_daemon(daemon)


@requires_bash
class TestIssue1260MessagingNeitherLosesNorFabricatesState:
    """Issue #1260: what is sent arrives; inspecting a wave never changes it.

    Each RED case below was run against the pre-fix script (base bdd2d14) and
    failed there; the controls pass on both.
    """

    def test_body_dash_reads_stdin(self, tmp_path: Path) -> None:
        """RED pre-fix: stored a literal `-` and reported `sent`."""
        wave = unique_wave()
        p = _run(tmp_path, "send", "--wave", wave, "--to", "worker-A", "--body", "-",
                 stdin="the real assignment\n")
        assert _verdict(p) == "sent", p.stderr
        r = _run(tmp_path, "read", "--wave", wave, "--role", "worker-A", "--peek")
        assert "the real assignment" in r.stdout, r.stdout

    def test_body_dash_with_empty_stdin_is_refused(self, tmp_path: Path) -> None:
        wave = unique_wave()
        p = _run(tmp_path, "send", "--wave", wave, "--to", "worker-A", "--body=-", stdin="")
        assert p.returncode == 2, p.stdout
        assert _verdict(p) != "sent"
        assert not (tmp_path / "mb" / wave / "outbox-worker-A.md").exists()

    def test_a_literal_body_still_sends(self, tmp_path: Path) -> None:
        """Control: an ordinary --body is untouched by the stdin marker."""
        wave = unique_wave()
        p = _run(tmp_path, "send", "--wave", wave, "--to", "worker-A", "--body", "-x-")
        assert _verdict(p) == "sent", p.stderr
        r = _run(tmp_path, "read", "--wave", wave, "--role", "worker-A", "--peek")
        assert "-x-" in r.stdout

    def test_list_on_a_deleted_wave_reports_absent_and_leaves_it_deleted(
        self, tmp_path: Path
    ) -> None:
        """RED pre-fix: `list` recreated the directory and reported `listed`."""
        wave = unique_wave()
        _run(tmp_path, "send", "--wave", wave, "--to", "worker-A", "--body", "hi")
        wave_dir = tmp_path / "mb" / wave
        shutil.rmtree(wave_dir)
        p = _run(tmp_path, "list", "--wave", wave)
        assert _verdict(p) == "absent", p.stdout
        assert p.returncode == 0
        assert not wave_dir.exists(), "list recreated the wave it inspected"
        j = _run(tmp_path, "list", "--wave", wave, "--json")
        assert json.loads(j.stdout.splitlines()[0])["dir_state"] == "absent"
        assert not wave_dir.exists()

    def test_read_ack_and_status_never_create_the_wave(self, tmp_path: Path) -> None:
        wave = unique_wave()
        wave_dir = tmp_path / "mb" / wave
        _run(tmp_path, "read", "--wave", wave, "--role", "worker-A", "--peek")
        _run(tmp_path, "watch", "--status", "--wave", wave, "--role", "worker-A")
        a = _run(tmp_path, "ack", "--wave", wave, "--role", "worker-A", "--all-unacked")
        assert _verdict(a) == "empty", a.stdout
        assert not wave_dir.exists()

    def test_list_on_a_present_wave_reports_present(self, tmp_path: Path) -> None:
        """A wave that exists still lists `listed`, now with dir_state=present
        (the field is new, so this fails pre-fix on the key alone)."""
        wave = unique_wave()
        _run(tmp_path, "send", "--wave", wave, "--to", "worker-A", "--body", "hi")
        j = _run(tmp_path, "list", "--wave", wave, "--json")
        assert _verdict(j) == "listed"
        assert json.loads(j.stdout.splitlines()[0])["dir_state"] == "present"

    def test_supervise_exits_wave_gone_and_does_not_recreate_the_wave(
        self, tmp_path: Path
    ) -> None:
        """RED pre-fix: the daemon's re-arm ran mkdir -p and polled on forever."""
        wave = unique_wave()
        env = _wake_env(tmp_path, "")
        p = subprocess.run(
            ["bash", str(MAILBOX), "supervise", "--role", "r1", "--wave", wave,
             "--timeout", "1", "--interval", "1"],
            capture_output=True, text=True, env=env, check=False, timeout=30,
            cwd=str(tmp_path),
        )
        assert p.returncode == 0, p.stderr
        daemon = _daemon_pid(tmp_path, wave, "r1")
        try:
            # Hold the log open: it is unlinked with the directory.
            with _supervise_log(tmp_path, wave, "r1").open() as log:
                assert _wait_for(lambda: _pid_not_zombie(daemon), timeout=5)
                shutil.rmtree(tmp_path / "mb" / wave)
                assert _wait_for(lambda: not _pid_not_zombie(daemon), timeout=20), (
                    "daemon kept supervising a deleted wave"
                )
                assert "wave-gone" in log.read()
            assert not (tmp_path / "mb" / wave).exists(), "the daemon recreated the wave"
        finally:
            if _pid_not_zombie(daemon):
                kill_supervise_daemon(daemon)

    def test_supervise_honours_sigterm_without_waiting_out_its_watch(
        self, tmp_path: Path
    ) -> None:
        """RED pre-fix: TERM was deferred until the 30s inner watch returned."""
        wave = unique_wave()
        env = _wake_env(tmp_path, "")
        p = subprocess.run(
            ["bash", str(MAILBOX), "supervise", "--role", "r1", "--wave", wave,
             "--timeout", "30", "--interval", "1"],
            capture_output=True, text=True, env=env, check=False, timeout=30,
            cwd=str(tmp_path),
        )
        assert p.returncode == 0, p.stderr
        daemon = _daemon_pid(tmp_path, wave, "r1")
        try:
            assert _wait_for(
                lambda: (tmp_path / "mb" / wave / ".watch-r1").exists(), timeout=10
            ), "the inner watch never armed"
            inner = _children_of(daemon)
            os.kill(daemon, signal.SIGTERM)
            assert _wait_for(lambda: not _pid_not_zombie(daemon), timeout=5), (
                "daemon did not exit promptly on SIGTERM"
            )
            assert all(_wait_for(lambda c=c: not _pid_not_zombie(c), timeout=5) for c in inner), (
                f"inner watch {inner} outlived the daemon"
            )
            assert "exiting on signal" in _supervise_log(tmp_path, wave, "r1").read_text()
        finally:
            if _pid_not_zombie(daemon):
                kill_supervise_daemon(daemon)

    def test_a_watch_exits_owner_gone_when_its_arming_session_dies(
        self, tmp_path: Path
    ) -> None:
        """RED pre-fix: the watch lasted out its whole --timeout, orphaned."""
        wave = unique_wave()
        env = _wake_env(tmp_path, None)
        pidfile = tmp_path / "watch.pid"
        log = tmp_path / "watch.log"
        session = subprocess.Popen(
            [
                "bash", "-c",
                'export FLOW_WAVE_SESSION_PIDS=$$; '
                'bash "$0" watch --role r1 --wave "$1" --timeout 60 --interval 1 --consume '
                '</dev/null >"$3" 2>&1 & echo $! > "$2"; exec sleep 120',
                str(MAILBOX), wave, str(pidfile), str(log),
            ],
            env=env, cwd=str(tmp_path),
        )
        watch = None
        try:
            assert _wait_for(lambda: pidfile.exists() and pidfile.read_text().strip(), timeout=10)
            watch = int(pidfile.read_text().strip())
            # CONTROL: with its session alive the watch keeps polling. Counted
            # (issue #2040), not a fixed 3 s: each new heartbeat follows an
            # owner-gone check that let the watch carry on.
            # Baseline taken only after a completed empty poll, so the arming
            # stamp is already written and is never counted as a later poll.
            assert _wait_for(
                lambda: not _pid_not_zombie(watch) or _watch_between_polls(watch), timeout=15
            ) and _pid_not_zombie(watch), "watch never finished its first poll"
            wf = _watch_file(tmp_path, wave, "r1")
            assert _await_heartbeat_stamps(wf, watch, 2, baseline=wf.read_text().strip()) == 2, (
                f"watch stopped polling while its session was alive:\n{log.read_text()}"
            )
            assert _pid_not_zombie(watch), "watch exited while its session was alive"
            session.kill()
            session.wait(timeout=10)
            assert _wait_for(
                lambda: "exiting - its arming session" in log.read_text(),
                timeout=OWNER_GONE_DETECTION_TIMEOUT["watch"],
            ), f"watch never detected its dead arming session:\n{log.read_text()}"
            assert _wait_for(lambda: not _pid_not_zombie(watch), timeout=3), (
                "watch did not exit promptly after owner-gone"
            )
        finally:
            if session.poll() is None:
                session.kill()
                session.wait(timeout=10)
            if watch and _pid_not_zombie(watch):
                _kill_quietly(watch)

    @pytest.mark.skipif(os.geteuid() == 0, reason="root traverses a mode-000 directory")
    def test_an_uninspectable_wave_is_unknown_not_absent(self, tmp_path: Path) -> None:
        """Counter-model review (#1260): `[ ! -d ]` is also true behind a parent
        that denies traversal, so an existing wave listed as `absent`."""
        wave = unique_wave()
        _run(tmp_path, "send", "--wave", wave, "--to", "worker-A", "--body", "hi")
        root = tmp_path / "mb"
        assert (root / wave).is_dir()  # precondition: the wave EXISTS
        root.chmod(0)
        try:
            p = _run(tmp_path, "list", "--wave", wave)
        finally:
            root.chmod(0o700)
        assert _verdict(p) == "error", p.stdout
        assert p.returncode == 3
        assert "UNKNOWN" in p.stderr

    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 directory")
    def test_an_unenumerable_wave_dir_is_unknown_not_empty(self, tmp_path: Path) -> None:
        """Counter-model re-review (#1260): the wave dir ITSELF at mode 000
        passes stat, and `find` failed into an empty `listed`."""
        wave = unique_wave()
        _run(tmp_path, "send", "--wave", wave, "--to", "worker-A", "--body", "hi")
        wave_dir = tmp_path / "mb" / wave
        assert (wave_dir / "outbox-worker-A.md").is_file()  # precondition: NOT empty
        wave_dir.chmod(0)
        try:
            p = _run(tmp_path, "list", "--wave", wave)
        finally:
            wave_dir.chmod(0o700)
        assert _verdict(p) == "error", p.stdout

    @pytest.mark.skipif(os.geteuid() == 0, reason="root traverses a mode-000 directory")
    def test_a_path_containing_the_enoent_phrase_is_not_read_as_absent(
        self, tmp_path: Path
    ) -> None:
        """Counter-model re-review (#1260): the classifier matched the phrase
        anywhere in stat's diagnostic, including the quoted path."""
        wave = unique_wave()
        root = tmp_path / "No such file or directory"
        env = {"FLOW_WAVE_MAILBOX_DIR": str(root)}
        _run(tmp_path, "send", "--wave", wave, "--to", "worker-A", "--body", "hi", env_extra=env)
        assert (root / wave).is_dir()  # precondition: the wave EXISTS
        root.chmod(0)
        try:
            p = _run(tmp_path, "list", "--wave", wave, env_extra=env)
        finally:
            root.chmod(0o700)
        assert _verdict(p) == "error", p.stdout


# ---------------------------------------------------------------------------
# Issue #2072: Codex workers are woken by their SENDER (`codex queue`), never by
# their own shell watch. Measured on codex-cli 0.177.4 (see
# docs/measurements/flow-wave/issue-2072-codex-wake.md): an idle Codex session
# takes no turn when a background watch it started exits, while `codex queue
# --thread <id>` starts one in 1-11 s.
# ---------------------------------------------------------------------------

CODEX_THREAD = "00000000-2072-7000-8000-00000000c0de"  # synthetic, never a real thread

# send/watch take flock; the sender wake reads the registry, which needs jq.
requires_codex_wake_tools = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("flock") is None
    or shutil.which("jq") is None,
    reason="requires bash, flock and jq on PATH",
)


def _codex_stub(tmp: Path, rc: int = 0) -> Path:
    """A `codex` stand-in that records its argv and exits with ``rc``."""
    bindir = tmp / "bin"
    bindir.mkdir(exist_ok=True)
    stub = bindir / "codex"
    log = tmp / "codex-argv"
    stub.write_text(
        "#!/bin/bash\n"
        f"printf '%s\\n' \"$@\" >> {log}\n"
        "echo '--' >> " + str(log) + "\n"
        f"[ {rc} -eq 0 ] || echo 'stub refusal: no rollout found' >&2\n"
        f"exit {rc}\n"
    )
    stub.chmod(0o755)
    return stub


def _codex_env(tmp: Path, **extra: str) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("FLOW_WAVE_MAILBOX_DIR", None)
    env.pop("CODEX_THREAD_ID", None)
    env.update(
        {
            "FLOW_WAVE_REGISTRY_DIR": str(tmp / "reg"),
            "FLOW_WAVE_SOCK_DIR": str(tmp / "socks"),
            "FLOW_WAVE_HOST": "testhost",
            "CLAUDE_PID": "4242",
            "FLOW_WAVE_LIVE_PIDS": "4242",
            "FLOW_WAVE_PID_STARTTIMES": "4242=witness-4242",
        }
    )
    env.update(extra)
    return env


def _sh(script: Path, env: dict[str, str], *args: str):
    return subprocess.run(
        ["bash", str(script), *args],
        capture_output=True, text=True, env=env, check=False, timeout=60,
    )


def _register(tmp: Path, role: str, wave: str, codex_thread: str | None) -> None:
    extra = {"CODEX_THREAD_ID": codex_thread} if codex_thread else {}
    p = _sh(REGISTRY, _codex_env(tmp, **extra), "register", role, "--wave", wave,
            "--cwd", str(tmp))
    assert re.search(r"^FLOW_WAVE: (registered|updated)$", p.stdout, re.M), p.stdout + p.stderr


@requires_codex_wake_tools
class TestCodexSenderWake:
    def test_send_to_a_codex_role_queues_a_wake_on_its_thread(self, tmp_path: Path) -> None:
        wave = unique_wave()
        stub = _codex_stub(tmp_path)
        _register(tmp_path, "cx", wave, CODEX_THREAD)
        p = _sh(MAILBOX, _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(stub)),
                "send", "--to", "cx", "--wave", wave, "--body", "assignment")
        assert p.returncode == 0, p.stderr
        assert _verdict(p) == "sent"
        assert _detail(p, "FLOW_MAILBOX_NOTIFY") == "queued"
        assert _detail(p, "FLOW_MAILBOX_NOTIFY_THREAD") == CODEX_THREAD
        argv = (tmp_path / "codex-argv").read_text().splitlines()
        assert argv[:3] == ["queue", "--thread", CODEX_THREAD]
        msg = argv[argv.index("--message") + 1]
        assert f"role 'cx' in wave '{wave}'" in msg
        # The hint carries an absolute path: a Codex worker may not have the
        # helper on PATH (measured: the e2e worker ran the hinted path as-is).
        assert f"{MAILBOX.resolve()} read --role cx --wave {wave}" in msg
        assert "Queued is not read" in p.stderr

    def test_send_to_a_non_codex_role_never_runs_codex(self, tmp_path: Path) -> None:
        """Negative control: the queue must fire only for a Codex role."""
        wave = unique_wave()
        stub = _codex_stub(tmp_path)
        _register(tmp_path, "cl", wave, None)
        p = _sh(MAILBOX, _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(stub)),
                "send", "--to", "cl", "--wave", wave, "--body", "assignment")
        assert _verdict(p) == "sent"
        assert _detail(p, "FLOW_MAILBOX_NOTIFY") == "none"
        assert not (tmp_path / "codex-argv").exists()

    def test_a_refused_queue_is_an_error_not_a_wake(self, tmp_path: Path) -> None:
        """Red case: codex refusing the queue must never read as queued."""
        wave = unique_wave()
        stub = _codex_stub(tmp_path, rc=1)
        _register(tmp_path, "cx", wave, CODEX_THREAD)
        p = _sh(MAILBOX, _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(stub)),
                "send", "--to", "cx", "--wave", wave, "--body", "assignment")
        # Stored, so exit 0 and `sent` (a non-zero exit invites a duplicate
        # re-send) - but the notify line and stderr say it was NOT woken.
        assert p.returncode == 0
        assert _verdict(p) == "sent"
        assert _detail(p, "FLOW_MAILBOX_NOTIFY") == "failed"
        assert "ERROR" in p.stderr and "UNCONFIRMED" in p.stderr
        assert "stub refusal" in p.stderr
        box = tmp_path / "reg" / wave / "outbox-cx.md"
        assert "assignment" in box.read_text()

    def test_no_codex_cli_reports_unavailable(self, tmp_path: Path) -> None:
        wave = unique_wave()
        assert not (tmp_path / "nope").exists()  # precondition: no codex CLI there
        _register(tmp_path, "cx", wave, CODEX_THREAD)
        p = _sh(MAILBOX, _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(tmp_path / "nope")),
                "send", "--to", "cx", "--wave", wave, "--body", "assignment")
        assert _detail(p, "FLOW_MAILBOX_NOTIFY") == "unavailable"
        assert "NOTHING will wake it" in p.stderr


@requires_codex_wake_tools
class TestCodexWatchRefusal:
    def test_consume_watch_inside_codex_is_refused_and_consumes_nothing(
        self, tmp_path: Path
    ) -> None:
        wave = unique_wave()
        _run(tmp_path, "send", "--wave", wave, "--to", "w", "--body", "mail")
        before = _run(tmp_path, "list", "--wave", wave)
        # precondition: one unread message is waiting, so a consuming watch WOULD fire
        assert re.search(r"outbox-w\.md\s+1\s+0\s+1\s", before.stdout), before.stdout
        p = _run(tmp_path, "watch", "--role", "w", "--wave", wave, "--consume",
                 "--timeout", "3", "--interval", "1",
                 env_extra={"CODEX_THREAD_ID": CODEX_THREAD})
        assert p.returncode == 11, p.stderr
        assert _verdict(p) == "refused"
        assert "#2072" in p.stderr
        lst = _run(tmp_path, "list", "--wave", wave)
        assert re.search(r"outbox-w\.md\s+1\s+0\s+1\s", lst.stdout), lst.stdout

    def test_the_same_watch_outside_codex_consumes(self, tmp_path: Path) -> None:
        """Negative control for the refusal: without CODEX_THREAD_ID the identical
        call fires on the waiting mail and marks it read."""
        wave = unique_wave()
        _run(tmp_path, "send", "--wave", wave, "--to", "w", "--body", "mail")
        p = _run(tmp_path, "watch", "--role", "w", "--wave", wave, "--consume",
                 "--timeout", "3", "--interval", "1")
        assert p.returncode == 0, p.stderr
        assert _verdict(p) == "mail"
        lst = _run(tmp_path, "list", "--wave", wave)
        assert re.search(r"outbox-w\.md\s+1\s+\d+\s+0\s", lst.stdout), lst.stdout

    def test_peek_watch_inside_codex_runs_with_a_note(self, tmp_path: Path) -> None:
        wave = unique_wave()
        _run(tmp_path, "send", "--wave", wave, "--to", "w", "--body", "mail")
        p = _run(tmp_path, "watch", "--role", "w", "--wave", wave, "--peek",
                 "--timeout", "3", "--interval", "1",
                 env_extra={"CODEX_THREAD_ID": CODEX_THREAD})
        assert _verdict(p) == "mail", p.stdout + p.stderr
        assert "will NOT wake" in p.stderr

    def test_allow_override_restores_the_consume_watch(self, tmp_path: Path) -> None:
        wave = unique_wave()
        _run(tmp_path, "send", "--wave", wave, "--to", "w", "--body", "mail")
        p = _run(tmp_path, "watch", "--role", "w", "--wave", wave, "--consume",
                 "--timeout", "3", "--interval", "1",
                 env_extra={"CODEX_THREAD_ID": CODEX_THREAD,
                            "FLOW_WAVE_WATCH_ALLOW_CODEX": "1"})
        assert _verdict(p) == "mail", p.stdout + p.stderr


@requires_codex_wake_tools
def test_a_hung_queue_is_cut_off_and_reported_failed(tmp_path: Path) -> None:
    """The sender must not hang on a codex that never answers (#2072)."""
    wave = unique_wave()
    _register(tmp_path, "cx", wave, CODEX_THREAD)
    hang = tmp_path / "bin" / "codex"
    hang.parent.mkdir(exist_ok=True)
    hang.write_text("#!/bin/bash\nexec sleep 30\n")
    hang.chmod(0o755)
    t0 = time.time()
    p = _sh(MAILBOX, _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(hang),
                                FLOW_WAVE_CODEX_QUEUE_TIMEOUT="1"),
            "send", "--to", "cx", "--wave", wave, "--body", "assignment")
    assert time.time() - t0 < 15
    assert _detail(p, "FLOW_MAILBOX_NOTIFY") == "failed"
    assert "exited 124" in p.stderr


def _hint_read_command(tmp: Path) -> str:
    argv = (tmp / "codex-argv").read_text().splitlines()
    msg = argv[argv.index("--message") + 1]
    return msg.split("Read it now: ", 1)[1]


@requires_codex_wake_tools
def test_the_orchestrators_hinted_read_command_works_when_executed(tmp_path: Path) -> None:
    """Counter-model review (#2072): the hint for the orchestrator's per-writer
    inbox must carry --from, or the woken session's read is refused."""
    wave = unique_wave()
    stub = _codex_stub(tmp_path)
    _register(tmp_path, "orchestrator", wave, CODEX_THREAD)
    p = _sh(MAILBOX, _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(stub)),
            "send", "--to", "orchestrator", "--from", "w1", "--wave", wave,
            "--body", "PLAN-FOR-GATE")
    assert _detail(p, "FLOW_MAILBOX_NOTIFY") == "queued", p.stderr
    cmd = _hint_read_command(tmp_path)
    assert "--from w1" in cmd
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True,
                       env=_codex_env(tmp_path), check=False, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "PLAN-FOR-GATE" in r.stdout


@requires_codex_wake_tools
def test_the_hinted_path_survives_a_directory_with_spaces(tmp_path: Path) -> None:
    root = tmp_path / "CPP checkout" / "scripts"
    root.mkdir(parents=True)
    for src in (MAILBOX, REGISTRY):
        dst = root / src.name
        dst.write_bytes(src.read_bytes())
        dst.chmod(0o755)
    assert " " in str(root)  # precondition: the path really needs quoting
    wave = unique_wave()
    stub = _codex_stub(tmp_path)
    env = _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(stub))
    reg = _sh(root / REGISTRY.name, {**env, "CODEX_THREAD_ID": CODEX_THREAD},
              "register", "cx", "--wave", wave, "--cwd", str(tmp_path))
    assert "FLOW_WAVE: registered" in reg.stdout, reg.stderr
    _sh(root / MAILBOX.name, env, "send", "--to", "cx", "--wave", wave, "--body", "SPACED")
    r = subprocess.run(["bash", "-c", _hint_read_command(tmp_path)], capture_output=True,
                       text=True, env=env, check=False, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "SPACED" in r.stdout


@requires_codex_wake_tools
def test_a_term_ignoring_queue_is_killed_after_the_grace(tmp_path: Path) -> None:
    """Counter-model review (#2072): TERM alone did not bound `send`."""
    wave = unique_wave()
    _register(tmp_path, "cx", wave, CODEX_THREAD)
    stub = tmp_path / "bin" / "codex"
    stub.parent.mkdir(exist_ok=True)
    stub.write_text("#!/bin/bash\ntrap '' TERM\nwhile :; do sleep 0.1; done\n")
    stub.chmod(0o755)
    t0 = time.time()
    p = _sh(MAILBOX, _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(stub),
                                FLOW_WAVE_CODEX_QUEUE_TIMEOUT="1"),
            "send", "--to", "cx", "--wave", wave, "--body", "assignment")
    assert time.time() - t0 < 15
    assert _detail(p, "FLOW_MAILBOX_NOTIFY") == "failed"
    assert "exited 124" in p.stderr


@requires_codex_wake_tools
def test_an_unreadable_registry_reports_unknown_not_none(tmp_path: Path) -> None:
    """Counter-model review (#2072): "could not check" is not "not Codex"."""
    wave = unique_wave()
    stub = _codex_stub(tmp_path)
    (tmp_path / "reg").mkdir()
    (tmp_path / "reg" / "registry.json").write_text("{ not json")
    p = _sh(MAILBOX, _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(stub)),
            "send", "--to", "cx", "--wave", wave, "--body", "assignment")
    assert _verdict(p) == "sent"
    assert _detail(p, "FLOW_MAILBOX_NOTIFY") == "unknown"
    assert "could not ask the registry" in p.stderr
    assert not (tmp_path / "codex-argv").exists()


@requires_codex_wake_tools
def test_a_released_codex_role_is_never_queued_until_it_re_registers(tmp_path: Path) -> None:
    """Counter-model review pass 2 (#2072): a released registration keeps its
    thread, and a queue to an abandoned thread runs a hidden, tool-capable turn
    there - measured after /clear. Never queue a role that is not live."""
    wave = unique_wave()
    stub = _codex_stub(tmp_path)
    env = _codex_env(tmp_path, FLOW_WAVE_CODEX_BIN=str(stub))
    _register(tmp_path, "cx", wave, CODEX_THREAD)
    rel = _sh(REGISTRY, env, "release", "cx", "--wave", wave)
    assert "released" in rel.stdout, rel.stdout + rel.stderr
    g = _sh(REGISTRY, env, "get", "cx", "--wave", wave)
    # precondition: the released entry still carries the old thread
    assert f"FLOW_WAVE_CODEX_THREAD={CODEX_THREAD}" in g.stdout, g.stdout
    p = _sh(MAILBOX, env, "send", "--to", "cx", "--wave", wave, "--body", "first")
    assert _verdict(p) == "sent"
    assert _detail(p, "FLOW_MAILBOX_NOTIFY") == "not-live"
    assert not (tmp_path / "codex-argv").exists(), "a released thread was queued"
    _register(tmp_path, "cx", wave, CODEX_THREAD)
    p2 = _sh(MAILBOX, env, "send", "--to", "cx", "--wave", wave, "--body", "second")
    assert _detail(p2, "FLOW_MAILBOX_NOTIFY") == "queued", p2.stderr
