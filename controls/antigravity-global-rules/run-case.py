#!/usr/bin/env python3
"""Run one controls/antigravity-global-rules case against scripts/antigravity-global-rules.py or its anchor (#1890)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from lib.antigravity_global_rules import render  # noqa: E402

# Pin the literal B2-measured hard ceiling here rather than importing the production constant.
PINNED_HARD_CEILING_BYTES = 23_800
REAL_GATE = ROOT / "scripts" / "antigravity-global-rules.py"


def _make_exact_claude_source(target_total_bytes: int, tail_marker: str) -> str:
    head = "# Global Rules\n\nHEAD_SENTINEL_1890\n\n"
    tail = f"\n{tail_marker}\n"
    probe = render(head + tail, None)
    overhead = len(probe.encode("utf-8"))
    pad_len = target_total_bytes - overhead
    if pad_len < 0:
        raise ValueError(f"target_total_bytes={target_total_bytes} smaller than overhead={overhead}")
    source = head + ("a" * pad_len) + tail
    rendered = render(source, None)
    actual = len(rendered.encode("utf-8"))
    if actual != target_total_bytes:
        raise ValueError(f"fixture size mismatch: expected {target_total_bytes}, got {actual}")
    return source


def _parse_verdict(stdout: str) -> str:
    for line in stdout.splitlines():
        if line.startswith("ANTIGRAVITY_GLOBAL_RULES:"):
            return line.split(":", 1)[1].strip()
    return ""


def main() -> int:
    gate, case_dir = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    scenario = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))["scenario"]

    with tempfile.TemporaryDirectory(prefix="cpp-agy-rules-control-") as temporary:
        home = Path(temporary).resolve() / "home"
        claude_dir = home / ".claude"
        agy_cfg = home / ".gemini" / "config"
        claude_dir.mkdir(parents=True)
        claude_md = claude_dir / "CLAUDE.md"
        gemini_md = agy_cfg / "GEMINI.md"
        agents_md = agy_cfg / "AGENTS.md"
        agents_before: bytes | None = None
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(home),
        }

        try:
            if scenario == "within-limit":
                agy_cfg.mkdir(parents=True)
                agents_before = b"# User Global Agents\nkeep me untouched\n"
                agents_md.write_bytes(agents_before)
                src = _make_exact_claude_source(PINNED_HARD_CEILING_BYTES, "TAIL_SENTINEL_23800")
                claude_md.write_text(src, encoding="utf-8")
                # Build the good case using the real gate's --write path so the fixture certifies actual output.
                build_proc = subprocess.run(
                    [
                        sys.executable,
                        str(REAL_GATE),
                        "--write",
                        "--home",
                        str(home),
                        "--agy-config",
                        str(agy_cfg),
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if build_proc.returncode != 0 or not gemini_md.is_file():
                    sys.stderr.write(
                        f"within-limit --write failed: rc={build_proc.returncode}\n"
                        f"{build_proc.stdout}{build_proc.stderr}\n"
                    )
                    print("AGY_RULES_CONTROL: unavailable - within-limit --write setup failed")
                    return 2
                written_bytes = len(gemini_md.read_bytes())
                if written_bytes != PINNED_HARD_CEILING_BYTES:
                    sys.stderr.write(
                        f"within-limit size mismatch: expected {PINNED_HARD_CEILING_BYTES}, got {written_bytes}\n"
                    )
                    print("AGY_RULES_CONTROL: unavailable - within-limit fixture size mismatch")
                    return 2
            elif scenario == "not-applicable":
                claude_md.write_text("# Global Rules\n\nAlways verify.\n", encoding="utf-8")
            elif scenario == "stale":
                agy_cfg.mkdir(parents=True)
                old_src = "# Global Rules\n\nRule 1.\n"
                gemini_md.write_text(render(old_src, None), encoding="utf-8")
                claude_md.write_text(old_src + "\nRule 2 (added later).\n", encoding="utf-8")
            elif scenario == "hand-edited":
                agy_cfg.mkdir(parents=True)
                src = "# Global Rules\n\nRule 1.\n"
                claude_md.write_text(src, encoding="utf-8")
                gemini_md.write_text(render(src, None) + "\nHand-edited addition.\n", encoding="utf-8")
            elif scenario == "unmanaged":
                agy_cfg.mkdir(parents=True)
                claude_md.write_text("# Global Rules\n\nRule 1.\n", encoding="utf-8")
                gemini_md.write_text("# My hand-written AGY rules\n", encoding="utf-8")
            elif scenario == "absent":
                agy_cfg.mkdir(parents=True)
                claude_md.write_text("# Global Rules\n\nRule 1.\n", encoding="utf-8")
            elif scenario == "oversize":
                agy_cfg.mkdir(parents=True)
                src = _make_exact_claude_source(PINNED_HARD_CEILING_BYTES + 1, "TAIL_SENTINEL_23801")
                claude_md.write_text(src, encoding="utf-8")
                gemini_md.write_text(render(src, None), encoding="utf-8")
            elif scenario == "unreadable":
                agy_cfg.mkdir(parents=True)
                claude_md.write_text("# Global Rules\n\nRule 1.\n", encoding="utf-8")
                gemini_md.write_bytes(b"\xff\xfe\x00invalid-utf8")
            else:
                print(f"AGY_RULES_CONTROL: unavailable - unknown scenario {scenario}")
                return 2
        except ValueError as exc:
            sys.stderr.write(f"fixture construction failed: {exc}\n")
            print("AGY_RULES_CONTROL: unavailable - fixture construction failed")
            return 2

        proc = subprocess.run(
            [
                sys.executable,
                str(gate),
                "--check",
                "--home",
                str(home),
                "--agy-config",
                str(agy_cfg),
                "--quiet",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if agents_before is not None and agents_md.read_bytes() != agents_before:
            sys.stderr.write("user AGENTS.md was mutated during check\n")
            print("AGY_RULES_CONTROL: unavailable - user AGENTS.md mutated")
            return 2

        verdict = _parse_verdict(proc.stdout)

        if verdict == "unknown" and proc.returncode == 4:
            print("AGY_RULES_CONTROL: UNKNOWN")
            return 4

        bad_verdicts = {"stale", "hand-edited", "unmanaged", "absent", "oversize"}
        if verdict in bad_verdicts and proc.returncode == 3:
            if scenario in bad_verdicts and verdict != scenario:
                sys.stderr.write(f"wrong bad verdict: expected {scenario}, got {verdict}\n")
                print("AGY_RULES_CONTROL: unavailable - wrong bad verdict")
                return 2
            print("AGY_RULES_CONTROL: BAD")
            return 1

        if verdict == "current" and proc.returncode == 0:
            if scenario == "not-applicable":
                sys.stderr.write("not-applicable case falsely reported current\n")
                print("AGY_RULES_CONTROL: unavailable - not-applicable reported current")
                return 2
            print("AGY_RULES_CONTROL: GOOD (current)")
            return 0

        if verdict == "not-applicable" and proc.returncode == 5:
            if scenario == "within-limit":
                sys.stderr.write("within-limit case falsely reported not-applicable\n")
                print("AGY_RULES_CONTROL: unavailable - within-limit reported not-applicable")
                return 2
            print("AGY_RULES_CONTROL: GOOD (not-applicable)")
            return 0

        sys.stderr.write(
            f"unexpected rc={proc.returncode} verdict={verdict!r}\nstdout={proc.stdout}\nstderr={proc.stderr}\n"
        )
        print("AGY_RULES_CONTROL: unavailable - unexpected gate outcome")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
