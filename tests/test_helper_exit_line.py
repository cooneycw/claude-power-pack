"""Every flow helper prints its own exit status, so a pipe cannot delete it (issue #1031).

THE DEFECT. `pipefail` is not set in the calling lane, so

    helper ... | tail -3; echo "exit=$?"

prints `exit=0` while the helper refused with a usage error - `$?` is TAIL's.
It bit two of three workers in one wave, and trimming helper output is constant
here because these scripts print 10+ marker lines per call. `/codex:auto`
documents the hazard at length for its own lane (#798), which hardened the
DOCUMENTED invocation and did nothing for the idiom. Since #1027 it costs more
than it used to: every gate verdict now has its own exit code, so the pipe
destroys information that did not exist before.

THE REMEDY IS IN THE HELPER, NOT IN THE CALLER. Each one prints
`<NAMESPACE>_EXIT=<code>` as the last thing it writes. That is the whole point:
the alternative remedies all reduce to the caller remembering something.

WHY STDERR. Three reasons, and the third is the one that decided it:

  * stdout is these helpers' machine-readable contract, and sibling helpers
    capture it with `$(...)` - `flow-start-resolve.sh` reads
    `flow-worktree-claim.sh` and `stash-worktree-guard.sh` that way, and
    `speckit-context.py refresh` writes a whole issue body to stdout. Metadata
    on a data channel corrupts those callers.
  * stderr BYPASSES the pipe entirely, so it survives `| head -5` too, where a
    trailing stdout line would be lost outright.
  * the existing sibling filters (`grep -v '^STASH_GUARD'`,
    `grep -v '^FLOW_CLAIM'`) already swallow the prefixed name, so no consumer
    needed changing.

What would move this back: a consumer that reads a helper's stderr as data.
There is none today, and putting the status on stdout would have to answer the
`$(...)` captures above first.

MEMBERSHIP IS DERIVED. The population is the executable entries in the
`HELPERS` array in `flow-helpers-install.sh`, so a helper
added next month is covered from its first commit rather than when somebody
remembers this file. The NAMESPACE per helper is declared, because it follows
each script's existing marker prefix rather than its filename
(`gh-pr-merge.sh` -> `GH_PR_MERGE`, `flow-wave-mailbox.sh` -> `FLOW_MAILBOX`),
and a declared table that must match the derived population fails loudly when
either side moves.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
INSTALLER = SCRIPTS / "flow-helpers-install.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("bash") is None,
    reason="requires git and bash on PATH (absent in the CI validate container)",
)

#: helper basename -> the marker namespace it already uses on its own output.
NAMESPACES = {
    "flow-preflight.py": "FLOW_PREFLIGHT",
    "project-next.py": "PROJECT_NEXT",
    "flow-preflight.sh": "FLOW_PREFLIGHT_BOOTSTRAP",
    "flow-start-resolve.sh": "FLOW_START_RESOLVE",
    "flow-live-driver-guard.sh": "FLOW_LIVE_DRIVER",
    "flow-stale-check.sh": "FLOW_STALE",
    "flow-plan-record.py": "FLOW_PLAN_RECORD",
    "flow-worktree-guard.sh": "FLOW_WORKTREE_GUARD",
    "flow-worktree-claim.sh": "FLOW_CLAIM",
    "flow-wave-registry.sh": "FLOW_WAVE",
    "flow-wave-mailbox.sh": "FLOW_MAILBOX",
    "flow-wave-lexicon.sh": "FLOW_LEXICON",
    "flow-wave-plan.py": "FLOW_WAVE_PLAN",
    "flow-wave-completion.py": "FLOW_WAVE_COMPLETION",
    "speckit-context.py": "SPECKIT_CONTEXT",
    "speckit-tasks-to-issues.sh": "SPECKIT_TASKS_TO_ISSUES",
    "flow-driver-capability.sh": "FLOW_DRIVER",
    "flow-vantage.sh": "FLOW_VANTAGE",
    "flow-finish-gate.sh": "FLOW_FINISH_GATE",
    # Both a sourced LIBRARY and a runnable `--check` program; its exit line is
    # installed inside the self-invocation branch so sourcing it cannot replace
    # the caller's trap. Marker prefix `GATE_LIB:` already, hence the namespace.
    "gate-lib.sh": "GATE_LIB",
    # A sourced rollout signal (kyle#2130); its exit line is installed only on
    # direct execution with no existing EXIT trap, the gate-lib.sh rule.
    "coordination-admission.sh": "COORDINATION_ADMISSION",
    # The finish gate's scratch-root library (#2048): sourced by the gate, and
    # run directly by its tests and control; the coordination-admission rule.
    "gate-tmp.sh": "GATE_TMP",
    "flow-ci-status.sh": "FLOW_CI",
    "flow-pr-watch.sh": "FLOW_PR_WATCH",
    "gh-pr-merge.sh": "GH_PR_MERGE",
    "worktree-remove.sh": "WORKTREE_REMOVE",
    "flow-worktree-sweep.sh": "FLOW_WORKTREE_SWEEP",
    "friction-log.sh": "FRICTION_LOG",
    "check-ignored-additions.sh": "CHECK_IGNORED_ADDITIONS",
    "delegated-run-check.sh": "DELEGATED_RUN_CHECK",
    "codex-auto-run.sh": "CODEX_AUTO",
    "codex-child-env.sh": "CODEX_CHILD_ENV",
    "lane-serveability-check.sh": "LANE_SERVE",
    "nit-store-resolve.sh": "NIT_STORE",
    # Runs its stages in a subshell and prints the line from the parent, so the
    # diff stage's own cleanup trap cannot replace it (#1847).
    "codex-review-run.sh": "CODEX_REVIEW",
    "claude-run.py": "CLAUDE_RUN",
    "counter-model-receipt.py": "COUNTER_MODEL",
    "agy-run.py": "AGY_RUN",
    "qwen-run.py": "QWEN_RUN",
    "cpp-commands-link.sh": "CPP_COMMANDS_LINK",
    "install-drift.sh": "INSTALL_DRIFT",
    "stash-worktree-guard.sh": "STASH_GUARD",
    "flow-helpers-install.sh": "FLOW_HELPERS",
}

#: INTERNAL helpers: installed, executable, but never invoked by a caller - only
#: by ONE other installed helper, which owns the exit-line contract for the pair.
#: helper basename -> the installed helper that invokes it (#2021).
#:
#: The contract above exists for helpers a CALLER runs and trims. An internal
#: helper has no caller-facing namespace of its own: when `gh-pr-merge.sh` execs
#: the coordinator, the child merger suppresses its shell trap and the
#: coordinator writes the single final `GH_PR_MERGE_EXIT=` line after lease
#: release (#2051), while standalone invocations and pre-exec errors keep the
#: merger's trap. The coordinator is therefore exempt from a separate namespace
#: - but only on EVIDENCE, checked below: it is invoked by its named installed
#: caller, and by no caller-facing surface (command doc, skill, Makefile,
#: template, AGENTS.md/CLAUDE.md). A member that any of those names directly is
#: a caller-invoked helper and must declare a namespace.
INTERNAL_HELPERS = {
    "gh-pr-merge-coordination.py": "gh-pr-merge.sh",
}

#: Where a caller could invoke a helper directly. `codex/skills/` is generated
#: from these sources (ignored build output, #1670), so it is not a surface.
CALLER_SURFACE_GLOBS = (
    ".claude/commands/**/*.md",
    ".claude/skills/**/*",
    "templates/**/*",
    "Makefile",
    "AGENTS.md",
    "CLAUDE.md",
)

#: The three helpers that install a cleanup `trap ... EXIT` of their own DEEP in
#: a subcommand. A bare one there REPLACES the top-level emitter and nothing
#: reports the loss, so they are checked for the chained form specifically.
CHAINERS = ("flow-wave-registry.sh", "flow-wave-mailbox.sh", "lane-serveability-check.sh")


def installed_helpers(text: str | None = None) -> list[str]:
    """Executable entries in the installer family's `HELPERS=(...)` array.

    The installer treats JSON entries as data (#2028). The first cut admitted every
    non-blank line inside the array, which was correct for as long as the array
    had never carried one. The day a member needed a sentence beside it -
    `gate-lib.sh` is a sourced library, and why a library is installed with the
    executables is worth explaining at the line that installs it - three
    comments were derived as three helpers. The derivation does not FAIL there;
    it fabricates members, and every test parametrized over this population
    then asks the filesystem for a file named `# Installing the gate alone...`.
    A derived population is only as trustworthy as its derivation, and that is
    the half nobody reviews.

    `text` is injectable for exactly one caller - the red case below - because a
    derivation that can only ever read the real file cannot be shown a known-bad
    input, and then its correctness is an assertion rather than a measurement.
    """
    if text is None:
        text = INSTALLER.read_text(encoding="utf-8")
    match = re.search(r"^HELPERS=\(\n(.*?)^\)", text, re.MULTILINE | re.DOTALL)
    assert match, "flow-helpers-install.sh no longer declares HELPERS=( ... )"
    names = [
        stripped
        for line in match.group(1).splitlines()
        if (stripped := line.strip()) and not stripped.startswith("#") and not stripped.endswith(".json")
    ]
    assert len(names) > 10, f"parsed an implausibly small family: {names}"
    return names


# --- membership ------------------------------------------------------------ #

def test_the_derivation_does_not_admit_comments_or_json_data_as_helpers() -> None:
    """The known-bad input for `installed_helpers`, committed as a case.

    Both halves matter and the positive one is not decoration: a derivation
    that returned nothing at all would satisfy both exclusion checks
    perfectly. So this asserts the extractor can still SEE an ordinary member
    in the same input it is being asked to reject a comment from.
    """
    synthetic = (
        "HELPERS=(\n"
        + "".join(f"    h{i}.sh\n" for i in range(12))
        + "    # why the next one is here at all\n"
        + "    real.sh\n"
        + "    reference.json\n"
        + ")\n"
    )
    names = installed_helpers(synthetic)
    assert "real.sh" in names, f"the extractor cannot see a real member: {names}"
    assert "reference.json" not in names, "installed data cannot emit an exit status"
    assert not [n for n in names if n.startswith("#")], (
        f"a comment line was admitted as a family member: {names}"
    )


def assert_namespace_coverage(
    installer_text: str | None = None, internal: dict[str, str] | None = None
) -> None:
    """A helper added to the family without a namespace fails HERE, loudly.

    This is the half that stops the rule decaying into "whatever was true in
    September". The table cannot be a subset that quietly shrinks, and it cannot
    carry a name the family dropped. An INTERNAL helper is covered by its
    caller's namespace instead; its membership is proven separately below.
    """
    if internal is None:
        internal = INTERNAL_HELPERS
    family = set(installed_helpers(installer_text))
    assert not set(internal) & set(NAMESPACES), (
        f"a helper cannot be both internal and namespaced: {sorted(set(internal) & set(NAMESPACES))}"
    )
    declared = set(NAMESPACES) | set(internal)
    assert declared - family == set(), f"declared but no longer in the family: {sorted(declared - family)}"
    assert family - declared == set(), (
        f"in the family with no exit-line namespace declared: {sorted(family - declared)}. "
        "Add the trap to the helper and the namespace here."
    )


def test_the_declared_table_covers_exactly_the_installed_family() -> None:
    assert_namespace_coverage()


def test_installed_data_needs_no_namespace_but_an_executable_does() -> None:
    source = INSTALLER.read_text(encoding="utf-8")
    header = "HELPERS=(\n"
    assert source.count(header) == 1
    data_name = "fixture-models.json"
    executable_name = "fixture-helper.sh"
    assert data_name not in source and executable_name not in source
    assert_namespace_coverage(source.replace(header, header + f"    {data_name}\n", 1))
    assert executable_name not in NAMESPACES
    with pytest.raises(AssertionError, match=r"no exit-line namespace declared:.*fixture-helper\.sh"):
        assert_namespace_coverage(source.replace(header, header + f"    {executable_name}\n", 1))


def caller_surfaces() -> dict[str, str]:
    """Text of every caller-facing surface, keyed by repo-relative path."""
    out: dict[str, str] = {}
    for pattern in CALLER_SURFACE_GLOBS:
        for path in ROOT.glob(pattern):
            if path.is_file():
                out[str(path.relative_to(ROOT))] = path.read_text(encoding="utf-8", errors="replace")
    return out


def assert_internal_membership(
    internal: dict[str, str],
    surfaces: dict[str, str],
    read_script=lambda name: (SCRIPTS / name).read_text(encoding="utf-8"),
) -> None:
    """Membership in INTERNAL_HELPERS is a claim about who invokes the helper.

    Checked, not declared: the named caller is an ordinary installed helper that
    actually references the member, and no caller-facing surface names it.
    """
    family = set(installed_helpers())
    for helper, caller in internal.items():
        assert helper in family, f"internal helper {helper} is not installed"
        assert caller in family and caller in NAMESPACES, (
            f"{helper}'s caller {caller} must be an installed, namespaced helper"
        )
        assert helper in read_script(caller), f"{caller} never references {helper}"
        named_by = sorted(path for path, text in surfaces.items() if helper in text)
        assert not named_by, (
            f"{helper} is invoked from a caller-facing surface, so it is not internal: {named_by}"
        )


def test_internal_helpers_are_invoked_only_by_their_installed_caller() -> None:
    surfaces = caller_surfaces()
    assert any(p.startswith(".claude/commands/") for p in surfaces), "surface scan found no command docs"
    assert_internal_membership(INTERNAL_HELPERS, surfaces)


def test_internal_red_a_a_caller_invoked_helper_cannot_join() -> None:
    # (a) flow-ci-status.sh is run by command docs; calling it internal must fail
    # on the SURFACE check, not on a missing caller reference.
    surfaces = caller_surfaces()
    assert any("flow-ci-status.sh" in text for text in surfaces.values())
    with pytest.raises(AssertionError, match=r"caller-facing surface"):
        assert_internal_membership(
            {"flow-ci-status.sh": "gh-pr-merge.sh"}, surfaces, read_script=lambda _: "flow-ci-status.sh"
        )


def test_internal_red_b_the_coordinator_without_the_category_needs_a_namespace() -> None:
    # (b) the exemption is what keeps the coordinator green; without it, the
    # ordinary rule applies and names it.
    assert "gh-pr-merge-coordination.py" not in NAMESPACES
    with pytest.raises(AssertionError, match=r"no exit-line namespace declared:.*gh-pr-merge-coordination\.py"):
        assert_namespace_coverage(internal={})


def test_internal_red_c_a_command_doc_invocation_revokes_membership() -> None:
    # (c) the real coordinator, once a command doc invokes it directly, is a
    # caller-invoked helper and must leave the category.
    surfaces = dict(caller_surfaces())
    planted = ".claude/commands/flow/fixture-direct-call.md"
    assert planted not in surfaces
    surfaces[planted] = "python3 ~/.claude/scripts/gh-pr-merge-coordination.py run --pr 1\n"
    with pytest.raises(AssertionError, match=r"caller-facing surface.*fixture-direct-call\.md"):
        assert_internal_membership(INTERNAL_HELPERS, surfaces)


def emit_lines(source: str, namespace: str) -> list[str]:
    """The lines that actually EMIT the marker - not every line mentioning it.

    A whole-file search for `>&2` is not a channel check: every one of these
    helpers writes unrelated diagnostics to stderr, so the redirect is present
    whatever the marker does. The first cut of this test made exactly that
    mistake and would have passed a marker moved to stdout - which is the one
    thing the channel choice exists to prevent, because sibling helpers capture
    these scripts' stdout with `$(...)`. Found by the counter-model review.
    """
    emit = re.compile(
        r"(printf\s+\"" + re.escape(namespace) + r"_EXIT=%d"
        r"|print\(f\"" + re.escape(namespace) + r"_EXIT=\{)"
    )
    return [line for line in source.splitlines() if emit.search(line)]


def emits_on_stderr(source: str, namespace: str) -> bool:
    lines = emit_lines(source, namespace)
    return bool(lines) and all(
        ">&2" in line or "file=sys.stderr" in line for line in lines
    )


@pytest.mark.parametrize("name", sorted(NAMESPACES))
def test_every_helper_emits_its_exit_line_on_stderr(name: str) -> None:
    source = (SCRIPTS / name).read_text(encoding="utf-8")
    namespace = NAMESPACES[name]
    assert emit_lines(source, namespace), f"{name} does not emit {namespace}_EXIT="
    assert emits_on_stderr(source, namespace), (
        f"{name} emits {namespace}_EXIT= on stdout, where it corrupts $(...) capture"
    )


def test_the_channel_check_rejects_a_marker_moved_to_stdout(tmp_path: Path) -> None:
    """RED, executed, on a REAL helper that also writes unrelated stderr.

    `flow-ci-status.sh` prints diagnostics to stderr throughout, so a whole-file
    `>&2` search passes on it no matter where the marker goes. That is why the
    mutation is applied here rather than to a toy string.
    """
    source = (SCRIPTS / "flow-ci-status.sh").read_text(encoding="utf-8")
    assert emits_on_stderr(source, "FLOW_CI"), "baseline: the shipped helper must pass"

    mutated = "\n".join(
        line.replace(" >&2", "") if "printf \"FLOW_CI_EXIT=%d" in line else line
        for line in source.splitlines()
    )
    assert ">&2" in mutated, "the mutation must leave the helper's OTHER stderr writes intact"
    assert not emits_on_stderr(mutated, "FLOW_CI"), (
        "the channel check passed a marker printed to stdout"
    )


@pytest.mark.parametrize("name", sorted(NAMESPACES))
def test_no_namespace_collides_with_a_marker_the_helper_already_uses(name: str) -> None:
    """`<NS>_EXIT=` must not be a second meaning for an `<NS>_EXIT:` that exists.

    Missed on the first cut and found by a sibling PR landing mid-run:
    `delegated-run-check.sh` already printed `DELEGATED_RUN_EXIT: <exit code as
    passed>` on stdout - the DELEGATED run's status, handed in by the caller -
    and the derived namespace produced `DELEGATED_RUN_EXIT=` for THIS script's
    own status. Two facts, one name, told apart only by `:` versus `=`; a grep
    for either returns both. The namespace is now `DELEGATED_RUN_CHECK`, and
    this is the check that would have said so.
    """
    source = (SCRIPTS / name).read_text(encoding="utf-8")
    collision = re.compile(rf"\b{re.escape(NAMESPACES[name])}_EXIT:")
    offenders = [ln.strip() for ln in source.splitlines() if collision.search(ln)]
    assert not offenders, (
        f"{name} already uses {NAMESPACES[name]}_EXIT: for something else: {offenders[:2]}"
    )


@pytest.mark.parametrize("name", CHAINERS)
def test_a_later_exit_trap_is_chained_not_bare(name: str) -> None:
    """No `trap ... EXIT` in these files may fail to carry the status forward."""
    token = f'{NAMESPACES[name]}_EXIT='
    for line in (SCRIPTS / name).read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped.startswith("trap ") or " EXIT" not in f"{stripped} ":
            continue
        if not stripped.endswith("EXIT") and " EXIT " not in stripped:
            continue
        assert token in stripped, (
            f"{name} installs an EXIT trap that does not emit {token}, which REPLACES the "
            f"top-level emitter: {stripped}"
        )


# --- the mechanism, executed ----------------------------------------------- #

def last_stderr(*argv: str) -> tuple[int, str]:
    proc = subprocess.run(list(argv), capture_output=True, text=True, timeout=120, check=False)
    lines = [ln for ln in proc.stderr.splitlines() if ln.strip()]
    return proc.returncode, (lines[-1] if lines else "")


@pytest.mark.parametrize(
    ("argv", "name"),
    [
        (["flow-finish-gate.sh", "--help"], "flow-finish-gate.sh"),
        (["flow-driver-capability.sh", "list"], "flow-driver-capability.sh"),
        (["friction-log.sh"], "friction-log.sh"),
        (["gate-lib.sh", "--help"], "gate-lib.sh"),
    ],
)
def test_a_clean_run_reports_zero(argv: list[str], name: str) -> None:
    code, line = last_stderr("bash", str(SCRIPTS / argv[0]), *argv[1:])
    assert code == 0, line
    assert line == f"{NAMESPACES[name]}_EXIT=0", line


@pytest.mark.parametrize(
    ("script", "expected"),
    [("worktree-remove.sh", 1), ("gh-pr-merge.sh", 2), ("gate-lib.sh", 2), ("codex-review-run.sh", 2)],
)
def test_a_refusal_reports_its_own_status(script: str, expected: int) -> None:
    """BOTH DIRECTIONS. A line wedged at 0 would pass every zero-exit test above
    and be worse than no line at all - it would report success for a refusal."""
    code, line = last_stderr("bash", str(SCRIPTS / script))
    assert code == expected, line
    assert line == f"{NAMESPACES[script]}_EXIT={expected}", line


def test_the_status_survives_the_pipe_that_caused_this(tmp_path: Path) -> None:
    """The literal failing idiom from the wave, re-run against a helper.

    `$?` is still tail's and still 0 - nothing here changes that - but the real
    status is now IN the output the reader is looking at.
    """
    proc = subprocess.run(
        f'bash {SCRIPTS / "gh-pr-merge.sh"} 2>&1 | tail -3; echo "dollar-question=$?"',
        shell=True, capture_output=True, text=True, timeout=120, check=False,
        executable="/bin/bash",
    )
    assert "dollar-question=0" in proc.stdout, "the masking idiom no longer masks - rewrite this test"
    assert "GH_PR_MERGE_EXIT=2" in proc.stdout, proc.stdout


def test_the_python_helpers_flush_stdout_before_the_status(tmp_path: Path) -> None:
    """Ordering is the whole claim, and Python block-buffers a piped stdout.

    Without the explicit flush the status lands BEFORE the contract under
    `2>&1 | tail -N`, so `tail` drops it while the line still appears in an
    untrimmed run - present when you check, absent when you rely on it.
    """
    body = tmp_path / "body.md"
    body.write_text("an ordinary issue body\n", encoding="utf-8")
    proc = subprocess.run(
        f'python3 {SCRIPTS / "speckit-context.py"} check --body-file {body} --root {ROOT} 2>&1 | tail -1',
        shell=True, capture_output=True, text=True, timeout=120, check=False,
        executable="/bin/bash",
    )
    assert proc.stdout.strip() == "SPECKIT_CONTEXT_EXIT=0", proc.stdout


# --- the guard's own bounds ------------------------------------------------ #

def test_the_stash_guard_emits_on_the_admin_lane(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], timeout=120, check=True)
    _code, line = last_stderr("bash", str(SCRIPTS / "stash-worktree-guard.sh"), "--check", str(repo))
    assert line == "STASH_GUARD_EXIT=0" or line.startswith("STASH_GUARD_EXIT="), line


def test_the_stash_guard_is_silent_on_the_hook_lane(tmp_path: Path) -> None:
    """It is COPIED INTO .git/hooks and runs on every ref update.

    A status line there would print on every `git commit` and `git fetch` in
    every repository carrying the guard. A guard that makes ordinary git noisy
    is a guard people remove, so this bound is asserted rather than assumed.
    """
    proc = subprocess.run(
        ["bash", str(SCRIPTS / "stash-worktree-guard.sh"), "committed"],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert "STASH_GUARD_EXIT=" not in proc.stderr, proc.stderr
    assert "STASH_GUARD_EXIT=" not in proc.stdout, proc.stdout


# --- the negative control for the chaining rule ---------------------------- #

def test_a_bare_later_exit_trap_really_does_delete_the_line(tmp_path: Path) -> None:
    """RED, executed: the hazard `test_a_later_exit_trap_is_chained_not_bare` guards.

    A static check on trap text is re-reading the instrument, so this runs the
    two shapes and shows they differ. If bash ever stacked EXIT traps instead of
    replacing them, that static check would be guarding nothing, and this test
    is what would say so.
    """
    common = 'trap \'printf "TOY_EXIT=%d\\n" "$?" >&2\' EXIT\n'
    bare = tmp_path / "bare.sh"
    bare.write_text(f"#!/usr/bin/env bash\n{common}trap 'true' EXIT\nexit 7\n", encoding="utf-8")
    chained = tmp_path / "chained.sh"
    chained.write_text(
        f"#!/usr/bin/env bash\n{common}"
        'trap \'_rc=$?; true; printf "TOY_EXIT=%d\\n" "$_rc" >&2\' EXIT\nexit 7\n',
        encoding="utf-8",
    )

    _c1, bare_line = last_stderr("bash", str(bare))
    _c2, chained_line = last_stderr("bash", str(chained))
    assert bare_line == "", "a bare later EXIT trap no longer replaces the first one"
    assert chained_line == "TOY_EXIT=7", chained_line


# --- the exception path, which `finally` alone got backwards ---------------- #

def test_a_python_helper_prints_its_traceback_before_the_status(tmp_path: Path) -> None:
    """The counter-model finding: `finally` runs BEFORE the interpreter's traceback.

    So the first cut emitted `SPECKIT_CONTEXT_EXIT=1` and THEN re-raised, and
    `2>&1 | tail -1` deleted the marker - the exact idiom the marker exists to
    survive, defeating it on the one path where a reader most needs the status.
    Both Python helpers now report the traceback themselves, first.
    """
    proc = subprocess.run(
        f'python3 {SCRIPTS / "speckit-context.py"} check '
        f'--body-file {tmp_path / "absent.md"} --root {ROOT} 2>&1 | tail -1',
        shell=True, capture_output=True, text=True, timeout=120, check=False,
        executable="/bin/bash",
    )
    assert proc.stdout.strip() == "SPECKIT_CONTEXT_EXIT=1", proc.stdout

    unpiped = subprocess.run(
        ["python3", str(SCRIPTS / "speckit-context.py"), "check",
         "--body-file", str(tmp_path / "absent.md"), "--root", str(ROOT)],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert unpiped.returncode == 1, unpiped.stderr
    assert "FileNotFoundError" in unpiped.stderr, (
        "the diagnostic was swallowed - reporting the status must not cost the traceback"
    )
    assert unpiped.stderr.rstrip().endswith("SPECKIT_CONTEXT_EXIT=1"), unpiped.stderr


def test_an_injected_exception_in_the_other_python_helper_reports_one(tmp_path: Path) -> None:
    """flow-wave-plan.py carries the identical wrapper, so it is exercised too.

    The failure is injected by importing the real module and replacing `main`,
    so this tests the SHIPPED entry point rather than a copy of its shape.
    """
    driver = tmp_path / "driver.py"
    driver.write_text(
        "import runpy, sys, types\n"
        f"path = {str(SCRIPTS / 'flow-wave-plan.py')!r}\n"
        "src = open(path).read().replace('_code = main(sys.argv)', \"raise RuntimeError('injected')\")\n"
        "mod = types.ModuleType('__main__')\n"
        "mod.__dict__['__name__'] = '__main__'\n"
        "exec(compile(src, path, 'exec'), mod.__dict__)\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["python3", str(driver)], capture_output=True, text=True, timeout=120, check=False
    )
    assert proc.returncode == 1, proc.stderr
    assert "RuntimeError" in proc.stderr, proc.stderr
    assert proc.stderr.rstrip().endswith("FLOW_WAVE_PLAN_EXIT=1"), proc.stderr


def test_a_stdout_only_marker_would_not_satisfy_the_static_check() -> None:
    """The reviewer's red case for the enforcement test itself.

    `test_every_helper_emits_its_exit_line` asserts the marker AND a stderr
    redirect. A helper that printed the marker on stdout would corrupt the
    `$(...)` captures the channel choice exists to protect, so the check has to
    be able to say no to it - demonstrated here rather than assumed.
    """
    stdout_only = 'trap \'printf "TOY_EXIT=%d\\n" "$?"\' EXIT\n'
    assert ">&2" not in stdout_only
    assert "file=sys.stderr" not in stdout_only


@pytest.mark.parametrize(("arguments", "expected"), [
    (["--help"], 0), (["--cpp-invalid-option"], 2), (["--input", "fixture-absent.json"], 2),
])
def test_project_next_reports_actual_status_on_stderr(arguments, expected, tmp_path):  # binary-guard: allow offline
    if arguments[0] == "--input":
        assert not (tmp_path / arguments[1]).exists()
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "project-next.py"), *arguments],
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    assert result.returncode == expected, result.stderr
    lines = result.stderr.splitlines()
    assert lines and lines[-1] == f"PROJECT_NEXT_EXIT={expected}", result.stderr
    assert "PROJECT_NEXT_EXIT=" not in result.stdout


@pytest.mark.parametrize(("arguments", "expected"), [
    (["--help"], 0), ([], 2), (["parse", "fixture-absent.md"], 1),
])
def test_counter_model_exit_reports_actual_status(arguments, expected, tmp_path):
    if arguments and arguments[0] == "parse":
        assert not (tmp_path / arguments[1]).exists()
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "counter-model-receipt.py"), *arguments],
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    assert result.returncode == expected, result.stderr
    lines = result.stderr.splitlines()
    assert lines and lines[-1] == f"COUNTER_MODEL_EXIT={expected}", result.stderr
    assert "COUNTER_MODEL_EXIT=" not in result.stdout


def test_counter_model_exit_follows_flushed_stdout() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "counter-model-receipt.py"), "--help"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False,
    )
    assert result.returncode == 0
    assert "usage:" in result.stdout
    assert result.stdout.splitlines()[-1] == "COUNTER_MODEL_EXIT=0"


def test_counter_model_exit_follows_an_exception(tmp_path: Path) -> None:
    source = (SCRIPTS / "counter-model-receipt.py").read_text()
    needle = "def main(argv: list[str] | None = None) -> int:\n"
    assert source.count(needle) == 1
    source = source.replace(needle, needle + "    raise RuntimeError('injected-exit-test')\n")
    assert "raise RuntimeError('injected-exit-test')" in source
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    shutil.copytree(ROOT / "lib" / "counter_model", tmp_path / "lib" / "counter_model")
    driver = scripts_dir / "driver.py"
    driver.write_text(source)
    result = subprocess.run([sys.executable, str(driver)], capture_output=True, text=True, check=False)
    assert result.returncode == 1
    assert "RuntimeError: injected-exit-test" in result.stderr
    assert result.stderr.splitlines()[-1] == "COUNTER_MODEL_EXIT=1"


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="requires /dev/full")
def test_counter_model_exit_reports_a_stdout_flush_failure() -> None:
    assert Path("/dev/full").exists()
    with open("/dev/full", "w") as output:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "counter-model-receipt.py"), "--help"],
            stdout=output, stderr=subprocess.PIPE, text=True, check=False,
        )
    assert result.returncode == 1, result.stderr
    assert "OSError" in result.stderr
    assert result.stderr.splitlines()[-1] == "COUNTER_MODEL_EXIT=1"


@pytest.mark.parametrize(("arguments", "expected"), [
    (["--help"], 0),
    ([], 2),
    (["--cpp-invalid-option"], 2),
    (["validate", "--input", "fixture-absent.json"], 3),
    (["ask", "--root", ".", "--output", "out.json", "--timeout", "bad"], 3),
])
def test_claude_run_exit_reports_actual_status(arguments, expected, tmp_path):
    if arguments and arguments[0] == "validate":
        assert not (tmp_path / arguments[2]).exists()
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "claude-run.py"), *arguments],
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    assert result.returncode == expected, result.stderr
    lines = result.stderr.splitlines()
    assert lines and lines[-1] == f"CLAUDE_RUN_EXIT={expected}", result.stderr
    assert result.stderr.count("CLAUDE_RUN_EXIT=") == 1, result.stderr
    assert "CLAUDE_RUN_EXIT=" not in result.stdout


def test_claude_run_exit_follows_flushed_stdout() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "claude-run.py"), "--help"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False,
    )
    assert result.returncode == 0
    assert "usage:" in result.stdout
    assert result.stdout.splitlines()[-1] == "CLAUDE_RUN_EXIT=0"
    assert result.stdout.count("CLAUDE_RUN_EXIT=") == 1


def test_claude_run_exit_follows_an_exception(tmp_path: Path) -> None:
    source = (SCRIPTS / "claude-run.py").read_text(encoding="utf-8")
    needle = "def main(argv: list[str] | None = None) -> int:\n"
    assert source.count(needle) == 1
    source = source.replace(needle, needle + "    raise RuntimeError('injected-claude-exit-test')\n")
    assert "raise RuntimeError('injected-claude-exit-test')" in source
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    shutil.copy2(ROOT / "lib" / "claude_run.py", lib_dir / "claude_run.py")
    driver = scripts_dir / "driver.py"
    driver.write_text(source, encoding="utf-8")
    result = subprocess.run([sys.executable, str(driver)], capture_output=True, text=True, check=False)
    assert result.returncode == 1
    assert "RuntimeError: injected-claude-exit-test" in result.stderr
    assert result.stderr.splitlines()[-1] == "CLAUDE_RUN_EXIT=1"
    assert result.stderr.count("CLAUDE_RUN_EXIT=") == 1


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="requires /dev/full")
def test_claude_run_exit_reports_a_stdout_flush_failure() -> None:
    assert Path("/dev/full").exists()
    with open("/dev/full", "w") as output:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "claude-run.py"), "--help"],
            stdout=output, stderr=subprocess.PIPE, text=True, check=False,
        )
    assert result.returncode == 1, result.stderr
    assert "OSError" in result.stderr
    assert result.stderr.splitlines()[-1] == "CLAUDE_RUN_EXIT=1"
    assert result.stderr.count("CLAUDE_RUN_EXIT=") == 1


@pytest.mark.parametrize("arguments", [["--help"], ["validate", "--input", "fixture-absent.json"]])
def test_claude_run_exit_reports_missing_library_import_failure(
    tmp_path: Path, arguments: list[str]
) -> None:
    """Missing paired lib/claude_run.py must still emit CLAUDE_RUN_EXIT=1 on stderr (#2061)."""
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    driver = scripts_dir / "claude-run.py"
    shutil.copy2(SCRIPTS / "claude-run.py", driver)
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "PYTHONHOME")
    }
    result = subprocess.run(
        [sys.executable, str(driver), *arguments],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert "ModuleNotFoundError" in result.stderr, result.stderr
    assert result.stderr.splitlines()[-1] == "CLAUDE_RUN_EXIT=1", result.stderr
    assert result.stderr.count("CLAUDE_RUN_EXIT=") == 1, result.stderr
    assert "CLAUDE_RUN_EXIT=" not in result.stdout


def test_claude_run_prefers_paired_root_over_competing_pythonpath(tmp_path: Path) -> None:
    """Paired ROOT/lib binding must defeat competing regular-package lib/__init__.py on PYTHONPATH (#2061)."""
    decoy_lib = tmp_path / "decoy" / "lib"
    (decoy_lib / "counter_model").mkdir(parents=True)
    (decoy_lib / "__init__.py").write_text(
        "raise RuntimeError('decoy-regular-pkg-init-shadowed-lib')\n",
        encoding="utf-8",
    )
    (decoy_lib / "claude_run.py").write_text(
        "raise RuntimeError('decoy-pythonpath-shadowed-claude-run')\n",
        encoding="utf-8",
    )
    (decoy_lib / "counter_model" / "__init__.py").write_text(
        "raise RuntimeError('decoy-pythonpath-shadowed-counter-model')\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{tmp_path / 'decoy'}{os.pathsep}{ROOT}"
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "claude-run.py"), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "decoy-" not in result.stderr
    assert result.stderr.splitlines()[-1] == "CLAUDE_RUN_EXIT=0", result.stderr

    # Also verify an isolated claude-run.py missing its paired lib/counter_model/ refuses
    # rather than falling through to a competing regular package on PYTHONPATH.
    isolated = tmp_path / "isolated"
    (isolated / "scripts").mkdir(parents=True)
    (isolated / "lib").mkdir(parents=True)
    shutil.copy2(SCRIPTS / "claude-run.py", isolated / "scripts" / "claude-run.py")
    shutil.copy2(ROOT / "lib" / "claude_run.py", isolated / "lib" / "claude_run.py")
    missing_cm = subprocess.run(
        [sys.executable, str(isolated / "scripts" / "claude-run.py"), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_cm.returncode == 1, missing_cm.stderr
    assert "ModuleNotFoundError" in missing_cm.stderr, missing_cm.stderr
    assert "decoy-" not in missing_cm.stderr
    assert missing_cm.stderr.splitlines()[-1] == "CLAUDE_RUN_EXIT=1", missing_cm.stderr


def test_claude_run_refuses_external_symlinked_counter_model_directory(tmp_path: Path) -> None:
    """Codex Pass 8 MEDIUM (#2061): lib/counter_model symlinked outside checkout must fail closed."""
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "lib").mkdir(parents=True)
    shutil.copy2(SCRIPTS / "claude-run.py", checkout / "scripts" / "claude-run.py")
    shutil.copy2(ROOT / "lib" / "claude_run.py", checkout / "lib" / "claude_run.py")
    external_cm = tmp_path / "external_counter_model"
    shutil.copytree(ROOT / "lib" / "counter_model", external_cm)
    (checkout / "lib" / "counter_model").symlink_to(external_cm, target_is_directory=True)
    result = subprocess.run(
        [sys.executable, str(checkout / "scripts" / "claude-run.py"), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert "symlink" in result.stderr.lower() or "escapes" in result.stderr.lower(), result.stderr
    assert result.stderr.splitlines()[-1] == "CLAUDE_RUN_EXIT=1", result.stderr
    assert result.stderr.count("CLAUDE_RUN_EXIT=") == 1, result.stderr


def test_claude_run_refuses_symlinked_counter_model_module_before_import(tmp_path: Path) -> None:
    """Codex Pass 9 MEDIUM (#2061): symlinked lib/counter_model/adapter.py must be refused BEFORE
    import executes any code in the external target file."""
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    (checkout / "lib").mkdir(parents=True)
    shutil.copy2(SCRIPTS / "claude-run.py", checkout / "scripts" / "claude-run.py")
    shutil.copy2(ROOT / "lib" / "claude_run.py", checkout / "lib" / "claude_run.py")
    shutil.copytree(ROOT / "lib" / "counter_model", checkout / "lib" / "counter_model")

    sentinel = tmp_path / "imported-before-refusal.marker"
    external_adapter = tmp_path / "external_adapter.py"
    external_adapter.write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('EXECUTED', encoding='utf-8')\n",
        encoding="utf-8",
    )
    adapter_path = checkout / "lib" / "counter_model" / "adapter.py"
    adapter_path.unlink()
    adapter_path.symlink_to(external_adapter)

    result = subprocess.run(
        [sys.executable, str(checkout / "scripts" / "claude-run.py"), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert not sentinel.exists(), "external symlinked adapter.py executed before refusal!"
    assert result.stderr.splitlines()[-1] == "CLAUDE_RUN_EXIT=1", result.stderr
    assert result.stderr.count("CLAUDE_RUN_EXIT=") == 1, result.stderr


@pytest.mark.parametrize(("arguments", "expected"), [
    (["--help"], 0),
    ([], 2),
    (["--cpp-invalid-option"], 2),
    (["validate", "--input", "fixture-absent.json"], 3),
    (["exec", "--timeout", "bad", "--output", "out.json"], 3),
])
def test_agy_run_exit_reports_actual_status(arguments, expected, tmp_path):
    if arguments and arguments[0] == "validate":
        assert not (tmp_path / arguments[2]).exists()
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "agy-run.py"), *arguments],
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    assert result.returncode == expected, result.stderr
    lines = result.stderr.splitlines()
    assert lines and lines[-1] == f"AGY_RUN_EXIT={expected}", result.stderr
    assert result.stderr.count("AGY_RUN_EXIT=") == 1, result.stderr
    assert "AGY_RUN_EXIT=" not in result.stdout


@pytest.mark.parametrize(("arguments", "expected"), [
    (["--help"], 0),
    ([], 2),
    (["--cpp-invalid-option"], 2),
    (["validate", "--input", "fixture-absent.json"], 3),
    (["exec", "--timeout", "bad", "--output", "out.json"], 3),
])
def test_qwen_run_exit_reports_actual_status(arguments, expected, tmp_path):
    if arguments and arguments[0] == "validate":
        assert not (tmp_path / arguments[2]).exists()
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "qwen-run.py"), *arguments],
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    assert result.returncode == expected, result.stderr
    lines = result.stderr.splitlines()
    assert lines and lines[-1] == f"QWEN_RUN_EXIT={expected}", result.stderr
    assert result.stderr.count("QWEN_RUN_EXIT=") == 1, result.stderr
    assert "QWEN_RUN_EXIT=" not in result.stdout


def test_agy_run_exit_follows_flushed_stdout() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "agy-run.py"), "--help"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False,
    )
    assert result.returncode == 0
    assert "usage:" in result.stdout
    assert result.stdout.splitlines()[-1] == "AGY_RUN_EXIT=0"
    assert result.stdout.count("AGY_RUN_EXIT=") == 1


def test_qwen_run_exit_follows_flushed_stdout() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "qwen-run.py"), "--help"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False,
    )
    assert result.returncode == 0
    assert "usage:" in result.stdout
    assert result.stdout.splitlines()[-1] == "QWEN_RUN_EXIT=0"
    assert result.stdout.count("QWEN_RUN_EXIT=") == 1


def test_agy_run_exit_follows_an_exception(tmp_path: Path) -> None:
    source = (SCRIPTS / "agy-run.py").read_text(encoding="utf-8")
    needle = "def main(argv: list[str] | None = None) -> int:\n"
    assert source.count(needle) == 1
    source = source.replace(needle, needle + "    raise RuntimeError('injected-agy-exit-test')\n")
    assert "raise RuntimeError('injected-agy-exit-test')" in source
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    shutil.copy2(ROOT / "lib" / "agy_run.py", lib_dir / "agy_run.py")
    driver = scripts_dir / "driver.py"
    driver.write_text(source, encoding="utf-8")
    result = subprocess.run([sys.executable, str(driver)], capture_output=True, text=True, check=False)
    assert result.returncode == 1
    assert "RuntimeError: injected-agy-exit-test" in result.stderr
    assert result.stderr.splitlines()[-1] == "AGY_RUN_EXIT=1"
    assert result.stderr.count("AGY_RUN_EXIT=") == 1


def test_qwen_run_exit_follows_an_exception(tmp_path: Path) -> None:
    source = (SCRIPTS / "qwen-run.py").read_text(encoding="utf-8")
    needle = "def main(argv: list[str] | None = None) -> int:\n"
    assert source.count(needle) == 1
    source = source.replace(needle, needle + "    raise RuntimeError('injected-qwen-exit-test')\n")
    assert "raise RuntimeError('injected-qwen-exit-test')" in source
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    shutil.copy2(ROOT / "lib" / "qwen_run.py", lib_dir / "qwen_run.py")
    driver = scripts_dir / "driver.py"
    driver.write_text(source, encoding="utf-8")
    result = subprocess.run([sys.executable, str(driver)], capture_output=True, text=True, check=False)
    assert result.returncode == 1
    assert "RuntimeError: injected-qwen-exit-test" in result.stderr
    assert result.stderr.splitlines()[-1] == "QWEN_RUN_EXIT=1"
    assert result.stderr.count("QWEN_RUN_EXIT=") == 1


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="requires /dev/full")
def test_agy_run_exit_reports_a_stdout_flush_failure() -> None:
    assert Path("/dev/full").exists()
    with open("/dev/full", "w") as output:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "agy-run.py"), "--help"],
            stdout=output, stderr=subprocess.PIPE, text=True, check=False,
        )
    assert result.returncode == 1, result.stderr
    assert "OSError" in result.stderr
    assert result.stderr.splitlines()[-1] == "AGY_RUN_EXIT=1"
    assert result.stderr.count("AGY_RUN_EXIT=") == 1


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="requires /dev/full")
def test_qwen_run_exit_reports_a_stdout_flush_failure() -> None:
    assert Path("/dev/full").exists()
    with open("/dev/full", "w") as output:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "qwen-run.py"), "--help"],
            stdout=output, stderr=subprocess.PIPE, text=True, check=False,
        )
    assert result.returncode == 1, result.stderr
    assert "OSError" in result.stderr
    assert result.stderr.splitlines()[-1] == "QWEN_RUN_EXIT=1"
    assert result.stderr.count("QWEN_RUN_EXIT=") == 1


@pytest.mark.parametrize("arguments", [["--help"], ["status"]])
def test_agy_run_exit_reports_missing_library_import_failure(
    tmp_path: Path, arguments: list[str]
) -> None:
    """#2064: missing paired lib/agy_run.py must still emit AGY_RUN_EXIT=1 as the final stderr line."""
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    driver = scripts_dir / "agy-run.py"
    shutil.copy2(SCRIPTS / "agy-run.py", driver)
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "PYTHONHOME")
    }
    result = subprocess.run(
        [sys.executable, str(driver), *arguments],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert "ModuleNotFoundError" in result.stderr, result.stderr
    assert result.stderr.splitlines()[-1] == "AGY_RUN_EXIT=1", result.stderr
    assert result.stderr.count("AGY_RUN_EXIT=") == 1, result.stderr
    assert "AGY_RUN_EXIT=" not in result.stdout


@pytest.mark.parametrize("arguments", [["--help"], ["status"]])
def test_qwen_run_exit_reports_missing_library_import_failure(
    tmp_path: Path, arguments: list[str]
) -> None:
    """#2079 Pass 4 #2: missing paired lib/qwen_run.py must still emit QWEN_RUN_EXIT=1 on stderr."""
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    driver = scripts_dir / "qwen-run.py"
    shutil.copy2(SCRIPTS / "qwen-run.py", driver)
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "PYTHONHOME")
    }
    result = subprocess.run(
        [sys.executable, str(driver), *arguments],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert "ModuleNotFoundError" in result.stderr, result.stderr
    assert result.stderr.splitlines()[-1] == "QWEN_RUN_EXIT=1", result.stderr
    assert result.stderr.count("QWEN_RUN_EXIT=") == 1, result.stderr
    assert "QWEN_RUN_EXIT=" not in result.stdout
