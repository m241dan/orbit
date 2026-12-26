import textwrap
from argparse import ArgumentParser
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import tomlkit
from pydantic import BaseModel, TypeAdapter

from orbit.agent.domain.config_update import FOR_EXAMPLE
from orbit.agent.domain.verification import VerificationStep

type SettingLine = Callable[[str, Any], str]

COMMENT_WIDTH = 100


def describe_fields(model: type[Any]) -> dict[str, str]:
    properties: dict[str, dict[str, Any]] = TypeAdapter(model).json_schema()["properties"]
    return {
        key: field["description"] for key, field in properties.items() if "description" in field
    }


def comment_out(lines: Iterable[str]) -> list[str]:
    return [f"# {line}" for line in lines]


def wrap_comment(text: str) -> list[str]:
    return comment_out(textwrap.wrap(text, COMMENT_WIDTH - len("# ")))


def render_key_line(key: str, value: Any) -> str:
    return f"# {key} = {_itemize(value).as_string()}"


def render_setting_line(key: str, value: Any) -> str:
    return f"# {key}: unset" if value is None else render_key_line(key, value)


def _itemize(value: Any) -> Any:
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
    return [
        text
        for key, value in values.items()
        for text in (*wrap_comment(descriptions[key]), line(key, value))
    ]


def render_example_table(
    description: str,
    header: str,
    example: BaseModel | VerificationStep,
    descriptions: Mapping[str, str] | None = None,
) -> list[str]:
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
    return "\n\n".join("\n".join(section) for section in sections) + "\n"


def write_rendered(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def choose_output_path(arguments: Sequence[str], default: Path) -> Path:
    """Raises ``SystemExit`` after printing the usage when ``arguments`` ask for help, or name an
    option or more than one path, so that nothing is written under an option's name."""
    parser = ArgumentParser(description="Write the file to a path.")
    parser.add_argument(
        "path", nargs="?", type=Path, default=default, help=f"by default, {default}"
    )
    chosen: Path = parser.parse_args(arguments[1:]).path
    return chosen
