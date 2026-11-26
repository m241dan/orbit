"""``overview``'s page checker, ``scripts/check_overview.py``: an overview page's size, title,
required ids and network loads, checked on temporary pages."""

import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

import pytest

from orbit.agent.external.skill_files import SKILL_DIRECTORY, read_skill_library

SCRIPT = Path(str(SKILL_DIRECTORY / "overview" / "scripts" / "check_overview.py"))
"""The page checker, as the ``overview`` skill ships it."""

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
"""The ids every overview page needs."""

MAX_BYTES = 5_000_000
"""The most bytes an overview page may hold."""

type Main = Callable[[Sequence[str]], int]
"""The checker's ``main``: the exit status for its command line."""


def load_main() -> Main:
    """The page checker's ``main``, run from its file's source rather than imported, so no
    bytecode cache lands in the skill's folder, which serves every file in it."""
    namespace: dict[str, object] = {"__name__": "check_overview"}
    exec(compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec"), namespace)
    main = namespace["main"]
    assert callable(main)
    return cast(Main, main)


MAIN = load_main()
"""The page checker's ``main``."""


def make_page(
    head: str = "<title>Demo</title>", body: str = "", ids: Sequence[str] = REQUIRED_IDS
) -> str:
    """A page with ``head`` in its head, an element for each of ``ids``, inline CSS and JS, a
    link out, and ``body`` at the end of its body."""
    sections = "".join(f'<section id="{name}"><h2>{name}</h2></section>\n' for name in ids)
    return (
        "<!doctype html>\n<html><head>"
        f"{head}<style>body {{ font: 16px sans-serif; background: url(data:,x); }}</style>"
        "</head><body>\n"
        f"{sections}"
        '<a href="https://example.com/project">Project</a>\n'
        "<script>document.title += '!';</script>\n"
        f"{body}</body></html>\n"
    )


def write_page(path: Path, text: str) -> Path:
    """``path``, holding ``text``."""
    path.write_text(text, encoding="utf-8")
    return path


def check(path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    """The checker's exit status on ``path`` and the lines it prints."""
    status = MAIN(["check_overview.py", str(path)])
    return status, capsys.readouterr().out.splitlines()


def test_a_page_with_every_id_a_title_and_inline_css_and_js_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = write_page(tmp_path / "overview.html", make_page())
    assert check(page, capsys) == (0, [])


def test_a_missing_page_fails_saying_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "overview.html"
    assert check(page, capsys) == (1, [f"{page}: not found"])


def test_a_page_that_cant_be_read_fails_saying_why(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = tmp_path / "overview.html"
    page.mkdir()
    status, printed = check(page, capsys)
    assert status == 1
    assert printed[0].startswith(f"{page}: couldn't be read: ")


def test_a_page_over_5_mb_fails_naming_its_size(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = make_page()
    padded = make_page(body=f"<!-- {'x' * (MAX_BYTES - len(text) - 9)} -->\n")
    page = write_page(tmp_path / "overview.html", padded)
    assert check(page, capsys) == (
        1,
        [f"{page}: is 5,000,001 bytes, over the 5,000,000-byte cap"],
    )


def test_an_oversized_page_lists_its_size_before_its_html_problems(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = make_page(head="")
    padded = make_page(head="", body=f"<!-- {'x' * (MAX_BYTES - len(text) - 9)} -->\n")
    page = write_page(tmp_path / "overview.html", padded)
    assert check(page, capsys) == (
        1,
        [
            f"{page}: is 5,000,001 bytes, over the 5,000,000-byte cap",
            f"{page}: has no <title>",
        ],
    )


def test_an_oversized_page_that_isnt_utf8_lists_its_size_and_its_encoding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = make_page()
    padded = make_page(body=f"<!-- {'x' * (MAX_BYTES - len(text) - 10)} -->\n")
    page = tmp_path / "overview.html"
    page.write_bytes(padded.encode() + b"\xff")
    assert check(page, capsys) == (
        1,
        [
            f"{page}: is 5,000,001 bytes, over the 5,000,000-byte cap",
            f"{page}: isn't UTF-8 text",
        ],
    )


def test_a_page_of_exactly_5_mb_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = make_page()
    padded = make_page(body=f"<!-- {'x' * (MAX_BYTES - len(text) - 10)} -->\n")
    page = write_page(tmp_path / "overview.html", padded)
    assert page.stat().st_size == MAX_BYTES
    assert check(page, capsys) == (0, [])


def test_a_page_that_isnt_utf8_fails_saying_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = tmp_path / "overview.html"
    page.write_bytes(make_page().encode() + b"\xff")
    assert check(page, capsys) == (1, [f"{page}: isn't UTF-8 text"])


def test_a_page_without_a_title_fails_saying_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = write_page(tmp_path / "overview.html", make_page(head=""))
    assert check(page, capsys) == (1, [f"{page}: has no <title>"])


def test_a_page_whose_only_title_is_inside_an_svg_fails_saying_it_has_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    svg = "<svg><g><title>Diagram</title></g><rect/></svg>"
    page = write_page(tmp_path / "overview.html", make_page(head="", body=svg))
    assert check(page, capsys) == (1, [f"{page}: has no <title>"])


@pytest.mark.parametrize("title", ["<title></title>", "<title> \n\t </title>"])
def test_a_page_whose_title_is_blank_fails_saying_it_has_none(
    title: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = write_page(tmp_path / "overview.html", make_page(head=title))
    assert check(page, capsys) == (1, [f"{page}: has no <title>"])


def test_a_page_with_a_head_title_and_svg_titles_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    svgs = (
        "<svg><title>One</title><svg><title></title></svg></svg><svg/><svg><title>Two</title></svg>"
    )
    page = write_page(tmp_path / "overview.html", make_page(body=svgs))
    assert check(page, capsys) == (0, [])


def test_a_title_after_an_svg_closes_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    head = "<svg><svg></svg><title></title></svg></svg><title>Demo</title>"
    page = write_page(tmp_path / "overview.html", make_page(head=head))
    assert check(page, capsys) == (0, [])


def test_a_page_missing_a_required_id_fails_naming_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ids = [name for name in REQUIRED_IDS if name != "overview-reference"]
    page = write_page(tmp_path / "overview.html", make_page(ids=ids))
    assert check(page, capsys) == (1, [f"{page}: has no element with id overview-reference"])


@pytest.mark.parametrize(
    ("markup", "problem"),
    [
        (
            '<script src="https://cdn.example.com/lib.js"></script>',
            "<script src> loads https://cdn.example.com/lib.js from the network",
        ),
        (
            '<link rel="stylesheet" href="//fonts.example.com/css">',
            "<link href> loads //fonts.example.com/css from the network",
        ),
        (
            '<img src="http://example.com/shot.png" alt="">',
            "<img src> loads http://example.com/shot.png from the network",
        ),
        (
            "<style>.hero { background: url(https://example.com/bg.png); }</style>",
            "CSS in <style> loads https://example.com/bg.png from the network",
        ),
        (
            "<style>.hero { background: url( 'HTTPS://example.com/bg.png' ); }</style>",
            "CSS in <style> loads HTTPS://example.com/bg.png from the network",
        ),
        (
            '<style>@import "https://example.com/theme.css";</style>',
            "CSS in <style> loads https://example.com/theme.css from the network",
        ),
        (
            "<style>@import url(//example.com/theme.css);</style>",
            "CSS in <style> loads //example.com/theme.css from the network",
        ),
        (
            "<div style=\"background-image: url('http://example.com/bg.png')\"></div>",
            "CSS in <div style> loads http://example.com/bg.png from the network",
        ),
        (
            '<iframe src=" https://example.com/demo"></iframe>',
            "<iframe src> loads https://example.com/demo from the network",
        ),
        (
            '<img src="a.png" srcset="https://cdn.example.com/a@2x.png 2x" alt="">',
            "<img srcset> loads https://cdn.example.com/a@2x.png from the network",
        ),
        (
            '<picture><source srcset="https://cdn.example.com/a.webp"><img src="a.png" alt="">'
            "</picture>",
            "<source srcset> loads https://cdn.example.com/a.webp from the network",
        ),
        (
            '<link rel="preload" as="image" imagesrcset="//cdn.example.com/a.png 1x">',
            "<link imagesrcset> loads //cdn.example.com/a.png from the network",
        ),
        (
            '<video poster="https://cdn.example.com/poster.png"></video>',
            "<video poster> loads https://cdn.example.com/poster.png from the network",
        ),
        (
            '<object data="https://cdn.example.com/demo.svg"></object>',
            "<object data> loads https://cdn.example.com/demo.svg from the network",
        ),
        (
            '<table background="https://cdn.example.com/bg.png"></table>',
            "<table background> loads https://cdn.example.com/bg.png from the network",
        ),
        (
            '<svg><image href="https://cdn.example.com/a.png"/></svg>',
            "<image href> loads https://cdn.example.com/a.png from the network",
        ),
        (
            '<svg><use href="//cdn.example.com/icons.svg#icon"/></svg>',
            "<use href> loads //cdn.example.com/icons.svg#icon from the network",
        ),
        (
            '<svg><image xlink:href="https://cdn.example.com/a.png"/></svg>',
            "<image xlink:href> loads https://cdn.example.com/a.png from the network",
        ),
        (
            '<svg><filter id="f"><feImage href="https://cdn.example.com/a.png"/></filter></svg>',
            "<feimage href> loads https://cdn.example.com/a.png from the network",
        ),
        (
            '<meta http-equiv="Refresh" content="0; URL=\'https://example.com/\'">',
            "<meta content> loads https://example.com/ from the network",
        ),
        (
            '<meta http-equiv="refresh" content="0 https://example.com/">',
            "<meta content> loads https://example.com/ from the network",
        ),
        (
            '<meta http-equiv="refresh" content="0 url=https://example.com/">',
            "<meta content> loads https://example.com/ from the network",
        ),
        (
            '<meta http-equiv="refresh" content="0; https://example.com/">',
            "<meta content> loads https://example.com/ from the network",
        ),
        (
            '<meta http-equiv="refresh" content="0,url=//example.com/">',
            "<meta content> loads //example.com/ from the network",
        ),
        (
            r"<style>.hero { background: url(\68ttps\:\/\/example.com/bg.png); }</style>",
            "CSS in <style> loads https://example.com/bg.png from the network",
        ),
        (
            r"<div style='background: url(\68 ttps://example.com/bg.png)'></div>",
            "CSS in <div style> loads https://example.com/bg.png from the network",
        ),
        (
            '<img src="ht&#9;tps://x.example/a.png" alt="">',
            "<img src> loads https://x.example/a.png from the network",
        ),
        (
            '<img src="https://x.exa&#10;mple/a.png" alt="">',
            "<img src> loads https://x.example/a.png from the network",
        ),
        (
            r"<style>.a { background: url(ht\9 tps://x.example/a.png); }</style>",
            "CSS in <style> loads https://x.example/a.png from the network",
        ),
        (
            r'<img src="\\x.example/a.png" alt="">',
            r"<img src> loads \\x.example/a.png from the network",
        ),
        (
            r'<img src="https:\\x.example/a.png" alt="">',
            r"<img src> loads https:\\x.example/a.png from the network",
        ),
        (
            '<img src="https:x.example/a.png" alt="">',
            "<img src> loads https:x.example/a.png from the network",
        ),
        (
            '<img src="&#1;https://x.example/a.png" alt="">',
            "<img src> loads https://x.example/a.png from the network",
        ),
        (
            '<img src="\x01https://x.example/a.png\x00 " alt="">',
            "<img src> loads https://x.example/a.png from the network",
        ),
        (
            '<iframe srcdoc="&lt;img src=https://x.example/a.png&gt;"></iframe>',
            "in <iframe srcdoc>, <img src> loads https://x.example/a.png from the network",
        ),
        (
            '<iframe srcdoc="&lt;style&gt;a { background: url(//x.example/a.png) }'
            '&lt;/style&gt;"></iframe>',
            "in <iframe srcdoc>, CSS in <style> loads //x.example/a.png from the network",
        ),
        (
            '<style>.a { background: image-set("https://x.example/a.png" 1x); }</style>',
            "CSS in <style> loads https://x.example/a.png from the network",
        ),
        (
            "<div style=\"background: -webkit-image-set('a.png' 1x, 'https://x.example/b.png' 2x)"
            '"></div>',
            "CSS in <div style> loads https://x.example/b.png from the network",
        ),
        (
            '<style>.a { background: image-set(url("a(1).png") 1x, "//x.example/b.png" 2x</style>',
            "CSS in <style> loads //x.example/b.png from the network",
        ),
        (
            "<style>.a { background: image-set(linear-gradient(rgb(0 0 0), red) 1x,"
            ' "https://x.example/b.png" 2x); }</style>',
            "CSS in <style> loads https://x.example/b.png from the network",
        ),
        (
            "<style>.a { background: image-set(linear-gradient(rgb(calc(1) 0 0), red) 1x,"
            ' "//x.example/c.png" 2x); }</style>',
            "CSS in <style> loads //x.example/c.png from the network",
        ),
        (
            '<style>.a { background: image-set(url("https://x.example/a.png") 1x); }</style>',
            "CSS in <style> loads https://x.example/a.png from the network",
        ),
        (
            '<svg><rect fill="url(https://cdn.example.com/p.svg#g)"/></svg>',
            "CSS in <rect fill> loads https://cdn.example.com/p.svg#g from the network",
        ),
        (
            '<svg><g filter="url(//cdn.example.com/f.svg#blur)"></g></svg>',
            "CSS in <g filter> loads //cdn.example.com/f.svg#blur from the network",
        ),
        (
            "<svg><path stroke='url(\"https://x.example/p.svg#s\")'/></svg>",
            "CSS in <path stroke> loads https://x.example/p.svg#s from the network",
        ),
        (
            '<svg><g mask="url(https://x.example/m.svg#m)"></g></svg>',
            "CSS in <g mask> loads https://x.example/m.svg#m from the network",
        ),
        (
            '<svg><g clip-path="url(https://x.example/c.svg#c)"></g></svg>',
            "CSS in <g clip-path> loads https://x.example/c.svg#c from the network",
        ),
        (
            '<svg><path marker-start="url(https://x.example/m.svg#a)"/></svg>',
            "CSS in <path marker-start> loads https://x.example/m.svg#a from the network",
        ),
        (
            '<svg><path marker-mid="url(https://x.example/m.svg#a)"/></svg>',
            "CSS in <path marker-mid> loads https://x.example/m.svg#a from the network",
        ),
        (
            r'<svg><path marker-end="url(\68ttps://x.example/m.svg#a)"/></svg>',
            "CSS in <path marker-end> loads https://x.example/m.svg#a from the network",
        ),
        (
            '<svg><rect cursor="url(https://x.example/c.png), auto"/></svg>',
            "CSS in <rect cursor> loads https://x.example/c.png from the network",
        ),
        (
            '<script type="module">import mermaid from'
            ' "https://cdn.jsdelivr.net/npm/mermaid/dist/mermaid.esm.min.mjs";</script>',
            "<script> imports https://cdn.jsdelivr.net/npm/mermaid/dist/mermaid.esm.min.mjs"
            " from the network",
        ),
        (
            "<script type=\"module\">import { a, b as c } from 'https://x.example/m.js';</script>",
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            '<script type="module">import * as d3 from"//x.example/d3.js";</script>',
            "<script> imports //x.example/d3.js from the network",
        ),
        (
            '<script>const m = await import("https://x.example/m.js");</script>',
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            "<script>import ( 'https://x.example/m.js' ).then(start);</script>",
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            '<script type="module">import "//x.example/m.js";</script>',
            "<script> imports //x.example/m.js from the network",
        ),
        (
            r'<script type="module">import "HTTPS:\\\\x.example/m.js";</script>',
            r"<script> imports HTTPS:\\x.example/m.js from the network",
        ),
        (
            r'<script type="module">import "\x68ttps://x.example/m.js";</script>',
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            r'<script type="module">import "\u0068ttps://x.example/\u{6D}.js";</script>',
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            r"<script>import('\150ttps://x.example/m.js');</script>",
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            r'<script type="module">import "ht\ttps://x.example/\"m\".js";</script>',
            '<script> imports https://x.example/"m".js from the network',
        ),
        (
            '<script type="module">import "https://x.example/\\\nm.js";</script>',
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            '<script>import("//x.example/\\\r\nm.js");</script>',
            "<script> imports //x.example/m.js from the network",
        ),
        (
            "<script>import(`https://x.example/m.js`);</script>",
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            "<script>import(`https://x.example/$m.js`);</script>",
            "<script> imports https://x.example/$m.js from the network",
        ),
        (
            '<script type="module">import /*x*/ "https://x.example/m.js";</script>',
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            '<script>import(/**/"https://x.example/m.js");</script>',
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            '<script>import // the module\n ( // its URL\n "https://x.example/m.js");</script>',
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            '<script type="module">import { a /* b */ } /* c */ from /* d */'
            ' "https://x.example/m.js";</script>',
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            '<script type="module">export * from "https://x.example/m.js";</script>',
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            "<script type=\"module\">export * as ns from 'https://x.example/m.js';</script>",
            "<script> imports https://x.example/m.js from the network",
        ),
        (
            '<script type="module">export { default } from "//x.example/d3.js";</script>',
            "<script> imports //x.example/d3.js from the network",
        ),
        (
            '<script type="importmap">{"imports": {"d3": "https://x.example/d3.js"}}</script>',
            "<script> imports https://x.example/d3.js from the network",
        ),
        (
            '<script type=" ImportMap ">{"scopes": {"/a/": {"d3": "//x.example/d3.js"}}}</script>',
            "<script> imports //x.example/d3.js from the network",
        ),
        (
            "<iframe srcdoc=\"&lt;script&gt;import('https://x.example/m.js')&lt;/script&gt;\">"
            "</iframe>",
            "in <iframe srcdoc>, <script> imports https://x.example/m.js from the network",
        ),
    ],
)
def test_a_page_loading_from_the_network_fails_naming_what_it_loads(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], markup: str, problem: str
) -> None:
    page = write_page(tmp_path / "overview.html", make_page(body=markup))
    assert check(page, capsys) == (1, [f"{page}: {problem}"])


@pytest.mark.parametrize(
    "markup",
    [
        '<img src="overview-assets/shot.png" alt="">',
        '<img src="data:image/png;base64,AAAA" alt="">',
        '<link rel="icon" href="data:,">',
        "<style>.hero { background: url(#gradient); }</style>",
        '<a href="//example.com/elsewhere">Elsewhere</a>',
        "<p>See https://example.com/ and url(https://example.com/) in prose.</p>",
        '<img src="a.png" srcset="a@2x.png 2x, data:image/png;base64,AAAA 3x" alt="">',
        '<picture><source srcset="a.webp"><img src="a.png" alt=""></picture>',
        '<link rel="preload" as="image" imagesrcset="a.png 1x, a@2x.png 2x">',
        '<video poster="overview-assets/poster.png"></video>',
        '<object data="overview-assets/demo.svg"></object>',
        '<table background="overview-assets/bg.png"></table>',
        '<svg><image href="data:image/png;base64,AAAA"/></svg>',
        '<svg><use href="#icon"/></svg>',
        '<svg><use xlink:href="#icon"/></svg>',
        '<svg><filter id="f"><feImage href="#shape"/></filter></svg>',
        '<map name="m"><area href="https://example.com/" alt="Elsewhere"></map>',
        '<meta http-equiv="refresh" content="30">',
        '<meta http-equiv="refresh" content="0; url=overview.html">',
        '<meta name="description" content="0; url=https://example.com/">',
        r"<style>.hero { background: url(\23 gradient); }</style>",
        '<iframe srcdoc="&lt;img src=a.png&gt;&lt;a href=https://example.com/&gt;x&lt;/a&gt;">'
        "</iframe>",
        '<style>.a { background: image-set("a.png" 1x, "data:image/png;base64,AAAA" 2x); }</style>',
        '<style>.a { background: image-set(url("a.png") type("image/png") 1x); }</style>',
        "<style>.a { background: image-set(linear-gradient(rgb(0 0 0), red) 1x,"
        ' "local.png" 2x); }</style>',
        '<img src="a\\b.png" alt="">',
        '<img src=" #frag" alt="">',
        '<svg><rect fill="url(#g)"/></svg>',
        '<svg><rect fill="red" stroke="none" filter="url(#blur)"/></svg>',
        '<svg><path clip-path="url(#c)" mask="url(#m)" marker-end="url(#a)"/></svg>',
        '<svg><rect cursor="pointer"/></svg>',
        '<script type="module">import x from "./x.js"; import "./y.js";</script>',
        "<script>const m = await import('./m.js'); console.log(import.meta.url);</script>",
        '<script>important("https://x.example/"); data.import("https://x.example/");</script>',
        '<script>const u = "https://x.example/api";</script>',
        '<script type="module">export const u = "https://x.example/";</script>',
        '<script>const s = "https://x.example/"; // import</script>',
        '<script>const s = "https://x.example/"; /* import */</script>',
        "<script>import(`${base}/m.js`); import(`https://x.example/${name}.js`);</script>",
        '<script type="module">import x from /* "https://x.example/" */ "./x.js";</script>',
        '<script type="module">import x /* from "https://x.example/" */ from "./x.js";</script>',
        '<script type="module">export { a } from "./a.js"; export default "https://x.example/";'
        "</script>",
        '<script type="importmap">{"imports": {"lib": "./lib.js"}}</script>',
        '<script type="importmap">{"scopes": {"https://x.example/": {"lib": "./lib.js"}}}</script>',
        '<script type="importmap">{"imports": {"lib": 7}, "scopes": {"/a/": []}}</script>',
        '<script type="importmap">{"imports": [], "scopes": []}</script>',
        '<script type="importmap">["https://x.example/m.js"]</script>',
        '<script type="importmap">{"imports": {"lib": "https://x.example/m.js"</script>',
        "<script></script><script/>",
    ],
)
def test_local_and_inline_sources_and_links_out_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], markup: str
) -> None:
    page = write_page(tmp_path / "overview.html", make_page(body=markup))
    assert check(page, capsys) == (0, [])


def test_a_srcset_mixing_local_and_remote_candidates_reports_the_remote_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    markup = (
        '<img src="a.png" alt=""'
        ' srcset="a.png 1x, https://cdn.example.com/a@2x.png 2x, data:image/png;base64,AAAA 3x">'
    )
    page = write_page(tmp_path / "overview.html", make_page(body=markup))
    assert check(page, capsys) == (
        1,
        [f"{page}: <img srcset> loads https://cdn.example.com/a@2x.png from the network"],
    )


def test_a_css_escape_naming_no_character_reads_as_the_replacement_character(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    markup = r"<style>.a { background: url(https://example.com/\110000\D800.png); }</style>"
    page = write_page(tmp_path / "overview.html", make_page(body=markup))
    assert check(page, capsys) == (
        1,
        [f"{page}: CSS in <style> loads https://example.com/\ufffd\ufffd.png from the network"],
    )


def test_a_script_escape_naming_no_character_reads_as_the_replacement_character(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    markup = r'<script>import("//x.example/\uD83D\uDE00\uD800\u{110000}.js");</script>'
    page = write_page(tmp_path / "overview.html", make_page(body=markup))
    assert check(page, capsys) == (
        1,
        [f"{page}: <script> imports //x.example/\U0001f600\ufffd\ufffd.js from the network"],
    )


def test_css_in_svg_presentation_attributes_is_reported_after_style_attributes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    markup = (
        '<svg><rect fill="url(//x.example/f.svg#a)" stroke="url(//x.example/s.svg#a)"'
        ' style="filter: url(//x.example/style.svg#a)"/></svg>'
        "<style>.a { background: url(//x.example/sheet.png); }</style>"
    )
    page = write_page(tmp_path / "overview.html", make_page(body=markup))
    assert check(page, capsys) == (
        1,
        [
            f"{page}: CSS in <style> loads //x.example/sheet.png from the network",
            f"{page}: CSS in <rect style> loads //x.example/style.svg#a from the network",
            f"{page}: CSS in <rect fill> loads //x.example/f.svg#a from the network",
            f"{page}: CSS in <rect stroke> loads //x.example/s.svg#a from the network",
        ],
    )


def test_script_imports_are_reported_after_css_loads_in_script_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    markup = (
        '<script type="module">import a from "//x.example/a.js"; import("//x.example/b.js");'
        "</script>"
        '<script type="importmap">{"imports": {"c": "//x.example/c.js"}}</script>'
        "<style>.a { background: url(//x.example/sheet.png); }</style>"
        '<img src="//x.example/i.png">'
    )
    page = write_page(tmp_path / "overview.html", make_page(body=markup))
    assert check(page, capsys) == (
        1,
        [
            f"{page}: <img src> loads //x.example/i.png from the network",
            f"{page}: CSS in <style> loads //x.example/sheet.png from the network",
            f"{page}: <script> imports //x.example/a.js from the network",
            f"{page}: <script> imports //x.example/b.js from the network",
            f"{page}: <script> imports //x.example/c.js from the network",
        ],
    )


def test_every_problem_is_listed_on_its_own_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = '<script src="https://cdn.example.com/a.js"></script><img src="http://x.example/b.png">'
    page = write_page(tmp_path / "overview.html", make_page(head="", body=body, ids=()))
    status, printed = check(page, capsys)
    assert status == 1
    assert printed == [
        f"{page}: has no <title>",
        f"{page}: <script src> loads https://cdn.example.com/a.js from the network",
        f"{page}: <img src> loads http://x.example/b.png from the network",
        *(f"{page}: has no element with id {name}" for name in REQUIRED_IDS),
    ]


def test_the_page_defaults_to_docs_overview_html(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "docs").mkdir()
    write_page(tmp_path / "docs" / "overview.html", make_page(head=""))
    monkeypatch.chdir(tmp_path)
    assert MAIN(["check_overview.py"]) == 1
    assert capsys.readouterr().out == "docs/overview.html: has no <title>\n"


def test_the_checker_runs_on_its_own_with_python(tmp_path: Path) -> None:
    page = tmp_path / "overview.html"
    ran = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), str(page)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert (ran.returncode, ran.stdout) == (1, f"{page}: not found\n")


def test_the_overview_skill_serves_the_checker_as_a_file(tmp_path: Path) -> None:
    files = read_skill_library(str(tmp_path)).skills["overview"].files
    assert files["scripts/check_overview.py"].text == SCRIPT.read_text(encoding="utf-8")


def test_the_overview_skill_names_every_required_id() -> None:
    text = (SKILL_DIRECTORY / "overview" / "SKILL.md").read_text(encoding="utf-8")
    assert all(f"`{name}`" in text for name in REQUIRED_IDS)
