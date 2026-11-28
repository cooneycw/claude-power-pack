#!/usr/bin/env python3
"""Break each protection in turn, and require a control to fail (issue #970).

WHY THIS EXISTS, AND WHY READING CANNOT REPLACE IT
--------------------------------------------------
ADR 0008 requires a load-bearing instrument to ship a committed negative control.
That bound is right and it is doing work. What it does NOT establish is that the
control battery is SOUND, and the gap is structural rather than a matter of care.

An instrument is not one decision. It is a STACK of protections, and one
end-to-end case only travels whichever path its own input happens to take. Every
OTHER protection can be deleted with the battery still green. Demonstrated in
wave `cpp-completion` on 2026-09-15: nine committed controls, a genuine RED that
failed on the unfixed code, a GREEN positive control, an orchestrator who read
the set and explicitly called the positive control load-bearing - and then a
second model disabled comment rejection, command-position matching, hook
detection and transitive scanning, one at a time, and **all nine controls kept
passing, exit 0 every time**.

A battery that survives its own protections being removed and one with real
coverage PRODUCE IDENTICAL OUTPUT AND LOOK IDENTICAL ON THE PAGE. Reading is the
only method a review gate has, and reading provably cannot separate them. So
"has a committed negative control" is necessary and NOT sufficient, and the
method that does separate them is mutation: break a protection, require a
control to fail.

WHAT A VERDICT HERE MEANS, AND WHAT IT DOES NOT
-----------------------------------------------
CAUGHT       the protection was removed and the battery went RED. The battery
             NOTICES this protection. It does not establish that it noticed for
             the right reason - a mutation can also make the gate fall over, and
             a battery that reports "the gate fell over" is still noticing. The
             battery's own evidence line is printed beside every CAUGHT so a
             reader can see which happened; where the battery distinguishes them
             (check-negative-controls' BLIND versus UNSIGNALLED) the distinction
             is in that line.
UNCAUGHT     the protection was removed and the battery stayed GREEN. THIS IS
             THE DECORATIVE FINDING: nothing in the battery depends on this
             protection, so deleting it ships silently.
ACCEPTED     declared `expect: "uncaught"` with a written reason - a gap that is
             KNOWN and VISIBLE rather than hidden. Two-sided, see below.
STALE        an ACCEPTED gap that is now CAUGHT. The acceptance has outlived its
             reason and must be dropped. Without this direction the acceptance
             field would be a one-way fail-open: every accepted entry would stay
             accepted forever, including the ones somebody has since closed.
INAPPLICABLE the declared edit did not produce a working-but-weaker gate. Either
             it matched nothing (the file is unchanged, so no protection was
             removed) or it left the file unparseable. BOTH present identically
             to UNCAUGHT from the outside and need the OPPOSITE response - fix
             the declaration, not the battery - which is the same
             UNRESOLVED-versus-BLIND rule check-negative-controls already makes.
UNRESOLVED   the sandbox, the gate or the battery could not be run, or the
             UNMUTATED battery was not green. A mutation scored against a
             battery that was already red reads CAUGHT for free.

WHY THE SYNTAX CHECK IS NOT OPTIONAL
-------------------------------------
Without it the cheapest way to a green battery is to declare a mutation that
deletes the file. Everything goes red, every mutation reads CAUGHT, and the
battery is certified by an edit that never produced an instrument at all. A
mutation must leave something that still RUNS and is merely WEAKER; a file that
no longer parses is not that, and is refused as INAPPLICABLE rather than scored.

WHY THE TREE IS NEVER MUTATED
------------------------------
This tool edits instrument SOURCE, which makes it the most dangerous thing in
this repository if its sandboxing is wrong. It never writes inside the working
tree. Every mutation happens in a DISPOSABLE SANDBOX - a copy of the tracked
files under `--root` in a temp directory, git-initialised so batteries that ask
git a question still get an answer - and `tests/test_mutation_probe.py` asserts
the real gate file is byte-identical (sha256) before and after a probe run.

An in-place mutate-and-restore was the first design and is rejected: a kill
between the two leaves a weakened instrument in the tree, a concurrent suite
reads a file that is mutated for reasons it cannot see, and the restore is the
step most likely to be skipped on the failure path. 1,365 tracked files copy in
well under a second, which is cheaper than any of those.

DECLARING A MUTATION
--------------------
In the battery's own `control.json`, beside its cases - never in a separate
document, for the reason the registration directive lives in the gate file:

    "mutations": [
      {
        "name": "comment-rejection",
        "protection": "a commented-out invocation is not an invocation",
        "find": "if line\\\\.strip\\\\(\\\\)\\\\.startswith\\\\(\"#\"\\\\):",
        "replace": "if False:",
        "count": 1,
        "expect": "caught"
      }
    ]

`find` is a Python regex, matched with `re.MULTILINE` so `^` anchors a line;
`replace` is a LITERAL string, never a substitution template, so a backslash
in the replacement is a backslash and not an escape; and `count` is the number
of substitutions that MUST occur - an anchor matching twice is as wrong as one
matching nothing, which is why the count is required rather than inferred.

An `expect: "uncaught"` entry also REQUIRES `blocked_by`, a closed-vocabulary
category separate from the free-prose `why` (issue #1396): `why` stays the
human account of this specific gap, and `blocked_by` is what makes the REASON
countable and diffable - five of this register's then-seven uncaught entries
had arrived as copy-pasted prose before a required-but-unconstrained `why`
alone proved not to be enough. The values, each with at least one real entry
using it (grep `BLOCKED_BY_REASONS` below for the full one-line definitions):
`input-cannot-be-committed`, `case-precondition-refused`,
`host-or-tool-property`, `masked-by-sibling`, `anchor-would-also-catch`. A
value that stretches to cover a shape it was not built for lies the same way
free prose does - add a new one only for a genuinely different shape, never
to avoid naming one more.

A manifest may declare its own `battery` (argv) when it is not one of
`controls/*`, with `battery_cwd` naming where to run it; the default battery is
the register itself, narrowed to the one control under test. Two substitutions
are available in that argv: `{root}` is the sandbox, and `{python}` is the
interpreter running this probe - a battery needing the project's dependencies
must use `{python}`, because the sandbox holds tracked files only and therefore
has no virtualenv for a runner-resolution walk to find.

COMBINATIONS: WHEN TWO PROTECTIONS MASK EACH OTHER
---------------------------------------------------
Single-mutation probing cannot tell "this protection is genuinely redundant
with its sibling" from "nobody tried removing both" - it can only ever report
the SAME verdict for both, one mutation at a time (issue #1396). A manifest
may declare a `combinations` entry, applying several EXISTING mutations
TOGETHER, in ONE sandbox, in declared order:

    "combinations": [
      {
        "name": "both-guards-together",
        "protection": "removing both must still fail",
        "mutations": ["comment-rejection", "some-other-mutation"],
        "expect": "caught",
        "why": "..."
      }
    ]

Each member names an EXISTING `mutations` entry by `name` - a combination
never re-declares find/replace text, so one protection has one definition
however many combinations reference it. Members apply in LIST ORDER, each
`find` checked against the text AFTER the earlier members' edits, never
against the original; if a later member's `find` only matches because an
earlier member already landed, that is what "together" means, and if it
does NOT match even then, the combination is INAPPLICABLE, never silently
partial. A combination's `name` must not collide with any mutation's name -
both are reported as distinct lines, under distinct names, and a reader
needs to tell them apart. `expect`, `why` and `blocked_by` follow the exact
same rules as a plain mutation.

WHAT THIS DOES NOT DO
---------------------
It does not enumerate a gate's protections - a human reads the gate and writes
them down. A tool that derived them would be answering "what does this code
protect against", which is not a mechanical question, and a derived list that
silently under-enumerates would recreate the exact false completeness this
exists to find. The count of DECLARED mutations is therefore a statement about
how hard somebody looked, never a coverage measure, and the summary says so.

Usage:
    mutation-probe.py [--root DIR] [--manifest REL ...] [--strict] [--quiet]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.disposable_git import init_disposable_repository, isolated_git_environment  # noqa: E402

#: NEGATIVE-CONTROL: controls/mutation-probe
#:     The committed pair is `covered` (a toy gate whose battery exercises both
#:     of its protections - this probe must report ok) and `decorative` (the same
#:     toy gate with a battery that exercises one - this probe must report
#:     MUTATION-UNCAUGHT and exit non-zero). The anchor is the naive first cut
#:     that reports a mutation proven whenever the battery RAN, without comparing
#:     the before and after verdicts; it passes `decorative` and is therefore
#:     blind in exactly the way the pair is built to demonstrate.
#:
#:     WHAT THIS PAIR DOES NOT COVER, said here rather than left to be assumed:
#:     the INAPPLICABLE, STALE and syntax-refusal paths are exercised by
#:     `tests/test_mutation_probe.py`, not by a committed case. That is ADR
#:     0008's carve-out applied deliberately - their failure is caught by the
#:     surrounding suite, so the suite's green is what is load-bearing there,
#:     not an individual committed input.

CAUGHT = "CAUGHT"
UNCAUGHT = "UNCAUGHT"
ACCEPTED = "ACCEPTED"
STALE = "STALE"
INAPPLICABLE = "INAPPLICABLE"
UNRESOLVED = "UNRESOLVED"

#: Verdicts that mean the battery is not established. ACCEPTED is deliberately
#: absent: it is a STATED gap, and a stated gap is the outcome this tool wants
#: when a control genuinely cannot be committed - the failure mode it exists to
#: end is the UNSTATED one.
FAILING = (UNCAUGHT, STALE, INAPPLICABLE, UNRESOLVED)

#: Long enough for a real battery (check-negative-controls runs every case of a
#: control as a subprocess), short enough that a wedged gate under mutation is
#: reported rather than inherited by whatever is waiting on this run.
BATTERY_TIMEOUT = 300

#: The closed vocabulary for `blocked_by` on an `expect: "uncaught"` entry
#: (issue #1396). REQUIRED, not optional: free prose satisfies any string, so
#: the register's seven then-uncaught entries arrived with five copy-pasted
#: paragraphs before #1135 hand-rewrote them into distinct reasons - a
#: required field that accepts anything is decorative, and the copy-paste is
#: how a required-but-unconstrained field becomes a convention. Each value
#: below has at least one real entry using it (`controls/shellcheck-gate` and
#: `controls/mutation-probe` themselves); do not add a value speculatively -
#: a vocabulary member that stretches to cover a shape it was not built for
#: lies the same way free prose does.
BLOCKED_BY_INPUT_CANNOT_BE_COMMITTED = "input-cannot-be-committed"
BLOCKED_BY_CASE_PRECONDITION_REFUSED = "case-precondition-refused"
BLOCKED_BY_HOST_OR_TOOL_PROPERTY = "host-or-tool-property"
BLOCKED_BY_MASKED_BY_SIBLING = "masked-by-sibling"
BLOCKED_BY_ANCHOR_WOULD_ALSO_CATCH = "anchor-would-also-catch"

#: name -> one-line definition, for `--strict`'s error text and for
#: docs/scripts/mutation-probe.md to quote verbatim rather than restate.
BLOCKED_BY_REASONS = {
    BLOCKED_BY_INPUT_CANNOT_BE_COMMITTED: (
        "no case tree can construct an input that exercises only this "
        "protection - the condition it guards against cannot be built as "
        "committed test data"
    ),
    BLOCKED_BY_CASE_PRECONDITION_REFUSED: (
        "the harness's own case-registration precondition refuses the input "
        "before the gate under test ever runs"
    ),
    BLOCKED_BY_HOST_OR_TOOL_PROPERTY: (
        "the condition is a property of the host or the wrapped tool, not of "
        "any tree a committed --root case can hold"
    ),
    BLOCKED_BY_MASKED_BY_SIBLING: (
        "a sibling protection in the same gate produces the identical verdict "
        "on the only input that reaches either, so removing this one alone is "
        "unobservable - see the paired combination entry"
    ),
    BLOCKED_BY_ANCHOR_WOULD_ALSO_CATCH: (
        "isolating this protection needs an input the harness's own "
        "anchor-sanity check would also detect, which fails that DIFFERENT "
        "invariant (the anchor must miss every BAD case) rather than "
        "demonstrating this one"
    ),
}


@dataclass
class Probe:
    manifest: str
    gate: str
    name: str
    protection: str
    verdict: str
    evidence: str = ""
    details: list[str] = field(default_factory=list)


def _run(argv: list[str], cwd: Path, timeout: int = 60,
         env: dict[str, str] | None = None) -> tuple[int | None, str]:
    """`(exit code, stdout+stderr)`, or `(None, why)` when it never ran at all.

    `None` is not an exit code and must never be compared against one: a battery
    that could not be executed is UNRESOLVED, and collapsing it into "non-zero,
    so the mutation was caught" would score every broken invocation as a proof.
    """
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                              timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {timeout}s: {' '.join(argv)}"
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"{type(exc).__name__}: {exc}"
    return proc.returncode, "\n".join(part for part in (proc.stdout, proc.stderr) if part)


def _source_stamp(root: Path) -> str:
    """Name the copy under test, never a bare "the probe" (the #1029 rule)."""
    code, out = _run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], root)
    if code == 0 and out.strip():
        return f"worktree-at-{out.strip().splitlines()[0]}"
    for env in ("CI_COMMIT_SHA", "GITHUB_SHA"):
        value = os.environ.get(env, "")
        if value:
            return f"ci-at-{value[:7]}"
    return "unknown"


def build_sandbox(root: Path, dest: Path) -> tuple[bool, str]:
    """Copy `root`'s files into `dest` and make it a git repository.

    Tracked files are preferred, because a working tree carries build output,
    caches and other people's scratch files and none of them are the subject.
    A root that is not a git checkout - every committed case tree of this
    probe's own control is examined through one - is copied wholesale instead,
    and that fallback is reported rather than silent.

    The sandbox is git-initialised because batteries ask git questions. The
    register's tracking axis (#978) reports UNTRACKED for a file git does not
    know about, and an UNTRACKED control fails - so a sandbox without a commit
    would make every battery red for a reason that has nothing to do with the
    mutation under test, which is the UNRESOLVED-scored-as-CAUGHT collapse.
    """
    env = isolated_git_environment()
    code, out = _run(["git", "-C", str(root), "ls-files", "-z"], root, env=env)
    try:
        if code == 0 and out:
            names = [n for n in out.split("\0") if n]
            for rel in names:
                src = root / rel
                target = dest / rel
                # A TRACKED SYMLINK IS A TRACKED FILE (issue #959). `is_file()`
                # follows the link, so a symlink whose target does not exist
                # answered False and the path was SKIPPED - silently, on the
                # branch that does not raise. `controls/flow-vantage` commits
                # three of them on purpose: `readlink /proc/self/ns/pid` returns
                # `pid:[4026531836]`, a string that is not a path, so the only
                # faithful stand-in is a symlink with that target. The snapshot
                # was therefore missing the very fixtures a control depends on,
                # and the probe reported `ok` over it - the "partial copy still
                # runs and produces confident verdicts" failure the OSError
                # branch below refuses, arriving through the branch that does
                # not. Recreated as a link rather than dereferenced: what the
                # link SAYS is the content here.
                if src.is_symlink():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.is_symlink() or target.exists():
                        target.unlink()
                    os.symlink(os.readlink(src), target)
                    continue
                if not src.is_file():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
            source = f"git ls-files ({len(names)} path(s))"
        else:
            # The prune list is an OWNERSHIP BOUNDARY, not an optimisation: a
            # virtualenv or a package cache is not the repository's code, and
            # copying one into the sandbox makes the sandbox's behaviour depend
            # on what happens to be installed in THIS checkout.
            # symlinks=True for the same reason (issue #959): the default
            # DEREFERENCES, so a dangling tracked symlink raises ENOENT and
            # takes this whole step down. That is what CI met - git is absent
            # from the image by design, so THIS is the lane that runs there,
            # and it is the lane the dev box never exercises.
            shutil.copytree(root, dest, dirs_exist_ok=True, symlinks=True,
                            ignore=shutil.ignore_patterns(
                                ".git", ".venv", "venv", "node_modules",
                                "__pycache__", ".mypy_cache", ".pytest_cache",
                                ".ruff_cache", ".tox", "site-packages"))
            source = "wholesale copy (git could not enumerate this root)"
    except OSError as exc:
        # The ONE fatal branch, and it is fatal for a reason the alternative
        # makes obvious: a PARTIAL copy still runs, still produces verdicts, and
        # those verdicts are about a tree missing files nobody named. Refusing is
        # the difference between no answer and a confident wrong one.
        return False, f"copying {root} failed partway: {type(exc).__name__}: {exc}"

    #: GIT IS NOT IN THE CI IMAGE, by design - the same fact `check-negative-controls`
    #: vendors its anchors for. So the git-initialisation below is ADVISORY: without
    #: it a driven battery's tracking axis reads `unverified`, which is already that
    #: axis's honest answer when git is absent and is not a failure. Making it fatal
    #: would redden this step in the one place it most needs to run, for an
    #: environment fact rather than a repository one - and the step's message would
    #: say "the sandbox could not be built" about a sandbox that is perfectly usable.
    try:
        env = init_disposable_repository(dest, name="mutation-probe", email="mutation-probe@localhost",
                                         environment=env)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        why = str(error)
        return True, f"{source}; NOT git-initialised ({why}) - driven batteries see no git"
    _run(["git", "-C", str(dest), "add", "-A"], dest, env=env)
    commit, why = _run([
        "git", "-C", str(dest), "commit", "-q", "-m", "sandbox",
    ], dest, env=env)
    if commit != 0:
        return True, f"{source}; git-initialised but not committed ({why})"
    return True, source


def inside(path: Path, base: Path) -> bool:
    """Is `path` REALLY under `base` once symlinks and `..` are resolved?

    Counter-model review, accepted (issue #970). Every path this tool writes to
    is built by joining a manifest-supplied string onto the sandbox - and
    `Path("/sandbox") / "/etc/gate.py"` is `/etc/gate.py`, because pathlib treats
    an absolute right-hand side as a replacement rather than a suffix. A `..`
    walks out just as quietly. So a manifest naming an ABSOLUTE `gate` had its
    mutation written into the REAL checkout while the battery ran against the
    sandbox copy: the tree left weakened if the run is interrupted, and every
    verdict about a file the mutation never touched.

    Checked rather than trusted, because the manifest is exactly the input this
    tool is handed by a caller, and "it will be repo-relative" is an assumption
    about the caller rather than a property of the path.
    """
    try:
        path.resolve().relative_to(base.resolve())
    except (ValueError, OSError):
        return False
    return True


def syntax_ok(path: Path) -> tuple[bool, str]:
    """Does this file still PARSE? Three answers, and `unchecked` is not `yes`.

    A mutated gate that no longer parses is not a weaker instrument, it is a
    broken file, and scoring it would certify a battery with an edit that never
    produced an instrument. Where no checker is available the honest answer is
    that it was not checked - which the caller treats as usable, because
    refusing every mutation on a host without `bash` would make the tool depend
    on the machine rather than on the gate.
    """
    suffix = path.suffix
    try:
        head = path.open("r", encoding="utf-8", errors="replace").readline()
    except OSError as exc:
        return False, f"unreadable: {exc}"
    if suffix == ".py" or "python" in head:
        code, out = _run([sys.executable, "-m", "py_compile", str(path)], path.parent)
        cache = path.parent / "__pycache__"
        if cache.is_dir():
            shutil.rmtree(cache, ignore_errors=True)
        if code is None:
            return True, "unchecked (py_compile could not run)"
        return code == 0, "parses" if code == 0 else out.strip().splitlines()[-1] if out.strip() else "does not parse"
    if suffix == ".sh" or head.startswith("#!"):
        interpreter = "bash" if "bash" in head else "sh"
        if shutil.which(interpreter) is None:
            return True, f"unchecked ({interpreter} is not installed)"
        code, out = _run([interpreter, "-n", str(path)], path.parent)
        if code is None:
            return True, f"unchecked ({interpreter} -n could not run)"
        return code == 0, "parses" if code == 0 else out.strip().splitlines()[-1] if out.strip() else "does not parse"
    return True, "unchecked (no parser for this file type)"


def default_battery(control_rel: str) -> list[str]:
    """The register, NARROWED to the control under test.

    Running the whole register would dilute the answer in both directions: an
    unrelated control already red makes every mutation read CAUGHT, and
    twenty-two healthy controls do not make the twenty-third's silence quieter.
    `--control` refuses to match nothing (issue #970), so a narrowing typo is a
    red rather than an empty green.
    """
    return [sys.executable, "scripts/check-negative-controls.py",
            "--root", "{root}", "--control", control_rel, "--strict", "--quiet"]


def _battery_evidence(output: str) -> str:
    """The line a reader needs to see WHY the battery went red.

    Preference order is deliberate: the register's own verdict line carries the
    BLIND-versus-UNSIGNALLED distinction, which is the difference between "the
    gate stopped discriminating" and "the gate fell over" - the thing this tool
    cannot determine on its own and must not hide.
    """
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for prefix in ("NEGATIVE_CONTROL_VERDICT:", "FAIL", "MUTATION-"):
        for line in lines:
            if line.startswith(prefix):
                return line
    return lines[-1] if lines else "(no output)"



#: The shared rule module that owns control.json's `gate` schema (#1276).
CENSUS_RULE_REL = "scripts/instrument-census-check.py"


def _gate_file(raw: object) -> tuple[str | None, str | None]:
    """`(file, None)`, `(None, None)` for no gate, or `(None, why)` (#1276).

    One parser for `gate`, loaded from the shared census rule module, so a typed
    gate names the same file here as in the harness, and an unknown kind or key
    is refused here too rather than read as some path.
    """
    if raw in ("", None):
        return None, None
    from importlib.util import module_from_spec, spec_from_file_location

    path = Path(__file__).resolve().parents[1] / CENSUS_RULE_REL
    try:
        spec = spec_from_file_location("cpp_instrument_census_check", path)
        if spec is None or spec.loader is None:
            raise ImportError("no import spec")
        module = module_from_spec(spec)
        sys.modules["cpp_instrument_census_check"] = module
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - any failure is UNREAD
        return None, f"{CENSUS_RULE_REL} could not be loaded ({type(exc).__name__}), so `gate` is unread"
    gate_ref, why = module.parse_gate(raw)
    if gate_ref is None:
        return None, f"`gate` refused: {why}"
    return gate_ref.file, None


def _apply_steps(original: str, steps: list[tuple[str, str, int]]) -> tuple[str | None, str | None]:
    """Apply find/replace/count steps IN ORDER onto one running text (issue #1396).

    A single mutation is a one-step list; a combination is a multi-step list -
    the same function scores both, because once the steps are applied the
    rest (sandbox, syntax check, battery) does not care how many there were.
    Each step's `find` is matched against the text AFTER every earlier step's
    substitution, never against the original - that is what "applied
    together" means. Returns `(mutated_text, None)` on full success, or
    `(None, detail)` naming which step (1-indexed, so it reads the same way a
    human counts members) failed and why.

    The three failure shapes are the ones a single mutation already had
    (issue #970): `find` is not a usable regex, it matched a different count
    than declared, or `replace` left the text byte-identical - each now
    scoped to the step currently being applied, because a later step seeing
    an already-mutated text is not an error, it is the point.
    """
    text = original
    for index, (find, replace, want) in enumerate(steps, start=1):
        label = f"step {index} of {len(steps)}"
        try:
            #: `replace` is a LITERAL, never a substitution template (issue
            #: #970's own reasoning, unchanged by multi-step application).
            mutated, got = re.subn(find, lambda _m: replace, text, flags=re.MULTILINE)
        except re.error as exc:
            return None, f"{label}: `find` is not a usable regex: {exc}"
        if got != want:
            return None, (
                f"{label}: `find` matched {got} time(s), the declaration requires {want}; the "
                "gate was NOT weakened at this step, so a green battery here says nothing about "
                "the battery")
        if mutated == text:
            return None, (
                f"{label}: `find` matched {got} time(s) but `replace` left the text at this "
                "step BYTE-IDENTICAL, so no protection was removed and the battery's verdict is "
                "about unchanged code")
        text = mutated
    if text == original:
        #: Each STEP changed something (checked above), but a later step can
        #: undo an earlier one - A->B then B->A nets to no edit at all. Caught
        #: here rather than per-step because no single step is byte-identical;
        #: only the CUMULATIVE result is, and a cumulative no-op scored as a
        #: real mutation would report ACCEPTED or UNCAUGHT for a gap that was
        #: never opened (counter-model review, issue #1396).
        return None, (
            f"{len(steps)} step(s) each changed the text, but the COMBINED result is BYTE-"
            "IDENTICAL to the original - a later step undid an earlier one, so no protection "
            "was removed and the battery's verdict is about unchanged code")
    return text, None


def _validate_blocked_by(entry: dict, expect: str) -> str | None:
    """REQUIRED on every `expect: "uncaught"` entry (issue #1396): `why` stays

    free prose for the human account, and `blocked_by` is the SEPARATE,
    closed-vocabulary field that makes the reason countable and diffable.
    Deliberately not a constraint on `why` itself - constraining the existing
    free-prose field would break every entry already written, and the
    absorbed Nit Store comment this issue cites explicitly asked only that
    the CATEGORY be stated separately, leaving `why` as prose. Returns an
    error detail, or None when the entry needs no `blocked_by` (expect is not
    "uncaught") or already has a valid one.
    """
    if expect != "uncaught":
        return None
    blocked_by = entry.get("blocked_by")
    if isinstance(blocked_by, str) and blocked_by in BLOCKED_BY_REASONS:
        return None
    allowed = ", ".join(sorted(BLOCKED_BY_REASONS))
    return (
        f"expect=uncaught with blocked_by={blocked_by!r}: must be one of the closed vocabulary "
        f"[{allowed}], never free text or absent - an unenumerated or missing value cannot be "
        "counted, diffed, or told from an oversight")


def _score_mutated_gate(
    mutated: str, expect: str, why: str,
    new_sandbox: Callable[[], Path], resolve_gate: Callable[[Path], Path | None],
    run_battery: Callable[[Path], tuple[int | None, str]],
) -> tuple[str, str, list[str]]:
    """Run ONE already-mutated gate text through a fresh sandbox and score it.

    Shared by a single mutation and a combination (issue #1396): once the
    final mutated text exists, scoring it is identical either way - a fresh
    sandbox so the only difference from the baseline is the gate
    (counter-model review, accepted, issue #970), the same syntax check, one
    battery run. Returns `(verdict, evidence, details-to-append)`.
    """
    run_sandbox = new_sandbox()
    run_gate = resolve_gate(run_sandbox)
    if run_gate is None:
        return UNRESOLVED, "", ["the gate could not be resolved in a fresh sandbox"]
    run_gate.write_text(mutated, encoding="utf-8")
    parses, syntax_why = syntax_ok(run_gate)
    if not parses:
        return INAPPLICABLE, "", [
            f"the mutated gate does not parse ({syntax_why}); a broken file is not a weaker "
            "instrument, and a battery reddened by one proves nothing"]
    details = [f"mutated gate syntax: {syntax_why}"]
    code, out = run_battery(run_sandbox)
    if code is None:
        return UNRESOLVED, "", details + [f"the battery could not be run under mutation: {out}"]
    if code != 0:
        verdict = STALE if expect == "uncaught" else CAUGHT
        return verdict, _battery_evidence(out), details
    verdict = ACCEPTED if expect == "uncaught" else UNCAUGHT
    if expect == "uncaught":
        details.append(why)
    return verdict, "", details


def run_manifest(manifest_rel: str, root: Path, new_sandbox: Callable[[], Path],
                 quiet: bool) -> list[Probe]:
    """Probe every mutation one manifest declares. Returns one Probe per mutation.

    `new_sandbox` yields a PRISTINE sandbox, and it is called once per battery
    run rather than once per manifest. Counter-model review, accepted (issue
    #970): sharing one sandbox restored only the GATE between runs, so anything
    else a battery wrote persisted into the next. A battery that drops a marker
    on its first invocation and fails whenever that marker exists passes the
    baseline and then reports every later mutation CAUGHT without the gate being
    consulted at all - a non-zero that cannot tell "this mutation" from "the
    previous run". Rebuilding costs about a second against battery runs measured
    in tens of seconds, which is not a trade worth making for that.
    """
    spec_path = root / manifest_rel
    control_rel = str(Path(manifest_rel).parent).replace(os.sep, "/")

    def unresolved(name: str, why: str) -> list[Probe]:
        return [Probe(manifest_rel, "", name, "", UNRESOLVED, details=[why])]

    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return unresolved("*", f"manifest unreadable: {exc}")

    mutations = spec.get("mutations", [])
    if not mutations:
        return []

    gate_rel, refused = _gate_file(spec.get("gate", ""))
    if refused:
        return unresolved("*", refused)
    if not gate_rel:
        return unresolved("*", "manifest names no gate")

    def resolve_gate(sandbox: Path) -> Path | None:
        #: A manifest under `docs/research/` names its gate relative to ITSELF;
        #: one under `controls/` names it from the repository root. Resolving
        #: only the second would read the research prototypes' gate as absent
        #: and report a whole battery UNRESOLVED for a path convention.
        for candidate in (sandbox / gate_rel, sandbox / Path(manifest_rel).parent / gate_rel):
            if candidate.is_file() and inside(candidate, sandbox):
                return candidate
        return None

    battery = spec.get("battery") or default_battery(control_rel)
    cwd_rel = spec.get("battery_cwd", ".")

    probe_sandbox = new_sandbox()
    gate = resolve_gate(probe_sandbox)
    if gate is None:
        if (probe_sandbox / gate_rel).is_file() or (
                probe_sandbox / Path(manifest_rel).parent / gate_rel).is_file():
            return unresolved("*", (
                f"declared gate {gate_rel!r} resolves OUTSIDE the sandbox, so mutating it "
                "would write into the real checkout; declare it repository-relative"))
        return unresolved("*", f"declared gate is absent from the sandbox: {gate_rel}")
    def run_battery(sandbox: Path) -> tuple[int | None, str]:
        #: Containment is re-checked HERE, on every invocation, and there is no
        #: second copy of this check anywhere. Counter-model review pass 2,
        #: accepted (issue #970): checking it once against the BASELINE sandbox
        #: let `battery_cwd: "../tree-1"` pass - `tree-1/../tree-1` is `tree-1` -
        #: and every later mutation then ran its battery in the baseline's
        #: sandbox, against an UNMUTATED gate, while the probe reported verdicts
        #: about the mutation. A containment check that runs once is a check on
        #: the first path, not on the paths.
        #: `{python}` is THIS process's interpreter, and a battery that needs the
        #: project's dependencies must ask for it rather than write `python3`.
        #: The sandbox holds tracked files only, so it has no `.venv`; a battery
        #: resolving its runner by walking parents for one finds nothing there
        #: and reports every case UNKNOWN - an environment fact scored as a
        #: battery failure, which is the UNRESOLVED-versus-BLIND collapse. Run
        #: the probe itself under the project interpreter (`make mutation-probe`
        #: does) and `{python}` carries it through.
        cwd = sandbox / cwd_rel
        if not inside(cwd, sandbox):
            return None, (f"battery_cwd {cwd_rel!r} resolves OUTSIDE this run's sandbox, so "
                          "the battery would not be running against the gate under test")
        argv = [part.replace("{root}", str(sandbox)).replace("{python}", sys.executable)
                for part in battery]
        return _run(argv, cwd, timeout=BATTERY_TIMEOUT)

    original = gate.read_text(encoding="utf-8")
    base_code, base_out = run_battery(probe_sandbox)
    if base_code is None:
        return unresolved("*", f"the unmutated battery could not be run: {base_out}")
    if base_code != 0:
        return unresolved("*", (
            f"the unmutated battery is already RED (exit {base_code}), so no mutation scored "
            f"against it would be evidence: {_battery_evidence(base_out)}"))
    if not quiet:
        print(f"MUTATION_PROBE_BASELINE: green ({manifest_rel})")

    probes: list[Probe] = []
    #: Every NAME the manifest declares a mutation under, valid or not - a
    #: combination colliding with a mutation that was itself rejected (e.g.
    #: missing `blocked_by`) is still a collision, because `steps_by_name`
    #: below only ever holds the valid ones (counter-model review, #1396).
    declared_mutation_names = {str(entry.get("name", "?")) for entry in mutations}
    #: name -> (find, replace, count), so a combination can apply several
    #: EXISTING mutations together without re-declaring their find/replace
    #: text (issue #1396) - one definition per protection, referenced by name.
    masked_by_sibling_paired_names: set[str] = set()
    nonqualifying_pairs: dict[str, list[str]] = {}
    raw_combinations = spec.get("combinations")
    if isinstance(raw_combinations, list):
        for raw_combo in raw_combinations:
            if not isinstance(raw_combo, dict):
                continue
            members = raw_combo.get("mutations")
            if not isinstance(members, list):
                continue
            for member_name in members:
                if not isinstance(member_name, str):
                    continue
                if raw_combo.get("expect") == "caught":
                    masked_by_sibling_paired_names.add(member_name)
                else:
                    nonqualifying_pairs.setdefault(member_name, []).append(
                        f"{raw_combo.get('name', '?')!r} (expect={raw_combo.get('expect')!r})")
    steps_by_name: dict[str, tuple[str, str, int]] = {}
    for entry in mutations:
        name = str(entry.get("name", "?"))
        protection = str(entry.get("protection", ""))
        expect = str(entry.get("expect", "caught")).lower()
        why = str(entry.get("why", ""))
        probe = Probe(manifest_rel, gate_rel, name, protection, UNRESOLVED)

        find = entry.get("find")
        replace = entry.get("replace")
        want = entry.get("count")
        #: `count` must be a POSITIVE integer, and `isinstance(True, int)` is
        #: True in Python so the bool is excluded explicitly. Counter-model
        #: review, accepted (issue #970): `count: 0` satisfied `got != want`
        #: against a pattern matching nothing, so a declaration naming a
        #: protection that does not exist ran the battery unchanged, reported
        #: ACCEPTED beside a written reason, and exited 0 under `--strict` -
        #: a mutation that removed no protection, certified.
        if (not isinstance(find, str) or not isinstance(replace, str)
                or isinstance(want, bool) or not isinstance(want, int) or want < 1):
            probe.verdict = INAPPLICABLE
            probe.details.append(
                "mutation declares no usable find/replace/count triple (`count` must be a "
                "positive integer: a declaration that removes nothing is not a mutation)")
            probes.append(probe)
            continue
        if expect == "uncaught" and not why.strip():
            probe.details.append(
                "expect=uncaught with no `why`: an accepted gap with no written reason "
                "cannot be reviewed later and cannot be told from an oversight")
            probe.verdict = INAPPLICABLE
            probes.append(probe)
            continue
        blocked_by_error = _validate_blocked_by(entry, expect)
        if blocked_by_error:
            probe.verdict = INAPPLICABLE
            probe.details.append(blocked_by_error)
            probes.append(probe)
            continue

        if (entry.get("blocked_by") == BLOCKED_BY_MASKED_BY_SIBLING
                and name not in masked_by_sibling_paired_names):
            probe.verdict = INAPPLICABLE
            probe.details.append(
                f"masked-by-sibling mutation {name!r} is not referenced by any "
                'combinations[].mutations entry declaring expect: "caught", so nothing proves the paired '
                "removal is what makes it unobservable"
            )
            if name in nonqualifying_pairs:
                probe.details.append(
                    "referencing combinations do not qualify (not expect: \"caught\"): "
                    + ", ".join(nonqualifying_pairs[name]))
            probes.append(probe)
            continue

        steps_by_name[name] = (find, replace, want)
        mutated, apply_error = _apply_steps(original, [(find, replace, want)])
        if apply_error:
            probe.verdict = INAPPLICABLE
            probe.details.append(apply_error)
            probes.append(probe)
            continue

        verdict, evidence, details = _score_mutated_gate(
            mutated, expect, why, new_sandbox, resolve_gate, run_battery)
        probe.verdict = verdict
        probe.evidence = evidence
        probe.details.extend(details)
        probes.append(probe)

    #: Combinations (issue #1396): apply SEVERAL named mutations together, in
    #: ONE sandbox, in declared order, so two protections that mask each other
    #: one at a time (zero-matched-is-unknown / linter-crash-is-unknown in
    #: controls/shellcheck-gate - weaken either alone and the sibling catches
    #: it) can finally be asked the question single-mutation probing cannot
    #: express: does removing BOTH together change the verdict? Each step's
    #: `find` is checked against the text AFTER the earlier steps' edits, not
    #: against the original - that is what "together" means here; if an
    #: earlier substitution removes what a later step's `find` was looking
    #: for, that is INAPPLICABLE, never silently partial.
    combo_names: set[str] = set()
    combinations = spec.get("combinations") or []
    if not isinstance(combinations, list):
        probe = Probe(manifest_rel, gate_rel, "combinations", "", INAPPLICABLE, details=[
            f"`combinations` must be a list of objects, got {type(combinations).__name__} - "
            "a malformed manifest is not a weaker instrument, it is an unreadable one"])
        probes.append(probe)
        combinations = []
    for entry in combinations:
        if not isinstance(entry, dict):
            probe = Probe(manifest_rel, gate_rel, "?", "", INAPPLICABLE, details=[
                f"combination entry is not an object (got {type(entry).__name__})"])
            probes.append(probe)
            continue
        name = str(entry.get("name", "?"))
        protection = str(entry.get("protection", ""))
        expect = str(entry.get("expect", "caught")).lower()
        why = str(entry.get("why", ""))
        probe = Probe(manifest_rel, gate_rel, name, protection, UNRESOLVED)

        #: Checked against every DECLARED mutation name, not just the valid
        #: ones in `steps_by_name` - a mutation rejected for its own reasons
        #: (a bad find/replace, a missing blocked_by) still claims its name,
        #: and a combination reusing it would report two Probes under one
        #: name (counter-model review, issue #1396).
        if name in declared_mutation_names or name in combo_names:
            probe.verdict = INAPPLICABLE
            probe.details.append(
                f"combination name {name!r} collides with an existing mutation or combination "
                "name - each entry must be identifiable on its own in a report")
            probes.append(probe)
            continue
        combo_names.add(name)

        members = entry.get("mutations")
        if (not isinstance(members, list) or len(members) < 2
                or not all(isinstance(m, str) for m in members)):
            probe.verdict = INAPPLICABLE
            probe.details.append(
                "combination declares no usable `mutations` list (at least two existing "
                "mutation names - a list of one is not a combination)")
            probes.append(probe)
            continue
        unknown_members = [m for m in members if m not in steps_by_name]
        if unknown_members:
            probe.verdict = INAPPLICABLE
            probe.details.append(
                f"combination names mutation(s) not declared in this manifest: {unknown_members}")
            probes.append(probe)
            continue
        if expect == "uncaught" and not why.strip():
            probe.details.append(
                "expect=uncaught with no `why`: an accepted gap with no written reason "
                "cannot be reviewed later and cannot be told from an oversight")
            probe.verdict = INAPPLICABLE
            probes.append(probe)
            continue
        blocked_by_error = _validate_blocked_by(entry, expect)
        if blocked_by_error:
            probe.verdict = INAPPLICABLE
            probe.details.append(blocked_by_error)
            probes.append(probe)
            continue

        mutated, apply_error = _apply_steps(original, [steps_by_name[m] for m in members])
        if apply_error:
            probe.verdict = INAPPLICABLE
            probe.details.append(apply_error)
            probes.append(probe)
            continue

        verdict, evidence, details = _score_mutated_gate(
            mutated, expect, why, new_sandbox, resolve_gate, run_battery)
        probe.verdict = verdict
        probe.evidence = evidence
        probe.details.extend(details)
        probes.append(probe)

    return probes


def discover_manifests(root: Path) -> list[str]:
    """Every `controls/*/control.json` in the tree, in a stable order.

    Deliberately NOT recursive past one level and deliberately not extended to
    `docs/`: a research prototype's manifest is probed by NAMING it with
    `--manifest`, so a directory of committed fixtures - this probe's own case
    trees among them - cannot enter the population of the run that is examining
    them.
    """
    controls = root / "controls"
    if not controls.is_dir():
        return []
    return sorted(
        f"controls/{child.name}/control.json"
        for child in controls.iterdir()
        if (child / "control.json").is_file()
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--manifest", action="append", default=None, metavar="REL",
                        help="probe this manifest instead of every controls/*/control.json")
    parser.add_argument("--strict", action="store_true",
                        help="exit non-zero on anything that is not CAUGHT or ACCEPTED")
    parser.add_argument("--quiet", action="store_true", help="contract lines only")
    args = parser.parse_args(argv)

    root: Path = args.root.resolve()
    print(f"MUTATION_PROBE_SOURCE: {_source_stamp(root)}")

    population = discover_manifests(root)
    selected = args.manifest if args.manifest else population
    if not selected:
        print("MUTATION_PROBE_POPULATION: 0")
        print("mutation-probe: no manifest to probe - nothing was checked. "
              "This is UNCHECKED, not clean.", file=sys.stderr)
        return 1

    missing = [rel for rel in selected if not (root / rel).is_file()]
    if missing:
        print("mutation-probe: named manifest(s) absent from this tree: "
              + ", ".join(missing), file=sys.stderr)
        return 1

    results: list[Probe] = []
    declaring = 0
    with tempfile.TemporaryDirectory(prefix="mutation-probe-") as tmp:
        serial = [0]
        snapshot: list[Path | None] = [None]

        def new_sandbox() -> Path:
            """A PRISTINE copy, one per battery run (counter-model review, #970).

            Built ONCE from the checkout and then COPIED per run, never rebuilt
            from the live tree. Counter-model review pass 2, accepted: rebuilding
            each time makes every sandbox a fresh sample of a tree that other
            processes are editing, so a battery input changed after the green
            baseline arrives alongside the mutation - and the battery goes red
            because a NEIGHBOUR changed, certifying a mutation nothing caught. A
            fresh directory prevents a battery's own writes from persisting; only
            a fixed source makes the runs comparable.

            Raises rather than returning a half-built tree: a partial copy still
            runs and still produces verdicts, and those verdicts are about a tree
            missing files nobody named.
            """
            if snapshot[0] is None:
                source = Path(tmp) / "snapshot"
                source.mkdir(parents=True)
                built, how = build_sandbox(root, source)
                print(f"MUTATION_PROBE_SANDBOX: {how}")
                if not built:
                    raise OSError(how)
                snapshot[0] = source
            serial[0] += 1
            sandbox = Path(tmp) / f"tree-{serial[0]}"
            shutil.copytree(snapshot[0], sandbox, symlinks=True)
            return sandbox

        try:
            for rel in selected:
                probes = run_manifest(rel, root, new_sandbox, args.quiet)
                if probes:
                    declaring += 1
                results.extend(probes)
        except OSError as exc:
            print(f"mutation-probe: the sandbox could not be built - {exc}. "
                  "Nothing further was probed; this is UNRESOLVED, not clean.", file=sys.stderr)
            return 1

    for probe in results:
        line = f"{probe.manifest}::{probe.name}"
        if probe.protection:
            line += f" - {probe.protection}"
        if probe.verdict == CAUGHT:
            print(f"MUTATION-CAUGHT: {line}  via: {probe.evidence}")
        elif probe.verdict == ACCEPTED:
            print(f"MUTATION-ACCEPTED: {line}")
        else:
            print(f"MUTATION-{probe.verdict}: {line}")
        for detail in probe.details:
            if detail:
                print(f"MUTATION_PROBE_DETAIL: {detail}")

    undeclared = len(selected) - declaring
    print(f"MUTATION_PROBE_POPULATION: {len(selected)}")
    print(f"MUTATION_PROBE_COVERAGE: {declaring} of {len(selected)} selected manifest(s) "
          f"declare a mutation; {undeclared} declare none")

    failing = [p for p in results if p.verdict in FAILING]
    if not args.quiet:
        print()
        if failing:
            for probe in failing:
                print(f"mutation-probe: {probe.manifest}::{probe.name} -> {probe.verdict}")
                for detail in probe.details:
                    if detail:
                        print(f"    {detail}")
        else:
            caught = sum(1 for p in results if p.verdict == CAUGHT)
            accepted = sum(1 for p in results if p.verdict == ACCEPTED)
            # What this run ESTABLISHED, with its population beside it. The
            # declared count is how hard somebody looked, never how much of the
            # gate is covered - a gate with one declared mutation reads "1 of 1"
            # and is not thereby proven, which is why the sentence says so
            # instead of leaving the number to be read as a fraction of the gate.
            print(f"mutation-probe: ok - {caught} declared protection(s) removed and caught by a "
                  f"control, {accepted} accepted as uncovered with a written reason, across "
                  f"{declaring} of {len(selected)} manifest(s). The declared count states how "
                  f"many protections were WRITTEN DOWN, not how many the gate has.")
    return 1 if (failing and args.strict) else 0


if __name__ == "__main__":
    raise SystemExit(main())
