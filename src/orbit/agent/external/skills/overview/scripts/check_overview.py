"""Check that a project's overview page is one self-contained HTML file holding the required core,
and list every problem with it.

Run as ``python check_overview.py [path]``, the path defaulting to ``docs/overview.html``. The
page passes when it exists, is at most 5,000,000 bytes, is UTF-8 HTML with a ``<title>``
outside inline SVG holding more than whitespace, has an element with each required id, and loads
nothing over the network: no ``http://``, ``https://`` or ``//`` URL in

- a ``src``, ``poster``, ``data`` or ``background`` attribute;
- any candidate of a ``srcset`` or ``imagesrcset``;
- an ``href`` or ``xlink:href`` on any element but ``<a>`` and ``<area>``, inline SVG's
  ``<image>``, ``<use>`` and ``<feImage>`` included;
- the URL of a ``<meta http-equiv="refresh">``'s ``content``, after its delay and a ``;``, ``,``
  or whitespace;
- a CSS ``url(...)`` or ``@import`` in a ``<style>`` or a ``style`` attribute, read with its
  escapes decoded.

Links out, ``<a href>`` and ``<area href>``, are allowed, and so are local paths, ``data:`` URIs
and ``#fragment`` references.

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

SOURCE_ATTRIBUTES = frozenset({"src", "poster", "data", "background"})
"""The attributes that load the one URL they hold, on any element."""

SOURCE_SET_ATTRIBUTES = frozenset({"srcset", "imagesrcset"})
"""The attributes that hold a comma-separated list of candidates, each loading its URL."""

REFERENCE_ATTRIBUTES = frozenset({"href", "xlink:href"})
"""The attributes that load the URL they hold on every element but a link out."""

LINKS_OUT = frozenset({"a", "area"})
"""The elements whose ``href`` is a link out, followed only when clicked."""

REFRESH_URL = re.compile(
    r"""^\s*[\d.]+(?:\s*[;,]\s*|\s+)(?:url\s*=\s*)?['"]?([^'"]*)""", re.IGNORECASE
)
"""The URL in a meta refresh's ``content``, in the first group: what follows its delay and the
``;``, ``,`` or whitespace that separates them, as browsers read it."""

CSS_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))", re.DOTALL)
"""A CSS escape: up to six hex digits in the first group, or the escaped character in the
second."""

MAX_CODE_POINT = 0x10FFFF
"""The largest Unicode code point."""

SURROGATES = range(0xD800, 0xE000)
"""The code points reserved for UTF-16 surrogates, which name no character."""

CSS_SOURCES = (
    re.compile(r"""url\(\s*['"]?([^'")\s]*)""", re.IGNORECASE),
    re.compile(r"""@import\s+['"]([^'"]*)""", re.IGNORECASE),
)
"""What CSS loads, each URL in the first group: a ``url(...)``, and an ``@import`` of a string."""

type Tag = tuple[str, dict[str, str]]
"""A start tag: its name, and its attributes' values by name, empty for one without a value."""


class PageReader(HTMLParser):
    """The start tags of a page, the text of its ``<style>`` elements and the text of its
    ``<title>`` elements outside inline SVG, gathered as it's fed."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[Tag] = []
        self.styles: list[str] = []
        self.titles: list[str] = []
        self.open_tag: str | None = None
        self.svg_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record the start tag ``tag`` with its ``attrs``, and count an ``<svg>`` as one more
        level of inline SVG."""
        self.tags.append((tag, {name: value or "" for name, value in attrs}))
        self.open_tag = tag
        self.svg_depth += 1 if tag == "svg" else 0

    def handle_endtag(self, tag: str) -> None:
        """Note that the last tag opened is closed, and that a ``</svg>`` leaves one level of
        inline SVG."""
        self.open_tag = None
        self.svg_depth -= 1 if tag == "svg" and self.svg_depth > 0 else 0

    def handle_data(self, data: str) -> None:
        """Record ``data`` as style text when it's inside a ``<style>``, and as title text when
        it's inside a ``<title>`` outside inline SVG."""
        if self.open_tag == "style":
            self.styles.append(data)
        if self.open_tag == "title" and self.svg_depth == 0:
            self.titles.append(data)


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
    titled = any(text.strip() for text in page.titles)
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
    """Each URL the start tag ``tag`` with ``attrs`` loads, with the name of the attribute holding
    it, in the attributes' order and then a meta refresh's."""
    loads = [
        (name, url)
        for name, value in attrs.items()
        for url in read_attribute_urls(tag, name, value)
    ]
    return [*loads, *list_refresh_sources(tag, attrs)]


def read_attribute_urls(tag: str, name: str, value: str) -> list[str]:
    """The URLs the attribute ``name`` with ``value`` loads on the element ``tag``: its value for
    a source, or for a reference on anything but a link out, and each candidate's URL for a
    source set."""
    if name in SOURCE_ATTRIBUTES:
        return [value]
    if name in SOURCE_SET_ATTRIBUTES:
        return split_source_set(value)
    if name in REFERENCE_ATTRIBUTES and tag not in LINKS_OUT:
        return [value]
    return []


def split_source_set(value: str) -> list[str]:
    """The URL of each comma-separated candidate in the ``srcset``-style ``value``."""
    return [words[0] for words in (candidate.split() for candidate in value.split(",")) if words]


def list_refresh_sources(tag: str, attrs: dict[str, str]) -> list[tuple[str, str]]:
    """The URL a ``<meta http-equiv="refresh">`` with ``attrs`` loads, named by its ``content``
    attribute, or nothing for any other start tag ``tag`` or a refresh without one."""
    refreshes = tag == "meta" and attrs.get("http-equiv", "").strip().lower() == "refresh"
    match = REFRESH_URL.search(attrs.get("content", "")) if refreshes else None
    return [("content", match.group(1))] if match else []


def find_css_urls(css: str) -> Iterator[str]:
    """Each URL the CSS ``css`` loads, through ``url(...)`` or ``@import``, with its escapes
    decoded."""
    decoded = CSS_ESCAPE.sub(decode_css_escape, css)
    for pattern in CSS_SOURCES:
        yield from (match.group(1) for match in pattern.finditer(decoded))


def decode_css_escape(escape: re.Match[str]) -> str:
    """The character the CSS ``escape`` stands for: the code point its hex digits name, U+FFFD
    for one naming no character, or the character it escapes."""
    digits = escape.group(1)
    return escape.group(2) if digits is None else read_code_point(int(digits, 16))


def read_code_point(code: int) -> str:
    """The character ``code`` names, or U+FFFD when it names none: zero, a surrogate, or past
    the last code point."""
    named = 0 < code <= MAX_CODE_POINT and code not in SURROGATES
    return chr(code) if named else "\ufffd"


if __name__ == "__main__":
    sys.exit(main(sys.argv))
