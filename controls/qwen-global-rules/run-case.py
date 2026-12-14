"""Strict negative control runner for scripts/qwen-global-rules.py (#2078).

Uses explicit runtime checks via `require()` (zero load-bearing `assert`s) so
`PYTHONOPTIMIZE=1` cannot strip any precondition or GOOD/BAD postcondition.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from lib.qwen_global_rules import build_rules, classify_rules  # noqa: E402


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def inventory(root: Path) -> dict[str, tuple[str, object]]:
    rows: dict[str, tuple[str, object]] = {}
    for parent, dirs, files in os.walk(root, followlinks=False):
        for name in sorted(dirs + files):
            path = Path(parent) / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                rows[rel] = ("link", os.readlink(path))
            elif path.is_dir():
                rows[rel] = ("dir", path.stat().st_mode & 0o777)
            else:
                rows[rel] = ("file", (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mode & 0o777))
    return rows


def main() -> int:
    gate, case = map(Path, sys.argv[1:3])
    scenario = json.loads((case / "case.json").read_text(encoding="utf-8"))["scenario"]

    base_source = "# Shared CPP Rules\n- Keep reviews honest.\n- Never bypass negative controls.\n"
    extras_text = "- Prefer concise diffs on this workstation.\n"
    built = build_rules(base_source, extras_text)

    with tempfile.TemporaryDirectory(prefix="cpp-qwen-rules-control-") as td:
        base = Path(td).resolve()
        home = base / "home"
        claude_dir = home / ".claude"
        qwen_dir = home / ".qwen"
        claude_dir.mkdir(parents=True)
        qwen_dir.mkdir(parents=True)
        source_path = claude_dir / "CLAUDE.md"
        local_path = qwen_dir / "QWEN.local.md"
        target_path = qwen_dir / "QWEN.md"

        source_path.write_text(base_source, encoding="utf-8")
        local_path.write_text(extras_text, encoding="utf-8")

        is_write = scenario == "write-and-preserve-local"
        if scenario == "fresh-pair":
            target_path.write_text(built, encoding="utf-8")
        elif scenario == "write-and-preserve-local":
            pass
        elif scenario == "source-gained-a-rule":
            target_path.write_text(built, encoding="utf-8")
            source_path.write_text(base_source + "- New mandatory rule added later.\n", encoding="utf-8")
        elif scenario == "hand-edited-body":
            target_path.write_text(built + "\n# Personal hand edit directly in QWEN.md\n", encoding="utf-8")
        elif scenario == "hand-edited-header":
            first, sep, body = built.partition("\n")
            require(bool(sep), "built output missing header newline")
            target_path.write_text(first + " tampered\n" + body, encoding="utf-8")
        elif scenario == "unmanaged-file":
            target_path.write_text("# Hand-written personal QWEN.md\nDo not clobber.\n", encoding="utf-8")
        elif scenario == "absent-target":
            require(not target_path.exists(), "target must start absent")
        elif scenario == "symlink-or-corrupt":
            outside = base / "outside.md"
            outside.write_text(built, encoding="utf-8")
            target_path.symlink_to(outside)
            require(target_path.is_symlink(), "symlink precondition failed")
        else:
            raise RuntimeError(f"unknown scenario: {scenario}")

        before = inventory(home)
        cmd = [
            sys.executable, str(gate),
            "--write" if is_write else "--check",
            "--home", str(home),
            "--qwen-config", str(qwen_dir),
            "--json",
        ]
        env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "QWEN_HOME")}
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)

        if not is_write and inventory(home) != before:
            print("CONTROL_ORACLE: read-only Qwen global rules check mutated home")
            return 9

        if scenario in ("fresh-pair", "write-and-preserve-local") and result.returncode == 0:
            report = json.loads(result.stdout)
            expected_op = "write" if is_write else "check"
            require(report["schema"] == 1 and report["harness"] == "qwen", f"bad report header: {report}")
            require(report["operation"] == expected_op, f"bad operation: {report}")
            require(report["verdict"] == "current" and report["exit_code"] == 0, f"not current: {report}")
            require(report["extras_present"] is True, f"extras_present not recorded: {report}")
            require(
                "unknown" in report["runtime_effectiveness"].lower(),
                f"static check must not claim live runtime effectiveness: {report}",
            )
            require(target_path.is_file() and not target_path.is_symlink(), "QWEN.md missing")
            actual_text = target_path.read_text(encoding="utf-8")
            require(actual_text == built, "QWEN.md bytes do not match deterministic build")
            require(classify_rules(actual_text, built) == "current", "classify_rules disagrees with report")
            require(local_path.read_text(encoding="utf-8") == extras_text, "QWEN.local.md altered")
            if is_write:
                require(report["action"] == "wrote", f"expected action='wrote': {report}")
                lock_path = qwen_dir / ".cpp-skill-install.lock"
                require(lock_path.is_file() and not lock_path.is_symlink(), "coordination lock missing after write")
                require((lock_path.stat().st_mode & 0o777) == 0o600, "lock mode is not 0600")
                require((target_path.stat().st_mode & 0o022) == 0, "QWEN.md must not be group/world writable")

        if scenario in (
            "source-gained-a-rule", "hand-edited-body", "hand-edited-header", "unmanaged-file", "absent-target"
        ) and result.returncode == 3:
            report = json.loads(result.stdout)
            expected_verdict = {
                "source-gained-a-rule": "stale",
                "hand-edited-body": "hand-edited",
                "hand-edited-header": "hand-edited",
                "unmanaged-file": "unmanaged",
                "absent-target": "absent",
            }[scenario]
            require(
                report["verdict"] == expected_verdict,
                f"expected verdict {expected_verdict!r}, got {report['verdict']!r}",
            )

        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
