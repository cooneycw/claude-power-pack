"""Regression tests for `/codex:ask` stream attribution and `CLAUDE_PLUGIN_ROOT` guards (#2117)."""
from __future__ import annotations

import json
import os
import re
import shlex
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
from lib.skill_command_builder import split_frontmatter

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
    r"(?<!\\)(?<!\$\{CLAUDE_PLUGIN_ROOT:\+)"
    r"(?:\$\{CLAUDE_PLUGIN_ROOT(?::-)?\}|\$CLAUDE_PLUGIN_ROOT)"
    r"/scripts(?:/[A-Za-z0-9_.<>-]+|/|\b)"
)

ACTIONABLE_PROSE_RE = re.compile(
    r"\b(?:try|use|run|invoke|execute|call|pass|source|then)\b"
    r"|\bfall\s+back\b"
    r"|\bfallback\s*:"
    r"|\bon\s+exit\s+127\b"
    r"|,\s*else\b",
    re.IGNORECASE,
)

HISTORICAL_PROSE_RE = re.compile(
    r"\b(?:old|legacy|retired|historical|uninstalled|formerly|previously|used|referenced)\b",
    re.IGNORECASE,
)

PERMITTED_ASK_ALLOWED_TOOLS = frozenset({
    "Bash(codex --version)",
    "Bash(~/.claude/scripts/codex-child-env.sh --exec-ask:*)",
    "Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py codex-ask-relay:*)",
    "Bash(mkdir:*)",
    "Bash(mktemp:*)",
    "Bash(rm:*)",
    "Bash(rmdir:*)",
    "Bash(test:*)",
    "Bash(command -v codex)",
    "Read",
})


def _isolated_no_fetch_git_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    env = isolated_git_environment(base_env)
    env["GIT_NO_LAZY_FETCH"] = "1"
    env["GIT_ALLOW_PROTOCOL"] = ""
    return env


def _parse_header_ask_thread(relay_stdout: str) -> str:
    """Parse `CODEX_ASK_THREAD=` from the unified pre-banner prefix:
    either `[CODEX_ASK_THREAD=<id>]` (separate shell) or
    `[CODEX_ASK_DIR=<path>, CODEX_ASK_THREAD=<id>]` (same shell).
    Duplicate or unexpected pre-banner lines are rejected; the answer body is never scanned.
    """
    lines = relay_stdout.split("\n")
    banner_idx = next(
        (idx for idx, line in enumerate(lines) if line.startswith("===== Codex (")),
        None,
    )
    assert banner_idx is not None and banner_idx in (1, 2), (
        f"invalid pre-banner header line count ({banner_idx}): {relay_stdout!r}"
    )
    if banner_idx == 2:
        assert lines[0].startswith("CODEX_ASK_DIR="), (
            f"expected leading CODEX_ASK_DIR= on same-shell line 1, got {lines[0]!r}"
        )
    header_line = lines[banner_idx - 1]
    assert header_line.startswith("CODEX_ASK_THREAD="), f"bad header line: {header_line!r}"
    return header_line[len("CODEX_ASK_THREAD=") :]


def _allowed_tools_inventory_problems(markdown: str) -> tuple[list[str], list[str]]:
    """Return `(unexpected_or_duplicate, missing)` against `PERMITTED_ASK_ALLOWED_TOOLS`."""
    meta, _body = split_frontmatter(markdown)
    raw = meta.get("allowed-tools")
    if isinstance(raw, str):
        entries = [item.strip() for item in raw.split(",") if item.strip()]
    elif isinstance(raw, list):
        entries = [str(item).strip() for item in raw if str(item).strip()]
    else:
        return ["<missing-or-invalid-allowed-tools>"], sorted(PERMITTED_ASK_ALLOWED_TOOLS)
    if not entries:
        return ["<empty>"], sorted(PERMITTED_ASK_ALLOWED_TOOLS)
    seen: set[str] = set()
    unexpected: list[str] = []
    for entry in entries:
        if entry not in PERMITTED_ASK_ALLOWED_TOOLS or entry in seen:
            unexpected.append(entry)
        seen.add(entry)
    missing = sorted(PERMITTED_ASK_ALLOWED_TOOLS - seen)
    return unexpected, missing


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
        env=_isolated_no_fetch_git_env(),
        text=True,
    )
    return sorted(item for item in raw.split("\0") if item)


def _prose_paragraph_offenders(rel: str, para_lines: list[tuple[int, str]]) -> list[str]:
    """Tokenize inline code `` `...` `` before sentence/clause splitting so `.py` extensions
    inside backticks never break a sentence mid-path, and check actionable cues only in the
    specific clause carrying the unguarded `CLAUDE_PLUGIN_ROOT` reference."""
    if not para_lines:
        return []
    offenders: list[str] = []
    segments: list[tuple[int, int, int, str]] = []
    cursor = 0
    chunks: list[str] = []
    for lineno, text in para_lines:
        if chunks:
            chunks.append(" ")
            cursor += 1
        start = cursor
        chunks.append(text)
        cursor += len(text)
        segments.append((start, cursor, lineno, text.strip()))
    joined = "".join(chunks)

    # Replace inline code spans with length-preserving dot-free placeholders for segmentation.
    code_spans: list[tuple[int, int, str]] = []

    def _mask_code(m: re.Match[str]) -> str:
        s, e = m.span()
        code_spans.append((s, e, m.group(0)))
        return "\x01" * (e - s)

    masked = re.sub(r"`[^`]+`", _mask_code, joined)
    # Only treat `.`, `!`, `?` followed by whitespace/end (never `.py` inside unbackticked paths)
    # or `;` as clause boundaries; match actionable cues against `masked_clause` so action words
    # inside inline code (e.g. ``The retired `run` subcommand ...``) do not misclassify history.
    clause_re = re.compile(r"(?:[^.!?;]|[.!?](?!\s|$))+(?:[.!?;]+(?=\s|$)|$)")
    for clause_match in clause_re.finditer(masked):
        c_start, c_end = clause_match.span()
        masked_clause = masked[c_start:c_end]
        orig_clause = joined[c_start:c_end]
        if not UNGUARDED_PLUGIN_ROOT_RE.search(orig_clause):
            continue
        # Default-deny in prose: an unguarded reference is permitted ONLY inside a clause
        # explicitly describing historical/retired behavior with zero actionable/fallback cues.
        if HISTORICAL_PROSE_RE.search(masked_clause) and not ACTIONABLE_PROSE_RE.search(
            masked_clause
        ):
            continue
        for m in UNGUARDED_PLUGIN_ROOT_RE.finditer(orig_clause):
            abs_pos = c_start + m.start()
            for seg_start, seg_end, lineno, stripped in segments:
                if seg_start <= abs_pos < seg_end:
                    entry = f"{rel}:{lineno}: {stripped}"
                    if entry not in offenders:
                        offenders.append(entry)
                    break
    return offenders


def _strip_single_quotes(clause: str) -> str:
    """Replace `'...'` single-quoted shell literals (where `$` never expands) with spaces."""
    out: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    for ch in clause:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if ch == "\\" and not in_single:
            out.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            out.append(" ")
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            out.append(ch)
            continue
        out.append(" " if in_single else ch)
    return "".join(out)


def _strip_shell_comment_and_split_clauses(line: str) -> list[str]:
    clauses: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and not in_single:
            buf.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            continue
        if not in_single and not in_double:
            if ch == "#" and (idx == 0 or line[idx - 1].isspace() or line[idx - 1] == ";"):
                break
            if ch == ";":
                clause = "".join(buf).strip()
                if clause:
                    clauses.append(clause)
                buf = []
                continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        clauses.append(tail)
    return clauses


_POSITIVE_NONEMPTY_PREDICATE_RE = re.compile(
    r"^(?:\[\s*-n\s+\"\$(?:\{CLAUDE_PLUGIN_ROOT(?::-)?\}|CLAUDE_PLUGIN_ROOT)\"\s*\]"
    r"|\[\[\s*-n\s+\"\$(?:\{CLAUDE_PLUGIN_ROOT(?::-)?\}|CLAUDE_PLUGIN_ROOT)\"\s*\]\])$"
)


def _split_shell_and_or(expr: str) -> list[tuple[str | None, str]]:
    """Split a single-quote-stripped shell command list into `(op, cmd)` pairs left-to-right,
    preserving double quotes and `[[ ... ]]` boundaries so `[[ A && B ]]` stays one conditional
    command while `[[ A ]] && [[ B ]]` splits into two commands with equal-precedence list ops."""
    items: list[tuple[str | None, str]] = []
    buf: list[str] = []
    op: str | None = None
    in_double = False
    escaped = False
    bracket_depth = 0
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\":
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if ch == '"':
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_double:
            if (
                expr.startswith("[[", i)
                and (i == 0 or expr[i - 1].isspace())
                and (i + 2 == n or expr[i + 2].isspace())
            ):
                bracket_depth += 1
                buf.append("[[")
                i += 2
                continue
            if (
                bracket_depth > 0
                and expr.startswith("]]", i)
                and (i == 0 or expr[i - 1].isspace())
                and (i + 2 == n or expr[i + 2].isspace() or expr[i + 2] in ";&|)")
            ):
                bracket_depth -= 1
                buf.append("]]")
                i += 2
                continue
            if bracket_depth == 0 and (expr.startswith("&&", i) or expr.startswith("||", i)):
                items.append((op, "".join(buf).strip()))
                op = expr[i : i + 2]
                buf = []
                i += 2
                continue
        buf.append(ch)
        i += 1
    items.append((op, "".join(buf).strip()))
    return items


def _eval_single_shell_cmd(cmd: str, env_guarded: bool) -> tuple[bool, bool]:
    """Return `(guarantees_nonempty_on_zero_exit, has_unguarded_expansion)` for one command."""
    s = cmd.strip()
    if not s:
        return env_guarded, False
    if s.startswith("[[") and s.endswith("]]"):
        inner = s[2:-2].strip()
        if (
            inner.startswith("!")
            or "||" in inner
            or " -o " in inner
            or "(" in inner
            or ")" in inner
        ):
            return False, (not env_guarded) and bool(UNGUARDED_PLUGIN_ROOT_RE.search(s))
        g = env_guarded
        bad = False
        for sub in inner.split("&&"):
            term = f"[[ {sub.strip()} ]]"
            if UNGUARDED_PLUGIN_ROOT_RE.search(term) and not g:
                bad = True
            if _POSITIVE_NONEMPTY_PREDICATE_RE.match(term):
                g = True
        return g, bad
    if " -o " in s or s.startswith("!"):
        return False, (not env_guarded) and bool(UNGUARDED_PLUGIN_ROOT_RE.search(s))
    bad = (not env_guarded) and bool(UNGUARDED_PLUGIN_ROOT_RE.search(s))
    g = env_guarded or bool(_POSITIVE_NONEMPTY_PREDICATE_RE.match(s))
    return g, bad


def _evaluate_shell_expr(
    expr_unquoted: str, *, initial_guarded: bool = False
) -> tuple[bool, bool]:
    """Evaluate Bash left-to-right equal-precedence `&&` / `||` command lists.

    Returns `(establishes_positive_guard, has_unguarded_expansion)`:
    - `initial_guarded` reflects an enclosing `then`/`elif_then` block whose condition already
      established a non-empty `CLAUDE_PLUGIN_ROOT` (unless cleared inside `expr_unquoted`);
    - after `&&`, the RHS executes only when the prefix exited 0 (`env_guarded=prefix_guarantees`);
    - after `||`, the RHS executes when the prefix failed (`env_guarded=effective_initial`), and
      the combined prefix guarantees non-empty on exit 0 iff BOTH sides guarantee non-empty.
    """
    effective_initial = initial_guarded and not bool(
        re.search(
            r"\bunset\s+CLAUDE_PLUGIN_ROOT\b|\bCLAUDE_PLUGIN_ROOT=(?:\"\"|'')?(?:\s|$)",
            expr_unquoted,
        )
    )
    items = _split_shell_and_or(expr_unquoted)
    prefix_guarantees = effective_initial
    has_unguarded = False
    for idx, (op, cmd) in enumerate(items):
        if idx == 0 or op is None:
            g, bad = _eval_single_shell_cmd(cmd, env_guarded=effective_initial)
            prefix_guarantees = g
            has_unguarded = has_unguarded or bad
        elif op == "&&":
            g, bad = _eval_single_shell_cmd(cmd, env_guarded=prefix_guarantees)
            prefix_guarantees = g
            has_unguarded = has_unguarded or bad
        else:
            g, bad = _eval_single_shell_cmd(cmd, env_guarded=effective_initial)
            prefix_guarantees = prefix_guarantees and g
            has_unguarded = has_unguarded or bad
    return (prefix_guarantees and not has_unguarded), has_unguarded


def _logical_shell_lines(text: str) -> list[tuple[int, str, str]]:
    """Join unescaped trailing-backslash shell continuation lines outside single quotes and `#` comments."""
    raw_lines = text.splitlines()
    out: list[tuple[int, str, str]] = []
    idx = 0
    while idx < len(raw_lines):
        start_ln = idx + 1
        first_raw = raw_lines[idx]
        parts = [first_raw]
        while True:
            cur = parts[-1]
            in_s = False
            in_d = False
            esc = False
            in_c = False
            last_unescaped_bs = False
            for c_idx, ch in enumerate(cur):
                if esc:
                    esc = False
                    last_unescaped_bs = False
                    continue
                if ch == "\\" and not in_s:
                    esc = True
                    last_unescaped_bs = True
                    continue
                last_unescaped_bs = False
                if ch == "'" and not in_d:
                    in_s = not in_s
                elif ch == '"' and not in_s:
                    in_d = not in_d
                elif not in_s and not in_d and ch == "#" and (
                    c_idx == 0 or cur[c_idx - 1].isspace() or cur[c_idx - 1] == ";"
                ):
                    in_c = True
                    break
            if not in_c and last_unescaped_bs and idx + 1 < len(raw_lines):
                parts[-1] = cur[:-1] + " "
                idx += 1
                parts.append(raw_lines[idx])
            else:
                break
        out.append((start_ln, "".join(parts), first_raw))
        idx += 1
    return out


def _enclosing_then_guarded(frames: list[list[object]]) -> bool:
    return any(bool(frame[0]) and frame[1] in ("then", "elif_then") for frame in frames)


def _scan_shell_script_lines(rel: str, text: str) -> list[str]:
    offenders: list[str] = []
    stack: list[list[object]] = []
    kw_re = re.compile(r"^(if|then|elif|else|fi)(?:\s+(.*))?$")

    for lineno, logical_line, first_raw in _logical_shell_lines(text):
        clauses = _strip_shell_comment_and_split_clauses(logical_line)
        line_flagged = False
        for clause in clauses:
            pending: str | None = clause
            while pending:
                m = kw_re.match(pending)
                if m:
                    kw, rest = m.group(1), (m.group(2) or "").strip()
                    if kw == "if":
                        outer_g = _enclosing_then_guarded(stack)
                        rest_clean = _strip_single_quotes(rest)
                        has_guard, cond_bad = _evaluate_shell_expr(
                            rest_clean, initial_guarded=outer_g
                        )
                        stack.append([has_guard, "cond"])
                        if cond_bad:
                            line_flagged = True
                        pending = None
                        continue
                    if kw == "then":
                        if stack:
                            if stack[-1][1] == "cond":
                                stack[-1][1] = "then"
                            elif stack[-1][1] == "elif_cond":
                                stack[-1][1] = "elif_then"
                        pending = rest or None
                        continue
                    if kw == "elif":
                        if stack:
                            outer_g = _enclosing_then_guarded(stack[:-1])
                            rest_clean = _strip_single_quotes(rest)
                            has_guard, cond_bad = _evaluate_shell_expr(
                                rest_clean, initial_guarded=outer_g
                            )
                            stack[-1] = [has_guard, "elif_cond"]
                            if cond_bad:
                                line_flagged = True
                        pending = None
                        continue
                    if kw == "else":
                        if stack:
                            stack[-1][1] = "else"
                        pending = rest or None
                        continue
                    if kw == "fi":
                        if stack:
                            stack.pop()
                        pending = rest or None
                        continue
                outer_g = _enclosing_then_guarded(stack)
                pending_clean = _strip_single_quotes(pending)
                cmd_guards, cmd_bad = _evaluate_shell_expr(
                    pending_clean, initial_guarded=outer_g
                )
                if cmd_bad:
                    line_flagged = True
                if stack and stack[-1][1] in ("cond", "elif_cond"):
                    stack[-1][0] = cmd_guards
                pending = None
        if line_flagged:
            offenders.append(f"{rel}:{lineno}: {first_raw.strip()}")
    return offenders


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
            prose_para: list[tuple[int, str]] = []
            bash_fence_lines: list[tuple[int, str]] = []
            for idx, line in enumerate(lines):
                lineno = idx + 1
                stripped = line.strip()
                if not in_fence and stripped.startswith("```"):
                    offenders.extend(_prose_paragraph_offenders(rel, prose_para))
                    prose_para = []
                    in_fence = True
                    lang = stripped[3:].strip().lower()
                    in_bash = lang in ("bash", "sh", "shell")
                    bash_fence_lines = []
                    continue
                if in_fence and stripped == "```":
                    if in_bash and bash_fence_lines:
                        fence_start = bash_fence_lines[0][0]
                        fence_text = "\n".join(item[1] for item in bash_fence_lines)
                        for hit in _scan_shell_script_lines(rel, fence_text):
                            _, rel_ln_str, hit_body = hit.split(":", 2)
                            real_ln = fence_start + int(rel_ln_str) - 1
                            offenders.append(f"{rel}:{real_ln}:{hit_body}")
                    in_fence = False
                    in_bash = False
                    bash_fence_lines = []
                    continue
                if in_fence:
                    if in_bash:
                        bash_fence_lines.append((lineno, line))
                else:
                    if not stripped:
                        offenders.extend(_prose_paragraph_offenders(rel, prose_para))
                        prose_para = []
                    else:
                        prose_para.append((lineno, line))
            offenders.extend(_prose_paragraph_offenders(rel, prose_para))
        else:
            text = path.read_text(encoding="utf-8", errors="ignore")
            offenders.extend(_scan_shell_script_lines(rel, text))
    return offenders, counts


def _install_child_env_helper(home_dir: Path) -> Path:
    scripts_dir = home_dir / ".claude" / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    target = scripts_dir / "codex-child-env.sh"
    if not target.exists() and not target.is_symlink():
        target.symlink_to(ROOT / "scripts" / "codex-child-env.sh")
    return target


def _set_shim_config(codex_home: Path, **overrides: str | None) -> None:
    cfg_path = codex_home / ".shim-config.json"
    cleaned = {k: v for k, v in overrides.items() if v is not None}
    if cleaned:
        cfg_path.write_text(json.dumps(cleaned), encoding="utf-8")
    elif cfg_path.exists():
        cfg_path.unlink()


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
        "_cfg_file = pathlib.Path(os.environ.get('CODEX_HOME', '')) / '.shim-config.json'\n"
        "_cfg = json.loads(_cfg_file.read_text(encoding='utf-8')) if _cfg_file.is_file() else {}\n"
        "def _opt(key, default=None):\n"
        "    return os.environ.get(key, _cfg.get(key, default))\n"
        "env_dump = _opt('CAPTURE_ENV_FILE')\n"
        "if env_dump:\n"
        "    with pathlib.Path(env_dump).open('a', encoding='utf-8') as _ef:\n"
        "        _ef.write(json.dumps(dict(os.environ), sort_keys=True) + '\\n')\n"
        "marker = _opt('FAKE_CODEX_INVOKED_MARKER')\n"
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
        "as_json = False\n"
        "saw_help_option = False\n"
        "exec_pos = []\n"
        "is_resume = False\n"
        "resume_idx = None\n"
        "idx = 1\n"
        "after_dd = False\n"
        "while idx < len(args):\n"
        "    tok = args[idx]\n"
        "    if after_dd:\n"
        "        exec_pos.append(tok); idx += 1; continue\n"
        "    if tok == '--':\n"
        "        after_dd = True; idx += 1; continue\n"
        "    if tok == 'resume' and not exec_pos:\n"
        "        is_resume = True; resume_idx = idx; break\n"
        "    if tok in ('--help', '-h'):\n"
        "        saw_help_option = True; idx += 1; continue\n"
        "    if tok == '--json':\n"
        "        as_json = True; idx += 1; continue\n"
        "    if tok in ('--skip-git-repo-check', '--ephemeral'):\n"
        "        idx += 1; continue\n"
        "    if tok in ('--output-last-message', '-o') and idx + 1 < len(args):\n"
        "        out_path = pathlib.Path(args[idx + 1]); idx += 2; continue\n"
        "    if tok in ('--cd', '-C') and idx + 1 < len(args):\n"
        "        cd_path = pathlib.Path(args[idx + 1]); idx += 2; continue\n"
        "    if tok in ('--config', '-c') and idx + 1 < len(args):\n"
        "        configs.append(args[idx + 1]); idx += 2; continue\n"
        "    if tok in ('--sandbox', '-s') and idx + 1 < len(args):\n"
        "        sandbox_mode = args[idx + 1]; idx += 2; continue\n"
        "    if tok in ('--color', '-m', '--model', '-i', '--image', '-p', '--profile') and idx + 1 < len(args):\n"
        "        idx += 2; continue\n"
        "    if tok.startswith('-'):\n"
        "        print(f'unknown option {tok}', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    exec_pos.append(tok); idx += 1\n"
        "if is_resume:\n"
        "    assert resume_idx is not None\n"
        "    pre = args[1:resume_idx]\n"
        "    post = args[resume_idx + 1:]\n"
        "    if sandbox_mode != 'read-only' or '--color' not in pre:\n"
        "        print('missing required pre-resume read-only sandbox or color flag', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    pos = []\n"
        "    j = 0\n"
        "    post_dd = False\n"
        "    while j < len(post):\n"
        "        t = post[j]\n"
        "        if post_dd:\n"
        "            pos.append(t); j += 1; continue\n"
        "        if t == '--':\n"
        "            post_dd = True; j += 1; continue\n"
        "        if t in ('--help', '-h'):\n"
        "            saw_help_option = True; j += 1; continue\n"
        "        if t == '--json':\n"
        "            as_json = True; j += 1; continue\n"
        "        if t in ('--skip-git-repo-check', '--all', '--ephemeral'):\n"
        "            j += 1; continue\n"
        "        if t in ('--sandbox', '-s', '--color', '--last'):\n"
        "            print(f'unexpected argument after resume: {t}', file=sys.stderr)\n"
        "            raise SystemExit(2)\n"
        "        if t in ('-o', '--output-last-message') and j + 1 < len(post):\n"
        "            out_path = pathlib.Path(post[j + 1]); j += 2; continue\n"
        "        if t in ('-m', '--model', '-c', '--config', '-i', '--image') and j + 1 < len(post):\n"
        "            j += 2; continue\n"
        "        if t.startswith('-'):\n"
        "            print(f'unknown resume flag {t}', file=sys.stderr)\n"
        "            raise SystemExit(2)\n"
        "        pos.append(t); j += 1\n"
        "    if saw_help_option:\n"
        "        print('Usage: codex exec resume [OPTIONS] [SESSION_ID] [PROMPT]')\n"
        "        raise SystemExit(0)\n"
        "    if not as_json:\n"
        "        print('missing --json on resume', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    exp_tid = _opt('EXPECTED_RESUME_THREAD')\n"
        "    exp_prompt = _opt('EXPECTED_RESUME_PROMPT')\n"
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
        "else:\n"
        "    if saw_help_option:\n"
        "        print('Usage: codex exec [OPTIONS] [PROMPT]')\n"
        "        raise SystemExit(0)\n"
        "    if _opt('EXPECT_WORKSPACE_WRITE') != '1' and sandbox_mode != 'read-only':\n"
        "        print(f'expected --sandbox read-only, got {sandbox_mode!r}', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "    exp_exec_prompt = _opt('EXPECTED_EXEC_PROMPT')\n"
        "    if exp_exec_prompt is not None and exec_pos != [exp_exec_prompt]:\n"
        "        print(f'wrong exec prompt positional: {exec_pos!r}', file=sys.stderr)\n"
        "        raise SystemExit(2)\n"
        "if _opt('EXPECT_WORKSPACE_WRITE') == '1':\n"
        "    assert sandbox_mode == 'workspace-write', sandbox_mode\n"
        "    assert 'sandbox_workspace_write.network_access=true' in configs, configs\n"
        "    assert 'sandbox_workspace_write.writable_roots=[]' in configs, configs\n"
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
        "exp_stdin = _opt('EXPECTED_STDIN_SUBSTR')\n"
        "if exp_stdin:\n"
        "    stdin_data = sys.stdin.read()\n"
        "    if exp_stdin not in stdin_data:\n"
        "        print(f'missing expected stdin {exp_stdin!r}', file=sys.stderr)\n"
        "        raise SystemExit(3)\n"
        "victim = _opt('SIMULATE_EXIT_SYMLINK_TARGET')\n"
        "if victim and out_path is not None:\n"
        "    exit_file = out_path.parent / 'exit'\n"
        "    if exit_file.exists() or exit_file.is_symlink():\n"
        "        exit_file.unlink()\n"
        "    exit_file.symlink_to(victim)\n"
        "stderr_msg = _opt('FAKE_CODEX_STDERR', 'Codex private config omitted source keys: tui\\n')\n"
        "if stderr_msg:\n"
        "    sys.stderr.write(stderr_msg)\n"
        "    sys.stderr.flush()\n"
        "ready_file = _opt('PAUSE_READY_FILE')\n"
        "release_file = _opt('PAUSE_RELEASE_FILE')\n"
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
        "exit_code = int(_opt('FAKE_CODEX_EXIT', '0'))\n"
        "ans_override = _opt('FAKE_CODEX_ANSWER_TEXT', '42 is the attributed answer.\\n')\n"
        "if out_path is not None and exit_code == 0 and _opt('FAKE_CODEX_SKIP_ANSWER') != '1':\n"
        "    out_path.write_text(ans_override, encoding='utf-8')\n"
        "if as_json:\n"
        "    override = _opt('FAKE_CODEX_STREAM_TEXT')\n"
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


@pytest.fixture(scope="module")
def agy_generated_ask_md(tmp_path_factory: pytest.TempPathFactory) -> str | None:
    if shutil.which("git") is None:
        return None
    return _generated_agy_codex_ask_markdown(tmp_path_factory.mktemp("agy-ask-doc"))


def _resolve_procedure_markdown(variant: str, agy_generated_ask_md: str | None) -> str:
    if variant == "canonical":
        return ASK_MD.read_text(encoding="utf-8")
    if agy_generated_ask_md is None:
        pytest.skip("git absent in the CI validate image")
    return agy_generated_ask_md


def _assert_two_call_handoff_and_attribution(
    tmp_path: Path, markdown: str, run_cwd: Path, *, home_suffix: str = "home with spaces"
) -> str:
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(step2) == 1
    assert len(step3) == 2
    assert "/path/from/CODEX_ASK_DIR" in step3[0]

    thread_id = "01912117-2117-7117-8117-211721172117"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    home_dir = tmp_path / home_suffix
    scripts_dir = home_dir / ".claude" / "scripts"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "counter-model-receipt.py").symlink_to(
        ROOT / "scripts" / "counter-model-receipt.py"
    )
    _install_child_env_helper(home_dir)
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
    _set_shim_config(codex_home, EXPECTED_EXEC_PROMPT="--help")
    p2 = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="--help"\n' + step2[0]],
        cwd=run_cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    _set_shim_config(codex_home)
    assert p2.returncode == 0, p2.stderr
    m_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p2.stdout, re.MULTILINE)
    assert m_dir is not None, p2.stdout
    ask_dir = m_dir.group(1)
    assert Path(ask_dir).resolve().is_relative_to((home_dir / ".cache" / "cpp-codex-ask").resolve())
    assert list(scratch_tmp.iterdir()) == []

    # Primary bare Step 3 block (`step3[0]`) executes directly via the literal `~/.claude/scripts/...`
    # prefix permitted by `allowed-tools` without prompting.
    literal_step3_cmd = step3[0].replace("/path/from/CODEX_ASK_DIR", shlex.quote(ask_dir))
    p3 = subprocess.run(
        ["bash", "-e", "-c", literal_step3_cmd],
        cwd=run_cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p3.returncode == 0, p3.stderr
    assert p3.stderr == "COUNTER_MODEL_EXIT=0\n"
    assert _parse_header_ask_thread(p3.stdout) == thread_id
    assert "===== Codex (codex/gpt-6.3-astra) answer =====" in p3.stdout
    assert "42 is the attributed answer." in p3.stdout
    assert "gpt-5.6-distractor" not in p3.stdout
    assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []
    assert unrelated_status.is_file() and unrelated_err.is_file()

    # Negative control for default read-only sandbox: replacing `--sandbox read-only` with
    # `--sandbox danger-full-access` MUST be rejected by the shim and fail relay (`step3[-1]`).
    mutated_danger = step2[0].replace("--sandbox read-only", "--sandbox danger-full-access", 1)
    p2_danger = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="Danger?"\n' + mutated_danger],
        cwd=run_cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p2_danger.returncode == 0
    m_danger = re.search(r"^CODEX_ASK_DIR=(.+)$", p2_danger.stdout, re.MULTILINE)
    assert m_danger is not None
    p3_danger = subprocess.run(
        ["bash", "-e", "-c", step3[-1]],
        cwd=run_cwd,
        env={**env, "ASK_DIR": m_danger.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p3_danger.returncode == 2
    assert "expected --sandbox read-only" in p3_danger.stderr

    # Zero-exit invocation with missing, 0-byte, ASCII whitespace, or Unicode whitespace
    # (U+00A0, U+202F, U+2003, with or without terminating newline) MUST fail Step 3.
    for extra_env in (
        {"FAKE_CODEX_SKIP_ANSWER": "1"},
        {"FAKE_CODEX_ANSWER_TEXT": ""},
        {"FAKE_CODEX_ANSWER_TEXT": "\n"},
        {"FAKE_CODEX_ANSWER_TEXT": "   \n\t "},
        {"FAKE_CODEX_ANSWER_TEXT": "\u00a0"},
        {"FAKE_CODEX_ANSWER_TEXT": "\u00a0\n"},
        {"FAKE_CODEX_ANSWER_TEXT": "\u202f"},
        {"FAKE_CODEX_ANSWER_TEXT": "\u2003"},
    ):
        _set_shim_config(codex_home, **extra_env)
        p2_empty = subprocess.run(
            ["bash", "-e", "-c", 'QUESTION="No answer"\n' + step2[0]],
            cwd=run_cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        _set_shim_config(codex_home)
        assert p2_empty.returncode == 0
        m_empty = re.search(r"^CODEX_ASK_DIR=(.+)$", p2_empty.stdout, re.MULTILINE)
        assert m_empty is not None
        p3_empty = subprocess.run(
            ["bash", "-e", "-c", step3[-1]],
            cwd=run_cwd,
            env={**env, "ASK_DIR": m_empty.group(1)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert p3_empty.returncode == 1
        assert "non-empty answer.txt" in p3_empty.stderr
        assert "===== Codex" not in p3_empty.stdout
        assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []
    return thread_id


def test_ask_allowed_tools_exact_inventory(tmp_path: Path) -> None:  # binary-guard: allow no git call
    markdown = ASK_MD.read_text(encoding="utf-8")
    assert _allowed_tools_inventory_problems(markdown) == ([], [])

    # Check that the primary Step 3 invocation (`step3[0]`) literally matches the declared
    # `Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py codex-ask-relay:*)` prefix,
    # and that a variable-expanded invocation (`python3 -I "$cand" ...`) fails this check.
    meta, _ = split_frontmatter(markdown)
    raw_tools = str(meta["allowed-tools"])
    relay_rules = [
        item.strip()
        for item in raw_tools.split(",")
        if "counter-model-receipt.py" in item
    ]
    assert len(relay_rules) == 1
    assert relay_rules[0].startswith("Bash(") and relay_rules[0].endswith(":*)")
    declared_relay_prefix = relay_rules[0][len("Bash(") : -len(":*)")]
    step3_blocks = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(step3_blocks) == 2
    assert step3_blocks[0].strip().startswith(declared_relay_prefix + " ")
    assert not 'python3 -I "$cand" codex-ask-relay'.startswith(declared_relay_prefix + " ")

    # Check that all 5 documented codex exec blocks literally invoke the declared
    # `Bash(~/.claude/scripts/codex-child-env.sh --exec-ask:*)` prefix.
    exec_rules = [
        item.strip()
        for item in raw_tools.split(",")
        if "codex-child-env.sh" in item
    ]
    assert exec_rules == ["Bash(~/.claude/scripts/codex-child-env.sh --exec-ask:*)"]
    declared_exec_prefix = exec_rules[0][len("Bash(") : -len(":*)")]
    all_exec_blocks = [
        *_section_bash_blocks(markdown, "### Step 2: Ask Codex"),
        *_section_bash_blocks(markdown, "## Options"),
        *_section_bash_blocks(markdown, "## Long-running delegations"),
    ]
    assert len(all_exec_blocks) == 5
    for block in all_exec_blocks:
        assert f"{declared_exec_prefix} -- " in block
        non_comment_lines = [
            ln for ln in block.splitlines() if not ln.lstrip().startswith("#")
        ]
        assert not any(
            re.search(r"(?:^|\s)codex\s+exec(?:\s|$)", ln) for ln in non_comment_lines
        ), block

    dup_doc = re.sub(
        r"^(allowed-tools:.*)$",
        r"\1, Read",
        markdown,
        count=1,
        flags=re.MULTILINE,
    )
    assert _allowed_tools_inventory_problems(dup_doc) == (["Read"], [])

    for forbidden_rule in (
        "Bash(*)",
        "Bash",
        "Bash(codex:*)",
        "Bash(env:*)",
        "Bash(~/.claude/scripts/codex-child-env.sh:*)",
        "Bash(cat:*)",
        "Bash(awk:*)",
        "Bash(tail:*)",
        "Bash(head:*)",
        "Bash(sed:*)",
        "Bash(perl:*)",
        "Bash(python3:*)",
        "Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py:*)",
        "Bash(python3 ~/.claude/scripts/counter-model-receipt.py codex-ask-relay:*)",
        "Bash(bash:*)",
        "Bash(find:*)",
    ):
        single_line_doc = re.sub(
            r"^(allowed-tools:.*)$",
            rf"\1, {forbidden_rule}",
            markdown,
            count=1,
            flags=re.MULTILINE,
        )
        assert _allowed_tools_inventory_problems(single_line_doc) == ([forbidden_rule], [])

    for required_rule in (
        "Bash(codex --version)",
        "Bash(~/.claude/scripts/codex-child-env.sh --exec-ask:*)",
        "Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py codex-ask-relay:*)",
        "Bash(mktemp:*)",
    ):
        dropped_doc = markdown.replace(f"{required_rule}, ", "")
        assert dropped_doc != markdown
        assert _allowed_tools_inventory_problems(dropped_doc) == ([], [required_rule])

    read_only_doc = re.sub(
        r"^allowed-tools:.*$",
        "allowed-tools: Read",
        markdown,
        count=1,
        flags=re.MULTILINE,
    )
    unexp_ro, miss_ro = _allowed_tools_inventory_problems(read_only_doc)
    assert unexp_ro == [] and "Bash(~/.claude/scripts/codex-child-env.sh --exec-ask:*)" in miss_ro and len(miss_ro) == 9

    multiline_continuation_doc = re.sub(
        r"^(allowed-tools:.*)$",
        "\\1,\n  Bash(cat:*)",
        markdown,
        count=1,
        flags=re.MULTILINE,
    )
    assert _allowed_tools_inventory_problems(multiline_continuation_doc) == (["Bash(cat:*)"], [])

    yaml_list_doc = re.sub(
        r"^allowed-tools:.*$",
        "allowed-tools:\n  - Bash(codex --version)\n  - Bash(cat:*)",
        markdown,
        count=1,
        flags=re.MULTILINE,
    )
    unexp_yaml, miss_yaml = _allowed_tools_inventory_problems(yaml_list_doc)
    assert unexp_yaml == ["Bash(cat:*)"] and len(miss_yaml) == 9

    readme_first_line = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()[0]
    for bad_target in (ROOT / "README.md", ROOT):
        proc = subprocess.run(
            [
                "python3",
                "-I",
                str(ROOT / "scripts" / "counter-model-receipt.py"),
                "codex-ask-relay",
                "--ask-dir",
                str(bad_target),
            ],
            cwd=tmp_path,
            env={"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 1
        assert readme_first_line not in proc.stdout
        assert readme_first_line not in proc.stderr


@pytest.mark.parametrize("variant", ["canonical", "generated_agy"])
def test_codex_ask_procedure_captures_recorded_stream_and_attributes_model(
    tmp_path: Path, variant: str, agy_generated_ask_md: str | None
) -> None:
    markdown = _resolve_procedure_markdown(variant, agy_generated_ask_md)
    _assert_two_call_handoff_and_attribution(tmp_path / "ext", markdown, tmp_path)
    _assert_two_call_handoff_and_attribution(
        tmp_path / "trailing-home", markdown, ROOT, home_suffix="home-trailing-space "
    )


@requires_git
def test_generated_agy_fixture_git_routing_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    assert "codex-ask-relay" in markdown

    decoy_head_after = subprocess.check_output(
        ["git", "-C", str(decoy), "rev-parse", "HEAD"], env=decoy_env, text=True
    ).strip()
    decoy_status = subprocess.check_output(
        ["git", "-C", str(decoy), "status", "--porcelain"], env=decoy_env, text=True
    )
    assert decoy_head_after == decoy_head_before
    assert decoy_status == ""
    assert (decoy / ".git" / "index").read_bytes() == decoy_index_before


def test_codex_ask_isolates_imports_stale_helper_reroutes_and_utf8_no_helper_diagnostics(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    resume_block = _section_bash_blocks(markdown, "## Options")[1]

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
    _install_child_env_helper(empty_home)
    env_no_helper = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(empty_home),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(scratch_tmp),
        "PYTHONPATH": ".",
    }
    # Forged `CODEX_ASK_THREAD=...` line inside `answer.txt` under a missing-helper capture:
    # feed real relay stdout (`RELAY_OUT`) directly into the shipped `resume_block` and prove
    # the shipped command block itself refuses empty, duplicate, and body-forged headers without
    # invoking `codex`, while accepting valid 1-line and 2-line pre-banner headers!
    forged_answer = "Summary:\nCODEX_ASK_THREAD=01999999-9999-7999-8999-999999999999\nDone.\n"
    _set_shim_config(codex_home, FAKE_CODEX_ANSWER_TEXT=forged_answer)
    proc_a = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="Inspect"\n' + step2[0] + "\n" + step3[-1]],
        cwd=untrusted_repo,
        env=env_no_helper,
        capture_output=True,
        text=True,
        check=False,
    )
    _set_shim_config(codex_home)
    assert proc_a.returncode == 0, proc_a.stderr
    assert not sentinel.exists()
    assert "Codex (model unverified) answer" in proc_a.stdout
    assert _parse_header_ask_thread(proc_a.stdout) == ""

    resume_invoked_marker = tmp_path / "resume-invoked.marker"
    _set_shim_config(codex_home, FAKE_CODEX_INVOKED_MARKER=str(resume_invoked_marker))
    for bad_relay_out in (
        proc_a.stdout,
        "",
        f"===== Codex (m) answer =====\nCODEX_ASK_THREAD={thread_id}\n",
        (
            f"CODEX_ASK_THREAD={thread_id}\n"
            "CODEX_ASK_THREAD=01999999-9999-7999-8999-999999999999\n"
            "===== Codex (m) answer =====\nhi\n"
        ),
        f"CODEX_ASK_DIR=/a\nCODEX_ASK_DIR=/b\nCODEX_ASK_THREAD={thread_id}\n===== Codex (m) answer =====\nhi\n",
    ):
        p_bad_res = subprocess.run(
            ["bash", "-e", "-c", resume_block],
            cwd=untrusted_repo,
            env={
                **env_no_helper,
                "RELAY_OUT": bad_relay_out,
                "THREAD_ID": thread_id,  # must NOT leak through when `RELAY_OUT` is set!
                "QUESTION": "Follow",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert p_bad_res.returncode == 1, bad_relay_out
        assert not resume_invoked_marker.exists(), bad_relay_out
    _set_shim_config(codex_home)

    _set_shim_config(
        codex_home,
        EXPECTED_RESUME_THREAD=thread_id,
        EXPECTED_RESUME_PROMPT="Follow-up ok",
    )
    for good_relay_out in (
        (
            f"CODEX_ASK_THREAD={thread_id}\n"
            "===== Codex (codex/gpt-6.3-astra) answer =====\nCODEX_ASK_THREAD=forged-body\n"
        ),
        (
            f"CODEX_ASK_DIR=/tmp/d\nCODEX_ASK_THREAD={thread_id}\n"
            "===== Codex (codex/gpt-6.3-astra) answer =====\nCODEX_ASK_THREAD=forged-body\n"
        ),
    ):
        p_good_res = subprocess.run(
            ["bash", "-e", "-c", resume_block],
            cwd=untrusted_repo,
            env={
                **env_no_helper,
                "RELAY_OUT": good_relay_out,
                "QUESTION": "Follow-up ok",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        assert p_good_res.returncode == 0, p_good_res.stderr
    _set_shim_config(codex_home)

    # Zero-byte, ASCII whitespace, and Unicode whitespace (U+00A0, U+202F, U+2003, with and
    # without terminating newline) in no-helper fallback MUST fail under both C and C.UTF-8,
    # while leading Unicode whitespace followed by visible text without a newline succeeds.
    for loc in ("C", "C.UTF-8"):
        for blank_ans in (
            "",
            "\n",
            "   \n\t ",
            "\u00a0",
            "\u00a0\n",
            "\u202f",
            "\u202f\n",
            "\u2003",
            "\u2003\n",
            "\u0085\u1680\u2028\u2029\u205f\u3000",
        ):
            _set_shim_config(codex_home, FAKE_CODEX_ANSWER_TEXT=blank_ans)
            proc_zero_no_helper = subprocess.run(
                ["bash", "-e", "-c", 'QUESTION="Empty ans"\n' + step2[0] + "\n" + step3[-1]],
                cwd=untrusted_repo,
                env={**env_no_helper, "LC_ALL": loc},
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc_zero_no_helper.returncode == 1, (loc, blank_ans)
            assert "non-empty answer.txt" in proc_zero_no_helper.stderr
            assert "===== Codex" not in proc_zero_no_helper.stdout

        _set_shim_config(codex_home, FAKE_CODEX_ANSWER_TEXT="\u00a0ok")
        proc_visible_no_nl = subprocess.run(
            ["bash", "-e", "-c", 'QUESTION="Visible"\n' + step2[0] + "\n" + step3[-1]],
            cwd=untrusted_repo,
            env={**env_no_helper, "LC_ALL": loc},
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_visible_no_nl.returncode == 0, loc
        assert "===== Codex (model unverified) answer =====" in proc_visible_no_nl.stdout
        assert "ok" in proc_visible_no_nl.stdout
    _set_shim_config(codex_home)

    stale_home = tmp_path / "stale-home"
    (stale_home / ".claude" / "scripts").mkdir(parents=True)
    _install_child_env_helper(stale_home)
    (stale_home / ".claude" / "scripts" / "counter-model-receipt.py").write_text(
        "import argparse\n"
        "ap = argparse.ArgumentParser()\n"
        "sub = ap.add_subparsers(dest='cmd', required=True)\n"
        "sub.add_parser('rollout-model')\n"
        "ap.parse_args()\n",
        encoding="utf-8",
    )
    proc_stale_ok = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="Inspect"\n' + step2[0] + "\n" + step3[-1]],
        cwd=untrusted_repo,
        env={**env_no_helper, "HOME": str(stale_home), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_stale_ok.returncode == 0, proc_stale_ok.stderr
    assert not sentinel.exists()
    assert "Codex (codex/gpt-6.3-astra) answer" in proc_stale_ok.stdout

    # Successful stream carrying a `model rerouted` notice contradicting rollout `turn_context`
    # (`gpt-6.3-astra -> gpt-5.5` while rollout says `gpt-6.3-astra`) falls back to `model unverified`.
    contradicting_reroute_stream = (
        json.dumps({"type": "thread.started", "thread_id": thread_id}) + "\n"
        + json.dumps({
            "type": "item.completed",
            "item": {
                "id": "item_0",
                "type": "error",
                "message": "model rerouted: gpt-6.3-astra -> gpt-5.5",
            },
        })
        + "\n"
        + json.dumps({"type": "turn.completed"})
        + "\n"
    )
    _set_shim_config(codex_home, FAKE_CODEX_STREAM_TEXT=contradicting_reroute_stream)
    proc_reroute_mismatch = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="Reroute mismatch"\n' + step2[0] + "\n" + step3[-1]],
        cwd=untrusted_repo,
        env={
            **env_no_helper,
            "HOME": str(stale_home),
            "CLAUDE_PLUGIN_ROOT": str(ROOT),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_reroute_mismatch.returncode == 0
    assert "Codex (model unverified) answer" in proc_reroute_mismatch.stdout

    # Agreeing reroute (`gpt-5.5-codex -> gpt-6.3-astra` matching rollout `gpt-6.3-astra`) keeps attribution.
    agreeing_reroute_stream = contradicting_reroute_stream.replace(
        "gpt-6.3-astra -> gpt-5.5", "gpt-5.5-codex -> gpt-6.3-astra"
    )
    _set_shim_config(codex_home, FAKE_CODEX_STREAM_TEXT=agreeing_reroute_stream)
    proc_reroute_agree = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="Reroute agree"\n' + step2[0] + "\n" + step3[-1]],
        cwd=untrusted_repo,
        env={
            **env_no_helper,
            "HOME": str(stale_home),
            "CLAUDE_PLUGIN_ROOT": str(ROOT),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_reroute_agree.returncode == 0
    assert "Codex (codex/gpt-6.3-astra) answer" in proc_reroute_agree.stdout

    _set_shim_config(
        codex_home,
        FAKE_CODEX_EXIT="7",
        FAKE_CODEX_STDERR="",
        FAKE_CODEX_STREAM_TEXT=json.dumps(
            {"type": "turn.failed", "error": {"message": "invalid choice: 'bad_mode' in schema"}}
        )
        + "\n",
    )
    proc_invalid_choice_diag = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="Trigger invalid choice error"\n' + step2[0] + "\n" + step3[-1]],
        cwd=untrusted_repo,
        env={
            **env_no_helper,
            "HOME": str(stale_home),
            "CLAUDE_PLUGIN_ROOT": str(ROOT),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_invalid_choice_diag.returncode == 7
    assert "stream error: invalid choice: 'bad_mode' in schema" in proc_invalid_choice_diag.stderr
    assert "not an owned codex-ask capture directory" not in proc_invalid_choice_diag.stderr

    # No-helper failure with multibyte UTF-8 `é` crossing byte 200 (199 ASCII + `é` + extra, and
    # 198 ASCII + `é` + extra) under both `LC_ALL=C` and an unavailable locale (`no_such_locale.UTF-8`):
    # byte-bounded clipping must preserve valid UTF-8 sequences without emitting a lone `0xc3` byte!
    for test_loc in ("C", "no_such_locale.UTF-8"):
        for raw_err, expected_clipped in (
            (("a" * 199) + "é" + ("z" * 30), "a" * 199),
            (("a" * 198) + "é" + ("z" * 30), ("a" * 198) + "é"),
        ):
            _set_shim_config(
                codex_home,
                FAKE_CODEX_EXIT="5",
                FAKE_CODEX_STDERR=raw_err,
                FAKE_CODEX_STREAM_TEXT=(
                    json.dumps({
                        "type": "item.completed",
                        "item": {
                            "type": "mcp_tool_call",
                            "error": None,
                            "result": "SECRET_MCP_TOOL_RESULT_PAYLOAD",
                        },
                    })
                    + "\n"
                ),
            )
            proc_no_helper_fail = subprocess.run(
                ["bash", "-e", "-c", 'QUESTION="No helper fail"\n' + step2[0] + "\n" + step3[-1]],
                cwd=untrusted_repo,
                env={
                    **env_no_helper,
                    "HOME": str(stale_home),
                    "LC_ALL": test_loc,
                },
                capture_output=True,
                check=False,
            )
            assert proc_no_helper_fail.returncode == 5
            decoded_out = proc_no_helper_fail.stdout.decode("utf-8")
            decoded_err = proc_no_helper_fail.stderr.decode("utf-8")
            assert "SECRET_MCP_TOOL_RESULT_PAYLOAD" not in decoded_out
            assert "SECRET_MCP_TOOL_RESULT_PAYLOAD" not in decoded_err
            assert "structured stream.jsonl diagnostics omitted" in decoded_err
            assert f"\n{expected_clipped}\n" in decoded_err
            assert "z" not in decoded_err
    _set_shim_config(codex_home)


@pytest.mark.parametrize("variant", ["canonical", "generated_agy"])
@pytest.mark.parametrize("exit_code", [0, 7])
def test_codex_ask_long_running_live_polling_errexit_unicode_diagnostics_and_handoff(
    tmp_path: Path, variant: str, exit_code: int, agy_generated_ask_md: str | None
) -> None:
    markdown = _resolve_procedure_markdown(variant, agy_generated_ask_md)
    long_blocks = _section_bash_blocks(markdown, "## Long-running delegations")
    step3_blocks = _section_bash_blocks(markdown, "### Step 3: Relay the answer")
    assert len(long_blocks) == 1
    assert len(step3_blocks) == 2

    thread_id = "01912117-2222-7222-8222-222222222222"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    home_dir = tmp_path / "home"
    scratch_tmp = tmp_path / "tmp space"
    home_dir.mkdir()
    _install_child_env_helper(home_dir)
    scratch_tmp.mkdir()

    ready_file = tmp_path / "codex.ready"
    release_file = tmp_path / "codex.release"
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "TMPDIR": str(scratch_tmp),
    }
    shim_opts: dict[str, str | None] = {
        "FAKE_CODEX_EXIT": str(exit_code),
        "PAUSE_READY_FILE": str(ready_file),
        "PAUSE_RELEASE_FILE": str(release_file),
    }
    if exit_code != 0:
        shim_opts["FAKE_CODEX_STDERR"] = ""
        shim_opts["FAKE_CODEX_STREAM_TEXT"] = (
            json.dumps(
                {"type": "turn.failed", "error": {"message": "gateway error\u2028upstream rate limit exhausted"}},
                ensure_ascii=False,
            )
            + "\n"
        )
    _set_shim_config(codex_home, **shim_opts)

    p_bg = subprocess.Popen(
        ["bash", "-e", "-c", 'QUESTION="Long repo analysis"\n' + long_blocks[0]],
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
        ["bash", "-e", "-c", step3_blocks[-1]],
        cwd=tmp_path,
        env={**env, "ASK_DIR": ask_dir},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_relay.returncode == exit_code, p_relay.stderr
    assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []
    if exit_code == 0:
        emitted_tid = _parse_header_ask_thread(p_relay.stdout)
        assert emitted_tid == thread_id
        assert "Codex (codex/gpt-6.3-astra) answer" in p_relay.stdout
        resume_block = _section_bash_blocks(markdown, "## Options")[1]
        res_env = {
            **env,
            "RELAY_OUT": p_relay.stdout,
            "QUESTION": "Follow-up after polled background run",
        }
        _set_shim_config(
            codex_home,
            FAKE_CODEX_EXIT="0",
            EXPECTED_RESUME_THREAD=thread_id,
            EXPECTED_RESUME_PROMPT="Follow-up after polled background run",
        )
        p_res = subprocess.run(
            ["bash", "-e", "-c", resume_block],
            cwd=tmp_path,
            env=res_env,
            capture_output=True,
            text=True,
            check=False,
        )
        _set_shim_config(codex_home)
        assert p_res.returncode == 0, p_res.stderr
        m_res_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_res.stdout, re.MULTILINE)
        assert m_res_dir is not None
        p_res_relay = subprocess.run(
            ["bash", "-e", "-c", step3_blocks[-1]],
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
        assert "stream error: gateway error upstream rate limit exhausted" in p_relay.stderr
        assert "===== Codex" not in p_relay.stdout
        step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")[0]
        _set_shim_config(
            codex_home,
            FAKE_CODEX_EXIT=str(exit_code),
            FAKE_CODEX_STDERR="",
            FAKE_CODEX_STREAM_TEXT=shim_opts["FAKE_CODEX_STREAM_TEXT"],
        )
        p_fg = subprocess.run(
            ["bash", "-e", "-c", 'QUESTION="Foreground fail"\n' + step2],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        _set_shim_config(codex_home)
        assert p_fg.returncode == 0, p_fg.stderr
        fg_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_fg.stdout, re.MULTILINE)
        assert fg_dir is not None
        p_fg_relay = subprocess.run(
            ["bash", "-e", "-c", step3_blocks[-1]],
            cwd=tmp_path,
            env={**env, "ASK_DIR": fg_dir.group(1)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert p_fg_relay.returncode == 7
        assert "stream error: gateway error upstream rate limit exhausted" in p_fg_relay.stderr


@pytest.mark.parametrize("variant", ["canonical", "generated_agy"])
def test_codex_ask_options_nested_json_context_redirection_resume_and_workspace_write(
    tmp_path: Path, variant: str, agy_generated_ask_md: str | None
) -> None:
    markdown = _resolve_procedure_markdown(variant, agy_generated_ask_md)
    assert "resume --last" not in markdown
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")[0]
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")[-1]
    option_blocks = _section_bash_blocks(markdown, "## Options")
    assert len(option_blocks) == 3
    context_block, resume_block, ws_write_block = option_blocks

    thread_id = "01912117-3333-7333-8333-333333333333"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    home_dir = tmp_path / "home"
    scratch_tmp = tmp_path / "tmp"
    repo_cwd = tmp_path / "repo-cwd"
    home_dir.mkdir()
    _install_child_env_helper(home_dir)
    scratch_tmp.mkdir()
    repo_cwd.mkdir()

    nested_stream = (
        json.dumps({"thread_id": thread_id, "type": "thread.started"}) + "\n"
        + json.dumps({
            "type": "item.completed",
            "item": {
                "id": "item_1",
                "type": "mcp_tool_call",
                "structured_output": {
                    "type": "thread.started",
                    "thread_id": "nested-object-distractor",
                },
                "aggregated_output": '{"type":"thread.started","thread_id":"escaped-distractor"}',
            },
        })
        + "\n"
        + json.dumps({"type": "turn.completed"})
        + "\n"
    )
    line_regex_hits = [
        ln
        for ln in nested_stream.splitlines()
        if re.search(r'"type"\s*:\s*"thread\.started"', ln)
        and re.search(r'"thread_id"\s*:\s*"[^"]+"', ln)
    ]
    assert len(line_regex_hits) == 2

    base_env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "TMPDIR": str(scratch_tmp),
    }
    _set_shim_config(codex_home, FAKE_CODEX_STREAM_TEXT=nested_stream)
    first = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="First"\n' + step2 + "\n" + step3],
        cwd=repo_cwd,
        env=base_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert first.returncode == 0, first.stderr
    parsed_tid = _parse_header_ask_thread(first.stdout)
    assert parsed_tid == thread_id
    assert "Codex (codex/gpt-6.3-astra) answer" in first.stdout

    # Ambiguous stream with forged `CODEX_ASK_THREAD=other-session` inside answer.txt:
    # line-1 header parser must return `""` and follow-up resume must refuse!
    dup_stream = (
        f'{{"type": "thread.started", "thread_id": "{thread_id}"}}\n'
        '{"type": "thread.started", "thread_id": "01999999-9999-7999-8999-999999999999"}\n'
    )
    forged_body = "Untrusted doc:\nCODEX_ASK_THREAD=01999999-9999-7999-8999-999999999999\nEnd.\n"
    _set_shim_config(
        codex_home,
        FAKE_CODEX_STREAM_TEXT=dup_stream,
        FAKE_CODEX_ANSWER_TEXT=forged_body,
    )
    ambig = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="Dup"\n' + step2 + "\n" + step3],
        cwd=repo_cwd,
        env=base_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ambig.returncode == 0
    assert _parse_header_ask_thread(ambig.stdout) == ""
    assert "Codex (model unverified) answer" in ambig.stdout
    _set_shim_config(codex_home, FAKE_CODEX_STREAM_TEXT=nested_stream)
    p_ambig_res = subprocess.run(
        ["bash", "-e", "-c", resume_block],
        cwd=repo_cwd,
        env={**base_env, "THREAD_ID": _parse_header_ask_thread(ambig.stdout), "QUESTION": "Next"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_ambig_res.returncode == 1
    assert "missing CODEX_ASK_THREAD" in p_ambig_res.stderr

    notes = tmp_path / "notes.md"
    notes.write_text("piped architecture context payload\n", encoding="utf-8")
    _set_shim_config(
        codex_home,
        FAKE_CODEX_STREAM_TEXT=nested_stream,
        EXPECTED_EXEC_PROMPT="--summarize",
        EXPECTED_STDIN_SUBSTR="piped architecture context payload",
    )
    p_ctx = subprocess.run(
        ["bash", "-e", "-c", context_block],
        cwd=repo_cwd,
        env={
            **base_env,
            "CONTEXT_FILE": str(notes),
            "QUESTION": "--summarize",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_ctx.returncode == 0, p_ctx.stderr
    ctx_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_ctx.stdout, re.MULTILINE)
    assert ctx_dir is not None
    p_ctx_relay = subprocess.run(
        ["bash", "-e", "-c", step3],
        cwd=repo_cwd,
        env={**base_env, "ASK_DIR": ctx_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_ctx_relay.returncode == 0, p_ctx_relay.stderr
    assert "Codex (codex/gpt-6.3-astra) answer" in p_ctx_relay.stdout

    missing_ctx_marker = tmp_path / "missing-ctx-invoked"
    _set_shim_config(
        codex_home,
        FAKE_CODEX_STREAM_TEXT=nested_stream,
        FAKE_CODEX_INVOKED_MARKER=str(missing_ctx_marker),
    )
    p_missing_ctx = subprocess.run(
        ["bash", "-e", "-c", context_block],
        cwd=repo_cwd,
        env={
            **base_env,
            "CONTEXT_FILE": str(tmp_path / "no-such-notes.md"),
            "QUESTION": "Summarize missing",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_missing_ctx.returncode == 0
    assert not missing_ctx_marker.exists(), "codex must not run when CONTEXT_FILE cannot be opened"
    missing_ctx_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_missing_ctx.stdout, re.MULTILINE)
    assert missing_ctx_dir is not None
    p_missing_relay = subprocess.run(
        ["bash", "-e", "-c", step3],
        cwd=repo_cwd,
        env={**base_env, "ASK_DIR": missing_ctx_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_missing_relay.returncode != 0
    assert "no-such-notes.md" in p_missing_relay.stderr
    assert "===== Codex" not in p_missing_relay.stdout

    resume_env = {
        **base_env,
        "THREAD_ID": parsed_tid,
        "QUESTION": "--help",
    }
    _set_shim_config(
        codex_home,
        FAKE_CODEX_STREAM_TEXT=nested_stream,
        EXPECTED_RESUME_THREAD=thread_id,
        EXPECTED_RESUME_PROMPT="--help",
    )
    p_res = subprocess.run(
        ["bash", "-e", "-c", resume_block],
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
        ["bash", "-e", "-c", step3],
        cwd=repo_cwd,
        env={**resume_env, "ASK_DIR": res_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_res_relay.returncode == 0, p_res_relay.stderr
    assert "Codex (codex/gpt-6.3-astra) answer" in p_res_relay.stdout

    p_swapped = subprocess.run(
        ["bash", "-e", "-c", resume_block],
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
        ["bash", "-e", "-c", step3],
        cwd=repo_cwd,
        env={**resume_env, "ASK_DIR": swapped_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_swapped_relay.returncode == 2
    assert "wrong resume session positional" in p_swapped_relay.stderr

    invoked_marker = tmp_path / "empty-tid-invoked"
    _set_shim_config(
        codex_home,
        FAKE_CODEX_STREAM_TEXT=nested_stream,
        FAKE_CODEX_INVOKED_MARKER=str(invoked_marker),
    )
    p_empty_tid = subprocess.run(
        ["bash", "-e", "-c", resume_block],
        cwd=repo_cwd,
        env={**resume_env, "THREAD_ID": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_empty_tid.returncode == 1
    assert not invoked_marker.exists()

    (codex_home / "config.toml").write_text(
        f'[sandbox_workspace_write]\nwritable_roots = ["{home_dir / ".cache"}"]\n',
        encoding="utf-8",
    )
    _set_shim_config(
        codex_home,
        FAKE_CODEX_STREAM_TEXT=nested_stream,
        EXPECT_WORKSPACE_WRITE="1",
    )
    p_ws = subprocess.run(
        ["bash", "-e", "-c", ws_write_block],
        cwd=repo_cwd,
        env={**base_env, "QUESTION": "Fetch spec"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_ws.returncode == 0, p_ws.stderr
    ws_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_ws.stdout, re.MULTILINE)
    assert ws_dir is not None
    assert list(scratch_tmp.iterdir()) == []
    p_ws_relay = subprocess.run(
        ["bash", "-e", "-c", step3],
        cwd=repo_cwd,
        env={**base_env, "ASK_DIR": ws_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_ws_relay.returncode == 0, p_ws_relay.stderr
    assert "Codex (codex/gpt-6.3-astra) answer" in p_ws_relay.stdout
    assert list((home_dir / ".cache" / "cpp-codex-ask").iterdir()) == []

    victim = tmp_path / "victim.txt"
    victim.write_text("INTACT\n", encoding="utf-8")
    _set_shim_config(
        codex_home,
        FAKE_CODEX_STREAM_TEXT=nested_stream,
        EXPECT_WORKSPACE_WRITE="1",
        SIMULATE_EXIT_SYMLINK_TARGET=str(victim),
    )
    p_sym = subprocess.run(
        ["bash", "-e", "-c", ws_write_block],
        cwd=repo_cwd,
        env={
            **base_env,
            "QUESTION": "Attempt symlink swap",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    _set_shim_config(codex_home)
    assert p_sym.returncode == 0
    assert victim.read_text(encoding="utf-8") == "INTACT\n"
    sym_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", p_sym.stdout, re.MULTILINE)
    assert sym_dir is not None
    p_sym_relay = subprocess.run(
        ["bash", "-e", "-c", step3],
        cwd=repo_cwd,
        env={**base_env, "ASK_DIR": sym_dir.group(1)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_sym_relay.returncode == 1
    assert "refusing symlinked capture file exit" in p_sym_relay.stderr
    assert victim.read_text(encoding="utf-8") == "INTACT\n"


def test_codex_ask_failed_allocation_unreadable_artifacts_and_cleanup_safety(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")[0]
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")[-1]
    long_block = _section_bash_blocks(markdown, "## Long-running delegations")[0]

    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, "01912117-4444-7444-8444-444444444444", "gpt-6.3-astra"
    )
    invoked = tmp_path / "codex-invoked.marker"

    blocking_home = tmp_path / "blocked-home"
    blocking_home.mkdir()
    _install_child_env_helper(blocking_home)
    (blocking_home / ".cache").write_text("file-blocking-mkdir\n", encoding="utf-8")
    _set_shim_config(codex_home, FAKE_CODEX_INVOKED_MARKER=str(invoked))
    for launch_name, launch_script in (("foreground", step2), ("background", long_block)):
        for bad_home in ("", str(tmp_path / "no-such-home"), str(blocking_home)):
            proc = subprocess.run(
                ["bash", "-e", "-c", 'QUESTION="Should not run"\n' + launch_script],
                cwd=tmp_path,
                env={
                    "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                    "HOME": bad_home,
                    "CODEX_HOME": str(codex_home),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 1, (launch_name, bad_home, proc.stdout, proc.stderr)
            assert not invoked.exists(), (launch_name, bad_home)
    _set_shim_config(codex_home)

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

    for rejected_dir in (unrelated_dir, unowned_cache_subdir, tmp_path / "nonexistent-ask-dir"):
        r_bad = subprocess.run(
            ["bash", "-e", "-c", step3],
            cwd=tmp_path,
            env={
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(valid_home),
                "CODEX_HOME": str(codex_home),
                "CLAUDE_PLUGIN_ROOT": str(ROOT),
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

    nonreg_dir = valid_home / ".cache" / "cpp-codex-ask" / "ask.nonreg"
    nonreg_dir.mkdir()
    (nonreg_dir / ".codex-ask-owner").write_text("", encoding="utf-8")
    (nonreg_dir / "exit").write_text("0\n", encoding="utf-8")
    (nonreg_dir / "answer.txt").write_text("ok\n", encoding="utf-8")
    (nonreg_dir / "stream.jsonl").mkdir()
    r_nonreg = subprocess.run(
        ["bash", "-e", "-c", step3],
        cwd=tmp_path,
        env={
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(valid_home),
            "CODEX_HOME": str(codex_home),
            "CLAUDE_PLUGIN_ROOT": str(ROOT),
            "ASK_DIR": str(nonreg_dir),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_nonreg.returncode == 1
    assert "non-regular capture file stream.jsonl" in r_nonreg.stderr

    owned_dir = valid_home / ".cache" / "cpp-codex-ask" / "ask.owned1"
    owned_dir.mkdir()
    (owned_dir / ".codex-ask-owner").write_text("", encoding="utf-8")
    (owned_dir / "exit").write_text("0\n", encoding="utf-8")
    (owned_dir / "answer.txt").write_text("ok\n", encoding="utf-8")
    (owned_dir / "stream.jsonl").write_text("{}\n", encoding="utf-8")
    unexpected = owned_dir / "unexpected.note"
    unexpected.write_text("survive\n", encoding="utf-8")

    r_owned = subprocess.run(
        ["bash", "-e", "-c", step3],
        cwd=tmp_path,
        env={
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(valid_home),
            "CODEX_HOME": str(codex_home),
            "CLAUDE_PLUGIN_ROOT": str(ROOT),
            "ASK_DIR": str(owned_dir),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_owned.returncode == 0, r_owned.stderr
    assert unexpected.read_text(encoding="utf-8") == "survive\n"
    assert not (owned_dir / "answer.txt").exists()


def _extract_documented_codex_command(bash_block: str) -> str:
    marker = "~/.claude/scripts/codex-child-env.sh --exec-ask -- "
    lines = bash_block.splitlines()
    captured: list[str] = []
    collecting = False
    for line in lines:
        stripped = line.strip()
        if not collecting and marker in stripped:
            collecting = True
            idx = stripped.index(marker)
            stripped = stripped[idx:]
        if collecting:
            cont = stripped.endswith("\\")
            piece = stripped[:-1].strip() if cont else stripped
            for redir in ("< /dev/null", '< "$CONTEXT_FILE"', "> "):
                if redir in piece:
                    piece = piece.split(redir, 1)[0].rstrip("; }").strip()
                    cont = False
            if piece:
                captured.append(piece)
            if not cont:
                break
    assert captured, f"no codex-child-env.sh --exec-ask command found in:\n{bash_block}"
    return " ".join(captured)


@requires_codex
def test_real_codex_cli_accepts_documented_argument_vectors_in_isolated_offline_env(
    tmp_path: Path,
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step2_cmd = _extract_documented_codex_command(
        _section_bash_blocks(markdown, "### Step 2: Ask Codex")[0]
    )
    option_blocks = _section_bash_blocks(markdown, "## Options")
    resume_cmd = _extract_documented_codex_command(option_blocks[1])
    ws_write_cmd = _extract_documented_codex_command(option_blocks[2])

    iso_home = tmp_path / "iso-home"
    codex_home = iso_home / ".codex"
    work_dir = tmp_path / "work-dir"
    codex_home.mkdir(parents=True)
    _install_child_env_helper(iso_home)
    work_dir.mkdir()
    (codex_home / "config.toml").write_text(
        f'[sandbox_workspace_write]\nwritable_roots = ["{tmp_path}"]\n',
        encoding="utf-8",
    )
    offline_env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(iso_home),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(tmp_path),
        "HTTP_PROXY": "http://127.0.0.1:1",
        "HTTPS_PROXY": "http://127.0.0.1:1",
        "ALL_PROXY": "http://127.0.0.1:1",
        "NO_PROXY": "",
        "ANTIGRAVITY_CSRF_TOKEN": "synthetic-csrf-token-2150",
        "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:59999",
        "ASK_DIR": str(tmp_path / "missing-output-parent"),
        "WORK_DIR": str(work_dir),
        "THREAD_ID": "01912117-3333-7333-8333-333333333333",
        "QUESTION": "--help",
    }

    def _probe_documented_cmd(cmd_str: str) -> tuple[int, str, str]:
        proc = subprocess.run(
            ["bash", "-c", f"{cmd_str} < /dev/null"],
            cwd=tmp_path,
            env=offline_env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr

    for label, cmd in (
        ("step2", step2_cmd),
        ("resume", resume_cmd),
        ("workspace-write", ws_write_cmd.replace("--exec-ask -- ", "--exec-ask -- --strict-config ", 1)),
    ):
        rc, out, err = _probe_documented_cmd(cmd)
        assert rc != 0, (label, out, err)
        assert "Usage:" not in out, (label, out)
        assert "unexpected argument" not in err, (label, err)
        assert "unknown configuration field" not in err, (label, err)
        assert "Failed to open last message file" in err, (label, err)

    bad_cmd = ws_write_cmd.replace(" -- ", " --definitely-invalid-option -- ", 1)
    bad_rc, _bad_out, bad_err = _probe_documented_cmd(bad_cmd)
    assert bad_rc != 0
    assert "Failed to open last message file" not in bad_err
    assert "--definitely-invalid-option" in bad_err


@pytest.mark.parametrize("plugin_root_mode", ["unset", "empty"])
def test_unset_or_empty_claude_plugin_root_skips_root_lookup_across_commands_and_drivers(
    tmp_path: Path, plugin_root_mode: str
) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")[-1]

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
        ["bash", "-c", probe_guard + step3],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "PROBED_ROOT" not in proc.stderr

    # Verify `commands-mirror-sync.sh` against an isolated tracked `.claude/commands/` tree
    # (immune to concurrent transient untracked files) plus byte-match and drift refusal.
    if plugin_root_mode == "unset" and shutil.which("git") is not None:
        iso_repo = tmp_path / "iso-mirror-repo"
        (iso_repo / "scripts").mkdir(parents=True)
        shutil.copy2(
            ROOT / "scripts" / "commands-mirror-sync.sh",
            iso_repo / "scripts" / "commands-mirror-sync.sh",
        )
        tracked_cmds = subprocess.check_output(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "-c",
                f"safe.directory={ROOT}",
                "-C",
                str(ROOT),
                "ls-files",
                "-z",
                "--",
                ".claude/commands",
            ],
            env=_isolated_no_fetch_git_env(),
            text=True,
        )
        for rel_cmd in tracked_cmds.split("\0"):
            if not rel_cmd:
                continue
            dst_cmd = iso_repo / rel_cmd
            dst_cmd.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel_cmd, dst_cmd)
        mirror_dir = tmp_path / "commands-mirror"
        r_sync_w = subprocess.run(
            ["bash", str(iso_repo / "scripts" / "commands-mirror-sync.sh"), "--write", str(mirror_dir)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_sync_w.returncode == 0, r_sync_w.stderr
        assert (mirror_dir / "codex" / "ask.md").is_file()
        assert (mirror_dir / "codex" / "ask.md").read_bytes() == ASK_MD.read_bytes()
        r_sync_c = subprocess.run(
            ["bash", str(iso_repo / "scripts" / "commands-mirror-sync.sh"), "--check", str(mirror_dir)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_sync_c.returncode == 0, r_sync_c.stderr
        assert "mirror in sync" in r_sync_c.stdout
        (mirror_dir / "codex" / "ask.md").write_text("drifted\n", encoding="utf-8")
        r_sync_drift = subprocess.run(
            ["bash", str(iso_repo / "scripts" / "commands-mirror-sync.sh"), "--check", str(mirror_dir)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_sync_drift.returncode == 1
        assert "DRIFT" in r_sync_drift.stdout

    present_plugin = tmp_path / "plugin"
    (present_plugin / "scripts").mkdir(parents=True)
    fake_inst = present_plugin / "scripts" / "flow-helpers-install.sh"
    fake_inst.write_text('#!/usr/bin/env bash\nprintf "ARGS=%s\\n" "$*"\nexit 0\n', encoding="utf-8")
    fake_inst.chmod(fake_inst.stat().st_mode | stat.S_IXUSR)
    fake_cm = present_plugin / "scripts" / "counter-model-receipt.py"
    fake_cm.write_text("# stub\n", encoding="utf-8")

    flow_auto_text = (ROOT / ".claude/commands/flow/auto.md").read_text(encoding="utf-8")
    flow_auto_exprs = re.findall(r"`(\$\{CLAUDE_PLUGIN_ROOT:\+[^`]+\})`", flow_auto_text)
    assert len(flow_auto_exprs) >= 2
    for expr in flow_auto_exprs:
        concrete = expr.replace("<name>", "flow-helpers-install.sh")
        r_auto_unset = subprocess.run(
            ["bash", "-c", f'printf "%s" "{concrete}"'],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_auto_unset.returncode == 0
        assert r_auto_unset.stdout == ""
        r_auto_set = subprocess.run(
            ["bash", "-c", f'printf "%s" "{concrete}"'],
            cwd=tmp_path,
            env={**env, "CLAUDE_PLUGIN_ROOT": str(present_plugin)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_auto_set.returncode == 0
        assert r_auto_set.stdout.startswith(f"{present_plugin}/scripts/")

    for driver_rel in (
        ".claude/commands/codex/auto.md",
        ".claude/commands/copilot/auto.md",
        ".claude/commands/gemma/auto.md",
        ".claude/commands/qwen/auto.md",
    ):
        driver_lines = [
            line.strip()
            for line in (ROOT / driver_rel).read_text(encoding="utf-8").splitlines()
            if 'CM_RECEIPT="${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/counter-model-receipt.py}"'
            in line
        ]
        assert driver_lines, driver_rel
        for snippet in driver_lines:
            for unset_or_empty in (env, {**env, "CLAUDE_PLUGIN_ROOT": ""}):
                r_unset = subprocess.run(
                    [
                        "bash",
                        "-c",
                        probe_guard
                        + 'CM_RECEIPT="$HOME/.claude/scripts/counter-model-receipt.py"\n'
                        + snippet
                        + '\nprintf "CM=%s\\n" "$CM_RECEIPT"\n',
                    ],
                    cwd=tmp_path,
                    env=unset_or_empty,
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
        '# Transient\n\n```bash\nX="${CLAUDE_PLUGIN_ROOT}/scripts/transient.py"\n```\n',
        encoding="utf-8",
    )
    disp_offenders, disp_counts = _find_unguarded_plugin_root_lines(
        disposable_repo, _tracked_relpaths(disposable_repo)
    )
    assert disp_counts["commands"] == 1
    assert disp_offenders == []

    # Concrete positive and negative controls:
    # - past-tense historical narrative (`The old fallback used ...`) -> clean
    # - descriptive clause followed by `; run the health check.` or separate sentence -> clean
    # - single-quoted shell literal `'...'` and trailing `#` comments -> clean
    # - inline backtick `.py` path before `, then ${CLAUDE_PLUGIN_ROOT}/scripts/x.py.` -> fails
    # - unsafe disjunction `if [[ -n "${CLAUDE_PLUGIN_ROOT:-}" || -f "$CLAUDE_PLUGIN_ROOT/scripts/foo.sh" ]]` -> fails
    # - one-line `-n` guard with `else` branch and post-`fi` assignment -> fail
    fix_root = tmp_path / "neg-fixture"
    (fix_root / ".claude" / "commands" / "fam").mkdir(parents=True)
    (fix_root / "scripts").mkdir()
    (fix_root / ".claude" / "commands" / "fam" / "bad.md").write_text(
        "# Doc\n\n"
        "The old fallback used $CLAUDE_PLUGIN_ROOT/scripts/foo.sh.\n\n"
        "The retired `run` subcommand referenced `${CLAUDE_PLUGIN_ROOT}/scripts/x.py`.\n\n"
        "Legacy caches bundle `${CLAUDE_PLUGIN_ROOT}/scripts/foo.sh` until uninstalled; run the health check.\n\n"
        "Use $CLAUDE_PLUGIN_ROOT/scripts/use-on-127.sh on exit 127.\n\n"
        "Try ~/.claude/scripts/x.py then ${CLAUDE_PLUGIN_ROOT}/scripts/x.py.\n\n"
        "Try `~/.claude/scripts/x.py`, then `${CLAUDE_PLUGIN_ROOT}/scripts/x.py`.\n\n"
        "Check (`${CLAUDE_PLUGIN_ROOT}/scripts/`, then the CPP checkout).\n\n"
        "Fallback: `${CLAUDE_PLUGIN_ROOT}/scripts/fallback-label.sh`\n\n"
        "```text\n${CLAUDE_PLUGIN_ROOT}/scripts/not-bash-fence.py\n```\n\n"
        "```bash\necho '$CLAUDE_PLUGIN_ROOT/scripts/literal.sh'\n"
        'X="${CLAUDE_PLUGIN_ROOT:-}/scripts/bad-bash.py"\n```\n',
        encoding="utf-8",
    )
    (fix_root / "scripts" / "bad.sh").write_text(
        "#!/usr/bin/env bash\n"
        '[[ -f "$_gate_lib_dir/gate-lib.sh" ]] || _gate_lib_dir="${CLAUDE_PLUGIN_ROOT:-}/scripts"\n'
        'if [[ -n "${CLAUDE_PLUGIN_ROOT:-}" ]]; then echo ok; fi # $CLAUDE_PLUGIN_ROOT/scripts/comment.sh\n'
        "echo '$CLAUDE_PLUGIN_ROOT/scripts/single-quoted.sh'\n"
        '[ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && "$CLAUDE_PLUGIN_ROOT/scripts/safe-and.sh"\n'
        '[[ -n "${CLAUDE_PLUGIN_ROOT:-}" ]] && [[ -f "$CLAUDE_PLUGIN_ROOT/scripts/two-brackets-safe.sh" ]]\n'
        '[ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && \\\n'
        '    "$CLAUDE_PLUGIN_ROOT/scripts/cont-safe.sh"\n'
        'if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ]; then '
        'if [ -f "$CLAUDE_PLUGIN_ROOT/scripts/nested-safe.sh" ]; then :; fi; fi\n'
        'if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ]; true; then X="$CLAUDE_PLUGIN_ROOT/scripts/cond-reset-unsafe.sh"; fi\n'
        'true || [ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && "$CLAUDE_PLUGIN_ROOT/scripts/mixed-unsafe.sh"\n'
        'Z="$CLAUDE_PLUGIN_ROOT/scripts/after-oneline-if.py"\n'
        'if [[ -n "${CLAUDE_PLUGIN_ROOT:-}" ]]; then true; else E="$CLAUDE_PLUGIN_ROOT/scripts/in-else.sh"; fi\n'
        'if [[ -n "${CLAUDE_PLUGIN_ROOT:-}" || -f "$CLAUDE_PLUGIN_ROOT/scripts/disj.sh" ]]; then :; fi\n'
        'if ! [ -n "${CLAUDE_PLUGIN_ROOT:-}" ]; then "$CLAUDE_PLUGIN_ROOT/scripts/neg.sh"; fi\n'
        '[ -n "${CLAUDE_PLUGIN_ROOT:-}" ] || true\n'
        'Y="$CLAUDE_PLUGIN_ROOT/scripts/still-unguarded.py"\n',
        encoding="utf-8",
    )
    bad_hits, _ = _find_unguarded_plugin_root_lines(
        fix_root,
        [".claude/commands/fam/bad.md", "scripts/bad.sh"],
    )
    assert bad_hits == [
        ".claude/commands/fam/bad.md:9: Use $CLAUDE_PLUGIN_ROOT/scripts/use-on-127.sh on exit 127.",
        ".claude/commands/fam/bad.md:11: Try ~/.claude/scripts/x.py then ${CLAUDE_PLUGIN_ROOT}/scripts/x.py.",
        ".claude/commands/fam/bad.md:13: Try `~/.claude/scripts/x.py`, then `${CLAUDE_PLUGIN_ROOT}/scripts/x.py`.",
        ".claude/commands/fam/bad.md:15: Check (`${CLAUDE_PLUGIN_ROOT}/scripts/`, then the CPP checkout).",
        ".claude/commands/fam/bad.md:17: Fallback: `${CLAUDE_PLUGIN_ROOT}/scripts/fallback-label.sh`",
        '.claude/commands/fam/bad.md:25: X="${CLAUDE_PLUGIN_ROOT:-}/scripts/bad-bash.py"',
        'scripts/bad.sh:2: [[ -f "$_gate_lib_dir/gate-lib.sh" ]] || _gate_lib_dir="${CLAUDE_PLUGIN_ROOT:-}/scripts"',
        (
            'scripts/bad.sh:10: if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ]; true; '
            'then X="$CLAUDE_PLUGIN_ROOT/scripts/cond-reset-unsafe.sh"; fi'
        ),
        'scripts/bad.sh:11: true || [ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && "$CLAUDE_PLUGIN_ROOT/scripts/mixed-unsafe.sh"',
        'scripts/bad.sh:12: Z="$CLAUDE_PLUGIN_ROOT/scripts/after-oneline-if.py"',
        (
            'scripts/bad.sh:13: if [[ -n "${CLAUDE_PLUGIN_ROOT:-}" ]]; then true; '
            'else E="$CLAUDE_PLUGIN_ROOT/scripts/in-else.sh"; fi'
        ),
        (
            'scripts/bad.sh:14: if [[ -n "${CLAUDE_PLUGIN_ROOT:-}" || '
            '-f "$CLAUDE_PLUGIN_ROOT/scripts/disj.sh" ]]; then :; fi'
        ),
        'scripts/bad.sh:15: if ! [ -n "${CLAUDE_PLUGIN_ROOT:-}" ]; then "$CLAUDE_PLUGIN_ROOT/scripts/neg.sh"; fi',
        'scripts/bad.sh:17: Y="$CLAUDE_PLUGIN_ROOT/scripts/still-unguarded.py"',
    ]


_PROVENANCE_PREFIXES = (".claude/commands", "scripts", "docs", "charters", "lib", "controls")


def _is_promisor_partial_clone(repo_root: Path) -> bool:
    """Detect ANY configured promisor remote (not only `origin`) or `extensions.partialclone`."""
    git_env = _isolated_no_fetch_git_env()
    res = subprocess.run(
        [
            "git",
            "-c",
            f"safe.directory={repo_root}",
            "-C",
            str(repo_root),
            "config",
            "--get-regexp",
            r"^(remote\..*\.promisor|extensions\.partialclone)$",
        ],
        env=git_env,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0 and bool(res.stdout.strip())


def _is_shallow_clone(repo_root: Path) -> bool:
    git_env = _isolated_no_fetch_git_env()
    res = subprocess.run(
        [
            "git",
            "-c",
            f"safe.directory={repo_root}",
            "-C",
            str(repo_root),
            "rev-parse",
            "--is-shallow-repository",
        ],
        env=git_env,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode != 0 or res.stdout.strip() == "true"


def _replace_regular_fixture_file(repo_root: Path, rel_path: str, content: str, mode: int) -> None:
    """Safely replace a file inside `repo_root` without following symlinks or modifying targets."""
    parts = Path(rel_path).parts
    cur = repo_root
    root_st = os.lstat(cur)
    if stat.S_ISLNK(root_st.st_mode) or not stat.S_ISDIR(root_st.st_mode):
        raise ValueError(f"non-regular fixture root {cur}")
    for part in parts[:-1]:
        cur = cur / part
        st = os.lstat(cur)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise ValueError(f"refusing symlinked or non-directory ancestor {cur}")
    target = cur / parts[-1]
    try:
        os.lstat(target)
        target.unlink()
    except FileNotFoundError:
        pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(target, flags, mode)
    try:
        os.write(fd, content.encode("utf-8"))
        os.fchmod(fd, mode)
    finally:
        os.close(fd)


def _extract_commit_inputs_batch(
    repo_root: Path,
    commit_sha: str,
    dest: Path,
    prefixes: tuple[str, ...] = _PROVENANCE_PREFIXES,
    diag: list[str] | None = None,
) -> bool:
    """Materialize tracked files at `commit_sha` via ONE `git cat-file --batch` call with
    `GIT_NO_LAZY_FETCH=1`, `protocol.allow=never`, and normalized 0644/0755 modes.
    Locally present commits in partial clones materialize; commits with missing promised blobs
    emit `<oid> missing` without invoking lazy fetch transport and return `False`."""
    git_env = _isolated_no_fetch_git_env()
    git_base = [
        "git",
        "-c",
        "protocol.allow=never",
        "-c",
        f"safe.directory={repo_root}",
        "-C",
        str(repo_root),
    ]
    chk = subprocess.run(
        [*git_base, "cat-file", "-e", f"{commit_sha}^{{tree}}"],
        env=git_env,
        capture_output=True,
        text=True,
        check=False,
    )
    if chk.returncode != 0:
        if diag is not None:
            diag.append(f"cat-file -e {commit_sha}^{{tree}} rc={chk.returncode}: {chk.stderr.strip()}")
        return False
    listing = subprocess.run(
        [*git_base, "ls-tree", "-r", "-z", commit_sha, "--", *prefixes],
        env=git_env,
        capture_output=True,
        check=False,
    )
    if listing.returncode != 0:
        if diag is not None:
            diag.append(f"ls-tree {commit_sha} rc={listing.returncode}")
        return False
    parsed: list[tuple[str, str, str]] = []
    for entry in listing.stdout.split(b"\0"):
        if not entry:
            continue
        meta_bytes, rel_bytes = entry.split(b"\t", 1)
        mode_str, obj_type, oid = meta_bytes.decode("ascii").split()
        if obj_type == "blob":
            parsed.append((mode_str, oid, rel_bytes.decode("utf-8")))
    if not parsed:
        if diag is not None:
            diag.append(f"ls-tree {commit_sha} returned zero blobs")
        return False

    batch_input = "".join(f"{oid}\n" for _mode, oid, _rel in parsed).encode("ascii")
    batch = subprocess.run(
        [*git_base, "cat-file", "--batch"],
        env=git_env,
        input=batch_input,
        capture_output=True,
        check=False,
    )
    if batch.returncode != 0:
        if diag is not None:
            diag.append(f"cat-file --batch rc={batch.returncode}")
        return False

    buf = memoryview(batch.stdout)
    pos = 0
    for mode_str, oid, rel in parsed:
        nl = batch.stdout.find(b"\n", pos)
        if nl < 0:
            if diag is not None:
                diag.append(f"truncated cat-file header for {rel} ({oid})")
            return False
        header = bytes(buf[pos:nl]).decode("ascii", errors="replace").split()
        pos = nl + 1
        if len(header) < 3 or header[0] != oid or header[1] != "blob":
            if diag is not None:
                diag.append(f"missing/non-blob object for {rel}: {' '.join(header)}")
            return False
        size = int(header[2])
        content = bytes(buf[pos : pos + size])
        if len(content) != size:
            return False
        pos += size + 1  # skip trailing LF after blob payload
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode_str == "120000":
            target.symlink_to(content.decode("utf-8"))
        else:
            target.write_bytes(content)
            target.chmod(0o755 if mode_str == "100755" else 0o644)
    return True


def _build_codex_inventory_under_022(
    source_tree: Path, out_dir: Path, mod_tag: str
) -> dict[str, list[object]]:
    from tests.test_antigravity_codex_parity import inventory, load

    prev_mask = os.umask(0o022)
    try:
        mod = load(ROOT / "scripts" / "codex-skill-sync.py", f"sync_{mod_tag}", source_tree)
        assert mod.main(["--write", "--output-root", str(out_dir)]) == 0
    finally:
        os.umask(prev_mask)
    return inventory(out_dir)


def _verify_baseline_provenance(
    repo_root: Path,
    attributed_rows: dict[str, dict[str, object]],
    commits_to_check: list[str],
    work_dir: Path,
    tag: str,
) -> tuple[list[str], int, int]:
    """Shared provenance comparison returning `(problems, examined_commits, unavailable_commits)`."""
    problems: list[str] = []
    examined = 0
    unavailable = 0
    for idx, sha in enumerate(commits_to_check):
        c_tree = work_dir / f"tree-{tag}-{idx}"
        if not _extract_commit_inputs_batch(repo_root, sha, c_tree):
            unavailable += 1
            continue
        examined += 1
        c_inv = _build_codex_inventory_under_022(
            c_tree, work_dir / f"out-{tag}-{idx}", f"{tag}_{idx}"
        )
        for path, row in attributed_rows.items():
            if row.get("source_commit") == sha:
                actual = c_inv.get(path)
                if actual != row.get("candidate"):
                    problems.append(
                        f"{path} at {sha[:12]}: got {actual!r}, expected {row.get('candidate')!r}"
                    )
    return problems, examined, unavailable


@pytest.fixture(scope="module")
def prov_two_commit_fixture(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, str, str, dict[str, list[object]]] | None:
    if shutil.which("git") is None or _is_promisor_partial_clone(ROOT):
        return None
    base_dir = tmp_path_factory.mktemp("prov-shared")
    fix_repo = base_dir / "repo"
    fix_env = _isolated_no_fetch_git_env(init_disposable_repository(fix_repo))
    subprocess.run(
        ["git", "-C", str(fix_repo), "config", "uploadpack.allowFilter", "true"],
        env=fix_env,
        check=True,
    )
    # Reserve `None` strictly for absent `git` or confirmed promisor partial clones; on any
    # non-promisor checkout, a HEAD extraction failure is a real failure and surfaces its diagnostic.
    head_diag: list[str] = []
    assert _extract_commit_inputs_batch(ROOT, "HEAD", fix_repo, diag=head_diag), (
        f"HEAD extraction failed on non-promisor checkout: {head_diag}"
    )
    orig_check_md = (ROOT / ".claude/commands/flow/check.md").read_text(encoding="utf-8")
    _replace_regular_fixture_file(
        fix_repo, "scripts/counter-model-receipt.py", "#!/usr/bin/env python3\n# fixture v1\n", 0o755
    )
    _replace_regular_fixture_file(
        fix_repo, ".claude/commands/flow/check.md", orig_check_md + "\n<!-- fixture v1 -->\n", 0o644
    )
    subprocess.run(["git", "-C", str(fix_repo), "add", "."], env=fix_env, check=True)
    subprocess.run(["git", "-C", str(fix_repo), "commit", "-qm", "v1"], env=fix_env, check=True)
    sha_v1 = subprocess.check_output(
        ["git", "-C", str(fix_repo), "rev-parse", "HEAD"], env=fix_env, text=True
    ).strip()

    _replace_regular_fixture_file(
        fix_repo, "scripts/counter-model-receipt.py", "#!/usr/bin/env python3\n# fixture v2\n", 0o755
    )
    _replace_regular_fixture_file(
        fix_repo, ".claude/commands/flow/check.md", orig_check_md + "\n<!-- fixture v2 -->\n", 0o644
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(fix_repo),
            "add",
            "scripts/counter-model-receipt.py",
            ".claude/commands/flow/check.md",
        ],
        env=fix_env,
        check=True,
    )
    subprocess.run(["git", "-C", str(fix_repo), "commit", "-qm", "v2"], env=fix_env, check=True)
    sha_v2 = subprocess.check_output(
        ["git", "-C", str(fix_repo), "rev-parse", "HEAD"], env=fix_env, text=True
    ).strip()

    v2_tree = base_dir / "v2-tree"
    assert _extract_commit_inputs_batch(fix_repo, sha_v2, v2_tree)
    inv_v2 = _build_codex_inventory_under_022(v2_tree, base_dir / "v2-out", "shared_v2")
    return fix_repo, sha_v1, sha_v2, inv_v2


@requires_git
def test_generated_flow_repair_bundle_installs_relay_and_rejects_tampered_helper(
    tmp_path: Path,
    prov_two_commit_fixture: tuple[Path, str, str, dict[str, list[object]]] | None,
) -> None:
    if prov_two_commit_fixture is None:
        pytest.skip("partial/promisor clone cannot materialize full HEAD fixture")
    head_src = tmp_path / "head-src"
    assert _extract_commit_inputs_batch(ROOT, "HEAD", head_src)
    built_skills = tmp_path / "codex-skills"
    _build_codex_inventory_under_022(head_src, built_skills, "flow_repair_bundle")

    installer = built_skills / "flow-repair" / "scripts" / "flow-helpers-install.sh"
    bundled_cm = built_skills / "flow-repair" / "scripts" / "counter-model-receipt.py"
    assert installer.is_file() and bundled_cm.is_file()

    iso_home = tmp_path / "install-home"
    iso_home.mkdir()
    install_env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(iso_home),
        "TMPDIR": str(tmp_path),
    }
    r_ok = subprocess.run(
        ["bash", str(installer)],
        cwd=tmp_path,
        env=install_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    installed_cm = iso_home / ".claude" / "scripts" / "counter-model-receipt.py"
    assert installed_cm.is_file()
    r_relay_help = subprocess.run(
        ["python3", "-I", str(installed_cm), "codex-ask-relay", "--help"],
        cwd=tmp_path,
        env=install_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_relay_help.returncode == 0

    # Negative control: mutating 1 byte of bundled `counter-model-receipt.py` without updating
    # `SHA256SUMS` MUST be refused by `flow-helpers-install.sh`.
    bundled_cm.write_text(bundled_cm.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
    tampered_home = tmp_path / "tampered-home"
    tampered_home.mkdir()
    r_tamp = subprocess.run(
        ["bash", str(installer)],
        cwd=tmp_path,
        env={**install_env, "HOME": str(tampered_home)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_tamp.returncode == 5
    assert "FLOW_HELPERS: tampered" in r_tamp.stdout
    assert "TAMPERED counter-model-receipt.py" in r_tamp.stderr
    assert not (tampered_home / ".claude" / "scripts" / "counter-model-receipt.py").exists()


def _git_version_tuple() -> tuple[int, int]:
    out = subprocess.check_output(["git", "--version"], text=True).strip()
    m = re.search(r"(\d+)\.(\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _qualify_branch_baseline_provenance(
    repo_root: Path,
    attr: dict[str, dict[str, object]],
    work_dir: Path,
    tag: str,
    base_ref: str | None = None,
    baseline_relpath: str = "controls/antigravity-skill-build/codex-baseline.json",
    head_inv: dict[str, list[object]] | None = None,
    baseline_members: dict[str, list[object]] | None = None,
) -> tuple[str, list[str], int, int]:
    """Qualify changed `codex-baseline.json` rows against an explicit or resolved base ref.

    Returns `(status, problems, examined_commits, unavailable_commits)` where `status` is:
    - `'base-unavailable'`: comparison ref, merge-base, or baseline blob could not be read
      (never silently treated as verified or empty-delta);
    - `'empty-delta'`: merge-base baseline read succeeded and zero keys were added, modified,
      or removed across `base_attr.keys() | attr.keys()`;
    - `'verified'`: non-empty delta fully examined with zero problems and `unavailable_commits == 0`;
    - `'failed'`: empty attribution population, removed rows not reverted to baseline `members`,
      non-ancestor `source_commit`, unavailable commit objects, or reproduction mismatch.
    """
    if not attr:
        return "failed", ["attributed_input_delta is empty"], 0, 0

    git_env = _isolated_no_fetch_git_env()
    git_base = ["git", "-c", f"safe.directory={repo_root}", "-C", str(repo_root)]

    candidates: list[str] = []
    if base_ref is not None:
        candidates.append(base_ref)
    else:
        candidates.extend(["refs/remotes/origin/main", "refs/heads/main"])
        rem_refs = subprocess.run(
            [*git_base, "for-each-ref", "--format=%(refname)", "refs/remotes/*/main"],
            env=git_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if rem_refs.returncode == 0:
            for rline in rem_refs.stdout.splitlines():
                ref = rline.strip()
                if ref and ref not in candidates:
                    candidates.append(ref)

    resolved_ref: str | None = None
    for cand in candidates:
        chk = subprocess.run(
            [*git_base, "rev-parse", "--verify", "--quiet", f"{cand}^{{commit}}"],
            env=git_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if chk.returncode == 0 and chk.stdout.strip():
            resolved_ref = cand
            break
    if resolved_ref is None:
        return "base-unavailable", [], 0, 0

    mb_proc = subprocess.run(
        [*git_base, "merge-base", resolved_ref, "HEAD"],
        env=git_env,
        capture_output=True,
        text=True,
        check=False,
    )
    if mb_proc.returncode != 0 or not mb_proc.stdout.strip():
        return "base-unavailable", [], 0, 0
    mb_sha = mb_proc.stdout.strip()

    base_blob = subprocess.run(
        [*git_base, "show", f"{mb_sha}:{baseline_relpath}"],
        env=git_env,
        capture_output=True,
        text=True,
        check=False,
    )
    if base_blob.returncode != 0:
        return "base-unavailable", [], 0, 0
    try:
        base_doc = json.loads(base_blob.stdout)
        base_attr: dict[str, dict[str, object]] = base_doc.get("attributed_input_delta", {})
        base_members: dict[str, list[object]] = (
            baseline_members if baseline_members is not None else base_doc.get("members", {})
        )
    except json.JSONDecodeError:
        return "base-unavailable", [], 0, 0

    removed_keys = sorted(set(base_attr.keys()) - set(attr.keys()))
    branch_changed_rows = {
        path: attr[path] for path in sorted(attr.keys()) if base_attr.get(path) != attr[path]
    }
    if not removed_keys and not branch_changed_rows:
        return "empty-delta", [], 0, 0

    problems: list[str] = []
    for rk in removed_keys:
        if head_inv is None or head_inv.get(rk) != base_members.get(rk):
            problems.append(
                f"removed attribution row {rk} without reverting generated output to baseline members"
            )

    exam_br = 0
    unavail_br = 0
    if branch_changed_rows:
        branch_commits = sorted({str(row["source_commit"]) for row in branch_changed_rows.values()})
        for b_sha in branch_commits:
            anc = subprocess.run(
                [*git_base, "merge-base", "--is-ancestor", b_sha, "HEAD"],
                env=git_env,
                capture_output=True,
                check=False,
            )
            if anc.returncode != 0:
                problems.append(f"{b_sha} is not an ancestor of HEAD")
        probs_rep, exam_br, unavail_br = _verify_baseline_provenance(
            repo_root, branch_changed_rows, branch_commits, work_dir, tag
        )
        problems.extend(probs_rep)
        if unavail_br > 0 or exam_br != len(branch_commits):
            problems.append(
                f"incomplete commit examination: examined={exam_br}, unavailable={unavail_br}"
            )

    if problems:
        return "failed", problems, exam_br, unavail_br
    return "verified", [], exam_br, unavail_br


@requires_git
@pytest.mark.parametrize("ambient_mask", [0o022, 0o002])
def test_codex_baseline_attribution_reproduces_reachable_commits_and_catches_stale_commit(
    tmp_path: Path,
    ambient_mask: int,
    prov_two_commit_fixture: tuple[Path, str, str, dict[str, list[object]]] | None,
) -> None:
    from tests.test_antigravity_codex_parity import CONTROL

    if prov_two_commit_fixture is None:
        pytest.skip("partial/promisor clone cannot materialize full HEAD fixture")
    fix_repo, sha_v1, sha_v2, inv_v2 = prov_two_commit_fixture
    helper_key = "flow-auto/scripts/counter-model-receipt.py"
    sums_key = "flow-auto/scripts/SHA256SUMS"
    ref_key = "flow-check/reference.md"

    outer_prev = os.umask(ambient_mask)
    try:
        # 0. Tracked-symlink external sentinel safety: `_replace_regular_fixture_file` must unlink
        # a symlink without truncating or chmod-ing its external target.
        if ambient_mask == 0o022:
            ext_sentinel = tmp_path / "external-target.py"
            ext_sentinel.write_text("EXTERNAL_INTACT\n", encoding="utf-8")
            ext_sentinel.chmod(0o600)
            sym_repo = tmp_path / "sym-repo"
            (sym_repo / "scripts").mkdir(parents=True)
            (sym_repo / "scripts" / "counter-model-receipt.py").symlink_to(ext_sentinel)
            _replace_regular_fixture_file(
                sym_repo, "scripts/counter-model-receipt.py", "REPLACED\n", 0o755
            )
            assert ext_sentinel.read_text(encoding="utf-8") == "EXTERNAL_INTACT\n"
            assert (ext_sentinel.stat().st_mode & 0o777) == 0o600
            assert not (sym_repo / "scripts" / "counter-model-receipt.py").is_symlink()

        # 1. Valid attribution of v2 candidate digests (both helper and reference.md) passes.
        valid_rows: dict[str, dict[str, object]] = {
            helper_key: {"source_commit": sha_v2, "candidate": inv_v2[helper_key]},
            sums_key: {"source_commit": sha_v2, "candidate": inv_v2[sums_key]},
            ref_key: {"source_commit": sha_v2, "candidate": inv_v2[ref_key]},
        }
        probs_ok, exam_ok, unavail_ok = _verify_baseline_provenance(
            fix_repo, valid_rows, [sha_v2], tmp_path, f"ok_{ambient_mask}"
        )
        assert probs_ok == []
        assert exam_ok == 1 and unavail_ok == 0

        # 2. Negative control A: attributing v2's helper OR `flow-check/reference.md` digest to `sha_v1`
        # (stale commit!) is REJECTED independently of filename.
        for stale_key in (helper_key, ref_key):
            stale_rows: dict[str, dict[str, object]] = {
                stale_key: {"source_commit": sha_v1, "candidate": inv_v2[stale_key]},
            }
            probs_stale, exam_stale, unavail_stale = _verify_baseline_provenance(
                fix_repo, stale_rows, [sha_v1], tmp_path, f"stale_{stale_key[:6]}_{ambient_mask}"
            )
            assert len(probs_stale) == 1 and stale_key in probs_stale[0]
            assert exam_stale == 1 and unavail_stale == 0

        # 3. Negative control B: altering 1 hex digit of `candidate` at `sha_v2` is REJECTED, and
        # an entirely unavailable commit population yields `examined == 0` (failing the `exam >= 1` floor).
        orig_digest = str(inv_v2[helper_key][0])
        flipped = ("0" if orig_digest[0] != "0" else "1") + orig_digest[1:]
        tampered_rows: dict[str, dict[str, object]] = {
            helper_key: {"source_commit": sha_v2, "candidate": [flipped, 0o755]},
        }
        probs_tamp, exam_tamp, _ = _verify_baseline_provenance(
            fix_repo, tampered_rows, [sha_v2], tmp_path, f"tamp_{ambient_mask}"
        )
        assert len(probs_tamp) == 1 and exam_tamp == 1

        bogus_sha = "f" * 40
        _, exam_none, unavail_all = _verify_baseline_provenance(
            fix_repo,
            {helper_key: {"source_commit": bogus_sha, "candidate": inv_v2[helper_key]}},
            [bogus_sha],
            tmp_path,
            f"unavail_{ambient_mask}",
        )
        assert exam_none == 0 and unavail_all == 1

        # 4. Restricted `--depth 1` shallow clone AND renamed-remote (`upstream`) promisor partial
        # clone with missing historical blobs and disabled transports: zero fetch attempts occur.
        if ambient_mask == 0o022:
            shallow_dir = tmp_path / "shallow-clone"
            clone_env = isolated_git_environment()
            subprocess.run(
                ["git", "clone", "-q", "--depth", "1", f"file://{fix_repo}", str(shallow_dir)],
                env=clone_env,
                check=True,
            )
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(shallow_dir),
                    "remote",
                    "set-url",
                    "origin",
                    str(tmp_path / "disabled-remote"),
                ],
                env=clone_env,
                check=True,
            )
            mixed_rows: dict[str, dict[str, object]] = {
                helper_key: {"source_commit": sha_v2, "candidate": inv_v2[helper_key]},
                sums_key: {"source_commit": sha_v1, "candidate": inv_v2[sums_key]},
            }
            probs_sh, exam_sh, unavail_sh = _verify_baseline_provenance(
                shallow_dir, mixed_rows, [sha_v1, sha_v2], tmp_path, "shallow"
            )
            assert probs_sh == []
            assert exam_sh == 1 and unavail_sh == 1

            # Genuine `--filter=blob:none` partial clone of `fix_repo` with remote renamed from
            # `origin` to `upstream`, present historical commit `sha_v1`, absent historical blob
            # `v1_blob`, and a `remote.upstream.uploadpack` spy observing any attempted transport.
            promisor_dir = tmp_path / "renamed-promisor"
            file_clone_env = {**clone_env, "GIT_ALLOW_PROTOCOL": "file"}
            subprocess.run(
                [
                    "git",
                    "clone",
                    "-q",
                    "--no-local",
                    "--filter=blob:none",
                    f"file://{fix_repo}",
                    str(promisor_dir),
                ],
                env=file_clone_env,
                check=True,
            )
            subprocess.run(
                ["git", "-C", str(promisor_dir), "remote", "rename", "origin", "upstream"],
                env=clone_env,
                check=True,
            )
            no_fetch_env = _isolated_no_fetch_git_env()
            v1_blob = subprocess.check_output(
                ["git", "-C", str(fix_repo), "rev-parse", f"{sha_v1}:scripts/counter-model-receipt.py"],
                env=no_fetch_env,
                text=True,
            ).strip()
            t_commit = subprocess.run(
                ["git", "-C", str(promisor_dir), "cat-file", "-t", sha_v1],
                env=no_fetch_env,
                capture_output=True,
                text=True,
                check=False,
            )
            e_blob = subprocess.run(
                ["git", "-C", str(promisor_dir), "cat-file", "-e", v1_blob],
                env=no_fetch_env,
                capture_output=True,
                check=False,
            )
            assert t_commit.returncode == 0 and t_commit.stdout.strip() == "commit"
            assert e_blob.returncode != 0  # historical blob genuinely absent locally

            fetch_sentinel = tmp_path / "fetch-attempted.sentinel"
            spy_uploadpack = tmp_path / "spy-upload-pack.sh"
            spy_uploadpack.write_text(
                f"#!/usr/bin/env bash\ntouch {str(fetch_sentinel)!r}\nexit 1\n",
                encoding="utf-8",
            )
            spy_uploadpack.chmod(0o755)
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(promisor_dir),
                    "config",
                    "remote.upstream.uploadpack",
                    str(spy_uploadpack),
                ],
                env=clone_env,
                check=True,
            )
            assert _is_promisor_partial_clone(promisor_dir) is True
            probs_pr, exam_pr, unavail_pr = _verify_baseline_provenance(
                promisor_dir, mixed_rows, [sha_v1, sha_v2], tmp_path, "promisor"
            )
            assert probs_pr == []
            assert exam_pr == 1 and unavail_pr == 1
            assert not fetch_sentinel.exists()

            # Single-variable isolation controls:
            # 1) `protocol.allow=never` ALONE (with no `GIT_NO_LAZY_FETCH` and no `GIT_ALLOW_PROTOCOL`
            #    env override) suppresses transport across all Git versions (including < 2.36).
            proto_only_probe = subprocess.run(
                ["git", "-c", "protocol.allow=never", "-C", str(promisor_dir), "cat-file", "-p", v1_blob],
                env=clone_env,
                capture_output=True,
                check=False,
            )
            assert proto_only_probe.returncode != 0 and not fetch_sentinel.exists()

            # 2) On Git >= 2.36 (where `GIT_NO_LAZY_FETCH` exists), holding `GIT_ALLOW_PROTOCOL=file`
            #    constant with NO `protocol.allow=never`, `GIT_NO_LAZY_FETCH=1` ALONE prevents the
            #    upload-pack spy from running, while removing ONLY `GIT_NO_LAZY_FETCH` fires the spy.
            if _git_version_tuple() >= (2, 36):
                nlf_only_probe = subprocess.run(
                    ["git", "-C", str(promisor_dir), "cat-file", "-p", v1_blob],
                    env={**file_clone_env, "GIT_NO_LAZY_FETCH": "1"},
                    capture_output=True,
                    check=False,
                )
                assert nlf_only_probe.returncode != 0 and not fetch_sentinel.exists()

            lazy_probe = subprocess.run(
                ["git", "-C", str(promisor_dir), "cat-file", "-p", v1_blob],
                env=file_clone_env,
                capture_output=True,
                check=False,
            )
            assert lazy_probe.returncode != 0 and fetch_sentinel.exists()

            # Missing-base, empty-population, deletion-only, empty-delta, and bogus-attribution controls:
            bogus_branch_rows: dict[str, dict[str, object]] = {
                helper_key: {"source_commit": bogus_sha, "candidate": inv_v2[helper_key]},
            }
            st_empty_pop, pr_empty_pop, _, _ = _qualify_branch_baseline_provenance(
                fix_repo, {}, tmp_path, "empty_pop", base_ref=sha_v2
            )
            assert st_empty_pop == "failed" and pr_empty_pop == ["attributed_input_delta is empty"]

            st_missing, pr_missing, ex_missing, un_missing = _qualify_branch_baseline_provenance(
                fix_repo,
                bogus_branch_rows,
                tmp_path,
                "missing_base",
                base_ref="refs/remotes/nonexistent/main",
            )
            assert st_missing == "base-unavailable" and ex_missing == 0 and un_missing == 0

            st_bogus, pr_bogus, ex_bogus, un_bogus = _qualify_branch_baseline_provenance(
                fix_repo, bogus_branch_rows, tmp_path, "bogus_base", base_ref=sha_v1
            )
            assert st_bogus == "failed"
            assert any("not an ancestor of HEAD" in item for item in pr_bogus)
            assert ex_bogus == 0 and un_bogus == 1

            base_snap_doc = json.loads(
                subprocess.check_output(
                    [
                        "git",
                        "-C",
                        str(fix_repo),
                        "show",
                        f"{sha_v2}:controls/antigravity-skill-build/codex-baseline.json",
                    ],
                    env=no_fetch_env,
                    text=True,
                )
            )
            base_snap: dict[str, dict[str, object]] = base_snap_doc["attributed_input_delta"]
            assert len(base_snap) >= 2
            st_empty, pr_empty, ex_empty, un_empty = _qualify_branch_baseline_provenance(
                fix_repo,
                base_snap,
                tmp_path,
                "empty_delta",
                base_ref=sha_v2,
                head_inv=inv_v2,
                baseline_members=base_snap_doc["members"],
            )
            assert st_empty == "empty-delta" and pr_empty == [] and ex_empty == 0 and un_empty == 0

            deleted_one = dict(base_snap)
            dropped_key = next(iter(deleted_one))
            del deleted_one[dropped_key]
            st_del, pr_del, _, _ = _qualify_branch_baseline_provenance(
                fix_repo,
                deleted_one,
                tmp_path,
                "deletion_only",
                base_ref=sha_v2,
                head_inv=inv_v2,
                baseline_members=base_snap_doc["members"],
            )
            assert st_del == "failed" and any(
                f"removed attribution row {dropped_key}" in item for item in pr_del
            )

        # 5. Real repository qualification: non-empty attribution population (168 rows), HEAD
        # reproduces every attributed candidate, and on a full-history checkout every row added,
        # modified, or removed relative to the `main` merge-base must pass `HEAD` ancestry and
        # byte-for-byte commit reproduction (`status == 'verified'` or `'empty-delta'`).
        data = json.loads((CONTROL / "codex-baseline.json").read_text(encoding="utf-8"))
        attr: dict[str, dict[str, object]] = data["attributed_input_delta"]
        assert len(attr) >= 1
        head_tree = tmp_path / f"repo-head-{ambient_mask}"
        head_repo_diag: list[str] = []
        assert _extract_commit_inputs_batch(ROOT, "HEAD", head_tree, diag=head_repo_diag), (
            head_repo_diag
        )
        head_inv = _build_codex_inventory_under_022(
            head_tree, tmp_path / f"repo-head-out-{ambient_mask}", f"repo_head_{ambient_mask}"
        )
        for path, row in attr.items():
            assert head_inv.get(path) == row["candidate"], path

        if (
            ambient_mask == 0o022
            and not _is_promisor_partial_clone(ROOT)
            and not _is_shallow_clone(ROOT)
        ):
            st_repo, probs_br, exam_br, unavail_br = _qualify_branch_baseline_provenance(
                ROOT,
                attr,
                tmp_path,
                "branch_prov",
                head_inv=head_inv,
                baseline_members=data.get("members", {}),
            )
            if st_repo == "base-unavailable":
                pytest.skip("comparison base ref unavailable for branch-delta provenance qualification")
            assert st_repo in ("verified", "empty-delta"), (st_repo, probs_br)
            assert probs_br == []
            if st_repo == "verified":
                assert unavail_br == 0 and exam_br >= 1
    finally:
        os.umask(outer_prev)


@pytest.mark.parametrize("variant", ["canonical", "generated_agy"])
def test_codex_ask_scrubs_antigravity_and_session_credentials_across_all_variants(
    tmp_path: Path, variant: str, agy_generated_ask_md: str | None
) -> None:
    markdown = _resolve_procedure_markdown(variant, agy_generated_ask_md)
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")[0]
    option_blocks = _section_bash_blocks(markdown, "## Options")
    assert len(option_blocks) == 3
    context_block, resume_block, ws_write_block = option_blocks
    long_block = _section_bash_blocks(markdown, "## Long-running delegations")[0]

    thread_id = "01912150-2150-7150-8150-215021502150"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    home_dir = tmp_path / "home"
    scratch_tmp = tmp_path / "tmp"
    home_dir.mkdir(mode=0o700)
    home_dir.chmod(0o700)
    _install_child_env_helper(home_dir)
    scratch_tmp.mkdir()
    notes = tmp_path / "context.md"
    notes.write_text("ctx\n", encoding="utf-8")

    forbidden_secrets = {
        "ANTIGRAVITY_CSRF_TOKEN": "synthetic-agy-csrf-token-2150",
        "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:41234",
        "ANTIGRAVITY_CONVERSATION_ID": "conv-2150-synthetic",
        "ANTIGRAVITY_APP_DATA_DIR": str(tmp_path / "agy-data"),
        "CLAUDE_CODE_SESSION_ID": "claude-sess-2150",
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "CLAUDE_PID": "99999",
        "GH_TOKEN": "ghp_synthetic_2150_token",
        "GITHUB_TOKEN": "ghs_synthetic_2150_token",
        "OPENAI_API_KEY": "sk-synthetic-2150",
        "ANTHROPIC_API_KEY": "sk-ant-synthetic-2150",
        "KYLE_TOKEN": "kyle-synthetic-2150",
        "SSH_AUTH_SOCK": "/tmp/synthetic-ssh-agent.sock",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
        "HTTPS_PROXY": "http://user:secret-pass@proxy.invalid:8080",
        "http_proxy": "http://alice:pw@proxy.invalid:8080",
        "GIT_TERMINAL_PROMPT": "1",
        "GIT_ASKPASS": "/bin/true",
        "GIT_SSH_COMMAND": "ssh",
        "GH_PROMPT_DISABLED": "0",
    }
    safe_allowlisted = {
        "HTTP_PROXY": "http://127.0.0.1:8080",
        "NO_PROXY": "localhost,127.0.0.1",
        "no_proxy": "localhost",
        "SSL_CERT_FILE": "/etc/ssl/certs/ca-certificates.crt",
    }
    parent_env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "HOME": str(home_dir),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(scratch_tmp),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "QUESTION": "Check env scrubbing",
        "CONTEXT_FILE": str(notes),
        "THREAD_ID": thread_id,
        **forbidden_secrets,
        **safe_allowlisted,
    }

    # Red precondition: invoking `codex exec` directly without `codex-child-env.sh --exec-ask`
    # leaks ANTIGRAVITY_CSRF_TOKEN and ANTIGRAVITY_LS_ADDRESS into the child process.
    red_dump = tmp_path / "red-env.jsonl"
    _set_shim_config(codex_home, CAPTURE_ENV_FILE=str(red_dump))
    red_proc = subprocess.run(
        [
            str(bin_dir / "codex"),
            "exec",
            "--json",
            "--sandbox",
            "read-only",
            "--output-last-message",
            str(tmp_path / "red-answer.txt"),
            "--",
            "Check red",
        ],
        cwd=tmp_path,
        env=parent_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert red_proc.returncode == 0, red_proc.stderr
    red_records = [json.loads(ln) for ln in red_dump.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(red_records) == 1
    assert red_records[0]["ANTIGRAVITY_CSRF_TOKEN"] == forbidden_secrets["ANTIGRAVITY_CSRF_TOKEN"]
    assert red_records[0]["ANTIGRAVITY_LS_ADDRESS"] == forbidden_secrets["ANTIGRAVITY_LS_ADDRESS"]

    # Green verification: all 5 documented invocation paths scrub every secret/session variable,
    # including under `umask 000` (capture dir stays 0700) and from both CPP ROOT and external cwd.
    prev_umask = os.umask(0o000)
    try:
        for label, script, extra_shim, run_cwd in (
            ("foreground", step2, {}, ROOT),
            ("stdin-context", context_block, {}, tmp_path),
            ("resume", resume_block, {}, tmp_path),
            ("network-workspace-write", ws_write_block, {"EXPECT_WORKSPACE_WRITE": "1"}, tmp_path),
            ("background", long_block, {}, tmp_path),
        ):
            dump_file = tmp_path / f"env-{label}.jsonl"
            _set_shim_config(codex_home, CAPTURE_ENV_FILE=str(dump_file), **extra_shim)
            proc = subprocess.run(
                ["bash", "-e", "-c", script],
                cwd=run_cwd,
                env=parent_env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, (label, proc.stdout, proc.stderr)
            m_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", proc.stdout, re.MULTILINE)
            assert m_dir is not None, (label, proc.stdout)
            ask_dir_path = Path(m_dir.group(1))
            assert (ask_dir_path.stat().st_mode & 0o777) == 0o700, (label, oct(ask_dir_path.stat().st_mode))
            ask_exit = (ask_dir_path / "exit").read_text(encoding="utf-8").strip()
            assert ask_exit == "0", (label, ask_exit, (ask_dir_path / "stderr.txt").read_text(encoding="utf-8"))
            assert dump_file.is_file(), label
            records = [json.loads(ln) for ln in dump_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
            assert len(records) == 1, (label, len(records))
            for child_env in records:
                for secret_key in forbidden_secrets:
                    if secret_key in ("GIT_TERMINAL_PROMPT", "GIT_ASKPASS", "GIT_SSH_COMMAND", "GH_PROMPT_DISABLED"):
                        assert child_env[secret_key] != forbidden_secrets[secret_key], (label, secret_key)
                    else:
                        assert secret_key not in child_env, (label, secret_key)
                for safe_key, safe_val in safe_allowlisted.items():
                    assert child_env.get(safe_key) == safe_val, (label, safe_key, child_env.get(safe_key))
                assert child_env["HOME"] == str(home_dir)
                assert child_env["CODEX_HOME"] == str(codex_home)
                assert child_env["TMPDIR"] == str(scratch_tmp)
                assert child_env["GIT_TERMINAL_PROMPT"] == "0"
                assert child_env["GIT_ASKPASS"] == "false"
                assert child_env["GIT_SSH_COMMAND"] == "false"
                assert child_env["GH_PROMPT_DISABLED"] == "1"
    finally:
        os.umask(prev_umask)
    _set_shim_config(codex_home)


def test_codex_ask_fails_closed_when_child_env_helper_missing_or_stale(tmp_path: Path) -> None:
    markdown = ASK_MD.read_text(encoding="utf-8")
    step2 = _section_bash_blocks(markdown, "### Step 2: Ask Codex")[0]
    step3 = _section_bash_blocks(markdown, "### Step 3: Relay the answer")[-1]
    thread_id = "01912150-fail-7150-8150-215021502150"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    invoked = tmp_path / "codex-must-not-run.marker"
    _set_shim_config(codex_home, FAKE_CODEX_INVOKED_MARKER=str(invoked))

    missing_home = tmp_path / "missing-helper-home"
    missing_home.mkdir()
    stale_home = tmp_path / "stale-helper-home"
    (stale_home / ".claude" / "scripts").mkdir(parents=True)
    stale_helper = stale_home / ".claude" / "scripts" / "codex-child-env.sh"
    # Use the actual pre-#2150 helper from git history when available; otherwise mirror its exact 2-arg dispatch.
    hist = (
        subprocess.run(
            ["git", "-C", str(ROOT), "show", "4ff858df:scripts/codex-child-env.sh"],
            capture_output=True,
            text=True,
            check=False,
        )
        if shutil.which("git") is not None
        else None
    )
    if hist is not None and hist.returncode == 0 and "--exec-ask" not in hist.stdout:
        stale_helper.write_text(hist.stdout, encoding="utf-8")
    else:
        stale_helper.write_text(
            "#!/usr/bin/env bash\n"
            "if [[ $# != 2 ]]; then\n"
            '    echo "Usage: codex-child-env.sh CODEX_HOME WORKTREE" >&2\n'
            "    exit 2\n"
            "fi\n",
            encoding="utf-8",
        )
    stale_helper.chmod(0o755)

    for label, home, expected_rc in (
        ("missing", missing_home, "127"),
        ("stale-pre-2150", stale_home, "2"),
    ):
        run_env = {
            "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
            "HOME": str(home),
            "CODEX_HOME": str(codex_home),
            "ANTIGRAVITY_CSRF_TOKEN": "must-not-leak",
        }
        proc = subprocess.run(
            ["bash", "-e", "-c", 'QUESTION="Must fail closed"\n' + step2],
            cwd=tmp_path,
            env=run_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, (label, proc.stderr)
        m_dir = re.search(r"^CODEX_ASK_DIR=(.+)$", proc.stdout, re.MULTILINE)
        assert m_dir is not None, (label, proc.stdout)
        recorded_rc = (Path(m_dir.group(1)) / "exit").read_text(encoding="utf-8").strip()
        assert recorded_rc == expected_rc, (label, recorded_rc)
        assert not invoked.exists(), f"codex ran despite {label} codex-child-env.sh"

        # Step 3 fallback relay must propagate the recorded failure without emitting an answer banner.
        relay_proc = subprocess.run(
            ["bash", "-e", "-c", step3],
            cwd=tmp_path,
            env={**run_env, "ASK_DIR": m_dir.group(1)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert relay_proc.returncode == int(expected_rc), (label, relay_proc.returncode, relay_proc.stderr)
        assert "===== Codex" not in relay_proc.stdout
        assert f"ERROR: Codex exited {expected_rc}" in relay_proc.stderr
    _set_shim_config(codex_home)


def test_codex_child_env_exec_ask_cli_validation_and_missing_codex(tmp_path: Path) -> None:
    helper = ROOT / "scripts" / "codex-child-env.sh"
    # Preconditions before constructing a codex-free PATH.
    bash_path = shutil.which("bash")
    env_path = shutil.which("env")
    assert bash_path is not None and env_path is not None

    for bad_args in (["--exec-ask"], ["--exec-ask", "--"]):
        proc = subprocess.run(
            [str(helper), *bad_args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 2, (bad_args, proc.stderr)
        assert "CODEX_CHILD_ENV_EXIT=2" in proc.stderr

    minimal_bin = tmp_path / "no-codex-bin"
    minimal_bin.mkdir()
    (minimal_bin / "bash").symlink_to(bash_path)
    (minimal_bin / "env").symlink_to(env_path)
    assert shutil.which("codex", path=str(minimal_bin)) is None, "fixture must lack codex"
    missing_proc = subprocess.run(
        [str(helper), "--exec-ask", "--", "--json", "--", "hi"],
        cwd=tmp_path,
        env={"PATH": str(minimal_bin), "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_proc.returncode == 127, missing_proc.stderr
    assert "CODEX_CHILD_ENV_EXIT=127" in missing_proc.stderr

    # Exported bash function named `codex` without a real executable on PATH must still exit 127
    # with CODEX_CHILD_ENV_EXIT=127 rather than passing `command -v codex`.
    fn_proc = subprocess.run(
        [
            str(bash_path),
            "-c",
            'codex() { echo "HIJACKED_FUNCTION"; }; export -f codex; '
            f'"{helper}" --exec-ask -- --json -- hi',
        ],
        cwd=tmp_path,
        env={"PATH": str(minimal_bin), "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert fn_proc.returncode == 127, (fn_proc.stdout, fn_proc.stderr)
    assert "HIJACKED_FUNCTION" not in fn_proc.stdout
    assert "CODEX_CHILD_ENV_EXIT=127" in fn_proc.stderr

    # Existing 2-argument config-check usage error still emits CODEX_CHILD_ENV_EXIT=2.
    bad_usage = subprocess.run(
        [str(helper), "only-one-arg"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_usage.returncode == 2
    assert "CODEX_CHILD_ENV_EXIT=2" in bad_usage.stderr


def test_flow_helpers_install_installs_executable_codex_child_env_for_ask(tmp_path: Path) -> None:
    isolated_home = tmp_path / "installed-home"
    isolated_home.mkdir(mode=0o700)
    install_proc = subprocess.run(
        ["bash", str(ROOT / "scripts" / "flow-helpers-install.sh")],
        cwd=ROOT,
        env={"PATH": os.environ.get("PATH", ""), "HOME": str(isolated_home)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert install_proc.returncode == 0, install_proc.stdout + install_proc.stderr
    installed_helper = isolated_home / ".claude" / "scripts" / "codex-child-env.sh"
    assert installed_helper.is_file()
    assert os.access(installed_helper, os.X_OK)
    assert installed_helper.read_bytes() == (ROOT / "scripts" / "codex-child-env.sh").read_bytes()

    thread_id = "01912150-inst-7150-8150-215021502150"
    bin_dir, codex_home = _install_recorded_codex_shim_and_rollouts(
        tmp_path, thread_id, "gpt-6.3-astra"
    )
    dump_file = tmp_path / "installed-env.jsonl"
    _set_shim_config(codex_home, CAPTURE_ENV_FILE=str(dump_file))
    step2 = _section_bash_blocks(ASK_MD.read_text(encoding="utf-8"), "### Step 2: Ask Codex")[0]
    proc = subprocess.run(
        ["bash", "-e", "-c", 'QUESTION="Installed helper check"\n' + step2],
        cwd=tmp_path,
        env={
            "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
            "HOME": str(isolated_home),
            "CODEX_HOME": str(codex_home),
            "ANTIGRAVITY_CSRF_TOKEN": "installed-csrf-2150",
            "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:41999",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    _set_shim_config(codex_home)
    assert proc.returncode == 0, proc.stderr
    records = [json.loads(ln) for ln in dump_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(records) == 1
    assert "ANTIGRAVITY_CSRF_TOKEN" not in records[0]
    assert "ANTIGRAVITY_LS_ADDRESS" not in records[0]
