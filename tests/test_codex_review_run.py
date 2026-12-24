"""`scripts/codex-review-run.sh` runs the cross-model review end to end (issue #1847).

`/codex:code_review` used to print its procedure as six fenced bash blocks that
each session copied out and concatenated by hand, and nothing checked the
assembly. The blocks now live in one helper, one function per stage. These tests
drive the helper as a caller does - one bare call, then its verdict line and its
transcript - and pin the two deviations the owner approved on #1847:

1. the reviewer prompt is built inside the helper, so a context carrying `&` or
   `${...}` reaches the reviewer literally (no template substitution step);
2. the `codex exec --json` event stream goes to the retained stream file only,
   so the marker lines are not buried in event output.

The stage tests (`tests/test_code_review_*.py`) run each stage's body through
`review_stage()` below, exactly as they used to run each document block.

TWO-SIDED where it matters:
RED   codex exec fails            -> `CODEX_REVIEW: unavailable`, exit 3, never `ran`
GREEN codex exec succeeds         -> `CODEX_REVIEW: ran`, exit 0, transcript parses
RED   a transcript with no marker -> /flow:auto's reader gets nothing, never a default
"""

from __future__ import annotations

import json
import os
import pty
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest

from tests.isolated_env import ISOLATED_PATH, stage_python3

REPO = Path(__file__).resolve().parent.parent
HELPER = REPO / "scripts" / "codex-review-run.sh"
CHILD_ENV_HELPER = HELPER.with_name("codex-child-env.sh")
RECEIPT = REPO / "scripts" / "counter-model-receipt.py"
FLOW_AUTO = REPO / ".claude" / "commands" / "flow" / "auto.md"

EXTERNAL_CODEX_CONFIGS = {
    "notify": 'notify = ["/bin/true", "fixture-value"]',
    "model_provider": 'model_provider = "fixture-value"',
    "model_providers": '[model_providers.fixture]\nbase_url = "http://127.0.0.1:9/fixture-value"\n'
                       'requires_openai_auth = true',
    "requires_openai_auth": "[fixture]\nrequires_openai_auth = true",
    "hooks": '[hooks]\nfixture = "fixture-value"',
    "otel": '[otel]\nexporter = "fixture-value"',
    "profile": 'profile = "fixture-value"',
    "profiles": '[profiles.fixture]\nmodel = "fixture-value"',
    **{key: f'{key} = "http://127.0.0.1:9/fixture-value"' for key in (
        "base_url", "openai_base_url", "chatgpt_base_url", "experimental_realtime_webrtc_call_base_url",
        "experimental_realtime_ws_base_url",
    )},
}

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="requires git")
requires_python3 = pytest.mark.skipif(shutil.which("python3") is None, reason="requires python3")

STAGES = ("review_preflight", "review_collect_diff", "review_ci_shape", "review_run", "review_model", "review_relay")

UNSAFE_CODEX_CONFIGS = {
    "network": ("[sandbox_workspace_write]\nnetwork_access = true", "sandbox_workspace_write.network_access"),
    "mcp": ('[mcp_servers.fixture]\ncommand = "/bin/false"', "mcp_servers"),
    "environment": ('[shell_environment_policy.set]\nFOO_TOKEN = "synthetic"', "shell_environment_policy"),
    "profile-network": (
        "[profiles.fixture.sandbox_workspace_write]\nnetwork_access = true",
        "sandbox_workspace_write.network_access",
    ),
    "profile-mcp": ('[profiles.fixture.mcp_servers.fixture]\ncommand = "/bin/false"', "mcp_servers"),
    "profile-environment": (
        '[profiles.fixture.shell_environment_policy.set]\nFOO_TOKEN = "synthetic"',
        "shell_environment_policy",
    ),
    "invalid-toml": ("[broken", "could not read or parse"),
}

MANAGED_CODEX_CONFIG = """approval_policy = "on-request"
check_for_update_on_startup = false
log_dir = "/unused"
notify = ["/bin/false"]
sandbox_mode = "danger-full-access"
web_search = "live"
[mcp_servers.kyle-substrate]
command = "/bin/false"
[projects."/unused"]
trust_level = "trusted"
[tui]
notifications = false
"""

PLANTED_CODEX_CONFIG = """model = "gpt-5.2"
model_reasoning_effort = "medium"
profile = "fixture"
notify = ["/bin/false"]
web_search = "live"
[mcp_servers.github-fixture]
command = "/bin/false"
[mcp_servers.github-fixture.env]
FIXTURE_TOKEN = "synthetic-mcp-value"
[shell_environment_policy.set]
FIXTURE_KEY = "synthetic-shell-value"
[sandbox_workspace_write]
network_access = true
[profiles.fixture]
model = "fixture-profile-model"
[ignored_env]
FIXTURE_OTHER_KEY = "synthetic-env-value"
"""

REFRESH_CANARY = "synthetic-parent-refresh-never-forward"
AUTH_FIXTURE = json.dumps({
    "auth_mode": "chatgpt",
    "tokens": {"access_token": "synthetic-access", "refresh_token": REFRESH_CANARY},
}).encode()

CODEX_HOME_OBSERVER = """\
import json
import os
import stat
import tomllib
from pathlib import Path

home = Path(os.environ["CODEX_HOME"])
auth = home / "auth.json"
data = json.loads(auth.read_bytes())
tokens = data.get("tokens", {})
config = tomllib.loads((home / "config.toml").read_text())
(home / "sessions" / "fixture-child-rollout").write_text("synthetic-rollout")
observed = {
    "path": str(home),
    "mode": stat.S_IMODE(home.stat().st_mode),
    "auth_mode": stat.S_IMODE(auth.stat().st_mode),
    "auth_symlink": auth.is_symlink(),
    "sessions_symlink": (home / "sessions").is_symlink(),
    "access_forwarded": tokens.get("access_token") == "synthetic-access",
    "has_refresh_secret": bool(tokens.get("refresh_token")),
    "allowed_config": {key: config[key] for key in config.keys() & {"model", "model_reasoning_effort"}},
    "config_keys": sorted(config),
}
target = Path.cwd().parent / "child-home-observed.json"
temporary = target.with_suffix(".tmp")
temporary.write_text(json.dumps(observed))
temporary.replace(target)
"""


def assert_private_codex_home(work: Path, source: Path, expected_config: dict[str, str]) -> None:
    observed = json.loads((work.parent / "child-home-observed.json").read_text(encoding="utf-8"))
    home = Path(observed.pop("path"))
    assert not home.exists()
    assert observed == {
        "mode": 0o700, "auth_mode": 0o400, "auth_symlink": False, "sessions_symlink": True,
        "access_forwarded": True, "has_refresh_secret": False,
        "allowed_config": expected_config, "config_keys": sorted(expected_config),
    }
    assert (source / "sessions/fixture-child-rollout").read_text(encoding="utf-8") == "synthetic-rollout"
    assert (source / "auth.json").read_bytes() == AUTH_FIXTURE


def assert_filtered_codex_diagnostic(stderr: str, planted_config: bool) -> None:
    prefix = "Codex private config omitted source keys: "
    omitted, = [line.removeprefix(prefix) for line in stderr.splitlines() if line.startswith(prefix)]
    keys = set(omitted.split(", "))
    assert {"mcp_servers", "notify"} <= keys
    if planted_config:
        assert {"profile", "profiles", "*_env", "shell_environment_policy"} <= keys
    assert "fixture" not in omitted and "synthetic" not in omitted


_CHILD_READY_TIMEOUT_SECONDS = 60.0
_CHILD_EXIT_TIMEOUT_SECONDS = 30.0
_STUB_BLOCK_SLEEP_SECONDS = 180


def _wait_for_child_ready(
    proc: subprocess.Popen[str],
    ready: Path,
    *,
    timeout: float = _CHILD_READY_TIMEOUT_SECONDS,
    poll_interval: float = 0.02,
) -> None:
    """Wait for a fixture child's readiness marker without masking crashes or hangs (#2228)."""
    deadline = time.monotonic() + timeout
    while not ready.exists():
        if proc.poll() is not None:
            try:
                out, err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                out, err = "", ""
            tail = (err or out).strip()[-400:]
            raise AssertionError(
                f"child exited (rc={proc.returncode}) before becoming ready ({ready.name}); output tail: {tail!r}"
            )
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"child never became ready within {timeout:g}s ({ready.name}) while still running"
            )
        time.sleep(poll_interval)


def interrupt_after_child_start(
    proc: subprocess.Popen[str], ready: Path, interruption: signal.Signals,
) -> tuple[str, str]:
    try:
        _wait_for_child_ready(proc, ready)
        proc.send_signal(interruption)
        return proc.communicate(timeout=_CHILD_EXIT_TIMEOUT_SECONDS)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate(timeout=_CHILD_EXIT_TIMEOUT_SECONDS)


def review_stage(name: str) -> str:
    """The body of one stage function in the helper, as text a test can run or mutate.

    Each stage is written at column 0 between `<name>() {` and a closing `}` alone
    on a line - the former document block, unchanged.
    """
    text = HELPER.read_text(encoding="utf-8")
    match = re.search(rf"^{re.escape(name)}\(\) \{{\n(.*?)^\}}\n", text, re.S | re.M)
    assert match, f"{HELPER.name} defines no stage {name!r}"
    # Extracted-stage tests bypass main's installed-helper context. Supply the
    # real paired parser and running test interpreter; no copied vocabulary.
    prefix = f'CM_RECEIPT="${{CM_RECEIPT:-{RECEIPT}}}"\n' if name == "review_run" else ""
    if name in {"review_preflight", "review_run"}:
        login = re.search(r"^review_check_login\(\) \{\n.*?^\}\n", text, re.S | re.M)
        assert login, f"{HELPER.name} defines no stage 'review_check_login'"
        prefix += login.group(0)
    if name == "review_run":
        eff_match = re.search(r"^review_effective_scope\(\) \{\n.*?^\}\n", text, re.S | re.M)
        assert eff_match, f"{HELPER.name} defines no stage 'review_effective_scope'"
        prefix += eff_match.group(0)
        prefix += f'CM_PYTHON="${{CM_PYTHON:-{sys.executable}}}"\n'
        prefix += f"CODEX_REVIEW_RUNNER_PATH={shlex.quote(str(HELPER.resolve()))}\n"
        # These are isolated preflight/network stage tests. The actual tree
        # boundary is exercised through full-main planted-mutation tests.
        prefix += 'review_tree_before() { :; }\n'
    return prefix + match.group(1)


THREAD = "thread-for-codex-review-run-test"

CODEX_STUB = f"""#!/bin/sh
# Stub codex (#1847). `sandbox` runs its command; `exec` prints one JSON event,
# records its argv, writes STUB_FINDINGS where --output-last-message points and
# exits STUB_EXEC_RC.
printf '%s\\n' "$1" >> "$STUB_CALLS"
if [ "$1" = "${{STUB_STALL_PROBE:-}}" ]; then
    if [ -r "$CODEX_HOME/auth.json" ] || [ -n "$(find "$HOME" -name auth.json -print -quit)" ]; then
        echo credential-present >> "${{0%/*}}/../probe-auth-seen"
    fi
    [ "${{STUB_IGNORE_TERM:-0}}" = 1 ] && trap '' TERM
    printf '%s\\n' "$HOME" > "${{0%/*}}/../stalled-probe-home"
    sleep {_STUB_BLOCK_SLEEP_SECONDS} &
    printf '%s\\n' "$!" > "${{0%/*}}/../stalled-probe-ready.tmp"
    mv "${{0%/*}}/../stalled-probe-ready.tmp" "${{0%/*}}/../stalled-probe-ready"
    wait
fi
if [ "$1" = --version ]; then echo "codex-cli 0.0.0-stub"; exit 0; fi
record_environment() {{
    [ "${{KYLE_MCP_TOKEN+x}}" = x ] && echo kyle-token-present
    [ "${{OPENAI_API_KEY+x}}" = x ] && echo provider-credential-present
    [ "${{GH_TOKEN+x}}" = x ] && echo gh-token-present
    [ "${{SSH_AUTH_SOCK+x}}" = x ] && echo ssh-agent-present
    [ -r "${{SSL_CERT_FILE:-}}" ] && echo certificate-readable
    [ -r "$CODEX_HOME/auth.json" ] && echo dedicated-login-readable
    [ "$HOME/.codex" != "$CODEX_HOME" ] && [ ! -e "$HOME/.codex" ] && echo real-home-hidden
    printf 'mode=%s\\n' "${{CODEX_REVIEW_SANDBOX-<unset>}}"
}}
if [ "$1" = sandbox ]; then
    {{ echo sandbox-probe; record_environment; }} >> "${{0%/*}}/../review-sandbox-env.txt"
    [ "$2" = --help ] && exit 0
    while [ "$#" -gt 0 ] && [ "$1" != -- ]; do shift; done
    [ "$1" = -- ] && shift
    "$@"
    exit $?
fi
if [ "$1" = exec ]; then
    record_environment > "${{0%/*}}/../review-env.txt"
    if [ "${{STUB_OBSERVE_PRIVATE_HOME:-0}}" = 1 ]; then
        python3 -I "${{0%/*}}/observe-private-home.py" || exit 99
    fi
    if [ "${{STUB_CHECK_SCOPED_GIT:-0}}" = 1 ]; then
        for setting in credential.https://fixture.invalid.helper remote.origin.proxy remote.origin.proxyauthmethod; do
            value=$(git config --get "$setting") || value=missing
            [ -z "$value" ] || printf '%s\\n' "$setting" >> "${{0%/*}}/../review-git-unreset.txt"
        done
    fi
    out=""; prev=""
    for a in "$@"; do [ "$prev" = --output-last-message ] && out="$a"; prev="$a"; done
    printf '%s\\n' "$@" > "$STUB_ARGS"
    cat > /dev/null
    printf '{{"type":"thread.started","thread_id":"%s"}}\\n' "$STUB_THREAD"
    if [ "${{STUB_BLOCK:-0}}" = 1 ]; then
        printf '%s\\n' 'fixture-before-signal'
        mv "${{0%/*}}/../child-home-observed.json" "${{0%/*}}/../child-home-ready"
        exec sleep {_STUB_BLOCK_SLEEP_SECONDS}
    fi
    if [ "${{STUB_SKIP_COMMAND_EVIDENCE:-0}}" != 1 ]; then
        printf '%s\\n' '{{"type":"item.completed","item":{{"type":"command_execution",\
"command":"git rev-parse HEAD","status":"completed","exit_code":0,"aggregated_output":"fixture"}}}}'
    fi
    printf '%b' "$STUB_FINDINGS" > "$out"
    exit "${{STUB_EXEC_RC:-0}}"
fi
exit 1
"""

CODEX_ENV_RECORDER = """#!{interpreter} -I
import json
import os
import sys
from pathlib import Path

stub = Path(__file__).parent
with (stub.parent / "review-env-names.jsonl").open("a", encoding="utf-8") as output:
    output.write(json.dumps([sys.argv[1], sorted(os.environ)]) + "\\n")
os.execv(str(stub / "codex-child"), [str(stub / "codex-child"), *sys.argv[1:]])
"""

CLEAN = "## Findings\\n\\nNone - no defects found.\\n\\n## Red cases\\n\\nNone - no instrument changed.\\n"
WITH_FINDING = (
    "## Findings\\n\\n### [MEDIUM] an edge case\\n- File: a.txt:1\\n- Issue: x\\n- Suggestion: y\\n\\n"
    "## Red cases\\n\\nNone - no instrument changed.\\n"
)


def configure_review_stub(path: Path, env: dict[str, str]) -> None:
    """Supply fixture settings through the stub, outside the real env contract."""
    config = path.parent / "review-stub-config"
    config.write_text("".join(
        f"export {key}={shlex.quote(value)}\n" for key, value in env.items() if key.startswith("STUB_")
    ), encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    shebang, rest = text.split("\n", 1)
    include = '. "${0%/*}/review-stub-config"\n'
    if not rest.startswith(include):
        path.write_text(shebang + "\n" + include + rest, encoding="utf-8")


def fixture_codex_home(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / "auth.json").write_text("{}", encoding="utf-8")
    (path / "sessions").mkdir(exist_ok=True)
    return path


@pytest.mark.parametrize("location", ["runtime", "absent-home", "home-runtime", "temp-runtime", "shared-runtime",
                                      "symlinked-runtime", "symlinked-dedicated", "shared-dedicated"])
def test_private_home_is_allocated_outside_effective_tmpdir_where_available(tmp_path: Path, location: str) -> None:
    source, work, temporary = (tmp_path / name for name in ("source", "work", "runtime-tmpdir"))
    for path in (source, work, temporary):
        path.mkdir(mode=0o700)
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    fallback = tmp_path / "fallback"
    fallback.mkdir(mode=0o700)
    dedicated = tmp_path / "dedicated"
    runtime = {
        "home-runtime": home / "runtime", "temp-runtime": temporary / "runtime",
        "symlinked-dedicated": temporary / "runtime", "shared-dedicated": temporary / "runtime",
    }.get(location, tmp_path / "runtime")
    runtime.mkdir(mode=0o700)
    if location == "shared-runtime":
        runtime.chmod(0o770)
    if location == "symlinked-runtime":
        runtime.rename(tmp_path / "runtime-target")
        runtime.symlink_to(tmp_path / "runtime-target", target_is_directory=True)
    if location == "symlinked-dedicated":
        dedicated.symlink_to(home, target_is_directory=True)
    if location == "shared-dedicated":
        dedicated.mkdir(mode=0o750)
    expect_fallback = location in {"symlinked-dedicated", "shared-dedicated"}
    expected = runtime if location in {"runtime", "absent-home"} else fallback if expect_fallback else dedicated
    helper = tmp_path / "placement-helper.sh"
    helper.write_text(CHILD_ENV_HELPER.read_text(encoding="utf-8")
                      .replace('dedicated="/var/tmp/cpp-codex-$EUID"', f"dedicated={shlex.quote(str(dedicated))}")
                      .replace("fallback=/tmp", f"fallback={shlex.quote(str(fallback))}"), encoding="utf-8")
    tools = tmp_path / "tools"
    tools.mkdir()
    stage_python3(tools)
    env = {"PATH": f"{tools}:{ISOLATED_PATH}", "XDG_RUNTIME_DIR": str(runtime), "HOME": str(home),
           "TMPDIR": str(temporary)}
    if location == "absent-home":
        del env["HOME"]
    assert shutil.which("stat", path=env["PATH"]), "fixture must resolve the directory mode check"
    assert shutil.which("mktemp", path=env["PATH"]), "fixture must resolve the private directory creator"
    assert shutil.which("python3", path=env["PATH"]) == str(tools / "python3"), "fixture must resolve its staged Python"
    proc = subprocess.run(["bash", "-c", '. "$1"; codex_private_home fixture.XXXXXX "$2" "$3" "$BASHPID"',
                           "probe", str(helper), str(source), str(work)],
                          cwd=work, env=env, capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    private = Path(proc.stdout.strip())
    try:
        assert private.parent == expected and private.stat().st_mode & 0o777 == 0o700
        assert not private.is_relative_to(home)
        assert ("temporary fallback" in proc.stderr) is expect_fallback
        assert (private / "runner.pid").read_text().strip().isdigit()
    finally:
        shutil.rmtree(private)


def test_stale_private_home_sweep_respects_path_ownership_age_and_live_pid(tmp_path: Path) -> None:
    work, source = tmp_path / "work", tmp_path / "codex-review-home.source"
    work.mkdir()
    source.mkdir(mode=0o700)
    old = time.time() - 25 * 60 * 60
    for name in ("codex-auto-home.abc123", "codex-review-home.new123", "codex-auto-home.live12", "wrong-prefix.abc123"):
        candidate = tmp_path / name
        candidate.mkdir(mode=0o700)
        (candidate / "credential-canary").touch()
        if name == "codex-auto-home.live12":
            (candidate / "runner.pid").write_text(f"{os.getpid()}\n")
        if name != "codex-review-home.new123":
            os.utime(candidate, (old, old))
    link = tmp_path / "codex-review-home.sym123"
    link.symlink_to(source, target_is_directory=True)
    os.utime(link, (old, old), follow_symlinks=False)
    os.utime(source, (old, old))
    subprocess.run(["bash", "-c", '. "$1"; codex_sweep_private_homes "$2" "$3" "$4"',
                    "probe", str(CHILD_ENV_HELPER), str(source), str(work), str(tmp_path)],
                   check=True, capture_output=True, text=True, timeout=10)
    assert not (tmp_path / "codex-auto-home.abc123").exists()
    for name in ("codex-review-home.new123", "codex-auto-home.live12", "wrong-prefix.abc123"):
        assert (tmp_path / name / "credential-canary").is_file()
    assert source.is_dir() and link.is_symlink()


@pytest.mark.parametrize("remove_check", [False, True], ids=["owner-checked", "owner-check-removed"])
def test_stale_sweep_checks_owner_without_requiring_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, remove_check: bool,
) -> None:
    stale = tmp_path / "codex-review-home.notown"
    stale.mkdir(mode=0o700)
    old = time.time() - 25 * 60 * 60
    os.utime(stale, (old, old))
    helper = CHILD_ENV_HELPER.read_text(encoding="utf-8").split("codex_sweep_private_homes() {\n", 1)[1]
    sweep = helper.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    predicate = " or found.st_uid != uid"
    assert sweep.count(predicate) == 1
    if remove_check:
        sweep = sweep.replace(predicate, "")
    # Keep the genuine descriptor walk and file operations. Report a different
    # effective UID so the existing fixture represents another user's home.
    simulated_uid = stale.stat().st_uid + 1
    monkeypatch.setattr(os, "geteuid", lambda: simulated_uid)
    monkeypatch.setattr(sys, "argv", ["sweep", str(tmp_path / "source"), str(tmp_path / "work"), str(tmp_path)])
    exec(compile(sweep, str(CHILD_ENV_HELPER), "exec"), {})
    assert stale.is_dir() is not remove_check


@pytest.mark.skipif(os.geteuid() != 0, reason="requires root to plant a foreign-owned stale directory")
def test_stale_sweep_leaves_a_foreign_owned_private_home(tmp_path: Path) -> None:
    stale = tmp_path / "codex-review-home.notown"
    stale.mkdir(mode=0o700)
    os.chown(stale, 65534, 65534)
    old = time.time() - 25 * 60 * 60
    os.utime(stale, (old, old))
    subprocess.run(["bash", "-c", '. "$1"; codex_sweep_private_homes "$2/source" "$2/work" "$2"',
                    "probe", str(CHILD_ENV_HELPER), str(tmp_path)], check=True, capture_output=True, timeout=10)
    assert stale.is_dir()


def _git(*args: str, cwd: Path, env: dict[str, str]) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


def _fixture(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A clone with an origin/main base and one committed change on top, plus stubs."""
    stub_dir = tmp_path / "stub"
    stub_dir.mkdir()
    for name, body in (("codex", CODEX_ENV_RECORDER.format(interpreter=sys.executable)),
                       ("codex-child", CODEX_STUB), ("observe-private-home.py", CODEX_HOME_OBSERVER),
                       ("curl", "#!/bin/sh\nexit 7\n")):
        (stub_dir / name).write_text(body, encoding="utf-8")
        (stub_dir / name).chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    codex_home = fixture_codex_home(tmp_path / "codex-home")
    rollout_dir = codex_home / "sessions" / "2026" / "11" / "15"
    rollout_dir.mkdir(parents=True)
    rollout = [
        {"type": "session_meta", "payload": {"id": THREAD,
                                             "base_instructions": {"provenance": {"model": "stub-model-1"}}}},
        {"type": "turn_context", "payload": {"model": "stub-model-1"}},
    ]
    (rollout_dir / f"rollout-{THREAD}.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rollout), encoding="utf-8")
    # python3's own directory is added: the helper's model lookup runs
    # counter-model-receipt.py, and CI's image keeps python3 outside /usr/bin.
    python_dir = Path(shutil.which("python3") or "/usr/bin/python3").parent
    # negative-fixture: allow PATH is isolation plus the stubs, not an absence
    env = {**os.environ, "HOME": str(home), "PATH": f"{stub_dir}:{python_dir}:{ISOLATED_PATH}",
           "CODEX_HOME": str(codex_home), "CM_RECEIPT": str(RECEIPT),
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x",
           "STUB_CALLS": str(tmp_path / "calls.txt"), "STUB_ARGS": str(tmp_path / "args.txt"),
           "STUB_THREAD": THREAD, "STUB_FINDINGS": CLEAN}
    for k in ("CODEX_REVIEW_SANDBOX", "BASE", "CONTEXT"):
        env.pop(k, None)
    upstream = tmp_path / "upstream.git"
    upstream.mkdir()
    _git("init", "-q", "--bare", cwd=upstream, env=env)
    work = tmp_path / "work"
    work.mkdir()
    _git("init", "-q", "-b", "main", cwd=work, env=env)
    _git("remote", "add", "origin", str(upstream), cwd=work, env=env)
    (work / "a.txt").write_text("a\n", encoding="utf-8")
    _git("add", "-A", cwd=work, env=env)
    _git("commit", "-qm", "base", cwd=work, env=env)
    _git("push", "-q", "origin", "main", cwd=work, env=env)
    _git("symbolic-ref", "HEAD", "refs/heads/main", cwd=upstream, env=env)
    (work / "a.txt").write_text("a\nb\n", encoding="utf-8")
    _git("commit", "-qam", "the change", cwd=work, env=env)
    configure_review_stub(stub_dir / "codex-child", env)
    return work, env


def _review(work: Path, env: dict[str, str], *args: str, cwd: Path | None = None, stdin: int | None = None,
            pass_fds: tuple[int, ...] = (), **extra: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    configure_review_stub(Path(env["PATH"].split(os.pathsep)[0]) / "codex-child", {**env, **extra})
    transcript = work.parent / "transcript.md"
    proc = subprocess.run(["bash", str(HELPER), "--transcript", str(transcript), *args],
                          cwd=cwd or work, env={**env, **extra}, stdin=stdin, pass_fds=pass_fds,
                          capture_output=True, text=True,
                          timeout=15 if stdin is not None else None)
    return proc, transcript


def _calls(env: dict[str, str]) -> list[str]:
    path = Path(env["STUB_CALLS"])
    return path.read_text(encoding="utf-8").split() if path.exists() else []


def _cleanup_stream(stdout: str) -> None:
    m = re.search(r"^CODEX_REVIEW_STREAM: (\S+)$", stdout, re.M)
    if m:
        Path(m.group(1)).unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# The shape: every stage is defined, and sourcing runs nothing.
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("name", STAGES)
def test_every_stage_is_a_function_the_tests_can_read(name: str) -> None:
    assert review_stage(name).strip(), f"stage {name} is empty"


def test_sourcing_defines_the_stages_without_running_them(tmp_path: Path) -> None:
    calls = tmp_path / "calls.txt"
    proc = subprocess.run(
        ["bash", "-c", f'source "{HELPER}" && type review_run >/dev/null && echo SOURCED'],
        env={**os.environ, "STUB_CALLS": str(calls)}, capture_output=True, text=True)
    assert proc.returncode == 0 and "SOURCED" in proc.stdout, proc.stdout + proc.stderr
    assert "CODEX_REVIEW" not in proc.stdout + proc.stderr, "sourcing ran a stage"


# --------------------------------------------------------------------------- #
# End to end: the verdict line, the transcript and the receipt reader.
# --------------------------------------------------------------------------- #

@requires_git
@requires_python3
def test_a_clean_review_runs_and_its_transcript_parses_clean(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    proc, transcript = _review(work, env, "--context", "issue #1847: test")
    try:
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out
        assert proc.stdout.rstrip().splitlines()[-1] == "CODEX_REVIEW: ran", out
        text = transcript.read_text(encoding="utf-8")
        for marker in ("CODEX_REVIEW_BASE: origin/main", "CODEX_REVIEW_MODEL: codex/stub-model-1",
                       "CODEX_REVIEW_SCOPE: full", "CODEX_REVIEW_NETWORK: unverified",
                       "CODEX_REVIEW_LOCAL_CREDENTIALS: absent", "CODEX_REVIEW_STREAM: "):
            assert marker in text, f"{marker!r} missing from the transcript:\n{text}"
        assert "## Findings" in text
        parsed = subprocess.run(["python3", str(RECEIPT), "parse", str(transcript)],
                                capture_output=True, text=True)
        assert "COUNTER_MODEL_REVIEW: clean" in parsed.stdout, parsed.stdout + parsed.stderr
        found = re.search(r"^CODEX_REVIEW_STREAM: (\S+)$", text, re.M)
        assert found, text
        stream = found.group(1)
        assert THREAD in Path(stream).read_text(encoding="utf-8"), "the stream file was not retained"
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@requires_python3
def test_a_review_with_a_finding_parses_as_findings(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    proc, transcript = _review(work, env, STUB_FINDINGS=WITH_FINDING)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        parsed = subprocess.run(["python3", str(RECEIPT), "parse", str(transcript)],
                                capture_output=True, text=True)
        assert "COUNTER_MODEL_REVIEW: findings" in parsed.stdout, parsed.stdout + parsed.stderr
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
def test_a_failed_codex_exec_is_unavailable_never_ran(tmp_path: Path) -> None:
    """The red case for the verdict line: a reviewer that failed is not a review."""
    work, env = _fixture(tmp_path)
    proc, transcript = _review(work, env, STUB_EXEC_RC="1", STUB_FINDINGS="")
    try:
        assert proc.returncode == 3, proc.stdout + proc.stderr
        assert "CODEX_REVIEW: unavailable (codex exec exited 1" in proc.stdout
        assert "CODEX_REVIEW: ran" not in proc.stdout
        assert "CODEX_REVIEW_SCOPE:" in transcript.read_text(encoding="utf-8")
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
def test_the_event_stream_is_not_on_stdout(tmp_path: Path) -> None:
    """Deviation 2: the stream goes to its file only, so markers are not buried."""
    work, env = _fixture(tmp_path)
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert '"thread.started"' not in proc.stdout, "the JSON event stream reached stdout"
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
def test_a_context_reaches_the_reviewer_literally(tmp_path: Path) -> None:
    """Deviation 1: no substitution step, so `&` and `${...}` are not rewritten."""
    work, env = _fixture(tmp_path)
    context = "issue #1: a & b ${HOME} $(echo no)"
    proc, _ = _review(work, env, "--context", context)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        args = Path(env["STUB_ARGS"]).read_text(encoding="utf-8")
        assert f"Review intent/context: {context}." in args, args
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
def test_a_caller_outside_a_checkout_is_unavailable_and_runs_nothing(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    elsewhere = tmp_path / "not-a-checkout"
    elsewhere.mkdir()
    proc, _ = _review(work, env, cwd=elsewhere)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "CODEX_REVIEW: unavailable" in proc.stderr
    assert "exec" not in _calls(env), "codex exec ran outside a checkout"


@requires_git
def test_a_base_with_no_common_ancestor_is_unavailable_by_name(tmp_path: Path) -> None:
    """Clone shape: an unreachable base (a shallow clone's case) is named, not reviewed.

    Without the merge-base guard a LATER refusal (the failed diff) still exits 3,
    so the exit code alone cannot tell the guard is there; the reason can.
    """
    work, env = _fixture(tmp_path)
    _git("checkout", "-q", "--orphan", "unrelated", cwd=work, env=env)
    _git("commit", "-qm", "unrelated root", cwd=work, env=env)
    no_ancestor = subprocess.run(["git", "merge-base", "HEAD", "origin/main"], cwd=work, env=env,
                                 capture_output=True, text=True)
    assert no_ancestor.returncode != 0, "precondition: HEAD and origin/main share no ancestor"
    proc, _ = _review(work, env)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "CODEX_REVIEW: unavailable (no common ancestor between HEAD and origin/main" in proc.stderr
    assert "exec" not in _calls(env), "codex exec ran with no reviewable range"


@requires_git
def test_a_real_shallow_clone_with_no_reachable_ancestor_is_unavailable(tmp_path: Path) -> None:
    """Clone shape, the real thing (counter-model review): a depth-1 clone whose
    base moved on and was fetched shallow has no locally discoverable ancestor."""
    work, env = _fixture(tmp_path)
    upstream = tmp_path / "upstream.git"
    shallow = tmp_path / "shallow"
    _git("clone", "-q", "--depth", "1", f"file://{upstream}", str(shallow), cwd=tmp_path, env=env)
    (shallow / "a.txt").write_text("mine\n", encoding="utf-8")
    _git("commit", "-qam", "my change", cwd=shallow, env=env)
    # The base advances by two commits, and the clone fetches it shallow.
    _git("push", "-q", "origin", "main", cwd=work, env=env)
    (work / "a.txt").write_text("a\nb\nc\n", encoding="utf-8")
    _git("commit", "-qam", "base moves", cwd=work, env=env)
    _git("push", "-q", "origin", "main", cwd=work, env=env)
    _git("fetch", "-q", "--depth", "1", "origin", "main", cwd=shallow, env=env)
    assert (shallow / ".git" / "shallow").is_file(), "precondition: a shallow clone"
    no_ancestor = subprocess.run(["git", "merge-base", "HEAD", "origin/main"], cwd=shallow, env=env,
                                 capture_output=True, text=True)
    assert no_ancestor.returncode != 0, "precondition: no locally discoverable ancestor"
    proc, _ = _review(shallow, env)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "no common ancestor" in proc.stderr and "git fetch --unshallow" in proc.stderr
    assert "exec" not in _calls(env)


@requires_git
def test_a_linked_worktree_is_reviewed(tmp_path: Path) -> None:
    """Checkout lane, the linked-worktree value (counter-model review)."""
    work, env = _fixture(tmp_path)
    linked = tmp_path / "linked"
    _git("worktree", "add", "-q", "-b", "issue-1-x", str(linked), cwd=work, env=env)
    (linked / "new.txt").write_text("new\n", encoding="utf-8")
    assert (linked / ".git").is_file(), "precondition: a linked worktree, not a main checkout"
    proc, transcript = _review(linked, env)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "Untracked files included in this diff: 1" in proc.stdout, proc.stdout
        assert "CODEX_REVIEW_SCOPE: full" in transcript.read_text(encoding="utf-8")
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.parametrize("enrolled", [True, False], ids=["enrolled", "not-enrolled"])
def test_a_transcript_inside_the_work_tree_is_refused_before_the_review(tmp_path: Path, enrolled: bool) -> None:
    """Counter-model review, passes 1 and 2: a transcript in the checkout is an
    untracked file the NEXT run's diff stage marks - an enrolled repository then
    blocks a clean checkpoint, and any other reviews its own previous report."""
    work, env = _fixture(tmp_path)
    if enrolled:
        (work / "docs" / "measurements" / "counter-model").mkdir(parents=True)
        (work / "docs" / "measurements" / "counter-model" / ".keep").write_text("", encoding="utf-8")
        _git("add", "-A", cwd=work, env=env)
        _git("commit", "-qm", "enrol", cwd=work, env=env)
    (work / "sub").mkdir()
    for inside in (work / "review-transcript.md", work / "sub" / "t.md"):
        proc = subprocess.run(["bash", str(HELPER), "--transcript", str(inside)], cwd=work, env=env,
                              capture_output=True, text=True)
        assert proc.returncode == 2, proc.stdout + proc.stderr
        assert "is inside the work tree" in proc.stderr
        assert not inside.exists(), "the refusal created the file it refused"
    assert _calls(env) == [], "the review ran with a transcript inside the work tree"


@requires_git
@pytest.mark.parametrize("dangling", [False, True], ids=["to-a-tracked-file", "dangling"])
def test_a_symlinked_transcript_is_refused(tmp_path: Path, dangling: bool) -> None:
    """Counter-model review, pass 3: a link from outside into the checkout passed
    the parent-directory check, and the relay overwrote the file it named."""
    work, env = _fixture(tmp_path)
    target = work / ("not-yet.md" if dangling else "a.txt")
    before = None if dangling else target.read_bytes()
    assert target.exists() is not dangling  # the precondition
    link = tmp_path / "outside" / "t.md"
    link.parent.mkdir()
    link.symlink_to(target)
    proc = subprocess.run(["bash", str(HELPER), "--transcript", str(link)], cwd=work, env=env,
                          capture_output=True, text=True)
    _cleanup_stream(proc.stdout)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "is a symlink" in proc.stderr
    assert _calls(env) == [], "the review ran with a symlinked transcript"
    if dangling:
        assert not target.exists(), "the refusal created the file the link names"
    else:
        assert target.read_bytes() == before, "a tracked file was overwritten through the link"


@requires_git
def test_a_transcript_beside_the_checkout_is_not_inside_it(tmp_path: Path) -> None:
    """The other verdict: a sibling directory whose name extends the root's is outside."""
    work, env = _fixture(tmp_path)
    sibling = tmp_path / "work-reviews"
    sibling.mkdir()
    proc = subprocess.run(["bash", str(HELPER), "--transcript", str(sibling / "t.md")], cwd=work, env=env,
                          capture_output=True, text=True)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@requires_python3
def test_the_verdict_decides_before_the_parse(tmp_path: Path) -> None:
    """Counter-model review, pass 2: a failed exec can leave a clean report.

    The parse alone reads it `clean`; only the verdict line says the review did
    not run. /flow:auto 1b must therefore branch on the verdict first.
    """
    work, env = _fixture(tmp_path)
    proc, transcript = _review(work, env, STUB_EXEC_RC="1")
    try:
        assert proc.returncode == 3 and "CODEX_REVIEW: unavailable (codex exec exited 1" in proc.stdout
        parsed = subprocess.run(["python3", str(RECEIPT), "parse", str(transcript)], capture_output=True, text=True)
        assert "COUNTER_MODEL_REVIEW: clean" in parsed.stdout, "precondition: the report itself looks clean"
        step = FLOW_AUTO.read_text(encoding="utf-8")
        step = " ".join(step[step.index("**1b. Run the review**"):step.index("**1c.")].split())
        assert "parse only `ran`" in step and "`unavailable` is a `reviewer-unavailable` skip" in step, step
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.parametrize("case", ["no-ancestor", "outside-checkout"])
def test_every_early_refusal_carries_a_verdict_line(tmp_path: Path, case: str) -> None:
    """Counter-model review, pass 2: an early refusal's verdict is its
    `CODEX_REVIEW:` line on stderr, which a hint line may follow - never assume
    the last line."""
    work, env = _fixture(tmp_path)
    cwd = work
    if case == "no-ancestor":
        _git("checkout", "-q", "--orphan", "unrelated", cwd=work, env=env)
        _git("commit", "-qm", "unrelated root", cwd=work, env=env)
    else:
        cwd = tmp_path / "not-a-checkout"
        cwd.mkdir()
    proc, _ = _review(work, env, cwd=cwd)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    verdicts = [ln for ln in proc.stderr.splitlines() if ln.startswith("CODEX_REVIEW: ")]
    assert len(verdicts) == 1 and verdicts[0].startswith("CODEX_REVIEW: unavailable ("), proc.stderr
    # The family exit line (#1031) survives a stage's own `exit` and cleanup trap.
    assert proc.stderr.rstrip().splitlines()[-1] == "CODEX_REVIEW_EXIT=3", proc.stderr


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="needs /dev/full")
def test_a_transcript_that_cannot_be_written_is_never_ran(tmp_path: Path) -> None:
    """Counter-model review: writes that fail mid-relay used to end in `ran`.

    /dev/full accepts the open and fails every write (ENOSPC), so it passes the
    pre-review check and fails exactly where a disk filling up would. The stages
    before the relay are stubbed; the relay and the verdict are the helper's own.
    """
    findings = tmp_path / "findings.md"
    findings.write_text("## Findings\n\nNone - no defects found.\n", encoding="utf-8")
    script = (
        f'source "{HELPER}"\n'
        "review_preflight() { :; }; review_collect_diff() { :; }; "
        "review_run() { :; }; review_model() { :; }; review_tree_after() { :; }\n"
        f'FINDINGS="{findings}"; DIFF_FILE="{tmp_path / "d.patch"}"; STREAM=/nonexistent; CODEX_EXIT=0\n'
        'codex_review_main --transcript /dev/full\n'
    )
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "CODEX_REVIEW: unavailable (the transcript '/dev/full' could not be written" in proc.stdout
    assert "CODEX_REVIEW: ran" not in proc.stdout


@requires_git
def test_a_subdirectory_caller_reviews_the_whole_change(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    (work / "sub").mkdir()
    proc, _ = _review(work, env, cwd=work / "sub")
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "1 file changed" in proc.stdout, proc.stdout
    finally:
        _cleanup_stream(proc.stdout)


@pytest.mark.parametrize("args", [[], ["--transcript"], ["--bogus"]], ids=["none", "no-value", "unknown"])
def test_a_usage_error_exits_2(tmp_path: Path, args: list[str]) -> None:  # binary-guard: allow exits pre-git
    calls = tmp_path / "calls.txt"
    proc = subprocess.run(["bash", str(HELPER), *args], cwd=tmp_path,
                          env={**os.environ, "STUB_CALLS": str(calls)}, capture_output=True, text=True)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert not calls.exists()


def test_an_unwritable_transcript_is_refused(tmp_path: Path) -> None:  # binary-guard: allow exits pre-git
    calls = tmp_path / "calls.txt"
    proc = subprocess.run(["bash", str(HELPER), "--transcript", str(tmp_path / "no" / "such" / "t.md")],
                          cwd=tmp_path, env={**os.environ, "STUB_CALLS": str(calls)},
                          capture_output=True, text=True)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "cannot write transcript" in proc.stderr
    assert not calls.exists()


# --------------------------------------------------------------------------- #
# The reader: /flow:auto Step 5 1d reads every receipt flag from the transcript.
# --------------------------------------------------------------------------- #

RECEIPT_FLAGS = ("STREAM", "SCOPE", "BASE", "NETWORK", "LOCAL_CREDENTIALS")


def _flow_auto_reader(transcript: Path) -> str:
    """The `m()` line /flow:auto 1d defines, pointed at `transcript`."""
    lines = [ln.strip() for ln in FLOW_AUTO.read_text(encoding="utf-8").splitlines()
             if ln.strip().startswith("m() {")]
    assert len(lines) == 1, f"/flow:auto 1d no longer defines one marker reader: {lines}"
    assert "/path/to/transcript.md" in lines[0]
    return lines[0].replace("/path/to/transcript.md", str(transcript))


def _read_flags(transcript: Path) -> dict[str, str]:
    script = _flow_auto_reader(transcript) + "\n" + "".join(
        f'printf "{flag}=%s\\n" "$(m {flag})"\n' for flag in RECEIPT_FLAGS)
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout
    return dict(line.split("=", 1) for line in out.splitlines())


@requires_git
def test_flow_autos_reader_gets_every_receipt_flag_from_a_real_transcript(tmp_path: Path) -> None:
    """Reader: /flow:auto 1d, fed the helper's real output, not a stand-in."""
    work, env = _fixture(tmp_path)
    proc, transcript = _review(work, env)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        flags = _read_flags(transcript)
        found = re.search(r"^CODEX_REVIEW_STREAM: (\S+)$", proc.stdout, re.M)
        assert found, proc.stdout
        stream = found.group(1)
        assert flags == {"STREAM": stream, "SCOPE": "full", "BASE": "origin/main",
                         "NETWORK": "unverified", "LOCAL_CREDENTIALS": "absent"}, flags
    finally:
        _cleanup_stream(proc.stdout)


def test_a_marker_missing_from_the_transcript_reads_empty_never_a_default(tmp_path: Path) -> None:
    """The red case: an absent marker must reach the receipt writer as nothing.

    The writer's own choices then refuse the write; a reader that supplied a
    default here would record a measurement nobody took.
    """
    t = tmp_path / "t.md"
    t.write_text("CODEX_REVIEW_SCOPE: full\n", encoding="utf-8")
    assert "CODEX_REVIEW_NETWORK" not in t.read_text(encoding="utf-8")  # the precondition
    flags = _read_flags(t)
    assert flags["SCOPE"] == "full" and flags["NETWORK"] == "", flags


@requires_git
@requires_python3
def test_finding_kind_prompt_uses_canonical_list(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        kinds = subprocess.run(["python3", str(RECEIPT), "finding-kinds"],
                               capture_output=True, text=True, check=True).stdout.splitlines()
        assert kinds
        prompt = Path(env["STUB_ARGS"]).read_text()
        assert "- Kind: <" + "|".join(kinds) + ">" in prompt
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@requires_python3
@pytest.mark.parametrize("failure", ["missing", "error", "empty"])
def test_finding_kind_helper_failure_refuses_review(tmp_path: Path, failure: str) -> None:
    work, env = _fixture(tmp_path)
    helper = tmp_path / "receipt.py"
    if failure != "missing":
        helper.write_text("import sys\n" + ("sys.exit(2)\n" if failure == "error" else ""))
    assert not helper.exists() if failure == "missing" else helper.exists()
    proc, _ = _review(work, env, CM_RECEIPT=str(helper), CLAUDE_PLUGIN_ROOT=str(tmp_path / "absent"))
    try:
        assert proc.returncode == 1, proc.stdout + proc.stderr
        assert "CODEX_REVIEW: blocked (finding kinds unavailable)" in proc.stdout + proc.stderr
        assert "exec" not in _calls(env), "must stop before invoking the reviewer"
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@requires_python3
@pytest.mark.parametrize("layout", ["source", "repair-symlink", "repair-copy", "codex-bundle", "lone-symlink"])
def test_finding_kind_shipped_pair_resolves_without_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layout: str,
) -> None:
    work, env = _fixture(tmp_path)
    env.pop("CM_RECEIPT", None)
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    helper = HELPER
    if layout.startswith("repair-"):
        source = REPO / "scripts"
        if layout == "repair-copy":
            source = tmp_path / "cache" / "scripts"
            source.mkdir(parents=True)
            for path in (HELPER, RECEIPT, CHILD_ENV_HELPER):
                shutil.copy2(path, source / path.name)
            shutil.copytree(REPO / "lib" / "counter_model", tmp_path / "cache" / "lib" / "counter_model")
        install = subprocess.run(["bash", str(REPO / "scripts/flow-helpers-install.sh")],
                                 env={**env, "FLOW_HELPERS_SOURCE": str(source)},
                                 capture_output=True, text=True)
        assert install.returncode == 0, install.stdout + install.stderr
        target = Path(env["HOME"]) / ".claude/scripts"
        helper = target / HELPER.name
        assert (target / RECEIPT.name).is_file(), "installer must ship the required parser"
        assert (target / CHILD_ENV_HELPER.name).is_file(), "installer must ship the shared child preflight"
        assert helper.is_symlink() == (layout == "repair-symlink")
    elif layout == "lone-symlink":
        target = tmp_path / "links"
        target.mkdir()
        helper = target / HELPER.name
        helper.symlink_to(HELPER)
        assert not (target / RECEIPT.name).exists()
    elif layout == "codex-bundle":
        # Build the real generated output rather than a hand-written pair.
        output = tmp_path / "generated-skills"
        build = subprocess.run(
            [sys.executable, str(REPO / "scripts/codex-skill-sync.py"),
             "--write", "--output-root", str(output), "flow"],
            cwd=tmp_path, env=env, capture_output=True, text=True)
        assert build.returncode == 0, build.stdout + build.stderr
        helper = output / "flow-auto/scripts" / HELPER.name
        assert helper.read_bytes() == HELPER.read_bytes()
        assert (helper.parent / RECEIPT.name).read_bytes() == RECEIPT.read_bytes()
        assert (helper.parent / CHILD_ENV_HELPER.name).read_bytes() == CHILD_ENV_HELPER.read_bytes()
    monkeypatch.setattr("tests.test_codex_review_run.HELPER", helper)
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "exec" in _calls(env)
        assert "- Kind: <" in Path(env["STUB_ARGS"]).read_text()
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@requires_python3
def test_finding_kind_lone_copy_refuses_without_parser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work, env = _fixture(tmp_path)
    env.pop("CM_RECEIPT", None)
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    target = tmp_path / "lone"
    target.mkdir()
    helper = target / HELPER.name
    shutil.copy2(HELPER, helper)
    shutil.copy2(CHILD_ENV_HELPER, target)
    assert not (target / RECEIPT.name).exists()
    assert not (Path(env["HOME"]) / ".claude/scripts/counter-model-receipt.py").exists()
    monkeypatch.setattr("tests.test_codex_review_run.HELPER", helper)
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 1, proc.stdout + proc.stderr
        assert "CODEX_REVIEW: blocked (finding kinds unavailable)" in proc.stdout + proc.stderr
        assert "exec" not in _calls(env)
    finally:
        _cleanup_stream(proc.stdout)


# Deliberately excludes python3 even on hosts that install it in /usr/bin.
# The stage fixtures need a CI-shaped population, not the developer's PATH.
def python_free_tools(directory: Path) -> str:
    directory.mkdir(parents=True)
    names = (
        "awk", "basename", "bash", "cat", "chmod", "cp", "cut", "dirname", "env", "false", "find",
        "git", "grep", "head", "ln", "ls", "mkdir", "mktemp", "mv", "pwd", "readlink", "realpath", "rm", "sed",
        "sh", "sort", "tail", "tee", "test", "timeout", "tr", "true", "wc", "which", "xargs",
    )
    for name in names:
        target = shutil.which(name)
        if target:
            (directory / name).symlink_to(target)
    path = str(directory)
    assert shutil.which("python3", path=path) is None
    assert shutil.which("git", path=path) and shutil.which("bash", path=path)
    return path


@requires_git
@requires_python3
def test_finding_kind_lookup_does_not_preempt_size_refusal_without_python(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    (work / "a.txt").write_text("x" * 1048576 + "\n")
    _git("commit", "-qam", "oversized patch", cwd=work, env=env)
    tools = python_free_tools(tmp_path / "without-python")
    env.update(PATH=f"{tmp_path / 'stub'}:{tools}", CM_PYTHON="python3")
    assert shutil.which("python3", path=env["PATH"]) is None
    assert shutil.which("git", path=env["PATH"]) and shutil.which("bash", path=env["PATH"])
    proc, _ = _review(work, env)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "CODEX_REVIEW: blocked (patch too large:" in proc.stderr, proc.stdout + proc.stderr
    assert "finding kinds unavailable" not in proc.stderr
    assert "exec" not in _calls(env)


@requires_git
@requires_python3
def test_finding_kind_missing_selected_interpreter_refuses_exec(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    missing = tmp_path / "absent-python"
    assert not missing.exists()
    proc, _ = _review(work, env, CM_PYTHON=str(missing))
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "CODEX_REVIEW: blocked (finding kinds unavailable)" in proc.stderr
    assert "exec" not in _calls(env)


def _review_env_fixture(tmp_path: Path, managed: bool) -> tuple[Path, dict[str, str]]:
    work, env = _fixture(tmp_path)
    if not managed:
        codex_home = Path(env["HOME"]) / ".codex"
        Path(env["CODEX_HOME"]).rename(codex_home)
        env["CODEX_HOME"] = str(codex_home)
    else:
        codex_home = Path(env["CODEX_HOME"])
        env["CODEX_REVIEW_SANDBOX"] = "danger-full-access"
        fixture_keeper = tmp_path / "fixture-keeper.json"
        (codex_home / "auth.json").rename(fixture_keeper)
        (codex_home / "auth.json").symlink_to(fixture_keeper)
    env["KYLE_MCP_TOKEN"] = "synthetic-kyle-session-token"
    env["OPENAI_API_KEY"] = "synthetic-ambient-provider-credential"
    assert env["KYLE_MCP_TOKEN"] != env["OPENAI_API_KEY"] and all(
        env[key] for key in ("KYLE_MCP_TOKEN", "OPENAI_API_KEY")
    )
    env["GH_TOKEN"] = "synthetic-gh"
    env["SSH_AUTH_SOCK"] = str(tmp_path / "synthetic-agent")
    for key in ("FOO_TOKEN", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "ANTHROPIC_API_KEY",
                "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN"):
        env[key] = f"synthetic-{key}"
    certificate = tmp_path / "fixture-ca.pem"
    certificate.touch()
    env["SSL_CERT_FILE"] = str(certificate)
    assert all(env[key] for key in ("GH_TOKEN", "SSH_AUTH_SOCK"))
    return work, env


def _assert_review_child_env(seen: list[str], mode: str, *, requires_login: bool = True) -> None:
    leaked = {"kyle-token-present", "provider-credential-present", "gh-token-present", "ssh-agent-present"}
    assert leaked.isdisjoint(seen), f"caller credentials reached Codex: {leaked.intersection(seen)}"
    assert "certificate-readable" in seen
    assert ("dedicated-login-readable" in seen) == requires_login
    assert "real-home-hidden" in seen
    assert f"mode={mode}" in seen


def _assert_review_probe_env(tmp_path: Path, mode: str) -> None:
    empty, *probes = (tmp_path / "review-sandbox-env.txt").read_text(encoding="utf-8").split("sandbox-probe\n")
    # Scope help/read, network help, and both calls through net_sandbox.
    assert not empty and len(probes) == 5
    for probe in probes:
        _assert_review_child_env(probe.splitlines(), mode, requires_login=False)


def _assert_review_env_names(tmp_path: Path, env: dict[str, str], git_entries: int) -> None:
    allowed = {
        "PATH", "HOME", "CODEX_HOME", "GH_CONFIG_DIR", "GIT_TERMINAL_PROMPT", "GIT_CONFIG_NOSYSTEM",
        "GIT_CONFIG_GLOBAL", "GIT_ASKPASS", "GIT_SSH_COMMAND", "LC_ALL", "LANG", "GIT_CONFIG_COUNT",
    }
    optional = {"TMPDIR", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "CODEX_REVIEW_SANDBOX"}
    allowed.update(env.keys() & optional)
    for index in range(git_entries):
        allowed.update((f"GIT_CONFIG_KEY_{index}", f"GIT_CONFIG_VALUE_{index}"))
    records = (tmp_path / "review-env-names.jsonl").read_text(encoding="utf-8")
    calls = [json.loads(line) for line in records.splitlines()]
    assert calls and [command for command, _ in calls] == _calls(env)
    for command, names in calls:
        assert set(names) == allowed, f"{command} received unexpected environment names"


@requires_git
@requires_python3
def test_review_resets_named_remote_proxy_and_scoped_helper(tmp_path: Path) -> None:
    work, env = _review_env_fixture(tmp_path, managed=False)
    for key, value in {
        "credential.https://fixture.invalid.helper": "fixture-helper",
        "remote.origin.proxy": "http://127.0.0.1:1",
        "remote.origin.proxyauthmethod": "basic",
    }.items():
        _git("config", "--local", key, value, cwd=work, env=env)
    proc, _ = _review(work, env, STUB_CHECK_SCOPED_GIT="1")
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        unreset = tmp_path / "review-git-unreset.txt"
        if unreset.exists():
            pytest.fail(unreset.read_text(encoding="utf-8"))
        _assert_review_env_names(tmp_path, env, git_entries=6)
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@requires_python3
@pytest.mark.parametrize("managed", [False, True], ids=["host", "managed-container"])
def test_review_child_environment_keeps_only_the_codex_login(tmp_path: Path, managed: bool) -> None:
    work, env = _review_env_fixture(tmp_path, managed)
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        mode = env.get("CODEX_REVIEW_SANDBOX", "<unset>")
        seen = (tmp_path / "review-env.txt").read_text(encoding="utf-8").splitlines()
        _assert_review_child_env(seen, mode)
        _assert_review_env_names(tmp_path, env, git_entries=3)
        if managed:
            assert not (tmp_path / "review-sandbox-env.txt").exists()
        else:
            _assert_review_probe_env(tmp_path, mode)
        args = Path(env["STUB_ARGS"]).read_text(encoding="utf-8").splitlines()
        assert args[args.index("--sandbox") + 1] == ("danger-full-access" if managed else "read-only")
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@requires_python3
def test_review_codex_invocations_do_not_inherit_caller_fds(tmp_path: Path) -> None:
    work, env = _review_env_fixture(tmp_path, managed=False)
    recorder = Path(env["PATH"].split(os.pathsep)[0]) / "codex"
    sentinel = tmp_path / "caller-only-file"
    sentinel.touch()
    with sentinel.open("rb") as file:
        fd = file.fileno()
        assert fd >= 3
        identity = os.fstat(fd)
        source = recorder.read_text(encoding="utf-8")
        marker = 'stub = Path(__file__).parent\n'
        assert source.count(marker) == 1
        recorder.write_text(source.replace(marker, marker + f"""
try:
    info = os.fstat({fd})
    inherited = (info.st_dev, info.st_ino) == {(identity.st_dev, identity.st_ino)!r}
except OSError:
    inherited = False
with (stub.parent / "review-fd-check.jsonl").open("a", encoding="utf-8") as output:
    output.write(json.dumps([sys.argv[1], inherited]) + "\\n")
"""), encoding="utf-8")
        proc, _ = _review(work, env, pass_fds=(fd,))
    try:
        assert proc.returncode == 0 and "CODEX_REVIEW: ran" in proc.stdout, proc.stdout + proc.stderr
        records = (tmp_path / "review-fd-check.jsonl").read_text(encoding="utf-8").splitlines()
        calls = [json.loads(line) for line in records]
        assert [command for command, _ in calls] == _calls(env)
        assert {command for command, _ in calls} == {"--version", "sandbox", "exec"}
        assert not any(inherited for _, inherited in calls), "caller file descriptor reached Codex"
    finally:
        _cleanup_stream(proc.stdout)


@pytest.mark.parametrize(
    ("glob_options", "entries"),
    [pytest.param("shopt -s nullglob", (), id="empty-expansion"),
     pytest.param("shopt -u nullglob", (), id="unmatched-pattern"),
     pytest.param("shopt -u nullglob", ("0", "1"), id="incomplete-listing")],
)
def test_review_refuses_to_start_child_if_fd_listing_is_unusable(
    tmp_path: Path, glob_options: str, entries: tuple[str, ...],
) -> None:
    listing = tmp_path / "fd-listing"
    listing.mkdir()
    for entry in entries:
        (listing / entry).touch()
    helper = tmp_path / CHILD_ENV_HELPER.name
    source = CHILD_ENV_HELPER.read_text(encoding="utf-8")
    assert "/dev/fd/[0-9]*" in source
    helper.write_text(source.replace("/dev/fd", shlex.quote(str(listing))), encoding="utf-8")
    marker = tmp_path / "child-started"
    proc = subprocess.run(
        ["bash", "-c", f'{glob_options}\nsource "$1"\n'
         'codex_run_child "$2" /dev/null "" "" --close-fds touch "$3"',
         "fd-listing-test", str(helper), str(tmp_path), str(marker)],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10,
    )
    assert not marker.exists(), "child started without a usable descriptor listing"
    assert proc.returncode == 1
    assert "STOP: could not list inherited Codex file descriptors" in proc.stderr


@requires_git
@requires_python3
@pytest.mark.parametrize(
    "site", range(4), ids=["scope-help", "scope-read", "network-command", "network-help"],
)
def test_review_probe_env_control_detects_removing_each_scrub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: int,
) -> None:
    work, env = _review_env_fixture(tmp_path, managed=False)
    source = HELPER.read_text(encoding="utf-8")
    calls = list(re.finditer(r'env -i(?= "\$\{review_env\[@\]\}" codex sandbox\b)', source))
    assert len(calls) == 4
    chosen = calls[site]
    helper = tmp_path / HELPER.name
    helper.write_text(source[:chosen.start()] + "env" + source[chosen.end():], encoding="utf-8")
    shutil.copy2(CHILD_ENV_HELPER, tmp_path)
    monkeypatch.setattr(__name__ + ".HELPER", helper)
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 0, proc.stdout + proc.stderr
        with pytest.raises(AssertionError, match="caller credentials reached Codex"):
            _assert_review_probe_env(tmp_path, mode="<unset>")
        with pytest.raises(AssertionError, match="received unexpected environment names"):
            _assert_review_env_names(tmp_path, env, git_entries=3)
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.parametrize("override", [("--sandbox", "danger-full-access"), ("--mode", "danger-full-access")])
def test_review_refuses_mode_arguments_without_launching_codex(tmp_path: Path, override: tuple[str, str]) -> None:
    work, env = _fixture(tmp_path)
    assert "CODEX_REVIEW_SANDBOX" not in env and override[-1] == "danger-full-access"
    proc, transcript = _review(work, env, *override)
    assert proc.returncode == 2
    assert _calls(env) == []
    assert not transcript.exists()


@requires_git
@pytest.mark.parametrize(("shape", "diagnostic"), [
    ("unset", "CODEX_HOME is required for the dedicated Codex login"),
    ("missing-dir", "CODEX_HOME must name an accessible directory"),
    ("empty-auth", "CODEX_HOME/auth.json must be a readable, nonempty file"),
    ("disappears", "CODEX_HOME/auth.json must be a readable, nonempty file"),
    ("valid", None),
    ("qualify-only", None),
])
def test_login_before_qualification(tmp_path: Path, shape: str, diagnostic: str | None) -> None:
    work, env = _fixture(tmp_path)
    auth = Path(env["CODEX_HOME"]) / "auth.json"
    assert auth.stat().st_size > 0
    if shape in {"unset", "qualify-only"}:
        del env["CODEX_HOME"]
        assert "CODEX_HOME" not in env
    elif shape == "missing-dir":
        env["CODEX_HOME"] = str(tmp_path / "absent")
        assert not Path(env["CODEX_HOME"]).exists()
    elif shape == "empty-auth":
        auth.write_bytes(b"")
        assert auth.stat().st_size == 0

    caller_file = tmp_path / "caller.patch"
    caller_file.write_text("keep")
    calls = tmp_path / "qualification-calls"
    transcript = tmp_path / "transcript.md"
    assert not calls.exists()
    # Keep the real entry, diff and launch stages. Only qualification is simulated.
    script = """
source "$1"
shift
review_ci_shape() {
    echo qualified >> "$QUALIFICATION_CALLS"
    if [[ $SHAPE == disappears ]]; then
        mv -- "$FIXTURE_AUTH" "$FIXTURE_AUTH.moved" || exit 97
    fi
}
codex_review_main "$@"
"""
    args = ["--qualify-only"] if shape == "qualify-only" else ["--base", "origin/main", "--transcript", str(transcript)]
    proc = subprocess.run(["bash", "-c", script, "bash", str(HELPER), *args], cwd=work,
                          env=dict(env, QUALIFICATION_CALLS=str(calls), SHAPE=shape,
                                   FIXTURE_AUTH=str(auth), DIFF_FILE=str(caller_file)),
                          capture_output=True, text=True, timeout=30)
    try:
        expected = ["qualified"] if shape in {"valid", "qualify-only", "disappears"} else []
        assert (calls.read_text().splitlines() if calls.exists() else []) == expected, proc
        assert caller_file.read_text() == "keep"
        if diagnostic:
            assert proc.returncode == 3, proc
            assert f"CODEX_REVIEW: unavailable ({diagnostic})" in proc.stderr.splitlines()
        else:
            assert proc.returncode == 0, proc
        if shape == "valid":
            assert "exec" in _calls(env)
        else:
            assert _calls(env) == []
            assert not transcript.exists()
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
def test_review_without_codex_home_names_the_refusal_before_launch(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    del env["CODEX_HOME"]
    assert "CODEX_HOME" not in env
    proc, transcript = _review(work, env)
    assert proc.returncode == 3
    assert "CODEX_REVIEW: unavailable (CODEX_HOME is required" in proc.stderr
    assert _calls(env) == []
    assert not transcript.exists()


@requires_git
@pytest.mark.parametrize("shape", ["missing-dir", "missing-auth", "empty-auth", "non-file-auth", "dangling", "invalid"])
def test_review_refuses_unusable_codex_login_before_launch(tmp_path: Path, shape: str) -> None:
    work, env = _fixture(tmp_path)
    auth = Path(env["CODEX_HOME"]) / "auth.json"
    diagnostic = "CODEX_HOME/auth.json"
    if shape == "missing-dir":
        env["CODEX_HOME"] = str(tmp_path / "missing-codex-home")
        diagnostic = "CODEX_HOME"
    else:
        auth.unlink()
        if shape == "empty-auth":
            auth.touch()
        elif shape == "non-file-auth":
            auth.mkdir()
        elif shape == "dangling":
            auth.symlink_to(tmp_path / "absent-auth.json")
        elif shape == "invalid":
            auth.write_text("{", encoding="utf-8")
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 3 and diagnostic in proc.stderr, proc.stdout + proc.stderr
        assert _calls(env) == []
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.skipif(os.geteuid() == 0, reason="requires non-root to observe an unreadable login")
def test_review_refuses_unreadable_source_auth(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    marker = work / ".git/delegated-pre-exec-head"
    comparison_base = subprocess.check_output(["git", "rev-parse", "HEAD~1"], cwd=work, env=env)
    marker.write_bytes(comparison_base)
    (Path(env["CODEX_HOME"]) / "auth.json").chmod(0)
    proc, _ = _review(work, env)
    assert proc.returncode == 3 and "CODEX_HOME/auth.json" in proc.stderr
    assert _calls(env) == []
    assert marker.read_bytes() == comparison_base


@requires_git
def test_review_requires_the_original_sessions_directory(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    sessions = Path(env["CODEX_HOME"]) / "sessions"
    shutil.rmtree(sessions)
    proc, _ = _review(work, env)
    assert proc.returncode == 3 and "CODEX_HOME/sessions" in proc.stderr
    assert _calls(env) == [] and not sessions.exists()


@pytest.fixture
def real_codex() -> str:
    executable = shutil.which("codex")
    if not executable or subprocess.check_output([executable, "--version"], text=True).strip() != "codex-cli 0.167.1":
        pytest.skip("requires real codex-cli 0.167.1 for a local config or file-store probe")
    return executable


def _prepare_probe_home(tmp_path: Path, work: Path, source: Path, env: dict[str, str]) -> Path:
    destination = tmp_path / "private-codex"
    result = subprocess.run(
        ["bash", "-c", '. "$1"; codex_check_config "$2" "$3" "$4"', "probe", str(CHILD_ENV_HELPER),
         str(source), str(work), str(destination)],
        cwd=work, env=env, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    return destination


@requires_git
def test_real_codex_config_read_discards_source_settings(tmp_path: Path, real_codex: str) -> None:
    work, env = _fixture(tmp_path)
    source = Path(env["CODEX_HOME"])
    trust = f'\n[projects.{json.dumps(str(work))}]\ntrust_level = "trusted"\n'
    (source / "config.toml").write_text(PLANTED_CODEX_CONFIG + trust, encoding="utf-8")
    project = work / ".codex"
    project.mkdir()
    (project / "config.toml").write_text('model = "project-only-fixture"\n' + trust, encoding="utf-8")
    child = _prepare_probe_home(tmp_path, work, source, env)
    assert "projects" not in tomllib.loads((child / "config.toml").read_text(encoding="utf-8"))
    child_env = {"PATH": ISOLATED_PATH, "HOME": env["HOME"], "CODEX_HOME": str(child),
                 "OPENAI_BASE_URL": "http://127.0.0.1:9/v1"}
    assert shutil.which("codex", path=child_env["PATH"]) != str(tmp_path / "stub" / "codex"), (
        "real config probe must exclude the review runner's Codex stub"
    )
    proc = subprocess.Popen(
        ["bash", "-c", '. "$1"; exec "$2" "${CODEX_CHILD_CONFIG[@]}" app-server', "probe",
         str(CHILD_ENV_HELPER), real_codex],
        cwd=work, env=child_env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    with proc:
        responses = queue.Queue()
        assert proc.stdout and proc.stdin

        def read_responses():
            for line in proc.stdout:
                responses.put(json.loads(line))

        reader = threading.Thread(target=read_responses, daemon=True)
        reader.start()
        try:
            client = {"name": "local-config-test", "version": "1"}
            for request in (
                {"id": 1, "method": "initialize", "params": {"clientInfo": client}},
                {"method": "initialized"},
                {"id": 2, "method": "config/read", "params": {"cwd": str(work), "includeLayers": True}},
            ):
                proc.stdin.write(json.dumps(request) + "\n")
                proc.stdin.flush()
                if "id" in request:
                    while (response := responses.get(timeout=5)).get("id") != request["id"]:
                        pass
                    assert "result" in response, f"local {request['method']} failed"
            config = response["result"]["config"]
            project_layers = [layer for layer in response["result"]["layers"] if layer["name"]["type"] == "project"]
            assert len(project_layers) == 1 and project_layers[0]["disabledReason"]
            assert config["model"] == "gpt-5.2" and config["model_reasoning_effort"] == "medium"
            assert config["approval_policy"] == "never" and config["web_search"] == "disabled"
            assert config["sandbox_workspace_write"]["network_access"] is False
            assert not config.get("mcp_servers") and not config.get("notify")
            assert not config["shell_environment_policy"].get("set") and not config.get("profiles")
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            reader.join(timeout=5)


@requires_git
def test_real_codex_file_writer_preserves_source_auth(tmp_path: Path, real_codex: str) -> None:
    work, env = _fixture(tmp_path)
    source = Path(env["CODEX_HOME"])
    auth = source / "auth.json"
    auth.write_bytes(b'{"OPENAI_API_KEY":"synthetic-api-key-for-fixture","auth_mode":"apikey"}')
    auth.chmod(0o600)
    original = sha256(auth.read_bytes()).digest()
    child = _prepare_probe_home(tmp_path, work, source, env)
    child_auth = child / "auth.json"
    child_env = {"PATH": ISOLATED_PATH, "HOME": env["HOME"], "CODEX_HOME": str(child),
                 "OPENAI_BASE_URL": "http://127.0.0.1:9/v1"}
    assert shutil.which("codex", path=child_env["PATH"]) != str(tmp_path / "stub" / "codex"), (
        "real auth probe must exclude the review runner's Codex stub"
    )
    store = [real_codex, "-c", 'cli_auth_credentials_store="file"', "login"]
    assert sha256(child_auth.read_bytes()).digest() == original
    status = subprocess.run([*store, "status"], cwd=work, env=child_env, capture_output=True, timeout=10)
    assert status.returncode == 0
    update = subprocess.run([*store, "--with-api-key"], cwd=work, env=child_env, input=b"synthetic-new-key\n",
                            capture_output=True, timeout=10)
    assert update.returncode == 1 and b"read-only" in update.stderr
    assert sha256(auth.read_bytes()).digest() == sha256(child_auth.read_bytes()).digest() == original
    assert not child_auth.is_symlink() and child_auth.stat().st_mode & 0o777 == 0o400


@requires_git
@pytest.mark.parametrize("layer", ["source", "system"])
def test_review_stops_before_any_codex_process_for_invalid_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layer: str,
) -> None:
    work, env = _fixture(tmp_path)
    marker = work / ".git/delegated-pre-exec-head"
    comparison_base = subprocess.check_output(["git", "rev-parse", "HEAD~1"], cwd=work, env=env)
    marker.write_bytes(comparison_base)
    if layer == "source":
        text, key = UNSAFE_CODEX_CONFIGS["invalid-toml"]
        (Path(env["CODEX_HOME"]) / "config.toml").write_text(text + "\n", encoding="utf-8")
    else:
        system = tmp_path / "system.toml"
        system.write_text(UNSAFE_CODEX_CONFIGS["mcp"][0], encoding="utf-8")
        helper = CHILD_ENV_HELPER.read_text(encoding="utf-8")
        literal = 'Path("/etc/codex/config.toml")'
        assert helper.count(literal) == 1
        test_helper = tmp_path / CHILD_ENV_HELPER.name
        test_helper.write_text(helper.replace(literal, f"Path({str(system)!r})"), encoding="utf-8")
        copied_runner = tmp_path / HELPER.name
        shutil.copy2(HELPER, copied_runner)
        monkeypatch.setattr(__name__ + ".HELPER", copied_runner)
        key = "refuses mcp_servers in /etc/codex/config.toml"
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 3 and key in proc.stderr
        assert _calls(env) == []
        assert marker.read_bytes() == comparison_base
        assert "synthetic" not in proc.stderr
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.parametrize("config", [MANAGED_CODEX_CONFIG, PLANTED_CODEX_CONFIG], ids=["managed", "planted"])
@pytest.mark.parametrize("child_rc", [0, 17], ids=["success", "nonzero"])
def test_review_starts_with_a_filtered_child_codex_home(tmp_path: Path, config: str, child_rc: int) -> None:
    work, env = _fixture(tmp_path)
    source = Path(env["CODEX_HOME"])
    (source / "config.toml").write_text(config, encoding="utf-8")
    (source / "auth.json").write_bytes(AUTH_FIXTURE)
    proc, transcript = _review(work, env, STUB_OBSERVE_PRIVATE_HOME="1", STUB_EXEC_RC=str(child_rc))
    try:
        assert proc.returncode == (3 if child_rc else 0) and "exec" in _calls(env), proc.stdout + proc.stderr
        expected = {"model": "gpt-5.2", "model_reasoning_effort": "medium"}
        assert_private_codex_home(work, source, expected if config == PLANTED_CODEX_CONFIG else {})
        assert REFRESH_CANARY not in proc.stdout + proc.stderr + Path(env["STUB_ARGS"]).read_text(encoding="utf-8")
        if transcript.exists():
            assert REFRESH_CANARY not in transcript.read_text(encoding="utf-8")
        marker = re.search(r"^CODEX_REVIEW_STREAM: (.+)$", proc.stdout, re.M)
        if marker:
            assert REFRESH_CANARY not in Path(marker[1]).read_text(encoding="utf-8")
        assert_filtered_codex_diagnostic(proc.stderr, config == PLANTED_CODEX_CONFIG)
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.parametrize("interruption", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_review_cleans_the_private_home_and_keeps_output_on_signal(
    tmp_path: Path, interruption: signal.Signals,
) -> None:
    work, env = _fixture(tmp_path)
    source = Path(env["CODEX_HOME"])
    (source / "auth.json").write_bytes(AUTH_FIXTURE)
    configure_review_stub(tmp_path / "stub/codex-child", {**env, "STUB_OBSERVE_PRIVATE_HOME": "1", "STUB_BLOCK": "1"})
    proc = subprocess.Popen(["bash", str(HELPER), "--transcript", str(tmp_path / "transcript.md")],
                            cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    ready = tmp_path / "child-home-ready"
    out, err = interrupt_after_child_start(proc, ready, interruption)
    try:
        assert proc.returncode == 128 + interruption and f"CODEX_REVIEW_EXIT={proc.returncode}" in err
        marker = re.search(r"^CODEX_REVIEW_STREAM: (.+)$", out, re.M)
        assert marker, out
        stream = Path(marker[1]).read_text(encoding="utf-8")
        assert "fixture-before-signal" in stream and REFRESH_CANARY not in out + err + stream
        ready.rename(tmp_path / "child-home-observed.json")
        assert_private_codex_home(work, source, {})
    finally:
        _cleanup_stream(out)


@requires_git
@pytest.mark.parametrize("probe", ["--version", "sandbox"])
@pytest.mark.parametrize("interruption", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_review_interrupts_a_stalled_probe_before_copying_auth(
    tmp_path: Path, probe: str, interruption: signal.Signals,
) -> None:
    work, env = _fixture(tmp_path)
    configure_review_stub(tmp_path / "stub/codex-child", {**env, "STUB_STALL_PROBE": probe})
    proc = subprocess.Popen(["bash", str(HELPER), "--transcript", str(tmp_path / "transcript.md")],
                            cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    ready = tmp_path / "stalled-probe-ready"
    out, err = interrupt_after_child_start(proc, ready, interruption)
    assert proc.returncode == 128 + interruption, out + err
    assert re.findall(r"^CODEX_REVIEW_EXIT=\d+$", err, re.M) == [f"CODEX_REVIEW_EXIT={proc.returncode}"]
    assert not (tmp_path / "probe-auth-seen").exists(), "probe had a copied credential"
    probe_home = Path((tmp_path / "stalled-probe-home").read_text(encoding="utf-8").strip())
    assert not probe_home.exists()
    assert "exec" not in _calls(env)


def exited_or_zombie(pid: int) -> bool:
    """A process can disappear even as the kernel opens its stat file (#2195)."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return True
    return raw.rsplit(")", 1)[1].split()[0] == "Z"


@pytest.mark.parametrize("error", [FileNotFoundError, ProcessLookupError, PermissionError])
def test_probe_exit_read_errors(monkeypatch: pytest.MonkeyPatch, error: type[OSError]) -> None:
    read = Mock(side_effect=error)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "exists", Mock(side_effect=AssertionError("racy precheck")))
        patch.setattr(Path, "read_text", read)
        if error is PermissionError:
            with pytest.raises(PermissionError):
                exited_or_zombie(123)
        else:
            assert exited_or_zombie(123)
    read.assert_called_once_with()


@pytest.mark.parametrize(("state", "gone"), [("Z", True), ("S", False)])
def test_probe_exit_requires_zombie_when_present(monkeypatch: pytest.MonkeyPatch, state: str, gone: bool) -> None:
    monkeypatch.setattr(Path, "read_text", lambda path: f"123 (probe ) worker) {state} 1")
    assert exited_or_zombie(123) is gone


@requires_git
@pytest.mark.parametrize("probe", ["--version", "sandbox"])
def test_review_reaps_a_probe_that_ignores_term(tmp_path: Path, probe: str) -> None:
    work, env = _fixture(tmp_path)
    configure_review_stub(tmp_path / "stub/codex-child", {**env, "STUB_STALL_PROBE": probe, "STUB_IGNORE_TERM": "1"})
    proc = subprocess.Popen(["bash", str(HELPER), "--transcript", str(tmp_path / "transcript.md")],
                            cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    ready = tmp_path / "stalled-probe-ready"
    group = None
    try:
        _wait_for_child_ready(proc, ready)
        child_pid = int(ready.read_text())
        probe_group = os.getpgid(child_pid)
        assert probe_group not in {os.getpgrp(), proc.pid}
        group = probe_group
        proc.terminate()
        out, err = proc.communicate(timeout=_CHILD_EXIT_TIMEOUT_SECONDS)
        assert proc.returncode == 143, out + err
        assert re.findall(r"^CODEX_REVIEW_EXIT=\d+$", err, re.M) == ["CODEX_REVIEW_EXIT=143"]
        assert exited_or_zombie(child_pid), "probe that ignored TERM survived"
    finally:
        if group is not None:
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate(timeout=_CHILD_EXIT_TIMEOUT_SECONDS)


@requires_git
@pytest.mark.parametrize("capture", ["stream", "findings"])
def test_review_refuses_when_it_cannot_prepare_its_capture_files(tmp_path: Path, capture: str) -> None:
    work, env = _fixture(tmp_path)
    mktemp = tmp_path / "stub/mktemp"
    mktemp.write_text(
        f'#!/bin/sh\ncase "$*" in *codex-review-{capture}.*) exit 1 ;; esac\nexec /usr/bin/mktemp "$@"\n',
        encoding="utf-8",
    )
    mktemp.chmod(0o755)
    proc, transcript = _review(work, env)
    try:
        assert proc.returncode == 3 and "could not prepare the review capture files" in proc.stderr
        assert "exec" not in _calls(env) and not transcript.exists()
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.skipif(os.geteuid() == 0, reason="requires non-root to observe an unreadable Codex config")
def test_review_refuses_unreadable_codex_config(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    config = Path(env["CODEX_HOME"]) / "config.toml"
    config.write_text('model = "fixture"\n', encoding="utf-8")
    config.chmod(0)
    try:
        proc, _ = _review(work, env)
        assert proc.returncode == 3 and "could not read or parse" in proc.stderr
        assert _calls(env) == []
    finally:
        config.chmod(0o600)
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.parametrize("project_config", [False, True], ids=["clean-worktree", "safe-project-config"])
def test_review_accepts_the_safe_project_config_or_its_absence(tmp_path: Path, project_config: bool) -> None:
    work, env = _fixture(tmp_path)
    if project_config:
        (work / ".codex").mkdir()
        (work / ".codex/config.toml").write_text(
            'model = "fixture"\nmodel_reasoning_effort = "medium"\n', encoding="utf-8",
        )
    else:
        assert not (work / ".codex").exists()
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 0 and "exec" in _calls(env), proc.stdout + proc.stderr
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
@pytest.mark.parametrize("nested", [False, True], ids=["worktree", "nested"])
def test_review_refuses_unsafe_project_config_before_launch(tmp_path: Path, nested: bool) -> None:
    work, env = _fixture(tmp_path)
    cwd = work / "nested" if nested else work
    project = cwd / ".codex"
    project.mkdir(parents=True)
    (project / "config.toml").write_text(UNSAFE_CODEX_CONFIGS["profile-mcp"][0] + "\n", encoding="utf-8")
    proc, _ = _review(work, env, cwd=cwd)
    expected_layer = "nested" if nested else "worktree"
    assert proc.returncode == 3 and f"refuses mcp_servers in {expected_layer}" in proc.stderr
    assert _calls(env) == []


@requires_git
@pytest.mark.parametrize("layer", ["system", "worktree", "nested"])
@pytest.mark.parametrize("key", EXTERNAL_CODEX_CONFIGS)
def test_review_refuses_external_config_families(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                 layer: str, key: str) -> None:
    work, env = _fixture(tmp_path)
    cwd = work / "nested" if layer == "nested" else work
    if layer == "system":
        config = tmp_path / "system.toml"
        helper = CHILD_ENV_HELPER.read_text(encoding="utf-8")
        literal = 'Path("/etc/codex/config.toml")'
        assert helper.count(literal) == 1
        (tmp_path / CHILD_ENV_HELPER.name).write_text(
            helper.replace(literal, f"Path({str(config)!r})"), encoding="utf-8",
        )
        runner = tmp_path / HELPER.name
        shutil.copy2(HELPER, runner)
        monkeypatch.setattr(__name__ + ".HELPER", runner)
        label = "/etc/codex/config.toml"
    else:
        config = cwd / ".codex" / "config.toml"
        config.parent.mkdir(parents=True)
        label = f"{layer} .codex/config.toml"
    config.write_text(EXTERNAL_CODEX_CONFIGS[key] + "\n", encoding="utf-8")
    proc, _ = _review(work, env, cwd=cwd)
    try:
        assert proc.returncode == 3 and f"refuses {key} in {label}" in proc.stderr
        assert "fixture-value" not in proc.stdout + proc.stderr
        assert _calls(env) == []
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
def test_review_removes_read_only_login_without_prompting_on_tty(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    master, slave = pty.openpty()
    try:
        assert os.isatty(slave)
        os.write(master, b"n\n")
        proc, _ = _review(work, env, stdin=slave, STUB_OBSERVE_PRIVATE_HOME="1")
    finally:
        os.close(slave)
        os.close(master)
    observed = json.loads((tmp_path / "child-home-observed.json").read_text(encoding="utf-8"))
    private = Path(observed["path"]).parent
    assert private.name.startswith("codex-review-home.") and observed["auth_mode"] == 0o400
    try:
        assert proc.returncode == 0 and not private.exists(), proc.stdout + proc.stderr
    finally:
        _cleanup_stream(proc.stdout)
        if private.exists():
            shutil.rmtree(private)


@requires_git
def test_review_names_the_missing_toml_parser_before_launch(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    parser = tmp_path / "stub" / "python3"
    parser.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    parser.chmod(0o755)
    proc, _ = _review(work, env)
    try:
        assert proc.returncode == 3 and "Python 3.11 or later (tomllib)" in proc.stderr
        assert not _calls(env)
    finally:
        _cleanup_stream(proc.stdout)


@requires_git
def test_invalid_review_mode_is_refused_before_any_codex_process(tmp_path: Path) -> None:
    work, env = _fixture(tmp_path)
    env["CODEX_REVIEW_SANDBOX"] = "workspace-write"
    assert env["CODEX_REVIEW_SANDBOX"] not in {"read-only", "danger-full-access"}
    proc, transcript = _review(work, env)
    assert proc.returncode == 3
    assert "CODEX_REVIEW: unavailable (CODEX_REVIEW_SANDBOX=" in proc.stderr
    assert _calls(env) == []
    assert not transcript.exists()


def test_wait_for_child_ready_distinguishes_early_exit_from_stall(tmp_path: Path) -> None:
    assert _CHILD_READY_TIMEOUT_SECONDS < _STUB_BLOCK_SLEEP_SECONDS
    assert CODEX_STUB.count(f"sleep {_STUB_BLOCK_SLEEP_SECONDS}") == 2
    early = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stderr.write('boom-before-ready\\n'); raise SystemExit(7)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    with pytest.raises(AssertionError, match=r"child exited \(rc=7\) before becoming ready.*boom-before-ready"):
        _wait_for_child_ready(early, tmp_path / "missing-early", timeout=5.0, poll_interval=0.01)

    stalled = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        with pytest.raises(
            AssertionError, match=r"child never became ready within 0\.1s \(never-created\) while still running",
        ):
            _wait_for_child_ready(stalled, tmp_path / "never-created", timeout=0.1, poll_interval=0.01)
    finally:
        stalled.kill()
        stalled.communicate(timeout=5)
