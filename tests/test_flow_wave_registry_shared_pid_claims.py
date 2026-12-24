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
   same-host PID fallback when either side omits a session (``""`` or ``"-"``).
   Literal ``"-"`` never matches as a session ID.

Safety invariant: every test isolates ``HOME``, ``XDG_RUNTIME_DIR``,
``FLOW_WAVE_REGISTRY_DIR``, ``FLOW_WAVE_MAILBOX_DIR``, ``FLOW_WAVE_SOCK_DIR``,
``FLOW_WAVE_HOST``, and ``FLOW_CLAIM_*`` under ``tmp_path`` so the live wave
registry namespace is never touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from lib.disposable_git import init_disposable_repository, isolated_git_environment

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "scripts" / "flow-wave-registry.sh"
CLAIM_SCRIPT = ROOT / "scripts" / "flow-worktree-claim.sh"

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
) -> subprocess.CompletedProcess[str]:
    env = _clean_env(tmp_path, {**(extra_env or {}), "FLOW_WAVE_LIVE_PIDS": live_pids})
    return subprocess.run(
        ["bash", str(REGISTRY), *args],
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
    # Field 2 is (comm), field 3 is state, field 4 is ppid, field 22 is starttime.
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
    issue: str = "42",
    pid: str | None = None,
    session: str | None = None,
    branch: str = "issue-42-demo",
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    """Run both human and `--json` rosters and assert consistent claim visibility plus zero scan skips."""
    human = _run_registry(tmp_path, "list", "--wave", wave, live_pids=live_pids)
    assert human.returncode == 0, human.stdout + human.stderr
    assert "FLOW_WAVE_CLAIM_SCAN_SKIPPED=0" in human.stdout, human.stdout

    as_json = _run_registry(tmp_path, "list", "--wave", wave, "--json", live_pids=live_pids)
    assert as_json.returncode == 0, as_json.stdout + as_json.stderr
    assert "FLOW_WAVE_CLAIM_SCAN_SKIPPED=0" in as_json.stdout, as_json.stdout
    payload = _json_payload(as_json)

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

    # Step 1: Register AGY worker-a with real absolute --repo, session agy:sibling-one, live PID P.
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
        issue="42",
        pid=shared_pid,
        session="agy:sibling-two",
    )


@requires_git_tools
@pytest.mark.parametrize("claim_pid", ["55555", "66666"], ids=["same-pid", "different-pid"])
def test_agy_exact_match_suppresses_own_claim(tmp_path: Path, claim_pid: str) -> None:
    """Registered AGY conversation accounts for its own worktree lock on both same and different PIDs."""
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
    _assert_both_rosters(tmp_path, wave="w-agy-self", live_pids=live, expect_claim=False)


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
        issue="42",
        pid=shared_pid,
        session="agy:sibling-two",
    )
    assert "WARNING" in human.stdout
    assert "both claim issue #42" in human.stdout


@requires_git_tools
def test_agy_and_non_agy_sharing_pid_do_not_hide_each_other(tmp_path: Path) -> None:
    """Shared PID across AGY and non-AGY identities never suppresses either side's live claim."""
    # Subcase A: AGY registered role vs non-AGY sessionless lock on same PID.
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
        issue="42",
        pid=shared_pid,
        session="",
    )

    # Subcase B: Non-AGY registered role (no session) vs AGY sibling lock on same PID.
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
        issue="42",
        pid=shared_pid,
        session="codex-thread-two",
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
    claim = _claim_with_real_script(
        tmp_path,
        wt,
        issue="42",
        live_pids=live,
        extra_env={
            "CODEX_THREAD_ID": "codex-thread-one",
            "FLOW_CLAIM_PROC_ROOT": str(proc_root),
        },
    )
    assert f"FLOW_CLAIM_OWNER_PID={claim_pid}" in claim.stdout
    assert "FLOW_CLAIM_OWNER_SESSION=codex-thread-one" in claim.stdout
    _assert_both_rosters(tmp_path, wave="w-codex-self", live_pids=live, expect_claim=False)


@requires_git_tools
def test_codex_never_falls_back_to_pid_for_sessionless_claim_and_honors_legacy_session(tmp_path: Path) -> None:
    """Codex shared-server arm never suppresses a sessionless lock via PID, and matches `codex_legacy` session."""
    # Subcase A: Codex role + sessionless lock on same PID -> MUST surface (no PID fallback).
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
        issue="42",
        pid=shared_pid,
        session="-",
    )

    # Subcase B: `codex_legacy` (both CODEX_THREAD_ID and CLAUDE_CODE_SESSION_ID set, no --driver)
    # matches a real claim written under the same env where CLAUDE_CODE_SESSION_ID wins.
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
            "CODEX_THREAD_ID": "codex-thread-leg",
            "CLAUDE_CODE_SESSION_ID": "claude-parent-sess",
            "CLAUDE_PID": "88888",
        },
    )
    _assert_both_rosters(sub_b, wave="w-codex-leg", live_pids="77777:88888", expect_claim=False)


@requires_git_tools
def test_dedicated_process_identity_and_dash_sentinel_safety(tmp_path: Path) -> None:
    """Dedicated-process behavior is preserved and `session="-"` sentinel never hides unrelated claims (Case 4c)."""
    # Subcase A: Dedicated process with matching session -> suppressed.
    sub_a = tmp_path / "ded-match"
    repo_a, wt_a = _create_repo_and_worktree(sub_a)
    _run_registry(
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
        live_pids="4100",
        extra_env={"CLAUDE_PID": "4100", "CLAUDE_CODE_SESSION_ID": "claude-s1"},
    )
    _lock_worktree_raw(repo_a, wt_a, f"flow-claim issue=42 pid=4100 session=claude-s1 host={HOST} ts={NOW}")
    _assert_both_rosters(sub_a, wave="w-ded-a", live_pids="4100", expect_claim=False)

    # Subcase B: Dedicated process PID fallback when lock omits session (same host) -> suppressed.
    sub_b = tmp_path / "ded-pid-fallback"
    repo_b, wt_b = _create_repo_and_worktree(sub_b)
    _run_registry(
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
        live_pids="4100",
        extra_env={"CLAUDE_PID": "4100", "CLAUDE_CODE_SESSION_ID": "claude-s1"},
    )
    _lock_worktree_raw(repo_b, wt_b, f"flow-claim issue=42 pid=4100 host={HOST} ts={NOW}")
    _assert_both_rosters(sub_b, wave="w-ded-b", live_pids="4100", expect_claim=False)

    # Subcase C: Dedicated process where both sides have DIFFERENT real sessions on same PID -> surfaced.
    sub_c = tmp_path / "ded-diff-sess"
    repo_c, wt_c = _create_repo_and_worktree(sub_c)
    _run_registry(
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
    _lock_worktree_raw(repo_c, wt_c, f"flow-claim issue=42 pid=4100 session=claude-s2 host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_c,
        wave="w-ded-c",
        live_pids="4100",
        expect_claim=True,
        issue="42",
        pid="4100",
        session="claude-s2",
    )

    # Subcase D (Case 4c): Sentinel `session="-"` on role pid=4100 MUST NOT suppress unrelated `session=-` pid=4200.
    sub_d = tmp_path / "ded-dash-sentinel"
    repo_d, wt_d = _create_repo_and_worktree(sub_d)
    _run_registry(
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
    _lock_worktree_raw(repo_d, wt_d, f"flow-claim issue=42 pid=4200 session=- host={HOST} ts={NOW}")
    _assert_both_rosters(
        sub_d,
        wave="w-ded-d",
        live_pids="4100:4200",
        expect_claim=True,
        issue="42",
        pid="4200",
        session="-",
    )


@requires_git_tools
def test_legacy_agy_entry_without_agy_conversation_field_requires_session_match(tmp_path: Path) -> None:
    """An older AGY registry record carrying only `session=agy:*` (no `agy_conversation` field)
    still enforces session equality and never suppresses a sibling AGY lock via PID."""
    repo, wt = _create_repo_and_worktree(tmp_path)
    shared_pid = "55555"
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
    _lock_worktree_raw(repo, wt, f"flow-claim issue=42 pid={shared_pid} session=agy:legacy-two host={HOST} ts={NOW}")
    _assert_both_rosters(
        tmp_path,
        wave="w-legacy-agy",
        live_pids=shared_pid,
        expect_claim=True,
        issue="42",
        pid=shared_pid,
        session="agy:legacy-two",
    )
