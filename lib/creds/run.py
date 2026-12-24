"""Secret injection for subprocess execution.

Loads secrets into environment variables and executes a command,
ensuring secrets never appear in CLI arguments or logs.

Usage:
    from lib.creds.run import run_with_secrets

    exit_code = run_with_secrets(
        ["make", "deploy"],
        project_id="my-app",
    )

CLI:
    python -m lib.creds run -- make deploy
"""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
import sys
from collections.abc import Mapping

from .audit import log_action
from .project import get_project_id

logger = logging.getLogger(__name__)


def _get_bundle_provider(provider_name: str | None = None):
    """Get a bundle-capable provider."""
    from .providers.aws import AWSSecretsProvider
    from .providers.dotenv import DotEnvSecretsProvider

    if provider_name == "aws":
        return AWSSecretsProvider()
    elif provider_name == "dotenv":
        return DotEnvSecretsProvider()
    else:
        # Auto-detect: try AWS first, fall back to dotenv
        aws = AWSSecretsProvider()
        if aws.is_available():
            return aws
        return DotEnvSecretsProvider()


#: What `scripts/cpp-python.sh` replaces or removes to isolate CPP's own Python
#: (issue #2233). It hands the caller's value of each over as
#: `CPP_CALLER_<NAME>` with a `CPP_CALLER_<NAME>_PRESENT` marker ("x" or "").
CALLER_NAMES = (
    "PYTHONPATH", "PATH", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "UV_PROJECT",
    "UV_WORKING_DIR", "UV_WORKING_DIRECTORY", "UV_CONFIG_FILE", "PYTHONHOME",
)
_HANDOFF_PREFIXES = ("CPP_CALLER_", "CPP_RUNNER_TARGET_")


def caller_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """The environment the caller typed the command in.

    Launched through `cpp-python.sh`, this process runs with `PYTHONPATH` set to
    the CPP root, CPP's own environment first on `PATH`, and the caller's uv
    and Python settings removed - right for CPP's module, wrong for the
    caller's command, which would import CPP's packages or build against the
    wrong environment. Each handed-over name is put back exactly: restored when
    the caller had it, removed when the caller did not. Every handoff variable
    is then dropped, so the command sees none of them.

    Without a handoff (started some other way) the environment is returned
    unchanged apart from being a copy.
    """
    env = dict(environ)
    for name in CALLER_NAMES:
        marker = env.get(f"CPP_CALLER_{name}_PRESENT")
        if marker is None:
            continue
        if marker == "x":
            env[name] = env.get(f"CPP_CALLER_{name}", "")
        else:
            env.pop(name, None)
    if any(f"CPP_CALLER_{name}_PRESENT" in environ for name in CALLER_NAMES):
        for key in [key for key in env if key.startswith(_HANDOFF_PREFIXES)]:
            del env[key]
    return env


def run_with_secrets(
    command: list[str],
    project_id: str | None = None,
    provider_name: str | None = None,
    extra_env: dict[str, str] | None = None,
) -> int:
    """Execute a command with secrets injected as environment variables.

    Secrets are loaded from the configured provider and set in the
    subprocess environment. They never appear in CLI arguments, logs,
    or the parent process environment.

    Args:
        command: Command and arguments to execute.
        project_id: Override auto-detected project ID.
        provider_name: Force a specific provider ("aws", "dotenv").
        extra_env: Additional environment variables to set.

    Returns:
        The subprocess exit code.
    """
    if not command:
        raise ValueError("command must not be empty")

    if project_id is None:
        project_id = get_project_id()

    provider = _get_bundle_provider(provider_name)
    bundle = provider.get_bundle(project_id)

    if not bundle.secrets:
        logger.info(f"No secrets found for project '{project_id}', "
                     "running command without injection")

    # Build subprocess environment: the caller's own, not the launcher's.
    env = caller_environment(os.environ)
    env.update(bundle.secrets)
    if extra_env:
        env.update(extra_env)

    # Log the action (never the values)
    log_action(
        action="run",
        project_id=project_id,
        details=f"command={shlex.join(command)}, "
                f"secrets_injected={len(bundle.secrets)}, "
                f"provider={provider.name}",
    )

    logger.info(
        f"Running with {len(bundle.secrets)} secrets from {provider.name}: "
        f"{shlex.join(command)}"
    )

    try:
        result = subprocess.run(command, env=env)
        return result.returncode
    except FileNotFoundError:
        print(f"Error: command not found: {command[0]}", file=sys.stderr)
        return 127
    except KeyboardInterrupt:
        return 130
