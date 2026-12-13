"""The user's habitat settings and a project's habitat table."""

import pytest

from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.habitats import (
    HabitatConfig,
    HabitatSettings,
    is_path_segment,
    load_habitats,
)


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
