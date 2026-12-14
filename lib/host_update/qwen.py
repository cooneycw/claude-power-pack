"""Qwen Code (~/.qwen/skills/) managed topic and command copies (#2078).

Option B managed copies with no symlinks, no native CLI or credential-store
access, O_NOFOLLOW prefix confinement, and foreign sibling preservation.
"""
from __future__ import annotations

import re

from .antigravity import yaml_module
from .host import CopyAdapter
from .models import AdapterError, State
from .source import home_protected_roots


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
