from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)
from pydantic_core import ErrorDetails, PydanticCustomError

from orbit.agent.domain.config_errors import ConfigError, dotted
from orbit.agent.domain.layers import DEFAULT, Layer, UserConfigError, UserRoles
from orbit.agent.domain.roles import PLAIN_NAME, Role, ServerGrant
from orbit.agent.domain.tools import ORBIT_TOOLS
from orbit.protocol.transport import is_loopback

MCP_TABLE = "mcp"

TRANSPORT_FIELDS = frozenset({"command", "url"})

TRANSPORT_RULE = "a server has either a command or a url"

HEADERS_RULE = "headers go with a url, not a command"

SERVER_FIELD_BELONGS_IN_PROJECT = (
    "belongs in the project's .orbit/config.toml; the user config sets only a server's command,"
    " url, env and headers"
)

URL_SCHEMES = frozenset({"http", "https"})

PLAIN_HTTP_RULE = "url must use https unless it's on this machine."

KIRO_URL_RULE = "Kiro takes a tool server's url only over https, or over http to a loopback host."

MAX_SERVER_NAME_CHARACTERS = 64


def _server_name(name: str) -> str:
    if (
        not PLAIN_NAME.fullmatch(name)
        or "__" in name
        or name.endswith("_")
        or len(name) > MAX_SERVER_NAME_CHARACTERS
    ):
        raise PydanticCustomError(
            "server_name",
            "a server's name is a plain name of at most {limit} characters: letters, digits,"
            " - and _, without __ and not ending in _",
            {"limit": MAX_SERVER_NAME_CHARACTERS},
        )
    if name in ORBIT_TOOLS:
        raise PydanticCustomError(
            "server_name",
            "{name} is one of orbit's tools; give the server another name",
            {"name": name},
        )
    return name


ServerName = Annotated[str, AfterValidator(_server_name)]


def _checked_command(command: tuple[str, ...]) -> tuple[str, ...]:
    if not command or not command[0].strip():
        raise ValueError("a command starts with its program")
    return command


Command = Annotated[tuple[str, ...], AfterValidator(_checked_command)]


def _checked_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in URL_SCHEMES or not parts.netloc:
        raise ValueError(f"{url} isn't an http:// or https:// URL")
    return url


Url = Annotated[str, AfterValidator(_checked_url)]


def _is_in_the_clear(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "http" and not is_loopback(parts.hostname or "")


def _refuse_in_the_clear(url: str | None) -> None:
    if url is not None and _is_in_the_clear(url):
        raise PydanticCustomError("server_url", PLAIN_HTTP_RULE)


def refuse_kiro_mcp_url(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.scheme not in URL_SCHEMES or not parts.hostname or _is_in_the_clear(url):
        return f"Kiro can't take orbit's tools at {url}: {KIRO_URL_RULE}"
    return None


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class McpServer(_Config):
    command: Command | None = Field(
        default=None,
        description=(
            "The command that starts it, as a process of orbit's: its program and arguments."
        ),
    )
    url: Url | None = Field(
        default=None, description="The URL it serves MCP at, if orbit doesn't start it."
    )
    env: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Its environment variables; $NAME or ${NAME} in a value is filled in from orbit's."
        ),
    )
    headers: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "With a url, its HTTP headers; $NAME or ${NAME} in a value is filled in from orbit's."
        ),
    )
    shared: bool = Field(
        default=True,
        description=(
            "Whether the agents share one connection to it, rather than each having its own."
        ),
    )
    idle_minutes: int = Field(
        default=10, gt=0, description="How long a connection it's idle on is kept, in minutes."
    )
    timeout_seconds: int = Field(
        default=300, gt=0, description="How long a call to one of its tools may take, in seconds."
    )
    approve: bool | tuple[str, ...] = Field(
        default=False,
        description=(
            "Which of its tools' calls wait for you to allow or deny them: none, all (true),"
            " or a list."
        ),
    )

    @property
    def idle(self) -> timedelta:
        return timedelta(minutes=self.idle_minutes)

    @property
    def timeout(self) -> timedelta:
        return timedelta(seconds=self.timeout_seconds)

    @model_validator(mode="after")
    def _reached_one_way(self) -> Self:
        if (self.command is None) == (self.url is None):
            raise PydanticCustomError("server_transport", TRANSPORT_RULE)
        if self.headers and self.url is None:
            raise PydanticCustomError("server_headers", HEADERS_RULE)
        _refuse_in_the_clear(self.url)
        return self


class ServerFields(_Config):
    command: Command | None = None
    url: Url | None = None
    env: dict[str, str] | None = None
    headers: dict[str, str] | None = None

    @model_validator(mode="after")
    def _reached_one_way(self) -> Self:
        if self.command is not None and self.url is not None:
            raise PydanticCustomError("server_transport", TRANSPORT_RULE)
        _refuse_in_the_clear(self.url)
        return self


class _UserServers(BaseModel):
    model_config = ConfigDict(frozen=True)

    mcp: dict[str, ServerFields]


@dataclass(frozen=True)
class MergedServers:
    tables: Any
    layers: dict[str, dict[str, Layer]]


def merge_servers(given: object, project: Layer, user: UserRoles) -> MergedServers:
    """Raises :class:`UserConfigError` naming each of the user config's server fields that's invalid
    or that it can't set, each server it adds, or each server reached by its command it gives
    ``headers``."""
    overrides = _user_servers(user.servers)
    if not isinstance(given, dict):
        return MergedServers(given, {})
    _refuse_added(overrides, given)
    merged = {
        name: _merged(table, overrides.get(name), project, user.layer)
        for name, table in given.items()
    }
    _refuse_headers_with_command(overrides, merged)
    return _split(merged)


def _refuse_added(overrides: Collection[str], declared: Collection[str]) -> None:
    if added := [name for name in overrides if name not in declared]:
        raise UserConfigError("\n".join(map(added_server_note, added)))


def _refuse_headers_with_command(
    overrides: Mapping[str, ServerFields], merged: Mapping[str, tuple[object, object]]
) -> None:
    if misplaced := [
        name
        for name, override in overrides.items()
        if override.headers and _is_reached_by_command(merged[name][0])
    ]:
        raise UserConfigError(
            "\n".join(f"mcp.{name}.headers: {HEADERS_RULE}" for name in misplaced)
        )


def _is_reached_by_command(table: object) -> bool:
    return isinstance(table, dict) and "command" in table and "url" not in table


def _split(merged: Mapping[str, tuple[object, dict[str, Layer]]]) -> MergedServers:
    return MergedServers(
        {name: table for name, (table, _) in merged.items()},
        {name: layers for name, (_, layers) in merged.items()},
    )


def added_server_note(name: str) -> str:
    return f"mcp.{name}: the user config can't add servers; declare it in .orbit/config.toml."


def _user_servers(given: object) -> dict[str, ServerFields]:
    try:
        return _UserServers.model_validate({MCP_TABLE: given}).mcp
    except ValidationError as exc:
        raise UserConfigError(_user_server_problems(exc)) from None


def _user_server_problems(error: ValidationError) -> str:
    return "\n".join(f"{dotted(problem['loc'])}: {_why(problem)}" for problem in error.errors())


def _why(problem: ErrorDetails) -> str:
    if problem["type"] == "extra_forbidden":
        return SERVER_FIELD_BELONGS_IN_PROJECT
    return problem["msg"]


def _merged(
    given: object, override: ServerFields | None, project: Layer, user: Layer
) -> tuple[object, dict[str, Layer]]:
    if not isinstance(given, dict):
        return given, {}
    users = {} if override is None else override.model_dump(exclude_unset=True)
    replaced = _replaced_by(users.keys())
    fields = {key: value for key, value in given.items() if key not in replaced} | users
    layers = dict.fromkeys(McpServer.model_fields, DEFAULT) | dict.fromkeys(given, project)
    return fields, layers | dict.fromkeys(users.keys() | replaced, user)


def _replaced_by(overridden: Collection[str]) -> frozenset[str]:
    if "command" in overridden:
        return TRANSPORT_FIELDS | {"headers"}
    if "url" in overridden:
        return TRANSPORT_FIELDS
    return frozenset()


def check_role_servers(
    servers: Mapping[str, McpServer], roles: Mapping[str, Role], users: Collection[str] = ()
) -> None:
    """Raises :class:`ConfigError` naming each of the project's problems, then
    :class:`UserConfigError` each of the problems of the roles the user config gives, ``users``."""
    by_role = {name: _grant_problems(name, role, servers) for name, role in roles.items()}
    project = [*_problems_of(by_role, set(roles) - set(users)), *_approve_problems(servers, roles)]
    if project:
        raise ConfigError("\n".join(project))
    if users_problems := _problems_of(by_role, users):
        raise UserConfigError("\n".join(users_problems))


def _problems_of(by_role: Mapping[str, list[str]], names: Collection[str]) -> list[str]:
    return [problem for name, problems in by_role.items() if name in names for problem in problems]


def _grant_problems(name: str, role: Role, servers: Mapping[str, McpServer]) -> list[str]:
    return [
        f"roles.{name}.tools.mcp: {grant.server} isn't a declared MCP server; {_declared(servers)}."
        for grant in role.tools.mcp
        if grant.server not in servers
    ]


def _declared(servers: Collection[str]) -> str:
    if not servers:
        return "declare it in an [mcp.<name>] table of .orbit/config.toml"
    return f"the declared ones are {', '.join(servers)}"


def _approve_problems(servers: Mapping[str, McpServer], roles: Mapping[str, Role]) -> Iterator[str]:
    for name, server in servers.items():
        listed = _listed_tools(_grants_of(name, roles))
        if isinstance(server.approve, bool) or listed is None:
            continue
        yield from (
            f"mcp.{name}.approve: {tool} isn't a tool any role allowing {name} lists; they list"
            f" {', '.join(listed)}."
            for tool in _unlisted(server.approve, listed)
        )


def _unlisted(tools: Iterable[str], listed: Collection[str]) -> list[str]:
    return [tool for tool in tools if tool not in listed]


def _grants_of(server: str, roles: Mapping[str, Role]) -> list[ServerGrant]:
    return [grant for role in roles.values() for grant in role.tools.mcp if grant.server == server]


def _listed_tools(grants: Sequence[ServerGrant]) -> tuple[str, ...] | None:
    lists = [grant.tools for grant in grants]
    if not lists or None in lists:
        return None
    return _each_once(lists)


def _each_once(lists: Iterable[tuple[str, ...] | None]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(tool for tools in lists if tools for tool in tools))
