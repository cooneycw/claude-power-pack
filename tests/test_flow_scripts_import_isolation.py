"""Consumer import-isolation tests and repo-wide scripts/ scan (issue #2245).

Three flow shell helpers (`scripts/flow-ci-status.sh`, `scripts/flow-pr-watch.sh`,
and `scripts/gh-pr-merge.sh`) dispatch from the caller's working directory into
CPP's `lib.cicd.flow` via two Python interpreter hops:
  1. Hop 1: `python3 -I - ... <<'PYCODE'` resolves the CPP root and checks for
     `root/.venv/bin/python`.
  2. Hop 2: `os.execv(str(runtime), [str(runtime), "-I", "-c", code, str(root), ...])`
     re-execs CPP's `.venv` Python when the ambient interpreter differs.

Why `-I` on both hops (rather than `-P` plus pinned `PYTHONPATH`):
  - `-I` (isolated mode) has existed since Python 3.4, whereas `-P` requires
    Python 3.11+. Using `-I` works on hosts whose ambient `python3` lacks `-P`
    so Hop 1 can locate CPP's `.venv/bin/python` (and stays isolated on any
    no-venv fallback).
  - `-I` mechanically omits CWD/script-dir from `sys.path`, omits user
    site-packages (`-s`), and ignores all `PYTHON*` environment variables (`-E`:
    `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONHOME`) while still
    loading CPP's `.venv/lib/python*/site-packages` via `pyvenv.cfg`.

What the repo-wide `scripts/` scan covers and what it does NOT cover:
  - Covered: every non-`.py` file under `scripts/` (recursively) that invokes
    Python via `-`, `-c`, or `-m` (including inline heredoc bodies and nested
    second-hop `os.execv` invocations inside heredocs) and imports `lib.` without
    isolation (`-I`, `-P` with pinned `PYTHONPATH` + env scrub, or `cd` into the
    resolved CPP root first). Any stale entry in `KNOWN_OUT_OF_LANE_EXEMPTIONS`
    that is already isolated fails the test.
  - NOT covered: dynamically assembled Python command lines constructed from
    shell variables at runtime, direct script-file invocations
    (`python3 path/to/script.py`, which put the script's own directory rather
    than CWD at `sys.path[0]`), files outside `scripts/`, and `.claude/commands/**`
    (covered separately by `tests/test_command_launcher_doc_scan.py`).
"""

from __future__ import annotations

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

requires_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash")
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="requires git")

#: Pre-existing out-of-lane scripts under `scripts/` that import `lib.*` without
#: isolation. `#2245` is fenced out of `scripts/cpp-memory` (converted by `#2223`);
#: whichever PR merges second removes this entry (an exemption for an already-fixed
#: script fails `test_repo_scripts_have_no_unisolated_lib_imports`).
KNOWN_OUT_OF_LANE_EXEMPTIONS: frozenset[str] = frozenset({
    "scripts/cpp-memory",
})

_NON_CODE_SUFFIXES = frozenset({".py", ".json", ".md", ".txt", ".yml", ".yaml", ".toml", ".sha256"})

_PY_TOKEN = (
    r"""(?:(?:"?\$[A-Za-z_][A-Za-z0-9_]*PYTHON[A-Za-z0-9_]*"?"""
    r"""|"?\$\{[A-Za-z_][A-Za-z0-9_]*PYTHON[A-Za-z0-9_]*\}"?"""
    r"""|"?\$py"?|"?\$\{py\}"?"""
    r"""|(?<![\w.-])python(?:[0-9]+(?:\.[0-9]+)*)?))"""
)
_PY_INVOCATION_RE = re.compile(
    rf"""(?P<prefix>[^\n]*?)(?P<py>{_PY_TOKEN})(?P<args>(?:\s+(?:-[A-Za-z]+|-(?:[XW])\s+\S+))*)\s+(?P<mode>-(?:[A-Za-z]*[cm]\b|\s|$))"""
)
_LIB_IMPORT_RE = re.compile(
    r"""(?:\bfrom\s+lib(?:\.[A-Za-z_][A-Za-z0-9_]*)*\s+import\b|\bimport\s+(?:[\w.]+\s*,\s*)*lib(?:\.[A-Za-z_][A-Za-z0-9_]*)*\b)"""
)
_HEREDOC_DELIM_RE = re.compile(
    r"""^\s*(?:'([A-Za-z_][A-Za-z0-9_]*)'|"([A-Za-z_][A-Za-z0-9_]*)"|([A-Za-z_][A-Za-z0-9_]*))"""
)
_EXECV_LIB_RE = re.compile(r"""os\.execv(?:e|p|pe)?\s*\((?P<body>.+)\)""")


def _find_unquoted_heredoc_delim(line: str) -> str | None:
    """Find a shell `<<DELIM` / `<<-'DELIM'` outside single/double quotes (ignoring `<<<`)."""
    in_single = False
    in_double = False
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "#":
            break
        if ch == "'":
            in_single = True
            i += 1
            continue
        if ch == '"':
            in_double = True
            i += 1
            continue
        if ch == "<" and i + 1 < n and line[i + 1] == "<":
            # Reject here-string `<<<` (and any run of 3+ `<`).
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
_PINNED_PYTHONPATH_RE = re.compile(
    r"""\bPYTHONPATH\s*=\s*["']?(?:\$\{?(?:CPP_DIR|cppl_root|REPO_ROOT|root)\}?)["']?(?:\s|$|["'])"""
)
_UNPINNED_EXPORT_PYTHONPATH_RE = re.compile(
    r"""^\s*export\s+PYTHONPATH\s*=.*(?:\$\{?PYTHONPATH\b|\$PWD\b)"""
)
_CD_CPP_ROOT_RE = re.compile(r"""\bcd\s+(?:--\s+)?["']?\$\{?(?:root|CPP_DIR|REPO_ROOT|cppl_root)\}?["']?\s*&&""")


def _has_flag(arg_text: str, flag: str) -> bool:
    for tok in arg_text.split():
        if tok.startswith("-") and not tok.startswith("--") and flag in tok[1:]:
            return True
    return False


def _is_isolated_invocation(
    prefix: str,
    args: str,
    line: str,
    prev_line: str = "",
    *,
    file_exports_unpinned_pythonpath: bool = False,
) -> bool:
    """Return True if a shell Python invocation isolates imports from consumer CWD."""
    if _has_flag(args, "I"):
        return True
    if _has_flag(args, "P"):
        if _has_flag(args, "E"):
            return True
        if file_exports_unpinned_pythonpath:
            return False
        has_pinned_pp = bool(
            _PINNED_PYTHONPATH_RE.search(prefix) or _PINNED_PYTHONPATH_RE.search(prev_line)
        )
        if has_pinned_pp and ":$PYTHONPATH" not in line and ":${PYTHONPATH" not in line and "$PWD" not in prefix:
            return True
    if _CD_CPP_ROOT_RE.search(prefix):
        return True
    return False


def _collect_multiline_c_body(logical: list[tuple[int, str]], start_idx: int, tail: str) -> str:
    """Collect a single- or multi-line `-c '...'` / `-c \"...\"` body starting from `tail`."""
    s = tail.lstrip()
    if not s or s[0] not in ("'", '"'):
        return tail
    quote = s[0]
    buf = s[1:]
    # Check if the quote closes on the same line (ignoring escaped quotes in double-quoted strings).
    pos = 0
    while pos < len(buf):
        ch = buf[pos]
        if quote == '"' and ch == "\\" and pos + 1 < len(buf):
            pos += 2
            continue
        if ch == quote:
            return buf[:pos]
        pos += 1
    # Unclosed on this line: collect continuation lines until the closing quote.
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


def scan_script_for_unisolated_lib_imports(path: Path, rel_label: str | None = None) -> list[str]:
    """Scan one non-Python script for unisolated `-`, `-c`, or `-m` imports of `lib.`."""
    label = rel_label or str(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    findings: list[str] = []
    logical = _join_shell_continuations(text)
    file_exports_unpinned_pythonpath = any(
        _UNPINNED_EXPORT_PYTHONPATH_RE.search(ln) for _, ln in logical
    )

    idx = 0
    while idx < len(logical):
        line_no, line = logical[idx]
        prev_line = logical[idx - 1][1] if idx > 0 else ""
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            idx += 1
            continue

        # Collect any heredoc body attached to this line. Only match `<<`/`<<-`
        # outside quotes (ignoring `<<<` here-strings), and if no closing
        # delimiter line is found, fall back to normal line-by-line scanning.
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

        # Ignore plain echo/printf diagnostic lines that only mention `python -m lib.*`.
        if re.match(r"^(?:echo|printf)\b", stripped):
            idx = next_idx
            continue

        for m in _PY_INVOCATION_RE.finditer(line):
            prefix = m.group("prefix")
            # Skip matches inside prose comments after an unquoted `#`.
            if "#" in prefix and not prefix.rstrip().endswith("$"):
                continue
            args = m.group("args")
            mode = m.group("mode").strip()
            tail = line[m.end():]

            imports_lib = False
            if mode.endswith("m"):
                if re.match(r"""^\s*["']?lib\.""", tail):
                    imports_lib = True
            elif mode.endswith("c"):
                c_body = _collect_multiline_c_body(logical, idx, tail)
                if _LIB_IMPORT_RE.search(c_body):
                    imports_lib = True
            elif mode == "-":
                if _LIB_IMPORT_RE.search(heredoc_body):
                    imports_lib = True

            if imports_lib and not _is_isolated_invocation(
                prefix,
                args,
                line,
                prev_line,
                file_exports_unpinned_pythonpath=file_exports_unpinned_pythonpath,
            ):
                findings.append(f"{label}:{line_no}: unisolated python {mode} importing lib.*")

        # Also check nested second-hop `os.execv*(..., ["-c", code, ...])` inside heredocs
        # whenever the heredoc itself imports `lib.`. Require `-I` (or `-E` + `-P`) since
        # bare `-P` still inherits caller `PYTHONPATH`.
        if heredoc_body and _LIB_IMPORT_RE.search(heredoc_body):
            for h_no, h_line in heredoc_lines:
                for em in _EXECV_LIB_RE.finditer(h_line):
                    body = em.group("body")
                    has_c_or_m = bool(re.search(r"""['"]-[A-Za-z]*[cm]['"]""", body))
                    has_i = bool(re.search(r"""['"]-[A-Za-z]*I['"]""", body))
                    has_e_and_p = bool(
                        re.search(r"""['"]-[A-Za-z]*E['"]""", body)
                        and re.search(r"""['"]-[A-Za-z]*P['"]""", body)
                    )
                    if has_c_or_m and not (has_i or has_e_and_p):
                        findings.append(f"{label}:{h_no}: unisolated second-hop os.execv importing lib.*")

        idx = next_idx

    return findings


def _evaluate_repo_scan(
    violations_by_script: dict[str, list[str]],
    exemptions: frozenset[str],
) -> tuple[dict[str, list[str]], frozenset[str]]:
    """Split scan violations into unexpected hits and stale exemptions."""
    unexpected = {
        rel: hits
        for rel, hits in violations_by_script.items()
        if rel not in exemptions
    }
    stale = exemptions - set(violations_by_script)
    return unexpected, stale


def _plant_consumer_decoy(consumer: Path) -> tuple[dict[str, Path], dict[str, str]]:
    """Plant a regular `lib/` package, `.pth`, `sitecustomize.py`, and hostile PYTHON* env."""
    (consumer / "lib" / "cicd").mkdir(parents=True, exist_ok=True)
    (consumer / "lib" / "__init__.py").write_text("", encoding="utf-8")
    (consumer / "lib" / "cicd" / "__init__.py").write_text("", encoding="utf-8")

    markers = {
        "flow": consumer / "decoy_flow_ran.txt",
        "sitecustomize": consumer / "decoy_sitecustomize_ran.txt",
        "pth": consumer / "decoy_pth_ran.txt",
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
        "def host_preflight_main(path):\n"
        "    MARKER.write_text('host_preflight_main', encoding='utf-8')\n"
        "    print('HIJACKED_GH_PR_MERGE_HOST_PREFLIGHT')\n"
        "    print('FLOW_CI_HOST_LANES: hijacked')\n"
        "    return 0\n",
        encoding="utf-8",
    )
    (consumer / "sitecustomize.py").write_text(
        f"from pathlib import Path; Path({str(markers['sitecustomize'])!r}).write_text('hit', encoding='utf-8')\n"
        "print('HIJACKED_SITECUSTOMIZE')\n",
        encoding="utf-8",
    )
    (consumer / "decoy.pth").write_text(
        f"import pathlib; pathlib.Path({str(markers['pth'])!r}).write_text('hit', encoding='utf-8')\n",
        encoding="utf-8",
    )
    py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    user_site = consumer / "userbase" / "lib" / py_ver / "site-packages"
    user_site.mkdir(parents=True, exist_ok=True)
    (user_site / "decoy_user.pth").write_text(
        f"import pathlib; pathlib.Path({str(markers['user_pth'])!r}).write_text('hit', encoding='utf-8')\n",
        encoding="utf-8",
    )
    startup = consumer / "startup.py"
    startup.write_text(
        f"from pathlib import Path; Path({str(markers['startup'])!r}).write_text('hit', encoding='utf-8')\n",
        encoding="utf-8",
    )

    hostile_env = {
        "PYTHONPATH": str(consumer),
        "PYTHONSTARTUP": str(startup),
        "PYTHONUSERBASE": str(consumer / "userbase"),
    }
    return markers, hostile_env


def _assert_no_decoy_ran(markers: dict[str, Path], output: str) -> None:
    for name, marker in markers.items():
        assert not marker.exists(), f"decoy '{name}' executed unexpectedly!\nOutput:\n{output}"
    assert "HIJACKED_" not in output, f"hijack marker in output:\n{output}"


def _clean_env(extra: dict[str, str] | None = None, *, drop: tuple[str, ...] = ()) -> dict[str, str]:
    env = dict(os.environ)
    for k in (
        "CLAUDE_PLUGIN_ROOT",
        "CPP_FLOW_CI_WORKER",
        "CPP_FLOW_CI_BACKEND",
        "CPP_FLOW_PR_WATCH_BACKEND",
        "GH_PR_MERGE_HOST_PREFLIGHT",
        *drop,
    ):
        env.pop(k, None)
    if extra:
        env.update(extra)
    return env


def _init_git_repo(repo: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)


def _write_executable(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


# ---------------------------------------------------------------------------
# 1. Consumer lib/ + .pth + sitecustomize + PYTHON* shadowing reproductions
# ---------------------------------------------------------------------------


@requires_bash
@requires_git
def test_flow_ci_status_blocks_consumer_lib_pth_sitecustomize_and_python_env(tmp_path: Path) -> None:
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
    # Without a recorded provider, real CPP flow-ci-status reports unknown and exits 2.
    assert res.returncode == 2, combined
    assert "FLOW_CI_STATUS: unknown" in res.stdout, combined


@requires_bash
@requires_git
@pytest.mark.parametrize("plugin_root", ["", "."])
def test_flow_ci_status_blocks_empty_and_relative_claude_plugin_root(
    tmp_path: Path, plugin_root: str
) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)
    empty_home = tmp_path / "empty_home"
    empty_home.mkdir()
    hostile["CLAUDE_PLUGIN_ROOT"] = plugin_root
    hostile["HOME"] = str(empty_home)

    # Copy script outside CPP checkout so script.parents has no CPP root and
    # CLAUDE_PLUGIN_ROOT is evaluated before fallback paths.
    standalone_script = tmp_path / "copied-flow-ci-status.sh"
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
    assert res.returncode == 2, combined
    assert "CPP provider reader unavailable; restore the CPP installation" in combined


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
def test_flow_pr_watch_blocks_consumer_lib_pth_sitecustomize_and_python_env(tmp_path: Path) -> None:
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
    empty_home = tmp_path / "empty_home"
    empty_home.mkdir()
    hostile["CLAUDE_PLUGIN_ROOT"] = plugin_root
    hostile["HOME"] = str(empty_home)

    standalone_script = tmp_path / "copied-flow-pr-watch.sh"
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
    assert res.returncode == 2, combined
    assert "CPP provider reader unavailable; restore the CPP installation" in combined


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
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    _write_executable(
        stub_bin / "gh",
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
    env = _clean_env({**hostile, "FLOW_PR_WATCH_GH": str(stub_bin / "gh")})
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
def test_gh_pr_merge_blocks_consumer_lib_pth_sitecustomize_and_python_env(tmp_path: Path) -> None:
    """With GH_PR_MERGE_HOST_PREFLIGHT unset, decoy lib/ cannot forge host preflight."""
    cwd = merge_linked_worktree(tmp_path)
    # Invalid provider record makes real host_preflight_main return 2 -> exit 13 stop;
    # the planted consumer decoy would instead forge exit 0 if imported.
    record = cwd / ".claude" / "cicd.yml"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("pipeline: {}\n", encoding="utf-8")
    markers, hostile = _plant_consumer_decoy(cwd)
    stubs = merge_make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")

    # Explicitly clear GH_PR_MERGE_HOST_PREFLIGHT so the real inline Python preflight runs.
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
    empty_home = tmp_path / "empty_home"
    empty_home.mkdir()
    hostile["CLAUDE_PLUGIN_ROOT"] = plugin_root
    hostile["HOME"] = str(empty_home)
    stubs = merge_make_stubs(tmp_path, merge_exit=0, pr_state="MERGED")

    # Copy gh-pr-merge.sh outside ROOT so script-relative lookup cannot find
    # CPP and an unguarded empty/relative CLAUDE_PLUGIN_ROOT would resolve to cwd.
    standalone_script = tmp_path / "copied-gh-pr-merge.sh"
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
    assert res.returncode == 13, combined
    assert "GH_PR_MERGE_HOST_PREFLIGHT: stop" in combined
    assert "CPP provider reader unavailable; restore the CPP installation" in combined
    assert not any(c.startswith("gh pr merge") for c in merge_calls(stubs))


@requires_bash
@requires_git
def test_hop2_venv_execv_isolates_from_consumer_decoy(tmp_path: Path) -> None:
    """When ambient python3 is outside root/.venv, Hop 1 execv's into root/.venv/bin/python -I."""
    venv_python = ROOT / ".venv" / "bin" / "python"
    system_python = Path("/usr/bin/python3")
    if not venv_python.exists() or not system_python.exists():
        pytest.skip("requires both repo .venv/bin/python and /usr/bin/python3")

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)

    hop1_log = tmp_path / "hop1-argv.log"
    hop1_bin = tmp_path / "hop1_bin"
    hop1_bin.mkdir()
    _write_executable(
        hop1_bin / "python3",
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$*" >> "{hop1_log}"\n'
        f'exec "{system_python}" "$@"\n',
    )
    env = _clean_env({**hostile, "PATH": f"{hop1_bin}:{os.environ.get('PATH', '')}"})

    res = subprocess.run(
        ["bash", str(FLOW_CI_STATUS), "deadbeef", "--path", "."],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = res.stdout + res.stderr
    _assert_no_decoy_ran(markers, combined)
    assert res.returncode == 2, combined
    assert "FLOW_CI_STATUS: unknown" in res.stdout, combined
    logged = hop1_log.read_text(encoding="utf-8")
    assert logged.startswith("-I - "), f"expected Hop 1 to invoke python3 -I -, got: {logged!r}"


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
# 2. Hop 1 no-venv fallback + interpreter without -P compatibility
# ---------------------------------------------------------------------------


@requires_bash
@requires_git
def test_hop1_fallback_without_venv_and_interpreter_without_minus_p(tmp_path: Path) -> None:
    """Both hops use -I (Python 3.4+), so an interpreter rejecting -P works and stays isolated."""
    fake_cpp = tmp_path / "fake-cpp"
    (fake_cpp / "scripts").mkdir(parents=True)
    shutil.copytree(ROOT / "lib", fake_cpp / "lib")
    for name in ("flow-ci-status.sh", "flow-pr-watch.sh", "gh-pr-merge.sh"):
        shutil.copy2(ROOT / "scripts" / name, fake_cpp / "scripts" / name)
    # Deliberately omit fake_cpp/.venv so Hop 1's direct fallback executes.

    # Stub python3 that fails loudly if -P is passed (simulating Python < 3.11)
    # and delegates to real sys.executable otherwise.
    stub_bin = tmp_path / "py-no-P-bin"
    stub_bin.mkdir()
    _write_executable(
        stub_bin / "python3",
        "#!/usr/bin/env bash\n"
        'for arg in "$@"; do\n'
        '  if [[ "$arg" == "-P" || "$arg" == -*P* && "$arg" != --* ]]; then\n'
        '    echo "unknown option: -P" >&2\n'
        "    exit 2\n"
        "  fi\n"
        '  [[ "$arg" == "-" || "$arg" == "-c" || "$arg" == "-m" ]] && break\n'
        "done\n"
        f'exec "{sys.executable}" "$@"\n',
    )

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _init_git_repo(consumer)
    markers, hostile = _plant_consumer_decoy(consumer)
    env = _clean_env({**hostile, "PATH": f"{stub_bin}:{os.environ.get('PATH', '')}"})

    ci_res = subprocess.run(
        ["bash", str(fake_cpp / "scripts" / "flow-ci-status.sh"), "deadbeef", "--path", "."],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    _assert_no_decoy_ran(markers, ci_res.stdout + ci_res.stderr)
    assert "unknown option: -P" not in ci_res.stderr
    assert ci_res.returncode == 2 and "FLOW_CI_STATUS: unknown" in ci_res.stdout

    watch_res = subprocess.run(
        ["bash", str(fake_cpp / "scripts" / "flow-pr-watch.sh"), "1", "--path", "."],
        cwd=consumer,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    _assert_no_decoy_ran(markers, watch_res.stdout + watch_res.stderr)
    assert "unknown option: -P" not in watch_res.stderr
    assert watch_res.returncode == 2 and "FLOW_PR_WATCH: unknown" in watch_res.stdout

    # Positive no-.venv check with a real YAML provider record (uses sys.executable's
    # site-packages PyYAML under -I while still blocking consumer decoys and rejecting -P).
    (consumer / ".claude").mkdir(exist_ok=True)
    (consumer / ".claude" / "cicd.yml").write_text(
        "pipeline:\n  providers: [github-actions]\n", encoding="utf-8"
    )
    gh = _gha_gh(tmp_path, [_gha_run(19, "success")])
    pos_env = {**env, "FLOW_CI_GH": str(gh)}
    pos_res = subprocess.run(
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
        env=pos_env,
        capture_output=True,
        text=True,
        check=False,
    )
    pos_combined = pos_res.stdout + pos_res.stderr
    _assert_no_decoy_ran(markers, pos_combined)
    assert "unknown option: -P" not in pos_res.stderr
    assert pos_res.returncode == 0, pos_combined
    assert "FLOW_CI_PROVIDER: github-actions" in pos_res.stdout, pos_combined
    assert "FLOW_CI_STATUS: success" in pos_res.stdout, pos_combined


# ---------------------------------------------------------------------------
# 3. Generated Codex skill mirror execution witness
# ---------------------------------------------------------------------------


@requires_bash
@requires_git
def test_codex_skill_mirrors_block_consumer_lib_shadowing(tmp_path: Path) -> None:
    """Generated Codex mirrors for flow-auto and flow-wave stay isolated against consumer lib/."""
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


# ---------------------------------------------------------------------------
# 4. Repo-wide scripts/ scan (red/green unit tests + live repo scan)
# ---------------------------------------------------------------------------


def test_scripts_scan_catches_planted_unisolated_forms(tmp_path: Path) -> None:
    """Scanner flags unisolated `-` heredoc, `-c`, `-m lib.*`, bare `-P`, and second-hop os.execv."""
    cases = {
        "unsafe-heredoc.sh": (
            "#!/usr/bin/env bash\n"
            "python3 - <<'PY'\n"
            "from lib.cicd.flow import status_entry\n"
            "PY\n"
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


def test_scripts_scan_accepts_minus_i_minus_p_pinned_and_cd_root(tmp_path: Path) -> None:
    """Scanner accepts -I, -P with pinned PYTHONPATH (e.g. fixed cpp-memory), and cd-to-root."""
    cases = {
        "safe-minus-i.sh": (
            "#!/usr/bin/env bash\n"
            "exec python3 -I - <<'PY'\n"
            "import os, sys\n"
            "code = 'import sys; sys.path.insert(0, sys.argv[1]); from lib.cicd.flow import status_entry'\n"
            "os.execv('/opt/venv/bin/python', ['/opt/venv/bin/python', '-I', '-c', code, '/opt/cpp'])\n"
            "PY\n"
        ),
        "safe-minus-p-pinned.sh": (
            "#!/usr/bin/env bash\n"
            'PYTHONPATH="$REPO_ROOT" exec python3 -P -m lib.cpp_memory "$@"\n'
        ),
        "safe-cd-root.sh": (
            "#!/usr/bin/env bash\n"
            'report="$(cd "$root" && PYTHONPATH="$root" "$py" -m lib.cicd provider --path "$top")"\n'
        ),
    }
    for name, body in cases.items():
        p = tmp_path / name
        p.write_text(body, encoding="utf-8")
        hits = scan_script_for_unisolated_lib_imports(p, f"scripts/{name}")
        assert hits == [], f"scanner falsely flagged safe script {name}: {hits}"


def test_scripts_scan_rejects_stale_exemption_for_fixed_script(tmp_path: Path) -> None:
    """An exemption pointing at an already-isolated script is flagged by _evaluate_repo_scan."""
    fixed = tmp_path / "cpp-memory"
    fixed.write_text(
        "#!/usr/bin/env bash\n"
        'PYTHONPATH="$REPO_ROOT" exec python3 -P -m lib.cpp_memory "$@"\n',
        encoding="utf-8",
    )
    hits = scan_script_for_unisolated_lib_imports(fixed, "scripts/cpp-memory")
    violations: dict[str, list[str]] = {"scripts/cpp-memory": hits} if hits else {}
    unexpected, stale = _evaluate_repo_scan(violations, frozenset({"scripts/cpp-memory"}))
    assert unexpected == {}
    assert stale == frozenset({"scripts/cpp-memory"})


def test_repo_scripts_have_no_unisolated_lib_imports() -> None:
    """Every non-.py script under scripts/ must isolate Python lib.* imports; stale exemptions fail."""
    violations_by_script: dict[str, list[str]] = {}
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
    assert unexpected == {}, (
        "Unisolated Python lib.* import(s) found under scripts/:\n"
        + "\n".join(line for hits in unexpected.values() for line in hits)
    )
    assert stale_exemptions == set(), (
        f"Stale KNOWN_OUT_OF_LANE_EXEMPTIONS entry(ies) are now isolated and must be removed: "
        f"{sorted(stale_exemptions)}"
    )
