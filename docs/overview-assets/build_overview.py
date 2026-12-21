"""Assemble ``docs/overview.html`` from ``page.html`` and the artifacts it includes.

Run from the project's root as ``uv run python docs/overview-assets/build_overview.py``, after
``build-reference.py`` (the code reference), the orbit-tui repository's
``tools/capture_tui.py`` (the TUI screenshot, kept here as ``tui.svg``) and ``capture_web.py``
(the web app's screenshots, ``web.html``). Each
``<!-- @include NAME -->`` in the page is replaced by the file ``NAME`` beside it, so the page
comes out as one self-contained file.
"""

import re
from pathlib import Path

ASSETS = Path("docs/overview-assets")
"""Where the page's sources live."""

OUTPUT = Path("docs/overview.html")
"""Where the page goes."""

INCLUDE = re.compile(r"<!-- @include ([\w.-]+) -->")
"""An include marker, the file's name in the first group."""


def read_include(name: str) -> str:
    """The text of the source ``name``, less any XML declaration."""
    text = (ASSETS / name).read_text()
    return re.sub(r"^<\?xml[^>]*\?>\s*", "", text).strip()


def build_page() -> str:
    """The page with every include marker replaced by its file."""
    template = (ASSETS / "page.html").read_text()
    return INCLUDE.sub(lambda match: read_include(match.group(1)), template)


def main() -> None:
    """Write the page."""
    OUTPUT.write_text(build_page())


if __name__ == "__main__":
    main()
