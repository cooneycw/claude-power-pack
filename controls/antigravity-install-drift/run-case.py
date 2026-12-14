"""Run one controls/antigravity-install-drift case against scripts/install-drift.sh or its blind anchor (#1892)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from lib.disposable_git import isolated_git_environment  # noqa: E402
from lib.host_update.host import registry, run_host  # noqa: E402
from lib.host_update.models import Request, Revision  # noqa: E402
from tests.install_home import scratch_home  # noqa: E402

CONTROL_HOME_FLOOR = 32 * 1024 ** 2


def _git(repo: Path, *args: str) -> str:
    env = isolated_git_environment()
    proc = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def _prepare_source(base: Path) -> Path:
    source = base / "source"
    _git(ROOT, "clone", "--shared", "--quiet", str(ROOT), str(source))
    # During authoring before commit, sync working-tree scripts so the fixture sees the gate under test.
    dirty = False
    for rel in ("scripts/antigravity-skill-sync.py", "scripts/install-drift.sh", "lib/host_update/host.py"):
        src_bytes = (ROOT / rel).read_bytes()
        dst = source / rel
        if not dst.exists() or dst.read_bytes() != src_bytes:
            dst.write_bytes(src_bytes)
            if rel.startswith("scripts/"):
                dst.chmod(0o755)
            dirty = True
    if dirty:
        _git(source, "add", "scripts/antigravity-skill-sync.py", "scripts/install-drift.sh", "lib/host_update/host.py")
        _git(source, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "commit", "-qm", "sync gate scripts")
    return source


def main() -> int:
    gate, case_dir = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if not shutil.which("git") or not shutil.which("bash"):
        print("AGY_DRIFT_CONTROL: unavailable - git or bash missing")
        return 2
    scenario = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))["scenario"]

    with tempfile.TemporaryDirectory(prefix="cpp-agy-drift-control-") as temporary, ExitStack() as stack:
        base = Path(temporary).resolve()
        home, _route = stack.enter_context(
            scratch_home(base, floor=CONTROL_HOME_FLOOR, prefix="cpp-agy-drift-home-", label="run-case.py")
        )
        home.mkdir(exist_ok=True)
        source = _prepare_source(base)
        head = _git(source, "rev-parse", "HEAD")
        revision = Revision(head, source)

        extra_args: list[str] = []
        foreign_file: Path | None = None
        if scenario not in ("absent-unselected", "selected-absent"):
            setup = run_host(registry(home, ("antigravity",)), Request(revision))
            assert setup.exit_code == 0, setup
            skills_root = home / ".gemini" / "config" / "skills"
            foreign_file = skills_root / "foreign-user-skill" / "SKILL.md"
            foreign_file.parent.mkdir(parents=True, exist_ok=True)
            foreign_file.write_bytes(b"---\nname: foreign-user-skill\ndescription: foreign\n---\nbody\n")
            if scenario == "altered-reference":
                ref = skills_root / "python-packaging" / "references" / "docs" / "skills" / "python-packaging.md"
                ref.write_bytes(ref.read_bytes() + b"\ntampered\n")
            elif scenario == "altered-mode":
                skill = skills_root / "boot" / "SKILL.md"
                os.chmod(skill, 0o755)
            elif scenario == "missing-package":
                shutil.rmtree(skills_root / "boot")
            elif scenario == "stale-orphan":
                orphan_dir = skills_root / "retired-owned-skill"
                orphan_dir.mkdir()
                orphan_body = b"---\nname: retired-owned-skill\ndescription: retired\n---\nold\n"
                orphan_file = orphan_dir / "SKILL.md"
                orphan_file.write_bytes(orphan_body)
                os.chmod(orphan_file, 0o644)
                ledger_path = skills_root / ".cpp-managed" / "ownership.json"
                ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
                ledger["adapters"]["antigravity"]["retired-owned-skill"] = {
                    "source": "claude-power-pack/.claude/skills/retired-owned-skill",
                    "revision": head,
                    "members": {
                        "SKILL.md": {
                            "sha256": hashlib.sha256(orphan_body).hexdigest(),
                            "mode": 0o644,
                        }
                    },
                }
                ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
            elif scenario == "unreadable":
                ledger_path = skills_root / ".cpp-managed" / "ownership.json"
                ledger_path.write_text("{corrupt-json", encoding="utf-8")
        elif scenario == "selected-absent":
            extra_args = ["--agy-selected", "yes"]

        # Install current host helpers AFTER run_host so unrelated missing-helper drift never masks AGY verdicts.
        helper_install = subprocess.run(
            ["bash", str(source / "scripts" / "flow-helpers-install.sh")],
            env={**os.environ, "FLOW_HELPERS_HOME": str(home), "FLOW_HELPERS_SOURCE": str(source / "scripts")},
            capture_output=True,
            text=True,
            check=False,
        )
        assert helper_install.returncode == 0, helper_install.stderr

        foreign_before = foreign_file.read_bytes() if foreign_file and foreign_file.exists() else None
        env = {
            **os.environ,
            "CPP_INSTALL_DRIFT_CHECKOUT": str(source),
            "CPP_INSTALL_DRIFT_HOME": str(home),
        }
        ext_cwd = base / "external-cwd"
        ext_cwd.mkdir()
        json_proc = subprocess.run(
            ["bash", str(gate), "--json", *extra_args],
            cwd=ext_cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        report_proc = subprocess.run(
            ["bash", str(gate), *extra_args],
            cwd=ext_cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if foreign_file is not None:
            assert foreign_file.read_bytes() == foreign_before, "foreign sibling skill was mutated"

        if json_proc.returncode != 0 or report_proc.returncode != 0:
            sys.stderr.write(json_proc.stderr + report_proc.stderr)
            print("AGY_DRIFT_CONTROL: unavailable - gate exited non-zero")
            return 2

        payload = json.loads(json_proc.stdout)
        agy = payload.get("antigravity_skills") or {}
        state = agy.get("state")
        verdict = payload.get("verdict")
        report = report_proc.stdout

        if state == "unknown":
            if verdict != "ok" and "UNKNOWN:" in report:
                print("AGY_DRIFT_CONTROL: UNKNOWN")
                return 4
            print("AGY_DRIFT_CONTROL: unavailable - inconsistent unknown output")
            return 2
        if state in ("stale", "hand-edited", "absent", "unmanaged"):
            if verdict == "drift" and "INSTALL_DRIFT: drift" in report and f"DRIFT ({state}):" in report:
                print("AGY_DRIFT_CONTROL: BAD")
                return 1
            print("AGY_DRIFT_CONTROL: unavailable - inconsistent drift output")
            return 2
        agy_section = ""
        if "antigravity skills" in report:
            agy_section = report.split("antigravity skills", 1)[1].split("\n\n", 1)[0]
        if scenario == "pristine":
            if (
                state == "current"
                and agy.get("selected") is True
                and isinstance(agy.get("expected_packages"), int)
                and agy["expected_packages"] > 0
                and isinstance(agy.get("expected_members"), int)
                and agy["expected_members"] > 0
                and agy.get("examined_members") == agy["expected_members"]
                and verdict == "ok"
                and "INSTALL_DRIFT: ok" in report
                and "current:" in agy_section
            ):
                print("AGY_DRIFT_CONTROL: GOOD")
                return 0
            sys.stderr.write(f"pristine case did not verify current AGY install: agy={agy!r}\n{report}\n")
            print("AGY_DRIFT_CONTROL: unavailable - pristine case did not report verified current")
            return 2
        if scenario == "absent-unselected":
            human_ok = (
                "not installed or unselected" in agy_section and "current:" not in agy_section
            ) if agy_section else True
            if (
                state == "not-applicable"
                and agy.get("selected") is False
                and verdict in ("ok", "skipped")
                and ("INSTALL_DRIFT: ok" in report or "INSTALL_DRIFT: skipped" in report)
                and "DRIFT (" not in agy_section
                and "UNKNOWN:" not in agy_section
                and human_ok
            ):
                print("AGY_DRIFT_CONTROL: GOOD")
                return 0
            sys.stderr.write(f"absent-unselected case did not verify not-applicable: agy={agy!r}\n{report}\n")
            print("AGY_DRIFT_CONTROL: unavailable - absent-unselected case did not report not-applicable")
            return 2
        if state == "current" and verdict == "ok" and "INSTALL_DRIFT: ok" in report:
            print("AGY_DRIFT_CONTROL: GOOD")
            return 0
        if state == "not-applicable" and verdict in ("ok", "skipped") and (
            "INSTALL_DRIFT: ok" in report or "INSTALL_DRIFT: skipped" in report
        ):
            print("AGY_DRIFT_CONTROL: GOOD")
            return 0
        sys.stderr.write(f"unexpected state={state!r} verdict={verdict!r}\n{report}\n")
        print("AGY_DRIFT_CONTROL: unavailable - unrecognized state")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
