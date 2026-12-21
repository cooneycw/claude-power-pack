"""Real command inventory plus one injected change, through the real thin CLI (#2056, #2109).

The source is this checkout's committed `.claude/`, `docs/`, and `charters/`
trees (the packaged commands' links resolve there), re-committed into a private
repository so the gate's snapshot is clean. Each scenario asserts its
precondition before the gate runs.
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

PATHS = [".claude", "charters", "docs", "scripts/check-md-relative-links.py", "scripts/c4-mermaid.py"]


def main():
    gate, case = map(Path, sys.argv[1:3])
    if not shutil.which("git"):
        print("AGY_SKILLS: UNAVAILABLE - git missing")
        return 3
    folder = case.parents[1]
    checkout = folder.parents[1]
    scenario = json.loads((case / "case.json").read_text())["scenario"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    with tempfile.TemporaryDirectory(prefix="agy-command-control-") as temporary:
        root = Path(temporary)
        source, output, archive = root / "source", root / "output", root / "source.tar"
        source.mkdir()
        subprocess.run(["git", "-C", str(checkout), "archive", "HEAD", f"--output={archive}", *PATHS],
                       check=True, env=env)
        with tarfile.open(archive) as rows:
            for row in rows:
                path = (source / row.name).resolve()
                assert path.is_relative_to(source.resolve()), row.name
                if row.isdir():
                    path.mkdir(parents=True, exist_ok=True)
                elif row.isfile():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    stream = rows.extractfile(row)
                    assert stream is not None
                    path.write_bytes(stream.read())
                    path.chmod(0o755 if row.mode & 0o111 else 0o644)
        commands = source / ".claude/commands"
        if scenario == "unmapped-background":
            target = commands / "flow/status.md"
            assert "run_in_background" not in target.read_text()  # packaged and clean before
            with target.open("a") as stream:
                stream.write("\nWait for the scan with `run_in_background: true`.\n")
        elif scenario == "unmapped-wave":
            # A duplicate of an approved line inside a replaced section must
            # be caught before rendering removes the entire section.
            target = commands / "flow/wave.md"
            original = target.read_text()
            line = "tool call** - the Bash tool's `run_in_background: true`, never a trailing `&`:"
            assert original.count(line) == 1
            target.write_text(original.replace(line, line + "\n" + line))
            assert target.read_text().count(line) == 2
        elif scenario == "unmapped-ask-user":
            target = commands / "github/issue-view.md"
            assert "AskUserQuestion" not in target.read_text()
            with target.open("a") as stream:
                stream.write("\nConfirm the issue number with AskUserQuestion first.\n")
        elif scenario == "undeclared-command":
            target = commands / "flow/brand-new-command.md"
            assert not target.exists()
            target.write_text("# Brand new\n\nA command nobody gave an AGY disposition.\n")
        else:
            assert scenario == "fresh", scenario

        def git(*args):
            return subprocess.check_output(["git", "-C", str(source), *args], env=env).decode().strip()

        git("init", "-q")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "commit.gpgsign", "false")
        git("config", "core.hooksPath", os.devnull)
        git("config", "gc.auto", "0")
        git("add", ".")
        git("commit", "-qm", "control source")
        revision = git("rev-parse", "HEAD")
        result = subprocess.run([sys.executable, str(gate), "--write", "--source-root", str(source),
                                 "--revision", revision, "--output-root", str(output)],
                                capture_output=True, text=True, timeout=120)
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
