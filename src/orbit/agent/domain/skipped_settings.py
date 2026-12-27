from collections.abc import Iterable, Sequence
from typing import Any

from pydantic_core import ErrorDetails

from orbit.agent.domain.checks import CONFIG_PATH

type SettingPath = tuple[int | str, ...]

_UNKNOWN_KEY_ERRORS = frozenset({"extra_forbidden", "unexpected_keyword_argument"})


def find_unknown_keys(problems: Iterable[ErrorDetails]) -> tuple[SettingPath, ...]:
    return tuple(
        dict.fromkeys(
            problem["loc"] for problem in problems if problem["type"] in _UNKNOWN_KEY_ERRORS
        )
    )


def drop_settings(data: dict[str, Any], paths: Sequence[SettingPath]) -> dict[str, Any]:
    return {
        key: _drop(value, _list_below(key, paths))
        for key, value in data.items()
        if (key,) not in paths
    }


def word_skipped(what: str) -> str:
    return (
        f"{CONFIG_PATH}: Orbit doesn't know {what}, so it's skipped. Check the spelling, or"
        " update Orbit if a newer version added it."
    )


def _drop(value: object, paths: Sequence[SettingPath]) -> object:
    if not paths:
        return value
    if isinstance(value, dict):
        return drop_settings(value, paths)
    if isinstance(value, list):
        return [_drop(item, _list_below(index, paths)) for index, item in enumerate(value)]
    return value


def _list_below(part: int | str, paths: Sequence[SettingPath]) -> tuple[SettingPath, ...]:
    return tuple(path[1:] for path in paths if len(path) > 1 and path[0] == part)
