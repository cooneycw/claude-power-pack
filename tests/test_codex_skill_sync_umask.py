"""Regression tests for umask-independent mode normalization in codex-skill-sync.py (#2213)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from lib.disposable_git import isolated_git_environment
from tests.test_host_update_adapters import isolated_host_update_env

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git required for checkout fixtures")


def _git(root: Path, *args: str, umask: int = -1) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        env=isolated_git_environment(),
        capture_output=True,
        text=True,
        umask=umask,
    )
    if result.returncode:
        pytest.fail(
            f"git {args!r}: exit {result.returncode}\n{result.stdout}\n{result.stderr}",
            pytrace=False,
        )
    return result.stdout.strip()


@pytest.fixture(scope="module")
def synced_source_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Disposable git repo with working-tree codex-skill-sync.py and host_update overlaid."""
    folder = tmp_path_factory.mktemp("codex-umask-template")
    archive = folder / "source.tar"
    _git(ROOT, "archive", "HEAD", "--format=tar", f"--output={archive}")
    repo = folder / "repo"
    repo.mkdir()
    with tarfile.open(archive) as rows:
        for row in rows:
            path = repo / row.name
            assert path.resolve().is_relative_to(repo)
            if row.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif row.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                stream = rows.extractfile(row)
                assert stream is not None
                path.write_bytes(stream.read())
                path.chmod(0o755 if row.mode & 0o111 else 0o644)
    for rel in (
        "scripts/codex-skill-sync.py",
        "scripts/cpp-host-update.py",
        "lib/host_update/host.py",
        "lib/host_update/codex.py",
    ):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / rel).read_bytes())
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Fixture")
    _git(repo, "config", "user.email", "fixture@example.invalid")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "config", "gc.autoDetach", "false")
    _git(repo, "config", "gc.auto", "0")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "working-tree codex-skill-sync and host_update")
    return repo


def _clone_under_umask(template: Path, destination: Path, mask: int) -> Path:
    _git(destination.parent, "clone", "-q", "--no-hardlinks", str(template), str(destination), umask=mask)
    _git(destination, "config", "user.name", "Fixture")
    _git(destination, "config", "user.email", "fixture@example.invalid")
    _git(destination, "config", "gc.auto", "0")
    return destination


def _mode_audit(root: Path) -> tuple[dict[str, int], dict[str, int]]:
    """Return (file_modes, dir_modes) relative to root, excluding .cpp-managed."""
    file_modes: dict[str, int] = {}
    dir_modes: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != ".cpp-managed")
        base = Path(dirpath)
        for name in dirnames:
            p = base / name
            dir_modes[p.relative_to(root).as_posix()] = stat.S_IMODE(p.lstat().st_mode)
        for name in sorted(filenames):
            p = base / name
            file_modes[p.relative_to(root).as_posix()] = stat.S_IMODE(p.lstat().st_mode)
    return file_modes, dir_modes


def _tree_inventory(root: Path) -> dict[str, tuple[str, int]]:
    return {
        p.relative_to(root).as_posix(): (
            hashlib.sha256(p.read_bytes()).hexdigest(),
            stat.S_IMODE(p.lstat().st_mode),
        )
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".cpp-managed" not in p.parts
    }


def _make_minimal_codex_repo(root: Path, *, init_git: bool, working_umask: int) -> Path:
    """Create a tiny repo with one executable script and one non-executable script."""
    for family in (
        "browser", "cicd", "claude-md", "cpp", "documentation", "evaluate",
        "flow", "github", "lane", "monthly", "project", "qa", "second-opinion",
        "secrets", "security", "self-improvement",
    ):
        (root / ".claude/commands" / family).mkdir(parents=True)
    (root / "scripts").mkdir(parents=True)
    (root / ".claude/commands/flow/demo.md").write_text(
        "---\ndescription: Demo umask skill\n---\n"
        "# Flow Demo\n\n"
        "Run `scripts/run.sh` and read `scripts/data.py`.\n",
        encoding="utf-8",
    )
    run_sh = root / "scripts/run.sh"
    run_sh.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    data_py = root / "scripts/data.py"
    data_py.write_text("VALUE = 1\n", encoding="utf-8")
    shutil.copy2(ROOT / "scripts/codex-skill-sync.py", root / "scripts/codex-skill-sync.py")
    shutil.copy2(ROOT / "scripts/check-md-relative-links.py", root / "scripts/check-md-relative-links.py")
    run_sh.chmod(0o755)
    data_py.chmod(0o644)
    (root / "scripts/codex-skill-sync.py").chmod(0o755)
    (root / "scripts/check-md-relative-links.py").chmod(0o755)
    if init_git:
        _git(root, "init", "-q")
        _git(root, "config", "user.name", "Fixture")
        _git(root, "config", "user.email", "fixture@example.invalid")
        _git(root, "config", "commit.gpgsign", "false")
        _git(root, "add", ".")
        _git(root, "commit", "-qm", "minimal codex repo")
    # Apply the requested working-tree modes to simulate a checkout under working_umask.
    for path, is_exec in (
        (run_sh, True),
        (data_py, False),
        (root / ".claude/commands/flow/demo.md", False),
    ):
        path.chmod((0o777 if is_exec else 0o666) & ~working_umask)
    return root


@pytest.mark.parametrize("mask", [0o022, 0o002, 0o000], ids=["0022", "0002", "0000"])
def test_write_normalizes_modes_independent_of_umask(
    synced_source_template: Path, tmp_path: Path, mask: int
) -> None:
    clone = _clone_under_umask(synced_source_template, tmp_path / "clone", mask)
    output = tmp_path / "out"
    result = subprocess.run(
        [sys.executable, str(clone / "scripts/codex-skill-sync.py"), "--write", "--output-root", str(output)],
        cwd=clone,
        env=isolated_host_update_env(HOME=str(tmp_path / "home")),
        capture_output=True,
        text=True,
        umask=mask,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    file_modes, dir_modes = _mode_audit(output)
    assert file_modes, "expected generated skill files"
    assert dir_modes, "expected generated skill directories"
    bad_files = {p: oct(m) for p, m in file_modes.items() if m not in (0o644, 0o755)}
    bad_dirs = {p: oct(m) for p, m in dir_modes.items() if m != 0o755}
    assert not bad_files, f"non-canonical file modes under umask {mask:04o}: {bad_files}"
    assert not bad_dirs, f"non-canonical dir modes under umask {mask:04o}: {bad_dirs}"
    assert file_modes["flow-auto/SKILL.md"] == 0o644
    assert file_modes["flow-auto/scripts/SHA256SUMS"] == 0o644
    assert file_modes["flow-auto/scripts/codex-skill-sync.py"] == 0o755
    assert file_modes["flow-finish/scripts/flow-finish-gate.sh"] == 0o755


@pytest.mark.parametrize("mask", [0o002, 0o000], ids=["0002", "0000"])
def test_write_repairs_stale_modes_when_bytes_already_match(
    synced_source_template: Path, tmp_path: Path, mask: int
) -> None:
    clone = _clone_under_umask(synced_source_template, tmp_path / "clone", mask)
    output = tmp_path / "out"
    cmd = [
        sys.executable,
        str(clone / "scripts/codex-skill-sync.py"),
        "--write",
        "--output-root",
        str(output),
        "flow",
    ]
    env = isolated_host_update_env(HOME=str(tmp_path / "home"))
    first = subprocess.run(cmd, cwd=clone, env=env, capture_output=True, text=True, umask=mask, timeout=60)
    assert first.returncode == 0, first.stdout + first.stderr

    skill_md = output / "flow-auto/SKILL.md"
    exec_script = output / "flow-auto/scripts/codex-skill-sync.py"
    other_exec = output / "flow-finish/scripts/flow-finish-gate.sh"
    scripts_dir = output / "flow-auto/scripts"
    before_bytes = {
        "skill": skill_md.read_bytes(),
        "exec": exec_script.read_bytes(),
        "other": other_exec.read_bytes(),
    }
    skill_md.chmod(0o664 if mask == 0o002 else 0o666)
    exec_script.chmod(0o775 if mask == 0o002 else 0o777)
    other_exec.chmod(0o664)
    scripts_dir.chmod(0o775 if mask == 0o002 else 0o777)

    second = subprocess.run(cmd, cwd=clone, env=env, capture_output=True, text=True, umask=mask, timeout=60)
    assert second.returncode == 0, second.stdout + second.stderr
    assert skill_md.read_bytes() == before_bytes["skill"]
    assert exec_script.read_bytes() == before_bytes["exec"]
    assert other_exec.read_bytes() == before_bytes["other"]
    assert stat.S_IMODE(skill_md.stat().st_mode) == 0o644
    assert stat.S_IMODE(exec_script.stat().st_mode) == 0o755
    assert stat.S_IMODE(other_exec.stat().st_mode) == 0o755
    assert stat.S_IMODE(scripts_dir.stat().st_mode) == 0o755


def test_write_derives_exec_from_git_index_and_matches_0775_vs_0755_checkouts(tmp_path: Path) -> None:
    repo_0755 = _make_minimal_codex_repo(tmp_path / "repo-0755", init_git=True, working_umask=0o022)
    repo_0775 = _make_minimal_codex_repo(tmp_path / "repo-0775", init_git=True, working_umask=0o002)
    repo_stripped = _make_minimal_codex_repo(tmp_path / "repo-stripped", init_git=True, working_umask=0o002)
    # Strip the working-tree x-bit while git index stays 100755: index must win.
    (repo_stripped / "scripts/run.sh").chmod(0o664)
    repo_nongit = _make_minimal_codex_repo(tmp_path / "repo-nongit", init_git=False, working_umask=0o002)

    assert stat.S_IMODE((repo_0755 / "scripts/run.sh").stat().st_mode) == 0o755
    assert stat.S_IMODE((repo_0775 / "scripts/run.sh").stat().st_mode) == 0o775
    assert stat.S_IMODE((repo_stripped / "scripts/run.sh").stat().st_mode) == 0o664
    assert stat.S_IMODE((repo_nongit / "scripts/run.sh").stat().st_mode) == 0o775

    outputs: dict[str, dict[str, tuple[str, int]]] = {}
    for label, repo, mask in (
        ("0755", repo_0755, 0o022),
        ("0775", repo_0775, 0o002),
        ("stripped", repo_stripped, 0o002),
        ("nongit", repo_nongit, 0o002),
    ):
        out = tmp_path / f"out-{label}"
        res = subprocess.run(
            [
                sys.executable,
                str(repo / "scripts/codex-skill-sync.py"),
                "--write",
                "--output-root",
                str(out),
                "flow",
            ],
            cwd=tmp_path,
            env=isolated_host_update_env(HOME=str(tmp_path / "home")),
            capture_output=True,
            text=True,
            umask=mask,
            timeout=60,
        )
        assert res.returncode == 0, f"{label}: {res.stdout}{res.stderr}"
        outputs[label] = _tree_inventory(out)
        assert outputs[label]["flow-demo/scripts/run.sh"][1] == 0o755
        assert outputs[label]["flow-demo/scripts/data.py"][1] == 0o644
        assert outputs[label]["flow-demo/SKILL.md"][1] == 0o644

    assert outputs["0775"] == outputs["0755"], "0775 checkout must match 0755 checkout exactly"
    assert outputs["stripped"] == outputs["0755"], "git index 100755 must govern over working-tree mode"
    assert outputs["nongit"] == outputs["0755"], "non-git st_mode fallback must still normalize to 0755/0644"


def test_check_stays_content_only_on_permissive_ci_modes(
    synced_source_template: Path, tmp_path: Path
) -> None:
    clone = _clone_under_umask(synced_source_template, tmp_path / "clone", 0o000)
    output = tmp_path / "out"
    env = isolated_host_update_env(HOME=str(tmp_path / "home"))
    script = str(clone / "scripts/codex-skill-sync.py")
    assert subprocess.run(
        [sys.executable, script, "--write", "--output-root", str(output), "flow"],
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        umask=0o000,
        timeout=60,
    ).returncode == 0

    # Simulate CI permissive 0666/0777 modes without changing bytes.
    (output / "flow-auto/SKILL.md").chmod(0o666)
    (output / "flow-auto/scripts/codex-skill-sync.py").chmod(0o777)
    checked = subprocess.run(
        [sys.executable, script, "--check", "--output-root", str(output), "flow"],
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        umask=0o000,
        timeout=60,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr

    # Content drift must still fail --check.
    skill = output / "flow-auto/SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8") + "\ncontent drift\n", encoding="utf-8")
    drifted = subprocess.run(
        [sys.executable, script, "--check", "--output-root", str(output), "flow"],
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        umask=0o000,
        timeout=60,
    )
    assert drifted.returncode == 1, drifted.stdout + drifted.stderr


@pytest.mark.parametrize("mask", [0o002, 0o000], ids=["0002", "0000"])
def test_install_normalizes_modes_independent_of_umask(
    synced_source_template: Path, tmp_path: Path, mask: int
) -> None:
    clone = _clone_under_umask(synced_source_template, tmp_path / "clone", mask)
    script = str(clone / "scripts/codex-skill-sync.py")

    # 1. Bare --install (private build -> ~/.codex/skills)
    home_bare = tmp_path / "home-bare"
    home_bare.mkdir()
    bare = subprocess.run(
        [sys.executable, script, "--install"],
        cwd=clone,
        env=isolated_host_update_env(HOME=str(home_bare)),
        capture_output=True,
        text=True,
        umask=mask,
        timeout=120,
    )
    assert bare.returncode == 0, bare.stdout + bare.stderr
    file_modes, dir_modes = _mode_audit(home_bare / ".codex/skills")
    assert file_modes and dir_modes
    assert all(m in (0o644, 0o755) for m in file_modes.values()), {
        p: oct(m) for p, m in file_modes.items() if m not in (0o644, 0o755)
    }
    assert all(m == 0o755 for m in dir_modes.values()), {
        p: oct(m) for p, m in dir_modes.items() if m != 0o755
    }
    assert file_modes["flow-auto/scripts/codex-skill-sync.py"] == 0o755
    assert file_modes["flow-auto/SKILL.md"] == 0o644

    # 2. --output-root DIR --install where DIR has pre-existing group/world-writable modes
    pre_out = tmp_path / "pre-out"
    assert subprocess.run(
        [sys.executable, script, "--write", "--output-root", str(pre_out)],
        cwd=clone,
        env=isolated_host_update_env(HOME=str(home_bare)),
        capture_output=True,
        text=True,
        umask=mask,
        timeout=60,
    ).returncode == 0
    for path in pre_out.rglob("*"):
        if path.is_dir():
            path.chmod(0o775 if mask == 0o002 else 0o777)
        elif path.is_file():
            is_exec = bool(path.stat().st_mode & 0o111)
            path.chmod((0o775 if is_exec else 0o664) if mask == 0o002 else (0o777 if is_exec else 0o666))

    home_named = tmp_path / "home-named"
    home_named.mkdir()
    named = subprocess.run(
        [sys.executable, script, "--output-root", str(pre_out), "--install"],
        cwd=clone,
        env=isolated_host_update_env(HOME=str(home_named)),
        capture_output=True,
        text=True,
        umask=mask,
        timeout=120,
    )
    assert named.returncode == 0, named.stdout + named.stderr
    named_files, named_dirs = _mode_audit(home_named / ".codex/skills")
    assert all(m in (0o644, 0o755) for m in named_files.values()), {
        p: oct(m) for p, m in named_files.items() if m not in (0o644, 0o755)
    }
    assert all(m == 0o755 for m in named_dirs.values()), {
        p: oct(m) for p, m in named_dirs.items() if m != 0o755
    }


def test_host_update_refresh_and_verify_succeed_under_umask_0002_after_install(
    synced_source_template: Path, tmp_path: Path
) -> None:
    clone = _clone_under_umask(synced_source_template, tmp_path / "clone", 0o002)
    home = tmp_path / "home"
    home.mkdir()
    env = isolated_host_update_env(HOME=str(home), defer_surfaces="")

    installed = subprocess.run(
        [sys.executable, str(clone / "scripts/codex-skill-sync.py"), "--install"],
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        umask=0o002,
        timeout=120,
    )
    assert installed.returncode == 0, installed.stdout + installed.stderr

    refreshed = subprocess.run(
        [
            sys.executable,
            str(clone / "scripts/cpp-host-update.py"),
            "refresh",
            "--source-root",
            str(clone),
            "--home",
            str(home),
            "--json",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        umask=0o002,
        timeout=120,
    )
    assert refreshed.returncode == 0, refreshed.stdout + refreshed.stderr
    payload = json.loads(refreshed.stdout)
    codex_row = next(r for r in payload["results"] if r["harness"] == "codex")
    assert codex_row["exit_code"] == 0 and codex_row["after"]["state"] == "current"

    verified = subprocess.run(
        [
            sys.executable,
            str(clone / "scripts/cpp-host-update.py"),
            "verify",
            "--source-root",
            str(clone),
            "--home",
            str(home),
            "--json",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        umask=0o002,
        timeout=120,
    )
    assert verified.returncode == 0, verified.stdout + verified.stderr

    file_modes, dir_modes = _mode_audit(home / ".codex/skills")
    assert all((m & 0o022) == 0 for m in file_modes.values())
    assert all((m & 0o022) == 0 for m in dir_modes.values())


def test_preexisting_group_writable_legacy_install_stays_frozen_with_permissions_diagnostic(
    synced_source_template: Path, tmp_path: Path
) -> None:
    """Pre-existing 0664/0775 legacy installs stay frozen without mutation and name permissions."""
    clone = _clone_under_umask(synced_source_template, tmp_path / "clone", 0o002)
    home = tmp_path / "home"
    home.mkdir()
    env = isolated_host_update_env(HOME=str(home), defer_surfaces="")

    installed = subprocess.run(
        [sys.executable, str(clone / "scripts/codex-skill-sync.py"), "--install"],
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        umask=0o002,
        timeout=120,
    )
    assert installed.returncode == 0, installed.stdout + installed.stderr

    skills = home / ".codex/skills"
    assert not (skills / ".cpp-managed/ownership.json").exists()
    # Mutate modes ONLY to simulate a pre-#2213 umask 0002 legacy install (exact bytes, 0664/0775).
    for path in sorted(skills.rglob("*")):
        if path.is_dir():
            path.chmod(0o775)
        elif path.is_file():
            is_exec = bool(path.stat().st_mode & 0o111)
            path.chmod(0o775 if is_exec else 0o664)

    before = {
        p.relative_to(skills).as_posix(): (
            p.read_bytes(),
            stat.S_IMODE(p.lstat().st_mode),
            p.lstat().st_ino,
        )
        for p in sorted(skills.rglob("*"))
        if p.is_file() and ".cpp-managed" not in p.parts
    }
    assert any(mode in (0o664, 0o775) for _, mode, _ in before.values())

    refreshed = subprocess.run(
        [
            sys.executable,
            str(clone / "scripts/cpp-host-update.py"),
            "refresh",
            "--source-root",
            str(clone),
            "--home",
            str(home),
            "--json",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        umask=0o002,
        timeout=120,
    )
    assert refreshed.returncode == 4, refreshed.stdout + refreshed.stderr
    assert not (skills / ".cpp-managed/ownership.json").exists(), "must not auto-adopt legacy install"
    after = {
        p.relative_to(skills).as_posix(): (
            p.read_bytes(),
            stat.S_IMODE(p.lstat().st_mode),
            p.lstat().st_ino,
        )
        for p in sorted(skills.rglob("*"))
        if p.is_file() and ".cpp-managed" not in p.parts
    }
    assert after == before, "must not chmod or modify user files on frozen legacy install"

    payload = json.loads(refreshed.stdout)
    codex_row = next(r for r in payload["results"] if r["harness"] == "codex")
    assert codex_row["exit_code"] == 4
    assert codex_row["after"]["state"] == "unknown"
    assert codex_row["reason"] == "legacy packages require explicit reviewed migration"
    remedy_lower = codex_row["remedy"].lower()
    assert "mode" in remedy_lower or "permission" in remedy_lower, codex_row["remedy"]
    assert "bytes match" in remedy_lower, codex_row["remedy"]
    assert "--adopt codex:" in codex_row["remedy"], codex_row["remedy"]
    assert "codex-skill-sync.py --install" in codex_row["remedy"], codex_row["remedy"]

    conflicts = codex_row["after"]["conflicts"]
    assert conflicts
    for conflict in conflicts:
        reason_lower = conflict["reason"].lower()
        assert "permission" in reason_lower or "mode" in reason_lower, conflict
        assert "bytes differ" not in reason_lower, conflict

    # Mixed case: alter 1 byte in one package while leaving another package mode-only.
    edited = skills / "flow-check/SKILL.md"
    edited.write_bytes(edited.read_bytes() + b"\nlocal edit\n")
    mixed = subprocess.run(
        [
            sys.executable,
            str(clone / "scripts/cpp-host-update.py"),
            "refresh",
            "--source-root",
            str(clone),
            "--home",
            str(home),
            "--json",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        umask=0o002,
        timeout=120,
    )
    assert mixed.returncode == 4, mixed.stdout + mixed.stderr
    mixed_codex = next(r for r in json.loads(mixed.stdout)["results"] if r["harness"] == "codex")
    by_pkg = {c["package"]: c["reason"].lower() for c in mixed_codex["after"]["conflicts"]}
    assert "bytes differ" in by_pkg["flow-check"], by_pkg["flow-check"]
    assert "permission" in by_pkg["flow-auto"] or "mode" in by_pkg["flow-auto"], by_pkg["flow-auto"]
    assert "bytes differ" not in by_pkg["flow-auto"], by_pkg["flow-auto"]


@pytest.mark.parametrize("mask", [0o002, 0o022], ids=["0002", "0022"])
def test_install_preserves_restrictive_modes_on_unmanaged_skills(
    synced_source_template: Path, tmp_path: Path, mask: int
) -> None:
    """Unmanaged user skills must not have 0600/0700 widened to 0644/0755 on --install."""
    clone = _clone_under_umask(synced_source_template, tmp_path / "clone", mask)
    script = str(clone / "scripts/codex-skill-sync.py")
    home = tmp_path / "home"
    home.mkdir()
    out = tmp_path / "out"
    env = isolated_host_update_env(HOME=str(home))

    assert subprocess.run(
        [sys.executable, script, "--write", "--output-root", str(out)],
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        umask=mask,
        timeout=60,
    ).returncode == 0

    # Add a marker-less user skill carrying restrictive 0600/0700 entries
    # alongside group-writable 0664/0775 entries.
    user_skill = out / "personal-private"
    private_dir = user_skill / "private"
    shared_dir = user_skill / "shared"
    private_dir.mkdir(parents=True)
    shared_dir.mkdir(parents=True)
    (user_skill / "SKILL.md").write_text("---\nname: personal-private\ndescription: user skill\n---\nPrivate.\n")
    secret_file = private_dir / "notes.txt"
    secret_file.write_text("private notes\n")
    priv_exec = private_dir / "tool.sh"
    priv_exec.write_text("#!/bin/sh\nexit 0\n")
    gw_file = shared_dir / "readme.txt"
    gw_file.write_text("shared notes\n")
    (user_skill / "SKILL.md").chmod(0o600)
    secret_file.chmod(0o600)
    priv_exec.chmod(0o700)
    gw_file.chmod(0o664)
    private_dir.chmod(0o700)
    shared_dir.chmod(0o775)
    user_skill.chmod(0o700)

    installed = subprocess.run(
        [sys.executable, script, "--output-root", str(out), "--install"],
        cwd=clone,
        env=env,
        capture_output=True,
        text=True,
        umask=mask,
        timeout=120,
    )
    assert installed.returncode == 0, installed.stdout + installed.stderr

    dest = home / ".codex/skills/personal-private"
    assert stat.S_IMODE(dest.lstat().st_mode) == 0o700
    assert stat.S_IMODE((dest / "SKILL.md").lstat().st_mode) == 0o600
    assert stat.S_IMODE((dest / "private").lstat().st_mode) == 0o700
    assert stat.S_IMODE((dest / "private/notes.txt").lstat().st_mode) == 0o600
    assert stat.S_IMODE((dest / "private/tool.sh").lstat().st_mode) == 0o700
    assert stat.S_IMODE((dest / "shared").lstat().st_mode) == 0o755
    assert stat.S_IMODE((dest / "shared/readme.txt").lstat().st_mode) == 0o644

