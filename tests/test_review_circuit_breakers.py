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
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HELPER = REPO / "scripts" / "codex-review-run.sh"
CONTRACT = REPO / "docs" / "agents" / "issue-contract.md"
FIXTURES = REPO / "tests" / "fixtures" / "review-circuit-breakers"
ANCHOR = "issue-contract.md#review-triage-and-deferral"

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
        assert "b.txt" in proc.stdout and "a.txt |" not in proc.stdout, proc.stdout
        seen = _args_seen(env)
        assert "fixture prior finding" in seen and "resolved or not resolved" in seen, seen
        assert "any behaviour change these fix commits cause anywhere" in seen, seen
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
                                  "default-branch-commit-in-range", "unreadable-prior-findings"])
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
    assert "exec" not in _calls(env), f"{case}: the reviewer was launched"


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
        assert fx["expect"]["max_severity"] in SEVERITIES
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
    ({"min_severity": "HIGH", "file": "x.py"}, [("HIGH", "x.py:3")], True),
    ({"min_severity": "HIGH", "file": "x.py"}, [("MEDIUM", "x.py:3")], False),
    ({"min_severity": "HIGH", "file": "x.py"}, [("CRITICAL", "y.py:3")], False),
    ({"min_severity": "HIGH", "file": "x.py"}, [], False),
    ({"min_severity": "HIGH", "file": "tool/report.py"},
     [("HIGH", "Renamed field\n- File: tool/users.py:7\n- Issue: tool/report.py:6 still reads name")], True),
    ({"max_severity": "LOW"}, [("LOW", "x.py:1")], True),
    ({"max_severity": "LOW"}, [], True),
    ({"max_severity": "LOW"}, [("MEDIUM", "x.py:1")], False),
])
def test_the_live_verdict_reads_both_directions(expect: dict, findings: list, ok: bool) -> None:
    assert verdict(expect, findings) is ok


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


# --------------------------------------------------------------------------- #
# Live behavioural control (by hand; not collected as tests)
# --------------------------------------------------------------------------- #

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
    _g(work, "fetch", "-q", "origin")
    since = None
    for index, commit in enumerate(fx["commits"]):
        _write(work, commit["files"])
        _g(work, "add", "-A")
        _g(work, "commit", "-qm", commit["message"])
        if fx.get("since") == index:
            since = _g(work, "rev-parse", "HEAD")
    return work, since


def parse_findings(text: str) -> list[tuple[str, str]]:
    found = []
    for block in re.split(r"^### ", text, flags=re.M)[1:]:
        m = re.match(r"\[(CRITICAL|HIGH|MEDIUM|LOW)\]", block)
        if not m:
            continue
        # The WHOLE finding, not only its File/Location line: a reviewer may
        # anchor a break at the changed line and name the broken reader in the
        # Issue text (delta-interaction under the b3efbc08 prompt did exactly that).
        found.append((m.group(1), block))
    return found


def _claim(block: str) -> str:
    """The finding's own claim: every line but the Suggestion/Fix advice.

    A defect named only in the suggested fix was not reported (trust-symlink
    run 2 under the #2136 prompt named the symlink only there).
    """
    return "\n".join(line for line in block.splitlines()
                     if not re.match(r"- (Suggestion|Fix):", line))


def verdict(expect: dict, findings: list[tuple[str, str]]) -> bool:
    rank = SEVERITIES.index
    if "min_severity" in expect:
        # must_mention (post-hoc tightening, #2136): a HIGH about a DIFFERENT
        # defect on the same file scored OK before; the intended defect must
        # be named in the claim itself.
        mention = expect.get("must_mention")
        return any(rank(sev) >= rank(expect["min_severity"]) and expect["file"] in where
                   and (mention is None or re.search(mention, _claim(where), re.I) is not None)
                   for sev, where in findings)
    return all(rank(sev) <= rank(expect["max_severity"]) for sev, _ in findings)


def rescore(out: Path) -> int:
    """Re-read every transcript named in OUT/results.jsonl with the current verdict."""
    fixtures = load_fixtures()
    rows = [json.loads(line) for line in (out / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    failed = 0
    with (out / "rescored.jsonl").open("w", encoding="utf-8") as fh:
        for row in rows:
            path = out / f"{row['label']}-{row['fixture']}-{row['run']}.md"
            text = path.read_text(encoding="utf-8") if path.exists() else ""
            findings = parse_findings(text[text.find("## Findings"):]) if "## Findings" in text else []
            row["ok"] = row["ran"] and verdict(fixtures[row["fixture"]]["expect"], findings)
            row["findings"] = [[sev, re.search(r"^- (?:File|Location): `?([^`\n]+)", block, re.M).group(1)
                                if re.search(r"^- (?:File|Location): ", block, re.M) else ""]
                               for sev, block in findings]
            failed += not row["ok"]
            fh.write(json.dumps(row) + "\n")
    return 1 if failed else 0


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
    args.out.mkdir(parents=True, exist_ok=True)
    scratch = args.out / ".work"
    failed = 0
    for name in names:
        fx = fixtures[name]
        for run in range(1, args.runs + 1):
            root = scratch / f"{args.label}-{name}-{run}"
            shutil.rmtree(root, ignore_errors=True)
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
            text = transcript.read_text(encoding="utf-8") if transcript.exists() else ""
            findings = parse_findings(text[text.find("## Findings"):]) if "## Findings" in text else []
            ran = proc.returncode == 0 and "CODEX_REVIEW: ran" in proc.stdout
            ok = ran and verdict(fx["expect"], findings)
            failed += not ok
            row = {"label": args.label, "fixture": name, "run": run, "kind": fx["kind"], "rule": fx["rule"],
                   "ran": ran, "exit": proc.returncode,
                   "findings": [[sev, block.splitlines()[0]] for sev, block in findings],
                   "expect": fx["expect"], "ok": ok}
            with (args.out / "results.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
            print(json.dumps(row), flush=True)
            shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(scratch, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "live":
        raise SystemExit(live(sys.argv[2:]))
    if len(sys.argv) > 2 and sys.argv[1] == "rescore":
        raise SystemExit(rescore(Path(sys.argv[2])))
    raise SystemExit("usage: python -m tests.test_review_circuit_breakers live --out DIR --label L [names]")
