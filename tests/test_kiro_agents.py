import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, get_args

import pytest

from orbit.agent.application.ports import LaunchPlan
from orbit.agent.application.tasks import make_id
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.mcp_servers import refuse_kiro_mcp_url
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.agent.external.kiro_agents import (
    KiroAgentFiles,
    ToolAddressRefused,
    build_kiro_acp_agent_config,
    build_kiro_home_files,
)
from orbit.protocol import Settings, WorkspaceLevel

URL = "http://127.0.0.1:4321/mcp"
GATEWAY_URL = "http://orbit-gateway-r1:8080/mcp"
NOW = datetime(2026, 10, 25, 12, tzinfo=UTC)
AGENT = Agent(id="agent-7", role="coder", task_id="7", token="secret")


def acp_config(
    level: WorkspaceLevel = "none",
    web: bool = False,
    tools: tuple[str, ...] = ("get_task", "complete_task"),
    model: str | None = None,
) -> dict[str, Any]:
    return launched_config(Settings(workspace_level=level, web=web, model=model), tools)


def plan_launch(settings: Settings, tools: tuple[str, ...]) -> LaunchPlan:
    return LaunchPlan(
        AGENT,
        GATEWAY_URL,
        "Go.",
        settings,
        ".",
        "Instructions.",
        tools,
        "workspace-1",
        process_tag=make_id(),
    )


def launched_config(settings: Settings, tools: tuple[str, ...]) -> dict[str, Any]:
    return build_kiro_acp_agent_config("The rules.", plan_launch(settings, tools), URL)


@pytest.mark.parametrize("url", [GATEWAY_URL, "ftp://127.0.0.1:4321/mcp"])
def test_a_config_is_refused_at_an_address_kiro_wouldnt_take_with_the_reason(url: str) -> None:
    with pytest.raises(ToolAddressRefused) as raised:
        build_kiro_acp_agent_config("The rules.", plan_launch(Settings(), ()), url)
    assert str(raised.value) == refuse_kiro_mcp_url(url)
    assert "secret" not in str(raised.value)


ORBIT_RULE = {
    "capability": "mcp",
    "match": ["orbit/get_task", "orbit/complete_task"],
    "effect": "allow",
}


def allow(capability: str) -> dict[str, str]:
    return {"capability": capability, "effect": "allow"}


def deny(capability: str) -> dict[str, str]:
    return {"capability": capability, "effect": "deny"}


def aged(path: Path, age: timedelta) -> Path:
    path.write_text("{}")
    modified = (NOW - age).timestamp()
    os.utime(path, (modified, modified))
    return path


@pytest.mark.parametrize("level", get_args(WorkspaceLevel))
def test_a_config_lists_exactly_the_orbit_tools_its_role_is_granted(level: WorkspaceLevel) -> None:
    tools = acp_config(level, True, ("complete_task", "get_task"))["tools"]
    assert [tool for tool in tools if tool.startswith("@orbit")] == [
        "@orbit/complete_task",
        "@orbit/get_task",
    ]


def test_the_agents_live_in_kiros_home_directory() -> None:
    assert KiroAgentFiles().agents_dir == Path.home() / ".kiro" / "agents"


def test_a_containers_home_files_turn_off_kiros_telemetry_and_updates() -> None:
    home_files = build_kiro_home_files("orbit-agent-7", acp_config())

    assert json.loads(home_files[".kiro/settings/cli.json"]) == {
        "telemetry.enabled": False,
        "app.disableAutoupdates": True,
    }


def test_sweeping_removes_orbits_configs_older_than_a_day(tmp_path: Path) -> None:
    aged(tmp_path / "orbit-agent-7-0123456789abcdef.json", timedelta(days=2))
    KiroAgentFiles(tmp_path).sweep(NOW)
    assert list(tmp_path.iterdir()) == []


def test_sweeping_keeps_recent_configs_and_others(tmp_path: Path) -> None:
    kept = {
        aged(tmp_path / "orbit-new.json", timedelta(hours=1)),
        aged(tmp_path / "mine.json", timedelta(days=2)),
        aged(tmp_path / "orbit-notes.txt", timedelta(days=2)),
    }
    KiroAgentFiles(tmp_path).sweep(NOW)
    assert set(tmp_path.iterdir()) == kept


def test_sweeping_skips_a_config_gone_before_it_is_looked_at(tmp_path: Path) -> None:
    (tmp_path / "orbit-gone.json").symlink_to(tmp_path / "nowhere")
    aged(tmp_path / "orbit-agent-7-0123456789abcdef.json", timedelta(days=2))
    KiroAgentFiles(tmp_path).sweep(NOW)
    assert [path.name for path in tmp_path.iterdir()] == ["orbit-gone.json"]


def test_sweeping_without_an_agents_directory_does_nothing(tmp_path: Path) -> None:
    KiroAgentFiles(tmp_path / "missing").sweep(NOW)
    assert list(tmp_path.iterdir()) == []


def test_a_v3_config_gives_only_the_roles_orbit_tools_at_no_level_without_web() -> None:
    assert acp_config("none") == {
        "prompt": "The rules.\n\nInstructions.",
        "mcpServers": {"orbit": {"url": URL, "headers": {"Authorization": "Bearer secret"}}},
        "includeMcpJson": False,
        "tools": ["@orbit/get_task", "@orbit/complete_task"],
        "permissions": {"rules": [ORBIT_RULE]},
    }


@pytest.mark.parametrize(
    ("level", "web", "selectors", "rules"),
    [
        ("read", False, ["read"], [allow("fs_read")]),
        ("write", False, ["read", "write"], [allow("fs_read"), allow("fs_write")]),
        (
            "shell",
            False,
            ["@builtin"],
            [allow("builtin"), deny("web_fetch"), deny("web_search")],
        ),
        ("shell", True, ["@builtin"], [allow("builtin")]),
        ("none", True, ["web"], [allow("web_fetch"), allow("web_search")]),
        (
            "read",
            True,
            ["read", "web"],
            [allow("fs_read"), allow("web_fetch"), allow("web_search")],
        ),
        (
            "write",
            True,
            ["read", "write", "web"],
            [allow("fs_read"), allow("fs_write"), allow("web_fetch"), allow("web_search")],
        ),
    ],
)
def test_a_v3_config_adds_the_selectors_and_rules_its_level_and_web_access_give(
    level: WorkspaceLevel, web: bool, selectors: list[str], rules: list[dict[str, str]]
) -> None:
    given = acp_config(level, web)
    assert given["tools"] == ["@orbit/get_task", "@orbit/complete_task", *selectors]
    assert given["permissions"] == {"rules": [ORBIT_RULE, *rules]}


@pytest.mark.parametrize(
    ("level", "web", "selectors", "rules"),
    [
        ("none", True, ["web"], [allow("web_search"), deny("web_fetch")]),
        ("read", True, ["read", "web"], [allow("fs_read"), allow("web_search"), deny("web_fetch")]),
        ("read", False, ["read"], [allow("fs_read")]),
        ("shell", True, ["@builtin"], [allow("builtin"), deny("web_fetch")]),
        ("shell", False, ["@builtin"], [allow("builtin"), deny("web_fetch"), deny("web_search")]),
    ],
)
def test_a_v3_config_granted_fetch_page_never_allows_web_fetch(
    level: WorkspaceLevel, web: bool, selectors: list[str], rules: list[dict[str, str]]
) -> None:
    given = acp_config(level, web, tools=("get_task", "fetch_page"))
    fetch_rule = {"capability": "mcp", "match": ["orbit/get_task", "orbit/fetch_page"]}
    assert given["tools"] == ["@orbit/get_task", "@orbit/fetch_page", *selectors]
    assert given["permissions"] == {"rules": [{**fetch_rule, "effect": "allow"}, *rules]}
    assert allow("web_fetch") not in given["permissions"]["rules"]


def test_a_habitat_builders_config_reads_and_writes_files_but_runs_nothing() -> None:
    builder = read_built_in_roles()["habitat-builder"]
    given = launched_config(builder.settings, builder.granted_tools)
    assert [tool for tool in given["tools"] if not tool.startswith("@orbit")] == [
        "read",
        "write",
        "web",
    ]
    capabilities = [rule["capability"] for rule in given["permissions"]["rules"]]
    assert capabilities == ["mcp", "fs_read", "fs_write", "web_search", "web_fetch"]
    assert allow("web_fetch") not in given["permissions"]["rules"]


def test_a_v3_config_without_granted_orbit_tools_has_no_mcp_rule() -> None:
    given = acp_config("read", tools=())
    assert given["tools"] == ["read"]
    assert given["permissions"] == {"rules": [allow("fs_read")]}


def test_a_v3_config_runs_on_the_settings_model() -> None:
    assert acp_config(model="claude-sonnet-4.5")["model"] == "claude-sonnet-4.5"


def test_a_v3_config_without_a_model_leaves_kiro_to_choose() -> None:
    assert "model" not in acp_config()
