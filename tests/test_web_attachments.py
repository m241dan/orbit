"""The web app's attachment kinds and limits, in ``web/src/link/attachments.ts``, are
``orbit.protocol.attachments``' own, and its rules pass the cases in
``web/src/link/attachments.cases.json`` that the web app's tests check too."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from orbit.protocol import attachments
from orbit.protocol.attachments import (
    AttachmentCheck,
    AttachmentsRefused,
    check_names_and_sizes,
    check_role,
    word_size,
)

LINK = Path(__file__).parent.parent / "web" / "src" / "link"
ATTACHMENTS_TS = LINK / "attachments.ts"
CASES: dict[str, list[dict[str, Any]]] = json.loads((LINK / "attachments.cases.json").read_text())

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


def word_refusal(check: AttachmentCheck) -> str | None:
    """The reason ``check`` refuses with, or none when it accepts."""
    return check.reason if isinstance(check, AttachmentsRefused) else None


@pytest.mark.parametrize("case", CASES["sizes"], ids=lambda case: str(case["size"]))
def test_word_size_says_each_shared_size_as_the_web_app_does(case: dict[str, Any]) -> None:
    assert word_size(case["size"]) == case["words"]


@pytest.mark.parametrize("case", CASES["checks"], ids=lambda case: case["case"])
def test_check_names_and_sizes_gives_each_shared_check_the_web_app_gives(
    case: dict[str, Any],
) -> None:
    attached = [(each["name"], each["size"]) for each in case["attached"]]

    assert (
        word_refusal(check_names_and_sizes([*attached, (case["name"], case["size"])]))
        == (case["reason"])
    )


@pytest.mark.parametrize("case", CASES["roles"], ids=lambda case: case["role"])
def test_check_role_gives_each_shared_role_the_web_app_gives(case: dict[str, Any]) -> None:
    assert word_refusal(check_role(case["role"])) == case["refusal"]
