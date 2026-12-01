"""Actual captures plus the subject guard; never touch the enclosing checkout."""

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]


def load(path, name):
    s = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


if shutil.which("git") is None:
    print("CM_GUARD: unavailable - git")
    raise SystemExit(3)
case = json.loads((Path(sys.argv[1]) / "case.json").read_text())
subject = load(Path(sys.argv[2]), "subject")
producer = load(ROOT / "scripts/counter-model-receipt.py", "producer")
with tempfile.TemporaryDirectory(prefix="cm-tree-case-") as tmp:
    repo = Path(tmp) / "repo"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, stderr=subprocess.PIPE)

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "commit.gpgsign", "false")
    (repo / "file").write_text("before\n")
    git("add", "file")
    git("commit", "-qm", "base")
    before = producer.review_tree_state(repo)
    assert before["clean"] and before["paths"] >= 1
    kind = case["mutation"]
    if kind == "head":
        git("commit", "--allow-empty", "-qm", "empty metadata change")
    elif kind in ("content", "hidden"):
        if kind == "hidden":
            git("update-index", "--assume-unchanged", "file")
        (repo / "file").write_text("planted change\n")
        if kind == "hidden":
            assert git("status", "--porcelain") == b""
    elif kind == "mode":
        (repo / "file").chmod(0o755)
    elif kind == "index":
        git("update-index", "--chmod=+x", "file")
    after = producer.review_tree_state(repo)
    if kind == "tree-field":
        after["tree"] = "f" * 40
    if kind not in ("none", "missing-after"):
        assert any(before[k] != after[k] for k in producer.TREE_FIELDS)
    if kind == "head":
        assert before["content_hash"] == after["content_hash"] and before["tree"] == after["tree"]
    observation = {"version": 1, "before": before, "after": after}
    if kind == "missing-after":
        del observation["after"]
        assert "after" not in observation
    problems = subject.review_tree_problems(observation)
    if not problems:
        verdict, code = "GOOD", 0
    elif any("changed" in problem for problem in problems):
        verdict, code = "BAD", 1
    else:
        verdict, code = "UNKNOWN", 2
print("CM_GUARD: " + verdict)
raise SystemExit(code)
