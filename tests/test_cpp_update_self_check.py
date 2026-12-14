"""`/cpp:update` Step 3.5 must survive a concurrent pull (issue #1263).

Step 3.5 decides whether the in-context copy of `/cpp:update` is stale after the
pull. It used to diff `ORIG_HEAD..HEAD`. `ORIG_HEAD` is per-repository, and in a
shared checkout another session pulls too - measured on 2026-09-23, two foreign
pulls landed while one `/cpp:update` was still running.

THE CASE THAT DISCRIMINATES: our pull A -> B changes update.md; a concurrent
pull B -> C does not, and leaves ORIG_HEAD = B. The old block then diffs B..C,
sees no change, and says the stale in-context steps are current. The block is
extracted from the document and executed, both as it stood before the fix (red)
and as it stands now.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / ".claude" / "commands" / "cpp" / "update.md"
SELF = ".claude/commands/cpp/update.md"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="bash and git are required to execute the block",
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit(repo: Path, rel: str, body: str, msg: str) -> str:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", msg)
    return _git(repo, "rev-parse", "--short", "HEAD")


def _self_check_block(text: str) -> str:
    start = text.index("## Step 3.5")
    block = re.search(r"```bash\n(.*?)```", text[start:], re.S)
    assert block, "Step 3.5 has no bash block"
    return block.group(1)


def _shared_checkout_after_a_concurrent_pull(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "cpp"
    repo.mkdir()
    _git(repo, "init", "-q")
    a = _commit(repo, SELF, "v1\n", "A")
    b = _commit(repo, SELF, "v2 - our pull changed the command\n", "B")
    _commit(repo, "README.md", "unrelated\n", "C - a concurrent pull")
    # What the concurrent pull leaves behind: ORIG_HEAD names ITS start, B.
    _git(repo, "update-ref", "ORIG_HEAD", b)
    # Precondition: the command DID change since this run's start, A.
    assert _git(repo, "diff", "--name-only", a, "--", SELF) == SELF
    return repo, a


def _run(block: str, repo: Path, pre_pull: str) -> str:
    block = block.replace("<the SHA from Step 2's 'Current:' line>", pre_pull)
    return subprocess.run(
        ["bash", "-c", block + '\necho "SELF_CHANGED=$SELF_CHANGED"'],
        env={"CPP_DIR": str(repo), "PATH": os.environ.get("PATH", ""), "HOME": str(repo)},
        capture_output=True,
        text=True,
    ).stdout


def test_a_concurrent_pull_does_not_hide_a_change_to_the_command(tmp_path: Path) -> None:
    repo, a = _shared_checkout_after_a_concurrent_pull(tmp_path)
    out = _run(_self_check_block(DOC.read_text(encoding="utf-8")), repo, a)
    assert "SELF_CHANGED=yes" in out, out


def test_the_pre_fix_block_is_fooled_by_the_same_checkout(tmp_path: Path) -> None:
    """The red half, kept as a committed case: the ORIG_HEAD form says `no`."""
    pre_fix = _self_check_block(
        subprocess.run(
            ["git", "-C", str(ROOT), "show", "4deccd2:" + SELF],
            capture_output=True,
            text=True,
        ).stdout
        or pytest.skip("pre-fix commit 4deccd2 not available in this clone")
    )
    assert "ORIG_HEAD" in pre_fix
    repo, a = _shared_checkout_after_a_concurrent_pull(tmp_path)
    assert "SELF_CHANGED=no" in _run(pre_fix, repo, a)


def test_an_unchanged_command_still_reads_current(tmp_path: Path) -> None:
    repo = tmp_path / "cpp"
    repo.mkdir()
    _git(repo, "init", "-q")
    a = _commit(repo, SELF, "v1\n", "A")
    _commit(repo, "README.md", "other\n", "B")
    out = _run(_self_check_block(DOC.read_text(encoding="utf-8")), repo, a)
    assert "SELF_CHANGED=no" in out, out


def _step3_block(text: str) -> str:
    start = text.index("## Step 3: Pull Updates")
    block = re.search(r"```bash\n(.*?)```", text[start:], re.S)
    assert block, "Step 3 has no bash block"
    return block.group(1)


def _init_remote_with_side_branch_tag(
    tmp_path: Path, tag: str = "v14.0.0"
) -> tuple[Path, Path, Path, str]:
    origin = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--quiet", "--bare", "--initial-branch=main", str(origin)],
        check=True,
        capture_output=True,
    )
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "--quiet", str(origin), str(seed)], check=True, capture_output=True)
    _git(seed, "checkout", "--quiet", "-b", "main")
    _commit(seed, "CLAUDE.md", "Current version: 14.0.0\n", "base")
    _commit(seed, "README.md", "base readme\n", "readme")
    _git(seed, "push", "--quiet", "origin", "main")
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "clone", "--quiet", str(origin), str(checkout)], check=True, capture_output=True)
    _git(seed, "checkout", "--quiet", "-b", "release-cut")
    _commit(seed, "CHANGELOG.md", "## [14.0.0]\n", "release cut")
    _git(seed, "tag", tag)
    _git(seed, "push", "--quiet", "origin", f"refs/tags/{tag}")
    tag_commit = _git(seed, "rev-parse", f"refs/tags/{tag}^{{commit}}")
    _git(seed, "checkout", "--quiet", "main")
    return origin, seed, checkout, tag_commit


def _run_step3(
    text: str, checkout: Path, home: Path, *, behind: str, extra_path: Path | None = None
) -> subprocess.CompletedProcess[str]:
    env = {
        "CPP_DIR": str(checkout),
        "BEHIND": behind,
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
    }
    if extra_path is not None:
        env["PATH"] = f"{extra_path}:{env['PATH']}"
    return subprocess.run(
        ["bash", "-c", _step3_block(text)],
        env=env,
        capture_output=True,
        text=True,
    )


def test_update_md_step3_fetches_side_branch_release_tag_and_reports_it(tmp_path: Path) -> None:
    """Issue #2011: Step 3 fetches release tags non-forcefully and verifies the newest tag commit."""
    text = DOC.read_text(encoding="utf-8")
    step10 = text[text.index("## Step 10"):]
    assert "Release tag:" in step10 and '"unknown"' in step10, (
        "Step 10 report must include Release tag with unknown disposition"
    )
    _, _, checkout, tag_commit = _init_remote_with_side_branch_tag(tmp_path, "v14.0.0")
    before = subprocess.run(
        ["git", "-C", str(checkout), "cat-file", "-t", tag_commit],
        capture_output=True,
        text=True,
    )
    assert before.returncode != 0

    proc = _run_step3(text, checkout, tmp_path, behind="1")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    short = _git(checkout, "rev-parse", "--short", tag_commit)
    assert f"Release tag: v14.0.0 ({short})" in proc.stdout
    assert _git(checkout, "cat-file", "-t", tag_commit) == "commit"


def test_update_md_step3_refuses_to_clobber_diverged_local_tag(tmp_path: Path) -> None:
    text = DOC.read_text(encoding="utf-8")
    _, _, checkout, _ = _init_remote_with_side_branch_tag(tmp_path, "v14.0.0")
    local_head = _git(checkout, "rev-parse", "HEAD")
    _git(checkout, "tag", "v14.0.0", local_head)

    proc = _run_step3(text, checkout, tmp_path, behind="0")
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert "Release tag: unknown" in proc.stdout
    assert "refusing to clobber diverged local tags" in proc.stdout
    assert "Updated:" not in proc.stdout
    assert _git(checkout, "rev-parse", "refs/tags/v14.0.0^{commit}") == local_head


def test_update_md_step3_behind_zero_skips_stash_and_pull(tmp_path: Path) -> None:
    """Issue #2011: BEHIND=0 executes the tag-only path without stashing or running git pull."""
    text = DOC.read_text(encoding="utf-8")
    _, seed, checkout, tag_commit = _init_remote_with_side_branch_tag(tmp_path, "v16.0.0")
    # Advance origin/main so a pull would move HEAD, and dirty a tracked file so stashing would push a stash.
    _commit(seed, "CLAUDE.md", "Current version: 16.0.0\n", "advance main")
    _git(seed, "push", "--quiet", "origin", "main")
    head_before = _git(checkout, "rev-parse", "HEAD")
    dirty_file = checkout / "README.md"
    dirty_file.write_text("local dirty edit\n", encoding="utf-8")

    proc = _run_step3(text, checkout, tmp_path, behind="0")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _git(checkout, "rev-parse", "HEAD") == head_before, "BEHIND=0 must not run git pull"
    assert _git(checkout, "stash", "list") == "", "BEHIND=0 must not stash dirty files"
    assert dirty_file.read_text(encoding="utf-8") == "local dirty edit\n"
    short = _git(checkout, "rev-parse", "--short", tag_commit)
    assert f"Release tag: v16.0.0 ({short})" in proc.stdout
    assert _git(checkout, "cat-file", "-t", tag_commit) == "commit"


def test_update_md_step3_preserves_local_only_tag_under_prune_and_selects_origin_tag(
    tmp_path: Path,
) -> None:
    """Issue #2011: Step 3 preserves local-only tags under fetch.prune=true and reports origin's tag."""
    text = DOC.read_text(encoding="utf-8")
    _, _, checkout, tag_commit = _init_remote_with_side_branch_tag(tmp_path, "v16.0.0")
    local_head = _git(checkout, "rev-parse", "HEAD")
    _git(checkout, "tag", "v99.0.0", local_head)
    _git(checkout, "config", "fetch.prune", "true")
    _git(checkout, "config", "fetch.pruneTags", "true")
    _git(checkout, "config", "remote.origin.prune", "true")

    proc = _run_step3(text, checkout, tmp_path, behind="0")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    short = _git(checkout, "rev-parse", "--short", tag_commit)
    assert f"Release tag: v16.0.0 ({short})" in proc.stdout
    assert "Release tag: v99.0.0" not in proc.stdout
    assert _git(checkout, "rev-parse", "refs/tags/v99.0.0^{commit}") == local_head


def test_update_md_step3_failed_pull_is_not_masked_by_tag_fetch_and_restores_stash(
    tmp_path: Path,
) -> None:
    """Issue #2011: a failed git pull must still fail closed and restore STASH_SHA even when tag fetch succeeds."""
    text = DOC.read_text(encoding="utf-8")
    _, seed, checkout, _ = _init_remote_with_side_branch_tag(tmp_path, "v16.0.0")
    # Create a real non-fast-forward divergence so `git pull` fails cleanly under pull.ff=only.
    _commit(seed, "CLAUDE.md", "Current version: 16.0.0\n", "remote main move")
    _git(seed, "push", "--quiet", "origin", "main")
    _commit(checkout, "CLAUDE.md", "Current version: 14.0.1-local\n", "local divergent commit")
    _git(checkout, "config", "pull.ff", "only")
    dirty_file = checkout / "README.md"
    dirty_file.write_text("uncommitted work to keep\n", encoding="utf-8")

    proc = _run_step3(text, checkout, tmp_path, behind="1")
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert "ERROR: git pull origin main failed" in proc.stdout
    assert "Updated:" not in proc.stdout
    assert dirty_file.read_text(encoding="utf-8") == "uncommitted work to keep\n"


def test_update_md_step3_fails_closed_on_invalid_tag_target_and_enumeration_failure(
    tmp_path: Path,
) -> None:
    """Issue #2011: Step 3 exits 4 with Release tag: unknown on blob tag targets or ls-remote errors."""
    text = DOC.read_text(encoding="utf-8")

    # Subcase A: origin's newest v* tag points to a blob rather than a commit.
    sub_a = tmp_path / "invalid-target"
    sub_a.mkdir()
    _, seed_a, checkout_a, _ = _init_remote_with_side_branch_tag(sub_a, "v14.0.0")
    blob = subprocess.run(
        ["git", "-C", str(seed_a), "hash-object", "-w", "--stdin"],
        input="not a commit\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    _git(seed_a, "tag", "v16.0.0", blob)
    _git(seed_a, "push", "--quiet", "origin", "refs/tags/v16.0.0")

    proc_a = _run_step3(text, checkout_a, sub_a, behind="0")
    assert proc_a.returncode == 4, proc_a.stdout + proc_a.stderr
    assert "Release tag: unknown" in proc_a.stdout
    assert "Updated:" not in proc_a.stdout and "Tags synced" not in proc_a.stdout

    # Subcase B: ls-remote fails during tag enumeration.
    sub_b = tmp_path / "enum-failure"
    sub_b.mkdir()
    _, _, checkout_b, _ = _init_remote_with_side_branch_tag(sub_b, "v16.0.0")
    real_git = shutil.which("git")
    assert real_git is not None
    fake_bin = sub_b / "fake-bin"
    fake_bin.mkdir()
    wrapper = fake_bin / "git"
    wrapper.write_text(
        f"#!/usr/bin/env bash\n"
        f"for arg in \"$@\"; do\n"
        f"  if [ \"$arg\" = \"ls-remote\" ]; then\n"
        f"    echo 'fatal: simulated ls-remote failure' >&2\n"
        f"    exit 128\n"
        f"  fi\n"
        f"done\n"
        f"exec {real_git!r} \"$@\"\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)

    proc_b = _run_step3(text, checkout_b, sub_b, behind="0", extra_path=fake_bin)
    assert proc_b.returncode == 4, proc_b.stdout + proc_b.stderr
    assert "Release tag: unknown" in proc_b.stdout
    assert "Release tag: none" not in proc_b.stdout
    assert "Updated:" not in proc_b.stdout and "Tags synced" not in proc_b.stdout


def _step2_block(text: str) -> str:
    start = text.index("## Step 2: Check Current Version and Remote")
    block = re.search(r"```bash\n(.*?)```", text[start:], re.S)
    assert block, "Step 2 has no bash block"
    return block.group(1)


def _run_step2(
    text: str, checkout: Path, home: Path, *, extra_path: Path | None = None
) -> subprocess.CompletedProcess[str]:
    env = {
        "CPP_DIR": str(checkout),
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
    }
    if extra_path is not None:
        env["PATH"] = f"{extra_path}:{env['PATH']}"
    return subprocess.run(
        ["bash", "-c", _step2_block(text)],
        env=env,
        capture_output=True,
        text=True,
    )


def test_update_md_step2_to_step3_handoff_propagates_unknown_and_hands_numeric_behind(
    tmp_path: Path,
) -> None:
    """Issue #2011: Step 2 exits 4 on unknown freshness instead of handing BEHIND='' into Step 3."""
    text = DOC.read_text(encoding="utf-8")
    helper_src = (ROOT / "scripts" / "cpp-checkout-freshness.sh").read_text(encoding="utf-8")

    # (a) Happy handoff: Step 2 measures BEHIND=1 + Release tag, and Step 3 consumes BEHIND=1.
    happy = tmp_path / "happy"
    happy.mkdir()
    _, seed, checkout, tag_commit = _init_remote_with_side_branch_tag(happy, "v16.0.0")
    helper_rel = "scripts/cpp-checkout-freshness.sh"
    (seed / helper_rel).parent.mkdir(parents=True, exist_ok=True)
    (seed / helper_rel).write_text(helper_src, encoding="utf-8")
    (seed / helper_rel).chmod(0o755)
    _git(seed, "add", helper_rel)
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "add freshness helper")
    _git(seed, "push", "--quiet", "origin", "main")
    _git(checkout, "pull", "--quiet", "origin", "main")
    # Now advance origin/main by 1 commit so Step 2 observes behind 1.
    _commit(seed, "CLAUDE.md", "Current version: 16.0.0\n", "advance main")
    _git(seed, "push", "--quiet", "origin", "main")

    step2_ok = _run_step2(text, checkout, happy)
    assert step2_ok.returncode == 0, step2_ok.stdout + step2_ok.stderr
    behind_match = re.search(r"^BEHIND=(\d+)$", step2_ok.stdout, re.M)
    assert behind_match and behind_match.group(1) == "1", step2_ok.stdout
    short = _git(checkout, "rev-parse", "--short", tag_commit)
    assert f"Release tag: v16.0.0 ({short})" in step2_ok.stdout

    step3_ok = _run_step3(text, checkout, happy, behind=behind_match.group(1))
    assert step3_ok.returncode == 0, step3_ok.stdout + step3_ok.stderr
    assert f"Release tag: v16.0.0 ({short})" in step3_ok.stdout
    assert "Updated: v14.0.0" in step3_ok.stdout and "v16.0.0" in step3_ok.stdout

    # (b) Unknown freshness (blob tag target): Step 2 must propagate exit 4 and not emit BEHIND=.
    bad = tmp_path / "unknown-handoff"
    bad.mkdir()
    _, seed_b, checkout_b, _ = _init_remote_with_side_branch_tag(bad, "v14.0.0")
    (seed_b / helper_rel).parent.mkdir(parents=True, exist_ok=True)
    (seed_b / helper_rel).write_text(helper_src, encoding="utf-8")
    (seed_b / helper_rel).chmod(0o755)
    _git(seed_b, "add", helper_rel)
    _git(seed_b, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "add freshness helper")
    _git(seed_b, "push", "--quiet", "origin", "main")
    _git(checkout_b, "pull", "--quiet", "origin", "main")
    blob = subprocess.run(
        ["git", "-C", str(seed_b), "hash-object", "-w", "--stdin"],
        input="not a commit\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    _git(seed_b, "tag", "v16.0.0", blob)
    _git(seed_b, "push", "--quiet", "origin", "refs/tags/v16.0.0")

    step2_unknown = _run_step2(text, checkout_b, bad)
    assert step2_unknown.returncode == 4, step2_unknown.stdout + step2_unknown.stderr
    assert "Could not determine whether an update is available (exit 4)" in step2_unknown.stdout
    assert "BEHIND=" not in step2_unknown.stdout

    # (c) Defensive Step 3 guard: empty BEHIND exits 4 cleanly instead of parameter-expansion failure.
    step3_empty = _run_step3(text, checkout_b, bad, behind="")
    assert step3_empty.returncode == 4, step3_empty.stdout + step3_empty.stderr
    assert "Updated:" not in step3_empty.stdout and "Tags synced" not in step3_empty.stdout


def test_update_md_step3_fails_closed_when_short_commit_lookup_fails(tmp_path: Path) -> None:
    """Issue #2011: Step 3 must fail closed with exit 4 if git rev-parse --short fails on the release tag."""
    text = DOC.read_text(encoding="utf-8")
    _, _, checkout, tag_commit = _init_remote_with_side_branch_tag(tmp_path, "v16.0.0")
    real_git = shutil.which("git")
    assert real_git is not None
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    wrapper = fake_bin / "git"
    wrapper.write_text(
        f"#!/usr/bin/env bash\n"
        f"if [ \"$1\" = \"rev-parse\" ] && [ \"$2\" = \"--short\" ] && [ \"$3\" = {tag_commit!r} ]; then\n"
        f"  exit 128\n"
        f"fi\n"
        f"exec {real_git!r} \"$@\"\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)

    proc = _run_step3(text, checkout, tmp_path, behind="0", extra_path=fake_bin)
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert "Release tag: unknown" in proc.stdout
    assert "short commit lookup failed" in proc.stdout
    assert "Tags synced" not in proc.stdout and "Updated:" not in proc.stdout
