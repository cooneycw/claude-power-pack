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
   - Catches every executable `-m lib.<x>` invocation missing `-P`/`-I` before `-m`,
     including across backslash line continuations and inside `$( ... )` / backticks.
   - Flags `PYTHONPATH` values that append `:$PYTHONPATH`, carry empty colon
     components (which re-add CWD even under `-P`), or prepend `$PWD` / `.`.
2. AGY exact-anchor proof: every replacement anchor in
   `lib/antigravity_commands.py` (`_FLOW_FINISH_AGY_REPLACEMENTS` and
   `_FLOW_AUTO_AGY_REPLACEMENTS`) matches once against the real source doc and
   an anchor miss raises `AdapterError` loudly rather than silently skipping.
3. Real consumer-shadowing reproductions (no `uv` stub) executing the verbatim
   fallback bash blocks from `flow/finish.md` (Step 2b `lib.security` and Step 1c
   `lib.cicd flow-host`), `flow/deploy.md` (Step 4b Fallback `lib.security`), and
   `flow/check.md` (Step 1 + Step 4 `lib.security`, plus generated AGY
   `flow-check/SKILL.md`) against a consumer checkout containing PASS-forging
   `lib/security.py`, `FLOW_CI_HOST: ready`-forging `lib/cicd.py`, an ambient
   venv `.pth` canary, and a real CRITICAL secret finding.
"""

from __future__ import annotations

import importlib.util
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lib import antigravity_commands as agy_commands
from lib import qwen_commands
from lib.antigravity_skills import Snapshot, link_parser
from lib.disposable_git import init_disposable_repository, isolated_git_environment
from lib.host_update.models import AdapterError, ExpectedMember, ExpectedPackage, Revision
from tests.conftest import uv_child_env

ROOT = Path(__file__).resolve().parents[1]

#: Scope constants for the doc-scan pin (#2208 covers `.claude/commands/flow`;
#: #2223 widens these constants to all of `.claude/commands` and `.claude/skills`).
COMMAND_DOC_SCAN_DIRS: tuple[Path, ...] = (Path(".claude/commands/flow"),)
GENERATED_SKILL_PREFIXES: tuple[str, ...] = ("flow-",)

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_SHELL_LANGS = frozenset({"", "bash", "sh", "shell"})
_LIB_IMPORT_RE = re.compile(r"\b(?:from\s+lib(?:\.|\s+import\b)|import\s+lib(?:\.|\b))")
_PYTHON_BIN_RE = re.compile(
    r"^(?:python(?:\d+(?:\.\d+)*)?|\$\{?[A-Z_]*PYTHON[A-Z_]*\}?)$"
)
_SHORT_SAFE_PATH_RE = re.compile(r"^-[a-zA-Z]+$")
_UNSAFE_PYTHONPATH_RE = re.compile(
    r"(?:^|:)(?:\$\{?PYTHONPATH\b|\$\{?PWD\}?|\$\(pwd\)|\.)(?=:|$)"
    r"|^:|:$|::"
)


class _WorkingTreeSnapshot:
    """Snapshot view reading live working-tree bytes for tracked source files."""

    def __init__(self, base: Snapshot, root: Path) -> None:
        self.revision = base.revision
        self.files = dict(base.files)
        self._base = base
        self._root = root

    def read(self, path: str) -> ExpectedMember:
        live = self._root / path
        if path in self.files and live.is_file():
            mode = self.files[path][0] & 0o777
            return ExpectedMember(live.read_bytes(), mode)
        return self._base.read(path)


def _head_revision() -> Revision:
    sha = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        env=isolated_git_environment(),
        text=True,
    ).strip()
    return Revision(sha, ROOT)


def _working_tree_snapshot() -> tuple[_WorkingTreeSnapshot, str]:
    rev = _head_revision()
    return _WorkingTreeSnapshot(Snapshot(rev), ROOT), rev.commit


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
            # Count consecutive trailing backslashes; only odd counts continue the line.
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
            # Extract matching $( ... ) content even inside double quotes.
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


def _enables_safe_path(option: str) -> bool:
    if option in ("-P", "-I"):
        return True
    if _SHORT_SAFE_PATH_RE.match(option):
        return "P" in option[1:] or "I" in option[1:]
    return False


def _strip_outer_command_sub(segment: str) -> str:
    """Replace inner `$(...)` and backtick spans with placeholders for outer-segment parsing."""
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


def scan_markdown_for_unsafe_lib_invocations(text: str, source_label: str) -> tuple[int, list[str]]:
    """Scan fenced shell blocks in markdown for `-m lib.<x>` invocations without `-P` or with unsafe PYTHONPATH."""
    invocations = 0
    violations: list[str] = []

    for lineno, statement in _fenced_shell_statements(text):
        for raw_segment in _split_shell_segments(statement):
            # Inspect the outer command with nested $(...) collapsed so each $(...) is
            # evaluated once as its own recursively extracted segment.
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

            # Find every `-m lib.<x>`, `-mlib.<x>`, or `-c <code importing lib.>` launch in this segment.
            launch_positions: list[tuple[int, str]] = []
            idx = 0
            while idx < len(tokens):
                tok = tokens[idx]
                if tok == "-m" and idx + 1 < len(tokens) and tokens[idx + 1].startswith("lib."):
                    launch_positions.append((idx, f"-m {tokens[idx + 1]}"))
                    idx += 2
                    continue
                if tok.startswith("-mlib."):
                    launch_positions.append((idx, f"-m {tok[2:]}"))
                    idx += 1
                    continue
                if tok == "-c" and idx + 1 < len(tokens) and _LIB_IMPORT_RE.search(tokens[idx + 1]):
                    launch_positions.append((idx, "-c <lib import>"))
                    idx += 2
                    continue
                idx += 1

            for flag_idx, launch_desc in launch_positions:
                invocations += 1
                # Locate the closest Python interpreter token before `-m` / `-c`.
                py_idx: int | None = None
                for probe in range(flag_idx - 1, -1, -1):
                    if _is_python_token(tokens[probe]):
                        py_idx = probe
                        break

                if py_idx is None:
                    violations.append(
                        f"{source_label}:{lineno}: `{launch_desc}` has no recognizable Python launcher"
                    )
                else:
                    py_flags = tokens[py_idx + 1 : flag_idx]
                    if not any(_enables_safe_path(flag) for flag in py_flags):
                        violations.append(
                            f"{source_label}:{lineno}: `{launch_desc}` runs without `-P` before "
                            f"`{tokens[flag_idx]}`: {raw_segment}"
                        )

                # Check every PYTHONPATH=... assignment preceding this launch.
                for tok in tokens[:flag_idx]:
                    if tok.startswith("PYTHONPATH="):
                        val = tok[len("PYTHONPATH=") :]
                        if _UNSAFE_PYTHONPATH_RE.search(val):
                            violations.append(
                                f"{source_label}:{lineno}: unsafe {tok} on `{launch_desc}` "
                                f"(appends :$PYTHONPATH, empty colon component, or $PWD): {raw_segment}"
                            )

    return invocations, violations


# --- 1. Synthetic controls for the doc-scan detector itself ------------------


def test_detector_catches_missing_safe_path_single_line() -> None:
    doc = (
        "```bash\n"
        'PYTHONPATH="$CPP_DIR" uv run --project "$CPP_DIR" python -m lib.security gate flow_finish\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "single.md")
    assert count == 1
    assert len(violations) == 1 and "without `-P`" in violations[0]


def test_detector_catches_missing_safe_path_across_line_continuations() -> None:
    doc = (
        "```bash\n"
        'PYTHONPATH="$CPP_DIR" \\\n'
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
        'GATE_OUT=$(PYTHONPATH="$CPP_DIR" uv run --project "$CPP_DIR" python -m lib.security gate flow_finish 2>&1)\n'
        'QUOTED="$(PYTHONPATH="$CPP_DIR" uv run --project "$CPP_DIR" python -m lib.cicd check)"\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "sub.md")
    assert count == 2
    assert len(violations) == 2 and all("without `-P`" in v for v in violations)


def test_detector_rejects_safe_path_flag_placed_after_minus_m() -> None:
    doc = (
        "```bash\n"
        'PYTHONPATH="$CPP_DIR" uv run --project "$CPP_DIR" python -m lib.security -P gate flow_finish\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "after-m.md")
    assert count == 1
    assert len(violations) == 1 and "without `-P`" in violations[0]


@pytest.mark.parametrize(
    "bad_pythonpath",
    [
        'PYTHONPATH="$CPP_DIR:$PYTHONPATH"',
        'PYTHONPATH="$CPP_DIR:${PYTHONPATH:-}"',
        'PYTHONPATH="$PWD:$CPP_DIR"',
        'PYTHONPATH="${PWD}:$CPP_DIR"',
        'PYTHONPATH="$CPP_DIR:"',
        'PYTHONPATH=":$CPP_DIR"',
    ],
)
def test_detector_flags_unsafe_pythonpath_even_with_minus_p(bad_pythonpath: str) -> None:
    doc = (
        "```bash\n"
        f'{bad_pythonpath} uv run --project "$CPP_DIR" python -P -m lib.security gate flow_finish\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "pypath.md")
    assert count == 1
    assert len(violations) == 1 and "unsafe PYTHONPATH=" in violations[0]


def test_detector_catches_chained_unsafe_after_safe_command() -> None:
    doc = (
        "```bash\n"
        'PYTHONPATH="$CPP_DIR" uv run --project "$CPP_DIR" python -P -m lib.cicd check && '
        'PYTHONPATH="$CPP_DIR" uv run --project "$CPP_DIR" python -m lib.security gate flow_finish\n'
        "```\n"
    )
    count, violations = scan_markdown_for_unsafe_lib_invocations(doc, "chained.md")
    assert count == 2
    assert len(violations) == 1 and "lib.security" in violations[0]


def test_detector_catches_python_minus_c_importing_lib_without_safe_path() -> None:
    """Claude second review M1: `python -c` importing `lib.*` has the same CWD-shadowing hazard."""
    multiline_doc = (
        "```bash\n"
        'DETECTED=$(PYTHONPATH="$CPP_DIR:$PYTHONPATH" uv run --project "$CPP_DIR" python -c "\n'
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
        'DETECTED=$(PYTHONPATH="$CPP_DIR" uv run --project "$CPP_DIR" python -P -c "\n'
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
        'PYTHONPATH="$CPP_DIR" env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT '
        '-u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME '
        'uv run --project "$CPP_DIR" python -P -m lib.security gate flow_finish\n'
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
    total_invocations = 0
    all_violations: list[str] = []
    for path in docs:
        rel = path.relative_to(ROOT).as_posix()
        count, violations = scan_markdown_for_unsafe_lib_invocations(path.read_text(encoding="utf-8"), rel)
        total_invocations += count
        all_violations.extend(violations)
    assert total_invocations >= 15, f"expected >= 15 `-m lib.` invocations in scope, saw {total_invocations}"
    assert all_violations == [], "unsafe `-m lib.` invocation(s) in command docs:\n" + "\n".join(all_violations)


def test_codex_generated_flow_skills_isolate_lib_invocations() -> None:
    sync = _load_codex_skill_sync()
    all_names = sync.generated_names(sync.FAMILIES)
    total_invocations = 0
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
            count, violations = scan_markdown_for_unsafe_lib_invocations(
                content, f"codex/skills/{skill_dir}/{member_name}"
            )
            total_invocations += count
            all_violations.extend(violations)
    assert total_invocations >= 15, f"expected >= 15 Codex-generated `-m lib.` invocations, saw {total_invocations}"
    assert all_violations == [], "unsafe `-m lib.` invocation(s) in Codex skills:\n" + "\n".join(all_violations)


def test_agy_generated_flow_skills_isolate_lib_invocations() -> None:
    snapshot, revision = _working_tree_snapshot()
    parser = link_parser()
    packages = agy_commands.build_commands(snapshot, revision, parser)
    scoped = [
        pkg for pkg in packages
        if any(pkg.name.startswith(prefix) for prefix in GENERATED_SKILL_PREFIXES)
    ]
    assert scoped, f"no AGY packages matched prefixes {GENERATED_SKILL_PREFIXES}"
    total_invocations = 0
    all_violations: list[str] = []
    for pkg in scoped:
        for rel_member, member in sorted(pkg.members.items()):
            if not rel_member.endswith(".md"):
                continue
            text = member.content.decode("utf-8")
            count, violations = scan_markdown_for_unsafe_lib_invocations(text, f"agy/{pkg.name}/{rel_member}")
            total_invocations += count
            all_violations.extend(violations)
    assert total_invocations >= 5, f"expected >= 5 AGY-generated `-m lib.` invocations, saw {total_invocations}"
    assert all_violations == [], "unsafe `-m lib.` invocation(s) in AGY skills:\n" + "\n".join(all_violations)


def test_qwen_generated_flow_skills_isolate_lib_invocations() -> None:
    snapshot, revision = _working_tree_snapshot()
    parser = link_parser()
    packages = qwen_commands.build_commands(snapshot, revision, parser)
    scoped = [
        pkg for pkg in packages
        if any(pkg.name.startswith(prefix) for prefix in GENERATED_SKILL_PREFIXES)
    ]
    assert scoped, f"no Qwen packages matched prefixes {GENERATED_SKILL_PREFIXES}"
    total_invocations = 0
    all_violations: list[str] = []
    for pkg in scoped:
        for rel_member, member in sorted(pkg.members.items()):
            if not rel_member.endswith(".md"):
                continue
            text = member.content.decode("utf-8")
            count, violations = scan_markdown_for_unsafe_lib_invocations(text, f"qwen/{pkg.name}/{rel_member}")
            total_invocations += count
            all_violations.extend(violations)
    assert total_invocations >= 1, f"expected >= 1 Qwen-generated `-m lib.` invocation, saw {total_invocations}"
    assert all_violations == [], "unsafe `-m lib.` invocation(s) in Qwen skills:\n" + "\n".join(all_violations)


# --- 3. AGY replacement anchor verification ----------------------------------


def test_agy_flow_finish_and_auto_anchors_match_once_and_fail_loudly_on_drift() -> None:
    """Every replacement anchor in `_FLOW_FINISH_AGY_REPLACEMENTS` and `_FLOW_AUTO_AGY_REPLACEMENTS`
    matches the live source doc and a missing anchor raises `AdapterError` loudly."""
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

    # Prove `_adapt_agy_package` fails loudly (AdapterError) when an anchor misses rather than skipping.
    synthetic_missing = ExpectedPackage(
        "flow-finish",
        "claude-power-pack/.claude/commands/flow/finish.md",
        {
            "SKILL.md": ExpectedMember(
                (
                    agy_commands._PREAMBLE_ANCHOR
                    + "# Flow: Finish\n\nNo matching anchors here.\n"
                ).encode("utf-8"),
                0o644,
            )
        },
    )
    with pytest.raises(AdapterError, match="AGY adaptation anchor missing or ambiguous"):
        agy_commands._adapt_agy_package(synthetic_missing)

    synthetic_auto_missing = ExpectedPackage(
        "flow-auto",
        "claude-power-pack/.claude/commands/flow/auto.md",
        {
            "SKILL.md": ExpectedMember(
                (
                    agy_commands._PREAMBLE_ANCHOR
                    + "# Flow: Auto\n\nNo matching anchors here.\n"
                ).encode("utf-8"),
                0o644,
            )
        },
    )
    with pytest.raises(AdapterError, match="AGY adaptation anchor missing or ambiguous"):
        agy_commands._adapt_agy_package(synthetic_auto_missing)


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


def _build_shadowing_consumer(tmp_path: Path, owned_cpp_checkout: Path) -> dict[str, Path]:
    consumer = tmp_path / "consumer-repo"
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
    # Dynamically assembled synthetic AWS key fixture so this test source carries no literal secret.
    secret_prefix = "AKIA"
    secret_suffix = "IOSFODNN7EXAMPLE"
    (consumer / "leak.py").write_text(
        f'AWS_ACCESS_KEY_ID = "{secret_prefix}{secret_suffix}"\n',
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
         "-C", str(consumer), "commit", "-qm", "consumer with decoy lib and secret leak"],
        env=isolated_git_environment(),
        check=True,
    )

    home = tmp_path / "home"
    (home / "Projects").mkdir(parents=True)
    (home / "Projects/claude-power-pack").symlink_to(owned_cpp_checkout)
    fixture_opt = tmp_path / "fixture-opt-absent"
    assert not fixture_opt.exists()

    ambient_venv = tmp_path / "ambient-venv"
    ambient_site = ambient_venv / "lib/python3.11/site-packages"
    ambient_site.mkdir(parents=True)
    pth_marker = tmp_path / "ambient-pth-ran"
    (ambient_site / "consumer_ambient.pth").write_text(
        f"import pathlib; pathlib.Path({str(pth_marker)!r}).write_text('pth')\n",
        encoding="utf-8",
    )

    return {
        "consumer": consumer,
        "home": home,
        "fixture_opt": fixture_opt,
        "ambient_venv": ambient_venv,
        "decoy_sec_marker": decoy_sec_marker,
        "decoy_cicd_marker": decoy_cicd_marker,
        "pth_marker": pth_marker,
    }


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
def test_finish_fallback_blocks_consumer_lib_security_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, caller_pypath_mode: str
) -> None:
    fixture = _build_shadowing_consumer(tmp_path, owned_cpp_checkout)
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
def test_deploy_fallback_blocks_consumer_lib_security_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, caller_pypath_mode: str
) -> None:
    fixture = _build_shadowing_consumer(tmp_path, owned_cpp_checkout)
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
def test_check_fallback_blocks_consumer_lib_security_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, surface: str
) -> None:
    fixture = _build_shadowing_consumer(tmp_path, owned_cpp_checkout)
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
def test_finish_step1c_blocks_consumer_lib_cicd_shadowing(
    tmp_path: Path, owned_cpp_checkout: Path, caller_pypath_mode: str
) -> None:
    """Shadowing reproduction through a `lib.cicd` fallback path (`flow/finish.md` Step 1c)."""
    fixture = _build_shadowing_consumer(tmp_path, owned_cpp_checkout)
    doc = (ROOT / ".claude/commands/flow/finish.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 1c: Recorded CI and host preflight", "lib.cicd flow-host")
    script = (
        f'CPP_DIR="{owned_cpp_checkout}"\n'
        + block.replace("/path/to/worktree", str(fixture["consumer"]))
    )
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
    assert not fixture["decoy_cicd_marker"].exists(), "consumer lib/cicd.py shadowed CPP flow-host!"
    assert "consumer-forged" not in ran.stdout
    assert ran.returncode == 2, (
        f"expected real flow-host exit 2 (unknown), got {ran.returncode}:\n{ran.stdout}\n{ran.stderr}"
    )
    assert "FLOW_CI_HOST: unknown" in ran.stdout, ran.stdout + ran.stderr


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
def test_finish_fallback_scrubs_ambient_uv_project_environment(
    tmp_path: Path, owned_cpp_checkout: Path
) -> None:
    """Consumer-owned `UV_PROJECT_ENVIRONMENT`/`VIRTUAL_ENV` is scrubbed before invoking CPP's scanner."""
    fixture = _build_shadowing_consumer(tmp_path, owned_cpp_checkout)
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
    assert not fixture["pth_marker"].exists(), "ambient UV_PROJECT_ENVIRONMENT/VIRTUAL_ENV leaked!"
    assert not fixture["decoy_sec_marker"].exists(), "consumer lib/security.py shadowed CPP scanner!"
    assert "SECURITY_GATE: flow_finish FAIL" in ran.stdout, ran.stdout + ran.stderr
    assert "STOP: scan did not pass" in ran.stderr


@pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("uv") is None or shutil.which("make") is None,
    reason="needs bash, uv, and make",
)
def test_deploy_runner_preserves_consumer_uv_project_environment(
    tmp_path: Path, owned_cpp_checkout: Path
) -> None:
    """Claude Pass 2 M1: `flow/deploy.md` Step 4b scrubs `UV_PROJECT_ENVIRONMENT` for CPP's own
    outer `uv run` while forwarding it via `CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT` so child
    `make deploy` steps still observe the consumer's configured environment."""
    consumer = tmp_path / "consumer-deploy"
    consumer.mkdir()
    (consumer / ".gitignore").write_text(
        ".env\n.env.*\n*.pem\n*.key\nsecrets.*\n*.p12\n.claude/security.yml\n",
        encoding="utf-8",
    )
    observed_file = tmp_path / "observed-uv-env.txt"
    (consumer / "Makefile").write_text(
        f"deploy:\n\t@printf '%s' \"$$UV_PROJECT_ENVIRONMENT\" > {observed_file}\n",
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
    target_venv = tmp_path / "consumer-own-venv"
    target_venv.mkdir()

    doc = (ROOT / ".claude/commands/flow/deploy.md").read_text(encoding="utf-8")
    block = _extract_bash_block(doc, "### Step 4b: Run Deploy via Deterministic Runner", "lib.cicd run --plan deploy")
    assert _LOOP in block
    script = (
        'TARGET="deploy"\n'
        + block.replace(_LOOP, _FIXTURE_LOOP)
        + '\n[ -n "$CPP_DIR" ] || { echo "CPP_DIR unresolved" >&2; exit 99; }\n'
        + 'exit "${DEPLOY_EXIT:-98}"\n'
    )
    env = {
        **uv_child_env(),
        "HOME": str(home),
        "FIXTURE_OPT": str(fixture_opt),
        "UV_PROJECT_ENVIRONMENT": str(target_venv),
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
    assert observed_file.is_file(), f"make deploy did not run:\n{ran.stdout}\n{ran.stderr}"
    assert observed_file.read_text(encoding="utf-8") == str(target_venv)
