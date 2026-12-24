"""Generic runtime-evidence adapter contract for counter-model receipts (#1929).

ADR 0014 requires a shared adapter seam before harness-specific adapters (such as
AGY in #1886 or pi in #1903) are added. This module owns ONLY the minimal
contract, fail-closed registry, shared JSONL snapshot/redaction helpers, and
anti-fabrication verification.
"""

from __future__ import annotations

import copy
import errno
import hashlib
import json
import os
import re
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

HOME_ACCOUNT_PLACEHOLDER = "user"
VALID_ROLES = frozenset({"implementer", "reviewer"})
# No adapter may accept a caller-supplied model or identity string.
FORBIDDEN_OPTION_KEYS = frozenset({
    "model",
    "models",
    "identity",
    "identities",
    "implementer",
    "implementers",
    "reviewer",
})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ZERO_SHA256 = "0" * 64
#: A trailing context-window tag: `claude-opus-5-5[1m]` is `claude-opus-5-5`
#: with a larger window, not a second model (issue #1710).
_CONTEXT_WINDOW_TAG = re.compile(r"(?<=[^\]\s/])\[[0-9]+[km]\]\Z")


class EvidenceUnknown(ValueError):
    """Evidence could not establish an identity, adapter, or reviewed artifact."""


class EvidenceRefused(ValueError):
    """Readable evidence establishes a violated boundary or fabricated claim."""


SnapshotFn = Callable[[Path, Path | None], tuple[dict[str, Any], list[dict[str, Any]], str]]


_MAX_JSON_DEPTH = 128
_MAX_PACKET_BYTES = 16 * 1024 * 1024


def _reject_non_standard_json_constant(token: str) -> Any:
    raise ValueError(f"non-standard JSON constant {token!r}")


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON object key {key!r}")
        obj[key] = value
    return obj


def _exceeds_json_depth(value: Any, max_depth: int = _MAX_JSON_DEPTH) -> bool:
    """Iteratively verify nesting depth without consuming Python call-stack frames."""
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > max_depth:
            return True
        if isinstance(current, dict):
            for child in current.values():
                if isinstance(child, (dict, list, tuple)):
                    stack.append((child, depth + 1))
        elif isinstance(current, (list, tuple)):
            for child in current:
                if isinstance(child, (dict, list, tuple)):
                    stack.append((child, depth + 1))
    return False


def _strict_records_classified(text: str) -> tuple[list[dict[str, Any]] | None, str | None, str | None]:
    """Parse JSONL records with unique keys and safe depth, returning a structured error kind."""
    records: list[dict[str, Any]] = []
    for number, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line, object_pairs_hook=_reject_duplicate_json_keys)
        except RecursionError:
            return None, f"line {number} exceeds JSON nesting limit", "nesting"
        except ValueError as exc:
            if "duplicate JSON object key" in str(exc):
                return None, f"line {number} has {exc}", "duplicate_key"
            return None, f"line {number} is not JSON", "syntax"
        if not isinstance(record, dict):
            return None, f"line {number} is not a JSON object", "not_object"
        if _exceeds_json_depth(record):
            return None, f"line {number} exceeds maximum JSON nesting depth ({_MAX_JSON_DEPTH})", "nesting"
        records.append(record)
    return records, None, None


def strict_records(text: str) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Every non-blank line a JSON object with unique keys and safe depth, or a refusal."""
    records, error, _ = _strict_records_classified(text)
    return records, error


def snapshot_jsonl(path: Path, root: Path | None = None) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """Hash exactly the bytes parsed, not a later read of a growing session."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise EvidenceUnknown(f"cannot read evidence {path}: {exc}") from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise EvidenceUnknown(f"unreadable evidence {path}: {exc}") from exc
    records, error = strict_records(text)
    if error:
        raise EvidenceUnknown(f"unreadable evidence {path}: {error}")
    assert records is not None
    return (
        {
            "path": path.relative_to(root).as_posix() if root else path.name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
        },
        records,
        text,
    )


def _open_regular_no_symlinks(path: Path, label: str) -> int:
    """Open a file without following any symlink along any path component (fail closed).

    Uses ``O_PATH | O_DIRECTORY | O_NOFOLLOW`` for ancestor directory descriptors when
    available so readable packets beneath search-only (``0711``) directories succeed,
    falling back to ``O_RDONLY | O_DIRECTORY | O_NOFOLLOW`` on platforms without
    ``O_PATH``, and failing closed whenever ``O_NOFOLLOW`` is unavailable.
    """
    if not hasattr(os, "O_NOFOLLOW"):
        raise EvidenceUnknown(
            f"platform lacks O_NOFOLLOW; cannot safely read {label} without following symlinks"
        )
    cloexec = getattr(os, "O_CLOEXEC", 0)
    nonblock = getattr(os, "O_NONBLOCK", 0)
    o_path = getattr(os, "O_PATH", None)
    dir_access = o_path if o_path is not None else os.O_RDONLY
    anchor_flags = dir_access | os.O_DIRECTORY | cloexec
    dir_flags = dir_access | os.O_DIRECTORY | os.O_NOFOLLOW | cloexec
    file_flags = os.O_RDONLY | os.O_NOFOLLOW | nonblock | cloexec

    raw_parts = path.parts
    if not raw_parts:
        raise EvidenceUnknown(f"invalid empty {label} path")
    if path.is_absolute():
        anchor = raw_parts[0]
        parts = [p for p in raw_parts[1:] if p not in ("", ".")]
    else:
        anchor = "."
        parts = [p for p in raw_parts if p not in ("", ".")]
    if not parts:
        raise EvidenceUnknown(f"{label} path {path} does not name a file")
    if any(p == ".." for p in parts):
        raise EvidenceRefused(f"{label} path {str(path)!r} must not contain '..'")

    try:
        dir_fd = os.open(anchor, anchor_flags)
    except OSError as exc:
        raise EvidenceUnknown(f"cannot open root directory for {label} {path}: {exc}") from exc
    try:
        for part in parts[:-1]:
            try:
                next_fd = os.open(part, dir_flags, dir_fd=dir_fd)
            except OSError as exc:
                is_link = exc.errno == errno.ELOOP
                if not is_link and exc.errno == errno.ENOTDIR:
                    try:
                        is_link = stat.S_ISLNK(os.lstat(part, dir_fd=dir_fd).st_mode)
                    except OSError:
                        is_link = False
                if is_link:
                    raise EvidenceRefused(
                        f"{label} path component {part!r} must not be a symlink"
                    ) from None
                raise EvidenceUnknown(f"cannot traverse {label} {path}: {exc}") from exc
            os.close(dir_fd)
            dir_fd = next_fd
        final_name = parts[-1]
        try:
            return os.open(final_name, file_flags, dir_fd=dir_fd)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise EvidenceRefused(f"{label} {final_name!r} must not be a symlink") from None
            raise EvidenceUnknown(f"cannot read {label} {path}: {exc}") from exc
    finally:
        os.close(dir_fd)


def snapshot_json_object(
    path: Path,
    label: str = "evidence",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Single-read, no-symlink snapshot of a regular UTF-8 JSON object file (#2230)."""
    fd = _open_regular_no_symlinks(path, label)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise EvidenceUnknown(f"{label} {path.name!r} is not a regular file")
        if st.st_size > _MAX_PACKET_BYTES:
            raise EvidenceUnknown(f"{label} {path.name!r} exceeds maximum size ({_MAX_PACKET_BYTES} bytes)")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_PACKET_BYTES:
                raise EvidenceUnknown(f"{label} {path.name!r} exceeds maximum size ({_MAX_PACKET_BYTES} bytes)")
            chunks.append(chunk)
        raw = b"".join(chunks)
    except OSError as exc:
        raise EvidenceUnknown(f"cannot read {label} {path}: {exc}") from exc
    finally:
        os.close(fd)

    if not raw:
        raise EvidenceUnknown(f"{label} {path.name!r} is empty")
    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise EvidenceUnknown(f"{label} {path.name!r} is not valid UTF-8: {exc}") from exc
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_non_standard_json_constant,
        )
    except RecursionError as exc:
        raise EvidenceUnknown(
            f"{label} {path.name!r} exceeds maximum JSON nesting depth ({_MAX_JSON_DEPTH})"
        ) from exc
    except ValueError as exc:
        raise EvidenceUnknown(f"{label} {path.name!r} is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise EvidenceUnknown(f"{label} {path.name!r} must contain a JSON object")
    if _exceeds_json_depth(parsed):
        raise EvidenceUnknown(
            f"{label} {path.name!r} exceeds maximum JSON nesting depth ({_MAX_JSON_DEPTH})"
        )
    return (
        {
            "path": path.name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
        },
        parsed,
    )


def select_one(paths: list[Path], description: str) -> Path:
    """Require exactly one matching evidence file; zero or many is UNKNOWN."""
    if len(paths) != 1:
        raise EvidenceUnknown(f"expected one {description}, found {len(paths)}")
    return paths[0]


def bare_model(name: str) -> str:
    """A model name without its trailing context-window tag."""
    return _CONTEXT_WINDOW_TAG.sub("", name)


def redact_home_account(recorded: str, home: Path | None = None) -> str:
    """Replace the host account's name in a recorded evidence path (issue #1689)."""
    home = home or Path.home()
    plain = home.as_posix()
    if not plain.startswith("/") or home.name in ("", HOME_ACCOUNT_PLACEHOLDER):
        return recorded
    neutral = (home.parent / HOME_ACCOUNT_PLACEHOLDER).as_posix()
    out = recorded.replace(plain, neutral)
    neutral_encoded = re.sub(r"[^A-Za-z0-9]", "-", neutral)
    encodings = dict.fromkeys((re.sub(r"[^A-Za-z0-9]", "-", plain), plain.replace("/", "-")))
    parts = []
    for part in out.split("/"):
        for encoded in encodings:
            if part == encoded or part.startswith(encoded + "-"):
                part = neutral_encoded + part[len(encoded):]
                break
        parts.append(part)
    return "/".join(parts)


def _redact_value(value: Any, *, home: Path | None = None) -> Any:
    """Recursively redact host home account paths from any evidence/source field."""
    if isinstance(value, str):
        return redact_home_account(value, home=home)
    if isinstance(value, dict):
        return {k: _redact_value(v, home=home) for k, v in value.items()}
    if isinstance(value, tuple):
        return tuple(_redact_value(item, home=home) for item in value)
    if isinstance(value, list):
        return [_redact_value(item, home=home) for item in value]
    return value


_ALLOWED_MODEL_LEAF_KEYS = frozenset({
    "model",
    "model_id",
    "model_name",
    "served_model",
})
_FORBIDDEN_RECORD_TYPE_TOKENS = frozenset({
    "user",
    "human",
    "prompt",
    "input",
    "request",
})
_FORBIDDEN_PATH_SEGMENT_TOKENS = frozenset({
    "content",
    "text",
    "prompt",
    "input",
    "output",
    "arguments",
    "command",
    "cmd",
})


def _identifier_tokens(value: str) -> set[str]:
    """Split snake_case, kebab-case, camelCase, and acronym-to-word identifiers into lowercase tokens."""
    acronym_split = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", value)
    camel_split = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", acronym_split)
    return {tok.lower() for tok in re.split(r"[^A-Za-z0-9]+", camel_split) if tok}


@dataclass(frozen=True)
class ModelRecordRule:
    """Declares which observed record type and dotted field path carries a served model."""

    record_type: str
    field_path: tuple[str, ...]
    exclude_truthy_keys: tuple[str, ...] = ()
    record_filter: Callable[[dict[str, Any]], bool] | None = None


def _validate_model_record_rules(rules: object) -> tuple[ModelRecordRule, ...]:
    if not isinstance(rules, tuple) or not rules:
        raise EvidenceRefused("adapter must declare non-empty model_record_rules")
    validated: list[ModelRecordRule] = []
    for rule in rules:
        if not isinstance(rule, ModelRecordRule):
            raise EvidenceRefused("adapter model_record_rules entries must be ModelRecordRule instances")
        if not isinstance(rule.record_type, str) or not rule.record_type.strip():
            raise EvidenceRefused("model_record_rules entry must declare a non-empty record_type")
        if not _identifier_tokens(rule.record_type).isdisjoint(_FORBIDDEN_RECORD_TYPE_TOKENS):
            raise EvidenceRefused(
                f"model_record_rules may not source served models from input record type {rule.record_type!r}"
            )
        if not isinstance(rule.field_path, tuple) or not rule.field_path:
            raise EvidenceRefused("model_record_rules entry must declare a non-empty field_path")
        for key in rule.field_path:
            if not isinstance(key, str) or not key.strip():
                raise EvidenceRefused("model_record_rules field_path segments must be non-empty strings")
        leaf = rule.field_path[-1].strip().lower()
        if leaf not in _ALLOWED_MODEL_LEAF_KEYS:
            raise EvidenceRefused(
                f"model_record_rules leaf field {rule.field_path[-1]!r} is not an allowed model identity key"
            )
        for key in rule.field_path[:-1]:
            if not _identifier_tokens(key).isdisjoint(_FORBIDDEN_PATH_SEGMENT_TOKENS):
                raise EvidenceRefused(
                    f"model_record_rules may not traverse free-text/command field {key!r}"
                )
        if rule.record_filter is not None and not callable(rule.record_filter):
            raise EvidenceRefused("model_record_rules record_filter must be callable or None")
        validated.append(rule)
    return tuple(validated)


def _extract_structured_models(
    record: dict[str, Any],
    rules: tuple[ModelRecordRule, ...],
) -> list[str]:
    """Read served model tokens ONLY from adapter-declared record types and field paths."""
    found: list[str] = []
    rec_type = record.get("type")
    for rule in rules:
        if rec_type != rule.record_type:
            continue
        if any(bool(record.get(flag)) for flag in rule.exclude_truthy_keys):
            continue
        if rule.record_filter is not None:
            try:
                copied = copy.deepcopy(record)
            except RecursionError as exc:
                raise EvidenceUnknown("observed runtime record exceeds safe nesting depth") from exc
            if not rule.record_filter(copied):
                continue
        cursor: Any = record
        for key in rule.field_path:
            if not isinstance(cursor, dict):
                cursor = None
                break
            cursor = cursor.get(key)
        if isinstance(cursor, str) and cursor.strip():
            found.append(cursor.strip())
    return found


def _parse_verified_records(raw: bytes, label: str) -> list[dict[str, Any]]:
    """Parse structured JSONL/JSON records directly from verified on-disk bytes."""
    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise EvidenceRefused(
            f"observed runtime artifact {label!r} is not UTF-8 structured evidence"
        ) from exc
    records, error, error_kind = _strict_records_classified(text)
    if error is None and records is not None:
        return records
    if error_kind == "nesting":
        raise EvidenceUnknown(f"observed runtime artifact {label!r}: {error}")
    try:
        parsed = json.loads(text, object_pairs_hook=_reject_duplicate_json_keys)
    except RecursionError as exc:
        raise EvidenceUnknown(
            f"observed runtime artifact {label!r} exceeds maximum JSON nesting depth ({_MAX_JSON_DEPTH})"
        ) from exc
    except ValueError as exc:
        raise EvidenceRefused(
            f"observed runtime artifact {label!r} is not parseable structured records: {error}"
        ) from exc
    if isinstance(parsed, dict):
        if _exceeds_json_depth(parsed):
            raise EvidenceUnknown(
                f"observed runtime artifact {label!r} exceeds maximum JSON nesting depth ({_MAX_JSON_DEPTH})"
            )
        return [parsed]
    if isinstance(parsed, list) and all(isinstance(item, dict) for item in parsed):
        if _exceeds_json_depth(parsed):
            raise EvidenceUnknown(
                f"observed runtime artifact {label!r} exceeds maximum JSON nesting depth ({_MAX_JSON_DEPTH})"
            )
        return parsed
    raise EvidenceRefused(f"observed runtime artifact {label!r} must contain JSON object records")


@dataclass(frozen=True)
class AdapterRequest:
    """Role-neutral evidence lookup request; never carries a caller model."""

    role: str
    selector_kind: str
    selector_value: Any
    options: Mapping[str, Any] = field(default_factory=dict)
    pre_sources: tuple[dict[str, Any], ...] = ()
    pre_observed_paths: tuple[Path, ...] = ()
    snapshot_fn: SnapshotFn = snapshot_jsonl


@dataclass(frozen=True)
class AdapterResult:
    """Observed runtime identity, provenance pointers, and parsed records."""

    runtime: str
    kind: str
    models: tuple[str, ...]
    evidence: dict[str, Any]
    records: list[dict[str, Any]]
    sources: tuple[dict[str, Any], ...]
    observed_paths: tuple[Path, ...] = ()


@runtime_checkable
class RuntimeEvidenceAdapter(Protocol):
    """Contract every counter-model runtime-evidence harness adapter implements."""

    runtime: str
    supported_roles: frozenset[str]
    selector_kinds: frozenset[str]
    required_evidence_keys: tuple[str, ...]
    evidence_pointer_key: str
    model_record_rules: tuple[ModelRecordRule, ...]

    def derive(self, request: AdapterRequest) -> AdapterResult:
        """Read runtime artifacts and derive model identities + provenance."""
        ...

    def review_inputs(self, records: list[dict[str, Any]]) -> list[tuple[int, str]]:
        """Extract chronological user prompt texts for artifact binding."""
        ...

    def review_commands(self, records: list[dict[str, Any]]) -> list[tuple[str, str]]:
        """Extract verified shell command/output pairs from runtime records."""
        ...

    def review_report_text(self, record: dict[str, Any]) -> str:
        """Extract assistant report text from one parsed runtime record."""
        ...


def is_valid_relative_posix_path(recorded: object) -> bool:
    """Validate raw relative POSIX path syntax before Path() normalization."""
    if not isinstance(recorded, str) or not recorded or recorded != recorded.strip():
        return False
    if recorded.startswith("/") or recorded.endswith("/") or "\\" in recorded or "//" in recorded:
        return False
    return all(seg not in ("", ".", "..") for seg in recorded.split("/"))


def _path_matches_observed(recorded: str, observed_path: Path, *, home: Path | None = None) -> bool:
    """Confirm recorded source path is a bounded relative trailing suffix of observed_path."""
    if not is_valid_relative_posix_path(recorded):
        return False
    rec_parts = tuple(recorded.split("/"))
    candidates: list[tuple[str, ...]] = []
    for base in (observed_path.as_posix(), observed_path.resolve().as_posix()):
        candidates.append(Path(base).parts)
        candidates.append(Path(redact_home_account(base, home=home)).parts)
    n = len(rec_parts)
    return any(len(cand) >= n and cand[-n:] == rec_parts for cand in candidates)


def _validate_observed_source(
    source: object,
    observed_path: object,
    *,
    home: Path | None = None,
) -> tuple[dict[str, Any], bytes]:
    if not isinstance(source, dict):
        raise EvidenceRefused("adapter source entry must be a mapping")
    path = source.get("path")
    sha = source.get("sha256")
    size = source.get("bytes")
    if not isinstance(path, str) or not path.strip():
        raise EvidenceRefused("adapter source must record an observed non-empty path")
    if not isinstance(sha, str) or not _SHA256_RE.fullmatch(sha) or sha == _ZERO_SHA256:
        raise EvidenceRefused(
            "adapter source must record a non-zero 64-hex sha256 over observed runtime bytes"
        )
    if type(size) is not int or size <= 0:
        raise EvidenceRefused("adapter source must record a positive byte count over observed bytes")
    if not isinstance(observed_path, Path) or not observed_path.is_file():
        raise EvidenceRefused(
            f"adapter source {path!r} does not bind an existing observed runtime artifact"
        )
    if not _path_matches_observed(path, observed_path, home=home):
        raise EvidenceRefused(
            f"adapter source path {path!r} does not match observed runtime artifact {observed_path.name!r}"
        )
    try:
        raw = observed_path.read_bytes()
    except OSError as exc:
        raise EvidenceUnknown(f"cannot verify observed runtime artifact {observed_path}: {exc}") from exc
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha:
        raise EvidenceRefused(
            f"adapter source {path!r} digest/size does not match observed runtime artifact bytes"
        )
    return dict(source), raw


def _validate_identity(identity: object, runtime: str) -> str:
    if not isinstance(identity, str) or not identity.strip():
        raise EvidenceRefused("adapter returned a blank or non-string model identity")
    prefix = f"{runtime}/"
    if not identity.startswith(prefix):
        raise EvidenceRefused(
            f"adapter for {runtime!r} returned identity {identity!r} outside its runtime prefix"
        )
    tail = identity[len(prefix):].strip()
    if not tail or tail.startswith("<") or tail != identity[len(prefix):]:
        raise EvidenceRefused(
            f"adapter for {runtime!r} returned sentinel or malformed identity {identity!r}"
        )
    return identity


def _records_ground_identity(
    records: list[dict[str, Any]],
    identity: str,
    rules: tuple[ModelRecordRule, ...],
) -> bool:
    """Confirm the claimed model token appears in an adapter-declared served-model record field."""
    model_name = bare_model(identity.split("/", 1)[1])
    full_bare = bare_model(identity)
    for record in records:
        for candidate in _extract_structured_models(record, rules):
            normalized = bare_model(candidate)
            if normalized == model_name or normalized == full_bare:
                return True
    return False


def verify_adapter_result(
    result: AdapterResult,
    request: AdapterRequest,
    *,
    expected_runtime: str | None = None,
    model_record_rules: tuple[ModelRecordRule, ...] = (),
    evidence_pointer_key: str | None = None,
    is_path_selector: bool = False,
    home: Path | None = None,
) -> AdapterResult:
    """Enforce the anti-fabrication contract on every adapter output."""
    if not isinstance(result, AdapterResult):
        raise EvidenceRefused("adapter must return an AdapterResult")
    rules = _validate_model_record_rules(model_record_rules)
    if request.role not in VALID_ROLES:
        raise EvidenceRefused(f"unsupported evidence role {request.role!r}")
    forbidden = sorted(FORBIDDEN_OPTION_KEYS.intersection(request.options))
    if forbidden:
        raise EvidenceRefused(
            f"adapters never accept caller-supplied identity option(s): {', '.join(forbidden)}"
        )
    if not isinstance(result.runtime, str) or not result.runtime.strip():
        raise EvidenceRefused("adapter result must declare a non-empty runtime name")
    if expected_runtime is not None and result.runtime != expected_runtime:
        raise EvidenceRefused(
            f"adapter for {expected_runtime!r} returned mismatched runtime {result.runtime!r}"
        )
    if not isinstance(result.models, tuple) or not result.models:
        raise EvidenceRefused(
            f"adapter for {result.runtime!r} returned no derived model identity"
        )
    models = tuple(_validate_identity(item, result.runtime) for item in result.models)
    if request.role == "reviewer" and len(models) != 1:
        raise EvidenceUnknown(
            f"reviewer evidence for {result.runtime!r} must resolve exactly one model, "
            f"got {len(models)}"
        )
    if not isinstance(result.sources, tuple) or not result.sources:
        raise EvidenceRefused(
            f"adapter for {result.runtime!r} answered an identity with no observed runtime source"
        )
    if not isinstance(result.observed_paths, tuple) or len(result.observed_paths) != len(result.sources):
        raise EvidenceRefused(
            f"adapter for {result.runtime!r} must bind every declared source to an observed artifact file"
        )
    validated_pairs = [
        _validate_observed_source(src, obs, home=home)
        for src, obs in zip(result.sources, result.observed_paths, strict=True)
    ]
    sources = tuple(src for src, _ in validated_pairs)
    primary_raw = validated_pairs[-1][1]
    disk_records = _parse_verified_records(primary_raw, sources[-1]["path"])
    if not isinstance(result.records, list) or not result.records or not all(
        isinstance(r, dict) for r in result.records
    ):
        raise EvidenceRefused(
            f"adapter for {result.runtime!r} returned identity without observed runtime records"
        )
    if not disk_records or result.records != disk_records:
        raise EvidenceRefused(
            f"adapter for {result.runtime!r} returned records that disagree with observed artifact bytes"
        )
    for identity in models:
        if not _records_ground_identity(disk_records, identity, rules):
            raise EvidenceRefused(
                f"adapter for {result.runtime!r} returned identity {identity!r} "
                "not grounded in adapter-declared served-model record fields"
            )
    if not isinstance(result.evidence, dict):
        raise EvidenceRefused(f"adapter for {result.runtime!r} must return an evidence mapping")

    evidence = dict(result.evidence)
    if result.kind != request.selector_kind:
        raise EvidenceRefused(
            f"adapter result kind {result.kind!r} disagrees with requested selector kind "
            f"{request.selector_kind!r}"
        )
    if is_path_selector or request.selector_kind == "rollout":
        if result.observed_paths[-1].resolve() != Path(request.selector_value).resolve():
            raise EvidenceRefused("adapter observed artifact path disagrees with requested selector")
    elif request.selector_kind == "exec_log":
        if evidence.get("thread_id") != request.selector_value:
            raise EvidenceRefused("adapter evidence thread_id disagrees with requested exec_log thread")
    elif evidence.get(request.selector_kind) != request.selector_value:
        raise EvidenceRefused(
            f"adapter evidence {request.selector_kind!r} disagrees with requested selector"
        )
    if evidence_pointer_key is not None:
        source_paths = {src["path"] for src in sources}
        if evidence.get(evidence_pointer_key) not in source_paths:
            raise EvidenceRefused(
                f"adapter evidence {evidence_pointer_key!r} does not identify a verified observed source"
            )
    if "runtime" in evidence and evidence["runtime"] != result.runtime:
        raise EvidenceRefused("adapter evidence runtime disagrees with AdapterResult.runtime")
    if "models" in evidence and list(evidence["models"]) != list(models):
        raise EvidenceRefused("adapter evidence models disagree with AdapterResult.models")
    if "kind" in evidence and evidence["kind"] != result.kind:
        raise EvidenceRefused("adapter evidence kind disagrees with AdapterResult.kind")

    redacted_sources = [_redact_value(dict(src), home=home) for src in sources]
    redacted_evidence = _redact_value(evidence, home=home)
    redacted_evidence.update({
        "kind": result.kind,
        "runtime": result.runtime,
        "models": list(models),
        "sources": redacted_sources,
    })
    if result.kind == "exec_log":
        redacted_evidence["exec_log"] = redacted_sources[0]["path"]

    return AdapterResult(
        runtime=result.runtime,
        kind=result.kind,
        models=models,
        evidence=redacted_evidence,
        records=result.records,
        sources=tuple(redacted_sources),
        observed_paths=result.observed_paths,
    )


class AdapterRegistry:
    """Fail-closed registry of counter-model runtime-evidence adapters."""

    def __init__(self, adapters: tuple[RuntimeEvidenceAdapter, ...] = ()) -> None:
        self._adapters: dict[str, RuntimeEvidenceAdapter] = {}
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter: RuntimeEvidenceAdapter) -> None:
        runtime = getattr(adapter, "runtime", "")
        if not isinstance(runtime, str) or not runtime.strip():
            raise EvidenceRefused("cannot register an adapter without a non-empty runtime name")
        if runtime in self._adapters:
            raise EvidenceRefused(f"runtime evidence adapter already registered for {runtime!r}")
        _validate_model_record_rules(getattr(adapter, "model_record_rules", ()))
        self._adapters[runtime] = adapter

    def has(self, runtime: str) -> bool:
        return runtime in self._adapters

    def runtimes(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))

    def selector_kinds(self) -> frozenset[str]:
        kinds: set[str] = set()
        for adapter in self._adapters.values():
            kinds.update(adapter.selector_kinds)
        return frozenset(kinds)

    def path_selector_kinds(self) -> frozenset[str]:
        kinds: set[str] = {"rollout"}
        for adapter in self._adapters.values():
            kinds.update(getattr(adapter, "path_selector_kinds", frozenset()))
        return frozenset(kinds)

    def cli_selector_specs(self) -> tuple[tuple[str, str, str], ...]:
        """Return deterministic (role, selector_kind, flag_name) specs for registered adapters."""
        seen: set[tuple[str, str]] = set()
        specs: list[tuple[str, str, str]] = []
        for runtime in sorted(self._adapters):
            adapter = self._adapters[runtime]
            for role in sorted(adapter.supported_roles):
                for kind in sorted(adapter.selector_kinds):
                    if (role, kind) in seen:
                        continue
                    seen.add((role, kind))
                    specs.append((role, kind, f"--{role}-{kind.replace('_', '-')}"))
        return tuple(specs)

    def runtime_for_selector(self, selector_kind: str) -> str | None:
        owners = [
            runtime
            for runtime, adapter in self._adapters.items()
            if selector_kind in adapter.selector_kinds
        ]
        return owners[0] if len(owners) == 1 else None

    def get(self, runtime: str) -> RuntimeEvidenceAdapter:
        adapter = self._adapters.get(runtime)
        if adapter is None:
            raise EvidenceUnknown(f"runtime evidence adapter unavailable for {runtime!r}")
        return adapter

    def derive(
        self,
        runtime: str,
        request: AdapterRequest,
        *,
        home: Path | None = None,
    ) -> AdapterResult:
        if request.role not in VALID_ROLES:
            raise EvidenceRefused(f"unsupported evidence role {request.role!r}")
        forbidden = sorted(FORBIDDEN_OPTION_KEYS.intersection(request.options))
        if forbidden:
            raise EvidenceRefused(
                f"adapters never accept caller-supplied identity option(s): {', '.join(forbidden)}"
            )
        adapter = self.get(runtime)
        if request.role not in adapter.supported_roles:
            raise EvidenceRefused(
                f"adapter for {runtime!r} does not support role {request.role!r}"
            )
        if request.selector_kind not in adapter.selector_kinds:
            raise EvidenceRefused(
                f"adapter for {runtime!r} does not support selector {request.selector_kind!r}"
            )
        try:
            raw_result = adapter.derive(request)
        except (EvidenceUnknown, EvidenceRefused):
            raise
        except (FileNotFoundError, PermissionError, OSError, ImportError) as exc:
            raise EvidenceUnknown(
                f"runtime evidence adapter {runtime!r} unavailable: {exc}"
            ) from exc
        return verify_adapter_result(
            raw_result,
            request,
            expected_runtime=runtime,
            model_record_rules=adapter.model_record_rules,
            evidence_pointer_key=adapter.evidence_pointer_key,
            is_path_selector=request.selector_kind in getattr(adapter, "path_selector_kinds", frozenset()),
            home=home,
        )
