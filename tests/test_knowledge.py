"""The docs bundle's concepts as a knowledge review reads them: their front matter, those the
changes touched, a rotating sample of the rest, and every one of them for a sweep."""

from collections.abc import Mapping, Sequence

import pytest

from orbit.agent.domain.knowledge import (
    Bundle,
    Concept,
    UnreadableConcept,
    is_bundle_file,
    list_concepts,
    list_touched,
    parse_bundle,
    parse_front_matter,
    sample_concepts,
    touched_concepts,
    word_concepts,
    word_unreadable,
)
from orbit.agent.domain.review_sample import Draw

NEVER: Mapping[str, int] = {}
"""A record of no concept sampled yet."""


def first(paths: Sequence[str], size: int) -> list[str]:
    """The first ``size`` of ``paths``: a choice tests can predict."""
    return list(paths[:size])


def last(paths: Sequence[str], size: int) -> list[str]:
    """The last ``size`` of ``paths``, in reverse: a choice tests can predict."""
    return list(paths[::-1][:size])


def concept(path: str, *covers: str, kind: str = "concept") -> Concept:
    """A concept at ``path`` of type ``kind``, covering ``covers``."""
    return Concept(path=path, type=kind, title=path, status=None, covers=covers)


def test_a_concept_with_a_flow_list_of_covers_parses() -> None:
    text = "---\ntype: concept\ntitle: Batches\ncovers: [src/a.py, 'src/b/**']\n---\n\n# Batches\n"
    assert parse_front_matter("docs/b.md", text) == Concept(
        path="docs/b.md",
        type="concept",
        title="Batches",
        status=None,
        covers=("src/a.py", "src/b/**"),
    )


def test_a_plan_with_a_block_list_of_covers_and_a_status_parses() -> None:
    text = (
        "---\ntype: plan\ntitle: OKF\nstatus: in-progress\ndate: 2026-11-25\n"
        "covers:\n  - src/a.py\n  - docs/**/*.md\n---\nBody\n"
    )
    assert parse_front_matter("docs/plans/00052.md", text) == Concept(
        path="docs/plans/00052.md",
        type="plan",
        title="OKF",
        status="in-progress",
        covers=("src/a.py", "docs/**/*.md"),
    )


def test_a_concept_without_covers_or_title_covers_nothing_and_has_no_title() -> None:
    assert parse_front_matter("docs/a.md", "---\ntype: concept\n---\n") == Concept(
        "docs/a.md", "concept", "", None, ()
    )


def test_a_single_glob_given_as_text_covers_it() -> None:
    parsed = parse_front_matter("docs/a.md", "---\ntype: concept\ncovers: src/*.py\n---\n")
    assert isinstance(parsed, Concept)
    assert parsed.covers == ("src/*.py",)


@pytest.mark.parametrize("text", ["# Index\n\nSee the areas.\n", "", "Text\n---\ntype: x\n---\n"])
def test_a_file_without_front_matter_gives_none(text: str) -> None:
    assert parse_front_matter("docs/index.md", text) is None


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("---\ntype: [concept\n---\n", "its front matter isn't valid YAML"),
        ("---\ntitle: No type\n---\n", "its front matter has no type"),
        ("---\ntype: 3\n---\n", "its front matter has no type"),
        ("---\n- a list\n---\n", "its front matter isn't a mapping"),
        ("---\ntype: concept\n", "its front matter has no closing ---"),
        ("---\ntype: concept\ncovers: [1, 2]\n---\n", "its covers aren't a list of globs"),
        ("---\ntype: concept\ncovers: {a: b}\n---\n", "its covers aren't a list of globs"),
    ],
)
def test_unreadable_front_matter_gives_its_reason(text: str, reason: str) -> None:
    parsed = parse_front_matter("docs/a.md", text)
    assert isinstance(parsed, UnreadableConcept)
    assert parsed.path == "docs/a.md"
    assert parsed.reason.startswith(reason)


def test_invalid_yaml_names_the_line_of_the_problem() -> None:
    parsed = parse_front_matter("docs/a.md", "---\ntype: concept\ntitle: [x\n---\n")
    assert isinstance(parsed, UnreadableConcept)
    assert "line 3" in parsed.reason


def test_a_character_yaml_refuses_gives_its_reason_on_one_line() -> None:
    parsed = parse_front_matter("docs/a.md", "---\ntype: \x00\n---\n")
    assert isinstance(parsed, UnreadableConcept)
    assert parsed.reason.startswith("its front matter isn't valid YAML: unacceptable character")
    assert "\n" not in parsed.reason


def test_front_matter_with_windows_line_endings_parses() -> None:
    parsed = parse_front_matter("docs/a.md", "---\r\ntype: concept\r\n---\r\nBody\r\n")
    assert parsed == Concept("docs/a.md", "concept", "", None, ())


def test_an_unreadable_concept_is_worded_with_its_reason() -> None:
    unreadable = UnreadableConcept("docs/a.md", "its front matter has no type")
    assert word_unreadable(unreadable) == "docs/a.md (unreadable: its front matter has no type)"


def test_the_concepts_touched_are_those_covering_a_changed_path() -> None:
    code = concept("docs/a.md", "src/a/*.py")
    doc = concept("docs/x.md", "docs/x.md")
    assert touched_concepts([doc, code], ["src/a/b.py"]) == (code,)


def test_the_concepts_touched_are_sorted_by_path() -> None:
    later = concept("docs/z.md", "src/**")
    earlier = concept("docs/b.md", "src/a.py")
    assert touched_concepts([later, earlier], ["src/a.py"]) == (earlier, later)


def test_nothing_changed_touches_no_concept() -> None:
    assert touched_concepts([concept("docs/a.md", "src/**")], []) == ()


def test_never_sampled_concepts_come_first() -> None:
    concepts = [concept("docs/a.md"), concept("docs/b.md"), concept("docs/c.md")]
    sampled = {"docs/a.md": 1, "docs/c.md": 2}
    assert sample_concepts(concepts, (), sampled, Draw(1, first)) == (concepts[1],)


def test_then_the_concepts_sampled_longest_ago() -> None:
    concepts = [concept("docs/a.md"), concept("docs/b.md"), concept("docs/c.md")]
    sampled = {"docs/a.md": 3, "docs/b.md": 1, "docs/c.md": 2}
    assert sample_concepts(concepts, (), sampled, Draw(2, first)) == (concepts[1], concepts[2])


def test_ties_are_picked_by_the_chooser_and_sorted() -> None:
    concepts = [concept(f"docs/{name}.md") for name in "abcd"]
    assert sample_concepts(concepts, (), NEVER, Draw(2, last)) == (concepts[2], concepts[3])


def test_touched_concepts_and_plans_are_never_sampled() -> None:
    touched = concept("docs/a.md", "src/**")
    plan = concept("docs/plans/00001.md", kind="plan")
    other = concept("docs/b.md")
    assert sample_concepts([touched, plan, other], [touched], NEVER, Draw(5, first)) == (other,)


def test_a_size_of_zero_samples_no_concept() -> None:
    assert sample_concepts([concept("docs/a.md")], (), NEVER, Draw(0, first)) == ()


@pytest.mark.parametrize(
    ("path", "bundled"),
    [
        ("docs/index.md", True),
        ("docs/reviews/batches.md", True),
        ("docs/notes.txt", False),
        ("README.md", False),
        ("src/docs/x.md", False),
    ],
)
def test_the_bundles_files_are_the_markdown_under_docs(path: str, bundled: bool) -> None:
    assert is_bundle_file(path) == bundled


def test_a_bundle_holds_its_concepts_and_unreadable_files_by_path_but_not_the_rest() -> None:
    bundle = parse_bundle(
        {
            "docs/z.md": "---\ntype: concept\n---\n",
            "docs/index.md": "# Index\n",
            "docs/b.md": "---\ntitle: x\n---\n",
            "docs/a.md": "---\ntype: plan\nstatus: done\n---\n",
        }
    )
    assert bundle == Bundle(
        concepts=(
            Concept("docs/a.md", "plan", "", "done", ()),
            Concept("docs/z.md", "concept", "", None, ()),
        ),
        unreadable=(UnreadableConcept("docs/b.md", "its front matter has no type"),),
    )


@pytest.mark.parametrize(
    ("readable", "unreadable", "worded"),
    [
        ((concept("docs/b.md"), concept("docs/a.md")), (), ("docs/a.md", "docs/b.md")),
        (
            (),
            (UnreadableConcept("docs/b.md", "why"), UnreadableConcept("docs/a.md", "how")),
            ("docs/a.md (unreadable: how)", "docs/b.md (unreadable: why)"),
        ),
        (
            (concept("docs/c.md"), concept("docs/a.md")),
            (UnreadableConcept("docs/b.md", "why"),),
            ("docs/a.md", "docs/b.md (unreadable: why)", "docs/c.md"),
        ),
        (
            (concept("docs/b.md"), concept("docs/c.md")),
            (UnreadableConcept("docs/b.md", "why"), UnreadableConcept("docs/a.md", "how")),
            ("docs/a.md (unreadable: how)", "docs/b.md (unreadable: why)", "docs/c.md"),
        ),
        ((), (), ()),
    ],
    ids=["readable only", "unreadable only", "both", "path collisions", "neither"],
)
def test_concepts_are_worded_by_path_with_the_unreadable_ones_saying_why(
    readable: tuple[Concept, ...],
    unreadable: tuple[UnreadableConcept, ...],
    worded: tuple[str, ...],
) -> None:
    assert word_concepts(readable, unreadable) == worded


def test_the_concepts_touched_are_listed_with_every_unreadable_one_by_path() -> None:
    touched = (concept("docs/c.md", "src/**"), concept("docs/a.md", "src/**"))
    unreadable = (UnreadableConcept("docs/b.md", "its front matter has no type"),)
    assert list_touched(touched, unreadable) == (
        "docs/a.md",
        "docs/b.md (unreadable: its front matter has no type)",
        "docs/c.md",
    )


def test_with_no_concept_touched_only_the_unreadable_concepts_are_listed() -> None:
    assert list_touched((), (UnreadableConcept("docs/b.md", "why"),)) == (
        "docs/b.md (unreadable: why)",
    )


def test_every_concept_and_plan_is_listed_with_the_unreadable_ones_by_path() -> None:
    bundle = Bundle(
        concepts=(concept("docs/c.md"), concept("docs/a.md", kind="plan")),
        unreadable=(UnreadableConcept("docs/b.md", "its front matter has no type"),),
    )
    assert list_concepts(bundle) == (
        "docs/a.md",
        "docs/b.md (unreadable: its front matter has no type)",
        "docs/c.md",
    )


def test_a_bundle_without_front_matter_lists_no_concepts() -> None:
    assert list_concepts(parse_bundle({"docs/index.md": "# Index\n"})) == ()
