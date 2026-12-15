"""Kiro's agent configs: what each agent runs with, and the files they're written to.

Kiro finds an agent's config by name among the files in ``~/.kiro/agents``, so each agent's is
written there under a name of its own run's, so no other run, workspace or project shares it,
readable by its owner alone as it holds the agent's token, just before the agent
starts, and removed once it ends. Configs a crash left behind are swept away a day later. With
habitats on, the same config goes into the agent's container as a home file instead, written
fresh into its ``~/.kiro/agents`` each turn.
"""

import contextlib
import json
import secrets
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from orbit.agent.application.ports import AgentLaunch
from orbit.agent.domain.tools import FETCH_PAGE, orbit_tool_grant
from orbit.agent.external.whole_files import write_private
from orbit.protocol import Settings, WorkspaceLevel

AGENTS_HOME_DIR = ".kiro/agents"
"""Where in a home Kiro finds its agents' configs."""
AGENTS_DIR = Path("~") / AGENTS_HOME_DIR
CLI_SETTINGS_FILE = ".kiro/settings/cli.json"
"""Where in a home Kiro reads its own settings from."""
QUIET_SETTINGS: dict[str, Any] = {"telemetry.enabled": False, "app.disableAutoupdates": True}
"""The settings keeping Kiro in a container from sending telemetry or updating itself, so it
asks no host beyond those it needs."""
PREFIX = "orbit-"
"""What the names of orbit's agents, and their config files, start with."""
SERVER = "orbit"
"""The name orbit's MCP server goes by in a config."""
MAX_AGE = timedelta(days=1)
"""How old a config file gets before a sweep takes it for a leftover."""


def kiro_tool_name(tool: str) -> str:
    """The name a config gives orbit's ``tool`` by."""
    # One MCP server's tool is @<server>/<tool>, from
    # https://kiro.dev/docs/custom-agents/configuration-reference/.
    return f"@{SERVER}/{tool}"


# Kiro's V3 tool selectors and permission capabilities, from
# https://kiro.dev/docs/cli/v3/agent-config/ and https://kiro.dev/docs/cli/v3/permissions/.
READ_SELECTOR = "read"
"""The selector of the tools that read and search files."""
WRITE_SELECTOR = "write"
"""The selector of the tools that create and edit files."""
WEB_SELECTOR = "web"
"""The selector of the tools that search the web and fetch from it."""
BUILTIN_SELECTOR = "@builtin"
"""The selector of every built-in tool, the web's included."""
MCP_CAPABILITY = "mcp"
"""The capability of calling an MCP server's tools."""
FS_READ = "fs_read"
"""The capability of reading files."""
FS_WRITE = "fs_write"
"""The capability of creating and editing files."""
BUILTIN_CAPABILITY = "builtin"
"""The capability of every built-in tool."""
WEB_FETCH = "web_fetch"
"""The capability of fetching from the web, which ``fetch_page`` replaces while habitats are
enabled."""
WEB_CAPABILITIES = (WEB_FETCH, "web_search")
"""The capabilities of fetching from the web and searching it, which Kiro treats apart."""


@dataclass(frozen=True)
class AcpAccess:
    """What a V3 agent may touch beyond orbit's tools: the tool ``selectors`` it's given, and the
    capabilities its permissions ``allowed`` and ``denied``."""

    selectors: tuple[str, ...] = ()
    allowed: tuple[str, ...] = ()
    denied: tuple[str, ...] = ()


LEVEL_ACP_ACCESS: dict[WorkspaceLevel, AcpAccess] = {
    "none": AcpAccess(),
    "read": AcpAccess((READ_SELECTOR,), (FS_READ,)),
    "write": AcpAccess((READ_SELECTOR, WRITE_SELECTOR), (FS_READ, FS_WRITE)),
    "shell": AcpAccess((BUILTIN_SELECTOR,), (BUILTIN_CAPABILITY,)),
}
"""The access a V3 agent at each workspace level is given, with web access."""


def grant_acp_access(settings: Settings, tools: Sequence[str]) -> AcpAccess:
    """The access a V3 agent with ``settings``, granted orbit's ``tools``, is given: its
    workspace level's, with the web's selector and capabilities added if it has web access; at
    ``shell``, every built-in, with the web's denied unless it has web access. Fetching from the
    web is never allowed, and denied, when it's granted ``fetch_page``, which replaces it, as it
    is while habitats are enabled."""
    level = LEVEL_ACP_ACCESS[settings.workspace_level]
    allowed, replaced = split_web_capabilities(tools)
    if settings.workspace_level == "shell":
        return replace(level, denied=replaced if settings.web else WEB_CAPABILITIES)
    if not settings.web:
        return level
    return replace(
        level,
        selectors=(*level.selectors, WEB_SELECTOR),
        allowed=(*level.allowed, *allowed),
        denied=replaced,
    )


def split_web_capabilities(tools: Sequence[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The web's capabilities an agent with web access, granted orbit's ``tools``, is allowed,
    and those orbit's replace, which it's denied: fetching, when it's granted ``fetch_page``."""
    replaced = (WEB_FETCH,) if FETCH_PAGE in tools else ()
    return tuple(each for each in WEB_CAPABILITIES if each not in replaced), replaced


def list_permission_rules(access: AcpAccess) -> list[dict[str, str]]:
    """The V3 permission rules that allow and deny the capabilities ``access`` names."""
    return [
        *({"capability": capability, "effect": "allow"} for capability in access.allowed),
        *({"capability": capability, "effect": "deny"} for capability in access.denied),
    ]


def build_kiro_acp_agent_config(rules: str, launch: AgentLaunch) -> dict[str, Any]:
    """The V3 config of ``launch``'s Kiro agent, told orbit's ``rules`` and then its role's
    instructions, connected to orbit's MCP server at the launch's URL with its agent's token, and
    to no other, on the launch's model if it names one, given and allowed the orbit tools its
    role is granted and the access its workspace level and web access give."""
    granted = orbit_tool_grant(launch.tools).granted
    access = grant_acp_access(launch.settings, launch.tools)
    matches = [f"{SERVER}/{tool}" for tool in granted]
    orbit_rules = [{"capability": MCP_CAPABILITY, "match": matches, "effect": "allow"}]
    headers = {"Authorization": f"Bearer {launch.agent.token}"}
    model = launch.settings.model
    return {
        "prompt": f"{rules}\n\n{launch.instructions}",
        "mcpServers": {SERVER: {"url": launch.url, "headers": headers}},
        "includeMcpJson": False,
        **({"model": model} if model else {}),
        "tools": [*(kiro_tool_name(tool) for tool in granted), *access.selectors],
        "permissions": {
            "rules": [*(orbit_rules if granted else []), *list_permission_rules(access)]
        },
    }


def name_agent_config(agent_id: str) -> str:
    """A name for agent ``agent_id``'s config no other run shares, which Kiro knows it by."""
    # Agent ids repeat across workspaces, and a guessable name lets a project shadow it.
    return f"{PREFIX}{agent_id}-{secrets.token_hex(8)}"


def name_contained_config(agent_id: str) -> str:
    """The name of agent ``agent_id``'s config in the container its turn runs in, which no other
    run shares, as the container is the turn's own."""
    return f"{PREFIX}{agent_id}"


def render_agent_config(name: str, config: dict[str, Any]) -> str:
    """The text of the config file of the agent named ``name``, holding ``config``."""
    return json.dumps({"name": name, **config}, indent=2) + "\n"


def build_kiro_home_files(name: str, config: dict[str, Any]) -> dict[str, str]:
    """The home files giving a container the agent named ``name`` with ``config``: its config
    file under ``~/.kiro/agents``, as :class:`KiroAgentFiles` writes it on the host, and Kiro's
    own settings, written fresh, holding :data:`QUIET_SETTINGS`."""
    return {
        f"{AGENTS_HOME_DIR}/{name}.json": render_agent_config(name, config),
        CLI_SETTINGS_FILE: json.dumps(QUIET_SETTINGS, indent=2) + "\n",
    }


class KiroAgentFiles:
    """The config files of orbit's Kiro agents in ``agents_dir``."""

    def __init__(self, agents_dir: Path = AGENTS_DIR) -> None:
        self.agents_dir = agents_dir.expanduser()

    def write(self, agent_id: str, config: dict[str, Any]) -> str:
        """Write ``config`` as agent ``agent_id``'s, owner-only, under a name no other run
        shares, and return that name, which Kiro knows it by. Raises ``OSError`` when it can't."""
        name = name_agent_config(agent_id)
        write_private(self._path(name), render_agent_config(name, config))
        return name

    def remove(self, name: str) -> None:
        """Remove the config written under ``name``, if there is one."""
        self._path(name).unlink(missing_ok=True)

    def sweep(self, now: datetime) -> None:
        """Remove the configs of orbit's agents last written more than a day before ``now``."""
        cutoff = (now - MAX_AGE).timestamp()
        for path in self.agents_dir.glob(f"{PREFIX}*.json"):
            # Another orbit may sweep the same directory at once.
            with contextlib.suppress(FileNotFoundError):
                if path.stat().st_mtime < cutoff:
                    path.unlink()

    def _path(self, name: str) -> Path:
        return self.agents_dir / f"{name}.json"
