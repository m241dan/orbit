import pytest

from orbit.agent.domain.knowledge import Concept
from orbit.agent.domain.self_check import (
    CONCEPTS_HEADING,
    DIFF_FAILED,
    LESSONS_HEADING,
    NO_START,
    NO_UNCHANGED_CONCEPTS,
    NOTHING_TO_CHECK,
    TREE_UNWRITTEN,
    NoBundle,
    TaskWork,
    WorkListed,
    WorkUnlisted,
    compare_trees,
    find_lessons,
    list_task_work,
    word_self_check,
)
from orbit.agent.domain.skills import Skill, SkillLibrary
from orbit.agent.domain.trees import GitFailed, NotTaken, Tree

LESSONS = "1. **weak_test**: would each test fail?"

LESSONS_PART = f"{LESSONS_HEADING}\n\n{LESSONS}"

PARSING = Concept("docs/parsing.md", "concept", "Parsing", None, ("src/a.py",))
SERVING = Concept("docs/serving.md", "concept", "Serving", None, ("src/b.py",))
UNTITLED = Concept("docs/untitled.md", "concept", "", None, ("src/a.py",))

PARSING_PART = f"{CONCEPTS_HEADING}\n- docs/parsing.md (Parsing)"

INDEX = "---\ntype: index\ntitle: Docs\n---\n"
PARSING_TEXT = "---\ntype: concept\ntitle: Parsing\ncovers:\n  - src/a.py\n---\n"


@pytest.mark.parametrize(
    ("lessons", "work", "reply"),
    [
        (
            LESSONS,
            WorkListed((PARSING, SERVING), ("src/a.py",)),
            f"{LESSONS_PART}\n\n{PARSING_PART}",
        ),
        (LESSONS, NoBundle(), LESSONS_PART),
        (None, WorkListed((PARSING,), ("src/a.py",)), PARSING_PART),
        (None, NoBundle(), NOTHING_TO_CHECK),
        (None, WorkListed((PARSING,), ("src/a.py", "docs/parsing.md")), NO_UNCHANGED_CONCEPTS),
        (None, WorkListed((PARSING, SERVING), ("README.md",)), NO_UNCHANGED_CONCEPTS),
        (
            LESSONS,
            WorkUnlisted(DIFF_FAILED),
            f"{LESSONS_PART}\n\nOrbit couldn't list your changes: {DIFF_FAILED}",
        ),
        (None, WorkListed((UNTITLED,), ("src/a.py",)), f"{CONCEPTS_HEADING}\n- docs/untitled.md"),
    ],
    ids=[
        "lessons and a touched unchanged concept",
        "lessons without a bundle",
        "a bundle without lessons",
        "neither",
        "a touched concept the work changed too",
        "a bundle with nothing touched",
        "changes unlisted",
        "an untitled concept",
    ],
)
def test_the_self_check_replies_with_the_parts_the_project_has(
    lessons: str | None, work: TaskWork, reply: str
) -> None:
    assert word_self_check(lessons, work) == reply


def test_the_concepts_are_listed_by_path() -> None:
    concepts = (SERVING, PARSING)
    reply = word_self_check(None, WorkListed(concepts, ("src/a.py", "src/b.py")))
    assert reply.splitlines()[1:] == ["- docs/parsing.md (Parsing)", "- docs/serving.md (Serving)"]


def skill(name: str, body: str) -> Skill:
    return Skill(name=name, description="d", body=body, files={})


def test_the_lessons_are_the_body_of_the_projects_lessons_skill() -> None:
    library = SkillLibrary(skills={"lessons": skill("lessons", f"{LESSONS}\n\n")})
    assert find_lessons(library) == LESSONS


def test_a_library_without_a_lessons_skill_has_no_lessons() -> None:
    assert find_lessons(SkillLibrary(skills={"python": skill("python", "x")})) is None


@pytest.mark.parametrize(
    ("start", "now", "compared"),
    [
        ("t1", "t2", ("t1", "t2")),
        ("t1", GitFailed(), WorkUnlisted(TREE_UNWRITTEN)),
        (NotTaken(), "t2", WorkUnlisted(NO_START)),
        (GitFailed(), "t2", WorkUnlisted(NO_START)),
        ("t1", NotTaken(), WorkUnlisted(NO_START)),
    ],
)
def test_the_work_is_compared_only_between_two_written_trees(
    start: Tree, now: Tree, compared: tuple[str, str] | WorkUnlisted
) -> None:
    assert compare_trees(start, now) == compared


def test_a_tree_with_a_docs_index_lists_its_readable_concepts_and_the_changes() -> None:
    texts = {
        "docs/index.md": INDEX,
        "docs/parsing.md": PARSING_TEXT,
        "docs/broken.md": "---\ntype: concept\n",
    }
    index = Concept("docs/index.md", "index", "Docs", None, ())
    assert list_task_work(texts, ["src/a.py"]) == WorkListed((index, PARSING), ("src/a.py",))


@pytest.mark.parametrize("changed", [["src/a.py"], GitFailed()])
def test_a_tree_without_a_docs_index_has_no_bundle(changed: list[str] | GitFailed) -> None:
    assert list_task_work({"docs/parsing.md": PARSING_TEXT}, changed) == NoBundle()


def test_a_bundle_whose_changes_git_cant_list_is_unlisted() -> None:
    assert list_task_work({"docs/index.md": INDEX}, GitFailed()) == WorkUnlisted(DIFF_FAILED)
