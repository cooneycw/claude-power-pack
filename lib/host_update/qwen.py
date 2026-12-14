"""Qwen Code (~/.qwen/skills/) managed topic and command copies (#2078).

Option B managed copies with no symlinks, no native CLI or credential-store
access, O_NOFOLLOW prefix confinement, and foreign sibling preservation.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .antigravity import yaml_module
from .host import CopyAdapter
from .models import Action, AdapterError, AdapterResult, Conflict, State
from .source import home_protected_roots

if TYPE_CHECKING:
    from lib.qwen_global_rules import QwenGlobalRulesReport
    from lib.qwen_mcp import QwenMcpReport

_STATE_ORDER = {
    State.UNKNOWN: 0,
    State.UNMANAGED: 1,
    State.HAND_EDITED: 2,
    State.STALE: 3,
    State.ABSENT: 4,
    State.CURRENT: 5,
    State.NOT_APPLICABLE: 6,
}


class QwenAdapter(CopyAdapter):
    harness = "qwen"
    prefix = (".qwen",)

    def preflight(self, request):
        root = self.home.joinpath(*self.prefix, "skills")
        source = request.revision.snapshot_root
        root_phys = root.resolve()
        source_phys = source.resolve()
        if root_phys.is_relative_to(source_phys) or source_phys.is_relative_to(root_phys):
            raise AdapterError("install and canonical source scopes overlap", state=State.UNMANAGED)
        return super().preflight(request)

    def legacy_source(self, name, content):
        yaml = yaml_module(self.harness)
        try:
            sections = re.split(r"(?m)^---[ \t]*$", content.decode(), maxsplit=2)
            if len(sections) != 3 or sections[0]:
                return False
            metadata = yaml.safe_load(sections[1])
            if not isinstance(metadata, dict):
                return False
            meta_block = metadata.get("metadata")
            if not isinstance(meta_block, dict):
                return False
            source = meta_block.get("source")
            commands = "claude-power-pack/.claude/commands/"
            if self.harness == "qwen" and isinstance(source, str) and source.startswith(commands):
                parts = source.removeprefix(commands).removesuffix(".md").split("/")
                if len(parts) != 2 or not source.endswith(".md") or "-".join(parts) != name:
                    raise AdapterError("CPP command source marker and installed package name disagree",
                                       exit_code=4, remedy="review the renamed/ambiguous legacy installation")
                return True
            wanted = f"claude-power-pack/.claude/skills/{name}"
            if isinstance(source, str) and source.startswith("claude-power-pack/.claude/skills/") and source != wanted:
                raise AdapterError("CPP source marker and installed package name disagree", exit_code=4,
                                   remedy="review the renamed/ambiguous legacy installation")
            return source == wanted
        except (ValueError, IndexError, AttributeError, yaml.YAMLError):
            return False

    def build(self, revision, policy):
        if self._build is None or self._build.revision != revision.commit:
            yaml_module(self.harness)
            from lib.qwen_skills import build

            self._build = build(
                revision,
                protected=(revision.snapshot_root, *home_protected_roots(self.home), policy.install_root),
            )
        return self._build

    def mcp_check(
        self,
        *,
        desired: Mapping[str, Mapping[str, Any]] | None = None,
        selected: bool | None = None,
        lock_timeout: float = 5.0,
    ) -> QwenMcpReport:
        """Read-only Qwen global MCP config drift check under the adapter's home and deferrals."""
        from lib.qwen_mcp import check_qwen_mcp, default_desired_servers

        specs = default_desired_servers() if desired is None else desired
        is_selected = bool(self.selected) if selected is None else selected
        return check_qwen_mcp(
            self.home,
            specs,
            selected=is_selected,
            deferred=self.deferred,
            lock_timeout=lock_timeout,
        )

    def mcp_merge(
        self,
        *,
        desired: Mapping[str, Mapping[str, Any]] | None = None,
        adopt: frozenset[str] = frozenset(),
        lock_timeout: float = 5.0,
    ) -> QwenMcpReport:
        """Option B key-scoped Qwen global MCP merge under the adapter's home and deferrals."""
        from lib.qwen_mcp import default_desired_servers, merge_qwen_mcp

        specs = default_desired_servers() if desired is None else desired
        return merge_qwen_mcp(
            self.home,
            specs,
            adopt=frozenset(adopt),
            deferred=self.deferred,
            lock_timeout=lock_timeout,
        )

    def global_rules_check(
        self, *, selected: str | None = None, lock_timeout: float = 5.0
    ) -> QwenGlobalRulesReport:
        """Inspect ~/.qwen/QWEN.md via the Option B global-rules helper (#2078)."""
        from lib.qwen_global_rules import check_qwen_global_rules

        mode = selected if selected is not None else (
            "auto" if self.selected is None else ("yes" if self.selected else "no")
        )
        return check_qwen_global_rules(
            self.home, selected=mode, deferred=self.deferred, lock_timeout=lock_timeout
        )

    def global_rules_sync(
        self, *, adopt: bool = False, selected: str | None = None, lock_timeout: float = 5.0
    ) -> QwenGlobalRulesReport:
        """Synchronize ~/.qwen/QWEN.md under CPP's advisory lock (#2078)."""
        from lib.qwen_global_rules import write_qwen_global_rules

        mode = selected if selected is not None else (
            "auto" if self.selected is None else ("yes" if self.selected else "no")
        )
        return write_qwen_global_rules(
            self.home, adopt=adopt, selected=mode, deferred=self.deferred, lock_timeout=lock_timeout
        )

    def _global_rules_deferred(self) -> bool:
        target = self.home.joinpath(*self.prefix, "QWEN.md")
        t_raw = str(target)
        t_phys = os.path.realpath(t_raw)
        t_lex = os.path.normpath(os.path.abspath(t_raw))
        for item in self.deferred:
            raw = item.strip()
            if not raw:
                continue
            if raw.startswith("~/"):
                expanded = str(self.home) + "/" + raw[2:]
            elif raw == "~":
                expanded = str(self.home)
            else:
                expanded = raw
            p_phys = os.path.realpath(expanded)
            p_lex = os.path.normpath(os.path.abspath(expanded))
            for p_cand, t_cand in ((p_phys, t_phys), (p_lex, t_lex)):
                try:
                    common = os.path.commonpath([p_cand, t_cand])
                except ValueError:
                    continue
                if common in (p_cand, t_cand):
                    return True
        return False

    def _global_rules_applicable(self) -> bool:
        for parent, name in ((self.home / ".claude", "CLAUDE.md"), (self.home / ".qwen", "QWEN.md")):
            try:
                if parent.is_symlink():
                    return True
                target = parent / name
                if target.is_symlink() or target.exists():
                    return True
            except OSError:
                return True
        return False

    def preflight_global_rules(self, *, lock_timeout: float = 5.0) -> None:
        """Fail closed before mutating skills if Qwen global-rules inputs are unexaminable (#2078)."""
        if self._global_rules_deferred() or not self._global_rules_applicable():
            return
        outcome = self.global_rules_check(selected="yes", lock_timeout=lock_timeout)
        if outcome.exit_code == 4:
            note = outcome.reason or "qwen global rules unknown"
            raise AdapterError(note, exit_code=4, state=State.UNKNOWN)

    def apply_global_rules(
        self,
        row: AdapterResult,
        *,
        verify_only: bool,
        adopt: bool = False,
        lock_timeout: float = 5.0,
    ) -> AdapterResult:
        """Merge Option B Qwen global rules check/sync into a Qwen AdapterResult (#2078)."""
        if not row.selected or not self._global_rules_applicable():
            return row

        if self._global_rules_deferred():
            note = "surface deferred to its declared manager"
            remedy = "refresh through the declared surface owner"
            conflict = Conflict("global-rules", "QWEN.md", State.UNMANAGED, note)
            merged_state = min((row.after.state, State.UNMANAGED), key=lambda s: _STATE_ORDER[s])
            merged_after = replace(
                row.after,
                state=merged_state,
                conflicts=(*row.after.conflicts, conflict),
                reason=f"{row.after.reason}; {note}" if row.after.reason else note,
            )
            if verify_only:
                merged_action = Action.UNCHANGED
            elif (
                row.action == Action.REFRESHED
                and merged_state in (State.UNMANAGED, State.HAND_EDITED)
                and merged_after.expected_packages > 0
                and all(
                    c.state in (State.UNMANAGED, State.HAND_EDITED, State.STALE, State.ABSENT)
                    for c in merged_after.conflicts
                )
            ):
                merged_action = Action.REFRESHED
            else:
                merged_action = Action.REFUSED
            merged_reason = f"{row.reason}; {note}" if row.reason else note
            return replace(
                row,
                after=merged_after,
                action=merged_action,
                exit_code=1,
                reason=merged_reason,
                remedy=row.remedy or remedy,
            )

        outcome = (
            self.global_rules_check(selected="yes", lock_timeout=lock_timeout)
            if verify_only
            else self.global_rules_sync(adopt=adopt, selected="yes", lock_timeout=lock_timeout)
        )
        if outcome.exit_code == 0:
            if not verify_only and outcome.action == "wrote" and row.exit_code == 0 and row.action == Action.UNCHANGED:
                return replace(row, action=Action.REFRESHED)
            return row

        note = outcome.reason or f"qwen global rules {outcome.verdict}"
        if outcome.exit_code == 4:
            conflict = Conflict("global-rules", "QWEN.md", State.UNKNOWN, note)
            merged_state = min((row.after.state, State.UNKNOWN), key=lambda s: _STATE_ORDER[s])
            merged_after = replace(
                row.after,
                state=merged_state,
                conflicts=(*row.after.conflicts, conflict),
                reason=f"{row.after.reason}; {note}" if row.after.reason else note,
            )
            if row.action == Action.REFRESHED:
                partial_note = f"skills refreshed on disk; global rules write failed ({note})"
                merged_reason = f"{row.reason}; {partial_note}" if row.reason else partial_note
                return replace(
                    row,
                    after=replace(merged_after, reason=partial_note),
                    action=Action.FAILED,
                    exit_code=1,
                    reason=merged_reason,
                )
            merged_reason = f"{row.reason}; {note}" if row.reason else note
            if row.exit_code == 1:
                return replace(row, after=merged_after, action=row.action, exit_code=1, reason=merged_reason)
            merged_action = Action.UNCHANGED if verify_only else Action.NOT_ATTEMPTED
            return replace(row, after=merged_after, action=merged_action, exit_code=4, reason=merged_reason)

        verdict_map = {
            "stale": State.STALE,
            "absent": State.ABSENT,
            "hand-edited": State.HAND_EDITED,
            "unmanaged": State.UNMANAGED,
            "refused": State.HAND_EDITED if "hand-edited" in note else State.UNMANAGED,
        }
        mapped = verdict_map.get(outcome.verdict, State.UNMANAGED)
        conflict = Conflict("global-rules", "QWEN.md", mapped, note)
        merged_state = min((row.after.state, mapped), key=lambda s: _STATE_ORDER[s])
        merged_after = replace(
            row.after,
            state=merged_state,
            conflicts=(*row.after.conflicts, conflict),
            reason=f"{row.after.reason}; {note}" if row.after.reason else note,
        )
        if verify_only:
            merged_action = Action.UNCHANGED
        elif (
            row.action == Action.REFRESHED
            and merged_state in (State.UNMANAGED, State.HAND_EDITED)
            and merged_after.expected_packages > 0
            and all(
                c.state in (State.UNMANAGED, State.HAND_EDITED, State.STALE, State.ABSENT)
                for c in merged_after.conflicts
            )
        ):
            merged_action = Action.REFRESHED
        else:
            merged_action = Action.REFUSED
        merged_reason = f"{row.reason}; {note}" if row.reason else note
        return replace(row, after=merged_after, action=merged_action, exit_code=1, reason=merged_reason)
