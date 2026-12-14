"""AGY topic copies, with no native CLI or credential-store access."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from lib.antigravity_skills import build

from .host import CopyAdapter
from .models import AdapterError

if TYPE_CHECKING:
    from lib.antigravity_global_rules import GlobalRulesOutcome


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

    def global_rules_check(self, *, selected: str | None = None) -> GlobalRulesOutcome:
        """Inspect ~/.gemini/config/GEMINI.md via the Option B global-rules helper (#1890)."""
        from lib.antigravity_global_rules import check as check_global_rules

        mode = selected if selected is not None else (
            "auto" if self.selected is None else ("yes" if self.selected else "no")
        )
        return check_global_rules(self.home, selected=mode)

    def global_rules_sync(self, *, adopt: bool = False, selected: str | None = None) -> GlobalRulesOutcome:
        """Synchronize ~/.gemini/config/GEMINI.md under CPP's advisory lock (#1890)."""
        from lib.antigravity_global_rules import write as write_global_rules

        mode = selected if selected is not None else (
            "auto" if self.selected is None else ("yes" if self.selected else "no")
        )
        return write_global_rules(self.home, adopt=adopt, selected=mode)
