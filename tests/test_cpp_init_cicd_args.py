"""Real argparse syntax, honest population and committed anti-control cases."""
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checker = load("cpp_init_cicd_args", ROOT / "scripts/check-cpp-init-cicd-args.py")
cases = load("cpp_init_cicd_args_cases", ROOT / "controls/cpp-init-cicd-args/run-case.py")
LAUNCHER = cases.LAUNCHER
SCENARIOS = [p.name for p in (ROOT / "controls/cpp-init-cicd-args/cases").iterdir()]


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_committed_case(tmp_path, scenario):
    cases.populate(tmp_path, scenario)
    report = checker.scan(tmp_path)
    assert bool(report.findings) == scenario.startswith("bad-"), report.findings
    if scenario in {"bad-flag", "bad-quoted-heredoc", "bad-comment-heredoc"}:
        assert len(report.invocations) == 6, "invalid call must not be hidden by a population failure"
        assert len(report.findings) == 1
        assert "arguments rejected by real" in report.findings[0]
    if scenario in {"good-helper", "good-python-helper", "good-sibling",
                    "good-fragment-module", "good-escaped-backslash", "good-module-value"}:
        assert len(report.invocations) == 6
        if scenario not in {"good-fragment-module", "good-escaped-backslash", "good-module-value"}:
            assert "scripts/child." in " ".join(report.files)


def test_repairing_the_planted_flag_stops_detection(tmp_path):
    cases.populate(tmp_path, "bad-flag")
    document = tmp_path / checker.DOCUMENT
    text = document.read_text()
    assert text.count("--no-such-flag") == 1, "fixture must contain exactly the planted defect"
    before = checker.scan(tmp_path)
    assert len(before.findings) == 1 and len(before.invocations) == 6
    document.write_text(text.replace("--no-such-flag", "--json"))
    after = checker.scan(tmp_path)
    assert not after.findings
    assert len(after.invocations) == after.parsed == 6


def test_neither_command_dispatch_nor_handlers_execute(tmp_path, monkeypatch):
    from lib.cicd import cli

    def forbidden(*args, **kwargs):
        raise AssertionError("syntax checking dispatched a real command")
    monkeypatch.setattr(cli, "main", forbidden)
    for name in vars(cli):
        if name.startswith("cmd_"):
            monkeypatch.setattr(cli, name, forbidden)
    cases.populate(tmp_path, "good-basic")
    assert not checker.scan(tmp_path).findings
    assert not (tmp_path / "Makefile").exists()


def test_cli_factory_changes_are_authoritative(tmp_path, monkeypatch):
    cases.populate(tmp_path, "bad-flag")
    real_factory = checker.create_parser

    def expanded_factory():
        parser = real_factory()
        subparsers = next(a for a in parser._actions if isinstance(a, checker.argparse._SubParsersAction))
        subparsers.choices["detect"].add_argument("--no-such-flag", action="store_true")
        return parser
    assert checker.scan(tmp_path).findings
    monkeypatch.setattr(checker, "create_parser", expanded_factory)
    assert not checker.scan(tmp_path).findings


def test_real_document_population_is_measured():
    report = checker.scan(ROOT)
    direct = [i for i in report.invocations if i.path == checker.DOCUMENT]
    assert len(direct) == checker.MIN_INVOCATIONS == 1
    assert {i.argv[0] for i in direct} == {"host-ci"}


def test_unreadable_document_is_not_clean(tmp_path, capsys):
    assert not (tmp_path / checker.DOCUMENT).exists()
    assert checker.main(["--root", str(tmp_path)]) == 1
    output = capsys.readouterr().out
    assert "unreadable population" in output
    assert "below measured floor" in output


def test_dynamic_choice_uses_the_selected_subcommand(tmp_path, monkeypatch):
    cases.populate(tmp_path, "good-basic")
    document = tmp_path / checker.DOCUMENT
    document.write_text(document.read_text().replace(LAUNCHER + " -m lib.cicd detect --json",
                                                    LAUNCHER + ' -m lib.cicd detect --pick "$VALUE"'))
    real_factory = checker.create_parser

    def context_factory():
        parser = real_factory()
        children = next(a for a in parser._actions if isinstance(a, checker.argparse._SubParsersAction)).choices
        children["detect"].add_argument("--pick", choices=["detect-value"])
        children["check"].add_argument("--pick", choices=["neighbor-value"])
        return parser
    monkeypatch.setattr(checker, "create_parser", context_factory)
    assert not checker.scan(tmp_path).findings


@pytest.mark.skipif(shutil.which(sys.executable) is None, reason="Python not on PATH")
def test_parser_gate_runs_without_site_packages(tmp_path):
    cases.populate(tmp_path, "good-basic")
    result = subprocess.run([sys.executable, "-S", str(ROOT / "scripts/check-cpp-init-cicd-args.py"),
                             "--root", str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "5/5 invocations parsed" in result.stdout


@pytest.mark.parametrize("scenario", ["bad-help", "bad-quoting", "bad-outside-shell",
                                      "bad-assigned-python", "bad-scriptdir-root", "bad-quoted-heredoc"])
def test_repairing_an_unsupported_shape_stops_detection(tmp_path, scenario):
    cases.populate(tmp_path, scenario)
    before = checker.scan(tmp_path)
    assert len(before.findings) == 1, "the planted condition must be the sole finding"
    document = tmp_path / checker.DOCUMENT
    text = document.read_text()
    if scenario == "bad-help":
        assert text.count("--help") == 1
        document.write_text(text.replace("--help", ""))
    elif scenario == "bad-quoting":
        assert text.count('"unterminated') == 1
        document.write_text(text.replace('"unterminated', '"unterminated"'))
    elif scenario == "bad-outside-shell":
        assert "Run `" + LAUNCHER + " -m lib.cicd detect --json`." in text
        document.write_text(text.split("Run `", 1)[0] + "```bash\n" + LAUNCHER + " -m lib.cicd detect --json\n```\n")
    elif scenario == "bad-assigned-python":
        helper = tmp_path / "scripts/assigned.py"
        assert 'cmd = "python -P -m lib.cicd detect --json"' in helper.read_text()
        helper.write_text('import subprocess\nsubprocess.run("python -P -m lib.cicd detect --json", shell=True)\n')
    elif scenario == "bad-scriptdir-root":
        parent = tmp_path / "scripts/parent.sh"
        assert 'SCRIPT_DIR="$PWD/foreign"' in parent.read_text()
        parent.write_text(parent.read_text().replace('SCRIPT_DIR="$PWD/foreign"',
                          'SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"'))
    else:
        assert text.count("--no-such-flag") == 1
        document.write_text(text.replace("--no-such-flag", "--json"))
    after = checker.scan(tmp_path)
    assert not after.findings
    assert after.parsed == len(after.invocations) == 6


@pytest.mark.parametrize("scenario", ["bad-backtick-echo", "bad-expanding-heredoc"])
def test_quoting_the_reported_substitution_stops_detection(tmp_path, scenario):
    cases.populate(tmp_path, scenario)
    document = tmp_path / checker.DOCUMENT
    text = document.read_text()
    assert text.count("--no-such-flag") == 1, "the fixture contains the reported command text"
    before = checker.scan(tmp_path)
    assert len(before.findings) == 1 and len(before.invocations) == 5
    if scenario == "bad-backtick-echo":
        assert 'echo "`$CPP_DIR' in text
        text = text.replace('echo "`$CPP_DIR', "echo '`$CPP_DIR").replace('--no-such-flag`"', "--no-such-flag`'")
    else:
        assert "cat <<DATA" in text
        text = text.replace("cat <<DATA", "cat <<'DATA'")
    document.write_text(text)
    after = checker.scan(tmp_path)
    assert not after.findings
    assert after.parsed == len(after.invocations) == 5


def helper_with(tmp_path, *lines):
    """good-basic plus a helper script the document calls, holding the given launch lines."""
    cases.populate(tmp_path, "good-basic")
    (tmp_path / "scripts" / "direct.sh").write_text("#!/bin/sh\n" + "\n".join(lines) + "\n")
    document = tmp_path / checker.DOCUMENT
    document.write_text(document.read_text().replace("```bash\n", '```bash\nbash "$CPP_DIR/scripts/direct.sh"\n', 1))
    return checker.scan(tmp_path)


@pytest.mark.parametrize("launcher, finding", [
    ("python " + "-m lib.cicd detect --json", "lacks -P (safe path)"),
    ("python -B " + "-m lib.cicd detect --json", "lacks -P (safe path)"),
    ("python -P -W error " + "-m lib.cicd detect --json", "unrecognized lib.cicd launcher"),
    ("env -P " + "-m lib.cicd detect --json", "unrecognized lib.cicd launcher"),
])
def test_unsafe_or_unrecognized_helper_launcher_is_named(tmp_path, launcher, finding):
    """Issue #2223: a helper script may launch python itself, with -P or -I, and
    accepting interpreter flags must not widen what counts as a launcher."""
    report = helper_with(tmp_path, launcher)
    assert len(report.findings) == 1 and finding in report.findings[0], report.findings
    assert report.findings[0].startswith("scripts/direct.sh:")


@pytest.mark.parametrize("flags", ["-P", "-I", "-PB", "-B -P", "-I -B"])
def test_safe_path_flag_forms_are_accepted_in_a_helper(tmp_path, flags):
    report = helper_with(tmp_path, "python3 " + flags + " -m lib.cicd detect --json")
    assert not report.findings, report.findings
    assert len(report.invocations) == report.parsed == 6


@pytest.mark.parametrize("direct", [
    "python " + "-m lib.cicd detect --json",
    "python -P " + "-m lib.cicd detect --json",
    'PYTHONPATH="$CPP_DIR" uv run --project "$CPP_DIR" python -P ' + "-m lib.cicd detect --json",
])
def test_a_direct_python_launch_in_the_document_is_a_finding(tmp_path, direct):
    """Issue #2233: the document launches lib.cicd through the launcher, even where
    the direct line carries its own isolation."""
    cases.populate(tmp_path, "good-basic")
    document = tmp_path / checker.DOCUMENT
    document.write_text(document.read_text().replace("```bash\n", "```bash\n" + direct + "\n", 1))
    report = checker.scan(tmp_path)
    assert len(report.findings) == 1, report.findings
    assert "direct python launch of lib.cicd in the document" in report.findings[0]
    assert len(report.invocations) == 6, "the direct launch is still counted and its arguments parsed"


@pytest.mark.parametrize("options", [
    "", " --system", ' --uv-python 3.11', ' --uv-env "$RUNTIME/venv"',
    ' --uv-python 3.11 --uv-env "$RUNTIME/venv"', ' --existing-env',
])
def test_launcher_with_its_own_options_is_the_document_launcher(tmp_path, options):
    cases.populate(tmp_path, "good-basic")
    document = tmp_path / checker.DOCUMENT
    line = LAUNCHER + options + " -m lib.cicd detect --json"
    document.write_text(document.read_text().replace("```bash\n", "```bash\n" + line + "\n", 1))
    report = checker.scan(tmp_path)
    assert not report.findings, report.findings
    assert len(report.invocations) == report.parsed == 6


@pytest.mark.parametrize("line, finding", [
    (LAUNCHER + " --bogus -m lib.cicd detect --json", "unrecognized lib.cicd launcher"),
    (LAUNCHER + ' --uv-env "" -m lib.cicd detect --json', "unrecognized lib.cicd launcher"),
    ("./cpp-python.sh -m lib.cicd detect --json", "unrecognized lib.cicd launcher"),
    # combinations the launcher itself refuses
    (LAUNCHER + " --system --uv-python 3.11 -m lib.cicd detect --json", "unrecognized lib.cicd launcher"),
    (LAUNCHER + " --existing-env --system -m lib.cicd detect --json", "unrecognized lib.cicd launcher"),
    (LAUNCHER + " --uv-python -m lib.cicd detect --json", "unrecognized lib.cicd launcher"),
    ("$CPP_DIR/scripts/other-python.sh -m lib.cicd detect --json", "unrecognized lib.cicd launcher"),
    (LAUNCHER + " -m lib.cicd detect --no-such-flag", "arguments rejected by real"),
])
def test_a_launcher_line_the_checker_cannot_vouch_for_is_named(tmp_path, line, finding):
    cases.populate(tmp_path, "good-basic")
    document = tmp_path / checker.DOCUMENT
    document.write_text(document.read_text().replace("```bash\n", "```bash\n" + line + "\n", 1))
    report = checker.scan(tmp_path)
    assert any(finding in found for found in report.findings), report.findings


def test_a_launcher_line_that_opens_a_multi_line_code_block_is_read(tmp_path):
    """/cpp:init runs inline code as `"$CPP_DIR/scripts/cpp-python.sh" --system -c '` and the code
    on the lines after it. The opening line cannot be tokenized whole; the launcher's path before
    the quote can, and it must not be reported as unreadable quoting (#2223)."""
    cases.populate(tmp_path, "good-basic")
    document = tmp_path / checker.DOCUMENT
    block = "RESULT=$(" + LAUNCHER + " --system -c '\nimport json\nprint(json.dumps([]))\n' \"$CPP_DIR\")\n"
    document.write_text(document.read_text().replace("```bash\n", "```bash\n" + block, 1))
    report = checker.scan(tmp_path)
    assert not report.findings, report.findings


def test_an_unreadable_helper_line_that_opens_no_code_block_is_still_named(tmp_path):
    cases.populate(tmp_path, "good-basic")
    document = tmp_path / checker.DOCUMENT
    line = 'bash "$CPP_DIR/scripts/some-helper.sh" --note \'unterminated\n'
    document.write_text(document.read_text().replace("```bash\n", "```bash\n" + line, 1))
    report = checker.scan(tmp_path)
    assert any("unrecognized helper-reference quoting" in found for found in report.findings), report.findings
