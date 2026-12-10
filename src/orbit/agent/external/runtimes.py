"""What each runtime this version of orbit knows is, can do and the models it takes, as its
launcher declares them and the package's ``runtimes.toml`` and the user config give its aliases:
what start-up looks for, the notes call it, and the roles are held to as they're loaded."""

import subprocess
from datetime import timedelta
from pathlib import Path

from orbit.agent.domain.runtimes import (
    CLAUDE,
    KIRO,
    Capabilities,
    FullIdRule,
    RuntimeDescription,
    RuntimeRules,
    load_model_tables,
    model_aliases,
)
from orbit.agent.external.built_in_roles import ROLE_DIRECTORY
from orbit.agent.external.claude_cli import ClaudeCliRunner
from orbit.agent.external.kiro_acp_runner import KiroAcpRunner
from orbit.agent.external.processes import run_first_to_kill
from orbit.agent.external.toml_files import read_toml
from orbit.agent.external.user_config import read_user_models

type Runner = type[ClaudeCliRunner] | type[KiroAcpRunner]
"""A runtime's launcher class, which declares what the runtime is, can do and how it tells a
full model id, and builds its launcher, start-up recovery included, from a
:class:`~orbit.agent.external.cli_turns.RunnerWiring` with its ``build``."""

RUNNERS: dict[str, Runner] = {CLAUDE: ClaudeCliRunner, KIRO: KiroAcpRunner}
"""The launcher class of each runtime this version of orbit knows, by name, in order, from which
its description, capabilities, full-id rule and the launcher the CLI builds follow. A runtime is
added in two places: named in the domain's ``RUNTIME_NAMES``, which config and role validation
read, and given its launcher here, in the same order; a test keeps the two in step."""


def describe_runtimes() -> dict[str, RuntimeDescription]:
    """What each runtime this version of orbit knows is, by name, in order, as its launcher
    says: its name in the notes, its executable, what to do to install it, and the oldest
    version of it orbit accepts."""
    return {runtime: runner.description for runtime, runner in RUNNERS.items()}


def list_runtime_capabilities() -> dict[str, Capabilities]:
    """What each runtime this version of orbit knows can do, by name, in order, as its launcher
    says."""
    return {runtime: runner.capabilities for runtime, runner in RUNNERS.items()}


def list_full_model_ids() -> dict[str, FullIdRule]:
    """How each runtime this version of orbit knows tells a full model id, by name, in order,
    as its launcher says."""
    return {runtime: runner.full_model_ids for runtime, runner in RUNNERS.items()}


def list_runtime_names() -> dict[str, str]:
    """How the notes name each runtime this version of orbit knows, by name, in order."""
    return {runtime: described.name for runtime, described in describe_runtimes().items()}


RUNTIMES_FILE = ROLE_DIRECTORY / "runtimes.toml"
"""The aliases of the models each runtime takes, shipped with orbit beside the built-in
roles."""


def read_package_models() -> dict[str, dict[str, str]]:
    """The aliases the package's ``runtimes.toml`` gives each runtime, by name, each with the id
    it resolves to, in order.

    Raises :class:`ConfigError`, naming the file, if it can't be read or is invalid.
    """
    return read_toml(RUNTIMES_FILE, load_model_tables)


def read_runtime_rules(config_dir: Path) -> RuntimeRules:
    """What each runtime this version of orbit knows can do, and the models it takes: the
    package's aliases, with those the user config in ``config_dir`` gives added or in their
    place, and its full ids.

    Raises :class:`ConfigError`, naming the file, if the package's ``runtimes.toml`` or the
    user config can't be read or is invalid, as the user config is when it gives aliases to a
    runtime this version of orbit doesn't know.
    """
    models = model_aliases(
        read_package_models(), read_user_models(config_dir), list_full_model_ids()
    )
    return RuntimeRules(list_runtime_capabilities(), models)


VERSION_WAIT = timedelta(seconds=10)
"""How long a runtime's executable has to print its version before orbit stops asking."""


def read_version(executable: str, argument: str) -> str | None:
    """What ``executable`` prints when run with ``argument`` to tell its version, or ``None``
    if it can't be run, exits with a failure or doesn't answer within
    :data:`VERSION_WAIT`."""
    try:
        result = run_first_to_kill(
            (executable, argument),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=VERSION_WAIT.total_seconds(),
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    return result.stdout.decode(errors="replace") if result.returncode == 0 else None
