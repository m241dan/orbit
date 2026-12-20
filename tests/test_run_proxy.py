"""The variables sending a contained run's traffic through the gateway's proxy, naming the
mirrors in ``mirrors-only``, and keeping each runtime quiet."""

import pytest

from orbit.agent.domain.habitat_settings import HabitatSettings, NetworkMode
from orbit.agent.domain.run_proxy import (
    QUIET_SETTINGS,
    build_proxy_env,
    build_run_env,
    build_turn_env,
    choose_mirror_env,
    word_gateway_failure,
    word_host_failure,
)
from orbit.agent.domain.runtimes import CLAUDE, KIRO

GATEWAY_URL = "http://orbit-gateway-r1:8080/mcp"
PROXY = "http://orbit-gateway-r1:3128"
MIRRORED = HabitatSettings(
    network="mirrors-only",
    mirror_hosts=("pypi.example.com",),
    mirror_env={"PIP_INDEX_URL": "https://pypi.example.com/simple"},
)


def test_the_proxy_is_the_gateways_host_on_the_proxy_port_and_no_proxy_its_mcp_host() -> None:
    assert build_proxy_env(GATEWAY_URL) == {
        "HTTPS_PROXY": PROXY,
        "HTTP_PROXY": PROXY,
        "NO_PROXY": "orbit-gateway-r1,localhost,127.0.0.1,::1",
        "https_proxy": PROXY,
        "http_proxy": PROXY,
        "no_proxy": "orbit-gateway-r1,localhost,127.0.0.1,::1",
    }


@pytest.mark.parametrize(
    ("network", "named"),
    [
        ("mirrors-only", {"PIP_INDEX_URL": "https://pypi.example.com/simple"}),
        ("allow-list", {}),
        ("open", {}),
    ],
)
def test_the_mirrors_are_named_only_in_mirrors_only(
    network: NetworkMode, named: dict[str, str]
) -> None:
    settings = MIRRORED.model_copy(update={"network": network})
    assert choose_mirror_env(settings) == named


def test_a_runs_variables_name_the_mirrors_and_the_proxy_which_no_mirror_overrides() -> None:
    settings = MIRRORED.model_copy(
        update={"mirror_env": {"PIP_INDEX_URL": "https://m/simple", "HTTPS_PROXY": "http://x"}}
    )

    env = build_run_env(GATEWAY_URL, settings)

    assert (env["PIP_INDEX_URL"], env["HTTPS_PROXY"]) == ("https://m/simple", PROXY)


def test_a_claude_turn_is_kept_quiet_beside_its_run_variables() -> None:
    assert build_turn_env({"HTTPS_PROXY": PROXY}, CLAUDE) == {
        "HTTPS_PROXY": PROXY,
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_TELEMETRY": "1",
    }


@pytest.mark.parametrize("runtime", [KIRO, "unknown"])
def test_a_turn_on_another_runtime_gets_only_its_run_variables(runtime: str) -> None:
    assert build_turn_env({"HTTPS_PROXY": PROXY}, runtime) == {"HTTPS_PROXY": PROXY}


def test_kiros_quiet_settings_turn_telemetry_and_auto_updates_off() -> None:
    assert QUIET_SETTINGS[KIRO] == {"telemetry.enabled": False, "app.disableAutoupdates": True}


def test_a_gateway_failure_says_runs_reach_was_not_told() -> None:
    assert word_gateway_failure("no --gateway-image") == (
        "Orbit couldn't tell the gateway what runs may reach: no --gateway-image"
    )


def test_a_host_failure_says_runs_cannot_reach_orbit() -> None:
    assert word_host_failure("[Errno 98] Address already in use") == (
        "Contained runs can't reach orbit, as its MCP server didn't start:"
        " [Errno 98] Address already in use"
    )
