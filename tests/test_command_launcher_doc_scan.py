"""Command documents launch CPP modules only through `scripts/cpp-python.sh` (issue #2233).

A fenced shell block in a scoped document must not start Python on a `lib.*`
module itself - neither `python -m lib.<x>` nor `python -c` code importing
`lib` - because that line would put the consumer's working directory on
`sys.path`. It calls the launcher instead.

SCOPE is a named constant: #2233 converts the secrets family and
`security/quick.md`; #2208 (flow) and #2223 (everything else) widen it. Inside
the scope there are no exemptions.

What the scan reads and what it does not: fenced `bash`/`sh`/`shell`/unlabelled
blocks, after joining backslash continuations and dropping comment lines. It is
a text scan, so a launch quoted inside an `echo` is reported too (deliberately:
zero exemptions), and prose outside a fence is not read. A launch assembled at
run time from variables is outside what any static scan can see.

The same scan runs over the generated copies: the Codex mirror from the real
generator, and the AGY and Qwen packages from their real builders.
"""

from __future__ import annotations

import ast
import importlib.util
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from lib import antigravity_commands as agy_commands
from lib import qwen_commands
from lib.antigravity_skills import Snapshot, link_parser
from lib.disposable_git import isolated_git_environment
from lib.host_update.models import ExpectedMember, Revision
from tests.test_command_import_isolation_consumer import (
    FORGED_PASS,
    build_consumer,
    child_env,
    run_block,
)

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = "scripts/cpp-python.sh"

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="needs git to read the source snapshot")

#: Documents (or whole directories of them) that must launch through the
#: launcher. #2208 and #2223 widen this; nothing inside it is exempt.
#: Every command document and every topic skill (#2223). No exemptions.
SCOPE: tuple[str, ...] = (
    ".claude/commands",
    ".claude/skills",
)

#: Launcher invocations per scoped document. An exact inventory, so a document
#: that silently loses its launch is as visible as one that gains an unsafe one.
EXPECTED_LAUNCHES: dict[str, int] = {
    ".claude/commands/cicd/check.md": 1,
    ".claude/commands/cicd/container.md": 3,
    ".claude/commands/cicd/health.md": 1,
    ".claude/commands/cicd/infra-discover.md": 1,
    ".claude/commands/cicd/infra-init.md": 2,
    ".claude/commands/cicd/infra-pipeline.md": 1,
    ".claude/commands/cicd/init.md": 3,
    ".claude/commands/cicd/pipeline.md": 3,
    ".claude/commands/cicd/smoke.md": 1,
    ".claude/commands/cicd/verify.md": 3,
    ".claude/commands/cicd/woodpecker.md": 3,
    ".claude/commands/cpp/init.md": 5,
    ".claude/commands/cpp/status.md": 1,
    ".claude/commands/flow/auto.md": 2,
    ".claude/commands/flow/check.md": 1,
    ".claude/commands/flow/deploy.md": 7,
    ".claude/commands/flow/doctor.md": 4,
    ".claude/commands/flow/finish.md": 2,
    ".claude/commands/flow/merge.md": 1,
    ".claude/commands/project/init.md": 2,
    ".claude/commands/secrets/delete.md": 2,
    ".claude/commands/secrets/get.md": 1,
    ".claude/commands/secrets/help.md": 1,
    ".claude/commands/secrets/list.md": 2,
    ".claude/commands/secrets/rotate.md": 2,
    ".claude/commands/secrets/run.md": 2,
    ".claude/commands/secrets/set.md": 2,
    ".claude/commands/secrets/ui.md": 2,
    ".claude/commands/secrets/validate.md": 1,
    ".claude/commands/security/deep.md": 1,
    ".claude/commands/security/explain.md": 1,
    ".claude/commands/security/quick.md": 1,
    ".claude/commands/security/scan.md": 1,
    ".claude/commands/self-improvement/deployment.md": 1,
    ".claude/skills/cicd-verification/SKILL.md": 1,
    ".claude/skills/secrets/SKILL.md": 3,
}

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([A-Za-z0-9_-]*)")
_SHELL_LANGS = frozenset({"", "bash", "sh", "shell"})
_INTERPRETER = r"(?:python[0-9.]*|\$\{?[A-Za-z_]*PYTHON[A-Za-z_]*\}?)"
#: Interpreter options before -m / -c: flag clusters, and -X / -W with their value
#: attached or as the next word.
_FLAGS = r"(?:\s+-(?:[XW]\s*[^\s-]\S*|[A-Za-z]+))*?"
#: `python -m lib.x`, `python -P -m lib.x`, `python -Bm lib.x`, `python -mlib.x`,
#: `python -m "lib.x"`, `python -X utf8 -m lib.x`.
_DIRECT_MODULE = re.compile(rf"(?<![\w.-]){_INTERPRETER}[\"']?{_FLAGS}\s+-[A-Za-z]*m\s*[\"']?lib\.")
#: `python -c`, `python -B -c`, `python -Bc`, then the code that follows.
_DIRECT_CODE = re.compile(rf"(?<![\w.-]){_INTERPRETER}[\"']?{_FLAGS}\s+-[A-Za-z]*c(?=[\s'\"$])")
_LIB_IMPORT = re.compile(
    r"(?:^|[;\s])(?:import\s+(?:[\w.]+(?:\s+as\s+\w+)?\s*,\s*)*lib(?:[.,;\s]|$)|from\s+lib[.\s])", re.MULTILINE)
#: The launcher as the COMMAND WORD of a statement: at the start of a line, or
#: after `;`, `&`, `|`, `(` or `$(`, with only shell keywords and variable
#: assignments before it.
#: A launcher line quoted inside an `echo` is text, not a launch, and is not counted.
_LAUNCH = re.compile(
    r"(?:^|[;&|(])[ \t]*(?:(?:if|then|else|elif|while|until|do|!)[ \t]+)*"
    r"(?:[A-Za-z_]\w*=(?:\"[^\"\n]*\"|\S*)[ \t]+|[A-Za-z_]\w*=\$\()*"
    r"\"?(?P<path>[^\s\"']*cpp-python\.sh)\"?"
    r"(?:[ \t]+--(?:system|existing-env|uv-python[ \t]+(?!\"\"|'')\S+|uv-env[ \t]+(?!\"\"|'')\S+))*"
    r"[ \t]+-(?:m[ \t]+lib\.[A-Za-z_]|c[ \t]+(?!\$?''(?![^\s;&|)])|\"\"(?![^\s;&|)]))[^\s;&|)])", re.MULTILINE)
#: The launcher named with nothing to launch: `-c` and no code, `-m lib.` and no module.
_EMPTY_LAUNCH = re.compile(
    r"cpp-python\.sh\"?(?:[ \t]+--(?:system|existing-env|uv-python[ \t]+(?!\"\"|'')\S+|uv-env[ \t]+(?!\"\"|'')\S+))*"
    r"[ \t]+-(?:c[ \t]*(?:(?:\$?''|\"\")(?=$|[\s;&|)])|(?=$|[;&|)]))|m[ \t]+lib\.(?![A-Za-z_]))", re.MULTILINE)


#: The only spellings of the launcher's path a document may use: the installed
#: checkout, or the checkout the document itself resolved into `CPP_DIR`.
LAUNCHER_PATHS = frozenset({
    "${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh",
    "$HOME/Projects/claude-power-pack/scripts/cpp-python.sh",
    "$CPP_DIR/scripts/cpp-python.sh",
    "${CPP_DIR}/scripts/cpp-python.sh",
})


def shell_text(markdown: str) -> list[tuple[int, str]]:
    """(first line number, text) for each fenced shell block: continuations joined, comments dropped."""
    blocks: list[tuple[int, str]] = []
    marker = ""
    wanted = False
    start = 0
    lines: list[str] = []
    for number, line in enumerate(markdown.splitlines(), 1):
        fence = _FENCE.match(line)
        if fence and not marker:
            marker, wanted, start, lines = fence.group(1), fence.group(2).lower() in _SHELL_LANGS, number + 1, []
            continue
        if fence and marker and fence.group(1)[0] == marker[0] and len(fence.group(1)) >= len(marker):
            if wanted:
                blocks.append((start, "\n".join(lines)))
            marker = ""
            continue
        if marker and wanted and not line.lstrip().startswith("#"):
            lines.append(line)
    if marker and wanted:
        blocks.append((start, "\n".join(lines)))
    return [(number, re.sub(r"\\\n\s*", " ", text)) for number, text in blocks]


def imports_lib(code: str) -> bool:
    """Whether Python code imports `lib`. Python's own parser decides whenever
    the text parses, so a string that merely MENTIONS an import is not one. The
    textual pattern is the fallback for code that does not parse here, which is
    usually code the shell would still interpolate."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return bool(_LIB_IMPORT.search(code))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name == "lib" or a.name.startswith("lib.") for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and (
                node.module == "lib" or node.module.startswith("lib.")):
            return True
    return False


def _quoted_code(text: str, start: int) -> str:
    """The code argument that follows a `-c` at `start`: a quoted string (plain,
    or bash's `$'...'` with its escapes decoded), else the rest of the line."""
    rest = text[start:].lstrip()
    ansi_c = rest.startswith("$'")
    if ansi_c:
        rest = rest[1:]
    if rest[:1] in "'\"":
        quote = rest[0]
        end = 1
        while end < len(rest) and not (rest[end] == quote and rest[end - 1] != "\\"):
            end += 1
        body = rest[1:end]
        if quote == '"' and not ansi_c:
            # What the shell hands python: \" \\ \$ \` lose their backslash inside double quotes.
            body = re.sub(r'\\(["\\$`])', r"\1", body)
        if ansi_c:
            body = body.replace("\\n", "\n").replace("\\t", "\t").replace("\\'", "'").replace("\\\\", "\\")
        return body
    return rest.split("\n", 1)[0]


#: uv's own module form: `uv run [options] -m lib.x`, with no python word at all.
#: Only uv's own options may sit between `run` and the module flag: once a command word
#: appears (`uv run git commit -m ...`), a later `-m` belongs to that command.
_UV_VALUE = r"(?:=|[ \t]+)(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|]+)"
_UV_OPTION = (
    r"[ \t]+(?:(?:--(?:project|python|with|with-requirements|with-editable|directory|env-file|extra|group"
    r"|only-group|index|default-index|package|config-file|cache-dir|refresh-package|upgrade-package"
    r"|python-preference|python-platform|script|resolution|prerelease|exclude-newer|link-mode|color)|-p)" + _UV_VALUE
    + r"|--?[A-Za-z][\w-]*(?:=\S+)?)"
)
_UV_MODULE = re.compile(
    r"(?<![\w./-])uv[\"']?[ \t]+run\b(?P<middle>(?:" + _UV_OPTION + r")*?)"
    r"[ \t]+(?:-m|--module)[ \t]*[\"']?lib\.")
_PYTHON_WORD = re.compile(rf"(?<![\w.-]){_INTERPRETER}(?![\w-])")
#: A quoted flag is still the flag: `python "-m" lib.x`, `python '-c' '...'`.
_QUOTED_FLAG = re.compile(r"""(?<=[ \t])(["'])(-[A-Za-z]+)\1(?=[ \t])""")


def quoted_at(text: str, position: int) -> bool:
    """Whether `position` sits inside quoted TEXT rather than at a place the
    shell would run a command. A `$( ... )` opened inside double quotes is a
    command position again, so the walk keeps a stack of contexts."""
    stack: list[str] = []
    index = 0
    while index < position:
        char = text[index]
        top = stack[-1] if stack else ""
        if top == "'":
            if char == "'":
                stack.pop()
        elif char == "\\" and index + 1 < position:
            index += 1
        elif char == "'" and top != '"':
            stack.append("'")
        elif char == '"':
            if top == '"':
                stack.pop()
            else:
                stack.append('"')
        elif char == "$" and text[index + 1:index + 2] == "(":
            stack.append("(")
            index += 1
        elif char == ")" and top == "(":
            stack.pop()
        index += 1
    return bool(stack) and stack[-1] in ("'", '"')


#: A code span may wrap across lines inside one paragraph; it cannot cross a blank line.
_CODE_SPAN = re.compile(r"`((?:[^`\n]|\n(?!\s*\n))+)`")


def prose_instructions(markdown: str) -> list[tuple[int, str]]:
    """(line, code span) for inline code OUTSIDE fences that spells a direct lib.* launch.

    An agent follows `use `python -m lib.x` ...` in running text as readily as a
    fenced block, and the fenced-block scan cannot see it: that is how
    flow/merge.md kept an unisolated instruction through #2208's first pass.
    Only code spans are read. A launch described in plain words, with no code
    span, is still outside what this scan can see."""
    found: list[tuple[int, str]] = []
    marker = ""
    prose: list[str] = []  # fenced lines blanked, so offsets still map to line numbers
    for line in markdown.splitlines():
        fence = _FENCE.match(line)
        if fence and not marker:
            marker = fence.group(1)
            prose.append("")
            continue
        if fence and marker and fence.group(1)[0] == marker[0] and len(fence.group(1)) >= len(marker):
            marker = ""
            prose.append("")
            continue
        prose.append("" if marker else line)
    # `\\`` is a literal backtick in Markdown, not a delimiter; blank it, keeping offsets.
    text = "\n".join(prose).replace("\\`", "  ")
    for match in _CODE_SPAN.finditer(text):
        span = " ".join(match.group(1).split())  # a wrapped span reads as one line
        number = text.count("\n", 0, match.start()) + 1
        if _DIRECT_MODULE.search(span) or any(
            imports_lib(_quoted_code(span, code.end())) for code in _DIRECT_CODE.finditer(span)
        ):
            found.append((number, span))
    return found


def launcher_accepts(invocation: str) -> bool:
    """The launcher refuses --system with --existing-env, and --uv-python / --uv-env beside
    either. A document line that spells such a combination is not a working launch."""
    # The caller passes the text from the launcher's own path on: an assignment before it may
    # say anything, the launcher's name included.
    modes = [mode for mode in ("--system", "--existing-env") if re.search(rf"\s{mode}(?=\s)", invocation)]
    uv_options = re.search(r"\s--uv-(?:python|env)(?=\s)", invocation) is not None
    return len(modes) < 2 and not (modes and uv_options)


def _command_position(text: str, word: int) -> bool:
    """Whether the word at `word` is where a command begins: nothing before it in its own
    simple command but assignments, control words or an opening `$(`."""
    start = max(text.rfind(delimiter, 0, word) for delimiter in ("\n", ";", "&", "|", "(")) + 1
    before = text[start:word]
    before = re.sub(r"[A-Za-z_]\w*=(?:\"[^\"\n]*\"|'[^'\n]*'|\S*)", "", before)
    return not [token for token in before.replace("$", " ").split()
                if token not in {"if", "elif", "then", "else", "while", "until", "do", "!"}]


def scan(markdown: str, label: str) -> tuple[int, list[str]]:
    """(launcher invocations, findings) for one document."""
    launches = 0
    findings: list[str] = []
    for line, text in shell_text(markdown):
        text = _QUOTED_FLAG.sub(lambda found: found.group(2), text)
        for launch in _LAUNCH.finditer(text):
            # Judge the command word from where it begins: its own opening quote, if it has one.
            word = launch.start("path")
            if text[word - 1:word] in ('"', "'"):
                word -= 1
            if quoted_at(text, word):
                continue  # displayed text (an echo, a message), not an execution
            if launch.group("path") in LAUNCHER_PATHS and launcher_accepts(text[launch.start("path"):launch.end()]):
                launches += 1
            elif launch.group("path") in LAUNCHER_PATHS:
                findings.append(
                    f"{label}: block at line {line}: a launcher line the launcher itself refuses "
                    f"(two interpreter modes, or uv options beside one): `{launch.group(0).strip()}`")
            else:
                findings.append(
                    f"{label}: block at line {line}: launcher called by an unrecognised path `{launch.group('path')}`")
        for empty in _EMPTY_LAUNCH.finditer(text):
            word = empty.start()
            while word > 0 and text[word - 1] not in " \t\n;&|(":
                word -= 1  # back to where the command word begins, its own opening quote included
            if quoted_at(text, word) or not _command_position(text, word):
                continue  # displayed text or an argument, not an execution
            findings.append(
                f"{label}: block at line {line}: the launcher is named with nothing to launch "
                f"(`-c` without code, or `-m lib.` without a module): `{empty.group(0).strip()}`")
        for match in _DIRECT_MODULE.finditer(text):
            findings.append(f"{label}: block at line {line}: direct module launch `{match.group(0).strip()}...`")
        for match in _DIRECT_CODE.finditer(text):
            if imports_lib(_quoted_code(text, match.end())):
                findings.append(f"{label}: block at line {line}: direct `-c` code importing lib")
        for match in _UV_MODULE.finditer(text):
            # `uv run ... python -m lib.x` is already a direct module launch above.
            if not _PYTHON_WORD.search(match.group("middle")):
                findings.append(f"{label}: block at line {line}: direct uv module launch `{match.group(0).strip()}...`")
    for line, span in prose_instructions(markdown):
        findings.append(f"{label}: line {line}: prose tells the reader to launch lib.* directly: `{span}`")
    return launches, findings


def prose_launches(markdown: str) -> int:
    """Launcher invocations written as inline code in prose. The fenced-block count cannot
    see these, so they have their own inventory: one silently removed is as visible as one
    turned back into a direct launch."""
    marker, prose = "", []
    for line in markdown.splitlines():
        fence = _FENCE.match(line)
        if fence and not marker:
            marker = fence.group(1)
        elif fence and marker and fence.group(1)[0] == marker[0] and len(fence.group(1)) >= len(marker):
            marker = ""
        elif not marker:
            prose.append(line)
    text = "\n".join(prose).replace("\\`", "  ")
    count = 0
    for match in _CODE_SPAN.finditer(text):
        span = " ".join(match.group(1).split())
        launch = _LAUNCH.match(span)
        if launch and launch.group("path") in LAUNCHER_PATHS and launcher_accepts(span[launch.start("path"):]):
            count += 1
    return count


#: Launcher invocations in prose code spans, per document (#2223).
EXPECTED_PROSE_LAUNCHES: dict[str, int] = {
    ".claude/commands/cicd/infra-pipeline.md": 1,
    ".claude/commands/cicd/init.md": 4,
    ".claude/commands/cicd/pipeline.md": 4,
    ".claude/commands/project/init.md": 4,
}


def scoped_documents() -> list[Path]:
    documents: list[Path] = []
    for entry in SCOPE:
        path = ROOT / entry
        assert path.exists(), f"scope entry missing: {entry}"
        documents.extend(sorted(path.rglob("*.md")) if path.is_dir() else [path])
    return documents


# --- Controls for the scan itself ---------------------------------------------


def _doc(body: str) -> str:
    return f"intro\n\n```bash\n{body}\n```\n"


@pytest.mark.parametrize("body", [
    'PYTHONPATH="$CPP_DIR" uv run --project "$CPP_DIR" python -m lib.creds get "$@"',
    "python3 -m lib.security quick",
    'env -u VIRTUAL_ENV PYTHONPATH="$CPP_DIR" uv run python -P -m lib.cicd detect',
    'uv run --project "$CPP_DIR" \\\n    python \\\n    -m lib.cicd check',
    'OUT=$(PYTHONPATH="$CPP_DIR" python3.11 -B -m lib.cicd detect --json)',
    "python -Bm lib.cicd detect",
    "python -mlib.cicd detect",
    '"$CPP_DIR/.venv/bin/python" -P -m lib.cicd doctor-ci',
    '"$PYTHON" -m lib.cicd detect',
    "true && python -m lib.creds list",
    "python3 -B -c 'import sys; from lib.qwen_global_rules import check'",
    'uv run python -c "\nfrom lib.cicd.detector import detect_framework\nprint(1)\n"',
    "python -Bc 'import json, lib.creds'",
    "python3 -c 'import json as j, lib.creds'",
    'python -m "lib.creds" list',
    "python -m 'lib.creds' list",
    "python -X utf8 -c 'import lib.creds'",
    "python -X utf8 -W error -m lib.creds list",
    "python3 -Xutf8 -m lib.creds list",
    "python -c 'import json, \\\n    lib.creds'",
    "python -c 'if True:\n    from lib import creds'",
    '"$CPP_DIR/script/cpp-python.sh" -m lib.creds list',
    '/tmp/elsewhere/scripts/cpp-python.sh -m lib.creds list',
    '"$CPP_DIR/scripts/cpp-python.sh" --existing-env --system -m lib.cicd doctor-ci',
    '"$CPP_DIR/scripts/cpp-python.sh" --existing-env --uv-python 3.11 -m lib.cicd doctor-ci',
    '"$CPP_DIR/scripts/cpp-python.sh" --system --uv-env "$R/venv" -m lib.cicd detect',
    "'/usr/bin/python3' -m lib.creds list",
    "'/usr/bin/python3' -c 'import lib.creds'",
    "python -c $'import lib.creds'",
    "python -c $'import json\\nfrom lib import creds'",
    'uv run --project "$CPP_DIR" -m lib.creds list',
    'PYTHONPATH="$CPP_DIR" uv run --python 3.11 --project "$CPP_DIR" -m "lib.creds" list',
    'python "-m" lib.creds list',
    "python '-c' 'import lib.creds'",
    'python -c "import lib.creds; print(\\"x\\")"',
])
def test_scan_reports_every_direct_launch_shape(body: str) -> None:
    launches, findings = scan(_doc(body), "bad.md")
    assert launches == 0
    assert len(findings) == 1, findings


@pytest.mark.parametrize("body, launches", [
    ('"${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh" -m lib.creds get "$@"', 1),
    ('"$CPP_DIR/scripts/cpp-python.sh" --uv-python 3.11 --uv-env "$RUNTIME/venv" -m lib.cicd host-ci', 1),
    ('"$CPP_DIR/scripts/cpp-python.sh" --system -c \'import sys; from lib.x import y\'', 1),
    ('OUT=$("$CPP_DIR/scripts/cpp-python.sh" \\\n   -m lib.cicd detect --json)', 1),
    ("# python -m lib.creds get is what this used to say", 0),
    ("python3 -c 'import json, sys; print(json.load(sys.stdin))'", 0),
    ("python -c 'print(\"please import lib.creds\")'", 0),
    ('python -c "x = \'from lib import creds\'"', 0),
    ('python -c "print(\\"please import lib.creds\\")"', 0),
    ("uv run --project \"$CPP_DIR\" pytest -m 'not slow'", 0),
    ("uv run -m pytest tests/test_lib.py", 0),
    ("echo 'example; \"$CPP_DIR/scripts/cpp-python.sh\" -m lib.creds list'", 0),
    ('echo "then run; \\"$CPP_DIR/scripts/cpp-python.sh\\" -m lib.creds list"', 0),
    ('echo "$("$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd detect --quiet)"', 1),
    ('git commit -m "lib.cicd: tidy"', 0),
    ("python3 scripts/check.py -m lib.cicd", 0),
    ('echo "$CPP_DIR/scripts/cpp-python.sh" -m lib.creds list', 0),
    ('echo \'run "$CPP_DIR/scripts/cpp-python.sh" -m lib.creds list\'', 0),
    ('RESULT=$("$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd detect --json)', 1),
    ('if "$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd check; then :; fi', 1),
    ('if ! "$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd check; then exit 1; fi', 1),
    ('UV_LOCKED=1 UV_CACHE_DIR="$R/uv" "$CPP_DIR/scripts/cpp-python.sh" --uv-python 3.11 -m lib.cicd host-ci', 1),
    ('true && "$CPP_DIR/scripts/cpp-python.sh" -m lib.creds list; '
     '"$CPP_DIR/scripts/cpp-python.sh" -c \'import lib.x\'', 2),
])
def test_scan_accepts_launcher_lines_and_unrelated_commands(body: str, launches: int) -> None:
    assert scan(_doc(body), "good.md") == (launches, [])


def test_scan_ignores_non_shell_fences_and_plain_words_and_says_so() -> None:
    """Named blind spots: a python fence is not a shell launch, and a launch
    described in plain words with no code span cannot be seen."""
    doc = (
        "Start the creds module with python by hand.\n\n```python\nimport lib.creds\n```\n\n"
        "```text\npython -m lib.creds\n```\n"
    )
    assert scan(doc, "prose.md") == (0, [])


@pytest.mark.parametrize("sentence", [
    "**Recorded CI preflight:** use `python -m lib.cicd flow-host --path <worktree>` first.",
    "Run `python3 -P -m lib.security quick` by hand.",
    "1. Run `python3 -m lib.cicd check` to validate.",
    "Or `uv run --project \"$CPP_DIR\" python -m lib.creds list`.",
    "Fall back to `python -c 'import lib.creds'`.",
    "Use `python -m\nlib.cicd flow-host` before merge work.",
    "Or `python -c 'pass'; python -c 'import lib.creds'` in one go.",
])
def test_a_direct_launch_instructed_in_prose_is_a_finding(sentence: str) -> None:
    """How flow/merge.md hid: the instruction sat in running text, in a code span."""
    launches, findings = scan(sentence + "\n", "prose.md")
    assert launches == 0 and len(findings) == 1 and "prose tells the reader" in findings[0], findings


@pytest.mark.parametrize("sentence", [
    "The `lib.cicd` module owns this.",
    "See `-m lib.cicd verify` in the reference.",
    "It replaces the old `PYTHONPATH` / `uv run --project` contract.",
    "Call `\"$CPP_DIR/scripts/cpp-python.sh\" -m lib.cicd flow-host` instead.",
    "`python3 scripts/check.py -m lib.cicd` is a different command.",
])
def test_prose_that_names_a_module_without_launching_it_is_not_a_finding(sentence: str) -> None:
    assert scan(sentence + "\n", "prose.md") == (0, [])



@pytest.mark.parametrize("direct", [
    "python -m lib.creds list",
    'python -m "lib.creds" list',
    "python -X utf8 -c 'import lib.creds'",
    '"$CPP_DIR/script/cpp-python.sh" -m lib.creds list',
    'uv run --project "$CPP_DIR" -m lib.creds list',
    'python "-m" lib.creds list',
    "python '-c' 'import lib.creds'",
])
def test_a_bad_line_beside_a_good_launcher_line_is_still_reported(direct: str) -> None:
    """An existing correct invocation must not hide a second, wrong one."""
    body = '"$CPP_DIR/scripts/cpp-python.sh" -m lib.creds list\n' + direct
    launches, findings = scan(_doc(body), "mixed.md")
    assert launches == 1 and len(findings) == 1, findings


# --- The real documents ---------------------------------------------------------


def test_scoped_documents_launch_only_through_the_launcher() -> None:
    per_document: dict[str, int] = {}
    findings: list[str] = []
    for path in scoped_documents():
        rel = path.relative_to(ROOT).as_posix()
        launches, found = scan(path.read_text(encoding="utf-8"), rel)
        if launches:
            per_document[rel] = launches
        findings.extend(found)
    assert findings == [], "direct lib.* launch in a scoped command document:\n" + "\n".join(findings)
    assert per_document == EXPECTED_LAUNCHES
    in_prose = {
        path.relative_to(ROOT).as_posix(): prose_launches(path.read_text(encoding="utf-8"))
        for path in scoped_documents()
    }
    assert {rel: count for rel, count in in_prose.items() if count} == EXPECTED_PROSE_LAUNCHES


def test_the_scan_is_red_on_the_documents_as_they_were_on_main() -> None:
    """The unconverted line, as main 7d91b89b had it, is exactly what the scan rejects."""
    before = (
        'PYTHONPATH="${HOME}/Projects/claude-power-pack" uv run --project '
        '"${HOME}/Projects/claude-power-pack" python ' + '-m lib.creds get "$@"'
    )
    launches, findings = scan(_doc(before), ".claude/commands/secrets/get.md")
    assert launches == 0 and len(findings) == 1


# --- Generated copies -----------------------------------------------------------


def _codex_sync() -> Any:
    name = "cpp_test_codex_skill_sync_2233"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts/codex-skill-sync.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _codex_mirrors(sync: Any, rel: str) -> bool:
    path = ROOT / rel
    family = path.relative_to(ROOT / ".claude" / "commands").parts[0]
    return family in sync.FAMILIES and path.name not in sync.EXCLUDE.get(family, set())


def test_codex_mirrors_keep_the_launcher_line_and_bundle_the_launcher() -> None:
    sync = _codex_sync()
    names = sync.generated_names(sync.FAMILIES)
    per_skill: dict[str, int] = {}
    findings: list[str] = []
    expected = {rel: count for rel, count in EXPECTED_LAUNCHES.items() if rel.startswith(".claude/commands/")}
    for path in scoped_documents():
        if not path.is_relative_to(ROOT / ".claude" / "commands"):
            continue  # a topic skill is not a command mirror; its own copy is checked by skills-check
        family = path.relative_to(ROOT / ".claude" / "commands").parts[0]
        skill = f"{family}-{path.stem}"
        rel = path.relative_to(ROOT).as_posix()
        if family not in sync.FAMILIES or path.name in sync.EXCLUDE.get(family, set()):
            continue  # a document the Codex generator does not mirror
        files = sync.generate_skill(path, family, names)
        if rel in EXPECTED_LAUNCHES:
            # A document that launches bundles the launcher, byte for byte.
            bundled = files.get(LAUNCHER)
            assert bundled is not None, f"{skill} does not bundle {LAUNCHER}"
            content = bundled if isinstance(bundled, bytes) else str(bundled).encode("utf-8")
            assert content == (ROOT / LAUNCHER).read_bytes(), f"{skill}: bundled launcher differs from the source"
        launches = 0
        for member, text in sorted(files.items()):
            if member in {"SKILL.md", "reference.md"} and isinstance(text, str):
                count, found = scan(text, f"codex/skills/{skill}/{member}")
                launches += count
                findings.extend(found)
        if launches:
            per_skill[rel] = launches
    assert findings == []
    assert per_skill == {rel: count for rel, count in expected.items() if _codex_mirrors(sync, rel)}
    # The generator's own configuration decided what was compared above, so the population is
    # also pinned here: a family or document dropped from the mirror set changes this list.
    assert sorted(rel for rel in expected if not _codex_mirrors(sync, rel)) == UNMIRRORED_LAUNCHING_DOCUMENTS


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
def test_codex_secrets_get_mirror_runs_cpp_not_the_consumer(tmp_path: Path, owned_cpp_checkout: Path) -> None:
    """A count proves nothing about a command working: run the generated block."""
    sync = _codex_sync()
    files = sync.generate_skill(
        ROOT / ".claude/commands/secrets/get.md", "secrets", sync.generated_names(sync.FAMILIES))
    home, consumer, sentinel = build_consumer(tmp_path, owned_cpp_checkout)
    env = child_env(home, None, {
        "DEMODB_HOST": "db.invalid", "DEMODB_USER": "demo",
        "DEMODB_PASSWORD": "not-" + "real", "DEMODB_DATABASE": "d"})
    result = run_block(run_command_block_text(files["SKILL.md"]), consumer, env, "DEMODB")
    output = result.stdout + result.stderr
    assert not sentinel.exists(), output
    assert result.returncode == 0 and "Host: db.invalid" in result.stdout and "Password: ****" in result.stdout, output


class _Overlay:
    """The HEAD snapshot with named paths replaced by given bytes.

    The scoped documents and the launcher are overlaid from the working tree,
    so these tests judge what is on disk rather than the last commit."""

    def __init__(self, base: Snapshot, overrides: Mapping[str, bytes]) -> None:
        self.revision = base.revision
        self._base = base
        self._overrides = dict(overrides)
        self.files = dict(base.files)
        for path in self._overrides:
            # The mode the file really has on disk, never one assumed from its name.
            executable = bool((ROOT / path).stat().st_mode & 0o100) if (ROOT / path).is_file() else False
            self.files[path] = (0o100755 if executable else 0o100644, "overlay")

    def read(self, path: str) -> ExpectedMember:
        if path in self._overrides:
            return ExpectedMember(self._overrides[path], self.files[path][0] & 0o777)
        return self._base.read(path)


def _snapshot(extra: Mapping[str, bytes] | None = None) -> tuple[_Overlay, str]:
    commit = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], env=isolated_git_environment(), text=True).strip()
    overrides = {path.relative_to(ROOT).as_posix(): path.read_bytes() for path in scoped_documents()}
    overrides[LAUNCHER] = (ROOT / LAUNCHER).read_bytes()
    overrides.update(extra or {})
    return _Overlay(Snapshot(Revision(commit, ROOT)), overrides), commit


def _package_markdown(packages: list[Any], name: str) -> str:
    package = next((pkg for pkg in packages if pkg.name == name), None)
    assert package is not None, f"package {name} was not built"
    return "\n".join(
        member.content.decode("utf-8") for rel, member in sorted(package.members.items()) if rel.endswith(".md"))


@requires_git
@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
def test_qwen_security_quick_reaches_the_launcher(tmp_path: Path, owned_cpp_checkout: Path) -> None:
    """A really packaged Qwen skill: scanned, then its own Run Command block executed."""
    snapshot, commit = _snapshot()
    text = _package_markdown(qwen_commands.build_commands(snapshot, commit, link_parser()), "security-quick")
    assert scan(text, "qwen/security-quick") == (1, [])

    home, consumer, sentinel = build_consumer(tmp_path, owned_cpp_checkout)
    result = run_block(run_command_block_text(text), consumer, child_env(home, None))
    output = result.stdout + result.stderr
    assert not sentinel.exists(), output
    assert FORGED_PASS not in output
    assert "Security Scan Results" in result.stdout, output


def run_command_block_text(markdown: str) -> str:
    section = markdown.split("\n## Run Command\n", 1)
    assert len(section) == 2, "no '## Run Command' section in the generated skill"
    blocks = re.findall(r"```bash\n(.*?)```", section[1].split("\n## ", 1)[0], re.DOTALL)
    assert len(blocks) == 1
    return blocks[0]


@requires_git
@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("uv") is None, reason="needs bash and uv")
def test_agy_package_keeps_a_launcher_block_runnable(tmp_path: Path, owned_cpp_checkout: Path) -> None:
    """AGY packages none of the documents converted here, so this feeds its REAL
    builder one packaged document with a launcher block APPENDED - a controlled
    input that does not depend on what else that document contains or on when
    #2208 converts it. The block is then taken from the GENERATED skill, still
    inside its own fence, and executed. The first really converted AGY
    documents arrive with #2208 and #2223."""
    source = ".claude/commands/flow/check.md"
    launcher_line = '"$CPP_DIR/scripts/cpp-python.sh" -c \'import lib.creds; print("launcher_probe_2233")\''
    original = (ROOT / source).read_text(encoding="utf-8")
    assert "launcher_probe_2233" not in original, "precondition: the probe is not already in the document"
    probe = f"\n## Launcher probe\n\n```bash\n{launcher_line}\n```\n"
    snapshot, commit = _snapshot({source: (original + probe).encode("utf-8")})

    text = _package_markdown(agy_commands.build_commands(snapshot, commit, link_parser()), "flow-check")
    blocks = [block for _, block in shell_text(text) if "launcher_probe_2233" in block]
    assert len(blocks) == 1, "the probe is no longer inside exactly one fenced shell block of the AGY skill"
    assert scan(f"```bash\n{blocks[0]}\n```\n", "agy/flow-check probe") == (1, [])

    home, consumer, sentinel = build_consumer(tmp_path, owned_cpp_checkout)
    env = child_env(home, None, {"CPP_DIR": str(home / "Projects" / "claude-power-pack")})
    result = run_block(blocks[0], consumer, env)
    assert result.returncode == 0 and "launcher_probe_2233" in result.stdout, result.stdout + result.stderr
    assert not sentinel.exists()


def test_a_displayed_launcher_line_cannot_stand_in_for_a_removed_launch() -> None:
    """Replacing a real invocation with an echo of one must lower the count."""
    real = '"$CPP_DIR/scripts/cpp-python.sh" -m lib.creds list'
    shown = "echo 'example; \"$CPP_DIR/scripts/cpp-python.sh\" -m lib.creds list --project p'"
    assert scan(_doc(real + "\n" + real + " --project p"), "two.md") == (2, [])
    assert scan(_doc(real + "\n" + shown), "one.md") == (1, [])


@pytest.mark.parametrize("text, position_of, quoted", [
    ("echo 'a; b'", "b", True),
    ('echo "a; b"', "b", True),
    ('echo "$(b)"', "b", False),
    ("echo \"$(printf '%s' b)\"", "b", False),  # an argument, but inside $( ), where commands run
    ("echo \"$(printf 'b')\"", "b", True),
    ("a='x'; b", "b", False),
    ('echo "it\\"s; b"', "b", True),
    ("echo 'x' \"y\" b", "b", False),
])
def test_quoted_at_follows_the_shell_quoting_stack(text: str, position_of: str, quoted: bool) -> None:
    assert quoted_at(text, text.rindex(position_of)) is quoted


_ALLOWED_TOOLS = re.compile(r"^allowed-tools:(.*)$", re.MULTILINE)


def _word_start(text: str, path_start: int) -> int:
    """Where the command word begins: its own opening quote, if it has one."""
    return path_start - (text[path_start - 1:path_start] in ('"', "'"))


def test_documents_that_launch_and_declare_allowed_tools_permit_the_launcher() -> None:
    """A launcher line starts with the launcher's path, so `Bash(python3:*)` and
    `Bash(PYTHONPATH=*)` no longer match it. A document that restricts its tools
    must list the launcher, by the exact spelling its own lines use (never a
    wildcard). Whether the harness matches that spelling is not measured here."""
    checked: set[str] = set()
    for rel in EXPECTED_LAUNCHES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        declared = _ALLOWED_TOOLS.search(text.split("\n---", 2)[0] if text.startswith("---") else "")
        if declared is None:
            continue
        checked.add(rel)
        tools = allowed_tools_value(declared.group(1))
        used = {
            launch.group("path") for _, block in shell_text(text) for launch in _LAUNCH.finditer(block)
            if not quoted_at(block, _word_start(block, launch.start("path")))
        }
        assert used, f"{rel}: declares allowed-tools and is expected to launch, but no launcher line was found"
        for path in used:
            assert f'Bash("{path}":*)' in allowed_tool_entries(tools), (
                f"{rel}: allowed-tools does not permit the launcher it calls ({path})")
    # The population is named, so no document can drop out of the check unnoticed.
    assert checked == {
        ".claude/commands/cicd/check.md", ".claude/commands/cicd/container.md",
        ".claude/commands/cicd/health.md", ".claude/commands/cicd/infra-discover.md",
        ".claude/commands/cicd/infra-init.md", ".claude/commands/cicd/infra-pipeline.md",
        ".claude/commands/cicd/init.md", ".claude/commands/cicd/pipeline.md",
        ".claude/commands/cicd/smoke.md", ".claude/commands/cicd/verify.md",
        ".claude/commands/cicd/woodpecker.md", ".claude/commands/cpp/init.md",
        ".claude/commands/cpp/status.md",
        ".claude/commands/flow/check.md", ".claude/commands/flow/doctor.md",
        ".claude/commands/project/init.md",
        ".claude/commands/secrets/get.md", ".claude/commands/secrets/validate.md",
        ".claude/commands/security/deep.md", ".claude/commands/security/explain.md",
        ".claude/commands/security/quick.md", ".claude/commands/security/scan.md",
    }, sorted(checked)


def allowed_tool_entries(tools: str) -> set[str]:
    """The declaration's entries as whole tokens, split on commas outside parentheses."""
    entries: list[str] = []
    depth, current = 0, ""
    for char in tools:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(depth - 1, 0)
        if char == "," and depth == 0:
            entries.append(current.strip())
            current = ""
        else:
            current += char
    entries.append(current.strip())
    return {entry for entry in entries if entry}


def test_a_permission_for_another_tool_is_not_the_launcher_permission() -> None:
    entry = 'Bash("$CPP_DIR/scripts/cpp-python.sh":*)'
    assert entry in allowed_tool_entries(" Bash(git:*), " + entry + ", Read")
    assert entry not in allowed_tool_entries(" Read, Other" + entry)
    assert entry not in allowed_tool_entries(" Read, " + entry + "x")


def allowed_tools_value(raw: str) -> str:
    """The declaration without a trailing YAML comment: ` #` outside the parentheses of an entry."""
    depth = 0
    for index, char in enumerate(raw):
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(depth - 1, 0)
        elif char == "#" and depth == 0 and raw[index - 1:index].isspace():
            return raw[:index]
    return raw


def test_a_permission_inside_a_yaml_comment_is_not_a_permission() -> None:
    entry = 'Bash("$CPP_DIR/scripts/cpp-python.sh":*)'
    assert entry in allowed_tools_value(" Bash(git:*), " + entry + ", Read")
    assert entry not in allowed_tools_value(" Bash(git:*) # " + entry)
    assert "Bash(grep:#*)" in allowed_tools_value(" Bash(grep:#*), Read  # trailing note")


@pytest.mark.parametrize("body", [
    'DETECTED=$("$CPP_DIR/scripts/cpp-python.sh" -c)',
    '"$CPP_DIR/scripts/cpp-python.sh" -c',
    '"$CPP_DIR/scripts/cpp-python.sh" --system -c ; echo done',
    '"$CPP_DIR/scripts/cpp-python.sh" -m lib.',
    '"$CPP_DIR/scripts/cpp-python.sh" -m lib. detect',
])
def test_the_launcher_named_with_nothing_to_launch_is_a_finding_not_a_launch(body: str) -> None:
    launches, findings = scan(_doc(body), "empty.md")
    assert launches == 0 and len(findings) == 1 and "nothing to launch" in findings[0], (launches, findings)


def test_text_in_a_preceding_assignment_does_not_make_a_valid_launch_a_refusal() -> None:
    body = 'NOTE="avoid --system here" "$CPP_DIR/scripts/cpp-python.sh" --uv-python 3.11 -m lib.cicd detect'
    assert scan(_doc(body), "note.md") == (1, [])


def test_an_escaped_backtick_does_not_pair_with_a_code_span() -> None:
    sentence = "Type \\` first, then run `python -m lib.cicd flow-host`.\n"
    launches, findings = scan(sentence, "escaped.md")
    assert launches == 0 and len(findings) == 1 and "prose tells the reader" in findings[0], findings


def test_a_multi_line_code_block_through_the_launcher_is_one_launch() -> None:
    body = "RESULT=$(\"$CPP_DIR/scripts/cpp-python.sh\" --system -c '\nimport json\nprint(1)\n' \"$CPP_DIR\")"
    assert scan(_doc(body), "block.md") == (1, [])


@pytest.mark.parametrize("body", [
    "\"$CPP_DIR/scripts/cpp-python.sh\" -c ''",
    '"$CPP_DIR/scripts/cpp-python.sh" --system -c ""',
    "OUT=$(\"$CPP_DIR/scripts/cpp-python.sh\" -c '' ) ; echo done",
])
def test_empty_code_is_nothing_to_launch(body: str) -> None:
    launches, findings = scan(_doc(body), "empty.md")
    assert launches == 0 and len(findings) == 1 and "nothing to launch" in findings[0], (launches, findings)


def test_a_displayed_empty_launch_is_text_not_a_finding() -> None:
    assert scan(_doc("echo 'cpp-python.sh -m lib.'"), "shown.md") == (0, [])


def test_an_assignment_that_names_the_launcher_does_not_make_a_valid_launch_a_refusal() -> None:
    body = ('NOTE="cpp-python.sh --system here" "$CPP_DIR/scripts/cpp-python.sh" '
            "--uv-python 3.11 -m lib.cicd detect")
    assert scan(_doc(body), "note.md") == (1, [])


@pytest.mark.parametrize("body, findings", [
    ('uv run git commit -m "lib.cicd: tidy"', 0),
    ("uv run pytest -m lib.slow", 0),
    ('uv run --project "$CPP_DIR" -m lib.cicd detect', 1),
    ('uv run --project "$CPP_DIR" --module lib.cicd detect', 1),
    ("uv run --no-project --python 3.11 -m lib.cpp_memory ping", 1),
])
def test_uv_module_form_is_uvs_own_flag_not_a_child_commands(body: str, findings: int) -> None:
    launches, found = scan(_doc(body), "uv.md")
    assert launches == 0 and len(found) == findings, found


def test_prose_launches_are_counted_and_a_removed_one_is_visible() -> None:
    line = 'Read it with `"$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd provider --json`.\n'
    assert prose_launches(line + line) == 2
    assert prose_launches(line + "Read it with the provider command.\n") == 1
    assert prose_launches("```bash\n\"$CPP_DIR/scripts/cpp-python.sh\" -m lib.cicd detect\n```\n") == 0
    assert prose_launches("Use `\"$CPP_DIR/scripts/cpp-python.sh\" --system --existing-env -m lib.cicd x`.\n") == 0


#: Launching documents the Codex generator does not mirror (its FAMILIES and EXCLUDE). Named
#: here so that a change to that configuration cannot quietly shrink what the mirror test reads.
UNMIRRORED_LAUNCHING_DOCUMENTS: list[str] = [
    ".claude/commands/cpp/init.md",
    ".claude/commands/cpp/status.md",
]


@requires_git
def test_qwen_cpp_init_package_launches_only_through_the_launcher() -> None:
    """Qwen packages /cpp:init. Its packaged text is scanned as built (#2223)."""
    snapshot, commit = _snapshot()
    text = _package_markdown(qwen_commands.build_commands(snapshot, commit, link_parser()), "cpp-init")
    launches, findings = scan(text, "qwen/cpp-init")
    assert findings == [], findings
    assert launches == QWEN_CPP_INIT_LAUNCHES


#: Launcher lines in the packaged Qwen /cpp:init (the source document has 5).
QWEN_CPP_INIT_LAUNCHES = 5


@pytest.mark.parametrize("body", [
    "\"$CPP_DIR/scripts/cpp-python.sh\" -c '' \"$CPP_DIR\"",
    "\"$CPP_DIR/scripts/cpp-python.sh\" --system -c $'' \"$CPP_DIR\"",
    '"$CPP_DIR/scripts/cpp-python.sh" -c "" one two',
])
def test_empty_code_followed_by_arguments_is_still_nothing_to_launch(body: str) -> None:
    launches, findings = scan(_doc(body), "empty.md")
    assert launches == 0 and len(findings) == 1 and "nothing to launch" in findings[0], (launches, findings)


@pytest.mark.parametrize("body", [
    '"$CPP_DIR/scripts/cpp-python.sh" --uv-env "" -m lib.cicd detect',
    "\"$CPP_DIR/scripts/cpp-python.sh\" --uv-python '' -m lib.cicd detect",
])
def test_an_empty_launcher_option_value_is_not_a_launch(body: str) -> None:
    assert scan(_doc(body), "empty-option.md")[0] == 0


@pytest.mark.parametrize("body", [
    "uv run --no-project pytest -m lib.slow",
    "uv run --frozen --no-sync git commit -m lib.cicd",
])
def test_a_flag_that_takes_no_value_does_not_swallow_the_child_command(body: str) -> None:
    assert scan(_doc(body), "uv.md") == (0, [])
