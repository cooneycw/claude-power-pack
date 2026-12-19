"""Negative-control runner for #2137 delta review-base scope=full refusal."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lib.disposable_git import init_disposable_repository, isolated_git_environment  # noqa: E402


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args],
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    ).strip()


def main() -> int:
    if shutil.which("git") is None:
        print("CM_DELTA_BASE: unavailable - git")
        return 3

    case_dir = Path(sys.argv[1]).resolve()
    gate = str(Path(sys.argv[2]).resolve())
    spec = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory(prefix="cm-db-ctrl-") as raw_tmp:
        tmp = Path(raw_tmp)
        home = tmp / "home"
        scratch = tmp / "tmp"
        home.mkdir()
        scratch.mkdir()
        base_env = isolated_git_environment({
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(home),
            "TMPDIR": str(scratch),
            "PYTHONPATH": str(REPO_ROOT),
        })

        repo = tmp / "repo"
        env = init_disposable_repository(
            repo, initial_branch="main", environment=base_env
        )
        (repo / "mod.py").write_text("VALUE = 0\n", encoding="utf-8")
        _git(repo, env, "add", "mod.py")
        _git(repo, env, "commit", "-qm", "base M0")
        m0 = _git(repo, env, "rev-parse", "HEAD")
        _git(repo, env, "update-ref", "refs/remotes/origin/main", m0)

        _git(repo, env, "checkout", "-qb", "issue-2137-control")
        (repo / "mod.py").write_text("VALUE = 1\n", encoding="utf-8")
        _git(repo, env, "add", "mod.py")
        _git(repo, env, "commit", "-qm", "commit C1")
        c1 = _git(repo, env, "rev-parse", "HEAD")

        (repo / "mod.py").write_text("VALUE = 2\n", encoding="utf-8")
        _git(repo, env, "add", "mod.py")
        _git(repo, env, "commit", "-qm", "commit C2")
        c2 = _git(repo, env, "rev-parse", "HEAD")

        brain = tmp / "agy-brain"
        conv_id = "21370000-1111-4222-8333-444444442137"
        logs = brain / conv_id / ".system_generated" / "logs"
        logs.mkdir(parents=True)
        (logs / "transcript_full.jsonl").write_text(
            json.dumps({
                "type": "PLANNER_RESPONSE",
                "source": "MODEL",
                "status": "DONE",
                "model": "gemini-4-carbon-high",
            })
            + "\n",
            encoding="utf-8",
        )

        codex_sessions = tmp / "codex-sessions" / "2026" / "12" / "17"
        codex_sessions.mkdir(parents=True)
        thread_id = "rev-2137-control"
        report = "## Findings\n\nNone - no defects found.\n\n## Red cases\n\nNone - no instrument changed.\n"
        exec_log = tmp / "rev-exec.jsonl"
        exec_log.write_text(
            "\n".join([
                json.dumps({"type": "thread.started", "thread_id": thread_id}),
                json.dumps({
                    "type": "item.completed",
                    "item": {"id": "cmd_1", "type": "command_execution", "exit_code": 0, "status": "completed"},
                }),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": report}}),
                json.dumps({"type": "turn.completed"}),
            ])
            + "\n",
            encoding="utf-8",
        )

        input_base = c1 if spec.get("input_base", spec["base"]) == "delta" else "origin/main"
        review_base = c1 if spec["base"] == "delta" else "origin/main"
        patch = subprocess.check_output(
            [sys.executable, gate, "review-patch", "--base", input_base, "--head", c2],
            cwd=repo,
            env=env,
            text=True,
        )
        (codex_sessions / f"rollout-2026-12-17T12-00-00-{thread_id}.jsonl").write_text(
            "\n".join([
                json.dumps({"type": "session_meta", "payload": {"id": thread_id}}),
                json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.3-astra"}}),
                json.dumps({
                    "type": "response_item",
                    "payload": {"role": "user", "content": f"<cpp-review-patch>\n{patch}</cpp-review-patch>"},
                }),
                json.dumps({
                    "type": "response_item",
                    "payload": {
                        "type": "function_call",
                        "name": "exec_command",
                        "call_id": "call-1",
                        "arguments": json.dumps({"cmd": "git rev-parse HEAD"}),
                    },
                }),
                json.dumps({
                    "type": "response_item",
                    "payload": {
                        "type": "function_call_output",
                        "call_id": "call-1",
                        "output": json.dumps({"exit_code": 0, "output": f"{c2}\n"}),
                    },
                }),
                json.dumps({
                    "type": "response_item",
                    "payload": {
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": report}],
                    },
                }),
            ])
            + "\n",
            encoding="utf-8",
        )

        before = tmp / "before.json"
        obs = tmp / "obs.json"
        scope = str(spec["scope"])
        subprocess.run(
            [sys.executable, gate, "review-tree", "--output", str(before)],
            cwd=repo,
            env=env,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                sys.executable,
                gate,
                "review-tree",
                "--before",
                str(before),
                "--output",
                str(obs),
                "--scope",
                scope,
                "--network",
                "blocked",
                "--exec-log",
                str(exec_log),
            ],
            cwd=repo,
            env=env,
            check=True,
            capture_output=True,
        )

        out_dir = repo / "docs" / "measurements" / "counter-model"
        cmd = [
            sys.executable,
            gate,
            "write",
            "--dir",
            str(out_dir),
            "--issue",
            "2137",
            "--branch",
            "issue-2137-control",
            "--status",
            "ran",
            "--implementer-agy-conversation-id",
            conv_id,
            "--agy-brain-dir",
            str(brain),
            "--reviewer-exec-log",
            str(exec_log),
            "--codex-sessions-dir",
            str(codex_sessions),
            "--review-tree",
            str(obs),
            "--scope",
            scope,
            "--review-base",
            review_base,
            "--network",
            "blocked",
            "--local-credentials",
            "absent",
            "--required",
            "--passes",
            "2",
            "--accepted",
            "1",
            "--rejected",
            "0",
            "--deferred",
            "0",
        ]
        if spec.get("skip_reason"):
            cmd.extend(["--required-review-skip-reason", str(spec["skip_reason"])])

        write_res = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, check=False)
        if write_res.returncode != 0:
            emitted = list(out_dir.glob("*.json")) if out_dir.exists() else []
            delta_base_refused = (
                spec["base"] == "delta"
                and "refuses scope=full on a delta (--since) review base" in write_res.stderr
                and c1 in write_res.stderr
            )
            delta_input_refused = (
                spec["base"] == "default"
                and spec.get("input_base") == "delta"
                and "a delta review cannot be rebound as scope=full" in write_res.stderr
            )
            if write_res.returncode == 1 and not emitted and (delta_base_refused or delta_input_refused):
                print("CM_DELTA_BASE: BAD")
                return 1
            print("CM_DELTA_BASE: UNKNOWN")
            return 2

        receipts = list(out_dir.glob("*.json"))
        if len(receipts) != 1:
            print("CM_DELTA_BASE: UNKNOWN")
            return 2
        val_res = subprocess.run(
            [sys.executable, gate, "validate", "--required", "--file", str(receipts[0])],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        enrol_res = subprocess.run(
            [sys.executable, gate, "enrolment", "--root", str(repo), "--mode", "gate"],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if val_res.returncode == 0 and enrol_res.returncode == 10:
            print("CM_DELTA_BASE: GOOD")
            return 0
        # A write that succeeded and emitted a receipt must never be credited as a write-time refusal.
        print("CM_DELTA_BASE: UNKNOWN")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
