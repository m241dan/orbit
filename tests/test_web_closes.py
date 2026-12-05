"""The web app's close codes, in ``web/src/link/closes.ts``, are ``orbit.web.closes``' own."""

import re
from pathlib import Path

from orbit.web import closes

CLOSES_TS = Path(__file__).parent.parent / "web" / "src" / "link" / "closes.ts"

_EXPORTED_CODE = re.compile(r"^export const (\w+) = (\d+);$", re.MULTILINE)


def parse_codes(text: str) -> dict[str, int]:
    """The codes ``text``, a ``closes.ts``, exports, by name."""
    return {name: int(value) for name, value in _EXPORTED_CODE.findall(text)}


def python_codes() -> dict[str, int]:
    """The close codes ``orbit.web.closes`` defines, by name."""
    return {
        name: value
        for name, value in vars(closes).items()
        if name.isupper() and isinstance(value, int)
    }


def test_the_web_app_exports_every_close_code_orbit_web_closes_defines() -> None:
    assert parse_codes(CLOSES_TS.read_text()) == python_codes()


def test_a_close_code_changed_in_the_web_app_no_longer_matches() -> None:
    changed = CLOSES_TS.read_text().replace("= 4401;", "= 4400;")

    assert parse_codes(changed) != python_codes()


def test_a_close_code_missing_from_the_web_app_no_longer_matches() -> None:
    missing = CLOSES_TS.read_text().replace("export const UNREACHABLE_CLOSE", "const UNREACHABLE")

    assert parse_codes(missing) != python_codes()
