"""Regression tests for `/codex:ask` stream attribution and `CLAUDE_PLUGIN_ROOT` guards (#2117)."""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

from lib import antigravity_commands as agy_cmd
from lib import antigravity_skills as agy_skills
from lib.host_update.models import Revision

ROOT = Path(__file__).resolve().parents[1]
ASK_MD = ROOT / ".claude" / "commands" / "codex" / "ask.md"

UNGUARDED_PLUGIN_ROOT_RE = re.compile(r"(?<!\$\{CLAUDE_PLUGIN_ROOT:\+)\$\{CLAUDE_PLUGIN_ROOT(?::-)?\}/")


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


def _install_fake_codex_and_rollouts(tmp_path: Path, thread_id: str, model: str) -> tuple[Path, Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    fake_codex = bin_dir / "codex"
    fake_codex.write_text(
        "#!/usr/bin/env python3\n"
        "import json, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "if args == ['--version']:\n"
        "    print('codex-cli 0.178.0')\n"
        "    raise SystemExit(0)\n"
        "if not args or args[0] != 'exec':\n"
        "    raise SystemExit(2)\n"
        "print('Codex private config omitted source keys: tui', file=sys.stderr)\n"
        "out_path = None\n"
        "as_json = '--json' in args\n"
        "for idx, tok in enumerate(args):\n"
        "    if tok in ('--output-last-message', '-o') and idx + 1 < len(args):\n"
        "        out_path = pathlib.Path(args[idx + 1])\n"
        "if out_path is not None:\n"
        "    out_path.write_text('42 is the attributed answer.\\n', encoding='utf-8')\n"
        "if as_json:\n"
        f"    print(json.dumps({{'type': 'thread.started', 'thread_id': {thread_id!r}}}))\n"
        "    print(json.dumps({\n"
        "        'type': 'item.completed',\n"
        "        'item': {'type': 'agent_message', 'text': '42 is the attributed answer.'},\n"
        "    }))\n"
        "    print(json.dumps({'type': 'turn.completed'}))\n"
        "else:\n"
        "    print('plain progress output without json stream')\n",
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
        ]) + "\n",
        encoding="utf-8",
    )
    distractor_id = "newer-unrelated-thread"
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
        ]) + "\n",
        encoding="utf-8",
    )
    os.utime(target_rollout, (1_700_000_000, 1_700_000_000))
    os.utime(distractor, (1_700_000_999, 1_700_000_999))
    return bin_dir, codex_home


def _generated_agy_codex_ask_markdown(tmp_path: Path) -> str:
    src = tmp_path / "agy-source"
    files = {
        ".claude/commands/codex/ask.md": ASK_MD.read_bytes(),
        "scripts/check-md-relative-links.py": (ROOT / "scripts" / "check-md-relative-links.py").read_bytes(),
    }
    for rel, content in files.items():
        target = src / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    subprocess.check_call(["git", "-C", str(src), "init", "-q"])
    subprocess.check_call(["git", "-C", str(src), "add", "."])
    subprocess.check_call([
        "git", "-C", str(src),
        "-c", "user.name=Fixture",
        "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false",
        "commit", "-qm", "source",
    ])
    commit = subprocess.check_output(["git", "-C", str(src), "rev-parse", "HEAD"], text=True).strip()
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


@pytest.mark.parametrize("surface", ["canonical", "generated_agy"])
def test_codex_ask_procedure_captures_json_stream_and_attributes_answering_model(
    tmp_path: Path, surface: str
) -> None:
    markdown = (
        ASK_MD.read_text(encoding="utf-8")
        if surface == "canonical"
        else _generated_agy_codex_ask_markdown(tmp_path)
    )
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(step2) == 1
    assert len(step3) == 1

    bin_dir, codex_home = _install_fake_codex_and_rollouts(
        tmp_path, "thread-ask-2117", "gpt-6.3-astra"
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
        + '\nprintf "ATTRIBUTED_MODEL=%s\\n" "${MODEL:-}"\n'
    )
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(scratch_tmp),
    }
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "42 is the attributed answer." in proc.stdout
    assert "ATTRIBUTED_MODEL=codex/gpt-6.3-astra" in proc.stdout
    assert "codex/gpt-6.3-astra" in proc.stdout.splitlines()[0]
    assert "gpt-5.6-distractor" not in proc.stdout
    assert list(scratch_tmp.iterdir()) == []


def test_codex_ask_long_running_procedure_captures_json_stream_clean_of_stderr(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    long_blocks = _section_bash_blocks(markdown, "## Long-running delegations")
    step3_blocks = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(long_blocks) == 1
    assert len(step3_blocks) == 1

    bin_dir, codex_home = _install_fake_codex_and_rollouts(
        tmp_path, "thread-long-2117", "gpt-6.3-astra"
    )
    home_dir = tmp_path / "home"
    scratch_tmp = tmp_path / "tmp"
    home_dir.mkdir()
    scratch_tmp.mkdir()

    script = (
        'QUESTION="Long repo analysis"\n'
        + long_blocks[0].replace("/tmp/", f"{scratch_tmp}/")
        + "\nCODEX_EXIT=$?\n"
        + step3_blocks[0]
        + '\nprintf "LONG_MODEL=%s\\n" "${MODEL:-}"\n'
    )
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "TMPDIR": str(scratch_tmp),
    }
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "LONG_MODEL=codex/gpt-6.3-astra" in proc.stdout


@pytest.mark.parametrize("plugin_root_mode", ["unset", "empty"])
def test_unset_or_empty_claude_plugin_root_skips_fallback_in_codex_ask(
    tmp_path: Path, plugin_root_mode: str
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step3_blocks = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(step3_blocks) == 1
    attribution_block = step3_blocks[0]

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
    }
    if plugin_root_mode == "empty":
        env["CLAUDE_PLUGIN_ROOT"] = ""

    script = (
        attribution_block
        + '\nprintf "CM_RECEIPT=%s\\nMODEL=%s\\n" "${CM_RECEIPT:-}" "${MODEL:-}"\n'
    )
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "CM_RECEIPT=/scripts/" not in proc.stdout
    assert "MODEL=\n" in proc.stdout


def test_no_executable_fallback_expands_unset_claude_plugin_root_to_filesystem_root() -> None:
    offenders: list[str] = []
    for pattern in (".claude/commands/**/*.md", "templates/**/*.md"):
        for path in sorted(ROOT.glob(pattern)):
            in_fence = False
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.strip().startswith("```"):
                    in_fence = not in_fence
                    continue
                if in_fence and UNGUARDED_PLUGIN_ROOT_RE.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{lineno}: {line.strip()}")
    for path in sorted((ROOT / "scripts").glob("*")):
        if not path.is_file():
            continue
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
        ):
            if line.lstrip().startswith("#"):
                continue
            if UNGUARDED_PLUGIN_ROOT_RE.search(line):
                offenders.append(f"{path.relative_to(ROOT)}:{lineno}: {line.strip()}")
    assert offenders == [], "Unguarded CLAUDE_PLUGIN_ROOT path expansions:\n" + "\n".join(offenders)
