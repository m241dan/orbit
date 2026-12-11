"""The web app's attachment kinds and limits, in ``web/src/link/attachments.ts``, are
``orbit.protocol.attachments``' own."""

import re
from pathlib import Path

from orbit.protocol import attachments

ATTACHMENTS_TS = Path(__file__).parent.parent / "web" / "src" / "link" / "attachments.ts"

_EXPORTED_NUMBER = re.compile(r"^export const (\w+) = ([\d_]+);$", re.MULTILINE)
_EXPORTED_LIST = re.compile(r"^export const (\w+) = \[([^\]]*)\] as const;$", re.MULTILINE)
_QUOTED = re.compile(r'"([^"]*)"')

type Constant = int | tuple[str, ...]


def parse_constants(text: str) -> dict[str, Constant]:
    """The numbers and lists of strings ``text``, an ``attachments.ts``, exports, by name."""
    numbers = {name: int(value) for name, value in _EXPORTED_NUMBER.findall(text)}
    lists = {name: tuple(_QUOTED.findall(items)) for name, items in _EXPORTED_LIST.findall(text)}
    return {**numbers, **lists}


def python_constants() -> dict[str, Constant]:
    """The limits and extension lists ``orbit.protocol.attachments`` defines, by name."""
    return {
        name: value
        for name, value in vars(attachments).items()
        if name.isupper() and not name.startswith("_") and isinstance(value, int | tuple)
    }


def test_the_web_app_exports_every_limit_and_extension_list_python_defines() -> None:
    assert parse_constants(ATTACHMENTS_TS.read_text()) == python_constants()


def test_a_limit_changed_in_the_web_app_no_longer_matches() -> None:
    changed = ATTACHMENTS_TS.read_text().replace("MAX_FILES = 5;", "MAX_FILES = 6;")

    assert parse_constants(changed) != python_constants()


def test_an_extension_dropped_from_the_web_app_no_longer_matches() -> None:
    dropped = ATTACHMENTS_TS.read_text().replace('".yaml", ', "")

    assert parse_constants(dropped) != python_constants()


def test_a_list_missing_from_the_web_app_no_longer_matches() -> None:
    missing = ATTACHMENTS_TS.read_text().replace(
        "export const PDF_EXTENSIONS", "const PDF_EXTENSIONS"
    )

    assert parse_constants(missing) != python_constants()
