"""Command-derived AGY skills (#2056): inventory, construct policy, rewrites, install."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from lib import antigravity_commands as commands
from lib.antigravity_commands import Packaged, Unavailable
from lib.antigravity_skills import Snapshot, build, coverage, link_parser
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
    "flow/merge", "flow/start", "flow/status", "flow/sync",
    "github/issue-close", "github/issue-create", "github/issue-list", "github/issue-update",
    "github/issue-view", "project/next", "security/quick",
}


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def head():
    return Revision(git(ROOT, "rev-parse", "HEAD").decode().strip(), ROOT)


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
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
        "commit", "-qm", "source")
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
    for key in ("flow/register", "flow/wave", "flow/deploy", "flow/doctor", "flow/repair",
                "cpp/status", "codex/exec", "codex/auto", "codex/status", "codex/help"):
        assert key in unavailable, key
    for key in ("codex/exec", "codex/auto", "codex/status", "codex/help"):
        assert "codex/ask and codex/code_review" in unavailable[key], key
    assert "#2057" in unavailable["flow/register"]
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
    assert "codex-exec" not in expected and "flow-register" not in expected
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
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(clean)], input=archive, check=True)
    git(clean, "init", "-q")
    git(clean, "add", ".")
    git(clean, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
        "commit", "-qm", "clean source")
    adapter = AntigravityAdapter(home, selected=True)
    request = Request(Revision(git(clean, "rev-parse", "HEAD").decode().strip(), clean), selected=True)
    assert refresh(adapter, request).exit_code == 0
    installed = home / ".gemini/config/skills"
    for key in RULED:
        assert (installed / commands.skill_name(key) / "SKILL.md").is_file(), key
    assert not (installed / "flow-register").exists()
    assert not (installed / "flow-wave").exists()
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
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(clean)], input=archive, check=True)
    git(clean, "init", "-q")
    git(clean, "add", ".")
    git(clean, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false",
        "commit", "-qm", "clean source")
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


def test_wave_command_reasons_state_the_measured_capability_and_the_missing_mapping():
    """#2109 final-head LOW: the unavailable-table reader gets both wave reasons with the #2057
    measurement and the remaining limitation, not the obsolete 'no measured AGY equivalent'."""
    table = dict(commands.unavailable_table(commands.command_keys(Snapshot(head()).files)))
    for key in ("flow/register", "flow/wave"):
        reason = table[key]
        assert "#2057 measured AGY messaging and background run_command" in reason, reason
        assert "no approved AGY mapping" in reason, reason
        assert "no measured AGY equivalent" not in reason, reason


def test_promoted_commands_enforce_occurrence_bounds_in_production_and_reject_mixed_injections(tmp_path):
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
    # 6. Full build_commands path also refuses a description-only tool instruction (exit 1).
    bad_auto = (
        b"---\ndescription: Use TodoWrite to log tasks.\n---\n"
        + (ROOT / ".claude/commands/flow/auto.md").read_bytes()
    )
    snap_base = Snapshot(head())
    wt_files = {
        rel: (ROOT / rel).read_bytes()
        for rel in snap_base.files
        if rel.startswith((".claude/commands/", "docs/", "scripts/", "charters/")) and (ROOT / rel).is_file()
    }
    wt_files[".claude/commands/flow/auto.md"] = bad_auto
    rev = source(tmp_path / "bad-auto-desc", wt_files)
    with pytest.raises(AdapterError) as exc_info:
        commands.build_commands(Snapshot(rev), rev.commit, link_parser(Snapshot(rev)))
    assert exc_info.value.exit_code == 1 and "claude-tool-name" in str(exc_info.value)


def test_generated_flow_auto_renders_agy_capabilities_scope_and_eli5_lookup_and_fails_on_anchor_drift(tmp_path):
    """#2109 Pass 1 M1 + L1: generated flow-auto/SKILL.md renders AGY's #2057-measured search_web and
    run_command capabilities, show agy, Claude/Codex/AGY scope, and ~/.gemini/config/skills/flow-eli5/SKILL.md."""
    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    auto_skill = built_pkgs["flow-auto"]
    assert "driven from a Claude,\nCodex, or Antigravity (AGY) session" in auto_skill
    assert "WebFetch / WebSearch are available for live sources" not in auto_skill
    assert "AGY native `search_web` is available for live sources (measured in `agy 1.5.30`, #2057)" in auto_skill
    assert "AGY `run_command` reaches docker/kubectl/terraform directly" in auto_skill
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


def test_real_packaged_codex_ask_skill_renders_stream_capture_and_guarded_relay():
    """#2109 Pass 1 L3: verify the real default-inventory codex-ask package directly."""
    built_pkgs = {p.name: p.members["SKILL.md"].content.decode("utf-8") for p in build(head()).packages}
    ask_skill = built_pkgs["codex-ask"]
    assert "--json" in ask_skill and "stream.jsonl" in ask_skill
    assert "codex-ask-relay" in ask_skill
    assert '${CLAUDE_PLUGIN_ROOT:+${CLAUDE_PLUGIN_ROOT}/scripts/counter-model-receipt.py}' in ask_skill
    assert "/flow:repair (not available on AGY)" in ask_skill or "`/flow:repair`" in ask_skill


def test_setup_doc_package_and_member_counts_match_real_build_and_deferred_mcp_upgrade_semantics(tmp_path):
    """#2109 Pass 1 M3 + L4: docs/ANTIGRAVITY_SETUP.md matches real build counts and accurately
    distinguishes examined_members on an already-current install vs a prior-inventory upgrade when MCP is deferred."""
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

    # Seed a pre-#2109 36-package (50-member) install, then defer mcp_config.json during upgrade to 41/55.
    clean = tmp_path / "source"
    clean.mkdir()
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(clean)], input=archive, check=True)
    git(clean, "init", "-q")
    git(clean, "add", ".")
    git(clean, "-c", "user.name=F", "-c", "user.email=f@e.invalid", "-c", "commit.gpgsign=false",
        "commit", "-qm", "cur")
    cur_rev = Revision(git(clean, "rev-parse", "HEAD").decode().strip(), clean)

    home = tmp_path / "home"
    (home / ".gemini/config").mkdir(parents=True)
    adapter = AntigravityAdapter(home, selected=True)
    assert adapter.mcp_merge().exit_code == 0
    assert refresh(adapter, Request(cur_rev, selected=True)).exit_code == 0
    import json
    import os
    import sys

    env = {**os.environ, "HOME": str(home), "CPP_DEFER_SURFACES": "~/.gemini/config/mcp_config.json"}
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
    assert cur_row["after"]["expected_members"] == total_members == 55
    assert cur_row["after"]["examined_members"] == 55

    # Remove the 5 newly promoted packages from disk + ownership ledger to simulate an existing 36-package install.
    skills_dir = home / ".gemini/config/skills"
    ledger_path = skills_dir / ".cpp-managed/ownership.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    for pkg_name in ("codex-ask", "flow-auto", "flow-finish", "flow-merge", "flow-start"):
        shutil.rmtree(skills_dir / pkg_name)
        ledger["adapters"]["antigravity"].pop(pkg_name)
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")

    # Deferring mcp_config.json on the 36-package install examines 50 present members against 55 expected.
    proc = subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/cpp-host-update.py"), "refresh",
            "--source-root", str(clean), "--home", str(home), "--revision", cur_rev.commit,
            "--select", "antigravity", "--only-selected", "--json",
        ],
        env=env, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    agy_row = next(r for r in json.loads(proc.stdout)["results"] if r["harness"] == "antigravity")
    assert agy_row["action"] == "refused"
    assert agy_row["after"]["expected_members"] == total_members == 55
    assert agy_row["after"]["examined_members"] == 50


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
