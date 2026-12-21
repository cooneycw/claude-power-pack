"""Shared command builder & Qwen Code command-skill tests (#2078)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from lib import antigravity_commands as agy_commands
from lib import qwen_commands as commands
from lib.antigravity_skills import Snapshot, link_parser
from lib.antigravity_skills import build as build_agy
from lib.host_update.driver import inspect, refresh
from lib.host_update.models import AdapterError, Request, Revision
from lib.host_update.qwen import QwenAdapter
from lib.qwen_skills import build, coverage
from lib.skill_command_builder import CONSTRUCTS, Packaged, Unavailable

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (shutil.which("git") and shutil.which("tar")),
                                reason="git and tar required for pinned source")

#: Packaged Qwen command skills (#2078 Slice 1 starter set + Slice 3 cpp/init & cpp/update).
STARTER_SET = {
    "cpp/init", "cpp/update",
    "flow/check", "flow/cleanup", "flow/eli5", "flow/help", "flow/status", "flow/sync",
    "github/issue-close", "github/issue-create", "github/issue-list", "github/issue-update",
    "github/issue-view", "project/next", "security/quick",
}


def git(root: Path, *args: str) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.check_output(["git", "-C", str(root), *args], env=env)


def head() -> Revision:
    return Revision(git(ROOT, "rev-parse", "HEAD").decode().strip(), ROOT)


def source(tmp_path: Path, files: dict[str, bytes]) -> Revision:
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
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + os.devnull,
        "commit", "-qm", "source")
    return Revision(git(root, "rev-parse", "HEAD").decode().strip(), root)


def fixture_build(revision: Revision, packaged, unavailable=None, families=None):
    return build(revision, expected_topics=frozenset({"topic"}), commands={
        "packaged": packaged, "unavailable": unavailable or {}, "families": families or {}})


def test_real_qwen_inventory_packages_exact_starter_set_and_declares_every_other_command():
    keys = commands.command_keys(Snapshot(head()).files)
    assert len(keys) > len(STARTER_SET)
    assert set(commands.PACKAGED) == STARTER_SET
    assert commands.inventory_errors(keys, commands.PACKAGED, commands.UNAVAILABLE,
                                     commands.FAMILY_UNAVAILABLE) == []
    unavailable = dict(commands.unavailable_table(keys))
    assert set(unavailable) == keys - STARTER_SET
    assert all(reason.strip() for reason in unavailable.values())
    for key in ("flow/auto", "flow/register", "flow/wave", "cpp/status"):
        assert key in unavailable, key
    # Circular qwen:* inside Qwen must be explicitly declared unavailable
    qwen_keys = [k for k in keys if k.startswith("qwen/")]
    assert qwen_keys, "expected qwen/* commands in repository"
    for key in qwen_keys:
        assert key in unavailable and "circular inside Qwen" in unavailable[key]
    assert commands.MAPPINGS == {}


def test_antigravity_and_qwen_share_constructs_and_agy_output_is_preserved():
    assert agy_commands.CONSTRUCTS is CONSTRUCTS
    assert commands.CONSTRUCTS is CONSTRUCTS
    revision = head()
    agy_build = build_agy(revision)
    qwen_build = build(revision)
    agy_cmds = {p.name: p for p in agy_build.packages if p.canonical_source.startswith(commands.SOURCE_PREFIX)}
    qwen_cmds = {p.name: p for p in qwen_build.packages if p.canonical_source.startswith(commands.SOURCE_PREFIX)}
    assert set(agy_cmds) == {commands.skill_name(k) for k in agy_commands.PACKAGED}
    assert set(qwen_cmds) == {commands.skill_name(k) for k in STARTER_SET}
    assert set(qwen_cmds) <= set(agy_cmds)
    for name in sorted(qwen_cmds):
        text = qwen_cmds[name].members["SKILL.md"].content.decode("utf-8")
        front, body = text[4:].split("\n---\n", 1)
        meta = yaml.safe_load(front)
        assert meta["name"] == name and meta["description"].strip()
        assert meta["metadata"]["source"] == qwen_cmds[name].canonical_source
        assert meta["metadata"]["cpp"] == {"schema": 1, "revision": revision.commit,
                                           "harness": "qwen", "kind": "command"}
        assert body.startswith(commands.GENERATED_MARKER)
        assert "packaged for Qwen Code" in body
        for _line, target in link_parser().links_in(text):
            assert target.startswith(("https://", "#")), (name, target)


def test_unmapped_claude_construct_refuses_qwen_build(tmp_path: Path):
    revision = source(tmp_path, {".claude/commands/fam/bad.md":
                                 b"# Bad\n\nRun it with `run_in_background: true`.\n"})
    with pytest.raises(AdapterError) as error:
        fixture_build(revision, {"fam/bad": Packaged()})
    assert error.value.exit_code == 1
    assert "Qwen command packaging refused" in str(error.value)
    assert "background-bash" in str(error.value)


def test_acknowledged_construct_and_stale_acknowledgement_on_qwen(tmp_path: Path):
    body = b"# Ok\n\nFallback: `${CLAUDE_PLUGIN_ROOT}/scripts/x.sh`.\n"
    revision = source(tmp_path, {".claude/commands/fam/ok.md": body})
    built = fixture_build(revision, {"fam/ok": Packaged({"claude-plugin-root": "fallback link only"})})
    assert [p.name for p in built.packages] == ["topic", "fam-ok"]
    with pytest.raises(AdapterError, match="stale acknowledgement 'send-message'"):
        fixture_build(revision, {"fam/ok": Packaged({"claude-plugin-root": "fallback link only",
                                                     "send-message": "not present"})})


def test_undeclared_command_is_unknown_for_qwen(tmp_path: Path):
    revision = source(tmp_path, {".claude/commands/fam/a.md": b"# A\n\nAlpha.\n",
                                 ".claude/commands/fam/b.md": b"# B\n\nBeta.\n"})
    with pytest.raises(AdapterError) as error:
        fixture_build(revision, {"fam/a": Packaged()})
    assert error.value.exit_code == 4 and "fam/b: no Qwen disposition" in str(error.value)


def test_topic_only_snapshot_reports_qwen_topic_only_coverage(tmp_path: Path):
    revision = source(tmp_path, {})
    built = build(revision, expected_topics=frozenset({"topic"}))
    assert [p.name for p in built.packages] == ["topic"]
    assert coverage(built) == "qwen-topic-build-only"


def test_command_name_colliding_with_topic_is_refused(tmp_path: Path):
    revision = source(tmp_path, {".claude/skills/fam-a/SKILL.md": b"---\nname: fam-a\ndescription: T\n---\nT\n",
                                 ".claude/commands/fam/a.md": b"# A\n\nAlpha.\n"})
    with pytest.raises(AdapterError, match="collides with a topic"):
        build(revision, expected_topics=frozenset({"topic", "fam-a"}),
              commands={"packaged": {"fam/a": Packaged()}, "unavailable": {}, "families": {}})


def test_qwen_slash_references_and_links_rewritten_in_prose_only(tmp_path: Path):
    body = (b"---\ndescription: Alpha command\nallowed-tools: Bash(git:*)\n---\n# A\n\n"
            b"Then run /fam:b or /fam:c, and read [the guide](../../../docs/guide.md#top).\n\n"
            b"```bash\n/fam:c --flag\n[x](missing.md)\n```\n\nInline `/fam:c` stays.\n")
    revision = source(tmp_path, {".claude/commands/fam/a.md": body,
                                 ".claude/commands/fam/b.md": b"# B\n\nBeta.\n",
                                 ".claude/commands/fam/c.md": b"# C\n\nGamma.\n"})
    built = fixture_build(revision, {"fam/a": Packaged(), "fam/b": Packaged()}, {"fam/c": Unavailable("r")})
    text = {p.name: p for p in built.packages}["fam-a"].members["SKILL.md"].content.decode("utf-8")
    assert "description: Alpha command" in text and "allowed-tools" not in text
    assert "Then run /fam-b or /fam:c (not available on Qwen)," in text
    assert f"(https://github.com/cooneycw/claude-power-pack/blob/{revision.commit}/docs/guide.md#top)" in text
    assert "\n/fam:c --flag\n[x](missing.md)\n" in text
    assert "Inline `/fam:c` stays." in text


def test_qwen_slash_rewriting_does_not_mutate_markdown_link_destinations(tmp_path: Path):
    """Pass 1 finding #9 + Pass 2 finding #6: inline links (including balanced parens and
    angle-bracketed spaced URLs) and single/multi-line reference definitions containing
    /family:cmd must keep their exact URL destinations while prose is rewritten."""
    body = (
        b"---\ndescription: Link destination preservation\n---\n# A\n\n"
        b"Run /fam:b or /fam:c, and see [test](https://example.org/?q=/fam:b), "
        b"[paren](https://example.org/test(x)?q=/fam:b), "
        b"[spaced](<https://example.org/a b?q=/fam:b>), [ref], and [ref2].\n\n"
        b"[ref]: https://example.org/?q=/fam:c\n"
        b"[ref2]:\n  https://example.org/?q=/fam:c\n"
    )
    revision = source(tmp_path, {".claude/commands/fam/a.md": body,
                                 ".claude/commands/fam/b.md": b"# B\n\nBeta.\n",
                                 ".claude/commands/fam/c.md": b"# C\n\nGamma.\n"})
    built = fixture_build(revision, {"fam/a": Packaged(), "fam/b": Packaged()}, {"fam/c": Unavailable("r")})
    text = {p.name: p for p in built.packages}["fam-a"].members["SKILL.md"].content.decode("utf-8")
    assert "Run /fam-b or /fam:c (not available on Qwen)," in text
    assert "[test](https://example.org/?q=/fam:b)" in text
    assert "[paren](https://example.org/test(x)?q=/fam:b)" in text
    assert "[spaced](<https://example.org/a b?q=/fam:b>)" in text
    assert "[ref]: https://example.org/?q=/fam:c" in text
    assert "[ref2]:\n  https://example.org/?q=/fam:c" in text


def test_shared_updater_qwen_adapter_installs_command_skills_and_detects_drift(tmp_path: Path):
    home = tmp_path / "home"
    neighbour = home / ".qwen/skills/my-own-skill/SKILL.md"
    neighbour.parent.mkdir(parents=True)
    neighbour.write_bytes(b"---\nname: my-own-skill\ndescription: mine\n---\nmine\n")
    clean = tmp_path / "source"
    clean.mkdir()
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(clean)], input=archive, check=True)
    git(clean, "init", "-q")
    git(clean, "add", ".")
    git(clean, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + os.devnull,
        "commit", "-qm", "clean source")
    adapter = QwenAdapter(home, selected=True)
    req = Request(Revision(git(clean, "rev-parse", "HEAD").decode().strip(), clean), selected=True)
    assert refresh(adapter, req).exit_code == 0
    installed = home / ".qwen/skills"
    for key in STARTER_SET:
        assert (installed / commands.skill_name(key) / "SKILL.md").is_file(), key
    assert not (installed / "flow-auto").exists()
    assert not (installed / "qwen-auto").exists()
    assert neighbour.read_bytes() == b"---\nname: my-own-skill\ndescription: mine\n---\nmine\n"
    assert inspect(adapter, req).exit_code == 0
    edited = installed / "flow-status/SKILL.md"
    edited.write_bytes(edited.read_bytes() + b"\nhand edit\n")
    assert inspect(adapter, req).exit_code == 1


def test_qwen_readme_lists_exactly_the_packaged_commands():
    text = (ROOT / "qwen/skills/README.md").read_text()
    block = text.split("<!-- qwen-packaged:begin -->", 1)[1].split("<!-- qwen-packaged:end -->", 1)[0]
    rows = re.findall(r"^- `/([a-z-]+):([a-z0-9-]+)` - `([a-z0-9-]+)`$", block, re.M)
    assert rows, "the Qwen README's packaged list did not parse"
    assert {f"{f}/{c}" for f, c, _ in rows} == set(commands.PACKAGED)
    assert all(name == f"{f}-{c}" for f, c, name in rows)
