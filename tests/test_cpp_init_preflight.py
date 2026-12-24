"""Execute the Tier 4 readiness boundary without installation side effects."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / ".claude/commands/cpp/init.md"


@pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash")
@pytest.mark.parametrize("population", ["ready", "missing", "unknown", "malformed-zero"])
def test_tier4_prerequisites_gate_only_tier4(tmp_path, population):
    match = re.search(r"<!-- CPP_TIER4_PREFLIGHT_BEGIN -->\s*```bash\n(.*?)```", INIT.read_text(), re.S)
    assert match, "Tier 4 must have an executable readiness boundary"
    installed = tmp_path / "cpp/scripts"
    installed.mkdir(parents=True)
    (installed / "cpp-install-receipt.py").write_bytes((ROOT / "scripts/cpp-install-receipt.py").read_bytes())
    (installed / "flow-preflight.py").write_text((ROOT / "scripts/flow-preflight.py").read_text())
    checks = [
        dict(id=name, required=True, status="ok", message="", remediation="", evidence={})
        for name in ("uv", "cpp_python")
    ]
    code = 1 if population == "missing" else 3 if population == "unknown" else 0
    if code:
        checks[0]["status"] = population
    report = dict(
        schema=1,
        scope="selected",
        full_host_ready=None,
        selected_checks=["uv", "cpp_python"],
        unexamined_checks=["gh", "bash", "user.name", "user.email", "codex", "engine"],
        checks=checks,
        required_gaps=int(code == 1),
        required_unknown=int(code == 3),
        status="selected_gaps" if code == 1 else "selected_unknown" if code == 3 else "selected_ready",
    )
    raw = installed / "report.json"
    raw.write_text("not JSON" if population == "malformed-zero" else json.dumps(report))
    helper = installed / "flow-preflight.sh"
    helper.write_text(
        '#!/bin/bash\nif [[ "$*" == *--validate-exit* ]]; then\n'
        'exec python3 "$(dirname "$0")/flow-preflight.py" "$@"\nfi\n'
        f'cat "{raw}"\nexit {code}\n'
    )
    sentinel = tmp_path / "tier4-generator"
    script = match[1] + f'\nprintf reached > "{sentinel}"\n'
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        env=dict(os.environ, CPP_DIR=str(installed.parent), CPP_CAPABILITIES_JSON='["cicd"]'),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == (0 if population == "ready" else 1)
    assert sentinel.exists() is (population == "ready")


def test_init_repair_is_allowed_and_cpp_calls_are_process_selected():
    text = INIT.read_text()
    assert "Do not stop authorized setup or repair" in text
    expected = [
        (
            INIT,
            [
                ("host-ci", ("--write",)),
            ],
        ),
        (ROOT / ".claude/commands/flow/auto.md", [("verify", ("--baseline", "--summary")), ("verify", ())]),
    ]
    for path, sites in expected:
        blocks = re.findall(r"```(?:bash|sh)\n(.*?)```", path.read_text(), re.S)
        calls = [
            line.strip()
            for block in blocks
            for line in block.splitlines()
            if "-m lib.cicd" in line and not line.lstrip().startswith("#")
        ]
        observed = []
        for line in calls:
            tail = line.split("-m lib.cicd", 1)[1].strip()
            observed.append(
                (tail.split()[0], tuple(re.findall(r"--(?:json|generate-makefile|summary|write|baseline)\b", tail)))
            )
        assert sorted(observed) == sorted(sites), (path, observed)
        for line in calls:
            if path.name == "auto.md":
                assert 'PYTHONPATH="$CPP_DIR"' in line
                assert 'PYTHONPATH="$CPP_DIR:$PYTHONPATH"' not in line
                assert (
                    'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" python -P -m lib.cicd'
                    in line
                )
                assert (
                    "env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV -u UV_PROJECT "
                    "-u UV_WORKING_DIR -u UV_WORKING_DIRECTORY -u UV_CONFIG_FILE -u PYTHONHOME "
                    '"CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}"'
                ) in line
            else:
                assert 'PYTHONPATH="$CPP_DIR:$PYTHONPATH"' in line
                assert 'uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" python -m lib.cicd' in line
                assert (
                    "env -u UV_PROJECT_ENVIRONMENT "
                    '"CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT-}"'
                ) in line
            assert '"CPP_RUNNER_TARGET_UV_PROJECT_ENVIRONMENT_PRESENT=${UV_PROJECT_ENVIRONMENT+x}"' in line


@pytest.mark.parametrize("mutation", ["wrong-project", "missing-project", "bare-python", "empty"])
def test_process_policy_assertion_rejects_missing_or_changed_sites(tmp_path, monkeypatch, mutation):
    text = INIT.read_text()
    assert text.count('--project "$CPP_DIR"') == 1
    if mutation == "wrong-project":
        text = text.replace('--project "$CPP_DIR"', '--project "."')
    elif mutation == "missing-project":
        text = text.replace('--project "$CPP_DIR" ', "")
    elif mutation == "bare-python":
        text = text.replace('uv run --python 3.11 --no-python-downloads --project "$CPP_DIR" python', "python3")
    else:
        text = "\n".join(line for line in text.splitlines() if "-m lib.cicd" not in line)
    owned = tmp_path / "init.md"
    owned.write_text(text)
    monkeypatch.setitem(globals(), "INIT", owned)
    with pytest.raises(AssertionError):
        test_init_repair_is_allowed_and_cpp_calls_are_process_selected()


def _bash_floor_block(path):
    blocks = re.findall(r"```bash\n(.*?)```", path.read_text(), re.S)
    found = [block for block in blocks if "--checks bash" in block]
    assert len(found) == 1, path
    return found[0]


@pytest.mark.skipif(shutil.which("bash") is None, reason="requires bash")
@pytest.mark.parametrize("document", [INIT, ROOT / ".claude/commands/cpp/update.md"], ids=["init", "update"])
@pytest.mark.parametrize("code, quiet", [(0, True), (1, False), (3, False), (127, False)])
def test_bash_floor_block_is_silent_only_when_the_floor_is_met(tmp_path, document, code, quiet):
    helper = tmp_path / "scripts/flow-preflight.sh"
    helper.parent.mkdir()
    helper.write_text(f"#!/bin/sh\necho 'UNSUPPORTED bash: fixture'\nexit {code}\n")
    helper.chmod(0o755)
    result = subprocess.run(
        ["bash", "-c", _bash_floor_block(document)],
        env=dict(os.environ, CPP_DIR=str(tmp_path)),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    if quiet:
        assert result.stdout == ""
    else:
        assert f"BASH_FLOOR: not met or not verified (exit {code})" in result.stdout


def test_init_asks_the_checkout_on_every_tier_after_locating_it():
    text = INIT.read_text()
    call = text.index('"$CPP_DIR/scripts/flow-preflight.sh" --checks bash')
    assert text.index("## Step 1: Locate CPP Source") < call < text.index("## Step 2: Detect Current State")

