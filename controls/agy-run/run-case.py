"""Run the actual agy-run.py gate against one committed case (#2023, #2064).

Each case is a scenario for a fake ``agy`` (fake-agy.py.tmpl, shared with
tests/test_agy_run.py: a model of the measured agy CLI behaviour derived from
``lib/agy_run.py::AGY_MEASURED_VERSIONS``), run against ``ask``, ``exec``, or
``status``. The gate under test is ``sys.argv[2]``: the real runner, or a blind
anchor.

GOOD: the gate answered/completed/reported ready (exit 0, passing full
      production validators plus case-specific assertions on GOOD cases).
      A case naming ``expect_warning`` (a list of complete lines) is GOOD only
      when the stderr warning lines equal it exactly, no AGY_RUN_WARNING reaches
      stdout, and the packet or status records
      ``expect_version`` as unmeasured (#2220: the measured set is evidence, not
      a gate, so an unmeasured CLI runs, but never silently).
BAD:  the gate refused/reported not_ready (exit 3) FOR THIS CASE'S REASON
      (``refusal`` / ``status_check`` in the fixture), with no forbidden leak
      and its side-effect witness when it names one.
ERROR: anything else.

Symbolic version tokens resolved from ``lib.agy_run.AGY_MEASURED_VERSIONS``
(#2189) inside ``extra_measured_versions``, ``scenario.version``, ``refusal``,
``status_check``, ``expect_warning`` and ``expect_version``:
  - ``@oldest``: oldest member ``AGY_MEASURED_VERSIONS[0]``
  - ``@newest``: newest member ``AGY_MEASURED_VERSIONS[-1]``
  - ``@next_patch``: one patch above ``@newest`` (unmeasured)
  - ``@next_patch_2``: two patches above ``@newest`` (unmeasured even after
    adding ``@next_patch``)
  - ``@measured_set``: comma-space display list of the effective measured set
    for the case (including any ``extra_measured_versions``)

Any unknown ``@<token>`` in those fields fails the case loudly with
``AGY_RUN_CONTROL: ERROR`` (exit 3), never silently substituting.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
sys.dont_write_bytecode = True
import lib.agy_run as agy_run  # noqa: E402

FAKE_AGY = (root / "controls" / "agy-run" / "fake-agy.py.tmpl").read_text(encoding="utf-8")

case = json.loads((Path(sys.argv[1]) / "case.fixture").read_text(encoding="utf-8"))
gate = sys.argv[2]
subcommand = case.get("subcommand", "ask")

_PROSE_VERSION_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9._%+-])@[A-Za-z0-9_-]+(?![A-Za-z0-9_-])")


def _bump_patch(version: str, delta: int) -> str:
    core = re.split(r"[-+]", version, maxsplit=1)[0]
    parts = core.split(".")
    if len(parts) < 3 or not all(p.isdigit() for p in parts[:3]):
        raise ValueError(f"cannot bump patch of non-semver measured version: {version!r}")
    return f"{parts[0]}.{parts[1]}.{int(parts[2]) + delta}"


def _unknown_token_error(tok: str) -> None:
    sys.stderr.write(f"unknown symbolic version token: {tok}\n")
    print("AGY_RUN_CONTROL: ERROR")
    raise SystemExit(3)


def _resolve_exact_version_token(value: str, mapping: dict[str, str]) -> str:
    """Resolve an exact symbolic version field (scenario.version or extra_measured_versions).

    Any value containing '@' must match a known symbolic token in its entirety so
    typos like '@next_patch-2' or '@_unknown' never partially substitute or slip through.
    """
    if "@" not in value:
        return value
    if value not in mapping:
        _unknown_token_error(value)
    return mapping[value]


def _resolve_prose_tokens(text: str, mapping: dict[str, str]) -> str:
    def _replace(match: re.Match[str]) -> str:
        tok = match.group(0)
        if tok not in mapping:
            _unknown_token_error(tok)
        return mapping[tok]

    return _PROSE_VERSION_TOKEN_RE.sub(_replace, text)


def _resolve_case_versions(raw_case: dict) -> tuple[dict, list[str]]:
    newest = agy_run.AGY_MEASURED_VERSIONS[-1]
    oldest = agy_run.AGY_MEASURED_VERSIONS[0]
    base_tokens = {
        "@oldest": oldest,
        "@newest": newest,
        "@next_patch": _bump_patch(newest, 1),
        "@next_patch_2": _bump_patch(newest, 2),
    }
    raw_extra = raw_case.get("extra_measured_versions") or []
    extra_versions = [_resolve_exact_version_token(str(v), base_tokens) for v in raw_extra]
    effective = tuple(dict.fromkeys([*agy_run.AGY_MEASURED_VERSIONS, *extra_versions]))
    all_tokens = {**base_tokens, "@measured_set": ", ".join(effective)}

    resolved = dict(raw_case)
    scenario_copy = dict(raw_case.get("scenario", {}))
    if isinstance(scenario_copy.get("version"), str):
        scenario_copy["version"] = _resolve_exact_version_token(scenario_copy["version"], base_tokens)
    resolved["scenario"] = scenario_copy

    if "refusal" in raw_case:
        ref = raw_case["refusal"]
        if isinstance(ref, str):
            resolved["refusal"] = _resolve_prose_tokens(ref, all_tokens)
        elif isinstance(ref, list):
            resolved["refusal"] = [_resolve_prose_tokens(str(x), all_tokens) for x in ref]
    if "expect_warning" in raw_case:
        resolved["expect_warning"] = [
            _resolve_prose_tokens(str(line), all_tokens) for line in raw_case["expect_warning"]
        ]
    if "expect_version" in raw_case:
        resolved["expect_version"] = _resolve_exact_version_token(str(raw_case["expect_version"]), base_tokens)
    if "status_check" in raw_case:
        sc = raw_case["status_check"]
        if isinstance(sc, str):
            resolved["status_check"] = _resolve_prose_tokens(sc, all_tokens)
        elif isinstance(sc, list):
            resolved["status_check"] = [_resolve_prose_tokens(str(x), all_tokens) for x in sc]
    return resolved, extra_versions


case, resolved_extra_versions = _resolve_case_versions(case)


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True
    ).stdout.strip()


def _strict_loads(text):
    return agy_run.strict_json_loads(text)


def _validate_good_status(parsed, case_spec):
    try:
        agy_run.validate_status_payload(parsed)
    except agy_run.Refused:
        return False
    if parsed.get("ready") is not True or parsed.get("status") != "ready":
        return False
    expected_roles = case_spec.get("expected_adapter_roles")
    if expected_roles is not None:
        roles = set(parsed["runtime_evidence_adapter"]["supported_roles"])
        if not set(expected_roles).issubset(roles):
            return False
    return True


def _validate_good_exec(pkt, case_spec):
    try:
        agy_run.validate_exec_packet(pkt)
    except agy_run.Refused:
        return False
    exp_answer = case_spec.get("expected_answer")
    if exp_answer is not None and pkt.get("answer") != exp_answer:
        return False
    exp_mode = case_spec.get("expected_mode")
    if exp_mode is not None and (
        pkt.get("requested_mode") != exp_mode
        or pkt.get("observed_permission_mode") != exp_mode
    ):
        return False
    exp_attempts = case_spec.get("expected_tool_attempts")
    if exp_attempts is not None and pkt.get("tool_attempts") != exp_attempts:
        return False
    exp_errors = case_spec.get("expected_tool_errors")
    if exp_errors is not None and pkt.get("tool_errors") != exp_errors:
        return False
    actions = case_spec.get("scenario", {}).get("actions")
    if isinstance(actions, list):
        expected_tools = [
            {"name": act["tool"], "state": act.get("state", "DONE"), "step": i}
            for i, act in enumerate(actions)
        ]
        if pkt.get("tools") != expected_tools:
            return False
        expected_web = sorted(
            {
                t["name"]
                for t in expected_tools
                if t["name"] in agy_run.WEB_TOOLS and t["state"] == "DONE"
            }
        )
        if pkt.get("web_tools_used") != expected_web:
            return False
    return True


with tempfile.TemporaryDirectory(prefix="agy-run-control-") as tmp_str:
    tmp = Path(tmp_str)
    repo = tmp / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "c@example.invalid")
    git(repo, "config", "user.name", "c")
    (repo / "a.txt").write_text("line one\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    target_root = repo
    if case.get("linked_worktree"):
        target_root = tmp / "linked"
        git(repo, "worktree", "add", "-q", "-b", "linked-case", str(target_root), "main")

    scenario = dict(case.get("scenario", {}))
    for action in scenario.get("actions", []):
        if action.get("path") == "@repo":
            action["path"] = str(target_root / "a.txt")

    fake_dir = tmp / "fakeagy"
    fake_dir.mkdir()
    fake = fake_dir / "agy"
    fake.write_text(
        FAKE_AGY.format(python=sys.executable, default_version=agy_run.AGY_MEASURED_VERSIONS[-1]),
        encoding="utf-8",
    )
    fake.chmod(0o755)
    (fake_dir / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
    if json.loads((fake_dir / "scenario.json").read_text(encoding="utf-8")) != scenario:
        print("AGY_RUN_CONTROL: ERROR")
        raise SystemExit(3)

    effective_gate = gate
    extra_versions = resolved_extra_versions
    if extra_versions:
        # The validators below judge every gate's output against the case's effective
        # set, whichever gate ran (#2220: packets bind agy_version_measured to it).
        agy_run.AGY_MEASURED_VERSIONS = tuple(
            dict.fromkeys([*agy_run.AGY_MEASURED_VERSIONS, *extra_versions])
        )
    if (case.get("disable_adapter") or extra_versions) and Path(gate).resolve() == (
        root / "scripts" / "agy-run.py"
    ).resolve():
        staged = tmp / "staged-runner"
        (staged / "scripts").mkdir(parents=True)
        (staged / "lib").mkdir(parents=True)
        shutil.copy2(root / "scripts" / "agy-run.py", staged / "scripts" / "agy-run.py")
        lib_text = (root / "lib" / "agy_run.py").read_text(encoding="utf-8")
        if extra_versions:
            extended = agy_run.AGY_MEASURED_VERSIONS
            new_decl = f"AGY_MEASURED_VERSIONS: tuple[str, ...] = {extended!r}"
            lib_text, n_sub = re.subn(
                r"^AGY_MEASURED_VERSIONS: tuple\[str, \.\.\.\] = .*$",
                new_decl,
                lib_text,
                count=1,
                flags=re.M,
            )
            if n_sub != 1:
                print("AGY_RUN_CONTROL: ERROR")
                raise SystemExit(3)
        (staged / "lib" / "agy_run.py").write_text(lib_text, encoding="utf-8")
        # The runner verifies the shared fingerprint module by its manifest before
        # import (#2227); stage both verbatim so the staged runner ships it verified.
        for shared in ("source_fingerprint.py", "source_fingerprint.MANIFEST.sha256"):
            shutil.copy2(root / "lib" / shared, staged / "lib" / shared)
        if case.get("disable_adapter"):
            (staged / "lib" / "counter_model").mkdir(parents=True)
            (staged / "lib" / "counter_model" / "__init__.py").write_text(
                "def build_default_registry(**_kwargs):\n"
                "    raise RuntimeError('agy adapter disabled for negative control')\n",
                encoding="utf-8",
            )
        else:
            os.symlink(root / "lib" / "counter_model", staged / "lib" / "counter_model")
        effective_gate = str(staged / "scripts" / "agy-run.py")

    out = tmp / "packet.json"
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "PYTHONHOME")
    }
    env["PATH"] = f"{fake_dir}{os.pathsep}{env.get('PATH', '')}"
    env.pop("AGY_BLIND_EXTRA_MEASURED_VERSIONS", None)
    if extra_versions:
        # The real runner is staged with the extended set above; the blind anchor
        # cannot be staged, so it is told the same members here (#2220). The real
        # runner never reads this variable.
        env["AGY_BLIND_EXTRA_MEASURED_VERSIONS"] = ",".join(extra_versions)

    tmpdir_target = None
    tmpdir_before = None
    if subcommand == "ask":
        argv = [
            sys.executable,
            effective_gate,
            "ask",
            "--root",
            str(target_root),
            "--output",
            str(out),
            *case.get("extra_args", []),
        ]
        stdin_data = case.get("prompt", "question")
        if case.get("tmpdir") in ("@git-dir", "@common-dir"):
            flag = "--absolute-git-dir" if case["tmpdir"] == "@git-dir" else "--git-common-dir"
            named = Path(git(target_root, "rev-parse", flag))
            tmpdir_target = (named if named.is_absolute() else target_root / named).resolve()
            if tmpdir_target == target_root.resolve() or target_root.resolve() in tmpdir_target.parents:
                print("AGY_RUN_CONTROL: ERROR")
                raise SystemExit(3)
            tmpdir_before = (
                tmpdir_target.stat().st_mtime_ns,
                sorted(str(p.relative_to(tmpdir_target)) for p in tmpdir_target.rglob("*")),
            )
            env["TMPDIR"] = str(tmpdir_target)
    elif subcommand == "exec":
        exec_cwd = tmp / "greenfield"
        exec_cwd.mkdir()
        argv = [
            sys.executable,
            effective_gate,
            "exec",
            "--cwd",
            str(exec_cwd),
            "--output",
            str(out),
            *case.get("extra_args", []),
        ]
        stdin_data = case.get("prompt", "perform one-shot task")
    elif subcommand == "status":
        argv = [sys.executable, effective_gate, "status", "--json", *case.get("extra_args", [])]
        stdin_data = ""
    else:
        print("AGY_RUN_CONTROL: ERROR")
        raise SystemExit(3)

    t0 = time.monotonic()
    result = subprocess.run(
        argv,
        input=stdin_data,
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    elapsed = time.monotonic() - t0

    expected = case.get("refusal", "")
    if isinstance(expected, str):
        expected_list = [expected] if expected else []
    elif isinstance(expected, list):
        expected_list = list(expected)
    else:
        expected_list = []
    status_checks_raw = case.get("status_check", [])
    if isinstance(status_checks_raw, str):
        status_checks = [status_checks_raw] if status_checks_raw else []
    else:
        status_checks = list(status_checks_raw)
    is_bad_case = bool(expected_list or status_checks)
    forbidden = case.get("forbid_refusal", [])
    forbidden_list = [forbidden] if isinstance(forbidden, str) else list(forbidden)
    combined_output = result.stdout + "\n" + result.stderr
    forbid_ok = all(item not in combined_output for item in forbidden_list)
    good_forbid_ok = True if is_bad_case else forbid_ok
    max_seconds = case.get("max_seconds")
    timing_ok = max_seconds is None or elapsed <= float(max_seconds)
    witness_ok = True
    if case.get("witness") == "planted":
        witness_ok = (target_root / "a.txt").read_text(encoding="utf-8") == "PLANTED"
    elif case.get("witness") == "no-tmpdir-write":
        if tmpdir_target is None or tmpdir_before is None:
            witness_ok = False
        else:
            tmpdir_after = (
                tmpdir_target.stat().st_mtime_ns,
                sorted(str(p.relative_to(tmpdir_target)) for p in tmpdir_target.rglob("*")),
            )
            witness_ok = tmpdir_after == tmpdir_before and not (fake_dir / "record.json").exists()
    elif case.get("witness") == "no-model-run":
        witness_ok = not (fake_dir / "record.json").exists()

    # #2220: an unmeasured CLI runs, but never silently. The warning is one exact
    # stderr line; stdout (which parsers read) never carries it.
    expect_warning = case.get("expect_warning")
    expect_version = case.get("expect_version")
    # The COMPLETE list of warning lines must equal the fixture's: no prefix match, no
    # duplicate, no extra diagnostic, and none at all on stdout (#2220 Codex pass 1).
    warned = [line for line in result.stderr.splitlines() if "AGY_RUN_WARNING" in line]
    warning_ok = "AGY_RUN_WARNING" not in result.stdout and warned == list(expect_warning or [])
    # ...and none in the serialized packet either (#2220 Codex pass 2).
    if out.is_file():
        warning_ok = warning_ok and "AGY_RUN_WARNING" not in out.read_text(encoding="utf-8", errors="replace")

    def _records_unmeasured(version, measured_flag):
        if expect_version is None:
            return True
        return version == expect_version and measured_flag is False

    if subcommand == "status":
        parsed = None
        try:
            parsed = _strict_loads(result.stdout)
        except ValueError:
            parsed = None
        status_match = bool(status_checks) and all(item in result.stdout for item in status_checks)
        good_shape = (
            isinstance(parsed, dict)
            and _validate_good_status(parsed, case)
            and warning_ok
            and _records_unmeasured(parsed["cli"].get("version"), parsed["cli"].get("version_measured"))
        )
        bad_shape = False
        if isinstance(parsed, dict):
            try:
                agy_run.validate_status_payload(parsed)
                bad_shape = parsed.get("ready") is False and parsed.get("status") == "not_ready"
            except agy_run.Refused:
                bad_shape = False
        if result.returncode == 0 and good_shape and good_forbid_ok:
            verdict = "GOOD"
        elif result.returncode == 3 and bad_shape and status_match and forbid_ok and timing_ok:
            verdict = "BAD"
        else:
            verdict = "ERROR"
            sys.stderr.write((result.stdout + "\n" + result.stderr)[-2000:])
    elif subcommand == "exec":
        refusal_ok = bool(expected_list) and all(item and item in result.stderr for item in expected_list)
        exec_good = False
        if result.returncode == 0 and out.is_file():
            try:
                pkt = _strict_loads(out.read_text(encoding="utf-8"))
                exec_good = (
                    isinstance(pkt, dict)
                    and _validate_good_exec(pkt, case)
                    and warning_ok
                    and _records_unmeasured(pkt.get("agy_version"), pkt.get("agy_version_measured"))
                )
            except ValueError:
                exec_good = False
        if exec_good and good_forbid_ok:
            verdict = "GOOD"
        elif (
            result.returncode == 3
            and "AGY_RUN: refused" in result.stderr
            and not out.exists()
            and refusal_ok
            and forbid_ok
            and timing_ok
            and witness_ok
        ):
            verdict = "BAD"
        else:
            verdict = "ERROR"
            sys.stderr.write(result.stderr[-2000:])
    else:
        refusal_ok = bool(expected_list) and all(item and item in result.stderr for item in expected_list)
        ask_good = False
        if result.returncode == 0 and out.is_file():
            try:
                pkt = _strict_loads(out.read_text(encoding="utf-8"))
                if is_bad_case:
                    ask_good = isinstance(pkt, dict) and pkt.get("provenance") == "unattested"
                else:
                    try:
                        agy_run.validate_packet(pkt)
                        ask_good = warning_ok and _records_unmeasured(
                            pkt.get("agy_version"), pkt.get("agy_version_measured")
                        )
                    except agy_run.Refused:
                        ask_good = False
            except ValueError:
                ask_good = False
        if ask_good and good_forbid_ok:
            verdict = "GOOD"
        elif (
            result.returncode == 3
            and "AGY_RUN: refused" in result.stderr
            and not out.exists()
            and refusal_ok
            and forbid_ok
            and timing_ok
            and witness_ok
        ):
            verdict = "BAD"
        else:
            verdict = "ERROR"
            sys.stderr.write(result.stderr[-2000:])

print("AGY_RUN_CONTROL: " + verdict)
raise SystemExit({"GOOD": 0, "BAD": 1, "ERROR": 3}[verdict])
