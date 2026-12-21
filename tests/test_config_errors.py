"""Loading one section of a user config file, whichever section it is."""

import pytest
from pydantic import BaseModel, ConfigDict

from orbit.agent.domain.config_errors import ConfigError, load_section


class Limits(BaseModel):
    """A section's settings, for these tests."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    size: int = 3


def test_a_section_is_read_over_its_defaults() -> None:
    assert load_section({"limits": {"size": 5}}, "limits", Limits) == Limits(size=5)


def test_without_the_section_its_defaults_apply_and_other_tables_are_ignored() -> None:
    assert load_section({}, "limits", Limits) == Limits()
    assert load_section({"server": {"port": 8080}, "name": "x"}, "limits", Limits) == Limits()


def test_a_section_of_named_tables_is_read_by_name_and_is_empty_without_it() -> None:
    data = {"limits": {"low": {"size": 1}, "high": {}}}
    assert load_section(data, "limits", dict[str, Limits]) == {
        "low": Limits(size=1),
        "high": Limits(),
    }
    assert load_section({"other": 1}, "limits", dict[str, Limits]) == {}


@pytest.mark.parametrize(
    ("limits", "problem"),
    [
        ({"size": "5"}, "limits.size: Input should be a valid integer"),
        ({"length": 5}, "limits.length: Extra inputs are not permitted"),
        (3, "limits: Input should be a valid dictionary or instance of Limits"),
    ],
)
def test_an_invalid_section_raises_config_error_naming_the_key(
    limits: object, problem: str
) -> None:
    with pytest.raises(ConfigError) as raised:
        load_section({"limits": limits}, "limits", Limits)
    assert str(raised.value) == problem


def test_every_problem_of_a_section_of_named_tables_is_named_on_its_own_line() -> None:
    data = {"limits": {"low": {"size": "1"}, "high": {"length": 2}}}
    with pytest.raises(ConfigError) as raised:
        load_section(data, "limits", dict[str, Limits])
    assert str(raised.value).splitlines() == [
        "limits.low.size: Input should be a valid integer",
        "limits.high.length: Extra inputs are not permitted",
    ]
