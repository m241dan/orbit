from collections.abc import Mapping
from types import MappingProxyType
from urllib.parse import urlsplit

from orbit.agent.domain.egress import build_http_url
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.runner_networks import PROXY_PORT
from orbit.agent.domain.runtimes import CLAUDE, KIRO

QUIET_ENV: Mapping[str, Mapping[str, str]] = {
    CLAUDE: {
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_TELEMETRY": "1",
    },
}

QUIET_SETTINGS: Mapping[str, Mapping[str, object]] = MappingProxyType(
    {KIRO: MappingProxyType({"telemetry.enabled": False, "app.disableAutoupdates": True})}
)


LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


def build_proxy_env(gateway_url: str) -> dict[str, str]:
    host = urlsplit(gateway_url).hostname
    assert host is not None
    proxy = build_http_url(host, PROXY_PORT, "")
    named = {
        "HTTPS_PROXY": proxy,
        "HTTP_PROXY": proxy,
        "NO_PROXY": ",".join((host, *LOOPBACK_HOSTS)),
    }
    return {**named, **{name.lower(): value for name, value in named.items()}}


def choose_mirror_env(settings: HabitatSettings) -> dict[str, str]:
    return dict(settings.mirror_env) if settings.network == "mirrors-only" else {}


def build_run_env(gateway_url: str, settings: HabitatSettings) -> dict[str, str]:
    return {**choose_mirror_env(settings), **build_proxy_env(gateway_url)}


def build_turn_env(run_env: Mapping[str, str], runtime: str) -> dict[str, str]:
    return {**run_env, **QUIET_ENV.get(runtime, {})}


def word_gateway_failure(error: str) -> str:
    return f"Orbit couldn't tell the gateway what runs may reach: {error}"


def word_host_failure(error: str) -> str:
    return f"Contained runs can't reach orbit, as its MCP server didn't start: {error}"
