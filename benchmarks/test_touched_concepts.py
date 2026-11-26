"""How long a knowledge review takes to find the concepts a long window of changes touched.

Run with ``uv run pytest benchmarks -n 0 --benchmark-only``: it matches the ``covers`` of
``CONCEPTS`` concepts, ``GLOBS_PER_CONCEPT`` globs each in the shapes a docs bundle uses (a file,
a directory's files, a whole tree, a name anywhere), against ``CHANGED`` changed paths.
"""

from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.domain.knowledge import Concept, touched_concepts

CONCEPTS = 200
GLOBS_PER_CONCEPT = 3
CHANGED = 500
PACKAGES = ("domain", "application", "external", "execution", "tui", "protocol", "cli", "view")


def _covers(number: int) -> tuple[str, ...]:
    """The globs concept ``number`` covers: one module, a package's tests, and a tree or a name
    anywhere, so about a third of them start with ``**`` or hold one in the middle."""
    package = PACKAGES[number % len(PACKAGES)]
    shapes = (
        f"src/orbit/{package}/module_{number}.py",
        f"tests/test_{package}_{number}*.py",
        f"src/orbit/**/{package}_{number}/**" if number % 2 else f"**/helper_{number}.py",
    )
    return shapes[:GLOBS_PER_CONCEPT]


def _concepts() -> tuple[Concept, ...]:
    """``CONCEPTS`` concepts, each covering the globs :func:`_covers` gives it."""
    return tuple(
        Concept(f"docs/area/concept_{number}.md", "concept", "", None, _covers(number))
        for number in range(CONCEPTS)
    )


def _changed() -> tuple[str, ...]:
    """``CHANGED`` paths a long window of commits changed, spread over sources, tests and docs."""
    kinds = (
        "src/orbit/{package}/module_{number}.py",
        "src/orbit/agent/{package}/deep/{number}/file.py",
        "tests/test_{package}_{number}_scenarios.py",
        "docs/{package}/note_{number}.md",
    )
    return tuple(
        kinds[number % len(kinds)].format(
            package=PACKAGES[number % len(PACKAGES)], number=number * 7 % 1000
        )
        for number in range(CHANGED)
    )


def test_finding_the_touched_concepts_of_a_long_window(benchmark: BenchmarkFixture) -> None:
    concepts, changed = _concepts(), _changed()
    touched = benchmark(touched_concepts, concepts, changed)
    assert touched
