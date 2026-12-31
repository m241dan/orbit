import ast
import io
import re
import tokenize
from collections.abc import Iterator
from pathlib import Path

from tests.syntax_walks import list_statement_children

LIMIT = 5

ENTRY = Path("src/orbit/cli")
"""The CLI's package, whose commands the marker may forgive their parameter count."""

MAIN = Path("src/orbit/__main__.py")
"""The ``python -m orbit`` shim, whose functions the marker may forgive too."""

MCP_TOOLS = Path("src/orbit/agent/external/mcp_host.py")
"""The MCP host, whose tools the marker may forgive too: the SDK takes each of a tool's arguments,
and the caller's context, as a parameter of its function."""

FORGIVES = re.compile(r"#\s*#lizard forgives\(parameter_count\):\s*\S")

BOUND = (["self"], ["cls"])

type Function = ast.FunctionDef | ast.AsyncFunctionDef
"""A function or method, sync or async."""


def list_functions(node: ast.AST, in_class: bool = False) -> Iterator[tuple[Function, bool]]:
    for child in list_statement_children(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            yield child, in_class
            yield from list_functions(child)
        else:
            yield from list_functions(child, in_class or isinstance(child, ast.ClassDef))


def count_parameters(function: Function, method: bool) -> int:
    arguments = function.args
    positional = [*arguments.posonlyargs, *arguments.args]
    bound = 1 if method and [first.arg for first in positional[:1]] in BOUND else 0
    starred = [star for star in (arguments.vararg, arguments.kwarg) if star is not None]
    return len(positional) - bound + len(arguments.kwonlyargs) + len(starred)


def list_signature_lines(function: Function) -> set[int]:
    parts = [*ast.walk(function.args), *([function.returns] if function.returns else [])]
    ends = [part.end_lineno or 0 for part in parts if isinstance(part, ast.arg | ast.expr)]
    return set(range(function.lineno, max([function.lineno, *ends]) + 1))


def list_forgiven_lines(source: str) -> set[int]:
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return {
        token.start[0]
        for token in tokens
        if token.type == tokenize.COMMENT and FORGIVES.match(token.string)
    }


def can_be_forgiven(relative: Path) -> bool:
    return relative.is_relative_to(ENTRY) or relative in (MAIN, MCP_TOOLS)


def list_offenders(relative: Path, source: str, tree: ast.Module) -> tuple[str, ...]:
    forgiven = list_forgiven_lines(source) if can_be_forgiven(relative) else set()
    counted = [
        (function, count_parameters(function, method)) for function, method in list_functions(tree)
    ]
    return tuple(
        f"{relative}:{function.lineno} {function.name} ({count} parameters)"
        for function, count in counted
        if count > LIMIT and not forgiven & list_signature_lines(function)
    )
