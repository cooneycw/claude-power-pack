"""Pin: the delegated drivers halt before delegating (issue #774).

`/codex:auto`, `/qwen:auto` and `/gemma:auto` each printed a Step 2 plan report -
issue, acceptance criteria, files in scope, testing expectations - and then fell
straight into delegating implementation in the same turn. The report reads
exactly like a checkpoint and was not one: a grep for
`approv|confirm|wait for|pause|before proceeding|halt` between the Step 2 and
Step 3 headings returned nothing in any of the three, while `/flow:auto` genuinely
pauses at the equivalent boundary.

There is no later recovery. Each driver's Review step inspects a DIFF, which only
exists after the model has written it, so the Step 2 -> delegate boundary is the
only moment before code exists. Found on a six-worker kyle orchestration wave:
three workers described the boundary as a halt it did not have, and two were
running `/codex:auto` under a policy that assumed one.

These are prompt documents, so the document is the enforceable layer - which is
what makes this test the mechanism rather than the discipline it replaces. A
future editor cannot delete the halt, reorder it after the delegation, or
reinstate a bypass of it, without turning one of these red.

Issue #784 closed the last gap: #774 shipped these gates with an invoker-typed
`--yes`, and #775 then removed every bypass from `/flow:auto`'s equivalent gate
on an argument that applies here verbatim - a flag is passed before the Step 2
plan report exists, so it is standing consent rather than approval of a plan.
The escape hatch this file once required is now the thing it forbids.

The Codex scan covers literal commands before Step 4, including argument-bearing
inline code spans, control prefixes and the listed shell wrappers. Unsupported
forms include variable-expanded executable names, substitutions, function
bodies, multiline shell constructs, scripts embedded in other languages, and
wrapper options that take separate values. Runtime permission enforcement
belongs to the harness.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

from lib.delegated_enrollment import shipping_drivers

# One implementation of "named, but not honored" for both gates. The ELI5 pin
# (issue #775) owns the block splitter and the grant/refusal vocabulary; #784
# holds these drivers to the same rule, so it imports rather than restates it -
# two copies of this guard would drift, and the drift would be silent.
from tests.test_eli5_gate_not_bypassable import (
    BYPASS_TOKENS,
    GRANT,
    REFUSAL,
    _blocks,
)

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ROOT / ".claude" / "commands"
CODEX_RUNNER = "~/.claude/scripts/codex-auto-run.sh"
CODEX_RUNNER_NAME = "codex-auto-run.sh"
MARKDOWN_COMMAND_PREFIX = re.compile(r"^\s*(?:(?:[-+*>$]|[0-9]+[.)]|\[[ xX]\]|\*\*Run:\*\*)\s+)*")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SHELL_BOUNDARY = re.compile(
    r'''\\.|"(?:\\.|[^"\\])*"|'[^']*'|(?P<separator>[;&|]+)'''
    r"|(?P<comment>(?<![^\s;&|])#.*)"
)
SHELL_WRAPPERS = {"bash", "sh"}
WRAPPERS = SHELL_WRAPPERS | {
    ".", "source", "command", "env", "exec", "nohup", "sudo", "timeout", "nice", "setsid", "xargs",
}
CONTROL_PREFIXES = {"(", "{", "!", "if", "then", "elif", "else", "do", "time"}

#: driver family -> (gate heading, delegation heading, the launcher it must not reach early)
DRIVERS = {
    "codex": ("### Step 3: Approve", "### Step 4: Execute Codex", "the managed Codex runner"),
    "qwen": ("### Step 3: Approve", "### Step 4: Execute Qwen", "qwen"),
    "gemma": ("### Step 3: Approve", "### Step 4: Execute Gemma", "opencode run"),
}

#: A trailer bypass is read from the issue body or HEAD commit - written by the
#: filer, not the invoker - so it can never stand in for reviewer approval (#775).
TRAILER_BYPASS = re.compile(r"auto-approve\s+trailer|trailer\s+in the issue body", re.IGNORECASE)


# Primitive negative-control input for the retired direct-run approval boundary.
# The live proposal route has its own fixed-entry and issuer controls.
LEGACY_CODEX_APPROVAL = f"""### Step 2: Analyze
Report fixture plan.

### Step 3: Approve
**STOP HERE.** Wait for approval.

### Step 4: Execute Codex
```bash
{CODEX_RUNNER} worktree prompt.md 42
```
"""


def _driver(family: str) -> str:
    return (COMMANDS / family / "auto.md").read_text(encoding="utf-8")


NO_SELF_APPROVAL = 'do not read "the plan looks right" as approval you are entitled to grant yourself.'


def assert_no_self_approval(text: str) -> None:
    assert NO_SELF_APPROVAL in " ".join(text.split()), "the gate must explicitly forbid self-approval"


@pytest.mark.parametrize("family", shipping_drivers(ROOT))
def test_gate_explicitly_forbids_self_approval(family: str) -> None:
    assert_no_self_approval(_driver(family))


@pytest.mark.parametrize("family", shipping_drivers(ROOT))
def test_no_self_approval_pin_rejects_sentence_deletion(family: str) -> None:
    original = " ".join(_driver(family).split())
    assert NO_SELF_APPROVAL in original
    mutant = original.replace(NO_SELF_APPROVAL, "")
    assert NO_SELF_APPROVAL not in mutant
    with pytest.raises(AssertionError, match="explicitly forbid self-approval"):
        assert_no_self_approval(mutant)


def _section(text: str, start: str, end: str) -> str:
    lines = text.splitlines()
    first = next(index for index, line in enumerate(lines) if line.startswith(start))
    last = next(index for index, line in enumerate(lines) if line.startswith(end))
    assert first < last, f"{start!r} must precede {end!r}"
    return "\n".join(lines[first:last])


def _runner_in_command(tokens: list[str], arguments_required: bool) -> bool:
    while tokens:
        command, *tokens = tokens
        if command in CONTROL_PREFIXES or ASSIGNMENT.match(command):
            continue
        name = command.rsplit("/", 1)[-1]
        if name == CODEX_RUNNER_NAME:
            return bool(tokens) or not arguments_required
        if name not in WRAPPERS:
            return False
        while tokens and tokens[0].startswith("-"):
            option, *tokens = tokens
            if option == "--":
                break
            if name == "command" and option in {"-v", "-V"}:
                return False
            if name in SHELL_WRAPPERS and option == "-c":
                return bool(tokens) and _runs_codex_runner(tokens[0], arguments_required)
        if name == "timeout":
            tokens = tokens[1:]  # The duration precedes the wrapped command.
    return False


def _runs_codex_runner(line: str, arguments_required: bool = False) -> bool:
    if CODEX_RUNNER_NAME not in line:
        return False
    command = MARKDOWN_COMMAND_PREFIX.sub("", line).strip()
    arguments_required = arguments_required or (command.startswith("`") and command.endswith("`"))
    command = command.strip("`")
    start = 0
    try:
        for boundary in SHELL_BOUNDARY.finditer(command):
            # Quoted and escaped spans consume their punctuation first.
            if boundary.lastgroup is None:
                continue
            if _runner_in_command(shlex.split(command[start:boundary.start()]), arguments_required):
                return True
            if boundary["comment"]:
                return False
            start = boundary.end()
        return _runner_in_command(shlex.split(command[start:]), arguments_required)
    except ValueError:
        return False  # Incomplete quoting is outside the literal-command scan.


@pytest.mark.parametrize("family", shipping_drivers(ROOT), ids=shipping_drivers(ROOT))
def test_gate_sits_between_the_plan_report_and_the_delegation(family: str) -> None:
    gate_heading, delegate_heading, _ = DRIVERS[family]
    text = _driver(family)
    lines = text.splitlines()

    analyze = next(i for i, line in enumerate(lines) if line.startswith("### Step 2: Analyze"))
    gate = next(i for i, line in enumerate(lines) if line.startswith(gate_heading))
    delegate = next(i for i, line in enumerate(lines) if line.startswith(delegate_heading))

    assert analyze < gate < delegate, (
        f"{family}/auto.md: the approval gate must sit strictly between the Step 2 plan "
        f"report and the delegation step (issue #774); found Analyze@{analyze}, "
        f"gate@{gate}, delegate@{delegate}"
    )
    if family == "codex":
        prefix = lines[:delegate]
        inline = (
            child.content for token in MarkdownIt("commonmark").parse("\n".join(prefix))
            for child in (token.children or ()) if child.type == "code_inline"
        )
        assert not any(_runs_codex_runner(line) for line in prefix) and not any(
            _runs_codex_runner(span, arguments_required=True) for span in inline
        ), (
            "codex/auto.md: installed runner command before approval (issue #774)"
        )


@pytest.mark.parametrize(
    "case", ["early-runner-command", "inside-step-3", "moved-runner-command", "prose-only"]
)
def test_codex_gate_distinguishes_an_early_command_from_prose(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    heading, delegate_heading, _ = DRIVERS["codex"]
    original = LEGACY_CODEX_APPROVAL
    call_prefix = f"{CODEX_RUNNER} "
    call_count = sum(line.startswith(call_prefix) for line in original.splitlines())
    adds_call = case in {"early-runner-command", "inside-step-3"}
    source = original
    if case == "moved-runner-command":
        insertion = next(line for line in original.splitlines() if line.startswith(call_prefix))
        assert original.index(insertion) > original.index(delegate_heading)
        source = original.replace(f"{insertion}\n", "", 1)
    elif adds_call:
        insertion = f"{call_prefix}worktree prompt.md 42"
    else:
        insertion = f"The managed Codex runner ({CODEX_RUNNER}) waits for approval."

    boundary = "**STOP HERE." if case == "inside-step-3" else heading
    mutant = source.replace(boundary, f"{insertion}\n\n{boundary}", 1)
    if case == "inside-step-3":
        assert mutant.index(heading) < mutant.index(insertion) < mutant.index(boundary)
        assert mutant.index(boundary) < mutant.index(delegate_heading)
    else:
        assert mutant.index(insertion) < mutant.index(heading)
    assert sum(line.startswith(call_prefix) for line in mutant.splitlines()) == call_count + adds_call
    monkeypatch.setattr(__name__ + "._driver", lambda _family: mutant)

    if case != "prose-only":
        with pytest.raises(AssertionError, match="installed runner command before approval"):
            test_gate_sits_between_the_plan_report_and_the_delegation("codex")
    else:
        test_gate_sits_between_the_plan_report_and_the_delegation("codex")


@pytest.mark.parametrize(
    "command",
    [
        "/home/claude/.claude/scripts/codex-auto-run.sh worktree prompt.md 42",
        f"bash {CODEX_RUNNER} worktree prompt.md 42",
        f"- {CODEX_RUNNER} worktree prompt.md 42",
        f"    {CODEX_RUNNER} worktree prompt.md 42",
        f"- `bash {CODEX_RUNNER} worktree prompt.md 42`",
        f"1. {CODEX_RUNNER} worktree prompt.md 42",
        f"CODEX_AUTO_SANDBOX=danger-full-access {CODEX_RUNNER} worktree prompt.md 42",
        '"$HOME/.claude/scripts/codex-auto-run.sh" worktree prompt.md 42',
        f"$ {CODEX_RUNNER} worktree prompt.md 42",
        f"> {CODEX_RUNNER} worktree prompt.md 42",
        f"cd wt && {CODEX_RUNNER} worktree prompt.md 42",
        f"true; {CODEX_RUNNER} worktree prompt.md 42",
        f"env {CODEX_RUNNER} worktree prompt.md 42",
        f"exec {CODEX_RUNNER} worktree prompt.md 42",
        f"command {CODEX_RUNNER} worktree prompt.md 42",
        f"timeout 10 {CODEX_RUNNER} worktree prompt.md 42",
        f"nohup {CODEX_RUNNER} worktree prompt.md 42",
        f"bash -x {CODEX_RUNNER} worktree prompt.md 42",
        f"sh -c '{CODEX_RUNNER} worktree prompt.md 42'",
        f"sudo {CODEX_RUNNER} worktree prompt.md 42",
        f"Run `{CODEX_RUNNER} worktree prompt.md 42` now.",
        f"( {CODEX_RUNNER} worktree prompt.md 42 )",
        f"{{ {CODEX_RUNNER} worktree prompt.md 42; }}",
        f"if true; then {CODEX_RUNNER} worktree prompt.md 42; fi",
        f"! {CODEX_RUNNER} worktree prompt.md 42",
        f"time {CODEX_RUNNER} worktree prompt.md 42",
        f". {CODEX_RUNNER} worktree prompt.md 42",
        f"source {CODEX_RUNNER} worktree prompt.md 42",
        f"nice {CODEX_RUNNER} worktree prompt.md 42",
        f"setsid {CODEX_RUNNER} worktree prompt.md 42",
        f"xargs {CODEX_RUNNER} worktree prompt.md 42",
        f"- [ ] {CODEX_RUNNER} worktree prompt.md 42",
        f"**Run:** {CODEX_RUNNER} worktree prompt.md 42",
    ],
    ids=[
        "absolute", "bash-prefix", "list-item", "indented", "list-code-span",
        "numbered-list", "assignment", "quoted-path", "shell-prompt", "blockquote",
        "and-list", "semicolon", "env", "exec", "command", "timeout", "nohup",
        "shell-flag", "shell-command", "sudo",
        "inline-span", "subshell", "group", "conditional", "negation", "time",
        "dot", "source", "nice", "setsid", "xargs", "task-list", "bold-label",
    ],
)
def test_codex_gate_refuses_runner_command_spellings(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    heading, delegate, _ = DRIVERS["codex"]
    stop = "**STOP HERE."
    original = LEGACY_CODEX_APPROVAL
    mutant = original.replace(stop, f"{command}\n\n{stop}", 1)
    assert command not in original.splitlines()
    assert mutant.index(heading) < mutant.index(command) < mutant.index(stop) < mutant.index(delegate)
    monkeypatch.setattr(__name__ + "._driver", lambda _family: mutant)

    with pytest.raises(AssertionError, match="installed runner command before approval"):
        test_gate_sits_between_the_plan_report_and_the_delegation("codex")


@pytest.mark.parametrize("reference", [
    f"The managed runner is `{CODEX_RUNNER}`.",
    f"**Run:** `{CODEX_RUNNER}`",
    f"printf '%s\\n' '{CODEX_RUNNER} worktree prompt.md 42; {CODEX_RUNNER}'",
    f"printf '%s\\n' ';' {CODEX_RUNNER}",
    f"true # ; {CODEX_RUNNER} worktree prompt.md 42",
    f"command -v {CODEX_RUNNER}",
    f"ls -l '{CODEX_RUNNER}'",
])
def test_codex_gate_accepts_runner_references(monkeypatch: pytest.MonkeyPatch, reference: str) -> None:
    original = LEGACY_CODEX_APPROVAL
    stop = "**STOP HERE."
    mutant = original.replace(stop, f"{reference}\n\n{stop}", 1)
    assert mutant != original
    monkeypatch.setattr(__name__ + "._driver", lambda _family: mutant)
    test_gate_sits_between_the_plan_report_and_the_delegation("codex")


@pytest.mark.parametrize("family", shipping_drivers(ROOT), ids=shipping_drivers(ROOT))
def test_gate_halts_rather_than_merely_announcing(family: str) -> None:
    gate_heading, delegate_heading, cli = DRIVERS[family]
    section = _section(_driver(family), gate_heading, delegate_heading)

    assert "STOP HERE" in section, f"{family}: the gate must say STOP, not describe a boundary"
    assert "ends the turn" in section, f"{family}: the gate must end the turn, not continue"
    assert "WAIT" in section, f"{family}: the gate must wait for the reviewer"
    assert cli in section, (
        f"{family}: the gate must name {cli!r} as the thing it withholds - a halt that does "
        "not name what it is stopping is advice, not a gate"
    )
    for verdict in ("approve", "revise", "abandon"):
        assert f"**{verdict}**" in section, f"{family}: the gate must offer the {verdict!r} verdict"


@pytest.mark.parametrize("family", shipping_drivers(ROOT), ids=shipping_drivers(ROOT))
def test_the_plan_report_no_longer_promises_to_proceed(family: str) -> None:
    gate_heading = DRIVERS[family][0]
    text = _driver(family)
    lines = text.splitlines()
    gate = next(i for i, line in enumerate(lines) if line.startswith(gate_heading))
    before_gate = "\n".join(lines[:gate])

    # codex/auto.md's Step 2 report template used to end "Proceeding to Codex
    # execution..." - the single line that most made a report look like consent.
    assert not re.search(r"Proceeding to \w+ execution", before_gate), (
        f"{family}/auto.md: nothing before the approval gate may announce that execution "
        "is about to proceed (issue #774)"
    )


@pytest.mark.parametrize("family", shipping_drivers(ROOT), ids=shipping_drivers(ROOT))
@pytest.mark.parametrize("token", BYPASS_TOKENS)
def test_the_gate_has_no_bypass(family: str, token: str) -> None:
    """Issue #784: this gate holds to the same standard as `/flow:auto`'s.

    #774 shipped these gates with an invoker-typed `--yes`, which was the right
    call at the time - a flag the caller chooses is strictly better than the
    trailer channel it declined to propagate. #775 then established that
    invoker-typed is not the bar: a flag is passed BEFORE the Step 2 plan report
    exists, so it is standing consent to whatever plan the run later produces
    rather than an approval of the plan. That argument is not specific to ELI5,
    and leaving it applied to only one of four gates in this repo was a split
    standard, not a design.

    Naming a removed channel is still allowed - both are named on purpose, so a
    future editor reinstates one deliberately rather than by accident - so this
    reuses the grant/refusal guard from the ELI5 pin rather than a second
    implementation of it.
    """
    text = _driver(family)
    for block in _blocks(text):
        if token not in block:
            continue
        grant = GRANT.search(block)
        assert not grant, (
            f"{family}/auto.md: '{token}' is described as working ({grant.group(0)!r}) - that is "
            f"a live bypass of the Step 3/8 gate (issue #784):\n\n{block}"
        )
        assert REFUSAL.search(block), (
            f"{family}/auto.md: '{token}' appears in a block that does not refuse it, so it "
            f"reads as a live bypass of the Step 3/8 gate (issue #784):\n\n{block}"
        )


@pytest.mark.parametrize("family", shipping_drivers(ROOT), ids=shipping_drivers(ROOT))
def test_the_trailer_bypass_was_never_propagated_here(family: str) -> None:
    text = _driver(family)

    lowered = text.casefold()
    refused = "never read" in lowered or "no trailer-based" in lowered
    assert not TRAILER_BYPASS.search(text) or refused, (
        f"{family}/auto.md: a trailer bypass would let the issue filer approve on the "
        "invoker's behalf (the #775 hazard) - do not propagate it here"
    )


@pytest.mark.parametrize("family", shipping_drivers(ROOT), ids=shipping_drivers(ROOT))
def test_no_auto_approved_outcome_in_the_report_line(family: str) -> None:
    """A producible `auto-approved` value means a reachable bypass (issue #784)."""
    report = [
        line for line in _driver(family).splitlines() if line.startswith("Report: `Step 3/8: Approve")
    ]
    assert len(report) == 1, f"{family}/auto.md: expected exactly one Step 3/8 report line"
    assert "auto-approved" not in report[0], (
        f"{family}/auto.md: the Step 3/8 report line still offers an auto-approved outcome: {report[0]}"
    )


@pytest.mark.parametrize("family", shipping_drivers(ROOT), ids=shipping_drivers(ROOT))
def test_step_numbering_is_internally_consistent(family: str) -> None:
    text = _driver(family)

    # The renumber to 8 must be total: a leftover /7 means some report line still
    # tells the user a step count the driver no longer has.
    assert "/7:" not in text, f"{family}/auto.md: leftover 7-step reference after the #774 renumber"
    for step in range(1, 9):
        assert f"Step {step}/8" in text, f"{family}/auto.md: no report line for Step {step}/8"


def test_flow_auto_still_pauses_at_its_own_gate() -> None:
    # The parity claim these drivers now make is only true while flow:auto's gate
    # exists; if it is ever removed, this pin must fail rather than quietly rot.
    text = (COMMANDS / "flow" / "auto.md").read_text(encoding="utf-8")

    assert "pause and wait for reviewer approval" in text
    assert "Step 3/7: ELI5" in text
