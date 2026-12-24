"""`scripts/cpp-memory` runs CPP's ledger, never a consumer repository's module (issue #2223).

The wrapper is called from any working directory. `python -m` puts that
directory first on the import path, so before the fix a project that had its
own `lib/cpp_memory.py` ran in place of CPP's in all three launch forms. Each
form is exercised here from such a project; the stand-in leaves a marker when
it runs. A caller `PYTHONPATH` that names the project is tried as well.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import uv_child_env

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts" / "cpp-memory"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
#: The interpreter this environment was made from: unlike a virtual environment's, it has a user site.
BASE_PYTHON = getattr(sys, "_base_executable", sys.executable)


def _consumer(tmp_path: Path) -> tuple[Path, Path, Path]:
    home, consumer, marker = tmp_path / "home", tmp_path / "consumer", tmp_path / "stand-in-ran"
    (consumer / "lib").mkdir(parents=True)
    home.mkdir()
    (consumer / "lib" / "cpp_memory.py").write_text(
        f"import pathlib, sys\npathlib.Path({str(marker)!r}).write_text('stand-in ' + ' '.join(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    return home, consumer, marker


def _tools_without_uv(tmp_path: Path) -> str:
    """A PATH with bash, env, python3 and the wrapper's own tools, and no uv."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("bash", "env", "python3", "dirname", "readlink"):
        found = shutil.which(name)
        assert found is not None, name
        (tools / name).symlink_to(found)
    assert shutil.which("uv", path=str(tools)) is None, "negative-fixture precondition: no uv on this PATH"
    return str(tools)


def _run(form: str, tmp_path: Path, *, caller_pythonpath: bool) -> tuple[subprocess.CompletedProcess[str], Path]:
    home, consumer, marker = _consumer(tmp_path)
    env = {key: value for key, value in uv_child_env().items() if key not in {"PYTHONPATH", "CPP_MEMORY_PYTHON"}}
    env.update(HOME=str(home), CPP_MEMORIES_BACKEND="local")
    if caller_pythonpath:
        env["PYTHONPATH"] = str(consumer)
    if form == "explicit":
        env["CPP_MEMORY_PYTHON"] = sys.executable
    elif form == "system":
        env["PATH"] = _tools_without_uv(tmp_path)
    else:
        assert shutil.which("uv", path=env["PATH"]) is not None
    ran = subprocess.run(["bash", str(WRAPPER), "ping"], cwd=consumer, env=env, capture_output=True, text=True,
                         timeout=300, check=False)
    return ran, marker


FORMS = [
    "explicit",
    pytest.param("uv", marks=pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv")),
    "system",
]


def test_the_stand_in_does_shadow_an_unisolated_launch(tmp_path: Path) -> None:
    """Positive control for the fixture: launched the way the wrapper used to, the stand-in runs."""
    home, consumer, marker = _consumer(tmp_path)
    env = {key: value for key, value in os.environ.items() if key != "PYTHONSAFEPATH"}
    env.update(HOME=str(home), PYTHONPATH=str(ROOT), CPP_MEMORIES_BACKEND="local")
    subprocess.run([sys.executable, "-m", "lib.cpp_memory", "ping"], cwd=consumer, env=env, check=True,
                   capture_output=True, timeout=120)
    assert marker.read_text(encoding="utf-8") == "stand-in ping"


@pytest.mark.parametrize("caller_pythonpath", [False, True])
@pytest.mark.parametrize("form", FORMS)
def test_wrapper_runs_cpps_ledger_not_a_consumer_module(tmp_path: Path, form: str, caller_pythonpath: bool) -> None:
    ran, marker = _run(form, tmp_path, caller_pythonpath=caller_pythonpath)
    assert not marker.exists(), f"a consumer lib/cpp_memory.py ran in place of CPP's ledger ({form})\n{ran.stderr}"
    assert ran.returncode == 0, ran.stdout + ran.stderr
    # The real module answered: its ping is a JSON object naming the backend.
    report = json.loads(ran.stdout)
    assert {"backend", "available", "reachable"} <= set(report), report


def test_an_interpreter_without_the_safe_path_flag_still_runs_cpps_ledger(tmp_path: Path) -> None:
    """Python older than 3.11 has no -P. The wrapper then runs isolated (-I) with the checkout put
    on the path by hand. A stand-in interpreter that refuses -P stands for the older Python."""
    home, consumer, marker = _consumer(tmp_path)
    old = tmp_path / "old-python"
    old.write_text(
        '#!/bin/bash\ncase "$1" in -P) echo "unknown option -P" >&2; exit 2 ;; esac\n'
        f'printf "%s\\n" "$1" > "{tmp_path / "first-flag"}"\nexec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )
    old.chmod(0o755)
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env.update(HOME=str(home), CPP_MEMORIES_BACKEND="local", CPP_MEMORY_PYTHON=str(old), PYTHONPATH=str(consumer))
    ran = subprocess.run(["bash", str(WRAPPER), "ping"], cwd=consumer, env=env, capture_output=True, text=True,
                         timeout=120, check=False)
    assert not marker.exists(), ran.stderr
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert (tmp_path / "first-flag").read_text(encoding="utf-8").strip() == "-I"
    assert "backend" in json.loads(ran.stdout)


def test_the_isolated_fallback_still_sees_the_users_own_site_packages(tmp_path: Path) -> None:
    """-I drops the user site, where a `pip install --user` psycopg lives; the fallback adds it
    back, so an older host does not silently fall to the local store. Measured with a marker
    module in a throwaway user base, never the real one."""
    home, consumer, _ = _consumer(tmp_path)
    base = tmp_path / "userbase"
    probe = subprocess.run(
        [BASE_PYTHON, "-c", "import site; print(site.getusersitepackages())"],
        env={**os.environ, "PYTHONUSERBASE": str(base)}, capture_output=True, text=True, check=True)
    user_site = Path(probe.stdout.strip())
    assert user_site.is_relative_to(base), user_site
    user_site.mkdir(parents=True)
    seen = tmp_path / "user-site-seen"
    (user_site / "sitecustomize_marker.pth").write_text(
        f"import pathlib; pathlib.Path({str(seen)!r}).write_text('seen')\n", encoding="utf-8")
    old = tmp_path / "old-python"
    old.write_text(
        '#!/bin/bash\ncase "$1" in -P) exit 2 ;; esac\n'
        f'exec env PYTHONUSERBASE="{base}" "{BASE_PYTHON}" "$@"\n', encoding="utf-8")
    old.chmod(0o755)
    env = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONNOUSERSITE"}}
    env.update(HOME=str(home), CPP_MEMORIES_BACKEND="local", CPP_MEMORY_PYTHON=str(old))
    ran = subprocess.run(["bash", str(WRAPPER), "ping"], cwd=consumer, env=env, capture_output=True, text=True,
                         timeout=120, check=False)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert seen.is_file(), "the isolated fallback did not add the user's site-packages back"

    # The caller's own policy still holds: with the user site turned off, it stays off.
    seen.unlink()
    off = subprocess.run(["bash", str(WRAPPER), "ping"], cwd=consumer, env={**env, "PYTHONNOUSERSITE": "1"},
                         capture_output=True, text=True, timeout=120, check=False)
    assert off.returncode == 0, off.stdout + off.stderr
    assert not seen.exists(), "PYTHONNOUSERSITE was overridden by the isolated fallback"

    # And a virtual environment's interpreter, which has no user site, is not given one.
    venv_old = tmp_path / "old-venv-python"
    venv_old.write_text(
        '#!/bin/bash\ncase "$1" in -P) exit 2 ;; esac\n'
        f'exec env PYTHONUSERBASE="{base}" "{sys.executable}" "$@"\n', encoding="utf-8")
    venv_old.chmod(0o755)
    if sys.prefix != sys.base_prefix:
        inside = subprocess.run(["bash", str(WRAPPER), "ping"], cwd=consumer,
                                env={**env, "CPP_MEMORY_PYTHON": str(venv_old)},
                                capture_output=True, text=True, timeout=120, check=False)
        assert inside.returncode == 0, inside.stdout + inside.stderr
        assert not seen.exists(), "a virtual environment was given the user's site-packages"


def test_a_checkout_path_with_a_colon_is_refused(tmp_path: Path) -> None:
    """A path ENDING in a colon would leave an empty PYTHONPATH entry, which Python reads as the
    working directory. The wrapper refuses, and nothing of the consumer's runs."""
    home, consumer, marker = _consumer(tmp_path)
    odd = tmp_path / "checkout:" / "scripts"
    odd.mkdir(parents=True)
    shutil.copy2(WRAPPER, odd / "cpp-memory")
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env.update(HOME=str(home), CPP_MEMORIES_BACKEND="local", CPP_MEMORY_PYTHON=sys.executable)
    ran = subprocess.run(["bash", str(odd / "cpp-memory"), "ping"], cwd=consumer, env=env, capture_output=True,
                         text=True, timeout=60, check=False)
    assert ran.returncode == 2 and "contains a colon" in ran.stderr, ran.stdout + ran.stderr
    assert not marker.exists()
