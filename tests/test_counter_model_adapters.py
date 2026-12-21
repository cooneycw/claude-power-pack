"""Schema-5 adapter/binding controls use owned runtime-shaped evidence, no model calls."""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get("CPP_ADAPTER_TEST_SCRIPT", ROOT / "scripts/counter-model-receipt.py"))
CASES = Path(__file__).parent / "fixtures/counter_model/adapters.json"
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="artifact binding requires git")


def load():
    spec = importlib.util.spec_from_file_location("adapters", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True, stderr=subprocess.PIPE).strip()


@pytest.fixture
def evidence(tmp_path: Path):
    if shutil.which("git") is None:
        pytest.skip("artifact binding requires git")
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "fixture@example.invalid")
    git(repo, "config", "user.name", "Fixture")
    (repo / "file").write_text("before\n")
    git(repo, "add", "file")
    git(repo, "commit", "-qm", "base")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "switch", "-qc", "feature")
    (repo / "file").write_text("after\n")
    git(repo, "commit", "-qam", "change")
    head = git(repo, "rev-parse", "HEAD")
    patch = subprocess.check_output(
        [
            "git",
            "-c",
            "core.quotePath=true",
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-renames",
            "--full-index",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--binary",
            "origin/main",
            "HEAD",
            "--",
        ],
        cwd=repo,
    ).decode()
    return {"repo": repo, "head": head, "patch": patch, "tmp": tmp_path}


def runtime(
    e: dict, role: str, runtime_name: str, model: str, patch: str | None = None, probe: str | None = None,
    report: str = "## Findings\n\nNone - no defects found.",
) -> list[str]:
    if role == "reviewer":
        # Observe the fixture at review time, before a legitimate later plan
        # record commit. Do not backfill observations at receipt-write time.
        module = load()
        e["review_tree_observation"] = {
            "version": 1, "before": module.review_tree_state(e["repo"]),
            "after": module.review_tree_state(e["repo"]),
        }
    root = e["tmp"] / runtime_name
    root.mkdir(exist_ok=True)
    ident = f"fixture-{role}"
    input_text = f"<cpp-review-patch>\n{patch}</cpp-review-patch>" if patch is not None else "Review the change"
    if runtime_name == "codex":
        records = [
            {"type": "session_meta", "payload": {"id": ident}},
            {"type": "turn_context", "payload": {"model": model}},
            {
                "type": "response_item",
                "payload": {"role": "user", "content": [{"type": "input_text", "text": input_text}]},
            },
        ]
        if probe:
            records.append(
                {
                    "type": "event_msg",
                    "payload": {
                        "item": {
                            "type": "CommandExecution",
                            "command": ["/bin/bash", "-lc", "git rev-parse HEAD"],
                            "exit_code": 0,
                            "aggregated_output": probe + "\n",
                        }
                    },
                }
            )
        records.append(
            {
                "type": "response_item",
                "payload": {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": report}],
                },
            }
        )
        (root / f"rollout-{ident}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
        return [f"--{role}-thread-id", ident, "--codex-sessions-dir", str(root)]
    if runtime_name == "qwen-code":
        ident = "00000000-0000-0000-0000-00000000000" + ("1" if role == "implementer" else "2")
        stream = root / f"{role}-exec.jsonl"
        stream.write_text(
            json.dumps(
                {
                    "type": "system",
                    "subtype": "init",
                    "qwen_code_version": "0.15.10",
                    "session_id": ident,
                    "model": model,
                }
            )
            + "\n"
        )
        chats = root / "project/chats"
        chats.mkdir(parents=True, exist_ok=True)
        records = [{"type": "user", "message": {"role": "user", "parts": [{"text": input_text}]}}]
        if probe:
            records += [
                {
                    "type": "assistant",
                    "model": model,
                    "message": {
                        "role": "model",
                        "parts": [
                            {
                                "functionCall": {
                                    "id": "probe",
                                    "name": "run_shell_command",
                                    "args": {"command": "git rev-parse HEAD"},
                                }
                            }
                        ],
                    },
                },
                {
                    "type": "tool_result",
                    "message": {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "id": "probe",
                                    "name": "run_shell_command",
                                    "response": {
                                        "output": (
                                            f"Command: git rev-parse HEAD\nOutput: {probe}\n"
                                            "Error: (none)\nExit Code: 0\nSignal: 0"
                                        )
                                    },
                                }
                            }
                        ],
                    },
                    "toolCallResult": {"callId": "probe", "status": "success", "resultDisplay": probe},
                },
            ]
        records += [
            {
                "type": "assistant",
                "model": model,
                "message": {"role": "model", "parts": [{"text": report}]},
            }
        ]
        (chats / f"{ident}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
        return [f"--{role}-exec-log", str(stream), "--qwen-projects-dir", str(root)]
    if runtime_name == "opencode":
        import sqlite3

        ident = f"ses_{role}"
        path = root / "opencode.db"
        with sqlite3.connect(path) as db:
            db.execute("create table if not exists session (id text, version text)")
            db.execute("create table if not exists message (id text, session_id text, data text)")
            db.execute("insert into session values (?, ?)", (ident, "1.18.32"))
            db.execute(
                "insert into message values (?, ?, ?)",
                (role, ident, json.dumps({"role": "assistant", "providerID": "fixture", "modelID": model})),
            )
        records = [{"type": "step_start", "sessionID": ident}]
        if probe:
            records += [
                {
                    "type": "tool_use",
                    "sessionID": ident,
                    "part": {
                        "type": "tool",
                        "tool": "bash",
                        "state": {
                            "status": "completed",
                            "input": {"command": "git rev-parse HEAD"},
                            "output": probe + "\n",
                            "metadata": {"exit": 0, "truncated": False},
                        },
                    },
                }
            ]
        records += [{"type": "text", "sessionID": ident, "part": {"text": report}}]
        stream = root / f"{role}-exec.jsonl"
        stream.write_text("".join(json.dumps(r) + "\n" for r in records))
        return [f"--{role}-exec-log", str(stream), "--opencode-db", str(path)]
    records = [
        {"type": "user", "message": {"role": "user", "content": input_text}},
        {"type": "assistant", "message": {"model": model, "content": []}},
    ]
    if probe:
        records += [
            {
                "type": "assistant",
                "message": {
                    "model": model,
                    "content": [
                        {"type": "tool_use", "id": "probe", "name": "Bash", "input": {"command": "git rev-parse HEAD"}}
                    ],
                },
            },
            {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "tool_use_id": "probe", "content": probe + "\n", "is_error": False}
                    ],
                },
            },
        ]
    records += [
        {
            "type": "assistant",
            "message": {
                "model": model,
                "content": [{"type": "text", "text": report}],
            },
        }
    ]
    (root / f"{ident}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    return [f"--{role}-session-id", ident, "--claude-projects-dir", str(root)]


def write(e: dict, *args: str):
    if shutil.which("git") is None:
        pytest.skip("artifact binding requires git")
    env = os.environ.copy()
    env.pop("CODEX_THREAD_ID", None)
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    env.pop("ANTIGRAVITY_CONVERSATION_ID", None)
    if "--review-tree" not in args and "--review-tree-json" not in args:
        observation = copy.deepcopy(e["review_tree_observation"])
        scope = args[args.index("--scope") + 1] if "--scope" in args else "unverified"
        network = args[args.index("--network") + 1] if "--network" in args else "unverified"
        exec_text = None
        if "--reviewer-exec-log" in args:
            stream = Path(args[args.index("--reviewer-exec-log") + 1])
            if stream.exists() and '"thread.started"' in stream.read_text():
                exec_text = stream.read_bytes().decode("utf-8")
        observation["measurements"] = load().measured_review_labels(scope, network, exec_text)
        args = (*args, "--review-tree-json", json.dumps(observation))
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "write",
            "--dir",
            str(e["tmp"] / "out"),
            "--issue",
            "1584",
            "--branch",
            "feature",
            "--status",
            "ran",
            *args,
        ],
        cwd=e["repo"],
        env=env,
        text=True,
        capture_output=True,
    )


@requires_git
@pytest.mark.parametrize(
    "implementer,reviewer", [("codex", "claude"), ("claude", "codex"), ("codex", "codex"), ("claude", "claude")]
)
def test_independent_roles_accept_runtime_evidence(evidence, implementer, reviewer):
    e = evidence
    args = runtime(e, "implementer", implementer, "model-a")
    args += runtime(e, "reviewer", reviewer, "model-b", patch=e["patch"])
    result = write(e, *args)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["schema"] == 5
    assert load().validate(receipt) == []
    assert receipt["head"] == e["head"]
    assert receipt["reviewed_artifact"]["method"] == "captured-patch"


@requires_git
@pytest.mark.parametrize("case", json.loads(CASES.read_text())["writer"])
def test_committed_writer_boundaries(evidence, case):
    e = evidence
    patch = e["patch"]
    assert "-before\n+after\n" in patch, "negative-fixture precondition: owned changed hunk"
    model = "model-a" if case["mutation"] == "same-model" else "model-b"
    if case["mutation"] == "missing":
        patch = None
    elif case["mutation"] == "wrong-patch":
        patch = patch.replace("+after\n", "+foreign\n")
        assert patch != e["patch"], "negative-fixture precondition: foreign patch"
    implementer = "model-a"
    if case["mutation"] == "same-model-context-tag":
        # The reviewer IS the implementer; only a context-window tag differs.
        implementer, model = "model-a[1m]", "model-a"
    args = runtime(e, "implementer", "codex", implementer)
    args += runtime(e, "reviewer", "claude", model, patch=patch)
    result = write(e, *args)
    assert result.returncode != 0
    assert case["diagnostic"] in result.stderr, result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
@pytest.mark.parametrize(
    "scope,probe,success", [("full", "correct", True), ("full", "wrong", False), ("full", "missing", False)]
)
def test_runtime_head_binding(evidence, scope, probe, success):
    e = evidence
    head = e["head"] if probe == "correct" else "f" * 40 if probe == "wrong" else None
    assert head == e["head"] if success else head != e["head"], "negative-fixture precondition: HEAD probe"
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", probe=head)
    result = write(e, *args, "--scope", scope)
    assert (result.returncode == 0) == success, result.stderr


@requires_git
@pytest.mark.parametrize("implementer", ["codex", "claude", "qwen-code", "opencode"])
@pytest.mark.parametrize("reviewer", ["codex", "claude", "qwen-code", "opencode"])
@pytest.mark.parametrize("same_model", [False, True])
def test_every_supported_runtime_pair_uses_one_independence_rule(evidence, implementer, reviewer, same_model):
    e = evidence
    args = runtime(e, "implementer", implementer, "model-a")
    args += runtime(e, "reviewer", reviewer, "model-a" if same_model else "model-b", probe=e["head"])
    result = write(e, *args, "--scope", "full")
    assert (result.returncode != 0) == same_model, result.stderr
    if same_model:
        assert "overlaps" in result.stderr


@requires_git
@pytest.mark.parametrize("implementer,reviewer", [("model-a[1m]", "model-a"), ("model-a", "model-a[1m]")])
@pytest.mark.parametrize("implementer_runtime", ["claude", "codex"])
def test_a_context_window_tag_does_not_make_one_model_two(evidence, implementer_runtime, implementer, reviewer):
    """Issue #1710: `claude-x[1m]` reviewing `claude-x` is the author agreeing
    with themselves. Before the fix this pair passed the overlap check."""
    e = evidence
    args = runtime(e, "implementer", implementer_runtime, implementer)
    args += runtime(e, "reviewer", "claude", reviewer, patch=e["patch"])
    result = write(e, *args)
    assert result.returncode != 0, "a self-review was written as an independent one"
    assert "overlaps" in result.stderr, result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
def test_two_different_models_are_still_independent_when_one_carries_the_tag(evidence):
    """The other verdict: the tag is removed, the names are not merged."""
    e = evidence
    args = runtime(e, "implementer", "claude", "model-a[1m]")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    result = write(e, *args)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["implementer"] == "claude/model-a"
    assert receipt["reviewer"] == "claude/model-b"
    assert load().validate(receipt) == []


@requires_git
def test_a_reviewer_named_with_and_without_the_tag_is_one_model(evidence):
    """Issue #1710 as filed: a session that switched context mode names one
    model two ways, and was refused as an ambiguous reviewer."""
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    transcript = e["tmp"] / "claude" / "fixture-reviewer.jsonl"
    records = [json.loads(line) for line in transcript.read_text().splitlines()]
    first = next(r for r in records if r["type"] == "assistant")
    first["message"]["model"] = "model-b[1m]"
    transcript.write_text("".join(json.dumps(r) + "\n" for r in records))
    result = write(e, *args)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["reviewer"] == "claude/model-b"


@requires_git
def test_validation_refuses_a_receipt_whose_pair_differs_only_by_the_tag(evidence):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    result = write(e, *args)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    module = load()
    assert module.validate(receipt) == []
    receipt["implementer"] = "codex/model-b[1m]"
    receipt["implementer_evidence"]["models"] = ["codex/model-b[1m]"]
    assert any("reviewer overlaps an implementing model" in p for p in module.validate(receipt))


@requires_git
@pytest.mark.parametrize("case", json.loads(CASES.read_text())["validator"])
def test_committed_validator_boundaries(evidence, case):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    result = write(e, *args)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    module = load()
    assert module.validate(receipt) == []
    changed = copy.deepcopy(receipt)
    parent = changed
    for key in case["path"][:-1]:
        parent = parent[key]
    key = case["path"][-1]
    if case.get("remove"):
        assert key in parent, "negative-fixture precondition: field to remove exists"
        del parent[key]
    else:
        assert type(parent[key]) is not type(case["value"]) or parent[key] != case["value"], (
            "negative-fixture precondition: mutation changes field"
        )
        parent[key] = case["value"]
    problems = module.validate(changed)
    assert any(case["diagnostic"] in problem for problem in problems), problems


def test_all_legacy_receipts_validate_without_migration():
    module = load()
    paths = list((ROOT / "docs/measurements/counter-model").glob("*.json"))
    assert len(paths) >= 287
    for path in paths:
        assert module.validate(json.loads(path.read_text()), str(path)) == []


@requires_git
def test_shipping_cli_cannot_inherit_the_identity_test_stub(evidence, monkeypatch):
    e = evidence
    # The sole test-helper variable changes which executable THE TEST launches.
    # Production must not read it or any fixture-module marker as a bypass.
    monkeypatch.setenv("CPP_ADAPTER_TEST_SCRIPT", str(ROOT / "tests/fixtures/counter_model/identity-cli.py"))
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "fixture binding isolation")
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b")
    env = os.environ.copy()
    observation = copy.deepcopy(e["review_tree_observation"])
    observation["measurements"] = load().measured_review_labels("unverified", "unverified")
    args += ["--review-tree-json", json.dumps(observation)]
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/counter-model-receipt.py"),
            "write",
            "--dir",
            str(e["tmp"] / "out"),
            "--issue",
            "1584",
            "--branch",
            "feature",
            "--status",
            "ran",
            *args,
        ],
        cwd=e["repo"],
        env=env,
        text=True,
        capture_output=True,
    )
    assert result.returncode != 0
    assert "missing captured reviewer patch" in result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
@pytest.mark.parametrize("changed_context", [False, True])
def test_current_merge_base_binds_clean_updates_and_refuses_changed_patch(evidence, changed_context):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    repo = e["repo"]
    git(repo, "switch", "-q", "main")
    if changed_context:
        (repo / "file").write_text("main context\nbefore\n")
    else:
        (repo / "unrelated").write_text("main addition\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "main advances")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "switch", "-q", "feature")
    merged = subprocess.run(["git", "merge", "--no-edit", "main"], cwd=repo, capture_output=True)
    if merged.returncode:
        assert changed_context
        (repo / "file").write_text("main context\nafter\n")
        git(repo, "add", "file")
        git(repo, "commit", "-qm", "resolve updated context")
    fresh = subprocess.check_output(["git", "diff", "--full-index", "origin/main...HEAD"], cwd=repo).decode()
    assert (fresh != e["patch"]) == changed_context, "negative-fixture precondition: patch bytes after update"
    result = write(e, *args)
    assert (result.returncode != 0) == changed_context, result.stderr
    if changed_context:
        assert "captured reviewer patch differs" in result.stderr
    else:
        receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
        assert receipt["head"] == git(repo, "rev-parse", "HEAD")
        assert receipt["reviewed_artifact"]["base_sha"] == git(repo, "rev-parse", "origin/main")


@requires_git
@pytest.mark.parametrize("mutation", ["missing-file", "damaged", "duplicate", "typed-model", "late-probe"])
def test_unresolved_runtime_evidence_is_unknown_and_writes_nothing(evidence, mutation):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"], probe=e["head"])
    path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    original = path.read_bytes()
    assert original and path.is_file(), "negative-fixture precondition: real owned transcript exists"
    if mutation == "missing-file":
        path.unlink()
    elif mutation == "damaged":
        path.write_bytes(original + b'{"type":')
    elif mutation == "duplicate":
        duplicate = path.parent / "copy" / path.name
        duplicate.parent.mkdir()
        duplicate.write_bytes(original)
        assert len(list(path.parent.rglob(path.name))) == 2, "negative-fixture precondition: two matches"
    else:
        records = [json.loads(line) for line in original.split(b"\n") if line]
        if mutation == "typed-model":
            records = [
                {
                    "type": "user",
                    "message": {"role": "user", "content": 'The reviewer model is model-b. {"model":"model-b"}'},
                }
            ]
        else:
            # The genuine probe is now AFTER the report; it cannot bind it.
            records[-1], records[-2] = records[-2], records[-1]
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
    result = write(e, *args, "--scope", "full" if mutation == "late-probe" else "diff-only")
    assert result.returncode != 0
    assert "UNKNOWN" in result.stderr
    if mutation == "late-probe":
        assert "missing reviewer runtime HEAD probe" in result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
def test_latest_review_in_a_long_session_uses_its_own_captured_patch(evidence):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    earlier = copy.deepcopy(records)
    earlier[0]["message"]["content"] = "<cpp-review-patch>\nforeign earlier patch\n</cpp-review-patch>"
    assert earlier[0] != records[0], "negative-fixture precondition: earlier review saw another artifact"
    path.write_text("".join(json.dumps(r) + "\n" for r in earlier + records))
    result = write(e, *args)
    assert result.returncode == 0, result.stderr


@requires_git
def test_patch_producer_and_writer_share_exact_bytes_and_refuse_dirty_work(evidence):
    e = evidence
    produced = subprocess.run([sys.executable, str(SCRIPT), "review-patch"], cwd=e["repo"], capture_output=True)
    assert produced.returncode == 0, produced.stderr
    assert produced.stdout == e["patch"].encode()
    (e["repo"] / "file").write_text("dirty unreviewed work\n")
    assert git(e["repo"], "status", "--porcelain"), "negative-fixture precondition: dirty artifact"
    refused = subprocess.run([sys.executable, str(SCRIPT), "review-patch"], cwd=e["repo"], capture_output=True)
    assert refused.returncode != 0 and not refused.stdout
    assert b"implementation checkpoint" in refused.stderr


@requires_git
def test_empty_committed_diff_still_has_a_captured_artifact(evidence):
    e = evidence
    git(e["repo"], "reset", "--hard", "origin/main")
    assert git(e["repo"], "diff", "origin/main...HEAD") == "", "precondition: no branch diff"
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch="")
    result = write(e, *args)
    assert result.returncode == 0, result.stderr


@requires_git
def test_ambiguous_exec_stream_is_refused_by_writer_and_shared_identity_reader(evidence):
    e = evidence
    args = runtime(e, "implementer", "claude", "model-a")
    runtime(e, "reviewer", "codex", "model-b", patch=e["patch"])
    stream = e["tmp"] / "ambiguous-exec.jsonl"
    events = [{"type": "thread.started", "thread_id": ident} for ident in ("fixture-reviewer", "foreign-thread")]
    assert len({event["thread_id"] for event in events}) == 2, "negative-fixture precondition: two thread identities"
    stream.write_text("".join(json.dumps(event) + "\n" for event in events))
    result = write(e, *args, "--reviewer-exec-log", str(stream), "--codex-sessions-dir", str(e["tmp"] / "codex"),
                   "--scope", "diff-only")
    assert result.returncode != 0 and "unambiguous thread.started" in result.stderr
    model, pointer, error = load()._derive_reviewer_from_exec_log(stream, e["tmp"] / "codex")
    assert model is None and pointer is None and "unambiguous thread.started" in error


@requires_git
def test_a_diff_of_the_frame_reader_can_contain_its_own_delimiter_literals(evidence):
    e = evidence
    (e["repo"] / "file").write_text('reader = "</stdin>"\nclosing = "</cpp-review-patch>"\n')
    git(e["repo"], "commit", "-qam", "reader delimiter literals")
    e["patch"] = subprocess.check_output(["git", "diff", "--full-index", "origin/main...HEAD"], cwd=e["repo"]).decode()
    assert '+reader = "</stdin>"' in e["patch"], "negative-fixture precondition: diff contains a closing literal"
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    result = write(e, *args)
    assert result.returncode == 0, result.stderr


@requires_git
def test_skipped_rollout_selector_cannot_fall_back_to_an_ambient_session(evidence):
    e = evidence
    runtime(e, "implementer", "codex", "explicit-model")
    runtime(e, "ambient", "codex", "ambient-model")
    root = e["tmp"] / "codex"
    explicit = root / "rollout-fixture-implementer.jsonl"
    ambient = root / "rollout-fixture-ambient.jsonl"
    assert explicit.read_bytes() != ambient.read_bytes(), "negative-fixture precondition: distinct identities"
    env = os.environ.copy()
    env["CODEX_THREAD_ID"] = "fixture-ambient"
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    result = subprocess.run([
        sys.executable, str(SCRIPT), "write", "--dir", str(e["tmp"] / "out"), "--issue", "1584",
        "--branch", "feature", "--status", "skipped", "--reason", "reviewer-unavailable",
        "--implementer-rollout", str(explicit), "--codex-sessions-dir", str(root),
    ], cwd=e["repo"], env=env, text=True, capture_output=True)
    assert result.returncode == 2, result.stderr
    assert "--implementer-rollout requires --status ran" in result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
@pytest.mark.parametrize("role", ["implementer", "reviewer"])
def test_explicit_rollout_file_selects_either_role_without_a_sessions_root(evidence, role):
    e = evidence
    if role == "implementer":
        runtime(e, role, "codex", "model-a")
        args = runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    else:
        args = runtime(e, "implementer", "claude", "model-a")
        runtime(e, role, "codex", "model-b", patch=e["patch"])
    path = e["tmp"] / "codex" / f"rollout-fixture-{role}.jsonl"
    result = write(e, *args, f"--{role}-rollout", str(path))
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt[f"{role}_evidence"]["kind"] == "rollout"
    assert receipt[f"{role}_evidence"]["thread_id"] == f"fixture-{role}"


@requires_git
@pytest.mark.parametrize("implementer", ["codex", "claude"])
def test_codex_exec_reviewer_binds_its_runtime_captured_stdin(evidence, implementer):
    e = evidence
    args = runtime(e, "implementer", implementer, "model-a")
    runtime(e, "reviewer", "codex", "model-b", patch=e["patch"])
    path = e["tmp"] / "codex/rollout-fixture-reviewer.jsonl"
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    records[2]["payload"]["content"][0]["text"] = "Review prompt\n\n<stdin>\n" + e["patch"] + "</stdin>"
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    stream = e["tmp"] / "review-exec.jsonl"
    stream.write_text(json.dumps({"type": "thread.started", "thread_id": "fixture-reviewer"}) + "\n")
    result = write(e, *args, "--reviewer-exec-log", str(stream), "--codex-sessions-dir", str(path.parent),
                   "--scope", "diff-only")
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["reviewer_evidence"]["kind"] == "exec_log"
    assert len(receipt["reviewer_evidence"]["sources"]) == 2


@requires_git
def test_qwen_reviewer_binds_its_persisted_user_parts(evidence):
    e = evidence
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "qwen-code", "model-b", patch=e["patch"])
    result = write(e, *args, "--scope", "diff-only")
    assert result.returncode == 0, result.stderr


@requires_git
@pytest.mark.parametrize("scope", ["diff-only", "full"])
def test_a_later_report_requires_fresh_binding_evidence(evidence, scope):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b",
                    patch=e["patch"] if scope == "diff-only" else None,
                    probe=e["head"] if scope == "full" else None)
    path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    earlier = path.read_bytes()
    runtime(e, "reviewer", "claude", "model-b")
    later = path.read_bytes()
    assert b"<cpp-review-patch>" not in later and b"git rev-parse HEAD" not in later, \
        "negative-fixture precondition: later review has no fresh binding"
    assert earlier.count(b"## Findings") == later.count(b"## Findings") == 1
    path.write_bytes(earlier + later)
    result = write(e, *args, "--scope", scope)
    assert result.returncode != 0
    diagnostic = "missing captured reviewer patch" if scope == "diff-only" else "missing reviewer runtime HEAD probe"
    assert diagnostic in result.stderr, result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
def test_checkpoint_guard_sees_untracked_files_hidden_by_config(evidence):
    e = evidence
    repo = e["repo"]
    git(repo, "config", "status.showUntrackedFiles", "no")
    (repo / "uncommitted.py").write_text("implementation_not_in_the_commit = True\n")
    assert "uncommitted.py" in git(repo, "ls-files", "--others", "--exclude-standard"), \
        "negative-fixture precondition: unignored untracked implementation exists"
    assert git(repo, "status", "--porcelain") == "", "precondition: default status is blinded by config"
    result = subprocess.run([sys.executable, str(SCRIPT), "review-patch"], cwd=repo, capture_output=True)
    assert result.returncode != 0
    assert not result.stdout
    assert b"implementation checkpoint" in result.stderr


@requires_git
def test_gitlink_changes_cannot_be_hidden_or_reformatted_by_hostile_config(evidence):
    e = evidence
    repo = e["repo"]
    target_b = e["head"]
    git(repo, "reset", "--hard", "origin/main")
    target_a = git(repo, "rev-parse", "HEAD")
    (repo / "dependency").mkdir()
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{target_a},dependency")
    git(repo, "commit", "-qm", "base gitlink")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "config", "diff.ignoreSubmodules", "all")
    git(repo, "config", "diff.submodule", "log")
    old_patch = git(repo, "diff", "origin/main...HEAD")
    assert old_patch == ""
    git(repo, "update-index", "--cacheinfo", f"160000,{target_b},dependency")
    before_update = git(repo, "rev-parse", "HEAD")
    # Git 2.39 treats this gitlink-only setup as empty under the hostile config.
    # Override only this commit; retain the config for the diff and writer.
    git(repo, "-c", "diff.ignoreSubmodules=none", "commit", "-qm", "updated gitlink")
    assert git(repo, "rev-parse", "HEAD") != before_update, "precondition: gitlink setup commit advanced HEAD"
    assert target_a != target_b, "negative-fixture precondition: changed submodule target"
    assert git(repo, "diff", "--name-only", "--ignore-submodules=none", "origin/main...HEAD") == "dependency"
    assert git(repo, "diff", "origin/main...HEAD") == old_patch, "precondition: hostile config hides the gitlink delta"
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=old_patch)
    refused = write(e, *args, "--scope", "diff-only")
    assert refused.returncode != 0
    assert "captured reviewer patch differs" in refused.stderr
    produced = subprocess.run([sys.executable, str(SCRIPT), "review-patch"], cwd=repo, capture_output=True)
    assert produced.returncode == 0, produced.stderr
    assert f"-Subproject commit {target_a}".encode() in produced.stdout
    assert f"+Subproject commit {target_b}".encode() in produced.stdout
    runtime(e, "reviewer", "claude", "model-b", patch=produced.stdout.decode())
    accepted = write(e, *args, "--scope", "diff-only")
    assert accepted.returncode == 0, accepted.stderr


@requires_git
def test_artifact_binding_cannot_hide_sibling_changes_with_relative_diff_config(evidence):
    e = evidence
    root = e["repo"]
    subdir = root / "subdir"
    subdir.mkdir()
    git(root, "config", "diff.relative", "true")
    assert git(root, "diff", "--name-only", "origin/main...HEAD") == "file"
    assert git(subdir, "diff", "origin/main...HEAD") == "", "precondition: config hides changed sibling from subdir"
    e["repo"] = subdir
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch="")
    refused = write(e, *args, "--scope", "diff-only")
    assert refused.returncode != 0
    assert "captured reviewer patch differs" in refused.stderr
    runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    accepted = write(e, *args, "--scope", "diff-only")
    assert accepted.returncode == 0, accepted.stderr


@requires_git
@pytest.mark.parametrize("mutation", ["no-report", "failed-probe", "duplicate-frame"])
def test_review_evidence_boundaries_named_by_pass_one(evidence, mutation):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"], probe=e["head"])
    path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    if mutation == "no-report":
        assert "## Findings" in records[-1]["message"]["content"][0]["text"]
        records[-1]["message"]["content"][0]["text"] = "Review complete without the required report"
        diagnostic = "missing runtime review report"
    elif mutation == "failed-probe":
        result = records[-2]["message"]["content"][0]
        assert result["type"] == "tool_result" and result["is_error"] is False
        result["is_error"] = True
        diagnostic = "missing reviewer runtime HEAD probe"
    else:
        content = records[0]["message"]["content"]
        records[0]["message"]["content"] = content + "\n" + content
        assert records[0]["message"]["content"].count("<cpp-review-patch>\n") == 2
        diagnostic = "ambiguous captured reviewer patch framing"
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    refused = write(e, *args, "--scope", "full" if mutation == "failed-probe" else "diff-only")
    assert refused.returncode != 0 and diagnostic in refused.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
@pytest.mark.parametrize("runtime_name", ["qwen-code", "opencode"])
def test_a_model_changed_between_derivation_and_snapshot_is_unknown(evidence, monkeypatch, runtime_name):
    e = evidence
    flags = runtime(e, "implementer", runtime_name, "model-a")
    options = {flag.removeprefix("--").replace("-", "_"): Path(value)
               for flag, value in zip(flags[::2], flags[1::2])}
    module = load()
    if runtime_name == "qwen-code":
        transcript = next((e["tmp"] / runtime_name).rglob("*/chats/*.jsonl"))
        snapshot = module._snapshot

        def snapshot_after_model_switch(path, root=None):
            if path == transcript:
                records = [json.loads(line) for line in path.read_text().split("\n") if line]
                assistants = [r for r in records if r.get("type") == "assistant"]
                assert {r["model"] for r in assistants} == {"model-a"}, "precondition: initial model agrees"
                for record in assistants:
                    record["model"] = "changed-model"
                path.write_text("".join(json.dumps(r) + "\n" for r in records))
            return snapshot(path, root)

        monkeypatch.setattr(module, "_snapshot", snapshot_after_model_switch)
    else:
        import sqlite3
        derive = module._derive_opencode

        def derive_then_switch_model(records, path):
            result = derive(records, path)
            assert result[0] == "opencode/fixture/model-a" and result[2] is None
            with sqlite3.connect(path) as db:
                rows = db.execute("select id, data from message").fetchall()
                for ident, raw in rows:
                    message = json.loads(raw)
                    assert message["modelID"] == "model-a", "precondition: initial persisted identity agrees"
                    message["modelID"] = "changed-model"
                    db.execute("update message set data = ? where id = ?", (json.dumps(message), ident))
            return result

        monkeypatch.setattr(module, "_derive_opencode", derive_then_switch_model)
    with pytest.raises(module.EvidenceUnknown, match="changed during derivation"):
        module._adapter(SimpleNamespace(**options), "implementer")


@requires_git
@pytest.mark.parametrize("opening,closing", [("```md", "```"), ("~~~text", "~~~"),
                                             ("  ```md", "  ```"), ("````md", "`````"), ("```", "")])
@pytest.mark.parametrize("placement", ["alone", "after-report"])
def test_fenced_examples_neither_supply_nor_displace_a_review_report(evidence, opening, closing, placement):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", probe=e["head"])
    path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    example = f"{opening}\n## Findings\n\nNone - no defects found.\n{closing}"
    assert example.count("## Findings") == 1, "precondition: fenced template contains the report marker"
    if placement == "alone":
        records[-1]["message"]["content"][0]["text"] = example
    else:
        quoted = copy.deepcopy(records[-1])
        quoted["message"]["content"][0]["text"] = example
        records.append(quoted)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    result = write(e, *args, "--scope", "full")
    if placement == "alone":
        assert result.returncode != 0
        assert "missing runtime review report" in result.stderr
    else:
        assert result.returncode == 0, result.stderr


@requires_git
def test_fence_state_spans_assistant_text_parts(evidence):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", probe=e["head"])
    path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    records[-1]["message"]["content"] = [
        {"type": "text", "text": "```md\n"},
        {"type": "text", "text": "## Findings\n\nThis is a quoted example.\n"},
        {"type": "text", "text": "```\n\n## Findings\n\nNone - no defects found."},
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    result = write(e, *args, "--scope", "full")
    assert result.returncode == 0, result.stderr


@requires_git
@pytest.mark.parametrize("cpp_first", [False, True])
@pytest.mark.parametrize("split_parts", [False, True])
def test_competing_patch_frame_types_in_one_input_are_unknown(evidence, cpp_first, split_parts):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    cpp = "<cpp-review-patch>\n" + e["patch"] + "</cpp-review-patch>\n"
    other_patch = e["patch"].replace("+after\n", "+foreign\n")
    assert other_patch != e["patch"], "negative-fixture precondition: competing patches differ"
    stdin = "<stdin>\n" + other_patch + "</stdin>\n"
    frames = [cpp, stdin] if cpp_first else [stdin, cpp]
    path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    records[0]["message"]["content"] = ([{"type": "text", "text": text} for text in frames]
                                        if split_parts else "".join(frames))
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    result = write(e, *args, "--scope", "diff-only")
    assert result.returncode != 0
    assert "competing captured patch frames" in result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
@pytest.mark.parametrize("last_kind", ["stdin", "cpp-review-patch"])
@pytest.mark.parametrize("last_matches", [False, True])
def test_separate_review_inputs_select_the_latest_frame_chronologically(evidence, last_kind, last_matches):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    other = e["patch"].replace("+after\n", "+foreign\n")
    assert other != e["patch"], "negative-fixture precondition: a distinct patch"
    first_kind = "cpp-review-patch" if last_kind == "stdin" else "stdin"
    first_patch, last_patch = (other, e["patch"]) if last_matches else (e["patch"], other)
    path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    records[0]["message"]["content"] = f"<{first_kind}>\n{first_patch}</{first_kind}>"
    later_input = copy.deepcopy(records[0])
    later_input["message"]["content"] = f"<{last_kind}>\n{last_patch}</{last_kind}>"
    records.insert(-1, later_input)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    result = write(e, *args, "--scope", "diff-only")
    assert (result.returncode == 0) == last_matches, result.stderr
    if not last_matches:
        assert "captured reviewer patch differs" in result.stderr


@requires_git
@pytest.mark.parametrize("runtime_name", ["claude", "qwen-code"])
@pytest.mark.parametrize("mutation", ["missing-id", "null-id", "duplicate-pending-id"])
def test_malformed_command_linkage_cannot_supply_a_head_probe(evidence, runtime_name, mutation):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", runtime_name, "model-b", probe=e["head"])
    if runtime_name == "claude":
        path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    else:
        path = next((e["tmp"] / "qwen-code").rglob("*/chats/*.jsonl"))
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    if runtime_name == "claude":
        call_index = 2
        call = records[call_index]["message"]["content"][0]
        result = records[call_index + 1]["message"]["content"][0]
        if mutation in ("missing-id", "null-id"):
            assert call.pop("id") == result.pop("tool_use_id") == "probe"
            if mutation == "null-id":
                call["id"] = result["tool_use_id"] = None
        else:
            earlier = copy.deepcopy(records[call_index])
            earlier["message"]["content"][0]["input"]["command"] = "echo an-untrusted-head"
            records.insert(call_index, earlier)
    else:
        call_index = 1
        call = records[call_index]["message"]["parts"][0]["functionCall"]
        result_record = records[call_index + 1]
        response = result_record["message"]["parts"][0]["functionResponse"]
        if mutation in ("missing-id", "null-id"):
            assert call.pop("id") == response.pop("id") == result_record["toolCallResult"].pop("callId") == "probe"
            if mutation == "null-id":
                call["id"] = response["id"] = result_record["toolCallResult"]["callId"] = None
        else:
            earlier = copy.deepcopy(records[call_index])
            earlier["message"]["parts"][0]["functionCall"]["args"]["command"] = "echo an-untrusted-head"
            records.insert(call_index, earlier)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    result = write(e, *args, "--scope", "full")
    assert result.returncode != 0
    assert "UNKNOWN" in result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
@pytest.mark.parametrize("runtime_name", ["claude", "qwen-code"])
def test_resolved_command_ids_can_be_reused_sequentially(evidence, runtime_name):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", runtime_name, "model-b", probe=e["head"])
    if runtime_name == "claude":
        path = e["tmp"] / "claude/fixture-reviewer.jsonl"
        call_index = 2
    else:
        path = next((e["tmp"] / "qwen-code").rglob("*/chats/*.jsonl"))
        call_index = 1
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    completed_pair = copy.deepcopy(records[call_index:call_index + 2])
    records[-1:-1] = completed_pair
    result_parts = ("tool_use_id" if runtime_name == "claude" else "callId")
    assert result_parts in json.dumps(completed_pair), "precondition: reused id has a preceding completed result"
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    result = write(e, *args, "--scope", "full")
    assert result.returncode == 0, result.stderr


@requires_git
@pytest.mark.parametrize("role", ["implementer", "reviewer"])
@pytest.mark.parametrize("selector", ["thread_id", "exec_log"])
@pytest.mark.parametrize("mutation", ["mismatch", "suffix-only", "missing", "duplicate"])
def test_codex_selection_requires_its_own_session_identity(evidence, role, selector, mutation):
    e = evidence
    if role == "implementer":
        runtime(e, role, "codex", "model-a")
        args = runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    else:
        args = runtime(e, "implementer", "claude", "model-a")
        runtime(e, role, "codex", "model-b", patch=e["patch"])
    ident = f"fixture-{role}"
    root = e["tmp"] / "codex"
    path = root / f"rollout-{ident}.jsonl"
    records = [json.loads(line) for line in path.read_text().split("\n") if line]
    assert records[0]["payload"]["id"] == ident, "precondition: original session identity matches"
    if mutation in ("mismatch", "suffix-only"):
        records[0]["payload"]["id"] = "other-" + ident
        if mutation == "suffix-only":
            path.unlink()
            path = root / f"rollout-other-{ident}.jsonl"
            assert path.name.endswith(ident + ".jsonl"), "precondition: only a suffix collision remains"
    elif mutation == "missing":
        records.pop(0)
    else:
        records.insert(0, copy.deepcopy(records[0]))
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    assert len(list(root.glob("*.jsonl"))) == 1, "precondition: unique candidate, not duplicate-file refusal"
    if selector == "thread_id":
        args += [f"--{role}-thread-id", ident]
    else:
        stream = e["tmp"] / "selected-exec.jsonl"
        stream.write_text(json.dumps({"type": "thread.started", "thread_id": ident}) + "\n")
        args += [f"--{role}-exec-log", str(stream)]
    result = write(e, *args, "--codex-sessions-dir", str(root), "--scope", "diff-only")
    assert result.returncode != 0
    assert "session_meta" in result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


NATIVE_HEAD = Path(__file__).parent / "fixtures/counter_model/native-codex-head.json"
CUSTOM_EXEC = Path(__file__).parent / "fixtures/counter_model/codex-custom-exec.captured.json"
SCHEMA_EXEC = Path(__file__).parent / "fixtures/counter_model/codex-custom-exec.schema-0.166.json"
UNFRAMED_USER = Path(__file__).parent / "fixtures/counter_model/codex-unframed-user.constructed.json"


CAPTURED_USER = Path(__file__).parent / "fixtures/counter_model/codex-unframed-user.captured.json"


def codex_review_inputs(e: dict, texts: list[str], fixture: Path = UNFRAMED_USER) -> None:
    """Substitute owned patch text in an explicitly labelled #1600 envelope."""
    path = e["tmp"] / "codex/rollout-fixture-reviewer.jsonl"
    records = [json.loads(line) for line in path.read_text().splitlines()]
    template = json.loads(fixture.read_text())["record"]
    inputs = []
    for text in texts:
        record = copy.deepcopy(template)
        record["payload"]["content"][0]["text"] = text
        inputs.append(record)
    records[2:-1] = inputs
    path.write_text("".join(json.dumps(record) + "\n" for record in records))


@requires_git
@pytest.mark.parametrize("shape", ["raw-exact", "one-byte", "prefix", "superset", "framed-exact", "framed-wrong"])
@pytest.mark.parametrize("user_fixture", [UNFRAMED_USER, CAPTURED_USER], ids=["constructed", "captured-redacted"])
def test_codex_stdin_requires_the_exact_canonical_patch(evidence, shape, user_fixture):
    e = evidence
    patch = e["patch"]
    assert "+after\n" in patch, "negative-fixture precondition: owned changed line"
    captured = patch
    if shape == "one-byte":
        captured = patch.replace("+after\n", "+afteR\n")
        assert len(captured.encode()) == len(patch.encode()) and captured != patch
    elif shape == "prefix":
        captured = patch[:-1]
        assert patch.startswith(captured) and len(captured) < len(patch)
    elif shape == "superset":
        captured = "Review instructions\n" + patch + "Extra context\n"
        assert patch in captured and len(captured) > len(patch)
    elif shape == "framed-wrong":
        other = patch.replace("+after\n", "+foreign\n")
        assert other != patch, "negative-fixture precondition: framed patch differs"
        captured = "<cpp-review-patch>\n" + other + "</cpp-review-patch>"
    elif shape == "framed-exact":
        captured = "<cpp-review-patch>\n" + patch + "</cpp-review-patch>"
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "codex", "model-b")
    codex_review_inputs(e, [captured], user_fixture)
    result = write(e, *args, "--scope", "diff-only")
    expected = shape in ("raw-exact", "framed-exact")
    assert (result.returncode == 0) == expected, result.stderr
    if expected:
        receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
        assert receipt["reviewed_artifact"]["method"] == "captured-patch"
        assert receipt["reviewed_artifact"]["target_head"] == e["head"]
    else:
        assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
@pytest.mark.parametrize("raw_last", [False, True])
def test_exact_raw_input_does_not_override_a_later_wrong_frame(evidence, raw_last):
    e = evidence
    other = e["patch"].replace("+after\n", "+foreign\n")
    assert other != e["patch"], "negative-fixture precondition: distinct framed artifact"
    framed = "<cpp-review-patch>\n" + other + "</cpp-review-patch>"
    inputs = [framed, e["patch"]] if raw_last else [e["patch"], framed]
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "codex", "model-b")
    codex_review_inputs(e, inputs)
    result = write(e, *args, "--scope", "diff-only")
    assert (result.returncode == 0) == raw_last, result.stderr
    if not raw_last:
        assert "captured reviewer patch differs" in result.stderr


@requires_git
@pytest.mark.parametrize("framed", [False, True])
def test_empty_diff_keeps_requiring_explicit_framing(evidence, framed):
    e = evidence
    git(e["repo"], "reset", "--hard", "origin/main")
    e["head"] = git(e["repo"], "rev-parse", "HEAD")
    assert git(e["repo"], "diff", "origin/main...HEAD") == "", "precondition: empty canonical diff"
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "codex", "model-b")
    codex_review_inputs(e, ["<cpp-review-patch>\n</cpp-review-patch>" if framed else ""])
    result = write(e, *args, "--scope", "diff-only")
    assert (result.returncode == 0) == framed, result.stderr


@requires_git
def test_unframed_equivalence_is_limited_to_codex(evidence):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", patch=e["patch"])
    path = e["tmp"] / "claude/fixture-reviewer.jsonl"
    records = [json.loads(line) for line in path.read_text().splitlines()]
    records[0]["message"]["content"] = e["patch"]
    path.write_text("".join(json.dumps(record) + "\n" for record in records))
    result = write(e, *args, "--scope", "diff-only")
    assert result.returncode != 0
    assert "missing captured reviewer patch" in result.stderr
    assert not list((e["tmp"] / "out").glob("*.json"))


@pytest.mark.parametrize("mutation", ["none", "failed", "missing-exit", "text-exit"])
def test_captured_native_codex_head_result(mutation):
    records = json.loads(NATIVE_HEAD.read_text())
    item = records[0]["payload"]["item"]
    if mutation == "failed":
        item["exit_code"] = 1
    elif mutation == "missing-exit":
        del item["exit_code"]
    elif mutation == "text-exit":
        item["exit_code"] = "0"
    commands = load()._review_commands(records, "codex")
    if mutation == "none":
        assert commands == [("git rev-parse HEAD", "f85ca34546f4ec9b0b1827064778cfd886353eab\n")]
    else:
        assert commands == []


@requires_git
@pytest.mark.parametrize("failed", [False, True])
def test_native_codex_event_shape_through_receipt_writer(evidence, failed):
    e = evidence
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "codex", "model-b")
    rollout = e["tmp"] / "codex/rollout-fixture-reviewer.jsonl"
    records = [json.loads(line) for line in rollout.read_text().splitlines()]
    captured = json.loads(NATIVE_HEAD.read_text())[0]
    # Only the command output is adapted to this owned repository's HEAD.
    # These surrounding model/report records are synthetic, not a live review.
    captured["payload"]["item"]["aggregated_output"] = e["head"] + "\n"
    if failed:
        captured["payload"]["item"]["exit_code"] = 1
    records.insert(-1, captured)
    rollout.write_text("".join(json.dumps(record) + "\n" for record in records))
    result = write(e, *args, "--scope", "full")
    assert (result.returncode == 0) == (not failed), result.stderr
    if failed:
        assert "HEAD probe" in result.stderr


@pytest.mark.parametrize("mutation", [
    "none", "no-probe", "wrong-head", "failed", "unlinked", "prose", "quoted-code", "conditional",
])
@pytest.mark.parametrize("custom_fixture", [CUSTOM_EXEC, SCHEMA_EXEC], ids=["captured-0.164", "schema-0.166"])
def test_captured_custom_exec_through_receipt_writer(evidence, mutation, custom_fixture):
    e = evidence
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "codex", "model-b")
    rollout = e["tmp"] / "codex/rollout-fixture-reviewer.jsonl"
    records = [json.loads(line) for line in rollout.read_text().splitlines()]
    captured = json.loads(custom_fixture.read_text())["records"]
    assert all(r["type"] == "response_item" for r in captured), \
        "precondition: custom-only evidence cannot rely on native CommandExecution events"
    result = json.loads(captured[1]["payload"]["output"][1]["text"])
    result["output"] = e["head"] + "\n"
    if mutation == "wrong-head":
        result["output"] = "0" * 40 + "\n"
        assert result["output"].strip() != e["head"], "negative-fixture precondition: foreign head"
    elif mutation == "failed":
        result["exit_code"] = 1
        assert result["exit_code"] != 0, "negative-fixture precondition: failed shell probe"
    elif mutation == "unlinked":
        captured[1]["payload"]["call_id"] = "foreign-call"
        assert captured[0]["payload"]["call_id"] != captured[1]["payload"]["call_id"]
    captured[1]["payload"]["output"][1]["text"] = json.dumps(result)
    if mutation == "no-probe":
        captured = []
        assert not captured, "negative-fixture precondition: no command evidence"
    elif mutation == "prose":
        captured = [{"type": "response_item", "payload": {"role": "assistant", "content": [
            {"type": "output_text", "text": json.dumps(captured)}
        ]}}]
        assert all(r["payload"].get("role") == "assistant" for r in captured)
    elif mutation == "quoted-code":
        captured[0]["payload"]["input"] = "text(" + json.dumps(captured[0]["payload"]["input"]) + ");"
        assert captured[0]["payload"]["input"].startswith('text("')
    elif mutation == "conditional":
        captured[0]["payload"]["input"] = "if (false) {" + captured[0]["payload"]["input"] + "}"
        assert captured[0]["payload"]["input"].startswith("if (false)")
    records[-1:-1] = captured
    rollout.write_text("".join(json.dumps(record) + "\n" for record in records))
    written = write(e, *args, "--scope", "full")
    if mutation == "none":
        assert written.returncode == 0, written.stderr
        receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
        assert receipt["reviewed_artifact"]["method"] == "runtime-head"
        assert receipt["reviewed_artifact"]["target_head"] == e["head"]
        assert load().validate(receipt) == []
    else:
        assert written.returncode != 0
        assert ("different head" if mutation == "wrong-head" else "HEAD probe") in written.stderr
        assert not list((e["tmp"] / "out").glob("*.json"))


@pytest.mark.parametrize("mutation", [
    "none", "quoted-key", "missing-exit", "text-exit", "bool-exit", "missing-result",
    "output-first", "duplicate-call", "duplicate-unsupported", "duplicate-other-name",
    "unsupported-first", "extra-output", "different-tool", "different-name",
    "transformed-result", "malformed-args", "running",
])
def test_custom_exec_requires_unambiguous_completed_result(mutation):
    records = json.loads(CUSTOM_EXEC.read_text())["records"]
    original = copy.deepcopy(records)
    call, output = records[0]["payload"], records[1]["payload"]
    result = json.loads(output["output"][1]["text"])
    if mutation == "quoted-key":
        call["input"] = call["input"].replace('cmd:', '"cmd":')
    elif mutation == "missing-exit":
        del result["exit_code"]
    elif mutation in ("text-exit", "bool-exit"):
        result["exit_code"] = "0" if mutation == "text-exit" else False
    elif mutation == "missing-result":
        records.pop()
    elif mutation == "output-first":
        records.reverse()
    elif mutation == "duplicate-call":
        records.insert(1, copy.deepcopy(records[0]))
    elif mutation in ("duplicate-unsupported", "duplicate-other-name", "unsupported-first"):
        duplicate = copy.deepcopy(records[0])
        if mutation == "duplicate-other-name":
            duplicate["payload"]["name"] = "other"
        else:
            duplicate["payload"]["input"] = 'text("not a shell call")'
        records.insert(0 if mutation == "unsupported-first" else 1, duplicate)
    elif mutation == "extra-output":
        output["output"].append(copy.deepcopy(output["output"][1]))
    elif mutation == "different-tool":
        call["input"] = call["input"].replace("tools.exec_command", "tools.other")
    elif mutation == "different-name":
        call["name"] = "other"
    elif mutation == "transformed-result":
        call["input"] = 'await tools.exec_command({cmd:"false"});text({exit_code:0,output:"forged"});'
    elif mutation == "malformed-args":
        call["input"] = call["input"].replace('cmd:', 'cmd: variable +')
    elif mutation == "running":
        output["output"][0]["text"] = "Script running with cell ID 123\n"
    output["output"][1]["text"] = json.dumps(result)
    if mutation != "none":
        assert records != original, "negative-fixture precondition: runtime evidence was altered"
    if mutation in ("duplicate-call", "duplicate-unsupported", "duplicate-other-name", "unsupported-first"):
        module = load()
        with pytest.raises(module.EvidenceUnknown, match="duplicate pending"):
            module._review_commands(records, "codex")
    else:
        commands = load()._review_commands(records, "codex")
        expected = [("git rev-parse HEAD", "587d6546bc1c0d02cc1fbe79b49c3ae5855634d5\n")]
        assert commands == (expected if mutation in ("none", "quoted-key") else [])


def test_schema_custom_only_rollout_supplies_the_head_probe():
    records = json.loads(SCHEMA_EXEC.read_text())["records"]
    assert [record["payload"]["type"] for record in records] == ["custom_tool_call", "custom_tool_call_output"], \
        "precondition: schema-derived fragment has no native event or prose evidence"
    assert load()._review_commands(records, "codex") == [
        ("git rev-parse HEAD", "1111111111111111111111111111111111111111\n")
    ]


# #1747: possible equivalence blocks a claim of independence; source names stay raw.
CLAUDE_INDEPENDENCE_CASES = json.loads(
    (ROOT / "tests/fixtures/counter_model/claude_independence.json").read_text()
)


@requires_git
@pytest.mark.parametrize("case", CLAUDE_INDEPENDENCE_CASES, ids=lambda c: c["name"])
def test_claude_spelling_independence_at_write_time(evidence, case):
    e = evidence
    impl_runtime, impl_model = case["implementer"].split("/", 1)
    rev_runtime, rev_model = case["reviewer"].split("/", 1)
    assert impl_model != rev_model, "fixture targets differing model spellings"
    args = runtime(e, "implementer", impl_runtime, impl_model)
    args += runtime(e, "reviewer", rev_runtime, rev_model, patch=e["patch"])
    result = write(e, *args)
    if case["refuse"]:
        assert result.returncode != 0, result.stdout + result.stderr
        assert "equivalence is not established" in result.stderr
        assert "independence cannot be claimed" in result.stderr
        for identity in (case["implementer"], case["reviewer"]):
            assert load()._bare_model(identity) in result.stderr
        assert not list((e["tmp"] / "out").glob("*.json"))
    else:
        assert result.returncode == 0, result.stderr
        receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
        assert receipt["implementer"] == load()._bare_model(case["implementer"])
        assert receipt["reviewer"] == load()._bare_model(case["reviewer"])
        assert load().validate(receipt) == []


@requires_git
@pytest.mark.parametrize("case", CLAUDE_INDEPENDENCE_CASES, ids=lambda c: c["name"])
def test_claude_spelling_independence_in_schema5_validation(evidence, case):
    e = evidence
    args = runtime(e, "implementer", case["implementer"].split("/", 1)[0], "model-a")
    args += runtime(e, "reviewer", case["reviewer"].split("/", 1)[0], "model-b", patch=e["patch"])
    result = write(e, *args)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    module = load()
    assert module.validate(receipt) == []
    # Preserve a valid schema-5 fixture while changing only its role identities.
    for role in ("implementer", "reviewer"):
        identity = case[role]
        receipt[role] = identity
        receipt[f"{role}_evidence"]["models"] = [identity]
    # The adapter independence check is called directly so the generic check
    # cannot hide a missing comparison at this separate site.
    adapter_problems = module._validate_adapters(
        receipt, "controlled", [receipt["implementer"]], receipt["reviewer"]
    )
    collisions = [p for p in adapter_problems if "overlaps an implementing model" in p]
    assert bool(collisions) == case["refuse"], adapter_problems
    if case["refuse"]:
        assert any("equivalence is not established" in p for p in collisions)
        assert any("independence cannot be claimed" in p for p in collisions)
    else:
        assert adapter_problems == []


@pytest.mark.parametrize("case", CLAUDE_INDEPENDENCE_CASES, ids=lambda c: c["name"])
def test_claude_spelling_independence_in_legacy_validation(case):
    module = load()
    legacy = json.loads((ROOT / "docs/measurements/counter-model/2026-09-15T173825Z-issue-934.json").read_text())
    assert module.validate(legacy) == []
    legacy.update(implementer=case["implementer"], reviewer=case["reviewer"])
    problems = module.validate(legacy)
    assert bool(problems) == case["refuse"], problems
    if case["refuse"]:
        assert any("equivalence is not established" in p for p in problems)
        assert any("independence cannot be claimed" in p for p in problems)


# ---------------------------------------------------------------------------
# Issue #1862: a fix that touches only the plan record does not force another
# review pass. The writer binds the REVIEWED head and records the move; any
# other path after the reviewed head is refused exactly as before.
# ---------------------------------------------------------------------------


def _commit_path(repo: Path, rel: str, text: str) -> str:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git(repo, "add", rel)
    git(repo, "commit", "-qm", f"touch {rel}")
    return git(repo, "rev-parse", "HEAD")


def _reviewed_then(e: dict, scope: str, *later: str) -> tuple[list[str], str]:
    """Review the fixture head, then commit each `later` path after it."""
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b",
                    patch=e["patch"] if scope == "diff-only" else None,
                    probe=e["head"] if scope == "full" else None)
    tip = e["head"]
    for rel in later:
        tip = _commit_path(e["repo"], rel, f"after review: {rel}\n")
    return args, tip


@requires_git
@pytest.mark.parametrize("scope", ["full", "diff-only"])
def test_plan_record_only_commits_after_review_bind_the_reviewed_head(evidence, scope):
    """POSITIVE: commits after the reviewed head touch only issue 1584's plan
    record files. Before #1862 this was refused and cost a new review pass."""
    e = evidence
    args, tip = _reviewed_then(e, scope, "docs/flow-runs/issue-1584.md",
                               "docs/flow-runs/issue-1584.lanes-demonstrated.md")
    assert tip != e["head"], "precondition: HEAD moved past the reviewed commit"
    result = write(e, *args, "--scope", scope)
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["head"] == e["head"], "the receipt names the REVIEWED head, not the tip"
    artifact = receipt["reviewed_artifact"]
    assert artifact["target_head"] == e["head"]
    assert artifact["plan_record_move"] == {
        "head": tip,
        "paths": ["docs/flow-runs/issue-1584.lanes-demonstrated.md", "docs/flow-runs/issue-1584.md"],
    }
    assert load().validate(receipt) == []


@requires_git
@pytest.mark.parametrize("scope", ["full", "diff-only"])
@pytest.mark.parametrize("later", [
    # NEGATIVE CONTROL: the same branch with one non-plan line after the reviewed head.
    ("docs/flow-runs/issue-1584.md", "file"),
    # Another issue's plan record is not this issue's plan record.
    ("docs/flow-runs/issue-999.md",),
    # A neighbour of the closed set, not a member: the set is not a glob.
    ("docs/flow-runs/issue-1584.notes.md",),
], ids=["non-plan-line", "other-issue-record", "near-miss-name"])
def test_any_other_path_after_the_reviewed_head_still_needs_review(evidence, scope, later):
    e = evidence
    args, tip = _reviewed_then(e, scope, *later)
    result = write(e, *args, "--scope", scope)
    assert result.returncode != 0, result.stdout
    assert "outside issue #1584's plan record" in result.stderr, result.stderr
    assert later[-1] in result.stderr, "the refusal names the path that needs review"
    assert not list((e["tmp"] / "out").glob("*.json"))


@requires_git
def test_no_move_records_no_plan_record_move(evidence):
    e = evidence
    args, _ = _reviewed_then(e, "full")
    result = write(e, *args, "--scope", "full")
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert "plan_record_move" not in receipt["reviewed_artifact"]


@requires_git
@pytest.mark.parametrize("mutation", ["foreign-path", "same-head", "empty-paths", "short-head"])
def test_validate_refuses_a_hand_built_plan_record_move(evidence, mutation):
    e = evidence
    args, tip = _reviewed_then(e, "full", "docs/flow-runs/issue-1584.md")
    assert write(e, *args, "--scope", "full").returncode == 0
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    module = load()
    assert module.validate(receipt) == [], "precondition: the written receipt is valid"
    move = receipt["reviewed_artifact"]["plan_record_move"]
    if mutation == "foreign-path":
        move["paths"] = sorted(move["paths"] + ["scripts/anything.py"])
    elif mutation == "same-head":
        move["head"] = receipt["head"]
    elif mutation == "empty-paths":
        move["paths"] = []
    else:
        move["head"] = tip[:7]
    problems = module.validate(receipt)
    assert any("plan_record_move" in p for p in problems), problems


def test_plan_record_set_matches_flow_plan_record():
    """The closed set is named once, in the writer; this pins it to the paths
    flow-plan-record.py actually writes, so neither can drift alone."""
    spec = importlib.util.spec_from_file_location("fpr", ROOT / "scripts/flow-plan-record.py")
    fpr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fpr)
    assert load().plan_record_paths("1862") == frozenset(
        {fpr.record_rel("1862"), fpr.snapshot_rel("1862"), fpr.demonstrated_rel("1862")}
    )


@requires_git
def test_a_raw_native_codex_capture_binds_across_a_plan_record_move(evidence):
    """Review finding (#1862 pass 1): native Codex persists the patch unframed.
    The raw form must match an earlier head's patch too, or a plan-only fix
    still costs a pass on that transport."""
    e = evidence
    args = runtime(e, "implementer", "claude", "model-a")
    args += runtime(e, "reviewer", "codex", "model-b", patch=e["patch"])
    rollout = e["tmp"] / "codex/rollout-fixture-reviewer.jsonl"
    records = [json.loads(line) for line in rollout.read_text().splitlines()]
    records[2]["payload"]["content"][0]["text"] = e["patch"]
    rollout.write_text("".join(json.dumps(r) + "\n" for r in records))
    assert "<cpp-review-patch>" not in rollout.read_text(), "precondition: the capture is unframed"
    tip = _commit_path(e["repo"], "docs/flow-runs/issue-1584.md", "lane row\n")
    result = write(e, *args, "--scope", "diff-only")
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["head"] == e["head"]
    assert receipt["reviewed_artifact"]["plan_record_move"]["head"] == tip


@requires_git
@pytest.mark.parametrize("scope", ["full", "diff-only"])
def test_a_non_utf8_filename_does_not_break_a_current_head_receipt(evidence, scope):
    """Review finding (#1862 pass 1): Git allows filenames that are not UTF-8.
    A receipt for the current tip must not depend on decoding history names."""
    e = evidence
    repo = e["repo"]
    git(repo, "reset", "-q", "--hard", "origin/main")
    (repo / "file").write_text("after\n")
    git(repo, "commit", "-qam", "change")
    # The odd name is in the TIP commit, so the first diff any history walk
    # reads contains it.
    odd = b"non-utf8-\xff.txt"
    with open(os.path.join(os.fsencode(repo), odd), "wb") as handle:
        handle.write(b"x\n")
    subprocess.check_call([b"git", b"add", odd], cwd=repo)
    git(repo, "commit", "-qm", "odd name")
    head = git(repo, "rev-parse", "HEAD")
    patch = subprocess.check_output(
        [sys.executable, str(SCRIPT), "review-patch"], cwd=repo).decode("utf-8", "surrogateescape")
    with pytest.raises(UnicodeDecodeError):
        subprocess.check_output(["git", "diff", "--name-only", "-z", "HEAD^", "HEAD"], cwd=repo).decode()
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b",
                    patch=patch if scope == "diff-only" else None,
                    probe=head if scope == "full" else None)
    result = write(e, *args, "--scope", scope)
    assert result.returncode == 0, result.stderr


@requires_git
@pytest.mark.parametrize("paths", [[{}], ["docs/flow-runs/issue-1584.md", 1], "docs/flow-runs/issue-1584.md"])
def test_validate_reports_malformed_move_paths_instead_of_raising(evidence, paths):
    """Review finding (#1862 pass 1): a malformed element must be a reported
    problem, not a TypeError that aborts the corpus check."""
    e = evidence
    args, _ = _reviewed_then(e, "full", "docs/flow-runs/issue-1584.md")
    assert write(e, *args, "--scope", "full").returncode == 0
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    receipt["reviewed_artifact"]["plan_record_move"]["paths"] = paths
    problems = load().validate(receipt)
    assert any("plan_record_move paths" in p for p in problems), problems


@requires_git
@pytest.mark.parametrize("reviewer", ["codex", "claude", "qwen-code", "opencode"])
@pytest.mark.parametrize("case,expected", [
    ("mixed", {"correctness": 2, "edge-case": 1, "test-adequacy": 1}),
    ("missing", {"unstated": 1}),
    ("clean", {}),
])
def test_schema5_persists_selected_report_kinds(evidence, reviewer, case, expected):
    e = evidence
    report = (Path(__file__).parent / f"fixtures/counter_model/kinds-{case}.review.md").read_text()
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", reviewer, "model-b", patch=e["patch"], probe=e["head"], report=report)
    result = write(e, *args, "--scope", "full", "--passes", "3",
                   "--extra-pass-reason", "fixture three-pass review", "--accepted", str(sum(expected.values())))
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    kinds = dict.fromkeys((*load().FINDING_KINDS, "unstated"), 0)
    kinds.update(expected)
    assert receipt["counts_by_kind"] == {
        "scope": "selected_report", "report_record": receipt["reviewed_artifact"]["report_record"],
        "kinds": kinds,
    }
    # Exercise the real writer/reader seam, not a hand-written new receipt.
    spec = importlib.util.spec_from_file_location("kind_yield_reader", ROOT / "scripts/review-yield-report.py")
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    contract = (ROOT / "docs/agents/closing-report-contract.md").read_text()
    out = reader.render({"repos": {"fixture/repo": {"prs": [], "receipts": [receipt], "errors": []}}},
                        "2000-01-01", "2100-01-01", contract)
    assert "Selected-report kinds coverage: 1/1 measured; 1/1 carry counts_by_kind" in out
    assert all(f"{kind}: {count}" in out for kind, count in kinds.items())


@requires_git
@pytest.mark.parametrize("report", ["## Findings\nTruncated response", "## Findings\n- **HIGH - off-shape finding**"])
def test_unparseable_selected_report_kinds_are_unknown(evidence, report):
    e = evidence
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", probe=e["head"], report=report)
    result = write(e, *args, "--scope", "full")
    assert result.returncode == 0, result.stderr
    receipt = json.loads(next((e["tmp"] / "out").glob("*.json")).read_text())
    assert receipt["counts_by_kind"]["kinds"] is None
    assert load().selected_report_kind_counts(receipt) is None
    assert load().validate(receipt) == []


@pytest.mark.parametrize("field,value", [
    ("scope", "cumulative"), ("report_record", 0), ("report_record", True),
    ("kinds", {"correctness": -1}), ("kinds", {"correctness": True}),
])
def test_selected_kind_field_validator_refuses_malformed(field, value):
    receipt = json.loads((ROOT / "tests/fixtures/review-yield-report/three-pass-selected-report.json").read_text())
    assert load().validate(receipt) == []
    receipt["counts_by_kind"][field] = value
    assert any("counts_by_kind" in problem for problem in load().validate(receipt))


def test_pre_kind_schema5_receipt_still_validates():
    receipt = json.loads((ROOT / "tests/fixtures/review-yield-report/pre-kind-schema5-receipt.json").read_text())
    assert "counts_by_kind" not in receipt and receipt["schema"] == 5
    assert load().validate(receipt) == []
    assert load().selected_report_kind_counts(receipt) is None


@requires_git
@pytest.mark.parametrize("accepted", [0, 1, 2, 3])
def test_disposition_floor_on_write_and_validate(evidence, accepted):
    e = evidence
    report = (ROOT / "tests/fixtures/counter_model/kinds-mixed.review.md").read_text()
    assert len(load().parse_review(report)[1]) == 4
    args = runtime(e, "implementer", "codex", "model-a")
    args += runtime(e, "reviewer", "claude", "model-b", probe=e["head"], report=report)
    # Even a backdated new write cannot claim the historical exception.
    if accepted == 0:
        args += ["--at", "2026-12-20T13:08:33Z"]
    result = write(e, *args, "--scope", "full", "--accepted", str(accepted), "--rejected", "1", "--deferred", "1")
    files = list((e["tmp"] / "out").glob("*.json"))
    if accepted < 2:
        assert result.returncode == load().EXIT_INVALID and "disposition" in result.stderr
        assert not files
    else:
        assert result.returncode == 0, result.stderr
        receipt = json.loads(files[0].read_text())
        assert load().validate(receipt) == []
        receipt["counts"]["accepted"] = 1
        assert any("disposition" in problem for problem in load().validate(receipt))


def test_disposition_floor_preserves_historical_2146():
    path = ROOT / "docs/measurements/counter-model/2026-12-20T130833Z-issue-2146.json"
    receipt = json.loads(path.read_text())
    assert sum(receipt["counts"].values()) == 0
    assert sum(receipt["counts_by_kind"]["kinds"].values()) == 7
    assert load().validate(receipt) == []
    receipt["recorded_at"] = "2026-12-20T16:48:28Z"
    assert any("disposition" in problem for problem in load().validate(receipt))
