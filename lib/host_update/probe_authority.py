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
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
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
    r"https://github\.com/cooneycw/claude-power-pack/issues/\d+#issuecomment-\d+")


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
    """Load one ruling record; absence refuses, unreadable is unknown."""
    if path is None:
        return _refuse("no recorded ruling supplied")
    try:
        if path.is_symlink():
            return _refuse("ruling record is a symlink")
        if not path.exists():
            return _refuse(f"no recorded ruling at {path.name}")
        if not path.is_file():
            return _refuse("ruling record is not a regular file")
        data = path.read_bytes()
    except OSError as error:
        return Decision(Verdict.UNKNOWN, f"ruling record unreadable ({type(error).__name__})")
    if len(data) > MAX_RECORD_BYTES:
        return _refuse("ruling record exceeds 64 KiB")
    try:
        record = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _refuse("ruling record is not valid JSON")
    if not isinstance(record, dict):
        return _refuse("ruling record is not a JSON object")
    return record


def validate(record: Mapping[str, Any], binding: Binding) -> Decision:
    """Check one parsed record against the run; any doubt refuses."""
    missing = [key for key in REQUIRED if key not in record]
    if missing:
        return _refuse("incomplete record: missing " + ", ".join(missing))
    if record["schema"] != SCHEMA:
        return _refuse(f"unsupported schema {record['schema']!r}")
    authority = record["authority"]
    if not isinstance(authority, str) or not authority.strip():
        return _refuse("authority is empty")
    reference = record["reference"]
    if not isinstance(reference, str) or not _REFERENCE.fullmatch(reference):
        return _refuse("reference is not a claude-power-pack issue comment URL")
    if record["issue"] != binding.issue:
        return _refuse(f"record is for issue {record['issue']!r}, not #{binding.issue}")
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
    if lane not in LANES:
        return _refuse(f"unknown lane {lane!r}")
    if binding.lane not in LANES:
        return _refuse(f"unknown requested lane {binding.lane!r}")
    if lane != binding.lane:
        return _refuse(f"record authorizes lane {lane}, not {binding.lane}")
    operations = record["operations"]
    if (not isinstance(operations, list) or not operations
            or not all(isinstance(item, str) for item in operations)):
        return _refuse("operations is not a non-empty list of names")
    unknown = sorted(set(operations) - OPERATIONS)
    if unknown:
        return _refuse("unknown operations: " + ", ".join(unknown))
    if binding.operation not in OPERATIONS:
        return _refuse(f"unknown requested operation {binding.operation!r}")
    if binding.operation not in operations:
        return _refuse(f"operation {binding.operation} is not authorized")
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
    return Decision(Verdict.AUTHORIZED, f"authorized by {authority}", reference)


def decide(path: Path | None, binding: Binding) -> Decision:
    loaded = read_record(path)
    if isinstance(loaded, Decision):
        return loaded
    return validate(loaded, binding)


def invoke(path: Path | None, binding: Binding,
           callbacks: Mapping[str, Callable[[], Any]]) -> tuple[Decision, Any]:
    """Run ``callbacks[binding.operation]`` only after a fresh authorization.

    The callback is not looked up, let alone called, unless the record
    authorizes this exact operation. An authorized operation with no
    registered callback reports unknown rather than success.
    """
    decision = decide(path, binding)
    if not decision.authorized:
        return decision, None
    callback = callbacks.get(binding.operation)
    if callback is None:
        return Decision(Verdict.UNKNOWN,
                        f"no measured native callback registered for {binding.operation}",
                        decision.reference), None
    return decision, callback()
