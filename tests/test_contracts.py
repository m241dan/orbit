import ast
import io
import os
import pkgutil
import re
import tokenize
import tomllib
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path
from typing import Any, Literal, TypeIs

import pytest

import orbit

TESTS = Path(__file__).parent
PYPROJECT = TESTS.parent / "pyproject.toml"
TRACING_CONTRACT = "Tracing imports no orbit package but the shared wording"
EXECUTION_CONTRACT = "Execution imports no orbit package"
WORDING_CONTRACT = "Shared wording imports no orbit package"


def _contract(name: str) -> dict[str, Any]:
    """The import-linter contract called ``name`` in pyproject.toml."""
    config = tomllib.loads(PYPROJECT.read_text())
    contracts: list[dict[str, Any]] = config["tool"]["importlinter"]["contracts"]
    return next(contract for contract in contracts if contract["name"] == name)


def _forbids(patterns: list[str], module: str) -> bool:
    """Whether one of import-linter's ``patterns`` names ``module``: ``*`` stands for one part
    of a module's name and ``**`` for one or more."""
    return any(re.fullmatch(_pattern_regex(pattern), module) for pattern in patterns)


def _pattern_regex(pattern: str) -> str:
    """A regular expression for the module names that the import-linter ``pattern`` names."""
    parts = (
        {"*": r"[^.]+", "**": r"[^.]+(\.[^.]+)*"}.get(part, re.escape(part))
        for part in pattern.split(".")
    )
    return r"\.".join(parts)


def test_contract_patterns_name_modules_as_import_linter_does() -> None:
    assert not _forbids(["textual", "orbit.tui.app"], "orbit.tui.sessions")
    assert _forbids(["orbit.tui.sessions"], "orbit.tui.sessions")
    assert _forbids(["orbit.tui.*"], "orbit.tui.sessions")
    assert not _forbids(["orbit.tui.*"], "orbit.tui.a.b")
    assert _forbids(["orbit.tui.**"], "orbit.tui.a.b")


def _imported(node: ast.AST) -> list[str]:
    """What ``node`` imports, as dotted names, if it's an import."""
    if isinstance(node, ast.ImportFrom):
        return [f"{node.module}.{alias.name}" for alias in node.names]
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    return []


def _test_module_imports(source: str) -> list[str]:
    """What the Python ``source`` imports from test modules, as dotted names."""
    imported = [name for node in ast.walk(ast.parse(source)) for name in _imported(node)]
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


BACKEND_DOOR = "orbit.agent.api"


def _backend_door_imports(source: str) -> list[str]:
    """What the Python ``source`` imports through the CLI's door into the backend."""
    imported = [name for node in ast.walk(ast.parse(source)) for name in _imported(node)]
    return [
        name for name in imported if name == BACKEND_DOOR or name.startswith(f"{BACKEND_DOOR}.")
    ]


def test_no_test_module_imports_the_backend_door() -> None:
    importing = [
        str(path.relative_to(TESTS))
        for path in sorted(TESTS.rglob("*.py"))
        if _backend_door_imports(path.read_text())
    ]
    assert not importing, (
        f"{', '.join(importing)} import {BACKEND_DOOR}, the CLI's door into the backend; "
        "import each name from the module that defines it"
    )


def test_imports_of_the_backend_door_are_found_however_they_are_written() -> None:
    source = (
        "import orbit.agent.api\n"
        "from orbit.agent import api, domain\n"
        "from orbit.agent.api import ControlPlane\n"
        "from orbit.agent.application.control_plane import ControlPlane\n"
        "import orbit.agent.apis\n"
    )
    assert _backend_door_imports(source) == [
        "orbit.agent.api",
        "orbit.agent.api",
        "orbit.agent.api.ControlPlane",
    ]


FIXED_WAITS = ("pause_for", "block_for")
"""The helpers of ``tests/waiting.py`` a test sleeps through for a set while, saying why in
their ``why``."""


def _sleep_seconds(call: ast.Call) -> object:
    """What ``call`` passes ``asyncio.sleep`` or ``time.sleep`` as its seconds, if it calls one
    of them with a literal."""
    match call:
        case ast.Call(
            func=ast.Attribute(value=ast.Name(id="asyncio" | "time"), attr="sleep"),
            args=[ast.Constant(value=seconds), *_],
        ):
            return seconds
    return None


def _is_positive_number(value: object) -> bool:
    """Whether ``value`` is a number, but not a bool, above zero."""
    return isinstance(value, int | float) and not isinstance(value, bool) and value > 0


def _called_name(call: ast.Call) -> str | None:
    """The bare name ``call`` calls, if it calls one."""
    match call.func:
        case ast.Name(id=name):
            return name
    return None


def _has_reason(call: ast.Call) -> bool:
    """Whether ``call`` passes its ``why`` a non-empty string literal."""
    return any(
        keyword.arg == "why"
        and isinstance(keyword.value, ast.Constant)
        and isinstance(keyword.value.value, str)
        and keyword.value.value != ""
        for keyword in call.keywords
    )


def _is_unexplained_fixed_sleep(call: ast.Call) -> bool:
    """Whether ``call`` sleeps for a literal positive while without a helper that says why, or
    calls such a helper without a reason."""
    if _called_name(call) in FIXED_WAITS:
        return not _has_reason(call)
    return _is_positive_number(_sleep_seconds(call))


def _unexplained_fixed_sleeps(source: str) -> list[int]:
    """The lines of the Python ``source`` that sleep for a positive number of seconds written
    out as a literal, or through ``pause_for`` or ``block_for`` without a literal reason."""
    calls = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)]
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


WEB = TESTS.parent / "web"
WEB_SOURCES = ("src", "bench")
"""The web app's directories whose functions are held to verb names; its browser tests'
helpers, in ``e2e/`` and ``e2e-stack/``, stay out."""
WEB_SUFFIXES = (".ts", ".tsx", ".js", ".mjs")
WEB_OUTPUT = frozenset(
    {"node_modules", "coverage", "dist", ".e2e-dist", "test-results", "playwright-report"}
)
"""The web app's directories of packages, builds and reports, which no one writes by hand."""
WEB_NAMES_KEPT: Mapping[str, str] = {}
"""The web functions whose noun or past-tense names stay, each keyed by its file, relative to
the web app, and name, as ``src/protocol/payload.ts:payloadOf``, with why the name stays."""
NOUN_NAME = re.compile(
    r"(?:\bfunction\s+|\bconst\s+)(\w+(?:Of|After|Started|Finished|Exited))"
    r"(?:\s*[<(]|\s*=\s*(?:async\s*)?[(<])"
)


def _noun_name_keys(source: str, path: str) -> list[tuple[int, str]]:
    """The lines and keys, as ``path:name``, of the functions the TypeScript or JavaScript
    ``source`` at ``path``, relative to the web app, declares named as a noun (``…Of``) or an
    event in the past tense (``…After``, ``…Started``)."""
    return [
        (number, f"{path}:{match[1]}")
        for number, line in enumerate(source.splitlines(), start=1)
        if (match := NOUN_NAME.search(line))
    ]


def _unexplained_noun_names(source: str, path: str, kept: Collection[str]) -> list[int]:
    """The lines of the web ``source`` at ``path`` that declare a function named as a noun or a
    past event whose key the ``kept`` names don't list."""
    return [number for number, key in _noun_name_keys(source, path) if key not in kept]


def _web_files(directory: Path) -> Iterator[Path]:
    """The files under ``directory``, at any depth, outside the web app's output directories,
    which are never entered."""
    for entry in directory.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            yield from () if entry.name in WEB_OUTPUT else _web_files(entry)
        else:
            yield entry


def _web_sources(root: Path = WEB) -> list[Path]:
    """The source files of the web app at ``root`` whose functions are held to verb names."""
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


def _web_noun_name_keys() -> list[tuple[int, str]]:
    """The lines and keys of the functions under the web app's checked directories named as a
    noun or a past event."""
    return [
        found
        for path in _web_sources()
        for found in _noun_name_keys(path.read_text(), path.relative_to(WEB).as_posix())
    ]


def test_no_web_function_is_named_as_a_noun_or_a_past_event_unless_kept() -> None:
    named = [
        f"{key} (line {number})"
        for number, key in _web_noun_name_keys()
        if key not in WEB_NAMES_KEPT
    ]
    assert not named, (
        f"{', '.join(named)} name a function as a noun or a past event; name it with a verb "
        "saying what it returns or does, or list it in WEB_NAMES_KEPT with why its name stays"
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
    assert _unexplained_noun_names(source, "src/a.ts", set()) == [1, 2, 3, 4, 5, 6, 7, 13]


def test_a_web_noun_name_kept_passes_only_in_its_own_file() -> None:
    source = "function payloadOf(object: object) {\n"
    kept = {"src/a.ts:payloadOf"}
    assert _unexplained_noun_names(source, "src/a.ts", kept) == []
    assert _unexplained_noun_names(source, "src/b.ts", kept) == [1]


ROOT = TESTS.parent
PYTHON_SOURCES = ("src", "tests", "benchmarks", "scripts")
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
"""How a Python comment a tool reads begins, after its ``#``."""
PYTHON_ENCODING = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")


def _is_python_directive(comment: tokenize.TokenInfo) -> bool:
    """Whether ``comment`` is a shebang, an encoding line or a directive a tool reads."""
    line = comment.start[0]
    return (
        (line == 1 and comment.string.startswith("#!"))
        or (line <= 2 and PYTHON_ENCODING.match(comment.string) is not None)
        or comment.string[1:].strip().startswith(PYTHON_DIRECTIVES)
    )


def _python_comments(source: str) -> list[int]:
    """The lines of the Python ``source`` that carry a comment other than a tool's directive."""
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return [
        token.start[0]
        for token in tokens
        if token.type == tokenize.COMMENT and not _is_python_directive(token)
    ]


def _python_sources() -> list[Path]:
    """The Python files held to carry no comments."""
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
"""How a web comment a tool reads begins, after its ``//`` or ``/*``."""
TRIPLE_SLASH_REFERENCE = "/ <reference "
JSX_SUFFIXES = frozenset({".tsx", ".jsx"})
"""The suffixes of the web sources whose expressions may hold JSX."""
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
"""The tokens of TypeScript and JavaScript the comment scanner tells apart."""
TEMPLATE_PART = re.compile(r"(?:\\.|[^`\\$]|\$(?!\{))*(?:`|\$\{|\Z)", re.DOTALL)
"""A template literal's text up to its closing backtick or its next ``${``."""
JSX_TEXT = re.compile(r"[^<{]*")
"""A JSX element's text up to its next tag or ``{``."""
JSX_TAG_START = re.compile(r"[A-Za-z_$>]")
"""What follows the ``<`` of a JSX tag: its name, or the ``>`` of a fragment."""
GENERIC_START = re.compile(r"[A-Za-z_$][\w$]*\s*(?:,|extends\b)")
"""What follows the ``<`` of a generic's type parameters rather than a JSX tag: a name and
then a ``,`` or an ``extends``."""
ARROW_GENERIC_START = re.compile(r"[A-Za-z_$][\w$]*\s*>\s*(?=\()")
"""What follows the ``<`` of a generic's type parameters or of a JSX tag whose text opens with
a ``(``: a name and a ``>``, up to the ``(``."""
ARROW_PARAMETERS_END = re.compile(r"\s*(?:=>|:)")
"""What follows the ``)`` of an arrow function's parameters: its ``=>`` or its return type's
``:``."""
PAREN_STEPS = {"(": 1, ")": -1}
"""How each parenthesis changes the depth of the parentheses open."""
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
"""The keywords after which a ``/`` opens a regular expression rather than divides."""
STYLE_TOKEN = re.compile(
    r"""(?P<block>/\*.*?(?:\*/|\Z))|'(?:\\.|[^'\\\n])*'?|"(?:\\.|[^"\\\n])*"?|[^/'"]+|.""",
    re.DOTALL,
)
"""The tokens of CSS the comment scanner tells apart: comments, strings and the rest."""

type ScriptDialect = Literal["script", "jsx"]
type FrameKind = Literal["template", "children", "opening", "closing", "element"]


@dataclass(frozen=True)
class ScriptFrame:
    """What the comment scanner stands inside, in ``kind``: a template literal's ``${``, a JSX
    element's ``{`` child, a JSX opening or closing tag, or a JSX element's text; with the
    plain braces open within it in ``depth``."""

    kind: FrameKind
    depth: int = 0


@dataclass(frozen=True)
class ScriptCursor:
    """Where the comment scanner stands in a script: its ``position``, the frames it is inside,
    innermost last, in ``frames``, and whether a ``/`` there opens a regular expression in
    ``slash_opens_regex``."""

    position: int
    frames: tuple[ScriptFrame, ...] = ()
    slash_opens_regex: bool = True


def _continue_template(source: str, position: int, frames: tuple[ScriptFrame, ...]) -> ScriptCursor:
    """Where the scanner stands after a template literal's text from ``position``: past its
    closing backtick, or inside its next ``${``."""
    part = TEMPLATE_PART.match(source, position)
    assert part is not None
    opens_expression = part.group().endswith("${")
    return ScriptCursor(
        part.end(),
        (*frames, ScriptFrame("template")) if opens_expression else frames,
        slash_opens_regex=opens_expression,
    )


def _continue_text(source: str, position: int, frames: tuple[ScriptFrame, ...]) -> ScriptCursor:
    """Where the scanner stands after a JSX element's text from ``position``: at its next tag
    or ``{``."""
    text = JSX_TEXT.match(source, position)
    assert text is not None
    return ScriptCursor(text.end(), frames)


def _leave_tag(source: str, position: int, frames: tuple[ScriptFrame, ...]) -> ScriptCursor:
    """Where the scanner stands after a closing or self-closing JSX tag ending at ``position``:
    in its parent element's text, or past a whole JSX expression."""
    match frames:
        case (*_, ScriptFrame("element")):
            return _continue_text(source, position, frames)
    return ScriptCursor(position, frames, slash_opens_regex=False)


def _close_brace(source: str, cursor: ScriptCursor, end: int) -> ScriptCursor:
    """Where the scanner stands after a ``}`` ending at ``end``: back in a template's text when
    it closes a ``${``, or in a JSX element's text when it closes a child."""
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
    """Where the scanner stands after a ``{`` ending at ``end``: inside a JSX child when it
    opens one in an element's text."""
    match cursor.frames:
        case (*_, ScriptFrame("element")):
            return ScriptCursor(end, (*cursor.frames, ScriptFrame("children")))
        case (*outer, ScriptFrame(kind, depth)):
            return ScriptCursor(end, (*outer, ScriptFrame(kind, depth + 1)))
    return ScriptCursor(end)


def _ends_arrow_parameters(source: str, position: int) -> bool:
    """Whether the parentheses opening at ``position`` close before an arrow's ``=>`` or a
    return type's ``:``."""
    depths = accumulate(PAREN_STEPS.get(char, 0) for char in source[position:])
    closing = next((index for index, depth in enumerate(depths) if depth == 0), None)
    return (
        closing is not None
        and ARROW_PARAMETERS_END.match(source, position + closing + 1) is not None
    )


def _opens_generic(source: str, position: int) -> bool:
    """Whether what follows a ``<`` at ``position`` is a generic's type parameters."""
    arrow = ARROW_GENERIC_START.match(source, position)
    return GENERIC_START.match(source, position) is not None or (
        arrow is not None and _ends_arrow_parameters(source, arrow.end())
    )


def _opens_jsx_tag(source: str, cursor: ScriptCursor, position: int) -> bool:
    """Whether what follows a ``<`` at ``position`` is a JSX tag's name or a fragment's ``>``,
    not a generic's type parameters, which never stand in an element's text."""
    in_text = bool(cursor.frames) and cursor.frames[-1].kind == "element"
    return JSX_TAG_START.match(source, position) is not None and (
        in_text or not _opens_generic(source, position)
    )


def _open_tag(source: str, cursor: ScriptCursor, end: int) -> ScriptCursor:
    """Where the scanner stands after a ``<`` ending at ``end``: inside the JSX tag it opens,
    past the ``/`` of a closing tag, or past a comparison or a type's bracket."""
    match cursor.frames:
        case (*outer, ScriptFrame("element")) if source.startswith("/", end):
            return ScriptCursor(end + 1, (*outer, ScriptFrame("closing")), slash_opens_regex=False)
    if cursor.slash_opens_regex and _opens_jsx_tag(source, cursor, end):
        return ScriptCursor(end, (*cursor.frames, ScriptFrame("opening")), slash_opens_regex=False)
    return ScriptCursor(end, cursor.frames)


def _close_tag(source: str, cursor: ScriptCursor, end: int) -> ScriptCursor:
    """Where the scanner stands after a ``>`` ending at ``end``: in the text of the JSX element
    whose opening tag it ends, past a closing or self-closing tag, or past a comparison."""
    match cursor.frames:
        case (*outer, ScriptFrame("opening", 0)) if source[end - 2] != "/":
            return _continue_text(source, end, (*outer, ScriptFrame("element")))
        case (*outer, ScriptFrame("opening" | "closing", 0)):
            return _leave_tag(source, end, tuple(outer))
    return ScriptCursor(end, cursor.frames)


def _read_angle(
    source: str, cursor: ScriptCursor, token: re.Match[str], dialect: ScriptDialect
) -> ScriptCursor:
    """Where the scanner stands after the ``<`` or ``>`` ``token``, read as a JSX tag's bracket
    in the ``jsx`` dialect."""
    if dialect == "script":
        return ScriptCursor(token.end(), cursor.frames)
    if token.group() == "<":
        return _open_tag(source, cursor, token.end())
    return _close_tag(source, cursor, token.end())


def _read_slash(source: str, cursor: ScriptCursor, end: int) -> ScriptCursor:
    """Where the scanner stands after a ``/``: past a whole regular expression when one opens
    there, or past the division sign."""
    regex = REGEX_LITERAL.match(source, cursor.position) if cursor.slash_opens_regex else None
    if regex is not None:
        return ScriptCursor(regex.end(), cursor.frames, slash_opens_regex=False)
    return ScriptCursor(end, cursor.frames)


def _advance(
    source: str, cursor: ScriptCursor, token: re.Match[str], dialect: ScriptDialect
) -> ScriptCursor:
    """Where the scanner stands after ``token``, read at ``cursor`` in ``dialect``."""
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
    """Whether a ``/`` after ``token`` opens a regular expression."""
    match token.lastgroup:
        case "block" | "line" | "space":
            return cursor.slash_opens_regex
        case "word":
            return token.group() in WORDS_BEFORE_EXPRESSION
        case "other":
            return True
    return False


def _script_comments(source: str, dialect: ScriptDialect) -> Iterator[re.Match[str]]:
    """The comments of the TypeScript or JavaScript ``source``, past any shebang, with its
    strings, template literals, regular expressions and, in the ``jsx`` dialect, JSX text
    skipped."""
    cursor = ScriptCursor(source.find("\n") + 1 if source.startswith("#!") else 0)
    while cursor.position < len(source):
        token = SCRIPT_TOKEN.match(source, cursor.position)
        assert token is not None
        if token.lastgroup in ("block", "line"):
            yield token
        cursor = _advance(source, cursor, token, dialect)


def _style_comments(source: str) -> Iterator[re.Match[str]]:
    """The comments of the CSS ``source``, with its strings skipped."""
    return (token for token in STYLE_TOKEN.finditer(source) if token.group("block"))


def _is_web_directive(comment: str) -> bool:
    """Whether ``comment`` is a documentation block or a directive a tool reads."""
    if comment.startswith("/*"):
        return (comment.startswith("/**") and comment != "/**/") or _is_tool_directive(comment)
    return comment[2:].startswith(TRIPLE_SLASH_REFERENCE) or _is_tool_directive(comment)


def _is_tool_directive(comment: str) -> bool:
    """Whether ``comment``'s text, past its ``//`` or ``/*``, begins as a tool's directive."""
    return comment[2:].strip().startswith(WEB_DIRECTIVES)


def _web_comments(source: str, suffix: str) -> list[int]:
    """The lines of the web ``source``, written in the language of ``suffix``, that open a
    comment other than a documentation block or a tool's directive."""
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
    """The hand-written TypeScript, JavaScript and CSS files of the web app at ``root``."""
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

    monkeypatch.setattr(os, "scandir", record_scandir)
    monkeypatch.setattr(os, "listdir", record_listdir)
    assert _web_scanned_sources(tmp_path) == [tmp_path / "src" / "a.ts"]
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
    missing = [module for module in others if not _forbids(forbidden, module)]
    assert not missing, f"{TRACING_CONTRACT!r} doesn't forbid {', '.join(missing)}"


def test_neither_the_domain_nor_the_protocol_may_import_tracing() -> None:
    contract = _contract("Neither the domain nor the protocol traces")
    assert contract["type"] == "forbidden"
    assert set(contract["source_modules"]) == {"orbit.agent.domain", "orbit.protocol"}
    assert _forbids(contract["forbidden_modules"], "orbit.tracing")


def test_only_external_adapters_and_the_cli_may_import_the_runner() -> None:
    contract = _contract("Only external adapters and the CLI use the runner")
    assert contract["type"] == "forbidden"
    runner = ("gateway_wire", "runner_wire", "runner_server", "runner_client", "podman_runner")
    assert set(contract["forbidden_modules"]) == {f"orbit.agent.external.{name}" for name in runner}
    sources = set(contract["source_modules"])
    assert {"orbit.agent.application", "orbit.agent.domain", "orbit.web"} <= sources
    assert not sources & {"orbit.agent", "orbit.agent.external", "orbit.cli"}


def _top_level() -> set[str]:
    """Orbit's top-level packages and modules, but the ``python -m orbit`` shim."""
    modules = pkgutil.iter_modules(orbit.__path__, prefix="orbit.")
    return {module.name for module in modules} - {"orbit.__main__"}


def test_execution_imports_no_orbit_package() -> None:
    contract = _contract(EXECUTION_CONTRACT)
    assert contract["source_modules"] == ["orbit.execution"]
    others = sorted(_top_level() - {"orbit.execution"})
    missing = [module for module in others if not _forbids(contract["forbidden_modules"], module)]
    assert not missing, f"{EXECUTION_CONTRACT!r} doesn't forbid {', '.join(missing)}"


def test_shared_wording_imports_no_orbit_package() -> None:
    contract = _contract(WORDING_CONTRACT)
    assert contract["source_modules"] == ["orbit.wording"]
    others = sorted(_top_level() - {"orbit.wording"})
    missing = [module for module in others if not _forbids(contract["forbidden_modules"], module)]
    assert not missing, f"{WORDING_CONTRACT!r} doesn't forbid {', '.join(missing)}"


SOURCE = Path(orbit.__file__).parent
HAND_WRITTEN_JOIN = re.compile(
    r"""['"], ['"]\.join\(.*\} (and|or) \{"""
    r"""|['"] (and|or) ['"]\.join\("""
)
"""A line that joins words as "a, b and c" or "a, b or c", or as "a and b and c", by hand,
rather than with orbit.wording."""


def _hand_written_joins(source: str) -> list[int]:
    """The lines of ``source`` that join words as "a, b and c" or "a, b or c", or as "a and b
    and c", by hand."""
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


HAND_WRITTEN_PLURAL = re.compile(r"""['"]\)? if [^=]*== 1 else f?(['"]|\()""")
"""A line that picks between wordings by whether a count is one, as ``"x" if n == 1 else
"xs"``."""
INFLECTING_PLURALS = frozenset(
    {
        ("agent/domain/activity.py", 'verb = "is" if len(roles) == 1 else "are"'),
        ("agent/domain/activity.py", "{'it' if len(roles) == 1 else 'them'}"),
        ("agent/domain/autopilot.py", 'drafts = "draft wasn\'t" if count == 1'),
        ("agent/domain/autopilot.py", 'they, s = ("it", "s") if count == 1'),
        ("agent/domain/catalog.py", 'noun, verb = ("role", "is") if len(names) == 1'),
        ("agent/domain/merge_pass.py", 'have = "has" if len(left) == 1 else "have"'),
        ("agent/domain/sessions.py", 'frontends = "1 other frontend views" if viewers == 1'),
        ("agent/domain/skills.py", 'verb = "applies" if len(mapping.use) == 1 else "apply"'),
        ("agent/domain/streams.py", 'listing = "the stream is" if len(STREAMS) == 1'),
        ("agent/domain/triggers.py", 'return "every commit" if every == 1'),
        ("agent/domain/workspaces.py", 'return "the workspace served is" if len(served) == 1'),
        ("wording.py", 'verb = "hasn\'t" if len(sets) == 1 else "haven\'t"'),
    }
)
"""The wordings picked by whether a count is one that also inflect a verb or pronoun, or drop
the count, and so can't be orbit.wording's noun or counted: each a module and part of its
line."""


def _hand_written_plurals(source: str) -> list[str]:
    """The lines of ``source`` that pick between wordings by whether a count is one."""
    return [line for line in source.splitlines() if HAND_WRITTEN_PLURAL.search(line)]


def _is_allowed_plural(module: str, line: str) -> bool:
    """Whether ``line`` of ``module`` is one of the inflecting plurals allowed."""
    return any(module == allowed and part in line for allowed, part in INFLECTING_PLURALS)


def _source_plurals() -> list[tuple[str, str]]:
    """Each module of orbit's source and each of its lines that picks between wordings by
    whether a count is one."""
    return [
        (path.relative_to(SOURCE).as_posix(), line)
        for path in sorted(SOURCE.rglob("*.py"))
        for line in _hand_written_plurals(path.read_text())
    ]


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
    line = '    verb = "is" if len(roles) == 1 else "are"'
    assert _is_allowed_plural("agent/domain/activity.py", line)
    assert not _is_allowed_plural("agent/domain/board.py", line)


UNIT_SUFFIXED = re.compile(r"[A-Z0-9_]+_(SECONDS|MS)")
"""A constant's name carrying a unit of time, as ``POLL_SECONDS`` or ``WAIT_MS``."""
UNIT_SUFFIXED_ALLOWED: frozenset[tuple[str, str]] = frozenset()
"""The unit-suffixed constants that are plain numbers crossing a boundary, such as a config key
or an environment variable another program reads: each a module and the constant's name."""


def _assigned_names(statement: ast.stmt) -> list[str]:
    """The plain names ``statement`` assigns to, if it's an assignment."""
    match statement:
        case ast.Assign(targets=targets):
            return [target.id for target in targets if isinstance(target, ast.Name)]
        case ast.AnnAssign(target=ast.Name(id=name)):
            return [name]
        case _:
            return []


def _unit_suffixed_constants(source: str) -> list[str]:
    """The module-level constants of ``source`` whose names carry a unit of time."""
    return [
        name
        for statement in ast.parse(source).body
        for name in _assigned_names(statement)
        if UNIT_SUFFIXED.fullmatch(name)
    ]


def _source_unit_suffixed_constants() -> list[tuple[str, str]]:
    """Each module of orbit's source and each of its constants whose name carries a unit."""
    return [
        (path.relative_to(SOURCE).as_posix(), name)
        for path in sorted(SOURCE.rglob("*.py"))
        for name in _unit_suffixed_constants(path.read_text())
    ]


def test_no_module_names_a_duration_constant_for_its_unit_unless_it_crosses_a_boundary() -> None:
    constants = [
        f"{module}: {name}"
        for module, name in _source_unit_suffixed_constants()
        if (module, name) not in UNIT_SUFFIXED_ALLOWED
    ]
    assert not constants, f"{'; '.join(constants)} carry a unit; use a timedelta"


def test_every_unit_suffixed_constant_allowed_is_still_defined() -> None:
    constants = _source_unit_suffixed_constants()
    stale = [f"{module}: {name}" for module, name in sorted(UNIT_SUFFIXED_ALLOWED - set(constants))]
    assert not stale, f"{'; '.join(stale)} are no longer defined; drop them"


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


PRIVATE_IMPORTS_ALLOWED = frozenset(
    {
        ("protocol/commands.py", "orbit.protocol.models", "_Message"),
        ("protocol/deprecated.py", "orbit.protocol.models", "_Message"),
        ("protocol/events.py", "orbit.protocol.models", "_Message"),
    }
)
"""The underscored names imported across modules on purpose: each the importing module, the
module imported from and the name. ``_Message`` is the base of the protocol's wire models,
shared by the protocol's own modules and kept private so no peer builds on it."""


def _is_private(name: str) -> bool:
    """Whether ``name`` is private to its module: underscored, but not a dunder."""
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _is_orbit_import(node: ast.AST) -> TypeIs[ast.ImportFrom]:
    """Whether ``node`` imports names from an orbit module."""
    return isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "orbit"


def _private_imports(source: str) -> list[tuple[str, str]]:
    """The modules and names of the underscored names that ``source`` imports from orbit."""
    return [
        (node.module or "", alias.name)
        for node in ast.walk(ast.parse(source))
        if _is_orbit_import(node)
        for alias in node.names
        if _is_private(alias.name)
    ]


def _source_private_imports() -> list[tuple[str, str, str]]:
    """Each module of orbit's source, and each module and underscored name it imports."""
    return [
        (path.relative_to(SOURCE).as_posix(), module, name)
        for path in sorted(SOURCE.rglob("*.py"))
        for module, name in _private_imports(path.read_text())
    ]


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


def test_neither_the_domain_nor_the_protocol_may_import_execution() -> None:
    contract = _contract("Neither the domain nor the protocol uses execution")
    assert contract["type"] == "forbidden"
    assert set(contract["source_modules"]) == {"orbit.agent.domain", "orbit.protocol"}
    assert _forbids(contract["forbidden_modules"], "orbit.execution")


def test_only_the_cli_may_import_telemetry() -> None:
    contract = _contract("Only the CLI uses telemetry")
    assert _forbids(contract["forbidden_modules"], "orbit.telemetry")
    assert _top_level() - set(contract["source_modules"]) == {"orbit.cli", "orbit.telemetry"}


def test_only_telemetry_may_import_opentelemetry() -> None:
    contract = _contract("Only telemetry uses OpenTelemetry")
    assert contract["forbidden_modules"] == ["opentelemetry"]
    assert _top_level() - set(contract["source_modules"]) == {"orbit.telemetry"}


FUNCTION_NAMES = TESTS / "function_names.toml"
"""The verbs a function's name may start with, and the baseline of the noun names orbit's
functions had when the ratchet began, each keyed ``module:qualname``, which may only shrink."""
NOUN_BASELINE_SIZE = 1524
"""How many noun names the baseline lists; lower it as entries are removed, never raise it.
Keying the baseline by ``module:qualname`` rather than bare name raised it once, and holding a
name that ends in a result noun to a wording verb raised it again, to this."""
QUESTION_PREFIXES = ("is_", "has_", "can_")
"""What a predicate's name may start with instead of a verb."""
HOOK_PREFIXES = ("on_", "watch_", "action_", "validate_", "compute_", "key_")
"""What the names of the hooks Textual calls by name start with."""
HOOK_NAMES = frozenset({"compose", "render", "main", "utcoffset", "dst", "tzname", "fromutc"})
"""The names a framework or the standard library calls a function by, which orbit can't choose."""
PROPERTY_DECORATORS = frozenset({"property", "cached_property", "setter", "deleter"})
"""The decorators that make a function a property, whose name is a noun."""


def _function_names_config() -> dict[str, list[str]]:
    """The verbs, result nouns and noun baseline in ``function_names.toml``."""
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
    """The verbs and result nouns ``function_names.toml`` lists."""
    config = _function_names_config()
    return Verbs(
        frozenset(config["verbs"]),
        frozenset(config["result_nouns"]),
        frozenset(config["result_verbs"]),
    )


def _decorator_name(decorator: ast.expr) -> str:
    """The last part of ``decorator``'s dotted name, as ``setter`` for ``@title.setter``."""
    match decorator:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
    return ""


def _is_named_by_its_caller(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether ``function``'s name isn't orbit's to choose as a verb: a dunder method, a
    property, or a hook a framework calls by name."""
    bare = function.name.lstrip("_")
    return (
        (function.name.startswith("__") and function.name.endswith("__"))
        or any(_decorator_name(d) in PROPERTY_DECORATORS for d in function.decorator_list)
        or bare.startswith(HOOK_PREFIXES)
        or bare in HOOK_NAMES
    )


def _qualified_functions(
    node: ast.AST, prefix: str
) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """The functions defined under ``node``, each with its qualified name, as ``Panel.rows``
    for a method or ``build.picked`` for a function inside ``build``, after ``prefix``."""
    for child in ast.iter_child_nodes(node):
        match child:
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                yield f"{prefix}{child.name}", child
                yield from _qualified_functions(child, f"{prefix}{child.name}.")
            case ast.ClassDef():
                yield from _qualified_functions(child, f"{prefix}{child.name}.")
            case _:
                yield from _qualified_functions(child, prefix)


def _chosen_function_names(source: str) -> set[str]:
    """The qualified names of the functions the Python ``source`` defines whose names orbit
    chooses."""
    return {
        qualname
        for qualname, node in _qualified_functions(ast.parse(source), "")
        if not _is_named_by_its_caller(node)
    }


def _module_function_names(source: str, module: str) -> set[str]:
    """The keys, as ``module:qualname``, of the functions the Python ``source`` of ``module``
    defines whose names orbit chooses."""
    return {f"{module}:{qualname}" for qualname in _chosen_function_names(source)}


def _bare_name(key: str) -> str:
    """The function's own name in ``key``, past its module and enclosing names, as ``listed``
    for ``orbit.tui.view.frontend:Frontend.listed``."""
    return key.rpartition(":")[2].rpartition(".")[2]


def _is_verb_named(name: str, verbs: Verbs) -> bool:
    """Whether ``name``, past its leading underscores, asks a question, or starts with one of
    ``verbs``' leading verbs and, when it ends with one of their result nouns, with one of
    their wording verbs."""
    words = name.lstrip("_").split("_")
    names_a_result = len(words) > 1 and words[-1] in verbs.results
    return name.lstrip("_").startswith(QUESTION_PREFIXES) or (
        words[0] in verbs.leading and (not names_a_result or words[0] in verbs.wording)
    )


def _noun_names(names: set[str], verbs: Verbs) -> set[str]:
    """The ones of ``names``, qualified or keyed, whose own names aren't named with one of
    ``verbs`` nor ask a question."""
    return {name for name in names if not _is_verb_named(_bare_name(name), verbs)}


def _misnamed(names: set[str], verbs: Verbs, baseline: set[str]) -> list[str]:
    """The ones of ``names`` that aren't named with one of ``verbs``, nor ask a question, and
    that the noun ``baseline`` doesn't list, in order."""
    return sorted(_noun_names(names, verbs) - baseline)


def _stale(names: set[str], verbs: Verbs, baseline: set[str]) -> list[str]:
    """The noun names the ``baseline`` lists that aren't among the noun names of ``names``, as
    ``verbs`` tell them, in order."""
    return sorted(baseline - _noun_names(names, verbs))


def _module_name(path: Path) -> str:
    """The dotted name of the module at ``path`` under ``src/orbit``, as ``orbit.tui`` for its
    ``__init__.py``."""
    parts = path.relative_to(SOURCE.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _source_function_names() -> set[str]:
    """The keys, as ``module:qualname``, of the functions under ``src/orbit`` whose names orbit
    chooses."""
    return {
        key
        for path in SOURCE.rglob("*.py")
        for key in _module_function_names(path.read_text(), _module_name(path))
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
"""Functions named every way the ratchet tells apart, three of them nouns."""
EXAMPLE_VERBS = Verbs(frozenset({"label", "find"}))
"""The verbs :data:`EXAMPLE_FUNCTIONS` may start with."""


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


RESULT_VERBS = Verbs(
    frozenset({"clone", "purge", "word"}), frozenset({"losses", "refusal"}), frozenset({"word"})
)
"""Verbs that tell ``clone_losses`` and ``purge_refusal``, whose first words read as verbs but
which name their results, from ``word_clone_losses``."""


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


WEB_NOUN_BASELINE_SIZE = 489
"""How many noun names the web baseline, ``web_nouns`` in ``function_names.toml``, lists;
lower it as entries are removed, never raise it. Keying the baseline by ``path:name`` rather
than bare name set it once, to this."""
WEB_QUESTION_WORDS = frozenset({"is", "has", "can"})
"""What a web predicate's name may start with instead of a verb."""
WEB_FUNCTION = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+(?P<declared>\w+)"
    r"|^(?:export\s+)?const\s+(?P<bound>\w+)\s*(?::[^=\n]+)?=\s*(?:async\s*)?"
    r"(?:[(<]|function\b|\w+\s*=>)",
    re.MULTILINE,
)
"""A module-level function declaration, exported or not, or a module-level ``const`` bound to an
arrow function or a function expression, the function perhaps on the next line."""
HOOK_NAME = re.compile(r"use(?![a-z])")
"""The start of a React hook's name, as ``useScroller``."""


def _is_component_or_hook(name: str) -> bool:
    """Whether the web function ``name`` is a React component's, in CapWords, or a hook's."""
    bare = name.lstrip("_")
    return bare[:1].isupper() or HOOK_NAME.match(bare) is not None


def _leading_word(name: str) -> str:
    """The first word of the camelCase ``name``, past its leading underscores, as ``detail`` for
    ``detailTitle``."""
    return re.sub(r"[A-Z].*", "", name.lstrip("_"))


def _web_functions(source: str) -> list[tuple[int, str]]:
    """The lines and names of the module-level functions the TypeScript or JavaScript ``source``
    declares whose names orbit chooses as verbs: not React components or hooks."""
    declared = [
        (source.count("\n", 0, match.start()) + 1, match["declared"] or match["bound"])
        for match in WEB_FUNCTION.finditer(source)
    ]
    return [(number, name) for number, name in declared if not _is_component_or_hook(name)]


def _web_noun_names(source: str, verbs: frozenset[str]) -> list[tuple[int, str]]:
    """The lines and names of the module-level functions the web ``source`` declares whose first
    word is none of ``verbs``, nor asks a question."""
    return [
        (number, name)
        for number, name in _web_functions(source)
        if _leading_word(name) not in verbs | WEB_QUESTION_WORDS
    ]


def _web_noun_keys(source: str, path: str, verbs: frozenset[str]) -> list[tuple[int, str]]:
    """The lines and keys, as ``path:name``, of the noun-named module-level functions the web
    ``source`` at ``path``, relative to the web app, declares."""
    return [(number, f"{path}:{name}") for number, name in _web_noun_names(source, verbs)]


def _web_noun_names_in_use(verbs: frozenset[str]) -> list[tuple[int, str]]:
    """The lines and keys, as ``path:name`` with ``path`` relative to the web app, of the
    noun-named module-level functions under the web app's checked directories."""
    return [
        found
        for path in _web_sources()
        for found in _web_noun_keys(path.read_text(), path.relative_to(WEB).as_posix(), verbs)
    ]


def _web_misnamed(
    found: list[tuple[int, str]], baseline: set[str], kept: Collection[str]
) -> list[str]:
    """The keys and lines of the ``found`` noun-named web functions whose keys neither the web
    noun ``baseline`` nor the ``kept`` names list."""
    return [
        f"{key} (line {number})" for number, key in found if key not in baseline and key not in kept
    ]


def _web_stale(found: list[tuple[int, str]], baseline: set[str]) -> list[str]:
    """The keys of the web noun ``baseline`` that none of the ``found`` noun-named web functions
    has."""
    return sorted(baseline - {key for _, key in found})


def test_every_web_function_starts_with_a_verb_unless_the_web_baseline_lists_it() -> None:
    config = _function_names_config()
    found = _web_noun_names_in_use(frozenset(config["verbs"]))
    misnamed = _web_misnamed(found, set(config["web_nouns"]), WEB_NAMES_KEPT)
    assert not misnamed, (
        f"{', '.join(misnamed)} should start with a verb from {FUNCTION_NAMES.name}, or with "
        f"{', '.join(sorted(WEB_QUESTION_WORDS))}, or be listed in WEB_NAMES_KEPT with why its "
        "name stays"
    )


def test_the_web_noun_baseline_lists_only_noun_names_still_in_use() -> None:
    config = _function_names_config()
    found = _web_noun_names_in_use(frozenset(config["verbs"]))
    stale = _web_stale(found, set(config["web_nouns"]))
    assert not stale, f"drop {', '.join(stale)} from the web_nouns in {FUNCTION_NAMES.name}"


def _stale_kept(kept: Collection[str], named: Collection[str]) -> list[str]:
    """The keys of the ``kept`` web names that none of the ``named`` functions, those either
    names contract would report, has."""
    return sorted(set(kept) - set(named))


def test_every_web_name_kept_is_still_a_function_either_names_contract_reports() -> None:
    verbs = frozenset(_function_names_config()["verbs"])
    named = [key for _, key in _web_noun_name_keys() + _web_noun_names_in_use(verbs)]
    stale = _stale_kept(WEB_NAMES_KEPT, named)
    assert not stale, f"drop {', '.join(stale)} from WEB_NAMES_KEPT"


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
"""Web functions declared every way the web ratchet tells apart, eight of them nouns."""
EXAMPLE_WEB_VERBS = frozenset({"build", "send"})
"""The verbs :data:`EXAMPLE_WEB_FUNCTIONS` may start with."""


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
    assert _web_misnamed(found, baseline, set()) == [
        "src/a.ts:detailTitle (line 1)",
        "src/a.ts:pagingNote (line 2)",
        "src/a.ts:prettyJson (line 3)",
        "src/a.ts:detailBody (line 6)",
        "src/a.ts:_bodyText (line 12)",
    ]


def test_a_noun_named_web_function_kept_passes_and_unkept_is_reported() -> None:
    found = _web_noun_keys(EXAMPLE_WEB_FUNCTIONS, "src/a.ts", EXAMPLE_WEB_VERBS)
    others = {
        f"src/a.ts:{name}"
        for name in ("detailTitle", "pagingNote", "prettyJson", "copiedNote", "_bodyText")
    } | {"src/a.ts:sent", "src/a.ts:main"}
    assert _web_misnamed(found, others, {"src/a.ts:detailBody"}) == []
    assert _web_misnamed(found, others, set()) == ["src/a.ts:detailBody (line 6)"]


def test_a_web_name_kept_that_no_reported_function_has_is_stale() -> None:
    kept = {"src/a.ts:detailBody", "src/a.ts:payloadOf", "src/a.ts:gone"}
    named = ["src/a.ts:detailBody", "src/b.ts:gone", "src/a.ts:payloadOf"]
    assert _stale_kept(kept, named) == ["src/a.ts:gone"]


EXAMPLE_WEB_NOUN = "export function listed(): string[] {\n"
"""A noun-named web function, declared alike in two modules."""


def test_a_web_noun_name_baselined_in_one_file_still_fails_in_another() -> None:
    found = _web_noun_keys(EXAMPLE_WEB_NOUN, "src/a.ts", EXAMPLE_WEB_VERBS) + _web_noun_keys(
        EXAMPLE_WEB_NOUN, "src/b.ts", EXAMPLE_WEB_VERBS
    )
    assert _web_misnamed(found, {"src/a.ts:listed"}, set()) == ["src/b.ts:listed (line 1)"]


def test_a_web_noun_name_baselined_for_its_own_file_passes() -> None:
    found = _web_noun_keys(EXAMPLE_WEB_NOUN, "src/b.ts", EXAMPLE_WEB_VERBS)
    assert _web_misnamed(found, {"src/a.ts:listed", "src/b.ts:listed"}, set()) == []


def test_a_web_baseline_key_goes_stale_when_only_another_file_has_the_name() -> None:
    found = _web_noun_keys(EXAMPLE_WEB_NOUN, "src/b.ts", EXAMPLE_WEB_VERBS)
    assert _web_stale(found, {"src/a.ts:listed", "src/b.ts:listed"}) == ["src/a.ts:listed"]


WEB_UI = WEB / "src" / "ui"
"""The web app's widgets, whose words live in ``src/view`` instead."""
UI_ATTRIBUTE_LITERAL = re.compile(
    r"""\b(?:aria-label|title|placeholder)="""
    r"""(?:"[^"]*"|'[^']*'|\{\s*(?:"[^"]*"|'[^']*'|`(?P<template>[^`]*)`)\s*\})"""
)
"""An ``aria-label``, ``title`` or ``placeholder`` attribute given a string or template literal."""
UI_TEXT_LITERAL = re.compile(r"[^<{]*")
"""A run of JSX text inside an element: everything up to the next tag, closing tag or ``{…}``
child, brackets, quotes, semicolons and equals signs included."""
UI_CHILD_LITERAL = re.compile(
    r"""\{\s*(?P<text>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)\s*\}"""
)
"""A ``{…}`` child that is only one whole string or template literal, which shows its text as
JSX text; the literal ends at its own closing quote."""
TEMPLATE_PLACEHOLDER = re.compile(r"\$\{[^}]*\}")
"""A template literal's ``${…}`` placeholder."""
LETTER = re.compile(r"[A-Za-z]")
"""A letter, which makes a literal or a run of text hold words."""
HTML_ENTITY = re.compile(r"&#?\w+;")
"""An HTML entity such as ``&nbsp;``, whose letters are no words."""
CODE_TOKEN = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|[{}]"""
    r"""|(?<![\w.$\])])<(?=[A-Za-z>])""",
    re.DOTALL,
)
"""What TSX code is scanned by: comments and string literals, skipped whole, braces, and a
``<`` that may start a JSX element, which a generic's ``<`` after a name never does."""
TAG_NAME = re.compile(r"<(?:[A-Za-z][\w.:-]*)?")
"""The start of a JSX tag, up to its name, or ``<`` alone for a fragment."""
ATTRIBUTE_PART = re.compile(r"""\s+|[\w:.-]+=?|"[^"]*"|'[^']*'""")
"""A piece of a JSX tag's attributes besides a ``{…}`` value: spaces, a name, or a string."""
TAG_END = re.compile(r"\s*(?P<closing>/?)>")
"""The end of a JSX tag, ``/>`` for one that closes itself."""

type Scanned = tuple[int, list[int]]
"""Where a scan ended in a TSX source, and the offsets of the words it found there."""


def _has_literal_words(template: str | None) -> bool:
    """Whether an attribute's literal holds words of its own: always for a string, and for a
    ``template`` when a letter is left once its placeholders are taken out."""
    return template is None or LETTER.search(TEMPLATE_PLACEHOLDER.sub("", template)) is not None


def _has_text_words(text: str) -> bool:
    """Whether JSX ``text`` holds a letter once its entities and placeholders are taken out."""
    return LETTER.search(TEMPLATE_PLACEHOLDER.sub("", HTML_ENTITY.sub("", text))) is not None


def _scan_code(source: str, start: int) -> Scanned:
    """Scan the TSX ``source``'s code from ``start`` up to its first unmatched ``}``, and the
    words in the JSX elements it holds."""
    found: list[int] = []
    position = start
    while token := CODE_TOKEN.search(source, position):
        if token.group() == "}":
            return token.end(), found
        position, inner = _scan_token(source, token)
        found.extend(inner)
    return len(source), found


def _scan_token(source: str, token: re.Match[str]) -> Scanned:
    """Scan past a token of code: a ``{…}`` block, a JSX element, or a comment or string."""
    if token.group() == "{":
        return _scan_code(source, token.end())
    if token.group() == "<":
        return _scan_element(source, token.start())
    return token.end(), []


def _scan_tag(source: str, start: int) -> tuple[int, list[int], re.Match[str] | None]:
    """Scan the JSX tag at ``start``: where its attributes end, the words in elements its
    ``{…}`` values hold, and its end, or ``None`` when it is no tag."""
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
    """Scan the JSX element at ``start`` and the words in it, or step past a ``<`` that starts
    no element."""
    position, found, end = _scan_tag(source, start)
    if end is None:
        return position, found
    if end["closing"]:
        return end.end(), found
    children_end, children = _scan_children(source, end.end())
    return children_end, found + children


def _scan_children(source: str, start: int) -> Scanned:
    """Scan an element's children from ``start`` up to and past its closing tag, and the words
    in their text, literal children and elements."""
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
    """Where the closing tag at ``start`` ends, or the source's end when it never does."""
    end = source.find(">", start)
    return len(source) if end < 0 else end + 1


def _scan_child(source: str, start: int) -> Scanned:
    """Scan the ``{…}`` child or element at ``start``, a literal child with words being found."""
    if start >= len(source):
        return start, []
    if source[start] == "<":
        return _scan_element(source, start)
    literal = UI_CHILD_LITERAL.match(source, start)
    if literal:
        return literal.end(), [start] if _has_text_words(literal["text"]) else []
    return _scan_code(source, start + 1)


def _find_jsx_words(source: str) -> list[int]:
    """The offsets in the TSX ``source`` of JSX text and literal children with words in them."""
    found: list[int] = []
    position = 0
    while position < len(source):
        position, inner = _scan_code(source, position)
        found.extend(inner)
    return found


def _find_ui_literals(source: str) -> list[int]:
    """The lines of the TSX ``source`` that give an ``aria-label``, ``title`` or ``placeholder``
    a literal with words in it, or hold JSX text or a literal child with words in it."""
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
"""The module that writes telemetry's span names, record and event names and attribute keys,
which every other module takes from it."""
SQLITE_DATABASE_FILE = ("agent/external/sqlite_store.py", "orbit.db")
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
        RUNNER_ID_LABEL,
        WORKSPACE_ID_LABEL,
        PAIR_POD_LABEL,
        NETWORK_KIND_LABEL,
        GATEWAY_URL_LABEL,
        *TURN_CONTAINER_LABELS,
    }
)
"""The strings, by module, that start ``orbit.`` without naming anything of telemetry's."""
TELEMETRY_NAME = re.compile(r"(?:orbit|gen_ai)\.[\w.]*|error\.type")
"""A string naming a span, record or event of orbit's, or an attribute's key, OpenTelemetry's
``gen_ai.`` keys and ``error.type`` included, or the start of one."""
INSTRUMENT_FACTORIES = frozenset(
    {"create_counter", "create_histogram", "create_up_down_counter", "create_gauge", "register"}
)
"""The calls that create a metric instrument, whose name, their first argument, stays where the
instrument is created rather than joining the vocabulary."""


def _instrument_names(tree: ast.AST) -> set[int]:
    """The ids of the string nodes in ``tree`` that name the metric instrument a call creates."""
    return {
        id(call.args[0])
        for call in ast.walk(tree)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in INSTRUMENT_FACTORIES
        and call.args
    }


def _telemetry_literals(source: str) -> list[str]:
    """The span names, attribute keys and their starts that the Python ``source`` spells as
    string literals, f-strings' parts included, leaving out metric instruments' names."""
    tree = ast.parse(source)
    instruments = _instrument_names(tree)
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in instruments
        and TELEMETRY_NAME.fullmatch(node.value)
    ]


def _telemetry_modules(root: Path) -> list[str]:
    """The modules under ``root``, by their paths relative to it, that may write or read
    telemetry's names: every one but the vocabulary itself."""
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if path.relative_to(root).as_posix() != TELEMETRY_VOCABULARY
    )


def _spelled_names(root: Path) -> list[str]:
    """The telemetry names the modules under ``root`` spell as literals, each with its module,
    leaving out :data:`NOT_TELEMETRY_NAMES`."""
    return [
        f"{module}: {literal}"
        for module in _telemetry_modules(root)
        for literal in _telemetry_literals((root / module).read_text())
        if (module, literal) not in NOT_TELEMETRY_NAMES
    ]


def test_no_module_spells_a_span_name_or_attribute_key_as_a_literal() -> None:
    literals = _spelled_names(SOURCE)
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
    assert _spelled_names(tmp_path) == ["agent/application/batches.py: orbit.workspace.id"]


OUTCOME_VALUES = frozenset({"accepted", "refused"})
"""The values of ``orbit.command.outcome``, which the metrics compare with only through
``CommandOutcomeValue``."""


def _outcome_literals(source: str) -> list[str]:
    """The command outcome values the Python ``source`` compares with as string literals."""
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
    SOURCE / "agent" / "application" / "check_run.py",
    SOURCE / "protocol" / "batches.py",
    SOURCE / "headless" / "batch_status.py",
    SOURCE / "headless" / "batch_progress.py",
)
UNPLAIN_OPENING = re.compile(r"``|(What|Why|How|When|Where|Which|Who|That)\b")
GERUND_OPENING = re.compile(r"[A-Z][a-z]*[aeiouy][a-z]*ing\b")
"""A function docstring's opening gerund, a vowel before its "ing" so that "Bring" isn't one; a
module's docstring may open with one, as it names a subject."""


def _unplain_docstrings(source: str) -> list[int]:
    """The lines of the docstrings in ``source`` that open with a backticked name, a question
    word or "That", or in a function with a gerund, rather than "The …", "Whether …" or an
    imperative."""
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
    """The lines of the docstrings of the functions among ``nodes`` that open with a gerund."""
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    return {
        node.body[0].lineno
        for node in nodes
        if isinstance(node, functions) and GERUND_OPENING.match(_string_text(node.body[0]))
    }


def _string_text(statement: ast.stmt) -> str:
    """The text of ``statement`` if it's a bare string, as a docstring is, else nothing."""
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
"""A line that reads a tool call's argument inline, rather than through
``orbit.agent.domain.tool_arguments``."""
INLINE_ARGUMENT_READS_ALLOWED = frozenset(
    {
        ("board.py", 'arguments.get("page", 1)'),
        ("merge_pass.py", 'arguments.get("findings")'),
        ("merge_pass.py", 'arguments.get("severity")'),
        ("reports.py", 'arguments.get("id")'),
        ("reviews.py", 'arguments.get("severity")'),
        ("shell_commands.py", "arguments.get(_SHELL_COMMAND_ARGUMENT)"),
        ("skills.py", 'arguments.get("skills")'),
    }
)
"""The domain's inline reads of tool arguments that aren't text, each read and checked by its
own rule: a page number, finding ids, a severity, a report id, a shell command and skill names;
each a module and part of its line."""


def _inline_argument_reads(source: str) -> list[str]:
    """The lines of ``source`` that read a tool call's argument inline."""
    return [line for line in source.splitlines() if INLINE_ARGUMENT_READ.search(line)]


def _source_inline_argument_reads() -> list[tuple[str, str]]:
    """Each module of the domain but ``tool_arguments`` and each of its lines that reads a tool
    call's argument inline."""
    return [
        (path.relative_to(DOMAIN).as_posix(), line)
        for path in sorted(DOMAIN.rglob("*.py"))
        if path != DOMAIN / "tool_arguments.py"
        for line in _inline_argument_reads(path.read_text())
    ]


def _is_allowed_argument_read(module: str, line: str) -> bool:
    """Whether ``line`` of ``module`` is one of the inline argument reads allowed."""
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


def _is_change_callback(annotation: ast.expr | None) -> bool:
    """Whether ``annotation`` is ``Callable[[], None]``, a callback told of a change."""
    match annotation:
        case ast.Subscript(
            value=ast.Name(id="Callable"),
            slice=ast.Tuple(elts=[ast.List(elts=[]), ast.Constant(value=None)]),
        ):
            return True
    return False


def _is_lambda_none(value: ast.expr | None) -> bool:
    """Whether ``value`` is ``lambda: None``."""
    match value:
        case ast.Lambda(args=ast.arguments(args=[]), body=ast.Constant(value=None)):
            return True
    return False


def _defaulted_annotations(tree: ast.AST) -> Iterator[tuple[ast.expr | None, ast.expr, int]]:
    """Each annotation in ``tree`` given a value or default, with that value and its line."""
    for node in ast.walk(tree):
        match node:
            case ast.AnnAssign(annotation=annotation, value=ast.expr() as value):
                yield annotation, value, node.lineno
            case ast.arguments():
                positional = [*node.posonlyargs, *node.args]
                pairs = [
                    *zip(
                        positional[len(positional) - len(node.defaults) :],
                        node.defaults,
                        strict=True,
                    ),
                    *zip(node.kwonlyargs, node.kw_defaults, strict=True),
                ]
                yield from (
                    (arg.annotation, default, default.lineno)
                    for arg, default in pairs
                    if default is not None
                )


def _lambda_none_change_callbacks(source: str) -> list[int]:
    """The lines of the Python ``source`` that default a ``Callable[[], None]`` to
    ``lambda: None`` rather than to ``orbit.execution.ignore_change``."""
    return sorted(
        line
        for annotation, value, line in _defaulted_annotations(ast.parse(source))
        if _is_change_callback(annotation) and _is_lambda_none(value)
    )


def test_no_change_callback_defaults_to_a_lambda_returning_none() -> None:
    defaults = [
        f"{path.relative_to(SOURCE)}:{line}"
        for path in sorted(SOURCE.rglob("*.py"))
        for line in _lambda_none_change_callbacks(path.read_text())
    ]
    assert not defaults, (
        f"{', '.join(defaults)} default a Callable[[], None] to lambda: None; "
        "use orbit.execution.ignore_change"
    )


def test_lambda_none_change_callbacks_are_found_however_they_are_written() -> None:
    source = (
        "class Watcher:\n"
        "    moved: Callable[[], None] = lambda: None\n"
        "    def __init__(\n"
        "        self, owned: Callable[[], None] = lambda: None, *, seen: Callable[[], None] = (\n"
        "            lambda: None\n"
        "        ),\n"
        "    ) -> None:\n"
        "        self.recorded: Callable[[], None] = lambda: None\n"
        "        self.usage: Callable[[], int | None] = lambda: None\n"
        "        self.kept: Callable[[], None] = ignore_change\n"
        "        self.told: Callable[[], None] = lambda: print()\n"
        "        self.later: Callable[[], None]\n"
        "def plain(first: int, second: Callable[[], None] = ignore_change, *, k: int) -> None:\n"
        "    pass\n"
    )
    assert _lambda_none_change_callbacks(source) == [2, 4, 5, 8]
