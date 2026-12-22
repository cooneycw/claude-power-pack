"""Regression and end-to-end tests for security CLI argument routing (issue #1930).

Verifies that `--path`/`-p`, `--json`/`-j`, and `--verbose`/`-v` placed before
or after a subcommand are preserved, conflicting/duplicate `--path` and
unsupported `explain` options are rejected with exit 2, and real scans bind
and grade the target repository rather than `os.getcwd()`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lib.security import cli

ROOT = Path(__file__).resolve().parents[1]

#: Synthetic AWS access key built at runtime so no literal key sits in source.
CANARY_AWS_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"


def _make_repo(path: Path, *, with_secret: bool) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / ".gitignore").write_text(".env\n.env.*\n*.pem\n*.key\n", encoding="utf-8")
    src = path / "src"
    src.mkdir(exist_ok=True)
    if with_secret:
        (src / "secret.py").write_text(f'AWS_KEY = "{CANARY_AWS_KEY}"\n', encoding="utf-8")
    else:
        (src / "app.py").write_text('GREETING = "hello"\n', encoding="utf-8")
    return path


def _run_cli(argv: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    return subprocess.run(
        [sys.executable, "-m", "lib.security", *argv],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
    )


@pytest.mark.parametrize(
    ("argv", "expected_cmd", "expected_gate"),
    [
        (["--path", "/tmp/repository-B", "scan"], "scan", None),
        (["-p", "/tmp/repository-B", "scan"], "scan", None),
        (["scan", "--path", "/tmp/repository-B"], "scan", None),
        (["scan", "-p", "/tmp/repository-B"], "scan", None),
        (["--path", "/tmp/repository-B", "quick", "--json"], "quick", None),
        (["-p", "/tmp/repository-B", "quick"], "quick", None),
        (["quick", "--path", "/tmp/repository-B", "--json"], "quick", None),
        (["quick", "-p", "/tmp/repository-B"], "quick", None),
        (["--path", "/tmp/repository-B", "deep"], "deep", None),
        (["-p", "/tmp/repository-B", "deep"], "deep", None),
        (["deep", "--path", "/tmp/repository-B"], "deep", None),
        (["deep", "-p", "/tmp/repository-B"], "deep", None),
        (["--path", "/tmp/repository-B", "gate", "flow_finish"], "gate", "flow_finish"),
        (["-p", "/tmp/repository-B", "gate", "flow_deploy"], "gate", "flow_deploy"),
        (["gate", "flow_finish", "--path", "/tmp/repository-B"], "gate", "flow_finish"),
        (["gate", "--path", "/tmp/repository-B", "flow_deploy"], "gate", "flow_deploy"),
        (["gate", "flow_finish", "-p", "/tmp/repository-B"], "gate", "flow_finish"),
        (["--path", "/tmp/repository-B"], None, None),
        (["-p", "/tmp/repository-B", "--json", "--verbose"], None, None),
    ],
)
def test_parser_routes_path_before_and_after_subcommands(
    argv: list[str],
    expected_cmd: str | None,
    expected_gate: str | None,
) -> None:
    parser = cli.create_parser()
    args = parser.parse_args(argv)
    assert args.command == expected_cmd
    assert args.path == "/tmp/repository-B"
    assert "_sub_path" not in vars(args)
    if expected_gate is not None:
        assert args.gate_name == expected_gate


@pytest.mark.parametrize(
    ("argv", "expected_json", "expected_verbose"),
    [
        (["--json", "quick"], True, False),
        (["-j", "scan"], True, False),
        (["--verbose", "scan"], False, True),
        (["-v", "deep"], False, True),
        (["--json", "--verbose", "--path", "/tmp/repository-B", "quick"], True, True),
        (["--json", "gate", "flow_finish"], True, False),
        (["--verbose", "gate", "flow_deploy"], False, True),
        (["quick", "--json", "--verbose"], True, True),
        (["quick"], False, False),
        ([], False, False),
    ],
)
def test_parser_preserves_root_json_and_verbose_before_subcommands(
    argv: list[str],
    expected_json: bool,
    expected_verbose: bool,
) -> None:
    args = cli.create_parser().parse_args(argv)
    assert args.json is expected_json
    assert args.verbose is expected_verbose
    assert "_sub_path" not in vars(args)


def test_parser_evaluates_default_cwd_at_parse_time(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dir_a = tmp_path / "dir_a"
    dir_b = tmp_path / "dir_b"
    dir_a.mkdir()
    dir_b.mkdir()
    monkeypatch.chdir(dir_a)
    parser = cli.create_parser()

    monkeypatch.chdir(dir_b)
    args_sub = parser.parse_args(["quick"])
    args_root = parser.parse_args([])
    assert args_sub.path == str(dir_b)
    assert args_root.path == str(dir_b)
    assert "_sub_path" not in vars(args_sub)
    assert "_sub_path" not in vars(args_root)


@pytest.mark.parametrize(
    "argv",
    [
        ["--path", "", "quick"],
        ["quick", "--path", ""],
        ["--path", ""],
    ],
)
def test_parser_treats_empty_path_as_explicitly_supplied(argv: list[str]) -> None:
    args = cli.create_parser().parse_args(argv)
    assert args.path == ""
    assert "_sub_path" not in vars(args)


@pytest.mark.parametrize(
    "argv",
    [
        ["--path", "/tmp/A", "quick", "--path", "/tmp/B"],
        ["--path", "/tmp/B", "quick", "--path", "/tmp/B"],
        ["--path", "", "quick", "--path", "/tmp/B"],
        ["--path", "/tmp/A", "scan", "-p", "/tmp/B"],
        ["--path", "/tmp/A", "deep", "--path", "/tmp/B"],
        ["--path", "/tmp/A", "gate", "flow_finish", "--path", "/tmp/B"],
        ["--path", "/tmp/A", "--path", "/tmp/B", "quick"],
        ["--path", "/tmp/A", "-p", "/tmp/A", "scan"],
        ["quick", "--path", "/tmp/A", "--path", "/tmp/B"],
        ["gate", "flow_finish", "--path", "/tmp/A", "-p", "/tmp/A"],
        ["--path", "/tmp/A", "--path", "/tmp/B"],
    ],
)
def test_parser_rejects_duplicate_and_conflicting_path_with_exit_2(
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.create_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(argv)
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "--path" in err

    with pytest.raises(SystemExit) as exc_known:
        parser.parse_known_args(argv)
    assert exc_known.value.code == 2


@pytest.mark.parametrize(
    "argv",
    [
        ["--path", "/tmp/B", "explain", "HARDCODED_PASSWORD"],
        ["--path", "", "explain", "HARDCODED_PASSWORD"],
        ["-p", "/tmp/B", "explain", "HARDCODED_PASSWORD"],
        ["--json", "explain", "HARDCODED_PASSWORD"],
        ["--verbose", "explain", "HARDCODED_PASSWORD"],
    ],
)
def test_parser_rejects_unsupported_root_options_with_explain(
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.create_parser().parse_args(argv)
    assert exc.value.code == 2
    assert "explain" in capsys.readouterr().err


def test_explain_without_scan_options_succeeds(capsys: pytest.CaptureFixture[str]) -> None:
    args = cli.create_parser().parse_args(["explain", "HARDCODED_PASSWORD"])
    assert args.command == "explain"
    assert args.finding_id == "HARDCODED_PASSWORD"
    assert "_sub_path" not in vars(args)
    rc = cli.main(["explain", "HARDCODED_PASSWORD"])
    assert rc == 0
    assert "Hardcoded Password" in capsys.readouterr().out


def test_help_output_hides_internal_sub_path_dest() -> None:
    for argv in (["--help"], ["quick", "--help"], ["gate", "--help"]):
        proc = _run_cli(argv, cwd=ROOT)
        assert proc.returncode == 0, proc.stderr
        assert "--path" in proc.stdout and "-p" in proc.stdout
        assert "_sub_path" not in proc.stdout


@pytest.mark.parametrize(
    "placement",
    ["before", "after"],
)
def test_end_to_end_quick_and_gate_bind_target_repo_not_cwd(
    tmp_path: Path,
    placement: str,
) -> None:
    clean_a = _make_repo(tmp_path / "clean_a", with_secret=False)
    dirty_b = _make_repo(tmp_path / "dirty_b", with_secret=True)

    # 1. cwd=clean_a targeting dirty_b must FAIL and report AWS_ACCESS_KEY from dirty_b.
    quick_dirty = (
        ["--json", "--path", str(dirty_b), "quick"]
        if placement == "before"
        else ["quick", "--path", str(dirty_b), "--json"]
    )
    proc_qd = _run_cli(quick_dirty, cwd=clean_a)
    assert proc_qd.returncode == 1, (placement, proc_qd.stdout, proc_qd.stderr)
    payload_qd = json.loads(proc_qd.stdout)
    finding_ids_qd = {f["id"] for f in payload_qd["findings"]}
    assert "AWS_ACCESS_KEY" in finding_ids_qd

    gate_dirty = (
        ["--path", str(dirty_b), "gate", "flow_finish"]
        if placement == "before"
        else ["gate", "flow_finish", "--path", str(dirty_b)]
    )
    proc_gd = _run_cli(gate_dirty, cwd=clean_a)
    assert proc_gd.returncode == 1, (placement, proc_gd.stdout, proc_gd.stderr)
    assert "SECURITY_GATE: flow_finish FAIL" in proc_gd.stdout
    assert "blocked=1" in proc_gd.stdout

    # 2. cwd=dirty_b targeting clean_a must PASS with 0 findings (never grading cwd dirty_b).
    quick_clean = (
        ["--json", "--path", str(clean_a), "quick"]
        if placement == "before"
        else ["quick", "--path", str(clean_a), "--json"]
    )
    proc_qc = _run_cli(quick_clean, cwd=dirty_b)
    assert proc_qc.returncode == 0, (placement, proc_qc.stdout, proc_qc.stderr)
    payload_qc = json.loads(proc_qc.stdout)
    assert "AWS_ACCESS_KEY" not in {f["id"] for f in payload_qc["findings"]}
    assert not any(f["severity"] == "CRITICAL" for f in payload_qc["findings"])
    assert all(f.get("file") != "src/secret.py" for f in payload_qc["findings"])

    gate_clean = (
        ["--path", str(clean_a), "gate", "flow_finish"]
        if placement == "before"
        else ["gate", "flow_finish", "--path", str(clean_a)]
    )
    proc_gc = _run_cli(gate_clean, cwd=dirty_b)
    assert proc_gc.returncode == 0, (placement, proc_gc.stdout, proc_gc.stderr)
    assert "SECURITY_GATE: flow_finish PASS" in proc_gc.stdout
    assert "blocked=0" in proc_gc.stdout


@pytest.mark.parametrize("subcmd", ["scan", "deep"])
@pytest.mark.parametrize("placement", ["before", "after"])
def test_end_to_end_scan_and_deep_bind_target_repo_not_cwd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    subcmd: str,
    placement: str,
) -> None:
    clean_a = _make_repo(tmp_path / f"clean_{subcmd}_{placement}", with_secret=False)
    dirty_b = _make_repo(tmp_path / f"dirty_{subcmd}_{placement}", with_secret=True)

    # cwd=clean_a targeting dirty_b -> rc == 1, finds AWS_ACCESS_KEY
    monkeypatch.chdir(clean_a)
    argv_dirty = (
        ["--path", str(dirty_b), "--json", subcmd]
        if placement == "before"
        else [subcmd, "--path", str(dirty_b), "--json"]
    )
    rc_dirty = cli.main(argv_dirty)
    out_dirty = capsys.readouterr().out
    assert rc_dirty == 1, (subcmd, placement, out_dirty)
    assert "AWS_ACCESS_KEY" in {f["id"] for f in json.loads(out_dirty)["findings"]}

    # cwd=dirty_b targeting clean_a -> rc == 0, zero findings
    monkeypatch.chdir(dirty_b)
    argv_clean = (
        ["--path", str(clean_a), "--json", subcmd]
        if placement == "before"
        else [subcmd, "--path", str(clean_a), "--json"]
    )
    rc_clean = cli.main(argv_clean)
    out_clean = capsys.readouterr().out
    assert rc_clean == 0, (subcmd, placement, out_clean)
    findings_clean = json.loads(out_clean)["findings"]
    assert "AWS_ACCESS_KEY" not in {f["id"] for f in findings_clean}
    assert not any(f["severity"] == "CRITICAL" for f in findings_clean)
    assert all(f.get("file") != "src/secret.py" for f in findings_clean)
