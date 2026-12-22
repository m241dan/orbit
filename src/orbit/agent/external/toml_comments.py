"""Commented-out TOML, as orbit's reference configs write it: each setting under a line saying
what it does, a setting with no value written as unset."""

from argparse import ArgumentParser
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import tomlkit
from pydantic import BaseModel, TypeAdapter

from orbit.agent.domain.config_update import FOR_EXAMPLE
from orbit.agent.domain.verification import VerificationStep

type SettingLine = Callable[[str, Any], str]
"""The commented-out line giving a key, the first argument, its value, the second."""


def describe_fields(model: type[Any]) -> dict[str, str]:
    """The description of each of ``model``'s fields that has one, by name, in order."""
    properties: dict[str, dict[str, Any]] = TypeAdapter(model).json_schema()["properties"]
    return {
        key: field["description"] for key, field in properties.items() if "description" in field
    }


def comment_out(lines: Iterable[str]) -> list[str]:
    """``lines``, each commented out."""
    return [f"# {line}" for line in lines]


def render_key_line(key: str, value: Any) -> str:
    """The commented-out line giving ``key`` its ``value``, as TOML, a table inline."""
    return f"# {key} = {_itemize(value).as_string()}"


def render_setting_line(key: str, value: Any) -> str:
    """The commented-out line giving ``key`` its ``value``, as :func:`render_key_line` writes it;
    unset, as TOML has no value for that, if it's ``None``."""
    return f"# {key}: unset" if value is None else render_key_line(key, value)


def _itemize(value: Any) -> Any:
    """``value`` as a TOML item, a table as an inline one, as a key's value is on its line."""
    if not isinstance(value, dict):
        return tomlkit.item(value)
    table = tomlkit.inline_table()
    table.update(value)
    return table


def describe_values(
    values: Mapping[str, Any],
    descriptions: Mapping[str, str],
    line: SettingLine = render_setting_line,
) -> list[str]:
    """Each of ``values``, by key, commented out under its line of ``descriptions``, its own
    line written by ``line``, by default :func:`render_setting_line`."""
    return [
        text
        for key, value in values.items()
        for text in (f"# {descriptions[key]}", line(key, value))
    ]


def render_example_table(
    description: str,
    header: str,
    example: BaseModel | VerificationStep,
    descriptions: Mapping[str, str] | None = None,
) -> list[str]:
    """The table under ``header`` that sets the fields ``example`` does, under ``description``,
    each field under its line of ``descriptions``, by default its model's own. A dataclass
    doesn't say which fields were set, so those it holds at their defaults are left out."""
    values = TypeAdapter(type(example)).dump_python(
        example,
        mode="json",
        exclude_unset=True,
        exclude_defaults=not isinstance(example, BaseModel),
    )
    return [
        f"# {description} {FOR_EXAMPLE}",
        f"# {header}",
        *describe_values(values, descriptions or describe_fields(type(example))),
    ]


def render_sections(sections: Iterable[Iterable[str]]) -> str:
    """The text of ``sections``, each a block of lines, a blank line between blocks and a newline
    at the end."""
    return "\n\n".join("\n".join(section) for section in sections) + "\n"


def write_rendered(path: Path, text: str) -> None:
    """Write ``text`` to ``path``, making its parent directories if they're missing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def choose_output_path(arguments: Sequence[str], default: Path) -> Path:
    """The path the command line's ``arguments`` name after the program's own, or ``default`` if
    they name none.

    Raises ``SystemExit`` after printing the usage when they ask for help, or name an option or
    more than one path, so that nothing is written under an option's name.
    """
    parser = ArgumentParser(description="Write the file to a path.")
    parser.add_argument(
        "path", nargs="?", type=Path, default=default, help=f"by default, {default}"
    )
    chosen: Path = parser.parse_args(arguments[1:]).path
    return chosen
