"""Check that a project's overview page is one self-contained HTML file holding the required core,
and list every problem with it.

Run as ``python check_overview.py [path]``, the path defaulting to ``docs/overview.html``. The
page passes when it exists, is at most 5,000,000 bytes, is UTF-8 HTML with a ``<title>``, has an
element with each required id, and loads nothing over the network: no ``http://``, ``https://``
or ``//`` URL in a ``src`` attribute, in a ``<link>``'s ``href``, or in a CSS ``url(...)`` or
``@import`` in a ``<style>`` or a ``style`` attribute. Links out, such as ``<a href>``, are allowed.

Exits 0 when the page passes, and otherwise 1, printing one ``<path>: <problem>`` line per
problem. It uses Python's standard library alone, so it runs without orbit.
"""

import re
import sys
from collections.abc import Iterator, Sequence
from html.parser import HTMLParser
from pathlib import Path

DEFAULT_PATH = "docs/overview.html"
"""The page checked when none is named, relative to the project's root."""

MAX_BYTES = 5_000_000
"""The most bytes the page may hold."""

REQUIRED_IDS = (
    "overview-what",
    "overview-features",
    "overview-architecture",
    "overview-layout",
    "overview-reference",
    "overview-start",
    "overview-nav",
    "overview-present",
)
"""The ids of the required core's elements, in the order they're reported missing."""

REMOTE = re.compile(r"\s*(?:https?:)?//", re.IGNORECASE)
"""The start of a URL that loads over the network: an http or https one, or a scheme-relative
one."""

CSS_SOURCES = (
    re.compile(r"""url\(\s*['"]?([^'")\s]*)""", re.IGNORECASE),
    re.compile(r"""@import\s+['"]([^'"]*)""", re.IGNORECASE),
)
"""What CSS loads, each URL in the first group: a ``url(...)``, and an ``@import`` of a string."""

type Tag = tuple[str, dict[str, str]]
"""A start tag: its name, and its attributes' values by name, empty for one without a value."""


class PageReader(HTMLParser):
    """The start tags of a page and the text of its ``<style>`` elements, gathered as it's fed."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[Tag] = []
        self.styles: list[str] = []
        self.open_tag: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record the start tag ``tag`` with its ``attrs``."""
        self.tags.append((tag, {name: value or "" for name, value in attrs}))
        self.open_tag = tag

    def handle_endtag(self, tag: str) -> None:
        """Note that the last tag opened is closed."""
        self.open_tag = None

    def handle_data(self, data: str) -> None:
        """Record ``data`` as style text when it's inside a ``<style>``."""
        if self.open_tag == "style":
            self.styles.append(data)


def main(argv: Sequence[str]) -> int:
    """Check the page ``argv`` names after the program's name, or ``docs/overview.html``, print
    each problem, and return the exit status: 0 with none, 1 with any."""
    path = Path(argv[1] if len(argv) > 1 else DEFAULT_PATH)
    problems = check_page(path)
    for problem in problems:
        print(f"{path}: {problem}")
    return 1 if problems else 0


def check_page(path: Path) -> list[str]:
    """Each problem with the page at ``path``, starting with its being missing or unreadable."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return ["not found"]
    except OSError as error:
        return [f"couldn't be read: {error.strerror}"]
    return find_problems(data)


def find_problems(data: bytes) -> list[str]:
    """Each problem with the page ``data``: its size, its not being UTF-8, and those with its
    HTML."""
    size = (
        [f"is {len(data):,} bytes, over the {MAX_BYTES:,}-byte cap"]
        if len(data) > MAX_BYTES
        else []
    )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [*size, "isn't UTF-8 text"]
    return [*size, *find_html_problems(read_tags(text))]


def read_tags(text: str) -> PageReader:
    """The start tags and style text of the page ``text``."""
    reader = PageReader()
    reader.feed(text)
    reader.close()
    return reader


def find_html_problems(page: PageReader) -> list[str]:
    """Each problem with the HTML ``page``: no title, a network load, and a missing id, in that
    order."""
    titled = any(tag == "title" for tag, _ in page.tags)
    ids = {attrs.get("id") for _, attrs in page.tags}
    return [
        *([] if titled else ["has no <title>"]),
        *find_attribute_loads(page),
        *find_css_loads(page),
        *(f"has no element with id {name}" for name in REQUIRED_IDS if name not in ids),
    ]


def find_attribute_loads(page: PageReader) -> list[str]:
    """Each attribute in ``page`` that loads over the network, in order, as a problem naming its
    tag, its name and its URL."""
    return [
        f"<{tag} {name}> loads {url.strip()} from the network"
        for tag, attrs in page.tags
        for name, url in list_sources(tag, attrs)
        if REMOTE.match(url)
    ]


def find_css_loads(page: PageReader) -> list[str]:
    """Each URL the CSS in ``page`` loads over the network, as a problem naming where: the
    ``<style>`` elements' first, then the ``style`` attributes'."""
    return [
        f"CSS in {where} loads {url} from the network"
        for where, css in list_styles(page)
        for url in find_css_urls(css)
        if REMOTE.match(url)
    ]


def list_styles(page: PageReader) -> list[tuple[str, str]]:
    """Each piece of CSS in ``page`` with where it is: the ``<style>`` elements' first, then the
    ``style`` attributes', each named by its tag."""
    styles = [("<style>", style) for style in page.styles]
    inline = [(f"<{tag} style>", attrs["style"]) for tag, attrs in page.tags if "style" in attrs]
    return [*styles, *inline]


def list_sources(tag: str, attrs: dict[str, str]) -> list[tuple[str, str]]:
    """Each attribute of the start tag ``tag`` that loads what it names, with its value: ``src``
    on any element, and ``href`` on a ``<link>``."""
    names = ("src", "href") if tag == "link" else ("src",)
    return [(name, attrs[name]) for name in names if name in attrs]


def find_css_urls(css: str) -> Iterator[str]:
    """Each URL the CSS ``css`` loads, through ``url(...)`` or ``@import``."""
    for pattern in CSS_SOURCES:
        yield from (match.group(1) for match in pattern.finditer(css))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
