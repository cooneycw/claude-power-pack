#!/usr/bin/env python3
#: HOST-SURFACE: none - reads PATH and environment-variable NAMES only; writes nothing
"""Detect an optional harness for /cpp:init without installing anything (#2111).

`detect <harness>` prints exactly one `HARNESS_PROBE: present|absent <label>`
line and, only when absent, `HARNESS_INSTALL:` guidance (the agy text spans
several lines), and exits 0 in both states:
an absent harness is a supported install, never an error. It looks only on
the caller's PATH, so a CLI installed outside that PATH reads as absent.

`copilot-endpoint` classifies ANTHROPIC_BASE_URL as https, loopback or other
without DNS resolution and prints only the host, never the path, query or
any credential. Copilot presence checks variable NAMES, never their values.

Exit 2 means a usage error; it is never a harness verdict.
"""

from __future__ import annotations

import importlib.util
import ipaddress
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

AGY_RUN = Path(__file__).resolve().parent.parent / "lib" / "agy_run.py"


def _agy_run():
    """lib/agy_run.py, the module the agy status check uses: its pin, its version-token
    pattern and its restricted child environment are the probe's too (one definition)."""
    spec = importlib.util.spec_from_file_location("cpp_probe_agy_run", AGY_RUN)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise RuntimeError(f"cannot load {AGY_RUN}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module by name
    spec.loader.exec_module(module)
    return module


def agy_pinned_version() -> str:
    return _agy_run().AGY_PINNED_VERSION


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
            guidance = guidance.format(version=agy_pinned_version())
        print(f"HARNESS_INSTALL: {guidance}")
    return 0


def copilot_endpoint() -> int:
    if "ANTHROPIC_BASE_URL" not in os.environ or not os.environ["ANTHROPIC_BASE_URL"]:
        print("COPILOT_ENDPOINT: unset")
        return 0
    try:
        parts = urlsplit(os.environ["ANTHROPIC_BASE_URL"])
        host = parts.hostname or ""
    except ValueError:
        print("COPILOT_ENDPOINT: other host=unparseable")
        return 0
    # The verdict reads the host exactly as parsed: sanitising first could turn
    # `local_host` into `localhost` and skip the confirmation (#2111 review).
    verdict = "other"
    if parts.scheme == "https":
        verdict = "https"
    elif parts.scheme == "http":
        if host == "localhost":
            verdict = "loopback"
        else:
            try:
                if ipaddress.ip_address(host).is_loopback:
                    verdict = "loopback"
            except ValueError:
                pass
    shown = "".join(ch for ch in host if ch.isalnum() or ch in ".-:")[:255] or "unknown"
    if shown != host:
        # A host the display had to alter is never shown as if it were another host.
        verdict, shown = "other", "unprintable"
    print(f"COPILOT_ENDPOINT: {verdict} host={shown}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "detect" and argv[1] in HARNESSES:
        return detect(argv[1])
    if argv == ["copilot-endpoint"]:
        return copilot_endpoint()
    print("usage: cpp-harness-probe.py detect <" + "|".join(HARNESSES) + "> | copilot-endpoint", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
