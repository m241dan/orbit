from pytest_benchmark.fixture import BenchmarkFixture

from orbit.agent.domain.knowledge import Concept, touched_concepts

CONCEPTS = 200
GLOBS_PER_CONCEPT = 3
CHANGED = 500
PACKAGES = ("domain", "application", "external", "execution", "tui", "protocol", "cli", "view")


def _make_covers(number: int) -> tuple[str, ...]:
    package = PACKAGES[number % len(PACKAGES)]
    shapes = (
        f"src/orbit/{package}/module_{number}.py",
        f"tests/test_{package}_{number}*.py",
        f"src/orbit/**/{package}_{number}/**" if number % 2 else f"**/helper_{number}.py",
    )
    return shapes[:GLOBS_PER_CONCEPT]


def _make_concepts() -> tuple[Concept, ...]:
    return tuple(
        Concept(f"docs/area/concept_{number}.md", "concept", "", None, _make_covers(number))
        for number in range(CONCEPTS)
    )


def _make_changed_paths() -> tuple[str, ...]:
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
    concepts, changed = _make_concepts(), _make_changed_paths()
    touched = benchmark(touched_concepts, concepts, changed)
    assert touched
