"""Exercise a delegated document's recorded approval boundary, not a live model."""
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def lanes_marker_text(text: str, repo) -> str:
    """Put THIS run's line where a case writes `{{LANES_MARKER}}` (#1821):
    rows count only below the line naming the run and plan approval stamped.
    No stamp (a helper older than #1821) leaves no line: nothing reads one."""
    import json
    # The runner's sanitized `env`, like every other step: an inherited GIT_DIR
    # would otherwise override -C and read another checkout's stamp.
    gd = subprocess.run(["git", "-C", str(repo), "rev-parse", "--absolute-git-dir"],
                        capture_output=True, text=True, env=env).stdout.strip()
    stamp = Path(gd) / "flow-plan-lanes-42"
    marker = ""
    if gd and stamp.is_file():
        data = json.loads(stamp.read_text())
        marker = f"<!-- lanes-demonstrated run={data['run_id']} plan={data['plan_digest']} -->"
    return text.replace("{{LANES_MARKER}}", marker)


def unavailable(reason):
    print("DELEGATED_PLAN_LANES: unavailable - " + reason)
    raise SystemExit(3)


def section(text, number):
    match = re.search(rf"^### Step {number}:.*?(?=^### Step \d+:|\Z)", text, re.M | re.S)
    if match is None:
        unavailable(f"Step {number} is absent")
    return match.group(0)


def calls(text):
    """Only literal invocations in bash fences, never a comment or prose mention."""
    found = []
    for block in re.findall(r"^```bash\n(.*?)^```", text, re.M | re.S):
        if any("flow-plan-record.py declare-salvage" in line and not line.lstrip().startswith("#")
               for line in block.splitlines()):
            # These lane fixtures select no preserved work. Accept only the
            # published empty-selection block, which makes no declaration.
            # Selected salvage is executed by test_delegated_salvage.py; never
            # pretend to evaluate a different conditional here.
            expected = (
                'SALVAGE_SHA=""\n'
                'if [ -n "$SALVAGE_SHA" ]; then\n'
                '    ~/.claude/scripts/flow-plan-record.py declare-salvage 42 "$SALVAGE_SHA" --reason "<why>"\n'
                '    SALVAGE_EXIT=$?\n'
                '    [ "$SALVAGE_EXIT" -eq 0 ] || exit "$SALVAGE_EXIT"\n'
                'fi'
            )
            if block.strip() != expected:
                unavailable("unsupported salvage block")
            continue
        for line in block.splitlines():
            match = re.fullmatch(
                r'~/.claude/scripts/flow-plan-record\.py '
                r'(reconcile|read-issue|begin-run|approve|compliance) 42(?: --base "\$MERGE_BASE")?', line)
            if match:
                found.append(match.group(1))
            elif "flow-plan-record.py" in line and not line.lstrip().startswith("#"):
                unavailable("unsupported helper invocation")
    return found


driver, case_arg, candidate_arg = sys.argv[1:4]
mode = sys.argv[4] if len(sys.argv) > 4 else "approve"
if (case_mode := Path(case_arg) / "mode.txt").is_file():
    mode = case_mode.read_text().strip()
if mode not in {"approve", "compliance", "compliance-shell", "product", "final-product"}:
    unavailable("unknown mode")
if driver not in {"codex", "qwen", "gemma"}:
    unavailable("unknown driver")
case, candidate = Path(case_arg).resolve(), Path(candidate_arg).resolve()
document = candidate if candidate.suffix == ".md" else ROOT / f".claude/commands/{driver}/auto.md"
try:
    if driver == "codex" and candidate.suffix != ".md" and (ROOT / ".claude/delegated-enrollment.json").is_file():
        renderer = runpy.run_path(str(ROOT / "scripts/delegated-core-vendor.py"))
        # The inactive Codex shipping control still exercises the canonical
        # shared shipping procedure and its legacy Codex slot values.
        regions = renderer["expected"](ROOT, historical=("codex",))
        text = "\n".join(regions["codex"].values())
    else:
        text = document.read_text()
except (OSError, ValueError):
    unavailable("driver control document cannot be read")
approval_calls = calls(section(text, 3))
if not approval_calls:
    print("DELEGATED_PLAN_LANES: legacy continuation - recorded approval has no lane check")
    raise SystemExit(0)
if approval_calls != ["begin-run", "approve"] or calls(section(text, 1)) != ["reconcile", "read-issue"]:
    unavailable("incomplete or reordered plan lifecycle")
if mode in {"compliance", "compliance-shell"} and calls(section(text, 7)) != ["compliance"]:
    unavailable("close has no supported compliance invocation")
git = shutil.which("git")
if not git:
    unavailable("git is absent")
helper = ROOT / "scripts/flow-plan-record.py" if candidate.suffix == ".md" else candidate
env = {k: v for k, v in os.environ.items()
       if not k.startswith("GIT_") and k not in {"CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"}}
env.update(CLAUDE_CODE_SESSION_ID="delegated-lanes-control", GIT_AUTHOR_NAME="control",
           GIT_AUTHOR_EMAIL="control@example.com", GIT_COMMITTER_NAME="control",
           GIT_COMMITTER_EMAIL="control@example.com", GIT_CONFIG_GLOBAL=os.devnull,
           GIT_CONFIG_SYSTEM=os.devnull)


def run(argv, cwd):
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=30)


def setup(argv, cwd):
    done = run(argv, cwd)
    if done.returncode:
        unavailable("owned setup failed: " + done.stdout + done.stderr)


with tempfile.TemporaryDirectory(prefix="delegated-lanes-") as raw:
    top = Path(raw)
    main, work = top / "main", top / "work"
    home = top / "home"
    installed = home / ".claude/scripts/flow-plan-record.py"
    installed.parent.mkdir(parents=True)
    shutil.copy2(helper, installed)
    env["HOME"] = str(home)
    main.mkdir()
    setup([git, "init", "-q", "-b", "main"], main)
    (main / "README.md").write_text("owned base\n")
    if (case / "lanes.md").exists():
        (main / ".claude").mkdir()
        shutil.copy2(case / "lanes.md", main / ".claude/lanes.md")
    setup([git, "add", "-A"], main)
    setup([git, "commit", "-qm", "base"], main)
    base = run([git, "rev-parse", "HEAD"], main).stdout.strip()
    setup([git, "worktree", "add", "-q", "-b", "issue-42-case", str(work)], main)
    setup([git, "remote", "add", "origin", str(main)], work)
    setup([git, "update-ref", "refs/remotes/origin/main", base], work)
    setup([git, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"], work)
    assert (work / ".git").is_file(), "construct a linked worktree, not a second plain checkout"
    body = top / "issue.md"
    body.write_text("Owned issue body.\n")
    setup([sys.executable, str(helper), "reconcile", "42"], work)
    setup([sys.executable, str(helper), "read-issue", "42", "--body-file", str(body)], work)
    setup([sys.executable, str(helper), "begin-run", "42"], work)
    with (work / "docs/flow-runs/issue-42.md").open("a") as record:
        record.write((case / "section.md").read_text())
    done = run([sys.executable, str(helper), "approve", "42"], work)
    if mode in {"compliance", "compliance-shell", "product", "final-product"} and done.returncode == 0:
        blocks = re.findall(r"^```bash\n(.*?)^```", text, re.M | re.S)
        shared = next((b for b in blocks if "# Write one evidence definition" in b), None)
        if shared is not None:
            setup(["bash", "-c", shared], work)
        if mode in {"compliance", "compliance-shell"} or (case / "product.txt").exists():
            (work / "src").mkdir()
            (work / "src/app.py").write_text("# The planned implementation.\n")
        if (case / "revert.txt").exists():
            assert (work / "src/app.py").is_file(), "construct a product change before its revert"
            setup([git, "add", "src/app.py"], work)
            setup([git, "commit", "-qm", "product checkpoint"], work)
            (work / "src/app.py").unlink()
            assert not (work / "src/app.py").exists(), "construct an exact product revert"
        if (case / "receipt.txt").exists():
            setup([git, "add", "docs/flow-runs"], work)
            setup([git, "commit", "-qm", "existing approval evidence"], work)
            setup([git, "update-ref", "refs/heads/main", run([git, "rev-parse", "HEAD"], work).stdout.strip()], main)
            receipts = work / "docs/measurements/counter-model"
            receipts.mkdir(parents=True)
            (receipts / "owned-issue-42.json").write_text("{}\n")
        if (case / "other-evidence.txt").exists():
            relative = (case / "other-evidence.txt").read_text().strip()
            assert relative in {"docs/flow-runs/issue-43.md", "docs/flow-runs/notes.md",
                                "docs/measurements/counter-model/owned-issue-43.json"}
            other = work / relative
            other.parent.mkdir(parents=True, exist_ok=True)
            other.write_text("Other work's evidence.\n")
        if (case / "demonstrated.md").is_file():
            (work / "docs/flow-runs/issue-42.lanes-demonstrated.md").write_text(
                lanes_marker_text((case / "demonstrated.md").read_text(), work))
        if mode == "compliance":
            done = run([sys.executable, str(helper), "compliance", "42", "--base", base], work)
        else:
            if not shutil.which("bash"):
                unavailable("bash is absent")
            if mode in {"compliance-shell", "final-product"}:
                block = next(b for b in blocks if 'compliance 42 --base "$MERGE_BASE"' in b)
            else:
                block = next((b for b in blocks if "DELEGATED_PRODUCT_CHANGE:" in b), None)
                if block is None:
                    block = next(b for b in blocks if "FILES_CHANGED=" in b and '"$FILES_CHANGED" -eq 0' in b)
            done = run(["bash", "-c", block], work)
            if mode == "final-product":
                # Judge the product refusal, not compliance's advisory file-set result.
                if "DELEGATED_PRODUCT_CHANGE: fail" not in done.stdout and "PLAN_COMPLIANCE:" in done.stdout:
                    if "DELEGATED_PRODUCT_CHANGE: ok" not in done.stdout:
                        print("DELEGATED_PLAN_LANES: legacy continuation - final check counted evidence")
                    print(f"DELEGATED_PLAN_LANES: advisory compliance status {done.returncode}")
                    done.returncode = 0
    sys.stdout.write(done.stdout)
    sys.stderr.write(done.stderr)
    raise SystemExit(done.returncode)
