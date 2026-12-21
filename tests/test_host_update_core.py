"""The real core consumes real builds/ledgers; no copied report stand-ins."""

from __future__ import annotations

import hashlib
import json
import os
import py_compile
import shutil
import stat
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from lib.host_update.driver import inspect, refresh, run
from lib.host_update.fixture import FIXTURE_MARKER, FixtureAdapter
from lib.host_update.models import Action, AdapterError, Request, Revision, State
from lib.host_update.scope import Scope

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="requires git for real source binding")


class Case:
    def __init__(self, root: Path, *, second_package: bool = False) -> None:
        self.root = root
        root.mkdir(parents=True)
        (root / ".cpp-host-update-fixture").write_bytes(FIXTURE_MARKER)
        self.source = root / "source"
        self.source.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "fixture")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", "/dev/null")
        (self.source / "topic").mkdir()
        (self.source / "topic" / "SKILL.md").write_bytes(b"fixture skill v1\n")
        (self.source / "topic" / "guide.md").write_bytes(b"fixture guide v1\n")
        self.rows = [{"name": "topic", "canonical_source": "fixture/topic", "members": {
            "SKILL.md": {"source": "topic/SKILL.md"},
            "references/guide.md": {"source": "topic/guide.md"},
        }}]
        if second_package:
            (self.source / "old").mkdir()
            (self.source / "old" / "SKILL.md").write_bytes(b"orphan candidate\n")
            self.rows.append({"name": "old", "canonical_source": "fixture/old", "members": {
                "SKILL.md": {"source": "old/SKILL.md"},
            }})
        self.revision = self.commit()
        for name in ("a", "b"):
            (root / name).mkdir()

    def git(self, *args: str) -> str:
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.run(["git", "-C", str(self.source), *args], capture_output=True,
                              text=True, check=True, timeout=10, env=env).stdout.strip()

    def commit(self) -> str:
        self.git("add", ".")
        self.git("commit", "-qm", "fixture revision")
        self.revision = self.git("rev-parse", "HEAD")
        return self.revision

    def spec(self, name: str = "a") -> dict:
        return {"harness": f"fixture-{name}", "selected": True, "source": "source",
                "install": f"{name}/skills", "ledger": f"{name}/skills/.managed/ownership.json",
                "lock": f"{name}/.install.lock", "work": f"{name}/skills/.managed/work", "packages": self.rows}

    def adapter(self, name: str = "a") -> FixtureAdapter:
        return FixtureAdapter(self.root, self.spec(name))

    def request(self, **kwargs) -> Request:
        return Request(Revision(self.revision, self.source), **kwargs)

    def descriptor(self, *, two: bool = False) -> None:
        (self.root / "fixture.json").write_text(json.dumps({
            "schema": 1, "source": "source", "revision": self.revision,
            "adapters": [self.spec("a"), *([self.spec("b")] if two else [])],
        }))


def tree_snapshot(root: Path) -> dict:
    result = {}
    if not root.exists():
        return result
    for path in root.rglob("*"):
        mode = path.lstat().st_mode
        result[str(path.relative_to(root))] = (
            stat.S_IFMT(mode), stat.S_IMODE(mode),
            hashlib.sha256(path.read_bytes()).hexdigest() if stat.S_ISREG(mode) else "",
        )
    return result


def test_real_build_install_and_verify(tmp_path):
    case = Case(tmp_path / "fixture")
    assert inspect(case.adapter(), case.request()).after.state == State.ABSENT
    answer = refresh(case.adapter(), case.request())
    assert answer.exit_code == 0, answer
    assert answer.after.state == State.CURRENT
    observed = inspect(case.adapter(), case.request())
    assert observed.exit_code == 0
    assert observed.after.examined_members == observed.after.expected_members == 2
    assert observed.effectiveness.state == "unknown"


def test_missing_and_edited_conflicts_preserve_both(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    skill = case.root / "a/skills/topic/SKILL.md"
    guide = case.root / "a/skills/topic/references/guide.md"
    skill.write_bytes(b"personal edit")
    guide.unlink()
    assert skill.read_bytes() != (case.source / "topic/SKILL.md").read_bytes()
    assert not guide.exists()
    before = tree_snapshot(case.root / "a")
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 1 and result.before.state == State.HAND_EDITED
    assert {c.state for c in result.before.conflicts} >= {State.HAND_EDITED, State.ABSENT}
    assert tree_snapshot(case.root / "a") == before


def test_missing_member_repaired_but_foreign_sibling_unchanged(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    skill = case.root / "a/skills/topic/SKILL.md"
    skill.unlink()
    foreign = case.root / "a/skills/personal"
    foreign.mkdir()
    (foreign / "SKILL.md").write_bytes(b"user-owned")
    original = tree_snapshot(foreign)
    assert not skill.exists()
    assert refresh(case.adapter(), case.request()).exit_code == 0
    assert tree_snapshot(foreign) == original


def test_unexpected_internal_content_refused_without_reading_it(tmp_path, monkeypatch):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    extra = case.root / "a/skills/topic/personal.data"
    extra.write_bytes(b"foreign fixture bytes")
    assert extra.exists()
    reader = Scope.read

    def bounded(self, path):
        assert path != extra, "foreign content must not be opened for hashing"
        return reader(self, path)

    monkeypatch.setattr(Scope, "read", bounded)
    original = tree_snapshot(case.root / "a")
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 1 and result.before.state == State.UNMANAGED
    assert tree_snapshot(case.root / "a") == original


def test_unmanaged_same_name_target_preserved(tmp_path):
    case = Case(tmp_path / "fixture")
    target = case.root / "a/skills/topic"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_bytes(b"foreign skill")
    assert not (case.root / "a/skills/.managed/ownership.json").exists()
    original = tree_snapshot(target)
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 1 and result.before.state == State.UNMANAGED
    assert tree_snapshot(target) == original


def test_owned_mode_drift_is_hand_edited_and_preserved(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    skill = case.root / "a/skills/topic/SKILL.md"
    skill.chmod(0o755)
    assert stat.S_IMODE(skill.stat().st_mode) == 0o755
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 1 and result.before.state == State.HAND_EDITED
    assert stat.S_IMODE(skill.stat().st_mode) == 0o755


def test_record_only_reconciliation_does_not_republish_package(tmp_path, monkeypatch):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    (case.source / "topic/SKILL.md").write_bytes(b"v2\n")
    case.commit()
    installed = case.root / "a/skills/topic/SKILL.md"
    installed.write_bytes(b"v2\n")
    assert inspect(case.adapter(), case.request()).after.state == State.HAND_EDITED
    original = tree_snapshot(case.root / "a/skills/topic")

    def forbidden(*args):
        raise AssertionError("record-only reconciliation must not rename package trees")

    monkeypatch.setattr(Scope, "rename", forbidden)
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0 and result.metadata_refreshed
    assert tree_snapshot(case.root / "a/skills/topic") == original
    assert inspect(case.adapter(), case.request()).exit_code == 0


def test_retired_missing_record_member_requires_metadata_refresh(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    ledger_path = case.root / "a/skills/.managed/ownership.json"
    ledger = json.loads(ledger_path.read_bytes())
    members = ledger["adapters"]["fixture-a"]["topic"]["members"]
    members["retired.md"] = {"sha256": hashlib.sha256(b"retired fixture").hexdigest(), "mode": 0o644}
    ledger_path.write_text(json.dumps(ledger))
    assert not (case.root / "a/skills/topic/retired.md").exists()
    before = tree_snapshot(case.root / "a/skills/topic")
    assert inspect(case.adapter(), case.request()).after.state == State.STALE
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0 and result.metadata_refreshed
    assert tree_snapshot(case.root / "a/skills/topic") == before
    updated = json.loads(ledger_path.read_bytes())
    assert "retired.md" not in updated["adapters"]["fixture-a"]["topic"]["members"]


def test_adoption_cannot_create_two_cpp_owners_for_one_package(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    policy = dict(case.spec(), harness="another-fixture-owner")
    ledger = json.loads((case.root / "a/skills/.managed/ownership.json").read_bytes())
    assert "topic" in ledger["adapters"]["fixture-a"]
    assert "another-fixture-owner" not in ledger["adapters"]
    before = tree_snapshot(case.root / "a")
    result = refresh(FixtureAdapter(case.root, policy), case.request(adopt_paths=("topic",)))
    assert result.exit_code == 1
    assert tree_snapshot(case.root / "a") == before


@pytest.mark.parametrize("change", ["unchanged", "edited", "foreign"])
def test_prune_requires_every_orphan_member_to_be_proven_unchanged(tmp_path, change):
    case = Case(tmp_path / "fixture", second_package=True)
    assert refresh(case.adapter(), case.request()).exit_code == 0
    orphan = case.root / "a/skills/old"
    if change == "edited":
        (orphan / "SKILL.md").write_bytes(b"user edit")
        assert (orphan / "SKILL.md").read_bytes() != (case.source / "old/SKILL.md").read_bytes()
    elif change == "foreign":
        (orphan / "personal.data").write_bytes(b"user file")
        assert (orphan / "personal.data").exists()
    before = tree_snapshot(orphan)
    shutil.rmtree(case.source / "old")
    case.rows = case.rows[:1]
    case.commit()
    result = refresh(case.adapter(), case.request())
    if change == "unchanged":
        assert result.exit_code == 0 and not orphan.exists()
    else:
        assert result.exit_code == 1
        assert tree_snapshot(orphan) == before


def test_explicit_reviewed_adoption_retains_recoverable_backup(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    skill = case.root / "a/skills/topic/SKILL.md"
    skill.write_bytes(b"reviewed user edit")
    assert inspect(case.adapter(), case.request()).after.state == State.HAND_EDITED
    result = refresh(case.adapter(), case.request(adopt_paths=("topic/SKILL.md",)))
    assert result.exit_code == 0 and "backup retained" in result.remedy
    backups = list((case.root / "a/skills/.managed/work").glob("transaction-*/backup/topic/SKILL.md"))
    assert len(backups) == 1 and backups[0].read_bytes() == b"reviewed user edit"


@pytest.mark.parametrize("content", [b"{", b'{"schema":1,"schema":1}',
                                     b'{"producer":"foreign","schema":1,"packages":{}}'])
def test_unreadable_or_ambiguous_record_is_unknown(tmp_path, content):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    ledger = case.root / "a/skills/.managed/ownership.json"
    ledger.write_bytes(content)
    assert ledger.read_bytes() == content
    before = tree_snapshot(case.root / "a")
    answer = refresh(case.adapter(), case.request())
    assert answer.exit_code == 4 and answer.after.state == State.UNKNOWN
    assert tree_snapshot(case.root / "a") == before


def test_preflight_refusal_before_any_generic_filesystem_access(tmp_path, monkeypatch):
    case = Case(tmp_path / "fixture")

    class Refused(FixtureAdapter):
        def preflight(self, request):
            raise AdapterError("pi fixture path refused", state=State.UNMANAGED)

    def forbidden(*args, **kwargs):
        raise AssertionError("filesystem reached before preflight accepted")

    monkeypatch.setattr(Scope, "directory", forbidden)
    answer = refresh(Refused(case.root, case.spec()), case.request())
    assert answer.exit_code == 1 and answer.reason == "pi fixture path refused"


def test_adapter_markdown_mode_policy_rejects_executable_before_writes(tmp_path):
    case = Case(tmp_path / "fixture")
    (case.source / "helper.sh").write_bytes(b"fixture executable content\n")
    case.rows[0]["members"]["helper.sh"] = {"source": "helper.sh", "mode": 0o755}
    case.commit()

    class MarkdownOnly(FixtureAdapter):
        def preflight(self, request):
            return replace(super().preflight(request),
                           member_allowed=lambda path, mode: path.endswith(".md") and mode == 0o644)

    assert case.rows[0]["members"]["helper.sh"]["mode"] == 0o755
    result = refresh(MarkdownOnly(case.root, case.spec()), case.request())
    assert result.exit_code == 1 and "adapter policy" in result.reason
    assert not (case.root / "a/.install.lock").exists()


def test_symlink_root_is_refused_without_touching_target(tmp_path):
    case = Case(tmp_path / "fixture")
    protected = case.root / "protected-fixture"
    protected.mkdir()
    (protected / "sentinel").write_bytes(b"untouched")
    (case.root / "a/skills").symlink_to(protected, target_is_directory=True)
    assert (case.root / "a/skills").is_symlink()
    before = tree_snapshot(protected)
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 1
    assert tree_snapshot(protected) == before


def test_symlinked_system_ancestor_above_install_root_is_supported(tmp_path):
    actual = tmp_path / "actual-home"
    actual.mkdir()
    alias = tmp_path / "system-home"
    alias.symlink_to(actual, target_is_directory=True)
    case = Case(alias / "fixture")
    assert alias.is_symlink() and not (case.root / "a").is_symlink()
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0, result.reason
    assert inspect(case.adapter(), case.request()).exit_code == 0


def test_symlink_below_install_root_remains_refused(tmp_path):
    case = Case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    references = case.root / "a/skills/topic/references"
    shutil.rmtree(references)
    protected = case.root / "protected-fixture"
    protected.mkdir()
    (protected / "sentinel").write_bytes(b"must not be opened")
    references.symlink_to(protected, target_is_directory=True)
    assert references.is_symlink()
    before = tree_snapshot(protected)
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 1
    assert tree_snapshot(protected) == before


def test_descriptor_alias_below_fixture_anchor_is_not_a_system_ancestor(tmp_path):
    case = Case(tmp_path / "fixture")
    protected = case.root / "protected-fixture"
    protected.mkdir()
    (protected / "sentinel").write_bytes(b"untouched")
    (case.root / "alias").symlink_to(protected, target_is_directory=True)
    assert (case.root / "alias").is_symlink()
    spec = dict(case.spec(), install="alias/skills", ledger="alias/skills/.managed/ownership.json",
                work="alias/skills/.managed/work")
    before = tree_snapshot(protected)
    assert refresh(FixtureAdapter(case.root, spec), case.request()).exit_code == 1
    assert tree_snapshot(protected) == before


@pytest.mark.parametrize("lock", ["a/skills/.managed", "a/skills/.managed/work/lock"])
def test_coordination_lock_cannot_be_management_data_or_transient_content(tmp_path, lock):
    case = Case(tmp_path / "fixture")
    spec = dict(case.spec(), lock=lock)
    before = tree_snapshot(case.root / "a")
    result = refresh(FixtureAdapter(case.root, spec), case.request())
    assert result.exit_code == 1
    assert tree_snapshot(case.root / "a") == before


def test_dirty_source_and_wrong_build_revision_fail_unknown(tmp_path):
    case = Case(tmp_path / "fixture")
    (case.source / "topic/SKILL.md").write_bytes(b"not committed")
    assert case.git("status", "--porcelain")
    assert refresh(case.adapter(), case.request()).exit_code == 4
    assert not (case.root / "a/.install.lock").exists()
    case.commit()

    class Wrong(FixtureAdapter):
        def build(self, revision, policy):
            return replace(super().build(revision, policy), revision="0" * 40)

    assert refresh(Wrong(case.root, case.spec()), case.request()).exit_code == 4


def test_zero_validated_expected_population_never_current(tmp_path):
    case = Case(tmp_path / "fixture")
    case.rows.clear()
    assert not case.rows
    result = inspect(case.adapter(), case.request())
    assert result.exit_code == 4 and "population is zero" in result.reason


def test_source_binding_ignores_foreign_git_environment(tmp_path, monkeypatch):
    case = Case(tmp_path / "fixture")
    foreign = Case(tmp_path / "foreign")
    (foreign.source / "topic/SKILL.md").write_bytes(b"different source repository\n")
    foreign.commit()
    assert foreign.revision != case.revision
    monkeypatch.setenv("GIT_DIR", str(foreign.source / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(foreign.source))
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 0, result.reason
    assert result.revision == case.revision


def test_ignored_worktree_file_cannot_be_attributed_to_source_commit(tmp_path):
    case = Case(tmp_path / "fixture")
    (case.source / ".gitignore").write_text("ignored.md\n")
    (case.source / "ignored.md").write_bytes(b"not part of the source commit\n")
    case.commit()
    assert case.git("status", "--porcelain") == ""
    assert case.git("ls-files", "ignored.md") == ""
    case.rows[0]["members"]["references/ignored.md"] = {"source": "ignored.md"}
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 4, "untracked source bytes cannot inherit a commit's provenance"
    assert not (case.root / "a/skills/topic").exists()


def test_selected_absent_vs_unselected_not_applicable_without_mutation(tmp_path):
    case = Case(tmp_path / "fixture")
    before = tree_snapshot(case.root / "a")
    assert inspect(case.adapter(), case.request()).after.state == State.ABSENT
    assert inspect(case.adapter(), case.request(selected=False)).exit_code == 5
    assert tree_snapshot(case.root / "a") == before


def test_partial_failures_keep_other_adapter_outcomes_and_exit_precedence(tmp_path):
    case = Case(tmp_path / "fixture")

    class Refused(FixtureAdapter):
        def preflight(self, request):
            raise AdapterError("fixture policy refusal", state=State.UNMANAGED)

    class Unknown(FixtureAdapter):
        def preflight(self, request):
            raise AdapterError("fixture unexaminable", exit_code=4)

    refused = Refused(case.root, dict(case.spec(), harness="refused"))
    unknown = Unknown(case.root, dict(case.spec(), harness="unknown"))
    result = run([unknown, case.adapter("b"), refused], case.request())
    assert result.exit_code == 1
    assert [row.exit_code for row in result.results] == [4, 0, 1]
    assert all(row.revision == case.revision for row in result.results)
    assert inspect(case.adapter("b"), case.request()).exit_code == 0


def test_genuinely_unwritable_destination_does_not_stop_other_adapter(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("requires unprivileged identity to prove failed write")
    case = Case(tmp_path / "fixture")
    parent = case.root / "a"
    parent.chmod(0o500)
    try:
        with pytest.raises(PermissionError):
            (parent / "write-precondition").write_bytes(b"must fail")
        result = run([case.adapter(), case.adapter("b")], case.request())
        assert result.exit_code == 1
        assert result.results[0].exit_code == 1 and result.results[1].exit_code == 0
    finally:
        parent.chmod(0o700)


def _python_package_case(root: Path, *, second_package: bool = False) -> Case:
    case = Case(root, second_package=second_package)
    (case.source / "topic/top.py").write_text("VALUE = 1\n")
    (case.source / "topic/lib").mkdir()
    (case.source / "topic/lib/helper.py").write_text("HELPER = 1\n")
    (case.source / "topic/lib/counter_model").mkdir()
    (case.source / "topic/lib/counter_model/__init__.py").write_text("from .adapter import NAME\n")
    (case.source / "topic/lib/counter_model/adapter.py").write_text("NAME = 'v1'\n")
    topic_members = case.rows[0]["members"]
    assert isinstance(topic_members, dict)
    topic_members.update({
        "top.py": {"source": "topic/top.py"},
        "lib/helper.py": {"source": "topic/lib/helper.py"},
        "lib/counter_model/__init__.py": {"source": "topic/lib/counter_model/__init__.py"},
        "lib/counter_model/adapter.py": {"source": "topic/lib/counter_model/adapter.py"},
    })
    if second_package:
        (case.source / "old/lib").mkdir()
        (case.source / "old/lib/mod.py").write_text("ORPHAN = True\n")
        orphan_members = case.rows[1]["members"]
        assert isinstance(orphan_members, dict)
        orphan_members["lib/mod.py"] = {"source": "old/lib/mod.py"}
    case.commit()
    return case


def _compile_local_pyc(src: Path, *, optimize: int = 0) -> Path:
    tag = sys.implementation.cache_tag
    suffix = f".opt-{optimize}.pyc" if optimize else ".pyc"
    cfile = src.parent / "__pycache__" / f"{src.stem}.{tag}{suffix}"
    return Path(py_compile.compile(str(src), cfile=str(cfile), optimize=optimize, doraise=True))


def test_pure_pycache_for_owned_python_modules_tolerated_and_cleaned_on_refresh(tmp_path, monkeypatch):
    case = _python_package_case(tmp_path / "fixture", second_package=True)
    assert refresh(case.adapter(), case.request()).exit_code == 0
    pkg = case.root / "a/skills/topic"
    compiled = [
        _compile_local_pyc(pkg / "top.py"),
        _compile_local_pyc(pkg / "lib/counter_model/__init__.py"),
        _compile_local_pyc(pkg / "lib/counter_model/adapter.py"),
        _compile_local_pyc(pkg / "lib/counter_model/adapter.py", optimize=1),
    ]
    empty_cache = pkg / "lib/__pycache__"
    empty_cache.mkdir()
    assert all(p.is_file() and p.parent.name == "__pycache__" for p in compiled)
    assert empty_cache.is_dir() and not list(empty_cache.iterdir())

    reader = Scope.read

    def no_pycache_reads(self, path):
        assert "__pycache__" not in path.parts, f"bytecode cache must not be opened for reading: {path}"
        return reader(self, path)

    monkeypatch.setattr(Scope, "read", no_pycache_reads)
    observed = inspect(case.adapter(), case.request())
    assert observed.exit_code == 0 and observed.after.state == State.CURRENT
    assert observed.after.conflicts == ()

    same_rev = refresh(case.adapter(), case.request())
    assert same_rev.exit_code == 0 and same_rev.action == Action.UNCHANGED
    assert same_rev.after.state == State.CURRENT

    # Revision-only bump (same member bytes): record_only must stay False while
    # __pycache__ exists so publish() atomically swaps in a clean tree.
    (case.source / "unrelated.txt").write_text("bump revision\n")
    case.commit()
    bumped = refresh(case.adapter(), case.request())
    assert bumped.exit_code == 0 and bumped.action == Action.REFRESHED
    assert not bumped.metadata_refreshed and bumped.after.state == State.CURRENT
    assert not (pkg / "__pycache__").exists()
    assert not (pkg / "lib/__pycache__").exists()
    assert not (pkg / "lib/counter_model/__pycache__").exists()

    # Content update with freshly generated __pycache__ also refreshes cleanly.
    pyc_again = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
    assert pyc_again.is_file()
    (case.source / "topic/lib/counter_model/adapter.py").write_text("NAME = 'v2'\n")
    case.commit()
    updated = refresh(case.adapter(), case.request())
    assert updated.exit_code == 0 and updated.after.state == State.CURRENT
    assert (pkg / "lib/counter_model/adapter.py").read_text() == "NAME = 'v2'\n"
    assert not (pkg / "lib/counter_model/__pycache__").exists()

    # Unchanged owned orphan with pure __pycache__/*.pyc prunes cleanly.
    orphan = case.root / "a/skills/old"
    orphan_pyc = _compile_local_pyc(orphan / "lib/mod.py")
    assert orphan_pyc.is_file()
    shutil.rmtree(case.source / "old")
    case.rows = case.rows[:1]
    case.commit()
    pruned = refresh(case.adapter(), case.request())
    assert pruned.exit_code == 0 and not orphan.exists()


@pytest.mark.parametrize("kind", [
    "sibling-file",
    "extra-file-in-pycache",
    "unowned-module-pyc",
    "arbitrary-tag-pyc-in-pycache",
    "pypy-arbitrary-suffix-in-pycache",
    "bare-pyc-in-pycache",
    "invalid-opt-pyc-in-pycache",
    "pyc-bak-in-pycache",
    "pyc-outside-pycache",
    "subdir-in-pycache",
    "empty-subdir-in-pycache",
    "pycache-without-owned-py",
    "empty-pycache-without-owned-py",
    "symlink-pyc-in-pycache",
    "symlink-pycache-dir",
    "symlink-pycache-dir-valid-pyc",
])
def test_impure_or_unowned_pycache_triggers_unmanaged_and_preserves_tree(tmp_path, monkeypatch, kind):
    case = _python_package_case(tmp_path / "fixture")
    assert refresh(case.adapter(), case.request()).exit_code == 0
    pkg = case.root / "a/skills/topic"
    protected = case.root / "protected-sentinel"
    protected.mkdir()
    sentinel = protected / "secret.txt"
    sentinel.write_bytes(b"must stay untouched\n")
    symlink_target = protected

    forbidden_paths: set[Path] = {sentinel}
    if kind == "sibling-file":
        target = pkg / "lib/counter_model/notes.txt"
        target.write_bytes(b"user note beside module\n")
        assert target.is_file()
        forbidden_paths.add(target)
    elif kind == "extra-file-in-pycache":
        pyc = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
        target = pyc.parent / "notes.txt"
        target.write_bytes(b"user note inside pycache\n")
        assert pyc.is_file() and target.is_file()
        forbidden_paths.update({pyc, target})
    elif kind == "unowned-module-pyc":
        pyc = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
        target = pyc.parent / "foreign.cpython-312.pyc"
        target.write_bytes(b"unowned pyc bytes")
        assert pyc.is_file() and target.is_file()
        forbidden_paths.update({pyc, target})
    elif kind == "arbitrary-tag-pyc-in-pycache":
        pyc = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
        target = pyc.parent / "adapter.backup.pyc"
        target.write_bytes(b"user backup text with pyc suffix\n")
        assert pyc.is_file() and target.is_file()
        forbidden_paths.update({pyc, target})
    elif kind == "pypy-arbitrary-suffix-in-pycache":
        pyc = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
        target = pyc.parent / "adapter.pypy3-backup.pyc"
        target.write_bytes(b"user backup text with pypy-like suffix\n")
        assert pyc.is_file() and target.is_file()
        forbidden_paths.update({pyc, target})
    elif kind == "bare-pyc-in-pycache":
        pyc = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
        target = pyc.parent / "adapter.pyc"
        target.write_bytes(b"untagged pyc bytes")
        assert pyc.is_file() and target.is_file()
        forbidden_paths.update({pyc, target})
    elif kind == "invalid-opt-pyc-in-pycache":
        pyc = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
        target = pyc.parent / "adapter.cpython-312.opt-x.pyc"
        target.write_bytes(b"malformed opt pyc bytes")
        assert pyc.is_file() and target.is_file()
        forbidden_paths.update({pyc, target})
    elif kind == "pyc-bak-in-pycache":
        pyc = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
        target = pyc.parent / "adapter.cpython-312.pyc.bak"
        target.write_bytes(b"backup pyc bytes")
        assert pyc.is_file() and target.is_file()
        forbidden_paths.update({pyc, target})
    elif kind == "pyc-outside-pycache":
        target = pkg / "lib/counter_model/adapter.pyc"
        target.write_bytes(b"stray pyc outside pycache")
        assert target.is_file()
        forbidden_paths.add(target)
    elif kind == "subdir-in-pycache":
        pyc = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
        nested = pyc.parent / "sub"
        nested.mkdir()
        target = nested / "adapter.cpython-312.pyc"
        target.write_bytes(b"nested pyc")
        assert pyc.is_file() and nested.is_dir() and target.is_file()
        forbidden_paths.update({pyc, target})
    elif kind == "empty-subdir-in-pycache":
        pyc = _compile_local_pyc(pkg / "lib/counter_model/adapter.py")
        nested = pyc.parent / "sub"
        nested.mkdir()
        assert pyc.is_file() and nested.is_dir() and not list(nested.iterdir())
        forbidden_paths.add(pyc)
    elif kind == "pycache-without-owned-py":
        cache = pkg / "references/__pycache__"
        cache.mkdir()
        target = cache / "guide.cpython-312.pyc"
        target.write_bytes(b"pyc beside markdown only")
        assert target.is_file()
        forbidden_paths.add(target)
    elif kind == "empty-pycache-without-owned-py":
        cache = pkg / "references/__pycache__"
        cache.mkdir()
        assert cache.is_dir() and not list(cache.iterdir())
    elif kind == "symlink-pyc-in-pycache":
        cache = pkg / "lib/counter_model/__pycache__"
        cache.mkdir()
        link = cache / "adapter.cpython-312.pyc"
        link.symlink_to(sentinel)
        assert link.is_symlink()
        forbidden_paths.add(link)
    elif kind == "symlink-pycache-dir":
        # Empty target dir isolates symlink refusal from impure-filename rejection.
        symlink_target = case.root / "protected-empty-cache"
        symlink_target.mkdir()
        link = pkg / "lib/counter_model/__pycache__"
        link.symlink_to(symlink_target, target_is_directory=True)
        assert link.is_symlink() and not list(symlink_target.iterdir())
    elif kind == "symlink-pycache-dir-valid-pyc":
        # Target holding only a matching .pyc isolates symlink refusal from purity checks.
        symlink_target = case.root / "protected-valid-cache"
        symlink_target.mkdir()
        tag = sys.implementation.cache_tag
        valid_pyc = symlink_target / f"adapter.{tag}.pyc"
        py_compile.compile(str(pkg / "lib/counter_model/adapter.py"), cfile=str(valid_pyc), doraise=True)
        link = pkg / "lib/counter_model/__pycache__"
        link.symlink_to(symlink_target, target_is_directory=True)
        assert link.is_symlink() and valid_pyc.is_file()
        forbidden_paths.add(valid_pyc)

    reader = Scope.read

    def no_unowned_reads(self, path):
        assert path not in forbidden_paths, f"unowned path must not be read: {path}"
        return reader(self, path)

    monkeypatch.setattr(Scope, "read", no_unowned_reads)
    before_tree = tree_snapshot(case.root / "a")
    before_protected = tree_snapshot(symlink_target)

    observed = inspect(case.adapter(), case.request())
    assert observed.exit_code == 1 and observed.after.state == State.UNMANAGED

    # Commit a newer owned-member revision so refresh() exercises publication
    # refusal over an actively stale package, not only a same-revision check.
    (case.source / "topic/lib/counter_model/adapter.py").write_text("NAME = 'v2'\n")
    case.commit()
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 1 and result.after.state == State.UNMANAGED
    assert tree_snapshot(case.root / "a") == before_tree
    assert tree_snapshot(symlink_target) == before_protected


@pytest.mark.parametrize("filename", ["mod.backup.pyc", "mod.pypy3-backup.pyc"])
def test_orphan_with_arbitrary_tag_pyc_is_preserved_unmanaged(tmp_path, filename):
    case = _python_package_case(tmp_path / "fixture", second_package=True)
    assert refresh(case.adapter(), case.request()).exit_code == 0
    orphan = case.root / "a/skills/old"
    valid_pyc = _compile_local_pyc(orphan / "lib/mod.py")
    backup = valid_pyc.parent / filename
    backup.write_bytes(b"user backup file\n")
    assert valid_pyc.is_file() and backup.is_file()
    before_orphan = tree_snapshot(orphan)

    shutil.rmtree(case.source / "old")
    case.rows = case.rows[:1]
    case.commit()
    result = refresh(case.adapter(), case.request())
    assert result.exit_code == 1 and result.after.state == State.UNMANAGED
    assert tree_snapshot(orphan) == before_orphan
