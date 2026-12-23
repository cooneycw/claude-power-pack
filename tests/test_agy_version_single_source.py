"""Single-source guard for trusted Antigravity (agy) CLI versions (#2189).

``lib/agy_run.py``'s ``AGY_MEASURED_VERSIONS`` tuple (#2188) is the sole source
of truth for trusted ``agy`` CLI versions. Docs, command guides, controls, and
tests must not hard-code current version pins so that adding a measured version
touches only ``lib/agy_run.py``, its MANIFEST, regenerated mirrors, and the new
live measurement log.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from lib import agy_run

ROOT = Path(__file__).resolve().parents[1]

# Paths excluded because they are point-in-time historical records, not live
# claims of the currently trusted agy version pin. Each entry is (prefix, reason).
EXCLUDED_PATH_PREFIXES: tuple[tuple[str, str], ...] = (
    ("docs/measurements/", "timestamped live measurement logs and probe records"),
    ("docs/flow-runs/", "historical per-issue plan, as-read, and lanes-demonstrated records"),
    ("CHANGELOG.md", "immutable release history recording versions shipped in past releases"),
    (".specify/", "point-in-time feature specifications written against a past CLI"),
    ("docs/decisions/", "immutable architecture decision records citing historical observations"),
    ("docs/plans/", "point-in-time design plans for past or non-agy targets"),
)

# Historical-anchor patterns distinguishing empirical past-measurement citations
# from live current-pin claims. Each entry is (name, regex, reason).
HISTORICAL_ANCHOR_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "measurement_log_ref",
        re.compile(r"(?:docs/)?measurements/agy-run/|\b20[0-9]{2}-[0-9]{2}-[0-9]{2}-live-"),
        "cites a dated live measurement log under docs/measurements/agy-run/",
    ),
    (
        "iso_date",
        re.compile(r"\b20[0-9]{2}-[0-9]{2}-[0-9]{2}\b"),
        "anchors the version citation to an explicit calendar measurement date",
    ),
    (
        "past_measurement_phrase",
        re.compile(
            r"(?i)\b(?:"
            r"re-?measured"
            r"|measured\s+(?:on|in|with|against)"
            r"|modelling\s+measured"
            r"|argv\s+measured"
            r"|verified\s+write/command\s+denials\s+live"
            r"|not\s+re-?verified\s+live\s+on"
            r"|unmeasured\s+on"
            r"|static\s+measurement"
            r"|previously\s+pinned"
            r"|live-measured\s+evidence"
            r")\b"
        ),
        "explicitly qualifies the version as a past empirical observation",
    ),
)

# Rule A1: narrow, explicit current-pin claim phrases in prose/command docs.
# Catches both current members of AGY_MEASURED_VERSIONS and stale past pins
# (such as 1.5.30) without matching unrelated 1.x.y tool versions.
PIN_CLAIM_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "pinned_agy_literal",
        re.compile(r"(?i)\bpinned(?:\s+to)?\s+`?agy`?\s+`?1\.[0-9]+\.[0-9]+`?\b"),
        "claims a literal agy version as the current pin",
    ),
    (
        "pinned_version_paren",
        re.compile(r"(?i)\b(?:pinned|strict)\s+version(?:\s+pin)?\s*\(\s*`?1\.[0-9]+\.[0-9]+`?\s*\)"),
        "claims a literal version inside a pinned-version phrase",
    ),
    (
        "pinned_antigravity_cli",
        re.compile(r"(?i)\bpinned\s+Antigravity\s+CLI\s*\(\s*`?agy\s+1\.[0-9]+\.[0-9]+`?\s*\)"),
        "claims a literal Antigravity CLI version as pinned",
    ),
    (
        "install_antigravity_cli",
        re.compile(r"(?i)\bInstall\s+Antigravity\s+CLI\s*\(\s*`?agy\s+1\.[0-9]+\.[0-9]+`?\s*\)"),
        "instructs installing a hard-coded literal agy version",
    ),
    (
        "anything_but_version_fails",
        re.compile(r"(?i)\banything\s+but\s+`?1\.[0-9]+\.[0-9]+`?\s+fails\b"),
        "claims a single literal version is the only accepted version",
    ),
    (
        "non_version_agy",
        re.compile(r"(?i)\bnon-`?1\.[0-9]+\.[0-9]+`?\s+`?agy`?\b"),
        "claims a single literal version is the only accepted agy",
    ),
    (
        "inline_measured_versions_literal",
        re.compile(r"AGY_MEASURED_VERSIONS[^.\n]{0,40}\b1\.[0-9]+\.[0-9]+\b"),
        "restates AGY_MEASURED_VERSIONS members inline in prose",
    ),
    (
        "integration_header_agy_literal",
        re.compile(r"(?i)\bintegration\s+for\s+Antigravity\s*\(\s*`?agy\s+1\.[0-9]+\.[0-9]+`?"),
        "states a hard-coded literal agy version as the integration target",
    ),
)

# Docs dedicated exclusively to agy where any unanchored member of
# AGY_MEASURED_VERSIONS is an agy version reference even if the line omits "agy".
AGY_DEDICATED_DOC_PREFIXES: tuple[str, ...] = (
    ".claude/commands/agy/",
    "docs/scripts/agy-",
    "docs/ANTIGRAVITY_SETUP.md",
)

# Rule B: control files and agy test modules that must derive accepted/refused
# versions from lib.agy_run.AGY_MEASURED_VERSIONS rather than hard-coding them.
# In addition to these exact modules, scan_repository() automatically scans
# every tracked file under controls/agy-run/ and every tests/test_agy*.py
# (except this guard module, whose self-tests contain intentional synthetic pins).
CONTROL_AND_TEST_EXACT_FILES: tuple[str, ...] = (
    "tests/test_antigravity_capability_integration.py",
    "tests/test_cpp_harness_probe.py",
)

SELF_GUARD_FILE = "tests/test_agy_version_single_source.py"

_AGY_LINE_CONTEXT_RE = re.compile(r"(?i)(?:(?<![a-z0-9])agy(?![a-z0-9])|\bantigravity\b)")


def is_excluded_doc_path(rel_path: str) -> bool:
    """Return True if rel_path falls under an explicitly excluded historical path."""
    return any(rel_path == prefix or rel_path.startswith(prefix) for prefix, _ in EXCLUDED_PATH_PREFIXES)


def has_historical_anchor(line: str) -> bool:
    """Return True if line explicitly anchors a version literal as past evidence."""
    return any(pattern.search(line) for _, pattern, _ in HISTORICAL_ANCHOR_PATTERNS)


def _version_literal_re(versions: tuple[str, ...]) -> re.Pattern[str]:
    joined = "|".join(re.escape(v) for v in versions)
    return re.compile(rf"(?<![0-9.])(?:{joined})(?![0-9.])")


def _paragraph_slice(lines: list[str], idx: int) -> str:
    """Return the contiguous non-blank paragraph window (+/-2 lines) around idx."""
    start = idx
    while start > max(0, idx - 2) and lines[start - 1].strip():
        start -= 1
    end = idx + 1
    while end < min(len(lines), idx + 3) and lines[end].strip():
        end += 1
    return "\n".join(lines[start:end])


def _has_past_measurement_phrase(line: str) -> bool:
    for name, pattern, _reason in HISTORICAL_ANCHOR_PATTERNS:
        if name == "past_measurement_phrase" and pattern.search(line):
            return True
    return False


def scan_doc_lines(
    rel_path: str,
    lines: list[str],
    measured_versions: tuple[str, ...],
) -> list[str]:
    """Scan one markdown document for Rule A1 (pin-claim phrases) and Rule A2 (set members)."""
    if is_excluded_doc_path(rel_path):
        return []
    version_re = _version_literal_re(measured_versions)
    is_dedicated = any(
        rel_path == prefix or rel_path.startswith(prefix) for prefix in AGY_DEDICATED_DOC_PREFIXES
    )
    findings: list[str] = []
    for idx, line in enumerate(lines):
        lineno = idx + 1
        window = _paragraph_slice(lines, idx)
        # Historical anchors must sit on the line itself (never inherited from a
        # neighbouring line) so a nearby date or log reference cannot hide a pin claim.
        anchored_on_line = has_historical_anchor(line)
        agy_context = is_dedicated or bool(_AGY_LINE_CONTEXT_RE.search(window))
        a1_hit = False
        if agy_context:
            for rule_name, pattern, _reason in PIN_CLAIM_PATTERNS:
                if pattern.search(line):
                    # Only an explicit past-measurement phrase (never a bare ISO date)
                    # can qualify "Measured with the pinned agy 1.5.30 (#2112)".
                    if rule_name == "pinned_agy_literal" and _has_past_measurement_phrase(line):
                        continue
                    findings.append(f"{rel_path}:{lineno}: [A1:{rule_name}] {line.strip()}")
                    a1_hit = True
                    break
        if a1_hit:
            continue
        if agy_context and version_re.search(line) and not anchored_on_line:
            findings.append(f"{rel_path}:{lineno}: [A2:measured_version_literal] {line.strip()}")
    return findings


def scan_code_or_fixture_lines(
    rel_path: str,
    lines: list[str],
    measured_versions: tuple[str, ...],
) -> list[str]:
    """Rule B: detect members of AGY_MEASURED_VERSIONS hard-coded in agy controls/tests."""
    version_re = _version_literal_re(measured_versions)
    is_fixture = rel_path.endswith(".fixture")
    findings: list[str] = []
    for lineno, line in enumerate(lines, 1):
        if not version_re.search(line):
            continue
        stripped = line.lstrip()
        # Allow pure comments/docstrings/metadata prose citing dated measurement logs or past observations.
        if not is_fixture and has_historical_anchor(line) and (
            rel_path.endswith("control.json")
            or stripped.startswith("#")
            or stripped.startswith('"""')
            or not any(ch in line for ch in ("=", "(", "["))
        ):
            continue
        findings.append(f"{rel_path}:{lineno}: [B:control_or_test_literal] {line.strip()}")
    return findings


def tracked_files(repo_root: Path = ROOT) -> list[str]:
    """List tracked files in repo_root via git ls-files (fails loudly on error/empty)."""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    files = [line for line in proc.stdout.splitlines() if line]
    assert files, f"git ls-files returned empty file list for {repo_root}"
    return files


def _is_rule_b_target(rel_path: str) -> bool:
    if rel_path == SELF_GUARD_FILE:
        return False
    if rel_path in CONTROL_AND_TEST_EXACT_FILES:
        return True
    if rel_path.startswith("controls/agy-run/"):
        return True
    return rel_path.startswith("tests/test_agy") and rel_path.endswith(".py")


def scan_repository(
    repo_root: Path = ROOT,
    measured_versions: tuple[str, ...] | None = None,
) -> list[str]:
    """Run Rule A1/A2 across tracked .md files and Rule B across agy controls/tests."""
    versions = agy_run.AGY_MEASURED_VERSIONS if measured_versions is None else measured_versions
    assert versions, "AGY_MEASURED_VERSIONS must be non-empty"
    files = tracked_files(repo_root)
    findings: list[str] = []
    for rel_path in files:
        if rel_path.endswith(".md"):
            text = (repo_root / rel_path).read_text(encoding="utf-8")
            findings.extend(scan_doc_lines(rel_path, text.splitlines(), versions))
        elif _is_rule_b_target(rel_path):
            text = (repo_root / rel_path).read_text(encoding="utf-8")
            findings.extend(scan_code_or_fixture_lines(rel_path, text.splitlines(), versions))
    return findings


def test_no_stale_agy_version_literals_in_tracked_docs_controls_or_tests():
    """lib/agy_run.py::AGY_MEASURED_VERSIONS is the sole place trusted agy versions are written."""
    findings = scan_repository(ROOT, agy_run.AGY_MEASURED_VERSIONS)
    assert not findings, (
        "Hard-coded trusted agy version literal(s) found outside lib/agy_run.py and historical records:\n"
        + "\n".join(f"  - {item}" for item in findings)
    )


def test_detector_constants_have_explicit_reasons():
    """Every exclusion prefix, historical anchor, and pin-claim rule carries a one-line reason."""
    assert EXCLUDED_PATH_PREFIXES
    for prefix, reason in EXCLUDED_PATH_PREFIXES:
        assert prefix and reason.strip()
    assert HISTORICAL_ANCHOR_PATTERNS
    for name, pattern, reason in HISTORICAL_ANCHOR_PATTERNS:
        assert name and isinstance(pattern, re.Pattern) and reason.strip()
    assert PIN_CLAIM_PATTERNS
    for name, pattern, reason in PIN_CLAIM_PATTERNS:
        assert name and isinstance(pattern, re.Pattern) and reason.strip()


@pytest.mark.parametrize(
    ("rel_path", "line", "expected_tag"),
    [
        (".claude/commands/agy/ask.md", "Send the user's question to pinned `agy` 1.6.2", "A1:pinned_agy_literal"),
        ("README.md", "`/agy:ask` (pinned to `agy 1.5.30` with forced auto-update off)", "A1:pinned_agy_literal"),
        (".claude/commands/agy/status.md", "installed and matches pinned version (`1.6.2`)", "A1:pinned_version_paren"),
        ("docs/commands-reference.md", "lib/agy_run.py: strict version pin (`1.6.2`)", "A1:pinned_version_paren"),
        (
            ".claude/commands/agy/code_review.md",
            "Have the pinned Antigravity CLI (agy 1.6.2) review",
            "A1:pinned_antigravity_cli",
        ),
        (
            ".claude/commands/agy/help.md",
            "1. Install Antigravity CLI (`agy 1.6.2`) on `PATH`.",
            "A1:install_antigravity_cli",
        ),
        (
            "docs/scripts/agy-native-probe.md",
            "| `version` | `agy --version` | anything but 1.6.2 fails |",
            "A1:anything_but_version_fails",
        ),
        (".claude/commands/agy/ask.md", "Runs also refuse changes or non-1.6.2 `agy`.", "A1:non_version_agy"),
        (
            "docs/scripts/agy-run.md",
            '`AGY_MEASURED_VERSIONS` (`("1.6.2",)` since #2175)',
            "A1:inline_measured_versions_literal",
        ),
        (
            "docs/ANTIGRAVITY_SETUP.md",
            "This guide documents Option B integration for Antigravity (`agy 1.5.30`, ADR 0014)",
            "A1:integration_header_agy_literal",
        ),
        (".claude/commands/agy/help.md", "Requires `agy 1.6.2` on PATH.", "A2:measured_version_literal"),
    ],
)
def test_detector_catches_current_and_stale_pin_claims(rel_path: str, line: str, expected_tag: str):
    """Red cases: current-pin claims (both active and stale past versions) are flagged."""
    findings = scan_doc_lines(rel_path, [line], ("1.6.2",))
    assert len(findings) == 1, f"expected 1 finding for {line!r}, got {findings}"
    assert f"[{expected_tag}]" in findings[0]


@pytest.mark.parametrize(
    ("rel_path", "line"),
    [
        ("docs/measurements/agy-run/2026-12-22-live-1.6.2.md", "pinned to `agy 1.6.2`"),
        ("CHANGELOG.md", "pinned to `agy 1.5.30`"),
        ("docs/flow-runs/issue-2175.md", "re-pinned `agy` 1.6.2"),
        ("docs/decisions/0014-antigravity-capability.md", "The original #1875 report of `agy 1.5.14`"),
        ("docs/plans/pi-topic-skills/plan.md", "Empirical Baseline (`pi 1.6.0`)"),
        (".claude/commands/agy/auto.md", "Measured `agy 1.5.30` (`#2057`): `scope=general`"),
        ("docs/ANTIGRAVITY_SETUP.md", "Measured with the pinned `agy` 1.5.30, in a fresh HOME (#2112)"),
        ("docs/scripts/agy-run.md", "1.6.2 on 2026-12-22 (`2026-12-22-live-1.6.2.md`, #2175)."),
        ("docs/scripts/pi-host-fixture.md", "published pi 1.6.0 RPC has no tool inventory"),
        ("docs/security/dependency-advisory-dispositions.md", "resolved `starlette 1.6.0` and `authlib 1.6.9`"),
    ],
)
def test_detector_allows_excluded_paths_historical_anchors_and_unrelated_tools(rel_path: str, line: str):
    """Green cases: excluded records, dated measurements, and unrelated 1.x.y tools stay clean."""
    assert scan_doc_lines(rel_path, [line], ("1.6.2",)) == []


def test_detector_catches_wrapped_paragraph_pin_claim():
    """Wrapped paragraph lines inherit agy context from adjacent non-blank lines."""
    lines = [
        "Installed with paired `lib/agy_run.py`: an allowlisted child environment,",
        "strict version pin (`1.6.2`), and fast not-signed-in refusal.",
    ]
    findings = scan_doc_lines("docs/commands-reference.md", lines, ("1.6.2",))
    assert len(findings) == 1 and "[A1:pinned_version_paren]" in findings[0]


def test_detector_does_not_let_nearby_or_incidental_date_hide_pin_claim():
    """A date on a neighbouring line or an incidental date on a pin line must never exempt a pin claim."""
    incidental_date = ["Pinned to `agy 1.6.2` (updated 2026-12-22)."]
    hit_incidental = scan_doc_lines(".claude/commands/agy/help.md", incidental_date, ("1.6.2",))
    assert len(hit_incidental) == 1 and "[A1:pinned_agy_literal]" in hit_incidental[0]

    nearby_date = [
        "Measured on 2026-12-22 (`docs/measurements/agy-run/2026-12-22-live-1.6.2.md`).",
        "Requires `agy 1.6.2` on PATH.",
    ]
    hit_nearby = scan_doc_lines(".claude/commands/agy/help.md", nearby_date, ("1.6.2",))
    assert len(hit_nearby) == 1 and "[A2:measured_version_literal]" in hit_nearby[0]


def test_detector_rule_b_catches_control_and_test_literals_and_allows_measurement_comments():
    """Rule B flags literals in agy controls/tests while allowing dated measurement log comments."""
    bad_fixture = '{"case":"version-mismatch","refusal":"not in measured versions (1.6.2)"}'
    assert scan_code_or_fixture_lines("controls/agy-run/cases/version-mismatch/case.fixture", [bad_fixture], ("1.6.2",))

    bad_test = '    assert agy_run.AGY_MEASURED_VERSIONS == ("1.6.2",)'
    assert scan_code_or_fixture_lines("tests/test_agy_run.py", [bad_test], ("1.6.2",))

    ok_comment = "# Re-measured on 2026-12-22 (docs/measurements/agy-run/2026-12-22-live-1.6.2.md)"
    assert scan_code_or_fixture_lines("tests/test_agy_run.py", [ok_comment], ("1.6.2",)) == []


def test_agy_run_control_refuses_unknown_symbolic_token_loudly(tmp_path: Path):
    """An unknown @token in a controls/agy-run case fixture must fail loudly with ERROR (exit 3)."""
    case_dir = tmp_path / "bad-unknown-token"
    case_dir.mkdir()
    (case_dir / "case.fixture").write_text(
        json.dumps({
            "case": "bad-unknown-token",
            "scenario": {"version": "@nonexistent_token"},
            "refusal": "'@nonexistent_token' is not in measured versions (@measured_set)",
        }),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "controls" / "agy-run" / "run-case.py"),
            str(case_dir),
            str(ROOT / "scripts" / "agy-run.py"),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "AGY_RUN_CONTROL: ERROR" in proc.stdout
    assert "@nonexistent_token" in proc.stderr
