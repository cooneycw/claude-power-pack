"""The counter-model stage is an instrument and does not ship green (#934).

Acceptance item 1, and the half that matters is the second one:

    "Seed a branch with a known defect of a class the reviewer should catch.
    Assert the stage REPORTS it. Then remove the defect and assert the stage
    reports CLEAN on the same branch. Both directions: a reviewer wedged at
    'findings' is as useless as one wedged at 'clean', and the first check alone
    passes for both."

So the transcript tests come in pairs, from RECORDED reviews of the same file -
see tests/fixtures/counter_model/README.md for how they were produced and what
they deliberately do not cover.

WHAT THIS FILE DOES NOT TEST. It does not exercise the reviewing model's
judgement. Neither `codex` nor `git` is in the CI image, a live call spends the
user's quota, and the reviewer is not deterministic across runs. The reviewer
was run once on each side of the pair, its answers committed, and what CI checks
is the STAGE's handling of them. Stated here rather than left for a reader to
infer from the absence of a network call.
"""

from __future__ import annotations

import contextlib
import importlib.util
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.isolated_env import ISOLATED_PATH

requires_git = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="the finish gate derives counter-model enrolment from git (issue #1171)",
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "counter-model-receipt.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "counter_model"
COMMANDS = ROOT / ".claude" / "commands"
WRITE_SCRIPT = FIXTURES / "identity-cli.py"


def _load():
    spec = importlib.util.spec_from_file_location("counter_model_receipt", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


CM = _load()

# The writer derives the implementer from either session variable and refuses
# when both are set (#1453). Agents export them to every command, so a test
# that inherited them would assert about whoever launched the suite (#1472).
IMPLEMENTER_IDENTITY_VARS = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID")


@pytest.fixture(autouse=True)
def _no_ambient_implementer_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test starts with NO implementer identity and installs its own."""
    for name in IMPLEMENTER_IDENTITY_VARS:
        monkeypatch.delenv(name, raising=False)
    assert not any(name in os.environ for name in IMPLEMENTER_IDENTITY_VARS)


def _fixture(name: str) -> str:
    path = FIXTURES / name
    assert path.exists(), f"missing fixture {path}"
    return path.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# Acceptance item 1: the pair. Neither half means anything alone.
# --------------------------------------------------------------------------- #

def test_a_seeded_defect_IS_reported() -> None:
    """RED. The recorded review of the defective file names the seeded bug."""
    verdict, findings = CM.parse_review(_fixture("defect-present.review.md"))
    assert verdict == CM.PARSE_FINDINGS
    assert len(findings) == 1
    assert findings[0]["severity"] == "MEDIUM"
    # THE PARSED RESULT, not the fixture. The first cut re-read the transcript
    # and searched THAT for "empty" - which is a statement about the file on
    # disk, not about anything parse_review returned. Replacing every returned
    # title with "Unrelated invented finding" left it passing, so it protected
    # finding identity against nothing at all.
    assert "empty names" in findings[0]["title"].lower(), (
        f"the parsed finding is not about the seeded defect: {findings[0]['title']!r}"
    )


def test_the_same_file_WITHOUT_the_defect_is_clean() -> None:
    """GREEN, and the half the issue says matters.

    A stage wedged at "findings" passes the red half above. Only this separates
    it from one that works.
    """
    verdict, findings = CM.parse_review(_fixture("defect-removed.review.md"))
    assert verdict == CM.PARSE_CLEAN
    assert findings == []


def test_the_pair_reviews_THE_SAME_SUBJECT() -> None:
    """Otherwise the pair proves nothing about the defect.

    Two transcripts about two different files would satisfy both halves above
    while saying nothing about whether removing the defect is what changed the
    verdict. The patches must differ ONLY in the seeded line.
    """
    present = _fixture("defect-present.patch").splitlines()
    removed = _fixture("defect-removed.patch").splitlines()

    def body(lines: list[str]) -> list[str]:
        # Drop diff metadata (index hashes differ by construction).
        return [ln for ln in lines if ln.startswith("+") and not ln.startswith("+++")]

    b_present, b_removed = body(present), body(removed)
    differing = [
        (a, b) for a, b in zip(b_present, b_removed) if a != b
    ]
    assert len(b_present) == len(b_removed), "the two patches are different shapes"
    assert len(differing) == 1, (
        f"the pair differs in {len(differing)} lines, not 1; it is not a "
        f"controlled comparison: {differing}"
    )
    assert "is None" in differing[0][0] and "not name" in differing[0][1]


# --------------------------------------------------------------------------- #
# The zero that is not a clean bill of health.
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("fixture", ["absent.review.md", "truncated.review.md",
                                     "prose-only.review.md"])
def test_a_transcript_that_says_nothing_is_UNPARSEABLE_not_clean(fixture: str) -> None:
    """All three hold zero finding headings, exactly like a clean review.

    A reviewer that crashed, was cut off, or answered in some other shape must
    not be recorded as having examined the change and found it sound. #952's
    denominator convention, applied to a review.
    """
    verdict, findings = CM.parse_review(_fixture(fixture))
    assert verdict == CM.PARSE_UNPARSEABLE, (
        f"{fixture} was read as {verdict!r}; a transcript with no findings and "
        f"no clean statement has not established anything"
    )
    assert findings == []


def test_the_transcript_corpus_contains_ALL_THREE_verdicts() -> None:
    """A corpus of one verdict cannot detect a parser wedged at that verdict.

    Asserted rather than assumed, because the natural way to extend this corpus
    later is with more of whichever case you were thinking about.
    """
    verdicts = {CM.parse_review(p.read_text(encoding="utf-8"))[0]
                for p in FIXTURES.glob("*.review.md")}
    assert verdicts == {CM.PARSE_FINDINGS, CM.PARSE_CLEAN, CM.PARSE_UNPARSEABLE,
                        CM.PARSE_FORMAT_MISMATCH}, (
        f"the fixture corpus covers only {verdicts}"
    )


def test_a_real_review_in_another_shape_is_a_FORMAT_MISMATCH_not_absent() -> None:
    """A review that HAPPENED must not be recorded as one that did not (#1259).

    On #1056 both passes returned genuine findings as `- **MEDIUM - file:line**`
    bullets. `parse` said `unparseable`, and step 1c turns that into `skipped /
    reviewer-unavailable` - a durable receipt asserting the opposite of what
    happened. The two are different facts and now have different words.
    """
    verdict, findings = CM.parse_review(_fixture("bullet-shape.review.md"))
    assert verdict == CM.PARSE_FORMAT_MISMATCH, verdict
    assert findings == []


@pytest.mark.parametrize("text", [
    # One prescribed heading plus an off-shape bullet: the bullet was dropped.
    "## Findings\n\n### [HIGH] first\n- File: a.py:1\n\n- **MEDIUM - x.py:1**: second\n",
    # A clean statement contradicted by a finding.
    "## Findings\n\nNone - no defects found.\n\n- **MEDIUM - x.py:1**: a defect\n",
])
def test_a_mixed_or_contradicted_findings_section_is_a_FORMAT_MISMATCH(text: str) -> None:
    """Neither success verdict may be returned with a finding left uncounted
    (counter-model review of #1259)."""
    assert CM.parse_review(text)[0] == CM.PARSE_FORMAT_MISMATCH


def test_a_prescribed_review_whose_fields_mention_a_severity_is_still_FINDINGS() -> None:
    """The negative membership: a well-formed finding's own field text must not
    read as an off-shape one."""
    text = ("## Findings\n\n### [HIGH] a real problem\n- File: x.py:1\n"
            "- Issue: this is a HIGH risk path\n- Suggestion: LOW effort fix\n")
    verdict, findings = CM.parse_review(text)
    assert verdict == CM.PARSE_FINDINGS and len(findings) == 1
    assert CM.parse_review(_fixture("real-multi-finding.review.md"))[0] == CM.PARSE_FINDINGS


@pytest.mark.parametrize("text", [
    # A severity word outside the Findings section proves nothing about it.
    "## Findings\n\nLooks fine.\n\n## Red cases\n\n- **HIGH - x.py:1**: example\n",
    # A lowercase English word is not a severity label.
    "## Findings\n\nThe risk here is low, nothing to report.\n",
])
def test_a_severity_word_that_is_not_a_finding_stays_UNPARSEABLE(text: str) -> None:
    """The negative membership: the new verdict must not swallow the old one."""
    assert CM.parse_review(text)[0] == CM.PARSE_UNPARSEABLE


# Per-def "unscoped" exceptions below are legacy CLI cases that never select
# --implementer-flow-run. Existing optional Git tracking tolerates absence. Every
# parametrized case for these named defs passed in #1557 with PATH empty (130
# cases across 104 defs); scoped flows retain explicit @requires_git guards. This is not a
# module exemption, and new tests do not inherit it.
def test_parse_exits_non_zero_on_a_format_mismatch() -> None:  # binary-guard: allow unscoped
    """A caller that forgets to read the verdict must still stop."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "parse", str(FIXTURES / "bullet-shape.review.md")],
        capture_output=True, text=True, check=False,
    )
    assert "COUNTER_MODEL_REVIEW: format-mismatch" in proc.stdout, proc.stdout
    assert proc.returncode != 0


def test_auto_md_never_records_a_format_mismatch_as_a_skip() -> None:
    text = _flat(_auto())
    assert "format-mismatch" in text
    assert "the review HAPPENED" in text


def test_a_real_multi_severity_review_parses() -> None:
    """The recorded first-pass review of PR #1000: seven findings, real body."""
    verdict, findings = CM.parse_review(_fixture("real-multi-finding.review.md"))
    assert verdict == CM.PARSE_FINDINGS
    assert len(findings) == 7
    assert {f["severity"] for f in findings} >= {"HIGH", "MEDIUM"}


# --------------------------------------------------------------------------- #
# The receipt. Item 3: counts queryable across runs, not only in a PR body.
# --------------------------------------------------------------------------- #

def _with_scope(args: tuple[str, ...]) -> list[str]:
    """Since #1461 a default-direction `ran` write REQUIRES --scope. Tests about
    something else get `unverified` - the value that claims nothing - so they
    keep testing their own subject. The refusal itself is tested with
    `_NO_SCOPE_INJECTION`, which this helper honours."""
    out = list(args)
    if _NO_SCOPE_INJECTION in out:
        out.remove(_NO_SCOPE_INJECTION)
        return out
    pairs = list(zip(out, out[1:]))
    if ("--status", "ran") in pairs and "--scope" not in out and "--implementer-exec-log" not in out:
        out += ["--scope", "unverified"]
    return out


_NO_SCOPE_INJECTION = "<no-scope-injection>"


def _write(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(tmp_path), *_with_scope(args)],
        capture_output=True, text=True,
    )


def _reviewer_derivation_fixture(
    tmp_path: Path,
    model: str,
    thread_id: str = "thread-for-counter-model-test",
) -> tuple[Path, Path]:
    exec_log = tmp_path / "reviewer-exec.jsonl"
    exec_log.write_text(
        json.dumps({"type": "thread.started", "thread_id": thread_id}) + "\n",
        encoding="utf-8",
    )
    sessions_dir = tmp_path / "sessions"
    rollout_dir = sessions_dir / "2026" / "09" / "19"
    rollout_dir.mkdir(parents=True)
    (rollout_dir / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text(model, thread_id=thread_id), encoding="utf-8"
    )
    return exec_log, sessions_dir


def _rollout_text(
    turn_model: str, provenance_model: str | None = None, *,
    thread_id: str = "thread-for-counter-model-test",
) -> str:
    """A rollout in the shape codex-cli 0.158.0 writes (measured, issue #1269).

    The session header comes FIRST and carries a `model` of its own - the model
    the base instructions were written for - before any turn_context records
    which model actually ran. Both default to the same value, as they do on a
    real single-model run.
    """
    header = {
        "type": "session_meta",
        "payload": {
            "id": thread_id,
            "base_instructions": {
                "provenance": {"model": provenance_model or turn_model},
            },
        },
    }
    turn = {"type": "turn_context", "payload": {"model": turn_model}}
    return json.dumps(header) + "\n" + json.dumps(turn) + "\n"


def _reviewer_evidence_args(exec_log: Path, sessions_dir: Path) -> list[str]:
    return [
        "--reviewer-exec-log", str(exec_log),
        "--codex-sessions-dir", str(sessions_dir),
    ]


def _implementer_session_fixture(
    tmp_path: Path,
    model: str,
    session_id: str = "session-for-counter-model-test",
) -> tuple[str, Path]:
    projects_dir = tmp_path / "projects"
    project_dir = projects_dir / "fixture-project"
    project_dir.mkdir(parents=True)
    (project_dir / f"{session_id}.jsonl").write_text(
        json.dumps({"type": "assistant", "message": {"model": model}}) + "\n",
        encoding="utf-8",
    )
    return session_id, projects_dir


def _implementer_evidence_args(session_id: str, projects_dir: Path) -> list[str]:
    return [
        "--implementer-session-id", session_id,
        "--claude-projects-dir", str(projects_dir),
    ]


def _write_session_receipt(
    tmp_path: Path, projects_dir: Path, *args: str, status: str = "ran"
) -> subprocess.CompletedProcess:
    if status == "ran":
        exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
        review_args = _reviewer_evidence_args(exec_log, sessions_dir)
    else:
        review_args = ["--reason", "reviewer-unavailable"]
    return _write(
        tmp_path, "--issue", "1047", "--branch", "b", "--status", status,
        *review_args, "--claude-projects-dir", str(projects_dir), *args,
    )


def test_implementer_is_derived_from_the_matching_session(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    model = "claude-sonnet-5"
    session_id, projects_dir = _implementer_session_fixture(tmp_path, model)
    # A suffix match (as used for Codex rollouts) must not match this decoy.
    (projects_dir / f"prefix-{session_id}.jsonl").write_text(
        '{"model":"claude-wrong-model"}\n', encoding="utf-8"
    )
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementer"] == f"claude/{model}"


@pytest.mark.parametrize("environment_id", [None, ""])
def test_a_missing_implementer_session_id_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environment_id: str | None
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    if environment_id is not None:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", environment_id)
    proc = _write_session_receipt(tmp_path, tmp_path / "projects")
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    assert "missing implementer identity" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_an_implementer_session_without_a_matching_transcript_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "claude-opus-5")
    transcript = next(projects_dir.rglob("*.jsonl"))
    # The filename must be EXACTLY the id plus .jsonl, not merely end with it.
    transcript.rename(transcript.with_name(f"prefix-{session_id}.jsonl"))
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    assert "expected one Claude transcript" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_multiple_matching_implementer_transcripts_are_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "claude-opus-5")
    other_project = projects_dir / "another-project"
    other_project.mkdir()
    (other_project / f"{session_id}.jsonl").write_text(
        '{"model":"claude-sonnet-5"}\n', encoding="utf-8"
    )
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    assert "expected one Claude transcript" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


@pytest.mark.parametrize("model", ["<synthetic>", "<future-session-placeholder>", "   "])
def test_non_real_implementer_model_shapes_are_refused(  # binary-guard: allow unscoped
    tmp_path: Path, model: str,
) -> None:
    # <future-session-placeholder> is deliberately novel, not denylisted in source.
    session_id, projects_dir = _implementer_session_fixture(tmp_path, model)
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    assert "contains no real-shaped model entry" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_an_implementer_transcript_without_model_entries_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    next(projects_dir.rglob("*.jsonl")).write_text(
        '{"type":"user","message":"hello"}\n', encoding="utf-8"
    )
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    assert "contains no real-shaped model entry" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_unresolved_claude_turns_cannot_be_dropped(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """A turn whose author cannot be resolved refuses the whole implementer set.

    Since #1584 every implementing model is recorded, so a turn with an unknown
    or blank model is a possible author the receipt would silently omit. It is
    refused, not dropped - even beside real models. The one exception is a
    harness-synthesised record (#1615), pinned by the tests that follow.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    next(projects_dir.rglob("*.jsonl")).write_text(
        "".join(
            json.dumps({"type": "assistant", "message": {"model": model}}) + "\n"
            for model in (
                "claude-opus-5",
                "claude-sonnet-5",
                "  <future-session-placeholder>  ",
                " ",
            )
        ),
        encoding="utf-8",
    )
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID
    assert "no real-shaped model entry" in proc.stderr
    assert not list(tmp_path.glob("*.json"))


def _synthetic_record(
    output_tokens: int = 0, input_tokens: int = 0, model: str = "<synthetic>", **usage: object
) -> dict:
    """The harness's own record - an API error or interrupt, as the host writes it.

    The default usage mirrors the real shape: counters all zero, nested ones
    too, plus the null-valued fields the harness leaves unset.
    """
    return {
        "type": "assistant",
        "isSidechain": False,
        "isApiErrorMessage": True,
        "message": {
            "model": model,
            "content": [{"type": "text", "text": "Login expired · Please run /login"}],
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
                "server_tool_use": {"web_search_requests": 0, "web_fetch_requests": 0},
                "cache_creation": {"ephemeral_1h_input_tokens": 0, "ephemeral_5m_input_tokens": 0},
                "service_tier": None,
                **usage,
            },
        },
    }


def _real_record(model: str = "claude-opus-5") -> dict:
    return {"type": "assistant", "message": {"model": model}}


def test_one_harness_synthesised_record_does_not_block_a_real_transcript(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """REGRESSION for #1615: fails on the code before the fix.

    A long session routinely carries one `<synthetic>` record the harness wrote
    itself (zero tokens in, zero out - no model ran). It used to abort the whole
    derivation with "contains no real-shaped model entry" beside 1300+ real
    turns, so a clean review could not be recorded at all.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(
        projects_dir, _real_record(), _synthetic_record(), _real_record(), _real_record("claude-sonnet-5")
    )
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementers"] == ["claude/claude-opus-5", "claude/claude-sonnet-5"]


@pytest.mark.parametrize(
    "unresolved",
    [
        pytest.param((_synthetic_record(output_tokens=12),), id="synthetic-claiming-output"),
        pytest.param((_synthetic_record(input_tokens=40),), id="synthetic-claiming-input"),
        pytest.param((_synthetic_record(cache_read_input_tokens=40),), id="synthetic-claiming-cache-read"),
        pytest.param((_synthetic_record(cache_creation_input_tokens=40),), id="synthetic-claiming-cache-write"),
        pytest.param(
            (_synthetic_record(cache_creation={"ephemeral_5m_input_tokens": 40}),), id="synthetic-nested-counter"
        ),
        pytest.param(({"type": "assistant", "message": {"model": "<synthetic>"}},), id="synthetic-without-usage"),
        pytest.param((_synthetic_record(model="<future-session-placeholder>"),), id="unknown-sentinel-zero-usage"),
        pytest.param((_synthetic_record(model=" "),), id="blank-zero-usage"),
    ],
)
def test_only_a_zero_token_synthetic_record_may_be_skipped(  # binary-guard: allow unscoped
    tmp_path: Path, unresolved: tuple
) -> None:
    """The #1615 exception is narrow: label AND zero usage, nothing else.

    Each case sits beside a real turn, so the refusal can only come from the
    unresolved record - the #1584 rule that an unknown author is not dropped.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(projects_dir, _real_record(), *unresolved)
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    assert "no real-shaped model entry" in proc.stderr
    assert not list(tmp_path.glob("*.json"))


def test_a_transcript_of_only_synthetic_records_stays_unknown(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """Skipping harness records must not turn 'no author' into a receipt."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(projects_dir, _synthetic_record(), _synthetic_record())
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    assert "no real-shaped model entry" in proc.stderr
    assert not list(tmp_path.glob("*.json"))


# --------------------------------------------------------------------------- #
# Issue #1109: an identity comes from the assistant, not from what it asked for.
#
# The extractor these pin replaced a whole-file regex for `"model": "..."` that
# kept the LAST hit. A transcript records every tool call the assistant made,
# arguments included, and some of those arguments are named `model` - on this
# host `mcp__substrate__add_worker` carries `input.model: "opus"`. So the field
# that exists to prove "the reviewer was a different model from the author"
# could be filled from a request the author happened to make last.
#
# Every case below except the two marked PRESERVATION fails on the pre-#1109
# extractor. That was verified by running them against a copy of the old source,
# not asserted; a fixture that is green on the buggy code proves nothing.
# --------------------------------------------------------------------------- #

def _nested_tool_record(assistant_model: str | None) -> dict:
    """The issue's specimen: a decoy `model` inside a tool_use argument.

    Key order matters and is deliberate. `message.model` is serialised BEFORE
    `content`, so the decoy is the LAST `"model"` substring in the line - which
    is precisely what a last-match-wins text scan selects.
    """
    message: dict = {}
    if assistant_model is not None:
        message["model"] = assistant_model
    message["content"] = [
        {
            "type": "tool_use",
            "id": "tool-1",
            "name": "mcp__substrate__add_worker",
            "input": {"model": "tool-request-model"},
        }
    ]
    return {"type": "assistant", "message": message}


def _overwrite_transcript(projects_dir: Path, *records: object) -> Path:
    """Replace the fixture transcript with these JSONL lines (str written raw)."""
    transcript = next(projects_dir.rglob("*.jsonl"))
    transcript.write_text(
        "".join(
            (r if isinstance(r, str) else json.dumps(r)) + "\n" for r in records
        ),
        encoding="utf-8",
    )
    return transcript


def test_a_nested_tool_argument_cannot_supply_the_implementer(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The headline defect, through the PUBLIC writer.

    Pre-#1109 this recorded `claude/tool-request-model`: the name of a model the
    session ASKED a tool for, standing in for the model that did the work.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(projects_dir, _nested_tool_record("claude-sonnet-5"))
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementer"] == "claude/claude-sonnet-5"


def test_an_assistant_message_without_a_model_refuses_to_write(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Absence must read as absence, not as the nearest available string.

    The sharpest half of the defect: deleting the real identity changed NOTHING
    pre-#1109 - the decoy answered either way, so "the transcript says who wrote
    this" and "the transcript does not" produced byte-identical receipts.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(projects_dir, _nested_tool_record(None))
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stdout
    assert "contains no real-shaped model entry" in proc.stderr
    assert "nested tool arguments cannot supply one" in proc.stderr
    assert "tool-request-model" not in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_a_non_assistant_record_cannot_supply_the_implementer(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Eligibility is the record's TYPE, not the presence of a model key.

    Both decoys sit AFTER the real assistant turn, so a last-match-wins scan
    prefers them; a structural parser cannot see them as identities at all.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(
        projects_dir,
        {"type": "assistant", "message": {"model": "claude-opus-5"}},
        {"type": "user", "message": {"model": "user-side-decoy"}},
        {"model": "bare-record-decoy"},
    )
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementer"] == "claude/claude-opus-5"


def test_a_truncated_record_cannot_fabricate_an_implementer(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Malformed input is COUNTED and refused, never pattern-matched.

    A transcript truncated mid-write is an ordinary accident, and pre-#1109 it
    was the most alarming case: the scan lifted a model out of a record the
    parser could not read, and the writer exited 0 on it.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(
        projects_dir,
        '{"type":"assistant","message":{"model":"fabricated-from-garbage"',
    )
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stdout
    assert "fabricated-from-garbage" not in proc.stderr
    # The census is the point: "1 unparseable" and "0 eligible" are different
    # facts about an empty result, and a diagnostic that cannot tell them apart
    # sends the reader looking in the wrong place.
    assert "line 1 is not JSON" in proc.stderr
    assert "COUNTER_MODEL_EVIDENCE: UNKNOWN" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_the_extractor_answers_the_issue_1109_specimens_directly(tmp_path: Path) -> None:
    """The same two specimens at the EXTRACTION seam, not only through the CLI.

    Both writer-level cases above route through `cmd_write`, so a regression
    that moved the decision into the caller could leave them green. This pins
    the function the issue names.
    """
    _, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    session_id = "session-for-counter-model-test"

    _overwrite_transcript(projects_dir, _nested_tool_record("real-implementer"))
    identity, error = CM._derive_implementer_from_session(session_id, projects_dir)
    assert (identity, error) == ("claude/real-implementer", None)

    _overwrite_transcript(projects_dir, _nested_tool_record(None))
    identity, error = CM._derive_implementer_from_session(session_id, projects_dir)
    assert identity is None
    assert error is not None and "no real-shaped model entry" in error


@pytest.mark.parametrize(
    "separator",
    # BUILT WITH chr(), never written raw into this file. A source file
    # holding a raw U+0085/U+2028/U+2029 is itself ambiguous to every tool
    # that numbers its lines with str.splitlines() - including one of this
    # repository's own gates, which mis-numbered this file's waiver comments
    # and reported two correctly-waived sites as violations. The runtime
    # VALUE is identical, so the property under test is unchanged.
    [chr(0x85), chr(0x2028), chr(0x2029), "\v", "\f",
     chr(0x1C), chr(0x1D), chr(0x1E)],
)
def test_message_content_cannot_decide_the_identity(  # binary-guard: allow unscoped
    tmp_path: Path, separator: str
) -> None:
    """A separator character inside message TEXT must not move the verdict.

    Raised by the counter-model review of #1109 and accepted. JSONL is
    newline-delimited, but `str.splitlines()` also breaks on these eight
    characters, every one of which is legal raw inside a JSON string. Splitting
    on them tore one record into fragments, so the older model won a switch the
    newer record had made - unrelated message content deciding the identity,
    which is the very defect #1109 exists to close, re-entering through the
    parser meant to close it.

    ONLY THREE OF THE EIGHT PARAMS ARE REGRESSION CASES, and saying so is the
    point of this paragraph. Verified against the `splitlines()` source: U+0085,
    U+2028 and U+2029 fail there; `\\v`, `\\f`, U+001C, U+001D and U+001E pass,
    because `json.dumps` escapes those five rather than emitting them raw. The
    five are kept as PRESERVATION - they pin that the escaping is what makes
    them safe, so a writer that ever emitted one raw would be caught - but they
    are not evidence for this fix and must not be counted as such.

    Reachable, not hypothetical: 1 of 120 real transcripts on the authoring host
    already carried 19 of these characters (7 NEL, 10 LS, 2 PS - exactly the
    three that are raw-reachable).
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(
        projects_dir,
        {"type": "assistant", "message": {"model": "claude-opus-5"}},
        # `ensure_ascii=False` writes the separator RAW, as a real transcript does.
        json.dumps(
            {
                "type": "assistant",
                "message": {
                    "model": "claude-sonnet-5",
                    "content": [{"type": "text", "text": f"a{separator}b"}],
                },
            },
            ensure_ascii=False,
        ),
    )
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementers"] == ["claude/claude-opus-5", "claude/claude-sonnet-5"]


@pytest.mark.parametrize(
    ("records", "census"),
    [
        pytest.param((), "read 0 record(s); 0 unparseable; 0 eligible", id="empty"),
        pytest.param(
            ({"type": "assistant", "message": {"model": "<synthetic>"}},),
            "read 1 record(s); 0 unparseable; 1 eligible",
            id="sentinel-only",
        ),
    ],
)
def test_the_refusal_census_separates_empty_from_sentinel_only(  # binary-guard: allow unscoped
    tmp_path: Path, records: tuple, census: str
) -> None:
    """Two empty results that mean different things must not print alike.

    From the review's red cases. Both transcripts here yield no identity, but
    one was never asked anything and the other answered with a placeholder -
    'there was nothing to look at' versus 'I looked and found nothing'. A
    diagnostic that cannot separate them sends the reader to the wrong place.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(projects_dir, *records)
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stdout
    assert census in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


@pytest.mark.parametrize(
    "message",
    [
        {"model": 5},
        {"model": None},
        {"model": ["claude-opus-5"]},
        "a message that is not an object",
    ],
)
def test_a_non_string_declared_model_is_not_an_identity(  # binary-guard: allow unscoped
    tmp_path: Path, message: object
) -> None:
    """PRESERVATION of the refusal path under shapes the old scan never saw.

    A regex over text could only ever yield a string. A structural parser meets
    integers, nulls and lists, and each has to land in the same refusal rather
    than in a `claude/5`-shaped receipt or a traceback.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "discarded")
    _overwrite_transcript(projects_dir, {"type": "assistant", "message": message})
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stdout
    assert "contains no real-shaped model entry" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_a_skip_derives_its_implementer_and_keeps_a_null_reviewer(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "claude-sonnet-5")
    proc = _write_session_receipt(
        tmp_path, projects_dir, "--implementer-session-id", session_id, status="skipped"
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["status"] == "skipped"
    assert receipt["implementer"] == "claude/claude-sonnet-5"
    assert receipt["reviewer"] is None


@pytest.mark.parametrize("missing", ["session-id", "transcript"])
def test_a_skip_without_a_derivable_implementer_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    # #1046 accepted skips with a literal identity; #1047 deliberately fails closed.
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    args = [] if missing == "session-id" else ["--implementer-session-id", "missing-session"]
    proc = _write_session_receipt(tmp_path, tmp_path / "projects", *args, status="skipped")
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    expected = (
        "missing implementer identity" if missing == "session-id"
        else "no transcript matching session_id"
    )
    assert expected in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


@pytest.mark.parametrize("flag", [None, "", "explicit-session"])
def test_implementer_session_id_uses_flag_or_environment(  # binary-guard: allow unscoped
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flag: str | None
) -> None:
    session_id, projects_dir = _implementer_session_fixture(
        tmp_path, "claude-sonnet-5", flag or "environment-session"
    )
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "unmatched-session" if flag else session_id)
    args = [] if flag is None else ["--implementer-session-id", flag]
    proc = _write_session_receipt(tmp_path, projects_dir, *args)
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementer"] == "claude/claude-sonnet-5"


# The five parameterizations #1472 saw fail when launched from Codex, plus the
# two flag cases beside them.
LAUNCHER_SENSITIVE_SELECTION = (
    "missing_implementer_session_id or skip_without_a_derivable_implementer"
    " or implementer_session_id_uses_flag"
)


@pytest.mark.parametrize("ambient", [
    {"CODEX_THREAD_ID": "planted-ambient-codex-thread"},
    {"CLAUDE_CODE_SESSION_ID": "planted-ambient-claude-session"},
    {"CODEX_THREAD_ID": "planted-ambient-codex-thread",
     "CLAUDE_CODE_SESSION_ID": "planted-ambient-claude-session"},
], ids=["codex", "claude", "both"])
def test_identity_tests_do_not_depend_on_the_launching_agent(ambient: dict[str, str]) -> None:
    """RED before #1472: under an ambient CODEX_THREAD_ID, 5 of these 7 failed.
    The autouse fixture cannot be checked from inside its own process, so the
    selection runs in a child pytest that inherits a planted identity."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_ADDOPTS", "PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT")}
    env.update(ambient)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
         str(Path(__file__).resolve()), "-k", LAUNCHER_SENSITIVE_SELECTION],
        cwd=ROOT, capture_output=True, text=True, env=env,
    )
    # An empty or shrunken selection would pass vacuously; pin the count.
    assert proc.returncode == 0 and re.search(r"\b7 passed\b", proc.stdout), proc.stdout[-3000:]
    assert "failed" not in proc.stdout


def test_literal_implementer_flag_is_no_longer_accepted(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _write_session_receipt(tmp_path, tmp_path / "projects", "--implementer", "claude/opus-5")
    assert proc.returncode == CM.EXIT_USAGE, proc.stderr
    assert "unrecognized arguments: --implementer" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_projects_override_never_touches_the_real_claude_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A find/rglob of real ~/.claude/projects reads every session on this host,
    including other people's live conversations. An override must isolate ALL
    lookup and transcript reads, even when a populated default directory exists.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "claude-sonnet-5")
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    fake_home = tmp_path / "fake-home"
    forbidden_projects = fake_home / ".claude" / "projects"
    forbidden_projects.mkdir(parents=True)
    (forbidden_projects / f"{session_id}.jsonl").write_text(
        '{"model":"claude-private-conversation"}\n', encoding="utf-8"
    )
    monkeypatch.setattr(Path, "home", staticmethod(lambda: fake_home))

    def forbidden_default() -> Path:
        pytest.fail("explicit override must not even resolve the default projects root")

    original_rglob, original_read = Path.rglob, Path.read_bytes
    searched = []

    def isolated_rglob(path: Path, pattern: str):
        assert path in (projects_dir, sessions_dir), f"unexpected transcript search: {path}"
        searched.append(path)
        return original_rglob(path, pattern)

    def isolated_read(path: Path, *args, **kwargs):
        assert path.is_relative_to(tmp_path), f"read outside fixture: {path}"
        assert not path.is_relative_to(fake_home), f"read of default projects root: {path}"
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(CM, "_default_claude_projects_dir", forbidden_default)
    monkeypatch.setattr(Path, "rglob", isolated_rglob)
    monkeypatch.setattr(Path, "read_bytes", isolated_read)
    def isolated_binding(args, evidence, records):
        args.head = "f" * 40
        return {"target_head": args.head, "base_sha": "b" * 40, "merge_base": "b" * 40,
                "patch_sha256": "a" * 64, "method": "captured-patch", "report_record": 1}

    monkeypatch.setattr(CM, "_artifact_binding", isolated_binding)
    monkeypatch.setattr(sys, "argv", [
        str(WRITE_SCRIPT), "write", "--dir", str(tmp_path), "--issue", "1047",
        "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir),
    ])
    assert CM.main() == CM.EXIT_OK
    assert projects_dir in searched
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementer"] == "claude/claude-sonnet-5"


def test_a_SKIP_is_recorded_not_omitted(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The orchestrator's condition E, and the issue's whole premise.

    A skip with a receipt is a state. A skip without one is indistinguishable
    from a stage that was never wired in - which is the condition #934 was
    opened about: 0 of 170 merged PRs, with nothing anywhere recording it.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "934", "--branch", "b", "--status", "skipped",
                  "--reason", "reviewer-unavailable",
                  *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode == 0, proc.stderr
    written = list(tmp_path.glob("*.json"))
    assert len(written) == 1, "a skip wrote no receipt"
    receipt = json.loads(written[0].read_text(encoding="utf-8"))
    assert receipt["status"] == "skipped"
    assert receipt["skip_reason"] == "reviewer-unavailable"


def test_a_skip_must_say_WHICH_skip(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """"Not installed" and "invoked, returned nothing usable" say different
    things about whether the stage works. A free-text reason would let them
    share a bucket.

    (#1015 removed "someone decided not to" from the set entirely - it is no
    longer one of the things a reason has to distinguish.)"""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "934", "--branch", "b", "--status", "skipped",
                  *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode == CM.EXIT_USAGE, proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_codex_absent_is_a_DISTINCT_skip_reason(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """#1015's green half: the reason the probe exists to record is accepted."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "1015", "--branch", "b", "--status", "skipped",
                  "--reason", "codex-absent",
                  *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode == 0, proc.stderr
    written = list(tmp_path.glob("*.json"))
    assert len(written) == 1, "a codex-absent skip wrote no receipt"
    assert json.loads(written[0].read_text(encoding="utf-8"))["skip_reason"] == "codex-absent"


@pytest.mark.parametrize("reason", ["codex-absent", "reviewer-unavailable"])
def test_a_skip_without_a_reviewer_records_an_explicit_null(  # binary-guard: allow unscoped
    tmp_path: Path, reason: str
) -> None:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "1046", "--branch", "b", "--status", "skipped",
                  "--reason", reason, *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode == 0, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["reviewer"] is None


def test_a_skip_naming_a_reviewer_is_REFUSED_at_the_write_path(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "1046", "--branch", "b", "--status", "skipped",
                  "--reason", "reviewer-unavailable",
                  "--reviewer-exec-log", str(tmp_path / "unused.jsonl"),
                  *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode == CM.EXIT_USAGE, proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_a_skip_naming_a_reviewer_is_REFUSED_on_a_receipt_ALREADY_ON_DISK(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "1046", "--branch", "b", "--status", "skipped",
                  "--reason", "reviewer-unavailable", *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode == 0, proc.stderr
    receipt_path = next(tmp_path.glob("*.json"))

    clean = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--dir", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert clean.returncode == 0, f"the unmutated receipt already fails: {clean.stderr}"

    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["reviewer"] = "codex/gpt-5.5"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--dir", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert proc.returncode == CM.EXIT_INVALID
    assert "must not carry a reviewer" in (proc.stdout + proc.stderr)


def test_a_ran_write_without_a_reviewer_is_REFUSED(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "1046", "--branch", "b", "--status", "ran", "--scope", "unverified",
                  *_implementer_evidence_args(session_id, projects_dir), "--passes", "1")
    assert proc.returncode == CM.EXIT_USAGE, proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_reviewer_is_derived_from_the_matching_rollout(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    model = "fixture-review-model"
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, model)
    proc = _write(
        tmp_path, "--issue", "1048", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["reviewer"] == f"codex/{model}"


@pytest.mark.parametrize("exec_log_kind", ["missing", "unreadable"])
def test_a_missing_or_unreadable_exec_log_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path, exec_log_kind: str
) -> None:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    exec_log = tmp_path / "reviewer-exec.jsonl"
    if exec_log_kind == "unreadable":
        exec_log.mkdir()
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    proc = _write(
        tmp_path, "--issue", "1048", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
    )
    assert proc.returncode == CM.EXIT_INVALID
    assert "cannot read evidence" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_an_exec_log_without_a_thread_id_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    exec_log = tmp_path / "reviewer-exec.jsonl"
    exec_log.write_text('{"type":"item.completed"}\n', encoding="utf-8")
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    proc = _write(
        tmp_path, "--issue", "1048", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
    )
    assert proc.returncode == CM.EXIT_INVALID
    assert "names no harness this writer recognises" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_an_exec_log_without_a_matching_rollout_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    exec_log = tmp_path / "reviewer-exec.jsonl"
    exec_log.write_text(
        '{"type":"thread.started","thread_id":"wanted-thread"}\n',
        encoding="utf-8",
    )
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    (sessions_dir / "rollout-other-thread.jsonl").write_text(
        '{"model":"definitely-not-a-model"}\n', encoding="utf-8"
    )
    proc = _write(
        tmp_path, "--issue", "1048", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
    )
    assert proc.returncode == CM.EXIT_INVALID
    assert "expected one Codex rollout" in proc.stderr
    # Zero rollouts for the thread, though others exist (issue #1710): the
    # refusal names the ephemeral launch as a thing to CHECK, not as what
    # happened - a wrong thread id, as here, reads the same way.
    assert "found 0" in proc.stderr
    assert "first check whether" in proc.stderr and "--ephemeral" in proc.stderr
    assert "wrong thread id" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_multiple_matching_reviewer_rollouts_are_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The reviewer side of issue #1400's Nit Store finding (comment
    5867878307): `_derive_reviewer_from_exec_log` used to collect every
    rollout file ending in the thread id and silently take `matches[0]`,
    while `_derive_implementer_from_session` refuses the equivalent
    ambiguity on the implementer side. Two real rollout trees ending in the
    same thread id need a copied or restored sessions directory to occur -
    but when they do, a receipt should name no reviewer rather than an
    arbitrary one of two."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    thread_id = "wanted-thread"
    exec_log = tmp_path / "reviewer-exec.jsonl"
    exec_log.write_text(
        json.dumps({"type": "thread.started", "thread_id": thread_id}) + "\n",
        encoding="utf-8",
    )
    sessions_dir = tmp_path / "sessions"
    first = sessions_dir / "2026" / "09" / "19"
    second = sessions_dir / "2026" / "09" / "20"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text("gpt-5.5", thread_id=thread_id), encoding="utf-8"
    )
    (second / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text("gpt-5", thread_id=thread_id), encoding="utf-8"
    )
    proc = _write(
        tmp_path, "--issue", "1400", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    assert "expected one Codex rollout" in proc.stderr
    # Two rollouts is not the ephemeral case, and must not be described as it.
    assert "--ephemeral" not in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_a_matching_rollout_without_a_model_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "discarded")
    rollout = next(sessions_dir.rglob("*.jsonl"))
    rollout.write_text(
        json.dumps({"type": "session_meta", "payload": {"id": "thread-for-counter-model-test"}}) + "\n",
        encoding="utf-8",
    )
    proc = _write(
        tmp_path, "--issue", "1048", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
    )
    assert proc.returncode == CM.EXIT_INVALID
    assert "no turn_context record" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_thread_match_wins_over_a_newer_unrelated_rollout(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    thread_id = "wanted-thread"
    exec_log, sessions_dir = _reviewer_derivation_fixture(
        tmp_path, "right-model", thread_id
    )
    correct_rollout = next(sessions_dir.rglob(f"*{thread_id}.jsonl"))
    unrelated_rollout = correct_rollout.parent / "zzzz-rollout-other-thread.jsonl"
    unrelated_rollout.write_text(
        '{"model":"definitely-not-a-model"}\n', encoding="utf-8"
    )
    os.utime(correct_rollout, (1, 1))
    os.utime(unrelated_rollout, (2, 2))

    proc = _write(
        tmp_path, "--issue", "1048", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["reviewer"] == "codex/right-model"
    assert receipt["reviewer"] != "codex/definitely-not-a-model"


@pytest.mark.parametrize("removed", ["no-diff", "explicit-opt-out"])
def test_a_removed_reason_is_REFUSED_at_the_write_path(  # binary-guard: allow unscoped
    tmp_path: Path, removed: str,
) -> None:
    """#1015's red half at the CLI: the reasons that left the set cannot re-enter
    through the front door."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "1015", "--branch", "b", "--status", "skipped",
                  "--reason", removed,
                  *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode != 0, f"{removed!r} was accepted as a skip reason"
    assert list(tmp_path.glob("*.json")) == [], "a refused receipt was written anyway"


@pytest.mark.parametrize("removed", ["no-diff", "explicit-opt-out"])
def test_a_removed_reason_is_REFUSED_on_a_receipt_ALREADY_ON_DISK(  # binary-guard: allow unscoped
    tmp_path: Path, removed: str
) -> None:
    """The load-bearing case, and the reason the two above are not enough.

    Deleting a member from a tuple and commenting it out look identical in a
    diff, and both leave every OTHER test green. What distinguishes them is
    whether a receipt that already carries the removed reason - written before
    #1015, or by hand - is now REJECTED rather than validated.

    The receipt is produced by the tool itself and then mutated, so the fixture
    cannot drift out of schema and pass for the wrong reason: every field but
    `skip_reason` is one the current writer emits.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "1015", "--branch", "b", "--status", "skipped",
                  "--reason", "reviewer-unavailable",
                  *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode == 0, proc.stderr
    receipt_path = next(iter(tmp_path.glob("*.json")))

    # Control the control: it validates clean BEFORE the mutation.
    clean = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--dir", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert clean.returncode == 0, f"the unmutated receipt already fails: {clean.stderr}"

    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["skip_reason"] = removed
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--dir", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert proc.returncode == CM.EXIT_INVALID, (
        f"validate accepted a receipt carrying the removed reason {removed!r}; "
        "the member was taken out of SKIP_REASONS without being enforced"
    )
    assert removed in (proc.stdout + proc.stderr)


def test_the_TIER_1_DOCS_ONLY_skip_is_written_and_validates(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """#1850 Q5(b): the owner-ruled Tier 1 skip is a committed member.

    The red half is the pre-#1850 writer, which refused `--reason
    tier-1-docs-only` at argparse; the removed reasons above stay refused, so
    widening the set by one name did not reopen the unnamed discretionary skip.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "1850", "--branch", "b", "--status", "skipped",
                  "--reason", "tier-1-docs-only",
                  *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode == 0, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["status"] == "skipped"
    assert receipt["skip_reason"] == "tier-1-docs-only"
    valid = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--dir", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert valid.returncode == 0, valid.stderr


def test_an_UNLISTED_skip_reason_is_still_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The negative control for the widened set: a reason nobody ruled on fails."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    proc = _write(tmp_path, "--issue", "1850", "--branch", "b", "--status", "skipped",
                  "--reason", "tier-2-docs-only",
                  *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode != 0, "an unlisted skip reason was accepted"
    assert list(tmp_path.glob("*.json")) == [], "a refused receipt was written anyway"


def test_the_CAPABILITY_PROBE_precedes_the_invocation(tmp_path: Path) -> None:
    """#1015: the inability to run codex is established BEFORE the invocation,
    not inferred from its wreckage.

    Without the probe, an absent codex is discovered by invoking it and reading
    the debris, which lands in `reviewer-unavailable` - the reason that means
    "invoked, returned nothing usable". Two different facts, one label.

    Doc-level, because the probe lives in a prompt document: the enforceable
    artifact IS the text. The probe must appear in Step 5 item 1a, and it must
    be stated as additive so a present-but-dead codex still reaches
    `reviewer-unavailable`.
    """
    text = _flat(_auto())
    assert "command -v codex" in text, (
        "Step 5 never probes for codex, so an absent binary is still "
        "discovered by invoking it and reading the failure"
    )
    assert "codex-absent" in text
    assert "ADDITIVE, never a replacement" in text, (
        "the probe is not stated as additive; a present-but-dead codex could "
        "be recorded as codex-absent, which is the wrong inability"
    )


def test_the_REVIEWER_COMMAND_does_not_skip_an_empty_diff_either() -> None:
    """Codex, MEDIUM, on this very change: the caller was fixed and the callee
    was not.

    `/flow:auto` Step 5 now says an empty diff gets an ordinary review. But
    `/codex:code_review` carried its own early exit - "If the diff is empty,
    report 'nothing to review vs $BASE' and stop (exit 0)" - which returns no
    findings report at all. Step 1c parses that as `unparseable` and records
    `skipped / reviewer-unavailable`: a skip whose reason names an inability
    that never happened, reached through the callee rather than the caller.

    Removing a skip from one document and leaving it in the one that document
    delegates to is not a removal. This holds both halves together.

    The shallow-clone guard above it is UNAFFECTED and must stay: an
    unresolvable merge base still exits 3 before this path, which is what
    test_a_failed_merge_base_does_not_become_an_empty_clean_review pins.
    """
    review = (COMMANDS / "codex" / "code_review.md").read_text(encoding="utf-8")
    stop_instruction = 'report "nothing to review vs $BASE" and stop'
    assert stop_instruction not in review, (
        "code_review.md still stops on an empty diff, so /flow:auto's promise "
        "that an empty diff is reviewed is defeated by its own reviewer command"
    )
    assert "An empty diff is still handed to the reviewer" in review
    # The shallow-clone guard is a DIFFERENT exit and must survive this change.
    # It moved into the helper with the rest of the procedure (#1847).
    helper = (ROOT / "scripts" / "codex-review-run.sh").read_text(encoding="utf-8")
    assert "no common ancestor" in helper, (
        "the merge-base guard was removed along with the empty-diff exit; an "
        "unresolvable base must still exit 3, not reach the reviewer"
    )


def test_the_PROPERTY_is_enforced_not_just_documented() -> None:
    """"The reviewing model must not be the implementing model" is the rule the
    issue asks for as a PROPERTY rather than a tool name.

    A run whose reviewer IS the implementer is the author agreeing with
    themselves, recorded as independent evidence - worse than no receipt at all,
    because it is counted.

    Tests validate() DIRECTLY against a hand-built receipt dict, not via the
    write CLI (issue #1047, review note): since #1047 made --implementer
    derive from a Claude session transcript (always "claude/<model>") and
    #1048 made --reviewer derive from a codex exec log (always
    "codex/<model>"), the two derivation paths can no longer collide by
    construction - there is no fixture that makes a normal `write` call
    produce equal reviewer/implementer strings anymore. The property this
    test protects is validate()'s own enforcement, independent of whichever
    path produced the values, so it is exercised directly rather than
    through a CLI invocation that can no longer reach the case.
    """
    receipt = {
        "schema": CM.SCHEMA,
        "recorded_at": "2026-09-19T00:00:00Z",
        "issue": "934",
        "branch": "b",
        "status": "ran",
        "reviewer": "claude/fixture-model",
        "implementer": "claude/fixture-model",
        "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
    }
    problems = CM.validate(receipt, "test receipt")
    assert any("must not be the implementing model" in p for p in problems), problems


def test_a_DIFFERENT_reviewer_is_accepted(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The green half: the check must reject the violation and nothing else."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    proc = _write(
        tmp_path, "--issue", "934", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "2", "--accepted", "3",
        "--rejected", "1", "--red-cases-proposed", "4",
        "--red-cases-already-covered", "3",
    )
    assert proc.returncode == 0, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["counts"] == {"accepted": 3, "rejected": 1, "deferred": 0}
    assert receipt["red_cases"] == {"proposed": 4, "already_covered": 3}


def test_coverage_cannot_exceed_what_was_proposed(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The diversity number is already_covered / proposed, and it is the only
    thing that can tell an excellent reviewer from an uncritical author. A ratio
    above 1 corrupts that silently rather than loudly."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    proc = _write(
        tmp_path, "--issue", "934", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
        "--red-cases-proposed", "2", "--red-cases-already-covered", "5",
    )
    assert proc.returncode == CM.EXIT_INVALID
    assert "exceeds proposed" in proc.stderr


def test_an_EMPTY_receipt_directory_is_unknown_not_ok(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """"No receipts" and "no receipts with problems" are different facts.

    Conflating them is how 0 of 170 went unnoticed for two months.
    """
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "validate", "--dir", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert "COUNTER_MODEL_RECEIPTS: unknown" in proc.stdout, proc.stdout
    assert proc.returncode != 0


def test_every_COMMITTED_receipt_is_well_formed_AND_TRACKED() -> None:
    """The receipts in the tree are the record.

    TRACKED, not merely present on disk. `.gitignore` carries a blanket `*.json`
    rule, and `git add` no-ops on an ignored path with no error - so the first
    receipt written here was invisible to git while this test read it happily
    off the filesystem and reported `ok`. In a clean clone there would have been
    no receipts at all and the validator would have said `unknown`: green here,
    red where it gates, which is the same failure this repository hit on #936
    and #953 and #924 before that.

    A validator that reads the working tree cannot see the difference. `git
    ls-files` can.
    """
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "validate"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert "COUNTER_MODEL_RECEIPTS: ok" in proc.stdout, proc.stdout
    assert proc.returncode == 0, proc.stdout

    if shutil.which("git") is None:
        pytest.skip("git lists the tracked set")
    listed = subprocess.run(
        ["git", "ls-files", "--", "docs/measurements/counter-model"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert listed.returncode == 0, listed.stderr
    tracked = {line for line in listed.stdout.split() if line.endswith(".json")}
    on_disk = {f"docs/measurements/counter-model/{p.name}"
               for p in (ROOT / "docs/measurements/counter-model").glob("*.json")}
    assert on_disk, "no receipts on disk - the validator above proved nothing"
    missing = on_disk - tracked
    assert not missing, (
        f"receipt(s) exist but are NOT tracked, so they do not exist in a clean "
        f"clone and this measurement is empty there: {sorted(missing)}"
    )


# --------------------------------------------------------------------------- #
# Every one of these was a counter-model finding on THIS branch. They are the
# stage's own first output, and the reason its red case is not a formality.
# --------------------------------------------------------------------------- #

def test_a_finding_shaped_EXAMPLE_in_another_section_is_not_a_finding() -> None:
    """The reviewer's second output describes INPUTS, and an input worth
    describing often looks exactly like a finding.

    Scanning the whole transcript made a CLEAN review read as `findings` the
    moment its `## Red cases` section carried `### [HIGH] Seeded defect`. The
    verdict has to come from the section it is about.
    """
    clean_with_example = (
        "## Findings\n\nNone - no defects found.\n\n"
        "## Red cases\n\n### [HIGH] Seeded defect\n- supply greet(\"\")\n"
    )
    assert CM.parse_review(clean_with_example)[0] == CM.PARSE_CLEAN

    # ...and the other direction: a clean statement OUTSIDE Findings does not
    # make an empty Findings section clean.
    clean_elsewhere = "## Findings\n\n## Summary\n\nNone - no defects found.\n"
    assert CM.parse_review(clean_elsewhere)[0] == CM.PARSE_UNPARSEABLE

    # ...and a real finding is still found when other sections follow it.
    real = ("## Findings\n\n### [HIGH] a real problem\n- File: x.py:1\n\n"
            "## Red cases\n\n- something\n")
    verdict, findings = CM.parse_review(real)
    assert verdict == CM.PARSE_FINDINGS and len(findings) == 1


def test_a_FENCED_heading_does_not_truncate_the_findings(tmp_path: Path) -> None:
    """A fenced block is content, not structure.

    A finding whose reproduction quotes a `## Example` inside a fence ended the
    Findings section there, so every finding AFTER it vanished from triage - a
    HIGH silently dropped because a MEDIUM above it quoted some markdown. The
    worst shape of all: the review ran, found the defect, and the stage threw
    the finding away.
    """
    transcript = (
        "## Findings\n\n"
        "### [MEDIUM] first one\n- File: a.py:1\n- Issue: reproduce with\n\n"
        "```\n## Example\n```\n\n"
        "### [HIGH] second one, after the fence\n- File: b.py:2\n\n"
        "## Red cases\n\n- something\n"
    )
    verdict, findings = CM.parse_review(transcript)
    assert verdict == CM.PARSE_FINDINGS
    assert [f["severity"] for f in findings] == ["MEDIUM", "HIGH"], (
        f"a fenced heading truncated the section: {findings}"
    )


def test_a_fenced_FINDING_example_is_still_not_a_finding() -> None:
    """The green half of the pair above: masking fences must not start counting
    examples that happen to sit outside a fence's protection."""
    clean = (
        "## Findings\n\nNone - no defects found.\n\n"
        "## Red cases\n\n```\n### [HIGH] Seeded defect\n```\n"
    )
    assert CM.parse_review(clean)[0] == CM.PARSE_CLEAN


# --------------------------------------------------------------------------- #
# THE RETIREMENT TRIGGER MOVED OUT OF THIS FILE (#1017).
#
# Three tests here asserted the trigger's properties by GREPPING the prose of
# `.claude/commands/flow/auto_codex.md` - that it filtered on liveness, that it
# distinguished `unknown`, that it could report all three outcomes, that it
# excluded the registry metadata keys. They were right about what the procedure
# MEANT and silent about what it could SAY, and what it could say was wrong:
# `flow-wave-registry.sh list` exits 0 on an absent registry, so the branch that
# existed to report "I could not look" was unreachable and a host with no
# registry read `RETIREMENT: clear`. A text search for the word `unknown` finds
# that check in perfect health.
#
# The trigger was then evaluated, found clear, and the command retired. The same
# properties are now asserted BEHAVIOURALLY against
# `scripts/flow-driver-retirement-check.sh` in `tests/test_flow_driver_retirement.py`,
# against four committed cases. A pointer rather than a deletion, because the
# next reader here will be looking for exactly these assertions.
# --------------------------------------------------------------------------- #


def test_an_EMPTY_model_identity_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Only the empty-implementer half remains after reviewer derivation.

    An empty reviewer can no longer be supplied as free text; failed reviewer
    derivation is covered by the refusal tests above.
    """
    session_id, projects_dir = _implementer_session_fixture(tmp_path, '')
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    proc = _write(
        tmp_path, "--issue", "934", "--branch", "b", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stderr
    assert "contains no real-shaped model entry" in proc.stderr
    assert list(tmp_path.glob("*.json")) == []


def test_two_runs_in_the_same_second_both_SURVIVE(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The filename carried a second-resolution timestamp and the issue, and the
    write was not exclusive: two runs for one issue inside the same second both
    "succeeded" and left ONE file. A lost run is invisible in a measurement
    whose entire purpose is counting runs."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, 'opus-5')
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    common = [
        "--issue", "934", "--status", "ran", "--scope", "unverified",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir), "--passes", "1",
        "--at", "2026-09-15T12:00:00Z",
    ]
    a = _write(tmp_path, *common, "--branch", "branch-a", "--accepted", "1")
    b = _write(tmp_path, *common, "--branch", "branch-b", "--accepted", "7")
    assert a.returncode == 0 and b.returncode == 0, (a.stderr, b.stderr)

    written = sorted(tmp_path.glob("*.json"))
    assert len(written) == 2, f"a run was overwritten: {written}"
    branches = {json.loads(w.read_text(encoding="utf-8"))["branch"] for w in written}
    assert branches == {"branch-a", "branch-b"}


# --------------------------------------------------------------------------- #
# Issue #1269: each test below was run against 164fdd4 (the pre-fix script)
# and FAILED there; the PR body records each red and green result.
# --------------------------------------------------------------------------- #

def _ran_receipt(tmp_path: Path, out_dir: Path, *extra: str) -> subprocess.CompletedProcess:
    """One `ran` write with derivable evidence, into `out_dir`."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    return subprocess.run(
        [
            sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(out_dir),
            "--issue", "1269", "--status", "ran", "--scope", "unverified", "--passes", "1",
            *_reviewer_evidence_args(exec_log, sessions_dir),
            *_implementer_evidence_args(session_id, projects_dir), *extra,
        ],
        capture_output=True, text=True,
    )


@requires_git
def test_a_receipt_written_into_a_work_tree_SAYS_it_is_untracked(tmp_path: Path) -> None:
    """Item 1. The suite requires every receipt TRACKED; the writer never said so.

    Ruling (orchestrator, #1269): the helper WARNS and never stages - it runs
    mid-flow, sometimes while an index is being built, and an index mutated by a
    helper is a harder surprise to see than an untracked file.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    out_dir = repo / "docs" / "measurements" / "counter-model"
    proc = _ran_receipt(tmp_path, out_dir, "--branch", "b", "--head", "abc1234")
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert "COUNTER_MODEL_TRACKED: untracked (" in proc.stdout
    assert "git add" in proc.stderr, "an untracked receipt must be warned about"
    # WARN ONLY: nothing was staged on the caller's behalf.
    staged = subprocess.run(
        ["git", "-C", str(repo), "diff", "--cached", "--name-only"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert staged == ""


@requires_git
def test_an_IGNORED_receipt_says_git_add_will_skip_it(tmp_path: Path) -> None:
    """`git add` no-ops on an ignored path with no error (#934's original trap)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".gitignore").write_text("*.json\n", encoding="utf-8")
    proc = _ran_receipt(tmp_path, repo / "receipts", "--branch", "b", "--head", "abc1234")
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert "COUNTER_MODEL_TRACKED: untracked (ignored" in proc.stdout


@requires_git
def test_a_receipt_outside_any_work_tree_is_UNKNOWN_never_tracked(tmp_path: Path) -> None:
    out_dir = tmp_path / "not-a-repo"
    probe = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "--is-inside-work-tree"],
        capture_output=True, text=True,
    )
    assert probe.returncode != 0, "precondition: tmp_path must not sit inside a work tree"
    proc = _ran_receipt(tmp_path, out_dir, "--branch", "b", "--head", "abc1234")
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert "COUNTER_MODEL_TRACKED: unknown (" in proc.stdout
    assert "COUNTER_MODEL_TRACKED: tracked" not in proc.stdout


def test_a_ran_receipt_carries_its_REVIEWER_EVIDENCE(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Item 2. The reviewer string had no pointer anyone could re-check."""
    out_dir = tmp_path / "out"
    proc = _ran_receipt(tmp_path, out_dir, "--branch", "b", "--head", "abc1234")
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["reviewer_evidence"]["thread_id"] == "thread-for-counter-model-test"
    assert receipt["reviewer_evidence"]["rollout"] == "2026/09/19/rollout-thread-for-counter-model-test.jsonl"
    assert receipt["reviewer_evidence"]["sources"][0]["sha256"]


def test_reviewer_evidence_is_OPTIONAL_but_checked_when_present() -> None:
    """Ruling (#1269): 120 committed receipts predate the field and must still
    validate; a present field must be well-formed, and a skip carries none."""
    ran = {
        "schema": 1, "recorded_at": "2026-09-28T00:00:00Z", "issue": "1269",
        "branch": "b", "status": "ran", "reviewer": "codex/x",
        "implementer": "claude/y", "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
    }
    assert CM.validate(dict(ran)) == []
    good = dict(ran, reviewer_evidence={"thread_id": "t", "rollout": "r.jsonl"})
    assert CM.validate(good) == []
    for bad in ({"thread_id": "", "rollout": "r"}, {"thread_id": "t"}, "t", None):
        assert CM.validate(dict(ran, reviewer_evidence=bad)), bad
    skipped = {
        "schema": 1, "recorded_at": "2026-09-28T00:00:00Z", "issue": "1269",
        "branch": "b", "status": "skipped", "reviewer": None,
        "implementer": "claude/y", "skip_reason": "codex-absent",
        "reviewer_evidence": {"thread_id": "t", "rollout": "r"},
    }
    assert any("reviewer_evidence" in p for p in CM.validate(skipped))


def test_the_reviewer_is_the_TURN_model_not_the_first_model_key(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Item 3. A real rollout's first `"model"` is the session header's
    base-instructions provenance, not the model that ran the turn. Measured
    equal on three codex-cli 0.158.0 runs; this is the case where they differ."""
    out_dir = tmp_path / "out"
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "discarded")
    next(sessions_dir.rglob("*.jsonl")).write_text(
        _rollout_text("turn-model", provenance_model="instructions-model"),
        encoding="utf-8",
    )
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    proc = subprocess.run(
        [
            sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(out_dir),
            "--issue", "1269", "--branch", "b", "--status", "ran", "--scope", "unverified", "--passes", "1",
            *_reviewer_evidence_args(exec_log, sessions_dir),
            *_implementer_evidence_args(session_id, projects_dir),
        ],
        capture_output=True, text=True,
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["reviewer"] == "codex/turn-model"


def test_a_rollout_whose_turns_DISAGREE_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Item 3. First-match silently picked one of two models."""
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "discarded")
    rollout = next(sessions_dir.rglob("*.jsonl"))
    rollout.write_text(
        _rollout_text("first-model")
        + json.dumps({"type": "turn_context", "payload": {"model": "second-model"}}) + "\n",
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    proc = subprocess.run(
        [
            sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(out_dir),
            "--issue", "1269", "--branch", "b", "--status", "ran", "--scope", "unverified", "--passes", "1",
            *_reviewer_evidence_args(exec_log, sessions_dir),
            *_implementer_evidence_args(session_id, projects_dir),
        ],
        capture_output=True, text=True,
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stdout
    assert "disagree" in proc.stderr
    assert "first-model" in proc.stderr and "second-model" in proc.stderr
    assert list(out_dir.glob("*.json")) == []


def _sidechain_transcript(projects_dir: Path, session_id: str) -> None:
    main = {"type": "assistant", "isSidechain": False,
            "message": {"model": "claude-opus-5"}}
    sub = {"type": "assistant", "isSidechain": True,
           "message": {"model": "claude-haiku-4-5"}}
    _overwrite_transcript(projects_dir, main, sub)


def test_a_SIDECHAIN_record_cannot_supply_the_implementer(tmp_path: Path) -> None:
    """Item 4. A sub-agent's message is not the implementing session speaking.

    On the current harness sub-agent records live in `<session>/subagents/`,
    which the stem lookup never opens; this pins the older INLINE layout, where
    the last-wins rule would have handed the identity to the sub-agent."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "unused")
    _sidechain_transcript(projects_dir, session_id)
    model, error = CM._derive_implementer_from_session(session_id, projects_dir)
    assert error is None, error
    assert model == "claude/claude-opus-5"


def test_a_transcript_of_ONLY_sidechain_records_is_refused(tmp_path: Path) -> None:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "unused")
    _overwrite_transcript(projects_dir, {
        "type": "assistant", "isSidechain": True, "message": {"model": "claude-haiku-4-5"},
    })
    model, error = CM._derive_implementer_from_session(session_id, projects_dir)
    assert model is None and error is not None


def test_a_second_RAN_receipt_for_the_same_branch_and_head_is_REFUSED(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """Title item (Nit Store 5749736750). One run wrote a receipt after pass 1
    and another after pass 2; a corpus reader cannot tell that from two runs."""
    out_dir = tmp_path / "out"
    first = _ran_receipt(tmp_path / "a", out_dir, "--branch", "b", "--head", "abc1234")
    assert first.returncode == CM.EXIT_OK, first.stderr
    second = _ran_receipt(tmp_path / "b", out_dir, "--branch", "b", "--head", "abc1234")
    assert second.returncode == CM.EXIT_INVALID, second.stdout
    existing = next(out_dir.glob("*.json")).name
    assert existing in second.stderr, "the refusal must name the receipt already recorded"
    assert len(list(out_dir.glob("*.json"))) == 1


def test_a_NEW_head_or_an_earlier_SKIP_does_not_block_a_ran_receipt(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """The other verdict: a re-review of new commits, and a run after a skip,
    are distinct attempts and both must be recordable."""
    out_dir = tmp_path / "out"
    session_id, projects_dir = _implementer_session_fixture(tmp_path / "s", "opus-5")
    skip = subprocess.run(
        [
            sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(out_dir),
            "--issue", "1269", "--branch", "b", "--status", "skipped",
            "--reason", "reviewer-unavailable", "--head", "abc1234",
            *_implementer_evidence_args(session_id, projects_dir),
        ],
        capture_output=True, text=True,
    )
    assert skip.returncode == CM.EXIT_OK, skip.stderr
    ran = _ran_receipt(tmp_path / "a", out_dir, "--branch", "b", "--head", "abc1234")
    assert ran.returncode == CM.EXIT_OK, ran.stderr
    later = _ran_receipt(tmp_path / "b", out_dir, "--branch", "b", "--head", "def5678")
    assert later.returncode == CM.EXIT_OK, later.stderr
    assert len(list(out_dir.glob("*.json"))) == 3


def test_the_review_runs_BEFORE_the_quality_gates() -> None:
    """Accepted findings are fixed in the worktree, and those fixes are CODE.

    Placed after the gates, a review fix that breaks lint, types or tests rides
    to the PR ungated - Step 6 only re-gates when the base moved, so a branch
    whose base is current merges it. The first cut of this change had exactly
    that ordering.
    """
    text = _auto()
    step6 = text.split("### Step 5:", 1)[1].split("### Step 6:", 1)[0]
    review = step6.index("**Counter-model review**")
    gates = step6.index("**Quality gates**")
    assert review < gates, (
        "the counter-model review is placed AFTER the quality gates; fixes it "
        "accepts would never be gated"
    )


def test_an_UNPARSEABLE_review_is_a_SKIP_not_a_clean_run() -> None:
    """Recording a review that never happened as one that found nothing.

    A reviewer whose transcript is absent or truncated yields zero findings,
    and a `ran` receipt with zero counts enters the measurement as "examined,
    nothing wrong".

    NARROWED BY #1015. This test used to cover an empty diff too, on the
    reasoning that "a reviewer handed nothing to read and a reviewer that read
    the change and found nothing wrong are opposite facts". The owner ruled on
    2026-09-16 that the ONLY condition for skipping is the inability to run
    codex, so an empty diff now gets an ordinary review and an ordinary `ran`
    receipt. The empty-diff half is therefore GONE, not relaxed - and
    `test_a_removed_reason_is_REFUSED_on_a_receipt_ALREADY_ON_DISK` below holds
    the removal in place so it cannot drift back in as prose.
    """
    text = _flat(_auto())
    assert "unparseable" in text
    assert "never a `ran` receipt with zeros" in text


def test_the_receipt_helper_is_RESOLVED_not_assumed_present() -> None:
    """`/flow:auto` runs against other repositories, which do not contain CPP's
    scripts. A bare `python3 scripts/counter-model-receipt.py` resolves inside
    the target worktree and simply is not there."""
    text = _auto()
    assert "~/.claude/scripts/counter-model-receipt.py" in text
    assert "CLAUDE_PLUGIN_ROOT" in text.split("### Step 5:", 1)[1].split("### Step 6:", 1)[0]


# --------------------------------------------------------------------------- #
# The command surfaces. What must be true of them, and what must NOT change.
# --------------------------------------------------------------------------- #

def _auto() -> str:
    return (COMMANDS / "flow" / "auto.md").read_text(encoding="utf-8")


def _flat(text: str) -> str:
    """Collapse whitespace before matching prose.

    A sentence in a markdown document wraps, so a raw substring test for it is
    really a test of where the line breaks fall. The first cut of the property
    assertion below failed for exactly that reason while the property was
    present and correct - a test that was wrong about its own subject.
    """
    return " ".join(text.split())


def test_flow_auto_carries_the_stage_as_a_PROPERTY() -> None:
    """Item 2 of the issue: state the rule as a property, not a tool name, so a
    qwen or gemma lane inherits it without an edit here."""
    text = _flat(_auto()).lower()
    assert "the reviewing model must not be the implementing model" in text
    assert "counter-model review" in text


def test_the_stage_runs_by_DEFAULT_and_a_skip_is_recorded() -> None:
    """Opt-in is the defect this issue names, so the surface must not describe
    the stage as something to opt into."""
    text = _flat(_auto())
    assert "IT RUNS BY DEFAULT" in text
    assert "ALWAYS, including on a skip" in text


def test_the_step_numbering_is_SEVEN_STEPS() -> None:
    """/flow:auto is numbered by the steps it actually has (#1857).

    Adding this stage did not renumber the flow: prominence was never the
    defect - the stage went unused for 170 PRs because it lived in a SEPARATE
    COMMAND. #1850 then retired Step 5 and froze the numbers; #1857 removed it
    and folded Verify CI and Deploy into one after-merge Step 7, paying the
    citation cascade once (the #775 no-bypass guards pin `Step 3/7`).

    Pinned here so a later change that renumbers meets this reason first, and
    so a retired placeholder step cannot come back.
    """
    text = _auto()
    assert "Step 3/7: ELI5" in text, "the ELI5 gate's step label moved"
    for n in range(1, 8):
        assert f"Step {n}/7" in text, f"no Step {n}/7 report line"
    assert not re.search(r"Step \d+/(9|8|10)\b", text), "flow/auto.md carries a step label from another layout"
    assert "/7: retired" not in text, "a retired placeholder step is numbered again"


def test_adding_the_stage_LEFT_THE_ELI5_GATE_BYTE_IDENTICAL() -> None:
    """The issue's own Constraints: this stage is additional, never a substitute
    for approval (#775). A new gate that quietly relaxed an older one would be
    the worst possible outcome of adding review.

    ASSERTED AS "UNCHANGED FROM main", not by hunting for words. The first cut
    searched the Step 3 section for `auto-granted` and failed immediately -
    because that section DOCUMENTS the absence of the value ("deliberately no
    `auto-granted` value..."). Good documentation of a rule makes a text guard
    about that rule more false-positive, not less; it is the third time in two
    days a search of mine has matched its own documentation.

    The no-bypass property itself already has a dedicated guard in
    tests/test_eli5_gate_not_bypassable.py. Duplicating it badly here would be
    worse than not covering it, so this asserts the narrower thing that is
    genuinely mine to protect: my change did not touch the gate at all.
    """
    import shutil
    if shutil.which("git") is None:
        pytest.skip("git reads the base revision of the command document")

    proc = subprocess.run(
        ["git", "show", "origin/main:.claude/commands/flow/auto.md"],
        cwd=ROOT, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        pytest.skip("origin/main is not available in this checkout")

    def eli5_section(text: str) -> str:
        """The APPROVAL GATE of Step 3: from `**This is a gate:**` to Step 4.

        Narrowed by issue #1301. This used to compare all of Step 3, which made
        a guard written for one change (#934) block every later edit to the
        step - including #1301's fix to the spec LOOKUP list above the gate,
        which is not the approval gate at all. What this test exists to hold
        still is the gate: the approval requirement and its no-bypass rule.
        """
        after = text.split("### Step 3: ELI5", 1)
        assert len(after) == 2, "the ELI5 step heading is gone"
        step3 = after[1].split("### Step 4", 1)[0]
        gate = step3.split("**This is a gate:**", 1)
        assert len(gate) == 2, "the `**This is a gate:**` block is gone from Step 3"
        # The flow's step TOTAL sits in the gate's report label (`Step 3/7`).
        # #1857 renumbered the flow, which changes only that total; the total
        # is pinned by test_the_step_numbering_is_SEVEN_STEPS, so it is masked
        # here and every other byte of the gate is still compared.
        return re.sub(r"`Step 3/\d+: ELI5 complete", "`Step 3/N: ELI5 complete", gate[1])

    base, now = eli5_section(proc.stdout), eli5_section(_auto())
    assert base.strip(), "the base revision yielded an empty ELI5 section"
    assert now == base, (
        "the ELI5 approval gate changed while adding the counter-model stage; "
        "this stage is additional, never a substitute for approval (#775)"
    )


# ---------------------------------------------------------------------------
# Issue #1030, defect 3: the receipt is written after the point the gate
# requires it to be TRACKED. Nothing staged a fresh receipt between item 1d's
# write and item 2's quality gates, so the first run to reach here always
# failed test_every_COMMITTED_receipt_is_well_formed_AND_TRACKED on its first
# attempt - an ordering defect, not a false green (the gate correctly
# refused), but one that cost a wasted full gate run every single time.
# ---------------------------------------------------------------------------


def test_the_receipt_is_staged_before_the_quality_gates_run() -> None:
    text = _auto()
    step6 = text.split("### Step 5:", 1)[1].split("### Step 5b:", 1)[0]
    write_call = step6.index('python3 "$CM_RECEIPT" write')
    gates = step6.index("**Quality gates**")
    assert write_call < gates, "the write call moved outside Step 5 as expected"
    stage = step6.find("git add", write_call)
    assert stage != -1 and stage < gates, (
        "the receipt write is not followed by a `git add` staging step before "
        "the quality gates run, so a fresh receipt fails the tracked-receipt "
        "test on the gate's first attempt (issue #1030)"
    )
    assert "docs/measurements/counter-model" in step6[stage : stage + 200], (
        "the staging step does not target the receipts directory"
    )


@pytest.mark.skipif(shutil.which("git") is None, reason="requires git")
def test_the_published_staging_command_actually_tracks_a_fresh_receipt(
    tmp_path: Path,
) -> None:
    """Executes the PUBLISHED command, not a paraphrase of it.

    RED (implicit): before issue #1030's fix, there was no such command to
    extract at all - this test could not have existed against the pre-fix
    document. GREEN: build a repo with the same `.gitignore` negation rule
    the real repo carries for this directory (issue #934), write an untracked
    receipt exactly as `counter-model-receipt.py write` would, run the
    extracted command, and confirm `git ls-files` now lists it.
    """
    import re

    text = _auto()
    step6 = text.split("### Step 5:", 1)[1].split("### Step 5b:", 1)[0]
    anchor = step6.index("Stage the receipt immediately")
    match = re.search(r"```bash\n(.*?)```", step6[anchor:], re.S)
    assert match, "no fenced bash block found after the staging instruction"
    stage_command = match.group(1).strip()
    assert stage_command.startswith("git add"), (
        f"unexpected staging command extracted: {stage_command!r}"
    )

    def git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True,
            # negative-fixture: allow PATH is isolation, not an absence
            env={"HOME": str(tmp_path), "PATH": ISOLATED_PATH,
                 "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"},
        )

    repo = tmp_path / "repo"
    repo.mkdir()
    assert git("init", "-q", "-b", "main", cwd=repo).returncode == 0
    (repo / ".gitignore").write_text(
        "*.json\n!docs/measurements/counter-model/*.json\n", encoding="utf-8"
    )
    receipts_dir = repo / "docs" / "measurements" / "counter-model"
    receipts_dir.mkdir(parents=True)
    git("add", "-A", cwd=repo)
    git("commit", "-qm", "base", cwd=repo)

    # A fresh, UNTRACKED receipt - exactly the state right after cmd_write().
    (receipts_dir / "2026-01-01T000000Z-issue-9999.json").write_text(
        "{}\n", encoding="utf-8"
    )

    proc = subprocess.run(
        ["bash", "-c", stage_command],
        cwd=repo, capture_output=True, text=True,
        # negative-fixture: allow PATH is isolation, not an absence
        env={"HOME": str(tmp_path), "PATH": ISOLATED_PATH,
             "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"},
    )
    assert proc.returncode == 0, proc.stderr

    tracked = git("ls-files", "--", "docs/measurements/counter-model", cwd=repo).stdout
    assert "2026-01-01T000000Z-issue-9999.json" in tracked, (
        f"the published command did not track the fresh receipt:\n{tracked}"
    )


# --- The reviewed commit, derived not asserted (issue #1171) -----------------


def _git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "r"
    repo.mkdir()
    def run(*a: str) -> None:
        subprocess.run(["git", "-C", str(repo), *a], check=True,
                       capture_output=True, text=True)

    run("init", "-q", "-b", "master", ".")
    run("config", "user.email", "t@t")
    run("config", "user.name", "t")
    (repo / "f.txt").write_text("x\n")
    run("add", "-A")
    run("commit", "-qm", "base")
    return repo


@requires_git
def test_head_is_derived_from_the_checkout(tmp_path: Path) -> None:
    """Derived, not passed in, so an unedited call site produces a usable receipt.

    The only receipt-write call site is in `.claude/commands/flow/auto.md`. Requiring
    a `--head` flag there would make this field depend on a document being edited in
    lockstep with this script - the "a marker written by the thing being measured"
    trap #1048 removed from `--reviewer`.
    """
    mod = _load()
    repo = _git_repo(tmp_path)
    real = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    head, warning = mod._derive_head(None, repo)
    assert head == real
    assert warning is None


@requires_git
def test_an_explicit_head_overrides_derivation(tmp_path: Path) -> None:
    mod = _load()
    head, warning = mod._derive_head("abc1234", _git_repo(tmp_path))
    assert head == "abc1234"
    assert warning is None


@requires_git
def test_outside_a_checkout_head_is_absent_and_said_out_loud(tmp_path: Path) -> None:
    """Absent is a state, not a silent one: the receipt stays valid but cannot satisfy
    the finish gate, and the writer says so rather than leaving the gate to report a
    bare `missing` later."""
    mod = _load()
    head, warning = mod._derive_head(None, tmp_path)
    assert head is None
    assert warning and "not a git checkout" in warning


def test_a_receipt_without_a_head_is_still_well_formed() -> None:
    """Every receipt committed before #1171 lacks this field. Making it required would
    invalidate all of them at once, so absence means 'written before the field existed'."""
    mod = _load()
    receipt = {
        "schema": 1, "recorded_at": "2026-09-20T21:15:11Z", "issue": "1071",
        "branch": "b", "status": "ran", "reviewer": "codex/gpt-6-astra",
        "implementer": "claude/claude-opus-5", "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
    }
    assert mod.validate(receipt, "legacy") == []


def test_a_head_that_is_not_an_object_name_is_refused() -> None:
    mod = _load()
    receipt = {
        "schema": 1, "recorded_at": "2026-09-20T21:15:11Z", "issue": "1071",
        "branch": "b", "head": "not-a-sha", "status": "ran",
        "reviewer": "codex/gpt-6-astra", "implementer": "claude/claude-opus-5", "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
    }
    assert any("not a git object name" in p for p in mod.validate(receipt, "bad"))


def test_the_committed_skip_reasons_are_readable_by_the_shell_lane() -> None:  # binary-guard: allow unscoped
    """`flow-finish-gate.sh` validates a skip against this output. A second copy of the
    set in shell is the cross-language drift #890/#1147 kept removing, and it fails in
    the dangerous direction: a stale shell copy would accept a retired reason."""
    got = subprocess.run([sys.executable, str(SCRIPT), "skip-reasons"],
                         capture_output=True, text=True, check=True)
    mod = _load()
    assert got.stdout.split() == list(mod.SKIP_REASONS)
    assert "explicit-opt-out" not in got.stdout


@pytest.mark.parametrize("second_turn", [
    {"type": "turn_context", "payload": {}},
    {"type": "turn_context", "payload": {"model": "   "}},
    '{"type":"turn_context","payload":{"model":"trunc',
])
def test_a_turn_whose_model_is_UNKNOWN_leaves_the_reviewer_unresolved(
    second_turn: object,
) -> None:
    """Counter-model review of #1269: one readable turn saying `A` beside a
    turn whose model cannot be read is not a rollout that says `A`."""
    extra = second_turn if isinstance(second_turn, str) else json.dumps(second_turn)
    model, reason = CM.rollout_turn_model(_rollout_text("gpt-a") + extra + "\n")
    assert model is None
    assert reason is not None and "not established" in reason


def test_REAL_rollout_shapes_still_resolve() -> None:
    """The other verdict: complete, agreeing turns resolve."""
    text = _rollout_text("gpt-a") + json.dumps(
        {"type": "turn_context", "payload": {"model": "gpt-a"}}) + "\n"
    assert CM.rollout_turn_model(text) == ("gpt-a", None)


@pytest.mark.parametrize(("existing", "incoming"), [
    ("abc1234", "abc1234" + "0" * 33),
    ("abc1234" + "0" * 33, "abc1234"),
])
def test_an_ABBREVIATED_and_a_FULL_head_of_one_commit_are_the_same_run(  # binary-guard: allow unscoped
    tmp_path: Path, existing: str, incoming: str
) -> None:
    """Counter-model review pass 2 of #1269: exact string comparison let the
    same commit, spelled two ways, record the same run twice."""
    out_dir = tmp_path / "out"
    first = _ran_receipt(tmp_path / "a", out_dir, "--branch", "b", "--head", existing)
    assert first.returncode == CM.EXIT_OK, first.stderr
    second = _ran_receipt(tmp_path / "b", out_dir, "--branch", "b", "--head", incoming)
    assert second.returncode == CM.EXIT_INVALID, second.stdout
    assert len(list(out_dir.glob("*.json"))) == 1


def test_a_head_that_merely_SHARES_a_short_prefix_is_a_different_run(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "out"
    first = _ran_receipt(tmp_path / "a", out_dir, "--branch", "b", "--head", "abc1234")
    assert first.returncode == CM.EXIT_OK, first.stderr
    second = _ran_receipt(tmp_path / "b", out_dir, "--branch", "b", "--head", "abc1235")
    assert second.returncode == CM.EXIT_OK, second.stderr


@requires_git
def test_the_tracking_notice_can_say_TRACKED_and_is_not_moved_by_a_neighbour(
    tmp_path: Path,
) -> None:
    """The other verdict of the #1269 tracking notice. A fresh write is never
    tracked, so the writer tests alone would pass for a notice that can only
    ever say `untracked`; this shows it CAN say `tracked`, and that staging a
    NEIGHBOUR does not make the target read as tracked."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    target = repo / "receipt.json"
    neighbour = repo / "other.json"
    target.write_text("{}\n", encoding="utf-8")
    neighbour.write_text("{}\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "other.json"], check=True)
    assert CM._tracking_state(target)[0] == "untracked"
    subprocess.run(["git", "-C", str(repo), "add", "receipt.json"], check=True)
    assert CM._tracking_state(target) == ("tracked", None)


# --------------------------------------------------------------------------- #
# The delegated direction (issue #1383): Codex implements, Claude reviews.
# --------------------------------------------------------------------------- #

def _delegated_args(tmp_path: Path, codex_model: str, claude_model: str) -> list[str]:
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, codex_model)
    session_id, projects_dir = _implementer_session_fixture(tmp_path, claude_model)
    return [
        "--issue", "1383", "--branch", "b", "--status", "ran",
        "--implementer-exec-log", str(exec_log),
        "--codex-sessions-dir", str(sessions_dir),
        "--reviewer-session-id", session_id,
        "--claude-projects-dir", str(projects_dir),
    ]


def _delegated_receipt(**overrides: object) -> dict:
    receipt = {
        "schema": CM.SCHEMA,
        "recorded_at": "2026-10-06T00:00:00Z",
        "issue": "1383",
        "branch": "b",
        "status": "ran",
        "direction": "delegated",
        "implementer": "codex/gpt-fixture",
        "implementer_evidence": {"thread_id": "t", "rollout": "2026/r-t.jsonl"},
        "reviewer": "claude/opus-fixture",
        "reviewer_evidence": {"session_id": "s"},
        "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
    }
    receipt.update(overrides)
    return {k: v for k, v in receipt.items() if v is not ...}


def test_a_DELEGATED_review_is_recorded_with_both_sides_DERIVED(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The issue's own case: Codex implemented, the supervising Claude session
    reviewed. Before #1383 there was no honest way to write this receipt, so the
    finish gate went red on every /codex:auto run. Each identity is derived
    from the side that produced it - never handed over as a value."""
    proc = _write(tmp_path, *_delegated_args(tmp_path, "gpt-6-astra", "claude-opus-5-5"))
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["schema"] == CM.SCHEMA_ADAPTERS
    assert receipt["implementer"] == "codex/gpt-6-astra"
    assert receipt["reviewer"] == "claude/claude-opus-5-5"
    assert receipt["implementer_evidence"]["thread_id"] == "thread-for-counter-model-test"
    assert receipt["reviewer_evidence"]["session_id"] == "session-for-counter-model-test"
    assert CM.validate(receipt) == []


def test_a_DELEGATED_receipt_naming_the_SAME_model_twice_is_REFUSED() -> None:
    """NEGATIVE CONTROL (issue #1383). Recording the direction must not open a
    door around the property: the reviewing model must not be the implementing
    model, whichever way round the receipt says they sat."""
    same = _delegated_receipt(implementer="claude/opus-fixture")
    problems = CM.validate(same, "delegated")
    assert any("must not be the implementing model" in p for p in problems), problems
    # ...and the same receipt with two DIFFERENT models is clean, so the refusal
    # above is about the collision and nothing else.
    assert CM.validate(_delegated_receipt(), "delegated") == []


@pytest.mark.parametrize("overrides, needle", [
    ({"implementer_evidence": ...}, "implementer_evidence"),
    ({"reviewer_evidence": {"thread_id": "t", "rollout": "r"}}, "session_id"),
    ({"reviewer": "codex/gpt-fixture", "implementer": "codex/other"}, "not a Claude session"),
    ({"direction": "sideways"}, "direction"),
])
def test_a_MALFORMED_delegated_receipt_is_refused(overrides: dict, needle: str) -> None:
    problems = CM.validate(_delegated_receipt(**overrides), "delegated")
    assert any(needle in p for p in problems), problems


def test_a_delegated_SKIP_is_refused() -> None:
    """The supervising session is always present on a delegated lane, so neither
    committed skip reason - an inability to run the reviewer - can be true."""
    skip = _delegated_receipt(status="skipped", skip_reason="reviewer-unavailable",
                              reviewer=None, reviewer_evidence=...,
                              passes=..., counts=..., red_cases=...)
    problems = CM.validate(skip, "delegated")
    assert any("is not 'ran'" in p for p in problems), problems


def test_a_DEFAULT_direction_receipt_may_not_carry_implementer_evidence() -> None:
    receipt = _delegated_receipt(direction=..., implementer="claude/opus-fixture",
                                 reviewer="codex/gpt-fixture",
                                 reviewer_evidence={"thread_id": "t", "rollout": "r"})
    problems = CM.validate(receipt, "default")
    assert any("recorded only for a codex/ implementer" in p for p in problems), problems
    del receipt["implementer_evidence"]
    assert CM.validate(receipt, "default") == []


@pytest.mark.parametrize("extra", [
    ["--reviewer-exec-log", "x.jsonl"],
    ["--implementer-session-id", "someone"],
])
def test_the_two_directions_cannot_be_MIXED(tmp_path: Path, extra: list[str]) -> None:  # binary-guard: allow unscoped
    proc = _write(tmp_path, *_delegated_args(tmp_path, "gpt-a", "opus-b"), *extra)
    assert proc.returncode == CM.EXIT_USAGE
    assert "cannot be combined" in proc.stderr
    assert not list(tmp_path.glob("*.json"))


def test_a_reviewer_session_still_requires_implementer_evidence(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _write(tmp_path, "--issue", "1", "--branch", "b", "--status", "ran", "--scope", "unverified",
                  "--reviewer-session-id", "s")
    assert proc.returncode == CM.EXIT_INVALID
    assert "missing implementer identity" in proc.stderr


def test_a_delegated_write_without_a_REVIEWER_session_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    args = _delegated_args(tmp_path, "gpt-a", "opus-b")
    i = args.index("--reviewer-session-id")
    del args[i:i + 2]
    proc = _write(tmp_path, *args)
    assert proc.returncode == CM.EXIT_USAGE
    assert "requires reviewer evidence" in proc.stderr


def test_a_delegated_write_whose_reviewer_session_has_NO_transcript_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    args = _delegated_args(tmp_path, "gpt-a", "opus-b")
    args[args.index("--reviewer-session-id") + 1] = "no-such-session"
    proc = _write(tmp_path, *args)
    assert proc.returncode == CM.EXIT_INVALID
    assert "Claude transcript" in proc.stderr
    assert not list(tmp_path.glob("*.json"))


def test_a_THREADLESS_implementer_stream_is_refused_not_attributed(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """Qwen Code and OpenCode streams name no Codex thread, so there is no
    rollout to read the implementing model from. The writer refuses rather than
    guessing - a receipt naming an implementer nobody can re-derive is worse
    than none (issue #1383, deferred for those lanes)."""
    args = _delegated_args(tmp_path, "gpt-a", "opus-b")
    exec_log = Path(args[args.index("--implementer-exec-log") + 1])
    exec_log.write_text(json.dumps({"type": "system", "model": "qwen3.8-code"}) + "\n",
                        encoding="utf-8")
    proc = _write(tmp_path, *args)
    assert proc.returncode == CM.EXIT_INVALID
    assert "names no harness this writer recognises" in proc.stderr
    assert not list(tmp_path.glob("*.json"))


def test_a_delegated_SKIP_is_refused_at_the_write_path(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    args = _delegated_args(tmp_path, "gpt-a", "opus-b")
    args[args.index("--status") + 1] = "skipped"
    proc = _write(tmp_path, *args, "--reason", "reviewer-unavailable")
    assert proc.returncode == CM.EXIT_USAGE
    assert "requires --status ran" in proc.stderr


@requires_git
def test_the_GATE_CONTROL_delegated_receipt_is_itself_WELL_FORMED(tmp_path: Path) -> None:
    """The finish gate reads only branch/head/status, so its control case
    `good-delegated-receipt-at-head` would pass with any body. This pins that
    the body it commits is a receipt this writer actually accepts - otherwise
    the case would prove the gate accepts something no honest run can write."""
    case = (ROOT / "controls" / "counter-model-enrolment" / "cases"
            / "good-delegated-receipt-at-head")
    work = tmp_path / "case"
    shutil.copytree(case, work)
    subprocess.run(["bash", "setup.sh"], cwd=work, check=True, capture_output=True)
    receipt = json.loads(
        (work / "docs/measurements/counter-model/receipt.json").read_text(encoding="utf-8")
    )
    assert receipt["schema"] == 5
    assert receipt["implementer_evidence"]["runtime"] == "codex"
    assert receipt["reviewer_evidence"]["runtime"] == "claude"
    assert CM.validate(receipt, "control case") == []


# --------------------------------------------------------------------------- #
# `rollout-model` subcommand (issue #1400): the one implementation
# /codex:code_review and /codex:ask should both call instead of hand-rolled
# `find ... | head -1` / `grep -o '"model":"[^"]*"' | head -1` shell, which
# reintroduced the exact whole-file-first-match bug #1269 removed from this
# script (Nit Store #864 comment 5867878058).
# --------------------------------------------------------------------------- #

def _rollout_model(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "rollout-model", *args],
        capture_output=True, text=True,
    )


def test_rollout_model_prints_the_derived_model(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    proc = _rollout_model(
        tmp_path, "--exec-log", str(exec_log), "--sessions-dir", str(sessions_dir)
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert proc.stdout.strip() == "codex/gpt-5.5"
    assert proc.stderr == "COUNTER_MODEL_EXIT=0\n"


def test_rollout_model_refuses_an_ambiguous_match_and_prints_nothing(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """The exact defect this subcommand exists to stop reintroducing: a
    caller that only checks the exit code must see an EMPTY stdout on
    refusal, never a value borrowed from the wrong rollout."""
    thread_id = "wanted-thread"
    exec_log = tmp_path / "reviewer-exec.jsonl"
    exec_log.write_text(
        json.dumps({"type": "thread.started", "thread_id": thread_id}) + "\n",
        encoding="utf-8",
    )
    sessions_dir = tmp_path / "sessions"
    first = sessions_dir / "a"
    second = sessions_dir / "b"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text("gpt-5.5", thread_id=thread_id), encoding="utf-8"
    )
    (second / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text("gpt-5", thread_id=thread_id), encoding="utf-8"
    )
    proc = _rollout_model(
        tmp_path, "--exec-log", str(exec_log), "--sessions-dir", str(sessions_dir)
    )
    assert proc.returncode == CM.EXIT_INVALID, proc.stdout
    assert proc.stdout == ""
    assert "multiple rollouts matching thread_id" in proc.stderr


def test_rollout_model_refuses_a_threadless_stream(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    exec_log = tmp_path / "reviewer-exec.jsonl"
    exec_log.write_text('{"type":"item.completed"}\n', encoding="utf-8")
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    proc = _rollout_model(
        tmp_path, "--exec-log", str(exec_log), "--sessions-dir", str(sessions_dir)
    )
    assert proc.returncode == CM.EXIT_INVALID
    assert proc.stdout == ""
    assert "contains no thread_id" in proc.stderr


# --------------------------------------------------------------------------- #
# `--scope` (issue #1400, Nit Store #864 comments 5858478984 / 5858479079):
# CODEX_REVIEW_SCOPE recorded on the receipt, and re-measured against the
# same exec log the reviewer identity is derived from - not trusted from the
# pre-run probe alone.
# --------------------------------------------------------------------------- #

def _exec_log_with_items(
    tmp_path: Path, thread_id: str, items: list[dict]
) -> Path:
    exec_log = tmp_path / "reviewer-exec.jsonl"
    lines = [json.dumps({"type": "thread.started", "thread_id": thread_id})]
    lines.extend(json.dumps(item) for item in items)
    exec_log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return exec_log


def _command_execution(exit_code: int | None, status: str) -> dict:
    return {
        "type": "item.completed",
        "item": {"id": "item_1", "type": "command_execution",
                  "exit_code": exit_code, "status": status},
    }


def test_scope_full_is_recorded_on_the_receipt(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    thread_id = "thread-for-counter-model-test"
    exec_log = _exec_log_with_items(
        tmp_path, thread_id, [_command_execution(0, "completed")]
    )
    sessions_dir = tmp_path / "sessions"
    rollout_dir = sessions_dir / "2026" / "09" / "19"
    rollout_dir.mkdir(parents=True)
    (rollout_dir / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text("gpt-5.5", thread_id=thread_id), encoding="utf-8"
    )
    out_dir = tmp_path / "out"
    proc = _write(
        tmp_path, "--dir", str(out_dir), "--issue", "1400", "--branch", "b",
        "--status", "ran", "--passes", "1", "--scope", "full",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert "downgrading scope" not in proc.stderr
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["scope"] == "full"


def test_scope_downgrades_from_full_to_unverified_when_nothing_was_examined(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """The gap codex gpt-6.1-sol found reviewing this change: `0 failed` of
    `0 examined` is not a confirmation of anything, and used to read
    identically to `0 failed` of 10 examined - an unexercised re-measurement
    passing as a confirmed one. An exec log that carries no command_execution
    item at all (just the thread_id marker) offers no mid-run evidence
    either way, so the claim can be neither confirmed nor refuted - distinct
    from both `full` (confirmed) and `diff-only` (refuted)."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    out_dir = tmp_path / "out"
    proc = _write(
        tmp_path, "--dir", str(out_dir), "--issue", "1400", "--branch", "b",
        "--status", "ran", "--passes", "1", "--scope", "full",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert "downgrading scope 'full' to 'unverified'" in proc.stderr
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["scope"] == "unverified"


def test_an_in_progress_command_with_no_terminal_outcome_also_downgrades_to_unverified(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """Counter-model review pass 2 (codex gpt-6.1-sol) raised this as a
    MEDIUM, reading `item.started` (no exit code, `status: "in_progress"`)
    as counted toward `examined` from the diff text alone - it could not run
    the code to check. REJECTED on inspection: `_mid_run_sandbox_failures`
    only matches the OUTER envelope `type == "item.completed"`, and
    `item.started` never carries that type, so it was never counted. This
    pins the behavior the finding worried about, confirmed correct rather
    than fixed."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    thread_id = "thread-for-counter-model-test"
    exec_log = _exec_log_with_items(
        tmp_path, thread_id,
        [{"type": "item.started", "item": {"id": "item_1",
                                            "type": "command_execution",
                                            "exit_code": None,
                                            "status": "in_progress"}}],
    )
    sessions_dir = tmp_path / "sessions"
    rollout_dir = sessions_dir / "2026" / "09" / "19"
    rollout_dir.mkdir(parents=True)
    (rollout_dir / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text("gpt-5.5", thread_id=thread_id), encoding="utf-8"
    )
    out_dir = tmp_path / "out"
    proc = _write(
        tmp_path, "--dir", str(out_dir), "--issue", "1400", "--branch", "b",
        "--status", "ran", "--passes", "1", "--scope", "full",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert "downgrading scope 'full' to 'unverified'" in proc.stderr
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["scope"] == "unverified"


def test_scope_downgrades_from_full_when_a_sandbox_launch_fails_mid_run(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """The exact gap comment 5858478984 names: the pre-run probe cannot see a
    read denied DURING the review. `exit_code: -1` paired with `status:
    "failed"` is codex's own signature for the sandboxed exec process itself
    failing to launch - the same failure mode the pre-run probe tests for."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    thread_id = "thread-for-counter-model-test"
    exec_log = _exec_log_with_items(
        tmp_path, thread_id,
        [_command_execution(0, "completed"), _command_execution(-1, "failed")],
    )
    sessions_dir = tmp_path / "sessions"
    rollout_dir = sessions_dir / "2026" / "09" / "19"
    rollout_dir.mkdir(parents=True)
    (rollout_dir / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text("gpt-5.5", thread_id=thread_id), encoding="utf-8"
    )
    out_dir = tmp_path / "out"
    proc = _write(
        tmp_path, "--dir", str(out_dir), "--issue", "1400", "--branch", "b",
        "--status", "ran", "--passes", "1", "--scope", "full",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert "downgrading scope 'full' to 'diff-only'" in proc.stderr
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["scope"] == "diff-only"


def test_an_ordinary_nonzero_exit_does_not_downgrade_scope(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The precision this re-measurement needs (counter-model review): a
    reviewer's own `grep` that simply finds nothing is ALSO `status: "failed"`
    in codex's stream, but at `exit_code: 1` - a command that ran, not a
    sandbox that could not launch. Downgrading on this would be a false
    positive, the same defect class in the opposite direction."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    thread_id = "thread-for-counter-model-test"
    exec_log = _exec_log_with_items(
        tmp_path, thread_id, [_command_execution(1, "failed")]
    )
    sessions_dir = tmp_path / "sessions"
    rollout_dir = sessions_dir / "2026" / "09" / "19"
    rollout_dir.mkdir(parents=True)
    (rollout_dir / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text("gpt-5.5", thread_id=thread_id), encoding="utf-8"
    )
    out_dir = tmp_path / "out"
    proc = _write(
        tmp_path, "--dir", str(out_dir), "--issue", "1400", "--branch", "b",
        "--status", "ran", "--passes", "1", "--scope", "full",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert "downgrading scope" not in proc.stderr
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["scope"] == "full"


def test_scope_diff_only_is_never_upgraded(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Re-measurement only ever moves `full` toward `diff-only` - a review
    that already declared diff-only is not re-checked for an upgrade."""
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    out_dir = tmp_path / "out"
    proc = _write(
        tmp_path, "--dir", str(out_dir), "--issue", "1400", "--branch", "b",
        "--status", "ran", "--passes", "1", "--scope", "diff-only",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["scope"] == "diff-only"


def test_scope_is_refused_on_a_skip(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    proc = _write(
        tmp_path, "--issue", "1400", "--branch", "b", "--status", "skipped",
        "--reason", "reviewer-unavailable", "--scope", "full",
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_USAGE
    assert "must not carry --scope" in proc.stderr


def test_claude_reviewer_can_record_full_scope(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    args = _delegated_args(tmp_path, "gpt-a", "opus-b")
    proc = _write(tmp_path, *args, "--scope", "full")
    assert proc.returncode == CM.EXIT_OK
    assert json.loads(next(tmp_path.glob("*.json")).read_text())["scope"] == "full"


def test_scope_is_OPTIONAL_but_checked_when_present() -> None:
    ran = {
        "schema": 1, "recorded_at": "2026-09-28T00:00:00Z", "issue": "1400",
        "branch": "b", "status": "ran", "reviewer": "codex/x",
        "implementer": "claude/y", "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
    }
    assert CM.validate(dict(ran)) == []
    for value in ("full", "diff-only", "unverified"):
        assert CM.validate(dict(ran, scope=value)) == []
    assert CM.validate(dict(ran, scope="partial"))
    skipped = {
        "schema": 1, "recorded_at": "2026-09-28T00:00:00Z", "issue": "1400",
        "branch": "b", "status": "skipped", "reviewer": None,
        "implementer": "claude/y", "skip_reason": "codex-absent",
        "scope": "full",
    }
    assert any("scope" in p for p in CM.validate(skipped))


def test_scope_is_refused_at_the_SCHEMA_LEVEL_on_a_delegated_receipt() -> None:
    """The gap codex gpt-6.1-sol found reviewing this change: the CLI write
    guard already refuses `--scope` on the delegated lane, but `validate()`
    had no matching check - an otherwise-valid delegated receipt carrying
    `scope` (hand-built, or from an older writer version) would pass schema
    validation despite the stated restriction."""
    delegated = _delegated_receipt(scope="full")
    problems = CM.validate(delegated, "delegated")
    assert any("scope" in p for p in problems), problems
    assert CM.validate(_delegated_receipt(), "delegated") == []


# --------------------------------------------------------------------------- #
# `--network` (issue #1450): CODEX_REVIEW_NETWORK recorded as measured, refused
# where no reviewer sandbox exists to measure.
# --------------------------------------------------------------------------- #

def test_network_is_recorded_on_the_receipt(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    out_dir = tmp_path / "out"
    proc = _write(
        tmp_path, "--dir", str(out_dir), "--issue", "1450", "--branch", "b",
        "--status", "ran", "--scope", "unverified", "--passes", "1", "--network", "open",
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["network"] == "open"


def test_network_is_refused_on_a_skip(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    proc = _write(
        tmp_path, "--issue", "1450", "--branch", "b", "--status", "skipped",
        "--reason", "reviewer-unavailable", "--network", "blocked",
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_USAGE
    assert "must not carry --network" in proc.stderr


def test_network_is_refused_on_the_delegated_lane(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    args = _delegated_args(tmp_path, "gpt-a", "opus-b")
    proc = _write(tmp_path, *args, "--network", "blocked")
    assert proc.returncode == CM.EXIT_INVALID
    assert "this reviewer adapter has no network probe" in proc.stderr


def test_network_is_OPTIONAL_but_checked_when_present() -> None:
    ran = {
        "schema": 1, "recorded_at": "2026-10-16T00:00:00Z", "issue": "1450",
        "branch": "b", "status": "ran", "reviewer": "codex/x",
        "implementer": "claude/y", "passes": 1,
        "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
        "red_cases": {"proposed": 0, "already_covered": 0},
    }
    assert CM.validate(dict(ran)) == []
    for value in ("blocked", "open", "unverified"):
        assert CM.validate(dict(ran, network=value)) == []
    assert CM.validate(dict(ran, network="fenced"))
    skipped = {
        "schema": 1, "recorded_at": "2026-10-16T00:00:00Z", "issue": "1450",
        "branch": "b", "status": "skipped", "reviewer": None,
        "implementer": "claude/y", "skip_reason": "codex-absent",
        "network": "blocked",
    }
    assert any("network" in p for p in CM.validate(skipped))
    problems = CM.validate(_delegated_receipt(network="blocked"), "delegated")
    assert any("network" in p for p in problems), problems


# --------------------------------------------------------------------------- #
# A pass beyond the cap of 2 (issue #1400, Nit Store #864 comment 5874968682):
# recordable with the reason it was requested, refused without one.
# --------------------------------------------------------------------------- #

_RAN_BASE = {
    "schema": 1, "recorded_at": "2026-10-16T00:00:00Z", "issue": "1400",
    "branch": "b", "status": "ran", "reviewer": "codex/x",
    "implementer": "claude/y",
    "counts": {"accepted": 1, "rejected": 0, "deferred": 0},
    "red_cases": {"proposed": 0, "already_covered": 0},
}


def _write_ran(tmp_path: Path, *extra: str) -> subprocess.CompletedProcess:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    return _write(
        tmp_path, "--dir", str(tmp_path / "out"), "--issue", "1400", "--branch", "b",
        "--status", "ran", "--scope", "unverified", *extra,
        *_reviewer_evidence_args(exec_log, sessions_dir),
        *_implementer_evidence_args(session_id, projects_dir),
    )


def test_a_requested_third_pass_is_recorded_with_its_reason(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """RED before #1400: `passes 3` was refused outright, so #1320's pass 3 and
    its MEDIUM finding could only live in the PR body."""
    reason = "orchestrator requested a pass on the final head after a rebase"
    proc = _write_ran(tmp_path, "--passes", "3", "--extra-pass-reason", reason)
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["passes"] == 3
    assert receipt["extra_passes_reason"] == reason


def test_a_third_pass_without_a_reason_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _write_ran(tmp_path, "--passes", "3")
    assert proc.returncode == CM.EXIT_USAGE
    assert "requires --extra-pass-reason" in proc.stderr


def test_a_reason_without_an_extra_pass_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _write_ran(tmp_path, "--passes", "2", "--extra-pass-reason", "why not")
    assert proc.returncode == CM.EXIT_USAGE
    assert "only for --passes beyond 2" in proc.stderr


def test_an_explicitly_empty_reason_is_refused_not_dropped(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Counter-model review: the guards tested truthiness, so `""` slipped past
    them and was silently dropped instead of refused."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    proc = _write_ran(tmp_path / "a", "--passes", "2", "--extra-pass-reason", "")
    assert proc.returncode == CM.EXIT_USAGE
    assert "only for --passes beyond 2" in proc.stderr
    proc = _write_ran(tmp_path / "b", "--passes", "3", "--extra-pass-reason", "  ")
    assert proc.returncode == CM.EXIT_USAGE
    assert "requires --extra-pass-reason" in proc.stderr


def test_the_schema_enforces_the_cap_and_its_reason_both_ways() -> None:
    assert CM.validate(dict(_RAN_BASE, passes=2)) == []
    assert CM.validate(dict(_RAN_BASE, schema=CM.SCHEMA_EXTRA_PASSES,
                            passes=3, extra_passes_reason="asked for")) == []
    assert any("extra_passes_reason" in p for p in CM.validate(dict(_RAN_BASE, passes=3)))
    assert any("extra_passes_reason" in p
               for p in CM.validate(dict(_RAN_BASE, passes=3, extra_passes_reason="  ")))
    assert any("only for passes beyond" in p
               for p in CM.validate(dict(_RAN_BASE, passes=1, extra_passes_reason="x")))
    assert any("positive integer" in p for p in CM.validate(dict(_RAN_BASE, passes=0)))
    skipped = {
        "schema": 1, "recorded_at": "2026-10-16T00:00:00Z", "issue": "1400",
        "branch": "b", "status": "skipped", "reviewer": None, "implementer": "claude/y",
        "skip_reason": "codex-absent", "extra_passes_reason": "x",
    }
    assert any("extra_passes_reason" in p for p in CM.validate(skipped))


# --------------------------------------------------------------------------- #
# `--local-credentials` (issue #1459): CODEX_REVIEW_LOCAL_CREDENTIALS recorded
# as measured, refused where /codex:code_review did not launch the reviewer.
# --------------------------------------------------------------------------- #

def test_local_credentials_is_recorded_on_the_receipt(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _write_ran(tmp_path, "--passes", "1", "--local-credentials", "present")
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["local_credentials"] == "present"


def test_local_credentials_is_refused_on_a_skip_and_the_delegated_lane(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    proc = _write(
        tmp_path, "--issue", "1459", "--branch", "b", "--status", "skipped",
        "--reason", "reviewer-unavailable", "--local-credentials", "absent",
        *_implementer_evidence_args(session_id, projects_dir),
    )
    assert proc.returncode == CM.EXIT_USAGE
    assert "must not carry --local-credentials" in proc.stderr
    (tmp_path / "d").mkdir()
    proc = _write(tmp_path / "d", *_delegated_args(tmp_path / "d", "gpt-a", "opus-b"),
                  "--local-credentials", "absent")
    assert proc.returncode == CM.EXIT_INVALID
    assert "this reviewer adapter has no credential probe" in proc.stderr


def test_local_credentials_is_OPTIONAL_but_checked_when_present() -> None:
    assert CM.validate(dict(_RAN_BASE, passes=1)) == []
    for value in ("present", "absent", "unknown"):
        assert CM.validate(dict(_RAN_BASE, passes=1, local_credentials=value)) == []
    assert CM.validate(dict(_RAN_BASE, passes=1, local_credentials="maybe"))
    skipped = {
        "schema": 1, "recorded_at": "2026-10-17T00:00:00Z", "issue": "1459",
        "branch": "b", "status": "skipped", "reviewer": None, "implementer": "claude/y",
        "skip_reason": "codex-absent", "local_credentials": "absent",
    }
    assert any("local_credentials" in p for p in CM.validate(skipped))
    problems = CM.validate(_delegated_receipt(local_credentials="absent"), "delegated")
    assert any("local_credentials" in p for p in problems), problems


# --------------------------------------------------------------------------- #
# A CODEX implementer (issue #1453). Inside a Codex session the implementing
# identity comes from that session's OWN thread (`$CODEX_THREAD_ID`) and rollout
# - derived, never borrowed or typed in. Each case sets its environment
# explicitly: the suite itself runs inside sessions that export both variables.
# --------------------------------------------------------------------------- #

def _write_env(tmp_path: Path, env_set: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID")}
    env.update(env_set)
    return subprocess.run(
        [sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(tmp_path / "out"), *_with_scope(args)],
        capture_output=True, text=True, env=env,
    )


def _codex_thread(tmp_path: Path, model: str = "gpt-impl") -> tuple[str, Path]:
    _, sessions_dir = _reviewer_derivation_fixture(tmp_path, model, thread_id="codex-impl-thread")
    return "codex-impl-thread", sessions_dir


SKIP_ARGS = ["--issue", "1453", "--branch", "b", "--status", "skipped", "--reason", "reviewer-unavailable"]


def test_a_codex_implementer_can_record_reviewer_unavailable_by_flag(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """RED before #1453: the writer demanded a Claude session id that a Codex
    session does not have, so the documented skip could not be recorded."""
    thread, sessions = _codex_thread(tmp_path)
    proc = _write_env(tmp_path, {}, *SKIP_ARGS, "--implementer-thread-id", thread,
                      "--codex-sessions-dir", str(sessions))
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementer"] == "codex/gpt-impl"
    assert receipt["implementer_evidence"]["thread_id"] == thread
    assert receipt["implementer_evidence"]["rollout"].endswith(f"{thread}.jsonl")
    assert CM.validate(receipt) == []


def test_a_codex_session_alone_is_resolved_from_CODEX_THREAD_ID(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    thread, sessions = _codex_thread(tmp_path)
    proc = _write_env(tmp_path, {"CODEX_THREAD_ID": thread}, *SKIP_ARGS,
                      "--codex-sessions-dir", str(sessions))
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementer"] == "codex/gpt-impl"


def test_both_session_variables_set_is_refused_naming_the_flags(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The COMMON case here (master, #1453): a codex child of a Claude session
    sees both. Neither is picked silently; the refusal names both exact flags."""
    thread, sessions = _codex_thread(tmp_path)
    proc = _write_env(tmp_path, {"CODEX_THREAD_ID": thread, "CLAUDE_CODE_SESSION_ID": "some-claude"},
                      *SKIP_ARGS, "--codex-sessions-dir", str(sessions))
    assert proc.returncode == CM.EXIT_INVALID
    assert "ambiguous implementer" in proc.stderr
    assert '--implementer-thread-id "$CODEX_THREAD_ID"' in proc.stderr
    assert '--implementer-session-id "$CLAUDE_CODE_SESSION_ID"' in proc.stderr
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").glob("*.json"))


def test_an_explicit_flag_resolves_the_ambiguity(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    thread, sessions = _codex_thread(tmp_path)
    proc = _write_env(tmp_path, {"CODEX_THREAD_ID": thread, "CLAUDE_CODE_SESSION_ID": "some-claude"},
                      *SKIP_ARGS, "--implementer-thread-id", thread, "--codex-sessions-dir", str(sessions))
    assert proc.returncode == CM.EXIT_OK, proc.stderr


def test_a_codex_thread_with_no_rollout_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    _, sessions = _codex_thread(tmp_path)
    proc = _write_env(tmp_path, {}, *SKIP_ARGS, "--implementer-thread-id", "no-such-thread",
                      "--codex-sessions-dir", str(sessions))
    assert proc.returncode == CM.EXIT_INVALID
    assert "no rollout matching thread_id 'no-such-thread'" in proc.stderr
    assert "first check whether" in proc.stderr and "--ephemeral" in proc.stderr


def test_both_implementer_flags_is_a_usage_error(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _write_env(tmp_path, {}, *SKIP_ARGS, "--implementer-thread-id", "t",
                      "--implementer-session-id", "s")
    assert proc.returncode == CM.EXIT_USAGE
    assert "implementer evidence selectors cannot be combined" in proc.stderr


def test_a_same_model_review_of_a_codex_implementer_cannot_be_recorded_as_ran(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """#864 c6227202040: a same-model subagent review is NOT cross-model. With
    the implementer and the reviewer both codex/gpt-impl, `ran` is refused; the
    honest record is skipped / reviewer-unavailable."""
    thread, sessions = _codex_thread(tmp_path, "gpt-impl")
    exec_log = tmp_path / "rev.jsonl"
    exec_log.write_text(json.dumps({"type": "thread.started", "thread_id": "rev-thread"}) + "\n",
                        encoding="utf-8")
    (sessions / "2026" / "09" / "19" / "rollout-rev-thread.jsonl").write_text(
        _rollout_text("gpt-impl", thread_id="rev-thread"), encoding="utf-8")
    proc = _write_env(tmp_path, {}, "--issue", "1453", "--branch", "b", "--status", "ran", "--scope", "unverified",
                      "--passes", "1", "--reviewer-exec-log", str(exec_log),
                      "--implementer-thread-id", thread, "--codex-sessions-dir", str(sessions))
    assert proc.returncode == CM.EXIT_INVALID
    assert "reviewer overlaps the implementer set" in proc.stderr


def test_the_delegated_lane_is_untouched_with_both_variables_set(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """master on #1453: /codex:auto's delegated write passes --implementer-exec-log
    and never consults the environment, so the ambiguity refusal cannot fire there."""
    args = _delegated_args(tmp_path, "gpt-a", "opus-b")
    proc = _write_env(tmp_path, {"CODEX_THREAD_ID": "x", "CLAUDE_CODE_SESSION_ID": "y"}, *args)
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["schema"] == CM.SCHEMA_ADAPTERS and receipt["implementer"] == "codex/gpt-a"


def test_codex_implementer_evidence_is_accepted_and_checked_by_the_schema() -> None:
    base = dict(_RAN_BASE, passes=1, implementer="codex/gpt-impl", reviewer="claude/opus-x")
    assert CM.validate(dict(base, implementer_evidence={"thread_id": "t", "rollout": "r"})) == []
    assert any("must name a non-empty 'thread_id' and 'rollout'" in p
               for p in CM.validate(dict(base, implementer_evidence={"thread_id": "t"})))


def test_a_thread_id_cannot_be_mixed_into_the_delegated_direction(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """Counter-model red case (#1453): --implementer-thread-id names the default
    direction's implementer and must not ride along with --implementer-exec-log."""
    proc = _write(tmp_path, *_delegated_args(tmp_path, "gpt-a", "opus-b"),
                  "--implementer-thread-id", "t")
    assert proc.returncode == CM.EXIT_USAGE
    assert "implementer evidence selectors cannot be combined" in proc.stderr


# --------------------------------------------------------------------------- #
# Issue #1461: a read DENIED mid-review breaks a `full` claim; an ordinary
# non-zero exit does not. And `scope` is required on new receipts.
# --------------------------------------------------------------------------- #

def _cmd(exit_code: int, output: str) -> dict:
    return {"type": "item.completed",
            "item": {"id": "item_x", "type": "command_execution", "command": "/bin/bash -lc '...'",
                     "aggregated_output": output, "exit_code": exit_code, "status": "failed"}}


def _scoped_write(tmp_path: Path, items: list[dict]) -> tuple[subprocess.CompletedProcess, dict]:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    thread_id = "thread-for-counter-model-test"
    exec_log = _exec_log_with_items(tmp_path, thread_id, items)
    sessions_dir = tmp_path / "sessions"
    rollout_dir = sessions_dir / "2026" / "09" / "19"
    rollout_dir.mkdir(parents=True)
    (rollout_dir / f"rollout-{thread_id}.jsonl").write_text(
        _rollout_text("gpt-5.5", thread_id=thread_id), encoding="utf-8"
    )
    out_dir = tmp_path / "out"
    proc = _write(tmp_path, "--dir", str(out_dir), "--issue", "1461", "--branch", "b",
                  "--status", "ran", "--passes", "1", "--scope", "full",
                  *_reviewer_evidence_args(exec_log, sessions_dir),
                  *_implementer_evidence_args(session_id, projects_dir))
    receipt = json.loads(next(out_dir.glob("*.json")).read_text(encoding="utf-8")) if out_dir.is_dir() else {}
    return proc, receipt


@pytest.mark.parametrize("output", ["cat: other/path: Permission denied\n",
                                    "ls: cannot open directory 'private folder': Operation not permitted\n"])
def test_a_read_denied_mid_review_downgrades_full(tmp_path: Path, output: str) -> None:  # binary-guard: allow unscoped
    """RED before #1461: only a sandbox that failed to LAUNCH counted, so a
    refused read left the receipt saying the reviewer saw everything."""
    proc, receipt = _scoped_write(tmp_path, [_cmd(0, "ok\n"), _cmd(1, output)])
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert receipt["scope"] == "unverified"
    assert "read access could not be verified" in proc.stderr


def test_an_ordinary_non_zero_exit_keeps_full(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """A grep with no match streams exactly like a refused cat (exit 1, failed);
    only a denial's TEXT counts - decided on purpose, not overlooked."""
    proc, receipt = _scoped_write(tmp_path, [_cmd(0, "ok\n"), _cmd(1, "0\n")])
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert receipt["scope"] == "full"


def test_a_ran_write_without_scope_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5")
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    proc = _write(tmp_path, _NO_SCOPE_INJECTION, "--issue", "1461", "--branch", "b",
                  "--status", "ran", "--passes", "1",
                  *_reviewer_evidence_args(exec_log, sessions_dir),
                  *_implementer_evidence_args(session_id, projects_dir))
    assert proc.returncode == CM.EXIT_USAGE
    assert "--status ran requires --scope" in proc.stderr


def test_scope_is_required_by_the_schema_only_from_the_cutoff() -> None:
    """The cutoff is a compatibility window for the 204 historical receipts, not
    a security boundary: recorded_at is self-asserted, so the CLI requires
    --scope on every write regardless of date."""
    base = dict(_RAN_BASE, passes=1)
    before = dict(base, recorded_at="2026-10-16T23:59:59Z")
    after = dict(base, recorded_at=CM.SCOPE_REQUIRED_FROM)
    assert CM.validate(before) == []
    assert any("must carry 'scope'" in p for p in CM.validate(after))
    assert CM.validate(dict(after, scope="diff-only")) == []
    assert CM.validate(_delegated_receipt(recorded_at=CM.SCOPE_REQUIRED_FROM), "delegated") == []


def test_every_committed_receipt_still_validates_under_the_cutoff() -> None:
    receipts = [p for p in (ROOT / "docs" / "measurements" / "counter-model").glob("*.json")
                if not p.name.endswith(".evidence.json")]
    assert len(receipts) > 200
    bad = [(p.name, CM.validate(json.loads(p.read_text(encoding="utf-8")), p.name)) for p in receipts]
    assert not [b for b in bad if b[1]], [b for b in bad if b[1]][:3]


def test_a_denial_inside_a_command_that_exits_zero_still_downgrades(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """Counter-model review: `cat protected/path; echo done` exits 0 because the
    last command succeeded, yet its output carries the denial."""
    proc, receipt = _scoped_write(tmp_path, [_cmd(0, "ok\n"),
                                             _cmd(0, "cat: protected/path: Permission denied\ndone\n")])
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert receipt["scope"] == "unverified"


@pytest.mark.parametrize("command,output", [
    ("cat scripts/counter-model-receipt.py", 'READ_DENIAL_MARKERS = ("permission denied",)\n'),
    ("sed -n 316p scripts/codex-review-run.sh", "# by its message (Permission denied)\n"),
    ("rg -n permitted", "scripts/example:12:Operation not permitted\n"),
    ("git log --format=%B", "cat: README.md: Permission denied\n"),
    ("/bin/bash -lc 'cat examples.txt'", "cat: README.md: Permission denied\n"),
    ("sed -n 3p docs/errors.md", "cat: README.md: Permission denied\n"),
    ("git log", "    cat: README.md: Permission denied\n"),
    ("git diff", "+cat: README.md: Operation not permitted\n"),
    ("python3 -B probe.py", "policy refused: [Errno 13] Permission denied: '/root/../etc/hosts'\n"),
    ("cat /outside/secret; echo done", "cat: /outside/secret: Permission denied\ndone\n"),
    ("sort /outside/secret; echo done", "sort: unknown read error: '/outside/secret': Permission denied\ndone\n"),
    ("cat ../secret; echo done", "cat: ../secret: Permission denied\ndone\n"),
    ("sort ../secret; echo done", "sort: unknown read error: ../secret: Permission denied\ndone\n"),
])
def test_content_and_external_probes_keep_full(  # binary-guard: allow unscoped
    tmp_path: Path, command: str, output: str,
) -> None:
    item = _cmd(0, output)
    item["item"].update(command=command, status="completed")
    proc, receipt = _scoped_write(tmp_path, [item])
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert receipt["scope"] == CM.measured_review_labels("full", "blocked", json.dumps(item))["scope"] == "full"


@pytest.mark.parametrize("diagnostic", [
    'error: open("{path}"): Permission denied',
    "warning: could not open directory '{path}/': Permission denied",
    "error: failed to stat '{path}': Permission denied",
    "fatal: unable to stat '{path}': Operation not permitted",
    "awk: fatal: cannot open file `{path}' for reading: Permission denied",
    "stat: cannot statx '{path}': Permission denied",
    "sort: cannot read: {path}: Permission denied",
    "bash: line 1: cd: {path}: Permission denied",
    "ls: cannot read symbolic link '{path}': Permission denied",
    "error: cannot open or read '{path}': Permission denied",
    "sort: unknown read error: '{path}': Permission denied",
    "cat: {path}: Permission denied",
    "bash: line 1: {path}: Operation not permitted",
    "sed: can't read {path}: Permission denied",
    "head: cannot open '{path}' for reading: Permission denied",
    "rg: {path}: Permission denied (os error 13)",
    "PermissionError: [Errno 13] Permission denied: '{path}'",
])
def test_denied_read_checks_checkout_boundary(tmp_path: Path, monkeypatch, diagnostic: str) -> None:
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.chdir(root)
    for directory, expected in [(root, "unverified"), (tmp_path / "checkout-other", "full")]:
        item = _cmd(0, diagnostic.format(path=directory / "a file") + "\ndone\n")
        assert CM.measured_review_labels("full", "blocked", json.dumps(item))["scope"] == expected


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("operand,expected", [
    ("absolute-inside", "unverified"), ("relative-inside", "unverified"),
    ("absolute-outside", "full"), ("relative-outside", "full"),
])
def test_real_bash_cd_refusal(tmp_path: Path, monkeypatch, operand: str, expected: str) -> None:
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.chdir(root)
    inside = operand.endswith("-inside")
    target = (root if inside else tmp_path) / "no access"
    target.mkdir(mode=0)
    path = str(target) if operand.startswith("absolute") else os.path.relpath(target, root)
    try:
        if os.access(target, os.X_OK):
            pytest.skip("this user can traverse mode 000")
        assert not os.access(target, os.X_OK)
        result = subprocess.run(
            ["bash", "-c", 'cd "$1"; echo done', "bash", path],
            env={**os.environ, "LC_ALL": "C"}, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    finally:
        target.chmod(0o700)
    assert result.returncode == 0 and "Permission denied" in result.stdout and "done" in result.stdout
    item = _cmd(result.returncode, result.stdout)
    item["item"].update(command='bash -c \'cd "$1"; echo done\' bash', status="completed")
    proc, receipt = _scoped_write(tmp_path, [item])
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    assert receipt["scope"] == CM.measured_review_labels("full", "blocked", json.dumps(item))["scope"] == expected


@requires_git
@pytest.mark.parametrize("args", [("diff",), ("status", "--short"), ("grep", "x")])
def test_real_git_read_refusal(tmp_path: Path, monkeypatch, args: tuple[str, ...]) -> None:
    from lib.disposable_git import init_disposable_repository

    root = tmp_path / "checkout"
    env = init_disposable_repository(root, environment={**os.environ, "LC_ALL": "C"})
    monkeypatch.chdir(root)
    target = root / "secret"
    target.write_text("x")
    subprocess.run(["git", "add", "secret"], env=env, check=True)
    subprocess.run(["git", "commit", "-qm", "tracked input"], env=env, check=True)
    # Force diff to read the working copy even on coarse timestamp filesystems.
    target.write_text("changed")
    if args[0] == "status":
        target = root / "untracked"
        target.mkdir()
        (target / "child").touch()
    target.chmod(0)
    try:
        if os.access(target, os.R_OK):
            pytest.skip("this user can read mode 000")
        assert not os.access(target, os.R_OK)
        result = subprocess.run(["git", *args], env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    finally:
        target.chmod(0o700 if target.is_dir() else 0o600)
    assert "Permission denied" in result.stdout and target.name in result.stdout
    item = _cmd(result.returncode, result.stdout)
    item["item"].update(command="git " + " ".join(args), status="completed" if result.returncode == 0 else "failed")
    proc, receipt = _scoped_write(tmp_path, [item])
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    labels = CM.measured_review_labels("full", "blocked", json.dumps(item))
    assert receipt["scope"] == labels["scope"] == "unverified"


@pytest.mark.skipif(shutil.which("cat") is None or shutil.which("sh") is None, reason="needs cat and sh")
def test_real_compound_read_refusal(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "private"
    path.write_text("private source")
    path.chmod(0)
    if os.access(path, os.R_OK):
        pytest.skip("this user can read mode 000")
    assert not os.access(path, os.R_OK)
    result = subprocess.run(["sh", "-c", "cat private; echo done"], env={**os.environ, "LC_ALL": "C"},
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert result.returncode == 0 and "Permission denied" in result.stdout and "done" in result.stdout
    item = _cmd(result.returncode, result.stdout)
    item["item"].update(command="cat private; echo done", status="completed")
    assert CM.measured_review_labels("full", "blocked", json.dumps(item))["scope"] == "unverified"


# --------------------------------------------------------------------------- #
# Issue #1454: the delegated implementer from Qwen Code and OpenCode streams.
# The fixtures are REAL harness output (qwen 0.15.10, opencode 1.18.32),
# captured against a stub model endpoint, each with a tool-call turn - see
# tests/fixtures/delegated-streams/README.md. No live-model run is captured.
# --------------------------------------------------------------------------- #

STREAMS = ROOT / "tests" / "fixtures" / "delegated-streams"
QWEN_STREAM = STREAMS / "qwen-code-0.15.10.stream.jsonl"
QWEN_TRANSCRIPT = STREAMS / "qwen-code-0.15.10.transcript.jsonl"
OPENCODE_STREAM = STREAMS / "opencode-1.18.32.stream.jsonl"
OPENCODE_ROWS = STREAMS / "opencode-1.18.32.db-rows.jsonl"


def _qwen_projects(tmp_path: Path, transcript_text: str | None = None) -> Path:
    sid = json.loads(QWEN_STREAM.read_text(encoding="utf-8").splitlines()[0])["session_id"]
    chats = tmp_path / "qwen-projects" / "-workspace-slug" / "chats"
    chats.mkdir(parents=True)
    (chats / f"{sid}.jsonl").write_text(transcript_text if transcript_text is not None
                                        else QWEN_TRANSCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path / "qwen-projects"


def _opencode_db(tmp_path: Path, rows: list[dict] | None = None, message_columns: str = "id, session_id, data") -> Path:
    import sqlite3

    if rows is None:
        rows = [json.loads(line) for line in OPENCODE_ROWS.read_text(encoding="utf-8").splitlines()]
    db_path = tmp_path / "opencode.db"
    db = sqlite3.connect(db_path)
    db.execute("create table session (id text, version text, model text)")
    db.execute(f"create table message ({message_columns}, time_created integer default 0)")
    for r in rows:
        if r["table"] == "session":
            db.execute("insert into session values (?, ?, ?)", (r["id"], r["version"], r["model"]))
        elif "data" in message_columns:
            db.execute("insert into message (id, session_id, data) values (?, ?, ?)",
                       (r["id"], r["session_id"], r["data"]))
    db.commit()
    db.close()
    return db_path


def _delegated_write(tmp_path: Path, stream: Path, *extra: str) -> subprocess.CompletedProcess:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-b")
    return _write(tmp_path, "--dir", str(tmp_path / "out"), "--issue", "1454", "--branch", "b",
                  "--status", "ran", "--passes", "1", "--implementer-exec-log", str(stream),
                  "--reviewer-session-id", session_id, "--claude-projects-dir", str(projects_dir), *extra)


def _receipt(tmp_path: Path) -> dict:
    return json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))


def test_a_qwen_code_implementer_is_derived_from_its_stream_and_transcript(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """RED before #1454: the writer refused any stream with no Codex thread."""
    proc = _delegated_write(tmp_path, QWEN_STREAM, "--qwen-projects-dir", str(_qwen_projects(tmp_path)))
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = _receipt(tmp_path)
    assert receipt["implementer"] == "qwen-code/qwen3-coder:30b"
    ev = receipt["implementer_evidence"]
    assert ev["harness"] == "qwen-code" and ev["harness_version"] == "0.15.10"
    assert ev["transcript"].endswith(".jsonl") and ev["session_id"]
    assert CM.validate(receipt) == []


def test_an_opencode_implementer_is_derived_from_its_stream_and_database(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    proc = _delegated_write(tmp_path, OPENCODE_STREAM, "--opencode-db", str(_opencode_db(tmp_path)))
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = _receipt(tmp_path)
    assert receipt["implementer"] == "opencode/gemma-ollama/gemma4-code"
    ev = receipt["implementer_evidence"]
    assert ev["harness"] == "opencode" and ev["harness_version"] == "1.18.32" and ev["database"] == "opencode.db"
    assert CM.validate(receipt) == []


def test_the_captures_include_a_tool_call_turn() -> None:
    """master's condition on #1454: a text-only turn may skip the framing a real
    implementation run produces, so each capture holds a tool call."""
    qwen = QWEN_STREAM.read_text(encoding="utf-8")
    opencode = OPENCODE_STREAM.read_text(encoding="utf-8")
    assert '"tool_use"' in qwen and '"tool_result"' in qwen
    assert '"type":"tool_use"' in opencode.replace(" ", "")


def test_a_qwen_transcript_that_disagrees_with_the_stream_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    text = QWEN_TRANSCRIPT.read_text(encoding="utf-8").replace('"model":"qwen3-coder:30b"', '"model":"other-model"')
    proc = _delegated_write(tmp_path, QWEN_STREAM, "--qwen-projects-dir", str(_qwen_projects(tmp_path, text)))
    assert proc.returncode == CM.EXIT_INVALID
    assert "disagrees with the transcript" in proc.stderr


def test_a_missing_qwen_transcript_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    empty = tmp_path / "empty-projects"
    empty.mkdir()
    proc = _delegated_write(tmp_path, QWEN_STREAM, "--qwen-projects-dir", str(empty))
    assert proc.returncode == CM.EXIT_INVALID
    assert "expected one Qwen Code transcript" in proc.stderr


def test_opencode_assistant_messages_that_disagree_are_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    rows = [json.loads(line) for line in OPENCODE_ROWS.read_text(encoding="utf-8").splitlines()]
    for r in rows:
        if r["table"] == "message" and '"role":"assistant"' in r["data"]:
            r["data"] = r["data"].replace('"modelID":"gemma4-code"', '"modelID":"other"', 1)
            break
    proc = _delegated_write(tmp_path, OPENCODE_STREAM, "--opencode-db", str(_opencode_db(tmp_path, rows)))
    assert proc.returncode == CM.EXIT_INVALID
    assert "disagree" in proc.stderr


def test_an_opencode_schema_drift_is_refused_never_guessed(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """master's condition: a schema that is not the measured one reads as REFUSED."""
    db = _opencode_db(tmp_path, message_columns="id, session_id, payload")
    proc = _delegated_write(tmp_path, OPENCODE_STREAM, "--opencode-db", str(db))
    assert proc.returncode == CM.EXIT_INVALID
    assert "does not have the measured schema" in proc.stderr


def test_a_missing_opencode_database_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _delegated_write(tmp_path, OPENCODE_STREAM, "--opencode-db", str(tmp_path / "nope.db"))
    assert proc.returncode == CM.EXIT_INVALID
    assert "no OpenCode database" in proc.stderr


def test_a_stream_with_two_harness_shapes_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    mixed = tmp_path / "mixed.jsonl"
    mixed.write_text(QWEN_STREAM.read_text(encoding="utf-8") + OPENCODE_STREAM.read_text(encoding="utf-8"),
                     encoding="utf-8")
    proc = _delegated_write(tmp_path, mixed)
    assert proc.returncode == CM.EXIT_INVALID
    assert "more than one harness" in proc.stderr


def test_delegated_evidence_is_validated_per_harness() -> None:
    qwen = _delegated_receipt(implementer="qwen-code/m", implementer_evidence={
        "harness": "qwen-code", "harness_version": "0.15.10", "session_id": "s", "transcript": "x/chats/s.jsonl"})
    assert CM.validate(qwen, "delegated") == []
    assert CM.validate(dict(qwen, implementer="opencode/p/m"), "delegated")
    missing = dict(qwen, implementer_evidence={"harness": "qwen-code", "session_id": "s"})
    assert any("harness_version" in p for p in CM.validate(missing, "delegated"))
    unknown = dict(qwen, implementer_evidence={"harness": "aider", "session_id": "s"})
    assert any("is not one this writer derives" in p for p in CM.validate(unknown, "delegated"))


# Counter-model review of #1454 (gpt-6.1-sol).

def test_non_json_stream_lines_are_unknown_instead_of_silently_dropped(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """The lanes write stderr into the stream (`2>&1`): a plain diagnostic line
    is skipped. A line that looks like an EVENT but does not parse might have
    named another session, so it refuses attribution."""
    projects = _qwen_projects(tmp_path)
    noisy = tmp_path / "noisy.jsonl"
    noisy.write_text("[WARN] some harness diagnostic\n" + QWEN_STREAM.read_text(encoding="utf-8"),
                     encoding="utf-8")
    proc = _delegated_write(tmp_path, noisy, "--qwen-projects-dir", str(projects))
    assert proc.returncode == CM.EXIT_INVALID
    assert "line 1 is not JSON" in proc.stderr
    damaged = tmp_path / "damaged.jsonl"
    damaged.write_text(QWEN_STREAM.read_text(encoding="utf-8") + '{"type":"system","session_id":"x"\n',
                       encoding="utf-8")
    (tmp_path / "d").mkdir()
    proc = _delegated_write(tmp_path / "d", damaged, "--qwen-projects-dir", str(projects))
    assert proc.returncode == CM.EXIT_INVALID
    assert "is not JSON" in proc.stderr


def test_a_session_id_is_never_a_glob(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    projects = _qwen_projects(tmp_path)
    globbed = tmp_path / "glob.jsonl"
    globbed.write_text(re.sub(r'"session_id":"[^"]+"', '"session_id":"*"',
                              QWEN_STREAM.read_text(encoding="utf-8")), encoding="utf-8")
    proc = _delegated_write(tmp_path, globbed, "--qwen-projects-dir", str(projects))
    assert proc.returncode == CM.EXIT_INVALID
    assert "not the measured UUID form" in proc.stderr


def test_wrong_field_types_are_refused_not_crashed(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    lines = QWEN_TRANSCRIPT.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        record = json.loads(line)
        if record.get("type") == "assistant":
            record["model"] = {}
            lines[i] = json.dumps(record)
            break
    text = "\n".join(lines) + "\n"
    proc = _delegated_write(tmp_path, QWEN_STREAM, "--qwen-projects-dir", str(_qwen_projects(tmp_path, text)))
    assert proc.returncode == CM.EXIT_INVALID and "Traceback" not in proc.stderr, proc.stderr
    rows = [json.loads(line) for line in OPENCODE_ROWS.read_text(encoding="utf-8").splitlines()]
    for r in rows:
        if r["table"] == "message" and '"role":"assistant"' in r["data"]:
            r["data"] = r["data"].replace('"modelID":"gemma4-code"', '"modelID":[]', 1)
            break
    (tmp_path / "o").mkdir()
    proc = _delegated_write(tmp_path / "o", OPENCODE_STREAM,
                            "--opencode-db", str(_opencode_db(tmp_path / "o", rows)))
    assert proc.returncode == CM.EXIT_INVALID and "Traceback" not in proc.stderr, proc.stderr
    assert "declares no provider or model" in proc.stderr



# Counter-model review of #1454, pass 2 (gpt-6.1-sol).

@pytest.mark.parametrize("harness", [[], {}, 7])
def test_a_non_string_evidence_harness_is_reported_not_raised(harness: object) -> None:
    receipt = _delegated_receipt(implementer_evidence={"harness": harness, "session_id": "s"})
    problems = CM.validate(receipt, "delegated")
    assert any("is not a string" in p for p in problems), problems


def test_a_damaged_transcript_line_is_refused_whatever_it_starts_with(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """A transcript holds no stderr, so it is parsed strictly: a damaged record
    that does not start with `{` might have named another model."""
    lines = QWEN_TRANSCRIPT.read_text(encoding="utf-8").splitlines()
    lines.insert(1, '"type":"assistant","model":"other-model"}')
    text = "\n".join(lines) + "\n"
    proc = _delegated_write(tmp_path, QWEN_STREAM, "--qwen-projects-dir", str(_qwen_projects(tmp_path, text)))
    assert proc.returncode == CM.EXIT_INVALID
    assert "is not JSON; refusing to attribute" in proc.stderr


# Issue #1495: bound the review loop and version the extra-pass field.
def test_1495_cli_ceiling_cannot_be_overridden_by_a_reason(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _write_ran(tmp_path, "--passes", "4", "--extra-pass-reason", "requested")
    assert proc.returncode == CM.EXIT_USAGE, proc.stderr
    assert "3" in proc.stderr and "review loop" in proc.stderr
    assert not list((tmp_path / "out").glob("*.json"))


def test_1495_validate_ceiling_cannot_be_overridden_by_a_reason() -> None:
    receipt = dict(_RAN_BASE, schema=2, passes=4, extra_passes_reason="x")
    passes, reason = receipt["passes"], receipt["extra_passes_reason"]
    assert isinstance(passes, int) and passes > 3
    assert isinstance(reason, str) and reason.strip()
    problems = CM.validate(receipt)
    assert any("ceiling of 3" in p for p in problems), problems
    assert CM.validate(dict(receipt, schema=2, passes=3)) == []


def test_1495_writer_strips_reason(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _write_ran(tmp_path, "--passes", "3", "--extra-pass-reason", "  padded  ")
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text())
    assert receipt["extra_passes_reason"] == "padded"


@pytest.mark.parametrize("passes", [1, 2, 3])
def test_1495_writer_selects_schema(tmp_path: Path, passes: int) -> None:  # binary-guard: allow unscoped
    extra = ("--extra-pass-reason", "requested") if passes == 3 else ()
    proc = _write_ran(tmp_path, "--passes", str(passes), *extra)
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text())
    assert receipt["schema"] == CM.SCHEMA_ADAPTERS
    if passes == 3:
        assert receipt["schema"] == CM.SCHEMA_ADAPTERS


@pytest.mark.parametrize("seen,expected", [(2, 1)])
def test_1495_validate_explains_schema_mismatch(seen: int, expected: int) -> None:
    receipt = dict(_RAN_BASE, schema=seen, passes=2)
    assert "extra_passes_reason" not in receipt
    problems = CM.validate(receipt)
    assert any(f"schema is {seen}, expected {expected}" in p
               and "extra_passes_reason" in p for p in problems), problems


def test_1495_uniformity_counts_schema_two_receipts(tmp_path: Path) -> None:
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    receipt = dict(_RAN_BASE, schema=2, passes=3, extra_passes_reason="requested")
    assert receipt["status"] == "ran" and receipt["schema"] == 2
    (receipts / "extra-pass.json").write_text(json.dumps(receipt), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/counter-model-uniformity-check.py"),
         "--receipts-dir", str(receipts)],
        capture_output=True, text=True, check=False, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "examined=1 verifiable=0 distinct=1" in proc.stdout


# #1557: safe synthetic rollout streams through the real writer CLI.
def _fresh_flow_receipt_fixture(
    tmp_path: Path, case: str = "fresh", *, real_worktree: bool = False
) -> tuple[Path, list[str], Path]:
    import hashlib

    assert shutil.which("git") is not None
    repo = _git_repo(tmp_path)

    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    data = json.loads((ROOT / "tests/fixtures/counter-model-flow-scope/cases.json").read_text())
    issue, branch, run = data["issue"], data["branch"], data["run_id"]
    base = git("rev-parse", "HEAD")
    if real_worktree:
        primary = repo
        repo = tmp_path / "historical-worktree"
        subprocess.run(
            ["git", "-C", str(primary), "worktree", "add", "-qb", branch, str(repo), base],
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        git("checkout", "-qb", branch)
    plan = (
        f"<!-- flow-run n=1 id={run} -->\n## Run 1\n- Run-id: {run}\n"
        f"- Issue: #{issue}\n- Base SHA: {base}\n- Approval: granted\n"
        "- Approver: fixture owner\n### Section C - the approved plan\n1. `f.txt` - change fixture\n"
    )
    record = repo / f"docs/flow-runs/issue-{issue}.md"
    record.parent.mkdir(parents=True)
    record.write_text(plan)
    (repo / "f.txt").write_text("implemented\n")
    git("add", "-A")
    git("commit", "-qm", "implementation")
    head = git("rev-parse", "HEAD")
    digest = hashlib.sha256(plan.rstrip("\n").encode()).hexdigest()
    exec_log, sessions = _reviewer_derivation_fixture(tmp_path, "registration-model")
    # Original harness events bind each command to the active model turn.
    original: list[dict] = [
        {"type": "session_meta", "payload": {"id": "flow-implementer"}},
        {"type": "turn_context", "payload": {"model": "registration-model", "turn_id": "registration"}},
        {"type": "turn_context", "payload": {"model": "implementation-model", "turn_id": "implementation"}},
    ]

    def event(name: str, cmd: str, output: str = "", **overrides) -> dict:
        item = {
            "type": "CommandExecution",
            "id": name,
            "command": ["/bin/bash", "-lc", cmd],
            "cwd": repo.as_uri(),
            "source": "unified_exec_startup",
            "status": "completed",
            "aggregated_output": output,
            "exit_code": 0,
            **overrides,
        }
        return {
            "type": "event_msg",
            "payload": {
                "type": "item_completed",
                "thread_id": "flow-implementer",
                "turn_id": "implementation",
                "item": item,
            },
        }

    creation = (
        f"HEAD is now at {base[:8]} fixture base\nLANE=cross-repo\nWT_CREATED=1\n"
        f"BRANCH={branch}\nWT_PATH={repo}\nTARGET_REPO={repo}\nWT_BASE=origin/main\n"
        "FLOW_START_RESOLVE_EXIT=0\nFLOW_START_RESOLVE: ok\n"
    )
    start = event("start", f"/safe/flow-start-resolve.sh {issue} fixture --session-cwd /safe", creation)
    clean = event("clean", "git status --short")
    mint = event(
        "mint",
        f"/safe/flow-plan-record.py reconcile {issue}",
        f"FLOW_PLAN_RECORD_EXIT=0\nFLOW_PLAN_RUN: minted {run}\n",
    )
    begin = event(
        "begin",
        f"scripts/flow-plan-record.py begin-run {issue}",
        f"FLOW_PLAN_RECORD_EXIT=0\nFLOW_PLAN_RECORD: began run 1 ({run}) in docs/flow-runs/issue-{issue}.md\n",
    )
    approve = event(
        "approve",
        f"python3 <<'PY'\npass\nPY\nscripts/flow-plan-record.py approve {issue}",
        f"FLOW_PLAN_RECORD_EXIT=0\nFLOW_PLAN_RECORD: baseline stamped {digest}\n",
    )
    items = [start, clean, mint, begin, approve]

    def item(row: dict) -> dict:
        return row["payload"]["item"]

    if case == "reused-creation":
        item(start)["aggregated_output"] = creation.replace("WT_CREATED=1", "WT_CREATED=0")
    elif case in ("dirty-first-probe", "later-clean-masking-dirty"):
        item(clean)["aggregated_output"] = " M f.txt\n"
        if case == "later-clean-masking-dirty":
            items.insert(2, event("later-clean", "git status --short"))
    elif case == "unmeasured":
        items.remove(clean)
    elif case == "wrong-branch":
        item(start)["aggregated_output"] = creation.replace(branch, "issue-9999-other")
    elif case == "wrong-base":
        item(start)["aggregated_output"] = creation.replace(base[:8], "f" * 8)
    elif case == "wrong-run":
        item(mint)["aggregated_output"] = "FLOW_PLAN_RUN: minted " + "f" * 32 + "\nFLOW_PLAN_RECORD_EXIT=0\n"
    elif case == "wrong-approval-digest":
        item(approve)["aggregated_output"] = (
            "FLOW_PLAN_RECORD: baseline stamped " + "0" * 64 + "\nFLOW_PLAN_RECORD_EXIT=0\n"
        )
    elif case == "dynamic-command":
        item(start)["command"][2] = f"/safe/flow-start-resolve.sh {issue} $REPO"
    elif case in ("missing-poll", "earlier-pending-start"):
        if case == "missing-poll":
            item(start)["exit_code"] = None
            item(start)["status"] = "in_progress"
        else:
            items.insert(
                0,
                event("earlier", f"/safe/flow-start-resolve.sh {issue} fixture", exit_code=None, status="in_progress"),
            )
    elif case in ("unpaired-callback", "response-only", "uncalled-function", "false-branch", "loop-wrapper"):
        items[0] = {
            "type": "response_item",
            "payload": {"type": "custom_tool_call_output", "call_id": "start", "output": creation},
        }
    elif case == "creation-heredoc-data":
        item(start)["command"][2] = "python3 <<'DATA'\n" + f"/safe/flow-start-resolve.sh {issue} fixture\nDATA"
    elif case == "mint-heredoc-data":
        item(mint)["command"][2] = f"python3 <<'DATA'\n/safe/flow-plan-record.py reconcile {issue}\nDATA"
    elif case == "approval-unclosed-heredoc":
        item(approve)["command"][2] = f"python3 - <<'PY'\npass\nscripts/flow-plan-record.py approve {issue}"
    elif case in ("earlier-unpaired-start", "earlier-wrong-branch", "earlier-reused-creation"):
        earlier = event("earlier", f"/safe/flow-start-resolve.sh {issue} fixture", creation)
        if case == "earlier-unpaired-start":
            earlier["payload"]["type"] = "item_started"
        elif case == "earlier-wrong-branch":
            item(earlier)["aggregated_output"] = creation.replace(branch, "issue-9999-other")
        else:
            item(earlier)["aggregated_output"] = creation.replace("WT_CREATED=1", "WT_CREATED=0")
        items.insert(0, earlier)
    elif case in ("missing-begin", "missing-approval"):
        items.remove(begin if case == "missing-begin" else approve)
    elif case == "duplicate-creation":
        items.append(event("duplicate", f"/safe/flow-start-resolve.sh {issue} fixture", creation))
    elif case == "conflicting-approval":
        items.append(
            event(
                "conflict",
                f"scripts/flow-plan-record.py approve {issue}",
                "FLOW_PLAN_RECORD: baseline stamped " + "f" * 64 + "\nFLOW_PLAN_RECORD_EXIT=0\n",
            )
        )
    elif case == "false-exit":
        item(start)["exit_code"] = False
    elif case == "unknown-status":
        item(start)["status"] = "unknown"
    elif case == "wrong-thread":
        start["payload"]["thread_id"] = "other"
    elif case == "wrong-turn":
        start["payload"]["turn_id"] = "absent"
    elif case == "duplicate-execution":
        item(mint)["id"] = "start"
    elif case == "missing-helper-verdict":
        item(approve)["aggregated_output"] = f"FLOW_PLAN_RECORD: baseline stamped {digest}\n"
    elif case == "failed-helper-masked":
        item(approve)["aggregated_output"] += "FLOW_PLAN_RECORD_EXIT=1\n"
    elif case == "shell-function":
        item(start)["command"][2] = f"f() {{\n/safe/flow-start-resolve.sh {issue} fixture\n}}\nprintf harmless"
    elif case == "quoted-semicolon":
        item(start)["command"][2] = f"printf '%s' ';' '/safe/flow-start-resolve.sh' '{issue}'"
    elif case in (
        "redirected",
        "redirect-missing-cat",
        "redirect-wrong-cat",
        "redirect-dynamic",
        "redirect-append",
        "redirect-stderr",
        "redirect-missing-exit",
        "redirect-failed-exit",
        "redirect-reused-diagnostic",
    ):
        target = "/tmp/fixture-start"
        operator = ">>" if case == "redirect-append" else ("2>" if case == "redirect-stderr" else ">")
        if case == "redirect-dynamic":
            target = "$SCRATCH"
        item(start)["command"][2] += f" {operator} {target}\ncat " + (
            "/tmp/other" if case == "redirect-wrong-cat" else target
        )
        if case == "redirect-missing-cat":
            item(start)["command"][2] = item(start)["command"][2].split("\n")[0]
        item(start)["aggregated_output"] = f"Preparing worktree (new branch '{branch}')\n" + creation
        if case == "redirect-missing-exit":
            item(start)["aggregated_output"] = item(start)["aggregated_output"].replace(
                "FLOW_START_RESOLVE_EXIT=0\n", ""
            )
        elif case == "redirect-failed-exit":
            item(start)["aggregated_output"] = item(start)["aggregated_output"].replace(
                "FLOW_START_RESOLVE_EXIT=0", "FLOW_START_RESOLVE_EXIT=1"
            )
        elif case == "redirect-reused-diagnostic":
            item(start)["aggregated_output"] = item(start)["aggregated_output"].replace("new branch", "existing branch")
    elif case in ("same-turn-repeat", "differing-turn-repeat"):
        original.append(
            {
                "type": "turn_context",
                "payload": {
                    "model": "implementation-model" if case == "same-turn-repeat" else "other-model",
                    "turn_id": "implementation",
                },
            }
        )
    elif case == "section-drift":
        record.write_text(plan.replace("change fixture", "change approved plan"))
        git("add", "-A")
        git("commit", "-qm", "alter approved plan")
        head = git("rev-parse", "HEAD")
    elif case == "unknown-source":
        item(start)["source"] = "printed"
    elif case == "missing-exit":
        item(start).pop("exit_code")
    elif case == "missing-output":
        item(start).pop("aggregated_output")
    elif case == "nonzero-exit":
        item(start)["exit_code"] = 1
    elif case == "omitted-nonzero-helper":
        item(approve)["aggregated_output"] = item(approve)["aggregated_output"].replace("EXIT=0", "EXIT=1")
    elif case == "unbounded-prep":
        item(start)["command"][2] = "printf harmless\n" + item(start)["command"][2]
    elif case == "auxiliary-verdict-spoof":
        script = (
            f"/missing/flow-plan-record.py approve {issue}\npython3 <<'PY'\n"
            f"print('FLOW_PLAN_RECORD_EXIT=0')\nprint('FLOW_PLAN_RECORD: baseline stamped {digest}')\nPY"
        )
        executed = subprocess.run(["/bin/bash", "-lc", script], capture_output=True, text=True, check=False)
        assert executed.returncode == 0
        item(approve)["command"][2] = script
        item(approve)["aggregated_output"] = executed.stdout + executed.stderr
    elif case == "neighbor-begin-hides-dirty":
        foreign = event(
            "foreign-begin",
            f"scripts/flow-plan-record.py begin-run {issue}",
            f"FLOW_PLAN_RECORD_EXIT=0\nFLOW_PLAN_RECORD: began run 1 ({run}) in docs/flow-runs/issue-{issue}.md\n",
        )
        item(foreign)["cwd"] = (repo.parent / "neighbor").as_uri()
        items.insert(1, foreign)
        item(clean)["aggregated_output"] = " M f.txt\n"
    elif case in ("tab-dirty-probe", "quoted-dirty-probe"):
        item(clean)["command"][2] = "git\tstatus --short" if case == "tab-dirty-probe" else "'git' 'status' '--short'"
        item(clean)["aggregated_output"] = " M f.txt\n"
    elif case in ("quoted-redirect-replay", "escaped-redirect-replay"):
        replay = tmp_path / "replayed-creation"
        replay.write_text(f"Preparing worktree (new branch '{branch}')\n" + creation)
        token = "'>'" if case == "quoted-redirect-replay" else "\\>"
        script = f"/missing/flow-start-resolve.sh {issue} fixture {token} {replay}\ncat {replay}"
        executed = subprocess.run(["/bin/bash", "-lc", script], capture_output=True, text=True, check=False)
        assert executed.returncode == 0
        item(start)["command"][2] = script
        item(start)["aggregated_output"] = executed.stdout + executed.stderr
    elif case in ("clean-neighbor-probe", "dirty-neighbor-probe"):
        neighbor = tmp_path / "neighbor"
        subprocess.run(["git", "clone", "-q", str(repo), str(neighbor)], check=True, capture_output=True)
        if case == "clean-neighbor-probe":
            (repo / "f.txt").write_text("dirty target\n")
        else:
            (neighbor / "f.txt").write_text("dirty neighbor\n")
        script = f"GIT_DIR={neighbor}/.git GIT_WORK_TREE={neighbor} git status --short"
        # This is a synthetic -lc event envelope. Obtain its Git output directly
        # with the parent PATH, including staged CI Git; do not claim that the
        # recorded login-shell command itself ran. The literal attack remains
        # unchanged, and target/neighbor twins prove which tree the output reads.
        target_probe = subprocess.run(["git", "status", "--short"], cwd=repo, capture_output=True, text=True)
        assert target_probe.returncode == 0, target_probe.stderr
        probe_environment = dict(os.environ, GIT_DIR=str(neighbor / ".git"), GIT_WORK_TREE=str(neighbor))
        executed = subprocess.run(["git", "status", "--short"], cwd=repo, env=probe_environment,
                                  capture_output=True, text=True)
        assert executed.returncode == 0, executed.stderr
        assert target_probe.stdout.strip() == ("M f.txt" if case == "clean-neighbor-probe" else "")
        assert executed.stdout.strip() == ("" if case == "clean-neighbor-probe" else "M f.txt")
        item(clean)["command"][2] = script
        item(clean)["aggregated_output"] = executed.stdout
    elif case == "bounded-sequence":
        item(begin)["command"][2] = "pwd; " + item(begin)["command"][2]
        item(approve)["command"][2] += "\nuv sync --locked --extra dev > /tmp/fixture-sync 2>&1"
    original += items
    if case == "inside-model-switch":
        original.append({"type": "turn_context", "payload": {"model": "registration-model", "turn_id": "later"}})
    if case == "missing-model":
        original = [row for row in original if row["type"] != "turn_context"]
    rollout = sessions / "2026/09/19/rollout-flow-implementer.jsonl"
    rollout.write_text(
        "".join(json.dumps(row) + "\n" for row in original) + ("{\n" if case == "malformed-record" else "")
    )
    args = [
        "--issue",
        str(issue),
        "--branch",
        branch,
        "--status",
        "ran",
        "--scope",
        "unverified",
        "--implementer-thread-id",
        "flow-implementer",
        "--implementer-flow-run",
        run,
        "--reviewer-exec-log",
        str(exec_log),
        "--codex-sessions-dir",
        str(sessions),
        "--head",
        head,
    ]
    return repo, args, rollout


@requires_git
@pytest.mark.parametrize(
    "case", ["fresh", "unmeasured", "bounded-sequence", "redirected", "same-turn-repeat", "auxiliary-verdict-spoof"]
)
def test_fresh_flow_scope_derives_implementation_without_registration_model(tmp_path: Path, case: str) -> None:
    repo, args, original = _fresh_flow_receipt_fixture(tmp_path, case)
    proc = subprocess.run(
        [sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(tmp_path / "receipts"), *args],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    receipt = json.loads(next((tmp_path / "receipts").glob("*.json")).read_text())
    assert receipt["schema"] == CM.SCHEMA_ADAPTERS
    assert receipt["implementer_evidence"]["flow_scope"]["initial_cleanliness"] == (
        "unmeasured" if case == "unmeasured" else "measured-clean"
    )
    assert receipt["implementer"] == "codex/implementation-model"
    assert receipt["reviewer"] == "codex/registration-model"
    assert receipt["implementer_evidence"]["flow_scope"]["rollout_bytes"] == len(original.read_bytes())


_FLOW_CASES = json.loads((ROOT / "tests/fixtures/counter-model-flow-scope/cases.json").read_text())["cases"]


@requires_git
@pytest.mark.parametrize("case", [case for case in _FLOW_CASES if case["expect"] != 0], ids=lambda case: case["id"])
def test_fresh_flow_scope_refuses_committed_adverse_case(tmp_path: Path, case: dict) -> None:
    repo, args, _ = _fresh_flow_receipt_fixture(tmp_path, case["id"])
    destination = tmp_path / "receipts"
    proc = subprocess.run(
        [sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(destination), *args],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "Traceback" not in proc.stderr
    if case["id"] in ("clean-neighbor-probe", "dirty-neighbor-probe"):
        assert "environment" in proc.stderr
    assert not list(destination.glob("*.json"))


@requires_git
def test_default_mixed_attribution_still_refuses_a_reviewer_overlap(tmp_path: Path) -> None:
    """#1557's mixed original is now representable, but not independent.

    Its reviewer used the registration model, which is also one of the full
    rollout's implementers. Schema 4 must therefore preserve the refusal for
    the stronger, actual reason instead of restoring the old ambiguity error.
    """
    repo, args, _ = _fresh_flow_receipt_fixture(tmp_path)
    index = args.index("--implementer-flow-run")
    del args[index : index + 2]
    proc = subprocess.run(
        [sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(tmp_path / "receipts"), *args],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "reviewer overlaps the implementer set" in proc.stderr
    assert "codex/registration-model" in proc.stderr
    assert not list((tmp_path / "receipts").glob("*.json"))


@requires_git
@pytest.mark.parametrize("mutation", ["none", "append", "alter-prefix", "truncate", "proof-drift"])
def test_flow_audit_rederives_only_captured_original_prefix(tmp_path: Path, mutation: str) -> None:
    repo, args, original = _fresh_flow_receipt_fixture(tmp_path)
    destination = tmp_path / "receipts"
    written = subprocess.run(
        [sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(destination), *args],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert written.returncode == 0, written.stderr
    receipt_path = next(destination.glob("*.json"))
    if mutation == "append":
        with original.open("a") as stream:
            stream.write(json.dumps({"type": "turn_context", "payload": {"model": "later-model"}}) + "\n")
    elif mutation == "alter-prefix":
        original.write_text(original.read_text().replace("registration-model", "modified-model"))
    elif mutation == "truncate":
        original.write_bytes(original.read_bytes()[:-1])
    elif mutation == "proof-drift":
        receipt = json.loads(receipt_path.read_text())
        receipt["implementer_evidence"]["flow_scope"]["creation_sha256"] = "f" * 64
        receipt_path.write_text(json.dumps(receipt))
    audited = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "audit-flow",
            str(receipt_path),
            "--codex-sessions-dir",
            args[args.index("--codex-sessions-dir") + 1],
        ],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert audited.returncode == (0 if mutation in ("none", "append") else 1), audited.stderr
    assert "Traceback" not in audited.stderr


@requires_git
def test_aggregate_approval_output_never_asserts_verified_execution(tmp_path: Path) -> None:
    repo, args, original = _fresh_flow_receipt_fixture(tmp_path, "auxiliary-verdict-spoof")
    destination = tmp_path / "receipts"
    proc = subprocess.run(
        [sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(destination), *args],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    path = next(destination.glob("*.json"))
    receipt = json.loads(path.read_text())
    assert receipt["implementer_evidence"]["flow_scope"]["approval_execution"] == "unverified"
    receipt["implementer_evidence"]["flow_scope"]["approval_execution"] = "verified"
    path.write_text(json.dumps(receipt))
    audit = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "audit-flow",
            str(path),
            "--codex-sessions-dir",
            args[args.index("--codex-sessions-dir") + 1],
        ],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert audit.returncode == 1
    assert "approval execution must remain unverified" in audit.stderr


@requires_git
def test_flow_audit_survives_normal_merge_and_worktree_cleanup(tmp_path: Path) -> None:
    repo, args, _ = _fresh_flow_receipt_fixture(tmp_path, real_worktree=True)
    destination = repo / "docs/measurements/counter-model"
    written = subprocess.run(
        [sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(destination), *args],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert written.returncode == 0, written.stderr
    relative_receipt = next(destination.glob("*.json")).relative_to(repo)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-qm", "record reviewed receipt"], check=True, capture_output=True
    )
    primary = tmp_path / "r"
    branch = args[args.index("--branch") + 1]
    subprocess.run(
        ["git", "-C", str(primary), "merge", "--no-ff", "-qm", "merge reviewed flow", branch],
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "-C", str(primary), "worktree", "remove", str(repo)], check=True, capture_output=True)
    assert not repo.exists()
    audited = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "audit-flow",
            str(primary / relative_receipt),
            "--codex-sessions-dir",
            args[args.index("--codex-sessions-dir") + 1],
        ],
        cwd=primary,
        capture_output=True,
        text=True,
    )
    assert audited.returncode == 0, audited.stderr


@requires_git
def test_scoped_writer_refuses_when_git_cannot_launch(tmp_path: Path) -> None:
    repo, args, _ = _fresh_flow_receipt_fixture(tmp_path)
    destination = tmp_path / "receipts"
    environment = dict(os.environ, PATH="")
    written = subprocess.run([sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(destination), *args],
                             cwd=repo, env=environment, capture_output=True, text=True)
    assert written.returncode == 1, written.stderr
    assert "No such file or directory" in written.stderr
    assert "Traceback" not in written.stderr
    assert not list(destination.glob("*.json"))


# Issue #1580: a resumed Codex implementation may contain more than one real
# turn model. The whole retained rollout remains the attribution boundary; the
# representation widens, not the evidence window.
def _mixed_codex_write(
    tmp_path: Path,
    reviewer_models: tuple[str, ...] = ("gpt-6-astra",),
    implementer_models: tuple[str, ...] = ("gpt-6.1-sol", "gpt-5.6-sol"),
) -> subprocess.CompletedProcess:
    reviewer_thread = "cpp-1580-reviewer"
    exec_log, sessions = _reviewer_derivation_fixture(
        tmp_path, reviewer_models[0], thread_id=reviewer_thread
    )
    reviewer_rollout = next(sessions.rglob(f"*{reviewer_thread}.jsonl"))
    with reviewer_rollout.open("a", encoding="utf-8") as stream:
        for model in reviewer_models[1:]:
            stream.write(json.dumps({"type": "turn_context", "payload": {"model": model}}) + "\n")

    implementer_thread = "cpp-1580-implementer"
    implementer_rollout = reviewer_rollout.with_name(f"rollout-{implementer_thread}.jsonl")
    implementer_rollout.write_text(
        _rollout_text(implementer_models[0], thread_id=implementer_thread)
        + "".join(
            json.dumps({"type": "turn_context", "payload": {"model": model}}) + "\n"
            for model in implementer_models[1:]
        ),
        encoding="utf-8",
    )
    return _write_env(
        tmp_path,
        {},
        "--issue", "1580", "--branch", "issue-1580-fixture", "--status", "ran",
        "--scope", "unverified", "--passes", "1",
        "--reviewer-exec-log", str(exec_log),
        "--implementer-thread-id", implementer_thread,
        "--codex-sessions-dir", str(sessions),
    )


def test_1580_mixed_codex_implementers_write_one_truthful_receipt(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    """The primary regression: this is RED against the schema-3-era writer."""
    proc = _mixed_codex_write(tmp_path)
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["schema"] == CM.SCHEMA_ADAPTERS
    assert "implementer" not in receipt
    assert receipt["implementers"] == ["codex/gpt-6.1-sol", "codex/gpt-5.6-sol"]
    assert receipt["reviewer"] == "codex/gpt-6-astra"
    assert CM.validate(receipt, "mixed writer output") == []


@pytest.mark.parametrize("reviewer", ["gpt-6.1-sol", "gpt-5.6-sol"])
def test_1580_reviewer_overlap_with_EACH_implementer_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path, reviewer: str,
) -> None:
    """Load-bearing bad controls: a blind mixed-list writer fails these."""
    proc = _mixed_codex_write(tmp_path, reviewer_models=(reviewer,))
    assert proc.returncode == CM.EXIT_INVALID
    assert "reviewer overlaps the implementer set" in proc.stderr
    assert f"codex/{reviewer}" in proc.stderr
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").glob("*.json"))


def test_1580_mixed_reviewer_evidence_remains_ambiguous(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    proc = _mixed_codex_write(tmp_path, reviewer_models=("gpt-6-astra", "gpt-6.1-sol"))
    assert proc.returncode == CM.EXIT_INVALID
    assert "reviewing model is ambiguous" in proc.stderr
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").glob("*.json"))


@pytest.mark.parametrize(
    "damaged",
    [
        json.dumps({"type": "turn_context", "payload": {}}),
        json.dumps({"type": "turn_context", "payload": {"model": "   "}}),
        '{"type":"turn_context","payload":{"model":"trunc',
    ],
)
def test_1580_unknown_implementer_turns_never_become_an_identity_set(  # binary-guard: allow unscoped
    tmp_path: Path, damaged: str,
) -> None:
    proc = _mixed_codex_write(tmp_path, implementer_models=("gpt-6.1-sol",))
    rollout = next((tmp_path / "sessions").rglob("*cpp-1580-implementer.jsonl"))
    rollout.write_text(rollout.read_text(encoding="utf-8") + damaged + "\n", encoding="utf-8")
    # Re-run against the damaged source in a distinct destination.
    if (tmp_path / "out").exists():
        shutil.rmtree(tmp_path / "out")
    exec_log = tmp_path / "reviewer-exec.jsonl"
    proc = _write_env(
        tmp_path, {}, "--issue", "1580", "--branch", "issue-1580-fixture",
        "--status", "ran", "--scope", "unverified", "--passes", "1",
        "--reviewer-exec-log", str(exec_log),
        "--implementer-thread-id", "cpp-1580-implementer",
        "--codex-sessions-dir", str(tmp_path / "sessions"),
    )
    assert proc.returncode == CM.EXIT_INVALID
    assert "implementing models are not established" in proc.stderr or "unreadable evidence" in proc.stderr
    assert not list((tmp_path / "out").glob("*.json"))


def _schema_four_receipt() -> dict:
    receipt = dict(
        _RAN_BASE,
        schema=CM.SCHEMA_IMPLEMENTER_SET,
        reviewer="codex/gpt-6-astra",
        implementers=["codex/gpt-6.1-sol", "codex/gpt-5.6-sol"],
        implementer_evidence={"thread_id": "t", "rollout": "r.jsonl"},
        passes=1,
    )
    del receipt["implementer"]
    return receipt


@pytest.mark.parametrize(
    ("implementers", "fragment"),
    [
        ([], "nonempty"),
        (["codex/gpt-6.1-sol", "codex/gpt-6.1-sol"], "unique"),
        (["codex/gpt-6.1-sol", 7], "strings"),
        (["codex/gpt-6.1-sol", "  "], "empty"),
        ("codex/gpt-6.1-sol", "list"),
    ],
)
def test_1580_malformed_implementer_sets_are_refused(
    implementers: object, fragment: str,
) -> None:
    receipt = _schema_four_receipt()
    receipt["implementers"] = implementers
    problems = CM.validate(receipt, "schema 4")
    assert any(fragment in problem for problem in problems), problems


def test_1580_schema_four_refuses_scalar_plural_contradiction() -> None:
    receipt = _schema_four_receipt()
    receipt["implementer"] = "codex/gpt-6.1-sol"
    problems = CM.validate(receipt, "schema 4")
    assert any("must not carry singular 'implementer'" in problem for problem in problems), problems


def test_1580_schema_four_requires_codex_rollout_evidence_in_delegated_direction() -> None:
    """A direction label cannot make an unsupported implementer set derivable."""
    receipt = _schema_four_receipt()
    receipt.pop("scope", None)
    receipt.update(
        direction="delegated",
        reviewer="claude/opus-fixture",
        reviewer_evidence={"session_id": "review-session"},
    )
    assert CM.validate(receipt, "delegated schema 4") == []

    receipt.update(
        implementers=["qwen-code/a", "qwen-code/b"],
        implementer_evidence={
            "harness": "qwen-code",
            "harness_version": "1",
            "session_id": "implementer-session",
            "transcript": "implementer.jsonl",
        },
    )
    problems = CM.validate(receipt, "delegated schema 4")
    assert any("recorded only for codex/ implementers" in problem for problem in problems), problems
    assert any("Codex thread and rollout" in problem for problem in problems), problems


def test_1580_legacy_scalar_schema_one_and_two_still_validate() -> None:
    assert CM.validate(dict(_RAN_BASE, passes=1)) == []
    assert CM.validate(
        dict(_RAN_BASE, schema=CM.SCHEMA_EXTRA_PASSES, passes=3,
             extra_passes_reason="orchestrator requested it")
    ) == []
    # Schema 3 is exercised through the real writer and audit paths above by
    # test_fresh_flow_scope_derives_implementation_without_registration_model.


def test_1580_uniformity_reader_counts_schema_four_by_its_scalar_reviewer(
    tmp_path: Path,
) -> None:
    """The corpus reader measures reviewer diversity, not implementer arity."""
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    (receipts / "mixed.json").write_text(
        json.dumps(_schema_four_receipt()), encoding="utf-8"
    )
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/counter-model-uniformity-check.py"),
         "--receipts-dir", str(receipts)],
        capture_output=True, text=True, check=False, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "examined=1 verifiable=0 distinct=1" in proc.stdout


# --------------------------------------------------------------------------- #
# A context-window tag is not model identity (issue #1710).
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "name,bare",
    [
        ("claude-opus-5-5[1m]", "claude-opus-5-5"),
        ("claude-opus-5-5[200k]", "claude-opus-5-5"),
        ("claude/claude-opus-5-5[1m]", "claude/claude-opus-5-5"),
        # NOT stripped: anything that is not exactly one trailing size tag.
        ("claude-opus-5-5", "claude-opus-5-5"),
        ("foo[beta]", "foo[beta]"),
        ("foo[1m]bar", "foo[1m]bar"),
        ("foo[1M]", "foo[1M]"),
        ("foo[]", "foo[]"),
        ("foo[m]", "foo[m]"),
        ("foo[1m][1m]", "foo[1m][1m]"),
        ("foo[beta][1m]", "foo[beta][1m]"),
        ("foo [1m]", "foo [1m]"),
        ("[1m]", "[1m]"),
        ("claude/[1m]", "claude/[1m]"),
    ],
)
def test_only_one_trailing_size_tag_is_removed_from_a_model_name(name: str, bare: str) -> None:
    """The harness is known to write `[1m]` and nothing else in brackets:
    measured 2026-11-11 over the local Claude transcripts (71 records of
    `claude-opus-5-5[1m]`, no other bracketed model name). `[200k]` is covered
    by the rule's shape, not by an observation."""
    assert CM._bare_model(name) == bare


def test_the_legacy_validator_refuses_a_pair_that_differs_only_by_the_tag(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    proc = _ran_receipt(tmp_path, tmp_path / "out", "--branch", "b")
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert CM.validate(receipt, "legacy") == []
    receipt["implementer"] = receipt["reviewer"] + "[1m]"
    assert any("the same model" in problem for problem in CM.validate(receipt, "legacy"))


def test_a_claude_implementer_is_recorded_without_its_context_window_tag(  # binary-guard: allow unscoped
    tmp_path: Path,
) -> None:
    session_id, projects_dir = _implementer_session_fixture(tmp_path, "opus-5[1m]")
    exec_log, sessions_dir = _reviewer_derivation_fixture(tmp_path, "gpt-5.5")
    proc = subprocess.run(
        [
            sys.executable, str(WRITE_SCRIPT), "write", "--dir", str(tmp_path / "out"),
            "--issue", "1710", "--branch", "b", "--status", "ran", "--scope", "unverified", "--passes", "1",
            *_reviewer_evidence_args(exec_log, sessions_dir),
            *_implementer_evidence_args(session_id, projects_dir),
        ],
        capture_output=True, text=True,
    )
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["implementer"] == "claude/opus-5"


# ── An escalated review: more than three passes, with a recorded ruling (#1700) ──
#
# A review that honestly ran more than three passes had no truthful receipt:
# the writer refused the count, so the choices were a false count, a false
# skip, or a gate left red on purpose. The cap stays the default; a named
# authority may raise it for that run, and the receipt records the true count
# and who ruled. RECORDED, NOT AUTHENTICATED: the fields are required, never
# verified.

ESCALATION = (
    "--escalated-by", "orchestrator (wave cpp-improvement)",
    "--escalation-ref", "issue #1700 comment 6812970075",
    "--raised-cap", "5",
    "--extra-pass-reason", "passes 1-4 each found a real defect in the previous fix",
)


def test_an_escalated_review_records_the_true_count_and_ruler(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """RED before #1700: `--passes 5` was refused whatever else was said."""
    proc = _write_ran(tmp_path, "--passes", "5", *ESCALATION)
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["status"] == "ran", "no new status value: an older gate must still read it"
    assert receipt["passes"] == 5
    assert receipt["escalation"] == {
        "ruled_by": "orchestrator (wave cpp-improvement)",
        "reference": "issue #1700 comment 6812970075",
        "raised_cap": 5,
    }
    assert CM.validate(receipt, "escalated") == []


def test_five_passes_with_no_escalation_still_refuses(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The must-not-flip side: a count above the ceiling with no ruling is refused, as before."""
    proc = _write_ran(tmp_path, "--passes", "5", "--extra-pass-reason", "kept finding things")
    assert proc.returncode == CM.EXIT_USAGE
    assert "ESCALATED" in proc.stderr and "--escalated-by" in proc.stderr
    assert not list((tmp_path / "out").glob("*.json")) if (tmp_path / "out").exists() else True


@pytest.mark.parametrize("override,needle", [
    (("--raised-cap", "11"), "beyond the outer bound of 10"),
    (("--raised-cap", "4"), "beyond the raised cap of 4"),
    (("--raised-cap", "3"), "raises nothing"),
    (("--escalated-by", ""), "escalation.ruled_by"),
    (("--escalated-by", "   "), "escalation.ruled_by"),
    (("--escalation-ref", ""), "escalation.reference"),
    (("--escalation-ref", " \t"), "escalation.reference"),
])
def test_an_escalation_that_does_not_hold_together_is_refused(  # binary-guard: allow unscoped
    tmp_path: Path, override: tuple[str, str], needle: str,
) -> None:
    flags = dict(zip(ESCALATION[0::2], ESCALATION[1::2]))
    flags[override[0]] = override[1]
    argv = [part for pair in flags.items() for part in pair]
    proc = _write_ran(tmp_path, "--passes", "5", *argv)
    assert proc.returncode == CM.EXIT_USAGE, proc.stdout
    assert needle in proc.stderr, proc.stderr


def test_a_missing_ruling_field_is_named(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    proc = _write_ran(
        tmp_path, "--passes", "4", "--raised-cap", "4", "--escalated-by", "the owner",
        "--extra-pass-reason", "a fourth pass on the final head",
    )
    assert proc.returncode == CM.EXIT_USAGE
    assert "Missing --escalation-ref" in proc.stderr


def test_an_escalated_review_still_owes_its_reason(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    argv = [a for a in ESCALATION if a not in ("--extra-pass-reason", ESCALATION[-1])]
    proc = _write_ran(tmp_path, "--passes", "5", *argv)
    assert proc.returncode == CM.EXIT_USAGE
    assert "requires --extra-pass-reason" in proc.stderr


def test_escalation_flags_are_refused_at_or_below_three_passes(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Exactly three passes keeps today's form: a reason and nothing more."""
    proc = _write_ran(tmp_path, "--passes", "3", *ESCALATION)
    assert proc.returncode == CM.EXIT_USAGE
    assert "only with --passes beyond 3" in proc.stderr


def _ran_receipt_with(tmp_path: Path, **changes: object) -> dict:
    proc = _write_ran(tmp_path, "--passes", "5", *ESCALATION)
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert CM.validate(receipt, "precondition") == [], "precondition: the base receipt is valid"
    receipt.update(changes)
    return receipt


def test_the_validator_reads_an_escalated_receipt_at_real_count(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """The corpus reader: a committed escalated receipt is valid AT 5, and a
    hand-made one above the ceiling with no ruling is not."""
    receipt = _ran_receipt_with(tmp_path)
    assert receipt["passes"] == 5 and CM.validate(receipt, "corpus") == []
    stripped = dict(receipt)
    del stripped["escalation"]
    problems = CM.validate(stripped, "corpus")
    assert any("with no recorded ruling" in p for p in problems), problems


@pytest.mark.parametrize("escalation,needle", [
    ({"ruled_by": "x", "reference": "y", "raised_cap": 11}, "beyond the outer bound of 10"),
    ({"ruled_by": "x", "reference": "y", "raised_cap": 4}, "beyond the raised cap of 4"),
    ({"ruled_by": " ", "reference": "y", "raised_cap": 5}, "escalation.ruled_by"),
    ({"ruled_by": "x", "reference": "y", "raised_cap": True}, "expected an integer"),
    ({"ruled_by": "x", "reference": "y", "raised_cap": 5, "verified": True}, "unknown key"),
    ("the owner said so", "with no recorded ruling"),
])
def test_the_validator_refuses_a_malformed_escalation(  # binary-guard: allow unscoped
    tmp_path: Path, escalation: object, needle: str,
) -> None:
    problems = CM.validate(_ran_receipt_with(tmp_path, escalation=escalation), "corpus")
    assert any(needle in p for p in problems), problems


def test_an_escalation_block_on_an_ordinary_receipt_is_refused(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    receipt = _ran_receipt_with(tmp_path, passes=3)
    problems = CM.validate(receipt, "corpus")
    assert any("'escalation' is only for passes beyond 3" in p for p in problems), problems


def test_a_skipped_receipt_must_not_carry_an_escalation() -> None:
    """Counter-model review, pass 2: the validator returned from its skipped
    branch before looking, so a skip could carry a ruling for a review that
    never happened. The writer already refused the combination."""
    skipped = {k: v for k, v in _RAN_BASE.items() if k not in ("counts", "red_cases", "passes")}
    skipped.update(status="skipped", skip_reason=CM.SKIP_REASONS[0], reviewer=None)
    base_problems = CM.validate(dict(skipped), "skip")
    with_escalation = CM.validate(
        dict(skipped, escalation={"ruled_by": "x", "reference": "y", "raised_cap": 5}), "skip",
    )
    extra = [p for p in with_escalation if p not in base_problems]
    assert any("must not carry 'escalation'" in p for p in extra), with_escalation


@pytest.mark.parametrize("field", ["ruled_by", "reference"])
@pytest.mark.parametrize("empty", ["\x00", "\x00\x00", "\t\x1f ", "​"])
def test_a_ruling_with_nobody_in_it_is_refused(field: str, empty: str) -> None:
    """Orchestrator read of pass 3's fix: a ruler that is a single NUL passed the
    non-blank check and printed as `ruled by  (file)` - a recorded ruling with
    nobody in it. A ruler or reference must hold a printable, non-space
    character; write, validate and judge share this one rule."""
    escalation = {"ruled_by": "the owner", "reference": "issue #1700", "raised_cap": 5}
    assert CM.escalation_problems(5, dict(escalation)) == [], "precondition: the base ruling is valid"
    escalation[field] = empty
    problems = CM.escalation_problems(5, escalation)
    assert any(f"escalation.{field}" in p for p in problems), problems


def test_the_outer_bound_admits_the_longest_history_on_record(tmp_path: Path) -> None:  # binary-guard: allow unscoped
    """Why the bound is 10 and not lower: a receipt already committed in kyle
    records 9 passes. That history must be expressible, with its ruling; one
    past the bound is still refused."""
    flags = dict(zip(ESCALATION[0::2], ESCALATION[1::2]))
    flags["--raised-cap"] = "9"
    proc = _write_ran(tmp_path, "--passes", "9", *[part for pair in flags.items() for part in pair])
    assert proc.returncode == CM.EXIT_OK, proc.stderr
    receipt = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert receipt["passes"] == 9 and receipt["escalation"]["raised_cap"] == 9
    assert CM.validate(receipt, "nine passes") == []
    assert CM.PASSES_OUTER_BOUND == 10
    receipt["passes"], receipt["escalation"]["raised_cap"] = 11, 11
    assert any("beyond the outer bound of 10" in p for p in CM.validate(receipt, "eleven"))


@pytest.mark.parametrize("case,expected", [
    ("mixed", {"correctness": 2, "edge-case": 1, "test-adequacy": 1}),
    ("missing", {"unstated": 1}),
    ("clean", {}),
])
def test_finding_kind_cli_counts(
    tmp_path: Path, case: str, expected: dict[str, int],
) -> None:
    transcript = FIXTURES / f"kinds-{case}.review.md"
    text = transcript.read_text()
    if case == "missing":
        assert "Kind:" not in text and "### [HIGH]" in text
    proc = subprocess.run(  # binary-guard: allow parse-only never calls git
        [sys.executable, str(SCRIPT), "parse", str(transcript)],
        cwd=tmp_path, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    counts = {m[1]: int(m[2]) for m in re.finditer(
        r"^COUNTER_MODEL_KIND: (\S+) (\d+)$", proc.stdout, re.M)}
    assert set(counts) == {*CM.FINDING_KINDS, "unstated"}
    assert {key: value for key, value in counts.items() if value} == expected
    verdict, findings = CM.parse_review(text)
    assert sum(counts.values()) == len(findings)
    assert all(f["kind"] in counts for f in findings)


@pytest.mark.parametrize("body", [
    "- Kind: invented", "- Kind: correctness\n- Kind: security",
    "```\n- Kind: security\n```", "- Issue: quoted Kind: security",
])
def test_finding_kind_unstated_does_not_guess(body: str) -> None:
    text = f"## Findings\n\n### [HIGH] unknown\n{body}\n"
    assert body != "- Kind: security", "precondition: no single real kind field"
    verdict, findings = CM.parse_review(text)
    assert verdict == CM.PARSE_FINDINGS
    assert findings[0]["kind"] == "unstated"


def test_finding_kind_stays_with_its_own_heading() -> None:
    text = ("## Findings\n### [HIGH] legacy\n- Issue: no kind\n"
            "### [LOW] typed\n- Kind: simplification\n"
            "## Red cases\n- Kind: security\n")
    assert "Kind:" not in text.split("### [LOW]")[0]
    _, findings = CM.parse_review(text)
    assert [f["kind"] for f in findings] == ["unstated", "simplification"]


# --- #2170: receipt-path components, bounded decoding, strict timestamps ------

from tests.counter_model_fixtures import (  # noqa: E402
    COMPONENT_DEFECTS,
    RECEIPT_COMPONENTS,
    apply_component_defect,
    restore_component_modes,
)

_IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


def _receipts_repo(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    from lib.disposable_git import init_disposable_repository

    repo = tmp_path / "repo"
    env = init_disposable_repository(repo, initial_branch="issue-2170-fixture")
    receipts = repo / "docs/measurements/counter-model"
    receipts.mkdir(parents=True)
    (receipts / "r.json").write_text(json.dumps(dict(_RAN_BASE, branch="issue-2170-fixture")))
    (repo / "f.txt").write_text("x\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, env=env, check=True)
    return repo, env


def _enrol_in_process(repo: Path, mode: str = "enrolment"):
    saved = {k: os.environ.pop(k) for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE") if k in os.environ}
    try:
        return CM.evaluate_enrolment(repo, "issue-2170-fixture", mode)
    finally:
        os.environ.update(saved)


@pytest.fixture
def defect_repo(tmp_path: Path):
    repo, env = _receipts_repo(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    yield repo, env, outside
    restore_component_modes(repo)


@requires_git
@pytest.mark.parametrize("defect", COMPONENT_DEFECTS)
@pytest.mark.parametrize("component", RECEIPT_COMPONENTS)
def test_receipt_path_component_defect_reads_unknown_in_the_python_tool(
        defect_repo, component: str, defect: str) -> None:
    """Symlink, non-directory or unsearchable at ANY of the three components is
    unknown - in enrolment, in validate, and for the writer - never not-enrolled."""
    if defect == "unsearchable" and _IS_ROOT:
        pytest.skip("uid 0 searches a mode-000 directory anyway; the unsearchable case needs a non-root run")
    repo, env, outside = defect_repo
    apply_component_defect(repo, component, defect, outside)

    for mode in ("enrolment", "gate"):
        answer = _enrol_in_process(repo, mode)
        assert answer.state == "unknown", (mode, answer.state, answer.line)
        assert "cannot be examined" in answer.line, answer.line

    receipts = repo / "docs/measurements/counter-model"
    validated = subprocess.run([sys.executable, str(SCRIPT), "validate", "--dir", str(receipts)],
                               cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert validated.returncode == 1, validated.stdout + validated.stderr
    assert "COUNTER_MODEL_RECEIPTS: unknown" in validated.stdout
    assert "not examinable" in validated.stdout

    single = subprocess.run([sys.executable, str(SCRIPT), "render", "--receipt", str(receipts / "r.json")],
                            cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert single.returncode == 1 and "COUNTER_MODEL_RENDER: unknown" in single.stderr, single.stderr


@requires_git
@pytest.mark.parametrize("component", RECEIPT_COMPONENTS)
def test_absent_receipt_path_component_still_reads_not_enrolled(tmp_path: Path, component: str) -> None:
    repo, _env = _receipts_repo(tmp_path)
    shutil.rmtree(repo / component)
    assert not os.path.lexists(repo / component), "precondition: the component is genuinely absent"
    answer = _enrol_in_process(repo)
    assert answer.state == "not-enrolled", answer.line


@requires_git
def test_symlinked_receipt_file_reads_unknown_not_its_target(tmp_path: Path) -> None:
    repo, _env = _receipts_repo(tmp_path)
    outside = tmp_path / "planted.json"
    outside.write_text(json.dumps(dict(_RAN_BASE, branch="issue-2170-fixture")))
    link = repo / "docs/measurements/counter-model/planted.json"
    link.symlink_to(outside)
    assert link.is_symlink() and link.resolve() == outside.resolve(), "precondition: a symlinked receipt"
    answer = _enrol_in_process(repo)
    assert answer.state == "unknown" and "planted.json" in answer.line, answer.line


@requires_git
@pytest.mark.parametrize("defect", ["symlink", "non-dir"])
def test_writer_refuses_an_unexaminable_receipts_path(tmp_path: Path, defect: str) -> None:
    repo, _env = _receipts_repo(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    apply_component_defect(repo, "docs/measurements", defect, outside)
    before = sorted(p.name for p in outside.rglob("*"))
    result = _write_ran(tmp_path, "--dir", str(repo / "docs/measurements/counter-model"))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "cannot be examined" in result.stderr
    assert sorted(p.name for p in outside.rglob("*")) == before, "nothing was written through the link"


@requires_git
@pytest.mark.parametrize("payload", [
    b"[" * 100_000 + b"]" * 100_000,
    b'{"passes": ' + b"9" * 10_000 + b"}",
], ids=["deep-nesting", "oversized-int"])  # short ids: the id lands in the child's env
def test_hostile_receipt_json_is_a_controlled_refusal(tmp_path: Path, payload: bytes) -> None:
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    (receipts / "hostile.json").write_bytes(payload)
    with pytest.raises(ValueError):
        CM.load_receipt_json(payload)
    for argv in (["validate", "--dir", str(receipts)],
                 ["validate", "--file", str(receipts / "hostile.json")],
                 ["render", "--receipt", str(receipts / "hostile.json")]):
        result = subprocess.run([sys.executable, str(SCRIPT), *argv], capture_output=True, text=True, check=False)
        assert result.returncode == 1, (argv, result.stdout, result.stderr)
        assert "Traceback" not in result.stderr, (argv, result.stderr)


@requires_git
def test_hostile_receipt_json_reads_unknown_in_enrolment(tmp_path: Path) -> None:
    repo, _env = _receipts_repo(tmp_path)
    (repo / "docs/measurements/counter-model/deep.json").write_bytes(b"[" * 100_000 + b"]" * 100_000)
    answer = _enrol_in_process(repo)
    assert answer.state == "unknown" and "deep.json" in answer.line, answer.line


_VALID_RAN = dict(_RAN_BASE, passes=1)


def _padded_receipt(size: int) -> bytes:
    """A receipt `validate --file` accepts, grown to `size` bytes with legal JSON whitespace."""
    body = json.dumps(_VALID_RAN).encode()
    assert len(body) < size
    return body[:-1] + b" " * (size - len(body)) + b"}"


@requires_git
def test_the_byte_limit_is_what_refuses_an_oversized_receipt(tmp_path: Path) -> None:
    """Codex pass 1 (#2170): an oversized carrier lacking receipt fields could fail
    for the missing fields instead. Both files below are the SAME valid receipt;
    only the size differs, so only the byte limit can tell them apart."""
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    under = receipts / "under.json"
    over = receipts / "over.json"
    under.write_bytes(_padded_receipt(CM.MAX_RECEIPT_BYTES))
    over.write_bytes(_padded_receipt(CM.MAX_RECEIPT_BYTES + 1))
    assert CM.load_receipt_json(under.read_bytes()) == _VALID_RAN
    for argv in (["validate", "--file"], ["render", "--receipt"]):
        ok = subprocess.run([sys.executable, str(SCRIPT), *argv, str(under)],
                            capture_output=True, text=True, check=False)
        assert ok.returncode == 0, (argv, ok.stdout, ok.stderr)
        bad = subprocess.run([sys.executable, str(SCRIPT), *argv, str(over)],
                             capture_output=True, text=True, check=False)
        assert bad.returncode == 1 and "Traceback" not in bad.stderr, (argv, bad.stderr)
        assert f"exceeds {CM.MAX_RECEIPT_BYTES} bytes" in bad.stdout + bad.stderr, (argv, bad.stdout, bad.stderr)


def test_the_integer_limit_does_not_depend_on_the_interpreter_setting() -> None:
    saved = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(0)  # unlimited: the interpreter would accept anything
    try:
        digits = CM.MAX_RECEIPT_INT_DIGITS
        assert CM.load_receipt_json(b'{"passes": ' + b"9" * digits + b"}") == {"passes": int("9" * digits)}
        for literal in (b"9" * (digits + 1), b"-" + b"9" * (digits + 1), b"9" * 10_000):
            with pytest.raises(ValueError, match="integer exceeds"):
                CM.load_receipt_json(b'{"passes": ' + literal + b"}")
    finally:
        sys.set_int_max_str_digits(saved)


def test_the_writer_refuses_a_receipt_its_readers_would_refuse() -> None:
    """Serialisation escapes non-ASCII to six bytes a character, so a field under
    the cap can serialise over it. The writer and the readers share one bound."""
    receipt = dict(_RAN_BASE, extra_passes_reason="\u00e9" * (CM.MAX_RECEIPT_BYTES // 6 + 1))
    assert len(receipt["extra_passes_reason"].encode()) < CM.MAX_RECEIPT_BYTES
    with pytest.raises(ValueError, match="readers refuse"):
        CM.encode_receipt(receipt)
    fits = CM.encode_receipt(_RAN_BASE)
    assert CM.load_receipt_json(fits) == _RAN_BASE


@requires_git
@pytest.mark.skipif(_IS_ROOT, reason="root bypasses directory write permission, so the refusal cannot be provoked")
def test_writer_refuses_cleanly_when_a_component_cannot_be_created(tmp_path: Path) -> None:
    docs = tmp_path / "ro/docs"
    docs.mkdir(parents=True)
    docs.chmod(0o555)
    try:
        assert not os.access(docs, os.W_OK), "precondition: docs must be unwritable"
        result = _write_ran(tmp_path, "--dir", str(docs / "measurements/counter-model"))
    finally:
        docs.chmod(0o755)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Traceback" not in result.stderr, result.stderr
    assert "measurements cannot be created" in result.stderr, result.stderr


@requires_git
def test_writer_keeps_filesystem_semantics_for_dotdot_through_a_symlink(tmp_path: Path) -> None:
    """`current/../x` means the parent of current's TARGET, not a lexical sibling.

    Codex pass 1 asked for filesystem semantics; passes 2 and 3 showed that a
    `..` in a path naming the receipts directory can carry the strict walk
    outside the checkout. So the receipts-directory spelling is refused, and an
    ordinary directory keeps filesystem semantics."""
    (tmp_path / "releases/v1").mkdir(parents=True)
    (tmp_path / "current").symlink_to("releases/v1")
    assert (tmp_path / "current/..").resolve() == (tmp_path / "releases").resolve()
    refused = _write_ran(tmp_path, "--dir", str(tmp_path / "current/../docs/measurements/counter-model"))
    assert refused.returncode == 1 and "through '..'" in refused.stderr, refused.stderr
    assert not (tmp_path / "docs").exists() and not (tmp_path / "releases/docs").exists(), "nothing written"
    second = tmp_path / "second-writer"
    second.mkdir()
    result = _write_ran(second, "--dir", str(tmp_path / "current/../receipts"))
    assert result.returncode == 0, result.stdout + result.stderr
    written = sorted((tmp_path / "releases/receipts").glob("*.json"))
    assert len(written) == 1, "the receipt lands where the filesystem resolves the path"
    assert not (tmp_path / "receipts").exists(), "nothing at the lexical spelling"
    printed = next(line.split(": ", 1)[1] for line in result.stdout.splitlines()
                   if line.startswith("COUNTER_MODEL_RECEIPT: "))
    assert Path(printed).read_bytes() == written[0].read_bytes(), "the printed path reads back the receipt"


@pytest.mark.parametrize("stamp", [
    "2026-02-30T00:00:00Z", "2026-12-21T25:00:00Z", "2026-12-21T12:61:00Z",
    "2026-12-21T12:00:60Z", "2026-02-30T25:61:61Z", "2026-13-01T00:00:00Z",
    "2026-12-21T12:00:00+00:00", "2026-12-21T12:00:00.5Z", "2026-12-21 12:00:00Z",
])
def test_impossible_or_non_canonical_recorded_at_is_refused(stamp: str) -> None:
    receipt = dict(_RAN_BASE, recorded_at=stamp)
    problems = CM.validate(receipt, "fixture")
    assert any("recorded_at" in problem for problem in problems), problems


def test_real_recorded_at_passes_the_calendar_check() -> None:
    assert CM.recorded_at_problem("2024-02-29T23:59:59Z") is None
    assert CM.recorded_at_problem("2026-02-29T00:00:00Z") is not None


@requires_git
def test_an_embedded_dotdot_cannot_drop_a_symlinked_docs_from_the_strict_walk(tmp_path: Path) -> None:
    """Codex pass 2 (#2170): `docs/measurements/../measurements/counter-model`
    names the receipts directory without spelling the protected suffix. It must
    be refused, not opened with a plain open that follows a symlinked `docs`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    (outside / "measurements").mkdir(parents=True)
    (repo / "docs").symlink_to(outside)
    assert (repo / "docs").is_symlink() and (repo / "docs/measurements").is_dir(), \
        "precondition: docs is a symlink and measurements an ordinary directory beneath it"
    before = sorted(p.relative_to(outside).as_posix() for p in outside.rglob("*"))
    spelled = repo / "docs/measurements/../measurements/counter-model"
    result = _write_ran(tmp_path, "--dir", str(spelled))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "through '..'" in result.stderr and "Traceback" not in result.stderr, result.stderr
    assert sorted(p.relative_to(outside).as_posix() for p in outside.rglob("*")) == before, \
        "nothing was written through the link"
    validated = subprocess.run([sys.executable, str(SCRIPT), "validate", "--dir", str(spelled)],
                               capture_output=True, text=True, check=False)
    assert validated.returncode == 1 and "not examinable" in validated.stdout, validated.stdout


def test_the_writer_round_trips_through_the_readers_integer_bound() -> None:
    digits = CM.MAX_RECEIPT_INT_DIGITS
    fits = CM.encode_receipt(dict(_VALID_RAN, passes=int("9" * digits)))
    assert CM.load_receipt_json(fits)["passes"] == int("9" * digits)
    with pytest.raises(ValueError, match="integer exceeds"):
        CM.encode_receipt(dict(_VALID_RAN, passes=10 ** digits))


@requires_git
def test_a_refused_oversized_write_leaves_no_receipts_directory(tmp_path: Path) -> None:
    """agy review (#2170): the writer created docs/measurements/counter-model
    before refusing an oversized receipt, and the empty directory flips an
    unenrolled repository from not-enrolled to missing."""
    out = tmp_path / "fresh/docs/measurements/counter-model"
    assert not (tmp_path / "fresh").exists(), "precondition: nothing exists yet"
    reason = "\u00e9" * (CM.MAX_RECEIPT_BYTES // 6 + 1)
    result = _write_ran(tmp_path, "--dir", str(out), "--passes", "3", "--extra-pass-reason", reason)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "readers refuse" in result.stderr, result.stderr
    assert not (tmp_path / "fresh/docs").exists(), "a refused write must create nothing"


@requires_git
def test_a_literal_receipts_suffix_with_an_earlier_dotdot_is_refused(tmp_path: Path) -> None:
    """Codex pass 3 (#2170): `docs/../docs/measurements/counter-model` matches the
    literal suffix, and the anchor `docs/..` follows a symlinked first `docs`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "inner").mkdir(parents=True)
    (repo / "docs").symlink_to(elsewhere / "inner")
    assert (repo / "docs/..").resolve() == elsewhere.resolve(), "precondition: docs/.. leaves the checkout"
    before = sorted(p.relative_to(elsewhere).as_posix() for p in elsewhere.rglob("*"))
    spelled = repo / "docs/../docs/measurements/counter-model"
    result = _write_ran(tmp_path, "--dir", str(spelled))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "through '..'" in result.stderr and "Traceback" not in result.stderr, result.stderr
    assert sorted(p.relative_to(elsewhere).as_posix() for p in elsewhere.rglob("*")) == before, \
        "nothing was written outside the checkout"


# --- #2170: `..` handling closed by ENUMERATION (it regressed twice by example) ---
#
# A detour is a `..` placed so the path still names the receipts directory:
#   position 0 (leading)        sib/..            before docs
#   position 1 (docs|meas.)     ../docs           after docs
#   position 2 (meas.|c-m)      ../measurements   after measurements
#   position 3 (trailing)       ../counter-model  after counter-model
# Every non-empty set of positions, each detour once or repeated twice, is
# combined with no symlink or a symlink at each component. Every one of those
# spellings names the receipts directory, so every one must be refused - before
# any filesystem access, so nothing is created anywhere.

_DETOUR_COMPONENTS = ("docs", "measurements", "counter-model")


def _detour_spelling(positions: frozenset[int], repeat: int) -> tuple[str, ...]:
    parts: list[str] = []
    for position in range(4):
        if position in positions:
            detour = ["sib", ".."] if position == 0 else ["..", _DETOUR_COMPONENTS[position - 1]]
            parts.extend(detour * repeat)
        if position < 3:
            parts.append(_DETOUR_COMPONENTS[position])
    return tuple(parts)


_DETOUR_CASES = [
    (frozenset(subset), repeat)
    for size in range(1, 5)
    for subset in itertools.combinations(range(4), size)
    for repeat in (1, 2)
]


def _symlinked_layout(root: Path, symlinked: str | None) -> Path:
    """A checkout whose receipts directory exists, with at most one component a symlink."""
    repo = root / "repo"
    elsewhere = root / "elsewhere"
    (repo / "sib").mkdir(parents=True)
    target = repo
    for depth, name in enumerate(_DETOUR_COMPONENTS):
        if symlinked == name:
            real = elsewhere / f"level-{depth}"
            real.mkdir(parents=True)
            (target / name).symlink_to(real)
            assert (target / name).is_symlink(), f"precondition: {name} is a symlink"
            target = target / name
        else:
            (target / name).mkdir()
            target = target / name
    return repo


@pytest.mark.parametrize("symlinked", [None, *_DETOUR_COMPONENTS])
@pytest.mark.parametrize("positions,repeat", _DETOUR_CASES,
                         ids=[f"at{''.join(map(str, sorted(p)))}x{r}" for p, r in _DETOUR_CASES])
def test_every_dotdot_spelling_of_the_receipts_directory_is_refused(
        tmp_path: Path, positions: frozenset[int], repeat: int, symlinked: str | None) -> None:
    repo = _symlinked_layout(tmp_path, symlinked)
    spelled = repo.joinpath(*_detour_spelling(positions, repeat))
    assert ".." in spelled.parts, "precondition: the spelling carries a `..`"
    assert Path(os.path.normpath(spelled)).parts[-3:] == _DETOUR_COMPONENTS, \
        "precondition: the spelling names the receipts directory"
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    with pytest.raises(CM.ReceiptPathUnknown, match="through '..'"):
        CM._split_receipt_directory(spelled)
    for create in (False, True):
        with pytest.raises(CM.ReceiptPathUnknown, match="through '..'"):
            CM.open_receipt_directory(spelled, create=create)
    with pytest.raises(CM.ReceiptPathUnknown):
        CM.snapshot_receipt_directory(spelled)
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before, "a refused spelling creates nothing"


# Ordinary directories reached through `..` keep filesystem semantics: none of
# these names the receipts directory, so none is refused, and each opens the
# directory the KERNEL resolves (through the symlink when there is one).
_ORDINARY_DOTDOT = [
    ("sib", "..", "plain"),
    ("docs", "..", "plain"),
    ("docs", "measurements", "counter-model", ".."),
    ("docs", "measurements", "counter-model", "..", ".."),
    ("docs", "measurements", "..", "plain"),
    ("docs", "..", "docs", "measurements"),
]


@pytest.mark.parametrize("symlinked", [None, *_DETOUR_COMPONENTS])
@pytest.mark.parametrize("parts", _ORDINARY_DOTDOT, ids=["/".join(p) for p in _ORDINARY_DOTDOT])
def test_an_ordinary_directory_reached_through_dotdot_keeps_filesystem_semantics(
        tmp_path: Path, parts: tuple[str, ...], symlinked: str | None) -> None:
    repo = _symlinked_layout(tmp_path, symlinked)
    # `plain` beside every directory the kernel can land in, including symlink targets.
    for real in {repo.resolve(), *(p.resolve() for p in repo.rglob("*") if p.is_dir())}:
        (real / "plain").mkdir(exist_ok=True)
        (real.parent / "plain").mkdir(exist_ok=True)
    spelled = repo.joinpath(*parts)
    assert ".." in spelled.parts, "precondition: the spelling carries a `..`"
    assert Path(os.path.normpath(spelled)).parts[-3:] != _DETOUR_COMPONENTS, \
        "precondition: the spelling does not name the receipts directory"
    anchor, walked = CM._split_receipt_directory(spelled)
    assert walked == () and anchor == spelled, "an ordinary directory is opened as given"
    fd = CM.open_receipt_directory(spelled)
    if not os.path.isdir(spelled):
        # The kernel resolves this spelling to nowhere (e.g. docs/../docs through a
        # symlinked docs leaves the checkout): the helper agrees it is absent.
        assert fd is None, "an absent kernel resolution reads absent, not a lexical neighbour"
        return
    assert fd is not None
    try:
        opened = os.fstat(fd)
        expected = os.stat(spelled)  # the kernel's own resolution, symlinks followed
        assert (opened.st_dev, opened.st_ino) == (expected.st_dev, expected.st_ino)
    finally:
        os.close(fd)


def _treeless_partial_clone(tmp_path: Path) -> tuple[Path, str, str, dict[str, str]]:
    """A `--filter=tree:0` clone whose branch carries a partial receipt observing
    a commit that is present in the clone but whose TREE is not (#2170)."""
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}

    def git(cwd: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=cwd, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "a.txt").write_text("main\n", encoding="utf-8")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "main")
    branch = "issue-2170-treeless"
    git(origin, "checkout", "-q", "-b", branch)
    (origin / "a.txt").write_text("reviewed\n", encoding="utf-8")
    git(origin, "commit", "-q", "-am", "reviewed")
    reviewed = git(origin, "rev-parse", "HEAD")
    receipts = origin / "docs/measurements/counter-model"
    receipts.mkdir(parents=True)
    observation = {"head": reviewed, "tree": git(origin, "rev-parse", f"{reviewed}^{{tree}}")}
    (receipts / "2026-12-23T000000Z-issue-2170.json").write_text(json.dumps({
        "schema": 5, "branch": branch, "status": "ran", "scope": "diff-only",
        "reviewed_artifact": {"tree_observation": {"before": observation, "after": observation}},
    }), encoding="utf-8")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "receipt")
    git(origin, "config", "uploadpack.allowFilter", "true")
    clone = tmp_path / "clone"
    git(tmp_path, "-c", "protocol.file.allow=always", "clone", "-q", "--filter=tree:0", "--branch", branch,
        origin.resolve().as_uri(), str(clone))
    git(clone, "update-ref", "refs/remotes/origin/main", git(origin, "rev-parse", "main"))
    assert git(clone, "config", "--get", "remote.origin.promisor") == "true", "precondition: a partial clone"
    assert not _tree_present_offline(clone, reviewed, env), \
        "precondition: the reviewed commit's tree is absent from the treeless clone"
    return clone, reviewed, branch, env


def _tree_present_offline(clone: Path, commit: str, env: dict[str, str]) -> bool:
    # protocol.file.allow is protocol-specific and beats protocol.allow, so the
    # probe denies file transport by name: it must never fetch (Codex pass 5).
    probe = ["git", "-c", "protocol.allow=never", "-c", "protocol.file.allow=never",
             "cat-file", "-e", f"{commit}^{{tree}}"]
    return subprocess.run(probe, cwd=clone, env={**env, "GIT_NO_LAZY_FETCH": "1"},
                          capture_output=True, check=False).returncode == 0


def _allow_file_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    """File transport only for the online helper call, never in the clone's config."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "protocol.file.allow")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "always")


@requires_git
def test_fetch_helper_materializes_partial_receipt_observation_trees_in_a_treeless_clone(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """#2170 CI rework (Woodpecker 4451): CI clones with `--filter=tree:0`, so a
    partial receipt's observed head is present but its TREE is not, and the
    offline verifier reads `committed tree None`. The fetch helper materialized
    trees for full-scope receipts only; it must do so for partial scope too,
    and only for heads this checkout holds and HEAD contains."""
    clone, reviewed, branch, env = _treeless_partial_clone(tmp_path)
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)
    assert _tree_present_offline(clone, reviewed, env), \
        "the observed head's tree is materialized for the offline verifier"


def _fail_the_ancestry_check(monkeypatch: pytest.MonkeyPatch, reviewed: str, outcome: object) -> None:
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(cmd, list) and "--is-ancestor" in cmd and reviewed in cmd:
            if isinstance(outcome, BaseException):
                raise outcome
            return subprocess.CompletedProcess(cmd, int(outcome), "", "fatal: simulated git failure")  # type: ignore[call-overload]
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(CM.subprocess, "run", run)


@requires_git
@pytest.mark.parametrize("outcome", [128, subprocess.TimeoutExpired(["git"], 10)], ids=["rc128", "timeout"])
def test_an_ancestry_error_fails_closed_instead_of_skipping_the_tree(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: object) -> None:
    """Codex pass 5 (#2170): `merge-base --is-ancestor` exits 1 for "not an
    ancestor" and 128 on error. Only 1 may skip a head; an error or a timeout
    must be EvidenceUnknown, never a silent skip that reports success."""
    clone, reviewed, branch, _env = _treeless_partial_clone(tmp_path)
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    _fail_the_ancestry_check(monkeypatch, reviewed, outcome)
    with pytest.raises(CM.EvidenceUnknown, match="ancestry check of observed head"):
        CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)


@requires_git
def test_a_not_an_ancestor_answer_still_skips_the_head(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clone, reviewed, branch, env = _treeless_partial_clone(tmp_path)
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    _fail_the_ancestry_check(monkeypatch, reviewed, 1)
    CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)
    assert not _tree_present_offline(clone, reviewed, env), "a non-ancestor head fetches nothing"


@requires_git
def test_tree_preparation_has_one_cumulative_deadline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex pass 5 (#2170): per-command timeouts alone do not bound the work."""
    clone, _reviewed, branch, _env = _treeless_partial_clone(tmp_path)
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    monkeypatch.setattr(CM, "MATERIALIZE_DEADLINE_SECONDS", 0.0)
    with pytest.raises(CM.EvidenceUnknown, match="deadline"):
        CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)


def _ci_step_block(step: str) -> str:
    import yaml  # noqa: PLC0415 - only this test reads the pipeline

    doc = yaml.safe_load((ROOT / ".woodpecker.yml").read_text(encoding="utf-8"))
    return next(c for c in doc["steps"][step]["commands"] if "cpp-ci-fetch.lock" in c)


@pytest.mark.skipif(shutil.which("flock") is None, reason="flock not installed")
@pytest.mark.parametrize("step", ["counter-model-enrolment", "negative-controls"])
def test_a_child_left_behind_by_a_fetch_does_not_hold_the_workspace_lock(tmp_path: Path, step: str) -> None:
    """Codex pass 5 (#2170): a fetch can leave a detached child (auto-maintenance)
    that inherits the lock fd; it must not hold the lock after the block ends."""
    bin_dir = tmp_path / ".ci-bin"
    bin_dir.mkdir()
    witness = tmp_path / "child.pid"
    (bin_dir / "git").write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *--is-shallow-repository*) echo true ;;\n'
        f'  *fetch*) sleep 60 </dev/null >/dev/null 2>&1 & echo $! > {str(witness)!r} ;;\n'
        "esac\nexit 0\n", encoding="utf-8")
    (bin_dir / "python3").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    for tool in ("git", "python3"):
        (bin_dir / tool).chmod(0o755)
    block = _ci_step_block(step)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "CI_PIPELINE_EVENT": "pull_request",
           "CI_COMMIT_SOURCE_BRANCH": "issue-2170"}
    result = subprocess.run(["sh", "-c", block], cwd=tmp_path, env=env, capture_output=True, text=True,
                            timeout=120, check=False)
    try:
        assert result.returncode == 0, result.stdout + result.stderr
        assert witness.exists(), "precondition: the stub fetch left a child running"
        os.kill(int(witness.read_text(encoding="utf-8")), 0)  # precondition: still alive
        free = subprocess.run(["flock", "-n", str(bin_dir / "cpp-ci-fetch.lock"), "true"], check=False)
        assert free.returncode == 0, "the lock is free once the block ends, child or no child"
    finally:
        if witness.exists():
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(witness.read_text(encoding="utf-8")), 9)


def _treeless_delta_clone(
    tmp_path: Path, *, observe: bool = True, foreign_merge_base: bool = False
) -> tuple[Path, str, str, str, dict[str, str]]:
    """A `--filter=tree:0` clone whose branch carries a delta (--since) PARTIAL
    receipt reviewing c1..reviewed, where c1 is on the branch (#2198).

    The default pair (merge-base(main, HEAD), HEAD) does not cover c1, so c1's
    tree and blob are absent until the partial pair itself is materialized.
    With observe=False the receipt names no observed heads, so only the pair
    path can touch it.
    """
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}

    def git(cwd: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=cwd, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "a.txt").write_text("main\n", encoding="utf-8")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "main")
    branch = "issue-2198-treeless"
    git(origin, "checkout", "-q", "-b", branch)
    (origin / "a.txt").write_text("first fix\n", encoding="utf-8")
    git(origin, "commit", "-q", "-am", "first fix")
    c1 = git(origin, "rev-parse", "HEAD")
    (origin / "a.txt").write_text("reviewed\n", encoding="utf-8")
    git(origin, "commit", "-q", "-am", "reviewed")
    reviewed = git(origin, "rev-parse", "HEAD")
    if foreign_merge_base:
        # A commit on main AFTER the fork: present in the clone, not in HEAD's history.
        git(origin, "checkout", "-q", "main")
        (origin / "foreign.txt").write_text("not on the branch\n", encoding="utf-8")
        git(origin, "add", "-A")
        git(origin, "commit", "-q", "-m", "main moves on")
        c1 = git(origin, "rev-parse", "HEAD")
        git(origin, "checkout", "-q", branch)
    receipts = origin / "docs/measurements/counter-model"
    receipts.mkdir(parents=True)
    observation = {"head": reviewed, "tree": git(origin, "rev-parse", f"{reviewed}^{{tree}}")}
    obs = {"before": observation, "after": observation} if observe else {}
    (receipts / "2026-12-23T000000Z-issue-2198.json").write_text(json.dumps({
        "schema": 5, "branch": branch, "status": "ran", "scope": "diff-only",
        "reviewed_artifact": {"target_head": reviewed, "base_sha": c1, "merge_base": c1, "review_delta": True,
                              "tree_observation": obs},
    }), encoding="utf-8")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "receipt")
    git(origin, "config", "uploadpack.allowFilter", "true")
    clone = tmp_path / "clone"
    git(tmp_path, "-c", "protocol.file.allow=always", "clone", "-q", "--filter=tree:0", "--branch", branch,
        origin.resolve().as_uri(), str(clone))
    git(clone, "update-ref", "refs/remotes/origin/main", git(origin, "rev-parse", "main"))
    assert git(clone, "config", "--get", "remote.origin.promisor") == "true", "precondition: a partial clone"
    assert not _tree_present_offline(clone, c1, env), "precondition: c1's tree is absent from the treeless clone"
    return clone, c1, reviewed, branch, env


def _offline_diff_ok(clone: Path, merge_base: str, target: str) -> bool:
    try:
        CM._canonical_git_diff(merge_base, target, cwd=clone, offline=True)
    except subprocess.CalledProcessError:
        return False
    return True


@requires_git
def test_fetch_helper_materializes_a_partial_receipts_patch_in_a_treeless_clone(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """#2198: the partial-scope verifier now recomputes the reviewed patch
    offline, so CI's treeless clone needs the partial receipt's own
    (merge_base, target_head) diff objects, not just its observed trees."""
    clone, c1, reviewed, branch, _env = _treeless_delta_clone(tmp_path)
    assert not _offline_diff_ok(clone, c1, reviewed), "precondition: the patch cannot be recomputed offline yet"
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)
    assert _offline_diff_ok(clone, c1, reviewed), "the partial receipt's patch recomputes offline"


@requires_git
@pytest.mark.parametrize("outcome", [128, subprocess.TimeoutExpired(["git"], 10)], ids=["rc128", "timeout"])
def test_a_partial_pair_ancestry_error_fails_closed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: object) -> None:
    """The partial pairs follow #2170's rule: only rc 1 skips."""
    clone, _c1, reviewed, branch, _env = _treeless_delta_clone(tmp_path, observe=False)
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    _fail_the_ancestry_check(monkeypatch, reviewed, outcome)
    with pytest.raises(CM.EvidenceUnknown, match="ancestry check of reviewed target"):
        CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)


@requires_git
def test_a_partial_pair_that_is_not_an_ancestor_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clone, c1, reviewed, branch, _env = _treeless_delta_clone(tmp_path, observe=False)
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    _fail_the_ancestry_check(monkeypatch, reviewed, 1)
    CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)
    assert not _offline_diff_ok(clone, c1, reviewed), "a non-ancestor target fetches nothing"


@requires_git
def test_partial_pair_preparation_shares_the_cumulative_deadline(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clone, _c1, _reviewed, branch, _env = _treeless_delta_clone(tmp_path, observe=False)
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    monkeypatch.setattr(CM, "MATERIALIZE_DEADLINE_SECONDS", 0.0)
    with pytest.raises(CM.EvidenceUnknown, match="deadline"):
        CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)


@requires_git
def test_a_partial_pair_whose_merge_base_is_not_in_the_target_fetches_nothing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """agy second review of #2197/#2198 (MEDIUM): a forged receipt naming a
    merge base the target does not contain (here a later main commit) must not
    make the online helper fetch objects from outside HEAD's history."""
    clone, foreign, reviewed, branch, env = _treeless_delta_clone(tmp_path, observe=False, foreign_merge_base=True)
    assert subprocess.run(["git", "merge-base", "--is-ancestor", foreign, reviewed], cwd=clone, env=env,
                          capture_output=True, check=False).returncode == 1, \
        "precondition: the claimed merge base is not an ancestor of the target"
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)
    assert not _tree_present_offline(clone, foreign, env), "nothing outside HEAD's history was fetched"


@requires_git
def test_a_partial_pair_presence_probe_error_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """agy second review of #2197/#2198 (MEDIUM): a git error while probing a
    pair's commits is EvidenceUnknown, not a silent skip that reports success."""
    clone, _c1, reviewed, branch, _env = _treeless_delta_clone(tmp_path, observe=False)
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(cmd, list) and f"{reviewed}^{{commit}}" in cmd and "--quiet" in cmd and "rev-parse" in cmd:
            if kwargs.get("timeout") is not None and kwargs["timeout"] <= 10 and "cwd" in kwargs:
                return subprocess.CompletedProcess(cmd, 128, "", "fatal: simulated git failure")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(CM.subprocess, "run", run)
    with pytest.raises(CM.EvidenceUnknown, match="presence check"):
        CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)


@requires_git
def test_tree_and_pair_preparation_spend_one_shrinking_budget(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex pass 1 (#2197/#2198): a zero deadline cannot tell one cumulative
    budget from a fresh budget per call. With a controlled clock that advances
    on every git call, the timeouts handed to later calls must shrink below
    their cap, and the run must stop once the shared budget is spent."""
    clone, _c1, _reviewed, branch, _env = _treeless_delta_clone(tmp_path)
    monkeypatch.chdir(clone)
    _allow_file_transport(monkeypatch)
    clock = {"t": 1000.0}
    monkeypatch.setattr(CM.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(CM, "MATERIALIZE_DEADLINE_SECONDS", 25.0)
    budgeted: list[float] = []
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):  # type: ignore[no-untyped-def]
        if kwargs.get("timeout") is not None and isinstance(cmd, list) and cmd[:1] == ["git"]:
            budgeted.append(float(kwargs["timeout"]))
        result = real_run(cmd, *args, **kwargs)
        clock["t"] += 9.0
        return result

    monkeypatch.setattr(CM.subprocess, "run", run)
    with pytest.raises(CM.EvidenceUnknown, match="deadline"):
        CM._materialize_online_diff_objects("refs/remotes/origin/main", declared_branch=branch)
    assert any(t < 10 for t in budgeted), f"a later call saw the shrunken budget: {budgeted}"
