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
from orbit.agent.external.toml_files import read_toml
from orbit.agent.external.user_config import read_user_models

type Runner = type[ClaudeCliRunner] | type[KiroAcpRunner]

RUNNERS: dict[str, Runner] = {CLAUDE: ClaudeCliRunner, KIRO: KiroAcpRunner}


def describe_runtimes() -> dict[str, RuntimeDescription]:
    return {runtime: runner.description for runtime, runner in RUNNERS.items()}


def list_runtime_capabilities() -> dict[str, Capabilities]:
    return {runtime: runner.capabilities for runtime, runner in RUNNERS.items()}


def list_full_model_ids() -> dict[str, FullIdRule]:
    return {runtime: runner.full_model_ids for runtime, runner in RUNNERS.items()}


def list_runtime_names() -> dict[str, str]:
    return {runtime: described.name for runtime, described in describe_runtimes().items()}


RUNTIMES_FILE = ROLE_DIRECTORY / "runtimes.toml"


def read_package_models() -> dict[str, dict[str, str]]:
    """Raises :class:`ConfigError`, naming the file, when it can't be read or is invalid."""
    return read_toml(RUNTIMES_FILE, load_model_tables)


def read_runtime_rules(config_dir: Path) -> RuntimeRules:
    """Raises :class:`ConfigError`, naming the file, when the package's ``runtimes.toml`` or the
    user config in ``config_dir`` can't be read or is invalid, as one giving aliases to an
    unknown runtime is."""
    models = model_aliases(
        read_package_models(), read_user_models(config_dir), list_full_model_ids()
    )
    return RuntimeRules(list_runtime_capabilities(), models)
