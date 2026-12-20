"""The variables a contained run gets so its traffic goes through the gateway's proxy: the proxy,
named by the gateway's MCP URL, ``NO_PROXY`` its MCP host, and in ``mirrors-only`` the
``mirror_env`` naming the mirrors; and those keeping each runtime quiet, so it asks no host
beyond those it needs."""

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
"""The variables keeping each runtime, by its name, from asking hosts it doesn't need: none for
a runtime its config file keeps quiet, as Kiro's is."""

QUIET_SETTINGS: Mapping[str, Mapping[str, object]] = MappingProxyType(
    {KIRO: MappingProxyType({"telemetry.enabled": False, "app.disableAutoupdates": True})}
)
"""The settings keeping each runtime, by its name, from asking hosts it doesn't need, for a
runtime whose own settings file keeps it quiet: Kiro's turn its telemetry and auto-updates
off."""


LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")
"""The names a run reaches its own container by, which the proxy would refuse."""


def build_proxy_env(gateway_url: str) -> dict[str, str]:
    """The variables sending a run's traffic through the proxy of the gateway whose MCP URL is
    ``gateway_url``: ``HTTPS_PROXY`` and ``HTTP_PROXY`` naming it, on :data:`PROXY_PORT` of the
    URL's host, and ``NO_PROXY`` that host, so the run reaches orbit directly, and
    :data:`LOOPBACK_HOSTS`, so it reaches the servers it starts itself; each with its lower-case
    twin, which many tools read instead."""
    host = urlsplit(gateway_url).hostname
    assert host is not None  # The runtime's gateway URL always names its host.
    proxy = build_http_url(host, PROXY_PORT, "")
    named = {
        "HTTPS_PROXY": proxy,
        "HTTP_PROXY": proxy,
        "NO_PROXY": ",".join((host, *LOOPBACK_HOSTS)),
    }
    return {**named, **{name.lower(): value for name, value in named.items()}}


def choose_mirror_env(settings: HabitatSettings) -> dict[str, str]:
    """The variables naming the mirrors that runs and builds get as ``settings`` say: their
    ``mirror_env`` in ``mirrors-only``, none in any other mode."""
    return dict(settings.mirror_env) if settings.network == "mirrors-only" else {}


def build_run_env(gateway_url: str, settings: HabitatSettings) -> dict[str, str]:
    """The variables every contained run and build gets beside its own, with the gateway at
    ``gateway_url`` and the habitat ``settings``: the mirrors' as :func:`choose_mirror_env`
    says, then the proxy's, as :func:`build_proxy_env` says, which no mirror's overrides."""
    return {**choose_mirror_env(settings), **build_proxy_env(gateway_url)}


def build_turn_env(run_env: Mapping[str, str], runtime: str) -> dict[str, str]:
    """The variables a turn on ``runtime`` gets in its container: ``run_env``, and those keeping
    that runtime quiet, as :data:`QUIET_ENV` says."""
    return {**run_env, **QUIET_ENV.get(runtime, {})}


def word_gateway_failure(error: str) -> str:
    """Why the gateway wasn't told what runs may reach, as the runtime's ``error`` says."""
    return f"Orbit couldn't tell the gateway what runs may reach: {error}"


def word_host_failure(error: str) -> str:
    """Why contained runs can't reach orbit, its MCP server not starting as ``error`` says."""
    return f"Contained runs can't reach orbit, as its MCP server didn't start: {error}"
