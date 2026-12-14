"""Documentation integrity and executable bounded walkthrough verification (#1894).

Verifies that:
1. Every script, control directory, and committed receipt named in the AGY setup
   and walkthrough documentation exists in this repository.
2. The documented bounded walkthrough commands execute cleanly in a disposable
   HOME and unrelated repository, preserving foreign skills/MCP entries while
   rejecting every documented failure input.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SETUP_DOC = ROOT / "docs/ANTIGRAVITY_SETUP.md"
HOST_DOC = ROOT / "docs/HOST_MANAGED_ARTIFACTS.md"
CM_DOC = ROOT / "docs/agents/counter-model-evidence.md"
WALKTHROUGH_DOC = ROOT / "docs/measurements/antigravity-walkthrough-1894.md"
README_DOC = ROOT / "README.md"

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="requires git")


def test_documented_agy_scripts_controls_and_receipts_exist() -> None:
    """Every script, control directory, and receipt referenced by #1894 docs resolves."""
    for doc in (SETUP_DOC, HOST_DOC, CM_DOC, WALKTHROUGH_DOC, README_DOC):
        assert doc.is_file(), f"missing doc: {doc}"
    combined = "\n".join(p.read_text(encoding="utf-8") for p in (SETUP_DOC, HOST_DOC, CM_DOC, WALKTHROUGH_DOC))
    for script_rel in sorted(set(re.findall(r"\bscripts/[a-zA-Z0-9._-]+\.(?:py|sh)\b", combined))):
        assert (ROOT / script_rel).is_file(), f"documented script missing: {script_rel}"
    for control_rel in sorted(set(re.findall(r"\bcontrols/[a-zA-Z0-9._-]+\b", combined))):
        assert (ROOT / control_rel / "control.json").is_file(), f"documented control missing: {control_rel}"
    for receipt_rel in sorted(set(re.findall(r"\bdocs/measurements/counter-model/[a-zA-Z0-9._-]+\.json\b", combined))):
        assert (ROOT / receipt_rel).is_file(), f"documented receipt missing: {receipt_rel}"


def test_setup_doc_names_measured_option_b_paths_failure_inputs_and_parity_limits() -> None:
    """ANTIGRAVITY_SETUP.md covers Option B paths, failure recovery, uninstall, and honest parity limits."""
    text = SETUP_DOC.read_text(encoding="utf-8")
    for required in (
        "~/.gemini/config/skills/",
        "~/.gemini/config/GEMINI.md",
        "~/.gemini/config/GEMINI.local.md",
        "~/.gemini/config/mcp_config.json",
        "~/.gemini/config/.cpp-skill-install.lock",
        "23,800",
        "CPP_DEFER_SURFACES",
        "--only-selected",
        "Demonstrated Failure Input",
        "## 5. Failure Recovery",
        "## 6. Uninstall Behavior",
        "## 7. Honest Parity Limits and Deferred Items",
    ):
        assert required in text, f"docs/ANTIGRAVITY_SETUP.md missing required section/fact: {required}"
    assert "docs/ANTIGRAVITY_SETUP.md" in README_DOC.read_text(encoding="utf-8")
    assert "ANTIGRAVITY_SETUP.md" in HOST_DOC.read_text(encoding="utf-8")


@requires_git
def test_bounded_walkthrough_executes_against_real_outputs_and_failure_inputs(tmp_path: Path) -> None:
    """Re-execute the documented bounded walkthrough in a disposable HOME and unrelated temp repo."""
    src = tmp_path / "cpp-src"
    git_env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "clone", "-q", "--shared", str(ROOT), str(src)], env=git_env, check=True)
    snap_rev = subprocess.check_output(["git", "-C", str(src), "rev-parse", "HEAD"], env=git_env, text=True).strip()

    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude/CLAUDE.md").write_text("# Global rules\nKeep edits scoped.\n", encoding="utf-8")
    (home / ".gemini/config").mkdir(parents=True)
    (home / ".gemini/config/GEMINI.local.md").write_text("Prefer focused checks.\n", encoding="utf-8")

    unrelated = tmp_path / "unrelated-repo"
    unrelated.mkdir()
    subprocess.run(["git", "-C", str(unrelated), "init", "-q", "-b", "main"], env=git_env, check=True)

    env = {
        k: v for k, v in os.environ.items()
        if k not in ("CPP_DEFER_SURFACES", "SECOND_OPINION_URL", "CPP_INSTALL_DRIFT_AGY_SELECTED")
    }
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmp_path)

    # 1. Install Option B skills + global rules
    r_inst = subprocess.run(
        [
            sys.executable, "-B", str(src / "scripts/cpp-host-update.py"), "refresh",
            "--source-root", str(src), "--home", str(home), "--revision", snap_rev,
            "--select", "antigravity", "--only-selected", "--json",
        ],
        env=env, capture_output=True, text=True, timeout=120,
    )
    assert r_inst.returncode == 0, r_inst.stdout + r_inst.stderr
    skills_root = home / ".gemini/config/skills"
    assert not [p for p in skills_root.rglob("*") if p.is_symlink()]
    assert (skills_root / "boot/SKILL.md").is_file()
    assert (skills_root / "code-quality/references").is_dir()

    # 2. Plant foreign skill, create managed drift, refresh without changing foreign skill
    foreign = skills_root / "my-foreign-skill/SKILL.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("---\nname: my-foreign-skill\n---\nPersonal.\n", encoding="utf-8")
    foreign_sha = hashlib.sha256(foreign.read_bytes()).hexdigest()

    (skills_root / "boot/SKILL.md").unlink()
    r_drift = subprocess.run(
        [
            sys.executable, "-B", str(src / "scripts/antigravity-skill-sync.py"),
            "--host-check", "--source-root", str(src), "--revision", snap_rev,
            "--home", str(home), "--selected", "yes", "--json",
        ],
        cwd=unrelated, env=env, capture_output=True, text=True, timeout=60,
    )
    assert r_drift.returncode == 1

    r_ref = subprocess.run(
        [
            sys.executable, "-B", str(src / "scripts/cpp-host-update.py"), "refresh",
            "--source-root", str(src), "--home", str(home), "--revision", snap_rev,
            "--select", "antigravity", "--only-selected", "--json",
        ],
        cwd=unrelated, env=env, capture_output=True, text=True, timeout=120,
    )
    assert r_ref.returncode == 0, r_ref.stdout + r_ref.stderr
    assert (skills_root / "boot/SKILL.md").is_file()
    assert hashlib.sha256(foreign.read_bytes()).hexdigest() == foreign_sha

    # 3. Global rules positive check + oversize failure input
    r_rules = subprocess.run(
        [
            sys.executable, "-B", str(src / "scripts/antigravity-global-rules.py"),
            "--check", "--home", str(home), "--selected", "yes", "--json",
        ],
        cwd=unrelated, env=env, capture_output=True, text=True, timeout=30,
    )
    assert r_rules.returncode == 0
    assert "Prefer focused checks." in (home / ".gemini/config/GEMINI.md").read_text(encoding="utf-8")

    over_home = tmp_path / "home-oversize"
    (over_home / ".claude").mkdir(parents=True)
    (over_home / ".claude/CLAUDE.md").write_text("x" * 24500 + "\n", encoding="utf-8")
    r_over = subprocess.run(
        [
            sys.executable, "-B", str(src / "scripts/antigravity-global-rules.py"),
            "--write", "--home", str(over_home), "--selected", "yes", "--json",
        ],
        cwd=unrelated, env={**env, "HOME": str(over_home)}, capture_output=True, text=True, timeout=30,
    )
    assert r_over.returncode == 3 and json.loads(r_over.stdout)["verdict"] == "refused-oversize"

    # 4. Global MCP key-scoped merge preserving foreign server + legacy /sse refusal
    (home / ".gemini/config/mcp_config.json").write_text(
        json.dumps({"mcpServers": {"foreign-tool": {"command": "echo", "args": ["mine"]}}}) + "\n",
        encoding="utf-8",
    )
    r_mcp = subprocess.run(
        [
            sys.executable, "-B", str(src / "scripts/mcp-drift.py"),
            "--antigravity", "--agy-merge", "--agy-home", str(home), "--json",
        ],
        cwd=unrelated, env=env, capture_output=True, text=True, timeout=30,
    )
    assert r_mcp.returncode == 0
    merged = json.loads((home / ".gemini/config/mcp_config.json").read_text(encoding="utf-8"))
    assert {"foreign-tool", "second-opinion", "playwright"} <= set(merged["mcpServers"])

    sse_home = tmp_path / "home-sse"
    (sse_home / ".gemini/config").mkdir(parents=True)
    (sse_home / ".gemini/config/mcp_config.json").write_text(
        json.dumps({"mcpServers": {"second-opinion": {"url": "http://127.0.0.1:8080/sse"}}}),
        encoding="utf-8",
    )
    r_sse = subprocess.run(
        [
            sys.executable, "-B", str(src / "scripts/mcp-drift.py"),
            "--antigravity", "--agy-home", str(sse_home), "--agy-select", "--json",
        ],
        cwd=unrelated, env={**env, "HOME": str(sse_home)}, capture_output=True, text=True, timeout=30,
    )
    assert r_sse.returncode == 1 and json.loads(r_sse.stdout)["verdict"] == "unsupported-transport"

    # 5. Install receipt plan -> write -> status (+ incomplete negative)
    plan = json.loads(subprocess.check_output(
        [sys.executable, str(src / "scripts/cpp-install-receipt.py"), "plan", "--capabilities", '["antigravity"]'],
        cwd=unrelated, text=True, timeout=15,
    ))
    rows_ok = [{"step": s, "outcome": "installed", "exit_code": 0} for s in plan["required_steps"]]
    assert subprocess.run(
        [
            sys.executable, str(src / "scripts/cpp-install-receipt.py"), "write",
            "--project-dir", str(unrelated), "--revision", snap_rev,
            "--capabilities", '["antigravity"]', "--profile", "not-selected",
            "--offered-steps", json.dumps(plan["required_steps"]),
        ],
        input=json.dumps(rows_ok), capture_output=True, text=True, timeout=15,
    ).returncode == 0
    r_st = subprocess.run(
        [
            sys.executable, str(src / "scripts/cpp-install-receipt.py"), "status",
            "--project-dir", str(unrelated), "--revision", snap_rev,
        ],
        capture_output=True, text=True, timeout=15,
    )
    assert r_st.returncode == 0 and "CPP_INSTALL_RECEIPT: receipt complete" in r_st.stdout

    # 6. Counter-model schema-5 AGY+Codex receipt validate (+ negative tampered overlap)
    cm_src = src / "docs/measurements/counter-model/2026-12-14T173235Z-issue-1893.json"
    cm_ok = tmp_path / "cm-ok"
    cm_ok.mkdir()
    shutil.copy2(cm_src, cm_ok / cm_src.name)
    r_cm_ok = subprocess.run(
        [sys.executable, str(src / "scripts/counter-model-receipt.py"), "validate", "--dir", str(cm_ok)],
        capture_output=True, text=True, timeout=15,
    )
    assert r_cm_ok.returncode == 0 and "COUNTER_MODEL_RECEIPTS: ok" in r_cm_ok.stdout

    cm_bad = tmp_path / "cm-bad"
    cm_bad.mkdir()
    bad_doc = json.loads(cm_src.read_text(encoding="utf-8"))
    bad_doc["reviewer"] = bad_doc["implementer"]
    (cm_bad / cm_src.name).write_text(json.dumps(bad_doc), encoding="utf-8")
    r_cm_bad = subprocess.run(
        [sys.executable, str(src / "scripts/counter-model-receipt.py"), "validate", "--dir", str(cm_bad)],
        capture_output=True, text=True, timeout=15,
    )
    assert r_cm_bad.returncode == 1 and "COUNTER_MODEL_RECEIPTS: invalid" in r_cm_bad.stdout
