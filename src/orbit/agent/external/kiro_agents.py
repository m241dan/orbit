import contextlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from orbit.agent.application.ports import LaunchPlan
from orbit.agent.domain.mcp_servers import refuse_kiro_mcp_url
from orbit.agent.domain.run_proxy import QUIET_SETTINGS
from orbit.agent.domain.runtimes import KIRO
from orbit.agent.domain.tools import FETCH_PAGE, orbit_tool_grant
from orbit.protocol import Settings, WorkspaceLevel

AGENTS_HOME_DIR = ".kiro/agents"
AGENTS_DIR = Path("~") / AGENTS_HOME_DIR
CLI_SETTINGS_FILE = ".kiro/settings/cli.json"
PREFIX = "orbit-"
SERVER = "orbit"
MAX_AGE = timedelta(days=1)


def kiro_tool_name(tool: str) -> str:
    return f"@{SERVER}/{tool}"


READ_SELECTOR = "read"
WRITE_SELECTOR = "write"
WEB_SELECTOR = "web"
BUILTIN_SELECTOR = "@builtin"
MCP_CAPABILITY = "mcp"
FS_READ = "fs_read"
FS_WRITE = "fs_write"
BUILTIN_CAPABILITY = "builtin"
WEB_FETCH = "web_fetch"
WEB_CAPABILITIES = (WEB_FETCH, "web_search")


@dataclass(frozen=True)
class AcpAccess:
    selectors: tuple[str, ...] = ()
    allowed: tuple[str, ...] = ()
    denied: tuple[str, ...] = ()


LEVEL_ACP_ACCESS: dict[WorkspaceLevel, AcpAccess] = {
    "none": AcpAccess(),
    "read": AcpAccess((READ_SELECTOR,), (FS_READ,)),
    "write": AcpAccess((READ_SELECTOR, WRITE_SELECTOR), (FS_READ, FS_WRITE)),
    "shell": AcpAccess((BUILTIN_SELECTOR,), (BUILTIN_CAPABILITY,)),
}


def grant_acp_access(settings: Settings, tools: Sequence[str]) -> AcpAccess:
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
    replaced = (WEB_FETCH,) if FETCH_PAGE in tools else ()
    return tuple(each for each in WEB_CAPABILITIES if each not in replaced), replaced


def list_permission_rules(access: AcpAccess) -> list[dict[str, str]]:
    return [
        *({"capability": capability, "effect": "allow"} for capability in access.allowed),
        *({"capability": capability, "effect": "deny"} for capability in access.denied),
    ]


class ToolAddressRefused(RuntimeError):
    """Raised when Kiro wouldn't take the address of orbit's tools a config would name."""


def build_kiro_acp_agent_config(rules: str, launch: LaunchPlan, url: str) -> dict[str, Any]:
    """The Kiro agent config naming orbit's tools at ``url``. Raises :class:`ToolAddressRefused`
    with the reason when Kiro wouldn't take ``url``."""
    refused = refuse_kiro_mcp_url(url)
    if refused is not None:
        raise ToolAddressRefused(refused)
    granted = orbit_tool_grant(launch.tools).granted
    access = grant_acp_access(launch.settings, launch.tools)
    matches = [f"{SERVER}/{tool}" for tool in granted]
    orbit_rules = [{"capability": MCP_CAPABILITY, "match": matches, "effect": "allow"}]
    headers = {"Authorization": f"Bearer {launch.agent.token}"}
    model = launch.settings.model
    return {
        "prompt": f"{rules}\n\n{launch.instructions}",
        "mcpServers": {SERVER: {"url": url, "headers": headers}},
        "includeMcpJson": False,
        **({"model": model} if model else {}),
        "tools": [*(kiro_tool_name(tool) for tool in granted), *access.selectors],
        "permissions": {
            "rules": [*(orbit_rules if granted else []), *list_permission_rules(access)]
        },
    }


def name_contained_config(agent_id: str) -> str:
    return f"{PREFIX}{agent_id}"


def render_agent_config(name: str, config: dict[str, Any]) -> str:
    return json.dumps({"name": name, **config}, indent=2) + "\n"


def build_kiro_home_files(name: str, config: dict[str, Any]) -> dict[str, str]:
    return {
        f"{AGENTS_HOME_DIR}/{name}.json": render_agent_config(name, config),
        CLI_SETTINGS_FILE: json.dumps(dict(QUIET_SETTINGS[KIRO]), indent=2) + "\n",
    }


class KiroAgentFiles:
    def __init__(self, agents_dir: Path = AGENTS_DIR) -> None:
        self.agents_dir = agents_dir.expanduser()

    def sweep(self, now: datetime) -> None:
        """Remove the configs of orbit's agents last written more than :data:`MAX_AGE` before
        ``now``, beside any other orbit sweeping the same directory at once."""
        cutoff = (now - MAX_AGE).timestamp()
        for path in self.agents_dir.glob(f"{PREFIX}*.json"):
            with contextlib.suppress(FileNotFoundError):
                if path.stat().st_mtime < cutoff:
                    path.unlink()
