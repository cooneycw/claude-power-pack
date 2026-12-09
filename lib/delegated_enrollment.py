"""Classify the temporary Codex proposal route independently of shipping drivers."""

from __future__ import annotations

import json
from pathlib import Path

ENROLLMENT = Path(".claude/delegated-enrollment.json")
LEGACY_DRIVERS = ("codex", "qwen", "gemma")


def shipping_drivers(root: Path) -> tuple[str, ...]:
    try:
        value = json.loads((root / ENROLLMENT).read_text(encoding="utf-8"))
    except FileNotFoundError:
        # Historical controls predate the enrollment. An active tree without
        # enrollment must still meet the complete legacy shipping contract.
        return LEGACY_DRIVERS
    if (not isinstance(value, dict) or value.keys() != {"schema", "codex"}
            or type(value["schema"]) is not int or value["schema"] != 1):
        raise ValueError("unknown delegated enrollment schema")
    codex = value["codex"]
    if (not isinstance(codex, dict) or codex.keys() != {"state", "reason", "exit"}
            or codex["state"] != "proposal-only-synthetic"
            or not all(isinstance(codex[key], str) and codex[key].strip() for key in ("reason", "exit"))):
        raise ValueError("invalid synthetic-only Codex enrollment")
    return ("qwen", "gemma")
