"""Actual links and owned source histories; no target reads via installed links."""
import errno
import fcntl
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import lib.host_update.links as links_mod
from lib.disposable_git import isolated_git_environment
from lib.host_update.links import ClaudeLinks
from tests.test_host_update_adapters import cli, git, isolated_host_update_env, request
from tests.test_host_update_adapters import source as source_fixture
from tests.test_host_update_adapters import source_template as template_fixture

source_template = template_fixture
source = source_fixture
pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git required for real pinned link sources")


def seed(home, source, kinds=("commands", "scripts")):
    for kind in kinds:
        root = home / ".claude" / kind
        root.mkdir(parents=True, exist_ok=True)
        names = ["cpp", "flow"] if kind == "commands" else ["cpp-commands-link.sh", "cpp-host-write.sh"]
        for name in names:
            target = source / (".claude/commands" if kind == "commands" else "scripts") / name
            assert target.exists()
            (root / name).symlink_to(target)
    return ClaudeLinks(home, source=source)


def tree(root):
    """Whole fixture-home oracle records links without traversing their targets."""
    result = {}
    for parent, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = Path(parent) / name
            key = str(path.relative_to(root))
            result[key] = ("link", os.readlink(path)) if path.is_symlink() else (
                ("dir",) if path.is_dir() else ("file", path.read_bytes()))
    return result


def test_confined_links_refresh_verify_and_never_temporary_target(source, tmp_path):
    home = tmp_path / "home"
    seed(home, source)
    result, report = cli(source, home)
    assert result.returncode == 0, result.stderr + str(report)
    row = next(r for r in report["results"] if r["harness"] == "claude-links")
    assert report["schema"] == 2 and report["backend"] == "mixed"
    assert row["backend"] == "links" and row["after"]["state"] == "current"
    assert row["after"]["examined_members"] == row["after"]["expected_members"] > 20
    assert all(r["backend"] == "copies" for r in report["results"] if r["harness"] != "claude-links")
    for kind in ("commands", "scripts"):
        for link in (home / ".claude" / kind).iterdir():
            assert link.is_symlink() and str(link.readlink()).startswith(str(source) + "/")
    lock = home / ".claude/.cpp-skill-install.lock"
    lock.unlink()
    before = tree(home)
    checked, payload = cli(source, home, "verify")
    assert checked.returncode == 0, payload
    assert tree(home) == before and not lock.exists()
    assert git(source, "status", "--porcelain") == ""


@pytest.mark.parametrize("fault", ["outside", "dangling", "regular", "directory", "relative"])
def test_foreign_expected_entry_preserved_other_entries_progress(source, tmp_path, fault):
    home = tmp_path / "home"
    adapter = seed(home, source)
    path = home / ".claude/commands/cpp"
    path.unlink()
    outside = tmp_path / "outside"
    outside.write_bytes(b"private neighbour")
    if fault == "regular":
        path.write_bytes(b"personal replacement")
    elif fault == "directory":
        path.mkdir()
        (path / "personal").write_bytes(b"personal directory")
    else:
        target = outside if fault == "outside" else (tmp_path / "missing" if fault == "dangling" else "relative")
        path.symlink_to(target)
    assert path.exists() or path.is_symlink()
    if fault in ("dangling", "relative"):
        assert not path.exists()
    protected = tree(home)[".claude/commands/cpp"]
    before = tree(home)
    checked = adapter.operate(request(source), verify_only=True)
    assert checked.exit_code == 1 and checked.after.state == "unmanaged"
    assert tree(home) == before
    refreshed = adapter.operate(request(source), verify_only=False)
    assert refreshed.exit_code == 1 and refreshed.after.state == "unmanaged"
    assert refreshed.action == "refreshed" and refreshed.after.examined_members > checked.after.examined_members
    assert tree(home)[".claude/commands/cpp"] == protected
    assert outside.read_bytes() == b"private neighbour"


@pytest.mark.parametrize("kind", ["commands", "scripts"])
def test_each_kind_enrolls_independently_without_tier_upgrade(source, tmp_path, kind):
    home = tmp_path / "home"
    adapter = seed(home, source, (kind,))
    other = "scripts" if kind == "commands" else "commands"
    root = home / ".claude" / other
    root.mkdir()
    (root / "personal").write_bytes(b"foreign-only does not enroll")
    before = tree(root)
    row = adapter.operate(request(source), verify_only=False)
    assert row.exit_code == 0, row
    assert tree(root) == before
    shutil.rmtree(root)
    assert adapter.operate(request(source), verify_only=False).exit_code == 0
    assert not root.exists()


def test_helper_population_uses_git_executable_kind_not_suffix(source, tmp_path):
    helper = source / "scripts/fixture-helper"
    helper.write_text("#!/bin/sh\nexit 0\n")
    helper.chmod(0o755)
    hidden = source / "scripts/.fixture-hidden"
    hidden.write_text("#!/bin/sh\nexit 0\n")
    hidden.chmod(0o755)
    nonexec = source / "scripts/fixture-plain.py"
    nonexec.write_text("# not an installed helper\n")
    git(source, "add", ".")
    git(source, "commit", "-qm", "tracked helper without suffix")
    home = tmp_path / "home"
    row = seed(home, source, ("scripts",)).operate(request(source), verify_only=False)
    assert row.exit_code == 0, row
    assert (home / ".claude/scripts/fixture-helper").is_symlink()
    assert not (home / ".claude/scripts/fixture-plain.py").exists()
    assert not (home / ".claude/scripts/.fixture-hidden").exists()


@pytest.mark.parametrize("prefix", [".claude", ".claude/commands", ".claude/scripts"])
def test_install_alias_refused_before_source_read(source, tmp_path, monkeypatch, prefix):
    home = tmp_path / "home"
    home.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    path = home / prefix
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(outside, target_is_directory=True)
    assert path.is_symlink()
    before = tree(home)

    def forbidden(*args, **kwargs):
        pytest.fail("source read reached before install alias refusal")

    monkeypatch.setattr("lib.host_update.links._source_git", forbidden)
    row = ClaudeLinks(home, source=source).operate(request(source), verify_only=True)
    assert row.exit_code == 1 and row.after.state == "unmanaged"
    assert tree(home) == before and list(outside.iterdir()) == []


@pytest.mark.parametrize("fault", ["dirty", "moved", "mode", "alias"])
def test_persistent_target_invalidity_never_mutates_install(source, tmp_path, fault):
    home = tmp_path / "home"
    adapter = seed(home, source)
    req = request(source)
    member = source / "scripts/cpp-host-write.sh"
    if fault == "dirty":
        member.write_bytes(member.read_bytes() + b"\n# changed\n")
        assert git(source, "status", "--porcelain")
    elif fault == "mode":
        member.chmod(0o644)
        assert not member.stat().st_mode & 0o111
    elif fault == "alias":
        alias = tmp_path / "source-alias"
        alias.symlink_to(source, target_is_directory=True)
        for kind in ("commands", "scripts"):
            for link in (home / ".claude" / kind).iterdir():
                target = link.readlink().relative_to(source)
                link.unlink()
                link.symlink_to(alias / target)
        adapter = ClaudeLinks(home, source=alias)
    else:
        source.rename(tmp_path / "moved")
        assert not source.exists()
    before = tree(home)
    row = adapter.operate(req, verify_only=False)
    assert row.exit_code == (1 if fault == "alias" else 4), row
    # Refresh may open the exact install lock, but never touch link entries.
    after = tree(home)
    after.pop(".claude/.cpp-skill-install.lock", None)
    assert after == before


def test_source_moves_after_mutation_cannot_report_current(source, tmp_path, monkeypatch):
    home = tmp_path / "home"
    adapter = seed(home, source)
    original = adapter.manifest
    calls = []

    def moving(req):
        calls.append(1)
        if len(calls) == 2:
            (source / "CLAUDE.md").write_bytes(b"moved source contents")
        return original(req)

    monkeypatch.setattr(adapter, "manifest", moving)
    row = adapter.operate(request(source), verify_only=False)
    assert len(calls) == 2 and row.action == "failed" and row.exit_code == 1
    assert row.after.state != "current"


def test_shared_lock_held_refuses_without_link_changes(source, tmp_path):
    home = tmp_path / "home"
    adapter = seed(home, source)
    lock = home / ".claude/.cpp-skill-install.lock"
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        before = tree(home)
        for verify in (True, False):
            row = adapter.operate(request(source, lock_timeout_seconds=0), verify_only=verify)
            assert row.exit_code == 4 and row.after.state == "unknown"
            assert tree(home) == before


def test_proven_retired_link_pruned_unproven_orphan_preserved(source, tmp_path):
    helper = source / "scripts/fixture-retired"
    helper.write_text("#!/bin/sh\nexit 0\n")
    helper.chmod(0o755)
    git(source, "add", ".")
    git(source, "commit", "-qm", "prior tracked helper")
    home = tmp_path / "home"
    adapter = seed(home, source, ("scripts",))
    retired = home / ".claude/scripts/fixture-retired"
    retired.symlink_to(helper)
    helper.unlink()
    git(source, "commit", "-am", "retire helper")
    unproven = home / ".claude/scripts/never-tracked"
    unproven.symlink_to(source / "scripts/never-tracked")
    assert retired.is_symlink() and not retired.exists()
    assert unproven.is_symlink() and not unproven.exists()
    before = tree(home)
    checked = adapter.operate(request(source), verify_only=True)
    assert checked.exit_code == 1 and tree(home) == before
    row = adapter.operate(request(source), verify_only=False)
    assert row.exit_code == 1 and row.action == "refreshed"
    assert not retired.is_symlink() and unproven.is_symlink()
    assert any(c.reason.startswith("orphan ownership unproven") for c in row.after.conflicts)


def test_shallow_missing_orphan_history_preserves_unknown_link(source, tmp_path):
    helper = source / "scripts/fixture-retired"
    helper.write_text("#!/bin/sh\nexit 0\n")
    helper.chmod(0o755)
    git(source, "add", ".")
    git(source, "commit", "-qm", "prior owned helper")
    helper.unlink()
    git(source, "commit", "-am", "retire helper before shallow boundary")
    shallow = tmp_path / "shallow"
    git(tmp_path, "clone", "-q", "--depth=1", source.as_uri(), str(shallow))
    assert git(shallow, "rev-parse", "--is-shallow-repository") == "true"
    home = tmp_path / "home"
    adapter = seed(home, shallow, ("scripts",))
    orphan = home / ".claude/scripts/fixture-retired"
    orphan.symlink_to(shallow / "scripts/fixture-retired")
    assert orphan.is_symlink() and not orphan.exists()
    row = adapter.operate(request(shallow), verify_only=False)
    assert row.exit_code == 1 and orphan.is_symlink()
    assert any("unproven" in c.reason for c in row.after.conflicts)


def test_lock_appearing_during_verify_is_unknown_without_our_writes(source, tmp_path, monkeypatch):
    home = tmp_path / "home"
    adapter = seed(home, source)
    lock = home / ".claude/.cpp-skill-install.lock"
    assert not lock.exists()
    original = adapter.manifest
    calls = []

    def appearing(req):
        calls.append(1)
        if len(calls) == 2:
            lock.write_bytes(b"concurrent writer's new lock")
        return original(req)

    monkeypatch.setattr(adapter, "manifest", appearing)
    before = tree(home)
    row = adapter.operate(request(source), verify_only=True)
    assert len(calls) == 2 and row.exit_code == 4 and row.after.state == "unknown"
    after = tree(home)
    assert after.pop(".claude/.cpp-skill-install.lock") == ("file", b"concurrent writer's new lock")
    assert after == before


def test_foreign_target_never_opened_for_contents(source, tmp_path, monkeypatch):
    home = tmp_path / "home"
    adapter = seed(home, source, ("commands",))
    link = home / ".claude/commands/cpp"
    link.unlink()
    foreign = tmp_path / "foreign"
    foreign.write_bytes(b"unreadable personal content")
    link.symlink_to(foreign)
    assert link.is_symlink() and link.readlink() == foreign
    original_open, original_path_open = os.open, Path.open

    def guarded_open(path, *args, **kwargs):
        if isinstance(path, (str, Path)):
            assert Path(path) not in (link, foreign), "foreign installed target opened"
        return original_open(path, *args, **kwargs)

    def guarded_path_open(path, *args, **kwargs):
        assert path not in (link, foreign), "foreign installed target opened"
        return original_path_open(path, *args, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr(os, "open", guarded_open)
        guard.setattr(Path, "open", guarded_path_open)
        row = adapter.operate(request(source), verify_only=True)
    assert row.exit_code == 1 and foreign.read_bytes() == b"unreadable personal content"


@pytest.mark.parametrize("deferred", ["~/.claude/commands", "~/.claude/scripts", "~/.claude/.cpp-skill-install.lock"])
def test_explicit_link_or_lock_deferral_prevents_io(source, tmp_path, deferred):
    home = tmp_path / "home"
    seed(home, source)
    before = tree(home)
    row = ClaudeLinks(home, source=source, deferred=(deferred,)).operate(request(source), verify_only=False)
    assert row.exit_code == 1 and "deferred" in row.reason
    assert tree(home) == before


@pytest.mark.parametrize("timeout", [float("nan"), float("inf"), -1, 3601])
def test_direct_api_rejects_unbounded_wait_before_io(source, tmp_path, timeout):
    home = tmp_path / "home"
    adapter = seed(home, source)
    before = tree(home)
    row = adapter.operate(request(source, lock_timeout_seconds=timeout), verify_only=False)
    assert row.exit_code == 4 and "lock timeout" in row.reason and tree(home) == before


def test_interrupted_link_refresh_reports_failure_then_reinspects(source, tmp_path, monkeypatch):
    home = tmp_path / "home"
    adapter = seed(home, source, ("commands",))
    original = os.symlink
    created = []

    def interrupted(target, name, **kwargs):
        if created:
            raise PermissionError("controlled link-publication interruption")
        original(target, name, **kwargs)
        created.append(name)

    with monkeypatch.context() as guard:
        guard.setattr(os, "symlink", interrupted)
        row = adapter.operate(request(source), verify_only=False)
    assert len(created) == 1 and row.exit_code == 1 and row.action == "failed"
    assert row.after.state != "current"
    checked = adapter.operate(request(source), verify_only=True)
    assert checked.exit_code == 1 and checked.after.state == "stale"
    assert adapter.operate(request(source), verify_only=False).exit_code == 0


def test_first_link_write_denied_is_failure_without_false_current(source, tmp_path, monkeypatch):
    home = tmp_path / "home"
    adapter = seed(home, source, ("commands",))
    called = []

    def denied(*args, **kwargs):
        called.append(1)
        raise PermissionError("controlled first write denial")

    before = tree(home)
    with monkeypatch.context() as guard:
        guard.setattr(os, "symlink", denied)
        row = adapter.operate(request(source), verify_only=False)
    assert called == [1] and row.exit_code == 1 and row.action == "failed" and row.after.state != "current"
    after = tree(home)
    after.pop(".claude/.cpp-skill-install.lock")
    assert after == before


@pytest.mark.parametrize("fault", ["bytes", "mode"])
def test_git_clean_cache_does_not_replace_source_fidelity(source, tmp_path, fault):
    member = source / (".claude/commands/cpp/update.md" if fault == "bytes" else "scripts/cpp-host-write.sh")
    git(source, "update-index", "--assume-unchanged", str(member.relative_to(source)))
    if fault == "bytes":
        member.write_bytes(member.read_bytes() + b"\nconcealed modified source\n")
    else:
        member.chmod(0o644)
        assert not member.stat().st_mode & 0o111
    assert git(source, "status", "--porcelain") == "", "fixture must exercise the second fidelity oracle"
    home = tmp_path / "home"
    adapter = seed(home, source)
    before = tree(home)
    row = adapter.operate(request(source), verify_only=True)
    assert row.exit_code == 4 and "bytes or executable mode differ" in row.reason
    assert tree(home) == before


def test_requested_copy_revision_does_not_move_persistent_link_target(source, tmp_path):
    home = tmp_path / "home"
    seed(home, source)
    first, installed = cli(source, home, "refresh", "--select", "claude-topics")
    assert first.returncode == 0, installed
    prior = installed["revision"]
    guide = source / "docs/skills/python-packaging.md"
    guide.write_bytes(guide.read_bytes() + b"\nnew persistent target head\n")
    git(source, "commit", "-am", "target advanced independently")
    head = git(source, "rev-parse", "HEAD")
    assert head != prior
    before = tree(home / ".claude/commands")
    result, report = cli(source, home, "refresh", "--revision", prior)
    assert result.returncode == 4, report
    rows = {r["harness"]: r for r in report["results"]}
    assert rows["claude-links"]["after"]["state"] == "unknown"
    assert rows["claude-topics"]["after"]["state"] == "current"
    assert report["revision"] == prior and git(source, "rev-parse", "HEAD") == head
    assert tree(home / ".claude/commands") == before


@pytest.mark.parametrize("relative", [".claude/commands/cpp", "scripts/cpp-host-write.sh"])
def test_tracked_source_alias_is_unknown_before_target_reads(source, tmp_path, relative):
    target = source / relative
    outside = tmp_path / "outside"
    if target.is_dir():
        outside.mkdir()
        (outside / "personal").write_bytes(b"private directory")
    else:
        outside.write_bytes(b"private file")
    git(source, "rm", "-r", relative)
    target.symlink_to(outside)
    git(source, "add", relative)
    git(source, "commit", "-qm", "tracked source alias")
    assert git(source, "ls-tree", "HEAD", relative).startswith("120000")
    assert git(source, "status", "--porcelain") == ""
    home = tmp_path / "home"
    adapter = seed(home, source)
    before = tree(home)
    row = adapter.operate(request(source), verify_only=True)
    assert row.exit_code == 4 and "alias" in row.reason
    assert tree(home) == before


def test_command_family_gitlink_is_unknown_not_retired(source, tmp_path):
    home = tmp_path / "home"
    adapter = seed(home, source)
    commit = git(source, "rev-parse", "HEAD")
    git(source, "rm", "-qr", ".claude/commands/cpp")
    git(source, "update-index", "--add", "--cacheinfo",
        f"160000,{commit},.claude/commands/cpp")
    (source / ".claude/commands/cpp").mkdir()
    git(source, "commit", "-qm", "unsupported command family gitlink")
    assert git(source, "ls-tree", "HEAD", ".claude/commands/cpp").startswith("160000 commit ")
    assert git(source, "status", "--porcelain") == ""
    (home / ".claude/.cpp-skill-install.lock").touch()
    before = tree(home)
    for verify_only in (True, False):
        row = adapter.operate(request(source), verify_only=verify_only)
        assert row.exit_code == 4 and row.after.state == "unknown", row
        assert tree(home) == before


def test_pinned_snapshot_under_symlinked_tmpdir(source, tmp_path, monkeypatch):
    real = tmp_path / "physical-tmp"
    real.mkdir()
    alias = tmp_path / "tmp-alias"
    alias.symlink_to(real, target_is_directory=True)
    assert alias.is_symlink() and alias.resolve() == real
    for temp in (real, alias):
        home = tmp_path / ("home-" + temp.name)
        seed(home, source)
        monkeypatch.setenv("TMPDIR", str(temp))
        result, report = cli(source, home, "refresh", "--select", "claude-links")
        assert result.returncode == 0, (temp.name, [(r["harness"], r["reason"]) for r in report["results"]])
        row = next(r for r in report["results"] if r["harness"] == "claude-links")
        assert row["after"]["state"] == "current" and row["after"]["examined_members"] > 0
        assert all(link.readlink().is_relative_to(source)
                   for kind in ("commands", "scripts")
                   for link in (home / ".claude" / kind).iterdir())
        assert list(real.iterdir()) == []


def _private_home_and_direct_tmpdir(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    """Create a 0700 private HOME and a direct non-symlink TMPDIR, exporting both."""
    base = tmp_path.resolve()
    home = base / "home"
    home.mkdir(mode=0o700, exist_ok=True)
    home.chmod(0o700)
    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    direct_tmp = base / "direct-tmp"
    direct_tmp.mkdir(mode=0o700, exist_ok=True)
    direct_tmp.chmod(0o700)
    assert not direct_tmp.is_symlink() and direct_tmp == direct_tmp.resolve()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("TMPDIR", str(direct_tmp))
    return home, direct_tmp


def _assert_clean_install_drift(home: Path, source: Path) -> None:
    drift_env = isolated_host_update_env(CPP_INSTALL_DRIFT_HOME=str(home),
                                         CPP_INSTALL_DRIFT_CHECKOUT=str(source),
                                         CPP_INSTALL_DRIFT_AGY_SELECTED="no")
    drift = subprocess.run(["bash", str(source / "scripts/install-drift.sh"), "--json"],
                           capture_output=True, text=True, env=drift_env, timeout=30)
    assert drift.returncode == 0, drift.stdout + drift.stderr
    drift_payload = json.loads(drift.stdout)
    assert drift_payload["helpers_missing_checked"] is True
    assert drift_payload["helpers_missing"] == 0
    assert drift_payload["helpers_unlinked"] == 0
    assert drift_payload["helpers_orphaned"] == 0


@pytest.mark.skipif(not shutil.which("bash"), reason="requires bash for flow-helpers-install.sh and install-drift.sh")
def test_flow_helpers_install_and_claude_links_agree_on_projection_json(source, tmp_path, monkeypatch):
    """End-to-end #2113 regression: flow-helpers-install.sh, cpp-host-update claude-links,
    install-drift.sh, and installed counter-model-receipt.py all agree on the 100644 projection file."""
    projection_src = source / "scripts/counter-model-codex-projection.json"
    assert projection_src.is_file() and not (projection_src.stat().st_mode & 0o111)
    assert git(source, "ls-tree", "HEAD", "scripts/counter-model-codex-projection.json").startswith("100644")

    home, _direct_tmp = _private_home_and_direct_tmpdir(tmp_path, monkeypatch)
    helper_env = isolated_host_update_env(FLOW_HELPERS_HOME=str(home), FLOW_HELPERS_SOURCE=str(source / "scripts"))
    installed = subprocess.run(["bash", str(source / "scripts/flow-helpers-install.sh")],
                               capture_output=True, text=True, env=helper_env, timeout=30)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    proj_link = home / ".claude/scripts/counter-model-codex-projection.json"
    assert proj_link.is_symlink() and proj_link.readlink() == projection_src

    refreshed, refresh_report = cli(source, home, "refresh", "--select", "claude-links")
    assert refreshed.returncode == 0, refresh_report
    row = next(r for r in refresh_report["results"] if r["harness"] == "claude-links")
    assert row["after"]["state"] == "current" and row["after"]["conflicts"] == []

    verified, verify_report = cli(source, home, "verify", "--select", "claude-links")
    assert verified.returncode == 0, verify_report
    verify_row = next(r for r in verify_report["results"] if r["harness"] == "claude-links")
    assert verify_row["after"]["state"] == "current"

    checked = subprocess.run(["bash", str(source / "scripts/flow-helpers-install.sh"), "--check"],
                             capture_output=True, text=True, env=helper_env, timeout=30)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "OK counter-model-codex-projection.json" in checked.stdout
    assert "MISSING " not in checked.stdout

    _assert_clean_install_drift(home, source)

    # Confirm counter-model-receipt.py loaded via the installed ~/.claude/scripts/ symlink
    # still resolves and validates its sealed counter-model-codex-projection.json companion.
    receipt_link = home / ".claude/scripts/counter-model-receipt.py"
    assert receipt_link.is_symlink()
    probe = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            (
                "import importlib.util, sys; "
                "spec = importlib.util.spec_from_file_location('cmr', sys.argv[1]); "
                "mod = importlib.util.module_from_spec(spec); "
                "spec.loader.exec_module(mod); "
                "proj = mod._codex_model_projection(); "
                "assert proj and all(isinstance(v, frozenset) for v in proj.values())"
            ),
            str(receipt_link),
        ],
        capture_output=True,
        text=True,
        env=dict(os.environ),
        timeout=30,
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr


@pytest.mark.skipif(not shutil.which("bash"), reason="requires bash for flow-helpers-install.sh and install-drift.sh")
def test_claude_links_creates_missing_companion_data_link_and_satisfies_drift(source, tmp_path, monkeypatch):
    """A host initialized with executable links only (no flow-helpers-install.sh) gets
    counter-model-codex-projection.json linked by cpp-host-update refresh and passes drift checks."""
    home, _direct_tmp = _private_home_and_direct_tmpdir(tmp_path, monkeypatch)
    seed(home, source, ("scripts",))
    proj_link = home / ".claude/scripts/counter-model-codex-projection.json"
    assert not proj_link.exists() and not proj_link.is_symlink()

    refreshed, report = cli(source, home, "refresh", "--select", "claude-links")
    assert refreshed.returncode == 0, report
    row = next(r for r in report["results"] if r["harness"] == "claude-links")
    assert row["after"]["state"] == "current"
    assert proj_link.is_symlink() and proj_link.readlink() == source / "scripts/counter-model-codex-projection.json"

    helper_env = isolated_host_update_env(FLOW_HELPERS_HOME=str(home), FLOW_HELPERS_SOURCE=str(source / "scripts"))
    checked = subprocess.run(["bash", str(source / "scripts/flow-helpers-install.sh"), "--check"],
                             capture_output=True, text=True, env=helper_env, timeout=30)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "OK counter-model-codex-projection.json" in checked.stdout
    assert "MISSING " not in checked.stdout

    _assert_clean_install_drift(home, source)


def test_unlisted_nonexecutable_script_symlink_remains_unmanaged(source, tmp_path):
    """ADR 0008 negative control: unlisted 100644 files under scripts/ are never linked and
    any symlink to them in ~/.claude/scripts/ still reports State.UNMANAGED (exit 1) and stays preserved."""
    plain = source / "scripts/fixture-plain.py"
    plain.write_text("# non-executable unlisted helper\n")
    plain.chmod(0o644)
    git(source, "add", "scripts/fixture-plain.py")
    git(source, "commit", "-qm", "add unlisted 100644 script fixture")
    existing_nonexec = source / "scripts/cpp-host-update.py"
    assert existing_nonexec.is_file() and not (existing_nonexec.stat().st_mode & 0o111)
    assert git(source, "ls-tree", "HEAD", "scripts/cpp-host-update.py").startswith("100644")
    assert git(source, "ls-tree", "HEAD", "scripts/fixture-plain.py").startswith("100644")

    home = tmp_path / "home"
    seed(home, source, ("scripts",))
    clean, clean_report = cli(source, home, "refresh", "--select", "claude-links")
    assert clean.returncode == 0, clean_report
    assert (home / ".claude/scripts/counter-model-codex-projection.json").is_symlink()
    assert not (home / ".claude/scripts/cpp-host-update.py").exists()
    assert not (home / ".claude/scripts/fixture-plain.py").exists()

    unlisted_a = home / ".claude/scripts/cpp-host-update.py"
    unlisted_b = home / ".claude/scripts/fixture-plain.py"
    unlisted_a.symlink_to(existing_nonexec)
    unlisted_b.symlink_to(plain)
    assert unlisted_a.is_symlink() and unlisted_b.is_symlink()

    before = tree(home)
    for op in ("verify", "refresh"):
        proc, report = cli(source, home, op, "--select", "claude-links")
        assert proc.returncode == 1, report
        row = next(r for r in report["results"] if r["harness"] == "claude-links")
        assert row["after"]["state"] == "unmanaged"
        conflicts = {c["package"]: c for c in row["after"]["conflicts"]}
        assert "scripts/cpp-host-update.py" in conflicts
        assert "scripts/fixture-plain.py" in conflicts
        assert "orphan ownership unproven" in conflicts["scripts/cpp-host-update.py"]["reason"]
        assert "orphan ownership unproven" in conflicts["scripts/fixture-plain.py"]["reason"]
        assert tree(home) == before


@pytest.mark.parametrize("tracked", [False, True], ids=["on-disk-chmod", "tracked-100755"])
def test_companion_data_file_marked_executable_is_refused(source, tmp_path, tracked):
    """Managed companion JSON data must remain 100644; executable mode is refused (exit 4)."""
    home = tmp_path / "home"
    adapter = seed(home, source, ("scripts",))
    assert adapter.operate(request(source), verify_only=False).exit_code == 0

    projection = source / "scripts/counter-model-codex-projection.json"
    projection.chmod(0o755)
    assert projection.stat().st_mode & 0o111
    if tracked:
        git(source, "add", "scripts/counter-model-codex-projection.json")
        git(source, "commit", "-qm", "mistakenly mark projection json executable")
        assert git(source, "ls-tree", "HEAD", "scripts/counter-model-codex-projection.json").startswith("100755")

    before = tree(home)
    row = adapter.operate(request(source), verify_only=False)
    assert row.exit_code == 4 and row.after.state == "unknown"
    if tracked:
        assert "100644" in row.reason
    assert tree(home) == before


def test_retired_allowlisted_companion_data_pruned_unlisted_nonexec_preserved(source, tmp_path, monkeypatch):
    """Retiring an allowlisted 100644 companion data file (removing it from scripts/,
    flow-helpers-install.sh, and active SCRIPT_DATA_FILES while recording historical ownership
    in RETIRED_SCRIPT_DATA_FILES) prunes its dangling link; retiring an unlisted 100644 file
    leaves its dangling link preserved as UNMANAGED."""
    unlisted = source / "scripts/unlisted-data.py"
    unlisted.write_text("# unlisted 100644 helper\n")
    unlisted.chmod(0o644)
    git(source, "add", "scripts/unlisted-data.py")
    git(source, "commit", "-qm", "add unlisted 100644 file")

    home = tmp_path / "home"
    adapter = seed(home, source, ("scripts",))
    proj_link = home / ".claude/scripts/counter-model-codex-projection.json"
    unlisted_link = home / ".claude/scripts/unlisted-data.py"
    proj_link.symlink_to(source / "scripts/counter-model-codex-projection.json")
    unlisted_link.symlink_to(unlisted)

    # Simulate real retirement: delete the tracked file AND remove it from flow-helpers-install.sh,
    # then move its name from active SCRIPT_DATA_FILES into historical RETIRED_SCRIPT_DATA_FILES.
    installer = source / "scripts/flow-helpers-install.sh"
    installer_lines = [
        line for line in installer.read_text().splitlines(keepends=True)
        if "counter-model-codex-projection.json" not in line
    ]
    installer.write_text("".join(installer_lines))
    (source / "scripts/counter-model-codex-projection.json").unlink()
    unlisted.unlink()
    git(source, "commit", "-am", "retire companion data from installer and tree plus unlisted 100644 file")
    assert proj_link.is_symlink() and not proj_link.exists()
    assert unlisted_link.is_symlink() and not unlisted_link.exists()

    req = request(source)
    scripts_kind = next(k for k in links_mod.KINDS if k.name == "scripts")
    monkeypatch.setattr(links_mod, "SCRIPT_DATA_FILES", frozenset())
    monkeypatch.setattr(links_mod, "RETIRED_SCRIPT_DATA_FILES", frozenset())
    assert not adapter.retired(scripts_kind, "counter-model-codex-projection.json", req)

    monkeypatch.setattr(links_mod, "RETIRED_SCRIPT_DATA_FILES", frozenset({"counter-model-codex-projection.json"}))
    assert "counter-model-codex-projection.json" not in adapter.manifest(req)["scripts"]
    assert adapter.retired(scripts_kind, "counter-model-codex-projection.json", req)
    assert not adapter.retired(scripts_kind, "unlisted-data.py", req)

    row = adapter.operate(req, verify_only=False)
    assert row.exit_code == 1 and row.action == "refreshed"
    assert not proj_link.is_symlink()
    assert unlisted_link.is_symlink()
    assert any(
        c.package == "scripts/unlisted-data.py" and "orphan ownership unproven" in c.reason
        for c in row.after.conflicts
    )


@pytest.mark.skipif(not shutil.which("bash"), reason="requires bash for flow-helpers-install.sh")
def test_script_data_files_matches_flow_helpers_install_nonexec_helpers(source, tmp_path, monkeypatch):
    """Pin SCRIPT_DATA_FILES against the actual helper population installed by
    flow-helpers-install.sh and tracked at HEAD in the same source revision."""
    home, _direct_tmp = _private_home_and_direct_tmpdir(tmp_path, monkeypatch)
    helper_env = isolated_host_update_env(FLOW_HELPERS_HOME=str(home), FLOW_HELPERS_SOURCE=str(source / "scripts"))
    installed = subprocess.run(["bash", str(source / "scripts/flow-helpers-install.sh")],
                               capture_output=True, text=True, env=helper_env, timeout=30)
    assert installed.returncode == 0, installed.stdout + installed.stderr

    installed_dir = home / ".claude/scripts"
    installed_helpers = set()
    for entry in installed_dir.iterdir():
        assert entry.is_symlink() and entry.readlink() == source / "scripts" / entry.name
        installed_helpers.add(entry.name)
    assert installed_helpers

    ls_tree = subprocess.run(
        ["git", "-C", str(source), "ls-tree", "-z", "HEAD", "scripts/"],
        env=isolated_git_environment(),
        capture_output=True,
        check=True,
    ).stdout
    modes = {}
    for row in ls_tree.split(b"\0"):
        if not row:
            continue
        header, raw_path = row.split(b"\t", 1)
        mode, typ, _oid = header.decode().split()
        if typ != "blob":
            continue
        rel = raw_path.decode()
        if rel.startswith("scripts/") and "/" not in rel[len("scripts/"):]:
            modes[rel[len("scripts/"):]] = mode

    missing_from_git = sorted(installed_helpers - modes.keys())
    assert not missing_from_git, f"helpers installed by flow-helpers-install.sh not tracked at HEAD: {missing_from_git}"

    nonexec_helpers = {name for name in installed_helpers if modes[name] != "100755"}
    assert nonexec_helpers == set(links_mod.SCRIPT_DATA_FILES)
    assert all(modes[name] == "100644" for name in links_mod.SCRIPT_DATA_FILES)
    assert links_mod.SCRIPT_DATA_FILES.isdisjoint(links_mod.RETIRED_SCRIPT_DATA_FILES)


def test_claude_links_batches_dir_fsync_once_per_modified_kind_and_fails_loudly(source, tmp_path, monkeypatch):
    """ClaudeLinks flushes each modified kind dir once per refresh and propagates fsync errors."""
    home = tmp_path / "home"
    adapter = seed(home, source)
    commands_dir = home / ".claude/commands"
    scripts_dir = home / ".claude/scripts"
    commands_id = (os.lstat(commands_dir).st_dev, os.lstat(commands_dir).st_ino)
    scripts_id = (os.lstat(scripts_dir).st_dev, os.lstat(scripts_dir).st_ino)
    before_commands = set(os.listdir(commands_dir))
    before_scripts = set(os.listdir(scripts_dir))

    fsync_ids: list[tuple[int, int]] = []
    real_fsync = os.fsync

    def traced_fsync(fd: int) -> None:
        real_fsync(fd)
        info = os.fstat(fd)
        fsync_ids.append((info.st_dev, info.st_ino))

    monkeypatch.setattr(links_mod.os, "fsync", traced_fsync)
    row = adapter.operate(request(source), verify_only=False)
    assert row.exit_code == 0 and row.action == "refreshed", row
    assert len(set(os.listdir(commands_dir)) - before_commands) >= 2, "expected multiple command links created"
    assert len(set(os.listdir(scripts_dir)) - before_scripts) >= 2, "expected multiple script links created"
    assert fsync_ids.count(commands_id) == 1, f"expected 1 batched fsync on commands dir, got {fsync_ids}"
    assert fsync_ids.count(scripts_id) == 1, f"expected 1 batched fsync on scripts dir, got {fsync_ids}"

    # No-op second refresh performs zero fsyncs on either kind directory.
    fsync_ids.clear()
    noop = adapter.operate(request(source), verify_only=False)
    assert noop.exit_code == 0 and noop.action == "unchanged", noop
    assert commands_id not in fsync_ids and scripts_id not in fsync_ids, (
        f"expected 0 kind-dir fsyncs on unchanged links refresh, got {fsync_ids}"
    )

    # Fault injection: EIO specifically on the modified scripts kind directory fails loudly (exit 1, action failed).
    home_err = tmp_path / "home-err"
    adapter_err = seed(home_err, source, ("scripts",))
    scripts_err_dir = home_err / ".claude/scripts"
    scripts_err_id = (os.lstat(scripts_err_dir).st_dev, os.lstat(scripts_err_dir).st_ino)
    before_err_scripts = set(os.listdir(scripts_err_dir))
    injected = {"hit": False}

    def fail_scripts_dir_fsync(fd: int) -> None:
        info = os.fstat(fd)
        if (info.st_dev, info.st_ino) == scripts_err_id and not injected["hit"]:
            injected["hit"] = True
            raise OSError(errno.EIO, "simulated links dir fsync EIO")
        real_fsync(fd)

    monkeypatch.setattr(links_mod.os, "fsync", fail_scripts_dir_fsync)
    failed = adapter_err.operate(request(source), verify_only=False)
    assert injected["hit"], "expected os.fsync EIO injection on modified scripts dir to fire"
    assert len(set(os.listdir(scripts_err_dir)) - before_err_scripts) >= 1, (
        "expected link modifications before the injected directory barrier"
    )
    assert failed.exit_code == 1 and failed.action == "failed", failed
    assert "OSError" in failed.reason, f"expected failure reason to report injected OSError, got {failed.reason!r}"
