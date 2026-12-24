"""Tests for shared-server PID unregistered-claim identity in flow-wave-registry.sh (issue #2163).

Verifies that ``collect_unregistered_claims`` evaluates each live worktree lock
against each live registry entry using the 3-arm identity rule:

1. Shared-server AGY (``c_session`` is ``agy:*`` or entry has AGY identity):
   exact AGY conversation equality required; never falls back to PID.
2. Shared-server Codex (entry carries ``codex_thread``):
   exact session equality against ``codex_thread`` (or ``codex_legacy`` session);
   never falls back to PID.
3. Dedicated-process identity (neither AGY nor Codex):
   exact session equality when both sides carry non-sentinel session IDs;
   same-host PID fallback when either side omits a session (``""`` or ``"-"``),
   disabled whenever another live entry already proves that ``host+PID`` belongs
   to a shared server (AGY or Codex). Literal ``"-"`` never matches as a session ID.

Safety invariant: every test isolates ``HOME``, ``XDG_RUNTIME_DIR``,
``FLOW_WAVE_REGISTRY_DIR``, ``FLOW_WAVE_MAILBOX_DIR``, ``FLOW_WAVE_SOCK_DIR``,
``FLOW_WAVE_HOST``, and ``FLOW_CLAIM_*`` under ``tmp_path`` so the live wave
registry namespace is never touched.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lib.disposable_git import init_disposable_repository, isolated_git_environment

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "scripts" / "flow-wave-registry.sh"
CLAIM_SCRIPT = ROOT / "scripts" / "flow-worktree-claim.sh"
CODEX_SYNC = ROOT / "scripts" / "codex-skill-sync.py"

requires_git_tools = pytest.mark.skipif(
    shutil.which("bash") is None
    or shutil.which("jq") is None
    or shutil.which("git") is None
    or shutil.which("flock") is None,
    reason="requires bash, jq, git, and flock on PATH",
)

HOST = "test-2163-host"
NOW = "1700000000"


def _clean_env(tmp_path: Path, extra: dict[str, str | None] | None = None) -> dict[str, str]:
    """Build a strictly disposable environment completely isolated from any live wave."""
    home = tmp_path / "home"
    xdg = tmp_path / "xdg"
    reg = tmp_path / "reg"
    mbox = tmp_path / "mbox"
    socks = tmp_path / "socks"
    for d in (home, xdg, reg, mbox, socks):
        d.mkdir(parents=True, exist_ok=True)

    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in {
            "CLAUDE_PID",
            "CLAUDE_CODE_SESSION_ID",
            "CODEX_THREAD_ID",
            "ANTIGRAVITY_CONVERSATION_ID",
            "FLOW_WAVE_AGY_ANCESTOR_PID",
            "FLOW_WAVE_AGY_PID",
            "FLOW_WAVE_REGISTRY_DIR",
            "FLOW_WAVE_MAILBOX_DIR",
            "FLOW_WAVE_SOCK_DIR",
            "FLOW_WAVE_LIVE_PIDS",
            "FLOW_WAVE_UNKNOWN_PIDS",
            "FLOW_WAVE_HOST",
            "FLOW_WAVE_NOW",
            "FLOW_WAVE_PROC_ROOT",
            "FLOW_CLAIM_HOST",
            "FLOW_CLAIM_NOW",
            "FLOW_CLAIM_LIVE_PIDS",
            "FLOW_CLAIM_PROC_ROOT",
            "GH_REPO",
        }
    }
    env.update(
        {
            "HOME": str(home),
            "XDG_RUNTIME_DIR": str(xdg),
            "FLOW_WAVE_REGISTRY_DIR": str(reg),
            "FLOW_WAVE_MAILBOX_DIR": str(mbox),
            "FLOW_WAVE_SOCK_DIR": str(socks),
            "FLOW_WAVE_HOST": HOST,
            "FLOW_WAVE_NOW": NOW,
            "FLOW_CLAIM_HOST": HOST,
            "FLOW_CLAIM_NOW": NOW,
        }
    )
    if extra:
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
    return env


def _run_registry(
    tmp_path: Path,
    *args: str,
    live_pids: str,
    extra_env: dict[str, str | None] | None = None,
    script: Path = REGISTRY,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = _clean_env(tmp_path, {**(extra_env or {}), "FLOW_WAVE_LIVE_PIDS": live_pids})
    return subprocess.run(
        ["bash", str(script), *args],
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _make_fake_proc_root(tmp_path: Path, name: str, *, server_pid: str, server_comm: str) -> Path:
    """Create a synthetic /proc tree so `flow-worktree-claim.sh` walks `$PPID -> server_pid`."""
    proc_root = tmp_path / f"proc-{name}"
    child_pid = str(os.getpid())
    (proc_root / child_pid).mkdir(parents=True, exist_ok=True)
    (proc_root / server_pid).mkdir(parents=True, exist_ok=True)
    (proc_root / child_pid / "stat").write_text(
        f"{child_pid} (pytest) S {server_pid} 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 100\n",
        encoding="utf-8",
    )
    (proc_root / server_pid / "stat").write_text(
        f"{server_pid} ({server_comm}) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 50\n",
        encoding="utf-8",
    )
    return proc_root


def _create_repo_and_worktree(
    tmp_path: Path, *, repo_name: str = "repo", wt_name: str = "repo-issue-42", branch: str = "issue-42-demo"
) -> tuple[Path, Path]:
    repo = tmp_path / repo_name
    wt = tmp_path / wt_name
    repo.mkdir(parents=True, exist_ok=True)
    init_disposable_repository(repo)
    (repo / "README.md").write_text("demo\n", encoding="utf-8")
    git_env = isolated_git_environment()
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(repo), "add", "README.md"],
        env=git_env,
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "commit.gpgsign=false",
            "-C",
            str(repo),
            "commit",
            "-qm",
            "init",
        ],
        env=git_env,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", str(wt), "-b", branch],
        env=git_env,
        check=True,
    )
    return repo, wt


def _claim_with_real_script(
    tmp_path: Path,
    wt: Path,
    *,
    issue: str,
    live_pids: str,
    extra_env: dict[str, str | None],
) -> subprocess.CompletedProcess[str]:
    """Acquire a worktree lock using the real `scripts/flow-worktree-claim.sh`."""
    env = _clean_env(tmp_path, {**extra_env, "FLOW_CLAIM_LIVE_PIDS": live_pids})
    proc = subprocess.run(
        ["bash", str(CLAIM_SCRIPT), "claim", str(wt), "--issue", issue],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"flow-worktree-claim failed:\n{proc.stdout}\n{proc.stderr}"
    assert "FLOW_CLAIM: self" in proc.stdout or "FLOW_CLAIM: free" in proc.stdout or "FLOW_CLAIM: stale" in proc.stdout
    return proc


def _unlock_worktree(repo: Path, wt: Path) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "unlock", str(wt)],
        env=isolated_git_environment(),
        check=True,
    )


def _lock_worktree_raw(repo: Path, wt: Path, reason: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "lock", "--reason", reason, str(wt)],
        env=isolated_git_environment(),
        check=True,
    )


def _json_payload(proc: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    lines = proc.stdout.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("{"))
    end = next(i for i in range(len(lines) - 1, start - 1, -1) if lines[i] == "}")
    return json.loads("\n".join(lines[start : end + 1]))


def _assert_both_rosters(
    tmp_path: Path,
    *,
    wave: str,
    live_pids: str,
    expect_claim: bool,
    expect_live_roles: tuple[str, ...] = (),
    issue: str = "42",
    pid: str | None = None,
    session: str | None = None,
    branch: str = "issue-42-demo",
    extra_list_args: tuple[str, ...] = (),
    extra_env: dict[str, str | None] | None = None,
    script: Path = REGISTRY,
    cwd: Path | None = None,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    """Run both human and `--json` rosters and assert consistent claim visibility plus zero scan skips."""
    human = _run_registry(
        tmp_path,
        "list",
        "--wave",
        wave,
        *extra_list_args,
        live_pids=live_pids,
        extra_env=extra_env,
        script=script,
        cwd=cwd,
    )
    assert human.returncode == 0, human.stdout + human.stderr
    assert "FLOW_WAVE_CLAIM_SCAN_SKIPPED=0" in human.stdout, human.stdout

    as_json = _run_registry(
        tmp_path,
        "list",
        "--wave",
        wave,
        "--json",
        *extra_list_args,
        live_pids=live_pids,
        extra_env=extra_env,
        script=script,
        cwd=cwd,
    )
    assert as_json.returncode == 0, as_json.stdout + as_json.stderr
    assert "FLOW_WAVE_CLAIM_SCAN_SKIPPED=0" in as_json.stdout, as_json.stdout
    payload = _json_payload(as_json)

    for role in expect_live_roles:
        assert f"  {role} -> " in human.stdout, human.stdout
        assert role in payload and payload[role]["liveness"] == "live", payload

    if expect_claim:
        assert "unregistered flow-claim locks" in human.stdout, human.stdout
        assert "(claim)" in human.stdout, human.stdout
        assert f"issue={issue}" in human.stdout, human.stdout
        if pid is not None:
            assert f"pid={pid}" in human.stdout, human.stdout
        claims = payload.get("unregistered_claims")
        assert isinstance(claims, list) and len(claims) == 1, payload
        claim = claims[0]
        assert claim["issue"] == issue
        assert claim["branch"] == branch
        assert claim["registered"] is False
        assert claim["source"] == "flow-claim-lock"
        if pid is not None:
            assert claim["pid"] == pid
        if session is not None:
            assert claim["session"] == session
    else:
        assert "(claim)" not in human.stdout, human.stdout
        assert "unregistered flow-claim locks" not in human.stdout, human.stdout
        assert "unregistered_claims" not in payload, payload

    return human, payload


@requires_git_tools
def test_issue_2163_three_steps_agy_sibling_shared_pid_with_real_claim_script(tmp_path: Path) -> None:
    """Reproduces the exact 3 steps of issue #2163 using real `scripts/flow-worktree-claim.sh`."""
    repo, wt = _create_repo_and_worktree(tmp_path)
    shared_pid = "55555"
    other_pid = "66666"
    live = f"{shared_pid}:{other_pid}"

    reg = _run_registry(
        tmp_path,
        "register",
        "worker-a",
        "--wave",
        "w-agy",
        "--repo",
        str(repo),
        "--driver",
        "agy",
        "--cwd",
        str(tmp_path),
        live_pids=live,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-one",
            "FLOW_WAVE_AGY_ANCESTOR_PID": shared_pid,
        },
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr
    assert "FLOW_WAVE_SESSION=agy:sibling-one" in reg.stdout
    assert f"FLOW_WAVE_PID={shared_pid}" in reg.stdout

    # Step 2: Lock issue-42 worktree via real flow-worktree-claim.sh as agy:sibling-two on DIFFERENT PID.
    proc_other = _make_fake_proc_root(tmp_path, "agy-other", server_pid=other_pid, server_comm="agy")
    claim2 = _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=live,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-two",
            "FLOW_CLAIM_PROC_ROOT": str(proc_other),
        },
    )
    assert f"FLOW_CLAIM_OWNER_PID={other_pid}" in claim2.stdout
    assert "FLOW_CLAIM_OWNER_SESSION=agy:sibling-two" in claim2.stdout
    _assert_both_rosters(
        tmp_path,
        wave="w-agy",
        live_pids=live,
        expect_claim=True,
        expect_live_roles=("worker-a",),
        issue="42",
        pid=other_pid,
        session="agy:sibling-two",
    )

    # Step 3: Recreate lock via real flow-worktree-claim.sh as agy:sibling-two on SAME shared PID P.
    _unlock_worktree(repo, wt)
    proc_shared = _make_fake_proc_root(tmp_path, "agy-shared", server_pid=shared_pid, server_comm="agy")
    claim3 = _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=live,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-two",
            "FLOW_CLAIM_PROC_ROOT": str(proc_shared),
        },
    )
    assert f"FLOW_CLAIM_OWNER_PID={shared_pid}" in claim3.stdout
    assert "FLOW_CLAIM_OWNER_SESSION=agy:sibling-two" in claim3.stdout
    _assert_both_rosters(
        tmp_path,
        wave="w-agy",
        live_pids=live,
        expect_claim=True,
        expect_live_roles=("worker-a",),
        issue="42",
        pid=shared_pid,
        session="agy:sibling-two",
    )


@requires_git_tools
@pytest.mark.parametrize("claim_pid", ["55555", "66666"], ids=["same-pid", "different-pid"])
def test_agy_exact_match_suppresses_own_claim(tmp_path: Path, claim_pid: str) -> None:
    """Registered AGY conversation accounts for its own worktree lock on both same and different PIDs,
    verified after a positive control proving the fixture's repo and lock are actively scanned."""
    repo, wt = _create_repo_and_worktree(tmp_path)
    reg_pid = "55555"
    live = f"{reg_pid}:{claim_pid}"

    reg = _run_registry(
        tmp_path,
        "register",
        "worker-a",
        "--wave",
        "w-agy-self",
        "--repo",
        str(repo),
        "--driver",
        "agy",
        "--cwd",
        str(wt),
        "--issue",
        "42",
        live_pids=live,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-one",
            "FLOW_WAVE_AGY_ANCESTOR_PID": reg_pid,
        },
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr

    proc_root = _make_fake_proc_root(tmp_path, f"agy-self-{claim_pid}", server_pid=claim_pid, server_comm="agy")
    # Positive control: mismatched AGY sibling lock on the same repo + PID MUST surface first.
    _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=live,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-mismatch",
            "FLOW_CLAIM_PROC_ROOT": str(proc_root),
        },
    )
    _assert_both_rosters(
        tmp_path,
        wave="w-agy-self",
        live_pids=live,
        expect_claim=True,
        expect_live_roles=("worker-a",),
        pid=claim_pid,
        session="agy:sibling-mismatch",
    )

    # Now switch ONLY the lock's conversation ID to match worker-a -> suppressed.
    _unlock_worktree(repo, wt)
    _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=live,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-one",
            "FLOW_CLAIM_PROC_ROOT": str(proc_root),
        },
    )
    _assert_both_rosters(
        tmp_path,
        wave="w-agy-self",
        live_pids=live,
        expect_claim=False,
        expect_live_roles=("worker-a",),
    )


@requires_git_tools
def test_agy_sibling_shared_pid_claim_triggers_overlap_warning(tmp_path: Path) -> None:
    """Surfaced AGY sibling claim still participates in lane-overlap detection on the same issue."""
    repo, wt = _create_repo_and_worktree(tmp_path)
    shared_pid = "55555"

    reg = _run_registry(
        tmp_path,
        "register",
        "worker-a",
        "--wave",
        "w-overlap",
        "--repo",
        str(repo),
        "--driver",
        "agy",
        "--cwd",
        str(tmp_path / "other-wt"),
        "--issue",
        "42",
        "--branch",
        "other-branch",
        live_pids=shared_pid,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-one",
            "FLOW_WAVE_AGY_ANCESTOR_PID": shared_pid,
        },
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr

    proc_root = _make_fake_proc_root(tmp_path, "agy-overlap", server_pid=shared_pid, server_comm="agy")
    _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=shared_pid,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-two",
            "FLOW_CLAIM_PROC_ROOT": str(proc_root),
        },
    )
    human, _ = _assert_both_rosters(
        tmp_path,
        wave="w-overlap",
        live_pids=shared_pid,
        expect_claim=True,
        expect_live_roles=("worker-a",),
        issue="42",
        pid=shared_pid,
        session="agy:sibling-two",
    )
    assert "WARNING" in human.stdout
    assert "both claim issue #42" in human.stdout


@requires_git_tools
def test_agy_and_non_agy_sharing_pid_do_not_hide_each_other(tmp_path: Path) -> None:
    """Shared PID across AGY and non-AGY identities never suppresses either side's live claim."""
    sub_a = tmp_path / "sub-a"
    repo_a, wt_a = _create_repo_and_worktree(sub_a)
    shared_pid = "55555"
    reg_a = _run_registry(
        sub_a,
        "register",
        "worker-agy",
        "--wave",
        "w-cross-a",
        "--repo",
        str(repo_a),
        "--driver",
        "agy",
        "--cwd",
        str(sub_a),
        live_pids=shared_pid,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-one",
            "FLOW_WAVE_AGY_ANCESTOR_PID": shared_pid,
        },
    )
    assert reg_a.returncode == 0, reg_a.stdout + reg_a.stderr
    _lock_worktree_raw(repo_a, wt_a, f"flow-claim issue=42 pid={shared_pid} host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_a,
        wave="w-cross-a",
        live_pids=shared_pid,
        expect_claim=True,
        expect_live_roles=("worker-agy",),
        issue="42",
        pid=shared_pid,
        session="",
    )

    sub_b = tmp_path / "sub-b"
    repo_b, wt_b = _create_repo_and_worktree(sub_b)
    reg_b = _run_registry(
        sub_b,
        "register",
        "worker-plain",
        "--wave",
        "w-cross-b",
        "--repo",
        str(repo_b),
        "--socket",
        "uds:/tmp/plain.sock",
        "--cwd",
        str(sub_b),
        live_pids=shared_pid,
        extra_env={"CLAUDE_PID": shared_pid},
    )
    assert reg_b.returncode == 0, reg_b.stdout + reg_b.stderr
    proc_root = _make_fake_proc_root(sub_b, "agy-cross", server_pid=shared_pid, server_comm="agy")
    _claim_with_real_script(
        sub_b,
        wt_b,
        issue="42",
        live_pids=shared_pid,
        extra_env={
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-two",
            "FLOW_CLAIM_PROC_ROOT": str(proc_root),
        },
    )
    _assert_both_rosters(
        sub_b,
        wave="w-cross-b",
        live_pids=shared_pid,
        expect_claim=True,
        expect_live_roles=("worker-plain",),
        issue="42",
        pid=shared_pid,
        session="agy:sibling-two",
    )


@requires_git_tools
def test_codex_sibling_shared_pid_surfaced_with_real_claim_script(tmp_path: Path) -> None:
    """Case 4a: Codex worker sharing a codex app-server PID does not hide a sibling thread's lock."""
    repo, wt = _create_repo_and_worktree(tmp_path)
    shared_pid = "77777"
    reg = _run_registry(
        tmp_path,
        "register",
        "codex-a",
        "--wave",
        "w-codex-sib",
        "--repo",
        str(repo),
        "--driver",
        "codex:auto",
        "--cwd",
        str(tmp_path),
        live_pids=shared_pid,
        extra_env={"CODEX_THREAD_ID": "codex-thread-one", "CLAUDE_PID": shared_pid},
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr
    assert "FLOW_WAVE_CODEX_THREAD=codex-thread-one" in reg.stdout
    assert "FLOW_WAVE_SESSION=-" in reg.stdout

    proc_root = _make_fake_proc_root(tmp_path, "codex-sib", server_pid=shared_pid, server_comm="codex")
    claim = _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=shared_pid,
        extra_env={
            "CODEX_THREAD_ID": "codex-thread-two",
            "FLOW_CLAIM_PROC_ROOT": str(proc_root),
        },
    )
    assert f"FLOW_CLAIM_OWNER_PID={shared_pid}" in claim.stdout
    assert "FLOW_CLAIM_OWNER_SESSION=codex-thread-two" in claim.stdout
    _assert_both_rosters(
        tmp_path,
        wave="w-codex-sib",
        live_pids=shared_pid,
        expect_claim=True,
        expect_live_roles=("codex-a",),
        issue="42",
        pid=shared_pid,
        session="codex-thread-two",
    )


@requires_git_tools
@pytest.mark.parametrize(
    ("codex_role", "plain_role"),
    [("a-codex", "z-plain"), ("z-codex", "a-plain")],
    ids=["codex-first", "sessionless-first"],
)
def test_second_sessionless_role_on_shared_codex_pid_cannot_hide_codex_sibling(
    tmp_path: Path, codex_role: str, plain_role: str
) -> None:
    """Codex Pass 1 #1: when one live entry marks host+PID as a shared Codex server,
    a second live sessionless role on the same host+PID cannot fall back to PID and hide
    a Codex sibling, in either entry order, while the exact Codex thread still suppresses its own lock."""
    repo, wt = _create_repo_and_worktree(tmp_path)
    shared_pid = "77777"
    other_pid = "88888"
    live = f"{shared_pid}:{other_pid}"

    reg_cx = _run_registry(
        tmp_path,
        "register",
        codex_role,
        "--wave",
        "w-mixed-pid",
        "--repo",
        str(repo),
        "--driver",
        "codex:auto",
        "--cwd",
        str(tmp_path),
        live_pids=live,
        extra_env={"CODEX_THREAD_ID": "codex-thread-one", "CLAUDE_PID": shared_pid},
    )
    assert reg_cx.returncode == 0, reg_cx.stdout + reg_cx.stderr
    reg_plain = _run_registry(
        tmp_path,
        "register",
        plain_role,
        "--wave",
        "w-mixed-pid",
        "--repo",
        str(repo),
        "--socket",
        "uds:/tmp/plain.sock",
        "--cwd",
        str(tmp_path),
        live_pids=live,
        extra_env={"CLAUDE_PID": shared_pid},
    )
    assert reg_plain.returncode == 0, reg_plain.stdout + reg_plain.stderr

    # Sibling Codex lock on shared PID MUST remain visible (sessionless role cannot mask it).
    proc_shared = _make_fake_proc_root(tmp_path, "mixed-shared", server_pid=shared_pid, server_comm="codex")
    _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=live,
        extra_env={"CODEX_THREAD_ID": "codex-thread-two", "FLOW_CLAIM_PROC_ROOT": str(proc_shared)},
    )
    _assert_both_rosters(
        tmp_path,
        wave="w-mixed-pid",
        live_pids=live,
        expect_claim=True,
        expect_live_roles=(codex_role, plain_role),
        pid=shared_pid,
        session="codex-thread-two",
    )

    # Exact Codex thread match still suppresses its own lock.
    _unlock_worktree(repo, wt)
    _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=live,
        extra_env={"CODEX_THREAD_ID": "codex-thread-one", "FLOW_CLAIM_PROC_ROOT": str(proc_shared)},
    )
    _assert_both_rosters(
        tmp_path,
        wave="w-mixed-pid",
        live_pids=live,
        expect_claim=False,
        expect_live_roles=(codex_role, plain_role),
    )


@requires_git_tools
@pytest.mark.parametrize("claim_pid", ["77777", "88888"], ids=["same-pid", "different-pid"])
def test_codex_exact_match_suppressed_via_codex_thread(tmp_path: Path, claim_pid: str) -> None:
    """Case 4b: Registered Codex role accounts for its own real lock via `codex_thread` even when PIDs differ."""
    repo, wt = _create_repo_and_worktree(tmp_path)
    reg_pid = "77777"
    live = f"{reg_pid}:{claim_pid}"

    reg = _run_registry(
        tmp_path,
        "register",
        "codex-a",
        "--wave",
        "w-codex-self",
        "--repo",
        str(repo),
        "--driver",
        "codex:auto",
        "--cwd",
        str(wt),
        "--issue",
        "42",
        live_pids=live,
        extra_env={"CODEX_THREAD_ID": "codex-thread-one", "CLAUDE_PID": reg_pid},
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr

    proc_root = _make_fake_proc_root(tmp_path, f"codex-self-{claim_pid}", server_pid=claim_pid, server_comm="codex")
    # Positive control: mismatched sibling thread surfaces first.
    _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=live,
        extra_env={"CODEX_THREAD_ID": "codex-thread-mismatch", "FLOW_CLAIM_PROC_ROOT": str(proc_root)},
    )
    _assert_both_rosters(
        tmp_path,
        wave="w-codex-self",
        live_pids=live,
        expect_claim=True,
        expect_live_roles=("codex-a",),
        pid=claim_pid,
        session="codex-thread-mismatch",
    )

    # Switch only thread ID to codex-thread-one -> suppressed.
    _unlock_worktree(repo, wt)
    claim = _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=live,
        extra_env={"CODEX_THREAD_ID": "codex-thread-one", "FLOW_CLAIM_PROC_ROOT": str(proc_root)},
    )
    assert f"FLOW_CLAIM_OWNER_PID={claim_pid}" in claim.stdout
    assert "FLOW_CLAIM_OWNER_SESSION=codex-thread-one" in claim.stdout
    _assert_both_rosters(
        tmp_path,
        wave="w-codex-self",
        live_pids=live,
        expect_claim=False,
        expect_live_roles=("codex-a",),
    )


@requires_git_tools
def test_codex_never_falls_back_to_pid_for_sessionless_claim_and_honors_legacy_session(tmp_path: Path) -> None:
    """Codex shared-server arm never suppresses a sessionless lock via PID, and matches `codex_legacy` session."""
    sub_a = tmp_path / "codex-nopid"
    repo_a, wt_a = _create_repo_and_worktree(sub_a)
    shared_pid = "77777"
    reg_a = _run_registry(
        sub_a,
        "register",
        "codex-a",
        "--wave",
        "w-codex-nopid",
        "--repo",
        str(repo_a),
        "--driver",
        "codex:auto",
        "--cwd",
        str(sub_a),
        live_pids=shared_pid,
        extra_env={"CODEX_THREAD_ID": "codex-thread-one", "CLAUDE_PID": shared_pid},
    )
    assert reg_a.returncode == 0, reg_a.stdout + reg_a.stderr
    _lock_worktree_raw(repo_a, wt_a, f"flow-claim issue=42 pid={shared_pid} session=- host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_a,
        wave="w-codex-nopid",
        live_pids=shared_pid,
        expect_claim=True,
        expect_live_roles=("codex-a",),
        issue="42",
        pid=shared_pid,
        session="-",
    )

    # `codex_legacy` (both CODEX_THREAD_ID and CLAUDE_CODE_SESSION_ID set, no --driver):
    # positive control with mismatched parent session surfaces, matching parent session suppresses.
    sub_b = tmp_path / "codex-legacy"
    repo_b, wt_b = _create_repo_and_worktree(sub_b)
    reg_b = _run_registry(
        sub_b,
        "register",
        "codex-leg",
        "--wave",
        "w-codex-leg",
        "--repo",
        str(repo_b),
        "--cwd",
        str(wt_b),
        "--issue",
        "42",
        live_pids="77777:88888",
        extra_env={
            "CODEX_THREAD_ID": "codex-thread-leg",
            "CLAUDE_CODE_SESSION_ID": "claude-parent-sess",
            "CLAUDE_PID": "77777",
        },
    )
    assert reg_b.returncode == 0, reg_b.stdout + reg_b.stderr
    _claim_with_real_script(
        sub_b,
        wt_b,
        issue="42",
        live_pids="77777:88888",
        extra_env={
            "CODEX_THREAD_ID": "codex-thread-other",
            "CLAUDE_CODE_SESSION_ID": "another-parent-sess",
            "CLAUDE_PID": "88888",
        },
    )
    _assert_both_rosters(
        sub_b,
        wave="w-codex-leg",
        live_pids="77777:88888",
        expect_claim=True,
        expect_live_roles=("codex-leg",),
        pid="88888",
        session="another-parent-sess",
    )
    _unlock_worktree(repo_b, wt_b)
    _claim_with_real_script(
        sub_b,
        wt_b,
        issue="42",
        live_pids="77777:88888",
        extra_env={
            "CODEX_THREAD_ID": "codex-thread-leg",
            "CLAUDE_CODE_SESSION_ID": "claude-parent-sess",
            "CLAUDE_PID": "88888",
        },
    )
    _assert_both_rosters(
        sub_b,
        wave="w-codex-leg",
        live_pids="77777:88888",
        expect_claim=False,
        expect_live_roles=("codex-leg",),
    )


@requires_git_tools
def test_dedicated_process_identity_and_dash_sentinel_safety(tmp_path: Path) -> None:
    """Dedicated-process behavior isolates session equality across different PIDs, preserves
    same-host PID fallback, enforces host equality, and rejects `session="-"` sentinel matches."""
    # Subcase A: Dedicated process matching session across DIFFERENT PIDs (4100 vs 4200) -> suppressed.
    sub_a = tmp_path / "ded-match-diff-pid"
    repo_a, wt_a = _create_repo_and_worktree(sub_a)
    reg_a = _run_registry(
        sub_a,
        "register",
        "claude-a",
        "--wave",
        "w-ded-a",
        "--repo",
        str(repo_a),
        "--socket",
        "uds:/tmp/ca.sock",
        "--cwd",
        str(wt_a),
        "--issue",
        "42",
        live_pids="4100:4200",
        extra_env={"CLAUDE_PID": "4100", "CLAUDE_CODE_SESSION_ID": "claude-s1"},
    )
    assert reg_a.returncode == 0, reg_a.stdout + reg_a.stderr
    _lock_worktree_raw(repo_a, wt_a, f"flow-claim issue=42 pid=4200 session=claude-other host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_a,
        wave="w-ded-a",
        live_pids="4100:4200",
        expect_claim=True,
        expect_live_roles=("claude-a",),
        pid="4200",
        session="claude-other",
    )
    _unlock_worktree(repo_a, wt_a)
    _lock_worktree_raw(repo_a, wt_a, f"flow-claim issue=42 pid=4200 session=claude-s1 host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_a,
        wave="w-ded-a",
        live_pids="4100:4200",
        expect_claim=False,
        expect_live_roles=("claude-a",),
    )

    # Subcase B: Dedicated process PID fallback when lock omits session (same host) -> suppressed.
    sub_b = tmp_path / "ded-pid-fallback"
    repo_b, wt_b = _create_repo_and_worktree(sub_b)
    reg_b = _run_registry(
        sub_b,
        "register",
        "claude-b",
        "--wave",
        "w-ded-b",
        "--repo",
        str(repo_b),
        "--socket",
        "uds:/tmp/cb.sock",
        "--cwd",
        str(wt_b),
        "--issue",
        "42",
        live_pids="4100:4200",
        extra_env={"CLAUDE_PID": "4100", "CLAUDE_CODE_SESSION_ID": "claude-s1"},
    )
    assert reg_b.returncode == 0, reg_b.stdout + reg_b.stderr
    _lock_worktree_raw(repo_b, wt_b, f"flow-claim issue=42 pid=4200 host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_b,
        wave="w-ded-b",
        live_pids="4100:4200",
        expect_claim=True,
        expect_live_roles=("claude-b",),
        pid="4200",
        session="",
    )
    _unlock_worktree(repo_b, wt_b)
    _lock_worktree_raw(repo_b, wt_b, f"flow-claim issue=42 pid=4100 host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_b,
        wave="w-ded-b",
        live_pids="4100:4200",
        expect_claim=False,
        expect_live_roles=("claude-b",),
    )

    # Subcase C: Dedicated process where both sides have DIFFERENT real sessions on same PID -> surfaced.
    sub_c = tmp_path / "ded-diff-sess"
    repo_c, wt_c = _create_repo_and_worktree(sub_c)
    reg_c = _run_registry(
        sub_c,
        "register",
        "claude-c",
        "--wave",
        "w-ded-c",
        "--repo",
        str(repo_c),
        "--socket",
        "uds:/tmp/cc.sock",
        "--cwd",
        str(sub_c),
        live_pids="4100",
        extra_env={"CLAUDE_PID": "4100", "CLAUDE_CODE_SESSION_ID": "claude-s1"},
    )
    assert reg_c.returncode == 0, reg_c.stdout + reg_c.stderr
    _lock_worktree_raw(repo_c, wt_c, f"flow-claim issue=42 pid=4100 session=claude-s2 host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_c,
        wave="w-ded-c",
        live_pids="4100",
        expect_claim=True,
        expect_live_roles=("claude-c",),
        issue="42",
        pid="4100",
        session="claude-s2",
    )

    # Subcase D (Case 4c): Sentinel `session="-"` on role pid=4100 MUST NOT suppress unrelated `session=-` pid=4200.
    sub_d = tmp_path / "ded-dash-sentinel"
    repo_d, wt_d = _create_repo_and_worktree(sub_d)
    reg_d = _run_registry(
        sub_d,
        "register",
        "plain-d",
        "--wave",
        "w-ded-d",
        "--repo",
        str(repo_d),
        "--socket",
        "uds:/tmp/pd.sock",
        "--cwd",
        str(sub_d),
        live_pids="4100:4200",
        extra_env={"CLAUDE_PID": "4100"},
    )
    assert reg_d.returncode == 0, reg_d.stdout + reg_d.stderr
    _lock_worktree_raw(repo_d, wt_d, f"flow-claim issue=42 pid=4200 session=- host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_d,
        wave="w-ded-d",
        live_pids="4100:4200",
        expect_claim=True,
        expect_live_roles=("plain-d",),
        issue="42",
        pid="4200",
        session="-",
    )

    # Subcase E: Direct host-equality check on `claim_accounted_for_by_entry` PID fallback.
    src = REGISTRY.read_text(encoding="utf-8")
    match = re.search(r"(claim_accounted_for_by_entry\(\) \{.*?\n\})", src, re.DOTALL)
    assert match is not None, "claim_accounted_for_by_entry not found in flow-wave-registry.sh"
    fn_def = match.group(1)
    same_host = subprocess.run(
        ["bash", "-c", f'{fn_def}\nclaim_accounted_for_by_entry 4100 - host-a 4100 - host-a "" "" 0'],
        check=False,
    )
    diff_host = subprocess.run(
        ["bash", "-c", f'{fn_def}\nclaim_accounted_for_by_entry 4100 - host-a 4100 - host-b "" "" 0'],
        check=False,
    )
    assert same_host.returncode == 0
    assert diff_host.returncode == 1


@requires_git_tools
def test_legacy_agy_entry_without_agy_conversation_field_requires_session_match(tmp_path: Path) -> None:
    """An older AGY registry record carrying only `session=agy:*` (no `agy_conversation` field)
    surfaces a sibling AGY lock on the same PID AND recovers identity to suppress its own lock on a different PID."""
    repo, wt = _create_repo_and_worktree(tmp_path)
    shared_pid = "55555"
    other_pid = "66666"
    live = f"{shared_pid}:{other_pid}"
    reg_dir = tmp_path / "reg"
    reg_dir.mkdir(parents=True, exist_ok=True)
    (reg_dir / "registry.json").write_text(
        json.dumps(
            {
                "w-legacy-agy": {
                    "roles": {
                        "worker-a": {
                            "socket": "agy:legacy-one",
                            "pid": shared_pid,
                            "session": "agy:legacy-one",
                            "host": HOST,
                            "repo": str(repo),
                            "cwd": str(tmp_path),
                            "ts": int(NOW),
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    # Sibling on same PID -> surfaced.
    _lock_worktree_raw(repo, wt, f"flow-claim issue=42 pid={shared_pid} session=agy:legacy-two host={HOST} ts={NOW}")
    _assert_both_rosters(
        tmp_path,
        wave="w-legacy-agy",
        live_pids=live,
        expect_claim=True,
        expect_live_roles=("worker-a",),
        issue="42",
        pid=shared_pid,
        session="agy:legacy-two",
    )
    # Own session on DIFFERENT PID -> recovered from `session=agy:legacy-one` and suppressed.
    _unlock_worktree(repo, wt)
    _lock_worktree_raw(repo, wt, f"flow-claim issue=42 pid={other_pid} session=agy:legacy-one host={HOST} ts={NOW}")
    _assert_both_rosters(
        tmp_path,
        wave="w-legacy-agy",
        live_pids=live,
        expect_claim=False,
        expect_live_roles=("worker-a",),
    )


@requires_git_tools
def test_absent_registry_and_returning_released_role_lanes(tmp_path: Path) -> None:
    """Project-state (absent registry with --repo) and returning-role (release -> re-register new AGY conv)
    lanes both preserve unregistered AGY claim visibility."""
    # Subcase A: Absent registry (no roles registered at all) with explicit --repo surfaces live claim.
    sub_a = tmp_path / "absent-reg"
    repo_a, wt_a = _create_repo_and_worktree(sub_a)
    proc_a = _make_fake_proc_root(sub_a, "agy-absent", server_pid="55555", server_comm="agy")
    _claim_with_real_script(
        sub_a,
        wt_a,
        issue="42",
        live_pids="55555",
        extra_env={"ANTIGRAVITY_CONVERSATION_ID": "lone-agy", "FLOW_CLAIM_PROC_ROOT": str(proc_a)},
    )
    _assert_both_rosters(
        sub_a,
        wave="w-empty",
        live_pids="55555",
        expect_claim=True,
        pid="55555",
        session="agy:lone-agy",
        extra_list_args=("--repo", str(repo_a)),
    )

    # Subcase B: Release worker-a (agy:old-conv) and re-register as agy:new-conv on same PID ->
    # old-conv's live lock MUST surface (released identity cannot continue suppressing it).
    sub_b = tmp_path / "returning-role"
    repo_b, wt_b = _create_repo_and_worktree(sub_b)
    shared_pid = "55555"
    old_env = {"ANTIGRAVITY_CONVERSATION_ID": "old-conv", "FLOW_WAVE_AGY_ANCESTOR_PID": shared_pid}
    new_env = {"ANTIGRAVITY_CONVERSATION_ID": "new-conv", "FLOW_WAVE_AGY_ANCESTOR_PID": shared_pid}
    assert (
        _run_registry(
            sub_b, "register", "worker-a", "--wave", "w-ret", "--repo", str(repo_b), "--driver", "agy",
            "--cwd", str(sub_b), live_pids=shared_pid, extra_env=old_env,
        ).returncode
        == 0
    )
    proc_b = _make_fake_proc_root(sub_b, "agy-ret", server_pid=shared_pid, server_comm="agy")
    _claim_with_real_script(
        sub_b,
        wt_b,
        issue="42",
        live_pids=shared_pid,
        extra_env={"ANTIGRAVITY_CONVERSATION_ID": "old-conv", "FLOW_CLAIM_PROC_ROOT": str(proc_b)},
    )
    _assert_both_rosters(sub_b, wave="w-ret", live_pids=shared_pid, expect_claim=False, expect_live_roles=("worker-a",))

    rel_proc = _run_registry(
        sub_b, "release", "worker-a", "--wave", "w-ret", live_pids=shared_pid, extra_env=old_env
    )
    assert rel_proc.returncode == 0, rel_proc.stdout + rel_proc.stderr
    assert (
        _run_registry(
            sub_b, "register", "worker-a", "--wave", "w-ret", "--repo", str(repo_b), "--driver", "agy",
            "--cwd", str(sub_b), live_pids=shared_pid, extra_env=new_env,
        ).returncode
        == 0
    )
    _assert_both_rosters(
        sub_b,
        wave="w-ret",
        live_pids=shared_pid,
        expect_claim=True,
        expect_live_roles=("worker-a",),
        pid=shared_pid,
        session="agy:old-conv",
    )


@requires_git_tools
@pytest.mark.parametrize(
    ("run_location", "ci_val"),
    [("root", None), ("external", "true")],
    ids=["from-cpp-root-ci-unset", "from-external-dir-ci-true"],
)
def test_codex_bundled_mirror_and_run_location_ci_variants(
    tmp_path: Path, run_location: str, ci_val: str | None
) -> None:
    """Freshly generated Codex bundle (`flow-register/scripts/flow-wave-registry.sh`)
    matches its `SHA256SUMS` manifest and executes the shared-PID AGY rule from both
    CPP root and an external directory with CI unset and CI=true (without mutating ROOT)."""
    spec = importlib.util.spec_from_file_location("cpp_codex_sync_2163", CODEX_SYNC)
    assert spec is not None and spec.loader is not None
    sync = importlib.util.module_from_spec(spec)
    sys.modules["cpp_codex_sync_2163"] = sync
    spec.loader.exec_module(sync)
    files = sync.generate_skill(
        ROOT / ".claude" / "commands" / "flow" / "register.md",
        "flow",
        sync.generated_names(sync.FAMILIES),
    )
    bundle_dir = tmp_path / "generated-flow-register"
    for rel_name, content in files.items():
        dest = bundle_dir / rel_name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            dest.write_bytes(content)
        else:
            dest.write_text(content, encoding="utf-8")
    bundled = bundle_dir / "scripts" / "flow-wave-registry.sh"
    manifest = bundle_dir / "scripts" / "SHA256SUMS"
    assert bundled.is_file() and manifest.is_file()
    bundled.chmod(0o755)
    digest = hashlib.sha256(bundled.read_bytes()).hexdigest()
    assert f"{digest}  flow-wave-registry.sh" in manifest.read_text(encoding="utf-8")

    repo, wt = _create_repo_and_worktree(tmp_path)
    shared_pid = "55555"
    cwd = ROOT if run_location == "root" else tmp_path
    ci_env: dict[str, str | None] = {"CI": ci_val}

    reg = _run_registry(
        tmp_path,
        "register",
        "worker-a",
        "--wave",
        "w-bundle",
        "--repo",
        str(repo),
        "--driver",
        "agy",
        "--cwd",
        str(tmp_path),
        live_pids=shared_pid,
        extra_env={
            **ci_env,
            "ANTIGRAVITY_CONVERSATION_ID": "sibling-one",
            "FLOW_WAVE_AGY_ANCESTOR_PID": shared_pid,
        },
        script=bundled,
        cwd=cwd,
    )
    assert reg.returncode == 0, reg.stdout + reg.stderr
    proc_root = _make_fake_proc_root(tmp_path, "agy-bundle", server_pid=shared_pid, server_comm="agy")
    _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=shared_pid,
        extra_env={"ANTIGRAVITY_CONVERSATION_ID": "sibling-two", "FLOW_CLAIM_PROC_ROOT": str(proc_root)},
    )
    _assert_both_rosters(
        tmp_path,
        wave="w-bundle",
        live_pids=shared_pid,
        expect_claim=True,
        expect_live_roles=("worker-a",),
        pid=shared_pid,
        session="agy:sibling-two",
        extra_env=ci_env,
        script=bundled,
        cwd=cwd,
    )
