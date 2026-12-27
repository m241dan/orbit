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


def find_held_server(data: dict[str, Any], path: SettingPath) -> str | None:
    match path:
        case ("mcp", str() as name, *_):
            server: object = name
        case ("roles", role, "tools", "mcp", int() as index, *_):
            server = _find_granted(data.get("roles"), role, index).get("server")
        case _:
            return None
    return server if isinstance(server, str) and server in _list_declared_servers(data) else None


def hold_servers(data: dict[str, Any], paths: Sequence[SettingPath]) -> dict[str, Any]:
    held = {find_held_server(data, path) for path in paths} - {None}
    if not held:
        return data
    servers = data["mcp"]
    return {
        **data,
        "mcp": {
            name: {**table, "approve": True} if name in held else table
            for name, table in servers.items()
        },
    }


def word_held_calls(server: str) -> str:
    return f"Every call to {server} waits for your approval until this is fixed."


def _list_declared_servers(data: dict[str, Any]) -> frozenset[str]:
    servers = data.get("mcp")
    if not isinstance(servers, dict):
        return frozenset()
    return frozenset(name for name, table in servers.items() if isinstance(table, dict))


def _find_granted(roles: object, role: int | str, index: int) -> dict[str, Any]:
    tools = _read_table(_read_table(roles).get(role)).get("tools")
    grants = _read_table(tools).get("mcp")
    entry = grants[index] if isinstance(grants, list) and index < len(grants) else None
    return _read_table(entry)


def _read_table(value: object) -> dict[Any, Any]:
    return value if isinstance(value, dict) else {}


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
