#!/usr/bin/env python3
"""counter-model-receipt.py - record one counter-model review run (issue #934).

WHY A RECEIPT AND NOT A PR-BODY BLOCK
-------------------------------------
The stage used to record itself by appending `## Codex pre-PR review` to the PR
body, which made adoption countable by grepping merged PRs. That is a MARKER:
written by the thing being measured, and therefore defeated by whoever writes
it. PR #1000 ran two review passes, fixed eleven findings, and greps as having
had NO cross-model review, because its author rewrote the body by hand and used
a different heading. The PR block is now a RENDERING of the receipt; the receipt
is the record.

A RECEIPT IS ALSO WRITTEN ON A SKIP. A skip with a receipt is a state - it says
which reason, on which branch, at which time. A skip without one is
indistinguishable from a stage that was never wired in, which is precisely the
condition this issue was opened about: 0 of 170 merged PRs over two months, with
nothing anywhere recording that the stage had not run.

WHY IN THE REPOSITORY
---------------------
Evidence about an instrument that does not live in the tree cannot be
re-derived by anyone else: a count held outside the repo is a green nobody can
audit. One file per run, so concurrent workers never conflict on it.

NEW WRITES
----------
Schema 5 selects evidence independently for each role and binds the reviewed
artifact through runtime HEAD execution or exact captured patch bytes (#1584).
Schemas 1-4 retain historical shape validation, without a corpus migration.

#: NEGATIVE-CONTROL: controls/counter-model-tree-unchanged
#: NEGATIVE-CONTROL: controls/counter-model-required-review
#: NEGATIVE-CONTROL: controls/counter-model-honest-labels
#: NEGATIVE-CONTROL: controls/counter-model-facts
#: NEGATIVE-CONTROL: controls/counter-model-delta-base
#: NEGATIVE-CONTROL: controls/counter-model-facts-fetch
#: NEGATIVE-CONTROL: controls/counter-model-gateway
#: NEGATIVE-CONTROL: controls/counter-model-adapter
#: NEGATIVE-CONTROL: controls/counter-model-agy

WRITING, VALIDATING, AND ENROLMENT
---------------------------------
The writer records a review and `validate` checks stored shape, not the quality
of the reviewed change. Their failures are caught by the surrounding suite.
The `enrolment` verb (#1765) decides the finish gate's complete answer. Its
private codes and rendered public line are load-bearing; real shell-entry
controls in controls/counter-model-enrolment, -ci and -selection exercise it.
See docs/decisions/0008-instrument-negative-control-bound.md for the bound.
Reading accumulated review counts remains a documented `jq` query in ADR 0007,
not a claim from this gate about review quality.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import http.client
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from lib.counter_model import (  # noqa: E402
    AGY_PLACEHOLDER_MODELS as _AGY_PLACEHOLDER_MODELS,
)
from lib.counter_model import (  # noqa: E402
    AGY_VERSION_TOKEN_RE as _AGY_VERSION_TOKEN_RE,
)
from lib.counter_model import (  # noqa: E402
    NO_ROLLOUT_HINT as _NO_ROLLOUT_HINT,
)
from lib.counter_model import (  # noqa: E402
    AdapterRegistry,
    AdapterRequest,
    AdapterResult,
    EvidenceRefused,
    EvidenceUnknown,
    build_default_registry,
)
from lib.counter_model import (  # noqa: E402
    bare_model as _bare_model,
)
from lib.counter_model import (  # noqa: E402
    codex_rollout_identity as _codex_rollout_identity,
)
from lib.counter_model import (  # noqa: E402
    default_claude_projects_dir as _default_claude_projects_dir,
)
from lib.counter_model import (  # noqa: E402
    default_codex_sessions_dir as _default_codex_sessions_dir,
)
from lib.counter_model import (  # noqa: E402
    derive_implementer_from_session as _derive_implementer_from_session,
)
from lib.counter_model import (  # noqa: E402
    is_valid_relative_posix_path as _is_valid_relative_posix_path,
)
from lib.counter_model import (  # noqa: E402
    load_bound_agy_packet as _load_bound_agy_packet,
)
from lib.counter_model import (  # noqa: E402
    load_bound_claude_packet as _load_bound_claude_packet,
)
from lib.counter_model import (  # noqa: E402
    redact_home_account as _redact_home_account,
)
from lib.counter_model import (  # noqa: E402
    snapshot_jsonl as _snapshot,
)
from lib.counter_model import (  # noqa: E402
    strict_records as _strict_records,
)

SCHEMA = 1
# Current scalar writers use schema 2 for extra_passes_reason (#1495).
# Historical schema 1 also carried it, before d8e86f93 (#1818); reading that
# contract does not establish its producer revision or authorize extra passes.
SCHEMA_EXTRA_PASSES = 2
SCHEMA_FLOW_SCOPE = 3
# A receipt whose retained Codex implementation rollout names more than one
# real turn model carries the complete derived set under `implementers`. The
# reviewer remains scalar: independence means it intersects none of this set.
SCHEMA_IMPLEMENTER_SET = 4
SCHEMA_ADAPTERS = 5
_PACKET_EVIDENCE_KEYS = frozenset({"run_packet", "cli_version", "cli_version_measured"})
_PACKET_STATUS_RUNTIMES = frozenset({"agy", "claude", "codex", "qwen-code", "opencode"})


def _single_line_status(text: object) -> str:
    """Collapse newlines/CRs so untrusted data can never forge a COUNTER_MODEL_* status line."""
    return " ".join(str(text).replace("\r", " ").replace("\n", " ").splitlines())
# Current-schema validation and all writes use this ordinary ceiling.
# Historical schema 1 predates it; its shape acceptance grants no permission.
PASSES_HARD_CEILING = 3
# A review that honestly ran MORE than three passes (issue #1700, owner ruling
# 2026-11-11). The cap of 2 stays the default and 3 stays recordable with a
# reason. Beyond that, a named authority may raise the cap FOR THAT RUN, and
# the receipt then records the true count and who ruled: `escalation` with
# `ruled_by`, `reference` (where the ruling can be read) and `raised_cap`.
# A count above the ceiling with no such block is still refused.
#
# RECORDED, NOT AUTHENTICATED. This writer can require the fields to be present
# and non-blank; it cannot check that the named authority exists or said so.
# The reference is what lets a READER check it.
#
# THE OUTER BOUND, and why it is 10 (the wave orchestrator's decision under the
# owner's delegation, 2026-11-12): a receipt already committed in kyle records
# 9 passes, and a bound should make every honest history expressible. It
# exists so that "raise the cap" cannot mean "no cap".
PASSES_OUTER_BOUND = 10
ESCALATION_KEYS = ("ruled_by", "reference", "raised_cap")


def escalation_problems(passes: object, escalation: object) -> list[str]:
    """Why a (passes, escalation) pair is not a valid escalated record.

    One rule for the writer's arguments and for the validator's reading of a
    committed receipt, so the two cannot drift. Empty list = valid. Call it
    only for passes beyond PASSES_HARD_CEILING.
    """
    if not isinstance(escalation, dict):
        return [
            f"passes is {passes}, beyond the ceiling of {PASSES_HARD_CEILING}, with no recorded "
            "ruling: an 'escalation' block (ruled_by, reference, raised_cap) is required"
        ]
    bad: list[str] = []
    for key in ("ruled_by", "reference"):
        value = escalation.get(key)
        # A printable, non-space character is required, not merely a non-empty
        # string: a ruler that is a single NUL would print as `ruled by  (file)`,
        # a recorded ruling with nobody in it.
        if not (isinstance(value, str) and any(ch.isprintable() and not ch.isspace() for ch in value)):
            bad.append(f"escalation.{key} is {value!r}, expected a string naming someone or something")
    cap = escalation.get("raised_cap")
    if not isinstance(cap, int) or isinstance(cap, bool):
        bad.append(f"escalation.raised_cap is {cap!r}, expected an integer")
    else:
        if cap > PASSES_OUTER_BOUND:
            bad.append(
                f"escalation.raised_cap is {cap}, beyond the outer bound of {PASSES_OUTER_BOUND}"
            )
        if cap <= PASSES_HARD_CEILING:
            bad.append(
                f"escalation.raised_cap is {cap}, which raises nothing: it must exceed "
                f"{PASSES_HARD_CEILING}"
            )
        if isinstance(passes, int) and not isinstance(passes, bool) and passes > cap:
            bad.append(f"passes is {passes}, beyond the raised cap of {cap}")
    extra = sorted(set(escalation) - set(ESCALATION_KEYS))
    if extra:
        bad.append(f"escalation carries unknown key(s) {extra}")
    return bad
RECEIPT_DIR = Path("docs/measurements/counter-model")

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2

STATUSES = ("ran", "skipped")

#: How much of the repository the reviewer could actually read (issue #1261,
#: recorded on the receipt since issue #1400). `full` - the sandbox started
#: and could read the tree. `diff-only` - the sandbox could not start, so the
#: reviewer judged the diff alone. `unverified` - no probe could be run at
#: all. Only `ran` receipts may carry it; a skip recorded no review and
#: therefore read nothing.
SCOPES = ("full", "diff-only", "unverified")
#: `scope` is REQUIRED on a default-direction `ran` receipt recorded at or after
#: this instant (issue #1461). Before it the field was optional, and 204 of the
#: 214 committed receipts carry none, so they stay valid. This is a COMPATIBILITY
#: WINDOW, not a security boundary: `recorded_at` is self-asserted, which is why
#: the CLI requires --scope on every write regardless of date and only
#: `validate()` - reading historical files - consults this cutoff.
SCOPE_REQUIRED_FROM = "2026-10-17T00:00:00Z"
# Offline compatibility only. New writes enforce the floor even with --at.
DISPOSITIONS_REQUIRED_FROM = datetime(2026, 12, 20, 16, 48, 28, tzinfo=timezone.utc)
# LC_ALL=C diagnostics. Match a whole line so a source literal, diff marker,
# indented log message or policy verdict does not become a refused read.
_DENIED = r"(?:Permission denied|Operation not permitted)"
_GIT_DIAGNOSTIC = r"(?:fatal|error|warning): "
_READ_DIAGNOSTIC = re.compile(
    r"(?:"
    rf'{_GIT_DIAGNOSTIC}open\("(?P<git_path>.+)"\)'
    r"|(?:(?:cat|ls|grep|rg|sed|awk|head|tail|nl|wc|find|stat|sort|cut|less): "
    r"(?:(?:(?:fatal: )?cannot open file|cannot (?:open directory|access|open|statx?|read symbolic link|read:)"
    r"|can't read|failed to open) )?"
    r"|(?:/[^: ]*/)?(?:ba|da|z)?sh: (?:(?:line )?\d+: )?(?:cannot open |cd: )?"
    rf"|{_GIT_DIAGNOSTIC}(?:(?:failed|unable) to (?:read|access|open|stat)"
    r"|could not open directory|cannot open(?: or read)?|open) )"
    r"(?P<path>.+?)(?: for reading)?"
    rf"): {_DENIED}(?: \(os error \d+\))?"
    rf"|PermissionError: \[Errno (?:1|13)\] {_DENIED}: (?P<python_path>.+)",
    re.IGNORECASE,
)
# /codex:code_review's pre-run CODEX_REVIEW_NETWORK verdict (issue #1450).
NETWORKS = ("blocked", "open", "unverified")
# /codex:code_review's CODEX_REVIEW_LOCAL_CREDENTIALS verdict (issue #1459).
LOCAL_CREDENTIALS = ("present", "absent", "unknown")

#: WHICH WAY ROUND THE TWO MODELS SAT (issue #1383). In the default direction
#: the reviewer is Codex. The implementer is whoever the evidence flags
#: attribute: a Claude session (`--implementer-session-id`) or a Codex thread
#: (`--implementer-thread-id`, issue #1453). A receipt with no `direction`
#: field is in the default direction.
#: `delegated` is the /codex:auto lane: Codex implements, and the supervising
#: Claude session reviews the diff in that lane's Step 5. Before this, the
#: writer could only model the first direction, so a delegated run had two
#: options and both were false: a `ran` receipt derived as "Codex reviewed
#: Claude's code" (inverting the property this file checks), or a skip reason
#: claiming a reviewer was absent when it was not.
#:
#: THE PROPERTY DOES NOT CHANGE WITH THE DIRECTION. Both identities are still
#: DERIVED (#1047/#1048), each from the side that produced it, and a receipt
#: naming the same model twice is refused whichever way round it claims to be.
DIRECTION_DEFAULT = "claude-implements"
DIRECTION_DELEGATED = "delegated"
DIRECTIONS = (DIRECTION_DEFAULT, DIRECTION_DELEGATED)

#: A skip must say WHICH skip. An open-ended reason string would let
#: "not today" and "the reviewer binary is missing" share a bucket, and those
#: two say opposite things about whether the stage is working.
#:
#: OWNER RULING 2026-09-16 (issue #1015): "the only condition for skipping a
#: codex review is the inability to run codex." Both members below ARE that
#: inability; they differ in WHICH one, which is the #953 convention applied
#: one level down - the same conclusion reached for a different cause earns a
#: reason field, not a new verdict.
#:
#: `no-diff` and `explicit-opt-out` were REMOVED. Neither is an inability to
#: run the reviewer. `explicit-opt-out` had no producer anywhere in
#: .claude/commands/, so removing it changed no behaviour - but a
#: discretionary skip is precisely the mechanism that produced 0 of 170
#: (ADR 0007), and leaving the door in the wall invites someone to open it.
#:
#: REVERSAL TRIGGER (#936, committed here rather than in a PR body the next
#: person to touch this line will not read). This change makes a check
#: STRICTER without changing what it measures, which is one of that issue's
#: own tells:
#:
#:   If runs begin stalling or failing because the reviewer is invoked on
#:   changes it cannot usefully review - an empty or near-empty diff
#:   producing `unparseable` often enough that `reviewer-unavailable` stops
#:   meaning what it says - then `no-diff` returns as a distinct reason.
#:
#:   `explicit-opt-out` does NOT return on that trigger. It was removed for a
#:   different reason (no producer), and re-adding a discretionary skip is the
#:   swing this trigger exists to catch, not one it authorises.
#:
#: OWNER RULING 2026-11-16 (issue #1850, ruling Q5(b)) widens #1015 by exactly
#: one member: `tier-1-docs-only`, for a change whose APPROVED plan is Tier 1,
#: documentation-only and says "review skipped". It is NOT an inability, and it
#: did not come back through the reversal trigger above - it is a named owner
#: decision, bound to the approver's plan and otherwise on the honour system
#: (nothing re-derives the tier). `explicit-opt-out` stays removed: a skip must
#: still name which one, and an unnamed discretionary skip is still refused.
SKIP_REASONS = (
    "codex-absent",           # the reviewer binary is not installed on this host
    "reviewer-unavailable",   # the second model could not be reached or run
    "tier-1-docs-only",       # the approved Tier 1 docs-only plan skipped review (#1850)
)

# Canonical review-kind vocabulary. Prompt and documentation use finding-kinds.
FINDING_KINDS = (
    "correctness", "security", "edge-case", "test-adequacy",
    "plan-bookkeeping", "simplification",
)
KIND_RE = re.compile(r"^- Kind:[ \t]*(.*?)[ \t]*$", re.MULTILINE)

COUNTS = ("accepted", "rejected", "deferred")
RED = ("red_cases_proposed", "red_cases_already_covered")


#: The review format `/codex:code_review` prescribes. A heading line per finding,
#: with the severity in brackets. Kept here rather than in the command document
#: because a format nobody parses is a format that drifts.
FINDING_RE = re.compile(r"^###\s*\[(?P<severity>CRITICAL|HIGH|MEDIUM|LOW)\]\s*(?P<title>.+?)\s*$",
                        re.MULTILINE)
FINDINGS_HEADING = re.compile(r"^##\s*Findings\s*$", re.MULTILINE)
#: The prescribed way of saying "nothing found". Matched explicitly, because the
#: whole point below is that its ABSENCE is not the same as its presence.
NONE_RE = re.compile(r"^\s*None\b.*no defects found", re.MULTILINE | re.IGNORECASE)

#: Where the Findings section ENDS. The reviewer is asked for a second section
#: ("## Red cases") whose whole job is to describe inputs - and an input worth
#: describing often looks exactly like a finding. Scanning the whole transcript
#: made a CLEAN review read as `findings` the moment its red-case section
#: carried an example headed `### [HIGH] Seeded defect`, and let a clean
#: statement sitting in some other section stand in for one in Findings. The
#: verdict has to come from the section it is about.
NEXT_H2 = re.compile(r"^##\s+(?!Findings\b)", re.MULTILINE)

#: A fenced block is CONTENT, not structure. A finding whose reproduction quotes
#: a `## Example` heading inside a fence ended the Findings section there, so
#: every finding after it vanished from triage - a HIGH silently dropped because
#: a MEDIUM above it quoted some markdown. Masking preserves offsets so the
#: ORIGINAL text can still be sliced by what was found in the masked copy.
def _mask_fences(text: str) -> str:
    # CommonMark fences may have up to three leading spaces, and a closing
    # run may be longer than its opener. An unclosed fence masks through EOF.
    # Split only on JSON/Markdown's newline, preserving offsets and Unicode
    # separators inside text rather than inventing extra line boundaries.
    out = []
    fence_char, fence_width = "", 0
    for line in text.split("\n"):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence_width:
            out.append(" " * len(line))
            if (marker and marker[1][0] == fence_char and len(marker[1]) >= fence_width
                    and not marker[2].strip(" \t\r")):
                fence_char, fence_width = "", 0
        elif marker and (marker[1][0] != "`" or "`" not in marker[2]):
            fence_char, fence_width = marker[1][0], len(marker[1])
            out.append(" " * len(line))
        else:
            out.append(line)
    return "\n".join(out)

PARSE_FINDINGS = "findings"
PARSE_CLEAN = "clean"
PARSE_UNPARSEABLE = "unparseable"
#: A review that HAPPENED and answered in another shape (issue #1259). Before
#: this it was `unparseable`, which step 1c records as `skipped /
#: reviewer-unavailable` - a receipt asserting that a real review, whose
#: findings the caller acted on, did not occur. Seen on #1056: both passes
#: returned `- **MEDIUM - file:line**` bullets.
PARSE_FORMAT_MISMATCH = "format-mismatch"

#: What makes a line in the Findings section read as a finding written in some
#: other shape: a LIST ITEM or HEADING that LEADS with an uppercase severity
#: label, after at most some emphasis or bracket punctuation - `- **MEDIUM -
#: x.py:1**`, `### HIGH: title`, `1. [LOW] title`. Deliberately narrow, in both
#: directions: a truncated `### [HIG` and a prose "looks good" carry no label
#: and stay `unparseable`; a lowercase "the risk is low" is English; and a
#: prescribed finding's own `- Issue: ... HIGH ...` field does not lead with one,
#: so a well-formed review is never mistaken for a mismatched one. A line the
#: prescribed `FINDING_RE` already reads is excluded by the caller.
OFFSHAPE_FINDING_RE = re.compile(
    r"^[ \t]*(?:[-*+]|\d+[.)]|#{1,6})[ \t]+[*_`\[(]*[ \t]*(?:CRITICAL|HIGH|MEDIUM|LOW)\b",
    re.MULTILINE,
)


def _offshape_findings(section: str) -> bool:
    """A finding-shaped line the prescribed heading regex does not read."""
    lines = [ln for ln in section.splitlines() if OFFSHAPE_FINDING_RE.match(ln)]
    return any(not FINDING_RE.match(ln) for ln in lines)


def parse_review(text: str) -> tuple[str, list[dict]]:
    """Read a reviewer transcript. Returns (verdict, findings).

    THREE OUTCOMES, NOT TWO, and that is the whole design of this function.

    A transcript the reviewer never produced, truncated mid-stream, or written
    in some other shape yields NO finding headings - which is byte-identical, to
    any code counting headings, to a review that found nothing wrong. Those are
    opposite facts: one says the change was examined and is sound, the other
    says nothing was examined. `clean` is returned ONLY when the reviewer said
    so in the prescribed words; a transcript with no findings and no such
    statement is `unparseable`, and the caller must not record it as a clean
    run.

    A FOURTH OUTCOME SPLITS THE THIRD (issue #1259). "Answered in some other
    shape" covered two opposite facts as well: a reply with no findings in it,
    and a real review whose findings are written as bullets rather than
    `### [SEVERITY]` headings. The second is `format-mismatch` - a review that
    happened, never to be recorded as a skip - and needs a severity-labelled
    list item or heading inside Findings to be claimed. Everything else that is
    neither findings nor clean stays `unparseable`.

    This is the #952 denominator convention applied to a review: an instrument
    prints what it examined, and a zero it cannot account for reads as unknown.
    """
    source = text or ""
    masked = _mask_fences(source)

    head = FINDINGS_HEADING.search(masked)
    if not head:
        return PARSE_UNPARSEABLE, []

    # Only the Findings section, and only headings that are STRUCTURE. Offsets
    # come from the masked copy; the slice is taken from the original.
    nxt = NEXT_H2.search(masked, head.end())
    end = nxt.start() if nxt else len(source)
    # Only the masked copy is scanned: a heading outside a fence is byte-identical
    # in both, and one inside a fence must not be found at all.
    masked_section = masked[head.end():end]

    headings = list(FINDING_RE.finditer(masked_section))
    findings = []
    for index, heading in enumerate(headings):
        body_end = headings[index + 1].start() if index + 1 < len(headings) else len(masked_section)
        kinds = KIND_RE.findall(masked_section[heading.end():body_end])
        kind = kinds[0] if len(kinds) == 1 and kinds[0] in FINDING_KINDS else "unstated"
        findings.append({"severity": heading.group("severity"),
                         "title": heading.group("title"), "kind": kind})
    # CHECKED BEFORE EITHER SUCCESS (counter-model review). A section mixing one
    # prescribed heading with off-shape bullets returned `findings` counting only
    # the heading, and a clean statement followed by a bullet returned `clean` -
    # both reach a receipt with the off-shape findings silently uncounted. The
    # recognised findings are returned with the verdict, so nothing is lost.
    if _offshape_findings(masked_section):
        return PARSE_FORMAT_MISMATCH, findings
    if findings:
        return PARSE_FINDINGS, findings
    if NONE_RE.search(masked_section):
        return PARSE_CLEAN, []
    return PARSE_UNPARSEABLE, []


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-")[:60] or "unknown"


def rollout_turn_model(rollout_text: str) -> tuple[str | None, str | None]:
    """The model a Codex rollout's TURNS ran on, read structurally (issue #1269).

    WHY NOT THE FIRST `"model"` IN THE FILE. This used to be a whole-file regex,
    first match wins. A codex-cli 0.158.0 rollout carries five structural
    `model` keys, and the FIRST is `session_meta.payload.base_instructions
    .provenance.model` - the model the base instructions were written for, not
    the model that answered. `turn_context.payload.model` is the per-turn
    record of what ran. Measured on three real runs (the default, `-m gpt-5.5`,
    `-m gpt-5`): all five agreed, so no landed receipt is wrong - but they are
    different facts, and they part on a model switch or a resumed thread.

    Refuses rather than choosing when the turns disagree: picking one of two
    would manufacture a specific answer out of an ambiguous one - the same rule
    `counter-model-reviewer-attribution.py` applies to two linked rollouts. A
    rollout with no turn_context record at all (an older Codex that wrote a
    different shape) is refused too: a receipt naming a reviewer nobody can
    re-derive is worse than no receipt.

    AGREEMENT OF WHAT WAS READ IS NOT COMPLETE EVIDENCE (counter-model review).
    A turn_context that declares no model, or a line that does not parse and
    could have been a turn record, leaves that turn's model UNKNOWN - and one
    readable turn saying `A` beside an unknown one is not a rollout that says
    `A`. Both refuse, naming the count, rather than letting the readable part
    stand in for the whole.

    Returns `(model, None)` or `(None, reason)`; the reason names what is
    missing so the caller can print it against the rollout's path.
    """
    turn_contexts = 0
    undeclared = 0
    unparseable = 0
    models: set[str] = set()
    # `split("\n")`, never `splitlines()`: see _derive_implementer_from_session.
    for line in rollout_text.split("\n"):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            unparseable += 1
            continue
        if not isinstance(record, dict) or record.get("type") != "turn_context":
            continue
        turn_contexts += 1
        payload = record.get("payload")
        model = payload.get("model") if isinstance(payload, dict) else None
        if isinstance(model, str) and model.strip():
            models.add(model.strip())
        else:
            undeclared += 1
    if turn_contexts == 0 and not unparseable:
        return None, "no turn_context record"
    if unparseable:
        return None, (
            f"{unparseable} unparseable line(s) beside {turn_contexts} turn_context "
            "record(s); a turn's model may be among them, so the reviewing model "
            "is not established"
        )
    if undeclared:
        return None, (
            f"{undeclared} of {turn_contexts} turn_context record(s) declare no "
            "payload.model; the reviewing model is not established"
        )
    if len(models) > 1:
        return None, (
            f"turn_context records disagree ({', '.join(sorted(models))}); "
            "the reviewing model is ambiguous"
        )
    return next(iter(models)), None


def rollout_implementer_models(rollout_text: str) -> tuple[list[str] | None, str | None]:
    """All real turn models in one implementing Codex rollout, in first-seen order.

    The whole retained rollout remains the evidence boundary. Unlike reviewer
    attribution, a model switch in an implementation is representable rather
    than ambiguous, but one unknown turn still makes the complete set unknown.
    A caller cannot select a window or supply any model name.
    """
    turn_contexts = 0
    undeclared = 0
    unparseable = 0
    models: list[str] = []
    seen: set[str] = set()
    for line in rollout_text.split("\n"):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            unparseable += 1
            continue
        if not isinstance(record, dict) or record.get("type") != "turn_context":
            continue
        turn_contexts += 1
        payload = record.get("payload")
        model = payload.get("model") if isinstance(payload, dict) else None
        if isinstance(model, str) and model.strip():
            normalized = model.strip()
            if normalized not in seen:
                seen.add(normalized)
                models.append(normalized)
        else:
            undeclared += 1
    if turn_contexts == 0 and not unparseable:
        return None, "no turn_context record"
    if unparseable:
        return None, (
            f"{unparseable} unparseable line(s) beside {turn_contexts} turn_context "
            "record(s); an implementing turn's model may be among them, so the "
            "implementing models are not established"
        )
    if undeclared:
        return None, (
            f"{undeclared} of {turn_contexts} turn_context record(s) declare no "
            "payload.model; the implementing models are not established"
        )
    return models, None


# Fresh-flow attribution is deliberately a literal native-harness adapter, not
# a shell interpreter or an authorship detector. Unsupported anchors refuse.
class FlowScopeRefused(ValueError):
    pass


def _flow_need(condition: bool, reason: str) -> None:
    if not condition:
        raise FlowScopeRefused(reason)


def _flow_git(*args: str, strip: bool = True) -> str:
    result = subprocess.run(["git", *args], capture_output=True, text=True, timeout=15)
    _flow_need(result.returncode == 0, "cannot verify flow scope against Git")
    return result.stdout.rstrip("\n") if strip else result.stdout


def _flow_shell_commands(script: str) -> list[list[str]]:
    """Split only unquoted literal separators; never execute source text."""
    # Remove closed quoted heredoc data before lexing command syntax. The body
    # cannot supply commands, separators, or proof. Only Python may precede an
    # anchor in a supported sequence; other heredocs remain opaque commands.
    lines = script.splitlines(keepends=True)
    rendered = []
    cursor = 0
    while cursor < len(lines):
        line = lines[cursor]
        match = re.search(r"<<'([A-Za-z_][A-Za-z_0-9]*)'\s*$", line.rstrip("\n"))
        if match:
            prefix = line[: match.start()]
            rendered.append(prefix + "__FLOW_HEREDOC__\n")
            cursor += 1
            while cursor < len(lines) and lines[cursor].rstrip("\n") != match.group(1):
                cursor += 1
            _flow_need(cursor < len(lines), "unclosed quoted heredoc")
        else:
            rendered.append(line)
        cursor += 1
    source = "".join(rendered)
    segments = []
    current = []
    quote = None
    escaped = False
    for char in source:
        if escaped:
            current.append("__FLOW_LITERAL_GT__" if char == ">" else char)
            escaped = False
        elif char == "\\" and quote != "'":
            current.append(char)
            escaped = True
        elif quote:
            current.append("__FLOW_LITERAL_GT__" if char == ">" else char)
            if char == quote:
                quote = None
        elif char in ("'", '"'):
            current.append(char)
            quote = char
        elif char in ";\n":
            if "".join(current).strip():
                segments.append("".join(current))
            current = []
        else:
            current.append(char)
    _flow_need(not quote and not escaped, "unclosed shell quoting")
    if "".join(current).strip():
        segments.append("".join(current))
    result = []
    for segment in segments:
        try:
            lexer = shlex.shlex(segment, posix=True, punctuation_chars="|&;<>(){}")
            lexer.whitespace_split = True
            lexer.commenters = ""
            result.append(list(lexer))
        except ValueError as exc:
            raise FlowScopeRefused("unclosed shell quoting") from exc
    return result


def _flow_bounded_sequence(parts: list[list[str]]) -> bool:
    """The small preparation vocabulary observed in supported original flows."""
    for original in parts:
        words = list(original)
        while words and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*=.*", words[0]):
            assignment = words.pop(0)
            if not assignment.startswith(("CLAUDE_PID=", "CLAUDE_CODE_SESSION_ID=")):
                return False
            if "`" in assignment or ("$" in assignment and not assignment.endswith("=$CODEX_THREAD_ID")):
                return False
        if not words or any("`" in word or "$" in word for word in words):
            return False
        name = Path(words[0]).name
        if name in (
            "flow-start-resolve.sh",
            "flow-plan-record.py",
            "flow-live-driver-guard.sh",
            "flow-stale-check.sh",
            "flow-wave-registry.sh",
        ):
            if any(word in ("|", "||", "&&", "&", "(", ")", "{", "}") for word in words):
                return False
            continue
        if words in (["pwd"], ["git", "status", "--short"], ["git", "status", "--porcelain"]):
            continue
        if name == "cat" and len(words) == 2 and words[1].startswith("/"):
            continue
        if words in (
            ["python3", "__FLOW_HEREDOC__"],
            ["python3", "-", "__FLOW_HEREDOC__"],
            ["uv", "run", "python", "-", "__FLOW_HEREDOC__"],
        ):
            continue
        if (
            words[:6] == ["uv", "sync", "--locked", "--extra", "dev", ">"]
            and len(words) == 10
            and words[6].startswith("/")
            and words[7:] == ["2", ">&", "1"]
        ):
            continue
        if name == "rg":
            # Original read-only discovery may pipe rg output through rg/head.
            stages = []
            stage = []
            for word in [*words, "|"]:
                if word == "|":
                    if not stage or Path(stage[0]).name not in ("rg", "head"):
                        return False
                    stages.append(stage)
                    stage = []
                elif word in ("||", "&&", "&", ">", "<", ">>", "(", ")", "{", "}"):
                    return False
                else:
                    stage.append(word)
            if stages:
                continue
        return False
    return True


def _flow_path(value: str, *, audit: bool) -> Path:
    return Path(os.path.normpath(value)) if audit else Path(value).resolve()


def _flow_commands(records: list[dict], branch: str, thread_id: str, root: Path, *, audit: bool = False) -> list[dict]:
    """Use harness execution events, never printed native response blocks."""
    issue = branch.split("-", 2)[1]
    completed = []
    identities = set()
    begin_seen = False
    for number, record in enumerate(records, 1):
        if record.get("type") != "event_msg":
            continue
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        item = payload.get("item")
        if not isinstance(item, dict):
            continue
        candidate_output = item.get("aggregated_output")
        creation_output = (
            isinstance(candidate_output, str) and "WT_CREATED=" in candidate_output and branch in candidate_output
        )
        if item.get("type") != "CommandExecution":
            _flow_need(not creation_output, "malformed target execution item")
            continue
        argv = item.get("command")
        output = item.get("aggregated_output")
        raw = " ".join(argv) if isinstance(argv, list) and all(isinstance(x, str) for x in argv) else ""
        if not (
            isinstance(argv, list) and len(argv) == 3 and argv[:2] == ["/bin/bash", "-lc"] and isinstance(argv[2], str)
        ):
            _flow_need(
                not creation_output and "flow-start-resolve.sh" not in raw and "flow-plan-record.py" not in raw,
                "unsupported execution argv",
            )
            continue
        try:
            parts = _flow_shell_commands(argv[2])
        except FlowScopeRefused as exc:
            _flow_need(
                not creation_output and "flow-start-resolve.sh" not in raw and "flow-plan-record.py" not in raw,
                f"{exc} at record {number}",
            )
            continue
        from urllib.parse import unquote, urlparse

        encoded_cwd = item.get("cwd")
        execution_cwd = (
            _flow_path(unquote(urlparse(encoded_cwd).path), audit=audit)
            if isinstance(encoded_cwd, str) and encoded_cwd.startswith("file:///")
            else None
        )
        targets = []
        all_plan_parts = []
        for index, words in enumerate(parts):
            offset = 0
            while offset < len(words) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*=.*", words[offset]):
                offset += 1
            words = words[offset:]
            if not words:
                continue
            if Path(words[0]).name == "flow-plan-record.py":
                all_plan_parts.append((index, words))
                if (
                    len(words) != 3
                    or words[1] not in ("reconcile", "read-issue", "begin-run", "approve")
                    or words[2] != issue
                ):
                    continue
                _flow_need(not any("$" in x or "`" in x for x in words), "dynamic flow helper arguments")
                targets.append((index, words))
            elif Path(words[0]).name == "flow-start-resolve.sh" and len(words) > 1 and words[1] == issue:
                if ">" in words:
                    redirect = words.index(">")
                    _flow_need(
                        redirect == len(words) - 2
                        and words[-1].startswith("/")
                        and not any(
                            "$" in x or "`" in x or any(c in x for c in "|&;<>()")
                            for x in words[:redirect] + [words[-1]]
                        )
                        and index + 1 < len(parts)
                        and parts[index + 1] == ["cat", words[-1]],
                        "unsupported redirected creation transport",
                    )
                    words = words[:redirect]
                    _flow_need(
                        isinstance(output, str)
                        and re.findall(r"^Preparing worktree \(new branch '([^']+)'\)$", output, re.M) == [branch],
                        "redirected creation lacks unique new-branch diagnostic",
                    )
                _flow_need(
                    not any("$" in x or "`" in x or any(c in x for c in "|&;<>()") for x in words),
                    "dynamic flow helper arguments",
                )
                _flow_need(
                    len(words) == 3 or len(words) == 5 and words[3] == "--session-cwd" and words[4].startswith("/"),
                    "unsupported creation arguments or redirection",
                )
                # Creation must be independently attributable: no opaque
                # auxiliary command may manufacture fresh-worktree evidence.
                trailing = parts[index + 1 :]
                redirected = ">" in parts[index]
                if redirected:
                    _flow_need(index == 0 and len(trailing) in (1, 2), "unsupported creation sequence")
                    if len(trailing) == 2:
                        other = trailing[1]
                        _flow_need(
                            len(other) == 3
                            and Path(other[0]).name == "flow-plan-record.py"
                            and other[1] == "head-check"
                            and other[2].isdigit()
                            and other[2] != issue,
                            "unsupported trailing creation command",
                        )
                else:
                    _flow_need(len(parts) == 1, "creation must have no auxiliary commands")
                targets.append((index, words))
            elif words in (["git", "status", "--short"], ["git", "status", "--porcelain"]):
                _flow_need(offset == 0, "environment overrides on Git status are unsupported")
                if not begin_seen and execution_cwd == root:
                    targets.append((index, words))
        if execution_cwd == root and any(
            Path(words[0]).name == "flow-plan-record.py" and words[1] == "begin-run" for _, words in targets
        ):
            begin_seen = True
        if not targets or not any(
            Path(words[0]).name != "flow-plan-record.py" or words[1] != "read-issue" for _, words in targets
        ):
            continue
        _flow_need(
            not any(
                word
                in (
                    "if",
                    "then",
                    "else",
                    "fi",
                    "for",
                    "while",
                    "until",
                    "do",
                    "done",
                    "case",
                    "esac",
                    "function",
                    "eval",
                    "source",
                    ".",
                    "{",
                    "}",
                    "()",
                    "(",
                    ")",
                )
                for words in parts
                for word in words
            ),
            "unsupported shell control structure",
        )
        _flow_need(_flow_bounded_sequence(parts), "unsupported whole shell sequence")
        identity = item.get("id")
        _flow_need(
            isinstance(identity, str) and bool(identity) and identity not in identities,
            "duplicate or absent execution identity",
        )
        identities.add(identity)
        valid_execution = (
            payload.get("type") == "item_completed"
            and payload.get("thread_id") == thread_id
            and isinstance(payload.get("turn_id"), str)
            and item.get("source") == "unified_exec_startup"
            and item.get("status") == "completed"
            and type(item.get("exit_code")) is int
            and item["exit_code"] == 0
            and isinstance(output, str)
        )
        cwd = item.get("cwd")
        _flow_need(isinstance(cwd, str) and cwd.startswith("file:///"), "unsupported execution cwd")
        from urllib.parse import unquote, urlparse

        cwd = unquote(urlparse(cwd).path)
        verdicts = list(re.finditer(r"^FLOW_PLAN_RECORD_EXIT=(.*)$", output or "", re.M))
        if all_plan_parts:
            _flow_need(
                len(verdicts) == len(all_plan_parts) and all(v.group(1) == "0" for v in verdicts),
                f"missing or conflicting per-helper verdicts at record {number}",
            )
        for index, words in targets:
            helper_output = output
            completed.append(
                {
                    "argv": words,
                    "cwd": cwd,
                    "line": number,
                    "index": index,
                    "call_id": identity,
                    "turn_id": payload["turn_id"],
                    "output": helper_output,
                    "exit_code": item.get("exit_code"),
                    "valid_execution": valid_execution,
                }
            )
    return completed


def _flow_fields(text: str) -> dict[str, str]:
    fields = {}
    for line in text.split("\n"):
        match = re.fullmatch(r"([A-Z][A-Z_]+)=(.*)", line)
        if match:
            _flow_need(match.group(1) not in fields, "duplicate flow creation field")
            fields[match.group(1)] = match.group(2)
    return fields


_FLOW_PROOF_KEYS = frozenset(
    {
        "version",
        "kind",
        "issue",
        "run_id",
        "branch",
        "base",
        "head",
        "approved_plan_sha256",
        "rollout_sha256",
        "rollout_bytes",
        "snapshot_records",
        "start_line",
        "creation_line",
        "start_execution_id",
        "creation_sha256",
        "approval_sha256",
        "clean_probe_sha256",
        "included_model_contexts",
        "excluded_prefix_records",
        "excluded_prefix_models",
        "initial_cleanliness",
        "originating_turn_id",
        "approval_execution",
    }
)


def _flow_proof_problems(proof: object, receipt: dict) -> list[str]:
    """Strict public shape/binding checks; private source re-derivation is separate."""
    if not isinstance(proof, dict) or set(proof) != _FLOW_PROOF_KEYS:
        return ["flow_scope has missing or unknown fields"]
    problems = []
    if proof["approval_execution"] != "unverified":
        problems.append("flow_scope approval execution must remain unverified")
    if type(proof["version"]) is not int or proof["version"] != 1 or proof["kind"] != "fresh-flow-run":
        problems.append("flow_scope has unsupported version/kind")
    for key, expected in (
        ("issue", str(receipt.get("issue"))),
        ("branch", receipt.get("branch")),
        ("head", receipt.get("head")),
    ):
        if proof[key] != expected:
            problems.append(f"flow_scope {key} disagrees with receipt")
    for key, length in (
        ("run_id", 32),
        ("base", 40),
        ("head", 40),
        ("approved_plan_sha256", 64),
        ("rollout_sha256", 64),
        ("creation_sha256", 64),
        ("approval_sha256", 64),
    ):
        if not isinstance(proof[key], str) or not re.fullmatch(rf"[0-9a-f]{{{length}}}", proof[key]):
            problems.append(f"flow_scope {key} is not a bounded identity")
    cleanliness = proof["initial_cleanliness"]
    clean_hash = proof["clean_probe_sha256"]
    if (
        cleanliness not in ("measured-clean", "unmeasured")
        or cleanliness == "unmeasured"
        and clean_hash is not None
        or cleanliness == "measured-clean"
        and (not isinstance(clean_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", clean_hash))
    ):
        problems.append("flow_scope initial cleanliness evidence disagrees")
    if not isinstance(proof["originating_turn_id"], str) or not proof["originating_turn_id"]:
        problems.append("flow_scope originating turn identity is invalid")
    for key in ("rollout_bytes", "snapshot_records", "start_line", "creation_line", "included_model_contexts"):
        if type(proof[key]) is not int or not 1 <= proof[key] <= 1024**3:
            problems.append(f"flow_scope {key} is not a bounded positive count")
    if type(proof["excluded_prefix_records"]) is not int or proof["excluded_prefix_records"] < 0:
        problems.append("flow_scope excluded prefix count is invalid")
    if (
        type(proof["start_line"]) is int
        and type(proof["snapshot_records"]) is int
        and (
            proof["start_line"] > proof["snapshot_records"]
            or proof["excluded_prefix_records"] != proof["start_line"] - 1
        )
    ):
        problems.append("flow_scope record bounds disagree")
    models = proof["excluded_prefix_models"]
    if (
        not isinstance(models, list)
        or any(not isinstance(m, str) or not m.strip() or len(m) > 128 for m in models)
        or len(set(m for m in models if isinstance(m, str))) != len(models)
    ):
        problems.append("flow_scope excluded model population is invalid")
    if not isinstance(proof["start_execution_id"], str) or not 1 <= len(proof["start_execution_id"]) <= 256:
        problems.append("flow_scope call identity is invalid")
    if (
        receipt.get("status") != "ran"
        or receipt.get("direction", DIRECTION_DEFAULT) != DIRECTION_DEFAULT
        or not str(receipt.get("implementer", "")).startswith("codex/")
    ):
        problems.append("flow_scope requires a ran default-direction Codex implementer")
    return problems


def _flow_argv(command: dict, *, require_supported: bool = True) -> tuple[list[str], str | None]:
    return command["argv"], command["cwd"]


def _flow_scope_model(
    text: str, thread_id: str, args: argparse.Namespace, *, audit: bool = False, historical_root: Path | None = None
) -> tuple[str, dict]:
    _flow_need(text.endswith("\n"), "incomplete original rollout snapshot")
    records = []
    lines = text.split("\n")[:-1]
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError as exc:
            raise FlowScopeRefused("unparseable original rollout record") from exc
        _flow_need(isinstance(record, dict), "unsupported original rollout record")
        records.append(record)
    headers = [r.get("payload", {}) for r in records if r.get("type") == "session_meta"]
    _flow_need(
        len(headers) == 1 and isinstance(headers[0], dict) and headers[0].get("id") == thread_id,
        "original thread identity disagrees",
    )
    models = []
    for number, record in enumerate(records, 1):
        if record.get("type") == "turn_context":
            payload = record.get("payload")
            model = payload.get("model") if isinstance(payload, dict) else None
            if not isinstance(model, str) or not model.strip():
                raise FlowScopeRefused("undeclared original model turn")
            models.append((number, model.strip()))
    run = args.implementer_flow_run
    issue, branch = str(args.issue), args.branch
    _flow_need(bool(re.fullmatch(r"[0-9a-f]{32}", run)), "unsupported flow run identity")
    _flow_need(
        bool(re.fullmatch(r"[1-9][0-9]*", issue)) and branch.startswith(f"issue-{issue}-"),
        "scope issue/branch identity disagrees",
    )
    root = historical_root if audit else Path(_flow_git("rev-parse", "--show-toplevel")).resolve()
    _flow_need(isinstance(root, Path) and root.is_absolute(), "missing absolute historical worktree identity")
    head = args.head if audit else _flow_git("rev-parse", "HEAD")
    if audit:
        _flow_need(_flow_git("rev-parse", f"{head}^{{commit}}") == head, "recorded head is unavailable")
    else:
        _flow_need(not args.head or args.head == head, "scoped head must be the actual current head")
        _flow_need(_flow_git("symbolic-ref", "--short", "HEAD") == branch, "actual branch disagrees with scope")
    commands = _flow_commands(records, branch, thread_id, root, audit=audit)
    starts = []
    clean = []
    mints = []
    begins = []
    approvals = []
    for command in commands:
        argv, cwd = _flow_argv(command)
        output = command["output"]
        creation = (
            bool(argv)
            and Path(argv[0]).name == "flow-start-resolve.sh"
            and len(argv) > 1
            and argv[1] == issue
            or isinstance(output, str)
            and "WT_CREATED=" in output
            and branch in output
        )
        if creation:
            _flow_need(
                argv and Path(argv[0]).name == "flow-start-resolve.sh" and len(argv) >= 2 and argv[1] == issue,
                "unsupported or contradictory creation call",
            )
            starts.append(command)
        if not argv or cwd is None:
            continue
        if _flow_path(cwd, audit=audit) != root:
            continue
        if argv == ["git", "status", "--short"] or argv == ["git", "status", "--porcelain"]:
            clean.append(command)
        if Path(argv[0]).name == "flow-plan-record.py" and len(argv) == 3 and argv[2] == issue:
            if argv[1] == "reconcile":
                mints.append(command)
            elif argv[1] == "begin-run":
                begins.append(command)
            elif argv[1] == "approve":
                approvals.append(command)
    _flow_need(len(starts) == 1, "missing, reused or conflicting fresh creation")
    start = starts[0]
    _flow_need(start["valid_execution"] and isinstance(start["output"], str), "incomplete creation execution")
    fields = _flow_fields(start["output"])
    _flow_need(
        start["valid_execution"]
        and fields.get("WT_CREATED") == "1"
        and fields.get("LANE") in ("fresh", "cross-repo")
        and fields.get("BRANCH") == branch
        and fields.get("WT_BASE") == "origin/main"
        and fields.get("WT_PATH")
        and _flow_path(fields["WT_PATH"], audit=audit) == root
        and fields.get("FLOW_START_RESOLVE_EXIT") == "0"
        and re.findall(r"^FLOW_START_RESOLVE: ok$", start["output"], re.M) == ["FLOW_START_RESOLVE: ok"],
        "creation is not a verified fresh worktree",
    )
    _flow_need(len(mints) == len(begins) == len(approvals) == 1, "missing or overlapping flow-run anchors")
    mint, begin, approval = mints[0], begins[0], approvals[0]

    def key(command: dict) -> tuple[int, int]:
        return command["line"], command["index"]

    _flow_need(key(start) < key(mint) < key(begin) < key(approval), "flow anchors are out of order")
    _flow_need(
        all(c["valid_execution"] for c in (start, mint, begin, approval)),
        "flow anchor events did not complete in a supported ordered invocation",
    )
    _flow_need(
        f"FLOW_PLAN_RUN: minted {run}\n" in mint["output"]
        and f"({run}) in docs/flow-runs/issue-{issue}.md" in begin["output"],
        "run mint/begin identity disagrees",
    )
    anchor_outputs = [
        (mint, rf"^FLOW_PLAN_RUN: minted {run}$"),
        (begin, rf"^FLOW_PLAN_RECORD: began run [1-9][0-9]* \({run}\) in docs/flow-runs/issue-{issue}\.md(?: - .*|)$"),
        (approval, r"^FLOW_PLAN_RECORD: baseline stamped [0-9a-f]{64}$"),
    ]
    output_positions = []
    for command, pattern in anchor_outputs:
        matches = list(re.finditer(pattern, command["output"], re.M))
        _flow_need(len(matches) == 1, "missing or ambiguous helper output anchor")
        output_positions.append((command["line"], matches[0].start()))
    _flow_need(
        output_positions == sorted(output_positions) and len(set(output_positions)) == 3,
        "helper output anchors are out of source order",
    )
    probes = [c for c in clean if key(start) < key(c) < key(begin)]
    _flow_need(all(c["valid_execution"] and c["output"] == "" for c in probes), "dirty initial Git-visible probe")
    cleanliness = "measured-clean" if probes else "unmeasured"
    digest = re.findall(r"FLOW_PLAN_RECORD: baseline stamped ([0-9a-f]{64})(?:\n|$)", approval["output"])
    _flow_need(len(digest) == 1, "missing or ambiguous approved-plan digest")
    record_text = _flow_git("show", f"{head}:docs/flow-runs/issue-{issue}.md", strip=False)
    marks = list(re.finditer(r"^<!-- flow-run n=[0-9]+ id=([0-9a-f]{32}) -->$", record_text, re.M))
    matching = [mark for mark in marks if mark.group(1) == run]
    _flow_need(len(matching) == 1, "approved plan has missing or overlapping run identity")
    mark = matching[0]
    later = [m.start() for m in marks if m.start() > mark.start()]
    run_text = record_text[mark.start() : min(later) if later else len(record_text)]
    approved = None
    prefix = ""
    for piece in run_text.splitlines(keepends=True):
        prefix += piece
        # flow-plan-record.section_digest hashes the run section with trailing
        # newlines removed, rather than the complete file's raw bytes.
        if hashlib.sha256(prefix.rstrip("\n").encode()).hexdigest() == digest[0]:
            approved = prefix
            break
    if approved is None:
        raise FlowScopeRefused("approved plan prefix differs from Git head")
    marker = re.findall(rf"<!-- flow-run n=([0-9]+) id={run} -->", approved)
    _flow_need(len(marker) == 1, "approved plan has missing or overlapping run identity")
    section = approved.split(f"id={run} -->", 1)[1]
    _flow_need(not re.search(r"<!-- flow-run ", section), "approved run is not the active final section")
    _flow_need(
        bool(re.search(rf"^- Issue:\s*#{issue}\s*$", section, re.M))
        and bool(re.search(r"^- Approval:\s*granted\s*$", section, re.M)),
        "approval/issue fields disagree",
    )
    bases = re.findall(r"^- Base SHA:\s*([0-9a-f]{40})\s*$", section, re.M)
    _flow_need(len(bases) == 1, "missing or ambiguous approved base")
    base = bases[0]
    initial = re.findall(r"^HEAD is now at ([0-9a-f]{7,40})\b", start["output"], re.M)
    _flow_need(
        len(initial) == 1
        and base.startswith(initial[0])
        and _flow_git("rev-parse", f"{initial[0]}^{{commit}}") == base,
        "fresh creation base disagrees",
    )
    _flow_git("merge-base", "--is-ancestor", base, head)
    origins = [
        (n, r["payload"].get("model"))
        for n, r in enumerate(records, 1)
        if r.get("type") == "turn_context"
        and isinstance(r.get("payload"), dict)
        and r["payload"].get("turn_id") == start["turn_id"]
        and n < start["line"]
    ]
    _flow_need(
        bool(origins) and len({model for _, model in origins}) == 1,
        "execution has no consistent originating model context",
    )
    origin = origins[0]
    included = [origin, *[row for row in models if row[0] > origin[0]]]
    _flow_need(len({model for _, model in included}) == 1, "model changes inside the derived flow span")

    def event_digest(command: dict) -> str:
        return hashlib.sha256((lines[command["line"] - 1] + "\n").encode()).hexdigest()

    proof = {
        "version": 1,
        "kind": "fresh-flow-run",
        "issue": issue,
        "run_id": run,
        "branch": branch,
        "base": base,
        "head": head,
        "approved_plan_sha256": digest[0],
        "rollout_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "rollout_bytes": len(text.encode("utf-8")),
        "snapshot_records": len(records),
        "start_line": origin[0],
        "creation_line": start["line"],
        "start_execution_id": start["call_id"],
        "creation_sha256": event_digest(start),
        "approval_sha256": event_digest(approval),
        "initial_cleanliness": cleanliness,
        "approval_execution": "unverified",
        "originating_turn_id": start["turn_id"],
        "clean_probe_sha256": event_digest(probes[0]) if probes else None,
        "included_model_contexts": len(included),
        "excluded_prefix_records": origin[0] - 1,
        "excluded_prefix_models": sorted({model for line, model in models if line < origin[0]}),
    }
    return included[0][1], proof


def _derive_reviewer_from_exec_log(
    exec_log: Path, sessions_dir: Path, role: str = "reviewer",
    implementer_set: bool = False,
) -> tuple[str | list[str] | None, dict | None, str | None]:
    """Derive the model behind one Codex exec stream from its own rollout.

    Returns `(model, evidence, error)`. `evidence` is the pointer a later
    reader needs to re-derive the model (issue #1269): the thread id this
    derivation was anchored on, and the rollout it read, relative to the
    sessions directory so the receipt does not carry a host's home path.

    `role` only names the stream in diagnostics. On the default direction the
    stream is the REVIEWER's; on a delegated lane (issue #1383) it is the
    IMPLEMENTER's - the same derivation, read from the other side.
    """
    try:
        exec_text = exec_log.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return None, None, f"cannot read {role} exec log {exec_log}: {exc}"
    records, error = _strict_records(exec_text)
    if error:
        return None, None, f"{role} exec log {exec_log}: {error}"
    thread_id, error = _codex_stream_thread(records)
    if error:
        return None, None, f"{role} exec log {exec_log}: {error}"
    return _derive_codex_from_thread(
        thread_id, sessions_dir, role, implementer_set=implementer_set
    )


def _derive_codex_from_thread(
    thread_id: str, sessions_dir: Path, role: str = "reviewer",
    flow_args: argparse.Namespace | None = None,
    implementer_set: bool = False,
) -> tuple[str | list[str] | None, dict | None, str | None]:
    """`codex/<model>` for one Codex thread, read from that thread's own rollout.

    Shared by the reviewer derivation (thread id read from an exec stream) and,
    since issue #1453, the implementer derivation inside a Codex session (thread
    id read from `$CODEX_THREAD_ID`, which Codex exports to every command it
    runs). One implementation, so the two sides cannot disagree about what a
    rollout says.
    """
    try:
        matches = sorted(
            path
            for path in sessions_dir.rglob("*.jsonl")
            if path.is_file() and path.name.endswith(f"{thread_id}.jsonl")
        )
    except OSError as exc:
        return None, None, f"cannot search Codex sessions directory {sessions_dir}: {exc}"
    if not matches:
        return None, None, (
            f"no rollout matching thread_id {thread_id!r} under Codex sessions "
            f"directory {sessions_dir}{_NO_ROLLOUT_HINT}"
        )
    if len(matches) > 1:
        # Mirrors _derive_implementer_from_session's equivalent refusal
        # (issue #1400, Nit Store #864 comment 5867878307): a thread id is a
        # UUID, so a real collision needs a copied or restored sessions
        # tree, but picking `matches[0]` silently would then name a
        # reviewer from an arbitrary one of the copies.
        return None, None, (
            f"multiple rollouts matching thread_id {thread_id!r} under Codex "
            f"sessions directory {sessions_dir}"
        )

    rollout = matches[0]
    try:
        rollout_text = rollout.read_bytes().decode("utf-8")
    except (OSError, UnicodeError) as exc:
        return None, None, f"cannot read matching rollout {rollout}: {exc}"
    records, error = _strict_records(rollout_text)
    if error:
        return None, None, f"unreadable matching rollout {rollout}: {error}"
    try:
        _codex_rollout_identity(records, thread_id)
    except EvidenceUnknown as exc:
        return None, None, str(exc)
    flow_scope = None
    if flow_args is not None:
        try:
            model, flow_scope = _flow_scope_model(rollout_text, thread_id, flow_args)
            reason = None
        except (FlowScopeRefused, OSError, subprocess.SubprocessError) as exc:
            return None, None, f"fresh-flow scope refused: {exc}"
    else:
        if implementer_set:
            models, reason = rollout_implementer_models(rollout_text)
            model = models
        else:
            model, reason = rollout_turn_model(rollout_text)
    if model is None:
        return None, None, f"{reason} in matching rollout {rollout}"
    evidence = {
        "thread_id": thread_id,
        "rollout": rollout.relative_to(sessions_dir).as_posix(),
    }
    if flow_scope is not None:
        evidence["flow_scope"] = flow_scope
    if isinstance(model, list):
        identities = [f"codex/{item}" for item in model]
        return identities[0] if len(identities) == 1 else identities, evidence, None
    return f"codex/{model}", evidence, None


def _mid_run_sandbox_failures(exec_text: str) -> tuple[int, int]:
    """Count `command_execution` items, and how many of those show the
    SANDBOXED EXEC PROCESS ITSELF failing to launch - never a command that
    ran and merely returned a non-zero exit (issue #1400, comment
    5858478984). Returns `(failures, examined)`.

    `exit_code: -1` paired with `status: "failed"` is codex's own signature
    for "could not create the exec process at all" (the shape of the real
    #1265/#836 incident recorded in docs/flow-runs/issue-1365.as-read.md and
    pinned across tests/test_delegated_run_check.py) - structurally different
    from `exit_code: 1, status: "failed"` on a `grep` that simply found
    nothing. The pre-run scope probe in `/codex:code_review` detects exactly
    this failure mode by trying to launch the SAME sandboxed exec machinery
    against one tracked file; this is that same test, re-applied to every
    command the reviewer actually ran, so a probe that passed before the
    review started is not trusted alone for its whole duration.

    `examined` is returned so a zero FAILURE count can be told apart from a
    zero POPULATION (counter-model review, codex gpt-6.1-sol): an exec log
    with no `command_execution` items at all offers no mid-run evidence
    either way, which is a materially weaker claim than "N commands
    launched and none failed" - `cmd_write` treats the two differently
    rather than letting an unexercised re-measurement read as a confirmed
    one.
    """
    failures = 0
    examined = 0
    for line in exec_text.split("\n"):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("type") != "item.completed":
            continue
        item = record.get("item")
        if not isinstance(item, dict) or item.get("type") != "command_execution":
            continue
        examined += 1
        if item.get("exit_code") == -1 and item.get("status") == "failed":
            failures += 1
    return failures, examined


def _plain_content_read(item: dict, line: str) -> bool:
    """Recognize simple successful displays that can print whole diagnostics.

    Stay narrow: a pipeline, expansion or second command can mask a real
    read failure. Never infer success for those from the final exit code.
    """
    command = item.get("command")
    if item.get("exit_code") != 0 or not isinstance(command, str):
        return False
    try:
        argv = shlex.split(command)
        if len(argv) == 3 and Path(argv[0]).name in ("bash", "sh") and argv[1] in ("-lc", "-c"):
            command = argv[2]
    except ValueError:
        return False
    if re.fullmatch(r"git log(?: [\w./%=,:@ -]+)?", command):
        # Git itself can print a warning while still returning success.
        return not line.startswith(("warning:", "error:", "fatal:"))
    return bool(re.fullmatch(r"(?:cat|sed -n [0-9,]+p) [\w./ -]+", command))


def _checkout_read_denial(line: str, root: Path) -> bool:
    match = _READ_DIAGNOSTIC.fullmatch(line)
    if not match:
        return False
    target = match["git_path"] or match["path"] or match["python_path"]
    # Unknown utility wording can precede an absolute operand. Attribute the
    # operand itself, including its closing quote, before testing ownership.
    operand = re.search(r"""\s(['"`]?)(/.*)""", target)
    if not target.startswith(("/", "'", '"', "`")):
        if operand:
            target = operand[1] + operand[2]
        elif ": " in target:
            # Recognize explicit relative operands after an unknown prefix.
            # Do not anchor diagnostic wording itself in the checkout.
            candidate = target.rsplit(": ", 1)[1]
            if candidate.startswith(("./", "../", "'", '"', "`")):
                target = candidate
    if (target[0], target[-1]) in (("'", "'"), ('"', '"'), ("`", "'")):
        target = target[1:-1]
    # Lexical ownership: the named entry may be unreadable or a symlink.
    # Do not probe the filesystem using paths printed by the reviewer.
    return bool(target) and Path(os.path.abspath(target)).is_relative_to(root)


def _mid_run_read_denials(exec_text: str) -> int:
    """Count commands with a read diagnostic naming a path in this checkout.

    Codex combines stdout and stderr. Outside simple displays, treat an
    entire diagnostic conservatively even if it might be printed content.
    """
    cwd = Path.cwd()
    root = next((p for p in (cwd, *cwd.parents) if (p / ".git").exists()), cwd)
    denials = 0
    for line in exec_text.split("\n"):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("type") != "item.completed":
            continue
        item = record.get("item")
        if not isinstance(item, dict) or item.get("type") != "command_execution":
            continue
        # EXIT 0 IS NOT EXCLUDED (counter-model review): `cat denied; echo done`
        # prints the denial and exits 0 because its LAST command succeeded. Only
        # a launch failure (-1, counted by _mid_run_sandbox_failures) or an item
        # that never finished (None) is skipped here.
        if item.get("exit_code") in (-1, None):
            continue
        output = item.get("aggregated_output")
        if isinstance(output, str) and any(
            _checkout_read_denial(line, root) and not _plain_content_read(item, line)
            for line in output.splitlines()
        ):
            denials += 1
    return denials


def _evidence_error(exc: Exception) -> None:
    verdict = "REFUSED" if isinstance(exc, EvidenceRefused) else "UNKNOWN"
    print(f"COUNTER_MODEL_EVIDENCE: {verdict} - {_single_line_status(exc)}", file=sys.stderr)


def _codex_stream_thread(records: list[dict]) -> tuple[str | None, str | None]:
    ids = [r.get("thread_id") for r in records if r.get("type") == "thread.started"]
    if not ids:
        return None, "contains no thread_id from a thread.started event"
    if len(ids) != 1 or not isinstance(ids[0], str) or not ids[0].strip():
        return None, "requires one unambiguous thread.started event"
    runtime, error = _stream_harness(records)
    if error or runtime != "codex":
        return None, error or "not a Codex stream"
    return ids[0], None


# Receiver for Kyle #2863. Independently reviewed consumer pins, never values
# selected by supplied JSON. Keep both during the #2019 producer transition;
# remove the old seal separately after Kyle's owner-approved CPP pin moves.
FACTS_READER_SHA256S = frozenset({
    "fc833b792ba5ab3d5c7ddaf6b148172f0105c128cde57bd66fc3534e1b33acee",  # d32ddc7c
    "be60d8e4b49f91ef34cdc4caad5b503521ceedfed7f98cbb650d0bf9f851dbf3",  # afe559e7
    "65023deb0193ec925afeef9826e084b4ebc28316d0138fc55fa8f3636fc60140",  # #3001 PR-1
})
# #2235 (same warn-not-refuse policy as #2220): CPP's own constant naming
# codex-cli versions with a committed upstream core/ORM capture corpus. This is
# EVIDENCE, never a gate, and is never supplied by the reviewed checkout or packet.
FACTS_MEASURED_CLI_VERSIONS: frozenset[str] = frozenset({"0.167.1"})
# Historical pre-#2235 writers only accepted 0.167.1, so the 6-key
# implementer_evidence compatibility shape is restricted to that version alone
# even if FACTS_MEASURED_CLI_VERSIONS grows later.
_FACTS_LEGACY_6KEY_CLI_VERSIONS: frozenset[str] = frozenset({"0.167.1"})
_FACTS_CLI_VERSION_MAX_LEN = 64
_FACTS_CLI_VERSION_RE = re.compile(
    r"\A[0-9]{1,8}(?:\.[0-9]{1,8}){1,3}"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?\Z"
)
FACTS_MAX_BYTES = 256 * 1024
FACTS_FETCH_TIMEOUT = 15.0
# #2028: Kyle core/codex_model_choices.json at main commit 9f9c32879f0523b70f12a8f0c4a644639bbd83a7.
CODEX_MODEL_PROJECTION_SHA256: str | None = "5163b209961457152ea801a3c399de5bcf99288a13648d3fc15e38db4f052903"
CODEX_MODEL_PROJECTION_MAX_BYTES = 256 * 1024
CODEX_MODEL_PROJECTION_REFUSAL = "codex_model_projection_mismatch"
CODEX_MODEL_PROJECTION_ROOT = Path(__file__).resolve().parents[1]
CODEX_MODEL_PROJECTION_PATH = CODEX_MODEL_PROJECTION_ROOT / "scripts" / "counter-model-codex-projection.json"
COUNTER_MODEL_LIB_ROOT = Path(__file__).resolve().parents[1]
COUNTER_MODEL_LIB_MANIFEST = COUNTER_MODEL_LIB_ROOT / "lib" / "counter_model" / "MANIFEST.sha256"
FACTS_RECORDS = {
    "session_meta", "turn_context", "response_item", "world_state", "token_usage_record",
    "compacted", "event_msg", "dynamic_tools_updated", "inter_agent_communication",
    "inter_agent_communication_metadata", "security_risk_score", "realtime_item", "retained_context",
}


def is_facts_cli_version(value: object) -> bool:
    """Return True iff value is a bounded ASCII codex-cli version token."""
    return (
        isinstance(value, str)
        and len(value) <= _FACTS_CLI_VERSION_MAX_LEN
        and bool(_FACTS_CLI_VERSION_RE.fullmatch(value))
    )


def facts_cli_version_is_measured(version: object) -> bool:
    """Whether version is in CPP's FACTS_MEASURED_CLI_VERSIONS evidence set (#2235)."""
    return is_facts_cli_version(version) and version in FACTS_MEASURED_CLI_VERSIONS


def _facts_unmeasured_warning(cli_version: str) -> str:
    """Format one sanitized stderr-only warning line for an unmeasured codex-cli version."""
    _facts_require(is_facts_cli_version(cli_version))
    measured = ", ".join(sorted(FACTS_MEASURED_CLI_VERSIONS))
    return _single_line_status(
        f"COUNTER_MODEL_FACTS_WARNING: codex cli_version {cli_version!r} is not in "
        f"measured versions ({measured}); accepting unmeasured CLI "
        "(the measured set is evidence, not a gate)"
    )


def _facts_require(ok: bool, reason: str = "facts do not match the closed schema") -> None:
    if not ok:
        # Never interpolate a supplied value, unknown key or parser exception.
        raise EvidenceRefused(reason)


def _facts_closed(value: object, keys: tuple[str, ...]) -> dict:
    if not isinstance(value, dict) or set(value) != set(keys):
        raise EvidenceRefused("facts do not match the closed schema")
    return value


def _facts_integer(value: object, minimum: int = 0, maximum: int = 2 ** 63 - 1) -> bool:
    return type(value) is int and minimum <= value <= maximum


def _facts_uuid(value: object) -> None:
    _facts_require(isinstance(value, str))
    try:
        _facts_require(isinstance(value, str) and str(uuid.UUID(value)) == value)
    except (ValueError, TypeError, AttributeError):
        raise EvidenceRefused("facts do not match the closed schema") from None


def _facts_stamp(value: object) -> datetime:
    if not isinstance(value, str) or len(value) > 32 or not value.endswith("Z"):
        raise EvidenceRefused("facts do not match the closed schema")
    try:
        parsed = datetime.fromisoformat(value)
        _facts_require(parsed.utcoffset() == timezone.utc.utcoffset(None)
                       and parsed.isoformat().replace("+00:00", "Z") == value)
        return parsed
    except (ValueError, OverflowError):
        raise EvidenceRefused("facts do not match the closed schema") from None


def _codex_model_projection() -> dict[str, frozenset[str]]:
    """Read the sealed Kyle data beside this writer, including in a plain clone."""
    reason = CODEX_MODEL_PROJECTION_REFUSAL
    expected = CODEX_MODEL_PROJECTION_SHA256
    _facts_require(isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected) is not None, reason)
    try:
        with CODEX_MODEL_PROJECTION_PATH.open("rb") as stream:
            raw = stream.read(CODEX_MODEL_PROJECTION_MAX_BYTES + 1)
    except OSError:
        raise EvidenceUnknown("codex_model_projection_unavailable") from None
    _facts_require(len(raw) <= CODEX_MODEL_PROJECTION_MAX_BYTES, reason)
    _facts_require(hashlib.sha256(raw).hexdigest() == expected, reason)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_facts_pairs)
    except (ValueError, RecursionError):
        # Keep parser diagnostics out of receipt output.
        raise EvidenceRefused(reason) from None
    _facts_require(isinstance(data, dict) and set(data) == {"schema_version", "model_efforts"}, reason)
    _facts_require(type(data["schema_version"]) is int and data["schema_version"] == 1, reason)
    rows = data["model_efforts"]
    _facts_require(isinstance(rows, dict) and bool(rows), reason)
    policy = {}
    for model, efforts in rows.items():
        _facts_require(re.fullmatch(r"[!-~]{1,128}", model) is not None, reason)
        _facts_require(isinstance(efforts, list) and all(
            isinstance(effort, str) and effort in ("low", "medium", "high", "xhigh", "max", "ultra")
            for effort in efforts
        ), reason)
        _facts_require(efforts == sorted(set(efforts)), reason)
        policy[model] = frozenset(efforts)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"
    _facts_require(raw == canonical, reason)
    return policy


def rollout_facts_models(value: object, expected_head: object) -> list[str]:
    """Check derived metadata; a successful return establishes NO server origin."""
    if isinstance(value, dict) and value.get("outcome") == "unknown":
        _facts_closed(value, ("outcome", "reason", "evidence_id", "envelope", "envelope_sha256", "error", "kind"))
        _facts_require(value["error"] == "rollout attribution incomplete" and value["kind"] == "unavailable")
        raise EvidenceUnknown("facts attribution is unavailable")
    packet = _facts_closed(value, ("outcome", "reason", "evidence_id", "envelope", "envelope_sha256"))
    _facts_require(packet["outcome"] == "available" and packet["reason"] is None)
    envelope = _facts_closed(packet["envelope"], (
        "version", "evidence_id", "observed_at", "caller_session_id", "target_session_id",
        "target_managed_session_id", "target_run_id", "environment", "generation", "root",
        "root_revision", "source_trust", "observation",
    ))
    _facts_require(type(envelope["version"]) is int and envelope["version"] == 1)
    _facts_uuid(envelope["evidence_id"])
    _facts_require(packet["evidence_id"] == envelope["evidence_id"])
    _facts_stamp(envelope["observed_at"])
    for key in ("caller_session_id", "target_session_id", "target_managed_session_id", "generation", "root_revision"):
        _facts_require(_facts_integer(envelope[key], minimum=1))
    _facts_require(envelope["target_run_id"] is None or _facts_integer(envelope["target_run_id"], minimum=1))
    _facts_require(envelope["environment"] in ("dev", "prod", "test"))
    _facts_require(envelope["source_trust"] == "session_writable")
    _facts_uuid(envelope["root"])
    observation = _facts_closed(envelope["observation"], (
        "version", "outcome", "reason", "session_id", "generation", "root", "root_revision", "sha", "facts",
    ))
    _facts_require(type(observation["version"]) is int and observation["version"] == 1)
    _facts_require(observation["outcome"] == "available" and observation["reason"] is None)
    for outer, inner in (("target_managed_session_id", "session_id"), ("generation", "generation"),
                         ("root", "root"), ("root_revision", "root_revision")):
        _facts_require(type(observation[inner]) is type(envelope[outer]) and observation[inner] == envelope[outer])
    _facts_require(isinstance(expected_head, str) and bool(re.fullmatch(r"[0-9a-f]{40}", expected_head))
                   and observation["sha"] == expected_head, "reviewed SHA binding mismatch")
    facts = _facts_closed(observation["facts"], (
        "schema", "availability", "reason", "session_id", "cli_version", "reader_version", "reader_sha256",
        "record_counts", "unknown_records", "turns", "attribution_complete", "sha", "sha_count", "sha_present",
        "time_bounds", "source",
    ))
    _facts_require(type(facts["schema"]) is int and facts["schema"] == 1
                   and type(facts["reader_version"]) is int and facts["reader_version"] == 1)
    _facts_require(facts["availability"] == "available" and facts["reason"] is None
                   and facts["attribution_complete"] is True and facts["session_id"] == envelope["root"])
    _facts_require(is_facts_cli_version(facts["cli_version"])
                   and isinstance(facts["reader_sha256"], str)
                   and facts["reader_sha256"] in FACTS_READER_SHA256S)
    _facts_require(facts["sha"] == expected_head, "reviewed SHA binding mismatch")
    counts = facts["record_counts"]
    _facts_require(isinstance(counts, dict) and set(counts) <= FACTS_RECORDS | {"unknown"})
    _facts_require(all(_facts_integer(count, maximum=200_000) for count in counts.values())
                   and 0 < sum(counts.values()) <= 200_000 and counts.get("unknown", 0) == 0)
    _facts_require(type(facts["unknown_records"]) is int and facts["unknown_records"] == 0)
    turns = facts["turns"]
    _facts_require(isinstance(turns, list) and 0 < len(turns) <= 4096)
    turn_models = []
    for index, value in enumerate(turns):
        turn = _facts_closed(value, ("index", "model", "effort"))
        _facts_require(type(turn["index"]) is int and turn["index"] == index)
        model, effort = turn["model"], turn["effort"]
        _facts_require(isinstance(model, str) and (effort is None or isinstance(effort, str)))
        turn_models.append((model, effort))
    _facts_require(counts.get("session_meta") == 1 and counts.get("turn_context") == len(turns))
    source = _facts_closed(facts["source"], ("bytes", "sha256", "complete_prefix"))
    _facts_require(_facts_integer(source["bytes"], minimum=1, maximum=256 * 1024 * 1024)
                   and isinstance(source["sha256"], str) and bool(re.fullmatch(r"[0-9a-f]{64}", source["sha256"]))
                   and source["complete_prefix"] is True)
    _facts_require(_facts_integer(facts["sha_count"], maximum=source["bytes"] // 40))
    _facts_require(type(facts["sha_present"]) is bool and facts["sha_present"] == (facts["sha_count"] > 0))
    _facts_require(facts["sha_count"] > 0, "reviewed SHA has no occurrences")
    bounds = _facts_closed(facts["time_bounds"], ("first", "last"))
    _facts_require(_facts_stamp(bounds["first"]) <= _facts_stamp(bounds["last"]))
    digest = hashlib.sha256(json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    _facts_require(packet["envelope_sha256"] == digest, "facts envelope digest mismatch")
    model_efforts = _codex_model_projection()
    for model, effort in turn_models:
        _facts_require(model in model_efforts, "codex_model_not_projected")
        _facts_require(effort is None or effort in model_efforts[model], "codex_effort_not_projected")
    return sorted({f"codex/{model}" for model, _ in turn_models})


def verify_rollout_facts_origin(evidence: dict) -> None:
    """WRITE only: compare the immutable record using the reviewer's session auth.

    The closed metadata and a local hash cannot establish server origin. There
    is no proxy, credential discovery, redirect, cache or hash-only fallback.
    Offline validation deliberately does NOT call this function (owner option A).
    """
    base, session_id, token = (os.environ.get(key, "") for key in (
        "KYLE_SUBSTRATE", "KYLE_SESSION_ID", "KYLE_MCP_TOKEN",
    ))
    if not all((base, session_id, token)):
        raise EvidenceUnknown("reviewer session authentication is unavailable for immutable evidence fetch")
    connection: http.client.HTTPConnection | None = None
    try:
        origin = urlsplit(base)
        _facts_require(origin.scheme in ("http", "https") and bool(origin.hostname)
                       and origin.path in ("", "/") and not origin.query and not origin.fragment
                       and origin.username is None and origin.password is None,
                       "reviewer session origin is not a configured HTTP origin")
        _facts_require(bool(re.fullmatch(r"[1-9][0-9]*", session_id)) and int(session_id) <= 2 ** 63 - 1,
                       "reviewer session identity is invalid")
        packet = evidence["observation"]
        ident = packet["evidence_id"]
        _facts_uuid(ident)
        deadline = time.monotonic() + FACTS_FETCH_TIMEOUT
        # http.client connects directly to this configured origin. Unlike a
        # default urllib opener it neither discovers proxies nor follows 3xx.
        connection_type = http.client.HTTPSConnection if origin.scheme == "https" else http.client.HTTPConnection
        host = origin.hostname
        if host is None:
            raise EvidenceRefused("reviewer session origin is not a configured HTTP origin")
        connection = connection_type(host, origin.port, timeout=FACTS_FETCH_TIMEOUT)
        connection.set_debuglevel(0)
        connection.request("GET", f"/api/rollout-facts-evidence/{ident}/", headers={
            "Authorization": "Bearer " + token, "X-Kyle-Session-Id": session_id,
            "Accept": "application/json", "Cache-Control": "no-cache",
        })
        transport_socket = connection.sock

        def remaining_budget() -> None:
            remaining = deadline - time.monotonic()
            _facts_require(remaining > 0, "immutable evidence fetch exceeded its deadline")
            if transport_socket is not None:
                transport_socket.settimeout(remaining)

        remaining_budget()
        with connection.getresponse() as response:
            _facts_require(response.status == 200, f"immutable evidence fetch failed (HTTP {response.status})")
            content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            _facts_require(content_type == "application/json",
                           "immutable evidence response is not JSON")
            length = response.getheader("Content-Length")
            if length is not None:
                _facts_require(bool(re.fullmatch(r"[0-9]+", length)) and int(length) <= FACTS_MAX_BYTES,
                               "immutable evidence response exceeds the bounded reply size")
            chunks: list[bytes] = []
            total = 0
            while True:
                remaining_budget()
                block = response.read1(min(64 * 1024, FACTS_MAX_BYTES + 1 - total))
                total += len(block)
                _facts_require(total <= FACTS_MAX_BYTES, "immutable evidence response exceeds the bounded reply size")
                chunks.append(block)
                if not block or response.isclosed():
                    break
            _facts_require(time.monotonic() < deadline, "immutable evidence fetch exceeded its deadline")
        try:
            fetched = json.loads(b"".join(chunks), object_pairs_hook=_facts_pairs)
        except EvidenceRefused:
            raise
        except (ValueError, UnicodeError, RecursionError):
            raise EvidenceRefused("immutable evidence response is not bounded JSON") from None
        keys = ("evidence_id", "envelope", "envelope_sha256")
        record = _facts_closed(fetched, keys)
        retained = {key: packet[key] for key in keys}
        # Canonical JSON also distinguishes numeric/boolean types; Python
        # equality alone would consider 1 and True equal inside nested objects.
        _facts_require(json.dumps(record, sort_keys=True, separators=(",", ":"))
                       == json.dumps(retained, sort_keys=True, separators=(",", ":")),
                       "immutable evidence record mismatch")
    except (EvidenceUnknown, EvidenceRefused):
        raise
    except (OSError, ValueError, UnicodeError, RecursionError, http.client.HTTPException):
        # No URL, token, headers, exception detail or server body is disclosed.
        raise EvidenceRefused("immutable evidence fetch failed") from None
    finally:
        if connection is not None:
            connection.close()


def _facts_pairs(pairs: list[tuple[str, object]]) -> dict:
    value: dict = {}
    for key, item in pairs:
        _facts_require(key not in value, "duplicate JSON key in facts")
        value[key] = item
    return value


def _read_implementer_facts(path: Path, head: str) -> tuple[list[str], dict]:
    with path.open("rb") as stream:
        raw = stream.read(FACTS_MAX_BYTES + 1)
    _facts_require(len(raw) <= FACTS_MAX_BYTES, "facts document exceeds the bounded reply size")
    try:
        packet = json.loads(raw, object_pairs_hook=_facts_pairs)
    except EvidenceRefused:
        raise
    except (ValueError, UnicodeError, RecursionError):
        raise EvidenceRefused("facts are not unambiguous bounded JSON") from None
    models = rollout_facts_models(packet, head)
    cli_version = packet["envelope"]["observation"]["facts"]["cli_version"]
    cli_version_measured = facts_cli_version_is_measured(cli_version)
    evidence = {
        "kind": "rollout_facts", "runtime": "codex", "models": models, "facts_file": path.name,
        "cli_version": cli_version, "cli_version_measured": cli_version_measured,
        "observation": packet, "sources": [{"path": path.name, "sha256": hashlib.sha256(raw).hexdigest(),
                                             "bytes": len(raw), "format": "kyle-rollout-facts-v1"}],
    }
    verify_rollout_facts_origin(evidence)
    return models, evidence


def _validate_facts_evidence(evidence: dict, head: object, identities: list) -> None:
    base_keys = ("kind", "runtime", "models", "facts_file", "observation", "sources")
    versioned_keys = (
        "kind", "runtime", "models", "facts_file",
        "cli_version", "cli_version_measured", "observation", "sources",
    )
    if not isinstance(evidence, dict) or set(evidence) not in (set(base_keys), set(versioned_keys)):
        raise EvidenceRefused("facts do not match the closed schema")
    _facts_require(evidence["kind"] == "rollout_facts" and evidence["runtime"] == "codex")
    models = rollout_facts_models(evidence["observation"], head)
    _facts_require(models == identities and evidence["models"] == identities)
    obs_cli_version = evidence["observation"]["envelope"]["observation"]["facts"]["cli_version"]
    if "cli_version" in evidence:
        _facts_require(
            isinstance(evidence["cli_version"], str) and evidence["cli_version"] == obs_cli_version,
            "facts cli_version disagrees with retained observation",
        )
        measured_flag = evidence["cli_version_measured"]
        _facts_require(type(measured_flag) is bool, "facts cli_version_measured must be a boolean")
        if measured_flag is True:
            _facts_require(
                facts_cli_version_is_measured(obs_cli_version),
                "facts cli_version_measured cannot be true for an unmeasured CLI version",
            )
    else:
        _facts_require(
            obs_cli_version in _FACTS_LEGACY_6KEY_CLI_VERSIONS,
            "facts implementer_evidence requires cli_version and cli_version_measured",
        )
    sources = evidence["sources"]
    _facts_require(isinstance(sources, list) and len(sources) == 1)
    source = _facts_closed(sources[0], ("path", "sha256", "bytes", "format"))
    path = source["path"]
    _facts_require(isinstance(path, str) and bool(path) and not Path(path).is_absolute()
                   and ".." not in Path(path).parts and evidence["facts_file"] == path)
    _facts_require(source["format"] == "kyle-rollout-facts-v1"
                   and isinstance(source["sha256"], str) and bool(re.fullmatch(r"[0-9a-f]{64}", source["sha256"]))
                   and _facts_integer(source["bytes"], minimum=1, maximum=FACTS_MAX_BYTES))
    # CI and standalone validation are intentionally offline. Shape and digest
    # checks cannot re-authenticate this record; the writer must fetch it above.


def _copilot_library():
    # Lazy so historical/native receipts remain readable without this optional
    # new adapter's library. The installed bundle must carry its paired lib/.
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    import lib.copilot as copilot
    return copilot


def _valid_relative_posix_cwd(value: object) -> bool:
    """Bounded relative POSIX worktree path (no leading '/', no '..', no backslashes or drive letters)."""
    if not isinstance(value, str) or not value:
        return False
    if value == ".":
        return True
    if value.startswith("/") or "\\" in value or ":" in value or "\x00" in value:
        return False
    parts = value.split("/")
    return all(bool(p) and p not in (".", "..") for p in parts)


def _gateway_implementer_checkout_binding(
    args: argparse.Namespace, packet: dict,
) -> tuple[str, str, str]:
    """Bind a copilot-exec/1 implementer packet to the implementing git worktree and artifact tree."""
    top = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        text=True, capture_output=True, check=False,
    )
    if top.returncode != 0 or not top.stdout.strip():
        raise EvidenceRefused("gateway implementer receipt requires a git checkout")
    try:
        checkout_root = Path(top.stdout.strip()).resolve(strict=True)
    except (RuntimeError, OSError) as exc:
        raise EvidenceRefused("implementing checkout root could not be resolved") from exc

    receipt_dir = getattr(args, "dir", None)
    if receipt_dir:
        dir_path = Path(receipt_dir)
        probe_dir = dir_path if dir_path.is_dir() else dir_path.parent
        if probe_dir.is_dir():
            dir_top = subprocess.run(
                ["git", "-C", str(probe_dir), "rev-parse", "--show-toplevel"],
                text=True, capture_output=True, check=False,
            )
            if dir_top.returncode == 0 and dir_top.stdout.strip():
                try:
                    if Path(dir_top.stdout.strip()).resolve(strict=True) != checkout_root:
                        raise EvidenceRefused(
                            "gateway implementer receipt directory disagrees with implementing checkout"
                        )
                except (RuntimeError, OSError) as exc:
                    raise EvidenceRefused("receipt directory checkout could not be resolved") from exc

    raw_cwd = packet.get("cwd")
    if not isinstance(raw_cwd, str) or not raw_cwd or not Path(raw_cwd).is_absolute():
        raise EvidenceRefused("gateway exec packet requires an absolute cwd")
    try:
        packet_cwd = Path(raw_cwd).resolve(strict=True)
    except (RuntimeError, OSError) as exc:
        raise EvidenceRefused("gateway exec packet cwd does not exist or could not be resolved") from exc
    if not packet_cwd.is_dir():
        raise EvidenceRefused("gateway exec packet cwd must be an existing directory")
    if not packet_cwd.is_relative_to(checkout_root):
        raise EvidenceRefused("gateway exec packet cwd is outside the implementing checkout")
    in_wt = subprocess.run(
        ["git", "-C", str(packet_cwd), "rev-parse", "--is-inside-work-tree"],
        text=True, capture_output=True, check=False,
    )
    if in_wt.returncode != 0 or in_wt.stdout.strip() != "true":
        raise EvidenceRefused("gateway exec packet cwd is not inside a git worktree")
    cwd_top = subprocess.run(
        ["git", "-C", str(packet_cwd), "rev-parse", "--show-toplevel"],
        text=True, capture_output=True, check=False,
    )
    if cwd_top.returncode != 0 or not cwd_top.stdout.strip():
        raise EvidenceRefused("gateway exec packet cwd does not belong to this git checkout")
    try:
        if Path(cwd_top.stdout.strip()).resolve(strict=True) != checkout_root:
            raise EvidenceRefused("gateway exec packet cwd belongs to a different git checkout")
    except (RuntimeError, OSError) as exc:
        raise EvidenceRefused("gateway exec packet checkout root could not be resolved") from exc

    source = packet.get("source")
    if not isinstance(source, dict):
        raise EvidenceRefused("gateway exec packet is missing git source binding")
    src_root = source.get("root")
    head_before = source.get("head_before")
    tree_after = source.get("tree_after")
    if not isinstance(src_root, str) or not src_root or not Path(src_root).is_absolute():
        raise EvidenceRefused("gateway exec packet source root is missing or invalid")
    try:
        if Path(src_root).resolve(strict=False) != checkout_root:
            raise EvidenceRefused("gateway exec packet source root disagrees with implementing checkout")
    except (RuntimeError, OSError) as exc:
        raise EvidenceRefused("gateway exec packet source root could not be resolved") from exc
    if not isinstance(head_before, str) or not re.fullmatch(r"[0-9a-f]{40}", head_before):
        raise EvidenceRefused("gateway exec packet source head_before is missing or invalid")
    if not isinstance(tree_after, str) or not re.fullmatch(r"[0-9a-f]{40}", tree_after):
        raise EvidenceRefused("gateway exec packet source tree_after is missing or invalid")

    target_head = getattr(args, "head", None) or "HEAD"
    if not isinstance(target_head, str) or target_head.startswith("-"):
        raise EvidenceRefused("reviewed head is invalid")
    anc = subprocess.run(
        ["git", "-C", str(checkout_root), "merge-base", "--is-ancestor", "--", head_before, target_head],
        text=True, capture_output=True, check=False,
    )
    if anc.returncode != 0:
        raise EvidenceRefused("gateway exec packet head_before is not an ancestor of the reviewed commit")
    target_tree = subprocess.run(
        ["git", "-C", str(checkout_root), "rev-parse", "--verify", f"{target_head}^{{tree}}"],
        text=True, capture_output=True, check=False,
    )
    if target_tree.returncode != 0 or target_tree.stdout.strip() != tree_after:
        raise EvidenceRefused("gateway exec packet tree_after disagrees with the reviewed commit tree")

    cwd_rel = packet_cwd.relative_to(checkout_root).as_posix()
    if not _valid_relative_posix_cwd(cwd_rel):
        raise EvidenceRefused("gateway exec packet relative cwd is invalid")
    return cwd_rel, head_before, tree_after


def _gateway_adapter(
    args: argparse.Namespace, path: Path, *, role: str = "reviewer",
) -> tuple[list[str], dict, list[dict]]:
    """#2036/#2065 own-key endpoint; committed producer qualification is pending."""
    copilot = _copilot_library()
    raw = path.read_bytes()
    if len(raw) > 16 * 1024 * 1024:
        raise EvidenceUnknown("gateway run packet exceeds its size budget")
    try:
        packet = copilot.strict_json_loads(raw, context="gateway run packet")
    except copilot.CopilotUnavailable as exc:
        raise EvidenceUnknown("gateway run packet is malformed or exceeds safety limits") from exc
    if not isinstance(packet, dict):
        raise EvidenceUnknown("gateway run packet must be a JSON object")
    expected_verb = "code-review" if role == "reviewer" else "exec"
    try:
        raw_run_id = packet.get("run_id")
        if not isinstance(raw_run_id, str):
            raise EvidenceUnknown(f"gateway {role} requires a canonical run id and {expected_verb} packet")
        run_id = str(uuid.UUID(raw_run_id))
        if (run_id != raw_run_id or packet.get("verb") != expected_verb
                or type(packet.get("version")) is not int or packet["version"] != 1):
            raise EvidenceUnknown(f"gateway {role} requires a canonical run id and {expected_verb} packet")
        if role == "implementer" and packet.get("schema") != "copilot-exec/1":
            raise EvidenceUnknown("gateway implementer requires a copilot-exec/1 packet")
        identity = copilot.gateway_identity(packet["gateway_evidence"], run_id, packet["requested_model"],
                                           packet["gateway_status_before"])
        if role == "implementer" and packet.get("identity") != identity:
            raise EvidenceRefused("gateway exec packet identity disagrees with authenticated gateway record")
        # Authoritative at WRITE only. Retained validation is structural and
        # never claims to authenticate a hand-written or modified receipt.
        live = copilot.gateway_json(dict(os.environ), "/v1/receipts/" + run_id)
        if not copilot.same_json(live, packet["gateway_evidence"]):
            raise EvidenceRefused("gateway run evidence differs from its authenticated record")
        raw_records = packet.get("records")
        if not isinstance(raw_records, list) or not raw_records or not all(isinstance(r, dict) for r in raw_records):
            raise EvidenceUnknown("gateway run packet records are missing or malformed")
        try:
            stream_text = "\n".join(json.dumps(record) for record in raw_records)
        except (TypeError, ValueError, RecursionError) as exc:
            raise EvidenceUnknown("gateway run packet records could not be serialized") from exc
        if role == "reviewer":
            answer, records = copilot.parse_child_stream(stream_text, run_id)
            if answer != packet.get("answer"):
                raise EvidenceRefused("gateway review answer disagrees with its retained child stream")
        else:
            answer, records, tools = copilot.parse_exec_stream(stream_text, run_id)
            if answer != packet.get("answer") or tools != packet.get("tools"):
                raise EvidenceRefused("gateway exec output disagrees with its retained child stream")
    except copilot.CopilotUnavailable as exc:
        raise EvidenceUnknown("upstream identity unavailable; no receipt claimed") from exc
    source = {"path": path.name, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
    evidence = {
        "runtime": "claude", "kind": "gateway_log", "session_id": run_id,
        "gateway_log": path.name, "models": [identity], "sources": [source],
        "gateway_evidence": packet["gateway_evidence"], "gateway_status_before": packet["gateway_status_before"],
        "requested_model": packet["requested_model"],
    }
    if role == "reviewer":
        args.gateway_review_packet = packet
        evidence["snapshot_sha256"] = packet["snapshot_sha256"]
    else:
        cwd_rel, head_before, tree_after = _gateway_implementer_checkout_binding(args, packet)
        evidence["verb"] = "exec"
        evidence["cwd_rel"] = cwd_rel
        evidence["head_before"] = head_before
        evidence["tree_after"] = tree_after
    return [identity], evidence, records


def _adapter_registry() -> AdapterRegistry:
    """Built-in runtime-evidence adapter registry (Claude and Codex; #1929)."""
    return build_default_registry(
        codex_implementer_models=rollout_implementer_models,
        codex_reviewer_model=rollout_turn_model,
        codex_flow_scope_model=_flow_scope_model,
    )


def _adapter(args: argparse.Namespace, role: str) -> tuple[list[str], dict, list[dict]]:
    """Role-neutral evidence selection. No adapter accepts a model argument."""
    registry = _adapter_registry()
    selector_order = tuple(dict.fromkeys((
        "thread_id",
        "rollout",
        "session_id",
        "exec_log",
        "facts",
        "gateway_log",
        *sorted(registry.selector_kinds()),
    )))
    selectors = [(kind, getattr(args, f"{role}_{kind}", None)) for kind in selector_order]
    selected: list[tuple[str, object]] = []
    for kind, value in selectors:
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            # Built-in shell wrappers pass `--implementer-session-id ""` when the env var is empty (#1472).
            if role == "implementer" and kind in ("session_id", "thread_id"):
                continue
            raise EvidenceUnknown(f"{role} evidence selector {kind!r} must be non-empty")
        selected.append((kind, value))
    agy_pkt = (
        getattr(args, "reviewer_agy_packet", None)
        if role == "reviewer"
        else getattr(args, "implementer_agy_packet", None)
    )
    claude_pkt = getattr(args, "reviewer_claude_packet", None) if role == "reviewer" else None
    if agy_pkt is not None and claude_pkt is not None:
        raise EvidenceRefused(f"{role} cannot combine AGY and Claude run packets")
    expected_head: str | None = None
    expected_patch_sha: str | None = None
    if agy_pkt is not None or claude_pkt is not None:
        explicit_head = getattr(args, "head", None)
        derived_head, _ = _derive_head(explicit_head)
        expected_head = derived_head if isinstance(derived_head, str) and derived_head.strip() else None
        if role == "reviewer" and expected_head is not None:
            review_base = getattr(args, "review_base", None) or "origin/main"
            if agy_pkt is not None:
                try:
                    import lib.agy_run as agy_run
                    expected_patch_sha = hashlib.sha256(
                        agy_run.review_patch(Path.cwd(), review_base, expected_head)
                    ).hexdigest()
                except Exception as exc:
                    raise EvidenceUnknown(
                        f"cannot compute AGY review patch digest for {review_base}..{expected_head}: {exc}"
                    ) from exc
            elif claude_pkt is not None:
                try:
                    _, canonical_patch = _git_artifact(
                        review_base, expected_head, require_default_branch=False
                    )
                    expected_patch_sha = hashlib.sha256(canonical_patch).hexdigest()
                except Exception as exc:
                    raise EvidenceUnknown(
                        f"cannot compute Claude review patch digest for {review_base}..{expected_head}: {exc}"
                    ) from exc
    trusted_claude_root = (
        Path(getattr(args, "claude_projects_dir", None) or _default_claude_projects_dir())
        if claude_pkt is not None
        else None
    )
    preloaded_packet: tuple[dict[str, Any], dict[str, Any]] | None = None
    if agy_pkt is not None and not selected:
        preloaded_packet = _load_bound_agy_packet(
            Path(agy_pkt),
            role=role,
            expected_head=expected_head,
            expected_patch_sha256=expected_patch_sha,
        )
        selected = [("agy_conversation_id", preloaded_packet[1]["conversation_id"])]
    elif claude_pkt is not None and not selected:
        assert trusted_claude_root is not None
        preloaded_packet = _load_bound_claude_packet(
            Path(claude_pkt),
            role=role,
            expected_head=expected_head,
            expected_patch_sha256=expected_patch_sha,
            expected_projects_dir=trusted_claude_root,
        )
        selected = [("session_id", preloaded_packet[1]["session_id"])]
    if not selected and role == "implementer":
        runtime, ident, error = _implementer_source(args)
        if error:
            raise EvidenceUnknown(error)
        selector_by_runtime = {
            "codex": "thread_id",
            "claude": "session_id",
            "agy": "agy_conversation_id",
        }
        selected = [(selector_by_runtime[runtime], ident)]
    if len(selected) != 1:
        raise EvidenceUnknown(f"{role} requires exactly one evidence selector (thread, rollout, session or exec log)")
    kind, value = selected[0]
    if agy_pkt is not None and kind != "agy_conversation_id":
        raise EvidenceRefused(
            f"{role} AGY run packet may only be paired with --{role}-agy-conversation-id"
        )
    if claude_pkt is not None and kind != "session_id":
        raise EvidenceRefused(
            f"{role} Claude run packet may only be paired with --{role}-session-id"
        )
    if kind == "gateway_log":
        if role not in ("reviewer", "implementer"):
            raise EvidenceRefused("gateway evidence describes only a reviewer or implementer")
        return _gateway_adapter(args, value, role=role)
    if kind == "facts":
        if role != "implementer":
            raise EvidenceRefused("facts evidence only describes a Codex implementer")
        models, facts_evidence = _read_implementer_facts(value, args.head)
        return models, facts_evidence, []
    sources: list[dict] = []
    pre_observed_paths: list[Path] = []
    resolved_runtime: str | None
    stream: list[dict] = []
    if kind == "exec_log":
        source, stream, _ = _snapshot(value)
        sources.append(source)
        pre_observed_paths.append(Path(value))
        resolved_runtime, error = _stream_harness(stream)
        if error:
            raise EvidenceUnknown(error)
        if resolved_runtime == "codex":
            value, error = _codex_stream_thread(stream)
            if error:
                raise EvidenceUnknown(error)
    else:
        resolved_runtime = registry.runtime_for_selector(kind)
        if resolved_runtime is None:
            raise EvidenceUnknown(f"runtime evidence adapter unavailable for selector {kind!r}")
    assert resolved_runtime is not None
    runtime = resolved_runtime
    if registry.has(runtime):
        options: dict[str, object] = {
            "claude_projects_dir": getattr(args, "claude_projects_dir", None),
            "codex_sessions_dir": getattr(args, "codex_sessions_dir", None),
            "agy_brain_dir": getattr(args, "agy_brain_dir", None),
        }
        if agy_pkt is not None:
            options["agy_packet"] = agy_pkt
            options["expected_head"] = expected_head
            options["expected_patch_sha256"] = expected_patch_sha
            if preloaded_packet is not None:
                options["_preloaded_packet"] = preloaded_packet
        if claude_pkt is not None:
            assert trusted_claude_root is not None
            options["claude_packet"] = claude_pkt
            options["expected_head"] = expected_head
            options["expected_patch_sha256"] = expected_patch_sha
            options["claude_projects_dir"] = trusted_claude_root
            if preloaded_packet is not None:
                options["_preloaded_packet"] = preloaded_packet
        if role == "implementer" and getattr(args, "implementer_flow_run", None):
            options["flow_args"] = args
        result: AdapterResult = registry.derive(
            runtime,
            AdapterRequest(
                role=role,
                selector_kind=kind,
                selector_value=value,
                options=options,
                pre_sources=tuple(sources),
                pre_observed_paths=tuple(pre_observed_paths),
                snapshot_fn=_snapshot,
            ),
        )
        return list(result.models), result.evidence, result.records
    if runtime == "qwen-code":
        root = args.qwen_projects_dir or Path.home() / ".qwen" / "projects"
        model, evidence, error = _derive_qwen_code(stream, root)
        if error or model is None or evidence is None:
            raise EvidenceUnknown(error or "Qwen evidence unavailable")
        source, records, _ = _snapshot(root / evidence["transcript"], root)
        actual = {r.get("model") for r in records if r.get("type") == "assistant"}
        if actual != {model.removeprefix("qwen-code/")}:
            raise EvidenceUnknown("Qwen evidence changed during derivation")
        sources.append(source)
        identities = [model]
    else:
        data_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        path = args.opencode_db or Path(data_home) / "opencode" / "opencode.db"
        model, evidence, error = _derive_opencode(stream, path)
        if error or model is None or evidence is None:
            raise EvidenceUnknown(error or "OpenCode evidence unavailable")
        # A SQLite database can have live WAL pages. Hash the actual selected
        # session rows, not the possibly stale main database file.
        import sqlite3

        try:
            with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
                rows = db.execute(
                    "select data from message where session_id = ? order by id", (evidence["session_id"],)
                ).fetchall()
        except sqlite3.Error as exc:
            raise EvidenceUnknown(f"cannot snapshot OpenCode session rows: {exc}") from exc
        actual = set()
        for (data,) in rows:
            message = json.loads(data)
            if message.get("role") == "assistant":
                actual.add(f"opencode/{message.get('providerID')}/{message.get('modelID')}")
        if actual != {model}:
            raise EvidenceUnknown("OpenCode evidence changed during derivation")
        raw = json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode()
        sources.append(
            {
                "path": path.name,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes": len(raw),
                "format": "sqlite-session-rows",
            }
        )
        records = stream
        identities = [model]
    evidence.update({"kind": kind, "runtime": runtime, "models": identities, "sources": sources})
    if kind == "exec_log":
        evidence["exec_log"] = sources[0]["path"]
    # LAST, after every in-run read-back above has used the real paths: the
    # stored record names no host account (issue #1689).
    for source in sources:
        source["path"] = _redact_home_account(source["path"])
    for pointer in ("transcript", "rollout", "database", "exec_log"):
        if isinstance(evidence.get(pointer), str):
            evidence[pointer] = _redact_home_account(evidence[pointer])
    return identities, evidence, records


#: The stand-in for the host account in a recorded evidence path.
def _model_key(identity: str) -> str:
    """What two identities are compared by: the model name, without the harness
    prefix and without a context-window tag. Recorded names are not aliases:
    possible equivalence is handled by _possibly_same_model (issue #1747)."""
    name = identity.split("/", 2)[-1] if identity.startswith("opencode/") else identity.split("/", 1)[-1]
    return _bare_model(name)


def _possibly_same_model(left: str, right: str) -> bool:
    """Refuse unproven independence without asserting an alias (#1747).

    Existing key equality, or exactly one leading `claude-` difference, after
    harness/provider and size-tag stripping. No other prefix or fuzzy match.
    This affects comparison only; evidence and recorded names stay unchanged.
    """
    # The 28 short-name receipts from 2026-09-15 through 2026-09-19 are
    # pre-measurement caller-typed labels: ffc315ad supplied --implementer
    # literally; 727725eb removed it; 09a9d656 first recorded a derived name.
    # Their actual model and equivalence to the long spelling remain unresolved.
    a, b = _model_key(left), _model_key(right)
    return a == b or a == f"claude-{b}" or b == f"claude-{a}"


def _independence_detail(reviewer: str, implementer: str) -> str:
    detail = f"reviewer {reviewer!r}, implementer {implementer!r}"
    if _model_key(reviewer) != _model_key(implementer):
        return f"{detail}: equivalence is not established, so independence cannot be claimed"
    return (f"{detail}: the reviewing model must not be the implementing model; "
            "it must differ from every implementing model")


def _review_inputs(records: list[dict], runtime: str) -> list[tuple[int, str]]:
    """Keep one input per runtime message, with its chronological position."""
    registry = _adapter_registry()
    if registry.has(runtime):
        return registry.get(runtime).review_inputs(records)
    inputs = []
    for index, r in enumerate(records):
        message = r.get("message", {}) if r.get("type") == "user" else {}
        if message.get("role") != "user":
            continue
        content = message.get("parts", []) if runtime == "qwen-code" else message.get("content", [])
        if isinstance(content, str):
            inputs.append((index, content))
        elif isinstance(content, list):
            text = "".join(
                c["text"]
                for c in content
                if isinstance(c, dict) and (runtime == "qwen-code" or c.get("type") in ("input_text", "text"))
                and isinstance(c.get("text"), str)
            )
            inputs.append((index, text))
    return inputs


def _review_commands(records: list[dict], runtime: str) -> list[tuple[str, str]]:
    """Supported runtime command/results only, never assistant prose or user text."""
    registry = _adapter_registry()
    if registry.has(runtime):
        return registry.get(runtime).review_commands(records)
    commands = []
    calls: dict[str, str] = {}

    def remember(call_id: object, command: object) -> None:
        if not isinstance(call_id, str) or not call_id.strip():
            raise EvidenceUnknown("runtime command requires a nonempty call id")
        if not isinstance(command, str):
            raise EvidenceUnknown("runtime command requires string command text")
        if call_id in calls:
            raise EvidenceUnknown("ambiguous duplicate pending runtime command id")
        calls[call_id] = command

    for r in records:
        if runtime == "qwen-code":
            for part in r.get("message", {}).get("parts", []):
                call = part.get("functionCall", {})
                if r.get("type") == "assistant" and call.get("name") == "run_shell_command":
                    remember(call.get("id"), call.get("args", {}).get("command"))
                response = part.get("functionResponse", {})
                result = r.get("toolCallResult", {})
                if (r.get("type") == "tool_result" and response.get("id") in calls
                        and result.get("callId") == response.get("id")):
                    command = calls.pop(response["id"])
                    output = response.get("response", {}).get("output", "")
                    matched = re.search(r"\nOutput: (.*?)\nError: \(none\)\nExit Code: 0\n", output, re.S)
                    if result.get("status") == "success" and matched:
                        commands.append((command, matched.group(1)))
        elif runtime == "opencode" and r.get("type") == "tool_use":
            p = r.get("part", {})
            state = p.get("state", {})
            if (
                p.get("tool") == "bash"
                and state.get("status") == "completed"
                and type(state.get("metadata", {}).get("exit")) is int
                and state["metadata"]["exit"] == 0
            ):
                commands.append((state.get("input", {}).get("command"), state.get("output", "")))
    return commands


def _review_report_text(record: dict, runtime: str) -> str:
    registry = _adapter_registry()
    if registry.has(runtime):
        return registry.get(runtime).review_report_text(record)
    if runtime == "opencode":
        content = [record.get("part", {})] if record.get("type") == "text" else []
    else:
        message = record.get("message", {}) if record.get("type") == "assistant" else {}
        content = message.get("parts", []) if runtime == "qwen-code" else message.get("content", [])
    return "".join(part["text"] for part in content if isinstance(part, dict)
                   and isinstance(part.get("text"), str)
                   and (runtime in ("qwen-code", "opencode") or part.get("type") in ("text", "output_text"))) \
        if isinstance(content, list) else ""


def _review_report_window(records: list[dict], runtime: str) -> tuple[int, int]:
    """A new report needs its own evidence, after any preceding report."""
    reports = [index for index, record in enumerate(records)
               if re.search(r"^## Findings[ \t]*$", _mask_fences(_review_report_text(record, runtime)), re.M)]
    if not reports:
        raise EvidenceUnknown("missing runtime review report: retain the reviewer's '## Findings' assistant output")
    return (reports[-2] + 1 if len(reports) > 1 else 0), reports[-1]


# Before/after observations concern Git-visible working content, not ignored
# dependencies, credentials, or continuous writes between the two observations.
TREE_FIELDS = ("head", "tree", "content_hash")


def review_tree_state(root: Path | None = None) -> dict:
    root = (root or Path.cwd()).resolve()

    def git(*argv: str) -> bytes:
        return subprocess.check_output(["git", "-C", str(root), *argv], stderr=subprocess.PIPE)

    root = Path(git("rev-parse", "--show-toplevel").decode().strip())
    head = git("rev-parse", "HEAD").decode().strip()
    tree = git("rev-parse", "HEAD^{tree}").decode().strip()
    expected = {}
    for entry in git("ls-tree", "-r", "-z", "--full-tree", "HEAD").split(b"\0"):
        if entry:
            info, raw_name = entry.split(b"\t", 1)
            mode, kind, oid = info.decode().split()
            expected[os.fsdecode(raw_name)] = (mode, kind, oid)
    names = set(expected)
    names.update(os.fsdecode(name) for name in git(
        "ls-files", "--cached", "--others", "--exclude-standard", "-z",
    ).split(b"\0") if name)
    digest = hashlib.sha256()
    # Staged metadata is part of the inspected artifact too; stat-cache refreshes
    # are not. This catches index-only mode/gitlink changes under the same HEAD.
    index = git("ls-files", "--stage", "-z")
    digest.update(len(index).to_bytes(8, "big"))
    digest.update(index)
    clean = True
    object_format = git("rev-parse", "--show-object-format").decode().strip()
    for name in sorted(names):
        path = root / name
        want = expected.get(name)
        if not os.path.lexists(path):
            mode, data = "missing", b""
            clean = False
        elif path.is_symlink():
            mode, data = "120000", os.fsencode(os.readlink(path))
        elif want and want[0] == "160000":
            child_root = subprocess.check_output(
                ["git", "-C", str(path), "rev-parse", "--show-toplevel"], stderr=subprocess.PIPE,
            ).decode().strip()
            mode = "160000"
            if Path(child_root).resolve() == path.resolve():
                child = review_tree_state(path)
                data = json.dumps(child, sort_keys=True).encode()
                clean = clean and child["head"] == want[2] and child["clean"]
            elif not any(path.iterdir()):
                # An uninitialized, empty gitlink has a reference but no local
                # dependency content. Do not recurse into its parent checkout.
                data = ("uninitialized:" + want[2]).encode()
            else:
                raise EvidenceUnknown("uninitialized submodule has unmeasured working content")
        elif stat.S_ISREG(path.lstat().st_mode):
            mode = "100755" if path.stat().st_mode & 0o111 else "100644"
            data = path.read_bytes()
        else:
            raise EvidenceUnknown("review tree contains an unreadable or unsupported entry")
        if mode != "160000":
            oid = hashlib.new(object_format, b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
            clean = clean and want is not None and (mode, "blob", oid) == want
        for value in (os.fsencode(name), mode.encode(), data):
            digest.update(len(value).to_bytes(8, "big"))
            digest.update(value)
    # Content comparison above also sees changes hidden by assume-unchanged.
    clean = clean and not git("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none")
    return {"head": head, "tree": tree, "content_hash": digest.hexdigest(),
            "paths": len(names), "clean": bool(clean)}


def review_tree_problems(observation: object, *, require_clean: bool = True) -> list[str]:
    if (not isinstance(observation, dict) or type(observation.get("version")) is not int
            or observation.get("version") != 1):
        return ["review tree observation has no supported version"]
    for when in ("before", "after"):
        state = observation.get(when)
        if not isinstance(state, dict):
            return [f"review tree observation is missing {when}"]
        for key, width in (("head", 40), ("tree", 40), ("content_hash", 64)):
            if not isinstance(state.get(key), str) or not re.fullmatch(f"[0-9a-f]{{{width}}}", state[key]):
                return [f"review tree observation has invalid {when}.{key}"]
        if type(state.get("paths")) is not int or state["paths"] < 0 or type(state.get("clean")) is not bool:
            return [f"review tree observation has invalid {when} population/cleanliness"]
    before, after = observation["before"], observation["after"]
    if any(before[key] != after[key] for key in TREE_FIELDS):
        return ["reviewed tree changed during review (HEAD, tree or content hash)"]
    if require_clean and (not before["clean"] or not after["clean"]):
        return ["reviewed tree changed from its committed artifact or is not clean"]
    return []


def measured_review_labels(scope: str, network: str, exec_text: str | None = None) -> dict:
    if exec_text is None:
        return {"scope": scope, "network": "unverified", "network_source": "unverified",
                "exec_log_sha256": None}
    failures, examined = _mid_run_sandbox_failures(exec_text)
    denials = _mid_run_read_denials(exec_text)
    if scope == "full":
        scope = "diff-only" if failures else "unverified" if denials or not examined else "full"
    if failures:
        network = "unverified"
    return {"scope": scope, "network": network, "network_source": "sandbox-probe-proxy",
            "exec_log_sha256": hashlib.sha256(exec_text.encode()).hexdigest()}


def _read_review_tree(args: argparse.Namespace) -> dict:
    path = getattr(args, "review_tree", None)
    inline = getattr(args, "review_tree_json", None)
    if path is None and inline is None:
        raise EvidenceUnknown("missing before/after review tree observation; capture both around the review")
    if path is not None and inline is not None:
        raise EvidenceUnknown("supply one review tree observation source")
    if inline is not None:
        observation = json.loads(inline)
    else:
        assert path is not None
        observation = json.loads(path.read_text(encoding="utf-8"))
    problems = review_tree_problems(observation)
    if problems:
        raise EvidenceRefused("; ".join(problems))
    labels = observation.get("measurements")
    if not isinstance(labels, dict) or labels.get("scope") not in SCOPES or labels.get("network") not in NETWORKS:
        raise EvidenceUnknown("review tree observation has no measured scope/network labels")
    stream_hash = labels.get("exec_log_sha256")
    if labels.get("network_source") not in ("unverified", "sandbox-probe-proxy"):
        raise EvidenceUnknown("review observation has an unsupported network measurement source")
    if labels["network_source"] == "unverified" and (labels["network"] != "unverified" or stream_hash is not None):
        raise EvidenceRefused("unverified network measurement cannot claim a verified posture")
    if labels["network_source"] == "sandbox-probe-proxy" and stream_hash is None:
        raise EvidenceUnknown("sandbox-probe proxy has no bound reviewer exec stream")
    if stream_hash is not None:
        stream = getattr(args, "reviewer_exec_log", None)
        if stream is None or hashlib.sha256(stream.read_bytes()).hexdigest() != stream_hash:
            raise EvidenceRefused("measured review labels name a different exec stream")
    elif labels["network"] != "unverified":
        raise EvidenceRefused("review without network probe must remain network-unverified")
    # The caller's narrower scope is retained; observations can never upgrade it.
    if "review_delta" in observation and type(observation["review_delta"]) is not bool:
        raise EvidenceRefused("review tree observation review_delta must be a boolean")
    if "review_delta" in labels and type(labels["review_delta"]) is not bool:
        raise EvidenceRefused("review tree measurements review_delta must be a boolean")
    if (observation.get("review_delta") is True or labels.get("review_delta") is True) and args.scope == "full":
        raise EvidenceRefused("required review refuses scope=full on a delta (--since) review observation")
    rank = {"unverified": 0, "diff-only": 1, "full": 2}
    args.scope = min((args.scope, labels["scope"]), key=rank.__getitem__)
    args.network = labels["network"]
    return observation


def _bind_review_tree(observation: dict, binding: dict) -> None:
    after = observation["after"]
    # A diff-only review binds exact patch bytes, not surrounding base files.
    # Preserve the existing clean-base-update contract only after the captured
    # patch was independently matched above. Full reviews still name one head.
    patch_only = binding["method"] == "captured-patch"
    if after["head"] != binding["target_head"] and not patch_only:
        raise EvidenceRefused("review tree observation names a different reviewed head")
    current = review_tree_state()
    if current["head"] == after["head"]:
        if any(current[key] != after[key] for key in TREE_FIELDS) or not current["clean"]:
            raise EvidenceRefused("reviewed tree changed since its after-review observation")
    elif not current["clean"] or not (
        binding.get("plan_record_move", {}).get("head") == current["head"]
        or patch_only and binding["target_head"] == current["head"]
    ):
        raise EvidenceRefused("reviewed tree changed after review outside an established binding")
    binding["tree_observation"] = observation


def review_label_problems(receipt: dict, observation: object) -> list[str]:
    labels = observation.get("measurements") if isinstance(observation, dict) else None
    if (
        not isinstance(observation, dict)
        or not isinstance(labels, dict)
        or labels.get("scope") not in SCOPES
        or labels.get("network") not in NETWORKS
    ):
        return ["review tree observation requires measured scope/network"]
    bad = []
    ranks = {"unverified": 0, "diff-only": 1, "full": 2}
    declared_scope = receipt.get("scope")
    if ("review_delta" in observation and type(observation["review_delta"]) is not bool) or (
        "review_delta" in labels and type(labels["review_delta"]) is not bool
    ):
        bad.append("review tree observation review_delta must be a boolean")
    elif (observation.get("review_delta") is True or labels.get("review_delta") is True) and (
        declared_scope == "full" or labels["scope"] == "full"
    ):
        bad.append("delta review observation cannot satisfy full review scope")
    if (ranks.get(declared_scope, 3) if isinstance(declared_scope, str) else 3) > ranks[labels["scope"]]:
        bad.append("receipt scope exceeds measured review scope")
    if receipt.get("network") != labels["network"]:
        bad.append("receipt network disagrees with measured review network")
    source = labels.get("network_source")
    stream_hash = labels.get("exec_log_sha256")
    if source == "unverified":
        if labels["network"] != "unverified" or stream_hash is not None:
            bad.append("unverified network measurement cannot claim a verified posture")
    elif source == "sandbox-probe-proxy":
        evidence = receipt.get("reviewer_evidence")
        evidence = evidence if isinstance(evidence, dict) else {}
        raw_sources = evidence.get("sources")
        sources = raw_sources if isinstance(raw_sources, list) else []
        matches = [entry for entry in sources if isinstance(entry, dict)
                   and entry.get("path") == evidence.get("exec_log")]
        if not (evidence.get("runtime") == "codex" and evidence.get("kind") == "exec_log"
                and isinstance(stream_hash, str) and re.fullmatch("[0-9a-f]{64}", stream_hash)
                and len(matches) == 1 and matches[0].get("sha256") == stream_hash):
            bad.append("network proxy is not bound to the consumed Codex exec stream")
    else:
        bad.append("unsupported network measurement source")
    return bad


def review_limitation_problems(receipt: dict) -> list[str]:
    """A limitation records an absent probe, never a partial-scope exemption."""
    if "review_limitations" not in receipt:
        return []
    if receipt["review_limitations"] != ["network-unprobed"]:
        return ["required review limitation must be exactly ['network-unprobed']"]
    artifact = receipt.get("reviewed_artifact")
    observation = artifact.get("tree_observation") if isinstance(artifact, dict) else None
    labels = observation.get("measurements") if isinstance(observation, dict) else None
    if not (receipt.get("status") == "ran" and receipt.get("scope") == "full"
            and receipt.get("network") == "unverified" and isinstance(labels, dict)
            and labels.get("scope") == "full" and labels.get("network") == "unverified"
            and labels.get("network_source") == "unverified" and labels.get("exec_log_sha256") is None):
        return ["required review limitation applies only to a completed full review with no network probe"]
    return []


def gateway_claim(receipt: dict) -> bool:
    """Whether a receipt claims gateway evidence, by EITHER route (#2038).

    One predicate for offline validation and for finish enrolment, so the
    gate that lets work through is never looser than validate: an evidence
    object of kind gateway_log, or a read-only-snapshot artifact.
    """
    return any(
        isinstance(receipt.get(f"{role}_evidence"), dict)
        and receipt[f"{role}_evidence"].get("kind") == "gateway_log"
        for role in ("reviewer", "implementer")
    ) or (isinstance(receipt.get("reviewed_artifact"), dict)
          and receipt["reviewed_artifact"].get("method") == "read-only-snapshot")


_MODERN_ARTIFACT_BINDING_KEYS = frozenset({
    "review_delta",
    "target_head",
    "base_sha",
    "merge_base",
    "patch_sha256",
    "method",
    "report_record",
    "snapshot_sha256",
    "plan_record_move",
    "default_ref",
})
_INVALID_REF_SUBSTRINGS = ("..", "@{", "//", "\\", "~", "^", ":", "?", "*", "[")


def _is_valid_branch_ref_syntax(ref: object) -> bool:
    """Syntax check for an exact Git branch reference (never a revision expression)."""
    if not isinstance(ref, str) or ref != ref.strip() or not ref:
        return False
    if ref == "refs/remotes/origin/HEAD":
        return False
    if not (ref.startswith("refs/remotes/origin/") or ref.startswith("refs/heads/")):
        return False
    tail = ref[len("refs/remotes/origin/") :] if ref.startswith("refs/remotes/origin/") else ref[len("refs/heads/") :]
    if not tail or tail.startswith("/") or tail.endswith("/") or tail.endswith(".lock") or tail.endswith("."):
        return False
    if any(sub in ref for sub in _INVALID_REF_SUBSTRINGS):
        return False
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in ref):
        return False
    if any(part.startswith(".") or part.endswith(".lock") for part in ref.split("/")):
        return False
    return True


def _offline_git_env() -> dict[str, str]:
    env = {
        **os.environ,
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
    }
    try:
        count = max(0, int(env.get("GIT_CONFIG_COUNT", "0")))
    except ValueError:
        count = 0
    env["GIT_CONFIG_COUNT"] = str(count + 1)
    env[f"GIT_CONFIG_KEY_{count}"] = "protocol.allow"
    env[f"GIT_CONFIG_VALUE_{count}"] = "never"
    return env


def _delta_scope_problems(receipt: dict) -> list[str]:
    """Refuse full-scope claims bound to a delta (--since) review base (#2137)."""
    artifact = receipt.get("reviewed_artifact")
    if not isinstance(artifact, dict) or "review_delta" not in artifact:
        return []
    flag = artifact["review_delta"]
    if type(flag) is not bool:
        return ["required review: reviewed_artifact.review_delta must be a boolean"]
    if flag and receipt.get("scope") == "full":
        base_sha = artifact.get("base_sha", "<unknown>")
        return [
            f"required review refuses scope=full on a delta (--since) review base "
            f"(base_sha {base_sha} is not the default-branch merge-base)"
        ]
    return []


def _git_is_repo(cwd: Path) -> bool:
    try:
        res = subprocess.run(
            ["git", "-c", "protocol.allow=never", "rev-parse", "--git-dir"],
            cwd=cwd,
            env=_offline_git_env(),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return res.returncode == 0


def _git_commit_exists(cwd: Path, sha: str) -> bool:
    try:
        res = subprocess.run(
            ["git", "-c", "protocol.allow=never", "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}"],
            cwd=cwd,
            env=_offline_git_env(),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return res.returncode == 0 and res.stdout.strip() == sha


# --- Receipt directory traversal and decoding bounds (#2170) -----------------
#
# ONE way to reach a receipt and ONE way to decode it. The receipts directory is
# `docs/measurements/counter-model`, and each of its three components used to be
# trusted as found: a symlinked `docs` read receipts from outside the checkout,
# and a non-directory or unsearchable component answered `not-enrolled`, which
# switches the requirement OFF instead of saying the state could not be seen.
# Each component is now opened relative to its parent with O_NOFOLLOW and
# O_DIRECTORY (both POSIX, both present on Linux and macOS; no Linux-only O_PATH),
# and every receipt is read through the leaf's descriptor, so the bytes judged
# are the bytes that sit inside the checkout.

#: Largest receipt this helper will decode. The largest committed receipt is
#: ~4 KiB; the bound exists so a hostile file costs a refusal, not memory.
MAX_RECEIPT_BYTES = 256 * 1024
#: Longest integer literal a receipt may carry. Explicit, so the refusal does
#: not depend on the interpreter's configurable int-digit conversion limit.
MAX_RECEIPT_INT_DIGITS = 64
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_RECEIPT_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | _CLOEXEC
# O_NONBLOCK keeps a FIFO planted under a receipt name from hanging the open;
# it does not change how a regular file reads.
_RECEIPT_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | _CLOEXEC | getattr(os, "O_NONBLOCK", 0)


class ReceiptPathUnknown(Exception):
    """A receipt path component cannot be examined: symlink, non-directory or unsearchable.

    Deliberately NOT an OSError: a caller that maps OSError to "absent" must not
    be able to read this state as absence.
    """


def load_receipt_json(raw: bytes) -> Any:
    """The only receipt decoder: bounded size, bounded nesting, controlled errors.

    Every failure is a ValueError (JSONDecodeError, UnicodeDecodeError and the
    int-digit limit already are), so callers keep one except clause.
    """
    if len(raw) > MAX_RECEIPT_BYTES:
        raise ValueError(f"receipt exceeds {MAX_RECEIPT_BYTES} bytes")
    text = raw.decode("utf-8")
    try:
        return json.loads(text, parse_int=_bounded_receipt_int)
    except RecursionError:
        raise ValueError("receipt JSON is nested too deeply") from None


def _bounded_receipt_int(literal: str) -> int:
    if len(literal.lstrip("-")) > MAX_RECEIPT_INT_DIGITS:
        raise ValueError(f"receipt integer exceeds {MAX_RECEIPT_INT_DIGITS} digits")
    return int(literal)


def encode_receipt(receipt: dict) -> bytes:
    """The writer's serialisation, refused when the readers would refuse it."""
    body = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if len(body) > MAX_RECEIPT_BYTES:
        raise ValueError(f"serialised receipt is {len(body)} bytes; readers refuse over {MAX_RECEIPT_BYTES}")
    # Round-trip through the readers' own decoder, so every bound it enforces
    # (bytes, integer digits, nesting) binds the writer too (Codex pass 2).
    try:
        load_receipt_json(body)
    except ValueError as exc:
        raise ValueError(f"readers refuse the serialised receipt: {exc}") from None
    return body


def _split_receipt_directory(directory: Path) -> tuple[Path, tuple[str, ...]]:
    """Lexically split a directory into an anchor and the components walked strictly.

    A path ending in `docs/measurements/counter-model` walks all three components
    without following symlinks. Any other directory (a test's scratch folder, an
    explicit --dir) is opened as given: its components are not the ones this
    hardening is about, and refusing them would break macOS paths such as /tmp.
    """
    # Not os.path.abspath: it collapses `..` lexically, before the kernel would
    # resolve an intermediate symlink, and so could name a different directory.
    absolute = directory if directory.is_absolute() else Path.cwd() / directory
    parts = RECEIPT_DIR.parts

    def names_receipts(candidate: tuple[str, ...]) -> bool:
        return len(candidate) > len(parts) and candidate[-len(parts):] == parts

    # Any `..` in a path that names the receipts directory - literally
    # (docs/../docs/measurements/counter-model, where the anchor docs/.. would
    # follow a symlinked docs) or only after collapsing
    # (docs/measurements/../measurements/counter-model) - is refused, never
    # resolved: either resolution can carry the walk outside the checkout
    # (Codex passes 2 and 3, #2170). Callers pass rev-parse paths, which have none.
    if ".." in absolute.parts and (
        names_receipts(absolute.parts) or names_receipts(Path(os.path.normpath(absolute)).parts)
    ):
        raise ReceiptPathUnknown(
            f"{directory} reaches {RECEIPT_DIR} through '..'; spell the receipts directory directly"
        )
    if names_receipts(absolute.parts):
        return absolute.parents[len(parts) - 1], parts
    return absolute, ()


def open_receipt_directory(directory: Path, *, create: bool = False) -> int | None:
    """A descriptor for the receipts directory, or None when a component is absent.

    Raises ReceiptPathUnknown when a component is a symlink, is not a directory,
    or cannot be searched and read. With create=True, absent components are made.
    """
    anchor, parts = _split_receipt_directory(directory)
    if create:
        try:
            os.makedirs(anchor, exist_ok=True)
        except OSError as exc:
            raise ReceiptPathUnknown(f"{anchor} cannot be created ({exc.strerror})") from None
    try:
        fd = os.open(anchor, os.O_RDONLY | os.O_DIRECTORY | _CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ReceiptPathUnknown(f"{anchor} cannot be opened as a directory ({exc.strerror})") from None
    try:
        for index, part in enumerate(parts):
            shown = "/".join(parts[: index + 1])
            try:
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                if not create:
                    os.close(fd)
                    return None
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
                except OSError as exc:
                    raise ReceiptPathUnknown(f"{shown} cannot be created ({exc.strerror})") from None
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except PermissionError:
                parent = "/".join(parts[:index]) or "the repository root"
                raise ReceiptPathUnknown(f"{parent} cannot be searched") from None
            if stat.S_ISLNK(info.st_mode):
                raise ReceiptPathUnknown(f"{shown} is a symlink")
            if not stat.S_ISDIR(info.st_mode):
                raise ReceiptPathUnknown(f"{shown} is not a directory")
            if not os.access(part, os.R_OK | os.X_OK, dir_fd=fd):
                raise ReceiptPathUnknown(f"{shown} cannot be searched or read")
            try:
                child = os.open(part, _RECEIPT_DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                # A swap between the lstat and the open lands here (ELOOP/ENOTDIR).
                raise ReceiptPathUnknown(f"{shown} cannot be opened as a directory ({exc.strerror})") from None
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_receipt_bytes_at(dirfd: int, name: str) -> bytes:
    """Read one receipt through its directory's descriptor: regular file, bounded."""
    try:
        fd = os.open(name, _RECEIPT_FILE_FLAGS, dir_fd=dirfd)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, getattr(errno, "EMLINK", errno.ELOOP)):
            raise ReceiptPathUnknown(f"{name} is a symlink") from None
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{name} is not a regular file")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_RECEIPT_BYTES:
                raise ValueError(f"receipt exceeds {MAX_RECEIPT_BYTES} bytes")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def snapshot_receipt_directory(directory: Path) -> list[tuple[str, bytes | Exception]] | None:
    """Every `*.json` name in the directory with its bytes, or the error reading it.

    None when a component is absent. A per-file failure is returned, never
    dropped, so a caller cannot filter an unreadable receipt away as if it
    named another branch.
    """
    dirfd = open_receipt_directory(directory)
    if dirfd is None:
        return None
    try:
        try:
            names = sorted(name for name in os.listdir(dirfd) if name.endswith(".json"))
        except OSError as exc:
            raise ReceiptPathUnknown(f"{directory} cannot be listed ({exc.strerror})") from None
        entries: list[tuple[str, bytes | Exception]] = []
        for name in names:
            try:
                entries.append((name, read_receipt_bytes_at(dirfd, name)))
            except (OSError, ValueError, ReceiptPathUnknown) as exc:
                entries.append((name, exc))
        return entries
    finally:
        os.close(dirfd)


def read_receipt_file(path: Path) -> bytes:
    """Read one named receipt through the same strict walk as the directory scan."""
    dirfd = open_receipt_directory(path.parent)
    if dirfd is None:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path))
    try:
        return read_receipt_bytes_at(dirfd, path.name)
    finally:
        os.close(dirfd)


_RECORDED_AT_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})Z")


def recorded_at_problem(value: object) -> str | None:
    """A recorded_at must be an exact UTC second that exists on the calendar.

    It is compared as TEXT against policy cut-overs, so a string that merely
    sorts after a cut-over (2026-02-30T25:61:61Z) used to buy the newer policy.
    """
    match = _RECORDED_AT_RE.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        return "recorded_at must be YYYY-MM-DDTHH:MM:SSZ (UTC)"
    try:
        # Built from the fields, not strptime: strptime's %S admits 60 and 61.
        datetime(*(int(field) for field in match.groups()))
    except ValueError:
        return f"recorded_at {value!r} is not a real calendar date and time"
    return None


def _resolve_receipt_repo_root(path: Path) -> Path | None:
    try:
        res = subprocess.run(
            [
                "git",
                "-c",
                "protocol.allow=never",
                "-C",
                str(path.resolve().parent),
                "rev-parse",
                "--show-toplevel",
            ],
            env=_offline_git_env(),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode == 0 and res.stdout.strip():
        return Path(res.stdout.rstrip("\n"))
    return None


def _canonical_git_diff(
    merge_base: str,
    target: str,
    *,
    cwd: Path | None = None,
    offline: bool = False,
    full_index: bool = True,
    reset_abbrev: bool = True,
    timeout: float | None = None,
) -> bytes:
    """Fixed presentation flags keep the review patch independent of host git config."""
    diff_env = _offline_git_env() if offline else dict(os.environ)
    diff_env.pop("GIT_DIFF_OPTS", None)
    diff_env.pop("GIT_EXTERNAL_DIFF", None)
    return subprocess.check_output(
        [
            "git",
            "-c",
            "core.quotePath=true",
            *(["-c", "core.abbrev=auto"] if not full_index and reset_abbrev else []),
            "-c",
            "diff.noprefix=false",
            "-c",
            "diff.mnemonicPrefix=false",
            "-c",
            "diff.indentHeuristic=true",
            "-c",
            "diff.suppressBlankEmpty=false",
            *(["-c", "protocol.allow=never"] if offline else []),
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-renames",
            "--no-relative",
            "--ignore-submodules=none",
            "--submodule=short",
            "--unified=3",
            "--inter-hunk-context=0",
            f"-O{os.devnull}",
            "--diff-algorithm=myers",
            *(["--full-index"] if full_index else []),
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--binary",
            merge_base,
            target,
            "--",
        ],
        cwd=cwd,
        env=diff_env,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )


def _artifact_identity_problems(receipt: dict) -> list[str]:
    """Pin modern artifact bindings to schema 5 and require complete identities (#2137)."""
    artifact = receipt.get("reviewed_artifact")
    has_modern_keys = isinstance(artifact, dict) and bool(set(artifact) & _MODERN_ARTIFACT_BINDING_KEYS)
    if receipt.get("schema") != SCHEMA_ADAPTERS:
        if has_modern_keys:
            return [
                f"required review: modern reviewed_artifact binding fields require schema {SCHEMA_ADAPTERS}"
            ]
        if receipt.get("scope") == "full":
            return [
                f"required review: full-scope merge evidence requires schema {SCHEMA_ADAPTERS} "
                "with complete reviewed_artifact identities"
            ]
        # #2170: the same downgrade for a PARTIAL scope. Every receipt ever
        # written with a tree observation is schema 5 (the writer only binds one
        # on the adapter path), so a lower schema carrying one would otherwise
        # skip every live identity and tree check that schema 5 is held to.
        if isinstance(artifact, dict) and "tree_observation" in artifact:
            return [
                f"required review: reviewed_artifact.tree_observation requires schema {SCHEMA_ADAPTERS}"
            ]
        return []
    if not isinstance(artifact, dict):
        return ["required review: schema-5 receipt requires reviewed_artifact object"]
    for key in ("target_head", "base_sha", "merge_base"):
        val = artifact.get(key)
        if not (isinstance(val, str) and re.fullmatch(r"[0-9a-f]{40}", val)):
            return [f"required review: reviewed_artifact requires full 40-hex {key}"]
    if artifact.get("target_head") != receipt.get("head"):
        return ["required review: reviewed_artifact.target_head disagrees with receipt head"]
    patch_sha = artifact.get("patch_sha256")
    if not (isinstance(patch_sha, str) and re.fullmatch(r"[0-9a-f]{64}", patch_sha)):
        return ["required review: reviewed_artifact requires 64-hex patch_sha256"]
    if "default_ref" in artifact and not _is_valid_branch_ref_syntax(artifact.get("default_ref")):
        return [
            "required review: reviewed_artifact.default_ref must name an exact git branch ref "
            "(no revision expressions)"
        ]
    if receipt.get("scope") == "full" and isinstance(artifact.get("tree_observation"), dict):
        obs = artifact["tree_observation"]
        for when in ("before", "after"):
            side = obs.get(when)
            if not isinstance(side, dict) or side.get("head") != artifact.get("target_head"):
                return [
                    f"required review: full-scope tree_observation.{when}.head disagrees with "
                    "reviewed_artifact.target_head"
                ]
    return []


def _live_delta_scope_problems(receipt: dict, *, repo_root: Path | None = None) -> list[str]:
    """Independently verify base_sha, merge_base, patch_sha256, and default-branch merge-base (#2137)."""
    if receipt.get("scope") != "full":
        return []
    artifact = receipt.get("reviewed_artifact")
    if not isinstance(artifact, dict):
        return ["required review: full-scope merge evidence requires reviewed_artifact identities"]
    target_head = artifact.get("target_head")
    base_sha = artifact.get("base_sha")
    merge_base = artifact.get("merge_base")
    patch_sha256 = artifact.get("patch_sha256")
    if not (
        isinstance(target_head, str)
        and re.fullmatch(r"[0-9a-f]{40}", target_head)
        and isinstance(base_sha, str)
        and re.fullmatch(r"[0-9a-f]{40}", base_sha)
        and isinstance(merge_base, str)
        and re.fullmatch(r"[0-9a-f]{40}", merge_base)
        and isinstance(patch_sha256, str)
        and re.fullmatch(r"[0-9a-f]{64}", patch_sha256)
    ):
        return [
            "required review: full-scope merge evidence requires complete "
            "target_head, base_sha, merge_base, and patch_sha256"
        ]
    has_delta_field = "review_delta" in artifact
    cwd = repo_root if repo_root is not None else Path.cwd()
    if not _git_is_repo(cwd):
        return [
            "required review: cannot verify full-scope delta base outside an available git repository"
        ]
    for label, sha in (("target_head", target_head), ("base_sha", base_sha), ("merge_base", merge_base)):
        if not _git_commit_exists(cwd, sha):
            return [
                f"required review: cannot verify full-scope delta base because "
                f"{label} {sha} is unavailable in git history"
            ]
    obs = artifact.get("tree_observation")
    if not isinstance(obs, dict):
        return ["required review is missing before/after tree observation and measured labels"]
    for when in ("before", "after"):
        side = obs.get(when)
        if not isinstance(side, dict) or side.get("head") != target_head:
            return [
                f"required review: full-scope tree_observation.{when}.head disagrees with "
                "reviewed_artifact.target_head"
            ]
    tree_res = subprocess.run(
        ["git", "-c", "protocol.allow=never", "rev-parse", "--verify", "--quiet", f"{target_head}^{{tree}}"],
        cwd=cwd,
        env=_offline_git_env(),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    actual_tree = tree_res.stdout.strip()
    if tree_res.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", actual_tree):
        return [
            f"required review: cannot verify committed tree for target_head {target_head} in git history"
        ]
    for when in ("before", "after"):
        observed_tree = obs[when].get("tree")
        if observed_tree != actual_tree:
            return [
                f"required review: full-scope tree_observation.{when}.tree ({observed_tree}) "
                f"disagrees with committed tree {actual_tree} of target_head {target_head}"
            ]
    mb_res = subprocess.run(
        ["git", "-c", "protocol.allow=never", "merge-base", base_sha, target_head],
        cwd=cwd,
        env=_offline_git_env(),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    derived_mb = mb_res.stdout.strip()
    if mb_res.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", derived_mb):
        return [
            f"required review: cannot compute merge-base({base_sha}, {target_head}) in git history"
        ]
    if derived_mb != merge_base:
        return [
            f"required review: recorded merge_base {merge_base} disagrees with "
            f"git merge-base({base_sha}, {target_head}) = {derived_mb}"
        ]
    patch_problems = _recorded_patch_problems(
        derived_mb, target_head, patch_sha256, legacy_forms=not has_delta_field, cwd=cwd
    )
    if patch_problems:
        return patch_problems
    try:
        authoritative_default, default_mb = _resolve_authoritative_default_merge_base(
            target_head, cwd=cwd, offline=True
        )
        identity_problems = _observation_identity_problems(
            artifact, obs, derived_mb, cwd=cwd, authoritative_default=authoritative_default,
            default_merge_base=default_mb,
        )
    except EvidenceUnknown as exc:
        return [f"required review: {exc}"]
    except (OSError, subprocess.SubprocessError) as exc:
        return [f"required review: cannot verify the full-scope review identities ({exc})"]
    if identity_problems:
        return identity_problems
    actual_delta = derived_mb != default_mb
    if has_delta_field and type(artifact["review_delta"]) is bool:
        recorded_flag = artifact["review_delta"]
        if recorded_flag != actual_delta:
            return [
                f"required review refuses scope=full on a delta (--since) review base "
                f"(merge_base {derived_mb} != default-branch merge-base {default_mb}; "
                f"review_delta={recorded_flag!r})"
            ]
    if actual_delta:
        return [
            f"required review refuses scope=full on a delta (--since) review base "
            f"(merge_base {derived_mb} != default-branch merge-base {default_mb})"
        ]
    return []


def _recorded_patch_problems(
    merge_base: str, target_head: str, patch_sha256: object, *, legacy_forms: bool, cwd: Path
) -> list[str]:
    """Recompute the reviewed patch and compare it with the recorded fingerprint (#2137, #2198).

    The canonical diff is the writer's own. A receipt without a review_delta
    field may predate --full-index, so its two abbreviated forms are accepted
    as well; a newer receipt matches the canonical form or nothing.
    """
    try:
        derived_patch = _canonical_git_diff(merge_base, target_head, cwd=cwd, offline=True)
    except (OSError, subprocess.SubprocessError):
        return [f"required review: cannot compute canonical diff({merge_base}, {target_head})"]
    if hashlib.sha256(derived_patch).hexdigest() == patch_sha256:
        return []
    failed: list[str] = []
    if legacy_forms:
        for reset_abbrev in (True, False):
            try:
                legacy_patch = _canonical_git_diff(
                    merge_base, target_head, cwd=cwd, offline=True, full_index=False, reset_abbrev=reset_abbrev
                )
            except (OSError, subprocess.SubprocessError) as exc:
                failed.append(f"abbreviated form (reset_abbrev={reset_abbrev}): {type(exc).__name__}")
                continue
            if hashlib.sha256(legacy_patch).hexdigest() == patch_sha256:
                return []
    if failed:
        # A form that could not be computed might have matched: that is not
        # evidence of a forged fingerprint, only of an unverifiable one.
        return [
            f"required review: cannot verify recorded patch_sha256 against diff({merge_base}, {target_head}): "
            + "; ".join(failed)
        ]
    return [f"required review: recorded patch_sha256 disagrees with canonical diff({merge_base}, {target_head})"]


def _observation_identity_problems(
    artifact: dict,
    obs: dict,
    derived_merge_base: str,
    *,
    cwd: Path,
    authoritative_default: str | None = None,
    default_merge_base: str | None = None,
) -> list[str]:
    """Check the optional identities a receipt carries, the same way on every scope (#2197, #2198).

    Each scope path used to check only its own half: full scope verified
    reviewed_artifact.default_ref but never the observation's default_ref or
    merge_base, and partial scope verified the observation but never
    reviewed_artifact.default_ref, accepting any ancestor as the observed merge
    base. An absent field is unchecked, because older writers omit it. A present
    one must be TRUE here: the default ref must be the authoritative default
    branch, and the observed merge base must be the merge base recomputed from
    git, not merely some ancestor of the head. The authoritative default is
    resolved only when a default ref is claimed, so a receipt claiming none is
    judged as before. Raises EvidenceUnknown when it cannot be resolved.

    review_delta, wherever the receipt records it (the artifact, the
    observation or its measurements), is a claim about the reviewed range: it
    must be a boolean equal to "the merge base is not the default branch's
    merge base". The agy second review of #2197/#2198 found a partial receipt
    could claim a full-branch review of a delta or empty range.
    """
    measurements = obs.get("measurements")
    delta_claims = [
        (label, holder["review_delta"])
        for label, holder in (
            ("reviewed_artifact.review_delta", artifact),
            ("tree_observation.review_delta", obs),
            ("tree_observation.measurements.review_delta", measurements if isinstance(measurements, dict) else {}),
        )
        if "review_delta" in holder
    ]
    if delta_claims:
        if default_merge_base is None:
            _, default_merge_base = _resolve_authoritative_default_merge_base(
                str(artifact.get("target_head")), cwd=cwd, offline=True
            )
        actual_delta = derived_merge_base != default_merge_base
        for label, claimed_delta in delta_claims:
            if type(claimed_delta) is not bool:
                return [f"required review: {label} must be a boolean"]
            if claimed_delta is not actual_delta:
                return [
                    f"required review: {label}={claimed_delta!r} disagrees with the reviewed range "
                    f"(merge_base {derived_merge_base} vs default-branch merge-base {default_merge_base})"
                ]
    if "merge_base" in obs:
        observed_mb = obs["merge_base"]
        if not (isinstance(observed_mb, str) and re.fullmatch(r"[0-9a-f]{40}", observed_mb)
                and _git_commit_exists(cwd, observed_mb)):
            return [f"required review: tree_observation.merge_base {observed_mb!r} is unavailable in git history"]
        if observed_mb != derived_merge_base:
            return [
                f"required review: tree_observation.merge_base {observed_mb} disagrees with "
                f"the recomputed merge base {derived_merge_base}"
            ]
    for label, holder in (("tree_observation", obs), ("reviewed_artifact", artifact)):
        if "default_ref" not in holder:
            continue
        claimed = holder["default_ref"]
        if not _is_valid_branch_ref_syntax(claimed):
            return [f"required review: {label}.default_ref must name an exact git branch ref (no revision expressions)"]
        exists = subprocess.run(
            ["git", "-c", "protocol.allow=never", "show-ref", "--verify", "--quiet", claimed],
            cwd=cwd, env=_offline_git_env(), capture_output=True, timeout=10, check=False,
        )
        if exists.returncode == 1:
            return [f"required review: {label}.default_ref {claimed} does not exist in this checkout"]
        if exists.returncode != 0:
            return [
                f"required review: cannot verify {label}.default_ref {claimed}: "
                f"git show-ref exited {exists.returncode}"
            ]
        if authoritative_default is None:
            authoritative_default = _resolve_authoritative_default_ref(cwd=cwd, offline=True)
        if claimed != authoritative_default:
            return [
                f"required review: {label}.default_ref {claimed!r} disagrees with "
                f"authoritative default branch {authoritative_default!r}"
            ]
    return []


def _git_tree_of(cwd: Path, sha: str) -> str | None:
    res = subprocess.run(
        ["git", "-c", "protocol.allow=never", "rev-parse", "--verify", "--quiet", f"{sha}^{{tree}}"],
        cwd=cwd,
        env=_offline_git_env(),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    tree = res.stdout.strip()
    return tree if res.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", tree) else None


def _live_tree_observation_problems(receipt: dict, *, repo_root: Path | None = None) -> list[str]:
    """Verify a partial review's identities and tree observation against git (#2170).

    _live_delta_scope_problems() owns scope=full and returns nothing for any
    other scope, so a diff-only or unverified receipt was judged on its own word:
    an observed head that does not exist, a tree OID nobody committed, a default
    branch that is not there and an all-zero merge base all passed. Here every
    identity the receipt names must be something this checkout can see.
    """
    if receipt.get("scope") == "full":
        return []
    artifact = receipt.get("reviewed_artifact")
    if not isinstance(artifact, dict):
        return ["required review: schema-5 receipt requires reviewed_artifact object"]
    obs = artifact.get("tree_observation")
    if not isinstance(obs, dict):
        return ["required review is missing before/after tree observation and measured labels"]
    cwd = repo_root if repo_root is not None else Path.cwd()
    if not _git_is_repo(cwd):
        return ["required review: cannot verify the review tree observation outside an available git repository"]
    try:
        for label in ("target_head", "base_sha", "merge_base"):
            sha = artifact.get(label)
            if not _git_commit_exists(cwd, sha):
                return [f"required review: reviewed_artifact.{label} {sha} is unavailable in git history"]
        mb_res = subprocess.run(
            ["git", "-c", "protocol.allow=never", "merge-base", artifact["base_sha"], artifact["target_head"]],
            cwd=cwd, env=_offline_git_env(), capture_output=True, text=True, timeout=10, check=False,
        )
        if mb_res.returncode != 0 or mb_res.stdout.strip() != artifact["merge_base"]:
            return [
                f"required review: recorded merge_base {artifact['merge_base']} disagrees with "
                f"git merge-base({artifact['base_sha']}, {artifact['target_head']})"
            ]
        for when in ("before", "after"):
            side = obs[when]
            head = side["head"]
            if not _git_commit_exists(cwd, head):
                return [f"required review: tree_observation.{when}.head {head} is unavailable in git history"]
            actual = _git_tree_of(cwd, head)
            if actual is None or side["tree"] != actual:
                return [
                    f"required review: tree_observation.{when}.tree ({side['tree']}) disagrees with "
                    f"committed tree {actual} of {head}"
                ]
        # The merge base recomputed from git just above, never the receipt's own word.
        identity_problems = _observation_identity_problems(artifact, obs, mb_res.stdout.strip(), cwd=cwd)
        if identity_problems:
            return identity_problems
        patch_problems = _recorded_patch_problems(
            artifact["merge_base"], artifact["target_head"], artifact.get("patch_sha256"),
            legacy_forms="review_delta" not in artifact, cwd=cwd,
        )
        if patch_problems:
            return patch_problems
    except EvidenceUnknown as exc:
        return [f"required review: {exc}"]
    except (OSError, subprocess.SubprocessError) as exc:
        return [f"required review: cannot verify the review tree observation ({exc})"]
    return []


def _is_archival_default_branch_record(
    receipt: dict, path: Path | None, repo_root: Path | None, decoded_bytes: bytes | None = None
) -> bool:
    """True iff `path` is an untouched pre-#2137 receipt already committed on the default branch.

    Preserves deterministic offline archival validation of historical merged records regardless
    of whether squashed branch commits remain in local `.git/objects`, while NEVER excusing
    current branch merge-evidence evaluation (`evaluate_enrolment`) or any new/modified file.

    The bytes compared are read through the pinned receipt-directory walk (#2170), so a
    symlinked `docs`, `docs/measurements` or `docs/measurements/counter-model` cannot
    present a committed record's bytes from somewhere else. When the caller passes the
    bytes it decoded, they must be those same bytes: the record judged is the record matched.
    """
    if path is None or repo_root is None or not _git_is_repo(repo_root):
        return False
    artifact = receipt.get("reviewed_artifact")
    if isinstance(artifact, dict) and "review_delta" in artifact:
        return False
    try:
        anchor, parts = _split_receipt_directory(path.parent)
        if parts != RECEIPT_DIR.parts or not os.path.samefile(anchor, repo_root):
            return False
        resolved_root = repo_root.resolve()
        expected_rel = Path(RECEIPT_DIR) / path.name
        disk_bytes = read_receipt_file(path)
        if decoded_bytes is not None and decoded_bytes != disk_bytes:
            return False
        default_ref = _resolve_authoritative_default_ref(cwd=resolved_root, offline=True)
    except (OSError, ValueError, EvidenceUnknown, ReceiptPathUnknown):
        return False
    git_rel = expected_rel.as_posix()
    res = subprocess.run(
        ["git", "-c", "protocol.allow=never", "show", f"{default_ref}:{git_rel}"],
        cwd=resolved_root,
        env=_offline_git_env(),
        capture_output=True,
        timeout=10,
        check=False,
    )
    return res.returncode == 0 and res.stdout == disk_bytes


def required_review_problems(
    receipt: dict, *, repo_root: Path | None = None, archival: bool = False
) -> list[str]:
    """Contextual enrolment policy; standalone historical shape is unchanged."""
    limitation_problems = review_limitation_problems(receipt)
    if limitation_problems:
        return limitation_problems
    if receipt.get("status") != "ran":
        return []
    delta_problems = _delta_scope_problems(receipt)
    if delta_problems:
        return delta_problems
    if gateway_claim(receipt) or any(
            isinstance(receipt.get(f"{role}_evidence"), dict)
            and receipt[f"{role}_evidence"].get("kind") == "rollout_facts"
            for role in ("implementer", "reviewer")):
        # Enrolment intentionally does not authenticate to Kyle. Check the
        # entire facts receipt shape/digests, not just the presence of a scope.
        # The non-required inner validation cannot recurse into this policy.
        facts_problems = validate(receipt)
        if facts_problems:
            return ["required facts evidence: " + problem for problem in facts_problems]
    artifact = receipt.get("reviewed_artifact")
    if not isinstance(artifact, dict) or "tree_observation" not in artifact:
        return ["required review is missing before/after tree observation and measured labels"]
    problems = (review_tree_problems(artifact["tree_observation"])
                + review_label_problems(receipt, artifact["tree_observation"]))
    if problems:
        return ["required review: " + problem for problem in problems]
    if not archival:
        identity_problems = _artifact_identity_problems(receipt)
        if identity_problems:
            return identity_problems
        live_delta_problems = _live_delta_scope_problems(receipt, repo_root=repo_root)
        if live_delta_problems:
            return live_delta_problems
        live_tree_problems = _live_tree_observation_problems(receipt, repo_root=repo_root)
        if live_tree_problems:
            return live_tree_problems
    limits = []
    if receipt.get("scope") != "full":
        limits.append("scope=" + str(receipt.get("scope", "unverified")))
    # Historical missing network fields make no assertion. New adapter receipts
    # always carry the field and cannot turn its absence into verified fencing.
    if (receipt.get("network") == "unverified" or (receipt.get("schema") == 5 and "network" not in receipt)) \
            and receipt.get("review_limitations") != ["network-unprobed"]:
        limits.append("network=unverified")
    reason = receipt.get("required_review_skip_reason")
    if limits and not (isinstance(reason, str) and reason.strip() and any(
        ch.isprintable() and not ch.isspace() for ch in reason
    )):
        return ["required review has " + ", ".join(limits) + "; an explicit honest-skip reason is required"]
    return []


def cmd_review_tree(args: argparse.Namespace) -> int:
    try:
        state = review_tree_state()
        default_ref: str | None = getattr(args, "default_ref", None)
        if default_ref is not None:
            default_ref = default_ref.strip()
            if not _is_valid_branch_ref_syntax(default_ref):
                raise EvidenceUnknown(
                    "--default-ref must name an exact branch ref under refs/remotes/origin/ or refs/heads/ "
                    "(revision expressions are refused)"
                )
            exact_res = subprocess.run(
                ["git", "show-ref", "--verify", "--quiet", default_ref],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if exact_res.returncode != 0:
                raise EvidenceUnknown(f"--default-ref {default_ref} is not an existing exact branch reference")
            auth_ref, _ = _resolve_authoritative_default_merge_base(state["head"], cwd=Path.cwd())
            if default_ref != auth_ref:
                raise EvidenceRefused(
                    f"--default-ref {default_ref} disagrees with authoritative default branch {auth_ref}"
                )
        review_delta = bool(getattr(args, "review_delta", False))
        if args.before:
            initial = json.loads(args.before.read_text(encoding="utf-8"))
            if "review_delta" in initial and type(initial["review_delta"]) is not bool:
                raise EvidenceRefused("before-review observation review_delta must be a boolean")
            effective_delta = review_delta or (initial.get("review_delta") is True)
            if effective_delta and args.scope == "full":
                raise EvidenceRefused("delta (--since) review observation cannot claim scope=full")
            prior_default = initial.get("default_ref")
            if prior_default is not None:
                if not _is_valid_branch_ref_syntax(prior_default):
                    raise EvidenceRefused("before-review observation carries an invalid default_ref")
                auth_now, _ = _resolve_authoritative_default_merge_base(state["head"], cwd=Path.cwd())
                if prior_default != auth_now:
                    raise EvidenceRefused(
                        f"review-tree default_ref ({prior_default}) disagrees with "
                        f"authoritative default branch ({auth_now})"
                    )
            if prior_default is not None and default_ref is not None and prior_default != default_ref:
                raise EvidenceRefused(
                    f"review-tree default_ref changed during review ({prior_default} -> {default_ref})"
                )
            effective_default = default_ref if default_ref is not None else prior_default
            measurements = measured_review_labels(
                args.scope,
                args.network,
                args.exec_log.read_bytes().decode("utf-8") if args.exec_log else None,
            )
            if effective_delta:
                measurements["review_delta"] = True
            observation = {"version": 1, "before": initial["before"], "after": state,
                           "measurements": measurements}
            if effective_delta:
                observation["review_delta"] = True
            if effective_default is not None:
                observation["default_ref"] = effective_default
            problems = review_tree_problems(observation, require_clean=False)
        else:
            observation, problems = {"version": 1, "before": state}, []
            if review_delta:
                observation["review_delta"] = True
            if default_ref is not None:
                observation["default_ref"] = default_ref
        encoded = json.dumps(observation, indent=2) + "\n"
        if args.output:
            args.output.write_text(encoded, encoding="utf-8")
        else:
            print(encoded, end="")
        if problems:
            raise EvidenceRefused("; ".join(problems))
    except (EvidenceUnknown, OSError, UnicodeError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        _evidence_error(exc)
        return EXIT_INVALID
    return EXIT_OK


def _clear_verified_default_config(*, cwd: Path | None = None, mark_failed: bool = False) -> None:
    for key in (
        "counterModel.verifiedDefaultRef",
        "counterModel.verifiedDefaultOid",
        "counterModel.defaultAuthorityFailed",
    ):
        try:
            subprocess.run(
                ["git", "config", "--local", "--unset-all", key],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    if mark_failed:
        try:
            subprocess.run(
                ["git", "config", "--local", "counterModel.defaultAuthorityFailed", "true"],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass


# One deadline across every observed-head tree a single preparation fetches
# (Codex pass 5, #2170): the per-command timeouts alone let a branch with many
# partial receipts spend unbounded time on a slow promisor remote.
MATERIALIZE_DEADLINE_SECONDS = 300.0


def _materialize_observed_trees(
    heads: list[str], head_oid: str, cwd: Path, diff_pairs: list[tuple[str, str]] | None = None
) -> None:
    """Fetch the committed trees of partial-receipt observed heads (#2170), and
    the diff objects of partial-receipt (merge_base, target_head) pairs (#2198).

    Only a commit this checkout already holds and that HEAD contains is
    fetched: a receipt naming a foreign or unreachable head fetches nothing, and
    the verifier refuses it offline exactly as before. `merge-base
    --is-ancestor` exits 1 for "not an ancestor" and other codes for errors, so
    only 1 skips; an error, a timeout or a spent deadline is EvidenceUnknown,
    never a silent skip (Codex pass 5).
    """
    deadline = time.monotonic() + MATERIALIZE_DEADLINE_SECONDS

    def remaining(cap: float, what: str) -> float:
        left = deadline - time.monotonic()
        if left <= 0:
            raise EvidenceUnknown(
                f"tree preparation exceeded its {MATERIALIZE_DEADLINE_SECONDS:g}s deadline before {what}"
            )
        return min(cap, left)

    for observed in heads:
        if not _git_commit_exists(cwd, observed):
            continue
        try:
            reachable = subprocess.run(
                ["git", "-c", "protocol.allow=never", "merge-base", "--is-ancestor", observed, head_oid],
                env=_offline_git_env(),
                capture_output=True,
                text=True,
                timeout=remaining(10, f"the ancestry check of {observed}"),
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise EvidenceUnknown(f"ancestry check of observed head {observed} failed: {exc}") from exc
        if reachable.returncode == 1:
            continue
        if reachable.returncode != 0:
            raise EvidenceUnknown(
                f"ancestry check of observed head {observed} exited {reachable.returncode}: "
                f"{reachable.stderr.strip()[:200]}"
            )
        try:
            observed_tree = subprocess.run(
                ["git", "cat-file", "-e", f"{observed}^{{tree}}"],
                capture_output=True,
                text=True,
                timeout=remaining(60, f"fetching the tree of {observed}"),
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise EvidenceUnknown(f"could not materialize committed tree for {observed}: {exc}") from exc
        if observed_tree.returncode != 0:
            raise EvidenceUnknown(f"could not materialize committed tree for {observed}")
    # The partial-scope verifier recomputes the reviewed patch offline (#2198),
    # so a pair whose target HEAD contains needs its diff objects. The same
    # rules: only rc 1 skips, and the one deadline covers every git call.
    # The agy second review of #2197/#2198: every call here, the presence
    # probes included, is under the one deadline and the rc-1-only rule, and a
    # pair is fetched only when HEAD contains its target AND the target contains
    # its merge base, so a forged receipt cannot widen the fetch beyond HEAD.
    def offline_answer(argv: list[str], what: str) -> bool:
        try:
            res = subprocess.run(
                ["git", "-c", "protocol.allow=never", *argv],
                cwd=cwd, env=_offline_git_env(), capture_output=True, text=True,
                timeout=remaining(10, what), check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise EvidenceUnknown(f"{what} failed: {exc}") from exc
        if res.returncode not in (0, 1):
            raise EvidenceUnknown(f"{what} exited {res.returncode}: {res.stderr.strip()[:200]}")
        return res.returncode == 0

    for merge_base, target in diff_pairs or []:
        if not all(
            offline_answer(["rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}"], f"the presence check of {sha}")
            for sha in (target, merge_base)
        ):
            continue
        if not offline_answer(["merge-base", "--is-ancestor", target, head_oid],
                              f"ancestry check of reviewed target {target}"):
            continue
        if not offline_answer(["merge-base", "--is-ancestor", merge_base, target],
                              f"ancestry check of merge base {merge_base}"):
            continue
        try:
            _canonical_git_diff(
                merge_base, target, cwd=cwd, offline=False, timeout=remaining(120, f"the diff objects of {target}")
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise EvidenceUnknown(f"could not materialize diff objects for {merge_base}..{target}") from exc


def _materialize_online_diff_objects(default_ref: str, *, declared_branch: str | None = None) -> None:
    """Materialize trees/blobs required for offline canonical diff verification in partial clones (#2137)."""
    cwd = Path.cwd()
    head_res = subprocess.run(
        ["git", "-c", "protocol.allow=never", "rev-parse", "--verify", "--quiet", "HEAD^{commit}"],
        env=_offline_git_env(),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if head_res.returncode != 0:
        return
    head_oid = head_res.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", head_oid):
        return
    target_branch = (declared_branch or "").strip() or os.environ.get("CI_COMMIT_SOURCE_BRANCH", "").strip() or None
    if target_branch is None:
        sym_head = subprocess.run(
            ["git", "-c", "protocol.allow=never", "symbolic-ref", "--quiet", "--short", "HEAD"],
            env=_offline_git_env(),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if sym_head.returncode == 0 and sym_head.stdout.strip():
            target_branch = sym_head.stdout.strip()
    pairs: set[tuple[str, str]] = set()
    # Committed trees a PARTIAL-scope receipt's live tree_observation check
    # reads (#2170). A treeless partial clone (CI's `--filter=tree:0`) holds the
    # commits but not their trees, and the offline verifier cannot lazy-fetch,
    # so without this every partial receipt reads unknown in CI.
    observed_heads: set[str] = set()
    partial_pairs: set[tuple[str, str]] = set()
    mb_head = subprocess.run(
        ["git", "-c", "protocol.allow=never", "merge-base", default_ref, head_oid],
        env=_offline_git_env(),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if mb_head.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", mb_head.stdout.strip()):
        pairs.add((mb_head.stdout.strip(), head_oid))
    try:
        # Best-effort materialization: an unexaminable receipts path is skipped
        # here, and the verification that needs these objects fails closed (#2170).
        snapshot = snapshot_receipt_directory(Path(RECEIPT_DIR)) if target_branch is not None else None
    except ReceiptPathUnknown:
        snapshot = None
    if snapshot is not None:
        for _name, raw in snapshot:
            if isinstance(raw, Exception):
                continue
            try:
                rec = load_receipt_json(raw)
            except ValueError:
                continue
            if (
                not isinstance(rec, dict)
                or rec.get("branch") != target_branch
                or rec.get("status") != "ran"
            ):
                continue
            art = rec.get("reviewed_artifact")
            if not isinstance(art, dict):
                continue
            if rec.get("scope") != "full":
                obs = art.get("tree_observation")
                for when in ("before", "after"):
                    side = obs.get(when) if isinstance(obs, dict) else None
                    head = side.get("head") if isinstance(side, dict) else None
                    if isinstance(head, str) and re.fullmatch(r"[0-9a-f]{40}", head):
                        observed_heads.add(head)
                th = art.get("target_head")
                mb = art.get("merge_base")
                if all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{40}", v) for v in (th, mb)):
                    partial_pairs.add((mb, th))
                continue
            th = art.get("target_head")
            mb = art.get("merge_base")
            if not (
                isinstance(th, str)
                and re.fullmatch(r"[0-9a-f]{40}", th)
                and isinstance(mb, str)
                and re.fullmatch(r"[0-9a-f]{40}", mb)
            ):
                continue
            if not (_git_commit_exists(cwd, th) and _git_commit_exists(cwd, mb)):
                continue
            anc = subprocess.run(
                ["git", "-c", "protocol.allow=never", "merge-base", "--is-ancestor", th, head_oid],
                env=_offline_git_env(),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if anc.returncode != 0:
                continue
            pairs.add((mb, th))
    # A pair a partial receipt names is owned by the bounded path, even when a
    # full receipt or the default pair names it too (Codex pass 1).
    _materialize_observed_trees(sorted(observed_heads), head_oid, cwd, sorted(partial_pairs))
    for mb_oid, th_oid in sorted(pairs - partial_pairs):
        tree_check = subprocess.run(
            ["git", "cat-file", "-e", f"{th_oid}^{{tree}}"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if tree_check.returncode != 0:
            raise EvidenceUnknown(f"could not materialize committed tree for {th_oid}")
        try:
            _canonical_git_diff(mb_oid, th_oid, offline=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise EvidenceUnknown(f"could not materialize diff objects for {mb_oid}..{th_oid}") from exc


def cmd_prepare_default_ref(args: argparse.Namespace) -> int:
    """Establish and record origin's advertised default branch in local Git metadata (#2137)."""
    remote = (getattr(args, "remote", None) or "origin").strip()
    do_fetch = bool(getattr(args, "fetch", False))
    if not remote or "/" in remote or remote.startswith("-"):
        _evidence_error(EvidenceUnknown(f"invalid remote name {remote!r}"))
        return EXIT_INVALID
    try:
        ls_res = subprocess.run(
            ["git", "ls-remote", "--symref", remote, "HEAD"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if ls_res.returncode != 0:
            raise EvidenceUnknown(f"cannot query {remote} for its advertised default branch")
        adv_name: str | None = None
        adv_oid: str | None = None
        for line in ls_res.stdout.splitlines():
            m_ref = re.match(r"^ref:\s+refs/heads/([^\s]+)\s+HEAD$", line)
            if m_ref:
                adv_name = m_ref.group(1)
            m_oid = re.match(r"^([0-9a-f]{40})\s+HEAD$", line)
            if m_oid:
                adv_oid = m_oid.group(1)
        if not (adv_name and adv_oid):
            raise EvidenceUnknown(f"remote {remote!r} did not advertise a symbolic default branch")
        default_ref = f"refs/remotes/{remote}/{adv_name}"
        if remote == "origin" and not _is_valid_branch_ref_syntax(default_ref):
            raise EvidenceUnknown(f"advertised default branch {default_ref!r} is not a valid branch reference")
        cur_oid_res = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{default_ref}^{{commit}}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if cur_oid_res.returncode != 0 or cur_oid_res.stdout.strip() != adv_oid:
            if not do_fetch:
                raise EvidenceUnknown(
                    f"tracking ref {default_ref} is missing or not synchronized to advertised tip {adv_oid}"
                )
            fetch_res = subprocess.run(
                ["git", "fetch", "--quiet", remote, f"refs/heads/{adv_name}:{default_ref}"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            recheck = subprocess.run(
                ["git", "rev-parse", "--verify", "--quiet", f"{default_ref}^{{commit}}"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if fetch_res.returncode != 0 or recheck.returncode != 0 or recheck.stdout.strip() != adv_oid:
                raise EvidenceUnknown(
                    f"tracking ref {default_ref} could not be synchronized to advertised tip {adv_oid}"
                )
        if do_fetch:
            _materialize_online_diff_objects(default_ref, declared_branch=getattr(args, "branch", None))
        subprocess.run(
            ["git", "symbolic-ref", f"refs/remotes/{remote}/HEAD", default_ref],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if remote == "origin":
            subprocess.run(
                ["git", "config", "--local", "--unset-all", "counterModel.defaultAuthorityFailed"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            subprocess.run(
                ["git", "config", "--local", "counterModel.verifiedDefaultRef", default_ref],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            subprocess.run(
                ["git", "config", "--local", "counterModel.verifiedDefaultOid", adv_oid],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
    except (EvidenceUnknown, OSError, subprocess.SubprocessError) as exc:
        if remote == "origin":
            _clear_verified_default_config(mark_failed=True)
        _evidence_error(exc)
        return EXIT_INVALID
    print(f"COUNTER_MODEL_DEFAULT_REF: {default_ref} {adv_oid}")
    return EXIT_OK


_UNAMBIGUOUS_FALLBACK_BRANCHES = ("main", "master")


def _resolve_local_origin_path(url: str, cwd: Path | None) -> Path | None:
    """Return an existing local directory for file:// or plain local paths; never SCP/network URLs."""
    from urllib.parse import unquote

    stripped = url.strip()
    if not stripped:
        return None
    if stripped.startswith("file://"):
        parsed = urlsplit(stripped)
        if parsed.scheme != "file" or parsed.netloc not in ("", "localhost") or not parsed.path:
            return None
        candidate = Path(unquote(parsed.path))
    else:
        if ":" in stripped:
            return None
        raw = Path(stripped)
        base = cwd if cwd is not None else Path.cwd()
        candidate = raw if raw.is_absolute() else (base / raw)
    try:
        return candidate.resolve(strict=True) if candidate.is_dir() else None
    except OSError:
        return None


def _is_configured_local_origin_url(url: str) -> bool:
    stripped = url.strip()
    if not stripped:
        return False
    if stripped.startswith("file://"):
        return True
    return ":" not in stripped


def _resolve_authoritative_default_ref(
    *,
    cwd: Path | None = None,
    claimed_default_ref: str | None = None,
    offline: bool = False,
) -> str:
    """Independently resolve the repository's authoritative default-branch ref (#2137).

    Shared between archival and live required verification so neither path trusts
    incomplete cached metadata, unverified non-conventional symbolic refs, or a
    fall-through after a failed local-origin probe.
    """
    base_git_env = _offline_git_env() if offline else None

    def _run_git(*argv: str, allow_file_protocol: bool = False) -> subprocess.CompletedProcess[str]:
        if allow_file_protocol:
            cmd = ["git", "-c", "protocol.allow=never", "-c", "protocol.file.allow=always", *argv]
            env = {**_offline_git_env(), "GIT_ALLOW_PROTOCOL": "file"}
        elif offline:
            cmd = ["git", "-c", "protocol.allow=never", *argv]
            env = base_git_env
        else:
            cmd = ["git", *argv]
            env = None
        return subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def _exact_commit(ref: str) -> str | None:
        if not _is_valid_branch_ref_syntax(ref):
            return None
        if _run_git("show-ref", "--verify", "--quiet", ref).returncode != 0:
            return None
        rev = _run_git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        oid = rev.stdout.strip()
        return oid if rev.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", oid) else None

    if claimed_default_ref is not None:
        cref = claimed_default_ref.strip()
        if _exact_commit(cref) is None:
            raise EvidenceUnknown(
                f"claimed default-branch ref {claimed_default_ref!r} is not an existing exact branch reference"
            )

    sym = _run_git("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if sym.returncode not in (0, 1):
        raise EvidenceUnknown("default-branch symbolic-ref could not be read")
    sym_ref = sym.stdout.strip() if sym.returncode == 0 and sym.stdout.strip() else None

    cfg_failed_res = _run_git("config", "--local", "--get", "counterModel.defaultAuthorityFailed")
    if cfg_failed_res.returncode == 0 and cfg_failed_res.stdout.strip().lower() == "true":
        raise EvidenceUnknown(
            "online default-branch authority preparation failed; refresh origin and re-run prepare-default-ref"
        )
    cfg_ref_res = _run_git("config", "--local", "--get", "counterModel.verifiedDefaultRef")
    cfg_ref = cfg_ref_res.stdout.strip() if cfg_ref_res.returncode == 0 and cfg_ref_res.stdout.strip() else None
    cfg_oid_res = _run_git("config", "--local", "--get", "counterModel.verifiedDefaultOid")
    cfg_oid = cfg_oid_res.stdout.strip() if cfg_oid_res.returncode == 0 and cfg_oid_res.stdout.strip() else None

    url_res = _run_git("config", "--get", "remote.origin.url")
    raw_origin_url = url_res.stdout if url_res.returncode == 0 else ""
    local_origin = _resolve_local_origin_path(raw_origin_url, cwd) if url_res.returncode == 0 else None
    if url_res.returncode == 0 and local_origin is None and _is_configured_local_origin_url(raw_origin_url):
        raise EvidenceUnknown(
            f"configured local origin {raw_origin_url.strip()!r} is unavailable; cannot verify default branch"
        )

    default_ref: str | None = None
    if local_origin is not None:
        try:
            ls_res = _run_git(
                "ls-remote",
                "--symref",
                local_origin.as_uri(),
                "HEAD",
                allow_file_protocol=True,
            )
        except subprocess.SubprocessError as exc:
            raise EvidenceUnknown("local origin default-branch probe timed out or failed") from exc
        if ls_res.returncode != 0:
            raise EvidenceUnknown(
                "local origin default-branch probe failed or attempted a non-file transport"
            )
        adv_name: str | None = None
        adv_oid: str | None = None
        for line in ls_res.stdout.splitlines():
            m_ref = re.match(r"^ref:\s+refs/heads/([^\s]+)\s+HEAD$", line)
            if m_ref:
                adv_name = m_ref.group(1)
            m_oid = re.match(r"^([0-9a-f]{40})\s+HEAD$", line)
            if m_oid:
                adv_oid = m_oid.group(1)
        if not (adv_name and adv_oid):
            raise EvidenceUnknown("local origin did not advertise a symbolic default branch")
        adv_ref = f"refs/remotes/origin/{adv_name}"
        if sym_ref is not None and sym_ref != adv_ref:
            raise EvidenceUnknown(
                f"stale refs/remotes/origin/HEAD ({sym_ref}) disagrees with "
                f"origin's advertised default branch ({adv_ref})"
            )
        if cfg_ref is not None and cfg_ref != adv_ref:
            raise EvidenceUnknown(
                f"configured counterModel.verifiedDefaultRef ({cfg_ref}) disagrees with "
                f"origin's advertised default branch ({adv_ref})"
            )
        if cfg_oid is not None and cfg_oid != adv_oid:
            raise EvidenceUnknown(
                f"configured counterModel.verifiedDefaultOid ({cfg_oid}) disagrees with "
                f"origin's advertised tip ({adv_oid})"
            )
        fetched_oid = _exact_commit(adv_ref)
        if fetched_oid != adv_oid:
            raise EvidenceUnknown(
                f"default-branch tracking ref {adv_ref} is missing or behind origin's advertised tip"
            )
        default_ref = adv_ref
    elif cfg_ref is not None or cfg_oid is not None:
        if not cfg_ref or not cfg_oid:
            raise EvidenceUnknown(
                "incomplete counterModel.verifiedDefault* metadata; both verifiedDefaultRef and "
                "verifiedDefaultOid are required"
            )
        if not re.fullmatch(r"[0-9a-f]{40}", cfg_oid):
            raise EvidenceUnknown("configured counterModel.verifiedDefaultOid is not a 40-hex commit OID")
        actual_cfg_oid = _exact_commit(cfg_ref) if cfg_ref.startswith("refs/remotes/origin/") else None
        if actual_cfg_oid is None:
            raise EvidenceUnknown(
                f"configured counterModel.verifiedDefaultRef {cfg_ref!r} is not an existing origin tracking branch"
            )
        if sym_ref is not None and sym_ref != cfg_ref:
            raise EvidenceUnknown(
                f"refs/remotes/origin/HEAD ({sym_ref}) disagrees with "
                f"verified default branch ({cfg_ref})"
            )
        if actual_cfg_oid != cfg_oid:
            raise EvidenceUnknown(
                f"default-branch tracking ref {cfg_ref} ({actual_cfg_oid}) moved from verified tip "
                f"{cfg_oid}; re-run prepare-default-ref"
            )
        default_ref = cfg_ref
    else:
        remote_refs_res = _run_git("for-each-ref", "--format=%(refname)", "refs/remotes/origin")
        if remote_refs_res.returncode != 0:
            raise EvidenceUnknown("remote default-branch references could not be read")
        remote_refs = [
            r.strip()
            for r in remote_refs_res.stdout.splitlines()
            if r.strip() and r.strip() != "refs/remotes/origin/HEAD"
        ]
        allowed_remote = {f"refs/remotes/origin/{name}" for name in _UNAMBIGUOUS_FALLBACK_BRANCHES}
        present_conventional = [r for r in remote_refs if r in allowed_remote]
        if sym_ref is not None:
            if not sym_ref.startswith("refs/remotes/origin/"):
                raise EvidenceUnknown(
                    f"default-branch symbolic-ref refs/remotes/origin/HEAD -> {sym_ref} "
                    "is outside refs/remotes/origin/"
                )
            if _exact_commit(sym_ref) is None:
                raise EvidenceUnknown(
                    f"default-branch symbolic-ref refs/remotes/origin/HEAD -> {sym_ref} "
                    "does not resolve to a commit"
                )
            if sym_ref not in allowed_remote:
                raise EvidenceUnknown(
                    f"unverified refs/remotes/origin/HEAD ({sym_ref}) names a non-conventional branch; "
                    "establish verified default branch via prepare-default-ref"
                )
            if len(present_conventional) > 1:
                raise EvidenceUnknown(
                    "unverified refs/remotes/origin/HEAD with competing conventional default branches ("
                    + ", ".join(present_conventional)
                    + "); establish verified default branch via prepare-default-ref"
                )
            default_ref = sym_ref
        else:
            if remote_refs:
                if len(remote_refs) == 1 and remote_refs[0] in allowed_remote:
                    default_ref = remote_refs[0]
                else:
                    raise EvidenceUnknown(
                        "ambiguous or unestablished remote default-branch candidates without "
                        "refs/remotes/origin/HEAD: " + ", ".join(remote_refs)
                    )
            else:
                local_refs_res = _run_git("for-each-ref", "--format=%(refname)", "refs/heads")
                if local_refs_res.returncode != 0:
                    raise EvidenceUnknown("local branch references could not be read")
                local_refs = [r.strip() for r in local_refs_res.stdout.splitlines() if r.strip()]
                head_sym = _run_git("symbolic-ref", "--quiet", "HEAD")
                cur_head = head_sym.stdout.strip() if head_sym.returncode == 0 else ""
                allowed_local = {f"refs/heads/{name}" for name in _UNAMBIGUOUS_FALLBACK_BRANCHES}
                candidate_locals = [
                    r for r in local_refs if not (r == cur_head and r not in allowed_local)
                ]
                if len(candidate_locals) == 1 and candidate_locals[0] in allowed_local:
                    default_ref = candidate_locals[0]
                elif len(candidate_locals) > 1:
                    raise EvidenceUnknown(
                        "ambiguous local default-branch candidates: " + ", ".join(candidate_locals)
                    )

    if default_ref is None:
        raise EvidenceUnknown(
            "cannot determine default-branch merge-base for delta check "
            "(expected origin/HEAD or an unambiguous default branch)"
        )
    if claimed_default_ref is not None and claimed_default_ref.strip() != default_ref:
        raise EvidenceUnknown(
            f"claimed default-branch ref {claimed_default_ref.strip()!r} disagrees with "
            f"authoritative default branch {default_ref!r}"
        )
    return default_ref


def _resolve_authoritative_default_merge_base(
    target: str,
    *,
    cwd: Path | None = None,
    claimed_default_ref: str | None = None,
    offline: bool = False,
) -> tuple[str, str]:
    """Independently resolve (authoritative_default_ref, merge_base) for delta-base detection (#2137)."""
    default_ref = _resolve_authoritative_default_ref(
        cwd=cwd, claimed_default_ref=claimed_default_ref, offline=offline
    )
    cmd = ["git", *(["-c", "protocol.allow=never"] if offline else []), "merge-base", default_ref, target]
    mb = subprocess.run(
        cmd,
        cwd=cwd,
        env=_offline_git_env() if offline else None,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    merge_base_sha = mb.stdout.strip()
    if mb.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", merge_base_sha):
        raise EvidenceUnknown(
            f"cannot compute default-branch merge-base between {default_ref} and {target}"
        )
    return default_ref, merge_base_sha


def _default_branch_merge_base(
    target: str,
    *,
    cwd: Path | None = None,
    verified_default_ref: str | None = None,
    offline: bool = False,
) -> str:
    """Resolve merge-base(<default-branch>, target) for delta-base detection (#2137)."""
    _, merge_base_sha = _resolve_authoritative_default_merge_base(
        target, cwd=cwd, claimed_default_ref=verified_default_ref, offline=offline
    )
    return merge_base_sha


def _git_artifact(
    base_ref: str,
    target_ref: str = "HEAD",
    *,
    require_default_branch: bool = True,
    verified_default_ref: str | None = None,
) -> tuple[dict, bytes]:
    def git(*argv: str) -> bytes:
        return subprocess.check_output(["git", *argv], stderr=subprocess.PIPE)

    target = git("rev-parse", "--verify", f"{target_ref}^{{commit}}").decode().strip()
    base = git("rev-parse", "--verify", f"{base_ref}^{{commit}}").decode().strip()
    merge_base = git("merge-base", base, target).decode().strip()
    review_delta: bool | None = None
    if require_default_branch:
        default_merge_base = _default_branch_merge_base(
            target, verified_default_ref=verified_default_ref
        )
        review_delta = merge_base != default_merge_base
    patch = _canonical_git_diff(merge_base, target)
    binding: dict[str, object] = {
        "target_head": target,
        "base_sha": base,
        "merge_base": merge_base,
        "patch_sha256": hashlib.sha256(patch).hexdigest(),
    }
    if review_delta is not None:
        binding["review_delta"] = review_delta
    if verified_default_ref is not None:
        binding["default_ref"] = verified_default_ref
    return binding, patch


#: The plan-record files of one issue (issue #1862): exactly the paths
#: flow-plan-record.py writes, named here and nowhere else in this writer.
#: CLOSED and per issue - not a glob - so a later edit cannot widen it silently;
#: tests/test_counter_model_adapters.py pins it to flow-plan-record.py.
PLAN_RECORD_SUFFIXES = (".md", ".as-read.md", ".lanes-demonstrated.md")
#: How far back along first-parent history the writer looks for the reviewed
#: commit. A plan-record fix is one or two commits; the bound keeps a long
#: branch from turning every refusal into a full history walk.
PLAN_RECORD_WALK = 32


def plan_record_paths(issue: object) -> frozenset[str]:
    number = str(issue).strip().lstrip("#")
    return frozenset(f"docs/flow-runs/issue-{number}{suffix}" for suffix in PLAN_RECORD_SUFFIXES)


def _plan_record_candidates(tip: str, issue: object) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """Each first-parent ancestor of `tip` whose diff to it lies wholly inside
    the issue's plan record. Returns `([(commit, moved paths)], first outside
    paths)`; the walk stops at the first ancestor whose diff to the tip leaves
    the set, and reports what left it. Filenames are decoded with
    surrogateescape: Git allows bytes UTF-8 does not, and such a name is simply
    outside the (ASCII) set."""
    def git(*argv: str) -> str:
        return subprocess.check_output(["git", *argv], stderr=subprocess.PIPE).decode("utf-8", "surrogateescape")

    allowed = plan_record_paths(issue)
    chain = git("rev-list", "--first-parent", f"--max-count={PLAN_RECORD_WALK}", tip).split()
    candidates: list[tuple[str, list[str]]] = []
    for commit in chain[1:]:
        moved = sorted(p for p in git(
            "-c", "core.quotePath=false", "diff", "--name-only", "-z", "--no-ext-diff",
            "--no-renames", "--no-relative", "--ignore-submodules=none", commit, tip, "--",
        ).split("\0") if p)
        outside = [p for p in moved if p not in allowed]
        if outside:
            return candidates, outside
        candidates.append((commit, moved))
    return candidates, []


_TRUSTED_PROMPT_START = (
    "\n\nBefore inspecting the change, if repository execution is available, "
    "execute exactly 'git rev-parse HEAD' as a separate shell tool call and retain its result."
)
_TRUSTED_PROMPT_END = "\n\nJudge the change against its approved scope:"


def _has_trusted_delta_control_prompt(text: str) -> bool:
    """Detect codex-review-run.sh's --since control block outside patch frames, --context, and --prior-findings."""
    if text.startswith("diff --git "):
        return False
    without_frames = re.sub(
        r"(?ms)^<(stdin|cpp-review-patch)>\n.*?^</\1>(?=\n|\Z)",
        "",
        text,
    )
    start = without_frames.rfind(_TRUSTED_PROMPT_START)
    if start < 0:
        return False
    end = without_frames.find(_TRUSTED_PROMPT_END, start)
    if end < 0:
        return False
    return "The diff on stdin holds only the fix commits since " in without_frames[start:end]


def _artifact_binding(args: argparse.Namespace, evidence: dict, records: list[dict]) -> dict:
    if evidence.get("kind") == "gateway_log":
        return _gateway_artifact_binding(args, evidence, records)
    observation = _read_review_tree(args)
    verified_default = (
        observation.get("default_ref")
        if isinstance(observation, dict) and isinstance(observation.get("default_ref"), str)
        else None
    )
    binding, patch = _git_artifact(
        args.review_base, args.head or "HEAD", verified_default_ref=verified_default
    )
    target = binding["target_head"]
    moved: list[str] = []
    # Earlier heads are looked at only when the evidence does not name the
    # tip (issue #1862), so an ordinary receipt never walks history.
    cache: dict[str, object] = {}

    def walk() -> tuple[list[tuple[str, list[str]]], list[str]]:
        if "walk" not in cache:
            cache["walk"] = _plan_record_candidates(target, args.issue)
        return cache["walk"]  # type: ignore[return-value]

    def earlier_patches() -> list[tuple[dict, list[str], bytes]]:
        if "patches" not in cache:
            found = []
            for commit, paths in walk()[0]:
                earlier, earlier_patch = _git_artifact(
                    args.review_base, commit, verified_default_ref=verified_default
                )
                found.append((earlier, paths, earlier_patch))
            cache["patches"] = found
        return cache["patches"]  # type: ignore[return-value]

    def beyond() -> str:
        # Why an earlier reviewed head could not be used (issue #1862).
        outside = walk()[1]
        if outside:
            return (f"; commits after the reviewed head touch {', '.join(outside[:5])}, outside "
                    f"issue #{str(args.issue).lstrip('#')}'s plan record, so they need review")
        return ""

    start_index, report_index = _review_report_window(records, evidence["runtime"])
    records = records[start_index:report_index]
    binding["report_record"] = report_index + 1

    def _collect_patch_frames(allow_any_raw_codex_diff: bool) -> tuple[list[tuple[int, int, bytes]], bool]:
        found_frames: list[tuple[int, int, bytes]] = []
        saw_trusted_delta_prompt = False
        for message_index, text in _review_inputs(records, evidence["runtime"]):
            if _has_trusted_delta_control_prompt(text):
                saw_trusted_delta_prompt = True
            input_frames: list[tuple[int, int, bytes]] = []
            raw = text.encode("utf-8", "surrogateescape") if evidence["runtime"] == "codex" else b""
            if raw and (
                raw == patch
                or (
                    raw.startswith(b"diff --git ")
                    and (allow_any_raw_codex_diff or any(raw == p for _, _, p in earlier_patches()))
                )
            ):
                input_frames.append((message_index, 0, raw))
            for opening, closing in (("<stdin>\n", "</stdin>"), ("<cpp-review-patch>\n", "</cpp-review-patch>")):
                starts = list(re.finditer(r"(?m)^" + re.escape(opening), text))
                if not starts:
                    continue
                ends = list(re.finditer(r"(?m)^" + re.escape(closing) + r"(?=\n|\Z)", text))
                if len(starts) != 1 or len(ends) != 1 or ends[0].start() < starts[0].end():
                    raise EvidenceUnknown("ambiguous captured reviewer patch framing")
                captured_text = text[starts[0].end():ends[0].start()]
                input_frames.append((message_index, starts[0].start(), captured_text.encode("utf-8")))
            if len(input_frames) > 1:
                raise EvidenceUnknown("competing captured patch frames within one review input")
            found_frames.extend(input_frames)
        return found_frames, saw_trusted_delta_prompt

    if args.scope == "full":
        heads = [
            output.strip()
            for command, output in _review_commands(records, evidence["runtime"])
            if command == "git rev-parse HEAD"
        ]
        if not heads:
            raise EvidenceUnknown(
                "missing reviewer runtime HEAD probe: before review execute exactly "
                "'git rev-parse HEAD' and retain its tool result"
            )
        if heads[-1] != target:
            match = [(commit, paths) for commit, paths in walk()[0] if commit == heads[-1]]
            if not match:
                raise EvidenceRefused("reviewer runtime HEAD probe names a different head" + beyond())
            earlier_binding, patch = _git_artifact(
                args.review_base, match[0][0], verified_default_ref=verified_default
            )
            binding.update(earlier_binding)
            moved = match[0][1]
        if binding.get("review_delta") is True:
            raise EvidenceRefused(
                f"required review refuses scope=full on a delta (--since) review base "
                f"(base_sha {binding['base_sha']} is not the default-branch merge-base)"
            )
        full_frames, saw_trusted_delta_prompt = _collect_patch_frames(allow_any_raw_codex_diff=True)
        if saw_trusted_delta_prompt:
            raise EvidenceRefused(
                "required review refuses scope=full on a delta (--since) review rollout"
            )
        if full_frames:
            captured_full = max(full_frames, key=lambda frame: (frame[0], frame[1]))[2]
            if captured_full != patch:
                raise EvidenceRefused(
                    "captured reviewer patch differs from the full-scope review-base diff; "
                    "a delta review cannot be rebound as scope=full"
                )
        binding["method"] = "runtime-head"
    else:
        patches, _ = _collect_patch_frames(allow_any_raw_codex_diff=False)
        if not patches:
            raise EvidenceUnknown(
                "missing captured reviewer patch: pass the exact canonical diff on stdin or in a "
                "<cpp-review-patch> user-input frame; retain the reviewer's runtime transcript"
            )
        # Distinct messages retain their runtime chronology, independent of
        # delimiter kind or the number of text parts making up a message.
        captured = max(patches, key=lambda frame: (frame[0], frame[1]))[2]
        if captured != patch:
            for earlier, paths, earlier_patch in earlier_patches():
                if earlier_patch == captured:
                    binding.update(earlier)
                    moved = paths
                    break
            else:
                raise EvidenceRefused(
                    "captured reviewer patch differs from the target head's current merge-base diff; "
                    "re-review the exact patch" + beyond()
                )
        binding["method"] = "captured-patch"
    if moved:
        # The reviewed head is an ancestor and everything after it is plan
        # record (issue #1862): the receipt names the REVIEWED head, and says
        # where the branch was and which files moved.
        binding["plan_record_move"] = {"head": target, "paths": moved}
    args.head = binding["target_head"]
    _bind_review_tree(observation, binding)
    return binding


def _gateway_artifact_binding(args: argparse.Namespace, evidence: dict, records: list[dict]) -> dict:
    """Bind the launcher's read-only committed snapshot, without a child Bash probe."""
    packet = args.gateway_review_packet
    claimed = packet["reviewed_artifact"]
    observation = claimed["tree_observation"]
    if args.scope != "full" or args.network != "unverified" or args.local_credentials != "unknown":
        raise EvidenceRefused("gateway snapshot requires full scope with network unverified and credentials unknown")
    problems = review_tree_problems(observation)
    if problems or observation.get("measurements") != measured_review_labels("full", "unverified"):
        raise EvidenceRefused("gateway snapshot has invalid before/after observations")
    binding, patch = _git_artifact(args.review_base, args.head or "HEAD")
    if any(claimed.get(key) != value for key, value in binding.items()) or packet["review_patch"] != patch.decode():
        raise EvidenceRefused("gateway snapshot does not bind the current reviewed artifact")
    if packet["source"] != {"head": observation["before"]["head"], "tree": observation["before"]["tree"]}:
        raise EvidenceRefused("gateway source identity disagrees with the review observations")
    if claimed.get("method") != "read-only-snapshot" or claimed.get("snapshot_sha256") != evidence["snapshot_sha256"]:
        raise EvidenceRefused("gateway snapshot digest or binding method disagrees")
    if (not isinstance(evidence["snapshot_sha256"], str)
            or not re.fullmatch(r"[a-f0-9]{64}", evidence["snapshot_sha256"])):
        raise EvidenceRefused("gateway snapshot requires a SHA-256 digest")
    copilot = _copilot_library()
    # copilot.private_temporary: a 0700 mkdtemp outside every checkout, not a
    # fixed "/tmp" (#2036 review, B108). Scratch placement only; the receipt's
    # bytes do not depend on it. Its refusal surfaces exactly as a snapshot
    # refusal already does, so no existing failure path changes either.
    with copilot.private_temporary("cpp-gateway-bind-") as temporary:
        snapshot = temporary / "source"
        try:
            copilot.snapshot(Path.cwd(), snapshot)
            if copilot.snapshot_digest(snapshot) != evidence["snapshot_sha256"]:
                raise EvidenceRefused("gateway snapshot bytes disagree with the reviewed committed tree")
        finally:
            copilot.remove_snapshot(snapshot)
    _, report = _review_report_window(records, "claude")
    # #2038 review: the report this receipt counts must be the answer the
    # command relayed to the user, not an earlier assistant draft.
    if _review_report_text(records[report], "claude").strip() != str(packet.get("answer", "")).strip():
        raise EvidenceRefused("gateway review report differs from the answer the command relayed")
    binding.update({"method": "read-only-snapshot", "snapshot_sha256": evidence["snapshot_sha256"],
                    "report_record": report + 1})
    _bind_review_tree(observation, binding)
    args.head = binding["target_head"]
    return binding


def build(args: argparse.Namespace) -> dict:
    implementer_set = isinstance(args.implementer, list)
    receipt: dict = {
        "schema": (
            SCHEMA_IMPLEMENTER_SET
            if implementer_set
            else SCHEMA_FLOW_SCOPE
            if getattr(args, "implementer_flow_run", None)
            else SCHEMA
        ),
        "recorded_at": args.at or _now(),
        "issue": args.issue,
        "branch": args.branch,
        "status": args.status,
        # THE PROPERTY, recorded per run rather than asserted once in prose.
        # "the reviewing model must not be the implementing model" is the rule;
        # a receipt naming both is what makes a violation findable later.
        # A skip had no reviewing model, so it records JSON null rather than
        # fabricating an identity for a review that never happened.
        "reviewer": args.reviewer,
    }
    if implementer_set:
        receipt["implementers"] = args.implementer
    else:
        receipt["implementer"] = args.implementer
    # The commit this review was taken against (issue #1171). OPTIONAL, and the
    # optionality is load-bearing: every receipt committed before #1171 has no
    # `head`, and making it required would invalidate all 50 of them at once -
    # `test_every_COMMITTED_receipt_is_well_formed_AND_TRACKED` would red on a
    # corpus nobody touched. Absent therefore means "written before this field
    # existed", which the gate reads as NOT satisfying enrolment for a current
    # head rather than as a failure of the receipt.
    if getattr(args, "head", None):
        receipt["head"] = args.head
    # Where `reviewer` came from (issue #1269). OPTIONAL for the same reason
    # `head` is: every receipt committed before this field has none, and they
    # must keep validating. `cmd_write` always sets it on a `ran` receipt.
    if getattr(args, "reviewer_evidence", None):
        receipt["reviewer_evidence"] = args.reviewer_evidence
    # OPTIONAL for the same reason: every receipt before #1400 has none
    # (issue #1261 introduced the probe; nothing recorded its answer). `ran`
    # only - a skip recorded no review and therefore read nothing.
    if getattr(args, "scope", None) and args.status == "ran":
        receipt["scope"] = args.scope
    # OPTIONAL for the same reason (issue #1450): a receipt written before the
    # network probe existed has none, and absent is not a claim of `blocked`.
    if getattr(args, "network", None) and args.status == "ran":
        receipt["network"] = args.network
    # OPTIONAL, like `network` (issue #1459): absent says nothing about whether
    # the repository's own config carried a credential the review could not withdraw.
    if getattr(args, "local_credentials", None) and args.status == "ran":
        receipt["local_credentials"] = args.local_credentials
    # Written ONLY for a delegated run (issue #1383): absent means the default
    # direction, which is what every earlier receipt already means by omission.
    if getattr(args, "direction", DIRECTION_DEFAULT) == DIRECTION_DELEGATED:
        receipt["direction"] = DIRECTION_DELEGATED
        receipt["implementer_evidence"] = args.implementer_evidence
    elif getattr(args, "implementer_evidence", None):
        # A Codex IMPLEMENTER on the default direction (issue #1453): the thread
        # and rollout its identity was read from, so a reader can re-derive it.
        receipt["implementer_evidence"] = args.implementer_evidence
    if args.status == "skipped":
        receipt["skip_reason"] = args.reason
    else:
        receipt["passes"] = args.passes
        if args.passes > PASSES_HARD_CEILING:
            receipt["escalation"] = {
                "ruled_by": args.escalated_by.strip(),
                "reference": args.escalation_ref.strip(),
                "raised_cap": args.raised_cap,
            }
        if getattr(args, "extra_pass_reason", None):
            receipt["extra_passes_reason"] = args.extra_pass_reason.strip()
            if not implementer_set:
                receipt["schema"] = (
                    SCHEMA_FLOW_SCOPE if getattr(args, "implementer_flow_run", None) else SCHEMA_EXTRA_PASSES
                )
        receipt["counts"] = {k: getattr(args, k) for k in COUNTS}
        receipt["red_cases"] = {
            "proposed": args.red_cases_proposed,
            "already_covered": args.red_cases_already_covered,
        }
    if getattr(args, "review_limitation", None):
        receipt["review_limitations"] = args.review_limitation
    if getattr(args, "required_review_skip_reason", None):
        receipt["required_review_skip_reason"] = args.required_review_skip_reason.strip()
    if getattr(args, "adapter_records", False):
        receipt["schema"] = SCHEMA_ADAPTERS
        receipt.pop("direction", None)
        receipt["reviewed_artifact"] = args.reviewed_artifact
        if getattr(args, "counts_by_kind", None) is not None:
            receipt["counts_by_kind"] = args.counts_by_kind
    return receipt


def _validate_role_adapter_evidence(
    role: str,
    evidence: object,
    identities: list[object],
    registry: AdapterRegistry,
    source: str,
) -> list[str]:
    """Validate structured adapter evidence for one role (shared by schema-5 ran and custom skipped)."""
    bad: list[str] = []

    def require(ok: bool, message: str) -> None:
        if not ok:
            bad.append(f"{source}: {message}")

    if not isinstance(evidence, dict):
        require(False, f"missing {role}_evidence object")
        return bad
    runtime = evidence.get("runtime")
    kind = evidence.get("kind")
    registered = registry.get(runtime) if isinstance(runtime, str) and registry.has(runtime) else None
    allowed_runtimes = set(registry.runtimes()) | {"qwen-code", "opencode"}
    allowed_kinds = set(registry.selector_kinds()) | {"exec_log"}
    require(
        isinstance(runtime, str) and runtime in allowed_runtimes,
        f"{role} has an unsupported evidence runtime",
    )
    require(
        isinstance(kind, str) and kind in allowed_kinds,
        f"{role} has an unsupported evidence kind",
    )
    if registered is not None:
        require(role in registered.supported_roles, f"{role} evidence role is not supported by runtime")
        require(
            isinstance(kind, str) and kind in registered.selector_kinds,
            f"{role} evidence kind does not match runtime",
        )
    else:
        require(
            runtime in ("qwen-code", "opencode") and kind == "exec_log",
            f"{role} evidence kind does not match runtime",
        )
    require(evidence.get("models") == identities, f"{role} evidence models disagree with receipt identities")
    require(
        all(isinstance(i, str) and i.startswith(f"{runtime}/") for i in identities),
        f"{role} identities disagree with evidence runtime",
    )
    require(
        all(isinstance(i, str) and bool(_model_key(i).strip())
            and not _model_key(i).strip().startswith("<") for i in identities),
        f"{role} requires a real nonempty model identity",
    )
    if runtime == "agy":
        require(
            all(
                isinstance(i, str)
                and _bare_model(_model_key(i).strip()).lower() not in _AGY_PLACEHOLDER_MODELS
                for i in identities
            ),
            f"{role} AGY identity must not be a placeholder model",
        )
    keys = registered.required_evidence_keys if registered is not None else ("session_id",)
    if (
        registered is not None
        and isinstance(kind, str)
        and kind not in registry.path_selector_kinds()
        and kind != "exec_log"
    ):
        keys = tuple(dict.fromkeys((*keys, kind)))
    for key in keys:
        require(
            isinstance(evidence.get(key), str) and bool(evidence[key].strip()), f"{role} evidence missing {key}"
        )
    present_packet_keys = _PACKET_EVIDENCE_KEYS.intersection(evidence)
    has_packet = bool(present_packet_keys)
    if "cli_version_measured" in evidence and runtime != "agy":
        require(False, f"{role} evidence cli_version_measured is only valid for runtime 'agy'")
    if has_packet:
        if runtime == "agy":
            require(
                kind == "agy_conversation_id",
                f"{role} AGY packet-bound evidence requires kind 'agy_conversation_id'",
            )
            for pkey in ("run_packet", "cli_version", "cli_version_measured"):
                require(
                    pkey in evidence,
                    f"{role} AGY packet-bound evidence requires {pkey} alongside run_packet/cli_version",
                )
            run_packet_val = evidence.get("run_packet")
            require(
                _is_valid_relative_posix_path(run_packet_val),
                f"{role} run_packet must be a relative bounded path",
            )
            cli_ver = evidence.get("cli_version")
            require(
                isinstance(cli_ver, str) and bool(_AGY_VERSION_TOKEN_RE.fullmatch(cli_ver)),
                f"{role} AGY cli_version must be a well-formed version token",
            )
            # Offline shape check only: never re-judge historical cli_version_measured
            # against a later AGY_MEASURED_VERSIONS table (#2230).
            require(
                type(evidence.get("cli_version_measured")) is bool,
                f"{role} AGY cli_version_measured must be a boolean",
            )
        elif runtime == "claude":
            require(
                role == "reviewer" and kind == "session_id",
                f"{role} Claude packet-bound evidence is supported only for reviewer session_id",
            )
            for pkey in ("run_packet", "cli_version"):
                require(
                    pkey in evidence,
                    f"{role} Claude packet-bound evidence requires {pkey} alongside run_packet/cli_version",
                )
            run_packet_val = evidence.get("run_packet")
            require(
                _is_valid_relative_posix_path(run_packet_val),
                f"{role} run_packet must be a relative bounded path",
            )
            cli_ver = evidence.get("cli_version")
            require(
                isinstance(cli_ver, str) and bool(cli_ver.strip()) and cli_ver == cli_ver.strip(),
                f"{role} Claude cli_version must be a non-empty trimmed string",
            )
        else:
            require(
                False,
                f"{role} runtime {runtime!r} does not support packet-bound cli_version evidence",
            )
    sources = evidence.get("sources")
    require(isinstance(sources, list) and bool(sources), f"{role} evidence requires consumed sources")
    if isinstance(sources, list):
        expected = 2 if (kind == "exec_log" or has_packet) else 1
        require(len(sources) == expected, f"{role} evidence requires {expected} consumed source(s)")
        paths = [item.get("path") for item in sources if isinstance(item, dict)]
        pointer = (
            registered.evidence_pointer_key
            if registered is not None
            else ("database" if runtime == "opencode" else "transcript")
        )
        require(isinstance(evidence.get(pointer), str) and evidence[pointer] in paths,
                f"{role} {pointer} must identify a consumed source")
        if has_packet:
            run_packet_val = evidence.get("run_packet")
            require(
                isinstance(run_packet_val, str) and run_packet_val in paths,
                f"{role} run_packet must identify a consumed source",
            )
            require(
                isinstance(run_packet_val, str) and run_packet_val != evidence.get(pointer),
                f"{role} run_packet must be distinct from {pointer}",
            )
            if len(sources) >= 2 and isinstance(sources[0], dict) and isinstance(sources[-1], dict):
                require(
                    sources[0].get("path") == run_packet_val and sources[-1].get("path") == evidence.get(pointer),
                    f"{role} sources must place run_packet first and {pointer} last",
                )
        if runtime == "agy" and kind == "agy_transcript":
            require(
                "agy_conversation_id" not in evidence,
                f"{role} agy_transcript evidence must not carry agy_conversation_id",
            )
        if runtime == "agy" and kind == "agy_conversation_id":
            conv_id = evidence.get("agy_conversation_id")
            transcript = evidence.get("transcript")
            valid_conv = (
                isinstance(conv_id, str)
                and bool(conv_id)
                and conv_id == conv_id.strip()
                and "\x00" not in conv_id
                and "/" not in conv_id
                and "\\" not in conv_id
                and ".." not in conv_id
                and conv_id != "."
            )
            require(valid_conv, f"{role} agy_conversation_id must be a single bounded path segment")
            if valid_conv and isinstance(conv_id, str):
                expected_transcripts = (
                    f"{conv_id}/.system_generated/logs/transcript_full.jsonl",
                    f"{conv_id}/.system_generated/logs/transcript.jsonl",
                )
                require(
                    transcript in expected_transcripts,
                    f"{role} agy_conversation_id must match the leading segment of its recorded transcript path",
                )
        if kind == "exec_log":
            require(isinstance(evidence.get("exec_log"), str) and evidence["exec_log"] in paths,
                    f"{role} exec_log must identify a consumed source")
        if "flow_scope" in evidence:
            require(role == "implementer" and runtime == "codex", "fresh-flow proof requires a Codex implementer")
    for item in sources if isinstance(sources, list) else []:
        if not isinstance(item, dict):
            require(False, f"{role} evidence source must be an object")
            continue
        path = item.get("path")
        require(
            _is_valid_relative_posix_path(path),
            f"{role} source path must be relative and bounded",
        )
        require(
            isinstance(item.get("sha256"), str) and bool(re.fullmatch(r"[0-9a-f]{64}", item["sha256"])),
            f"{role} source requires sha256",
        )
        require(
            type(item.get("bytes")) is int and item["bytes"] > 0, f"{role} source requires positive byte length"
        )
    return bad


def _validate_adapters(receipt: dict, source: str, implementers: list[str], reviewer: object) -> list[str]:
    bad = []

    def require(ok: bool, message: str) -> None:
        if not ok:
            bad.append(f"{source}: {message}")

    require(receipt.get("status") == "ran", "schema 5 requires a review that ran")
    require(type(receipt.get("schema")) is int, "schema 5 version must be an integer")
    require("direction" not in receipt, "schema 5 selects evidence per role, not direction")
    reviewer_evidence = receipt.get("reviewer_evidence")
    registry = _adapter_registry()
    for role, identities in (("implementer", list(implementers)), ("reviewer", [reviewer])):
        evidence = receipt.get(f"{role}_evidence")
        if not isinstance(evidence, dict):
            require(False, f"missing {role}_evidence object")
            continue
        runtime = evidence.get("runtime")
        kind = evidence.get("kind")
        if kind == "rollout_facts":
            require(
                not (_PACKET_EVIDENCE_KEYS & set(evidence)),
                "facts evidence does not support packet-bound cli_version fields",
            )
            try:
                _facts_require(role == "implementer", "facts evidence only describes a Codex implementer")
                _validate_facts_evidence(evidence, receipt.get("head"), [str(i) for i in identities])
            except (EvidenceUnknown, EvidenceRefused) as exc:
                require(False, str(exc))
            continue
        if kind == "gateway_log":
            require(
                not (_PACKET_EVIDENCE_KEYS & set(evidence)),
                "gateway evidence does not support packet-bound cli_version fields",
            )
            require(role in ("reviewer", "implementer") and runtime == "claude",
                    "gateway evidence is a Claude gateway role only")
            require(evidence.get("models") == identities, "gateway evidence models disagree with receipt identities")
            try:
                copilot = _copilot_library()
                identity = copilot.gateway_identity(
                    evidence.get("gateway_evidence"), evidence.get("session_id"), evidence.get("requested_model"),
                    evidence.get("gateway_status_before", {}),
                )
                require(identities == [identity], "gateway upstream model disagrees with receipt identity")
            except (ValueError, KeyError, TypeError):
                require(False, "gateway upstream identity unavailable or mismatched")
            pointer = evidence.get("gateway_log")
            require(isinstance(pointer, str) and bool(pointer) and Path(pointer).name == pointer
                    and pointer not in (".", ".."), "gateway log pointer must be a bounded source name")
            sources = evidence.get("sources")
            require(isinstance(sources, list) and len(sources) == 1,
                    "gateway evidence requires one consumed run packet")
            if isinstance(sources, list) and len(sources) == 1 and isinstance(sources[0], dict):
                item = sources[0]
                require(item.get("path") == pointer, "gateway log must identify its consumed source")
                require(isinstance(item.get("sha256"), str)
                        and bool(re.fullmatch(r"[0-9a-f]{64}", item["sha256"])), "gateway source requires sha256")
                require(type(item.get("bytes")) is int and item["bytes"] > 0, "gateway source requires byte length")
            else:
                require(False, "gateway evidence source must be an object")
            if role == "reviewer":
                require(isinstance(evidence.get("snapshot_sha256"), str)
                        and bool(re.fullmatch(r"[0-9a-f]{64}", evidence["snapshot_sha256"])),
                        "gateway evidence requires snapshot digest")
            else:
                require(evidence.get("verb") == "exec", "gateway implementer evidence requires exec verb")
                cwd_rel = evidence.get("cwd_rel")
                require(
                    _valid_relative_posix_cwd(cwd_rel),
                    "gateway implementer evidence requires bounded relative POSIX cwd",
                )
                require(
                    isinstance(evidence.get("head_before"), str)
                    and bool(re.fullmatch(r"[0-9a-f]{40}", evidence["head_before"])),
                    "gateway implementer evidence requires head_before commit digest",
                )
                require(
                    isinstance(evidence.get("tree_after"), str)
                    and bool(re.fullmatch(r"[0-9a-f]{40}", evidence["tree_after"])),
                    "gateway implementer evidence requires tree_after tree digest",
                )
            continue
        bad.extend(_validate_role_adapter_evidence(role, evidence, identities, registry, source))
    if isinstance(reviewer, str):
        for implementing in implementers:
            require(
                not _possibly_same_model(reviewer, implementing),
                "reviewer overlaps an implementing model independently of runtime; "
                + _independence_detail(reviewer, implementing),
            )
    artifact = receipt.get("reviewed_artifact")
    if not isinstance(artifact, dict):
        require(False, "missing reviewed_artifact binding")
    else:
        require(type(artifact.get("report_record")) is int and artifact["report_record"] > 0,
                "reviewed_artifact requires runtime report_record")
        for key in ("target_head", "base_sha", "merge_base"):
            require(
                isinstance(artifact.get(key), str) and bool(re.fullmatch(r"[0-9a-f]{40}", artifact[key])),
                f"reviewed_artifact requires full {key}",
            )
        require(artifact.get("target_head") == receipt.get("head"), "reviewed artifact names a different head")
        require(
            isinstance(artifact.get("patch_sha256"), str)
            and bool(re.fullmatch(r"[0-9a-f]{64}", artifact["patch_sha256"])),
            "reviewed_artifact requires patch_sha256",
        )
        gateway = isinstance(reviewer_evidence, dict) and reviewer_evidence.get("kind") == "gateway_log"
        method = ("read-only-snapshot" if gateway else "runtime-head"
                  if receipt.get("scope") == "full" else "captured-patch")
        require(artifact.get("method") == method, "reviewed artifact method disagrees with review scope")
        for delta_problem in _delta_scope_problems(receipt):
            require(False, delta_problem)
        if "default_ref" in artifact:
            require(
                _is_valid_branch_ref_syntax(artifact.get("default_ref")),
                "reviewed_artifact.default_ref must name an exact git branch ref",
            )
        if gateway and isinstance(reviewer_evidence, dict):
            require(receipt.get("scope") == "full", "gateway snapshot review requires full scope")
            require(artifact.get("snapshot_sha256") == reviewer_evidence.get("snapshot_sha256"),
                    "reviewed gateway snapshot disagrees with its evidence")
            # #2038 review: observations that agree with EACH OTHER are not
            # enough - both must observe the artifact's own target head.
            observation = artifact.get("tree_observation")
            sides = [observation.get(side) if isinstance(observation, dict) else None for side in ("before", "after")]
            require(all(isinstance(side, dict) and side.get("head") == artifact.get("target_head") for side in sides),
                    "gateway review observations must both name the reviewed artifact's target head")
        if "tree_observation" in artifact:
            observation = artifact["tree_observation"]
            bad.extend(f"{source}: {problem}" for problem in review_tree_problems(observation))
            bad.extend(f"{source}: {problem}" for problem in review_label_problems(receipt, observation))
        implementer_evidence = receipt.get("implementer_evidence")
        if (
            isinstance(implementer_evidence, dict)
            and implementer_evidence.get("kind") == "gateway_log"
            and "plan_record_move" not in artifact
        ):
            observation = artifact.get("tree_observation")
            require(
                isinstance(observation, dict),
                "gateway implementer receipt requires tree_observation matching tree_after",
            )
            if isinstance(observation, dict):
                sides = [observation.get(side) for side in ("before", "after")]
                require(
                    all(
                        isinstance(side, dict)
                        and side.get("head") == artifact.get("target_head")
                        and side.get("tree") == implementer_evidence.get("tree_after")
                        for side in sides
                    ),
                    "gateway implementer tree_after disagrees with reviewed artifact tree observation",
                )
        if "plan_record_move" in artifact:
            # Issue #1862: commits after the reviewed head that touch only this
            # issue's plan record. Shape only - the writer derived it from git.
            move = artifact["plan_record_move"]
            ok = isinstance(move, dict) and set(move) == {"head", "paths"}
            require(ok, "plan_record_move must be an object with exactly head and paths")
            if ok:
                head = move["head"]
                require(isinstance(head, str) and bool(re.fullmatch(r"[0-9a-f]{40}", head))
                        and head != artifact.get("target_head"),
                        "plan_record_move requires a full head other than the reviewed head")
                paths = move["paths"]
                allowed = plan_record_paths(receipt.get("issue"))
                require(isinstance(paths, list) and bool(paths)
                        and all(isinstance(p, str) and p in allowed for p in paths)
                        and paths == sorted(set(paths)),
                        "plan_record_move paths must be a nonempty sorted list inside the issue's plan record")
    require(receipt.get("scope") in SCOPES, "schema 5 requires a supported review scope")
    for key, values in (("network", NETWORKS), ("local_credentials", LOCAL_CREDENTIALS)):
        require(isinstance(receipt.get(key), str) and receipt[key] in values, f"schema 5 requires supported {key}")
    if isinstance(reviewer_evidence, dict) and not (
        reviewer_evidence.get("runtime") == "codex" and reviewer_evidence.get("kind") == "exec_log"
    ):
        require(receipt.get("network") == "unverified", "this reviewer adapter has no network probe")
        require(receipt.get("local_credentials") == "unknown", "this reviewer adapter has no credential probe")
    return bad


def kind_count_problems(receipt: dict) -> list[str]:
    """Optional historical field; present fields must state their report scope."""
    if "counts_by_kind" not in receipt:
        return []
    value = receipt["counts_by_kind"]
    if (type(receipt.get("schema")) is not int or receipt["schema"] != SCHEMA_ADAPTERS
            or receipt.get("status") != "ran"
            or not isinstance(value, dict) or value.get("scope") != "selected_report"):
        return ["counts_by_kind requires a schema-5 ran receipt and selected_report scope"]
    record = value.get("report_record")
    artifact = receipt.get("reviewed_artifact")
    if (type(record) is not int or record < 1 or not isinstance(artifact, dict)
            or type(artifact.get("report_record")) is not int or record != artifact["report_record"]):
        return ["counts_by_kind.report_record must match reviewed_artifact.report_record"]
    kinds = value.get("kinds")
    if "kinds" not in value or (kinds is not None and (
            not isinstance(kinds, dict) or set(kinds) != {*FINDING_KINDS, "unstated"}
            or any(type(count) is not int or count < 0 for count in kinds.values()))):
        return ["counts_by_kind.kinds must be null (UNKNOWN) or complete non-negative integer counts"]
    return []


def selected_report_kind_counts(receipt: dict) -> dict[str, int] | None:
    """Missing, malformed or unparseable observations are UNKNOWN, never zeros."""
    if "counts_by_kind" not in receipt or kind_count_problems(receipt):
        return None
    kinds = receipt["counts_by_kind"]["kinds"]
    return dict(kinds) if isinstance(kinds, dict) else None


def _historical_dispositions(stamp: object) -> bool:
    """Only a known timestamp before #2166 qualifies for compatibility."""
    if not isinstance(stamp, str):
        return False
    try:
        recorded = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    return recorded.tzinfo is not None and recorded < DISPOSITIONS_REQUIRED_FROM


def validate(
    receipt: dict,
    source: str = "<receipt>",
    *,
    required: bool = False,
    repo_root: Path | None = None,
    archival: bool = False,
    new_write: bool = False,
) -> list[str]:
    """SHAPE only. Returns a list of problems; empty means well-formed."""
    bad: list[str] = []

    def need(key: str, kind: type | tuple[type, ...]) -> object | None:
        if key not in receipt:
            bad.append(f"{source}: missing {key!r}")
            return None
        if not isinstance(receipt[key], kind) or isinstance(receipt[key], bool):
            bad.append(f"{source}: {key!r} is {type(receipt[key]).__name__}, expected {kind}")
            return None
        return receipt[key]

    if not isinstance(receipt, dict):
        return [f"{source}: receipt must be an object"]
    if type(receipt.get("schema")) is not int:
        return [f"{source}: schema must be an integer version"]
    if required:
        bad.extend(
            f"{source}: {problem}"
            for problem in required_review_problems(receipt, repo_root=repo_root, archival=archival)
        )
    reason = receipt.get("required_review_skip_reason")
    if reason is not None and not (isinstance(reason, str) and reason.strip()):
        bad.append(f"{source}: required_review_skip_reason must be an explicit nonblank reason")
    bad.extend(f"{source}: {problem}" for problem in review_limitation_problems(receipt))
    bad.extend(f"{source}: {problem}" for problem in kind_count_problems(receipt))
    # #2038 review: the gateway sealing and snapshot guards live on the
    # adapters schema. A receipt that CLAIMS gateway evidence under any other
    # schema would skip them, so the claim itself pins the schema.
    if gateway_claim(receipt) and receipt.get("schema") != SCHEMA_ADAPTERS:
        bad.append(f"{source}: gateway evidence requires schema {SCHEMA_ADAPTERS}")
    if (
        isinstance(receipt.get("reviewed_artifact"), dict)
        and (set(receipt["reviewed_artifact"]) & _MODERN_ARTIFACT_BINDING_KEYS)
        and receipt.get("schema") != SCHEMA_ADAPTERS
    ):
        bad.append(
            f"{source}: modern reviewed_artifact binding fields require schema {SCHEMA_ADAPTERS}"
        )
    if receipt.get("schema") != SCHEMA_ADAPTERS:
        rev_ev_raw = receipt.get("reviewer_evidence")
        if isinstance(rev_ev_raw, dict) and (_PACKET_EVIDENCE_KEYS & set(rev_ev_raw)):
            bad.append(
                f"{source}: packet-bound reviewer_evidence fields require schema {SCHEMA_ADAPTERS}"
            )
        impl_ev_raw = receipt.get("implementer_evidence")
        if isinstance(impl_ev_raw, dict) and (_PACKET_EVIDENCE_KEYS & set(impl_ev_raw)):
            if not (
                receipt.get("status") == "skipped"
                and receipt.get("schema") in (SCHEMA, SCHEMA_IMPLEMENTER_SET)
                and impl_ev_raw.get("runtime") == "agy"
            ):
                bad.append(
                    f"{source}: packet-bound implementer_evidence fields require schema {SCHEMA_ADAPTERS}"
                )
    legacy = receipt.get("schema") == SCHEMA
    adapters = receipt.get("schema") == SCHEMA_ADAPTERS
    has_extra_reason = "extra_passes_reason" in receipt
    has_flow_scope = (
        isinstance(receipt.get("implementer_evidence"), dict) and "flow_scope" in receipt["implementer_evidence"]
    )
    has_implementer_set = "implementers" in receipt
    expected_schema = (
        SCHEMA_ADAPTERS
        if adapters
        else SCHEMA_IMPLEMENTER_SET
        if has_implementer_set
        else SCHEMA_FLOW_SCOPE
        if has_flow_scope
        else SCHEMA_EXTRA_PASSES
        if has_extra_reason and not legacy
        else SCHEMA
    )
    if receipt.get("schema") != expected_schema:
        why = (
            "this receipt carries an 'implementers' set, which requires schema 4"
            if has_implementer_set else
            "this receipt carries 'extra_passes_reason'; scalar records use schema 2 "
            "or historical schema 1, not the declared version"
            if has_extra_reason else
            "this receipt has no 'extra_passes_reason', so it should declare schema 1"
        )
        bad.append(
            f"{source}: schema is {receipt.get('schema')!r}, expected {expected_schema}: {why}"
        )
    if has_flow_scope:
        bad.extend(f"{source}: {problem}" for problem in _flow_proof_problems(
            receipt["implementer_evidence"]["flow_scope"], receipt))
    if receipt.get("schema") == SCHEMA_IMPLEMENTER_SET and not has_implementer_set:
        bad.append(f"{source}: schema 4 is missing its 'implementers' list")
    if need("recorded_at", str) is not None:
        stamp_problem = recorded_at_problem(receipt["recorded_at"])
        if stamp_problem:
            bad.append(f"{source}: {stamp_problem}")
    need("branch", str)
    if not isinstance(receipt.get("issue"), (int, str)):
        bad.append(f"{source}: missing or non-scalar 'issue'")

    status = receipt.get("status")
    if status not in STATUSES:
        bad.append(f"{source}: status {status!r} not in {STATUSES}")
        return bad

    implementer: object | None = None
    implementers: list[str] = []
    if has_implementer_set:
        if "implementer" in receipt:
            bad.append(
                f"{source}: schema 4 must not carry singular 'implementer' beside "
                "the 'implementers' set"
            )
        raw_implementers = receipt["implementers"]
        if not isinstance(raw_implementers, list):
            bad.append(
                f"{source}: 'implementers' is {type(raw_implementers).__name__}, expected list"
            )
        elif not raw_implementers:
            bad.append(f"{source}: 'implementers' must be a nonempty list")
        else:
            for index, value in enumerate(raw_implementers):
                if not isinstance(value, str):
                    bad.append(
                        f"{source}: implementers[{index}] is {type(value).__name__}; "
                        "all implementer identities must be strings"
                    )
                elif not value.strip():
                    bad.append(
                        f"{source}: implementers[{index}] is empty; a run must name every model"
                    )
                else:
                    implementers.append(value.strip())
            if len(implementers) != len(set(implementers)):
                bad.append(f"{source}: 'implementers' must contain unique model identities")
    else:
        implementer = need("implementer", str)
        if isinstance(implementer, str) and implementer.strip():
            implementers = [implementer.strip()]
    reviewer = receipt.get("reviewer")
    if status == "skipped":
        if reviewer is not None:
            bad.append(
                f"{source}: a skipped run must not carry a reviewer; no review happened"
            )
        reviewer = None
    else:
        reviewer = need("reviewer", str)
    # AN EMPTY IDENTITY IS NOT AN IDENTITY. The first cut guarded the comparison
    # with `if reviewer and implementer`, so a receipt naming NEITHER model
    # skipped the check and validated clean - recording "two different models
    # reviewed this" on the strength of two empty strings. A missing identity
    # has to fail the same check a colliding one does.
    for name, value in (("reviewer", reviewer), ("implementer", implementer)):
        if isinstance(value, str) and not value.strip():
            bad.append(f"{source}: {name} is empty; a run must name the model")
    if isinstance(reviewer, str) and reviewer.strip() and implementers:
        # THE PROPERTY, CHECKED. A run whose reviewer IS the implementer is not
        # a counter-model review at all - it is the author agreeing with
        # themselves, recorded as independent evidence. Worse than no receipt,
        # because it is counted.
        for implementing in implementers:
            if not _possibly_same_model(reviewer.strip(), implementing):
                continue
            if has_implementer_set:
                description = "reviewer overlaps the implementer set"
            elif _model_key(reviewer.strip()) == _model_key(implementing):
                description = "reviewer and implementer are the same model"
            else:
                description = "reviewer and implementer may be the same model"
            bad.append(f"{source}: {description}; " + _independence_detail(reviewer.strip(), implementing))

    head = receipt.get("head")
    if head is not None:
        if not isinstance(head, str) or not re.fullmatch(r"[0-9a-f]{7,40}", head):
            bad.append(f"{source}: head {head!r} is not a git object name")

    if adapters:
        bad.extend(_validate_adapters(receipt, source, implementers, reviewer))
    if not adapters:
        direction = receipt.get("direction", DIRECTION_DEFAULT)
        if direction not in DIRECTIONS:
            bad.append(f"{source}: direction {direction!r} not in {DIRECTIONS}")
            return bad
        delegated = direction == DIRECTION_DELEGATED

        def _names(evidence: object, keys: tuple[str, ...]) -> bool:
            return isinstance(evidence, dict) and all(
                isinstance(evidence.get(k), str) and evidence[k].strip() for k in keys
            )

        # Where each identity came from. On the default direction the CODEX side is
        # the reviewer; on a delegated one it is the implementer and the reviewer is
        # a Claude session (issue #1383). Each pointer is shaped by the side it
        # names, so a receipt cannot carry one direction's evidence under the other
        # direction's label.
        reviewer_keys = ("session_id",) if delegated else ("thread_id", "rollout")
        if "reviewer_evidence" in receipt:
            evidence = receipt["reviewer_evidence"]
            if status == "skipped":
                bad.append(
                    f"{source}: a skipped run must not carry 'reviewer_evidence'; "
                    "no review happened"
                )
            elif not _names(evidence, reviewer_keys):
                bad.append(
                    f"{source}: reviewer_evidence {evidence!r} must name a non-empty "
                    + " and ".join(repr(k) for k in reviewer_keys)
                )

        if "scope" in receipt:
            scope = receipt["scope"]
            if status == "skipped":
                bad.append(
                    f"{source}: a skipped run must not carry 'scope'; no review happened"
                )
            elif delegated:
                # The CLI guard refuses `--scope` on the delegated lane (the
                # reviewer there is a Claude session, which has no sandbox probe
                # to measure) - the schema must refuse it too, or a hand-built
                # or historical receipt could carry it unchecked (counter-model
                # review, codex gpt-6.1-sol).
                bad.append(
                    f"{source}: a delegated receipt must not carry 'scope'; its "
                    "reviewer is a Claude session, which has no sandbox probe"
                )
            elif scope not in SCOPES:
                bad.append(f"{source}: scope {scope!r} not in {SCOPES}")

        if (status == "ran" and not delegated and "scope" not in receipt
                and isinstance(receipt.get("recorded_at"), str)
                and receipt["recorded_at"] >= SCOPE_REQUIRED_FROM):
            bad.append(
                f"{source}: a default-direction ran receipt recorded at or after "
                f"{SCOPE_REQUIRED_FROM} must carry 'scope' (issue #1461); a receipt "
                "without it says nothing about what the reviewer could see"
            )

        if "network" in receipt:
            network = receipt["network"]
            if status == "skipped":
                bad.append(
                    f"{source}: a skipped run must not carry 'network'; no review happened"
                )
            elif delegated:
                bad.append(
                    f"{source}: a delegated receipt must not carry 'network'; its "
                    "reviewer is a Claude session, which has no sandbox probe"
                )
            elif network not in NETWORKS:
                bad.append(f"{source}: network {network!r} not in {NETWORKS}")

        if "local_credentials" in receipt:
            local = receipt["local_credentials"]
            if status == "skipped":
                bad.append(
                    f"{source}: a skipped run must not carry 'local_credentials'; no review happened"
                )
            elif delegated:
                bad.append(
                    f"{source}: a delegated receipt must not carry 'local_credentials'; its "
                    "reviewer is a Claude session, which /codex:code_review did not launch"
                )
            elif local not in LOCAL_CREDENTIALS:
                bad.append(f"{source}: local_credentials {local!r} not in {LOCAL_CREDENTIALS}")

        if has_implementer_set:
            # Schema 4 is the Codex-rollout representation, plus registered custom-adapter
            # skipped multi-model receipts (#1886) which are validated by
            # _validate_role_adapter_evidence below. Hand-built Qwen/OpenCode sets remain refused.
            ev_obj = receipt.get("implementer_evidence")
            ev_rt = ev_obj.get("runtime") if isinstance(ev_obj, dict) else None
            reg = _adapter_registry()
            custom_skipped_set = (
                status == "skipped"
                and isinstance(ev_rt, str)
                and ev_rt not in ("claude", "codex")
                and reg.has(ev_rt)
            )
            if not custom_skipped_set:
                if not implementers or any(not item.startswith("codex/") for item in implementers):
                    bad.append(
                        f"{source}: schema 4 is recorded only for codex/ implementers "
                        "derived from one complete retained rollout"
                    )
                if not _names(receipt.get("implementer_evidence"), ("thread_id", "rollout")):
                    bad.append(
                        f"{source}: schema 4 requires implementer_evidence naming the Codex "
                        "thread and rollout from which the implementer set was derived"
                    )

        if delegated:
            # A delegated receipt exists BECAUSE a review happened: the supervising
            # Claude session is always present on that lane, so neither committed
            # skip reason (an inability to run the reviewer) can be true of it.
            if status != "ran":
                bad.append(
                    f"{source}: a delegated receipt records a review that happened; "
                    f"status {status!r} is not 'ran'"
                )
            evidence = receipt.get("implementer_evidence")
            harness = evidence.get("harness") if isinstance(evidence, dict) else None
            if harness is not None and not isinstance(harness, str):
                # Checked BEFORE the membership test (counter-model review): an
                # unhashable value would raise instead of being reported.
                bad.append(f"{source}: implementer_evidence harness {harness!r} is not a string")
            elif harness not in DELEGATED_EVIDENCE_KEYS:
                bad.append(f"{source}: implementer_evidence harness {harness!r} is not one this "
                           f"writer derives ({', '.join(k for k in DELEGATED_EVIDENCE_KEYS if k)} or Codex)")
            elif not _names(evidence, DELEGATED_EVIDENCE_KEYS[harness]):
                bad.append(
                    f"{source}: a delegated receipt must carry implementer_evidence naming a "
                    "non-empty " + " and ".join(repr(k) for k in DELEGATED_EVIDENCE_KEYS[harness])
                )
            elif harness and not implementers:
                bad.append(f"{source}: no usable implementer identity matches evidence harness {harness!r}")
            elif harness and any(not item.startswith(f"{harness}/") for item in implementers):
                bad.append(f"{source}: implementers {implementers!r} do not all match their "
                           f"evidence's harness {harness!r}")
            if not _names(receipt.get("reviewer_evidence"), ("session_id",)):
                bad.append(
                    f"{source}: a delegated receipt must carry reviewer_evidence "
                    "naming a non-empty 'session_id'"
                )
            # The direction is checkable against the identities themselves: on a
            # delegated lane the REVIEWER is the Claude session. A receipt saying
            # `delegated` while a non-Claude model reviewed is the default
            # direction mislabelled.
            if isinstance(reviewer, str) and reviewer.strip() \
                    and not reviewer.startswith("claude/"):
                bad.append(
                    f"{source}: a delegated receipt's reviewer {reviewer!r} is not a "
                    "Claude session; the supervising session is the reviewer"
                )
        elif "implementer_evidence" in receipt:
            # On the default direction it is recorded for a Codex implementer
            # (issue #1453) or a registered custom runtime adapter on skipped receipts (#1929).
            # A Claude implementer is derived from its transcript and carries none.
            evidence = receipt.get("implementer_evidence")
            ev_runtime = evidence.get("runtime") if isinstance(evidence, dict) else None
            registry = _adapter_registry()
            registered = (
                registry.get(ev_runtime)
                if isinstance(ev_runtime, str) and ev_runtime not in ("claude", "codex") and registry.has(ev_runtime)
                else None
            )
            if registered is not None and status == "skipped":
                bad.extend(
                    _validate_role_adapter_evidence("implementer", evidence, list(implementers), registry, source)
                )
            elif not implementers or any(not item.startswith("codex/") for item in implementers):
                bad.append(
                    f"{source}: 'implementer_evidence' on the default direction is "
                    "recorded only for a codex/ implementer (issue #1453); a Claude "
                    "implementer is derived from its session transcript"
                )
            elif not _names(receipt.get("implementer_evidence"), ("thread_id", "rollout")):
                bad.append(
                    f"{source}: a codex implementer's implementer_evidence must name a "
                    "non-empty 'thread_id' and 'rollout'"
                )
        elif status == "skipped":
            registry = _adapter_registry()
            custom_runtimes = set(registry.runtimes()) - {"claude", "codex"}
            claimed_custom = [
                ident.split("/", 1)[0]
                for ident in implementers
                if "/" in ident and ident.split("/", 1)[0] in custom_runtimes
            ]
            if claimed_custom:
                bad.append(
                    f"{source}: registered adapter runtime {claimed_custom[0]!r} requires "
                    "implementer_evidence on skipped receipts"
                )
    if status == "skipped":
        if receipt.get("skip_reason") not in SKIP_REASONS:
            bad.append(
                f"{source}: skip_reason {receipt.get('skip_reason')!r} not in {SKIP_REASONS}"
            )
        for absent in ("counts", "red_cases", "passes", "extra_passes_reason", "escalation"):
            if absent in receipt:
                bad.append(f"{source}: a skipped run must not carry {absent!r}")
        return bad

    passes = receipt.get("passes")
    reason = receipt.get("extra_passes_reason")
    if not isinstance(passes, int) or isinstance(passes, bool) or passes < 1:
        bad.append(f"{source}: passes is {passes!r}, expected a positive integer")
    elif passes > PASSES_HARD_CEILING and not legacy:
        # Beyond the ceiling only as an ESCALATED record (issue #1700): the
        # ruling fields, within the raised cap and the outer bound, and still
        # with the reason every pass beyond 2 owes.
        bad.extend(
            f"{source}: {problem}"
            for problem in escalation_problems(passes, receipt.get("escalation"))
        )
        if not (isinstance(reason, str) and reason.strip()):
            bad.append(
                f"{source}: passes is {passes}, beyond the cap of 2, and carries no "
                "'extra_passes_reason' saying why the extra passes were requested"
            )
    elif "escalation" in receipt:
        bad.append(
            f"{source}: 'escalation' requires a current schema"
            if legacy else
            f"{source}: 'escalation' is only for passes beyond {PASSES_HARD_CEILING} "
            f"(passes is {passes})"
        )
    elif passes > 2 and not (isinstance(reason, str) and reason.strip()):
        # Two passes is the documented cap: each one spends the user's quota,
        # and an unbounded loop is how a review stage becomes a cost centre.
        # A pass beyond it is recordable only with the reason it was asked for
        # (issue #1400): refusing it made the receipt under-report a review
        # that happened and found something (#1320's pass 3).
        bad.append(
            f"{source}: passes is {passes}, beyond the cap of 2, and carries no "
            "'extra_passes_reason' saying why the extra pass was requested"
        )
    elif passes <= 2 and "extra_passes_reason" in receipt:
        bad.append(
            f"{source}: 'extra_passes_reason' is only for passes beyond the cap of 2 "
            f"(passes is {passes})"
        )

    counts = receipt.get("counts")
    if not isinstance(counts, dict):
        bad.append(f"{source}: missing 'counts' object")
    else:
        for key in COUNTS:
            v = counts.get(key)
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                bad.append(f"{source}: counts.{key} is {v!r}, expected a non-negative int")

        # Dispositions span all passes. The selected report sets a lower
        # bound only when it was parsed and all three counts are valid.
        kinds = selected_report_kind_counts(receipt)
        if (kinds is not None and (new_write or not _historical_dispositions(receipt.get("recorded_at")))
                and all(type(counts.get(key)) is int for key in COUNTS)):
            total = sum(counts[key] for key in COUNTS)
            findings = sum(kinds.values())
            if total < findings:
                bad.append(f"{source}: {total} dispositions for {findings} selected report findings "
                           "(counts_by_kind) - account for every finding")

    red = receipt.get("red_cases")
    if not isinstance(red, dict):
        bad.append(f"{source}: missing 'red_cases' object")
    else:
        prop, cov = red.get("proposed"), red.get("already_covered")
        for name, v in (("proposed", prop), ("already_covered", cov)):
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                bad.append(f"{source}: red_cases.{name} is {v!r}, expected a non-negative int")
        if isinstance(prop, int) and isinstance(cov, int) and not isinstance(prop, bool) \
                and not isinstance(cov, bool) and cov > prop:
            # The diversity number is `already_covered / proposed`. Covered
            # exceeding proposed makes that ratio exceed 1 and silently corrupts
            # the only measurement that can tell an excellent reviewer from an
            # uncritical author.
            bad.append(
                f"{source}: red_cases.already_covered ({cov}) exceeds proposed ({prop})"
            )
    return bad


def _derive_head(explicit: str | None, cwd: Path | None = None) -> tuple[str | None, str | None]:
    """The commit this review was taken against, DERIVED rather than asserted.

    `--head` exists as an override for tests, but nothing in the flow passes it
    and nothing should have to: the only receipt-write call site lives in
    `.claude/commands/flow/auto.md`, and requiring a flag there would have made
    this field depend on a document being edited in lockstep with this script -
    the same "a marker written by the thing being measured" trap #1048 removed
    from `--reviewer`. Deriving it here means an existing call site produces a
    receipt the finish gate can use, with no edit at all.

    Returns `(head, warning)`. A head that cannot be derived is NOT fatal: the
    receipt is still a valid record of a review, it simply cannot satisfy the
    finish gate's enrolment check for a commit. That is said out loud rather
    than left for the gate to report as a bare `missing` later.
    """
    if explicit:
        return explicit, None
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(cwd) if cwd else None,
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"could not run git to derive the reviewed commit: {exc}"
    if out.returncode != 0:
        return None, "not a git checkout, so no reviewed commit could be derived"
    head = out.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{7,40}", head):
        return None, f"git returned {head!r}, which is not an object name"
    return head, None


def _tracking_state(path: Path) -> tuple[str, str | None]:
    """Whether git tracks the receipt just written: (state, reason).

    `tests/test_counter_model_review.py` requires every committed receipt to be
    TRACKED, and nothing here used to say that a fresh one is not (issue
    #1269). The helper WARNS and never stages (orchestrator ruling on #1269):
    it runs mid-flow, sometimes while an index is being built, and an index
    mutated behind the caller's back is a harder surprise to see than an
    untracked file.

    Three states, not two. Not being in a work tree, or git failing, is
    `unknown` - never `tracked`, which would be a green for a check that did
    not run.
    """
    where = str(path.parent)
    try:
        inside = subprocess.run(
            ["git", "-C", where, "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True, timeout=10,
        )
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return "unknown", "not inside a git work tree"
        listed = subprocess.run(
            ["git", "-C", where, "ls-files", "--error-unmatch", "--", path.name],
            capture_output=True, text=True, timeout=10,
        )
        if listed.returncode == 0:
            return "tracked", None
        ignored = subprocess.run(
            ["git", "-C", where, "check-ignore", "-q", "--", path.name],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return "unknown", f"could not run git: {exc}"
    if ignored.returncode == 0:
        return "untracked", (
            "ignored by a .gitignore rule, so a plain `git add` will skip it "
            "silently; add a !negation for this directory"
        )
    if ignored.returncode == 1:
        return "untracked", f"stage it: git add {path}"
    return "unknown", f"git check-ignore exited {ignored.returncode}"


def _same_run_receipt(out_dir: Path, branch: str, head: str) -> Path | None:
    """An existing `ran` receipt for this (branch, head), if one is on disk.

    ONE RUN, ONE RECEIPT (issue #1269; Nit Store 5749736750). A run writes a
    single receipt carrying its final totals - `--passes 2` is how a re-review
    is recorded. A second `ran` receipt for the same branch at the same commit
    is a pass-1 receipt followed by a pass-2 one, and a corpus reader cannot
    tell that from two independent runs. A NEW head is a re-review of new
    commits and is a distinct run; a skip is an attempt that did not review, so
    a run after one is not a duplicate of it. Neither is refused.

    NOT A CONCURRENCY LOCK, deliberately (counter-model review, rejected with
    this reason). The scan and the exclusive create are two steps, so two
    writers for one (branch, head) in the same instant could both pass. The
    duplicate this exists for is SEQUENTIAL - one run writing after pass 1 and
    again after pass 2. Two simultaneous writers on one branch at one commit
    would be two sessions driving one checkout, which the #597 worktree claim
    already refuses upstream of this helper.
    """
    # ReceiptPathUnknown propagates: a directory that cannot be examined is not
    # one that holds no earlier run, and the writer refuses it rather than write.
    for name, raw in snapshot_receipt_directory(out_dir) or []:
        if isinstance(raw, Exception):
            continue
        try:
            data = load_receipt_json(raw)
        except ValueError:
            continue
        if (isinstance(data, dict) and data.get("status") == "ran"
                and data.get("branch") == branch
                and _same_commit(data.get("head"), head)):
            return out_dir / name
    return None


def _same_commit(a: object, b: object) -> bool:
    """Two object names for one commit, abbreviated or full (counter-model review).

    `validate` accepts 7 to 40 hex characters and the corpus holds both shapes
    (65 full, 1 abbreviated at #1269), so `abc1234` and its full SHA must match.
    An abbreviation IS a prefix of the name it abbreviates - git's own rule -
    so a prefix test decides it without needing a repository to resolve in.
    """
    if not (isinstance(a, str) and isinstance(b, str)):
        return False
    a, b = a.lower(), b.lower()
    short, full = sorted((a, b), key=len)
    return len(short) >= 7 and full.startswith(short)


#: The delegated harnesses whose streams this writer can attribute (issue #1454),
#: with the evidence keys a receipt must carry for each. Codex records carry no
#: `harness` key - every delegated receipt before #1454 is Codex.
DELEGATED_EVIDENCE_KEYS = {
    None: ("thread_id", "rollout"),
    "qwen-code": ("harness_version", "session_id", "transcript"),
    "opencode": ("harness_version", "session_id", "database"),
}


def _stream_records(text: str) -> tuple[list[dict], int]:
    """`(event records, DAMAGED event line count)` of a JSONL stream (#1454).

    The lanes write the harness's stderr into the same file (`2>&1`), so a line
    that does not open like an event is a diagnostic and is skipped - stderr often
    starts with `[` (`[WARN] ...`), so only `{` opens one. A line that DOES open
    like an event but does not parse to an object is DAMAGED: it might have named another session or harness, so the
    caller refuses rather than attributing from the records that survived.
    """
    records: list[dict] = []
    damaged = 0
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("{"):
            continue
        try:
            record = json.loads(stripped)
        except ValueError:
            damaged += 1
            continue
        if isinstance(record, dict):
            records.append(record)
        else:
            damaged += 1
    return records, damaged


#: Session identifiers as each harness writes them (measured): Qwen Code a UUID,
#: OpenCode `ses_` plus an alphanumeric id. Checked BEFORE any lookup, so an id
#: is never used as a pattern (counter-model review).
QWEN_SESSION_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
OPENCODE_SESSION_RE = re.compile(r"ses_[A-Za-z0-9]+")


def _stream_harness(records: list[dict]) -> tuple[str | None, str | None]:
    """Which harness wrote this stream, read from the stream's OWN shape (#1454).

    Codex: a `thread.started` record with a thread id. Qwen Code: a
    `system`/`init` record carrying `qwen_code_version`. OpenCode: step/text/tool
    events carrying a `sessionID`. Exactly one shape must match - a stream that
    looks like none, or like two, is refused rather than guessed at.
    """
    found = set()
    for r in records:
        if r.get("type") == "thread.started" and r.get("thread_id"):
            found.add("codex")
        elif r.get("type") == "system" and r.get("subtype") == "init" and "qwen_code_version" in r:
            found.add("qwen-code")
        elif r.get("sessionID") and r.get("type") in ("step_start", "text", "tool_use", "step_finish"):
            found.add("opencode")
    if len(found) == 1:
        return next(iter(found)), None
    if not found:
        return None, ("names no harness this writer recognises (no Codex thread_id, no "
                      "Qwen Code init, no OpenCode sessionID)")
    return None, f"carries the shapes of more than one harness ({', '.join(sorted(found))})"


def _derive_qwen_code(records: list[dict], projects_dir: Path) -> tuple[str | None, dict | None, str | None]:
    """`qwen-code/<model>` from a Qwen Code stream-json run and its own transcript.

    Measured on qwen 0.15.10 (fixtures under tests/fixtures/delegated-streams):
    the stream's `system/init.model` and each assistant record's `model` in the
    persisted transcript `<projects>/<cwd-slug>/chats/<session_id>.jsonl` name
    the REQUESTED model - the same basis as Codex `turn_context`. Both must be
    present, agree with each other, and agree across every assistant record.
    """
    inits = [r for r in records if r.get("type") == "system" and r.get("subtype") == "init"]
    raw_sessions = [r.get("session_id") for r in records if "session_id" in r]
    if any(not (isinstance(s, str) and QWEN_SESSION_RE.fullmatch(s)) for s in raw_sessions):
        return None, None, "a Qwen Code record carries a session_id that is not the measured UUID form"
    sessions = set(raw_sessions)
    if len(inits) != 1:
        return None, None, f"expected one Qwen Code init record, found {len(inits)}"
    if len(sessions) != 1:
        return None, None, f"expected one Qwen Code session_id, found {len(sessions)}"
    init = inits[0]
    session_id = next(iter(sessions))
    stream_model = init.get("model")
    version = init.get("qwen_code_version")
    if not (isinstance(stream_model, str) and stream_model.strip()):
        return None, None, "the Qwen Code init record declares no model"
    if not (isinstance(version, str) and version.strip()):
        return None, None, "the Qwen Code init record declares no qwen_code_version"
    try:
        # LITERAL lookup, never a glob of the id (counter-model review).
        matches = sorted(
            d / "chats" / f"{session_id}.jsonl" for d in projects_dir.iterdir()
            if (d / "chats" / f"{session_id}.jsonl").is_file()
        )
    except OSError as exc:
        return None, None, f"cannot search Qwen Code projects directory {projects_dir}: {exc}"
    if len(matches) != 1:
        return None, None, (f"expected one Qwen Code transcript for session {session_id!r} under "
                            f"{projects_dir}, found {len(matches)}")
    try:
        strict, reason = _strict_records(matches[0].read_text(encoding="utf-8"))
    except OSError as exc:
        return None, None, f"cannot read Qwen Code transcript {matches[0]}: {exc}"
    if strict is None:
        return None, None, f"Qwen Code transcript {matches[0]}: {reason}; refusing to attribute"
    transcript = strict
    assistants = [r for r in transcript if r.get("type") == "assistant"]
    if not assistants:
        return None, None, f"Qwen Code transcript {matches[0]} holds no assistant record"
    raw_models = [r.get("model") for r in assistants]
    if any(not (isinstance(m, str) and m.strip()) for m in raw_models):
        return None, None, f"an assistant record in {matches[0]} declares no model"
    models = set(raw_models)
    if len(models) != 1:
        return None, None, f"assistant records in {matches[0]} disagree ({', '.join(sorted(models))})"
    model = next(iter(models))
    if model != stream_model:
        return None, None, (f"the stream's init model {stream_model!r} disagrees with the "
                            f"transcript's {model!r}")
    evidence = {"harness": "qwen-code", "harness_version": version, "session_id": session_id,
                "transcript": matches[0].relative_to(projects_dir).as_posix()}
    return f"qwen-code/{model}", evidence, None


def _derive_opencode(records: list[dict], db_path: Path) -> tuple[str | None, dict | None, str | None]:
    """`opencode/<provider>/<model>` from an OpenCode run and its own database.

    Measured on opencode 1.18.32: the `--format json` stream carries NO model,
    only a `sessionID`; the model is on that session's assistant rows in the
    SQLite `message` table (`providerID`, `modelID`). The database is opened
    READ-ONLY, and a schema that is not the one measured is refused: a drifted
    schema must read as refused, never as a different model.
    """
    import sqlite3

    raw_sessions = [r.get("sessionID") for r in records if "sessionID" in r]
    if any(not (isinstance(s, str) and OPENCODE_SESSION_RE.fullmatch(s)) for s in raw_sessions):
        return None, None, "an OpenCode record carries a sessionID that is not the measured ses_ form"
    sessions = set(raw_sessions)
    if len(sessions) != 1:
        return None, None, f"expected one OpenCode sessionID in the stream, found {len(sessions)}"
    session_id = next(iter(sessions))
    if not db_path.is_file():
        return None, None, f"no OpenCode database at {db_path}"
    try:
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            columns = {table: {row[1] for row in db.execute(f"pragma table_info('{table}')")}
                       for table in ("message", "session")}
            if not {"session_id", "data"} <= columns["message"] or not {"id", "version"} <= columns["session"]:
                return None, None, (f"OpenCode database {db_path} does not have the measured schema "
                                    "(message.session_id/data, session.id/version); refusing rather "
                                    "than guessing")
            rows = db.execute("select data from message where session_id = ?", (session_id,)).fetchall()
            version_row = db.execute("select version from session where id = ?", (session_id,)).fetchone()
        finally:
            db.close()
    except sqlite3.Error as exc:
        return None, None, f"cannot read OpenCode database {db_path}: {exc}"
    if not (version_row and isinstance(version_row[0], str) and version_row[0].strip()):
        return None, None, f"OpenCode session {session_id!r} has no version in {db_path}"
    pairs = set()
    for (data,) in rows:
        try:
            message = json.loads(data)
        except (TypeError, ValueError):
            return None, None, f"an OpenCode message row for {session_id!r} is not JSON"
        if isinstance(message, dict) and message.get("role") == "assistant":
            provider, model_id = message.get("providerID"), message.get("modelID")
            if not (isinstance(provider, str) and provider and isinstance(model_id, str) and model_id):
                return None, None, (f"an assistant message in session {session_id!r} declares no "
                                    "provider or model")
            pairs.add((provider, model_id))
    if not pairs:
        return None, None, f"OpenCode session {session_id!r} has no assistant message in {db_path}"
    if any(not (isinstance(a, str) and a and isinstance(b, str) and b) for a, b in pairs):
        return None, None, f"an assistant message in session {session_id!r} declares no provider or model"
    if len(pairs) != 1:
        return None, None, (f"assistant messages in session {session_id!r} disagree "
                            f"({', '.join(sorted('/'.join(pair) for pair in pairs))})")
    provider, model = next(iter(pairs))
    evidence = {"harness": "opencode", "harness_version": version_row[0], "session_id": session_id,
                "database": db_path.name}
    return f"opencode/{provider}/{model}", evidence, None


def _implementer_source(args: argparse.Namespace) -> tuple[str, str, str | None]:
    """Which session implemented: `("claude", session_id)` or `("codex", thread_id)`.

    An explicit flag decides. Without one, the environment does - and the
    environment is often AMBIGUOUS in this fleet (issue #1453, measured): a codex
    process launched from a Claude session inherits `CLAUDE_CODE_SESSION_ID`
    and also gets its own `CODEX_THREAD_ID`. Picking either silently would
    attribute the work to a session that may not have written it, so both set
    is refused, and the refusal names the exact flag for each side. Neither set
    is refused too: an identity is derived, never assumed.
    """
    if args.implementer_session_id:
        return "claude", args.implementer_session_id, None
    if args.implementer_thread_id:
        return "codex", args.implementer_thread_id, None
    claude_id = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    codex_id = os.environ.get("CODEX_THREAD_ID", "").strip()
    agy_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    if claude_id and codex_id and not agy_id:
        return "", "", (
            "ambiguous implementer: both CLAUDE_CODE_SESSION_ID and CODEX_THREAD_ID "
            "are set (a codex process launched from a Claude session sees both). "
            "Name the session that wrote the change: "
            '--implementer-thread-id "$CODEX_THREAD_ID" if Codex implemented, or '
            '--implementer-session-id "$CLAUDE_CODE_SESSION_ID" if Claude did'
        )
    active_env = [
        (name, rt, val)
        for name, rt, val in (
            ("CLAUDE_CODE_SESSION_ID", "claude", claude_id),
            ("CODEX_THREAD_ID", "codex", codex_id),
            ("ANTIGRAVITY_CONVERSATION_ID", "agy", agy_id),
        )
        if val
    ]
    if len(active_env) > 1:
        names = ", ".join(name for name, _, _ in active_env)
        return "", "", (
            f"ambiguous implementer: multiple session variables are set ({names}). "
            "Name the session that wrote the change explicitly with "
            "--implementer-agy-conversation-id, --implementer-thread-id, or --implementer-session-id"
        )
    if len(active_env) == 1:
        _, rt, val = active_env[0]
        return rt, val, None
    return "", "", (
        "missing implementer identity; supply --implementer-session-id (a Claude "
        "session), --implementer-thread-id (a Codex session), or "
        "--implementer-agy-conversation-id (an AGY conversation), or run where "
        "CLAUDE_CODE_SESSION_ID, CODEX_THREAD_ID, or ANTIGRAVITY_CONVERSATION_ID is set"
    )


def cmd_write(args: argparse.Namespace) -> int:
    adapters = args.status == "ran"
    if adapters:
        try:
            implementing, args.implementer_evidence, _ = _adapter(args, "implementer")
            reviewing, args.reviewer_evidence, review_records = _adapter(args, "reviewer")
            if len(reviewing) != 1:
                raise EvidenceUnknown("reviewer evidence must resolve exactly one model")
            if not args.scope and args.reviewer_exec_log and args.reviewer_evidence["runtime"] == "codex":
                print("counter-model-receipt: --status ran requires --scope with a Codex exec reviewer",
                      file=sys.stderr)
                return EXIT_USAGE
            args.scope = args.scope or "unverified"
            args.implementer = implementing[0] if len(implementing) == 1 else implementing
            args.reviewer = reviewing[0]
            for implemented_by in implementing:
                if _possibly_same_model(args.reviewer, implemented_by):
                    raise EvidenceRefused(
                        "reviewer overlaps the implementer set; "
                        + _independence_detail(args.reviewer, implemented_by)
                    )
            args.adapter_records = True
            args.network = args.network or "unverified"
            args.local_credentials = args.local_credentials or "unknown"
        except (EvidenceUnknown, OSError, UnicodeError, ValueError, TypeError, KeyError, AttributeError) as exc:
            _evidence_error(exc)
            return EXIT_INVALID
    if adapters and args.reviewer_exec_log and args.reviewer_evidence["runtime"] == "codex":
        # Re-measure the caller's pre-run scope CLAIM against the same exec
        # log the reviewer identity was just derived from (issue #1400): a
        # probe that passed before the review started is not trusted alone
        # for the review's whole duration.
        if getattr(args, "scope", None) == "full":
            exec_text = args.reviewer_exec_log.read_text(encoding="utf-8")
            failures, examined = _mid_run_sandbox_failures(exec_text)
            denials = _mid_run_read_denials(exec_text)
            if failures:
                print(
                    f"counter-model-receipt: NOTE - downgrading scope 'full' to "
                    f"'diff-only': {failures} of {examined} command_execution "
                    f"item(s) in {args.reviewer_exec_log} could not launch the "
                    "sandboxed exec process (exit_code -1), the same failure "
                    "mode the pre-run probe checks for, so the claimed scope "
                    "did not hold for the review's whole duration",
                    file=sys.stderr,
                )
                args.scope = "diff-only"
            elif denials:
                print(
                    f"counter-model-receipt: NOTE - downgrading scope 'full' to "
                    f"'unverified': {denials} command(s) in {args.reviewer_exec_log} "
                    "printed a read diagnostic naming a checkout path, so read access could not be verified "
                    "for the whole review (issue #1461)",
                    file=sys.stderr,
                )
                args.scope = "unverified"
            elif examined == 0:
                # A re-measurement with nothing to examine is not a
                # confirmation: "0 failed of 0 examined" and "0 failed of 10
                # examined" are different claims, and only the second one
                # actually re-measured anything (counter-model review, codex
                # gpt-6.1-sol).
                print(
                    f"counter-model-receipt: NOTE - downgrading scope 'full' to "
                    f"'unverified': {args.reviewer_exec_log} carries no "
                    "command_execution item at all, so there is no mid-run "
                    "evidence to re-measure the pre-run probe's claim against",
                    file=sys.stderr,
                )
                args.scope = "unverified"
    elif not adapters:
        args.reviewer = None
        args.reviewer_evidence = None

    if not adapters:
        registry = _adapter_registry()
        explicit_custom = [
            kind
            for kind in _role_selector_kinds(registry, "implementer")
            if kind not in ("session_id", "thread_id", "rollout", "exec_log", "facts")
            and getattr(args, f"implementer_{kind}", None) is not None
        ]
        if explicit_custom or getattr(args, "implementer_agy_packet", None) is not None:
            try:
                implementing, args.implementer_evidence, _ = _adapter(args, "implementer")
                args.implementer = implementing[0] if len(implementing) == 1 else implementing
            except (EvidenceUnknown, OSError, UnicodeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                _evidence_error(exc)
                return EXIT_INVALID
        else:
            side, ident, error = _implementer_source(args)
            if error is not None:
                print(f"counter-model-receipt: {error}", file=sys.stderr)
                return EXIT_INVALID
            if side == "agy":
                try:
                    implementing, args.implementer_evidence, _ = _adapter(args, "implementer")
                    args.implementer = implementing[0] if len(implementing) == 1 else implementing
                except (EvidenceUnknown, OSError, UnicodeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                    _evidence_error(exc)
                    return EXIT_INVALID
            elif side == "codex":
                sessions_dir = args.codex_sessions_dir or _default_codex_sessions_dir()
                implementer, evidence, error = _derive_codex_from_thread(
                    ident, sessions_dir, role="implementer",
                    flow_args=args if getattr(args, "implementer_flow_run", None) else None,
                    implementer_set=not getattr(args, "implementer_flow_run", None),
                )
                if error is not None:
                    print(f"counter-model-receipt: implementer thread: {error}", file=sys.stderr)
                    return EXIT_INVALID
                args.implementer_evidence = evidence
                args.implementer = implementer
            else:
                projects_dir = args.claude_projects_dir or _default_claude_projects_dir()
                implementer, error = _derive_implementer_from_session(ident, projects_dir)
                if error is not None:
                    print(f"counter-model-receipt: {error}", file=sys.stderr)
                    return EXIT_INVALID
                args.implementer = implementer

    if adapters:
        try:
            args.reviewed_artifact = _artifact_binding(args, args.reviewer_evidence, review_records)
            report_record = args.reviewed_artifact["report_record"]
            report_text = _review_report_text(review_records[report_record - 1], args.reviewer_evidence["runtime"])
            verdict, findings = parse_review(report_text)
            kinds = {kind: sum(f["kind"] == kind for f in findings)
                     for kind in (*FINDING_KINDS, "unstated")} \
                if verdict in (PARSE_CLEAN, PARSE_FINDINGS) else None
            args.counts_by_kind = {"scope": "selected_report", "report_record": report_record, "kinds": kinds}
        except (EvidenceUnknown, OSError, UnicodeError, ValueError, TypeError, KeyError,
                AttributeError, subprocess.SubprocessError) as exc:
            _evidence_error(exc)
            return EXIT_INVALID
    args.head, head_warning = _derive_head(getattr(args, "head", None))
    if head_warning:
        print(
            f"counter-model-receipt: {head_warning}; this receipt will not satisfy "
            "the finish gate's counter-model enrolment check (issue #1171)",
            file=sys.stderr,
        )

    receipt = build(args)
    problems = validate(receipt, "new receipt", required=getattr(args, "required", False), new_write=True)
    if problems:
        for p in problems:
            print(f"counter-model-receipt: {p}", file=sys.stderr)
        return EXIT_INVALID

    out_dir = Path(args.dir)
    # A head that could not be derived cannot be matched, so no duplicate can
    # be established; the warning above already says this receipt is weaker.
    try:
        if receipt["status"] == "ran" and receipt.get("head"):
            existing = _same_run_receipt(out_dir, receipt["branch"], receipt["head"])
            if existing is not None:
                print(
                    f"counter-model-receipt: {existing} already records a `ran` review "
                    f"of branch {receipt['branch']!r} at {receipt['head']}; one run "
                    "writes ONE receipt with its final totals (use --passes 2 for a "
                    "re-review). Refusing to record the same run twice.",
                    file=sys.stderr,
                )
                return EXIT_INVALID
        # Serialise and bound-check BEFORE creating anything: a refused receipt
        # must not leave an empty receipts directory, which would flip an
        # unenrolled repository from not-enrolled to missing (agy review, #2170).
        try:
            body = encode_receipt(receipt)
        except ValueError as exc:
            print(f"counter-model-receipt: refusing to write - {exc}", file=sys.stderr)
            return EXIT_INVALID
        # The same strict walk as every reader (#2170): a receipt is never
        # written through a symlinked or non-directory component.
        dirfd = open_receipt_directory(out_dir, create=True)
    except ReceiptPathUnknown as exc:
        print(f"counter-model-receipt: refusing to write - the receipts path {out_dir} "
              f"cannot be examined: {exc}", file=sys.stderr)
        return EXIT_INVALID
    if dirfd is None:
        print(f"counter-model-receipt: refusing to write - could not create {out_dir}", file=sys.stderr)
        return EXIT_INVALID
    # EXCLUSIVE CREATE, and a run id in the name. The first cut keyed the file on
    # a second-resolution timestamp plus the issue, and wrote with write_text:
    # two runs for one issue inside the same second - or two runs replaying the
    # same --at, which the tests do - both "succeeded" and left ONE file. A lost
    # run is invisible in a measurement whose whole purpose is counting runs.
    stamp = receipt["recorded_at"].replace(":", "")
    base = f"{stamp}-issue-{_slug(str(receipt['issue']))}"
    try:
        for attempt in range(100):
            suffix = "" if attempt == 0 else f"-{attempt}"
            name = f"{base}{suffix}.json"
            try:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | _CLOEXEC,
                             0o666, dir_fd=dirfd)
            except FileExistsError:
                continue
            except OSError as exc:
                print(f"counter-model-receipt: refusing to write - cannot create {out_dir / name} "
                      f"({exc.strerror})", file=sys.stderr)
                return EXIT_INVALID
            with os.fdopen(fd, "wb") as fh:
                fh.write(body)
            path = out_dir / name
            break
        else:
            print(f"counter-model-receipt: could not find a free name for {base} after "
                  f"100 attempts; refusing to overwrite an existing receipt", file=sys.stderr)
            return EXIT_INVALID
    finally:
        os.close(dirfd)
    facts_evidence = receipt.get("implementer_evidence")
    if (
        isinstance(facts_evidence, dict)
        and facts_evidence.get("kind") == "rollout_facts"
        and facts_evidence.get("cli_version_measured") is False
    ):
        print(_facts_unmeasured_warning(facts_evidence["cli_version"]), file=sys.stderr)
    print(f"COUNTER_MODEL_RECEIPT: {path}")
    print(f"COUNTER_MODEL_STATUS: {receipt['status']}")
    tracked, reason = _tracking_state(path)
    print(f"COUNTER_MODEL_TRACKED: {tracked}" + (f" ({reason})" if reason else ""))
    if tracked != "tracked":
        print(
            f"counter-model-receipt: WARNING - receipt is {tracked}: {reason}. "
            "The suite requires every committed receipt to be tracked; this "
            "helper does not stage it.",
            file=sys.stderr,
        )
    return EXIT_OK


def cmd_audit_flow(args: argparse.Namespace) -> int:
    """Re-derive the captured source prefix; hashes do not authenticate its author."""
    try:
        receipt = load_receipt_json(read_receipt_file(args.receipt))
        _flow_need(isinstance(receipt, dict), "receipt is not an object")
        problems = validate(receipt, str(args.receipt))
        _flow_need(not problems, "; ".join(problems))
        evidence = receipt.get("implementer_evidence", {})
        proof = evidence.get("flow_scope")
        _flow_need(isinstance(proof, dict), "receipt has no fresh-flow evidence")
        sessions = (args.codex_sessions_dir or _default_codex_sessions_dir()).resolve()
        relative = Path(evidence["rollout"])
        _flow_need(not relative.is_absolute() and ".." not in relative.parts, "unsafe rollout identity")
        source = (sessions / relative).resolve()
        _flow_need(source.is_relative_to(sessions), "rollout escapes sessions root")
        raw = source.read_bytes()
        size = proof["rollout_bytes"]
        _flow_need(len(raw) >= size and hashlib.sha256(raw[:size]).hexdigest() == proof["rollout_sha256"],
                   "captured rollout prefix changed or was truncated")
        scope_args = argparse.Namespace(issue=receipt["issue"], branch=receipt["branch"],
                                        head=receipt["head"], implementer_flow_run=proof["run_id"])
        snapshot = raw[:size].decode("utf-8")
        creation = json.loads(snapshot.splitlines()[proof["creation_line"] - 1])
        historical_path = _flow_fields(creation["payload"]["item"]["aggregated_output"])["WT_PATH"]
        _flow_need(historical_path.startswith("/"), "historical worktree path is not absolute")
        model, derived = _flow_scope_model(snapshot, evidence["thread_id"], scope_args, audit=True,
                                           historical_root=_flow_path(historical_path, audit=True))
        _flow_need(derived == proof and receipt["implementer"] == f"codex/{model}",
                   "re-derived flow evidence disagrees with receipt")
    except (FlowScopeRefused, OSError, UnicodeError, ValueError, KeyError, IndexError, TypeError,
            subprocess.SubprocessError, ReceiptPathUnknown) as exc:
        print(f"COUNTER_MODEL_FLOW_AUDIT: refused ({exc})", file=sys.stderr)
        return EXIT_INVALID
    print("COUNTER_MODEL_FLOW_AUDIT: verified captured prefix")
    return EXIT_OK


def cmd_review_patch(args: argparse.Namespace) -> int:
    """Produce exactly the artifact the writer independently recomputes."""
    try:
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"],
            stderr=subprocess.PIPE,
        )
        if dirty:
            raise EvidenceRefused("commit the issue's implementation checkpoint "
                                  "before producing a receipt-bound review patch")
        _, patch = _git_artifact(args.base, args.head or "HEAD", require_default_branch=False)
    except (EvidenceUnknown, EvidenceRefused, OSError, subprocess.SubprocessError) as exc:
        _evidence_error(exc)
        return EXIT_INVALID
    sys.stdout.buffer.write(patch)
    return EXIT_OK


def cmd_finding_kinds(args: argparse.Namespace) -> int:
    print("\n".join(FINDING_KINDS))
    return EXIT_OK


def cmd_parse(args: argparse.Namespace) -> int:
    try:
        text = Path(args.transcript).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"counter-model-receipt: cannot read {args.transcript}: {exc}", file=sys.stderr)
        print("COUNTER_MODEL_REVIEW: unparseable")
        return EXIT_INVALID

    verdict, findings = parse_review(text)
    print(f"COUNTER_MODEL_FINDINGS: {len(findings)}")
    for f in findings:
        print(f"COUNTER_MODEL_FINDING: [{f['severity']}] {f['title']}")
    for kind in (*FINDING_KINDS, "unstated"):
        print(f"COUNTER_MODEL_KIND: {kind} {sum(f['kind'] == kind for f in findings)}")
    print(f"COUNTER_MODEL_REVIEW: {verdict}")
    # An unparseable transcript is NOT a clean review and must not be recorded
    # as one; non-zero so a caller that forgets to read the verdict still stops.
    # A format mismatch is non-zero for the same reason: its findings were NOT
    # counted, so a caller reading only the exit code must not proceed as if
    # they had been.
    if verdict == PARSE_FORMAT_MISMATCH:
        print("counter-model-receipt: the Findings section carries findings in a shape "
              "this parser does not read - the review HAPPENED. Do not record it as a "
              "skip; see /flow:auto Step 5 item 1c.", file=sys.stderr)
    return EXIT_INVALID if verdict in (PARSE_UNPARSEABLE, PARSE_FORMAT_MISMATCH) else EXIT_OK


def render_receipt(
    receipt: dict,
    *,
    required: bool = False,
    repo_root: Path | None = None,
    archival: bool = False,
) -> str:
    problems = validate(receipt, required=required, repo_root=repo_root, archival=archival)
    if problems:
        raise EvidenceUnknown("; ".join(problems))

    def text(value: object) -> str:
        # Values are one field, never extra Markdown headings or raw HTML.
        return " ".join(str(value).split()).replace("`", "\\`").replace("<", "&lt;").replace(">", "&gt;")

    scope = receipt.get("scope", "unverified")
    network = receipt.get("network", "unverified")
    artifact = receipt.get("reviewed_artifact") if receipt.get("schema") == SCHEMA_ADAPTERS else None
    observation = artifact.get("tree_observation", {}) if isinstance(artifact, dict) else {}
    measured = observation.get("measurements", {})
    scope_note = "post-run observation" if measured else "historical recorded label; not remeasured"
    if not measured and scope == "full":
        scope = "unverified"
        scope_note = "historical recorded label=full; no retained scope observations"
    if not measured:
        network_note = "not measured in retained observations"
        if network != "unverified":
            network_note += "; historical recorded label=" + text(network)
        network = "unverified"
    elif measured.get("network_source") == "sandbox-probe-proxy":
        network_note = "sandbox-probe proxy; not a direct measurement of the review's network"
    else:
        network_note = "no verified network probe"
    reason = receipt.get("required_review_skip_reason")
    policy = "advisory; not merge approval"
    if required:
        if archival and not reason:
            policy = "archival record on default branch (not current merge approval)"
        else:
            policy = "honestly skipped: " + text(reason) if reason else "accepted"
            if receipt.get("review_limitations") and not reason:
                policy = "accepted with limitation: network not measured (no probe)"
            elif not measured and not reason:
                policy += " (historical record; not reverified)"
    counts = receipt.get("counts", {})
    evidence = receipt.get("implementer_evidence")
    facts_note = []
    if isinstance(evidence, dict) and evidence.get("kind") == "rollout_facts":
        note = ("Implementer facts: write-time authenticated fetch required; "
                "this output checks retained shape/digests only")
        obs_facts = (
            evidence.get("observation", {}).get("envelope", {}).get("observation", {}).get("facts", {})
            if isinstance(evidence.get("observation"), dict)
            else {}
        )
        cli_ver = evidence.get("cli_version") if "cli_version" in evidence else obs_facts.get("cli_version")
        cli_measured = (
            evidence.get("cli_version_measured")
            if "cli_version_measured" in evidence
            else facts_cli_version_is_measured(cli_ver)
        )
        if cli_measured is False and is_facts_cli_version(cli_ver):
            note += f"; unmeasured codex cli_version={text(cli_ver)}"
        facts_note = [note]
    rev_ev = receipt.get("reviewer_evidence")
    reviewer_cli_note: list[str] = []
    if (
        isinstance(rev_ev, dict)
        and isinstance(rev_ev.get("run_packet"), str)
        and rev_ev["run_packet"].strip()
        and isinstance(rev_ev.get("cli_version"), str)
        and rev_ev["cli_version"].strip()
        and (
            (rev_ev.get("runtime") == "agy" and rev_ev.get("kind") == "agy_conversation_id")
            or (rev_ev.get("runtime") == "claude" and rev_ev.get("kind") == "session_id")
        )
    ):
        ver = text(rev_ev["cli_version"])
        if rev_ev.get("runtime") == "agy" and type(rev_ev.get("cli_version_measured")) is bool:
            measured_label = "true" if rev_ev["cli_version_measured"] else "false"
            reviewer_cli_note = [f"Reviewer CLI: {ver} (measured={measured_label})"]
        elif rev_ev.get("runtime") == "claude":
            reviewer_cli_note = [f"Reviewer CLI: {ver}"]
    return "\n".join([
        "## Counter-model review", "",
        "Reviewer: " + text(receipt.get("reviewer") or "none (review skipped)"),
        *reviewer_cli_note,
        f"Scope: {scope} ({scope_note})",
        f"Network: {network} ({network_note})",
        "Required review policy: " + policy,
        *facts_note,
        "Status: " + text(receipt["status"]),
        "Passes: " + text(receipt.get("passes", "unverified")),
        "Red cases: " + ", ".join(
            f"{name}={receipt.get('red_cases', {}).get(name, 'unverified')}" for name in ("proposed", "already_covered")
        ),
        "Findings: " + ", ".join(f"{name}={counts.get(name, 'unverified')}" for name in COUNTS),
    ]) + "\n"


def cmd_render(args: argparse.Namespace) -> int:
    try:
        raw = read_receipt_file(args.receipt)
        receipt = load_receipt_json(raw)
        repo_root = _resolve_receipt_repo_root(args.receipt)
        archival = (
            _is_archival_default_branch_record(receipt, args.receipt, repo_root, raw)
            if args.required and isinstance(receipt, dict)
            else False
        )
        print(render_receipt(receipt, required=args.required, repo_root=repo_root, archival=archival), end="")
        print("Receipt: " + args.receipt.name)
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError, ReceiptPathUnknown) as exc:
        print(f"counter-model-receipt: {exc}", file=sys.stderr)
        print("COUNTER_MODEL_RENDER: unknown", file=sys.stderr)
        return EXIT_INVALID
    return EXIT_OK


def _recompute_agy_diff_sha256(
    repo_root: Path, merge_base: str, target_head: str
) -> tuple[str | None, str | None]:
    """Recompute the exact AGY review patch sha256 for merge_base..target_head from a local checkout."""
    git_base = [
        "git",
        "-C",
        str(repo_root),
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.untrackedCache=false",
        "-c",
        "protocol.allow=never",
    ]
    env = _offline_git_env()
    for label, commit in (("merge_base", merge_base), ("target_head", target_head)):
        try:
            probe = subprocess.run(
                [*git_base, "cat-file", "-e", f"{commit}^{{commit}}"],
                capture_output=True,
                env=env,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return None, f"cannot verify {label} commit {commit}: {exc}"
        if probe.returncode != 0:
            return None, f"{label} commit {commit} is not available in checkout {repo_root}"
    try:
        diff_proc = subprocess.run(
            [
                *git_base,
                "diff",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "--ignore-submodules=none",
                f"{merge_base}..{target_head}",
            ],
            capture_output=True,
            env=env,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"git diff failed: {exc}"
    if diff_proc.returncode != 0:
        err = (diff_proc.stderr or b"").decode("utf-8", errors="replace").strip()[:200]
        return None, f"git diff exited {diff_proc.returncode} ({err or 'no detail'})"
    return hashlib.sha256(diff_proc.stdout).hexdigest(), None


def _verify_receipt_against_packets_by_role(
    receipt: object,
    source: str,
    *,
    reviewer_agy_packet: Path | None = None,
    implementer_agy_packet: Path | None = None,
    reviewer_claude_packet: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, list[str]]:
    """Re-read supplied run packet(s) and return problems keyed by role (#2230)."""
    checks: list[tuple[str, str, Path]] = []
    if reviewer_agy_packet is not None:
        checks.append(("reviewer", "agy", reviewer_agy_packet))
    if implementer_agy_packet is not None:
        checks.append(("implementer", "agy", implementer_agy_packet))
    if reviewer_claude_packet is not None:
        checks.append(("reviewer", "claude", reviewer_claude_packet))
    by_role: dict[str, list[str]] = {"implementer": [], "reviewer": []}
    if not checks:
        return by_role
    if not isinstance(receipt, dict):
        for role, _rt, _pkt in checks:
            by_role[role].append(f"{source}: cannot verify packet against non-object receipt")
        return by_role

    for role, expected_runtime, packet_path in checks:
        bad = by_role[role]
        evidence = receipt.get(f"{role}_evidence")
        if not isinstance(evidence, dict):
            bad.append(f"{source}: missing {role}_evidence object for {expected_runtime} packet verification")
            continue
        if evidence.get("runtime") != expected_runtime:
            bad.append(
                f"{source}: {role}_evidence runtime {evidence.get('runtime')!r} disagrees with "
                f"{expected_runtime} packet"
            )
            continue
        try:
            if expected_runtime == "agy":
                pkt_source, bound = _load_bound_agy_packet(
                    packet_path,
                    role=role,
                    rejudge_measured=False,
                )
            else:
                pkt_source, bound = _load_bound_claude_packet(packet_path, role=role)
        except (EvidenceRefused, EvidenceUnknown, OSError, ValueError) as exc:
            bad.append(f"{source}: {role} packet {packet_path} rejected ({exc})")
            continue

        run_packet = evidence.get("run_packet")
        sources = evidence.get("sources")
        if not isinstance(run_packet, str) or not isinstance(sources, list) or not sources:
            bad.append(f"{source}: {role}_evidence is not bound to a run_packet source")
            continue
        pkt_entry = sources[0] if isinstance(sources[0], dict) else None
        if pkt_entry is None or pkt_entry.get("path") != run_packet:
            bad.append(f"{source}: {role}_evidence run_packet does not match sources[0]")
            continue
        if pkt_entry.get("sha256") != pkt_source["sha256"] or pkt_entry.get("bytes") != pkt_source["bytes"]:
            bad.append(
                f"{source}: {role}_evidence run_packet digest/size disagrees with {packet_path}"
            )
        if evidence.get("cli_version") != bound["cli_version"]:
            bad.append(
                f"{source}: {role}_evidence cli_version {evidence.get('cli_version')!r} "
                f"disagrees with packet {bound['cli_version']!r}"
            )
        if expected_runtime == "agy":
            if evidence.get("cli_version_measured") is not bound["cli_version_measured"]:
                bad.append(
                    f"{source}: {role}_evidence cli_version_measured "
                    f"{evidence.get('cli_version_measured')!r} disagrees with packet "
                    f"{bound['cli_version_measured']!r}"
                )
            if evidence.get("agy_conversation_id") != bound["conversation_id"]:
                bad.append(
                    f"{source}: {role}_evidence agy_conversation_id "
                    f"{evidence.get('agy_conversation_id')!r} disagrees with packet "
                    f"{bound['conversation_id']!r}"
                )
            if role == "reviewer":
                head_val = receipt.get("head")
                if not isinstance(head_val, str) or not re.fullmatch(r"[0-9a-f]{40}", head_val):
                    bad.append(
                        f"{source}: {role} AGY packet head unverifiable (receipt missing 40-hex head)"
                    )
                else:
                    pkt_head = (bound["packet"].get("source") or {}).get("head")
                    if pkt_head != head_val:
                        bad.append(
                            f"{source}: {role} AGY packet source.head {pkt_head!r} "
                            f"disagrees with receipt head {head_val!r}"
                        )
                artifact = receipt.get("reviewed_artifact")
                merge_base = artifact.get("merge_base") if isinstance(artifact, dict) else None
                target_head = artifact.get("target_head") if isinstance(artifact, dict) else None
                if (
                    not isinstance(merge_base, str)
                    or not re.fullmatch(r"[0-9a-f]{40}", merge_base)
                    or not isinstance(target_head, str)
                    or not re.fullmatch(r"[0-9a-f]{40}", target_head)
                ):
                    bad.append(
                        f"{source}: {role} AGY packet patch unverifiable "
                        "(receipt missing reviewed_artifact merge_base/target_head)"
                    )
                else:
                    effective_root = repo_root or _resolve_receipt_repo_root(Path(source)) or Path.cwd()
                    expected_agy_patch, diff_err = _recompute_agy_diff_sha256(
                        effective_root, merge_base, target_head
                    )
                    if diff_err is not None or expected_agy_patch is None:
                        bad.append(
                            f"{source}: {role} AGY packet patch unverifiable ({diff_err})"
                        )
                    else:
                        pkt_patch = (bound["packet"].get("source") or {}).get("patch_sha256")
                        if pkt_patch != expected_agy_patch:
                            bad.append(
                                f"{source}: {role} AGY packet source.patch_sha256 {pkt_patch!r} "
                                f"disagrees with checkout AGY diff {expected_agy_patch!r}"
                            )
        else:
            if evidence.get("session_id") != bound["session_id"]:
                bad.append(
                    f"{source}: {role}_evidence session_id {evidence.get('session_id')!r} "
                    f"disagrees with packet {bound['session_id']!r}"
                )
            reviewer_id = receipt.get("reviewer")
            if not isinstance(reviewer_id, str) or not reviewer_id.startswith("claude/"):
                bad.append(
                    f"{source}: receipt missing valid claude/ reviewer identity for Claude packet check"
                )
            else:
                rec_bare = _bare_model(reviewer_id.removeprefix("claude/"))
                pkt_bare = _bare_model(str(bound["model"]).removeprefix("claude/"))
                if rec_bare != pkt_bare:
                    bad.append(
                        f"{source}: receipt reviewer {reviewer_id!r} disagrees with "
                        f"Claude packet model {bound['model']!r}"
                    )
            head_val = receipt.get("head")
            if not isinstance(head_val, str) or not re.fullmatch(r"[0-9a-f]{40}", head_val):
                bad.append(
                    f"{source}: {role} Claude packet head unverifiable (receipt missing 40-hex head)"
                )
            else:
                pkt_head = (bound["packet"].get("source") or {}).get("head")
                if pkt_head != head_val:
                    bad.append(
                        f"{source}: {role} Claude packet source.head {pkt_head!r} "
                        f"disagrees with receipt head {head_val!r}"
                    )
            artifact = receipt.get("reviewed_artifact")
            art_patch = artifact.get("patch_sha256") if isinstance(artifact, dict) else None
            if not isinstance(art_patch, str) or not re.fullmatch(r"[0-9a-f]{64}", art_patch):
                bad.append(
                    f"{source}: {role} Claude packet patch unverifiable "
                    "(receipt missing 64-hex reviewed_artifact.patch_sha256)"
                )
            else:
                pkt_patch = (bound["packet"].get("source") or {}).get("patch_sha256")
                if pkt_patch != art_patch:
                    bad.append(
                        f"{source}: {role} Claude packet source.patch_sha256 {pkt_patch!r} "
                        f"disagrees with receipt reviewed_artifact.patch_sha256 {art_patch!r}"
                    )
    return by_role


def _verify_receipt_against_packets(
    receipt: object,
    source: str,
    *,
    reviewer_agy_packet: Path | None = None,
    implementer_agy_packet: Path | None = None,
    reviewer_claude_packet: Path | None = None,
    repo_root: Path | None = None,
) -> list[str]:
    """Flat list wrapper over per-role packet verification (#2230)."""
    by_role = _verify_receipt_against_packets_by_role(
        receipt,
        source,
        reviewer_agy_packet=reviewer_agy_packet,
        implementer_agy_packet=implementer_agy_packet,
        reviewer_claude_packet=reviewer_claude_packet,
        repo_root=repo_root,
    )
    return [*by_role["implementer"], *by_role["reviewer"]]


def _packet_verification_coverage(
    receipt: object,
    *,
    reviewer_agy_packet: Path | None = None,
    implementer_agy_packet: Path | None = None,
    reviewer_claude_packet: Path | None = None,
    role_problems: dict[str, list[str]] | None = None,
    offline_valid: bool = True,
) -> tuple[list[str], list[str]]:
    """Report (verified, unchecked) packet-bound roles (#2230).

    Structural rule: a role is marked verified ONLY when the whole receipt passed
    offline validation AND that role's live packet comparison found no problem.
    When offline validation fails for any reason, no role is ever verified.
    """
    if not isinstance(receipt, dict):
        return [], []
    verified: list[str] = []
    unchecked: list[str] = []
    supplied = {
        ("reviewer", "agy"): reviewer_agy_packet is not None,
        ("implementer", "agy"): implementer_agy_packet is not None,
        ("reviewer", "claude"): reviewer_claude_packet is not None,
    }
    for role in ("implementer", "reviewer"):
        ev = receipt.get(f"{role}_evidence")
        if not isinstance(ev, dict):
            continue
        if not (_PACKET_EVIDENCE_KEYS & set(ev)):
            continue
        raw_runtime = ev.get("runtime")
        runtime = raw_runtime if isinstance(raw_runtime, str) and raw_runtime in _PACKET_STATUS_RUNTIMES else "invalid"
        label = f"{role}:{runtime}"
        if offline_valid and supplied.get((role, runtime), False):
            if not (role_problems or {}).get(role):
                verified.append(label)
        else:
            unchecked.append(label)
    return verified, unchecked


def cmd_validate(args: argparse.Namespace) -> int:
    single = getattr(args, "file", None)
    entries: list[tuple[Path, bytes | Exception]] = []
    if single is not None:
        try:
            entries.append((Path(single), read_receipt_file(Path(single))))
        except (OSError, ValueError, ReceiptPathUnknown) as exc:
            entries.append((Path(single), exc))
    else:
        try:
            snapshot = snapshot_receipt_directory(Path(args.dir))
        except ReceiptPathUnknown as exc:
            # A component that cannot be examined is not an empty directory and
            # not an absent one: nothing was examined, and that is said by name.
            print(f"counter-model-receipt: the receipts path {args.dir} is not examinable: {exc}",
                  file=sys.stderr)
            print("COUNTER_MODEL_EXAMINED: 0")
            print(f"COUNTER_MODEL_PROBLEM: {args.dir}: not examinable ({exc})")
            print("COUNTER_MODEL_RECEIPTS: unknown")
            return EXIT_INVALID
        entries = [(Path(args.dir) / name, data) for name, data in (snapshot or [])]
    paths = [path for path, _ in entries]
    if not paths:
        # AN EMPTY DIRECTORY IS NOT A CLEAN RESULT. "No receipts" and "no runs
        # with problems" are different facts; conflating them is how the
        # original 0-of-170 went unnoticed for two months.
        print(f"counter-model-receipt: no receipts under {args.dir} - nothing was "
              f"examined, so this is UNKNOWN, not clean.", file=sys.stderr)
        print("COUNTER_MODEL_EXAMINED: 0")
        print("COUNTER_MODEL_RECEIPTS: unknown")
        return EXIT_INVALID

    problems: list[str] = []
    archival_count = 0
    packet_verified: list[str] = []
    packet_unchecked: list[str] = []
    all_offline_valid = True
    any_packet_flag = any(
        getattr(args, flag, None) is not None
        for flag in ("reviewer_agy_packet", "implementer_agy_packet", "reviewer_claude_packet")
    )
    for path, data in entries:
        try:
            if isinstance(data, Exception):
                raise data
            receipt = load_receipt_json(data)
        except (OSError, ValueError, ReceiptPathUnknown) as exc:
            all_offline_valid = False
            problems.append(f"{path}: unreadable ({exc})")
            continue
        repo_root = _resolve_receipt_repo_root(path) if args.required else None
        archival = (
            _is_archival_default_branch_record(receipt, path, repo_root, data)
            if args.required and isinstance(receipt, dict)
            else False
        )
        if archival:
            archival_count += 1
        offline_problems = validate(
            receipt, str(path), required=args.required, repo_root=repo_root, archival=archival
        )
        if offline_problems:
            all_offline_valid = False
        problems.extend(offline_problems)
        role_problems = _verify_receipt_against_packets_by_role(
            receipt,
            str(path),
            reviewer_agy_packet=getattr(args, "reviewer_agy_packet", None),
            implementer_agy_packet=getattr(args, "implementer_agy_packet", None),
            reviewer_claude_packet=getattr(args, "reviewer_claude_packet", None),
            repo_root=repo_root,
        )
        problems.extend(role_problems["implementer"])
        problems.extend(role_problems["reviewer"])
        ver_roles, unchk_roles = _packet_verification_coverage(
            receipt,
            reviewer_agy_packet=getattr(args, "reviewer_agy_packet", None),
            implementer_agy_packet=getattr(args, "implementer_agy_packet", None),
            reviewer_claude_packet=getattr(args, "reviewer_claude_packet", None),
            role_problems=role_problems,
            offline_valid=not offline_problems,
        )
        packet_verified.extend(ver_roles)
        packet_unchecked.extend(unchk_roles)

    print(f"COUNTER_MODEL_EXAMINED: {len(paths)}")
    if any_packet_flag or packet_verified or packet_unchecked:
        if packet_verified:
            print(f"COUNTER_MODEL_PACKET_VERIFIED: {', '.join(packet_verified)}")
        elif all_offline_valid:
            print("COUNTER_MODEL_PACKET_VERIFIED: none")
        print(f"COUNTER_MODEL_PACKET_UNCHECKED: {', '.join(packet_unchecked) if packet_unchecked else 'none'}")
    if args.required and archival_count > 0:
        print(f"COUNTER_MODEL_ARCHIVAL_EXAMINED: {archival_count}")
        print(f"COUNTER_MODEL_LIVE_EXAMINED: {len(paths) - archival_count}")
    for p in problems:
        print(f"COUNTER_MODEL_PROBLEM: {_single_line_status(p)}")
    if problems:
        verdict_label = "invalid"
    elif args.required and archival_count > 0:
        verdict_label = "archival-ok" if archival_count == len(paths) else "mixed-archival-ok"
    else:
        verdict_label = "ok"
    print(f"COUNTER_MODEL_RECEIPTS: {verdict_label}")
    return EXIT_INVALID if problems else EXIT_OK


def cmd_skip_reasons(args: argparse.Namespace) -> int:
    """Print the committed skip reasons, one per line.

    `flow-finish-gate.sh` validates a `skipped: <reason>` enrolment line against
    this set and reads it from HERE rather than carrying its own copy (issue
    #1171). A second declaration in shell is the cross-language drift #890 and
    #1147 kept removing from this repository, and it fails in the dangerous
    direction: a shell copy still listing a reason Python has retired accepts a
    skip the committed set refuses - which is how `explicit-opt-out` would come
    back without anyone re-adding it to SKIP_REASONS.
    """
    for reason in SKIP_REASONS:
        print(reason)
    return 0


# Private CLI answers, not public finish-gate exit codes. A blind exit 0 is
# deliberately not an answer. No receipt field crosses into shell decisions.
ENROLMENT_CODES = {
    "receipt": 10, "escalated": 11, "skipped": 12, "not-enrolled": 13,
    "not-applicable": 14, "missing": 15, "unknown": 16, "undecidable": 17,
    "unresolvable": 18, "receipt-without-scope": 19,
}


class EnrolmentAnswer:
    def __init__(self, state: str, line: str, diagnostic: str = "") -> None:
        self.state, self.line, self.diagnostic = state, line, diagnostic


def _enrolment_display(value: str) -> str:
    """Display one line without changing the values used for any decision."""
    return "".join(
        "\\\\" if ch == "\\" else ch if ch.isprintable() else f"\\u{ord(ch):04x}"
        for ch in value
    )


def _enrolment_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        env=_offline_git_env(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def evaluate_enrolment(root: Path, branch: str | None, mode: str) -> EnrolmentAnswer:
    """Decide the complete enrolment answer, including selection (#1765).

    prior attempt: held/issue-1700-gate-half@54367bc8, read as reference.
    There is no field transport: Unicode and controls stay intact for matching,
    and an unreadable file cannot be filtered away as if it named another branch.
    This checks enrolment policy, not every historical receipt schema.
    """
    resolved = _enrolment_git(root, "rev-parse", "--show-toplevel")
    if resolved.returncode == 0:
        root = Path(resolved.stdout.rstrip("\n"))
    receipts = root / RECEIPT_DIR
    try:
        snapshot = snapshot_receipt_directory(receipts)
    except ReceiptPathUnknown as exc:
        # NEVER not-enrolled: that answer switches the requirement off, and a
        # symlinked, non-directory or unsearchable component is a state this
        # helper cannot see, not an absent one (#2170).
        return EnrolmentAnswer(
            "unknown", "unknown: the counter-model receipts path cannot be examined: "
            + _enrolment_display(str(exc)))
    if snapshot is None:
        return EnrolmentAnswer(
            "not-enrolled", "not-enrolled: this repository carries no counter-model receipts directory")
    if resolved.returncode != 0:
        return EnrolmentAnswer(
            "unknown", "unknown: the counter-model receipts directory exists but this is not a git checkout, "
            "so no review can be attributed to a commit")
    if branch is None:
        named = _enrolment_git(root, "rev-parse", "--abbrev-ref", "HEAD")
        if named.returncode:
            return EnrolmentAnswer("unknown", "unknown: cannot establish the current Git branch")
        branch = named.stdout.rstrip("\n")
        if branch == "HEAD":
            branch = ""
    if not branch:
        return EnrolmentAnswer(
            "unknown", "unknown: branch not comparable; supply the declared branch (--branch / CI enrolment)")
    where = f" for branch '{_enrolment_display(branch)}'"

    # Parse EVERY file before narrowing. Otherwise truncating the newest receipt
    # removes its branch/head and quietly selects an older review (finding 7).
    parsed: list[tuple[Path, dict]] = []
    for name, data in snapshot:
        path = receipts / name
        try:
            if isinstance(data, Exception):
                raise data
            receipt = load_receipt_json(data)
            if not isinstance(receipt, dict):
                raise ValueError("not a JSON object")
        except (OSError, ValueError, UnicodeError, ReceiptPathUnknown) as exc:
            return EnrolmentAnswer(
                "unknown", f"unknown: receipt {_enrolment_display(path.name)} is unreadable or not a JSON object "
                f"({_enrolment_display(str(exc))})")
        parsed.append((path, receipt))

    best: dict[str, tuple[Path, dict]] = {}
    best_distance: int | None = None
    unresolved = False
    uncounted = 0
    for path, receipt in parsed:
        if branch and receipt.get("branch") != branch:
            continue
        head = receipt.get("head")
        # Older well-formed historical receipts may lack a head. They cannot
        # establish ancestry, just as before; unreadable objects never reach here.
        if not isinstance(head, str) or not head:
            continue
        if head.startswith("-"):
            unresolved = True
            continue
        ancestor = _enrolment_git(root, "merge-base", "--is-ancestor", "--", head, "HEAD")
        if ancestor.returncode == 1:
            continue
        if ancestor.returncode != 0:
            unresolved = True
            continue
        distance = _enrolment_git(root, "rev-list", "--count", f"{head}..HEAD")
        if distance.returncode or not re.fullmatch(r"[0-9]+", distance.stdout.strip()):
            uncounted += 1
            continue
        count = int(distance.stdout.strip())
        sha = _enrolment_git(root, "rev-parse", "--verify", "-q", f"{head}^{{commit}}")
        key = sha.stdout.strip() if sha.returncode == 0 else head
        if best_distance is None or count < best_distance:
            best, best_distance = {}, count
        if count == best_distance:
            # Filename order replaces only at ONE head. Distinct tied heads
            # are all judged; renaming a file cannot excuse another bad review.
            best[key] = path, receipt

    if not best:
        if uncounted:
            return EnrolmentAnswer(
                "undecidable", f"undecidable: {uncounted} receipt(s) match this history but the distance from each "
                "to HEAD could not be computed - no receipt was selected, so the enrolment decision was NOT made here")
        shallow = _enrolment_git(root, "rev-parse", "--is-shallow-repository")
        if shallow.returncode:
            return EnrolmentAnswer("unknown", "unknown: cannot determine whether this Git history is shallow")
        if shallow.stdout.strip() == "true":
            return EnrolmentAnswer(
                "undecidable", "undecidable (shallow clone): history is truncated, so 'no receipt reachable from HEAD' "
                "may be truncation rather than absence - the enrolment decision was NOT made here")
        if unresolved:
            return EnrolmentAnswer(
                "unresolvable", "unresolvable: a receipt names a commit this FULL checkout does not contain - "
                "the receipt is wrong or fabricated")
        suffix = f" for branch '{_enrolment_display(branch)}'" if branch else ""
        return EnrolmentAnswer("missing", f"missing: no receipt{suffix} at a commit reachable from HEAD")

    answers: list[EnrolmentAnswer] = []
    missing_scope: Path | None = None
    for path, receipt in best.values():
        filename = _enrolment_display(path.name)
        limitations = review_limitation_problems(receipt)
        if limitations:
            return EnrolmentAnswer("unknown", "unknown: " + _enrolment_display("; ".join(limitations)))
        status = receipt.get("status")
        if status == "skipped":
            reason = receipt.get("skip_reason")
            if reason not in SKIP_REASONS:
                return EnrolmentAnswer(
                    "unknown", f"unknown: skip reason '{_enrolment_display(str(reason))}' is not in the committed set")
            answers.append(EnrolmentAnswer("skipped", f"skipped: {reason} ({filename}){where}"))
            continue
        if status != "ran":
            shown = _enrolment_display(str(status)) if status is not None else "<absent>"
            return EnrolmentAnswer(
                "unknown", f"unknown: receipt {filename} has status '{shown}', which is neither 'ran' nor 'skipped'")
        if receipt.get("scope") or mode == "gate":
            policy = required_review_problems(receipt, repo_root=root)
            if policy:
                return EnrolmentAnswer("unknown", "unknown: " + _enrolment_display("; ".join(policy)))
        passes = receipt.get("passes")
        if type(passes) is not int or passes < 1:
            return EnrolmentAnswer("unknown", f"unknown: receipt {filename} has no positive integer pass count")
        if passes > PASSES_HARD_CEILING:
            # Enrolment checks the recorded ruling independently of full
            # receipt shape validation, including the schema version. A
            # schema-1 escalation can satisfy this policy while validate()
            # rejects its newer field. This is no full-schema or authority-
            # authentication claim; malformed ruling fields still refuse.
            problems = escalation_problems(passes, receipt.get("escalation"))
            reason = receipt.get("extra_passes_reason")
            if not isinstance(reason, str) or not reason.strip():
                problems.append("no extra-pass reason")
            if problems:
                detail = _enrolment_display("; ".join(problems))
                return EnrolmentAnswer(
                    "unknown", f"unknown: receipt {filename} has an invalid escalated review: {detail}")
            ruler = _enrolment_display(receipt["escalation"]["ruled_by"])
            answers.append(EnrolmentAnswer(
                "escalated", f"escalated: {passes} passes, ruled by {ruler} ({filename}){where}"))
        else:
            answers.append(EnrolmentAnswer("receipt", f"receipt: {filename}{where}"))
        scope = receipt.get("scope")
        if mode == "enrolment" and not (isinstance(scope, str) and scope != ""):
            missing_scope = missing_scope or path
    # Every tied review is checked. An ordinary/skip line must not hide a valid
    # escalation; otherwise retain the existing last accepted line convention.
    answer = next((a for a in reversed(answers) if a.state == "escalated"), answers[-1])
    if mode in ("gate", "enrolment"):
        reasons = [receipt.get("required_review_skip_reason") for _, receipt in best.values()
                   if receipt.get("status") == "ran" and receipt.get("required_review_skip_reason")]
        if reasons:
            answer.line += "; required review honestly skipped: " + _enrolment_display("; ".join(reasons))
        if any(receipt.get("review_limitations") and not receipt.get("required_review_skip_reason")
               for _, receipt in best.values()):
            answer.line += "; accepted with limitation: network not measured (no probe)"
        if any(isinstance(receipt.get("implementer_evidence"), dict)
               and receipt["implementer_evidence"].get("kind") == "rollout_facts"
               for _, receipt in best.values()):
            answer.line += "; facts evidence: shape/digests only (authenticated writer fetch required)"
    if missing_scope is not None:
        filename = _enrolment_display(missing_scope.name)
        diagnostic = (f"flow-finish-gate: receipt {filename} records a review that ran but carries no 'scope' "
                      '(issue #1461); write it with --scope "$CODEX_REVIEW_SCOPE".')
        return EnrolmentAnswer("receipt-without-scope", answer.line, diagnostic)
    return answer


def cmd_enrolment(args: argparse.Namespace) -> int:
    try:
        answer = evaluate_enrolment(args.root, args.branch, args.mode)
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError) as exc:
        answer = EnrolmentAnswer("unknown", "unknown: cannot evaluate counter-model enrolment ("
                                 + _enrolment_display(str(exc)) + ")")
    print(f"FLOW_FINISH_GATE_COUNTER_MODEL: {answer.line}")
    if answer.diagnostic:
        print(answer.diagnostic, file=sys.stderr)
    return ENROLMENT_CODES[answer.state]


def cmd_rollout_model(args: argparse.Namespace) -> int:
    """Derive one Codex exec stream's reviewing model and print it alone.

    Issue #1400 (Nit Store #864 comment 5867878058): `/codex:code_review` and
    `/codex:ask` used to hand-roll this derivation in shell - `find ... | head
    -1` for the rollout, then `grep -o '"model":"[^"]*"' | head -1` for the
    model - which is exactly the whole-file-first-match bug #1269 removed
    from this script, re-introduced a second time in two command documents
    that never called back into the fix. This subcommand is the one
    implementation both now call, so there is one place this can go wrong
    again rather than three.

    Prints `codex/<model>` to stdout and exits 0 on success. On any refusal
    (ambiguous match, undeclared model, disagreeing turns, ...) prints
    nothing to stdout, prints the reason to stderr, and exits 1 - a caller
    that only checks the exit code still gets an empty MODEL, never a wrong
    one.
    """
    sessions_dir = args.sessions_dir or _default_codex_sessions_dir()
    model, _evidence, error = _derive_reviewer_from_exec_log(
        args.exec_log, sessions_dir, role=args.role
    )
    if error is not None:
        print(f"counter-model-receipt: {error}", file=sys.stderr)
        return EXIT_INVALID
    print(model)
    return EXIT_OK


def _extract_error_message(obj: object) -> str | None:
    if isinstance(obj, str):
        cleaned = " ".join(obj.replace("\u2028", " ").replace("\u2029", " ").split())
        if cleaned:
            return cleaned
    if isinstance(obj, dict):
        for key in ("message", "error", "detail"):
            nested = _extract_error_message(obj.get(key))
            if nested:
                return nested
    return None


def extract_codex_stream_errors(
    exec_text: str, *, max_items: int = 20, max_chars: int = 4096
) -> list[str]:
    """Extract bounded top-level structured error messages from a Codex JSONL stream (#2117).

    Splits strictly on ``\\n`` (matching ``_strict_records``) so valid JSON string
    literals containing U+2028 or U+2029 are never broken across pseudo-lines.
    """
    seen: dict[str, None] = {}
    for raw_line in exec_text.split("\n"):
        line = raw_line.strip("\r \t")
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        rtype = rec.get("type")
        msg: str | None = None
        if rtype in ("error", "turn.failed"):
            msg = _extract_error_message(rec.get("error")) or _extract_error_message(
                rec.get("message")
            )
        elif rtype == "item.completed":
            item = rec.get("item")
            if isinstance(item, dict) and item.get("type") == "error":
                msg = _extract_error_message(item.get("message")) or _extract_error_message(
                    item.get("error")
                )
        if msg:
            seen.setdefault(msg, None)
            if len(seen) >= max_items:
                break
    out: list[str] = []
    used = 0
    for item_msg in seen:
        clipped = item_msg[: max(0, max_chars - used)]
        if not clipped:
            break
        out.append(clipped)
        used += len(clipped) + 1
        if used >= max_chars:
            break
    return out


_ASK_KNOWN_FILES = (".codex-ask-owner", "answer.txt", "stream.jsonl", "stderr.txt", "exit")
_REROUTE_ARROW_RE = re.compile(r"model\s+rerouted\s*:.*?->\s*([^\s,;)\"']+)", re.IGNORECASE)


def _unprefixed_codex_model(value: str) -> str:
    stripped = value.strip()
    return stripped.split("/", 1)[1] if stripped.startswith("codex/") else stripped


def _stream_rerouted_targets(records: list[dict]) -> set[str]:
    """Return unprefixed target model names from any `model rerouted` notices in `records` (#2117)."""
    targets: set[str] = set()
    for rec in records:
        rtype = rec.get("type")
        if rtype in ("model.rerouted", "model_rerouted"):
            for key in ("to_model", "target_model", "rerouted_model", "model"):
                val = rec.get(key)
                if isinstance(val, str) and val.strip():
                    targets.add(_unprefixed_codex_model(val))
                    break
            else:
                targets.add("<ambiguous-reroute>")
        elif rtype == "item.completed":
            item = rec.get("item")
            if isinstance(item, dict) and item.get("type") == "error":
                msg = item.get("message")
                if isinstance(msg, str) and "model rerouted" in msg.lower():
                    m = _REROUTE_ARROW_RE.search(msg)
                    if m:
                        targets.add(_unprefixed_codex_model(m.group(1)))
                    else:
                        targets.add("<ambiguous-reroute>")
    return targets


def _read_regular_capture_file(path: Path, label: str) -> tuple[str | None, str | None]:
    """Read an optional regular non-symlink capture file without following symlinks or FIFOs."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        return None, f"cannot stat capture file {label}: {exc.strerror or exc}"
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return None, f"refusing non-regular or symlinked capture file {label}"
    try:
        return path.read_text(encoding="utf-8", errors="replace"), None
    except OSError as exc:
        return None, f"cannot read capture file {label}: {exc.strerror or exc}"


def cmd_codex_ask_relay(args: argparse.Namespace) -> int:
    """Validate an owned `/codex:ask` capture directory, relay its attributed result, and clean up (#2117)."""
    home_raw = os.environ.get("HOME", "")
    if not home_raw:
        print("ERROR: HOME is unset or missing", file=sys.stderr)
        return EXIT_INVALID
    home_dir = Path(home_raw)
    ask_root = home_dir / ".cache" / "cpp-codex-ask"
    ask_dir: Path = args.ask_dir
    try:
        root_st = os.lstat(ask_root)
        dir_st = os.lstat(ask_dir)
    except OSError:
        print("ERROR: ASK_DIR is missing or not an owned codex-ask capture directory", file=sys.stderr)
        return EXIT_INVALID
    if (
        not stat.S_ISDIR(root_st.st_mode)
        or stat.S_ISLNK(dir_st.st_mode)
        or not stat.S_ISDIR(dir_st.st_mode)
    ):
        print("ERROR: ASK_DIR is missing or not an owned codex-ask capture directory", file=sys.stderr)
        return EXIT_INVALID
    try:
        if ask_dir.parent.resolve(strict=True) != ask_root.resolve(strict=True):
            print("ERROR: ASK_DIR is missing or not an owned codex-ask capture directory", file=sys.stderr)
            return EXIT_INVALID
    except OSError:
        print("ERROR: ASK_DIR is missing or not an owned codex-ask capture directory", file=sys.stderr)
        return EXIT_INVALID
    owner_marker = ask_dir / ".codex-ask-owner"
    try:
        owner_st = os.lstat(owner_marker)
    except OSError:
        print("ERROR: ASK_DIR is missing or not an owned codex-ask capture directory", file=sys.stderr)
        return EXIT_INVALID
    if stat.S_ISLNK(owner_st.st_mode) or not stat.S_ISREG(owner_st.st_mode):
        print("ERROR: ASK_DIR is missing or not an owned codex-ask capture directory", file=sys.stderr)
        return EXIT_INVALID

    for name in ("exit", "stream.jsonl", "stderr.txt", "answer.txt"):
        candidate = ask_dir / name
        try:
            cst = os.lstat(candidate)
        except FileNotFoundError:
            continue
        except OSError as exc:
            print(f"ERROR: cannot inspect capture file {name}: {exc.strerror or exc}", file=sys.stderr)
            return EXIT_INVALID
        if stat.S_ISLNK(cst.st_mode):
            print(f"ERROR: refusing symlinked capture file {name}", file=sys.stderr)
            return EXIT_INVALID
        if not stat.S_ISREG(cst.st_mode):
            print(f"ERROR: refusing non-regular capture file {name}", file=sys.stderr)
            return EXIT_INVALID

    def _clean_capture() -> None:
        for fname in _ASK_KNOWN_FILES:
            fpath = ask_dir / fname
            try:
                fst = os.lstat(fpath)
                if not stat.S_ISLNK(fst.st_mode) and stat.S_ISREG(fst.st_mode):
                    fpath.unlink()
            except OSError:
                pass
        try:
            ask_dir.rmdir()
        except OSError:
            pass

    exit_text, exit_err = _read_regular_capture_file(ask_dir / "exit", "exit")
    stream_text, stream_err = _read_regular_capture_file(ask_dir / "stream.jsonl", "stream.jsonl")
    stderr_text, stderr_err = _read_regular_capture_file(ask_dir / "stderr.txt", "stderr.txt")
    answer_text, answer_err = _read_regular_capture_file(ask_dir / "answer.txt", "answer.txt")

    read_errors = [err for err in (exit_err, stream_err, stderr_err, answer_err) if err is not None]
    raw_exit = (exit_text or "").strip()
    codex_exit = int(raw_exit) if raw_exit and raw_exit.isascii() and raw_exit.isdigit() else 1

    if codex_exit != 0 or read_errors or not answer_text or not answer_text.strip():
        fail_code = codex_exit if (codex_exit != 0 and 1 <= codex_exit <= 125) else EXIT_INVALID
        if codex_exit != 0:
            print(f"ERROR: Codex exited {codex_exit}", file=sys.stderr)
        elif read_errors:
            print("ERROR: failed to read codex-ask capture artifacts", file=sys.stderr)
        else:
            print("ERROR: Codex exited 0 without producing a non-empty answer.txt", file=sys.stderr)
        for rerr in read_errors:
            print(f"capture error: {rerr}", file=sys.stderr)
        if stream_text:
            for msg in extract_codex_stream_errors(stream_text):
                print(f"stream error: {msg}", file=sys.stderr)
        if stderr_text:
            used = 0
            for idx, line in enumerate(stderr_text.split("\n")):
                line_clean = line.rstrip("\r")
                if idx == 0 and not line_clean and stderr_text == "":
                    break
                if idx >= 40 or used >= 4096:
                    break
                if line_clean or idx < len(stderr_text.split("\n")) - 1:
                    clipped = line_clean[: max(0, 4096 - used)]
                    print(clipped, file=sys.stderr)
                    used += len(clipped) + 1
        _clean_capture()
        return fail_code

    thread_id = ""
    model = ""
    if stream_text is not None:
        records, rec_err = _strict_records(stream_text)
        if not rec_err:
            tid, tid_err = _codex_stream_thread(records)
            if not tid_err and tid and not any(ch.isspace() or not ch.isprintable() for ch in tid):
                thread_id = tid
                sessions_dir = args.sessions_dir or _default_codex_sessions_dir()
                derived, _ev, m_err = _derive_codex_from_thread(
                    thread_id, sessions_dir, "reviewer"
                )
                if not m_err and isinstance(derived, str):
                    reroutes = _stream_rerouted_targets(records)
                    if not reroutes or reroutes == {_unprefixed_codex_model(derived)}:
                        model = derived

    print(f"CODEX_ASK_THREAD={thread_id}")
    print(f"===== Codex ({model or 'model unverified'}) answer =====")
    if answer_text:
        sys.stdout.write(answer_text if answer_text.endswith("\n") else answer_text + "\n")
    _clean_capture()
    return EXIT_OK


def _role_selector_kinds(registry: AdapterRegistry, role: str) -> tuple[str, ...]:
    """Deterministic selector kinds supported on the CLI for one role (#1929)."""
    legacy: tuple[str, ...] = ("facts", "gateway_log") if role == "implementer" else ("gateway_log",)
    registered = [kind for r, kind, _ in registry.cli_selector_specs() if r == role]
    return tuple(dict.fromkeys((
        "thread_id",
        "rollout",
        "session_id",
        "exec_log",
        *legacy,
        *registered,
    )))


def main(argv: list[str] | None = None) -> int:
    registry = _adapter_registry()
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    w = sub.add_parser("write", help="record one run", allow_abbrev=False)
    w.add_argument("--dir", default=str(RECEIPT_DIR))
    w.add_argument("--issue", required=True)
    w.add_argument("--branch", required=True)
    w.add_argument("--status", required=True, choices=STATUSES)
    w.add_argument("--reason", choices=SKIP_REASONS, help="required when --status skipped")
    w.add_argument(
        "--reviewer-exec-log",
        type=Path,
        help="runtime exec stream from which to resolve the reviewing model and its persisted evidence",
    )
    w.add_argument(
        "--codex-sessions-dir",
        type=Path,
        help="Codex sessions root (defaults to $CODEX_HOME/sessions or ~/.codex/sessions)",
    )
    w.add_argument(
        "--scope",
        choices=SCOPES,
        help="/codex:code_review's pre-run CODEX_REVIEW_SCOPE claim (issue "
             "#1400); re-measured against --reviewer-exec-log and downgraded "
             "from 'full' if any command_execution item there could not "
             "launch the sandboxed exec process",
    )
    w.add_argument(
        "--network",
        choices=NETWORKS,
        help="/codex:code_review's pre-run CODEX_REVIEW_NETWORK verdict (issue "
             "#1450), recorded as measured; 'open' and 'unverified' are never "
             "a network-fenced review",
    )
    w.add_argument(
        "--local-credentials",
        choices=LOCAL_CREDENTIALS,
        help="/codex:code_review's CODEX_REVIEW_LOCAL_CREDENTIALS verdict (issue "
             "#1459): a credential in the repository's own config that the "
             "review could not withdraw, recorded as measured",
    )
    w.add_argument(
        "--implementer-thread-id",
        help="a CODEX session's thread id (issue #1453) from which to derive the "
             "IMPLEMENTING model through its own rollout - inside a Codex session "
             "pass \"$CODEX_THREAD_ID\". Exclusive with --implementer-session-id",
    )
    w.add_argument("--implementer-flow-run", help="derive a Codex implementer from a verified fresh flow run identity")
    w.add_argument(
        "--implementer-session-id",
        help="Claude session from which to derive the IMPLEMENTING model "
             "(defaults to $CLAUDE_CODE_SESSION_ID)",
    )
    def _nonempty_path(raw: str) -> Path:
        if not raw.strip():
            raise argparse.ArgumentTypeError("path must be non-empty")
        return Path(raw)

    w.add_argument(
        "--claude-projects-dir",
        type=Path,
        help="Claude projects root (defaults to ~/.claude/projects)",
    )
    w.add_argument(
        "--agy-brain-dir",
        type=_nonempty_path,
        help="AGY brain root (defaults to $AGY_BRAIN_DIR, $ANTIGRAVITY_APP_DATA_DIR/brain, "
             "or ~/.gemini/antigravity-cli/brain)",
    )
    w.add_argument(
        "--implementer-exec-log",
        type=Path,
        help="runtime exec stream resolving the implementing model through persisted evidence",
    )
    w.add_argument(
        "--qwen-projects-dir",
        type=Path,
        help="Qwen Code adapter: where its transcripts live "
             "(default ~/.qwen/projects)",
    )
    w.add_argument(
        "--opencode-db",
        type=Path,
        help="OpenCode adapter: its SQLite database, opened "
             "read-only (default $XDG_DATA_HOME/opencode/opencode.db)",
    )
    w.add_argument(
        "--reviewer-session-id",
        help="Claude session that reviewed the diff; derive its model from the runtime transcript "
             "(defaults to $CLAUDE_CODE_SESSION_ID when --implementer-exec-log is given)",
    )
    w.add_argument("--reviewer-thread-id", help="derive reviewer from its own Codex rollout")
    w.add_argument("--reviewer-rollout", type=Path, help="explicit reviewer Codex rollout file")
    w.add_argument("--reviewer-gateway-log", type=Path,
                   help="read-only Copilot run packet; WRITE re-fetches own-session gateway evidence")
    w.add_argument("--implementer-gateway-log", type=Path,
                   help="Copilot exec run packet; WRITE re-fetches own-session gateway evidence")
    w.add_argument("--implementer-rollout", type=Path, help="explicit implementer Codex rollout file")
    w.add_argument("--implementer-facts", type=Path,
                   help="closed Kyle derived facts; WRITE requires authenticated immutable-record fetch and comparison")
    w.add_argument(
        "--reviewer-agy-packet",
        type=_nonempty_path,
        help="bind an agy-run/1 review packet to record cli_version and cli_version_measured (#2230)",
    )
    w.add_argument(
        "--implementer-agy-packet",
        type=_nonempty_path,
        help="bind an agy-run-exec/1 packet to record cli_version and cli_version_measured (#2230)",
    )
    w.add_argument(
        "--reviewer-claude-packet",
        type=_nonempty_path,
        help="bind a claude-run/1 code-review packet to record cli_version (#2230)",
    )
    builtin_selector_flags = {
        "--implementer-thread-id",
        "--implementer-session-id",
        "--implementer-rollout",
        "--implementer-exec-log",
        "--implementer-facts",
        "--implementer-gateway-log",
        "--reviewer-thread-id",
        "--reviewer-session-id",
        "--reviewer-rollout",
        "--reviewer-exec-log",
        "--reviewer-gateway-log",
    }
    path_selector_kinds = registry.path_selector_kinds()
    for role, kind, flag in registry.cli_selector_specs():
        if flag not in builtin_selector_flags:
            if kind in path_selector_kinds:
                w.add_argument(
                    flag,
                    type=_nonempty_path,
                    help=f"derive {role} from registered adapter file selector {kind!r}",
                )
            else:
                w.add_argument(
                    flag,
                    help=f"derive {role} from registered adapter selector {kind!r}",
                )
    w.add_argument("--required", action="store_true",
                   help="enforce REQUIRED-review scope/network policy on this new receipt")
    w.add_argument("--review-tree", type=Path, help="before/after observations produced around this review")
    w.add_argument("--review-tree-json", help="the helper relay's measured before/after JSON capsule")
    w.add_argument("--review-limitation", action="append", choices=("network-unprobed",),
                   help="record no network probe for a completed full review; never excuses partial scope")
    w.add_argument("--required-review-skip-reason",
                   help="honest reason the REQUIRED full/verified review obligation was skipped")
    w.add_argument("--review-base", default="origin/main",
                   help="base ref for exact reviewed-artifact diff; resolved at write time")
    w.add_argument("--passes", type=int, default=1,
                   help="review passes run; beyond 2 requires --extra-pass-reason")
    w.add_argument(
        "--extra-pass-reason",
        help="why a pass beyond the cap of 2 was requested, and by whom (issue "
             "#1400); required when --passes > 2, refused otherwise",
    )
    w.add_argument(
        "--escalated-by",
        help=f"who raised the pass cap for this run (issue #1700); required with "
             f"--passes beyond {PASSES_HARD_CEILING}, refused otherwise. Recorded, not authenticated",
    )
    w.add_argument(
        "--escalation-ref",
        help="where that ruling can be read (an issue or PR comment, a message id)",
    )
    w.add_argument(
        "--raised-cap", type=int,
        help=f"the cap the ruling raised this run to; --passes may not exceed it, and it "
             f"may not exceed {PASSES_OUTER_BOUND}",
    )
    for k in COUNTS:
        w.add_argument(f"--{k}", type=int, default=0)
    w.add_argument("--red-cases-proposed", type=int, default=0)
    w.add_argument("--red-cases-already-covered", type=int, default=0)
    w.add_argument(
        "--head",
        help="the commit this review was taken against (issue #1171); "
             "the finish gate matches it against the current HEAD by ancestry",
    )
    w.add_argument("--at", help="override the timestamp (tests)")
    w.set_defaults(func=cmd_write)

    observe = sub.add_parser("review-tree", help="capture before/after HEAD, tree and working-content hash")
    observe.add_argument("--before", type=Path)
    observe.add_argument("--output", type=Path)
    observe.add_argument("--scope", choices=SCOPES, default="unverified")
    observe.add_argument("--network", choices=NETWORKS, default="unverified")
    observe.add_argument("--exec-log", type=Path)
    observe.add_argument(
        "--default-ref",
        help="verified default-branch reference established during review preparation",
    )
    observe.add_argument(
        "--review-delta",
        action="store_true",
        help="mark this review observation as a delta (--since) pass (#2137)",
    )
    observe.set_defaults(func=cmd_review_tree)

    prep_def = sub.add_parser(
        "prepare-default-ref",
        help="verify origin's advertised default branch online and record it in local Git metadata (#2137)",
    )
    prep_def.add_argument("--remote", default="origin")
    prep_def.add_argument(
        "--fetch",
        action="store_true",
        help="explicitly fetch the advertised default branch refspec (for detached/restricted CI checkouts)",
    )
    prep_def.add_argument(
        "--branch",
        help="target branch whose winning receipt diff objects should be materialized (#2137)",
    )
    prep_def.set_defaults(func=cmd_prepare_default_ref)

    patch = sub.add_parser("review-patch", help="emit the exact committed review artifact on stdout")
    patch.add_argument("--base", default="origin/main")
    patch.add_argument("--head")
    patch.set_defaults(func=cmd_review_patch)

    pr = sub.add_parser("parse", help="read a reviewer transcript and report its verdict")
    pr.add_argument("transcript", help="path to the reviewer's output")
    pr.set_defaults(func=cmd_parse)

    render = sub.add_parser("render", help="render measured receipt labels as a PR block")
    render.add_argument("--receipt", required=True, type=Path)
    render.add_argument("--required", action="store_true")
    render.set_defaults(func=cmd_render)

    v = sub.add_parser("validate", help="check the shape of every committed receipt")
    v.add_argument("--dir", default=str(RECEIPT_DIR))
    v.add_argument("--file", type=Path, help="validate a single receipt file instead of scanning --dir")
    v.add_argument("--required", action="store_true", help="also enforce REQUIRED-review scope/network policy")
    v.add_argument(
        "--reviewer-agy-packet",
        type=_nonempty_path,
        help="verify a single receipt's reviewer_evidence against this agy-run/1 packet (#2230)",
    )
    v.add_argument(
        "--implementer-agy-packet",
        type=_nonempty_path,
        help="verify a single receipt's implementer_evidence against this agy-run-exec/1 packet (#2230)",
    )
    v.add_argument(
        "--reviewer-claude-packet",
        type=_nonempty_path,
        help="verify a single receipt's reviewer_evidence against this claude-run/1 packet (#2230)",
    )
    v.set_defaults(func=cmd_validate)

    audit = sub.add_parser("audit-flow", help="re-derive a scoped receipt from its recorded original rollout prefix")
    audit.add_argument("receipt", type=Path)
    audit.add_argument("--codex-sessions-dir", type=Path)
    audit.set_defaults(func=cmd_audit_flow)

    kinds = sub.add_parser("finding-kinds", help="print the canonical finding kinds, one per line")
    kinds.set_defaults(func=cmd_finding_kinds)

    sr = sub.add_parser("skip-reasons",
                        help="print the committed skip reasons, one per line")
    sr.set_defaults(func=cmd_skip_reasons)

    enrolment = sub.add_parser("enrolment", help="decide the finish gate's complete enrolment answer")
    enrolment.add_argument("--root", type=Path, default=Path.cwd())
    enrolment.add_argument("--branch")
    enrolment.add_argument("--mode", choices=("gate", "enrolment"), default="gate")
    enrolment.set_defaults(func=cmd_enrolment)

    rm = sub.add_parser(
        "rollout-model",
        help="derive one Codex --json exec stream's model from its rollout "
             "(issue #1400: the one implementation /codex:code_review and "
             "/codex:ask should both call instead of hand-rolled grep/find)",
    )
    rm.add_argument("--exec-log", type=Path, required=True)
    rm.add_argument("--sessions-dir", type=Path)
    rm.add_argument("--role", default="reviewer")
    rm.set_defaults(func=cmd_rollout_model)

    relay = sub.add_parser(
        "codex-ask-relay",
        help="validate an owned /codex:ask capture directory, relay attributed output, and clean up (#2117)",
    )
    relay.add_argument("--ask-dir", type=Path, required=True)
    relay.add_argument("--sessions-dir", type=Path)
    relay.set_defaults(func=cmd_codex_ask_relay)

    args = ap.parse_args(argv)
    impl_kinds = _role_selector_kinds(registry, "implementer")
    rev_kinds = _role_selector_kinds(registry, "reviewer")
    if args.cmd == "write" and getattr(args, "implementer_flow_run", None):
        if args.status != "ran" or not args.implementer_thread_id or args.implementer_exec_log:
            ap.error("--implementer-flow-run requires a ran default-direction Codex --implementer-thread-id")
    if args.cmd == "write":
        args.direction = DIRECTION_DEFAULT
        for role, kinds in (("implementer", impl_kinds), ("reviewer", rev_kinds)):
            supplied: list[object] = []
            for kind in kinds:
                val = getattr(args, f"{role}_{kind}", None)
                if val is None:
                    continue
                if isinstance(val, str) and not val.strip():
                    # Built-in shell wrappers pass `--implementer-session-id ""` / `--implementer-thread-id ""`
                    # when the env var is unset (#1472); registered custom & reviewer selectors never inherit env.
                    if role == "implementer" and kind in ("session_id", "thread_id"):
                        continue
                    ap.error(f"--{role}-{kind.replace('_', '-')} must be non-empty")
                supplied.append(val)
            if len(supplied) > 1:
                ap.error(f"{role} evidence selectors cannot be combined; name exactly one source")
        has_reviewer = (
            any(getattr(args, f"reviewer_{kind}", None) is not None for kind in rev_kinds)
            or getattr(args, "reviewer_agy_packet", None) is not None
            or getattr(args, "reviewer_claude_packet", None) is not None
        )
        if (
            getattr(args, "reviewer_agy_packet", None) is not None
            and getattr(args, "reviewer_claude_packet", None) is not None
        ):
            ap.error("--reviewer-agy-packet and --reviewer-claude-packet cannot be combined")
        if getattr(args, "reviewer_agy_packet", None) is not None:
            other_rev = [
                kind for kind in rev_kinds
                if kind != "agy_conversation_id" and getattr(args, f"reviewer_{kind}", None) is not None
            ]
            if other_rev:
                ap.error("--reviewer-agy-packet may only be paired with --reviewer-agy-conversation-id")
        if getattr(args, "reviewer_claude_packet", None) is not None:
            other_rev = [
                kind for kind in rev_kinds
                if kind != "session_id" and getattr(args, f"reviewer_{kind}", None) is not None
            ]
            if other_rev:
                ap.error("--reviewer-claude-packet may only be paired with --reviewer-session-id")
        if getattr(args, "implementer_agy_packet", None) is not None:
            other_impl = [
                kind for kind in impl_kinds
                if kind != "agy_conversation_id"
                and getattr(args, f"implementer_{kind}", None) is not None
                and not (
                    isinstance(getattr(args, f"implementer_{kind}", None), str)
                    and not getattr(args, f"implementer_{kind}").strip()
                    and kind in ("session_id", "thread_id")
                )
            ]
            if other_impl:
                ap.error("--implementer-agy-packet may only be paired with --implementer-agy-conversation-id")
        if args.implementer_exec_log and not has_reviewer:
            args.reviewer_session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
            has_reviewer = bool(args.reviewer_session_id)
        if args.status == "ran" and not has_reviewer:
            rev_flags = ", ".join(
                [*(f"--reviewer-{k.replace('_', '-')}" for k in rev_kinds),
                 "--reviewer-agy-packet", "--reviewer-claude-packet"]
            )
            ap.error(f"--status ran requires reviewer evidence: {rev_flags}")
    if args.cmd == "validate":
        val_pkts = (
            getattr(args, "reviewer_agy_packet", None),
            getattr(args, "implementer_agy_packet", None),
            getattr(args, "reviewer_claude_packet", None),
        )
        if val_pkts[0] is not None and val_pkts[2] is not None:
            ap.error("--reviewer-agy-packet and --reviewer-claude-packet cannot be combined")
        if any(p is not None for p in val_pkts) and args.file is None:
            ap.error("packet verification flags require --file <receipt>")
    if args.cmd == "write" and args.implementer_session_id and args.implementer_thread_id:
        ap.error("--implementer-session-id (Claude) and --implementer-thread-id (Codex) "
                 "name two different implementers; pass the one that wrote the change")
    if args.cmd == "write" and args.status == "skipped":
        if args.implementer_facts is not None:
            ap.error("--implementer-facts requires --status ran and an explicit --head")
        if args.implementer_rollout is not None:
            ap.error("--implementer-rollout requires --status ran; a Codex skip uses --implementer-thread-id")
        if (
            args.implementer_exec_log is not None
            or getattr(args, "reviewer_agy_packet", None) is not None
            or getattr(args, "reviewer_claude_packet", None) is not None
            or any(
                getattr(args, f"reviewer_{kind}", None) is not None
                for kind in rev_kinds
                if kind != "exec_log"
            )
        ):
            ap.error("reviewer/exec evidence requires --status ran; no review happened on a skip")
    if args.cmd == "write" and args.status == "skipped" and not args.reason:
        ap.error("--status skipped requires --reason")
    if (args.cmd == "write" and args.status == "skipped"
            and args.reviewer_exec_log is not None):
        ap.error("--status skipped must not carry --reviewer-exec-log; no review happened")
    if args.cmd == "write" and args.status == "ran":
        if args.implementer_facts and not args.head:
            ap.error("--implementer-facts requires an explicit reviewed --head")
        escalation_flags = {
            "--escalated-by": args.escalated_by,
            "--escalation-ref": args.escalation_ref,
            "--raised-cap": args.raised_cap,
        }
        given = [flag for flag, value in escalation_flags.items() if value is not None]
        if args.passes > PASSES_HARD_CEILING:
            missing = [flag for flag, value in escalation_flags.items() if value is None]
            if missing:
                ap.error(f"--passes beyond the hard ceiling of {PASSES_HARD_CEILING} is recorded "
                         "only as an ESCALATED review (issue #1700): a named authority raised "
                         f"the cap for this run. Missing {', '.join(missing)}. Without a ruling "
                         "the count is refused, as before: something is wrong with the review "
                         "loop itself, so escalate it - never record a lower count")
            problems = escalation_problems(args.passes, {
                "ruled_by": args.escalated_by,
                "reference": args.escalation_ref,
                "raised_cap": args.raised_cap,
            })
            if problems:
                ap.error("escalated review refused: " + "; ".join(problems))
        elif given:
            ap.error(f"{', '.join(given)} only with --passes beyond {PASSES_HARD_CEILING}; "
                     "a third pass needs --extra-pass-reason and nothing more")
        if args.passes > 2 and not (args.extra_pass_reason or "").strip():
            ap.error("--passes beyond 2 requires --extra-pass-reason: the cap exists "
                     "because each pass spends quota, so an extra one says why")
        if args.passes <= 2 and args.extra_pass_reason is not None:
            ap.error("--extra-pass-reason is only for --passes beyond 2")
    if args.cmd == "write" and args.status == "skipped" and args.extra_pass_reason is not None:
        ap.error("--status skipped must not carry --extra-pass-reason; no review happened")
    if args.cmd == "write" and args.status == "skipped" and any(
        value is not None for value in (args.escalated_by, args.escalation_ref, args.raised_cap)
    ):
        ap.error("--status skipped must not carry escalation flags; no review happened")
    if args.cmd == "write" and args.status == "skipped" and args.scope:
        ap.error("--status skipped must not carry --scope; no review happened")
    if args.cmd == "write" and args.status == "skipped" and args.local_credentials:
        ap.error("--status skipped must not carry --local-credentials; no review happened")
    if args.cmd == "write" and args.status == "skipped" and args.network:
        ap.error("--status skipped must not carry --network; no review happened")

    return int(args.func(args))


if __name__ == "__main__":
    # The exit status, on stderr, as the last line written (issue #1031); the
    # traceback is printed BEFORE it so `2>&1 | tail -1` still shows the status.
    _code = 1
    try:
        _code = main()
    except SystemExit as _exc:          # argparse --help and argparse errors
        _code = _exc.code if isinstance(_exc.code, int) else int(bool(_exc.code))
    except BaseException:               # noqa: BLE001 - re-reported, then exited
        traceback.print_exc()
        _code = 1
    _flush_failed = False
    try:
        sys.stdout.flush()
    except BaseException:               # noqa: BLE001 - reported, then exited
        traceback.print_exc()
        _flush_failed = True
        if _code == 0:
            _code = 1
    print(f"COUNTER_MODEL_EXIT={_code}", file=sys.stderr)
    if _flush_failed:
        try:
            sys.stderr.flush()
        except BaseException:           # noqa: BLE001 - nothing left to report with
            pass
        os._exit(_code)
    raise SystemExit(_code)
