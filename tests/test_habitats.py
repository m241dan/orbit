"""The user's habitat settings, a project's habitat table, detecting a workspace's habitat, and
the event a habitat's record is sent as."""

import re
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.habitat_settings import (
    ENABLED_REMOVED,
    ConfigNotToml,
    HabitatConfig,
    HabitatNotTable,
    HabitatSettings,
    HabitatTable,
    HabitatTableRead,
    find_runner_socket,
    load_habitats,
    read_habitat_table,
)
from orbit.agent.domain.habitats import (
    HabitatOrigin,
    HabitatRecord,
    detect_habitat,
    find_dockerfile,
    find_proven_slice,
    show_habitat,
    start_habitat,
)
from orbit.agent.domain.path_segments import is_path_segment
from orbit.protocol import HabitatChanged, HabitatSource


def test_without_habitats_they_are_the_defaults() -> None:
    assert load_habitats({}) == HabitatSettings()


@pytest.mark.parametrize("enabled", [True, False])
def test_habitats_enabled_is_refused_saying_to_delete_it(enabled: bool) -> None:
    with pytest.raises(ConfigError, match=f"^{re.escape(ENABLED_REMOVED)}$"):
        load_habitats({"habitats": {"enabled": enabled}})


def test_the_runner_and_tools_image_have_their_defaults() -> None:
    settings = load_habitats({})
    assert settings.runner == "unix:///run/orbit/runner.sock"
    assert settings.tools_image == "localhost/orbit-tools:latest"


def test_the_runner_and_tools_image_are_read() -> None:
    habitats = {"runner": "unix:///tmp/r.sock", "tools_image": "example.com/tools:1"}
    settings = load_habitats({"habitats": habitats})
    assert (settings.runner, settings.tools_image) == ("unix:///tmp/r.sock", "example.com/tools:1")


def test_the_bootstrap_image_defaults_to_the_locally_built_stage() -> None:
    assert load_habitats({}).bootstrap_image == "localhost/orbit-bootstrap:latest"


def test_the_bootstrap_image_is_read() -> None:
    settings = load_habitats({"habitats": {"bootstrap_image": "example.com/bootstrap:1"}})
    assert settings.bootstrap_image == "example.com/bootstrap:1"


def test_the_gateways_way_to_orbit_serve_listens_nowhere_beyond_loopback_by_default() -> None:
    settings = load_habitats({})
    assert (settings.mcp_listen, settings.mcp_upstream_host) == (None, "orbit")


def test_the_gateways_way_to_orbit_serve_is_read() -> None:
    habitats = {"mcp_listen": "10.89.0.3", "mcp_upstream_host": "10.89.0.3"}
    settings = load_habitats({"habitats": habitats})
    assert (settings.mcp_listen, settings.mcp_upstream_host) == ("10.89.0.3", "10.89.0.3")
    named = load_habitats({"habitats": {"mcp_listen": "::", "mcp_upstream_host": "orbit.lan"}})
    assert (named.mcp_listen, named.mcp_upstream_host) == ("::", "orbit.lan")


@pytest.mark.parametrize(
    ("listen", "canonical"),
    [
        ("::0", "::"),
        ("0:0:0:0:0:0:0:0", "::"),
        ("::ffff:127.0.0.1", "127.0.0.1"),
        ("0000::0001", "::1"),
        ("127.0.0.1", "127.0.0.1"),
    ],
)
def test_the_gateways_listen_address_is_read_in_its_canonical_spelling(
    listen: str, canonical: str
) -> None:
    assert HabitatSettings(mcp_listen=listen).mcp_listen == canonical


def test_the_runner_socket_is_the_urls_path() -> None:
    assert find_runner_socket("unix:///run/orbit/runner.sock") == "/run/orbit/runner.sock"


def test_the_network_settings_have_their_defaults() -> None:
    settings = load_habitats({})
    assert settings.network == "allow-list"
    assert settings.public_registries == (
        "pypi.org",
        "files.pythonhosted.org",
        "registry.npmjs.org",
        "crates.io",
        "static.crates.io",
        "proxy.golang.org",
        "deb.debian.org",
        "packages.wolfi.dev",
    )
    assert (settings.mirror_hosts, settings.open_network, settings.fetch_blocked) == ((), (), ())
    assert settings.mirror_env == {}


def test_the_network_settings_are_read() -> None:
    habitats = {
        "network": "mirrors-only",
        "public_registries": ["pypi.org"],
        "mirror_hosts": ["mirror.example.com"],
        "mirror_env": {"PIP_INDEX_URL": "https://mirror.example.com/pypi"},
        "open_network": ["workspace-1"],
        "fetch_blocked": ["example.com"],
    }
    settings = load_habitats({"habitats": habitats})
    assert settings.network == "mirrors-only"
    assert settings.public_registries == ("pypi.org",)
    assert settings.mirror_hosts == ("mirror.example.com",)
    assert settings.mirror_env == {"PIP_INDEX_URL": "https://mirror.example.com/pypi"}
    assert settings.open_network == ("workspace-1",)
    assert settings.fetch_blocked == ("example.com",)


def test_other_tables_are_ignored() -> None:
    assert load_habitats({"storage": {"tool_output_kb": 1}, "name": "x"}) == HabitatSettings()


@pytest.mark.parametrize(
    ("habitats", "key"),
    [
        ({"foo": 1}, "habitats.foo"),
        ({"runner": "http://x"}, "habitats.runner"),
        ({"runner": "unix://relative"}, "habitats.runner"),
        ({"runner": 1}, "habitats.runner"),
        ({"tools_image": "--privileged"}, "habitats.tools_image"),
        ({"tools_image": ""}, "habitats.tools_image"),
        ({"bootstrap_image": "-v/:/host"}, "habitats.bootstrap_image"),
        ({"bootstrap_image": ""}, "habitats.bootstrap_image"),
        ({"bootstrap_image": 1}, "habitats.bootstrap_image"),
        ({"mcp_listen": "orbit"}, "habitats.mcp_listen"),
        ({"mcp_listen": ""}, "habitats.mcp_listen"),
        ({"mcp_listen": 1}, "habitats.mcp_listen"),
        ({"mcp_upstream_host": "-orbit"}, "habitats.mcp_upstream_host"),
        ({"mcp_upstream_host": "orbit:80"}, "habitats.mcp_upstream_host"),
        ({"mcp_upstream_host": ""}, "habitats.mcp_upstream_host"),
        ({"network": "closed"}, "habitats.network"),
        ({"public_registries": ["https://x"]}, "habitats.public_registries"),
        ({"public_registries": "pypi.org"}, "habitats.public_registries"),
        ({"mirror_hosts": ["https://x"]}, "habitats.mirror_hosts"),
        ({"mirror_hosts": ["mirror:8080"]}, "habitats.mirror_hosts"),
        ({"fetch_blocked": ["https://x"]}, "habitats.fetch_blocked"),
        ({"mirror_env": {"1X": "y"}}, "habitats.mirror_env"),
        ({"mirror_env": {"X-Y": "y"}}, "habitats.mirror_env"),
        ({"mirror_env": {"X": ""}}, "habitats.mirror_env"),
        ({"mirror_env": {"X": 1}}, "habitats.mirror_env.X"),
        ({"open_network": [1]}, "habitats.open_network.1"),
    ],
)
def test_an_invalid_setting_raises_config_error_naming_the_key(
    habitats: dict[str, object], key: str
) -> None:
    with pytest.raises(ConfigError, match=f"^{key}: "):
        load_habitats({"habitats": habitats})


def test_habitats_that_arent_a_table_raise_config_error_naming_them() -> None:
    with pytest.raises(ConfigError, match=r"^habitats: "):
        load_habitats({"habitats": True})


@pytest.mark.parametrize("name", ["coder", "a1b2-c3", "x.y_z", "..x", ".hidden"])
def test_a_plain_name_is_a_path_segment(name: str) -> None:
    assert is_path_segment(name)


@pytest.mark.parametrize("name", ["", ".", "..", "../x", "a/b", "a b", "a\\\\b", "é"])
def test_a_name_with_separators_or_dots_alone_is_not_a_path_segment(name: str) -> None:
    assert not is_path_segment(name)


def test_a_habitat_table_sets_nothing_unless_told() -> None:
    assert HabitatConfig() == HabitatConfig(
        dockerfile=None, target=None, inputs=(), allowed_hosts=()
    )


def test_a_habitat_table_reads_every_key() -> None:
    habitat = HabitatConfig.model_validate(
        {
            "dockerfile": "deploy/Containerfile",
            "target": "toolchain",
            "inputs": ["tools/setup.sh"],
            "allowed_hosts": ["cdn.playwright.dev", "localhost", "a-b.example"],
        }
    )
    assert habitat.dockerfile == "deploy/Containerfile"
    assert habitat.target == "toolchain"
    assert habitat.inputs == ("tools/setup.sh",)
    assert habitat.allowed_hosts == ("cdn.playwright.dev", "localhost", "a-b.example")


@pytest.mark.parametrize(
    ("config", "read"),
    [
        (None, HabitatTable({}, {})),
        ("[rules]\nx = 1\n", HabitatTable({"rules": {"x": 1}}, {})),
        (
            '[habitat]\ntarget = "dev"\n',
            HabitatTable({"habitat": {"target": "dev"}}, {"target": "dev"}),
        ),
        ("[habitat]\ntarget = 3\n", HabitatTable({"habitat": {"target": 3}}, {"target": 3})),
        ("habitat = 3\n", HabitatNotTable({"habitat": 3}, 3)),
        ('habitat = ["a"]\n', HabitatNotTable({"habitat": ["a"]}, ["a"])),
    ],
)
def test_a_configs_habitat_table_is_read_with_its_document(
    config: str | None, read: HabitatTableRead
) -> None:
    assert read_habitat_table(config) == read


def test_a_config_that_isnt_toml_reads_as_its_parse_error() -> None:
    read = read_habitat_table("[habitat")
    assert isinstance(read, ConfigNotToml)
    assert read.error


ORIGIN = HabitatOrigin("configured", "docker/dev.Dockerfile", "dev")


def test_a_proven_habitat_is_sent_with_its_slice_digest_and_proof() -> None:
    proven_at = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
    record = replace(
        start_habitat("w1", ORIGIN, ()),
        base_digest="sha256:base",
        habitat_digest="sha256:habitat",
        slice_digest="sha256:slice",
        state="proven",
        proven_at=proven_at,
    )

    assert show_habitat(record) == HabitatChanged(
        workspace_id="w1",
        state="proven",
        source="configured",
        dockerfile_path="docker/dev.Dockerfile",
        target="dev",
        digest="sha256:slice",
        proven_at=proven_at,
    )


def test_a_fresh_habitat_is_sent_without_a_digest_and_with_its_failure() -> None:
    record = start_habitat("w1", HabitatOrigin("repository", None, None), (), "no Dockerfile")

    assert show_habitat(record) == HabitatChanged(
        workspace_id="w1", state="none", source="repository", failure="no Dockerfile"
    )


@pytest.mark.parametrize(
    ("files", "configured", "found"),
    [
        ({"deploy/Containerfile", "uv.lock"}, "deploy/Containerfile", "deploy/Containerfile"),
        ({"uv.lock"}, "deploy/Containerfile", None),
        ({"Containerfile", "Dockerfile"}, None, "Containerfile"),
        ({"Dockerfile"}, None, "Dockerfile"),
        ({"sub/Dockerfile", "uv.lock"}, None, None),
        ({"Containerfile"}, "Dockerfile", None),
    ],
)
def test_the_dockerfile_is_the_configured_one_else_a_root_one_if_tracked(
    files: set[str], configured: str | None, found: str | None
) -> None:
    assert find_dockerfile(files, configured) == found


CONFIGURED = HabitatConfig(
    dockerfile="deploy/Containerfile", target="toolchain", allowed_hosts=("cdn.example.com",)
)


def test_a_configured_dockerfile_tracked_gives_a_fresh_configured_record() -> None:
    record = detect_habitat("w1", CONFIGURED, {"deploy/Containerfile"}, None)

    origin = HabitatOrigin("configured", "deploy/Containerfile", "toolchain")
    assert record == start_habitat("w1", origin, ("cdn.example.com",))


def test_a_configured_dockerfile_untracked_gives_a_record_saying_so() -> None:
    record = detect_habitat("w1", CONFIGURED, {"uv.lock"}, None)

    assert record == start_habitat(
        "w1",
        HabitatOrigin("configured", None, "toolchain"),
        ("cdn.example.com",),
        "The configured habitat Dockerfile deploy/Containerfile isn't in the repository at the"
        " base commit.",
    )


def test_without_a_habitat_table_the_root_dockerfile_is_the_repositorys() -> None:
    record = detect_habitat("w1", None, {"Dockerfile", "uv.lock"}, None)

    assert record == start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())


def test_a_habitat_table_without_a_dockerfile_looks_for_the_repositorys() -> None:
    record = detect_habitat("w1", HabitatConfig(target="dev"), {"uv.lock"}, None)

    assert record == start_habitat("w1", HabitatOrigin("repository", None, "dev"), ())


def test_a_stored_record_from_the_same_dockerfile_and_target_is_kept() -> None:
    origin = HabitatOrigin("configured", "deploy/Containerfile", "toolchain")
    first = start_habitat("w1", origin, CONFIGURED.allowed_hosts)
    stored = replace(first, state="proven", slice_digest="sha256:s")

    assert detect_habitat("w1", CONFIGURED, {"deploy/Containerfile"}, stored) is stored


def test_a_stored_record_for_another_target_is_replaced_by_a_fresh_one() -> None:
    origin = HabitatOrigin("configured", "deploy/Containerfile", "dev")
    stored = replace(start_habitat("w1", origin, ()), state="proven", slice_digest="sha256:s")

    record = detect_habitat("w1", CONFIGURED, {"deploy/Containerfile"}, stored)

    origin_found = HabitatOrigin("configured", "deploy/Containerfile", "toolchain")
    assert record == start_habitat("w1", origin_found, ("cdn.example.com",))


@pytest.mark.parametrize(
    ("stored_source", "config", "source_found"),
    [
        ("repository", HabitatConfig(dockerfile="Dockerfile"), "configured"),
        ("configured", None, "repository"),
    ],
)
def test_a_stored_record_from_another_source_is_replaced_by_a_fresh_one(
    stored_source: HabitatSource, config: HabitatConfig | None, source_found: HabitatSource
) -> None:
    origin = HabitatOrigin(stored_source, "Dockerfile", None)
    stored = replace(start_habitat("w1", origin, ()), state="proven", slice_digest="sha256:s")

    record = detect_habitat("w1", config, {"Dockerfile"}, stored)

    assert record == start_habitat("w1", HabitatOrigin(source_found, "Dockerfile", None), ())


BUILDER_ORIGIN = HabitatOrigin("builder", "deploy/Containerfile", "toolchain")


@pytest.mark.parametrize(
    ("config", "files", "dockerfile", "target"),
    [
        (CONFIGURED, {"deploy/Containerfile"}, "deploy/Containerfile", "toolchain"),
        (None, {"Dockerfile"}, "Dockerfile", None),
        (HabitatConfig(target="dev"), {"Containerfile", "Dockerfile"}, "Containerfile", "dev"),
    ],
)
def test_a_stored_builder_record_whose_dockerfile_and_target_hold_is_kept(
    config: HabitatConfig | None, files: set[str], dockerfile: str, target: str | None
) -> None:
    origin = HabitatOrigin("builder", dockerfile, target)
    hosts = () if config is None else config.allowed_hosts
    first = start_habitat("w1", origin, hosts)
    stored = replace(first, state="proven", slice_digest="sha256:s")

    assert detect_habitat("w1", config, files, stored) is stored


@pytest.mark.parametrize(
    ("config", "files"),
    [
        (CONFIGURED.model_copy(update={"target": "dev"}), {"deploy/Containerfile"}),
        (CONFIGURED, {"uv.lock"}),
        (None, {"deploy/Containerfile"}),
    ],
)
def test_a_stored_builder_record_whose_dockerfile_or_target_changed_is_replaced(
    config: HabitatConfig | None, files: set[str]
) -> None:
    stored = replace(
        start_habitat("w1", BUILDER_ORIGIN, ()), state="proven", slice_digest="sha256:s"
    )

    record = detect_habitat("w1", config, files, stored)

    assert record == detect_habitat("w1", config, files, None)


NEVER_BUILT = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ())
"""A habitat never built."""
PROVEN = replace(NEVER_BUILT, state="proven", slice_digest="sha256:slice")


@pytest.mark.parametrize(
    ("record", "proven_slice"),
    [
        (None, None),
        (NEVER_BUILT, None),
        (replace(NEVER_BUILT, state="broken", last_failure="Tests failed."), None),
        (PROVEN, "sha256:slice"),
        (replace(PROVEN, state="broken", last_failure="Tests failed."), "sha256:slice"),
        (replace(PROVEN, state="stale"), "sha256:slice"),
        (replace(PROVEN, state="building"), "sha256:slice"),
    ],
)
def test_the_proven_slice_is_the_last_one_proven_whatever_the_habitats_state(
    record: HabitatRecord | None, proven_slice: str | None
) -> None:
    assert find_proven_slice(record) == proven_slice
