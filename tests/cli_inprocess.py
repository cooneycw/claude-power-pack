"""Run parser-only CLI cases with fresh module state and restored caller state."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from types import ModuleType


@contextlib.contextmanager
def script_module(script: Path, cwd: Path, arguments: Sequence[str],
                  environment: Mapping[str, str] | None = None) -> Iterator[ModuleType]:
    """Load one invocation without retaining its imports or cached repo roots."""
    previous_cwd = Path.cwd()
    previous_environment = dict(os.environ)
    previous_argv = sys.argv
    previous_path = sys.path[:]
    previous_modules = sys.modules.copy()
    previous_tempdir = tempfile.tempdir
    try:
        os.chdir(cwd)
        if environment is not None:
            os.environ.clear()
            os.environ.update(environment)
        sys.argv = [str(script), *arguments]
        spec = importlib.util.spec_from_file_location("_cpp_test_cli", script)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        yield module
    finally:
        os.chdir(previous_cwd)
        os.environ.clear()
        os.environ.update(previous_environment)
        sys.argv = previous_argv
        sys.path[:] = previous_path
        tempfile.tempdir = previous_tempdir
        for name in set(sys.modules) - previous_modules.keys():
            del sys.modules[name]
        sys.modules.update(previous_modules)


def invoke(script: Path, cwd: Path, arguments: Sequence[str],
           environment: Mapping[str, str] | None = None,
           *, includes_program_name: bool = False) -> subprocess.CompletedProcess[str]:
    """Capture main's own result, without executing or fabricating wrapper footers."""
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        with script_module(script, cwd, arguments, environment) as module:
            argv = [str(script), *arguments] if includes_program_name else list(arguments)
            try:
                status = module.main(argv)
            except SystemExit as exc:
                if exc.code is None:
                    status = 0
                elif isinstance(exc.code, int):
                    status = exc.code
                else:
                    print(exc.code, file=sys.stderr)
                    status = 1
    return subprocess.CompletedProcess(
        [str(script), *arguments], status, stdout.getvalue(), stderr.getvalue(),
    )
