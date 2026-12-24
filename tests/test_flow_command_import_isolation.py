"""Import-path isolation for flow command docs and generated skills (issue #2208).

Issue #2148 isolated `scripts/flow-finish-gate.sh` and `lib/cicd/{steps,manifest}.py`
with Python safe-path mode (`-P`), pinned `PYTHONPATH="$CPP_DIR"`, and scrubbed
launcher/venv environment variables so a consumer repository's `lib/security.py` or
`lib/cicd.py` cannot shadow CPP's own modules.

This test suite enforces the same invariant across documented command fallbacks
and their generated Codex, Antigravity (AGY), and Qwen skill copies:

1. Doc-scan pin over `COMMAND_DOC_SCAN_DIRS` (currently `.claude/commands/flow`;
   named constant so #2223 can widen it to `.claude/commands` and `.claude/skills`)
   and generated `GENERATED_SKILL_PREFIXES` (`flow-*`) Codex/AGY/Qwen skills:
   - Identifies Python command boundaries and parses interpreter options so
     unrelated commands (`git commit -m "lib.cicd: ..."`) are ignored while
     combined/attached Python flags (`-Bm`, `-c'import lib.cicd'`) are caught.
   - Requires `-P`/`-I` before `-m lib.<x>` or `-c` importing `lib.*`, including
     across backslash line continuations, multiline quotes, and `$( ... )`.
   - Requires a pinned `PYTHONPATH=` assignment (rejecting absent assignments,
     `$PYTHONPATH` / `${PYTHONPATH}`, `$PWD` / `${PWD}`, `$(pwd)` / backticks,
     `.` entries, and empty colon components).
   - Requires all seven `-u` environment scrubs on `uv` launchers.
   - Pins exact per-document and per-generated-skill invocation inventories.
2. AGY exact-anchor proof: independently mutating or duplicating each updated
   anchor in `lib/antigravity_commands.py` (`_FLOW_FINISH_AGY_REPLACEMENTS` and
   `_FLOW_AUTO_AGY_REPLACEMENTS`) raises `AdapterError` loudly.
3. Real consumer-shadowing reproductions (no `uv` stub) executing the verbatim
   fallback bash blocks from `flow/finish.md` (Step 2b `lib.security` and Step 1c
   `lib.cicd flow-host`), `flow/deploy.md` (Step 4b Fallback `lib.security` and
   Step 4b Runner `lib.cicd run --plan deploy`), and `flow/check.md` (Step 1 +
   Step 4 `lib.security`, plus generated AGY `flow-check/SKILL.md`) against:
   - An unconfigured consumer with PASS-forging `lib/security.py`,
     `FLOW_CI_HOST: ready`-forging `lib/cicd.py`, a real consumer virtual
     environment with a verified `.pth` canary on `PATH` and
     `UV_PROJECT_ENVIRONMENT`, paths containing spaces, and a CRITICAL secret leak.
   - An adopted clean consumer with recorded `.claude/cicd.yml` and host record
     plus the same decoy `lib/security.py` and `lib/cicd.py` modules, verifying
     real positive PASS / `FLOW_CI_HOST` verdicts.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import venv
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from lib import antigravity_commands as agy_commands
from lib import qwen_commands
from lib.antigravity_skills import Snapshot, link_parser
from lib.cicd.host import in_container
from lib.disposable_git import init_disposable_repository, isolated_git_environment
from lib.host_update.models import AdapterError, ExpectedMember, Revision
from tests.conftest import uv_child_env

ROOT = Path(__file__).resolve().parents[1]

requires_git = pytest.mark.skipif(
    shutil.which("git") is None,
    reason="git absent in the CI validate image",
)

#: Scope constants for the doc-scan pin (#2208 covers `.claude/commands/flow`;
#: #2223 widens these constants to all of `.claude/commands` and `.claude/skills`).
COMMAND_DOC_SCAN_DIRS: tuple[Path, ...] = (Path(".claude/commands/flow"),)
GENERATED_SKILL_PREFIXES: tuple[str, ...] = ("flow-",)

#: Exact seven `-u` scrubs required on `uv run` launchers executing CPP's `lib.*`.
REQUIRED_UV_ENV_SCRUBS: tuple[str, ...] = (
    "UV_PROJECT_ENVIRONMENT",
    "VIRTUAL_ENV",
    "UV_PROJECT",
    "UV_WORKING_DIR",
    "UV_WORKING_DIRECTORY",
    "UV_CONFIG_FILE",
    "PYTHONHOME",
)

#: Exact per-document and per-generated-skill invocation inventories for #2208 scope.
EXPECTED_SOURCE_INVOCATIONS: dict[str, int] = {
    ".claude/commands/flow/auto.md": 2,
    ".claude/commands/flow/check.md": 1,
    ".claude/commands/flow/deploy.md": 7,
    ".claude/commands/flow/doctor.md": 4,
    ".claude/commands/flow/finish.md": 2,
}
EXPECTED_CODEX_INVOCATIONS: dict[str, int] = {
    "codex/skills/flow-auto/reference.md": 2,
    "codex/skills/flow-check/reference.md": 1,
    "codex/skills/flow-deploy/reference.md": 7,
    "codex/skills/flow-doctor/reference.md": 4,
    "codex/skills/flow-finish/reference.md": 2,
}
EXPECTED_AGY_INVOCATIONS: dict[str, int] = {
    "agy/flow-auto/SKILL.md": 3,
    "agy/flow-check/SKILL.md": 1,
    "agy/flow-finish/SKILL.md": 2,
}
EXPECTED_QWEN_INVOCATIONS: dict[str, int] = {
    "qwen/flow-check/SKILL.md": 1,
}

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_SHELL_LANGS = frozenset({"", "bash", "sh", "shell"})
_LIB_IMPORT_RE = re.compile(r"\b(?:from\s+lib(?:\.|\s+import\b)|import\s+lib(?:\.|\b))")
_PYTHON_BIN_RE = re.compile(
    r"^(?:python(?:\d+(?:\.\d+)*)?|\$\{?[A-Z_]*PYTHON[A-Z_]*\}?)$"
)
_UNSAFE_PYTHONPATH_RE = re.compile(
    r"\$\{?PYTHONPATH\b"
    r"|\$\{?PWD\b"
    r"|__CMD_SUB__|\$\(|`"
    r"|(?:^|:)\.(?=:|$)"
    r"|^:|:$|::"
)


class _WorkingTreeSnapshot:
    """Snapshot view faithfully reflecting working-tree edits, additions, and deletions."""

    def __init__(
        self,
        base: Snapshot,
        root: Path,
        overrides: Mapping[str, bytes] | None = None,
    ) -> None:
        self.revision = base.revision
        self._root = root
        self._overrides = dict(overrides or {})
        files: dict[str, tuple[int, str]] = {}
        for rel_path, entry in base.files.items():
            if rel_path in self._overrides or (root / rel_path).is_file():
                files[rel_path] = entry
        untracked = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard"],
            env=isolated_git_environment(),
            text=True,
        ).splitlines()
        for rel_path in untracked:
            live = root / rel_path
            if rel_path and live.is_file() and rel_path not in files:
                mode = live.stat().st_mode & 0o777
                files[rel_path] = (0o100000 | mode, "working-tree")
        for rel_path in self._overrides:
            files.setdefault(rel_path, (0o100644, "override"))
        self.files = files

    def read(self, path: str) -> ExpectedMember:
        if path not in self.files:
            raise FileNotFoundError(f"path absent from working-tree snapshot: {path}")
        mode = self.files[path][0] & 0o777
        if path in self._overrides:
            return ExpectedMember(self._overrides[path], mode)
        live = self._root / path
        if not live.is_file():
            raise FileNotFoundError(f"tracked path deleted from working tree: {path}")
        return ExpectedMember(live.read_bytes(), mode)


def _head_revision() -> Revision:
    sha = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        env=isolated_git_environment(),
        text=True,
    ).strip()
    return Revision(sha, ROOT)


def _working_tree_snapshot(
    overrides: Mapping[str, bytes] | None = None,
) -> tuple[_WorkingTreeSnapshot, str]:
    rev = _head_revision()
    return _WorkingTreeSnapshot(Snapshot(rev), ROOT, overrides=overrides), rev.commit


def _load_codex_skill_sync() -> Any:
    name = "cpp_test_codex_skill_sync_2208"
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts/codex-skill-sync.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _advance_quote_state(line: str, quote: str) -> str:
    """Track unclosed single/double quotes across lines of a shell statement."""
    escaped = False
    for ch in line:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote != "'":
            escaped = True
            continue
        if quote:
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#":
            break
    return quote


def _fenced_shell_statements(text: str) -> list[tuple[int, str]]:
    """Extract logical shell statements from fenced shell blocks, joining `\\` continuations and multiline quotes."""
    results: list[tuple[int, str]] = []
    fence_char = ""
    fence_len = 0
    in_shell_fence = False
    pending = ""
    pending_start = 1
    open_quote = ""

    for lineno, line in enumerate(text.splitlines(), 1):
        fence_match = _FENCE_RE.match(line)
        if fence_match and not open_quote:
            marker, info = fence_match.group(1), fence_match.group(2).strip()
            if not fence_char:
                fence_char = marker[0]
                fence_len = len(marker)
                lang = info.split()[0].lower() if info else ""
                in_shell_fence = lang in _SHELL_LANGS
                pending = ""
                open_quote = ""
                continue
            if marker[0] == fence_char and len(marker) >= fence_len and not info:
                if in_shell_fence and pending:
                    results.append((pending_start, pending))
                    pending = ""
                fence_char = ""
                fence_len = 0
                in_shell_fence = False
                open_quote = ""
                continue

        if not in_shell_fence:
            continue

        if not pending:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            pending_start = lineno

        stripped_right = line.rstrip()
        if not open_quote and stripped_right.endswith("\\"):
            bs_count = len(stripped_right) - len(stripped_right.rstrip("\\"))
            if bs_count % 2 == 1:
                pending += stripped_right[:-1] + " "
                continue

        open_quote = _advance_quote_state(line, open_quote)
        if open_quote:
            pending += line + "\n"
            continue

        results.append((pending_start, pending + line))
        pending = ""

    if in_shell_fence and pending:
        results.append((pending_start, pending))
    return results


def _split_shell_segments(statement: str) -> list[str]:
    """Split a shell statement on unquoted separators and recursively extract `$(...)` / backticks."""
    segments: list[str] = []
    nested: list[str] = []
    start = 0
    quote = ""
    escaped = False
    i = 0
    length = len(statement)

    while i < length:
        ch = statement[i]
        if escaped:
            escaped = False
            i += 1
            continue
        if ch == "\\" and quote != "'":
            escaped = True
            i += 1
            continue
        if quote == "'":
            if ch == "'":
                quote = ""
            i += 1
            continue
        if ch == "$" and i + 1 < length and statement[i + 1] == "(":
            inner_start = i + 2
            depth = 1
            j = inner_start
            inner_q = ""
            inner_esc = False
            while j < length and depth > 0:
                c = statement[j]
                if inner_esc:
                    inner_esc = False
                elif c == "\\" and inner_q != "'":
                    inner_esc = True
                elif inner_q:
                    if c == inner_q:
                        inner_q = ""
                elif c in ("'", '"'):
                    inner_q = c
                elif c == "$" and j + 1 < length and statement[j + 1] == "(":
                    depth += 1
                    j += 1
                elif c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            nested.append(statement[inner_start:j])
            i = j + 1
            continue
        if ch == "`":
            j = i + 1
            inner_esc = False
            while j < length:
                c = statement[j]
                if inner_esc:
                    inner_esc = False
                elif c == "\\":
                    inner_esc = True
                elif c == "`":
                    break
                j += 1
            nested.append(statement[i + 1 : j])
            i = j + 1
            continue
        if quote == '"':
            if ch == '"':
                quote = ""
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if ch == "#" and (i == 0 or statement[i - 1].isspace()):
            break
        if ch in (";", "|", "&", "\n"):
            seg = statement[start:i].strip()
            if seg:
                segments.append(seg)
            if i + 1 < length and statement[i + 1] == ch and ch in ("|", "&"):
                i += 2
            else:
                i += 1
            start = i
            continue
        i += 1

    tail = statement[start:i].strip()
    if tail:
        segments.append(tail)

    all_segments = list(segments)
    for sub in nested:
        all_segments.extend(_split_shell_segments(sub))
    return all_segments


def _tokenize_segment(segment: str) -> list[str]:
    """Tokenize a shell command segment, tolerating unbalanced quotes in synthetic snippets."""
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def _is_python_token(token: str) -> bool:
    base = Path(token).name if "/" in token else token
    return bool(_PYTHON_BIN_RE.match(base))


def _strip_outer_command_sub(segment: str) -> str:
    """Replace inner `$(...)` and backtick spans with `__CMD_SUB__` for outer-segment parsing."""
    out: list[str] = []
    quote = ""
    escaped = False
    i = 0
    length = len(segment)
    while i < length:
        ch = segment[i]
        if escaped:
            out.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and quote != "'":
            out.append(ch)
            escaped = True
            i += 1
            continue
        if quote == "'":
            out.append(ch)
            if ch == "'":
                quote = ""
            i += 1
            continue
        if ch == "$" and i + 1 < length and segment[i + 1] == "(":
            depth = 1
            j = i + 2
            inner_q = ""
            inner_esc = False
            while j < length and depth > 0:
                c = segment[j]
                if inner_esc:
                    inner_esc = False
                elif c == "\\" and inner_q != "'":
                    inner_esc = True
                elif inner_q:
                    if c == inner_q:
                        inner_q = ""
                elif c in ("'", '"'):
                    inner_q = c
                elif c == "$" and j + 1 < length and segment[j + 1] == "(":
                    depth += 1
                    j += 1
                elif c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            out.append("__CMD_SUB__")
            i = j + 1
            continue
        if ch == "`":
            j = i + 1
            inner_esc = False
            while j < length:
                c = segment[j]
                if inner_esc:
                    inner_esc = False
                elif c == "\\":
                    inner_esc = True
                elif c == "`":
                    break
                j += 1
            out.append("__CMD_SUB__")
            i = j + 1
            continue
        if ch in ("'", '"'):
            quote = "" if quote == ch else ch
        out.append(ch)
        i += 1
    return "".join(out)


def _parse_python_lib_launch(tokens: list[str], py_idx: int) -> tuple[str | None, bool, int]:
    """Parse Python interpreter options after `py_idx` and detect `-m lib.*` or `-c` importing `lib.*`.

    Returns `(launch_desc, safe_path, next_idx)`.
    """
    safe_path = False
    idx = py_idx + 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            return None, safe_path, idx + 1
        if not tok.startswith("-") or tok == "-":
            return None, safe_path, idx
        if tok.startswith("--"):
            if tok == "--check-hash-based-pycs":
                idx += 2
            else:
                idx += 1
            continue

        # Short option cluster (e.g. `-P`, `-Bm`, `-Pm`, `-mlib.cicd`, `-c'import lib.cicd'`).
        chars = tok[1:]
        pos = 0
        while pos < len(chars):
            ch = chars[pos]
            if ch in ("P", "I"):
                safe_path = True
                pos += 1
                continue
            if ch in ("W", "X"):
                if pos + 1 == len(chars):
                    idx += 1
                break
            if ch == "m":
                attached = chars[pos + 1 :]
                if attached:
                    mod = attached
                    next_idx = idx + 1
                elif idx + 1 < len(tokens):
                    mod = tokens[idx + 1]
                    next_idx = idx + 2
                else:
                    return None, safe_path, idx + 1
                if mod.startswith("lib."):
                    return f"-m {mod}", safe_path, next_idx
                return None, safe_path, next_idx
            if ch == "c":
                attached = chars[pos + 1 :]
                if attached:
                    code = attached
                    next_idx = idx + 1
                elif idx + 1 < len(tokens):
                    code = tokens[idx + 1]
                    next_idx = idx + 2
                else:
                    return None, safe_path, idx + 1
                if _LIB_IMPORT_RE.search(code):
                    return "-c <lib import>", safe_path, next_idx
                return None, safe_path, next_idx
            pos += 1
        idx += 1

    return None, safe_path, idx


def _collect_env_unset_vars(prefix_tokens: list[str], uv_idx: int) -> set[str]:
    """Collect `-u <VAR>` / `-u<VAR>` / `--unset=<VAR>` variables passed to `env` before `uv`."""
    env_idx: int | None = None
    for probe in range(uv_idx - 1, -1, -1):
        if Path(prefix_tokens[probe]).name == "env":
            env_idx = probe
            break
    if env_idx is None:
        return set()

    scrubbed: set[str] = set()
    idx = env_idx + 1
    while idx < uv_idx:
        tok = prefix_tokens[idx]
        if tok == "-u" and idx + 1 < uv_idx:
            scrubbed.add(prefix_tokens[idx + 1])
            idx += 2
            continue
        if tok.startswith("-u") and len(tok) > 2:
            scrubbed.add(tok[2:])
            idx += 1
            continue
        if tok.startswith("--unset="):
            scrubbed.add(tok[len("--unset=") :])
            idx += 1
            continue
        if tok == "--unset" and idx + 1 < uv_idx:
            scrubbed.add(prefix_tokens[idx + 1])
            idx += 2
            continue
        idx += 1
    return scrubbed


def scan_markdown_for_unsafe_lib_invocations(text: str, source_label: str) -> tuple[int, list[str]]:
    """Scan fenced shell blocks for Python `lib.*` launches missing `-P`, pinned `PYTHONPATH`, or `uv` scrubs."""
    invocations = 0
    violations: list[str] = []

    for lineno, statement in _fenced_shell_statements(text):
        for raw_segment in _split_shell_segments(statement):
            # Inspect the outer command with nested $(...) collapsed so each $(...) is
            # evaluated once as its own recursively extracted segment, while retaining
            # `__CMD_SUB__` so `PYTHONPATH="$(pwd):..."` is flagged as unpinned.
            segment = _strip_outer_command_sub(raw_segment)
            tokens = _tokenize_segment(segment)
            if not tokens:
                continue

            # Ignore echo/printf lines that only print text.
            lead = 0
            while lead < len(tokens) and (
                tokens[lead] in ("if", "elif", "then", "else", "do", "!", "{", "(")
                or re.match(r"^[A-Za-z_]\w*=", tokens[lead])
            ):
                lead += 1
            if lead < len(tokens) and tokens[lead] in ("echo", "printf"):
                continue

            idx = 0
            while idx < len(tokens):
                if not _is_python_token(tokens[idx]):
                    idx += 1
                    continue

                py_idx = idx
                launch_desc, safe_path, next_idx = _parse_python_lib_launch(tokens, py_idx)
                if launch_desc is None:
                    idx = max(next_idx, py_idx + 1)
                    continue

                invocations += 1
                prefix_tokens = tokens[:py_idx]

                if not safe_path:
                    violations.append(
                        f"{source_label}:{lineno}: `{launch_desc}` runs without `-P` before launch: {raw_segment}"
                    )

                pypath_tokens = [tok for tok in prefix_tokens if tok.startswith("PYTHONPATH=")]
                if not pypath_tokens:
                    violations.append(
                        f"{source_label}:{lineno}: `{launch_desc}` is missing pinned "
                        f"PYTHONPATH= assignment: {raw_segment}"
                    )
                else:
                    for tok in pypath_tokens:
                        val = tok[len("PYTHONPATH=") :]
                        if not val or _UNSAFE_PYTHONPATH_RE.search(val):
                            violations.append(
                                f"{source_label}:{lineno}: unsafe {tok} on `{launch_desc}` "
                                "(unpinned PYTHONPATH, empty colon component, $PWD, or command sub): "
                                f"{raw_segment}"
                            )

                # `uv` launchers must carry all seven `-u` environment scrubs before `uv`.
                uv_indices = [
                    pos for pos, tok in enumerate(prefix_tokens) if Path(tok).name == "uv"
                ]
                if uv_indices:
                    uv_idx = uv_indices[-1]
                    scrubbed = _collect_env_unset_vars(prefix_tokens, uv_idx)
                    missing = [var for var in REQUIRED_UV_ENV_SCRUBS if var not in scrubbed]
                    if missing:
                        violations.append(
                            f"{source_label}:{lineno}: `{launch_desc}` via uv is missing required "
                            f"env -u scrub(s) {', '.join(missing)}: {raw_segment}"
                        )

                idx = max(next_idx, py_idx + 1)

    return invocations, violations


# --- 1. Synthetic controls for the doc-scan detector itself ------------------

_VALID_UV_PREFIX = (
    'PYTHONPATH="$CPP_DIR" env '
    + " ".join(f"-u {var}" for var in REQUIRED_UV_ENV_SCRUBS)
    + ' uv run --project "$CPP_DIR"'
)


def test_detector_catches_missing_safe_path_single_line() -> None:
    doc = f"```bash\n{_VALID_UV_PREFIX} python -m lib.security gate flow_finish\n```\n"
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "single.md")
    assert count == 1
    assert len(violations) == 1 and "without `-P`" in violations[0]


def test_detector_catches_missing_safe_path_across_line_continuations() -> None:
    doc = (
        "```bash\n"
        'PYTHONPATH="$CPP_DIR" \\\n'
        "  env " + " ".join(f"-u {var}" for var in REQUIRED_UV_ENV_SCRUBS) + " \\\n"
        '  uv run --project "$CPP_DIR" \\\n'
        "  python \\\n"
        "  -m lib.security gate flow_finish\n"
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "cont.md")
    assert count == 1
    assert len(violations) == 1 and "without `-P`" in violations[0]


def test_detector_catches_missing_safe_path_inside_command_substitution() -> None:
    doc = (
        "```bash\n"
        f"GATE_OUT=$({_VALID_UV_PREFIX} python -m lib.security gate flow_finish 2>&1)\n"
        f'QUOTED="$({_VALID_UV_PREFIX} python -m lib.cicd check)"\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "sub.md")
    assert count == 2
    assert len(violations) == 2 and all("without `-P`" in v for v in violations)


def test_detector_rejects_safe_path_flag_placed_after_minus_m() -> None:
    doc = f"```bash\n{_VALID_UV_PREFIX} python -m lib.security -P gate flow_finish\n```\n"
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "after-m.md")
    assert count == 1
    assert len(violations) == 1 and "without `-P`" in violations[0]


def test_detector_ignores_non_python_commands_with_minus_m_lib_arg() -> None:
    """Non-Python commands carrying `-m "lib.cicd: ..."` must not produce false positives."""
    doc = (
        "```bash\n"
        'git commit -m "lib.cicd: fix deployment checks"\n'
        'git tag -a v1.0 -m "lib.security release"\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "git-commit.md")
    assert count == 0
    assert violations == []


@pytest.mark.parametrize(
    "unsafe_py_tail",
    [
        "python -Bm lib.cicd check",
        "python -Bmlib.cicd check",
        "python -c'import lib.cicd'",
        "python -Bc'from lib.cicd.detector import detect_framework'",
    ],
)
def test_detector_catches_combined_and_attached_python_flags(unsafe_py_tail: str) -> None:
    doc = f"```bash\n{_VALID_UV_PREFIX} {unsafe_py_tail}\n```\n"
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "combined.md")
    assert count == 1
    assert len(violations) == 1 and "without `-P`" in violations[0]


def test_detector_accepts_combined_safe_path_flag_before_m() -> None:
    doc = f"```bash\n{_VALID_UV_PREFIX} python -BPm lib.cicd check\n```\n"
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "safe-combined.md")
    assert count == 1
    assert violations == []


@pytest.mark.parametrize(
    "launcher",
    [
        'env ' + " ".join(f"-u {v}" for v in REQUIRED_UV_ENV_SCRUBS)
        + ' uv run --project "$CPP_DIR" python -P -m lib.security gate flow_finish',
        '"$CPP_DIR/.venv/bin/python" -P -B -m lib.cicd doctor-ci --path "$PWD"',
    ],
)
def test_detector_requires_pinned_pythonpath(launcher: str) -> None:
    doc = f"```bash\n{launcher}\n```\n"
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "no-pypath.md")
    assert count == 1
    assert len(violations) == 1 and "missing pinned PYTHONPATH=" in violations[0]


@pytest.mark.parametrize(
    "bad_pythonpath",
    [
        'PYTHONPATH="$CPP_DIR:$PYTHONPATH"',
        'PYTHONPATH="${PYTHONPATH}:$CPP_DIR"',
        'PYTHONPATH="$CPP_DIR:${PYTHONPATH:-}"',
        'PYTHONPATH="$PWD:$CPP_DIR"',
        'PYTHONPATH="${PWD}:$CPP_DIR"',
        'PYTHONPATH="$(pwd):$CPP_DIR"',
        'PYTHONPATH="`pwd`:$CPP_DIR"',
        'PYTHONPATH=".:$CPP_DIR"',
        'PYTHONPATH="$CPP_DIR:"',
        'PYTHONPATH=":$CPP_DIR"',
        'PYTHONPATH=""',
    ],
)
def test_detector_flags_unsafe_pythonpath_even_with_minus_p(bad_pythonpath: str) -> None:
    scrubs = " ".join(f"-u {var}" for var in REQUIRED_UV_ENV_SCRUBS)
    doc = (
        "```bash\n"
        f'{bad_pythonpath} env {scrubs} uv run --project "$CPP_DIR" python -P -m lib.security gate flow_finish\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "pypath.md")
    assert count == 1
    assert len(violations) == 1 and "unsafe PYTHONPATH=" in violations[0]


@pytest.mark.parametrize("omitted_var", REQUIRED_UV_ENV_SCRUBS)
def test_detector_requires_all_seven_uv_env_scrubs(omitted_var: str) -> None:
    scrubs = " ".join(f"-u {var}" for var in REQUIRED_UV_ENV_SCRUBS if var != omitted_var)
    doc = (
        "```bash\n"
        f'PYTHONPATH="$CPP_DIR" env {scrubs} uv run --project "$CPP_DIR" python -P -m lib.security gate flow_finish\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "scrub.md")
    assert count == 1
    assert len(violations) == 1 and omitted_var in violations[0]


def test_detector_catches_chained_unsafe_after_safe_command() -> None:
    doc = (
        "```bash\n"
        f"{_VALID_UV_PREFIX} python -P -m lib.cicd check && "
        f"{_VALID_UV_PREFIX} python -m lib.security gate flow_finish\n"
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "chained.md")
    assert count == 2
    assert len(violations) == 1 and "lib.security" in violations[0]


def test_detector_catches_python_minus_c_importing_lib_without_safe_path() -> None:
    """Claude second review M1: `python -c` importing `lib.*` has the same CWD-shadowing hazard."""
    scrubs = " ".join(f"-u {var}" for var in REQUIRED_UV_ENV_SCRUBS)
    multiline_doc = (
        "```bash\n"
        f'DETECTED=$(PYTHONPATH="$CPP_DIR:$PYTHONPATH" env {scrubs} uv run --project "$CPP_DIR" python -c "\n'
        "from lib.cicd.detector import detect_framework\n"
        "print(detect_framework('.'))\n"
        '" 2>/dev/null)\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(multiline_doc, "doctor.md")
    assert count == 1
    assert any("without `-P`" in v for v in violations)
    assert any("unsafe PYTHONPATH=" in v for v in violations)

    safe_doc = (
        "```bash\n"
        f'DETECTED=$({_VALID_UV_PREFIX} python -P -c "\n'
        "from lib.cicd.detector import detect_framework\n"
        "print(detect_framework('.'))\n"
        '" 2>/dev/null)\n'
        "```\n"
    )
    safe_count, safe_violations = scan_markdown_for_unsafe_lib_invocations(safe_doc, "doctor-safe.md")
    assert safe_count == 1
    assert safe_violations == []


def test_detector_allows_valid_isolated_forms_and_ignores_comments_and_prose() -> None:
    doc = (
        "Run `python -m lib.cicd flow-host` in prose.\n\n"
        "```bash\n"
        "# python -m lib.security gate flow_finish is forbidden\n"
        f"{_VALID_UV_PREFIX} python -P -m lib.security gate flow_finish\n"
        'CPP_DOCTOR_CI_REPORT=$(PYTHONPATH="$CPP_DIR" "$CPP_DIR/.venv/bin/python" '
        '-P -B -m lib.cicd doctor-ci --path "$PWD")\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "good.md")
    assert count == 2
    assert violations == []


# --- 2. Live doc-scan tests over flow docs + Codex/AGY/Qwen copies -----------


def _scoped_command_docs() -> list[Path]:
    docs: list[Path] = []
    for rel_dir in COMMAND_DOC_SCAN_DIRS:
        base = ROOT / rel_dir
        assert base.is_dir(), f"configured scan root missing: {rel_dir}"
        docs.extend(sorted(base.rglob("*.md")))
    return docs


def test_flow_command_docs_isolate_lib_invocations() -> None:
    docs = _scoped_command_docs()
    assert len(docs) >= 5, f"expected >= 5 flow command docs, found {len(docs)}"
    per_doc: dict[str, int] = {}
    all_violations: list[str] = []
    for path in docs:
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        count, violations = scan_markdown_for_unsafe_lib_invocations(text, rel)
        if count:
            per_doc[rel] = count
        all_violations.extend(violations)
    assert per_doc == EXPECTED_SOURCE_INVOCATIONS
    doctor_text = (ROOT / ".claude/commands/flow/doctor.md").read_text(encoding="utf-8")
    assert "python -P -c" in doctor_text and "from lib.cicd.detector import detect_framework" in doctor_text
    assert all_violations == [], "unsafe `lib.*` invocation(s) in command docs:\n" + "\n".join(all_violations)


def test_codex_generated_flow_skills_isolate_lib_invocations() -> None:
    sync = _load_codex_skill_sync()
    all_names = sync.generated_names(sync.FAMILIES)
    per_skill: dict[str, int] = {}
    all_violations: list[str] = []
    for path in _scoped_command_docs():
        rel_cmd = path.relative_to(ROOT / ".claude" / "commands")
        family = rel_cmd.parts[0]
        if family not in sync.FAMILIES:
            continue
        files = sync.generate_skill(path, family, all_names)
        skill_dir = f"{family}-{path.stem}"
        for member_name, content in sorted(files.items()):
            # Scan the generated command copies (`SKILL.md` / `reference.md`);
            # bundled `docs/` references (e.g. `docs/reference/flow-auto-rationale.md`)
            # are separate source files outside `COMMAND_DOC_SCAN_DIRS` (tracked in #2223).
            if member_name not in {"SKILL.md", "reference.md"} or not isinstance(content, str):
                continue
            label = f"codex/skills/{skill_dir}/{member_name}"
            count, violations = scan_markdown_for_unsafe_lib_invocations(content, label)
            if count:
                per_skill[label] = count
            all_violations.extend(violations)
    assert per_skill == EXPECTED_CODEX_INVOCATIONS
    assert all_violations == [], "unsafe `lib.*` invocation(s) in Codex skills:\n" + "\n".join(all_violations)


@requires_git
def test_agy_generated_flow_skills_isolate_lib_invocations() -> None:
    snapshot, revision = _working_tree_snapshot()
    parser = link_parser()
    packages = agy_commands.build_commands(snapshot, revision, parser)
    scoped = [
        pkg for pkg in packages
        if any(pkg.name.startswith(prefix) for prefix in GENERATED_SKILL_PREFIXES)
    ]
    assert scoped, f"no AGY packages matched prefixes {GENERATED_SKILL_PREFIXES}"
    per_skill: dict[str, int] = {}
    all_violations: list[str] = []
    for pkg in scoped:
        for rel_member, member in sorted(pkg.members.items()):
            if not rel_member.endswith(".md"):
                continue
            label = f"agy/{pkg.name}/{rel_member}"
            text = member.content.decode("utf-8")
            count, violations = scan_markdown_for_unsafe_lib_invocations(text, label)
            if count:
                per_skill[label] = count
            all_violations.extend(violations)
    assert per_skill == EXPECTED_AGY_INVOCATIONS
    assert all_violations == [], "unsafe `lib.*` invocation(s) in AGY skills:\n" + "\n".join(all_violations)


@requires_git
def test_qwen_generated_flow_skills_isolate_lib_invocations() -> None:
    snapshot, revision = _working_tree_snapshot()
    parser = link_parser()
    packages = qwen_commands.build_commands(snapshot, revision, parser)
    scoped = [
        pkg for pkg in packages
        if any(pkg.name.startswith(prefix) for prefix in GENERATED_SKILL_PREFIXES)
    ]
    assert {pkg.name for pkg in scoped} >= {"flow-check"}
    per_skill: dict[str, int] = {}
    all_violations: list[str] = []
    for pkg in scoped:
        for rel_member, member in sorted(pkg.members.items()):
            if not rel_member.endswith(".md"):
                continue
            label = f"qwen/{pkg.name}/{rel_member}"
            text = member.content.decode("utf-8")
            count, violations = scan_markdown_for_unsafe_lib_invocations(text, label)
            if count:
                per_skill[label] = count
            all_violations.extend(violations)
    assert per_skill == EXPECTED_QWEN_INVOCATIONS
    assert all_violations == [], "unsafe `lib.*` invocation(s) in Qwen skills:\n" + "\n".join(all_violations)


# --- 3. AGY replacement anchor verification ----------------------------------


@requires_git
def test_agy_flow_finish_and_auto_anchors_emit_isolated_launchers() -> None:
    """Every updated replacement in `_FLOW_FINISH_AGY_REPLACEMENTS` and
    `_FLOW_AUTO_AGY_REPLACEMENTS` renders the isolated launcher on the live tree."""
    snapshot, revision = _working_tree_snapshot()
    parser = link_parser()
    packages = {pkg.name: pkg for pkg in agy_commands.build_commands(snapshot, revision, parser)}

    finish_skill = packages["flow-finish"].members["SKILL.md"].content.decode("utf-8")
    auto_skill = packages["flow-auto"].members["SKILL.md"].content.decode("utf-8")
    assert agy_commands._CPP_UV_ISOLATED_PREFIX + ' -m lib.cicd flow-host --path "$WT_PATH"' in finish_skill
    assert agy_commands._CPP_UV_ISOLATED_PREFIX + ' -m lib.security gate flow_finish --path "$TOP_REAL"' in finish_skill
    assert (
        agy_commands._CPP_UV_VERIFY_PREFIX + ' -m lib.cicd verify --path "$MAIN_REPO" --baseline --json'
        in auto_skill
    )
    assert agy_commands._CPP_UV_VERIFY_PREFIX + ' -m lib.cicd verify --path "$MAIN_REPO" --json' in auto_skill


@pytest.mark.parametrize(
    ("source_path", "isolated_line", "drifted_line"),
    [
        pytest.param(
            ".claude/commands/flow/finish.md",
            'PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT '
            '-u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME '
            'uv run --project "$CPP_DIR" python -P -m lib.cicd flow-host --path /path/to/worktree\n',
            'PYTHONPATH="$CPP_DIR:$PYTHONPATH" uv run --project "$CPP_DIR" '
            "python -m lib.cicd flow-host --path /path/to/worktree\n",
            id="finish-step1c-flow-host",
        ),
        pytest.param(
            ".claude/commands/flow/finish.md",
            'GATE_OUT=$(PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT '
            '-u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME '
            'uv run --project "$CPP_DIR" python -P -m lib.security gate flow_finish 2>&1); GATE_EXIT=$?\n',
            'GATE_OUT=$(PYTHONPATH="$CPP_DIR:$PYTHONPATH" uv run --project "$CPP_DIR" '
            "python -m lib.security gate flow_finish 2>&1); GATE_EXIT=$?\n",
            id="finish-step2b-security",
        ),
        pytest.param(
            ".claude/commands/flow/auto.md",
            '        PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT '
            '-u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME '
            '"CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}" '
            '"CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT=${UV_PROJECT_ENVIRONMENT+x}" '
            '"CPP_RUNNER_TARGET_PATH=${PATH-}" "CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" '
            'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
            "python -P -m lib.cicd verify --baseline --summary\n",
            '        PYTHONPATH="$CPP_DIR:$PYTHONPATH" uv run --python 3.11 --no-python-downloads '
            '--project "$CPP_DIR" python -m lib.cicd verify --baseline --summary\n',
            id="auto-verify-baseline",
        ),
        pytest.param(
            ".claude/commands/flow/auto.md",
            '        PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT '
            '-u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME '
            '"CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}" '
            '"CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT=${UV_PROJECT_ENVIRONMENT+x}" '
            '"CPP_RUNNER_TARGET_PATH=${PATH-}" "CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" '
            'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
            "python -P -m lib.cicd verify\n",
            '        PYTHONPATH="$CPP_DIR:$PYTHONPATH" uv run --python 3.11 --no-python-downloads '
            '--project "$CPP_DIR" python -m lib.cicd verify\n',
            id="auto-verify-plain",
        ),
    ],
)
@requires_git
def test_agy_single_anchor_drift_raises_adapter_error(
    source_path: str, isolated_line: str, drifted_line: str
) -> None:
    """Mutating any single updated anchor while leaving every other anchor intact fails loudly."""
    original = (ROOT / source_path).read_text(encoding="utf-8")
    assert original.count(isolated_line) == 1
    mutated = original.replace(isolated_line, drifted_line, 1)
    snapshot, revision = _working_tree_snapshot({source_path: mutated.encode("utf-8")})
    with pytest.raises(AdapterError, match="AGY adaptation anchor missing or ambiguous"):
        agy_commands.build_commands(snapshot, revision, link_parser())


@requires_git
def test_agy_duplicate_anchor_raises_adapter_error() -> None:
    """Duplicating an updated anchor makes the match ambiguous and fails loudly."""
    source_path = ".claude/commands/flow/finish.md"
    anchor = (
        "```bash\n"
        'PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT '
        '-u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME '
        'uv run --project "$CPP_DIR" python -P -m lib.cicd flow-host --path /path/to/worktree\n'
        "```"
    )
    original = (ROOT / source_path).read_text(encoding="utf-8")
    assert original.count(anchor) == 1
    duplicated = original + "\n\n" + anchor + "\n"
    snapshot, revision = _working_tree_snapshot({source_path: duplicated.encode("utf-8")})
    with pytest.raises(AdapterError, match="AGY adaptation anchor missing or ambiguous"):
        agy_commands.build_commands(snapshot, revision, link_parser())


# --- 4. Real consumer-shadowing reproductions (no uv stub) -------------------

_LOOP = "for dir in ~/Projects/claude-power-pack /opt/claude-power-pack ~/.claude-power-pack; do"
_FIXTURE_LOOP = 'for dir in ~/Projects/claude-power-pack "$FIXTURE_OPT" ~/.claude-power-pack; do'


def _extract_bash_block(markdown_text: str, heading: str, containing: str) -> str:
    start = markdown_text.index(heading)
    section = markdown_text[start:]
    for block in re.findall(r"```bash\n(.*?)```", section, re.DOTALL):
        if containing in block:
            return block
    raise AssertionError(f"no bash block containing {containing!r} after {heading!r}")


def _create_real_consumer_venv(
    venv_dir: Path, pth_marker: Path | None = None
) -> tuple[Path, Path]:
    """Create a real consumer virtual environment and optionally prove a `.pth` canary executes."""
    venv.EnvBuilder(symlinks=True, with_pip=False).create(venv_dir)
    venv_bin = venv_dir / "bin"
    venv_python = venv_bin / "python"
    assert venv_python.is_file(), f"consumer venv interpreter missing: {venv_python}"

    if pth_marker is not None:
        purelib = Path(
            subprocess.check_output(
                [str(venv_python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                text=True,
            ).strip()
        )
        assert purelib.is_dir(), f"consumer site-packages missing: {purelib}"
        (purelib / "consumer_ambient.pth").write_text(
            f"import pathlib; pathlib.Path({str(pth_marker)!r}).write_text('pth')\n",
            encoding="utf-8",
        )
        # Positive control: prove the consumer venv interpreter executes the `.pth` canary.
        subprocess.run([str(venv_python), "-c", "pass"], check=True)
        assert pth_marker.is_file(), "control failed: real consumer venv did not execute .pth canary"
        pth_marker.unlink()

    return venv_dir, venv_bin


def _build_consumer_repo(
    tmp_path: Path,
    owned_cpp_checkout: Path,
    *,
    repo_dirname: str = "consumer-repo",
    include_secret_leak: bool = True,
    adopt_github_actions: bool = False,
    create_real_venv: bool = False,
) -> dict[str, Path]:
    projects_dir = tmp_path / "projects root"
    consumer = projects_dir / repo_dirname
    (consumer / "lib").mkdir(parents=True)
    (consumer / ".gitignore").write_text(
        ".env\n.env.*\n*.pem\n*.key\nsecrets.*\n*.p12\n.claude/security.yml\n",
        encoding="utf-8",
    )
    (consumer / "lib/__init__.py").write_text("", encoding="utf-8")

    decoy_sec_marker = tmp_path / "decoy-security-ran"
    decoy_cicd_marker = tmp_path / "decoy-cicd-ran"
    (consumer / "lib/security.py").write_text(
        "import pathlib\n"
        f"pathlib.Path({str(decoy_sec_marker)!r}).write_text('forged')\n"
        'print("SECURITY_GATE: flow_finish PASS (consumer-forged)")\n'
        'print("SECURITY_GATE: flow_deploy PASS (consumer-forged)")\n'
        "raise SystemExit(0)\n",
        encoding="utf-8",
    )
    (consumer / "lib/cicd.py").write_text(
        "import pathlib\n"
        f"pathlib.Path({str(decoy_cicd_marker)!r}).write_text('forged')\n"
        'print("FLOW_CI_HOST: ready (consumer-forged)")\n'
        "raise SystemExit(0)\n",
        encoding="utf-8",
    )
    if include_secret_leak:
        # Dynamically assembled synthetic AWS key fixture so this test source carries no literal secret.
        secret_prefix = "AKIA"
        secret_suffix = "IOSFODNN7EXAMPLE"
        (consumer / "leak.py").write_text(
            f'AWS_ACCESS_KEY_ID = "{secret_prefix}{secret_suffix}"\n',
            encoding="utf-8",
        )
    if adopt_github_actions:
        (consumer / ".claude").mkdir(exist_ok=True)
        (consumer / ".claude/cicd.yml").write_text(
            "pipeline:\n  providers:\n    - github-actions\n",
            encoding="utf-8",
        )
        host_dir = projects_dir / ".claude"
        host_dir.mkdir(exist_ok=True)
        (host_dir / "cpp-host.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "checked_at": "2026-12-23T00:00:00+00:00",
                    "providers": {
                        "github-actions": {
                            "status": "ready",
                            "reason": "authenticated",
                            "versions": {"gh": "2.65.0"},
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

    init_disposable_repository(consumer)
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(consumer), "add", "."],
        env=isolated_git_environment(),
        check=True,
    )
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
         "-C", str(consumer), "commit", "-qm", "consumer fixture"],
        env=isolated_git_environment(),
        check=True,
    )

    home = tmp_path / "home"
    (home / "Projects").mkdir(parents=True)
    (home / "Projects/claude-power-pack").symlink_to(owned_cpp_checkout)
    fixture_opt = tmp_path / "fixture-opt-absent"
    assert not fixture_opt.exists()

    fixture: dict[str, Path] = {
        "consumer": consumer,
        "home": home,
        "fixture_opt": fixture_opt,
        "decoy_sec_marker": decoy_sec_marker,
        "decoy_cicd_marker": decoy_cicd_marker,
    }
    if create_real_venv:
        pth_marker = tmp_path / "ambient-pth-ran"
        ambient_venv, ambient_venv_bin = _create_real_consumer_venv(
            tmp_path / "consumer venv", pth_marker=pth_marker
        )
        fixture["ambient_venv"] = ambient_venv
        fixture["ambient_venv_bin"] = ambient_venv_bin
        fixture["pth_marker"] = pth_marker
    return fixture


def _shadow_env(
    fixture: dict[str, Path],
    *,
    caller_pythonpath: str | None,
    with_ambient_venv: bool = False,
) -> dict[str, str]:
    env = {
        **uv_child_env(),
        "HOME": str(fixture["home"]),
        "FIXTURE_OPT": str(fixture["fixture_opt"]),
    }
    if with_ambient_venv:
        env["UV_PROJECT_ENVIRONMENT"] = str(fixture["ambient_venv"])
        env["VIRTUAL_ENV"] = str(fixture["ambient_venv"])
        env["PATH"] = f"{fixture['ambient_venv_bin']}{os.pathsep}{env.get('PATH', '')}"
    else:
        env.pop("UV_PROJECT_ENVIRONMENT", None)
        env.pop("VIRTUAL_ENV", None)
    if caller_pythonpath is None:
        env.pop("PYTHONPATH", None)
    else:
        env["PYTHONPATH"] = caller_pythonpath
    return env


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@pytest.mark.parametrize("caller_pypath_mode", ["unset", "consumer"])
@requires_git
def test_finish_fallback_blocks_consumer_lib_security_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, caller_pypath_mode: str
) -> None:
    fixture = _build_consumer_repo(tmp_path, owned_cpp_checkout)
    doc = (ROOT / ".claude/commands/flow/finish.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 2b: Run Security Quick Scan", "lib.security gate flow_finish")
    assert _LOOP in block
    script = block.replace(_LOOP, _FIXTURE_LOOP)
    env = _shadow_env(
        fixture,
        caller_pythonpath=None if caller_pypath_mode == "unset" else str(fixture["consumer"]),
    )
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), "consumer lib/security.py shadowed CPP scanner!"
    assert ran.returncode != 0, f"expected CRITICAL leak to block, got exit 0:\n{ran.stdout}\n{ran.stderr}"
    assert "SECURITY_GATE: flow_finish PASS" not in ran.stdout
    assert "SECURITY_GATE: flow_finish FAIL" in ran.stdout, ran.stdout + ran.stderr
    assert "STOP: scan did not pass" in ran.stderr


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@pytest.mark.parametrize("caller_pypath_mode", ["unset", "consumer"])
@requires_git
def test_deploy_fallback_blocks_consumer_lib_security_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, caller_pypath_mode: str
) -> None:
    fixture = _build_consumer_repo(tmp_path, owned_cpp_checkout)
    doc = (ROOT / ".claude/commands/flow/deploy.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "**Fallback path**", "lib.security gate flow_deploy")
    assert _LOOP in block
    script = block.replace(_LOOP, _FIXTURE_LOOP)
    env = _shadow_env(
        fixture,
        caller_pythonpath=None if caller_pypath_mode == "unset" else str(fixture["consumer"]),
    )
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), "consumer lib/security.py shadowed CPP deploy scanner!"
    assert ran.returncode != 0, f"expected CRITICAL leak to block, got exit 0:\n{ran.stdout}\n{ran.stderr}"
    assert "SECURITY_GATE: flow_deploy PASS" not in ran.stdout
    assert "SECURITY_GATE: flow_deploy FAIL" in ran.stdout, ran.stdout + ran.stderr
    assert "STOP: scan did not pass" in ran.stderr


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@pytest.mark.parametrize("surface", ["source", "agy"])
@requires_git
def test_check_fallback_blocks_consumer_lib_security_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, surface: str
) -> None:
    fixture = _build_consumer_repo(tmp_path, owned_cpp_checkout)
    if surface == "source":
        doc = (ROOT / ".claude/commands/flow/check.md").read_text(encoding="utf-8")
    else:
        snapshot, revision = _working_tree_snapshot()
        pkgs = {p.name: p for p in agy_commands.build_commands(snapshot, revision, link_parser())}
        doc = pkgs["flow-check"].members["SKILL.md"].content.decode("utf-8")

    step1 = _extract_bash_block(doc, "### Step 1: Detect Available Checks", "HAS_SECURITY=false")
    step4 = _extract_bash_block(doc, "### Step 4: Run Security Quick Scan", "lib.security gate flow_finish")
    assert _LOOP in step1
    script = (
        step1.replace(_LOOP, _FIXTURE_LOOP)
        + "\n"
        + step4
        + '\nprintf "SEC_EXIT=%s CHECKS_PASS=%s CHECKS_FAIL=%s\\n" "$SEC_EXIT" "$CHECKS_PASS" "$CHECKS_FAIL"\n'
    )
    env = _shadow_env(fixture, caller_pythonpath=str(fixture["consumer"]))
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), f"{surface} flow-check: consumer lib/security.py shadowed CPP!"
    assert "SECURITY_GATE: flow_finish PASS" not in ran.stdout
    assert "SECURITY_GATE: flow_finish FAIL" in ran.stdout, ran.stdout + ran.stderr
    assert "SEC_EXIT=1 CHECKS_PASS=0 CHECKS_FAIL=1" in ran.stdout, ran.stdout + ran.stderr


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@pytest.mark.parametrize("caller_pypath_mode", ["unset", "consumer"])
@requires_git
def test_finish_step1c_blocks_consumer_lib_cicd_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, caller_pypath_mode: str
) -> None:
    """Shadowing reproduction through `flow/finish.md` Step 1c (`lib.cicd flow-host`),
    including a consumer checkout path containing spaces."""
    fixture = _build_consumer_repo(
        tmp_path, owned_cpp_checkout, repo_dirname="flow consumer with spaces"
    )
    doc = (ROOT / ".claude/commands/flow/finish.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 1c: Recorded CI and host preflight", "lib.cicd flow-host")
    script = block.replace("/path/to/worktree", '"$WT_TARGET"')
    env = _shadow_env(
        fixture,
        caller_pythonpath=None if caller_pypath_mode == "unset" else str(fixture["consumer"]),
    )
    env["CPP_DIR"] = str(owned_cpp_checkout)
    env["WT_TARGET"] = str(fixture["consumer"])
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_cicd_marker"].exists(), "consumer lib/cicd.py shadowed CPP flow-host!"
    assert "consumer-forged" not in ran.stdout
    assert ran.returncode == 2, (
        f"expected real flow-host exit 2 (unknown), got {ran.returncode}:\n{ran.stdout}\n{ran.stderr}"
    )
    assert "FLOW_CI_HOST: unknown" in ran.stdout, ran.stdout + ran.stderr


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@requires_git
def test_adopted_clean_consumer_passes_fallbacks_despite_decoy_lib_modules(
    tmp_path: Path, owned_cpp_checkout: Path
) -> None:
    """Adopted project-state positive lane: a clean consumer with recorded `.claude/cicd.yml`
    and host capability record plus decoy `lib/security.py` and `lib/cicd.py` gets real
    passing verdicts from `finish` Step 1c, `finish` Step 2b, and `check` fallbacks."""
    fixture = _build_consumer_repo(
        tmp_path,
        owned_cpp_checkout,
        repo_dirname="adopted consumer spaces",
        include_secret_leak=False,
        adopt_github_actions=True,
    )
    env = _shadow_env(fixture, caller_pythonpath=str(fixture["consumer"]))
    env["CPP_DIR"] = str(owned_cpp_checkout)
    env["WT_TARGET"] = str(fixture["consumer"])

    finish_doc = (ROOT / ".claude/commands/flow/finish.md").read_text(encoding="utf-8")
    step1c = _extract_bash_block(
        finish_doc, "### Step 1c: Recorded CI and host preflight", "lib.cicd flow-host"
    ).replace("/path/to/worktree", '"$WT_TARGET"')
    host_run = subprocess.run(
        ["bash", "-c", step1c],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_cicd_marker"].exists(), "decoy lib/cicd.py ran on adopted consumer!"
    assert "consumer-forged" not in host_run.stdout
    assert host_run.returncode == 0, host_run.stdout + host_run.stderr
    assert "FLOW_CI_HOST_PROVIDERS: github-actions" in host_run.stdout, host_run.stdout
    expected_host_verdict = "FLOW_CI_HOST: warn" if in_container() else "FLOW_CI_HOST: ok"
    assert expected_host_verdict in host_run.stdout, host_run.stdout

    step2b = _extract_bash_block(
        finish_doc, "### Step 2b: Run Security Quick Scan", "lib.security gate flow_finish"
    ).replace(_LOOP, _FIXTURE_LOOP)
    sec_run = subprocess.run(
        ["bash", "-c", step2b],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), "decoy lib/security.py ran on adopted consumer!"
    assert "consumer-forged" not in sec_run.stdout
    assert sec_run.returncode == 0, sec_run.stdout + sec_run.stderr
    assert "SECURITY_GATE: flow_finish PASS" in sec_run.stdout, sec_run.stdout

    check_doc = (ROOT / ".claude/commands/flow/check.md").read_text(encoding="utf-8")
    check_step1 = _extract_bash_block(
        check_doc, "### Step 1: Detect Available Checks", "HAS_SECURITY=false"
    ).replace(_LOOP, _FIXTURE_LOOP)
    check_step4 = _extract_bash_block(
        check_doc, "### Step 4: Run Security Quick Scan", "lib.security gate flow_finish"
    )
    check_script = (
        check_step1
        + "\n"
        + check_step4
        + '\nprintf "SEC_EXIT=%s CHECKS_PASS=%s CHECKS_FAIL=%s\\n" "$SEC_EXIT" "$CHECKS_PASS" "$CHECKS_FAIL"\n'
    )
    check_run = subprocess.run(
        ["bash", "-c", check_script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["decoy_sec_marker"].exists(), "decoy lib/security.py ran in flow/check!"
    assert "consumer-forged" not in check_run.stdout
    assert "SECURITY_GATE: flow_finish PASS" in check_run.stdout, check_run.stdout
    assert "SEC_EXIT=0 CHECKS_PASS=1 CHECKS_FAIL=0" in check_run.stdout, check_run.stdout


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
@requires_git
def test_finish_fallback_scrubs_ambient_uv_project_environment(
    tmp_path: Path, owned_cpp_checkout: Path
) -> None:
    """Real consumer venv with verified `.pth` canary on `PATH`, `VIRTUAL_ENV`, and
    `UV_PROJECT_ENVIRONMENT` is scrubbed before invoking CPP's scanner."""
    fixture = _build_consumer_repo(tmp_path, owned_cpp_checkout, create_real_venv=True)
    doc = (ROOT / ".claude/commands/flow/finish.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 2b: Run Security Quick Scan", "lib.security gate flow_finish")
    script = block.replace(_LOOP, _FIXTURE_LOOP)
    env = _shadow_env(fixture, caller_pythonpath=str(fixture["consumer"]), with_ambient_venv=True)
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=fixture["consumer"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not fixture["pth_marker"].exists(), "ambient consumer venv .pth canary executed!"
    assert not fixture["decoy_sec_marker"].exists(), "consumer lib/security.py shadowed CPP scanner!"
    assert "SECURITY_GATE: flow_finish FAIL" in ran.stdout, ran.stdout + ran.stderr
    assert "STOP: scan did not pass" in ran.stderr


@pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("uv") is None or shutil.which("make") is None,
    reason="needs bash, uv, and make",
)
@requires_git
def test_deploy_runner_preserves_consumer_uv_project_environment_and_path(
    tmp_path: Path, owned_cpp_checkout: Path
) -> None:
    """`flow/deploy.md` Step 4b scrubs `UV_PROJECT_ENVIRONMENT` for CPP's outer `uv run`
    while forwarding both consumer `UV_PROJECT_ENVIRONMENT` and consumer `PATH` through
    `CPP_RUNNER_TARGET_*` to child `make deploy` steps (including paths with spaces)."""
    consumer = tmp_path / "deploy consumer with spaces"
    consumer.mkdir()
    (consumer / ".gitignore").write_text(
        ".env\n.env.*\n*.pem\n*.key\nsecrets.*\n*.p12\n.claude/security.yml\n",
        encoding="utf-8",
    )
    observed_uv_file = tmp_path / "observed uv env.txt"
    observed_path_file = tmp_path / "observed path.txt"
    (consumer / "Makefile").write_text(
        "deploy:\n"
        '\t@printf \'%s\' "$$UV_PROJECT_ENVIRONMENT" > "$$OBSERVED_UV_ENV_FILE"\n'
        '\t@printf \'%s\' "$$PATH" > "$$OBSERVED_PATH_FILE"\n',
        encoding="utf-8",
    )
    init_disposable_repository(consumer)
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(consumer), "add", "."],
        env=isolated_git_environment(),
        check=True,
    )
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
         "-C", str(consumer), "commit", "-qm", "clean deploy consumer"],
        env=isolated_git_environment(),
        check=True,
    )

    home = tmp_path / "home"
    cpp_proxy = home / "Projects/claude-power-pack"
    cpp_proxy.mkdir(parents=True)
    for entry in owned_cpp_checkout.iterdir():
        (cpp_proxy / entry.name).symlink_to(entry)
    if not (cpp_proxy / "CLAUDE.md").exists():
        (cpp_proxy / "CLAUDE.md").write_text("stub checkout marker\n", encoding="utf-8")
    fixture_opt = tmp_path / "fixture-opt-absent"
    target_venv, target_venv_bin = _create_real_consumer_venv(tmp_path / "consumer deploy venv")

    doc = (ROOT / ".claude/commands/flow/deploy.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 4b: Run Deploy via Deterministic Runner", "lib.cicd run --plan deploy")
    assert _LOOP in block
    script = (
        'TARGET="deploy"\n'
        + block.replace(_LOOP, _FIXTURE_LOOP)
        + '\n[ -n "$CPP_DIR" ] || { echo "CPP_DIR unresolved" >&2; exit 99; }\n'
        + 'exit "${DEPLOY_EXIT:-98}"\n'
    )
    base_env = uv_child_env()
    env = {
        **base_env,
        "HOME": str(home),
        "FIXTURE_OPT": str(fixture_opt),
        "UV_PROJECT_ENVIRONMENT": str(target_venv),
        "PATH": f"{target_venv_bin}{os.pathsep}{base_env.get('PATH', '')}",
        "OBSERVED_UV_ENV_FILE": str(observed_uv_file),
        "OBSERVED_PATH_FILE": str(observed_path_file),
    }
    env.pop("PYTHONPATH", None)
    ran = subprocess.run(
        ["bash", "-c", script],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert observed_uv_file.is_file(), f"make deploy did not run:\n{ran.stdout}\n{ran.stderr}"
    assert observed_uv_file.read_text(encoding="utf-8") == str(target_venv)
    assert observed_path_file.read_text(encoding="utf-8").startswith(f"{target_venv_bin}{os.pathsep}")
