"""Regression tests for `/codex:ask` stream attribution and `CLAUDE_PLUGIN_ROOT` guards (#2117)."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from lib import antigravity_commands as agy_cmd
from lib import antigravity_skills as agy_skills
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

UNGUARDED_PLUGIN_ROOT_RE = re.compile(
    r"(?<!\\)(?<!\$\{CLAUDE_PLUGIN_ROOT:\+)(?:\$\{CLAUDE_PLUGIN_ROOT(?::-)?\}|\$CLAUDE_PLUGIN_ROOT)/scripts/[A-Za-z0-9_.<>-]+"
)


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


def _find_unguarded_plugin_root_lines(root: Path) -> tuple[list[str], dict[str, int]]:
    offenders: list[str] = []
    counts = {"commands": 0, "templates": 0, "scripts": 0}
    for bucket, pattern in (
        ("commands", ".claude/commands/**/*.md"),
        ("templates", "templates/**/*.md"),
    ):
        for path in sorted(root.glob(pattern)):
            counts[bucket] += 1
            in_fence = False
            in_bash = False
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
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
                    if in_bash and not stripped.startswith("#") and UNGUARDED_PLUGIN_ROOT_RE.search(line):
                        offenders.append(f"{path.relative_to(root)}:{lineno}: {stripped}")
                else:
                    if UNGUARDED_PLUGIN_ROOT_RE.search(line):
                        offenders.append(f"{path.relative_to(root)}:{lineno}: {stripped}")
    for path in sorted((root / "scripts").glob("*.sh")):
        counts["scripts"] += 1
        in_guarded_if = False
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
        ):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if stripped.startswith("if ") and '-n "${CLAUDE_PLUGIN_ROOT:-}"' in stripped and "then" in stripped:
                in_guarded_if = True
            elif in_guarded_if and stripped in ("fi", "else") or stripped.startswith("elif "):
                in_guarded_if = False
            if UNGUARDED_PLUGIN_ROOT_RE.search(line) and not in_guarded_if:
                offenders.append(f"{path.relative_to(root)}:{lineno}: {stripped}")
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
        "import os, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('codex-cli 0.178.0')\n"
        "    raise SystemExit(0)\n"
        "if not args or args[0] != 'exec':\n"
        "    raise SystemExit(2)\n"
        "expected_resume_thread = os.environ.get('EXPECTED_RESUME_THREAD')\n"
        "if 'resume' in args:\n"
        "    r_idx = args.index('resume')\n"
        "    pre = args[1:r_idx]\n"
        "    post = args[r_idx + 1:]\n"
        "    if '--sandbox' in post or '--color' in post or '--last' in post:\n"
        "        print('unexpected argument after resume', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    if '--sandbox' not in pre or 'read-only' not in pre or '--color' not in pre or '--json' not in post:\n"
        "        print('missing required resume flags', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    if expected_resume_thread and expected_resume_thread not in post:\n"
        "        print('missing or wrong resume thread id', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "print('Codex private config omitted source keys: tui', file=sys.stderr)\n"
        "exit_code = int(os.environ.get('FAKE_CODEX_EXIT', '0'))\n"
        "out_path = None\n"
        "as_json = '--json' in args\n"
        "for idx, tok in enumerate(args):\n"
        "    if tok in ('--output-last-message', '-o') and idx + 1 < len(args):\n"
        "        out_path = pathlib.Path(args[idx + 1])\n"
        "if out_path is not None:\n"
        "    out_path.write_text('42 is the attributed answer.\\n', encoding='utf-8')\n"
        "if as_json:\n"
        "    override = os.environ.get('FAKE_CODEX_STREAM_TEXT')\n"
        "    if override is not None:\n"
        "        sys.stdout.write(override)\n"
        "    else:\n"
        f"        sys.stdout.write(pathlib.Path({str(stream_fixture)!r}).read_text(encoding='utf-8'))\n"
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
    subprocess.check_call(["git", "-C", str(src), "init", "-q"])
    subprocess.check_call(["git", "-C", str(src), "add", "."])
    subprocess.check_call([
        "git",
        "-C",
        str(src),
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "source",
    ])
    commit = subprocess.check_output(
        ["git", "-C", str(src), "rev-parse", "HEAD"], text=True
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
    home_dir = tmp_path / "home"
    scripts_dir = home_dir / ".claude" / "scripts"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "counter-model-receipt.py").symlink_to(
        ROOT / "scripts" / "counter-model-receipt.py"
    )
    scratch_tmp = tmp_path / "tmp with spaces"
    scratch_tmp.mkdir()

    # Ambient STATUS and ERR files must never be read or deleted by foreground execution.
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
    # Separate Shell 1: run Step 2 verbatim (no /tmp rewrite, no injected print).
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

    # Separate Shell 2: run Step 3 verbatim passing only ASK_DIR from Shell 1's output.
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
    assert list(scratch_tmp.iterdir()) == []
    assert unrelated_status.is_file() and unrelated_err.is_file()
    return thread_id


def test_canonical_codex_ask_procedure_captures_recorded_stream_and_attributes_model(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    assert "Bash(tail:*)" not in markdown
    assert "Bash(python3:*)" not in markdown
    _assert_two_call_handoff_and_attribution(tmp_path / "ext", markdown, tmp_path)
    _assert_two_call_handoff_and_attribution(tmp_path / "cpp-root", markdown, ROOT)


@requires_git
def test_generated_agy_codex_ask_procedure_captures_recorded_stream_and_attributes_model(
    tmp_path: Path,
) -> None:
    markdown = _generated_agy_codex_ask_markdown(tmp_path)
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
    # Poison PYTHONPATH=. import module in cwd to verify `python3 -I` isolation.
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

    # Case A: no trusted helper installed -> model unverified, local helper not run.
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

    # Case B: trusted helper installed + PYTHONPATH=. in poisoned cwd -> python3 -I isolates imports.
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
def test_codex_ask_long_running_separate_shell_handoff_and_cleanup(
    tmp_path: Path, exit_code: int
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    long_blocks = _section_bash_blocks(markdown, "## Long-running delegations")
    step3_blocks = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(long_blocks) == 1
    assert len(step3_blocks) == 1

    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, "01912117-2222-7222-8222-222222222222", "gpt-6.3-astra"
    )
    home_dir = tmp_path / "home"
    scratch_tmp = tmp_path / "tmp space"
    home_dir.mkdir()
    scratch_tmp.mkdir()

    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "TMPDIR": str(scratch_tmp),
        "FAKE_CODEX_EXIT": str(exit_code),
    }
    # Separate Shell 1: launch background block verbatim and parse printed CODEX_ASK_DIR.
    p_bg = subprocess.run(
        ["bash", "-c", 'QUESTION="Long repo analysis"\n' + long_blocks[0]],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_bg.returncode == 0, p_bg.stderr
    m_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_bg.stdout, re.MULTILINE)
    assert m_dir is not None, p_bg.stdout
    ask_dir = m_dir.group(1)
    assert (Path(ask_dir) / "exit").is_file()

    # Separate Shell 2: relay via Step 3 passing only ASK_DIR.
    p_relay = subprocess.run(
        ["bash", "-c", step3_blocks[0]],
        cwd=tmp_path,
        env={**env, "ASK_DIR": ask_dir},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_relay.returncode == exit_code, p_relay.stderr
    assert list(scratch_tmp.iterdir()) == []
    if exit_code == 0:
        assert "Codex (codex/gpt-6.3-astra) answer" in p_relay.stdout
    else:
        assert "ERROR: Codex exited 7" in p_relay.stderr
        assert "===== Codex" not in p_relay.stdout


def test_codex_ask_resume_two_call_handoff_reordered_json_and_duplicate_thread_refusal(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    assert "resume --last" not in markdown
    match = re.search(r"`(codex exec [^`]*\bresume\b[^`]*)`", markdown)
    assert match is not None
    resume_cmd = match.group(1)

    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")[0]
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")[0]
    thread_id = "01912117-3333-7333-8333-333333333333"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    scratch_tmp = tmp_path / "tmp"
    scratch_tmp.mkdir()

    # Reordered JSON keys (`thread_id` before `type`) must still yield CODEX_ASK_THREAD.
    reordered_stream = (
        f'{{"thread_id": "{thread_id}", "type": "thread.started"}}\n'
        '{"type": "turn.completed"}\n'
    )
    base_env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(tmp_path / "home"),
        "CODEX_HOME": str(codex_home),
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "TMPDIR": str(scratch_tmp),
        "FAKE_CODEX_STREAM_TEXT": reordered_stream,
    }
    first = subprocess.run(
        ["bash", "-c", 'QUESTION="First"\n' + step2 + "\n" + step3],
        cwd=tmp_path,
        env=base_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert first.returncode == 0, first.stderr
    m_tid = re.search(r"^CODEX_ASK_THREAD=(.+)$", first.stdout, re.MULTILINE)
    assert m_tid is not None and m_tid.group(1) == thread_id

    # Follow-up call in a separate shell using emitted CODEX_ASK_THREAD.
    follow_dir = tmp_path / "follow-ask"
    follow_dir.mkdir()
    follow_env = {
        **base_env,
        "ASK_DIR": str(follow_dir),
        "THREAD_ID": m_tid.group(1),
        "EXPECTED_RESUME_THREAD": thread_id,
    }
    res_ok = subprocess.run(
        ["bash", "-c", resume_cmd.replace("<follow-up>", "Next question")],
        cwd=tmp_path,
        env=follow_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_ok.returncode == 0, res_ok.stderr
    assert (follow_dir / "answer.txt").is_file()
    assert (follow_dir / "stream.jsonl").is_file()

    # Negative case: wrong/distractor thread ID is rejected by the shim's resume check.
    res_bad = subprocess.run(
        ["bash", "-c", resume_cmd.replace("<follow-up>", "Next question")],
        cwd=tmp_path,
        env={**follow_env, "THREAD_ID": "01999999-9999-7999-8999-999999999999"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_bad.returncode != 0

    # Ambiguous stream with two thread.started events emits empty CODEX_ASK_THREAD=.
    dup_stream = (
        f'{{"type": "thread.started", "thread_id": "{thread_id}"}}\n'
        '{"type": "thread.started", "thread_id": "01999999-9999-7999-8999-999999999999"}\n'
    )
    ambig = subprocess.run(
        ["bash", "-c", 'QUESTION="Dup"\n' + step2 + "\n" + step3],
        cwd=tmp_path,
        env={**base_env, "FAKE_CODEX_STREAM_TEXT": dup_stream},
        capture_output=True,
        text=True,
        check=False,
    )
    assert ambig.returncode == 0
    assert "CODEX_ASK_THREAD=\n" in ambig.stdout
    assert "Codex (model unverified) answer" in ambig.stdout


@requires_codex
def test_real_codex_cli_accepts_documented_resume_flag_ordering(tmp_path: Path) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    match = re.search(r"`(codex exec [^`]*\bresume\b[^`]*)`", markdown)
    assert match is not None
    # Replace trailing `<follow-up>` + redirections with `--help` so real CLI parses parent+subcommand flags offline.
    prefix = match.group(1).split('"$THREAD_ID"', 1)[0]
    proc = subprocess.run(
        ["bash", "-c", f'ASK_DIR="{tmp_path}"\n{prefix} --help'],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Usage: codex exec resume" in proc.stdout


@pytest.mark.parametrize("plugin_root_mode", ["unset", "empty"])
def test_unset_or_empty_claude_plugin_root_skips_root_lookup_and_doctor_repair_exit_127(
    tmp_path: Path, plugin_root_mode: str
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")[0]

    home_dir = tmp_path / "empty-home"
    ask_dir = tmp_path / "ask-dir"
    home_dir.mkdir()
    ask_dir.mkdir()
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

    # Test doctor & repair across unset/empty (127), missing plugin file (127), and present plugin installer (0).
    present_plugin = tmp_path / "plugin"
    (present_plugin / "scripts").mkdir(parents=True)
    fake_inst = present_plugin / "scripts" / "flow-helpers-install.sh"
    fake_inst.write_text('#!/usr/bin/env bash\nprintf "ARGS=%s\\n" "$*"\nexit 0\n', encoding="utf-8")
    fake_inst.chmod(fake_inst.stat().st_mode | stat.S_IXUSR)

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


def test_no_executable_or_inline_fallback_expands_unset_claude_plugin_root_to_root(
    tmp_path: Path,
) -> None:
    offenders, counts = _find_unguarded_plugin_root_lines(ROOT)
    assert counts["commands"] >= 110, counts
    assert counts["templates"] >= 5, counts
    assert counts["scripts"] >= 40, counts
    assert offenders == [], "Unguarded CLAUDE_PLUGIN_ROOT path expansions:\n" + "\n".join(offenders)

    # Negative controls: inline prose command path, bash block, and unrelated preceding -n check all fail.
    (tmp_path / ".claude" / "commands" / "fam").mkdir(parents=True)
    (tmp_path / "templates").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / ".claude" / "commands" / "fam" / "bad.md").write_text(
        "# Doc\n\nOn exit 127 try `${CLAUDE_PLUGIN_ROOT}/scripts/bad-inline.py`.\n\n"
        "```text\n${CLAUDE_PLUGIN_ROOT}/scripts/not-bash-fence.py\n```\n\n"
        '```bash\nX="${CLAUDE_PLUGIN_ROOT:-}/scripts/bad-bash.py"\n```\n',
        encoding="utf-8",
    )
    (tmp_path / "scripts" / "bad.sh").write_text(
        '#!/usr/bin/env bash\n'
        '[ -n "${CLAUDE_PLUGIN_ROOT:-}" ] || true\n'
        'Y="$CLAUDE_PLUGIN_ROOT/scripts/still-unguarded.py"\n',
        encoding="utf-8",
    )
    bad_hits, _ = _find_unguarded_plugin_root_lines(tmp_path)
    assert len(bad_hits) == 3, bad_hits
