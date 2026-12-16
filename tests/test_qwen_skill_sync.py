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
        "lib/host_update/antigravity.py",
        "lib/host_update/codex.py",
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


def test_symlinked_default_output_cannot_authorize_canonical_source_via_alias(tmp_path: Path):
    """Pass 1 finding #2: if default qwen/skills is symlinked to docs/skills, an explicit
    alias resolving to docs/skills must still be refused as overlapping canonical source."""
    source, revision = clean_checkout(tmp_path)
    req = Request(revision, selected=True)
    qwen_dir = source / "qwen"
    qwen_dir.mkdir(exist_ok=True)
    default_skills = qwen_dir / "skills"
    if default_skills.exists():
        shutil.rmtree(default_skills)
    default_skills.symlink_to(source / "docs/skills", target_is_directory=True)
    explicit_alias = tmp_path / "explicit-docs-alias"
    explicit_alias.symlink_to(source / "docs/skills", target_is_directory=True)
    with pytest.raises(AdapterError, match="overlaps canonical source"):
        BuildAdapter(explicit_alias).preflight(req)
    with pytest.raises(AdapterError, match="overlaps canonical source"):
        BuildAdapter(default_skills).preflight(req)


@pytest.mark.parametrize("via_env", [False, True], ids=["cli-flag", "env-var"])
@pytest.mark.parametrize("kind", ["lexical-dotdot", "symlink-dotdot"])
def test_qwen_equivalent_deferred_paths_block_refresh_and_verify(tmp_path: Path, via_env: bool, kind: str):
    """Pass 1 finding #1: lexical (~/.qwen/../.qwen/skills) and physical
    (~/shortcut/../skills) deferred paths must defer Qwen via both CLI and env."""
    source, _revision = clean_checkout(tmp_path)
    home = tmp_path / "home"
    (home / ".qwen/skills").mkdir(parents=True)
    if kind == "lexical-dotdot":
        deferred = "~/.qwen/../.qwen/skills"
    else:
        # ~/shortcut -> ~/.qwen/skills, so realpath(~/shortcut/../skills) == ~/.qwen/skills
        (home / "shortcut").symlink_to(home / ".qwen/skills", target_is_directory=True)
        deferred = "~/shortcut/../skills"
    env = {k: v for k, v in os.environ.items() if k != "CPP_DEFER_SURFACES"}
    cmd = [sys.executable, str(HOST_CLI), "refresh", "--source-root", str(source),
           "--home", str(home), "--select", "qwen", "--json"]
    if via_env:
        env["CPP_DEFER_SURFACES"] = deferred
    else:
        cmd += ["--defer-surface", deferred]
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
    assert res.returncode == 1, res.stdout + res.stderr
    report = json.loads(res.stdout)
    qwen_row = next(r for r in report["results"] if r["harness"] == "qwen")
    assert qwen_row["action"] == "refused"
    assert "deferred" in qwen_row["reason"].lower()
    assert not (home / ".qwen/skills/boot").exists()


def test_qwen_foreign_sibling_symlinks_do_not_break_refresh_or_verify(tmp_path: Path):
    """Pass 1 finding #3: foreign dir symlinks and foreign dirs with symlinked SKILL.md
    are skipped during legacy discovery without breaking refresh/verify, while replacing
    an expected CPP package with a symlink is still refused."""
    source, revision = clean_checkout(tmp_path)
    home = tmp_path / "home"
    external_dir = tmp_path / "ext-skill"
    external_dir.mkdir()
    (external_dir / "SKILL.md").write_text("---\nname: user-kit\ndescription: ext\n---\next\n", encoding="utf-8")
    external_file = tmp_path / "ext-skill.md"
    external_file.write_text("---\nname: user-dir\ndescription: ext\n---\next\n", encoding="utf-8")

    skills = home / ".qwen/skills"
    skills.mkdir(parents=True)
    (skills / "user-kit").symlink_to(external_dir, target_is_directory=True)
    (skills / "user-dir").mkdir()
    (skills / "user-dir/SKILL.md").symlink_to(external_file)

    adapter = QwenAdapter(home, selected=True)
    res = refresh(adapter, Request(revision, selected=True))
    assert res.exit_code == 0, res
    assert (skills / "user-kit").is_symlink()
    assert (skills / "user-dir/SKILL.md").is_symlink()
    verify = run_host(registry(home), Request(revision), verify_only=True)
    assert verify.exit_code == 0, verify

    # Replacing an owned CPP package with a symlink MUST still be refused
    shutil.rmtree(skills / "boot")
    (skills / "boot").symlink_to(external_dir, target_is_directory=True)
    bad = run_host(registry(home), Request(revision), verify_only=True)
    qwen_row = next(r for r in bad.results if r.harness == "qwen")
    assert bad.exit_code == 1 and qwen_row.after.state == "unmanaged"


@pytest.mark.parametrize("aliased", [False, True], ids=["direct-tmpdir", "aliased-tmpdir"])
def test_readonly_verify_never_writes_scratch_into_protected_tmpdir(tmp_path: Path, aliased: bool):
    """Pass 1 finding #4: direct or symlink-aliased TMPDIR pointing inside pristine managed
    `boot` must not mutate `boot` (or its mtime) during qwen-skill-sync --check or
    cpp-host-update verify."""
    source, revision = clean_checkout(tmp_path)
    out = tmp_path / "qwen-out"
    home = tmp_path / "home"
    # 1. Seed standalone build output & host install cleanly. A failed seed
    # names its reason (issue #2108: CI kept only a truncated exit 4).
    built = subprocess.run(
        [sys.executable, str(CLI), "--write", "--source-root", str(source),
         "--revision", revision.commit, "--output-root", str(out)],
        capture_output=True, text=True, timeout=120,
    )
    assert built.returncode == 0, f"qwen-skill-sync --write seed failed: {built.stdout}\n{built.stderr}"
    seeded = subprocess.run(
        [sys.executable, str(HOST_CLI), "refresh", "--source-root", str(source),
         "--home", str(home), "--select", "qwen", "--json"],
        capture_output=True, text=True, timeout=120,
    )
    assert seeded.returncode == 0, f"cpp-host-update refresh seed failed: {seeded.stdout}\n{seeded.stderr}"

    for label, cmd, boot_dir in (
        (
            "qwen-skill-sync",
            [sys.executable, str(CLI), "--check", "--source-root", str(source),
             "--revision", revision.commit, "--output-root", str(out), "--json"],
            out / "boot",
        ),
        (
            "cpp-host-update",
            [sys.executable, str(HOST_CLI), "verify", "--source-root", str(source),
             "--home", str(home), "--json"],
            home / ".qwen/skills/boot",
        ),
    ):
        tmpdir = boot_dir
        if aliased:
            tmpdir = tmp_path / f"alias-{label}"
            tmpdir.symlink_to(boot_dir, target_is_directory=True)
        before_mtime = boot_dir.stat().st_mtime_ns
        before_entries = sorted(p.name for p in boot_dir.iterdir())
        env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "TEMP", "TMP")}
        env["TMPDIR"] = str(tmpdir)
        res = subprocess.run(cmd, cwd=boot_dir, env=env, capture_output=True, text=True, timeout=120)
        assert res.returncode == 0, f"{label} failed: {res.stdout}\n{res.stderr}"
        assert boot_dir.stat().st_mtime_ns == before_mtime, f"{label} mutated boot mtime_ns"
        assert sorted(p.name for p in boot_dir.iterdir()) == before_entries


def test_qwen_skill_sync_traversal_output_root_emits_structured_json_without_traceback(tmp_path: Path):
    """Pass 1 finding #8: traversal-shaped --output-root emits clean JSON + QWEN_SKILLS
    verdict with zero uncaught traceback."""
    source, revision = clean_checkout(tmp_path)
    bad_output = tmp_path / "alias" / ".." / "docs"
    res = subprocess.run(
        [sys.executable, str(CLI), "--check", "--source-root", str(source),
         "--revision", revision.commit, "--output-root", str(bad_output), "--json"],
        capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 1, res.stdout + res.stderr
    assert "Traceback" not in res.stderr and "Traceback" not in res.stdout
    assert "QWEN_SKILLS: failure" in res.stderr
    payload = json.loads(res.stdout)
    assert payload["exit_code"] == 1
    assert payload["coverage"] == "qwen-build-unexamined"
    assert payload["results"][0]["after"]["state"] == "unmanaged"


@pytest.mark.timeout(240)
def test_combined_agy_codex_qwen_verify_isolates_scratch_from_protected_tmpdir(tmp_path: Path):
    """Pass 2 finding #1: when AGY, Codex, and Qwen are installed together and TMPDIR points
    inside Qwen's managed `boot`, neither pinned_source nor any builder writes scratch files
    into `boot`."""
    source, _revision = clean_checkout(tmp_path)
    home = tmp_path / "home"
    seed = subprocess.run(
        [sys.executable, str(HOST_CLI), "refresh", "--source-root", str(source),
         "--home", str(home), "--select", "antigravity", "--select", "codex", "--select", "qwen", "--json"],
        capture_output=True, text=True, timeout=180,
    )
    assert seed.returncode == 0, seed.stdout + seed.stderr
    boot_dir = home / ".qwen/skills/boot"
    before_mtime = boot_dir.stat().st_mtime_ns
    before_entries = sorted(p.name for p in boot_dir.iterdir())
    env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "TEMP", "TMP")}
    env["TMPDIR"] = str(boot_dir)
    verify = subprocess.run(
        [sys.executable, str(HOST_CLI), "verify", "--source-root", str(source),
         "--home", str(home), "--json"],
        cwd=boot_dir, env=env, capture_output=True, text=True, timeout=180,
    )
    assert verify.returncode == 0, verify.stdout + verify.stderr
    report = json.loads(verify.stdout)
    for harness in ("antigravity", "codex", "qwen"):
        row = next(r for r in report["results"] if r["harness"] == harness)
        assert row["selected"] and row["after"]["state"] == "current"
    assert boot_dir.stat().st_mtime_ns == before_mtime
    assert sorted(p.name for p in boot_dir.iterdir()) == before_entries


@pytest.mark.parametrize("tmpdir_value", ["scratch", "sub/../scratch"], ids=["relative", "harmless-dotdot"])
def test_relative_and_harmless_dotdot_tmpdir_work_for_verify(tmp_path: Path, tmpdir_value: str):
    """Pass 2 finding #2: valid relative or harmless-`..` TMPDIR values must resolve to
    canonical absolute scratch paths and never break verify."""
    source, revision = clean_checkout(tmp_path)
    work = tmp_path / "work"
    (work / "scratch").mkdir(parents=True)
    (work / "sub").mkdir(parents=True)
    out = tmp_path / "qwen-out"
    home = tmp_path / "home"
    assert subprocess.run(
        [sys.executable, str(CLI), "--write", "--source-root", str(source),
         "--revision", revision.commit, "--output-root", str(out)],
        capture_output=True, text=True, timeout=120,
    ).returncode == 0
    assert subprocess.run(
        [sys.executable, str(HOST_CLI), "refresh", "--source-root", str(source),
         "--home", str(home), "--select", "qwen", "--json"],
        capture_output=True, text=True, timeout=120,
    ).returncode == 0
    env = {k: v for k, v in os.environ.items() if k not in ("CPP_DEFER_SURFACES", "TEMP", "TMP")}
    env["TMPDIR"] = tmpdir_value
    res_sync = subprocess.run(
        [sys.executable, str(CLI), "--check", "--source-root", str(source),
         "--revision", revision.commit, "--output-root", str(out), "--json"],
        cwd=work, env=env, capture_output=True, text=True, timeout=120,
    )
    assert res_sync.returncode == 0, res_sync.stdout + res_sync.stderr
    res_host = subprocess.run(
        [sys.executable, str(HOST_CLI), "verify", "--source-root", str(source),
         "--home", str(home), "--json"],
        cwd=work, env=env, capture_output=True, text=True, timeout=120,
    )
    assert res_host.returncode == 0, res_host.stdout + res_host.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="requires non-root user for chmod 000 permission enforcement")
def test_chmod_000_legacy_qwen_package_returns_unknown_not_not_applicable(tmp_path: Path):
    """Pass 2 finding #3: an unreadable chmod 000 legacy package directory must report
    unknown (exit 4), never silently fall back to not-applicable (exit 5)."""
    source, revision = clean_checkout(tmp_path)
    home = tmp_path / "home"
    legacy_boot = home / ".qwen/skills/boot"
    legacy_boot.mkdir(parents=True)
    (legacy_boot / "SKILL.md").write_text(
        "---\nname: boot\nmetadata:\n  source: claude-power-pack/.claude/skills/boot\n---\nbody\n",
        encoding="utf-8",
    )
    legacy_boot.chmod(0o000)
    try:
        report = run_host(registry(home), Request(revision), verify_only=True)
        qwen_row = next(r for r in report.results if r.harness == "qwen")
        assert report.exit_code == 4, report
        assert qwen_row.exit_code == 4 and qwen_row.after.state == "unknown"
    finally:
        legacy_boot.chmod(0o755)


def test_qwen_skill_build_control_rejects_contradictory_member_count(tmp_path: Path):
    """Pass 3 finding: controls/qwen-skill-build/run-case.py must refuse a report that
    claims expected_members == examined_members == 1 while 33 skill packages exist on disk."""
    fake_gate = tmp_path / "contradictory-gate.py"
    fake_gate.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "rev = sys.argv[sys.argv.index('--revision') + 1]\n"
        "out = Path(sys.argv[sys.argv.index('--output-root') + 1])\n"
        "for name in ['python-packaging', 'flow-status', 'cpp-init', 'cpp-update',\n"
        "             *(f'pkg-{i:02d}' for i in range(1, 30))]:\n"
        "    p = out / name / 'SKILL.md'\n"
        "    p.parent.mkdir(parents=True, exist_ok=True)\n"
        "    p.write_text('stub', encoding='utf-8')\n"
        "stage = {'state': 'current', 'expected_packages': 33, 'expected_members': 1, 'examined_members': 1}\n"
        "print(json.dumps({'revision': rev, 'exit_code': 0, 'coverage': 'qwen-topic-and-command-build',\n"
        "                  'results': [{'harness': 'qwen-build', 'revision': rev, 'selected': True,\n"
        "                               'exit_code': 0, 'before': stage, 'after': stage}]}))\n"
        "print('QWEN_SKILLS: current', file=sys.stderr)\n",
        encoding="utf-8",
    )
    res = subprocess.run(
        [sys.executable, str(ROOT / "controls/qwen-skill-build/run-case.py"),
         str(fake_gate), str(ROOT / "controls/qwen-skill-build/cases/good-real-inventory")],
        env=dict(os.environ, PYTHONOPTIMIZE="1"),
        capture_output=True, text=True, timeout=60,
    )
    assert res.returncode != 0
    assert "examined_members mismatch" in res.stderr
