from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from itertools import groupby
from operator import itemgetter
from pathlib import PurePosixPath
from typing import assert_never

CONFTEST = "tests.conftest"
CONFTEST_PATH = "tests/conftest.py"
DRIVING_TEST = "tests.test_driving_skill"
DRIVER = "skills/driving-orbit/scripts/drive.py"
PROJECT_FILES = frozenset({"pyproject.toml", "uv.lock"})
MODULE_ROOTS = frozenset({"src", "tests", "docs", "web"})


@dataclass(frozen=True)
class Changes:
    paths: frozenset[str]
    deleted: frozenset[str]


@dataclass(frozen=True)
class TestTree:
    __test__ = False

    imports: Mapping[str, frozenset[str]]
    test_modules: frozenset[str]
    reads: Mapping[str, tuple[str, ...]]
    spawners: frozenset[str]
    driver_imports: frozenset[str]
    plugins: frozenset[str]


@dataclass(frozen=True)
class PickedTest:
    path: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RunAll:
    reason: str


@dataclass(frozen=True)
class RunNone:
    pass


@dataclass(frozen=True)
class RunPicked:
    picked: tuple[PickedTest, ...]
    changed_modules: tuple[str, ...]
    sources: tuple[str, ...]
    total: int


type Selection = RunAll | RunNone | RunPicked
type Edges = Mapping[str, frozenset[str]]


@dataclass(frozen=True)
class Surroundings:
    conftest_uses: frozenset[str]
    globs: tuple[str, ...]


@dataclass(frozen=True)
class Reach:
    changed_modules: tuple[str, ...]
    importers: Mapping[str, frozenset[str]]
    readers: Mapping[str, frozenset[str]]
    is_source_changed: bool
    spawners: frozenset[str]


def module_for_path(path: str) -> str | None:
    pure = PurePosixPath(path)
    if pure.suffix != ".py":
        return None
    if pure.parts[:2] == ("src", "orbit"):
        return name_module(pure.parts[1:-1], pure.stem)
    if pure.parts[0] == "tests":
        return name_module(pure.parts[:-1], pure.stem)
    return None


def name_module(packages: tuple[str, ...], stem: str) -> str:
    return ".".join(packages if stem == "__init__" else (*packages, stem))


def name_path(module: str) -> str:
    return f"{module.replace('.', '/')}.py"


def is_under(path: str, root: str) -> bool:
    return path.startswith(f"{root}/")


def is_python_source(path: str) -> bool:
    return is_under(path, "src") and path.endswith(".py")


def is_read(path: str, globs: Iterable[str]) -> bool:
    return any(PurePosixPath(path).full_match(glob) for glob in globs)


def list_ancestors(module: str) -> tuple[str, ...]:
    parts = module.split(".")
    return tuple(".".join(parts[:count]) for count in range(1, len(parts)))


def build_dependencies(tree: TestTree) -> dict[str, frozenset[str]]:
    modules = (
        set(tree.imports)
        | {target for targets in tree.imports.values() for target in targets}
        | tree.driver_imports
    )
    module_edges = {
        module: tree.imports.get(module, frozenset()) | frozenset(list_ancestors(module))
        for module in modules
    }
    return {**module_edges, DRIVER: tree.driver_imports}


def turn_edges(edges: Edges) -> dict[str, frozenset[str]]:
    pairs = sorted((target, source) for source, targets in edges.items() for target in targets)
    return {
        target: frozenset(source for _, source in group)
        for target, group in groupby(pairs, key=itemgetter(0))
    }


def walk_edges(edges: Edges, starts: frozenset[str]) -> frozenset[str]:
    return expand_frontier(edges, starts, starts)


def expand_frontier(edges: Edges, frontier: frozenset[str], seen: frozenset[str]) -> frozenset[str]:
    if not frontier:
        return seen
    following = (
        frozenset(target for module in frontier for target in edges.get(module, frozenset())) - seen
    )
    return expand_frontier(edges, following, seen | following)


def find_conftest_trigger(path: str, surroundings: Surroundings) -> str | None:
    return f"{path} changed" if path == CONFTEST_PATH else None


def find_conftest_use_trigger(path: str, surroundings: Surroundings) -> str | None:
    is_used = module_for_path(path) in surroundings.conftest_uses
    return f"{path} changed, which {CONFTEST_PATH} uses" if is_used else None


def find_project_trigger(path: str, surroundings: Surroundings) -> str | None:
    return f"{path} changed" if path in PROJECT_FILES else None


def find_source_data_trigger(path: str, surroundings: Surroundings) -> str | None:
    is_data = is_under(path, "src") and not path.endswith(".py")
    return f"{path} changed, which isn't Python" if is_data else None


def find_test_data_trigger(path: str, surroundings: Surroundings) -> str | None:
    is_data = is_under(path, "tests") and not path.endswith(".py")
    return f"{path} changed, which tests may read undeclared" if is_data else None


def find_unread_trigger(path: str, surroundings: Surroundings) -> str | None:
    is_unknown = path.split("/", 1)[0] not in MODULE_ROOTS and not is_read(path, surroundings.globs)
    return f"{path} changed, which no READS names" if is_unknown else None


TRIGGERS: tuple[Callable[[str, Surroundings], str | None], ...] = (
    find_conftest_trigger,
    find_conftest_use_trigger,
    find_project_trigger,
    find_source_data_trigger,
    find_test_data_trigger,
    find_unread_trigger,
)


def find_conftest_uses(tree: TestTree, dependencies: Edges) -> frozenset[str]:
    used = walk_edges(dependencies, frozenset({CONFTEST}) | tree.plugins)
    return frozenset(module for module in used if module.split(".")[0] == "tests")


def find_full_run_reason(changes: Changes, tree: TestTree, dependencies: Edges) -> str | None:
    surroundings = Surroundings(
        conftest_uses=find_conftest_uses(tree, dependencies),
        globs=tuple(glob for globs in tree.reads.values() for glob in globs),
    )
    reasons = (
        reason
        for path in sorted(changes.paths)
        for trigger in TRIGGERS
        if (reason := trigger(path, surroundings)) is not None
    )
    return next(reasons, None)


def list_changed_modules(changes: Changes) -> tuple[str, ...]:
    return tuple(
        sorted(module for path in changes.paths if (module := module_for_path(path)) is not None)
    )


def find_readers(path: str, tree: TestTree, importers: Edges) -> frozenset[str]:
    readers = frozenset(module for module, globs in tree.reads.items() if is_read(path, globs))
    return walk_edges(importers, readers)


def build_reach(changes: Changes, tree: TestTree, dependencies: Edges) -> Reach:
    importers = turn_edges(dependencies)
    changed_modules = list_changed_modules(changes)
    return Reach(
        changed_modules=changed_modules,
        importers={
            module: walk_edges(importers, frozenset({module})) for module in changed_modules
        },
        readers={path: find_readers(path, tree, importers) for path in sorted(changes.paths)},
        is_source_changed=any(is_python_source(path) for path in changes.paths),
        spawners=tree.spawners,
    )


def word_changed(test: str, reach: Reach) -> str | None:
    return "changed" if test in reach.changed_modules else None


def word_imports(test: str, reach: Reach) -> str | None:
    imported = [
        module
        for module in reach.changed_modules
        if module != test and test in reach.importers[module]
    ]
    if not imported:
        return None
    more = f" (and {len(imported) - 1} more)" if len(imported) > 1 else ""
    return f"imports {imported[0]}{more}"


def word_reads(test: str, reach: Reach) -> str | None:
    paths = [path for path, readers in reach.readers.items() if test in readers]
    return f"reads {paths[0]}" if paths else None


def word_driver(test: str, reach: Reach) -> str | None:
    driven = [module for module in reach.changed_modules if DRIVER in reach.importers[module]]
    return f"runs drive.py, which imports {driven[0]}" if test == DRIVING_TEST and driven else None


def word_spawner(test: str, reach: Reach) -> str | None:
    is_spawning = test in reach.spawners and reach.is_source_changed
    return "starts a Python subprocess" if is_spawning else None


REASONS: tuple[Callable[[str, Reach], str | None], ...] = (
    word_changed,
    word_imports,
    word_reads,
    word_driver,
    word_spawner,
)


def list_reasons(test: str, reach: Reach) -> tuple[str, ...]:
    return tuple(reason for word in REASONS if (reason := word(test, reach)) is not None)


def pick_affected(tree: TestTree, reach: Reach) -> tuple[PickedTest, ...]:
    tests = (PickedTest(name_path(test), list_reasons(test, reach)) for test in tree.test_modules)
    return tuple(sorted((test for test in tests if test.reasons), key=lambda test: test.path))


def pick_tests(changes: Changes, tree: TestTree) -> Selection:
    dependencies = build_dependencies(tree)
    reason = find_full_run_reason(changes, tree, dependencies)
    if reason is not None:
        return RunAll(reason)
    reach = build_reach(changes, tree, dependencies)
    picked = pick_affected(tree, reach)
    if not picked:
        return RunNone()
    return RunPicked(
        picked=picked,
        changed_modules=reach.changed_modules,
        sources=tuple(
            sorted(path for path in changes.paths - changes.deleted if is_python_source(path))
        ),
        total=len(tree.test_modules),
    )


def word_picked(selection: RunPicked) -> tuple[str, ...]:
    modules = ", ".join(selection.changed_modules) or "none"
    return (
        f"Affected tests only ({len(selection.picked)} of {selection.total} modules); "
        "verification runs the full suite.",
        f"Changed modules: {modules}",
        *(f"{test.path}: {'; '.join(test.reasons)}" for test in selection.picked),
    )


def word_selection(selection: Selection) -> tuple[str, ...]:
    match selection:
        case RunPicked():
            return word_picked(selection)
        case RunAll(reason=reason):
            return (f"Full suite: {reason}.",)
        case RunNone():
            return ("No tests affected: none of the changed files is one a Python test reads.",)
        case _:
            assert_never(selection)
