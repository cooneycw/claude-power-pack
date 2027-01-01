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

What it cannot pin: whether a reviewing MODEL obeys the prompt. The live
behavioural control that measured it is recorded, as an observation, in
`docs/measurements/review-circuit-breakers-2136.md`; its harness and fixtures
moved to #2139 (preserved at 97d7ff5c) on the owner's narrowing ruling.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HELPER = REPO / "scripts" / "codex-review-run.sh"
CONTRACT = REPO / "docs" / "agents" / "issue-contract.md"
# Codex Pass 2 H9: the Codex skill build maps an unfragmented docs link to the
# bundled copy but sends a fragment-bearing one to GitHub, so the link carries no
# fragment and the link text names the section.
ANCHOR = "[Review triage and deferral](../../../docs/agents/issue-contract.md)"

PYTHON_COPIES = {
    "claude_run": REPO / "lib" / "claude_run.py",
    "agy_run": REPO / "lib" / "agy_run.py",
    "qwen_run": REPO / "lib" / "qwen_run.py",
    "copilot-run": REPO / "scripts" / "copilot-run.py",
    "glimmer_run": REPO / "lib" / "glimmer_run.py",
}

#: Clauses the shared block must carry. The first two are the preserve-clause:
#: if either goes, an exclusion could hide a real defect.
CEILING = (
    "Cap plan-bookkeeping, simplification and test-adequacy at MEDIUM unless they demonstrate "
    "a reproducible production defect with 0 abnormal preconditions in supported use."
)
REFEREE = "From Pass 2, get one read-only referee opinion on contested CRITICAL/HIGH before editing"

REQUIRED_POLICY_CLAUSES = (
    CEILING,
    "Never cap correctness or security by kind",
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
    "`plan-bookkeeping`, `simplification` and `test-adequacy` are at most MEDIUM",
    "a reproducible production defect with 0 abnormal preconditions",
    "remove only `test-adequacy` from the ceiling",
    "at least two production regressions in one month",
    "one read-only second counter-model opinion before any edit",
    "2 or more abnormal preconditions, a standing exclusion or the kind ceiling",
    "If unavailable or inconclusive, ask the approver before editing",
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


def test_matching_prompts_without_the_ceiling_are_still_wrong() -> None:
    copies = policy_copies()
    assert copies and all(CEILING in " ".join((v or "").split()) for v in copies.values())
    stripped = {k: " ".join((v or "").split()).replace(CEILING, "") for k, v in copies.items()}
    assert all(CEILING not in v for v in stripped.values())
    assert policy_mismatches(stripped) == [f"missing clause: {CEILING!r}"]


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
    proc, _ = _review(work, env, "--context", "c" * 70000)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 1, out
    assert "CODEX_REVIEW: blocked (review prompt too large" in proc.stderr, out
    assert "exec" not in _calls(env), out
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
        assert re.search(r'--passes (<n>|"\$\{PASSES:-1\}")', command), f"{doc}: receipt write lacks --passes"
    assert "--extra-pass-reason" in step5[triage:writes[0]], doc
    # Codex final pass H3: the second-reviewer rule applies on every verdict.
    assert "second reviewer" in step5[:writes[0]], f"{doc}: no second-reviewer rule before the receipt"


@pytest.mark.parametrize("doc", DELEGATED_DRIVERS)
def test_delegated_triage_keeps_the_second_opinion_rejection_route(doc: str) -> None:
    """Codex final pass H1: the delegated line said only the approver may reject a
    CRITICAL/HIGH; the canonical rule also allows a second counter-model opinion."""
    text = (REPO / doc).read_text(encoding="utf-8")
    step5 = " ".join(text[text.index("### Step 5:"):text.index("### Step 6")].split())
    assert "only the approver rejects" not in step5, doc
    assert "Rejecting a CRITICAL/HIGH needs the approver or a second counter-model opinion" in step5, doc
    assert "only the approver accepts a limitation" in step5, doc


@pytest.mark.parametrize("doc", (*DELEGATED_DRIVERS, ".claude/commands/agy/auto.md", ".claude/commands/flow/auto.md"))
def test_referee_precedes_fix_and_receipt(doc: str) -> None:
    text = (REPO / doc).read_text(encoding="utf-8")
    step = " ".join(text[text.index("### Step 5:"):text.index("### Step 6")].split())
    # Each procedure has a different first actionable fix or receipt instruction.
    if doc in DELEGATED_DRIVERS:
        boundary = "If review finds CRITICAL"
    elif "/flow/" in doc:
        boundary = "accepted fixes follow Step 4"
    else:
        boundary = "counter-model-receipt.py write --required"
    before = step[:step.index(boundary)]
    assert REFEREE in before and ANCHOR in step, doc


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
    if family == "flow":
        assert REFEREE in " ".join(generated.split())
        assert "one read-only second counter-model opinion" in " ".join(out["docs/agents/issue-contract.md"].split())
    assert "[Review triage and deferral](docs/agents/issue-contract.md)" in generated, doc
    # The older #supported-scope... fragment link predates #2136 (Nit Store #1957).
    assert not re.search(r"\[Review triage and deferral\]\(https?:", generated), doc
    assert "review-triage-and-deferral" not in generated, doc
    assert "docs/agents/issue-contract.md" in out, f"{doc}: the contract is not bundled"


def test_flow_auto_no_longer_asks_the_approver_before_every_further_pass() -> None:
    text = " ".join((REPO / ".claude/commands/flow/auto.md").read_text(encoding="utf-8").split())
    assert "Later accepted fixes: STOP, ask the approver before each further pass" not in text


@requires_git
def test_ambient_delta_env_cannot_downgrade_an_ordinary_full_review(tmp_path: Path) -> None:
    """Ambient REVIEW_DELTA / PRIOR_FINDINGS_TEXT must not turn a full review into delta mode."""
    from tests.test_codex_review_run import _cleanup_stream, _review
    work, env, pass1 = _delta_fixture(tmp_path)
    env = {**env, "REVIEW_DELTA": pass1, "PRIOR_FINDINGS_TEXT": "injected-prior-finding"}
    proc, transcript = _review(work, env)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        text = transcript.read_text(encoding="utf-8")
        assert re.findall(r"^CODEX_REVIEW_SCOPE: (\S+)$", text, re.M) == ["full"], text
        assert "CODEX_REVIEW_DELTA:" not in text
        assert "injected-prior-finding" not in _args_seen(env)
    finally:
        _cleanup_stream(proc.stdout)


def test_flow_auto_clean_verdict_reconciles_prior_findings_highs() -> None:
    """A clean ## Findings section on Pass 2 still requires ## Prior findings CRITICAL/HIGH resolution."""
    flat = " ".join((REPO / ".claude/commands/flow/auto.md").read_text(encoding="utf-8").split())
    assert "`COUNTER_MODEL_REVIEW: clean` - record `ran`, keeping earlier passes' counts" in flat
    assert "## Prior findings" in flat and "CRITICAL/HIGH" in flat


def test_codex_code_review_step3_applies_canonical_self_service_rejection() -> None:
    """Step 3 must apply Review triage and deferral directly, not send all scope expansions to the approver."""
    text = (REPO / ".claude/commands/codex/code_review.md").read_text(encoding="utf-8")
    step3 = " ".join(text[text.index("### Step 3:"):text.index("### Step 4:")].split())
    assert "[Review triage and deferral](../../../docs/agents/issue-contract.md)" in step3
    assert "self-rejecting standing exclusions" in step3
    assert "CRITICAL/HIGH rejection" in step3
    assert "whether it becomes a requirement, or ends as an accepted limitation, is decided" not in step3
