import ast
import hashlib
import math
import os
import re
import signal
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import takewhile
from pathlib import Path, PurePosixPath
from typing import assert_never

from pydantic import BaseModel, ConfigDict, ValidationError

from orbit.agent.domain.background_findings import FINDINGS_FOLDER, MAX_FINDING_BYTES
from orbit.agent.domain.background_tests import (
    BACKGROUND_SECONDS_VARIABLE,
    FINISHED_EXIT,
    MORE_EXIT,
)
from orbit.wording import CUT_MARK, keep_head_bytes, shorten_commit

ROOT = Path(__file__).parent.parent
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools.affected_tests import (  # noqa: E402
    CONFTEST,
    PROJECT_FILES,
    Edges,
    TestTree,
    build_dependencies,
    is_matched,
    list_imports,
    module_for_path,
    name_path,
    read_tree,
    turn_edges,
    walk_edges,
)
from tools.background_round import (  # noqa: E402
    BAD_BUDGET,
    BROKEN_EXIT,
    Broken,
    Clock,
    CommandResult,
    Finished,
    Stopping,
    TimedOut,
    delete_findings,
    find_kept,
    make_key,
    parse_budget,
    read_monotonic,
    run_process,
    word_broken,
    write_atomically,
    write_finding,
)

HEADLESS_RULES_CONTRACT = "Headless rules do no I/O"
OTHER_DOMAIN_MODULES = (
    "orbit.agent.domain",
    "orbit.protocol",
    "orbit.tracing.redaction",
    "orbit.web.rules",
    "orbit.web.closes",
)
REPORT_AFTER_RUNS = 3
SURVIVING_EXITS = frozenset({0, 33})
UNREACHED_MARK = "could not find any test case for any mutant"
MUTATION_FOLDER = "mutation"
MUTANTS_FOLDER = "mutants"
PROGRESS_FILE = "progress.json"
CONFIG_FILE = "setup.cfg"
STAGE_LINKS = ("src", "tests", "pyproject.toml", "uv.lock")
COPIED_BY_MUTMUT = frozenset({"src", "tests"})
MUTMUT_RESULTS_SUFFIX = ".meta"
MUTANT_MARK = "__mutmut_"
CLASS_SEPARATOR = "ǁ"
FUNCTION_PREFIX = "x_"
MAX_LISTED_TESTS = 20
RESERVE = timedelta(seconds=10)
MIN_STEP = timedelta(seconds=20)
TOKEN = re.compile(r"\w+|[^\w\s]+")
SAFE_ROOT = re.compile(r"[\w.-]+")
CHANGE_MARK = re.compile(r"^@(\d+)$", re.MULTILINE)
CHANGE_FORMAT = "--format=@%ct"
TEST_PACKAGE = "tests"
GLOB_MAGIC = re.compile(r"[*?\[]")
MUTMUT_RUN = ("run", "--max-children", "1")
PYTEST_ARGUMENTS = ("-n", "0")
INTERRUPT = Stopping(signal.SIGINT, timedelta(seconds=10))


@dataclass(frozen=True)
class Graph:
    importers: Edges
    dependencies: Edges
    test_modules: frozenset[str]
    reads: Mapping[str, tuple[str, ...]]


@dataclass(frozen=True)
class BlobIndex:
    modules: Mapping[str, str]
    reads: Mapping[str, frozenset[str]]
    shared: frozenset[str]


@dataclass(frozen=True)
class Mutant:
    name: str
    exit_code: int | None
    line: int


@dataclass(frozen=True)
class Candidate:
    mutant: Mutant
    key: str
    diff: str


@dataclass(frozen=True)
class Finding:
    candidate: Candidate
    path: str
    source: str | None
    tests: tuple[str, ...]


class Survivor(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str
    runs: int
    fingerprint: str


class Shown(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    diff: str


class ShownFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fingerprint: str
    mutants: dict[str, Shown] = {}


class Progress(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    done: dict[str, str] = {}
    shown: dict[str, ShownFile] = {}
    survivors: dict[str, Survivor] = {}
    findings: dict[str, tuple[str, ...]] = {}


class MutmutResults(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    exit_code_by_key: dict[str, int | None]
    source_span_by_key: dict[str, tuple[int, int, int, int]] = {}


@dataclass(frozen=True)
class FileDone:
    pass


@dataclass(frozen=True)
class Stopped:
    pass


@dataclass(frozen=True)
class Ran:
    output: str


type FileOutcome = FileDone | Stopped | Broken
type MutmutOutcome = Ran | Stopped | Broken


@dataclass(frozen=True)
class RoundFinished:
    commit: str
    total: int


@dataclass(frozen=True)
class RoundMore:
    commit: str
    done: int
    total: int


type RoundOutcome = RoundFinished | RoundMore | Broken


type RunCommand = Callable[[Sequence[str], Path, timedelta], CommandResult]
type ReadTree = Callable[[Path], TestTree]


class GitFailed(Exception):
    pass


def list_headless_rules(pyproject: str) -> tuple[str, ...]:
    contracts = tomllib.loads(pyproject)["tool"]["importlinter"]["contracts"]
    headless = next(each for each in contracts if each["name"] == HEADLESS_RULES_CONTRACT)
    return tuple(headless["source_modules"])


def list_domain_modules(pyproject: str) -> tuple[str, ...]:
    return OTHER_DOMAIN_MODULES + list_headless_rules(pyproject)


def is_domain_module(module: str, domain_modules: Sequence[str]) -> bool:
    return any(module == domain or module.startswith(f"{domain}.") for domain in domain_modules)


def is_domain_path(path: str, domain_modules: Sequence[str]) -> bool:
    module = module_for_path(path)
    return (
        module is not None
        and path.startswith("src/")
        and all(part.isidentifier() for part in module.split("."))
        and is_domain_module(module, domain_modules)
    )


def list_domain_paths(paths: Iterable[str], domain_modules: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted(path for path in paths if is_domain_path(path, domain_modules)))


def parse_last_changes(log: str) -> dict[str, int]:
    parts = CHANGE_MARK.split(log)
    commits = list(zip(parts[1::2], parts[2::2], strict=True))
    return {
        path: int(stamp)
        for stamp, names in reversed(commits)
        for path in names.splitlines()
        if path
    }


def order_by_change(paths: Iterable[str], last_changes: Mapping[str, int]) -> tuple[str, ...]:
    return tuple(sorted(paths, key=lambda path: (-last_changes.get(path, math.inf), path)))


def build_graph(tree: TestTree) -> Graph:
    dependencies = build_dependencies(tree)
    return Graph(
        importers=turn_edges(dependencies),
        dependencies=dependencies,
        test_modules=tree.test_modules,
        reads=tree.reads,
    )


def pick_file_tests(graph: Graph, path: str) -> tuple[str, ...]:
    module = module_for_path(path)
    if module is None:
        return ()
    reached = walk_edges(graph.importers, frozenset({module}))
    return tuple(sorted(reached & graph.test_modules))


def parse_blobs(tree: str) -> dict[str, str]:
    entries = (entry.partition("\t") for entry in tree.split("\0") if entry)
    return {path: details.split()[-1] for details, _, path in entries}


def is_test_helper(module: str) -> bool:
    return module == TEST_PACKAGE or module.startswith(f"{TEST_PACKAGE}.")


def list_conftest_helpers(graph: Graph) -> frozenset[str]:
    helper_edges = {
        module: frozenset(target for target in targets if is_test_helper(target))
        for module, targets in graph.dependencies.items()
        if is_test_helper(module)
    }
    return walk_edges(helper_edges, frozenset({CONFTEST}))


def list_reached_modules(graph: Graph, path: str) -> frozenset[str]:
    tests = walk_edges(graph.dependencies, frozenset(pick_file_tests(graph, path)))
    module = module_for_path(path)
    return tests if module is None else tests | {module}


def find_literal_prefix(glob: str) -> str:
    return GLOB_MAGIC.split(glob, maxsplit=1)[0]


def list_glob_matches(glob: str, paths: Iterable[str]) -> frozenset[str]:
    prefix = find_literal_prefix(glob)
    return frozenset(path for path in paths if path.startswith(prefix) and is_matched(path, glob))


def list_read_matches(graph: Graph, blobs: Mapping[str, str]) -> dict[str, frozenset[str]]:
    globs = {glob for each in graph.reads.values() for glob in each}
    return {glob: list_glob_matches(glob, blobs) for glob in sorted(globs)}


def build_blob_index(graph: Graph, blobs: Mapping[str, str]) -> BlobIndex:
    modules = {module: path for path in blobs if (module := module_for_path(path)) is not None}
    reads = list_read_matches(graph, blobs)
    helpers = list_module_paths(graph, list_conftest_helpers(graph), modules, reads)
    return BlobIndex(modules=modules, reads=reads, shared=helpers | (PROJECT_FILES & blobs.keys()))


def list_module_paths(
    graph: Graph,
    modules: Iterable[str],
    paths: Mapping[str, str],
    reads: Mapping[str, frozenset[str]],
) -> frozenset[str]:
    used = frozenset(modules)
    return frozenset(
        {paths[module] for module in used if module in paths}
        | {each for module in used for glob in graph.reads.get(module, ()) for each in reads[glob]}
    )


def list_fingerprinted_paths(graph: Graph, path: str, index: BlobIndex) -> frozenset[str]:
    reached = list_reached_modules(graph, path)
    return list_module_paths(graph, reached, index.modules, index.reads) | index.shared


def fingerprint_files(
    graph: Graph, paths: Iterable[str], blobs: Mapping[str, str]
) -> dict[str, str]:
    index = build_blob_index(graph, blobs)
    return {path: hash_blobs(list_fingerprinted_paths(graph, path, index), blobs) for path in paths}


def fingerprint_file(graph: Graph, path: str, blobs: Mapping[str, str]) -> str:
    return fingerprint_files(graph, (path,), blobs)[path]


def hash_blobs(paths: Iterable[str], blobs: Mapping[str, str]) -> str:
    lines = "\n".join(f"{each} {blobs[each]}" for each in sorted(paths))
    return hashlib.sha256(lines.encode()).hexdigest()


def list_read_roots(graph: Graph, tests: Iterable[str]) -> tuple[str, ...]:
    used = walk_edges(graph.dependencies, frozenset(tests))
    roots = {
        PurePosixPath(glob).parts[0] for module in used for glob in graph.reads.get(module, ())
    }
    return tuple(sorted(root for root in roots - COPIED_BY_MUTMUT if SAFE_ROOT.fullmatch(root)))


def list_import_roots(source: str, package: str) -> frozenset[str]:
    return frozenset(name.split(".")[0] for name in list_imports(ast.parse(source), package))


def list_test_modules_used(graph: Graph, tests: Iterable[str]) -> tuple[str, ...]:
    used = walk_edges(graph.dependencies, frozenset(tests)) | list_conftest_helpers(graph)
    return tuple(sorted(module for module in used if is_test_helper(module)))


def pick_stage_roots(imported: Iterable[str], folders: frozenset[str]) -> tuple[str, ...]:
    return tuple(
        sorted(
            root
            for root in set(imported) & folders
            if root not in COPIED_BY_MUTMUT and SAFE_ROOT.fullmatch(root)
        )
    )


def find_step_timeout(deadline: timedelta, now: timedelta) -> timedelta | None:
    room = deadline - now - RESERVE
    return room if room >= MIN_STEP else None


def word_option(name: str, values: Sequence[str]) -> tuple[str, ...]:
    if not values:
        return ()
    return (f"{name} =", *(f"    {value}" for value in values))


def word_mutmut_config(path: str, tests: Sequence[str], also_copy: Sequence[str]) -> str:
    lines = (
        "[mutmut]",
        "source_paths = src",
        f"mutants_dir = {MUTANTS_FOLDER}",
        f"only_mutate = {path}",
        *word_option("pytest_add_cli_args_test_selection", tests),
        *word_option("pytest_add_cli_args", PYTEST_ARGUMENTS),
        *word_option("also_copy", also_copy),
        "disable_mutation_types = string",
        "use_git_change_detection = false",
    )
    return "\n".join(lines) + "\n"


def parse_mutants(text: str) -> tuple[Mutant, ...]:
    results = MutmutResults.model_validate_json(text)
    return tuple(
        Mutant(name, code, results.source_span_by_key.get(name, (0, 0, 0, 0))[0])
        for name, code in results.exit_code_by_key.items()
    )


def is_surviving(exit_code: int | None) -> bool:
    return exit_code in SURVIVING_EXITS


def number_mutant(name: str) -> int:
    number = name.rpartition(MUTANT_MARK)[2]
    return int(number) if number.isdigit() else 0


def name_function(mutant: str) -> str:
    module, _, local = mutant.partition(MUTANT_MARK)[0].rpartition(".")
    parts = local.split(CLASS_SEPARATOR)
    name = ".".join(parts[1:]) if len(parts) > 1 else local.removeprefix(FUNCTION_PREFIX)
    return f"{module}.{name}"


def list_change_lines(diff: str) -> tuple[str, ...]:
    return tuple(
        line
        for line in diff.splitlines()
        if line.startswith(("-", "+")) and not line.startswith(("---", "+++"))
    )


def count_common(first: Sequence[str], second: Sequence[str]) -> int:
    return sum(
        1 for _ in takewhile(lambda pair: pair[0] == pair[1], zip(first, second, strict=False))
    )


def list_side(change: Sequence[str], mark: str) -> list[str]:
    return [line[1:] for line in change if line.startswith(mark)]


def word_tokens(tokens: Sequence[str]) -> str:
    return " ".join(tokens) or "nothing"


def word_change(change: Sequence[str]) -> str | None:
    removed, added = list_side(change, "-"), list_side(change, "+")
    if len(removed) != 1 or len(added) != 1:
        return None
    before, after = TOKEN.findall(removed[0]), TOKEN.findall(added[0])
    head = count_common(before, after)
    tail = count_common(before[head:][::-1], after[head:][::-1])
    gone = word_tokens(before[head : len(before) - tail])
    return f"{gone} became {word_tokens(after[head : len(after) - tail])}"


def word_title(candidate: Candidate) -> str:
    function = name_function(candidate.mutant.name)
    change = word_change(list_change_lines(candidate.diff)) or "changed"
    return f"Untested: {function} {change}"


def strip_show_heading(output: str) -> str:
    lines = output.splitlines()
    return "\n".join(lines[1:] if lines and lines[0].startswith("# ") else lines)


def word_tests(tests: Sequence[str]) -> str:
    listed = "\n".join(f"- {test}" for test in tests[:MAX_LISTED_TESTS])
    unlisted = len(tests) - MAX_LISTED_TESTS
    return f"{listed}\n- and {unlisted} more" if unlisted > 0 else listed


def word_finding(finding: Finding) -> str:
    candidate = finding.candidate
    function = name_function(candidate.mutant.name)
    sections = (
        word_title(candidate),
        f"A mutant of `{function}`, in {finding.path} at line {candidate.mutant.line}, "
        f"survived {REPORT_AFTER_RUNS} runs of the tests that can reach it: no test checks "
        "what this change breaks.",
        f"The change:\n\n```diff\n{candidate.diff}\n```",
        f"The tests that ran:\n\n{word_tests(finding.tests)}",
        *(
            ()
            if finding.source is None
            else (f"The function:\n\n```python\n{finding.source}\n```",)
        ),
    )
    return keep_head_bytes("\n\n".join(sections) + "\n", MAX_FINDING_BYTES, CUT_MARK)


def has_functions(source: str) -> bool:
    return any(
        isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        for node in ast.walk(ast.parse(source))
    )


def is_function_at(node: ast.AST, name: str, line: int) -> bool:
    return (
        isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name == name
        and node.lineno <= line <= (node.end_lineno or node.lineno)
    )


def find_function_source(source: str, function: str, line: int) -> str | None:
    name = function.rpartition(".")[2]
    nodes = (node for node in ast.walk(ast.parse(source)) if is_function_at(node, name, line))
    found = next(nodes, None)
    return None if found is None else ast.get_source_segment(source, found)


def start_progress(progress: Progress, fingerprints: Mapping[str, str]) -> Progress:
    kept = frozenset(fingerprints)
    return Progress(
        done=keep_current_done(progress.done, fingerprints),
        shown=keep_current_shown(progress.shown, fingerprints),
        survivors={
            key: survivor for key, survivor in progress.survivors.items() if survivor.path in kept
        },
        findings={path: keys for path, keys in progress.findings.items() if path in kept},
    )


def keep_current_done(done: Mapping[str, str], fingerprints: Mapping[str, str]) -> dict[str, str]:
    return {path: each for path, each in done.items() if fingerprints.get(path) == each}


def keep_current_shown(
    shown: Mapping[str, ShownFile], fingerprints: Mapping[str, str]
) -> dict[str, ShownFile]:
    return {
        path: each for path, each in shown.items() if fingerprints.get(path) == each.fingerprint
    }


def list_gone_findings(progress: Progress, paths: Sequence[str]) -> tuple[str, ...]:
    kept = frozenset(paths)
    return tuple(
        key for path, keys in sorted(progress.findings.items()) if path not in kept for key in keys
    )


def find_shown(progress: Progress, path: str, fingerprint: str, mutant: str) -> Shown | None:
    shown = progress.shown.get(path)
    if shown is None or shown.fingerprint != fingerprint:
        return None
    return shown.mutants.get(mutant)


def record_shown(progress: Progress, path: str, fingerprint: str, candidate: Candidate) -> Progress:
    known = progress.shown.get(path)
    mutants = {} if known is None or known.fingerprint != fingerprint else known.mutants
    shown = Shown(key=candidate.key, diff=candidate.diff)
    file = ShownFile(fingerprint=fingerprint, mutants=mutants | {candidate.mutant.name: shown})
    return progress.model_copy(update={"shown": progress.shown | {path: file}})


def record_first_runs(
    progress: Progress, path: str, surviving: frozenset[str], fingerprint: str
) -> Progress:
    others = {key: each for key, each in progress.survivors.items() if each.path != path}
    first = Survivor(path=path, runs=1, fingerprint=fingerprint)
    mine = {key: progress.survivors.get(key, first) for key in sorted(surviving)}
    return progress.model_copy(update={"survivors": others | mine})


def is_rerun_due(survivor: Survivor, fingerprint: str) -> bool:
    return survivor.runs < REPORT_AFTER_RUNS or survivor.fingerprint != fingerprint


def list_reruns(
    progress: Progress, candidates: Sequence[Candidate], fingerprint: str
) -> tuple[Candidate, ...]:
    return tuple(
        candidate
        for candidate in candidates
        if candidate.key in progress.survivors
        and is_rerun_due(progress.survivors[candidate.key], fingerprint)
    )


def record_reruns(
    progress: Progress, rerun: frozenset[str], surviving: frozenset[str], fingerprint: str
) -> Progress:
    survivors = {
        key: count_rerun(survivor, fingerprint) if key in rerun else survivor
        for key, survivor in progress.survivors.items()
        if key not in rerun - surviving
    }
    return progress.model_copy(update={"survivors": survivors})


def count_rerun(survivor: Survivor, fingerprint: str) -> Survivor:
    runs = min(survivor.runs + 1, REPORT_AFTER_RUNS)
    return survivor.model_copy(update={"runs": runs, "fingerprint": fingerprint})


def is_reportable(survivor: Survivor | None, fingerprint: str) -> bool:
    return (
        survivor is not None
        and survivor.runs >= REPORT_AFTER_RUNS
        and survivor.fingerprint == fingerprint
    )


def keep_first[T](items: Sequence[T], name: Callable[[T], object]) -> tuple[T, ...]:
    return tuple({name(each): each for each in reversed(items)}.values())


def pick_findings(
    progress: Progress, candidates: Sequence[Candidate], fingerprint: str
) -> tuple[Candidate, ...]:
    reportable = sorted(
        (
            each
            for each in candidates
            if is_reportable(progress.survivors.get(each.key), fingerprint)
        ),
        key=lambda each: (each.mutant.line, number_mutant(each.mutant.name)),
    )
    one_per_line = sorted(
        keep_first(reportable, lambda each: each.mutant.line), key=lambda each: each.mutant.line
    )
    return tuple(
        sorted(keep_first(one_per_line, lambda each: each.key), key=lambda each: each.mutant.line)
    )


def finish_progress(
    progress: Progress,
    path: str,
    fingerprint: str,
    reported: Sequence[str],
    surviving: frozenset[str],
) -> Progress:
    survivors = {
        key: each
        for key, each in progress.survivors.items()
        if each.path != path or key in surviving
    }
    return progress.model_copy(
        update={
            "done": progress.done | {path: fingerprint},
            "shown": {each: shown for each, shown in progress.shown.items() if each != path},
            "survivors": survivors,
            "findings": progress.findings | {path: tuple(reported)},
        }
    )


def list_stale_findings(progress: Progress, path: str, keys: Sequence[str]) -> tuple[str, ...]:
    return tuple(key for key in progress.findings.get(path, ()) if key not in keys)


def is_unreached(outcome: MutmutOutcome) -> bool:
    return isinstance(outcome, Broken) and UNREACHED_MARK in outcome.output


def word_outcome(outcome: RoundOutcome) -> str:
    match outcome:
        case RoundFinished(commit=commit, total=total):
            return f"Mutated all {total} Domain files at {shorten_commit(commit)}."
        case RoundMore(commit=commit, done=done, total=total):
            return (
                f"Time's up: {done} of {total} Domain files mutated at "
                f"{shorten_commit(commit)}; the next round carries on."
            )
        case Broken(reason=reason, output=output):
            return word_broken(reason, output)
        case _:
            assert_never(outcome)


def find_exit_code(outcome: RoundOutcome) -> int:
    match outcome:
        case RoundFinished():
            return FINISHED_EXIT
        case RoundMore():
            return MORE_EXIT
        case Broken():
            return BROKEN_EXIT
        case _:
            assert_never(outcome)


def judge_mutmut(result: CommandResult, step: str) -> MutmutOutcome:
    match result:
        case TimedOut():
            return Stopped()
        case Finished(code=0, output=output):
            return Ran(output)
        case Finished(code=code, output=output):
            return Broken(f"mutmut {step} exited {code}.", output)
        case _:
            assert_never(result)


def run_command(command: Sequence[str], cwd: Path, timeout: timedelta) -> CommandResult:
    return run_process(command, cwd, timeout, None, INTERRUPT)


def read_git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        first_line = next(iter(result.stderr.splitlines()), "")
        raise GitFailed(f"git {args[0]} failed: {first_line}")
    return result.stdout


def read_blobs(root: Path, commit: str) -> dict[str, str]:
    return parse_blobs(read_git(root, "ls-tree", "-r", "-z", commit))


def list_source_paths(root: Path) -> tuple[str, ...]:
    return tuple(sorted(file.relative_to(root).as_posix() for file in (root / "src").rglob("*.py")))


def read_last_changes(root: Path, paths: Sequence[str]) -> dict[str, int]:
    return parse_last_changes(read_git(root, "log", CHANGE_FORMAT, "--name-only", "--", *paths))


def load_progress(stage: Path) -> Progress:
    try:
        return Progress.model_validate_json((stage / PROGRESS_FILE).read_bytes())
    except OSError, ValidationError:
        return Progress()


def save_progress(stage: Path, progress: Progress) -> None:
    stage.mkdir(parents=True, exist_ok=True)
    write_atomically(stage / PROGRESS_FILE, progress.model_dump_json(indent=2))


def read_mutants(stage: Path, path: str) -> tuple[Mutant, ...]:
    results = stage / MUTANTS_FOLDER / f"{path}{MUTMUT_RESULTS_SUFFIX}"
    try:
        return parse_mutants(results.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()


def link_stage(stage: Path, root: Path, names: Iterable[str]) -> None:
    for name in names:
        link = stage / name
        if link.is_symlink():
            link.unlink()
        if (root / name).exists():
            link.symlink_to(root / name)


def clear_copies(mutants: Path) -> None:
    copies = mutants / "src"
    if copies.is_symlink() or not copies.is_dir():
        return
    for file in copies.rglob("*"):
        if file.is_file() and file.suffix != MUTMUT_RESULTS_SUFFIX:
            file.unlink()


def prepare_stage(stage: Path, root: Path, links: Sequence[str], config: str) -> None:
    stage.mkdir(parents=True, exist_ok=True)
    link_stage(stage, root, links)
    write_atomically(stage / CONFIG_FILE, config)
    clear_copies(stage / MUTANTS_FOLDER)


def list_module_files(root: Path, module: str) -> tuple[tuple[Path, str], ...]:
    package = module.rpartition(".")[0]
    return (
        (root / name_path(module), package),
        (root / name_path(f"{module}.__init__"), module),
    )


def read_test_imports(root: Path, modules: Iterable[str]) -> frozenset[str]:
    files = (each for module in modules for each in list_module_files(root, module))
    return frozenset(
        name
        for file, package in files
        if file.is_file()
        for name in list_import_roots(file.read_text(encoding="utf-8"), package)
    )


def list_folders(root: Path) -> frozenset[str]:
    return frozenset(child.name for child in root.iterdir() if child.is_dir())


def find_mutmut() -> str:
    return str(Path(sys.executable).with_name("mutmut"))


@dataclass(frozen=True)
class Ports:
    run: RunCommand
    clock: Clock
    read_tree: ReadTree
    mutmut: str


@dataclass(frozen=True)
class Round:
    root: Path
    kept: Path
    ports: Ports
    deadline: timedelta
    commit: str
    graph: Graph
    fingerprints: Mapping[str, str]

    @property
    def stage(self) -> Path:
        return self.kept / MUTATION_FOLDER

    @property
    def findings(self) -> Path:
        return self.kept / FINDINGS_FOLDER


REAL_PORTS = Ports(run=run_command, clock=read_monotonic, read_tree=read_tree, mutmut=find_mutmut())


def run_mutmut(round_: Round, step: str, arguments: Sequence[str]) -> MutmutOutcome:
    timeout = find_step_timeout(round_.deadline, round_.ports.clock())
    if timeout is None:
        return Stopped()
    result = round_.ports.run([round_.ports.mutmut, *arguments], round_.stage, timeout)
    return judge_mutmut(result, step)


def describe_survivors(
    round_: Round, path: str, survivors: Sequence[Mutant]
) -> tuple[Candidate, ...] | Stopped | Broken:
    candidates: list[Candidate] = []
    for mutant in survivors:
        described = describe_survivor(round_, path, mutant)
        if not isinstance(described, Candidate):
            return described
        candidates.append(described)
    return tuple(candidates)


def describe_survivor(round_: Round, path: str, mutant: Mutant) -> Candidate | Stopped | Broken:
    fingerprint = round_.fingerprints[path]
    known = find_shown(load_progress(round_.stage), path, fingerprint, mutant.name)
    if known is not None:
        return Candidate(mutant, known.key, known.diff)
    shown = run_mutmut(round_, "show", ["show", mutant.name])
    if not isinstance(shown, Ran):
        return shown
    diff = strip_show_heading(shown.output)
    candidate = Candidate(
        mutant, make_key(name_function(mutant.name), list_change_lines(diff)), diff
    )
    progress = load_progress(round_.stage)
    save_progress(round_.stage, record_shown(progress, path, fingerprint, candidate))
    return candidate


def rerun_survivors(round_: Round, path: str, candidates: Sequence[Candidate]) -> FileOutcome:
    reruns = list_reruns(load_progress(round_.stage), candidates, round_.fingerprints[path])
    if not reruns:
        return FileDone()
    outcome = run_mutmut(
        round_, "run", [*MUTMUT_RUN, *sorted({each.mutant.name for each in reruns})]
    )
    if not isinstance(outcome, Ran):
        return outcome
    count_reruns(round_, path, reruns)
    return rerun_survivors(round_, path, candidates)


def count_reruns(round_: Round, path: str, reruns: Sequence[Candidate]) -> None:
    codes = {mutant.name: mutant.exit_code for mutant in read_mutants(round_.stage, path)}
    surviving = frozenset(each.key for each in reruns if is_surviving(codes.get(each.mutant.name)))
    rerun = frozenset(each.key for each in reruns)
    progress = load_progress(round_.stage)
    fingerprint = round_.fingerprints[path]
    save_progress(round_.stage, record_reruns(progress, rerun, surviving, fingerprint))


def report_file(
    round_: Round, path: str, candidates: Sequence[Candidate], tests: Sequence[str]
) -> FileDone:
    progress = load_progress(round_.stage)
    fingerprint = round_.fingerprints[path]
    reported = pick_findings(progress, candidates, fingerprint)
    source = (round_.root / path).read_text(encoding="utf-8")
    for candidate in reported:
        function = name_function(candidate.mutant.name)
        found = find_function_source(source, function, candidate.mutant.line)
        write_finding(
            round_.findings,
            candidate.key,
            word_finding(Finding(candidate, path, found, tuple(tests))),
        )
    keys = tuple(candidate.key for candidate in reported)
    delete_findings(round_.findings, list_stale_findings(progress, path, keys))
    surviving = frozenset(candidate.key for candidate in candidates)
    save_progress(round_.stage, finish_progress(progress, path, fingerprint, keys, surviving))
    print(f"{path}: {len(keys)} surviving mutants reported.", flush=True)
    return FileDone()


def list_imported_roots(round_: Round, tests: Iterable[str]) -> tuple[str, ...]:
    imported = read_test_imports(round_.root, list_test_modules_used(round_.graph, tests))
    return pick_stage_roots(imported, list_folders(round_.root))


def mutate_file(round_: Round, path: str) -> FileOutcome:
    modules = pick_file_tests(round_.graph, path)
    tests = tuple(name_path(module) for module in modules)
    if not tests or not has_functions((round_.root / path).read_text(encoding="utf-8")):
        return report_file(round_, path, (), ())
    print(f"{path}: mutating, with {len(tests)} test modules.", flush=True)
    roots = {*list_read_roots(round_.graph, modules), *list_imported_roots(round_, modules)}
    also_copy = tuple(sorted(roots))
    config = word_mutmut_config(path, tests, also_copy)
    prepare_stage(round_.stage, round_.root, (*STAGE_LINKS, *also_copy), config)
    first = run_mutmut(round_, "run", MUTMUT_RUN)
    if is_unreached(first):
        return report_file(round_, path, (), tests)
    if not isinstance(first, Ran):
        return first
    return check_survivors(round_, path, tests)


def check_survivors(round_: Round, path: str, tests: Sequence[str]) -> FileOutcome:
    survivors = [each for each in read_mutants(round_.stage, path) if is_surviving(each.exit_code)]
    candidates = describe_survivors(round_, path, survivors)
    if not isinstance(candidates, tuple):
        return candidates
    surviving = frozenset(candidate.key for candidate in candidates)
    progress = load_progress(round_.stage)
    fingerprint = round_.fingerprints[path]
    save_progress(round_.stage, record_first_runs(progress, path, surviving, fingerprint))
    outcome = rerun_survivors(round_, path, candidates)
    if not isinstance(outcome, FileDone):
        return outcome
    return report_file(round_, path, candidates, tests)


def mutate_files(round_: Round, paths: Sequence[str]) -> RoundOutcome:
    todo = [path for path in paths if path not in load_progress(round_.stage).done]
    for path in todo:
        outcome = mutate_file(round_, path)
        if isinstance(outcome, Stopped):
            done = len(load_progress(round_.stage).done)
            return RoundMore(round_.commit, done, len(paths))
        if isinstance(outcome, Broken):
            return Broken(f"{path}: {outcome.reason}", outcome.output)
    return RoundFinished(round_.commit, len(paths))


def run_round(root: Path, kept: Path, ports: Ports, deadline: timedelta) -> RoundOutcome:
    commit = read_git(root, "rev-parse", "HEAD").strip()
    domain_modules = list_domain_modules((root / "pyproject.toml").read_text())
    domain = list_domain_paths(list_source_paths(root), domain_modules)
    paths = order_by_change(domain, read_last_changes(root, domain))
    graph = build_graph(ports.read_tree(root))
    blobs = read_blobs(root, commit)
    fingerprints = fingerprint_files(graph, paths, blobs)
    stage = kept / MUTATION_FOLDER
    progress = load_progress(stage)
    delete_findings(kept / FINDINGS_FOLDER, list_gone_findings(progress, paths))
    save_progress(stage, start_progress(progress, fingerprints))
    return mutate_files(Round(root, kept, ports, deadline, commit, graph, fingerprints), paths)


def run_round_unless_git_fails(
    root: Path, kept: Path, ports: Ports, deadline: timedelta
) -> RoundOutcome:
    try:
        return run_round(root, kept, ports, deadline)
    except GitFailed as error:
        return Broken(str(error))


def main(
    arguments: Sequence[str] = sys.argv[1:],
    environ: Mapping[str, str] = os.environ,
    root: Path = ROOT,
    ports: Ports = REAL_PORTS,
) -> int:
    budget = parse_budget(environ.get(BACKGROUND_SECONDS_VARIABLE))
    if budget is None:
        print(BAD_BUDGET, flush=True)
        return BROKEN_EXIT
    kept = find_kept(arguments)
    outcome = run_round_unless_git_fails(root, kept, ports, ports.clock() + budget)
    print(word_outcome(outcome), flush=True)
    return find_exit_code(outcome)


if __name__ == "__main__":
    raise SystemExit(main())
