"""Model-presence checks key on the FULL model name, not a prefix (#910).

`curl /api/tags | grep -q "${GEMMA_MODEL%%:*}"` strips at the first colon, so
`gemma4:31b-it-qat` becomes `gemma4` - which also matches `gemma4-code:latest`.
The check passes with the configured model entirely absent, provided a sibling
sharing its prefix is registered. Both hosts register exactly such a pair.

IT WAS TEN SITES, NOT THE TWO THE ISSUE NAMES, and the difference is the point.
The issue's title says "shadowed by #903's serveability probe, not fixed", and
that is true at the two sites its author examined: a spurious tags pass is
caught downstream by a stronger probe. At the other EIGHT there is no probe at
all. Each of those prints an affirmative line interpolating the FULL model name
after checking only a prefix::

    [x] Model present: $QWEN_MODEL

- a success message claiming more than its input population supports, inside
the diagnostic commands people run to find out whether the lane works.

WHY THE DETECTOR IS NOT LINE-ORIENTED. Two of the ten split the pipeline across
lines - `TAGS=$(curl ... api/tags)` and then `if echo "$TAGS" | grep -q ...` -
so a single-line pattern sees eight and certifies the remaining two clean
forever. A line-oriented tripwire here would be the bug with a test around it.
The detector resolves the tags-derived variable across the file instead.

THE NEGATIVE CONTROL IS THE REAL PRE-FIX TREE, not a synthetic fixture. The
detector is run against the file contents as they existed at this branch's
merge base, and REQUIRED to find every known site there. A detector that finds
nothing proves nothing about a tree where nothing is wrong, so it is pointed at
a tree where everything was.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
COMMANDS = REPO / ".claude" / "commands"

# NO COUNT LIVES HERE (issue #910, condition B3). An earlier cut of this file
# pinned "exactly ten" per file, and a tripwire built to a hardcoded number
# certifies whatever it was not told about - the same defect as a hardcoded
# denominator, which this repository landed fixes for twice on the day this was
# written. A twelfth site added next month must fail this automatically, which
# a number cannot do.
#
# The population is DERIVED: every `${VAR%%:*}` used AS A GREP PATTERN. After
# the fix that set must be EMPTY; before it, non-empty and containing the
# split-line forms.

# The two sites whose pipeline spans two lines. Named not as a count but as the
# proof that the detector is not line-oriented: a single-line pattern reports
# eight where this reports ten, and these are the two it cannot see.
SPLIT_LINE_SITES = (
    ".claude/commands/qwen/status.md",
    ".claude/commands/gemma/status.md",
)

PREFIX_FILES = (
    ".claude/commands/qwen/auto.md",
    ".claude/commands/gemma/auto.md",
    ".claude/commands/qwen/status.md",
    ".claude/commands/gemma/status.md",
    ".claude/commands/cpp/init.md",
    ".claude/commands/cpp/status.md",
    ".claude/commands/cpp/update.md",
)

# `${VAR%%:*}` appearing as a grep PATTERN. Deliberately NOT restricted to
# /api/tags: site eleven greps `ollama ps` by prefix and would have been
# excluded by a tags-shaped detector, which is how it survived the issue, my
# first sweep and the orchestrator's.
GREP_PATTERN_PREFIX = re.compile(r'grep[^|]*"\$\{(\w+)%%:\*\}"')


def prefix_grep_patterns(text: str) -> list[tuple[int, str]]:
    """Every `${VAR%%:*}` used as a grep PATTERN, whatever it greps."""
    return [
        (i, line.strip())
        for i, line in enumerate(text.splitlines(), 1)
        if GREP_PATTERN_PREFIX.search(line)
    ]


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "model_presence"


def _fixture_sites(name: str) -> list[tuple[str, str]]:
    """(origin, line) pairs from a committed fixture.

    Committed rather than read from a git ref. An earlier cut ran the detector
    against `git merge-base HEAD origin/main`, which stops being a PRE-FIX
    reference the moment this lands on main - the control would then find
    nothing, fail its own non-empty assertion, and do so on every branch cut
    afterwards. A control that destroys itself on merge. Codex caught it.
    """
    out: list[tuple[str, str]] = []
    origin = ""
    for line in (FIXTURES / name).read_text(encoding="utf-8").splitlines():
        if line.startswith("# from "):
            origin = line[len("# from "):]
        elif line.strip() and not line.startswith("#"):
            out.append((origin, line))
    return out


def test_the_detector_finds_EXACTLY_the_defective_population() -> None:
    """THE CONTROL, with exact set equality against a committed pre-fix sample.

    "Some match overall" was not enough: a detector restricted to `echo "$TAGS"`
    satisfied it while ignoring every direct curl pipeline and the `ollama ps`
    site. Equality over the whole population is what proves coverage, and it
    carries no number - the population comes from the fixture.
    """
    sites = _fixture_sites("defective_pre_fix.txt")
    assert sites, "the defective fixture is empty - this control checks nothing"

    detected = {origin for origin, line in sites if prefix_grep_patterns(line)}
    expected = {origin for origin, _ in sites}
    missed = expected - detected
    assert not missed, (
        f"the detector does not see {len(missed)} of {len(expected)} known "
        f"defective sites: {sorted(missed)}. A detector that finds fewer sites "
        f"than existed certifies the remainder clean forever."
    )

    # BOTH SHAPES, named rather than counted: a line-oriented pattern sees the
    # direct pipelines and misses the variable-fed ones.
    assert any("status.md" in o for o in detected), "no split-line site detected"
    assert any("auto.md" in o for o in detected), "no direct-pipeline site detected"
    assert any("OLLAMA_PS" in line for _, line in sites), (
        "the fixture no longer carries the residency site, which a tags-shaped "
        "detector would have excluded"
    )


def test_no_grep_pattern_uses_a_prefix_now() -> None:
    """THE ASSERTION THE FIX EXISTS FOR - the population must be EMPTY.

    Derived over every command document and carrying no number, so a twelfth
    site added next month fails this on the day it lands.

    This test was DELETED for a while during review - I replaced the block it
    sat in while swapping out a different control, and the only tell was the
    collected count dropping from 21 to 12. Restored, and recorded because the
    file's primary assertion going missing is exactly the kind of absence the
    rest of this module exists to make loud.
    """
    offenders: list[str] = []
    for path in sorted(COMMANDS.rglob("*.md")):
        for lineno, line in prefix_grep_patterns(path.read_text(encoding="utf-8")):
            offenders.append(f"{path.relative_to(REPO)}:{lineno}: {line}")
    assert not offenders, (
        "a grep still matches on a model PREFIX, so it answers for any "
        "prefix-sharing sibling rather than the configured model:\n"
        + "\n".join(offenders)
    )


def test_the_detector_flags_NONE_of_the_legitimate_uses() -> None:
    """The GOOD half. A detector flagging all twenty is as useless as one
    flagging none, and only this direction catches it."""
    sites = _fixture_sites("legitimate_uses.txt")
    assert sites, "the legitimate fixture is empty - this control checks nothing"
    flagged = [(o, ln) for o, ln in sites if prefix_grep_patterns(ln)]
    assert not flagged, (
        f"the detector flags legitimate path derivations: {flagged}. Forcing "
        f"those to 'pass' means a blanket removal, which breaks the OpenCode "
        f"model reference."
    )


# #1587 R2 consolidated the two Codex NAME="${entry%%:*}" loops. Preserve
# the historical fixture above as the detector's GOOD control. The live source
# now binds the caller's exact server once, with both original callers retained.
CANONICAL_CODEX_BINDING = 'local server="$1" id="codex-$1" list state rc'
CANONICAL_CODEX_CALL = (
    'if cpp_register_codex_mcp second-opinion; then :; else '
    'echo "WARNING: Codex second-opinion setup incomplete"; fi'
)


def assert_legitimate_occurrences_survive(rel: str, text: str) -> None:
    want = Counter(
        ln for o, ln in _fixture_sites("legitimate_uses.txt") if o.rsplit(":", 1)[0] == rel
    )
    if rel == ".claude/commands/cpp/init.md":
        historical = want.pop('NAME="${entry%%:*}"')
        assert historical == 2, "retargeting must account for both historical Codex loops"
        want[CANONICAL_CODEX_BINDING] = 1
        want[CANONICAL_CODEX_CALL] = historical
    have = Counter(line.strip() for line in text.splitlines())
    for line, minimum in want.items():
        assert have[line] >= minimum, (
            f"{rel}: expected at least {minimum} occurrence(s) of {line!r}, found {have[line]}. "
            "A legitimate path/model derivation or its canonical registration caller was removed."
        )


@pytest.mark.parametrize(
    "rel", sorted({o.rsplit(":", 1)[0] for o, _ in _fixture_sites("legitimate_uses.txt")}), ids=str
)
def test_every_legitimate_occurrence_survives(rel: str) -> None:
    """Preserve live derivations and the multiplicity of their canonical callers."""
    assert_legitimate_occurrences_survive(rel, (REPO / rel).read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", json.loads((FIXTURES / "canonical_codex_survival.json").read_text()),
                         ids=lambda case: case["name"])
def test_canonical_derivation_and_each_caller_have_discriminating_controls(case) -> None:
    rel = ".claude/commands/cpp/init.md"
    if case["expected"] == "good":
        assert_legitimate_occurrences_survive(rel, case["text"])
    else:
        assert case["text"].count(case["missing_line"]) < case["minimum"], "fixture must omit its required occurrence"
        with pytest.raises(AssertionError, match=re.escape(repr(case["missing_line"]))):
            assert_legitimate_occurrences_survive(rel, case["text"])


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash runs the shipped expression")
@pytest.mark.parametrize(
    "registered,model,expect_found",
    [
        ('{"models":[{"name":"gemma4:31b-it-qat"}]}', "gemma4:31b-it-qat", True),
        ('{"models":[{"name":"gemma4-code:latest"}]}', "gemma4:31b-it-qat", False),
        ('{"models":[{"name":"gemma4:31b-it-qat-extra"}]}', "gemma4:31b-it-qat", False),
        ('{"models":[{"name":"ns/gemma4:31b-it-qat"}]}', "gemma4:31b-it-qat", False),
    ],
    ids=["exact-present", "prefix-sibling", "longer-tag", "namespaced"],
)
def test_the_SHIPPED_manifest_check_discriminates(
    registered: str, model: str, expect_found: bool
) -> None:
    """EXECUTED against the shipped grep expression, not a stand-in.

    The first cut asserted against a Python `exact_hit()` helper, which tests
    the helper: stripping the JSON quote boundaries from the SHIPPED checks left
    every case green while `gemma4:31b-it-qat-extra` was accepted for an absent
    `gemma4:31b-it-qat`. A test that supplies its own implementation of the
    thing under test cannot fail for the reason it exists. Codex found it.

    Both directions are required: asserting only that the sibling payload fails
    is satisfied by a check wedged at 'absent', which breaks every real
    preflight while looking like a working guard.

    `namespaced` expects ABSENT and I had it backwards on the first cut. The
    quoted form needs an opening quote where `"ns/gemma4...` has a slash, so
    the match correctly fails - which is the right answer, since a host
    registering the model under a namespace does not have it under the bare
    name. The test caught my expectation rather than the code, and that is
    recorded because adjusting an expectation to match observed output is how a
    control gets laundered into agreement.
    """
    greps = _tags_greps()
    assert greps, "no shipped manifest check found - this test checks nothing"
    m = re.search(r'grep -qF "(\\"\$(\w+)\\")"', greps[0][1])
    assert m, f"the shipped check has an unexpected shape: {greps[0][1]}"
    pattern, var = m.group(1), m.group(2)

    script = f'printf %s "$TAGS" | grep -qF "{pattern}" && echo FOUND || echo ABSENT'
    proc = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True,
        # negative-fixture: allow PATH is isolation, not an absence
        env={"PATH": "/usr/bin:/bin", "TAGS": registered, var: model},
    )
    got = "FOUND" in proc.stdout
    assert got is expect_found, (
        f"shipped check on {registered} for {model}: expected "
        f"{'FOUND' if expect_found else 'ABSENT'}, got {proc.stdout.strip()}"
    )


# `ollama ps` rows, kept short so the parametrize table stays readable.
PS_HDR = "NAME                     ID    SIZE   PROCESSOR         UNTIL\n"
PS_RESIDENT = PS_HDR + "gemma4:31b-it-qat  ab1  20 GB  100% GPU  4m\n"
PS_SPILLED = PS_HDR + "gemma4:31b-it-qat  ab1  20 GB  73%/27% CPU/GPU  4m\n"
PS_SIBLING = PS_HDR + "gemma4-code:latest  cd2  18 GB  100% GPU  4m\n"
PS_LONGER = PS_HDR + "gemma4:31b-it-qat-extra  x  9 GB  100% GPU  4m\n"
PS_NAMESPACED = PS_HDR + "ns/gemma4:31b-it-qat  y  9 GB  100% GPU  4m\n"
PS_BOTH = PS_SIBLING + "gemma4:31b-it-qat  ab1  20 GB  73%/27% CPU/GPU  4m\n"


def _tags_greps() -> list[tuple[str, str]]:
    """EVERY line that greps a model variable against the tags manifest.

    Enumerated INDEPENDENTLY of the shape being asserted. The first cut
    extracted only lines already matching the CORRECT shape, so stripping the
    JSON quote boundaries from a shipped check removed it from the population
    rather than failing it - the detector's denominator shrank silently and the
    suite stayed green. A control whose population is defined by the property
    it checks cannot fail.
    """
    out: list[tuple[str, str]] = []
    for path in sorted(COMMANDS.rglob("*.md")):
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "grep" not in line or "MODEL" not in line:
                continue
            if "api/tags" in line or '"$TAGS"' in line:
                out.append((f"{path.relative_to(REPO)}:{i}", line.strip()))
    return out


def test_every_tags_grep_matches_the_quoted_full_name() -> None:
    """Shape asserted over an INDEPENDENTLY enumerated population.

    A check that drops its quote boundaries is still a tags grep, so it stays
    in this population and fails here - which is what the shape assertion in
    the executed test could not do on its own.
    """
    greps = _tags_greps()
    assert greps, "no tags grep found at all - this control checks nothing"
    bad = [
        f"{origin}: {line}" for origin, line in greps
        if not re.search(r'grep -qF "\\"\$\w+_MODEL\\""', line)
    ]
    assert not bad, (
        "a manifest check does not match the quoted full model name, so it "
        "accepts a longer tag or a prefix sibling:\n" + "\n".join(bad)
    )


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is required to execute the block")
@pytest.mark.parametrize(
    "ps_output,expect",
    [
        (PS_HDR, "NOT LOADED"),
        (PS_SPILLED, "spilled"),
        (PS_RESIDENT, "resident"),
        (PS_SIBLING, "NOT LOADED"),
        # Codex: `grep -F "$MODEL"` matched these, so a longer tag or a
        # namespaced sibling answered for the configured model.
        (PS_LONGER, "NOT LOADED"),
        (PS_NAMESPACED, "NOT LOADED"),
        # A real table: sibling AND configured model both listed.
        (PS_BOTH, "spilled"),
    ],
    ids=["not-loaded", "spilled-to-cpu", "fully-resident", "sibling-only",
         "longer-tag-sibling", "namespaced-sibling", "both-rows-present"],
)
def test_the_residency_check_distinguishes_all_three_outcomes(
    ps_output: str, expect: str, tmp_path: Path
) -> None:
    """THREE outcomes, executed (issue #910 condition B2).

    Two of them used to collide: `grep X | grep -qv "100% GPU"` returns 1 when
    NO row matched and also when every matching row is resident, so "not loaded
    at all" and "perfectly resident" produced identical SILENCE - in the command
    that exists to report exactly that difference.

    A control asserting only the spilled case passes on the pre-fix code, which
    is why all three are committed. The fourth case is the prefix collision:
    with only the sibling loaded, the answer must be NOT LOADED.
    """
    # Through the ENVIRONMENT so newlines survive. An earlier cut interpolated
    # `{ps_output!r}` into the script: Python's repr turns a newline into a
    # literal backslash-n, which bash inside double quotes does not decode, so
    # awk received ONE record instead of a realistic multi-line `ollama ps`
    # table. Single-row fixtures concealed it; the header rows below do not.
    proc = subprocess.run(
        ["bash", "-c", 'GEMMA_MODEL="gemma4:31b-it-qat"\n' + _residency_block()],
        capture_output=True, text=True,
        # negative-fixture: allow PATH is isolation, not an absence
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "OLLAMA_PS": ps_output},
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, f"the residency block errored:\n{out}"

    # EXCLUSIVE, not merely present. "100% GPU resident" is a SUBSTRING of
    # "not 100% GPU resident", so asserting the healthy marker also matched the
    # warning - replacing the condition with `elif true` left every case green
    # while reporting every loaded model as spilled. Each outcome now requires
    # its own marker AND the absence of the other two.
    markers = {
        "NOT LOADED": "is NOT LOADED",
        "spilled": "spilled to CPU",
        "resident": "is loaded and 100% GPU resident",
    }
    assert markers[expect] in out, f"expected the {expect} line, got:\n{out}"
    for other, text in markers.items():
        if other != expect:
            assert text not in out, (
                f"output claims {other} as well as {expect} - the three outcomes "
                f"are not exclusive:\n{out}"
            )


def _residency_block() -> str:
    """The shipped residency branch, lifted from gemma/status.md."""
    text = (REPO / ".claude/commands/gemma/status.md").read_text(encoding="utf-8")
    start = text.index('    GEMMA_ROW=$(echo "$OLLAMA_PS"')
    end = text.index("    fi", start) + len("    fi")
    return text[start:end]


# --- A model is judged only against an endpoint that answered (issue #1263) ---
#
# `/cpp:update` and `/cpp:init` probed /api/version and then /api/tags
# UNCONDITIONALLY. When the host was down both failed for the one cause, and the
# run printed "Ollama NOT reachable" AND "Model '<m>' missing" plus rebuild
# advice - measured on 2026-09-22 against two powered-off hosts, four findings
# of which two were not observations. The blocks are EXECUTED here, both ways:
# unreachable must say "unknown" and never "missing", and a reachable host
# without the model must still say "missing" - a fix that silenced the model
# line entirely would pass the first case alone.

REACHABILITY_DOCS = (
    ".claude/commands/cpp/update.md",
    ".claude/commands/cpp/init.md",
)


def _probe_blocks(rel: str) -> list[tuple[str, str]]:
    """(prefix, bash block) for every fenced block that probes /api/version."""
    text = (REPO / rel).read_text(encoding="utf-8")
    out = []
    for block in re.findall(r"```bash\n(.*?)```", text, re.S):
        m = re.search(r"\$(QWEN|GEMMA)_ENDPOINT/api/version", block)
        if m and "api/tags" in block:
            out.append((m.group(1), block))
    return out


def _run_probe(prefix: str, block: str, endpoint: str) -> str:
    env = {
        **__import__("os").environ,
        "CPP_DIR": str(REPO),
        "CPP_CAPABILITIES_JSON": json.dumps(["qwen", "gemma"]),
        f"{prefix}_OLLAMA_URL": endpoint,
        f"{prefix}_MODEL": "probe-model:latest",
        f"{prefix}_LANE_PRESENT": "true",
        f"{prefix}_LANE_VERDICT": "checked",
    }
    script = "LOCAL_MODEL_LANE_STATUS_PARTS=()\n" + block
    return subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True, timeout=60
    ).stdout


def test_every_reachability_doc_has_both_probe_blocks() -> None:
    """The population the executed tests run over; empty would test nothing."""
    for rel in REACHABILITY_DOCS:
        assert sorted(p for p, _ in _probe_blocks(rel)) == ["GEMMA", "QWEN"], rel


@pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("curl") is None,
    reason="bash and curl are required to execute the block",
)
@pytest.mark.parametrize("rel", REACHABILITY_DOCS)
def test_an_unreachable_endpoint_reports_the_model_unknown_not_missing(rel: str) -> None:
    import socket

    # Precondition: the port really is closed, so this IS the unreachable case.
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", port)) != 0, "fixture port must be closed"

    for prefix, block in _probe_blocks(rel):
        out = _run_probe(prefix, block, f"http://127.0.0.1:{port}")
        assert "NOT reachable" in out, out
        assert "missing" not in out, f"{rel} {prefix}: a down host reported the model missing:\n{out}"
        assert "ollama pull" not in out, out
        assert "unknown (endpoint unreachable" in out, out


@pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("curl") is None,
    reason="bash and curl are required to execute the block",
)
@pytest.mark.parametrize("rel", REACHABILITY_DOCS)
@pytest.mark.parametrize(
    "tags_mode", ["ok", "http-500", "empty-body", "no-models-key"]
)
def test_a_reachable_endpoint_without_the_model_still_reports_missing(rel: str, tags_mode: str) -> None:
    """Missing only after the model list was READ (counter-model review).

    `http-500` is the case the first cut got wrong: /api/version answered,
    /api/tags returned an error, and the nested grep read that failure as an
    empty list - "missing", with rebuild advice. It must read `unknown`. The
    second review pass found the same for a 200 that is not a model list at all
    (`empty-body`, `no-models-key`): only `ok` is a population to judge.
    """
    import http.server
    import json
    import threading

    class Ollama(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/api/tags") and tags_mode != "ok":
                raw = {"http-500": b"", "empty-body": b"", "no-models-key": b"{}"}[tags_mode]
                self.send_response(500 if tags_mode == "http-500" else 200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            body: dict[str, object] = (
                {"version": "0.0.0"}
                if self.path.startswith("/api/version")
                else {"models": [{"name": "some-other:latest"}]}
            )
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_address[1]}"
        for prefix, block in _probe_blocks(rel):
            out = _run_probe(prefix, block, endpoint)
            assert "[x] Ollama reachable" in out, out
            if tags_mode == "ok":
                assert "Model 'probe-model:latest' missing" in out, out
                assert "unknown" not in out, out
            else:
                assert "missing" not in out, out
                assert "ollama pull" not in out, out
                assert "model list could not be read" in out, out
    finally:
        server.shutdown()


# --- Dynamic served-model listing for Qwen lane checks (issue #2045) ---

QWEN_MODEL_CHECK_DOCS = (
    ".claude/commands/cpp/update.md",
    ".claude/commands/cpp/init.md",
    ".claude/commands/cpp/status.md",
    ".claude/commands/qwen/status.md",
    ".claude/commands/qwen/auto.md",
    ".claude/commands/qwen/exec.md",
)


def _qwen_tags_block(rel: str) -> str:
    text = (REPO / rel).read_text(encoding="utf-8")
    blocks = re.findall(r"```bash\n(.*?)```", text, re.S)
    if rel == ".claude/commands/qwen/status.md":
        step1 = next((b for b in blocks if "$QWEN_ENDPOINT/api/version" in b and "VERSION_JSON" in b), None)
        step2 = next((b for b in blocks if "$QWEN_ENDPOINT/api/tags" in b and "QWEN_MODEL" in b), None)
        if step1 and step2:
            return step1 + "\n" + step2
        raise AssertionError(f"missing Qwen Step 1 or Step 2 bash block in {rel}")
    for block in blocks:
        if "$QWEN_ENDPOINT/api/tags" in block and "QWEN_MODEL" in block:
            return block
    raise AssertionError(f"no Qwen /api/tags bash block found in {rel}")


def _run_qwen_tags_block(
    rel: str, endpoint: str, model: str, tmp_path: Path, *, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    import os

    block = _qwen_tags_block(rel)
    stub_bin = tmp_path / "stub-bin"
    stub_bin.mkdir(exist_ok=True)
    fake_qwen = stub_bin / "qwen"
    if not fake_qwen.exists():
        fake_qwen.write_text("#!/usr/bin/env bash\necho '--output-format'\n", encoding="utf-8")
        fake_qwen.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{stub_bin}{os.pathsep}{os.environ.get('PATH', '')}",
        "HOME": str(tmp_path),
        "CPP_DIR": str(REPO),
        "CPP_CAPABILITIES_JSON": json.dumps(["qwen"]),
        "QWEN_OLLAMA_URL": endpoint,
        "QWEN_MODEL": model,
        "QWEN_LANE_PRESENT": "true",
        "QWEN_LANE_VERDICT": "checked",
    }
    if extra_env:
        env.update(extra_env)
    script = "LOCAL_MODEL_LANE_STATUS_PARTS=()\n" + block
    return subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True, timeout=60
    )


@pytest.mark.skipif(
    shutil.which("bash") is None
    or shutil.which("curl") is None
    or shutil.which("python3") is None,
    reason="bash, curl, and python3 are required to execute the Qwen tags blocks",
)
@pytest.mark.parametrize("rel", QWEN_MODEL_CHECK_DOCS)
@pytest.mark.parametrize(
    "scenario",
    [
        "present",
        "present-json-escaped",
        "absent-parent-model-only",
        "absent-other-qwen",
        "absent-no-qwen",
        "absent-empty",
        "http-500",
        "empty-body",
        "no-models-key",
        "corrupt-json",
        "non-list-models",
        "malformed-entries",
    ],
)
def test_qwen_model_presence_checks_list_served_models_and_stay_honest(
    rel: str, scenario: str, tmp_path: Path
) -> None:
    """Issue #2045: all five Qwen /api/tags blocks use decoded JSON membership, validate strictly, and withhold URLs."""
    import http.server
    import threading

    payloads: dict[str, tuple[int, bytes]] = {
        "present": (
            200,
            json.dumps(
                {"models": [{"name": "qwen4-code:latest"}, {"name": "qwen4:35b-a3b"}]}
            ).encode(),
        ),
        "present-json-escaped": (
            200,
            b'{"models": [{"name": "qwen4\\u002dcode:latest"}]}',
        ),
        "absent-parent-model-only": (
            200,
            json.dumps(
                {
                    "models": [
                        {
                            "name": "qwen4:35b-a3b",
                            "details": {"parent_model": "qwen4-code:latest"},
                        }
                    ]
                }
            ).encode(),
        ),
        "absent-other-qwen": (
            200,
            json.dumps(
                {
                    "models": [
                        {"name": "qwen4-code:latest"},
                        {"name": "qwen4:35b-a3b"},
                        {"name": "llama3:8b"},
                    ]
                }
            ).encode(),
        ),
        "absent-no-qwen": (
            200,
            json.dumps(
                {"models": [{"name": "llama3:8b"}, {"name": "gemma4:31b"}]}
            ).encode(),
        ),
        "absent-empty": (200, json.dumps({"models": []}).encode()),
        "http-500": (500, b""),
        "empty-body": (200, b""),
        "no-models-key": (200, b"{}"),
        "corrupt-json": (200, b'{"models": [broken'),
        "non-list-models": (200, b'{"models": "not-a-list"}'),
        "malformed-entries": (200, b'{"models": [null, {"name": 42}]}'),
    }
    tags_status, tags_bytes = payloads[scenario]

    class StubOllama(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/api/version"):
                body = b'{"version": "0.6.0"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(tags_status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(tags_bytes)))
            self.end_headers()
            self.wfile.write(tags_bytes)

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), StubOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        marker = "secret-endpoint-marker"
        endpoint = f"http://user:{marker}@127.0.0.1:{server.server_address[1]}"
        model = (
            "qwen4-code:latest"
            if scenario in ("present", "present-json-escaped", "absent-parent-model-only")
            else "qwen3.8-code:latest"
        )
        # Always run with PYTHONOPTIMIZE=1 to verify validation does not rely on `assert`.
        proc = _run_qwen_tags_block(
            rel, endpoint, model, tmp_path, extra_env={"PYTHONOPTIMIZE": "1"}
        )
        out = proc.stdout + proc.stderr
        assert "ollama pull" not in out, f"{rel} ({scenario}) must not hard-code ollama pull:\n{out}"
        assert "ollama create" not in out, f"{rel} ({scenario}) must not hard-code ollama create:\n{out}"
        assert endpoint not in out, f"{rel} ({scenario}) leaked endpoint URL:\n{out}"
        assert marker not in out, f"{rel} ({scenario}) leaked endpoint marker:\n{out}"
        assert f"127.0.0.1:{server.server_address[1]}" not in out, (
            f"{rel} ({scenario}) leaked endpoint host:port:\n{out}"
        )

        if scenario.startswith("present"):
            assert proc.returncode == 0, out
            assert "[x] Model present: qwen4-code:latest" in out, out
            assert "missing" not in out and "unknown" not in out, out
        elif scenario.startswith("absent-"):
            if rel in (".claude/commands/qwen/auto.md", ".claude/commands/qwen/exec.md"):
                assert proc.returncode == 1, out
            assert f"[ ] Model '{model}' missing; served:" in out, out
            assert "set QWEN_MODEL=<one of these>" in out, out
            if scenario == "absent-parent-model-only":
                assert "[x] Model present" not in out, "details.parent_model must not satisfy membership"
                assert "served: qwen4:35b-a3b" in out, out
            elif scenario == "absent-other-qwen":
                assert "qwen4-code:latest, qwen4:35b-a3b" in out, out
                assert "llama3:8b" not in out, "qwen* filter should focus on served qwen models when present"
            elif scenario == "absent-no-qwen":
                assert "llama3:8b, gemma4:31b" in out, out
            else:
                assert "served: (none)" in out, out
        else:
            if rel in (".claude/commands/qwen/auto.md", ".claude/commands/qwen/exec.md"):
                assert proc.returncode == 1, out
            assert f"[?] Model '{model}' unknown" in out, out
            assert "configured QWEN_OLLAMA_URL (value withheld)" in out, out
            assert "missing" not in out, f"{rel} ({scenario}) rendered unreadable tags as missing:\n{out}"
    finally:
        server.shutdown()


@pytest.mark.skipif(
    shutil.which("bash") is None
    or shutil.which("curl") is None
    or shutil.which("python3") is None,
    reason="bash, curl, and python3 are required to execute the Qwen reachability blocks",
)
@pytest.mark.parametrize("rel", QWEN_MODEL_CHECK_DOCS)
def test_qwen_unreachable_endpoint_withholds_url(rel: str, tmp_path: Path) -> None:
    """Issue #2045: unreachable-server diagnostics withhold QWEN_OLLAMA_URL in all five commands."""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]

    marker = "secret-unreachable-marker"
    endpoint = f"http://user:{marker}@127.0.0.1:{closed_port}"
    proc = _run_qwen_tags_block(
        rel, endpoint, "qwen4-code:latest", tmp_path, extra_env={"PYTHONOPTIMIZE": "1"}
    )
    out = proc.stdout + proc.stderr
    assert endpoint not in out, f"{rel} leaked unreachable endpoint URL:\n{out}"
    assert marker not in out, f"{rel} leaked unreachable endpoint marker:\n{out}"
    assert f"127.0.0.1:{closed_port}" not in out, f"{rel} leaked unreachable host:port:\n{out}"
    assert "configured QWEN_OLLAMA_URL (value withheld)" in out, out
    if rel in (".claude/commands/qwen/auto.md", ".claude/commands/qwen/exec.md"):
        assert proc.returncode == 1, out
        assert "not reachable" in out.lower(), out
    else:
        assert "not reachable" in out.lower(), out
        assert "[?] Model 'qwen4-code:latest' unknown" in out, out


@pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("curl") is None,
    reason="bash and curl are required for the pre-change negative control",
)
def test_pre_fix_qwen_block_negative_control_omits_served_models() -> None:
    """Negative control (#2045): the committed pre-fix Tier 6 block fails to list served models."""
    import http.server
    import threading

    pre_fix_doc = (REPO / "tests/fixtures/npm_global_upgrade/update_5d_pre_fix.md").read_text(
        encoding="utf-8"
    )
    match = re.search(r"(QWEN_ENDPOINT=.*?fi\s*\n\s*fi)", pre_fix_doc, re.S)
    assert match, "precondition: pre-fix fixture must contain the legacy Tier 6 Qwen block"
    pre_fix_block = match.group(1)

    class StubOllama(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = (
                b'{"version":"0.6.0"}'
                if self.path.startswith("/api/version")
                else json.dumps(
                    {"models": [{"name": "qwen4-code:latest"}, {"name": "qwen4:35b-a3b"}]}
                ).encode()
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), StubOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_address[1]}"
        proc = subprocess.run(
            ["bash", "-c", pre_fix_block],
            env={
                **__import__("os").environ,
                "QWEN_OLLAMA_URL": endpoint,
                "QWEN_MODEL": "qwen3.8-code:latest",
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        out = proc.stdout + proc.stderr
        assert "ollama pull qwen3.8:27b" in out, out
        assert "qwen4-code:latest" not in out, "pre-fix block must NOT list served models"
        assert "set QWEN_MODEL=" not in out, "pre-fix block must NOT instruct setting QWEN_MODEL"
    finally:
        server.shutdown()


def test_cpp_update_and_init_tier6_qwen_model_check_parity_and_help_example() -> None:
    """Issue #2045: /cpp:update and /cpp:init share identical Tier-6 Qwen defaults and diagnosis."""
    update_block = _qwen_tags_block(".claude/commands/cpp/update.md")
    init_block = _qwen_tags_block(".claude/commands/cpp/init.md")

    def _normalize_qwen_core(block: str) -> list[str]:
        start = block.index("QWEN_ENDPOINT=")
        lines = [line.strip() for line in block[start:].splitlines()]
        out: list[str] = []
        for line in lines:
            if not line or line.startswith("#"):
                continue
            if line.startswith("echo \"✓ Tier 6") or line.startswith("LOCAL_MODEL_LANE_STATUS_PARTS"):
                break
            if line == "fi" and out and out[-1] == "fi":
                break
            out.append(line)
        return out

    assert _normalize_qwen_core(update_block) == _normalize_qwen_core(init_block), (
        "Tier 6 Qwen model-presence blocks in cpp/update.md and cpp/init.md have drifted"
    )
    help_text = (REPO / ".claude/commands/qwen/help.md").read_text(encoding="utf-8")
    assert "Example recipe" in help_text and "ollama pull" in help_text and "ollama create" in help_text
