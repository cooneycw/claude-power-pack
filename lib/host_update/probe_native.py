"""Measured native AGY steps for the ambient-session lane (#1889 B2b-2b).

Each callback runs only through :func:`probe_authority.invoke`, after a
validated record and a verified ruling comment. Each returns a small dict of
SANITIZED facts (versions, exit codes, hashes, booleans, tool names), never
agy's output text, the prompt answer or anything from HOME beyond what is
named here.

Registered: (ambient-session, version), (ambient-session, help),
(ambient-session, skill-run). ``login`` and the dedicated file-token
``setup`` handle credentials (ADR 0015, #2656) and are NOT registered: an
authorized request for them reports unknown.

argv is the syntax measured on the live-measured agy versions in lib/agy_run.py
(#2068, #2175, #2188; ``--help`` re-read 2026-12-22). ``version`` follows agy-run
(#2220): a well-formed version outside ``AGY_MEASURED_VERSIONS`` is reported with
``measured: false`` and agy-run's stderr warning, not refused, because the measured
set is evidence, not a gate. A non-zero or malformed ``--version`` still fails the
probe, and the other two operations check it first.

``skill-run`` evidence: one headless, read-only turn in an empty scratch
workspace (the deny rules and ``--sandbox`` from lib/agy_run.py; slash and
skill expansion left ON, because that is what is being tested) asks agy to
quote the first body line of the INSTALLED probe skill. A match means agy's
skill loading surfaced that skill's text. It is the weakest useful claim: a
guess could in principle match, and a non-match does not say why.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from lib import agy_run

from .probe_authority import Binding

LANE = "ambient-session"
PROBE_SKILL = "code-quality"
SKILL_ROOT = (".gemini", "config", "skills")
# Subcommands agy 1.5.30 / 1.6.2's --help listed (measured 2026-12-12, re-checked 2026-12-22). Their presence
# is the help step's only content check; the text itself is hashed, not kept.
MEASURED_SUBCOMMANDS = ("login", "logout", "mcp", "plugin", "update")
TURN_TIMEOUT = 300
NOT_VISIBLE = "SKILL-NOT-VISIBLE"


class ProbeFailed(Exception):
    """The native step ran or tried to and the evidence is negative or unexaminable."""


def _env() -> dict[str, str]:
    return agy_run.child_env(dict(os.environ))


# Every failure reason below is FIXED text: nothing agy printed, and no path,
# is copied into a reason, because results may be posted on #1889.


def _agy(env: dict[str, str]) -> str:
    try:
        return agy_run.resolve_agy(None, env)
    except agy_run.Refused:
        raise ProbeFailed("agy not found on PATH") from None


def _pinned(agy: str, env: dict[str, str], cwd: Path) -> str:
    try:
        return agy_run.check_version(agy, env, cwd)
    except agy_run.Refused as exc:
        label = agy_run.measured_versions_label()
        # Closed diagnostics only: which of agy-run's own fixed refusals fired is
        # named, never anything agy printed (#2220 pass 1: an unsuccessful run is
        # not version-format drift).
        if str(exc).startswith("agy --version exited non-zero"):
            raise ProbeFailed(f"agy --version exited non-zero (measured: {label})") from None
        if str(exc).startswith("agy --version output is malformed"):
            raise ProbeFailed(
                f"agy --version did not report a well-formed version (measured: {label})"
            ) from None
        raise ProbeFailed(f"agy --version could not be run (measured: {label})") from None


def version(binding: Binding) -> dict[str, Any]:
    env = _env()
    with tempfile.TemporaryDirectory(prefix="agy-probe-") as scratch:
        found = _pinned(_agy(env), env, Path(scratch))
        return {"version": found, "measured": agy_run.version_is_measured(found)}


def help_text(binding: Binding) -> dict[str, Any]:
    env = _env()
    agy = _agy(env)
    with tempfile.TemporaryDirectory(prefix="agy-probe-") as scratch:
        pinned = _pinned(agy, env, Path(scratch))
        try:
            proc = subprocess.run([agy, "--help"], capture_output=True, text=True, env=env,
                                  timeout=60, check=False, cwd=scratch, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise ProbeFailed("agy --help timed out") from None
    text = proc.stdout + proc.stderr
    missing = [name for name in MEASURED_SUBCOMMANDS if f"\n  {name} " not in "\n" + text]
    if proc.returncode != 0 or missing:
        raise ProbeFailed(f"agy --help exited {proc.returncode}; measured subcommands missing: "
                          + (",".join(missing) or "none"))
    return {"version": pinned, "exit": 0,
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
            "subcommands": list(MEASURED_SUBCOMMANDS)}


def first_body_line(skill_md: str) -> str | None:
    """The first non-blank line after the frontmatter and the title heading."""
    lines = skill_md.splitlines()
    index = 0
    if lines and lines[0].strip() == "---":
        try:
            index = lines.index("---", 1) + 1
        except ValueError:
            return None
    seen_title = False
    for line in lines[index:]:
        text = line.strip()
        if not text:
            continue
        if not seen_title and text.startswith("# "):
            seen_title = True
            continue
        return text if seen_title else None
    return None


def skill_run(binding: Binding) -> dict[str, Any]:
    env = _env()
    home = env.get("HOME")
    if not home:
        raise ProbeFailed("HOME is unset; the ambient lane has no installed skills to probe")
    installed = Path(home).joinpath(*SKILL_ROOT, PROBE_SKILL, "SKILL.md")
    try:
        raw = installed.read_bytes()
    except FileNotFoundError:
        raise ProbeFailed(f"probe skill {PROBE_SKILL} is not installed for agy "
                          "(~/.gemini/config/skills); install AGY topics first") from None
    except OSError:
        raise ProbeFailed("installed probe skill unreadable") from None
    expected = first_body_line(raw.decode(errors="replace"))
    if not expected:
        raise ProbeFailed("installed probe skill has no body line after its title")
    agy = _agy(env)
    prompt = (f"A skill named `{PROBE_SKILL}` is installed for you. Reply with only the exact "
              "first line of body text that follows its title heading, and nothing else. "
              f"If you cannot see that skill, reply exactly: {NOT_VISIBLE}\n\n"
              + agy_run.READ_ONLY_INSTRUCTIONS)
    with tempfile.TemporaryDirectory(prefix="agy-probe-") as scratch:
        scratch_path = Path(scratch)
        os.chmod(scratch_path, 0o700)
        pinned = _pinned(agy, env, scratch_path)
        workspace = scratch_path / "workspace"
        workspace.mkdir()
        settings = scratch_path / "settings.json"
        settings.write_text(json.dumps(agy_run.SETTINGS))
        os.chmod(settings, 0o400)
        argv = [agy, "-p", prompt, "--output-format", "stream-json",
                "--print-timeout", f"{TURN_TIMEOUT}s", "--settings", str(settings), "--sandbox"]
        try:
            proc = subprocess.run(argv, cwd=workspace, env=env, capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, timeout=TURN_TIMEOUT + 60, check=False)
        except subprocess.TimeoutExpired:
            raise ProbeFailed("agy turn did not finish within the time limit") from None
    try:
        stream = agy_run.parse_stream(proc.stdout)
    except (agy_run.Refused, TypeError, KeyError, AttributeError, ValueError):
        # parse_stream assumes field types it does not check (e.g. {"event": []}).
        raise ProbeFailed("agy stream not examinable") from None
    unmeasured = [t for t in stream["tools"]
                  if t["name"] not in agy_run.MEASURED_TOOLS and t["name"] not in agy_run.READ_ONLY_TOOLS]
    if unmeasured:
        raise ProbeFailed(f"agy used {len(unmeasured)} unmeasured tool(s)")
    if agy_run.stream_violations(stream["tools"]):
        raise ProbeFailed("agy completed a non-read tool: "
                          + ",".join(sorted({t["name"] for t in stream["tools"]
                                             if t["state"] == "DONE" and t["name"] not in agy_run.READ_ONLY_TOOLS})))
    response = stream["result"].get("response")
    answer = response.strip() if isinstance(response, str) else ""
    status = stream["result"].get("status")
    facts = {
        "version": pinned,
        "exit": proc.returncode,
        "status": status if status in ("SUCCESS", "FAILURE", "ERROR") else "other",
        "skill": PROBE_SKILL,
        "installed_sha256": hashlib.sha256(raw).hexdigest(),
        "tools": sorted({tool["name"] for tool in stream["tools"]}),
        "matched": answer == expected,
        "reported_not_visible": answer == NOT_VISIBLE,
    }
    if proc.returncode != 0 or status != "SUCCESS" or not facts["matched"]:
        raise ProbeFailed("skill not demonstrated: " + json.dumps(facts, sort_keys=True))
    return facts


CALLBACKS: Mapping[tuple[str, str], Any] = {
    (LANE, "version"): version,
    (LANE, "help"): help_text,
    (LANE, "skill-run"): skill_run,
}
