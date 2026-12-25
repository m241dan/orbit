import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from orbit.agent.domain.knowledge import Concept, parse_bundle
from orbit.agent.domain.path_globs import SortedPaths, is_any_matched, sort_paths

READS = ["README.md", "docs/**/*.md"]
ROOT = Path(__file__).parent.parent
DOCUMENTS = (ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md")))
FENCED_BLOCK = re.compile(r"^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[`~]*[ \t]*$", re.MULTILINE | re.DOTALL)
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)
LINK = re.compile(r"\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[^)]*)?\)")
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$", re.MULTILINE)
SLUG_DROPPED = re.compile(r"[^\w\- ]")
EXTERNAL = ("http:", "https:", "mailto:")
UNWALKED = frozenset({".git", ".venv", "node_modules", "__pycache__"})


def find_link_targets(text: str) -> tuple[str, ...]:
    prose = CODE_SPAN.sub("", FENCED_BLOCK.sub("", text))
    targets = (match.group(1) for match in LINK.finditer(prose))
    return tuple(target for target in targets if not target.startswith(EXTERNAL))


def slug_heading(heading: str) -> str:
    return SLUG_DROPPED.sub("", heading.strip().lower()).replace(" ", "-")


def suffix_repeats(slugs: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        f"{slug}-{count}" if (count := slugs[:index].count(slug)) else slug
        for index, slug in enumerate(slugs)
    )


def find_anchors(text: str) -> frozenset[str]:
    headings = HEADING.finditer(FENCED_BLOCK.sub("", text))
    return frozenset(suffix_repeats(tuple(slug_heading(match.group(1)) for match in headings)))


def is_broken(document: Path, target: str) -> bool:
    path, _, anchor = target.partition("#")
    linked = document.parent / path if path else document
    if not linked.exists():
        return True
    return bool(anchor) and linked.suffix == ".md" and anchor not in find_anchors(read(linked))


def read(document: Path) -> str:
    return document.read_text(encoding="utf-8")


def find_broken_links(document: Path) -> tuple[str, ...]:
    return tuple(
        target for target in find_link_targets(read(document)) if is_broken(document, target)
    )


def write_bundle(root: Path, documents: dict[str, str]) -> None:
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
    text = "# Scope\n\nSee [A](plans/a.md#a), [above](#scope) and [B](plans/b.md#goal).\n"
    write_bundle(tmp_path, {"concept.md": text})
    assert find_broken_links(tmp_path / "concept.md") == ("plans/b.md#goal",)


def test_an_anchor_matching_no_heading_of_its_markdown_file_is_broken(tmp_path: Path) -> None:
    write_bundle(tmp_path, {"concept.md": "See [A](plans/a.md#nope) and [A](plans/a.md#a).\n"})
    assert find_broken_links(tmp_path / "concept.md") == ("plans/a.md#nope",)


def test_a_bare_anchor_matching_no_heading_of_its_document_is_broken(tmp_path: Path) -> None:
    write_bundle(tmp_path, {"concept.md": "# Scope\n\nSee [this](#nope) and [that](#scope).\n"})
    assert find_broken_links(tmp_path / "concept.md") == ("#nope",)


def test_an_anchor_on_a_file_that_is_not_markdown_is_not_checked(tmp_path: Path) -> None:
    write_bundle(tmp_path, {"concept.md": "See [code](src/x.py#L3).\n", "src/x.py": ""})
    assert find_broken_links(tmp_path / "concept.md") == ()


@pytest.mark.parametrize(
    ("heading", "slug"),
    [
        ("Models and their aliases", "models-and-their-aliases"),
        ("Roles and `.orbit/config.toml`", "roles-and-orbitconfigtoml"),
        ("What's new? (v2, snake_case & dashes-too)", "whats-new-v2-snake_case--dashes-too"),
        ("Running agents on Kiro", "running-agents-on-kiro"),
    ],
)
def test_a_heading_slugs_as_github_does(heading: str, slug: str) -> None:
    assert slug_heading(heading) == slug


def test_a_repeated_heading_gets_a_numbered_suffix() -> None:
    text = "# Notes\n\n## Setup\n\n## Setup ##\n\n### Setup\n"
    assert find_anchors(text) == frozenset({"notes", "setup", "setup-1", "setup-2"})


def test_a_heading_inside_a_fenced_block_gives_no_anchor() -> None:
    text = "# Real\n\n```markdown\n# Example\n```\n\n#not-a-heading\n"
    assert find_anchors(text) == frozenset({"real"})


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


def walk_files(root: Path) -> Iterator[str]:
    for directory, names, files in os.walk(root):
        names[:] = [name for name in names if name not in UNWALKED]
        yield from ((Path(directory) / file).relative_to(root).as_posix() for file in files)


def read_concepts(root: Path) -> tuple[Concept, ...]:
    documents = sorted((root / "docs").rglob("*.md"))
    texts = {document.relative_to(root).as_posix(): read(document) for document in documents}
    return parse_bundle(texts).concepts


def find_dead_covers(concept: Concept, files: SortedPaths) -> tuple[str, ...]:
    return tuple(glob for glob in concept.covers if not is_any_matched((glob,), files))


def find_all_dead_covers(root: Path) -> dict[str, tuple[str, ...]]:
    files = sort_paths(walk_files(root))
    dead = {concept.path: find_dead_covers(concept, files) for concept in read_concepts(root)}
    return {path: globs for path, globs in dead.items() if globs}


def test_a_covers_entry_matching_no_file_is_dead_and_a_glob_matching_one_is_not(
    tmp_path: Path,
) -> None:
    concept = "---\ntype: concept\ncovers:\n  - src/gone.py\n  - src/**/*.py\n---\n"
    write_bundle(tmp_path, {"docs/a.md": concept, "src/pkg/here.py": ""})
    assert find_all_dead_covers(tmp_path) == {"docs/a.md": ("src/gone.py",)}


def test_files_in_unwalked_directories_match_no_covers_entry(tmp_path: Path) -> None:
    installed = "---\ntype: concept\ncovers: [node_modules/a.js]\n---\n"
    write_bundle(tmp_path, {"docs/c.md": installed, "node_modules/a.js": ""})
    assert find_all_dead_covers(tmp_path) == {"docs/c.md": ("node_modules/a.js",)}


def test_every_covers_entry_names_an_existing_file() -> None:
    assert find_all_dead_covers(ROOT) == {}
