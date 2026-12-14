"""Qwen Code skill builder, CLI, and host copy-adapter tests (#2078)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from lib.antigravity_skills import TOPICS
from lib.host_update.driver import refresh
from lib.host_update.host import DEFERRED, INCLUDED, registry, run_host
from lib.host_update.models import AdapterError, Request, Revision
from lib.host_update.qwen import QwenAdapter
from lib.qwen_commands import PACKAGED, skill_name
from lib.qwen_skills import BuildAdapter, build, coverage, manifest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/qwen-skill-sync.py"
HOST_CLI = ROOT / "scripts/cpp-host-update.py"
pytestmark = pytest.mark.skipif(not (shutil.which("git") and shutil.which("tar")),
                                reason="git and tar required for pinned source")


def git(root: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.check_output(["git", "-C", str(root), *args], env=env).decode().strip()


def clean_checkout(tmp_path: Path, name: str = "source") -> tuple[Path, Revision]:
    source = tmp_path / name
    source.mkdir()
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(source)], input=archive, check=True)
    for rel in (
        "lib/skill_command_builder.py",
        "lib/antigravity_commands.py",
        "lib/antigravity_skills.py",
        "lib/qwen_commands.py",
        "lib/qwen_skills.py",
        "lib/host_update/qwen.py",
        "lib/host_update/host.py",
        "lib/host_update/source.py",
        "scripts/cpp-host-update.py",
        "scripts/qwen-skill-sync.py",
    ):
        src = ROOT / rel
        dst = source / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())
        dst.chmod(0o755 if src.stat().st_mode & 0o111 else 0o644)
    git(source, "init", "-q")
    git(source, "config", "user.name", "Fixture")
    git(source, "config", "user.email", "fixture@example.invalid")
    git(source, "config", "commit.gpgsign", "false")
    git(source, "config", "core.hooksPath", os.devnull)
    git(source, "config", "gc.auto", "0")
    git(source, "add", ".")
    git(source, "commit", "-qm", "clean qwen source")
    return source, Revision(git(source, "rev-parse", "HEAD"), source)


def test_qwen_registered_in_host_update_and_removed_from_deferred():
    assert "qwen" in INCLUDED
    assert "qwen" not in DEFERRED
    assert INCLUDED.index("qwen") == 3
    assert INCLUDED[-1] == "claude-links"


def test_qwen_build_is_deterministic_and_tags_qwen_harness(tmp_path: Path):
    _source, revision = clean_checkout(tmp_path)
    first = build(revision)
    second = build(revision)
    assert first == second
    assert coverage(first) == "qwen-topic-and-command-build"
    assert len(first.packages) == len(TOPICS) + len(PACKAGED)
    parsed_manifest = json.loads(manifest(first))
    assert parsed_manifest["schema"] == 1
    assert parsed_manifest["revision"] == revision.commit
    assert parsed_manifest["manifest_sha256"] == first.manifest_sha256
    for pkg in first.packages:
        text = pkg.members["SKILL.md"].content.decode("utf-8")
        front, _body = text[4:].split("\n---\n", 1)
        meta = yaml.safe_load(front)
        assert meta["metadata"]["cpp"]["harness"] == "qwen"
        assert meta["metadata"]["cpp"]["revision"] == revision.commit


def test_qwen_build_adapter_refuses_lexical_and_physical_source_overlap(tmp_path: Path):
    source, revision = clean_checkout(tmp_path)
    req = Request(revision, selected=True)
    # Lexical overlap inside canonical source (outside qwen/skills)
    with pytest.raises(AdapterError, match="overlaps canonical source"):
        BuildAdapter(source / "docs").preflight(req)
    # Physical overlap via symlink pointing into canonical source
    alias = tmp_path / "sneaky-alias"
    alias.symlink_to(source / "docs", target_is_directory=True)
    with pytest.raises(AdapterError, match="overlaps canonical source"):
        BuildAdapter(alias).preflight(req)
    # Symlinked qwen/skills pointing outside canonical source is refused
    outside = tmp_path / "outside"
    outside.mkdir()
    qwen_dir = source / "qwen"
    qwen_dir.mkdir(exist_ok=True)
    bad_skills = qwen_dir / "skills"
    if bad_skills.exists():
        shutil.rmtree(bad_skills)
    bad_skills.symlink_to(outside, target_is_directory=True)
    with pytest.raises(AdapterError, match="alias refused"):
        BuildAdapter(source / "qwen/skills").preflight(req)


def test_qwen_skill_sync_cli_write_check_drift_and_pythonoptimize(tmp_path: Path):
    source, revision = clean_checkout(tmp_path)
    out = tmp_path / "qwen-out"
    env = dict(os.environ, PYTHONOPTIMIZE="1")
    write_res = subprocess.run(
        [sys.executable, str(CLI), "--write", "--source-root", str(source),
         "--revision", revision.commit, "--output-root", str(out), "--json"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    assert write_res.returncode == 0, write_res.stderr + write_res.stdout
    assert "QWEN_SKILLS: current" in write_res.stderr
    payload = json.loads(write_res.stdout)
    assert payload["coverage"] == "qwen-topic-and-command-build"
    assert payload["results"][0]["after"]["expected_packages"] == len(TOPICS) + len(PACKAGED)

    check_res = subprocess.run(
        [sys.executable, str(CLI), "--check", "--source-root", str(source),
         "--revision", revision.commit, "--output-root", str(out), "--json"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    assert check_res.returncode == 0, check_res.stderr
    assert "QWEN_SKILLS: current" in check_res.stderr

    # Mutate one generated guide -> --check must detect drift (exit 1) without mutating
    guide = out / "python-packaging/references/docs/skills/python-packaging.md"
    guide.write_bytes(b"tampered")
    drift_res = subprocess.run(
        [sys.executable, str(CLI), "--check", "--source-root", str(source),
         "--revision", revision.commit, "--output-root", str(out)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    assert drift_res.returncode == 1
    assert "QWEN_SKILLS: failure" in drift_res.stderr
    assert guide.read_bytes() == b"tampered"


def test_qwen_adapter_install_foreign_preservation_no_symlinks_and_confinement(tmp_path: Path):
    source, revision = clean_checkout(tmp_path)
    home = tmp_path / "home"
    # Pre-plant a foreign skill and credential file under ~/.qwen/
    foreign = home / ".qwen/skills/personal-helper/SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_bytes(b"---\nname: personal-helper\ndescription: user owned\n---\nKeep me.\n")
    creds = home / ".qwen/oauth_creds.json"
    creds.write_bytes(b'{"secret":"never-read"}\n')
    creds.chmod(0o000)
    try:
        # Without --select and with only foreign skill, QwenAdapter is not-applicable (exit 5)
        unselected = run_host(registry(home), Request(revision))
        assert unselected.exit_code == 5
        assert all(not row.selected for row in unselected.results)

        # Explicit selection installs 18 topics + 13 commands as real copies (zero symlinks)
        adapter = QwenAdapter(home, selected=True)
        res = refresh(adapter, Request(revision, selected=True))
        assert res.exit_code == 0, res
        skills_root = home / ".qwen/skills"
        for topic in TOPICS:
            assert (skills_root / topic / "SKILL.md").is_file()
            assert not (skills_root / topic / "SKILL.md").is_symlink()
        for key in PACKAGED:
            skill_path = skills_root / skill_name(key) / "SKILL.md"
            assert skill_path.is_file() and not skill_path.is_symlink()
        assert foreign.read_bytes() == b"---\nname: personal-helper\ndescription: user owned\n---\nKeep me.\n"
        assert not (home / ".agents").exists()

        # Subsequent auto-discovery without --select finds Qwen via ledger and verifies current
        auto = run_host(registry(home), Request(revision), verify_only=True)
        qwen_row = next(r for r in auto.results if r.harness == "qwen")
        assert auto.exit_code == 0 and qwen_row.selected and qwen_row.after.state == "current"
    finally:
        creds.chmod(0o600)


def test_qwen_adapter_prefix_symlink_and_physical_overlap_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source, revision = clean_checkout(tmp_path)
    home, outside = tmp_path / "home", tmp_path / "outside"
    home.mkdir()
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_bytes(b"untouched")
    (home / ".qwen").symlink_to(outside, target_is_directory=True)

    def forbidden(*args, **kwargs):
        raise AssertionError("Git reached before Qwen prefix symlink refusal")

    monkeypatch.setattr("lib.host_update.driver._source_git", forbidden)
    res = refresh(QwenAdapter(home, selected=True), Request(revision, selected=True))
    assert res.exit_code == 1 and res.after.state == "unmanaged"
    assert sentinel.read_bytes() == b"untouched"

    # Physical overlap via symlinked home pointing inside source
    alias_home = tmp_path / "alias-home"
    alias_home.symlink_to(source, target_is_directory=True)
    with pytest.raises(AdapterError, match="overlap"):
        QwenAdapter(alias_home, selected=True).preflight(Request(revision, selected=True))


def test_qwen_adapter_legacy_source_recognizes_topics_and_commands_and_refuses_mismatch():
    adapter = QwenAdapter(Path("/tmp/unused-qwen-home"))
    valid_topic = b"---\nname: boot\nmetadata:\n  source: claude-power-pack/.claude/skills/boot\n---\nbody\n"
    valid_cmd = (
        b"---\nname: flow-status\nmetadata:\n"
        b"  source: claude-power-pack/.claude/commands/flow/status.md\n---\nbody\n"
    )
    foreign = b"---\nname: my-skill\nmetadata:\n  source: someone-else/my-skill\n---\nbody\n"
    mismatched_cmd = (
        b"---\nname: flow-other\nmetadata:\n"
        b"  source: claude-power-pack/.claude/commands/flow/status.md\n---\nbody\n"
    )
    mismatched_topic = b"---\nname: boot\nmetadata:\n  source: claude-power-pack/.claude/skills/other\n---\nbody\n"
    assert adapter.legacy_source("boot", valid_topic) is True
    assert adapter.legacy_source("flow-status", valid_cmd) is True
    assert adapter.legacy_source("my-skill", foreign) is False
    with pytest.raises(AdapterError, match="disagree"):
        adapter.legacy_source("flow-other", mismatched_cmd)
    with pytest.raises(AdapterError, match="disagree"):
        adapter.legacy_source("boot", mismatched_topic)
