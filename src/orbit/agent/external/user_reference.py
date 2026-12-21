"""Orbit's reference user configuration: every setting the user's own ``config.toml`` in the
config directory can change, commented out at its default under a line saying what it does,
generated from orbit's models, with examples of the tables it may add.

Run as ``python -m orbit.agent.external.user_reference [path]`` to write it, by default to
``USER_REFERENCE_PATH``, the copy shipped with orbit.
"""

import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from orbit.agent.domain.config_update import FOR_EXAMPLE
from orbit.agent.domain.habitat_settings import HabitatSettings, ImageSettings
from orbit.agent.domain.layers import PlannerFields, RoleFields
from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.domain.remotes import RemoteSettings
from orbit.agent.domain.roles import Role
from orbit.agent.domain.server import ServerSettings
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.external.reference_config import fit_setting_line
from orbit.agent.external.toml_comments import (
    choose_output_path,
    comment_out,
    describe_fields,
    describe_values,
    render_example_table,
    render_key_line,
    render_sections,
    write_rendered,
)
from orbit.telemetry.settings import TelemetrySettings

USER_REFERENCE_PATH = Path("src/orbit/agent/external/reference/user-config.toml")
"""Where the user reference is written, relative to the current directory: the copy shipped
with orbit."""

USER_HEADER = (
    "Your own orbit configuration, every setting commented out at its default.",
    "Uncomment the settings you change; the others keep their defaults.",
)

TABLES: tuple[tuple[str, type[BaseModel]], ...] = (
    ("storage", StorageSettings),
    ("server", ServerSettings),
    ("telemetry", TelemetrySettings),
    ("habitats", HabitatSettings),
    ("images", ImageSettings),
    ("roles", RoleFields),
)
"""The user config's tables of settings, each by its header and the model of its fields."""

EXAMPLE_ROLE_MODEL = PlannerFields(model="opus", depth="product")
"""The example of a built-in role's machine fields set for that role alone, the planner's, with
its depth."""
EXAMPLE_PERSONAL_ROLE = "helper"
EXAMPLE_PERSONAL_FIELDS = Role(
    instructions="roles/helper.md",
    lane="helper",
    workspace="snapshot",
    merge=False,
    verify=False,
)
"""The example of a personal role: just the fields it sets."""
PERSONAL_DESCRIPTIONS = {
    **describe_fields(Role),
    "instructions": "What its agents are told about their job: the text, or a file in the config"
    " directory it names.",
}
"""The descriptions of a personal role's fields: a project role's, but its instructions file
read from the config directory."""
EXAMPLE_RUNTIME = "claude"
EXAMPLE_ALIAS = ("fast", "claude-haiku-5-5")
"""The example of an alias added to a runtime's models, and the id it resolves to."""
EXAMPLE_REMOTE = RemoteSettings(url="wss://orbit.example.com:7433", ca="certs/ca.pem")
"""The example of a control plane to join by name."""
EXAMPLE_SERVER = McpServer(command=("/opt/bin/github-mcp", "stdio"))
"""The example of a project's MCP server pointed at this machine's copy."""


def render_user_reference() -> str:
    """The user reference config: a short header; the ``[storage]``, ``[server]``, ``[telemetry]``,
    ``[habitats]``, ``[images]`` and ``[roles]`` tables with each field at its default, unset if it
    has none; then examples of a built-in role's model, the planner's with its depth, a personal
    role, an alias of a runtime's models, a remote and an MCP server override. Everything is
    commented out, each key under its description.
    """
    sections = [
        comment_out(USER_HEADER),
        *(_render_table(header, model) for header, model in TABLES),
        render_example_table(
            "A built-in role's model, effort or runtime for it alone, or the planner's depth.",
            "[roles.planner]",
            EXAMPLE_ROLE_MODEL,
        ),
        render_example_table(
            "A personal role, its instructions a file beside this one or the text.",
            f"[roles.{EXAMPLE_PERSONAL_ROLE}]",
            EXAMPLE_PERSONAL_FIELDS,
            PERSONAL_DESCRIPTIONS,
        ),
        _render_alias_example(),
        render_example_table(
            "A control plane orbit-tui chat --remote work joins.",
            "[remotes.work]",
            EXAMPLE_REMOTE,
        ),
        render_example_table(
            "A project's MCP server pointed at this machine's copy.",
            "[mcp.github]",
            EXAMPLE_SERVER,
        ),
    ]
    return render_sections(sections)


def write_user_reference(path: Path) -> None:
    """Write the user reference config to ``path``."""
    write_rendered(path, render_user_reference())


def _render_table(header: str, model: type[BaseModel]) -> list[str]:
    """The table under ``header``, each of ``model``'s fields at its default under its
    description, unset if it has none, a list too long for one line by how many it holds."""
    defaults: Mapping[str, Any] = model().model_dump(mode="json")
    return [
        f"# [{header}]",
        *describe_values(
            defaults,
            describe_fields(model),
            lambda key, value: fit_setting_line(header, key, value),
        ),
    ]


def _render_alias_example() -> list[str]:
    """The example of an alias added to a runtime's models, under its description."""
    alias, model = EXAMPLE_ALIAS
    return [
        f"# Your own aliases of a runtime's models, or what one resolves to. {FOR_EXAMPLE}",
        f"# [runtimes.{EXAMPLE_RUNTIME}.models]",
        "# An alias, giving the model id it resolves to.",
        render_key_line(alias, model),
    ]


if __name__ == "__main__":
    write_user_reference(choose_output_path(sys.argv, USER_REFERENCE_PATH))
