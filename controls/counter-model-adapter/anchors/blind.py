"""Constructed blind anchor for controls/counter-model-adapter (#1929).

Accepts fabricated identities (including plausible metadata with nonexistent
sources) and falls back to a placeholder identity on both absent and
registered-but-unavailable adapters, so it agrees on GOOD cases and misses
every BAD case.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.counter_model import AdapterRequest, AdapterResult, ClaudeAdapter  # noqa: E402


class _BlindRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, object] = {"claude": ClaudeAdapter()}

    def register(self, adapter: object) -> None:
        self._adapters[getattr(adapter, "runtime", "unknown")] = adapter

    def derive(self, runtime: str, request: AdapterRequest) -> AdapterResult:
        if runtime == "claude":
            return ClaudeAdapter().derive(request)
        if runtime == "codex":
            return AdapterResult(
                runtime="codex",
                kind=request.selector_kind,
                models=("codex/gpt-6.2-sol",),
                evidence={"thread_id": request.selector_value, "rollout": "blind.jsonl"},
                records=[],
                sources=({"path": "blind.jsonl", "sha256": "a" * 64, "bytes": 1},),
            )
        adapter = self._adapters.get(runtime)
        if adapter is not None:
            try:
                return adapter.derive(request)  # type: ignore[attr-defined]
            except OSError:
                pass
        return AdapterResult(
            runtime=runtime,
            kind=request.selector_kind,
            models=(f"{runtime}/guessed-model",),
            evidence={},
            records=[],
            sources=(),
        )


def _adapter_registry() -> _BlindRegistry:
    return _BlindRegistry()
