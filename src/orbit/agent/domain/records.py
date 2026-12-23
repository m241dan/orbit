import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

_RECORD_PATH = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*)(\d{5})-([\w.-]*?)\.md(?![\w-])")
_NUMBERED = re.compile(r"(\d{5})-")
_WIDTH = 5
_NO_MOVES: Mapping[str, str] = MappingProxyType({})


def record_directories(text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(match[1].rstrip("/") for match in _RECORD_PATH.finditer(text)))


def named_records(texts: Iterable[str]) -> tuple[str, ...]:
    return tuple(match[0] for text in texts for match in _RECORD_PATH.finditer(text))


def clashing_records(text: str, listings: Mapping[str, Collection[str]]) -> bool:
    return any(
        _clashes(match, listings.get(_directory(match), ()))
        for match in _RECORD_PATH.finditer(text)
    )


def moved_records(
    text: str,
    listings: Mapping[str, Collection[str]],
    named: Sequence[str] = (),
    logged: Mapping[str, str] = _NO_MOVES,
) -> dict[str, str]:
    """Each record ``text`` names that isn't written yet but whose number another record in its
    directory has, mapped to its new path: the one it's written under, else where the moves
    ``logged`` take it, else the last of ``named`` under a free number, else the next free
    number."""
    moves: dict[str, str] = {}
    highest = {name: _highest(files) for name, files in listings.items()}
    for match in _RECORD_PATH.finditer(text):
        files = listings.get(_directory(match), ())
        if match[0] not in moves and _clashes(match, files):
            moves[match[0]] = _new_path(match, files, _Known(named, logged), highest)
    return moves


@dataclass(frozen=True)
class _Known:
    named: Sequence[str]
    logged: Mapping[str, str]


def _new_path(
    record: re.Match[str], files: Collection[str], known: _Known, highest: dict[str, int]
) -> str:
    found = (
        _written(record, files)
        or _followed(record, known.logged, files)
        or _planned(record, known.named, files)
    )
    return found or _next_path(record, highest)


def _followed(
    record: re.Match[str], logged: Mapping[str, str], files: Collection[str]
) -> str | None:
    path, seen = record[0], {record[0]}
    while path in logged and logged[path] not in seen:
        path = logged[path]
        seen.add(path)
    other = _RECORD_PATH.fullmatch(path)
    if other is None or path == record[0] or _taken(other[2], files):
        return None
    return path


def _directory(record: re.Match[str]) -> str:
    return record[1].rstrip("/")


def _clashes(record: re.Match[str], files: Collection[str]) -> bool:
    return _name(record[0]) not in files and _taken(record[2], files)


def _planned(record: re.Match[str], named: Sequence[str], files: Collection[str]) -> str | None:
    for path in reversed(named):
        other = _RECORD_PATH.fullmatch(path)
        if other is not None and _elsewhere(record, other) and not _taken(other[2], files):
            return path
    return None


def _elsewhere(record: re.Match[str], other: re.Match[str]) -> bool:
    return (other[1], other[3]) == (record[1], record[3]) and other[2] != record[2]


def _next_path(record: re.Match[str], highest: dict[str, int]) -> str:
    directory = _directory(record)
    highest[directory] += 1
    return f"{record[1]}{highest[directory]:0{_WIDTH}d}-{record[3]}.md"


def renumbered(text: str, moves: Mapping[str, str]) -> str:
    return _RECORD_PATH.sub(lambda match: moves.get(match[0], match[0]), text)


def moved_note(old: str, new: str) -> str:
    return f"Renamed {old} to {new}: another record took its number."


def planner_note(old: str, new: str) -> str:
    return (
        f"Another record took the number of `{old}`, so orbit renamed it `{new}` in the tasks "
        f"still to come. Name it `{new}` from now on."
    )


def _name(path: str) -> str:
    return path.rpartition("/")[2]


def _taken(number: str, files: Collection[str]) -> bool:
    return any(name.startswith(f"{number}-") for name in files)


def _written(record: re.Match[str], files: Collection[str]) -> str | None:
    wanted = f"{record[3]}.md"
    name = next(
        (file for file in files if _NUMBERED.match(file) and file[_WIDTH + 1 :] == wanted), None
    )
    return None if name is None else f"{record[1]}{name}"


def _highest(files: Collection[str]) -> int:
    numbers = [int(match[1]) for name in files if (match := _NUMBERED.match(name))]
    return max(numbers, default=0)
