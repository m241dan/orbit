import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import Enum, auto
from itertools import chain
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError

from orbit.agent.domain.config_errors import ConfigError

ADDED_NOTE = "# Added by orbit init --update on {date}: settings this file didn't mention."

FOR_EXAMPLE = "For example:"

_HEADER = re.compile(r"\s*(?:#\s*)?(\[\[?)\s*([\w\-.\"' ]+?)\s*\]\]?\s*(?:#.*)?")
_COMMENTED_KEY = re.compile(r"\s*#\s*([\w-]+)\s*[=:]")
_COMMENTED_VALUE = re.compile(r"\s*#\s*[\w-]+\s*=")
_LATER_VERSION_REGION = "#later"
_QUOTES = ('"""', "'''")


@dataclass(frozen=True)
class Additions:
    """What an update added: ``keys``, by the header of their table, empty for the top level, and
    ``tables``, in order, each table appended whole by header and each later version's key
    appended on its own by name."""

    keys: dict[str, tuple[str, ...]] = field(default_factory=dict)
    tables: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConfigUpdate:
    text: str
    additions: Additions


@dataclass(frozen=True)
class InstructionLines:
    """The built-in roles ``orbit init --roles`` gave its line: under a set header (``added``), a
    commented-out one (``commented``) or in their tables appended whole (``appended``); and those it
    gave none, their tables set only inline or by dotted keys (``inline``)."""

    added: tuple[str, ...] = ()
    commented: tuple[str, ...] = ()
    appended: tuple[str, ...] = ()
    inline: tuple[str, ...] = ()

    @property
    def under_commented_headers(self) -> tuple[str, ...]:
        return self.commented + self.appended


@dataclass(frozen=True)
class InstructionsUpdate:
    text: str
    lines: InstructionLines


class _Placement(Enum):
    ADDED = auto()
    COMMENTED = auto()
    APPENDED = auto()
    INLINE = auto()


class _Kind(Enum):
    BLANK = auto()
    HEADER = auto()
    COMMENTED_KEY = auto()
    COMMENT = auto()
    SETTING = auto()


@dataclass(frozen=True)
class _Line:
    text: str
    kind: _Kind
    name: str = ""


@dataclass(frozen=True)
class _Region:
    header: str
    start: int
    end: int

    @property
    def table(self) -> str:
        return self.header.strip("[]")


@dataclass(frozen=True)
class _Insertion:
    at: int
    header: str
    keys: tuple[str, ...]
    lines: tuple[str, ...]


@dataclass(frozen=True)
class _Part:
    insertions: list[_Insertion]
    sections: list[list[str]]
    appended: list[str]


@dataclass(frozen=True)
class _File:
    data: dict[str, Any]
    lines: list[_Line]
    regions: list[_Region]

    def has(self, table: str) -> bool:
        return _set_keys(self.data, table) is not None or self.end(table) is not None

    def gives(self, table: str, key: str) -> bool:
        if key in (_set_keys(self.data, table) or set()):
            return True
        return any(
            line.kind is _Kind.COMMENTED_KEY
            and line.name == key
            and _COMMENTED_VALUE.match(line.text)
            for line in self._lines_of(table)
        )

    def mentions(self, table: str) -> set[str]:
        commented = {
            line.name for line in self._lines_of(table) if line.kind is _Kind.COMMENTED_KEY
        }
        return commented | (_set_keys(self.data, table) or set())

    def mentions_anywhere(self, key: str) -> bool:
        return any(key in self.mentions(region.table) for region in self.regions)

    def end(self, table: str) -> int | None:
        region = self._last_region(table)
        return None if region is None else region.end

    def role_region(self, table: str) -> _Region | None:
        regions = self._regions_of(table)
        if _set_keys(self.data, table) is not None:
            regions = list(filter(self._set_header, regions))
        return regions[-1] if regions else None

    def _regions_of(self, table: str) -> list[_Region]:
        return [region for region in self.regions if region.table == table]

    def _set_header(self, region: _Region) -> bool:
        return not _commented_out(self.header_of(region))

    def header_of(self, region: _Region) -> _Line:
        lines = self.lines[region.start : region.end]
        return next(line for line in lines if line.kind is _Kind.HEADER)

    def _last_region(self, table: str) -> _Region | None:
        regions = [region for region in self.regions if region.table == table]
        return regions[-1] if regions else None

    def _lines_of(self, table: str) -> list[_Line]:
        return [
            line
            for region in self.regions
            if region.table == table
            for line in self.lines[region.start : region.end]
        ]


def update_text(
    text: str, reference: str, today: date, later_heading: str | None = None
) -> ConfigUpdate:
    """``text``, a project file, with each setting ``reference`` has that it doesn't mention added
    as ``orbit init --update`` adds it on ``today``, every line of ``text`` staying as it was, in
    order.

    Raises :class:`ConfigError` if ``text`` isn't valid TOML.
    """
    file = _read(text, later_heading)
    current, later = _split(_scanned(reference), later_heading)
    part = _joined(_part(file, current, _regions(current)), _later_part(file, later))
    if not part.insertions and not part.sections:
        return ConfigUpdate(text, Additions())
    updated = _appended(_inserted(file.lines, part.insertions), part.sections, today)
    return ConfigUpdate("\n".join(updated) + "\n", _additions(part))


def instructions_copy(name: str) -> str:
    """The path ``orbit init --roles`` copies built-in role ``name``'s instructions to, relative to
    the project file's directory."""
    return f"roles/{name}.md"


def instructions_setting(name: str) -> str:
    return f'instructions = "{instructions_copy(name)}"'


def add_instructions(
    text: str,
    reference: str,
    roles: Sequence[str],
    today: date,
    later_heading: str | None = None,
) -> InstructionsUpdate:
    """``text``, a project file, with :func:`instructions_setting` commented out for each of the
    built-in ``roles`` whose table doesn't give its instructions, every line of ``text`` staying as
    it was, in order.

    Raises :class:`ConfigError` if ``text`` isn't valid TOML.
    """
    file = _read(text, later_heading)
    lacking = _lacking_instructions(file, roles)
    insertions = _instruction_insertions(file, lacking)
    lines = _instruction_lines(file, lacking)
    if not insertions and not lines.appended:
        return InstructionsUpdate(text, lines)
    sections = _role_sections(_scanned(reference), lines.appended)
    updated = _appended(_inserted(file.lines, list(insertions.values())), sections, today)
    return InstructionsUpdate("\n".join(updated) + "\n", lines)


def _read(text: str, heading: str | None = None) -> _File:
    try:
        data = tomlkit.parse(text).unwrap()
    except TOMLKitError as exc:
        raise ConfigError(str(exc)) from None
    lines = _scanned(text)
    return _File(data, lines, _regions(lines, heading))


def _set_keys(data: dict[str, Any], table: str) -> set[str] | None:
    value: Any = data
    for part in table.split(".") if table else ():
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return _keys_of(value)


def _keys_of(value: Any) -> set[str]:
    tables = value if isinstance(value, list) else [value]
    return {key for table in tables if isinstance(table, dict) for key in table}


def _scanned(text: str) -> list[_Line]:
    lines: list[_Line] = []
    quotes: str | None = None
    for line_text in text.removesuffix("\n").split("\n") if text else ():
        if quotes is None:
            line = _line(line_text)
            quotes = _opened(line)
        else:
            line = _Line(line_text, _Kind.SETTING)
            quotes = None if line_text.count(quotes) % 2 else quotes
        lines.append(line)
    return lines


def _line(text: str) -> _Line:
    if not text.strip():
        return _Line(text, _Kind.BLANK)
    if header := _HEADER.fullmatch(text):
        return _Line(text, _Kind.HEADER, _header(header))
    if key := _COMMENTED_KEY.match(text):
        return _Line(text, _Kind.COMMENTED_KEY, key[1])
    return _Line(text, _Kind.COMMENT if text.lstrip().startswith("#") else _Kind.SETTING)


def _header(match: re.Match[str]) -> str:
    brackets = match[1]
    name = ".".join(part.strip().strip("\"'") for part in match[2].split("."))
    return f"{brackets}{name}{brackets.replace('[', ']')}"


def _opened(line: _Line) -> str | None:
    if line.kind is not _Kind.SETTING:
        return None
    return next((quotes for quotes in _QUOTES if line.text.count(quotes) % 2), None)


def _split(lines: list[_Line], heading: str | None) -> tuple[list[_Line], list[_Line]]:
    if heading is None:
        return lines, []
    at = next(
        (index for index, line in enumerate(lines) if _is_heading(line, heading)),
        len(lines),
    )
    return lines[:at], lines[at:]


def _part(file: _File, lines: Sequence[_Line], regions: Sequence[_Region]) -> _Part:
    appended = [region for region in regions if not file.has(region.table)]
    return _Part(
        _insertions(file, lines, regions),
        [_section(lines, region) for region in appended],
        list(dict.fromkeys(region.header for region in appended)),
    )


def _later_part(file: _File, lines: Sequence[_Line]) -> _Part:
    if not lines:
        return _Part([], [], [])
    heading, *settings = lines
    top, *tables = _regions(settings)
    keys = {
        key: list(described)
        for key, described in _described(settings, top).items()
        if not file.mentions_anywhere(key)
    }
    part = _part(file, settings, tables)
    sections = [*keys.values(), *part.sections]
    if not sections:
        return part
    return _Part(part.insertions, [[heading.text], *sections], [*keys, *part.appended])


def _joined(first: _Part, second: _Part) -> _Part:
    return _Part(
        first.insertions + second.insertions,
        first.sections + second.sections,
        first.appended + second.appended,
    )


def _regions(lines: Sequence[_Line], heading: str | None = None) -> list[_Region]:
    headers = [index for index, line in enumerate(lines) if _starts_region(line, heading)]
    starts = [0, *(_comments_above(lines, index) for index in headers)]
    bounds = zip(starts, [*starts[1:], len(lines)], strict=True)
    names = ["", *(_name(lines[index]) for index in headers)]
    return [
        _Region(name, start, _end(lines, start, stop))
        for name, (start, stop) in zip(names, bounds, strict=True)
    ]


def _name(line: _Line) -> str:
    return line.name or _LATER_VERSION_REGION


def _starts_region(line: _Line, heading: str | None) -> bool:
    return line.kind is _Kind.HEADER or (heading is not None and _is_heading(line, heading))


def _is_heading(line: _Line, heading: str) -> bool:
    return line.kind is _Kind.COMMENT and line.text == f"# {heading}"


def _comments_above(lines: Sequence[_Line], index: int) -> int:
    start = index
    while start > 0 and lines[start - 1].kind is _Kind.COMMENT:
        start -= 1
    return start


def _end(lines: Sequence[_Line], start: int, stop: int) -> int:
    end = start
    for index in range(start, stop):
        kind = lines[index].kind
        if kind is _Kind.BLANK:
            continue
        if kind is not _Kind.COMMENT or index == end:
            end = index + 1
    return end


def _insertions(
    file: _File, reference: Sequence[_Line], regions: Sequence[_Region]
) -> list[_Insertion]:
    tables = dict.fromkeys(region.table for region in regions)
    return [
        found
        for table in tables
        if (found := _insertion(file, reference, _select_regions(regions, table)))
    ]


def _select_regions(regions: Sequence[_Region], table: str) -> list[_Region]:
    return [region for region in regions if region.table == table]


def _insertion(
    file: _File, reference: Sequence[_Line], regions: Sequence[_Region]
) -> _Insertion | None:
    first, *_ = regions
    at = file.end(first.table)
    if at is None:
        return None
    mentioned = file.mentions(first.table)
    missing = {
        key: lines
        for key, lines in _describe_once(reference, regions).items()
        if key not in mentioned
    }
    if not missing:
        return None
    lines = tuple(chain.from_iterable(missing.values()))
    return _Insertion(at, first.header, tuple(missing), lines)


def _describe_once(
    lines: Sequence[_Line], regions: Sequence[_Region]
) -> dict[str, tuple[str, ...]]:
    pairs = [item for region in regions for item in _described(lines, region).items()]
    firsts = dict(reversed(pairs))
    return {key: firsts[key] for key in dict.fromkeys(key for key, _ in pairs)}


def _described(lines: Sequence[_Line], region: _Region) -> dict[str, tuple[str, ...]]:
    return {
        lines[index].name: tuple(
            line.text for line in lines[_comments_above(lines, index) : index + 1]
        )
        for index in range(region.start, region.end)
        if lines[index].kind is _Kind.COMMENTED_KEY
    }


def _inserted(lines: Sequence[_Line], insertions: Sequence[_Insertion]) -> list[str]:
    blocks = {insertion.at: insertion.lines for insertion in insertions}
    text: list[str] = []
    for index, line in enumerate(lines):
        if index in blocks:
            text += [*blocks[index], *([] if line.kind is _Kind.BLANK else [""])]
        text.append(line.text)
    return [*text, *blocks.get(len(lines), ())]


def _section(lines: Sequence[_Line], region: _Region) -> list[str]:
    return [line.text for line in lines[region.start : region.end]]


def _appended(text: list[str], sections: Sequence[Sequence[str]], today: date) -> list[str]:
    if not sections:
        return text
    note = ADDED_NOTE.format(date=today.isoformat())
    lines = chain.from_iterable(["", *section] for section in sections)
    return [*text, *_apart(text), note, *lines]


def _apart(text: Sequence[str]) -> list[str]:
    return [""] if text and text[-1].strip() else []


def _additions(part: _Part) -> Additions:
    return Additions(
        {insertion.header: insertion.keys for insertion in part.insertions}, tuple(part.appended)
    )


def _role_table(name: str) -> str:
    return f"roles.{name}"


def _lacking_instructions(file: _File, roles: Sequence[str]) -> list[str]:
    return [name for name in roles if not file.gives(_role_table(name), "instructions")]


def _instruction_lines(file: _File, roles: Sequence[str]) -> InstructionLines:
    placements = {name: _placement(file, _role_table(name)) for name in roles}
    return InstructionLines(
        added=_placed(placements, _Placement.ADDED),
        commented=_placed(placements, _Placement.COMMENTED),
        appended=_placed(placements, _Placement.APPENDED),
        inline=_placed(placements, _Placement.INLINE),
    )


def _placement(file: _File, table: str) -> _Placement:
    if not file.has(table):
        return _Placement.APPENDED
    region = file.role_region(table)
    if region is None:
        return _Placement.INLINE
    header = file.header_of(region)
    return _Placement.COMMENTED if _commented_out(header) else _Placement.ADDED


def _placed(placements: dict[str, _Placement], placement: _Placement) -> tuple[str, ...]:
    return tuple(name for name, placed in placements.items() if placed is placement)


def _commented_out(line: _Line) -> bool:
    return line.text.lstrip().startswith("#")


def _instruction_insertions(file: _File, roles: Sequence[str]) -> dict[str, _Insertion]:
    return {name: found for name in roles if (found := _instruction_insertion(file, name))}


def _instruction_insertion(file: _File, name: str) -> _Insertion | None:
    table = _role_table(name)
    region = file.role_region(table)
    if region is None:
        return None
    return _Insertion(region.end, f"[{table}]", ("instructions",), (_instructions_line(name),))


def _role_sections(reference: Sequence[_Line], roles: Sequence[str]) -> list[list[str]]:
    regions = {region.table: region for region in _regions(reference)}
    return [
        [*_section(reference, regions[_role_table(name)]), _instructions_line(name)]
        for name in roles
    ]


def _instructions_line(name: str) -> str:
    return f"# {instructions_setting(name)}"
