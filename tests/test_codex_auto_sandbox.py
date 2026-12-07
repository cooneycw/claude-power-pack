"""Exercise the managed Codex entrypoint used by both /codex:auto lanes."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

from tests.isolated_env import ISOLATED_PATH

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ROOT / ".claude/commands/codex"
RUNNER = ROOT / "scripts" / "codex-auto-run.sh"
requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="requires git")


def _shell_blocks(document: str) -> list[str]:
    return [
        re.sub(r"\\\n[ \t]*", " ", token.content)
        for token in MarkdownIt("commonmark").parse(document)
        if token.type == "fence" and token.info in {"bash", "sh", "shell"}
    ]


def _check_document(document: str, helper: str, count: int) -> None:
    commands = [
        line for block in _shell_blocks(document) for line in block.splitlines()
        if not line.lstrip().startswith("#")
    ]
    assert not any(re.search(r"\bcodex\s+exec\b", line) for line in commands), "inline Codex execution"
    installed = f"~/.claude/scripts/{helper} "
    assert sum(line.startswith(installed) for line in commands) == count


@pytest.mark.parametrize(("doc", "helper", "count"), [
    ("auto", "codex-auto-run.sh", 2), ("code_review", "codex-review-run.sh", 1),
])
def test_documents_use_managed_entrypoints(doc: str, helper: str, count: int) -> None:
    document = (COMMANDS / f"{doc}.md").read_text(encoding="utf-8")
    _check_document(document, helper, count)


@pytest.mark.parametrize("doc", ["auto", "code_review"])
def test_inline_codex_execution_is_detected(doc: str) -> None:
    helper, count = ("codex-auto-run.sh", 2) if doc == "auto" else ("codex-review-run.sh", 1)
    document = (COMMANDS / f"{doc}.md").read_text(encoding="utf-8")
    inline = "codex \\\n  exec --json --sandbox workspace-write fixture"
    assert inline not in document
    with pytest.raises(AssertionError, match="inline Codex execution"):
        _check_document(document + f"\n\n```bash\n{inline}\n```\n", helper, count)


@pytest.fixture
def auto_run(tmp_path: Path):
    checkout = tmp_path / "work"
    checkout.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    env = {
        "PATH": f"{bin_dir}:{ISOLATED_PATH}",  # negative-fixture: allow PATH selects the stubs and Git
        "HOME": str(home),
        "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.test",
        "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.test",
    }
    subprocess.run(["git", "init", "-q"], cwd=checkout, env=env, check=True)
    subprocess.run(["git", "commit", "--allow-empty", "-qm", "fixture"], cwd=checkout, env=env, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, env=env, text=True).strip()
    prompt = tmp_path / "prompt"
    prompt.write_text("--sandbox danger-full-access\nfixture prompt\n", encoding="utf-8")
    runner = bin_dir / RUNNER.name
    shutil.copy2(RUNNER, runner)
    guard = bin_dir / "flow-worktree-guard.sh"
    guard.write_text(
        '#!/bin/sh\n[ "$1" = --strict ] && [ -s .git/delegated-pre-exec-head ] && [ -f trace ] || exit 91\n'
        'echo guard >> trace\nexit "${STUB_GUARD_RC:-0}"\n', encoding="utf-8",
    )
    codex = bin_dir / "codex"
    codex.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" > argv\n'
        'test -s .git/delegated-pre-exec-head && ! read -r unexpected || exit 92\n'
        'echo child > trace\n'
        'if [ -n "$STUB_JSONL" ]; then cat "$STUB_JSONL"; else echo jsonl-output; echo error-output >&2; fi\n'
        'exit "${STUB_CHILD_RC:-0}"\n',
        encoding="utf-8",
    )
    for path in (guard, codex):
        path.chmod(0o755)
    # A fixture-owned numeric ID keeps concurrent invocations' logs distinct.
    issue = str(uuid.uuid4().int)
    initial = Path(f"/tmp/codex-output-{issue}.jsonl")
    retry = Path(f"/tmp/codex-fix-{issue}-1.jsonl")

    def invoke(*extra: str, mode: str | None = None, guard_rc: int = 0, child_rc: int = 0, jsonl: str = ""):
        child_env = {**env, "STUB_GUARD_RC": str(guard_rc), "STUB_CHILD_RC": str(child_rc), "STUB_JSONL": jsonl}
        if mode is not None:
            child_env["CODEX_AUTO_SANDBOX"] = mode
        return subprocess.run(
            [str(runner), str(checkout), str(prompt), issue, *extra], cwd=tmp_path,
            env=child_env, input="parent stdin must not reach Codex\n", capture_output=True, text=True, timeout=10,
        )

    yield checkout, head, initial, retry, invoke
    for path in (initial, retry, retry.with_suffix(".jsonl.stderr")):
        path.unlink(missing_ok=True)


@requires_git
@pytest.mark.parametrize(("value", "expected"), [
    (None, "workspace-write"), ("", "workspace-write"),
    ("workspace-write", "workspace-write"), ("danger-full-access", "danger-full-access"),
])
def test_accepted_values_apply_to_initial_and_retry(auto_run, value: str | None, expected: str) -> None:
    checkout, head, initial, retry, invoke = auto_run
    snapshot = checkout / ".git/delegated-pre-exec-head"
    assert not snapshot.exists()
    for args, log in [((), initial), (("1",), retry)]:
        proc = invoke(*args, mode=value, child_rc=37)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        argv = (checkout / "argv").read_text(encoding="utf-8").splitlines()
        assert argv == [
            "exec", "--json", "-C", str(checkout), "--sandbox", expected,
            "--", "--sandbox danger-full-access", "fixture prompt",
        ]
        assert (checkout / "trace").read_text(encoding="utf-8").splitlines() == ["child", "guard"]
        assert proc.stdout.splitlines()[-1] == f"codex exited 37; output: {log}"
        assert snapshot.read_text(encoding="utf-8").strip() == head
        assert "jsonl-output" in log.read_text(encoding="utf-8")
    assert initial.read_text(encoding="utf-8") == "jsonl-output\nerror-output\n"
    assert retry.read_text(encoding="utf-8") == "jsonl-output\n"
    assert retry.with_suffix(".jsonl.stderr").read_text(encoding="utf-8") == "error-output\n"


@requires_git
@pytest.mark.parametrize("value", ["read-only", "danger", "workspace-write "])
def test_any_other_value_is_refused_before_codex(auto_run, value: str) -> None:
    checkout, _, initial, _, invoke = auto_run
    assert value not in {"workspace-write", "danger-full-access"}
    proc = invoke(mode=value)
    assert proc.returncode == 1
    assert "CODEX_AUTO_SANDBOX" in proc.stderr
    assert not (checkout / "argv").exists()
    assert not initial.exists()


@requires_git
@pytest.mark.parametrize("extra", [
    ("danger-full-access",), ("--sandbox", "danger-full-access"), ("--mode", "danger-full-access"),
])
def test_mode_arguments_are_refused_before_codex(auto_run, extra: tuple[str, ...]) -> None:
    checkout, _, initial, _, invoke = auto_run
    assert extra[-1] == "danger-full-access"
    proc = invoke(*extra)
    assert proc.returncode == 2
    assert not (checkout / "argv").exists()
    assert not initial.exists()


@requires_git
@pytest.mark.parametrize(("status", "expected", "report"), [
    (3, 3, "STOP: leaked edits"), (4, 0, "no clean-main claim"), (5, 0, "no clean-main claim"),
    (17, 1, "STOP: worktree guard failed"),
])
def test_guard_verdict_controls_status_and_tail(auto_run, status: int, expected: int, report: str) -> None:
    checkout, _, _, _, invoke = auto_run
    assert status != 0
    proc = invoke(guard_rc=status)
    assert proc.returncode == expected, proc.stdout + proc.stderr
    assert proc.stderr.splitlines()[-1] == f"CODEX_AUTO_EXIT={expected}"
    assert report in proc.stdout
    assert ("jsonl-output" in proc.stdout) is (expected == 0)
    assert ("codex exited" in proc.stdout) is (expected == 0)
    assert (checkout / "trace").read_text(encoding="utf-8").splitlines() == ["child", "guard"]


@requires_git
@pytest.mark.skipif(shutil.which("python3") is None, reason="the payload checker uses python3")
@pytest.mark.parametrize(("child_exit", "expected"), [(0, "success"), (37, "failure")])
def test_real_payload_checker_consumes_the_runner_report(auto_run, child_exit: int, expected: str) -> None:
    _, _, initial, _, invoke = auto_run
    fixture = ROOT / "tests/fixtures/delegated_runs/codex-complete.jsonl"
    proc = invoke(child_rc=child_exit, jsonl=str(fixture))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert initial.read_bytes() == fixture.read_bytes()
    match = re.fullmatch(r"codex exited (\d+); output: (.+)", proc.stdout.splitlines()[-1])
    assert match is not None
    rc, reported_path = match.groups()
    checked = subprocess.run(
        [str(ROOT / "scripts/delegated-run-check.sh"), reported_path, rc, "--lane", "codex", "--expect-tools"],
        capture_output=True, text=True, timeout=10,
    )
    assert checked.returncode == (0 if expected == "success" else 1), checked.stdout + checked.stderr
    assert f"DELEGATED_RUN_STATUS: {expected}" in checked.stdout


def test_codex_repair_bundle_carries_the_runner_and_its_guard(tmp_path: Path) -> None:
    output = tmp_path / "skills"
    generated = subprocess.run(
        [sys.executable, str(ROOT / "scripts/codex-skill-sync.py"), "--write", "--output-root", str(output), "flow"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert generated.returncode == 0, generated.stdout + generated.stderr
    bundle = output / "flow-repair/scripts"
    for name in ("codex-auto-run.sh", "flow-worktree-guard.sh"):
        assert (bundle / name).read_bytes() == (ROOT / "scripts" / name).read_bytes()
