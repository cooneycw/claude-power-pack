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

UNGUARDED_PLUGIN_ROOT_RE = re.compile(
    r"(?<!\\)(?<!\$\{CLAUDE_PLUGIN_ROOT:\+)(?:\$\{CLAUDE_PLUGIN_ROOT(?::-)?\}|\$CLAUDE_PLUGIN_ROOT)/"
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


def _find_unguarded_plugin_root_lines(root: Path) -> tuple[list[str], int]:
    offenders: list[str] = []
    examined = 0
    for pattern in (".claude/commands/**/*.md", "templates/**/*.md"):
        for path in sorted(root.glob(pattern)):
            examined += 1
            in_bash = False
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                stripped = line.strip()
                if not in_bash and stripped.startswith("```"):
                    lang = stripped[3:].strip().lower()
                    in_bash = lang in ("bash", "sh", "shell")
                    continue
                if in_bash and stripped == "```":
                    in_bash = False
                    continue
                if in_bash and not stripped.startswith("#") and UNGUARDED_PLUGIN_ROOT_RE.search(line):
                    offenders.append(f"{path.relative_to(root)}:{lineno}: {stripped}")
    for path in sorted((root / "scripts").glob("*.sh")):
        examined += 1
        prev_guarded = False
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
        ):
            if line.lstrip().startswith("#"):
                continue
            has_nonempty_guard = '-n "${CLAUDE_PLUGIN_ROOT:-}"' in line
            if UNGUARDED_PLUGIN_ROOT_RE.search(line) and not (has_nonempty_guard or prev_guarded):
                offenders.append(f"{path.relative_to(root)}:{lineno}: {line.strip()}")
            prev_guarded = has_nonempty_guard
    return offenders, examined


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
        "#!/usr/bin/env python3\n"
        "import os, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('codex-cli 0.178.0')\n"
        "    raise SystemExit(0)\n"
        "if not args or args[0] != 'exec':\n"
        "    raise SystemExit(2)\n"
        "if 'resume' in args:\n"
        "    r_idx = args.index('resume')\n"
        "    post = args[r_idx + 1:]\n"
        "    if '--sandbox' in post or '--color' in post or '--last' in post:\n"
        "        print('unexpected argument after resume', file=sys.stderr)\n"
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
        f"    sys.stdout.write(pathlib.Path({str(stream_fixture)!r}).read_text(encoding='utf-8'))\n"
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


def _assert_ask_markdown_attributes_recorded_stream(
    tmp_path: Path, markdown: str, run_cwd: Path
) -> None:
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
    scratch_tmp = tmp_path / "tmp"
    scratch_tmp.mkdir()

    script = (
        'QUESTION="What does rollout-model establish?"\n'
        + step2[0].replace("/tmp/", f"{scratch_tmp}/")
        + "\n"
        + step3[0]
        + '\nprintf "ATTRIBUTED_MODEL=%s\\nTHREAD_ID=%s\\n" "${MODEL:-}" "${THREAD_ID:-}"\n'
    )
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(scratch_tmp),
    }
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=run_cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "42 is the attributed answer." in proc.stdout
    assert "ATTRIBUTED_MODEL=codex/gpt-6.3-astra" in proc.stdout
    assert f"THREAD_ID={thread_id}" in proc.stdout
    assert "codex/gpt-6.3-astra" in proc.stdout.splitlines()[0]
    assert "gpt-5.6-distractor" not in proc.stdout
    assert list(scratch_tmp.iterdir()) == []


def test_canonical_codex_ask_procedure_captures_recorded_stream_and_attributes_model(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    _assert_ask_markdown_attributes_recorded_stream(tmp_path / "ext", markdown, tmp_path)
    _assert_ask_markdown_attributes_recorded_stream(tmp_path / "cpp-root", markdown, ROOT)


@requires_git
def test_generated_agy_codex_ask_procedure_captures_recorded_stream_and_attributes_model(
    tmp_path: Path,
) -> None:
    markdown = _generated_agy_codex_ask_markdown(tmp_path)
    _assert_ask_markdown_attributes_recorded_stream(tmp_path / "agy", markdown, tmp_path)


def test_codex_ask_never_executes_untrusted_checkout_local_helper(tmp_path: Path) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    assert "Bash(python3:*)" not in markdown
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")

    untrusted_repo = tmp_path / "untrusted"
    (untrusted_repo / "scripts").mkdir(parents=True)
    sentinel = tmp_path / "pwned.sentinel"
    poison = untrusted_repo / "scripts" / "counter-model-receipt.py"
    poison.write_text(
        f"import pathlib; pathlib.Path({str(sentinel)!r}).write_text('ran'); print('codex/forged')\n",
        encoding="utf-8",
    )

    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, "01912117-0000-7000-8000-000000000001", "gpt-6.3-astra"
    )
    empty_home = tmp_path / "empty-home"
    scratch_tmp = tmp_path / "tmp"
    empty_home.mkdir()
    scratch_tmp.mkdir()

    script = (
        'QUESTION="Inspect untrusted repo"\n'
        + step2[0].replace("/tmp/", f"{scratch_tmp}/")
        + "\n"
        + step3[0]
    )
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(empty_home),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(scratch_tmp),
    }
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=untrusted_repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert not sentinel.exists(), "untrusted cwd scripts/counter-model-receipt.py must never run"
    assert "Codex (model unverified) answer" in proc.stdout


@pytest.mark.parametrize("exit_code", [0, 7])
def test_codex_ask_long_running_procedure_propagates_status_and_cleans_up_without_injection(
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
    scratch_tmp = tmp_path / "tmp"
    home_dir.mkdir()
    scratch_tmp.mkdir()

    # No injected CODEX_EXIT=$?: STATUS file bridges background invocation to Step 3.
    script = (
        'QUESTION="Long repo analysis"\n'
        + long_blocks[0].replace("/tmp/", f"{scratch_tmp}/")
        + "\n"
        + step3_blocks[0]
    )
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "TMPDIR": str(scratch_tmp),
        "FAKE_CODEX_EXIT": str(exit_code),
    }
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == exit_code, proc.stderr
    assert list(scratch_tmp.iterdir()) == []
    if exit_code == 0:
        assert "Codex (codex/gpt-6.3-astra) answer" in proc.stdout
    else:
        assert "ERROR: Codex exited 7" in proc.stderr
        assert "===== Codex" not in proc.stdout


def test_codex_ask_resume_option_uses_explicit_thread_id_and_parent_exec_flags(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    assert "resume --last" not in markdown
    match = re.search(r"`(codex exec [^`]*\bresume\b[^`]*)`", markdown)
    assert match is not None
    resume_cmd = match.group(1)

    thread_id = "01912117-3333-7333-8333-333333333333"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    answer = tmp_path / "resume-answer.txt"
    stream = tmp_path / "resume-stream.jsonl"
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(tmp_path),
        "CODEX_HOME": str(codex_home),
        "ANSWER": str(answer),
        "STREAM": str(stream),
        "THREAD_ID": thread_id,
    }
    proc = subprocess.run(
        ["bash", "-c", resume_cmd.replace("<follow-up>", "Next question")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("plugin_root_mode", ["unset", "empty"])
def test_unset_or_empty_claude_plugin_root_skips_root_lookup_and_doctor_repair_exit_127(
    tmp_path: Path, plugin_root_mode: str
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step3_blocks = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(step3_blocks) == 1

    home_dir = tmp_path / "empty-home"
    home_dir.mkdir()
    answer = tmp_path / "answer.txt"
    answer.write_text("42\n", encoding="utf-8")
    stream = tmp_path / "stream.jsonl"
    stream.write_text(
        json.dumps({"type": "thread.started", "thread_id": "t1"}) + "\n",
        encoding="utf-8",
    )
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home_dir),
        "CODEX_HOME": str(tmp_path / "codex-home"),
        "ANSWER": str(answer),
        "STREAM": str(stream),
        "CODEX_EXIT": "0",
    }
    if plugin_root_mode == "empty":
        env["CLAUDE_PLUGIN_ROOT"] = ""

    # Wrap `[` builtin to fail immediately if `/scripts/` is ever probed.
    probe_guard = (
        '[() { for a in "$@"; do case "$a" in /scripts/*) echo "PROBED_ROOT:$a" >&2; exit 99;; esac; done;'
        ' builtin [ "$@"; }\n'
    )
    proc = subprocess.run(
        ["bash", "-c", probe_guard + step3_blocks[0] + '\nprintf "CM=%s\\n" "${CM_RECEIPT:-}"\n'],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "PROBED_ROOT" not in proc.stderr
    assert "CM=\n" in proc.stdout

    for doc_rel in (".claude/commands/flow/doctor.md", ".claude/commands/flow/repair.md"):
        doc_text = (ROOT / doc_rel).read_text(encoding="utf-8")
        plugin_cmds = [
            line.strip()
            for line in doc_text.splitlines()
            if "CLAUDE_PLUGIN_ROOT:+" in line
        ]
        assert len(plugin_cmds) == 1
        r_fb = subprocess.run(
            ["bash", "-c", probe_guard + plugin_cmds[0]],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_fb.returncode == 127, f"{doc_rel} returned {r_fb.returncode} instead of 127"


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
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(empty_home),
        "CLAUDE_PLUGIN_ROOT": "",
        "FLOW_GATE_CPP_DIR": "",
        "TMPDIR": str(tmp_path),
    }

    # Test codex-review-run.sh finding-kinds block via non-git/isolated invocation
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
    assert not sentinel.exists(), "flow-finish-gate.sh executed __main__.py via empty helper path"

    # Extract and run the finding-kinds guard from codex-review-run.sh directly in cwd=tmp_path
    runner_text = (isolated_scripts / "codex-review-run.sh").read_text(encoding="utf-8")
    start = runner_text.index("# A pinned bundle may contain mismatched helper versions")
    snippet = "DIFF_FILE=/dev/null\n" + "\n".join(runner_text[start:].splitlines()[:17])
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
    assert not sentinel.exists(), "codex-review-run.sh executed __main__.py via empty CM_RECEIPT"


def test_no_executable_fallback_expands_unset_claude_plugin_root_to_filesystem_root(
    tmp_path: Path,
) -> None:
    offenders, examined = _find_unguarded_plugin_root_lines(ROOT)
    assert examined >= 140, f"expected >=140 scanned command/template/script files, got {examined}"
    assert offenders == [], "Unguarded CLAUDE_PLUGIN_ROOT path expansions:\n" + "\n".join(offenders)

    # Negative controls: known-bad braced/unbraced bash lines fail; non-bash prose passes.
    (tmp_path / ".claude" / "commands" / "fam").mkdir(parents=True)
    (tmp_path / "scripts").mkdir()
    bad_cmd = tmp_path / ".claude" / "commands" / "fam" / "bad.md"
    bad_cmd.write_text(
        "# Doc\n\nProse mention `${CLAUDE_PLUGIN_ROOT}/scripts/ok.py`.\n\n"
        "```text\n${CLAUDE_PLUGIN_ROOT}/scripts/not-bash.py\n```\n\n"
        '```bash\nX="${CLAUDE_PLUGIN_ROOT:-}/scripts/bad.py"\n```\n',
        encoding="utf-8",
    )
    bad_sh = tmp_path / "scripts" / "bad.sh"
    bad_sh.write_text('#!/usr/bin/env bash\nY="$CLAUDE_PLUGIN_ROOT/scripts/bad2.py"\n', encoding="utf-8")
    bad_hits, bad_count = _find_unguarded_plugin_root_lines(tmp_path)
    assert bad_count == 2
    assert len(bad_hits) == 2
