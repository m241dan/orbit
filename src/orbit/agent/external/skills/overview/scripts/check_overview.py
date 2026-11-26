"""Check that a project's overview page is one self-contained HTML file holding the required core,
and list every problem with it.

Run as ``python check_overview.py [path]``, the path defaulting to ``docs/overview.html``. The
page passes when it exists, is at most 5,000,000 bytes, is UTF-8 HTML with a ``<title>``
outside inline SVG holding more than whitespace, has an element with each required id, and loads
nothing over the network: no remote URL in

- a ``src``, ``poster``, ``data`` or ``background`` attribute;
- any candidate of a ``srcset`` or ``imagesrcset``;
- an ``href`` or ``xlink:href`` on any element but ``<a>`` and ``<area>``, inline SVG's
  ``<image>``, ``<use>`` and ``<feImage>`` included;
- the URL of a ``<meta http-equiv="refresh">``'s ``content``, after its delay and a ``;``, ``,``
  or whitespace;
- a CSS ``url(...)``, ``@import`` or string argument of ``image-set()`` or
  ``-webkit-image-set()``, in a ``<style>``, a ``style`` attribute or an SVG presentation
  attribute that may name a resource (``fill``, ``stroke``, ``filter``, ``mask``,
  ``clip-path``, ``marker-start``, ``marker-mid`` or ``marker-end``), read with its escapes
  decoded;
- a ``<script>``'s static imports and re-exports: ``import … from "<url>"``, ``import "<url>"``,
  ``import("<url>")`` and ``export … from "<url>"``, the specifier in single or double quotes or
  in backticks without a ``${``, with comments allowed between the tokens, read with its escapes
  (``\\xXX``, ``\\uXXXX``, ``\\u{…}``, legacy octal and line continuations) decoded and
  reported decoded;
- a URL value in a ``<script type="importmap">``'s JSON, under ``imports`` or in one of its
  ``scopes``;
- the page an ``<iframe srcdoc>`` holds, checked the same way.

Only those static forms of a script are read: a URL a script builds, decodes or fetches at run
time isn't found, so a page's scripts mustn't fetch from the network at all. A form written
inside a comment or another string counts too, though a comment between one form's own tokens
is read past.

A URL is judged as a browser parses it: stripped of C0 controls and spaces at either end, with
tabs and newlines removed and backslashes read as slashes, it's remote when it starts with
``//`` or its scheme is ``http`` or ``https``, with or without slashes, so ``ht&#9;tps://``,
``\\\\host/`` and ``https:host/`` all count. A problem names the URL as written, less the
characters a browser ignores in it.

Links out, ``<a href>`` and ``<area href>``, are allowed, and so are local paths, ``data:`` URIs
and ``#fragment`` references.

Exits 0 when the page passes, and otherwise 1, printing one ``<path>: <problem>`` line per
problem. It uses Python's standard library alone, so it runs without orbit.
"""

import json
import re
import sys
from collections.abc import Iterator, Sequence
from html.parser import HTMLParser
from itertools import accumulate, takewhile, tee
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

REMOTE = re.compile(r"https?:|//", re.IGNORECASE)
"""The start of a parsed URL that loads over the network: an http or https one, with or without
slashes, or a scheme-relative one."""

URL_EDGES = "".join(chr(code) for code in range(0x21))
"""The C0 control characters and the space, which a browser strips from either end of a URL."""

URL_IGNORED = str.maketrans(dict.fromkeys("\t\n\r"))
"""Tab, line feed and carriage return, which a browser removes from anywhere in a URL."""

URL_SLASHES = str.maketrans("\\", "/")
"""The backslash, which a browser reads as a slash in an http, https or file URL."""

SOURCE_ATTRIBUTES = frozenset({"src", "poster", "data", "background"})
"""The attributes that load the one URL they hold, on any element."""

SOURCE_SET_ATTRIBUTES = frozenset({"srcset", "imagesrcset"})
"""The attributes that hold a comma-separated list of candidates, each loading its URL."""

REFERENCE_ATTRIBUTES = frozenset({"href", "xlink:href"})
"""The attributes that load the URL they hold on every element but a link out."""

PRESENTATION_ATTRIBUTES = frozenset(
    {
        "fill",
        "stroke",
        "filter",
        "mask",
        "clip-path",
        "marker-start",
        "marker-mid",
        "marker-end",
        "cursor",
    }
)
"""The SVG presentation attributes whose CSS value may name a resource document by ``url(...)``,
read as CSS on any element."""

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
    re.compile(r"""url\(\s*['"]?([^'")]*)""", re.IGNORECASE),
    re.compile(r"""@import\s+['"]([^'"]*)""", re.IGNORECASE),
)
"""What CSS loads, each URL in the first group: a ``url(...)``, and an ``@import`` of a string.
An unquoted ``url(...)`` runs to its ``)``, since a decoded escape may have put a tab in it."""

IMAGE_SET = re.compile(r"image-set\(", re.IGNORECASE)
"""The opening of an ``image-set()`` or ``-webkit-image-set()``, its arguments following it."""

IMAGE_SET_TOKEN = re.compile(r""""(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<open>\()|\)""")
"""A token in an ``image-set()``'s arguments: a string, its text in the ``double`` or ``single``
group, an opening parenthesis in the ``open`` group, or a closing one."""

JS_GAP = r"(?:\s|/\*[\s\S]*?\*/|//[^\n\r\u2028\u2029]*+)*+"
"""Whitespace and comments between a script's tokens, ``/* … */`` and ``// …`` alike."""

JS_FROM = r"(?:[\w$*{}\s,]|/\*[\s\S]*?\*/|//[^\n\r\u2028\u2029]*+)*?(?<![\w$])from" + JS_GAP
"""The bindings of an import or re-export up to its ``from`` and the gap after it, such as
`` * as ns from `` or `` { a /* b */ } from ``."""

JS_STRING = (
    r""""(?:\\(?:\r\n|[\s\S])|[^"\\\n\r])*"|'(?:\\(?:\r\n|[\s\S])|[^'\\\n\r])*'"""
    r"|`(?:\\[\s\S]|\$(?!\{)|[^`\\$])*`"
)
"""A script's string literal with its quotes: in double or single quotes, line continuations
included, or in backticks without a ``${`` substitution."""

SCRIPT_IMPORT = re.compile(
    rf"(?<![\w$.])(?:import(?![\w$]){JS_GAP}(?:\({JS_GAP}|{JS_FROM})?|export(?![\w$]){JS_FROM})"
    rf"(?P<literal>{JS_STRING})"
)
"""A static import or re-export in a script, its specifier's literal in the ``literal`` group:
``import … from "<url>"``, ``import "<url>"``, ``import("<url>")`` and ``export … from
"<url>"``, with comments allowed between the tokens."""

JS_ESCAPE = re.compile(
    r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|u\{([0-9a-fA-F]+)\}"
    r"|([0-3][0-7]{0,2}|[4-7][0-7]?)|(\r\n|[\s\S]))"
)
"""An escape in a script's string: the hex digits of a ``\\xXX``, ``\\uXXXX`` or ``\\u{…}`` in the
first, second or third group, the digits of a legacy octal escape in the fourth, or the escaped
character, a line terminator included, in the fifth."""

JS_CHARACTER_ESCAPES = {
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\n": "",
    "\r": "",
    "\r\n": "",
    "\u2028": "",
    "\u2029": "",
}
"""What a script's escaped character stands for where it isn't itself: a control character, or
nothing for a line continuation."""

type Tag = tuple[str, dict[str, str]]
"""A start tag: its name, and its attributes' values by name, empty for one without a value."""

type Script = tuple[str, str]
"""A ``<script>``: its ``type`` attribute, empty without one, and its text."""


class PageReader(HTMLParser):
    """The start tags of a page, the text of its ``<style>`` elements, its ``<script>`` elements
    with their types, and the text of its ``<title>`` elements outside inline SVG, gathered as
    it's fed."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[Tag] = []
        self.styles: list[str] = []
        self.scripts: list[Script] = []
        self.titles: list[str] = []
        self.open_tag: str | None = None
        self.svg_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record the start tag ``tag`` with its ``attrs``, start a script for a ``<script>``,
        and count an ``<svg>`` as one more level of inline SVG."""
        values = {name: value or "" for name, value in attrs}
        self.tags.append((tag, values))
        self.open_tag = tag
        self.svg_depth += 1 if tag == "svg" else 0
        if tag == "script":
            self.scripts.append((values.get("type", ""), ""))

    def handle_endtag(self, tag: str) -> None:
        """Note that the last tag opened is closed, and that a ``</svg>`` leaves one level of
        inline SVG."""
        self.open_tag = None
        self.svg_depth -= 1 if tag == "svg" and self.svg_depth > 0 else 0

    def handle_data(self, data: str) -> None:
        """Record ``data`` as style text when it's inside a ``<style>``, as the open script's
        text when it's inside a ``<script>``, and as title text when it's inside a ``<title>``
        outside inline SVG."""
        if self.open_tag == "style":
            self.styles.append(data)
        if self.open_tag == "script":
            kind, text = self.scripts[-1]
            self.scripts[-1] = (kind, text + data)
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
    """The start tags, style text, scripts and title text of the page ``text``."""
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
        *find_network_loads(page),
        *(f"has no element with id {name}" for name in REQUIRED_IDS if name not in ids),
    ]


def find_network_loads(page: PageReader) -> list[str]:
    """Each load over the network in ``page``, as a problem: its attributes' first, then its
    CSS's, then its scripts'."""
    return [*find_attribute_loads(page), *find_css_loads(page), *find_script_loads(page)]


def find_attribute_loads(page: PageReader) -> list[str]:
    """Each load over the network by the start tags in ``page``, in order, as a problem."""
    return [problem for tag, attrs in page.tags for problem in find_tag_loads(tag, attrs)]


def find_tag_loads(tag: str, attrs: dict[str, str]) -> list[str]:
    """Each load over the network by the start tag ``tag`` with ``attrs``: each attribute's, as a
    problem naming its tag, its name and its URL, then each in the page its ``srcdoc`` holds,
    as that page's problem in the ``srcdoc``."""
    sources = [
        f"<{tag} {name}> loads {show_url(url)} from the network"
        for name, url in list_sources(tag, attrs)
        if is_remote(url)
    ]
    framed = find_network_loads(read_tags(attrs["srcdoc"])) if "srcdoc" in attrs else []
    return [*sources, *(f"in <{tag} srcdoc>, {problem}" for problem in framed)]


def find_css_loads(page: PageReader) -> list[str]:
    """Each URL the CSS in ``page`` loads over the network, as a problem naming where: the
    ``<style>`` elements' first, then the ``style`` attributes', then the SVG presentation
    attributes'."""
    return [
        f"CSS in {where} loads {show_url(url)} from the network"
        for where, css in list_styles(page)
        for url in find_css_urls(css)
        if is_remote(url)
    ]


def find_script_loads(page: PageReader) -> list[str]:
    """Each URL the scripts in ``page`` import over the network, in script order, as a problem
    naming it."""
    return [
        f"<script> imports {show_url(url)} from the network"
        for script in page.scripts
        for url in find_script_urls(script)
        if is_remote(url)
    ]


def find_script_urls(script: Script) -> list[str]:
    """The URLs ``script`` imports: an import map's URL values, or another script's static
    imports."""
    kind, text = script
    return find_import_map_urls(text) if kind.strip().lower() == "importmap" else find_imports(text)


def find_imports(js: str) -> list[str]:
    """The specifier of each static import or re-export in the script ``js``, in order, with its
    escapes decoded: ``import … from "<url>"``, ``import "<url>"``, ``import("<url>")`` and
    ``export … from "<url>"``."""
    return [decode_js_string(match["literal"][1:-1]) for match in SCRIPT_IMPORT.finditer(js)]


def decode_js_string(text: str) -> str:
    """The value of the script string literal whose text between its quotes is ``text``: its
    escapes decoded, a surrogate pair read as the character it names and a lone surrogate as
    U+FFFD."""
    decoded = JS_ESCAPE.sub(decode_js_escape, text)
    return decoded.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def decode_js_escape(escape: re.Match[str]) -> str:
    """The text the script string's ``escape`` stands for: the code point its hex or octal digits
    name, U+FFFD for one past the last code point, a control character, nothing for a line
    continuation, or the character it escapes."""
    hex_digits = escape.group(1) or escape.group(2) or escape.group(3)
    if hex_digits is not None:
        code = int(hex_digits, 16)
        return chr(code) if code <= MAX_CODE_POINT else "\ufffd"
    octal_digits = escape.group(4)
    if octal_digits is not None:
        return chr(int(octal_digits, 8))
    return JS_CHARACTER_ESCAPES.get(escape.group(5), escape.group(5))


def find_import_map_urls(text: str) -> list[str]:
    """The URL values of the import map ``text``: under its ``imports``, then in each of its
    ``scopes``, or none when it isn't a JSON object."""
    try:
        import_map: object = json.loads(text)
    except ValueError:
        return []
    return [
        url
        for mapping in list_import_mappings(import_map)
        for url in mapping.values()
        if isinstance(url, str)
    ]


def list_import_mappings(import_map: object) -> list[dict[object, object]]:
    """The mappings of names to URLs in the parsed ``import_map``: its ``imports``, then each of
    its ``scopes``, leaving out any that isn't an object."""
    sections = import_map if isinstance(import_map, dict) else {}
    scopes = sections.get("scopes")
    scoped = list(scopes.values()) if isinstance(scopes, dict) else []
    return [mapping for mapping in [sections.get("imports"), *scoped] if isinstance(mapping, dict)]


def is_remote(url: str) -> bool:
    """Whether ``url`` loads over the network, judged on it as a browser parses it."""
    return REMOTE.match(parse_url(url)) is not None


def parse_url(url: str) -> str:
    """``url`` as a browser's URL parser reads it: stripped of C0 controls and spaces at either
    end, with tabs and newlines removed and backslashes read as slashes."""
    return show_url(url).translate(URL_SLASHES)


def show_url(url: str) -> str:
    """``url`` as written, less what a browser ignores in it: the C0 controls and spaces at either
    end, and tabs and newlines anywhere, so a problem naming it stays on one line."""
    return url.strip(URL_EDGES).translate(URL_IGNORED)


def list_styles(page: PageReader) -> list[tuple[str, str]]:
    """Each piece of CSS in ``page`` with where it is: the ``<style>`` elements' first, then the
    ``style`` attributes', each named by its tag, then the SVG presentation attributes', in tag
    and then attribute order, each named by its tag and attribute, such as ``<rect fill>``."""
    styles = [("<style>", style) for style in page.styles]
    inline = [(f"<{tag} style>", attrs["style"]) for tag, attrs in page.tags if "style" in attrs]
    return [*styles, *inline, *list_presentation_styles(page)]


def list_presentation_styles(page: PageReader) -> list[tuple[str, str]]:
    """Each SVG presentation attribute's CSS in ``page``, in tag and then attribute order, named
    by its tag and attribute, such as ``<rect fill>``."""
    return [
        (f"<{tag} {name}>", value)
        for tag, attrs in page.tags
        for name, value in attrs.items()
        if name in PRESENTATION_ATTRIBUTES
    ]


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
    """Each URL the CSS ``css`` loads, with its escapes decoded: through ``url(...)``, then
    ``@import``, then a string argument of an ``image-set()``."""
    decoded = CSS_ESCAPE.sub(decode_css_escape, css)
    for pattern in CSS_SOURCES:
        yield from (match.group(1) for match in pattern.finditer(decoded))
    yield from find_image_set_urls(decoded)


def find_image_set_urls(css: str) -> list[str]:
    """The string arguments of each ``image-set()`` or ``-webkit-image-set()`` in the decoded CSS
    ``css``, leaving out the strings inside its functions, such as ``url("…")``, which
    ``CSS_SOURCES`` finds."""
    return [
        text
        for image_set in IMAGE_SET.finditer(css)
        for text in read_image_set_strings(css, image_set.end())
    ]


def read_image_set_strings(css: str, start: int) -> list[str]:
    """The strings at the top level of the ``image-set()`` arguments starting at ``start`` in the
    CSS ``css``, up to its closing ``)`` or the end of the CSS, past the strings and functions,
    however deeply nested, within them."""
    tokens, changes = tee(IMAGE_SET_TOKEN.finditer(css, start))
    depths = accumulate((measure_depth_change(token) for token in changes), initial=1)
    inside = takewhile(lambda pair: pair[1] > 0, zip(tokens, depths, strict=False))
    return [
        text
        for token, depth in inside
        if depth == 1
        for text in (token["double"], token["single"])
        if text is not None
    ]


def measure_depth_change(token: re.Match[str]) -> int:
    """How ``token`` changes the depth of parentheses: one deeper for an opening one, one
    shallower for a closing one, and none for a string."""
    if token["open"] is not None:
        return 1
    return 0 if token["double"] is not None or token["single"] is not None else -1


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
