import ast
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from itertools import groupby
from operator import itemgetter
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import assert_never

import grimp
import pytest
from coverage.files import GlobMatcher, abs_file
from grimp.exceptions import GrimpException

from orbit.agent.domain.proofs import SPEC_FOLDER, is_spec_path
from orbit.wording import join_capped

CONFTEST = "tests.conftest"
CONFTEST_PATH = "tests/conftest.py"
DRIVING_TEST = "tests.test_driving_skill"
DRIVER = "skills/driving-orbit/scripts/drive.py"
PROJECT_FILES = frozenset({"pyproject.toml", "uv.lock"})
MODULE_ROOTS = frozenset({"src", "tests", "docs", "web"})
ROOT = Path(__file__).parent.parent
PACKAGES = ("orbit", "tests")
CHANGED_SINCE = "ORBIT_CHANGED_SINCE"
SPAWN_MARK = "sys.executable"
QUOTED_SCRIPT = re.compile(r"""(?=(["'])([^"'\s/\\]+\.py)\1)""")
READS = "READS"
READS_REFUSAL = f"{READS} isn't a non-empty list of string literals"
PLUGINS = "pytest_plugins"
PLUGINS_REFUSAL = f"{PLUGINS} isn't a list of strings"
PROJECT_CONFIG = "pyproject.toml"
OMIT = "omit"
LEAVE_OUT_PODMAN = ("-m", "not podman")
SHOW_SLOWEST = ("--durations=25", "--durations-min=0.5")
PASSING_EXIT_CODES = (pytest.ExitCode.OK, pytest.ExitCode.NO_TESTS_COLLECTED)


@dataclass(frozen=True)
class Changes:
    paths: frozenset[str]
    deleted: frozenset[str]


@dataclass(frozen=True)
class TestTree:
    __test__ = False

    imports: Mapping[str, frozenset[str]]
    import_roots: Mapping[str, frozenset[str]]
    test_modules: frozenset[str]
    reads: Mapping[str, tuple[str, ...]]
    spawners: frozenset[str]
    starters: Mapping[str, frozenset[str]]
    driver_imports: frozenset[str]
    plugins: frozenset[str]


@dataclass(frozen=True)
class InvalidReads:
    reason: str


type Reads = tuple[str, ...] | InvalidReads


@dataclass(frozen=True)
class NotStrings:
    pass


type Strings = tuple[str, ...] | NotStrings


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
    is_child_code_changed: bool
    spawners: frozenset[str]
    started: Mapping[str, Mapping[str, str]]


def find_module(path: str) -> str | None:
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


type IsOmitted = Callable[[str], bool]


def is_never_omitted(path: str) -> bool:
    return False


def build_omit_matcher(root: Path, omit: Iterable[str]) -> IsOmitted:
    matcher = GlobMatcher(prepare_omit(root, omit))
    return lambda path: matcher.match(abs_file(str(root / path)))


def prepare_omit(root: Path, omit: Iterable[str]) -> tuple[str, ...]:
    return tuple(
        prepared
        for pattern in omit
        for prepared in (
            (pattern,)
            if pattern.startswith(("*", "?"))
            else (pattern, abs_file(str(root / pattern)))
        )
    )


def is_measured(path: str, is_omitted: IsOmitted) -> bool:
    return is_python_source(path) and not is_omitted(path)


def is_child_code(path: str) -> bool:
    return is_python_source(path) or is_test_script(path)


def is_test_script(path: str) -> bool:
    module = find_module(path)
    return module is not None and is_under(path, "tests") and not is_test_module(module)


def is_read(path: str, globs: Iterable[str]) -> bool:
    return any(is_matched(path, glob) for glob in globs)


def is_matched(path: str, glob: str) -> bool:
    return PurePosixPath(path).full_match(glob)


def read_reads(source: str) -> Reads | None:
    return find_reads(ast.parse(source))


def find_reads(tree: ast.Module) -> Reads | None:
    strings = find_strings(tree, READS)
    match strings:
        case None:
            return None
        case tuple() if strings:
            return strings
        case _:
            return InvalidReads(READS_REFUSAL)


def find_plugins(tree: ast.Module) -> tuple[str, ...]:
    strings = find_strings(tree, PLUGINS)
    if isinstance(strings, NotStrings):
        raise ValueError(PLUGINS_REFUSAL)
    return () if strings is None else strings


def find_strings(tree: ast.Module, name: str) -> Strings | None:
    values = [
        value for statement in tree.body if (value := find_assigned(statement, name)) is not None
    ]
    return check_string_list(values[-1]) if values else None


def find_assigned(statement: ast.stmt, name: str) -> ast.expr | None:
    match statement:
        case ast.Assign(targets=targets, value=value):
            return value if is_named(targets, name) else None
        case ast.AnnAssign(target=target, value=value):
            return value if is_named([target], name) else None
        case _:
            return None


def is_named(targets: Sequence[ast.expr], name: str) -> bool:
    return any(isinstance(target, ast.Name) and target.id == name for target in targets)


def check_string_list(value: ast.expr) -> Strings:
    if not isinstance(value, ast.List):
        return NotStrings()
    strings = tuple(
        string for element in value.elts if (string := find_string(element)) is not None
    )
    return strings if len(strings) == len(value.elts) else NotStrings()


def find_string(element: ast.expr) -> str | None:
    match element:
        case ast.Constant(value=str(value)):
            return value
        case _:
            return None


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
    is_used = find_module(path) in surroundings.conftest_uses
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
        sorted(module for path in changes.paths if (module := find_module(path)) is not None)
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
        is_child_code_changed=any(is_child_code(path) for path in changes.paths),
        spawners=tree.spawners,
        started={
            path: find_started(path, tree, importers)
            for path in sorted(changes.paths)
            if is_test_script(path)
        },
    )


def find_started(script: str, tree: TestTree, importers: Edges) -> dict[str, str]:
    name = PurePosixPath(script).name
    starters = sorted(
        (module for module, names in tree.starters.items() if name in names), reverse=True
    )
    return {
        test: name_path(starter)
        for starter in starters
        for test in walk_edges(importers, frozenset({starter})) & tree.test_modules
    }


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
    return f"imports {join_capped(imported, 1)}"


def word_reads(test: str, reach: Reach) -> str | None:
    paths = [path for path, readers in reach.readers.items() if test in readers]
    return f"reads {paths[0]}" if paths else None


def word_driver(test: str, reach: Reach) -> str | None:
    driven = [module for module in reach.changed_modules if DRIVER in reach.importers[module]]
    return f"runs drive.py, which imports {driven[0]}" if test == DRIVING_TEST and driven else None


def word_spawner(test: str, reach: Reach) -> str | None:
    is_spawning = test in reach.spawners and reach.is_child_code_changed
    return "starts a Python subprocess" if is_spawning else None


def word_starter(test: str, reach: Reach) -> str | None:
    starts = [
        (script, started[test]) for script, started in reach.started.items() if test in started
    ]
    return f"starts {starts[0][0]} through {starts[0][1]}" if starts else None


REASONS: tuple[Callable[[str, Reach], str | None], ...] = (
    word_changed,
    word_imports,
    word_reads,
    word_driver,
    word_spawner,
    word_starter,
)


def find_reasons(test: str, reach: Reach) -> tuple[str, ...]:
    return tuple(reason for word in REASONS if (reason := word(test, reach)) is not None)


def pick_affected(tree: TestTree, reach: Reach) -> tuple[PickedTest, ...]:
    tests = (PickedTest(name_path(test), find_reasons(test, reach)) for test in tree.test_modules)
    return tuple(sorted((test for test in tests if test.reasons), key=lambda test: test.path))


def drop_spec_changes(changes: Changes) -> Changes:
    paths = frozenset(path for path in changes.paths if not is_spec_path(path, SPEC_FOLDER))
    return Changes(paths=paths, deleted=changes.deleted & paths)


def pick_tests(
    changes: Changes, tree: TestTree, is_omitted: IsOmitted = is_never_omitted
) -> Selection:
    dependencies = build_dependencies(tree)
    tested = drop_spec_changes(changes)
    reason = find_full_run_reason(tested, tree, dependencies)
    if reason is not None:
        return RunAll(reason)
    reach = build_reach(tested, tree, dependencies)
    picked = pick_affected(tree, reach)
    if not picked:
        return RunNone()
    return RunPicked(
        picked=picked,
        changed_modules=reach.changed_modules,
        sources=tuple(
            sorted(path for path in tested.paths - tested.deleted if is_measured(path, is_omitted))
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


type Run = Callable[[Sequence[str]], int]


@dataclass(frozen=True)
class Source:
    path: str
    text: str
    imports: frozenset[str]
    import_roots: frozenset[str]
    reads: tuple[str, ...]


def run_in(root: Path, command: Sequence[str]) -> int:
    return subprocess.run(command, cwd=root, check=False).returncode


RUN_IN_ROOT: Run = partial(run_in, ROOT)


def main(
    environ: Mapping[str, str] = os.environ,
    root: Path = ROOT,
    run: Run = RUN_IN_ROOT,
) -> int:
    selection = select_tests(environ.get(CHANGED_SINCE, ""), root)
    print("\n".join(word_selection(selection)), flush=True)
    return run_selection(selection, run)


def select_tests(since: str, root: Path) -> Selection:
    if not since:
        return RunAll(f"{CHANGED_SINCE} isn't set")
    changes = list_changes(since, root)
    if isinstance(changes, RunAll):
        return changes
    tree = read_tree_or_reason(root)
    if isinstance(tree, RunAll):
        return tree
    omit = read_omit_or_reason(root)
    if isinstance(omit, RunAll):
        return omit
    return pick_tests(changes, tree, build_omit_matcher(root, omit))


def list_changes(since: str, root: Path) -> Changes | RunAll:
    try:
        paths = list_git_paths(
            root, "diff", "--name-only", "--no-renames", "-z", "--end-of-options", since, "--"
        ) | list_git_paths(root, "ls-files", "--others", "--exclude-standard", "-z")
    except subprocess.CalledProcessError as error:
        first_line = next(iter(error.stderr.splitlines()), "")
        return RunAll(f"git couldn't list the changes since {since}: {first_line}")
    return Changes(
        paths=paths, deleted=frozenset(path for path in paths if not (root / path).exists())
    )


def list_git_paths(root: Path, *args: str) -> frozenset[str]:
    result = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)
    return frozenset(path for path in result.stdout.split("\0") if path)


def read_tree_or_reason(root: Path) -> TestTree | RunAll:
    try:
        return read_tree(root)
    except (GrimpException, SyntaxError, ValueError, OSError) as error:
        return RunAll(f"couldn't read the imports: {error}")


def read_omit_or_reason(root: Path) -> tuple[str, ...] | RunAll:
    try:
        return read_omit(root / PROJECT_CONFIG)
    except (ValueError, OSError) as error:
        return RunAll(f"couldn't read coverage's {OMIT} patterns: {error}")


def read_omit(config: Path) -> tuple[str, ...]:
    if not config.exists():
        return ()
    settings = tomllib.loads(config.read_text(encoding="utf-8"))
    run_settings = settings.get("tool", {}).get("coverage", {}).get("run", {})
    return check_omit(run_settings.get(OMIT, []))


def read_tree(root: Path) -> TestTree:
    sources = read_sources(root)
    with prepend_import_paths(root):
        graph = grimp.build_graph(*PACKAGES, cache_dir=None)
    return TestTree(
        imports=MappingProxyType(fill_imports(graph, sources)),
        import_roots=MappingProxyType(
            {module: source.import_roots for module, source in sources.items()}
        ),
        test_modules=frozenset(module for module in sources if is_test_module(module)),
        reads=MappingProxyType(
            {module: source.reads for module, source in sources.items() if source.reads}
        ),
        spawners=list_spawners(sources),
        starters=MappingProxyType(list_starters(sources)),
        driver_imports=read_driver_imports(root),
        plugins=read_plugins(root),
    )


def list_spawners(sources: Mapping[str, Source]) -> frozenset[str]:
    tests = (module for module in sources if is_test_module(module))
    return frozenset(module for module in tests if SPAWN_MARK in sources[module].text)


def list_starters(sources: Mapping[str, Source]) -> dict[str, frozenset[str]]:
    named = {module: name_scripts(source) for module, source in sources.items()}
    return {module: names for module, names in named.items() if names}


def name_scripts(source: Source) -> frozenset[str]:
    if not is_test_script(source.path) or SPAWN_MARK not in source.text:
        return frozenset()
    return frozenset(match.group(2) for match in QUOTED_SCRIPT.finditer(source.text))


def read_driver_imports(root: Path) -> frozenset[str]:
    imports = list_imports(parse_file(root / DRIVER), "")
    return frozenset(module for module in imports if module.split(".")[0] == "orbit")


def read_plugins(root: Path) -> frozenset[str]:
    plugins = find_plugins(parse_file(root / CONFTEST_PATH))
    return frozenset(module for module in plugins if is_project_module(module))


@contextmanager
def prepend_import_paths(root: Path) -> Iterator[None]:
    saved = list(sys.path)
    sys.path[:0] = [str(root), str(root / "src")]
    try:
        yield
    finally:
        sys.path[:] = saved


def read_sources(root: Path) -> dict[str, Source]:
    files = sorted((root / "src" / "orbit").rglob("*.py")) + sorted((root / "tests").rglob("*.py"))
    paths = (file.relative_to(root).as_posix() for file in files)
    return {
        module: read_source(root, path, module)
        for path in paths
        if (module := find_module(path)) is not None
    }


def read_source(root: Path, path: str, module: str) -> Source:
    file = root / path
    text = file.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(file))
    package = module if file.stem == "__init__" else module.rpartition(".")[0]
    imports = list_imports(tree, package)
    return Source(
        path=path,
        text=text,
        imports=frozenset(name for name in imports if is_project_module(name)),
        import_roots=frozenset(name.split(".")[0] for name in imports),
        reads=read_test_reads(tree) if module.split(".")[0] == "tests" else (),
    )


def read_test_reads(tree: ast.Module) -> tuple[str, ...]:
    reads = find_reads(tree)
    if isinstance(reads, InvalidReads):
        raise ValueError(reads.reason)
    return reads or ()


def parse_file(file: Path) -> ast.Module:
    return ast.parse(file.read_text(encoding="utf-8"), filename=str(file))


def is_project_module(module: str) -> bool:
    return module.split(".")[0] in PACKAGES


def is_test_module(module: str) -> bool:
    parts = module.split(".")
    return len(parts) == 2 and parts[0] == "tests" and parts[1].startswith("test_")


def list_imports(tree: ast.Module, package: str) -> frozenset[str]:
    return frozenset(name for node in ast.walk(tree) for name in name_imports(node, package))


def name_imports(node: ast.AST, package: str) -> tuple[str, ...]:
    match node:
        case ast.Import(names=names):
            return tuple(alias.name for alias in names)
        case ast.ImportFrom():
            return name_from_imports(node, package)
        case _:
            return ()


def name_from_imports(node: ast.ImportFrom, package: str) -> tuple[str, ...]:
    base = resolve_import_base(package, node.module, node.level)
    names = (alias.name for alias in node.names if alias.name != "*")
    return (base, *(f"{base}.{name}" for name in names))


def resolve_import_base(package: str, module: str | None, level: int) -> str:
    parts = package.split(".")
    kept = parts[: len(parts) - level + 1] if level else []
    return ".".join([*kept, *([module] if module else [])])


def check_omit(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{OMIT} isn't a list of strings")
    return tuple(value)


def fill_imports(
    graph: grimp.ImportGraph, sources: Mapping[str, Source]
) -> dict[str, frozenset[str]]:
    modules = frozenset(graph.modules)
    return {
        module: list_module_imports(graph, module, source.imports, modules)
        for module, source in sources.items()
    }


def list_module_imports(
    graph: grimp.ImportGraph, module: str, imports: frozenset[str], modules: frozenset[str]
) -> frozenset[str]:
    if module not in modules:
        return imports
    return frozenset(graph.find_modules_directly_imported_by(module)) | (imports - modules)


def run_selection(selection: Selection, run: Run) -> int:
    match selection:
        case RunPicked():
            return run_picked(selection, run)
        case RunAll():
            return run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    *LEAVE_OUT_PODMAN,
                    *SHOW_SLOWEST,
                    "--cov",
                    "--cov-fail-under=100",
                ]
            )
        case RunNone():
            return 0
        case _:
            assert_never(selection)


def run_picked(selection: RunPicked, run: Run) -> int:
    tests_code = run(
        [
            sys.executable,
            "-m",
            "pytest",
            *LEAVE_OUT_PODMAN,
            *SHOW_SLOWEST,
            *(test.path for test in selection.picked),
            "--cov",
            "--cov-report=",
            "--cov-fail-under=0",
        ]
    )
    if tests_code not in PASSING_EXIT_CODES:
        return tests_code
    if not selection.sources:
        return 0
    return run(
        [
            sys.executable,
            "-m",
            "coverage",
            "report",
            f"--include={','.join(selection.sources)}",
            "--fail-under=100",
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
