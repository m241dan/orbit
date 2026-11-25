"""The relative Markdown links in the README and every doc, indexes and the log included, which
okflint doesn't check, point at files that exist."""

import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
DOCUMENTS = (ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md")))
"""The README and every Markdown file of the docs bundle."""
FENCED_BLOCK = re.compile(r"^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[`~]*[ \t]*$", re.MULTILINE | re.DOTALL)
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)
LINK = re.compile(r"\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[^)]*)?\)")
EXTERNAL = ("http:", "https:", "mailto:")


def find_link_targets(text: str) -> tuple[str, ...]:
    """The files the relative links in the Markdown ``text`` point at, without their anchors,
    leaving out external links, bare anchors and links inside code spans and fenced blocks."""
    prose = CODE_SPAN.sub("", FENCED_BLOCK.sub("", text))
    targets = (match.group(1).partition("#")[0] for match in LINK.finditer(prose))
    return tuple(target for target in targets if target and not target.startswith(EXTERNAL))


def find_broken_links(document: Path) -> tuple[str, ...]:
    """The relative link targets in ``document`` that name no existing file."""
    targets = find_link_targets(document.read_text(encoding="utf-8"))
    return tuple(target for target in targets if not (document.parent / target).exists())


def write_bundle(root: Path, documents: dict[str, str]) -> None:
    """Write each of ``documents`` under ``root``, by its relative path, beside an existing
    ``plans/a.md``."""
    for name, text in {"plans/a.md": "# A\n", **documents}.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def test_a_link_to_a_missing_file_is_broken(tmp_path: Path) -> None:
    write_bundle(tmp_path, {"concept.md": "See [B](plans/b.md) and [A](plans/a.md).\n"})
    assert find_broken_links(tmp_path / "concept.md") == ("plans/b.md",)


def test_links_in_the_index_and_the_log_are_checked(tmp_path: Path) -> None:
    write_bundle(
        tmp_path,
        {"index.md": "- [Gone](gone.md): no file.\n", "log.md": "## 2026-11-25\n\n- [X](x.md)\n"},
    )
    assert find_broken_links(tmp_path / "index.md") == ("gone.md",)
    assert find_broken_links(tmp_path / "log.md") == ("x.md",)


def test_a_link_up_a_directory_to_an_existing_file_is_not_broken(tmp_path: Path) -> None:
    write_bundle(tmp_path, {"plans/b.md": "Back to [the index](../index.md).\n", "index.md": ""})
    assert find_broken_links(tmp_path / "plans" / "b.md") == ()


def test_external_links_are_not_checked(tmp_path: Path) -> None:
    text = "[Web](https://example.com/x.md), [plain](http://example.com) and [me](mailto:a@b.c).\n"
    write_bundle(tmp_path, {"concept.md": text})
    assert find_broken_links(tmp_path / "concept.md") == ()


def test_links_inside_code_spans_are_not_checked(tmp_path: Path) -> None:
    text = "Write `[x](missing.md)`, or ``a `[y](gone.md)` b``, across `two\nlines [z](z.md)`.\n"
    write_bundle(tmp_path, {"concept.md": text})
    assert find_broken_links(tmp_path / "concept.md") == ()


def test_links_inside_fenced_blocks_are_not_checked(tmp_path: Path) -> None:
    text = "```markdown\n[x](missing.md)\n```\n\n  ~~~\n  [y](gone.md)\n  ~~~\n\n[A](plans/a.md)\n"
    write_bundle(tmp_path, {"concept.md": text})
    assert find_broken_links(tmp_path / "concept.md") == ()


def test_an_anchor_on_an_existing_file_and_a_bare_anchor_are_not_broken(tmp_path: Path) -> None:
    text = "See [A's goal](plans/a.md#goal), [above](#scope) and [B](plans/b.md#goal).\n"
    write_bundle(tmp_path, {"concept.md": text})
    assert find_broken_links(tmp_path / "concept.md") == ("plans/b.md",)


def test_a_link_with_a_title_is_checked_by_its_target(tmp_path: Path) -> None:
    write_bundle(tmp_path, {"concept.md": '[A](plans/a.md "A plan") and [B](<b.md> "B")\n'})
    assert find_broken_links(tmp_path / "concept.md") == ("b.md",)


def test_every_relative_link_in_the_readme_and_the_docs_names_an_existing_file() -> None:
    broken = {
        document.relative_to(ROOT).as_posix(): links
        for document in DOCUMENTS
        if (links := find_broken_links(document))
    }
    assert broken == {}
