"""Inventory Python module and direct lib/cicd file launches in the source roots."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCAN_ROOTS = (".claude/commands", "templates", "scripts", ".claude/skills", "codex/skills")
# A known command is classified even when a particular invocation has no work.
TARGET = {"run", "verify", "health", "smoke", "<command>", "dispatcher"}
# check currently parses Makefiles without spawning make. Capture at this target
# query boundary too, so adding a real query cannot quietly restore the leak.
TARGET.add("check")
OTHER = {"detect", "container", "infra-discover", "infra-init", "infra-pipeline", "provider", "pipeline",
         "checks", "host-ci", "doctor-ci", "flow-host", "status", "evidence"}
ASSIGNMENTS = {"CPP_RUNNER_TARGET_PATH=${PATH-}", "CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}"}
ALLOWED_ENV_UNSETS = frozenset({
    "UV_PROJECT_ENVIRONMENT",
    "VIRTUAL_ENV",
    "UV_PROJECT",
    "UV_WORKING_DIR",
    "UV_WORKING_DIRECTORY",
    "UV_CONFIG_FILE",
    "PYTHONHOME",
})
MATCH = re.compile(r"-m\s+lib\.cicd\b(?P<module>\.[a-z_]+)?(?:[ \t]+(?P<command><command>|[a-z][a-z0-9-]*))?")
PYTHON_INVOKER = (
    r'''(?:"(?:[^"\n]*/)?python[0-9.]*"|'(?:[^'\n]*/)?python[0-9.]*'|'''
    r"\bpython[0-9.]*|[\"']?\$(?:[A-Z_]*PYTHON[A-Z_]*|\{[A-Z_]*PYTHON[A-Z_]*\})[\"']?)")
FILE_ARGUMENT = r'''(?:"[^"]*lib/cicd/[^"]+\.py"|'[^']*lib/cicd/[^']+\.py'|[^\s"';&|]*lib/cicd/[^\s"';&|]+\.py)'''
FILE_END = r"(?=$|[ \t;|&)`])"
FILE_MATCH = re.compile(
    PYTHON_INVOKER + r"\s+(?:(?:-B|-E|-I|-O|-OO|-P|-s|-S|-u)\s+)*"
    + rf"(?P<file>{FILE_ARGUMENT})" + FILE_END
    + r"(?:[ \t]+(?P<command><command>|[a-z][a-z0-9-]*))?")
FILE_MODULE = re.compile(r"(?:^|/)lib/cicd/(?P<module>.+)\.py$")
OPAQUE_FILE_INVOKER = re.compile(
    r"[\"']?\$(?:\{[A-Za-z_]\w*\}|[A-Za-z_]\w*)[\"']?\s+" + FILE_ARGUMENT + FILE_END)
UNSUPPORTED_FILE_INVOKER = re.compile(PYTHON_INVOKER + r"\s+-[^\n;&|]*?\s+" + FILE_ARGUMENT + FILE_END)

# Opaque Python module expressions cannot be classified from text. Refuse them
# rather than silently omitting a potentially target-running lib.cicd launch.
DYNAMIC_MODULE = re.compile(
    r"(?:\bpython[0-9.]*|[\"']?\$(?:[A-Z_]*PYTHON[A-Z_]*|\{[A-Z_]*PYTHON[A-Z_]*\})[\"']?)"
    r"\s+(?:-[A-Z]\s+)*-m\s+[^\s;|&]*\$[^\s;|&]*")


#: CPP's audited launcher (scripts/cpp-python.sh, #2233) ALWAYS hands the caller's PATH and
#: UV_PROJECT_ENVIRONMENT to lib.cicd; tests/test_cpp_python_launcher.py proves that against
#: the real reader. So a launch through it is credited without the words on the line. Only
#: these spellings of its path are the launcher, and only its own options may precede -m.
LAUNCHER_PATHS = frozenset({
    "$CPP_DIR/scripts/cpp-python.sh",
    "${CPP_DIR}/scripts/cpp-python.sh",
    "$HOME/Projects/claude-power-pack/scripts/cpp-python.sh",
    "${HOME}/Projects/claude-power-pack/scripts/cpp-python.sh",
})
LAUNCHER_FLAGS = frozenset({"--system", "--existing-env"})
LAUNCHER_VALUE_OPTIONS = frozenset({"--uv-python", "--uv-env"})


def expanded_as_written(path: str, statement: str) -> bool:
    """Whether `statement` spells `path` so that the shell EXPANDS its variable, at EVERY place
    it appears: bare, or inside double quotes, never behind a backslash and never in single
    quotes. shlex has already dropped the quoting, so `'$CPP_DIR'/scripts/x`,
    `'$CPP_DIR/scripts/x'` and `\\$CPP_DIR/scripts/x` would otherwise read as the launcher's
    token while naming a literal, relative path. Every occurrence must expand, so an expanding
    copy in an unrelated assignment cannot vouch for a literal command word. The quoting is
    followed as the shell follows it: an apostrophe inside double quotes opens nothing."""
    found = False
    for match in re.finditer(re.escape(path), statement):
        state, index = "", 0
        while index < match.start():
            char = statement[index]
            if state == "'":
                if char == "'":
                    state = ""
            elif char == "\\":
                index += 1  # the next character is literal
            elif char == "'" and not state:
                state = "'"
            elif char == '"':
                state = "" if state else '"'
            index += 1
        if state == "'" or index > match.start():
            return False  # single-quoted, or its `$` was the escaped character
        found = True
    return found


def through_launcher(tokens: list[str], statement: str = "") -> bool:
    """Whether this simple command is `<launcher> [its own options] -m lib.cicd ...`,
    in a form the launcher accepts and the shell really expands to its path."""
    if "-m" not in tokens:
        return False
    cursor = tokens.index("-m") - 1
    options: list[str] = []
    while cursor >= 1:
        if tokens[cursor] in LAUNCHER_FLAGS:
            options.append(tokens[cursor])
            cursor -= 1
        elif tokens[cursor - 1] in LAUNCHER_VALUE_OPTIONS and not tokens[cursor].startswith("-"):
            options.append(tokens[cursor - 1])
            cursor -= 2
        else:
            break
    if cursor < 0:
        return False
    # The launcher refuses two interpreters at once and uv options beside either interpreter
    # mode (a repeated option it accepts); a line it refuses reaches no Python and hands off nothing.
    interpreters = set(options) & LAUNCHER_FLAGS
    if len(interpreters) > 1:
        return False
    if interpreters and set(options) & LAUNCHER_VALUE_OPTIONS:
        return False
    # In prose the launch sits in a code span: the opening backtick is Markdown, not shell.
    word = tokens[cursor].removeprefix("`")
    # The command word may open a command substitution: `OUT=$(<launcher> ...` or `$(<launcher>`.
    opened = word.rpartition("$(")
    path, before = (opened[2], opened[0]) if opened[1] else (word, "")
    if path not in LAUNCHER_PATHS:
        return False
    if statement and not expanded_as_written(path, statement):
        return False
    if before and not re.fullmatch(r"[A-Za-z_]\w*=", before):
        return False
    # Nothing but variable assignments may stand before the launcher in its own command. A code
    # span in prose BEGINS the command at its backtick: the words before it are the sentence.
    if tokens[cursor].startswith("`"):
        return True
    # Shell control words (`if`, `elif`, `!` ...) open a command; they are not part of it.
    control = {"if", "elif", "then", "else", "while", "until", "do", "!"}
    leading = [token for token in tokens[:cursor] if token not in control]
    return all(re.match(r"^[A-Za-z_]\w*=", token) for token in leading)


def direct_uv_python(tokens: list[str], file_token: str | None = None) -> bool:
    """Only reviewed direct uv/Python forms may carry a credited handoff."""
    terminal = file_token if file_token is not None else "-m"
    if "uv" not in tokens or terminal not in tokens:
        return False
    command = tokens[tokens.index("uv"):tokens.index(terminal)]
    if command[:2] != ["uv", "run"]:
        return False
    if len(command) >= 4 and command[-1] == "-P" and command[-2] in {"python", "python3"}:
        options = command[2:-2]
    elif command[-1:] in (["python"], ["python3"]):
        options = command[2:-1]
    else:
        return False
    seen = set()
    while options:
        option, *options = options
        if option in seen:
            return False
        seen.add(option)
        if option == "--no-python-downloads":
            continue
        if option not in {"--project", "--python"} or not options:
            return False
        value, *options = options
        if not value or value.startswith("-"):
            return False
        if option == "--python" and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", value):
            return False
    return True


def _isolated_env_handoff(prefix: list[str], env_index: int, safe_path: bool) -> bool:
    """Validate exact env unsets and assignments on a uv/Python handoff."""
    pre_env = prefix[:env_index]
    if safe_path and any(
        token.startswith("PYTHONPATH=") and token != "PYTHONPATH=$CPP_DIR"
        for token in pre_env
    ):
        return False
    arguments = prefix[env_index + 1:]
    seen_unsets: set[str] = set()
    index = 0
    while index < len(arguments) and arguments[index] == "-u":
        if index + 1 >= len(arguments):
            return False
        target = arguments[index + 1]
        if target not in ALLOWED_ENV_UNSETS or target in seen_unsets:
            return False
        seen_unsets.add(target)
        index += 2
    remaining = arguments[index:]
    allowed = ASSIGNMENTS | {
        "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}",
        "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT=${UV_PROJECT_ENVIRONMENT+x}",
        "PYTHONPATH=$CPP_DIR",
    }
    return (
        ASSIGNMENTS.issubset(set(remaining))
        and len(remaining) == len(set(remaining))
        and set(remaining) <= allowed
    )


def statements(text: str) -> list[tuple[int, str]]:
    """Join shell continuations before looking for a module invocation."""
    result = []
    pending = ""
    start = 1
    for number, line in enumerate(text.splitlines(), 1):
        if not pending:
            start = number
        if line.rstrip().endswith(chr(92)):
            pending += line.rstrip()[:-1] + " "
        else:
            result.append((start, pending + line))
            pending = ""
    if pending:
        result.append((start, pending))
    return result



def file_command_pieces(line: str) -> list[str]:
    """Split file-launch commands at unquoted shell separators, preserving quotes."""
    pieces = []
    start = 0
    quote = ""
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char in ";&|\n":
            if line[start:index].strip():
                pieces.append(line[start:index])
            start = index + 1
    if line[start:].strip():
        pieces.append(line[start:])
    return pieces


def launch_statements(text: str) -> list[tuple[int, str, str]]:
    result = []
    for number, line in statements(text):
        # Keep the existing module scanner unchanged. File launches need a
        # per-command decision so a recognized sibling cannot hide an opaque one.
        has_file = (FILE_MATCH.search(line) or OPAQUE_FILE_INVOKER.search(line)
                    or UNSUPPORTED_FILE_INVOKER.search(line))
        pieces = file_command_pieces(line) if has_file else [line]
        offset = 0
        for piece in pieces:
            index = line.index(piece, offset)
            result.append((number, piece, line[:index]))
            offset = index + len(piece)
    return result



PATH_CHANGE = re.compile(
    r"(?<![\w])PATH\s*\+?="
    r"|\b(?:export|declare|readonly)\s+(?:-[A-Za-z]+\s+)*PATH\b")


def earlier_command_block(path: Path, text: str, number: int) -> str:
    """Refuse prior PATH changes without trying to prove shell state restoration."""
    prior = text.splitlines()[:number - 1]
    if path.suffix in {".sh", ".bash"}:
        return "\n".join(prior)
    if path.suffix != ".md":
        return ""
    fence = ""
    shell = False
    block: list[str] = []
    for line in prior:
        delimiter = re.match(r"^\s*(`{3,}|~{3,})", line)
        if delimiter:
            marker = delimiter.group(1)
            if not fence:
                fence = marker
                language = line[delimiter.end():].strip().split()
                non_shell = {"python", "py", "json", "yaml", "yml", "toml", "text", "diff", "markdown", "md"}
                shell = not language or language[0] not in non_shell
                block = []
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = ""
                block = []
        elif fence:
            block.append(line)
    return "\n".join(block) if shell else ""


def readable_tree(directory: Path):
    """Walk without rglob's silent permission-error suppression."""
    with os.scandir(directory) as entries:
        children = [Path(entry.path) for entry in entries]
    for child in children:
        yield child
        if child.is_dir() and not child.is_symlink():
            yield from readable_tree(child)


def inventory(root: Path, *, complete: bool = False) -> list[dict[str, object]]:
    rows = []
    populations = []
    for folder in SCAN_ROOTS:
        if complete:
            try:
                populations.extend(sorted(readable_tree(root / folder)))
            except OSError as exc:
                raise ValueError(f"unavailable scan root: {folder}") from exc
        else:
            # Small classification fixtures deliberately provide partial roots.
            populations.extend(sorted((root / folder).rglob("*")))
    extra = root / "docs/reference/flow-auto-rationale.md"
    if extra.is_file():
        populations.append(extra)
    for path in populations:
        if not path.is_file() or path.suffix not in {".md", ".sh", ".bash", ".py"} or "__pycache__" in path.parts:
            continue
        text = path.read_text()
        for number, line, earlier_piece in launch_statements(text):
            if DYNAMIC_MODULE.search(line):
                rows.append({"path": str(path.relative_to(root)), "line": number,
                             "command": "(constructed module)", "category": "unknown", "handoff": False,
                             "reason": "replace opaque module expressions with explicit module launches",
                             "error": "variable-built Python module needs explicit execution/query classification"})
                continue
            launches: list[tuple[re.Match[str], str | None, str | None]] = [
                (match, match.group("module"), None) for match in MATCH.finditer(line)]
            opaque_file = False
            recognized_file = False
            for match in FILE_MATCH.finditer(line):
                filename = match.group("file").strip("\"'")
                name = FILE_MODULE.search(filename)
                if name is None:
                    continue
                recognized_file = True
                if "$" in name.group("module"):
                    opaque_file = True
                    continue
                relative = name.group("module").replace("/", ".")
                module = None if relative == "__main__" else "." + relative
                launches.append((match, module, filename))
            unsupported_file = (not recognized_file
                                and (UNSUPPORTED_FILE_INVOKER.search(line) is not None
                                     or OPAQUE_FILE_INVOKER.search(line) is not None))
            if opaque_file or unsupported_file:
                rows.append({"path": str(path.relative_to(root)), "line": number,
                             "command": "(constructed file)", "category": "unknown", "handoff": False,
                             "reason": "replace opaque or unsupported checker file expressions with audited launches",
                             "error": "Python file invocation needs explicit execution/query classification"})
                continue
            if not launches:
                continue
            if len(launches) > 1:
                rows.append({"path": str(path.relative_to(root)), "line": number,
                             "command": "multiple", "category": "unknown", "handoff": False,
                             "reason": "separate launch statements before classifying",
                             "error": "multiple module launches on one line require explicit classification"})
                continue
            found, module, file_token = launches[0]
            command = found.group("command")
            statement = line
            if command is None and "lib.cicd)" in line:
                start = text.rfind("CPP_RUN=(", 0, text.find(line))
                assert start >= 0, f"{path}:{number}: unclassified dispatcher"
                statement = text[start:text.find(line) + len(line)]
                command = "dispatcher"
            lexer = shlex.shlex(statement, posix=True, punctuation_chars=";&|")
            lexer.whitespace_split = True
            needs_tokens = ("uv run" in statement or file_token is not None or module == ".bootstrap"
                            or "cpp-python.sh" in statement)
            tokens = list(lexer) if needs_tokens else []
            # A preceding command's env is unrelated to this module launch.
            # Bind the matched module to its own shell simple-command segment.
            module_tokens = [i for i, token in enumerate(tokens)
                             if token.startswith("lib.cicd") or (file_token is not None and token == file_token)]
            if module_tokens:
                launch = module_tokens[-1]
                boundaries = [i for i, token in enumerate(tokens[:launch])
                              if token and set(token) <= set(";&|")]
                if boundaries:
                    tokens = tokens[boundaries[-1] + 1:]
            uv = "uv" in tokens and "run" in tokens
            handed = file_token is None and through_launcher(tokens, statement)
            if uv:
                prefix = tokens[:tokens.index("uv")]
                environments = [i for i, token in enumerate(prefix) if token == "env" or token.endswith("(env")]
                if environments:
                    terminal = file_token if file_token is not None else "-m"
                    safe_path = (
                        terminal in tokens
                        and tokens.index(terminal) > tokens.index("uv")
                        and tokens[tokens.index(terminal) - 1] == "-P"
                    )
                    handed = (
                        _isolated_env_handoff(prefix, environments[-1], safe_path)
                        and direct_uv_python(tokens, file_token)
                    )
            reason = "record/generation or fixed CPP probes; no target-configured step"
            category = "ii"
            error = ""
            if command is None and re.match(r"\s+[\"']?\$", line[found.end():]):
                error = "variable-built subcommand needs explicit execution/query classification"
            elif module:
                if module == ".bootstrap" and command == "check":
                    category = "i"
                    reason = "standalone original-PATH wrapper, no CPP uv activation"
                    if uv:
                        error = "bootstrap activation needs explicit policy review"
                    else:
                        terminal = file_token if file_token is not None else "lib.cicd.bootstrap"
                        prefix = tokens[:tokens.index(terminal)]
                        if any(token.startswith("PATH=") for token in prefix):
                            error = "bootstrap PATH assignment needs explicit policy review"
                elif module == ".bootstrap" and command == "list":
                    reason = "lists configuration only"
                else:
                    error = "unknown lib.cicd submodule"
            elif command in TARGET:
                category = "i"
                reason = "PATH handoff before target execution/query boundary"
                if not handed:
                    error = "target execution/query launcher lacks exact PATH handoff"
            elif command is None:
                reason = "reference to module/import root, no dispatched subcommand"
            elif command not in OTHER:
                error = "unknown subcommand needs execution/query classification"
            prior = earlier_command_block(path, text, number) + "\n" + earlier_piece + line[:found.start()]
            if command is not None and path.suffix != ".py" and PATH_CHANGE.search(prior):
                category = "unknown"
                reason = "preceding PATH mutation makes caller PATH policy unsupported"
                error = "preceding PATH assignment/export needs explicit policy review"
            rows.append({"path": str(path.relative_to(root)), "line": number,
                         "command": ((module or "") + " " + (command or "(reference)")).strip(),
                         "category": category, "handoff": handed, "reason": reason, "error": error})
    return rows


def complete_inventory(root: Path) -> list[dict[str, object]]:
    return inventory(root, complete=True)


def test_all_target_launchers_have_captured_path_policy() -> None:
    rows = complete_inventory(ROOT)
    assert len(rows) >= 40, "the inventory must not pass after scanning no source population"
    # #1811 routes delegated templates through the audited wrapper, so this
    # root legitimately has no direct launch. It remains in SCAN_ROOTS; the
    # committed bad/good probes below exercise every root independently.
    required = (".claude/commands", "scripts", ".claude/skills")
    assert all(any(str(row["path"]).startswith(folder + "/") for row in rows) for folder in required)
    failures = [row for row in rows if row["error"]]
    assert not failures, failures


@pytest.mark.parametrize("folder", (".claude/commands", "templates", "scripts", ".claude/skills", "codex/skills"))
def test_committed_missing_handoff_case_is_red_and_repaired_case_is_green(tmp_path: Path, folder: str) -> None:
    fixture = ROOT / "tests/fixtures/cicd_launch_handoff"
    source = tmp_path / folder / "owned.md"
    source.parent.mkdir(parents=True)
    source.write_text((fixture / "bad-missing.md").read_text())
    bad = inventory(tmp_path)
    assert len(bad) == 1 and "lacks exact PATH handoff" in str(bad[0]["error"])
    source.write_text((fixture / "good.md").read_text())
    good = inventory(tmp_path)
    assert len(good) == 1 and not good[0]["error"]
    source.write_text((fixture / "bad-unclassified.md").read_text())
    unknown = inventory(tmp_path)
    assert len(unknown) == 1 and "unknown subcommand" in str(unknown[0]["error"])


@pytest.mark.parametrize("mode,expected", [
    line.split() for line in (ROOT / "tests/fixtures/cicd_launch_handoff/root-populations.tsv").read_text().splitlines()
    if line and not line.startswith("#")
])
def test_complete_inventory_distinguishes_empty_and_unavailable_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, expected: str,
) -> None:
    # Independent literal roots: dropping one from SCAN_ROOTS must not drop
    # its negative case too. All neighbors carry a known-good direct launch.
    for folder in (".claude/commands", "templates", "scripts", ".claude/skills", "codex/skills"):
        target = tmp_path / folder
        target.mkdir(parents=True, exist_ok=True)
        if folder != "templates":
            for number in range(10):
                target.joinpath(f"owned-{number}.md").write_text(
                    (ROOT / "tests/fixtures/cicd_launch_handoff/good.md").read_text())
    template = tmp_path / "templates"
    baseline = inventory(tmp_path)
    assert len(baseline) == 40 and not any(row["error"] for row in baseline), "precondition: populated good neighbors"
    document = tmp_path / "docs/measurements/runner-target-path-1801.md"
    document.parent.mkdir(parents=True)
    document.write_text(INVENTORY_BEGIN + "\n" + render_inventory(baseline) + "\n" + INVENTORY_END)
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    if mode == "missing":
        template.rmdir()
        assert not template.exists(), "precondition: templates root absent"
        assert len(inventory(tmp_path)) == 40, "the old sparse scan cannot distinguish the missing root"
    elif mode == "unreadable":
        template.chmod(0)
        assert template.stat().st_mode & 0o777 == 0, "precondition: no directory access bits"
        try:
            with os.scandir(template) as entries:
                list(entries)
        except PermissionError:
            pass
        else:
            # Privileged test users can bypass mode bits. Inject the same
            # directory-read failure at the API both scanners consume.
            original = os.scandir

            def denied(path):
                if isinstance(path, (str, bytes, os.PathLike)) and Path(os.fsdecode(path)) == template:
                    raise PermissionError("owned templates directory is unreadable")
                return original(path)

            monkeypatch.setattr(os, "scandir", denied)
        with pytest.raises(PermissionError):
            with os.scandir(template) as entries:
                list(entries)
    else:
        assert mode == "empty" and list(template.iterdir()) == [], "precondition: existing empty root"
    try:
        if expected == "unavailable":
            with pytest.raises(ValueError, match="unavailable scan root: templates"):
                complete_inventory(tmp_path)
            with pytest.raises(ValueError, match="unavailable scan root: templates"):
                test_all_target_launchers_have_captured_path_policy()
            with pytest.raises(ValueError, match="unavailable scan root: templates"):
                assert_committed_inventory_matches(tmp_path)
        else:
            assert expected == "ok"
            rows = complete_inventory(tmp_path)
            assert len(rows) == 40 and not any(row["error"] for row in rows)
            assert not any(str(row["path"]).startswith("templates/") for row in rows)
            test_all_target_launchers_have_captured_path_policy()
            assert_committed_inventory_matches(tmp_path)
    finally:
        if template.exists():
            template.chmod(0o700)


def test_metadata_mentions_and_multiple_commands_are_not_a_handoff(tmp_path: Path) -> None:
    fixture = ROOT / "tests/fixtures/cicd_launch_handoff"
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    for name in ("bad-metadata-echo.md", "bad-multiple.md"):
        source.write_text((fixture / name).read_text())
        rows = inventory(tmp_path)
        assert rows and any(row["error"] for row in rows), name


INVENTORY_BEGIN = "<!-- launch-inventory:begin -->"
INVENTORY_END = "<!-- launch-inventory:end -->"


def render_inventory(rows: list[dict[str, object]]) -> str:
    lines = ["| Source | Subcommand | Class | Policy | Basis |",
             "| --- | --- | --- | --- | --- |"]
    for row in rows:
        policy = "captured" if row["handoff"] else "direct/no prepend" if row["category"] == "i" else "not required"
        lines.append(f"| `{row['path']}` | `{row['command']}` | "
                     f"{row['category']} | {policy} | {row['reason']} |")
    return "\n".join(lines)


def assert_committed_inventory_matches(root: Path, scan=complete_inventory) -> None:
    document = (root / "docs/measurements/runner-target-path-1801.md").read_text()
    recorded = document.split(INVENTORY_BEGIN, 1)[1].split(INVENTORY_END, 1)[0].strip()
    assert recorded == render_inventory(scan(root)), (
        "regenerate Codex mirrors and update the explicit launch inventory after source changes")


def test_committed_inventory_matches_the_actual_source_and_generated_population() -> None:
    assert_committed_inventory_matches(ROOT)


def test_unrecorded_direct_file_launch_is_not_invisible() -> None:
    fixture = ROOT / "tests/fixtures/cicd_launch_handoff/direct-file-inventory"
    case = fixture / "bad-extra-direct-file"
    source = (case / ".claude/commands/owned.md").read_text()
    assert 'python3 "$CPP_ROOT/lib/cicd/bootstrap.py" check' in source, "construct an extra direct-file launch"
    rows = inventory(case)
    assert len(rows) == 2, "the direct-file launch must be visible alongside the original module launch"
    with pytest.raises(AssertionError):
        assert_committed_inventory_matches(case, inventory)


def test_unchanged_scanner_anchor_misses_extra_direct_file_and_agrees_on_good() -> None:
    fixture = ROOT / "tests/fixtures/cicd_launch_handoff/direct-file-inventory"
    path = fixture / "anchors/5609227b-module-only.py"
    provenance = json.loads((fixture / "anchors/provenance.txt").read_text())
    assert hashlib.sha256(path.read_bytes()).hexdigest() == provenance["sha256"]
    spec = importlib.util.spec_from_file_location("module_only_inventory", path)
    assert spec and spec.loader
    anchor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(anchor)
    for name in ["bad-extra-direct-file", "good-module-only"]:
        case = fixture / name
        assert_committed_inventory_matches(case, anchor.inventory)
    good = fixture / "good-module-only"
    assert_committed_inventory_matches(good, inventory)


def test_recording_the_extra_file_launch_repairs_the_inventory(tmp_path: Path) -> None:
    source = ROOT / "tests/fixtures/cicd_launch_handoff/direct-file-inventory/bad-extra-direct-file"
    import shutil
    shutil.copytree(source, tmp_path / "repo")
    case = tmp_path / "repo"
    with pytest.raises(AssertionError):
        assert_committed_inventory_matches(case, inventory)
    document = case / "docs/measurements/runner-target-path-1801.md"
    document.write_text(INVENTORY_BEGIN + "\n" + render_inventory(inventory(case)) + "\n" + INVENTORY_END)
    assert_committed_inventory_matches(case, inventory)


@pytest.mark.parametrize("line,command,category", [
    ('python3 "$CPP_ROOT/lib/cicd/bootstrap.py" list', ".bootstrap list", "ii"),
    ('python3 lib/cicd/bootstrap.py check', ".bootstrap check", "i"),
    ('"/tmp/owned venv/bin/python3" "/tmp/CPP checkout/lib/cicd/bootstrap.py" check', ".bootstrap check", "i"),
    ('"$CPP_RUNNER_PYTHON" "$ROOT/lib/cicd/bootstrap.py" check', ".bootstrap check", "i"),
    ('python3 -S "$ROOT/lib/cicd/bootstrap.py" check', ".bootstrap check", "i"),
])
def test_direct_file_bootstrap_uses_existing_classification(
    tmp_path: Path, line: str, command: str, category: str,
) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text(line + "\n")
    rows = inventory(tmp_path)
    assert len(rows) == 1 and not rows[0]["error"]
    assert rows[0]["command"] == command and rows[0]["category"] == category
    assert rows[0]["handoff"] is False


@pytest.mark.parametrize("line", [
    'python3 "$ROOT/lib/cicd/${MODULE}.py" check',
    'python3 "$ROOT/lib/cicd/bootstrap.py" "$COMMAND"',
    'python3 "$ROOT/lib/cicd/unclassified.py" check',
    'python3 "$ROOT/lib/cicd/nested/unclassified.py" check',
    'python3 -X dev "$ROOT/lib/cicd/bootstrap.py" check',
    '"$P" "$ROOT/lib/cicd/bootstrap.py" check',
    'uv run python "$ROOT/lib/cicd/bootstrap.py" check',
])
def test_unclassified_or_activated_file_launch_is_not_clean(tmp_path: Path, line: str) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text(line + "\n")
    rows = inventory(tmp_path)
    assert rows and any(row["error"] for row in rows)


def test_file_main_handoff_still_belongs_to_its_own_simple_command(tmp_path: Path) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    prefix = 'env CPP_RUNNER_TARGET_PATH="${PATH-}" CPP_RUNNER_TARGET_PATH_PRESENT="${PATH+x}" '
    launch = 'uv run --project "$ROOT" python "$ROOT/lib/cicd/__main__.py" run'
    source.write_text(prefix + launch + "\n")
    good = inventory(tmp_path)
    assert len(good) == 1 and good[0]["handoff"] and not good[0]["error"]
    source.write_text(prefix + 'echo metadata; ' + launch + "\n")
    bad = inventory(tmp_path)
    assert len(bad) == 1 and not bad[0]["handoff"] and bad[0]["error"]


def test_a_file_existence_probe_is_not_a_direct_launch(tmp_path: Path) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text('if [ -n "$CPP_DIR" ] && [ -f "$CPP_DIR/lib/cicd/__init__.py" ]; then\n')
    assert inventory(tmp_path) == []
    source.write_text(source.read_text() + 'python3 "$CPP_DIR/lib/cicd/bootstrap.py" list\n')
    rows = inventory(tmp_path)
    assert len(rows) == 1 and rows[0]["command"] == ".bootstrap list"


@pytest.mark.parametrize("name", ["bad-split.md", "bad-variable.md", "bad-variable-command.md"])
def test_split_and_constructed_module_launches_cannot_evade_inventory(tmp_path: Path, name: str) -> None:
    fixture = ROOT / "tests/fixtures/cicd_launch_handoff"
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    statement = (fixture / name).read_text()
    assert "uv run" in statement and "-m" in statement
    source.write_text(statement)
    rows = inventory(tmp_path)
    assert rows and any(row["error"] for row in rows), name
    source.write_text((fixture / "good-split.md").read_text())
    rows = inventory(tmp_path)
    assert len(rows) == 1 and not rows[0]["error"]


def test_inventory_identity_survives_unrelated_line_shifts(tmp_path: Path) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    statement = (ROOT / "tests/fixtures/cicd_launch_handoff/good.md").read_text()
    source.write_text(statement)
    before = inventory(tmp_path)
    source.write_text("An unrelated introductory paragraph.\n\n" + statement)
    after = inventory(tmp_path)
    assert before[0]["line"] != after[0]["line"]
    assert render_inventory(before) == render_inventory(after)
    source.write_text(statement + statement)
    assert render_inventory(inventory(tmp_path)) != render_inventory(before)


@pytest.mark.parametrize("separator", [";", "&&", "||", "|"])
def test_handoff_belongs_to_the_module_launch_command(tmp_path: Path, separator: str) -> None:
    fixture = ROOT / "tests/fixtures/cicd_launch_handoff"
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text((fixture / "bad-earlier-uv.md").read_text().replace(";", separator))
    bad = inventory(tmp_path)
    assert len(bad) == 1 and bad[0]["error"]
    source.write_text((fixture / "good-earlier-uv.md").read_text().replace(";", separator))
    good = inventory(tmp_path)
    assert len(good) == 1 and not good[0]["error"]


@pytest.mark.parametrize("name", ["bad-inner-env.md", "bad-outer-env-unset.md", "bad-overwritten-record.md"])
def test_environment_wrappers_cannot_strip_or_replace_captured_policy(tmp_path: Path, name: str) -> None:
    fixture = ROOT / "tests/fixtures/cicd_launch_handoff"
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    statement = (fixture / name).read_text()
    assert "CPP_RUNNER_TARGET_PATH=${PATH-}" in statement and "uv run" in statement
    source.write_text(statement)
    bad = inventory(tmp_path)
    assert len(bad) == 1 and bad[0]["error"]
    source.write_text((fixture / "good.md").read_text())
    good = inventory(tmp_path)
    assert len(good) == 1 and not good[0]["error"]


@pytest.mark.parametrize("name", ["bad-hidden-second-file.md", "bad-file-path-prefix.md"])
def test_reviewed_direct_file_false_negatives_are_rejected(tmp_path: Path, name: str) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text((ROOT / "tests/fixtures/cicd_launch_handoff" / name).read_text())
    rows = inventory(tmp_path)
    assert rows and any(row["error"] for row in rows), rows


@pytest.mark.parametrize("separator", [";", "&&", "||", "|", "\n"])
@pytest.mark.parametrize("second", ['"$P"', 'python3 -X dev'])
def test_second_unsupported_file_launch_is_never_hidden(tmp_path: Path, separator: str, second: str) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text('python3 lib/cicd/bootstrap.py list ' + separator + ' ' + second
                      + ' lib/cicd/bootstrap.py check\n')
    rows = inventory(tmp_path)
    assert len(rows) == 2 and rows[1]["error"], rows


@pytest.mark.parametrize("prefix", ['PATH="/x:$PATH" ', 'env PATH="/x:$PATH" '])
def test_file_bootstrap_path_assignment_is_not_caller_path(tmp_path: Path, prefix: str) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text(prefix + 'python3 lib/cicd/bootstrap.py check\n')
    rows = inventory(tmp_path)
    assert len(rows) == 1 and rows[0]["error"], rows


def test_separate_known_file_launches_and_quoted_separators_are_classified(tmp_path: Path) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text('python3 -m lib.cicd.bootstrap list; '
                      'python3 "/tmp/quoted;&|path/lib/cicd/bootstrap.py" check\n')
    rows = inventory(tmp_path)
    assert len(rows) == 2 and all(not row["error"] for row in rows), rows


@pytest.mark.parametrize("prefix", ['PATH="/x:$PATH" ', 'env PATH="/x:$PATH" '])
def test_module_bootstrap_path_assignment_is_not_caller_path(tmp_path: Path, prefix: str) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text(prefix + 'python3 -m lib.cicd.bootstrap check\n')
    rows = inventory(tmp_path)
    assert len(rows) == 1 and rows[0]["error"], rows


@pytest.mark.parametrize("name", [
    "bad-persistent-file-path.md", "bad-persistent-file-export.md",
    "bad-persistent-file-append.md", "bad-persistent-module-path.md",
])
def test_persistent_path_changes_refuse_later_launches(tmp_path: Path, name: str) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text((ROOT / "tests/fixtures/cicd_launch_handoff" / name).read_text())
    rows = inventory(tmp_path)
    assert rows and any(row["error"] for row in rows), rows


@pytest.mark.parametrize("name,suffix", [
    ("good-path-before-reference.md", ".md"), ("good-python-path-text.py", ".py"),
])
def test_path_refusal_exempts_references_and_python_source(tmp_path: Path, name: str, suffix: str) -> None:
    source = tmp_path / ("scripts/owned" + suffix)
    source.parent.mkdir(parents=True)
    source.write_text((ROOT / "tests/fixtures/cicd_launch_handoff" / name).read_text())
    rows = inventory(tmp_path)
    assert len(rows) == 1 and not rows[0]["error"], rows


@pytest.mark.parametrize("assignment", ["export PATH", "declare -x PATH", "readonly -x PATH", "PATH+=:/x"])
@pytest.mark.parametrize("suffix", [".md", ".sh", ".bash"])
def test_prior_shell_path_declarations_are_unsupported(tmp_path: Path, assignment: str, suffix: str) -> None:
    source = tmp_path / ("scripts/owned" + suffix)
    source.parent.mkdir(parents=True)
    body = assignment + "\npython3 lib/cicd/bootstrap.py check\n"
    source.write_text("```bash\n" + body + "```\n" if suffix == ".md" else body)
    rows = inventory(tmp_path)
    assert len(rows) == 1 and rows[0]["error"], rows


def test_prior_path_in_another_markdown_fence_is_unrelated(tmp_path: Path) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    source.write_text('```sh\nPATH=/tmp/prepend:$PATH\n```\n'
                      '```sh\npython3 lib/cicd/bootstrap.py check\n```\n')
    rows = inventory(tmp_path)
    assert len(rows) == 1 and not rows[0]["error"], rows


@pytest.mark.parametrize("language", ["", "console", "zsh", "unknown-shell"])
def test_unlabelled_or_unknown_fence_keeps_path_state(tmp_path: Path, language: str) -> None:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True)
    fixture = ROOT / "tests/fixtures/cicd_launch_handoff/bad-unlabelled-path-fence.md"
    source.write_text(fixture.read_text().replace("```\n", "```" + language + "\n", 1))
    rows = inventory(tmp_path)
    assert len(rows) == 1 and rows[0]["error"], rows


def test_exact_isolated_cpp_launcher_is_accepted(tmp_path: Path) -> None:
    source = tmp_path / "scripts/owned.sh"
    source.parent.mkdir(parents=True)
    source.write_text(
        'CPP_RUN=(env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT\n'
        '    -u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME\n'
        '    "CPP_RUNNER_TARGET_PATH=${PATH-}"\n'
        '    "CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}"\n'
        '    "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}"\n'
        '    "CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT=${UV_PROJECT_ENVIRONMENT+x}"\n'
        '    "PYTHONPATH=$CPP_DIR"\n'
        '    uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" python -P -m lib.cicd)\n'
    )
    rows = inventory(tmp_path)
    assert len(rows) == 1 and rows[0]["handoff"] and not rows[0]["error"], rows


@pytest.mark.parametrize("label,mutated", [
    (
        "unset-PATH",
        'env -u PATH "CPP_RUNNER_TARGET_PATH=${PATH-}" "CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" '
        '"PYTHONPATH=$CPP_DIR" uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
        'python -P -m lib.cicd run --plan finish',
    ),
    (
        "unset-UV_PYTHON",
        'env -u UV_PYTHON "CPP_RUNNER_TARGET_PATH=${PATH-}" "CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" '
        '"PYTHONPATH=$CPP_DIR" uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
        'python -P -m lib.cicd run --plan finish',
    ),
    (
        "duplicate-unset",
        'env -u VIRTUAL_ENV -u VIRTUAL_ENV "CPP_RUNNER_TARGET_PATH=${PATH-}" '
        '"CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" "PYTHONPATH=$CPP_DIR" '
        'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
        'python -P -m lib.cicd run --plan finish',
    ),
    (
        "trailing-colon-PYTHONPATH",
        'env -u UV_PROJECT_ENVIRONMENT "CPP_RUNNER_TARGET_PATH=${PATH-}" '
        '"CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" "PYTHONPATH=$CPP_DIR:" '
        'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
        'python -P -m lib.cicd run --plan finish',
    ),
    (
        "concatenated-PYTHONPATH",
        'env -u UV_PROJECT_ENVIRONMENT "CPP_RUNNER_TARGET_PATH=${PATH-}" '
        '"CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" "PYTHONPATH=$CPP_DIR:${PYTHONPATH:-}" '
        'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
        'python -P -m lib.cicd run --plan finish',
    ),
    (
        "pre-env-trailing-colon-PYTHONPATH",
        'PYTHONPATH="$CPP_DIR:" env -u UV_PROJECT_ENVIRONMENT "CPP_RUNNER_TARGET_PATH=${PATH-}" '
        '"CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" '
        'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
        'python -P -m lib.cicd run --plan finish',
    ),
    (
        "python-flag-I",
        'env -u UV_PROJECT_ENVIRONMENT "CPP_RUNNER_TARGET_PATH=${PATH-}" '
        '"CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" "PYTHONPATH=$CPP_DIR" '
        'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
        'python -I -m lib.cicd run --plan finish',
    ),
    (
        "python-flag-X",
        'env -u UV_PROJECT_ENVIRONMENT "CPP_RUNNER_TARGET_PATH=${PATH-}" '
        '"CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" "PYTHONPATH=$CPP_DIR" '
        'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
        'python -X dev -m lib.cicd run --plan finish',
    ),
    (
        "duplicate-P",
        'env -u UV_PROJECT_ENVIRONMENT "CPP_RUNNER_TARGET_PATH=${PATH-}" '
        '"CPP_RUNNER_TARGET_PATH_PRESENT=${PATH+x}" "PYTHONPATH=$CPP_DIR" '
        'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" '
        'python -P -P -m lib.cicd run --plan finish',
    ),
])
def test_isolated_launcher_rejects_unauthorized_unsets_pythonpath_and_flags(
    tmp_path: Path, label: str, mutated: str,
) -> None:
    source = tmp_path / "scripts/owned.sh"
    source.parent.mkdir(parents=True)
    source.write_text(mutated + "\n")
    rows = inventory(tmp_path)
    assert len(rows) == 1 and not rows[0]["handoff"] and rows[0]["error"], (label, rows)


# --- Launches through CPP's launcher (scripts/cpp-python.sh, #2233 / #2208) ------


def _launch_rows(tmp_path: Path, line: str) -> list[dict[str, object]]:
    source = tmp_path / ".claude/commands/owned.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("```bash\n" + line + "\n```\n")
    return inventory(tmp_path)


@pytest.mark.parametrize("line", [
    '"$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd run --plan deploy',
    # the same launch as inline code in a sentence (cicd/init.md)
    'Then run `"$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd run --plan deploy` to finish.',
    '"${CPP_DIR}/scripts/cpp-python.sh" -m lib.cicd verify --baseline',
    '"$CPP_DIR/scripts/cpp-python.sh" --uv-python 3.11 -m lib.cicd verify',
    '"$CPP_DIR/scripts/cpp-python.sh" --uv-python 3.11 --uv-env "$RUNTIME/venv" -m lib.cicd check',
    'UV_LOCKED=1 "$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd health --summary',
    'VERDICT=$( "$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd verify --summary 2>/dev/null | head -1 )',
    'OUT=$("$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd smoke --summary)',
])
def test_a_target_launch_through_the_launcher_is_credited(tmp_path: Path, line: str) -> None:
    """The launcher always passes the handoffs, so its line need not spell them."""
    rows = _launch_rows(tmp_path, line)
    assert len(rows) == 1 and rows[0]["category"] == "i", rows
    assert rows[0]["handoff"] is True and rows[0]["error"] == "", rows


@pytest.mark.parametrize("line", [
    # a path that merely looks like the launcher
    '"$CPP_DIR/scripts/not-cpp-python.sh" -m lib.cicd run --plan deploy',
    'Then run `python3 -m lib.cicd run --plan deploy` to finish.',
    "Then run `'$CPP_DIR/scripts/cpp-python.sh' -m lib.cicd run --plan deploy` to finish.",
    '"$CPP_DIR/script/cpp-python.sh" -m lib.cicd run --plan deploy',
    '"$PWD/scripts/cpp-python.sh" -m lib.cicd run --plan deploy',
    './scripts/cpp-python.sh -m lib.cicd run --plan deploy',
    # a foreign word between the launcher and -m
    '"$CPP_DIR/scripts/cpp-python.sh" --bogus -m lib.cicd run --plan deploy',
    '"$CPP_DIR/scripts/cpp-python.sh" python -m lib.cicd run --plan deploy',
    '"$CPP_DIR/scripts/cpp-python.sh" --uv-python -m lib.cicd run --plan deploy',
    # the launcher is not the command being run
    'echo "$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd run --plan deploy',
    'env PATH=/tmp "$CPP_DIR/scripts/cpp-python.sh" -m lib.cicd run --plan deploy',
    # combinations the launcher itself refuses
    '"$CPP_DIR/scripts/cpp-python.sh" --existing-env --system -m lib.cicd run --plan deploy',
    '"$CPP_DIR/scripts/cpp-python.sh" --existing-env --uv-python 3.11 -m lib.cicd run --plan deploy',
    '"$CPP_DIR/scripts/cpp-python.sh" --system --uv-env "$R/venv" -m lib.cicd run --plan deploy',
    # single quotes: the shell never expands $CPP_DIR, so this is not the launcher
    "'$CPP_DIR/scripts/cpp-python.sh' -m lib.cicd run --plan deploy",
    "'$CPP_DIR'/scripts/cpp-python.sh -m lib.cicd run --plan deploy",
    "\\$CPP_DIR/scripts/cpp-python.sh -m lib.cicd run --plan deploy",
    # an expanding copy elsewhere in the statement does not vouch for a literal command word
    "NOTE=\"$CPP_DIR/scripts/cpp-python.sh\" '$CPP_DIR/scripts/cpp-python.sh' -m lib.cicd run --plan deploy",
    "\"\\$CPP_DIR/scripts/cpp-python.sh\" -m lib.cicd run --plan deploy",
])
def test_a_launcher_lookalike_or_a_foreign_option_is_not_credited(tmp_path: Path, line: str) -> None:
    rows = _launch_rows(tmp_path, line)
    assert len(rows) == 1, rows
    assert rows[0]["handoff"] is False
    # Refused either as an uncredited target launch, or - for the wrapper that also rewrites
    # PATH - for that stricter reason. Never clean.
    assert rows[0]["error"] in {
        "target execution/query launcher lacks exact PATH handoff",
        "preceding PATH assignment/export needs explicit policy review",
    }, rows
