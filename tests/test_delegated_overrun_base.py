"""The delegated lanes' overrun check compares against a RECORDED base (#1261).

`/codex:auto`, `/qwen:auto` and `/gemma:auto` used to hand-build their worktree
from `origin/main`, which records `origin/main` as the branch's upstream - the
#1221 push hazard. Their post-exec overrun check (`git log @{u}..`, `git reset
@{u}`) and the Step 7 empty-diff backstop (`git rev-list --count @{u}..HEAD`)
only meant "commits since the base" BECAUSE of that upstream. Routing the lanes
through `flow-start-resolve.sh` gives the branch its OWN not-yet-pushed name as
upstream, `@{u}` stops resolving, and `2>/dev/null | wc -l` reads that as zero:
the overrun check goes blind without saying so.

TWO-SIDED, executed against the real blocks in each driver document:

RED   the pre-fix `@{u}` form, in a worktree whose upstream is its own unpushed
      name (the resolver's shape), reports 0 for a commit the model made.
GREEN each driver's current block detects that commit and resets it, and a
      missing recorded base is a STOP, never a zero.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from lib.delegated_enrollment import shipping_drivers
from tests.isolated_env import ISOLATED_PATH, stage_python3

REPO = Path(__file__).resolve().parent.parent
DRIVERS = shipping_drivers(REPO)
CORE = REPO / "templates" / "delegated-driver-core.md"

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="requires git")

# The pre-fix commit check, verbatim in shape, kept here as the control: it is
# what the fixture must blind, or the fixture proves nothing about the fix.
PREFIX_BLOCK = """\
UNEXPECTED_COMMITS=$(git log @{u}.. --oneline 2>/dev/null | wc -l)
echo "UNEXPECTED=$UNEXPECTED_COMMITS"
"""


def _doc(driver: str) -> str:
    return (REPO / ".claude" / "commands" / driver / "auto.md").read_text(encoding="utf-8")


def _snapshot_block(driver: str) -> str:
    """The pre-exec HEAD recording lines from the Step 4 exec block."""
    text = _doc(driver)
    m = re.search(
        r'(PRE_EXEC_HEAD_FILE="\$\(git rev-parse --absolute-git-dir\)/delegated-pre-exec-head"\n'
        r'if ! git rev-parse HEAD > "\$PRE_EXEC_HEAD_FILE"; then\n.*?\nfi\n)',
        text, re.S,
    )
    assert m, f"{driver}: Step 4 no longer records the pre-exec HEAD"
    return m.group(1)


def _record_snapshot(driver: str, work: Path, env: dict[str, str]) -> None:
    if driver != "codex":
        result = _run(["bash", "-c", _snapshot_block(driver)], work, env)
        assert result.returncode == 0, result.stdout + result.stderr
        return

    fixture = work.parent / "codex-auto-fixture"
    fixture.mkdir()
    runner = fixture / "codex-auto-run.sh"
    shutil.copy2(REPO / "scripts" / runner.name, runner)
    shutil.copy2(REPO / "scripts/codex-child-env.sh", fixture)
    for name in ("codex", "flow-worktree-guard.sh"):
        stub = fixture / name
        stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        stub.chmod(0o755)
    prompt = fixture / "prompt.md"
    prompt.write_text("fixture prompt\n", encoding="utf-8")
    codex_home = fixture / "codex-home"
    codex_home.mkdir()
    (codex_home / "auth.json").write_text("{}", encoding="utf-8")
    (codex_home / "sessions").mkdir()
    issue = str(uuid.uuid4().int)
    try:
        result = _run(
            [str(runner), str(work), str(prompt), issue], fixture,
            {**env, "PATH": f"{fixture}:{env['PATH']}", "CODEX_AUTO_SANDBOX": "workspace-write",
             "CODEX_HOME": str(codex_home)},
        )
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        Path(f"/tmp/codex-output-{issue}.jsonl").unlink(missing_ok=True)


def _overrun_block(driver: str) -> str:
    """Item 1 of the post-execution overrun verification, as the driver ships it."""
    text = _doc(driver)
    m = re.search(
        r"(# 1\. Check for unexpected commits.*?Working-tree changes preserved for review\.\"\nfi\n)",
        text, re.S,
    )
    assert m, f"{driver}: overrun commit check not found"
    return m.group(1)


def _env(home: Path) -> dict[str, str]:
    # Give the real helper one Python executable without exposing CPP's development toolchain.
    cpp_bin = (REPO / ".venv/bin").resolve()
    caller_path = os.pathsep.join(entry for entry in os.environ.get("PATH", "").split(os.pathsep)
                                  if entry and Path(entry).resolve() != cpp_bin)
    python = shutil.which("python3", path=caller_path)
    if python is None:
        tools = home / "fixture-tools"
        tools.mkdir(exist_ok=True)
        stage_python3(tools)
        python = str(tools / "python3")
    isolated_path = os.pathsep.join((str(Path(python).parent), ISOLATED_PATH))
    assert shutil.which("python3", path=isolated_path) == python, "fixture must resolve the plan helper's Python"
    # negative-fixture: allow PATH is isolation, not an absence
    return {**os.environ, "HOME": str(home), "PATH": isolated_path,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}


def _run(cmd: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)


def _prepare_plan_helper(work: Path, env: dict[str, str]) -> None:
    """Step 7 now includes real compliance in the same shell as its backstop."""
    installed = Path(env["HOME"]) / ".claude/scripts/flow-plan-record.py"
    installed.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "scripts/flow-plan-record.py", installed)
    env["CLAUDE_CODE_SESSION_ID"] = "overrun-plan-fixture"
    git_dir = Path(_run(["git", "rev-parse", "--absolute-git-dir"], work, env).stdout.strip())
    body = git_dir / "owned-issue-body"
    body.write_text("Owned issue about overrun.txt.\n")
    for args in (["reconcile", "42"], ["read-issue", "42", "--body-file", str(body)], ["begin-run", "42"]):
        done = _run([str(installed), *args], work, env)
        assert done.returncode == 0, done.stdout + done.stderr
    with (work / "docs/flow-runs/issue-42.md").open("a") as record:
        record.write("- Approval: granted\n\n## Section C - the approved plan\n"
                     "1. `overrun.txt` - the product change\nScope: one file\nRisks: none\n")
    approved = _run([str(installed), "approve", "42"], work, env)
    assert approved.returncode == 0, approved.stdout + approved.stderr
    shared = next(block for block in re.findall(r"```bash\n(.*?)```", CORE.read_text(), re.S)
                  if "# Write one evidence definition" in block)
    ready = _run(["bash", "-c", shared], work, env)
    assert ready.returncode == 0, ready.stdout + ready.stderr


def _resolver_shaped_worktree(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A worktree whose branch tracks its OWN unpushed name, as the resolver makes it."""
    home = tmp_path / "home"
    home.mkdir()
    env = _env(home)
    upstream = tmp_path / "up.git"
    upstream.mkdir()
    _run(["git", "init", "-q", "--bare"], upstream, env)
    work = tmp_path / "work"
    work.mkdir()
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", str(upstream)]):
        _run(["git", *args], work, env)
    (work / "a.txt").write_text("a\n", encoding="utf-8")
    _run(["git", "add", "-A"], work, env)
    _run(["git", "commit", "-qm", "base"], work, env)
    _run(["git", "push", "-q", "origin", "main"], work, env)
    wt = tmp_path / "wt"
    branch = "issue-1-x"
    r = _run(["git", "worktree", "add", "-q", "--no-track", "-b", branch, str(wt), "origin/main"], work, env)
    assert r.returncode == 0, r.stderr
    _run(["git", "config", f"branch.{branch}.remote", "origin"], wt, env)
    _run(["git", "config", f"branch.{branch}.merge", f"refs/heads/{branch}"], wt, env)
    # Precondition of the negative case: @{u} must NOT resolve here.
    assert _run(["git", "rev-parse", "--verify", "-q", "@{u}"], wt, env).returncode != 0
    _prepare_plan_helper(wt, env)
    return wt, env


def _overrun_commit(wt: Path, env: dict[str, str]) -> None:
    (wt / "overrun.txt").write_text("model committed this\n", encoding="utf-8")
    _run(["git", "add", "-A"], wt, env)
    r = _run(["git", "commit", "-qm", "overrun"], wt, env)
    assert r.returncode == 0, r.stderr


@requires_git
def test_the_prefix_upstream_form_is_blind_in_a_resolver_shaped_worktree(tmp_path: Path) -> None:
    """RED: the control. If this ever reports 1, the fixture no longer captures #1261."""
    wt, env = _resolver_shaped_worktree(tmp_path)
    _overrun_commit(wt, env)
    r = _run(["bash", "-c", PREFIX_BLOCK], wt, env)
    assert "UNEXPECTED=0" in r.stdout, r.stdout + r.stderr


@requires_git
@pytest.mark.parametrize("driver", DRIVERS)
def test_the_recorded_base_catches_and_rolls_back_an_overrun_commit(tmp_path: Path, driver: str) -> None:
    """GREEN: same fixture, the driver's own blocks, and the commit is caught."""
    wt, env = _resolver_shaped_worktree(tmp_path)
    before = _run(["git", "rev-parse", "HEAD"], wt, env).stdout.strip()
    _record_snapshot(driver, wt, env)
    _overrun_commit(wt, env)
    r = _run(["bash", "-c", _overrun_block(driver)], wt, env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "OVERRUN DETECTED" in r.stdout and "1 unexpected commit" in r.stdout, r.stdout
    assert _run(["git", "rev-parse", "HEAD"], wt, env).stdout.strip() == before
    assert (wt / "overrun.txt").exists(), "working-tree changes must be preserved"


@requires_git
@pytest.mark.parametrize("driver", DRIVERS)
def test_a_clean_run_reports_no_overrun(tmp_path: Path, driver: str) -> None:
    wt, env = _resolver_shaped_worktree(tmp_path)
    _record_snapshot(driver, wt, env)
    r = _run(["bash", "-c", _overrun_block(driver)], wt, env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "OVERRUN" not in r.stdout


@requires_git
@pytest.mark.parametrize("driver", DRIVERS)
def test_a_missing_recorded_base_stops_rather_than_reading_zero(tmp_path: Path, driver: str) -> None:
    wt, env = _resolver_shaped_worktree(tmp_path)
    git_dir = Path(_run(["git", "rev-parse", "--absolute-git-dir"], wt, env).stdout.strip())
    assert not (git_dir / "delegated-pre-exec-head").exists()
    _overrun_commit(wt, env)
    r = _run(["bash", "-c", _overrun_block(driver)], wt, env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "OVERRUN CHECK UNAVAILABLE" in r.stdout


BACKSTOP_MARKER = "# EXPLICIT BASE, never `@{u}`"


def _backstop_block(text: str | None = None) -> str:
    if text is None:
        text = _doc("qwen")
    section = text[text.index("### Step 7: Finish"):]
    section = section.split("### Step 8:", 1)[0]
    blocks = re.findall(r"^[ \t]*```bash\n(.*?)^[ \t]*```", section, re.M | re.S)
    matches = [block for block in blocks if BACKSTOP_MARKER in block]
    assert len(matches) == 1 and matches[0].count(BACKSTOP_MARKER) == 1, (
        "expected exactly one Step 7 backstop marker"
    )
    return matches[0]


@pytest.mark.parametrize("copies", (0, 2))
def test_backstop_reader_refuses_missing_or_ambiguous_marker(copies: int) -> None:
    block = f"```bash\n{BACKSTOP_MARKER}\necho backstop\n```\n"
    document = "### Step 7: Finish\n```bash\necho earlier-guard\n```\n" + block * copies
    assert document.count(BACKSTOP_MARKER) == copies
    with pytest.raises(AssertionError, match="exactly one Step 7 backstop marker"):
        _backstop_block(document)


def test_backstop_reader_selects_marker_after_guard_and_ignores_step8() -> None:
    expected = BACKSTOP_MARKER + "\necho owned-backstop\n"
    document = ("### Step 7: Finish\n```bash\necho earlier-guard\n```\n```bash\n" + expected
                + "```\n### Step 8: Cleanup\n```bash\n" + BACKSTOP_MARKER + "\necho cleanup\n```\n")
    assert _backstop_block(document) == expected


@requires_git
def test_the_step7_backstop_counts_commits_without_an_upstream(tmp_path: Path) -> None:
    """The old `@{u}..HEAD || echo 0` read a committed branch as empty."""
    wt, env = _resolver_shaped_worktree(tmp_path)
    _run(["git", "checkout", "-q", "-B", "issue-1-x"], wt, env)
    _overrun_commit(wt, env)
    ok = _run(["bash", "-c", _backstop_block()], wt, env)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    # A PENDING exact revert (uncommitted) must also stop: it is what Step 7
    # is about to commit (re-review finding).
    (wt / "overrun.txt").unlink()
    pending = _run(["bash", "-c", _backstop_block()], wt, env)
    assert pending.returncode == 1 and "no content change" in pending.stdout, pending.stdout + pending.stderr
    (wt / "overrun.txt").write_text("model committed this\n", encoding="utf-8")
    # A change followed by its exact revert is commits ahead with NO content:
    # the backstop must stop (counter-model finding; a commit count passed it).
    (wt / "overrun.txt").unlink()
    _run(["git", "add", "-A"], wt, env)
    _run(["git", "commit", "-qm", "revert"], wt, env)
    assert _run(["git", "status", "--porcelain"], wt, env).stdout == ""
    reverted = _run(["bash", "-c", _backstop_block()], wt, env)
    assert reverted.returncode == 1 and "no content change" in reverted.stdout, reverted.stdout + reverted.stderr
    # And an unresolvable base is a STOP, not a pass.
    _run(["git", "update-ref", "-d", "refs/remotes/origin/main"], wt, env)
    _run(["git", "remote", "remove", "origin"], wt, env)
    bad = _run(["bash", "-c", _backstop_block()], wt, env)
    assert bad.returncode == 1 and "cannot run" in bad.stdout, bad.stdout + bad.stderr


def test_the_lanes_no_longer_hand_build_a_worktree_from_origin_main() -> None:
    core = CORE.read_text(encoding="utf-8")
    assert "Create fresh from `origin/main`" not in core
    assert "flow-start-resolve.sh 42 --session-cwd" in core
    for driver in DRIVERS:
        text = _doc(driver)
        assert "flow-start-resolve.sh 42 --session-cwd" in text, driver
        code = "\n".join(re.findall(r"```bash\n(.*?)```", text, re.S))
        assert "@{u}" not in re.sub(r"#.*", "", code), f"{driver}: @{{u}} still used in a bash block"


def test_the_approval_gate_names_the_orchestrator_mailbox_route() -> None:
    """Item 4: the route lives next to the prompt, not in whatever brief was written."""
    for driver in DRIVERS:
        text = _doc(driver)
        gate = text[text.index("### Step 3: Approve"):text.index("Report: `Step 3/8")]
        assert "flow-wave-mailbox.sh send --to orchestrator" in gate, driver
        assert "does not bypass it" in gate, driver


@requires_git
def test_the_step7_backstop_finds_origin_master_without_origin_head(tmp_path: Path) -> None:
    """Re-review finding: no origin/HEAD must not mean origin/main."""
    home = tmp_path / "home"
    home.mkdir()
    env = _env(home)
    up = tmp_path / "up.git"
    up.mkdir()
    _run(["git", "init", "-q", "--bare"], up, env)
    work = tmp_path / "w"
    work.mkdir()
    _run(["git", "init", "-q", "-b", "master"], work, env)
    _run(["git", "remote", "add", "origin", str(up)], work, env)
    (work / "a.txt").write_text("a\n", encoding="utf-8")
    _run(["git", "add", "-A"], work, env)
    _run(["git", "commit", "-qm", "base"], work, env)
    _run(["git", "push", "-q", "origin", "master"], work, env)
    _run(["git", "checkout", "-q", "-b", "issue-1-x"], work, env)
    assert _run(["git", "symbolic-ref", "refs/remotes/origin/HEAD"], work, env).returncode != 0
    _prepare_plan_helper(work, env)
    _overrun_commit(work, env)
    r = _run(["bash", "-c", _backstop_block()], work, env)
    assert r.returncode == 0, r.stdout + r.stderr


def test_real_plan_helper_works_with_python_only_in_an_owned_directory(tmp_path: Path, monkeypatch) -> None:
    """CI's Python need not share a directory with git or the shell tools."""
    import sys

    tools = tmp_path / "shell-tools"
    python_bin = tmp_path / "caller-python"
    tools.mkdir()
    python_bin.mkdir()
    for name in ("git", "bash", "env", "cat", "mkdir", "rm", "wc", "sed"):
        resolved = shutil.which(name)
        assert resolved is not None, f"required fixture tool is absent: {name}"
        (tools / name).symlink_to(resolved)
    (python_bin / "python3").symlink_to(Path(sys.executable).resolve())
    assert shutil.which("python3", path=str(tools)) is None, "construct the CI-shaped absence"
    monkeypatch.setenv("PATH", os.pathsep.join((str(REPO / ".venv/bin"), str(python_bin), str(tools))))
    monkeypatch.setattr(__import__(__name__, fromlist=["ISOLATED_PATH"]), "ISOLATED_PATH", str(tools))
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    work, env = _resolver_shaped_worktree(fixture)
    assert all(Path(entry).is_relative_to(tmp_path) for entry in env["PATH"].split(os.pathsep))
    assert shutil.which("python3", path=env["PATH"]) == str(python_bin / "python3")
    _overrun_commit(work, env)
    done = _run(["bash", "-c", _backstop_block()], work, env)
    assert done.returncode == 0, done.stdout + done.stderr


@requires_git
def test_legacy_codex_runner_snapshot_still_detects_an_overrun(tmp_path: Path) -> None:
    work, env = _resolver_shaped_worktree(tmp_path)
    before = _run(["git", "rev-parse", "HEAD"], work, env).stdout.strip()
    _record_snapshot("codex", work, env)
    _overrun_commit(work, env)
    caught = _run(["bash", "-c", _overrun_block("qwen")], work, env)
    assert caught.returncode == 0 and "OVERRUN DETECTED" in caught.stdout
    assert _run(["git", "rev-parse", "HEAD"], work, env).stdout.strip() == before
