"""Generated main app enrolment jobs and the trusted pinned bootstrap (#1610 B)."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from lib.cicd.checks import derive_required_checks
from lib.cicd.config import CICDConfig
from lib.cicd.pipeline import generate_github_actions, generate_woodpecker
from tests.test_cicd_pipeline import _make_info

SPEC = importlib.util.spec_from_file_location(
    "pinned_enrolment_fixture", Path(__file__).resolve().parents[1] / "controls/pinned-enrolment/fixture.py",
)
assert SPEC and SPEC.loader
fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixture)
exercise = fixture.exercise
PIN = fixture.PIN
requires_bash = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("bash", "timeout", "sed", "head", "grep", "mktemp")),
    reason="requires bootstrap shell tools",
)


@pytest.mark.parametrize("provider", ["github-actions", "woodpecker"])
def test_main_app_template_has_enrolment_job(provider):
    config = CICDConfig()
    config._cpp_revision = PIN
    text = (generate_github_actions if provider == "github-actions" else generate_woodpecker)(_make_info(), config)
    document = yaml.load(text, Loader=yaml.BaseLoader)
    if provider == "github-actions":
        job = document["jobs"].get("counter-model-enrolment")
        assert job is not None, "Actions template has no enrolment job"
        assert job["steps"][0]["with"]["fetch-depth"] == "0"
        assert job["env"]["CPP_PR_BRANCH"] == "${{ github.head_ref }}"
    else:
        assert any(step["name"] == "counter-model-enrolment" for step in document["steps"])
        assert document["clone"][0]["settings"]["depth"] == "0"
    assert PIN in text


def test_pin_comes_from_cpp_init_snapshot_and_ignores_yaml_override(tmp_path):
    config_dir = tmp_path / ".claude"
    config_dir.mkdir()
    (config_dir / "cicd.yml").write_text("pipeline:\n  providers: [github-actions]\n  cpp_revision: main\n")
    (config_dir / "cpp-install.json").write_text(json.dumps({"schema": 1, "cpp_revision": PIN}))
    loaded = CICDConfig.load(str(tmp_path))
    assert loaded._cpp_revision == PIN
    text = generate_github_actions(_make_info(), loaded)
    assert "CPP_SHA=" + PIN in text




@requires_bash
@pytest.mark.parametrize("pin", ["main", "v1.0", "a" * 7, "refs/heads/" + PIN])
def test_moving_or_short_pin_is_refused_before_fetch(tmp_path, pin):
    assert len(pin) != 40
    result, calls = exercise(tmp_path, pin)
    assert result.returncode == 5
    assert "CPP_COUNTER_MODEL_ENROLMENT: unknown" in result.stdout
    assert "fetch" not in calls


@requires_bash
@pytest.mark.parametrize("scenario", ["mismatch", "fetch-failure", "broken-bootstrap"])
def test_fetch_pin_or_bootstrap_failure_is_unknown(tmp_path, scenario):
    result, calls = exercise(tmp_path, scenario=scenario)
    assert "fetch" in calls
    assert result.returncode == 5, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: unknown" in result.stdout
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" not in result.stdout


@requires_bash
@pytest.mark.parametrize("provider", ["github-actions", "woodpecker"])
@pytest.mark.parametrize("fork", [False, True])
def test_only_positive_fork_evidence_warns_instead_of_missing_receipt_failure(tmp_path, provider, fork):
    result, calls = exercise(tmp_path, scenario="missing-receipt", fork=fork, provider=provider)
    assert result.returncode == (0 if fork else 1), result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: " + ("warn" if fork else "fail") in result.stdout
    if fork:
        assert "fetch" not in calls


@requires_bash
def test_same_repo_metadata_api_error_cannot_downgrade_to_fork_warning(tmp_path):
    result, calls = exercise(tmp_path, scenario="metadata-error", provider="woodpecker")
    assert result.returncode == 5, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: unknown" in result.stdout
    assert "CPP_COUNTER_MODEL_ENROLMENT: warn" not in result.stdout
    assert "fetch" not in calls


@requires_bash
def test_full_pin_checks_consumer_cwd_and_branch(tmp_path):
    result, calls = exercise(tmp_path)
    assert "fetch" in calls and PIN in calls
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" in result.stdout


requires_git = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "bash", "timeout", "sed", "head", "grep", "mktemp")),
    reason="requires real git and bootstrap shell tools",
)


@requires_git
@pytest.mark.parametrize("receipt", ["missing", "ran", "skipped"])
def test_real_trusted_checker_checks_consumer_ancestry(tmp_path, receipt):
    from lib.cicd.enrolment import bootstrap_script

    real_git = shutil.which("git")
    assert real_git
    root = Path(__file__).resolve().parents[1]
    cpp = tmp_path / "trusted-cpp"
    project = tmp_path / "consumer"
    environment = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                   "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                   "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}

    def git_at(repo, *args):
        return subprocess.run([real_git, "-C", str(repo), *args], env=environment,
                              check=True, capture_output=True, text=True).stdout.strip()

    for repo in (cpp, project):
        repo.mkdir()
        git_at(repo, "init", "-q", "-b", "main" if repo == cpp else "owned-branch")
    (cpp / "scripts").mkdir()
    for name in ("flow-finish-gate.sh", "counter-model-receipt.py", "gate-lib.sh", "coordination-admission.sh"):
        shutil.copy2(root / "scripts" / name, cpp / "scripts" / name)
    shutil.copytree(root / "lib" / "counter_model", cpp / "lib" / "counter_model")
    git_at(cpp, "add", ".")
    git_at(cpp, "commit", "-qm", "trusted checker")
    pin = git_at(cpp, "rev-parse", "HEAD")
    (project / "owned.txt").write_text("owned fixture\n")
    git_at(project, "add", ".")
    git_at(project, "commit", "-qm", "consumer change")
    head = git_at(project, "rev-parse", "HEAD")
    sentinel = project / "consumer-code-ran"
    if receipt == "skipped":
        (project / "json.py").write_text(
            "from pathlib import Path\nPath('consumer-code-ran').write_text('executed')\n"
            "raise RuntimeError('owned shadow')\n"
        )
        environment["PYTHONPATH"] = str(project)
    if receipt != "missing":
        directory = project / "docs/measurements/counter-model"
        directory.mkdir(parents=True)
        from tests.counter_model_fixtures import modern_receipt

        (directory / "owned.json").write_text(json.dumps(modern_receipt({
            "branch": "owned-branch", "head": head, "status": receipt, "scope": "diff-only",
            "skip_reason": "codex-absent", "passes": 1,
        }, repo=project), indent=2) + "\n")  # identities from the receipt's own repository (#2170)
        git_at(project, "add", ".")
        git_at(project, "commit", "-qm", "receipt for ancestor")
        assert git_at(project, "rev-parse", "HEAD") != head
    else:
        assert not (project / "docs/measurements/counter-model").exists()
    binaries = tmp_path / "bin"
    binaries.mkdir()
    proxy = binaries / "git"
    # Redirect only the fixed public fetch URL to the owned local repository.
    # Every git operation, including fetch, SHA resolution and ancestry, is real.
    import shlex
    proxy.write_text("#!/bin/bash\nargs=()\nfor arg in \"$@\"; do\n"
                     " [[ \"$arg\" == https://github.com/cooneycw/claude-power-pack.git ]] && "
                     f"arg={shlex.quote(str(cpp))}\n"
                     " args+=(\"$arg\")\ndone\n" + f"exec {shlex.quote(real_git)} \"${{args[@]}}\"\n")
    proxy.chmod(0o755)
    result = subprocess.run(["bash", "-c", bootstrap_script(pin, "github-actions")], cwd=project,
                            env={**environment, "PATH": str(binaries) + os.pathsep + environment["PATH"],
                                 "CPP_PR_EVENT": "pull_request", "CPP_PR_BRANCH": "owned-branch",
                                 "CPP_PR_HEAD_REPO": "o/r", "CPP_PR_BASE_REPO": "o/r"},
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == (0 if receipt != "missing" else 1), result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: " + ("ok" if receipt != "missing" else "fail") in result.stdout
    assert not sentinel.exists(), "trusted checker imported consumer code through PYTHONPATH"


@requires_bash
def test_woodpecker_emitted_command_survives_provider_dollar_expansion(tmp_path):
    config = CICDConfig()
    config._cpp_revision = PIN
    document = yaml.load(generate_woodpecker(_make_info(), config), Loader=yaml.BaseLoader)
    step = next(step for step in document["steps"] if step["name"] == "counter-model-enrolment")
    command = step["commands"][-1]
    assert "$${CPP_SHA}" not in command  # The pin is literal; all later variables use runtime values.
    assert '$$CPP_SHA' in command
    # Woodpecker's documented $$ escape produces one literal dollar at runtime.
    runtime = command.replace("$$", "$")
    result = subprocess.run(["bash", "-n"], input=runtime, text=True, capture_output=True, timeout=5)
    assert result.returncode == 0, result.stderr


def test_enrolment_trigger_does_not_run_main_only_targets_on_pr():
    from lib.cicd.checks import derive_required_checks
    config = CICDConfig()
    config.pipeline.branches = {"main": ["deploy"], "pr": []}
    text = generate_github_actions(_make_info(), config)
    document = yaml.load(text, Loader=yaml.BaseLoader)
    assert "pull_request" in document["on"]
    assert document["jobs"]["ci"]["if"] == "github.ref == 'refs/heads/main' && github.event_name == 'push'"
    result = derive_required_checks(["github-actions"], {".github/workflows/ci.yml": text})
    assert result.status == "known" and result.checks == ("counter-model-enrolment", "secret-scan")


def test_required_check_reader_refuses_unexamined_clone_shape():
    from lib.cicd.checks import derive_required_checks
    path = Path(__file__).parent / "fixtures/pinned-enrolment/bad-clone.yml"
    text = path.read_text()
    assert "depth: 1" in text
    result = derive_required_checks(["woodpecker"], {".woodpecker.yml": text})
    assert result.status == "unknown" and "clone" in result.reason
    repaired = derive_required_checks(["woodpecker"], {".woodpecker.yml": text.replace("depth: 1", "depth: 0")})
    assert repaired.status == "known"


@requires_bash
@pytest.mark.parametrize("scenario", ["conflicting-verdict", "shallow-fetch-failure"])
def test_unexamined_or_conflicting_evidence_cannot_be_green(tmp_path, scenario):
    result, calls = exercise(tmp_path, scenario=scenario)
    assert result.returncode == 5, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: unknown" in result.stdout


@requires_bash
@pytest.mark.parametrize("metadata", [
    {"CPP_PR_HEAD_REPO": ""}, {"CPP_PR_BASE_REPO": ""}, {"CPP_PR_BRANCH": ""},
])
def test_missing_fork_metadata_never_warns(tmp_path, metadata):
    result, calls = exercise(tmp_path, fork=True, metadata=metadata)
    assert result.returncode == 5 and "warn" not in result.stdout
    assert "fetch" not in calls


@requires_bash
def test_unsupported_forge_cannot_be_excused_as_fork(tmp_path):
    result, calls = exercise(tmp_path, fork=True, provider="woodpecker", metadata={"CI_FORGE_TYPE": "unsupported"})
    assert result.returncode == 5 and "warn" not in result.stdout
    assert "fetch" not in calls


@pytest.mark.parametrize("revision", ["main", "v1.0", "abc1234", None])
def test_invalid_install_revision_never_becomes_a_fetch_ref(tmp_path, revision):
    directory = tmp_path / ".claude"
    directory.mkdir()
    (directory / "cpp-install.json").write_text(json.dumps({"schema": 1, "cpp_revision": revision}))
    assert CICDConfig.load(str(tmp_path))._cpp_revision == ""


@requires_bash
@pytest.mark.parametrize("pin", [PIN, ""])
def test_woodpecker_tool_bootstrap_failure_is_unknown(tmp_path, pin):
    config = CICDConfig()
    config._cpp_revision = pin
    command = yaml.load(generate_woodpecker(_make_info(), config), Loader=yaml.BaseLoader)["steps"][0]["commands"][0]
    apt = tmp_path / "apt-get"
    apt.write_text("#!/bin/sh\nexit 22\n")
    apt.chmod(0o755)
    assert apt.is_file()
    result = subprocess.run(["bash", "-c", command],
                            env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"]},
                            capture_output=True, text=True, timeout=5)
    assert result.returncode == 5 and "CPP_COUNTER_MODEL_ENROLMENT: unknown" in result.stdout
    assert ("CPP_COUNTER_MODEL_CPP_REVISION: unknown pin=" + (pin or "-") + " main=-") in result.stdout


@requires_bash
def test_metadata_reader_never_imports_consumer_modules(tmp_path):
    sentinel = tmp_path / "consumer-code-ran"
    (tmp_path / "json.py").write_text(
        "from pathlib import Path\nPath('consumer-code-ran').write_text('executed')\n"
        "raise RuntimeError('owned shadow')\n"
    )
    assert not sentinel.exists()
    result, calls = exercise(tmp_path, provider="woodpecker")
    assert not sentinel.exists(), "metadata parsing executed a module from the consumer checkout"
    assert result.returncode == 0, result.stdout + result.stderr


@requires_bash
@pytest.mark.parametrize("scenario,expected", [("missing-receipt", 1), ("broken-bootstrap", 5), ("old-checker", 5)])
def test_actions_errexit_still_reports_checker_verdict(tmp_path, scenario, expected):
    result, calls = exercise(tmp_path, scenario=scenario, shell_flags=("-eo", "pipefail"))
    assert result.returncode == expected, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: " + ("fail" if expected == 1 else "unknown") in result.stdout


@requires_bash
def test_checker_cannot_read_the_bootstrap_input_stream(tmp_path):
    result, calls = exercise(tmp_path, scenario="reads-stdin", stdin="owned input not for the checker\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" in result.stdout


def test_woodpecker_app_checks_do_not_depend_on_enrolment():
    from lib.cicd.config import WoodpeckerConfig
    config = CICDConfig()
    config.pipeline.woodpecker = WoodpeckerConfig(secret_scan=True, image_security=True, runtime_smoke=True)
    document = yaml.load(generate_woodpecker(_make_info(), config), Loader=yaml.BaseLoader)
    steps = document["steps"]
    dag = any("depends_on" in step for step in steps)
    parents = {}
    previous = None
    for step in steps:
        parents[step["name"]] = step.get("depends_on", [] if dag or previous is None else [previous])
        previous = step["name"]

    def ancestors(name):
        return {parent for p in parents[name] for parent in ({p} | ancestors(p))}

    assert parents["counter-model-enrolment"] == []
    for name in parents:
        if name != "counter-model-enrolment":
            assert "counter-model-enrolment" not in ancestors(name), name
    assert "secret-scan" in ancestors("lint")
    assert "lint" in ancestors("test")


def test_docs_state_pr_workflow_and_pin_are_editable():
    text = (Path(__file__).resolve().parents[1] / "docs/agents/generated-ci-enrolment.md").read_text()
    assert "PR's own workflow" in text and "edit the pin" in text


@requires_bash
def test_control_distinguishes_fetch_unknown_from_receipt_failure():
    root = Path(__file__).resolve().parents[1]
    control = root / "controls/pinned-enrolment"
    result = subprocess.run([sys.executable, str(control / "run-case.py"),
                             str(root / "controls/pinned-enrolment-exit-class/anchors/unknown-as-fail.py"),
                             str(control / "cases/bad-fetch-failure")],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "missed contract" in result.stdout, "control accepted FAIL where the case requires UNKNOWN"


requires_woodpecker_git = pytest.mark.skipif(
    any(
        shutil.which(tool) is None
        for tool in ("git", "bash", "timeout", "sed", "head", "grep", "mktemp", "sleep", "python3")
    ),
    reason="requires real git, python3, and Woodpecker enrolment shell tools",
)


def _load_default_ref_runner():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "pinned_enrolment_default_ref_runner",
        root / "controls/pinned-enrolment-default-ref/run-case.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_woodpecker_enrolment(
    tmp_path: Path,
    gate: Path,
    *,
    cpp_era: str = "post-2147",
    default_branch: str = "main",
    receipt_mode: str = "full-default",
    consumer_origin_main: str = "absent",
    break_origin: bool = False,
    shadow_json: bool = False,
    shallow_depth: int | None = None,
    cpp_helper_override: str | None = None,
    checker_sentinel: Path | None = None,
    runtime_override: str | None = None,
    git_fetch_fail_count: int = 0,
    stub_sleep: bool = False,
):
    import shlex

    runner = _load_default_ref_runner()
    env = runner._clean_git_env()
    cpp_remote, pin = runner._build_cpp_repo(tmp_path, env, cpp_era)
    if cpp_helper_override is not None or checker_sentinel is not None:
        src = tmp_path / "cpp-src"
        if cpp_helper_override is not None:
            (src / "scripts" / "counter-model-receipt.py").write_text(cpp_helper_override)
        if checker_sentinel is not None:
            gate_script = src / "scripts" / "flow-finish-gate.sh"
            gate_script.write_text(
                "#!/usr/bin/env bash\n"
                f"echo ran > {shlex.quote(str(checker_sentinel))}\n"
                "echo 'FLOW_FINISH_GATE: ok'\n"
                "exit 0\n"
            )
            gate_script.chmod(0o755)
        runner._git(src, env, "add", ".")
        runner._git(src, env, "commit", "-qm", "override-cpp-helper")
        pin = runner._git(src, env, "rev-parse", "HEAD").stdout.strip()
        runner._git(src, env, "push", "-q", str(cpp_remote), "main")

    work, consumer_origin, head, expected_default_sha = runner._build_consumer(
        tmp_path,
        env,
        default_branch=default_branch,
        receipt_mode=receipt_mode,
        consumer_origin_main=consumer_origin_main,
        break_origin=break_origin,
        shallow_depth=shallow_depth,
    )
    sentinel = work / "consumer-code-ran"
    if shadow_json:
        (work / "json.py").write_text(
            "from pathlib import Path\nPath('consumer-code-ran').write_text('executed')\n"
            "raise RuntimeError('owned shadow')\n"
        )
        assert not sentinel.exists()
        env["PYTHONPATH"] = str(work)

    binaries = tmp_path / "bin"
    binaries.mkdir(exist_ok=True)
    fetch_log = tmp_path / "default-ref-fetch-attempts.log"
    sleep_log = tmp_path / "sleep-calls.log"
    if git_fetch_fail_count > 0 or stub_sleep:
        real_git = shutil.which("git")
        assert real_git
        proxy = binaries / "git"
        proxy.write_text(
            "#!/bin/bash\n"
            "args=()\n"
            "is_default_ref_fetch=0\n"
            'for arg in "$@"; do\n'
            '  [[ "$arg" == https://github.com/cooneycw/claude-power-pack.git ]] && arg='
            + shlex.quote(cpp_remote.as_uri())
            + "\n"
            '  [[ "$arg" == refs/heads/*:refs/remotes/origin/* ]] && is_default_ref_fetch=1\n'
            '  args+=("$arg")\n'
            "done\n"
            'if [[ "$is_default_ref_fetch" == 1 ]]; then\n'
            f'  printf "attempt\\n" >> {shlex.quote(str(fetch_log))}\n'
            "  count=0\n"
            f'  while IFS= read -r _; do count=$((count + 1)); done < {shlex.quote(str(fetch_log))}\n'
            f'  if (( count <= {git_fetch_fail_count} )); then exit 128; fi\n'
            "fi\n"
            "exec "
            + shlex.quote(real_git)
            + " -c "
            + shlex.quote(f"url.{consumer_origin.as_uri()}.insteadOf={runner.CONSUMER_ORIGIN_URL}")
            + ' "${args[@]}"\n'
        )
        proxy.chmod(0o755)
    else:
        runner._write_git_proxy(binaries, cpp_remote, consumer_origin)

    if stub_sleep:
        sleep_stub = binaries / "sleep"
        sleep_stub.write_text(
            f'#!/bin/sh\nprintf "%s\\n" "$*" >> {shlex.quote(str(sleep_log))}\nexit 0\n'
        )
        sleep_stub.chmod(0o755)

    metadata = {
        "base": {"repo": {"full_name": "o/r"}},
        "head": {"repo": {"full_name": "o/r"}, "ref": "owned-branch", "sha": head},
    }
    curl = binaries / "curl"
    curl.write_text("#!/bin/sh\nprintf '%s\\n' " + shlex.quote(json.dumps(metadata)) + "\n")
    curl.chmod(0o755)

    runtime = runtime_override if runtime_override is not None else runner._emitted_woodpecker_runtime(gate, pin)
    run_env = {
        **env,
        "PATH": str(binaries) + os.pathsep + env["PATH"],
        "GH_TOKEN": "",
        "CI_PIPELINE_EVENT": "pull_request",
        "CI_COMMIT_SOURCE_BRANCH": "owned-branch",
        "CI_COMMIT_PULL_REQUEST": "12",
        "CI_REPO": "o/r",
        "CI_FORGE_TYPE": "github",
        "CI_FORGE_URL": "https://github.com",
    }
    for key in list(run_env):
        if key.startswith("CPP_PR_"):
            run_env.pop(key)

    result = subprocess.run(
        ["bash", "-c", runtime],
        cwd=work,
        env=run_env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result, work, head, expected_default_sha, sentinel, runner, env, fetch_log, sleep_log, pin


@requires_woodpecker_git
@pytest.mark.parametrize("default_branch", ["main", "release"])
def test_woodpecker_detached_single_ref_fetches_default_ref_and_fails_on_pre_2161_anchor(
    tmp_path, default_branch
):
    root = Path(__file__).resolve().parents[1]
    anchor = root / "controls/pinned-enrolment-default-ref/anchors/pre-2161-enrolment.py"
    current = root / "lib/cicd/enrolment.py"

    red_dir = tmp_path / "anchor"
    red_dir.mkdir()
    red, red_work, _, _, _, runner, env, _, _, _ = _run_woodpecker_enrolment(
        red_dir, anchor, cpp_era="post-2147", default_branch=default_branch,
    )
    assert red.returncode != 0, red.stdout + red.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" not in red.stdout
    assert (
        runner._git(
            red_work, env, "show-ref", "--verify", "--quiet", f"refs/remotes/origin/{default_branch}", check=False
        ).returncode
        != 0
    )

    green_dir = tmp_path / "fixed"
    green_dir.mkdir()
    green, green_work, head, expected_sha, _, _, _, _, _, _ = _run_woodpecker_enrolment(
        green_dir, current, cpp_era="post-2147", default_branch=default_branch,
    )
    assert green.returncode == 0, green.stdout + green.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" in green.stdout
    assert (
        runner._git(
            green_work, env, "rev-parse", "--verify", f"refs/remotes/origin/{default_branch}"
        ).stdout.strip()
        == expected_sha
    )
    assert runner._git(green_work, env, "rev-parse", "HEAD").stdout.strip() == head


@requires_woodpecker_git
def test_woodpecker_pre_2147_pin_falls_back_when_argparse_emits_subcommand_on_stderr(tmp_path):
    root = Path(__file__).resolve().parents[1]
    runner = _load_default_ref_runner()
    env = runner._clean_git_env()
    probe_dir = tmp_path / "probe"
    probe_dir.mkdir()
    runner._build_cpp_repo(probe_dir, env, "pre-2147")
    probe = subprocess.run(
        [sys.executable, "-I", str(probe_dir / "cpp-src/scripts/counter-model-receipt.py"),
         "prepare-default-ref", "--help"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    # Precondition: pre-#2147 argparse exits 2, prints nothing to stdout, and mentions
    # 'prepare-default-ref' on stderr (must NOT match the stdout-only capability probe).
    assert probe.returncode == 2
    assert probe.stdout == ""
    assert "invalid choice: 'prepare-default-ref'" in probe.stderr

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    result, _, _, _, _, _, _, _, _, _ = _run_woodpecker_enrolment(
        run_dir, root / "lib/cicd/enrolment.py", cpp_era="pre-2147",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" in result.stdout


@requires_woodpecker_git
@pytest.mark.parametrize(
    "helper_source",
    [
        "import sys\nsys.exit(137)\n",
        "import sys\nprint('prepare-default-ref', file=sys.stderr)\nsys.exit(0)\n",
        "import sys\nprint('prepare-default-ref')\nsys.exit(2)\n",
    ],
    ids=["probe-exit-137", "probe-exit-0-stderr-only", "probe-exit-2-stdout-polluted"],
)
def test_woodpecker_capability_probe_operational_failure_refuses_unknown_5(tmp_path, helper_source):
    root = Path(__file__).resolve().parents[1]
    checker_sentinel = tmp_path / "checker-ran"
    result, _, _, _, _, _, _, _, _, _ = _run_woodpecker_enrolment(
        tmp_path,
        root / "lib/cicd/enrolment.py",
        cpp_era="post-2147",
        receipt_mode="stale-base-after-merge",
        consumer_origin_main="stale-m0",
        cpp_helper_override=helper_source,
        checker_sentinel=checker_sentinel,
    )
    assert result.returncode == 5, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: unknown (consumer default branch capability probe failed;" in result.stdout
    assert not checker_sentinel.exists(), "checker must not execute after capability probe failure"


@requires_woodpecker_git
def test_woodpecker_stale_default_ref_delta_rebound_missed_by_anchor_and_refused_by_fix(tmp_path):
    root = Path(__file__).resolve().parents[1]
    anchor = root / "controls/pinned-enrolment-default-ref/anchors/pre-2161-enrolment.py"
    current = root / "lib/cicd/enrolment.py"

    blind_dir = tmp_path / "anchor"
    blind_dir.mkdir()
    blind, _, _, _, _, _, _, _, _, _ = _run_woodpecker_enrolment(
        blind_dir,
        anchor,
        cpp_era="post-2147",
        receipt_mode="stale-base-after-merge",
        consumer_origin_main="stale-m0",
    )
    assert blind.returncode == 0, blind.stdout + blind.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" in blind.stdout

    fixed_dir = tmp_path / "fixed"
    fixed_dir.mkdir()
    fixed, fixed_work, _, expected_m1, _, runner, env, _, _, _ = _run_woodpecker_enrolment(
        fixed_dir,
        current,
        cpp_era="post-2147",
        receipt_mode="stale-base-after-merge",
        consumer_origin_main="stale-m0",
    )
    assert fixed.returncode == 1, fixed.stdout + fixed.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: fail" in fixed.stdout
    assert (
        runner._git(fixed_work, env, "rev-parse", "--verify", "refs/remotes/origin/main").stdout.strip()
        == expected_m1
    )


@requires_woodpecker_git
def test_woodpecker_valid_m1_receipt_after_merge_passes_after_refresh(tmp_path):
    root = Path(__file__).resolve().parents[1]
    result, work, head, expected_m1, _, runner, env, _, _, _ = _run_woodpecker_enrolment(
        tmp_path,
        root / "lib/cicd/enrolment.py",
        cpp_era="post-2147",
        receipt_mode="valid-after-merge",
        consumer_origin_main="stale-m0",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" in result.stdout
    assert runner._git(work, env, "rev-parse", "--verify", "refs/remotes/origin/main").stdout.strip() == expected_m1
    assert runner._git(work, env, "rev-parse", "HEAD").stdout.strip() == head


@requires_woodpecker_git
def test_woodpecker_origin_default_ref_fetch_failure_exits_unknown_5(tmp_path):
    root = Path(__file__).resolve().parents[1]
    result, _, _, _, _, _, _, _, sleep_log, _ = _run_woodpecker_enrolment(
        tmp_path,
        root / "lib/cicd/enrolment.py",
        cpp_era="post-2147",
        break_origin=True,
        stub_sleep=True,
    )
    assert result.returncode == 5, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: unknown (consumer default branch fetch failed;" in result.stdout
    assert len(sleep_log.read_text().splitlines()) == 2


@requires_woodpecker_git
def test_woodpecker_default_ref_retry_succeeds_on_third_attempt_and_bounds_failures(tmp_path):
    root = Path(__file__).resolve().parents[1]
    ok_dir = tmp_path / "succeed-on-third"
    ok_dir.mkdir()
    result, work, head, expected_sha, _, runner, env, fetch_log, sleep_log, _ = _run_woodpecker_enrolment(
        ok_dir,
        root / "lib/cicd/enrolment.py",
        cpp_era="post-2147",
        git_fetch_fail_count=2,
        stub_sleep=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" in result.stdout
    assert len(fetch_log.read_text().splitlines()) == 3
    assert len(sleep_log.read_text().splitlines()) == 2
    assert runner._git(work, env, "rev-parse", "--verify", "refs/remotes/origin/main").stdout.strip() == expected_sha
    assert runner._git(work, env, "rev-parse", "HEAD").stdout.strip() == head

    fail_dir = tmp_path / "fail-all-three"
    fail_dir.mkdir()
    failed, _, _, _, _, _, _, fail_fetch_log, fail_sleep_log, _ = _run_woodpecker_enrolment(
        fail_dir,
        root / "lib/cicd/enrolment.py",
        cpp_era="post-2147",
        git_fetch_fail_count=5,
        stub_sleep=True,
    )
    assert failed.returncode == 5, failed.stdout + failed.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: unknown (consumer default branch fetch failed;" in failed.stdout
    assert len(fail_fetch_log.read_text().splitlines()) == 3
    assert len(fail_sleep_log.read_text().splitlines()) == 2


@requires_woodpecker_git
def test_woodpecker_post_fetch_head_mutation_exits_unknown_5(tmp_path):
    root = Path(__file__).resolve().parents[1]
    checker_sentinel = tmp_path / "checker-ran"
    mutating_helper = (
        "import subprocess, sys\n"
        "if sys.argv[1:3] == ['prepare-default-ref', '--help']:\n"
        "    print('usage: counter-model-receipt.py prepare-default-ref')\n"
        "    sys.exit(0)\n"
        "subprocess.run(['git', 'checkout', '-q', '--detach', 'HEAD~1'], check=True)\n"
        "sys.exit(0)\n"
    )
    result, _, _, _, _, _, _, _, _, _ = _run_woodpecker_enrolment(
        tmp_path,
        root / "lib/cicd/enrolment.py",
        cpp_era="post-2147",
        cpp_helper_override=mutating_helper,
        checker_sentinel=checker_sentinel,
    )
    assert result.returncode == 5, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: unknown (consumer head changed during bootstrap;" in result.stdout
    assert not checker_sentinel.exists(), "checker must not execute after consumer HEAD changed"


@requires_woodpecker_git
def test_woodpecker_missing_sleep_tool_exits_unknown_5(tmp_path):
    # Precondition: sleep is present on the host PATH before constructing a sleep-free PATH.
    assert shutil.which("sleep") is not None
    runner = _load_default_ref_runner()
    root = Path(__file__).resolve().parents[1]
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for tool in ("git", "bash", "timeout", "sed", "head", "grep", "mktemp", "python3"):
        resolved = shutil.which(tool)
        assert resolved is not None, f"missing host tool {tool}"
        (binaries / tool).symlink_to(resolved)
    for stub in ("curl", "rm"):
        stub_path = binaries / stub
        stub_path.write_text("#!/bin/sh\nexit 0\n")
        stub_path.chmod(0o755)

    runtime = runner._emitted_woodpecker_runtime(root / "lib/cicd/enrolment.py", PIN)
    env = {
        **runner._clean_git_env(),
        "PATH": str(binaries),
        "CI_PIPELINE_EVENT": "pull_request",
        "CI_COMMIT_SOURCE_BRANCH": "owned-branch",
        "CI_COMMIT_PULL_REQUEST": "12",
        "CI_REPO": "o/r",
        "CI_FORGE_TYPE": "github",
        "CI_FORGE_URL": "https://github.com",
    }
    for key in list(env):
        if key.startswith("CPP_PR_"):
            env.pop(key)

    result = subprocess.run(
        [str(binaries / "bash"), "-c", runtime],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 5, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: unknown (required tool sleep unavailable;" in result.stdout


@requires_woodpecker_git
def test_woodpecker_fixture_git_env_ignores_inherited_git_index_file(tmp_path, monkeypatch):
    runner = _load_default_ref_runner()
    sentinel_index = tmp_path / "caller.index"
    sentinel_index.write_bytes(b"caller-index-unchanged")
    monkeypatch.setenv("GIT_INDEX_FILE", str(sentinel_index))
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nonexistent-caller.git"))
    env = runner._clean_git_env()
    assert "GIT_INDEX_FILE" not in env
    assert "GIT_DIR" not in env
    runner._build_consumer(
        tmp_path,
        env,
        default_branch="main",
        receipt_mode="full-default",
        consumer_origin_main="absent",
        break_origin=False,
    )
    assert sentinel_index.read_bytes() == b"caller-index-unchanged"


@requires_woodpecker_git
def test_woodpecker_full_rendered_pipeline_and_depth_1_shallow_pr_checkout(tmp_path):
    runner = _load_default_ref_runner()
    env = runner._clean_git_env()
    cpp_remote, pin = runner._build_cpp_repo(tmp_path, env, "post-2147")
    config = CICDConfig()
    config._cpp_revision = pin
    rendered = generate_woodpecker(_make_info(), config)
    checks = derive_required_checks(["woodpecker"], {".woodpecker.yml": rendered})
    assert checks.status == "known"
    assert checks.checks == ("ci/woodpecker/pr/woodpecker",)
    document = yaml.load(rendered, Loader=yaml.BaseLoader)
    step = next(s for s in document["steps"] if s["name"] == "counter-model-enrolment")
    assert len(step["commands"]) == 2
    assert "apt-get install" in step["commands"][0]
    rendered_runtime = step["commands"][1].replace("$$", "$")

    work, consumer_origin, head, expected_sha = runner._build_consumer(
        tmp_path,
        env,
        default_branch="main",
        receipt_mode="full-default",
        consumer_origin_main="absent",
        break_origin=False,
        shallow_depth=1,
    )
    import shlex

    binaries = tmp_path / "bin"
    binaries.mkdir(exist_ok=True)
    runner._write_git_proxy(binaries, cpp_remote, consumer_origin)
    metadata = {
        "base": {"repo": {"full_name": "o/r"}},
        "head": {"repo": {"full_name": "o/r"}, "ref": "owned-branch", "sha": head},
    }
    curl = binaries / "curl"
    curl.write_text("#!/bin/sh\nprintf '%s\\n' " + shlex.quote(json.dumps(metadata)) + "\n")
    curl.chmod(0o755)
    run_env = {
        **env,
        "PATH": str(binaries) + os.pathsep + env["PATH"],
        "GH_TOKEN": "",
        "CI_PIPELINE_EVENT": "pull_request",
        "CI_COMMIT_SOURCE_BRANCH": "owned-branch",
        "CI_COMMIT_PULL_REQUEST": "12",
        "CI_REPO": "o/r",
        "CI_FORGE_TYPE": "github",
        "CI_FORGE_URL": "https://github.com",
    }
    for key in list(run_env):
        if key.startswith("CPP_PR_"):
            run_env.pop(key)
    result = subprocess.run(
        ["bash", "-c", rendered_runtime],
        cwd=work,
        env=run_env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" in result.stdout
    assert runner._git(work, env, "rev-parse", "--is-shallow-repository").stdout.strip() == "false"
    assert runner._git(work, env, "rev-parse", "--verify", "refs/remotes/origin/main").stdout.strip() == expected_sha
    assert runner._git(work, env, "rev-parse", "HEAD").stdout.strip() == head


@requires_woodpecker_git
def test_woodpecker_prepare_default_ref_never_imports_consumer_modules(tmp_path):
    root = Path(__file__).resolve().parents[1]
    result, _, _, _, sentinel, _, _, _, _, _ = _run_woodpecker_enrolment(
        tmp_path,
        root / "lib/cicd/enrolment.py",
        cpp_era="post-2147",
        shadow_json=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CPP_COUNTER_MODEL_ENROLMENT: ok" in result.stdout
    assert not sentinel.exists(), "prepare-default-ref imported consumer json.py shadow"
