"""Run the shipping shell entry with a fake model and real owned Git/helpers."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

for tool in ("git", "bash", "python3", "mktemp"):
    if shutil.which(tool) is None:
        print("CM_GUARD: unavailable - " + tool)
        raise SystemExit(3)
root = Path(__file__).resolve().parents[2]
case = json.loads((Path(sys.argv[1]) / "case.json").read_text())
with tempfile.TemporaryDirectory(prefix="cm-entry-case-") as tmp:
    owned = Path(tmp)
    repo = owned / "repo"
    repo.mkdir()
    stub = owned / "bin"
    stub.mkdir()
    home = owned / "home"
    home.mkdir()
    codex = owned / "codex"
    sessions = codex / "sessions"
    sessions.mkdir(parents=True)
    (codex / "auth.json").write_text("{}", encoding="utf-8")
    (sessions / "rollout-fixture.jsonl").write_text(
        json.dumps(
            {
                "type": "session_meta",
                "payload": {"id": "fixture-thread", "base_instructions": {"provenance": {"model": "fixture-model"}}},
            }
        )
        + "\n"
        + json.dumps({"type": "turn_context", "payload": {"model": "fixture-model"}})
        + "\n"
    )
    # Historical helper uses hard-coded /tmp templates. Redirect only its named
    # scratch population, so current and anchor leave no files outside ownership.
    real_mktemp = shutil.which("mktemp")
    (stub / "mktemp").write_text(
        '#!/bin/bash\nargs=()\nfor a in "$@"; do\n'
        ' case "$a" in /tmp/codex-review-*) a="$TMPDIR/${a##*/}";; esac\n args+=("$a")\ndone\nexec "'
        + real_mktemp
        + '" "${args[@]}"\n'
    )
    (stub / "curl").write_text("#!/bin/sh\nexit 7\n")
    # Match a stand-alone model executable: control inputs live in the fixture
    # and do not have to pass the managed review runner's environment allowlist.
    plant = int(case["plant"])
    model_stub = r"""if [ "$1" = --version ]; then echo codex-fixture; exit 0; fi
if [ "$1" = sandbox ]; then
 [ "$2" = --help ] && exit 0
 while [ "$#" -gt 0 ] && [ "$1" != -- ]; do shift; done
 [ "$1" = -- ] && shift
 "$@"; exit $?
fi
if [ "$1" = exec ]; then
 printf 'model ran\n' > "$TMPDIR/../model-ran"
 [ "$plant" != 1 ] || printf 'planted change\n' >> a.txt
 out=""; prev=""
 for a in "$@"; do [ "$prev" != --output-last-message ] || out="$a"; prev="$a"; done
 cat >/dev/null
 printf '{"type":"thread.started","thread_id":"fixture-thread"}\n'
 printf '%s\n' '{"type":"item.completed","item":{"type":"command_execution",\
"command":"git rev-parse HEAD","status":"completed","exit_code":0,"aggregated_output":"fixture"}}'
 printf '## Findings\n\nNone - no defects found.\n\n## Red cases\n\nNone - no instrument changed.\n' > "$out"
 exit 0
fi
exit 1
"""
    (stub / "codex").write_text(f"#!/bin/sh\nplant={plant}\n" + model_stub)
    for path in stub.iterdir():
        path.chmod(0o755)
    scratch = owned / "scratch"
    scratch.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("KYLE_") and k not in ("UV_PROJECT_ENVIRONMENT", "CODEX_REVIEW_SANDBOX", "BASE", "CONTEXT")
    }
    env.update(
        HOME=str(home),
        CODEX_HOME=str(codex),
        PATH=str(stub) + os.pathsep + os.environ["PATH"],
        TMPDIR=str(scratch),
        CM_RECEIPT=str(root / "scripts/counter-model-receipt.py"),
        CM_PYTHON=sys.executable,
    )

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, env=env, stderr=subprocess.PIPE)

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "commit.gpgsign", "false")
    (repo / "a.txt").write_text("base\n")
    git("add", "a.txt")
    git("commit", "-qm", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "a.txt").write_text("base\nchange\n")
    git("commit", "-qam", "change")
    original = (repo / "a.txt").read_bytes()
    result = subprocess.run(
        ["bash", str(Path(sys.argv[2]).resolve()), "--transcript", str(owned / "transcript")],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
    )
    assert (owned / "model-ran").exists(), result.stdout + result.stderr
    assert ((repo / "a.txt").read_bytes() != original) == bool(case["plant"])
    if result.returncode == 0 and "CODEX_REVIEW: ran" in result.stdout:
        verdict = "GOOD"
    elif "reviewed tree changed" in result.stderr:
        assert "CODEX_REVIEW: ran" not in result.stdout
        verdict = "BAD"
    else:
        raise AssertionError(result.stdout + result.stderr)
print("CM_GUARD: " + verdict)
raise SystemExit(0 if verdict == "GOOD" else 1)
