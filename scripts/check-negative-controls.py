#!/usr/bin/env python3
"""Run every gate's registered NEGATIVE CONTROL, and prove the control can fail (issue #924).

Each registered control must discriminate its GOOD/BAD/UNKNOWN inputs, prove
blindness against a vendored anchor, and establish anchor sanity. Exit status
alone is not evidence: declared output signals distinguish detection, refusal,
tool unavailability and crashes. Reporters demonstrate refusal blindness rather
than an invented BAD threshold.

Discrimination, file tracking and provenance are independent axes. Strict mode
refuses non-PASS verdicts; --allow-unavailable names and tolerates only missing
tools. --verify-provenance additionally requires historical byte comparison and
retention by complete, explicitly named main history. Unknown evidence remains
named, never silently converted into success.

Discovery and census membership share the census gate's rules. Always report
the searched scope, denominator, registration identities and unexamined inputs.
Read docs/scripts/check-negative-controls.md for the manifest/output protocol,
historical rationale, incident bounds and the pre-trim preservation map (#1999).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

# Load the extraction rule from this checkout; read census data from --root.
REPO_ROOT = Path(__file__).resolve().parents[1]

#: NEGATIVE-CONTROL: controls/check-negative-controls-cleanup
#: NEGATIVE-CONTROL: controls/check-negative-controls
#: NEGATIVE-CONTROL: controls/check-negative-controls-unavailable
#: NEGATIVE-CONTROL: controls/check-negative-controls-unknown
# Self-controls need the independent pytest verdict-assignment checks; self-scoring alone is circular. (#964)
# Manifest/output protocol and history: docs/scripts/check-negative-controls.md.
REGISTRATION_RE = re.compile(r"^#:?\s*NEGATIVE-CONTROL:\s*(?P<path>\S+)\s*$", re.MULTILINE)

GOOD = "GOOD"
BAD = "BAD"

# UNSIGNALLED is an observation, never a registrable expectation.
UNSIGNALLED = "UNSIGNALLED"

# UNAVAILABLE describes the environment, never a registrable expectation. (#1117)
UNAVAILABLE = "UNAVAILABLE"

# UNKNOWN is a registrable refusal caused by the committed input, not a control verdict. (#1129)
UNKNOWN = "UNKNOWN"

# Keep the accepted case expectations in one shared set.
REGISTRABLE = (GOOD, BAD, UNKNOWN)

# Reporters prove blindness with UNKNOWN versus an anchor's clean answer; gates need BAD. (#1085)
GATE_SUBJECT = "gate"
REPORTER_SUBJECT = "reporter"
SUBJECT_KINDS = (GATE_SUBJECT, REPORTER_SUBJECT)

PASS = "PASS"
BLIND = "BLIND"
INERT = "INERT"
UNRESOLVED = "UNRESOLVED"
UNPROVEN = "UNPROVEN"


@dataclass
class Result:
    gate: str
    control_dir: str
    verdict: str
    # Omitted subject_kind retains the gate contract. (#1085)
    subject_kind: str = "gate"
    provenance: str = "unverified"
    # Tracking is independent of discrimination: an untracked control cannot survive a clone. (#978)
    tracking: str = "unverified"
    details: list[str] = field(default_factory=list)
    # Count historical byte comparisons only under --verify-provenance. (#1732)
    historical_registered: int = 0
    historical_compared: int = 0
    historical_uncompared: int = 0
    # A digest mismatch fails before comparison and remains a separate count.
    historical_unexamined: int = 0
    # Main retention is separate from byte comparison.
    historical_on_main: int = 0
    historical_off_main: int = 0
    historical_retention_unknown: int = 0


def _source_stamp(root: Path) -> str:
    """Name the tested checkout as worktree-at-<sha>; never imply the installed copy was tested."""
    if shutil.which("git"):
        try:
            out = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                capture_output=True, text=True, timeout=10, check=False,
            )
            if out.returncode == 0 and out.stdout.strip():
                return f"worktree-at-{out.stdout.strip()}"
        except (OSError, subprocess.SubprocessError):  # pragma: no cover - defensive
            pass
    for var in ("CI_COMMIT_SHA", "GITHUB_SHA"):
        sha = os.environ.get(var, "").strip()
        if sha:
            return f"worktree-at-{sha[:7]}"
    return "worktree-at-unknown"


# Derive the denominator from census data, then the ADR fallback; unreadable means UNKNOWN. (#979)
CENSUS_DATA = Path("controls/census.md")
ADR_0008 = Path("docs/decisions/0008-instrument-negative-control-bound.md")
ADR_ROW_RE = re.compile(r"^\|\s*\d+\s*\|", re.MULTILINE)

# Remove fences before HTML comments so illustrative rows cannot inflate the denominator. (#1060)
ADR_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*(.*)$")
ADR_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def _census_text(text: str) -> str:
    """The ADR's own table rows: fenced examples, then HTML comments, removed."""
    out: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        marker = ADR_FENCE_RE.match(line)
        if fence is None:
            if marker:
                fence = marker.group(1)
            else:
                out.append(line)
            continue
        if (
            marker
            and marker.group(1)[0] == fence[0]
            and len(marker.group(1)) >= len(fence)
            and not marker.group(2).strip()
        ):
            fence = None
    return ADR_COMMENT_RE.sub("", "\n".join(out))


# Import subject extraction from the census gate so all readers use the same rule. (#1060)
CENSUS_GATE_REL = "scripts/instrument-census-check.py"


def _census_rule():
    """Load the extraction rule from this program checkout, independently of --root census data."""
    gate = REPO_ROOT / CENSUS_GATE_REL
    if not gate.is_file():
        return None
    try:
        spec = spec_from_file_location("instrument_census_check", gate)
        if spec is None or spec.loader is None:
            return None
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception:  # noqa: BLE001 - any failure here is UNREAD, never EMPTY
        return None
    if not hasattr(module, "census_subjects") or not hasattr(module, "declared_externals"):
        return None
    return module


@dataclass
class Census:
    """Keep row count, extracted subjects and nonmembers separate; unreadable evidence stays unknown."""

    rows: int | None = None
    subjects: set[str] | None = None
    external: int | None = None
    # Excluded-but-controlled is distinct from a registration in neither table. (#1268)
    excluded: set[str] | None = None
    whence: str = ""
    # Disagreeing row counts make membership unknown. (#1060)
    disagreement: str = ""


def instrument_census(root: Path) -> Census:
    """Resolve the census through the shared rule; prefer data over the ADR fallback."""
    rule = _census_rule()
    resolver = getattr(rule, "resolve_adr", None)
    if resolver is not None:
        adr, adr_name = resolver(root)
        if adr is None:
            return Census(whence=adr_name)
    else:
        fallback = CENSUS_DATA if (root / CENSUS_DATA).is_file() else ADR_0008
        adr, adr_name = root / fallback, str(fallback)
    try:
        text = adr.read_text(encoding="utf-8")
    except OSError:
        return Census(whence=f"{adr_name} is unreadable")
    # Use only census-table rows; the local regex is a fallback when the shared rule is unavailable. (#1268)
    census_rows = getattr(rule, "census_rows", None)
    rows = len(census_rows(text)) if census_rows is not None else len(ADR_ROW_RE.findall(_census_text(text)))
    if rows == 0:
        return Census(whence=f"{adr_name} parsed to 0 enumerated rows")

    census = Census(rows=rows, whence=adr_name)
    if rule is None:
        census.disagreement = f"{CENSUS_GATE_REL} could not be loaded"
        return census
    try:
        subjects = rule.census_subjects(text, root)
        externals = rule.declared_externals(text)
    except Exception as exc:  # noqa: BLE001 - a broken rule is UNREAD, never EMPTY
        census.disagreement = f"{CENSUS_GATE_REL} raised {type(exc).__name__}: {exc}"
        return census

    # A counted row without a subject makes membership unknown, not a smaller population.
    if len(subjects) != rows:
        census.disagreement = (
            f"{adr_name} parses to {rows} row(s) here and {len(subjects)} subject(s) "
            f"via {CENSUS_GATE_REL}"
        )
        return census

    census.subjects = set(subjects)
    census.external = sum(1 for subject in subjects if subject in externals)
    try:
        excluded, found = rule.exclusion_subjects(text, root)
        census.excluded = set(excluded) if found else None
    except Exception:  # noqa: BLE001 - unread exclusions are UNKNOWN, never empty
        census.excluded = None
    return census


def split_nonmembers(nonmembers: list[str] | None, census: Census) -> tuple[list[str], list[str]]:
    """Partition nonmembers into excluded-controlled and neither; only the latter fail strict mode."""
    excluded = census.excluded or set()
    names = nonmembers or []
    return [n for n in names if n in excluded], [n for n in names if n not in excluded]


# Discovery and census resolution must widen together; report their shared search scope. (#1036)
DISCOVERY_SCOPE_FALLBACK = "scripts/** (recursive)"


def discovery_scope() -> str:
    """Derive the reported search scope from the same rule used by both census readers."""
    rule = _census_rule()
    sources = getattr(rule, "DISCOVERY_SOURCES", None) if rule is not None else None
    if not sources:
        return (
            f"{DISCOVERY_SCOPE_FALLBACK}; Makefile targets and lib/ modules NOT read - "
            f"{CENSUS_GATE_REL} could not be loaded"
        )
    return "; ".join(description for _kind, description in sources)


# Compatibility name; discovery_scope() supplies the live value.
DISCOVERY_SCOPE = DISCOVERY_SCOPE_FALLBACK


# Model GNU make's required, optional-attached, and argument-free short options separately. (#1276)
_MAKE_SHORT_REQUIRED = frozenset("CfIoWE")
_MAKE_SHORT_OPTIONAL = frozenset("jlO")
_MAKE_SHORT_FLAGS = frozenset("bmBdeihkLnpqrRsStvw")
_MAKE_LONG_REQUIRED = frozenset({
    "directory", "file", "makefile", "include-dir", "old-file", "assume-old",
    "what-if", "new-file", "assume-new", "eval",
})
_MAKE_LONG_OPTIONAL = frozenset({"debug", "jobs", "load-average", "output-sync", "shuffle"})
_MAKE_LONG_FLAGS = frozenset({
    "always-make", "environment-overrides", "ignore-errors", "keep-going", "check-symlink-times",
    "just-print", "dry-run", "recon", "print-data-base", "question", "no-builtin-rules",
    "no-builtin-variables", "silent", "quiet", "no-silent", "no-keep-going", "stop", "touch",
    "trace", "version", "print-directory", "no-print-directory", "warn-undefined-variables",
})
# Reject options that change the makefile or inject rules into the declared target.
_MAKE_REFUSED = frozenset({"C", "directory", "E", "eval"})
_MAKE_ASSIGNMENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\s*(?::{1,3}|[+?!])?=")


def make_invocation_problem(invocation: list[str]) -> str | None:
    """Require plain make with exactly the declared goal and makefile; reject wrappers, -C and --eval."""
    argv = [str(part) for part in invocation]
    if not argv or Path(argv[0]).name != "make":
        return (
            "a make-target control's invocation must be a plain `make` argv (no sh -c, env or "
            f"other wrapper); it starts with {argv[0] if argv else 'nothing'!r}"
        )
    goals: list[str] = []
    makefiles: list[str] = []
    index = 1
    only_goals = False

    def refuse(name: str) -> str:
        return f"a make-target control may not pass make `{name}`: it changes which makefile or rules are read"

    while index < len(argv):
        token = argv[index]
        index += 1
        if only_goals or not token.startswith("-") or token == "-":
            if _MAKE_ASSIGNMENT_RE.match(token):
                continue
            goals.append(token)
            continue
        if token == "--":
            only_goals = True
            continue
        if token.startswith("--"):
            name, eq, value = token[2:].partition("=")
            if name in _MAKE_REFUSED:
                return refuse(f"--{name}")
            if name in _MAKE_LONG_REQUIRED:
                if not eq:
                    if index >= len(argv):
                        return f"make option --{name} needs a value and has none"
                    value = argv[index]
                    index += 1
                if name in ("file", "makefile"):
                    makefiles.append(value)
                continue
            if name in _MAKE_LONG_OPTIONAL or (name in _MAKE_LONG_FLAGS and not eq):
                continue
            return f"make option {token!r} is not one this check can parse; refused rather than guessed at"
        cluster = token[1:]
        position = 0
        while position < len(cluster):
            flag = cluster[position]
            position += 1
            if flag in _MAKE_REFUSED:
                return refuse(f"-{flag}")
            if flag in _MAKE_SHORT_REQUIRED:
                value = cluster[position:]
                if not value:
                    if index >= len(argv):
                        return f"make option -{flag} needs a value and has none"
                    value = argv[index]
                    index += 1
                if flag == "f":
                    makefiles.append(value)
                break
            if flag in _MAKE_SHORT_OPTIONAL:
                break
            if flag not in _MAKE_SHORT_FLAGS:
                return f"make option -{flag} in {token!r} is not one this check can parse; refused"
    if goals != ["{target}"]:
        return (
            "a make-target control's invocation must ask make for exactly one goal, `{target}`; "
            f"it asks for {goals or 'none'}"
        )
    if len(makefiles) > 1 or any(name != "{gate}" for name in makefiles):
        return (
            "a make-target control may name its makefile only as `-f {gate}`, once; it names "
            f"{makefiles} - another makefile could give the same target name a different rule"
        )
    return None


def _makefile_registration(path: Path) -> bool:
    """True when this registration was discovered in the root Makefile."""
    rule = _census_rule()
    return rule is not None and path.name == getattr(rule, "MAKEFILE_REL", "Makefile")


def adjacent_targets(makefile: Path, control_rel: str) -> tuple[list[str], str | None]:
    """Bind a marker to the immediately following Makefile rule, never a distant matching target."""
    rule = _census_rule()
    if rule is None:
        return [], f"{CENSUS_GATE_REL} could not be loaded, so Makefile targets cannot be read"
    try:
        lines = makefile.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return [], f"{makefile.name} unreadable: {exc}"
    inside = rule.make_define_mask(lines)
    for index, line in enumerate(lines):
        match = REGISTRATION_RE.match(line)
        if not match or match.group("path") != control_rel:
            continue
        if inside[index]:
            return [], (
                f"the registration for {control_rel} in {makefile.name} sits inside a "
                "`define ... endef` block, which is variable text, not a rule"
            )
        for following in lines[index + 1:]:
            if following.startswith("#"):
                continue
            targets = rule.make_rule_targets(following)
            if targets:
                return targets, None
            break
        return [], (
            f"the registration for {control_rel} in {makefile.name} is not directly above "
            "a rule (only comment lines may sit between them)"
        )
    return [], f"no registration for {control_rel} in {makefile.name}"


def registration_subject(path: Path, control_rel: str, root: Path) -> str:
    """Resolve file basenames, make:<target>, or lib.<package> using the discovery location."""
    if _makefile_registration(path):
        rule = _census_rule()
        prefix = getattr(rule, "MAKE_SUBJECT_PREFIX", "make:")
        targets, _why = adjacent_targets(path, control_rel)
        try:
            spec = json.loads((path.parent / control_rel / "control.json").read_text(encoding="utf-8"))
            gate_ref, _gate_why = rule.parse_gate(spec.get("gate", "")) if rule is not None else (None, None)
        except (OSError, ValueError, AttributeError):
            gate_ref = None
        if gate_ref is not None and gate_ref.kind == "make-target" and gate_ref.target in targets:
            return f"{prefix}{gate_ref.target}"
        return f"{prefix}?"
    rule = _census_rule()
    subject_fn = getattr(rule, "lib_module_subject", None) if rule is not None else None
    if subject_fn is not None:
        try:
            rel = str(path.resolve().relative_to(root.resolve()))
        except (OSError, ValueError):
            rel = None
        if rel is not None:
            lib_subject = subject_fn(rel)
            if lib_subject is not None:
                return lib_subject
    return path.name


def census_membership(
    registrations: list[tuple[Path, str]], census: Census, root: Path
) -> tuple[int | None, list[str] | None]:
    """Partition registrations by their discovered subjects, independently of manifest validity."""
    if census.subjects is None:
        return None, None
    names = sorted({registration_subject(path, control, root) for path, control in registrations})
    nonmembers = [name for name in names if name not in census.subjects]
    return len(names) - len(nonmembers), nonmembers


def discover(root: Path) -> list[tuple[Path, str]]:
    """Find every registration, including multiple markers per gate, within the shared discovery scope."""
    found: list[tuple[Path, str]] = []
    DISCOVERY_UNREAD.clear()
    scripts_dir = root / "scripts"
    # Search scripts recursively; a tree without scripts may still have Makefile registrations. (#1276)
    for path in sorted(scripts_dir.rglob("*")) if scripts_dir.is_dir() else []:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for match in REGISTRATION_RE.finditer(text):
            found.append((path, match.group("path")))
    # Discover Makefile targets only when the shared census rule can resolve them. (#1276)
    rule = _census_rule()
    makefile = root / getattr(rule, "MAKEFILE_REL", "Makefile") if rule is not None else None
    if makefile is not None and makefile.is_file():
        try:
            text = makefile.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            # An unreadable discovery source is UNREAD, not empty, and fails strict mode.
            DISCOVERY_UNREAD.append(f"{makefile.name}: {type(exc).__name__}: {exc}")
            text = ""
        for match in REGISTRATION_RE.finditer(text):
            found.append((makefile, match.group("path")))
    # Discover lib modules only when the shared census rule can resolve their packages. (#1394)
    lib_dir = root / getattr(rule, "LIB_REL", "lib") if rule is not None else None
    for path in sorted(lib_dir.rglob("*.py")) if lib_dir is not None and lib_dir.is_dir() else []:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for match in REGISTRATION_RE.finditer(text):
            found.append((path, match.group("path")))
    return found


# Reset unread discovery sources on every discover() call. (#1276)
DISCOVERY_UNREAD: list[str] = []


# Execution or cleanup failure is UNRUNNABLE, not an exit code that could score as detection.
UNRUNNABLE = None
TRACEBACK = "Traceback (most recent call last)"


def _restore_cleanup_permissions(root: Path) -> None:
    """Restore owned directories for inspection/removal; never follow fixture links."""
    root.chmod(0o700)
    for parent, directories, _files in os.walk(root, followlinks=False):
        for name in directories:
            path = Path(parent) / name
            if not path.is_symlink():
                path.chmod(0o700)


def _execution_environment() -> dict[str, str]:
    env = dict(os.environ)
    if "UV_CACHE_DIR" not in env:
        # Preserve runner.py's warm default and its ownership/mode protections.
        cache = Path(tempfile.gettempdir()) / f"uv-cache-{os.getuid()}"
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = cache.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
            raise OSError(f"uv cache {cache} is not an owned directory protected from other writers")
        env["UV_CACHE_DIR"] = str(cache)
    return env


def _uv_lock_artifact(path: Path) -> bool:
    # uv 0.9.7, crates/uv/src/commands/project/mod.rs:1047 retains these locks.
    # The caller considers only top-level entries; links and populated files fail.
    if not re.fullmatch(r"uv-[0-9a-f]{16}\.lock", path.name):
        return False
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and info.st_size == 0


def _run(argv: list[str], cwd: Path) -> tuple[int | None, str, str]:
    """`(exit code, output, diagnostic)`, or `(UNRUNNABLE, "", why)` when
    execution or fixture cleanup could not be verified.

    Capture stdout plus stderr; isolate and inspect each child's temporary state."""
    try:
        env = _execution_environment()
        with tempfile.TemporaryDirectory(prefix="negative-control-") as owned:
            sandbox = Path(owned)
            if os.geteuid() == 0:
                # Root fixtures deliberately drop UID. Sticky write/execute
                # permits their private entries without exposing a directory listing.
                sandbox.chmod(0o1733)
            try:
                proc = subprocess.run(argv, cwd=cwd, env=dict(env, TMPDIR=owned),
                                      capture_output=True, text=True, timeout=120, check=False)
            finally:
                _restore_cleanup_permissions(sandbox)
            leftovers = sorted(path.name for path in sandbox.iterdir() if not _uv_lock_artifact(path))
            if leftovers:
                return UNRUNNABLE, "", "fixture cleanup incomplete: leftover entries " + repr(leftovers)

    except subprocess.TimeoutExpired:
        return UNRUNNABLE, "", f"timed out after 120s: {' '.join(argv)}"
    except (OSError, subprocess.SubprocessError) as exc:
        return UNRUNNABLE, "", f"{type(exc).__name__}: {exc}"
    output = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
    stderr = (proc.stderr or "").strip()
    diagnostic = stderr.splitlines()[-1] if stderr else ""
    if TRACEBACK in stderr:
        diagnostic = TRACEBACK + ": " + diagnostic
    return proc.returncode, output, diagnostic


def _observe(
    exit_code: int,
    good_exit: int,
    output: str,
    signal: re.Pattern[str],
    unavailable: re.Pattern[str] | None = None,
    unknown: re.Pattern[str] | None = None,
    good_signal: re.Pattern[str] | None = None,
    *,
    diagnostic: str = "",
) -> str:
    """Classify recognizable GOOD, BAD, UNKNOWN, UNAVAILABLE or UNSIGNALLED output.

    Unavailability precedes refusal and detection. A diagnostic disqualifies
    otherwise credited non-good BAD/UNKNOWN runs; a clean exit may need good_signal."""
    if exit_code == good_exit:
        if good_signal is not None and not good_signal.search(output):
            return UNSIGNALLED
        return GOOD
    if unavailable is not None and unavailable.search(output):
        return UNAVAILABLE
    if diagnostic.startswith(TRACEBACK + ":") and (
        signal.search(output) or (unknown is not None and unknown.search(output))
    ):
        return UNSIGNALLED
    if unknown is not None and unknown.search(output):
        return UNKNOWN
    return BAD if signal.search(output) else UNSIGNALLED


def _missing_signal(code: int, good_exit: int) -> str:
    """Name good_signal at good_exit, otherwise detect_signal, when a run is UNSIGNALLED."""
    return "good_signal" if code == good_exit else "detection signal"


# Diagnostics must distinguish each expected/observed failure direction. (#1129)
_MISMATCH = {
    (BAD, GOOD): "missed a known-bad input",
    (BAD, UNKNOWN): "REFUSED a known-bad input instead of reporting the finding in it",
    (GOOD, BAD): "flagged a known-good input",
    (GOOD, UNKNOWN): "REFUSED a known-good input instead of reporting it clean",
    # UNKNOWN versus GOOD is the false-clean the refusal control must detect. (#1129)
    (UNKNOWN, GOOD): "reported CLEAN on an input it cannot examine - the false-clean "
                     "its refusal branch exists to prevent",
    (UNKNOWN, BAD): "reported a FINDING on an input it cannot examine, so a verdict it is "
                    "not entitled to is being presented as one it is",
}


def _ambiguous(output: str, signal: re.Pattern[str], unknown: re.Pattern[str] | None) -> bool:
    """Reject output whose refusal and finding markers identify the same evidence."""
    return unknown is not None and bool(unknown.search(output)) and bool(signal.search(output))


def _anchor_output_fault(
    output: str,
    observed: str,
    signal: re.Pattern[str],
    unknown: re.Pattern[str] | None,
    raw_unknown: str,
    raw_signal: str,
    where: str,
) -> str:
    """Validate anchor refusal/clean-output signals independently of the current gate."""
    if observed != UNAVAILABLE and _ambiguous(output, signal, unknown):
        return (
            f"emitted BOTH the declared refusal marker /{raw_unknown}/ and the detection "
            f"signal /{raw_signal}/ on {where}, so what it did there cannot be established"
        )
    # Unavailable and examined cannot be evidence about the same run.
    if observed == GOOD and unknown is not None and unknown.search(output):
        return (
            f"exited like a CLEAN run on {where} while printing the declared refusal marker "
            f"/{raw_unknown}/, so it cannot be read as having examined that input at all"
        )
    return ""


def _mismatch(expected: str, observed: str) -> str:
    """Name the expected/observed direction; preserve an explicit fallback for unlisted pairs."""
    return _MISMATCH.get((expected, observed), f"expected {expected} and observed {observed}")


# The manifest schema is closed; limits is canonical and _comment remains an accepted alias. (#1268)
CONTROL_KEYS = frozenset({
    "gate", "invocation", "good_exit", "cases", "anchors",
    "detect_signal", "unavailable_signal", "unknown_signal", "good_signal", "subject_kind",
    "mutations", "combinations", "battery", "battery_cwd",
    "limits", "_comment",
    # Only check-control-ci-deps consumes binaries demonstrably staged by the control itself. (#1407)
    "ci_deps_provided_by_invocation",
})

# Keep historical, constructed, synthetic and vendored anchor kinds distinct. (#1268)
ANCHOR_KINDS = frozenset({"historical", "constructed", "synthetic", "vendored"})
_HEX_SHA_RE = re.compile(r"[0-9a-f]{4,40}")  # git accepts a 4-character abbreviation


def _anchor_kind_problem(anchor: dict[str, str]) -> str | None:
    """Why an anchor's declared kind cannot be accepted, or None."""
    kind = anchor.get("kind")
    label = anchor.get("path", "?")
    if not isinstance(kind, str) or kind not in ANCHOR_KINDS:
        return (
            f"anchor {label} declares kind {kind!r}; a kind is one of "
            f"{', '.join(sorted(ANCHOR_KINDS))}, and an unread kind is refused"
        )
    if kind == "historical":
        if not _HEX_SHA_RE.fullmatch(str(anchor.get("sha", ""))):
            return f"anchor {label} is historical but its sha {anchor.get('sha')!r} is not a commit"
        if not anchor.get("origin"):
            return f"anchor {label} is historical but names no origin file"
    return None


def _anchor_label(anchor: dict[str, str], case_path: Path) -> str:
    """Identify the anchor path, kind and case; a constructed anchor may have no sha."""
    kind = anchor.get("kind", "?")
    sha = f" {anchor.get('sha')}" if kind == "historical" else ""
    return f"{anchor.get('path', '?')} ({kind}{sha}) on case {case_path.name}"


def _invoke(spec: list[str], gate: Path, case: Path, root: Path) -> tuple[int | None, str, str]:
    argv = [part.replace("{gate}", str(gate)).replace("{case}", str(case)) for part in spec]
    return _run(argv, root)


# Ignore interpreter-generated artifacts only through _tracking(). (#1239)
_DERIVED_BYTECODE_SUFFIXES = frozenset({".pyc", ".pyo"})


def _tracking(control_dir: Path, root: Path) -> tuple[str, list[str]]:
    """Check repository membership independently of discrimination; ignore only generated bytecode."""
    if not shutil.which("git"):
        return "unverified", []
    if not control_dir.is_dir():
        return "unverified", []
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--", str(control_dir)],
            capture_output=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):  # pragma: no cover - defensive
        return "unverified", []
    if out.returncode != 0:
        return "unverified", []
    tracked = {
        (root / p).resolve()
        for p in out.stdout.decode("utf-8", "replace").split("\0")
        if p
    }
    # Derived bytecode is not a control file; source files still require tracking. (#1239)
    on_disk = {
        p.resolve()
        for p in control_dir.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.relative_to(control_dir).parts
        and p.suffix not in _DERIVED_BYTECODE_SUFFIXES
    }
    missing = sorted(str(p.relative_to(root)) for p in (on_disk - tracked))
    if missing:
        shown = missing[:5]
        detail = [
            f"{len(missing)} file(s) under {control_dir.relative_to(root)} are NOT tracked, "
            "so this control does not exist in a clean clone: " + ", ".join(shown)
            + ("..." if len(missing) > len(shown) else "")
        ]
        return "UNTRACKED", detail
    return "tracked", []


def evaluate(directive_file: Path, control_rel: str, root: Path, verify_provenance: bool) -> Result:
    """Score discrimination, then verify every declared historical anchor despite early scoring returns."""
    res = _evaluate_control(directive_file, control_rel, root, verify_provenance)
    if verify_provenance:
        _verify_historical_anchors(res, root / control_rel, root)
    return res


def _historical_defect(anchor: dict[str, object]) -> str | None:
    """Refuse a historical anchor without a usable commit and origin."""
    sha = anchor.get("sha")
    if not isinstance(sha, str) or not _HEX_SHA_RE.fullmatch(sha) or set(sha) == {"0"}:
        return f"its sha {sha!r} names no commit"
    if not isinstance(anchor.get("origin"), str) or not anchor.get("origin"):
        return "it names no origin file"
    if not isinstance(anchor.get("path"), str) or not anchor.get("path"):
        return "it names no anchor file"
    return None


def _verify_historical_anchors(res: Result, control_dir: Path, root: Path) -> None:
    """Verify the full declared historical population, even when scoring never reached its anchors."""
    try:
        spec = json.loads((control_dir / "control.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # An unreadable manifest is already UNRESOLVED and has no declared anchor population.
        return
    anchors = spec.get("anchors", []) if isinstance(spec, dict) else None
    if not isinstance(anchors, list):
        res.details.append(
            "control.json's `anchors` is not a list, so its historical anchors cannot be "
            "enumerated, let alone compared with the commits they name"
        )
        if res.provenance != "MISMATCH":
            res.provenance = UNCOMPARED
        return
    words: list[str] = []
    for position, anchor in enumerate(anchors):
        # Skip only declared, recognized non-historical kinds; malformed declarations must remain visible.
        kind = anchor.get("kind") if isinstance(anchor, dict) else None
        if not isinstance(kind, str) or kind not in ANCHOR_KINDS:
            what = (f"declares kind {kind!r}" if isinstance(anchor, dict)
                    else f"is {type(anchor).__name__}, not an object")
            res.details.append(
                f"control.json's anchors[{position}] {what}, so it cannot be told whether it is "
                f"a historical anchor to compare with a commit"
            )
            words.append(UNCOMPARED)
            continue
        if kind != "historical":
            continue
        res.historical_registered += 1
        res.historical_retention_unknown += 1
        label = f"anchor {anchor.get('path', '?')} (historical {anchor.get('sha', '?')})"
        defect = _historical_defect(anchor)
        anchor_path = control_dir / str(anchor.get("path", ""))
        if defect is None and not anchor_path.is_file():
            # Verify missing anchors even when scoring exits early for an unavailable tool.
            defect = "the anchor file is missing"
        if defect is not None:
            res.historical_uncompared += 1
            words.append(UNCOMPARED)
            res.details.append(f"{label} could not be compared with the commit it names: {defect}")
            continue
        _HISTORICAL_COMPARED.pop(id(anchor), None)
        word = _provenance(anchor, anchor_path, root, True)
        words.append(word)
        retention, why = _HISTORICAL_RETENTION.get(id(anchor), (UNCOMPARED, ""))
        if retention == "ok":
            res.historical_on_main += 1
            res.historical_retention_unknown -= 1
        elif retention == OFF_MAIN:
            res.historical_off_main += 1
            res.historical_retention_unknown -= 1
        if why:
            res.details.append(f"{label}: {why}")
        if _HISTORICAL_COMPARED.pop(id(anchor), False):
            res.historical_compared += 1
        elif word == "MISMATCH":
            res.historical_unexamined += 1
        else:
            # Any other historical result means comparison could not be established.
            res.historical_uncompared += 1
            if word not in (UNCOMPARED, OFF_MAIN):
                words[-1] = UNCOMPARED
            res.details.append(
                f"{label} could not be compared with the commit it names: "
                f"{_uncompared_reason(anchor, root)}"
            )
    if "MISMATCH" in words:
        res.provenance = "MISMATCH"
    elif OFF_MAIN in words and res.provenance != "MISMATCH":
        res.provenance = OFF_MAIN
    elif UNCOMPARED in words and res.provenance not in ("MISMATCH", OFF_MAIN):
        res.provenance = UNCOMPARED


def _evaluate_control(directive_file: Path, control_rel: str, root: Path, verify_provenance: bool) -> Result:
    control_dir = (root / control_rel).resolve()
    res = Result(gate=str(directive_file.relative_to(root)), control_dir=control_rel, verdict=UNRESOLVED)

    # Record tracking before any scoring return, including failures.
    res.tracking, tracking_details = _tracking(control_dir, root)
    res.details.extend(tracking_details)

    manifest = control_dir / "control.json"
    if not manifest.is_file():
        res.details.append(f"no control.json at {control_rel}")
        return res
    try:
        spec = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        res.details.append(f"control.json unreadable: {exc}")
        return res

    # Reject unknown manifest keys rather than silently ignoring misspelled claims. (#1268)
    if not isinstance(spec, dict):
        res.details.append("control.json is not a JSON object")
        return res
    unknown_keys = sorted(set(spec) - CONTROL_KEYS)
    if unknown_keys:
        res.details.append(
            f"control.json carries unknown top-level key(s) {', '.join(unknown_keys)}; the schema "
            f"is closed ({', '.join(sorted(CONTROL_KEYS))}) - prose belongs under `limits`"
        )
        return res

    invocation: list[str] = spec.get("invocation", [])
    good_exit: int = int(spec.get("good_exit", 0))
    # Preserve the distinction between an absent cases key and an empty list.
    cases_declared = isinstance(spec.get("cases"), list)
    cases: list[dict[str, str]] = spec.get("cases") if cases_declared else []
    anchors: list[dict[str, str]] = spec.get("anchors", [])

    # The manifest chooses the invoked gate; discovery location binds its registration. (#1276)
    rule = _census_rule()
    if rule is None or not hasattr(rule, "parse_gate"):
        res.details.append(f"{CENSUS_GATE_REL} could not be loaded, so `gate` cannot be read")
        return res
    gate_ref, why = rule.parse_gate(spec.get("gate", ""))
    if gate_ref is None:
        res.details.append(why or "control.json `gate` could not be read")
        return res
    declared = gate_ref.file
    gate = (root / declared).resolve()
    if not gate.is_file():
        res.details.append(f"declared gate is absent from this checkout: {declared}")
        return res
    res.gate = declared if gate_ref.kind == "file" else f"{declared}:{gate_ref.target}"
    # A registration must live beside the gate it declares.
    if gate != directive_file.resolve():
        res.details.append(
            f"registration lives in {directive_file.name} but declares gate {res.gate}"
        )
        return res
    if gate_ref.kind == "file" and _makefile_registration(directive_file):
        # A Makefile registration must identify a rule, not an untyped file.
        res.details.append(
            f"a registration in {directive_file.name} must declare a typed make-target "
            "gate ({kind: make-target, file, target}), not the file"
        )
        return res
    if gate_ref.kind == "make-target":
        targets, why = adjacent_targets(directive_file, control_rel)
        if why is not None:
            res.details.append(why)
            return res
        if gate_ref.target not in targets:
            res.details.append(
                f"the registration for {control_rel} sits above target(s) {', '.join(targets)} "
                f"but declares target `{gate_ref.target}`"
            )
            return res
        # Bind invocation structurally to exactly the declared make target; wrappers are not equivalent. (#1276)
        why = make_invocation_problem(invocation)
        if why is not None:
            res.details.append(why)
            return res
        invocation = [str(part).replace("{target}", gate_ref.target) for part in invocation]
    # Absent invocation, absent cases and empty cases require different diagnostics. (#1085)
    if not invocation:
        res.details.append(
            "control.json names no `invocation`, so there is no way to run the gate"
        )
        return res
    if not cases_declared:
        res.details.append(
            "control.json declares no `cases` key at all, so there is nothing to run - "
            "which is a different defect from declaring an empty list, and from declaring "
            "a one-sided one"
        )
        return res
    if not cases:
        res.details.append(
            "control.json declares an EMPTY `cases` list, so nothing is exercised"
        )
        return res

    # A gate must declare detect_signal; exit status alone cannot distinguish detection from a crash. (#946)
    raw_subject = spec.get("subject_kind", GATE_SUBJECT)
    if raw_subject not in SUBJECT_KINDS:
        res.details.append(
            f"control.json declares subject_kind {raw_subject!r}, which is not one of "
            f"{list(SUBJECT_KINDS)}. It is refused rather than defaulted: a value this "
            f"harness does not recognise must not silently acquire the rules of one it does"
        )
        return res
    res.subject_kind = raw_subject

    raw_signal = spec.get("detect_signal", "")
    # Only omitted detect_signal is exempt for reporters; an invalid declared pattern still refuses.
    signal_omitted = "detect_signal" not in spec
    raw_unknown_peek = spec.get("unknown_signal", "")
    has_unknown = isinstance(raw_unknown_peek, str) and bool(raw_unknown_peek.strip())

    # Reporter refusal blindness needs unknown_signal; changing subject kind must not excuse invalid signals. (#946)
    if raw_subject == REPORTER_SUBJECT and signal_omitted:
        if not has_unknown:
            res.details.append(
                "control.json declares subject_kind 'reporter' with neither a detect_signal "
                "nor an unknown_signal, so a non-zero exit from this instrument cannot be "
                "told from a crash (issue #946). A reporter may omit detect_signal - it has "
                "no finding to mark - but it must then declare unknown_signal, because the "
                "requirement RELOCATES and does not lapse"
            )
            return res
        # A reporter without a detection claim gets a pattern that cannot match output.
        raw_signal = r"(?!x)x"
        signal_is_declared = False
    else:
        signal_is_declared = True

    if not isinstance(raw_signal, str) or not raw_signal.strip():
        res.details.append(
            "control.json declares no detect_signal, so a non-zero exit from this gate "
            "cannot be told from a crash (issue #946)"
        )
        return res
    try:
        signal = re.compile(raw_signal, re.MULTILINE)
    except re.error as exc:
        res.details.append(f"control.json detect_signal is not a usable regex: {exc}")
        return res
    # Reject signals matching empty output; they restore exit-only scoring. (#946)
    if signal_is_declared and signal.search(""):
        res.details.append(
            f"control.json detect_signal /{raw_signal}/ matches empty output, so it cannot "
            "separate a finding from a crash (issue #946)"
        )
        return res

    # Missing unavailable_signal excuses nothing; a declared pattern must be usable and nonempty-matching. (#946)
    raw_unavailable = spec.get("unavailable_signal", "")
    unavailable: re.Pattern[str] | None = None
    if raw_unavailable:
        if not isinstance(raw_unavailable, str) or not raw_unavailable.strip():
            res.details.append("control.json unavailable_signal is not a usable pattern")
            return res
        try:
            unavailable = re.compile(raw_unavailable, re.MULTILINE)
        except re.error as exc:
            res.details.append(f"control.json unavailable_signal is not a usable regex: {exc}")
            return res
        if unavailable.search(""):
            res.details.append(
                f"control.json unavailable_signal /{raw_unavailable}/ matches empty output, so "
                "every silent non-zero exit would be excused as a missing tool (issue #1117)"
            )
            return res

    # Missing unknown_signal excuses nothing; a declared pattern must distinguish refusal from silence. (#1129)
    raw_unknown = spec.get("unknown_signal", "")
    unknown_sig: re.Pattern[str] | None = None
    if raw_unknown:
        if not isinstance(raw_unknown, str) or not raw_unknown.strip():
            res.details.append("control.json unknown_signal is not a usable pattern")
            return res
        try:
            unknown_sig = re.compile(raw_unknown, re.MULTILINE)
        except re.error as exc:
            res.details.append(f"control.json unknown_signal is not a usable regex: {exc}")
            return res
        if unknown_sig.search(""):
            res.details.append(
                f"control.json unknown_signal /{raw_unknown}/ matches empty output, so every "
                "silent non-zero exit would be excused as a refusal (issue #1129)"
            )
            return res

    # good_signal is optional, but a present pattern must be usable, including when declared empty. (#1350)
    raw_good = spec.get("good_signal", "")
    good_sig: re.Pattern[str] | None = None
    if "good_signal" in spec:
        if not isinstance(raw_good, str) or not raw_good.strip():
            res.details.append("control.json good_signal is not a usable pattern")
            return res
        try:
            good_sig = re.compile(raw_good, re.MULTILINE)
        except re.error as exc:
            res.details.append(f"control.json good_signal is not a usable regex: {exc}")
            return res
        if good_sig.search(""):
            res.details.append(
                f"control.json good_signal /{raw_good}/ matches empty output, so a known-good run "
                "would be accepted on its exit code alone again (issue #1350)"
            )
            return res

    # A per-case expected_exit pins the specific verdict within its GOOD/BAD/UNKNOWN bucket. (#1395)
    case_expected_exit: dict[str, int] = {}
    for case in cases:
        raw_exit = case.get("expected_exit")
        if raw_exit is None:
            continue
        name = case["name"]
        if not isinstance(raw_exit, int) or isinstance(raw_exit, bool):
            res.details.append(f"control.json case {name!r}'s expected_exit is not an int")
            return res
        case_expect = case.get("expect")
        if case_expect == GOOD:
            if raw_exit != good_exit:
                res.details.append(
                    f"control.json case {name!r} is a GOOD case declaring expected_exit "
                    f"{raw_exit}, which disagrees with the control's own good_exit {good_exit} - "
                    "GOOD already means exit == good_exit, so a different value is incoherent"
                )
                return res
        elif raw_exit == good_exit:
            res.details.append(
                f"control.json case {name!r} is a {case_expect} case declaring expected_exit "
                f"{raw_exit}, the control's own good_exit - a {case_expect} case can never "
                "legitimately exit there"
            )
            return res
        case_expected_exit[name] = raw_exit

    # A declared per-case good_signal overrides the control-level GOOD pattern. (#1395)
    case_good_signal: dict[str, re.Pattern[str]] = {}
    for case in cases:
        raw_case_good = case.get("good_signal")
        if raw_case_good is None:
            continue
        name = case["name"]
        if case.get("expect") != GOOD:
            res.details.append(
                f"control.json case {name!r} declares good_signal on a {case.get('expect')} case. "
                "It is only meaningful on a GOOD case - _observe reads it only at the good exit "
                "code, which a non-GOOD case never reaches by definition"
            )
            return res
        if not isinstance(raw_case_good, str) or not raw_case_good.strip():
            res.details.append(f"control.json case {name!r}'s good_signal is not a usable pattern")
            return res
        try:
            compiled_case_good = re.compile(raw_case_good, re.MULTILINE)
        except re.error as exc:
            res.details.append(f"control.json case {name!r}'s good_signal is not a usable regex: {exc}")
            return res
        if compiled_case_good.search(""):
            res.details.append(
                f"control.json case {name!r}'s good_signal /{raw_case_good}/ matches empty "
                "output, so this case would be accepted on its exit code alone again"
            )
            return res
        case_good_signal[name] = compiled_case_good

    good_names = [case["name"] for case in cases if case.get("expect") == GOOD]
    if len(good_names) >= 2 and good_sig is None and not case_good_signal:
        res.details.append(
            f"WARNING: GOOD cases {', '.join(good_names)} share exit code {good_exit} "
            "with no control-level or per-case good_signal; their clean answers "
            "are indistinguishable"
        )

    # A gate control needs both GOOD and BAD cases; one-sided discrimination proves nothing.
    expects = {case.get("expect") for case in cases}
    unrecognised = expects - set(REGISTRABLE)
    if unrecognised:
        res.details.append(
            f"control.json has case(s) with an unknown expect value: {sorted(map(str, unrecognised))}"
        )
        return res
    # UNKNOWN cases require a usable refusal marker. (#1129)
    if UNKNOWN in expects and unknown_sig is None:
        res.details.append(
            "control.json registers an UNKNOWN case but declares no unknown_signal, so a "
            "refusal by this gate cannot be told from a crash (issue #1129)"
        )
        return res
    # Each case must resolve beneath its own control directory, including through symlinks. (#1157)
    control_root = control_dir.resolve()
    for case in cases:
        rel = str(case.get("input", ""))
        try:
            resolved = (control_dir / rel).resolve()
        except (OSError, RuntimeError):
            # Treat resolve() symlink-loop RuntimeError as an unresolved input, alongside OSError. (#1157)
            resolved = None
        if resolved is None or not resolved.is_relative_to(control_root):
            res.details.append(
                f"control.json case {case.get('name', rel)!r} has input {rel!r}, which resolves "
                f"outside its own control directory. A control is a unit: everything it needs "
                "lives under it, or a directory move breaks a registration that still looks valid"
            )
            return res

    # Absent anchor_expect requires agreement; an explicit clean expectation demonstrates refusal blindness. (#1157)
    for case in cases:
        declared = case.get("anchor_expect")
        if declared is None:
            continue
        if declared != "clean":
            res.details.append(
                f"control.json case {case.get('input')!r} declares anchor_expect "
                f"{declared!r}; the only value that changes anything is 'clean', and an "
                "unrecognised one would read as 'must agree' while looking deliberate"
            )
            return res
        # Allow anchor_expect: clean only on UNKNOWN cases, never GOOD or BAD. (#1157)
        if case.get("expect") != UNKNOWN:
            res.details.append(
                f"control.json case {case.get('input')!r} declares anchor_expect on a "
                f"{case.get('expect')} case. It is only meaningful on an UNKNOWN case, where "
                "agreement can be impossible by construction; elsewhere a disagreement is a "
                "defect in the ANCHOR, which INERT already names and no declaration repairs"
            )
            return res
        # The anchor expectation reason must be a nonblank string, not merely string-convertible. (#1157)
        reason = case.get("anchor_expect_reason")
        if not isinstance(reason, str) or not reason.strip():
            res.details.append(
                f"control.json case {case.get('input')!r} declares anchor_expect: clean with "
                "no anchor_expect_reason naming why this anchor cannot derive the population. "
                "Without that cost the field is a bypass for any inconvenient disagreement"
            )
            return res

    # Default to the gate blindness requirement; reporters use the refusal axis. (#1085)
    if GOOD not in expects:
        res.details.append("control.json registers no GOOD case, so a gate wedged at 'fail' would pass")
        return res

    if raw_subject == GATE_SUBJECT:
        if BAD not in expects:
            res.details.append(
                "control.json registers no BAD case, so nothing exercises the blindness"
            )
            return res
    else:
        # A reporter needs an UNKNOWN case whose anchor answers clean, not an invented BAD threshold. (#1196)
        qualifying = [
            c for c in cases
            if c.get("expect") == UNKNOWN and c.get("anchor_expect") == "clean"
        ]
        if not qualifying:
            res.details.append(
                "control.json declares subject_kind 'reporter' but registers no UNKNOWN "
                "case carrying `anchor_expect: clean`, so nothing exercises the blindness. "
                "A reporter demonstrates it on the refusal axis - an input this instrument "
                "refuses and the anchor answers clean - and 'reporter' is a second way to "
                "pay, never a waiver"
            )
            return res

    # Discrimination: judge each case using its declared signals and expectations.
    bad_cases: list[Path] = []
    # Adjudicate unavailability across the whole case population, not the first missing-tool report. (#1117)
    unavailable_cases: list[str] = []
    ran_cases: list[str] = []
    unavailable_reason = ""
    for case in cases:
        case_path = control_dir / case["input"]
        if not case_path.is_dir():
            res.details.append(f"case input missing: {case['input']}")
            return res
        expected = case["expect"]
        code, output, diag = _invoke(invocation, gate, case_path, root)
        if code is UNRUNNABLE:
            res.details.append(f"case {case['name']}: the gate could not be executed - {diag}")
            return res
        # Use this case's good_signal when present, otherwise the control's pattern. (#1395)
        effective_good_sig = case_good_signal.get(case["name"], good_sig)
        observed = _observe(code, good_exit, output, signal, unavailable, unknown_sig, effective_good_sig,
                            diagnostic=diag)
        res.details.append(
            f"case {case['name']}: expected={expected} observed={observed} (exit {code})"
            + (f" [stderr: {diag}]" if diag else "")
        )
        # Finding and refusal markers must identify different evidence before any case is scored. (#1129)
        if observed != UNAVAILABLE and _ambiguous(output, signal, unknown_sig):
            res.verdict = UNRESOLVED
            res.details.append(
                f"control.json unknown_signal /{raw_unknown}/ and detect_signal /{raw_signal}/ "
                f"BOTH match this gate's output on case {case['name']}, so a refusal and a "
                f"finding are the same evidence and cannot be told apart (issue #1129)"
            )
            return res
        # Check signal validity on every case; a broken GOOD run must not masquerade as gate blindness.
        if observed == GOOD and unavailable is not None and unavailable.search(output):
            res.verdict = UNRESOLVED
            res.details.append(
                f"control.json unavailable_signal /{raw_unavailable}/ also matches this gate's "
                f"CLEAN output on case {case['name']}, so it reports a working gate as "
                f"unexaminable"
            )
            return res
        # A refusal marker may not match a genuinely clean run. (#1129)
        if observed == GOOD and unknown_sig is not None and unknown_sig.search(output):
            res.verdict = UNRESOLVED
            res.details.append(
                f"control.json unknown_signal /{raw_unknown}/ also matches this gate's CLEAN "
                f"output on case {case['name']}, so it reports a working gate as having refused"
            )
            return res
        # Record unavailable cases without comparing them to input expectations.
        if observed == UNAVAILABLE:
            unavailable_cases.append(case["name"])
            if not unavailable_reason:
                # Report the line matching unavailable_signal, not an unrelated trailing diagnostic.
                unavailable_reason = diag
                if unavailable is not None:
                    for line in output.splitlines():
                        if unavailable.search(line):
                            unavailable_reason = line.strip()
                            break
            continue
        # A refusal does not establish tool presence; only completed GOOD or BAD observations do. (#1129)
        if observed in (GOOD, BAD):
            ran_cases.append(case["name"])
        if observed is UNSIGNALLED:
            res.verdict = UNSIGNALLED
            if code == good_exit:
                # Show the effective good_signal when an otherwise clean exit is UNSIGNALLED. (#1350)
                res.details.append(
                    f"the gate exited {code}, its good exit, without emitting its declared "
                    f"good_signal /{effective_good_sig.pattern if effective_good_sig else raw_good}/, "
                    f"so a clean answer cannot be told from a different one that exits the same way"
                )
            else:
                res.details.append(
                    f"the gate exited {code} without emitting its declared detection signal "
                    f"/{raw_signal}/, so this run cannot be told from a crash"
                )
            return res
        # A detection marker may not also identify the actual clean-run output.
        if signal_is_declared and expected == GOOD and observed == GOOD and signal.search(output):
            res.verdict = UNRESOLVED
            res.details.append(
                f"control.json detect_signal /{raw_signal}/ also matches this gate's known-GOOD "
                f"output, so it identifies a clean run as readily as a finding"
            )
            return res
        if observed != expected:
            res.verdict = BLIND
            res.details.append("the gate did not discriminate: it " + _mismatch(expected, observed))
            return res
        # Bucket agreement does not replace checking a declared per-case exit code. (#1395)
        case_exit = case_expected_exit.get(case["name"])
        if case_exit is not None and code != case_exit:
            res.verdict = BLIND
            res.details.append(
                f"the gate did not discriminate: case {case['name']} observed {expected} "
                f"correctly but exited {code}, not its registered expected_exit {case_exit} - "
                "the same bucket, a different verdict"
            )
            return res
        if expected == BAD:
            bad_cases.append(case_path)

    # A missing tool cannot simultaneously have completed another case; reject that contradiction. (#1117)
    if unavailable_cases and ran_cases:
        res.verdict = UNRESOLVED
        res.details.append(
            f"control.json unavailable_signal /{raw_unavailable}/ reports the gate's tool absent "
            f"on case(s) {', '.join(unavailable_cases)} while case(s) {', '.join(ran_cases)} "
            f"produced a real verdict through the same gate, so the tool was present. A missing "
            f"binary is missing for every case; this pattern is matching something else "
            f"(issue #1117)"
        )
        return res
    if unavailable_cases:
        res.verdict = UNAVAILABLE
        res.details.append(
            f"the gate reports its own tool is not installed, so case(s) "
            f"{', '.join(unavailable_cases)} examined nothing here. This control is UNEXAMINED, "
            f"not clean, and says nothing about the gate"
            + (f": {unavailable_reason}" if unavailable_reason else "")
        )
        return res

    # Anchors must demonstrate blindness and agree on the declared sanity population.
    if not anchors:
        res.verdict = UNPROVEN
        res.details.append("no anchor: nothing has demonstrated this control can fail")
        return res

    # Require anchor agreement except on the explicitly declared blindness cases; sanity must be nonvacuous. (#1129)
    sanity_cases = [
        (control_dir / c["input"], c["expect"], c.get("anchor_expect"), c["name"])
        for c in cases
        if c["expect"] in (GOOD, UNKNOWN)
    ]
    provenances: list[str] = []
    for anchor in anchors:
        anchor_path = control_dir / anchor["path"]
        if not anchor_path.is_file():
            res.verdict = UNRESOLVED
            res.details.append(f"anchor missing: {anchor['path']}")
            return res

        # Record and aggregate provenance before behavioral checks can return early.
        provenances.append(_provenance(anchor, anchor_path, root, verify_provenance))
        res.provenance = _aggregate_provenance(provenances)

        # Validate every anchor kind; unknown labels must not bypass provenance requirements. (#1268)
        kind_problem = _anchor_kind_problem(anchor)
        if kind_problem is not None:
            res.verdict = UNRESOLVED
            res.details.append(kind_problem)
            return res

        # An anchor crash is not proof of blindness; it must produce a recognizable observation. (#946)
        for case_path in bad_cases:
            code, output, diag = _invoke(invocation, anchor_path, case_path, root)
            if code is UNRUNNABLE:
                res.verdict = UNRESOLVED
                res.details.append(f"anchor {_anchor_label(anchor, case_path)} could not be executed - {diag}")
                return res
            observed = _observe(code, good_exit, output, signal, unavailable, unknown_sig, good_sig,
                                diagnostic=diag)
            # Validate the anchor's own refusal output independently of the current gate's output. (#1129)
            fault = _anchor_output_fault(
                output, observed, signal, unknown_sig, raw_unknown, raw_signal,
                "the known-bad input",
            )
            if fault:
                res.verdict = UNRESOLVED
                res.details.append(f"anchor {_anchor_label(anchor, case_path)} {fault}")
                return res
            # After every case ran, an anchor's missing-tool report is unresolved anchor evidence.
            if observed == UNAVAILABLE:
                res.verdict = UNRESOLVED
                res.details.append(
                    f"anchor {_anchor_label(anchor, case_path)} reports its tool absent on the known-bad input while "
                    f"the current gate ran, so it cannot be confirmed to have MISSED it"
                )
                return res
            # An anchor refusing BAD input has not caught it and must not be labeled INERT. (#1129)
            if observed == UNKNOWN:
                res.verdict = UNRESOLVED
                res.details.append(
                    f"anchor {_anchor_label(anchor, case_path)} REFUSED the known-bad input rather than examining "
                    f"it, so it cannot be confirmed to have MISSED it"
                    + (f" [stderr: {diag}]" if diag else "")
                )
                return res
            if observed is UNSIGNALLED:
                res.verdict = UNRESOLVED
                res.details.append(
                    f"anchor {_anchor_label(anchor, case_path)} exited {code} on the known-bad input without the "
                    f"declared {_missing_signal(code, good_exit)}, so it cannot be confirmed to have MISSED it "
                    f"(it may have crashed)"
                    + (f" [stderr: {diag}]" if diag else "")
                )
                return res
            if observed != GOOD:
                res.verdict = INERT
                res.details.append(
                    f"anchor {_anchor_label(anchor, case_path)} CAUGHT the known-bad input, so this control would "
                    "not notice the gate regressing to it"
                )
                return res
            res.details.append(
                f"anchor {_anchor_label(anchor, case_path)}: missed the known-bad input (blind, as required)"
            )

        for case_path, case_expect, anchor_expect, case_name in sanity_cases:
            # Name whether sanity checks GOOD or UNKNOWN input in the diagnostic.
            kind = "known-GOOD" if case_expect == GOOD else "known-UNEXAMINABLE"
            code, output, diag = _invoke(invocation, anchor_path, case_path, root)
            if code is UNRUNNABLE:
                res.verdict = UNRESOLVED
                res.details.append(f"anchor {_anchor_label(anchor, case_path)} could not be executed - {diag}")
                return res
            # Apply per-case good_signal overrides to anchors as well as the current gate. (#1395)
            effective_good_sig_for_case = case_good_signal.get(case_name, good_sig)
            observed = _observe(
                code, good_exit, output, signal, unavailable, unknown_sig, effective_good_sig_for_case,
                diagnostic=diag,
            )
            # Reject incoherent anchor output on sanity inputs as well as blindness inputs.
            fault = _anchor_output_fault(
                output, observed, signal, unknown_sig, raw_unknown, raw_signal,
                f"a {kind} input",
            )
            if fault:
                res.verdict = UNRESOLVED
                res.details.append(f"anchor {_anchor_label(anchor, case_path)} {fault}")
                return res
            if observed == UNAVAILABLE:
                res.verdict = UNRESOLVED
                res.details.append(
                    f"anchor {_anchor_label(anchor, case_path)} reports its tool absent on a {kind} input while "
                    f"the current gate ran, so the anchor-sanity check cannot be resolved"
                )
                return res
            if observed is UNSIGNALLED:
                res.verdict = UNRESOLVED
                res.details.append(
                    f"anchor {_anchor_label(anchor, case_path)} exited {code} on a {kind} input without the "
                    f"declared {_missing_signal(code, good_exit)}, so the anchor-sanity check cannot be resolved "
                    f"(it may have crashed)"
                    + (f" [stderr: {diag}]" if diag else "")
                )
                return res
            # Without anchor_expect, require the gate's verdict; clean explicitly changes only the declared case.
            expected = GOOD if anchor_expect == "clean" else case_expect
            if observed != expected:
                if anchor_expect == "clean":
                    # Sanity disagreement is unresolved evidence, distinct from an insufficiently blind INERT anchor.
                    res.verdict = UNRESOLVED
                    res.details.append(
                        f"anchor {_anchor_label(anchor, case_path)} is declared blind on a {kind} input "
                        f"(anchor_expect: clean) but observed {observed}, so it CAN derive the "
                        "population the declaration says it cannot. The recorded "
                        "anchor_expect_reason is stale: correct the registration rather than "
                        "replacing the anchor"
                    )
                    return res
                res.verdict = INERT
                res.details.append(
                    f"anchor {_anchor_label(anchor, case_path)} disagrees with the current gate on a {kind} input "
                    f"(anchor observed {observed}, the gate {case_expect}), "
                    "so it differs for reasons beyond the blindness under test"
                )
                return res

    res.verdict = PASS
    return res


def _headline(
    results: list[Result],
    census: Census,
    members: int | None,
    nonmembers: list[str] | None,
    whence: str,
    registered: int | None = None,
) -> str:
    """Describe the relationship between registered controls and enumerated subjects, not a misleading fraction."""
    discriminating = len(results)
    total = discriminating if registered is None else registered
    if census.rows is None:
        return (
            f"{discriminating} discriminating control(s) of {total} registered, against an "
            f"UNKNOWN universe ({whence}) - this is a sample, and how large a sample "
            "cannot be said"
        )
    if members is None or nonmembers is None:
        return (
            f"{total} registered; how many are among the {census.rows} enumerated "
            f"instruments ({whence}) is UNKNOWN - {census.disagreement or 'the census subjects could not be read'}"
        )

    excluded_controlled, neither = split_nonmembers(nonmembers, census)
    parts = []
    if excluded_controlled:
        parts.append(
            f"{len(excluded_controlled)} excluded from the census but controlled "
            f"({', '.join(excluded_controlled)})"
        )
    if neither:
        parts.append(f"{len(neither)} registered in NEITHER census table ({', '.join(neither)})")
    outside = ", ".join(parts) if parts else "none registered outside the census"
    composition = (
        ""
        if census.external is None
        else (
            f"; the denominator is {census.rows - census.external} registrable + "
            f"{census.external} external subject(s) with no file under scripts/ for a "
            "marker, reachable only by wrapping"
        )
    )
    return (
        f"{total} registered, {members} of {census.rows} enumerated instruments "
        f"({whence}) carry a control that discriminates, {outside}{composition}; "
        f"discovery reads {discovery_scope()}"
    )


def _aggregate_provenance(values: list[str]) -> str:
    """Keep MISMATCH dominant; ok requires every anchor to establish its provenance."""
    if not values:
        return "unverified"
    if "MISMATCH" in values:
        return "MISMATCH"
    if OFF_MAIN in values:
        return OFF_MAIN
    if UNCOMPARED in values:
        return UNCOMPARED
    return "ok" if all(value == "ok" for value in values) else "unverified"


#: NEGATIVE-CONTROL: controls/check-negative-controls-provenance
# Requested historical comparisons that cannot run are UNCOMPARED, never ordinary unverified provenance. (#1732)
UNCOMPARED = "UNCOMPARED"
OFF_MAIN = "OFF_MAIN"

# Track actual byte comparisons separately from the aggregate provenance word.
_HISTORICAL_COMPARED: dict[int, bool] = {}
_HISTORICAL_RETENTION: dict[int, tuple[str, str]] = {}
_MAIN_ANCESTORS: dict[tuple[Path, str], frozenset[str]] = {}


def _main_ancestry(anchor: dict[str, str], root: Path) -> tuple[str, str]:
    """Prove retention by an explicit main snapshot; HEAD and remote freshness are not inferred."""
    try:
        def git(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                                  text=True, timeout=30, check=False)

        shallow = git("rev-parse", "--is-shallow-repository")
        if shallow.returncode != 0 or shallow.stdout.strip() not in {"true", "false"}:
            return UNCOMPARED, "main ancestry is unknown: repository history could not be read"
        if shallow.stdout.strip() == "true":
            return UNCOMPARED, "main ancestry is unknown in a shallow clone; fetch full main history"
        default = git("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
        if default.returncode == 0 and default.stdout.strip() != "refs/remotes/origin/main":
            return UNCOMPARED, "main ancestry is unknown: origin's default branch is not main"
        if default.returncode not in (0, 1):
            return UNCOMPARED, "main ancestry is unknown: origin's default reference could not be read"
        for ref in ("refs/remotes/origin/main", "refs/heads/main"):
            present = git("show-ref", "--verify", "--quiet", ref)
            if present.returncode == 1:
                continue
            if present.returncode != 0:
                return UNCOMPARED, f"main ancestry is unknown: {ref} could not be read"
            tip = git("rev-parse", "--verify", ref + "^{commit}")
            if tip.returncode != 0 or not tip.stdout.strip():
                return UNCOMPARED, f"main ancestry is unknown: {ref} does not resolve to a commit"
            main_sha = tip.stdout.strip()
            # Complete main ancestry can establish off-main status even when the side-branch object is absent.
            cache_key = (root.resolve(), main_sha)
            ancestors = _MAIN_ANCESTORS.get(cache_key)
            if ancestors is None:
                history = git("rev-list", main_sha)
                ancestors = frozenset(history.stdout.splitlines())
                if history.returncode != 0 or main_sha not in ancestors:
                    return UNCOMPARED, f"main ancestry is unknown: could not enumerate {ref} at {main_sha}"
                _MAIN_ANCESTORS[cache_key] = ancestors
            matches = [sha for sha in ancestors if sha.startswith(anchor["sha"])]
            if len(matches) == 1:
                return "ok", ""
            if not matches:
                return OFF_MAIN, (f"{anchor['sha']} is not an ancestor of {ref} at {main_sha}; "
                                  "fetch current main or register an artifact retained by main")
            return UNCOMPARED, f"main ancestry is unknown: ambiguous commit prefix in {ref}"
        return UNCOMPARED, "main ancestry is unknown: no main reference; fetch origin/main (HEAD is not main)"
    except (OSError, subprocess.SubprocessError):
        return UNCOMPARED, "main ancestry is unknown: git could not complete the comparison"


def _uncompared_reason(anchor: dict[str, str], root: Path) -> str:
    """Why a historical anchor could not be compared. Read-only, best effort."""
    if not shutil.which("git"):
        return "git is not on PATH"
    try:
        shallow = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--is-shallow-repository"],
            capture_output=True, text=True, timeout=30, check=False,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        shallow = ""
    where = f"{anchor.get('sha', '?')}:{anchor.get('origin', '?')}"
    if shallow == "true":
        return (f"{where} is not in this clone, which is shallow - deepen it "
                "(git fetch --unshallow origin) and re-run")
    return f"{where} does not exist in this repository's history"


def _provenance(anchor: dict[str, str], anchor_path: Path, root: Path, verify: bool) -> str:
    """Establish byte equality and historical main retention; a manifest digest alone cannot earn ok."""
    _HISTORICAL_RETENTION.pop(id(anchor), None)
    digest = hashlib.sha256(anchor_path.read_bytes()).hexdigest()
    if digest != anchor.get("sha256", ""):
        return "MISMATCH"
    if not verify:
        return "unverified"
    # Only a real historical commit can be compared; the zero placeholder names none.
    historical = (anchor.get("kind") == "historical" and bool(anchor.get("origin"))
                  and anchor.get("sha") not in (None, "", "0000000", "n/a"))
    could_not_look = UNCOMPARED if historical else "unverified"
    if not shutil.which("git"):
        return could_not_look
    # Synthetic anchors have no historical artifact; validate their recipe rather than
    # claiming a git comparison. (#1157)
    if anchor.get("kind") == "synthetic" or anchor.get("sha") in ("0000000", "n/a", ""):
        return "unverified"
    # Missing historical sha/origin is a named refusal, not a crash; constructed anchors need neither. (#1719)
    if not anchor.get("sha") or not anchor.get("origin"):
        return "unverified"
    # Prove object existence before git show; a successful empty show is not an existence proof. (#1157)
    if historical:
        _HISTORICAL_RETENTION[id(anchor)] = _main_ancestry(anchor, root)
    absent_word = (OFF_MAIN if _HISTORICAL_RETENTION.get(id(anchor), (None, ""))[0] == OFF_MAIN
                   else could_not_look)
    try:
        probe = subprocess.run(
            ["git", "-C", str(root), "cat-file", "-e", f"{anchor['sha']}:{anchor['origin']}"],
            capture_output=True, timeout=30, check=False,
        )
        if probe.returncode != 0:
            return absent_word
        out = subprocess.run(
            ["git", "-C", str(root), "show", f"{anchor['sha']}:{anchor['origin']}"],
            capture_output=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):  # pragma: no cover - defensive
        return absent_word
    if out.returncode != 0:
        return absent_word
    if historical:
        _HISTORICAL_COMPARED[id(anchor)] = True
    if hashlib.sha256(out.stdout).hexdigest() != digest:
        return "MISMATCH"
    if historical:
        return _HISTORICAL_RETENTION[id(anchor)][0]
    return "ok"


def main(argv: list[str] | None = None) -> int:
    _MAIN_ANCESTORS.clear()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--strict", action="store_true", help="exit non-zero on anything that is not PASS")
    # --strict refuses UNAVAILABLE; --allow-unavailable explicitly names and tolerates only that verdict. (#1117)
    parser.add_argument(
        "--allow-unavailable",
        action="store_true",
        help="with --strict: do not fail on UNAVAILABLE (a gate whose own tool is absent); "
             "report it as unexamined instead",
    )
    parser.add_argument("--verify-provenance", action="store_true",
                        help="compare anchor bytes and verify historical retention by main")
    parser.add_argument("--quiet", action="store_true", help="contract lines only")
    # --control narrows this run; an unmatched selector must not quietly score the whole register. (#970)
    parser.add_argument("--control", default=None, metavar="REL",
                        help="evaluate only the control registered at this path "
                             "(e.g. controls/shellcheck-gate); refuses if it matches nothing")
    args = parser.parse_args(argv)

    root: Path = args.root.resolve()
    stamp = _source_stamp(root)
    registrations = discover(root)

    if args.control is not None:
        wanted = args.control.rstrip("/")
        registrations = [pair for pair in registrations if pair[1].rstrip("/") == wanted]
        if not registrations:
            print("NEGATIVE_CONTROL_SOURCE: " + stamp)
            print("NEGATIVE_CONTROL_REGISTERED: 0")
            print(f"negative-controls: --control {args.control!r} matched no registration - "
                  "nothing was checked. This is UNCHECKED, not clean.", file=sys.stderr)
            return 1

    # Print the tree's denominator on every exit, including empty discovery. (#979)
    census = instrument_census(root)
    universe, whence = census.rows, census.whence
    universe_line = f"NEGATIVE_CONTROL_UNIVERSE: {universe if universe is not None else 'unknown'}"

    # Print the actual discovery scope beside the registration count. (#1036)
    scope_line = f"NEGATIVE_CONTROL_DISCOVERY_SCOPE: {discovery_scope()}"
    # Unread discovery sources fail strict mode rather than becoming absent registrations. (#1276)
    unread_sources = list(DISCOVERY_UNREAD)
    for why in unread_sources:
        scope_line += f"\nNEGATIVE_CONTROL_DISCOVERY_UNREAD: {why}"

    if not registrations:
        print("NEGATIVE_CONTROL_SOURCE: " + stamp)
        print("NEGATIVE_CONTROL_REGISTERED: 0")
        print(universe_line)
        print(scope_line)
        print("NEGATIVE_CONTROL_UNAVAILABLE: 0")
        print("negative-controls: no gate carries a registration - nothing was checked. "
              "This is UNCHECKED, not clean.")
        return 1 if args.strict else 0

    results = [evaluate(gate, rel, root, args.verify_provenance) for gate, rel in registrations]
    # Report REGISTERED before scoring so failing runs retain their population.
    print(f"NEGATIVE_CONTROL_REGISTERED: {len(registrations)}")
    print(universe_line)
    print(scope_line)
    # Report the UNAVAILABLE count on every run, including zero. (#1117)
    unavailable_results = [r for r in results if r.verdict == UNAVAILABLE]
    print(f"NEGATIVE_CONTROL_UNAVAILABLE: {len(unavailable_results)}")

    # Resolve registrations against census subjects so the numerator describes the denominator. (#1036)
    members, nonmembers = census_membership(registrations, census, root)
    print(f"NEGATIVE_CONTROL_CENSUS_MEMBERS: {'unknown' if members is None else members}")
    print(f"NEGATIVE_CONTROL_CENSUS_NONMEMBERS: "
          f"{'unknown' if nonmembers is None else len(nonmembers)}")
    for name in nonmembers or []:
        print(f"NEGATIVE_CONTROL_CENSUS_NONMEMBER: {name}")
    # A registration in neither table fails strict mode; excluded-but-controlled remains named separately. (#1276)
    excluded_controlled, refused_nonmembers = split_nonmembers(nonmembers, census)
    for name in excluded_controlled:
        print(f"NEGATIVE_CONTROL_CENSUS_EXCLUDED_CONTROLLED: {name}")
    for name in refused_nonmembers:
        print(f"NEGATIVE_CONTROL_CENSUS_NONMEMBER_REFUSED: {name} - registered, but named by "
              "neither the census nor the exclusions; add a row, or remove the registration")
    if census.disagreement:
        print(f"NEGATIVE_CONTROL_CENSUS_UNREAD: {census.disagreement}")
    print(f"NEGATIVE_CONTROL_UNIVERSE_EXTERNAL: "
          f"{'unknown' if census.external is None else census.external}")
    registrable = (
        None if census.rows is None or census.external is None
        else census.rows - census.external
    )
    print(f"NEGATIVE_CONTROL_UNIVERSE_REGISTRABLE: "
          f"{'unknown' if registrable is None else registrable}")

    for res in results:
        print(f"NEGATIVE_CONTROL_GATE: {res.gate}")
        # Name the control directory as well as the gate; one gate can carry several registrations. (#1117)
        print(f"NEGATIVE_CONTROL_CONTROL: {res.control_dir}")
        print(f"NEGATIVE_CONTROL_SOURCE: {stamp}")
        for line in res.details:
            print(f"NEGATIVE_CONTROL_DETAIL: {line}")
        print(f"NEGATIVE_CONTROL_PROVENANCE: {res.provenance}")
        print(f"NEGATIVE_CONTROL_TRACKING: {res.tracking}")
        print(f"NEGATIVE_CONTROL_VERDICT: {res.verdict}")

    # Tracking and verdict fail independently; allow-unavailable excuses only environment unavailability. (#978)
    excused = (
        {id(r) for r in unavailable_results if r.tracking != "UNTRACKED"}
        if (args.strict and args.allow_unavailable)
        else set()
    )
    # Provenance fails independently of discrimination and tracking; no early scoring return may hide it. (#1157)
    def _provenance_failure(r: Result) -> bool:
        # Non-strict stays advisory but must not summarize an unestablished provenance request as ok.
        return r.provenance in ("MISMATCH", OFF_MAIN, UNCOMPARED)

    failing = [
        r for r in results
        if ((r.verdict != PASS or r.tracking == "UNTRACKED") and id(r) not in excused)
        or _provenance_failure(r)
    ]
    if args.verify_provenance and not args.quiet:
        # Report both compared and uncompared populations, not a bare comparison count.
        registered = sum(r.historical_registered for r in results)
        print("NEGATIVE_CONTROL_PROVENANCE_RETENTION: "
              f"on_main={sum(r.historical_on_main for r in results)} "
              f"off_main={sum(r.historical_off_main for r in results)} "
              f"unknown={sum(r.historical_retention_unknown for r in results)}")
        compared = sum(r.historical_compared for r in results)
        uncompared = sum(r.historical_uncompared for r in results)
        unexamined = sum(r.historical_unexamined for r in results)
        print()
        if registered == 0:
            print("NEGATIVE_CONTROL_PROVENANCE_HISTORICAL: compared=0 uncompared=0 - no "
                  "historical anchor is registered here, so there was nothing to compare")
        else:
            never = (f"; {unexamined} never reached the comparison (its bytes already disagree "
                     "with the recorded digest)") if unexamined else ""
            print(f"NEGATIVE_CONTROL_PROVENANCE_HISTORICAL: compared={compared} "
                  f"uncompared={uncompared} - of {registered} historical anchor(s) registered, "
                  f"{compared} byte-compared with the commit they name{never}")
    if not args.quiet:
        print()
        if failing:
            for res in failing:
                # Name the failed axis even when the discrimination verdict is PASS. (#1061)
                axes = [res.verdict] if res.verdict != PASS and id(res) not in excused else []
                if res.tracking == "UNTRACKED":
                    axes.append("UNTRACKED")
                if res.provenance == "MISMATCH":
                    axes.append("PROVENANCE:MISMATCH")
                if res.provenance == OFF_MAIN:
                    axes.append("PROVENANCE:OFF_MAIN")
                if res.provenance == UNCOMPARED:
                    axes.append("PROVENANCE:UNCOMPARED")
                print(f"negative-controls: {res.gate} -> {'/'.join(axes) or res.verdict}")
                for line in res.details:
                    print(f"    {line}")
        else:
            # Build summary claims from this run's populations and their census relationship. (#946)
            discriminating = [r for r in results if r.verdict == PASS]
            disc_registrations = [
                reg for reg, res in zip(registrations, results) if res.verdict == PASS
            ]
            disc_members, disc_nonmembers = census_membership(disc_registrations, census, root)
            headline = _headline(
                discriminating, census, disc_members, disc_nonmembers, whence,
                registered=len(registrations),
            )
            # Name gate/reporter counts; subject kind is an author declaration,
            # not independently inferred assurance. (#1085)
            gate_rs = [r for r in discriminating if r.subject_kind == GATE_SUBJECT]
            reps = [r for r in discriminating if r.subject_kind == REPORTER_SUBJECT]

            # Construct the detection claim only from the cases that actually require detection signals.
            claims: list[str] = []
            if gate_rs:
                claims.append(
                    f"{len(gate_rs)} gate control(s), each reporting its declared detection "
                    f"signal on the known-bad input and demonstrated against an anchor that "
                    f"misses it"
                )
            if reps:
                claims.append(
                    f"{len(reps)} reporter control(s) ("
                    + ", ".join(sorted(r.control_dir for r in reps))
                    + "), each REFUSING an input its anchor answers clean - a reporter has no "
                      "known-bad input to detect, so it demonstrates blindness on the refusal "
                      "axis instead"
                )
            if not claims:
                claims.append("0 gate control(s) and 0 reporter control(s)")
            print(f"negative-controls: ok - {headline}; " + "; ".join(claims))
    # Name unexamined controls even on failing runs; a tolerated environment verdict is not a pass.
    if unavailable_results and not args.quiet:
        print()
        print(
            f"negative-controls: {len(unavailable_results)} control(s) NOT EXAMINED here - the "
            f"gate's own tool is not installed. This is unexamined, not clean:"
        )
        for res in unavailable_results:
            print(f"    {res.gate} -> UNAVAILABLE")
            for line in res.details:
                if "not installed" in line:
                    print(f"        {line}")
    if refused_nonmembers and not args.quiet:
        print(f"negative-controls: {len(refused_nonmembers)} registration(s) in NEITHER census "
              f"table: {', '.join(refused_nonmembers)}")
    if unread_sources and not args.quiet:
        print(f"negative-controls: {len(unread_sources)} discovery source(s) could not be read - "
              "their registrations are UNREAD, not absent: " + "; ".join(unread_sources))
    return 1 if ((failing or refused_nonmembers or unread_sources) and args.strict) else 0


if __name__ == "__main__":
    raise SystemExit(main())
