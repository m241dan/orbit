"""Reading the protocol's concepts in ``docs/protocol/``: one concept's text, a section of it, and
every concept's text together."""

import re
from pathlib import Path

PROTOCOL_DOCS = Path(__file__).parent.parent / "docs" / "protocol"
"""The protocol area of the docs bundle, one concept per file beside its ``index.md``."""
HEADING = re.compile(r"^(#{1,6}) (.+)$", re.MULTILINE)


def read_concept(name: str, directory: Path = PROTOCOL_DOCS) -> str:
    """The text of the concept file ``name`` in ``directory``."""
    return (directory / name).read_text(encoding="utf-8")


def read_concepts(directory: Path = PROTOCOL_DOCS) -> str:
    """The text of every concept in ``directory``, in name order, its index left out."""
    concepts = sorted(path for path in directory.glob("*.md") if path.name != "index.md")
    return "\n\n".join(path.read_text(encoding="utf-8") for path in concepts)


def find_heading(headings: list[re.Match[str]], title: str) -> re.Match[str]:
    """The first of ``headings`` titled ``title``; raises ``LookupError`` when there's none."""
    found = next((heading for heading in headings if heading.group(2) == title), None)
    if found is None:
        raise LookupError(f"no heading {title!r}")
    return found


def find_section(markdown: str, title: str) -> str:
    """The text under ``markdown``'s heading ``title``, of any level, up to the next heading of
    that level or above; raises ``LookupError`` when there's no such heading."""
    headings = list(HEADING.finditer(markdown))
    start = find_heading(headings, title)
    level = len(start.group(1))
    ends = (
        heading.start()
        for heading in headings
        if heading.start() > start.end() and len(heading.group(1)) <= level
    )
    return markdown[start.end() : next(ends, len(markdown))]
