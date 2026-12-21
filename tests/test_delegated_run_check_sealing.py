"""Focused regression and negative-control tests for PR A of #2138:
delegated-run-check.sh sealing, generation-scoped Codex snapshot binding,
streaming stderr/stdout verification, and transactional rollback."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from lib.disposable_git import init_disposable_repository, isolated_git_environment

ROOT = Path(__file__).resolve().parents[1]
RUN_CHECK = ROOT / "scripts" / "delegated-run-check.sh"
CODEX_STREAM_FIXTURE = ROOT / "tests" / "fixtures" / "delegated_runs" / "codex-complete.jsonl"

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("bash") is None,
    reason="git and bash required for delegated helper sealing tests",
)


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        env=env,
        text=True,
        timeout=60,
    ).strip()


def _make_checkout(
    base: Path,
    *,
    home: Path,
    enrolled: bool = True,
    session_id: str = "11111111-2222-4333-8444-555555555555",
) -> tuple[Path, Path, dict[str, str]]:
    env = isolated_git_environment()
    env["HOME"] = str(home)
    env["CLAUDE_CODE_SESSION_ID"] = session_id
    checkout = base / "repo"
    checkout.mkdir(parents=True, exist_ok=True)
    init_disposable_repository(checkout, environment=env)
    if enrolled:
        (checkout / "docs" / "measurements" / "counter-model").mkdir(parents=True, exist_ok=True)
        (checkout / "docs" / "measurements" / "counter-model" / ".keep").write_text("", encoding="utf-8")
    (checkout / "README.md").write_text("demo\n", encoding="utf-8")
    _git(checkout, env, "add", "-A")
    _git(checkout, env, "commit", "-m", "initial")
    git_dir = Path(os.path.realpath(_git(checkout, env, "rev-parse", "--absolute-git-dir")))
    return checkout, git_dir, env


def _state_dir(home: Path, git_dir: Path, lane: str, issue: str, session_id: str) -> Path:
    key = hashlib.sha256(f"{os.path.realpath(git_dir)}\0{session_id}".encode()).hexdigest()[:16]
    return home / ".cache" / "cpp-delegated-auto" / f"{lane}-issue-{issue}-{key}"


def _valid_stream_bytes(marker: str = "ok") -> bytes:
    lines = CODEX_STREAM_FIXTURE.read_text(encoding="utf-8").splitlines()
    obj = json.loads(lines[-1])
    obj["marker"] = marker
    lines[-1] = json.dumps(obj)
    return ("\n".join(lines) + "\n").encode("utf-8")


def test_sealing_crossed_stderr_refused_in_both_directions_and_phase_mismatch(tmp_path: Path) -> None:
    """Pass-10 MEDIUM 3: driver-managed captures in sealing mode verify stderr sibling,
    worktree/state ownership, and initial/retry snapshot identity BEFORE assessing stderr."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    session_id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    checkout_a, git_dir_a, env = _make_checkout(tmp_path / "a", home=home, session_id=session_id)
    checkout_b, git_dir_b, _env_b = _make_checkout(tmp_path / "b", home=home, session_id=session_id)

    # --- 1) Codex <git_dir> generation-stamped snapshots ---
    gen_a = "1111111111111111"
    gen_b = "2222222222222222"
    snap_a = git_dir_a / f"delegated-step4-exec-{gen_a}.jsonl"
    snap_a_err = git_dir_a / f"delegated-step4-exec-{gen_a}.jsonl.stderr"
    snap_b = git_dir_b / f"delegated-step4-exec-{gen_b}.jsonl"
    snap_b_err = git_dir_b / f"delegated-step4-exec-{gen_b}.jsonl.stderr"
    snap_a.write_bytes(_valid_stream_bytes("codex-a"))
    snap_a_err.write_text("[API Error: real-failure-in-A]\n", encoding="utf-8")
    snap_b.write_bytes(_valid_stream_bytes("codex-b"))
    snap_b_err.write_text("", encoding="utf-8")

    # Direction 1: A's stdout + B's clean stderr -> MUST refuse (seal-failed), NOT seal!
    r_clean_b = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(snap_a),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(snap_b_err),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout_a,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_clean_b.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_clean_b.stdout
    state_a = _state_dir(home, git_dir_a, "codex", "2138", session_id)
    assert not (state_a / "latest-exec.jsonl").exists()

    # Direction 2: B's stdout + A's fatal stderr -> MUST refuse with seal-failed WITHOUT
    # falsely diagnosing B with api-error!
    r_fatal_a = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(snap_b),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(snap_a_err),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout_b,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_fatal_a.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_fatal_a.stdout
    assert "DELEGATED_RUN_SIGNAL: api-error" not in r_fatal_a.stdout

    # Direction 3: initial snapshot passed to --seal-state retry -> MUST refuse (seal-failed)!
    snap_a_err.write_text("", encoding="utf-8")
    r_phase = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(snap_a),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(snap_a_err),
            "--seal-state",
            "retry",
            "--issue",
            "2138",
        ],
        cwd=checkout_a,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_phase.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_phase.stdout
    assert "does not match --seal-state retry" in r_phase.stdout

    # Direction 4: driver-managed snapshot in sealing mode without --stderr -> MUST refuse!
    r_missing_err = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(snap_a),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout_a,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_missing_err.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_missing_err.stdout

    # Direction 5: empty stdout in A + fatal stderr in B -> seal-failed, NOT api-error from B!
    empty_a = git_dir_a / f"delegated-retry-exec-{gen_a}.jsonl"
    empty_a.write_bytes(b"")
    snap_b_retry_err = git_dir_b / f"delegated-retry-exec-{gen_b}.jsonl.stderr"
    snap_b_retry_err.write_text("[API Error: belongs-to-B]\n", encoding="utf-8")
    r_empty_cross = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(empty_a),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(snap_b_retry_err),
            "--seal-state",
            "retry",
            "--issue",
            "2138",
        ],
        cwd=checkout_a,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_empty_cross.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_empty_cross.stdout
    assert "DELEGATED_RUN_SIGNAL: api-error" not in r_empty_cross.stdout

    # Positive control: A's matching pair seals cleanly!
    r_ok = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(snap_a),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(snap_a_err),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout_a,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    assert (state_a / "latest-exec.jsonl").read_bytes() == _valid_stream_bytes("codex-a")

    # --- 2) Gemma/Qwen private state-dir crossed stderr with --worktree ---
    g_state_a = _state_dir(home, git_dir_a, "gemma", "2138", session_id)
    g_state_b = _state_dir(home, git_dir_b, "gemma", "2138", session_id)
    g_state_a.mkdir(parents=True, mode=0o700)
    g_state_b.mkdir(parents=True, mode=0o700)
    g_out_a = g_state_a / "active-exec.jsonl"
    g_err_a = g_state_a / "active-exec.jsonl.stderr"
    g_out_b = g_state_b / "active-exec.jsonl"
    g_err_b = g_state_b / "active-exec.jsonl.stderr"
    g_out_a.write_bytes(_valid_stream_bytes("gemma-a"))
    g_err_a.write_text("[API Error: gemma-A-fault]\n", encoding="utf-8")
    g_out_b.write_bytes(_valid_stream_bytes("gemma-b"))
    g_err_b.write_text("", encoding="utf-8")

    # A stdout + B clean stderr -> refused
    r_g1 = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(g_out_a),
            "0",
            "--lane",
            "gemma",
            "--expect-tools",
            "--stderr",
            str(g_err_b),
            "--worktree",
            str(checkout_a),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout_b,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_g1.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_g1.stdout
    assert not (g_state_a / "latest-exec.jsonl").exists()

    # B stdout + A fatal stderr -> refused without falsely condemning B as api-error
    r_g2 = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(g_out_b),
            "0",
            "--lane",
            "gemma",
            "--expect-tools",
            "--stderr",
            str(g_err_a),
            "--worktree",
            str(checkout_b),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout_a,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_g2.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_g2.stdout
    assert "DELEGATED_RUN_SIGNAL: api-error" not in r_g2.stdout

    # Legacy non-sealing caller remains flexible with independent stderr path.
    r_legacy = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(g_out_b),
            "0",
            "--lane",
            "gemma",
            "--expect-tools",
            "--stderr",
            str(g_err_b),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_legacy.returncode == 0, r_legacy.stdout + r_legacy.stderr


def test_seal_state_rollback_witnesses_fault_and_positive_control(tmp_path: Path) -> None:
    """Pass-10 MEDIUM 5: rollback fault tests assert the injected replacement target was
    actually reached, assert seal-failed from the helper output, and include a matching
    successful positive control through the identical execution path."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    session_id = "22222222-3333-4444-8555-666666666666"
    checkout, git_dir, env = _make_checkout(tmp_path / "wt", home=home, session_id=session_id)

    stream_ok = tmp_path / "good.jsonl"
    stream_ok.write_bytes(_valid_stream_bytes("initial"))
    stderr_ok = Path(f"{stream_ok}.stderr")
    stderr_ok.write_text("", encoding="utf-8")

    r1 = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(stream_ok),
            "0",
            "--lane",
            "qwen",
            "--expect-tools",
            "--stderr",
            str(stderr_ok),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r1.returncode == 0, r1.stdout + r1.stderr

    state = _state_dir(home, git_dir, "qwen", "2138", session_id)
    (state / "review-tally").write_text("1 1 2 0 0\n", encoding="utf-8")
    prior_exec = (state / "latest-exec.jsonl").read_bytes()
    prior_tally = (state / "review-tally").read_text(encoding="utf-8")
    prior_run_id = (state / "run-id").read_text(encoding="utf-8")

    stream_new = tmp_path / "second.jsonl"
    stream_new.write_bytes(_valid_stream_bytes("second"))
    Path(f"{stream_new}.stderr").write_text("", encoding="utf-8")

    script_text = RUN_CHECK.read_text(encoding="utf-8")
    py_match = re.search(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF", script_text, re.DOTALL)
    assert py_match is not None
    py_body = py_match.group(1)

    def _run_embedded_py(fail_target: str | None) -> tuple[str, list[str]]:
        real_replace = os.replace
        triggered: list[str] = []

        def flaky_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
            if (
                fail_target is not None
                and Path(dst).name == fail_target
                and Path(src).name.startswith(".")
                and ".tmp-" in Path(src).name
            ):
                triggered.append(fail_target)
                raise OSError(f"simulated ENOSPC publishing {fail_target}")
            real_replace(src, dst)

        old_argv = sys.argv
        old_env = os.environ.copy()
        buf = io.StringIO()
        try:
            sys.argv = [
                "delegated-run-check",
                str(stream_new),
                "0",
                "1",
                "initial",
                "qwen",
                "2138",
                f"{stream_new}.stderr",
            ]
            os.environ.update(env)
            orig_cwd = os.getcwd()
            os.chdir(checkout)
            ns: dict[str, object] = {}
            old_replace = os.replace
            os.replace = flaky_replace  # type: ignore[assignment]
            try:
                with contextlib.redirect_stdout(buf):
                    exec(compile(py_body, str(RUN_CHECK), "exec"), ns, ns)
            finally:
                os.replace = old_replace
                os.chdir(orig_cwd)
        finally:
            sys.argv = old_argv
            os.environ.clear()
            os.environ.update(old_env)
        return buf.getvalue(), triggered

    for fail_target in ("review-tally", "run-id"):
        out, triggered = _run_embedded_py(fail_target)
        assert triggered == [fail_target], f"fault never reached {fail_target}; out={out!r}"
        assert "SIGNALS=" in out and "seal-failed" in out, out
        assert "SEALED_SHA256=\n" in out, out
        assert (state / "latest-exec.jsonl").read_bytes() == prior_exec
        assert (state / "review-tally").read_text(encoding="utf-8") == prior_tally
        assert (state / "run-id").read_text(encoding="utf-8") == prior_run_id

    # Matching positive control through the exact same execution path succeeds and updates state.
    ok_out, ok_triggered = _run_embedded_py(None)
    assert ok_triggered == []
    assert "SIGNALS=\n" in ok_out, ok_out
    expected_sha = hashlib.sha256(stream_new.read_bytes()).hexdigest()
    assert f"SEALED_SHA256={expected_sha}\n" in ok_out, ok_out
    assert (state / "latest-exec.jsonl").read_bytes() == stream_new.read_bytes()
    assert (state / "review-tally").read_text(encoding="utf-8") == "0 0 0 0 0\n"
    assert (state / "run-id").read_text(encoding="utf-8") != prior_run_id


def test_stdout_cr_progress_unicode_separators_umask_and_empty_flags(tmp_path: Path) -> None:
    """Verify bare CR progress before [API Error], U+2028/U+2029 inside JSONL,
    permissive umask creating 0700 .cache, and exit-2 empty option values."""
    valid_bytes = CODEX_STREAM_FIXTURE.read_bytes()
    cr_stream = tmp_path / "cr-error.jsonl"
    cr_stream.write_bytes(valid_bytes + b"progress 90%\r[API Error: timeout]\n")
    r_cr = subprocess.run(
        ["bash", str(RUN_CHECK), str(cr_stream), "0", "--lane", "codex", "--expect-tools"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_cr.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: api-error" in r_cr.stdout

    uni_stream = tmp_path / "uni.jsonl"
    uni_lines = valid_bytes.decode("utf-8").splitlines()
    obj = json.loads(uni_lines[-1])
    obj["note"] = "line1\u2028line2\u2029line3"
    uni_lines[-1] = json.dumps(obj, ensure_ascii=False)
    uni_stream.write_text("\n".join(uni_lines) + "\n", encoding="utf-8")
    r_uni = subprocess.run(
        ["bash", str(RUN_CHECK), str(uni_stream), "0", "--lane", "codex", "--expect-tools"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_uni.returncode == 0, r_uni.stdout + r_uni.stderr
    assert "DELEGATED_RUN_UNPARSED: 0" in r_uni.stdout

    for bad in (["--stderr", ""], ["--stderr="], ["--worktree", ""], ["--worktree="], ["--seal-state="], ["--issue="]):
        r_bad = subprocess.run(
            ["bash", str(RUN_CHECK), str(uni_stream), "0", *bad],
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_bad.returncode == 2, f"{bad}: {r_bad.stdout + r_bad.stderr}"

    # Permissive umask 0000 still creates absent ~/.cache at 0700.
    home = tmp_path / "fresh-home"
    home.mkdir(mode=0o700)
    checkout, _git_dir, env = _make_checkout(tmp_path / "umask-wt", home=home)
    err_f = Path(f"{uni_stream}.stderr")
    err_f.write_text("", encoding="utf-8")
    r_umask = subprocess.run(
        [
            "bash",
            "-c",
            f'umask 0000 && bash "{RUN_CHECK}" "{uni_stream}" 0 --lane qwen --expect-tools '
            f'--stderr "{err_f}" --seal-state initial --issue 2138',
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_umask.returncode == 0, r_umask.stdout + r_umask.stderr
    cache_mode = stat.S_IMODE(os.lstat(home / ".cache").st_mode)
    assert cache_mode == 0o700, oct(cache_mode)


def test_codex_snapshot_rejected_under_wrong_lane_and_fifo_never_blocks(tmp_path: Path) -> None:
    """Pass-1 HIGH 3 & HIGH 4: reserved Codex snapshot names fail closed regardless of --lane
    (both normal and empty stdout), and a FIFO supplied as --stderr fails without blocking."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    session_id = "44444444-5555-4666-8777-888888888888"
    checkout_a, git_dir_a, env = _make_checkout(tmp_path / "a", home=home, session_id=session_id)
    checkout_b, _git_dir_b, _env_b = _make_checkout(tmp_path / "b", home=home, session_id=session_id)

    # 1) Crossed-lane: Codex snapshot from A passed with --lane qwen --worktree B (no --stderr).
    gen_lane = "3333333333333333"
    snap_a = git_dir_a / f"delegated-step4-exec-{gen_lane}.jsonl"
    snap_a.write_bytes(_valid_stream_bytes("from-codex-a"))
    r_lane = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(snap_a),
            "0",
            "--lane",
            "qwen",
            "--expect-tools",
            "--worktree",
            str(checkout_b),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout_b,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert r_lane.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_lane.stdout
    assert "cannot be sealed under lane qwen" in r_lane.stdout

    # Same crossed-lane refusal on empty stdout path with paired Codex stderr.
    empty_snap = git_dir_a / f"delegated-retry-exec-{gen_lane}.jsonl"
    empty_snap.write_bytes(b"")
    empty_err = git_dir_a / f"delegated-retry-exec-{gen_lane}.jsonl.stderr"
    empty_err.write_text("[API Error: should-not-attribute]\n", encoding="utf-8")
    r_lane_empty = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(empty_snap),
            "0",
            "--lane",
            "qwen",
            "--expect-tools",
            "--stderr",
            str(empty_err),
            "--worktree",
            str(checkout_b),
            "--seal-state",
            "retry",
            "--issue",
            "2138",
        ],
        cwd=checkout_b,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert r_lane_empty.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_lane_empty.stdout
    assert "DELEGATED_RUN_SIGNAL: api-error" not in r_lane_empty.stdout

    # 2) FIFO supplied as --stderr in BOTH normal-stdout and empty-stdout paths exits promptly without hanging.
    fifo_err = tmp_path / "named.stderr"
    os.mkfifo(fifo_err, 0o600)
    normal_out = tmp_path / "normal.jsonl"
    normal_out.write_bytes(_valid_stream_bytes("fifo-normal"))
    empty_out = tmp_path / "empty.jsonl"
    empty_out.write_bytes(b"")

    for target_out in (normal_out, empty_out):
        r_fifo = subprocess.run(
            [
                "bash",
                str(RUN_CHECK),
                str(target_out),
                "0",
                "--lane",
                "qwen",
                "--expect-tools",
                "--stderr",
                str(fifo_err),
            ],
            cwd=checkout_a,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        assert r_fifo.returncode == 1
        assert "DELEGATED_RUN_SIGNAL: stderr-unreadable" in r_fifo.stdout


def test_retry_history_validation_linked_worktree_git_dir_isolation_and_failed_restore_backup(
    tmp_path: Path,
) -> None:
    """Pass-1 MEDIUM 3, MEDIUM 4 & MEDIUM 6: exercise --seal-state retry on valid enrolled history,
    missing enrolled history, unenrolled repo, real linked worktree with inherited GIT_DIR pointing
    at another checkout, and retained backup when rollback restore fails."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    session_id = "55555555-6666-4777-8888-999999999999"
    main_repo, main_git_dir, env = _make_checkout(tmp_path / "main", home=home, enrolled=True, session_id=session_id)
    linked_wt = tmp_path / "linked-wt"
    _git(main_repo, env, "worktree", "add", "-b", "issue-2138-linked", str(linked_wt))
    linked_git_dir = Path(os.path.realpath(_git(linked_wt, env, "rev-parse", "--absolute-git-dir")))
    assert linked_git_dir != main_git_dir

    # 1) Inherited GIT_DIR pointing at linked_wt while passing --worktree main_repo must bind to main_repo
    #    and REJECT linked_wt's snapshot!
    linked_gen_init = "4444444444444444"
    linked_snap = linked_git_dir / f"delegated-step4-exec-{linked_gen_init}.jsonl"
    linked_err = linked_git_dir / f"delegated-step4-exec-{linked_gen_init}.jsonl.stderr"
    linked_snap.write_bytes(_valid_stream_bytes("linked-initial"))
    linked_err.write_text("", encoding="utf-8")
    r_git_dir_leak = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(linked_snap),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(linked_err),
            "--worktree",
            str(main_repo),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=main_repo,
        env={**env, "GIT_DIR": str(linked_git_dir)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_git_dir_leak.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_git_dir_leak.stdout

    # 2) Initial seal inside real linked worktree succeeds.
    r_init = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(linked_snap),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(linked_err),
            "--worktree",
            str(linked_wt),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=linked_wt,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_init.returncode == 0, r_init.stdout + r_init.stderr
    linked_state = _state_dir(home, linked_git_dir, "codex", "2138", session_id)
    orig_exec = (linked_state / "latest-exec.jsonl").read_bytes()
    orig_run_id = (linked_state / "run-id").read_text(encoding="utf-8")

    # 3) Enrolled retry with zero tally (0 0 0 0 0) MUST refuse and preserve prior state!
    linked_gen_retry = "5555555555555555"
    retry_snap = linked_git_dir / f"delegated-retry-exec-{linked_gen_retry}.jsonl"
    retry_err = linked_git_dir / f"delegated-retry-exec-{linked_gen_retry}.jsonl.stderr"
    retry_bytes = _valid_stream_bytes("linked-retry")
    retry_snap.write_bytes(retry_bytes)
    retry_err.write_text("", encoding="utf-8")
    r_retry_bad = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(retry_snap),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(retry_err),
            "--worktree",
            str(linked_wt),
            "--seal-state",
            "retry",
            "--issue",
            "2138",
        ],
        cwd=linked_wt,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_retry_bad.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_retry_bad.stdout
    assert "missing review history for enrolled retry" in r_retry_bad.stdout
    assert (linked_state / "latest-exec.jsonl").read_bytes() == orig_exec
    assert (linked_state / "run-id").read_text(encoding="utf-8") == orig_run_id

    # 4) Enrolled retry with valid completed pass history (1 1 2 0 0) and matching --expected-run-id
    #    SUCCEEDS and preserves tally + run_id!
    (linked_state / "review-tally").write_text("1 1 2 0 0\n", encoding="utf-8")
    r_retry_ok = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(retry_snap),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(retry_err),
            "--worktree",
            str(linked_wt),
            "--seal-state",
            "retry",
            "--expected-run-id",
            orig_run_id.strip(),
            "--issue",
            "2138",
        ],
        cwd=linked_wt,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_retry_ok.returncode == 0, r_retry_ok.stdout + r_retry_ok.stderr
    expected_digest = hashlib.sha256(retry_bytes).hexdigest()
    assert f"DELEGATED_RUN_SEALED_SHA256: {expected_digest}" in r_retry_ok.stdout
    assert (linked_state / "latest-exec.jsonl").read_bytes() == retry_bytes
    assert (linked_state / "review-tally").read_text(encoding="utf-8") == "1 1 2 0 0\n"
    assert (linked_state / "run-id").read_text(encoding="utf-8") == orig_run_id

    # 5) Unenrolled checkout retry initializes tally & run-id cleanly.
    unenrolled, unenrolled_git_dir, env_u = _make_checkout(
        tmp_path / "unenrolled", home=home, enrolled=False, session_id=session_id
    )
    u_stream = tmp_path / "u-retry.jsonl"
    u_stream.write_bytes(_valid_stream_bytes("unenrolled-retry"))
    Path(f"{u_stream}.stderr").write_text("", encoding="utf-8")
    r_u = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(u_stream),
            "0",
            "--lane",
            "qwen",
            "--expect-tools",
            "--stderr",
            f"{u_stream}.stderr",
            "--seal-state",
            "retry",
            "--issue",
            "2138",
        ],
        cwd=unenrolled,
        env=env_u,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_u.returncode == 0, r_u.stdout + r_u.stderr
    u_state = _state_dir(home, unenrolled_git_dir, "qwen", "2138", session_id)
    assert (u_state / "review-tally").read_text(encoding="utf-8") == "0 0 0 0 0\n"
    assert len((u_state / "run-id").read_text(encoding="utf-8").strip()) == 32

    # 6) Failed rollback restore retains its .bak- recovery copy instead of deleting it!
    script_text = RUN_CHECK.read_text(encoding="utf-8")
    py_match = re.search(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF", script_text, re.DOTALL)
    assert py_match is not None
    py_body = py_match.group(1)

    third_stream = tmp_path / "third.jsonl"
    third_stream.write_bytes(_valid_stream_bytes("third"))
    Path(f"{third_stream}.stderr").write_text("", encoding="utf-8")
    real_replace = os.replace
    restore_failed_targets: list[str] = []

    def fail_publish_and_restore(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if Path(dst).name == "review-tally" and ".tmp-" in Path(src).name:
            raise OSError("simulated publish fault on review-tally")
        if Path(dst).name == "latest-exec.jsonl" and ".bak-" in Path(src).name:
            restore_failed_targets.append(Path(src).name)
            raise OSError("simulated restore fault on latest-exec.jsonl")
        real_replace(src, dst)

    old_argv = sys.argv
    old_env = os.environ.copy()
    buf = io.StringIO()
    try:
        sys.argv = [
            "delegated-run-check",
            str(third_stream),
            "0",
            "1",
            "initial",
            "codex",
            "2138",
            f"{third_stream}.stderr",
            str(linked_wt),
        ]
        os.environ.update(env)
        orig_cwd = os.getcwd()
        os.chdir(linked_wt)
        ns: dict[str, object] = {}
        old_replace = os.replace
        os.replace = fail_publish_and_restore  # type: ignore[assignment]
        try:
            with contextlib.redirect_stdout(buf):
                exec(compile(py_body, str(RUN_CHECK), "exec"), ns, ns)
        finally:
            os.replace = old_replace
            os.chdir(orig_cwd)
    finally:
        sys.argv = old_argv
        os.environ.clear()
        os.environ.update(old_env)

    assert len(restore_failed_targets) == 1
    retained_bak = linked_state / restore_failed_targets[0]
    assert retained_bak.is_file(), "backup copy was deleted despite failed restore!"
    assert retained_bak.read_bytes() == retry_bytes
    assert "backup retained at" in buf.getvalue()
    assert "ROLLBACK_WARNING=rollback incomplete for latest-exec.jsonl" in buf.getvalue()


def test_pass2_generations_rejected_stdout_isolation_missing_flag_values_fatal_stderr_and_journal(
    tmp_path: Path,
) -> None:
    """Pass-2 HIGH 1, HIGH 2, MEDIUM 1, MEDIUM 2, MEDIUM 4 & MEDIUM 5 regressions."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    session_id = "66666666-7777-4888-8999-aaaaaaaaaaaa"
    checkout, git_dir, env = _make_checkout(tmp_path / "wt", home=home, enrolled=True, session_id=session_id)
    state = _state_dir(home, git_dir, "codex", "2138", session_id)

    # 1) HIGH 1: Bare legacy Codex snapshot names without a generation suffix MUST fail closed.
    bare_snap = git_dir / "delegated-step4-exec.jsonl"
    bare_err = git_dir / "delegated-step4-exec.jsonl.stderr"
    bare_snap.write_bytes(_valid_stream_bytes("bare-legacy"))
    bare_err.write_text("", encoding="utf-8")
    r_bare = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(bare_snap),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(bare_err),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_bare.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_bare.stdout
    assert "lacks a valid execution generation" in r_bare.stdout
    assert bare_snap.is_file() and bare_err.is_file()
    bare_snap.unlink()
    bare_err.unlink()

    # 2) HIGH 1: Two completed Codex generations in one worktree checked in reverse order each
    #    seal their own marker and consume ONLY their own generation's snapshot files.
    gen1 = "aaaaaaaaaaaaaaaa"
    gen2 = "bbbbbbbbbbbbbbbb"
    snap1 = git_dir / f"delegated-step4-exec-{gen1}.jsonl"
    err1 = git_dir / f"delegated-step4-exec-{gen1}.jsonl.stderr"
    snap2 = git_dir / f"delegated-step4-exec-{gen2}.jsonl"
    err2 = git_dir / f"delegated-step4-exec-{gen2}.jsonl.stderr"
    bytes1 = _valid_stream_bytes("gen-one-marker")
    bytes2 = _valid_stream_bytes("gen-two-marker")
    snap1.write_bytes(bytes1)
    err1.write_text("", encoding="utf-8")
    snap2.write_bytes(bytes2)
    err2.write_text("", encoding="utf-8")

    # Crossed generation stderr (snap1 + err2) MUST be refused.
    r_cross_gen = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(snap1),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(err2),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_cross_gen.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_cross_gen.stdout

    # Check gen2 FIRST: seals gen2, removes ONLY gen2, leaves gen1 untouched.
    r_gen2 = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(snap2),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(err2),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_gen2.returncode == 0, r_gen2.stdout + r_gen2.stderr
    assert (state / "latest-exec.jsonl").read_bytes() == bytes2
    assert not snap2.exists() and not err2.exists()
    assert snap1.is_file() and err1.is_file()

    # Now check gen1 SECOND: seals gen1 cleanly and removes gen1.
    r_gen1 = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(snap1),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(err1),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_gen1.returncode == 0, r_gen1.stdout + r_gen1.stderr
    assert (state / "latest-exec.jsonl").read_bytes() == bytes1
    assert not snap1.exists() and not err1.exists()

    # 3) HIGH 2: Rejected fatal stdout (wrong worktree/lane) contributes ZERO execution signals or counters,
    #    and binding diagnostic surfaces as DELEGATED_RUN_DETAIL.
    qwen_api_err_fixture = ROOT / "tests" / "fixtures" / "delegated_runs" / "qwen-api-error.jsonl"
    subdir = checkout / "sub"
    subdir.mkdir()
    r_rej = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(qwen_api_err_fixture),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--worktree",
            str(subdir),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_rej.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_rej.stdout
    for forbidden_sig in ("api-error", "no-tool-use", "no-turns", "output-unrecognized"):
        assert f"DELEGATED_RUN_SIGNAL: {forbidden_sig}" not in r_rej.stdout, r_rej.stdout
    assert "DELEGATED_RUN_EVENTS: 0" in r_rej.stdout
    assert "DELEGATED_RUN_UNPARSED: 0" in r_rej.stdout
    assert "is not the root of checkout" in r_rej.stdout

    # 4) MEDIUM 1: Missing option value followed by another recognized flag exits 2 (never disables sealing).
    for bad_argv in (
        ["--lane", "codex", "--worktree", "--seal-state=initial", "--issue", "2138", "--expect-tools"],
        ["--lane", "codex", "--stderr", "--seal-state=initial", "--issue", "2138"],
        ["--lane", "--expect-tools"],
    ):
        r_missing_val = subprocess.run(
            ["bash", str(RUN_CHECK), str(CODEX_STREAM_FIXTURE), "0", *bad_argv],
            cwd=checkout,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_missing_val.returncode == 2, f"{bad_argv}: {r_missing_val.stdout + r_missing_val.stderr}"

    # 5) MEDIUM 4: Matching managed pair with complete stdout, exit 0, and fatal stderr MUST fail
    #    with api-error, NO digest, and unchanged state; empty stdout + CR stderr reports both signals.
    prior_exec = (state / "latest-exec.jsonl").read_bytes()
    gen_fatal = "cccccccccccccccc"
    fatal_snap = git_dir / f"delegated-step4-exec-{gen_fatal}.jsonl"
    fatal_err = git_dir / f"delegated-step4-exec-{gen_fatal}.jsonl.stderr"
    fatal_snap.write_bytes(_valid_stream_bytes("should-not-seal"))
    fatal_err.write_text("[API Error: 503 Service Unavailable]\n", encoding="utf-8")
    r_fatal_stderr = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(fatal_snap),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(fatal_err),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_fatal_stderr.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: api-error" in r_fatal_stderr.stdout
    assert "DELEGATED_RUN_SEALED_SHA256:" not in r_fatal_stderr.stdout
    assert (state / "latest-exec.jsonl").read_bytes() == prior_exec
    assert fatal_snap.is_file() and fatal_err.is_file()

    # Matching empty stdout + CR progress before [API Error: timeout] on stderr reports BOTH signals.
    gen_empty = "dddddddddddddddd"
    empty_snap = git_dir / f"delegated-step4-exec-{gen_empty}.jsonl"
    empty_err = git_dir / f"delegated-step4-exec-{gen_empty}.jsonl.stderr"
    empty_snap.write_bytes(b"")
    empty_err.write_bytes(b"progress 90%\r[API Error: timeout]\n")
    r_empty_cr = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(empty_snap),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(empty_err),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_empty_cr.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: output-empty" in r_empty_cr.stdout
    assert "DELEGATED_RUN_SIGNAL: api-error" in r_empty_cr.stdout
    assert "DELEGATED_RUN_SEALED_SHA256:" not in r_empty_cr.stdout

    # 6) MEDIUM 2: Simulated interrupted seal (.seal-in-progress present) causes subsequent retry to fail
    #    closed, and a fresh initial seal recovers cleanly and clears the journal marker.
    (state / "review-tally").write_text("1 1 1 0 0\n", encoding="utf-8")
    (state / ".seal-in-progress").write_text("seal_mode=initial\n", encoding="utf-8")
    gen_retry = "eeeeeeeeeeeeeeee"
    retry_snap = git_dir / f"delegated-retry-exec-{gen_retry}.jsonl"
    retry_err = git_dir / f"delegated-retry-exec-{gen_retry}.jsonl.stderr"
    retry_snap.write_bytes(_valid_stream_bytes("retry-after-crash"))
    retry_err.write_text("", encoding="utf-8")
    r_interrupted = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(retry_snap),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(retry_err),
            "--seal-state",
            "retry",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_interrupted.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_interrupted.stdout
    assert "interrupted mid-commit" in r_interrupted.stdout
    assert (state / "latest-exec.jsonl").read_bytes() == prior_exec

    # Fresh initial seal recovers cleanly and clears .seal-in-progress.
    fatal_err.write_text("", encoding="utf-8")
    r_recover = subprocess.run(
        [
            "bash",
            str(RUN_CHECK),
            str(fatal_snap),
            "0",
            "--lane",
            "codex",
            "--expect-tools",
            "--stderr",
            str(fatal_err),
            "--seal-state",
            "initial",
            "--issue",
            "2138",
        ],
        cwd=checkout,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_recover.returncode == 0, r_recover.stdout + r_recover.stderr
    assert not (state / ".seal-in-progress").exists()

    # 7) MEDIUM 5: A benign Codex error-item notice in the payload MUST NOT hide rollback recovery warning.
    notice_stream = tmp_path / "notice-stream.jsonl"
    notice_event = json.dumps({"type": "item.completed", "item": {"type": "error", "message": "DeprecationNotice: ok"}})
    notice_stream.write_bytes((notice_event + "\n").encode("utf-8") + _valid_stream_bytes("with-notice"))
    Path(f"{notice_stream}.stderr").write_text("", encoding="utf-8")
    script_text = RUN_CHECK.read_text(encoding="utf-8")
    py_match = re.search(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF", script_text, re.DOTALL)
    assert py_match is not None
    py_body = py_match.group(1)

    real_replace = os.replace
    restore_failed: list[str] = []

    def fail_with_notice(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if Path(dst).name == "review-tally" and ".tmp-" in Path(src).name:
            raise OSError("simulated publish fault with prior notice")
        if Path(dst).name == "latest-exec.jsonl" and ".bak-" in Path(src).name:
            restore_failed.append(Path(src).name)
            raise OSError("simulated restore fault with prior notice")
        real_replace(src, dst)

    old_argv = sys.argv
    old_env = os.environ.copy()
    buf = io.StringIO()
    try:
        sys.argv = [
            "delegated-run-check",
            str(notice_stream),
            "0",
            "1",
            "initial",
            "codex",
            "2138",
            f"{notice_stream}.stderr",
            str(checkout),
        ]
        os.environ.update(env)
        orig_cwd = os.getcwd()
        os.chdir(checkout)
        ns: dict[str, object] = {}
        old_replace = os.replace
        os.replace = fail_with_notice  # type: ignore[assignment]
        try:
            with contextlib.redirect_stdout(buf):
                exec(compile(py_body, str(RUN_CHECK), "exec"), ns, ns)
        finally:
            os.replace = old_replace
            os.chdir(orig_cwd)
    finally:
        sys.argv = old_argv
        os.environ.clear()
        os.environ.update(old_env)

    out_text = buf.getvalue()
    assert len(restore_failed) == 1
    assert "DETAIL=DeprecationNotice: ok\n" in out_text, out_text
    assert "ROLLBACK_WARNING=rollback incomplete for latest-exec.jsonl" in out_text, out_text
    assert restore_failed[0] in out_text, out_text
    assert (state / restore_failed[0]).is_file()


def test_pass3_lock_serialization_delayed_retry_failed_recovery_reserved_namespace_and_shell_warning(
    tmp_path: Path,
) -> None:
    """Pass-3 HIGH 1, HIGH 2, MEDIUM 1, MEDIUM 2, MEDIUM 3, MEDIUM 4 & LOW 2 regressions."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    session_id = "77777777-8888-4999-8aaa-bbbbbbbbbbbb"
    checkout_a, git_dir_a, env = _make_checkout(tmp_path / "a", home=home, enrolled=True, session_id=session_id)
    checkout_b, git_dir_b, _env_b = _make_checkout(tmp_path / "b", home=home, enrolled=True, session_id=session_id)
    state_a = _state_dir(home, git_dir_a, "codex", "2138", session_id)

    script_text = RUN_CHECK.read_text(encoding="utf-8")
    py_match = re.search(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF", script_text, re.DOTALL)
    assert py_match is not None
    py_body = py_match.group(1)

    # 1) HIGH 2: Delayed retry bound to run A's run-id MUST be refused after fresh initial run B
    #    commits a new run-id and completes review; invalid --expected-run-id usage exits 2.
    gen_a1 = "1010101010101010"
    snap_a1 = git_dir_a / f"delegated-step4-exec-{gen_a1}.jsonl"
    err_a1 = git_dir_a / f"delegated-step4-exec-{gen_a1}.jsonl.stderr"
    snap_a1.write_bytes(_valid_stream_bytes("run-A-initial"))
    err_a1.write_text("", encoding="utf-8")
    r_a1 = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(snap_a1), "0", "--lane", "codex", "--expect-tools",
            "--stderr", str(err_a1), "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_a1.returncode == 0, r_a1.stdout + r_a1.stderr
    run_id_a = (state_a / "run-id").read_text(encoding="utf-8").strip()
    (state_a / "review-tally").write_text("1 1 1 0 0\n", encoding="utf-8")

    # Fresh initial run B overwrites run-id and completes its own review.
    gen_b1 = "2020202020202020"
    snap_b1 = git_dir_a / f"delegated-step4-exec-{gen_b1}.jsonl"
    err_b1 = git_dir_a / f"delegated-step4-exec-{gen_b1}.jsonl.stderr"
    bytes_b1 = _valid_stream_bytes("run-B-initial")
    snap_b1.write_bytes(bytes_b1)
    err_b1.write_text("", encoding="utf-8")
    r_b1 = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(snap_b1), "0", "--lane", "codex", "--expect-tools",
            "--stderr", str(err_b1), "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_b1.returncode == 0, r_b1.stdout + r_b1.stderr
    run_id_b = (state_a / "run-id").read_text(encoding="utf-8").strip()
    assert run_id_b != run_id_a
    (state_a / "review-tally").write_text("1 1 3 0 0\n", encoding="utf-8")

    # Delayed retry from run A (with run_id_a) MUST fail closed and preserve run B's state!
    gen_delayed = "3030303030303030"
    snap_delayed = git_dir_a / f"delegated-retry-exec-{gen_delayed}.jsonl"
    err_delayed = git_dir_a / f"delegated-retry-exec-{gen_delayed}.jsonl.stderr"
    snap_delayed.write_bytes(_valid_stream_bytes("delayed-retry-from-A"))
    err_delayed.write_text("", encoding="utf-8")
    r_delayed = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(snap_delayed), "0", "--lane", "codex", "--expect-tools",
            "--stderr", str(err_delayed), "--seal-state", "retry", "--expected-run-id", run_id_a, "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_delayed.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_delayed.stdout
    assert "does not match current run history" in r_delayed.stdout
    assert (state_a / "latest-exec.jsonl").read_bytes() == bytes_b1
    assert (state_a / "run-id").read_text(encoding="utf-8").strip() == run_id_b

    # Missing --expected-run-id on enrolled retry also fails closed; invalid syntax exits 2.
    r_no_rid = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(snap_delayed), "0", "--lane", "codex", "--expect-tools",
            "--stderr", str(err_delayed), "--seal-state", "retry", "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_no_rid.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_no_rid.stdout

    for bad_rid_args in (
        ["--seal-state", "retry", "--expected-run-id", "not-hex", "--lane", "codex", "--issue", "2138"],
        ["--seal-state", "initial", "--expected-run-id", run_id_b, "--lane", "codex", "--issue", "2138"],
    ):
        r_bad_rid = subprocess.run(
            ["bash", str(RUN_CHECK), str(snap_delayed), "0", *bad_rid_args],
            cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
        )
        assert r_bad_rid.returncode == 2, f"{bad_rid_args}: {r_bad_rid.stdout + r_bad_rid.stderr}"

    # 2) MEDIUM 2: Reserved Codex namespace rejects short 8-hex generations AND reversed stream roles
    #    (e.g. a Codex stdout .jsonl passed as --stderr for an ordinary Qwen stream) in both stdout paths!
    short_gen = git_dir_a / "delegated-step4-exec-aaaabbbb.jsonl"
    short_gen.write_bytes(_valid_stream_bytes("short-gen"))
    r_short = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(short_gen), "0", "--lane", "codex", "--expect-tools",
            "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_short.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_short.stdout
    assert "DELEGATED_RUN_EVENTS: 0" in r_short.stdout

    other_stdout_snap = git_dir_b / "delegated-step4-exec-aaaaaaaabbbbbbbb.jsonl"
    other_stdout_snap.write_bytes(_valid_stream_bytes("other-checkout-stdout"))
    qwen_out = tmp_path / "qwen-plain.jsonl"
    qwen_out.write_bytes(_valid_stream_bytes("qwen-plain"))
    qwen_empty = tmp_path / "qwen-empty.jsonl"
    qwen_empty.write_bytes(b"")
    for target_qwen in (qwen_out, qwen_empty):
        r_reversed = subprocess.run(
            [
                "bash", str(RUN_CHECK), str(target_qwen), "0", "--lane", "qwen", "--expect-tools",
                "--stderr", str(other_stdout_snap), "--seal-state", "initial", "--issue", "2138",
            ],
            cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
        )
        assert r_reversed.returncode == 1
        assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_reversed.stdout
        assert "cannot be supplied as --stderr" in r_reversed.stdout

    # 3) MEDIUM 3: Bounded streaming stderr scanner catches [API Error across 64 KiB boundary and after
    #    a multi-megabyte unterminated progress record in BOTH normal-stdout and empty-stdout paths.
    big_stderr = tmp_path / "big.stderr"
    # 2 MiB line + \r + [API Error split right across a 65536-byte chunk boundary!
    pad_len = (2 * 1024 * 1024) - 4
    big_stderr.write_bytes(b"p" * pad_len + b"\r[API Error: chunk-boundary-503]\n")
    for target_stream, expect_empty in ((qwen_out, False), (qwen_empty, True)):
        r_big = subprocess.run(
            [
                "bash", str(RUN_CHECK), str(target_stream), "0", "--lane", "qwen", "--expect-tools",
                "--stderr", str(big_stderr),
            ],
            cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
        )
        assert r_big.returncode == 1
        assert "DELEGATED_RUN_SIGNAL: api-error" in r_big.stdout
        assert "chunk-boundary-503" in r_big.stdout
        if expect_empty:
            assert "DELEGATED_RUN_SIGNAL: output-empty" in r_big.stdout

    # 4) MEDIUM 4 + MEDIUM 1: Real subprocess hard termination (`os._exit(99)`) immediately after replacing
    #    `latest-exec.jsonl` leaves `.seal-in-progress` written by the real transaction; failed recovery
    #    retains `.seal-in-progress` so retries stay refused until a complete initial seal commits.
    crash_stream = tmp_path / "crash-initial.jsonl"
    crash_bytes = _valid_stream_bytes("crashed-mid-commit")
    crash_stream.write_bytes(crash_bytes)
    Path(f"{crash_stream}.stderr").write_text("", encoding="utf-8")
    py_file = tmp_path / "embedded_tx.py"
    py_file.write_text(py_body, encoding="utf-8")
    crash_driver = tmp_path / "crash_driver.py"
    crash_driver.write_text(
        f"""
import os, pathlib, sys
real_replace = os.replace
def crash_after_exec(src, dst):
    real_replace(src, dst)
    if pathlib.Path(dst).name == "latest-exec.jsonl" and ".tmp-" in pathlib.Path(src).name:
        os._exit(99)
os.replace = crash_after_exec
sys.argv = [
    "delegated-run-check", {str(crash_stream)!r}, "0", "1", "initial", "codex", "2138",
    {f"{crash_stream}.stderr"!r}, {str(checkout_a)!r}, "",
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
""",
        encoding="utf-8",
    )
    r_crash = subprocess.run([sys.executable, str(crash_driver)], cwd=checkout_a, env=env, check=False)
    assert r_crash.returncode == 99
    assert (state_a / ".seal-in-progress").is_file(), (
        "real transaction failed to write .seal-in-progress before replace"
    )
    assert (state_a / "latest-exec.jsonl").read_bytes() == crash_bytes

    # Retry after real mid-commit crash MUST be refused!
    r_retry_after_crash = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(snap_delayed), "0", "--lane", "codex", "--expect-tools",
            "--stderr", str(err_delayed), "--seal-state", "retry", "--expected-run-id", run_id_b, "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_retry_after_crash.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_retry_after_crash.stdout
    assert "interrupted mid-commit" in r_retry_after_crash.stdout

    # MEDIUM 1: Failed recovery initial seal (fault at review-tally) MUST preserve .seal-in-progress!
    fail_recovery_driver = tmp_path / "fail_recovery.py"
    fail_recovery_driver.write_text(
        f"""
import os, pathlib, sys
real_replace = os.replace
def fail_tally(src, dst):
    if pathlib.Path(dst).name == "review-tally" and ".tmp-" in pathlib.Path(src).name:
        raise OSError("simulated recovery fault at review-tally")
    real_replace(src, dst)
os.replace = fail_tally
sys.argv = [
    "delegated-run-check", {str(crash_stream)!r}, "0", "1", "initial", "codex", "2138",
    {f"{crash_stream}.stderr"!r}, {str(checkout_a)!r}, "",
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
""",
        encoding="utf-8",
    )
    r_fail_rec = subprocess.run(
        [sys.executable, str(fail_recovery_driver)],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_fail_rec.returncode == 0
    assert "seal-failed" in r_fail_rec.stdout
    assert (state_a / ".seal-in-progress").is_file(), "failed recovery removed pre-existing .seal-in-progress!"

    # Subsequent retry MUST STILL refuse because .seal-in-progress was preserved!
    r_retry_still_refused = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(snap_delayed), "0", "--lane", "codex", "--expect-tools",
            "--stderr", str(err_delayed), "--seal-state", "retry", "--expected-run-id", run_id_b, "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_retry_still_refused.returncode == 1
    assert "interrupted mid-commit" in r_retry_still_refused.stdout

    # 5) HIGH 1 (Pass 3) + MEDIUM 4 (Pass 4): Deterministic concurrent-writer regression —
    #    Writer A pauses after replacing latest-exec.jsonl while Writer B reaches fcntl.flock;
    #    both use distinct staging names, both report SIGNALS= + valid 64-hex digest, and after
    #    the controlled A->B ordering final state MUST hold Writer B's execution and run-id!
    stream_w1 = tmp_path / "writer1.jsonl"
    stream_w2 = tmp_path / "writer2.jsonl"
    bytes_w1 = _valid_stream_bytes("writer-ONE")
    bytes_w2 = _valid_stream_bytes("writer-TWO")
    stream_w1.write_bytes(bytes_w1)
    Path(f"{stream_w1}.stderr").write_text("", encoding="utf-8")
    stream_w2.write_bytes(bytes_w2)
    Path(f"{stream_w2}.stderr").write_text("", encoding="utf-8")
    w1_paused = tmp_path / "w1.paused"
    w2_at_lock = tmp_path / "w2.at_lock"
    w1_go = tmp_path / "w1.go"
    w1_rid_file = tmp_path / "w1.rid"
    w2_rid_file = tmp_path / "w2.rid"
    conc_driver = tmp_path / "conc_driver.py"
    conc_driver.write_text(
        f"""
import fcntl, os, pathlib, secrets, sys, time
role = sys.argv[1]
stream = sys.argv[2]
rid_out = pathlib.Path(sys.argv[3])
fixed_rid = ("1" * 32) if role == "w1" else ("2" * 32)
counter = [0]
def _token_hex(n=16):
    if n == 16:
        return fixed_rid
    counter[0] += 1
    return (f"{{role}}{{counter[0]:014x}}")[: 2 * n]
secrets.token_hex = _token_hex
real_flock = fcntl.flock
def tracked_flock(fd, op):
    if role == "w2" and op == fcntl.LOCK_EX:
        pathlib.Path({str(w2_at_lock)!r}).write_text("waiting", encoding="utf-8")
    return real_flock(fd, op)
fcntl.flock = tracked_flock
real_replace = os.replace
def tracked_replace(src, dst):
    real_replace(src, dst)
    if role == "w1" and pathlib.Path(dst).name == "latest-exec.jsonl" and ".tmp-" in pathlib.Path(src).name:
        pathlib.Path({str(w1_paused)!r}).write_text("paused", encoding="utf-8")
        deadline = time.monotonic() + 10.0
        while not pathlib.Path({str(w1_go)!r}).exists() and time.monotonic() < deadline:
            time.sleep(0.02)
os.replace = tracked_replace
sys.argv = [
    "delegated-run-check", stream, "0", "1", "initial", "codex", "2138",
    stream + ".stderr", {str(checkout_a)!r}, "",
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
rid_out.write_text(fixed_rid, encoding="utf-8")
""",
        encoding="utf-8",
    )
    import time

    p1 = subprocess.Popen(
        [sys.executable, str(conc_driver), "w1", str(stream_w1), str(w1_rid_file)],
        cwd=checkout_a, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    deadline = time.monotonic() + 10.0
    while not w1_paused.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert w1_paused.exists(), "writer 1 did not reach post-latest-exec pause point"
    p2 = subprocess.Popen(
        [sys.executable, str(conc_driver), "w2", str(stream_w2), str(w2_rid_file)],
        cwd=checkout_a, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    deadline2 = time.monotonic() + 10.0
    while not w2_at_lock.exists() and time.monotonic() < deadline2:
        time.sleep(0.02)
    assert w2_at_lock.exists(), "writer 2 did not reach flock acquisition"
    time.sleep(0.1)
    assert p2.poll() is None, "writer 2 bypassed .seal.lock while writer 1 was mid-commit!"
    w1_go.write_text("go", encoding="utf-8")
    out1, err1_s = p1.communicate(timeout=15)
    out2, err2_s = p2.communicate(timeout=15)
    assert p1.returncode == 0, out1 + err1_s
    assert p2.returncode == 0, out2 + err2_s
    assert "SIGNALS=\n" in out1, out1
    assert "SIGNALS=\n" in out2, out2
    assert f"SEALED_SHA256={hashlib.sha256(bytes_w1).hexdigest()}\n" in out1, out1
    assert f"SEALED_SHA256={hashlib.sha256(bytes_w2).hexdigest()}\n" in out2, out2
    assert not (state_a / ".seal-in-progress").exists()
    assert (state_a / "latest-exec.jsonl").read_bytes() == bytes_w2
    assert (state_a / "run-id").read_text(encoding="utf-8").strip() == "2" * 32

    # 6) LOW 2: Shell-entrypoint rollback warning test with benign Codex error-item notice.
    notice_stream = tmp_path / "shell-notice.jsonl"
    notice_event = json.dumps({"type": "item.completed", "item": {"type": "error", "message": "DeprecationNotice: ok"}})
    notice_stream.write_bytes((notice_event + "\n").encode("utf-8") + _valid_stream_bytes("shell-notice"))
    Path(f"{notice_stream}.stderr").write_text("", encoding="utf-8")
    wrap_bin = tmp_path / "wrap-bin"
    wrap_bin.mkdir()
    py_wrap = wrap_bin / "python3"
    py_wrap.write_text(
        f"""#!{sys.executable}
import os, pathlib, sys
src = sys.stdin.read()
args = sys.argv[1:]
if args and args[0] == "-I":
    args = args[1:]
if args and args[0] == "-":
    args = args[1:]
real_replace = os.replace
def fault_replace(s, d):
    if pathlib.Path(d).name == "review-tally" and ".tmp-" in pathlib.Path(s).name:
        raise OSError("injected shell publish fault")
    if pathlib.Path(d).name == "latest-exec.jsonl" and ".bak-" in pathlib.Path(s).name:
        raise OSError("injected shell restore fault")
    real_replace(s, d)
os.replace = fault_replace
sys.argv = ["-"] + args
exec(compile(src, "<wrapped>", "exec"), {{}})
""",
        encoding="utf-8",
    )
    py_wrap.chmod(0o755)
    r_shell_warn = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(notice_stream), "0", "--lane", "codex", "--expect-tools",
            "--stderr", f"{notice_stream}.stderr", "--worktree", str(checkout_a),
            "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_a,
        env={**env, "PATH": f"{wrap_bin}{os.pathsep}{env['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_shell_warn.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_shell_warn.stdout
    assert "DELEGATED_RUN_DETAIL: DeprecationNotice: ok" in r_shell_warn.stdout
    assert "DELEGATED_RUN_SEALED_SHA256:" not in r_shell_warn.stdout
    assert "delegated-run-check: WARNING - rollback incomplete for latest-exec.jsonl" in r_shell_warn.stderr
    assert ".latest-exec.jsonl.bak-" in r_shell_warn.stderr

    # 7) Transaction-tail invariants: KeyboardInterrupt mid-commit and rollback fsync failure
    #    retain .seal-in-progress, while post-commit journal-unlink fsync failure never rolls back.
    tail_stream = tmp_path / "tail-stream.jsonl"
    tail_bytes = _valid_stream_bytes("tail-committed")
    tail_stream.write_bytes(tail_bytes)
    Path(f"{tail_stream}.stderr").write_text("", encoding="utf-8")

    # Reset cleanly first so state_a has no prior journal.
    r_reset = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(stream_w2), "0", "--lane", "codex", "--expect-tools",
            "--stderr", f"{stream_w2}.stderr", "--worktree", str(checkout_a),
            "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_reset.returncode == 0, r_reset.stdout + r_reset.stderr
    assert not (state_a / ".seal-in-progress").exists()

    # 7a) KeyboardInterrupt on review-tally replacement leaves .seal-in-progress intact!
    ki_driver = tmp_path / "ki_driver.py"
    ki_driver.write_text(
        f"""
import os, pathlib, sys
real_replace = os.replace
def ki_on_tally(src, dst):
    if pathlib.Path(dst).name == "review-tally" and ".tmp-" in pathlib.Path(src).name:
        raise KeyboardInterrupt("simulated SIGINT")
    real_replace(src, dst)
os.replace = ki_on_tally
sys.argv = [
    "delegated-run-check", {str(tail_stream)!r}, "0", "1", "initial", "codex", "2138",
    {f"{tail_stream}.stderr"!r}, {str(checkout_a)!r}, "",
]
try:
    exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
except KeyboardInterrupt:
    sys.exit(130)
""",
        encoding="utf-8",
    )
    r_ki = subprocess.run([sys.executable, str(ki_driver)], cwd=checkout_a, env=env, check=False)
    assert r_ki.returncode == 130
    assert (state_a / ".seal-in-progress").is_file(), "KeyboardInterrupt mid-commit cleared .seal-in-progress!"

    # 7b) Post-commit fsync failure after journal.unlink() must NOT roll back committed state,
    #     and MUST fire its witness and emit a cleanup warning!
    late_sync_witness = tmp_path / "late_sync.witness"
    late_sync_driver = tmp_path / "late_sync_driver.py"
    late_sync_driver.write_text(
        f"""
import os, pathlib, sys
real_fsync = os.fsync
journal_unlinked = False
real_unlink = pathlib.Path.unlink
def tracked_unlink(self, missing_ok=False):
    global journal_unlinked
    if self.name == ".seal-in-progress":
        journal_unlinked = True
    return real_unlink(self, missing_ok=missing_ok)
def fail_late_fsync(fd):
    if journal_unlinked:
        pathlib.Path({str(late_sync_witness)!r}).write_text("hit", encoding="utf-8")
        raise OSError("simulated late post-commit dir fsync error")
    return real_fsync(fd)
pathlib.Path.unlink = tracked_unlink
os.fsync = fail_late_fsync
sys.argv = [
    "delegated-run-check", {str(tail_stream)!r}, "0", "1", "initial", "codex", "2138",
    {f"{tail_stream}.stderr"!r}, {str(checkout_a)!r}, "",
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
""",
        encoding="utf-8",
    )
    r_late = subprocess.run(
        [sys.executable, str(late_sync_driver)],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert late_sync_witness.is_file(), "late post-commit fsync fault was not reached"
    assert r_late.returncode == 0, r_late.stdout + r_late.stderr
    assert "SIGNALS=\n" in r_late.stdout, r_late.stdout
    assert (
        "CLEANUP_WARNING=post-commit cleanup warning (.seal-in-progress): "
        "simulated late post-commit dir fsync error"
    ) in r_late.stdout
    assert (state_a / "latest-exec.jsonl").read_bytes() == tail_bytes
    assert not (state_a / ".seal-in-progress").exists()

    # 7c) Witnessed rollback directory-fsync failure after a publication error MUST retain
    #     .seal-in-progress and cause subsequent retries to refuse!
    rb_sync_witness = tmp_path / "rb_sync.witness"
    rb_sync_driver = tmp_path / "rb_sync_driver.py"
    rb_sync_driver.write_text(
        f"""
import os, pathlib, sys
real_replace = os.replace
real_fsync = os.fsync
pub_failed = [False]
def fail_pub_tally(src, dst):
    if pathlib.Path(dst).name == "review-tally" and ".tmp-" in pathlib.Path(src).name:
        pub_failed[0] = True
        raise OSError("simulated publish fault before rollback fsync")
    return real_replace(src, dst)
def fail_rollback_fsync(fd):
    if pub_failed[0]:
        pathlib.Path({str(rb_sync_witness)!r}).write_text("hit", encoding="utf-8")
        raise OSError("simulated rollback state-dir fsync error")
    return real_fsync(fd)
os.replace = fail_pub_tally
os.fsync = fail_rollback_fsync
sys.argv = [
    "delegated-run-check", {str(tail_stream)!r}, "0", "1", "initial", "codex", "2138",
    {f"{tail_stream}.stderr"!r}, {str(checkout_a)!r}, "",
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
""",
        encoding="utf-8",
    )
    r_rb_sync = subprocess.run(
        [sys.executable, str(rb_sync_driver)],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert rb_sync_witness.is_file(), "rollback dir-fsync fault was not reached"
    assert r_rb_sync.returncode == 0
    assert "SIGNALS=seal-failed\n" in r_rb_sync.stdout
    assert "ROLLBACK_WARNING=rollback incomplete" in r_rb_sync.stdout
    assert (state_a / ".seal-in-progress").is_file(), "unsynced rollback cleared .seal-in-progress!"
    r_retry_after_rb_sync = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(tail_stream), "0", "--lane", "codex", "--expect-tools",
            "--stderr", f"{tail_stream}.stderr", "--worktree", str(checkout_a),
            "--seal-state", "retry", "--expected-run-id", run_id_b, "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_retry_after_rb_sync.returncode == 1
    assert "interrupted mid-commit" in r_retry_after_rb_sync.stdout
    (state_a / ".seal-in-progress").unlink(missing_ok=True)

    # 8) Pass-4 HIGH 1: Two concurrent checkers finishing parsing of the SAME Codex generation
    #    before either acquires .seal.lock -> EXACTLY ONE consumes and seals it; the second
    #    refuses with seal-failed ("already consumed or replaced") and preserves the winner's run-id!
    same_gen = "9999999999999999"
    same_snap = git_dir_a / f"delegated-step4-exec-{same_gen}.jsonl"
    same_err = git_dir_a / f"delegated-step4-exec-{same_gen}.jsonl.stderr"
    same_bytes = _valid_stream_bytes("single-consume-gen")
    same_snap.write_bytes(same_bytes)
    same_err.write_text("", encoding="utf-8")
    ready_c1 = tmp_path / "c1.ready"
    ready_c2 = tmp_path / "c2.ready"
    release_both = tmp_path / "both.go"
    same_driver = tmp_path / "same_gen_driver.py"
    same_driver.write_text(
        f"""
import fcntl, pathlib, secrets, sys, time
role = sys.argv[1]
ready_marker = pathlib.Path(sys.argv[2])
fixed_rid = ("a" * 32) if role == "c1" else ("b" * 32)
counter = [0]
def _token_hex(n=16):
    if n == 16:
        return fixed_rid
    counter[0] += 1
    return (f"{{role}}{{counter[0]:014x}}")[: 2 * n]
secrets.token_hex = _token_hex
real_flock = fcntl.flock
def barrier_flock(fd, op):
    if op == fcntl.LOCK_EX:
        ready_marker.write_text("ready", encoding="utf-8")
        deadline = time.monotonic() + 10.0
        while not pathlib.Path({str(release_both)!r}).exists() and time.monotonic() < deadline:
            time.sleep(0.01)
    return real_flock(fd, op)
fcntl.flock = barrier_flock
sys.argv = [
    "delegated-run-check", {str(same_snap)!r}, "0", "1", "initial", "codex", "2138",
    {str(same_err)!r}, {str(checkout_a)!r}, "",
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
""",
        encoding="utf-8",
    )
    pc1 = subprocess.Popen(
        [sys.executable, str(same_driver), "c1", str(ready_c1)],
        cwd=checkout_a, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    pc2 = subprocess.Popen(
        [sys.executable, str(same_driver), "c2", str(ready_c2)],
        cwd=checkout_a, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    dl = time.monotonic() + 10.0
    while (not ready_c1.exists() or not ready_c2.exists()) and time.monotonic() < dl:
        time.sleep(0.02)
    assert ready_c1.exists() and ready_c2.exists(), "both checkers did not parse before lock"
    release_both.write_text("go", encoding="utf-8")
    o1, e1 = pc1.communicate(timeout=15)
    o2, e2 = pc2.communicate(timeout=15)
    assert pc1.returncode == 0 and pc2.returncode == 0, e1 + e2
    expected_same_sha = hashlib.sha256(same_bytes).hexdigest()
    winners = [o for o in (o1, o2) if f"SEALED_SHA256={expected_same_sha}\n" in o]
    losers = [o for o in (o1, o2) if "SIGNALS=seal-failed\n" in o]
    assert len(winners) == 1 and len(losers) == 1, f"o1={o1!r} o2={o2!r}"
    assert "already consumed or replaced" in losers[0], losers[0]
    assert not same_snap.exists() and not same_err.exists()
    winner_rid = ("a" * 32) if winners[0] is o1 else ("b" * 32)
    assert (state_a / "run-id").read_text(encoding="utf-8").strip() == winner_rid

    # 9) Pass-4 MEDIUM 1 + Pass-5 MEDIUM 3: EIO on locked journal lookup & EACCES on enrollment lookup
    #    MUST fail closed even with valid completed review history, with fault witness + positive control!
    (state_a / "review-tally").write_text("1 1 2 0 0\n", encoding="utf-8")
    retry_fault_stream = tmp_path / "retry-fault.jsonl"
    retry_fault_stream.write_bytes(_valid_stream_bytes("retry-fault"))
    Path(f"{retry_fault_stream}.stderr").write_text("", encoding="utf-8")
    for target_name, err_code in ((".seal-in-progress", "errno.EIO"), ("counter-model", "errno.EACCES")):
        witness_f = tmp_path / f"witness_{target_name.strip('.')}"
        lstat_driver = tmp_path / f"lstat_{target_name.strip('.')}.py"
        lstat_driver.write_text(
            f"""
import errno, os, pathlib, sys
real_lstat = os.lstat
def fault_lstat(p, *a, **kw):
    if pathlib.Path(p).name == {target_name!r}:
        pathlib.Path({str(witness_f)!r}).write_text("hit", encoding="utf-8")
        raise OSError({err_code}, "injected lstat fault")
    return real_lstat(p, *a, **kw)
os.lstat = fault_lstat
sys.argv = [
    "delegated-run-check", {str(retry_fault_stream)!r}, "0", "1", "retry", "codex", "2138",
    {f"{retry_fault_stream}.stderr"!r}, {str(checkout_a)!r}, {winner_rid!r},
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
""",
            encoding="utf-8",
        )
        r_ls = subprocess.run(
            [sys.executable, str(lstat_driver)],
            cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
        )
        assert r_ls.returncode == 0
        assert witness_f.is_file(), f"fault never reached {target_name}"
        assert "SIGNALS=seal-failed\n" in r_ls.stdout, r_ls.stdout
        assert "injected lstat fault" in r_ls.stdout, r_ls.stdout
        assert "SEALED_SHA256=\n" in r_ls.stdout, r_ls.stdout

    # Matching positive control with fault disabled succeeds with the exact same state!
    r_ls_ok = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(retry_fault_stream), "0", "--lane", "codex", "--expect-tools",
            "--stderr", f"{retry_fault_stream}.stderr", "--worktree", str(checkout_a),
            "--seal-state", "retry", "--expected-run-id", winner_rid, "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_ls_ok.returncode == 0, r_ls_ok.stdout + r_ls_ok.stderr
    assert "DELEGATED_RUN_SEALED_SHA256: " in r_ls_ok.stdout

    # 10) Pass-4 MEDIUM 3: Benign Codex error-item + journal unlink failure through shell entrypoint
    #     succeeds with digest, preserves benign detail, AND prints cleanup warning on stderr!
    wrap_clean_bin = tmp_path / "wrap-clean-bin"
    wrap_clean_bin.mkdir()
    py_clean_wrap = wrap_clean_bin / "python3"
    py_clean_wrap.write_text(
        f"""#!{sys.executable}
import pathlib, sys
src = sys.stdin.read()
args = sys.argv[1:]
if args and args[0] == "-I":
    args = args[1:]
if args and args[0] == "-":
    args = args[1:]
real_unlink = pathlib.Path.unlink
def fail_journal_unlink(self, missing_ok=False):
    if self.name == ".seal-in-progress":
        raise OSError("injected journal unlink EPERM")
    return real_unlink(self, missing_ok=missing_ok)
pathlib.Path.unlink = fail_journal_unlink
sys.argv = ["-"] + args
exec(compile(src, "<wrapped-clean>", "exec"), {{}})
""",
        encoding="utf-8",
    )
    py_clean_wrap.chmod(0o755)
    r_clean_warn = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(notice_stream), "0", "--lane", "codex", "--expect-tools",
            "--stderr", f"{notice_stream}.stderr", "--worktree", str(checkout_a),
            "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_a,
        env={**env, "PATH": f"{wrap_clean_bin}{os.pathsep}{env['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_clean_warn.returncode == 0, r_clean_warn.stdout + r_clean_warn.stderr
    assert "DELEGATED_RUN_SEALED_SHA256: " in r_clean_warn.stdout
    assert "DELEGATED_RUN_DETAIL: DeprecationNotice: ok" in r_clean_warn.stdout
    assert "delegated-run-check: WARNING - post-commit cleanup warning (.seal-in-progress):" in r_clean_warn.stderr
    (state_a / ".seal-in-progress").unlink(missing_ok=True)

    # 11) Pass-4 MEDIUM 6: Enforce bounded memory (< 512 KiB peak) for BOTH stderr scanners
    #     (main PYEOF and unavailable-stdout PYERR) on a preallocated 4 MiB single-line record
    #     alongside a buffering negative control (> 4 MiB peak).
    import textwrap
    import tracemalloc

    pyerr_match = re.search(r"<<'PYERR'[^\n]*\n(.*?)\nPYERR", script_text, re.DOTALL)
    assert pyerr_match is not None
    pyerr_body = pyerr_match.group(1)
    scanner_sources = [
        ("PYEOF", py_body[py_body.index("def _scan_stderr_api_errors"): py_body.index("def _iter_stream_lines")]),
        (
            "PYERR",
            textwrap.dedent(
                pyerr_body[
                    pyerr_body.index("                def _scan_stderr_api_errors"):
                    pyerr_body.index("                with os.fdopen(s_fd")
                ]
            ),
        ),
    ]
    prealloc = b"p" * (4 * 1024 * 1024 - 4) + b"\r[API Error: bounded-mem-test]\n"
    was_tracing = tracemalloc.is_tracing()
    if not was_tracing:
        tracemalloc.start()
    try:
        for label, src_snip in scanner_sources:
            ns_scan: dict[str, object] = {"codecs": __import__("codecs"), "signals": set(), "note": lambda _m: None}
            exec(compile(src_snip, f"scanner-{label}", "exec"), ns_scan, ns_scan)
            scan_fn = ns_scan["_scan_stderr_api_errors"]
            assert callable(scan_fn)
            base_cur, _ = tracemalloc.get_traced_memory()
            tracemalloc.reset_peak()
            scan_fn(io.BytesIO(prealloc))
            _, scan_peak = tracemalloc.get_traced_memory()
            assert "api-error" in ns_scan["signals"], label  # type: ignore[operator]
            assert (scan_peak - base_cur) < 512 * 1024, (
                f"{label} scanner delta exceeded 512 KiB: {scan_peak - base_cur}"
            )

        # Negative control: naive whole-record decode exceeds 4 MiB incremental peak!
        base_whole, _ = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        _whole = prealloc.decode("utf-8", errors="replace").split("\r")
        _, whole_peak = tracemalloc.get_traced_memory()
        assert len(_whole) == 2 and (whole_peak - base_whole) > 4 * 1024 * 1024
    finally:
        if not was_tracing:
            tracemalloc.stop()

    # 12) Pass-5 HIGH 1: Two checkers with DISTINCT private $HOME dirs and DISTINCT session IDs
    #     racing on the exact same Codex generation in one worktree -> EXACTLY ONE succeeds!
    home_x1 = tmp_path / "home-x1"
    home_x2 = tmp_path / "home-x2"
    home_x1.mkdir(mode=0o700)
    home_x2.mkdir(mode=0o700)
    cross_gen = "8888888888888888"
    cross_snap = git_dir_a / f"delegated-step4-exec-{cross_gen}.jsonl"
    cross_err = git_dir_a / f"delegated-step4-exec-{cross_gen}.jsonl.stderr"
    cross_bytes = _valid_stream_bytes("cross-home-gen")
    cross_snap.write_bytes(cross_bytes)
    cross_err.write_text("", encoding="utf-8")
    r_x1 = tmp_path / "x1.ready"
    r_x2 = tmp_path / "x2.ready"
    go_x = tmp_path / "x.go"
    cross_driver = tmp_path / "cross_session_driver.py"
    cross_driver.write_text(
        f"""
import fcntl, pathlib, sys, time
ready_marker = pathlib.Path(sys.argv[1])
real_flock = fcntl.flock
seen_first = [False]
def barrier_flock(fd, op):
    if op == fcntl.LOCK_EX and not seen_first[0]:
        seen_first[0] = True
        ready_marker.write_text("ready", encoding="utf-8")
        deadline = time.monotonic() + 10.0
        while not pathlib.Path({str(go_x)!r}).exists() and time.monotonic() < deadline:
            time.sleep(0.01)
    return real_flock(fd, op)
fcntl.flock = barrier_flock
sys.argv = [
    "delegated-run-check", {str(cross_snap)!r}, "0", "1", "initial", "codex", "2138",
    {str(cross_err)!r}, {str(checkout_a)!r}, "",
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
""",
        encoding="utf-8",
    )
    px1 = subprocess.Popen(
        [sys.executable, str(cross_driver), str(r_x1)],
        cwd=checkout_a,
        env={**env, "HOME": str(home_x1), "CLAUDE_CODE_SESSION_ID": "11111111-1111-4111-8111-111111111111"},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    px2 = subprocess.Popen(
        [sys.executable, str(cross_driver), str(r_x2)],
        cwd=checkout_a,
        env={**env, "HOME": str(home_x2), "CLAUDE_CODE_SESSION_ID": "22222222-2222-4222-8222-222222222222"},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    dl_x = time.monotonic() + 10.0
    while (not r_x1.exists() or not r_x2.exists()) and time.monotonic() < dl_x:
        time.sleep(0.02)
    assert r_x1.exists() and r_x2.exists()
    go_x.write_text("go", encoding="utf-8")
    ox1, ex1 = px1.communicate(timeout=15)
    ox2, ex2 = px2.communicate(timeout=15)
    assert px1.returncode == 0 and px2.returncode == 0, ex1 + ex2
    expected_cross_sha = hashlib.sha256(cross_bytes).hexdigest()
    x_winners = [o for o in (ox1, ox2) if f"SEALED_SHA256={expected_cross_sha}\n" in o]
    x_losers = [o for o in (ox1, ox2) if "SIGNALS=seal-failed\n" in o]
    assert len(x_winners) == 1 and len(x_losers) == 1, f"ox1={ox1!r} ox2={ox2!r}"
    assert "already consumed or replaced" in x_losers[0], x_losers[0]
    assert not cross_snap.exists() and not cross_err.exists()

    # 13) Pass-5 MEDIUM 1: Failed post-commit unlink of claimed snapshot still prevents replay!
    replay_gen = "7777777777777777"
    replay_snap = git_dir_a / f"delegated-step4-exec-{replay_gen}.jsonl"
    replay_err = git_dir_a / f"delegated-step4-exec-{replay_gen}.jsonl.stderr"
    replay_bytes = _valid_stream_bytes("no-replay-after-unlink-fail")
    replay_snap.write_bytes(replay_bytes)
    replay_err.write_text("", encoding="utf-8")
    unlink_fail_driver = tmp_path / "unlink_fail_driver.py"
    unlink_fail_driver.write_text(
        f"""
import pathlib, sys
real_unlink = pathlib.Path.unlink
def fail_claimed_unlink(self, missing_ok=False):
    if ".claimed-" in self.name:
        raise OSError("simulated read-only post-commit unlink failure")
    return real_unlink(self, missing_ok=missing_ok)
pathlib.Path.unlink = fail_claimed_unlink
sys.argv = [
    "delegated-run-check", {str(replay_snap)!r}, "0", "1", "initial", "codex", "2138",
    {str(replay_err)!r}, {str(checkout_a)!r}, "",
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
""",
        encoding="utf-8",
    )
    r_uf = subprocess.run(
        [sys.executable, str(unlink_fail_driver)],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_uf.returncode == 0
    assert f"SEALED_SHA256={hashlib.sha256(replay_bytes).hexdigest()}\n" in r_uf.stdout
    assert not replay_snap.exists() and not replay_err.exists(), "original snapshot still present for replay!"
    claimed_leftovers = list(git_dir_a.glob(f".delegated-step4-exec-{replay_gen}.*.claimed-*"))
    assert len(claimed_leftovers) == 1
    # Pass-6 HIGH 1: Attempting to seal the retained .claimed- snapshot from another private home MUST fail!
    r_replay_claim = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(claimed_leftovers[0]), "0", "--lane", "codex", "--expect-tools",
            "--worktree", str(checkout_a), "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_a,
        env={**env, "HOME": str(home_x2)},
        capture_output=True, text=True, check=False,
    )
    assert r_replay_claim.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_replay_claim.stdout
    assert "internal claimed codex snapshot" in r_replay_claim.stdout
    claimed_leftovers[0].unlink(missing_ok=True)

    # 14) Pass-5 MEDIUM 2 + Pass-6 HIGH 3: Root-safe injected EACCES opening nonempty stdout STILL
    #     inspects paired fatal stderr (with fault witness + fault-disabled positive control)!
    unreadable_out = tmp_path / "unreadable-nonempty.jsonl"
    unreadable_out.write_bytes(_valid_stream_bytes("cannot-read-me"))
    unreadable_err = tmp_path / "unreadable-nonempty.jsonl.stderr"
    unreadable_err.write_text(
        "[API Error: endpoint-down-while-stdout-unreadable]\n"
        "[API Error: later-retry-error-must-not-overwrite-first]\n",
        encoding="utf-8",
    )
    eacces_witness = tmp_path / "eacces.witness"
    wrap_eacces_bin = tmp_path / "wrap-eacces-bin"
    wrap_eacces_bin.mkdir()
    py_eacces_wrap = wrap_eacces_bin / "python3"
    py_eacces_wrap.write_text(
        f"""#!{sys.executable}
import builtins, errno, pathlib, sys
src = sys.stdin.read()
args = sys.argv[1:]
if args and args[0] == "-I":
    args = args[1:]
if args and args[0] == "-":
    args = args[1:]
real_open = builtins.open
def fault_open(file, *a, **kw):
    if pathlib.Path(file).name == {unreadable_out.name!r}:
        pathlib.Path({str(eacces_witness)!r}).write_text("hit", encoding="utf-8")
        raise PermissionError(errno.EACCES, "injected EACCES opening stdout")
    return real_open(file, *a, **kw)
builtins.open = fault_open
sys.argv = ["-"] + args
exec(compile(src, "<wrapped-eacces>", "exec"), {{}})
""",
        encoding="utf-8",
    )
    py_eacces_wrap.chmod(0o755)
    r_unr = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(unreadable_out), "0", "--lane", "qwen", "--expect-tools",
            "--stderr", str(unreadable_err),
        ],
        cwd=checkout_a,
        env={**env, "PATH": f"{wrap_eacces_bin}{os.pathsep}{env['PATH']}"},
        capture_output=True, text=True, check=False,
    )
    assert eacces_witness.is_file(), "EACCES fault was not reached"
    assert r_unr.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: output-unreadable" in r_unr.stdout
    assert "DELEGATED_RUN_SIGNAL: api-error" in r_unr.stdout
    assert "endpoint-down-while-stdout-unreadable" in r_unr.stdout
    assert "later-retry-error-must-not-overwrite-first" not in r_unr.stdout
    # Positive control without fault: only api-error (no output-unreadable).
    r_unr_ctrl = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(unreadable_out), "0", "--lane", "qwen", "--expect-tools",
            "--stderr", str(unreadable_err),
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_unr_ctrl.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: api-error" in r_unr_ctrl.stdout
    assert "DELEGATED_RUN_SIGNAL: output-unreadable" not in r_unr_ctrl.stdout
    if os.geteuid() != 0:
        unreadable_out.chmod(0o000)
        try:
            r_unr_perm = subprocess.run(
                [
                    "bash", str(RUN_CHECK), str(unreadable_out), "0", "--lane", "qwen", "--expect-tools",
                    "--stderr", str(unreadable_err),
                ],
                cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
            )
            assert r_unr_perm.returncode == 1
            assert "DELEGATED_RUN_SIGNAL: output-unreadable" in r_unr_perm.stdout
            assert "DELEGATED_RUN_SIGNAL: api-error" in r_unr_perm.stdout
        finally:
            unreadable_out.chmod(0o600)

    # 15) Pass-6 HIGH 2: Managed state capture from home_x1 submitted under home_x2 MUST fail closed!
    g_other_state = _state_dir(home_x1, git_dir_a, "gemma", "2138", session_id)
    g_other_state.mkdir(parents=True, mode=0o700, exist_ok=True)
    g_other_out = g_other_state / "active-exec.jsonl"
    g_other_err = g_other_state / "active-exec.jsonl.stderr"
    g_other_out.write_bytes(_valid_stream_bytes("other-home-gemma"))
    g_other_err.write_text("[API Error: fatal-in-home-x1]\n", encoding="utf-8")
    r_cross_home = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(g_other_out), "0", "--lane", "gemma", "--expect-tools",
            "--worktree", str(checkout_b), "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_b,
        env={**env, "HOME": str(home_x2)},
        capture_output=True, text=True, check=False,
    )
    assert r_cross_home.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_cross_home.stdout
    assert "DELEGATED_RUN_EVENTS: 0" in r_cross_home.stdout
    # And empty stdout + home_x1 fatal stderr submitted under home_x2 MUST refuse without attributing api-error!
    g_other_empty = tmp_path / "empty-for-home2.jsonl"
    g_other_empty.write_bytes(b"")
    r_cross_home_err = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(g_other_empty), "0", "--lane", "gemma", "--expect-tools",
            "--stderr", str(g_other_err), "--worktree", str(checkout_b),
            "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_b,
        env={**env, "HOME": str(home_x2)},
        capture_output=True, text=True, check=False,
    )
    assert r_cross_home_err.returncode == 1
    assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_cross_home_err.stdout
    assert "DELEGATED_RUN_SIGNAL: api-error" not in r_cross_home_err.stdout

    # 16) Pass-6 MEDIUM 1: State-fs unlink failure during rollback STILL restores the claimed Codex snapshot!
    rb_gen = "6666666666666666"
    rb_snap = git_dir_a / f"delegated-step4-exec-{rb_gen}.jsonl"
    rb_err = git_dir_a / f"delegated-step4-exec-{rb_gen}.jsonl.stderr"
    rb_snap.write_bytes(_valid_stream_bytes("restore-me-on-ro-state"))
    rb_err.write_text("", encoding="utf-8")
    rb_driver = tmp_path / "rb_ro_state.py"
    rb_driver.write_text(
        f"""
import os, pathlib, sys
real_replace = os.replace
real_unlink = pathlib.Path.unlink
def fail_tally_pub(src, dst):
    if pathlib.Path(dst).name == "review-tally" and ".tmp-" in pathlib.Path(src).name:
        raise OSError("simulated EROFS publishing review-tally")
    return real_replace(src, dst)
def fail_state_unlink(self, missing_ok=False):
    if ".tmp-" in self.name or ".bak-" in self.name:
        raise OSError("simulated EROFS unlinking state staging file")
    return real_unlink(self, missing_ok=missing_ok)
os.replace = fail_tally_pub
pathlib.Path.unlink = fail_state_unlink
sys.argv = [
    "delegated-run-check", {str(rb_snap)!r}, "0", "1", "initial", "codex", "2138",
    {str(rb_err)!r}, {str(checkout_a)!r}, "",
]
exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
""",
        encoding="utf-8",
    )
    r_rb = subprocess.run(
        [sys.executable, str(rb_driver)],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_rb.returncode == 0
    assert "SIGNALS=seal-failed\n" in r_rb.stdout
    assert rb_snap.is_file() and rb_err.is_file(), "claimed snapshot was NOT restored after state-fs unlink fault!"
    assert "ROLLBACK_WARNING=rollback incomplete" in r_rb.stdout
    rb_snap.unlink(missing_ok=True)
    rb_err.unlink(missing_ok=True)
    (state_a / ".seal-in-progress").unlink(missing_ok=True)

    # 17) Pass-6 MEDIUM 3 + Pass-7 MEDIUM 1 + Pass-8 MEDIUM 1: Enrolled checkouts whose directory
    #     names end in space, CR, LF, or raw non-UTF-8 POSIX bytes preserve exact pathname bytes
    #     (both explicit --worktree and implicit cwd) and enforce enrolled retry history!
    sp_base = tmp_path / "tricky-name-roots"
    suffixes: list[str] = [" ", "\r", "\n"]
    raw_probe_dir = sp_base / os.fsdecode(b"probe-\xff")
    try:
        raw_probe_dir.mkdir(parents=True)
    except OSError:
        pass
    else:
        raw_probe_dir.rmdir()
        suffixes.append(os.fsdecode(b"\xff"))
    for idx_name, suffix in enumerate(suffixes):
        sp_checkout = sp_base / f"case{idx_name}" / f"repo{suffix}"
        sp_checkout.mkdir(parents=True)
        sp_env = isolated_git_environment()
        sp_env["HOME"] = str(home)
        sp_env["CLAUDE_CODE_SESSION_ID"] = session_id
        init_disposable_repository(sp_checkout, environment=sp_env)
        (sp_checkout / "docs" / "measurements" / "counter-model").mkdir(parents=True)
        (sp_checkout / "docs" / "measurements" / "counter-model" / ".keep").write_text("", encoding="utf-8")
        _git(sp_checkout, sp_env, "add", "-A")
        _git(sp_checkout, sp_env, "commit", "-m", f"enrolled tricky dir {idx_name}")
        sp_stream = tmp_path / f"tricky-retry-{idx_name}.jsonl"
        sp_stream.write_bytes(_valid_stream_bytes(f"tricky-retry-{idx_name}"))
        Path(f"{sp_stream}.stderr").write_text("", encoding="utf-8")
        for extra_wt in (["--worktree", str(sp_checkout)], []):
            r_sp = subprocess.run(
                [
                    "bash", str(RUN_CHECK), str(sp_stream), "0", "--lane", "qwen", "--expect-tools",
                    "--stderr", f"{sp_stream}.stderr", *extra_wt,
                    "--seal-state", "retry", "--issue", "2138",
                ],
                cwd=sp_checkout, env=sp_env, capture_output=True, text=True, check=False,
            )
            assert r_sp.returncode == 1
            assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_sp.stdout
            assert "missing review history for enrolled retry" in r_sp.stdout
        # Also exercise PYERR (empty stdout + declared fatal stderr) for tricky/non-UTF-8 paths!
        sp_empty = tmp_path / f"tricky-empty-{idx_name}.jsonl"
        sp_empty.write_bytes(b"")
        sp_empty_err = Path(f"{sp_empty}.stderr")
        sp_empty_err.write_text(f"[API Error: tricky-pyerr-fatal-{idx_name}]\n", encoding="utf-8")
        r_sp_err = subprocess.run(
            [
                "bash", str(RUN_CHECK), str(sp_empty), "0", "--lane", "qwen", "--expect-tools",
                "--stderr", str(sp_empty_err), "--worktree", str(sp_checkout),
                "--seal-state", "initial", "--issue", "2138",
            ],
            cwd=sp_checkout, env=sp_env, capture_output=True, text=True, check=False,
        )
        assert r_sp_err.returncode == 1
        assert "DELEGATED_RUN_SIGNAL: api-error" in r_sp_err.stdout
        assert f"tricky-pyerr-fatal-{idx_name}" in r_sp_err.stdout
        assert "DELEGATED_RUN_SIGNAL: seal-failed" not in r_sp_err.stdout

    # 18) Pass-7 MEDIUM 2: Case-folded spellings of reserved Codex snapshots, internal .claimed-
    #     files, and managed state directories are rejected before parsing (and on case-insensitive
    #     filesystems an alternate-case alias pointing to a real lowercase .claimed- file is refused).
    case_gen = "5555555555555555"
    for alt_name in (
        f".Delegated-step4-exec-{case_gen}.jsonl.claimed-bbbbbbbbbbbbbbbb",
        f".delegated-\u017ftep4-exec-{case_gen}.jsonl.claimed-bbbbbbbbbbbbbbbb",
        f"Delegated-step4-exec-{case_gen}.jsonl",
        f"delegated-step4-exec-{case_gen}.JSONL",
    ):
        alt_snap = git_dir_a / alt_name
        alt_err = git_dir_a / f"{alt_name}.stderr"
        alt_snap.write_bytes(_valid_stream_bytes("case-folded-snap"))
        alt_err.write_text("", encoding="utf-8")
        try:
            r_alt = subprocess.run(
                [
                    "bash", str(RUN_CHECK), str(alt_snap), "0", "--lane", "codex", "--expect-tools",
                    "--stderr", str(alt_err), "--worktree", str(checkout_a),
                    "--seal-state", "initial", "--issue", "2138",
                ],
                cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
            )
            assert r_alt.returncode == 1
            assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_alt.stdout
            assert "DELEGATED_RUN_EVENTS: 0" in r_alt.stdout
        finally:
            alt_snap.unlink(missing_ok=True)
            alt_err.unlink(missing_ok=True)
    # Case-folded managed state directories from another home (ASCII + Unicode U+017F long s):
    for alt_parent, alt_leaf in (
        ("CPP-DELEGATED-AUTO", "Gemma-Issue-2138-0123456789abcdef"),
        ("cpp-delegated-auto", "gemma-i\u017f\u017fue-2138-0123456789abcdef"),
    ):
        alt_state = home_x1 / ".cache" / alt_parent / alt_leaf
        alt_state.mkdir(parents=True, exist_ok=True)
        alt_state_out = alt_state / "active-exec.jsonl"
        alt_state_err = alt_state / "active-exec.jsonl.stderr"
        alt_state_out.write_bytes(_valid_stream_bytes("case-folded-state"))
        alt_state_err.write_text("[API Error: folded-state-err]\n", encoding="utf-8")
        r_alt_state = subprocess.run(
            [
                "bash", str(RUN_CHECK), str(alt_state_out), "0", "--lane", "gemma", "--expect-tools",
                "--worktree", str(checkout_b), "--seal-state", "initial", "--issue", "2138",
            ],
            cwd=checkout_b,
            env={**env, "HOME": str(home_x2)},
            capture_output=True, text=True, check=False,
        )
        assert r_alt_state.returncode == 1
        assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_alt_state.stdout
        assert "DELEGATED_RUN_EVENTS: 0" in r_alt_state.stdout
        # Also exercise PYERR (empty stdout + foreign case-folded managed stderr) -> seal-failed without api-error!
        alt_empty = tmp_path / f"alt-empty-{alt_leaf}.jsonl"
        alt_empty.write_bytes(b"")
        r_alt_pyerr = subprocess.run(
            [
                "bash", str(RUN_CHECK), str(alt_empty), "0", "--lane", "gemma", "--expect-tools",
                "--stderr", str(alt_state_err), "--worktree", str(checkout_b),
                "--seal-state", "initial", "--issue", "2138",
            ],
            cwd=checkout_b,
            env={**env, "HOME": str(home_x2)},
            capture_output=True, text=True, check=False,
        )
        assert r_alt_pyerr.returncode == 1
        assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_alt_pyerr.stdout
        assert "DELEGATED_RUN_SIGNAL: api-error" not in r_alt_pyerr.stdout
    # Capability-gated check for case-insensitive filesystems (e.g. macOS APFS):
    ci_probe = tmp_path / "case_probe_lower"
    ci_probe.write_text("x", encoding="utf-8")
    if (tmp_path / "CASE_PROBE_LOWER").exists():
        real_claimed = git_dir_a / f".delegated-step4-exec-{case_gen}.jsonl.claimed-cccccccccccccccc"
        real_claimed.write_bytes(_valid_stream_bytes("real-claimed-ci"))
        try:
            alias_claimed = git_dir_a / f".Delegated-step4-exec-{case_gen}.jsonl.claimed-cccccccccccccccc"
            r_ci_alias = subprocess.run(
                [
                    "bash", str(RUN_CHECK), str(alias_claimed), "0", "--lane", "codex", "--expect-tools",
                    "--worktree", str(checkout_a), "--seal-state", "initial", "--issue", "2138",
                ],
                cwd=checkout_a,
                env={**env, "HOME": str(home_x2)},
                capture_output=True, text=True, check=False,
            )
            assert r_ci_alias.returncode == 1
            assert "DELEGATED_RUN_SIGNAL: seal-failed" in r_ci_alias.stdout
        finally:
            real_claimed.unlink(missing_ok=True)

    # 19) Pass-7 MEDIUM 3: KeyboardInterrupt immediately after os.rename(orig_src, claimed_src)
    #     restores the claimed snapshot cleanly so it is never stranded uncommitted!
    ki_gen = "4444444444444444"
    ki_snap = git_dir_a / f"delegated-step4-exec-{ki_gen}.jsonl"
    ki_err = git_dir_a / f"delegated-step4-exec-{ki_gen}.jsonl.stderr"
    ki_bytes = _valid_stream_bytes("interrupt-right-after-rename")
    ki_snap.write_bytes(ki_bytes)
    ki_err.write_text("", encoding="utf-8")
    ki_rename_witness = tmp_path / "ki_rename.witness"
    ki_rename_driver = tmp_path / "ki_rename_driver.py"
    ki_rename_driver.write_text(
        f"""
import os, pathlib, sys
real_rename = os.rename
hit = [False]
def interrupt_after_claim_rename(src, dst):
    real_rename(src, dst)
    if not hit[0] and ".claimed-" in pathlib.Path(dst).name:
        hit[0] = True
        pathlib.Path({str(ki_rename_witness)!r}).write_text("renamed", encoding="utf-8")
        raise KeyboardInterrupt("simulated SIGINT immediately after claim rename")
os.rename = interrupt_after_claim_rename
sys.argv = [
    "delegated-run-check", {str(ki_snap)!r}, "0", "1", "initial", "codex", "2138",
    {str(ki_err)!r}, {str(checkout_a)!r}, "",
]
try:
    exec(compile(pathlib.Path({str(py_file)!r}).read_text(encoding="utf-8"), {str(py_file)!r}, "exec"), {{}})
except KeyboardInterrupt:
    sys.exit(130)
""",
        encoding="utf-8",
    )
    r_ki_ren = subprocess.run([sys.executable, str(ki_rename_driver)], cwd=checkout_a, env=env, check=False)
    assert r_ki_ren.returncode == 130
    assert ki_rename_witness.is_file(), "claim rename fault was not reached"
    assert ki_snap.is_file(), "KeyboardInterrupt right after claim rename stranded the snapshot!"
    assert not list(git_dir_a.glob(f".delegated-step4-exec-{ki_gen}.*.claimed-*"))
    # Resubmitting the restored snapshot now succeeds cleanly!
    r_ki_resubmit = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(ki_snap), "0", "--lane", "codex", "--expect-tools",
            "--stderr", str(ki_err), "--worktree", str(checkout_a),
            "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_a, env=env, capture_output=True, text=True, check=False,
    )
    assert r_ki_resubmit.returncode == 0, r_ki_resubmit.stdout + r_ki_resubmit.stderr
    assert f"DELEGATED_RUN_SEALED_SHA256: {hashlib.sha256(ki_bytes).hexdigest()}" in r_ki_resubmit.stdout
    assert not ki_snap.exists() and not ki_err.exists()

    # 20) Pass-9 MEDIUM 1: Benign error-item notice containing non-ASCII + unpaired surrogate (\ud800)
    #     under a C locale MUST NOT raise UnicodeEncodeError after sealing/committing!
    enc_gen = "3333333333333333"
    enc_snap = git_dir_a / f"delegated-step4-exec-{enc_gen}.jsonl"
    enc_err = git_dir_a / f"delegated-step4-exec-{enc_gen}.jsonl.stderr"
    surrogate_line = '{"type":"item.completed","item":{"type":"error","message":"notice \\ud800 \\u2713"}}\n'
    enc_bytes = surrogate_line.encode("utf-8") + _valid_stream_bytes("unencodable-notice-seal")
    enc_snap.write_bytes(enc_bytes)
    enc_err.write_text("", encoding="utf-8")
    r_enc = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(enc_snap), "0", "--lane", "codex", "--expect-tools",
            "--stderr", str(enc_err), "--worktree", str(checkout_a),
            "--seal-state", "initial", "--issue", "2138",
        ],
        cwd=checkout_a,
        env={**env, "LC_ALL": "C", "LANG": "C"},
        capture_output=True, text=True, check=False,
    )
    assert r_enc.returncode == 0, r_enc.stdout + r_enc.stderr
    assert f"DELEGATED_RUN_SEALED_SHA256: {hashlib.sha256(enc_bytes).hexdigest()}" in r_enc.stdout
    assert (state_a / "latest-exec.jsonl").read_bytes() == enc_bytes
    assert not enc_snap.exists() and not enc_err.exists()

    # 21) Pass-9 MEDIUM 2: A consumer repo with a REGULAR FILE (not directory) at
    #     docs/measurements/counter-model is NOT treated as enrolled on retry!
    reg_wt = tmp_path / "reg-file-enrol-repo"
    reg_wt.mkdir()
    reg_env = isolated_git_environment()
    reg_env["HOME"] = str(home)
    reg_env["CLAUDE_CODE_SESSION_ID"] = session_id
    init_disposable_repository(reg_wt, environment=reg_env)
    (reg_wt / "docs" / "measurements").mkdir(parents=True)
    (reg_wt / "docs" / "measurements" / "counter-model").write_text("regular file\n", encoding="utf-8")
    _git(reg_wt, reg_env, "add", "-A")
    _git(reg_wt, reg_env, "commit", "-m", "regular file at enrolment path")
    reg_stream = tmp_path / "reg-retry.jsonl"
    reg_bytes = _valid_stream_bytes("unenrolled-regular-file-retry")
    reg_stream.write_bytes(reg_bytes)
    Path(f"{reg_stream}.stderr").write_text("", encoding="utf-8")
    r_reg = subprocess.run(
        [
            "bash", str(RUN_CHECK), str(reg_stream), "0", "--lane", "qwen", "--expect-tools",
            "--stderr", f"{reg_stream}.stderr", "--worktree", str(reg_wt),
            "--seal-state", "retry", "--issue", "2138",
        ],
        cwd=reg_wt, env=reg_env, capture_output=True, text=True, check=False,
    )
    assert r_reg.returncode == 0, r_reg.stdout + r_reg.stderr
    assert f"DELEGATED_RUN_SEALED_SHA256: {hashlib.sha256(reg_bytes).hexdigest()}" in r_reg.stdout


@pytest.mark.skipif(shutil.which("curl") is None, reason="curl is not installed in this container")
def test_lane_serveability_isolated_python_ignores_cwd_json_py(tmp_path: Path) -> None:
    """scripts/lane-serveability-check.sh invokes `python3 -I` at REQUEST, extract_error(),
    and served() so a checkout-local `json.py` cannot interfere with any of the three sites (#2138)."""
    import http.server
    import threading

    serve_script = ROOT / "scripts" / "lane-serveability-check.sh"
    work = tmp_path / "shadow-cwd"
    work.mkdir()
    (work / "json.py").write_text("raise RuntimeError('cwd json.py shadowed stdlib')\n", encoding="utf-8")

    # Negative control: non-isolated python3 in `work` crashes on the shadowing json.py.
    r_ctrl = subprocess.run(
        [sys.executable, "-c", "import json; print(json.dumps('ok'))"],
        cwd=work, capture_output=True, text=True, check=False,
    )
    assert r_ctrl.returncode != 0
    assert "shadowed stdlib" in r_ctrl.stderr

    class _StubHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            payload = json.loads(body.decode("utf-8"))
            model = payload.get("model", "")
            if model == "trigger-error":
                resp = json.dumps({"error": {"message": "stub-extract-error-429"}}).encode("utf-8")
                self.send_response(500)
            else:
                resp = json.dumps({"response": f"ok:{model}"}).encode("utf-8")
                self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # 1) Covers REQUEST encoding and served() JSON parsing with a quoted model name.
        r_serve = subprocess.run(
            [
                "bash", str(serve_script),
                "--endpoint", f"http://127.0.0.1:{port}",
                "--model", 'stub-"quoted"-model',
                "--lane", "qwen",
                "--timeout", "10",
            ],
            cwd=work, capture_output=True, text=True, check=False,
        )
        # 2) Covers extract_error() JSON parsing on a failing HTTP 500 error body.
        r_err = subprocess.run(
            [
                "bash", str(serve_script),
                "--endpoint", f"http://127.0.0.1:{port}",
                "--model", "trigger-error",
                "--lane", "qwen",
                "--timeout", "10",
            ],
            cwd=work, capture_output=True, text=True, check=False,
        )
    finally:
        server.shutdown()
        server.server_close()

    assert r_serve.returncode == 0, r_serve.stdout + r_serve.stderr
    assert "LANE_SERVE_STATUS: serving" in r_serve.stdout
    assert r_err.returncode == 1, r_err.stdout + r_err.stderr
    assert "LANE_SERVE_STATUS: dead" in r_err.stdout
    assert "LANE_SERVE_DETAIL: stub-extract-error-429" in r_err.stdout
