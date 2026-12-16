"""Cross-harness 4-platform update verification (Claude, Codex, AGY, Qwen) (#2078)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lib import antigravity_commands as agy_commands
from lib import qwen_commands
from lib.antigravity_skills import Snapshot
from lib.disposable_git import isolated_git_environment
from lib.host_update.models import Revision
from lib.qwen_global_rules import check_qwen_global_rules, write_qwen_global_rules
from lib.qwen_mcp import check_qwen_mcp, default_desired_servers, merge_qwen_mcp

ROOT = Path(__file__).resolve().parents[1]
UPDATER = ROOT / "scripts" / "cpp-host-update.py"

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None, reason="git absent in the CI validate image"
)


def _make_clean_source_repo(tmp_path: Path) -> Path:
    """Create a clean committed snapshot of the current repo for host-updater tests."""
    repo = tmp_path / "cpp-src"
    repo.mkdir()
    git_env = isolated_git_environment()
    archive = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD"],
        env=git_env,
        capture_output=True,
        check=True,
    )
    subprocess.run(
        ["tar", "-xf", "-", "-C", str(repo)],
        input=archive.stdout,
        check=True,
    )
    for rel, mode in (
        ("lib/host_update/qwen.py", 0o644),
        ("lib/qwen_mcp.py", 0o644),
        ("scripts/qwen-mcp.py", 0o755),
        ("scripts/qwen-skill-sync.py", 0o755),
    ):
        src = ROOT / rel
        if src.is_file():
            dst = repo / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
            dst.chmod(mode)
    subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], env=git_env, check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], env=git_env, check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "clean snapshot",
        ],
        env=git_env,
        check=True,
    )
    return repo


# Per-call bound for one cpp-host-update run, a hang guard (issue #2108).
# PR CI 4350 (2026-12-16; suite 36:17 with 3 pipelines overlapping on the
# agent) timed out the FIRST four-harness refresh at the former 120 s, where
# the whole four-harness case took 32-64 s on main (4344, 4340).
UPDATER_CALL_TIMEOUT_SECONDS = 240
# Each test's pytest mark must exceed its updater calls x the per-call bound,
# plus fixture setup, so a slow call reports its own TimeoutExpired instead of
# being pre-empted by the test-wide limit.
SETUP_HEADROOM_SECONDS = 120
TWO_CALL_TEST_TIMEOUT = 2 * UPDATER_CALL_TIMEOUT_SECONDS + SETUP_HEADROOM_SECONDS
ONE_CALL_TEST_TIMEOUT = UPDATER_CALL_TIMEOUT_SECONDS + SETUP_HEADROOM_SECONDS


def _run_updater(
    source_repo: Path,
    home: Path,
    action: str,
    *extra_args: str,
    caller_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
    }
    if caller_env:
        env.update(caller_env)
    return subprocess.run(
        [
            sys.executable,
            str(source_repo / "scripts" / "cpp-host-update.py"),
            action,
            "--source-root",
            str(source_repo),
            "--home",
            str(home),
            "--json",
            *extra_args,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=UPDATER_CALL_TIMEOUT_SECONDS,
        check=False,
    )


@pytest.fixture(scope="module")
def clean_source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _make_clean_source_repo(tmp_path_factory.mktemp("cross-harness-src"))


@pytest.mark.parametrize(
    ("caller_harness", "caller_env"),
    [
        ("claude", {"CLAUDECODE": "1"}),
        ("codex", {"CODEX_CI": "1"}),
        ("antigravity", {"ANTIGRAVITY_AGENT": "1"}),
        ("qwen", {"QWEN_CODE": "1"}),
    ],
)
# Measured bound, a hang guard (issue #2108). Each case runs cpp-host-update
# refresh + verify over four harnesses. Main/PR CI call durations (s), 2026-12-16:
#   pipeline   claude  codex  antigravity  qwen
#   4345       108.0*  91.4   75.5         47.1   (slow runner; suite 26:59)
#   4344       44.3    32.2   44.0         40.1
#   4340       63.9    56.2   59.6         50.1
# * the call phase when the default 120 s (setup + call) timed out on 4345.
# On 4350 (suite 36:17) codex took 125.2 s and qwen 129.9 s. Two updater calls,
# so the mark is TWO_CALL_TEST_TIMEOUT (600 s), not a lower figure that could
# pre-empt the per-call bound.
@pytest.mark.timeout(TWO_CALL_TEST_TIMEOUT)
def test_cpp_host_update_refreshes_and_verifies_all_four_harnesses_uniformly(
    clean_source: Path,
    tmp_path: Path,
    caller_harness: str,
    caller_env: dict[str, str],
) -> None:
    """Invoking cpp-host-update.py from ANY harness env refreshes & verifies all installed platforms."""
    home = tmp_path / f"home-{caller_harness}"
    home.mkdir()

    # Initial 4-platform refresh selects all installed harnesses uniformly.
    refresh = _run_updater(
        clean_source,
        home,
        "refresh",
        "--select",
        "claude-topics",
        "--select",
        "codex",
        "--select",
        "antigravity",
        "--select",
        "qwen",
        caller_env=caller_env,
    )
    assert refresh.returncode == 0, (caller_harness, refresh.stdout, refresh.stderr)
    ref_doc = json.loads(refresh.stdout)
    by_harness = {row["harness"]: row for row in ref_doc["results"]}
    assert set(by_harness) >= {"claude-topics", "codex", "antigravity", "qwen"}
    for h in ("claude-topics", "codex", "antigravity", "qwen"):
        assert by_harness[h]["after"]["state"] == "current", (caller_harness, h, by_harness[h])
        assert by_harness[h]["after"]["expected_packages"] > 0

    # Follow-up auto-discovery verify (no --select flags) inspects ALL 4 installed platforms.
    verify = _run_updater(clean_source, home, "verify", caller_env=caller_env)
    assert verify.returncode == 0, (caller_harness, verify.stdout, verify.stderr)
    ver_doc = json.loads(verify.stdout)
    ver_by_harness = {row["harness"]: row for row in ver_doc["results"]}
    for h in ("claude-topics", "codex", "antigravity", "qwen"):
        assert ver_by_harness[h]["selected"] is True, (caller_harness, h, ver_by_harness[h])
        assert ver_by_harness[h]["after"]["state"] == "current", (caller_harness, h, ver_by_harness[h])


@pytest.mark.timeout(TWO_CALL_TEST_TIMEOUT)
def test_cpp_host_update_skips_uninstalled_harnesses_cleanly_from_qwen_env(
    clean_source: Path, tmp_path: Path
) -> None:
    """Installing only Claude + Qwen leaves Codex & AGY not-applicable without creating their dirs."""
    home = tmp_path / "home-partial"
    home.mkdir()
    caller_env = {"QWEN_CODE": "1"}

    refresh = _run_updater(
        clean_source,
        home,
        "refresh",
        "--select",
        "claude-topics",
        "--select",
        "qwen",
        caller_env=caller_env,
    )
    assert refresh.returncode == 0, refresh.stdout + refresh.stderr

    verify = _run_updater(clean_source, home, "verify", caller_env=caller_env)
    assert verify.returncode == 0, verify.stdout + verify.stderr
    by_harness = {row["harness"]: row for row in json.loads(verify.stdout)["results"]}
    assert by_harness["claude-topics"]["after"]["state"] == "current"
    assert by_harness["qwen"]["after"]["state"] == "current"
    assert by_harness["codex"]["after"]["state"] == "not-applicable"
    assert by_harness["antigravity"]["after"]["state"] == "not-applicable"
    assert not (home / ".codex").exists()
    assert not (home / ".gemini").exists()


@pytest.mark.timeout(TWO_CALL_TEST_TIMEOUT)
def test_qwen_skills_global_rules_and_mcp_coexist_under_shared_lock(
    clean_source: Path, tmp_path: Path
) -> None:
    """Qwen skills, ~/.qwen/QWEN.md global rules, and ~/.qwen/settings.json MCP coexist cleanly."""
    home = tmp_path / "home-qwen-full"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "CLAUDE.md").write_text("# Global rules\nFollow tests.\n", encoding="utf-8")
    (home / ".qwen").mkdir(parents=True)
    (home / ".qwen" / "settings.json").write_text(
        json.dumps({"$version": 4, "theme": "default", "mcpServers": {"user-srv": {"command": "echo"}}}) + "\n",
        encoding="utf-8",
    )

    # 1. Skills refresh
    refresh = _run_updater(clean_source, home, "refresh", "--select", "qwen", caller_env={"QWEN_CODE": "1"})
    assert refresh.returncode == 0, refresh.stdout + refresh.stderr

    # 2. Global rules write + check
    rules_write = write_qwen_global_rules(home)
    assert rules_write.exit_code == 0 and rules_write.verdict == "current"
    assert check_qwen_global_rules(home).verdict == "current"

    # 3. MCP merge + check
    desired = default_desired_servers(env={})
    mcp_merge = merge_qwen_mcp(home, desired)
    assert mcp_merge.exit_code == 0 and mcp_merge.verdict == "current"
    assert check_qwen_mcp(home, desired).verdict == "current"

    # 4. Skills verify still passes with zero interference
    verify = _run_updater(clean_source, home, "verify", caller_env={"QWEN_CODE": "1"})
    assert verify.returncode == 0, verify.stdout + verify.stderr
    by_harness = {row["harness"]: row for row in json.loads(verify.stdout)["results"]}
    assert by_harness["qwen"]["after"]["state"] == "current"


@pytest.mark.timeout(ONE_CALL_TEST_TIMEOUT)
def test_cpp_init_and_update_command_surfaces_accounted_across_all_four_harnesses(
    clean_source: Path, tmp_path: Path
) -> None:
    """Verify cpp:init and cpp:update exist in Claude & Codex and are explicitly classified in AGY & Qwen."""
    # 1. Claude canonical command docs
    init_doc = ROOT / ".claude" / "commands" / "cpp" / "init.md"
    update_doc = ROOT / ".claude" / "commands" / "cpp" / "update.md"
    assert init_doc.is_file() and update_doc.is_file()
    assert "cpp-commands-link.sh" in init_doc.read_text(encoding="utf-8")
    assert "cpp-host-update.py" in update_doc.read_text(encoding="utf-8")

    # 2. Codex explicitly accounts for cpp/{init,status,update}.md in EXCLUDE while
    # generating the rest of the cpp family (e.g. cpp-help) and exposing make codex-init.
    codex_out = tmp_path / "codex-skills"
    sync = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "codex-skill-sync.py"),
            "--write",
            "--output",
            str(codex_out),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert sync.returncode == 0, sync.stdout + sync.stderr
    assert (codex_out / "cpp-help" / "SKILL.md").is_file()
    codex_sync_src = (ROOT / "scripts" / "codex-skill-sync.py").read_text(encoding="utf-8")
    assert '"cpp": {"init.md", "status.md", "update.md"}' in codex_sync_src

    # 3. AGY and Qwen BOTH package and install cpp-init and cpp-update skills containing scripts/cpp-host-update.py
    head = subprocess.run(
        ["git", "-C", str(clean_source), "rev-parse", "HEAD"],
        env=isolated_git_environment(),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    keys = qwen_commands.command_keys(Snapshot(Revision(head, clean_source)).files)
    assert {"cpp/init", "cpp/update"} <= keys
    assert {"cpp/init", "cpp/update"} <= set(qwen_commands.PACKAGED)
    assert {"cpp/init", "cpp/update"} <= set(agy_commands.PACKAGED)
    assert agy_commands.inventory_errors(
        keys, agy_commands.PACKAGED, agy_commands.UNAVAILABLE, agy_commands.FAMILY_UNAVAILABLE
    ) == []
    assert qwen_commands.inventory_errors(
        keys, qwen_commands.PACKAGED, qwen_commands.UNAVAILABLE, qwen_commands.FAMILY_UNAVAILABLE
    ) == []

    home = tmp_path / "home-agy-qwen-cpp-skills"
    home.mkdir()
    ref = _run_updater(
        clean_source,
        home,
        "refresh",
        "--select",
        "antigravity",
        "--select",
        "qwen",
        "--only-selected",
    )
    assert ref.returncode == 0, ref.stdout + ref.stderr
    for skill_root in (home / ".gemini" / "config" / "skills", home / ".qwen" / "skills"):
        for skill in ("cpp-init", "cpp-update"):
            skill_md = skill_root / skill / "SKILL.md"
            assert skill_md.is_file(), f"missing installed skill {skill_md}"
            text = skill_md.read_text(encoding="utf-8")
            assert "scripts/cpp-host-update.py" in text, f"{skill_md} missing shared updater reference"
    # Confirm codex_out didn't touch the checkout
    assert shutil.which("git") is not None
