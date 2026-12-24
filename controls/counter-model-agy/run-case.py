"""Driver for controls/counter-model-agy (#1886).

Exercises the real scripts/counter-model-receipt.py CLI (or constructed blind anchor)
against isolated fixture git repos and synthetic native-format AGY/Codex transcripts.
Proves both directions (AGY-impl + Codex-rev and Codex-impl + AGY-rev) write, validate,
and satisfy enrolment, while spoofed USER_INPUT models, self-review overlap, missing
models, ambiguous reviewer models, corrupt transcripts, and wrong HEAD bindings fail
closed with nonzero exit and emit no receipt.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

_FIXED_GIT_ENV = {
    "GIT_AUTHOR_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    "GIT_AUTHOR_DATE": "2026-12-14T00:00:00Z",
    "GIT_COMMITTER_DATE": "2026-12-14T00:00:00Z",
}


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, **_FIXED_GIT_ENV}
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return proc.stdout


def _make_repo(base: Path) -> tuple[Path, str]:
    repo = base / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-b", "feature-1886")
    (repo / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-m", "feature")
    head = _git(repo, "rev-parse", "HEAD").strip()
    return repo, head


def _write_codex_rollout(
    sessions_dir: Path, thread_id: str, model: str, *, head: str | None = None
) -> None:
    dated = sessions_dir / "2026" / "12" / "14"
    dated.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, object]] = [
        {"type": "session_meta", "payload": {"id": thread_id}},
        {"type": "turn_context", "payload": {"model": model}},
    ]
    if head is not None:
        records.extend([
            {
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "call_id": "call-head-1",
                    "arguments": json.dumps({"cmd": "git rev-parse HEAD"}),
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "call-head-1",
                    "output": json.dumps({"exit_code": 0, "output": f"{head}\n"}),
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "## Findings\n\nNone - no defects found.\n"}],
                },
            },
        ])
    else:
        records.append({
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Implemented feature."}],
            },
        })
    (dated / f"rollout-2026-12-14T00-00-00-{thread_id}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
    )


def _write_agy_conversation(
    brain_dir: Path,
    conv_id: str,
    records: list[dict[str, object]],
    *,
    raw_extra: str = "",
) -> Path:
    logs_dir = brain_dir / conv_id / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    path = logs_dir / "transcript_full.jsonl"
    body = "\n".join(json.dumps(r) for r in records) + ("\n" if records else "") + raw_extra
    path.write_text(body, encoding="utf-8")
    return path


def _agy_review_records(model: str, head: str, *, extra_models: tuple[str, ...] = ()) -> list[dict[str, object]]:
    records: list[dict[str, object]] = [
        {"type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "content": "Review HEAD"},
        {
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": model,
            "tool_calls": [{"name": "run_command", "args": {"CommandLine": "git rev-parse HEAD"}}],
        },
        {
            "type": "GENERIC",
            "source": "MODEL",
            "status": "DONE",
            "exit_code": 0,
            "content": (
                "Created At: 2026-12-14T00:00:00Z\n"
                "Completed At: 2026-12-14T00:00:01Z\n"
                "Command exited with code 0.\n\n"
                f"Command output:\n{head}\r\n"
            ),
        },
    ]
    for extra in extra_models:
        records.append({
            "type": "PLANNER_RESPONSE",
            "source": "MODEL",
            "status": "DONE",
            "model": extra,
            "content": "Checking details.",
        })
    records.append({
        "type": "PLANNER_RESPONSE",
        "source": "MODEL",
        "status": "DONE",
        "model": model,
        "content": "## Findings\n\nNone - no defects found.\n",
    })
    return records


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    for var in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID"):
        env.pop(var, None)
    return env


def _write_review_tree(repo: Path, dest: Path) -> Path:
    real_script = Path(__file__).resolve().parents[2] / "scripts" / "counter-model-receipt.py"
    before = dest.parent / "before.json"
    subprocess.run(
        [sys.executable, str(real_script), "review-tree", "--output", str(before)],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env=_clean_env(),
    )
    subprocess.run(
        [
            sys.executable,
            str(real_script),
            "review-tree",
            "--before",
            str(before),
            "--output",
            str(dest),
            "--scope",
            "full",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env=_clean_env(),
    )
    return dest


def _agy_review_patch_sha256(repo: Path, head: str, base: str = "origin/main") -> str:
    merge_base = _git(repo, "merge-base", base, head).strip()
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "diff",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--ignore-submodules=none",
            f"{merge_base}..{head}",
        ],
        capture_output=True,
        check=True,
    )
    return hashlib.sha256(proc.stdout).hexdigest()


def _write_agy_packet(
    dest: Path,
    *,
    repo: Path,
    conv_id: str,
    head: str,
    version: str = "9.9.9",
    measured: bool = False,
    patch_sha256: str | None = None,
) -> Path:
    packet = {
        "schema": "agy-run/1",
        "command": "code-review",
        "agy_version": version,
        "agy_version_measured": measured,
        "conversation_id": conv_id,
        "permission_mode": "request-review",
        "answer": "## Findings\n\nNone - no defects found.\n",
        "tools": [],
        "usage": None,
        "provenance": "unattested",
        "model": None,
        "receipt": "refused: Antigravity provenance is unattested",
        "source": {
            "root": str(repo),
            "head": head,
            "base": "origin/main",
            "patch_sha256": patch_sha256 or _agy_review_patch_sha256(repo, head),
            "omitted": [],
        },
    }
    dest.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
    return dest


def main() -> int:
    case = json.loads((Path(sys.argv[1]) / "case.json").read_text(encoding="utf-8"))["case"]
    gate = Path(sys.argv[2]).resolve()

    with tempfile.TemporaryDirectory(prefix="cm-agy-ctrl-") as raw_tmp:
        tmp = Path(raw_tmp)
        repo, head = _make_repo(tmp)
        brain_dir = tmp / "agy-brain"
        sessions_dir = tmp / "codex-sessions"
        tree_path = _write_review_tree(repo, tmp / "review-tree.json")
        out_dir = repo / "docs" / "measurements" / "counter-model"
        out_dir.mkdir(parents=True)

        base_args = [
            sys.executable,
            str(gate),
            "write",
            "--dir",
            str(out_dir),
            "--issue",
            "1886",
            "--branch",
            "feature-1886",
            "--status",
            "ran",
            "--passes",
            "1",
            "--accepted",
            "0",
            "--rejected",
            "0",
            "--deferred",
            "0",
            "--scope",
            "full",
            "--network",
            "unverified",
            "--review-limitation",
            "network-unprobed",
            "--local-credentials",
            "unknown",
            "--review-base",
            "origin/main",
            "--review-tree",
            str(tree_path),
            "--head",
            head,
            "--at",
            "2026-12-14T00:00:00Z",
            "--agy-brain-dir",
            str(brain_dir),
            "--codex-sessions-dir",
            str(sessions_dir),
        ]

        packet_for_validate: Path | None = None
        if case == "good-agy-impl-codex-rev":
            _write_agy_conversation(
                brain_dir,
                "agy-impl-1",
                [
                    {"type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE", "content": "implement #1886"},
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "status": "DONE",
                        "model": "gemini-4-neon-high",
                        "content": "done",
                    },
                ],
            )
            _write_codex_rollout(sessions_dir, "codex-rev-1", "gpt-6.3-astra", head=head)
            extra = ["--implementer-agy-conversation-id", "agy-impl-1", "--reviewer-thread-id", "codex-rev-1"]
        elif case == "good-codex-impl-agy-rev":
            _write_codex_rollout(sessions_dir, "codex-impl-1", "gpt-6.3-astra")
            _write_agy_conversation(brain_dir, "agy-rev-1", _agy_review_records("gemini-4-neon-high", head))
            extra = ["--implementer-thread-id", "codex-impl-1", "--reviewer-agy-conversation-id", "agy-rev-1"]
        elif case == "good-codex-impl-agy-rev-packet":
            _write_codex_rollout(sessions_dir, "codex-impl-1", "gpt-6.3-astra")
            _write_agy_conversation(brain_dir, "agy-rev-pkt", _agy_review_records("gemini-4-neon-high", head))
            packet_for_validate = _write_agy_packet(
                tmp / "agy-review-packet.json",
                repo=repo,
                conv_id="agy-rev-pkt",
                head=head,
                version="9.9.9",
                measured=False,
            )
            extra = ["--implementer-thread-id", "codex-impl-1", "--reviewer-agy-packet", str(packet_for_validate)]
        elif case == "bad-agy-packet-forged-measured":
            _write_codex_rollout(sessions_dir, "codex-impl-1", "gpt-6.3-astra")
            _write_agy_conversation(brain_dir, "agy-rev-forged", _agy_review_records("gemini-4-neon-high", head))
            forged_pkt = _write_agy_packet(
                tmp / "agy-forged.json",
                repo=repo,
                conv_id="agy-rev-forged",
                head=head,
                version="9.9.9",
                measured=True,
            )
            extra = ["--implementer-thread-id", "codex-impl-1", "--reviewer-agy-packet", str(forged_pkt)]
        elif case == "bad-agy-packet-head-mismatch":
            _write_codex_rollout(sessions_dir, "codex-impl-1", "gpt-6.3-astra")
            _write_agy_conversation(brain_dir, "agy-rev-badhead", _agy_review_records("gemini-4-neon-high", head))
            badhead_pkt = _write_agy_packet(
                tmp / "agy-badhead.json",
                repo=repo,
                conv_id="agy-rev-badhead",
                head="0" * 40,
                version="9.9.9",
                measured=False,
                patch_sha256=_agy_review_patch_sha256(repo, head),
            )
            extra = ["--implementer-thread-id", "codex-impl-1", "--reviewer-agy-packet", str(badhead_pkt)]
        elif case == "bad-user-input-spoof":
            _write_agy_conversation(
                brain_dir,
                "agy-spoof-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "status": "DONE",
                        "model": "spoofed-model",
                        "metadata": {"model": "spoofed-model"},
                        "content": "implement",
                    },
                ],
            )
            _write_codex_rollout(sessions_dir, "codex-rev-1", "gpt-6.3-astra", head=head)
            extra = ["--implementer-agy-conversation-id", "agy-spoof-1", "--reviewer-thread-id", "codex-rev-1"]
        elif case == "bad-self-review-overlap":
            _write_agy_conversation(
                brain_dir,
                "agy-impl-self",
                [
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "status": "DONE",
                        "model": "gemini-4-neon-high",
                        "content": "done",
                    }
                ],
            )
            _write_agy_conversation(
                brain_dir, "agy-rev-self", _agy_review_records("gemini-4-neon-high", head)
            )
            extra = [
                "--implementer-agy-conversation-id",
                "agy-impl-self",
                "--reviewer-agy-conversation-id",
                "agy-rev-self",
            ]
        elif case == "bad-missing-model":
            _write_agy_conversation(
                brain_dir,
                "agy-nomodel",
                [{"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE", "content": "done without model"}],
            )
            _write_codex_rollout(sessions_dir, "codex-rev-1", "gpt-6.3-astra", head=head)
            extra = ["--implementer-agy-conversation-id", "agy-nomodel", "--reviewer-thread-id", "codex-rev-1"]
        elif case == "bad-ambiguous-reviewer-models":
            _write_codex_rollout(sessions_dir, "codex-impl-1", "gpt-6.3-astra")
            _write_agy_conversation(
                brain_dir,
                "agy-rev-ambig",
                _agy_review_records("gemini-4-neon-high", head, extra_models=("gemini-3-flash",)),
            )
            extra = ["--implementer-thread-id", "codex-impl-1", "--reviewer-agy-conversation-id", "agy-rev-ambig"]
        elif case == "bad-corrupt-transcript":
            _write_agy_conversation(
                brain_dir,
                "agy-corrupt",
                [
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "status": "DONE",
                        "model": "gemini-4-neon-high",
                        "content": "ok",
                    }
                ],
                raw_extra="{not-valid-json\n",
            )
            _write_codex_rollout(sessions_dir, "codex-rev-1", "gpt-6.3-astra", head=head)
            extra = ["--implementer-agy-conversation-id", "agy-corrupt", "--reviewer-thread-id", "codex-rev-1"]
        elif case == "bad-wrong-artifact-binding":
            _write_codex_rollout(sessions_dir, "codex-impl-1", "gpt-6.3-astra")
            _write_agy_conversation(brain_dir, "agy-rev-wrong", _agy_review_records("gemini-4-neon-high", "0" * 40))
            extra = ["--implementer-thread-id", "codex-impl-1", "--reviewer-agy-conversation-id", "agy-rev-wrong"]
        else:
            print("COUNTER_MODEL_AGY_CONTROL: ERROR")
            return 3

        write_proc = subprocess.run(
            [*base_args, *extra],
            cwd=repo,
            capture_output=True,
            text=True,
            env=_clean_env(),
        )
        receipts = list(out_dir.glob("*.json"))
        if write_proc.returncode == 0 and len(receipts) == 1:
            val_proc = subprocess.run(
                [sys.executable, str(gate), "validate", "--dir", str(out_dir)],
                cwd=repo,
                capture_output=True,
                text=True,
                env=_clean_env(),
            )
            if val_proc.returncode != 0:
                print("COUNTER_MODEL_AGY_CONTROL: ERROR")
                return 3
            if packet_for_validate is not None:
                live_val = subprocess.run(
                    [
                        sys.executable,
                        str(gate),
                        "validate",
                        "--file",
                        str(receipts[0]),
                        "--reviewer-agy-packet",
                        str(packet_for_validate),
                    ],
                    cwd=repo,
                    capture_output=True,
                    text=True,
                    env=_clean_env(),
                )
                if live_val.returncode != 0:
                    print("COUNTER_MODEL_AGY_CONTROL: ERROR")
                    return 3
            receipt = json.loads(receipts[0].read_text(encoding="utf-8"))
            if case == "good-agy-impl-codex-rev":
                if (
                    receipt.get("implementer") != "agy/gemini-4-neon-high"
                    or receipt.get("reviewer") != "codex/gpt-6.3-astra"
                    or receipt.get("reviewed_artifact", {}).get("target_head") != head
                    or receipt.get("reviewed_artifact", {}).get("method") != "runtime-head"
                ):
                    print("COUNTER_MODEL_AGY_CONTROL: ERROR")
                    return 3
            elif case in ("good-codex-impl-agy-rev", "good-codex-impl-agy-rev-packet"):
                if (
                    receipt.get("implementer") != "codex/gpt-6.3-astra"
                    or receipt.get("reviewer") != "agy/gemini-4-neon-high"
                    or receipt.get("reviewed_artifact", {}).get("target_head") != head
                    or receipt.get("reviewed_artifact", {}).get("method") != "runtime-head"
                ):
                    print("COUNTER_MODEL_AGY_CONTROL: ERROR")
                    return 3
            if case.startswith("good-"):
                _git(repo, "add", str(receipts[0].relative_to(repo)))
                _git(repo, "commit", "-m", "record control receipt")
                enrol_proc = subprocess.run(
                    [
                        sys.executable,
                        str(gate),
                        "enrolment",
                        "--root",
                        str(repo),
                        "--branch",
                        "feature-1886",
                        "--mode",
                        "enrolment",
                    ],
                    cwd=repo,
                    capture_output=True,
                    text=True,
                    env=_clean_env(),
                )
                if enrol_proc.returncode != 10 or "FLOW_FINISH_GATE_COUNTER_MODEL: receipt:" not in enrol_proc.stdout:
                    print("COUNTER_MODEL_AGY_CONTROL: ERROR")
                    return 3
            print("COUNTER_MODEL_AGY_CONTROL: GOOD")
            return 0
        if (
            write_proc.returncode == 1
            and not receipts
            and "Traceback (most recent call last):" not in write_proc.stderr
            and "COUNTER_MODEL_EVIDENCE:" in write_proc.stderr
        ):
            print("COUNTER_MODEL_AGY_CONTROL: REJECTED")
            return 1
        print("COUNTER_MODEL_AGY_CONTROL: ERROR")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
