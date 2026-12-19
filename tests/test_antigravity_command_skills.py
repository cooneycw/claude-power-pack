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
    "flow/merge", "flow/start", "flow/status", "flow/sync",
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
                "BRANCH", "ISSUE_NUM", "ISSUE_REF", "CM_RECEIPT",
                "WORKTREE_PATH", "IS_WORKTREE", "MAIN_REPO", "PR_NUMBER", "PR_JSON",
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
    mixed_env = {
        **base_env,
        "HOME": str(fake_home),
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
    step1a_line = next(b.splitlines()[0] for b in auto_fences if "--require-preflight" in b)
    extracted_prefix = step1a_line.split("~/.claude/scripts/flow-start-resolve.sh", 1)[0].strip()
    assert extracted_prefix == "env -u CLAUDE_CODE_SESSION_ID -u CODEX_THREAD_ID -u CLAUDE_PID"

    preflight_proc = subprocess.run(
        ["bash", "-c",
         f'{extracted_prefix} bash "{fake_home / ".claude/scripts/flow-preflight.sh"}" '
         f'--json --repo "{wt}" --harness auto --checks engine'],
        env=mixed_env, capture_output=True, text=True, check=False,
    )
    harness_obs = next(c for c in json.loads(preflight_proc.stdout)["checks"] if c["id"] == "engine")
    assert harness_obs["status"] == "ok" and "agy" in json.dumps(harness_obs).lower()

    # Execute generated flow-start Step 3 --verify block starting from main checkout cwd=target (Pass 3 H2/M2).
    start_fences = re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", start_text, flags=re.M | re.S)
    verify_cmd = (
        next(b for b in start_fences if "--verify 42" in b)
        .replace("/path/to/worktree", str(wt))
        .replace("issue-42-fix-login", "issue-42-fix-issue-17")
    )
    verify_proc = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", verify_cmd],
        cwd=target, env=mixed_env, capture_output=True, text=True, check=False,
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
    )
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
    auto_push_u = next(b for b in auto_fences if "git push -u origin" in b)
    auto_push_plain = next(b for b in auto_fences if "git push origin" in b and "git push -u" not in b)
    r_push1_conflict = subprocess.run(["bash", "-euo", "pipefail", "-c", auto_push_u], cwd=wt, env=subshell_env,
                                      capture_output=True, text=True, check=False)
    assert r_push1_conflict.returncode == 0, r_push1_conflict.stdout + r_push1_conflict.stderr
    assert git(bare_remote, "rev-parse", "refs/heads/main").decode().strip() == main_initial_head
    assert git(bare_remote, "rev-parse", "refs/heads/issue-42-fix-issue-17").decode().strip() == wt_head

    (wt / "change2.txt").write_text("second\n", encoding="utf-8")
    git(wt, "add", "change2.txt")
    git(wt, "-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "-qm", "feat: second")
    wt_head2 = git(wt, "rev-parse", "HEAD").decode().strip()
    unset_branch_env = {k: v for k, v in subshell_env.items() if k != "BRANCH"}
    r_push2_unset = subprocess.run(["bash", "-euo", "pipefail", "-c", auto_push_plain], cwd=wt, env=unset_branch_env,
                                   capture_output=True, text=True, check=False)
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
        proc = subprocess.run(["bash", "-euo", "pipefail", "-c", blk], cwd=wt, env=subshell_env,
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
        "    rows = [\n"
        "        {'number': 100, 'url': 'https://example.test/pr/100', 'state': 'OPEN', 'mergeable': 'MERGEABLE',\n"
        "         'reviewDecision': '', 'statusCheckRollup': [], 'headRefName': head, 'isCrossRepository': True,\n"
        "         'title': 'Fork PR 100', 'body': 'Fork body'},\n"
        "        {'number': 102, 'url': 'https://example.test/pr/102', 'state': 'OPEN', 'mergeable': 'MERGEABLE',\n"
        "         'reviewDecision': '', 'statusCheckRollup': [], 'headRefName': 'other-branch',\n"
        "         'isCrossRepository': False, 'title': 'Other branch PR 102', 'body': 'Other body'},\n"
        "    ]\n"
        "    if head == 'issue-42-fix-issue-17':\n"
        "        if mode == 'merged_only':\n"
        "            rows.append({'number': 99, 'url': 'https://example.test/pr/99', 'state': 'MERGED',\n"
        "                         'mergeable': 'UNKNOWN', 'reviewDecision': 'APPROVED', 'statusCheckRollup': [],\n"
        "                         'headRefName': 'issue-42-fix-issue-17', 'isCrossRepository': False,\n"
        "                         'title': 'Merged PR 99', 'body': 'Body 99'})\n"
        "        elif mode == 'reorder_101_first':\n"
        "            rows.extend([\n"
        "                {'number': 101, 'url': 'https://example.test/pr/101', 'state': 'OPEN',\n"
        "                 'mergeable': 'MERGEABLE', 'reviewDecision': '', 'statusCheckRollup': [],\n"
        "                 'headRefName': 'issue-42-fix-issue-17', 'isCrossRepository': False,\n"
        "                 'title': 'Newer PR 101', 'body': 'Body 101'},\n"
        "                {'number': 99, 'url': 'https://example.test/pr/99', 'state': 'OPEN',\n"
        "                 'mergeable': 'MERGEABLE', 'reviewDecision': '', 'statusCheckRollup': [],\n"
        "                 'headRefName': 'issue-42-fix-issue-17', 'isCrossRepository': False,\n"
        "                 'title': 'Reviewed PR 99', 'body': 'Body 99'},\n"
        "            ])\n"
        "        else:\n"
        "            rows.append({'number': 99, 'url': 'https://example.test/pr/99', 'state': 'OPEN',\n"
        "                         'mergeable': 'MERGEABLE', 'reviewDecision': '', 'statusCheckRollup': [],\n"
        "                         'headRefName': 'issue-42-fix-issue-17', 'isCrossRepository': False,\n"
        "                         'title': 'Reviewed PR 99', 'body': 'Body 99'})\n"
        "    if state == 'open':\n"
        "        rows = [r for r in rows if r['state'] == 'OPEN']\n"
        "    elif state == 'merged':\n"
        "        rows = [r for r in rows if r['state'] == 'MERGED']\n"
        "    emit(rows)\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['pr', 'view']:\n"
        "    num = int(args[2]) if len(args) > 2 and args[2].isdigit() else -1\n"
        "    catalog = {\n"
        "        99: {'number': 99, 'state': 'OPEN', 'headRefName': 'issue-42-fix-issue-17',\n"
        "             'isCrossRepository': False, 'title': 'Reviewed PR 99', 'body': 'Body 99'},\n"
        "        100: {'number': 100, 'state': 'OPEN', 'headRefName': 'issue-42-fix-issue-17',\n"
        "              'isCrossRepository': True, 'title': 'Fork PR 100', 'body': 'Fork body'},\n"
        "        101: {'number': 101, 'state': 'OPEN', 'headRefName': 'issue-42-fix-issue-17',\n"
        "              'isCrossRepository': False, 'title': 'Newer PR 101', 'body': 'Body 101'},\n"
        "        102: {'number': 102, 'state': 'OPEN', 'headRefName': 'other-branch',\n"
        "              'isCrossRepository': False, 'title': 'Other PR 102', 'body': 'Other body'},\n"
        "    }\n"
        "    if num not in catalog:\n"
        "        sys.stderr.write(f'PR {num} not found\\n')\n"
        "        raise SystemExit(1)\n"
        "    emit(catalog[num])\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['pr', 'create']:\n"
        "    sys.stdout.write('https://example.test/pr/99\\n')\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['issue', 'view']:\n"
        "    emit({'state': 'OPEN'})\n"
        "    raise SystemExit(0)\n"
        "if args[:2] == ['issue', 'close']:\n"
        "    sys.stdout.write(f'closed-{args[2]}\\n')\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    (fake_bin / "gh").chmod(0o755)
    gh_env = {**subshell_env, "PATH": f"{fake_bin}:{subshell_env.get('PATH', '')}"}

    # Exercise flow-auto Step 6 PR lookup with conflicting BRANCH=main and unset BRANCH (Pass 4 H1).
    auto_step6_lookup = next(b for b in auto_fences if "gh pr list" in b and "git log" not in b)
    for env_case in (gh_env, {k: v for k, v in gh_env.items() if k != "BRANCH"}):
        r_alook = subprocess.run(["bash", "-euo", "pipefail", "-c", auto_step6_lookup], cwd=wt, env=env_case,
                                 capture_output=True, text=True, check=False)
        assert r_alook.returncode == 0 and "PR_NUMBER=99" in r_alook.stdout, r_alook.stdout + r_alook.stderr

    # Exercise closing-text review across ALL THREE procedures: existing, absent, and failed (Pass 4 H2).
    auto_closing = next(b for b in auto_fences if "git log origin/main..HEAD --format=%B" in b)
    finish_closing = next(b for b in finish_fences if "git log origin/main..HEAD --format=%B" in b)
    merge_closing = next(b for b in merge_fences if "git log origin/main..HEAD --format=%B" in b)

    for label, c_blk in (("auto", auto_closing), ("finish", finish_closing)):
        r_exist = subprocess.run(["bash", "-euo", "pipefail", "-c", c_blk], cwd=wt, env=gh_env,
                                 capture_output=True, text=True, check=False)
        r_absent = subprocess.run(["bash", "-euo", "pipefail", "-c", c_blk], cwd=wt,
                                  env={**gh_env, "FAKE_GH_EMPTY": "1"}, capture_output=True, text=True, check=False)
        r_failed = subprocess.run(["bash", "-c", c_blk], cwd=wt,
                                  env={**gh_env, "FAKE_GH_FAIL": "1"}, capture_output=True, text=True, check=False)
        assert r_exist.returncode == 0 and "Reviewed PR 99" in r_exist.stdout and "Fork PR 100" not in r_exist.stdout, (
            label, r_exist.stdout, r_exist.stderr
        )
        assert r_absent.returncode == 0 and "CLOSING_REVIEW_PR=none" in r_absent.stdout, (label, r_absent.stdout)
        assert r_failed.returncode != 0, f"{label} closing-text block swallowed failed gh lookup!"

    # Exercise flow-finish Step 5 EXISTING_PR lookup and Step 6 + flow-auto Step 5 PR creation with explicit ISSUE_REF.
    finish_pr_block = next(b for b in finish_fences if "EXISTING_PR=" in b)
    r_fin_found = subprocess.run(["bash", "-euo", "pipefail", "-c", finish_pr_block], cwd=wt, env=gh_env,
                                 capture_output=True, text=True, check=False)
    r_fin_empty = subprocess.run(["bash", "-euo", "pipefail", "-c", finish_pr_block], cwd=wt,
                                 env={**gh_env, "FAKE_GH_EMPTY": "1"}, capture_output=True, text=True, check=False)
    r_fin_fail = subprocess.run(["bash", "-c", finish_pr_block], cwd=wt,
                                env={**gh_env, "FAKE_GH_FAIL": "1"}, capture_output=True, text=True, check=False)
    assert r_fin_found.returncode == 0 and '"number": 99' in r_fin_found.stdout or '"number":99' in r_fin_found.stdout
    assert r_fin_empty.returncode == 0 and r_fin_empty.stdout.strip() == "EXISTING_PR=null"
    assert r_fin_fail.returncode != 0

    for label, fences_src in (("auto", auto_fences), ("finish", finish_fences)):
        pr_create_blk = next(b for b in fences_src if "gh pr create" in b).replace(
            "<literal-ISSUE_REF>", "Refs #42"
        )
        gh_log.unlink(missing_ok=True)
        r_prc = subprocess.run(["bash", "-euo", "pipefail", "-c", pr_create_blk], cwd=wt, env=gh_env,
                               capture_output=True, text=True, check=False)
        assert r_prc.returncode == 0, (label, r_prc.stdout, r_prc.stderr)
        logged = [json.loads(line) for line in gh_log.read_text(encoding="utf-8").splitlines()]
        create_call = next(c for c in logged if c[:2] == ["pr", "create"])
        assert any("(Refs #42)" in a for a in create_call) and any("Refs #42" in a for a in create_call), create_call

        # Empty ISSUE_REF (non-issue branch) must omit empty parentheses and dangling Refs #.
        pr_create_empty = next(b for b in fences_src if "gh pr create" in b).replace("<literal-ISSUE_REF>", "")
        gh_log.unlink(missing_ok=True)
        r_prc_empty = subprocess.run(["bash", "-euo", "pipefail", "-c", pr_create_empty], cwd=wt, env=gh_env,
                                     capture_output=True, text=True, check=False)
        assert r_prc_empty.returncode == 0
        empty_call = next(
            c for c in (json.loads(line) for line in gh_log.read_text(encoding="utf-8").splitlines())
            if c[:2] == ["pr", "create"]
        )
        assert all("()" not in a and "Refs #" not in a for a in empty_call), empty_call

    # Exercise flow-merge Step 2 (open, empty, fail, fork-ignored, and already-merged) and literal PR handoff
    # into Step 3 closing-text & Step 3 merge even when gh pr list order later changes to 101 first (Pass 4 M4 + H6).
    merge_step2 = next(b for b in merge_fences if "PR_JSON=" in b and "gh pr list" in b)
    r_m2_found = subprocess.run(["bash", "-euo", "pipefail", "-c", merge_step2], cwd=wt, env=gh_env,
                                capture_output=True, text=True, check=False)
    r_m2_empty = subprocess.run(["bash", "-euo", "pipefail", "-c", merge_step2], cwd=wt,
                                env={**gh_env, "FAKE_GH_EMPTY": "1"}, capture_output=True, text=True, check=False)
    r_m2_fail = subprocess.run(["bash", "-c", merge_step2], cwd=wt,
                               env={**gh_env, "FAKE_GH_FAIL": "1"}, capture_output=True, text=True, check=False)
    r_m2_merged = subprocess.run(["bash", "-euo", "pipefail", "-c", merge_step2], cwd=wt,
                                 env={**gh_env, "FAKE_GH_MODE": "merged_only"},
                                 capture_output=True, text=True, check=False)
    assert r_m2_found.returncode == 0 and "PR_NUMBER=99" in r_m2_found.stdout
    assert r_m2_empty.returncode == 0 and "PR_NUMBER=none" in r_m2_empty.stdout and "PR_JSON=null" in r_m2_empty.stdout
    assert r_m2_fail.returncode != 0
    assert r_m2_merged.returncode == 0 and "PR_NUMBER=99" in r_m2_merged.stdout and '"MERGED"' in r_m2_merged.stdout

    # With FAKE_GH_MODE=reorder_101_first, a fresh branch query would return 101, so Step 3 MUST stick to literal 99
    # and MUST reject fork PR 100 or other-branch PR 102!
    reordered_env = {**gh_env, "FAKE_GH_MODE": "reorder_101_first"}
    m_close_99 = merge_closing.replace("<literal-PR_NUMBER-from-Step-2>", "99")
    r_mc_99 = subprocess.run(["bash", "-euo", "pipefail", "-c", m_close_99], cwd=wt, env=reordered_env,
                             capture_output=True, text=True, check=False)
    assert r_mc_99.returncode == 0 and "Reviewed PR 99" in r_mc_99.stdout and "Newer PR 101" not in r_mc_99.stdout
    for bad_pr in ("100", "102"):
        r_mc_bad = subprocess.run(
            ["bash", "-c", merge_closing.replace("<literal-PR_NUMBER-from-Step-2>", bad_pr)],
            cwd=wt, env=reordered_env, capture_output=True, text=True, check=False,
        )
        assert r_mc_bad.returncode != 0, f"merge closing check accepted mismatched PR {bad_pr}!"
    r_mc_fail = subprocess.run(["bash", "-c", m_close_99], cwd=wt, env={**reordered_env, "FAKE_GH_FAIL": "1"},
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
    merge_exec_blk = (
        next(b for b in merge_fences if "MERGE_RC=" in b)
        .replace("<literal-PR_NUMBER-from-Step-2>", "99")
        .replace("<pr-head-sha>", wt_head2)
    )
    auto_merge_blk = (
        next(b for b in auto_fences if "MERGE_RC=" in b)
        .replace("PR_NUMBER=<literal>", "PR_NUMBER=99")
        .replace("BRANCH=<literal>", "BRANCH=issue-42-fix-issue-17")
        .replace("<pr-head-sha>", wt_head2)
    )
    for label, m_blk in (("merge", merge_exec_blk), ("auto", auto_merge_blk)):
        for expected_rc in (0, 3, 1):
            proc_m = subprocess.run(
                ["bash", "-c", m_blk],
                cwd=wt, env={**reordered_env, "FAKE_MERGE_RC": str(expected_rc)},
                capture_output=True, text=True, check=False,
            )
            assert proc_m.returncode == expected_rc, (label, expected_rc, proc_m.stdout, proc_m.stderr)
            assert f"MERGE_RC={expected_rc}" in proc_m.stdout
            assert f"MERGED_ARGS=--match-head-commit {wt_head2} 99 issue-42-fix-issue-17" in proc_m.stdout

    # Missing-helper refusal (no ~/.claude/scripts/gh-pr-merge.sh, no plugin, no CPP checkout in empty_home).
    no_helper_env = {**reordered_env, "HOME": str(empty_home)}
    for label, m_blk in (("merge", merge_exec_blk), ("auto", auto_merge_blk)):
        proc_m12 = subprocess.run(["bash", "-c", m_blk], cwd=wt, env=no_helper_env,
                                  capture_output=True, text=True, check=False)
        assert proc_m12.returncode == 12, (label, proc_m12.returncode, proc_m12.stdout, proc_m12.stderr)
        assert "MERGE_RC=12" in proc_m12.stdout and "REFUSING: gh-pr-merge.sh is not installed" in proc_m12.stderr
    if real_merge_target is not None:
        stub_merge_helper.unlink()
        stub_merge_helper.symlink_to(real_merge_target)

    # 3f. Worktree re-gate invocation rules & execution starting from main checkout cwd=target (Pass 4 H4).
    for pkg_label, pkg_txt in (("flow-auto", auto_text), ("flow-finish", finish_text), ("flow-merge", merge_text)):
        assert "invoked BARE as a separate call" not in pkg_txt, pkg_label
        assert "never fold it back into a compound" not in pkg_txt, pkg_label
        gate_fences = [
            b for b in re.findall(r"^[ \t]*```bash\n(.*?)\n[ \t]*```[ \t]*$", pkg_txt, flags=re.M | re.S)
            if "flow-finish-gate.sh" in b
        ]
        assert gate_fences, pkg_label
        for gf in gate_fences:
            assert "cd /path/to/worktree &&" in gf, (pkg_label, gf)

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
    auto_regate = [b for b in auto_fences if "flow-finish-gate.sh" in b][-1].replace("/path/to/worktree", str(wt))
    merge_regate = next(b for b in merge_fences if "flow-finish-gate.sh" in b).replace("/path/to/worktree", str(wt))
    for label, rg_cmd in (("auto-regate", auto_regate), ("merge-regate", merge_regate)):
        rg_proc = subprocess.run(["bash", "-euo", "pipefail", "-c", rg_cmd], cwd=target, env=subshell_env,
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

    fin_step1b = next(b for b in finish_fences if "codex-skill-resync.sh" in b).replace("/path/to/worktree", str(wt))
    resync_blocks = [
        ("auto-step5", next(b for b in auto_fences if "codex-skill-resync.sh" in b and "wip(flow)" in b)),
        ("auto-step6", next(b for b in auto_fences if "codex-skill-resync.sh" in b and "wip(flow)" not in b)),
        ("finish-step1b", fin_step1b),
    ]
    for label, rs_blk in resync_blocks:
        rs_proc = subprocess.run(["bash", "-c", rs_blk], cwd=wt, env=subshell_env,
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
    rs_pos = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", resync_blocks[1][1]],
        cwd=cpp_wt, env={**subshell_env, "HOME": str(cpp_home)}, capture_output=True, text=True, check=False,
    )
    assert rs_pos.returncode == 0 and "CODEX_RESYNC: resynced" in rs_pos.stdout, rs_pos.stdout + rs_pos.stderr
    assert verified_resync_marker.read_text(encoding="utf-8").strip() == str(
        cpp_wt.resolve() / "scripts/codex-skill-sync.py"
    )

    # 3h. Complete post-merge cleanup handoff across fresh subshells (Step 4 -> 5a -> 5b -> 5c -> 6 -> 7)
    #     plus non-worktree literal branch deletion ignoring ambient BRANCH=keep-me (Pass 4 H5).
    auto_path_capture = next(b for b in auto_fences if "IS_WORKTREE=" in b and "MAIN_REPO=" in b).replace(
        "/path/to/worktree", str(wt)
    )
    r_apc = subprocess.run(["bash", "-euo", "pipefail", "-c", auto_path_capture], cwd=target, env=subshell_env,
                           capture_output=True, text=True, check=False)
    assert r_apc.returncode == 0
    apc_kv = dict(line.split("=", 1) for line in r_apc.stdout.splitlines() if "=" in line)
    assert apc_kv["IS_WORKTREE"] == "true" and apc_kv["WORKTREE_PATH"] == str(wt.resolve())
    assert apc_kv["MAIN_REPO"] == str(target.resolve()) and apc_kv["BRANCH"] == "issue-42-fix-issue-17"

    step4_block = next(b for b in merge_fences if "MAIN_REPO=" in b and "pull origin main" in b)
    p_step4 = subprocess.run(["bash", "-euo", "pipefail", "-c", step4_block], cwd=wt, env=subshell_env,
                             capture_output=True, text=True, check=False)
    assert p_step4.returncode == 0, p_step4.stdout + p_step4.stderr
    s4_kv = dict(line.split("=", 1) for line in p_step4.stdout.splitlines() if "=" in line)
    assert s4_kv["IS_WORKTREE"] == "true"
    assert s4_kv["WORKTREE_PATH"] == str(wt.resolve())
    assert s4_kv["MAIN_REPO"] == str(target.resolve())
    assert s4_kv["BRANCH"] == "issue-42-fix-issue-17"

    step5a_block = next(
        b for b in merge_fences
        if 'cd "$MAIN_REPO"' in b and "CLEANUP_REFUSED" not in b and "git status" not in b
    ).replace(
        "/path/to/main/repo", s4_kv["MAIN_REPO"]
    )
    p_step5a = subprocess.run(["bash", "-euo", "pipefail", "-c", step5a_block], cwd=tmp_path, env=subshell_env,
                              capture_output=True, text=True, check=False)
    assert p_step5a.returncode == 0 and s4_kv["MAIN_REPO"] in p_step5a.stdout

    step5b_block = (
        next(b for b in merge_fences if "CLEANUP_REFUSED_DIR=" in b)
        .replace("/path/to/main/repo", s4_kv["MAIN_REPO"])
        .replace("/path/to/worktree", s4_kv["WORKTREE_PATH"])
    )
    p_step5b = subprocess.run(["bash", "-euo", "pipefail", "-c", step5b_block], cwd=tmp_path, env=subshell_env,
                              capture_output=True, text=True, check=False)
    assert p_step5b.returncode == 0, p_step5b.stdout + p_step5b.stderr
    assert not wt.exists(), "Step 5b must remove the linked worktree from a fresh shell"

    step5c_block = next(b for b in merge_fences if "git status" in b and "MUST succeed" in b).replace(
        "/path/to/main/repo", s4_kv["MAIN_REPO"]
    )
    p_step5c = subprocess.run(["bash", "-euo", "pipefail", "-c", step5c_block], cwd=tmp_path, env=subshell_env,
                              capture_output=True, text=True, check=False)
    assert p_step5c.returncode == 0 and s4_kv["MAIN_REPO"] in p_step5c.stdout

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

    # Non-worktree branch deletion fence must delete ONLY the literal merged branch, never ambient BRANCH.
    git(target, "branch", "keep-me")
    git(target, "branch", "issue-77-temp")
    non_wt_del = (
        next(b for b in merge_fences if "branch -D" in b)
        .replace("/path/to/main/repo", str(target))
        .replace("<literal-BRANCH>", "issue-77-temp")
    )
    p_del = subprocess.run(["bash", "-euo", "pipefail", "-c", non_wt_del], cwd=tmp_path,
                           env={**subshell_env, "BRANCH": "keep-me"}, capture_output=True, text=True, check=False)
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

    step1c = step1c_raw.replace("/path/to/worktree", str(consumer))
    step2b = step2b_raw.replace("/path/to/worktree", str(consumer))

    # Case 1: No valid CPP candidate -> both Step 1c and Step 2b fail closed without running local modules.
    no_cpp_home = tmp_path / "no-cpp-home"
    no_cpp_home.mkdir()
    env_no_cpp = {
        **uv_child_env(),
        "HOME": str(no_cpp_home),
        "UV_PROJECT_ENVIRONMENT": str(ambient_venv),
        "VIRTUAL_ENV": str(ambient_venv),
    }
    r1_none = subprocess.run(["bash", "-c", step1c], cwd=consumer, env=env_no_cpp,
                             capture_output=True, text=True, check=False)
    r2_none = subprocess.run(["bash", "-c", step2b], cwd=consumer, env=env_no_cpp,
                             capture_output=True, text=True, check=False)
    assert r1_none.returncode != 0 and "FLOW_CI_HOST:" not in r1_none.stdout
    assert r2_none.returncode != 0 and "SECURITY_GATE:" not in r2_none.stdout
    assert not decoy_cicd_marker.exists() and not decoy_sec_marker.exists() and not pth_marker.exists()

    # Case 2: Misleading first candidate at ~/Projects/claude-power-pack carrying name = "claude-power-pack"
    # in a TOML comment and unrelated [tool.lookalike] section, while ~/.claude-power-pack points to
    # owned_cpp_checkout -> both steps MUST skip the lookalike and execute owned_cpp_checkout!
    home_with_lookalike = tmp_path / "home-lookalike"
    lookalike = home_with_lookalike / "Projects/claude-power-pack"
    (lookalike / "lib/cicd").mkdir(parents=True)
    (lookalike / "lib/security").mkdir(parents=True)
    lookalike_marker = tmp_path / "lookalike-executed"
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
    (home_with_lookalike / ".claude-power-pack").symlink_to(owned_cpp_checkout)

    isolated_env = {
        **uv_child_env(),
        "HOME": str(home_with_lookalike),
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
    r1_unconfigured = subprocess.run(["bash", "-c", step1c], cwd=consumer, env=isolated_env,
                                     capture_output=True, text=True, check=False)
    _assert_valid_flow_host_verdict(r1_unconfigured, 2)
    assert "FLOW_CI_HOST: unknown" in r1_unconfigured.stdout

    # Fallback security gate on clean consumer -> genuine scanner runs and reports secrets-scanned=.
    r2_clean = subprocess.run(["bash", "-c", step2b], cwd=consumer, env=isolated_env,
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
    bytes and ownership.json while reporting examined_members=50 against expected_members=55 on deferred MCP."""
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
    # inventory at prior_rev into home2, then advance clean to cur_rev (41 packages, 55 members).
    clean = tmp_path / "source"
    clean.mkdir()
    archive = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True, env=isolated_git_environment(),
    ).stdout
    subprocess.run(["tar", "-x", "-C", str(clean)], input=archive, check=True)
    init_and_commit(clean, "prior")
    prior_rev = Revision(git(clean, "rev-parse", "HEAD").decode().strip(), clean)

    promoted_5 = {"codex/ask", "flow/auto", "flow/finish", "flow/merge", "flow/start"}
    prior_packaged = {k: v for k, v in commands.PACKAGED.items() if k not in promoted_5}
    prior_unavailable = {
        **commands.UNAVAILABLE,
        **{k: Unavailable("pre-#2109 fixture") for k in promoted_5},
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

    # 1. Verify current 41-package install with MCP deferred examines 55/55.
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
    assert cur_row["after"]["expected_members"] == total_members == 55
    assert cur_row["after"]["examined_members"] == 55

    # 2. Verify deferred-MCP upgrade on home2 examines 50/55 and preserves prior installed bytes + ledger.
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
    assert upg_row["after"]["expected_members"] == total_members == 55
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
