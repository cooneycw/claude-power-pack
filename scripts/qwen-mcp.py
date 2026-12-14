#!/usr/bin/env python3
#: HOST-SURFACE: ~/.qwen/settings.json owner=cpp write=merge certified=observed mode=--merge
#: HOST-SURFACE: ~/.qwen/.cpp-managed owner=cpp write=mkdir certified=observed mode=--merge
#: HOST-SURFACE: ~/.qwen/.cpp-managed/mcp-ownership.json owner=cpp write=replace certified=observed mode=--merge
#: HOST-SURFACE: ~/.qwen/.cpp-managed/backups owner=cpp write=copy certified=authored mode=--merge --adopt
#: HOST-SURFACE: ~/.qwen/.cpp-skill-install.lock owner=cpp write=append certified=observed mode=--merge
#: HOST-SURFACE: ~/.qwen owner=cpp write=mkdir certified=observed mode=--merge
"""Key-scoped Qwen Code MCP registration and drift check for `~/.qwen/settings.json` (#2078).

Preserves all unrelated top-level keys and foreign `mcpServers` entries untouched.
Supports measured `qwen 0.15.10` transports (`stdio` and Streamable HTTP `httpUrl`)
and rejects legacy SSE (`url` / `/sse`) as `unsupported-transport`.
"""
#: NEGATIVE-CONTROL: controls/qwen-mcp

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lib.qwen_mcp import (  # noqa: E402
    EXIT_UNKNOWN,
    McpConfigRefused,
    McpConfigUnknown,
    QwenMcpReport,
    check_qwen_mcp,
    default_desired_servers,
    merge_qwen_mcp,
    read_spec_json_file,
    render_human,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="read-only drift check (the default)")
    mode.add_argument("--merge", action="store_true", help="key-scoped merge into ~/.qwen/settings.json")
    parser.add_argument(
        "--adopt",
        action="append",
        default=[],
        help="with --merge: server name(s) allowed to back up and replace unmanaged/hand-edited entries",
    )
    parser.add_argument(
        "--selected",
        choices=("auto", "yes", "no"),
        default="auto",
        help="selection mode for --check: auto (default), yes (require config), or no (not-applicable)",
    )
    parser.add_argument("--home", default=None, help="override home directory (default: Path.home())")
    parser.add_argument(
        "--spec-json",
        default=None,
        help="JSON file mapping desired server names to Qwen MCP server objects (replaces defaults)",
    )
    parser.add_argument(
        "--server",
        action="append",
        default=[],
        help="select subset of default CPP MCP servers (second-opinion, playwright)",
    )
    parser.add_argument(
        "--defer-surface",
        action="append",
        default=[],
        help="defer matching surface path(s) (in addition to CPP_DEFER_SURFACES)",
    )
    parser.add_argument(
        "--lock-timeout",
        type=float,
        default=5.0,
        help="advisory lock timeout in seconds (0..3600, default: 5.0)",
    )
    parser.add_argument("--quiet", action="store_true", help="print only the verdict line")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON report to stdout")
    args = parser.parse_args(argv)

    if args.adopt and not args.merge:
        parser.error("--adopt requires --merge")
    if args.spec_json and args.server:
        parser.error("--spec-json and --server are mutually exclusive")
    if not math.isfinite(args.lock_timeout) or not 0 <= args.lock_timeout <= 3600:
        parser.error("--lock-timeout must be finite and between 0 and 3600")
    if args.home is not None and not args.home.strip():
        parser.error("--home must be a non-empty path")
    if any(not item.strip() for item in args.defer_surface):
        parser.error("--defer-surface must be a non-empty path")
    if any(not item.strip() for item in args.adopt):
        parser.error("--adopt requires non-empty server names")

    home = Path(args.home).absolute() if args.home is not None else Path.home()
    deferred = tuple(args.defer_surface) + tuple(
        filter(None, os.environ.get("CPP_DEFER_SURFACES", "").split(":"))
    )

    if not args.merge and args.selected == "no":
        report = QwenMcpReport(
            schema=1,
            harness="qwen",
            operation="check",
            verdict="not-applicable",
            exit_code=5,
            config_path="~/.qwen/settings.json",
            health="unknown (static config check only; live server not probed)",
            servers=(),
            foreign_entries_preserved=0,
            foreign_top_level_keys_preserved=0,
            reason="Qwen MCP explicitly unselected (--selected no)",
        )
    else:
        try:
            desired: dict[str, Any]
            if args.spec_json is not None:
                desired = read_spec_json_file(Path(args.spec_json))
            else:
                names = tuple(args.server) if args.server else None
                desired = default_desired_servers(names)
        except McpConfigUnknown as exc:
            report = QwenMcpReport(
                schema=1,
                harness="qwen",
                operation="merge" if args.merge else "check",
                verdict="unknown",
                exit_code=EXIT_UNKNOWN,
                config_path="~/.qwen/settings.json",
                health="unknown (static config check only; live server not probed)",
                servers=(),
                foreign_entries_preserved=0,
                foreign_top_level_keys_preserved=0,
                reason=str(exc),
            )
        except McpConfigRefused as exc:
            report = QwenMcpReport(
                schema=1,
                harness="qwen",
                operation="merge" if args.merge else "check",
                verdict=exc.verdict,
                exit_code=1,
                config_path="~/.qwen/settings.json",
                health="unknown (static config check only; live server not probed)",
                servers=(),
                foreign_entries_preserved=0,
                foreign_top_level_keys_preserved=0,
                reason=str(exc),
            )
        else:
            if args.merge:
                report = merge_qwen_mcp(
                    home,
                    desired,
                    adopt=frozenset(args.adopt),
                    deferred=deferred,
                    lock_timeout=args.lock_timeout,
                )
            else:
                report = check_qwen_mcp(
                    home,
                    desired,
                    selected=(args.selected == "yes"),
                    deferred=deferred,
                    lock_timeout=args.lock_timeout,
                )

    print(f"QWEN_MCP: {report.verdict}", file=sys.stderr)
    if args.json:
        print(json.dumps(report.to_dict(), sort_keys=True, indent=2))
    else:
        print(render_human(report, quiet=args.quiet))
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
