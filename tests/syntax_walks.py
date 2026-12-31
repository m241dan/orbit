import ast
from collections.abc import Iterator


def list_statement_children(node: ast.AST) -> Iterator[ast.AST]:
    """The children of ``node`` that may hold a function definition: every child but the
    expressions, which can't."""
    return (child for child in ast.iter_child_nodes(node) if not isinstance(child, ast.expr))
