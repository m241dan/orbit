import hashlib
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.domain.roles import Role, ServerGrant

SEPARATOR = "__"

MAX_NAME_CHARACTERS = 128

HASH_LENGTH = 8

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
_VARIABLE = re.compile(
    r"\$(?:\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)\}|(?P<bare>[A-Za-z_][A-Za-z0-9_]*))"
)


@dataclass(frozen=True)
class UpstreamTool:
    name: str
    description: str | None
    input_schema: Mapping[str, Any]


@dataclass(frozen=True)
class ProxiedTool:
    name: str
    server: str
    tool: UpstreamTool


@dataclass(frozen=True)
class UnsetVariable:
    name: str

    @property
    def message(self) -> str:
        return f"{self.name} isn't set in orbit's environment or credentials.toml."


@dataclass(frozen=True)
class FilledServer:
    env: dict[str, str]
    headers: dict[str, str]


@dataclass(frozen=True)
class RefusedCredentials:
    status: int


type FailureReason = str | RefusedCredentials


def name_proxied_tool(server: str, tool: str) -> str:
    whole = f"{server}{SEPARATOR}{tool}"
    name = _UNSAFE.sub("_", whole)
    return name if len(name) <= MAX_NAME_CHARACTERS else _hashed(name, whole)


def _hashed(name: str, whole: str) -> str:
    digest = hashlib.sha256(whole.encode()).hexdigest()[:HASH_LENGTH]
    return f"{name[: MAX_NAME_CHARACTERS - HASH_LENGTH - 1]}-{digest}"


def name_unique_tools(server: str, offered: Sequence[UpstreamTool]) -> tuple[str, ...]:
    wholes = [f"{server}{SEPARATOR}{tool.name}" for tool in offered]
    names = [name_proxied_tool(server, tool.name) for tool in offered]
    counts = Counter(names)
    return tuple(
        _hashed(name, whole) if counts[name] > 1 and name != whole else name
        for name, whole in zip(names, wholes, strict=True)
    )


def is_proxied(name: str) -> bool:
    return SEPARATOR in name


def find_grant(role: Role, server: str) -> ServerGrant | None:
    return next((grant for grant in role.tools.mcp if grant.server == server), None)


def list_proxied_tools(
    server: str, grant: ServerGrant, offered: Sequence[UpstreamTool]
) -> tuple[ProxiedTool, ...]:
    return tuple(
        ProxiedTool(name, server, tool)
        for name, tool in zip(name_unique_tools(server, offered), offered, strict=True)
        if grant.tools is None or tool.name in grant.tools
    )


def find_proxied(tools: Sequence[ProxiedTool], name: str) -> ProxiedTool | None:
    return next((tool for tool in tools if tool.name == name), None)


def word_missing_tool_notices(
    server: str, roles: Mapping[str, Role], offered: Sequence[UpstreamTool]
) -> tuple[str, ...]:
    names = {tool.name for tool in offered}
    return tuple(
        f"{server} offers no tool {tool}, which roles.{role}.tools.mcp names."
        for role, tool in _listed(server, roles)
        if tool not in names
    )


def _listed(server: str, roles: Mapping[str, Role]) -> Iterator[tuple[str, str]]:
    for name, role in roles.items():
        grant = find_grant(role, server)
        listed = () if grant is None or grant.tools is None else grant.tools
        yield from ((name, tool) for tool in listed)


def find_variables(env: Mapping[str, str]) -> tuple[str, ...]:
    found = (
        match["braced"] or match["bare"]
        for value in env.values()
        for match in _VARIABLE.finditer(value)
    )
    return tuple(dict.fromkeys(found))


def fill_env(env: Mapping[str, str], values: Mapping[str, str]) -> dict[str, str] | UnsetVariable:
    unset = [name for name in find_variables(env) if name not in values]
    if unset:
        return UnsetVariable(unset[0])
    return {
        key: _VARIABLE.sub(lambda match: values[match["braced"] or match["bare"]], value)
        for key, value in env.items()
    }


def find_server_variables(server: McpServer) -> tuple[str, ...]:
    return tuple(dict.fromkeys((*find_variables(server.env), *find_variables(server.headers))))


def fill_server(server: McpServer, values: Mapping[str, str]) -> FilledServer | UnsetVariable:
    env = fill_env(server.env, values)
    if isinstance(env, UnsetVariable):
        return env
    headers = fill_env(server.headers, values)
    if isinstance(headers, UnsetVariable):
        return headers
    return FilledServer(env, headers)


def needs_approval(server: McpServer, tool: str) -> bool:
    return server.approve is True or (
        not isinstance(server.approve, bool) and tool in server.approve
    )


def word_declined(name: str) -> str:
    return f"The user declined {name}."


def word_refusal(role: str, name: str) -> str:
    return f"roles.{role} doesn't allow {name}."


def word_call_failure(server: str, reason: FailureReason) -> str:
    if isinstance(reason, RefusedCredentials):
        return f"MCP server {server} refused orbit's credentials (HTTP {reason.status})."
    return f"MCP server {server} failed: {reason.rstrip('.')}."


def word_failure_notice(server: str, reason: FailureReason) -> str:
    return f"{word_call_failure(server, reason)} Agents' calls to it return errors until it starts."
