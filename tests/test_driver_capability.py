"""Pin: driver capability is declared data, checked before assignment (issue #783).

CPP has four drivers that carry a GitHub issue end to end. The ELI5 gate (#775)
and the delegated drivers' Step 3 gate (#774/#784) both answer "should this work
be done, and is this the right plan?". Nothing answered "can this driver do this
work AT ALL?" - and for three of the four the answer is structurally no for whole
classes of issue: they wrap their model in an IMPLEMENTATION-ONLY execution fence
(so the deliverable can only be a source diff), and none can reach a live source.

Observed twice in one evening on the `kyle-completion` wave (2026-09-05), by two
different workers on two different drivers, and caught both times only because
the worker read its own fence and refused. That is discipline, not mechanism.

This suite is the mechanism, and it is deliberately built the harder way round:
the expected matrix is DERIVED FROM THE DRIVER DOCUMENTS rather than restated
from the helper. A test that copied `flow-driver-capability.sh`'s own table would
pass forever while the table drifted from the fences it describes - the exact
decoration failure #701 named about its own lexicon, and the reason the helper
publishes its data to three readers instead of merely existing. So:

- if a delegated driver loses its IMPLEMENTATION-ONLY fence, `scope` becomes a
  lie and this file goes red;
- if `codex/auto.md` stops specifying `--sandbox workspace-write`, the basis for
  `web: no` is gone and this file goes red;
- if `templates/opencode-gemma.json` stops denying `webfetch`/`websearch`, the
  hardest of the three web claims is gone and this file goes red.

The registry half is pinned by behaviour rather than by text: the roster
annotation must be DERIVED from the helper, so a run with the helper removed must
render no fence at all rather than a remembered one.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CAP = ROOT / "scripts" / "flow-driver-capability.sh"
REGISTRY = ROOT / "scripts" / "flow-wave-registry.sh"
COMMANDS = ROOT / ".claude" / "commands"
GEMMA_PROFILE = ROOT / "templates" / "opencode-gemma.json"

# Drives a real `bash` subprocess; the CI validate container may not ship one,
# so skip there (CPP core directive, same shape as the other flow suites).
requires_bash = pytest.mark.skipif(
    shutil.which("bash") is None, reason="requires bash on PATH"
)
requires_jq = pytest.mark.skipif(
    shutil.which("jq") is None, reason="requires jq on PATH"
)

#: The three drivers that delegate implementation to another model. Each wraps it
#: in the execution fence #735 introduced, which is what makes them
#: implementation-only, and none of the three can consult a live source.
DELEGATED = ("codex", "qwen", "gemma", "copilot")

FENCE_SENTENCE = (
    "You are an IMPLEMENTATION-ONLY agent. Your SOLE job is to write and modify"
)


def _driver_doc(family: str) -> str:
    return (COMMANDS / family / "auto.md").read_text(encoding="utf-8")


def _run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    return subprocess.run(
        ["bash", str(CAP), *args],
        capture_output=True,
        text=True,
        env=full_env,
    )


def _fields(stdout: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in stdout.splitlines():
        if "=" in line and line.startswith("FLOW_DRIVER"):
            key, _, value = line.partition("=")
            out[key] = value
    return out


def _verdict(stdout: str, prefix: str) -> str:
    for line in reversed(stdout.splitlines()):
        if line.startswith(f"{prefix}: "):
            return line.split(": ", 1)[1]
    raise AssertionError(f"no {prefix} verdict line in:\n{stdout}")


# ---------------------------------------------------------------------------
# The matrix must match the tree it describes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("family", DELEGATED, ids=DELEGATED)
def test_delegated_drivers_still_carry_the_implementation_only_fence(family: str) -> None:
    """`scope: implementation-only` is only true while the fence is really there.

    This is the precondition for the helper's claim, asserted against the driver
    document rather than against the helper - a negative-condition fixture must
    assert its own precondition (the #697 convention), and here the precondition
    IS the evidence.
    """
    assert FENCE_SENTENCE in _driver_doc(family), (
        f"{family}/auto.md no longer carries the IMPLEMENTATION-ONLY execution fence, "
        "so flow-driver-capability.sh's `scope: implementation-only` for it is now a "
        "false claim (issue #783). Either restore the fence or change the declared data."
    )


@requires_bash
@pytest.mark.parametrize("family", DELEGATED, ids=DELEGATED)
def test_declared_scope_matches_the_fence(family: str) -> None:
    proc = _run("show", f"{family}:auto")
    assert proc.returncode == 0, proc.stderr
    fields = _fields(proc.stdout)
    assert fields["FLOW_DRIVER_SCOPE"] == "implementation-only"
    assert "research" in fields["FLOW_DRIVER_CANNOT"], (
        "an implementation-only driver cannot produce a finding, so `research` must "
        "appear in what it cannot take"
    )


@requires_bash
@pytest.mark.parametrize("spelling", ["agy", "/agy", "agy:auto", "/agy:auto", "antigravity", "agy (Pro)"])
def test_agy_driver_aliases_and_measured_capabilities(spelling: str) -> None:
    """AGY drives /flow:auto directly with no delegated fence (#2057)."""
    proc = _run("show", spelling)
    assert proc.returncode == 0, proc.stderr
    assert _verdict(proc.stdout, "FLOW_DRIVER") == "known"
    fields = _fields(proc.stdout)
    assert fields["FLOW_DRIVER"] == "agy"
    assert fields["FLOW_DRIVER_SCOPE"] == "general"
    assert fields["FLOW_DRIVER_WEB"] == "yes"
    assert fields["FLOW_DRIVER_CONTAINER"] == "yes"
    assert fields["FLOW_DRIVER_META"] == "yes"
    assert fields["FLOW_DRIVER_CANNOT"] == "-"
    assert fields["FLOW_DRIVER_FENCE"] == "general,web"

    chk = _run("check", spelling, "--needs", "implementation,research,web,container,meta")
    assert chk.returncode == 0, chk.stderr
    assert _verdict(chk.stdout, "FLOW_DRIVER_CHECK") == "fit"


@requires_bash
def test_flow_auto_is_the_declared_general_driver() -> None:
    """The matrix needs a positive case, or `cannot` is unfalsifiable.

    If every driver were implementation-only and web-less, "route it elsewhere"
    would name nowhere - and a check that can only ever say `mismatch` teaches a
    reader to stop reading it.
    """
    proc = _run("show", "flow:auto")
    assert proc.returncode == 0, proc.stderr
    fields = _fields(proc.stdout)
    assert fields["FLOW_DRIVER_SCOPE"] == "general"
    assert fields["FLOW_DRIVER_WEB"] == "yes"
    assert fields["FLOW_DRIVER_CANNOT"] == "-"
    assert FENCE_SENTENCE not in _driver_doc("flow"), (
        "flow/auto.md must NOT carry an implementation-only fence - Claude implements "
        "directly there, which is the whole basis for `scope: general`"
    )


def test_codex_web_basis_is_still_the_sandbox_flag() -> None:
    """`web: no` for codex rests on one flag in one document. Pin the flag.

    Nothing else stops Codex reaching the network, so if #735's downgrade were
    ever reverted the declared data would silently overstate the block.
    """
    doc = _driver_doc("codex")
    assert "--sandbox workspace-write" in doc, (
        "codex/auto.md no longer specifies `--sandbox workspace-write`, which is the "
        "sole basis for flow-driver-capability.sh declaring `web: no` for codex:auto "
        "(issue #783/#735)"
    )


@requires_bash
def test_codex_web_basis_names_the_sandbox() -> None:
    fields = _fields(_run("show", "codex:auto").stdout)
    assert fields["FLOW_DRIVER_WEB"] == "no"
    assert "sandbox" in fields["FLOW_DRIVER_WEB_BASIS"], (
        "the recorded basis must name the mechanism, so a reader who doubts the claim "
        "has something to check"
    )


def test_gemma_web_basis_is_still_the_profile_denial() -> None:
    """The hardest of the three web claims - a named tool denial in the profile."""
    profile = json.loads(GEMMA_PROFILE.read_text(encoding="utf-8"))
    blob = json.dumps(profile)
    assert '"webfetch": "deny"' in blob.replace("\\", ""), (
        "templates/opencode-gemma.json no longer denies `webfetch`; gemma:auto's "
        "`web: no` was the one MECHANICAL denial of the three (issue #783/#752)"
    )
    assert '"websearch": "deny"' in blob.replace("\\", "")


@requires_bash
def test_qwen_web_basis_does_not_overstate_the_block() -> None:
    """Honesty check, and the one this suite exists to keep honest.

    Qwen Code CLI has web tools upstream; the CPP lane configures none, and the
    Docker sandbox is skipped entirely for a remote endpoint (#749) - qwen/auto.md
    says in as many words that network from model-run shell commands is NOT
    blocked. So the verdict is right but the BASIS is an absence of provision, and
    recording it as a denial would be the kind of overstatement that gets a whole
    matrix disbelieved.
    """
    fields = _fields(_run("show", "qwen:auto").stdout)
    assert fields["FLOW_DRIVER_WEB"] == "no"
    basis = fields["FLOW_DRIVER_WEB_BASIS"]
    assert "unconfigured" in basis, f"expected an absence-of-provision basis, got {basis!r}"
    assert "denied" not in basis and "blocked" not in basis, (
        "qwen's web basis must not claim a mechanical denial it does not have"
    )


# ---------------------------------------------------------------------------
# The third axis: container-runtime access (issue #835)
#
# Unlike scope and web, this axis does NOT track the implementation-only fence
# - qwen:auto is implementation-only and web=no, yet its shell commands reach
# docker unconfined. Every value here was measured by actually running the
# command through each driver's real harness (gemma via `/gemma:exec`, codex
# via `codex exec --sandbox workspace-write`, qwen via the CPP lane's real
# remote-endpoint condition), not inferred from a permission file and assumed -
# reading gemma's config and running the docker call through it gave different
# confidence, which is the entire reason this suite pins the MEASURED value.
# ---------------------------------------------------------------------------

#: Expected FLOW_DRIVER_CONTAINER per driver, measured empirically (#835).
CONTAINER_EXPECTED = {
    "flow:auto": "yes",
    "codex:auto": "no",
    "qwen:auto": "yes",
    "gemma:auto": "no",
    "copilot:auto": "no",
}


@requires_bash
@pytest.mark.parametrize(
    ("driver", "expected"), sorted(CONTAINER_EXPECTED.items()), ids=list(CONTAINER_EXPECTED)
)
def test_declared_container_matches_the_measurement(driver: str, expected: str) -> None:
    fields = _fields(_run("show", driver).stdout)
    assert fields["FLOW_DRIVER_CONTAINER"] == expected, (
        f"{driver}'s declared container access ({fields['FLOW_DRIVER_CONTAINER']!r}) no "
        f"longer matches the measured value ({expected!r}, issue #835) - re-measure "
        "before changing the declared data, do not infer from config alone"
    )
    assert fields["FLOW_DRIVER_CONTAINER_BASIS"], (
        f"{driver} must record HOW its container verdict was reached, mirroring web_basis"
    )


def test_codex_container_basis_is_still_the_same_sandbox_flag() -> None:
    """codex's `container: no` rests on the identical flag as `web: no`.

    Pinned separately from the web test so a reader sees both claims trace to
    one mechanism rather than assuming two independent findings.
    """
    doc = _driver_doc("codex")
    assert "--sandbox workspace-write" in doc, (
        "codex/auto.md no longer specifies `--sandbox workspace-write`, which is also "
        "the basis for flow-driver-capability.sh's `container: no` for codex:auto "
        "(issue #835)"
    )


@requires_bash
def test_codex_container_basis_names_the_sandbox() -> None:
    fields = _fields(_run("show", "codex:auto").stdout)
    assert fields["FLOW_DRIVER_CONTAINER"] == "no"
    assert "sandbox" in fields["FLOW_DRIVER_CONTAINER_BASIS"]


def test_gemma_container_basis_is_still_the_profile_denial() -> None:
    """The same mechanical denial that grounds `web: no` also denies docker."""
    profile = json.loads(GEMMA_PROFILE.read_text(encoding="utf-8"))
    blob = json.dumps(profile).replace("\\", "")
    assert '"docker*": "deny"' in blob, (
        "templates/opencode-gemma.json no longer denies `docker*`; gemma:auto's "
        "`container: no` rests on this rule (issue #752/#835)"
    )


@requires_bash
def test_qwen_container_basis_does_not_overstate_to_an_untested_condition() -> None:
    """Honesty check, mirrored from the web one: a `yes` must not overstate either.

    qwen's container access was measured for the CPP lane's real condition (a
    remote Ollama endpoint, sandbox skipped per #749) - not for a local endpoint,
    where the Docker/Seatbelt sandbox is active and was never tested. The basis
    must say so, or a reader could assume the `yes` generalizes to a condition
    nobody measured.
    """
    fields = _fields(_run("show", "qwen:auto").stdout)
    assert fields["FLOW_DRIVER_CONTAINER"] == "yes"
    basis = fields["FLOW_DRIVER_CONTAINER_BASIS"]
    assert "untested" in basis or "not tested" in basis, (
        f"qwen's container basis must name the untested local-endpoint condition, got {basis!r}"
    )


@requires_bash
def test_check_refuses_container_work_for_the_two_sandboxed_drivers() -> None:
    """The #831 mis-route, pinned: codex and gemma cannot take container work."""
    for driver in ("codex:auto", "gemma:auto"):
        proc = _run("check", driver, "--needs", "container")
        assert proc.returncode == 1, f"{driver}: {proc.stdout}"
        assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "mismatch"
        assert "container" in _fields(proc.stdout)["FLOW_DRIVER_UNMET"]
        assert "FLOW_DRIVER_BLOCKED: container - " in proc.stdout


@requires_bash
def test_check_fits_container_work_for_qwen_and_flow() -> None:
    """The positive case: without it, `container` could only ever mismatch."""
    for driver in ("qwen:auto", "flow:auto"):
        proc = _run("check", driver, "--needs", "container")
        assert proc.returncode == 0, f"{driver}: {proc.stdout}"
        assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "fit"


@requires_bash
def test_container_need_is_a_valid_need() -> None:
    """`container` must be accepted by the enum this helper validates against."""
    proc = _run("check", "gemma:auto", "--needs", "container")
    assert "unknown need" not in proc.stderr, proc.stderr


# ---------------------------------------------------------------------------
# The helper's own contract
# ---------------------------------------------------------------------------


@requires_bash
def test_check_reports_fit_for_work_the_driver_can_do() -> None:
    proc = _run("check", "codex:auto", "--needs", "implementation")
    assert proc.returncode == 0, proc.stderr
    assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "fit"


@requires_bash
@pytest.mark.parametrize(
    ("driver", "need"),
    [(f"{family}:auto", need) for family in DELEGATED for need in ("research", "web")],
)
def test_check_refuses_the_two_observed_mis_routes(driver: str, need: str) -> None:
    """The two failures the issue was filed about, one case each, all three drivers."""
    proc = _run("check", driver, "--needs", need)
    assert proc.returncode == 1, (
        f"{driver} --needs {need} must be a mismatch and exit 1; got "
        f"{proc.returncode}\n{proc.stdout}"
    )
    assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "mismatch"
    assert need in _fields(proc.stdout)["FLOW_DRIVER_UNMET"]
    assert f"FLOW_DRIVER_BLOCKED: {need} - " in proc.stdout, (
        "a mismatch must say WHY, naming the need; a bare verdict is the kind of "
        "refusal a reader routes around"
    )


@requires_bash
def test_flow_auto_can_take_both_classes() -> None:
    proc = _run("check", "flow:auto", "--needs", "research,web")
    assert proc.returncode == 0, proc.stdout
    assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "fit"


@requires_bash
def test_an_unknown_need_is_a_usage_error_not_a_silent_fit() -> None:
    """A typo that reads as `fit` is the decoration failure in miniature."""
    proc = _run("check", "codex:auto", "--needs", "reserch")
    assert proc.returncode == 2, proc.stdout
    assert "unknown need" in proc.stderr


@requires_bash
def test_an_unknown_driver_is_unanswered_and_fails_open() -> None:
    """Failing closed on a downstream driver would block a wave over a name.

    `unknown` is a STATE, not a failure - the same rule #674 records for the
    registry: a new verdict must never become a new exit code.
    """
    proc = _run("check", "somebody-elses:auto", "--needs", "web")
    assert proc.returncode == 0, proc.stdout
    assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "unknown"
    assert _fields(proc.stdout)["FLOW_DRIVER_SCOPE"] == "-", (
        "an unknown driver must assert nothing; a '-' is the only honest answer"
    )


@requires_bash
@pytest.mark.parametrize("spelling", ["codex:auto", "/codex:auto", "codex", "codex:auto (gpt-5.5)"])
def test_driver_names_are_accepted_as_actually_written(spelling: str) -> None:
    """`--driver` is free text (#699) and is written four different ways in practice.

    Downgrading `flow:auto (Opus 5)` to `unknown` on a parenthesis would make the
    roster annotation vanish exactly when a wave bothered to be specific.
    """
    fields = _fields(_run("show", spelling).stdout)
    assert fields["FLOW_DRIVER"] == "codex:auto", f"{spelling!r} did not resolve"


@requires_bash
def test_list_covers_every_declared_driver() -> None:
    """The text lane needs no jq, so it is the one that must always answer."""
    proc = _run("list")
    assert proc.returncode == 0, proc.stderr
    for driver in ("flow:auto", "codex:auto", "qwen:auto", "gemma:auto", "copilot:auto"):
        assert driver in proc.stdout, proc.stdout
    codex_row = next(
        line for line in proc.stdout.splitlines() if line.lstrip().startswith("codex:auto ")
    )
    assert codex_row.endswith("cannot=research web container meta")
    assert "unbound variable" not in proc.stderr


@requires_bash
@requires_jq
def test_json_list_covers_every_declared_driver() -> None:
    proc = _run("list", "--json")
    assert proc.returncode == 0, proc.stderr
    rows = json.loads(proc.stdout)
    assert {row["driver"] for row in rows} == {
        "flow:auto",
        "codex:auto",
        "qwen:auto",
        "gemma:auto",
        "copilot:auto",
        "agy",
    }
    codex_row = next(row for row in rows if row["driver"] == "codex:auto")
    assert codex_row["cannot"] == ["research", "web", "container", "meta"]
    assert "|" not in codex_row["container_basis"]


@requires_bash
def test_json_list_refuses_loudly_without_jq(tmp_path: Path) -> None:
    """Silent-empty-success is a worse failure than the one this helper fixes.

    Found by CI, whose container ships no jq: `list --json` returned empty stdout
    and exited 0 while the local run passed. A scripted consumer would read that
    as "no drivers are declared" - a capability claim, made by an absent formatter.

    The other three lanes need no jq and must keep answering, so the check is
    scoped to --json rather than hoisted to the top of the script.
    """
    fake_path = tmp_path / "bin"
    fake_path.mkdir()
    for tool in ("bash", "sed", "tr", "printf", "dirname", "readlink"):
        real = shutil.which(tool)
        if real:
            (fake_path / tool).symlink_to(real)

    env = {"PATH": str(fake_path)}
    proc = subprocess.run(
        ["bash", str(CAP), "list", "--json"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert shutil.which("jq", path=str(fake_path)) is None, (
        "precondition: this fixture must construct a PATH without jq (#697)"
    )
    assert proc.returncode == 2, f"expected a loud refusal, got {proc.returncode}"
    assert "jq is required" in proc.stderr
    assert proc.stdout == "", "nothing may reach stdout when the answer is unavailable"

    # ...and the lanes that do not need jq still answer on that same PATH.
    text = subprocess.run(
        ["bash", str(CAP), "check", "gemma:auto", "--needs", "web"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert text.returncode == 1, text.stderr
    assert "FLOW_DRIVER_CHECK: mismatch" in text.stdout


# ---------------------------------------------------------------------------
# The roster reads it back - the anti-decoration half
# ---------------------------------------------------------------------------


@requires_bash
@requires_jq
def test_roster_annotates_a_role_with_its_driver_fence(tmp_path: Path) -> None:
    """The feature, end to end: the mismatch is visible at ASSIGNMENT time.

    `worker-2 -> ... driver=gemma:auto[impl-only,no-web]` is what an orchestrator
    reads before routing a research ticket, instead of learning it when the worker
    refuses.
    """
    env = {
        "FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "reg"),
        "FLOW_WAVE_SOCK_DIR": str(tmp_path / "socks"),
    }
    reg = lambda *a: subprocess.run(  # noqa: E731 - a local alias keeps the cases readable
        ["bash", str(REGISTRY), *a],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )

    reg("register", "worker-2", "--wave", "w", "--driver", "gemma:auto")
    listing = reg("list", "--wave", "w").stdout
    assert "driver=gemma:auto[impl-only,no-web,no-container,no-meta]" in listing, listing

    got = reg("get", "worker-2", "--wave", "w").stdout
    fields = dict(
        line.split("=", 1) for line in got.splitlines() if line.startswith("FLOW_WAVE_DRIVER")
    )
    assert fields["FLOW_WAVE_DRIVER"] == "gemma:auto"
    assert fields["FLOW_WAVE_DRIVER_SCOPE"] == "implementation-only"
    assert fields["FLOW_WAVE_DRIVER_WEB"] == "no"
    assert fields["FLOW_WAVE_DRIVER_CONTAINER"] == "no"
    assert fields["FLOW_WAVE_DRIVER_META"] == "no"
    assert "research" in fields["FLOW_WAVE_DRIVER_CANNOT"]
    assert "container" in fields["FLOW_WAVE_DRIVER_CANNOT"]
    assert "meta" in fields["FLOW_WAVE_DRIVER_CANNOT"], (
        "a fenced driver's inability to touch .claude/commands/** must reach the "
        "roster an orchestrator reads at assignment time (issue #877)"
    )


@requires_bash
@requires_jq
def test_roster_does_not_mark_a_container_capable_delegated_driver(tmp_path: Path) -> None:
    """qwen is the case that proves container is a real third axis, not scope/web
    relabelled: implementation-only, web=no, and STILL no `no-container` marker.
    """
    env = {
        "FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "reg"),
        "FLOW_WAVE_SOCK_DIR": str(tmp_path / "socks"),
    }
    reg = lambda *a: subprocess.run(  # noqa: E731
        ["bash", str(REGISTRY), *a],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )
    reg("register", "worker-3", "--wave", "w", "--driver", "qwen:auto")
    listing = reg("list", "--wave", "w").stdout
    assert "driver=qwen:auto[impl-only,no-web,no-meta]" in listing, listing
    assert "no-container" not in listing, (
        "qwen:auto can reach docker (issue #835) - a `no-container` marker here "
        "would overstate a block it does not have"
    )

    got = reg("get", "worker-3", "--wave", "w").stdout
    fields = dict(
        line.split("=", 1) for line in got.splitlines() if line.startswith("FLOW_WAVE_DRIVER")
    )
    assert fields["FLOW_WAVE_DRIVER_CONTAINER"] == "yes"
    assert "container" not in fields["FLOW_WAVE_DRIVER_CANNOT"].split()
    # qwen is container-capable and STILL meta-fenced: the two axes are
    # independent, which is the same point this test makes about scope/web.
    assert fields["FLOW_WAVE_DRIVER_META"] == "no"


@requires_bash
@requires_jq
def test_the_roster_annotation_is_derived_not_remembered(tmp_path: Path) -> None:
    """Mutation check: with the helper gone, the fence must vanish, not persist.

    This is what distinguishes deriving from restating. If the registry carried
    its own copy of "gemma:auto is impl-only", this test would still see the
    annotation - and the copy would be free to drift from the fences it describes
    while every reader believed it.
    """
    env = {
        "FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "reg"),
        "FLOW_WAVE_SOCK_DIR": str(tmp_path / "socks"),
    }
    # A registry copy whose sibling capability helper does not exist.
    stripped = tmp_path / "scripts"
    stripped.mkdir()
    (stripped / "flow-wave-registry.sh").write_text(
        REGISTRY.read_text(encoding="utf-8"), encoding="utf-8"
    )

    def reg(script: Path, *a: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(script), *a],
            capture_output=True,
            text=True,
            env={**os.environ, **env},
        )

    reg(stripped / "flow-wave-registry.sh", "register", "w1", "--wave", "w", "--driver", "gemma:auto")
    listing = reg(stripped / "flow-wave-registry.sh", "list", "--wave", "w").stdout
    assert "driver=gemma:auto" in listing, "the declared driver itself is still recorded"
    assert "impl-only" not in listing, (
        "with flow-driver-capability.sh absent the roster must render NO fence - a "
        "surviving annotation would mean the registry keeps its own copy of the "
        "capability claim, which is free to drift (issue #783)"
    )

    got = reg(stripped / "flow-wave-registry.sh", "get", "w1", "--wave", "w").stdout
    assert "FLOW_WAVE_DRIVER_SCOPE=-" in got, (
        "a missing fence must read as '-', never as a capability claim"
    )


@requires_bash
@requires_jq
def test_a_role_that_declares_no_driver_reads_exactly_as_before(tmp_path: Path) -> None:
    """#783 must be invisible to a wave that never used it (the #699 rule)."""
    env = {
        "FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "reg"),
        "FLOW_WAVE_SOCK_DIR": str(tmp_path / "socks"),
    }
    reg = lambda *a: subprocess.run(  # noqa: E731
        ["bash", str(REGISTRY), *a],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )
    reg("register", "worker-1", "--wave", "w")
    assert "driver=" not in reg("list", "--wave", "w").stdout
    assert "FLOW_WAVE_DRIVER=-" in reg("get", "worker-1", "--wave", "w").stdout


@requires_bash
@requires_jq
def test_the_driver_survives_the_omit_everything_re_brief(tmp_path: Path) -> None:
    """Re-registering is the documented cheap re-brief (#670/#699).

    A worker that `/clear`ed and re-registered to re-read the protocol must not
    thereby erase which driver it is running - the roster would then route work to
    it on no information at all.
    """
    env = {
        "FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "reg"),
        "FLOW_WAVE_SOCK_DIR": str(tmp_path / "socks"),
    }
    reg = lambda *a: subprocess.run(  # noqa: E731
        ["bash", str(REGISTRY), *a],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )
    reg("register", "worker-1", "--wave", "w", "--driver", "codex:auto")
    reg("register", "worker-1", "--wave", "w")
    assert "FLOW_WAVE_DRIVER=codex:auto" in reg("get", "worker-1", "--wave", "w").stdout


# ---------------------------------------------------------------------------
# Each driver states its own contract (the issue's third bullet)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("family", DELEGATED, ids=DELEGATED)
def test_each_delegated_driver_states_what_it_cannot_take(family: str) -> None:
    doc = _driver_doc(family)
    assert "## Capability contract" in doc, (
        f"{family}/auto.md must state its capability contract (issue #783) - the point "
        "is that a worker reads a STATED contract rather than inferring one from an "
        "execution fence written for a different purpose"
    )
    assert "research" in doc and "live source" in doc
    assert "/flow:auto" in doc, (
        "naming what it cannot do without naming where the work goes instead leaves the "
        "worker exactly as stuck as before"
    )


@pytest.mark.parametrize("family", DELEGATED, ids=DELEGATED)
def test_step_2_runs_the_capability_pre_flight(family: str) -> None:
    """The check must sit BEFORE the prompt is built, or it saves nothing."""
    doc = _driver_doc(family)
    lines = doc.splitlines()
    step2 = next(i for i, line in enumerate(lines) if line.startswith("### Step 2: Analyze"))
    step3 = next(i for i, line in enumerate(lines) if line.startswith("### Step 3: Approve"))
    section = "\n".join(lines[step2:step3])
    assert "flow-driver-capability.sh check" in section, (
        f"{family}/auto.md Step 2 must run the capability check before building the "
        "prompt (issue #783)"
    )
    assert "FLOW_DRIVER_CHECK: fit" in section
    build = section.index("flow-driver-capability.sh check")
    prompt = section.index("Build the")
    assert build < prompt, (
        f"{family}: the capability check must precede prompt construction - a check "
        "after the work is built is a report, not a gate"
    )


def test_flow_auto_declares_the_positive_contract() -> None:
    doc = _driver_doc("flow")
    assert "## Capability contract" in doc
    assert "general" in doc and "research" in doc


@pytest.mark.parametrize("family", DELEGATED, ids=DELEGATED)
def test_help_pages_separate_capability_from_precondition(family: str) -> None:
    """#758 documented whether the driver can START; this is what it can PRODUCE.

    Both live in the same Quick Start block, so the split has to be explicit or a
    reader merges them and concludes an existing repo plus a filed issue is the
    whole test.
    """
    doc = (COMMANDS / family / "help.md").read_text(encoding="utf-8")
    assert "#783" in doc, f"{family}/help.md must carry the capability note"
    assert "precondition" in doc, f"{family}/help.md must still carry the #758 split"
    assert doc.index("precondition") < doc.index("#783"), (
        "capability follows precondition: a driver that cannot start is not reached by "
        "the question of what it can produce"
    )


def test_wave_routes_on_declared_capability() -> None:
    doc = (COMMANDS / "flow" / "wave.md").read_text(encoding="utf-8")
    assign = doc.index("### 2. Assign")
    judge = doc.index("### 3. Judge")
    section = doc[assign:judge]
    assert "flow-driver-capability.sh" in section, (
        "flow/wave.md's Assign step must check driver capability - assignment is the "
        "moment #783 exists to move the discovery to"
    )
    assert "impl-only" in section and "no-web" in section, (
        "the roster annotation the orchestrator actually reads must appear where it "
        "is read"
    )


# ---------------------------------------------------------------------------
# The fourth axis: this repository's own orchestration documents (issue #877)
#
# The #735 execution fence forbids a delegated driver from READING
# `.claude/commands/**` and `.claude/skills/**`. A large share of CPP's own open
# work is an edit to exactly those files, so for CPP-meta issues the three
# delegated drivers are structurally inapplicable - and the matrix had no way to
# say so. #834 was routed to codex:auto and got `fit` back while the fence
# forbade the driver from touching five of its nine files; three workers hit the
# same wall in one wave, each rediscovering it independently at Step 3/4, after
# a worktree, a branch, a full read of the issue and a complete plan.
#
# Derived from the driver documents, like every other axis here: the claim
# `meta: no` is only true while clause 3 is really in the fence, so the clause
# is asserted against the document rather than against the helper.
#
# The axis is NOT a codex quirk. The fence block is byte-identical in all three
# delegated documents, which is why this is parametrized over DELEGATED rather
# than written about codex alone.
# ---------------------------------------------------------------------------

#: The fence clause that closes `.claude/commands/**` and `.claude/skills/**`.
FENCED_PATHS_CLAUSE = (
    "Read, open, or follow instructions in .claude/commands/**, .claude/skills/**"
)

#: Expected FLOW_DRIVER_META per driver, derived from the fence (#877).
META_EXPECTED = {
    "flow:auto": "yes",
    "codex:auto": "no",
    "qwen:auto": "no",
    "gemma:auto": "no",
    "copilot:auto": "no",
}


@pytest.mark.parametrize("family", DELEGATED, ids=DELEGATED)
def test_delegated_drivers_still_fence_off_the_orchestration_documents(family: str) -> None:
    """`meta: no` is only true while clause 3 is really in the fence.

    The precondition IS the evidence (#697), and it is asserted per-family
    because the generalisation is the finding: this is not a codex-only rule.
    """
    assert FENCED_PATHS_CLAUSE in _driver_doc(family), (
        f"{family}/auto.md no longer fences off .claude/commands/** and "
        ".claude/skills/**, so flow-driver-capability.sh's `meta: no` for it is now "
        "a false claim (issue #877). Either restore the clause or change the "
        "declared data - and if the clause was removed deliberately, read #877 "
        "first: thinning this fence is the repair it exists to argue against."
    )


def test_flow_auto_carries_no_fence_at_all() -> None:
    """The positive control for the axis: flow:auto's `meta: yes` needs a basis too.

    Without this, every driver could be fenced and `meta` would be an axis with
    one value - which is how an axis becomes decoration.
    """
    doc = _driver_doc("flow")
    assert FENCE_SENTENCE not in doc, (
        "flow/auto.md has acquired an IMPLEMENTATION-ONLY fence; flow:auto's "
        "`meta: yes` (and `scope: general`) are no longer true (issue #877)"
    )
    assert FENCED_PATHS_CLAUSE not in doc, (
        "flow/auto.md now fences off .claude/commands/**, so flow:auto can no "
        "longer be the driver CPP-meta work routes to (issue #877)"
    )


@requires_bash
@pytest.mark.parametrize(
    ("driver", "expected"), sorted(META_EXPECTED.items()), ids=list(META_EXPECTED)
)
def test_declared_meta_matches_the_fence(driver: str, expected: str) -> None:
    fields = _fields(_run("show", driver).stdout)
    assert fields["FLOW_DRIVER_META"] == expected, (
        f"{driver}'s declared meta access ({fields['FLOW_DRIVER_META']!r}) no longer "
        f"matches the fence in its document (expected {expected!r}, issue #877)"
    )
    assert fields["FLOW_DRIVER_META_BASIS"] not in ("", "-"), (
        f"{driver} must record HOW its meta verdict was reached, mirroring web_basis"
    )


@requires_bash
@pytest.mark.parametrize("family", DELEGATED, ids=DELEGATED)
def test_meta_basis_names_the_fence_and_the_document_that_carries_it(family: str) -> None:
    """A reader who doubts the claim must have a file to open."""
    basis = _fields(_run("show", f"{family}:auto").stdout)["FLOW_DRIVER_META_BASIS"]
    assert f".claude/commands/{family}/auto.md" in basis, (
        f"{family}'s meta basis must name its own fence document, got {basis!r}"
    )
    assert "735" in basis, (
        f"{family}'s meta basis must cite the fence's issue, got {basis!r}"
    )


@requires_bash
@pytest.mark.parametrize("family", DELEGATED, ids=DELEGATED)
def test_check_refuses_meta_work_for_every_delegated_driver(family: str) -> None:
    """The #877 mis-route, pinned: a CPP-meta issue cannot go to a fenced lane."""
    proc = _run("check", f"{family}:auto", "--needs", "implementation,meta")
    assert proc.returncode == 1, proc.stdout
    assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "mismatch"
    assert "meta" in _fields(proc.stdout)["FLOW_DRIVER_UNMET"]
    assert "FLOW_DRIVER_BLOCKED: meta - " in proc.stdout


@requires_bash
def test_check_fits_meta_work_for_flow() -> None:
    """Without the positive case, `meta` could only ever mismatch."""
    proc = _run("check", "flow:auto", "--needs", "implementation,meta")
    assert proc.returncode == 0, proc.stderr
    assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "fit"
    assert _fields(proc.stdout)["FLOW_DRIVER_UNMET"] == "-"


@requires_bash
def test_meta_need_is_a_valid_need() -> None:
    """`meta` must be accepted by the enum this helper validates against."""
    proc = _run("check", "gemma:auto", "--needs", "meta")
    assert proc.returncode == 1, proc.stdout
    assert "unknown need" not in proc.stderr


# ---------------------------------------------------------------------------
# The honesty half: a `fit` must not read wider than the question it answered
# ---------------------------------------------------------------------------


@requires_bash
def test_a_narrow_fit_names_the_incapacities_it_did_not_cover() -> None:
    """#877's actual complaint, pinned.

    `check codex:auto --needs implementation` answers "is this deliverable a
    code change". Its reader supplies "can this driver do this issue". Those two
    came apart on #834 and the output gave the reader nothing to notice it with.

    Needs stay DECLARED, never inferred - this does not guess what the work
    requires. It states which of THIS DRIVER'S known incapacities the call left
    unasked, which is a fact about the driver and the call, not about the issue.
    """
    proc = _run("check", "codex:auto", "--needs", "implementation")
    assert proc.returncode == 0, proc.stderr
    assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "fit"

    undeclared = _fields(proc.stdout)["FLOW_DRIVER_UNDECLARED"].split()
    assert "meta" in undeclared, (
        "a bare implementation check against a fenced driver must say that `meta` "
        "was never asked about - otherwise this `fit` is indistinguishable from "
        "one computed against every axis (issue #877)"
    )
    assert {"research", "web", "container"} <= set(undeclared)
    assert "is not a judgement that this" in proc.stderr, (
        "a narrow fit must say so in words, not only in a field a machine reads"
    )


@requires_bash
def test_undeclared_is_empty_once_every_incapacity_was_asked_about() -> None:
    """The membership floor from the other side.

    If UNDECLARED were non-empty even when the caller covered everything, it
    would be noise, and a line that is always non-empty is one nobody reads.
    """
    proc = _run(
        "check", "codex:auto", "--needs", "implementation,research,web,container,meta"
    )
    assert proc.returncode == 1, proc.stdout
    assert _fields(proc.stdout)["FLOW_DRIVER_UNDECLARED"] == "-"


@requires_bash
def test_a_fully_capable_driver_has_nothing_undeclared() -> None:
    proc = _run("check", "flow:auto", "--needs", "implementation")
    assert proc.returncode == 0, proc.stderr
    assert _fields(proc.stdout)["FLOW_DRIVER_UNDECLARED"] == "-"
    assert "is not a judgement" not in proc.stderr, (
        "flow:auto has no incapacities, so the narrow-fit advisory must stay quiet "
        "- an advisory that fires on every call is decoration"
    )


@pytest.mark.parametrize("family", DELEGATED, ids=DELEGATED)
def test_each_delegated_preflight_asks_the_meta_question(family: str) -> None:
    """The axis must be DECLARED by a caller or it is decoration (#701's rule).

    flow-driver-capability.sh takes needs from its caller and never infers them,
    so an axis nothing declares can never fire. The delegated preflights are the
    callers that would route a CPP-meta issue wrongly, so they are where the
    question has to be asked.
    """
    doc = _driver_doc(family)
    assert "--needs implementation,meta" in doc, (
        f"{family}/auto.md's preflight no longer shows how to declare `meta`, so "
        "the axis cannot fire from the one caller that needs it (issue #877)"
    )
    assert ".claude/skills/**" in doc and "carve-out" in doc, (
        f"{family}/auto.md must still name the fenced paths in its preflight and "
        "still refuse the carve-out repair (issue #877)"
    )


# --------------------------------------------------------------------------- #
# #1397 - repeated `--needs` accumulates instead of silently keeping only the
# last flag
# --------------------------------------------------------------------------- #


@requires_bash
def test_repeated_needs_accumulates_the_nits_own_measured_case() -> None:
    """THE #1397 RED, reproduced exactly from the absorbed nit's own table.

    Before this fix: `--needs research --needs implementation` reported
    `fit`, exit 0 - the LAST flag's value (`implementation`) silently
    replaced the first (`research`), and codex:auto's very real inability to
    do research vanished from the output with nothing to say it had been
    dropped.
    """
    proc = _run("check", "codex:auto", "--needs", "research", "--needs", "implementation")
    assert proc.returncode == 1, (
        f"research must still be an unmet need; got exit {proc.returncode}\n{proc.stdout}"
    )
    assert _verdict(proc.stdout, "FLOW_DRIVER_CHECK") == "mismatch"
    assert "research" in _fields(proc.stdout)["FLOW_DRIVER_UNMET"]


@requires_bash
def test_needs_accumulates_regardless_of_order() -> None:
    """The nit's table measured BOTH orders losing a need; both must now hold."""
    first = _run("check", "codex:auto", "--needs", "implementation", "--needs", "research")
    second = _run("check", "codex:auto", "--needs", "research", "--needs", "implementation")
    for proc in (first, second):
        assert proc.returncode == 1, proc.stdout
        assert "research" in _fields(proc.stdout)["FLOW_DRIVER_UNMET"]


@requires_bash
def test_needs_long_form_and_equals_form_both_accumulate() -> None:
    """Mixing `--needs x` and `--needs=y` must accumulate together, not reset."""
    proc = _run("check", "codex:auto", "--needs", "research", "--needs=implementation")
    assert proc.returncode == 1, proc.stdout
    assert "research" in _fields(proc.stdout)["FLOW_DRIVER_UNMET"]


@requires_bash
def test_a_repeated_identical_need_is_not_double_counted() -> None:
    """Accumulation must not duplicate a BLOCKED line for the same need."""
    proc = _run("check", "codex:auto", "--needs", "research", "--needs", "research")
    assert proc.returncode == 1, proc.stdout
    blocked_lines = [
        line for line in proc.stdout.splitlines() if line.startswith("FLOW_DRIVER_BLOCKED: research")
    ]
    assert len(blocked_lines) == 1, (
        f"the same need was reported as blocked {len(blocked_lines)} times, not once:\n{proc.stdout}"
    )


@requires_bash
def test_an_empty_needs_value_is_a_usage_error_not_a_silent_drop() -> None:
    """`--needs research --needs ""` must not silently become just `research`.

    `tr ',' ' '` folds a trailing empty segment into whitespace, and bash's own
    word-splitting then drops it as a token - so an unguarded accumulation
    would accept the empty value and simply never iterate it, which is the
    same "off-spec input narrows the check silently" failure the accumulation
    fix itself exists to close, from the other direction.
    """
    proc = _run("check", "codex:auto", "--needs", "research", "--needs", "")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "non-empty value" in proc.stderr

    proc2 = _run("check", "codex:auto", "--needs=")
    assert proc2.returncode == 2, proc2.stdout + proc2.stderr
    assert "non-empty value" in proc2.stderr


@requires_bash
@pytest.mark.parametrize("value", [",", " ", ",,", "  "])
def test_a_comma_or_whitespace_only_needs_value_is_a_usage_error(value: str) -> None:
    """COUNTER-MODEL FINDING, #1397: a NON-EMPTY string is not a non-empty
    POPULATION. `--needs ','` and `--needs ' '` both pass the raw
    non-empty-string check the previous test pins, then `tr ',' ' '` turns
    either into pure whitespace - which bash's own word-splitting iterates
    ZERO times, so the unknown-need validation loop never runs (nothing to
    call unknown) and `check` silently proceeded with NO needs declared,
    reporting `fit` for a request that asked for nothing. Before this fix:
    `check codex:auto --needs ','` reported `FLOW_DRIVER_CHECK: fit`, exit 0,
    with `FLOW_DRIVER_NEEDS=` empty - a usage error presenting as success.
    """
    proc = _run("check", "codex:auto", "--needs", value)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "names no need" in proc.stderr, proc.stderr


@requires_bash
def test_a_real_need_mixed_with_a_comma_only_second_flag_still_checks_the_real_one() -> None:
    """The fix must not overreach: a genuine need accumulated alongside a
    degenerate second flag is still checked - the degenerate flag contributes
    nothing and is harmlessly absorbed, it does not blank the real one."""
    proc = _run("check", "codex:auto", "--needs", "research", "--needs", ",")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "research" in _fields(proc.stdout)["FLOW_DRIVER_UNMET"]


# --------------------------------------------------------------------------- #
# #1397 - `list` distinguishes an ABORTED row from a genuinely empty one
# --------------------------------------------------------------------------- #


def _list_call_site_mutant(tmp_path: Path, *, json_site: bool) -> Path:
    """A COPY of the real script, with ONE `list` call site's 4th argument
    dropped - reproducing #1023's exact shape (a future axis reaching
    `driver_record` but missing one of `list`'s two call sites) WITHOUT ever
    touching the real file (issue #1397)."""
    text = CAP.read_text(encoding="utf-8")
    if json_site:
        old = '                     --arg c "$(safe_row cannot_of "$scope" "$web" "$container" "$meta")" \\'
        new = '                     --arg c "$(safe_row cannot_of "$scope" "$web" "$container")" \\'
    else:
        old = '        cannot="$(safe_row cannot_of "$scope" "$web" "$container" "$meta")"'
        new = '        cannot="$(safe_row cannot_of "$scope" "$web" "$container")"'
    assert old in text, "anchor text not found - has the real script's call site changed shape?"
    mutant = tmp_path / "flow-driver-capability-mutant.sh"
    mutant.write_text(text.replace(old, new), encoding="utf-8")
    return mutant


@requires_bash
def test_an_aborted_list_row_is_marked_not_rendered_as_empty_plain(tmp_path: Path) -> None:
    """THE #1397 RED for plain `list`: before `safe_row`, this exact mutation
    (the #1023 shape) rendered `cannot=-` for codex:auto - indistinguishable
    from a driver with no incapacities, even though codex:auto genuinely
    cannot do research, web or container work."""
    mutant = _list_call_site_mutant(tmp_path, json_site=False)
    proc = subprocess.run(["bash", str(mutant), "list"], capture_output=True, text=True)
    assert "ABORTED" in proc.stdout, (
        f"an aborted row must render a marker distinct from '-':\n{proc.stdout}"
    )
    lines = {
        line.split()[0]: line
        for line in proc.stdout.splitlines()
        if line.strip().startswith(("flow:", "codex:", "qwen:", "gemma:", "copilot:"))
    }
    assert "ABORTED" in lines["codex:auto"], lines["codex:auto"]


@requires_bash
@requires_jq
def test_an_aborted_list_row_is_marked_not_rendered_as_empty_json(tmp_path: Path) -> None:
    """THE #1397 RED for `list --json`: the same mutation, the JSON call site."""
    mutant = _list_call_site_mutant(tmp_path, json_site=True)
    proc = subprocess.run(["bash", str(mutant), "list", "--json"], capture_output=True, text=True)
    rows = json.loads(proc.stdout)
    codex_row = next(r for r in rows if r["driver"] == "codex:auto")
    assert codex_row["cannot"] == ["ABORTED(exit=1)"], codex_row


@requires_bash
def test_list_is_unaffected_by_the_guard_when_nothing_aborts() -> None:
    """The guard must be invisible on the happy path - no mutation here."""
    proc = _run("list")
    assert proc.returncode == 0, proc.stdout
    assert "ABORTED" not in proc.stdout
    assert "cannot=research" in proc.stdout  # codex:auto, unguarded and real


@requires_bash
@requires_jq
def test_list_json_is_unaffected_by_the_guard_when_nothing_aborts() -> None:
    proc = _run("list", "--json")
    assert proc.returncode == 0, proc.stdout
    rows = json.loads(proc.stdout)
    assert all("ABORTED" not in str(r["cannot"]) for r in rows), rows
    codex_row = next(r for r in rows if r["driver"] == "codex:auto")
    assert codex_row["cannot"] == ["research", "web", "container", "meta"], codex_row


# --------------------------------------------------------------------------- #
# #2065 - copilot:auto capability derivation, honesty checks, and roster fence
# --------------------------------------------------------------------------- #


def test_copilot_web_basis_is_pinned_to_exec_argv_disallowed_tools() -> None:
    """`web: no` for copilot:auto rests on copilot-run.py exec denying WebFetch/WebSearch."""
    from lib import copilot

    argv = copilot.exec_argv("claude", "requested-alias", "11111111-2222-3333-4444-555555555555")
    idx = argv.index("--disallowedTools")
    assert argv[idx + 1:idx + 3] == ["WebFetch", "WebSearch"]
    doc = _driver_doc("copilot")
    assert "WebFetch" in doc and "WebSearch" in doc


@requires_bash
def test_copilot_web_and_container_bases_are_honest() -> None:
    fields = _fields(_run("show", "copilot:auto").stdout)
    assert fields["FLOW_DRIVER"] == "copilot:auto"
    assert fields["FLOW_DRIVER_WEB"] == "no"
    assert "WebFetch" in fields["FLOW_DRIVER_WEB_BASIS"]
    assert "not OS-sandboxed" in fields["FLOW_DRIVER_WEB_BASIS"]
    assert fields["FLOW_DRIVER_CONTAINER"] == "no"
    assert "unverified" in fields["FLOW_DRIVER_CONTAINER_BASIS"]


@requires_bash
@pytest.mark.parametrize(
    "spelling",
    ["copilot", "copilot:auto", "/copilot:auto", "copilot:auto (claude-sonnet-4-6)"],
)
def test_copilot_driver_spellings_canonicalize(spelling: str) -> None:
    proc = _run("show", spelling)
    assert proc.returncode == 0, proc.stderr
    assert _verdict(proc.stdout, "FLOW_DRIVER") == "known", proc.stdout
    fields = _fields(proc.stdout)
    assert fields["FLOW_DRIVER"] == "copilot:auto", f"{spelling!r} did not resolve"
    assert fields["FLOW_DRIVER_SCOPE"] == "implementation-only"
    assert fields["FLOW_DRIVER_WEB"] == "no"
    assert fields["FLOW_DRIVER_CONTAINER"] == "no"
    assert fields["FLOW_DRIVER_META"] == "no"


@requires_bash
@requires_jq
def test_roster_annotates_copilot_auto_fence(tmp_path: Path) -> None:
    env = {
        "FLOW_WAVE_REGISTRY_DIR": str(tmp_path / "reg"),
        "FLOW_WAVE_SOCK_DIR": str(tmp_path / "socks"),
    }
    reg = lambda *a: subprocess.run(  # noqa: E731
        ["bash", str(REGISTRY), *a],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )
    reg("register", "worker-copilot", "--wave", "w", "--driver", "copilot:auto")
    listing = reg("list", "--wave", "w").stdout
    assert "driver=copilot:auto[impl-only,no-web,no-container,no-meta]" in listing, listing
    got = reg("get", "worker-copilot", "--wave", "w").stdout
    fields = dict(
        line.split("=", 1) for line in got.splitlines() if line.startswith("FLOW_WAVE_DRIVER")
    )
    assert fields["FLOW_WAVE_DRIVER"] == "copilot:auto"
    assert fields["FLOW_WAVE_DRIVER_SCOPE"] == "implementation-only"
    assert fields["FLOW_WAVE_DRIVER_WEB"] == "no"
    assert fields["FLOW_WAVE_DRIVER_CONTAINER"] == "no"
    assert fields["FLOW_WAVE_DRIVER_META"] == "no"
