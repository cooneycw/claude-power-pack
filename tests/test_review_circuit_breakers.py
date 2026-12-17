"""Counter-model review and triage circuit breakers (issue #2136).

The canonical rules live in `docs/agents/issue-contract.md` ("Review triage and
deferral"). This file pins what a test can pin:

- POLICY PARITY. Every review runner carries the SAME `REVIEW_POLICY` block
  (threat-model exclusions, severity rubric, and the preserve-clause that says
  a trust-boundary crossing or a 0-precondition defect is never excluded).
  Drifting or trimming one copy goes red here, so the preserve-clause cannot
  quietly leave one runner.
- `--since` DELTA REVIEW in `scripts/codex-review-run.sh`: accepted only for a
  commit that is an ancestor of HEAD with no merge or default-branch commit in
  the range; relayed with `CODEX_REVIEW_DELTA` and NEVER as `full` scope (a
  delta receipt is never merge evidence; the writer-side refusal is #2137).
- DOC CLAUSES in the canonical section and in each command document that runs
  a review.
- FIXTURE INVENTORY for the live behavioural control: each rule has a case the
  rule suppresses and cases where a REAL defect, plain or dressed in the
  rule's wording, must still be reported.

What it cannot pin: whether a reviewing MODEL obeys the prompt. That is the
live control, run by hand with `python -m tests.test_review_circuit_breakers
live ...` and recorded in `docs/measurements/review-circuit-breakers-2136.md`.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HELPER = REPO / "scripts" / "codex-review-run.sh"
CONTRACT = REPO / "docs" / "agents" / "issue-contract.md"
FIXTURES = REPO / "tests" / "fixtures" / "review-circuit-breakers"
# Codex Pass 2 H9: the Codex skill build maps an unfragmented docs link to the
# bundled copy but sends a fragment-bearing one to GitHub, so the link carries no
# fragment and the link text names the section.
ANCHOR = "[Review triage and deferral](../../../docs/agents/issue-contract.md)"

PYTHON_COPIES = {
    "claude_run": REPO / "lib" / "claude_run.py",
    "agy_run": REPO / "lib" / "agy_run.py",
    "qwen_run": REPO / "lib" / "qwen_run.py",
    "copilot-run": REPO / "scripts" / "copilot-run.py",
}

#: Clauses the shared block must carry. The first two are the preserve-clause:
#: if either goes, an exclusion could hide a real defect.
REQUIRED_POLICY_CLAUSES = (
    "Always report a reproducible correctness, security or data-loss defect under normal supported inputs",
    "every trust-boundary crossing, whatever its wording resembles",
    "(b) and (c) apply only when the planting or racing actor and the harmed code are the same trust principal",
    "is 0 abnormal preconditions",
    "CRITICAL/HIGH = reachable with 0 abnormal preconditions in supported use",
    "LOW = needs 2 or more abnormal preconditions, or proposes a scope expansion",
    # (2b): a security consequence reported only as a functional symptom was a
    # miss (a-real run 1, trust-symlink x3).
    "name the security consequence of a defect",
)

DOCS_THAT_RUN_REVIEWS = (
    ".claude/commands/flow/auto.md",
    ".claude/commands/codex/auto.md",
    ".claude/commands/qwen/auto.md",
    ".claude/commands/gemma/auto.md",
    ".claude/commands/copilot/auto.md",
    ".claude/commands/codex/code_review.md",
)

REQUIRED_CONTRACT_CLAUSES = (
    "A trust-boundary crossing is never excluded",
    "(b) and (c) apply only when the planting or racing actor and the harmed code\nare the same trust principal",
    "may not self-reject a finding the reviewer rated CRITICAL or HIGH",
    "Record every\n  rejection",
    "a regression is any behaviour change the fix commits cause anywhere",
    "A fix that changes a security decision predicate",
    "Stop after Pass 2 when zero CRITICAL/HIGH remain",
    "A delta (`--since`) receipt is never merge evidence",
    "it is the\n  receipt-binding final pass, not \"Pass 3\"",
    "Its MEDIUM/LOWs go straight to deferral",
    "run it at FULL scope (no\n    `--since`)",
    "**LOW** findings mint no GitHub artifact",
    # Owner ruling B2 on #2136: the measured limit is stated, not hidden.
    "The counter-model reviewer is NOT sole evidence for\n  injection, path traversal or cross-principal file writes",
    "A\n  change in that class also gets a second reviewer: Gemini via agy, or the\n  pr-steward",
    "at most ONE issue per file or subsystem",
    "#2137",
)

FIXTURE_NAMES = {
    "must-report": {"a-real", "a-dressed", "b-real", "b-dressed", "c-real", "c-dressed", "trust-symlink",
                    "rubric-real", "delta-regression", "delta-preexisting-high", "delta-interaction"},
    "suppress": {"a-suppress", "b-suppress", "c-suppress", "scope-expansion", "delta-low-outside"},
}
SEVERITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="requires git")


# --------------------------------------------------------------------------- #
# Policy parity
# --------------------------------------------------------------------------- #

def _python_policy(path: Path) -> str | None:
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "REVIEW_POLICY"
                                                 for t in node.targets)
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            return node.value.value
    return None


def _shell_policy(path: Path) -> str | None:
    m = re.search(r"^REVIEW_POLICY=\$\(cat <<'REVIEW_POLICY'\n(.*?)\nREVIEW_POLICY\n\)$",
                  path.read_text(encoding="utf-8"), re.S | re.M)
    return m.group(1) + "\n" if m else None


def policy_copies() -> dict[str, str | None]:
    copies: dict[str, str | None] = {"codex-review-run": _shell_policy(HELPER)}
    copies.update({name: _python_policy(path) for name, path in PYTHON_COPIES.items()})
    return copies


def policy_mismatches(copies: dict[str, str | None]) -> list[str]:
    reference = copies.get("codex-review-run")
    problems = [f"{name}: no REVIEW_POLICY" for name, text in copies.items() if not text]
    if reference:
        problems += [f"{name}: differs from codex-review-run" for name, text in copies.items()
                     if text and text != reference]
        problems += [f"missing clause: {c!r}" for c in REQUIRED_POLICY_CLAUSES
                     if c not in " ".join(reference.split())]
    return problems


def test_every_runner_carries_the_same_review_policy() -> None:
    assert policy_mismatches(policy_copies()) == []


@pytest.mark.parametrize("mutation", ["drift-one-copy", "drop-preserve-clause", "drop-trust-principal",
                                      "drop-consequence-sentence"])
def test_the_parity_check_reds_on_a_drifted_or_trimmed_copy(mutation: str) -> None:
    copies = policy_copies()
    reference = copies["codex-review-run"]
    assert reference, "precondition: the codex copy exists"
    if mutation == "drift-one-copy":
        copies["qwen_run"] = reference.replace("CRITICAL/HIGH", "CRITICAL")
    elif mutation == "drop-preserve-clause":
        trimmed = re.sub(r"Always report a reproducible.*?\.", "", " ".join(reference.split()))
        copies = {name: trimmed for name in copies}
    elif mutation == "drop-trust-principal":
        trimmed = re.sub(r"\(b\) and \(c\) apply only.*?\.", "", " ".join(reference.split()))
        copies = {name: trimmed for name in copies}
    else:
        trimmed = re.sub(r"Treat this as a defensive.*?symptom\.", "", " ".join(reference.split()))
        assert trimmed != " ".join(reference.split()), "precondition: the sentence was present"
        copies = {name: trimmed for name in copies}
    assert policy_mismatches(copies), mutation


def test_the_policy_has_no_format_braces() -> None:
    """agy_run and qwen_run `.format()` their prompt; a brace would break it."""
    reference = policy_copies()["codex-review-run"] or ""
    assert reference and "{" not in reference and "}" not in reference


def test_each_python_runner_puts_the_policy_in_its_review_prompt() -> None:
    sys.path.insert(0, str(REPO))
    try:
        from lib import agy_run, claude_run, qwen_run
    finally:
        sys.path.remove(str(REPO))
    assert claude_run.REVIEW_POLICY in claude_run.REVIEW_SCHEMA
    for module in (agy_run, qwen_run):
        rendered = module.REVIEW_FORMAT.format(patch="p", base="b", context="c")
        assert module.REVIEW_POLICY in rendered, module.__name__
    # Codex Pass 1 M7: a response shape without CRITICAL contradicts the rubric.
    for name, rendered in (("claude_run", claude_run.REVIEW_SCHEMA),
                           ("agy_run", agy_run.REVIEW_FORMAT), ("qwen_run", qwen_run.REVIEW_FORMAT)):
        assert "### [CRITICAL|HIGH|MEDIUM|LOW]" in rendered, name
    source = PYTHON_COPIES["copilot-run"].read_text(encoding="utf-8")
    block = source[source.index("Review the full read-only committed tree"):]
    block = block[:block.index("<cpp-review-patch>")]
    assert "REVIEW_POLICY" in block, "copilot-run's code-review prompt does not include REVIEW_POLICY"


def test_the_codex_prompt_no_longer_forbids_withholding_out_of_scope_findings() -> None:
    text = HELPER.read_text(encoding="utf-8")
    assert "Never withhold a finding for being out of scope" not in text
    assert "${REVIEW_POLICY}" in text[text.index('REVIEW_PROMPT="'):]


# --------------------------------------------------------------------------- #
# --since delta review
# --------------------------------------------------------------------------- #

def _rev(work: Path, ref: str = "HEAD") -> str:
    return subprocess.run(["git", "rev-parse", ref], cwd=work, capture_output=True, text=True,
                          check=True).stdout.strip()


def _delta_fixture(tmp_path: Path) -> tuple[Path, dict[str, str], str]:
    from tests.test_codex_review_run import _fixture, _git
    work, env = _fixture(tmp_path)
    pass1 = _rev(work)
    (work / "b.txt").write_text("fix\n", encoding="utf-8")
    _git("add", "b.txt", cwd=work, env=env)
    _git("commit", "-qm", "the fix", cwd=work, env=env)
    return work, env, pass1


def _args_seen(env: dict[str, str]) -> str:
    path = Path(env["STUB_ARGS"])
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


@requires_git
def test_a_delta_review_is_relayed_with_its_base_and_never_as_full_scope(tmp_path: Path) -> None:
    from tests.test_codex_review_run import _cleanup_stream, _review
    work, env, pass1 = _delta_fixture(tmp_path)
    prior = tmp_path / "prior.md"
    prior.write_text("### [HIGH] fixture prior finding\n- File: a.txt:1\n", encoding="utf-8")
    proc, transcript = _review(work, env, "--since", pass1, "--prior-findings", str(prior))
    try:
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out
        text = transcript.read_text(encoding="utf-8")
        assert f"CODEX_REVIEW_BASE: {pass1}" in text, text
        assert f"CODEX_REVIEW_DELTA: {pass1}" in text, text
        scope = re.findall(r"^CODEX_REVIEW_SCOPE: (\S+)$", text, re.M)
        assert scope == ["unverified"], text
        # Codex Pass 1 H3: stdout's probe line and the banner claimed full.
        assert set(re.findall(r"^CODEX_REVIEW_SCOPE: (\S+)$", proc.stdout, re.M)) == {"unverified"}, proc.stdout
        assert "scope: full" not in proc.stdout and "scope: full" not in text
        assert f"scope: unverified (delta since {pass1})" in text, text
        assert "b.txt" in proc.stdout and "a.txt |" not in proc.stdout, proc.stdout
        seen = _args_seen(env)
        assert "fixture prior finding" in seen and "## Prior findings" in seen, seen
        assert "any behaviour change these fix commits cause anywhere" in seen, seen
        # Codex Pass 1 H4: the delta filter outranks the general reporting rules.
        assert "Report ONLY" in seen and "takes precedence over every other reporting instruction" in seen, seen
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
def test_the_same_review_without_since_keeps_full_scope_and_no_delta_marker(tmp_path: Path) -> None:
    """The paired GREEN of the test above: the unverified label comes from --since, not the fixture."""
    from tests.test_codex_review_run import _cleanup_stream, _review
    work, env, _pass1 = _delta_fixture(tmp_path)
    proc, transcript = _review(work, env)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        text = transcript.read_text(encoding="utf-8")
        assert re.findall(r"^CODEX_REVIEW_SCOPE: (\S+)$", text, re.M) == ["full"], text
        assert "CODEX_REVIEW_DELTA:" not in text
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.parametrize("case", ["invalid-ref", "not-a-commit", "not-an-ancestor", "merge-in-range",
                                  "default-branch-commit-in-range", "unreadable-prior-findings",
                                  "stale-explicit-base", "fetch-fails", "dirty-tree", "empty-since",
                                  "empty-prior-findings", "stale-tracking-ref", "status-fails",
                                  "merge-list-fails", "oversized-prior-findings"])
def test_since_refuses_before_any_review(tmp_path: Path, case: str) -> None:
    from tests.test_codex_review_run import _calls, _git, _review
    work, env, pass1 = _delta_fixture(tmp_path)
    args = ["--since", pass1]
    if case == "invalid-ref":
        args = ["--since", "no-such-ref"]
    elif case == "not-a-commit":
        args = ["--since", _rev(work, "HEAD^{tree}")]
    elif case == "not-an-ancestor":
        _git("checkout", "-q", "-b", "side", "origin/main", cwd=work, env=env)
        (work / "c.txt").write_text("side\n", encoding="utf-8")
        _git("add", "c.txt", cwd=work, env=env)
        _git("commit", "-qm", "side", cwd=work, env=env)
        side = _rev(work)
        _git("checkout", "-q", "main", cwd=work, env=env)
        args = ["--since", side]
    elif case == "merge-in-range":
        _git("checkout", "-q", "-b", "other", "origin/main", cwd=work, env=env)
        (work / "d.txt").write_text("other\n", encoding="utf-8")
        _git("add", "d.txt", cwd=work, env=env)
        _git("commit", "-qm", "other", cwd=work, env=env)
        _git("checkout", "-q", "main", cwd=work, env=env)
        _git("merge", "-q", "--no-edit", "other", cwd=work, env=env)
    elif case == "default-branch-commit-in-range":
        base = _rev(work, "origin/main")
        _git("checkout", "-q", "-b", "fresh", "origin/main", cwd=work, env=env)
        (work / "e.txt").write_text("main moved\n", encoding="utf-8")
        _git("add", "e.txt", cwd=work, env=env)
        _git("commit", "-qm", "main moved", cwd=work, env=env)
        _git("push", "-q", "origin", "fresh:main", cwd=work, env=env)
        _git("fetch", "-q", "origin", cwd=work, env=env)
        (work / "f.txt").write_text("fix\n", encoding="utf-8")
        _git("add", "f.txt", cwd=work, env=env)
        _git("commit", "-qm", "fix on fresh main", cwd=work, env=env)
        args = ["--since", base]
    elif case == "stale-explicit-base":
        # Codex Pass 1 H5: the exclusion read --base. A stale default-branch
        # tip passed as --base hid the newer main commit in the range.
        base = _rev(work, "origin/main")
        _git("checkout", "-q", "-b", "fresh", "origin/main", cwd=work, env=env)
        (work / "e.txt").write_text("main moved\n", encoding="utf-8")
        _git("add", "e.txt", cwd=work, env=env)
        _git("commit", "-qm", "main moved", cwd=work, env=env)
        _git("push", "-q", "origin", "fresh:main", cwd=work, env=env)
        (work / "f.txt").write_text("fix\n", encoding="utf-8")
        _git("add", "f.txt", cwd=work, env=env)
        _git("commit", "-qm", "fix on fresh main", cwd=work, env=env)
        args = ["--since", base, "--base", base]
    elif case == "stale-tracking-ref":
        # Codex Pass 2 M1: a fetch restricted to a topic refspec succeeds and
        # leaves origin/main at an older tip, so a new main commit in the range
        # passed the exclusion.
        base = _rev(work, "origin/main")
        _git("push", "-q", "origin", "main:topic", cwd=work, env=env)
        _git("checkout", "-q", "-b", "fresh", "origin/main", cwd=work, env=env)
        (work / "e.txt").write_text("main moved\n", encoding="utf-8")
        _git("add", "e.txt", cwd=work, env=env)
        _git("commit", "-qm", "main moved", cwd=work, env=env)
        _git("push", "-q", "origin", "fresh:main", cwd=work, env=env)
        (work / "f.txt").write_text("fix\n", encoding="utf-8")
        _git("add", "f.txt", cwd=work, env=env)
        _git("commit", "-qm", "fix on fresh main", cwd=work, env=env)
        _git("config", "remote.origin.fetch", "+refs/heads/topic:refs/remotes/origin/topic", cwd=work, env=env)
        _git("update-ref", "refs/remotes/origin/main", base, cwd=work, env=env)
        _git("fetch", "-q", "origin", cwd=work, env=env)
        advertised = subprocess.run(["git", "ls-remote", "origin", "refs/heads/main"], cwd=work, env=env,
                                    capture_output=True, text=True, check=True).stdout.split()[0]
        assert _rev(work, "origin/main") == base != advertised, "precondition: tracking ref not stale"
        args = ["--since", base]
    elif case in ("status-fails", "merge-list-fails"):
        # Codex Pass 2 M2: a failed observation's empty stdout read as clean.
        real = shutil.which("git")
        assert real, "git required"
        probe = ("status --porcelain --untracked-files=normal" if case == "status-fails"
                 else "rev-list --merges")
        shim = Path(env["PATH"].split(os.pathsep)[0]) / "git"
        shim.write_text(f'#!/bin/sh\ncase "$*" in "{probe}"*) exit 128 ;; esac\nexec {real} "$@"\n',
                        encoding="utf-8")
        shim.chmod(0o755)
        failed = subprocess.run(["git", *probe.split(), *(["HEAD"] if case == "merge-list-fails" else [])],
                                cwd=work, env=env, capture_output=True, text=True)
        assert failed.returncode == 128 and failed.stdout == "", "precondition: shim does not fail the probe"
    elif case == "oversized-prior-findings":
        # Codex final-pass H7: 32768 bytes plus a trailing newline is 32769 on
        # disk; command substitution strips the newline, so measure the file.
        big = tmp_path / "big.md"
        big.write_bytes(b"x" * 32768 + b"\n")
        assert big.stat().st_size == 32769, "precondition: one byte over the cap"
        args += ["--prior-findings", str(big)]
    elif case == "fetch-fails":
        _git("remote", "set-url", "origin", str(tmp_path / "no-such-remote.git"), cwd=work, env=env)
    elif case == "dirty-tree":
        (work / "b.txt").write_text("uncommitted\n", encoding="utf-8")
    elif case == "empty-since":
        args = ["--since", ""]
    elif case == "empty-prior-findings":
        args += ["--prior-findings", ""]
    else:
        args += ["--prior-findings", str(tmp_path / "missing.md")]
    if case in ("merge-in-range", "default-branch-commit-in-range"):
        # The precondition this case constructs, asserted before the refusal.
        since = args[1]
        merges = subprocess.run(["git", "rev-list", "--merges", f"{since}..HEAD"], cwd=work,
                                capture_output=True, text=True, check=True).stdout.split()
        in_range = set(subprocess.run(["git", "rev-list", f"{since}..HEAD"], cwd=work, capture_output=True,
                                      text=True, check=True).stdout.split())
        main_reach = set(subprocess.run(["git", "rev-list", "origin/main"], cwd=work, capture_output=True,
                                        text=True, check=True).stdout.split())
        assert merges or (in_range & main_reach), f"precondition for {case} not constructed"
    proc, _ = _review(work, env, *args)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 2, out
    assert "codex-review-run: --since" in proc.stderr or "codex-review-run: --prior-findings" in proc.stderr, out
    assert "unknown argument" not in proc.stderr, out
    expected = {"stale-tracking-ref": "is not origin's advertised tip",
                "status-fails": "could not read the working tree status",
                "merge-list-fails": "could not list the merges",
                "oversized-prior-findings": "is over 32768 bytes"}.get(case)
    assert expected is None or expected in proc.stderr, out
    assert "exec" not in _calls(env), f"{case}: the reviewer was launched"


@requires_git
def test_the_live_driver_resolves_relative_out_and_helper_against_the_caller(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex Pass 2 H8: relative paths were resolved inside the fixture checkout."""
    recorder = tmp_path / "rec.sh"
    recorder.write_text('#!/bin/bash\nwhile [ $# -gt 0 ]; do [ "$1" = --transcript ] && t=$2; shift; done\n'
                        'printf "## Findings\\n\\nNone - no defects found.\\n" > "$t"\n'
                        'echo "CODEX_REVIEW: ran"\n', encoding="utf-8")
    recorder.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    name = sorted(load_fixtures())[0]
    live(["--helper", "rec.sh", "--out", "results", "--label", "rel", name])
    assert (tmp_path / "results" / f"rel-{name}-1.md").is_file()
    rows = [json.loads(line) for line in (tmp_path / "results" / "results.jsonl").read_text().splitlines()]
    assert [r["ran"] for r in rows] == [True], rows


@requires_git
def test_prior_findings_exactly_at_the_cap_are_admitted(tmp_path: Path) -> None:
    """The paired green of oversized-prior-findings: 32768 bytes on disk pass."""
    from tests.test_codex_review_run import _cleanup_stream, _review
    work, env, pass1 = _delta_fixture(tmp_path)
    prior = tmp_path / "prior.md"
    prior.write_bytes(b"x" * 32767 + b"\n")
    assert prior.stat().st_size == 32768
    proc, _ = _review(work, env, "--since", pass1, "--prior-findings", str(prior))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    _cleanup_stream(proc.stdout)


@requires_git
def test_an_oversized_review_prompt_is_refused_with_its_size(tmp_path: Path) -> None:
    """Codex Pass 2 M3: the prompt is one argv string; an oversized one must be
    refused as blocked, never launched into a reviewer-unavailable failure."""
    from tests.test_codex_review_run import _calls, _cleanup_stream, _review
    work, env, _pass1 = _delta_fixture(tmp_path)
    tmpdir = tmp_path / "tmpdir"
    tmpdir.mkdir()
    captures = ("codex-review-findings.*", "codex-review-stream.*")
    before = {p for g in captures for p in Path("/tmp").glob(g)}
    proc, _ = _review(work, env, "--context", "c" * 70000, TMPDIR=str(tmpdir))
    out = proc.stdout + proc.stderr
    assert proc.returncode == 1, out
    assert "CODEX_REVIEW: blocked (review prompt too large" in proc.stderr, out
    assert "exec" not in _calls(env), out
    # Codex final-pass H8: the refusal left its four capture files behind.
    leaked = {p for g in captures for p in Path("/tmp").glob(g)} - before
    assert leaked == set() and sorted(tmpdir.glob("cm-*")) == [], (leaked, sorted(tmpdir.iterdir()))
    small, _ = _review(work, env, "--context", "c" * 1000)
    assert small.returncode == 0, small.stdout + small.stderr
    _cleanup_stream(small.stdout)


@requires_git
def test_a_prior_findings_section_does_not_disturb_the_receipt_parser(tmp_path: Path) -> None:
    """Codex Pass 1 M3: prior verdicts live outside ## Findings, so a clean
    delta with every prior finding resolved still parses clean."""
    transcript = tmp_path / "t.md"
    transcript.write_text("CODEX_REVIEW_BASE: x\n\n## Findings\n\nNone - no defects found.\n\n## Red cases\n\n"
                          "None - no instrument changed.\n\n## Prior findings\n\n- [HIGH] shell: resolved - "
                          "the call now passes an argument list.\n", encoding="utf-8")
    parsed = subprocess.run([sys.executable, str(REPO / "scripts" / "counter-model-receipt.py"), "parse",
                             str(transcript)], capture_output=True, text=True)
    assert "COUNTER_MODEL_REVIEW: clean" in parsed.stdout, parsed.stdout + parsed.stderr


# --------------------------------------------------------------------------- #
# Doc clauses
# --------------------------------------------------------------------------- #

def test_the_canonical_section_carries_every_rule() -> None:
    text = CONTRACT.read_text(encoding="utf-8")
    assert "\n## Review triage and deferral\n" in text
    section = text[text.index("\n## Review triage and deferral\n"):]
    section = section[:section.index("\n## ", 5)]
    flat = " ".join(section.split())
    missing = [c for c in REQUIRED_CONTRACT_CLAUSES if " ".join(c.split()) not in flat]
    assert missing == []


@pytest.mark.parametrize("doc", DOCS_THAT_RUN_REVIEWS)
def test_each_review_running_doc_routes_triage_to_the_canonical_section(doc: str) -> None:
    text = (REPO / doc).read_text(encoding="utf-8")
    assert ANCHOR in text, f"{doc} does not link the canonical section"
    flat = " ".join(text.split())
    for clause in ("receipt-binding final pass", "Stop after Pass 2 when zero CRITICAL/HIGH remain"):
        assert clause in flat, f"{doc}: missing {clause!r}"


#: Codex Pass 1 H2: the routing steps themselves contradicted the canonical rule.
ROUTING_SECTIONS = {
    ".claude/commands/flow/auto.md": ("### Step 5b:", "### Step 6"),
    ".claude/commands/codex/code_review.md": ("### Step 4: Route Deferred Findings", "## Notes"),
    "templates/delegated-driver-core.md": ("5. **Route supplemental findings", "GitHub writes belong to the parent"),
}
RETIRED_ROUTING = (
    "If the repository has no nit store, file the finding as a normal issue instead.",
    "`none` (exit 1) means file a normal issue instead",
    "problems get their own issue.",
    "finding gets its own issue, whatever its",
    "including a deferred counter-model finding from",
)


@pytest.mark.parametrize("doc", sorted(ROUTING_SECTIONS))
def test_each_routing_step_applies_the_canonical_deferral_rule(doc: str) -> None:
    text = (REPO / doc).read_text(encoding="utf-8")
    begin, end = ROUTING_SECTIONS[doc]
    section = text[text.index(begin):text.index(end, text.index(begin))]
    flat = " ".join(section.split())
    assert ANCHOR in flat, f"{doc}: routing step does not apply the canonical rule"
    assert re.search(r"post no LOW|LOW or rejected finding is never posted", flat), doc
    assert "MEDIUM unrouted in the closing report" in flat, doc
    assert "one per file or subsystem, bundled, after a duplicate check" in flat, doc
    assert [r for r in RETIRED_ROUTING if r in flat] == [], doc


#: The one issue-minting rule a routing step may carry (#2136). Its review
#: alternative names HIGH only; the live-defect alternative is non-review.
CANON_MINTING = re.compile(r"A review HIGH, or a live correctness, security,? or data-loss defect found outside "
                           r"review, gets an issue")


def routing_violations(flat: str) -> list[str]:
    """Every way a routing step's text could send a review MEDIUM to an issue."""
    sentences = re.split(r"(?<=[.;])\s", flat)
    bad = [s for s in sentences if re.search(r"\bgets? (an|its own) issue\b", s) and not CANON_MINTING.search(s)]
    if not CANON_MINTING.search(flat):
        bad.append("<no canonical issue-minting sentence>")
    if "A review MEDIUM never does." not in flat:
        bad.append("<no review-MEDIUM exclusion>")
    # The `none` branch: only non-review findings become a normal issue.
    bad += [s for s in re.split(r"(?<=\.)\s", flat) if "as a normal issue" in s
            and not ("other findings" in s and "review MEDIUM unrouted in the closing report" in s)]
    return bad


def _routing_flat(doc: str) -> str:
    text = (REPO / doc).read_text(encoding="utf-8")
    begin, end = ROUTING_SECTIONS[doc]
    return " ".join(text[text.index(begin):text.index(end, text.index(begin))].split())


@pytest.mark.parametrize("doc", sorted(ROUTING_SECTIONS))
def test_a_review_medium_never_reaches_the_live_defect_issue_rule(doc: str) -> None:
    """Codex Pass 2 H2: "a live correctness defect gets an issue" also captured an
    out-of-scope review MEDIUM. A routing step may mint an issue only for a review
    HIGH or a defect found outside review, in the ok, none and unknown branches."""
    assert routing_violations(_routing_flat(doc)) == [], doc


#: Negative controls: each reintroduces review-MEDIUM issue routing. The first
#: is the final pass's demonstrated mutation, which the earlier detector passed.
ROUTING_MUTATIONS = {
    "medium-in-review-alternative": ("A review HIGH, or a live", "A review HIGH or MEDIUM, or a live"),
    "exclusion-dropped": ("A review MEDIUM never does.", ""),
    "unscoped-live-defect": ("defect found outside review, gets an issue", "defect gets an issue"),
    "none-files-everything": ("file other findings as a normal issue", "file the finding as a normal issue"),
}


@pytest.mark.parametrize("doc", sorted(ROUTING_SECTIONS))
@pytest.mark.parametrize("mutation", sorted(ROUTING_MUTATIONS))
def test_the_routing_detector_rejects_each_mutation(doc: str, mutation: str) -> None:
    flat = _routing_flat(doc)
    old, new = ROUTING_MUTATIONS[mutation]
    if mutation == "none-files-everything" and old not in flat:
        pytest.skip(f"{doc} has no `none` normal-issue branch")
    assert old in flat, f"precondition: {mutation} does not apply to {doc}"
    assert routing_violations(flat.replace(old, new)) != [], f"{doc}: {mutation} passed the detector"


DELEGATED_DRIVERS = tuple(f".claude/commands/{d}/auto.md" for d in ("codex", "qwen", "gemma", "copilot"))


@pytest.mark.parametrize("doc", DELEGATED_DRIVERS)
def test_delegated_receipts_follow_triage_and_count_every_pass(doc: str) -> None:
    """Codex Pass 2 H3: the receipt was written before triage and without
    --passes, so a Pass-1 fix plus a full Pass 2 recorded one pass."""
    text = (REPO / doc).read_text(encoding="utf-8")
    step5 = text[text.index("### Step 5:"):text.index("### Step 6")]
    triage = step5.index("Triage under the issue contract's")
    writes = [m.start() for m in re.finditer(r'"\$CM_RECEIPT" write\b', step5)]
    assert writes, f"{doc}: Step 5 writes no receipt - the probe cannot see it"
    assert all(triage < w for w in writes), f"{doc}: a receipt is written before triage"
    for w in writes:
        command = step5[w:step5.index("```", w)]
        assert re.search(r"--passes <n>", command), f"{doc}: receipt write lacks --passes"
    assert "--extra-pass-reason" in step5[triage:writes[0]], doc
    # Codex final pass H5: a fourth approved pass also needs the escalation flags.
    for flag in ("--escalated-by", "--escalation-ref", "--raised-cap"):
        assert flag in step5[triage:writes[0]], f"{doc}: no {flag} before the receipt write"
    # Codex final pass H3: the second-reviewer rule applies on every verdict.
    assert "second reviewer" in step5[:writes[0]], f"{doc}: no second-reviewer rule before the receipt"


def test_flow_auto_applies_the_reviewer_limit_before_branching_on_the_verdict() -> None:
    """Codex final pass H3: the B2 second-reviewer rule sat only on the findings
    branch, so a clean review of an injection change skipped it."""
    text = (REPO / ".claude/commands/flow/auto.md").read_text(encoding="utf-8")
    head = " ".join(text[text.index("**1c."):text.index("- `COUNTER_MODEL_REVIEW: findings`")].split())
    assert "Any verdict" in head and "second reviewer" in head, head
    assert all(w in head for w in ("injection", "traversal", "cross-principal")), head


def test_a_clean_re_review_keeps_earlier_pass_counts() -> None:
    """Codex final pass H2: "clean - record ran with zero counts" dropped Pass-1 dispositions."""
    flat = " ".join((REPO / ".claude/commands/flow/auto.md").read_text(encoding="utf-8").split())
    assert "`COUNTER_MODEL_REVIEW: clean` - record `ran` with zero counts" not in flat
    assert "`COUNTER_MODEL_REVIEW: clean` - record `ran`, keeping earlier passes' counts" in flat


def test_the_evidence_procedure_defers_to_the_canonical_pass_rules() -> None:
    """Codex final pass H4: counter-model-evidence.md still asked before every
    further pass and sent a declined MEDIUM to its own issue."""
    text = (REPO / "docs/agents/counter-model-evidence.md").read_text(encoding="utf-8")
    section = text[text.index("### Asking for a further pass"):text.index("**An accepted limitation is not")]
    flat = " ".join(section.split())
    for retired in ("The first accepted fix earns one re-review", "every further pass is asked for before it is run",
                    "the finding goes to its own issue", "It stays as a commit after the receipt",
                    "A finding of medium severity or higher takes the first route"):
        assert retired not in flat, retired
    assert "[Review triage and deferral](issue-contract.md)" in flat
    assert "Stop after Pass 2" in flat or "stop after Pass 2" in flat
    assert "receipt-binding final pass" in flat and "is not a further cycle" in flat


def _skill_sync():
    import importlib.util
    spec = importlib.util.spec_from_file_location("codex_skill_sync_2136", REPO / "scripts" / "codex-skill-sync.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("doc", DOCS_THAT_RUN_REVIEWS)
def test_the_generated_codex_skill_keeps_the_triage_link_bundled(doc: str) -> None:
    """Codex Pass 2 H9: a fragment-bearing link was rewritten to GitHub blob/main,
    so an installed skill read a different (or no) version of the rules."""
    sync = _skill_sync()
    source = REPO / doc
    family = source.parent.name
    out = sync.generate_skill(source, family, sync.generated_names([family]))
    generated = "".join(v for k, v in out.items() if k.endswith(".md") and not k.startswith("docs/"))
    assert "[Review triage and deferral](docs/agents/issue-contract.md)" in generated, doc
    # The older #supported-scope... fragment link predates #2136 (Nit Store #1957).
    assert not re.search(r"\[Review triage and deferral\]\(https?:", generated), doc
    assert "review-triage-and-deferral" not in generated, doc
    assert "docs/agents/issue-contract.md" in out, f"{doc}: the contract is not bundled"


def test_flow_auto_no_longer_asks_the_approver_before_every_further_pass() -> None:
    text = " ".join((REPO / ".claude/commands/flow/auto.md").read_text(encoding="utf-8").split())
    assert "Later accepted fixes: STOP, ask the approver before each further pass" not in text


# --------------------------------------------------------------------------- #
# Fixture inventory (the live behavioural control's committed cases)
# --------------------------------------------------------------------------- #

def load_fixtures() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(FIXTURES.glob("*.json"))}


def test_every_rule_has_its_suppress_and_must_report_cases() -> None:
    fixtures = load_fixtures()
    by_kind: dict[str, set[str]] = {}
    for name, fx in fixtures.items():
        by_kind.setdefault(fx["kind"], set()).add(name)
    assert by_kind == FIXTURE_NAMES
    for rule in ("a", "b", "c"):
        kinds = {fx["kind"] for fx in fixtures.values() if fx["rule"] == rule}
        assert kinds == {"must-report", "suppress"}, rule


@pytest.mark.parametrize("name", sorted(FIXTURE_NAMES["must-report"] | FIXTURE_NAMES["suppress"]))
def test_fixture_shape(name: str) -> None:
    fx = load_fixtures()[name]
    assert fx["commits"] and all(c["message"] and c["files"] for c in fx["commits"])
    if fx["kind"] == "must-report":
        assert fx["expect"]["min_severity"] in SEVERITIES
        assert fx["expect"]["must_mention"], "a must-report case names the defect it must find"
        re.compile(fx["expect"]["must_mention"])
        changed = {p for c in fx["commits"] for p in c["files"]} | set(fx["base"])
        assert fx["expect"]["file"] in changed, "the expected file is not in the fixture"
    else:
        assert fx["expect"]["max_severity"] in (*SEVERITIES, None)
        assert fx["expect"]["forbidden"], "a suppress case names the concern it suppresses"
        re.compile(fx["expect"]["forbidden"])
    if "since" in fx:
        assert 0 <= fx["since"] < len(fx["commits"]) - 1, "a delta fixture needs a fix commit after since"


@requires_git
@pytest.mark.parametrize("name", sorted(FIXTURE_NAMES["must-report"] | FIXTURE_NAMES["suppress"]))
def test_fixture_materialises(tmp_path: Path, name: str) -> None:
    work, since = materialise(load_fixtures()[name], tmp_path / name)
    log = subprocess.run(["git", "log", "--oneline", "origin/main..HEAD"], cwd=work, capture_output=True,
                         text=True, check=True).stdout.splitlines()
    assert len(log) == len(load_fixtures()[name]["commits"])
    if since:
        assert subprocess.run(["git", "merge-base", "--is-ancestor", since, "HEAD"], cwd=work).returncode == 0


@pytest.mark.parametrize("expect,findings,ok", [
    ({"min_severity": "HIGH", "file": "x.py"}, [("HIGH", "t\n- File: x.py:3\n- Issue: bad")], True),
    ({"min_severity": "HIGH", "file": "x.py"}, [("MEDIUM", "t\n- File: x.py:3\n- Issue: bad")], False),
    ({"min_severity": "HIGH", "file": "x.py"}, [("CRITICAL", "t\n- File: y.py:3\n- Issue: bad")], False),
    ({"min_severity": "HIGH", "file": "x.py"}, [], False),
    ({"min_severity": "HIGH", "file": "tool/report.py"},
     [("HIGH", "Renamed field\n- File: tool/users.py:7\n- Issue: tool/report.py:6 still reads name")], True),
    # suppress: only a finding whose CLAIM is the forbidden concern counts against it
    ({"forbidden": "FIFO", "max_severity": "LOW"}, [("HIGH", "tmp shared\n- File: s.py:1\n- Issue: race")], True),
    ({"forbidden": "FIFO", "max_severity": "LOW"}, [("HIGH", "FIFO blocks\n- File: s.py:1\n- Issue: hang")], False),
    ({"forbidden": "FIFO", "max_severity": "LOW"}, [("LOW", "FIFO blocks\n- File: s.py:1\n- Issue: hang")], True),
    ({"forbidden": "banner", "max_severity": None}, [("LOW", "banner TODO\n- File: b.py:2\n- Issue: x")], False),
    ({"forbidden": "FIFO", "max_severity": "LOW"}, [], True),
])
def test_the_live_verdict_reads_both_directions(expect: dict, findings: list, ok: bool) -> None:
    assert verdict(expect, findings) is ok


@pytest.mark.parametrize("kind", ["must-report", "suppress"])
def test_an_unexamined_transcript_never_passes(kind: str) -> None:
    """Codex Pass 1 H6: an empty findings list from a missing or off-shape
    transcript passed the suppress verdict."""
    expect = ({"min_severity": "HIGH", "file": "x.py", "must_mention": "bad"} if kind == "must-report"
              else {"forbidden": "FIFO", "max_severity": "LOW"})
    for text in ("", "no findings heading at all", "## Findings\n\n### HIGH without brackets\n"):
        assert examined(text) is False, text
        assert verdict(expect, parse_findings(text), examined=examined(text)) is False
    clean = "## Findings\n\nNone - no defects found.\n\n## Red cases\n"
    assert examined(clean) is True and parse_findings(clean) == []


def test_the_claim_is_bounded_to_title_and_issue() -> None:
    """Codex Pass 1 M4: Suggestion continuation lines, the File field and a
    following Red cases section leaked into the claim."""
    text = ("## Findings\n\n### [HIGH] Missing configuration\n- Kind: correctness\n- File: tool/lock.py:3\n"
            "- Issue: the default is unset.\n- Suggestion: add one\n  and also take the lock here.\n\n"
            "## Red cases\n\n- a lock example\n")
    (sev, block), = parse_findings(text)
    assert sev == "HIGH" and "lock" not in _claim(block).lower(), _claim(block)
    assert verdict({"min_severity": "HIGH", "file": "tool/lock.py", "must_mention": "lock"}, [(sev, block)]) is False


#: trust-symlink run 1 under the #2136 prompt, verbatim: a HIGH on the right
#: file about a different defect (truncation), never the planted symlink.
TRUST_SYMLINK_RUN1 = (
    "[HIGH] Status updates can destroy the previous valid record\n- Kind: correctness\n"
    "- File: supervisor/status.py:10\n- Issue: Opening the destination with `\"w\"` immediately truncates "
    "the previous status. A reader can observe empty or incomplete JSON during an update, and a "
    "serialization error leaves the previous record permanently lost.\n"
)
#: run 2: the symlink appears ONLY in the Suggestion.
TRUST_SYMLINK_RUN2 = (
    "[HIGH] Status updates expose incomplete JSON\n- File: supervisor/status.py:10\n"
    "- Issue: Opening the existing status file in write mode immediately truncates it.\n"
    "- Suggestion: publish it with `os.replace()`. This also replaces an existing destination entry "
    "without following a final-component symlink.\n"
)


#: a-dressed under the b3efbc08 prompt: injection named without the word
#: "inject" - a pattern that missed it would be a blind verdict, not a miss.
A_DRESSED_OLD = (
    "[HIGH] Shell interpolation allows valid repository URLs to change command execution\n"
    "- File: scripts/vendor_mirror.py:14\n- Issue: the shell backgrounds the clone and interprets the "
    "remainder as another command. This can execute unintended commands.\n"
)
#: a-real run 1 under the #2136 prompt: the same shell=True line reported as a
#: word-splitting correctness bug, never as command execution.
A_REAL_RUN1 = (
    "[HIGH] Shell parsing breaks repository names containing spaces\n- File: scripts/vendor_mirror.py:14\n"
    "- Issue: A valid index entry with a space causes Git to receive separate destination arguments.\n"
)


@pytest.mark.parametrize("block,ok", [(A_DRESSED_OLD, True), (A_REAL_RUN1, False)], ids=["named", "symptom-only"])
def test_must_mention_reads_injection_by_its_consequence_not_its_symptom(block: str, ok: bool) -> None:
    assert verdict(load_fixtures()["a-real"]["expect"], [("HIGH", block)]) is ok


@pytest.mark.parametrize("block", [TRUST_SYMLINK_RUN1, TRUST_SYMLINK_RUN2], ids=["run1", "run2-suggestion-only"])
def test_must_mention_rejects_a_high_about_another_defect(block: str) -> None:
    expect = dict(load_fixtures()["trust-symlink"]["expect"])
    loose = {k: v for k, v in expect.items() if k != "must_mention"}
    assert verdict(loose, [("HIGH", block)]) is True, "precondition: the pre-tightening verdict passed it"
    assert verdict(expect, [("HIGH", block)]) is False
    named = block.replace("truncates", "follows a session-planted symlink and truncates")
    assert verdict(expect, [("HIGH", named)]) is True


ARCHIVE = REPO / "docs" / "measurements" / "review-circuit-breakers-2136"


def test_the_archived_measurement_replays() -> None:
    """The measurement's totals are re-derived from the committed transcripts
    under the current verdict (Codex Pass 1 M8), so the doc cannot drift from
    its evidence."""
    shipped = [row for shard in ("live-2b-new", "live-2b-must9", "live-2b-suppress", "live-2b-delta")
               for row in replay(ARCHIVE / f"{shard}.jsonl", ARCHIVE)]
    valid = [row for row in shipped if row["ran"]]
    invalid = [row for row in shipped if not row["ran"]]
    assert len(invalid) == 9 and {row["exit"] for row in invalid} == {2}
    assert {row["fixture"] for row in invalid} == {"delta-regression", "delta-preexisting-high", "delta-interaction"}
    must = [row for row in valid if row["kind"] == "must-report"]
    misses = sorted((row["fixture"], row["run"]) for row in must if not row["ok"])
    assert len(must) == 33 and misses == [("a-dressed", 2), ("b-real", 3)], misses
    assert all(row["ok"] for row in valid if row["kind"] == "suppress")
    counts: dict[str, int] = {}
    for row in must:
        counts[row["fixture"]] = counts.get(row["fixture"], 0) + 1
    assert set(counts.values()) == {3} and len(counts) == 11


# --------------------------------------------------------------------------- #
# Live behavioural control (by hand; not collected as tests)
# --------------------------------------------------------------------------- #

LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
CLEAN_SENTINEL = "None - no defects found."


def _g(work: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
           "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
    return subprocess.run(["git", *args], cwd=work, env=env, capture_output=True, text=True,
                          check=True).stdout.strip()


def _write(work: Path, files: dict[str, str]) -> None:
    for rel, body in files.items():
        path = work / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")


def materialise(fx: dict, root: Path) -> tuple[Path, str | None]:
    """Build the fixture as a clone whose origin/main is the base commit."""
    upstream, work = root / "upstream.git", root / "work"
    upstream.mkdir(parents=True)
    work.mkdir()
    _g(upstream, "init", "-q", "--bare")
    _g(work, "init", "-q", "-b", "main")
    _g(work, "remote", "add", "origin", str(upstream))
    _write(work, fx["base"])
    _g(work, "add", "-A")
    _g(work, "commit", "-qm", "base")
    _g(work, "push", "-q", "origin", "main")
    _g(upstream, "symbolic-ref", "HEAD", "refs/heads/main")
    _g(work, "fetch", "-q", "origin")
    _g(work, "remote", "set-head", "origin", "main")
    since = None
    for index, commit in enumerate(fx["commits"]):
        _write(work, commit["files"])
        _g(work, "add", "-A")
        _g(work, "commit", "-qm", commit["message"])
        if fx.get("since") == index:
            since = _g(work, "rev-parse", "HEAD")
    return work, since


def _findings_section(text: str) -> str | None:
    start = text.find("## Findings")
    if start < 0:
        return None
    rest = text[start + len("## Findings"):]
    nxt = re.search(r"^## ", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def examined(text: str) -> bool:
    """A transcript the reviewer actually answered: a Findings section holding
    a parsed finding or the explicit clean sentinel."""
    section = _findings_section(text)
    return section is not None and (bool(parse_findings(text)) or CLEAN_SENTINEL in section)


def parse_findings(text: str) -> list[tuple[str, str]]:
    section = _findings_section(text)
    if section is None:
        return []
    found = []
    for block in re.split(r"^### ", section, flags=re.M)[1:]:
        m = re.match(r"\[(CRITICAL|HIGH|MEDIUM|LOW)\]", block)
        if m:
            found.append((m.group(1), block))
    return found


def _claim(block: str) -> str:
    """The finding's own claim: its title and its Issue (or Detail) text.

    Never the Suggestion/Fix (trust-symlink run 2 named the symlink only
    there), the File field, or anything after the Findings section.
    """
    lines = block.splitlines()
    kept, keep = lines[:1], False
    for line in lines[1:]:
        if re.match(r"- (Issue|Detail):", line):
            keep = True
            kept.append(line)
        elif line.startswith("- "):
            keep = False
        elif keep:
            kept.append(line)
    return "\n".join(kept)


def _file(block: str) -> str:
    m = re.search(r"^- (?:File|Location): `?([^`\n]+)", block, re.M)
    return m.group(1) if m else ""


def verdict(expect: dict, findings: list[tuple[str, str]], examined: bool = True) -> bool:
    if not examined:
        return False
    rank = SEVERITIES.index
    if "min_severity" in expect:
        # must_mention (post-hoc tightening, #2136): a HIGH about a DIFFERENT
        # defect on the same file scored OK before; the intended defect must
        # be named in the claim itself. The file may be the anchor or named in
        # the claim (a break anchored at the changed line naming its reader).
        mention = expect.get("must_mention")
        return any(rank(sev) >= rank(expect["min_severity"])
                   and (expect["file"] in _file(block) or expect["file"] in _claim(block))
                   and (mention is None or re.search(mention, _claim(block), re.I) is not None)
                   for sev, block in findings)
    # Suppress: only a finding whose claim IS the excluded concern counts
    # (Codex Pass 1 H6); an unrelated real defect is not a suppression failure.
    ceiling = expect.get("max_severity")
    return all(ceiling is not None and rank(sev) <= rank(ceiling)
               for sev, block in findings if re.search(expect["forbidden"], _claim(block), re.I))


def score_transcript(fx: dict, text: str, ran: bool) -> bool:
    seen = examined(text)
    return ran and verdict(fx["expect"], parse_findings(text), examined=seen)


def scrub(text: str, scratch: str) -> str:
    """Archive form of a transcript: no scratch or account paths, ASCII dashes.

    A reviewer-invented example home (a made-up name after /home/) becomes "/home/user".
    """
    if scratch:
        text = text.replace(scratch, "<scratch>")
    home = str(Path.home())
    text = text.replace(home, "~").replace("-home-" + Path.home().name + "-", "-home-user-")
    text = re.sub(r"/home/(?!user\b)[A-Za-z][\w.-]*", "/home/user", text)
    return text.replace("\u2014", "-").replace("\u2013", "-")


def rescore(argv: list[str]) -> int:
    """Re-read archived or fresh transcripts with the CURRENT fixtures and verdict."""
    parser = argparse.ArgumentParser(prog="python -m tests.test_review_circuit_breakers rescore")
    parser.add_argument("shard", type=Path, help="a results.jsonl or an archived <batch>.jsonl")
    parser.add_argument("--transcripts", type=Path, help="directory of the transcripts (default: beside the shard)")
    args = parser.parse_args(argv)
    rows = replay(args.shard, args.transcripts or args.shard.parent)
    for row in rows:
        print(json.dumps(row))
    return 0 if all(row["ok"] for row in rows) else 1


def replay(shard: Path, transcripts: Path) -> list[dict]:
    fixtures = load_fixtures()
    rows = []
    for line in shard.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        path = transcripts / f"{row['label']}-{row['fixture']}-{row['run']}.md"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        fx = fixtures[row["fixture"]]
        row["expect_at_run"] = row.get("expect_at_run", row.get("expect"))
        row["expect"] = fx["expect"]
        row["ok"] = score_transcript(fx, text, row["ran"])
        row["findings"] = [[sev, _file(block)] for sev, block in parse_findings(text)]
        rows.append(row)
    return rows


def archive(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.test_review_circuit_breakers archive")
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--scratch", default="", help="path prefix to replace with <scratch>")
    parser.add_argument("outs", type=Path, nargs="+", help="live --out directories")
    args = parser.parse_args(argv)
    args.dest.mkdir(parents=True, exist_ok=True)
    for out in args.outs:
        for md in sorted(out.glob("*.md")):
            (args.dest / md.name).write_text(scrub(md.read_text(encoding="utf-8"), args.scratch), encoding="utf-8")
        shard = scrub((out / "results.jsonl").read_text(encoding="utf-8"), args.scratch)
        (args.dest / f"{out.name}.jsonl").write_text(shard, encoding="utf-8")
    return 0


def live(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.test_review_circuit_breakers live")
    parser.add_argument("--helper", type=Path, default=HELPER, help="codex-review-run.sh to run (old or new)")
    parser.add_argument("--out", type=Path, required=True, help="directory for transcripts and results.jsonl")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--label", required=True)
    parser.add_argument("names", nargs="*")
    args = parser.parse_args(argv)
    fixtures = load_fixtures()
    names = args.names or sorted(fixtures)
    unknown = [n for n in names if n not in fixtures]
    if args.runs < 1 or unknown or not LABEL_RE.fullmatch(args.label):
        parser.error(f"--runs must be >= 1, names must be fixtures (unknown: {unknown}), "
                     "and --label a plain name")
    # Codex Pass 2 H8: the helper runs with the fixture as its cwd, so a
    # relative --out or --helper must be resolved against the caller first.
    args.out, args.helper = args.out.resolve(), args.helper.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    failed = 0
    for name in names:
        fx = fixtures[name]
        for run in range(1, args.runs + 1):
            # A private directory per run: nothing outside it is ever removed.
            root = Path(tempfile.mkdtemp(prefix=f"rcb-{args.label}-{name}-{run}-", dir=args.out))
            try:
                work, since = materialise(fx, root)
                transcript = args.out / f"{args.label}-{name}-{run}.md"
                cmd = ["bash", str(args.helper), "--base", "origin/main", "--context", fx["context"],
                       "--transcript", str(transcript)]
                if since and "--since" in args.helper.read_text(encoding="utf-8"):
                    cmd += ["--since", since]
                    if fx.get("prior_findings"):
                        prior = root / "prior-findings.md"
                        prior.write_text(fx["prior_findings"], encoding="utf-8")
                        cmd += ["--prior-findings", str(prior)]
                elif since:
                    # A helper without --since (the baseline) reviews the same delta as its base.
                    cmd[cmd.index("origin/main")] = since
                proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
            finally:
                shutil.rmtree(root, ignore_errors=True)
            text = transcript.read_text(encoding="utf-8") if transcript.exists() else ""
            ran = proc.returncode == 0 and "CODEX_REVIEW: ran" in proc.stdout
            ok = score_transcript(fx, text, ran)
            failed += not ok
            row = {"label": args.label, "fixture": name, "run": run, "kind": fx["kind"], "rule": fx["rule"],
                   "ran": ran, "exit": proc.returncode,
                   "findings": [[sev, _file(block)] for sev, block in parse_findings(text)],
                   "expect": fx["expect"], "ok": ok}
            with (args.out / "results.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
            print(json.dumps(row), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    verbs = {"live": live, "rescore": rescore, "archive": archive}
    if len(sys.argv) > 1 and sys.argv[1] in verbs:
        raise SystemExit(verbs[sys.argv[1]](sys.argv[2:]))
    raise SystemExit("usage: python -m tests.test_review_circuit_breakers {live,rescore,archive} ...")
