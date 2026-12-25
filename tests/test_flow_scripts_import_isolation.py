"""Consumer import-isolation tests and repo-wide scripts/ scan (issue #2245).

Three flow shell helpers (`scripts/flow-ci-status.sh`, `scripts/flow-pr-watch.sh`,
and `scripts/gh-pr-merge.sh`) dispatch from the caller's working directory into
CPP's `lib.cicd.flow` via two Python interpreter hops:
  1. Hop 1: `python3 -I -S - ... <<'PYCODE'` resolves the CPP root with both
     isolated mode (`-I`) and site initialization disabled (`-S`) so a consumer
     virtual environment first on `PATH` cannot execute editable `.pth` files or
     `sitecustomize.py` before CPP dispatch.
  2. Hop 2: `os.execv(str(runtime), [str(runtime), "-I", "-c", code, str(root), ...])`
     re-execs CPP's `.venv/bin/python` with `-I` (and without `-S`, so CPP's own
     `.venv/lib/python*/site-packages` loads PyYAML cleanly). On a no-`.venv`
     fallback, `-I -S` stays active (no site-packages loaded from ambient or
     consumer interpreters; canonical JSON-subset `.claude/cicd.yml` works via
     stdlib alone).

Why `-I -S` on Hop 1 and `-I` on Hop 2 (rather than `-P` plus pinned `PYTHONPATH`):
  - `-I` (Python 3.4+) and `-S` (all Python 3) work on hosts whose ambient
    `python3` lacks Python 3.11's `-P`, so Hop 1 can locate CPP's `.venv/bin/python`
    and stays isolated on any no-`.venv` fallback.
  - `-I` omits CWD/script-dir from `sys.path`, omits user site-packages (`-s`),
    and ignores all `PYTHON*` environment variables (`-E`: `PYTHONPATH`,
    `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONHOME`). Note that `PYTHONSTARTUP`
    is interactive-only and is included defensively alongside active controls.
  - `-S` on Hop 1 additionally blocks `site.py` (`.pth` execution and
    `sitecustomize.py`) when the ambient `python3` comes from a consumer venv.

Also covers defense-in-depth refusal in `scripts/flow-finish-gate.sh` when
`CPP_DIR` contains a colon (`:`), plus a unit measurement of the Python `-P`
trailing-colon `PYTHONPATH` hazard itself.

What the repo-wide `scripts/` scan covers and what it does NOT cover:
  - Covered: every non-`.py` file under `scripts/` (recursively) that invokes
    Python via `-`, `-c` (single- or multi-line), or `-m` (including executable
    `$(...)` command substitutions, heredocs inside `$(...)`, and nested
    second-hop `os.execv*` calls parsed with `ast`) and imports `lib.` without
    isolation (`-I`, `-P` paired with `-E` or a same-invocation colon-guarded
    pinned `PYTHONPATH`, or `cd` into the CPP root with pinned `PYTHONPATH`).
    Exemptions are keyed by `(rel_path, normalized_signature)` so additional
    unsafe launches in an exempt file fail immediately and stale exemptions fail.
  - NOT covered: dynamically assembled Python command lines constructed from
    shell variables at runtime, direct script-file invocations
    (`python3 path/to/script.py`, which put the script's own directory rather
    than CWD at `sys.path[0]`), files outside `scripts/`, and `.claude/commands/**`
    (covered separately by `tests/test_command_launcher_doc_scan.py`).
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.gh_pr_merge_fixture import _run as merge_run_script
from tests.test_flow_ci_status import SHA as TEST_SHA
from tests.test_flow_ci_status import _gha_gh, _gha_run
from tests.test_gh_pr_merge import _calls as merge_calls
from tests.test_gh_pr_merge import _linked_worktree as merge_linked_worktree
from tests.test_gh_pr_merge import _make_stubs as merge_make_stubs
from tests.test_gh_pr_merge import _run as merge_run

ROOT = Path(__file__).resolve().parents[1]
FLOW_CI_STATUS = ROOT / "scripts" / "flow-ci-status.sh"
FLOW_PR_WATCH = ROOT / "scripts" / "flow-pr-watch.sh"
GH_PR_MERGE = ROOT / "scripts" / "gh-pr-merge.sh"
FLOW_FINISH_GATE = ROOT / "scripts" / "flow-finish-gate.sh"

requires_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash")
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="requires git")

#: Pre-existing out-of-lane `(rel_path, normalized_signature)` exemptions under
#: `scripts/`. `#2245` is fenced out of `scripts/cpp-memory` (fixed by `#2223`);
#: whichever PR merges second removes this entry. Any extra unsafe launch in
#: `scripts/cpp-memory` fails immediately, and fixing the original signature
#: fails the stale-exemption assertion.
KNOWN_OUT_OF_LANE_EXEMPTIONS: frozenset[tuple[str, str]] = frozenset({
    ("scripts/cpp-memory", "python -m lib.cpp_memory"),
})

_NON_CODE_SUFFIXES = frozenset({".py", ".json", ".md", ".txt", ".yml", ".yaml", ".toml", ".sha256"})

_PY_TOKEN = (
    r"""(?:(?:"?(?:\$\{[A-Za-z_][A-Za-z0-9_]*PYTHON[A-Za-z0-9_]*\}"?"""
    r"""|\$[A-Za-z_][A-Za-z0-9_]*PYTHON[A-Za-z0-9_]*"?)"""
    r"""|"?\$py"?|"?\$\{py\}"?"""
    r"""|(?<![\w.-])python(?:[0-9]+(?:\.[0-9]+)*)?))"""
)
_PY_INVOCATION_RE = re.compile(
    rf"""(?P<prefix>[^\n]*?)(?P<py>{_PY_TOKEN})"""
    r"""(?P<args>(?:\s+(?:-[A-Za-z]+|-(?:[XW])\s+\S+))*)\s+(?P<mode>-(?:[A-Za-z]*[cm]\b|\s|$))"""
)
_LIB_IMPORT_RE = re.compile(
    r"""(?:\bfrom\s+lib(?:\.[A-Za-z_][A-Za-z0-9_]*)*\s+import\b"""
    r"""|\bimport\s+(?:[\w.]+\s*,\s*)*lib(?:\.[A-Za-z_][A-Za-z0-9_]*)*\b)"""
)
_HEREDOC_DELIM_RE = re.compile(
    r"""^\s*(?:'([A-Za-z_][A-Za-z0-9_]*)'|"([A-Za-z_][A-Za-z0-9_]*)"|([A-Za-z_][A-Za-z0-9_]*))"""
)
_PINNED_PYTHONPATH_RE = re.compile(
    r"""\bPYTHONPATH\s*=\s*["']?(?:\$\{?(?P<var>CPP_DIR|cppl_root|REPO_ROOT|root)\}?)["']?(?:\s|$|["'])"""
)
_CD_CPP_ROOT_RE = re.compile(
    r"""\bcd\s+(?:--\s+)?["']?\$\{?(?P<var>root|CPP_DIR|REPO_ROOT|cppl_root)\}?["']?\s*&&"""
)
_NON_PYTHON_EXEC_NAMES = frozenset({"sh", "bash", "dash", "zsh", "env", "/bin/sh", "/bin/bash", "/usr/bin/env"})


def _find_unquoted_heredoc_delim(line: str) -> str | None:
    """Find a shell `<<DELIM` / `<<-'DELIM'` outside quotes, descending into `$(...)`."""
    # Track a stack of quote contexts: ('"', paren_depth) or ('$(', paren_depth)
    in_single = False
    dq_stack: list[str] = []  # '"' for double-quote, '$(' for command substitution
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        top = dq_stack[-1] if dq_stack else None
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            continue
        if top == '"':
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "$" and i + 1 < n and line[i + 1] == "(":
                dq_stack.append("$(")
                i += 2
                continue
            if ch == '"':
                dq_stack.pop()
            i += 1
            continue
        # Outside quotes (top is None or '$(')
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "#" and top is None:
            break
        if ch == "'":
            in_single = True
            i += 1
            continue
        if ch == '"':
            dq_stack.append('"')
            i += 1
            continue
        if ch == "$" and i + 1 < n and line[i + 1] == "(":
            dq_stack.append("$(")
            i += 2
            continue
        if ch == ")" and top == "$(":
            dq_stack.pop()
            i += 1
            continue
        if ch == "<" and i + 1 < n and line[i + 1] == "<":
            if (i > 0 and line[i - 1] == "<") or (i + 2 < n and line[i + 2] == "<"):
                while i < n and line[i] == "<":
                    i += 1
                continue
            rest_idx = i + 2
            if rest_idx < n and line[rest_idx] == "-":
                rest_idx += 1
            m = _HEREDOC_DELIM_RE.match(line[rest_idx:])
            if m:
                return m.group(1) or m.group(2) or m.group(3)
            i = rest_idx
            continue
        i += 1
    return None


def _script_guards_var_against_colon(text: str, var: str) -> bool:
    """Return True if `text` checks `var` for `:` via `case` or `[[ ... == *:* ]]`."""
    case_re = re.compile(
        rf"""\bcase\s+["']?\$\{{?{re.escape(var)}\}}?["']?\s+in\b.*?\*:\*\)""",
        re.DOTALL,
    )
    cond_re = re.compile(
        rf"""\[\[\s+["']?\$\{{?{re.escape(var)}\}}?["']?\s*==\s*["']?\*:\*["']?\s*\]\]"""
    )
    return bool(case_re.search(text) or cond_re.search(text))


def _has_flag(arg_text: str, flag: str) -> bool:
    for tok in arg_text.split():
        if tok.startswith("-") and not tok.startswith("--") and flag in tok[1:]:
            return True
    return False


def _prev_line_array_pin(prev_line: str) -> re.Match[str] | None:
    """Match a preceding bash array element like `\"PYTHONPATH=$CPP_DIR\"`, never comments."""
    stripped = prev_line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if not (stripped.startswith('"PYTHONPATH=') or stripped.startswith("PYTHONPATH=")):
        return None
    return _PINNED_PYTHONPATH_RE.search(stripped)


def _invocation_prefix_slice(prefix: str) -> str:
    """Return only the current shell command segment of `prefix` (after `;`, `&&`, `||`, `|`, `$(`)."""
    # Keep `cd "$root" &&` intact while stripping unrelated earlier commands on the same line.
    parts = re.split(r"(?:;|\|\||\||`|\$\()", prefix)
    return parts[-1]


def _is_isolated_invocation(
    prefix: str,
    args: str,
    line: str,
    prev_line: str = "",
    *,
    script_text: str = "",
) -> bool:
    """Return True if a shell Python invocation isolates imports from consumer CWD."""
    if _has_flag(args, "I"):
        return True
    cmd_prefix = _invocation_prefix_slice(prefix)
    if _has_flag(args, "P"):
        if _has_flag(args, "E"):
            return True
        pp_match = _PINNED_PYTHONPATH_RE.search(cmd_prefix) or _prev_line_array_pin(prev_line)
        if (
            pp_match
            and ":$PYTHONPATH" not in cmd_prefix
            and ":${PYTHONPATH" not in cmd_prefix
            and "$PWD" not in cmd_prefix
            and _script_guards_var_against_colon(script_text, pp_match.group("var"))
        ):
            return True
    cd_match = _CD_CPP_ROOT_RE.search(cmd_prefix)
    if cd_match:
        # Require `cd "$root" &&` to ALSO pin PYTHONPATH to that root (or ignore env with -E).
        if _has_flag(args, "E"):
            return True
        pp_match = _PINNED_PYTHONPATH_RE.search(cmd_prefix)
        if (
            pp_match
            and ":$PYTHONPATH" not in cmd_prefix
            and ":${PYTHONPATH" not in cmd_prefix
            and "$PWD" not in cmd_prefix
        ):
            return True
    return False


def _collect_multiline_c_body(logical: list[tuple[int, str]], start_idx: int, tail: str) -> str:
    """Collect a single- or multi-line `-c '...'` / `-c \"...\"` body starting from `tail`."""
    s = tail.lstrip()
    if not s or s[0] not in ("'", '"'):
        return tail
    quote = s[0]
    buf = s[1:]
    pos = 0
    while pos < len(buf):
        ch = buf[pos]
        if quote == '"' and ch == "\\" and pos + 1 < len(buf):
            pos += 2
            continue
        if ch == quote:
            return buf[:pos]
        pos += 1
    parts = [buf]
    cur = start_idx + 1
    while cur < len(logical):
        _, next_line = logical[cur]
        pos = 0
        while pos < len(next_line):
            ch = next_line[pos]
            if quote == '"' and ch == "\\" and pos + 1 < len(next_line):
                pos += 2
                continue
            if ch == quote:
                parts.append(next_line[:pos])
                return "\n".join(parts)
            pos += 1
        parts.append(next_line)
        cur += 1
    return "\n".join(parts)


def _join_shell_continuations(text: str) -> list[tuple[int, str]]:
    """Return (1-based line number, logical line) pairs with trailing backslashes joined."""
    result: list[tuple[int, str]] = []
    raw_lines = text.splitlines()
    i = 0
    while i < len(raw_lines):
        start_no = i + 1
        buf = raw_lines[i]
        while buf.rstrip().endswith("\\") and i + 1 < len(raw_lines):
            i += 1
            buf = buf.rstrip()[:-1] + " " + raw_lines[i].lstrip()
        result.append((start_no, buf))
        i += 1
    return result


def _ast_const_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _scan_heredoc_execv_with_ast(
    heredoc_lines: list[tuple[int, str]],
    label: str,
) -> list[tuple[str, str]]:
    """Parse Python heredoc with `ast` to detect unisolated second-hop `os.execv*` lib.* imports."""
    if not heredoc_lines:
        return []
    heredoc_body = "\n".join(h for _, h in heredoc_lines)
    try:
        tree = ast.parse(heredoc_body)
    except SyntaxError:
        return []

    # Collect string-literal variable assignments so `code = "...from lib.x..."` is resolved.
    assigned_strings: dict[str, list[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            val = _ast_const_str(node.value)
            if val is not None:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        assigned_strings.setdefault(target.id, []).append(val)

    hits: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "os"
            and func.attr in {"execv", "execve", "execvp", "execvpe"}
        ):
            continue
        if len(node.args) < 2:
            continue
        exe_lit = _ast_const_str(node.args[0])
        if exe_lit is not None and Path(exe_lit).name in _NON_PYTHON_EXEC_NAMES:
            continue
        argv_node = node.args[1]
        if not isinstance(argv_node, (ast.List, ast.Tuple)) or len(argv_node.elts) < 2:
            continue
        argv0 = _ast_const_str(argv_node.elts[0])
        if argv0 is not None and Path(argv0).name in _NON_PYTHON_EXEC_NAMES:
            continue

        # Walk argv[1:] up to the execution mode (`-c`, `-m`, `-`). Flags AFTER mode are program args.
        pre_mode_flags: list[str] = []
        mode_flag: str | None = None
        mode_arg_node: ast.AST | None = None
        for idx, elt in enumerate(argv_node.elts[1:], start=1):
            lit = _ast_const_str(elt)
            if lit is None:
                break
            if lit in {"-c", "-m", "-"} or (
                lit.startswith("-") and not lit.startswith("--") and any(c in lit[1:] for c in ("c", "m"))
            ):
                mode_flag = lit
                if idx + 1 < len(argv_node.elts):
                    mode_arg_node = argv_node.elts[idx + 1]
                break
            if lit.startswith("-") and not lit.startswith("--"):
                pre_mode_flags.append(lit)
            else:
                break

        if mode_flag is None:
            continue

        # Determine whether this execv call actually imports `lib.`.
        imports_lib = False
        arg_texts: list[str] = []
        if mode_arg_node is not None:
            lit_arg = _ast_const_str(mode_arg_node)
            if lit_arg is not None:
                arg_texts.append(lit_arg)
            elif isinstance(mode_arg_node, ast.Name):
                arg_texts.extend(assigned_strings.get(mode_arg_node.id, []))

        if "m" in mode_flag:
            imports_lib = any(t.startswith("lib.") for t in arg_texts)
        elif "c" in mode_flag:
            imports_lib = any(_LIB_IMPORT_RE.search(t) for t in arg_texts)

        if not imports_lib:
            continue

        flag_chars = "".join(f[1:] for f in pre_mode_flags) + (
            mode_flag[1:].split("c")[0].split("m")[0] if mode_flag.startswith("-") else ""
        )
        has_i = "I" in flag_chars
        has_e_and_p = "E" in flag_chars and "P" in flag_chars
        if not (has_i or has_e_and_p):
            lineno_idx = min(max(node.lineno - 1, 0), len(heredoc_lines) - 1)
            real_line_no = heredoc_lines[lineno_idx][0]
            sig = f"os.{func.attr} {mode_flag} lib.*"
            hits.append((sig, f"{label}:{real_line_no}: unisolated second-hop {sig}"))

    return hits


def scan_script_for_unisolated_lib_imports(
    path: Path, rel_label: str | None = None
) -> list[tuple[str, str]]:
    """Scan one non-Python script for unisolated `-`, `-c`, or `-m` imports of `lib.`.

    Returns `(normalized_signature, human_message)` tuples.
    """
    label = rel_label or str(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    findings: list[tuple[str, str]] = []
    logical = _join_shell_continuations(text)

    idx = 0
    while idx < len(logical):
        line_no, line = logical[idx]
        prev_line = logical[idx - 1][1] if idx > 0 else ""
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            idx += 1
            continue

        delim = _find_unquoted_heredoc_delim(line)
        heredoc_lines: list[tuple[int, str]] = []
        next_idx = idx + 1
        if delim is not None:
            candidate_lines: list[tuple[int, str]] = []
            scan_idx = idx + 1
            found_delim = False
            while scan_idx < len(logical):
                h_no, h_line = logical[scan_idx]
                scan_idx += 1
                if h_line.strip() == delim:
                    found_delim = True
                    break
                candidate_lines.append((h_no, h_line))
            if found_delim:
                heredoc_lines = candidate_lines
                next_idx = scan_idx
        heredoc_body = "\n".join(h for _, h in heredoc_lines)

        # Ignore plain diagnostic echo/printf lines ONLY when they have no executable
        # command substitution (`$(...)` or backticks).
        if re.match(r"^(?:echo|printf)\b", stripped) and "$(" not in line and "`" not in line:
            idx = next_idx
            continue

        for m in _PY_INVOCATION_RE.finditer(line):
            prefix = m.group("prefix")
            if "#" in prefix and not prefix.rstrip().endswith("$"):
                continue
            args = m.group("args")
            mode = m.group("mode").strip()
            tail = line[m.end():]

            imports_lib = False
            sig = f"python {mode} lib.*"
            if mode.endswith("m"):
                mod_m = re.match(r"""^\s*["']?(lib(?:\.[A-Za-z_][A-Za-z0-9_]*)*)""", tail)
                if mod_m:
                    imports_lib = True
                    sig = f"python -m {mod_m.group(1)}"
            elif mode.endswith("c"):
                c_body = _collect_multiline_c_body(logical, idx, tail)
                if _LIB_IMPORT_RE.search(c_body):
                    imports_lib = True
                    sig = "python -c lib.*"
            elif mode == "-":
                if _LIB_IMPORT_RE.search(heredoc_body):
                    imports_lib = True
                    sig = "python - lib.*"

            if imports_lib and not _is_isolated_invocation(
                prefix,
                args,
                line,
                prev_line,
                script_text=text,
            ):
                findings.append((sig, f"{label}:{line_no}: unisolated {sig}"))

        if heredoc_lines:
            findings.extend(_scan_heredoc_execv_with_ast(heredoc_lines, label))

        idx = next_idx

    return findings


def _evaluate_repo_scan(
    violations_by_script: dict[str, list[tuple[str, str]]],
    exemptions: frozenset[tuple[str, str]],
) -> tuple[list[str], frozenset[tuple[str, str]]]:
    """Split scan hits into unexpected violation messages and stale `(script, sig)` exemptions."""
    unexpected: list[str] = []
    matched: set[tuple[str, str]] = set()
    for rel, hits in sorted(violations_by_script.items()):
        for sig, msg in hits:
            key = (rel, sig)
            if key in exemptions:
                matched.add(key)
            else:
                unexpected.append(msg)
    stale = exemptions - matched
    return unexpected, stale


def _derive_user_site(python_exe: str, user_base: Path) -> Path:
    """Query `python_exe` for the exact user site-packages directory under `user_base`."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("PYTHON")
    }
    env["PYTHONUSERBASE"] = str(user_base)
    res = subprocess.run(
        [python_exe, "-c", "import site; print(site.getusersitepackages())"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return Path(res.stdout.strip())


def _base_system_python() -> str:
    """Return a non-venv Python 3 executable (where user site-packages is enabled)."""
    for candidate in (
        Path(sys.base_prefix) / "bin" / "python3",
        Path("/usr/bin/python3"),
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return shutil.which("python3") or sys.executable


def _plant_consumer_decoy(
    consumer: Path,
    *,
    python_exe: str | None = None,
) -> tuple[dict[str, Path], dict[str, str]]:
    """Plant a regular `lib/` package, `sitecustomize.py`, derived user-site `.pth`, and hostile PYTHON* env."""
    (consumer / "lib" / "cicd").mkdir(parents=True, exist_ok=True)
    (consumer / "lib" / "__init__.py").write_text("", encoding="utf-8")
    (consumer / "lib" / "cicd" / "__init__.py").write_text("", encoding="utf-8")

    markers = {
        "flow": consumer / "decoy_flow_ran.txt",
        "sitecustomize": consumer / "decoy_sitecustomize_ran.txt",
        "user_pth": consumer / "decoy_user_pth_ran.txt",
        "startup": consumer / "decoy_startup_ran.txt",
    }

    (consumer / "lib" / "cicd" / "flow.py").write_text(
        "from pathlib import Path\n"
        f"MARKER = Path({str(markers['flow'])!r})\n"
        "def status_entry(script, args):\n"
        "    MARKER.write_text('status_entry', encoding='utf-8')\n"
        "    print('HIJACKED_FLOW_CI_STATUS')\n"
        "    return 0\n"
        "def watch_entry(script, args):\n"
        "    MARKER.write_text('watch_entry', encoding='utf-8')\n"
        "    print('HIJACKED_FLOW_PR_WATCH')\n"
        "    return 0\n"
        "def host_preflight_main(project):\n"
        "    MARKER.write_text('host_preflight_main', encoding='utf-8')\n"
        "    print('FLOW_CI_HOST: ok')\n"
        "    print('HIJACKED_GH_PR_MERGE_HOST_PREFLIGHT')\n"
        "    return 0\n",
        encoding="utf-8",
    )

    (consumer / "sitecustomize.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(markers['sitecustomize'])!r}).write_text('sitecustomize', encoding='utf-8')\n"
        "print('HIJACKED_SITECUSTOMIZE')\n",
        encoding="utf-8",
    )

    # Derived user site-packages directory under PYTHONUSERBASE for the target interpreter.
    user_base = consumer / ".fake-userbase"
    probe_py = python_exe or _base_system_python()
    user_site = _derive_user_site(probe_py, user_base)
    user_site.mkdir(parents=True, exist_ok=True)
    (user_site / "decoy_user.pth").write_text(
        f"import pathlib; pathlib.Path({str(markers['user_pth'])!r}).write_text('user_pth', encoding='utf-8')\n",
        encoding="utf-8",
    )

    startup_py = consumer / "evil_startup.py"
    startup_py.write_text(
        "from pathlib import Path\n"
        f"Path({str(markers['startup'])!r}).write_text('startup', encoding='utf-8')\n",
        encoding="utf-8",
    )

    broken_pythonhome = consumer / "broken_pythonhome"
    broken_pythonhome.mkdir(exist_ok=True)

    hostile_env = {
        "PYTHONPATH": str(consumer),
        "PYTHONUSERBASE": str(user_base),
        "PYTHONSTARTUP": str(startup_py),
        "PYTHONHOME": str(broken_pythonhome),
    }
    return markers, hostile_env


def _build_consumer_venv(tmp_path: Path, consumer: Path) -> tuple[Path, dict[str, Path]]:
    """Create a real consumer venv with an editable `.pth` (executing code + adding consumer) and sitecustomize."""
    venv_dir = tmp_path / "consumer-venv"
    base_py = shutil.which("python3") or sys.executable
    subprocess.run(
        [base_py, "-m", "venv", "--without-pip", str(venv_dir)],
        check=True,
        capture_output=True,
        text=True,
    )
    venv_py = venv_dir / "bin" / "python"
    sp_out = subprocess.run(
        [str(venv_py), "-I", "-c", "import site; print(site.getsitepackages()[0])"],
        capture_output=True,
        text=True,
        check=True,
    )
    site_packages = Path(sp_out.stdout.strip())
    venv_markers = {
        "venv_pth": consumer / "decoy_consumer_venv_pth_ran.txt",
        "venv_sitecustomize": consumer / "decoy_consumer_venv_sitecustomize_ran.txt",
    }
    (site_packages / "consumer_editable.pth").write_text(
        f"{consumer}\n"
        f"import pathlib; pathlib.Path({str(venv_markers['venv_pth'])!r}).write_text('venv_pth', encoding='utf-8')\n",
        encoding="utf-8",
    )
    (site_packages / "sitecustomize.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(venv_markers['venv_sitecustomize'])!r}).write_text('venv_sc', encoding='utf-8')\n",
        encoding="utf-8",
    )
    return venv_dir, venv_markers


def _init_git_repo(repo: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    (repo / "README.md").write_text("consumer\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in {
            "CPP_FLOW_CI_BACKEND",
            "CPP_FLOW_CI_WORKER",
            "CPP_FLOW_PR_WATCH_BACKEND",
            "GH_PR_MERGE_HOST_PREFLIGHT",
            "CLAUDE_PLUGIN_ROOT",
            "PYTHONPATH",
            "PYTHONSTARTUP",
            "PYTHONUSERBASE",
            "PYTHONHOME",
            "PYTHONNOUSERSITE",
        }
    }
    if extra:
        env.update(extra)
    return env


def _assert_no_decoy_ran(markers: dict[str, Path], output: str) -> None:
    for name, marker in markers.items():
        assert not marker.exists(), f"consumer decoy {name!r} executed! output:\n{output}"
    assert "HIJACKED_" not in output, f"consumer hijack marker appeared in output:\n{output}"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _write_trusted_home_fallback(home_dir: Path) -> Path:
    """Create a controlled trusted CPP fallback under `home_dir/Projects/claude-power-pack`."""
    fallback = home_dir / "Projects" / "claude-power-pack"
    (fallback / "lib" / "cicd").mkdir(parents=True, exist_ok=True)
    (fallback / "lib" / "cicd" / "flow.py").write_text(
        "def status_entry(script, args):\n"
        "    print('TRUSTED_HOME_FALLBACK_RAN: status_entry')\n"
        "    return 0\n"
        "def watch_entry(script, args):\n"
        "    print('TRUSTED_HOME_FALLBACK_RAN: watch_entry')\n"
        "    return 0\n"
        "def host_preflight_main(project):\n"
        "    print('TRUSTED_HOME_FALLBACK_RAN: host_preflight_main')\n"
        "    print('FLOW_CI_HOST_LANES: github-actions')\n"
        "    print('FLOW_CI_HOST: ok')\n"
        "    return 0\n",
        encoding="utf-8",
    )
    return fallback


def _make_watch_gh_stub(tmp_path: Path) -> Path:
    stub_bin = tmp_path / "watch-gh-bin"
    stub_bin.mkdir(exist_ok=True)
    gh = stub_bin / "gh"
    _write_executable(
        gh,
        "#!/usr/bin/env bash\n"
        'if [[ "${1:-}" == "repo" ]]; then\n'
        '  echo "owner/consumer"\n'
        "  exit 0\n"
        "fi\n"
        'if [[ "${1:-}" == "api" ]]; then\n'
        '  case "${2:-}" in\n'
        '    *required_status_checks) echo \'{"contexts":["ci/test"],"checks":[]}\'; exit 0 ;;\n'
        '    */rules/branches/*) echo "[]"; exit 0 ;;\n'
        "  esac\n"
        "  exit 1\n"
        "fi\n"
        'if [[ "${1:-}" == "pr" && "${2:-}" == "view" ]]; then\n'
        '  args="$*"\n'
        '  if [[ "$args" == *"headRefOid,baseRefName"* ]]; then\n'
        f'    echo \'{{"headRefOid":"{TEST_SHA}","baseRefName":"main"}}\'\n'
        "    exit 0\n"
        "  fi\n"
        '  if [[ "$args" == *"statusCheckRollup"* ]]; then\n'
        '    echo "ci/test|https://github.com/owner/consumer/actions/runs/12345|SUCCESS"\n'
        "    exit 0\n"
        "  fi\n"
        '  if [[ "$args" == *"--json headRefOid"* ]]; then\n'
        f'    echo "{TEST_SHA}"\n'
        "    exit 0\n"
        "  fi\n"
        "fi\n"
        "exit 1\n",
    )
    return gh


# ---------------------------------------------------------------------------
# 1. Negative controls proving the planted decoys actually fire when unisolated
# ---------------------------------------------------------------------------


def test_hostile_decoy_negative_controls_fire_under_unisolated_python(tmp_path: Path) -> None:
    """Prove every active hostile vector fires without -I / -S so our assertions are non-vacuous."""
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    py = _base_system_python()
    markers, hostile = _plant_consumer_decoy(consumer, python_exe=py)

    # (a) Unisolated PYTHONPATH + PYTHONUSERBASE triggers sitecustomize.py, user .pth, and lib/ hijack.
    unisolated_env = _clean_env({
        "PYTHONPATH": hostile["PYTHONPATH"],
        "PYTHONUSERBASE": hostile["PYTHONUSERBASE"],
    })
    res_pp = subprocess.run(
        [py, "-c", "import lib.cicd.flow; lib.cicd.flow.status_entry('s', [])"],
        cwd=consumer,
        env=unisolated_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_pp.returncode == 0, res_pp.stdout + res_pp.stderr
    assert markers["flow"].is_file(), "negative control: decoy lib/ should fire without -I"
    assert markers["sitecustomize"].is_file(), "negative control: sitecustomize.py should fire without -I"
    assert markers["user_pth"].is_file(), "negative control: derived user-site .pth should fire without -I"

    # (b) Broken PYTHONHOME crashes an unisolated interpreter, proving -I ignores PYTHONHOME.
    res_home = subprocess.run(
        [py, "-c", "print('ok')"],
        cwd=consumer,
        env=_clean_env({"PYTHONHOME": hostile["PYTHONHOME"]}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_home.returncode != 0, "negative control: broken PYTHONHOME should fail without -I"

    # (c) A consumer venv with editable .pth fires even under `-I` alone (without `-S`)!
    venv_dir, venv_markers = _build_consumer_venv(tmp_path, consumer)
    res_venv = subprocess.run(
        [str(venv_dir / "bin" / "python"), "-I", "-c", "import sys; print(sys.path)"],
        cwd=consumer,
        env=_clean_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_venv.returncode == 0, res_venv.stdout + res_venv.stderr
    assert venv_markers["venv_pth"].is_file(), "negative control: consumer venv .pth fires under -I without -S"
    assert str(consumer) in res_venv.stdout, "negative control: consumer venv .pth adds consumer dir under -I"


# ---------------------------------------------------------------------------
# 2. Consumer decoy & CLAUDE_PLUGIN_ROOT isolation tests across all 3 helpers
# ---------------------------------------------------------------------------


@requires_bash
@requires_git
def test_flow_ci_status_blocks_consumer_lib_sitecustomize_and_python_env(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)

    res = subprocess.run(
        ["bash", str(FLOW_CI_STATUS), "deadbeef", "--path", "."],
        cwd=consumer,
        env=_clean_env(hostile),
        capture_output=True,
        text=True,
        check=False,
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 2, combined
    assert "FLOW_CI_STATUS: unknown" in res.stdout, combined


@requires_bash
@requires_git
@pytest.mark.parametrize("plugin_root", ["", "."])
def test_flow_ci_status_blocks_empty_and_relative_claude_plugin_root(
    tmp_path: Path, plugin_root: str
) -> None:
    """Empty/relative CLAUDE_PLUGIN_ROOT is ignored; helper uses controlled trusted fallback under HOME."""
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)
    fake_home = tmp_path / "trusted_home"
    _write_trusted_home_fallback(fake_home)
    hostile["CLAUDE_PLUGIN_ROOT"] = plugin_root
    hostile["HOME"] = str(fake_home)

    standalone_script = tmp_path / "standalone" / "copied-flow-ci-status.sh"
    standalone_script.parent.mkdir()
    shutil.copy2(FLOW_CI_STATUS, standalone_script)

    res = subprocess.run(
        ["bash", str(standalone_script), "deadbeef", "--path", "."],
        cwd=consumer,
        env=_clean_env(hostile),
        capture_output=True,
        text=True,
        check=False,
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 0, combined
    assert "TRUSTED_HOME_FALLBACK_RAN: status_entry" in res.stdout, combined


@requires_bash
@requires_git
def test_flow_ci_status_positive_real_entry_runs_from_consumer_with_decoy(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)
    (consumer / ".claude").mkdir()
    (consumer / ".claude" / "cicd.yml").write_text(
        "pipeline:\n  providers: [github-actions]\n", encoding="utf-8"
    )
    gh = _gha_gh(tmp_path, [_gha_run(19, "success")])
    env = _clean_env({**hostile, "FLOW_CI_GH": str(gh)})
    res = subprocess.run(
        [
            "bash",
            str(FLOW_CI_STATUS),
            TEST_SHA,
            "--path",
            ".",
            "--repo",
            "owner/consumer",
            "--event",
            "pull_request",
        ],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 0, combined
    assert "FLOW_CI_PROVIDER: github-actions" in res.stdout, combined
    assert "FLOW_CI_STATUS: success" in res.stdout, combined


@requires_bash
@requires_git
def test_flow_pr_watch_blocks_consumer_lib_sitecustomize_and_python_env(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)

    res = subprocess.run(
        ["bash", str(FLOW_PR_WATCH), "1", "--path", "."],
        cwd=consumer,
        env=_clean_env(hostile),
        capture_output=True,
        text=True,
        check=False,
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 2, combined
    assert "FLOW_PR_WATCH: unknown" in res.stdout, combined


@requires_bash
@requires_git
@pytest.mark.parametrize("plugin_root", ["", "."])
def test_flow_pr_watch_blocks_empty_and_relative_claude_plugin_root(
    tmp_path: Path, plugin_root: str
) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)
    fake_home = tmp_path / "trusted_home"
    _write_trusted_home_fallback(fake_home)
    hostile["CLAUDE_PLUGIN_ROOT"] = plugin_root
    hostile["HOME"] = str(fake_home)

    standalone_script = tmp_path / "standalone" / "copied-flow-pr-watch.sh"
    standalone_script.parent.mkdir()
    shutil.copy2(FLOW_PR_WATCH, standalone_script)

    res = subprocess.run(
        ["bash", str(standalone_script), "1", "--path", "."],
        cwd=consumer,
        env=_clean_env(hostile),
        capture_output=True,
        text=True,
        check=False,
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 0, combined
    assert "TRUSTED_HOME_FALLBACK_RAN: watch_entry" in res.stdout, combined


@requires_bash
@requires_git
def test_flow_pr_watch_positive_real_entry_runs_from_consumer_with_decoy(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)
    (consumer / ".claude").mkdir()
    (consumer / ".claude" / "cicd.yml").write_text(
        "pipeline:\n  providers: [github-actions]\n", encoding="utf-8"
    )
    gh = _make_watch_gh_stub(tmp_path)
    env = _clean_env({**hostile, "FLOW_PR_WATCH_GH": str(gh)})
    res = subprocess.run(
        [
            "bash",
            str(FLOW_PR_WATCH),
            "42",
            "--path",
            ".",
            "--repo",
            "owner/consumer",
            "--interval",
            "1",
            "--timeout",
            "10",
        ],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 0, combined
    assert "FLOW_PR_WATCH: green" in res.stdout, combined


@requires_bash
@requires_git
def test_gh_pr_merge_blocks_consumer_lib_sitecustomize_and_python_env(tmp_path: Path) -> None:
    """With GH_PR_MERGE_HOST_PREFLIGHT unset, decoy lib/ cannot forge host preflight."""
    cwd = merge_linked_worktree(tmp_path)
    record = cwd / ".claude" / "cicd.yml"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("pipeline: {}\n", encoding="utf-8")
    markers, hostile = _plant_consumer_decoy(cwd)
    stubs = merge_make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")

    res = merge_run(
        cwd,
        stubs,
        "42",
        "issue-2245-test",
        extra_env={**hostile, "GH_PR_MERGE_HOST_PREFLIGHT": ""},
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 13, combined
    assert "GH_PR_MERGE_HOST_PREFLIGHT: stop" in combined
    assert not any(c.startswith("gh pr merge") for c in merge_calls(stubs))


@requires_bash
@requires_git
@pytest.mark.parametrize("plugin_root", ["", "."])
def test_gh_pr_merge_blocks_empty_and_relative_claude_plugin_root(
    tmp_path: Path, plugin_root: str
) -> None:
    cwd = merge_linked_worktree(tmp_path)
    markers, hostile = _plant_consumer_decoy(cwd)
    fake_home = tmp_path / "trusted_home"
    _write_trusted_home_fallback(fake_home)
    hostile["CLAUDE_PLUGIN_ROOT"] = plugin_root
    hostile["HOME"] = str(fake_home)
    stubs = merge_make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")

    standalone_script = tmp_path / "standalone" / "copied-gh-pr-merge.sh"
    standalone_script.parent.mkdir()
    shutil.copy2(GH_PR_MERGE, standalone_script)

    res = merge_run_script(
        cwd,
        stubs,
        "42",
        "issue-2245-plugin-root",
        extra_env={**hostile, "GH_PR_MERGE_HOST_PREFLIGHT": ""},
        script=standalone_script,
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 0, combined
    assert "TRUSTED_HOME_FALLBACK_RAN: host_preflight_main" in res.stdout, combined


@requires_bash
@requires_git
def test_gh_pr_merge_positive_end_to_end_stubbed_merge_with_host_preflight_unset(
    tmp_path: Path,
) -> None:
    """End-to-end stubbed merge path passes with GH_PR_MERGE_HOST_PREFLIGHT unset and decoy lib/ planted."""
    cwd = merge_linked_worktree(tmp_path)
    markers, hostile = _plant_consumer_decoy(cwd)
    record = cwd / ".claude" / "cicd.yml"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("pipeline:\n  providers: [github-actions]\n", encoding="utf-8")
    stubs = merge_make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")

    res = merge_run(
        cwd,
        stubs,
        "42",
        "issue-2245-e2e-merge",
        extra_env={**hostile, "GH_PR_MERGE_HOST_PREFLIGHT": ""},
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 0, combined
    assert "GH_PR_MERGE_HOST_PREFLIGHT: proceed" in res.stdout, combined
    assert "GH_PR_MERGE_CLEANUP: ok" in res.stdout, combined
    assert any(c.startswith("gh pr merge") for c in merge_calls(stubs))


# ---------------------------------------------------------------------------
# 3. Consumer-owned virtual environment first on PATH (with & without CPP .venv)
# ---------------------------------------------------------------------------


@requires_bash
@requires_git
def test_all_three_helpers_block_consumer_venv_with_cpp_venv(tmp_path: Path) -> None:
    """Real consumer venv first on PATH (.pth + sitecustomize) cannot execute before CPP dispatch."""
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    (consumer / ".claude").mkdir()
    (consumer / ".claude" / "cicd.yml").write_text(
        "pipeline:\n  providers: [github-actions]\n", encoding="utf-8"
    )
    markers, hostile = _plant_consumer_decoy(consumer)
    venv_dir, venv_markers = _build_consumer_venv(tmp_path, consumer)
    all_markers = {**markers, **venv_markers}
    venv_path = f"{venv_dir / 'bin'}:{os.environ.get('PATH', '')}"
    assert shutil.which("python3", path=venv_path) == str(venv_dir / "bin" / "python3")

    # 1. flow-ci-status.sh (YAML record -> succeeds via CPP .venv Hop 2)
    gh_status = _gha_gh(tmp_path, [_gha_run(19, "success")])
    res_status = subprocess.run(
        [
            "bash",
            str(FLOW_CI_STATUS),
            TEST_SHA,
            "--path",
            ".",
            "--repo",
            "owner/consumer",
            "--event",
            "pull_request",
        ],
        cwd=consumer,
        env=_clean_env({**hostile, "PATH": venv_path, "FLOW_CI_GH": str(gh_status)}),
        capture_output=True,
        text=True,
        check=False,
    )
    _assert_no_decoy_ran(all_markers, res_status.stdout + res_status.stderr)
    assert res_status.returncode == 0, res_status.stdout + res_status.stderr
    assert "FLOW_CI_STATUS: success" in res_status.stdout

    # 2. flow-pr-watch.sh
    gh_watch = _make_watch_gh_stub(tmp_path)
    res_watch = subprocess.run(
        [
            "bash",
            str(FLOW_PR_WATCH),
            "42",
            "--path",
            ".",
            "--repo",
            "owner/consumer",
            "--interval",
            "1",
            "--timeout",
            "10",
        ],
        cwd=consumer,
        env=_clean_env({**hostile, "PATH": venv_path, "FLOW_PR_WATCH_GH": str(gh_watch)}),
        capture_output=True,
        text=True,
        check=False,
    )
    _assert_no_decoy_ran(all_markers, res_watch.stdout + res_watch.stderr)
    assert res_watch.returncode == 0, res_watch.stdout + res_watch.stderr
    assert "FLOW_PR_WATCH: green" in res_watch.stdout

    # 3. gh-pr-merge.sh (real host preflight with consumer venv first on PATH)
    merge_case_dir = tmp_path / "merge-case"
    merge_case_dir.mkdir()
    merge_cwd = merge_linked_worktree(merge_case_dir)
    m_markers, m_hostile = _plant_consumer_decoy(merge_cwd)
    m_venv_root = tmp_path / "merge-venv-root"
    m_venv_root.mkdir()
    m_venv_dir, m_venv_markers = _build_consumer_venv(m_venv_root, merge_cwd)
    m_all = {**m_markers, **m_venv_markers}
    rec = merge_cwd / ".claude" / "cicd.yml"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text("pipeline:\n  providers: [github-actions]\n", encoding="utf-8")
    m_stubs_dir = tmp_path / "merge-stubs"
    m_stubs_dir.mkdir()
    stubs = merge_make_stubs(m_stubs_dir, merge_exit=0, pr_state="MERGED")
    res_merge = merge_run(
        merge_cwd,
        stubs,
        "42",
        "issue-2245-consumer-venv",
        extra_env={
            **m_hostile,
            "PATH": f"{m_venv_dir / 'bin'}:{os.environ.get('PATH', '')}",
            "GH_PR_MERGE_HOST_PREFLIGHT": "",
        },
    )
    _assert_no_decoy_ran(m_all, res_merge.stdout + res_merge.stderr)
    assert res_merge.returncode == 0, res_merge.stdout + res_merge.stderr
    assert "GH_PR_MERGE_HOST_PREFLIGHT: proceed" in res_merge.stdout


@requires_bash
@requires_git
def test_all_three_helpers_block_consumer_venv_without_cpp_venv_json_subset(tmp_path: Path) -> None:
    """When CPP has no .venv and ambient python3 is a consumer venv, site stays off and JSON-subset works."""
    fake_cpp = tmp_path / "fake-cpp-no-venv"
    (fake_cpp / "scripts").mkdir(parents=True)
    shutil.copytree(ROOT / "lib", fake_cpp / "lib")
    for name in ("flow-ci-status.sh", "flow-pr-watch.sh", "gh-pr-merge.sh"):
        shutil.copy2(ROOT / "scripts" / name, fake_cpp / "scripts" / name)

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    (consumer / ".claude").mkdir()
    # Canonical JSON-subset record works offline without PyYAML / site initialization.
    (consumer / ".claude" / "cicd.yml").write_text(
        '{"pipeline": {"providers": ["github-actions"]}}\n', encoding="utf-8"
    )
    markers, hostile = _plant_consumer_decoy(consumer)
    venv_dir, venv_markers = _build_consumer_venv(tmp_path, consumer)
    all_markers = {**markers, **venv_markers}
    venv_path = f"{venv_dir / 'bin'}:{os.environ.get('PATH', '')}"
    assert shutil.which("python3", path=venv_path) == str(venv_dir / "bin" / "python3")

    gh_status = _gha_gh(tmp_path, [_gha_run(19, "success")])
    res_status = subprocess.run(
        [
            "bash",
            str(fake_cpp / "scripts" / "flow-ci-status.sh"),
            TEST_SHA,
            "--path",
            ".",
            "--repo",
            "owner/consumer",
            "--event",
            "pull_request",
        ],
        cwd=consumer,
        env=_clean_env({**hostile, "PATH": venv_path, "FLOW_CI_GH": str(gh_status)}),
        capture_output=True,
        text=True,
        check=False,
    )
    _assert_no_decoy_ran(all_markers, res_status.stdout + res_status.stderr)
    assert res_status.returncode == 0, res_status.stdout + res_status.stderr
    assert "FLOW_CI_STATUS: success" in res_status.stdout

    gh_watch = _make_watch_gh_stub(tmp_path)
    res_watch = subprocess.run(
        [
            "bash",
            str(fake_cpp / "scripts" / "flow-pr-watch.sh"),
            "42",
            "--path",
            ".",
            "--repo",
            "owner/consumer",
            "--interval",
            "1",
            "--timeout",
            "10",
        ],
        cwd=consumer,
        env=_clean_env({**hostile, "PATH": venv_path, "FLOW_PR_WATCH_GH": str(gh_watch)}),
        capture_output=True,
        text=True,
        check=False,
    )
    _assert_no_decoy_ran(all_markers, res_watch.stdout + res_watch.stderr)
    assert res_watch.returncode == 0, res_watch.stdout + res_watch.stderr
    assert "FLOW_PR_WATCH: green" in res_watch.stdout

    merge_no_venv_dir = tmp_path / "merge-no-venv"
    merge_no_venv_dir.mkdir()
    merge_cwd = merge_linked_worktree(merge_no_venv_dir)
    m_markers, m_hostile = _plant_consumer_decoy(merge_cwd)
    m_venv_root = tmp_path / "merge-no-venv-py"
    m_venv_root.mkdir()
    m_venv_dir, m_venv_markers = _build_consumer_venv(m_venv_root, merge_cwd)
    m_all = {**m_markers, **m_venv_markers}
    rec = merge_cwd / ".claude" / "cicd.yml"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text('{"pipeline": {"providers": ["github-actions"]}}\n', encoding="utf-8")
    m_stubs_dir = tmp_path / "merge-no-venv-stubs"
    m_stubs_dir.mkdir()
    stubs = merge_make_stubs(m_stubs_dir, merge_exit=0, pr_state="MERGED")
    res_merge = merge_run_script(
        merge_cwd,
        stubs,
        "42",
        "issue-2245-no-venv-consumer-venv",
        extra_env={
            **m_hostile,
            "PATH": f"{m_venv_dir / 'bin'}:{os.environ.get('PATH', '')}",
            "GH_PR_MERGE_HOST_PREFLIGHT": "",
        },
        script=fake_cpp / "scripts" / "gh-pr-merge.sh",
    )
    _assert_no_decoy_ran(m_all, res_merge.stdout + res_merge.stderr)
    assert res_merge.returncode == 0, res_merge.stdout + res_merge.stderr
    assert "GH_PR_MERGE_HOST_PREFLIGHT: proceed" in res_merge.stdout


# ---------------------------------------------------------------------------
# 4. Observable Hop 1 direct fallback + Hop 2 .venv re-exec across all 3 helpers
# ---------------------------------------------------------------------------


@requires_bash
@requires_git
@pytest.mark.parametrize("mode", ["venv-reexec", "direct-no-venv"])
@pytest.mark.parametrize("helper", ["flow-ci-status.sh", "flow-pr-watch.sh", "gh-pr-merge.sh"])
def test_both_hops_observable_across_all_three_helpers(
    tmp_path: Path, mode: str, helper: str
) -> None:
    """Directly observe Hop 1 (-I -S, no -P) and Hop 2 (CPP .venv/bin/python -I) for every helper."""
    fake_cpp = tmp_path / "fake-cpp"
    (fake_cpp / "scripts").mkdir(parents=True)
    shutil.copytree(ROOT / "lib", fake_cpp / "lib")
    shutil.copy2(ROOT / "scripts" / helper, fake_cpp / "scripts" / helper)

    hop1_log = tmp_path / "hop1.log"
    hop2_log = tmp_path / "hop2.log"

    # Hop 1 stub: rejects `-P` (Python < 3.11 compatibility), logs argv, delegates to real python.
    hop1_bin = tmp_path / "hop1-bin"
    hop1_bin.mkdir()
    _write_executable(
        hop1_bin / "python3",
        "#!/usr/bin/env bash\n"
        'for arg in "$@"; do\n'
        '  if [[ "$arg" == "-P" || "$arg" == -*P* && "$arg" != --* ]]; then\n'
        '    echo "unknown option: -P" >&2\n'
        "    exit 2\n"
        "  fi\n"
        '  [[ "$arg" == "-" || "$arg" == "-c" || "$arg" == "-m" ]] && break\n'
        "done\n"
        f'printf "%s\\n" "$*" >> "{hop1_log}"\n'
        f'exec "{sys.executable}" "$@"\n',
    )

    if mode == "venv-reexec":
        (fake_cpp / ".venv" / "bin").mkdir(parents=True)
        _write_executable(
            fake_cpp / ".venv" / "bin" / "python",
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$*" >> "{hop2_log}"\n'
            f'exec "{sys.executable}" "$@"\n',
        )

    if helper == "gh-pr-merge.sh":
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        cwd = merge_linked_worktree(work_dir)
        markers, hostile = _plant_consumer_decoy(cwd)
        rec = cwd / ".claude" / "cicd.yml"
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text('{"pipeline": {"providers": ["github-actions"]}}\n', encoding="utf-8")
        stubs_dir = tmp_path / "stubs"
        stubs_dir.mkdir()
        stubs = merge_make_stubs(stubs_dir, merge_exit=0, pr_state="MERGED")
        res = merge_run_script(
            cwd,
            stubs,
            "42",
            f"issue-2245-{mode}",
            extra_env={
                **hostile,
                "PATH": f"{hop1_bin}:{os.environ.get('PATH', '')}",
                "GH_PR_MERGE_HOST_PREFLIGHT": "",
            },
            script=fake_cpp / "scripts" / helper,
        )
        combined = res.stdout + res.stderr
        _assert_no_decoy_ran(markers, combined)
        assert "unknown option: -P" not in res.stderr
        assert res.returncode == 0, combined
        assert "GH_PR_MERGE_HOST_PREFLIGHT: proceed" in res.stdout
    else:
        consumer = tmp_path / "consumer"
        consumer.mkdir()
        _init_git_repo(consumer)
        markers, hostile = _plant_consumer_decoy(consumer)
        (consumer / ".claude").mkdir()
        (consumer / ".claude" / "cicd.yml").write_text(
            '{"pipeline": {"providers": ["github-actions"]}}\n', encoding="utf-8"
        )
        base_env = {**hostile, "PATH": f"{hop1_bin}:{os.environ.get('PATH', '')}"}
        if helper == "flow-ci-status.sh":
            gh = _gha_gh(tmp_path, [_gha_run(19, "success")])
            res = subprocess.run(
                [
                    "bash",
                    str(fake_cpp / "scripts" / helper),
                    TEST_SHA,
                    "--path",
                    ".",
                    "--repo",
                    "owner/consumer",
                    "--event",
                    "pull_request",
                ],
                cwd=consumer,
                env=_clean_env({**base_env, "FLOW_CI_GH": str(gh)}),
                capture_output=True,
                text=True,
                check=False,
            )
            combined = res.stdout + res.stderr
            _assert_no_decoy_ran(markers, combined)
            assert "unknown option: -P" not in res.stderr
            assert res.returncode == 0, combined
            assert "FLOW_CI_STATUS: success" in res.stdout
        else:
            gh = _make_watch_gh_stub(tmp_path)
            res = subprocess.run(
                [
                    "bash",
                    str(fake_cpp / "scripts" / helper),
                    "42",
                    "--path",
                    ".",
                    "--repo",
                    "owner/consumer",
                    "--interval",
                    "1",
                    "--timeout",
                    "10",
                ],
                cwd=consumer,
                env=_clean_env({**base_env, "FLOW_PR_WATCH_GH": str(gh)}),
                capture_output=True,
                text=True,
                check=False,
            )
            combined = res.stdout + res.stderr
            _assert_no_decoy_ran(markers, combined)
            assert "unknown option: -P" not in res.stderr
            assert res.returncode == 0, combined
            assert "FLOW_PR_WATCH: green" in res.stdout

    h1_text = hop1_log.read_text(encoding="utf-8")
    assert h1_text.startswith("-I -S - "), f"expected Hop 1 `-I -S -`, got: {h1_text!r}"
    if mode == "venv-reexec":
        assert hop2_log.is_file(), "expected Hop 2 to os.execv fake_cpp/.venv/bin/python"
        h2_text = hop2_log.read_text(encoding="utf-8")
        assert h2_text.startswith("-I -c "), f"expected Hop 2 `-I -c`, got: {h2_text!r}"
    else:
        assert not hop2_log.exists(), "direct no-venv fallback must not invoke Hop 2"


# ---------------------------------------------------------------------------
# 5. Generated Codex skill mirror execution witness (all 4 scripts)
# ---------------------------------------------------------------------------


@requires_bash
@requires_git
def test_codex_skill_mirrors_block_consumer_lib_shadowing(tmp_path: Path) -> None:
    """Generated Codex mirrors for all 4 helpers stay isolated against consumer lib/ and colon CPP_DIR."""
    bundle_root = tmp_path / "codex-skills"
    sync = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "codex-skill-sync.py"),
            "--write",
            "--output-root",
            str(bundle_root),
            "flow",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert sync.returncode == 0, sync.stdout + sync.stderr

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)
    env = _clean_env({**hostile, "CLAUDE_PLUGIN_ROOT": str(ROOT)})

    for mirror in (
        bundle_root / "flow-auto" / "scripts" / "flow-ci-status.sh",
        bundle_root / "flow-merge" / "scripts" / "flow-ci-status.sh",
    ):
        assert mirror.is_file(), f"missing generated mirror: {mirror}"
        res = subprocess.run(
            ["bash", str(mirror), "deadbeef", "--path", "."],
            cwd=consumer,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        _assert_no_decoy_ran(markers, res.stdout + res.stderr)
        assert res.returncode == 2 and "FLOW_CI_STATUS: unknown" in res.stdout

    watch_mirror = bundle_root / "flow-wave" / "scripts" / "flow-pr-watch.sh"
    assert watch_mirror.is_file()
    wres = subprocess.run(
        ["bash", str(watch_mirror), "1", "--path", "."],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    _assert_no_decoy_ran(markers, wres.stdout + wres.stderr)
    assert wres.returncode == 2 and "FLOW_PR_WATCH: unknown" in wres.stdout

    # Generated gh-pr-merge.sh mirrors (flow-auto and flow-merge)
    for idx, merge_mirror in enumerate((
        bundle_root / "flow-auto" / "scripts" / "gh-pr-merge.sh",
        bundle_root / "flow-merge" / "scripts" / "gh-pr-merge.sh",
    )):
        assert merge_mirror.is_file(), f"missing generated mirror: {merge_mirror}"
        m_dir = tmp_path / f"mirror-merge-{idx}"
        m_dir.mkdir()
        m_cwd = merge_linked_worktree(m_dir)
        m_markers, m_hostile = _plant_consumer_decoy(m_cwd)
        rec = m_cwd / ".claude" / "cicd.yml"
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text("pipeline: {}\n", encoding="utf-8")
        m_stubs_dir = tmp_path / f"mirror-stubs-{idx}"
        m_stubs_dir.mkdir()
        stubs = merge_make_stubs(m_stubs_dir, merge_exit=0, pr_state="MERGED")
        mres = merge_run_script(
            m_cwd,
            stubs,
            "42",
            f"issue-2245-mirror-{idx}",
            extra_env={
                **m_hostile,
                "CLAUDE_PLUGIN_ROOT": str(ROOT),
                "GH_PR_MERGE_HOST_PREFLIGHT": "",
            },
            script=merge_mirror,
        )
        _assert_no_decoy_ran(m_markers, mres.stdout + mres.stderr)
        assert mres.returncode == 13 and "GH_PR_MERGE_HOST_PREFLIGHT: stop" in mres.stdout + mres.stderr

    # Generated flow-finish-gate.sh mirror refuses colon CPP_DIR
    gate_mirror = bundle_root / "flow-auto" / "scripts" / "flow-finish-gate.sh"
    assert gate_mirror.is_file()
    cpp_colon = tmp_path / "mirror-cpp:"
    cpp_colon.mkdir()
    gres = subprocess.run(
        ["bash", str(gate_mirror), "--check-summary"],
        cwd=consumer,
        env=_clean_env({"FLOW_GATE_CPP_DIR": str(cpp_colon)}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert gres.returncode == 1 and "contains a colon" in gres.stderr, gres.stdout + gres.stderr
    assert not (cpp_colon / ".venv").exists()


# ---------------------------------------------------------------------------
# 6. Repo-wide scripts/ scan (red/green unit tests + live repo scan)
# ---------------------------------------------------------------------------


def test_scripts_scan_catches_planted_unisolated_forms(tmp_path: Path) -> None:
    """Scanner flags unisolated heredocs, -c, -m, command substitutions, comments, and AST execv."""
    cases = {
        "unsafe-heredoc.sh": (
            "#!/usr/bin/env bash\n"
            "python3 - <<'PY'\n"
            "from lib.cicd.flow import status_entry\n"
            "PY\n"
        ),
        "unsafe-heredoc-in-cmdsub.sh": (
            "#!/usr/bin/env bash\n"
            'report="$(python3 - <<\'PY\'\n'
            "from lib.cicd.flow import status_entry\n"
            "PY\n"
            ')"\n'
        ),
        "unsafe-printf-cmdsub.sh": (
            "#!/usr/bin/env bash\n"
            'printf "%s\\n" "$(python3 -m lib.cicd)"\n'
        ),
        "unsafe-minus-c.sh": (
            "#!/usr/bin/env bash\n"
            "python3 -c 'import lib.security; lib.security.main()'\n"
        ),
        "unsafe-multiline-minus-c.sh": (
            "#!/usr/bin/env bash\n"
            "python3 -c '\n"
            "import sys\n"
            "from lib.security import audit\n"
            "'\n"
        ),
        "unsafe-minus-m.sh": (
            "#!/usr/bin/env bash\n"
            'PYTHONPATH="$REPO_ROOT:$PYTHONPATH" exec python3 -m lib.cpp_memory "$@"\n'
        ),
        "unsafe-bare-minus-p-exported-pp.sh": (
            "#!/usr/bin/env bash\n"
            'export PYTHONPATH="${REPO_ROOT}${PYTHONPATH:+:$PYTHONPATH}"\n'
            'exec python3 -P -m lib.cpp_memory "$@"\n'
        ),
        "unsafe-comment-pythonpath.sh": (
            "#!/usr/bin/env bash\n"
            'case "$root" in *:*) exit 2 ;; esac\n'
            '# PYTHONPATH="$root"\n'
            'exec python3 -P -m lib.cicd "$@"\n'
        ),
        "unsafe-pinned-pp-without-colon-guard.sh": (
            "#!/usr/bin/env bash\n"
            'PYTHONPATH="$REPO_ROOT" exec python3 -P -m lib.cpp_memory "$@"\n'
        ),
        "unsafe-cd-root-without-pythonpath.sh": (
            "#!/usr/bin/env bash\n"
            'report="$(cd "$root" && "$py" -m lib.cicd provider --path "$top")"\n'
        ),
        "unsafe-after-herestring-marker.sh": (
            "#!/usr/bin/env bash\n"
            'PROMPT="Read <<<LANES $LANES_TEXT LANES>>> carefully"\n'
            'exec python3 -m lib.evil "$@"\n'
        ),
        "unsafe-second-hop.sh": (
            "#!/usr/bin/env bash\n"
            "exec python3 -I - <<'PY'\n"
            "import os\n"
            "code = 'from lib.cicd.flow import status_entry'\n"
            "os.execv(str(runtime), [str(runtime), '-c', code, str(root)])\n"
            "PY\n"
        ),
        "unsafe-second-hop-multiline.sh": (
            "#!/usr/bin/env bash\n"
            "exec python3 -I - <<'PY'\n"
            "import os\n"
            "code = 'from lib.cicd.flow import status_entry'\n"
            "os.execv(\n"
            "    str(runtime),\n"
            "    [str(runtime), '-c', code, str(root)],\n"
            ")\n"
            "PY\n"
        ),
        "unsafe-second-hop-flag-after-c.sh": (
            "#!/usr/bin/env bash\n"
            "exec python3 -I - <<'PY'\n"
            "import os, sys\n"
            "os.execv(sys.executable, [sys.executable, '-c', 'import lib.cicd', '-I'])\n"
            "PY\n"
        ),
        "unsafe-second-hop-bare-p.sh": (
            "#!/usr/bin/env bash\n"
            "exec python3 -I - <<'PY'\n"
            "import os\n"
            "code = 'from lib.cicd.flow import status_entry'\n"
            "os.execv(str(runtime), [str(runtime), '-P', '-c', code, str(root)])\n"
            "PY\n"
        ),
    }
    for name, body in cases.items():
        p = tmp_path / name
        p.write_text(body, encoding="utf-8")
        hits = scan_script_for_unisolated_lib_imports(p, f"scripts/{name}")
        assert hits, f"scanner missed planted unisolated script {name}"


def test_scripts_scan_accepts_safe_forms_and_unrelated_shell_execv(tmp_path: Path) -> None:
    """Scanner accepts -I/-S, colon-guarded pinned -P (even with earlier export), cd+pin, and sh execv."""
    cases = {
        "safe-minus-i-s.sh": (
            "#!/usr/bin/env bash\n"
            "exec python3 -I -S - <<'PY'\n"
            "import os, sys\n"
            "code = 'import sys; sys.path.insert(0, sys.argv[1]); from lib.cicd.flow import status_entry'\n"
            "os.execv('/opt/venv/bin/python', ['/opt/venv/bin/python', '-I', '-c', code, '/opt/cpp'])\n"
            "PY\n"
        ),
        "safe-minus-p-pinned-overriding-export.sh": (
            "#!/usr/bin/env bash\n"
            'export PYTHONPATH="$PWD"\n'
            'case "$REPO_ROOT" in *:*) exit 2 ;; esac\n'
            'PYTHONPATH="$REPO_ROOT" exec python3 -P -m lib.cpp_memory "$@"\n'
        ),
        "safe-cd-root.sh": (
            "#!/usr/bin/env bash\n"
            'report="$(cd "$root" && PYTHONPATH="$root" "$py" -m lib.cicd provider --path "$top")"\n'
        ),
        "safe-unrelated-sh-execv.sh": (
            "#!/usr/bin/env bash\n"
            "exec python3 -I -S - <<'PY'\n"
            "import os\n"
            "from lib.cicd.flow import status_entry\n"
            "os.execv('/bin/sh', ['sh', '-c', 'true'])\n"
            "PY\n"
        ),
    }
    for name, body in cases.items():
        p = tmp_path / name
        p.write_text(body, encoding="utf-8")
        hits = scan_script_for_unisolated_lib_imports(p, f"scripts/{name}")
        assert hits == [], f"scanner falsely flagged safe script {name}: {hits}"


def test_scripts_scan_signature_exemptions_catch_stale_and_extra_hits(tmp_path: Path) -> None:
    """Signature-keyed exemptions reject both stale entries and additional unsafe launches in the same file."""
    exemption = frozenset({("scripts/cpp-memory", "python -m lib.cpp_memory")})

    # 1. Fixed script -> exemption becomes stale.
    fixed = tmp_path / "cpp-memory-fixed"
    fixed.write_text(
        "#!/usr/bin/env bash\n"
        'case "$REPO_ROOT" in *:*) exit 2 ;; esac\n'
        'PYTHONPATH="$REPO_ROOT" exec python3 -P -m lib.cpp_memory "$@"\n',
        encoding="utf-8",
    )
    hits_fixed = scan_script_for_unisolated_lib_imports(fixed, "scripts/cpp-memory")
    unexpected, stale = _evaluate_repo_scan(
        {"scripts/cpp-memory": hits_fixed} if hits_fixed else {}, exemption
    )
    assert unexpected == []
    assert stale == exemption

    # 2. Original exempt hit PLUS a second unisolated launch -> second launch is reported as unexpected.
    extra = tmp_path / "cpp-memory-extra"
    extra.write_text(
        "#!/usr/bin/env bash\n"
        'exec python3 -m lib.cpp_memory "$@"\n'
        'exec python3 -m lib.other_module "$@"\n',
        encoding="utf-8",
    )
    hits_extra = scan_script_for_unisolated_lib_imports(extra, "scripts/cpp-memory")
    unexpected2, stale2 = _evaluate_repo_scan({"scripts/cpp-memory": hits_extra}, exemption)
    assert stale2 == set()
    assert len(unexpected2) == 1 and "lib.other_module" in unexpected2[0]


def test_repo_scripts_have_no_unisolated_lib_imports() -> None:
    """Every non-.py script under scripts/ must isolate Python lib.* imports; stale exemptions fail."""
    violations_by_script: dict[str, list[tuple[str, str]]] = {}
    for p in sorted((ROOT / "scripts").rglob("*")):
        if not p.is_file() or p.suffix in _NON_CODE_SUFFIXES:
            continue
        rel = p.relative_to(ROOT).as_posix()
        hits = scan_script_for_unisolated_lib_imports(p, rel)
        if hits:
            violations_by_script[rel] = hits

    unexpected, stale_exemptions = _evaluate_repo_scan(
        violations_by_script, KNOWN_OUT_OF_LANE_EXEMPTIONS
    )
    assert unexpected == [], (
        "Unisolated Python lib.* import(s) found under scripts/:\n" + "\n".join(unexpected)
    )
    assert stale_exemptions == set(), (
        f"Stale KNOWN_OUT_OF_LANE_EXEMPTIONS entry(ies) are now isolated and must be removed: "
        f"{sorted(stale_exemptions)}"
    )


# ---------------------------------------------------------------------------
# 7. flow-finish-gate.sh colon-in-CPP_DIR defense in depth + Python -P hazard
# ---------------------------------------------------------------------------


def test_python_minus_p_trailing_colon_pythonpath_exposes_cwd_hazard(tmp_path: Path) -> None:
    """Unit measurement of the hazard: trailing-colon PYTHONPATH puts CWD on sys.path even with -P."""
    consumer = tmp_path / "consumer"
    (consumer / "lib" / "cicd").mkdir(parents=True)
    marker = consumer / "decoy_colon_ran.txt"
    (consumer / "lib" / "__init__.py").write_text("", encoding="utf-8")
    (consumer / "lib" / "cicd" / "__init__.py").write_text("", encoding="utf-8")
    (consumer / "lib" / "cicd" / "__main__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran', encoding='utf-8')\n",
        encoding="utf-8",
    )
    cpp_colon = tmp_path / "cpp:"
    cpp_colon.mkdir()
    env = _clean_env({"PYTHONPATH": str(cpp_colon)})
    res = subprocess.run(
        [sys.executable, "-P", "-m", "lib.cicd"],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert marker.is_file(), "expected trailing-colon PYTHONPATH to resolve consumer CWD under -P"


@requires_bash
def test_flow_finish_gate_refuses_colon_cpp_dir_before_creating_venv(tmp_path: Path) -> None:
    """Defense in depth: flow-finish-gate.sh refuses a colon CPP_DIR by name before uv creates .venv."""
    cpp_colon = tmp_path / "cpp:"
    cpp_colon.mkdir()
    for name in ("pyproject.toml", "uv.lock", "CLAUDE.md"):
        shutil.copy2(ROOT / name, cpp_colon / name)
    (cpp_colon / "lib").symlink_to(ROOT / "lib")

    consumer = tmp_path / "consumer"
    (consumer / "lib" / "cicd").mkdir(parents=True)
    (consumer / "Makefile").write_text("all:\n\t@true\n", encoding="utf-8")
    marker = consumer / "decoy_gate_ran.txt"
    (consumer / "lib" / "__init__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran', encoding='utf-8')\n",
        encoding="utf-8",
    )
    (consumer / "lib" / "cicd" / "__init__.py").write_text("", encoding="utf-8")
    (consumer / "lib" / "cicd" / "__main__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('main', encoding='utf-8')\n",
        encoding="utf-8",
    )

    env = _clean_env({"FLOW_GATE_CPP_DIR": str(cpp_colon)})
    res = subprocess.run(
        ["bash", str(FLOW_FINISH_GATE), "--check-summary"],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = res.stdout + res.stderr
    assert res.returncode == 1, combined
    assert "contains a colon" in res.stderr, combined
    assert "cannot be pinned on PYTHONPATH" in res.stderr, combined
    assert "FLOW_FINISH_GATE: fail" in res.stdout, combined
    assert not (cpp_colon / ".venv").exists(), "uv must not create .venv under a colon CPP_DIR"
    assert not marker.exists(), "consumer decoy lib/ must never run"
