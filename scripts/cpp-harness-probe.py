#!/usr/bin/env python3
#: HOST-SURFACE: none - reads PATH, environment-variable NAMES and the two runner links only; writes nothing
"""Detect an optional harness for /cpp:init without installing anything (#2111).

`detect <harness>` prints exactly one `HARNESS_PROBE: present|absent <label>`
line and, only when absent, `HARNESS_INSTALL:` guidance (the agy text spans
several lines), and exits 0 in both states:
an absent harness is a supported install, never an error. It looks only on
the caller's PATH, so a CLI installed outside that PATH reads as absent.

`classify <harness>` reads `detect` output on stdin and prints exactly one of
`present`, `absent` or `unverified`: the one grammar every reader of a verdict
uses (/cpp:init's gates, the receipt writer, the #1894 walkthrough). Anything
but a single verdict line in the producer's own form is `unverified`.

`runner-links --cpp-dir DIR` checks that ~/.claude/scripts/{agy,copilot}-run.py
resolve (every component, strictly) to DIR's own executable runners; exit 1
names each that does not. It is the one check /cpp:init and the walkthrough run.

Copilot presence checks variable NAMES, never their values.

Exit 2 means a usage error; it is never a harness verdict.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

AGY_RUN = Path(__file__).resolve().parent.parent / "lib" / "agy_run.py"


def _agy_run():
    """lib/agy_run.py, the module the agy status check uses: its measured version set,
    its version-token pattern and its restricted child environment are the probe's too
    (one definition)."""
    spec = importlib.util.spec_from_file_location("cpp_probe_agy_run", AGY_RUN)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise RuntimeError(f"cannot load {AGY_RUN}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module by name
    spec.loader.exec_module(module)
    return module


def agy_measured_versions() -> tuple[str, ...]:
    return _agy_run().AGY_MEASURED_VERSIONS


def agy_qualified_versions() -> str:
    return _agy_run().measured_versions_label()


def agy_version(binary: str) -> str:
    """`agy --version` as agy-run observes it: the restricted child environment with
    automatic updates disabled, a private empty cwd, no stdin, and only a lone
    recognised version token on stdout; anything else reads `unknown`."""
    agy_run = _agy_run()
    try:
        with tempfile.TemporaryDirectory(prefix="cpp-probe-agy-") as cwd:
            result = subprocess.run([binary, "--version"], capture_output=True, timeout=10,
                                    env=agy_run.child_env(dict(os.environ)), cwd=cwd,
                                    stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    text = (result.stdout or b"").decode("utf-8", errors="replace").strip()
    if result.returncode != 0 or not agy_run._VERSION_TOKEN_RE.fullmatch(text):
        return "unknown"
    return text


# The owner's install text (#2111 Q1), verbatim. CPP only prints it when the probe
# reads agy absent; it never runs the installer.
AGY_INSTALL_GUIDANCE = (
    "Antigravity CLI (agy) is not installed. Install it with Google's official installer:\n"
    "   macOS/Linux:  curl -fsSL https://antigravity.google/cli/install.sh | bash\n"
    "   Windows:      see https://antigravity.google/docs/cli/overview\n"
    "Then run `agy` once to sign in (Google Sign-In; on SSH it prints a login URL), and re-run /cpp:init.\n"
    "CPP is qualified against agy {version}."
)
COPILOT_NAMES = ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN")
# harness -> (binary on PATH, label in the verdict line, install guidance)
HARNESSES = {
    "codex": ("codex", "codex", "npm install -g @openai/codex"),
    "qwen": ("qwen", "qwen", "npm install -g @qwen-code/qwen-code"),
    "gemma": ("opencode", "opencode", "npm install -g opencode-ai"),
    "agy": ("agy", "agy", AGY_INSTALL_GUIDANCE),
    "copilot": ("claude", "copilot-gateway",
                "set ANTHROPIC_BASE_URL and ANTHROPIC_AUTH_TOKEN for a Copilot gateway; see /copilot:help"),
}


def absent_line(harness: str) -> str:
    return f"HARNESS_PROBE: absent {HARNESSES[harness][1]}"


def version(binary: str) -> str:
    try:
        result = subprocess.run([binary, "--version"], capture_output=True, timeout=10,
                                stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    out = (result.stdout or result.stderr).decode("utf-8", errors="replace")
    first = out.strip().splitlines()
    text = first[0] if first and result.returncode == 0 else "unknown"
    return "".join(ch for ch in text if ch.isprintable())[:80] or "unknown"


def detect(harness: str) -> int:
    binary, label, guidance = HARNESSES[harness]
    found = shutil.which(binary)
    present = found is not None
    detail = ""
    if harness == "copilot":
        # Names only: a value is never read, compared or printed.
        present = present and all(name in os.environ for name in COPILOT_NAMES)
    elif found is not None:
        # Absolute before agy_version() changes into its private cwd: PATH may be relative.
        found = str(Path(found).absolute())
        detail = f" {agy_version(found) if harness == 'agy' else version(found)}"
    print(f"HARNESS_PROBE: {'present' if present else 'absent'} {label}{detail}")
    if not present:
        # Install guidance is shown only for an absent harness. Its first line carries the
        # HARNESS_INSTALL: prefix; any further lines follow it verbatim.
        if harness == "agy":
            guidance = guidance.format(version=agy_qualified_versions())
        print(f"HARNESS_INSTALL: {guidance}")
    return 0


def verdict_grammar(harness: str) -> re.Pattern[str]:
    """The producer's own verdict forms for `harness`, as one pattern (#2111 pass 6)."""
    label = HARNESSES[harness][1]
    if harness == "agy":
        token = _agy_run()._VERSION_TOKEN_RE.pattern.removeprefix(r"\A").removesuffix(r"\Z")
        present = rf"present {re.escape(label)} (?:unknown|{token})"
    elif harness == "copilot":
        present = rf"present {re.escape(label)}"
    else:
        present = rf"present {re.escape(label)} [^\n]+"
    return re.compile(rf"HARNESS_PROBE: (?:(?P<present>{present})|(?P<absent>absent {re.escape(label)}))")


def classify(harness: str, text: str) -> str:
    """`present`, `absent` or `unverified`: exactly one verdict line, matched whole."""
    verdicts = [line for line in text.splitlines() if line.startswith("HARNESS_PROBE: ")]
    if len(verdicts) != 1:
        return "unverified"
    match = verdict_grammar(harness).fullmatch(verdicts[0])
    if match is None:
        return "unverified"
    return "present" if match.group("present") else "absent"


RUNNERS = ("agy-run.py", "copilot-run.py")


def runner_links(cpp_dir: str) -> int:
    """Each runner link must resolve strictly to this checkout's executable runner (#2111)."""
    failed = 0
    scripts = Path.home() / ".claude" / "scripts"
    for runner in RUNNERS:
        try:
            expected = (Path(cpp_dir) / "scripts" / runner).resolve(strict=True)
            actual = (scripts / runner).resolve(strict=True)
        except (OSError, RuntimeError):
            expected = actual = None
        ok = (expected is not None and actual == expected and expected.is_file()
              and os.access(scripts / runner, os.X_OK))
        if not ok:
            print(f"  WARNING: ~/.claude/scripts/{runner} does not resolve to this checkout's executable "
                  "runner (stale, dangling, missing or not executable)")
            failed += 1
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "detect" and argv[1] in HARNESSES:
        return detect(argv[1])
    if len(argv) == 2 and argv[0] == "classify" and argv[1] in HARNESSES:
        print(classify(argv[1], sys.stdin.read()))
        return 0
    if len(argv) == 3 and argv[0] == "runner-links" and argv[1] == "--cpp-dir" and argv[2]:
        return runner_links(argv[2])
    usage = "detect <" + "|".join(HARNESSES) + "> | classify <harness> | runner-links --cpp-dir DIR"
    print("usage: cpp-harness-probe.py " + usage, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
