import tomllib
from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from orbit.agent.domain.config import load_config
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.layers import DEFAULT, Layer, UserConfigError, UserRoles
from orbit.agent.domain.mcp_servers import (
    McpServer,
    MergedServers,
    check_role_servers,
    merge_servers,
    refuse_kiro_mcp_url,
)
from orbit.agent.domain.roles import Role, RoleTools
from orbit.agent.domain.tools import ORBIT_TOOLS

USER = Layer("user", "/home/me/.config/orbit/config.toml")
PROJECT = Layer("project", "/src/app/.orbit/config.toml")
GITHUB = {"command": ["github-mcp-server", "stdio"], "env": {"GITHUB_TOKEN": "$GITHUB_TOKEN"}}
SEMGREP = {"url": "http://127.0.0.1:3010/mcp"}
SERVERS = {
    "github": McpServer.model_validate(GITHUB),
    "semgrep": McpServer.model_validate(SEMGREP),
}


def merged(given: object, user: object = None) -> MergedServers:
    return merge_servers(given, PROJECT, UserRoles(USER, servers=user or {}))


def role(*mcp: object) -> Role:
    return Role(instructions="Work.", tools=RoleTools.model_validate({"mcp": mcp}))


def problems(error: ValidationError) -> list[str]:
    return [problem["msg"] for problem in error.errors()]


@pytest.mark.parametrize(
    "url",
    [
        "https://orbit.example/mcp",
        "https://10.0.0.5:8443/mcp",
        "http://127.0.0.1:47801/mcp",
        "http://localhost:47801/mcp",
        "http://[::1]:47801/mcp",
    ],
)
def test_kiro_takes_tools_over_https_or_over_http_to_a_loopback_host(url: str) -> None:
    assert refuse_kiro_mcp_url(url) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://orbit-gateway-x:8080/mcp",
        "http://10.213.0.2:8080/mcp",
        "http://127.0.0.1.example:8080/mcp",
        "ws://127.0.0.1:47801/mcp",
        "https:///mcp",
        "127.0.0.1:47801/mcp",
    ],
)
def test_kiro_is_refused_tools_in_the_clear_elsewhere_or_off_http_with_the_reason(
    url: str,
) -> None:
    assert refuse_kiro_mcp_url(url) == (
        f"Kiro can't take orbit's tools at {url}: Kiro takes a tool server's url only over"
        " https, or over http to a loopback host."
    )


def test_a_server_started_by_a_command_has_the_defaults() -> None:
    server = McpServer.model_validate(GITHUB)
    assert server.command == ("github-mcp-server", "stdio")
    assert server.env == {"GITHUB_TOKEN": "$GITHUB_TOKEN"}
    assert (server.url, server.headers) == (None, {})
    assert (server.shared, server.idle_minutes, server.timeout_seconds) == (True, 10, 300)
    assert server.approve is False


def test_a_server_parsed_from_toml_carries_its_waits_as_durations() -> None:
    text = 'command = ["semgrep", "mcp"]\nidle_minutes = 3\ntimeout_seconds = 45\n'
    server = McpServer.model_validate(tomllib.loads(text))
    assert (server.idle, server.timeout) == (timedelta(minutes=3), timedelta(seconds=45))


def test_a_server_at_a_url_takes_headers() -> None:
    server = McpServer(url="https://mcp.example.com/mcp", headers={"Authorization": "${TOKEN}"})
    assert server.headers == {"Authorization": "${TOKEN}"}


@pytest.mark.parametrize("approve", [True, ("create_issue",), ()])
def test_approve_is_a_bool_or_a_list_of_tools(approve: bool | tuple[str, ...]) -> None:
    assert McpServer(url="https://h/mcp", approve=approve).approve == approve


@pytest.mark.parametrize(
    "fields",
    [{**GITHUB, **SEMGREP}, {"env": {"A": "b"}}],
    ids=["both", "neither"],
)
def test_a_server_needs_exactly_one_of_a_command_and_a_url(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as raised:
        McpServer.model_validate(fields)
    assert problems(raised.value) == ["a server has either a command or a url"]


def test_headers_with_a_command_are_refused() -> None:
    with pytest.raises(ValidationError) as raised:
        McpServer.model_validate({**GITHUB, "headers": {"Authorization": "x"}})
    assert problems(raised.value) == ["headers go with a url, not a command"]


def test_no_headers_with_a_command_are_no_headers() -> None:
    assert McpServer.model_validate({**GITHUB, "headers": {}}).headers == {}


@pytest.mark.parametrize("command", [[], [" ", "stdio"]])
def test_a_command_without_a_program_is_refused(command: list[str]) -> None:
    with pytest.raises(ValidationError, match="a command starts with its program"):
        McpServer.model_validate({"command": command})


@pytest.mark.parametrize("url", ["ftp://host/mcp", "127.0.0.1:3010/mcp", "http:///mcp"])
def test_a_url_that_isnt_http_with_a_host_is_refused(url: str) -> None:
    with pytest.raises(ValidationError, match="isn't an http:// or https:// URL"):
        McpServer(url=url)


@pytest.mark.parametrize(
    "url", ["http://example.com/mcp", "http://10.0.0.5:3010/mcp", "http://127.0.0.1.example/mcp"]
)
def test_plain_http_to_another_machine_is_refused(url: str) -> None:
    with pytest.raises(ValidationError) as raised:
        McpServer(url=url)
    assert problems(raised.value) == ["url must use https unless it's on this machine."]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:3010/mcp",
        "http://127.8.0.1/mcp",
        "http://localhost:3010/mcp",
        "http://LocalHost/mcp",
        "http://LOCALHOST/mcp",
        "http://[::1]:3010/mcp",
        "https://example.com/mcp",
        "https://10.0.0.5:3010/mcp",
    ],
)
def test_https_or_plain_http_on_this_machine_is_allowed(url: str) -> None:
    assert McpServer(url=url).url == url


@pytest.mark.parametrize("field", ["idle_minutes", "timeout_seconds"])
def test_waits_are_more_than_zero(field: str) -> None:
    with pytest.raises(ValidationError, match="greater than 0"):
        McpServer.model_validate({**SEMGREP, field: 0})


def test_a_server_refuses_fields_it_doesnt_have() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        McpServer.model_validate({**SEMGREP, "transport": "sse"})


def test_without_overrides_each_field_is_the_projects_or_the_default() -> None:
    servers = merged({"github": GITHUB})
    assert servers.tables == {"github": GITHUB}
    layers = servers.layers["github"]
    assert (layers["command"], layers["env"]) == (PROJECT, PROJECT)
    assert (layers["url"], layers["shared"], layers["approve"]) == (DEFAULT, DEFAULT, DEFAULT)


def test_the_users_command_replaces_the_projects() -> None:
    servers = merged({"github": GITHUB}, {"github": {"command": ["/opt/bin/github-mcp", "stdio"]}})
    assert servers.tables["github"]["command"] == ("/opt/bin/github-mcp", "stdio")
    assert servers.tables["github"]["env"] == GITHUB["env"]
    assert servers.layers["github"]["command"] == USER
    assert servers.layers["github"]["env"] == PROJECT


def test_the_users_url_replaces_how_the_server_is_reached() -> None:
    servers = merged({"github": GITHUB}, {"github": {"url": "http://127.0.0.1:9/mcp"}})
    assert servers.tables["github"] == {"env": GITHUB["env"], "url": "http://127.0.0.1:9/mcp"}
    assert servers.layers["github"]["command"] == servers.layers["github"]["url"] == USER


SEMGREP_WITH_HEADERS = {**SEMGREP, "headers": {"Authorization": "Bearer ${SEMGREP_TOKEN}"}}


def test_the_users_command_drops_the_projects_url_and_headers() -> None:
    servers = merged(
        {"semgrep": SEMGREP_WITH_HEADERS}, {"semgrep": {"command": ["semgrep", "mcp"]}}
    )
    assert servers.tables["semgrep"] == {"command": ("semgrep", "mcp")}
    layers = servers.layers["semgrep"]
    assert layers["command"] == layers["url"] == layers["headers"] == USER


def test_the_users_url_keeps_the_projects_headers() -> None:
    servers = merged({"semgrep": SEMGREP_WITH_HEADERS}, {"semgrep": {"url": "https://h/mcp"}})
    assert servers.tables["semgrep"] == {**SEMGREP_WITH_HEADERS, "url": "https://h/mcp"}
    assert servers.layers["semgrep"]["headers"] == PROJECT
    assert servers.layers["semgrep"]["url"] == USER


@pytest.mark.parametrize(
    ("given", "user"),
    [
        (GITHUB, {"headers": {"A": "1"}}),
        (SEMGREP, {"command": ["semgrep", "mcp"], "headers": {"A": "1"}}),
    ],
    ids=["the project's command", "the user's command"],
)
def test_the_users_headers_on_a_server_reached_by_a_command_are_its_fault(
    given: dict[str, Any], user: dict[str, Any]
) -> None:
    with pytest.raises(UserConfigError) as raised:
        merged({"github": GITHUB, "semgrep": given}, {"semgrep": user})
    assert str(raised.value) == "mcp.semgrep.headers: headers go with a url, not a command"


def test_the_users_headers_with_its_url_over_a_command_pass() -> None:
    user = {"github": {"url": "https://h/mcp", "headers": {"A": "1"}}}
    servers = merged({"github": GITHUB}, user)
    assert servers.tables["github"] == {"env": GITHUB["env"], **user["github"]}


def test_the_users_empty_headers_on_a_server_reached_by_a_command_pass() -> None:
    servers = merged({"github": GITHUB}, {"github": {"headers": {}}})
    assert servers.tables["github"] == {**GITHUB, "headers": {}}


def test_a_projects_headers_with_a_command_are_left_for_validation() -> None:
    given = {**GITHUB, "headers": {"A": "1"}}
    assert merged({"github": given}).tables == {"github": given}


def test_the_users_env_and_headers_replace_the_projects_whole() -> None:
    given = {"semgrep": {**SEMGREP, "headers": {"A": "1", "B": "2"}, "env": {"X": "1"}}}
    servers = merged(given, {"semgrep": {"headers": {"A": "$A"}, "env": {}}})
    assert servers.tables["semgrep"] == {**SEMGREP, "headers": {"A": "$A"}, "env": {}}
    assert servers.layers["semgrep"]["url"] == PROJECT


def test_a_server_the_user_config_leaves_alone_is_the_projects() -> None:
    servers = merged({"github": GITHUB, "semgrep": SEMGREP}, {"github": {"env": {}}})
    assert servers.tables["semgrep"] == SEMGREP


def test_overriding_a_server_the_project_doesnt_declare_is_the_user_configs_fault() -> None:
    with pytest.raises(UserConfigError) as raised:
        merged({"github": GITHUB}, {"other": {"command": ["other-mcp"]}})
    assert str(raised.value) == (
        "mcp.other: the user config can't add servers; declare it in .orbit/config.toml."
    )


def test_a_field_the_user_config_cant_override_belongs_in_the_project() -> None:
    with pytest.raises(UserConfigError) as raised:
        merged({"github": GITHUB}, {"github": {"shared": False, "approve": True}})
    belongs = (
        "belongs in the project's .orbit/config.toml; the user config sets only a server's"
        " command, url, env and headers"
    )
    assert str(raised.value).splitlines() == [
        f"mcp.github.shared: {belongs}",
        f"mcp.github.approve: {belongs}",
    ]


@pytest.mark.parametrize(
    ("user", "message"),
    [
        ({"github": {**GITHUB, **SEMGREP}}, "mcp.github: a server has either a command or a url"),
        ({"github": {"command": "github-mcp"}}, "mcp.github.command: Input should be a valid"),
        ({"github": {"url": "ftp://h"}}, "mcp.github.url: Value error, ftp://h isn't"),
        (
            {"github": {"url": "http://example.com/mcp"}},
            "mcp.github: url must use https unless it's on this machine.",
        ),
        ({"github": "github-mcp"}, "mcp.github: Input should be a valid dictionary"),
        (["github"], "mcp: Input should be a valid dictionary"),
    ],
)
def test_an_invalid_override_is_the_user_configs_fault(user: object, message: str) -> None:
    with pytest.raises(UserConfigError) as raised:
        merged({"github": GITHUB}, user)
    assert str(raised.value).startswith(message)


def test_a_projects_servers_that_arent_a_table_are_left_for_validation() -> None:
    assert merged(["github"]) == MergedServers(["github"], {})


def test_a_projects_server_that_isnt_a_table_is_left_for_validation() -> None:
    servers = merged({"github": "github-mcp-server"}, {"github": {"env": {}}})
    assert servers.tables == {"github": "github-mcp-server"}
    assert servers.layers == {"github": {}}


SERVER_NAME_RULE = (
    "a server's name is a plain name of at most 64 characters: letters, digits, - and _,"
    " without __ and not ending in _"
)


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("a__b", SERVER_NAME_RULE),
        ("git.hub", SERVER_NAME_RULE),
        ("git_", SERVER_NAME_RULE),
        ("g" * 65, SERVER_NAME_RULE),
        ("get_task", "get_task is one of orbit's tools; give the server another name"),
    ],
)
def test_a_server_name_is_plain_without_a_double_underscore_or_an_orbit_tools(
    name: str, message: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        load_config({"mcp": {name: SEMGREP}}, {})
    assert str(raised.value) == f"mcp.{name}: {message}"


def test_a_server_name_of_64_characters_ending_in_a_letter_is_kept() -> None:
    name = "g_" * 31 + "it"
    assert set(load_config({"mcp": {name: SEMGREP}}, {}).mcp) == {name}


@pytest.mark.parametrize("tool", ORBIT_TOOLS)
def test_no_orbit_tool_names_a_server(tool: str) -> None:
    with pytest.raises(ConfigError, match="is one of orbit's tools"):
        load_config({"mcp": {tool: SEMGREP}}, {})


def test_roles_naming_declared_servers_pass() -> None:
    roles = {"coder": role("semgrep", {"server": "github", "tools": ["get_issue"]})}
    check_role_servers(SERVERS, roles)


def test_a_role_naming_an_undeclared_server_is_refused_naming_the_role() -> None:
    with pytest.raises(ConfigError) as raised:
        check_role_servers(SERVERS, {"coder": role("nope"), "reviewer": role("semgrep")})
    assert str(raised.value) == (
        "roles.coder.tools.mcp: nope isn't a declared MCP server; the declared ones are github,"
        " semgrep."
    )


def test_a_role_naming_a_server_where_none_is_declared_says_where_to_declare_it() -> None:
    with pytest.raises(ConfigError) as raised:
        check_role_servers({}, {"coder": role({"server": "github"})})
    assert str(raised.value) == (
        "roles.coder.tools.mcp: github isn't a declared MCP server; declare it in an"
        " [mcp.<name>] table of .orbit/config.toml."
    )


def test_a_personal_role_naming_an_undeclared_server_is_the_user_configs_fault() -> None:
    with pytest.raises(UserConfigError, match=r"^roles\.helper\.tools\.mcp: nope isn't"):
        check_role_servers(SERVERS, {"helper": role("nope")}, users={"helper"})


def test_the_projects_undeclared_servers_are_refused_ahead_of_the_users() -> None:
    roles = {"helper": role("nope"), "coder": role("other")}
    with pytest.raises(ConfigError) as raised:
        check_role_servers(SERVERS, roles, users={"helper"})
    assert not isinstance(raised.value, UserConfigError)
    assert str(raised.value).startswith("roles.coder.tools.mcp: other isn't")


def approving(approve: object) -> dict[str, McpServer]:
    return {**SERVERS, "github": McpServer.model_validate({**GITHUB, "approve": approve})}


def test_approving_a_tool_no_role_allowing_the_server_lists_is_refused() -> None:
    roles = {"coder": role({"server": "github", "tools": ["get_issue"]})}
    with pytest.raises(ConfigError) as raised:
        check_role_servers(approving(["create_issue"]), roles)
    assert str(raised.value) == (
        "mcp.github.approve: create_issue isn't a tool any role allowing github lists; they list"
        " get_issue."
    )


def test_approving_a_tool_one_of_the_roles_allowing_the_server_lists_passes() -> None:
    roles = {
        "coder": role({"server": "github", "tools": ["get_issue"]}),
        "planner": role({"server": "github", "tools": ["get_issue", "create_issue"]}),
    }
    check_role_servers(approving(["create_issue", "get_issue"]), roles)


@pytest.mark.parametrize(
    ("approve", "roles"),
    [
        (
            ["create_issue"],
            {"coder": role({"server": "github", "tools": ["x"]}), "p": role("github")},
        ),
        (["create_issue"], {"coder": role("semgrep")}),
        (True, {"coder": role({"server": "github", "tools": ["get_issue"]})}),
    ],
    ids=["a role allows all its tools", "no role allows it", "every call"],
)
def test_approving_tools_any_role_might_call_passes(
    approve: object, roles: dict[str, Role]
) -> None:
    check_role_servers(approving(approve), roles)
