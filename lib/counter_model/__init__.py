"""Generic runtime-evidence adapter package for counter-model receipts (#1929)."""

from __future__ import annotations

from .adapter import (
    FORBIDDEN_OPTION_KEYS,
    HOME_ACCOUNT_PLACEHOLDER,
    VALID_ROLES,
    AdapterRegistry,
    AdapterRequest,
    AdapterResult,
    EvidenceRefused,
    EvidenceUnknown,
    ModelRecordRule,
    RuntimeEvidenceAdapter,
    bare_model,
    is_valid_relative_posix_path,
    redact_home_account,
    select_one,
    snapshot_json_object,
    snapshot_jsonl,
    strict_records,
    verify_adapter_result,
)
from .agy import (
    AGY_PLACEHOLDER_MODELS,
    AGY_VERSION_TOKEN_RE,
    AgyAdapter,
    default_agy_brain_dir,
    load_bound_agy_packet,
)
from .claude import (
    ClaudeAdapter,
    default_claude_projects_dir,
    derive_implementer_from_session,
    eligible_assistant_model,
    is_harness_synthesised,
    load_bound_claude_packet,
)
from .codex import (
    NO_ROLLOUT_HINT,
    CodexAdapter,
    FlowScopeFn,
    ImplementerModelsFn,
    ReviewerModelFn,
    codex_exec_command,
    codex_exec_output,
    codex_rollout_identity,
    default_codex_sessions_dir,
)


def build_default_registry(
    *,
    codex_implementer_models: ImplementerModelsFn,
    codex_reviewer_model: ReviewerModelFn,
    codex_flow_scope_model: FlowScopeFn | None = None,
) -> AdapterRegistry:
    """Register the built-in AGY, Claude, and Codex runtime-evidence adapters."""
    return AdapterRegistry((
        AgyAdapter(),
        ClaudeAdapter(),
        CodexAdapter(
            implementer_models=codex_implementer_models,
            reviewer_model=codex_reviewer_model,
            flow_scope_model=codex_flow_scope_model,
        ),
    ))


__all__ = [
    "AGY_PLACEHOLDER_MODELS",
    "AGY_VERSION_TOKEN_RE",
    "AdapterRegistry",
    "AdapterRequest",
    "AdapterResult",
    "AgyAdapter",
    "ClaudeAdapter",
    "CodexAdapter",
    "EvidenceRefused",
    "EvidenceUnknown",
    "FORBIDDEN_OPTION_KEYS",
    "HOME_ACCOUNT_PLACEHOLDER",
    "ModelRecordRule",
    "NO_ROLLOUT_HINT",
    "RuntimeEvidenceAdapter",
    "VALID_ROLES",
    "bare_model",
    "build_default_registry",
    "codex_exec_command",
    "codex_exec_output",
    "codex_rollout_identity",
    "default_agy_brain_dir",
    "default_claude_projects_dir",
    "default_codex_sessions_dir",
    "derive_implementer_from_session",
    "eligible_assistant_model",
    "is_harness_synthesised",
    "is_valid_relative_posix_path",
    "load_bound_agy_packet",
    "load_bound_claude_packet",
    "redact_home_account",
    "select_one",
    "snapshot_json_object",
    "snapshot_jsonl",
    "strict_records",
    "verify_adapter_result",
]
