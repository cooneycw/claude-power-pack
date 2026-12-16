"""Strict negative control runner for scripts/mcp-drift.py --antigravity (#1891).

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

from lib.antigravity_mcp import canonical_entry_sha256, default_desired_servers  # noqa: E402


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
    foreign_entry = {"command": "echo", "args": ["user-owned"], "disabled": False}

    with tempfile.TemporaryDirectory(prefix="cpp-agy-mcp-control-") as td:
        base = Path(td).resolve()
        home = base / "home"
        cfg_dir = home / ".gemini" / "config"
        managed_dir = cfg_dir / ".cpp-managed"
        cfg_dir.mkdir(parents=True)
        cfg_path = cfg_dir / "mcp_config.json"

        def write_ownership(entries: dict[str, dict[str, str]]) -> None:
            managed_dir.mkdir(parents=True, exist_ok=True)
            (managed_dir / "mcp-ownership.json").write_text(
                json.dumps({
                    "schema": 1,
                    "producer": "claude-power-pack",
                    "harness": "antigravity",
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

        is_merge = scenario in ("merge-preserves-foreign", "merge-into-empty")
        if scenario == "valid":
            cfg_path.write_text(json.dumps({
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
                "userPrefs": {"theme": "dark"},
                "mcpServers": {
                    "user-custom": foreign_entry,
                },
            }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            cfg_path.chmod(0o600)
        elif scenario == "stale-sse":
            sse_entry = {"serverUrl": "http://127.0.0.1:8080/sse", "disabled": False}
            cfg_path.write_text(json.dumps({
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
                "mcpServers": {
                    "playwright": desired["playwright"],
                    "user-custom": foreign_entry,
                },
            }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            cfg_path.chmod(0o600)
            write_ownership(full_owned)
        elif scenario == "hand-edited":
            edited_pw = {"command": "npx", "args": ["-y", "@playwright/mcp@0.1.0"], "disabled": False}
            cfg_path.write_text(json.dumps({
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
                "mcpServers": {
                    "second-opinion": {"serverUrl": "http://127.0.0.1:9999/mcp", "disabled": False},
                    "playwright": desired["playwright"],
                    "user-custom": foreign_entry,
                },
            }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            cfg_path.chmod(0o600)
            write_ownership({"playwright": full_owned["playwright"]})
        elif scenario == "merge-into-empty":
            # #2112: the AGY CLI can leave a 0-byte file; it means "no MCP configured".
            cfg_path.write_bytes(b"")
            require(cfg_path.stat().st_size == 0, "0-byte config precondition failed")
        elif scenario == "invalid-json":
            # #2112: a truncated document is still invalid JSON, never "empty".
            cfg_path.write_bytes(b'{"mcpServers":')
            require(cfg_path.read_bytes().strip() != b"", "non-empty invalid config precondition failed")
        elif scenario == "corrupt-or-symlink":
            outside = base / "outside.json"
            outside.write_text(json.dumps({"mcpServers": desired}) + "\n", encoding="utf-8")
            cfg_path.symlink_to(outside)
            require(cfg_path.is_symlink(), "symlink precondition failed")
        else:
            raise RuntimeError(f"unknown scenario: {scenario}")

        before = inventory(home)
        cmd = [
            sys.executable, str(gate), "--antigravity", "--agy-home", str(home), "--json",
        ]
        if is_merge:
            cmd.append("--agy-merge")
        env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL")}
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)

        if not is_merge and inventory(home) != before:
            print("CONTROL_ORACLE: read-only AGY MCP check mutated home")
            return 9

        if scenario in ("valid", "merge-preserves-foreign") and result.returncode == 0:
            report = json.loads(result.stdout)
            expected_op = "merge" if is_merge else "check"
            require(report["schema"] == 1 and report["harness"] == "antigravity", f"bad report header: {report}")
            require(
                report["operation"] == expected_op,
                f"expected operation {expected_op!r}, got {report['operation']!r}",
            )
            require(report["verdict"] == "current" and report["exit_code"] == 0, f"not current: {report}")
            require(report["foreign_entries_preserved"] == 1, f"foreign entry count wrong: {report}")
            require(report["foreign_top_level_keys"] == ["userPrefs"], f"foreign top keys wrong: {report}")
            require("unknown" in report["health"].lower(), f"static check must not claim live health: {report}")
            by_name = {s["name"]: s for s in report["servers"]}
            require(set(by_name) == {"second-opinion", "playwright"}, f"unexpected server set: {by_name}")
            require(
                all(s["state"] == "current" and s["owned"] for s in by_name.values()),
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
            require(on_disk["userPrefs"] == {"theme": "dark"}, "extra top-level key altered")
            require(
                set(on_disk["mcpServers"]) == {"second-opinion", "playwright", "user-custom"},
                f"unexpected on-disk mcpServers keys: {sorted(on_disk['mcpServers'])}",
            )
            require(on_disk["mcpServers"]["user-custom"] == foreign_entry, "foreign mcpServers entry altered")
            require(
                on_disk["mcpServers"]["second-opinion"] == desired["second-opinion"],
                "second-opinion entry disagrees with desired spec",
            )
            require(
                on_disk["mcpServers"]["playwright"] == desired["playwright"],
                "playwright entry disagrees with desired spec",
            )
            require((cfg_path.stat().st_mode & 0o777) == 0o600, "mcp_config.json mode is not 0600")
            ledger_path = managed_dir / "mcp-ownership.json"
            require(ledger_path.is_file() and not ledger_path.is_symlink(), "ownership ledger missing")
            require((ledger_path.stat().st_mode & 0o777) == 0o600, "mcp-ownership.json mode is not 0600")
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            require(
                ledger.get("schema") == 1
                and ledger.get("producer") == "claude-power-pack"
                and ledger.get("harness") == "antigravity",
                f"bad ownership ledger header: {ledger}",
            )
            entries = ledger.get("entries")
            require(isinstance(entries, dict) and set(entries) == {"second-opinion", "playwright"},
                    f"bad ownership ledger entries: {ledger}")
            for name in ("second-opinion", "playwright"):
                expected_sha = canonical_entry_sha256(on_disk["mcpServers"][name])
                require(entries[name]["sha256"] == expected_sha, f"ledger sha256 mismatch for {name}")
                require(
                    entries[name]["transport"] == by_name[name]["transport"],
                    f"ledger transport disagrees with report for {name}",
                )

        if scenario == "merge-into-empty" and result.returncode == 0:
            report = json.loads(result.stdout)
            require(report["operation"] == "merge" and report["verdict"] == "current", f"not current: {report}")
            require(report["foreign_entries_preserved"] == 0 and report["foreign_top_level_keys"] == [],
                    f"an empty file has nothing to preserve: {report}")
            require(report["exit_code"] == 0, f"report exit_code disagrees with the process: {report}")
            on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
            require(on_disk == {"mcpServers": desired},
                    f"merge into an empty file wrote more than CPP's entries: {on_disk}")
            # The registration is complete only with its ownership: both servers reported owned and
            # current, and a ledger whose digests match what was written (#2112 pass 4).
            by_name = {s["name"]: s for s in report["servers"]}
            require(set(by_name) == {"second-opinion", "playwright"}, f"unexpected server rows: {by_name}")
            require(all(s["state"] == "current" and s["owned"] for s in by_name.values()),
                    f"servers not owned/current: {by_name}")
            ledger_path = managed_dir / "mcp-ownership.json"
            require(ledger_path.is_file() and not ledger_path.is_symlink(), "ownership ledger missing")
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            require(ledger.get("schema") == 1 and ledger.get("producer") == "claude-power-pack"
                    and ledger.get("harness") == "antigravity", f"bad ownership ledger header: {ledger}")
            entries = ledger.get("entries")
            require(isinstance(entries, dict) and set(entries) == {"second-opinion", "playwright"},
                    f"bad ownership ledger entries: {entries}")
            for name in ("second-opinion", "playwright"):
                require(entries[name]["sha256"] == canonical_entry_sha256(on_disk["mcpServers"][name]),
                        f"ledger sha256 mismatch for {name}")

        if scenario == "invalid-json":
            require(cfg_path.read_bytes() == b'{"mcpServers":', "a check rewrote an invalid config")
            if result.returncode != 0:
                # A nonzero answer must be THIS one: exit 4, verdict unknown, for invalid JSON.
                # (Exit 0 stays open for the constructed blind anchor, which the harness classifies.)
                require(result.returncode == 4, f"invalid JSON must exit 4, got {result.returncode}")
                report = json.loads(result.stdout)
                require(report["verdict"] == "unknown" and report["exit_code"] == 4, f"wrong report: {report}")
                require(report["reason"].startswith("mcp_config.json: invalid JSON"),
                        f"unknown for the wrong reason or the wrong file: {report}")

        if scenario in ("stale-sse", "missing-owned", "hand-edited", "foreign-collision") and result.returncode == 1:
            report = json.loads(result.stdout)
            expected_verdict = {
                "stale-sse": "unsupported-transport",
                "missing-owned": "stale",
                "hand-edited": "hand-edited",
                "foreign-collision": "unmanaged",
            }[scenario]
            require(report["verdict"] == expected_verdict,
                    f"expected verdict {expected_verdict!r}, got {report['verdict']!r}")

        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
