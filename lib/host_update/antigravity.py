"""AGY topic copies, with no native CLI or credential-store access."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from lib.antigravity_skills import build

from .host import CopyAdapter
from .models import AdapterError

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
            self._build = build(revision)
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
