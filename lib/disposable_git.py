"""Git setup for caller-owned throwaway repositories, never host checkouts."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping
from pathlib import Path


def isolated_git_environment(environment: Mapping[str, str] | None = None) -> dict[str, str]:
    """Keep selected tools, but neither Git routing nor host configuration."""
    source = os.environ if environment is None else environment
    env = {key: value for key, value in source.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_GLOBAL=os.devnull)
    return env


def init_disposable_repository(
    path: Path, *, initial_branch: str | None = None,
    name: str = "Fixture", email: str = "fixture@example.invalid",
    environment: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Initialize a new owned repository and return its isolated command env.

    Avoid repacking short-lived sources; if a caller explicitly forces auto-GC,
    its writers must still finish before commit returns and cleanup can start.
    Callers use the returned environment (or a fresh isolated one) for later Git
    commands. No process environment or pre-existing repository is modified.
    """
    marker = path / ".git"
    if path.is_symlink() or marker.exists() or marker.is_symlink():
        raise ValueError("disposable Git setup requires a new, caller-owned repository")
    env = isolated_git_environment(environment)
    path.mkdir(parents=True, exist_ok=True)

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(path), *args], env=env, check=True,
                       capture_output=True, text=True, timeout=60)

    git("init", "-q", *(["-b", initial_branch] if initial_branch else []))
    for key, value in (
        ("gc.auto", "0"), ("gc.autoDetach", "false"),
        ("commit.gpgsign", "false"), ("core.hooksPath", os.devnull),
        ("user.name", name), ("user.email", email),
    ):
        git("config", "--local", key, value)
    return env
