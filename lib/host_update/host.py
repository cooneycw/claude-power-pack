"""Production component registry; the neutral core and pi API are unchanged."""
from __future__ import annotations

import errno
import json
import os
import stat
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lib.antigravity_mcp import AgyMcpReport
    from lib.qwen_mcp import QwenMcpReport

from .driver import _error_result, _validate_revision, inspect, refresh
from .links import ClaudeLinks
from .models import (
    Action,
    AdapterError,
    AdapterResult,
    Conflict,
    Discovery,
    ExpectedBuild,
    Inspection,
    OwnedMember,
    Policy,
    Request,
    Revision,
    State,
)
from .scope import Scope, absolute, slug
from .store import _directories, _document, locked, read_ledger, validate_build

INCLUDED = ("claude-topics", "codex", "antigravity", "qwen", "claude-links")
BACKENDS = {n: "links" if n == "claude-links" else "copies" for n in INCLUDED}
DEFERRED = ("pi shared-updater enrollment", "gemma/opencode",
            "command-derived AGY cpp-update invocation")


class BootstrapFailure(AdapterError):
    """Legacy metadata publication was attempted; inspect remaining state."""


class LegacyMigrationRequired(AdapterError):
    """Named unverified legacy output; no ownership or adoption is inferred."""

    def __init__(self, harness, stale, unexpected, built, *, mode_only=(), allow_reinstall_hint=False):
        mode_only_set = set(mode_only) & set(stale)
        flags = " ".join(f"--adopt {harness}:{name}" for name in sorted(stale))
        remedy = "review the named packages; scoped adoption retains recoverable backups"
        if mode_only_set:
            if mode_only_set == set(stale):
                mode_note = "permissions/mode-only difference (file bytes match, file or directory permissions differ)"
            else:
                mode_note = (
                    f"permissions/mode-only difference on {len(mode_only_set)}/{len(stale)} package(s)"
                    " (file bytes match, file or directory permissions differ)"
                )
            remedy = f"{mode_note}; {remedy}"
            if harness == "codex" and allow_reinstall_hint and mode_only_set == set(stale) and not unexpected:
                remedy += (
                    " (or re-run scripts/codex-skill-sync.py --install to normalize permissions,"
                    " then refresh)"
                )
        if flags:
            remedy += "; " + flags
        if unexpected:
            remedy += "; unexpected legacy packages are preserved and require separate review first"
        super().__init__("legacy packages require explicit reviewed migration", exit_code=4, remedy=remedy)
        conflicts = tuple(
            Conflict(
                name,
                "",
                State.UNKNOWN,
                "unverified legacy permissions/modes differ from the current build"
                " (file bytes match); review permissions before adoption"
                if name in mode_only_set
                else "unverified legacy bytes differ from the current build; review before adoption",
            )
            for name in sorted(stale)
        ) + tuple(
            Conflict(
                name,
                "",
                State.UNMANAGED,
                "legacy package is outside the current build or has another owner; preserved for separate review",
            )
            for name in sorted(unexpected)
        )
        self.inspection = Inspection(State.UNKNOWN, len(built.packages),
                                     sum(len(p.members) for p in built.packages), 0, conflicts, str(self))


@dataclass(frozen=True)
class HostReport:
    revision: str
    results: tuple[AdapterResult, ...]
    exit_code: int
    coverage: str = "partial"
    included: tuple[str, ...] = INCLUDED
    unimplemented: tuple[str, ...] = DEFERRED
    backend: str = "mixed"
    schema: int = 2


def document(report: HostReport) -> dict:
    """One production serializer; fixture/Pi AdapterResult stays unchanged."""
    payload = asdict(report)
    payload["results"] = [dict(row, backend=BACKENDS[row["harness"]]) for row in payload["results"]]
    return payload


def _paths_overlap(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def _deferred_matches(item: str, home: Path, targets: tuple[Path, ...]) -> bool:
    """Match a deferred path against targets using BOTH lexical and physical spellings.

    Physical resolution runs directly on the expanded un-normalized string so
    `~/shortcut/../skills` follows `shortcut` before `..` just like the OS.
    """
    if item == "~":
        raw = str(home)
    elif item.startswith("~/"):
        raw = str(home) + item[1:]
    else:
        raw = item
    item_lex = Path(os.path.normpath(os.path.abspath(raw)))
    item_phys = Path(os.path.realpath(raw))
    for loc in targets:
        loc_lex = Path(os.path.normpath(os.path.abspath(str(loc))))
        loc_phys = Path(os.path.realpath(str(loc)))
        if _paths_overlap(item_lex, loc_lex) or _paths_overlap(item_phys, loc_phys):
            return True
    return False


class CopyAdapter:
    """Explicit home-relative root, bounded discovery and legacy migration."""
    harness = ""
    prefix: tuple[str, ...] = ()

    def __init__(self, home: Path, *, selected: bool | None = None, deferred: tuple[str, ...] = ()):
        self.home = absolute(home)
        self.selected = selected
        self.deferred = deferred
        self._build: ExpectedBuild | None = None

    def preflight(self, request: Request) -> Policy:
        root = self.home.joinpath(*self.prefix, "skills")
        if (root.is_relative_to(request.revision.snapshot_root)
                or request.revision.snapshot_root.is_relative_to(root)):
            raise AdapterError("install and canonical source scopes overlap", state=State.UNMANAGED)
        anchor = self.anchor()
        # No .claude/.codex/.gemini contents are listed: only approved prefixes
        # are opened, and every component beneath the home anchor is no-follow.
        for location in (root, root.parent / ".cpp-skill-install.lock"):
            try:
                with anchor.directory(location if location == root else location.parent):
                    pass
            except FileNotFoundError:
                pass
        targets = (root, root.parent / ".cpp-skill-install.lock")
        for item in self.deferred:
            if _deferred_matches(item, self.home, targets):
                raise AdapterError("surface deferred to its declared manager", state=State.UNMANAGED,
                                   remedy="refresh through the declared surface owner")
        return Policy(root, root / ".cpp-managed/ownership.json", root.parent / ".cpp-skill-install.lock",
                      root / ".cpp-managed/work", partial_refresh=True)

    def anchor(self) -> Scope:
        return Scope(Policy(self.home, self.home / ".unused-ledger", self.home / ".unused-lock",
                            self.home / ".unused-work"))

    def legacy_source(self, name: str, content: bytes) -> bool:
        raise NotImplementedError

    def legacy(self, scope: Scope, exclude: set[str] | None = None) -> set[str]:
        try:
            with scope.directory(scope.root) as root_fd:
                names = os.listdir(root_fd)
                result = set()
                for name in names:
                    if name.startswith(".") or name in (exclude or set()):
                        continue
                    try:
                        slug(name)
                    except AdapterError:
                        continue  # foreign names cannot be CPP package identifiers
                    try:
                        entry_info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
                    except OSError as exc:
                        if exc.errno == errno.ENOENT:
                            continue
                        raise AdapterError(f"cannot stat package entry {name!r}: {exc}", exit_code=4) from exc
                    if not stat.S_ISDIR(entry_info.st_mode):
                        # Unrelated foreign symlinks/files are skipped during legacy discovery;
                        # expected or managed package symlinks are still refused by the core.
                        continue
                    try:
                        pkg_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
                    except OSError as exc:
                        if exc.errno in (errno.ELOOP, errno.ENOENT, errno.ENOTDIR):
                            continue
                        raise AdapterError(f"cannot open package directory {name!r}: {exc}", exit_code=4) from exc
                    try:
                        try:
                            skill_info = os.stat("SKILL.md", dir_fd=pkg_fd, follow_symlinks=False)
                        except OSError as exc:
                            if exc.errno in (errno.ENOENT, errno.ENOTDIR):
                                continue
                            raise AdapterError(
                                f"cannot stat SKILL.md in {name!r}: {exc}", exit_code=4
                            ) from exc
                        if not stat.S_ISREG(skill_info.st_mode):
                            continue
                    finally:
                        os.close(pkg_fd)
                    skill = scope.package(name) / "SKILL.md"
                    try:
                        content = scope.read(skill)
                    except OSError as exc:
                        raise AdapterError(f"cannot read SKILL.md in {name!r}: {exc}", exit_code=4) from exc
                    if self.legacy_source(name, content):
                        result.add(name)
                return result
        except FileNotFoundError:
            return set()

    def discover(self, policy: Policy, request: Request) -> Discovery:
        if self.selected is False:
            return Discovery(False, False, ("explicitly excluded",))
        scope = Scope(policy, owner=self.harness)
        records = read_ledger(scope)
        legacy = self.legacy(scope, set(records))
        managed = bool(records or legacy)
        legacy -= set(request.adopt_paths)
        chosen = managed if self.selected is None else self.selected
        return Discovery(chosen, managed, ("explicit selection" if self.selected else
                                          "validated ownership/CPP source marker",),
                         unknown=bool(chosen and legacy),
                         reason=("legacy installation lacks verified prior manifest; "
                                 "refresh exact current bytes or adopt reviewed paths"))

    def build(self, revision: Revision, policy: Policy) -> ExpectedBuild:
        raise NotImplementedError

    def bootstrap(self, request: Request) -> bool:
        """Initialize ONLY exact fresh legacy records, under the existing lock.

        Never write package bytes, invent a prior hash for stale output, or
        replace another ownership namespace. Core re-inspects after release.
        """
        policy = self.preflight(request)
        scope = Scope(policy, owner=self.harness)
        if scope.stat(policy.work_root / "pending.json") is not None:
            raise AdapterError("incomplete transaction retained; inspect recovery work", exit_code=4)
        records = read_ledger(scope)
        names = self.legacy(scope, set(records)) - set(request.adopt_paths)
        if not names:
            return False
        _validate_revision(scope, request.revision)
        built = self.build(request.revision, policy)
        validate_build(scope, built, request)
        expected = {p.name: p for p in built.packages}
        with ExitStack() as stack:
            try:
                stack.enter_context(locked(scope, request, write=True))
            except OSError as error:
                raise AdapterError("legacy write lock unavailable", exit_code=1) from error
            _validate_revision(scope, request.revision)
            if scope.stat(policy.work_root / "pending.json") is not None:
                raise AdapterError("incomplete transaction retained; inspect recovery work", exit_code=4)
            records = read_ledger(scope)
            names = self.legacy(scope, set(records)) - set(request.adopt_paths)
            document = _document(scope)
            additions = {}
            stale, unexpected, mode_only = set(), set(), set()
            for name in sorted(names):
                if name not in expected or any(name in rows for owner, rows in document["adapters"].items()
                                                if owner != self.harness):
                    unexpected.add(name)
                    continue
                package = expected[name]
                actual, directories = scope.inventory(scope.package(name), set(package.members))
                wanted = {p: OwnedMember(m.sha256, m.mode) for p, m in package.members.items()}
                dir_paths = (scope.package(name), *(scope.package(name) / rel for rel in sorted(directories)))
                has_writable_dir = any(
                    (info := scope.stat(d)) is not None and (stat.S_IMODE(info.st_mode) & 0o022) != 0
                    for d in dir_paths
                )
                if actual != wanted or directories != _directories(wanted) or has_writable_dir:
                    stale.add(name)
                    if (
                        directories == _directories(wanted)
                        and actual.keys() == wanted.keys()
                        and all(actual[p].sha256 == wanted[p].sha256 for p in wanted)
                    ):
                        mode_only.add(name)
                    continue
                additions[name] = {"source": package.canonical_source, "revision": built.revision,
                                   "members": {p: {"sha256": m.sha256, "mode": m.mode}
                                               for p, m in package.members.items()}}
            if stale or unexpected:
                try:
                    is_default_home = self.home.resolve() == Path.home().resolve()
                except OSError:
                    is_default_home = False
                raise LegacyMigrationRequired(
                    self.harness,
                    stale,
                    unexpected,
                    built,
                    mode_only=mode_only,
                    allow_reinstall_hint=(is_default_home and not request.adopt_paths and not records),
                )
            own = document["adapters"].setdefault(self.harness, {})
            own.update(additions)
            if additions:
                try:
                    scope.mkdir(policy.ledger_path.parent)
                    scope.write(policy.ledger_path, (json.dumps(document, sort_keys=True, indent=2) + "\n").encode())
                    read_ledger(scope)
                except Exception as error:
                    raise BootstrapFailure("legacy record publication incomplete; inspect installed state",
                                           exit_code=1) from error
            return bool(additions)


def registry(home: Path, selected: tuple[str, ...] = (), deferred: tuple[str, ...] = (),
             *, source: Path | None = None, only_selected: bool = False) -> list[CopyAdapter | ClaudeLinks]:
    from .antigravity import AntigravityAdapter
    from .claude import ClaudeAdapter
    from .codex import CodexAdapter
    from .qwen import QwenAdapter

    unselected = False if only_selected else None
    adapters: list[CopyAdapter | ClaudeLinks] = [
        cls(home, selected=True if cls.harness in selected else unselected, deferred=deferred)
        for cls in (ClaudeAdapter, CodexAdapter, AntigravityAdapter, QwenAdapter)]
    adapters.append(ClaudeLinks(home, source=source,
                                selected=True if "claude-links" in selected else unselected,
                                deferred=deferred))
    return adapters


def _merge_agy_mcp_into_row(
    row: AdapterResult,
    mcp_report: AgyMcpReport,
    *,
    preflight_blocked: bool = False,
) -> AdapterResult:
    """Attach AGY global MCP drift/unknown status to a selected AntigravityAdapter row.

    Leaves skills-only installations untouched when neither `~/.gemini/config/mcp_config.json`
    nor its ownership ledger exists (exit 5 not-applicable). Preserves `HostReport` schema 2
    action/exit-code invariants and honors `--defer-surface`.
    """
    if mcp_report.exit_code in (0, 5):
        return row
    state_map = {
        "unknown": State.UNKNOWN,
        "unmanaged": State.UNMANAGED,
        "hand-edited": State.HAND_EDITED,
        "stale": State.STALE,
        "absent": State.ABSENT,
        "unsupported-transport": State.STALE,
    }
    mcp_state = state_map.get(mcp_report.verdict, State.UNKNOWN)
    mcp_conflicts = tuple(
        Conflict(
            package=f"mcp:{srv.name}",
            relative_path="mcp_config.json",
            state=state_map.get(srv.state, mcp_state),
            reason=srv.reason or f"AGY MCP server {srv.name}: {srv.state}",
        )
        for srv in mcp_report.servers
        if srv.state != "current"
    )
    if not mcp_conflicts:
        mcp_conflicts = (
            Conflict(
                package="mcp_config.json",
                relative_path="mcp_config.json",
                state=mcp_state,
                reason=mcp_report.reason or f"AGY MCP check: {mcp_report.verdict}",
            ),
        )
    detail = f"AGY MCP: {mcp_report.reason or mcp_report.verdict}"
    new_after = replace(
        row.after,
        state=mcp_state if (preflight_blocked or row.exit_code == 0) else row.after.state,
        conflicts=row.after.conflicts + mcp_conflicts,
        reason=f"{row.after.reason}; {detail}" if row.after.reason else detail,
    )
    if preflight_blocked:
        new_action = Action.REFUSED if mcp_report.exit_code == 1 else Action.NOT_ATTEMPTED
        new_exit = mcp_report.exit_code
    elif row.action == Action.REFRESHED:
        # Schema-2 invariant: never pair Action.REFRESHED with exit 4/unknown;
        # if skills mutated before MCP failed, report Action.FAILED + exit 1.
        new_action = Action.FAILED
        new_exit = 1
    elif row.action == Action.UNCHANGED:
        new_action = Action.REFUSED if mcp_report.exit_code == 1 else Action.NOT_ATTEMPTED
        new_exit = mcp_report.exit_code
    else:
        new_action = row.action
        new_exit = (
            1 if 1 in (row.exit_code, mcp_report.exit_code)
            else 4 if 4 in (row.exit_code, mcp_report.exit_code)
            else row.exit_code
        )
    new_reason = f"{row.reason}; {detail}" if row.reason else detail
    new_remedy = row.remedy or "inspect ~/.gemini/config/mcp_config.json with scripts/mcp-drift.py --antigravity"
    return replace(row, action=new_action, after=new_after, exit_code=new_exit, reason=new_reason, remedy=new_remedy)


def _merge_qwen_mcp_into_row(
    row: AdapterResult,
    mcp_report: QwenMcpReport,
    *,
    preflight_blocked: bool = False,
) -> AdapterResult:
    """Attach Qwen global MCP drift/unknown status to a selected QwenAdapter row.

    Leaves skills-only installations untouched when neither `~/.qwen/settings.json`
    nor its ownership ledger exists (exit 5 not-applicable). Preserves `HostReport`
    schema 2 action/exit-code invariants and honors `--defer-surface`.
    """
    if mcp_report.exit_code in (0, 5):
        return row
    state_map = {
        "unknown": State.UNKNOWN,
        "unmanaged": State.UNMANAGED,
        "hand-edited": State.HAND_EDITED,
        "stale": State.STALE,
        "absent": State.ABSENT,
        "unsupported-transport": State.STALE,
    }
    mcp_state = state_map.get(mcp_report.verdict, State.UNKNOWN)
    mcp_conflicts = tuple(
        Conflict(
            package=f"mcp:{srv.name}",
            relative_path="settings.json",
            state=state_map.get(srv.state, mcp_state),
            reason=srv.reason or f"Qwen MCP server {srv.name}: {srv.state}",
        )
        for srv in mcp_report.servers
        if srv.state != "current"
    )
    if not mcp_conflicts:
        mcp_conflicts = (
            Conflict(
                package="settings.json",
                relative_path="settings.json",
                state=mcp_state,
                reason=mcp_report.reason or f"Qwen MCP check: {mcp_report.verdict}",
            ),
        )
    detail = f"Qwen MCP: {mcp_report.reason or mcp_report.verdict}"
    new_after = replace(
        row.after,
        state=mcp_state if (preflight_blocked or row.exit_code == 0) else row.after.state,
        conflicts=row.after.conflicts + mcp_conflicts,
        reason=f"{row.after.reason}; {detail}" if row.after.reason else detail,
    )
    if preflight_blocked:
        new_action = Action.REFUSED if mcp_report.exit_code == 1 else Action.NOT_ATTEMPTED
        new_exit = mcp_report.exit_code
    elif row.action == Action.REFRESHED:
        new_action = Action.FAILED
        new_exit = 1
    elif row.action == Action.UNCHANGED:
        new_action = Action.REFUSED if mcp_report.exit_code == 1 else Action.NOT_ATTEMPTED
        new_exit = mcp_report.exit_code
    else:
        new_action = row.action
        new_exit = (
            1 if 1 in (row.exit_code, mcp_report.exit_code)
            else 4 if 4 in (row.exit_code, mcp_report.exit_code)
            else row.exit_code
        )
    new_reason = f"{row.reason}; {detail}" if row.reason else detail
    new_remedy = row.remedy or "inspect ~/.qwen/settings.json with scripts/qwen-mcp.py --check"
    return replace(row, action=new_action, after=new_after, exit_code=new_exit, reason=new_reason, remedy=new_remedy)


def run_host(adapters: list[CopyAdapter | ClaudeLinks], request: Request, *, verify_only: bool = False) -> HostReport:
    from .antigravity import AntigravityAdapter
    from .qwen import QwenAdapter

    rows = []
    for adapter in adapters:
        if getattr(adapter, "selected", None) is False:
            value = Inspection(State.NOT_APPLICABLE, reason="no managed installation selected")
            rows.append(AdapterResult(adapter.harness, request.revision.commit, False,
                                      ("explicitly excluded",), value, Action.NOT_ATTEMPTED, value, 5, value.reason))
            continue
        if isinstance(adapter, ClaudeLinks):
            rows.append(adapter.operate(request, verify_only=verify_only))
            continue
        raw_adopts = tuple(p.split(":", 1)[1] for p in request.adopt_paths
                           if p.startswith(adapter.harness + ":"))
        adopt_global_rules = (
            (adapter.harness == "antigravity" and "GEMINI.md" in raw_adopts)
            or (adapter.harness == "qwen" and "QWEN.md" in raw_adopts)
        )
        skill_adopts = tuple(
            p for p in raw_adopts
            if not (
                (adapter.harness == "antigravity" and p == "GEMINI.md")
                or (adapter.harness == "qwen" and p == "QWEN.md")
            )
        )
        local = replace(request, adopt_paths=skill_adopts)
        try:
            policy = adapter.preflight(local)
            discovery = adapter.discover(policy, local)
            if isinstance(adapter, AntigravityAdapter) and discovery.selected and not verify_only:
                mcp_pre = adapter.mcp_check(selected=False, lock_timeout=local.lock_timeout_seconds)
                if mcp_pre.exit_code not in (0, 5):
                    row = inspect(adapter, local)
                    rows.append(_merge_agy_mcp_into_row(row, mcp_pre, preflight_blocked=True))
                    continue
            if isinstance(adapter, QwenAdapter) and discovery.selected and not verify_only:
                mcp_pre_q = adapter.mcp_check(selected=False, lock_timeout=local.lock_timeout_seconds)
                if mcp_pre_q.exit_code not in (0, 5):
                    row = inspect(adapter, local)
                    rows.append(_merge_qwen_mcp_into_row(row, mcp_pre_q, preflight_blocked=True))
                    continue
            bootstrapped = False
            if discovery.selected and not verify_only:
                if hasattr(adapter, "preflight_global_rules"):
                    adapter.preflight_global_rules(lock_timeout=local.lock_timeout_seconds)
                try:
                    adapter.anchor().mkdir(policy.install_root.parent)
                except OSError as error:
                    raise AdapterError("selected install parent is unwritable", exit_code=1) from error
                bootstrapped = adapter.bootstrap(local)
            row = (inspect if verify_only else refresh)(adapter, local)
            if bootstrapped:
                row = replace(row, metadata_refreshed=True)
            if bootstrapped and row.exit_code == 0:
                note = ("legacy record initialized after exact fidelity check; package bytes unchanged"
                        if row.action == Action.UNCHANGED else "legacy record initialized before managed refresh")
                row = replace(row, metadata_refreshed=True, action=Action.REFRESHED,
                              before=Inspection(State.UNKNOWN, reason="legacy ownership record was absent"),
                              reason=note)
            if hasattr(adapter, "apply_global_rules"):
                row = adapter.apply_global_rules(
                    row,
                    verify_only=verify_only,
                    adopt=adopt_global_rules,
                    lock_timeout=local.lock_timeout_seconds,
                )
            if isinstance(adapter, AntigravityAdapter) and row.selected:
                mcp_post = adapter.mcp_check(selected=False, lock_timeout=local.lock_timeout_seconds)
                row = _merge_agy_mcp_into_row(row, mcp_post)
            if isinstance(adapter, QwenAdapter) and row.selected:
                mcp_post_q = adapter.mcp_check(selected=False, lock_timeout=local.lock_timeout_seconds)
                row = _merge_qwen_mcp_into_row(row, mcp_post_q)
            rows.append(row)
        except Exception as error:
            failure = error if isinstance(error, AdapterError) else AdapterError(
                f"adapter unavailable ({type(error).__name__})", exit_code=4)
            row = _error_result(adapter.harness, request, failure)
            if isinstance(error, LegacyMigrationRequired):
                row = replace(row, before=error.inspection, after=error.inspection,
                              selected=discovery.selected, selection_evidence=discovery.evidence)
            if isinstance(error, BootstrapFailure):
                observed = inspect(adapter, local)
                row = replace(row, action=Action.FAILED, after=observed.after,
                              selected=observed.selected, selection_evidence=observed.selection_evidence,
                              metadata_refreshed=observed.after.state == State.CURRENT)
            rows.append(row)
    codes = {r.exit_code for r in rows}
    return HostReport(request.revision.commit, tuple(rows),
                      1 if 1 in codes else 4 if 4 in codes else 0 if 0 in codes else 5)


def source_failure(reason: str, adapters: list[CopyAdapter | ClaudeLinks] | None = None,
                   request: Request | None = None, *, attempted: bool = False) -> HostReport:
    request = request or Request(Revision("", Path("/source-unavailable")))
    if adapters is None:
        return HostReport(request.revision.commit,
                          tuple(_error_result(n, request, AdapterError(reason, exit_code=4)) for n in INCLUDED), 4)
    rows = []
    for adapter in adapters:
        if getattr(adapter, "selected", None) is False:
            row = _error_result(adapter.harness, request, AdapterError("no managed installation selected", exit_code=5))
            rows.append(replace(row, selected=False, selection_evidence=("explicitly excluded",)))
            continue
        try:
            discovery = adapter.discover(adapter.preflight(request), request)
            if discovery.selected:
                row = _error_result(adapter.harness, request, AdapterError(reason, exit_code=1 if attempted else 4))
                if attempted:
                    row = replace(row, action=Action.FAILED)
            else:
                row = _error_result(adapter.harness, request, AdapterError("no managed installation selected",
                                                                                        exit_code=5))
            rows.append(replace(row, selected=discovery.selected, selection_evidence=discovery.evidence))
        except Exception as error:
            failure = error if isinstance(error, AdapterError) else AdapterError("discovery unavailable", exit_code=4)
            rows.append(_error_result(adapter.harness, request, failure))
    codes = {r.exit_code for r in rows}
    return HostReport(request.revision.commit, tuple(rows), 1 if 1 in codes else 4 if 4 in codes else 5)


def check_antigravity_mcp(
    adapters: list[CopyAdapter | ClaudeLinks],
    *,
    desired: Mapping[str, Mapping[str, Any]] | None = None,
    selected: bool | None = None,
    lock_timeout: float = 5.0,
) -> AgyMcpReport | None:
    """Run the AGY global MCP read-only check via the registered AntigravityAdapter."""
    from .antigravity import AntigravityAdapter

    for adapter in adapters:
        if isinstance(adapter, AntigravityAdapter):
            return adapter.mcp_check(desired=desired, selected=selected, lock_timeout=lock_timeout)
    return None


def merge_antigravity_mcp(
    adapters: list[CopyAdapter | ClaudeLinks],
    *,
    desired: Mapping[str, Mapping[str, Any]] | None = None,
    adopt: frozenset[str] = frozenset(),
    lock_timeout: float = 5.0,
) -> AgyMcpReport | None:
    """Run the AGY global MCP key-scoped merge via the registered AntigravityAdapter."""
    from .antigravity import AntigravityAdapter

    for adapter in adapters:
        if isinstance(adapter, AntigravityAdapter):
            return adapter.mcp_merge(desired=desired, adopt=adopt, lock_timeout=lock_timeout)
    return None
