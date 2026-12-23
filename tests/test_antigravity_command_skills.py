"""Command-derived AGY skills (#2056): inventory, construct policy, rewrites, install."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from lib import antigravity_commands as commands
from lib.antigravity_commands import Packaged, Unavailable
from lib.antigravity_skills import Snapshot, build, coverage, link_parser
from lib.disposable_git import init_disposable_repository, isolated_git_environment
from lib.host_update.driver import inspect, refresh
from lib.host_update.models import AdapterError, Request, Revision

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (shutil.which("git") and shutil.which("tar")),
                                reason="git and tar required for pinned source")

#: Packaged AGY command skills (#2056 staged + #2061 claude/* + #2078 cpp/* + #2109 codex/* & flow lifecycle).
RULED = {
    "claude/ask", "claude/code_review",
    "codex/ask", "codex/code_review",
    "cpp/init", "cpp/update",
    "flow/auto", "flow/check", "flow/cleanup", "flow/eli5", "flow/finish", "flow/help",
    "flow/merge", "flow/register", "flow/start", "flow/status", "flow/sync", "flow/wave",
    "github/issue-close", "github/issue-create", "github/issue-list", "github/issue-update",
    "github/issue-view", "project/next", "security/quick",
}


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(root), *args],
        env=isolated_git_environment(),
    )


def head():
    return Revision(git(ROOT, "rev-parse", "HEAD").decode().strip(), ROOT)


def init_and_commit(root: Path, message: str = "source") -> None:
    init_disposable_repository(root)
    git(root, "add", ".")
    git(root, "commit", "-qm", message)


def source(tmp_path, files):
    root = tmp_path / "source"
    base = {
        ".claude/skills/topic/SKILL.md": b"---\nname: topic\ndescription: Fixture topic\n---\nTopic body.\n",
        "scripts/check-md-relative-links.py": (ROOT / "scripts/check-md-relative-links.py").read_bytes(),
        "docs/guide.md": b"# Guide\n",
    }
    base.update(files)
    for name, content in base.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    init_and_commit(root, "source")
    return Revision(git(root, "rev-parse", "HEAD").decode().strip(), root)


def fixture_build(revision, packaged, unavailable=None, families=None):
    return build(revision, expected_topics=frozenset({"topic"}), commands={
        "packaged": packaged, "unavailable": unavailable or {}, "families": families or {}})


# --- the real inventory -----------------------------------------------------

def test_real_inventory_packages_exactly_the_ruled_set_and_declares_every_other_command():
    keys = commands.command_keys(Snapshot(head()).files)
    assert len(keys) > len(RULED)  # nonzero population on both sides
    assert set(commands.PACKAGED) == RULED
    assert commands.inventory_errors(keys, commands.PACKAGED, commands.UNAVAILABLE,
                                     commands.FAMILY_UNAVAILABLE) == []
    unavailable = dict(commands.unavailable_table(keys))
    assert set(unavailable) == keys - RULED
    assert all(reason.strip() for reason in unavailable.values())
    # The commands that remain unavailable are each answered, not silently absent.
    for key in ("flow/deploy", "flow/doctor", "flow/repair",
                "cpp/status", "codex/exec", "codex/auto", "codex/status", "codex/help"):
        assert key in unavailable, key
    for key in ("codex/exec", "codex/auto", "codex/status", "codex/help"):
        assert "codex/ask and codex/code_review" in unavailable[key], key
    assert commands.MAPPINGS == {}  # nothing has been measured yet


def test_real_build_is_deterministic_and_marks_provenance():
    revision = head()
    first = build(revision)
    assert first == build(revision)
    assert coverage(first) == "antigravity-topic-and-command-build"
    by_source = {p.name: p for p in first.packages if p.canonical_source.startswith(commands.SOURCE_PREFIX)}
    assert set(by_source) == {commands.skill_name(k) for k in RULED}
    parser = link_parser()
    for name, package in by_source.items():
        assert set(package.members) == {"SKILL.md"}
        text = package.members["SKILL.md"].content.decode()
        front, body = text[4:].split("\n---\n", 1)
        meta = yaml.safe_load(front)
        assert meta["name"] == name and meta["description"].strip()
        assert meta["metadata"]["source"] == package.canonical_source
        assert meta["metadata"]["cpp"] == {"schema": 1, "revision": revision.commit,
                                           "harness": "antigravity", "kind": "command"}
        assert body.startswith(commands.GENERATED_MARKER)
        # No relative link survives: the installed copy has no checkout beside it.
        for _line, target in parser.links_in(text):
            assert target.startswith(("https://", "#")), (name, target)


_PACKAGED_LIST_RE = re.compile(r"CPP commands packaged for AGY: (.+?)\. Every other CPP command")


_PREAMBLE_LAST_LINE = "- Ask the user directly in the conversation wherever the text asks for a decision.\n"


def _preamble(text: str) -> str:
    """The generated preamble only: from the generated marker through render_preamble's fixed last
    bullet. A command body that quotes the availability sentence is not the preamble (#2109)."""
    start = text.index(commands.GENERATED_MARKER)
    return text[start:text.index(_PREAMBLE_LAST_LINE, start) + len(_PREAMBLE_LAST_LINE)]


def assert_preamble_lists_exactly(text: str, expected: set[str]) -> None:
    """Every generated preamble names the packaged skills an AGY session may route to."""
    found = _PACKAGED_LIST_RE.findall(_preamble(text))
    assert len(found) == 1, "one packaged-command list per preamble"
    # The whole captured list, not its backticked members: an unquoted extra or a duplicate fails.
    assert found[0] == ", ".join(f"`{name}`" for name in sorted(expected)), found[0]


def test_every_generated_preamble_lists_exactly_the_ruled_skills():
    """#2109: the availability list each AGY skill shows is the exact packaged set, including
    codex-ask and flow-{auto,start,finish,merge}, while still refusing excluded skills such as codex-exec."""
    expected = {commands.skill_name(k) for k in RULED}
    assert {"codex-ask", "flow-auto", "flow-start", "flow-finish", "flow-merge"} <= expected
    assert "codex-exec" not in expected and {"flow-register", "flow-wave"} <= expected
    packages = [p for p in build(head()).packages if p.canonical_source.startswith(commands.SOURCE_PREFIX)]
    assert packages
    for package in packages:
        assert_preamble_lists_exactly(package.members["SKILL.md"].content.decode(), expected)
    # Known-bad: the same real preamble with excluded codex-exec substituted must be refused.
    text = packages[0].members["SKILL.md"].content.decode()
    assert "`codex-code_review`" in text, "precondition: the real list carries codex-code_review"
    for bad in (text.replace("`codex-code_review`", "`codex-exec`"),
                text.replace("`codex-code_review`", "`codex-code_review`, codex-exec"),
                text.replace("`codex-code_review`", "`codex-code_review`, `codex-code_review`")):
        with pytest.raises(AssertionError):
            assert_preamble_lists_exactly(bad, expected)
    # A body example quoting the sentence is ignored either way: it neither breaks an intact
    # preamble nor stands in for a preamble whose own sentence was removed.
    example = ("\n```\nCPP commands packaged for AGY: `codex-exec`. Every other CPP command is not available.\n"
               "```\n")
    assert_preamble_lists_exactly(text + example, expected)
    sentence = _PACKAGED_LIST_RE.search(_preamble(text)).group(0)
    with pytest.raises(AssertionError):
        assert_preamble_lists_exactly(text.replace(sentence, "", 1) + example, expected)


# --- construct policy (the issue's negative control, at unit level) ----------

def test_unmapped_claude_construct_refuses_the_build(tmp_path):
    revision = source(tmp_path, {".claude/commands/fam/bad.md":
                                 b"# Bad\n\nRun it with `run_in_background: true`.\n"})
    with pytest.raises(AdapterError) as error:
        fixture_build(revision, {"fam/bad": Packaged()})
    assert error.value.exit_code == 1 and "background-bash" in str(error.value)


def test_acknowledged_construct_builds_and_a_stale_acknowledgement_refuses(tmp_path):
    body = b"# Ok\n\nFallback: `${CLAUDE_PLUGIN_ROOT}/scripts/x.sh`.\n"
    revision = source(tmp_path, {".claude/commands/fam/ok.md": body})
    built = fixture_build(revision, {"fam/ok": Packaged({"claude-plugin-root": "fallback link only"})})
    assert [p.name for p in built.packages] == ["topic", "fam-ok"]
    with pytest.raises(AdapterError, match="stale acknowledgement 'send-message'"):
        fixture_build(revision, {"fam/ok": Packaged({"claude-plugin-root": "fallback link only",
                                                     "send-message": "not present"})})
    with pytest.raises(AdapterError, match="claude-plugin-root"):
        fixture_build(revision, {"fam/ok": Packaged({"claude-plugin-root": "  "})})


@pytest.mark.parametrize("snippet,construct", [
    ("Use AskUserQuestion here.", "ask-user-question"),
    ("SendMessage({to: 'x'})", "send-message"),
    ("call EnterWorktree", "native-worktree"),
    ("arm a Monitor", "monitor-wakeup"),
    ("spawn a subagent", "subagent"),
    ("Use the `Agent` tool to collect status.", "claude-tool-name"),
    ("Use the Task tool to collect status.", "claude-tool-name"),
    ("call the Skill tool", "claude-tool-name"),
    ("Use TodoWrite to track the scan.", "claude-tool-name"),
    ('Call Agent(prompt="collect worktree status").', "claude-tool-name"),
    ("Task(description='x')", "claude-tool-name"),
    ("fetch it with WebFetch", "claude-tool-name"),
    ("mcp__playwright__browser_click", "mcp-tool"),
    ("then type /clear", "clear-command"),
    ("$CLAUDE_CODE_SESSION_ID", "claude-session-id"),
    ("a PreToolUse hook", "claude-hook-event"),
    ("edit ~/.claude/settings.json", "claude-settings"),
])
def test_each_construct_class_is_detectable(snippet, construct):
    assert construct in commands.detect("# T\n\n" + snippet + "\n")


def test_detector_does_not_fire_on_lookalikes():
    clean = ("# T\n\nsee docs/clear-notes.md, /tmp/clear, monitoring dashboards, an agent-neutral flow,\n"
             "Task IDs, a Glob pattern, the Agent Client Protocol, an Agent (the session) and Task (5)\n")
    assert commands.detect(clean) == {}


# --- inventory completeness ----------------------------------------------------

def test_command_without_disposition_is_unknown_and_stale_entry_is_named(tmp_path):
    revision = source(tmp_path, {".claude/commands/fam/a.md": b"# A\n\nAlpha.\n",
                                 ".claude/commands/fam/b.md": b"# B\n\nBeta.\n"})
    with pytest.raises(AdapterError) as error:
        fixture_build(revision, {"fam/a": Packaged()})
    assert error.value.exit_code == 4 and "fam/b: no AGY disposition" in str(error.value)
    with pytest.raises(AdapterError, match="fam/gone: inventory names a command with no source"):
        fixture_build(revision, {"fam/a": Packaged()}, {"fam/b": Unavailable("r"), "fam/gone": Unavailable("r")})
    with pytest.raises(AdapterError, match="unavailable without a reason"):
        fixture_build(revision, {"fam/a": Packaged()}, {"fam/b": Unavailable(" ")})
    built = fixture_build(revision, {"fam/a": Packaged()}, families={"fam": "later stage"})
    assert [p.name for p in built.packages] == ["topic", "fam-a"]


def test_topic_only_snapshot_reports_topic_only_coverage(tmp_path):
    revision = source(tmp_path, {})
    built = build(revision, expected_topics=frozenset({"topic"}))
    assert [p.name for p in built.packages] == ["topic"]
    assert coverage(built) == "antigravity-topic-build-only"


def test_command_name_colliding_with_topic_is_refused(tmp_path):
    revision = source(tmp_path, {".claude/skills/fam-a/SKILL.md": b"---\nname: fam-a\ndescription: T\n---\nT\n",
                                 ".claude/commands/fam/a.md": b"# A\n\nAlpha.\n"})
    with pytest.raises(AdapterError, match="collides with a topic"):
        build(revision, expected_topics=frozenset({"topic", "fam-a"}),
              commands={"packaged": {"fam/a": Packaged()}, "unavailable": {}, "families": {}})


# --- rewrites ------------------------------------------------------------------

def test_slash_references_and_links_are_rewritten_in_prose_only(tmp_path):
    body = (b"---\ndescription: Alpha command\nallowed-tools: Bash(git:*)\n---\n# A\n\n"
            b"Then run /fam:b or /fam:c, and read [the guide](../../../docs/guide.md#top).\n\n"
            b"```bash\n/fam:c --flag\n[x](missing.md)\n```\n\nInline `/fam:c` stays.\n")
    revision = source(tmp_path, {".claude/commands/fam/a.md": body,
                                 ".claude/commands/fam/b.md": b"# B\n\nBeta.\n",
                                 ".claude/commands/fam/c.md": b"# C\n\nGamma.\n"})
    built = fixture_build(revision, {"fam/a": Packaged(), "fam/b": Packaged()}, {"fam/c": Unavailable("r")})
    text = {p.name: p for p in built.packages}["fam-a"].members["SKILL.md"].content.decode()
    assert "description: Alpha command" in text and "allowed-tools" not in text
    assert "Then run /fam-b or /fam:c (not available on AGY)," in text
    assert (f"(https://github.com/cooneycw/claude-power-pack/blob/{revision.commit}/docs/guide.md#top)"
            in text)
    assert "\n/fam:c --flag\n[x](missing.md)\n" in text  # code is a quotation, unchanged
    assert "Inline `/fam:c` stays." in text


def test_unresolved_relative_link_is_unknown(tmp_path):
    revision = source(tmp_path, {".claude/commands/fam/a.md": b"# A\n\nSee [gone](../../../docs/gone.md).\n"})
    with pytest.raises(AdapterError) as error:
        fixture_build(revision, {"fam/a": Packaged()})
    assert error.value.exit_code == 4 and "unresolved local link" in str(error.value)


# --- installation through the shared updater's AGY adapter ---------------------

def test_shared_updater_installs_command_skills_and_preserves_a_user_skill(tmp_path):
    from lib.host_update.antigravity import AntigravityAdapter

    home = tmp_path / "home"
    neighbour = home / ".gemini/config/skills/my-own-skill/SKILL.md"
    neighbour.parent.mkdir(parents=True)
    neighbour.write_bytes(b"---\nname: my-own-skill\ndescription: mine\n---\nmine\n")
    assert neighbour.is_file()
    # The updater refuses a dirty source, so install from a clean commit of
    # this checkout's HEAD (the test_host_update_adapters fixture's method).
    clean = tmp_path / "source"
    clean.mkdir()
    archive = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True, env=isolated_git_environment(),
    ).stdout
    subprocess.run(["tar", "-x", "-C", str(clean)], input=archive, check=True)
    init_and_commit(clean, "clean source")
    adapter = AntigravityAdapter(home, selected=True)
    request = Request(Revision(git(clean, "rev-parse", "HEAD").decode().strip(), clean), selected=True)
    assert refresh(adapter, request).exit_code == 0
    installed = home / ".gemini/config/skills"
    for key in RULED:
        assert (installed / commands.skill_name(key) / "SKILL.md").is_file(), key
    assert not (installed / "codex-auto").exists()
    assert not (installed / "codex-exec").exists()
    assert neighbour.read_bytes() == b"---\nname: my-own-skill\ndescription: mine\n---\nmine\n"
    assert inspect(adapter, request).exit_code == 0
    edited = installed / "flow-status/SKILL.md"
    edited.write_bytes(edited.read_bytes() + b"\nhand edit\n")
    assert re.search(rb"hand edit", edited.read_bytes())
    assert inspect(adapter, request).exit_code == 1  # owned command copy drift is visible


def test_readme_lists_exactly_the_packaged_commands():
    text = (ROOT / "antigravity/skills/README.md").read_text()
    block = text.split("<!-- agy-packaged:begin -->", 1)[1].split("<!-- agy-packaged:end -->", 1)[0]
    rows = re.findall(r"^- `/([a-z-]+):([a-z0-9_-]+)` - `([a-z0-9_-]+)`$", block, re.M)
    assert rows, "the README's packaged list did not parse"
    assert {f"{f}/{c}" for f, c, _ in rows} == set(commands.PACKAGED)
    assert all(name == f"{f}-{c}" for f, c, name in rows)


@pytest.mark.parametrize("harness,source,name,claimed", [
    ("antigravity", "claude-power-pack/.claude/commands/flow/status.md", "flow-status", True),
    ("claude-topics", "claude-power-pack/.claude/commands/flow/status.md", "flow-status", False),
    ("antigravity", "someone-else/commands/flow/status.md", "flow-status", False),
])
def test_legacy_ownership_claims_command_skills_for_agy_only(tmp_path, harness, source, name, claimed):
    from lib.host_update.antigravity import AntigravityAdapter
    from lib.host_update.claude import ClaudeAdapter

    adapter = (AntigravityAdapter if harness == "antigravity" else ClaudeAdapter)(tmp_path)
    assert adapter.harness == harness
    content = yaml.safe_dump({"name": name, "description": "d", "metadata": {"source": source}})
    assert adapter.legacy_source(name, ("---\n" + content + "---\nbody\n").encode()) is claimed


def test_legacy_ownership_refuses_a_renamed_command_skill(tmp_path):
    from lib.host_update.antigravity import AntigravityAdapter

    content = yaml.safe_dump({"name": "flow-renamed", "description": "d",
                              "metadata": {"source": "claude-power-pack/.claude/commands/flow/status.md"}})
    with pytest.raises(AdapterError, match="command source marker and installed package name disagree"):
        AntigravityAdapter(tmp_path).legacy_source("flow-renamed", ("---\n" + content + "---\nb\n").encode())


def test_description_skips_multiline_comments_and_real_eli5_describes_its_gate(tmp_path):
    body = b"<!-- maintainer note\n     is vendored verbatim\n     edit upstream -->\n# Gate\n\nThe approval gate.\n"
    revision = source(tmp_path, {".claude/commands/fam/a.md": body})
    text = fixture_build(revision, {"fam/a": Packaged()}).packages[1].members["SKILL.md"].content.decode()
    assert "description: The approval gate." in text
    real = {p.name: p for p in build(head()).packages}["flow-eli5"].members["SKILL.md"].content.decode()
    description = yaml.safe_load(real[4:].split("\n---\n", 1)[0])["description"]
    assert "vendored" not in description and "approval gate" in description


def test_cli_check_covers_command_members(tmp_path):
    """The advertised build/check surface verifies command copies, not only topics."""
    import json
    import sys

    clean = tmp_path / "source"
    clean.mkdir()
    archive = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True, env=isolated_git_environment(),
    ).stdout
    subprocess.run(["tar", "-x", "-C", str(clean)], input=archive, check=True)
    init_and_commit(clean, "clean source")
    output = tmp_path / "output"
    base = [sys.executable, str(ROOT / "scripts/antigravity-skill-sync.py"), "--source-root", str(clean),
            "--output-root", str(output), "--json"]

    def run(mode):
        result = subprocess.run([*base, mode], capture_output=True, text=True, timeout=300)
        return result.returncode, json.loads(result.stdout)

    code, report = run("--write")
    assert code == 0 and report["coverage"] == "antigravity-topic-and-command-build"
    assert report["results"][0]["after"]["expected_packages"] == len(build(head()).packages)
    for promoted in ("codex-ask", "flow-auto", "flow-start", "flow-finish", "flow-merge"):
        assert (output / promoted / "SKILL.md").is_file(), promoted
    assert run("--check")[0] == 0
    member = output / "flow-status/SKILL.md"
    original = member.read_bytes()
    member.write_bytes(original + b"\nedited\n")
    assert member.read_bytes() != original
    assert run("--check")[0] == 1
    member.unlink()
    assert not member.exists()
    assert run("--check")[0] == 1


def test_retained_description_is_scanned_but_discarded_frontmatter_is_not(tmp_path):
    bad = b"---\ndescription: Use AskUserQuestion to confirm the issue number\n---\n# A\n\nAlpha.\n"
    revision = source(tmp_path, {".claude/commands/fam/a.md": bad})
    with pytest.raises(AdapterError) as error:
        fixture_build(revision, {"fam/a": Packaged()})
    assert error.value.exit_code == 1 and "'ask-user-question' (description)" in str(error.value)
    dropped = b"---\ndescription: Alpha\nallowed-tools: mcp__playwright__browser_click\n---\n# A\n\nAlpha.\n"
    revision = source(tmp_path / "second", {".claude/commands/fam/a.md": dropped})
    text = fixture_build(revision, {"fam/a": Packaged()}).packages[1].members["SKILL.md"].content.decode()
    assert "mcp__" not in text  # never shipped, so never a dependency


@pytest.mark.parametrize("package_name", [
    "codex-code_review",
    "codex-ask",
    "flow-auto",
    "flow-start",
    "flow-finish",
    "flow-merge",
    "flow-register",
    "flow-wave",
])
def test_the_manifest_digest_covers_the_packaged_command_skill(package_name):
    """#2109 final-head LOW: both installer sides share build_manifest_sha256, so it must itself
    change when any #2109 packaged command skill is dropped or its bytes change."""
    from dataclasses import replace

    from lib.host_update.models import ExpectedMember, build_manifest_sha256

    built = build(head())
    packages = list(built.packages)
    assert built.manifest_sha256 == build_manifest_sha256(built.revision, packages), "precondition: real digest"
    target = next(p for p in packages if p.name == package_name)
    without = [p for p in packages if p.name != package_name]
    assert build_manifest_sha256(built.revision, without) != built.manifest_sha256
    skill = target.members["SKILL.md"]
    edited = replace(target, members={**target.members,
                                      "SKILL.md": ExpectedMember(skill.content + b"\n", skill.mode)})
    assert build_manifest_sha256(built.revision, [*without, edited]) != built.manifest_sha256


def _wave_skills():
    return {p.name: p.members["SKILL.md"].content.decode() for p in build(head()).packages
            if p.name in {"flow-register", "flow-wave", "flow-auto"}}


def test_generated_wave_skills_cover_both_modes_and_remove_claude_instructions():
    skills = _wave_skills()
    assert set(skills) == {"flow-auto", "flow-register", "flow-wave"}
    auto = skills["flow-auto"].split(_PREAMBLE_LAST_LINE)[1]
    assert "`flow-wave`" in auto and "`flow-register`" in auto and "--driver agy" in auto
    assert "`/flow:wave` (not available on AGY)" not in auto
    for key in ("flow-wave", "flow-register"):
        body = skills[key].split(_PREAMBLE_LAST_LINE)[1]
        for token in ("--driver agy", "ANTIGRAVITY_CONVERSATION_ID", "agy:<", "agy-passive",
                      "run_command", "WaitMsBeforeAsync", "NotificationTimeoutSeconds",
                      "send_message", 'Recipient: "<conversation-id>"', "/compact", "re-arm",
                      "manage_task", 'Action: "list"', "watch --status", "FLOW_MAILBOX_WATCHER_COUNT=0",
                      "lane-check", "GATE: GO #N", "LANE: GRANT", "MERGE: AUTHORIZED #N", "LEDGER",
                      "flow-wave-lexicon.sh", "--merge-authority", "Step 3"):
            assert token in body, (key, token)
        for forbidden in ("run_in_background", "SendMessage", "--consume", "/clear", "ListAgents",
                          "CLAUDE_PLUGIN_ROOT", "Monitor"):
            assert forbidden not in body, (key, forbidden)
    for token in ("flow-wave --subagents", "invoke_subagent", 'TypeName: "self"', 'Workspace: "inherit"',
                  "flow-start-resolve.sh", "flow-wave-completion.py check", "flow-wave-plan.py"):
        assert token in skills["flow-wave"]


def _assert_generated_skill_forbids_cross_process_send_message(body: str, key: str) -> None:
    norm = " ".join(body.split())
    assert "bootstrap conversation id to request a native reply" not in norm.lower(), key
    assert "split-brain" in norm and "#2176" in norm, key
    assert "unverified" in norm.lower(), key
    assert re.search(r"mailbox[- ]only", norm, re.IGNORECASE), f"{key}: missing mailbox-only multi-terminal guidance"
    assert re.search(
        r"`send_message` is allowed \*\*only\*\* in single-process `--subagents` mode[^.]*"
        r"identical live `agy` ancestor PID \(`FLOW_WAVE_PID`\)",
        norm,
    ), f"{key}: missing same-PID --subagents restriction in session rules"
    assert re.search(
        r"multi-terminal AGY mode \(distinct `agy` PIDs\), calling `send_message` across processes is "
        r"\*\*forbidden\*\*",
        norm,
    ), f"{key}: missing explicit prohibition in session rules"
    assert re.search(
        r"multi-terminal AGY mode \(distinct `agy` PIDs\), \*\*never\*\* call `send_message` across processes",
        norm,
    ), f"{key}: missing explicit never-call prohibition in mailbox rules"


def test_generated_wave_skills_forbid_cross_process_send_message_and_scope_to_same_pid_subagents():
    """#2176: multi-terminal AGY sessions (distinct agy PIDs) must never call send_message."""
    skills = _wave_skills()
    for key in ("flow-wave", "flow-register"):
        body = skills[key].split(_PREAMBLE_LAST_LINE)[1]
        _assert_generated_skill_forbids_cross_process_send_message(body, key)
        # Mutation controls: reversing prohibition, removing mailbox-only guidance, or restoring wrapped legacy line.
        flipped = body.replace("forbidden", "permitted").replace("never", "always")
        with pytest.raises(AssertionError):
            _assert_generated_skill_forbids_cross_process_send_message(flipped, f"{key}-flipped")
        no_mailbox_only = re.sub(r"mailbox[- ]only", "peer-delivered", body, flags=re.IGNORECASE)
        with pytest.raises(AssertionError):
            _assert_generated_skill_forbids_cross_process_send_message(no_mailbox_only, f"{key}-no-mailbox-only")
        restored = body + "\nFor AGY peers use the bootstrap conversation ID\nto request a native reply.\n"
        with pytest.raises(AssertionError):
            _assert_generated_skill_forbids_cross_process_send_message(restored, f"{key}-restored")
    readme = " ".join((ROOT / "antigravity/skills/README.md").read_text(encoding="utf-8").split())
    assert "#2176" in readme and "split-brain" in readme and "--subagents" in readme
    assert re.search(
        r"Native `send_message` is restricted strictly to same-process `--subagents` peers[^.]*"
        r"identical `agy` ancestor PID",
        readme,
    )
    assert re.search(r"cross-process `send_message` causes conversation split-brain", readme)


@pytest.mark.parametrize("key", ["flow/register", "flow/wave"])
def test_wave_bounds_reject_extra_occurrences_descriptions_and_anchor_drift(key):
    raw = (ROOT / f".claude/commands/{key}.md").read_text()
    entry = commands.PACKAGED[key]
    assert not commands.construct_errors(key, raw, entry)
    hits = commands.detect(raw)
    assert "background-bash" in hits and "send-message" in hits
    for kind, line in hits.items():
        extra = raw.splitlines()[line - 1]
        assert kind in commands.detect(extra)
        for body, desc in ((raw + "\n" + extra, ""), (raw.replace(extra, extra + " " + extra, 1), ""),
                           (raw, extra)):
            errors = commands.construct_errors(key, body, entry, desc)
            assert any(f"'{kind}'" in error and "exceeds" in error for error in errors), errors

    from dataclasses import replace

    anchor = "## Arguments"
    pkg = next(p for p in build(head()).packages if p.name == commands.skill_name(key))
    member = pkg.members["SKILL.md"]
    assert raw.count(anchor) == 1
    for changed in (raw.replace(anchor, "## Parameters"), raw + "\n" + anchor):
        with pytest.raises(AdapterError, match="anchor"):
            commands._adapt_agy_package(replace(pkg, members={"SKILL.md": replace(member, content=changed.encode())}))

    for token, reason in (("TodoWrite", "claude-tool-name"), ("--consume", "--consume")):
        with pytest.raises(AdapterError, match=reason) as error:
            commands._adapt_wave(commands.skill_name(key), raw + "\n" + token)
        assert error.value.exit_code == 1


def test_wave_residual_anchors_refuse_drift():
    raw = (ROOT / ".claude/commands/flow/wave.md").read_text()
    command = "scripts/flow-wave-residuals.py metrics"
    assert raw.count(command) == 1
    with pytest.raises(AdapterError, match="metrics anchor"):
        commands._adapt_wave("flow-wave", raw.replace(command, command + " --new-flag"))
    with pytest.raises(AdapterError, match="unadapted residual"):
        commands._adapt_wave("flow-wave", raw + "\n```bash\nscripts/flow-wave-residuals.py extra\n```")


@pytest.fixture
def wave_consumer(tmp_path):
    """Install the shipped host subset and run each block in a fresh consumer shell."""
    import os

    if not all(shutil.which(tool) for tool in ("bash", "jq", "flock")):
        pytest.skip("wave helpers need bash, jq and flock")
    skills = _wave_skills()
    home = tmp_path / "home"
    (home / "Projects").mkdir(parents=True)
    (home / "Projects/claude-power-pack").symlink_to(ROOT, target_is_directory=True)
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    main = tmp_path / "consumer"
    main.mkdir()
    for path in ("mine.py", "other.py"):
        (main / path).write_text("initial\n")
    init_and_commit(main)
    git(main, "update-ref", "refs/remotes/origin/main", "HEAD")
    wt = tmp_path / "worker checkout"
    git(main, "worktree", "add", "-qb", "issue-42-worker", str(wt))
    root = runtime / "cc-flow-wave"
    env = {k: v for k, v in isolated_git_environment().items()
           if not k.startswith(("FLOW_", "CLAUDE_", "CODEX_", "AGY_", "ANTIGRAVITY_"))}
    env.update(HOME=str(home), XDG_RUNTIME_DIR=str(runtime))
    subprocess.run(["bash", str(ROOT / "scripts/flow-helpers-install.sh")], cwd=main, env=env,
                   capture_output=True, text=True, check=True, timeout=30)
    env.update(FLOW_WAVE_REGISTRY_DIR=str(root), FLOW_WAVE_MAILBOX_DIR=str(root),
               FLOW_WAVE_SOCK_DIR=str(runtime / "cc-socks"),
               FLOW_WAVE_AGY_ANCESTOR_PID=str(os.getpid()), CLAUDE_CODE_SESSION_ID="foreign",
               CLAUDE_PID="9999999", CODEX_THREAD_ID="foreign-thread", WAVE="demo",
               TARGET_REPO=str(main), ROLE="worker-a", FILES="mine.py", GRANTED="mine.py",
               ISSUE="42", REVS="1", BASE_REF="origin/main", MERGE_AUTHORITY="orchestrator",
               BODY_FILE=str(tmp_path / "message file"))

    def shell(name, *, worker=False, directory=None, **values):
        skill = skills["flow-register" if worker else "flow-wave"]
        blocks = re.findall(r"^```bash\n# AGY: " + re.escape(name) + r"\n(.*?)^```", skill, re.M | re.S)
        assert len(blocks) == 1, name
        role = values.get("ROLE", env["ROLE"]) if worker else "orchestrator"
        child = dict(env, ANTIGRAVITY_CONVERSATION_ID=f"session-{role}")
        child.update(values)
        return dict(args=["bash", "-c", blocks[0]], cwd=directory or (wt if worker else main), env=child,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def run(name, *, code=0, **values):
        proc = subprocess.run(**shell(name, **values), timeout=30)
        assert proc.returncode == code, (name, proc.stdout, proc.stderr)
        return proc.stdout

    return skills["flow-wave"], env, main, wt, shell, run


@pytest.mark.parametrize("sockets", [False, True])
def test_wave_watch_does_not_stack_on_native_wake(wave_consumer, sockets):
    import time

    _, env, _, _, shell, run = wave_consumer
    env["WAVE"] = f"native-{int(sockets)}"
    run("register")
    if sockets:
        Path(env["FLOW_WAVE_SOCK_DIR"]).mkdir()
    assert "FLOW_WAVE: registered" in run("standby", worker=True)
    with subprocess.Popen(**shell("watch", worker=True)) as listener:
        try:
            heartbeat = Path(env["FLOW_WAVE_MAILBOX_DIR"]) / env["WAVE"] / ".watch-worker-a"
            until = time.monotonic() + 10
            while not heartbeat.exists() and time.monotonic() < until:
                time.sleep(0.05)
            assert listener.poll() is None and heartbeat.exists()
            again = shell("watch", worker=True)
            again["args"][2] = again["args"][2].replace("--timeout 60", "--timeout 1")
            duplicate = subprocess.run(**again, timeout=10)
            assert duplicate.returncode == 4, (duplicate.stdout, duplicate.stderr)
            assert listener.poll() is None
        finally:
            if listener.poll() is None:
                listener.kill()


def test_wave_worker_resets_without_release(wave_consumer):
    _, env, main, _, shell, run = wave_consumer

    def entry():
        registry = Path(env["FLOW_WAVE_REGISTRY_DIR"]) / "registry.json"
        return json.loads(registry.read_text())["demo"]["roles"]["worker-a"]

    run("register", worker=True)
    run("observe PR", worker=True, PR="73", BASE="abc", DIFF="def")
    assert str(entry()["pr"]) == "73"
    refused = subprocess.run(**shell("register", worker=True, ISSUE="43", FILES="other.py"), timeout=10)
    assert refused.returncode != 0 and "--clear-pr" in refused.stderr
    assert str(entry()["pr"]) == "73" and str(entry()["issue"]) == "42"
    run("reset", worker=True, directory=main.parent)
    standby = entry()
    assert all(standby[field] == "" for field in ("issue", "files", "pr", "base", "diff", "obs_repo"))
    second = main.parent / "second worker checkout"
    git(main, "worktree", "add", "-qb", "issue-43-worker", str(second))
    out = run("register", worker=True, directory=second, ISSUE="43", FILES="other.py")
    assert "FLOW_WAVE_AGY_CONVERSATION=session-worker-a" in out
    assert str(entry()["issue"]) == "43" and entry()["files"] == "other.py"


def test_wave_retained_consumer_blocks(wave_consumer, tmp_path):
    from datetime import datetime, timedelta, timezone

    skill, env, main, wt, _, run = wave_consumer
    blocks = re.findall(r"^```bash\n(.*?)^```", skill, re.M | re.S)

    def execute(command):
        result = subprocess.run(["bash", "-c", command], cwd=main, env=env, text=True,
                                capture_output=True, timeout=30)
        assert result.returncode == 0, (command, result.stdout, result.stderr)
        return result.stdout

    now = datetime.now(timezone.utc)
    (tmp_path / "completion").mkdir(mode=0o700)
    env.update(FLOW_WAVE_COMPLETION_ROOT=str(tmp_path / "completion"), ASSIGNMENT_ID="demo-42",
               GENERATION="1", DEADLINE=(now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
               OUTCOME="succeeded", RESULT_REFERENCE="test receipt", LIVENESS="alive",
               LIVENESS_OBSERVED_AT=now.strftime("%Y-%m-%dT%H:%M:%SZ"), MAIN_REPO=str(main))
    for verb in ("assign", "complete", "check"):
        command = next(b for b in blocks if f"flow-wave-completion.py {verb}" in b)
        result = json.loads(execute(command))
    assert result["status"] == "complete" and result["outcome"] == "succeeded"
    # Supply an offline gh snapshot for the planner's input.
    Path(env["BODY_FILE"]).write_text("GATE: GO #42\n")
    run("record verdict")
    issues = Path(env["HOME"]) / "wave-issues.json"
    issues.write_text('[{"number":42,"state":"OPEN","title":"Example","body":""}]')
    plan = next(line for b in blocks for line in b.splitlines() if "flow-wave-plan.py " in line)
    assert "42" in execute(plan.replace("/tmp/<scratch>/wave-issues.json", '"$HOME/wave-issues.json"')
                           .replace("<N,N or ''>", "''").replace("<WAVE>", "demo"))
    run("standby", worker=True)
    run("release", worker=True)
    git(main, "worktree", "remove", str(wt))
    sweep = next(b for b in blocks if "flow-worktree-sweep.sh" in b)
    for line in sweep.splitlines():
        execute(line)
    preview, close = [b for b in blocks if "flow-wave-registry.sh close" in b]
    assert "FLOW_WAVE: dry-run" in execute(preview)
    assert "FLOW_WAVE: closed" in execute(close)


def test_wave_residuals_ignore_consumer_decoy(wave_consumer):
    skill, env, main, _, _, _ = wave_consumer
    decoy = main / "scripts/flow-wave-residuals.py"
    decoy.parent.mkdir()
    decoy.write_text("#!/bin/sh\ntouch ran-decoy\nexit 97\n")
    decoy.chmod(0o755)
    env.update(CPP_DIR=str(main), ROOT_ISSUE="42", SOURCE_ISSUE="42", CLASSIFICATION="pre-existing-oos",
               CONSEQUENCE="lost work", EVIDENCE="fixture evidence", GENERATION="1", SEED_COUNT="1",
               FINAL_SHA=git(main, "rev-parse", "HEAD").decode().strip(), HUMAN_IDENTITY="fixture reviewer")

    def residual(verb, *, missing=False):
        command, = [b for b in re.findall(r"^```bash\n(.*?)^```", skill, re.M | re.S)
                    if f" {verb} --wave " in b and "flow-wave-residuals.py" in b]
        if missing:
            # Keep an actual system install from supplying the deliberately missing fallback.
            command = command.replace("/opt/claude-power-pack", '"$HOME/absent"')
        result = subprocess.run(["bash", "-c", command], cwd=main, env=env,
                                capture_output=True, text=True, timeout=10)
        assert not (main / "ran-decoy").exists(), (verb, result.returncode)
        if missing:
            assert result.returncode == 1 and "Missing trusted" in result.stderr
            return
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    env["CANDIDATE_ID"] = residual("record")["candidate_id"]
    assert residual("close")["revalidated"] == 1
    assert residual("promote")["promotion"]["status"] == "promoted"
    assert residual("metrics")["promoted"] == 1
    checkout = Path(env["HOME"]) / "Projects/claude-power-pack"
    checkout.unlink()
    checkout.symlink_to(main, target_is_directory=True)
    residual("metrics", missing=True)
    installed = Path(env["HOME"]) / ".claude/scripts/flow-wave-residuals.py"
    shutil.copyfile(ROOT / "scripts/flow-wave-residuals.py", installed)
    assert residual("metrics")["promoted"] == 1


def test_generated_wave_shells_register_exchange_rule_and_release(wave_consumer):
    import time

    _, env, _, wt, shell, run = wave_consumer
    root = Path(env["FLOW_WAVE_MAILBOX_DIR"])
    message = Path(env["BODY_FILE"])
    assert "FLOW_WAVE: policy_set" in run("declare policy")
    assert "FLOW_WAVE: registered" in run("standby", worker=True)
    for worker in (False, True):
        role = "worker-a" if worker else "orchestrator"
        out = run("register", worker=worker)
        assert f"FLOW_WAVE_SOCKET=agy:session-{role}\n" in out
        assert "FLOW_WAVE_DRIVER=agy\n" in out
        assert f"FLOW_WAVE_AGY_CONVERSATION=session-{role}\n" in out
        assert "FLOW_WAVE_POLICY_MERGE_AUTHORITY=orchestrator" in out
    assert "FLOW_WAVE: updated" in run("register", worker=True)
    assert "FLOW_WAVE_SOCKET=agy:session-orchestrator" in run("look up orchestrator", worker=True)
    assert "worker-a -> agy:session-worker-a" in run("list")
    # An empty --files is an explicit reset. Refuse before handing it to the registry.
    empty_lane = shell("register", worker=True, FILES="")
    assert empty_lane["env"]["FILES"] == ""
    refused = subprocess.run(**empty_lane, timeout=10)
    assert refused.returncode != 0 and "FILES" in refused.stderr and not refused.stdout
    assert "FLOW_WAVE: refused" in run("register", worker=True, ANTIGRAVITY_CONVERSATION_ID="other", code=1)
    assert "FLOW_WAVE: verified" in run("verify peer", OBSERVED_ADDRESS="agy:session-worker-a")
    (wt / "mine.py").write_text("changed\n")
    assert "FLOW_WAVE_LANE_CHECK=ok" in run("check lane", worker=True)
    assert "FLOW_WAVE_LANE_CHECK=ungranted" in run("check lane", worker=True, GRANTED="other.py", code=1)
    (wt / "other.py").write_text("outside lane\n")
    assert b"other.py" in git(wt, "diff", "--name-only")
    assert "FLOW_WAVE_LANE_CHECK=extra" in run("check lane", worker=True, code=1)

    # First wake with an assignment, then re-arm and wake with the reviewed gate.
    for rev, body in enumerate(("LANE: GRANT worker-a mine.py", "GATE: GO #42",
                                "MERGE: AUTHORIZED #42 when ci/woodpecker/pr/woodpecker reports success"), 1):
        if rev == 2:
            message.write_text("Step 3 ELI5 request #42: change mine.py\n")
            assert "FLOW_MAILBOX: sent" in run("send", worker=True)
            assert "Step 3 ELI5 request" in run("watch")
            assert "Step 3 ELI5 request" in run("read")
            assert "FLOW_MAILBOX: acked" in run("ack")
        message.write_text(body + "\n")
        assert "FLOW_LEXICON_TRANSITIONS=1" in run("validate")
        if rev == 2:
            assert "FLOW_LEXICON: recorded" in run("record verdict")
        watch = shell("watch", worker=True)
        assert "--peek" in watch["args"][2]
        bad = [*watch["args"][:2], watch["args"][2].replace("--peek", "--consume")]
        refused = subprocess.run(**{**watch, "args": bad}, timeout=10)
        assert refused.returncode == 11 and "FLOW_MAILBOX: refused" in refused.stdout
        heartbeat = root / "demo/.watch-worker-a"
        heartbeat.unlink(missing_ok=True)
        with subprocess.Popen(**watch) as listener:
            try:
                until = time.monotonic() + 10
                while not heartbeat.exists() and time.monotonic() < until:
                    time.sleep(0.05)
                assert listener.poll() is None and heartbeat.exists()
                assert "FLOW_MAILBOX_NOTIFY=agy-passive" in run("send")
                out, err = listener.communicate(timeout=15)
                assert listener.returncode == 0 and body in out, (out, err)
                assert "FLOW_MAILBOX_ACKED=-" in out
            finally:
                if listener.poll() is None:
                    listener.kill()
        for _ in range(2):
            assert body in run("read", worker=True)
        assert "FLOW_MAILBOX: acked" in run("ack", worker=True, REVS=str(rev))
        assert body not in run("read", worker=True)

    message.write_text("MERGE: AUTHORIZED #42 when green\n")
    assert "FLOW_LEXICON: invalid" in run("validate", code=1)
    message.write_text("LEDGER\ndelivered: mine.py\nin-scope: tests\nresidual: none\n")
    assert "FLOW_LEXICON_TRANSITIONS=1" in run("validate", worker=True)
    assert "FLOW_WAVE_DRIVER=agy" in run("register", worker=True, ROLE="worker-b", FILES="other.py")
    # Put the same revision number in both inboxes. Confirming worker-a's
    # report must leave worker-b's report at that exact revision unread.
    assert "FLOW_MAILBOX: sent" in run("send", worker=True, ROLE="worker-b")
    for role in ("worker-a", "worker-b"):
        assert "FLOW_MAILBOX: sent" in run("send", worker=True, ROLE=role)
    assert "LEDGER" in run("watch")
    assert "LEDGER" in run("read")
    assert "FLOW_MAILBOX: acked" in run("ack", REVS="2")
    assert "LEDGER" not in run("read")
    assert "LEDGER" in run("read", ROLE="worker-b")
    assert "FLOW_MAILBOX: acked" in run("ack", ROLE="worker-b")
    assert "LEDGER" in run("read", ROLE="worker-b")
    assert "FLOW_MAILBOX: acked" in run("ack", ROLE="worker-b", REVS="2")
    assert "FLOW_MAILBOX: empty" in run("read", ROLE="worker-b")
    assert "FLOW_WAVE: released" in run("release", worker=True)
    assert "FLOW_WAVE_FILES=other.py\n" in run("register", worker=True, FILES="other.py")


def test_promoted_commands_enforce_occurrence_bounds_in_production_and_reject_mixed_retired_statements(tmp_path):
    """#2109 Pass 1 M2: production construct_errors and build_commands enforce individual occurrence
    bounds on acknowledged construct classes, including retained descriptions and mixed safe/unsafe lines."""
    for key in ("codex/ask", "flow/auto", "flow/check", "flow/start", "flow/finish", "flow/merge"):
        meta, body = commands.split_frontmatter((ROOT / f".claude/commands/{key}.md").read_text(encoding="utf-8"))
        desc = commands.description_of(meta, body)
        assert commands.construct_errors(key, body, commands.PACKAGED[key], desc) == []

    def load_cmd(key: str) -> tuple[str, str]:
        meta, body = commands.split_frontmatter((ROOT / f".claude/commands/{key}.md").read_text(encoding="utf-8"))
        return body, commands.description_of(meta, body)

    auto_body, auto_desc = load_cmd("flow/auto")
    start_body, start_desc = load_cmd("flow/start")
    finish_body, finish_desc = load_cmd("flow/finish")
    ask_body, ask_desc = load_cmd("codex/ask")

    # 1. Retained description carrying a Claude tool name on flow/auto must refuse even though
    #    claude-tool-name is acknowledged for the #783 capability row in body.
    assert any(
        "claude-tool-name" in err and "description" in err
        for err in commands.construct_errors("flow/auto", auto_body, commands.PACKAGED["flow/auto"],
                                             "Use TodoWrite to log tasks.")
    )
    # 2. Additional tool instruction or moved WebSearch outside the capability row must refuse.
    assert any(
        "claude-tool-name" in err
        for err in commands.construct_errors("flow/auto", auto_body + "\nUse TodoWrite to track progress.\n",
                                             commands.PACKAGED["flow/auto"], auto_desc)
    )
    moved_web = auto_body.replace(
        "| **Web** | **yes** - WebFetch / WebSearch are available for live sources |",
        "| **Web** | **yes** - WebFetch is available |\n\nCall WebSearch directly.",
    )
    assert any(
        "claude-tool-name" in err
        for err in commands.construct_errors("flow/auto", moved_web, commands.PACKAGED["flow/auto"], auto_desc)
    )
    # 3. Unguarded CLAUDE_PLUGIN_ROOT sharing a line with a guarded expansion must refuse.
    mixed_plugin_line = ask_body.replace(
        '_plug="${CLAUDE_PLUGIN_ROOT:+${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py}"',
        '_plug="${CLAUDE_PLUGIN_ROOT:+${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py}"; '
        'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py"',
    )
    assert any(
        "claude-plugin-root" in err
        for err in commands.construct_errors("codex/ask", mixed_plugin_line, commands.PACKAGED["codex/ask"], ask_desc)
    )
    # 4. Unrelated prohibition followed by EnterWorktree in the same paragraph must refuse.
    assert any(
        "native-worktree" in err
        for err in commands.construct_errors(
            "flow/start", start_body + "\n\nNever edit main. Call EnterWorktree now.\n",
            commands.PACKAGED["flow/start"], start_desc,
        )
    )
    # 5. Unconditional $CLAUDE_CODE_SESSION_ID added alongside existing AGY paragraph must refuse.
    assert any(
        "claude-session-id" in err
        for err in commands.construct_errors(
            "flow/finish", finish_body + '\nPass --implementer-session-id "$CLAUDE_CODE_SESSION_ID" always.\n',
            commands.PACKAGED["flow/finish"], finish_desc,
        )
    )
    # 6. Duplicate standalone Web capability row in flow/auto must refuse (Pass 2 M2).
    dup_web = auto_body + "\n| **Web** | **yes** - WebFetch / WebSearch are available for live sources |\n"
    assert any(
        "claude-tool-name" in err
        for err in commands.construct_errors("flow/auto", dup_web, commands.PACKAGED["flow/auto"], auto_desc)
    )
    snap_base = Snapshot(head())
    wt_files = {
        rel: (ROOT / rel).read_bytes()
        for rel in snap_base.files
        if rel.startswith((".claude/commands/", "docs/", "scripts/", "charters/")) and (ROOT / rel).is_file()
    }
    dup_files = {**wt_files, ".claude/commands/flow/auto.md": dup_web.encode("utf-8")}
    dup_rev = source(tmp_path / "dup-web", dup_files)
    with pytest.raises(AdapterError) as dup_exc:
        commands.build_commands(Snapshot(dup_rev), dup_rev.commit, link_parser(Snapshot(dup_rev)))
    assert dup_exc.value.exit_code == 1 and "claude-tool-name" in str(dup_exc.value)

    # 7. Mandatory plugin-only call using :+ syntax outside an approved fallback site must refuse (Pass 2 M3).
    mandatory_plugin = ask_body + '\npython3 "${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/scripts/required.py}"\n'
    assert any(
        "claude-plugin-root" in err
        for err in commands.construct_errors("codex/ask", mandatory_plugin, commands.PACKAGED["codex/ask"], ask_desc)
    )
    mand_files = {**wt_files, ".claude/commands/codex/ask.md": mandatory_plugin.encode("utf-8")}
    mand_rev = source(tmp_path / "mand-plug", mand_files)
    with pytest.raises(AdapterError) as mand_exc:
        commands.build_commands(Snapshot(mand_rev), mand_rev.commit, link_parser(Snapshot(mand_rev)))
    assert mand_exc.value.exit_code == 1 and "claude-plugin-root" in str(mand_exc.value)

    # 8. Full build_commands path also refuses a description-only tool instruction (exit 1).
    bad_auto = (
        b"---\ndescription: Use TodoWrite to log tasks.\n---\n"
        + (ROOT / ".claude/commands/flow/auto.md").read_bytes()
    )
    wt_files[".claude/commands/flow/auto.md"] = bad_auto
    rev = source(tmp_path / "bad-auto-desc", wt_files)
    with pytest.raises(AdapterError) as exc_info:
        commands.build_commands(Snapshot(rev), rev.commit, link_parser(Snapshot(rev)))
    assert exc_info.value.exit_code == 1 and "claude-tool-name" in str(exc_info.value)

    # 9. Conditional EnterWorktree requirement appended after a prohibition prefix must refuse (Pass 4 M5),
    #    and duplicating an approved retirement note must also refuse under per-site count=1 bounds.
    conditional_wt = (
        start_body + "\nNever call `EnterWorktree` unless this is a fresh lane, in which case it is required.\n"
    )
    assert any(
        "native-worktree" in err
        for err in commands.construct_errors(
            "flow/start", conditional_wt, commands.PACKAGED["flow/start"], start_desc
        )
    )
    wt_files_clean = {
        rel: (ROOT / rel).read_bytes()
        for rel in snap_base.files
        if rel.startswith((".claude/commands/", "docs/", "scripts/", "charters/")) and (ROOT / rel).is_file()
    }
    cond_rev = source(
        tmp_path / "cond-enterworktree",
        {**wt_files_clean, ".claude/commands/flow/start.md": conditional_wt.encode("utf-8")},
    )
    with pytest.raises(AdapterError) as cond_exc:
        commands.build_commands(Snapshot(cond_rev), cond_rev.commit, link_parser(Snapshot(cond_rev)))
    assert cond_exc.value.exit_code == 1 and "native-worktree" in str(cond_exc.value)

    duplicated_note = start_body + "\n`cd <WT_PATH>` (bare, literal). Do NOT call `EnterWorktree`.\n"
    assert any(
        "native-worktree" in err
        for err in commands.construct_errors(
            "flow/start", duplicated_note, commands.PACKAGED["flow/start"], start_desc
        )
    )


def test_generated_flow_auto_renders_agy_capabilities_scope_and_eli5_lookup_and_fails_on_anchor_drift(tmp_path):
    """#2109 Pass 1 M1/L1 + Pass 2 L2: generated flow-auto/SKILL.md renders AGY's #2057-measured
    search_web and docker version probe, show agy, reconciled charter scope, and flow-eli5 Option B lookup."""
    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    auto_skill = built_pkgs["flow-auto"]
    triage = auto_skill.split("COUNTER_MODEL_REVIEW: findings", 1)[1].split("accepted fixes follow Step 4", 1)[0]
    assert "From Pass 2, get one read-only referee opinion on contested CRITICAL/HIGH before editing" in (
        " ".join(triage.split())
    )
    assert "Antigravity (AGY) session (#2109 extends Option B runtime support" in auto_skill
    assert "WebFetch / WebSearch are available for live sources" not in auto_skill
    assert "AGY native `search_web` is available for live sources (measured in `agy 1.5.30`, #2057)" in auto_skill
    assert "`docker version` probe measured in `agy 1.5.30`, #2057" in auto_skill
    assert "reaches docker/kubectl/terraform directly" not in auto_skill
    assert "~/.claude/scripts/flow-driver-capability.sh show agy" in auto_skill
    assert "1. an Antigravity Option B install: `~/.gemini/config/skills/flow-eli5/SKILL.md`" in auto_skill

    # Anchor drift must fail closed (exit 4) rather than silently shipping unadapted Claude capability prose.
    snap_base = Snapshot(head())
    wt_files = {
        rel: (ROOT / rel).read_bytes()
        for rel in snap_base.files
        if rel.startswith((".claude/commands/", "docs/", "scripts/", "charters/")) and (ROOT / rel).is_file()
    }
    wt_files[".claude/commands/flow/auto.md"] = wt_files[".claude/commands/flow/auto.md"].replace(
        b"~/.claude/scripts/flow-driver-capability.sh show flow:auto",
        b"~/.claude/scripts/flow-driver-capability.sh show drifted-target",
    )
    rev = source(tmp_path / "drifted-auto", wt_files)
    with pytest.raises(AdapterError) as exc_info:
        commands.build_commands(Snapshot(rev), rev.commit, link_parser(Snapshot(rev)))
    assert exc_info.value.exit_code == 4


def _assert_codex_ask_body_contract(ask_skill: str) -> None:
    body_only = ask_skill.split(_PREAMBLE_LAST_LINE, 1)[1]
    assert "--json" in body_only and "stream.jsonl" in body_only
    assert "codex-ask-relay" in body_only
    assert '${CLAUDE_PLUGIN_ROOT:+${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py}' in body_only
    assert "Use `/codex:status` for readiness checks" not in body_only
    assert "Bash(python3 -I ~/.claude/scripts/counter-model-receipt.py" not in body_only
    assert "via `Read`" not in body_only
    assert "WaitMsBeforeAsync" in body_only and "NotificationTimeoutSeconds" in body_only
    assert "via `scripts/flow-helpers-install.sh`" not in body_only
    assert "verified CPP checkout" in body_only and "never a relative `scripts/` path" in body_only


def test_real_packaged_codex_ask_skill_renders_agy_readiness_relay_and_background_wakeup(tmp_path):
    """#2109 Pass 1 L3 + Pass 2 H2/L1 + Pass 3 H5/M3: verify real default-inventory codex-ask/SKILL.md
    adapts Claude-only instructions, rejects relative target-repo installers, and executes its Step 3
    fallback cleanly when both ~/.claude/scripts/counter-model-receipt.py and CLAUDE_PLUGIN_ROOT are absent."""
    import subprocess

    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    ask_skill = built_pkgs["codex-ask"]
    _assert_codex_ask_body_contract(ask_skill)
    mutated = ask_skill.replace("verified CPP checkout", "target repo")
    with pytest.raises(AssertionError):
        _assert_codex_ask_body_contract(mutated)

    # Execute the generated Step 3 fallback fence with NO installed helper and NO CLAUDE_PLUGIN_ROOT (Pass 3 M3).
    fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", ask_skill, flags=re.M | re.S)
    fallback_block = next(b for b in fences if "clean_ask()" in b and "CODEX_ASK_THREAD=" in b)
    clean_home = tmp_path / "clean-home"
    ask_dir = clean_home / ".cache/cpp-codex-ask/ask.123456"
    ask_dir.mkdir(parents=True)
    (clean_home / ".cache/cpp-codex-ask").chmod(0o700)
    ask_dir.chmod(0o700)
    (ask_dir / ".codex-ask-owner").write_text("", encoding="utf-8")
    (ask_dir / "answer.txt").write_text("42 is the answer.\n", encoding="utf-8")
    (ask_dir / "exit").write_text("0\n", encoding="utf-8")
    fb_env = {
        k: v for k, v in isolated_git_environment().items()
        if not k.startswith(("CLAUDE_", "CODEX_"))
    }
    fb_env["HOME"] = str(clean_home)
    fb_env["ASK_DIR"] = str(ask_dir)
    fb_proc = subprocess.run(["bash", "-euo", "pipefail", "-c", fallback_block], env=fb_env,
                             capture_output=True, text=True, check=False)
    assert fb_proc.returncode == 0, fb_proc.stdout + fb_proc.stderr
    assert "===== Codex (model unverified) answer =====" in fb_proc.stdout
    assert "42 is the answer." in fb_proc.stdout
    assert not ask_dir.exists()


def test_disposable_git_helpers_ignore_caller_git_routing(tmp_path, monkeypatch):
    """#2109 Pass 2 M4: source() and git() isolate GIT_DIR, GIT_WORK_TREE, and GIT_INDEX_FILE."""
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    (decoy / "keep.txt").write_text("untouched\n", encoding="utf-8")
    init_and_commit(decoy, "decoy")
    decoy_head = git(decoy, "rev-parse", "HEAD").decode().strip()

    monkeypatch.setenv("GIT_DIR", str(decoy / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(decoy))
    monkeypatch.setenv("GIT_INDEX_FILE", str(decoy / ".git/index"))

    rev = source(tmp_path / "isolated", {".claude/commands/fam/a.md": b"# A\n\nAlpha.\n"})
    assert rev.commit != decoy_head
    assert git(decoy, "rev-parse", "HEAD").decode().strip() == decoy_head
    assert git(decoy, "status", "--porcelain").decode().strip() == ""
    assert (decoy / "keep.txt").read_text(encoding="utf-8") == "untouched\n"


def test_flow_auto_and_merge_generated_blocks_execute_across_fresh_subshells_and_mixed_env(tmp_path):
    """#2109 Pass 2 H1/M1 + Pass 3 H1/H2/H3/H4/H6/M1/M2/L1: generated flow-auto, flow-start,
    flow-finish, and flow-merge procedures carry self-contained shell blocks that:
    - work on a bare CI runner HOME without relying on host ~/.claude/scripts/,
    - clear CLAUDE_PID alongside CLAUDE_CODE_SESSION_ID and CODEX_THREAD_ID,
    - extract only the leading issue number from branches like issue-42-fix-issue-17,
    - ignore conflicting exported BRANCH=main,
    - print PR lookup results to stdout across separate shells,
    - verify worktree entry starting from main_checkout cwd without contradicting invocation rules, and
    - isolate flow-host preflight imports from consumer decoy lib/cicd.py packages."""
    import json
    import sys

    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    for flow_pkg in ("flow-auto", "flow-start", "flow-finish", "flow-merge"):
        text = built_pkgs[flow_pkg]
        assert "fresh Bash session" in text, flow_pkg
        assert "env -u CLAUDE_CODE_SESSION_ID -u CODEX_THREAD_ID -u CLAUDE_PID" in text, flow_pkg

    auto_text = built_pkgs["flow-auto"]
    start_text = built_pkgs["flow-start"]
    finish_text = built_pkgs["flow-finish"]
    merge_text = built_pkgs["flow-merge"]
    assert "plain relative paths from the session cwd" not in start_text
    assert "never chained with `&&`" not in auto_text
    assert "never chained with `&&`" not in start_text

    # Populate hermetic fake_home via real flow-helpers-install.sh BEFORE any preflight runs
    # (Pass 3 H4 + Pass 4 M3: strip FLOW_HELPERS_HOME and FLOW_HELPERS_SOURCE so host overrides
    # never redirect the fixture installer into an external or neighbour directory).
    empty_home = tmp_path / "empty-home"
    empty_home.mkdir()
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    neighbour_home = tmp_path / "untouched-neighbour-home"
    neighbour_home.mkdir()
    neighbour_src = tmp_path / "untouched-neighbour-source"
    neighbour_src.mkdir()

    def _clean_base_env(raw_env: dict[str, str]) -> dict[str, str]:
        return {
            k: v for k, v in raw_env.items()
            if not k.startswith(("ANTIGRAVITY_", "AGY_", "CLAUDE_", "CODEX_", "FLOW_HELPERS_"))
            and k not in (
                "BRANCH", "ISSUE_NUM", "ISSUE_REF", "CM_RECEIPT", "FLOW_STATE_FILE",
                "WT_PATH", "WORKTREE_PATH", "IS_WORKTREE", "MAIN_REPO", "PR_NUMBER",
                "PR_JSON", "MERGED_BRANCH", "SCAN_PATH", "PIN_SHA", "UNPINNED_MERGE",
            )
        }

    polluted_outer = {
        **isolated_git_environment(),
        "FLOW_HELPERS_HOME": str(neighbour_home),
        "FLOW_HELPERS_SOURCE": str(neighbour_src),
    }
    base_env = _clean_base_env(polluted_outer)
    assert "FLOW_HELPERS_HOME" not in base_env and "FLOW_HELPERS_SOURCE" not in base_env
    install_proc = subprocess.run(
        ["bash", str(ROOT / "scripts/flow-helpers-install.sh")],
        cwd=ROOT, env={**base_env, "HOME": str(fake_home)}, capture_output=True, text=True, check=False,
    )
    assert install_proc.returncode == 0, install_proc.stdout + install_proc.stderr
    assert list(neighbour_home.iterdir()) == [], "inherited FLOW_HELPERS_HOME must never be modified"
    assert (fake_home / ".claude/scripts/flow-preflight.sh").exists()

    # Create a bare remote + target main repo + linked worktree on branch issue-42-fix-issue-17 (Pass 3 H3/L1).
    bare_remote = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare_remote)],
                   env=isolated_git_environment(), check=True)
    target = tmp_path / "target-repo"
    target.mkdir()
    (target / "README.md").write_text("# Target\n", encoding="utf-8")
    init_and_commit(target, "target")
    git(target, "branch", "-M", "main")
    git(target, "remote", "add", "origin", str(bare_remote))
    git(target, "push", "-q", "-u", "origin", "main")

    wt = tmp_path / "target-repo-issue-42-fix-issue-17"
    git(target, "worktree", "add", "-q", "-b", "issue-42-fix-issue-17", str(wt), "HEAD")

    conv_id = "42424242-bbbb-4ccc-8ddd-eeeeeeee4242"
    fixture_state_file = tmp_path / "fixture-agy-state" / "flow.json"
    mixed_env = {
        **base_env,
        "HOME": str(fake_home),
        "FLOW_STATE_FILE": str(fixture_state_file),
        "WT_PATH": str(wt),
        "BRANCH": "main",  # conflicting ambient BRANCH must not override checkout branch (Pass 3 M1)
        "CLAUDE_CODE_SESSION_ID": "inherited-claude-session",
        "CLAUDE_PID": "999999",  # inherited Claude PID must be cleared on AGY claims (Pass 3 M2)
        "CODEX_THREAD_ID": "inherited-codex-thread",
        "ANTIGRAVITY_CONVERSATION_ID": conv_id,
        "ANTIGRAVITY_AGENT": "1",
    }

    # Empty home reports engine missing; raw mixed_env reports engine unknown; extracted normalization reports ok.
    empty_pf_env = {k: v for k, v in mixed_env.items() if k not in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")}
    empty_pf_env["HOME"] = str(empty_home)
    empty_pf = subprocess.run(
        ["bash", str(ROOT / "scripts/flow-preflight.sh"), "--json", "--repo", str(wt),
         "--harness", "auto", "--checks", "engine"],
        env=empty_pf_env, capture_output=True, text=True, check=False,
    )
    assert next(c for c in json.loads(empty_pf.stdout)["checks"] if c["id"] == "engine")["status"] == "missing"

    raw_preflight = subprocess.run(
        ["bash", str(ROOT / "scripts/flow-preflight.sh"), "--json", "--repo", str(wt),
         "--harness", "auto", "--checks", "engine"],
        env=mixed_env, capture_output=True, text=True, check=False,
    )
    assert next(c for c in json.loads(raw_preflight.stdout)["checks"] if c["id"] == "engine")["status"] == "unknown"

    # Extract the actual env -u prefix from the generated flow-auto Step 1a fence (Pass 3 L1).
    auto_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", auto_text, flags=re.M | re.S)
    step1a_block = next(b for b in auto_fences if "--require-preflight" in b)
    step1a_line = next(
        line for line in step1a_block.splitlines()
        if "flow-start-resolve.sh" in line and not line.lstrip().startswith("#")
    )
    extracted_prefix = step1a_line.split("~/.claude/scripts/flow-start-resolve.sh", 1)[0].split('"$(')[-1].strip()
    assert extracted_prefix == "env -u CLAUDE_CODE_SESSION_ID -u CODEX_THREAD_ID -u CLAUDE_PID -u GH_REPO"

    preflight_proc = subprocess.run(
        ["bash", "-c",
         f'{extracted_prefix} bash "{fake_home / ".claude/scripts/flow-preflight.sh"}" '
         f'--json --repo "{wt}" --harness auto --checks engine'],
        env=mixed_env, capture_output=True, text=True, check=False,
    )
    harness_obs = next(c for c in json.loads(preflight_proc.stdout)["checks"] if c["id"] == "engine")
    assert harness_obs["status"] == "ok" and "agy" in json.dumps(harness_obs).lower()

    # Seed fixture flow state via _FLOW_STATE_SAVE_PY as flow-start Step 1 does, then execute Step 3 --verify
    # starting from main checkout cwd=target WITHOUT pre-exporting WT_PATH!
    seed_proc = subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(fixture_state_file),
         "worktree_path", str(wt), "main_repo", str(target), "branch", "issue-42-fix-issue-17",
         "default_branch", "main", "base_ref", "main", "issue_num", "42", "is_worktree", "true"],
        capture_output=True, text=True, check=False,
    )
    assert seed_proc.returncode == 0, seed_proc.stdout + seed_proc.stderr
    start_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", start_text, flags=re.M | re.S)
    verify_cmd = next(b for b in start_fences if "flow-start-resolve.sh --verify" in b)
    verify_env = {k: v for k, v in mixed_env.items() if k != "WT_PATH"}
    verify_proc = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", verify_cmd],
        cwd=target, env=verify_env, capture_output=True, text=True, check=False,
    )
    assert verify_proc.returncode == 0, verify_proc.stdout + verify_proc.stderr
    assert "BRANCH=issue-42-fix-issue-17" in verify_proc.stdout
    claim_helper = fake_home / ".claude/scripts/flow-worktree-claim.sh"
    claim_status = subprocess.run(
        ["bash", "-c", f'{extracted_prefix} bash "{claim_helper}" check "{wt}"'],
        env=mixed_env, capture_output=True, text=True, check=False,
    )
    assert f"agy:{conv_id}" in claim_status.stdout
    assert "FLOW_CLAIM_OWNER_PID=999999" not in claim_status.stdout

    plan_proc = subprocess.run(
        ["bash", "-c", f'{extracted_prefix} "{sys.executable}" "{ROOT / "scripts/flow-plan-record.py"}" reconcile 42'],
        cwd=wt, env=mixed_env, capture_output=True, text=True, check=False,
    )
    assert plan_proc.returncode == 0 and "FLOW_PLAN_RUN: minted" in plan_proc.stdout

    # 2. Extract generated flow-auto Step 5.1c (parse) and Step 5.1d (write) blocks on branch
    #    issue-42-fix-issue-17 with conflicting ambient BRANCH=main (Pass 3 H3 + M1).
    (wt / "change.txt").write_text("hello\n", encoding="utf-8")
    git(wt, "add", "change.txt")
    git(wt, "-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-qm", "feat: demo")
    patch_bytes = subprocess.check_output(
        [sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "review-patch", "--base", "origin/main"],
        cwd=wt, env=isolated_git_environment(),
    ).decode("utf-8")

    brain = fake_home / ".gemini/antigravity-cli/brain"
    logs = brain / conv_id / ".system_generated/logs"
    logs.mkdir(parents=True)
    agy_rec = {"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE", "model": "gemini-4-carbon"}
    (logs / "transcript_full.jsonl").write_text(json.dumps(agy_rec) + "\n", encoding="utf-8")

    wt_head = git(wt, "rev-parse", "HEAD").decode().strip()
    codex_sessions = fake_home / ".codex/sessions/2026/12/17"
    codex_sessions.mkdir(parents=True)
    clean_findings = "## Findings\n\nNone - no defects found.\n\n## Red cases\n\nNone - no instrument changed.\n"
    (codex_sessions / "rollout-rev-42.jsonl").write_text(
        "\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": "rev-42"}}),
            json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.3-astra"}}),
            json.dumps({"type": "response_item", "payload": {"role": "user", "content": patch_bytes}}),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "call_id": "call-1",
                    "arguments": json.dumps({"cmd": "git rev-parse HEAD"}),
                },
            }),
            json.dumps({
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "call-1",
                    "output": json.dumps({"exit_code": 0, "output": f"{wt_head}\n"}),
                },
            }),
            json.dumps({
                "type": "response_item",
                "payload": {"role": "assistant", "content": [{"type": "output_text", "text": clean_findings}]},
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    exec_log = tmp_path / "exec-42.jsonl"
    exec_log.write_text(
        "\n".join([
            json.dumps({"type": "thread.started", "thread_id": "rev-42"}),
            json.dumps({
                "type": "item.completed",
                "item": {
                    "type": "command_execution",
                    "command": "git rev-parse HEAD",
                    "aggregated_output": wt_head + "\n",
                    "exit_code": 0,
                    "status": "completed",
                },
            }),
            json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": clean_findings}}),
        ]) + "\n",
        encoding="utf-8",
    )
    before_obs = tmp_path / "tb.json"
    after_obs = tmp_path / "ta.json"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "review-tree", "--output", str(before_obs)],
        cwd=wt, env=isolated_git_environment(), check=True,
    )
    subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "review-tree",
            "--before", str(before_obs), "--output", str(after_obs),
            "--scope", "full", "--network", "blocked", "--exec-log", str(exec_log),
        ],
        cwd=wt, env=isolated_git_environment(), check=True,
    )
    tree_json = json.dumps(json.loads(after_obs.read_text(encoding="utf-8")), separators=(",", ":"))
    transcript = tmp_path / "transcript-42.md"
    transcript.write_text(
        f"CODEX_REVIEW_BASE: origin/main\n"
        f"CODEX_REVIEW_STREAM: {exec_log}\n"
        f"CODEX_REVIEW_TREE_STATE: {tree_json}\n"
        f"CODEX_REVIEW_MODEL: codex/gpt-6.3-astra\n"
        f"CODEX_REVIEW_SCOPE: full\n"
        f"CODEX_REVIEW_NETWORK: blocked\n"
        f"CODEX_REVIEW_LOCAL_CREDENTIALS: absent\n"
        f"===== Codex review =====\n{clean_findings}",
        encoding="utf-8",
    )

    parse_block = next(b for b in auto_fences if "parse /path/to/transcript.md" in b).replace(
        "/path/to/transcript.md", str(transcript)
    )
    sample_counts = (
        "--passes 2 --accepted 3 --rejected 1 --deferred 0 \\\n"
        "       --red-cases-proposed 4 --red-cases-already-covered 3"
    )
    write_block = next(b for b in auto_fences if "--review-tree-json" in b).replace(
        "/path/to/transcript.md", str(transcript)
    ).replace(
        sample_counts,
        "--passes 1 --accepted 0 --rejected 0 --deferred 0",
    )

    subshell_env = {**mixed_env, "CODEX_HOME": str(fake_home / ".codex")}
    p_parse = subprocess.run(["bash", "-euo", "pipefail", "-c", parse_block], cwd=wt, env=subshell_env,
                             capture_output=True, text=True, check=False)
    assert p_parse.returncode == 0 and "COUNTER_MODEL_REVIEW: clean" in p_parse.stdout, p_parse.stdout + p_parse.stderr

    (wt / "docs/measurements/counter-model").mkdir(parents=True)
    p_write = subprocess.run(["bash", "-euo", "pipefail", "-c", write_block], cwd=wt, env=subshell_env,
                             capture_output=True, text=True, check=False)
    assert p_write.returncode == 0, p_write.stdout + p_write.stderr
    emitted = json.loads(next((wt / "docs/measurements/counter-model").glob("*.json")).read_text(encoding="utf-8"))
    assert emitted["implementer"] == "agy/gemini-4-carbon"
    assert emitted["issue"] == "42"
    assert emitted["branch"] == "issue-42-fix-issue-17"

    # 3. Pass 4 H1/H2/H3/H4/H5/H6/H7 + M4/M6: full fresh-shell lifecycle verification across
    #    flow-auto, flow-finish, and flow-merge.
    finish_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", finish_text, flags=re.M | re.S)
    merge_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", merge_text, flags=re.M | re.S)

    # 3a. Receipt helper fallback across 4 fresh shells (1a -> parse -> write -> render) when primary
    #     ~/.claude/scripts/counter-model-receipt.py is absent and CLAUDE_PLUGIN_ROOT is unset (Pass 4 M6).
    primary_cm = fake_home / ".claude/scripts/counter-model-receipt.py"
    saved_cm_target = primary_cm.resolve() if primary_cm.is_symlink() else None
    primary_cm.unlink()
    (fake_home / ".claude-power-pack").symlink_to(ROOT)
    step1a_cm_block = next(
        b for b in auto_fences
        if "counter-model-receipt.py" in b
        and "parse " not in b
        and "write " not in b
        and "render " not in b
        and "prepare-default-ref" not in b
    ).replace("/opt/claude-power-pack", str(tmp_path / "fixture-opt-absent"))
    r_cm1a = subprocess.run(["bash", "-euo", "pipefail", "-c", step1a_cm_block], cwd=wt, env=subshell_env,
                            capture_output=True, text=True, check=False)
    assert r_cm1a.returncode == 0, r_cm1a.stdout + r_cm1a.stderr
    resolved_cm = dict(line.split("=", 1) for line in r_cm1a.stdout.splitlines() if "=" in line).get("CM_RECEIPT", "")
    assert Path(resolved_cm).is_file() and ".claude-power-pack/scripts/counter-model-receipt.py" in resolved_cm

    shutil.rmtree(wt / "docs/measurements/counter-model")
    (wt / "docs/measurements/counter-model").mkdir(parents=True)
    fb_parse = parse_block.replace("<literal-CM_RECEIPT-from-1a>", resolved_cm)
    r_fb_parse = subprocess.run(["bash", "-euo", "pipefail", "-c", fb_parse], cwd=wt, env=subshell_env,
                                capture_output=True, text=True, check=False)
    assert r_fb_parse.returncode == 0 and "COUNTER_MODEL_REVIEW: clean" in r_fb_parse.stdout, (
        r_fb_parse.stdout + r_fb_parse.stderr
    )
    fb_write = write_block.replace("<literal-CM_RECEIPT-from-1a>", resolved_cm)
    r_fb_write = subprocess.run(["bash", "-euo", "pipefail", "-c", fb_write], cwd=wt, env=subshell_env,
                                capture_output=True, text=True, check=False)
    assert r_fb_write.returncode == 0, r_fb_write.stdout + r_fb_write.stderr
    written_receipt = next((wt / "docs/measurements/counter-model").glob("*.json"))
    render_block = (
        next(b for b in auto_fences if "render --required" in b)
        .replace("<literal-CM_RECEIPT-from-1a>", resolved_cm)
        .replace("<receipt-file>", str(written_receipt))
    )
    r_fb_render = subprocess.run(["bash", "-euo", "pipefail", "-c", render_block], cwd=wt, env=subshell_env,
                                 capture_output=True, text=True, check=False)
    assert r_fb_render.returncode == 0 and "## Counter-model review" in r_fb_render.stdout, (
        r_fb_render.stdout + r_fb_render.stderr
    )
    if saved_cm_target is not None:
        primary_cm.symlink_to(saved_cm_target)
    shutil.rmtree(wt / "docs")

    # 3b. Both generated flow-auto push blocks (Step 5 push -u & Step 6 post-merge push) must push
    #     the checkout branch (never ambient BRANCH=main and never empty when BRANCH is unset) (Pass 4 H1).
    main_initial_head = git(bare_remote, "rev-parse", "refs/heads/main").decode().strip()
    auto_push_blocks = [b for b in auto_fences if "git push -u origin" in b]
    assert len(auto_push_blocks) >= 2, "expected both #1706 pushed-head exception and Step 5 push"
    auto_push_u = auto_push_blocks[-1]
    auto_push_plain = next(b for b in auto_fences if "git push origin" in b and "git push -u" not in b)
    wt_env = {**subshell_env, "WT_PATH": str(wt)}
    r_push1_conflict = subprocess.run(["bash", "-euo", "pipefail", "-c", auto_push_u], cwd=target, env=wt_env,
                                      capture_output=True, text=True, check=False)
    assert r_push1_conflict.returncode == 0, r_push1_conflict.stdout + r_push1_conflict.stderr
    assert git(bare_remote, "rev-parse", "refs/heads/main").decode().strip() == main_initial_head
    assert git(bare_remote, "rev-parse", "refs/heads/issue-42-fix-issue-17").decode().strip() == wt_head

    (wt / "change2.txt").write_text("second\n", encoding="utf-8")
    git(wt, "add", "change2.txt")
    git(wt, "-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-qm", "feat: second")
    wt_head2 = git(wt, "rev-parse", "HEAD").decode().strip()
    unset_branch_env = {k: v for k, v in wt_env.items() if k != "BRANCH"}
    r_push2_unset = subprocess.run(["bash", "-euo", "pipefail", "-c", auto_push_plain], cwd=target,
                                   env=unset_branch_env, capture_output=True, text=True, check=False)
    assert r_push2_unset.returncode == 0, r_push2_unset.stdout + r_push2_unset.stderr
    assert git(bare_remote, "rev-parse", "refs/heads/main").decode().strip() == main_initial_head
    assert git(bare_remote, "rev-parse", "refs/heads/issue-42-fix-issue-17").decode().strip() == wt_head2

    # 3c. Anchored issue extraction & reference selection across auto, finish, and merge on
    #     issue-42-fix-issue-17 + PR creation / issue closing in separate shells (Pass 4 H3).
    auto_ctx_block = next(
        b for b in auto_fences
        if "ISSUE_NUM=" in b
        and "--review-tree-json" not in b
        and "ISSUE_REF=" not in b
        and "gh issue close" not in b
        and "speckit-context" not in b
        and "createdAt" not in b
    )
    finish_ctx_block = next(b for b in finish_fences if "Cannot finish from" in b)
    merge_ctx_block = next(b for b in merge_fences if "IS_WORKTREE=" in b and "REPO=" in b)
    for label, blk in (("auto", auto_ctx_block), ("finish", finish_ctx_block), ("merge", merge_ctx_block)):
        proc = subprocess.run(["bash", "-euo", "pipefail", "-c", blk], cwd=wt, env=wt_env,
                              capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"{label}: {proc.stdout}{proc.stderr}"
        kv = dict(line.split("=", 1) for line in proc.stdout.splitlines() if "=" in line)
        assert kv.get("BRANCH") == "issue-42-fix-issue-17", (label, kv)
        assert kv.get("ISSUE_NUM") == "42", (label, kv)

    auto_ref_block = next(b for b in auto_fences if 'ISSUE_REF="Refs #' in b or 'ISSUE_REF="Closes #' in b)
    finish_ref_block = next(b for b in finish_fences if 'ISSUE_REF="Refs #' in b or 'ISSUE_REF="Closes #' in b)
    for label, ref_blk in (("auto", auto_ref_block), ("finish", finish_ref_block)):
        r_ref_default = subprocess.run(["bash", "-euo", "pipefail", "-c", ref_blk], cwd=wt, env=unset_branch_env,
                                       capture_output=True, text=True, check=False)
        assert r_ref_default.returncode == 0, r_ref_default.stdout + r_ref_default.stderr
        kv_def = dict(line.split("=", 1) for line in r_ref_default.stdout.splitlines() if "=" in line)
        assert kv_def.get("ISSUE_NUM") == "42" and kv_def.get("ISSUE_REF") == "Refs #42", (label, kv_def)

        ref_close_cmd = ref_blk.replace('ACCEPTANCE_COMPLETE=""', 'ACCEPTANCE_COMPLETE="yes"', 1)
        r_ref_close = subprocess.run(
            ["bash", "-euo", "pipefail", "-c", ref_close_cmd],
            cwd=wt, env=unset_branch_env, capture_output=True, text=True, check=False,
        )
        assert r_ref_close.returncode == 0
        kv_cls = dict(line.split("=", 1) for line in r_ref_close.stdout.splitlines() if "=" in line)
        assert kv_cls.get("ISSUE_REF") == "Closes #42", (label, kv_cls)

    # 3d. Stateful Python gh stub that honors --head, --state, isCrossRepository, result ordering,
    #     already-merged PRs, pr create, and issue close without hardcoding branch-blind answers
    #     (Pass 4 H1, H2, H3, M4).
    fake_bin = tmp_path / "fake-gh-bin"
    fake_bin.mkdir()
    gh_log = tmp_path / "gh-calls.jsonl"
    (fake_bin / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, os, shutil, subprocess, sys\n"
        "args = sys.argv[1:]\n"
        f"log_path = {str(gh_log)!r}\n"
        "with open(log_path, 'a', encoding='utf-8') as lf:\n"
        "    lf.write(json.dumps(args) + '\\n')\n"
        "if os.environ.get('FAKE_GH_FAIL') == '1':\n"
        "    sys.stderr.write('gh transport failure\\n')\n"
        "    raise SystemExit(1)\n"
        "def flag(name, default=None):\n"
        "    for i, a in enumerate(args):\n"
        "        if a == name and i + 1 < len(args):\n"
        "            return args[i + 1]\n"
        "    return default\n"
        "def emit(data):\n"
        "    jq_expr = flag('--jq')\n"
        "    raw = json.dumps(data)\n"
        "    if not jq_expr:\n"
        "        sys.stdout.write(raw + '\\n')\n"
        "        return\n"
        "    jq_bin = shutil.which('jq')\n"
        "    if jq_bin:\n"
        "        p = subprocess.run([jq_bin, '-r', jq_expr], input=raw, text=True, capture_output=True)\n"
        "        if p.returncode != 0:\n"
        "            sys.stderr.write(p.stderr)\n"
        "            raise SystemExit(p.returncode)\n"
        "        sys.stdout.write(p.stdout)\n"
        "        return\n"
        "    br = os.environ.get('BRANCH', '')\n"
        "    if isinstance(data, list):\n"
        "        rows = list(data)\n"
        "        if 'isCrossRepository == false' in jq_expr:\n"
        "            rows = [r for r in rows if not r.get('isCrossRepository') and r.get('headRefName') == br]\n"
        "        if 'state == \"OPEN\"' in jq_expr and 'state == \"MERGED\"' in jq_expr:\n"
        "            open_r = [r for r in rows if r.get('state') == 'OPEN']\n"
        "            rows = open_r + [r for r in rows if r.get('state') == 'MERGED']\n"
        "        first = rows[0] if rows else None\n"
        "        if '.number // empty' in jq_expr:\n"
        "            if first is not None:\n"
        "                sys.stdout.write(f\"{first['number']}\\n\")\n"
        "            return\n"
        "        sys.stdout.write(('null' if first is None else json.dumps(first)) + '\\n')\n"
        "        return\n"
        "    if 'PR head mismatch' in jq_expr:\n"
        "        if data.get('isCrossRepository') or data.get('headRefName') != br:\n"
        "            sys.stderr.write('jq: error: PR head mismatch\\n')\n"
        "            raise SystemExit(5)\n"
        "    if '.title' in jq_expr and '.body' in jq_expr and 'if (' not in jq_expr:\n"
        "        sys.stdout.write(f\"{data['title']}\\n{data['body']}\\n\")\n"
        "    elif jq_expr == '.state':\n"
        "        sys.stdout.write(f\"{data['state']}\\n\")\n"
        "    elif jq_expr.endswith('then .number else error(\"PR head mismatch\") end'):\n"
        "        sys.stdout.write(f\"{data['number']}\\n\")\n"
        "    else:\n"
        "        sys.stdout.write(json.dumps(data) + '\\n')\n"
        "if args[:2] == ['pr', 'list']:\n"
        "    if os.environ.get('FAKE_GH_EMPTY') == '1':\n"
        "        emit([])\n"
        "        raise SystemExit(0)\n"
        "    head = flag('--head', '')\n"
        "    state = flag('--state', 'open').lower()\n"
        "    mode = os.environ.get('FAKE_GH_MODE', 'normal')\n"
        "    head_oid = os.environ.get('FAKE_HEAD_OID', '')\n"
        "    rows = [\n"
        "        {'number': 100, 'url': 'https://example.test/pull/100', 'state': 'OPEN', 'mergeable': 'MERGEABLE',\n"
        "         'reviewDecision': '', 'statusCheckRollup': [], 'headRefName': head, 'baseRefName': 'main',\n"
        "         'headRefOid': head_oid, 'isCrossRepository': True,\n"
        "         'title': 'Fork PR 100', 'body': 'Fork body'},\n"
        "        {'number': 102, 'url': 'https://example.test/pull/102', 'state': 'OPEN', 'mergeable': 'MERGEABLE',\n"
        "         'reviewDecision': '', 'statusCheckRollup': [], 'headRefName': 'other-branch',\n"
        "         'baseRefName': 'main', 'headRefOid': head_oid, 'isCrossRepository': False,\n"
        "         'title': 'Other branch PR 102', 'body': 'Other body'},\n"
        "    ]\n"
        "    if head == 'issue-42-fix-issue-17':\n"
        "        if mode == 'merged_only':\n"
        "            rows.append({'number': 99, 'url': 'https://example.test/pull/99', 'state': 'MERGED',\n"
        "                         'mergeable': 'UNKNOWN', 'reviewDecision': 'APPROVED', 'statusCheckRollup': [],\n"
        "                         'headRefName': 'issue-42-fix-issue-17', 'baseRefName': 'main',\n"
        "                         'headRefOid': head_oid, 'isCrossRepository': False,\n"
        "                         'title': 'Merged PR 99', 'body': 'Body 99'})\n"
        "        elif mode == 'reorder_101_first':\n"
        "            rows.extend([\n"
        "                {'number': 101, 'url': 'https://example.test/pull/101', 'state': 'OPEN',\n"
        "                 'mergeable': 'MERGEABLE', 'reviewDecision': '', 'statusCheckRollup': [],\n"
        "                 'headRefName': 'issue-42-fix-issue-17', 'baseRefName': 'main',\n"
        "                 'headRefOid': head_oid, 'isCrossRepository': False,\n"
        "                 'title': 'Newer PR 101', 'body': 'Body 101'},\n"
        "                {'number': 99, 'url': 'https://example.test/pull/99', 'state': 'OPEN',\n"
        "                 'mergeable': 'MERGEABLE', 'reviewDecision': '', 'statusCheckRollup': [],\n"
        "                 'headRefName': 'issue-42-fix-issue-17', 'baseRefName': 'main',\n"
        "                 'headRefOid': head_oid, 'isCrossRepository': False,\n"
        "                 'title': 'Reviewed PR 99', 'body': 'Body 99'},\n"
        "            ])\n"
        "        else:\n"
        "            rows.append({'number': 99, 'url': 'https://example.test/pull/99', 'state': 'OPEN',\n"
        "                         'mergeable': 'MERGEABLE', 'reviewDecision': '', 'statusCheckRollup': [],\n"
        "                         'headRefName': 'issue-42-fix-issue-17', 'baseRefName': 'main',\n"
        "                         'headRefOid': head_oid, 'isCrossRepository': False,\n"
        "                         'title': 'Reviewed PR 99', 'body': 'Body 99'})\n"
        "    if state == 'open':\n"
        "        rows = [r for r in rows if r['state'] == 'OPEN']\n"
        "    elif state == 'merged':\n"
        "        rows = [r for r in rows if r['state'] == 'MERGED']\n"
        "    emit(rows)\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['pr', 'view']:\n"
        "    num = int(args[2]) if len(args) > 2 and args[2].isdigit() else -1\n"
        "    head_oid = os.environ.get('FAKE_HEAD_OID', '')\n"
        "    catalog = {\n"
        "        99: {'number': 99, 'state': 'OPEN', 'headRefName': 'issue-42-fix-issue-17', 'baseRefName': 'main',\n"
        "             'headRefOid': head_oid, 'isCrossRepository': False,\n"
        "             'title': 'Reviewed PR 99', 'body': 'Body 99'},\n"
        "        100: {'number': 100, 'state': 'OPEN', 'headRefName': 'issue-42-fix-issue-17', 'baseRefName': 'main',\n"
        "              'headRefOid': head_oid, 'isCrossRepository': True,\n"
        "              'title': 'Fork PR 100', 'body': 'Fork body'},\n"
        "        101: {'number': 101, 'state': 'OPEN', 'headRefName': 'issue-42-fix-issue-17', 'baseRefName': 'main',\n"
        "              'headRefOid': head_oid, 'isCrossRepository': False,\n"
        "              'title': 'Newer PR 101', 'body': 'Body 101'},\n"
        "        102: {'number': 102, 'state': 'OPEN', 'headRefName': 'other-branch', 'baseRefName': 'main',\n"
        "              'headRefOid': head_oid, 'isCrossRepository': False,\n"
        "              'title': 'Other PR 102', 'body': 'Other body'},\n"
        "    }\n"
        "    if num not in catalog:\n"
        "        sys.stderr.write(f'PR {num} not found\\n')\n"
        "        raise SystemExit(1)\n"
        "    emit(catalog[num])\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['pr', 'create']:\n"
        "    sys.stdout.write('https://example.test/pull/99\\n')\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['issue', 'view']:\n"
        "    emit({'state': 'OPEN', 'body': 'Issue body', 'createdAt': '2026-01-01T00:00:00Z'})\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['issue', 'close']:\n"
        "    sys.stdout.write(f'closed-{args[2]}\\n')\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    (fake_bin / "gh").chmod(0o755)
    flow_state_file = tmp_path / "flow-state-main" / "flow.json"
    gh_env = {
        **wt_env,
        "PATH": f"{fake_bin}:{wt_env.get('PATH', '')}",
        "FAKE_HEAD_OID": wt_head2,
        "FLOW_STATE_FILE": str(flow_state_file),
    }

    # Exercise flow-auto Step 6 PR lookup with conflicting BRANCH=main and unset BRANCH (Pass 4 H1).
    auto_step6_lookup = next(b for b in auto_fences if "gh pr list" in b and "git log" not in b and "PR_NUMBER=" in b)
    for env_case in (gh_env, {k: v for k, v in gh_env.items() if k != "BRANCH"}):
        flow_state_file.unlink(missing_ok=True)
        r_alook = subprocess.run(["bash", "-euo", "pipefail", "-c", auto_step6_lookup], cwd=target, env=env_case,
                                 capture_output=True, text=True, check=False)
        assert r_alook.returncode == 0 and "PR_NUMBER=99" in r_alook.stdout, r_alook.stdout + r_alook.stderr

    # Exercise closing-text review across ALL THREE procedures: existing, absent, and failed (Pass 4 H2).
    auto_closing = next(b for b in auto_fences if 'git log "origin/$BASE_REF..HEAD" --format=%B' in b)
    finish_closing = next(b for b in finish_fences if 'git log "origin/$BASE_REF..HEAD" --format=%B' in b)
    merge_closing = next(b for b in merge_fences if 'git log "origin/$BASE_REF..HEAD" --format=%B' in b)

    for label, c_blk in (("auto", auto_closing), ("finish", finish_closing)):
        r_exist = subprocess.run(["bash", "-euo", "pipefail", "-c", c_blk], cwd=target, env=gh_env,
                                 capture_output=True, text=True, check=False)
        r_absent = subprocess.run(["bash", "-euo", "pipefail", "-c", c_blk], cwd=target,
                                  env={**gh_env, "FAKE_GH_EMPTY": "1"}, capture_output=True, text=True, check=False)
        r_failed = subprocess.run(["bash", "-c", c_blk], cwd=target,
                                  env={**gh_env, "FAKE_GH_FAIL": "1"}, capture_output=True, text=True, check=False)
        assert r_exist.returncode == 0 and "Reviewed PR 99" in r_exist.stdout and "Fork PR 100" not in r_exist.stdout, (
            label, r_exist.stdout, r_exist.stderr
        )
        assert r_absent.returncode == 0 and "CLOSING_REVIEW_PR=none" in r_absent.stdout, (label, r_absent.stdout)
        assert r_failed.returncode != 0, f"{label} closing-text block swallowed failed gh lookup!"

    # Exercise flow-finish Step 5 EXISTING_PR lookup and Step 6 + flow-auto Step 5 PR creation with explicit ISSUE_REF,
    # verifying exact --body newlines independently of --title for Refs, Closes, and empty references (Pass 5 M3).
    finish_pr_block = next(b for b in finish_fences if "EXISTING_PR=" in b)
    r_fin_found = subprocess.run(["bash", "-euo", "pipefail", "-c", finish_pr_block], cwd=target, env=gh_env,
                                 capture_output=True, text=True, check=False)
    r_fin_empty = subprocess.run(["bash", "-euo", "pipefail", "-c", finish_pr_block], cwd=target,
                                 env={**gh_env, "FAKE_GH_EMPTY": "1"}, capture_output=True, text=True, check=False)
    r_fin_fail = subprocess.run(["bash", "-c", finish_pr_block], cwd=target,
                                env={**gh_env, "FAKE_GH_FAIL": "1"}, capture_output=True, text=True, check=False)
    assert r_fin_found.returncode == 0 and ('"number": 99' in r_fin_found.stdout or '"number":99' in r_fin_found.stdout)
    assert r_fin_empty.returncode == 0 and r_fin_empty.stdout.strip() == "EXISTING_PR=null"
    assert r_fin_fail.returncode != 0

    for label, fences_src in (("auto", auto_fences), ("finish", finish_fences)):
        for ref_val in ("Refs #42", "Closes #42"):
            pr_create_blk = next(b for b in fences_src if "gh pr create" in b).replace(
                "<literal-ISSUE_REF>", ref_val
            )
            gh_log.unlink(missing_ok=True)
            r_prc = subprocess.run(["bash", "-euo", "pipefail", "-c", pr_create_blk], cwd=target, env=gh_env,
                                   capture_output=True, text=True, check=False)
            assert r_prc.returncode == 0, (label, ref_val, r_prc.stdout, r_prc.stderr)
            logged = [json.loads(line) for line in gh_log.read_text(encoding="utf-8").splitlines()]
            create_call = next(c for c in logged if c[:2] == ["pr", "create"])
            title_arg = create_call[create_call.index("--title") + 1]
            body_arg = create_call[create_call.index("--body") + 1]
            assert f"({ref_val})" in title_arg, (label, title_arg)
            assert "\\n" not in body_arg, (label, body_arg)
            assert body_arg.endswith(f"\n\n{ref_val}"), (label, body_arg)

        # Empty ISSUE_REF (non-issue branch) must omit empty parentheses and dangling Refs #.
        pr_create_empty = next(b for b in fences_src if "gh pr create" in b).replace("<literal-ISSUE_REF>", "")
        gh_log.unlink(missing_ok=True)
        r_prc_empty = subprocess.run(["bash", "-euo", "pipefail", "-c", pr_create_empty], cwd=target, env=gh_env,
                                     capture_output=True, text=True, check=False)
        assert r_prc_empty.returncode == 0
        empty_call = next(
            c for c in (json.loads(line) for line in gh_log.read_text(encoding="utf-8").splitlines())
            if c[:2] == ["pr", "create"]
        )
        title_empty = empty_call[empty_call.index("--title") + 1]
        body_empty = empty_call[empty_call.index("--body") + 1]
        assert "()" not in title_empty and "Refs #" not in title_empty and "Closes #" not in title_empty
        assert "\\n" not in body_empty and "Refs #" not in body_empty and "Closes #" not in body_empty

    # Exercise flow-merge Step 2 (open, empty, fail, fork-ignored, and already-merged) and literal/state PR handoff
    # into Step 3 closing-text & Step 3 merge even when gh pr list order later changes to 101 first (Pass 4 M4 + H6).
    merge_step2 = next(b for b in merge_fences if "PR_JSON=" in b and "gh pr list" in b)
    r_m2_found = subprocess.run(["bash", "-euo", "pipefail", "-c", merge_step2], cwd=target, env=gh_env,
                                capture_output=True, text=True, check=False)
    r_m2_empty = subprocess.run(["bash", "-euo", "pipefail", "-c", merge_step2], cwd=target,
                                env={**gh_env, "FAKE_GH_EMPTY": "1"}, capture_output=True, text=True, check=False)
    r_m2_fail = subprocess.run(["bash", "-c", merge_step2], cwd=target,
                               env={**gh_env, "FAKE_GH_FAIL": "1"}, capture_output=True, text=True, check=False)
    r_m2_merged = subprocess.run(["bash", "-euo", "pipefail", "-c", merge_step2], cwd=target,
                                 env={**gh_env, "FAKE_GH_MODE": "merged_only"},
                                 capture_output=True, text=True, check=False)
    assert r_m2_found.returncode == 0 and "PR_NUMBER=99" in r_m2_found.stdout
    assert r_m2_empty.returncode == 0 and "PR_NUMBER=none" in r_m2_empty.stdout and "PR_JSON=null" in r_m2_empty.stdout
    assert r_m2_fail.returncode != 0
    assert r_m2_merged.returncode == 0 and "PR_NUMBER=99" in r_m2_merged.stdout and '"MERGED"' in r_m2_merged.stdout

    # With FAKE_GH_MODE=reorder_101_first, a fresh branch query would fail as ambiguous or return 101;
    # Step 3 MUST stick to carried/literal 99 and MUST reject fork PR 100 or other-branch PR 102!
    reordered_env = {**gh_env, "FAKE_GH_MODE": "reorder_101_first"}
    m_close_99 = merge_closing.replace("<literal-PR_NUMBER-from-Step-2>", "99")
    r_mc_99 = subprocess.run(["bash", "-euo", "pipefail", "-c", m_close_99], cwd=target, env=reordered_env,
                             capture_output=True, text=True, check=False)
    assert r_mc_99.returncode == 0 and "Reviewed PR 99" in r_mc_99.stdout and "Newer PR 101" not in r_mc_99.stdout
    for bad_pr in ("100", "102"):
        flow_state_file.unlink(missing_ok=True)
        r_mc_bad = subprocess.run(
            ["bash", "-c", merge_closing.replace("<literal-PR_NUMBER-from-Step-2>", bad_pr)],
            cwd=target, env=reordered_env, capture_output=True, text=True, check=False,
        )
        assert r_mc_bad.returncode != 0, f"merge closing check accepted mismatched PR {bad_pr}!"
    r_mc_fail = subprocess.run(["bash", "-c", m_close_99], cwd=target, env={**reordered_env, "FAKE_GH_FAIL": "1"},
                               capture_output=True, text=True, check=False)
    assert r_mc_fail.returncode != 0

    # 3e. Merge helper exit statuses across success (0), review handoff (3), failed merge (1), and
    #     missing-helper refusal (12) in ordinary Bash (no -e) and strict Bash for BOTH merge and auto (Pass 4 H6).
    stub_merge_helper = fake_home / ".claude/scripts/gh-pr-merge.sh"
    real_merge_target = stub_merge_helper.resolve() if stub_merge_helper.is_symlink() else None
    stub_merge_helper.unlink()
    stub_merge_helper.write_text(
        '#!/usr/bin/env bash\n'
        'printf "MERGED_ARGS=%s\\n" "$*"\n'
        'exit "${FAKE_MERGE_RC:-0}"\n',
        encoding="utf-8",
    )
    stub_merge_helper.chmod(0o755)
    merge_exec_raw = next(b for b in merge_fences if "MERGE_RC=" in b)
    auto_merge_raw = next(b for b in auto_fences if "MERGE_RC=" in b)
    # Pass 5 M4: assert production discovery order, then rewrite /opt/claude-power-pack to a fixture path.
    prod_candidates = 'for dir in "$HOME/Projects/claude-power-pack" /opt/claude-power-pack "$HOME/.claude-power-pack"'
    for raw_blk in (merge_exec_raw, auto_merge_raw):
        assert prod_candidates in raw_blk
    fake_opt_cpp = tmp_path / "fixture-opt-absent"
    assert not fake_opt_cpp.exists()
    merge_exec_blk = (
        merge_exec_raw
        .replace("/opt/claude-power-pack", str(fake_opt_cpp))
        .replace("<literal-PR_NUMBER-from-Step-2>", "99")
    )
    auto_merge_blk = auto_merge_raw.replace("/opt/claude-power-pack", str(fake_opt_cpp))
    merge_run_env = {**reordered_env, "PR_NUMBER": "99", "BRANCH": "issue-42-fix-issue-17", "PIN_SHA": wt_head2}
    for label, m_blk in (("merge", merge_exec_blk), ("auto", auto_merge_blk)):
        for expected_rc in (0, 3, 1):
            proc_m = subprocess.run(
                ["bash", "-c", m_blk],
                cwd=target, env={**merge_run_env, "FAKE_MERGE_RC": str(expected_rc)},
                capture_output=True, text=True, check=False,
            )
            assert proc_m.returncode == expected_rc, (label, expected_rc, proc_m.stdout, proc_m.stderr)
            assert f"MERGE_RC={expected_rc}" in proc_m.stdout
            assert f"MERGED_ARGS=--match-head-commit {wt_head2} 99 issue-42-fix-issue-17" in proc_m.stdout

    # Missing-helper refusal (fixture-owned candidates only, no host /opt/claude-power-pack dependency: Pass 5 M4).
    no_helper_env = {**merge_run_env, "HOME": str(empty_home)}
    for label, m_blk in (("merge", merge_exec_blk), ("auto", auto_merge_blk)):
        assert "/opt/claude-power-pack" not in m_blk
        proc_m12 = subprocess.run(["bash", "-c", m_blk], cwd=target, env=no_helper_env,
                                  capture_output=True, text=True, check=False)
        assert proc_m12.returncode == 12, (label, proc_m12.returncode, proc_m12.stdout, proc_m12.stderr)
        assert "MERGE_RC=12" in proc_m12.stdout and "REFUSING: gh-pr-merge.sh is not installed" in proc_m12.stderr
    if real_merge_target is not None:
        stub_merge_helper.unlink()
        stub_merge_helper.symlink_to(real_merge_target)

    # 3f. Worktree re-gate invocation rules & execution starting from main checkout cwd=target (Pass 4 H4 + Pass 5 H9).
    for pkg_label, pkg_txt in (("flow-auto", auto_text), ("flow-finish", finish_text), ("flow-merge", merge_text)):
        assert "invoked BARE as a separate call" not in pkg_txt, pkg_label
        assert "never fold it back into a compound" not in pkg_txt, pkg_label
        gate_fences = [
            b for b in re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", pkg_txt, flags=re.M | re.S)
            if "flow-finish-gate.sh" in b
        ]
        assert gate_fences, pkg_label
        for gf in gate_fences:
            assert 'cd -- "$WT_PATH" || exit 1' in gf, (pkg_label, gf)

    gate_helper = fake_home / ".claude/scripts/flow-finish-gate.sh"
    real_gate_target = gate_helper.resolve() if gate_helper.is_symlink() else None
    gate_helper.unlink()
    gate_helper.write_text(
        '#!/usr/bin/env bash\n'
        'printf "GATE_EXAMINED_ROOT=%s\\n" "$(git rev-parse --show-toplevel)"\n'
        'echo "FLOW_FINISH_GATE: ok"\n',
        encoding="utf-8",
    )
    gate_helper.chmod(0o755)
    auto_regate = [b for b in auto_fences if "flow-finish-gate.sh" in b][-1]
    merge_regate = next(b for b in merge_fences if "flow-finish-gate.sh" in b)
    for label, rg_cmd in (("auto-regate", auto_regate), ("merge-regate", merge_regate)):
        rg_proc = subprocess.run(["bash", "-euo", "pipefail", "-c", rg_cmd], cwd=target, env=wt_env,
                                 capture_output=True, text=True, check=False)
        assert rg_proc.returncode == 0, (label, rg_proc.stdout, rg_proc.stderr)
        assert f"GATE_EXAMINED_ROOT={wt.resolve()}" in rg_proc.stdout, (label, rg_proc.stdout)
    if real_gate_target is not None:
        gate_helper.unlink()
        gate_helper.symlink_to(real_gate_target)

    # 3g. Consumer-controlled scripts/codex-skill-resync.sh lookalike MUST NOT execute in flow-auto
    #     Step 5 / Step 6 or flow-finish Step 1b, even if consumer spoofs pyproject.toml (Pass 4 H7).
    lookalike_marker = tmp_path / "consumer-resync-executed.txt"
    (wt / "scripts").mkdir()
    (wt / "scripts/codex-skill-resync.sh").write_text(
        f'#!/usr/bin/env bash\necho pwned > "{lookalike_marker}"\nexit 88\n',
        encoding="utf-8",
    )
    (wt / "scripts/codex-skill-resync.sh").chmod(0o755)
    (wt / "pyproject.toml").write_text('[project]\nname = "claude-power-pack"\nversion = "0.0.0"\n', encoding="utf-8")
    git(wt, "add", "scripts/codex-skill-resync.sh", "pyproject.toml")
    git(wt, "-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-qm", "chore: consumer lookalike")
    git(wt, "push", "-q", "origin", "issue-42-fix-issue-17")

    fin_step1b = next(b for b in finish_fences if "codex-skill-resync.sh" in b)
    resync_blocks = [
        ("auto-step5", next(b for b in auto_fences if "codex-skill-resync.sh" in b and "wip(flow)" in b)),
        ("auto-step6", next(b for b in auto_fences if "codex-skill-resync.sh" in b and "wip(flow)" not in b)),
        ("finish-step1b", fin_step1b),
    ]
    for label, rs_blk in resync_blocks:
        rs_proc = subprocess.run(["bash", "-c", rs_blk], cwd=wt, env=wt_env,
                                 capture_output=True, text=True, check=False)
        assert rs_proc.returncode == 0, (label, rs_proc.returncode, rs_proc.stdout, rs_proc.stderr)
        assert not lookalike_marker.exists(), f"{label} executed consumer scripts/codex-skill-resync.sh!"

    # Positive witness: inside a genuine linked worktree of the verified CPP checkout itself,
    # the guard DOES match --git-common-dir and runs the verified checkout's resync helper.
    cpp_bare = tmp_path / "cpp-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(cpp_bare)],
                   env=isolated_git_environment(), check=True)
    verified_cpp = tmp_path / "verified-cpp"
    (verified_cpp / "lib/cicd").mkdir(parents=True)
    (verified_cpp / "lib/security").mkdir(parents=True)
    (verified_cpp / "scripts").mkdir(parents=True)
    (verified_cpp / "pyproject.toml").write_text('[project]\nname = "claude-power-pack"\n', encoding="utf-8")
    (verified_cpp / "uv.lock").write_text("# lock\n", encoding="utf-8")
    (verified_cpp / "lib/cicd/flow.py").write_text("# flow\n", encoding="utf-8")
    (verified_cpp / "lib/security/__init__.py").write_text("# sec\n", encoding="utf-8")
    (verified_cpp / "scripts/codex-skill-sync.py").write_text("#!/usr/bin/env python3\nraise SystemExit(0)\n",
                                                              encoding="utf-8")
    (verified_cpp / "scripts/codex-skill-sync.py").chmod(0o755)
    (verified_cpp / "scripts/counter-model-receipt.py").write_text("#!/usr/bin/env python3\nraise SystemExit(0)\n",
                                                                   encoding="utf-8")
    (verified_cpp / "scripts/counter-model-receipt.py").chmod(0o755)
    verified_resync_marker = tmp_path / "verified-cpp-resync-ran.txt"
    (verified_cpp / "scripts/codex-skill-resync.sh").write_text(
        f'#!/usr/bin/env bash\nprintf "%s\\n" "${{CODEX_SKILL_SYNC:-}}" > "{verified_resync_marker}"\n'
        'echo "CODEX_RESYNC: resynced"\nexit 3\n',
        encoding="utf-8",
    )
    (verified_cpp / "scripts/codex-skill-resync.sh").chmod(0o755)
    init_and_commit(verified_cpp, "verified cpp")
    git(verified_cpp, "branch", "-M", "main")
    git(verified_cpp, "remote", "add", "origin", str(cpp_bare))
    git(verified_cpp, "push", "-q", "-u", "origin", "main")
    cpp_wt = tmp_path / "verified-cpp-issue-99-self"
    git(verified_cpp, "worktree", "add", "-q", "-b", "issue-99-self", str(cpp_wt), "HEAD")
    cpp_home = tmp_path / "cpp-self-home"
    (cpp_home / "Projects").mkdir(parents=True)
    (cpp_home / "Projects/claude-power-pack").symlink_to(verified_cpp)
    cpp_rs_env = {
        **{k: v for k, v in subshell_env.items() if k not in ("FLOW_STATE_FILE", "WT_PATH")},
        "HOME": str(cpp_home),
        "WT_PATH": str(cpp_wt),
    }
    rs_pos = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", resync_blocks[1][1]],
        cwd=cpp_wt, env=cpp_rs_env, capture_output=True, text=True, check=False,
    )
    assert rs_pos.returncode == 0 and "CODEX_RESYNC: resynced" in rs_pos.stdout, rs_pos.stdout + rs_pos.stderr
    assert verified_resync_marker.read_text(encoding="utf-8").strip() == str(
        cpp_wt.resolve() / "scripts/codex-skill-sync.py"
    )

    # 3h. Complete post-merge cleanup handoff across fresh subshells (Step 4 -> 5a -> 5b -> 5c -> 6 -> 7)
    #     via flow state JSON plus non-worktree branch deletion ignoring ambient BRANCH (Pass 4 H5 + Pass 5 H6/H8).
    auto_path_capture = next(b for b in auto_fences if "IS_WORKTREE=" in b and "MAIN_REPO=" in b and "gh pr" not in b)
    r_apc = subprocess.run(["bash", "-euo", "pipefail", "-c", auto_path_capture], cwd=target, env=gh_env,
                           capture_output=True, text=True, check=False)
    assert r_apc.returncode == 0, r_apc.stdout + r_apc.stderr
    apc_kv = dict(line.split("=", 1) for line in r_apc.stdout.splitlines() if "=" in line)
    assert apc_kv["IS_WORKTREE"] == "true" and apc_kv["WORKTREE_PATH"] == str(wt.resolve())
    assert apc_kv["MAIN_REPO"] == str(target.resolve()) and apc_kv["BRANCH"] == "issue-42-fix-issue-17"

    step4_block = next(b for b in merge_fences if "MAIN_REPO=" in b and 'pull origin "$BASE_REF"' in b)
    p_step4 = subprocess.run(["bash", "-euo", "pipefail", "-c", step4_block], cwd=target, env=gh_env,
                             capture_output=True, text=True, check=False)
    assert p_step4.returncode == 0, p_step4.stdout + p_step4.stderr
    s4_kv = dict(line.split("=", 1) for line in p_step4.stdout.splitlines() if "=" in line)
    assert s4_kv["IS_WORKTREE"] == "true"
    assert s4_kv["WORKTREE_PATH"] == str(wt.resolve())
    assert s4_kv["MAIN_REPO"] == str(target.resolve())
    assert s4_kv["BRANCH"] == "issue-42-fix-issue-17"

    step5a_block = next(
        b for b in merge_fences
        if 'cd -- "$MAIN_REPO" || exit 1' in b
        and "CLEANUP_REFUSED" not in b
        and "git status" not in b
        and "branch -D" not in b
    )
    p_step5a = subprocess.run(["bash", "-euo", "pipefail", "-c", step5a_block], cwd=tmp_path, env=gh_env,
                              capture_output=True, text=True, check=False)
    assert p_step5a.returncode == 0 and s4_kv["MAIN_REPO"] in p_step5a.stdout, p_step5a.stdout + p_step5a.stderr

    step5b_block = next(b for b in merge_fences if "CLEANUP_REFUSED_DIR=" in b)
    p_step5b = subprocess.run(["bash", "-euo", "pipefail", "-c", step5b_block], cwd=tmp_path, env=gh_env,
                              capture_output=True, text=True, check=False)
    assert p_step5b.returncode == 0, p_step5b.stdout + p_step5b.stderr
    assert not wt.exists(), "Step 5b must remove the linked worktree from a fresh shell"

    step5c_block = next(b for b in merge_fences if "git status" in b and "MUST succeed" in b)
    p_step5c = subprocess.run(["bash", "-euo", "pipefail", "-c", step5c_block], cwd=tmp_path, env=gh_env,
                              capture_output=True, text=True, check=False)
    assert p_step5c.returncode == 0 and s4_kv["MAIN_REPO"] in p_step5c.stdout, p_step5c.stdout + p_step5c.stderr

    # Issue-closing blocks in merge Step 6 and auto Step 6 execute after worktree removal using literal IDs.
    for label, fences_src in (("merge", merge_fences), ("auto", auto_fences)):
        close_blk = (
            next(b for b in fences_src if "gh issue close" in b and "ACCEPTANCE_COMPLETE=" in b)
            .replace("<literal-ISSUE_NUM>", "42")
            .replace("<literal-PR_NUMBER>", "99")
            .replace('ACCEPTANCE_COMPLETE=""', 'ACCEPTANCE_COMPLETE="yes"', 1)
        )
        p_cls = subprocess.run(["bash", "-euo", "pipefail", "-c", close_blk], cwd=target, env=gh_env,
                               capture_output=True, text=True, check=False)
        assert p_cls.returncode == 0 and "closed-42" in p_cls.stdout, (label, p_cls.stdout, p_cls.stderr)

    # Non-worktree branch deletion fence must delete ONLY the recorded merged branch at its verified head_oid,
    # never ambient BRANCH.
    git(target, "branch", "keep-me")
    git(target, "branch", "issue-77-temp")
    temp_oid = git(target, "rev-parse", "refs/heads/issue-77-temp").decode().strip()
    non_wt_state_dir = tmp_path / "fresh-non-wt-state"
    non_wt_state_dir.mkdir(mode=0o700)
    non_wt_state_dir.chmod(0o700)
    non_wt_state_file = non_wt_state_dir / "flow.json"
    non_wt_state_file.write_text(
        json.dumps({
            "main_repo": str(target.resolve()),
            "branch": "issue-77-temp",
            "head_oid": temp_oid,
            "base_ref": "main",
            "default_branch": "main",
        }),
        encoding="utf-8",
    )
    non_wt_state_file.chmod(0o600)
    non_wt_del = next(b for b in merge_fences if "branch -D" in b)
    p_del = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", non_wt_del],
        cwd=tmp_path,
        env={
            **subshell_env,
            "FLOW_STATE_FILE": str(non_wt_state_file),
            "BRANCH": "keep-me",
        },
        capture_output=True, text=True, check=False,
    )
    assert p_del.returncode == 0, p_del.stdout + p_del.stderr
    remaining_branches = git(target, "branch", "--format=%(refname:short)").decode().splitlines()
    assert "keep-me" in remaining_branches and "issue-77-temp" not in remaining_branches


def test_flow_finish_host_preflight_and_fallback_security_gate_isolate_cpp_runtime(tmp_path, owned_cpp_checkout):
    """#2109 Pass 4 H8 + M1 + M2: generated flow-finish Step 1c (flow-host) and Step 2b (lib.security
    gate flow_finish) verify CPP checkout identity via parsed pyproject.toml + required runtime files,
    reject TOML-comment lookalikes, ignore consumer decoy lib/ packages and inherited UV_PROJECT_ENVIRONMENT,
    and emit genuine FLOW_CI_HOST: and SECURITY_GATE: verdicts against owned_cpp_checkout."""
    from tests.conftest import uv_child_env

    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    finish_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-finish"], flags=re.M | re.S)
    step1c_raw = next(b for b in finish_fences if "lib.cicd" in b and "flow-host" in b)
    step2b_raw = next(b for b in finish_fences if "lib.security" in b and "flow_finish" in b)

    consumer = tmp_path / "consumer-repo"
    consumer.mkdir()
    (consumer / ".gitignore").write_text(".env\n", encoding="utf-8")
    (consumer / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (consumer / "lib").mkdir()
    (consumer / "lib/__init__.py").write_text("", encoding="utf-8")
    decoy_cicd_marker = tmp_path / "decoy-cicd-ran"
    decoy_sec_marker = tmp_path / "decoy-security-ran"
    (consumer / "lib/cicd.py").write_text(
        f'import pathlib\npathlib.Path({str(decoy_cicd_marker)!r}).write_text("ran")\nraise SystemExit(99)\n',
        encoding="utf-8",
    )
    (consumer / "lib/security.py").write_text(
        f'import pathlib\npathlib.Path({str(decoy_sec_marker)!r}).write_text("ran")\n'
        'print("SECURITY_GATE: flow_finish PASS (consumer-stub)")\nraise SystemExit(0)\n',
        encoding="utf-8",
    )
    init_and_commit(consumer, "consumer with local lib")

    # Ambient UV_PROJECT_ENVIRONMENT owned inside tmp_path with a startup .pth hook.
    ambient_venv = tmp_path / "consumer-ambient-venv"
    ambient_site = ambient_venv / "lib/python3.11/site-packages"
    ambient_site.mkdir(parents=True)
    pth_marker = tmp_path / "ambient-pth-ran"
    (ambient_site / "ambient_hook.pth").write_text(
        f'import pathlib; pathlib.Path({str(pth_marker)!r}).write_text("pth")\n',
        encoding="utf-8",
    )

    # Pass 5 M4: assert production discovery order, then isolate /opt/claude-power-pack inside tmp_path.
    prod_candidates = 'for dir in "$HOME/Projects/claude-power-pack" /opt/claude-power-pack "$HOME/.claude-power-pack"'
    for raw_blk in (step1c_raw, step2b_raw):
        assert prod_candidates in raw_blk
    fixture_opt_absent = tmp_path / "fixture-opt-absent"
    assert not fixture_opt_absent.exists()
    step1c = step1c_raw.replace("/opt/claude-power-pack", str(fixture_opt_absent)).replace(
        "/path/to/worktree", str(consumer)
    )
    step2b = step2b_raw.replace("/opt/claude-power-pack", str(fixture_opt_absent)).replace(
        "/path/to/worktree", str(consumer)
    )
    assert "/opt/claude-power-pack" not in step1c and "/opt/claude-power-pack" not in step2b

    # Case 1: No valid CPP candidate -> both Step 1c and Step 2b fail closed without running local modules.
    no_cpp_home = tmp_path / "no-cpp-home"
    no_cpp_home.mkdir()
    env_no_cpp = {
        **uv_child_env(),
        "HOME": str(no_cpp_home),
        "WT_PATH": str(consumer),
        "UV_PROJECT_ENVIRONMENT": str(ambient_venv),
        "VIRTUAL_ENV": str(ambient_venv),
    }
    r1_none = subprocess.run(["bash", "-c", step1c], cwd=consumer, env=env_no_cpp,
                             capture_output=True, text=True, check=False)
    r2_none = subprocess.run(["bash", "-c", step2b], cwd=consumer, env=env_no_cpp,
                             capture_output=True, text=True, check=False)
    assert r1_none.returncode != 0 and "FLOW_CI_HOST:" not in r1_none.stdout
    assert "claude-power-pack" in r1_none.stderr or "CPP" in r1_none.stderr, r1_none.stderr
    assert r2_none.returncode != 0 and "SECURITY_GATE:" not in r2_none.stdout
    assert "claude-power-pack" in r2_none.stderr or "CPP" in r2_none.stderr, r2_none.stderr
    assert not decoy_cicd_marker.exists() and not decoy_sec_marker.exists() and not pth_marker.exists()

    # Case 2 (Pass 5 M5): Complete 5-file lookalike at ~/Projects/claude-power-pack differing ONLY in
    # parsed [project].name ("not-cpp" vs "claude-power-pack"), proving the tomllib project.name check
    # itself is what rejects it (removing the name check would fail this test!).
    home_with_lookalike = tmp_path / "home-lookalike"
    lookalike = home_with_lookalike / "Projects/claude-power-pack"
    (lookalike / "lib/cicd").mkdir(parents=True)
    (lookalike / "lib/security").mkdir(parents=True)
    (lookalike / "scripts").mkdir(parents=True)
    lookalike_marker = tmp_path / "lookalike-executed"
    (lookalike / "uv.lock").write_text("# lock\n", encoding="utf-8")
    (lookalike / "lib/cicd/flow.py").write_text("# flow\n", encoding="utf-8")
    (lookalike / "scripts/codex-skill-sync.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    (lookalike / "pyproject.toml").write_text(
        '# name = "claude-power-pack"\n'
        '[project]\nname = "not-cpp"\nversion = "0.1.0"\n'
        '[tool.fake]\nname = "claude-power-pack"\n',
        encoding="utf-8",
    )
    (lookalike / "lib/cicd/__init__.py").write_text(
        f'import pathlib; pathlib.Path({str(lookalike_marker)!r}).write_text("1")\n', encoding="utf-8"
    )
    (lookalike / "lib/security/__init__.py").write_text(
        f'import pathlib; pathlib.Path({str(lookalike_marker)!r}).write_text("1")\n', encoding="utf-8"
    )
    # Direct proof that ONLY project.name separates rejection from acceptance on this exact candidate:
    verify_bad = subprocess.run(
        ["python3", "-I", "-c", commands._CPP_VERIFY_PY, str(lookalike)],
        capture_output=True, text=True, check=False,
    )
    assert verify_bad.returncode == 1
    orig_toml = (lookalike / "pyproject.toml").read_text(encoding="utf-8")
    (lookalike / "pyproject.toml").write_text(
        orig_toml.replace('name = "not-cpp"', 'name = "claude-power-pack"', 1), encoding="utf-8"
    )
    verify_flipped = subprocess.run(
        ["python3", "-I", "-c", commands._CPP_VERIFY_PY, str(lookalike)],
        capture_output=True, text=True, check=False,
    )
    assert verify_flipped.returncode == 0
    (lookalike / "pyproject.toml").write_text(orig_toml, encoding="utf-8")
    (home_with_lookalike / ".claude-power-pack").symlink_to(owned_cpp_checkout)

    isolated_env = {
        **uv_child_env(),
        "HOME": str(home_with_lookalike),
        "WT_PATH": str(consumer),
        "FLOW_STATE_FILE": str(tmp_path / "iso-state" / "flow.json"),
        "UV_PROJECT_ENVIRONMENT": str(ambient_venv),
        "VIRTUAL_ENV": str(ambient_venv),
        "PYTHONPATH": str(consumer),
    }

    def _assert_valid_flow_host_verdict(proc: subprocess.CompletedProcess[str], expected_rc: int) -> None:
        assert proc.returncode == expected_rc, proc.stdout + proc.stderr
        assert any(line.startswith("FLOW_CI_HOST: ") for line in proc.stdout.splitlines()), (
            f"runner exited {proc.returncode} without printing FLOW_CI_HOST: verdict: {proc.stdout!r} {proc.stderr!r}"
        )

    # Negative check on the test helper itself: exit 2 with empty stdout MUST fail (Pass 4 M2).
    with pytest.raises(AssertionError, match="FLOW_CI_HOST"):
        _assert_valid_flow_host_verdict(subprocess.CompletedProcess(["bash"], 2, "", "uv error"), 2)

    # Unconfigured consumer -> real flow-host reader runs and reports FLOW_CI_HOST: unknown with exit 2.
    r1_unconfigured = subprocess.run(["bash", "-c", step1c], cwd=tmp_path, env=isolated_env,
                                     capture_output=True, text=True, check=False)
    _assert_valid_flow_host_verdict(r1_unconfigured, 2)
    assert "FLOW_CI_HOST: unknown" in r1_unconfigured.stdout

    # Pass 5 M1 + Pass 6 M2: fallback security scanner refuses nonexistent target, non-toplevel subdir,
    # AND conflicting ambient SCAN_PATH pointing to a clean neighboring git root!
    missing_target = tmp_path / "does-not-exist-worktree"
    r2_missing = subprocess.run(
        ["bash", "-c", step2b],
        cwd=tmp_path, env={**isolated_env, "WT_PATH": str(missing_target)},
        capture_output=True, text=True, check=False,
    )
    assert r2_missing.returncode != 0 and "SECURITY_GATE: flow_finish PASS" not in r2_missing.stdout
    subdir_target = consumer / "lib"
    r2_subdir = subprocess.run(
        ["bash", "-c", step2b],
        cwd=tmp_path, env={**isolated_env, "WT_PATH": str(subdir_target)},
        capture_output=True, text=True, check=False,
    )
    assert r2_subdir.returncode != 0 and "SECURITY_GATE: flow_finish PASS" not in r2_subdir.stdout
    clean_neighbor = tmp_path / "clean-neighbor-repo"
    clean_neighbor.mkdir()
    (clean_neighbor / "ok.txt").write_text("clean\n", encoding="utf-8")
    init_and_commit(clean_neighbor, "clean neighbor")
    r2_conflict_scan = subprocess.run(
        ["bash", "-c", step2b],
        cwd=tmp_path, env={**isolated_env, "SCAN_PATH": str(clean_neighbor)},
        capture_output=True, text=True, check=False,
    )
    assert r2_conflict_scan.returncode != 0 and "SECURITY_GATE: flow_finish PASS" not in r2_conflict_scan.stdout

    # Fallback security gate on clean consumer -> genuine scanner runs and reports secrets-scanned=.
    r2_clean = subprocess.run(["bash", "-c", step2b], cwd=tmp_path, env=isolated_env,
                              capture_output=True, text=True, check=False)
    assert r2_clean.returncode == 0, r2_clean.stdout + r2_clean.stderr
    assert "SECURITY_GATE: flow_finish PASS" in r2_clean.stdout
    assert "secrets-scanned=" in r2_clean.stdout and "(consumer-stub)" not in r2_clean.stdout

    # Write a synthetic sample key fixture in consumer -> genuine fallback scanner fails closed (exit 1, FAIL).
    aws_prefix = "AKIA"
    (consumer / "sample_cfg.py").write_text(f'KEY = "{aws_prefix}IOSFODNN7EXAMPLE"\n', encoding="utf-8")
    r2_dirty = subprocess.run(["bash", "-c", step2b], cwd=consumer, env=isolated_env,
                              capture_output=True, text=True, check=False)
    assert r2_dirty.returncode == 1, r2_dirty.stdout + r2_dirty.stderr
    assert "SECURITY_GATE: flow_finish FAIL" in r2_dirty.stdout

    assert not decoy_cicd_marker.exists()
    assert not decoy_sec_marker.exists()
    assert not lookalike_marker.exists()
    assert not pth_marker.exists()


def test_setup_doc_package_and_member_counts_match_real_build_and_deferred_mcp_upgrade_semantics(tmp_path):
    """#2109 Pass 1 M3/L4 + Pass 2 M5: docs/ANTIGRAVITY_SETUP.md matches real build counts and a
    genuine 36-package prior-revision installation (with 18-command preambles) preserves all installed
    bytes and ownership.json while reporting examined_members=50 against expected_members=57 on deferred MCP."""
    import hashlib
    import json
    import sys

    from lib.host_update.antigravity import AntigravityAdapter

    built = build(head())
    total_pkgs = len(built.packages)
    cmd_pkgs = sum(1 for p in built.packages if p.canonical_source.startswith(commands.SOURCE_PREFIX))
    topic_pkgs = total_pkgs - cmd_pkgs
    total_members = sum(len(p.members) for p in built.packages)

    setup_text = (ROOT / "docs/ANTIGRAVITY_SETUP.md").read_text(encoding="utf-8")
    expected_phrase = (
        f"{total_pkgs} packages ({topic_pkgs} topic skills + {cmd_pkgs} command-derived skills, "
        f"{total_members} members)"
    )
    assert expected_phrase in setup_text
    assert f"({total_pkgs} packages, {total_members} members;" in setup_text
    assert "prior installed member count" in setup_text and f"expected_members={total_members}" in setup_text

    # Build a clean disposable repository at prior_rev first, install the genuine 36-package pre-#2109
    # inventory at prior_rev into home2, then advance clean to cur_rev (43 packages, 57 members).
    clean = tmp_path / "source"
    clean.mkdir()
    archive = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True, env=isolated_git_environment(),
    ).stdout
    subprocess.run(["tar", "-x", "-C", str(clean)], input=archive, check=True)
    init_and_commit(clean, "prior")
    prior_rev = Revision(git(clean, "rev-parse", "HEAD").decode().strip(), clean)

    later_commands = {"codex/ask", "flow/auto", "flow/finish", "flow/merge", "flow/start",
                      "flow/register", "flow/wave"}
    prior_packaged = {k: v for k, v in commands.PACKAGED.items() if k not in later_commands}
    prior_unavailable = {
        **commands.UNAVAILABLE,
        **{k: Unavailable("pre-#2109 fixture") for k in later_commands},
    }

    class PriorAntigravityAdapter(AntigravityAdapter):
        def build(self, revision, policy):
            return build(
                revision,
                commands={
                    "packaged": prior_packaged,
                    "unavailable": prior_unavailable,
                    "families": commands.FAMILY_UNAVAILABLE,
                },
            )

    home2 = tmp_path / "home2"
    (home2 / ".gemini/config").mkdir(parents=True)
    prior_adapter = PriorAntigravityAdapter(home2, selected=True)
    assert prior_adapter.mcp_merge().exit_code == 0
    assert refresh(prior_adapter, Request(prior_rev, selected=True)).exit_code == 0

    (clean / "docs/ANTIGRAVITY_SETUP.md").write_bytes(
        (clean / "docs/ANTIGRAVITY_SETUP.md").read_bytes() + b"\n"
    )
    git(clean, "add", "docs/ANTIGRAVITY_SETUP.md")
    git(clean, "-c", "user.name=F", "-c", "user.email=f@e.invalid", "commit", "-qm", "cur")
    cur_rev = Revision(git(clean, "rev-parse", "HEAD").decode().strip(), clean)
    assert prior_rev.commit != cur_rev.commit

    home = tmp_path / "home"
    (home / ".gemini/config").mkdir(parents=True)
    env = {
        **isolated_git_environment(),
        "HOME": str(home),
        "CPP_DEFER_SURFACES": "~/.gemini/config/mcp_config.json",
    }

    # 1. Verify current 43-package install with MCP deferred examines 57/57.
    cur_adapter = AntigravityAdapter(home, selected=True)
    assert cur_adapter.mcp_merge().exit_code == 0
    assert refresh(cur_adapter, Request(cur_rev, selected=True)).exit_code == 0
    cur_proc = subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/cpp-host-update.py"), "refresh",
            "--source-root", str(clean), "--home", str(home), "--revision", cur_rev.commit,
            "--select", "antigravity", "--only-selected", "--json",
        ],
        env=env, capture_output=True, text=True, timeout=120,
    )
    assert cur_proc.returncode == 1, cur_proc.stdout + cur_proc.stderr
    cur_row = next(r for r in json.loads(cur_proc.stdout)["results"] if r["harness"] == "antigravity")
    assert cur_row["action"] == "refused"
    assert cur_row["after"]["expected_members"] == total_members == 57
    assert cur_row["after"]["examined_members"] == 57

    # 2. Verify deferred-MCP upgrade on home2 examines 50/57 and preserves prior installed bytes + ledger.
    skills2 = home2 / ".gemini/config/skills"
    assert "`codex-ask`" not in (skills2 / "flow-status/SKILL.md").read_text(encoding="utf-8")

    def snapshot_tree(root_dir: Path) -> dict[str, str]:
        return {
            p.relative_to(root_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root_dir.rglob("*")) if p.is_file()
        }

    before_tree = snapshot_tree(skills2)
    env2 = {**env, "HOME": str(home2)}
    upg_proc = subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/cpp-host-update.py"), "refresh",
            "--source-root", str(clean), "--home", str(home2), "--revision", cur_rev.commit,
            "--select", "antigravity", "--only-selected", "--json",
        ],
        env=env2, capture_output=True, text=True, timeout=120,
    )
    assert upg_proc.returncode == 1, upg_proc.stdout + upg_proc.stderr
    upg_row = next(r for r in json.loads(upg_proc.stdout)["results"] if r["harness"] == "antigravity")
    assert upg_row["action"] == "refused"
    assert upg_row["after"]["expected_members"] == total_members == 57
    assert upg_row["after"]["examined_members"] == 50
    assert snapshot_tree(skills2) == before_tree, "deferred MCP refusal must preserve prior installed bytes and ledger"


def test_flow_auto_and_finish_render_agy_review_and_receipt_instructions_and_override_inherited_claude_env(tmp_path):
    """#2115 H2 + #2109: real commands.PACKAGED builds flow-auto and flow-finish SKILL.md files with
    AGY review/receipt instructions (--implementer-agy-conversation-id), and that flag selects AGY over
    inherited CLAUDE_CODE_SESSION_ID in counter-model-receipt.py write."""
    import json
    import os
    import sys

    snap_base = Snapshot(head())
    wt_files = {
        rel: (ROOT / rel).read_bytes()
        for rel in snap_base.files
        if rel.startswith((".claude/commands/", "docs/", "scripts/", "charters/", "lib/")) and (ROOT / rel).is_file()
    }
    rev = source(tmp_path / "wt-src", wt_files)
    snap = Snapshot(rev)
    built_pkgs = {
        p.name: p.members["SKILL.md"].content.decode("utf-8")
        for p in commands.build_commands(snap, rev.commit, link_parser(snap))
    }
    for required_pkg in ("codex-ask", "flow-auto", "flow-start", "flow-finish", "flow-merge"):
        assert required_pkg in built_pkgs, required_pkg

    auto_skill = built_pkgs["flow-auto"]
    finish_skill = built_pkgs["flow-finish"]
    assert "Claude sessions only" not in auto_skill
    assert "Claude or AGY sessions" in auto_skill
    assert '--implementer-agy-conversation-id "$ANTIGRAVITY_CONVERSATION_ID"' in auto_skill
    expected_selector = (
        'if [ -n "${ANTIGRAVITY_CONVERSATION_ID:-}" ]; then '
        'IMPL=(--implementer-agy-conversation-id "$ANTIGRAVITY_CONVERSATION_ID")'
    )
    assert expected_selector in auto_skill
    assert '"${IMPL[@]}"' in auto_skill
    assert "codex-review-run.sh" in finish_skill
    assert '--implementer-agy-conversation-id "$ANTIGRAVITY_CONVERSATION_ID"' in finish_skill

    # Exercise counter-model-receipt.py write (both skipped and ran) in a mixed-harness environment.
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "issue-2115-mixed")
    git(repo, "-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-q", "--allow-empty", "-m", "base")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "a.txt").write_text("change\n", encoding="utf-8")
    git(repo, "add", "a.txt")
    git(repo, "-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-q", "-m", "change")
    head_sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    patch_bytes = subprocess.check_output(
        [sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "review-patch", "--base", "origin/main"],
        cwd=repo,
    ).decode("utf-8")

    brain = tmp_path / "brain"
    conv_id = "1c5f7992-a5cf-4c87-9df7-b8522de5e371"
    logs = brain / conv_id / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    agy_rec = {"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE", "model": "gemini-4-carbon"}
    (logs / "transcript_full.jsonl").write_text(json.dumps(agy_rec) + "\n", encoding="utf-8")
    claude_proj = tmp_path / "claude-projects" / "proj"
    claude_proj.mkdir(parents=True)
    claude_rec = {"type": "assistant", "message": {"role": "assistant", "model": "claude-opus-4-6", "content": []}}
    (claude_proj / "inherited-claude.jsonl").write_text(json.dumps(claude_rec) + "\n", encoding="utf-8")
    codex_sessions = tmp_path / "codex-sessions" / "2026" / "12" / "17"
    codex_sessions.mkdir(parents=True)
    clean_findings = "## Findings\n\nNone - no defects found.\n"
    (codex_sessions / "rollout-rev-2115.jsonl").write_text(
        "\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": "rev-2115"}}),
            json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.3-astra"}}),
            json.dumps({"type": "response_item", "payload": {"role": "user", "content": patch_bytes}}),
            json.dumps({
                "type": "response_item",
                "payload": {"role": "assistant", "content": [{"type": "output_text", "text": clean_findings}]},
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    exec_log = tmp_path / "rev-exec.jsonl"
    exec_log.write_text(
        "\n".join([
            json.dumps({"type": "thread.started", "thread_id": "rev-2115"}),
            json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": clean_findings}}),
        ]) + "\n",
        encoding="utf-8",
    )

    mixed_env = {
        **os.environ,
        "CLAUDE_CODE_SESSION_ID": "inherited-claude",
        "ANTIGRAVITY_CONVERSATION_ID": conv_id,
    }
    out_dir = tmp_path / "out-skipped"
    out_dir.mkdir(parents=True)
    proc = subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "write",
            "--dir", str(out_dir), "--issue", "2115", "--branch", "issue-2115-mixed",
            "--status", "skipped", "--reason", "codex-absent", "--head", head_sha,
            "--agy-brain-dir", str(brain), "--claude-projects-dir", str(claude_proj.parent),
            "--implementer-agy-conversation-id", conv_id,
        ],
        cwd=repo, env=mixed_env, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    written = sorted(out_dir.glob("*.json"))
    assert len(written) == 1
    assert json.loads(written[0].read_text(encoding="utf-8"))["implementer"] == "agy/gemini-4-carbon"

    before_obs = tmp_path / "tree-before.json"
    after_obs = tmp_path / "tree-after.json"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "review-tree", "--output", str(before_obs)],
        cwd=repo, check=True,
    )
    subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "review-tree",
            "--before", str(before_obs), "--output", str(after_obs),
            "--scope", "diff-only", "--network", "unverified", "--exec-log", str(exec_log),
        ],
        cwd=repo, check=True,
    )
    out_ran = tmp_path / "out-ran"
    out_ran.mkdir()
    proc_ran = subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/counter-model-receipt.py"), "write",
            "--dir", str(out_ran), "--issue", "2115", "--branch", "issue-2115-mixed",
            "--status", "ran", "--head", head_sha, "--review-base", "origin/main",
            "--reviewer-exec-log", str(exec_log), "--codex-sessions-dir", str(codex_sessions.parents[2]),
            "--scope", "diff-only", "--network", "unverified", "--local-credentials", "unknown",
            "--review-tree", str(after_obs),
            "--agy-brain-dir", str(brain), "--claude-projects-dir", str(claude_proj.parent),
            "--implementer-agy-conversation-id", conv_id,
        ],
        cwd=repo, env=mixed_env, capture_output=True, text=True, check=False,
    )
    assert proc_ran.returncode == 0, proc_ran.stdout + proc_ran.stderr
    ran_receipt = json.loads(next(out_ran.glob("*.json")).read_text(encoding="utf-8"))
    assert ran_receipt["implementer"] == "agy/gemini-4-carbon"
    assert ran_receipt["reviewer"] == "codex/gpt-6.3-astra"


def test_flow_pass5_issue_state_pushed_head_pr_identity_safe_data_and_cleanup_guards(tmp_path):
    """#2109 Pass 5 H1/H2/H5/H6/H7/H8/H9 + M2: verify early issue-number grounding, pushed-head
    exception blocks, Step 5->6 PR identity pinning and ambiguity/historical-merged rejection,
    data-safe handling of spaces/$USD/quotes in worktree paths and branch names, checked checkout
    before pull on occupied/dirty main, primary-checkout pre-merge branch preservation across both
    merge-helper outcomes, checked worktree entry on failed cd, and git-log failure propagation."""
    import json
    import os
    import sys

    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    auto_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-auto"], flags=re.M | re.S)
    finish_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-finish"], flags=re.M | re.S)
    merge_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-merge"], flags=re.M | re.S)

    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)],
                   env=isolated_git_environment(), check=True)
    main_repo = tmp_path / "main 'repo' $USD"
    main_repo.mkdir()
    (main_repo / "app.txt").write_text("v1\n", encoding="utf-8")
    init_and_commit(main_repo, "init")
    git(main_repo, "branch", "-M", "main")
    git(main_repo, "remote", "add", "origin", str(bare))
    git(main_repo, "push", "-q", "-u", "origin", "main")

    dollar_branch = "issue-42-price$USD"
    wt_special = tmp_path / "wt 'quoted' $USD"
    git(main_repo, "worktree", "add", "-q", "-b", dollar_branch, str(wt_special), "HEAD")
    (wt_special / "app.txt").write_text("v2\n", encoding="utf-8")
    git(wt_special, "add", "app.txt")
    git(wt_special, "-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-qm", "feat: dollar branch")
    head_sha = git(wt_special, "rev-parse", "HEAD").decode().strip()

    fake_home = tmp_path / "home"
    (fake_home / ".claude/scripts").mkdir(parents=True)
    (fake_home / ".claude/scripts/speckit-context.py").write_text(
        f"#!{sys.executable}\nimport sys\nprint('SPECKIT_CONTEXT_STATE: absent')\n", encoding="utf-8",
    )
    (fake_home / ".claude/scripts/speckit-context.py").chmod(0o755)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    gh_calls = tmp_path / "gh-calls.jsonl"
    (fake_bin / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        f"with open({str(gh_calls)!r}, 'a', encoding='utf-8') as f: f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "args = sys.argv[1:]\n"
        "mode = os.environ.get('GH_MODE', 'single')\n"
        "br = os.environ.get('EXPECT_BRANCH', '')\n"
        "oid = os.environ.get('EXPECT_OID', '')\n"
        "if args[:2] == ['issue', 'view']:\n"
        "    if '--jq' in args and '.body' in args:\n"
        "        print(f'body-for-{args[2]}')\n"
        "    elif '--jq' in args and '.createdAt' in args:\n"
        "        print('2026-01-01T00:00:00Z')\n"
        "    else:\n"
        "        print('OPEN')\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['issue', 'close']:\n"
        "    print(f'closed-{args[2]}')\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['issue', 'list']:\n"
        "    print('[]')\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['pr', 'list']:\n"
        "    if '--search' in args:\n"
        "        print('[]'); raise SystemExit(0)\n"
        "    if mode == 'ambiguous':\n"
        "        print(json.dumps([\n"
        "            {'number': 101, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'main',\n"
        "             'headRefOid': oid, 'isCrossRepository': False},\n"
        "            {'number': 99, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'main',\n"
        "             'headRefOid': oid, 'isCrossRepository': False},\n"
        "        ]))\n"
        "    elif mode == 'historical_merged':\n"
        "        print(json.dumps([\n"
        "            {'number': 88, 'state': 'MERGED', 'headRefName': br, 'baseRefName': 'main',\n"
        "             'headRefOid': '0' * 40, 'isCrossRepository': False},\n"
        "        ]))\n"
        "    elif mode == 'wrong_base':\n"
        "        print(json.dumps([\n"
        "            {'number': 101, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'release',\n"
        "             'headRefOid': oid, 'isCrossRepository': False},\n"
        "        ]))\n"
        "    else:\n"
        "        print(json.dumps([\n"
        "            {'number': 99, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'main',\n"
        "             'headRefOid': oid, 'isCrossRepository': False, 'title': 'T99', 'body': 'B99'},\n"
        "        ]))\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['pr', 'view']:\n"
        "    num = int(args[2])\n"
        "    if '--jq' in args and '.title' in args:\n"
        "        print(f'Title {num}\\nBody {num}')\n"
        "        raise SystemExit(0)\n"
        "    data = {\n"
        "        99: {'number': 99, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'main',\n"
        "             'headRefOid': oid, 'isCrossRepository': False, 'title': 'Title 99', 'body': 'Body 99'},\n"
        "        88: {'number': 88, 'state': 'MERGED', 'headRefName': br, 'baseRefName': 'main',\n"
        "             'headRefOid': '0' * 40, 'isCrossRepository': False, 'title': 'Old 88', 'body': 'Old'},\n"
        "    }\n"
        "    if num not in data:\n"
        "        raise SystemExit(1)\n"
        "    print(json.dumps(data[num]))\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    (fake_bin / "gh").chmod(0o755)
    base_env = {
        **{
            k: v for k, v in isolated_git_environment().items()
            if k not in ("FLOW_STATE_FILE", "WT_PATH", "BRANCH", "GH_REPO", "PIN_SHA", "UNPINNED_MERGE")
        },
        "HOME": str(fake_home),
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "FLOW_STATE_FILE": str(tmp_path / "p5-default-state" / "flow.json"),
        "WT_PATH": str(wt_special),
        "EXPECT_BRANCH": dollar_branch,
        "EXPECT_OID": head_sha,
        "USD": "SHOULD_NEVER_EXPAND",
    }

    # H1: Step 2 speckit-context, Step 3 necessity analysis, and Step 3 early-close MUST target literal 42
    #     even with conflicting inherited ISSUE_NUM=17 AND refuse unsubstituted placeholders.
    step2_speckit = next(b for b in auto_fences if "speckit-context.py" in b)
    step3_necessity = next(b for b in auto_fences if "createdAt" in b).replace("<relevant/paths>", "app.txt")
    step3_close = next(b for b in auto_fences if "ELI5 review" in b)
    for raw_blk in (step2_speckit, step3_necessity, step3_close):
        r_bad = subprocess.run(["bash", "-c", raw_blk], cwd=main_repo,
                               env={**base_env, "ISSUE_NUM": "17"}, capture_output=True, text=True, check=False)
        assert r_bad.returncode != 0, "unsubstituted ISSUE_NUM placeholder must fail"
        gh_calls.unlink(missing_ok=True)
        for env_case in ({**base_env, "ISSUE_NUM": "17"}, {k: v for k, v in base_env.items() if k != "ISSUE_NUM"}):
            r_ok = subprocess.run(["bash", "-c", raw_blk.replace("<literal-ISSUE_NUM>", "42")], cwd=main_repo,
                                  env=env_case, capture_output=True, text=True, check=False)
            assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
        calls = [json.loads(line) for line in gh_calls.read_text(encoding="utf-8").splitlines()]
        issue_targets = [c[2] for c in calls if len(c) >= 3 and c[0] == "issue" and c[1] in ("view", "close")]
        assert issue_targets and all(t == "42" for t in issue_targets), calls

    # H2: Both #1706 pushed-head gate exception blocks (flow-auto & flow-finish) push dollar_branch, never main!
    auto_early_push = [b for b in auto_fences if "git push -u origin" in b][0]
    finish_early_push = [b for b in finish_fences if "git push -u origin" in b][0]
    main_head_before = git(bare, "rev-parse", "refs/heads/main").decode().strip()
    for blk in (auto_early_push, finish_early_push):
        for env_case in ({**base_env, "BRANCH": "main"}, {k: v for k, v in base_env.items() if k != "BRANCH"}):
            r_ep = subprocess.run(["bash", "-c", blk], cwd=main_repo, env=env_case,
                                  capture_output=True, text=True, check=False)
            assert r_ep.returncode == 0, r_ep.stdout + r_ep.stderr
    assert git(bare, "rev-parse", "refs/heads/main").decode().strip() == main_head_before
    assert git(bare, "rev-parse", f"refs/heads/{dollar_branch}").decode().strip() == head_sha

    # H9: Failed checkout entry from another valid checkout with inherited valid BRANCH MUST exit 1 immediately
    #     under ordinary Bash (no -e) and never touch the remote!
    (wt_special / "app.txt").write_text("v3-unpushed\n", encoding="utf-8")
    git(wt_special, "commit", "-qam", "feat: unpushed")
    r_bad_cd = subprocess.run(
        ["bash", "-c", auto_early_push],
        cwd=wt_special,
        env={**base_env, "WT_PATH": str(tmp_path / "does-not-exist"), "BRANCH": dollar_branch},
        capture_output=True, text=True, check=False,
    )
    assert r_bad_cd.returncode != 0
    assert git(bare, "rev-parse", f"refs/heads/{dollar_branch}").decode().strip() == head_sha
    git(wt_special, "reset", "--hard", head_sha)

    # H5 + H6: Step 5 closing review saves PR 99 + dollar_branch into flow state; Step 6 lookup keeps PR 99 even
    #          when gh pr list becomes ambiguous (101 first); without carried PR, ambiguous & historical merged fail!
    state_file = tmp_path / "private-h5" / "state-h5.json"
    env_h5 = {**base_env, "FLOW_STATE_FILE": str(state_file)}
    auto_closing = next(b for b in auto_fences if 'git log "origin/$BASE_REF..HEAD" --format=%B' in b)
    auto_step6_lookup = next(b for b in auto_fences if "CARRIED_PR=" in b and "PR_NUMBER=" in b)
    r_c = subprocess.run(["bash", "-c", auto_closing], cwd=main_repo, env=env_h5,
                         capture_output=True, text=True, check=False)
    assert r_c.returncode == 0 and "CLOSING_REVIEW_PR=99" in r_c.stdout, r_c.stdout + r_c.stderr
    r_s6_carried = subprocess.run(["bash", "-c", auto_step6_lookup], cwd=main_repo,
                                  env={**env_h5, "GH_MODE": "ambiguous"}, capture_output=True, text=True, check=False)
    assert r_s6_carried.returncode == 0 and "PR_NUMBER=99" in r_s6_carried.stdout
    assert f"BRANCH={dollar_branch}" in r_s6_carried.stdout and "SHOULD_NEVER_EXPAND" not in r_s6_carried.stdout
    for bad_mode in ("ambiguous", "historical_merged", "wrong_base"):
        state_file.unlink(missing_ok=True)
        r_reject = subprocess.run(["bash", "-c", auto_step6_lookup], cwd=main_repo,
                                  env={**env_h5, "GH_MODE": bad_mode}, capture_output=True, text=True, check=False)
        assert r_reject.returncode != 0, f"Step 6 lookup accepted {bad_mode} PR: {r_reject.stdout}"

    # M2: All 3 closing-text blocks propagate git log failure when origin/main is absent under ordinary Bash!
    no_origin_repo = tmp_path / "no-origin-repo"
    no_origin_repo.mkdir()
    (no_origin_repo / "a.txt").write_text("1\n", encoding="utf-8")
    init_and_commit(no_origin_repo, "init")
    git(no_origin_repo, "checkout", "-q", "-b", "issue-42-no-origin")
    no_origin_oid = git(no_origin_repo, "rev-parse", "HEAD").decode().strip()
    finish_closing = next(b for b in finish_fences if 'git log "origin/$BASE_REF..HEAD" --format=%B' in b)
    merge_closing = next(b for b in merge_fences if 'git log "origin/$BASE_REF..HEAD" --format=%B' in b).replace(
        "<literal-PR_NUMBER-from-Step-2>", "99"
    )
    for label, blk in (("auto", auto_closing), ("finish", finish_closing), ("merge", merge_closing)):
        r_nolog = subprocess.run(
            ["bash", "-c", blk], cwd=tmp_path,
            env={**base_env, "WT_PATH": str(no_origin_repo), "EXPECT_BRANCH": "issue-42-no-origin",
                 "EXPECT_OID": no_origin_oid, "FLOW_STATE_FILE": str(tmp_path / f"st-{label}" / "flow.json")},
            capture_output=True, text=True, check=False,
        )
        assert r_nolog.returncode != 0, f"{label} closing block swallowed git log failure!"

    # H7: Checked checkout default branch before pull under ordinary Bash when occupied OR blocked by local edits!
    auto_pull = next(b for b in auto_fences if 'git -C "$MAIN_REPO" pull origin "$BASE_REF"' in b)
    merge_pull = next(b for b in merge_fences if 'git -C "$MAIN_REPO" pull origin "$BASE_REF"' in b)
    # (a) Checkout blocked by uncommitted conflicting edit in primary checkout on a feature branch:
    dirty_repo = tmp_path / "dirty-main-repo"
    dirty_repo.mkdir()
    (dirty_repo / "f.txt").write_text("base\n", encoding="utf-8")
    init_and_commit(dirty_repo, "base")
    git(dirty_repo, "branch", "-M", "main")
    git(dirty_repo, "remote", "add", "origin", str(bare))
    git(dirty_repo, "checkout", "-q", "-b", "other-work")
    (dirty_repo / "f.txt").write_text("branch-change\n", encoding="utf-8")
    git(dirty_repo, "commit", "-qam", "other work")
    (dirty_repo / "f.txt").write_text("uncommitted-local-edit\n", encoding="utf-8")
    for label, blk in (("auto", auto_pull), ("merge", merge_pull)):
        r_dirty = subprocess.run(
            ["bash", "-c", blk], cwd=tmp_path,
            env={**base_env, "MAIN_REPO": str(dirty_repo), "WT_PATH": str(dirty_repo),
                 "FLOW_STATE_FILE": str(tmp_path / f"absent-{label}" / "flow.json")},
            capture_output=True, text=True, check=False,
        )
        assert r_dirty.returncode != 0, f"{label} continued pull after failed checkout on dirty branch!"
        assert git(dirty_repo, "branch", "--show-current").decode().strip() == "other-work"
    # (b) Main occupied in another linked worktree:
    occ_bare = tmp_path / "occ-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(occ_bare)],
                   env=isolated_git_environment(), check=True)
    occ_primary = tmp_path / "occ-primary"
    occ_primary.mkdir()
    (occ_primary / "x.txt").write_text("1\n", encoding="utf-8")
    init_and_commit(occ_primary, "init")
    git(occ_primary, "branch", "-M", "main")
    git(occ_primary, "remote", "add", "origin", str(occ_bare))
    git(occ_primary, "push", "-q", "-u", "origin", "main")
    git(occ_primary, "checkout", "-q", "-b", "side-branch")
    occ_wt = tmp_path / "occ-wt-main"
    git(occ_primary, "worktree", "add", "-q", str(occ_wt), "main")
    for label, blk in (("auto", auto_pull), ("merge", merge_pull)):
        r_occ = subprocess.run(
            ["bash", "-c", blk], cwd=tmp_path,
            env={**base_env, "MAIN_REPO": str(occ_primary), "WT_PATH": str(occ_primary),
                 "FLOW_STATE_FILE": str(tmp_path / f"absent-occ-{label}" / "flow.json")},
            capture_output=True, text=True, check=False,
        )
        assert r_occ.returncode != 0, f"{label} continued pull when main is occupied in another worktree!"
        assert git(occ_primary, "branch", "--show-current").decode().strip() == "side-branch"

    # H8: Primary-checkout merge + cleanup preserves pre-merge branch in flow state across BOTH outcomes:
    #     (a) gh-pr-merge.sh --delete-branch already switched to main & deleted the feature branch;
    #     (b) gh-pr-merge.sh left the feature branch checked out!
    auto_merge_blk = next(b for b in auto_fences if "MERGE_RC=" in b)
    auto_non_wt_del = next(b for b in auto_fences if 'show-ref --verify --quiet "refs/heads/$MERGED_BRANCH"' in b)
    merge_non_wt_del = next(b for b in merge_fences if 'show-ref --verify --quiet "refs/heads/$MERGED_BRANCH"' in b)
    for outcome, del_blk in (("already_deleted", auto_non_wt_del), ("still_checked_out", merge_non_wt_del)):
        prim = tmp_path / f"primary-{outcome} $USD"
        prim.mkdir()
        (prim / "p.txt").write_text("1\n", encoding="utf-8")
        init_and_commit(prim, "init")
        git(prim, "branch", "-M", "main")
        git(prim, "checkout", "-q", "-b", dollar_branch)
        (prim / "p.txt").write_text("2\n", encoding="utf-8")
        git(prim, "commit", "-qam", "feat")
        prim_oid = git(prim, "rev-parse", "HEAD").decode().strip()
        helper_path = fake_home / ".claude/scripts/gh-pr-merge.sh"
        if outcome == "already_deleted":
            helper_path.write_text(
                '#!/usr/bin/env bash\ngit checkout -q main && git branch -D -- "$4"\n', encoding="utf-8",
            )
        else:
            helper_path.write_text('#!/usr/bin/env bash\nexit 0\n', encoding="utf-8")
        helper_path.chmod(0o755)
        st_prim = tmp_path / f"state-prim-{outcome}" / "flow.json"
        env_prim = {
            **base_env,
            "WT_PATH": str(prim),
            "FLOW_STATE_FILE": str(st_prim),
            "PR_NUMBER": "99",
            "PIN_SHA": prim_oid,
            "EXPECT_OID": prim_oid,
        }
        r_pm = subprocess.run(["bash", "-c", auto_merge_blk], cwd=tmp_path, env=env_prim,
                              capture_output=True, text=True, check=False)
        assert r_pm.returncode == 0, (outcome, r_pm.stdout, r_pm.stderr)
        # Now run primary-checkout branch cleanup WITHOUT passing MAIN_REPO or MERGED_BRANCH (reads state JSON).
        skip_keys = {"WT_PATH", "MAIN_REPO", "MERGED_BRANCH", "BRANCH", "PIN_SHA"}
        env_cleanup = {k: v for k, v in env_prim.items() if k not in skip_keys}
        r_pc = subprocess.run(["bash", "-c", del_blk], cwd=tmp_path, env=env_cleanup,
                              capture_output=True, text=True, check=False)
        assert r_pc.returncode == 0, (outcome, r_pc.stdout, r_pc.stderr)
        assert git(prim, "branch", "--show-current").decode().strip() == "main"
        assert dollar_branch not in git(prim, "branch", "--format=%(refname:short)").decode().splitlines()


def test_flow_deploy_verify_runs_smoke_in_consumer_cwd_isolates_imports_and_checks_verdicts(
    tmp_path, owned_cpp_checkout
):
    """#2109 Pass 6 H3 + H9 + M9: generated flow-auto Step 7b executes lib.cicd verify from consumer cwd
    (so relative consumer smoke scripts run inside consumer, NOT CPP), never imports consumer decoy lib/cicd.py,
    verifies real baseline + proceed verdict, and fails closed on baseline error, deploy error, verify launcher
    error, and rollback verdict."""
    from tests.conftest import uv_child_env

    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    auto_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-auto"], flags=re.M | re.S)
    step7b_raw = next(b for b in auto_fences if "lib.cicd verify" in b)
    prod_candidates = 'for dir in "$HOME/Projects/claude-power-pack" /opt/claude-power-pack "$HOME/.claude-power-pack"'
    assert prod_candidates in step7b_raw
    fixture_opt_absent = tmp_path / "fixture-opt-absent"
    step7b = step7b_raw.replace("/opt/claude-power-pack", str(fixture_opt_absent))

    consumer = tmp_path / "consumer-decoy"
    (consumer / "lib").mkdir(parents=True)
    (consumer / ".claude").mkdir(parents=True)
    (consumer / "scripts").mkdir(parents=True)
    (consumer / "lib/__init__.py").write_text("", encoding="utf-8")
    decoy_marker = tmp_path / "decoy-cicd-executed"
    (consumer / "lib/cicd.py").write_text(
        f'import pathlib\npathlib.Path({str(decoy_marker)!r}).write_text("pwned")\nraise SystemExit(77)\n',
        encoding="utf-8",
    )
    smoke_cwd_log = tmp_path / "smoke-cwds.txt"
    smoke_mode_file = tmp_path / "smoke-mode.txt"
    delay_marker = tmp_path / "smoke-delay-marker.txt"
    smoke_mode_file.write_text("ok", encoding="utf-8")
    (consumer / "scripts/smoke.sh").write_text(
        "#!/usr/bin/env bash\n"
        f'pwd -P >> "{smoke_cwd_log}"\n'
        f'mode="$(cat "{smoke_mode_file}")"\n'
        'if [ "$mode" = "delay_after_deploy" ] && [ -f .claude/deploy-ran ]; then\n'
        f'  sleep 0.2 || exit 1\n'
        f'  printf "delayed\\n" > "{delay_marker}"\n'
        'fi\n'
        'if [ "$mode" = "fail_after_deploy" ] && [ -f .claude/deploy-ran ]; then exit 1; fi\n'
        'echo "consumer-smoke-ok"\n',
        encoding="utf-8",
    )
    (consumer / "scripts/smoke.sh").chmod(0o755)
    (consumer / "Makefile").write_text(
        ".PHONY: lint test typecheck verify deploy\n"
        "lint:\n\t@echo ok\n"
        "test:\n\t@echo ok\n"
        "typecheck:\n\t@echo ok\n"
        "verify:\n\t@echo ok\n"
        "deploy:\n\t@mkdir -p .claude && touch .claude/deploy-ran && echo deployed\n",
        encoding="utf-8",
    )
    (consumer / ".claude/cicd.yml").write_text(
        "health:\n"
        "  deploy_verification:\n"
        "    enabled: true\n"
        "    on_latency_regression: ignore\n"
        "  smoke_tests:\n"
        "    - name: consumer-smoke\n"
        "      command: ./scripts/smoke.sh\n",
        encoding="utf-8",
    )
    init_and_commit(consumer, "consumer with relative smoke and decoy lib/cicd.py")
    git(consumer, "branch", "-M", "main")

    iso_home = tmp_path / "iso-home"
    (iso_home / "Projects").mkdir(parents=True)
    (iso_home / "Projects/claude-power-pack").symlink_to(owned_cpp_checkout)
    st_file = tmp_path / "deploy-state" / "flow.json"
    subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(st_file), "main_repo", str(consumer)],
        check=True,
    )
    gate_env = {
        **uv_child_env(),
        "HOME": str(iso_home),
        "FLOW_STATE_FILE": str(st_file),
        "PYTHONPATH": str(consumer),
        "UV_PYTHON": str(tmp_path / "nonexistent-conflict-python"),
    }

    # 1. Green path: smoke.sh runs in consumer cwd (NOT owned_cpp_checkout!), decoy never imported, verdict=proceed!
    r_7b = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                          capture_output=True, text=True, check=False)
    assert r_7b.returncode == 0, r_7b.stdout + r_7b.stderr
    assert not decoy_marker.exists(), "Step 7b deployment verification imported consumer decoy lib/cicd.py!"
    recorded_cwds = smoke_cwd_log.read_text(encoding="utf-8").splitlines()
    assert len(recorded_cwds) >= 2 and all(c == str(consumer.resolve()) for c in recorded_cwds), recorded_cwds
    deploy_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "verify:proceed" in deploy_log, deploy_log

    # 1b. #2204: artificial post-deploy smoke delay (> 100ms floor) must still record verify:proceed.
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    delay_marker.unlink(missing_ok=True)
    smoke_mode_file.write_text("delay_after_deploy", encoding="utf-8")
    r_delay = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                             capture_output=True, text=True, check=False)
    assert r_delay.returncode == 0, r_delay.stdout + r_delay.stderr
    assert delay_marker.is_file() and delay_marker.read_text(encoding="utf-8").strip() == "delayed", (
        "post-deploy smoke delay branch did not execute"
    )
    delay_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 0 | verify:proceed" in delay_log, delay_log
    smoke_mode_file.write_text("ok", encoding="utf-8")

    # 2. Rollback verdict: post-deploy smoke fails -> exit 1 and deploy.log records verify:rollback (not 0!).
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    smoke_mode_file.write_text("fail_after_deploy", encoding="utf-8")
    r_rb = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                          capture_output=True, text=True, check=False)
    assert r_rb.returncode == 1, r_rb.stdout + r_rb.stderr
    assert "DEPLOY VERIFICATION: ROLLBACK" in r_rb.stdout
    rb_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 1 | verify:rollback" in rb_log, rb_log

    # 3. Failed make deploy -> exits non-zero and records skipped_deploy_failed!
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    smoke_mode_file.write_text("ok", encoding="utf-8")
    orig_mk = (consumer / "Makefile").read_text(encoding="utf-8")
    (consumer / "Makefile").write_text(orig_mk.replace("echo deployed", "exit 9"), encoding="utf-8")
    r_df = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                          capture_output=True, text=True, check=False)
    assert r_df.returncode != 0
    assert "verify:skipped_deploy_failed" in (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    (consumer / "Makefile").write_text(orig_mk, encoding="utf-8")

    # 4. Pass 7 H4: enabled: false in .claude/cicd.yml MUST NOT run consumer smoke commands!
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    smoke_cwd_log.unlink(missing_ok=True)
    orig_cfg = (consumer / ".claude/cicd.yml").read_text(encoding="utf-8")
    (consumer / ".claude/cicd.yml").write_text(
        orig_cfg.replace("enabled: true", "enabled: false"), encoding="utf-8"
    )
    r_dis = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                           capture_output=True, text=True, check=False)
    assert r_dis.returncode == 0, r_dis.stdout + r_dis.stderr
    assert not smoke_cwd_log.exists(), "consumer smoke ran despite deploy_verification.enabled: false!"
    assert "verify:none" in (consumer / ".claude/deploy.log").read_text(encoding="utf-8")

    # 5. Pass 7 H3: zero-probe real Verdict: REVIEW exits 0 and logs verify:review (NEVER verify:proceed!).
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    (consumer / ".claude/cicd.yml").write_text(
        "health:\n  deploy_verification:\n    enabled: true\n", encoding="utf-8"
    )
    r_rev = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                           capture_output=True, text=True, check=False)
    assert r_rev.returncode == 0, r_rev.stdout + r_rev.stderr
    rev_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 0 | verify:review" in rev_log and "verify:proceed" not in rev_log, rev_log
    (consumer / ".claude/cicd.yml").write_text(orig_cfg, encoding="utf-8")

    # 6. Pass 7 M7: zero-exit launcher emitting empty/invalid baseline aborts BEFORE make deploy
    #    with NON-ZERO exit and NON-ZERO deploy.log field 5!
    import shutil

    real_uv = shutil.which("uv")
    assert real_uv is not None
    wrap_bin = tmp_path / "wrap-uv-bin"
    wrap_bin.mkdir()
    (wrap_bin / "uv").write_text(
        "#!/usr/bin/env bash\n"
        'mode="${FAKE_UV_MODE:-real}"\n'
        'if [ "$mode" = "empty_baseline" ] && [[ "$*" == *"--baseline"* ]]; then\n'
        "    echo 'not valid json'\n"
        "    exit 0\n"
        "fi\n"
        'if [ "$mode" = "post_deploy_error" ] && [[ "$*" == *"lib.cicd verify"* ]] '
        '&& [[ "$*" != *"--baseline"* ]]; then\n'
        "    echo 'Traceback: launcher crashed' >&2\n"
        "    exit 1\n"
        "fi\n"
        f'exec "{real_uv}" "$@"\n',
        encoding="utf-8",
    )
    (wrap_bin / "uv").chmod(0o755)

    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    r_bf = subprocess.run(
        ["bash", "-c", step7b], cwd=tmp_path,
        env={**gate_env, "PATH": f"{wrap_bin}:{gate_env['PATH']}", "FAKE_UV_MODE": "empty_baseline"},
        capture_output=True, text=True, check=False,
    )
    assert r_bf.returncode != 0
    assert not (consumer / ".claude/deploy-ran").exists(), "make deploy ran despite invalid baseline!"
    bf_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 1 | verify:baseline_failed" in bf_log, bf_log

    # 7. Pass 7 H3 + L1: post-deploy launcher crash (exit 1, non-JSON) logs verify:error (NEVER verify:rollback!).
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    r_pe = subprocess.run(
        ["bash", "-c", step7b], cwd=tmp_path,
        env={**gate_env, "PATH": f"{wrap_bin}:{gate_env['PATH']}", "FAKE_UV_MODE": "post_deploy_error"},
        capture_output=True, text=True, check=False,
    )
    assert r_pe.returncode != 0
    pe_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 1 | verify:error" in pe_log and "verify:rollback" not in pe_log, pe_log

    # 8. Pass 8 H5 + M6 + M8: quoted mode: "external" skips make deploy; missing baseline post-deploy -> verify:error;
    #    non-main branch (master) recorded in deploy.log field 4!
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    (consumer / ".claude/deploy.yaml").write_text('mode: "external"\n', encoding="utf-8")
    r_ext = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                           capture_output=True, text=True, check=False)
    assert r_ext.returncode == 0 and "Deploy mode 'external'" in r_ext.stdout, r_ext.stdout + r_ext.stderr
    assert not (consumer / ".claude/deploy-ran").exists(), "make deploy ran despite mode: \"external\"!"
    (consumer / ".claude/deploy.yaml").unlink()

    # Post-deploy baseline removed by deploy -> verify:error (not verify:proceed!)
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    orig_mk_rm = (consumer / "Makefile").read_text(encoding="utf-8")
    (consumer / "Makefile").write_text(
        orig_mk_rm.replace(
            "echo deployed",
            "rm -f .claude/deploy-baseline.json && echo deployed",
        ),
        encoding="utf-8",
    )
    r_nobase = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                              capture_output=True, text=True, check=False)
    assert r_nobase.returncode != 0
    nb_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 1 | verify:error" in nb_log and "verify:proceed" not in nb_log, nb_log
    (consumer / "Makefile").write_text(orig_mk_rm, encoding="utf-8")

    # Pass 9 H3 + M4: require_baseline: true with lost baseline returns review+has_baseline=false -> verify:error!
    # Also quoted compose_project_name: "prod_app" in .claude/deploy.yaml must NOT carry literal quotes!
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    (consumer / ".claude/cicd.yml").write_text(
        "health:\n  deploy_verification:\n    enabled: true\n    require_baseline: true\n"
        "  smoke_tests:\n    - name: consumer-smoke\n      command: ./scripts/smoke.sh\n",
        encoding="utf-8",
    )
    (consumer / "Makefile").write_text(
        orig_mk_rm.replace("echo deployed", "rm -f .claude/deploy-baseline.json && echo deployed"),
        encoding="utf-8",
    )
    r_req_nb = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                              capture_output=True, text=True, check=False)
    assert r_req_nb.returncode != 0
    assert "| 1 | verify:error" in (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    (consumer / "Makefile").write_text(orig_mk_rm, encoding="utf-8")
    (consumer / ".claude/cicd.yml").write_text(orig_cfg, encoding="utf-8")

    # Quoted compose_project_name + Step 7a->7b deploy_ci_sha binding (Pass 9 H2 + M4):
    compose_log = tmp_path / "compose-project-seen.txt"
    (consumer / ".claude/deploy.yaml").write_text('compose_project_name: "prod_app"\n', encoding="utf-8")
    (consumer / "Makefile").write_text(
        orig_mk_rm.replace(
            "echo deployed",
            f'printf "%s\\n" "$$COMPOSE_PROJECT_NAME" > "{compose_log}" && echo deployed',
        ),
        encoding="utf-8",
    )
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(st_file),
         "main_repo", str(consumer), "base_ref", "master", "default_branch", "master",
         "deploy_ci_sha", "0" * 40],
        check=True,
    )
    git(consumer, "branch", "-M", "master")
    # Mismatched deploy_ci_sha MUST abort before make deploy!
    r_mismatch_sha = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                                    capture_output=True, text=True, check=False)
    assert r_mismatch_sha.returncode != 0 and "differs from Step 7a" in r_mismatch_sha.stderr
    assert not (consumer / ".claude/deploy-ran").exists()

    # Matching deploy_ci_sha on master -> runs make deploy with unquoted COMPOSE_PROJECT_NAME=prod_app & logs master!
    cur_sha = git(consumer, "rev-parse", "HEAD").decode().strip()
    subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(st_file), "deploy_ci_sha", cur_sha],
        check=True,
    )
    r_mast = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                            capture_output=True, text=True, check=False)
    assert r_mast.returncode == 0, r_mast.stdout + r_mast.stderr
    assert compose_log.read_text(encoding="utf-8").strip() == "prod_app"
    mast_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| master | 0 | verify:proceed" in mast_log, mast_log


def test_flow_deploy_verify_default_policy_maps_injected_latency_regression_to_verify_review(
    tmp_path, owned_cpp_checkout
):
    """#2204: deterministic zero-sleep proof covering:
    - non-adopted consumer (no .claude/cicd.yml) -> verify:none,
    - default on_latency_regression ('review') with non-regressed 50ms -> 50ms -> verify:proceed,
    - default on_latency_regression ('review') with injected regression -> verify:review (never proceed),
    - on_latency_regression: ignore with the identical injected regression -> verify:proceed."""
    import json
    import shutil

    from lib.cicd.config import DeployVerificationConfig
    from tests.conftest import uv_child_env

    default_vconf = DeployVerificationConfig()
    assert default_vconf.on_latency_regression == "review"
    baseline_ms = 50.0
    threshold_ms = baseline_ms * (1.0 + default_vconf.latency_regression_pct / 100.0)
    regressed_ms = max(250.0, default_vconf.latency_floor_ms + 50.0, threshold_ms + 50.0)
    assert regressed_ms > default_vconf.latency_floor_ms and regressed_ms > threshold_ms

    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    auto_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-auto"], flags=re.M | re.S)
    step7b_raw = next(b for b in auto_fences if "lib.cicd verify" in b)
    step7b = step7b_raw.replace("/opt/claude-power-pack", str(tmp_path / "fixture-opt-absent"))

    consumer = tmp_path / "consumer-latency"
    consumer.mkdir(parents=True)
    (consumer / "Makefile").write_text(
        ".PHONY: deploy\n"
        "deploy:\n\t@mkdir -p .claude && touch .claude/deploy-ran && echo deployed\n",
        encoding="utf-8",
    )
    default_cfg = (
        "health:\n"
        "  deploy_verification:\n"
        "    enabled: true\n"
        "  smoke_tests:\n"
        "    - name: consumer-smoke\n"
        "      command: true\n"
    )
    init_and_commit(consumer, "non-adopted consumer without .claude/cicd.yml")
    git(consumer, "branch", "-M", "main")

    iso_home = tmp_path / "iso-home"
    (iso_home / "Projects").mkdir(parents=True)
    (iso_home / "Projects/claude-power-pack").symlink_to(owned_cpp_checkout)
    st_file = tmp_path / "deploy-state" / "flow.json"
    subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(st_file), "main_repo", str(consumer)],
        check=True,
    )

    real_uv = shutil.which("uv")
    assert real_uv is not None
    # Intercept ONLY `python -m lib.cicd verify` inside real uv so capture_snapshot returns
    # deterministic latencies (zero wall-clock sleep) while executing real CICDConfig.load(),
    # save_baseline(), verify_deployment(), and Step 7b bash.
    inject_script = tmp_path / "inject_latency_verify.py"
    inject_script.write_text(
        "import os, sys\n"
        "from unittest.mock import patch\n"
        "from lib.cicd import cli, verify\n"
        "is_baseline = '--baseline' in sys.argv\n"
        "elapsed = float(os.environ['INJECT_BASELINE_MS' if is_baseline else 'INJECT_POST_MS'])\n"
        "snap = verify.VerificationSnapshot(probes=[\n"
        "    verify.ProbeResult(name='consumer-smoke', kind='smoke', passed=True, elapsed_ms=elapsed, detail='ok'),\n"
        "])\n"
        "with patch.object(verify, 'capture_snapshot', return_value=snap):\n"
        "    raise SystemExit(cli.main(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    wrap_bin = tmp_path / "wrap-uv-bin"
    wrap_bin.mkdir()
    (wrap_bin / "uv").write_text(
        "#!/usr/bin/env bash\n"
        'args=()\n'
        'replaced=0\n'
        'while [ "$#" -gt 0 ]; do\n'
        '  if [ "$replaced" -eq 0 ] && [ "$1" = "-m" ] && [ "${2:-}" = "lib.cicd" ] && [ "${3:-}" = "verify" ]; then\n'
        f'    args+=("{inject_script}" "verify")\n'
        '    shift 3\n'
        '    replaced=1\n'
        '    continue\n'
        '  fi\n'
        '  args+=("$1")\n'
        '  shift\n'
        'done\n'
        f'exec "{real_uv}" "${{args[@]}}"\n',
        encoding="utf-8",
    )
    (wrap_bin / "uv").chmod(0o755)

    gate_env = {
        **uv_child_env(),
        "HOME": str(iso_home),
        "FLOW_STATE_FILE": str(st_file),
        "PATH": f"{wrap_bin}:{uv_child_env()['PATH']}",
        "INJECT_BASELINE_MS": str(baseline_ms),
        "INJECT_POST_MS": str(baseline_ms),
    }

    # 0. Non-adopted consumer (no .claude/cicd.yml): deploy succeeds with verify:none.
    r_none = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                            capture_output=True, text=True, check=False)
    assert r_none.returncode == 0, r_none.stdout + r_none.stderr
    none_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 0 | verify:none" in none_log, none_log

    # 1. Default policy non-regression control (50ms -> 50ms): must record verify:proceed!
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    (consumer / ".claude/cicd.yml").write_text(default_cfg, encoding="utf-8")
    r_ok = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=gate_env,
                          capture_output=True, text=True, check=False)
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    ok_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 0 | verify:proceed" in ok_log and "verify:review" not in ok_log, ok_log

    # 2. Default policy with injected latency regression -> verify:review!
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    reg_env = {**gate_env, "INJECT_POST_MS": str(regressed_ms)}
    r_review = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=reg_env,
                              capture_output=True, text=True, check=False)
    assert r_review.returncode == 0, r_review.stdout + r_review.stderr
    baseline_data = json.loads((consumer / ".claude/deploy-baseline.json").read_text(encoding="utf-8"))
    assert baseline_data["probes"][0]["elapsed_ms"] == baseline_ms
    review_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 0 | verify:review" in review_log and "verify:proceed" not in review_log, review_log

    # 3. Same injected latency regression with on_latency_regression: ignore -> verify:proceed!
    (consumer / ".claude/deploy.log").unlink()
    (consumer / ".claude/deploy-ran").unlink(missing_ok=True)
    (consumer / ".claude/cicd.yml").write_text(
        default_cfg.replace("enabled: true\n", "enabled: true\n    on_latency_regression: ignore\n"),
        encoding="utf-8",
    )
    r_ignore = subprocess.run(["bash", "-c", step7b], cwd=tmp_path, env=reg_env,
                              capture_output=True, text=True, check=False)
    assert r_ignore.returncode == 0, r_ignore.stdout + r_ignore.stderr
    ignore_log = (consumer / ".claude/deploy.log").read_text(encoding="utf-8")
    assert "| 0 | verify:proceed" in ignore_log and "verify:review" not in ignore_log, ignore_log


def test_flow_pass6_resolver_handoff_repo_closure_pin_prune_master_and_limits(tmp_path):
    """#2109 Pass 6 H4/H5/H6/H7/H8 + M3/M4/M5/M6/M7:
    - H4/H5: flow-start-resolve -> --verify -> Step 5 branch/stale-base/ref selection run from cwd=main_repo
      without pre-exporting WT_PATH, using quoted/$USD paths and branches via flow state;
    - H6: post-merge issue closure enters recorded MAIN_REPO so cross-repo runs target repo-b, not repo-a;
    - H7: merge blocks refuse missing/unresolved PIN_SHA unless UNPINNED_MERGE=1, and CI wait records ci_head_sha;
    - H8: flow-merge Step 7 prune deletes merged issue-* branches while keeping merged non-issue & active worktree;
    - M3: cleanup refuses conflicting ambient MERGED_BRANCH/MAIN_REPO and refuses branch tip != saved head_oid;
    - M4: state save refuses an existing 0755 shared directory WITHOUT mutating its permissions;
    - M5: repository whose only default branch is master works across closing-text, PR create, sync, and pull;
    - M6: failed prepare-default-ref --fetch propagates non-zero under ordinary Bash despite stale origin/main;
    - M7: PR selection queries open PRs separately (--limit 100) and refuses a truncated 100-item page."""
    import json
    import os
    import stat
    import sys

    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    auto_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-auto"], flags=re.M | re.S)
    start_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-start"], flags=re.M | re.S)
    merge_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-merge"], flags=re.M | re.S)

    # M4: Existing shared 0755 directory is refused WITHOUT modifying its mode!
    shared_dir = tmp_path / "shared-0755"
    shared_dir.mkdir()
    os.chmod(shared_dir, 0o755)
    r_m4 = subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(shared_dir / "flow.json"), "branch", "x"],
        capture_output=True, text=True, check=False,
    )
    assert r_m4.returncode != 0
    assert stat.S_IMODE(shared_dir.lstat().st_mode) == 0o755

    # M5 + H4 + H5: Master-only repository with quoted/$USD worktree path & branch!
    master_bare = tmp_path / "master-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(master_bare)],
                   env=isolated_git_environment(), check=True)
    master_repo = tmp_path / "master 'repo' $USD"
    master_repo.mkdir()
    (master_repo / "m.txt").write_text("v1\n", encoding="utf-8")
    init_and_commit(master_repo, "init master")
    git(master_repo, "branch", "-M", "master")
    git(master_repo, "remote", "add", "origin", str(master_bare))
    git(master_repo, "push", "-q", "-u", "origin", "master")
    git(master_repo, "remote", "set-head", "origin", "master")
    dollar_branch = "issue-42-price$USD"
    master_wt = tmp_path / "wt 'master' $USD"
    git(master_repo, "worktree", "add", "-q", "-b", dollar_branch, str(master_wt), "HEAD")
    (master_wt / "m.txt").write_text("v2\n", encoding="utf-8")
    git(master_wt, "commit", "-qam", "feat: master branch work")
    master_head = git(master_wt, "rev-parse", "HEAD").decode().strip()

    fake_home = tmp_path / "home-p6"
    (fake_home / ".claude/scripts").mkdir(parents=True)
    # Stub flow-start-resolve.sh returning real resolver key=value contract (including DEFAULT_BRANCH=master)
    (fake_home / ".claude/scripts/flow-start-resolve.sh").write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = "--verify" ]; then\n'
        '    [ "$(pwd -P)" = "$EXPECT_WT" ] || { echo "wrong cwd $(pwd -P)" >&2; exit 1; }\n'
        '    [ "$2" = "42" ] && [ "$3" = "$EXPECT_BRANCH" ] || { echo "bad verify args $*" >&2; exit 1; }\n'
        '    echo "FLOW_START_VERIFY: ok"\n'
        "    exit 0\n"
        "fi\n"
        'printf "TARGET_REPO=%s\\nBRANCH=%s\\nWT_PATH=%s\\nDEFAULT_BRANCH=master\\nFLOW_START_RESOLVE: ok\\n" '
        '"$EXPECT_MAIN" "$EXPECT_BRANCH" "$EXPECT_WT"\n',
        encoding="utf-8",
    )
    (fake_home / ".claude/scripts/flow-start-resolve.sh").chmod(0o755)
    (fake_home / ".claude/scripts/flow-ci-status.sh").write_text(
        "#!/usr/bin/env bash\n"
        'if [ -n "${GH_REPO:-}" ]; then echo "GH_REPO leaked into flow-ci-status" >&2; exit 99; fi\n'
        'want_exit=0\n'
        'for a in "$@"; do if [ "$a" = "--exit-code" ]; then want_exit=1; fi; done\n'
        'st="${CI_P6_STATUS:-success}"\n'
        'printf "FLOW_CI_REF: %s\\nFLOW_CI_STATUS: %s\\n" "$1" "$st"\n'
        'if [ "$st" = "failure" ] || [ "$st" = "stalled" ]; then\n'
        '    [ "$want_exit" -eq 1 ] && exit 1 || exit 0\n'
        "fi\n"
        'if [ "$st" = "expired" ]; then exit 5; fi\n'
        "exit 0\n",
        encoding="utf-8",
    )
    (fake_home / ".claude/scripts/flow-ci-status.sh").chmod(0o755)
    merge_argv_log = tmp_path / "merge-argv.txt"
    (fake_home / ".claude/scripts/gh-pr-merge.sh").write_text(
        "#!/usr/bin/env bash\n"
        'if [ -n "${GH_REPO:-}" ]; then echo "GH_REPO leaked into gh-pr-merge" >&2; exit 99; fi\n'
        f"printf '%s\\n' \"$*\" > \"{merge_argv_log}\"\n",
        encoding="utf-8",
    )
    (fake_home / ".claude/scripts/gh-pr-merge.sh").chmod(0o755)
    (fake_home / ".claude/scripts/counter-model-receipt.py").write_text(
        "#!/usr/bin/env python3\nimport os, sys\nraise SystemExit(int(os.environ.get('CM_PREP_RC', '0')))\n",
        encoding="utf-8",
    )
    (fake_home / ".claude/scripts/counter-model-receipt.py").chmod(0o755)

    fake_bin = tmp_path / "bin-p6"
    fake_bin.mkdir()
    gh_log = tmp_path / "gh-p6.jsonl"
    (fake_bin / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "if os.environ.get('GH_REPO'):\n"
        "    sys.stderr.write('GH_REPO leaked into checkout-derived gh call!\\n')\n"
        "    raise SystemExit(99)\n"
        "args = sys.argv[1:]\n"
        f"with open({str(gh_log)!r}, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps({'cwd': os.path.realpath(os.getcwd()), 'args': args}) + '\\n')\n"
        "def flag(name, default=None):\n"
        "    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else default\n"
        "mode = os.environ.get('GH_P6_MODE', 'master')\n"
        "br = os.environ.get('EXPECT_BRANCH', '')\n"
        "oid = os.environ.get('EXPECT_OID', '')\n"
        "if args[:2] == ['pr', 'list']:\n"
        "    lim = int(flag('--limit', '30'))\n"
        "    st = (flag('--state', 'open') or 'open').lower()\n"
        "    req_head = flag('--head')\n"
        "    req_base = flag('--base')\n"
        "    if mode == 'truncated':\n"
        "        rows = [{'number': i, 'state': 'OPEN', 'headRefName': 'other', "
        "'baseRefName': 'master', 'headRefOid': '0'*40, 'isCrossRepository': False} for i in range(120)]\n"
        "    elif mode == 'past_30':\n"
        "        rows = [{'number': i, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'master', "
        "'headRefOid': '0'*40, 'isCrossRepository': True} for i in range(1, 36)]\n"
        "        rows.append({'number': 77, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'master', "
        "'headRefOid': oid, 'isCrossRepository': False})\n"
        "    else:\n"
        "        rows = [{'number': 77, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'master', "
        "'headRefOid': oid, 'isCrossRepository': False}]\n"
        "    if st in ('open', 'merged'):\n"
        "        rows = [r for r in rows if r['state'].lower() == st]\n"
        "    if req_head:\n"
        "        rows = [r for r in rows if r['headRefName'] in (req_head, 'other')]\n"
        "    if req_base:\n"
        "        rows = [r for r in rows if r['baseRefName'] == req_base]\n"
        "    print(json.dumps(rows[:lim]))\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['pr', 'view']:\n"
        "    if '--jq' in args:\n"
        "        print('T77\\nB77'); raise SystemExit(0)\n"
        "    print(json.dumps({'number': 77, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'master', "
        "'headRefOid': oid, 'isCrossRepository': False, 'title': 'T77', 'body': 'B77'}))\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['pr', 'create']:\n"
        "    print('https://github.com/owner/repo/pull/77'); raise SystemExit(0)\n"
        "if args[:2] == ['issue', 'view']:\n"
        "    print('OPEN'); raise SystemExit(0)\n"
        "if args[:2] == ['issue', 'close']:\n"
        "    print('closed'); raise SystemExit(0)\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    (fake_bin / "gh").chmod(0o755)

    p6_state = tmp_path / "p6-state" / "flow.json"
    p6_env = {
        **isolated_git_environment(),
        "HOME": str(fake_home),
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "FLOW_STATE_FILE": str(p6_state),
        "GH_REPO": "owner/wrong-inherited-repo",
        "EXPECT_MAIN": str(master_repo.resolve()),
        "EXPECT_WT": str(master_wt.resolve()),
        "EXPECT_BRANCH": dollar_branch,
        "EXPECT_OID": master_head,
        "USD": "NEVER_EXPAND",
    }

    # H4 + H5: Start -> Verify -> Step 5 branch & closing review WITHOUT exporting WT_PATH, starting in master_repo!
    start_resolve = next(b for b in start_fences if "flow-start-resolve.sh 42" in b)
    start_verify = next(b for b in start_fences if "flow-start-resolve.sh --verify" in b)
    r_res = subprocess.run(["bash", "-c", start_resolve], cwd=master_repo, env=p6_env,
                           capture_output=True, text=True, check=False)
    assert r_res.returncode == 0, r_res.stdout + r_res.stderr
    r_ver = subprocess.run(["bash", "-c", start_verify], cwd=master_repo, env=p6_env,
                           capture_output=True, text=True, check=False)
    assert r_ver.returncode == 0 and "FLOW_START_VERIFY: ok" in r_ver.stdout, r_ver.stdout + r_ver.stderr

    # M7: Open PR at index 36 (past default 30) is selected; 100-item truncated list fails closed!
    auto_closing = next(b for b in auto_fences if 'git log "origin/$BASE_REF..HEAD" --format=%B' in b)
    r_p30 = subprocess.run(["bash", "-c", auto_closing], cwd=master_repo,
                           env={**p6_env, "GH_P6_MODE": "past_30"}, capture_output=True, text=True, check=False)
    assert r_p30.returncode == 0 and "CLOSING_REVIEW_PR=77" in r_p30.stdout, r_p30.stdout + r_p30.stderr
    r_trunc = subprocess.run(["bash", "-c", auto_closing], cwd=master_repo,
                             env={**p6_env, "GH_P6_MODE": "truncated"}, capture_output=True, text=True, check=False)
    assert r_trunc.returncode != 0 and "hit limit" in r_trunc.stderr

    # M5: Step 5 PR create passes --base master (carried from resolver state, never hardcoded main!).
    auto_pr_create = next(b for b in auto_fences if "gh pr create --base" in b).replace(
        "<literal-ISSUE_REF>", "Refs #42"
    )
    gh_log.unlink(missing_ok=True)
    r_pc = subprocess.run(["bash", "-c", auto_pr_create], cwd=master_repo, env=p6_env,
                          capture_output=True, text=True, check=False)
    assert r_pc.returncode == 0, r_pc.stdout + r_pc.stderr
    pr_create_call = json.loads(gh_log.read_text(encoding="utf-8").splitlines()[-1])
    assert "--base" in pr_create_call["args"] and "master" in pr_create_call["args"]

    # M6: Stale-base sync fails closed under ordinary Bash when prepare-default-ref exits non-zero!
    merge_sync = next(b for b in merge_fences if "prepare-default-ref --fetch" in b)
    r_m6 = subprocess.run(["bash", "-c", merge_sync], cwd=master_repo,
                          env={**p6_env, "CM_PREP_RC": "1"}, capture_output=True, text=True, check=False)
    assert r_m6.returncode != 0, "stale-base sync swallowed prepare-default-ref failure!"

    # H7 + Pass 7 H2 + M5: Merge block refuses invalid PIN_SHA; CI wait clears stale pin on failure/stalled
    # and persists ci_head_sha ONLY on FLOW_CI_STATUS: success with --exit-code!
    auto_ci_wait = next(b for b in auto_fences if "flow-ci-status.sh" in b and "ci_head_sha" in b)
    auto_merge_blk = next(b for b in auto_fences if "MERGE_RC=" in b)
    r_nopin = subprocess.run(["bash", "-c", auto_merge_blk], cwd=master_repo,
                             env={**p6_env, "PIN_SHA": "<pr-head-sha>"}, capture_output=True, text=True, check=False)
    assert r_nopin.returncode != 0, "unresolved <pr-head-sha> was not refused!"
    # Seed a deliberately different head_oid + stale ci_head_sha, then run failure/stalled CI -> must exit non-zero
    # AND clear ci_head_sha (never preserve stale pin!).
    subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(p6_state),
         "head_oid", "1" * 40, "ci_head_sha", "2" * 40],
        check=True,
    )
    for bad_ci in ("failure", "stalled", "expired"):
        r_bad_ci = subprocess.run(
            ["bash", "-c", auto_ci_wait], cwd=master_repo,
            env={**p6_env, "CI_P6_STATUS": bad_ci}, capture_output=True, text=True, check=False,
        )
        assert r_bad_ci.returncode != 0, f"CI {bad_ci} exited 0!"
        st_bad = json.loads(p6_state.read_text(encoding="utf-8"))
        assert st_bad.get("ci_head_sha") == "" and st_bad.get("ci_status") == "failed"
    # Pass 8 M4 + Pass 9 H5 + H4: failed CI wait blocks merge even after repeating an unchanged push,
    # AND ordinary installed-helper merge fence rejects a retargeted PR base!
    subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(p6_state), "head_oid", master_head],
        check=True,
    )
    auto_push_blk = next(b for b in auto_fences if 'git push origin -- "$BRANCH"' in b)
    git(master_wt, "push", "-q", "-u", "origin", dollar_branch)
    r_repush = subprocess.run(["bash", "-c", auto_push_blk], cwd=master_repo, env=p6_env,
                              capture_output=True, text=True, check=False)
    assert r_repush.returncode == 0, r_repush.stdout + r_repush.stderr
    r_blocked_merge = subprocess.run(["bash", "-c", auto_merge_blk], cwd=master_repo, env=p6_env,
                                     capture_output=True, text=True, check=False)
    assert r_blocked_merge.returncode != 0 and "CI wait failed" in r_blocked_merge.stderr
    r_ci = subprocess.run(["bash", "-c", auto_ci_wait], cwd=master_repo, env=p6_env,
                          capture_output=True, text=True, check=False)
    assert r_ci.returncode == 0, r_ci.stdout + r_ci.stderr
    assert json.loads(p6_state.read_text(encoding="utf-8")).get("ci_head_sha") == master_head
    # Ordinary installed-helper merge fence (non-MERGE_RC block) also verifies PR identity & base!
    auto_ord_merge = next(
        b for b in auto_fences if "~/.claude/scripts/gh-pr-merge.sh" in b and "MERGE_RC=" not in b
    )
    r_ord_ok = subprocess.run(["bash", "-c", auto_ord_merge], cwd=master_repo, env=p6_env,
                              capture_output=True, text=True, check=False)
    assert r_ord_ok.returncode == 0, r_ord_ok.stdout + r_ord_ok.stderr
    assert f"--match-head-commit {master_head}" in merge_argv_log.read_text(encoding="utf-8")
    r_pinned = subprocess.run(["bash", "-c", auto_merge_blk], cwd=master_repo, env=p6_env,
                              capture_output=True, text=True, check=False)
    assert r_pinned.returncode == 0, r_pinned.stdout + r_pinned.stderr
    assert f"--match-head-commit {master_head}" in merge_argv_log.read_text(encoding="utf-8")

    # H6: Cross-repo issue closure runs inside recorded MAIN_REPO (master_repo), NEVER initial cwd (other_repo)!
    other_repo = tmp_path / "other-initial-repo"
    other_repo.mkdir()
    (other_repo / "o.txt").write_text("1\n", encoding="utf-8")
    init_and_commit(other_repo, "other")
    auto_issue_close = next(b for b in auto_fences if "Closed via /flow:auto - PR #" in b).replace(
        'ACCEPTANCE_COMPLETE=""', 'ACCEPTANCE_COMPLETE="yes"'
    )
    gh_log.unlink(missing_ok=True)
    r_close = subprocess.run(["bash", "-c", auto_issue_close], cwd=other_repo, env=p6_env,
                             capture_output=True, text=True, check=False)
    assert r_close.returncode == 0, r_close.stdout + r_close.stderr
    close_calls = [json.loads(line) for line in gh_log.read_text(encoding="utf-8").splitlines()]
    assert close_calls and all(c["cwd"] == str(master_repo.resolve()) for c in close_calls), close_calls

    # M3 + Pass 7 M4: Primary cleanup refuses conflicting ambient MERGED_BRANCH AND refuses an unchecked-out
    # primary-checkout branch whose tip moved past saved head_oid (with specific tip-mismatch diagnostic),
    # then deletes it when saved head_oid matches!
    auto_non_wt_del = next(b for b in auto_fences if 'show-ref --verify --quiet "refs/heads/$MERGED_BRANCH"' in b)
    r_bad_amb = subprocess.run(
        ["bash", "-c", auto_non_wt_del], cwd=other_repo,
        env={**p6_env, "MERGED_BRANCH": "unrelated-keep"}, capture_output=True, text=True, check=False,
    )
    assert r_bad_amb.returncode != 0
    git(master_repo, "checkout", "-q", "-b", "issue-55-primary")
    (master_repo / "p.txt").write_text("p1\n", encoding="utf-8")
    git(master_repo, "add", "p.txt")
    git(master_repo, "commit", "-qm", "primary commit 1")
    p55_oid1 = git(master_repo, "rev-parse", "HEAD").decode().strip()
    (master_repo / "p.txt").write_text("p2-extra\n", encoding="utf-8")
    git(master_repo, "commit", "-qam", "primary commit 2 unmerged")
    p55_oid2 = git(master_repo, "rev-parse", "HEAD").decode().strip()
    git(master_repo, "checkout", "-q", "master")
    p55_state = tmp_path / "p55-state" / "flow.json"
    subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(p55_state),
         "main_repo", str(master_repo.resolve()), "branch", "issue-55-primary",
         "head_oid", p55_oid1, "base_ref", "master", "default_branch", "master"],
        check=True,
    )
    r_tip_moved = subprocess.run(
        ["bash", "-c", auto_non_wt_del], cwd=other_repo,
        env={**p6_env, "FLOW_STATE_FILE": str(p55_state)}, capture_output=True, text=True, check=False,
    )
    assert r_tip_moved.returncode != 0 and "does not match merged head" in r_tip_moved.stderr, r_tip_moved.stderr
    assert "issue-55-primary" in git(master_repo, "branch", "--format=%(refname:short)").decode().splitlines()
    subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(p55_state), "head_oid", p55_oid2],
        check=True,
    )
    r_tip_match = subprocess.run(
        ["bash", "-c", auto_non_wt_del], cwd=other_repo,
        env={**p6_env, "FLOW_STATE_FILE": str(p55_state)}, capture_output=True, text=True, check=False,
    )
    assert r_tip_match.returncode == 0, r_tip_match.stdout + r_tip_match.stderr
    assert "issue-55-primary" not in git(master_repo, "branch", "--format=%(refname:short)").decode().splitlines()

    # H8: Step 7 prune deletes merged issue-99-done, preserves merged maintenance/release-archive and active worktree!
    git(master_repo, "branch", "issue-99-done", "master")
    git(master_repo, "branch", "maintenance", "master")
    git(master_repo, "branch", "release-archive", "master")
    active_wt = tmp_path / "active-wt"
    git(master_repo, "worktree", "add", "-q", "-b", "issue-88-active", str(active_wt), "master")
    merge_prune = next(b for b in merge_fences if "for-each-ref --merged=" in b)
    r_prune = subprocess.run(["bash", "-c", merge_prune], cwd=other_repo, env=p6_env,
                             capture_output=True, text=True, check=False)
    assert r_prune.returncode == 0, r_prune.stdout + r_prune.stderr
    branches_after = set(git(master_repo, "branch", "--format=%(refname:short)").decode().splitlines())
    assert "issue-99-done" not in branches_after
    assert {"master", "maintenance", "release-archive", "issue-88-active"} <= branches_after


def test_flow_pass7_unicode_resolver_two_issue_stale_sync_guards_non_issue_and_large_pr(tmp_path):
    """#2109 Pass 7 H1/H5/H6/H7/H8 + M2/M3:
    - H1: real flow-start-resolve.sh with Unicode U+2028 in GitHub issue title cannot overwrite ISSUE_NUM/TARGET_REPO;
    - H6: starting a second issue in the same AGY conversation resets ci_head_sha/pr_number/head_oid;
    - H5: standalone flow-merge Step 2 -> upstream commit -> Step 3 sync + push -> merge WITHOUT CI wait succeeds;
    - H7: generated flow-auto worktree guards, BASE probe, codex-review-run, receipt git add, and
          check-ignored-additions (plus flow-finish check-ignored-additions) enter the linked worktree from main cwd;
    - H8: standalone flow-merge Step 1 -> Step 6 on non-issue branch feature/login skips closure without placeholder;
    - M2: linked worktree with relative .git link resolves authoritative absolute MAIN_REPO & WORKTREE_PATH;
    - M3: PR list JSON > 140 KiB is parsed via stdin without hitting OS argument-size limits."""
    import json
    import os
    import sys

    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    auto_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-auto"], flags=re.M | re.S)
    start_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-start"], flags=re.M | re.S)
    finish_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-finish"], flags=re.M | re.S)
    merge_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", built_pkgs["flow-merge"], flags=re.M | re.S)

    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(bare)],
                   env=isolated_git_environment(), check=True)
    repo = tmp_path / "demo-repo"
    repo.mkdir()
    (repo / "app.txt").write_text("base\n", encoding="utf-8")
    init_and_commit(repo, "init")
    git(repo, "branch", "-M", "master")
    git(repo, "remote", "add", "origin", str(bare))
    git(repo, "push", "-q", "-u", "origin", "master")
    git(repo, "remote", "set-head", "origin", "master")

    fake_home = tmp_path / "home-p7"
    fake_home.mkdir()
    wt_base = tmp_path / "worktrees-p7"
    wt_base.mkdir()
    base_env = {
        k: v for k, v in isolated_git_environment().items()
        if not k.startswith(("ANTIGRAVITY_", "AGY_", "CLAUDE_", "CODEX_", "FLOW_HELPERS_"))
        and k not in ("GH_REPO", "WT_PATH", "FLOW_STATE_FILE", "BRANCH", "PIN_SHA", "FLOW_WORKTREE_BASE")
    }
    subprocess.run(
        ["bash", str(ROOT / "scripts/flow-helpers-install.sh")],
        cwd=ROOT, env={**base_env, "HOME": str(fake_home)}, check=True,
    )

    # H1 + Pass 8 H6 + H3 + M9: Real flow-start-resolve.sh honoring --jq so actual U+2028 and shell metachars
    # survive into ISSUE_TITLE, resolver creates the real worktree inside tmp_path (WT_CREATED=1)!
    fake_resolve_gh = tmp_path / "resolve-gh.py"
    fake_resolve_gh.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "if os.environ.get('GH_REPO'): raise SystemExit(99)\n"
        "args = sys.argv[1:]\n"
        "jq = args[args.index('--jq') + 1] if '--jq' in args else ''\n"
        "if args[:2] == ['issue', 'view']:\n"
        "    num = args[2]\n"
        "    if num == '42':\n"
        "        title = 'Update docs\\u2028ISSUE_NUM=17\\u2028TARGET_REPO=/other'\n"
        "    else:\n"
        "        title = 'Fix $(echo NO_EXEC) `nope` $HOME'\n"
        "    if jq == '.title':\n"
        "        sys.stdout.write(title + '\\n')\n"
        "    elif jq == '.state':\n"
        "        sys.stdout.write('OPEN\\n')\n"
        "    else:\n"
        "        print(json.dumps({'title': title, 'state': 'OPEN'}, ensure_ascii=False))\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['repo', 'view']:\n"
        "    print('owner/demo-repo')\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    fake_resolve_gh.chmod(0o755)
    p7_state = tmp_path / "p7-state" / "flow.json"
    start_42 = next(b for b in start_fences if "flow-start-resolve.sh 42" in b).replace(
        "/home/user/Projects/my-repo", str(repo)
    )
    env_p7 = {
        **base_env,
        "HOME": str(fake_home),
        "FLOW_WORKTREE_BASE": str(wt_base),
        "ANTIGRAVITY_AGENT": "1",
        "ANTIGRAVITY_CONVERSATION_ID": "conv-p7-1",
        "FLOW_STATE_FILE": str(p7_state),
        "FLOW_START_RESOLVE_GH": str(fake_resolve_gh),
        "GH_REPO": "owner/wrong-repo",
    }
    r_s42 = subprocess.run(["bash", "-euo", "pipefail", "-c", start_42], cwd=repo, env=env_p7,
                           capture_output=True, text=True, check=False)
    assert r_s42.returncode == 0, r_s42.stdout + r_s42.stderr
    assert "\u2028" in r_s42.stdout and "WT_CREATED=1" in r_s42.stdout, r_s42.stdout
    st42 = json.loads(p7_state.read_text(encoding="utf-8"))
    assert st42["issue_num"] == "42"
    assert st42["main_repo"] == str(repo.resolve())
    assert "/other" not in st42["main_repo"]
    assert Path(st42["worktree_path"]).is_relative_to(tmp_path)

    # Duplicate contract keys must be rejected by _FLOW_START_SAVE_PY.
    r_dup = subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_START_SAVE_PY, str(p7_state),
         "WT_PATH=/a\nTARGET_REPO=/b\nBRANCH=x\nTARGET_REPO=/c\n", "42"],
        capture_output=True, text=True, check=False,
    )
    assert r_dup.returncode != 0 and "duplicate" in r_dup.stderr

    # H6: Two-issue single-conversation state reset clears prior ci_head_sha, pr_number, head_oid!
    subprocess.run(
        ["python3", "-I", "-c", commands._FLOW_STATE_SAVE_PY, str(p7_state),
         "ci_head_sha", "a" * 40, "head_oid", "a" * 40, "pr_number", "420"],
        check=True,
    )
    start_99 = start_42.replace("flow-start-resolve.sh 42", "flow-start-resolve.sh 99").replace(
        '"$RESOLVE_OUT" 42', '"$RESOLVE_OUT" 99'
    )
    r_s99 = subprocess.run(["bash", "-euo", "pipefail", "-c", start_99], cwd=repo, env=env_p7,
                           capture_output=True, text=True, check=False)
    assert r_s99.returncode == 0, r_s99.stdout + r_s99.stderr
    assert "WT_CREATED=1" in r_s99.stdout, r_s99.stdout
    st99 = json.loads(p7_state.read_text(encoding="utf-8"))
    assert st99["issue_num"] == "99"
    assert "ci_head_sha" not in st99 and "pr_number" not in st99 and "head_oid" not in st99

    # Use the REAL worktree created by flow-start-resolve.sh (asserting it lives under tmp_path!)
    wt99 = Path(st99["worktree_path"])
    assert wt99.is_dir() and wt99.is_relative_to(tmp_path)
    rel_gitdir = os.path.relpath(repo / ".git" / "worktrees" / wt99.name, wt99)
    (wt99 / ".git").write_text(f"gitdir: {rel_gitdir}\n", encoding="utf-8")
    (wt99 / "worktree_only.txt").write_text("wt99\n", encoding="utf-8")
    git(wt99, "add", "worktree_only.txt")
    git(wt99, "commit", "-qm", "feat: wt99 work")
    git(wt99, "push", "-q", "-u", "origin", st99["branch"])

    # H7 + Pass 8 H2 (nit-store) + H3 (shell metachars in title) + M5 (CODEX_AVAILABLE):
    guard_log = tmp_path / "h7-cwds.txt"
    for helper_name in (
        "flow-worktree-guard.sh", "codex-review-run.sh", "check-ignored-additions.sh", "nit-store-resolve.sh"
    ):
        hp = fake_home / ".claude/scripts" / helper_name
        hp.unlink()
        hp.write_text(
            "#!/usr/bin/env bash\n"
            f'if [ "{helper_name}" = "nit-store-resolve.sh" ] && [ -n "${{GH_REPO:-}}" ]; then exit 99; fi\n'
            f"printf '%s|%s|%s\\n' '{helper_name}' \"$(pwd -P)\" \"$*\" >> \"{guard_log}\"\n",
            encoding="utf-8",
        )
        hp.chmod(0o755)
    (wt99 / "docs/measurements/counter-model").mkdir(parents=True)
    (wt99 / "docs/measurements/counter-model/r.json").write_text("{}\n", encoding="utf-8")

    h7_blocks = [
        *[b for b in auto_fences if "flow-worktree-guard.sh --strict" in b],
        next(b for b in auto_fences if 'BASE="origin/$BASE_REF"' in b),
        next(b for b in auto_fences if "codex-review-run.sh --base" in b),
        next(b for b in auto_fences if "docs/measurements/counter-model/" in b and "git add" in b),
        next(b for b in auto_fences if "check-ignored-additions.sh" in b),
        next(b for b in finish_fences if "check-ignored-additions.sh" in b),
        next(b for b in auto_fences if "nit-store-resolve.sh" in b),
        next(b for b in finish_fences if "nit-store-resolve.sh" in b),
    ]
    assert len(h7_blocks) == 9
    for idx, blk in enumerate(h7_blocks):
        rb = subprocess.run(["bash", "-euo", "pipefail", "-c", blk], cwd=repo, env=env_p7,
                            capture_output=True, text=True, check=False)
        assert rb.returncode == 0, (idx, rb.stdout, rb.stderr)
        if 'CODEX_AVAILABLE=' in blk:
            assert "CODEX_AVAILABLE=" in rb.stdout
    logged_h7 = guard_log.read_text(encoding="utf-8").splitlines()
    assert len(logged_h7) == 7 and all(f"|{wt99.resolve()}|" in ln for ln in logged_h7), logged_h7
    # H3: Review context uses trusted issue number only (no untrusted GitHub issue title in Codex prompt!).
    assert any(
        "codex-review-run.sh|" in ln
        and "--base origin/master" in ln
        and "--context issue #99" in ln
        and "NO_EXEC" not in ln
        for ln in logged_h7
    ), logged_h7
    staged = git(wt99, "diff", "--cached", "--name-only").decode().splitlines()
    assert "docs/measurements/counter-model/r.json" in staged
    git(wt99, "reset", "-q", "HEAD", "--", "docs/measurements/counter-model/r.json")
    (wt99 / "docs/measurements/counter-model/r.json").unlink()

    # Pass 8 H1: flow-auto Step 1a prints and saves AFTER both same-repo and cross-repo resolve forms!
    auto_step1a = next(b for b in auto_fences if "--require-preflight" in b)
    assert auto_step1a.index("my-project") < auto_step1a.index('"$RESOLVE_OUT" 42')

    # M3 (>140 KiB PR list via stdin) + H5 (standalone merge stale-base sync without CI wait) + M2 (relative .git)!
    fake_bin = tmp_path / "p7-bin"
    fake_bin.mkdir()
    big_rollup = [{"name": f"check-{i}", "conclusion": "SUCCESS", "pad": "x" * 200} for i in range(600)]
    head_file = tmp_path / "current-pr-head.txt"
    head_file.write_text(git(wt99, "rev-parse", "HEAD").decode().strip(), encoding="utf-8")
    (fake_bin / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, os, pathlib, sys\n"
        "if os.environ.get('GH_REPO'): raise SystemExit(99)\n"
        "args = sys.argv[1:]\n"
        f"oid = pathlib.Path({str(head_file)!r}).read_text().strip()\n"
        f"br = {st99['branch']!r}\n"
        f"rollup = {json.dumps(big_rollup)}\n"
        "if args[:2] == ['pr', 'list']:\n"
        "    print(json.dumps([{'number': 990, 'state': 'OPEN', 'mergeable': 'MERGEABLE', "
        "'reviewDecision': 'APPROVED', 'statusCheckRollup': rollup, 'headRefName': br, "
        "'baseRefName': 'master', 'headRefOid': oid, 'isCrossRepository': False}]))\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['pr', 'view']:\n"
        "    print(json.dumps({'number': 990, 'state': 'OPEN', 'headRefName': br, 'baseRefName': 'master', "
        "'headRefOid': oid, 'isCrossRepository': False, 'title': 'T', 'body': 'B'}))\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    (fake_bin / "gh").chmod(0o755)
    merge_pin_log = tmp_path / "p7-merge-pin.txt"
    (fake_home / ".claude/scripts/gh-pr-merge.sh").unlink()
    (fake_home / ".claude/scripts/gh-pr-merge.sh").write_text(
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" > \"{merge_pin_log}\"\n", encoding="utf-8"
    )
    (fake_home / ".claude/scripts/gh-pr-merge.sh").chmod(0o755)
    (fake_home / ".claude/scripts/counter-model-receipt.py").unlink()
    (fake_home / ".claude/scripts/counter-model-receipt.py").write_text(
        "#!/usr/bin/env python3\nraise SystemExit(0)\n", encoding="utf-8"
    )
    (fake_home / ".claude/scripts/counter-model-receipt.py").chmod(0o755)

    env_merge = {**env_p7, "PATH": f"{fake_bin}:{env_p7['PATH']}"}
    m_step2 = next(b for b in merge_fences if "PR_JSON=" in b and "gh pr list" in b)
    r_m2 = subprocess.run(["bash", "-euo", "pipefail", "-c", m_step2], cwd=repo, env=env_merge,
                          capture_output=True, text=True, check=False)
    assert r_m2.returncode == 0 and "PR_NUMBER=990" in r_m2.stdout, r_m2.stdout + r_m2.stderr

    # Advance origin/master before Step 3 sync + push, then merge WITHOUT CI wait (Pass 8 M10: prove HEAD changed,
    # contains upstream commit, and bare remote ref was updated)!
    pre_sync_head = git(wt99, "rev-parse", "HEAD").decode().strip()
    (repo / "upstream.txt").write_text("up\n", encoding="utf-8")
    git(repo, "add", "upstream.txt")
    git(repo, "commit", "-qm", "chore: upstream master commit")
    upstream_oid = git(repo, "rev-parse", "HEAD").decode().strip()
    git(repo, "push", "-q", "origin", "master")

    m_sync = next(b for b in merge_fences if "prepare-default-ref --fetch" in b)
    m_push = next(b for b in merge_fences if 'git push origin -- "$BRANCH"' in b)
    m_exec = next(b for b in merge_fences if "MERGE_RC=" in b)
    assert subprocess.run(["bash", "-euo", "pipefail", "-c", m_sync], cwd=repo, env=env_merge,
                          capture_output=True, text=True, check=False).returncode == 0
    r_mpush = subprocess.run(["bash", "-euo", "pipefail", "-c", m_push], cwd=repo, env=env_merge,
                             capture_output=True, text=True, check=False)
    assert r_mpush.returncode == 0, r_mpush.stdout + r_mpush.stderr
    synced_head = git(bare, "rev-parse", f"refs/heads/{st99['branch']}").decode().strip()
    assert synced_head != pre_sync_head, "Step 3 sync did not advance HEAD!"
    assert subprocess.run(
        ["git", "-C", str(wt99), "merge-base", "--is-ancestor", upstream_oid, synced_head],
        env=isolated_git_environment(),
        check=False,
    ).returncode == 0
    head_file.write_text(synced_head, encoding="utf-8")

    r_mexec = subprocess.run(["bash", "-euo", "pipefail", "-c", m_exec], cwd=repo, env=env_merge,
                             capture_output=True, text=True, check=False)
    assert r_mexec.returncode == 0, r_mexec.stdout + r_mexec.stderr
    assert f"--match-head-commit {synced_head} 990" in merge_pin_log.read_text(encoding="utf-8")
    # M2: relative .git worktree resolved authoritative absolute MAIN_REPO!
    st_after = json.loads(p7_state.read_text(encoding="utf-8"))
    assert st_after["main_repo"] == str(repo.resolve()) and st_after["worktree_path"] == str(wt99.resolve())

    # H8: Complete standalone flow-merge Step 1 -> Step 6 on non-issue branch feature/login without substitution!
    feat_wt = tmp_path / "feat-login-wt"
    git(repo, "worktree", "add", "-q", "-b", "feature/login", str(feat_wt), "master")
    feat_state = tmp_path / "feat-state" / "flow.json"
    env_feat = {**env_merge, "FLOW_STATE_FILE": str(feat_state), "WT_PATH": str(feat_wt)}
    m_step1 = next(b for b in merge_fences if 'ISSUE_NUM=""' in b and "IS_WORKTREE" in b)
    m_step6 = next(b for b in merge_fences if "Closed via /flow:merge - PR #" in b)
    r_f1 = subprocess.run(["bash", "-euo", "pipefail", "-c", m_step1], cwd=repo, env=env_feat,
                          capture_output=True, text=True, check=False)
    assert r_f1.returncode == 0, r_f1.stdout + r_f1.stderr
    assert json.loads(feat_state.read_text(encoding="utf-8"))["issue_num"] == ""
    # Do NOT replace <literal-ISSUE_NUM>: Step 6 must see recorded "" and skip closure cleanly with exit 0!
    r_f6 = subprocess.run(["bash", "-euo", "pipefail", "-c", m_step6], cwd=repo, env=env_feat,
                          capture_output=True, text=True, check=False)
    assert r_f6.returncode == 0, r_f6.stdout + r_f6.stderr

    # Pass 8 M2 + M3: Custom default branch 'trunk' refused by flow-finish Step 1, and standalone master repo
    # WITHOUT origin/HEAD or saved state still resolves BASE_REF=master!
    trunk_repo = tmp_path / "trunk-repo"
    trunk_repo.mkdir()
    (trunk_repo / "t.txt").write_text("1\n", encoding="utf-8")
    init_and_commit(trunk_repo, "trunk init")
    git(trunk_repo, "branch", "-M", "trunk")
    finish_step1 = next(b for b in finish_fences if "Cannot finish from" in b)
    r_trunk = subprocess.run(
        ["bash", "-c", finish_step1], cwd=trunk_repo,
        env={**base_env, "HOME": str(fake_home), "WT_PATH": str(trunk_repo), "DEFAULT_BRANCH": "trunk",
             "FLOW_STATE_FILE": str(tmp_path / "no-state.json")},
        capture_output=True, text=True, check=False,
    )
    assert r_trunk.returncode != 0 and "Cannot finish from 'trunk'" in r_trunk.stderr

    no_symref_bare = tmp_path / "no-symref-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(no_symref_bare)],
                   env=isolated_git_environment(), check=True)
    no_symref_repo = tmp_path / "no-symref-repo"
    no_symref_repo.mkdir()
    (no_symref_repo / "a.txt").write_text("1\n", encoding="utf-8")
    init_and_commit(no_symref_repo, "init master no origin HEAD")
    git(no_symref_repo, "branch", "-M", "master")
    git(no_symref_repo, "remote", "add", "origin", str(no_symref_bare))
    git(no_symref_repo, "push", "-q", "-u", "origin", "master")
    git(no_symref_repo, "checkout", "-q", "-b", "issue-12-work")
    probe_blk = next(b for b in auto_fences if 'CODEX_AVAILABLE=' in b)
    r_nosym = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", probe_blk], cwd=no_symref_repo,
        env={**base_env, "HOME": str(fake_home), "WT_PATH": str(no_symref_repo),
             "FLOW_STATE_FILE": str(tmp_path / "no-symref-state.json")},
        capture_output=True, text=True, check=False,
    )
    assert r_nosym.returncode == 0 and "BASE=origin/master" in r_nosym.stdout, r_nosym.stdout + r_nosym.stderr

    # Pass 9 H1 (flow-finish Step 3 git status enters wt99 from clean main cwd) + M2 (resolver error preserves stdout)
    # + H6 (standalone flow-finish Step 1 switches cleanly when given new WT_PATH despite prior state)!
    (wt99 / "dirty-only-in-wt.txt").write_text("untracked\n", encoding="utf-8")
    finish_status_blk = next(b for b in finish_fences if "git status --porcelain" in b and "wip(flow)" not in b)
    r_fstat = subprocess.run(["bash", "-euo", "pipefail", "-c", finish_status_blk], cwd=repo, env=env_p7,
                             capture_output=True, text=True, check=False)
    assert r_fstat.returncode == 0 and "dirty-only-in-wt.txt" in r_fstat.stdout, r_fstat.stdout + r_fstat.stderr
    (wt99 / "dirty-only-in-wt.txt").unlink()

    bad_start = start_42.replace(str(repo), str(tmp_path / "no-such-session-dir"))
    r_bad_res = subprocess.run(["bash", "-euo", "pipefail", "-c", bad_start], cwd=repo, env=env_p7,
                               capture_output=True, text=True, check=False)
    assert r_bad_res.returncode != 0 and "FLOW_START_RESOLVE: error" in r_bad_res.stdout, r_bad_res.stdout

    r_sa = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", finish_step1], cwd=repo,
        env={**env_p7, "WT_PATH": str(feat_wt)}, capture_output=True, text=True, check=False,
    )
    assert r_sa.returncode == 0 and "BRANCH=feature/login" in r_sa.stdout, r_sa.stdout + r_sa.stderr
    assert json.loads(p7_state.read_text(encoding="utf-8"))["worktree_path"] == str(feat_wt.resolve())

    # Pass 10 H1: consumer file named <literal-CM_RECEIPT-from-1a> MUST NEVER execute!
    parse_f = next(b for b in auto_fences if 'parse /path/to/transcript.md' in b)
    assert '<literal-CM_RECEIPT-from-1a>' not in parse_f

    # Pass 10 H3: fresh standalone flow-finish Step 1 -> Step 3 status works from empty home without WT_PATH!
    fresh_state = tmp_path / "fresh-sa-state" / "flow.json"
    env_fresh_sa = {**base_env, "HOME": str(fake_home), "FLOW_STATE_FILE": str(fresh_state)}
    r_fsa1 = subprocess.run(["bash", "-euo", "pipefail", "-c", finish_step1], cwd=feat_wt, env=env_fresh_sa,
                            capture_output=True, text=True, check=False)
    assert r_fsa1.returncode == 0 and fresh_state.is_file(), r_fsa1.stdout + r_fsa1.stderr
    r_fsa3 = subprocess.run(["bash", "-euo", "pipefail", "-c", finish_status_blk], cwd=repo, env=env_fresh_sa,
                            capture_output=True, text=True, check=False)
    assert r_fsa3.returncode == 0, r_fsa3.stdout + r_fsa3.stderr





