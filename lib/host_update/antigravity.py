"""AGY topic copies, with no native CLI or credential-store access."""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lib.antigravity_skills import build

from .host import CopyAdapter
from .models import Action, AdapterError, AdapterResult, Conflict, Policy, State
from .scope import Scope
from .source import home_protected_roots
from .store import read_ledger

if TYPE_CHECKING:
    from lib.antigravity_global_rules import GlobalRulesOutcome

_STATE_ORDER = {
    State.UNKNOWN: 0,
    State.UNMANAGED: 1,
    State.HAND_EDITED: 2,
    State.ABSENT: 3,
    State.STALE: 4,
    State.CURRENT: 5,
}

if TYPE_CHECKING:
    from lib.antigravity_mcp import AgyMcpReport


def yaml_module(harness):
    """Only a selected YAML reader needs this optional runtime dependency."""
    try:
        import yaml
    except ModuleNotFoundError as error:
        if error.name != "yaml":
            raise
        raise AdapterError(f"UNAVAILABLE: {harness}: missing module yaml (PyYAML)", exit_code=4,
                           remedy="install PyYAML for this YAML adapter; stdlib components remain usable") from error
    return yaml


class AntigravityAdapter(CopyAdapter):
    harness = "antigravity"
    prefix = (".gemini", "config")

    def legacy_source(self, name, content):
        yaml = yaml_module(self.harness)
        try:
            sections = re.split(r"(?m)^---[ \t]*$", content.decode(), maxsplit=2)
            if len(sections) != 3 or sections[0]:
                return False
            metadata = yaml.safe_load(sections[1])
            source = metadata.get("metadata", {}).get("source")
            commands = "claude-power-pack/.claude/commands/"
            # Command-derived skills are AGY-only (#2056). The Claude topic
            # adapter binds this same function, and must not claim them.
            if self.harness == "antigravity" and isinstance(source, str) and source.startswith(commands):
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
    ) -> AgyMcpReport:
        """Read-only AGY global MCP config drift check under the adapter's home and deferrals."""
        from lib.antigravity_mcp import check_agy_mcp, default_desired_servers

        specs = default_desired_servers() if desired is None else desired
        is_selected = bool(self.selected) if selected is None else selected
        return check_agy_mcp(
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
    ) -> AgyMcpReport:
        """Option B key-scoped AGY global MCP merge under the adapter's home and deferrals."""
        from lib.antigravity_mcp import default_desired_servers, merge_agy_mcp

        specs = default_desired_servers() if desired is None else desired
        return merge_agy_mcp(
            self.home,
            specs,
            adopt=frozenset(adopt),
            deferred=self.deferred,
            lock_timeout=lock_timeout,
        )

    def global_rules_check(
        self, *, selected: str | None = None, lock_timeout: float = 5.0
    ) -> GlobalRulesOutcome:
        """Inspect ~/.gemini/config/GEMINI.md via the Option B global-rules helper (#1890)."""
        from lib.antigravity_global_rules import check as check_global_rules

        mode = selected if selected is not None else (
            "auto" if self.selected is None else ("yes" if self.selected else "no")
        )
        return check_global_rules(self.home, selected=mode, lock_timeout=lock_timeout)

    def global_rules_sync(
        self, *, adopt: bool = False, selected: str | None = None, lock_timeout: float = 5.0
    ) -> GlobalRulesOutcome:
        """Synchronize ~/.gemini/config/GEMINI.md under CPP's advisory lock (#1890)."""
        from lib.antigravity_global_rules import write as write_global_rules

        mode = selected if selected is not None else (
            "auto" if self.selected is None else ("yes" if self.selected else "no")
        )
        return write_global_rules(self.home, adopt=adopt, selected=mode, lock_timeout=lock_timeout)

    def _global_rules_deferred(self) -> bool:
        target = self.home.joinpath(*self.prefix, "GEMINI.md")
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
        from lib.antigravity_global_rules import source_status, target_status

        src_state, _src_text, _src_detail = source_status(self.home)
        if src_state != "absent":
            return True
        tgt_state, _tgt_detail = target_status(self.home)
        return tgt_state != "absent"

    def preflight_global_rules(self, *, lock_timeout: float = 5.0) -> None:
        """Fail closed before mutating skills if global-rules inputs are unexaminable (#1890)."""
        if self._global_rules_deferred() or not self._global_rules_applicable():
            return
        outcome = self.global_rules_check(selected="yes", lock_timeout=lock_timeout)
        if outcome.exit_code == 4:
            note = outcome.notes[0] if outcome.notes else "antigravity global rules unknown"
            raise AdapterError(note, exit_code=4, state=State.UNKNOWN)

    def apply_global_rules(
        self,
        row: AdapterResult,
        *,
        verify_only: bool,
        adopt: bool = False,
        lock_timeout: float = 5.0,
    ) -> AdapterResult:
        """Merge Option B global rules check/sync into an Antigravity AdapterResult (#1890).

        When BOTH ~/.claude/CLAUDE.md and ~/.gemini/config/GEMINI.md are genuinely
        absent (ENOENT under a verified non-symlink home), there is no global-rules
        source or managed file to verify and the skills verdict stands. Otherwise,
        global rules deferral, drift, refusals, or unknown outcomes are merged into
        ``row`` while strictly preserving HostReport schema 2 invariants.
        """
        if not row.selected:
            return row
        if not self._global_rules_applicable():
            return row

        if self._global_rules_deferred():
            note = "surface deferred to its declared manager"
            remedy = "refresh through the declared surface owner"
            conflict = Conflict("global-rules", "GEMINI.md", State.UNMANAGED, note)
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
            if not verify_only and outcome.verdict == "wrote" and row.exit_code == 0 and row.action == Action.UNCHANGED:
                return replace(row, action=Action.REFRESHED)
            return row

        note = outcome.notes[0] if outcome.notes else f"antigravity global rules {outcome.verdict}"
        if outcome.exit_code == 4:
            conflict = Conflict("global-rules", "GEMINI.md", State.UNKNOWN, note)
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
                return replace(
                    row,
                    after=merged_after,
                    action=row.action,
                    exit_code=1,
                    reason=merged_reason,
                )
            merged_action = Action.UNCHANGED if verify_only else Action.NOT_ATTEMPTED
            return replace(
                row,
                after=merged_after,
                action=merged_action,
                exit_code=4,
                reason=merged_reason,
            )

        verdict_map = {
            "stale": State.STALE,
            "absent": State.ABSENT,
            "hand-edited": State.HAND_EDITED,
            "unmanaged": State.UNMANAGED,
            "oversize": State.UNMANAGED,
            "refused-oversize": State.UNMANAGED,
            "refused": State.HAND_EDITED if "hand-edited" in note else State.UNMANAGED,
        }
        mapped = verdict_map.get(outcome.verdict, State.UNMANAGED)
        conflict = Conflict("global-rules", "GEMINI.md", mapped, note)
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
        return replace(
            row,
            after=merged_after,
            action=merged_action,
            exit_code=1,
            reason=merged_reason,
        )


@dataclass(frozen=True)
class HomeOwnership:
    """Read-only summary of CPP Antigravity ownership evidence in a shared HOME (#2124)."""

    state: str  # "owned" | "none" | "unknown"
    evidence: tuple[str, ...] = ()
    unknowns: tuple[str, ...] = ()


def inspect_home_ownership(home: Path) -> HomeOwnership:
    """Inspect a shared HOME for CPP Antigravity ownership without writing, locking, or blocking.

    Checks all four CPP ownership surfaces using the existing O_NOFOLLOW | O_NONBLOCK readers:
    1. Skills ownership ledger (~/.gemini/config/skills/.cpp-managed/ownership.json)
    2. Legacy SKILL.md CPP source markers (topic and command skills)
    3. MCP ownership ledger (~/.gemini/config/.cpp-managed/mcp-ownership.json)
    4. CPP-managed GEMINI.md header marker (plus non-regular/unreadable GEMINI.local.md)

    Fails closed to ``state="unknown"`` on any symlink, FIFO, non-regular file, EACCES,
    corrupt ledger, conflicting legacy marker, or missing PyYAML when a SKILL.md is present.
    """
    from lib.antigravity_global_rules import (
        MARKER,
        _check_home_not_symlink,
        _normalize_absolute,
        _open_dir_nofollow,
        _read_regular_at,
    )
    from lib.antigravity_mcp import McpConfigUnknown, _read_ownership

    evidence: list[str] = []
    unknowns: list[str] = []

    try:
        base_home = _normalize_absolute(home)
    except OSError as exc:
        return HomeOwnership("unknown", (), (f"home: {exc}",))

    home_err = _check_home_not_symlink(base_home)
    if home_err is not None:
        return HomeOwnership("unknown", (), (home_err,))

    # 1 & 2: Skills ledger and legacy SKILL.md source markers via AntigravityAdapter.
    try:
        adapter = AntigravityAdapter(base_home, selected=None)
        skills_root = base_home.joinpath(*adapter.prefix, "skills")
        anchor = adapter.anchor()
        for location in (skills_root.parent, skills_root):
            try:
                with anchor.directory(location):
                    pass
            except FileNotFoundError:
                pass
        policy = Policy(
            skills_root,
            skills_root / ".cpp-managed" / "ownership.json",
            skills_root.parent / ".cpp-skill-install.lock",
            skills_root / ".cpp-managed" / "work",
            partial_refresh=True,
        )
        scope = Scope(policy, owner=adapter.harness)
        ledger_present = scope.stat(policy.ledger_path) is not None
        records = read_ledger(scope)
        if records or ledger_present:
            evidence.append("skills-ledger")
        legacy = adapter.legacy(scope, set(records))
        if legacy:
            evidence.append("legacy-skills")
    except (AdapterError, OSError) as exc:
        unknowns.append(f"skills: {exc}")

    # 3 & 4: Open ~/.gemini/config once with the shared OS-root-alias O_NOFOLLOW policy,
    # then inspect both MCP ownership ledger and CPP-managed GEMINI.md (+ GEMINI.local.md).
    config_dir = base_home.joinpath(*AntigravityAdapter.prefix)
    cfg_fd: int | None = None
    try:
        cfg_fd = _open_dir_nofollow(config_dir, create=False)
    except FileNotFoundError:
        cfg_fd = None
    except OSError as exc:
        unknowns.append(f"global-rules-dir: {exc}")

    if cfg_fd is not None:
        try:
            try:
                owned_mcp = _read_ownership(cfg_fd)
                mcp_ledger_present = False
                try:
                    managed_fd = os.open(
                        ".cpp-managed",
                        os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0),
                        dir_fd=cfg_fd,
                    )
                except FileNotFoundError:
                    managed_fd = None
                if managed_fd is not None:
                    try:
                        os.stat("mcp-ownership.json", dir_fd=managed_fd, follow_symlinks=False)
                        mcp_ledger_present = True
                    except FileNotFoundError:
                        mcp_ledger_present = False
                    finally:
                        os.close(managed_fd)
                if owned_mcp or mcp_ledger_present:
                    evidence.append("mcp-ledger")
            except (McpConfigUnknown, OSError) as exc:
                unknowns.append(f"mcp-ledger: {exc}")

            tgt_status, tgt_text, _tgt_mode, tgt_detail = _read_regular_at(cfg_fd, "GEMINI.md")
            if tgt_status == "error":
                unknowns.append(f"global-rules: {tgt_detail}")
            elif tgt_status == "ok" and tgt_text is not None:
                first_line = tgt_text.partition("\n")[0]
                if MARKER in first_line or any(f"<!-- {MARKER}:" in ln for ln in tgt_text.splitlines()):
                    evidence.append("managed-gemini-md")

            ext_status, _ext_text, _ext_mode, ext_detail = _read_regular_at(cfg_fd, "GEMINI.local.md")
            if ext_status == "error":
                unknowns.append(f"global-rules-extras: {ext_detail}")
        finally:
            os.close(cfg_fd)

    if unknowns:
        return HomeOwnership("unknown", tuple(evidence), tuple(unknowns))
    if evidence:
        return HomeOwnership("owned", tuple(evidence), ())
    return HomeOwnership("none", (), ())
