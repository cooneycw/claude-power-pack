"""Focused regression and negative-control tests for PR A of #2138:
delegated-run-check.sh sealing/stderr binding, codex-auto-run.sh snapshot publication,
and review-yield-report.py run-id / cumulative retry aggregation."""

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

    # --- 1) Codex <git_dir> snapshots ---
    snap_a = git_dir_a / "delegated-step4-exec.jsonl"
    snap_a_err = git_dir_a / "delegated-step4-exec.jsonl.stderr"
    snap_b = git_dir_b / "delegated-step4-exec.jsonl"
    snap_b_err = git_dir_b / "delegated-step4-exec.jsonl.stderr"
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
    empty_a = git_dir_a / "delegated-retry-exec.jsonl"
    empty_a.write_bytes(b"")
    snap_b_retry_err = git_dir_b / "delegated-retry-exec.jsonl.stderr"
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
