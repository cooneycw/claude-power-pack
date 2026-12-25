"""Shared vectors for lib/source_fingerprint.py (#2227, design B).

Each case states one item recorded on #2227 and checks it from the reviewed
checkout's point of view: activity that design B RELEASES leaves the
fingerprint unchanged, and a change to a BOUND item changes the named
component. Every case asserts the state it builds before fingerprinting.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import source_fingerprint as sf  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git absent in the CI validate image")


def _git_version() -> tuple[int, int]:
    if shutil.which("git") is None:
        return (0, 0)  # the module is skipped anyway; collection must not need git (Codex #2227)
    out = subprocess.run(["git", "--version"], capture_output=True, text=True, check=True).stdout
    match = re.search(r"(\d+)\.(\d+)", out)
    assert match
    return int(match.group(1)), int(match.group(2))


requires_reftable = pytest.mark.skipif(
    _git_version() < (2, 46), reason="reftable root refs need git 2.46+ (for-each-ref --include-root-refs)"
)


def _common_dir(root: Path) -> Path:
    return Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))


@pytest.fixture(autouse=True)
def _isolated_git_config(tmp_path: Path, monkeypatch) -> Path:
    """The fingerprint's own git calls inherit this process's environment: give them the
    same isolation the fixtures' git has, so a developer's global core.hooksPath is never
    the directory a test writes or removes (Codex #2227 single-PR pass 1)."""
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True)
    global_config = home / ".gitconfig"
    global_config.write_text("")
    # The fingerprint's git keeps only an allowlisted environment (rev 117 ruling 6), so
    # GIT_CONFIG_GLOBAL never reaches it: HOME and XDG_CONFIG_HOME are what it reads.
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    return global_config


def _git(repo: Path, *args: str) -> str:
    from lib.disposable_git import isolated_git_environment

    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, text=True, capture_output=True,
        env=isolated_git_environment(),
    ).stdout.strip()


def _repo(path: Path, files: dict[str, bytes] | None = None, **init: str) -> Path:
    from lib.disposable_git import init_disposable_repository

    init_disposable_repository(path, initial_branch="main", **init)
    # The disposable helper points core.hooksPath at /dev/null; these cases need git's default.
    _git(path, "config", "--unset", "core.hooksPath")
    _git(path, "config", "user.email", "t@example.invalid")
    _git(path, "config", "user.name", "t")
    for rel, data in (files or {"a.txt": b"a\n"}).items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_bytes(data)
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "base")
    return path


@pytest.fixture(params=["main", "linked"])
def layout(request, tmp_path: Path) -> tuple[Path, Path]:
    """(reviewed checkout, sibling checkout) sharing one repository, both ways round."""
    main = _repo(tmp_path / "main")
    linked = tmp_path / "linked"
    _git(main, "worktree", "add", "-q", "-b", "side", str(linked))
    assert (linked / ".git").is_file()  # precondition: a real linked worktree
    return (main, linked) if request.param == "main" else (linked, main)


def _changed(root: Path, mutate) -> list[str]:
    before = sf.source_fingerprint(root)
    mutate()
    return sf.changed_components(before, sf.source_fingerprint(root))


# --- released by design: sibling activity passes --------------------------


def test_sibling_commit_on_its_own_branch_is_released(layout) -> None:
    root, sibling = layout

    def act() -> None:
        (sibling / "s.txt").write_text("s\n")
        _git(sibling, "add", "s.txt")
        _git(sibling, "commit", "-qm", "sibling work")

    assert _changed(root, act) == []


def test_sibling_fetch_bookkeeping_is_released(layout) -> None:
    root, sibling = layout

    def act() -> None:
        _git(sibling, "update-ref", "refs/remotes/origin/side", "HEAD")
        fetch_head = Path(_git(sibling, "rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD"))
        fetch_head.write_text(_git(sibling, "rev-parse", "HEAD") + "\t\tbranch 'side' of origin\n")
        assert fetch_head.is_file()

    assert _changed(root, act) == []


def test_sibling_mid_rebase_is_released(layout) -> None:
    """Bound false refusal in #2211: a sibling mid-rebase refused every review."""
    root, sibling = layout

    def act() -> None:
        state = Path(_git(sibling, "rev-parse", "--path-format=absolute", "--git-path", "rebase-merge"))
        state.mkdir()
        (state / "git-rebase-todo").write_text("pick 0000000 sibling\n")
        assert (state / "git-rebase-todo").is_file()

    assert _changed(root, act) == []


def test_sibling_worktree_hooks_path_is_released(layout) -> None:
    """#2227 I2: a sibling's config --worktree core.hooksPath steers the sibling only."""
    root, sibling = layout
    _git(sibling, "config", "extensions.worktreeConfig", "true")

    def act() -> None:
        _git(sibling, "config", "--worktree", "core.hooksPath", "sibling-hooks")
        assert _git(sibling, "config", "--worktree", "core.hooksPath") == "sibling-hooks"

    assert _changed(root, act) == []


def test_other_branch_remote_override_is_released(layout) -> None:
    """#2227 I3: branch.<other>.* steers another branch, not this checkout."""
    root, _sibling = layout
    other = "elsewhere"
    _git(root, "branch", other)

    def act() -> None:
        _git(root, "config", f"branch.{other}.remote", "/somewhere/else")
        _git(root, "config", f"branch.{other}.vscode-merge-base", "origin/main")  # editor key

    assert _changed(root, act) == []


def test_first_creation_of_objects_info_is_released(layout) -> None:
    """#2227 I5: objects/info appearing (gc, repack) no longer refuses."""
    root, sibling = layout
    info = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "objects/info"))
    shutil.rmtree(info, ignore_errors=True)
    assert not info.exists()  # precondition

    def act() -> None:
        info.mkdir()
        (info / "packs").write_text("P pack-0.pack\n")

    assert _changed(root, act) == []


def test_lfs_store_and_rr_cache_are_released(layout) -> None:
    root, _sibling = layout
    common = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))

    def act() -> None:
        (common / "lfs" / "objects").mkdir(parents=True)
        (common / "lfs" / "objects" / "blob").write_bytes(b"lfs")
        (common / "rr-cache" / "abc").mkdir(parents=True)
        (common / "rr-cache" / "abc" / "preimage").write_text("x\n")

    assert _changed(root, act) == []


def test_intermediate_head_hop_is_released(tmp_path: Path) -> None:
    """#2227 I4: only the final ref and commit are bound; the reviewed bytes are the same."""
    root = _repo(tmp_path / "r")
    # HEAD -> hop1 -> hop2 -> main; repoint hop1 to hop3 -> main.
    _git(root, "symbolic-ref", "refs/heads/hop2", "refs/heads/main")
    _git(root, "symbolic-ref", "refs/heads/hop3", "refs/heads/main")
    _git(root, "symbolic-ref", "refs/heads/hop1", "refs/heads/hop2")
    _git(root, "symbolic-ref", "HEAD", "refs/heads/hop1")
    assert _git(root, "symbolic-ref", "HEAD") == "refs/heads/main"  # precondition: git resolves the chain

    def act() -> None:
        _git(root, "symbolic-ref", "refs/heads/hop1", "refs/heads/hop3")
        assert _git(root, "symbolic-ref", "HEAD") == "refs/heads/main"

    assert _changed(root, act) == []
    # Moving the FINAL branch is bound.
    _git(root, "branch", "twin")
    # hop2 is no longer on HEAD's chain, so repointing it changes nothing reviewed.
    assert _changed(root, lambda: _git(root, "symbolic-ref", "refs/heads/hop2", "refs/heads/twin")) == []
    assert "HEAD" in _changed(root, lambda: _git(root, "symbolic-ref", "refs/heads/hop1", "refs/heads/twin"))


def test_an_untracked_embedded_repository_refuses_by_name(tmp_path: Path) -> None:
    """#2196 pass 4 HIGH 2, restated by #2227 rev 122: an untracked embedded repository is a
    stray .git, so it refuses with its remedy (rev 101 had bound its working files, which
    meant predicting git's own traversal of it). Its git activity is never read."""
    root = _repo(tmp_path / "r")
    embedded = _repo(root / "vendor" / "embedded", {"tool.py": b"one\n"})
    assert (embedded / ".git").is_dir()  # precondition
    assert _git(root, "ls-files", "--others", "--exclude-standard") == "vendor/embedded/"
    with pytest.raises(sf.Refused, match=r"neither the checkout's own nor a submodule's: vendor/embedded/\.git\. "
                                         r"Remedy: add its directory to \.gitignore"):
        sf.source_fingerprint(root)


def test_outer_ignore_rules_decide_the_embedded_directory(tmp_path: Path) -> None:
    root = _repo(tmp_path / "r", {".gitignore": b"ignored-embedded/\n"})
    embedded = _repo(root / "ignored-embedded", {"tool.py": b"one\n"})
    assert _git(root, "ls-files", "--others", "--exclude-standard") == ""  # precondition
    assert _changed(root, lambda: (embedded / "tool.py").write_text("two\n")) == []


# --- bound: a change refuses and is named ----------------------------------


def test_own_branch_move_is_bound(layout) -> None:
    root, _sibling = layout

    def act() -> None:
        _git(root, "commit", "-q", "--allow-empty", "-m", "moved")

    assert "HEAD" in _changed(root, act)


def test_own_branch_name_keeps_trailing_unicode_whitespace(tmp_path: Path) -> None:
    """#2211's case, kept: only git's line terminator is removed, never U+00A0."""
    root = _repo(tmp_path / "r")
    _git(root, "checkout", "-q", "-b", "feat\u00a0")
    raw = subprocess.run(["git", "-C", str(root), "symbolic-ref", "HEAD"], capture_output=True, check=True).stdout
    assert raw == "refs/heads/feat\u00a0\n".encode()  # precondition
    assert _changed(root, lambda: _git(root, "config", "branch.feat\u00a0.merge", "refs/heads/x")) == ["config"]
    assert _changed(root, lambda: _git(root, "config", "branch.feat.merge", "refs/heads/x")) == []


def test_local_hooks_path_and_hook_writes_are_bound(layout) -> None:
    root, _sibling = layout

    def set_path() -> None:
        _git(root, "config", "core.hooksPath", ".myhooks")

    changed = _changed(root, set_path)
    assert "config" in changed and "hooks" in changed
    _git(root, "config", "--unset", "core.hooksPath")

    hooks = sf._git_path(root, "hooks")
    assert hooks.is_relative_to(_common_dir(root))  # precondition: the fixture's own hooks
    hooks.mkdir(parents=True, exist_ok=True)
    assert not hooks.is_relative_to(root) or ".git" in hooks.parts  # precondition: outside the files

    def plant() -> None:
        (hooks / "post-checkout").write_text("#!/bin/sh\nexit 0\n")
        os.chmod(hooks / "post-checkout", 0o755)

    assert _changed(root, plant) == ["hooks"]


def test_hooks_dir_created_on_a_repository_without_templates_is_bound(tmp_path: Path) -> None:
    """#2227 comment 1 (the #2226 CI 4506 root cause): CI's staged git creates no hooks/."""
    root = _repo(tmp_path / "r")
    hooks = sf._git_path(root, "hooks")
    assert hooks.is_relative_to(root / ".git")  # precondition: never a developer's own hooks
    shutil.rmtree(hooks, ignore_errors=True)
    assert not hooks.exists()  # precondition: no init templates

    def act() -> None:
        hooks.mkdir()
        (hooks / "pre-commit").write_text("#!/bin/sh\n")
        os.chmod(hooks / "pre-commit", 0o755)

    assert _changed(root, act) == ["hooks"]


def test_own_worktree_hooks_path_is_bound(layout) -> None:
    """#2196 pass 4: per-worktree core.hooksPath under extensions.worktreeConfig."""
    root, _sibling = layout
    _git(root, "config", "extensions.worktreeConfig", "true")

    def act() -> None:
        _git(root, "config", "--worktree", "core.hooksPath", "wt-hooks")

    assert "config" in _changed(root, act)


def test_every_hook_symlink_refuses_whatever_it_names(tmp_path: Path) -> None:
    """Rev 121 withdrew every hook-link exception: a hook that is a symlink refuses, whether
    its text lands in the working tree or not."""
    root = _repo(tmp_path / "r", {"tools/hook.sh": b"#!/bin/sh\necho one\n"})
    hooks = sf._git_path(root, "hooks")
    assert hooks.is_relative_to(_common_dir(root))  # precondition: the fixture's own hooks
    hooks.mkdir(exist_ok=True)
    for text in ("../../tools/hook.sh", str(root / "tools" / "hook.sh")):
        (hooks / "pre-commit").symlink_to(text)
        assert (hooks / "pre-commit").resolve() == (root / "tools" / "hook.sh").resolve()  # precondition
        with pytest.raises(sf.Refused, match=r"pre-commit is a symlink.*core\.hooksPath"):
            sf.source_fingerprint(root)
        (hooks / "pre-commit").unlink()


def test_replace_ref_and_alternates_are_bound(layout) -> None:
    root, _sibling = layout
    head = _git(root, "rev-parse", "HEAD")
    tree = _git(root, "rev-parse", "HEAD^{tree}")
    other = _git(root, "commit-tree", tree, "-m", "substitute")

    assert _changed(root, lambda: _git(root, "replace", head, other)) == ["object substitution"]

    alternates = sf._git_path(root, "objects/info/alternates")
    alternates.parent.mkdir(parents=True, exist_ok=True)
    assert _changed(root, lambda: alternates.write_text("/elsewhere/objects\n")) == ["object substitution"]


def test_own_root_ref_and_rebase_state_are_bound(layout) -> None:
    """Ruled BOUND (rev 99 b): own operation state, though it steers an explicit later command."""
    root, _sibling = layout
    orig = sf._git_path(root, "ORIG_HEAD")
    planted = "0" * 40 + "\n"
    assert not orig.exists() or orig.read_text() != planted  # precondition: a real change
    assert _changed(root, lambda: orig.write_text(planted)) == ["root refs"]

    state = sf._git_path(root, "rebase-merge")

    def act() -> None:
        state.mkdir()
        (state / "git-rebase-todo").write_text("exec echo planted\n")

    assert _changed(root, act) == ["git-dir state"]


def test_info_exclude_is_bound(layout) -> None:
    root, _sibling = layout
    exclude = sf._git_path(root, "info/exclude")
    exclude.parent.mkdir(parents=True, exist_ok=True)
    assert "config" in _changed(root, lambda: exclude.write_text("*.secret\n"))


@requires_reftable
def test_reftable_root_refs_outside_a_fixed_list_are_bound(tmp_path: Path) -> None:
    """#2227 I1: every root ref git lists, not the fixed list #2211 used."""
    root = _repo(tmp_path / "r", ref_format="reftable")
    assert _git(root, "rev-parse", "--show-ref-format") == "reftable"  # precondition
    head = _git(root, "rev-parse", "HEAD")
    assert _changed(root, lambda: _git(root, "update-ref", "BISECT_EXPECTED_REV", head)) == ["root refs"]


# --- submodules -------------------------------------------------------------


@pytest.fixture
def with_submodule(tmp_path: Path) -> tuple[Path, Path]:
    upstream = _repo(tmp_path / "upstream", {"lib.txt": b"lib\n"})
    root = _repo(tmp_path / "super")
    _git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(upstream), "sub")
    _git(root, "commit", "-qm", "add sub")
    sub = root / "sub"
    assert (sub / ".git").is_file()  # precondition: an initialized, absorbed submodule
    _git(sub, "config", "user.email", "t@example.invalid")
    _git(sub, "config", "user.name", "t")
    return root, sub


def test_submodule_fetch_bookkeeping_is_released(with_submodule) -> None:
    """#2196 pass 2 HIGH: submodule fetch state was hashed recursively."""
    root, sub = with_submodule

    def act() -> None:
        _git(sub, "update-ref", "refs/remotes/origin/new", "HEAD")
        Path(_git(sub, "rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD")).write_text("x\n")

    assert _changed(root, act) == []


def test_submodule_head_move_and_replace_ref_are_bound(with_submodule) -> None:
    """#2196 pass 3 HIGH 3 and pass 4 HIGH 1."""
    root, sub = with_submodule
    assert "submodules" in _changed(root, lambda: _git(sub, "commit", "-q", "--allow-empty", "-m", "moved"))
    head = _git(sub, "rev-parse", "HEAD")
    other = _git(sub, "commit-tree", _git(sub, "rev-parse", "HEAD^{tree}"), "-m", "s")
    assert _changed(root, lambda: _git(sub, "replace", head, other)) == ["submodules"]


def test_submodule_relative_hooks_path_resolves_like_git(with_submodule) -> None:
    """#2196 pass 4 MEDIUM: a relative hooksPath resolves from the submodule's working tree."""
    root, sub = with_submodule
    _git(sub, "config", "core.hooksPath", ".subhooks")
    (sub / ".subhooks").mkdir()
    hook = sub / ".subhooks" / "post-checkout"
    hook.write_text("#!/bin/sh\nexit 0\n")  # exists BEFORE the first fingerprint
    assert sf._git_path(sub, "hooks") == sub / ".subhooks"  # precondition: git's own answer

    def status() -> str:
        return _git(sub, "status", "--porcelain=v1", "--untracked-files=all")

    before = status()

    def act() -> None:
        hook.write_text("#!/bin/sh\nexit 1\n")  # same size class, new bytes
        assert status() == before  # precondition: the status alone cannot see this edit

    assert _changed(root, act) == ["submodules"]  # Codex #2227 single-PR pass 2: the hook bytes do


def test_submodule_git_file_redirect_is_bound(with_submodule, tmp_path: Path) -> None:
    """#2196 pass 5 HIGH 2: a populated gitlink's .git file pointed at another git dir at
    the same commit, with different hooks, changes what git runs there. Under the parent's
    modules/ that is bound; anywhere else it refuses (rev 122)."""
    root, sub = with_submodule
    own_gitdir = Path(_git(sub, "rev-parse", "--absolute-git-dir"))
    original = (sub / ".git").read_text()
    for clone, expect_refusal in ((own_gitdir.parent / "other-gitdir", False), (tmp_path / "other-gitdir", True)):
        shutil.copytree(own_gitdir, clone, symlinks=True)
        _git(tmp_path, "config", "--file", str(clone / "config"), "core.worktree", str(sub))
        (clone / "hooks").mkdir(exist_ok=True)
        (clone / "hooks" / "post-checkout").write_text("#!/bin/sh\nexit 0\n")

        def act(clone: Path = clone) -> None:
            (sub / ".git").write_text(f"gitdir: {clone}\n")

        if expect_refusal:
            act()
            assert _git(sub, "rev-parse", "--absolute-git-dir") == str(clone)  # precondition: git follows it
            with pytest.raises(sf.Refused, match=r"submodule sub could not be verified \(its git dir is not under "
                                                 r"its parent's modules directory\)"):
                sf.source_fingerprint(root)
        else:
            changed = _changed(root, act)
            assert _git(sub, "rev-parse", "--absolute-git-dir") == str(clone)  # precondition: git follows it
            assert _git(sub, "rev-parse", "HEAD") == _git(root, "rev-parse", "HEAD:sub")  # same commit
            assert changed == ["submodules"], changed
        (sub / ".git").write_text(original)


def test_symlinked_alternates_target_inside_the_repository_is_bound(layout) -> None:
    """#2196 pass 5 MEDIUM bound a symlinked alternates file by its target; rev 117 refuses it
    in both layouts, since a link in bound metadata is not plain."""
    root, _sibling = layout
    common = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    target = common / "logs" / "alternates-target"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("/elsewhere/one/objects\n")
    alternates = sf._git_path(root, "objects/info/alternates")
    alternates.parent.mkdir(parents=True, exist_ok=True)
    alternates.symlink_to(target)
    assert alternates.read_text() == target.read_text()  # precondition: git reads through the link
    with pytest.raises(sf.Refused, match=r"not plain: substitution .*objects/info/alternates is a symlink"):
        sf.source_fingerprint(root)


def test_sibling_split_index_is_released(layout) -> None:
    """#2227 body item 6: a real split index (shared index file written), not a placeholder."""
    root, sibling = layout

    def act() -> None:
        _git(sibling, "update-index", "--split-index")
        (sibling / "s.txt").write_text("s\n")
        _git(sibling, "add", "s.txt")
        _git(sibling, "commit", "-qm", "split")

    common = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    before = set(common.rglob("sharedindex.*"))
    changed = _changed(root, act)
    assert set(common.rglob("sharedindex.*")) - before, "precondition: the sibling wrote a shared index"
    assert changed == [], changed


def test_a_hook_planted_in_a_siblings_submodule_git_dir_is_released(layout) -> None:
    """#2196 pass 5 HIGH 1, answered with the design: a sibling's submodules (under
    worktrees/<sibling>/modules/, or the main checkout's modules/) steer that
    sibling only, so they are "other worktrees" state."""
    root, sibling = layout
    assert "other worktrees" in sf.RELEASED
    hooks = Path(_git(sibling, "rev-parse", "--absolute-git-dir")) / "modules" / "sub" / "hooks"

    def act() -> None:
        hooks.mkdir(parents=True)
        (hooks / "post-checkout").write_text("#!/bin/sh\nexit 0\n")

    assert _changed(root, act) == []


def test_a_hook_symlink_loop_is_refused_by_name(tmp_path: Path) -> None:
    """#2196 pass 5 MEDIUM (a loop raised RuntimeError), then rev 117 ruling 1: a hook link
    whose text lands in a git dir refuses, with the core.hooksPath remedy, and nothing resolves it."""
    root = _repo(tmp_path / "repo")
    hooks = sf._git_path(root, "hooks")
    assert hooks.is_relative_to(_common_dir(root))  # precondition: the fixture's own hooks
    hooks.mkdir(exist_ok=True)
    (hooks / "pre-commit").symlink_to("pre-commit")
    try:
        (hooks / "pre-commit").resolve(strict=True)
    except (OSError, RuntimeError):
        pass
    else:  # pragma: no cover - precondition
        pytest.fail("precondition: the hook link loops")
    with pytest.raises(sf.Refused, match=r"not plain: hooks .*pre-commit is a symlink.*core\.hooksPath"):
        sf.source_fingerprint(root)


# --- diagnostics and old git ------------------------------------------------


def test_changed_components_names_each_part(tmp_path: Path) -> None:
    root = _repo(tmp_path / "r")
    before = sf.source_fingerprint(root)
    (root / "a.txt").write_text("changed\n")
    _git(root, "config", "core.hooksPath", "x")
    # An unstaged edit leaves ls-files -s alone (rev 122: no status in any digest).
    assert sf.changed_components(before, sf.source_fingerprint(root)) == ["files", "config", "hooks"]


def test_git_without_show_scope_fails_closed(tmp_path: Path, monkeypatch) -> None:
    root = _repo(tmp_path / "r")
    real = sf._run_git

    def old_git(repo: Path, args: tuple[str, ...], ok: tuple[int, ...] = (0,)):
        if "--show-scope" in args:
            return subprocess.CompletedProcess(args, 129, b"", b"error: unknown option `show-scope'")
        return real(repo, args, ok)

    monkeypatch.setattr(sf, "_run_git", old_git)
    with pytest.raises(sf.FingerprintRefused, match="2.26"):
        sf.source_fingerprint(root)


def test_non_utf8_paths_are_fingerprinted(tmp_path: Path) -> None:
    """#2196 pass 4 MEDIUM: labels use os.fsencode-safe spellings."""
    root = _repo(tmp_path / "r")
    name = os.fsdecode(b"caf\xe9.txt")
    try:
        (root / name).write_bytes(b"x")
    except (OSError, UnicodeEncodeError):
        pytest.skip("filesystem rejects non-UTF-8 names")
    assert sf.source_fingerprint(root)["files"]


# --- the loaders verify the shared module before import ---------------------

_LOADERS = {
    "claude-run.py": ("validate", "--input", os.devnull),
    "agy-run.py": ("validate", "--input", os.devnull),
}


def _loader_copy(tmp_path: Path) -> Path:
    copy = tmp_path / "cpp"
    (copy / "scripts").mkdir(parents=True)
    for name in _LOADERS:
        shutil.copy2(ROOT / "scripts" / name, copy / "scripts" / name)
    shutil.copytree(ROOT / "lib", copy / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    return copy


def _run_loader(copy: Path, name: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(copy / "scripts" / name), *_LOADERS[name]],
        capture_output=True, text=True, timeout=60, check=False,
    )


@pytest.mark.parametrize("loader", sorted(_LOADERS))
@pytest.mark.parametrize(
    ("case", "named"),
    [
        ("edited", "paired lib/source_fingerprint.py digest mismatch"),
        ("symlinked", "paired lib/source_fingerprint.py is a symlink or unreadable"),
        ("extra-row", "must hold exactly one source_fingerprint.py row"),
        ("missing-manifest", "source_fingerprint.MANIFEST.sha256 missing"),
        ("edited-manifest", "paired lib/source_fingerprint.py digest mismatch"),
    ],
)
def test_each_loader_refuses_an_unverified_source_fingerprint(
    tmp_path: Path, loader: str, case: str, named: str
) -> None:
    copy = _loader_copy(tmp_path)
    lib = copy / "lib"
    assert "ImportError" not in _run_loader(copy, loader).stderr  # precondition: the intact copy loads
    if case == "edited":
        (lib / "source_fingerprint.py").write_text((lib / "source_fingerprint.py").read_text() + "\n# x\n")
    elif case == "symlinked":
        (lib / "source_fingerprint.py").rename(lib / "sf_real.py")
        (lib / "source_fingerprint.py").symlink_to("sf_real.py")
    elif case == "extra-row":
        manifest = lib / "source_fingerprint.MANIFEST.sha256"
        manifest.write_text(manifest.read_text() + "0" * 64 + "  other.py\n")
    elif case == "missing-manifest":
        (lib / "source_fingerprint.MANIFEST.sha256").unlink()
    elif case == "edited-manifest":
        manifest = lib / "source_fingerprint.MANIFEST.sha256"
        text = manifest.read_text()
        row = re.search(r"^([0-9a-f])([0-9a-f]{63})  source_fingerprint\.py$", text, re.M)
        assert row  # precondition: the one digest row to edit
        flipped = "1" if row.group(1) == "0" else "0"
        manifest.write_text(text.replace(row.group(0), flipped + row.group(0)[1:]))
    proc = _run_loader(copy, loader)
    assert named in proc.stderr, proc.stderr[-800:]
    assert proc.returncode != 0


# --- the declared policy ----------------------------------------------------


def test_bound_and_released_are_pinned_and_documented_for_both_runners() -> None:
    """#2227 design B: the claim cannot widen or narrow without changing this pin,
    and both runners' docs name every entry (they share one implementation)."""
    assert set(sf.BOUND) == {
        "files", "index", "head_state", "refs", "substitution", "config", "hooks", "gitdir", "submodules",
    }
    assert set(sf.BOUND) == set(sf.COMPONENTS)
    assert set(sf.RELEASED) == {
        "other refs", "objects", "other worktrees", "branch.<other>.*", "intermediate HEAD hops",
        "bookkeeping", "unknown common-dir names", "outside hooks directory",
    }
    assert set(sf.REFUSES) == {
        "not plain", "symlinked hook", "stray .git", "submodule unverified", "submodule moved",
        "non-canonical path", "unreadable", "git", "descriptors", "dirty unknown",
    }
    for table in (sf.BOUND, sf.RELEASED, sf.REFUSES):
        for name, reason in table.items():
            assert reason.strip() and "\n" not in reason, name
    for doc_name in ("claude-run.md", "agy-run.md"):
        doc = (ROOT / "docs" / "scripts" / doc_name).read_text()
        for name in (*sf.BOUND, *sf.RELEASED):
            assert f"`{name}`" in doc, f"docs/scripts/{doc_name} must name {name}"
        assert "this checkout's files, index, HEAD, config and hooks did not change" in doc
    # The "what refuses and what to do" table lives once, in claude-run.md (agy-run.md defers to it).
    doc = (ROOT / "docs" / "scripts" / "claude-run.md").read_text()
    for name in sf.REFUSES:
        assert f"| `{name}` |" in doc, f"docs/scripts/claude-run.md must have a refusal row for {name}"
    flat = " ".join(doc.split())
    assert "A concurrent same-user process that swaps paths while a git subprocess runs is NOT defended" in flat


def test_both_runners_call_the_one_shared_fingerprint(monkeypatch) -> None:
    """Parity is identity (#2227): neither runner keeps a fingerprint of its own."""
    from lib import agy_run, claude_run

    # The runners' verified loader re-pins lib.source_fingerprint, so a module object this
    # test imported earlier can be a stale twin in a serial run: compare against what the
    # runners share, and prove it is this file.
    shared = claude_run._shared_fingerprint()
    assert agy_run._shared_fingerprint() is shared
    assert Path(shared.__file__).resolve() == (ROOT / "lib" / "source_fingerprint.py").resolve()
    sentinel = {"files": "sentinel"}
    monkeypatch.setattr(shared, "source_fingerprint", lambda root: sentinel)
    assert claude_run.source_fingerprint(Path(".")) is sentinel
    assert agy_run.source_fingerprint(Path(".")) is sentinel

    def refuse(root):
        raise shared.FingerprintRefused("planted")

    monkeypatch.setattr(shared, "source_fingerprint", refuse)
    for runner in (claude_run, agy_run):
        with pytest.raises(runner.Refused, match="planted"):
            runner.source_fingerprint(Path("."))
    for runner in (claude_run, agy_run):
        source = Path(runner.__file__).read_text()
        assert "def _fingerprint_git_metadata" not in source and "RELEASED_GIT_PATHS" not in source

# --- Path safety (#2227 part 1, moved here by the rev-109 ruling) --------------
# Three findings from the #2196 agy port, which hold whatever the fingerprint
# binds: a symlinked ANCESTOR let the fingerprint read bytes outside the checkout;
# path and content were not length-framed; root refs were read with a blocking
# open. Then every Codex and native round's fixes, each with its red case.

#: Seconds a fingerprint may take before a blocked read counts as a hang.
DEADLINE = 20


def _session_members(sid: int) -> list[int]:
    """Live pids whose session id is ``sid`` (Linux /proc; empty where /proc is absent)."""
    members = []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            continue
        if len(fields) > 3 and fields[0] != "Z" and int(fields[3]) == sid:
            members.append(int(entry.name))
    return members


def _run_reaped(argv: list[str], what: str) -> subprocess.CompletedProcess[str]:
    """Run a deadline child in its own session; kill the session in ``finally`` and fail
    the test if anything in it outlived the child (rev 112: a FIFO test's git child
    once stayed blocked for hours after the test ended)."""
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    survivors: list[int] = []
    try:
        try:
            out, err = proc.communicate(timeout=DEADLINE)
        except subprocess.TimeoutExpired:
            pytest.fail(f"{what} blocked for {DEADLINE}s")
        survivors = _session_members(proc.pid)
    finally:
        for pid in _session_members(proc.pid) + [proc.pid]:
            try:
                os.kill(pid, 9)
            except (ProcessLookupError, PermissionError):
                pass
        proc.wait()
    assert survivors == [], f"{what}: processes outlived the child: {survivors}"
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _new_repo(root: Path, files: dict[str, bytes]) -> Path:
    from lib.disposable_git import init_disposable_repository

    init_disposable_repository(root, initial_branch="main")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return root


def _fingerprint_or_refusal(root: Path) -> dict | str:
    try:
        return sf.source_fingerprint(root)
    except sf.FingerprintRefused as exc:
        return f"refused: {exc}"


def test_symlinked_ancestor_never_reads_outside_bytes(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"pkg/data.txt": b"inside\n"})
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "data.txt"
    secret.write_bytes(b"outside one\n")
    shutil.rmtree(root / "pkg")
    (root / "pkg").symlink_to(outside, target_is_directory=True)
    # Precondition: the tracked path now resolves through the link to the outside file.
    assert (root / "pkg").is_symlink()
    assert (root / "pkg" / "data.txt").resolve() == secret.resolve()

    first = sf.source_fingerprint(root)
    secret.write_bytes(b"outside two, different length\n")
    second = sf.source_fingerprint(root)
    assert first["files"] == second["files"], (
        "bytes outside the checkout, reached through a symlinked ancestor, changed the fingerprint"
    )
    # The ancestor is still bound, as the link it is: retargeting it moves the digest.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / "pkg").unlink()
    (root / "pkg").symlink_to(elsewhere, target_is_directory=True)
    assert sf.source_fingerprint(root)["files"] != first["files"]


def test_untracked_digest_frames_path_and_content(tmp_path: Path) -> None:
    probe = tmp_path / "probe"
    probe.write_bytes(b"x")
    mode = os.lstat(probe).st_mode
    # One untracked file whose bytes spell the old framing of a second entry...
    forged = b"x\0UNTRACKED:b\0" + f"{mode}\0".encode() + b"Fy"
    one = _new_repo(tmp_path / "one", {"tracked.txt": b"t\n"})
    (one / "a").write_bytes(forged)
    # ...against two genuine untracked files.
    two = _new_repo(tmp_path / "two", {"tracked.txt": b"t\n"})
    (two / "a").write_bytes(b"x")
    (two / "b").write_bytes(b"y")
    # Precondition: the two checkouts really hold different untracked sets.
    assert sorted(p.name for p in one.iterdir() if p.name in "ab") == ["a"]
    assert sorted(p.name for p in two.iterdir() if p.name in "ab") == ["a", "b"]
    assert os.lstat(one / "a").st_mode == os.lstat(two / "a").st_mode == mode

    fp_one = sf.source_fingerprint(one)
    fp_two = sf.source_fingerprint(two)
    assert fp_one["files"] != fp_two["files"], "different untracked file sets hashed alike"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
def test_fifo_at_orig_head_refuses_within_deadline(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    orig_head = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    os.mkfifo(orig_head)
    # Precondition: ORIG_HEAD is a FIFO with no writer, so a blocking open never returns.
    assert orig_head.is_fifo()

    probe = textwrap.dedent(
        """
        import sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from lib import source_fingerprint as sf
        try:
            sf.source_fingerprint(Path(sys.argv[2]))
        except sf.FingerprintRefused as exc:
            print("REFUSED", exc)
        else:
            print("FINGERPRINTED")
        """
    )
    proc = _run_reaped([sys.executable, "-c", probe, str(ROOT), str(root)], "source_fingerprint on a FIFO ORIG_HEAD")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("REFUSED"), proc.stdout


def test_directory_replaced_by_file_is_hashed_not_raised(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"pkg/file.txt": b"tracked\n"})
    before = sf.source_fingerprint(root)
    shutil.rmtree(root / "pkg")
    (root / "pkg").write_bytes(b"a file where the directory was\n")
    # Precondition: the tracked path's parent is now a regular file.
    assert (root / "pkg").is_file()
    assert _git(root, "ls-files") == "pkg/file.txt"

    after = sf.source_fingerprint(root)
    assert after["files"] != before["files"]
    (root / "pkg").write_bytes(b"different replacement bytes\n")
    assert sf.source_fingerprint(root)["files"] != after["files"], (
        "the file that replaced the directory is part of the fingerprint"
    )


def test_directory_symlink_is_recorded_not_probed(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.txt").write_bytes(b"x\n")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    # Precondition: os.walk lists the link as a directory entry of the root.
    assert "linked" in next(os.walk(root))[1]
    first = sf.source_fingerprint(root)

    # Turning the OUTSIDE directory into a repository must not reach the digest.
    _new_repo(outside, {"y.txt": b"y\n"})
    assert (outside / ".git").is_dir()
    second = sf.source_fingerprint(root)
    assert second["files"] == first["files"], "the directory walk probed through a symlink"
    assert second["files"] == first["files"]


def test_tracked_symlink_and_special_files_hash_without_following(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    target = tmp_path / "target.txt"
    target.write_bytes(b"one\n")
    (root / "link").symlink_to(target)
    _git(root, "add", "link")
    _git(root, "commit", "-qm", "link")
    first = sf.source_fingerprint(root)
    target.write_bytes(b"two, longer\n")
    assert sf.source_fingerprint(root)["files"] == first["files"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
def test_untracked_fifo_is_recorded_without_blocking(tmp_path: Path) -> None:
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    os.mkfifo(root / "pipe")
    assert (root / "pipe").is_fifo()  # precondition
    probe = textwrap.dedent(
        """
        import sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from lib import source_fingerprint as sf
        sf.source_fingerprint(Path(sys.argv[2]))
        print("FINGERPRINTED")
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe, str(ROOT), str(root)],
        capture_output=True, text=True, timeout=DEADLINE,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "FINGERPRINTED"
    # The claim is only "never blocks": git does not list an untracked FIFO at all,
    # so it is not part of the bound population (the binding of special files
    # is pinned on a tracked path, below).
    status = _git(root, "status", "--porcelain=v1", "--untracked-files=all")
    assert "pipe" not in status
    assert "pipe" not in _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")


# --- the helpers themselves -------------------------------------------------


@pytest.fixture
def tree(tmp_path: Path):
    root = tmp_path / "root"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "data.txt").write_bytes(b"inside\n")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    yield root, fd
    os.close(fd)


def _entry_digest(root: Path, rel: str) -> str:
    import hashlib

    digest = hashlib.sha256()
    with sf._Tree.at(root, "checkout") as held:
        held.worktree_entry(digest, "L", rel)
    return digest.hexdigest()


def test_open_parent_beneath_reports_absence(tree) -> None:
    root, _fd = tree
    with sf._Tree.at(root, "checkout") as held:
        found = held.peek("pkg/data.txt", prefix=100)
        assert (found.kind, found.data) == ("file", b"inside\n")
        assert held.peek("pkg/nope").kind == "absent"
        assert held.peek("nope/data.txt").kind == "absent"
        assert held.read_plain("pkg/nope", "refs", limit=10) is None


def test_open_parent_beneath_stops_at_a_symlinked_ancestor(tree, tmp_path: Path) -> None:
    root, fd = tree
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data.txt").write_bytes(b"outside\n")
    os.rename(root / "pkg", root / "pkg.real")
    (root / "pkg").symlink_to(outside, target_is_directory=True)
    assert (root / "pkg" / "data.txt").read_bytes() == b"outside\n"  # precondition
    with sf._Tree.at(root, "checkout") as held:
        assert held.peek("pkg/data.txt", prefix=100)[:2] == ("ancestor-link", b"pkg")
        with pytest.raises(sf.Refused, match="not plain: refs checkout pkg/data.txt is reached through a symlink"):
            held.read_plain("pkg/data.txt", "refs", limit=100)
    first = _entry_digest(root, "pkg/data.txt")
    (outside / "data.txt").write_bytes(b"outside, changed\n")
    assert _entry_digest(root, "pkg/data.txt") == first


def test_read_regular_at_refuses_a_final_symlink(tree) -> None:
    root, _fd = tree
    (root / "link").symlink_to(root / "pkg" / "data.txt")
    with sf._Tree.at(root, "checkout") as held:
        assert held.peek("link").kind == "link"
        with pytest.raises(sf.Refused, match="not plain: refs checkout link is a symlink"):
            held.read_plain("link", "refs", limit=100)


def test_read_regular_limit_and_prefix(tree) -> None:
    root, _fd = tree
    with sf._Tree.at(root, "checkout") as held:
        with pytest.raises(sf.Refused, match="larger than 3 bytes"):
            held.read_plain("pkg/data.txt", "refs", limit=3)
        assert held.peek("pkg/data.txt", prefix=2).data == b"in"


def test_non_canonical_paths_refuse() -> None:
    for rel in ("../x", "pkg/../../x", ""):
        with pytest.raises(sf.Refused):
            sf._rel_components(rel)


def test_frame_length_prefix_separates_boundaries() -> None:
    import hashlib

    def stream(entries: list[tuple[bytes, bytes]]) -> str:
        digest = hashlib.sha256()
        for label, value in entries:
            sf._frame(digest, b"ENTRY", label)
            sf._frame(digest, b"FILE", value)
        return digest.hexdigest()

    assert stream([(b"ab", b"")]) != stream([(b"a", b"b")])
    assert stream([(b"a", b"x"), (b"b", b"y")]) != stream([(b"a", b"x" + b"\0" * 9 + b"b")])


def test_symlinked_head_refuses_by_name(tmp_path: Path) -> None:
    """Git still reads a symlinked HEAD (core.preferSymlinkRefs, deprecated); rev 117 refuses
    it as metadata that is not plain, rather than binding its link text."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    head = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "HEAD"))
    head.unlink()
    head.symlink_to("refs/heads/main")
    assert head.is_symlink() and _git(root, "symbolic-ref", "HEAD") == "refs/heads/main"  # precondition
    with pytest.raises(sf.Refused, match="not plain: head_state git dir HEAD is a symlink"):
        sf.source_fingerprint(root)


@pytest.mark.parametrize("text", ["refs/heads/other", "outside", "refs/heads/topic.lock"])
def test_symlinked_orig_head_to_a_non_ref_refuses_and_is_never_read(tmp_path: Path, text: str) -> None:
    """A root ref that is a symlink refuses whatever its text (rev 117), reading nothing behind it."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    _git(root, "branch", "other")
    outside = tmp_path / "outside-ref"
    outside.write_text("0" * 40 + "\n")
    orig = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    orig.symlink_to(str(outside) if text == "outside" else text)
    assert orig.is_symlink()  # precondition
    outcome = _fingerprint_or_refusal(root)
    assert isinstance(outcome, str) and "not plain: refs git dir ORIG_HEAD is a symlink" in outcome, outcome
    assert "0" * 40 not in outcome


def test_large_fetch_head_is_fingerprinted_not_refused(tmp_path: Path) -> None:
    """git fetch writes one FETCH_HEAD line per ref; many refs pass 1 MiB (native review)."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    head = _git(root, "rev-parse", "HEAD")
    fetch_head = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD"))
    line = f"{head}\tnot-for-merge\tbranch 'feature/%06d' of https://example.invalid/r\n"
    fetch_head.write_text("".join(line % i for i in range(12000)))
    assert fetch_head.stat().st_size > (1 << 20)  # precondition
    first = sf.source_fingerprint(root)
    fetch_head.write_text("".join(line % i for i in range(12001)))
    assert sf.source_fingerprint(root)["refs"] != first["refs"]


def test_absent_and_literal_sentinel_root_refs_differ(tmp_path: Path) -> None:
    """The root-ref value names its kind, so no file content can spell "absent"."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    orig = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "ORIG_HEAD"))
    assert not orig.exists()  # precondition
    absent = sf.source_fingerprint(root)["refs"]
    for spelling in (b"<absent>", b"absent\0", b""):
        orig.write_bytes(spelling)
        assert sf.source_fingerprint(root)["refs"] != absent, spelling


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_read_regular_at_never_opens_a_fifo(tmp_path: Path, monkeypatch) -> None:
    """lstat first: a special file is classified without being opened (native review)."""
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    assert not fifo.is_file()  # precondition
    opened: list[object] = []
    real_open = os.open
    with sf._Tree.at(tmp_path, "checkout") as held:
        monkeypatch.setattr(sf.os, "open", lambda *a, **k: opened.append(a[0]) or real_open(*a, **k))
        try:
            assert held.peek("fifo", prefix=10).kind == "special"
            with pytest.raises(sf.Refused, match="is a FIFO, socket or device"):
                held.read_plain("fifo", "refs", limit=10)
        finally:
            monkeypatch.undo()
    assert opened == []


def test_sibling_worktree_removal_is_released(tmp_path: Path) -> None:
    """Part 1's commondir race (native review) has no reader under design B: a
    sibling's admin dir is released entirely, so its removal at any moment passes."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    sibling = tmp_path / "sibling"
    _git(root, "worktree", "add", "-q", "-b", "side", str(sibling))
    admin = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "worktrees" / "sibling"
    assert (admin / "commondir").is_file()  # precondition
    baseline = sf.source_fingerprint(root)
    shutil.rmtree(admin)
    assert sf.changed_components(baseline, sf.source_fingerprint(root)) == []


# --- Codex #2227 part 1 pass 1 (ported) --------------------------------------


def _fingerprint_in_child(root: Path, timeout_seconds: int) -> subprocess.CompletedProcess[str]:
    probe = textwrap.dedent(
        """
        import sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from lib import source_fingerprint as sf
        sf.GIT_TIMEOUT_SECONDS = int(sys.argv[3])
        try:
            fp = sf.source_fingerprint(Path(sys.argv[2]))
        except sf.Refused as exc:
            print("REFUSED", exc)
        else:
            print("FINGERPRINTED")
            print("FILES", fp["files"])
        """
    )
    return _run_reaped([sys.executable, "-c", probe, str(ROOT), str(root), str(timeout_seconds)],
                       "source_fingerprint")


def _files_in_child(root: Path) -> str:
    """The files digest, computed in a child the test abandons if it blocks."""
    proc = _fingerprint_in_child(root, timeout_seconds=sf.GIT_TIMEOUT_SECONDS)
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.splitlines()
    assert lines[:1] == ["FINGERPRINTED"], proc.stdout
    return lines[1].removeprefix("FILES ")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
def test_tracked_path_replaced_by_a_fifo_is_bound_by_type_and_mode(tmp_path: Path) -> None:
    """Codex #2227 pass 3: run in a child, so a regression to a blocking open fails, not hangs."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n", "b.txt": b"b\n"})
    before = _files_in_child(root)
    (root / "b.txt").unlink()
    os.mkfifo(root / "b.txt")
    os.chmod(root / "b.txt", 0o644)  # explicit: mkfifo's mode is masked by the umask
    assert (root / "b.txt").is_fifo()  # precondition: a tracked path, now a FIFO with no writer
    as_fifo = _files_in_child(root)
    assert as_fifo != before
    os.chmod(root / "b.txt", 0o600)
    assert stat.S_IMODE(os.lstat(root / "b.txt").st_mode) == 0o600  # precondition: the mode moved
    assert _files_in_child(root) != as_fifo, "a FIFO's mode is not bound"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
@pytest.mark.parametrize("name", ["CHERRY_PICK_HEAD", "REVERT_HEAD", "index"])
def test_a_fifo_git_itself_reads_refuses_within_the_bound(tmp_path: Path, name: str) -> None:
    """Codex #2227 pass 1: git status itself opens these, so the bound is on git, not only on our reads."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    path = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", name))
    if path.exists():
        path.unlink()
    os.mkfifo(path)
    assert path.is_fifo()  # precondition: no writer, so a blocking open never returns
    proc = _fingerprint_in_child(root, timeout_seconds=3)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("REFUSED"), proc.stdout
    if name == "index":
        assert "git did not answer within 3 s" in proc.stdout, proc.stdout


def test_the_git_bound_is_one_named_generous_constant() -> None:
    # Measured 2026-12-24: the slowest single call was 12.3 s on a loaded host.
    assert sf.GIT_TIMEOUT_SECONDS >= 60


def test_a_directory_symlinks_target_vanishing_does_not_move_the_fingerprint(tmp_path: Path) -> None:
    """Codex #2227 pass 1 HIGH: os.walk lists a link by its TARGET's type."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "linked").symlink_to(outside, target_is_directory=True)
    assert "linked" in next(os.walk(root))[1]  # precondition: walked as a directory today
    first = sf.source_fingerprint(root)
    outside.rmdir()
    assert "linked" in next(os.walk(root))[2]  # precondition: now walked as a file
    assert sf.source_fingerprint(root) == first
    outside.write_bytes(b"now a file\n")
    assert sf.source_fingerprint(root) == first
def _replace_link(link: Path, text: str) -> None:
    link.unlink()
    link.symlink_to(text)


def _inside_pointer(root: Path, rel: str) -> Path:
    """A nested repository at ``rel`` whose .git FILE points into the checkout's own git dir
    (as ``git submodule`` absorbs one), the only place a pointer target is trusted."""
    store = root / ".git" / "modules" / rel.replace("/", "-")
    store.parent.mkdir(parents=True, exist_ok=True)
    (root / rel).mkdir(parents=True)
    subprocess.run(["git", "init", "-q", f"--separate-git-dir={store}", str(root / rel)], check=True,
                   capture_output=True)
    assert (root / rel / ".git").read_text().startswith("gitdir: ")  # precondition: a pointer
    return store
def test_streamed_file_hash_equals_the_framed_bytes(tmp_path: Path) -> None:
    import hashlib

    (tmp_path / "f").write_bytes(b"x" * (3 << 20) + b"tail")
    streamed = hashlib.sha256()
    with sf._Tree.at(tmp_path, "checkout") as held:
        held.worktree_entry(streamed, "f", "f")
    framed = hashlib.sha256()
    sf._frame(framed, b"ENTRY", b"f")
    sf._frame(framed, b"MODE", str(os.lstat(tmp_path / "f").st_mode).encode())
    sf._frame(framed, b"FILE", (tmp_path / "f").read_bytes())
    assert streamed.hexdigest() == framed.hexdigest()


# --- Codex #2227 part 1 pass 2 ----------------------------------------------


def test_a_replaced_ancestor_is_recorded_by_its_full_prefix(tmp_path: Path) -> None:
    """HIGH: a/a/file - replacing the outer a or the inner a must not hash alike."""
    outer = _new_repo(tmp_path / "outer", {"a/a/file": b"f\n"})
    inner = _new_repo(tmp_path / "inner", {"a/a/file": b"f\n"})
    shutil.rmtree(outer / "a")
    (outer / "a").write_bytes(b"same\n")
    shutil.rmtree(inner / "a" / "a")
    (inner / "a" / "a").write_bytes(b"same\n")
    os.chmod(outer / "a", 0o644)
    os.chmod(inner / "a" / "a", 0o644)
    # Precondition: the old record (ANCESTOR-NOTDIR + the name "a" + the same file) was identical.
    assert (outer / "a").read_bytes() == (inner / "a" / "a").read_bytes()
    # The tracked entry's own record, isolated from the untracked and directory
    # populations that also differ between the two fixtures (Codex #2227).
    def record(root: Path) -> str:
        import hashlib

        digest = hashlib.sha256()
        with sf._Tree.at(root, "checkout") as tree:
            tree.worktree_entry(digest, "TRACKED:a/a/file", "a/a/file")
        return digest.hexdigest()

    assert record(outer) != record(inner)
    assert sf.source_fingerprint(outer)["files"] != sf.source_fingerprint(inner)["files"]


def test_a_directory_replaced_by_a_file_is_read_once(tmp_path: Path, monkeypatch) -> None:
    """MEDIUM: the replacement was re-read for every tracked descendant."""
    root = _new_repo(tmp_path / "repo", {f"pkg/f{i}.txt": b"x\n" for i in range(40)})
    before = sf.source_fingerprint(root)
    shutil.rmtree(root / "pkg")
    (root / "pkg").write_bytes(b"replacement\n")
    reads: list[bytes] = []
    real = sf._Tree._read_at

    def counting(self, dir_fd, name, before_st, rel, **kwargs):
        reads.append(name)
        return real(self, dir_fd, name, before_st, rel, **kwargs)

    monkeypatch.setattr(sf._Tree, "_read_at", counting)
    after = sf.source_fingerprint(root)
    assert after["files"] != before["files"]
    # Once for the tracked descendants, once as the untracked file git lists.
    assert reads.count(b"pkg") <= 2, reads.count(b"pkg")
    (root / "pkg").write_bytes(b"different replacement\n")
    monkeypatch.setattr(sf._Tree, "_read_at", real)
    assert sf.source_fingerprint(root)["files"] != after["files"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory read permission")
@pytest.mark.skipif(not hasattr(os, "O_PATH"), reason="search-only traversal needs O_PATH (Linux only)")
def test_a_searchable_unreadable_parent_does_not_block_the_fingerprint(tmp_path: Path) -> None:
    """MEDIUM: fingerprinting the root opened root.parent, which needs read permission."""
    parent = tmp_path / "parent"
    root = _new_repo(parent / "repo", {"a.txt": b"a\n"})
    # An IGNORED linked worktree inside the checkout: its .git file holds an ABSOLUTE
    # gitdir: through the search-only parent (native review MEDIUM). Rev 122: the walk
    # never enters an ignored directory, so the pointer is never read at all.
    (root / ".git" / "info" / "exclude").write_text("inner/\n")
    _git(root, "worktree", "add", "-q", "-b", "inner", str(root / "inner"))
    assert (root / "inner" / ".git").read_text().startswith(f"gitdir: {root}")  # precondition
    first = sf.source_fingerprint(root)
    parent.chmod(0o311)  # search, no listing
    try:
        with pytest.raises(PermissionError):
            os.listdir(parent)  # precondition
        assert sf.source_fingerprint(root) == first
    finally:
        parent.chmod(0o755)


@pytest.mark.skipif(shutil.which("sh") is None or not Path("/proc/self/stat").is_file(),
                    reason="a stand-in git needs sh, and the survivor check /proc")
def test_a_git_timeout_names_the_verb_and_kills_its_whole_group(tmp_path: Path, monkeypatch) -> None:
    """MEDIUM: the message named -C's argument, not the command. Rev 112: a timed-out git's
    children (status runs one per submodule) must die with it, not outlive the run."""
    real_popen = sf.subprocess.Popen
    started: list[subprocess.Popen[bytes]] = []
    pidfile = tmp_path / "grandchild.pid"

    def stand_in(argv, **kwargs):
        # a "git" that leaves a grandchild in its group and then blocks, as a status on a FIFO does
        proc = real_popen(["sh", "-c", f"sleep 300 & echo $! > {pidfile}; sleep 300"], **kwargs)
        started.append(proc)
        return proc

    monkeypatch.setattr(sf, "GIT_TIMEOUT_SECONDS", 1)
    monkeypatch.setattr(sf.subprocess, "Popen", stand_in)
    with pytest.raises(sf.Refused) as excinfo:
        sf._run_git(tmp_path, ("status", "--porcelain=v1"))
    message = str(excinfo.value)
    assert started and pidfile.is_file()  # precondition: the grandchild existed
    grandchild = int(pidfile.read_text())
    assert started[0].poll() is not None  # git itself was reaped
    alive = Path(f"/proc/{grandchild}/stat")

    def gone() -> bool:
        try:
            return alive.read_text().rsplit(")", 1)[1].split()[0] in {"Z", "X"}
        except OSError:
            return True

    for _ in range(100):  # SIGKILL delivery is asynchronous; allow it 5 s to land
        if gone():
            break
        time.sleep(0.05)
    assert gone(), "grandchild survived the group kill"
    assert "git did not answer within 1 s (git status)" in message, message
    assert sf._git_verb(["git", "-c", "a=b", "-C", "/x", "--git-dir", "/y", "for-each-ref"]) == "for-each-ref"


def test_the_directory_walk_never_lists_a_directory_by_path(tmp_path: Path, monkeypatch) -> None:
    """MEDIUM: os.walk stats symlink targets to classify them; the walk is by descriptor."""
    root = _new_repo(tmp_path / "repo", {"d/e/f.txt": b"f\n"})
    (root / "link").symlink_to(tmp_path / "nowhere", target_is_directory=True)
    calls: list[object] = []
    real = os.scandir

    def recording(arg=None):
        calls.append(arg)
        return real(arg)

    monkeypatch.setattr(sf.os, "scandir", recording)
    assert sf._non_ignored_worktree_dirs(root) == ["d", "d/e"]
    assert calls and all(isinstance(arg, int) for arg in calls), calls


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs a child process with its own rlimit")
def test_a_wide_checkout_fingerprints_under_a_low_descriptor_limit(tmp_path: Path) -> None:
    """Native review HIGH: the level walk held one descriptor per directory of two levels."""
    root = _new_repo(tmp_path / "repo", {f"d{i:03d}/s/f.txt": b"x\n" for i in range(300)})
    probe = textwrap.dedent(
        """
        import resource, sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from lib import source_fingerprint as sf
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, hard))
        root = Path(sys.argv[2])
        try:
            fp = sf.source_fingerprint(root)
        except sf.Refused as exc:
            print("REFUSED", exc)
        else:
            print("FINGERPRINTED", len(sf._non_ignored_worktree_dirs(root)))
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe, str(ROOT), str(root)], capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "FINGERPRINTED 600", proc.stdout


# --- Codex #2227 part 1 pass 3 (ruled into the single PR, rev 109) ----------
@pytest.mark.parametrize("subdir,name", [("info", "exclude"), ("hooks", "pre-commit")])
def test_a_git_dir_subdirectory_replaced_by_a_link_is_never_read_through(
    tmp_path: Path, subdir: str, name: str
) -> None:
    """HIGH 3, then the agy design review (rev 117): a git-dir subdirectory replaced by a
    link is not plain metadata, so it refuses by name; nothing behind it is read."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    if subdir == "hooks":
        _git(root, "config", "--unset", "core.hooksPath")  # the disposable repo points hooks at /dev/null
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / name).write_text("first, a secret outside\n")
    git_dir = root / ".git"
    shutil.rmtree(git_dir / subdir, ignore_errors=True)
    (git_dir / subdir).symlink_to(outside, target_is_directory=True)
    assert (git_dir / subdir / name).read_text().startswith("first")  # precondition: the path reads through
    refusal = r"not plain: (config|hooks|substitution) git dir .* a symlink.*Remedy:"
    with pytest.raises(sf.Refused, match=refusal) as caught:
        sf.source_fingerprint(root)
    assert "secret" not in str(caught.value)


def test_every_git_dir_read_is_anchored_while_fingerprinting(tmp_path: Path, monkeypatch) -> None:
    """HIGH 3: no git-dir file or directory is opened by its full pathname."""
    root = _new_repo(tmp_path / "repo", {"a.txt": b"a\n"})
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "exclude").write_text("*.tmp\n")
    by_path: list[str] = []
    real_open = sf.os.open

    def recording(path, flags, mode=0o777, *, dir_fd=None):
        if dir_fd is None and isinstance(path, (str, Path)) and str(path) not in ("/",):
            by_path.append(str(path))
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(sf.os, "open", recording)
    sf.source_fingerprint(root)
    # Only the trusted directories themselves are opened by name, once each.
    assert set(by_path) <= {str(root), str(root / ".git")}, sorted(set(by_path))


def test_a_by_file_load_of_agy_run_needs_no_lib_package(tmp_path: Path) -> None:
    """Native review HIGH: scripts/cpp-harness-probe.py loads lib/agy_run.py by file with
    no lib package on sys.path; the shared module is imported only when a fingerprint is taken.
    (lib/claude_run.py already imported lib.counter_model at load before #2227; no caller
    loads it by file.)"""
    runner = "agy_run"
    probe = textwrap.dedent(
        """
        import importlib.util, sys
        spec = importlib.util.spec_from_file_location("by_file_runner", sys.argv[1])
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        print("LOADED", "lib.source_fingerprint" in sys.modules)
        """
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-c", probe, str(ROOT / "lib" / f"{runner}.py")],
        capture_output=True, text=True, timeout=60, cwd=tmp_path, env={"PATH": os.environ["PATH"]},
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "LOADED False", proc.stdout


def _plant_symlinked_root_git(root: Path, tmp: Path) -> None:
    real = tmp / "real-git"
    (root / ".git").rename(real)
    (root / ".git").symlink_to(real, target_is_directory=True)


def _plant_symlinked_gitignore(root: Path, tmp: Path) -> None:
    (tmp / "ignore-rules").write_text("*.log\n")
    (root / "pkg").mkdir()
    (root / "pkg" / ".gitignore").symlink_to(tmp / "ignore-rules")


def _plant_symlinked_hooks_dir(root: Path, tmp: Path) -> None:
    hooks = sf._git_path(root, "hooks")
    assert hooks.is_relative_to(root / ".git")  # precondition: never a developer's own hooks (pass 1 MEDIUM)
    shutil.rmtree(hooks, ignore_errors=True)
    (tmp / "elsewhere-hooks").mkdir()
    hooks.symlink_to(tmp / "elsewhere-hooks", target_is_directory=True)


def _plant_symlinked_metadata(root: Path, tmp: Path) -> None:
    (tmp / "graft-file").write_text("")
    (_common_dir(root) / "info").mkdir(exist_ok=True)
    (_common_dir(root) / "info" / "grafts").symlink_to(tmp / "graft-file")


def _plant_fifo_root_ref(root: Path, tmp: Path) -> None:
    os.mkfifo(_common_dir(root) / "MERGE_HEAD")


def _plant_in_tree_linked_worktree(root: Path, tmp: Path) -> None:
    _git(root, "worktree", "add", "-q", "-b", "inner", str(root / "inner"))


def _plant_tracked_files_under_a_stray_git(root: Path, tmp: Path) -> None:
    (root / "pkg").mkdir()
    (root / "pkg" / "file.txt").write_text("tracked\n")
    _git(root, "add", "pkg/file.txt")
    _git(root, "commit", "-qm", "pkg")
    (root / ".git" / "info" / "exclude").write_text("pkg/\n")  # ignored: the walk never enters it
    subprocess.run(["git", "init", "-q", str(root / "pkg")], check=True, capture_output=True)


def _plant_non_canonical_hooks_path(root: Path, tmp: Path) -> None:
    (root / "hooks").mkdir()
    _git(root, "config", "core.hooksPath", "tools/../hooks")


def _plant_submodule_gitdir_outside_modules(root: Path, tmp: Path) -> None:
    upstream = _repo(tmp / "upstream", {"lib.txt": b"lib\n"})
    _git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(upstream), "sub")
    _git(root, "commit", "-qm", "add sub")
    moved = tmp / "moved-gitdir"
    Path(_git(root / "sub", "rev-parse", "--absolute-git-dir")).rename(moved)
    (root / "sub" / ".git").write_text(f"gitdir: {moved}\n")
    _git(tmp, "config", "--file", str(moved / "config"), "core.worktree", str(root / "sub"))


def _plant_submodule_pointer_through_a_symlink(root: Path, tmp: Path) -> None:
    upstream = _repo(tmp / "upstream", {"lib.txt": b"lib\n"})
    _git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(upstream), "sub")
    _git(root, "commit", "-qm", "add sub")
    (root / ".git" / "info" / "exclude").write_text("alias\n")
    (root / "alias").symlink_to(root / ".git", target_is_directory=True)
    (root / "sub" / ".git").write_text("gitdir: ../alias/modules/sub\n")


#: Every known refusal (rev 123 ruling 1c: "list it with the known refusals"), its builder,
#: and the words its one-line refusal and remedy must carry.
_PLANTED_REFUSALS = {
    "untracked embedded repository": (lambda r, t: _repo(r / "emb"), r"emb/\.git\. Remedy: add its directory"),
    "in-tree linked worktree": (_plant_in_tree_linked_worktree, r"inner/\.git\. Remedy: add its directory"),
    "tracked files under a stray .git": (_plant_tracked_files_under_a_stray_git, r"pkg/\.git\. Remedy:"),
    "symlinked root .git": (_plant_symlinked_root_git, r"files checkout \.git is a symlink\. Remedy: replace the \.git "
                                                       r"symlink with a gitdir: file"),
    "symlinked .gitignore": (_plant_symlinked_gitignore, r"pkg/\.gitignore is a symlink\. Remedy: replace it"),
    "symlinked hooks directory": (_plant_symlinked_hooks_dir, r"is a symlink\. Remedy: point core\.hooksPath"),
    "symlinked metadata": (_plant_symlinked_metadata, r"info/grafts is a symlink\. Remedy: replace it"),
    "FIFO root ref": (_plant_fifo_root_ref, r"MERGE_HEAD is a FIFO, socket or device\. Remedy:"),
    "non-canonical hooksPath": (_plant_non_canonical_hooks_path, r"\. or \.\. components: .*Remedy: give it"),
    "submodule gitdir outside modules": (_plant_submodule_gitdir_outside_modules,
                                         r"submodule sub could not be verified .*absorbgitdirs"),
    "submodule pointer through a symlink": (_plant_submodule_pointer_through_a_symlink,
                                            r"submodule sub could not be verified \(its git dir pointer passes "
                                            r"through a symlink"),
}


@pytest.mark.parametrize("case", sorted(_PLANTED_REFUSALS))
def test_every_known_refusal_is_planted_and_names_its_remedy(tmp_path: Path, case: str) -> None:
    """Rev 122/123: each refusal the docs list fires on its planted shape, by name, on one line."""
    root = _repo(tmp_path / "r")
    plant, pattern = _PLANTED_REFUSALS[case]
    plant(root, tmp_path)
    with pytest.raises(sf.Refused, match=pattern) as caught:
        sf.source_fingerprint(root)
    assert "\n" not in str(caught.value) and ". Remedy: " in str(caught.value)


def test_the_planted_refusals_are_the_documented_ones() -> None:
    """The docs' known-refusal list and the planted table are the same set."""
    for doc in ("claude-run.md", "agy-run.md"):
        text = (ROOT / "docs" / "scripts" / doc).read_text()
        for case in _PLANTED_REFUSALS:
            assert f"`{case}`" in text, (doc, case)


# --- Codex #2227 single-PR pass 1 ------------------------------------------------


def _opened_paths(monkeypatch) -> list[str]:
    """Record every path os.open / os.stat resolve inside the module (dir_fd mapped via /proc)."""
    seen: list[str] = []
    real_open, real_stat = sf.os.open, sf.os.stat

    def where(path, dir_fd) -> str:
        base = os.readlink(f"/proc/self/fd/{dir_fd}") if dir_fd is not None else ""
        name = os.fsdecode(path) if isinstance(path, (bytes, str, Path)) else str(path)
        return os.path.join(base, name) if base else name

    def opening(path, flags, mode=0o777, *, dir_fd=None):
        seen.append(where(path, dir_fd))
        return real_open(path, flags, mode, dir_fd=dir_fd)

    def stating(path, *args, dir_fd=None, follow_symlinks=True):
        if not isinstance(path, int):
            seen.append(where(path, dir_fd))
        return real_stat(path, *args, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(sf.os, "open", opening)
    monkeypatch.setattr(sf.os, "stat", stating)
    return seen


def test_reftable_still_binds_file_backed_operation_state(tmp_path: Path, monkeypatch) -> None:
    """HIGH 2: under reftable MERGE_MSG stays a file; the ref listing alone missed it.
    (A live reftable repository needs git 2.46+; CI and pretest50 lack it, so the
    backend answer is substituted and the raw-file half is what this pins.)"""
    root = _repo(tmp_path / "r")
    real_git, real_run = sf._git, sf._run_git

    def git(where: Path, *args: str) -> str:
        return "reftable\n" if args == ("rev-parse", "--show-ref-format") else real_git(where, *args)

    def run_git(where: Path, args, ok=(0,)):
        if args and args[0] == "for-each-ref" and "--include-root-refs" in args:
            return subprocess.CompletedProcess(list(args), 0, b"HEAD " + _git(root, "rev-parse", "HEAD").encode(), b"")
        return real_run(where, args, ok=ok)

    monkeypatch.setattr(sf, "_git", git)
    monkeypatch.setattr(sf, "_run_git", run_git)
    message = root / ".git" / "MERGE_MSG"
    message.write_text("Merge branch 'x'\n")
    assert _changed(root, lambda: message.write_text("Merge branch 'x', edited\n")) == ["root refs"]


def test_a_linked_reviews_submodule_fetch_is_released(tmp_path: Path) -> None:
    """HIGH 3: a linked worktree keeps its submodules' stores under <admin>/modules/."""
    upstream = _repo(tmp_path / "upstream", {"lib.txt": b"lib\n"})
    main = _repo(tmp_path / "super")
    _git(main, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(upstream), "sub")
    _git(main, "commit", "-qm", "add sub")
    linked = tmp_path / "linked"
    _git(main, "worktree", "add", "-q", "-b", "side", str(linked))
    _git(linked, "-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init")
    sub = linked / "sub"
    sub_git_dir = Path(_git(sub, "rev-parse", "--absolute-git-dir"))
    admin = Path(_git(linked, "rev-parse", "--absolute-git-dir"))
    assert sub_git_dir.is_relative_to(admin / "modules")  # precondition: stored under the admin dir

    def fetch() -> None:
        _git(sub, "update-ref", "refs/remotes/origin/new", "HEAD")
        (sub_git_dir / "FETCH_HEAD").write_text(_git(sub, "rev-parse", "HEAD") + "\t\tbranch 'main'\n")

    assert _changed(linked, fetch) == []


def test_an_unknown_common_dir_name_is_released_in_both_layouts(layout) -> None:
    """HIGH 4: RELEASED names team-hooks/; the main-checkout walk still bound it."""
    root, _sibling = layout
    common = _common_dir(root)

    def act() -> None:
        (common / "team-hooks").mkdir()
        (common / "team-hooks" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")

    assert _changed(root, act) == []


def test_the_main_checkouts_own_state_is_still_bound(tmp_path: Path) -> None:
    """HIGH 4 converse: the explicit owned names stay bound in a main-checkout review."""
    root = _repo(tmp_path / "r")
    state = _common_dir(root) / "rebase-merge"

    def act() -> None:
        state.mkdir()
        (state / "git-rebase-todo").write_text("exec true\n")

    assert _changed(root, act) == ["git-dir state"]


@pytest.mark.parametrize("change", ["removed", "made-a-directory", "recreated"])
def test_an_outside_hook_target_changing_is_released(tmp_path: Path, change: str) -> None:
    """HIGH 5, then rev 117 ruling 1: a hook link to a target outside the working tree is
    not bound by text any more; it refuses, with the core.hooksPath remedy, whatever its target does."""
    root = _repo(tmp_path / "r")
    hooks = sf._git_path(root, "hooks")
    assert hooks.is_relative_to(_common_dir(root))  # precondition: the fixture's own hooks
    hooks.mkdir(exist_ok=True)
    outside = tmp_path / "outside-hook"
    outside.write_text("#!/bin/sh\nexit 0\n")
    (hooks / "pre-commit").symlink_to(outside)
    outside.unlink()
    if change == "made-a-directory":
        outside.mkdir()
    elif change == "recreated":
        outside.write_text("#!/bin/sh\nexit 1\n")
    with pytest.raises(sf.Refused, match=r"hooks .*pre-commit is a symlink.*core\.hooksPath"):
        sf.source_fingerprint(root)


@pytest.mark.skipif(os.geteuid() == 0, reason="root lists mode-000 directories")
def test_an_unreadable_released_directory_does_not_refuse(tmp_path: Path) -> None:
    """MEDIUM: top-level listings opened every directory, released ones included."""
    root = _repo(tmp_path / "r")
    lfs = _common_dir(root) / "lfs"
    lfs.mkdir()
    (lfs / "objects").mkdir()
    first = sf.source_fingerprint(root)
    lfs.chmod(0o000)
    try:
        with pytest.raises(PermissionError):
            os.listdir(lfs)  # precondition
        assert sf.source_fingerprint(root) == first
        bound = _common_dir(root) / "sequencer"
        bound.mkdir()
        bound.chmod(0o000)
        try:
            with pytest.raises(sf.FingerprintRefused, match="unreadable"):
                sf.source_fingerprint(root)
        finally:
            bound.chmod(0o755)
    finally:
        lfs.chmod(0o755)


@pytest.mark.skipif(sys.platform == "darwin", reason="APFS refuses non-UTF-8 names")
def test_a_non_utf8_checkout_parent_survives(tmp_path: Path) -> None:
    """MEDIUM: git's path output was decoded with errors="replace"."""
    parent = Path(os.fsdecode(os.fsencode(str(tmp_path)) + b"/odd-\xff-dir"))
    root = _repo(parent / "repo")
    _top, git_dir, common = sf._git_dirs(root)
    assert git_dir.is_dir() and common.is_dir()  # the bytes survived
    assert sf.source_fingerprint(root)["head"]


def test_a_large_hook_is_streamed(tmp_path: Path) -> None:
    """MEDIUM: a hook over 16 MiB refused. Rev 121 withdrew hook links, so the hook is a
    plain file of the hooks directory, streamed with no cap."""
    root = _repo(tmp_path / "r")
    hooks = sf._git_path(root, "hooks")
    assert hooks.is_relative_to(_common_dir(root))  # precondition: the fixture's own hooks
    hooks.mkdir(exist_ok=True)
    big = hooks / "pre-commit"
    big.write_bytes(b"\0" * (17 << 20))

    def edit() -> None:
        with open(big, "r+b") as handle:
            handle.seek(-1, os.SEEK_END)
            handle.write(b"\1")

    assert _changed(root, edit) == ["hooks"]


def test_sibling_hooks_path_into_released_common_state_is_released(layout) -> None:
    """MEDIUM: #2227 item 2's stated scenario, a sibling's hooksPath INTO released common state."""
    root, sibling = layout
    _git(sibling, "config", "extensions.worktreeConfig", "true")
    released = _common_dir(root) / "team-hooks"
    released.mkdir()
    _git(sibling, "config", "--worktree", "core.hooksPath", str(released))
    assert _git(sibling, "rev-parse", "--git-path", "hooks") == str(released)  # precondition

    def act() -> None:
        (released / "post-checkout").write_text("#!/bin/sh\nexit 0\n")

    assert _changed(root, act) == []


def test_removing_an_other_branch_override_across_scopes_is_released(
    layout, _isolated_git_config: Path
) -> None:
    """MEDIUM: #2227 item 3's stated scenario: removing a local override exposes a global value."""
    root, _sibling = layout
    other = "elsewhere"
    _git(root, "branch", other)
    _isolated_git_config.write_text(f'[branch "{other}"]\n\tremote = /global/remote\n')
    _git(root, "config", f"branch.{other}.remote", "/local/remote")

    def effective() -> str:
        return subprocess.run(["git", "-C", str(root), "config", f"branch.{other}.remote"],
                              capture_output=True, text=True, check=True).stdout.strip()

    assert effective() == "/local/remote"  # precondition: the local value wins

    def act() -> None:
        _git(root, "config", "--unset", f"branch.{other}.remote")
        assert effective() == "/global/remote"  # the effective destination changed

    assert _changed(root, act) == []


# --- native round 2 ----------------------------------------------------------------


def test_a_sibling_worktree_in_an_ignored_directory_is_released(tmp_path: Path) -> None:
    """Native round 2 MEDIUM: a sibling's ordinary edit refused the review. Rev 122: in an
    ignored directory (the usual .worktrees/ layout) it is never walked; in a non-ignored
    one it is a stray .git and refuses (the planted-refusal table)."""
    root = _repo(tmp_path / "main")
    (root / ".git" / "info" / "exclude").write_text(".worktrees/\n")
    inner = root / ".worktrees" / "inner"
    _git(root, "worktree", "add", "-q", "-b", "side", str(inner))
    assert (inner / ".git").is_file()  # precondition: a real linked worktree
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard"],
                            capture_output=True, text=True, check=True).stdout.split()
    assert listed == []  # precondition: ignored, so git lists nothing

    def edit() -> None:
        (inner / "README.md").write_text("a sibling's edit\n")
        (inner / "new.txt").write_text("new\n")

    assert _changed(root, edit) == []
def test_a_git_older_than_2_31_refuses_by_name(tmp_path: Path, monkeypatch) -> None:
    """Native round 2 LOW: git before 2.31 echoes --path-format back, and the run refused
    as "the git dir disappeared"."""
    root = _repo(tmp_path / "r")
    real = sf._git_bytes

    def old_git(where: Path, *args: str) -> bytes:
        if "--path-format=absolute" in args:
            return b"--path-format=absolute\n" + real(where, "rev-parse", "--git-common-dir")
        return real(where, *args)

    monkeypatch.setattr(sf, "_git_bytes", old_git)
    with pytest.raises(sf.Refused, match=r"needs git 2\.31\+"):
        sf.source_fingerprint(root)


def test_a_git_failure_refuses_without_gits_stderr(tmp_path: Path) -> None:
    """Codex #2227 single-PR pass 2 MEDIUM: raw stderr (paths, repository text) reached refusals."""
    private = tmp_path / "private-marker-dir"
    private.mkdir()
    with pytest.raises(sf.Refused) as excinfo:
        sf._run_git(private, ("rev-parse", "--verify", "HEAD"))
    message = str(excinfo.value)
    assert "git rev-parse failed (exit" in message, message
    assert "private-marker-dir" not in message and "fatal" not in message, message


# --- real operations (Codex #2227 single-PR pass 2: not only the files they write) ---


def test_a_real_sibling_fetch_is_released(layout, tmp_path: Path) -> None:
    root, sibling = layout
    upstream = _repo(tmp_path / "upstream", {"u.txt": b"u\n"})
    _git(sibling, "remote", "add", "up", str(upstream))  # shared config: set before the baseline
    _git(upstream, "commit", "--allow-empty", "-qm", "new upstream work")

    def fetch() -> None:
        _git(sibling, "-c", "protocol.file.allow=always", "fetch", "-q", "up")
        assert _git(sibling, "for-each-ref", "refs/remotes/up/")  # precondition: it fetched

    assert _changed(root, fetch) == []


def test_a_real_paused_sibling_rebase_is_released(layout) -> None:
    root, sibling = layout
    branch = "to-rebase"
    _git(sibling, "checkout", "-q", "-b", branch)
    for n in (1, 2):
        (sibling / f"r{n}.txt").write_text(f"{n}\n")
        _git(sibling, "add", f"r{n}.txt")
        _git(sibling, "commit", "-qm", f"r{n}")

    def rebase() -> None:
        subprocess.run(
            ["git", "-C", str(sibling), "-c", "sequence.editor=sed -i 1s/^pick/edit/",
             "rebase", "-q", "-i", "HEAD~2"],
            check=True, capture_output=True,
        )
        state = Path(_git(sibling, "rev-parse", "--path-format=absolute", "--git-path", "rebase-merge"))
        assert state.is_dir()  # precondition: the rebase really paused

    assert _changed(root, rebase) == []


def test_a_real_fetch_in_a_linked_reviews_submodule_is_released(tmp_path: Path) -> None:
    upstream = _repo(tmp_path / "upstream", {"lib.txt": b"lib\n"})
    main = _repo(tmp_path / "super")
    _git(main, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(upstream), "sub")
    _git(main, "commit", "-qm", "add sub")
    linked = tmp_path / "linked"
    _git(main, "worktree", "add", "-q", "-b", "side", str(linked))
    _git(linked, "-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init")
    sub = linked / "sub"
    _git(upstream, "commit", "--allow-empty", "-qm", "new upstream work")
    before = _git(sub, "rev-parse", "refs/remotes/origin/HEAD")

    def fetch() -> None:
        _git(sub, "-c", "protocol.file.allow=always", "fetch", "-q", "origin")
        assert _git(sub, "rev-parse", "refs/remotes/origin/HEAD") != before  # precondition: it fetched

    assert _changed(linked, fetch) == []


# --- Codex #2227 single-PR pass 2 HIGHs -----------------------------------------------


def test_a_symlinked_gitlink_ancestor_never_reaches_the_other_repository(tmp_path: Path, monkeypatch) -> None:
    """H1: a replaced ancestor of a multi-component gitlink led git outside; now it refuses
    by name, before any git call is pointed at the other repository."""
    upstream = _repo(tmp_path / "upstream", {"lib.txt": b"lib\n"})
    root = _repo(tmp_path / "super")
    _git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(upstream), "vendor/sub")
    _git(root, "commit", "-qm", "add sub")
    elsewhere = tmp_path / "elsewhere"
    _repo(elsewhere / "sub")
    shutil.rmtree(root / "vendor")
    (root / "vendor").symlink_to(elsewhere, target_is_directory=True)
    assert (root / "vendor" / "sub" / ".git").exists()  # precondition: a repository through the link
    asked: list[Path] = []
    real = sf._run_git

    def recording(where: Path, args, ok=(0,)):
        asked.append(where)
        return real(where, args, ok)

    monkeypatch.setattr(sf, "_run_git", recording)
    with pytest.raises(sf.Refused, match="submodule vendor/sub could not be verified"):
        sf.source_fingerprint(root)
    assert asked  # precondition: the recorder saw the module's git calls
    assert [p for p in asked if "vendor" in Path(p).parts] == []


def test_an_outside_hook_target_is_never_resolved(tmp_path: Path, monkeypatch) -> None:
    """H3: resolve() ran before the lexical decision; now nothing resolves a hook link at all,
    and one whose text leaves the working tree refuses."""
    root = _repo(tmp_path / "r")
    hooks = sf._git_path(root, "hooks")
    assert hooks.is_relative_to(_common_dir(root))  # precondition: the fixture's own hooks
    hooks.mkdir(exist_ok=True)
    inside_file = _common_dir(root) / "description"  # released bookkeeping inside the repository
    inside_file.write_text("before\n")
    outside = tmp_path / "outside-hook"
    outside.symlink_to(inside_file)  # outside, and itself a link back inside
    link = hooks / "pre-commit"
    link.symlink_to(outside)
    resolved: list[Path] = []
    real_resolve = Path.resolve

    def recording(self: Path, strict: bool = False) -> Path:
        resolved.append(self)
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", recording)
    with pytest.raises(sf.Refused, match=r"core\.hooksPath"):
        sf.source_fingerprint(root)
    assert resolved == []


def test_a_substitution_file_behind_a_symlinked_directory_refuses(tmp_path: Path) -> None:
    """H4 (an ancestor link stopped the walk, so the bytes were never bound), then rev 117:
    the linked directory is not plain metadata, so it refuses whether or not a file is behind it."""
    root = _repo(tmp_path / "r")
    common = _common_dir(root)
    info = common / "objects" / "info"
    moved = common / "logs" / "objects-info"
    moved.parent.mkdir(exist_ok=True)
    info.rename(moved)
    info.symlink_to(moved, target_is_directory=True)
    other_objects = _repo(tmp_path / "other") / ".git" / "objects"
    for _ in range(2):
        with pytest.raises(sf.Refused, match=r"not plain: substitution .*objects/info/alternates is reached through"):
            sf.source_fingerprint(root)
        (moved / "alternates").write_text(f"{other_objects}\n")
def test_an_other_branch_key_in_config_worktree_is_released(layout) -> None:
    """H6: raw config.worktree bytes rebound what the config component releases."""
    root, _sibling = layout
    _git(root, "config", "extensions.worktreeConfig", "true")
    _git(root, "branch", "elsewhere")
    _git(root, "config", "--worktree", "branch.elsewhere.vscode-merge-base", "origin/main")
    own = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "config.worktree"))
    assert own.is_file()  # precondition: the file exists before the baseline

    def act() -> None:
        _git(root, "config", "--worktree", "branch.elsewhere.vscode-merge-base", "origin/other")

    assert _changed(root, act) == []
    own_branch = _git(root, "symbolic-ref", "--short", "HEAD")
    assert _changed(root, lambda: _git(root, "config", "--worktree", f"branch.{own_branch}.remote", "x")) == [
        "config"]
def test_a_sibling_worktree_with_a_relative_back_link_is_released(tmp_path: Path) -> None:
    """Native round 3 LOW: git 2.48+ may write the admin dir's gitdir relative to it."""
    root = _repo(tmp_path / "main")
    (root / ".git" / "info" / "exclude").write_text("inner/\n")
    inner = root / "inner"
    _git(root, "worktree", "add", "-q", "-b", "side", str(inner))
    admin = _common_dir(root) / "worktrees" / "inner"
    back = admin / "gitdir"
    back.write_text(os.path.relpath(inner / ".git", admin) + "\n")  # what --relative-paths writes
    assert not Path(back.read_text().strip()).is_absolute()  # precondition: a relative back link
    assert _changed(root, lambda: (inner / "README.md").write_text("a sibling's edit\n")) == []


# --- structural rework (agy design review, rev 116/117) --------------------------
# One reader, plain-or-refuse git metadata, a pre-scan before git's discovery and an
# allowlisted git environment. The first two tests are gate conditions (rev 117).

#: Calls that touch the filesystem by name or descriptor. Only ``_Tree`` may make them.
_FS_CALLS = frozenset({
    "resolve", "is_dir", "is_file", "is_symlink", "exists", "lexists", "stat", "lstat", "fstat",
    "readlink", "realpath", "samefile", "open", "scandir", "listdir", "access", "walk",
    # Ordinary reads the first guard missed (Codex #2227 structural pass 1 MEDIUM).
    "read_text", "read_bytes", "iterdir", "glob", "rglob", "fdopen", "read", "pread", "getxattr",
    "listxattr", "statvfs", "chdir", "fchdir", "mkfifo", "unlink", "rename", "write_text", "write_bytes",
})


def _filesystem_calls_outside_tree(source: str) -> list[str]:
    """Every filesystem call in ``source`` that is not lexically inside ``class _Tree``."""
    import ast

    tree = ast.parse(source)
    inside: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "_Tree":
            inside.update(id(child) for child in ast.walk(node))
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or id(node) in inside:
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        if name in _FS_CALLS:
            found.append(f"line {node.lineno}: {ast.unparse(func)}")
    return found


def test_nothing_outside_the_one_reader_touches_the_filesystem() -> None:
    """Rev 117 gate: every read goes through _Tree, so no helper can fall back to a
    pathname lookup that follows links (the agy review's third structural cause)."""
    source = (ROOT / "lib" / "source_fingerprint.py").read_text()
    assert "class _Tree" in source  # precondition: the primitive exists
    assert _filesystem_calls_outside_tree(source) == []


@pytest.mark.parametrize("planted", [
    "os.stat(path)", "path.resolve()", "Path(path).is_dir()", "os.path.lexists(path)", "os.readlink(path)",
    "os.open(path, 0)", "open(path)", "os.path.realpath(path)", "Path(path).read_text()",
    "Path(path).read_bytes()", "list(Path(path).iterdir())", "os.read(path, 1)",
])
def test_the_one_reader_guard_fails_on_a_planted_call(planted: str) -> None:
    """The guard is not vacuous: one forbidden call planted outside _Tree is found."""
    source = (ROOT / "lib" / "source_fingerprint.py").read_text()
    planted_source = source + f"\n\ndef _planted(path):\n    return {planted}\n"
    found = _filesystem_calls_outside_tree(planted_source)
    assert len(found) == 1 and found[0].startswith(f"line {planted_source.count(chr(10))}:"), found


def test_every_refusal_names_its_remedy() -> None:
    """Rev 117: a refusal is built only by _refusal, which appends "Remedy: ..." on the same line."""
    import ast

    tree = ast.parse((ROOT / "lib" / "source_fingerprint.py").read_text())
    builders = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for call in ast.walk(node):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id in (
                        "Refused", "FingerprintRefused", "_Unreadable", "kind"):
                    builders.append(node.name)
    assert builders == ["_refusal"], builders
    message = str(sf._refusal("a problem", "do this"))
    assert message == "a problem. Remedy: do this" and "\n" not in message
    assert str(sf._refusal("x", "y", sf._Unreadable)) == "x. Remedy: y"


def _decoy_value(name: str, other: Path, tmp_path: Path) -> str:
    """A value for ``name`` that points git at the decoy repository ``other``, or at a decoy file."""
    decoy_config = tmp_path / "decoy.gitconfig"
    decoy_config.write_text("[core]\n\thooksPath = /elsewhere\n\tautocrlf = input\n")
    (tmp_path / "decoy-grafts").write_text("0" * 40 + "\n")
    return {
        "GIT_DIR": str(other / ".git"),
        "GIT_WORK_TREE": str(other),
        "GIT_INDEX_FILE": str(other / ".git" / "index"),
        "GIT_OBJECT_DIRECTORY": str(other / ".git" / "objects"),
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(other / ".git" / "objects"),
        "GIT_COMMON_DIR": str(other / ".git"),
        "GIT_NAMESPACE": "decoy",
        "GIT_GRAFT_FILE": str(tmp_path / "decoy-grafts"),
        "GIT_CONFIG": str(decoy_config),
        "GIT_CONFIG_PARAMETERS": "'core.hookspath'='/elsewhere' 'core.autocrlf'='input'",
        "GIT_DIFF_OPTS": "--unified=0",
        "GIT_EXTERNAL_DIFF": "false",
    }[name]


@pytest.mark.parametrize("name", sorted(sf._GIT_ENV_STRIP))
def test_a_redirecting_git_variable_never_reaches_the_fingerprint(tmp_path: Path, monkeypatch, name: str) -> None:
    """Rev 120 (overruling rev 117 ruling 6): each stripped variable, set to a decoy
    repository or file, cannot change the fingerprint (Codex pass 3 MEDIUM: GIT_CONFIG once
    replaced the config measured)."""
    root = _repo(tmp_path / "r")
    other = _repo(tmp_path / "other", {"decoy.txt": b"decoy\n"})
    _git(other, "config", "core.autocrlf", "input")
    clean = sf.source_fingerprint(root)
    monkeypatch.setenv(name, _decoy_value(name, other, tmp_path))
    assert name not in sf._git_env()
    assert sf.source_fingerprint(root) == clean, name


def test_the_stripped_set_is_exactly_the_ruled_one() -> None:
    """Rev 120 names the set; widening or narrowing it is a reviewed change."""
    assert sf._GIT_ENV_STRIP == {
        "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_GRAFT_FILE", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS",
        "GIT_DIFF_OPTS", "GIT_EXTERNAL_DIFF",
    }
    source = (ROOT / "lib" / "source_fingerprint.py").read_text()
    block = source[source.index("_GIT_ENV_STRIP = frozenset({"):]
    block = block[:block.index("})")]
    for name in sf._GIT_ENV_STRIP:  # one comment per variable
        line = next(ln for ln in block.splitlines() if f'"{name}"' in ln)
        assert "#" in line.split(f'"{name}"', 1)[1], name


@pytest.mark.parametrize("kept", ["count", "global", "library-path"])
def test_a_kept_variable_is_the_configuration_the_checkout_runs_under(
    tmp_path: Path, monkeypatch, kept: str
) -> None:
    """Rev 120: GIT_CONFIG_COUNT/KEY/VALUE is effective (command-scope) config, so it is kept
    AND bound; GIT_CONFIG_GLOBAL is kept and its effect on this checkout is bound; and
    LD_LIBRARY_PATH is kept (a relocated git needs it)."""
    root = _repo(tmp_path / "r")
    before = sf.source_fingerprint(root)
    if kept == "count":
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.autocrlf")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", "input")
        assert sf._git_env()["GIT_CONFIG_COUNT"] == "1"
        assert sf.changed_components(before, sf.source_fingerprint(root)) == ["config"]
    elif kept == "global":
        # The global file stays released (outside the repository); what it changes about
        # this checkout's next command - here, which hooks run - is bound where git applies it.
        global_config = tmp_path / "global.gitconfig"
        global_config.write_text(f"[core]\n\thooksPath = {tmp_path / 'global-hooks'}\n")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))
        assert sf._git_env()["GIT_CONFIG_GLOBAL"] == str(global_config)
        assert sf._git_path(root, "hooks") == tmp_path / "global-hooks"  # precondition: git applies it
        assert sf.changed_components(before, sf.source_fingerprint(root)) == ["hooks"]
    else:
        monkeypatch.setenv("LD_LIBRARY_PATH", str(tmp_path / "libs"))
        assert sf._git_env()["LD_LIBRARY_PATH"] == str(tmp_path / "libs")
        assert sf.source_fingerprint(root) == before


def test_a_safe_directory_supplied_by_environment_reviews(tmp_path: Path, monkeypatch) -> None:
    """The native review's case: safe.directory by GIT_CONFIG_COUNT is an ordinary setup.
    With it in the environment the fingerprint's git must see it and not refuse."""
    root = _repo(tmp_path / "r")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "safe.directory")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "*")
    proc = subprocess.run(["git", "-C", str(root), "config", "--get-all", "safe.directory"],
                          env=sf._git_env(), capture_output=True, text=True, check=False)
    assert proc.stdout.strip() == "*", proc  # the fingerprint's git sees the host's setting
    assert sf.source_fingerprint(root)["head"]


def test_both_runners_git_uses_the_fingerprints_environment(tmp_path: Path, monkeypatch) -> None:
    """Rev 120: the runner's own git and the fingerprint's must see the same environment."""
    from lib import agy_run, claude_run

    monkeypatch.setenv("GIT_DIR", str(tmp_path / "decoy"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "kept.gitconfig"))
    for runner in (claude_run, agy_run):
        assert runner._git_env() == sf._git_env()
        assert "GIT_DIR" not in runner._git_env() and "GIT_CONFIG_GLOBAL" in runner._git_env()
def test_an_ignored_pointer_is_never_scanned(tmp_path: Path) -> None:
    """Rev 117 ruling 5: the pre-scan descends no further than git does."""
    root = _repo(tmp_path / "r", {".gitignore": b"build/\n"})
    external = _repo(tmp_path / "external")
    (root / "build" / "pointer").mkdir(parents=True)
    (root / "build" / "pointer" / ".git").write_text(f"gitdir: {external / '.git'}\n")
    assert _git(root, "check-ignore", "build") == "build"  # precondition: ignored
    assert sf.source_fingerprint(root)["head"]
@pytest.mark.parametrize("layout", ["main", "linked"], indirect=True)
@pytest.mark.parametrize("name", ["config.worktree.backup", "config.worktree.local"])
def test_an_unknown_config_worktree_name_is_released_in_both_layouts(layout, name: str) -> None:
    """Codex pass 3 HIGH 3: a prefix match bound config.worktree.* in the main checkout only."""
    root, _sibling = layout
    common = _common_dir(root)
    assert not (common / name).exists()  # precondition
    assert _changed(root, lambda: (common / name).write_text("[core]\n\tbare = false\n")) == []


@pytest.mark.parametrize("name", ["exclude", "attributes", "sparse-checkout"])
def test_a_symlinked_info_file_refuses(tmp_path: Path, name: str) -> None:
    """Codex pass 3 HIGH 4: a symlinked info file lost its effective contents; now it refuses."""
    root = _repo(tmp_path / "r")
    info = sf._git_path(root, f"info/{name}")
    info.parent.mkdir(parents=True, exist_ok=True)
    target = _common_dir(root) / "logs" / f"{name}-target"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("*.tmp\n")
    if info.exists():
        info.unlink()
    info.symlink_to(target)
    with pytest.raises(sf.Refused, match=rf"not plain: config git dir info/{name} is a symlink"):
        sf.source_fingerprint(root)


def test_a_symlinked_hooks_directory_refuses_without_resolving_it(tmp_path: Path, monkeypatch) -> None:
    """Codex pass 3 HIGH 5: the hooks directory was resolved before the lexical decision."""
    root = _repo(tmp_path / "r")
    hooks = sf._git_path(root, "hooks")
    shutil.rmtree(hooks, ignore_errors=True)
    elsewhere = tmp_path / "elsewhere-hooks"
    elsewhere.mkdir()
    hooks.symlink_to(elsewhere, target_is_directory=True)
    resolved: list[Path] = []
    real_resolve = Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: resolved.append(self) or real_resolve(self, strict))
    with pytest.raises(sf.Refused, match=r"not plain: hooks git dir hooks is a symlink.*core\.hooksPath"):
        sf.source_fingerprint(root)
    assert resolved == []


@pytest.mark.parametrize("hooks_path", ["/dev/null", "outside"])
def test_a_hooks_path_outside_the_repository_is_released_by_path(tmp_path: Path, hooks_path: str) -> None:
    """Rev 117 ruling 2: a global or shared hooks directory is bound by its path only."""
    root = _repo(tmp_path / "r")
    outside = tmp_path / "shared-hooks"
    outside.mkdir()
    (outside / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    _git(root, "config", "core.hooksPath", str(outside) if hooks_path == "outside" else hooks_path)
    assert _changed(root, lambda: (outside / "pre-commit").write_text("#!/bin/sh\nexit 1\n")) == []
    assert _changed(root, lambda: _git(root, "config", "core.hooksPath", str(tmp_path / "other"))) == [
        "config", "hooks"]


def test_a_tracked_hooks_directory_is_bound(tmp_path: Path) -> None:
    """The remedy every hook refusal names works: core.hooksPath at a tracked directory of
    regular files. A symlink there still refuses (rev 121)."""
    root = _repo(tmp_path / "r", {"githooks/pre-commit": b"#!/bin/sh\nexit 0\n", "tools/check.sh": b"one\n"})
    _git(root, "config", "core.hooksPath", "githooks")
    assert sf._git_path(root, "hooks") == root / "githooks"  # precondition: git runs them from here
    hook = root / "githooks" / "pre-commit"
    assert _changed(root, lambda: hook.write_text("#!/bin/sh\nexit 1\n")) == ["files", "hooks"]
    (root / "githooks" / "pre-push").symlink_to("../tools/check.sh")
    with pytest.raises(sf.Refused, match=r"pre-push is a symlink"):
        sf.source_fingerprint(root)


def test_an_uninitialized_submodule_directory_is_bound(tmp_path: Path) -> None:
    """Native final-round MEDIUM: files written into a gitlink directory with no .git were
    bound by nothing, and git's discovery never lists them (rev 117 ruling 7)."""
    upstream = _repo(tmp_path / "upstream", {"lib.txt": b"lib\n"})
    root = _repo(tmp_path / "super")
    _git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(upstream), "sub")
    _git(root, "commit", "-qm", "add sub")
    _git(root, "submodule", "deinit", "-q", "-f", "sub")
    assert (root / "sub").is_dir() and not (root / "sub" / ".git").exists()  # precondition: uninitialized
    status = _git(root, "status", "--porcelain", "--untracked-files=all")

    def act() -> None:
        (root / "sub" / "conftest.py").write_text("planted = True\n")
        assert _git(root, "status", "--porcelain", "--untracked-files=all") == status  # precondition: unlisted

    assert _changed(root, act) == ["submodules"]


def test_a_submodule_git_cannot_confirm_refuses(with_submodule) -> None:
    """Codex pass 3 MEDIUM: a failed probe silently dropped the submodule from the population."""
    root, sub = with_submodule
    store = Path(_git(sub, "rev-parse", "--absolute-git-dir"))
    not_a_repo = store.parent / "not-a-repo"
    not_a_repo.mkdir()
    (sub / ".git").write_text(f"gitdir: {not_a_repo}\n")
    _git(root, "config", "submodule.sub.ignore", "all")  # the superproject's status would hide it
    with pytest.raises(sf.Refused, match="submodule sub could not be verified"):
        sf.source_fingerprint(root)


def test_a_submodule_replaced_while_git_runs_refuses(with_submodule, monkeypatch) -> None:
    """Rev 117 threat boundary: each submodule directory must be the same one after git ran."""
    root, sub = with_submodule
    real = sf._head_state

    def swapping(checkout):
        result = real(checkout)
        if checkout.path == sub:
            sub.rename(sub.with_name("sub.old"))
            shutil.copytree(sub.with_name("sub.old"), sub, symlinks=True)
        return result

    monkeypatch.setattr(sf, "_head_state", swapping)
    with pytest.raises(sf.Refused, match="submodule sub changed while git ran"):
        sf.source_fingerprint(root)


def test_root_refs_are_streamed_never_buffered_whole(tmp_path: Path, monkeypatch) -> None:
    """Codex pass 3 MEDIUM: every root ref's bytes were held in one list."""
    root = _repo(tmp_path / "r")
    fetch_head = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD"))
    fetch_head.write_bytes(b"0" * 40 + b"\t\tbranch 'x' of somewhere\n" * (1 << 16))
    reads: list[tuple[int | None, bool]] = []
    real = sf._Tree._read_at

    def recording(self, dir_fd, name, before, rel, *, prefix=None, digest=None):
        reads.append((prefix, digest is not None))
        return real(self, dir_fd, name, before, rel, prefix=prefix, digest=digest)

    monkeypatch.setattr(sf._Tree, "_read_at", recording)
    first = sf.source_fingerprint(root)
    assert reads  # precondition: the recorder saw the reads
    assert [r for r in reads if r[0] is None and not r[1]] == []  # no unbounded buffered read anywhere
    monkeypatch.undo()
    with open(fetch_head, "ab") as handle:
        handle.write(b"x")
    assert sf.source_fingerprint(root)["refs"] != first["refs"]


@pytest.mark.parametrize("layout", ["main", "linked"], indirect=True)
def test_the_fsmonitor_daemon_socket_is_released_in_both_layouts(layout, tmp_path: Path) -> None:
    """Native review of the rework, MEDIUM: git's fsmonitor daemon keeps a socket and a
    cookie directory in each worktree's git dir; a linked worktree refused on the socket
    while the main layout released the same name."""
    import socket

    root, _sibling = layout
    gitdir = Path(_git(root, "rev-parse", "--absolute-git-dir"))
    before = sf.source_fingerprint(root)
    sock_path = gitdir / "fsmonitor--daemon.ipc"
    # AF_UNIX paths are short; bind from inside the git dir by a relative name.
    cwd = os.getcwd()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        os.chdir(gitdir)
        server.bind("fsmonitor--daemon.ipc")
    finally:
        os.chdir(cwd)
    try:
        assert stat.S_ISSOCK(sock_path.lstat().st_mode)  # precondition: a real socket
        (gitdir / "fsmonitor--daemon" / "cookies").mkdir(parents=True)
        (gitdir / "fsmonitor--daemon" / "cookies" / "1-2").write_text("")
        after = sf.source_fingerprint(root)
        assert sf.changed_components(before, after) == []
    finally:
        server.close()
        sock_path.unlink()


def test_any_other_socket_in_a_linked_admin_dir_still_refuses(layout) -> None:
    """The release is by name: an unknown special file in the bound admin dir refuses."""
    import socket

    root, _sibling = layout
    gitdir = Path(_git(root, "rev-parse", "--absolute-git-dir"))
    if gitdir == Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")):
        pytest.skip("the main layout binds only its owned names")
    cwd = os.getcwd()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        os.chdir(gitdir)
        server.bind("planted.sock")
    finally:
        os.chdir(cwd)
    try:
        assert stat.S_ISSOCK((gitdir / "planted.sock").lstat().st_mode)  # precondition
        with pytest.raises(sf.Refused, match="not plain: gitdir .*planted.sock is a FIFO, socket or device"):
            sf.source_fingerprint(root)
    finally:
        server.close()
        (gitdir / "planted.sock").unlink()




# --- rev 122/123: the partition, no program runs, walker parity, dirty ------------

#: Representative names of every class the partition distinguishes.
_NAME_CLASSES = {
    "root ref": "MERGE_HEAD",
    "all-caps operation dir": "NOTES_MERGE_WORKTREE",
    "config.worktree": "config.worktree",
    "config.worktree lock": "config.worktree.lock",
    "released name": "logs",
    "fsmonitor state": "fsmonitor--daemon.ipc",
    "main-owned name": "rebase-merge",
    "main-owned lock": "index.lock",
    "split index": "sharedindex.0123",
    "unknown name": "team-hooks",
}
_KINDS = ("D", "F", "L", "S")
#: The ONE answer for each (name class, layout). Entry kind matters only for all-caps
#: names: a non-directory is a root ref, and a directory classifies like any other name.
_EXPECTED_CLASS = {
    ("root ref", "main"): "refs", ("root ref", "linked"): "refs",
    ("all-caps operation dir", "main"): "gitdir", ("all-caps operation dir", "linked"): "gitdir",
    ("config.worktree", "main"): "config-shape", ("config.worktree", "linked"): "config-shape",
    ("config.worktree lock", "main"): "config-shape", ("config.worktree lock", "linked"): "config-shape",
    ("released name", "main"): "released", ("released name", "linked"): "released",
    ("fsmonitor state", "main"): "released", ("fsmonitor state", "linked"): "released",
    ("main-owned name", "main"): "gitdir", ("main-owned name", "linked"): "gitdir",
    ("main-owned lock", "main"): "gitdir", ("main-owned lock", "linked"): "gitdir",
    ("split index", "main"): "gitdir", ("split index", "linked"): "gitdir",
    ("unknown name", "main"): "released", ("unknown name", "linked"): "gitdir",
}


@pytest.mark.parametrize("layout_name", ["main", "linked"])
@pytest.mark.parametrize("kind", _KINDS)
@pytest.mark.parametrize("name_class", sorted(_NAME_CLASSES))
def test_the_gitdir_partition_answers_every_name_class_and_kind_once(name_class: str, kind: str,
                                                                    layout_name: str) -> None:
    """Rev 122: ONE exhaustive partition of a git dir's top-level entries, pinned over every
    (name class, entry kind) pair, so no entry falls between two rules (Codex structural
    pass 1 H9: NOTES_MERGE_WORKTREE was unbound)."""
    got = sf._gitdir_class(_NAME_CLASSES[name_class], kind, linked=layout_name == "linked")
    expected = _EXPECTED_CLASS[(name_class, layout_name)]
    if name_class == "all-caps operation dir" and kind != "D":
        expected = "refs"  # an all-caps NON-directory is a root ref, whatever its name
    if name_class == "root ref" and kind == "D":
        expected = _EXPECTED_CLASS[("unknown name", layout_name)]  # a directory is never a ref
    assert got == expected
    assert got in {"refs", "config-shape", "released", "gitdir"}


def test_notes_merge_worktree_is_bound(tmp_path: Path) -> None:
    """H9: a `git notes merge` in progress leaves NOTES_MERGE_WORKTREE/ in the git dir."""
    root = _repo(tmp_path / "r")
    state = _common_dir(root) / "NOTES_MERGE_WORKTREE"
    state.mkdir()
    (state / "0123").write_text("note\n")
    assert _changed(root, lambda: (state / "0123").write_text("other note\n")) == ["git-dir state"]


def _recording_repo(tmp_path: Path) -> tuple[Path, Path]:
    """A checkout configuring every program git could run for it, each recording that it ran;
    one filter is defined only through an include."""
    marker = tmp_path / "ran"
    marker.mkdir()
    prog = tmp_path / "record.sh"
    prog.write_text(f'#!/bin/sh\ntouch "{marker}/$(basename "$0")-$$"\ncat\n')
    prog.chmod(0o755)
    for name in ("clean", "smudge", "textconv", "extdiff", "fsmon", "inc-clean"):
        (tmp_path / name).symlink_to(prog)
    root = _repo(tmp_path / "r", {"a.txt": b"a\n", "b.bin": b"b\n", ".gitattributes": b"*.txt filter=rec diff=rec\n"
                                  b"*.bin filter=inc\n"})
    _git(root, "config", "filter.rec.clean", str(tmp_path / "clean"))
    _git(root, "config", "filter.rec.smudge", str(tmp_path / "smudge"))
    _git(root, "config", "filter.rec.required", "true")
    _git(root, "config", "diff.rec.textconv", str(tmp_path / "textconv"))
    _git(root, "config", "diff.external", str(tmp_path / "extdiff"))
    _git(root, "config", "core.fsmonitor", str(tmp_path / "fsmon"))
    included = tmp_path / "included.cfg"
    included.write_text(f"[filter \"inc\"]\n\tclean = {tmp_path / 'inc-clean'}\n\trequired = true\n")
    _git(root, "config", "include.path", str(included))
    hooks = sf._git_path(root, "hooks")
    hooks.mkdir(exist_ok=True)
    for hook in ("post-index-change", "reference-transaction", "post-checkout"):
        (hooks / hook).write_text(f'#!/bin/sh\ntouch "{marker}/hook-{hook}-$$"\n')
        (hooks / hook).chmod(0o755)
    _touch_stale(root, "a.txt", "b.bin")  # stat-dirty: a refresh would run the clean filter
    return root, marker


def _touch_stale(root: Path, *names: str) -> None:
    """Move a file's stat data without its content, to a time git compares (an epoch-zero
    mtime is one git does not refresh, which hid this path in the first draft)."""
    _touch_stale.calls = getattr(_touch_stale, "calls", 0) + 1  # type: ignore[attr-defined]
    stamp = time.time() - 1000 + 10 * _touch_stale.calls  # type: ignore[attr-defined]
    for name in names:
        os.utime(root / name, (stamp, stamp))


def test_no_repository_program_runs_in_either_fingerprint_or_the_dirty_check(tmp_path: Path) -> None:
    """Rev 123 ruling 1a: no filter (process filters and include-defined ones too), textconv,
    external diff, fsmonitor or hook runs in the pre-launch fingerprint, the post-run
    fingerprint, or the dirty check."""
    root, marker = _recording_repo(tmp_path)
    subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, check=False,
                   stdin=subprocess.DEVNULL)
    ran = {p.name.rsplit("-", 1)[0] for p in marker.iterdir()}
    # precondition: an ordinary git status runs the clean filters, the include-defined one too
    assert {"clean", "inc-clean"} <= ran, ran
    for entry in marker.iterdir():
        entry.unlink()
    _touch_stale(root, "a.txt", "b.bin")
    subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, check=False,
                   stdin=subprocess.DEVNULL, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    ran = {p.name.rsplit("-", 1)[0] for p in marker.iterdir()}
    assert {"clean", "inc-clean"} <= ran, ran  # precondition: still stat-dirty, so status would run them
    for entry in marker.iterdir():
        entry.unlink()

    before = sf.source_fingerprint(root)
    sf.checkout_dirty(root)
    after = sf.source_fingerprint(root)
    assert before == after
    assert sorted(p.name for p in marker.iterdir()) == []


def test_every_driver_key_config_names_is_switched_off(tmp_path: Path) -> None:
    """Process filters included: each name config defines, through an include too, gets
    clean, smudge and process emptied and required off."""
    root = _repo(tmp_path / "r")
    _git(root, "config", "filter.lfs.process", "git-lfs filter-process")
    included = tmp_path / "inc.cfg"
    included.write_text("[filter \"inc\"]\n\tclean = x\n")
    _git(root, "config", "include.path", str(included))
    off = sf._filter_overrides(root)
    for name in ("lfs", "inc"):
        for key in ("clean=", "smudge=", "process=", "required=false"):
            assert f"filter.{name}.{key}" in off, (name, key)


def test_a_filter_name_the_dirty_check_cannot_disable_refuses(tmp_path: Path) -> None:
    root = _repo(tmp_path / "r")
    _git(root, "config", "filter.a=b.clean", "cat")
    with pytest.raises(sf.Refused, match=r"cannot disable filter driver 'a=b' by name\. Remedy: rename the driver"):
        sf.checkout_dirty(root)


def test_the_dirty_check_reads_each_kind_of_change(tmp_path: Path) -> None:
    root = _repo(tmp_path / "r", {"a.txt": b"a\n", ".gitignore": b"*.log\n"})
    assert sf.checkout_dirty(root) is False
    _touch_stale(root, "a.txt")
    assert sf.checkout_dirty(root) is False  # touched, content unchanged: clean, and no index write
    (root / "x.log").write_text("ignored\n")
    assert sf.checkout_dirty(root) is False
    (root / "new.txt").write_text("untracked\n")
    assert sf.checkout_dirty(root) is True
    (root / "new.txt").unlink()
    (root / "a.txt").write_text("unstaged\n")
    assert sf.checkout_dirty(root) is True
    _git(root, "add", "a.txt")
    assert sf.checkout_dirty(root) is True  # staged


def test_a_dirty_submodule_is_dirty(with_submodule) -> None:
    root, sub = with_submodule
    assert sf.checkout_dirty(root) is False
    (sub / "lib.txt").write_text("edited\n")
    assert sf.checkout_dirty(root) is True
    _git(sub, "checkout", "-q", "--", "lib.txt")
    _git(sub, "commit", "-q", "--allow-empty", "-m", "moved")
    assert sf.checkout_dirty(root) is True  # HEAD differs from the recorded gitlink


def _walker_untracked(root: Path) -> list[str]:
    with contextlib.ExitStack() as stack:
        checkout = sf._open_checkout(root, stack.enter_context(sf._Tree.at(root, "checkout")), stack)
        checkout.tracked, checkout.gitlinks = sf._index_entries(root)[1:]
        return sf._walk(checkout)[1]


def _git_untracked(root: Path) -> list[str]:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--others", "--exclude-standard"],
                         capture_output=True, check=True).stdout
    return sorted(os.fsdecode(p) for p in out.split(b"\0") if p)


@pytest.mark.parametrize("shape", ["flat", "nested-ignore", "negation", "anchored", "deep", "exclude-file",
                                   "dir-only-pattern", "odd-names"])
def test_the_walker_finds_the_untracked_files_git_does(tmp_path: Path, shape: str) -> None:
    """Rev 123: walker-versus-git untracked parity is a TEST, never a runtime step. git's
    --others lists an untracked directory's files one by one here (no --directory)."""
    files = {
        "flat": {"a.txt": b"a\n"},
        "nested-ignore": {"pkg/.gitignore": b"*.tmp\n", "pkg/keep.py": b"k\n"},
        "negation": {".gitignore": b"*.log\n!keep.log\n"},
        "anchored": {".gitignore": b"/build\n", "src/x.py": b"x\n"},
        "deep": {"a/b/c/d.txt": b"d\n"},
        "exclude-file": {"a.txt": b"a\n"},
        "dir-only-pattern": {".gitignore": b"cache/\n"},
        "odd-names": {"a.txt": b"a\n"},
    }[shape]
    root = _repo(tmp_path / "r", files)
    untracked = {
        "flat": ["b.txt", "d/e.txt"],
        "nested-ignore": ["pkg/x.tmp", "pkg/y.py", "pkg/sub/z.tmp"],
        "negation": ["a.log", "keep.log", "d/b.log"],
        "anchored": ["build/out", "src/build/out"],
        "deep": ["a/b/c/new.txt", "a/b/other/f", "a/z"],
        "exclude-file": ["secret.key", "plain.txt"],
        "dir-only-pattern": ["cache/f", "x/cache/g", "cachefile"],
        "odd-names": [":(notes)archive/f", " lead", "tab\tname", "-dash", "uni-\u00e9"],
    }[shape]
    for rel in untracked:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("u\n")
    if shape == "exclude-file":
        (root / ".git" / "info" / "exclude").write_text("*.key\n")
    assert _git_untracked(root), "precondition: git lists something untracked"
    assert _walker_untracked(root) == _git_untracked(root)


def test_a_repository_controlled_name_cannot_split_the_refusal(tmp_path: Path) -> None:
    """Pass 1 MEDIUM: a newline in a directory name would push the remedy off the line."""
    root = _repo(tmp_path / "r")
    _repo(root / "a\nb")
    with pytest.raises(sf.Refused) as caught:
        sf.source_fingerprint(root)
    assert "\n" not in str(caught.value) and "a\\x0ab/.git. Remedy: " in str(caught.value)


def test_a_failed_config_enumeration_refuses(tmp_path: Path, monkeypatch) -> None:
    """Pass 1 MEDIUM: exit 1 from config --list was read as an empty configuration."""
    root = _repo(tmp_path / "r")
    real = sf._git_proc

    def failing(argv, **kwargs):
        if "--list" in argv:
            return subprocess.CompletedProcess(argv, 1, b"", b"")
        return real(argv, **kwargs)

    monkeypatch.setattr(sf, "_git_proc", failing)
    with pytest.raises(sf.Refused, match=r"git config failed \(exit 1\)"):
        sf.source_fingerprint(root)


@pytest.mark.skipif(not hasattr(os, "fork") or not Path("/proc/self/fd").is_dir(),
                    reason="needs a child process with its own rlimit and /proc to count descriptors")
def test_running_out_of_descriptors_is_a_named_refusal(tmp_path: Path) -> None:
    """Rev 124 Q2: no cap on submodules; EMFILE at any open refuses by name with its remedy,
    never as a traceback or as "unreadable"."""
    upstream = _repo(tmp_path / "upstream", {"lib.txt": b"lib\n"})
    root = _repo(tmp_path / "super")
    for i in range(12):
        _git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(upstream), f"sub{i:02d}")
    _git(root, "commit", "-qm", "add subs")
    assert sf.source_fingerprint(root)["head"]  # precondition: it fingerprints at the normal limit
    probe = textwrap.dedent(
        """
        import os, resource, sys
        from pathlib import Path
        sys.path.insert(0, sys.argv[1])
        from lib import source_fingerprint as sf
        held = len(os.listdir("/proc/self/fd"))
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        resource.setrlimit(resource.RLIMIT_NOFILE, (held + 12, hard))
        try:
            sf.source_fingerprint(Path(sys.argv[2]))
        except sf.Refused as exc:
            print("REFUSED", exc)
        else:
            print("FINGERPRINTED")
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe, str(ROOT), str(root)], capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == (
        "REFUSED the fingerprint ran out of file descriptors. Remedy: raise the open-file limit, or review "
        "from a checkout with fewer initialized submodules, then re-run"
    ), proc.stdout + proc.stderr


def test_the_runners_git_may_lazy_fetch_but_the_fingerprints_never_does() -> None:
    """Native review MEDIUM: the runners' diff and snapshot read objects; in a partial clone
    they must fetch a missing blob, so only the fingerprint's metadata calls carry the flag."""
    from lib import agy_run, claude_run

    assert "GIT_NO_LAZY_FETCH" not in claude_run._git_env() and "GIT_NO_LAZY_FETCH" not in agy_run._git_env()
    assert sf._fingerprint_env()["GIT_NO_LAZY_FETCH"] == "1"
    assert {k: v for k, v in sf._fingerprint_env().items() if k != "GIT_NO_LAZY_FETCH"} == sf._git_env()


def test_a_submodule_pointer_to_a_missing_modules_directory_is_unverified_not_a_race(with_submodule) -> None:
    """Native review LOW: a static broken pointer was reported as a race with a "re-run" remedy."""
    root, sub = with_submodule
    missing = root / ".git" / "modules" / "absent"
    assert not missing.exists()  # precondition
    (sub / ".git").write_text(f"gitdir: {missing}\n")
    with pytest.raises(sf.Refused, match=r"submodule sub could not be verified \(its git dir pointer names a "
                                         r"directory that cannot be opened") as caught:
        sf.source_fingerprint(root)
    assert "re-run once nothing else" not in str(caught.value)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads mode-000 paths")
def test_a_searchable_unreadable_submodule_directory_is_unreadable_not_a_race(with_submodule) -> None:
    root, sub = with_submodule
    sub.chmod(0o311)  # search, no listing
    try:
        with pytest.raises(PermissionError):
            os.listdir(sub)  # precondition
        with pytest.raises(sf.Refused, match=r"unreadable entry: submodule sub directory\. Remedy: make it readable"):
            sf.source_fingerprint(root)
    finally:
        sub.chmod(0o755)

