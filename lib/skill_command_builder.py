"""Shared harness-neutral command-skill inventory, scanner, and renderer (#2056, #2078).

Every command document under `.claude/commands/<family>/<stem>.md` must have an
explicit disposition for a target harness: PACKAGED or UNAVAILABLE with a
non-empty reason. A command absent from the inventory, or an inventory entry
naming no source file, refuses the build as UNKNOWN (exit 4).

Packaged commands are scanned for the Claude-only construct classes in
CONSTRUCTS. Every hit must either have a measured mapping in the harness
profile or a non-empty per-command acknowledgement; anything else refuses the
build (exit 1). Stale acknowledgements also refuse the build.

Packaged command skills bundle no helpers. Relative links become immutable
revision-pinned upstream URLs, and prose `/family:cmd` references become
`/<family>-<cmd>` when packaged or are marked unavailable on the target harness.
"""
from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import quote, unquote, urlsplit

from lib.host_update.models import AdapterError, ExpectedMember, ExpectedPackage, State

if TYPE_CHECKING:
    from lib.antigravity_skills import Snapshot

COMMANDS_PREFIX = ".claude/commands/"
SOURCE_PREFIX = "claude-power-pack/.claude/commands/"
UPSTREAM = "https://github.com/cooneycw/claude-power-pack"

#: Claude-only construct classes. Each pattern is searched in the whole source
#: text (frontmatter is replaced, so it is excluded), code included: a
#: `run_in_background` inside a fenced block is still an instruction.
CONSTRUCTS: dict[str, re.Pattern[str]] = {
    "ask-user-question": re.compile(r"\bAskUserQuestion\b"),
    "send-message": re.compile(r"\bSendMessage\b"),
    "background-bash": re.compile(r"\brun_in_background\b"),
    "native-worktree": re.compile(r"\b(?:EnterWorktree|ExitWorktree)\b"),
    "monitor-wakeup": re.compile(r"\b(?:Monitor|ScheduleWakeup|TaskStop|CronCreate|CronDelete)\b"),
    "subagent": re.compile(r"\bsubagents?\b"),
    # A Claude tool by name. Distinctive identifiers match alone (`TodoWrite`).
    # Names that are also English words ("Task IDs", "a Glob pattern") match
    # only when named as a tool ("the `Agent` tool") or called (`Agent(`).
    "claude-tool-name": re.compile(
        r"\b(?:TodoWrite|ToolSearch|WebFetch|WebSearch|NotebookEdit|MultiEdit|ExitPlanMode|EnterPlanMode)\b"
        r"|`?\b(?:Agent|Task|Skill|Glob|Grep)\b`?(?:\s+tools?\b|\()"),
    "mcp-tool": re.compile(r"\bmcp__[A-Za-z0-9_-]+"),
    "clear-command": re.compile(r"(?<![\w/.~-])/clear\b"),
    "claude-session-id": re.compile(r"\bCLAUDE_CODE_SESSION_ID\b"),
    "claude-plugin-root": re.compile(r"\bCLAUDE_PLUGIN_ROOT\b"),
    "claude-hook-event": re.compile(r"\b(?:PreToolUse|PostToolUse|PermissionRequest|SessionStart|UserPromptSubmit)\b"),
    "claude-settings": re.compile(r"\.claude/settings(?:\.local)?\.json"),
    "bang-prefix": re.compile(r"`! <command>`|the `!` prefix"),
}

SLASH = re.compile(r"(?<![\w/.~-])/(?P<family>[a-z][a-z0-9-]*):(?P<stem>[a-z][a-z0-9-]*)\b")
DESTINATION = re.compile(r"(?P<start>!?\[[^\]\n]*\]\()(?P<path><[^>\n]+>|[^\s)]+)")
DEFINITION = re.compile(r"(?m)^(?P<start> {0,3}\[[^\]\n]+\]:[ \t]*)(?P<path><[^>\n]+>|[^\s]+)")


@dataclass(frozen=True)
class Packaged:
    """Shipped to the target harness. `acknowledged` maps a detected construct
    class to why its presence does not make the command assume a Claude-only tool."""
    acknowledged: Mapping[str, str] | None = None


@dataclass(frozen=True)
class Unavailable:
    reason: str


@dataclass(frozen=True)
class HarnessProfile:
    """Harness-specific rendering and policy labels for command packaging."""
    harness_id: str
    display_name: str
    short_name: str
    generated_marker: str
    mappings: Mapping[str, str]


def skill_name(key: str) -> str:
    family, stem = key.split("/", 1)
    return f"{family}-{stem}"


def command_keys(files: Mapping[str, object]) -> set[str]:
    """`<family>/<stem>` for every tracked command document."""
    keys = set()
    for path in files:
        if not path.startswith(COMMANDS_PREFIX) or not path.endswith(".md"):
            continue
        parts = PurePosixPath(path.removeprefix(COMMANDS_PREFIX)).parts
        if len(parts) != 2:
            # A loose or nested file is outside every family: refuse rather
            # than leave it unexamined (the #582 rule the Codex mirror keeps).
            raise AdapterError(f"command outside a family: {path}", exit_code=4)
        keys.add(f"{parts[0]}/{parts[1].removesuffix('.md')}")
    return keys


def disposition(key: str, packaged: Mapping[str, Packaged], unavailable: Mapping[str, Unavailable],
                families: Mapping[str, str]) -> Packaged | Unavailable | None:
    if key in packaged:
        return packaged[key]
    if key in unavailable:
        return unavailable[key]
    family = key.split("/", 1)[0]
    if family in families:
        return Unavailable(families[family])
    return None


def inventory_errors(keys: set[str], packaged: Mapping[str, Packaged],
                     unavailable: Mapping[str, Unavailable], families: Mapping[str, str],
                     *, short_name: str) -> list[str]:
    errors = []
    for key in sorted(set(packaged) & set(unavailable)):
        errors.append(f"{key}: both packaged and unavailable")
    for key in sorted(set(packaged) | set(unavailable)):
        if key not in keys:
            errors.append(f"{key}: inventory names a command with no source")
    for key in sorted(keys):
        result = disposition(key, packaged, unavailable, families)
        if result is None:
            errors.append(f"{key}: no {short_name} disposition (package it or declare it unavailable)")
        elif isinstance(result, Unavailable) and not result.reason.strip():
            errors.append(f"{key}: unavailable without a reason")
    return errors


def split_frontmatter(text: str) -> tuple[dict, str]:
    import yaml

    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end < 0:
        raise AdapterError("unterminated command frontmatter", exit_code=4)
    try:
        data = yaml.safe_load(text[4:end]) or {}
    except yaml.YAMLError as exc:
        raise AdapterError(f"invalid command frontmatter: {exc}", exit_code=4) from exc
    if not isinstance(data, dict):
        raise AdapterError("command frontmatter is not a mapping", exit_code=4)
    return data, text[end + 5:]


def detect(body: str) -> dict[str, int]:
    """Construct class -> line number of its first occurrence."""
    found = {}
    for name, pattern in CONSTRUCTS.items():
        match = pattern.search(body)
        if match:
            found[name] = body.count("\n", 0, match.start()) + 1
    return found


def construct_errors(key: str, body: str, entry: Packaged, description: str = "",
                     *, mappings: Mapping[str, str], short_name: str) -> list[str]:
    """Scan everything the skill RETAINS: the body and the copied description.
    Discarded frontmatter fields (allowed-tools) are not shipped, so not scanned."""
    acknowledged = dict(entry.acknowledged or {})
    errors = []
    found = {name: f"body line {line}" for name, line in detect(body).items()}
    for name in detect(description):
        found.setdefault(name, "description")
    for name, where in sorted(found.items()):
        if name in mappings:
            continue
        reason = acknowledged.get(name, "")
        if not reason.strip():
            errors.append(f"{key}: Claude-only construct '{name}' ({where}) is neither a measured "
                          f"{short_name} mapping nor acknowledged; declare the command unavailable or acknowledge it")
    for name in sorted(set(acknowledged) - set(found)):
        errors.append(f"{key}: stale acknowledgement '{name}' - the construct no longer appears")
    return errors


def description_of(meta: dict, body: str) -> str:
    value = meta.get("description")
    if isinstance(value, str) and value.strip():
        return " ".join(value.split())
    # Whole comments first: a multi-line comment's inner lines are not prose.
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    paragraph: list[str] = []
    fence = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence or stripped.startswith("#"):
            if paragraph:
                break
            continue
        if not stripped:
            if paragraph:
                break
            continue
        paragraph.append(stripped)
    text = " ".join(paragraph)
    if not text:
        raise AdapterError("command has no description", exit_code=4)
    return text if len(text) <= 300 else text[:297].rstrip() + "..."


def rewrite_links(body: str, source: str, files: Mapping[str, object], revision: str, parser) -> str:
    from lib.antigravity_skills import visible_markdown

    def upstream(raw: str) -> str:
        value = unquote(raw.strip("<>"))
        url = urlsplit(value)
        if url.scheme or url.netloc or not url.path:
            return raw
        if url.path.startswith(("/", "~")) or "\\" in url.path or "\0" in url.path:
            raise AdapterError(f"absolute or unsafe link in {source}: {url.path}", state=State.UNMANAGED)
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), url.path))
        if target.startswith("../") or target == "..":
            raise AdapterError(f"link escapes the source snapshot in {source}", state=State.UNMANAGED)
        if target in files:
            kind = "blob"
        elif any(path.startswith(target.rstrip("/") + "/") for path in files):
            kind = "tree"
        else:
            raise AdapterError(f"unresolved local link in {source}: {url.path}", exit_code=4)
        result = f"{UPSTREAM}/{kind}/{revision}/{quote(target, safe='/')}"
        if url.fragment:
            result += "#" + url.fragment
        return f"<{result}>" if raw.startswith("<") else result

    for pattern in (DESTINATION, DEFINITION):
        visible = visible_markdown(body, parser)

        def one(match: re.Match[str]) -> str:
            # A link-shaped string inside code is an example, not a link.
            if visible[match.start("path"):match.end("path")] != match.group("path"):
                return match.group()
            return match.group("start") + upstream(match.group("path"))

        body = pattern.sub(one, body)
    return body


_MULTILINE_DEFINITION = re.compile(
    r"(?m)^ {0,3}\[[^\]\n]+\]:[ \t]*(?:\n[ \t]*)?(?P<path><[^>\n]+>|[^\s]+)"
)


def _mask_link_destinations(visible: str) -> str:
    """Replace inline link destinations (balanced parens or angle-bracketed) and
    single/multi-line reference link definitions with spaces, preserving offsets."""
    chars = list(visible)
    length = len(visible)
    # 1. Reference link definitions (including next-line URLs and <spaced URLs>)
    for ref_match in _MULTILINE_DEFINITION.finditer(visible):
        start, end = ref_match.span("path")
        for idx in range(start, end):
            if chars[idx] != "\n":
                chars[idx] = " "
    # 2. Inline link destinations `](...)` with balanced parentheses or `<...>`
    pos = 0
    while True:
        marker = visible.find("](", pos)
        if marker < 0:
            break
        cursor = marker + 2
        while cursor < length and visible[cursor] in (" ", "\t"):
            cursor += 1
        if cursor < length and visible[cursor] == "\n":
            cursor += 1
            while cursor < length and visible[cursor] in (" ", "\t"):
                cursor += 1
        dest_start = cursor
        if cursor < length and visible[cursor] == "<":
            cursor += 1
            while cursor < length and visible[cursor] not in (">", "\n"):
                if visible[cursor] == "\\" and cursor + 1 < length:
                    cursor += 2
                else:
                    cursor += 1
            if cursor < length and visible[cursor] == ">":
                cursor += 1
            dest_end = cursor
        else:
            depth = 0
            while cursor < length and visible[cursor] not in (" ", "\t", "\n", "\r"):
                ch = visible[cursor]
                if ch == "\\" and cursor + 1 < length:
                    cursor += 2
                    continue
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    if depth == 0:
                        break
                    depth -= 1
                cursor += 1
            dest_end = cursor
        for idx in range(dest_start, dest_end):
            if chars[idx] != "\n":
                chars[idx] = " "
        pos = max(dest_end, marker + 2)
    return "".join(chars)


def rewrite_slash(body: str, packaged_keys: set[str], all_keys: set[str], parser,
                  *, short_name: str) -> str:
    """In visible prose only: `/family:cmd` -> `/family-cmd` when packaged,
    or marked not available on the target harness. Code spans, code blocks,
    and Markdown link destinations keep their original spelling."""
    from lib.antigravity_skills import visible_markdown

    visible = _mask_link_destinations(visible_markdown(body, parser))
    out = []
    last = 0
    for match in SLASH.finditer(body):
        if visible[match.start():match.end()] != match.group():
            continue
        key = f"{match.group('family')}/{match.group('stem')}"
        if key in packaged_keys:
            replacement = "/" + skill_name(key)
        elif key in all_keys:
            replacement = match.group() + f" (not available on {short_name})"
        else:
            continue
        out.append(body[last:match.start()])
        out.append(replacement)
        last = match.end()
    out.append(body[last:])
    return "".join(out)


def render_preamble(key: str, packaged_keys: set[str], profile: HarnessProfile) -> str:
    listed = ", ".join("`" + skill_name(k) + "`" for k in sorted(packaged_keys))
    return (
        f"{profile.generated_marker} edit {COMMANDS_PREFIX}{key}.md, never this copy -->\n\n"
        f"This is CPP's `/{key.replace('/', ':')}` command, packaged for {profile.display_name}.\n\n"
        "- It needs a CPP host install: helpers run from `~/.claude/scripts/` (populated by "
        "`/flow:repair`) and the CPP checkout. This skill bundles no helpers. When a helper is "
        "missing, follow the command's own fallback chain, then report it; never improvise one.\n"
        f"- Where the text says `/<family>:<command>`, the {profile.short_name} skill is `<family>-<command>`. "
        f"CPP commands packaged for {profile.short_name}: {listed}. Every other CPP command is not available in "
        f"{profile.short_name}; say so rather than imitating it.\n"
        "- Ask the user directly in the conversation wherever the text asks for a decision.\n\n"
    )


def build_commands(snapshot: Snapshot, revision: str, parser, profile: HarnessProfile, *,
                   packaged: Mapping[str, Packaged],
                   unavailable: Mapping[str, Unavailable],
                   families: Mapping[str, str]) -> list[ExpectedPackage]:
    import yaml

    keys = command_keys(snapshot.files)
    if not keys:
        return []  # a topic-only source snapshot; the caller reports its coverage
    errors = inventory_errors(keys, packaged, unavailable, families, short_name=profile.short_name)
    if errors:
        raise AdapterError(f"{profile.short_name} command inventory: " + "; ".join(errors), exit_code=4)
    if not packaged:
        raise AdapterError(f"{profile.short_name} command inventory packages nothing", exit_code=4)
    packaged_keys = set(packaged)
    violations = []
    packages = []
    for key in sorted(packaged_keys):
        source = f"{COMMANDS_PREFIX}{key}.md"
        try:
            text = snapshot.read(source).content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AdapterError(f"command source is not valid UTF-8: {source}", exit_code=4) from exc
        meta, body = split_frontmatter(text)
        description = description_of(meta, body)
        violations.extend(construct_errors(key, body, packaged[key], description,
                                           mappings=profile.mappings, short_name=profile.short_name))
        body = rewrite_links(body, source, snapshot.files, revision, parser)
        body = rewrite_slash(body, packaged_keys, keys, parser, short_name=profile.short_name)
        name = skill_name(key)
        metadata = {"name": name, "description": description, "metadata": {
            "source": SOURCE_PREFIX + key + ".md",
            "cpp": {"schema": 1, "revision": revision, "harness": profile.harness_id, "kind": "command"}}}
        content = ("---\n" + yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True, width=10_000)
                   + "---\n" + render_preamble(key, packaged_keys, profile) + body)
        packages.append(ExpectedPackage(name, SOURCE_PREFIX + key + ".md",
                                        {"SKILL.md": ExpectedMember(content.encode(), 0o644)}))
    if violations:
        # A known policy refusal (exit 1), not an unknown: the source was read.
        raise AdapterError(f"{profile.short_name} command packaging refused: " + "; ".join(violations), exit_code=1,
                           state=State.UNMANAGED,
                           remedy=f"declare the command unavailable on {profile.short_name}, acknowledge the construct "
                                  "with a reason, or record a measured mapping")
    return packages


def unavailable_table(keys: set[str], *, packaged: Mapping[str, Packaged],
                      unavailable: Mapping[str, Unavailable], families: Mapping[str, str]) -> list[tuple[str, str]]:
    """(command, reason) for every command declared unavailable, sorted."""
    rows = []
    for key in sorted(keys):
        result = disposition(key, packaged, unavailable, families)
        if isinstance(result, Unavailable):
            rows.append((key, result.reason))
    return rows
