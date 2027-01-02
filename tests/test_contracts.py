import ast
import builtins
import io
import os
import pkgutil
import re
import subprocess
import tokenize
import tomllib
import unicodedata
from collections.abc import Iterable, Iterator, Sequence, Set
from dataclasses import FrozenInstanceError, dataclass, fields, is_dataclass, replace
from functools import cache
from itertools import accumulate
from pathlib import Path, PurePosixPath
from typing import Any, Literal, TypeIs

import pytest

import orbit
import orbit.agent
from tests.parameter_counts import list_offenders
from tests.syntax_walks import list_statement_children
from tools.affected_tests import InvalidReads, find_reads, is_matched

TESTS = Path(__file__).parent
PYPROJECT = TESTS.parent / "pyproject.toml"
TRACING_CONTRACT = "Tracing imports no orbit package but the shared wording"
EXECUTION_CONTRACT = "Execution imports no orbit package"
WORDING_CONTRACT = "Shared wording imports no orbit package"
TOOLS_CONTRACT = "Tools import only the domain and the shared wording"


def _contract(name: str) -> dict[str, Any]:
    config = tomllib.loads(PYPROJECT.read_text())
    contracts: list[dict[str, Any]] = config["tool"]["importlinter"]["contracts"]
    return next(contract for contract in contracts if contract["name"] == name)


def _is_marked(source: str, mark: re.Pattern[str]) -> bool:
    """Whether ``mark`` finds something in ``source``, read as Python reads names, in their NFKC
    form."""
    return mark.search(unicodedata.normalize("NFKC", source)) is not None


def _parse_marked(source: str, mark: re.Pattern[str]) -> ast.Module:
    """``source`` parsed, or an empty module, for speed, where ``mark`` finds nothing in it.
    ``mark`` must match every source its caller would report."""
    return ast.parse(source if _is_marked(source, mark) else "")


def _imported(node: ast.AST) -> list[str]:
    if isinstance(node, ast.ImportFrom):
        return [f"{node.module}.{alias.name}" for alias in node.names]
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    return []


TEST_IMPORT_MARK = re.compile(r"\btests[\s\\]*(?:\.[\s\\]*test_|import\b)")


def _test_module_imports(source: str) -> list[str]:
    tree = _parse_marked(source, TEST_IMPORT_MARK)
    imported = [name for node in ast.walk(tree) for name in _imported(node)]
    return [name for name in imported if name.startswith("tests.test_")]


def test_no_test_module_imports_from_another() -> None:
    importing = [
        path.name for path in sorted(TESTS.glob("*.py")) if _test_module_imports(path.read_text())
    ]
    assert not importing, (
        f"{', '.join(importing)} import from test modules; share helpers through helper modules"
    )


def test_imports_from_test_modules_are_found_however_they_are_written() -> None:
    source = (
        "import os\n"
        "import tests.test_tui\n"
        "from tests import test_cli, cli_fakes\n"
        "from tests.test_replay import notice\n"
        "from tests.agent_fakes import notice\n"
    )
    assert _test_module_imports(source) == [
        "tests.test_tui",
        "tests.test_cli",
        "tests.test_replay.notice",
    ]


@pytest.mark.parametrize(
    "source",
    [
        "import os, tests.test_cli as cli\n",
        "from tests import (\n    cli_fakes,\n    test_cli as cli,\n)\n",
        "from tests import(test_cli)\n",
        "from tests \\\n    import test_cli\n",
        "from  tests . test_cli\timport notice\n",
        "import tests \\\n    .test_cli\n",
        "from \uff54ests import test_cli\n",
    ],
)
def test_an_import_from_a_test_module_is_found_however_it_is_spaced(source: str) -> None:
    assert _test_module_imports(source)[-1].startswith("tests.test_cli")


READS_MARK = re.compile(r"\b(?:__file__|READS)\b")
WILDCARDS = frozenset("*?[")
ABOVE_TESTS = 2


def _strip_resolve(node: ast.expr) -> ast.expr:
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "resolve"
    ):
        return _strip_resolve(node.func.value)
    return node


def _is_this_file(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "Path"
        and [ast.dump(argument) for argument in node.args] == [ast.dump(ast.Name("__file__"))]
    )


def _levels_up(node: ast.expr) -> int | None:
    """The number of directories above this file that ``node`` names, or None when it names none."""
    bare = _strip_resolve(node)
    if _is_this_file(bare):
        return 0
    if isinstance(bare, ast.Attribute) and bare.attr == "parent":
        return _parent_levels_up(bare.value)
    if isinstance(bare, ast.Subscript) and isinstance(bare.value, ast.Attribute):
        return _parents_levels_up(bare.value, bare.slice)
    return None


def _parent_levels_up(child: ast.expr) -> int | None:
    below = _levels_up(child)
    return None if below is None else below + 1


def _parents_levels_up(parents: ast.Attribute, index: ast.expr) -> int | None:
    below = _levels_up(parents.value) if parents.attr == "parents" else None
    if below is None or not isinstance(index, ast.Constant) or not isinstance(index.value, int):
        return None
    return below + index.value + 1


def _builds_above_tests(tree: ast.Module) -> bool:
    levels = (_levels_up(node) for node in ast.walk(tree) if isinstance(node, ast.expr))
    return any(level is not None and level >= ABOVE_TESTS for level in levels)


def _glob_problems(glob: str, tracked: Sequence[PurePosixPath]) -> list[str]:
    first = glob.split("/", 1)[0]
    wild = [f"READS glob {glob!r} starts with a wildcard"] if WILDCARDS & set(first) else []
    is_found = any(is_matched(path.as_posix(), glob) for path in tracked)
    stale = [] if is_found else [f"READS glob {glob!r} matches no tracked file"]
    return wild + stale


def _reads_problems(source: str, tracked: Sequence[PurePosixPath]) -> list[str]:
    tree = _parse_marked(source, READS_MARK)
    reads = find_reads(tree)
    if reads is None:
        return (
            ["builds a path above tests/ from Path(__file__) but declares no READS"]
            if _builds_above_tests(tree)
            else []
        )
    if isinstance(reads, InvalidReads):
        return [reads.reason]
    return [problem for glob in reads for problem in _glob_problems(glob, tracked)]


def _tracked_files() -> tuple[PurePosixPath, ...]:
    listed = subprocess.run(
        ["git", "-C", str(TESTS.parent), "ls-files"], capture_output=True, text=True, check=True
    )
    return tuple(PurePosixPath(path) for path in listed.stdout.splitlines())


def test_every_test_module_reading_above_tests_declares_what_it_reads() -> None:
    tracked = _tracked_files()
    problems = [
        f"{path.relative_to(TESTS.parent)}: {problem}"
        for path in sorted(TESTS.rglob("*.py"))
        for problem in _reads_problems(path.read_text(), tracked)
    ]
    assert not problems, (
        "Each module reading a repository file outside src/ and tests/ declares it in READS, "
        "a list of globs from the repository root:\n" + "\n".join(problems)
    )


EXAMPLE_TRACKED = (PurePosixPath("docs/a.md"), PurePosixPath("README.md"))


@pytest.mark.parametrize(
    "source",
    [
        "ROOT = Path(__file__).parent.parent\n",
        "ROOT = Path(__file__).resolve().parents[1]\n",
        "ROOT = Path(__file__).parents[2]\n",
        "ROOT = Path(__file__).resolve().parent.resolve().parent\n",
        "def root():\n    return Path(__file__).parent.parent / 'docs'\n",
    ],
)
def test_a_path_above_tests_without_reads_is_reported(source: str) -> None:
    assert _reads_problems(source, EXAMPLE_TRACKED) == [
        "builds a path above tests/ from Path(__file__) but declares no READS"
    ]


@pytest.mark.parametrize(
    "source",
    [
        "FIXTURES = Path(__file__).parent / 'fixtures'\n",
        "TESTS = Path(__file__).resolve().parents[0]\n",
        "OTHER = Path(name).parent.parent\n",
        "OTHER = Path(__file__).parents[index]\n",
        "OTHER = Path(__file__).anchor.parent.parent\n",
        "ROOT = Path(__file__).parent.parent\nREADS = ['docs/*.md']\n",
        "ROOT = Path(__file__).parent.parent\nREADS: list[str] = ['README.md']\n",
    ],
)
def test_a_path_within_tests_or_a_declared_read_is_not_reported(source: str) -> None:
    assert _reads_problems(source, EXAMPLE_TRACKED) == []


@pytest.mark.parametrize("glob", ["**", "*.md", "[Rr]EADME.md", "?ocs/a.md"])
def test_a_reads_glob_starting_with_a_wildcard_is_reported(glob: str) -> None:
    assert _reads_problems(f"READS = [{glob!r}]\n", EXAMPLE_TRACKED) == [
        f"READS glob {glob!r} starts with a wildcard"
    ]


def test_a_reads_glob_matching_no_tracked_file_is_reported() -> None:
    source = "READS = ['docs/a.md', 'docs/nope/*.md']\n"
    assert _reads_problems(source, EXAMPLE_TRACKED) == [
        "READS glob 'docs/nope/*.md' matches no tracked file"
    ]


@pytest.mark.parametrize(
    "value",
    ["SOME_NAME", "[]", "[path for path in PATHS]", "['docs/a.md', NAME]", "('docs/a.md',)"],
)
def test_reads_that_isnt_a_list_of_string_literals_is_reported(value: str) -> None:
    assert _reads_problems(f"READS = {value}\n", EXAMPLE_TRACKED) == [
        "READS isn't a non-empty list of string literals"
    ]


DYNAMIC_IMPORT_MARK = re.compile(r"\b(?:import_module|__import__)\b")


def _aliases(nodes: Iterable[ast.Import | ast.ImportFrom], name: str) -> set[str]:
    return {
        alias.asname or alias.name for node in nodes for alias in node.names if alias.name == name
    }


def _import_module_names(tree: ast.Module) -> set[str]:
    nodes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "importlib"
    ]
    return _aliases(nodes, "import_module")


def _importlib_names(tree: ast.Module) -> set[str]:
    return _aliases([node for node in ast.walk(tree) if isinstance(node, ast.Import)], "importlib")


def _is_dynamic_import(call: ast.Call, functions: Set[str], modules: Set[str]) -> bool:
    function = call.func
    if isinstance(function, ast.Name):
        return function.id in functions
    return (
        isinstance(function, ast.Attribute)
        and function.attr == "import_module"
        and isinstance(function.value, ast.Name)
        and function.value.id in modules
    )


def _dynamic_imports(source: str) -> list[int]:
    tree = _parse_marked(source, DYNAMIC_IMPORT_MARK)
    functions = {"__import__", *_import_module_names(tree)}
    modules = _importlib_names(tree)
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _is_dynamic_import(node, functions, modules)
    ]


def test_no_source_module_imports_dynamically() -> None:
    importing = [
        f"{path.relative_to(TESTS.parent)}:{line}"
        for path in sorted(Path(orbit.__file__).parent.rglob("*.py"))
        for line in _dynamic_imports(path.read_text())
    ]
    assert not importing, (
        f"{', '.join(importing)} import dynamically; import by name, so the import graph that "
        "picks a change's tests sees every edge"
    )


def test_dynamic_imports_are_found_however_they_are_written() -> None:
    source = (
        "import importlib\n"
        "import importlib as loader\n"
        "from importlib import import_module\n"
        "from importlib import import_module as load\n"
        "importlib.import_module('x')\n"
        "import_module('x')\n"
        "__import__('x')\n"
        "load('x')\n"
        "loader.import_module('x')\n"
    )
    assert _dynamic_imports(source) == [5, 6, 7, 8, 9]


def test_plain_imports_and_other_import_module_calls_are_not_dynamic_imports() -> None:
    source = (
        "import importlib.util\n"
        "from orbit import wording\n"
        "from plugins import import_module\n"
        "other.import_module('x')\n"
        "importlib.util.find_spec('x')\n"
    )
    assert _dynamic_imports(source) == []


FIXED_WAITS = ("pause_for", "block_for")
WAIT_MARK = re.compile(r"\b(?:sleep|pause_for|block_for)\b")


def _sleep_seconds(call: ast.Call) -> object:
    match call:
        case ast.Call(
            func=ast.Attribute(value=ast.Name(id="asyncio" | "time"), attr="sleep"),
            args=[ast.Constant(value=seconds), *_],
        ):
            return seconds
    return None


def _is_positive_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value > 0


def _called_name(call: ast.Call) -> str | None:
    match call.func:
        case ast.Name(id=name):
            return name
    return None


def _has_reason(call: ast.Call) -> bool:
    return any(
        keyword.arg == "why"
        and isinstance(keyword.value, ast.Constant)
        and isinstance(keyword.value.value, str)
        and keyword.value.value != ""
        for keyword in call.keywords
    )


def _is_unexplained_fixed_sleep(call: ast.Call) -> bool:
    if _called_name(call) in FIXED_WAITS:
        return not _has_reason(call)
    return _is_positive_number(_sleep_seconds(call))


def _unexplained_fixed_sleeps(source: str) -> list[int]:
    tree = _parse_marked(source, WAIT_MARK)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    return sorted(call.lineno for call in calls if _is_unexplained_fixed_sleep(call))


def test_no_test_module_sleeps_for_a_fixed_while_without_a_reason() -> None:
    sleeping = [
        f"{path.name}:{line}"
        for path in sorted(TESTS.glob("test_*.py"))
        for line in _unexplained_fixed_sleeps(path.read_text())
    ]
    assert not sleeping, (
        f"{', '.join(sleeping)} sleep for a fixed while without a reason; wait on a condition "
        "with tests/waiting.py or tests/loop_quiet.py, or use pause_for or block_for from "
        "tests/waiting.py with the reason as why"
    )


def test_fixed_sleeps_are_found_however_they_are_written() -> None:
    source = (
        "import asyncio, time\n"
        "async def waits() -> None:\n"
        "    await asyncio.sleep(0.05)\n"
        "    time.sleep(0.02)\n"
        "    time.sleep(1)\n"
        "    time.sleep(True)\n"
        "    await pause_for(0.05, why='a sampling interval')\n"
        "    block_for(1, why='the thread must be held')\n"
        "    self.pause_for(stop, error)\n"
        "    await pause_for(0.05, why='')\n"
        "    await pause_for(0.05, why=reason)\n"
        "    block_for(1)\n"
        "    await asyncio.sleep(0)\n"
        "    await asyncio.sleep(poll)\n"
        "    await clock.sleep(5)\n"
        "    sleep(5)\n"
        "    print('time.sleep(60)')\n"
    )
    assert _unexplained_fixed_sleeps(source) == [3, 4, 5, 10, 11, 12]


PROFILE_SETTINGS = frozenset({"max_examples", "database"})
SETTINGS_MARK = re.compile(r"\bsettings\b")
PROFILE_MODULE = "conftest.py"


def _is_settings_call(call: ast.Call) -> bool:
    match call.func:
        case ast.Name(id="settings") | ast.Attribute(attr="settings"):
            return True
    return False


def _overrides_profile(call: ast.Call) -> bool:
    return _is_settings_call(call) and any(
        keyword.arg in PROFILE_SETTINGS for keyword in call.keywords
    )


def _profile_overrides(source: str) -> list[int]:
    tree = _parse_marked(source, SETTINGS_MARK)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    return sorted(call.lineno for call in calls if _overrides_profile(call))


def _profile_override_modules(tests: Path) -> list[Path]:
    return [path for path in sorted(tests.glob("*.py")) if path.name != PROFILE_MODULE]


def test_no_test_module_sets_hypothesis_examples_or_database_of_its_own() -> None:
    overriding = [
        f"{path.name}:{line}"
        for path in _profile_override_modules(TESTS)
        for line in _profile_overrides(path.read_text())
    ]
    assert not overriding, (
        f"{', '.join(overriding)} pass max_examples or database to Hypothesis' settings; leave "
        "both to the profile tests/conftest.py registers, so the fuzz round's profile can raise "
        "them"
    )


def test_hypothesis_example_and_database_overrides_are_found_however_they_are_written() -> None:
    source = (
        "import hypothesis\n"
        "@settings(max_examples=50)\n"
        "@settings(database=None, deadline=None)\n"
        "@hypothesis.settings(max_examples=5)\n"
        "def test_x() -> None:\n"
        "    find(names, bool, settings=settings(max_examples=5))\n"
        "@settings(deadline=None)\n"
        "def test_y() -> None:\n"
        "    assert settings().max_examples == 25\n"
        "    print('@settings(max_examples=5)')\n"
        "    settings.register_profile('p', parent=settings(), database=None)\n"
    )
    assert _profile_overrides(source) == [2, 3, 4, 6]


def test_the_conftest_that_registers_the_profile_is_exempt(tmp_path: Path) -> None:
    for name in ("conftest.py", "test_x.py"):
        (tmp_path / name).write_text("")
    assert _profile_override_modules(tmp_path) == [tmp_path / "test_x.py"]


SPAN_ATTRIBUTE_CALLS = frozenset({"event", "set_attribute", "set_attributes"})


def _is_span_attribute_call(node: ast.AST) -> TypeIs[ast.Call]:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in SPAN_ATTRIBUTE_CALLS
    )


def _passed_values(call: ast.Call) -> list[ast.expr]:
    return [*call.args, *(keyword.value for keyword in call.keywords)]


def _literal_keys(value: ast.AST) -> list[int]:
    return [
        key.lineno
        for node in ast.walk(value)
        if isinstance(node, ast.Dict)
        for key in node.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    ]


def _assigned(node: ast.AST) -> tuple[list[ast.expr], ast.expr | None]:
    match node:
        case ast.Assign(targets=targets, value=value):
            return targets, value
        case ast.AnnAssign(target=target, value=value):
            return [target], value
    return [], None


def _span_attribute_values(nodes: Iterable[ast.AST]) -> list[ast.expr]:
    calls = [node for node in nodes if _is_span_attribute_call(node)]
    return [value for call in calls for value in _passed_values(call)]


def _passed_names(scope: ast.AST) -> set[str]:
    values = _span_attribute_values(ast.walk(scope))
    return {value.id for value in values if isinstance(value, ast.Name)}


def _assigns_to(targets: list[ast.expr], names: Set[str]) -> bool:
    return any(isinstance(target, ast.Name) and target.id in names for target in targets)


def _literal_keys_in(values: Iterable[ast.expr | None]) -> list[int]:
    return [line for value in values if value is not None for line in _literal_keys(value)]


def _literal_keys_in_passed_names(scope: ast.AST) -> list[int]:
    passed = _passed_names(scope)
    assignments = [_assigned(node) for node in ast.walk(scope)]
    return _literal_keys_in(value for targets, value in assignments if _assigns_to(targets, passed))


def _function_scopes(nodes: Iterable[ast.AST]) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [node for node in nodes if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]


def _walk_source(source: str) -> tuple[ast.AST, ...]:
    return tuple(ast.walk(ast.parse(source)))


def _literal_span_attribute_keys(source: str) -> list[int]:
    return _literal_span_attribute_keys_in(_walk_source(source))


def _literal_span_attribute_keys_in(nodes: Sequence[ast.AST]) -> list[int]:
    values = _span_attribute_values(nodes)
    direct = _literal_keys_in(values)
    named = [
        line
        for function in (_function_scopes(nodes) if values else [])
        for line in _literal_keys_in_passed_names(function)
    ]
    return sorted({*direct, *named})


def _record_parses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    parsed: list[str] = []
    parse = ast.parse

    def parse_recorded(source: str, filename: str = "<unknown>", *rest: Any) -> ast.Module:
        parsed.append(filename)
        tree: ast.Module = parse(source, filename, *rest)
        return tree

    monkeypatch.setattr(ast, "parse", parse_recorded)
    return parsed


def test_the_source_contracts_parse_nothing_beyond_the_shared_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _python_findings()
    _tree_function_names()
    _source_private_imports.cache_clear()
    parsed = _record_parses(monkeypatch)
    test_no_span_attribute_key_is_a_string_literal()
    test_no_module_but_the_shared_wording_spells_the_ellipsis_mark()
    test_no_module_imports_a_name_private_to_another_unless_allowed()
    test_every_private_import_allowed_is_still_written()
    test_every_function_orbit_names_starts_with_a_verb_unless_the_baseline_lists_it()
    test_the_noun_baseline_lists_only_noun_names_still_in_use()
    test_no_function_finds_a_refusal_it_should_refuse()
    test_no_module_spells_a_span_name_or_attribute_key_as_a_literal()
    test_no_cli_module_but_its_errors_exits_1_or_2_by_hand()
    assert parsed == []


def test_no_span_attribute_key_is_a_string_literal() -> None:
    literal = [
        f"{found.path.relative_to(ROOT)}:{line}"
        for found in _source_findings()
        for line in found.literal_span_attribute_keys
    ]
    assert not literal, (
        f"{', '.join(literal)} key a span event's or span's attribute with a string literal; "
        "name the key in orbit.tracing.names' AttributeKey and use it"
    )


def test_literal_span_attribute_keys_are_found_however_they_are_passed() -> None:
    source = (
        "def note(span, error, step) -> None:\n"
        "    span.event(Name.FAILED, {'error': str(error)})\n"
        "    current_span().set_attributes({AttributeKey.TASK_ID: 1, 'proof': step})\n"
        "    span.set_attribute(attributes={'gap': 1})\n"
        "    span.event(Name.FETCHED, drop_unknown({'url': step}))\n"
        "    attributes: Attributes\n"
        "    attributes: Attributes = {'name': step}\n"
        "    span.event(Name.STEP, attributes)\n"
        "    span.event(Name.STEP, {AttributeKey.ERROR_MESSAGE: str(error), **attributes})\n"
        "    span.event('hello')\n"
        "    other = {'error': 1}\n"
        "    print({'error': other})\n"
        "    span.set_attributes({KEYS[step]: 1})\n"
    )
    assert _literal_span_attribute_keys(source) == [2, 3, 4, 5, 7]


WEB = TESTS.parent / "web"
WEB_SOURCES = ("src", "bench")
WEB_SUFFIXES = (".ts", ".tsx", ".js", ".mjs")
WEB_OUTPUT = frozenset(
    {"node_modules", "coverage", "dist", ".e2e-dist", "test-results", "playwright-report"}
)
NOUN_NAME = re.compile(
    r"(?:\bfunction\s+|\bconst\s+)(\w+(?:Of|After|Started|Finished|Exited))"
    r"(?:\s*[<(]|\s*=\s*(?:async\s*)?[(<])"
)


def _noun_name_keys(source: str, path: str) -> list[tuple[int, str]]:
    return [
        (number, f"{path}:{match[1]}")
        for number, line in enumerate(source.splitlines(), start=1)
        if (match := NOUN_NAME.search(line))
    ]


def _web_files(directory: Path) -> Iterator[Path]:
    for entry in directory.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            yield from () if entry.name in WEB_OUTPUT else _web_files(entry)
        else:
            yield entry


def _web_sources(root: Path = WEB) -> list[Path]:
    return sorted(
        path
        for directory in WEB_SOURCES
        if (root / directory).is_dir()
        for path in _web_files(root / directory)
        if path.suffix in WEB_SUFFIXES
    )


def test_web_sources_skip_output_and_symlinked_directories(tmp_path: Path) -> None:
    for name in ("src/a.ts", "src/a/node_modules/y.ts", "src/dist/z.ts", "elsewhere/b.ts"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    (tmp_path / "src" / "linked").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    assert _web_sources(tmp_path) == [tmp_path / "src" / "a.ts"]


def test_no_web_function_is_named_as_a_noun_or_a_past_event() -> None:
    named = [
        f"{key} (line {number})"
        for path in _web_sources()
        for number, key in _noun_name_keys(path.read_text(), path.relative_to(WEB).as_posix())
    ]
    assert not named, (
        f"{', '.join(named)} name a function as a noun or a past event; name it with a verb "
        "saying what it returns or does"
    )


def test_web_noun_names_are_found_however_the_function_is_declared() -> None:
    source = (
        "function payloadOf(object: object): Payload {\n"
        "export function conversationAfter(\n"
        "function notOf<Value>(record: Record<string, Value>) {\n"
        "const toolCallStarted = (event: Event) => call;\n"
        "export const agentExited = async (id: string) => {};\n"
        "const startedAfter = <T,>(value: T) => value;\n"
        "function readingOf(object: object) {\n"
        "function asPayload(object: object): Payload {\n"
        'const tabCycled = { kind: "tabCycled" };\n'
        "const lastOf = items.at(-1);\n"
        'type ToolCallStarted = { kind: "tool_call_started" };\n'
        'dispatch({ kind: "turnStarted" });\n'
        "export function findStarted(tasks: Task[]) {\n"
    )
    numbers = [number for number, _ in _noun_name_keys(source, "src/a.ts")]
    assert numbers == [1, 2, 3, 4, 5, 6, 7, 13]


ROOT = TESTS.parent
PYTHON_SOURCES = ("src", "tests", "benchmarks", "scripts", "tools")
PYTHON_DIRECTIVES = (
    "noqa",
    "type:",
    "pragma:",
    "fmt:",
    "#lizard",
    "ruff:",
    "mypy:",
    "pyright:",
    "isort:",
)
PYTHON_ENCODING = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")


def _is_python_directive(comment: tokenize.TokenInfo) -> bool:
    line = comment.start[0]
    return (
        (line == 1 and comment.string.startswith("#!"))
        or (line <= 2 and PYTHON_ENCODING.match(comment.string) is not None)
        or comment.string[1:].strip().startswith(PYTHON_DIRECTIVES)
    )


def _python_comments(source: str) -> list[int]:
    if "#" not in source:
        return []
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return [
        token.start[0]
        for token in tokens
        if token.type == tokenize.COMMENT and not _is_python_directive(token)
    ]


def _python_sources() -> list[Path]:
    return sorted(path for directory in PYTHON_SOURCES for path in (ROOT / directory).rglob("*.py"))


def test_no_python_module_carries_a_comment_but_a_tool_directive() -> None:
    commented = [
        f"{path.relative_to(ROOT)}:{line}"
        for path in _python_sources()
        for line in _python_comments(path.read_text())
    ]
    assert not commented, (
        f"{', '.join(commented)} carry a comment; say it with a name, a type, a named constant, "
        "a test or a contract's docstring, or delete it"
    )


def test_python_comments_are_found_but_not_tool_directives_or_strings() -> None:
    source = (
        "#!/usr/bin/env python\n"
        "# -*- coding: utf-8 -*-\n"
        "x = 1  # why\n"
        "y = 'a very long line'  # noqa: E501\n"
        "z = thing.attribute  # type: ignore[attr-defined]\n"
        "if TYPE_CHECKING:  # pragma: no cover\n"
        "    pass\n"
        "def command(a, b, c, d, e, f):  # #lizard forgives(parameter_count): CLI\n"
        "    return '# not a comment'\n"
        "# a whole line\n"
        "    # fmt: skip\n"
        '"""# inside a docstring"""\n'
        "#!/usr/bin/env python\n"
    )
    assert _python_comments(source) == [3, 10, 13]


WEB_SCANNED_SUFFIXES = (*WEB_SUFFIXES, ".css")
WEB_DIRECTIVES = (
    "biome-ignore",
    "@ts-expect-error",
    "@ts-ignore",
    "@vitest-environment",
    "istanbul ignore",
    "v8 ignore",
    "c8 ignore",
)
TRIPLE_SLASH_REFERENCE = "/ <reference "
JSX_SUFFIXES = frozenset({".tsx", ".jsx"})
SCRIPT_TOKEN = re.compile(
    r"""(?P<block>/\*.*?(?:\*/|\Z))
    |(?P<line>//[^\n]*)
    |(?P<string>'(?:\\.|[^'\\\n])*'?|"(?:\\.|[^"\\\n])*"?)
    |(?P<template>`)
    |(?P<word>[\w$]+)
    |(?P<open>\{)
    |(?P<close>\})
    |(?P<slash>/)
    |(?P<angle>[<>])
    |(?P<space>\s+)
    |(?P<closing>[)\]])
    |(?P<other>.)""",
    re.DOTALL | re.VERBOSE,
)
TEMPLATE_PART = re.compile(r"(?:\\.|[^`\\$]|\$(?!\{))*(?:`|\$\{|\Z)", re.DOTALL)
JSX_TEXT = re.compile(r"[^<{]*")
JSX_TAG_START = re.compile(r"[A-Za-z_$>]")
GENERIC_START = re.compile(r"[A-Za-z_$][\w$]*\s*(?:,|extends\b)")
ARROW_GENERIC_START = re.compile(r"[A-Za-z_$][\w$]*\s*>\s*(?=\()")
ARROW_PARAMETERS_END = re.compile(r"\s*(?:=>|:)")
PAREN_STEPS = {"(": 1, ")": -1}
REGEX_LITERAL = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*")
WORDS_BEFORE_EXPRESSION = frozenset(
    {
        "return",
        "typeof",
        "case",
        "in",
        "of",
        "delete",
        "void",
        "throw",
        "new",
        "instanceof",
        "yield",
        "await",
        "else",
        "do",
    }
)
STYLE_TOKEN = re.compile(
    r"""(?P<block>/\*.*?(?:\*/|\Z))|'(?:\\.|[^'\\\n])*'?|"(?:\\.|[^"\\\n])*"?|[^/'"]+|.""",
    re.DOTALL,
)

type ScriptDialect = Literal["script", "jsx"]
type FrameKind = Literal["template", "children", "opening", "closing", "element"]


@dataclass(frozen=True)
class ScriptFrame:
    kind: FrameKind
    depth: int = 0


@dataclass(frozen=True)
class ScriptCursor:
    position: int
    frames: tuple[ScriptFrame, ...] = ()
    slash_opens_regex: bool = True


def _continue_template(source: str, position: int, frames: tuple[ScriptFrame, ...]) -> ScriptCursor:
    part = TEMPLATE_PART.match(source, position)
    assert part is not None
    opens_expression = part.group().endswith("${")
    return ScriptCursor(
        part.end(),
        (*frames, ScriptFrame("template")) if opens_expression else frames,
        slash_opens_regex=opens_expression,
    )


def _continue_text(source: str, position: int, frames: tuple[ScriptFrame, ...]) -> ScriptCursor:
    text = JSX_TEXT.match(source, position)
    assert text is not None
    return ScriptCursor(text.end(), frames)


def _leave_tag(source: str, position: int, frames: tuple[ScriptFrame, ...]) -> ScriptCursor:
    match frames:
        case (*_, ScriptFrame("element")):
            return _continue_text(source, position, frames)
    return ScriptCursor(position, frames, slash_opens_regex=False)


def _close_brace(source: str, cursor: ScriptCursor, end: int) -> ScriptCursor:
    match cursor.frames:
        case (*outer, ScriptFrame("template", 0)):
            return _continue_template(source, end, tuple(outer))
        case (*outer, ScriptFrame("children", 0)):
            return _continue_text(source, end, tuple(outer))
        case (*outer, ScriptFrame(kind, depth)):
            return ScriptCursor(
                end, (*outer, ScriptFrame(kind, depth - 1)), slash_opens_regex=False
            )
    return ScriptCursor(end, slash_opens_regex=False)


def _open_brace(cursor: ScriptCursor, end: int) -> ScriptCursor:
    match cursor.frames:
        case (*_, ScriptFrame("element")):
            return ScriptCursor(end, (*cursor.frames, ScriptFrame("children")))
        case (*outer, ScriptFrame(kind, depth)):
            return ScriptCursor(end, (*outer, ScriptFrame(kind, depth + 1)))
    return ScriptCursor(end)


def _ends_arrow_parameters(source: str, position: int) -> bool:
    depths = accumulate(PAREN_STEPS.get(char, 0) for char in source[position:])
    closing = next((index for index, depth in enumerate(depths) if depth == 0), None)
    return (
        closing is not None
        and ARROW_PARAMETERS_END.match(source, position + closing + 1) is not None
    )


def _opens_generic(source: str, position: int) -> bool:
    arrow = ARROW_GENERIC_START.match(source, position)
    return GENERIC_START.match(source, position) is not None or (
        arrow is not None and _ends_arrow_parameters(source, arrow.end())
    )


def _opens_jsx_tag(source: str, cursor: ScriptCursor, position: int) -> bool:
    in_text = bool(cursor.frames) and cursor.frames[-1].kind == "element"
    return JSX_TAG_START.match(source, position) is not None and (
        in_text or not _opens_generic(source, position)
    )


def _open_tag(source: str, cursor: ScriptCursor, end: int) -> ScriptCursor:
    match cursor.frames:
        case (*outer, ScriptFrame("element")) if source.startswith("/", end):
            return ScriptCursor(end + 1, (*outer, ScriptFrame("closing")), slash_opens_regex=False)
    if cursor.slash_opens_regex and _opens_jsx_tag(source, cursor, end):
        return ScriptCursor(end, (*cursor.frames, ScriptFrame("opening")), slash_opens_regex=False)
    return ScriptCursor(end, cursor.frames)


def _close_tag(source: str, cursor: ScriptCursor, end: int) -> ScriptCursor:
    match cursor.frames:
        case (*outer, ScriptFrame("opening", 0)) if source[end - 2] != "/":
            return _continue_text(source, end, (*outer, ScriptFrame("element")))
        case (*outer, ScriptFrame("opening" | "closing", 0)):
            return _leave_tag(source, end, tuple(outer))
    return ScriptCursor(end, cursor.frames)


def _read_angle(
    source: str, cursor: ScriptCursor, token: re.Match[str], dialect: ScriptDialect
) -> ScriptCursor:
    if dialect == "script":
        return ScriptCursor(token.end(), cursor.frames)
    if token.group() == "<":
        return _open_tag(source, cursor, token.end())
    return _close_tag(source, cursor, token.end())


def _read_slash(source: str, cursor: ScriptCursor, end: int) -> ScriptCursor:
    regex = REGEX_LITERAL.match(source, cursor.position) if cursor.slash_opens_regex else None
    if regex is not None:
        return ScriptCursor(regex.end(), cursor.frames, slash_opens_regex=False)
    return ScriptCursor(end, cursor.frames)


def _advance(
    source: str, cursor: ScriptCursor, token: re.Match[str], dialect: ScriptDialect
) -> ScriptCursor:
    end = token.end()
    match token.lastgroup:
        case "template":
            return _continue_template(source, end, cursor.frames)
        case "open":
            return _open_brace(cursor, end)
        case "close":
            return _close_brace(source, cursor, end)
        case "slash":
            return _read_slash(source, cursor, end)
        case "angle":
            return _read_angle(source, cursor, token, dialect)
    return ScriptCursor(end, cursor.frames, _opens_regex_after(token, cursor))


def _opens_regex_after(token: re.Match[str], cursor: ScriptCursor) -> bool:
    match token.lastgroup:
        case "block" | "line" | "space":
            return cursor.slash_opens_regex
        case "word":
            return token.group() in WORDS_BEFORE_EXPRESSION
        case "other":
            return True
    return False


def _script_comments(source: str, dialect: ScriptDialect) -> Iterator[re.Match[str]]:
    cursor = ScriptCursor(source.find("\n") + 1 if source.startswith("#!") else 0)
    while cursor.position < len(source):
        token = SCRIPT_TOKEN.match(source, cursor.position)
        assert token is not None
        if token.lastgroup in ("block", "line"):
            yield token
        cursor = _advance(source, cursor, token, dialect)


def _style_comments(source: str) -> Iterator[re.Match[str]]:
    return (token for token in STYLE_TOKEN.finditer(source) if token.group("block"))


def _is_web_directive(comment: str) -> bool:
    if comment.startswith("/*"):
        return (comment.startswith("/**") and comment != "/**/") or _is_tool_directive(comment)
    return comment[2:].startswith(TRIPLE_SLASH_REFERENCE) or _is_tool_directive(comment)


def _is_tool_directive(comment: str) -> bool:
    return comment[2:].strip().startswith(WEB_DIRECTIVES)


def _web_comments(source: str, suffix: str) -> list[int]:
    comments = (
        _style_comments(source)
        if suffix == ".css"
        else _script_comments(source, "jsx" if suffix in JSX_SUFFIXES else "script")
    )
    return [
        source.count("\n", 0, comment.start()) + 1
        for comment in comments
        if not _is_web_directive(comment.group())
    ]


def _web_scanned_sources(root: Path = WEB) -> list[Path]:
    return sorted(path for path in _web_files(root) if path.suffix in WEB_SCANNED_SUFFIXES)


def test_web_scanned_sources_skip_output_directories_at_any_depth(tmp_path: Path) -> None:
    for name in ("node_modules/x.ts", "src/a/node_modules/y.ts", "dist/z.js", "src/a.ts"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    (tmp_path / "vite.config.ts").write_text("")
    assert _web_scanned_sources(tmp_path) == [
        tmp_path / "src" / "a.ts",
        tmp_path / "vite.config.ts",
    ]


def test_web_scanned_sources_never_list_an_output_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("node_modules/pkg/x.ts", "src/dist/y.js", "src/a.ts"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    listed: list[Path] = []
    scandir, listdir = os.scandir, os.listdir

    def record_scandir(path: str) -> Any:
        listed.append(Path(path))
        return scandir(path)

    def record_listdir(path: str) -> list[str]:
        listed.append(Path(path))
        return listdir(path)

    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", record_scandir)
        patch.setattr(os, "listdir", record_listdir)
        scanned = _web_scanned_sources(tmp_path)
    assert scanned == [tmp_path / "src" / "a.ts"]
    assert sorted(listed) == [tmp_path, tmp_path / "src"]


def test_web_scanned_sources_do_not_follow_a_symlinked_directory(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.ts").write_text("")
    (tmp_path / "src" / "loop").symlink_to(tmp_path, target_is_directory=True)
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "b.ts").write_text("")
    (tmp_path / "linked").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    assert _web_scanned_sources(tmp_path) == [
        tmp_path / "elsewhere" / "b.ts",
        tmp_path / "src" / "a.ts",
    ]


def test_no_web_source_carries_a_comment_but_a_doc_block_or_a_tool_directive() -> None:
    commented = [
        f"{path.relative_to(WEB)}:{line}"
        for path in _web_scanned_sources()
        for line in _web_comments(path.read_text(), path.suffix)
    ]
    assert not commented, (
        f"{', '.join(commented)} carry a comment; say it with a name, a type, a named constant "
        "or a test, or delete it"
    )


def test_web_comments_are_found_but_not_doc_blocks_directives_or_literals() -> None:
    source = (
        "#!/usr/bin/env node\n"
        "const a = 1; // why\n"
        "/* note */\n"
        "/** doc */\n"
        "// biome-ignore lint/x: reason\n"
        '/// <reference types="vite/client" />\n'
        'const url = "http://x";\n'
        "const text = `a // b ${c} /* d */`;\n"
        "const nested = `a ${`b // ${{ c: '//' }.c}`} // e`;\n"
        r"const slashes = /\/\//g;"
        "\n"
        "const ratio = width / height; // after a division\n"
        "const quoted = 'it\\'s // here';\n"
        "/* istanbul ignore next */\n"
        "return /[/]/.test(x);\n"
        "const done = items.map((x) => x / 2) / 3;\n"
        "/**/\n"
        "/// not a reference\n"
        "if (ok) { run(); } // after a block\n"
        "// @ts-expect-error the old type\n"
        "const smaller = a < b / c; // after a comparison\n"
    )
    assert _web_comments(source, ".ts") == [2, 3, 11, 16, 17, 18, 20]


def test_tsx_comments_are_found_past_jsx_tags_and_text() -> None:
    source = (
        "const label = <b>x</b>; // why\n"
        "<span>a</span> {/* note */}\n"
        "const gap = <br />; // why\n"
        "<p>Don't {/* note */}</p>\n"
        "const plain = <p>// text, not a comment</p>;\n"
        "const list = <ul>{items.map((x) => <li key={x > 1 ? 'a' : \"b\"}>{x}</li>)}</ul>; // why\n"
        'const bare = <><i title="it\'s">a/b</i></>; /* note */\n'
        "const state = useState<string>('') && a < b / c; // why\n"
        "const nested = <A b={<C/>} c={{ d: 1 }}>it's</A>; // why\n"
        "const text = `${<b>it's</b>} // x`;\n"
        "const more = x > 1; // why\n"
    )
    assert _web_comments(source, ".tsx") == [1, 2, 3, 4, 6, 7, 8, 9, 11]


def test_tsx_generics_are_not_read_as_jsx_tags() -> None:
    source = (
        "const pick = <T,>(x: T) => x; // why\n"
        "type Fn = <T>(x: T) => T; // why\n"
        "type Props = { onChange: <K extends keyof T>(key: K) => void; // why\n"
        "};\n"
        "useCallback(<T,>(x: T) => x, []); // why\n"
        "const label = <b>x</b>;\n"
        "// why\n"
    )
    assert _web_comments(source, ".tsx") == [1, 2, 3, 5, 7]


def test_tsx_text_opening_with_a_parenthesis_is_not_read_as_a_generic() -> None:
    assert _web_comments("const a = <span>(beta)</span>; // why\n", ".tsx") == [1]
    assert _web_comments("const a = <p>(don't)</p>; // why\n", ".tsx") == [1]
    assert _web_comments("const a = <p>(</p>; // why\n", ".tsx") == [1]
    assert _web_comments("const a = <a href={u}>(see https://example.com)</a>;\n", ".tsx") == []


def test_tsx_nested_text_opening_with_a_parenthesis_keeps_its_parent_element() -> None:
    source = "const a = <div><p>(x)</p> text // here</div>;\nconst b = 1; // why\n"
    assert _web_comments(source, ".tsx") == [2]


def test_tsx_text_opening_with_a_parenthesis_on_the_next_line_is_text() -> None:
    source = "const a = (\n  <p>\n    (beta) see https://example.com\n  </p>\n);\n// why\n"
    assert _web_comments(source, ".tsx") == [6]


def test_css_comments_are_found_but_not_inside_strings() -> None:
    source = (
        "/* section */\n"
        "a { background: url('//x/*y*/'); }\n"
        'b { content: "/* none */"; }\n'
        "/** doc */\n"
        "c { width: 1px; } /* trailing */\n"
        "// not a CSS comment\n"
    )
    assert _web_comments(source, ".css") == [1, 5]


def test_tracing_imports_no_orbit_package_but_the_shared_wording() -> None:
    forbidden: list[str] = _contract(TRACING_CONTRACT)["forbidden_modules"]
    modules = pkgutil.iter_modules(orbit.__path__, prefix="orbit.")
    allowed = {"orbit.tracing", "orbit.wording"}
    others = sorted(module.name for module in modules if module.name not in allowed)
    missing = [module for module in others if module not in forbidden]
    assert not missing, f"{TRACING_CONTRACT!r} doesn't forbid {', '.join(missing)}"


def test_neither_the_domain_nor_the_protocol_may_import_tracing() -> None:
    contract = _contract("Neither the domain nor the protocol traces")
    assert contract["type"] == "forbidden"
    assert set(contract["source_modules"]) == {"orbit.agent.domain", "orbit.protocol"}
    assert "orbit.tracing" in contract["forbidden_modules"]


def test_only_external_adapters_and_the_cli_may_import_the_runner() -> None:
    contract = _contract("Only external adapters and the CLI use the runner")
    assert contract["type"] == "forbidden"
    runner = ("gateway_wire", "runner_wire", "runner_server", "runner_client", "podman_runner")
    assert set(contract["forbidden_modules"]) == {f"orbit.agent.external.{name}" for name in runner}
    sources = set(contract["source_modules"])
    assert {"orbit.agent.application", "orbit.agent.domain", "orbit.web"} <= sources
    assert not sources & {"orbit.agent", "orbit.agent.external", "orbit.cli"}


def _top_level() -> set[str]:
    modules = pkgutil.iter_modules(orbit.__path__, prefix="orbit.")
    return {module.name for module in modules} - {"orbit.__main__"}


def test_execution_imports_no_orbit_package() -> None:
    contract = _contract(EXECUTION_CONTRACT)
    assert contract["source_modules"] == ["orbit.execution"]
    others = sorted(_top_level() - {"orbit.execution"})
    missing = [module for module in others if module not in contract["forbidden_modules"]]
    assert not missing, f"{EXECUTION_CONTRACT!r} doesn't forbid {', '.join(missing)}"


def test_shared_wording_imports_no_orbit_package() -> None:
    contract = _contract(WORDING_CONTRACT)
    assert contract["source_modules"] == ["orbit.wording"]
    others = sorted(_top_level() - {"orbit.wording"})
    missing = [module for module in others if module not in contract["forbidden_modules"]]
    assert not missing, f"{WORDING_CONTRACT!r} doesn't forbid {', '.join(missing)}"


SOURCE = Path(orbit.__file__).parent
HAND_WRITTEN_JOIN = re.compile(
    r"""['"], ['"]\.join\(.*\} (and|or) \{"""
    r"""|['"] (and|or) ['"]\.join\("""
)


def _hand_written_joins(source: str) -> list[int]:
    return [
        number
        for number, line in enumerate(source.splitlines(), start=1)
        if HAND_WRITTEN_JOIN.search(line)
    ]


def test_no_module_but_the_shared_wording_joins_words_by_hand() -> None:
    joining = [
        f"{path.relative_to(SOURCE)}:{line}"
        for path in sorted(SOURCE.rglob("*.py"))
        if path != SOURCE / "wording.py"
        for line in _hand_written_joins(path.read_text())
    ]
    assert not joining, f"{', '.join(joining)} join words by hand; use orbit.wording.join_in_words"


def test_hand_written_joins_are_found_however_they_are_quoted() -> None:
    source = (
        "def listed(names: list[str]) -> str:\n"
        "    *rest, last = names\n"
        "    return f\"{', '.join(rest)} and {last}\"\n"
        "    return f'{\", \".join(rest)} and {last}'\n"
        "    return f\"{', '.join(names)}\"\n"
        '    return f"{a} and {b}"\n'
        "    return join_in_words(names)\n"
        "    return f\"{', '.join(others)} or {last}\"\n"
        '    return " and ".join(names)\n'
        "    return ' or '.join(names)\n"
        '    return "and".join(names)\n'
    )
    assert _hand_written_joins(source) == [3, 4, 8, 9, 10]


ELLIPSIS_MARK = "…"


def _formatted_parts(nodes: Iterable[ast.AST]) -> set[int]:
    return {id(part) for node in nodes if isinstance(node, ast.JoinedStr) for part in node.values}


def _ellipsis_marks(source: str) -> list[int]:
    return _ellipsis_marks_in(_walk_source(source))


def _ellipsis_marks_in(nodes: Sequence[ast.AST]) -> list[int]:
    formatted = _formatted_parts(nodes)
    marks = (node for node in nodes if isinstance(node, ast.Constant))
    return sorted(
        node.lineno for node in marks if node.value == ELLIPSIS_MARK and id(node) not in formatted
    )


def test_no_module_but_the_shared_wording_spells_the_ellipsis_mark() -> None:
    spelling = [
        f"{found.path.relative_to(SOURCE)}:{line}"
        for found in _source_findings()
        if found.path != SOURCE / "wording.py"
        for line in found.ellipsis_marks
    ]
    assert not spelling, f"{', '.join(spelling)} spell the cut mark; use orbit.wording.ELLIPSIS"


def test_ellipsis_marks_are_found_but_not_prose_or_longer_markers_or_formatted_text() -> None:
    source = (
        'MARK = "…"\n'
        "cut = keep_head(text, 10, '…')\n"
        'title = f"Cloning {url}…"\n'
        '_CUT_MARKER = "… "\n'
        "advice = ' (git config --global user.name \"…\")'\n"
        'more = f"… and {count} more"\n'
        '"""A docstring ending …"""\n'
        "cut = keep_head(text, 10, ELLIPSIS)\n"
    )
    assert _ellipsis_marks(source) == [1, 2]


STRERROR_READ = re.compile(r"\.strerror\b(?!\s*\()")
STRERROR_EMBEDDED = ("agent/external/podman_runner.py", "{error.strerror or error}")


def _strerror_reads(source: str) -> list[tuple[int, str]]:
    return [
        (number, line)
        for number, line in enumerate(source.splitlines(), start=1)
        if STRERROR_READ.search(line)
    ]


def _may_read_strerror(module: str, line: str) -> bool:
    embedded_module, embedded_part = STRERROR_EMBEDDED
    return (
        module == "wording.py"
        or re.fullmatch(r"agent/external/skills/[^/]+/scripts/.+", module) is not None
        or (module == embedded_module and embedded_part in line)
    )


def test_no_module_but_the_shared_wording_words_an_os_error_by_hand() -> None:
    reads = [
        f"{module}:{number}"
        for path in sorted(SOURCE.rglob("*.py"))
        for module in [path.relative_to(SOURCE).as_posix()]
        for number, line in _strerror_reads(path.read_text())
        if not _may_read_strerror(module, line)
    ]
    assert not reads, f"{', '.join(reads)} read strerror; use orbit.wording.word_os_error"


def test_strerror_reads_are_found_but_not_calls_to_os_strerror() -> None:
    source = (
        '    raise ConfigError(f"{path}: {error.strerror}.")\n'
        "    return error.strerror or str(error)\n"
        "    reason = exc.strerror\n"
        "    raise OSError(number, os.strerror(number), program)\n"
        "    return word_os_error(error)\n"
    )
    assert [number for number, _ in _strerror_reads(source)] == [1, 2, 3]


def test_strerror_reads_are_allowed_only_where_they_cant_use_the_shared_wording() -> None:
    line = '    raise ConfigError(f"{path}: {error.strerror}.")'
    embedded = '    sys.stderr.write(f"Could not start: {error.strerror or error}\\n")'
    assert _may_read_strerror("wording.py", line)
    assert _may_read_strerror("agent/external/skills/cpp/scripts/check_includes.py", line)
    assert _may_read_strerror("agent/external/podman_runner.py", embedded)
    assert not _may_read_strerror("agent/external/podman_runner.py", line)
    assert not _may_read_strerror("agent/external/skill_files.py", line)


def _catches_os_error(caught: ast.expr) -> bool:
    names = caught.elts if isinstance(caught, ast.Tuple) else [caught]
    return any(isinstance(name, ast.Name) and name.id == "OSError" for name in names)


def _formats_raw(node: ast.AST, name: str) -> bool:
    match node:
        case ast.FormattedValue(value=ast.Name(id=formatted)):
            return formatted == name
        case ast.Call(func=ast.Name(id="str"), args=[ast.Name(id=argument)]):
            return argument == name
    return False


RAW_OS_ERRORS_NAMING_THEIR_PATH = frozenset(
    {
        ("agent/external/config_file.py", "raise ChecksUnreadable(str(exc)) from exc"),
    }
)


def _names_caught_os_error(handler: ast.AST) -> TypeIs[ast.ExceptHandler]:
    return (
        isinstance(handler, ast.ExceptHandler)
        and handler.name is not None
        and handler.type is not None
        and _catches_os_error(handler.type)
    )


OS_ERROR_TAKERS = frozenset(
    {
        "BuildingDirFailed",
        "_lock_failure",
        "_word_failure",
        "_unavailable",
        "_word_unstorable",
        "classify_start_failure",
        "handshake_failure",
        "start_failure",
        "strip_bind_address",
        "unreadable",
        "word_error",
        "word_os_error",
        "word_unlistenable",
    }
)


def _callee_name(function: ast.expr) -> str:
    match function:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
    return ""


def _passes_raw(node: ast.AST, name: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and _callee_name(node.func) not in OS_ERROR_TAKERS
        and any(
            isinstance(argument, ast.Name) and argument.id == name
            for argument in [*node.args, *(keyword.value for keyword in node.keywords)]
        )
    )


def _words_raw(node: ast.AST, name: str) -> bool:
    return _formats_raw(node, name) or _passes_raw(node, name)


def _raw_lines(handler: ast.ExceptHandler) -> list[int]:
    return [
        node.lineno
        for statement in handler.body
        for node in ast.walk(statement)
        if isinstance(node, ast.expr) and _words_raw(node, handler.name or "")
    ]


def _exits_on_os_error(call: ast.AST) -> TypeIs[ast.Call]:
    return (
        isinstance(call, ast.Call)
        and _callee_name(call.func) == "exit_on"
        and any(isinstance(error, ast.Name) and error.id == "OSError" for error in call.args)
    )


def _message_lambdas(call: ast.Call) -> list[ast.Lambda]:
    return [
        keyword.value
        for keyword in call.keywords
        if keyword.arg == "message" and isinstance(keyword.value, ast.Lambda)
    ]


def _raw_lambda_lines(message: ast.Lambda) -> list[int]:
    return [
        node.lineno
        for parameter in message.args.args
        for node in ast.walk(message.body)
        if isinstance(node, ast.expr) and _words_raw(node, parameter.arg)
    ]


def _raw_caught_lines(tree: ast.AST) -> list[int]:
    return [
        number
        for handler in ast.walk(tree)
        if _names_caught_os_error(handler)
        for number in _raw_lines(handler)
    ]


def _raw_exited_lines(tree: ast.AST) -> list[int]:
    return [
        number
        for call in ast.walk(tree)
        if _exits_on_os_error(call)
        for message in _message_lambdas(call)
        for number in _raw_lambda_lines(message)
    ]


OS_ERROR_MARK = re.compile(r"\bOSError\b")


def _raw_os_error_wordings(source: str) -> list[int]:
    tree = _parse_marked(source, OS_ERROR_MARK)
    return sorted({*_raw_caught_lines(tree), *_raw_exited_lines(tree)})


def test_no_module_words_a_caught_os_error_raw() -> None:
    raw = [
        f"{module}:{number}"
        for path in sorted(SOURCE.rglob("*.py"))
        for module, lines in [(path.relative_to(SOURCE).as_posix(), path.read_text().splitlines())]
        for number in _raw_os_error_wordings("\n".join(lines))
        if (module, lines[number - 1].strip()) not in RAW_OS_ERRORS_NAMING_THEIR_PATH
    ]
    assert not raw, f"{', '.join(raw)} word an OSError raw; use orbit.wording.word_os_error"


def test_raw_os_error_wordings_are_found_but_not_worded_ones_or_other_errors() -> None:
    source = (
        "try:\n"
        "    read()\n"
        "except OSError as error:\n"
        '    raise Failed(f"Couldn\'t read {path}: {error}") from error\n'
        "except (ValueError, OSError) as exc:\n"
        "    raise Failed(str(exc))\n"
        "except OSError as error:\n"
        '    raise Failed(f"Couldn\'t read {path}: {word_os_error(error)}")\n'
        "except sqlite3.Error as error:\n"
        '    raise Failed(f"Couldn\'t read {path}: {error}")\n'
        "except OSError:\n"
        '    raise Failed(f"Couldn\'t read {path}")\n'
    )
    assert _raw_os_error_wordings(source) == [4, 6]


def test_raw_os_error_wordings_are_found_one_call_away_but_not_through_wording_helpers() -> None:
    source = (
        "try:\n"
        "    read()\n"
        "except (OSError, UnicodeDecodeError) as error:\n"
        "    raise Failed(failure(error)) from error\n"
        "except OSError as exc:\n"
        '    logger.warning("Couldn\'t write %s: %s", path, exc)\n'
        "except OSError as exc:\n"
        "    raise Failed(MESSAGE.format(path=path, reason=exc)) from None\n"
        "except OSError as error:\n"
        "    raise Failed(failure(word_error(error))) from error\n"
        "except OSError as error:\n"
        "    raise Failed(start_failure(command, cwd, error)) from error\n"
        'with exit_on(OSError, message=lambda exc: f"{failed}{exc}"):\n'
        "    step()\n"
        'with exit_on(OSError, message=lambda exc: f"{failed}{word_os_error(exc)}"):\n'
        "    step()\n"
        'with exit_on(ConfigError, message=lambda exc: f"{failed}{exc}"):\n'
        "    step()\n"
    )
    assert _raw_os_error_wordings(source) == [4, 6, 8, 13]


OS_ERROR_OR_ELSE_STR = re.compile(r"isinstance\([^)]*\bOSError\) else str\(")


def test_only_orbit_wording_words_an_os_error_or_else_any_error() -> None:
    copies = [
        f"{path.relative_to(SOURCE).as_posix()}:{number}"
        for path in sorted(SOURCE.rglob("*.py"))
        if path != SOURCE / "wording.py"
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if OS_ERROR_OR_ELSE_STR.search(line)
    ]
    assert not copies, f"{', '.join(copies)} copy orbit.wording.word_error; call it instead"


def test_os_error_or_else_str_is_found_only_in_that_shape() -> None:
    assert OS_ERROR_OR_ELSE_STR.search(
        "    return word_os_error(error) if isinstance(error, OSError) else str(error)"
    )
    assert not OS_ERROR_OR_ELSE_STR.search("    return word_error(error)")


HAND_WRITTEN_PLURAL = re.compile(r"""['"]\)? if [^=]*== 1 else f?(['"]|\()""")
INFLECTING_PLURALS = frozenset(
    {
        ("agent/domain/triggers.py", 'return "every commit" if every == 1'),
    }
)


def _hand_written_plurals(source: str) -> list[str]:
    return [line for line in source.splitlines() if HAND_WRITTEN_PLURAL.search(line)]


def _is_allowed_plural(module: str, line: str) -> bool:
    return any(module == allowed and part in line for allowed, part in INFLECTING_PLURALS)


@cache
def _source_plurals() -> tuple[tuple[str, str], ...]:
    return tuple(
        (path.relative_to(SOURCE).as_posix(), line)
        for path in sorted(SOURCE.rglob("*.py"))
        for line in _hand_written_plurals(path.read_text())
    )


def test_no_module_pluralises_by_hand_unless_it_inflects_more_than_a_noun() -> None:
    plurals = [
        f"{module}: {line.strip()}"
        for module, line in _source_plurals()
        if not _is_allowed_plural(module, line)
    ]
    assert not plurals, f"{'; '.join(plurals)} pluralise by hand; use orbit.wording.noun"


def test_every_inflecting_plural_allowed_is_still_written() -> None:
    plurals = _source_plurals()
    stale = [
        f"{module}: {part}"
        for module, part in sorted(INFLECTING_PLURALS)
        if not any(found == module and part in line for found, line in plurals)
    ]
    assert not stale, f"{'; '.join(stale)} no longer pluralise by hand; drop them"


def test_hand_written_plurals_are_found_however_they_are_quoted() -> None:
    source = (
        '    sessions = "session" if len(viewed) == 1 else "sessions"\n'
        "    noun = 'task' if count == 1 else f'{count} tasks'\n"
        '    they, s = ("it", "s") if count == 1 else ("they", "")\n'
        "    return singular if count == 1 else plural\n"
        '    return "next" if position == 1 else ordinal(position)\n'
        '    sessions = noun(len(viewed), "session")\n'
    )
    assert _hand_written_plurals(source) == source.splitlines()[:3]


def test_a_hand_written_plural_is_allowed_only_in_its_own_module() -> None:
    line = '    return "every commit" if every == 1 else f"every {every} commits"'
    assert _is_allowed_plural("agent/domain/triggers.py", line)
    assert not _is_allowed_plural("agent/domain/board.py", line)


UNIT_SUFFIXED = re.compile(r"[A-Z0-9_]+_(SECONDS|MS)")
UNIT_SUFFIX_MARK = re.compile(r"_(?:SECONDS|MS)\b")


def _assigned_values(statement: ast.stmt) -> list[tuple[str, ast.expr | None]]:
    match statement:
        case ast.Assign(targets=targets, value=value):
            return [(target.id, value) for target in targets if isinstance(target, ast.Name)]
        case ast.AnnAssign(target=ast.Name(id=name), value=value):
            return [(name, value)]
        case _:
            return []


def _unit_suffixed_constants(source: str) -> list[str]:
    return [
        name
        for statement in _parse_marked(source, UNIT_SUFFIX_MARK).body
        for name, _ in _assigned_values(statement)
        if UNIT_SUFFIXED.fullmatch(name)
    ]


def test_no_module_names_a_duration_constant_for_its_unit() -> None:
    constants = [
        f"{path.relative_to(SOURCE).as_posix()}: {name}"
        for path in sorted(SOURCE.rglob("*.py"))
        for name in _unit_suffixed_constants(path.read_text())
    ]
    assert not constants, f"{'; '.join(constants)} carry a unit; use a timedelta"


def test_unit_suffixed_constants_are_found_only_at_module_level() -> None:
    source = (
        "POLL_SECONDS = 0.005\n"
        "WAIT_MS: int = 30\n"
        "POLL_INTERVAL = timedelta(seconds=0.005)\n"
        "SECONDS = 1\n"
        "def wait() -> None:\n"
        "    GRACE_SECONDS = 5\n"
    )
    assert _unit_suffixed_constants(source) == ["POLL_SECONDS", "WAIT_MS"]


def test_unit_suffixed_constants_include_bare_annotations() -> None:
    assert _unit_suffixed_constants("X_SECONDS: int\n") == ["X_SECONDS"]


PRIVATE_IMPORTS_ALLOWED = frozenset(
    {
        ("protocol/commands.py", "orbit.protocol.models", "_Message"),
        ("protocol/deprecated.py", "orbit.protocol.models", "_Message"),
        ("protocol/events.py", "orbit.protocol.models", "_Message"),
    }
)


def _is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _is_orbit_import(node: ast.AST) -> TypeIs[ast.ImportFrom]:
    return isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "orbit"


def _private_imports(source: str) -> list[tuple[str, str]]:
    return _private_imports_in(_walk_source(source))


def _private_imports_in(nodes: Iterable[ast.AST]) -> list[tuple[str, str]]:
    return [
        (node.module or "", alias.name)
        for node in nodes
        if _is_orbit_import(node)
        for alias in node.names
        if _is_private(alias.name)
    ]


@cache
def _source_private_imports() -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (found.path.relative_to(SOURCE).as_posix(), module, name)
        for found in _source_findings()
        for module, name in found.private_imports
    )


def test_no_module_imports_a_name_private_to_another_unless_allowed() -> None:
    imports = [
        f"{importer}: {name} from {module}"
        for importer, module, name in _source_private_imports()
        if (importer, module, name) not in PRIVATE_IMPORTS_ALLOWED
    ]
    assert not imports, f"{'; '.join(imports)} import private names; give them public names"


def test_every_private_import_allowed_is_still_written() -> None:
    imports = _source_private_imports()
    stale = [", ".join(allowed) for allowed in sorted(PRIVATE_IMPORTS_ALLOWED - set(imports))]
    assert not stale, f"{'; '.join(stale)} are no longer imported; drop them"


def test_private_imports_are_found_however_they_are_written() -> None:
    source = (
        "from orbit.cli.options import _SERVE_FLAGS\n"
        "from orbit.cli.options import (\n"
        "    CaOption,\n"
        "    _hidden as hidden,\n"
        ")\n"
        "from orbit import __version__\n"
        "from typing import _SpecialForm\n"
        "from orbit.cli.options import SERVE_FLAGS\n"
        "def build() -> None:\n"
        "    from orbit.protocol.models import _Message\n"
    )
    assert _private_imports(source) == [
        ("orbit.cli.options", "_SERVE_FLAGS"),
        ("orbit.cli.options", "_hidden"),
        ("orbit.protocol.models", "_Message"),
    ]


def test_tools_import_no_orbit_package_but_the_domain_and_the_shared_wording() -> None:
    contract = _contract(TOOLS_CONTRACT)
    assert contract["source_modules"] == ["tools"]
    agent = pkgutil.iter_modules(orbit.agent.__path__, prefix="orbit.agent.")
    others = (_top_level() - {"orbit.agent", "orbit.wording"}) | {
        module.name for module in agent if module.name != "orbit.agent.domain"
    }
    missing = sorted(others - set(contract["forbidden_modules"]))
    assert not missing, f"{TOOLS_CONTRACT!r} doesn't forbid {', '.join(missing)}"


def test_neither_the_domain_nor_the_protocol_may_import_execution() -> None:
    contract = _contract("Neither the domain nor the protocol uses execution")
    assert contract["type"] == "forbidden"
    assert set(contract["source_modules"]) == {"orbit.agent.domain", "orbit.protocol"}
    assert "orbit.execution" in contract["forbidden_modules"]


def test_only_the_cli_may_import_telemetry() -> None:
    contract = _contract("Only the CLI uses telemetry")
    assert "orbit.telemetry" in contract["forbidden_modules"]
    assert _top_level() - set(contract["source_modules"]) == {"orbit.cli", "orbit.telemetry"}


def test_only_telemetry_may_import_opentelemetry() -> None:
    contract = _contract("Only telemetry uses OpenTelemetry")
    assert contract["forbidden_modules"] == ["opentelemetry"]
    assert _top_level() - set(contract["source_modules"]) == {"orbit.telemetry"}


FUNCTION_NAMES = TESTS / "function_names.toml"
NOUN_BASELINE_SIZE = 1342
"""How many noun names the baseline lists; lower it as entries are removed, never raise it."""
QUESTION_PREFIXES = ("is_", "has_", "can_")
HOOK_PREFIXES = ("on_", "watch_", "action_", "validate_", "compute_", "key_", "pytest_", "test_")
HOOK_NAMES = frozenset({"compose", "render", "main", "utcoffset", "dst", "tzname", "fromutc"})
CALLER_NAMED_DECORATORS = frozenset(
    {"property", "cached_property", "setter", "deleter", "fixture", "override"}
)
FUNCTION_NAME_TREES = ("tools", "scripts", "benchmarks")


def _function_names_config() -> dict[str, list[str]]:
    config: dict[str, list[str]] = tomllib.loads(FUNCTION_NAMES.read_text())
    return config


@dataclass(frozen=True)
class Verbs:
    """The verbs a function's name may start with, its ``leading`` verbs, and the ``results``
    nouns a name may end with only when it starts with one of the ``wording`` verbs, so that
    ``purge_refusal`` reads as a noun, though ``purge`` is a verb, and ``word_purge_refusal``
    as a verb."""

    leading: frozenset[str]
    results: frozenset[str] = frozenset()
    wording: frozenset[str] = frozenset()


def _configured_verbs() -> Verbs:
    config = _function_names_config()
    return Verbs(
        frozenset(config["verbs"]),
        frozenset(config["result_nouns"]),
        frozenset(config["result_verbs"]),
    )


def _decorator_name(decorator: ast.expr) -> str:
    match decorator:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
        case ast.Call(func=called):
            return _decorator_name(called)
    return ""


def _is_named_by_its_caller(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    bare = function.name.lstrip("_")
    return (
        (function.name.startswith("__") and function.name.endswith("__"))
        or any(_decorator_name(d) in CALLER_NAMED_DECORATORS for d in function.decorator_list)
        or bare.startswith(HOOK_PREFIXES)
        or bare in HOOK_NAMES
    )


def _qualified_functions(
    node: ast.AST, prefix: str
) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    for child in list_statement_children(node):
        match child:
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                yield f"{prefix}{child.name}", child
                yield from _qualified_functions(child, f"{prefix}{child.name}.")
            case ast.ClassDef():
                yield from _qualified_functions(child, f"{prefix}{child.name}.")
            case _:
                yield from _qualified_functions(child, prefix)


def _chosen_function_names(source: str) -> set[str]:
    return _chosen_function_names_in(ast.parse(source))


def _chosen_function_names_in(tree: ast.Module) -> set[str]:
    return {
        qualname
        for qualname, node in _qualified_functions(tree, "")
        if not _is_named_by_its_caller(node)
    }


def _module_function_names(source: str, module: str) -> set[str]:
    return _module_function_names_in(ast.parse(source), module)


def _module_function_names_in(tree: ast.Module, module: str) -> set[str]:
    return {f"{module}:{qualname}" for qualname in _chosen_function_names_in(tree)}


def _bare_name(key: str) -> str:
    return key.rpartition(":")[2].rpartition(".")[2]


def _is_verb_named(name: str, verbs: Verbs) -> bool:
    words = name.lstrip("_").split("_")
    names_a_result = len(words) > 1 and words[-1] in verbs.results
    return name.lstrip("_").startswith(QUESTION_PREFIXES) or (
        words[0] in verbs.leading and (not names_a_result or words[0] in verbs.wording)
    )


def _noun_names(names: Set[str], verbs: Verbs) -> set[str]:
    return {name for name in names if not _is_verb_named(_bare_name(name), verbs)}


def _misnamed(names: Set[str], verbs: Verbs, baseline: set[str]) -> list[str]:
    return sorted(_noun_names(names, verbs) - baseline)


def _stale(names: Set[str], verbs: Verbs, baseline: set[str]) -> list[str]:
    return sorted(baseline - _noun_names(names, verbs))


def _module_name(source: Path, path: Path) -> str:
    parts = path.relative_to(source.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _find_tree_function_names(source: Path) -> frozenset[str]:
    return frozenset(
        key
        for path in sorted(source.rglob("*.py"))
        for key in _module_function_names(path.read_text(), _module_name(source, path))
    )


def _find_trees_function_names(root: Path) -> frozenset[str]:
    return frozenset(
        key for tree in FUNCTION_NAME_TREES for key in _find_tree_function_names(root / tree)
    )


@cache
def _tree_function_names() -> frozenset[str]:
    return _find_trees_function_names(ROOT)


def _source_function_names() -> frozenset[str]:
    return _tree_function_names() | {
        key for found in _source_findings() for key in found.function_names
    }


def test_every_function_orbit_names_starts_with_a_verb_unless_the_baseline_lists_it() -> None:
    nouns = set(_function_names_config()["nouns"])
    misnamed = _misnamed(_source_function_names(), _configured_verbs(), nouns)
    assert not misnamed, (
        f"{', '.join(misnamed)} should start with a verb from {FUNCTION_NAMES.name}, "
        f"or with {', '.join(QUESTION_PREFIXES)}"
    )


def test_the_noun_baseline_lists_only_noun_names_still_in_use() -> None:
    nouns = set(_function_names_config()["nouns"])
    stale = _stale(_source_function_names(), _configured_verbs(), nouns)
    assert not stale, f"drop {', '.join(stale)} from the nouns in {FUNCTION_NAMES.name}"


def test_the_noun_baseline_grows_no_larger_than_its_pinned_size() -> None:
    nouns = _function_names_config()["nouns"]
    assert len(nouns) <= NOUN_BASELINE_SIZE, (
        f"{FUNCTION_NAMES.name} lists {len(nouns)} nouns, more than {NOUN_BASELINE_SIZE}: "
        "name the new function as a verb instead"
    )
    assert len(nouns) == NOUN_BASELINE_SIZE, (
        f"{FUNCTION_NAMES.name} lists {len(nouns)} nouns: lower NOUN_BASELINE_SIZE to match"
    )


INLINE_FILTER_BASELINE_SIZE = 215
"""How many inline ``isinstance`` filters the tests hold; lower it as they move onto
``list_events_of``, never raise it."""
INLINE_FILTER = re.compile(
    r"\[\s*(\w+)\s+for\s+\1\s+in\s+[^\[\]]+?\s+if\s+isinstance\(\s*\1\s*,[^\[\]]*?\)\s*\]"
)


def _count_inline_filters(source: str) -> int:
    return sum(1 for _ in INLINE_FILTER.finditer(source))


def test_inline_filters_are_counted_only_where_the_item_itself_is_kept() -> None:
    source = (
        "a = [e for e in events "
        "if isinstance(e, Notice)]\n"
        "b = [\n    event\n    for event in self.posted\n    if isinstance(event, AutoEnded)\n]\n"
        "c = [e.message for e in events if isinstance(e, Notice)]\n"
        "d = list_events_of(Notice, events)\n"
    )
    assert _count_inline_filters(source) == 2


def test_inline_filters_in_tests_grow_no_larger_than_their_pinned_size() -> None:
    count = sum(_count_inline_filters(path.read_text()) for path in TESTS.rglob("*.py"))
    assert count <= INLINE_FILTER_BASELINE_SIZE, (
        f"the tests hold {count} inline isinstance filters, more than "
        f"{INLINE_FILTER_BASELINE_SIZE}: pick events with list_events_of from tests/agent_fakes.py"
    )
    assert count == INLINE_FILTER_BASELINE_SIZE, (
        f"the tests hold {count} inline isinstance filters: lower INLINE_FILTER_BASELINE_SIZE "
        "to match"
    )


EXAMPLE_FUNCTIONS = (
    "class Panel:\n"
    "    def __init__(self) -> None: ...\n"
    "    @property\n"
    "    def title(self) -> str: ...\n"
    "    @title.setter\n"
    "    def title(self, value: str) -> None: ...\n"
    "    @functools.cached_property\n"
    "    def rows(self) -> int: ...\n"
    "    def compose(self) -> None: ...\n"
    "    def on_mount(self) -> None: ...\n"
    "    def _watch_depth(self) -> None: ...\n"
    "    def action_quit(self) -> None: ...\n"
    "    @staticmethod\n"
    "    def depth_labels() -> list[str]: ...\n"
    "def label_depths() -> list[str]: ...\n"
    "def is_ready() -> bool: ...\n"
    "async def _depth_choice() -> int:\n"
    "    def picked() -> None: ...\n"
    "def _find_changed_from() -> None: ...\n"
)
EXAMPLE_VERBS = Verbs(frozenset({"label", "find"}))


def test_a_newly_added_noun_named_function_fails_however_it_is_defined() -> None:
    names = _chosen_function_names(EXAMPLE_FUNCTIONS)
    misnamed = _misnamed(names, EXAMPLE_VERBS, {"Panel.depth_labels"})
    assert misnamed == ["_depth_choice", "_depth_choice.picked"]


def test_a_noun_name_baselined_in_one_module_still_fails_in_another() -> None:
    source = "class Panel:\n    def depth_labels(self) -> list[str]: ...\n"
    names = _module_function_names(source, "orbit.a") | _module_function_names(source, "orbit.b")
    misnamed = _misnamed(names, EXAMPLE_VERBS, {"orbit.a:Panel.depth_labels"})
    assert misnamed == ["orbit.b:Panel.depth_labels"]


def test_a_baseline_entry_no_longer_a_noun_named_function_is_stale() -> None:
    names = _chosen_function_names(EXAMPLE_FUNCTIONS)
    baseline = {"Panel.depth_labels", "_find_changed_from", "depth_labels", "depth_gone"}
    stale = _stale(names, EXAMPLE_VERBS, baseline)
    assert stale == ["_find_changed_from", "depth_gone", "depth_labels"]


def test_a_baseline_key_whose_function_was_renamed_is_stale() -> None:
    names = _module_function_names("def list_containers() -> None: ...\n", "orbit.ports")
    stale = _stale(names, EXAMPLE_VERBS, {"orbit.ports:listed"})
    assert stale == ["orbit.ports:listed"]


def test_a_noun_named_function_in_tools_scripts_or_benchmarks_fails(tmp_path: Path) -> None:
    for tree in (*FUNCTION_NAME_TREES, "docs"):
        (tmp_path / tree / "nested").mkdir(parents=True)
        (tmp_path / tree / "nested" / "round.py").write_text(
            "def find_round() -> None: ...\ndef round_outcome() -> None: ...\n"
        )
    names = _find_trees_function_names(tmp_path)
    assert _misnamed(names, EXAMPLE_VERBS, set()) == [
        "benchmarks.nested.round:round_outcome",
        "scripts.nested.round:round_outcome",
        "tools.nested.round:round_outcome",
    ]


def test_pytest_hooks_tests_fixtures_and_overrides_are_named_by_their_caller() -> None:
    source = (
        "def pytest_configure(config: object) -> None: ...\n"
        "def test_a_round_ends() -> None: ...\n"
        "@pytest.fixture\n"
        "def database() -> None: ...\n"
        "@fixture(params=[1, 2])\n"
        "def _board() -> None: ...\n"
        "class Tree(Base):\n"
        "    @override\n"
        "    def head(self) -> None: ...\n"
        "def board() -> None: ...\n"
    )
    assert _misnamed(_chosen_function_names(source), EXAMPLE_VERBS, set()) == ["board"]


RESULT_VERBS = Verbs(
    frozenset({"clone", "purge", "word"}), frozenset({"losses", "refusal"}), frozenset({"word"})
)


def test_a_name_ending_in_a_result_noun_fails_unless_a_wording_verb_starts_it() -> None:
    source = (
        "def clone_losses() -> list[str]: ...\n"
        "def _purge_refusal() -> str: ...\n"
        "def word_clone_losses() -> list[str]: ...\n"
        "def word_purge_refusal() -> str: ...\n"
        "def clone_repository() -> None: ...\n"
        "def purge() -> None: ...\n"
    )
    misnamed = _misnamed(_chosen_function_names(source), RESULT_VERBS, set())
    assert misnamed == ["_purge_refusal", "clone_losses"]


def test_a_one_word_name_that_is_also_a_result_noun_is_a_verb() -> None:
    verbs = Verbs(frozenset({"note"}), frozenset({"note"}))
    assert _misnamed(_chosen_function_names("def note() -> None: ...\n"), verbs, set()) == []


def _found_refusals(names: Set[str]) -> list[str]:
    return sorted(name for name in names if _is_found_refusal(_bare_name(name).lstrip("_")))


def _is_found_refusal(name: str) -> bool:
    return name.startswith("find_") and name.endswith("_refusal")


def test_no_function_finds_a_refusal_it_should_refuse() -> None:
    found = _found_refusals(_source_function_names())
    assert not found, (
        f"{', '.join(found)} say why something is refused: name them refuse_*, not find_*_refusal"
    )


def test_found_refusals_are_functions_named_find_and_refusal_public_or_private() -> None:
    source = (
        "def find_spec_refusal() -> str | None: ...\n"
        "class Host:\n"
        "    def find_work_refusal(self) -> str | None: ...\n"
        "def refuse_spec_work() -> str | None: ...\n"
        "def find_work_refusal_code() -> str: ...\n"
        "def _find_test_refusal() -> str | None: ...\n"
    )
    found = _found_refusals(_chosen_function_names(source))
    assert found == ["Host.find_work_refusal", "_find_test_refusal", "find_spec_refusal"]


WEB_NOUN_BASELINE_SIZE = 445
"""How many noun names the web baseline lists; lower it as entries are removed, never raise
it."""
WEB_QUESTION_WORDS = frozenset({"is", "has", "can"})
WEB_FUNCTION = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+(?P<declared>\w+)"
    r"|^(?:export\s+)?const\s+(?P<bound>\w+)\s*(?::[^=\n]+)?=\s*(?:async\s*)?"
    r"(?:[(<]|function\b|\w+\s*=>)",
    re.MULTILINE,
)
HOOK_NAME = re.compile(r"use(?![a-z])")


def _is_component_or_hook(name: str) -> bool:
    bare = name.lstrip("_")
    return bare[:1].isupper() or HOOK_NAME.match(bare) is not None


def _leading_word(name: str) -> str:
    return re.sub(r"[A-Z].*", "", name.lstrip("_"))


def _web_functions(source: str) -> list[tuple[int, str]]:
    declared = [
        (source.count("\n", 0, match.start()) + 1, match["declared"] or match["bound"])
        for match in WEB_FUNCTION.finditer(source)
    ]
    return [(number, name) for number, name in declared if not _is_component_or_hook(name)]


def _web_noun_names(source: str, verbs: frozenset[str]) -> list[tuple[int, str]]:
    return [
        (number, name)
        for number, name in _web_functions(source)
        if _leading_word(name) not in verbs | WEB_QUESTION_WORDS
    ]


def _web_noun_keys(source: str, path: str, verbs: frozenset[str]) -> list[tuple[int, str]]:
    return [(number, f"{path}:{name}") for number, name in _web_noun_names(source, verbs)]


@cache
def _web_noun_names_in_use(verbs: frozenset[str]) -> tuple[tuple[int, str], ...]:
    return tuple(
        found
        for path in _web_sources()
        for found in _web_noun_keys(path.read_text(), path.relative_to(WEB).as_posix(), verbs)
    )


def _web_misnamed(found: Sequence[tuple[int, str]], baseline: set[str]) -> list[str]:
    return [f"{key} (line {number})" for number, key in found if key not in baseline]


def _web_stale(found: Sequence[tuple[int, str]], baseline: set[str]) -> list[str]:
    return sorted(baseline - {key for _, key in found})


def test_every_web_function_starts_with_a_verb_unless_the_web_baseline_lists_it() -> None:
    config = _function_names_config()
    found = _web_noun_names_in_use(frozenset(config["verbs"]))
    misnamed = _web_misnamed(found, set(config["web_nouns"]))
    assert not misnamed, (
        f"{', '.join(misnamed)} should start with a verb from {FUNCTION_NAMES.name}, or with "
        f"{', '.join(sorted(WEB_QUESTION_WORDS))}"
    )


def test_the_web_noun_baseline_lists_only_noun_names_still_in_use() -> None:
    config = _function_names_config()
    found = _web_noun_names_in_use(frozenset(config["verbs"]))
    stale = _web_stale(found, set(config["web_nouns"]))
    assert not stale, f"drop {', '.join(stale)} from the web_nouns in {FUNCTION_NAMES.name}"


def test_the_web_noun_baseline_grows_no_larger_than_its_pinned_size() -> None:
    web_nouns = _function_names_config()["web_nouns"]
    assert len(web_nouns) <= WEB_NOUN_BASELINE_SIZE, (
        f"{FUNCTION_NAMES.name} lists {len(web_nouns)} web nouns, more than "
        f"{WEB_NOUN_BASELINE_SIZE}: name the new function as a verb instead"
    )
    assert len(web_nouns) == WEB_NOUN_BASELINE_SIZE, (
        f"{FUNCTION_NAMES.name} lists {len(web_nouns)} web nouns: lower WEB_NOUN_BASELINE_SIZE "
        "to match"
    )


EXAMPLE_WEB_FUNCTIONS = (
    "function detailTitle(entry: Entry): string {\n"
    "const pagingNote = (page: Page) => page.note;\n"
    "export function prettyJson<T>(value: T): string {\n"
    "export async function buildTitle(entry: Entry): Promise<string> {\n"
    "const copiedNote = async () => {};\n"
    "function detailBody(entry: Entry) {\n"
    "export function DetailPane(props: Props) {\n"
    "export const useScroller = () => {};\n"
    "export const isReady = (): boolean => true;\n"
    "  function innerNote() {\n"
    "const notesTitle = notes.at(-1);\n"
    "export const _bodyText = function (value: unknown) {\n"
    "const sent =\n"
    "  (envelope: Envelope): Happening =>\n"
    "  (state) => send(state, envelope);\n"
    "export default function main() {}\n"
)
EXAMPLE_WEB_VERBS = frozenset({"build", "send"})


def test_a_newly_added_noun_named_web_function_fails_however_it_is_declared() -> None:
    assert _web_noun_names(EXAMPLE_WEB_FUNCTIONS, EXAMPLE_WEB_VERBS) == [
        (1, "detailTitle"),
        (2, "pagingNote"),
        (3, "prettyJson"),
        (5, "copiedNote"),
        (6, "detailBody"),
        (12, "_bodyText"),
        (13, "sent"),
        (16, "main"),
    ]


def test_a_noun_named_web_function_the_web_baseline_lists_passes() -> None:
    found = _web_noun_keys(EXAMPLE_WEB_FUNCTIONS, "src/a.ts", EXAMPLE_WEB_VERBS)
    baseline = {"src/a.ts:copiedNote", "src/a.ts:sent", "src/a.ts:main", "src/a.ts:gone"}
    assert _web_misnamed(found, baseline) == [
        "src/a.ts:detailTitle (line 1)",
        "src/a.ts:pagingNote (line 2)",
        "src/a.ts:prettyJson (line 3)",
        "src/a.ts:detailBody (line 6)",
        "src/a.ts:_bodyText (line 12)",
    ]


EXAMPLE_WEB_NOUN = "export function listed(): string[] {\n"


def test_a_web_noun_name_baselined_in_one_file_still_fails_in_another() -> None:
    found = _web_noun_keys(EXAMPLE_WEB_NOUN, "src/a.ts", EXAMPLE_WEB_VERBS) + _web_noun_keys(
        EXAMPLE_WEB_NOUN, "src/b.ts", EXAMPLE_WEB_VERBS
    )
    assert _web_misnamed(found, {"src/a.ts:listed"}) == ["src/b.ts:listed (line 1)"]


def test_a_web_noun_name_baselined_for_its_own_file_passes() -> None:
    found = _web_noun_keys(EXAMPLE_WEB_NOUN, "src/b.ts", EXAMPLE_WEB_VERBS)
    assert _web_misnamed(found, {"src/a.ts:listed", "src/b.ts:listed"}) == []


def test_a_web_baseline_key_goes_stale_when_only_another_file_has_the_name() -> None:
    found = _web_noun_keys(EXAMPLE_WEB_NOUN, "src/b.ts", EXAMPLE_WEB_VERBS)
    assert _web_stale(found, {"src/a.ts:listed", "src/b.ts:listed"}) == ["src/a.ts:listed"]


WEB_UI = WEB / "src" / "ui"
UI_ATTRIBUTE_LITERAL = re.compile(
    r"""\b(?:aria-label|title|placeholder)="""
    r"""(?:"[^"]*"|'[^']*'|\{\s*(?:"[^"]*"|'[^']*'|`(?P<template>[^`]*)`)\s*\})"""
)
UI_TEXT_LITERAL = re.compile(r"[^<{]*")
UI_CHILD_LITERAL = re.compile(
    r"""\{\s*(?P<text>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)\s*\}"""
)
TEMPLATE_PLACEHOLDER = re.compile(r"\$\{[^}]*\}")
LETTER = re.compile(r"[A-Za-z]")
HTML_ENTITY = re.compile(r"&#?\w+;")
CODE_TOKEN = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|[{}]"""
    r"""|(?<![\w.$\])])<(?=[A-Za-z>])""",
    re.DOTALL,
)
TAG_NAME = re.compile(r"<(?:[A-Za-z][\w.:-]*)?")
ATTRIBUTE_PART = re.compile(r"""\s+|[\w:.-]+=?|"[^"]*"|'[^']*'""")
TAG_END = re.compile(r"\s*(?P<closing>/?)>")

type Scanned = tuple[int, list[int]]


def _has_literal_words(template: str | None) -> bool:
    return template is None or LETTER.search(TEMPLATE_PLACEHOLDER.sub("", template)) is not None


def _has_text_words(text: str) -> bool:
    return LETTER.search(TEMPLATE_PLACEHOLDER.sub("", HTML_ENTITY.sub("", text))) is not None


def _scan_code(source: str, start: int) -> Scanned:
    found: list[int] = []
    position = start
    while token := CODE_TOKEN.search(source, position):
        if token.group() == "}":
            return token.end(), found
        position, inner = _scan_token(source, token)
        found.extend(inner)
    return len(source), found


def _scan_token(source: str, token: re.Match[str]) -> Scanned:
    if token.group() == "{":
        return _scan_code(source, token.end())
    if token.group() == "<":
        return _scan_element(source, token.start())
    return token.end(), []


def _scan_tag(source: str, start: int) -> tuple[int, list[int], re.Match[str] | None]:
    found: list[int] = []
    name = TAG_NAME.match(source, start)
    assert name is not None
    position = name.end()
    while source.startswith("{", position) or ATTRIBUTE_PART.match(source, position):
        part = ATTRIBUTE_PART.match(source, position)
        position, inner = (part.end(), []) if part else _scan_code(source, position + 1)
        found.extend(inner)
    return position, found, TAG_END.match(source, position)


def _scan_element(source: str, start: int) -> Scanned:
    position, found, end = _scan_tag(source, start)
    if end is None:
        return position, found
    if end["closing"]:
        return end.end(), found
    children_end, children = _scan_children(source, end.end())
    return children_end, found + children


def _scan_children(source: str, start: int) -> Scanned:
    found: list[int] = []
    position = start
    while position < len(source):
        text = UI_TEXT_LITERAL.match(source, position)
        assert text is not None
        found.extend([text.start()] if _has_text_words(text.group()) else [])
        if source.startswith("</", text.end()):
            return _skip_closing_tag(source, text.end()), found
        position, inner = _scan_child(source, text.end())
        found.extend(inner)
    return position, found


def _skip_closing_tag(source: str, start: int) -> int:
    end = source.find(">", start)
    return len(source) if end < 0 else end + 1


def _scan_child(source: str, start: int) -> Scanned:
    if start >= len(source):
        return start, []
    if source[start] == "<":
        return _scan_element(source, start)
    literal = UI_CHILD_LITERAL.match(source, start)
    if literal:
        return literal.end(), [start] if _has_text_words(literal["text"]) else []
    return _scan_code(source, start + 1)


def _find_jsx_words(source: str) -> list[int]:
    found: list[int] = []
    position = 0
    while position < len(source):
        position, inner = _scan_code(source, position)
        found.extend(inner)
    return found


def _find_ui_literals(source: str) -> list[int]:
    attributes = [
        match.start()
        for match in UI_ATTRIBUTE_LITERAL.finditer(source)
        if _has_literal_words(match["template"])
    ]
    return sorted(
        source.count("\n", 0, start) + 1 for start in attributes + _find_jsx_words(source)
    )


def test_no_web_widget_spells_its_own_words() -> None:
    spelled = [
        f"{path.relative_to(WEB)}:{line}"
        for path in sorted(WEB_UI.glob("*.tsx"))
        if not path.name.endswith(".test.tsx")
        for line in _find_ui_literals(path.read_text())
    ]
    assert not spelled, (
        f"{', '.join(spelled)} spell words in a widget; move them into the screen's module in "
        "src/view and import them from there"
    )


def test_words_spelled_in_a_web_widget_are_found_however_they_are_written() -> None:
    source = (
        '<ul aria-label="X"></ul>\n'
        "<p title='Why'></p>\n"
        '<input placeholder={"Filter"} />\n'
        "<button aria-label={`Cancel ${id}`}></button>\n"
        "<p>Disconnected from the control plane.</p>\n"
        "<h1>\n"
        "  Orbit\n"
        "</h1>\n"
        "<ul aria-label={WORKING_LABEL} />\n"
        "<b aria-label={`${key} ${label}`}>{BLOCKING_NOTE}</b>\n"
        "const ref = useRef<HTMLDivElement>(null);\n"
        "items.map((item) => <li>{item}</li>);\n"
        "const fits = top > 0 : Math.ceil(top) + height < bottom;\n"
        "<span> · </span>\n"
        "<p>Review of {id}</p>\n"
        "<b>{count} running</b>\n"
        '<span>{"Delete"}</span>\n'
        "<p>Run (ctrl+r)</p>\n"
        '<p>Run "orbit serve" first</p>\n'
        "<p>Retrying; please wait</p>\n"
        "<i>{' '}&nbsp;{`${a}`}</i>\n"
        '<span>{" " + label}</span>\n'
        '<p>{"Gone"}</p>\n'
        "<div>\n"
        "<p>Gone</p>\n"
        "</div>\n"
        "<div>{failed && <p>Failed</p>}</div>\n"
        "<Card header={<b>New</b>} />\n"
        "<p><b>{n}</b> more</p>\n"
    )
    assert _find_ui_literals(source) == [
        1,
        2,
        3,
        4,
        5,
        6,
        15,
        16,
        17,
        18,
        19,
        20,
        23,
        25,
        27,
        28,
        29,
    ]


def test_a_widget_source_cut_short_is_still_scanned_to_its_end() -> None:
    source = "}\nconst pick = <T,>(item: T) => item;\n<p>Gone</p"
    assert _find_ui_literals(source) == [3]
    assert _find_ui_literals("<p>Cut") == [1]


TELEMETRY_VOCABULARY = "tracing/names.py"
SQLITE_DATABASE_FILE = ("agent/external/sqlite_store.py", "orbit.db")
SPEC_FOLDER_MARKER = ("agent/domain/proofs.py", "orbit.toml")
RUNNER_ID_LABEL = ("agent/domain/containers.py", "orbit.runner")
WORKSPACE_ID_LABEL = ("agent/domain/containers.py", "orbit.workspace")
PAIR_POD_LABEL = ("agent/domain/containers.py", "orbit.pair")
NETWORK_KIND_LABEL = ("agent/domain/runner_networks.py", "orbit.network")
GATEWAY_URL_LABEL = ("agent/domain/runner_networks.py", "orbit.gateway")
TURN_CONTAINER_LABELS = (
    ("agent/domain/turn_specs.py", "orbit.task"),
    ("agent/domain/turn_specs.py", "orbit.role"),
    ("agent/domain/turn_specs.py", "orbit.turn"),
)
NOT_TELEMETRY_NAMES = frozenset(
    {
        SQLITE_DATABASE_FILE,
        SPEC_FOLDER_MARKER,
        RUNNER_ID_LABEL,
        WORKSPACE_ID_LABEL,
        PAIR_POD_LABEL,
        NETWORK_KIND_LABEL,
        GATEWAY_URL_LABEL,
        *TURN_CONTAINER_LABELS,
    }
)
TELEMETRY_NAME = re.compile(r"(?:orbit|gen_ai)\.[\w.]*|error\.type")
INSTRUMENT_FACTORIES = frozenset(
    {"create_counter", "create_histogram", "create_up_down_counter", "create_gauge", "register"}
)


def _instrument_names(nodes: Iterable[ast.AST]) -> set[int]:
    return {
        id(call.args[0])
        for call in nodes
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in INSTRUMENT_FACTORIES
        and call.args
    }


def _telemetry_literals(source: str) -> list[str]:
    return _telemetry_literals_in(_walk_source(source))


def _telemetry_literals_in(nodes: Sequence[ast.AST]) -> list[str]:
    instruments = _instrument_names(nodes)
    return [
        node.value
        for node in nodes
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in instruments
        and TELEMETRY_NAME.fullmatch(node.value)
    ]


def _spelled_names(literals_by_module: Iterable[tuple[str, Sequence[str]]]) -> list[str]:
    return [
        f"{module}: {literal}"
        for module, literals in sorted(literals_by_module, key=lambda pair: pair[0])
        if module != TELEMETRY_VOCABULARY
        for literal in literals
        if (module, literal) not in NOT_TELEMETRY_NAMES
    ]


def _source_spelled_names() -> list[str]:
    return _spelled_names(
        (found.path.relative_to(SOURCE).as_posix(), found.telemetry_literals)
        for found in _source_findings()
    )


def test_no_module_spells_a_span_name_or_attribute_key_as_a_literal() -> None:
    literals = _source_spelled_names()
    assert not literals, f"{'; '.join(literals)}; take them from orbit.tracing.names"


def test_a_telemetry_name_spelled_in_any_module_is_found(tmp_path: Path) -> None:
    (tmp_path / "tracing").mkdir()
    (tmp_path / "tracing" / "names.py").write_text('WORKSPACE_ID = "orbit.workspace.id"\n')
    (tmp_path / "agent" / "application").mkdir(parents=True)
    (tmp_path / "agent" / "application" / "batches.py").write_text(
        'attributes = {"orbit.workspace.id": workspace_id}\n'
    )
    (tmp_path / "agent" / "external").mkdir(parents=True)
    (tmp_path / "agent" / "external" / "sqlite_store.py").write_text('DATABASE = "orbit.db"\n')
    literals_by_module = [
        (path.relative_to(tmp_path).as_posix(), _telemetry_literals(path.read_text()))
        for path in tmp_path.rglob("*.py")
    ]
    assert _spelled_names(literals_by_module) == [
        "agent/application/batches.py: orbit.workspace.id"
    ]


OUTCOME_VALUES = frozenset({"accepted", "refused"})


def _outcome_literals(source: str) -> list[str]:
    return [
        operand.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Compare)
        for operand in (node.left, *node.comparators)
        if isinstance(operand, ast.Constant) and operand.value in OUTCOME_VALUES
    ]


def test_the_metrics_compare_command_outcomes_only_through_their_constants() -> None:
    literals = _outcome_literals((SOURCE / "telemetry/metrics.py").read_text())
    assert not literals, f"{', '.join(literals)}; compare with CommandOutcomeValue"


def test_an_outcome_compared_as_a_literal_is_found() -> None:
    source = (
        'accepted = attributes.get(KEY) == "accepted"\n'
        'refused = "refused" != attributes.get(KEY)\n'
        'pairs = (("refused", REVIEW_REFUSED),)\n'
        "kept = attributes.get(KEY) == CommandOutcomeValue.ACCEPTED\n"
    )
    assert _outcome_literals(source) == ["accepted", "refused"]


def test_telemetry_literals_are_found_however_they_are_written() -> None:
    source = (
        '"""Tracing ``orbit.task`` spans."""\n'
        'KEY = "orbit.task.id"\n'
        'span.set_attributes({"orbit.role": role, f"orbit.findings.{name}": count})\n'
        'meter.create_counter("orbit.tasks", unit="{task}")\n'
        'gauges.register("orbit.queue.depth", "{task}", "Waiting.", read)\n'
        'span.set_attributes({AttributeKey.TASK_ID: "orbit"})\n'
    )
    assert _telemetry_literals(source) == ["orbit.task.id", "orbit.role", "orbit.findings."]


def test_gen_ai_and_error_type_literals_are_found_but_not_instrument_names() -> None:
    source = (
        'attributes["gen_ai.request.model"] = model\n'
        'span.set_attributes({"error.type": "tool_error"})\n'
        'meter.create_histogram("gen_ai.client.token.usage", unit="{token}")\n'
    )
    assert _telemetry_literals(source) == ["gen_ai.request.model", "error.type"]


PLAIN_DOCSTRING_MODULES = (
    SOURCE / "agent" / "domain" / "batches.py",
    SOURCE / "agent" / "application" / "batches.py",
    SOURCE / "agent" / "application" / "batch_hub.py",
    SOURCE / "protocol" / "batches.py",
    SOURCE / "headless" / "batch_status.py",
    SOURCE / "headless" / "batch_progress.py",
    SOURCE / "headless" / "exchange_progress.py",
)
UNPLAIN_OPENING = re.compile(r"``|(What|Why|How|When|Where|Which|Who|That)\b")
GERUND_OPENING = re.compile(r"[A-Z][a-z]*[aeiouy][a-z]*ing\b")


def _unplain_docstrings(source: str) -> list[int]:
    documented = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    nodes = [node for node in ast.walk(ast.parse(source)) if isinstance(node, documented)]
    unplain = {
        statement.lineno
        for node in nodes
        for statement in node.body
        if UNPLAIN_OPENING.match(_string_text(statement))
    }
    return sorted(unplain | _gerund_docstrings(nodes))


def _gerund_docstrings(nodes: Sequence[ast.AST]) -> set[int]:
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    return {
        node.body[0].lineno
        for node in nodes
        if isinstance(node, functions) and GERUND_OPENING.match(_string_text(node.body[0]))
    }


def _string_text(statement: ast.stmt) -> str:
    value = statement.value if isinstance(statement, ast.Expr) else None
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else ""


def test_the_batch_modules_open_every_docstring_in_plain_english() -> None:
    unplain = [
        f"{path.name}:{line}"
        for path in PLAIN_DOCSTRING_MODULES
        for line in _unplain_docstrings(path.read_text())
    ]
    assert not unplain, (
        f'{", ".join(unplain)} open with a backticked name, a question word, "That" or a '
        'gerund; open with "The …", "Whether …" or an imperative'
    )


def test_unplain_docstrings_are_found_wherever_they_are() -> None:
    source = (
        '"""What this module holds."""\n'
        "LIMIT = 3\n"
        '"""How many there may be."""\n'
        "def mark(progress: int) -> int:\n"
        '    """``progress`` once marked."""\n'
        "class Kept:\n"
        '    """The kept things."""\n'
        "    def is_kept(self) -> bool:\n"
        '        """Whether it\'s kept, with ``self``."""\n'
        "        return True\n"
        "    def word(self) -> str:\n"
        '        """Why it\'s kept."""\n'
        '        return "Whatever"\n'
        "def started() -> str:\n"
        '    """That it started."""\n'
        "def attach() -> str:\n"
        '    """Attaching to it."""\n'
        "def bring() -> None:\n"
        '    """Bring it here, as a string."""\n'
    )
    assert _unplain_docstrings(source) == [1, 3, 5, 12, 15, 17]


def test_a_module_docstring_may_open_with_a_gerund() -> None:
    assert _unplain_docstrings('"""Handing results to the hub."""\n') == []


DOMAIN = SOURCE / "agent" / "domain"
INLINE_ARGUMENT_READ = re.compile(r"\barguments\.get\(")
INLINE_ARGUMENT_READS_ALLOWED = frozenset(
    {
        ("check_reuse.py", 'arguments.get("step")'),
        ("merge_pass.py", 'arguments.get("findings")'),
        ("merge_pass.py", 'arguments.get("severity")'),
        ("paging.py", 'arguments.get("page", 1)'),
        ("reports.py", 'arguments.get("id")'),
        ("reviews.py", 'arguments.get("kind")'),
        ("reviews.py", 'arguments.get("severity")'),
        ("shell_commands.py", "arguments.get(_SHELL_COMMAND_ARGUMENT)"),
        ("skills.py", 'arguments.get("skills")'),
    }
)


def _inline_argument_reads(source: str) -> list[str]:
    return [line for line in source.splitlines() if INLINE_ARGUMENT_READ.search(line)]


@cache
def _source_inline_argument_reads() -> tuple[tuple[str, str], ...]:
    return tuple(
        (path.relative_to(DOMAIN).as_posix(), line)
        for path in sorted(DOMAIN.rglob("*.py"))
        if path != DOMAIN / "tool_arguments.py"
        for line in _inline_argument_reads(path.read_text())
    )


def _is_allowed_argument_read(module: str, line: str) -> bool:
    return any(
        module == allowed and part in line for allowed, part in INLINE_ARGUMENT_READS_ALLOWED
    )


def test_no_domain_module_reads_a_tool_argument_inline_unless_allowed() -> None:
    reads = [
        f"{module}: {line.strip()}"
        for module, line in _source_inline_argument_reads()
        if not _is_allowed_argument_read(module, line)
    ]
    assert not reads, f"{'; '.join(reads)} read arguments inline; use tool_arguments' readers"


def test_every_inline_argument_read_allowed_is_still_written() -> None:
    reads = _source_inline_argument_reads()
    stale = [
        f"{module}: {part}"
        for module, part in sorted(INLINE_ARGUMENT_READS_ALLOWED)
        if not any(found == module and part in line for found, line in reads)
    ]
    assert not stale, f"{'; '.join(stale)} no longer read arguments inline; drop them"


def test_inline_argument_reads_are_found_however_they_are_written() -> None:
    source = (
        '    title = str(arguments.get("title", ""))\n'
        '    before = arguments.get("before")\n'
        '    return read_text(arguments, "title")\n'
        '    value = tool_arguments.get("x")\n'
    )
    assert _inline_argument_reads(source) == source.splitlines()[:2]


def test_an_inline_argument_read_is_allowed_only_in_its_own_module() -> None:
    line = '    given = arguments.get("id")'
    assert _is_allowed_argument_read("reports.py", line)
    assert not _is_allowed_argument_read("board.py", line)
    assert not _is_allowed_argument_read("reports.py", '    t = arguments.get("title")')


def _is_lambda_none(node: ast.Lambda) -> bool:
    match node.body:
        case ast.Constant(value=None):
            return True
    return False


LAMBDA_MARK = re.compile(r"\blambda\b")
NO_OP_SOURCES = ("src", "tests", "benchmarks")


def _no_op_source_files(root: Path) -> list[Path]:
    return [path for top in NO_OP_SOURCES for path in sorted((root / top).rglob("*.py"))]


def _lambda_none_callbacks_in(nodes: Iterable[ast.AST]) -> list[int]:
    lambdas = [node for node in nodes if isinstance(node, ast.Lambda)]
    return sorted({node.lineno for node in lambdas if _is_lambda_none(node)})


def test_the_no_op_and_parameter_contracts_parse_nothing_beyond_the_shared_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _python_findings()
    parsed = _record_parses(monkeypatch)
    test_no_callback_is_a_lambda_returning_none()
    test_no_module_keeps_its_own_copy_of_the_no_op_callback()
    test_no_function_in_src_or_tests_takes_more_than_five_parameters()
    assert parsed == []


def test_no_callback_is_a_lambda_returning_none() -> None:
    found = [
        f"{found.relative}:{line}"
        for found in _no_op_source_findings()
        for line in found.lambda_none_callbacks
    ]
    assert not found, (
        f"{', '.join(found)} write a lambda returning None; use orbit.execution.ignore_change, "
        "or a named function where None answers a lookup"
    )


def test_lambda_none_callbacks_are_found_however_they_are_written(tmp_path: Path) -> None:
    source = (
        "class Watcher:\n"
        "    moved: Callable[[], None] = lambda: None\n"
        "    def __init__(\n"
        "        self, owned: Callable[[], None] = lambda: None, *, seen: Callable[[], None] = (\n"
        "            lambda: None\n"
        "        ),\n"
        "    ) -> None:\n"
        "        self.recorded: Callable[[str], None] = lambda client: None\n"
        "        self.usage: Callable[[], int | None] = lambda: None\n"
        "        self.kept: Callable[[], None] = ignore_change\n"
        "        self.told: Callable[[], None] = lambda: print()\n"
        "        self.later: Callable[[], None]\n"
        "def plain(first: int, second: Callable[[], None] = ignore_change, *, k: int) -> None:\n"
        "    pass\n"
        "Connections(lambda: None, ignore_change)\n"
        "Pairs(1, then=lambda: None, other=lambda: 2)\n"
        "start(run if ready else lambda: None, lambda x: None)\n"
        "build(spec, lambda _: None)\n"
        "hooks = {'use': lambda: None, 'name': lambda: 'x'}\n"
        "parts = (telemetry, lambda role, why: None)\n"
        "kept = lambda *_: None\n"
    )
    path = tmp_path / "watcher.py"
    path.write_text(source)
    found = _find_no_op_findings(tmp_path, path)
    assert found.lambda_none_callbacks == (2, 4, 5, 8, 9, 15, 16, 17, 18, 19, 20, 21)


def test_a_module_without_the_lambda_mark_reports_no_lambda_callbacks(tmp_path: Path) -> None:
    path = tmp_path / "plain.py"
    path.write_text("def watch() -> None:\n    pass\n")
    assert _find_no_op_findings(tmp_path, path).lambda_none_callbacks == ()


def test_a_marked_module_reports_its_lambda_callback(tmp_path: Path) -> None:
    path = tmp_path / "kept.py"
    path.write_text("x = lambda: None\n")
    assert _find_no_op_findings(tmp_path, path).lambda_none_callbacks == (1,)


ALLOWED_NO_OP_COPIES = {
    ("src/orbit/execution/__init__.py", "ignore_change"): "the shared sync no-op itself",
    ("src/orbit/execution/__init__.py", "ignore_awaited"): "the shared async no-op itself",
    ("src/orbit/agent/application/desk.py", "_refuse_nothing"): (
        "a Callable[[str], str | None] whose None is the answer no refusal, not a no-op"
    ),
    ("tests/test_profiling.py", "backend_work"): (
        "the work a profile is read for by its own function name, not a callback"
    ),
}


def _is_empty_body(body: list[ast.stmt]) -> bool:
    match body:
        case (
            [ast.Pass()]
            | [ast.Expr(value=ast.Constant(value=builtins.Ellipsis))]
            | [ast.Return(value=None | ast.Constant(value=None))]
        ):
            return True
    return False


def _is_no_op(node: ast.stmt) -> bool:
    match node:
        case ast.FunctionDef(decorator_list=[], returns=ast.Constant(value=None), body=body):
            return _is_empty_body(body)
        case ast.AsyncFunctionDef(decorator_list=[], returns=ast.Constant(value=None), body=body):
            return _is_empty_body(body)
    return False


def _functions(node: ast.AST) -> Iterator[ast.FunctionDef | ast.AsyncFunctionDef]:
    for child in list_statement_children(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            yield child
        if not isinstance(child, ast.ClassDef):
            yield from _functions(child)


def _no_op_copies(source: str) -> list[tuple[str, int]]:
    return _no_op_copies_in(ast.parse(source))


def _no_op_copies_in(tree: ast.Module) -> list[tuple[str, int]]:
    return [(node.name, node.lineno) for node in _functions(tree) if _is_no_op(node)]


@dataclass(frozen=True)
class NoOpSourceFindings:
    relative: str
    lambda_none_callbacks: tuple[int, ...]
    no_op_copies: tuple[tuple[str, int], ...]


def _unallowed_in(found: NoOpSourceFindings) -> list[tuple[str, int]]:
    return [
        (name, line)
        for name, line in found.no_op_copies
        if (found.relative, name) not in ALLOWED_NO_OP_COPIES
    ]


def _no_op_findings_in(relative: Path, source: str, tree: ast.Module) -> NoOpSourceFindings:
    return NoOpSourceFindings(
        relative=relative.as_posix(),
        lambda_none_callbacks=(
            tuple(_lambda_none_callbacks_in(ast.walk(tree)))
            if _is_marked(source, LAMBDA_MARK)
            else ()
        ),
        no_op_copies=tuple(_no_op_copies_in(tree)),
    )


def _find_no_op_findings(root: Path, path: Path) -> NoOpSourceFindings:
    source = path.read_text()
    return _no_op_findings_in(path.relative_to(root), source, ast.parse(source))


def _no_op_source_findings() -> tuple[NoOpSourceFindings, ...]:
    return tuple(found.no_op for found in _python_findings())


def test_no_module_keeps_its_own_copy_of_the_no_op_callback() -> None:
    copies = [
        f"{found.relative}:{line} {name}"
        for found in _no_op_source_findings()
        for name, line in _unallowed_in(found)
    ]
    assert not copies, (
        f"{', '.join(copies)} define a function that does nothing; "
        "use orbit.execution.ignore_change or ignore_awaited"
    )


def test_no_op_copies_are_functions_with_empty_bodies_returning_none() -> None:
    source = (
        "def _noop(x: int) -> None: ...\n"
        "def _skip() -> None:\n"
        "    pass\n"
        "async def _awaited() -> None: ...\n"
        "def _found(x: int) -> int | None: ...\n"
        "def _told(x: int) -> None:\n"
        "    print(x)\n"
        "async def _heard(x: int) -> None:\n"
        "    await x\n"
        "@overload\n"
        "def _shaped(x: int) -> None: ...\n"
        "class Port(Protocol):\n"
        "    def step(self) -> None: ...\n"
        "    async def wait(self) -> None: ...\n"
        "async def nothing() -> None:\n"
        "    return None\n"
        "def bare() -> None:\n"
        "    return\n"
        "def _none(x: int) -> int | None:\n"
        "    return None\n"
        "async def test_halts() -> None:\n"
        "    async def nested() -> None:\n"
        "        pass\n"
        "    class Held:\n"
        "        def step(self) -> None: ...\n"
        "    await run(nested)\n"
    )
    assert _no_op_copies(source) == [
        ("_noop", 1),
        ("_skip", 2),
        ("_awaited", 4),
        ("nothing", 15),
        ("bare", 17),
        ("nested", 22),
    ]


def test_an_allowed_no_op_copy_is_reported_only_outside_its_own_module(tmp_path: Path) -> None:
    application = tmp_path / "src" / "orbit" / "agent" / "application"
    application.mkdir(parents=True)
    desk = application / "desk.py"
    lane = application / "lane.py"
    for path in (desk, lane):
        path.write_text("def _refuse_nothing(task_id: str) -> None: ...\n")
    assert _unallowed_in(_find_no_op_findings(tmp_path, desk)) == []
    assert _unallowed_in(_find_no_op_findings(tmp_path, lane)) == [("_refuse_nothing", 1)]


CLI = SOURCE / "cli"
CLI_ERRORS = CLI / "errors.py"
REFUSAL_STATUSES = (1, 2)


def _is_refusal_exit(node: ast.Raise) -> bool:
    match node:
        case ast.Raise(
            exc=ast.Call(
                func=ast.Attribute(value=ast.Name(id="typer"), attr="Exit") | ast.Name(id="Exit"),
                args=[ast.Constant(value=int() as status), *_],
            )
        ):
            return status in REFUSAL_STATUSES
        case _:
            return False


def _hand_written_refusals(source: str) -> list[int]:
    return _hand_written_refusals_in(_walk_source(source))


def _hand_written_refusals_in(nodes: Iterable[ast.AST]) -> list[int]:
    raises = [node for node in nodes if isinstance(node, ast.Raise)]
    return sorted(node.lineno for node in raises if _is_refusal_exit(node))


@dataclass(frozen=True)
class SourceFindings:
    path: Path
    literal_span_attribute_keys: tuple[int, ...]
    ellipsis_marks: tuple[int, ...]
    private_imports: tuple[tuple[str, str], ...]
    function_names: frozenset[str]
    telemetry_literals: tuple[str, ...]
    hand_written_refusals: tuple[int, ...]


def _source_findings_in(source: Path, path: Path, tree: ast.Module) -> SourceFindings:
    nodes = tuple(ast.walk(tree))
    return SourceFindings(
        path=path,
        literal_span_attribute_keys=tuple(_literal_span_attribute_keys_in(nodes)),
        ellipsis_marks=tuple(_ellipsis_marks_in(nodes)),
        private_imports=tuple(_private_imports_in(nodes)),
        function_names=frozenset(_module_function_names_in(tree, _module_name(source, path))),
        telemetry_literals=tuple(_telemetry_literals_in(nodes)),
        hand_written_refusals=tuple(_hand_written_refusals_in(nodes)),
    )


PARAMETER_SOURCES = ("src", "tests")


@dataclass(frozen=True)
class PythonFindings:
    no_op: NoOpSourceFindings
    source: SourceFindings | None
    parameter_offenders: tuple[str, ...]


def _find_python_findings(root: Path, path: Path) -> PythonFindings:
    text = path.read_text()
    tree = ast.parse(text, filename=str(path))
    relative = path.relative_to(root)
    source = root / "src" / "orbit"
    return PythonFindings(
        no_op=_no_op_findings_in(relative, text, tree),
        source=_source_findings_in(source, path, tree) if path.is_relative_to(source) else None,
        parameter_offenders=(
            list_offenders(relative, text, tree) if relative.parts[0] in PARAMETER_SOURCES else ()
        ),
    )


def _find_python_tree_findings(root: Path) -> tuple[PythonFindings, ...]:
    return tuple(_find_python_findings(root, path) for path in _no_op_source_files(root))


@cache
def _python_findings() -> tuple[PythonFindings, ...]:
    return _find_python_tree_findings(ROOT)


def _source_findings() -> tuple[SourceFindings, ...]:
    return tuple(found.source for found in _python_findings() if found.source is not None)


def _is_read_only(value: object) -> bool:
    if isinstance(value, tuple | frozenset):
        return all(_is_read_only(item) for item in value)
    if is_dataclass(value):
        return all(_is_read_only(getattr(value, field.name)) for field in fields(value))
    return isinstance(value, str | int | Path | None)


def test_the_shared_python_pass_holds_only_read_only_values() -> None:
    found = _python_findings()
    assert _is_read_only(found)
    with pytest.raises(FrozenInstanceError):
        found[0].parameter_offenders = ()  # type: ignore[misc]


def test_a_list_in_a_finding_is_not_read_only() -> None:
    no_op = NoOpSourceFindings(relative="m.py", lambda_none_callbacks=(), no_op_copies=())
    assert _is_read_only(PythonFindings(no_op=no_op, source=None, parameter_offenders=()))
    assert not _is_read_only(replace(no_op, lambda_none_callbacks=[1]))  # type: ignore[arg-type]


def _write_python_pass_files(root: Path) -> list[Path]:
    files = [
        root / "src" / "orbit" / "cli" / "errors.py",
        root / "src" / "orbit" / "wording.py",
        root / "tests" / "module.py",
        root / "benchmarks" / "module.py",
    ]
    for path in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("def run(a, b, c, d, e, f) -> None: ...\n")
    (root / "web").mkdir()
    (root / "web" / "skipped.py").write_text("y = 1\n")
    return files


def test_the_python_pass_parses_each_file_of_its_trees_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = _write_python_pass_files(tmp_path)
    parsed = _record_parses(monkeypatch)
    found = _find_python_tree_findings(tmp_path)
    assert sorted(parsed) == sorted(str(path) for path in files)
    assert [each.no_op.relative for each in found] == [
        "src/orbit/cli/errors.py",
        "src/orbit/wording.py",
        "tests/module.py",
        "benchmarks/module.py",
    ]
    assert [each.source.path if each.source else None for each in found] == [*files[:2], None, None]
    assert [len(each.parameter_offenders) for each in found] == [1, 1, 1, 0]


def test_no_function_in_src_or_tests_takes_more_than_five_parameters() -> None:
    offenders = [offender for found in _python_findings() for offender in found.parameter_offenders]
    assert not offenders, "Past five parameters:\n" + "\n".join(offenders)


def test_no_cli_module_but_its_errors_exits_1_or_2_by_hand() -> None:
    refusals = [
        f"{found.path.relative_to(SOURCE)}:{line}"
        for found in _source_findings()
        if found.path.is_relative_to(CLI) and found.path != CLI_ERRORS
        for line in found.hand_written_refusals
    ]
    assert not refusals, (
        f"{', '.join(refusals)} exit with status 1 or 2 by hand; "
        "use orbit.cli.errors' fail or refuse"
    )


def test_hand_written_refusals_are_found_however_they_are_written() -> None:
    source = (
        "def check() -> None:\n"
        "    raise typer.Exit(2)\n"
        "    raise typer.Exit(1) from None\n"
        "    raise Exit(2)\n"
        "    raise typer.Exit(0)\n"
        "    raise typer.Exit(INTERRUPTED_EXIT) from None\n"
        "    raise typer.Exit(exit_code(outcome))\n"
        "    raise typer.Exit()\n"
        "    print('raise typer.Exit(2)')\n"
    )
    assert _hand_written_refusals(source) == [2, 3, 4]


CAP_SUFFIX = re.compile(r"^_?[A-Z][A-Z0-9_]*_(?:LIMIT|LENGTH|CAP)$")
CAP_SUFFIX_MARK = re.compile(r"_(?:LIMIT|LENGTH|CAP)\b")
NON_CAP_NAMES = frozenset(
    {"SHORT_COMMIT_LENGTH", "DIGEST_LENGTH", "HASH_LENGTH", "NETWORK_PREFIX_LENGTH"}
)


def _is_integer_expression(node: ast.expr) -> bool:
    match node:
        case ast.Constant(value=value):
            return type(value) is int
        case ast.BinOp(left=left, right=right):
            return _is_integer_expression(left) and _is_integer_expression(right)
        case ast.UnaryOp(operand=operand):
            return _is_integer_expression(operand)
        case _:
            return False


def _is_old_style_cap(name: str, value: ast.expr | None) -> bool:
    return (
        CAP_SUFFIX.match(name) is not None
        and name not in NON_CAP_NAMES
        and value is not None
        and _is_integer_expression(value)
    )


def _old_style_caps(source: str) -> list[str]:
    return [
        name
        for statement in _parse_marked(source, CAP_SUFFIX_MARK).body
        for name, value in _assigned_values(statement)
        if _is_old_style_cap(name, value)
    ]


def test_no_source_module_names_a_cap_by_limit_length_or_cap() -> None:
    caps = [
        f"{path.relative_to(ROOT)}:{name}"
        for path in sorted(SOURCE.rglob("*.py"))
        for name in _old_style_caps(path.read_text())
    ]
    assert not caps, (
        f"{', '.join(caps)} name a cap by its kind; call it MAX_<thing>_<unit>, such as "
        "MAX_REPORT_BODY_BYTES, or MAX_<things> for a count"
    )


def test_old_style_caps_are_found_however_they_are_written() -> None:
    source = (
        "FOO_LIMIT = 10\n"
        "BAR_LENGTH: int = 4 * 1024\n"
        "BAZ_CAP = -1\n"
        "A_LIMIT = B_LIMIT = 2\n"
        "_PRIVATE_LIMIT = 5\n"
    )
    assert _old_style_caps(source) == [
        "FOO_LIMIT",
        "BAR_LENGTH",
        "BAZ_CAP",
        "A_LIMIT",
        "B_LIMIT",
        "_PRIVATE_LIMIT",
    ]


def test_non_caps_named_like_caps_are_not_reported() -> None:
    source = (
        "SHORT_COMMIT_LENGTH = 7\n"
        "PAUSED_FOR_USAGE_LIMIT = 'usage_limit'\n"
        "FLAG_CAP = True\n"
        "_LIMIT = re.compile('x')\n"
        "SIZE_LIMIT = compute()\n"
        "MAX_THING_BYTES = 10\n"
        "def f():\n"
        "    LOCAL_LIMIT = 3\n"
    )
    assert _old_style_caps(source) == []


def test_bare_cap_annotations_are_not_reported() -> None:
    assert _old_style_caps("FOO_LIMIT: int\n") == []
