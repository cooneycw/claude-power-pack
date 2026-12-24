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
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lib import agy_run

ROOT = Path(__file__).resolve().parents[1]

requires_git = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git absent in the CI validate image",
)

# Paths excluded because they are point-in-time historical records explicitly
# exempted by #2189, not live claims of the currently trusted agy version pin.
# Each entry is (prefix, reason).
EXCLUDED_PATH_PREFIXES: tuple[tuple[str, str], ...] = (
    ("docs/measurements/", "timestamped live measurement logs and probe records"),
    ("docs/flow-runs/", "historical per-issue plan, as-read, and lanes-demonstrated records"),
    ("CHANGELOG.md", "immutable release history recording versions shipped in past releases"),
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
        re.compile(r"(?i)\bpinned(?:\s+to)?\s+`?agy`?\s+`?1\.[0-9]+\.[0-9]+`?(?![0-9]|\.[0-9])"),
        "claims a literal agy version as the current pin",
    ),
    (
        "requires_agy_literal",
        re.compile(r"(?i)\brequires?\s+`?agy`?\s+`?1\.[0-9]+\.[0-9]+`?(?![0-9]|\.[0-9])"),
        "claims a hard-coded literal agy version as a requirement",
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
        re.compile(r"AGY_MEASURED_VERSIONS[^.\n]{0,40}\b1\.[0-9]+\.[0-9]+(?![0-9]|\.[0-9])"),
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
_BLOCK_BOUNDARY_RE = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\||#|```)")
_CLAUSE_SPLIT_RE = re.compile(r";|\.\s+|,\s+(?=(?:now|currently|today|while|but)\b)", re.IGNORECASE)


def is_excluded_doc_path(rel_path: str) -> bool:
    """Return True if rel_path falls under an explicitly excluded historical path."""
    return any(rel_path == prefix or rel_path.startswith(prefix) for prefix, _ in EXCLUDED_PATH_PREFIXES)


def has_historical_anchor(text: str) -> bool:
    """Return True if text explicitly anchors a version literal as past evidence."""
    return any(pattern.search(text) for _, pattern, _ in HISTORICAL_ANCHOR_PATTERNS)


def _version_literal_re(versions: tuple[str, ...]) -> re.Pattern[str]:
    joined = "|".join(re.escape(v) for v in versions)
    return re.compile(rf"(?<![0-9.])(?:{joined})(?![0-9]|\.[0-9])")


def _paragraph_slice(lines: list[str], idx: int) -> str:
    """Return the wrapped-prose window around idx without crossing list items, tables, or headings."""
    if _BLOCK_BOUNDARY_RE.match(lines[idx]):
        return lines[idx]
    start = idx
    while start > max(0, idx - 2) and lines[start - 1].strip():
        if _BLOCK_BOUNDARY_RE.match(lines[start - 1]):
            break
        start -= 1
    end = idx + 1
    while end < min(len(lines), idx + 3) and lines[end].strip():
        if _BLOCK_BOUNDARY_RE.match(lines[end]):
            break
        end += 1
    return "\n".join(lines[start:end])


def _clause_for_span(line: str, pos: int) -> str:
    """Return the local clause containing character offset pos on line."""
    clause_start = 0
    for sep in _CLAUSE_SPLIT_RE.finditer(line):
        if sep.end() <= pos:
            clause_start = sep.end()
        elif sep.start() >= pos:
            return line[clause_start : sep.start()]
    return line[clause_start:]


def _has_past_measurement_phrase(text: str) -> bool:
    for name, pattern, _reason in HISTORICAL_ANCHOR_PATTERNS:
        if name == "past_measurement_phrase" and pattern.search(text):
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
        agy_context = is_dedicated or bool(_AGY_LINE_CONTEXT_RE.search(window))
        if not agy_context:
            continue
        a1_hit = False
        for rule_name, pattern, _reason in PIN_CLAIM_PATTERNS:
            for match in pattern.finditer(line):
                clause = _clause_for_span(line, match.start())
                # Only an explicit past-measurement phrase in the SAME clause (never a bare
                # ISO date or an earlier historical clause) can qualify pinned_agy_literal.
                if rule_name == "pinned_agy_literal" and _has_past_measurement_phrase(clause):
                    continue
                findings.append(f"{rel_path}:{lineno}: [A1:{rule_name}] {line.strip()}")
                a1_hit = True
                break
            if a1_hit:
                break
        if a1_hit:
            continue
        for match in version_re.finditer(line):
            clause = _clause_for_span(line, match.start())
            if not has_historical_anchor(clause):
                findings.append(f"{rel_path}:{lineno}: [A2:measured_version_literal] {line.strip()}")
                break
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
    """List tracked files in repo_root via git ls-files -z (unquoted UTF-8, fails loudly if empty)."""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "-z"],
        capture_output=True,
        check=True,
        timeout=30,
    )
    files = [entry.decode("utf-8") for entry in proc.stdout.split(b"\x00") if entry]
    assert files, f"git ls-files -z returned empty file list for {repo_root}"
    return files


def _is_rule_b_target(rel_path: str) -> bool:
    if rel_path == SELF_GUARD_FILE:
        return False
    if rel_path in CONTROL_AND_TEST_EXACT_FILES:
        return True
    if rel_path.startswith("controls/agy-run/"):
        return True
    if rel_path.startswith("lib/counter_model/") and rel_path.endswith(".py"):
        return True
    return rel_path.startswith("tests/test_agy") and rel_path.endswith(".py")


def scan_repository(
    repo_root: Path = ROOT,
    measured_versions: tuple[str, ...] | None = None,
    *,
    require_populations: bool = True,
) -> list[str]:
    """Run Rule A1/A2 across tracked .md files and Rule B across agy controls/tests."""
    versions = agy_run.AGY_MEASURED_VERSIONS if measured_versions is None else measured_versions
    assert versions, "AGY_MEASURED_VERSIONS must be non-empty"
    files = tracked_files(repo_root)
    docs_scanned = 0
    controls_scanned = 0
    tests_scanned = 0
    findings: list[str] = []
    for rel_path in files:
        if rel_path.endswith(".md"):
            if not is_excluded_doc_path(rel_path):
                docs_scanned += 1
            text = (repo_root / rel_path).read_text(encoding="utf-8")
            findings.extend(scan_doc_lines(rel_path, text.splitlines(), versions))
        elif _is_rule_b_target(rel_path):
            if rel_path.startswith("controls/agy-run/"):
                controls_scanned += 1
            else:
                tests_scanned += 1
            text = (repo_root / rel_path).read_text(encoding="utf-8")
            findings.extend(scan_code_or_fixture_lines(rel_path, text.splitlines(), versions))
    if require_populations:
        assert docs_scanned > 0, f"no eligible tracked .md documents scanned in {repo_root}"
        assert controls_scanned > 0, f"no tracked controls/agy-run/ files scanned in {repo_root}"
        assert tests_scanned > 0, f"no tracked agy test modules scanned in {repo_root}"
    return findings


@requires_git
def test_no_stale_agy_version_literals_in_tracked_docs_controls_or_tests():
    """lib/agy_run.py::AGY_MEASURED_VERSIONS is the sole place trusted agy versions are written."""
    findings = scan_repository(ROOT, agy_run.AGY_MEASURED_VERSIONS)
    assert not findings, (
        "Hard-coded trusted agy version literal(s) found outside lib/agy_run.py and historical records:\n"
        + "\n".join(f"  - {item}" for item in findings)
    )


@requires_git
def test_agy_historical_measured_versions_backed_by_committed_cpp_logs():
    """Every AGY_HISTORICAL_MEASURED_VERSIONS entry has a committed non-empty log at HEAD in CPP's tree."""
    import os

    assert agy_run.AGY_HISTORICAL_MEASURED_VERSIONS
    assert set(agy_run.AGY_MEASURED_VERSIONS).issubset(agy_run.AGY_HISTORICAL_MEASURED_VERSIONS)
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(ROOT),
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.untrackedCache=false",
            "-c",
            "protocol.allow=never",
            "ls-tree",
            "-l",
            "HEAD",
            "--",
            "docs/measurements/agy-run/",
        ],
        capture_output=True,
        text=True,
        env=clean_env,
        timeout=30,
        check=True,
    )
    committed_names: set[str] = set()
    for line in proc.stdout.splitlines():
        meta, sep, rel_path = line.partition("\t")
        if not sep:
            continue
        fields = meta.split()
        if len(fields) != 4:
            continue
        mode, obj_type, _sha, size_str = fields
        if mode in ("100644", "100755") and obj_type == "blob" and int(size_str) > 0:
            committed_names.add(Path(rel_path).name)
    for ver in agy_run.AGY_HISTORICAL_MEASURED_VERSIONS:
        suffix = f"-live-{ver}.md"
        assert any(name.endswith(suffix) and name != suffix for name in committed_names), (
            f"AGY_HISTORICAL_MEASURED_VERSIONS entry {ver!r} has no committed non-empty "
            f"docs/measurements/agy-run/*-live-{ver}.md log at HEAD in CPP"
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
        (".claude/commands/agy/help.md", "Requires `agy 1.5.30` on PATH.", "A1:requires_agy_literal"),
        (".claude/commands/agy/help.md", "Requires agy 1.6.2.", "A1:requires_agy_literal"),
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
        (".claude/commands/agy/help.md", "Uses `agy` 1.6.2.", "A2:measured_version_literal"),
        (
            "docs/plans/rollout.md",
            "Install Antigravity CLI (`agy 1.6.2`) before deploying.",
            "A1:install_antigravity_cli",
        ),
        ("docs/decisions/9999-test.md", "Current runners are pinned to agy 1.6.2.", "A1:pinned_agy_literal"),
        (".specify/specs/agy-rollout.md", "Requires `agy 1.6.2` on PATH.", "A1:requires_agy_literal"),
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
    """Wrapped paragraph lines inherit agy context from adjacent non-blank prose lines."""
    lines = [
        "Installed with paired `lib/agy_run.py`: an allowlisted child environment,",
        "strict version pin (`1.6.2`), and fast not-signed-in refusal.",
    ]
    findings = scan_doc_lines("docs/commands-reference.md", lines, ("1.6.2",))
    assert len(findings) == 1 and "[A1:pinned_version_paren]" in findings[0]


def test_detector_does_not_bleed_agy_context_across_list_items_or_table_rows():
    """Adjacent list items or table rows for unrelated tools must not inherit agy context."""
    list_lines = [
        "- `/agy:status` checks readiness",
        "- `pi` uses pinned version (`1.6.0`)",
        "- `starlette` runs at `1.6.2`",
    ]
    assert scan_doc_lines("docs/commands-reference.md", list_lines, ("1.6.2",)) == []

    table_lines = [
        "| `/agy:status` | checks readiness |",
        "| `pi` | pinned version (`1.6.2`) |",
    ]
    assert scan_doc_lines("docs/commands-reference.md", table_lines, ("1.6.2",)) == []


def test_detector_does_not_let_historical_clause_or_nearby_date_hide_live_pin():
    """Mixed historical/live lines, incidental dates, and nearby dates must never hide a live pin."""
    mixed = ["Previously pinned to agy 1.5.30, now pinned to agy 1.6.2."]
    hit_mixed = scan_doc_lines(".claude/commands/agy/help.md", mixed, ("1.6.2",))
    assert len(hit_mixed) == 1 and "[A1:pinned_agy_literal]" in hit_mixed[0]

    incidental_date = ["Pinned to `agy 1.6.2` (updated 2026-12-22)."]
    hit_incidental = scan_doc_lines(".claude/commands/agy/help.md", incidental_date, ("1.6.2",))
    assert len(hit_incidental) == 1 and "[A1:pinned_agy_literal]" in hit_incidental[0]

    nearby_date = [
        "Measured on 2026-12-22 (`docs/measurements/agy-run/2026-12-22-live-1.6.2.md`).",
        "Uses `agy 1.6.2` on PATH.",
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


@requires_git
def test_scan_repository_handles_non_ascii_paths_and_requires_nonempty_populations(tmp_path: Path):
    """git ls-files -z decodes non-ASCII paths cleanly and refuses empty scan populations."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, timeout=30)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.invalid"], check=True, timeout=30)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, timeout=30)

    # Repo with only an unrelated file fails the nonempty-populations assertion.
    (repo / "unrelated.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "unrelated.py"], check=True, timeout=30)
    with pytest.raises(AssertionError, match="no eligible tracked .md documents scanned"):
        scan_repository(repo, ("1.6.2",))

    # Add non-ASCII markdown doc + minimal control & test files and verify Unicode path is scanned.
    (repo / "docs").mkdir()
    unicode_doc = repo / "docs" / "guía.md"
    unicode_doc.write_text("Pinned to `agy 1.6.2`.\n", encoding="utf-8")
    (repo / "controls" / "agy-run").mkdir(parents=True)
    (repo / "controls" / "agy-run" / "dummy.py").write_text("# clean\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_agy_dummy.py").write_text("# clean\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, timeout=30)

    findings = scan_repository(repo, ("1.6.2",))
    assert len(findings) == 1, findings
    assert findings[0].startswith("docs/guía.md:1: [A1:pinned_agy_literal]")


@requires_git
@pytest.mark.parametrize(
    ("fixture_name", "fixture_payload", "expected_token"),
    [
        (
            "bad-scenario-unknown",
            {"case": "bad-scenario-unknown", "scenario": {"version": "@nonexistent_token"}},
            "@nonexistent_token",
        ),
        (
            "bad-scenario-partial-suffix",
            {"case": "bad-scenario-partial-suffix", "scenario": {"version": "@next_patch-2"}},
            "@next_patch-2",
        ),
        (
            "bad-scenario-leading-underscore",
            {"case": "bad-scenario-leading-underscore", "scenario": {"version": "@_unknown"}},
            "@_unknown",
        ),
        (
            "bad-extra-unknown",
            {
                "case": "bad-extra-unknown",
                "extra_measured_versions": ["@next_patch-2"],
                "scenario": {"version": "@newest"},
            },
            "@next_patch-2",
        ),
        (
            "bad-refusal-unknown",
            {
                "case": "bad-refusal-unknown",
                "scenario": {"version": "@next_patch"},
                "refusal": "'@next_patch-2' is not in measured versions (@measured_set)",
            },
            "@next_patch-2",
        ),
        (
            "bad-status-check-unknown",
            {
                "case": "bad-status-check-unknown",
                "subcommand": "status",
                "scenario": {"version": "@next_patch"},
                "status_check": ["'@_unknown' is not in measured versions (@measured_set)"],
            },
            "@_unknown",
        ),
    ],
)
def test_agy_run_control_refuses_unknown_symbolic_token_loudly(
    tmp_path: Path,
    fixture_name: str,
    fixture_payload: dict[str, object],
    expected_token: str,
):
    """Unknown or malformed @tokens in every supported fixture field fail loudly with ERROR (exit 3)."""
    case_dir = tmp_path / fixture_name
    case_dir.mkdir()
    (case_dir / "case.fixture").write_text(json.dumps(fixture_payload), encoding="utf-8")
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
    assert expected_token in proc.stderr
