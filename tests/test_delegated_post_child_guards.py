"""The parent checks child edits before its first checkpoint and shipping commit."""

import re
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

from lib.delegated_enrollment import shipping_drivers

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests/fixtures/delegated-post-child"
WORKTREE = "~/.claude/scripts/flow-worktree-guard.sh --strict"
IGNORED = "~/.claude/scripts/check-ignored-additions.sh"
CHECKPOINT = "Commit the implementation checkpoint"
SHIP = "Commit the changes"
FIX_RETURN = "Child returned; parent checks before reading the fix payload."
MANAGED_AUTO = "~/.claude/scripts/codex-auto-run.sh "
PAYLOAD_CHECK = "~/.claude/scripts/delegated-run-check.sh"


def active_steps(document: str) -> dict[int, str]:
    """Read active Markdown sections, keeping code/prose order and dropping comments."""
    steps: dict[int, list[str]] = {}
    current = None
    tokens = MarkdownIt("commonmark").parse(document)
    for i, token in enumerate(tokens):
        if token.type == "heading_open" and token.tag == "h3":
            title = tokens[i + 1].content
            current = next((n for n in (4, 5, 6, 7) if title.startswith(f"Step {n}:")), None)
            if current is not None:
                steps[current] = []
        if current is None:
            continue
        if token.type == "inline":
            steps[current].append("".join(child.content for child in token.children or []
                                          if child.type in {"text", "code_inline"}))
        elif token.type == "fence" and token.info == "bash":
            code = "\n".join(line.strip() for line in token.content.splitlines()
                             if not line.lstrip().startswith("#"))
            steps[current].append("\0\n" + code + "\n\0")  # Separate tool calls cannot share $?.
    return {n: "\n".join(lines) for n, lines in steps.items()}


def _managed_call_precedes_payload(section: str) -> bool:
    return bool(re.search(r"(?m)^" + re.escape(MANAGED_AUTO), section)
                and PAYLOAD_CHECK in section
                and section.index(MANAGED_AUTO) < section.index(PAYLOAD_CHECK))


def guard_contract(document: str, *, managed: bool = False) -> bool:
    steps = active_steps(document)
    initial = steps.get(4, "")
    capture = re.search(r"(?m)^(?:CODEX|QWEN|GEMMA)_EXIT=\$\?\n", initial)
    if managed:
        if not _managed_call_precedes_payload(initial):
            return False
    elif capture is None or not initial[capture.end():].startswith(WORKTREE + "\n"):
        return False
    for number, boundary in ((5, CHECKPOINT), (6, "Re-run quality gates"), (7, SHIP)):
        section = steps.get(number, "")
        if managed and number == 6:
            if not _managed_call_precedes_payload(section) or section.index(PAYLOAD_CHECK) >= section.index(boundary):
                return False
            continue
        if WORKTREE not in section or boundary not in section:
            return False
        if section.index(WORKTREE) >= section.index(boundary):
            return False
        guard = re.search(re.escape(WORKTREE) + r"\ncase \$\? in\n([^\0]*?)\nesac", section, re.DOTALL)
        if guard is None:
            return False
        if number == 5 and not managed and (capture is None or not initial[capture.end():].startswith(guard[0])):
            return False
        if '3) echo "STOP: leaked edits; inspect and attribute before reverting main"; exit 3 ;;' not in guard[1]:
            return False
        if '4|5) echo "Report the guard verdict above; no clean-main claim" ;;' not in guard[1]:
            return False
        if number == 6:
            if FIX_RETURN not in section or section.index(FIX_RETURN) > section.index(WORKTREE):
                return False
            if "_FIX_EXIT=$?" not in section or section.index("_FIX_EXIT=$?") > section.index(WORKTREE):
                return False
            payload = "~/.claude/scripts/delegated-run-check.sh"
            if payload not in section or section.index(payload) < section.index(WORKTREE):
                return False
            if "tail -40" in section and section.index("tail -40") < section.index(WORKTREE):
                return False
        else:
            if IGNORED not in section or section.index(IGNORED) >= section.index(boundary):
                return False
            ignored = re.search(re.escape(IGNORED) + r"\ncase \$\? in\n([^\0]*?)\nesac", section, re.DOTALL)
            if (ignored is None
                    or '3) echo "STOP: inspect ignored additions before committing"; exit 3 ;;' not in ignored[1]):
                return False
    return True


@pytest.mark.parametrize("driver", shipping_drivers(ROOT))
def test_actual_render_checks_each_child_and_precommit_boundary(driver: str) -> None:
    document = (ROOT / f".claude/commands/{driver}/auto.md").read_text()
    assert guard_contract(document, managed=driver == "codex"), f"{driver}: post-child/precommit guard missing or late"


@pytest.mark.parametrize(
    "case", ("good", "missing-call", "after-first-commit", "overwritten-status", "overwritten-ignored-status",
             "split-worktree-fence", "split-ignored-fence"),
)
def test_committed_placement_cases(case: str) -> None:
    document = (CASES / f"{case}.md").read_text()
    if case in {"split-worktree-fence", "split-ignored-fence"}:
        command = WORKTREE if case == "split-worktree-fence" else IGNORED
        assert command + "\n```\n\n```bash\ncase $?" in document
    elif case == "missing-call":
        assert WORKTREE not in active_steps(document)[5]
    elif case == "overwritten-ignored-status":
        assert IGNORED + "\necho done\ncase $?" in document
    elif case == "overwritten-status":
        assert WORKTREE + "\necho done\ncase $?" in document
    elif case == "after-first-commit":
        step = active_steps(document)[5]
        assert step.index(CHECKPOINT) < step.index(WORKTREE)
    assert guard_contract(document) is (case == "good")


def test_commented_calls_do_not_establish_guards() -> None:
    good = (CASES / "good.md").read_text()
    assert guard_contract(good)
    assert not guard_contract(good.replace(WORKTREE, "# " + WORKTREE))


@pytest.mark.parametrize("driver", ("qwen", "gemma"))
def test_initial_child_boundary_precedes_payload(driver: str) -> None:
    document = (ROOT / f".claude/commands/{driver}/auto.md").read_text()
    initial = active_steps(document)[4]
    capture = re.search(r"(?m)^(?:CODEX|QWEN|GEMMA)_EXIT=\$\?\n", initial)
    assert capture is not None
    assert initial[capture.end():].startswith(WORKTREE + "\n")


def test_initial_guard_blocks_are_identical() -> None:
    blocks = []
    for driver in ("qwen", "gemma"):
        text = (ROOT / f".claude/commands/{driver}/auto.md").read_text()
        initial = active_steps(text)[4]
        match = re.search(re.escape(WORKTREE) + r"\ncase \$\? in\n[^\0]*?\nesac", initial, re.DOTALL)
        assert match is not None
        blocks.append(match[0])
    assert blocks[0] == blocks[1]


def test_managed_retry_must_reach_the_runner_before_payload() -> None:
    # Build a minimal managed-run example from the independent shipping guard
    # fixture. The managed runner owns its child guard before payload evaluation.
    text = (CASES / "good.md").read_text(encoding="utf-8")
    steps = re.split(r"(?m)(?=^### Step [4567]:)", text)
    managed = []
    for step in steps:
        if step.startswith(("### Step 4:", "### Step 6:")):
            title = step.splitlines()[0]
            prompt = "fix-prompt.md" if title.startswith("### Step 6:") else "prompt.md"
            step = (
                f"{title}\n```bash\n{MANAGED_AUTO}/path/to/worktree /path/to/{prompt} 42\n"
                f"{PAYLOAD_CHECK} fixture.jsonl\n```\nRe-run quality gates\n"
            )
        managed.append(step)
    good = "".join(managed)
    assert guard_contract(good, managed=True)
    missing = good.replace(MANAGED_AUTO + "/path/to/worktree /path/to/fix-prompt.md", "true")
    assert missing != good
    assert not guard_contract(missing, managed=True)
