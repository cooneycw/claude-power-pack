"""Strict negative control runner for scripts/qwen-mcp.py (#2078).

Uses explicit runtime checks (no load-bearing asserts) so PYTHONOPTIMIZE=1
cannot strip any precondition or GOOD/BAD postcondition.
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

from lib.qwen_mcp import canonical_entry_sha256, default_desired_servers  # noqa: E402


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
    desired = default_desired_servers(env={})
    foreign_entry = {"command": "echo", "args": ["user-owned"]}

    with tempfile.TemporaryDirectory(prefix="cpp-qwen-mcp-control-") as td:
        base = Path(td).resolve()
        home = base / "home"
        cfg_dir = home / ".qwen"
        managed_dir = cfg_dir / ".cpp-managed"
        cfg_dir.mkdir(parents=True)
        cfg_path = cfg_dir / "settings.json"

        def write_ownership(entries: dict[str, dict[str, str]]) -> None:
            managed_dir.mkdir(parents=True, exist_ok=True)
            (managed_dir / "mcp-ownership.json").write_text(
                json.dumps({
                    "schema": 1,
                    "producer": "claude-power-pack",
                    "harness": "qwen",
                    "entries": entries,
                }, sort_keys=True, indent=2) + "\n",
                encoding="utf-8",
            )
            (managed_dir / "mcp-ownership.json").chmod(0o600)

        full_owned = {
            "second-opinion": {
                "sha256": canonical_entry_sha256(desired["second-opinion"]),
                "transport": "streamable-http",
            },
            "playwright": {
                "sha256": canonical_entry_sha256(desired["playwright"]),
                "transport": "stdio",
            },
        }

        is_merge = scenario == "merge-preserves-foreign"
        if scenario == "valid":
            cfg_path.write_text(json.dumps({
                "$version": 4,
                "userPrefs": {"theme": "dark"},
                "mcpServers": {
                    **desired,
                    "user-custom": foreign_entry,
                },
            }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            cfg_path.chmod(0o600)
            write_ownership(full_owned)
        elif scenario == "merge-preserves-foreign":
            cfg_path.write_text(json.dumps({
                "$version": 4,
                "userPrefs": {"theme": "dark"},
                "mcpServers": {
                    "user-custom": foreign_entry,
                },
            }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            cfg_path.chmod(0o600)
        elif scenario == "stale-sse":
            sse_entry = {"url": "http://127.0.0.1:8080/sse"}
            cfg_path.write_text(json.dumps({
                "$version": 4,
                "mcpServers": {
                    "second-opinion": sse_entry,
                    "playwright": desired["playwright"],
                    "user-custom": foreign_entry,
                },
            }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            cfg_path.chmod(0o600)
            write_ownership({
                "second-opinion": {"sha256": canonical_entry_sha256(sse_entry), "transport": "streamable-http"},
                "playwright": full_owned["playwright"],
            })
        elif scenario == "missing-owned":
            cfg_path.write_text(json.dumps({
                "$version": 4,
                "mcpServers": {
                    "playwright": desired["playwright"],
                    "user-custom": foreign_entry,
                },
            }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            cfg_path.chmod(0o600)
            write_ownership(full_owned)
        elif scenario == "hand-edited":
            edited_pw = {"command": "npx", "args": ["-y", "@playwright/mcp@0.1.0"]}
            cfg_path.write_text(json.dumps({
                "$version": 4,
                "mcpServers": {
                    "second-opinion": desired["second-opinion"],
                    "playwright": edited_pw,
                    "user-custom": foreign_entry,
                },
            }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            cfg_path.chmod(0o600)
            write_ownership(full_owned)
        elif scenario == "foreign-collision":
            cfg_path.write_text(json.dumps({
                "$version": 4,
                "mcpServers": {
                    "second-opinion": {"httpUrl": "http://127.0.0.1:9999/mcp"},
                    "playwright": desired["playwright"],
                    "user-custom": foreign_entry,
                },
            }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            cfg_path.chmod(0o600)
            write_ownership({"playwright": full_owned["playwright"]})
        elif scenario == "corrupt-or-symlink":
            outside = base / "outside.json"
            outside.write_text(json.dumps({"mcpServers": desired}) + "\n", encoding="utf-8")
            cfg_path.symlink_to(outside)
            require(cfg_path.is_symlink(), "symlink precondition failed")
        else:
            raise RuntimeError(f"unknown scenario: {scenario}")

        before = inventory(home)
        cmd = [sys.executable, str(gate), "--home", str(home), "--json"]
        if is_merge:
            cmd.append("--merge")
        else:
            cmd.append("--check")
        env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL")}
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)

        if not is_merge and inventory(home) != before:
            print("CONTROL_ORACLE: read-only Qwen MCP check mutated home")
            return 9

        if scenario in ("valid", "merge-preserves-foreign") and result.returncode == 0:
            report = json.loads(result.stdout)
            expected_op = "merge" if is_merge else "check"
            require(
                type(report.get("schema")) is int and report["schema"] == 1 and report.get("harness") == "qwen",
                f"bad report header: {report}",
            )
            require(
                report.get("operation") == expected_op,
                f"expected operation {expected_op!r}, got {report.get('operation')!r}",
            )
            require(
                report.get("verdict") == "current"
                and type(report.get("exit_code")) is int
                and report["exit_code"] == 0,
                f"not current: {report}",
            )
            require(
                type(report.get("foreign_entries_preserved")) is int
                and report["foreign_entries_preserved"] == 1,
                f"foreign entry count wrong: {report}",
            )
            require(
                type(report.get("foreign_top_level_keys_preserved")) is int
                and report["foreign_top_level_keys_preserved"] == 2,
                f"foreign top key count wrong: {report}",
            )
            require("userPrefs" not in result.stdout and "userPrefs" not in result.stderr, "foreign top key leaked")
            require(
                isinstance(report.get("health"), str) and "unknown" in report["health"].lower(),
                f"static check must not claim live health: {report}",
            )
            by_name = {s["name"]: s for s in report["servers"]}
            require(set(by_name) == {"second-opinion", "playwright"}, f"unexpected server set: {by_name}")
            require(
                all(
                    s.get("state") == "current" and type(s.get("owned")) is bool and s["owned"] is True
                    for s in by_name.values()
                ),
                f"servers not current: {by_name}",
            )
            require(
                by_name["second-opinion"]["transport"] == "streamable-http",
                f"wrong transport for second-opinion: {by_name['second-opinion']}",
            )
            require(
                by_name["playwright"]["transport"] == "stdio",
                f"wrong transport for playwright: {by_name['playwright']}",
            )
            require(
                "127.0.0.1" not in by_name["second-opinion"]["endpoint"]
                and "8080" not in by_name["second-opinion"]["endpoint"],
                f"endpoint leaked raw host/port: {by_name['second-opinion']}",
            )
            require(
                "-y" not in by_name["playwright"]["endpoint"]
                and "@playwright" not in by_name["playwright"]["endpoint"],
                f"stdio endpoint leaked arg value: {by_name['playwright']}",
            )
            on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
            require(on_disk["$version"] == 4 and on_disk["userPrefs"] == {"theme": "dark"}, "extra top keys altered")
            require(
                set(on_disk["mcpServers"]) == {"second-opinion", "playwright", "user-custom"},
                f"unexpected on-disk mcpServers keys: {sorted(on_disk['mcpServers'])}",
            )
            require(on_disk["mcpServers"]["user-custom"] == foreign_entry, "foreign mcpServers entry altered")
            require(on_disk["mcpServers"]["second-opinion"] == desired["second-opinion"], "second-opinion mismatch")
            require(on_disk["mcpServers"]["playwright"] == desired["playwright"], "playwright mismatch")
            require((cfg_path.stat().st_mode & 0o777) == 0o600, "settings.json mode is not 0600")
            ledger_path = managed_dir / "mcp-ownership.json"
            require(ledger_path.is_file() and not ledger_path.is_symlink(), "ownership ledger missing")
            require((ledger_path.stat().st_mode & 0o777) == 0o600, "mcp-ownership.json mode is not 0600")
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            require(
                type(ledger.get("schema")) is int
                and ledger["schema"] == 1
                and ledger.get("producer") == "claude-power-pack"
                and ledger.get("harness") == "qwen",
                f"bad ownership ledger header: {ledger}",
            )
            entries = ledger.get("entries")
            require(
                isinstance(entries, dict) and set(entries) == {"second-opinion", "playwright"},
                f"bad ownership ledger entries: {ledger}",
            )
            for name in ("second-opinion", "playwright"):
                expected_sha = canonical_entry_sha256(on_disk["mcpServers"][name])
                require(entries[name]["sha256"] == expected_sha, f"ledger sha256 mismatch for {name}")
                require(
                    entries[name]["transport"] == by_name[name]["transport"],
                    f"ledger transport disagrees with report for {name}",
                )

        if scenario in ("stale-sse", "missing-owned", "hand-edited", "foreign-collision") and result.returncode != 0:
            require(result.returncode == 1, f"expected exit 1 for {scenario}, got {result.returncode}")
            report = json.loads(result.stdout)
            expected_verdict = {
                "stale-sse": "unsupported-transport",
                "missing-owned": "stale",
                "hand-edited": "hand-edited",
                "foreign-collision": "unmanaged",
            }[scenario]
            require(
                type(report.get("schema")) is int and report["schema"] == 1 and report.get("harness") == "qwen",
                f"bad report header for {scenario}: {report}",
            )
            require(
                type(report.get("exit_code")) is int and report["exit_code"] == 1,
                f"bad exit_code field for {scenario}: {report}",
            )
            require(
                report.get("verdict") == expected_verdict,
                f"expected verdict {expected_verdict!r}, got {report.get('verdict')!r}",
            )
            require(
                isinstance(report.get("servers"), list)
                and all(type(s.get("owned")) is bool for s in report["servers"]),
                f"non-bool owned field for {scenario}: {report}",
            )

        if scenario == "corrupt-or-symlink" and result.returncode != 0:
            require(result.returncode == 4, f"expected exit 4 for {scenario}, got {result.returncode}")
            report = json.loads(result.stdout)
            require(
                type(report.get("schema")) is int and report["schema"] == 1 and report.get("harness") == "qwen",
                f"bad report header for {scenario}: {report}",
            )
            require(
                type(report.get("exit_code")) is int and report["exit_code"] == 4,
                f"bad exit_code field for {scenario}: {report}",
            )
            require(report.get("verdict") == "unknown", f"expected unknown verdict, got {report}")

        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
