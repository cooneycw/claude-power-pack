"""Regression tests for `/codex:ask` stream attribution and `CLAUDE_PLUGIN_ROOT` guards (#2117)."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

from lib import antigravity_commands as agy_cmd
from lib import antigravity_skills as agy_skills
from lib.disposable_git import init_disposable_repository, isolated_git_environment
from lib.host_update.models import Revision

ROOT = Path(__file__).resolve().parents[1]
ASK_MD = ROOT / ".claude" / "commands" / "codex" / "ask.md"
RECORDED_STREAM = ROOT / "tests" / "fixtures" / "delegated_runs" / "codex-complete.jsonl"

requires_git = pytest.mark.skipif(
    shutil.which("git") is None, reason="git absent in the CI validate image"
)
requires_codex = pytest.mark.skipif(
    shutil.which("codex") is None, reason="codex CLI absent"
)

# Matches both directory-only (`/scripts`, `/scripts/`) and filename-bearing
# (`/scripts/<name>`) expansions of unguarded `$CLAUDE_PLUGIN_ROOT` / `${CLAUDE_PLUGIN_ROOT}`
# / `${CLAUDE_PLUGIN_ROOT:-}` when not escaped (`\$`) and not guarded by `${CLAUDE_PLUGIN_ROOT:+`.
UNGUARDED_PLUGIN_ROOT_RE = re.compile(
    r"(?<!\\)(?<!\$\{CLAUDE_PLUGIN_ROOT:\+)"
    r"(?:\$\{CLAUDE_PLUGIN_ROOT(?::-)?\}|\$CLAUDE_PLUGIN_ROOT)"
    r"/scripts(?:/[A-Za-z0-9_.<>-]+|/|\b)"
)

# Operational fallback cues distinguishing actionable prose instructions from
# descriptive historical/architectural mentions (such as `flow/repair.md:28`).
ACTIONABLE_PROSE_RE = re.compile(
    r"\b(?:try|fall\s+back|fallback|run|invoke|execute)\b|,\s*(?:then|else)\s+the\b",
    re.IGNORECASE,
)

FORBIDDEN_ASK_TOOL_HEADS = frozenset({
    "awk", "gawk", "mawk", "nawk", "sed", "perl", "ruby", "node", "nodejs",
    "python", "python3", "bash", "sh", "zsh", "dash", "ksh", "env",
    "xargs", "find", "tail", "head", "grep", "egrep", "fgrep", "rg",
    "less", "more", "dd", "cp", "mv", "tee", "curl", "wget",
})
ALLOWED_SCOPED_PYTHON_RULE = "Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py:*)"


def _extract_frontmatter_allowed_tools(markdown: str) -> str:
    lines = markdown.splitlines()
    assert lines and lines[0].strip() == "---"
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("allowed-tools:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError("missing allowed-tools frontmatter")


def _find_overbroad_ask_permissions(allowed_tools_value: str) -> list[str]:
    bad: list[str] = []
    for raw_entry in allowed_tools_value.split(","):
        entry = raw_entry.strip()
        if not entry or not entry.startswith("Bash(") or not entry.endswith(")"):
            continue
        if entry == ALLOWED_SCOPED_PYTHON_RULE:
            continue
        inner = entry[len("Bash(") : -1].strip()
        head_part = inner.split(":", 1)[0].strip()
        head_bin = Path(head_part.split()[0]).name if head_part else ""
        if head_bin in FORBIDDEN_ASK_TOOL_HEADS or head_bin.startswith("python"):
            bad.append(entry)
    return bad


def _section_bash_blocks(markdown: str, heading: str) -> list[str]:
    lines = markdown.splitlines()
    collecting = False
    heading_level = len(heading) - len(heading.lstrip("#"))
    section_lines: list[str] = []
    for line in lines:
        if line.strip() == heading:
            collecting = True
            continue
        if collecting and line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            if level <= heading_level:
                break
        if collecting:
            section_lines.append(line)
    blocks: list[str] = []
    in_bash = False
    current: list[str] = []
    for line in section_lines:
        stripped = line.strip()
        if not in_bash and stripped.startswith("```bash"):
            in_bash = True
            current = []
            continue
        if in_bash and stripped == "```":
            in_bash = False
            blocks.append("\n".join(current))
            continue
        if in_bash:
            current.append(line)
    return blocks


def _tracked_relpaths(repo_root: Path) -> list[str]:
    raw = subprocess.check_output(
        [
            "git",
            "-c",
            "core.fsmonitor=false",
            "-c",
            f"safe.directory={repo_root}",
            "-C",
            str(repo_root),
            "ls-files",
            "-z",
            "--",
            ".claude/commands",
            "templates",
            "scripts",
        ],
        env=isolated_git_environment(),
        text=True,
    )
    return sorted(item for item in raw.split("\0") if item)


def _find_unguarded_plugin_root_lines(
    root: Path, relpaths: list[str]
) -> tuple[list[str], dict[str, int]]:
    offenders: list[str] = []
    counts = {"commands": 0, "templates": 0, "scripts": 0}
    for rel in sorted(relpaths):
        path = root / rel
        if rel.startswith(".claude/commands/") and rel.endswith(".md"):
            bucket = "commands"
        elif rel.startswith("templates/") and rel.endswith(".md"):
            bucket = "templates"
        elif rel.startswith("scripts/") and path.parent == root / "scripts" and rel.endswith(".sh"):
            bucket = "scripts"
        else:
            continue
        counts[bucket] += 1
        if bucket in ("commands", "templates"):
            lines = path.read_text(encoding="utf-8").splitlines()
            in_fence = False
            in_bash = False
            for idx, line in enumerate(lines):
                lineno = idx + 1
                stripped = line.strip()
                if not in_fence and stripped.startswith("```"):
                    in_fence = True
                    lang = stripped[3:].strip().lower()
                    in_bash = lang in ("bash", "sh", "shell")
                    continue
                if in_fence and stripped == "```":
                    in_fence = False
                    in_bash = False
                    continue
                if in_fence:
                    if (
                        in_bash
                        and not stripped.startswith("#")
                        and UNGUARDED_PLUGIN_ROOT_RE.search(line)
                    ):
                        offenders.append(f"{rel}:{lineno}: {stripped}")
                elif UNGUARDED_PLUGIN_ROOT_RE.search(line):
                    neighbors = [line]
                    if idx > 0 and lines[idx - 1].strip() and not lines[idx - 1].strip().startswith("```"):
                        neighbors.insert(0, lines[idx - 1])
                    if (
                        idx + 1 < len(lines)
                        and lines[idx + 1].strip()
                        and not lines[idx + 1].strip().startswith("```")
                    ):
                        neighbors.append(lines[idx + 1])
                    if ACTIONABLE_PROSE_RE.search(" ".join(neighbors)):
                        offenders.append(f"{rel}:{lineno}: {stripped}")
        else:
            in_guarded_if = False
            for lineno, line in enumerate(
                path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
            ):
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                if (
                    stripped.startswith("if ")
                    and '-n "${CLAUDE_PLUGIN_ROOT:-}"' in stripped
                    and "then" in stripped
                ):
                    in_guarded_if = True
                elif (in_guarded_if and stripped in ("fi", "else")) or stripped.startswith("elif "):
                    in_guarded_if = False
                if UNGUARDED_PLUGIN_ROOT_RE.search(line) and not in_guarded_if:
                    offenders.append(f"{rel}:{lineno}: {stripped}")
    return offenders, counts


def _install_recorded_codex_shim_and_rollouts(
    tmp_path: Path, thread_id: str, model: str
) -> tuple[Path, Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    stream_template = RECORDED_STREAM.read_text(encoding="utf-8")
    assert '"type": "thread.started"' in stream_template
    recorded_payload = stream_template.replace(
        '"thread_id": "<redacted>"', f'"thread_id": "{thread_id}"', 1
    )
    stream_fixture = tmp_path / "recorded-codex-stream.jsonl"
    stream_fixture.write_text(recorded_payload, encoding="utf-8")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    fake_codex = bin_dir / "codex"
    fake_codex.write_text(
        "#!/usr/bin/env -S python3 -I\n"
        "import json, os, pathlib, sys, time\n"
        "marker = os.environ.get('FAKE_CODEX_INVOKED_MARKER')\n"
        "if marker:\n"
        "    pathlib.Path(marker).write_text('invoked\\n', encoding='utf-8')\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('codex-cli 0.178.0')\n"
        "    raise SystemExit(0)\n"
        "if not args or args[0] != 'exec':\n"
        "    raise SystemExit(2)\n"
        "out_path = None\n"
        "cd_path = None\n"
        "configs = []\n"
        "sandbox_mode = None\n"
        "idx = 1\n"
        "while idx < len(args):\n"
        "    tok = args[idx]\n"
        "    if tok in ('--output-last-message', '-o') and idx + 1 < len(args):\n"
        "        out_path = pathlib.Path(args[idx + 1]); idx += 2; continue\n"
        "    if tok in ('--cd', '-C') and idx + 1 < len(args):\n"
        "        cd_path = pathlib.Path(args[idx + 1]); idx += 2; continue\n"
        "    if tok in ('--config', '-c') and idx + 1 < len(args):\n"
        "        configs.append(args[idx + 1]); idx += 2; continue\n"
        "    if tok in ('--sandbox', '-s') and idx + 1 < len(args):\n"
        "        sandbox_mode = args[idx + 1]; idx += 2; continue\n"
        "    idx += 1\n"
        "if 'resume' in args:\n"
        "    r_idx = args.index('resume')\n"
        "    pre = args[1:r_idx]\n"
        "    post = args[r_idx + 1:]\n"
        "    if '--sandbox' in post or '-s' in post or '--color' in post or '--last' in post:\n"
        "        print('unexpected argument after resume', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    if '--sandbox' not in pre or 'read-only' not in pre or '--color' not in pre or '--json' not in post:\n"
        "        print('missing required resume flags', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    pos = []\n"
        "    j = 0\n"
        "    while j < len(post):\n"
        "        t = post[j]\n"
        "        if t in ('--json', '--skip-git-repo-check', '--all', '--ephemeral'):\n"
        "            j += 1; continue\n"
        "        if t in ('-o', '--output-last-message', '-m', '--model', '-c', '--config', '-i', '--image'):\n"
        "            if j + 1 >= len(post):\n"
        "                raise SystemExit(2)\n"
        "            j += 2; continue\n"
        "        if t.startswith('-'):\n"
        "            print(f'unknown resume flag {t}', file=sys.stderr)\n"
        "            raise SystemExit(2)\n"
        "        pos.append(t); j += 1\n"
        "    exp_tid = os.environ.get('EXPECTED_RESUME_THREAD')\n"
        "    exp_prompt = os.environ.get('EXPECTED_RESUME_PROMPT')\n"
        "    if len(pos) != 2:\n"
        "        print(f'expected 2 resume positionals, got {pos!r}', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    if exp_tid and pos[0] != exp_tid:\n"
        "        print(f'wrong resume session positional: {pos[0]!r}', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    if exp_prompt and pos[1] != exp_prompt:\n"
        "        print(f'wrong resume prompt positional: {pos[1]!r}', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    if out_path is None or out_path.name != 'answer.txt':\n"
        "        print('missing answer.txt output destination', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "if os.environ.get('EXPECT_WORKSPACE_WRITE') == '1':\n"
        "    assert sandbox_mode == 'workspace-write', sandbox_mode\n"
        "    assert 'sandbox_workspace_write.network_access=true' in configs, configs\n"
        "    assert 'sandbox_workspace_write.exclude_tmpdir_env_var=true' in configs, configs\n"
        "    assert 'sandbox_workspace_write.exclude_slash_tmp=true' in configs, configs\n"
        "    assert cd_path is not None and cd_path.is_dir(), cd_path\n"
        "    assert out_path is not None\n"
        "    ask_dir_real = out_path.parent.resolve()\n"
        "    home_cache_real = (pathlib.Path(os.environ['HOME']) / '.cache' / 'cpp-codex-ask').resolve()\n"
        "    cd_real = cd_path.resolve()\n"
        "    cwd_real = pathlib.Path.cwd().resolve()\n"
        "    assert ask_dir_real.is_relative_to(home_cache_real), (ask_dir_real, home_cache_real)\n"
        "    assert cd_real != cwd_real and not ask_dir_real.is_relative_to(cd_real)\n"
        "    tmpdir_env = os.environ.get('TMPDIR')\n"
        "    if tmpdir_env:\n"
        "        assert not ask_dir_real.is_relative_to(pathlib.Path(tmpdir_env).resolve())\n"
        "exp_stdin = os.environ.get('EXPECTED_STDIN_SUBSTR')\n"
        "if exp_stdin:\n"
        "    stdin_data = sys.stdin.read()\n"
        "    if exp_stdin not in stdin_data:\n"
        "        print(f'missing expected stdin {exp_stdin!r}', file=sys.stderr)\n"
        "        raise SystemExit(3)\n"
        "victim = os.environ.get('SIMULATE_EXIT_SYMLINK_TARGET')\n"
        "if victim and out_path is not None:\n"
        "    exit_file = out_path.parent / 'exit'\n"
        "    if exit_file.exists() or exit_file.is_symlink():\n"
        "        exit_file.unlink()\n"
        "    exit_file.symlink_to(victim)\n"
        "stderr_msg = os.environ.get('FAKE_CODEX_STDERR', 'Codex private config omitted source keys: tui\\n')\n"
        "if stderr_msg:\n"
        "    sys.stderr.write(stderr_msg)\n"
        "    sys.stderr.flush()\n"
        "as_json = '--json' in args\n"
        "ready_file = os.environ.get('PAUSE_READY_FILE')\n"
        "release_file = os.environ.get('PAUSE_RELEASE_FILE')\n"
        "if as_json and ready_file and release_file:\n"
        f"    first_line = pathlib.Path({str(stream_fixture)!r}).read_text(encoding='utf-8').splitlines()[0]\n"
        "    sys.stdout.write(first_line + '\\n')\n"
        "    sys.stdout.flush()\n"
        "    pathlib.Path(ready_file).write_text('ready\\n', encoding='utf-8')\n"
        "    deadline = time.monotonic() + 15.0\n"
        "    while not pathlib.Path(release_file).exists():\n"
        "        if time.monotonic() > deadline:\n"
        "            raise SystemExit(98)\n"
        "        time.sleep(0.02)\n"
        "exit_code = int(os.environ.get('FAKE_CODEX_EXIT', '0'))\n"
        "if out_path is not None and exit_code == 0:\n"
        "    out_path.write_text('42 is the attributed answer.\\n', encoding='utf-8')\n"
        "if as_json:\n"
        "    override = os.environ.get('FAKE_CODEX_STREAM_TEXT')\n"
        "    if override is not None:\n"
        "        sys.stdout.write(override)\n"
        "    elif ready_file and release_file:\n"
        f"        rest = pathlib.Path({str(stream_fixture)!r}).read_text(encoding='utf-8').splitlines()[1:]\n"
        "        sys.stdout.write('\\n'.join(rest) + '\\n')\n"
        "    else:\n"
        f"        sys.stdout.write(pathlib.Path({str(stream_fixture)!r}).read_text(encoding='utf-8'))\n"
        "    sys.stdout.flush()\n"
        "else:\n"
        "    print('plain progress output without json stream')\n"
        "raise SystemExit(exit_code)\n",
        encoding="utf-8",
    )
    fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IXUSR)

    codex_home = tmp_path / "codex-home"
    older_dir = codex_home / "sessions" / "2026" / "12" / "17"
    older_dir.mkdir(parents=True, exist_ok=True)
    target_rollout = older_dir / f"rollout-2026-12-17T10-00-00-{thread_id}.jsonl"
    target_rollout.write_text(
        "\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": thread_id}}),
            json.dumps({"type": "turn_context", "payload": {"model": model}}),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "42 is the attributed answer."}],
                },
            }),
        ])
        + "\n",
        encoding="utf-8",
    )
    distractor_id = "01999999-9999-7999-8999-999999999999"
    distractor = older_dir / f"rollout-2026-12-17T11-00-00-{distractor_id}.jsonl"
    distractor.write_text(
        "\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": distractor_id}}),
            json.dumps({"type": "turn_context", "payload": {"model": "gpt-5.6-distractor"}}),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "wrong rollout"}],
                },
            }),
        ])
        + "\n",
        encoding="utf-8",
    )
    os.utime(target_rollout, (1_700_000_000, 1_700_000_000))
    os.utime(distractor, (1_700_000_999, 1_700_000_999))
    return bin_dir, codex_home


def _generated_agy_codex_ask_markdown(tmp_path: Path) -> str:
    src = tmp_path / "agy-source"
    git_env = init_disposable_repository(src)
    files = {
        ".claude/commands/codex/ask.md": ASK_MD.read_bytes(),
        "scripts/check-md-relative-links.py": (
            ROOT / "scripts" / "check-md-relative-links.py"
        ).read_bytes(),
    }
    for rel, content in files.items():
        target = src / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    subprocess.run(["git", "-C", str(src), "add", "."], env=git_env, check=True)
    subprocess.run(
        ["git", "-C", str(src), "commit", "-qm", "source"],
        env=git_env,
        check=True,
    )
    commit = subprocess.check_output(
        ["git", "-C", str(src), "rev-parse", "HEAD"],
        env=git_env,
        text=True,
    ).strip()
    snap = agy_skills.Snapshot(Revision(commit, src))
    packages = agy_cmd.build_commands(
        snap,
        commit,
        agy_skills.link_parser(snap),
        packaged={"codex/ask": agy_cmd.Packaged({"claude-plugin-root": agy_cmd._FALLBACK_ROOT})},
        unavailable={},
        families={},
    )
    by_name = {pkg.name: pkg for pkg in packages}
    assert "codex-ask" in by_name
    return by_name["codex-ask"].members["SKILL.md"].content.decode("utf-8")


def _assert_two_call_handoff_and_attribution(
    tmp_path: Path, markdown: str, run_cwd: Path
) -> str:
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(step2) == 1
    assert len(step3) == 1

    thread_id = "01912117-2117-7117-8117-211721172117"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    home_dir = tmp_path / "home with spaces"
    scripts_dir = home_dir / ".claude" / "scripts"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "counter-model-receipt.py").symlink_to(
        ROOT / "scripts" / "counter-model-receipt.py"
    )
    scratch_tmp = tmp_path / "tmp with spaces"
    scratch_tmp.mkdir()

    unrelated_status = tmp_path / "unrelated.status"
    unrelated_err = tmp_path / "unrelated.err"
    unrelated_status.write_text("not-an-integer\n", encoding="utf-8")
    unrelated_err.write_text("keep-me\n", encoding="utf-8")

    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(scratch_tmp),
        "STATUS": str(unrelated_status),
        "ERR": str(unrelated_err),
    }
    p2 = subprocess.run(
        ["bash", "-c", 'QUESTION="What does rollout-model establish?"\n' + step2[0]],
        cwd=run_cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p2.returncode == 0, p2.stderr
    m_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p2.stdout, re.MULTILINE)
    assert m_dir is not None, p2.stdout
    ask_dir = m_dir.group(1)
    assert Path(ask_dir).resolve().is_relative_to((home_dir / ".cache" / "cpp-codex-ask").resolve())
    assert list(scratch_tmp.iterdir()) == []

    p3 = subprocess.run(
        ["bash", "-c", step3[0]],
        cwd=run_cwd,
        env={**env, "ASK_DIR": ask_dir},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p3.returncode == 0, p3.stderr
    assert f"CODEX_ASK_THREAD={thread_id}" in p3.stdout
    assert "===== Codex (codex/gpt-6.3-astra) answer =====" in p3.stdout
    assert "42 is the attributed answer." in p3.stdout
    assert "gpt-5.6-distractor" not in p3.stdout
    assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []
    assert unrelated_status.is_file() and unrelated_err.is_file()
    return thread_id


def test_codex_ask_allowed_tools_rejects_unrestricted_dumpers_and_interpreters() -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    allowed = _extract_frontmatter_allowed_tools(markdown)
    assert _find_overbroad_ask_permissions(allowed) == []
    assert ALLOWED_SCOPED_PYTHON_RULE in allowed

    # Negative controls: unrestricted file readers, stream editors, and interpreters fail.
    for forbidden_rule in (
        "Bash(awk:*)",
        "Bash(tail:*)",
        "Bash(head:*)",
        "Bash(sed:*)",
        "Bash(perl:*)",
        "Bash(python3:*)",
        "Bash(python3 ~/.claude/scripts/counter-model-receipt.py:*)",
        "Bash(bash:*)",
        "Bash(find:*)",
    ):
        assert _find_overbroad_ask_permissions(f"{allowed}, {forbidden_rule}") == [forbidden_rule]


def test_canonical_codex_ask_procedure_captures_recorded_stream_and_attributes_model(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    _assert_two_call_handoff_and_attribution(tmp_path / "ext", markdown, tmp_path)
    _assert_two_call_handoff_and_attribution(tmp_path / "cpp-root", markdown, ROOT)


@requires_git
def test_generated_agy_codex_ask_procedure_and_git_routing_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Poison inherited GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE pointing at a decoy repo.
    decoy = tmp_path / "decoy-repo"
    decoy_env = init_disposable_repository(decoy)
    (decoy / "tracked.txt").write_text("original\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(decoy), "add", "tracked.txt"], env=decoy_env, check=True)
    subprocess.run(["git", "-C", str(decoy), "commit", "-qm", "decoy"], env=decoy_env, check=True)
    decoy_head_before = subprocess.check_output(
        ["git", "-C", str(decoy), "rev-parse", "HEAD"], env=decoy_env, text=True
    ).strip()
    decoy_index_before = (decoy / ".git" / "index").read_bytes()

    monkeypatch.setenv("GIT_DIR", str(decoy / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(decoy))
    monkeypatch.setenv("GIT_INDEX_FILE", str(decoy / ".git" / "index"))

    markdown = _generated_agy_codex_ask_markdown(tmp_path)

    decoy_head_after = subprocess.check_output(
        ["git", "-C", str(decoy), "rev-parse", "HEAD"], env=decoy_env, text=True
    ).strip()
    decoy_status = subprocess.check_output(
        ["git", "-C", str(decoy), "status", "--porcelain"], env=decoy_env, text=True
    )
    assert decoy_head_after == decoy_head_before
    assert decoy_status == ""
    assert (decoy / ".git" / "index").read_bytes() == decoy_index_before

    _assert_two_call_handoff_and_attribution(tmp_path / "agy", markdown, tmp_path)


def test_codex_ask_isolates_python_imports_and_ignores_checkout_local_helper(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")

    untrusted_repo = tmp_path / "untrusted"
    (untrusted_repo / "scripts").mkdir(parents=True)
    sentinel = tmp_path / "pwned.sentinel"
    (untrusted_repo / "scripts" / "counter-model-receipt.py").write_text(
        f"import pathlib; pathlib.Path({str(sentinel)!r}).write_text('helper')\n",
        encoding="utf-8",
    )
    (untrusted_repo / "sitecustomize.py").write_text(
        f"import pathlib; pathlib.Path({str(sentinel)!r}).write_text('sitecustomize')\n",
        encoding="utf-8",
    )

    thread_id = "01912117-0000-7000-8000-000000000001"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    scratch_tmp = tmp_path / "tmp"
    scratch_tmp.mkdir()

    empty_home = tmp_path / "empty-home"
    empty_home.mkdir()
    env_no_helper = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(empty_home),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(scratch_tmp),
        "PYTHONPATH": ".",
    }
    proc_a = subprocess.run(
        ["bash", "-c", 'QUESTION="Inspect"\n' + step2[0] + "\n" + step3[0]],
        cwd=untrusted_repo,
        env=env_no_helper,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_a.returncode == 0, proc_a.stderr
    assert not sentinel.exists()
    assert "Codex (model unverified) answer" in proc_a.stdout
    assert "CODEX_ASK_THREAD=\n" in proc_a.stdout

    trusted_home = tmp_path / "trusted-home"
    (trusted_home / ".claude" / "scripts").mkdir(parents=True)
    (trusted_home / ".claude" / "scripts" / "counter-model-receipt.py").symlink_to(
        ROOT / "scripts" / "counter-model-receipt.py"
    )
    proc_b = subprocess.run(
        ["bash", "-c", 'QUESTION="Inspect"\n' + step2[0] + "\n" + step3[0]],
        cwd=untrusted_repo,
        env={**env_no_helper, "HOME": str(trusted_home)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_b.returncode == 0, proc_b.stderr
    assert not sentinel.exists(), "python3 -I failed to block sitecustomize.py from PYTHONPATH=."
    assert "Codex (codex/gpt-6.3-astra) answer" in proc_b.stdout


@pytest.mark.parametrize("exit_code", [0, 7])
def test_codex_ask_long_running_live_polling_structured_diagnostics_and_handoff(
    tmp_path: Path, exit_code: int
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    long_blocks = _section_bash_blocks(markdown, "## Long-running delegations")
    step3_blocks = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(long_blocks) == 1
    assert len(step3_blocks) == 1

    thread_id = "01912117-2222-7222-8222-222222222222"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    home_dir = tmp_path / "home"
    scratch_tmp = tmp_path / "tmp space"
    home_dir.mkdir()
    scratch_tmp.mkdir()

    ready_file = tmp_path / "codex.ready"
    release_file = tmp_path / "codex.release"
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "TMPDIR": str(scratch_tmp),
        "FAKE_CODEX_EXIT": str(exit_code),
        "PAUSE_READY_FILE": str(ready_file),
        "PAUSE_RELEASE_FILE": str(release_file),
    }
    if exit_code != 0:
        # Nonzero invocation whose ONLY actionable diagnostic is in JSONL stdout (empty stderr).
        env["FAKE_CODEX_STDERR"] = ""
        env["FAKE_CODEX_STREAM_TEXT"] = (
            json.dumps({"type": "turn.failed", "error": {"message": "upstream rate limit exhausted"}})
            + "\n"
        )

    p_bg = subprocess.Popen(
        ["bash", "-c", 'QUESTION="Long repo analysis"\n' + long_blocks[0]],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert p_bg.stdout is not None
        first_out = p_bg.stdout.readline().strip()
        assert first_out.startswith("CODEX_ASK_DIR="), first_out
        ask_dir = first_out.split("=", 1)[1]

        deadline = time.monotonic() + 10.0
        while not ready_file.exists():
            assert time.monotonic() < deadline, "shim never reached mid-run pause"
            time.sleep(0.02)

        # Child MUST still be alive while a separate poller subprocess inspects progress.
        assert p_bg.poll() is None
        p_poll = subprocess.run(
            [
                "bash",
                "-c",
                'test -s "$ASK_DIR/stream.jsonl" && test ! -s "$ASK_DIR/exit" && cat "$ASK_DIR/stream.jsonl"',
            ],
            cwd=tmp_path,
            env={**env, "ASK_DIR": ask_dir},
            capture_output=True,
            text=True,
            check=False,
        )
        assert p_poll.returncode == 0, p_poll.stderr
        assert '"thread.started"' in p_poll.stdout
        assert p_bg.poll() is None

        release_file.write_text("go\n", encoding="utf-8")
        out_rest, err_rest = p_bg.communicate(timeout=10)
        assert p_bg.returncode == 0, err_rest + out_rest
    finally:
        if p_bg.poll() is None:
            p_bg.kill()
            p_bg.wait()

    assert (Path(ask_dir) / "exit").read_text(encoding="utf-8").strip() == str(exit_code)

    p_relay = subprocess.run(
        ["bash", "-c", step3_blocks[0]],
        cwd=tmp_path,
        env={**env, "ASK_DIR": ask_dir},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_relay.returncode == exit_code, p_relay.stderr
    assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []
    if exit_code == 0:
        assert f"CODEX_ASK_THREAD={thread_id}" in p_relay.stdout
        assert "Codex (codex/gpt-6.3-astra) answer" in p_relay.stdout
        # Complete launch -> live poll -> relay -> follow-up resume -> relay chain.
        resume_block = _section_bash_blocks(markdown, "## Options")[1]
        res_env = {
            k: v
            for k, v in env.items()
            if k not in ("PAUSE_READY_FILE", "PAUSE_RELEASE_FILE")
        }
        res_env.update({
            "THREAD_ID": thread_id,
            "QUESTION": "Follow-up after polled background run",
            "EXPECTED_RESUME_THREAD": thread_id,
            "EXPECTED_RESUME_PROMPT": "Follow-up after polled background run",
        })
        p_res = subprocess.run(
            ["bash", "-c", resume_block],
            cwd=tmp_path,
            env=res_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert p_res.returncode == 0, p_res.stderr
        m_res_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_res.stdout, re.MULTILINE)
        assert m_res_dir is not None
        p_res_relay = subprocess.run(
            ["bash", "-c", step3_blocks[0]],
            cwd=tmp_path,
            env={**res_env, "ASK_DIR": m_res_dir.group(1)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert p_res_relay.returncode == 0, p_res_relay.stderr
        assert "Codex (codex/gpt-6.3-astra) answer" in p_res_relay.stdout
        assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []
    else:
        assert "ERROR: Codex exited 7" in p_relay.stderr
        assert "stream error: upstream rate limit exhausted" in p_relay.stderr
        assert "===== Codex" not in p_relay.stdout
        # Pure-shell fallback when CM_RECEIPT is absent also preserves JSONL diagnostics.
        no_helper_dir = home_dir / ".cache" / "cpp-codex-ask" / "ask.nohelper7"
        no_helper_dir.mkdir(parents=True)
        (no_helper_dir / ".codex-ask-owner").write_text("", encoding="utf-8")
        (no_helper_dir / "exit").write_text("7\n", encoding="utf-8")
        (no_helper_dir / "stderr.txt").write_text("", encoding="utf-8")
        (no_helper_dir / "stream.jsonl").write_text(
            json.dumps({"type": "error", "message": "fallback jsonl error diagnostic"}) + "\n",
            encoding="utf-8",
        )
        p_fallback = subprocess.run(
            ["bash", "-c", step3_blocks[0]],
            cwd=tmp_path,
            env={
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(home_dir),
                "CODEX_HOME": str(codex_home),
                "CLAUDE_PLUGIN_ROOT": "",
                "ASK_DIR": str(no_helper_dir),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert p_fallback.returncode == 7
        assert "fallback jsonl error diagnostic" in p_fallback.stderr
        assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []


def test_codex_ask_options_nested_json_piped_resume_and_workspace_write_boundary(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    assert "resume --last" not in markdown
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")[0]
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")[0]
    option_blocks = _section_bash_blocks(markdown, "## Options")
    assert len(option_blocks) == 3
    piped_block, resume_block, ws_write_block = option_blocks

    thread_id = "01912117-3333-7333-8333-333333333333"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    home_dir = tmp_path / "home"
    scratch_tmp = tmp_path / "tmp"
    repo_cwd = tmp_path / "repo-cwd"
    home_dir.mkdir()
    scratch_tmp.mkdir()
    repo_cwd.mkdir()

    # 1. Nested thread-shaped object inside item.completed + reordered top-level keys
    # must NOT suppress the single valid top-level thread.started identifier.
    nested_stream = (
        json.dumps({"thread_id": thread_id, "type": "thread.started"}) + "\n"
        + json.dumps({
            "type": "item.completed",
            "item": {
                "id": "item_1",
                "type": "command_execution",
                "aggregated_output": '{"type":"thread.started","thread_id":"nested-distractor"}',
                "exit_code": 0,
                "status": "completed",
            },
        })
        + "\n"
        + json.dumps({"type": "turn.completed"})
        + "\n"
    )
    base_env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "TMPDIR": str(scratch_tmp),
        "FAKE_CODEX_STREAM_TEXT": nested_stream,
    }
    first = subprocess.run(
        ["bash", "-c", 'QUESTION="First"\n' + step2 + "\n" + step3],
        cwd=repo_cwd,
        env=base_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert first.returncode == 0, first.stderr
    m_tid = re.search(r"^CODEX_ASK_THREAD=(.+)$", first.stdout, re.MULTILINE)
    assert m_tid is not None and m_tid.group(1) == thread_id
    assert "Codex (codex/gpt-6.3-astra) answer" in first.stdout

    # Two top-level thread.started events still fail closed with empty CODEX_ASK_THREAD=.
    dup_stream = (
        f'{{"type": "thread.started", "thread_id": "{thread_id}"}}\n'
        '{"type": "thread.started", "thread_id": "01999999-9999-7999-8999-999999999999"}\n'
    )
    ambig = subprocess.run(
        ["bash", "-c", 'QUESTION="Dup"\n' + step2 + "\n" + step3],
        cwd=repo_cwd,
        env={**base_env, "FAKE_CODEX_STREAM_TEXT": dup_stream},
        capture_output=True,
        text=True,
        check=False,
    )
    assert ambig.returncode == 0
    assert "CODEX_ASK_THREAD=\n" in ambig.stdout
    assert "Codex (model unverified) answer" in ambig.stdout

    # 2. Piped-context Option executed across separate launch and Step 3 subprocesses.
    notes = tmp_path / "notes.md"
    notes.write_text("piped architecture context payload\n", encoding="utf-8")
    p_pipe = subprocess.run(
        ["bash", "-c", piped_block],
        cwd=repo_cwd,
        env={
            **base_env,
            "CONTEXT_FILE": str(notes),
            "QUESTION": "Summarize piped notes",
            "EXPECTED_STDIN_SUBSTR": "piped architecture context payload",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_pipe.returncode == 0, p_pipe.stderr
    pipe_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_pipe.stdout, re.MULTILINE)
    assert pipe_dir is not None
    p_pipe_relay = subprocess.run(
        ["bash", "-c", step3],
        cwd=repo_cwd,
        env={**base_env, "ASK_DIR": pipe_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_pipe_relay.returncode == 0, p_pipe_relay.stderr
    assert "Codex (codex/gpt-6.3-astra) answer" in p_pipe_relay.stdout
    assert "42 is the attributed answer." in p_pipe_relay.stdout
    assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []

    # 3. Same-thread follow-up resume Option executed across separate launch + Step 3 subprocesses.
    resume_env = {
        **base_env,
        "THREAD_ID": m_tid.group(1),
        "QUESTION": "Follow-up question",
        "EXPECTED_RESUME_THREAD": thread_id,
        "EXPECTED_RESUME_PROMPT": "Follow-up question",
    }
    p_res = subprocess.run(
        ["bash", "-c", resume_block],
        cwd=repo_cwd,
        env=resume_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_res.returncode == 0, p_res.stderr
    res_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_res.stdout, re.MULTILINE)
    assert res_dir is not None
    p_res_relay = subprocess.run(
        ["bash", "-c", step3],
        cwd=repo_cwd,
        env={**resume_env, "ASK_DIR": res_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_res_relay.returncode == 0, p_res_relay.stderr
    assert "Codex (codex/gpt-6.3-astra) answer" in p_res_relay.stdout
    assert "42 is the attributed answer." in p_res_relay.stdout
    assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []

    # Swapped-position negative case: distractor UUID in session position + expected UUID in prompt position.
    p_swapped = subprocess.run(
        ["bash", "-c", resume_block],
        cwd=repo_cwd,
        env={
            **resume_env,
            "THREAD_ID": "01999999-9999-7999-8999-999999999999",
            "QUESTION": thread_id,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_swapped.returncode == 0
    swapped_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_swapped.stdout, re.MULTILINE)
    assert swapped_dir is not None
    p_swapped_relay = subprocess.run(
        ["bash", "-c", step3],
        cwd=repo_cwd,
        env={**resume_env, "ASK_DIR": swapped_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_swapped_relay.returncode == 2
    assert "wrong resume session positional" in p_swapped_relay.stderr

    # Empty THREAD_ID refuses immediately before invoking codex.
    invoked_marker = tmp_path / "empty-tid-invoked"
    p_empty_tid = subprocess.run(
        ["bash", "-c", resume_block],
        cwd=repo_cwd,
        env={**resume_env, "THREAD_ID": "", "FAKE_CODEX_INVOKED_MARKER": str(invoked_marker)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_empty_tid.returncode == 1
    assert not invoked_marker.exists()

    # 4. Workspace-write network Option boundary + retained exit-fd symlink defense.
    p_ws = subprocess.run(
        ["bash", "-c", ws_write_block],
        cwd=repo_cwd,
        env={**base_env, "QUESTION": "Fetch spec", "EXPECT_WORKSPACE_WRITE": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_ws.returncode == 0, p_ws.stderr
    ws_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_ws.stdout, re.MULTILINE)
    assert ws_dir is not None
    assert list(scratch_tmp.iterdir()) == []
    p_ws_relay = subprocess.run(
        ["bash", "-c", step3],
        cwd=repo_cwd,
        env={**base_env, "ASK_DIR": ws_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_ws_relay.returncode == 0, p_ws_relay.stderr
    assert "Codex (codex/gpt-6.3-astra) answer" in p_ws_relay.stdout
    assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []

    # Simulated child replacing `$ASK_DIR/exit` with a symlink to an external victim file:
    # retained fd 9 must not overwrite `victim`, and Step 3 must refuse the symlink.
    victim = tmp_path / "victim.txt"
    victim.write_text("INTACT\n", encoding="utf-8")
    p_sym = subprocess.run(
        ["bash", "-c", ws_write_block],
        cwd=repo_cwd,
        env={
            **base_env,
            "QUESTION": "Attempt symlink swap",
            "EXPECT_WORKSPACE_WRITE": "1",
            "SIMULATE_EXIT_SYMLINK_TARGET": str(victim),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_sym.returncode == 0
    assert victim.read_text(encoding="utf-8") == "INTACT\n"
    sym_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_sym.stdout, re.MULTILINE)
    assert sym_dir is not None
    p_sym_relay = subprocess.run(
        ["bash", "-c", step3],
        cwd=repo_cwd,
        env={**base_env, "ASK_DIR": sym_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_sym_relay.returncode == 1
    assert "refusing symlinked capture file exit" in p_sym_relay.stderr
    assert victim.read_text(encoding="utf-8") == "INTACT\n"


def test_codex_ask_failed_allocation_and_unverified_directory_cleanup_safety(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")[0]
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")[0]
    long_block = _section_bash_blocks(markdown, "## Long-running delegations")[0]

    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, "01912117-4444-7444-8444-444444444444", "gpt-6.3-astra"
    )
    invoked = tmp_path / "codex-invoked.marker"

    # 1. Failed allocation (nonexistent HOME and unwritable HOME/.cache) must stop before running codex.
    blocking_home = tmp_path / "blocked-home"
    blocking_home.mkdir()
    (blocking_home / ".cache").write_text("file-blocking-mkdir\n", encoding="utf-8")
    for launch_name, launch_script in (("foreground", step2), ("background", long_block)):
        for bad_home in ("", str(tmp_path / "no-such-home"), str(blocking_home)):
            proc = subprocess.run(
                ["bash", "-c", 'QUESTION="Should not run"\n' + launch_script],
                cwd=tmp_path,
                env={
                    "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                    "HOME": bad_home,
                    "CODEX_HOME": str(codex_home),
                    "FAKE_CODEX_INVOKED_MARKER": str(invoked),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 1, (launch_name, bad_home, proc.stdout, proc.stderr)
            assert not invoked.exists(), (launch_name, bad_home)

    # 2. Step 3 refuses to delete an unrelated directory or an unowned cache subdirectory.
    valid_home = tmp_path / "valid-home"
    (valid_home / ".cache" / "cpp-codex-ask").mkdir(parents=True)
    unrelated_dir = tmp_path / "unrelated-user-data"
    unrelated_dir.mkdir()
    sentinel_file = unrelated_dir / "precious.txt"
    sentinel_file.write_text("do-not-delete\n", encoding="utf-8")

    unowned_cache_subdir = valid_home / ".cache" / "cpp-codex-ask" / "unowned"
    unowned_cache_subdir.mkdir()
    unowned_sentinel = unowned_cache_subdir / "keep.txt"
    unowned_sentinel.write_text("keep\n", encoding="utf-8")

    for rejected_dir in (unrelated_dir, unowned_cache_subdir):
        r_bad = subprocess.run(
            ["bash", "-c", step3],
            cwd=tmp_path,
            env={
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(valid_home),
                "CODEX_HOME": str(codex_home),
                "ASK_DIR": str(rejected_dir),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_bad.returncode == 1
        assert "not an owned codex-ask capture directory" in r_bad.stderr
    assert sentinel_file.read_text(encoding="utf-8") == "do-not-delete\n"
    assert unowned_sentinel.read_text(encoding="utf-8") == "keep\n"

    # 3. Unexpected extra file inside an owned capture directory survives known-file cleanup + rmdir.
    owned_dir = valid_home / ".cache" / "cpp-codex-ask" / "ask.owned1"
    owned_dir.mkdir()
    (owned_dir / ".codex-ask-owner").write_text("", encoding="utf-8")
    (owned_dir / "exit").write_text("0\n", encoding="utf-8")
    (owned_dir / "answer.txt").write_text("ok\n", encoding="utf-8")
    (owned_dir / "stream.jsonl").write_text("{}\n", encoding="utf-8")
    unexpected = owned_dir / "unexpected.note"
    unexpected.write_text("survive\n", encoding="utf-8")

    r_owned = subprocess.run(
        ["bash", "-c", step3],
        cwd=tmp_path,
        env={
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(valid_home),
            "CODEX_HOME": str(codex_home),
            "ASK_DIR": str(owned_dir),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_owned.returncode == 0, r_owned.stderr
    assert unexpected.read_text(encoding="utf-8") == "survive\n"
    assert not (owned_dir / "answer.txt").exists()


@requires_codex
def test_real_codex_cli_accepts_documented_resume_positionals_and_options(tmp_path: Path) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    resume_block = _section_bash_blocks(markdown, "## Options")[1]
    cmd_lines = [
        line.rstrip("\\").strip()
        for line in resume_block.splitlines()
        if line.strip().startswith(("codex exec", "-o "))
    ]
    full_cmd = " ".join(cmd_lines)
    assert '"$THREAD_ID" "$QUESTION"' in full_cmd

    env = {
        **os.environ,
        "ASK_DIR": str(tmp_path),
        "THREAD_ID": "01912117-3333-7333-8333-333333333333",
        "QUESTION": "Follow-up question",
    }
    proc_ok = subprocess.run(
        ["bash", "-c", f"{full_cmd} --help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr
    assert "Usage: codex exec resume" in proc_ok.stdout

    # Negative controls on the real CLI parser: extra 3rd positional or `--sandbox` after `resume` fail.
    proc_extra_pos = subprocess.run(
        ["bash", "-c", f'{full_cmd} "extra-third-positional" --help'],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_extra_pos.returncode != 0

    misplaced_sandbox = full_cmd.replace("--sandbox read-only ", "").replace(
        "resume ", "resume --sandbox read-only ", 1
    )
    proc_misplaced = subprocess.run(
        ["bash", "-c", f"{misplaced_sandbox} --help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_misplaced.returncode != 0


@pytest.mark.parametrize("plugin_root_mode", ["unset", "empty"])
def test_unset_or_empty_claude_plugin_root_skips_root_lookup_across_commands_and_drivers(
    tmp_path: Path, plugin_root_mode: str
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")[0]

    home_dir = tmp_path / "empty-home"
    ask_dir = home_dir / ".cache" / "cpp-codex-ask" / "ask.manual"
    ask_dir.mkdir(parents=True)
    (ask_dir / ".codex-ask-owner").write_text("", encoding="utf-8")
    (ask_dir / "answer.txt").write_text("42\n", encoding="utf-8")
    (ask_dir / "stream.jsonl").write_text(
        json.dumps({"type": "thread.started", "thread_id": "t1"}) + "\n",
        encoding="utf-8",
    )
    (ask_dir / "exit").write_text("0\n", encoding="utf-8")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home_dir),
        "CODEX_HOME": str(tmp_path / "codex-home"),
        "ASK_DIR": str(ask_dir),
    }
    if plugin_root_mode == "empty":
        env["CLAUDE_PLUGIN_ROOT"] = ""

    probe_guard = (
        '[() { for a in "$@"; do case "$a" in /scripts/*) echo "PROBED_ROOT:$a" >&2; exit 99;; esac; done;'
        ' builtin [ "$@"; }\n'
    )
    proc = subprocess.run(
        ["bash", "-c", probe_guard + step3 + '\nprintf "CM=%s\\n" "${CM_RECEIPT:-}"\n'],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "PROBED_ROOT" not in proc.stderr
    assert "CM=\n" in proc.stdout

    present_plugin = tmp_path / "plugin"
    (present_plugin / "scripts").mkdir(parents=True)
    fake_inst = present_plugin / "scripts" / "flow-helpers-install.sh"
    fake_inst.write_text('#!/usr/bin/env bash\nprintf "ARGS=%s\\n" "$*"\nexit 0\n', encoding="utf-8")
    fake_inst.chmod(fake_inst.stat().st_mode | stat.S_IXUSR)
    fake_cm = present_plugin / "scripts" / "counter-model-receipt.py"
    fake_cm.write_text("# stub\n", encoding="utf-8")

    # Exercise re-vendored delegated driver CM_RECEIPT fallback lines directly.
    for driver_rel in (
        ".claude/commands/codex/auto.md",
        ".claude/commands/copilot/auto.md",
        ".claude/commands/gemma/auto.md",
        ".claude/commands/qwen/auto.md",
    ):
        driver_lines = [
            line.strip()
            for line in (ROOT / driver_rel).read_text(encoding="utf-8").splitlines()
            if 'CM_RECEIPT="${CLAUDE_PLUGIN_ROOT:+' in line
        ]
        assert driver_lines, driver_rel
        for snippet in driver_lines:
            r_unset = subprocess.run(
                [
                    "bash",
                    "-c",
                    probe_guard + 'CM_RECEIPT="$HOME/.claude/scripts/counter-model-receipt.py"\n'
                    + snippet
                    + '\nprintf "CM=%s\\n" "$CM_RECEIPT"\n',
                ],
                cwd=tmp_path,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert r_unset.returncode == 0
            assert "PROBED_ROOT" not in r_unset.stderr
            assert "CM=\n" in r_unset.stdout

            r_set = subprocess.run(
                [
                    "bash",
                    "-c",
                    probe_guard + 'CM_RECEIPT="$HOME/.claude/scripts/counter-model-receipt.py"\n'
                    + snippet
                    + '\nprintf "CM=%s\\n" "$CM_RECEIPT"\n',
                ],
                cwd=tmp_path,
                env={**env, "CLAUDE_PLUGIN_ROOT": str(present_plugin)},
                capture_output=True,
                text=True,
                check=False,
            )
            assert r_set.returncode == 0
            assert f"CM={fake_cm}\n" in r_set.stdout

    for doc_rel, expected_arg in (
        (".claude/commands/flow/doctor.md", "--check"),
        (".claude/commands/flow/repair.md", ""),
    ):
        doc_text = (ROOT / doc_rel).read_text(encoding="utf-8")
        plugin_cmds = [
            line.strip()
            for line in doc_text.splitlines()
            if "flow-helpers-install.sh" in line and "CLAUDE_PLUGIN_ROOT:+" in line
        ]
        assert len(plugin_cmds) == 1
        r_absent = subprocess.run(
            ["bash", "-c", probe_guard + plugin_cmds[0]],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_absent.returncode == 127
        r_missing_file = subprocess.run(
            ["bash", "-c", probe_guard + plugin_cmds[0]],
            cwd=tmp_path,
            env={**env, "CLAUDE_PLUGIN_ROOT": str(tmp_path / "no-such-plugin")},
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_missing_file.returncode == 127
        r_present = subprocess.run(
            ["bash", "-c", probe_guard + plugin_cmds[0]],
            cwd=tmp_path,
            env={**env, "CLAUDE_PLUGIN_ROOT": str(present_plugin)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_present.returncode == 0
        assert f"ARGS={expected_arg}" in r_present.stdout


def test_review_runner_and_finish_gate_never_execute_cwd_main_py_when_helpers_absent(
    tmp_path: Path,
) -> None:
    sentinel = tmp_path / "main-executed.sentinel"
    (tmp_path / "__main__.py").write_text(
        f"import pathlib; pathlib.Path({str(sentinel)!r}).write_text('pwned')\n",
        encoding="utf-8",
    )
    isolated_scripts = tmp_path / "isolated-scripts"
    isolated_scripts.mkdir()
    shutil.copyfile(ROOT / "scripts" / "codex-review-run.sh", isolated_scripts / "codex-review-run.sh")
    shutil.copyfile(ROOT / "scripts" / "flow-finish-gate.sh", isolated_scripts / "flow-finish-gate.sh")
    shutil.copyfile(ROOT / "scripts" / "gate-lib.sh", isolated_scripts / "gate-lib.sh")

    empty_home = tmp_path / "empty-home"
    empty_home.mkdir()
    disposable_diff = tmp_path / "disposable.diff"
    disposable_diff.write_text("diff\n", encoding="utf-8")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(empty_home),
        "CLAUDE_PLUGIN_ROOT": "",
        "FLOW_GATE_CPP_DIR": "",
        "TMPDIR": str(tmp_path),
        "DIFF_FILE": str(disposable_diff),
    }

    (tmp_path / "docs" / "measurements" / "counter-model").mkdir(parents=True)
    r_gate = subprocess.run(
        ["bash", str(isolated_scripts / "flow-finish-gate.sh"), "--enrolment-only"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_gate.returncode != 0
    assert "unknown:" in r_gate.stdout
    assert not sentinel.exists()

    runner_text = (isolated_scripts / "codex-review-run.sh").read_text(encoding="utf-8")
    start = runner_text.index("# A pinned bundle may contain mismatched helper versions")
    snippet = "\n".join(runner_text[start:].splitlines()[:17])
    r_rev = subprocess.run(
        ["bash", "-c", snippet],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_rev.returncode == 1
    assert "finding kinds unavailable" in r_rev.stderr
    assert not disposable_diff.exists()
    assert not sentinel.exists()


@requires_git
def test_no_executable_or_inline_fallback_expands_unset_claude_plugin_root_to_root(
    tmp_path: Path,
) -> None:
    tracked = _tracked_relpaths(ROOT)
    offenders, counts = _find_unguarded_plugin_root_lines(ROOT, tracked)
    assert counts["commands"] >= 110, counts
    assert counts["templates"] >= 5, counts
    assert counts["scripts"] >= 40, counts
    assert offenders == [], "Unguarded CLAUDE_PLUGIN_ROOT path expansions:\n" + "\n".join(offenders)

    # Tracked-inventory isolation: an untracked neighbour under `.claude/commands/` is ignored.
    disposable_repo = tmp_path / "tracked-repo"
    git_env = init_disposable_repository(disposable_repo)
    (disposable_repo / ".claude" / "commands" / "fam").mkdir(parents=True)
    (disposable_repo / ".claude" / "commands" / "fam" / "clean.md").write_text(
        "# Clean\n\nOn exit 127 try `${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/ok.py}`.\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(disposable_repo), "add", "."], env=git_env, check=True)
    subprocess.run(
        ["git", "-C", str(disposable_repo), "commit", "-qm", "init"], env=git_env, check=True
    )
    (disposable_repo / ".claude" / "commands" / "fam" / "_transient_probe.md").write_text(
        "# Transient\n\n```bash\nX=\"${CLAUDE_PLUGIN_ROOT}/scripts/transient.py\"\n```\n",
        encoding="utf-8",
    )
    disp_offenders, disp_counts = _find_unguarded_plugin_root_lines(
        disposable_repo, _tracked_relpaths(disposable_repo)
    )
    assert disp_counts["commands"] == 1
    assert disp_offenders == []

    # Negative controls on a fixture-owned inventory:
    # - actual previous directory-only expressions (`flow-finish-gate.sh` and `flow/auto.md`)
    # - filename-bearing actionable prose and bash fence
    # - descriptive inline prose with filename (must remain clean)
    # - non-shell code fence (must remain clean)
    fix_root = tmp_path / "neg-fixture"
    (fix_root / ".claude" / "commands" / "fam").mkdir(parents=True)
    (fix_root / "scripts").mkdir()
    (fix_root / ".claude" / "commands" / "fam" / "bad.md").write_text(
        "# Doc\n\n"
        "Legacy caches bundle `${CLAUDE_PLUGIN_ROOT}/scripts/foo.sh` until uninstalled.\n\n"
        "On exit 127 try `${CLAUDE_PLUGIN_ROOT}/scripts/bad-inline.py`.\n\n"
        "Check (`${CLAUDE_PLUGIN_ROOT}/scripts/`, then the CPP checkout).\n\n"
        "```text\n${CLAUDE_PLUGIN_ROOT}/scripts/not-bash-fence.py\n```\n\n"
        '```bash\nX="${CLAUDE_PLUGIN_ROOT:-}/scripts/bad-bash.py"\n```\n',
        encoding="utf-8",
    )
    (fix_root / "scripts" / "bad.sh").write_text(
        "#!/usr/bin/env bash\n"
        '[[ -f "$_gate_lib_dir/gate-lib.sh" ]] || _gate_lib_dir="${CLAUDE_PLUGIN_ROOT:-}/scripts"\n'
        '[ -n "${CLAUDE_PLUGIN_ROOT:-}" ] || true\n'
        'Y="$CLAUDE_PLUGIN_ROOT/scripts/still-unguarded.py"\n',
        encoding="utf-8",
    )
    bad_hits, _ = _find_unguarded_plugin_root_lines(
        fix_root,
        [".claude/commands/fam/bad.md", "scripts/bad.sh"],
    )
    assert bad_hits == [
        ".claude/commands/fam/bad.md:5: On exit 127 try `${CLAUDE_PLUGIN_ROOT}/scripts/bad-inline.py`.",
        ".claude/commands/fam/bad.md:7: Check (`${CLAUDE_PLUGIN_ROOT}/scripts/`, then the CPP checkout).",
        '.claude/commands/fam/bad.md:14: X="${CLAUDE_PLUGIN_ROOT:-}/scripts/bad-bash.py"',
        'scripts/bad.sh:2: [[ -f "$_gate_lib_dir/gate-lib.sh" ]] || _gate_lib_dir="${CLAUDE_PLUGIN_ROOT:-}/scripts"',
        'scripts/bad.sh:4: Y="$CLAUDE_PLUGIN_ROOT/scripts/still-unguarded.py"',
    ]
