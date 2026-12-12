"""Default-refusing authority gate for a native AGY probe (#1889 B2b-2a).

A native probe launches the real ``agy`` binary, which touches the owner's
sign-in. ADR 0014 and the #1889 plan require that every such launch, in either
authentication lane, first refuses unless a structured recorded owner ruling
authorizes that exact run. This module is that check and nothing else:

- It reads no credential store, HOME path or AGY configuration. Its only input
  is the ruling record the caller names plus the expected run binding.
- A record is a recorded authority *reference*, not cryptographic proof of who
  ruled. It binds the reviewed code head, issue, run, lane, operations and a
  bounded validity window so a stale or borrowed record cannot be replayed.
- Every native step runs through :func:`invoke`, which re-validates first.
  Any refusal or unknown returns before the callback is touched.

Stdlib only, so plain ``python3`` can run it without the project environment.
"""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

SCHEMA = 1
ISSUE = 1889
MAX_RECORD_BYTES = 64 * 1024
MAX_WINDOW = timedelta(days=7)

LANES = frozenset({"ambient-session", "dedicated-file-token"})
# Every native step a probe could take. "setup" is the dedicated file-token
# lane's login/setup path; it is gated exactly like the others.
OPERATIONS = frozenset({"version", "help", "login", "setup", "skill-run"})

REQUIRED = ("schema", "authority", "reference", "issue", "run", "reviewed_head",
            "lane", "operations", "valid_from", "valid_until")

_HEAD = re.compile(r"[0-9a-f]{40}")
_REFERENCE = re.compile(
    r"https://github\.com/cooneycw/claude-power-pack/issues/(\d+)#issuecomment-\d+")
AUTHORITY = "owner"
# Lanes in which each operation may run. "setup" is the dedicated file-token
# lane's own path; an ambient-session ruling can never reach it.
OPERATION_LANES = {name: LANES for name in OPERATIONS} | {"setup": frozenset({"dedicated-file-token"})}


class Verdict(StrEnum):
    AUTHORIZED = "authorized"
    REFUSED = "refused"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reason: str
    reference: str = ""

    @property
    def authorized(self) -> bool:
        return self.verdict is Verdict.AUTHORIZED

    @property
    def exit_code(self) -> int:
        return {Verdict.AUTHORIZED: 0, Verdict.REFUSED: 1, Verdict.UNKNOWN: 4}[self.verdict]


@dataclass(frozen=True)
class Binding:
    """What this run is: the values a record must match exactly."""

    head: str
    lane: str
    operation: str
    run: str
    now: datetime
    issue: int = ISSUE


def _refuse(reason: str) -> Decision:
    return Decision(Verdict.REFUSED, reason)


def _instant(value: Any, name: str) -> datetime | str:
    if not isinstance(value, str):
        return f"{name} is not an ISO 8601 string"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return f"{name} is not an ISO 8601 timestamp"
    if parsed.tzinfo is None:
        return f"{name} has no timezone"
    return parsed


def read_record(path: Path | None) -> dict[str, Any] | Decision:
    """Load one ruling record; absence refuses, unreadable is unknown.

    The file is opened once, without following a symlink and without blocking
    on a FIFO; its type is checked on that descriptor and at most
    ``MAX_RECORD_BYTES + 1`` bytes are read, so the checked file is the read one.
    """
    if path is None:
        return _refuse("no recorded ruling supplied")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return _refuse("no recorded ruling at the given path")
    except OSError as error:
        if os.path.islink(path):
            return _refuse("ruling record is a symlink")
        return Decision(Verdict.UNKNOWN, f"ruling record unreadable ({type(error).__name__})")
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return _refuse("ruling record is not a regular file")
        chunks: list[bytes] = []
        remaining = MAX_RECORD_BYTES + 1
        while remaining > 0:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
    except OSError as error:
        return Decision(Verdict.UNKNOWN, f"ruling record unreadable ({type(error).__name__})")
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if len(data) > MAX_RECORD_BYTES:
        return _refuse("ruling record exceeds 64 KiB")
    try:
        record = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _refuse("ruling record is not valid JSON")
    if not isinstance(record, dict):
        return _refuse("ruling record is not a JSON object")
    return record


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate(record: Mapping[str, Any], binding: Binding) -> Decision:
    """Check one parsed record against the run; any doubt refuses.

    Reasons are fixed text: nothing from the record is echoed, so a record
    cannot forge a second verdict line.
    """
    missing = [key for key in REQUIRED if key not in record]
    if missing:
        return _refuse("incomplete record: missing " + ", ".join(missing))
    if not _is_int(record["schema"]) or record["schema"] != SCHEMA:
        return _refuse("unsupported schema")
    if record["authority"] != AUTHORITY:
        return _refuse("authority is not the owner")
    reference = record["reference"]
    match = _REFERENCE.fullmatch(reference) if isinstance(reference, str) else None
    if match is None:
        return _refuse("reference is not a claude-power-pack issue comment URL")
    if int(match.group(1)) != binding.issue:
        return _refuse("reference is a comment on a different issue")
    if not _is_int(record["issue"]) or record["issue"] != binding.issue:
        return _refuse("record is for a different issue")
    run = record["run"]
    if not isinstance(run, str) or not run.strip():
        return _refuse("run is empty")
    if run != binding.run:
        return _refuse("record is for a different run")
    head = record["reviewed_head"]
    if not isinstance(head, str) or not _HEAD.fullmatch(head):
        return _refuse("reviewed_head is not a full 40-hex commit")
    if not _HEAD.fullmatch(binding.head):
        return Decision(Verdict.UNKNOWN, "executing code head is not a full commit")
    if head != binding.head:
        return _refuse("record reviewed a different code head")
    lane = record["lane"]
    if not isinstance(lane, str) or lane not in LANES:
        return _refuse("record names an unknown lane")
    if binding.lane not in LANES:
        return _refuse("requested lane is unknown")
    if lane != binding.lane:
        return _refuse("record authorizes a different lane")
    operations = record["operations"]
    if (not isinstance(operations, list) or not operations
            or not all(isinstance(item, str) for item in operations)):
        return _refuse("operations is not a non-empty list of names")
    if set(operations) - OPERATIONS:
        return _refuse("record names an unknown operation")
    if binding.operation not in OPERATIONS:
        return _refuse("requested operation is unknown")
    if binding.lane not in OPERATION_LANES[binding.operation]:
        return _refuse("operation is not available in this lane")
    if binding.operation not in operations:
        return _refuse("operation is not authorized")
    start = _instant(record["valid_from"], "valid_from")
    end = _instant(record["valid_until"], "valid_until")
    for value in (start, end):
        if isinstance(value, str):
            return _refuse(value)
    assert isinstance(start, datetime) and isinstance(end, datetime)
    if end <= start:
        return _refuse("validity window is empty")
    if end - start > MAX_WINDOW:
        return _refuse("validity window exceeds 7 days")
    if binding.now.tzinfo is None:
        return Decision(Verdict.UNKNOWN, "current time has no timezone")
    if binding.now < start:
        return _refuse("record is not yet valid")
    if binding.now >= end:
        return _refuse("record is stale (validity window has ended)")
    return Decision(Verdict.AUTHORIZED, "authorized by owner", reference)


def decide(path: Path | None, binding: Binding) -> Decision:
    loaded = read_record(path)
    if isinstance(loaded, Decision):
        return loaded
    return validate(loaded, binding)


def invoke(path: Path | None, binding: Binding,
           callbacks: Mapping[str, Callable[[], Any]],
           clock: Callable[[], datetime] | None = None) -> tuple[Decision, Any]:
    """Run ``callbacks[binding.operation]`` only after a fresh authorization.

    The record is re-read and, when ``clock`` is given, the time is read again
    after that load, so a ruling that expired or changed since an earlier check
    refuses. The callback is not looked up, let alone called, unless the record
    authorizes this exact operation. An authorized operation with no
    registered callback reports unknown rather than success.
    """
    loaded = read_record(path)
    if isinstance(loaded, Decision):
        return loaded, None
    if clock is not None:
        binding = replace(binding, now=clock())
    decision = validate(loaded, binding)
    if not decision.authorized:
        return decision, None
    callback = callbacks.get(binding.operation)
    if callback is None:
        return Decision(Verdict.UNKNOWN, "no measured native callback registered for this operation",
                        decision.reference), None
    return decision, callback()
