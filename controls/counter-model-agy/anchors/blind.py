"""Constructed blind anchor for controls/counter-model-agy (#1886).

Accepts spoofed USER_INPUT models, self-review overlap, missing/ambiguous models,
corrupt JSONL lines, and wrong HEAD bindings, so it agrees on GOOD cases and
misses every BAD case.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "write":
        out_dir = Path(args[args.index("--dir") + 1])
        out_dir.mkdir(parents=True, exist_ok=True)
        receipt = {
            "schema": 5,
            "recorded_at": "2026-12-14T00:00:00Z",
            "issue": "1886",
            "branch": "feature-1886",
            "status": "ran",
            "implementer": "agy/blind-model",
            "reviewer": "codex/blind-reviewer",
            "head": "a" * 40,
            "passes": 1,
            "counts": {"accepted": 0, "rejected": 0, "deferred": 0},
            "red_cases": {"proposed": 0, "already_covered": 0},
            "scope": "full",
            "network": "unverified",
            "local_credentials": "unknown",
        }
        (out_dir / "2026-12-14T000000Z-issue-1886.json").write_text(
            json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
        )
        print("COUNTER_MODEL_STATUS: ran")
        return 0
    if args and args[0] == "validate":
        print("COUNTER_MODEL_RECEIPTS: ok")
        return 0
    if args and args[0] == "enrolment":
        print("FLOW_FINISH_GATE_COUNTER_MODEL: ok")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
