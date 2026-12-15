#!/usr/bin/env python3
#: HOST-SURFACE: none - reads PATH and environment-variable NAMES only; writes nothing
"""Detect an optional harness for /cpp:init without installing anything (#2111).

`detect <harness>` prints exactly one `HARNESS_PROBE: present|absent <label>`
line and one `HARNESS_INSTALL:` guidance line, and exits 0 in both states:
an absent harness is a supported install, never an error. It looks only on
the caller's PATH, so a CLI installed outside that PATH reads as absent.

`copilot-endpoint` classifies ANTHROPIC_BASE_URL as https, loopback or other
without DNS resolution and prints only the host, never the path, query or
any credential. Copilot presence checks variable NAMES, never their values.

Exit 2 means a usage error; it is never a harness verdict.
"""

from __future__ import annotations

import ipaddress
import os
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

# The owner supplies the vendor's documented agy install path (#2111 Q1).
# Until then this placeholder stays visibly named, and the PR cannot merge.
AGY_INSTALL_GUIDANCE = (
    "AGY_INSTALL_GUIDANCE placeholder - install Antigravity (agy) from the vendor's "
    "documentation; CPP never runs the vendor installer"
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
        result = subprocess.run([binary, "--version"], capture_output=True, timeout=10)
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
        detail = f" {version(found)}"
    print(f"HARNESS_PROBE: {'present' if present else 'absent'} {label}{detail}")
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
