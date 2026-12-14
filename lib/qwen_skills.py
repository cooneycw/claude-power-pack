"""Self-contained Qwen Code topic and command packages over the neutral managed-copy core (#2078).

Only tracked blobs at one commit are source inputs. Reuses Snapshot, TOPICS,
portable reference bundling, and markdown visibility helpers with
`metadata.cpp.harness: qwen`.
"""
from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

from lib.antigravity_skills import (
    BARE,
    BUNDLED_SCRIPTS,
    DEFINITION,
    DESTINATION,
    HTML,
    TOPICS,
    Snapshot,
    _resolve,
    link_parser,
    unknown,
    visible_markdown,
)
from lib.host_update.models import (
    AdapterError,
    Discovery,
    ExpectedBuild,
    ExpectedMember,
    ExpectedPackage,
    Policy,
    Request,
    Revision,
    State,
    build_manifest_sha256,
)
from lib.host_update.scope import Scope, absolute


def build(revision: Revision, *, expected_topics: frozenset[str] = TOPICS,
          commands: dict | None = None, protected: Iterable[Path] = ()) -> ExpectedBuild:
    """Build Qwen Code topic packages, then command-derived packages (#2078).

    `commands` overrides the declared command inventory (tests and controls);
    a snapshot with no `.claude/commands/` builds topics only.
    """
    import yaml

    snapshot = Snapshot(revision)
    actual = {PurePosixPath(p).parts[2] for p in snapshot.files
              if p.startswith(".claude/skills/") and len(PurePosixPath(p).parts) == 4
              and p.endswith("/SKILL.md")}
    if not expected_topics or actual != expected_topics:
        raise unknown("canonical topic population differs from the explicit nonzero inventory")
    parser = link_parser(snapshot, protected=protected)
    packages: list[ExpectedPackage] = []
    for topic in sorted(expected_topics):
        prefix = f".claude/skills/{topic}/"
        destinations = {p: p.removeprefix(prefix) for p in snapshot.files if p.startswith(prefix)}
        pending = list(destinations)
        members: dict[str, ExpectedMember] = {}

        def include(path: str) -> str:
            if path.endswith("/"):
                raise AdapterError("directory bundling is outside topic scope", state=State.UNMANAGED)
            if path not in destinations:
                destinations[path] = f"references/{path}"
                pending.append(path)
            return destinations[path]

        while pending:
            source = pending.pop()
            output = destinations[source]
            member = snapshot.read(source)
            if source.endswith(".md"):
                try:
                    text = member.content.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise unknown(f"topic markdown is not valid UTF-8: {source}") from exc

                def rewrite(raw: str) -> str:
                    path = _resolve(raw, source, snapshot.files)
                    if path is None:
                        return raw
                    fragment = urlsplit(raw.strip("<>")).fragment
                    allowed = not path.endswith("/") and (
                        path.startswith(prefix) or path.startswith("docs/skills/") or path in BUNDLED_SCRIPTS)
                    if not allowed:
                        kind = "tree" if path.endswith("/") else "blob"
                        result = (f"https://github.com/cooneycw/claude-power-pack/{kind}/"
                                  f"{revision.commit}/{quote(path, safe='/')}")
                        if fragment:
                            result += "#" + fragment
                        return f"<{result}>" if raw.startswith("<") else result
                    destination = include(path)
                    relative = posixpath.relpath(destination, posixpath.dirname(output) or ".")
                    result = "./" + relative if not relative.startswith(".") else relative
                    if fragment:
                        result += "#" + fragment
                    return f"<{result}>" if raw.startswith("<") else result

                def bare(match: re.Match[str]) -> str:
                    value = match.group()
                    if value not in snapshot.files:
                        if value.startswith("docs/"):
                            raise unknown(f"required guide missing: {value}")
                        return value  # a project example, not a CPP source file
                    return rewrite(value)

                links: list[str] = []
                visible = visible_markdown(text, parser)

                def stash(match: re.Match[str]) -> str:
                    if visible[match.start("path"):match.end("path")] != match.group("path"):
                        return match.group()
                    links.append(match.group("start") + rewrite(match.group("path")))
                    return f"\x00QWENLINK{len(links) - 1}\x00"

                for pattern in (DESTINATION, DEFINITION, HTML):
                    visible = visible_markdown(text, parser)
                    text = pattern.sub(stash, text)
                text = BARE.sub(bare, text)
                for index, link in enumerate(links):
                    text = text.replace(f"\x00QWENLINK{index}\x00", link)
                if output == "SKILL.md":
                    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
                        raise unknown(f"missing topic frontmatter: {topic}")
                    front, body = text[4:].split("\n---\n", 1)
                    try:
                        metadata = yaml.safe_load(front)
                    except yaml.YAMLError as exc:
                        raise unknown(f"invalid topic frontmatter YAML: {topic}") from exc
                    if (not isinstance(metadata, dict) or metadata.get("name") != topic
                            or not isinstance(metadata.get("description"), str)
                            or not metadata["description"].strip()):
                        raise unknown(f"invalid topic frontmatter: {topic}")
                    extra = metadata.setdefault("metadata", {})
                    if not isinstance(extra, dict):
                        raise unknown(f"invalid topic metadata: {topic}")
                    extra["source"] = f"claude-power-pack/.claude/skills/{topic}"
                    extra["cpp"] = {"schema": 1, "revision": revision.commit, "harness": "qwen"}
                    text = ("---\n" + yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True) + "---\n"
                            "\nResolve package-relative guide and script paths from the directory containing this "
                            "SKILL.md, including when the current project is elsewhere.\n\n" + body)
                member = ExpectedMember(text.encode(), member.mode)
            if output in members:
                raise AdapterError("bundled destination collision", state=State.UNMANAGED)
            members[output] = member
            if len(members) > 3000:
                raise unknown("reference closure exceeds bounded package population")
        packages.append(ExpectedPackage(topic, f"claude-power-pack/.claude/skills/{topic}", members))

    from lib.qwen_commands import build_commands

    for package in build_commands(snapshot, revision.commit, parser, **(commands or {})):
        if package.name in expected_topics:
            raise AdapterError(f"command skill name collides with a topic: {package.name}",
                               state=State.UNMANAGED)
        packages.append(package)
    result = tuple(packages)
    return ExpectedBuild(revision.commit, result, build_manifest_sha256(revision.commit, result))


def coverage(expected: ExpectedBuild) -> str:
    """What a build examined, never more: topic-only when no command was built."""
    kinds = {"command" if p.canonical_source.startswith("claude-power-pack/.claude/commands/") else "topic"
             for p in expected.packages}
    return "qwen-topic-and-command-build" if "command" in kinds else "qwen-topic-build-only"


class BuildAdapter:
    harness = "qwen-build"

    def __init__(self, output: Path, *, expected_topics: frozenset[str] = TOPICS, commands: dict | None = None):
        self.output = absolute(output)
        self.expected_topics = expected_topics
        self.commands = commands
        self.built: ExpectedBuild | None = None

    def preflight(self, request: Request) -> Policy:
        root = self.output
        source = request.revision.snapshot_root
        default_parent = source / "qwen"
        default_output = default_parent / "skills"
        source_phys = source.resolve()
        root_phys = root.resolve()
        expected_default_phys = source_phys / "qwen" / "skills"
        # Only exempt the exact, non-symlinked default `qwen/skills` inside the
        # source root. Never let a symlinked `qwen/` or `qwen/skills/` authorize
        # canonical source files (e.g. `docs/skills`) via an explicit alias.
        if root == default_output and (default_parent.is_symlink() or default_output.is_symlink()):
            if root_phys.is_relative_to(source_phys) or source_phys.is_relative_to(root_phys):
                raise AdapterError("output overlaps canonical source", state=State.UNMANAGED)
            raise AdapterError("build-output alias refused", state=State.UNMANAGED)
        default_is_unaliased = (
            root == default_output
            and not default_parent.is_symlink()
            and not default_output.is_symlink()
            and root_phys == expected_default_phys
        )
        lexical_overlap = (
            (root.is_relative_to(source) and not default_is_unaliased)
            or source.is_relative_to(root)
        )
        physical_overlap = (
            (root_phys.is_relative_to(source_phys) and not default_is_unaliased)
            or source_phys.is_relative_to(root_phys)
        )
        if lexical_overlap or physical_overlap:
            raise AdapterError("output overlaps canonical source", state=State.UNMANAGED)
        policy = Policy(root, root / ".cpp-managed/ownership.json", root / ".cpp-install.lock",
                        root / ".cpp-managed/work")
        scope = Scope(policy)
        # Default output descends no-follow from the source anchor. An explicit
        # destination approves its existing parent (including system aliases),
        # then the core opens the output root and descendants no-follow.
        try:
            if root.is_relative_to(source):
                anchor = Scope(Policy(source, source / ".unused-ledger", source / ".unused-lock",
                                      source / ".unused-work"))
                with anchor.directory(root.parent):
                    pass
            try:
                with scope.directory(root):
                    pass
            except FileNotFoundError:
                pass
        except AdapterError as exc:
            raise AdapterError("build-output alias refused", state=State.UNMANAGED) from exc
        return policy

    def discover(self, policy: Policy, request: Request) -> Discovery:
        return Discovery(True, False, ("explicit generated-output scope",))

    def build(self, revision: Revision, policy: Policy) -> ExpectedBuild:
        self.built = build(
            revision,
            expected_topics=self.expected_topics,
            commands=self.commands,
            protected=(revision.snapshot_root, policy.install_root),
        )
        return self.built


def manifest(expected: ExpectedBuild) -> str:
    """Portable measurement payload, separate from filesystem ownership."""
    return json.dumps({"schema": 1, "revision": expected.revision, "manifest_sha256": expected.manifest_sha256,
                       "packages": {p.name: {n: {"sha256": m.sha256, "mode": m.mode}
                                              for n, m in sorted(p.members.items())}
                                    for p in expected.packages}}, sort_keys=True, indent=2) + "\n"
