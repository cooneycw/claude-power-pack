"""Independent installation choices preserve presets without inheriting tiers."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from lib.cicd.enrolment import installed_revision
from tests.test_cpp_install_receipt import run

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("capability_receipt", ROOT / "scripts/cpp-install-receipt.py")
assert SPEC and SPEC.loader
receipt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(receipt)

# Deliberately independent of the resolver's tables: this is the pre-R1 content
# contract, including the optional extras question offered after every preset.
PRESETS = [
    (1, ["commands", "extras"], ["commands", "stash-guard"]),
    (2, ["commands", "scripts", "extras"], ["commands", "stash-guard", "scripts", "permission-profile"]),
    (
        3,
        ["commands", "scripts", "mcp", "extras"],
        ["commands", "stash-guard", "scripts", "permission-profile", "uv", "second-opinion", "playwright", "tavily"],
    ),
    (
        4,
        ["commands", "scripts", "mcp", "cicd", "extras"],
        [
            "commands",
            "stash-guard",
            "scripts",
            "permission-profile",
            "uv",
            "second-opinion",
            "playwright",
            "tavily",
            "host-ci",
        ],
    ),
    (
        5,
        ["commands", "scripts", "mcp", "cicd", "codex", "extras"],
        [
            "commands",
            "stash-guard",
            "scripts",
            "permission-profile",
            "uv",
            "second-opinion",
            "playwright",
            "tavily",
            "host-ci",
            "codex-cli",
            "codex-doctor",
            "codex-auth",
            "codex-skills",
            "memory-harness",
        ],
    ),
    (
        6,
        ["commands", "qwen", "extras"],
        ["commands", "stash-guard", "qwen-cli", "qwen-model", "qwen-skills", "qwen-global-rules"],
    ),
    (7, ["commands", "gemma", "extras"], ["commands", "stash-guard", "gemma-cli", "gemma-model", "gemma-provider"]),
    (8, ["commands", "scripts", "antigravity", "extras"],
     ["commands", "stash-guard", "scripts", "permission-profile", "agy-cli", "agy-skills", "agy-global-rules"]),
    (9, ["commands", "scripts", "copilot", "extras"],
     ["commands", "stash-guard", "scripts", "permission-profile", "copilot-gateway"]),
]
OPTIONAL_CONTENTS = {
    "commands": {"project-commands"},
    "scripts": {
        "shell-prompt",
        "user-flow-allowlist",
        "permission-census",
        "session-reminders",
        "tmux-autostart",
        "happy-cli",
        "spec-kit-cli",
    },
    "mcp": {"browser-pool", "agy-second-opinion", "agy-playwright", "qwen-second-opinion", "qwen-playwright"},
    "cicd": set(),
    "codex": {"codex-second-opinion", "codex-playwright", "codex-tavily"},
    "qwen": {"qwen-endpoint", "qwen-smoke", "qwen-always-on", "qwen-second-opinion", "qwen-playwright"},
    "gemma": {"gemma-endpoint", "gemma-smoke"},
    "antigravity": {"agy-second-opinion", "agy-playwright", "agy-status"},
    "copilot": {"copilot-status"},
    "extras": {
        "sequential-thinking",
        "codex-second-opinion",
        "codex-playwright",
        "codex-tavily",
        "workstation-tuning",
        "memory-store",
        "memory-store-start",
        "memory-store-ping",
    },
}


@pytest.mark.parametrize("preset,capabilities,steps", PRESETS)
def test_presets_preserve_existing_contents(preset, capabilities, steps):
    plan = receipt.capability_plan(preset=preset)
    assert plan["capabilities"] == capabilities
    assert plan["required_steps"] == steps
    assert set(plan["allowed_steps"]) == set(steps).union(*(OPTIONAL_CONTENTS[cap] for cap in capabilities))


def test_codex_and_gemma_resolve_runtime_scripts_without_mcp_or_cicd():
    plan = receipt.capability_plan(["gemma", "codex"])
    assert plan["capabilities"] == ["commands", "scripts", "codex", "gemma"]
    assert plan["sections"] == ["commands", "scripts", "codex", "local-seam", "gemma"]
    assert "host-ci" not in plan["allowed_steps"]
    assert {"scripts", "permission-profile"} <= set(plan["required_steps"])
    assert "second-opinion" not in plan["allowed_steps"]


def test_two_local_models_share_one_seam_and_dependencies_are_idempotent():
    plan = receipt.capability_plan(["qwen", "gemma", "commands", "qwen"])
    assert plan["sections"] == ["commands", "local-seam", "qwen", "gemma"]


@pytest.mark.parametrize("requested", [[], ["tier-5"], ["codex", 7], "codex"])
def test_invalid_selection_fails_closed(requested):
    with pytest.raises(ValueError):
        receipt.capability_plan(requested)


def test_existing_schema_reader_does_not_tolerate_additive_selection():
    # A new schema is required: schema 1 binds capabilities to one integer tier
    # and rejects additional selection keys. Keep this compatibility fact tested.
    original = json.loads((ROOT / "tests/fixtures/cpp-install-receipt/legacy-generic-makefile.json").read_text())
    receipt.validate(original)
    original["selected"]["requested"] = ["codex", "gemma"]
    with pytest.raises(ValueError, match="selection"):
        receipt.validate(original)


def test_custom_receipt_records_selection_without_inheriting_host_ci(tmp_path):
    plan = receipt.capability_plan(["codex", "gemma"])
    outcomes = [{"step": step, "outcome": "already"} for step in plan["required_steps"]]
    result = run(tmp_path, "write", "--capabilities", '["codex","gemma"]', "--profile", "Standard", data=outcomes)
    assert result.returncode == 0, result.stdout + result.stderr
    data = json.loads((tmp_path / ".claude/cpp-install.json").read_text())
    assert data["schema"] == 2
    assert data["selected"] == {
        "preset": None,
        "requested": ["codex", "gemma"],
        "capabilities": ["commands", "scripts", "codex", "gemma"],
        "profile": "Standard",
    }
    assert "host-ci" not in data["offered_steps"]
    assert run(tmp_path, "summary").returncode == 0
    data["selected"]["capabilities"].remove("commands")
    with pytest.raises(ValueError):
        receipt.validate(data)


@pytest.mark.parametrize("schema,expected", [(1, "a" * 40), (2, "a" * 40), (999, ""), (True, "")])
def test_revision_reader_accepts_known_receipt_versions_only(tmp_path, schema, expected):
    path = tmp_path / ".claude/cpp-install.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"schema": schema, "cpp_revision": "a" * 40}))
    assert installed_revision(tmp_path) == expected


@pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash")
@pytest.mark.parametrize(
    "section,code,written",
    [
        ("codex", 0, True),
        ("gemma", 0, True),
        ("cicd", 3, False),
        ("scripts", 0, True),
        ("local-seam", 0, True),
        ("typo", 1, False),
    ],
)
def test_actual_dispatch_does_not_execute_unselected_sections(tmp_path, section, code, written):
    target = tmp_path / "attempted"
    text = (ROOT / ".claude/commands/cpp/init.md").read_text()
    guard = re.search(r"# CPP_CAPABILITY_EXECUTION_GUARD_BEGIN\n(.*?)# CPP_CAPABILITY_EXECUTION_GUARD_END", text, re.S)[
        1
    ]
    guard = guard.replace("# CPP_CAPABILITY_BODY", f"printf attempted > '{target}'")
    result = subprocess.run(  # binary-guard: allow Python executable, bash guarded above
        ["bash", "-c", guard],
        env={**os.environ, "CPP_DIR": str(ROOT), "CPP_CAPABILITIES_JSON": '["codex","gemma"]', "CPP_SECTION": section},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == code, result.stdout + result.stderr
    assert target.exists() is written


def test_every_live_component_names_its_execution_guard():
    text = (ROOT / ".claude/commands/cpp/init.md").read_text()
    components = {
        "Commands": "commands",
        "Scripts": "scripts",
        "MCP": "mcp",
        "CI/CD": "cicd",
        "Codex": "codex",
        "Qwen": "qwen",
        "Gemma": "gemma",
        "Antigravity": "antigravity",
        "Copilot": "copilot",
    }
    for name, cap in components.items():
        section = text.split("### " + name + " Execution", 1)[1].split("```", 1)[0]
        assert f"Execution guard: `CPP_SECTION={cap}`." in section
    assert "Only IDs in the plan's `allowed_steps`" in text


COMPONENT_HEADINGS = {
    "### Commands Execution": "commands",
    "### Scripts Execution": "scripts",
    "### MCP Execution": "mcp",
    "### CI/CD Execution": "cicd",
    "### Codex Execution": "codex",
    "### Local-model host-write seam": "local-seam",
    "### Qwen Execution": "qwen",
    "### Gemma Execution": "gemma",
    "### Antigravity Execution": "antigravity",
    "### Copilot Execution": "copilot",
    "## Step 6: Optional Extras": "extras",
    "## Error Handling": None,
    "## Step 7:": None,
}


def assert_component_block_guards(text):
    selected = None
    examined = []
    for part in re.split(r"(^#{2,3} .*?$|```bash\n.*?```)", text, flags=re.M | re.S):
        if part.startswith("#"):
            for heading, capability in COMPONENT_HEADINGS.items():
                if part.startswith(heading):
                    selected = capability
                    break
        elif part.startswith("```bash\n") and selected:
            block = part.removeprefix("```bash\n").removesuffix("```")
            expected = (
                'python3 "$CPP_DIR/scripts/cpp-install-receipt.py" section \\\n'
                '  --capabilities "${CPP_CAPABILITIES_JSON-}" --section ' + selected + " || exit $?\n"
            )
            assert block.startswith(expected), f"{selected} block missing its first executable selection guard"
            examined.append(selected)
    assert examined, "must examine at least one component block"
    return examined


def test_every_component_bash_block_starts_with_its_own_guard():
    examined = assert_component_block_guards((ROOT / ".claude/commands/cpp/init.md").read_text())
    assert set(examined) == set(COMPONENT_HEADINGS.values()) - {None}


@pytest.mark.parametrize("name", ["missing-host-ci-guard.md", "missing-spec-kit-guard.md"])
def test_structural_scan_rejects_committed_guard_deletion(name):
    bad = (ROOT / "tests/fixtures/cpp-capability-guards" / name).read_text()
    with pytest.raises(AssertionError, match="missing its first executable selection guard"):
        assert_component_block_guards(bad)


def test_selection_errors_do_not_claim_revision_failure(tmp_path):
    result = run(tmp_path, "plan", "--capabilities", '["unknown"]')
    assert result.returncode == 1
    assert "CPP_INSTALL_SELECTION: invalid capability selection or section" in result.stdout
    assert "revision" not in result.stdout


def test_public_help_and_status_describe_selection_instead_of_a_level():
    for document in ("init.md", "help.md"):
        text = (ROOT / ".claude/commands/cpp" / document).read_text()
        rows = re.findall(r"^\| ([1-9]) \| [^|]+ \| ([a-z, ]+) \|$", text, re.M)
        assert len(rows) == 9, "every preset must have one visible capability row"
        assert {int(number): contents.split(", ") for number, contents in rows} == {
            number: capabilities for number, capabilities, _ in PRESETS
        }
    help_text = (ROOT / ".claude/commands/cpp/help.md").read_text()
    assert "Build system, health checks, pipelines, containers" not in help_text
    assert "commands and scripts" in help_text
    status = (ROOT / ".claude/commands/cpp/status.md").read_text()
    assert "Current tier level" not in status and "Current Level: Tier" not in status
    assert "Selected capabilities and preset" in status


@pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash")
def test_custom_codex_gemma_never_enters_actual_host_ci_procedure(tmp_path):
    text = (ROOT / ".claude/commands/cpp/init.md").read_text()
    # Execute the actual old procedure too, to demonstrate the pre-fix red.
    heading = "### CI/CD Execution" if "### CI/CD Execution" in text else "### Tier 4 Execution"
    end = "### Codex Execution" if "### Codex Execution" in text else "### Tier 5 Execution"
    region = text.split(heading, 1)[1].split(end, 1)[0]
    blocks = re.findall(r"```bash\n(.*?)```", region, re.S)
    assert blocks
    bins = tmp_path / "bin"
    bins.mkdir()
    marker = tmp_path / "uv-called"
    uv = bins / "uv"
    uv.write_text('#!/bin/sh\nprintf attempted > "$CPP_TEST_UV_MARKER"\nprintf "HOST_CI_RECORD: written\\n"\n')
    uv.chmod(0o755)
    result = subprocess.run(
        ["bash", "-c", "\n".join(blocks)],
        cwd=tmp_path,
        env={
            **os.environ,
            "CPP_DIR": str(ROOT),
            "CPP_CAPABILITIES_JSON": '["codex","gemma"]',
            "PATH": str(bins) + os.pathsep + os.environ["PATH"],
            "CPP_TEST_UV_MARKER": str(marker),
            "CPP_PROJECTS_ROOT": str(tmp_path),
        },
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert not marker.exists(), "unselected CI/CD must not even invoke uv preflight"
    assert result.returncode == 3, result.stdout + result.stderr


def test_antigravity_resolves_commands_and_scripts_without_mcp_or_cicd():
    """#2111 pass 2 (c): installed /agy:* commands run ~/.claude/scripts/agy-run.py, which the
    scripts step installs, so antigravity needs scripts as copilot does."""
    plan = receipt.capability_plan(["antigravity"])
    assert plan["requested"] == ["antigravity"]
    assert plan["capabilities"] == ["commands", "scripts", "antigravity"]
    assert plan["required_steps"] == ["commands", "stash-guard", "scripts", "permission-profile", "agy-cli",
                                      "agy-skills", "agy-global-rules"]
    assert {"agy-skills", "agy-cli", "agy-global-rules", "agy-second-opinion", "agy-playwright",
            "agy-status"} <= set(plan["allowed_steps"])
    for excluded in ("host-ci", "second-opinion", "codex-skills"):
        assert excluded not in plan["allowed_steps"]


def _scripts_fence() -> str:
    text = (ROOT / ".claude/commands/cpp/init.md").read_text()
    section = text.split("### Scripts Execution", 1)[1]
    return section.split("```bash\n", 1)[1].split("```", 1)[0]


def _run_scripts_fence(tmp_path, fence: str, prepare=None, cpp_dir: Path = ROOT, defer: str | None = None,
                       path_prefix: Path | None = None):
    home = tmp_path / "home"
    home.mkdir()
    if prepare is not None:
        prepare(home)
    env = {k: v for k, v in os.environ.items() if k != "CPP_DEFER_SURFACES"}
    env.update(HOME=str(home), CPP_DIR=str(cpp_dir), CPP_CAPABILITIES_JSON='["antigravity"]')
    if defer is not None:
        env["CPP_DEFER_SURFACES"] = defer
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env.get('PATH', '')}"
    result = subprocess.run(["bash", "-c", fence], cwd=tmp_path, env=env,  # binary-guard: allow skipif guards bash
                            capture_output=True, text=True, timeout=120)
    return result, home / ".claude/scripts"


RUNNERS = ("agy-run.py", "copilot-run.py")


@pytest.mark.skipif(shutil.which("bash") is None, reason="the shipped fence is bash")
def test_the_scripts_step_installs_the_runners_and_exits_zero_on_success(tmp_path):
    """#2111 pass 5 HIGH: run init's own Scripts Execution fence against a private HOME. A
    successful install exits 0 - the wizard records a nonzero exit as FAILED - and both runner
    paths the /agy:* and /copilot:* commands call resolve to this checkout."""
    for runner, doc in (("agy-run.py", "agy/ask.md"), ("copilot-run.py", "copilot/ask.md")):
        assert f"~/.claude/scripts/{runner}" in (ROOT / ".claude/commands" / doc).read_text(), doc
    result, scripts = _run_scripts_fence(tmp_path, _scripts_fence())
    assert result.returncode == 0, result.stdout + result.stderr
    assert "deferred, 0 failed/preserved conflicts" in result.stdout
    for runner in RUNNERS:
        link = scripts / runner
        assert link.is_symlink() and link.resolve() == (ROOT / "scripts" / runner).resolve(), runner


@pytest.mark.skipif(shutil.which("bash") is None, reason="the shipped fence is bash")
def test_the_scripts_step_needs_no_gnu_readlink(tmp_path):
    """#2111 pass 6 HIGH: macOS's native readlink has no -e or -f. With a readlink that refuses
    every option first on PATH, a correct install still exits 0 with both runners verified."""
    shim = tmp_path / "bsd-readlink"
    shim.mkdir()
    (shim / "readlink").write_text(
        '#!/bin/sh\ncase "$1" in -*) echo "readlink: illegal option -- ${1#-}" >&2; exit 1 ;; esac\n'
        'exec /bin/ls -l "$1" >/dev/null\n')
    (shim / "readlink").chmod(0o755)
    probe = subprocess.run(  # binary-guard: allow the fixture's own shim
        [str(shim / "readlink"), "-e", "/"], capture_output=True, text=True, timeout=10)
    assert probe.returncode == 1, "precondition: the shim refuses -e like macOS readlink"
    assert shutil.which("readlink", path=f"{shim}{os.pathsep}{os.environ.get('PATH', '')}") == str(shim / "readlink"), \
        "precondition: the shim is the readlink on PATH"
    result, scripts = _run_scripts_fence(tmp_path, _scripts_fence(), path_prefix=shim)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "does not resolve to this checkout" not in result.stdout
    for runner in RUNNERS:
        assert (scripts / runner).resolve() == (ROOT / "scripts" / runner).resolve(), runner


def _profile_fence() -> str:
    text = (ROOT / ".claude/commands/cpp/init.md").read_text()
    section = text.split("**Permission Profile Configuration**", 1)[1]
    fence = section.split("```bash\n", 1)[1].split("```", 1)[0]
    return fence.replace("{PROFILE_JSON_CONTENT}", '{"permissions": {"allow": ["Read"]}}').replace(
        "{PROFILE_NAME}", "Cautious")


@pytest.mark.skipif(shutil.which("bash") is None, reason="the shipped fence is bash")
@pytest.mark.parametrize("state", ["fresh-project", "unwritable-claude-dir"])
def test_the_permission_profile_step_reports_its_outcome(tmp_path, state):
    """#2111 pass 6 (d): permission-profile is a prerequisite. On a fresh project with no .claude/
    (the optional command symlink declined) it creates the directory and writes the profile; when
    the profile cannot be written the step exits nonzero, so the wizard records FAILED."""
    project = tmp_path / "project"
    project.mkdir()
    if state == "unwritable-claude-dir":
        (project / ".claude").write_text("a file where the directory belongs\n")
    else:
        assert not (project / ".claude").exists(), "precondition: no .claude/ yet"
    env = dict(os.environ, CPP_DIR=str(ROOT), CPP_CAPABILITIES_JSON='["antigravity"]')
    result = subprocess.run(  # binary-guard: allow skipif guards bash
        ["bash", "-c", _profile_fence()], cwd=project, env=env, capture_output=True, text=True, timeout=60)
    profile = project / ".claude/settings.local.json"
    if state == "fresh-project":
        assert result.returncode == 0, result.stdout + result.stderr
        assert json.loads(profile.read_text()) == {"permissions": {"allow": ["Read"]}}
    else:
        assert result.returncode != 0, result.stdout + result.stderr
        assert not profile.exists()


def _stale_link(home: Path, runner: str, target: Path) -> None:
    scripts = home / ".claude/scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / runner).symlink_to(target)


@pytest.mark.skipif(shutil.which("bash") is None, reason="the shipped fence is bash")
@pytest.mark.parametrize("runner", RUNNERS)
@pytest.mark.parametrize("kind", ["stale-checkout", "dangling"])
def test_a_stale_or_dangling_runner_link_fails_the_scripts_step(tmp_path, runner, kind):
    """#2111 pass 5: the seam skips an existing link, so a runner link into an old checkout or to
    nothing must fail the step (exit 1) instead of passing as installed."""
    old = tmp_path / "old-checkout/scripts"
    old.mkdir(parents=True)
    if kind == "stale-checkout":
        # Executable (#2111 pass 6): only the checkout-identity comparison can refuse it.
        (old / runner).write_text("#!/bin/sh\n# an obsolete runner\n")
        (old / runner).chmod(0o755)
    target = old / runner

    def prepare(home):
        _stale_link(home, runner, target)
        link = home / ".claude/scripts" / runner
        assert link.is_symlink(), "precondition: the planted link"
        assert link.exists() is (kind == "stale-checkout")
        if kind == "stale-checkout":
            assert os.access(link, os.X_OK), "precondition: an executable runner from another checkout"

    result, scripts = _run_scripts_fence(tmp_path, _scripts_fence(), prepare)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"~/.claude/scripts/{runner} does not resolve to this checkout" in result.stdout


def _checkout_copy(tmp_path: Path) -> Path:
    """A private copy of the checkout parts the fence runs, so a runner can be removed or made
    non-executable without touching the real tree."""
    copy = tmp_path / "checkout"
    for part in ("scripts", "lib"):
        shutil.copytree(ROOT / part, copy / part, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
    return copy


@pytest.mark.skipif(shutil.which("bash") is None, reason="the shipped fence is bash")
@pytest.mark.parametrize("runner", RUNNERS)
@pytest.mark.parametrize("kind", ["missing-in-checkout", "not-executable"])
def test_a_runner_link_to_a_missing_or_non_executable_checkout_runner_fails(tmp_path, runner, kind):
    """#2111 fresh-eyes M2: `readlink -f` canonicalises a dangling final component, so a link to
    this checkout's own path compared equal even when the runner there was missing; and a
    non-executable runner passed. Both must fail the step."""
    checkout = _checkout_copy(tmp_path)
    target = checkout / "scripts" / runner
    if kind == "missing-in-checkout":
        target.unlink()
    else:
        target.chmod(0o644)

    def prepare(home):
        _stale_link(home, runner, target)
        link = home / ".claude/scripts" / runner
        assert link.is_symlink() and os.readlink(link) == str(target), "precondition: the planted link"
        if kind == "missing-in-checkout":
            assert not link.exists(), "precondition: dangling into the checkout"
        else:
            assert link.exists() and not os.access(link, os.X_OK), "precondition: not executable"

    result, _ = _run_scripts_fence(tmp_path, _scripts_fence(), prepare, cpp_dir=checkout)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"~/.claude/scripts/{runner} does not resolve to this checkout" in result.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="the shipped fence is bash")
def test_a_deferred_scripts_surface_is_reported_deferred_not_failed(tmp_path):
    """#2111 fresh-eyes M3: with ~/.claude/scripts deferred by CPP_DEFER_SURFACES the seam writes
    nothing, so a pre-existing stale runner link is not this step's failure: it reports the
    surface deferred and records no failure."""
    old = tmp_path / "old-checkout/scripts"
    old.mkdir(parents=True)
    (old / "agy-run.py").write_text("# an obsolete runner\n")

    def prepare(home):
        _stale_link(home, "agy-run.py", old / "agy-run.py")
        assert (home / ".claude/scripts/agy-run.py").exists(), "precondition: a stale link"

    result, _ = _run_scripts_fence(tmp_path, _scripts_fence(), prepare, defer="~/.claude/scripts")
    assert "0 linked/skipped" in result.stdout and " 0 failed/preserved conflicts" in result.stdout, result.stdout
    assert result.returncode == 0, result.stdout + result.stderr
    assert "does not resolve to this checkout" not in result.stdout
    assert "record the scripts step as skipped (deferred), not FAILED" in result.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="the shipped fence is bash")
def test_a_real_seam_conflict_still_fails_the_scripts_step(tmp_path):
    """A preserved conflict (a personal file where a helper link belongs) is still a failure."""
    def prepare(home):
        scripts = home / ".claude/scripts"
        scripts.mkdir(parents=True)
        (scripts / "cpp-commands-link.sh").write_text("#!/bin/sh\n# personal\n")
        assert not (scripts / "cpp-commands-link.sh").is_symlink(), "precondition: a personal file"

    result, _ = _run_scripts_fence(tmp_path, _scripts_fence(), prepare)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "0 failed/preserved conflicts" not in result.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="the shipped fence is bash")
@pytest.mark.parametrize("omitted", RUNNERS)
def test_a_scripts_fence_that_omits_a_runner_is_caught(tmp_path, omitted):
    """A fence whose loop skips one runner leaves that path missing, and the step fails."""
    fence = _scripts_fence()
    loop = '  name=$(basename "$script")\n'
    assert fence.count(loop) == 1, "precondition: the fence's link loop"
    mutated = fence.replace(loop, loop + f'  [ "$name" = {omitted} ] && continue\n')
    result, scripts = _run_scripts_fence(tmp_path, mutated)
    assert not (scripts / omitted).exists()
    assert result.returncode == 1, result.stdout + result.stderr


def test_qwen_resolves_commands_dependency_without_scripts_mcp_or_cicd():
    plan = receipt.capability_plan(["qwen"])
    assert plan["requested"] == ["qwen"]
    assert plan["capabilities"] == ["commands", "qwen"]
    assert plan["sections"] == ["commands", "local-seam", "qwen"]
    assert plan["required_steps"] == [
        "commands",
        "stash-guard",
        "qwen-cli",
        "qwen-model",
        "qwen-skills",
        "qwen-global-rules",
    ]
    assert set(plan["allowed_steps"]) == {
        "commands",
        "stash-guard",
        "project-commands",
        "qwen-cli",
        "qwen-model",
        "qwen-skills",
        "qwen-global-rules",
        "qwen-endpoint",
        "qwen-smoke",
        "qwen-always-on",
        "qwen-second-opinion",
        "qwen-playwright",
    }
    for excluded in ("scripts", "host-ci", "second-opinion", "codex-skills", "agy-skills"):
        assert excluded not in plan["allowed_steps"]


def test_public_help_names_every_harness_capability_and_its_prerequisites():
    """#2111 review: Copilot is an independent choice, not only a preset row."""
    help_text = " ".join((ROOT / ".claude/commands/cpp/help.md").read_text().split())
    overview = help_text.split("`/cpp:init` selects", 1)[1].split("independently", 1)[0]
    for label in ("Codex", "Qwen", "Gemma", "Antigravity", "Copilot"):
        assert label in overview, label
    assert "Codex, Antigravity and Copilot need commands and scripts" in help_text
    assert "Qwen and Gemma need commands" in help_text
    for cap in ("codex", "antigravity", "copilot"):
        assert set(receipt.CAPABILITY_DEPENDENCIES[cap]) == {"commands", "scripts"}, cap
    for cap in ("qwen", "gemma"):
        assert receipt.CAPABILITY_DEPENDENCIES[cap] == ("commands",), cap


def test_init_verdict_and_promise_match_the_narrowed_absent_rule():
    """#2111 pass 2 (d): Step 7 defers to the helper's summary and names the absent exception;
    Step 3 promises a supported absence only for agy and Copilot (Codex/Qwen/Gemma are #2116)."""
    text = " ".join((ROOT / ".claude/commands/cpp/init.md").read_text().split())
    assert "The verdict is the helper's persisted summary, printed above; never re-derive it." in text
    assert "a probe-confirmed `absent` agy CLI or Copilot gateway leaves that harness's other required" in text
    assert "An absent agy CLI or Copilot gateway is a supported outcome that never fails init" in text
    assert "an absent CLI or gateway is a supported outcome" not in text
    assert "Codex, Qwen and Gemma absent/declined handling is #2116" in text
    assert "Codex, Antigravity and Copilot install commands and scripts" in text


DISCLOSURE_CLAUSES = {
    "antigravity": (
        "`scripts/cpp-harness-probe.py detect agy` checks `agy` on this run's PATH",
        "absent shows vendor guidance and never runs an installer",
        "skills install only with explicit `CPP_AGY_SKILLS_ONLY=1`",
        "`~/.gemini/config/skills/`",
        "`~/.gemini/config/GEMINI.md`",
        "`~/.gemini/config/mcp_config.json`",
        "reads no native AGY credentials",
    ),
    "copilot": (
        "the variable NAMES `ANTHROPIC_BASE_URL`/`ANTHROPIC_AUTH_TOKEN`",
        "never contacts the gateway: `copilot-status` is recorded skipped (verify with `/copilot:status`)",
        "Absent records `copilot-gateway` absent; CPP never installs a gateway",
        "Values are never read into output, disclosure or the receipt",
    ),
}


def _disclosure_rows(text: str) -> dict[str, str]:
    section = text.split("### Applicable write and credential inventory", 1)[1].split("\n### ", 1)[0]
    return {m.group(1): m.group(0) for m in re.finditer(r"^\| (antigravity|copilot) \|.*$", section, re.M)}


def assert_disclosures(text: str) -> None:
    rows = _disclosure_rows(text)
    for cap, clauses in DISCLOSURE_CLAUSES.items():
        assert cap in rows, f"no pre-confirmation disclosure row for {cap}"
        for clause in clauses:
            assert clause in rows[cap], (cap, clause)


def test_agy_and_copilot_disclosure_rows_state_their_consent_terms():
    """#2111 pass 2 (h): each new inventory row, read before Proceed, states absence behaviour,
    skills-only consent, that /cpp:init never contacts a Copilot gateway, credential handling and its destinations."""
    assert_disclosures((ROOT / ".claude/commands/cpp/init.md").read_text())


@pytest.mark.parametrize("mutation", ["drop-copilot-row", "drop-skills-only", "drop-no-contact",
                                      "drop-credential-clause"])
def test_disclosure_assertions_fail_on_deletions(mutation):
    text = (ROOT / ".claude/commands/cpp/init.md").read_text()
    rows = _disclosure_rows(text)
    cut = {
        "drop-copilot-row": (rows["copilot"] + "\n", ""),
        "drop-skills-only": (", and skills install only with explicit `CPP_AGY_SKILLS_ONLY=1`", ""),
        "drop-no-contact": (" and never contacts the gateway: `copilot-status` is recorded skipped "
                            "(verify with `/copilot:status`)", ""),
        "drop-credential-clause": ("Values are never read into output, disclosure or the receipt.", ""),
    }[mutation]
    assert cut[0] in text, f"precondition: {mutation} target present"
    with pytest.raises(AssertionError):
        assert_disclosures(text.replace(cut[0], cut[1], 1))
