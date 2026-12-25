import json
import re
import sys
from collections.abc import Iterator, Sequence
from html.parser import HTMLParser
from itertools import accumulate, takewhile, tee
from pathlib import Path

DEFAULT_PATH = "docs/overview.html"

MAX_OVERVIEW_BYTES = 5_000_000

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

REMOTE = re.compile(r"https?:|//", re.IGNORECASE)

URL_EDGES = "".join(chr(code) for code in range(0x21))

URL_IGNORED = str.maketrans(dict.fromkeys("\t\n\r"))

URL_SLASHES = str.maketrans("\\", "/")

SOURCE_ATTRIBUTES = frozenset({"src", "poster", "data", "background"})

SOURCE_SET_ATTRIBUTES = frozenset({"srcset", "imagesrcset"})

REFERENCE_ATTRIBUTES = frozenset({"href", "xlink:href"})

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

LINKS_OUT = frozenset({"a", "area"})

REFRESH_URL = re.compile(
    r"""^\s*[\d.]+(?:\s*[;,]\s*|\s+)(?:url\s*=\s*)?['"]?([^'"]*)""", re.IGNORECASE
)

CSS_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))", re.DOTALL)

MAX_CODE_POINT = 0x10FFFF

SURROGATES = range(0xD800, 0xE000)

CSS_SOURCES = (
    re.compile(r"""url\(\s*['"]?([^'")]*)""", re.IGNORECASE),
    re.compile(r"""@import\s+['"]([^'"]*)""", re.IGNORECASE),
)

IMAGE_SET = re.compile(r"image-set\(", re.IGNORECASE)

IMAGE_SET_TOKEN = re.compile(r""""(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<open>\()|\)""")

JS_GAP = r"(?:\s|/\*[\s\S]*?\*/|//[^\n\r\u2028\u2029]*+)*+"

JS_FROM = r"(?:[\w$*{}\s,]|/\*[\s\S]*?\*/|//[^\n\r\u2028\u2029]*+)*?(?<![\w$])from" + JS_GAP

JS_STRING = (
    r""""(?:\\(?:\r\n|[\s\S])|[^"\\\n\r])*"|'(?:\\(?:\r\n|[\s\S])|[^'\\\n\r])*'"""
    r"|`(?:\\[\s\S]|\$(?!\{)|[^`\\$])*`"
)

SCRIPT_IMPORT = re.compile(
    rf"(?<![\w$.])(?:import(?![\w$]){JS_GAP}(?:\({JS_GAP}|{JS_FROM})?|export(?![\w$]){JS_FROM})"
    rf"(?P<literal>{JS_STRING})"
)

JS_ESCAPE = re.compile(
    r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|u\{([0-9a-fA-F]+)\}"
    r"|([0-3][0-7]{0,2}|[4-7][0-7]?)|(\r\n|[\s\S]))"
)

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

type Tag = tuple[str, dict[str, str]]

type Script = tuple[str, str]


class PageReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[Tag] = []
        self.styles: list[str] = []
        self.scripts: list[Script] = []
        self.titles: list[str] = []
        self.open_tag: str | None = None
        self.svg_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        self.tags.append((tag, values))
        self.open_tag = tag
        self.svg_depth += 1 if tag == "svg" else 0
        if tag == "script":
            self.scripts.append((values.get("type", ""), ""))

    def handle_endtag(self, tag: str) -> None:
        self.open_tag = None
        self.svg_depth -= 1 if tag == "svg" and self.svg_depth > 0 else 0

    def handle_data(self, data: str) -> None:
        if self.open_tag == "style":
            self.styles.append(data)
        if self.open_tag == "script":
            kind, text = self.scripts[-1]
            self.scripts[-1] = (kind, text + data)
        if self.open_tag == "title" and self.svg_depth == 0:
            self.titles.append(data)


def main(argv: Sequence[str]) -> int:
    path = Path(argv[1] if len(argv) > 1 else DEFAULT_PATH)
    problems = check_page(path)
    for problem in problems:
        print(f"{path}: {problem}")
    return 1 if problems else 0


def check_page(path: Path) -> list[str]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return ["not found"]
    except OSError as error:
        return [f"couldn't be read: {error.strerror}"]
    return find_problems(data)


def find_problems(data: bytes) -> list[str]:
    size = (
        [f"is {len(data):,} bytes, over the {MAX_OVERVIEW_BYTES:,}-byte cap"]
        if len(data) > MAX_OVERVIEW_BYTES
        else []
    )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [*size, "isn't UTF-8 text"]
    return [*size, *find_html_problems(read_tags(text))]


def read_tags(text: str) -> PageReader:
    reader = PageReader()
    reader.feed(text)
    reader.close()
    return reader


def find_html_problems(page: PageReader) -> list[str]:
    titled = any(text.strip() for text in page.titles)
    ids = {attrs.get("id") for _, attrs in page.tags}
    return [
        *([] if titled else ["has no <title>"]),
        *find_network_loads(page),
        *(f"has no element with id {name}" for name in REQUIRED_IDS if name not in ids),
    ]


def find_network_loads(page: PageReader) -> list[str]:
    return [*find_attribute_loads(page), *find_css_loads(page), *find_script_loads(page)]


def find_attribute_loads(page: PageReader) -> list[str]:
    return [problem for tag, attrs in page.tags for problem in find_tag_loads(tag, attrs)]


def find_tag_loads(tag: str, attrs: dict[str, str]) -> list[str]:
    sources = [
        f"<{tag} {name}> loads {show_url(url)} from the network"
        for name, url in list_sources(tag, attrs)
        if is_remote(url)
    ]
    framed = find_network_loads(read_tags(attrs["srcdoc"])) if "srcdoc" in attrs else []
    return [*sources, *(f"in <{tag} srcdoc>, {problem}" for problem in framed)]


def find_css_loads(page: PageReader) -> list[str]:
    return [
        f"CSS in {where} loads {show_url(url)} from the network"
        for where, css in list_styles(page)
        for url in find_css_urls(css)
        if is_remote(url)
    ]


def find_script_loads(page: PageReader) -> list[str]:
    return [
        f"<script> imports {show_url(url)} from the network"
        for script in page.scripts
        for url in find_script_urls(script)
        if is_remote(url)
    ]


def find_script_urls(script: Script) -> list[str]:
    kind, text = script
    return find_import_map_urls(text) if kind.strip().lower() == "importmap" else find_imports(text)


def find_imports(js: str) -> list[str]:
    return [decode_js_string(match["literal"][1:-1]) for match in SCRIPT_IMPORT.finditer(js)]


def decode_js_string(text: str) -> str:
    decoded = JS_ESCAPE.sub(decode_js_escape, text)
    return decoded.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def decode_js_escape(escape: re.Match[str]) -> str:
    hex_digits = escape.group(1) or escape.group(2) or escape.group(3)
    if hex_digits is not None:
        code = int(hex_digits, 16)
        return chr(code) if code <= MAX_CODE_POINT else "\ufffd"
    octal_digits = escape.group(4)
    if octal_digits is not None:
        return chr(int(octal_digits, 8))
    return JS_CHARACTER_ESCAPES.get(escape.group(5), escape.group(5))


def find_import_map_urls(text: str) -> list[str]:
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
    sections = import_map if isinstance(import_map, dict) else {}
    scopes = sections.get("scopes")
    scoped = list(scopes.values()) if isinstance(scopes, dict) else []
    return [mapping for mapping in [sections.get("imports"), *scoped] if isinstance(mapping, dict)]


def is_remote(url: str) -> bool:
    return REMOTE.match(parse_url(url)) is not None


def parse_url(url: str) -> str:
    return show_url(url).translate(URL_SLASHES)


def show_url(url: str) -> str:
    return url.strip(URL_EDGES).translate(URL_IGNORED)


def list_styles(page: PageReader) -> list[tuple[str, str]]:
    styles = [("<style>", style) for style in page.styles]
    inline = [(f"<{tag} style>", attrs["style"]) for tag, attrs in page.tags if "style" in attrs]
    return [*styles, *inline, *list_presentation_styles(page)]


def list_presentation_styles(page: PageReader) -> list[tuple[str, str]]:
    return [
        (f"<{tag} {name}>", value)
        for tag, attrs in page.tags
        for name, value in attrs.items()
        if name in PRESENTATION_ATTRIBUTES
    ]


def list_sources(tag: str, attrs: dict[str, str]) -> list[tuple[str, str]]:
    loads = [
        (name, url)
        for name, value in attrs.items()
        for url in read_attribute_urls(tag, name, value)
    ]
    return [*loads, *list_refresh_sources(tag, attrs)]


def read_attribute_urls(tag: str, name: str, value: str) -> list[str]:
    if name in SOURCE_ATTRIBUTES:
        return [value]
    if name in SOURCE_SET_ATTRIBUTES:
        return split_source_set(value)
    if name in REFERENCE_ATTRIBUTES and tag not in LINKS_OUT:
        return [value]
    return []


def split_source_set(value: str) -> list[str]:
    return [words[0] for words in (candidate.split() for candidate in value.split(",")) if words]


def list_refresh_sources(tag: str, attrs: dict[str, str]) -> list[tuple[str, str]]:
    refreshes = tag == "meta" and attrs.get("http-equiv", "").strip().lower() == "refresh"
    match = REFRESH_URL.search(attrs.get("content", "")) if refreshes else None
    return [("content", match.group(1))] if match else []


def find_css_urls(css: str) -> Iterator[str]:
    decoded = CSS_ESCAPE.sub(decode_css_escape, css)
    for pattern in CSS_SOURCES:
        yield from (match.group(1) for match in pattern.finditer(decoded))
    yield from find_image_set_urls(decoded)


def find_image_set_urls(css: str) -> list[str]:
    return [
        text
        for image_set in IMAGE_SET.finditer(css)
        for text in read_image_set_strings(css, image_set.end())
    ]


def read_image_set_strings(css: str, start: int) -> list[str]:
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
    if token["open"] is not None:
        return 1
    return 0 if token["double"] is not None or token["single"] is not None else -1


def decode_css_escape(escape: re.Match[str]) -> str:
    digits = escape.group(1)
    return escape.group(2) if digits is None else read_code_point(int(digits, 16))


def read_code_point(code: int) -> str:
    named = 0 < code <= MAX_CODE_POINT and code not in SURROGATES
    return chr(code) if named else "\ufffd"


if __name__ == "__main__":
    sys.exit(main(sys.argv))
