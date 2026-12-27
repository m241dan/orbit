from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic_core import ErrorDetails

from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.config_errors import dotted
from orbit.agent.domain.triggers import ROLE_FIELD

type SettingPath = tuple[int | str, ...]

_UNKNOWN_KEY_ERRORS = frozenset({"extra_forbidden", "unexpected_keyword_argument"})


@dataclass(frozen=True)
class Kept[T]:
    value: T
    skipped: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Names:
    value: object
    dropped: tuple[str, ...] = ()

    @property
    def is_emptied(self) -> bool:
        return bool(self.dropped) and not self.value


def skip_unknown_tables(
    data: dict[str, Any], roles: Collection[str], triggers: Collection[str]
) -> Kept[dict[str, Any]]:
    paths = (
        *_find_unknown_tables(data, "roles", roles, "instructions"),
        *_find_unknown_tables(data, "triggers", triggers, "on"),
    )
    return Kept(drop_settings(data, paths), tuple(word_skipped(dotted(path)) for path in paths))


def drop_unknown_roles(data: dict[str, Any], others: Collection[str]) -> Kept[dict[str, Any]]:
    roles = data.get("roles")
    known = {*others, *_read_table(roles)}
    consults = _drop_unknown_consults(roles, known)
    triggers = _drop_unknown_targets(data.get("triggers"), known)
    return Kept({**data, **consults.value, **triggers.value}, consults.skipped + triggers.skipped)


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


SKIPPED_HEAD, SKIPPED_TAIL = word_skipped("\0").split("\0")


def is_skip_warning(note: str) -> bool:
    return (
        note.startswith(SKIPPED_HEAD)
        and note.endswith(SKIPPED_TAIL)
        and len(note) > len(SKIPPED_HEAD) + len(SKIPPED_TAIL)
    )


def drop_warnings(notes: Sequence[str], skipped: Collection[str]) -> tuple[str, ...]:
    return tuple(note for note in notes if note not in skipped and not is_skip_warning(note))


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


def _find_unknown_tables(
    data: dict[str, Any], kind: str, known: Collection[str], needed: str
) -> tuple[SettingPath, ...]:
    return tuple(
        (kind, name)
        for name, table in _read_table(data.get(kind)).items()
        if name not in known and isinstance(table, dict) and needed not in table
    )


def _drop_unknown_consults(roles: object, known: Collection[str]) -> Kept[dict[str, Any]]:
    if not isinstance(roles, dict):
        return Kept({})
    kept = {name: _keep_consults(name, table, known) for name, table in roles.items()}
    return Kept(
        {"roles": {name: table.value for name, table in kept.items()}},
        _collect_skipped(kept.values()),
    )


def _keep_consults(name: str, table: object, known: Collection[str]) -> Kept[object]:
    if not isinstance(table, dict) or not isinstance(table.get("consults"), list):
        return Kept(table)
    consults = _split_names(table["consults"], known)
    return Kept(
        {**table, "consults": consults.value},
        _word_dropped(consults, f"roles.{name}.consults"),
    )


def _drop_unknown_targets(triggers: object, known: Collection[str]) -> Kept[dict[str, Any]]:
    if not isinstance(triggers, dict):
        return Kept({})
    kept = [_keep_targets(name, table, known) for name, table in triggers.items()]
    return Kept({"triggers": _collect_targets(kept)}, _collect_skipped(kept))


def _collect_targets(kept: Sequence[Kept[tuple[tuple[str, object], ...]]]) -> dict[str, object]:
    return dict(item for trigger in kept for item in trigger.value)


def _collect_skipped(kept: Iterable[Kept[Any]]) -> tuple[str, ...]:
    return tuple(warning for each in kept for warning in each.skipped)


def _keep_targets(
    name: str, table: object, known: Collection[str]
) -> Kept[tuple[tuple[str, object], ...]]:
    if not isinstance(table, dict):
        return Kept(((name, table),))
    when = table.get("when")
    role = _split_names(table.get(ROLE_FIELD), known)
    when_role = _split_names(when.get(ROLE_FIELD) if isinstance(when, dict) else None, known)
    skipped = (
        *_word_dropped(role, f"triggers.{name}.role"),
        *_word_dropped(when_role, f"triggers.{name}.when.role"),
    )
    if role.is_emptied or when_role.is_emptied:
        return Kept((), skipped)
    return Kept(((name, _replace_targets(table, role, when_role)),), skipped)


def _replace_targets(table: dict[str, Any], role: _Names, when_role: _Names) -> dict[str, Any]:
    when = table.get("when")
    named_role = {ROLE_FIELD: role.value} if ROLE_FIELD in table else {}
    named_when = (
        {"when": {**when, ROLE_FIELD: when_role.value}}
        if isinstance(when, dict) and ROLE_FIELD in when
        else {}
    )
    return {**table, **named_role, **named_when}


def _split_names(value: object, known: Collection[str]) -> _Names:
    if isinstance(value, str):
        return _Names(value) if value in known else _Names(None, (value,))
    if not isinstance(value, list):
        return _Names(value)
    return _split_list(value, known)


def _split_list(values: list[object], known: Collection[str]) -> _Names:
    dropped = _find_unknown_names(values, known)
    return _Names([name for name in values if name not in dropped], dropped)


def _find_unknown_names(values: list[object], known: Collection[str]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(name for name in values if isinstance(name, str) and name not in known)
    )


def _word_dropped(names: _Names, key: str) -> tuple[str, ...]:
    return tuple(word_skipped(f'"{name}" in {key}') for name in names.dropped)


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
