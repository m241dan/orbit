"""The user's habitat settings, a project's habitat table, and the event a habitat's record is
sent as."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.habitats import (
    HabitatConfig,
    HabitatOrigin,
    HabitatSettings,
    is_path_segment,
    load_habitats,
    show_habitat,
    start_habitat,
)
from orbit.protocol import HabitatChanged


def test_without_habitats_they_are_off() -> None:
    assert load_habitats({}) == HabitatSettings(enabled=False)


def test_habitats_enabled_is_read() -> None:
    assert load_habitats({"habitats": {"enabled": True}}).enabled


def test_other_tables_are_ignored() -> None:
    assert load_habitats({"storage": {"tool_output_kb": 1}, "name": "x"}) == HabitatSettings()


@pytest.mark.parametrize(
    ("habitats", "key"),
    [
        ({"enabled": "yes"}, "habitats.enabled"),
        ({"enabled": 1}, "habitats.enabled"),
        ({"foo": 1}, "habitats.foo"),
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
