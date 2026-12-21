"""The compose stack in ``deploy/``: orbit, the web app, nginx and the observability backend fit
together, reached only through nginx on loopback, the TUI joins orbit from inside its container,
and ``deploy/setup.sh`` makes what it needs, for podman, without putting a secret in the
repository."""

import json
import os
import re
import shutil
import socket
import stat
import subprocess
import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
import yaml

from orbit.agent.domain.habitat_settings import load_habitats
from orbit.agent.domain.remotes import RemoteSettings, load_remotes
from orbit.agent.domain.server import ServerSettings, load_server
from orbit.telemetry.metrics import DECISION_KEYS, TOOL_CALL_KEYS
from orbit.telemetry.otel import SEVERITIES
from orbit.telemetry.settings import load_telemetry
from orbit.tracing import AttributeKey
from tests.claude_login import CLAUDE_RUN

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
OBSERVABILITY = DEPLOY / "observability"
COMPOSE_TEXT = (DEPLOY / "compose.yaml").read_text()
COMPOSE: dict[str, Any] = yaml.safe_load(COMPOSE_TEXT)
SERVICES: dict[str, Any] = COMPOSE["services"]
CONFIG_EXAMPLE: dict[str, Any] = tomllib.loads((DEPLOY / "config.example.toml").read_text())
ENV_EXAMPLE = (DEPLOY / ".env.example").read_text()
COLLECTOR: dict[str, Any] = yaml.safe_load((OBSERVABILITY / "otel-collector.yaml").read_text())
TEMPO: dict[str, Any] = yaml.safe_load((OBSERVABILITY / "tempo.yaml").read_text())
LOKI: dict[str, Any] = yaml.safe_load((OBSERVABILITY / "loki.yaml").read_text())
PROMETHEUS: dict[str, Any] = yaml.safe_load((OBSERVABILITY / "prometheus.yml").read_text())
GRAFANA = OBSERVABILITY / "grafana"
DATASOURCES: dict[str, Any] = yaml.safe_load(
    (GRAFANA / "provisioning" / "datasources" / "datasources.yaml").read_text()
)
DASHBOARD_PROVIDERS: dict[str, Any] = yaml.safe_load(
    (GRAFANA / "provisioning" / "dashboards" / "dashboards.yaml").read_text()
)
DASHBOARDS = sorted((GRAFANA / "dashboards").glob("*.json"))
NGINX_TEMPLATE = DEPLOY / "nginx" / "nginx.conf.template"
NGINX = NGINX_TEMPLATE.read_text()
NETWORKS: dict[str, Any] = COMPOSE["networks"]
SETUP = DEPLOY / "setup.sh"
README = (ROOT / "README.md").read_text()
GITIGNORE = (ROOT / ".gitignore").read_text().splitlines()
CONTAINERIGNORE = (ROOT / ".containerignore").read_text().splitlines()

OBSERVABILITY_SERVICES = {"otel-collector", "tempo", "loki", "prometheus", "grafana"}
STORES = ["tempo", "loki", "prometheus", "grafana"]
WEB_PORT = 8433
PULLED = sorted((OBSERVABILITY_SERVICES - {"otel-collector"}) | {"nginx"})
"""The images pulled at a pinned release: the collector's is Chainguard's latest (see
tests/test_deploy.py)."""
PINNED = re.compile(r"^docker\.io/[\w./-]+:v?\d+\.\d+\.\d+(?:-[a-z]+)?$")
BRACES = {"{": 1, "}": -1}
VARIABLE = re.compile(r"\$\{(?P<name>[A-Z_][A-Z0-9_]*)")


PUBLISHED = re.compile(
    r"^(?:(?P<bind>\$\{[^}]+\}|[^:$]+):)?(?P<host>\$\{[^}]+\}|\d+):(?P<container>\d+)$"
)


def published_part(published: str, part: str) -> str:
    """The ``part`` (``bind``, ``host`` or ``container``) of a compose ``ports`` entry, as written;
    empty for a bind address it leaves out."""
    found = PUBLISHED.match(published)
    assert found, published
    return found[part] or ""


def container_port(published: str) -> int:
    """The container port a compose ``ports`` entry publishes."""
    return int(published_part(published, "container"))


def bind_address(published: str) -> str:
    """The host address a compose ``ports`` entry binds, as written."""
    return published_part(published, "bind")


SHORT_VOLUME = re.compile(r"^(?P<source>\$\{[^}]*\}|[^:]+):(?P<target>\$\{[^}]*\}|[^:]+)")


def mount_targets(service: Mapping[str, Any]) -> dict[str, str]:
    """The source of each short-syntax volume of ``service``, by its target in the container; a
    ``${...}`` source or target is one piece, colons and all."""
    found = [
        SHORT_VOLUME.match(entry) for entry in service.get("volumes", []) if isinstance(entry, str)
    ]
    return {match["target"]: match["source"] for match in found if match}


def host_port(url: str) -> tuple[str, int]:
    """The host and port ``url`` names, written with or without a scheme."""
    parts = urlsplit(url if "://" in url else f"//{url}")
    assert parts.hostname is not None and parts.port is not None, url
    return parts.hostname, parts.port


def listen_port(endpoint: str) -> int:
    """The port a ``host:port`` listening endpoint takes."""
    return int(endpoint.rsplit(":", 1)[1])


def collector_exporter(pipeline: str) -> dict[str, Any]:
    """The one OTLP exporter the collector's ``pipeline`` sends to, with its settings, beside any
    archive it also writes."""
    names = [
        name
        for name in COLLECTOR["service"]["pipelines"][pipeline]["exporters"]
        if name.startswith("otlp")
    ]
    assert len(names) == 1, names
    exporter: dict[str, Any] = COLLECTOR["exporters"][names[0]]
    return exporter


def panels(dashboard: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    """Every panel of ``dashboard``, those inside rows included."""
    for panel in dashboard.get("panels", []):
        yield panel
        yield from panel.get("panels", [])


def datasource_uids(dashboard: Mapping[str, Any]) -> set[str]:
    """The uids of the data sources ``dashboard``'s panels and their queries name."""
    return {
        source["uid"]
        for panel in panels(dashboard)
        for source in [panel.get("datasource"), *map(target_source, panel.get("targets", []))]
        if isinstance(source, dict)
    }


def target_source(target: Mapping[str, Any]) -> object:
    """The data source a panel's query names, if any."""
    return target.get("datasource")


def compose_variables(text: str) -> set[str]:
    """The variables ``text`` interpolates, leaving out commented lines."""
    lines = (line for line in text.splitlines() if not line.lstrip().startswith("#"))
    return {found["name"] for line in lines for found in VARIABLE.finditer(line)}


def env_keys(text: str) -> set[str]:
    """The keys an env file ``text`` names, set or commented out as ``# KEY=``."""
    return set(re.findall(r"^#? ?([A-Z_][A-Z0-9_]*)=", text, re.M))


def set_keys(text: str) -> dict[str, str]:
    """The keys an env file ``text`` sets, uncommented, with their values."""
    return dict(re.findall(r"^([A-Z_][A-Z0-9_]*)=(.*)$", text, re.M))


def uncommented(config: str) -> str:
    """The nginx ``config`` without its comments."""
    return re.sub(r"#.*", "", config)


def blocks(config: str, name: str) -> list[str]:
    """The bodies of the ``name { ... }`` blocks in the nginx ``config``, outermost first, each
    up to its own closing brace."""
    text = uncommented(config)
    starts = [found.end() for found in re.finditer(rf"(?<![\w$]){name}\s*\{{", text)]
    return [text[start : closing_brace(text, start)] for start in starts]


def closing_brace(text: str, start: int) -> int:
    """The index of the brace closing the block whose body begins at ``start`` in ``text``."""
    depths = accumulate((BRACES.get(char, 0) for char in text[start:]), initial=1)
    found = next((start + index - 1 for index, depth in enumerate(depths) if depth == 0), None)
    assert found is not None, f"no closing brace for the block at {start}"
    return found


def block(config: str, name: str) -> str:
    """The body of the one ``name { ... }`` block in the nginx ``config``."""
    [body] = blocks(config, name)
    return body


def upstreams(context: str) -> dict[int, str]:
    """The address each ``server`` in the nginx ``context`` sends to, by the port it listens on."""
    return dict(map(server_upstream, blocks(context, "server")))


def server_upstream(server: str) -> tuple[int, str]:
    """The one port the nginx ``server`` listens on, and the one address it sets ``$upstream``
    to, which its ``proxy_pass`` names."""
    [port] = re.findall(r"(?:^|[;{])\s*listen\s+(\d+);", server, re.M)
    [target] = re.findall(r"(?:^|[;{])\s*set\s+\$upstream\s+(\S+);", server, re.M)
    return int(port), target


def proxy_passes(config: str) -> list[str]:
    """What each ``proxy_pass`` in the nginx ``config`` sends to, as written."""
    return re.findall(r"^\s*proxy_pass\s+(\S+);", uncommented(config), re.M)


def networks(name: str) -> set[str]:
    """The networks the service ``name`` joins."""
    return set(SERVICES[name].get("networks", []))


def environment(name: str) -> dict[str, str]:
    """The environment the service ``name`` sets in compose itself, leaving out env files."""
    return dict(SERVICES[name].get("environment", {}))


def test_compose_runs_orbit_nginx_and_the_observability_stack() -> None:
    assert set(SERVICES) == {"orbit", "orbit-web", "runner", "nginx"} | OBSERVABILITY_SERVICES


@pytest.mark.parametrize("name", PULLED)
def test_each_pulled_image_is_pinned_to_a_release_on_its_registry(name: str) -> None:
    assert PINNED.match(SERVICES[name]["image"])


@pytest.mark.parametrize(
    "image", ["prom/prometheus:v3.15.1", "docker.io/grafana/grafana:latest", "docker.io/x:1.2"]
)
def test_a_short_name_or_an_unpinned_image_is_caught(image: str) -> None:
    assert not PINNED.match(image)


def test_each_store_runs_as_its_images_own_user() -> None:
    stores = [SERVICES[name] for name in ("tempo", "loki", "prometheus", "grafana")]
    assert not [store for store in stores if "user" in store or "entrypoint" in store]


def test_only_nginx_publishes_ports() -> None:
    assert {name for name, service in SERVICES.items() if "ports" in service} == {"nginx"}


def test_every_port_nginx_publishes_listens_on_the_hosts_loopback_alone() -> None:
    assert {bind_address(entry) for entry in SERVICES["nginx"]["ports"]} == {"127.0.0.1"}


def test_nginx_publishes_orbits_port_grafana_otlp_over_http_and_the_web_app() -> None:
    published = {container_port(entry) for entry in SERVICES["nginx"]["ports"]}
    assert published == {ServerSettings().port, 3000, 4318, WEB_PORT}


def test_nginx_publishes_the_web_app_on_the_port_the_env_names_8433_by_default() -> None:
    assert "127.0.0.1:${ORBIT_WEB_PORT:-8433}:8433" in SERVICES["nginx"]["ports"]
    assert "ORBIT_WEB_PORT" in env_keys(ENV_EXAMPLE)
    assert "ORBIT_WEB_PORT" not in set_keys(ENV_EXAMPLE)


@pytest.mark.parametrize(
    ("published", "parts"),
    [
        ("7433:7433", ("", "7433", "7433")),
        ("${OTLP_BIND:-127.0.0.1}:4317:4317", ("${OTLP_BIND:-127.0.0.1}", "4317", "4317")),
        ("127.0.0.1:${PORT:-3000}:3000", ("127.0.0.1", "${PORT:-3000}", "3000")),
    ],
)
def test_a_published_port_reads_as_its_bind_host_port_and_container_port(
    published: str, parts: tuple[str, str, str]
) -> None:
    assert tuple(published_part(published, part) for part in ("bind", "host", "container")) == parts


def test_every_network_but_the_edge_is_internal() -> None:
    assert {name for name, network in NETWORKS.items() if not network.get("internal")} == {"edge"}


def test_only_nginx_orbit_and_its_runner_have_a_way_out() -> None:
    assert {name for name in SERVICES if "edge" in networks(name)} == {"nginx", "orbit", "runner"}


def test_every_service_names_its_networks_so_none_joins_the_default_one() -> None:
    assert not [name for name in SERVICES if not networks(name)]
    assert set().union(*map(networks, SERVICES)) == set(NETWORKS)


@pytest.mark.parametrize("store", STORES)
def test_orbit_and_its_agents_share_no_network_with_a_store(store: str) -> None:
    assert not networks("orbit") & networks(store)


@pytest.mark.parametrize(
    ("client", "server"),
    [
        ("nginx", "orbit"),
        ("nginx", "grafana"),
        ("nginx", "otel-collector"),
        ("nginx", "orbit-web"),
        ("orbit-web", "orbit"),
        ("orbit", "otel-collector"),
        ("otel-collector", "tempo"),
        ("otel-collector", "loki"),
        ("otel-collector", "prometheus"),
        ("tempo", "prometheus"),
        ("prometheus", "otel-collector"),
        ("prometheus", "loki"),
        ("grafana", "prometheus"),
        ("grafana", "tempo"),
        ("grafana", "loki"),
    ],
)
def test_each_service_shares_a_network_with_each_it_reaches(client: str, server: str) -> None:
    assert networks(client) & networks(server)


def test_podman_compose_runs_each_service_in_a_container_of_its_own_rather_than_a_pod() -> None:
    assert COMPOSE["x-podman"] == {"in_pod": False}


def test_nginx_renders_its_whole_config_from_the_template_compose_mounts() -> None:
    assert mount_targets(SERVICES["nginx"]) == {
        "/etc/nginx/templates/nginx.conf.template": "./nginx/nginx.conf.template"
    }
    assert (
        "./nginx/nginx.conf.template:/etc/nginx/templates/nginx.conf.template:ro"
        in (SERVICES["nginx"]["volumes"])
    )
    assert environment("nginx") == {
        "NGINX_ENTRYPOINT_LOCAL_RESOLVERS": "1",
        "NGINX_ENVSUBST_OUTPUT_DIR": "/etc/nginx",
        "NGINX_ENVSUBST_FILTER": "^NGINX_",
    }


def test_nginx_runs_as_its_images_own_unprivileged_user() -> None:
    assert "/nginxinc/nginx-unprivileged:" in SERVICES["nginx"]["image"]
    assert "user" not in SERVICES["nginx"]


def test_nginx_listens_on_each_port_compose_publishes_and_no_other() -> None:
    listening = set(upstreams(block(NGINX, "stream"))) | set(upstreams(block(NGINX, "http")))
    assert listening == {container_port(entry) for entry in SERVICES["nginx"]["ports"]}


def test_nginx_passes_orbits_port_through_to_orbit_with_its_tls_untouched() -> None:
    port = ServerSettings().port
    assert upstreams(block(NGINX, "stream")) == {port: f"orbit:{port}"}
    assert not re.search(r"\bssl", uncommented(NGINX))


def test_nginx_sends_grafana_and_otlp_over_http_to_their_services() -> None:
    receiver = COLLECTOR["receivers"]["otlp"]["protocols"]["http"]["endpoint"]
    assert upstreams(block(NGINX, "http")) == {
        3000: "http://grafana:3000",
        4318: f"http://otel-collector:{listen_port(receiver)}",
        WEB_PORT: f"http://orbit-web:{WEB_PORT}",
    }


@pytest.mark.parametrize("context", ["stream", "http"])
def test_nginx_looks_each_service_up_as_it_connects_so_a_new_container_is_found(
    context: str,
) -> None:
    assert re.search(r"^\s*resolver \$\{NGINX_LOCAL_RESOLVERS\} ", block(NGINX, context), re.M)


def test_every_proxy_pass_names_a_variable_so_nginx_resolves_it_afresh() -> None:
    assert proxy_passes(NGINX)
    assert all(target.startswith("$") for target in proxy_passes(NGINX))


def test_nginx_hides_its_version() -> None:
    assert re.search(r"^\s*server_tokens off;", block(NGINX, "http"), re.M)


def test_nginx_upgrades_grafanas_live_websocket() -> None:
    [grafana] = [server for server in blocks(NGINX, "server") if "grafana" in server]
    assert "proxy_set_header Upgrade $http_upgrade;" in grafana


def web_server() -> str:
    """The body of nginx's ``server`` that sends to orbit-web."""
    [web] = [server for server in blocks(NGINX, "server") if "orbit-web" in server]
    return web


def test_nginx_keeps_the_browsers_host_for_the_web_app_which_answers_only_loopbacks() -> None:
    assert "proxy_set_header Host $http_host;" in block(web_server(), "location /")


def test_nginx_upgrades_the_web_apps_websocket_and_keeps_it_open() -> None:
    websocket = block(web_server(), "location /ws")
    for directive in (
        "proxy_pass $upstream;",
        "proxy_http_version 1.1;",
        "proxy_set_header Upgrade $http_upgrade;",
        "proxy_set_header Connection $connection_upgrade;",
        "proxy_set_header Host $http_host;",
        "proxy_read_timeout 1h;",
    ):
        assert directive in websocket


def test_the_nginx_template_says_how_to_tunnel_to_the_web_app() -> None:
    assert f"-L {WEB_PORT}:127.0.0.1:{WEB_PORT}" in NGINX


def test_the_web_app_is_built_from_the_containerfiles_web_stage() -> None:
    build = SERVICES["orbit-web"]["build"]
    assert (build["dockerfile"], build["target"]) == ("deploy/Containerfile", "web")
    assert set(build["args"]) == {"UID", "GID"}
    assert SERVICES["orbit-web"]["image"] == "orbit-web"
    assert SERVICES["orbit-web"]["user"] == SERVICES["orbit"]["user"]


def test_the_web_app_joins_orbit_by_its_name_with_the_ca_and_token_orbit_config_holds() -> None:
    command = SERVICES["orbit-web"]["command"]
    port = ServerSettings().port
    flags = dict(zip(command[::2], command[1::2], strict=True))
    assert flags == {
        "--connect": f"wss://orbit:{port}/",
        "--ca": "/home/orbit/.config/orbit/certs/ca.pem",
        "--token-file": "/home/orbit/.config/orbit/token",
    }


def test_the_web_app_mounts_only_the_ca_and_token_from_orbits_config_read_only() -> None:
    volumes = SERVICES["orbit-web"]["volumes"]
    assert volumes == [
        "./orbit-config/certs/ca.pem:/home/orbit/.config/orbit/certs/ca.pem:ro",
        "./orbit-config/token:/home/orbit/.config/orbit/token:ro",
    ]


def test_the_web_app_mounts_neither_orbits_config_directory_nor_its_certificates_whole() -> None:
    sources = set(mount_targets(SERVICES["orbit-web"]).values())
    whole = {"./orbit-config", "./orbit-config/", "./orbit-config/certs", "./orbit-config/certs/"}
    assert sources.isdisjoint(whole)


def test_the_web_app_is_on_the_control_network_alone_after_orbit() -> None:
    assert SERVICES["orbit-web"]["networks"] == ["control"]
    assert SERVICES["orbit-web"]["depends_on"] == ["orbit"]
    assert SERVICES["orbit-web"]["restart"] == "unless-stopped"


def test_the_web_apps_healthcheck_asks_healthz_with_orbits_isolated_python() -> None:
    [kind, command] = SERVICES["orbit-web"]["healthcheck"]["test"]
    assert kind == "CMD-SHELL"
    assert command.startswith("/opt/orbit/.venv/bin/python -I -c ")
    assert f"http://127.0.0.1:{WEB_PORT}/healthz" in command


def test_nginx_takes_only_otlp_paths_on_the_collectors_port() -> None:
    [collector] = [server for server in blocks(NGINX, "server") if "otel-collector" in server]
    assert re.findall(r"location\s+(\S+)", collector) == ["/v1/", "/"]
    assert "return 404;" in block(collector, "location /")


def test_a_block_reads_up_to_its_own_closing_brace_past_comments_and_inner_blocks() -> None:
    config = "http { # {\n server { listen 1; set $upstream x; } }\nstream { }\n"
    assert block(config, "http") == " \n server { listen 1; set $upstream x; } "
    assert upstreams(config) == {1: "x"}


def test_a_block_left_open_is_reported() -> None:
    with pytest.raises(AssertionError, match="no closing brace"):
        blocks("http { server {", "http")


def test_the_orbit_service_depends_on_the_runner_alone_which_setup_starts_first() -> None:
    assert SERVICES["orbit"]["depends_on"] == ["runner"]


def test_the_example_config_names_this_orbit_as_a_remote_the_tui_joins_inside_its_container() -> (
    None
):
    port = ServerSettings().port
    assert load_remotes(CONFIG_EXAMPLE) == {
        "local": RemoteSettings(
            url=f"wss://localhost:{port}/", ca="certs/ca.pem", token_file="token"
        )
    }


def test_the_orbit_service_runs_under_an_init_that_reaps_what_its_processes_leave_behind() -> None:
    # git's detached auto-maintenance, and what agents' shells start, end up on PID 1.
    assert SERVICES["orbit"]["init"] is True


def test_the_tui_in_the_orbit_container_draws_in_truecolor() -> None:
    assert environment("orbit") == {"TERM": "xterm-256color", "COLORTERM": "truecolor"}


def test_no_service_defaults_a_variable_it_names_in_its_own_environment() -> None:
    assert not [
        (name, key)
        for name in SERVICES
        for key, value in environment(name).items()
        if f"${{{key}" in str(value)
    ]


def test_the_local_remote_trusts_the_ca_the_server_names() -> None:
    assert load_remotes(CONFIG_EXAMPLE)["local"].ca == CONFIG_EXAMPLE["server"]["ca"]


def test_no_service_runs_only_in_a_profile_as_podman_compose_tears_the_stack_down_to_run_one() -> (
    None
):
    assert not [name for name, service in SERVICES.items() if "profiles" in service]


def test_the_example_config_is_one_orbit_accepts() -> None:
    server = load_server(CONFIG_EXAMPLE)
    telemetry = load_telemetry(CONFIG_EXAMPLE)
    assert (server.host, server.tls) == ("0.0.0.0", "tls")
    assert telemetry.exporter == "otlp"


def test_the_example_config_has_the_gateway_reach_orbit_on_every_address_in_the_container() -> None:
    habitats = load_habitats(CONFIG_EXAMPLE)
    assert habitats.mcp_listen == "0.0.0.0"


def test_the_example_config_names_the_certificates_orbit_certs_init_writes() -> None:
    server = CONFIG_EXAMPLE["server"]
    assert (server["cert"], server["key"], server["ca"]) == (
        "certs/server.pem",
        "certs/server-key.pem",
        "certs/ca.pem",
    )


def test_orbit_sends_telemetry_to_the_collectors_otlp_http_receiver() -> None:
    telemetry = load_telemetry(CONFIG_EXAMPLE)
    assert telemetry.endpoint is not None
    host, port = host_port(telemetry.endpoint)
    receiver = COLLECTOR["receivers"]["otlp"]["protocols"]["http"]["endpoint"]
    assert telemetry.protocol == "http/protobuf"
    assert (host, port) == ("otel-collector", listen_port(receiver))


@pytest.mark.parametrize(("protocol", "port"), [("grpc", 4317), ("http", 4318)])
def test_the_collector_receives_otlp_on_every_address(protocol: str, port: int) -> None:
    endpoint = COLLECTOR["receivers"]["otlp"]["protocols"][protocol]["endpoint"]
    assert endpoint == f"0.0.0.0:{port}"


def test_the_collector_sends_traces_to_tempos_otlp_receiver() -> None:
    exporter = collector_exporter("traces")
    receiver = TEMPO["distributor"]["receivers"]["otlp"]["protocols"]["grpc"]["endpoint"]
    assert host_port(exporter["endpoint"]) == ("tempo", listen_port(receiver))


def test_the_collector_sends_metrics_to_prometheus_otlp_receiver() -> None:
    assert collector_exporter("metrics")["endpoint"] == "http://prometheus:9090/api/v1/otlp"
    assert "--web.enable-otlp-receiver" in SERVICES["prometheus"]["command"]


def test_the_collector_sends_logs_to_lokis_otlp_endpoint() -> None:
    port = LOKI["server"]["http_listen_port"]
    assert collector_exporter("logs")["endpoint"] == f"http://loki:{port}/otlp"


def test_the_collector_turns_delta_metrics_cumulative_for_prometheus() -> None:
    processors = COLLECTOR["service"]["pipelines"]["metrics"]["processors"]
    assert "deltatocumulative" in processors


def test_every_component_a_collector_pipeline_names_is_configured() -> None:
    pipelines = COLLECTOR["service"]["pipelines"].values()
    for kind in ("receivers", "processors", "exporters"):
        named = {name for pipeline in pipelines for name in pipeline[kind]}
        assert named <= set(COLLECTOR[kind]), kind


def test_tempo_writes_its_span_metrics_to_prometheus() -> None:
    remote_write = TEMPO["metrics_generator"]["storage"]["remote_write"]
    assert [target["url"] for target in remote_write] == ["http://prometheus:9090/api/v1/write"]
    assert "--web.enable-remote-write-receiver" in SERVICES["prometheus"]["command"]


def test_prometheus_keeps_the_exemplars_metrics_carry() -> None:
    assert "--enable-feature=exemplar-storage" in SERVICES["prometheus"]["command"]


def test_grafana_opens_an_exemplars_trace_in_tempo() -> None:
    by_uid = {entry["uid"]: entry for entry in DATASOURCES["datasources"]}
    destinations = by_uid["prometheus"]["jsonData"]["exemplarTraceIdDestinations"]
    assert destinations == [{"name": "trace_id", "datasourceUid": by_uid["tempo"]["uid"]}]


def test_prometheus_labels_agents_metrics_with_orbits_resource_attributes() -> None:
    promoted = set(PROMETHEUS["otlp"]["promote_resource_attributes"])
    assert {"orbit.role", "orbit.workspace.id", "orbit.task.id"} <= promoted


def test_every_named_volume_orbit_mounts_is_declared() -> None:
    sources = set(mount_targets(SERVICES["orbit"]).values())
    named = {source for source in sources if not source.startswith((".", "/", "~", "$"))}
    assert {"orbit-state", "claude-login", "kiro-home", "kiro-login"} <= named
    assert named <= set(COMPOSE["volumes"])


def test_each_store_keeps_its_data_in_a_named_volume() -> None:
    volumes = set(COMPOSE["volumes"])
    assert mount_targets(SERVICES["tempo"])["/var/tempo"] in volumes
    assert mount_targets(SERVICES["loki"])["/loki"] in volumes
    assert mount_targets(SERVICES["prometheus"])["/prometheus"] in volumes
    assert mount_targets(SERVICES["grafana"])["/var/lib/grafana"] in volumes


@pytest.mark.parametrize(
    ("source", "url"),
    [
        ("prometheus", "http://prometheus:9090"),
        ("tempo", "http://tempo:3200"),
        ("loki", "http://loki:3100"),
    ],
)
def test_grafanas_data_sources_reach_each_store(source: str, url: str) -> None:
    by_uid = {entry["uid"]: entry for entry in DATASOURCES["datasources"]}
    assert by_uid[source]["url"] == url


def test_tempo_serves_grafana_on_the_port_its_data_source_names() -> None:
    assert TEMPO["server"]["http_listen_port"] == 3200


def test_grafana_loads_the_dashboards_from_where_compose_mounts_them() -> None:
    [provider] = DASHBOARD_PROVIDERS["providers"]
    mounted = mount_targets(SERVICES["grafana"])
    assert mounted[provider["options"]["path"]] == "./observability/grafana/dashboards"
    assert mounted["/etc/grafana/provisioning"] == "./observability/grafana/provisioning"


def test_there_is_a_dashboard() -> None:
    assert [path.name for path in DASHBOARDS] == ["orbit.json"]


@pytest.mark.parametrize("path", DASHBOARDS, ids=lambda path: path.name)
def test_each_dashboard_uses_only_provisioned_data_sources(path: Path) -> None:
    dashboard = json.loads(path.read_text())
    provisioned = {entry["uid"] for entry in DATASOURCES["datasources"]}
    assert datasource_uids(dashboard)
    assert datasource_uids(dashboard) <= provisioned


@pytest.mark.parametrize("path", DASHBOARDS, ids=lambda path: path.name)
def test_each_dashboards_panels_have_unique_ids(path: Path) -> None:
    ids = [panel["id"] for panel in panels(json.loads(path.read_text()))]
    assert len(ids) == len(set(ids))


def test_a_panel_inside_a_row_counts_among_the_dashboards_panels() -> None:
    dashboard = {"panels": [{"id": 1, "panels": [{"id": 2, "datasource": {"uid": "loki"}}]}]}
    assert [panel["id"] for panel in panels(dashboard)] == [1, 2]
    assert datasource_uids(dashboard) == {"loki"}


def row_panels(dashboard: Mapping[str, Any], title: str) -> dict[str, dict[str, Any]]:
    """The panels under ``dashboard``'s row titled ``title``, by their titles: those after it on
    the dashboard up to the next row."""
    top = dashboard["panels"]
    start = next(index for index, panel in enumerate(top) if panel["title"] == title) + 1
    following = list(enumerate(top))[start:]
    end = next((index for index, panel in following if panel["type"] == "row"), len(top))
    return {panel["title"]: panel for panel in top[start:end]}


def queries(panel: Mapping[str, Any]) -> list[str]:
    """The PromQL or LogQL queries ``panel``'s targets run."""
    return [target["expr"] for target in panel["targets"]]


ORBIT_DASHBOARD: dict[str, Any] = json.loads((GRAFANA / "dashboards" / "orbit.json").read_text())
AGENT_ANALYSIS = row_panels(ORBIT_DASHBOARD, "Agent analysis")


def test_the_panels_under_a_row_end_at_the_next_row() -> None:
    dashboard = {
        "panels": [
            {"type": "row", "title": "A"},
            {"type": "stat", "title": "a"},
            {"type": "row", "title": "B"},
            {"type": "stat", "title": "b"},
        ]
    }
    assert list(row_panels(dashboard, "A")) == ["a"]
    assert list(row_panels(dashboard, "B")) == ["b"]


def test_the_agent_analysis_row_holds_its_panels() -> None:
    assert list(AGENT_ANALYSIS) == [
        "Tool-call failure rate by tool, role and runtime",
        "Top 10 failing tools",
        "Tool-call duration by tool (p95)",
        "Decisions by kind",
        "Orbit warnings and errors",
    ]


def test_the_failure_rate_divides_failed_tool_calls_by_all_by_tool_role_and_runtime() -> None:
    [query] = queries(AGENT_ANALYSIS["Tool-call failure rate by tool, role and runtime"])
    by = "sum by (gen_ai_tool_name, orbit_role, orbit_runtime)"
    failed = f'{by} (increase(orbit_tool_calls_total{{orbit_tool_outcome="error"}}[$__range]))'
    assert query.startswith(f"({failed} or ")
    assert query.endswith(f") / {by} (increase(orbit_tool_calls_total[$__range]))")


def test_the_top_failing_tools_are_the_ten_with_most_errors() -> None:
    assert queries(AGENT_ANALYSIS["Top 10 failing tools"]) == [
        "topk(10, sum by (gen_ai_tool_name) "
        '(increase(orbit_tool_calls_total{orbit_tool_outcome="error"}[$__range])))'
    ]


def test_the_tool_call_duration_panel_shows_exemplars() -> None:
    panel = AGENT_ANALYSIS["Tool-call duration by tool (p95)"]
    assert queries(panel) == [
        "histogram_quantile(0.95, sum by (le, gen_ai_tool_name) "
        "(rate(orbit_tool_call_duration_seconds_bucket[$__rate_interval])))"
    ]
    assert [target["exemplar"] for target in panel["targets"]] == [True]


def test_the_decisions_panel_counts_decisions_by_command_and_decision() -> None:
    assert queries(AGENT_ANALYSIS["Decisions by kind"]) == [
        "sum by (orbit_command_type, orbit_decision) "
        "(increase(orbit_decisions_total[$__rate_interval]))"
    ]


def test_the_warnings_panel_shows_orbits_own_log_lines_from_loki() -> None:
    panel = AGENT_ANALYSIS["Orbit warnings and errors"]
    assert panel["datasource"]["uid"] == "loki"
    assert queries(panel) == [
        '{service_name="orbit"} | orbit_logger=~"orbit.*" | severity_text=~"WARN|ERROR"'
    ]


GROUPING_CLAUSE = re.compile(r"\b(?:by|without)\s*\(([^)]*)\)")
SELECTOR = re.compile(r"\{([^}]*)\}")
MATCHER = re.compile(r"(\w+)\s*(?:=~|!~|!=|=)\s*\"")
SEVERITY_REGEX = re.compile(r'severity_text=~"([^"]*)"')
LOGGER_MATCHER = re.compile(r'\| (\w+)=~"orbit\.\*"')
TOOL_CALL_PANELS = [
    "Tool-call failure rate by tool, role and runtime",
    "Top 10 failing tools",
    "Tool-call duration by tool (p95)",
]


def prometheus_labels(keys: tuple[str, ...]) -> set[str]:
    """The Prometheus label names of the attributes ``keys``: dots become underscores."""
    return {key.replace(".", "_") for key in keys}


def query_labels(query: str) -> set[str]:
    """The labels ``query``'s ``by (...)`` and ``without (...)`` clauses and label matchers name,
    leaving out ``le``, the histogram's own."""
    grouped = {
        label.strip()
        for clause in GROUPING_CLAUSE.findall(query)
        for label in clause.split(",")
        if label.strip()
    }
    matched = {label for selector in SELECTOR.findall(query) for label in MATCHER.findall(selector)}
    return (grouped | matched) - {"le"}


def test_a_querys_labels_come_from_its_grouping_clauses_and_matchers_without_le() -> None:
    query = 'sum by (le, a, b) (rate(m{c="x", d=~"y"}[5m])) / sum by(e) (m)'
    assert query_labels(query) == {"a", "b", "c", "d", "e"}


def test_a_querys_labels_include_its_without_clauses_with_or_without_a_space() -> None:
    query = "sum without (f) (m) / sum without(g) (m)"
    assert query_labels(query) == {"f", "g"}


@pytest.mark.parametrize("title", TOOL_CALL_PANELS)
def test_each_tool_call_panel_uses_only_labels_orbits_tool_call_metrics_carry(title: str) -> None:
    [query] = queries(AGENT_ANALYSIS[title])
    labels = query_labels(query)
    assert labels
    assert labels <= prometheus_labels(TOOL_CALL_KEYS)


def test_the_decisions_panel_uses_only_labels_orbits_decisions_carry() -> None:
    [query] = queries(AGENT_ANALYSIS["Decisions by kind"])
    assert query_labels(query) == prometheus_labels(DECISION_KEYS)


def test_the_warnings_panels_severities_are_those_orbit_writes_for_warnings_and_errors() -> None:
    [query] = queries(AGENT_ANALYSIS["Orbit warnings and errors"])
    [severities] = SEVERITY_REGEX.findall(query)
    assert severities.split("|") == [SEVERITIES["warn"].name, SEVERITIES["error"].name]


def test_the_warnings_panels_logger_label_is_the_attribute_orbits_log_lines_carry() -> None:
    [query] = queries(AGENT_ANALYSIS["Orbit warnings and errors"])
    assert LOGGER_MATCHER.findall(query) == [AttributeKey.LOGGER.replace(".", "_")]


def test_grafana_downloads_no_plugins_as_it_has_no_way_out() -> None:
    assert "edge" not in networks("grafana")
    assert environment("grafana")["GF_PLUGINS_PREINSTALL_DISABLED"] == "true"


def test_grafanas_admin_password_comes_from_a_file_of_its_own() -> None:
    grafana = SERVICES["grafana"]
    assert grafana["env_file"] == [{"path": "grafana.env", "required": True}]
    assert "GF_SECURITY_ADMIN_PASSWORD" not in grafana.get("environment", {})
    assert "PASSWORD" not in COMPOSE_TEXT.replace("GF_SECURITY_ADMIN_PASSWORD", "")


@pytest.mark.parametrize("entry", ["deploy/grafana.env", ".env"])
def test_the_files_setup_writes_secrets_to_are_kept_out_of_git(entry: str) -> None:
    assert entry in GITIGNORE


@pytest.mark.parametrize("entry", ["**/grafana.env", "**/.env"])
def test_the_files_setup_writes_secrets_to_are_kept_out_of_the_image(entry: str) -> None:
    assert entry in CONTAINERIGNORE


def test_every_variable_compose_reads_is_in_the_env_example() -> None:
    documented = env_keys(ENV_EXAMPLE)
    assert compose_variables(COMPOSE_TEXT) <= documented


def test_a_commented_variable_isnt_one_compose_reads() -> None:
    assert compose_variables("# ${HIDDEN}\nimage: ${SHOWN:-x}\n") == {"SHOWN"}


@pytest.mark.parametrize("key", ["ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"])
def test_the_env_example_leaves_each_credential_commented_out(key: str) -> None:
    assert key in env_keys(ENV_EXAMPLE)
    assert key not in set_keys(ENV_EXAMPLE)


def test_the_env_example_sets_no_password() -> None:
    assert not [key for key in set_keys(ENV_EXAMPLE) if "PASSWORD" in key or "TOKEN" in key]


def test_the_setup_script_is_executable() -> None:
    assert os.access(SETUP, os.X_OK)


def test_the_readme_says_how_to_run_the_stack() -> None:
    tui = (
        "orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem"
        " --token-file orbit-config/token"
    )
    for step in ("./setup.sh", "podman-compose up -d", tui):
        assert step in README
    assert "http://localhost:3000" in README


def test_the_readme_says_how_to_reach_the_stack_over_ssh() -> None:
    assert "ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000" in README


FAKE_COMPOSE = """#!/bin/sh
printf '%s %s\\n' "${0##*/}" "$*" >> "$COMPOSE_LOG"
case "$*" in
    *"$COMPOSE_FAIL"*) [ -n "$COMPOSE_FAIL" ] && exit 1 ;;
esac
exit 0
"""
CERTS_SERVER = "podman-compose run --rm --no-deps --entrypoint orbit orbit certs server"
KEEP_ORBIT = f"{CERTS_SERVER} --keep orbit"
TOKEN_ENSURE = "podman-compose run --rm --no-deps --entrypoint orbit orbit token ensure"
BUILD = "podman-compose build orbit runner"
START_RUNNER = "podman-compose up -d runner"
LOADED = ("orbit", "orbit-tools", "orbit-bootstrap")

FAKE_PODMAN = """#!/bin/sh
case "$*" in
    info*) printf '%s\\n' "$PODMAN_ROOTLESS" ; exit 0 ;;
    ps*)
        case " $* " in
            *" --filter label=io.podman.compose.project=$PODMAN_RUNNING "*)
                case " $* " in
                    *" --filter label=com.docker.compose.service=runner "*)
                        [ -n "$PODMAN_RUNNING" ] && printf '0123abcd\\n' ;;
                esac ;;
        esac
        exit 0 ;;
esac
printf '%s %s\\n' "${0##*/}" "$*" >> "$PODMAN_LOG"
case "$*" in
    *"$PODMAN_FAIL"*) [ -n "$PODMAN_FAIL" ] && exit 1 ;;
esac
exit 0
"""
"""podman, logging each command but ``info`` and ``ps`` and failing those holding
``PODMAN_FAIL``: ``info`` says whether it's rootless from ``PODMAN_ROOTLESS``, and ``ps`` lists a
container only when asked for the runner service of the compose project ``PODMAN_RUNNING``
names, by both labels."""

SETUP_TOOLS = (
    "tail",
    "dirname",
    "git",
    "sed",
    "id",
    "od",
    "tr",
    "mkdir",
    "chmod",
    "cp",
    "grep",
    "hostname",
    "bash",
)
"""The commands ``setup.sh`` runs besides compose and podman, linked into the sandbox so its
``PATH`` holds no real podman."""


@dataclass(frozen=True)
class SetupRun:
    """A run of ``setup.sh`` in a copy of ``deploy/``: its directory, exit status and output, and
    the podman-compose commands and the podman commands but ``podman info`` and ``podman ps`` it
    ran, one per line,
    each led by the tool's name."""

    deploy: Path
    status: int
    output: str
    compose: list[str]
    podman: list[str]


def install(sandbox: Path, name: str, script: str) -> None:
    """Put the stand-in ``script`` on the sandbox's ``PATH`` as ``name``."""
    path = sandbox / "bin" / name
    path.write_text(script)
    path.chmod(0o755)


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    """A copy of ``deploy/``'s setup files, a home with a git identity, the tools ``setup.sh``
    runs and stand-ins for podman-compose and rootless podman, alone on a ``PATH`` of their
    own."""
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    for name in (
        "setup.sh",
        "load-images.sh",
        "start-runner.sh",
        ".env.example",
        "config.example.toml",
    ):
        shutil.copy2(DEPLOY / name, deploy / name)
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("[user]\n\tname = Ada\n\temail = ada@example.com\n")
    (tmp_path / "bin").mkdir()
    for tool in SETUP_TOOLS:
        found = shutil.which(tool)
        assert found is not None, tool
        (tmp_path / "bin" / tool).symlink_to(found)
    install(tmp_path, "podman-compose", FAKE_COMPOSE)
    install(tmp_path, "podman", FAKE_PODMAN)
    (tmp_path / "rootless").write_text("true")
    (tmp_path / "running").write_text("")
    return tmp_path


def put_runner_up(sandbox: Path, project: str) -> None:
    """Have the sandbox's podman list a runner up in the compose project ``project``."""
    (sandbox / "running").write_text(project)


def logged_calls(log: Path) -> list[str]:
    """The commands a stand-in wrote to ``log``, one per line, none when it wrote none."""
    return log.read_text().splitlines() if log.exists() else []


def run_setup(
    sandbox: Path, *names: str, failing: str = "", podman_failing: str = "", project: str = ""
) -> SetupRun:
    """Run ``setup.sh`` in ``sandbox`` with ``names``, podman-compose failing the commands that
    hold ``failing`` and podman those that hold ``podman_failing``, when given, and
    ``COMPOSE_PROJECT_NAME`` set to ``project`` when given."""
    log = sandbox / "compose.log"
    log.unlink(missing_ok=True)
    podman_log = sandbox / "podman.log"
    podman_log.unlink(missing_ok=True)
    environment = {
        "HOME": str(sandbox / "home"),
        "PATH": str(sandbox / "bin"),
        "COMPOSE_LOG": str(log),
        "COMPOSE_FAIL": failing,
        "PODMAN_LOG": str(podman_log),
        "PODMAN_FAIL": podman_failing,
        **({"COMPOSE_PROJECT_NAME": project} if project else {}),
        "PODMAN_ROOTLESS": (sandbox / "rootless").read_text(),
        "PODMAN_RUNNING": (sandbox / "running").read_text(),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    bash = shutil.which("bash")
    assert bash is not None
    finished = subprocess.run(
        [bash, str(sandbox / "deploy" / "setup.sh"), *names],
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return SetupRun(
        sandbox / "deploy",
        finished.returncode,
        finished.stdout + finished.stderr,
        logged_calls(log),
        logged_calls(podman_log),
    )


def mode(path: Path) -> int:
    """The permission bits of ``path``."""
    return stat.S_IMODE(path.stat().st_mode)


def test_setup_writes_the_env_file_for_this_user_readable_by_them_alone(sandbox: Path) -> None:
    run = run_setup(sandbox)
    assert run.status == 0, run.output
    env = set_keys((run.deploy / ".env").read_text())
    assert (env["UID"], env["GID"]) == (str(os.getuid()), str(os.getgid()))
    assert mode(run.deploy / ".env") == 0o600


def test_setup_names_a_projects_folder_in_home_and_makes_it(sandbox: Path) -> None:
    run = run_setup(sandbox)
    projects = sandbox / "home" / "orbit-projects"
    assert set_keys((run.deploy / ".env").read_text())["ORBIT_PROJECTS"] == str(projects)
    assert projects.is_dir()
    assert mode(projects) == 0o700


def test_setup_adds_the_projects_folder_to_an_env_from_before_it(sandbox: Path) -> None:
    env = run_setup(sandbox).deploy / ".env"
    older = re.sub(r"^ORBIT_PROJECTS=.*\n", "", env.read_text(), flags=re.M)
    env.write_text(older)
    run = run_setup(sandbox)
    assert set_keys(env.read_text())["ORBIT_PROJECTS"] == str(sandbox / "home" / "orbit-projects")
    assert len(re.findall(r"^ORBIT_PROJECTS=", env.read_text(), re.M)) == 1
    assert "Set ORBIT_PROJECTS" in run.output


def test_setup_keeps_and_makes_the_projects_folder_env_names(sandbox: Path) -> None:
    env = run_setup(sandbox).deploy / ".env"
    elsewhere = sandbox / "elsewhere" / "projects"
    env.write_text(
        re.sub(r"^ORBIT_PROJECTS=.*$", f"ORBIT_PROJECTS={elsewhere}", env.read_text(), flags=re.M)
    )
    run = run_setup(sandbox)
    assert run.status == 0, run.output
    assert set_keys(env.read_text())["ORBIT_PROJECTS"] == str(elsewhere)
    assert elsewhere.is_dir()


def test_setup_stops_when_the_projects_folder_isnt_an_absolute_path(sandbox: Path) -> None:
    env = run_setup(sandbox).deploy / ".env"
    env.write_text(
        re.sub(r"^ORBIT_PROJECTS=.*$", "ORBIT_PROJECTS=projects", env.read_text(), flags=re.M)
    )
    run = run_setup(sandbox)
    assert run.status != 0
    assert "absolute" in run.output
    assert run.compose == []


def test_setup_says_to_clone_projects_into_the_folder_and_add_them_in_the_tui(
    sandbox: Path,
) -> None:
    run = run_setup(sandbox)
    assert f"git clone <url> {sandbox / 'home' / 'orbit-projects'}/" in run.output
    assert "Workspaces" in run.output


def test_setup_writes_a_random_grafana_password_readable_by_this_user_alone(sandbox: Path) -> None:
    run = run_setup(sandbox)
    password = set_keys((run.deploy / "grafana.env").read_text())["GF_SECURITY_ADMIN_PASSWORD"]
    assert re.fullmatch(r"[A-Za-z0-9]{24,}", password)
    assert mode(run.deploy / "grafana.env") == 0o600


def test_setup_makes_a_new_password_each_time_it_writes_one(sandbox: Path) -> None:
    grafana_env = run_setup(sandbox).deploy / "grafana.env"
    first = grafana_env.read_text()
    grafana_env.unlink()
    run_setup(sandbox)
    assert grafana_env.read_text() != first


def test_setup_writes_orbits_config_directory_from_the_example(sandbox: Path) -> None:
    run = run_setup(sandbox)
    config = run.deploy / "orbit-config"
    assert mode(config) == 0o700
    assert (config / "config.toml").read_text() == (run.deploy / "config.example.toml").read_text()
    assert mode(config / "config.toml") == 0o600


def test_setup_has_orbit_make_the_token_after_the_build_and_before_the_certificates(
    sandbox: Path,
) -> None:
    run = run_setup(sandbox)
    assert run.status == 0, run.output
    assert run.compose[:3] == [BUILD, START_RUNNER, TOKEN_ENSURE]
    assert " certs " in run.compose[3]


def test_setup_writes_no_token_itself(sandbox: Path) -> None:
    run = run_setup(sandbox)
    assert not (run.deploy / "orbit-config" / "token").exists()
    assert not re.search(r">>?\s*orbit-config/token", SETUP.read_text())


def test_setup_stops_when_podman_compose_made_the_token_a_directory(sandbox: Path) -> None:
    (sandbox / "deploy" / "orbit-config" / "token").mkdir(parents=True)
    run = run_setup(sandbox)
    assert run.status != 0
    assert "rmdir deploy/orbit-config/token" in run.output
    assert run.compose == []


def test_setup_stops_when_podman_compose_made_the_ca_a_directory(sandbox: Path) -> None:
    (sandbox / "deploy" / "orbit-config" / "certs" / "ca.pem").mkdir(parents=True)
    run = run_setup(sandbox)
    assert run.status != 0
    assert "rmdir deploy/orbit-config/certs/ca.pem" in run.output
    assert not [command for command in run.compose if " certs " in command]


def test_setup_builds_the_image_then_makes_certificates_for_the_names_given(sandbox: Path) -> None:
    run = run_setup(sandbox, "orbit.example.lan", "192.168.1.20")
    certs = "podman-compose run --rm --no-deps --entrypoint orbit orbit certs init"
    assert run.compose[0] == BUILD
    assert run.compose[3] == (
        f"{certs} {socket.gethostname()} orbit orbit.example.lan 192.168.1.20"
    )


TOOLS_BUILD = (
    "podman build --target orbit-tools -t localhost/orbit-tools:latest"
    " --build-arg CHAINGUARD_REGISTRY=cgr.dev/chainguard -f Containerfile .."
)


def claude_run() -> str:
    """The options ``setup.sh`` runs the orbit-tools image's claude with, for this user under
    rootless podman."""
    return CLAUDE_RUN.format(ids=f"{os.getuid()}:{os.getgid()}")


def test_setup_builds_the_tools_image_before_checking_claudes_login(sandbox: Path) -> None:
    run = run_setup(sandbox)
    assert run.podman.index(TOOLS_BUILD) < len(run.podman) - 1
    assert "auth status" in run.podman[-1]


def test_setup_checks_claudes_login_last_in_the_tools_image_with_orbits_volume(
    sandbox: Path,
) -> None:
    run = run_setup(sandbox)
    assert run.podman[-1] == f"podman run --rm {claude_run()} auth status"
    assert "podman-compose up -d" in run.output


def test_setup_never_runs_claude_in_the_orbit_image(sandbox: Path) -> None:
    run = run_setup(sandbox, podman_failing="auth status")
    assert not [call for call in run.compose if "claude" in call or "auth" in call]


def test_setup_says_how_to_log_claude_in_with_the_tools_image_when_it_isnt(sandbox: Path) -> None:
    (sandbox / "deploy" / "orbit-config" / "certs").mkdir(parents=True)
    (sandbox / "deploy" / "orbit-config" / "certs" / "server.pem").write_text("cert")
    run = run_setup(sandbox, podman_failing="auth status")
    assert run.status == 0, run.output
    assert f"podman run --rm -it {claude_run()} auth login" in run.output


def test_setup_runs_claude_with_the_volumes_of_the_compose_project_named(sandbox: Path) -> None:
    run = run_setup(sandbox, project="mine")
    assert "-v mine_claude-login:/home/orbit/.claude" in run.podman[-1]


def test_setup_skips_the_login_check_given_a_credential(sandbox: Path) -> None:
    run_setup(sandbox)
    env = sandbox / "deploy" / ".env"
    env.write_text(env.read_text() + "ANTHROPIC_API_KEY=sk-ant-test\n")
    run = run_setup(sandbox)
    assert not [call for call in run.podman if "auth status" in call]


def test_setup_says_how_to_add_the_local_remote_to_a_config_without_it(sandbox: Path) -> None:
    (sandbox / "deploy" / "orbit-config").mkdir()
    (sandbox / "deploy" / "orbit-config" / "config.toml").write_text("[telemetry]\n")
    run = run_setup(sandbox)
    assert "[remotes.local]" in run.output


def test_a_second_setup_keeps_every_file_and_certificate(sandbox: Path) -> None:
    first = run_setup(sandbox)
    kept = {name: (first.deploy / name).read_text() for name in (".env", "grafana.env")}
    (first.deploy / "orbit-config" / "config.toml").write_text("# mine\n")
    (first.deploy / "orbit-config" / "certs").mkdir()
    (first.deploy / "orbit-config" / "certs" / "server.pem").write_text("cert")
    second = run_setup(sandbox)
    assert {name: (second.deploy / name).read_text() for name in kept} == kept
    assert (second.deploy / "orbit-config" / "config.toml").read_text() == "# mine\n"
    assert [call for call in second.compose if "orbit certs" in call] == [KEEP_ORBIT]


def test_setup_reissues_the_server_certificate_for_new_names(sandbox: Path) -> None:
    (sandbox / "deploy" / "orbit-config" / "certs").mkdir(parents=True)
    (sandbox / "deploy" / "orbit-config" / "certs" / "server.pem").write_text("cert")
    run = run_setup(sandbox, "orbit.example.lan")
    assert f"{CERTS_SERVER} {socket.gethostname()} orbit orbit.example.lan" in run.compose
    assert KEEP_ORBIT not in run.compose


def test_setup_has_orbit_keep_the_server_certificates_names_adding_orbit(
    sandbox: Path,
) -> None:
    (sandbox / "deploy" / "orbit-config" / "certs").mkdir(parents=True)
    (sandbox / "deploy" / "orbit-config" / "certs" / "server.pem").write_text("cert")
    run = run_setup(sandbox)
    assert run.status == 0, run.output
    assert [call for call in run.compose if CERTS_SERVER in call] == [KEEP_ORBIT]


def test_setup_reads_no_certificate_itself() -> None:
    script = SETUP.read_text()
    assert "python" not in script
    assert "_test_decode_cert" not in script


def test_setup_carries_on_saying_so_when_orbit_cant_keep_the_names(sandbox: Path) -> None:
    (sandbox / "deploy" / "orbit-config" / "certs").mkdir(parents=True)
    (sandbox / "deploy" / "orbit-config" / "certs" / "server.pem").write_text("cert")
    run = run_setup(sandbox, failing="certs server --keep")
    assert run.status == 0, run.output
    assert "orbit-web can't join orbit unless" in run.output
    assert run.podman[-1].endswith("auth status")


def test_setup_stops_without_a_git_identity(sandbox: Path) -> None:
    (sandbox / "home" / ".gitconfig").write_text("[core]\n\teditor = vi\n")
    run = run_setup(sandbox)
    assert run.status != 0
    assert "git config --file ~/.gitconfig user.email" in run.output
    assert run.compose == []


def test_setup_stops_without_a_gitconfig(sandbox: Path) -> None:
    (sandbox / "home" / ".gitconfig").unlink()
    run = run_setup(sandbox)
    assert run.status != 0
    assert "~/.gitconfig" in run.output
    assert not (run.deploy / ".env").exists()


def test_setup_leaves_the_runner_up_in_the_project_named_by_the_deploy_folder(
    sandbox: Path,
) -> None:
    put_runner_up(sandbox, "deploy")
    run = run_setup(sandbox)
    assert run.status == 0, run.output
    assert run.compose[:2] == [BUILD, TOKEN_ENSURE]


def test_setup_leaves_the_runner_up_in_the_compose_project_named(sandbox: Path) -> None:
    put_runner_up(sandbox, "mine")
    run = run_setup(sandbox, project="mine")
    assert run.status == 0, run.output
    assert run.compose[:2] == [BUILD, TOKEN_ENSURE]


def test_setup_starts_the_runner_when_only_another_projects_is_up(sandbox: Path) -> None:
    put_runner_up(sandbox, "deploy")
    run = run_setup(sandbox, project="mine")
    assert run.status == 0, run.output
    assert run.compose[:3] == [BUILD, START_RUNNER, TOKEN_ENSURE]


def test_setup_loads_the_images_into_the_runner_before_checking_claudes_login(
    sandbox: Path,
) -> None:
    run = run_setup(sandbox)
    assert run.compose.count("podman-compose exec -T runner podman load") == 3
    saves = [call for call in run.podman if call.startswith("podman save ")]
    assert saves == [f"podman save localhost/{name}:latest" for name in LOADED]
    assert run.podman.index(saves[-1]) < len(run.podman) - 1


def test_setup_builds_the_bootstrap_image_from_the_chainguard_mirror_env_names(
    sandbox: Path,
) -> None:
    env = run_setup(sandbox).deploy / ".env"
    env.write_text(env.read_text() + "ORBIT_CHAINGUARD_REGISTRY=mirror.example.com/chainguard\n")
    run = run_setup(sandbox)
    assert run.status == 0, run.output
    assert (
        "podman build --target bootstrap -t localhost/orbit-bootstrap:latest"
        " --build-arg CHAINGUARD_REGISTRY=mirror.example.com/chainguard -f Containerfile .."
    ) in run.podman


def test_setup_says_to_load_the_images_again_after_each_rebuild(sandbox: Path) -> None:
    run = run_setup(sandbox)
    assert "deploy/load-images.sh" in run.output.split("After each rebuild")[1]


def test_setup_stops_when_the_build_fails(sandbox: Path) -> None:
    run = run_setup(sandbox, failing="build")
    assert run.status != 0
    assert run.compose == [BUILD]


def test_setup_says_how_to_run_the_stack_and_its_tui_with_podman_compose(sandbox: Path) -> None:
    run = run_setup(sandbox)
    assert run.status == 0, run.output
    assert "podman-compose up -d" in run.output
    tui = (
        "orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem"
        " --token-file orbit-config/token"
    )
    assert tui in run.output


def test_setup_stops_without_podman_compose(sandbox: Path) -> None:
    (sandbox / "bin" / "podman-compose").unlink()
    run = run_setup(sandbox)
    assert run.status != 0
    assert "podman-compose" in run.output
    assert not (run.deploy / ".env").exists()


def test_setup_maps_this_user_onto_rootless_podmans_containers(sandbox: Path) -> None:
    run = run_setup(sandbox)
    assert set_keys((run.deploy / ".env").read_text())["PODMAN_USERNS"] == "keep-id"


def test_setup_maps_this_user_once_however_often_it_runs(sandbox: Path) -> None:
    run_setup(sandbox)
    run = run_setup(sandbox)
    assert len(re.findall(r"^PODMAN_USERNS=", (run.deploy / ".env").read_text(), re.M)) == 1


@pytest.mark.parametrize("rootless", ["false", ""])
def test_setup_refuses_podman_that_isnt_rootless_writing_building_and_starting_nothing(
    sandbox: Path, rootless: str
) -> None:
    (sandbox / "rootless").write_text(rootless)
    run = run_setup(sandbox)
    assert run.status != 0
    assert "podman isn't rootless" in run.output
    assert "docs/serving/podman.md" in run.output
    assert not (run.deploy / ".env").exists()
    assert (run.compose, run.podman) == ([], [])


def test_setup_says_how_to_reach_the_stack_over_ssh(sandbox: Path) -> None:
    run = run_setup(sandbox)
    assert "ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000 -L 8433:127.0.0.1:8433" in run.output
    assert "http://localhost:8433/" in run.output


# How long the stores keep their data, and the collector's archive of every log.

RETENTIONS = [
    ("loki", "RETENTION_PERIOD", "LOKI_RETENTION", "0s"),
    ("tempo", "BLOCK_RETENTION", "TEMPO_RETENTION", "720h"),
]
ARCHIVE = "${ORBIT_TELEMETRY_ARCHIVE:-./telemetry-archive}"
DEFAULTED = re.compile(r"^\$\{(?P<name>\w+):-")


def defaults_its_own_name(environment: Mapping[str, str]) -> list[str]:
    """The variables of ``environment`` defaulted from a setting of their own name, which
    podman-compose 1.3 passes on as the text ``${NAME:-default}`` when the setting is unset."""
    return [
        name
        for name, value in environment.items()
        if (found := DEFAULTED.match(str(value))) and found["name"] == name
    ]


@pytest.mark.parametrize(("service", "variable", "setting", "default"), RETENTIONS)
def test_loki_and_tempo_read_their_retention_from_a_setting_with_a_default(
    service: str, variable: str, setting: str, default: str
) -> None:
    assert SERVICES[service]["environment"][variable] == f"${{{setting}:-{default}}}"
    assert "-config.expand-env=true" in SERVICES[service]["command"]


def test_loki_keeps_logs_for_the_period_its_environment_gives_with_retention_on() -> None:
    assert LOKI["limits_config"]["retention_period"] == "${RETENTION_PERIOD}"
    assert LOKI["compactor"]["retention_enabled"] is True


def test_loki_takes_lines_of_up_to_a_megabyte_as_orbits_records_run() -> None:
    assert LOKI["limits_config"]["max_line_size"] == "1MB"


def test_lokis_ingestion_limits_are_raised_with_its_line_limit() -> None:
    limits = LOKI["limits_config"]
    assert (limits["ingestion_rate_mb"], limits["ingestion_burst_size_mb"]) == (16, 32)
    assert (limits["per_stream_rate_limit"], limits["per_stream_rate_limit_burst"]) == (
        "16MB",
        "32MB",
    )


def tempo_logs_query() -> str:
    """The query Tempo's data source finds a span's logs with."""
    by_uid = {entry["uid"]: entry for entry in DATASOURCES["datasources"]}
    query: str = by_uid["tempo"]["jsonData"]["tracesToLogsV2"]["query"]
    return query


def test_a_spans_logs_are_orbits_records_in_its_trace() -> None:
    query = tempo_logs_query()
    assert query.startswith('{service_name=~"orbit|claude-code"}')
    assert '| trace_id="$${__trace.traceId}"' in query


def test_a_tasks_span_still_finds_its_agents_logs_by_the_tasks_id() -> None:
    task = 'orbit_task_id="$${__span.tags["orbit.task.id"]}" and orbit_task_id!=""'
    assert f"or ({task})" in tempo_logs_query()


def test_tempo_keeps_traces_for_the_period_its_environment_gives() -> None:
    assert TEMPO["compactor"]["compaction"]["block_retention"] == "${BLOCK_RETENTION}"


def test_prometheus_keeps_metrics_for_a_year_unless_a_setting_says_otherwise() -> None:
    retention = "--storage.tsdb.retention.time=${PROMETHEUS_RETENTION:-1y}"
    assert retention in SERVICES["prometheus"]["command"]


def test_no_service_defaults_a_variable_from_a_setting_of_its_own_name() -> None:
    named = {
        name: defaults_its_own_name(service.get("environment") or {})
        for name, service in SERVICES.items()
    }
    assert not {name: found for name, found in named.items() if found}


def test_a_variable_defaulted_from_its_own_name_is_caught() -> None:
    assert defaults_its_own_name({"COLORTERM": "${COLORTERM:-truecolor}", "A": "${B:-c}"}) == [
        "COLORTERM"
    ]


def test_the_collector_archives_every_log_as_plain_json_lines_it_never_deletes() -> None:
    archive = COLLECTOR["exporters"]["file/archive"]
    assert archive["path"] == "/archive/logs.jsonl"
    assert archive["format"] == "json"
    assert "compression" not in archive  # Compressed, the exporter frames each record its own way.
    assert archive["rotation"]["max_days"] == 0
    assert archive["rotation"]["max_backups"] == 0
    assert COLLECTOR["service"]["pipelines"]["logs"]["exporters"] == [
        "otlphttp/loki",
        "file/archive",
    ]


def test_the_collector_writes_the_archive_into_your_folder_as_your_user() -> None:
    collector = SERVICES["otel-collector"]
    assert mount_targets(collector)["/archive"] == ARCHIVE
    assert collector["user"] == "${UID:-1000}:${GID:-1000}"


def test_the_archive_is_kept_out_of_git_and_the_image() -> None:
    assert "deploy/telemetry-archive/" in GITIGNORE
    assert "**/telemetry-archive" in CONTAINERIGNORE


def test_setup_makes_the_telemetry_archive_readable_by_you_alone(sandbox: Path) -> None:
    run = run_setup(sandbox)
    assert run.status == 0, run.output
    assert (run.deploy / "telemetry-archive").is_dir()
    assert mode(run.deploy / "telemetry-archive") == 0o700


def test_setup_makes_the_archive_folder_env_names_under_home(sandbox: Path) -> None:
    env = run_setup(sandbox).deploy / ".env"
    env.write_text(env.read_text() + "ORBIT_TELEMETRY_ARCHIVE=~/telemetry\n")
    run = run_setup(sandbox)
    assert run.status == 0, run.output
    assert mode(sandbox / "home" / "telemetry") == 0o700
    assert not (run.deploy / "~").exists()


def test_a_volume_whose_source_defaults_with_a_colon_is_read_whole() -> None:
    service = {"volumes": ["${A:-./x}:/a", "${P:?set P}:${P}:ro", "named:/n", {"type": "bind"}]}
    assert mount_targets(service) == {"/a": "${A:-./x}", "${P}": "${P:?set P}", "/n": "named"}
