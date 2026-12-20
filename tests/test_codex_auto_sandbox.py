"""Exercise the managed Codex entrypoint used by both /codex:auto lanes."""

from __future__ import annotations

import json
import os
import pty
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import printable
from zipfile import ZipFile

import pytest
from markdown_it import MarkdownIt

from tests.isolated_env import ISOLATED_PATH, stage_python3
from tests.test_codex_review_run import (
    AUTH_FIXTURE,
    CODEX_HOME_OBSERVER,
    EXTERNAL_CODEX_CONFIGS,
    MANAGED_CODEX_CONFIG,
    PLANTED_CODEX_CONFIG,
    REFRESH_CANARY,
    UNSAFE_CODEX_CONFIGS,
    assert_filtered_codex_diagnostic,
    assert_private_codex_home,
    fixture_codex_home,
    interrupt_after_child_start,
)

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ROOT / ".claude/commands/codex"
RUNNER = ROOT / "scripts" / "codex-auto-run.sh"
CHILD_ENV_HELPER = RUNNER.with_name("codex-child-env.sh")
# Keep the established exec boundary. The single-letter alias needs shell
# delimiters so references such as "codex e-mail" and "codex e.g." stay prose.
INLINE_CODEX_EXEC = re.compile(
    r"""(?<![\w.-])codex\s+(?:(?:-c|--config)[\s=]+(?:"[^"]*"|'[^']*'|\S+)\s+)*"""
    r"(?:exec\b|e(?=[\s;&|<>()]|$))"
)
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="requires git")


def _check_document(document: str, helper: str, count: int) -> None:
    tokens = MarkdownIt("commonmark").parse(document)
    blocks = [token.content for token in tokens if token.type in {"fence", "code_block"}]
    spans = [
        child.content for token in tokens for child in (token.children or [])
        if child.type == "code_inline"
    ]
    for code in (*blocks, *spans):
        joined = code.replace("\\\n", " ")
        assert not INLINE_CODEX_EXEC.search(joined), "inline Codex execution"
    installed = f"~/.claude/scripts/{helper} "
    commands = (line for block in blocks for line in block.splitlines())
    assert sum(line.startswith(installed) for line in commands) == count


@pytest.mark.parametrize(("doc", "helper", "count"), [
    ("auto", "codex-auto-run.sh", 2), ("code_review", "codex-review-run.sh", 1),
])
def test_documents_use_managed_entrypoints(doc: str, helper: str, count: int) -> None:
    document = (COMMANDS / f"{doc}.md").read_text(encoding="utf-8")
    _check_document(document, helper, count)


def _check_auto_permissions(document: str) -> None:
    declaration = next(line for line in document.splitlines() if line.startswith("allowed-tools:"))
    bash_rules = re.findall(r"Bash\(([^)]+)\)", declaration)
    assert [rule for rule in bash_rules if "codex-auto-run.sh" in rule] == [
        "~/.claude/scripts/codex-auto-run.sh:*",
    ]
    assert not any(re.match(r"(?:\S*/)?codex(?=[:\s]|$)", rule) for rule in bash_rules)
    assert "/opt/claude-power-pack/scripts/codex-auto-run.sh" in document


def test_auto_command_names_only_the_installed_runner_in_direct_codex_rules() -> None:
    """Check direct rules alongside broad Bash(python3:*) and Bash(PYTHONPATH=*) rules.

    The runner receives CODEX_AUTO_SANDBOX from the caller and cannot distinguish
    a session-provisioned value from a command-local override.
    """
    _check_auto_permissions((COMMANDS / "auto.md").read_text(encoding="utf-8"))


@pytest.mark.parametrize("rule", ["Bash(scripts/codex-auto-run.sh:*)", "Bash(codex:*)"])
def test_auto_permissions_reject_a_planted_rule(rule: str) -> None:
    document = (COMMANDS / "auto.md").read_text(encoding="utf-8")
    assert rule not in document
    with pytest.raises(AssertionError):
        _check_auto_permissions(document.replace("allowed-tools: ", f"allowed-tools: {rule}, ", 1))


@pytest.mark.parametrize("doc", ["auto", "code_review"])
@pytest.mark.parametrize("snippet", [
    "\n\n```bash\n{command}\n```\n",
    "\n\n```\n{command}\n```\n",
    "\n\n```zsh\n{command}\n```\n",
    "\n\n```console\n$ {command}\n```\n",
    "\n\n    {command}\n",
    "\n\nRun `{command}`.\n",
], ids=["bash-fence", "unlabeled-fence", "zsh-fence", "console-fence", "indent", "inline-span"])
def test_inline_codex_execution_is_detected(doc: str, snippet: str) -> None:
    helper, count = ("codex-auto-run.sh", 2) if doc == "auto" else ("codex-review-run.sh", 1)
    document = (COMMANDS / f"{doc}.md").read_text(encoding="utf-8")
    command = "codex exec --sandbox workspace-write fixture"
    assert command not in document
    _check_document(document, helper, count)
    # The heading ends any final list in the shipped document so the
    # indented example is parsed as code, not a continuation of that list.
    planted = document + "\n\n## Detector fixture\n" + snippet.format(command=command)
    with pytest.raises(AssertionError, match="inline Codex execution"):
        _check_document(planted, helper, count)


def test_continued_codex_command_is_detected() -> None:
    document = (COMMANDS / "auto.md").read_text(encoding="utf-8")
    snippet = "\n\n~~~zsh\ncodex \\\n  exec --sandbox workspace-write fixture\n~~~\n"
    assert snippet not in document
    with pytest.raises(AssertionError, match="inline Codex execution"):
        _check_document(document + snippet, "codex-auto-run.sh", 2)


@pytest.mark.parametrize("command", [
    "codex e --sandbox workspace-write fixture",
    "codex -c k=v exec --sandbox workspace-write fixture",
], ids=["exec-alias", "global-config"])
def test_inline_codex_execution_accepts_no_command_alias_or_global_config(command: str) -> None:
    document = (COMMANDS / "auto.md").read_text(encoding="utf-8")
    assert command not in document
    with pytest.raises(AssertionError, match="inline Codex execution"):
        _check_document(f"{document}\n\nRun `{command}`.\n", "codex-auto-run.sh", 2)


@pytest.mark.parametrize("character", printable, ids=repr)
def test_inline_codex_exec_preserves_the_prior_word_boundary(character: str) -> None:
    command = f"codex exec{character}x"
    prior = bool(re.search(r"(?<![\w.-])codex\s+exec\b", command))
    assert bool(INLINE_CODEX_EXEC.search(command)) == prior


@pytest.mark.parametrize("suffix", ["", " x", "\tx", "\nx", ";x", "&x", "|x", "<x", ">x", "(x", ")x"], ids=repr)
def test_inline_codex_alias_accepts_shell_delimiters(suffix: str) -> None:
    assert INLINE_CODEX_EXEC.search(f"codex e{suffix}")


@pytest.mark.parametrize("prose", ["codex e-mail", "codex e.g.", "codex e,"])
def test_inline_codex_alias_ignores_prose(prose: str) -> None:
    assert not INLINE_CODEX_EXEC.search(prose)


def test_managed_call_population_discriminates_unrelated_and_missing_commands() -> None:
    document = (COMMANDS / "auto.md").read_text(encoding="utf-8")
    unrelated = "\n\n```bash\nprintf '%s\\n' workspace-write\n```\n"
    _check_document(document + unrelated, "codex-auto-run.sh", 2)
    removed = document.replace("~/.claude/scripts/codex-auto-run.sh /path/to/worktree", "true /path/to/worktree")
    assert removed != document
    with pytest.raises(AssertionError):
        _check_document(removed, "codex-auto-run.sh", 2)


@pytest.fixture
def auto_run(tmp_path: Path):
    checkout = tmp_path / "work"
    checkout.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stage_python3(bin_dir)
    home = tmp_path / "home"
    home.mkdir()
    codex_home = fixture_codex_home(tmp_path / "codex-home")
    env = {
        "PATH": f"{bin_dir}:{ISOLATED_PATH}",  # negative-fixture: allow PATH selects the stubs and Git
        "HOME": str(home),
        "CODEX_HOME": str(codex_home),
        "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.test",
        "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.test",
    }
    subprocess.run(["git", "init", "-q"], cwd=checkout, env=env, check=True)
    subprocess.run(["git", "commit", "--allow-empty", "-qm", "fixture"], cwd=checkout, env=env, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, env=env, text=True).strip()
    prompt = tmp_path / "prompt"
    prompt.write_text("--sandbox danger-full-access\nfixture prompt\n", encoding="utf-8")
    runner = bin_dir / RUNNER.name
    shutil.copy2(RUNNER, runner)
    shutil.copy2(CHILD_ENV_HELPER, bin_dir)
    guard = bin_dir / "flow-worktree-guard.sh"
    guard.write_text(
        '#!/bin/sh\n[ "$1" = --strict ] && [ -s .git/delegated-pre-exec-head ] && [ -f trace ] || exit 91\n'
        'echo guard >> trace\nexit "${STUB_GUARD_RC:-0}"\n', encoding="utf-8",
    )
    codex = bin_dir / "codex"
    child = bin_dir / "codex-child"
    codex.write_text(
        f'#!{sys.executable} -I\n'
        'import os\nimport sys\nfrom pathlib import Path\n'
        'Path("env-names").write_text("\\n".join(sorted(os.environ)), encoding="utf-8")\n'
        'child = str(Path(__file__).with_name("codex-child"))\n'
        'os.execv(child, [child, *sys.argv[1:]])\n',
        encoding="utf-8",
    )
    (bin_dir / "observe-private-home.py").write_text(CODEX_HOME_OBSERVER, encoding="utf-8")
    child.write_text(
        '#!/bin/bash\n'
        'for key in "${!GIT_CONFIG_KEY_@}"; do\n'
        '  [[ ${!key} != *SYNTHETIC* ]] || echo scoped-key-canary > exposed-config-key\n'
        'done\n'
        '. "${0%/*}/auto-stub-config"\nprintf "%s\\n" "$@" > argv\n'
        'test -s .git/delegated-pre-exec-head && ! read -r unexpected || exit 92\n'
        'echo child > trace\n'
        'if [ "$STUB_OBSERVE_PRIVATE_HOME" = 1 ]; then\n'
        '  python3 -I "${0%/*}/observe-private-home.py" || exit 99\n'
        'fi\n'
        'if [ "$STUB_TRANSPORT" = 1 ]; then\n'
        '  test -r "$CODEX_HOME/auth.json" || exit 93\n'
        '  git status --porcelain > local-status && git diff --quiet HEAD && '
        'git commit --allow-empty -qm fixture-child || exit 94\n'
        '  make --version > tool-make || exit 95\n'
        '  {\n'
        '    [ -z "$(git config --get remote.origin.proxy)" ] || echo remote-proxy\n'
        '    [ -z "$(git config --get remote.origin.proxyauthmethod)" ] || echo remote-proxy-auth\n'
        '  } > git-transport-names\n'
        '  git push origin HEAD:refs/heads/fixture > push-out 2>&1\n'
        '  echo "$?" > push-rc\n'
        '  gh pr create > pr-out 2>&1\n'
        '  echo "$?" > pr-rc\n'
        'fi\n'
        'if [ "$STUB_OFFLINE_UV" = 1 ]; then\n'
        '  uv run --offline --frozen --no-python-downloads python '
        '-c "import cpp_offline_fixture; print(cpp_offline_fixture.MARKER)" > uv-out 2> uv-err\n'
        '  echo "$?" > uv-rc\n'
        'fi\n'
        'if [ -n "$STUB_JSONL" ]; then cat "$STUB_JSONL"; else echo jsonl-output; fi\n'
        'if [ -n "$STUB_STDERR" ]; then cat "$STUB_STDERR" >&2; '
        'elif [ -z "$STUB_JSONL" ]; then echo error-output >&2; fi\n'
        'if [ "$STUB_BLOCK" = 1 ]; then\n'
        '  echo "$$" > ../fixture-child-pid\n'
        '  mv ../child-home-observed.json ../child-home-ready\n'
        '  exec sleep 60\n'
        'fi\n'
        'exit "${STUB_CHILD_RC:-0}"\n',
        encoding="utf-8",
    )
    forge = bin_dir / "gh"
    forge.write_text(
        '#!/bin/sh\n[ "$*" = "pr create" ] || exit 91\n'
        '[ -z "$GH_TOKEN$GITHUB_TOKEN$SSH_AUTH_SOCK" ] || exit 92\n'
        '[ ! -e "${GH_CONFIG_DIR:-$HOME/.config/gh}/hosts.yml" ] || exit 93\n'
        'echo fixture-no-forge-credential >&2\nexit 1\n', encoding="utf-8",
    )
    for path in (guard, codex, child, forge):
        path.chmod(0o755)
    # A fixture-owned numeric ID keeps concurrent invocations' logs distinct.
    issue = str(uuid.uuid4().int)
    initial = Path(f"/tmp/codex-output-{issue}.jsonl")
    retry = Path(f"/tmp/codex-fix-{issue}-1.jsonl")

    def invoke(*extra: str, mode: str | None = None, guard_rc: int = 0, child_rc: int = 0,
               jsonl: str = "", stderr_file: str = "", overrides: dict[str, str] | None = None,
               exercise_transport: bool = False, exercise_offline_uv: bool = False,
               observe_private_home: bool = False, block: bool = False, stdin: int | None = None):
        (bin_dir / "auto-stub-config").write_text(
            f"STUB_CHILD_RC={child_rc}\nSTUB_JSONL={shlex.quote(jsonl)}\n"
            f"STUB_STDERR={shlex.quote(stderr_file)}\n"
            f"STUB_TRANSPORT={int(exercise_transport)}\nSTUB_OFFLINE_UV={int(exercise_offline_uv)}\n"
            f"STUB_OBSERVE_PRIVATE_HOME={int(observe_private_home)}\nSTUB_BLOCK={int(block)}\n",
            encoding="utf-8",
        )
        child_env = {**env, **(overrides or {}), "STUB_GUARD_RC": str(guard_rc)}
        if mode is not None:
            child_env["CODEX_AUTO_SANDBOX"] = mode
        argv = [str(runner), str(checkout), str(prompt), issue, *extra]
        if block:
            return subprocess.Popen(argv, cwd=tmp_path, env=child_env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        return subprocess.run(argv, cwd=tmp_path, env=child_env, stdin=stdin,
                              input="parent stdin must not reach Codex\n" if stdin is None else None,
                              capture_output=True, text=True, timeout=10)

    yield checkout, head, initial, retry, invoke
    for path in (initial, initial.with_suffix(".jsonl.stderr"), retry, retry.with_suffix(".jsonl.stderr")):
        path.unlink(missing_ok=True)
    for path in (initial, retry):
        path.with_name(f".{path.name}.launch.lock").unlink(missing_ok=True)


@pytest.fixture
def authentication_challenge():
    attempts: list[bool] = []

    class Challenge(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            attempts.append("Authorization" in self.headers)
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="fixture"')
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Challenge) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/fixture.git", attempts
        finally:
            server.shutdown()
            worker.join()


PLANTED_CREDENTIALS = (
    "GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK", "KYLE_MCP_TOKEN", "KYLE_BOOT_TOKEN",
    "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN",
    "GEMINI_API_KEY", "AWS_ACCESS_KEY_ID",
    "GOOGLE_APPLICATION_CREDENTIALS", "AZURE_CLIENT_SECRET", "HTTP_PROXY", "HTTPS_PROXY",
    "ALL_PROXY", "http_proxy", "https_proxy", "FOO_TOKEN",
)


def _assert_implementation_env_names(checkout: Path, git_entries: int) -> None:
    allowed = {
        "PATH", "HOME", "CODEX_HOME", "CODEX_AUTO_SANDBOX", "LANG", "LC_ALL",
        "GH_CONFIG_DIR", "GH_PROMPT_DISABLED", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL",
        "GIT_TERMINAL_PROMPT", "GIT_ASKPASS", "GIT_SSH_COMMAND", "GIT_CONFIG_COUNT",
        "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
        "TERM", "TMPDIR", "UV_CACHE_DIR",
    }
    for index in range(git_entries):
        allowed.update((f"GIT_CONFIG_KEY_{index}", f"GIT_CONFIG_VALUE_{index}"))
    seen = set((checkout / "env-names").read_text(encoding="utf-8").splitlines())
    assert set(PLANTED_CREDENTIALS).isdisjoint(seen), "caller credentials reached Codex"
    assert seen == allowed, "implementation child received unexpected environment names"


@requires_git
@pytest.mark.skipif(shutil.which("make") is None, reason="requires Make for the tool capability control")
@pytest.mark.parametrize("managed", [False, True], ids=["host", "managed"])
@pytest.mark.parametrize("retry", [False, True], ids=["initial", "retry"])
def test_implementation_child_uses_only_allowed_environment(auto_run, authentication_challenge,
                                                      managed: bool, retry: bool) -> None:
    checkout, _, _, _, invoke = auto_run
    home = checkout.parent / "home"
    codex_home = checkout.parent / "codex-home"
    if not managed:
        codex_home.rename(home / ".codex")
        codex_home = home / ".codex"
    else:
        keeper_auth = checkout.parent / "fixture-keeper-auth.json"
        (codex_home / "auth.json").rename(keeper_auth)
        (codex_home / "auth.json").symlink_to(keeper_auth)
    scratch = checkout.parent / "scratch"
    scratch.mkdir()
    (home / ".config" / "gh").mkdir(parents=True)
    (home / ".config" / "gh" / "hosts.yml").write_text("fixture forge login", encoding="utf-8")
    remote, attempts = authentication_challenge
    subprocess.run(["git", "remote", "add", "origin", remote], cwd=checkout, check=True)
    subprocess.run(
        ["git", "config", "--local", "--add", f"http.{remote}.extraheader", "Authorization: fixture"],
        cwd=checkout, check=True,
    )
    if retry:
        assert invoke(overrides={"CODEX_HOME": str(codex_home)}).returncode == 0
    seeds = dict.fromkeys(PLANTED_CREDENTIALS, "synthetic-fixture")
    seeds.update({key: "http://127.0.0.1:1" for key in seeds if key.lower().endswith("_proxy")})
    proc = invoke(
        *(("1",) if retry else ()), mode="danger-full-access" if managed else None,
        overrides={**seeds, "CODEX_HOME": str(codex_home), "TMPDIR": str(scratch), "TERM": "dumb",
                   "UV_CACHE_DIR": str(scratch / "uv-cache")},
        exercise_transport=True,
    )
    assert proc.returncode == 0 and "codex exited 0;" in proc.stdout, proc.stdout + proc.stderr
    _assert_implementation_env_names(checkout, git_entries=4)
    subject = subprocess.check_output(["git", "log", "-1", "--format=%s"], cwd=checkout, text=True)
    assert subject.strip() == "fixture-child"
    assert (checkout / "tool-make").read_text(encoding="utf-8").startswith("GNU Make")
    assert (checkout / "push-rc").read_text(encoding="utf-8").strip() != "0"
    assert attempts == [False]
    assert (checkout / "pr-rc").read_text(encoding="utf-8").strip() == "1"
    assert "fixture-no-forge-credential" in (checkout / "pr-out").read_text(encoding="utf-8")


@requires_git
def test_implementation_env_control_detects_inheriting_the_caller(auto_run) -> None:
    checkout, _, _, _, invoke = auto_run
    helper = checkout.parent / "bin" / CHILD_ENV_HELPER.name
    source = helper.read_text(encoding="utf-8")
    assert source.count("env=environment") == 1
    helper.write_text(source.replace("env=environment", "env=None"), encoding="utf-8")
    scratch = checkout.parent / "scratch"
    scratch.mkdir()
    proc = invoke(overrides={
        "CLAUDE_CODE_OAUTH_TOKEN": "synthetic-claude-oauth",
        "ANTHROPIC_AUTH_TOKEN": "synthetic-anthropic-auth",
        "TMPDIR": str(scratch), "TERM": "dumb", "UV_CACHE_DIR": str(scratch / "uv-cache"),
    })
    assert proc.returncode == 0, proc.stdout + proc.stderr
    with pytest.raises(AssertionError, match="caller credentials reached Codex"):
        _assert_implementation_env_names(checkout, git_entries=3)


@requires_git
@pytest.mark.skipif(shutil.which("make") is None, reason="requires Make for the tool capability control")
def test_implementation_neutralizes_the_named_remote_proxy(auto_run, authentication_challenge) -> None:
    checkout, _, _, _, invoke = auto_run
    remote, attempts = authentication_challenge
    subprocess.run(["git", "remote", "add", "origin", remote], cwd=checkout, check=True)
    for key, value in {"proxy": "http://127.0.0.1:1", "proxyauthmethod": "basic"}.items():
        subprocess.run(["git", "config", f"remote.origin.{key}", value], cwd=checkout, check=True)
    proc = invoke(exercise_transport=True)
    names = (checkout / "git-transport-names").read_text(encoding="utf-8").splitlines()
    assert not names, f"caller remote proxy settings remained active: {names}"
    assert proc.returncode == 0 and "codex exited 0;" in proc.stdout, proc.stdout + proc.stderr
    assert (checkout / "push-rc").read_text(encoding="utf-8").strip() != "0"
    assert attempts == [False]


@requires_git
@pytest.mark.skipif(shutil.which("make") is None, reason="requires Make for the tool capability control")
def test_implementation_preserves_distinct_git_identities(auto_run, authentication_challenge) -> None:
    checkout, _, _, _, invoke = auto_run
    remote, _ = authentication_challenge
    subprocess.run(["git", "remote", "add", "origin", remote], cwd=checkout, check=True)
    for key, value in {"user.name": "Configured", "user.email": "configured@example.test"}.items():
        subprocess.run(["git", "config", key, value], cwd=checkout, check=True)
    selected = {
        "GIT_AUTHOR_NAME": "Fixture Author", "GIT_AUTHOR_EMAIL": "author@example.test",
        "GIT_COMMITTER_NAME": "Fixture Committer", "GIT_COMMITTER_EMAIL": "committer@example.test",
    }
    proc = invoke(overrides=selected, exercise_transport=True)
    assert proc.returncode == 0 and "codex exited 0;" in proc.stdout, proc.stdout + proc.stderr
    identities = subprocess.check_output(
        ["git", "log", "-1", "--format=%an%n%ae%n%cn%n%ce"], cwd=checkout, text=True,
    ).splitlines()
    assert identities == list(selected.values())


@requires_git
@pytest.mark.skipif(shutil.which("uv") is None, reason="requires uv for offline cache qualification")
def test_implementation_reuses_the_callers_warmed_uv_cache(auto_run, tmp_path: Path) -> None:
    checkout, _, _, _, invoke = auto_run
    uv = shutil.which("uv")
    assert uv is not None
    (checkout.parent / "bin" / "uv").symlink_to(uv)
    index = tmp_path / "index"
    package_index = index / "simple" / "cpp-offline-fixture"
    package_index.mkdir(parents=True)
    wheel_name = "cpp_offline_fixture-0.1.0-py3-none-any.whl"
    metadata = "cpp_offline_fixture-0.1.0.dist-info"
    members = {
        "cpp_offline_fixture.py": 'MARKER = "cached-wheel"\n',
        f"{metadata}/METADATA": "Metadata-Version: 2.1\nName: cpp-offline-fixture\nVersion: 0.1.0\n",
        f"{metadata}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    with ZipFile(package_index / wheel_name, "w") as wheel:
        for name, content in members.items():
            wheel.writestr(name, content)
        record = f"{metadata}/RECORD"
        wheel.writestr(record, "".join(f"{name},,\n" for name in [*members, record]))
    (package_index / "index.html").write_text(f'<a href="{wheel_name}">{wheel_name}</a>\n', encoding="utf-8")
    caller_cache = tmp_path / "caller-cache"
    env = {"PATH": f"{Path(uv).parent}:{ISOLATED_PATH}",
           "HOME": str(tmp_path / "home"), "XDG_CACHE_HOME": str(caller_cache)}
    assert shutil.which("uv", path=env["PATH"]) == uv, "cache warming must use the same uv as the runner"
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=index)) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            (checkout / "pyproject.toml").write_text(
                '[project]\nname = "cache-fixture"\nversion = "0.1.0"\nrequires-python = ">=3.8"\n'
                'dependencies = ["cpp-offline-fixture==0.1.0"]\n\n[[tool.uv.index]]\n'
                f'url = "http://127.0.0.1:{server.server_port}/simple"\ndefault = true\n',
                encoding="utf-8",
            )
            warmed = subprocess.run(["uv", "sync", "--no-python-downloads", "--python", sys.executable],
                                    cwd=checkout, env=env, capture_output=True, text=True, timeout=15)
            assert warmed.returncode == 0, warmed.stderr
        finally:
            server.shutdown()
            worker.join()
    shutil.rmtree(checkout / ".venv")
    assert not (checkout / ".venv").exists() and (checkout / "uv.lock").is_file()
    proc = invoke(overrides={"XDG_CACHE_HOME": str(caller_cache), "UV_OFFLINE": "1"},
                  exercise_offline_uv=True)
    assert proc.returncode == 0, proc.stderr
    assert (checkout / "uv-rc").read_text(encoding="utf-8").strip() == "0", (
        checkout / "uv-err"
    ).read_text(encoding="utf-8")
    assert (checkout / "uv-out").read_text(encoding="utf-8").strip() == "cached-wheel"


@requires_git
@pytest.mark.parametrize("shape", ["unset", "missing-dir", "missing-auth", "empty-auth", "non-file-auth", "dangling",
                                   "invalid"])
def test_implementation_refuses_unusable_codex_login(auto_run, shape: str) -> None:
    checkout, _, initial, _, invoke = auto_run
    home = checkout.parent / "codex-home"
    if shape == "unset":
        override = ""
    elif shape == "missing-dir":
        override = str(home / "missing")
    else:
        override = str(home)
        auth = home / "auth.json"
        auth.unlink()
        if shape == "empty-auth":
            auth.touch()
        elif shape == "non-file-auth":
            auth.mkdir()
        elif shape == "dangling":
            auth.symlink_to(home / "absent-auth.json")
        elif shape == "invalid":
            auth.write_text("{", encoding="utf-8")
    proc = invoke(overrides={"CODEX_HOME": override})
    assert proc.returncode == 1 and "CODEX_HOME" in proc.stderr
    assert not (checkout / "argv").exists() and not initial.exists()


@requires_git
@pytest.mark.skipif(os.geteuid() == 0, reason="requires non-root to observe an unreadable login")
def test_implementation_refuses_unreadable_source_auth(auto_run) -> None:
    checkout, _, initial, _, invoke = auto_run
    auth = checkout.parent / "codex-home/auth.json"
    auth.chmod(0)
    proc = invoke()
    assert proc.returncode == 1 and "CODEX_HOME/auth.json" in proc.stderr
    assert not initial.exists()


@requires_git
def test_implementation_requires_the_original_sessions_directory(auto_run) -> None:
    checkout, _, initial, _, invoke = auto_run
    sessions = checkout.parent / "codex-home/sessions"
    sessions.rmdir()
    proc = invoke()
    assert proc.returncode == 1 and "CODEX_HOME/sessions" in proc.stderr
    assert not initial.exists() and not sessions.exists()


@requires_git
@pytest.mark.parametrize("retry", [False, True], ids=["initial", "retry"])
def test_implementation_stops_before_launch_for_invalid_source_config(auto_run, retry: bool) -> None:
    checkout, _, initial, retry_log, invoke = auto_run
    if retry:
        assert invoke().returncode == 0
        (checkout / "argv").unlink()
    text, key = UNSAFE_CODEX_CONFIGS["invalid-toml"]
    (checkout.parent / "codex-home/config.toml").write_text(text + "\n", encoding="utf-8")
    proc = invoke(*(("1",) if retry else ()))
    assert proc.returncode == 1 and key in proc.stderr
    assert not (checkout / "argv").exists() and not (retry_log if retry else initial).exists()
    assert "synthetic" not in proc.stderr


@requires_git
@pytest.mark.parametrize("retry", [False, True], ids=["initial", "retry"])
@pytest.mark.parametrize("refusal", ["user-toml", "unreadable-auth", "system-mcp"])
def test_refused_implementation_preserves_the_previous_comparison_base(auto_run, retry: bool, refusal: str) -> None:
    checkout, before, initial, retry_log, invoke = auto_run
    assert invoke().returncode == 0
    marker = checkout / ".git/delegated-pre-exec-head"
    saved_base = marker.read_bytes()
    saved_stream = initial.read_bytes()
    assert saved_base == (before + "\n").encode()
    subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test",
                    "commit", "--allow-empty", "-qm", "candidate"], cwd=checkout, check=True)
    assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip() != before
    (checkout / "trace").unlink()
    source = checkout.parent / "codex-home"
    if refusal == "user-toml":
        (source / "config.toml").write_text("[broken", encoding="utf-8")
        diagnostic = "CODEX_HOME/config.toml"
    elif refusal == "unreadable-auth":
        if os.geteuid() == 0:
            pytest.skip("requires non-root to observe an unreadable login")
        (source / "auth.json").chmod(0)
        diagnostic = "CODEX_HOME/auth.json"
    else:
        system = checkout.parent / "system.toml"
        system.write_text(UNSAFE_CODEX_CONFIGS["mcp"][0], encoding="utf-8")
        helper = checkout.parent / "bin/codex-child-env.sh"
        original = helper.read_text(encoding="utf-8")
        literal = 'Path("/etc/codex/config.toml")'
        assert original.count(literal) == 1
        helper.write_text(original.replace(literal, f"Path({str(system)!r})"), encoding="utf-8")
        diagnostic = "refuses mcp_servers in /etc/codex/config.toml"
    proc = invoke(*(("1",) if retry else ()))
    assert proc.returncode == 1 and diagnostic in proc.stderr
    assert marker.read_bytes() == saved_base
    assert initial.read_bytes() == saved_stream and not retry_log.exists()
    assert not (checkout / "trace").exists()


@requires_git
@pytest.mark.parametrize("retry", [False, True], ids=["initial", "retry"])
@pytest.mark.parametrize("obstacle", ["read-only-stream", "directory", "read-only-parent", "unlaunchable", "full"])
def test_output_refusal_preserves_the_old_base_and_capture(auto_run, retry: bool, obstacle: str) -> None:
    if os.geteuid() == 0 and obstacle.startswith("read-only"):
        pytest.skip("requires non-root to observe an unwritable output path")
    checkout, _, initial, retry_log, invoke = auto_run
    assert invoke().returncode == 0
    if retry:
        assert invoke("1").returncode == 0
    marker = checkout / ".git/delegated-pre-exec-head"
    saved_base = marker.read_bytes()
    subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.test",
                    "commit", "--allow-empty", "-qm", "candidate"], cwd=checkout, check=True)
    (checkout / "trace").unlink()
    selected = retry_log if retry else initial
    stderr = selected.with_suffix(".jsonl.stderr")
    if obstacle == "read-only-parent":
        parent = checkout.parent / "captures"
        parent.mkdir()
        for captured in {selected, stderr}:
            (parent / captured.name).write_bytes(captured.read_bytes())
        runner = checkout.parent / "bin" / RUNNER.name
        text = runner.read_text(encoding="utf-8")
        assert text.count('output="/tmp/codex-') == 2
        runner.write_text(text.replace('output="/tmp/codex-', f'output="{parent}/codex-'), encoding="utf-8")
        selected, stderr = parent / selected.name, parent / stderr.name
        parent.chmod(0o555)
    elif obstacle == "directory":
        stderr.unlink()
        stderr.mkdir()
    elif obstacle == "unlaunchable":
        (checkout.parent / "bin/codex").write_text("#!/no-such-fixture-interpreter\n", encoding="utf-8")
        original_base = checkout.parent / "old-base"
        original_base.write_bytes(saved_base)
        marker.unlink()
        marker.symlink_to(original_base)
    elif obstacle == "full":
        helper = checkout.parent / "bin/codex-child-env.sh"
        text = helper.read_text(encoding="utf-8")
        publish = "                os.replace(pending, target)\n"
        target = 'target.name.endswith(".stderr")' if retry else 'target.name == "delegated-pre-exec-head"'
        assert text.count(publish) == 1
        fail = f"                if {target}:\n                    import errno\n"
        fail += '                    raise OSError(errno.ENOSPC, "synthetic full filesystem")\n'
        helper.write_text(text.replace(publish, fail + publish), encoding="utf-8")
    else:
        stderr.chmod(0o400)
    before = {path: path.read_bytes() if path.is_file() else None for path in {selected, stderr}}
    try:
        proc = invoke(*(("1",) if retry else ()))
        assert marker.read_bytes() == saved_base
        if obstacle == "unlaunchable":
            assert marker.is_symlink() and original_base.read_bytes() == saved_base
        assert {path: path.read_bytes() if path.is_file() else None for path in before} == before
        assert not (checkout / "trace").exists()
        assert proc.returncode == 1, proc.stdout + proc.stderr
    finally:
        if obstacle == "directory":
            stderr.rmdir()
        elif obstacle == "read-only-parent":
            selected.parent.chmod(0o700)
        elif obstacle == "read-only-stream":
            stderr.chmod(0o600)


@pytest.fixture
def launch_transaction(tmp_path: Path):
    helper = CHILD_ENV_HELPER.read_text(encoding="utf-8")
    section = helper.split("codex_launch_implementation() {\n", 1)[1]
    source = section.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    capture = tmp_path / "stream.jsonl"
    gitdir = tmp_path / "git"
    gitdir.mkdir()
    base = gitdir / "delegated-pre-exec-head"
    capture.write_text("prior-stream\n", encoding="utf-8")
    capture.chmod(0o640)
    base.write_text("prior-head\n", encoding="utf-8")

    def start(name: str, script: str = source, *, sweep: bool = False, child: list[str] | None = None,
              pass_fds: tuple[int, ...] = ()):
        args = [str(capture), str(capture), str(base), name, str(tmp_path / f"result-{name}")]
        if "journal_path, worktree_lock" in source:
            args.extend((str(tmp_path / f"journal-{name}"), str(gitdir / ".delegated-launch.lock")))
        args.append("0")
        args.extend(child or [sys.executable, "-c", f"print('stream-{name}')"])
        if sweep:
            command = ["bash", "-c", '. "$1"; shift; codex_launch_implementation "$@"', "probe",
                       str(CHILD_ENV_HELPER), str(tmp_path / "source"), str(tmp_path / "work"), str(tmp_path),
                       str(gitdir), *args]
        else:
            path = tmp_path / f"launch-{name}.py"
            path.write_text(script, encoding="utf-8")
            command = [sys.executable, str(path), *args]
        return subprocess.Popen(command, cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True, pass_fds=pass_fds)

    return source, capture, base, start


def _wait_for_launch_fixture(proc: subprocess.Popen[str], ready: Path) -> None:
    deadline = time.monotonic() + 8
    while not ready.exists() and proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ready.exists(), "the transaction fixture did not reach its synchronization point"


@pytest.mark.parametrize("entry", ["private_home", "launch_implementation"])
def test_child_environment_refuses_missing_python_before_staging(launch_transaction, tmp_path: Path,
                                                                 entry: str) -> None:
    _, capture, base, _ = launch_transaction
    source = tmp_path / "source"
    work = tmp_path / "work"
    tools = tmp_path / "no-python"
    runtime = tmp_path / "runtime"
    temporary = tmp_path / "temporary"
    for path in (source, work, tools, runtime, temporary):
        path.mkdir()
    for name in ("mkdir", "stat", "mktemp", "rm"):
        executable = shutil.which(name)
        assert executable is not None
        (tools / name).symlink_to(executable)
    assert shutil.which("python3", path=str(tools)) is None
    bash = shutil.which("bash")
    assert bash is not None
    if entry == "private_home":
        args = ["codex-auto-home.XXXXXX", str(source), str(work), str(os.getpid())]
    else:
        args = [str(source), str(work), str(capture.parent), str(base.parent), str(capture), str(capture), str(base),
                "candidate", str(tmp_path / "result"), str(tmp_path / "journal"),
                str(base.parent / ".delegated-launch.lock"), "0", sys.executable, "-c", "print('unexpected')"]
    proc = subprocess.run([bash, "-c", '. "$1"; entry=$2; shift 2; "$entry" "$@"', "probe",
                           str(CHILD_ENV_HELPER), f"codex_{entry}", *args],
                          env={"PATH": str(tools), "TMPDIR": str(temporary), "XDG_RUNTIME_DIR": str(runtime)},
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 1 and "Python 3.11 or later (tomllib)" in proc.stderr, proc.stdout + proc.stderr
    assert "command not found" not in proc.stderr and not proc.stdout
    assert capture.read_bytes() == b"prior-stream\n" and base.read_bytes() == b"prior-head\n"
    assert not (tmp_path / "journal").exists() and not list(runtime.iterdir())


@pytest.mark.parametrize("overlap", ["lock", "new-inode", "same-inode"])
def test_overlapping_launch_keeps_the_correct_capture_and_base(
    launch_transaction, tmp_path: Path, overlap: str,
) -> None:
    source, capture, base, start = launch_transaction
    before_fork = "            child = subprocess.Popen("
    assert source.count(before_fork) == 1
    stall = ("            import time\n"
             '            Path("published").touch()\n'
             '            while not Path("release").exists():\n'
             "                time.sleep(0.02)\n"
             '            raise OSError("synthetic fork failure")\n')
    a = start("a", source.replace(before_fork, stall + before_fork))
    try:
        _wait_for_launch_fixture(a, tmp_path / "published")
        if overlap == "lock":
            b = start("b")
            out, err = b.communicate(timeout=8)
            assert b.returncode == 1 and "launch lock" in err, out + err
            assert capture.read_bytes() == b"" and base.read_bytes() == b"a\n"
        else:
            # Model an older writer that does not participate in the new lock.
            for target, data in ((capture, b"stream-b\n"), (base, b"b\n")):
                if overlap == "new-inode":
                    replacement = tmp_path / "replacement"
                    replacement.write_bytes(data)
                    replacement.replace(target)
                else:
                    original = target.stat()
                    target.write_bytes(data)
                    os.utime(target, ns=(original.st_atime_ns, original.st_mtime_ns - 1_000_000_000))
                    assert target.stat().st_ino == original.st_ino
        (tmp_path / "release").touch()
        out, err = a.communicate(timeout=8)
        assert a.returncode == 1, out + err
        if overlap == "lock":
            assert capture.read_bytes() == b"prior-stream\n" and base.read_bytes() == b"prior-head\n"
            retry = start("after")
            out, err = retry.communicate(timeout=8)
            assert retry.returncode == 0, out + err
            assert capture.read_bytes() == b"stream-after\n" and base.read_bytes() == b"after\n"
        else:
            assert capture.read_bytes() == b"stream-b\n" and base.read_bytes() == b"b\n"
            assert err.count("rollback skipped: target changed by another run") == 2
    finally:
        if a.poll() is None:
            os.killpg(a.pid, signal.SIGKILL)
            a.communicate(timeout=5)


def test_term_resistant_child_retains_locks_after_its_launcher_dies(launch_transaction, tmp_path: Path) -> None:
    _, capture, base, start = launch_transaction
    command = [sys.executable, "-c", """\
import os
import signal
import time
from pathlib import Path
signal.signal(signal.SIGTERM, signal.SIG_IGN)
print('stream-a', flush=True)
temporary = Path('waiting-pid.tmp')
temporary.write_text(str(os.getpid()))
temporary.replace('waiting-pid')
time.sleep(60)
"""]
    a = start("a", child=command)
    try:
        ready = tmp_path / "waiting-pid"
        _wait_for_launch_fixture(a, ready)
        pid = int(ready.read_text())
        os.killpg(a.pid, signal.SIGTERM)
        assert a.wait(timeout=5) == -signal.SIGTERM
        os.kill(pid, 0)
        refused = start("refused")
        out, err = refused.communicate(timeout=5)
        assert refused.returncode == 1 and "launch lock" in err, out + err
        assert capture.read_bytes() == b"stream-a\n" and base.read_bytes() == b"a\n"
        os.killpg(a.pid, signal.SIGKILL)
        status_file = Path(f"/proc/{pid}/stat")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                if status_file.read_text().rsplit(")", 1)[1].split()[0] == "Z":
                    break
            except FileNotFoundError:
                break
            time.sleep(0.02)
        else:
            pytest.fail("the TERM-resistant child did not exit after SIGKILL")
        resumed = start("resumed")
        out, err = resumed.communicate(timeout=5)
        assert resumed.returncode == 0, out + err
        assert capture.read_bytes() == b"stream-resumed\n" and base.read_bytes() == b"resumed\n"
    finally:
        try:
            os.killpg(a.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        a.communicate(timeout=5)


@pytest.mark.parametrize("scope", ["worktree", "capture"])
@pytest.mark.parametrize("shape", ["hard-link", "non-empty", "fifo", "directory", "device", "symlink",
                                   "group-write", "group-read", "foreign"])
def test_launcher_refuses_unexpected_lock_files(launch_transaction, tmp_path: Path, scope: str, shape: str) -> None:
    source, capture, base, start = launch_transaction
    lock = (base.parent / ".delegated-launch.lock" if scope == "worktree"
            else capture.with_name(f".{capture.name}.launch.lock"))
    keeper = tmp_path / "synthetic-private-file"
    if shape == "hard-link":
        keeper.touch(mode=0o600)
        os.link(keeper, lock)
    elif shape == "non-empty":
        lock.write_bytes(b"synthetic private data")
        lock.chmod(0o600)
    elif shape == "fifo":
        os.mkfifo(lock, 0o600)
    elif shape == "directory":
        lock.mkdir(mode=0o700)
    elif shape == "symlink":
        keeper.touch(mode=0o600)
        lock.symlink_to(keeper)
    else:
        lock.touch(mode=0o600)
        if shape in {"group-write", "group-read"}:
            lock.chmod(0o660 if shape == "group-write" else 0o640)
        else:
            change = "fields[0] = stat.S_IFCHR | 0o600" if shape == "device" else "fields[4] += 1"
            seam = f"""\
real_fstat = os.fstat

def fixture_fstat(fd):
    result = real_fstat(fd)
    if os.readlink(f"/proc/self/fd/{{fd}}") == {str(lock)!r}:
        fields = list(result)
        {change}
        return os.stat_result(fields)
    return result

os.fstat = fixture_fstat

"""
            source = source.replace("def lock(path, resources):", seam + "def lock(path, resources):", 1)
    entered = [sys.executable, "-c", "from pathlib import Path; Path('child-entered').touch()"]
    proc = start("rejected", source, child=entered)
    out, err = proc.communicate(timeout=5)
    assert proc.returncode == 1 and err == f"STOP: could not acquire launch lock {lock}\n", out + err
    assert capture.read_bytes() == b"prior-stream\n" and base.read_bytes() == b"prior-head\n"
    assert not (tmp_path / "child-entered").exists()
    if shape == "hard-link":
        assert keeper.read_bytes() == b""


def test_launcher_refuses_lock_inode_replaced_during_open(launch_transaction, tmp_path: Path) -> None:
    source, capture, base, start = launch_transaction
    lock = base.parent / ".delegated-launch.lock"
    replacement = base.parent / "replacement-lock"
    lock.touch(mode=0o600)
    replacement.touch(mode=0o600)
    replacement_inode = replacement.stat().st_ino
    seam = f"""\
real_open = os.open

def fixture_open(name, flags, *args, **kwargs):
    if Path(name).name == {lock.name!r} and not flags & os.O_EXCL:
        os.replace({str(replacement)!r}, {str(lock)!r})
    return real_open(name, flags, *args, **kwargs)

os.open = fixture_open

"""
    source = source.replace("def lock(path, resources):", seam + "def lock(path, resources):", 1)
    entered = [sys.executable, "-c", "from pathlib import Path; Path('child-entered').touch()"]
    proc = start("rejected", source, child=entered)
    out, err = proc.communicate(timeout=5)
    assert lock.stat().st_ino == replacement_inode
    assert proc.returncode == 1 and err == f"STOP: could not acquire launch lock {lock}\n", out + err
    assert capture.read_bytes() == b"prior-stream\n" and base.read_bytes() == b"prior-head\n"
    assert not (tmp_path / "child-entered").exists()


def test_only_verified_empty_locks_are_inherited_by_the_child(launch_transaction, tmp_path: Path) -> None:
    _, capture, base, start = launch_transaction
    command = [sys.executable, "-c", """\
import json
import os
import stat

handles = []
for entry in os.listdir('/proc/self/fd'):
    fd = int(entry)
    if fd <= 2:
        continue
    try:
        path = os.readlink(f'/proc/self/fd/{fd}')
        info = os.fstat(fd)
    except FileNotFoundError:
        continue
    handles.append([path, stat.S_ISREG(info.st_mode), info.st_nlink, info.st_size,
                    info.st_uid, info.st_mode & 0o777])
print(json.dumps(sorted(handles)))
"""]
    with (tmp_path / "unrelated-fixture").open("w") as unrelated:
        proc = start("listed", child=command, pass_fds=(unrelated.fileno(),))
    out, err = proc.communicate(timeout=5)
    assert proc.returncode == 0, out + err
    expected = [True, 1, 0, os.geteuid(), 0o600]
    assert json.loads(capture.read_bytes()) == sorted([
        [str(base.parent / ".delegated-launch.lock"), *expected],
        [str(capture.with_name(f".{capture.name}.launch.lock")), *expected],
    ])


@pytest.mark.parametrize("interruption", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGKILL])
def test_staging_signal_cleans_now_or_on_the_next_start(launch_transaction, tmp_path: Path, interruption) -> None:
    source, capture, base, start = launch_transaction
    copy = next(line for line in source.splitlines() if "(target, original, follow_symlinks=False)" in line)
    proc = start("interrupted", source.replace(copy, copy + f"\n        os.kill(os.getpid(), {int(interruption)})"))
    proc.communicate(timeout=8)
    assert proc.returncode != 0
    assert capture.read_bytes() == b"prior-stream\n" and base.read_bytes() == b"prior-head\n"
    assert capture.stat().st_mode & 0o777 == 0o640
    stages = list(tmp_path.glob(".codex-launch-*"))
    if interruption == signal.SIGKILL:
        assert stages, "the fixture must leave a stage directory for the next launch"
        old = time.time() - 25 * 3600
        for path in stages:
            os.utime(path, (old, old))
        retry = start("restart", sweep=True)
        out, err = retry.communicate(timeout=8)
        assert retry.returncode == 0, out + err
        assert capture.read_bytes() == b"stream-restart\n" and base.read_bytes() == b"restart\n"
        assert not any(path.exists() for path in stages)
    else:
        assert not stages


@requires_git
@pytest.mark.parametrize("interruption", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_runner_cleans_recorded_staging_if_the_prelaunch_process_stalls(auto_run, interruption) -> None:
    checkout, _, initial, _, invoke = auto_run
    assert invoke().returncode == 0
    marker = checkout / ".git/delegated-pre-exec-head"
    before = marker.read_bytes(), initial.read_bytes()
    helper = checkout.parent / "bin/codex-child-env.sh"
    source = helper.read_text(encoding="utf-8")
    created = "            directory.mkdir(mode=0o700)\n"
    assert source.count(created) == 1
    stall = ('            ready = Path.cwd().parent / "staging-ready"\n'
             '            ready.with_suffix(".tmp").write_text(str(directory))\n'
             '            ready.with_suffix(".tmp").replace(ready)\n'
             '            __import__("time").sleep(60)\n')
    helper.write_text(source.replace(created, created + stall), encoding="utf-8")
    proc = invoke(block=True)
    ready = checkout.parent / "staging-ready"
    out, err = interrupt_after_child_start(proc, ready, interruption)
    assert proc.returncode == 128 + interruption, out + err
    assert not Path(ready.read_text()).exists()
    assert (marker.read_bytes(), initial.read_bytes()) == before


@requires_git
@pytest.mark.parametrize("retry", [False, True], ids=["initial", "retry"])
@pytest.mark.parametrize("config", [MANAGED_CODEX_CONFIG, PLANTED_CODEX_CONFIG], ids=["managed", "planted"])
def test_implementation_starts_with_a_filtered_child_codex_home(auto_run, config: str, retry: bool) -> None:
    checkout, _, initial, retry_log, invoke = auto_run
    if retry:
        assert invoke().returncode == 0
    source = checkout.parent / "codex-home"
    (source / "config.toml").write_text(config, encoding="utf-8")
    (source / "auth.json").write_bytes(AUTH_FIXTURE)
    child_rc = 37 if config == PLANTED_CODEX_CONFIG else 0
    proc = invoke(*(("1",) if retry else ()), child_rc=child_rc, observe_private_home=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    log = retry_log if retry else initial
    snap = checkout / ".git" / ("delegated-retry-exec.jsonl" if retry else "delegated-step4-exec.jsonl")
    assert proc.stdout.splitlines()[-1] == f"codex exited {child_rc}; output: {snap}; stderr: {snap}.stderr"
    expected = {"model": "gpt-5.2", "model_reasoning_effort": "medium"}
    assert_private_codex_home(checkout, source, expected if config == PLANTED_CODEX_CONFIG else {})
    assert REFRESH_CANARY not in proc.stdout + proc.stderr + log.read_text(encoding="utf-8")
    assert REFRESH_CANARY not in (checkout / "argv").read_text(encoding="utf-8")
    assert_filtered_codex_diagnostic(proc.stderr, config == PLANTED_CODEX_CONFIG)


@requires_git
@pytest.mark.parametrize("retry", [False, True], ids=["initial", "retry"])
@pytest.mark.parametrize("interruption", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_implementation_cleans_the_private_home_and_keeps_output_on_signal(auto_run, retry: bool,
                                                                          interruption: signal.Signals) -> None:
    checkout, _, initial, retry_log, invoke = auto_run
    if retry:
        assert invoke().returncode == 0
    source = checkout.parent / "codex-home"
    (source / "auth.json").write_bytes(AUTH_FIXTURE)
    proc = invoke(*(("1",) if retry else ()), observe_private_home=True, block=True)
    ready = checkout.parent / "child-home-ready"
    out, err = interrupt_after_child_start(proc, ready, interruption)
    assert proc.returncode == 128 + interruption and f"CODEX_AUTO_EXIT={proc.returncode}" in err
    log = (retry_log if retry else initial).read_text(encoding="utf-8")
    assert "jsonl-output" in log and REFRESH_CANARY not in out + err + log
    ready.rename(checkout.parent / "child-home-observed.json")
    assert_private_codex_home(checkout, source, {})


@requires_git
def test_next_start_removes_a_stale_access_only_copy_after_sigkill(auto_run) -> None:
    checkout, _, _, _, invoke = auto_run
    root = checkout.parent
    source = root / "codex-home"
    auth = source / "auth.json"
    auth.write_bytes(AUTH_FIXTURE)
    temporary = root / "temporary"
    temporary.mkdir()
    overrides = {"TMPDIR": str(temporary)}
    proc = invoke(observe_private_home=True, block=True, overrides=overrides)
    ready = root / "child-home-ready"
    deadline = time.monotonic() + 8
    while not ready.exists() and proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    group = None
    try:
        assert ready.exists()
        child_pid = int((root / "fixture-child-pid").read_text())
        group = os.getpgid(child_pid)
        assert group not in {os.getpgrp(), proc.pid}
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        if group is not None:
            os.killpg(group, signal.SIGKILL)
        proc.communicate(timeout=8)
    assert proc.returncode == -signal.SIGKILL
    private = Path(json.loads(ready.read_text())["path"]).parent
    copy = private / "codex/auth.json"
    assert copy.is_file() and copy.stat().st_mode & 0o777 == 0o400
    assert not json.loads(copy.read_bytes())["tokens"]["refresh_token"]
    old = time.time() - 25 * 60 * 60
    os.utime(private, (old, old))
    restarted = invoke(overrides=overrides)
    assert restarted.returncode == 0, restarted.stdout + restarted.stderr
    assert not private.exists() and auth.read_bytes() == AUTH_FIXTURE


@requires_git
@pytest.mark.skipif(os.geteuid() == 0, reason="requires non-root to observe an unreadable Codex config")
def test_implementation_refuses_unreadable_codex_config(auto_run) -> None:
    checkout, _, initial, _, invoke = auto_run
    config = checkout.parent / "codex-home/config.toml"
    config.write_text('model = "fixture"\n', encoding="utf-8")
    config.chmod(0)
    try:
        proc = invoke()
        assert proc.returncode == 1 and "could not read or parse" in proc.stderr
        assert not initial.exists() and not (checkout / "argv").exists()
    finally:
        config.chmod(0o600)


@requires_git
@pytest.mark.parametrize("safe", [False, True], ids=["unsafe", "safe"])
def test_implementation_applies_config_check_to_the_worktree(auto_run, safe: bool) -> None:
    checkout, _, initial, _, invoke = auto_run
    directory = checkout / ".codex"
    assert not directory.exists()
    directory.mkdir()
    text = 'model = "fixture"\nmodel_reasoning_effort = "medium"' if safe else UNSAFE_CODEX_CONFIGS["mcp"][0]
    (directory / "config.toml").write_text(text + "\n", encoding="utf-8")
    proc = invoke()
    if safe:
        assert proc.returncode == 0 and (checkout / "argv").exists()
    else:
        assert proc.returncode == 1 and "mcp_servers" in proc.stderr
        assert not initial.exists() and not (checkout / "argv").exists()


@requires_git
@pytest.mark.parametrize("retry", [False, True], ids=["initial", "retry"])
@pytest.mark.parametrize("key", EXTERNAL_CODEX_CONFIGS)
def test_implementation_refuses_external_config_families(auto_run, key: str, retry: bool) -> None:
    checkout, _, initial, retry_output, invoke = auto_run
    marker = checkout / ".git" / "delegated-pre-exec-head"
    if retry:
        first = invoke()
        assert first.returncode == 0, first.stderr
        previous = initial.read_bytes()
        base = marker.read_bytes()
        (checkout / "argv").unlink()
    project = checkout / ".codex"
    project.mkdir()
    (project / "config.toml").write_text(EXTERNAL_CODEX_CONFIGS[key] + "\n", encoding="utf-8")
    proc = invoke("1") if retry else invoke()
    assert proc.returncode == 1 and f"refuses {key} in worktree .codex/config.toml" in proc.stderr
    assert "fixture-value" not in proc.stdout + proc.stderr
    assert not (checkout / "argv").exists() and not retry_output.exists()
    if retry:
        assert initial.read_bytes() == previous and marker.read_bytes() == base
    else:
        assert not initial.exists() and not marker.exists()


@requires_git
def test_implementation_removes_read_only_login_without_prompting_on_tty(auto_run) -> None:
    checkout, _, _, _, invoke = auto_run
    master, slave = pty.openpty()
    try:
        assert os.isatty(slave)
        os.write(master, b"n\n")
        proc = invoke(stdin=slave, observe_private_home=True)
    finally:
        os.close(slave)
        os.close(master)
    observed = json.loads((checkout.parent / "child-home-observed.json").read_text(encoding="utf-8"))
    private = Path(observed["path"]).parent
    assert private.name.startswith("codex-auto-home.") and observed["auth_mode"] == 0o400
    try:
        assert proc.returncode == 0 and not private.exists(), proc.stdout + proc.stderr
    finally:
        if private.exists():
            shutil.rmtree(private)


HTTP_USERINFO = "https://fixture:SYNTHETIC@example.invalid/owned/"
CLEAN_REMOTE = "https://example.invalid/owner/project@tag"


@requires_git
@pytest.mark.parametrize(("key", "value", "diagnostic"), [
    ("remote.origin.url", HTTP_USERINFO, "remote.origin.url"),
    ("remote.origin.pushurl", "https://SYNTHETIC@example.invalid/owned/", "remote.origin.pushurl"),
    (f"url.{CLEAN_REMOTE}.insteadOf", HTTP_USERINFO, "url.<redacted>.insteadof"),
    (f"url.{CLEAN_REMOTE}.pushInsteadOf", HTTP_USERINFO, "url.<redacted>.pushinsteadof"),
    (f"url.{HTTP_USERINFO}.insteadOf", CLEAN_REMOTE, "url.<redacted>.insteadof"),
    (f"url.{HTTP_USERINFO}.pushInsteadOf", CLEAN_REMOTE, "url.<redacted>.pushinsteadof"),
], ids=["remote", "push-remote", "rewrite-value", "push-rewrite-value", "rewrite-key", "push-rewrite-key"])
@pytest.mark.parametrize("scope", ["local", "worktree"])
def test_implementation_refuses_git_http_userinfo(auto_run, key: str, value: str, diagnostic: str, scope: str) -> None:
    checkout, _, initial, _, invoke = auto_run
    if scope == "worktree":
        subprocess.run(["git", "config", "extensions.worktreeConfig", "true"], cwd=checkout, check=True)
    subprocess.run(["git", "config", f"--{scope}", "--add", key, value], cwd=checkout, check=True)
    proc = invoke()
    assert proc.returncode == 1 and diagnostic in proc.stderr
    assert "SYNTHETIC" not in proc.stdout + proc.stderr
    assert not (checkout / "argv").exists() and not initial.exists()


@requires_git
def test_implementation_accepts_git_remotes_without_http_userinfo(auto_run) -> None:
    checkout, _, _, _, invoke = auto_run
    subprocess.run(["git", "config", "remote.origin.url", CLEAN_REMOTE], cwd=checkout, check=True)
    subprocess.run(
        ["git", "config", "remote.origin.pushurl", "ssh://fixture:SYNTHETIC@example.invalid/fixture.git"],
        cwd=checkout, check=True,
    )
    proc = invoke()
    assert proc.returncode == 0 and "codex exited 0;" in proc.stdout, proc.stdout + proc.stderr
    assert not (checkout / "exposed-config-key").exists()


@requires_git
@pytest.mark.parametrize("key", [
    "credential.ssh://fixture:SYNTHETIC@example.invalid.helper",
    "http.ftp://fixture:SYNTHETIC@example.invalid.extraheader",
    "credential.git://fixture:SYNTHETIC@example.invalid.helper",
    "http.https://example.invalid/fixtureSYNTHETIC@tag.proxy",
], ids=["ssh-helper", "ftp-header", "git-helper", "https-path"])
def test_implementation_refuses_userinfo_in_any_exported_git_config_key(auto_run, key: str) -> None:
    checkout, _, initial, _, invoke = auto_run
    subprocess.run(["git", "config", "--local", "--add", key, "fixture"], cwd=checkout, check=True)
    proc = invoke()
    assert not (checkout / "exposed-config-key").exists(), "a private key fragment reached Codex"
    assert proc.returncode == 1 and "scoped Git credential key" in proc.stderr
    assert "SYNTHETIC" not in proc.stdout + proc.stderr
    assert not (checkout / "argv").exists() and not initial.exists()


def _check_child_argv(checkout: Path, expected: str) -> None:
    argv = (checkout / "argv").read_text(encoding="utf-8").splitlines()
    assert argv == [
        "exec", "--json", "-c", 'approval_policy="never"', "-c", "sandbox_workspace_write.network_access=false",
        "-c", 'web_search="disabled"', "-c", "mcp_servers={}", "-c",
        'shell_environment_policy={inherit="all",ignore_default_excludes=true,set={},exclude=[],include_only=[]}',
        "-c", 'cli_auth_credentials_store="file"', "-C", str(checkout), "--sandbox", expected,
        "--", "--sandbox danger-full-access", "fixture prompt",
    ], "incorrect sandbox or prompt argv"


@requires_git
@pytest.mark.parametrize(("value", "expected"), [
    (None, "workspace-write"), ("", "workspace-write"),
    ("workspace-write", "workspace-write"), ("danger-full-access", "danger-full-access"),
])
def test_accepted_values_apply_to_initial_and_retry(auto_run, value: str | None, expected: str) -> None:
    checkout, head, initial, retry, invoke = auto_run
    snapshot = checkout / ".git/delegated-pre-exec-head"
    assert not snapshot.exists()
    for args, log, snap_name in [
        ((), initial, "delegated-step4-exec.jsonl"),
        (("1",), retry, "delegated-retry-exec.jsonl"),
    ]:
        proc = invoke(*args, mode=value, child_rc=37)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        _check_child_argv(checkout, expected)
        assert (checkout / "trace").read_text(encoding="utf-8").splitlines() == ["child", "guard"]
        snap = checkout / ".git" / snap_name
        assert proc.stdout.splitlines()[-1] == f"codex exited 37; output: {snap}; stderr: {snap}.stderr"
        assert proc.stderr.splitlines()[-1] == "CODEX_AUTO_EXIT=0"
        assert snapshot.read_text(encoding="utf-8").strip() == head
        assert "jsonl-output" in log.read_text(encoding="utf-8")
    assert initial.read_text(encoding="utf-8") == "jsonl-output\n"
    assert initial.with_suffix(".jsonl.stderr").read_text(encoding="utf-8") == "error-output\n"
    assert retry.read_text(encoding="utf-8") == "jsonl-output\n"
    assert retry.with_suffix(".jsonl.stderr").read_text(encoding="utf-8") == "error-output\n"


@requires_git
@pytest.mark.parametrize("retry", [False, True], ids=["initial", "retry"])
def test_runner_reports_the_exit_on_its_own_line_after_unterminated_child_output(auto_run, retry: bool) -> None:
    checkout, _, initial, retry_log, invoke = auto_run
    if retry:
        assert invoke().returncode == 0
    child_output = checkout.parent / "unterminated-child.jsonl"
    child_output.write_bytes(b'{"message":"fixture"}')
    proc = invoke(*(("1",) if retry else ()), jsonl=str(child_output), child_rc=37)
    selected = retry_log if retry else initial
    snap = checkout / ".git" / ("delegated-retry-exec.jsonl" if retry else "delegated-step4-exec.jsonl")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    child_tail, status = proc.stdout.splitlines()[-2:]
    assert child_tail.endswith('{"message":"fixture"}')
    assert status == f"codex exited 37; output: {snap}; stderr: {snap}.stderr"
    assert selected.read_bytes() == child_output.read_bytes()
    assert snap.read_bytes() == child_output.read_bytes()


@requires_git
@pytest.mark.parametrize("retry_args", [(), ("1",)], ids=["initial", "retry"])
@pytest.mark.parametrize("defect", ["hard-coded", "flag-on-later-command"])
def test_argv_control_rejects_broken_sandbox_placement(auto_run, retry_args: tuple[str, ...], defect: str) -> None:
    checkout, _, _, _, invoke = auto_run
    if retry_args:
        assert invoke().returncode == 0
    runner = checkout.parent / "bin" / RUNNER.name
    source = runner.read_text(encoding="utf-8")
    flag = '--sandbox "$sandbox"'
    assert source.count(flag) == 1
    if defect == "hard-coded":
        mutated = source.replace(flag, "--sandbox workspace-write")
    else:
        without_flag = source.replace(flag + " ", "")
        status_read = 'IFS= read -r child_exit < "$auto_home/child-exit" || exit 1\n'
        assert flag not in without_flag and status_read in without_flag
        mutated = without_flag.replace(status_read, f"{status_read}: {flag}\n")
    runner.write_text(mutated, encoding="utf-8")
    proc = invoke(*retry_args, mode="danger-full-access")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    with pytest.raises(AssertionError, match="incorrect sandbox or prompt argv"):
        _check_child_argv(checkout, "danger-full-access")


def _check_invalid_mode_refused(proc: subprocess.CompletedProcess[str], checkout: Path, output: Path) -> None:
    assert not (checkout / "argv").exists(), "invalid mode started Codex"
    assert not output.exists()
    assert proc.returncode == 1
    assert "CODEX_AUTO_SANDBOX" in proc.stderr


@requires_git
@pytest.mark.parametrize("value", ["read-only", "danger", "workspace-write "])
def test_any_other_value_is_refused_before_codex(auto_run, value: str) -> None:
    checkout, _, initial, _, invoke = auto_run
    assert value not in {"workspace-write", "danger-full-access"}
    _check_invalid_mode_refused(invoke(mode=value), checkout, initial)


@requires_git
def test_mode_refusal_control_rejects_silent_fallback(auto_run) -> None:
    checkout, _, initial, _, invoke = auto_run
    runner = checkout.parent / "bin" / RUNNER.name
    source = runner.read_text(encoding="utf-8")
    mutated, replacements = re.subn(
        r"^    \*\) echo .*CODEX_AUTO_SANDBOX.*\n       exit 1 ;;$",
        "    *) sandbox=workspace-write ;;",
        source,
        flags=re.M,
    )
    assert replacements == 1
    runner.write_text(mutated, encoding="utf-8")
    with pytest.raises(AssertionError, match="invalid mode started Codex"):
        _check_invalid_mode_refused(invoke(mode="read-only"), checkout, initial)


@requires_git
@pytest.mark.parametrize("extra", [
    ("danger-full-access",), ("--sandbox", "danger-full-access"), ("--mode", "danger-full-access"),
])
def test_mode_arguments_are_refused_before_codex(auto_run, extra: tuple[str, ...]) -> None:
    checkout, _, initial, _, invoke = auto_run
    assert extra[-1] == "danger-full-access"
    proc = invoke(*extra)
    assert proc.returncode == 2
    assert not (checkout / "argv").exists()
    assert not initial.exists()


@requires_git
@pytest.mark.parametrize(("status", "expected", "report"), [
    (3, 3, "STOP: leaked edits"), (4, 0, "no clean-main claim"), (5, 0, "no clean-main claim"),
    (17, 1, "STOP: worktree guard failed"),
])
def test_guard_verdict_controls_status_and_tail(auto_run, status: int, expected: int, report: str) -> None:
    checkout, _, _, _, invoke = auto_run
    assert status != 0
    proc = invoke(guard_rc=status)
    assert proc.returncode == expected, proc.stdout + proc.stderr
    assert proc.stderr.splitlines()[-1] == f"CODEX_AUTO_EXIT={expected}"
    assert report in proc.stdout
    assert ("jsonl-output" in proc.stdout) is (expected == 0)
    assert ("codex exited" in proc.stdout) is (expected == 0)
    assert (checkout / "trace").read_text(encoding="utf-8").splitlines() == ["child", "guard"]


@requires_git
@pytest.mark.skipif(shutil.which("python3") is None, reason="the payload checker uses python3")
@pytest.mark.parametrize(
    ("child_exit", "stderr_text", "expected"),
    [
        (0, "error-output\n", "success"),
        (37, "error-output\n", "failure"),
        (0, "[API Error: 503 Service Unavailable]\n", "failure"),
    ],
)
def test_real_payload_checker_consumes_the_runner_report(
    auto_run, child_exit: int, stderr_text: str, expected: str
) -> None:
    checkout, _, initial, _, invoke = auto_run
    fixture = ROOT / "tests/fixtures/delegated_runs/codex-complete.jsonl"
    stderr_fixture = checkout.parent / "child-stderr.txt"
    stderr_fixture.write_text(stderr_text, encoding="utf-8")
    proc = invoke(child_rc=child_exit, jsonl=str(fixture), stderr_file=str(stderr_fixture))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert initial.read_bytes() == fixture.read_bytes()
    match = re.fullmatch(r"codex exited (\d+); output: (.+); stderr: (.+)", proc.stdout.splitlines()[-1])
    assert match is not None
    rc, reported_path, reported_stderr = match.groups()
    assert Path(reported_path).parent == (checkout / ".git").resolve()
    assert Path(reported_stderr) == Path(f"{reported_path}.stderr")
    checked = subprocess.run(
        [
            str(ROOT / "scripts/delegated-run-check.sh"),
            reported_path,
            rc,
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            reported_stderr,
        ],
        capture_output=True, text=True, timeout=10,
    )
    assert checked.returncode == (0 if expected == "success" else 1), checked.stdout + checked.stderr
    assert f"DELEGATED_RUN_STATUS: {expected}" in checked.stdout
    if "[API Error" in stderr_text:
        assert "DELEGATED_RUN_SIGNAL: api-error" in checked.stdout


def test_codex_repair_bundle_carries_the_runner_and_its_guard(tmp_path: Path) -> None:
    output = tmp_path / "skills"
    generated = subprocess.run(
        [sys.executable, str(ROOT / "scripts/codex-skill-sync.py"), "--write", "--output-root", str(output), "flow"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert generated.returncode == 0, generated.stdout + generated.stderr
    bundle = output / "flow-repair/scripts"
    for name in ("codex-auto-run.sh", "codex-child-env.sh", "flow-worktree-guard.sh"):
        assert (bundle / name).read_bytes() == (ROOT / "scripts" / name).read_bytes()
