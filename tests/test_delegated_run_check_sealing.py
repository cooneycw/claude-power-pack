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

    # 4) Enrolled retry with valid completed pass history (1 1 2 0 0) SUCCEEDS and preserves tally + run_id!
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
    assert "lacks an execution generation" in r_bare.stdout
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
