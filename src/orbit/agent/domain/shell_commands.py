"""Shell commands agents run: which tools run them, and the program a command runs first, the one
hint of a command's arguments its tool call's span carries (the agent analysis telemetry plan's
decisions 20 and 29)."""

import re
import shlex

SHELL_TOOLS = frozenset({"Bash", "PowerShell", "Run Command"})
"""The tools that run a shell command, given in their ``command`` argument: Claude's ``Bash`` and
``PowerShell``, and Kiro's, which its ACP updates name by their title."""

SHELL_COMMAND_ARGUMENT = "command"

_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def find_shell_program(command: str) -> str | None:
    """The program ``command`` runs first: its first word, split as a POSIX shell would, after any
    leading ``NAME=value`` assignments, without its directory; ``None`` when it's empty, only
    assignments, or can't be split."""
    words = _split_words(command)
    program = next((word for word in words if not _ASSIGNMENT.match(word)), None)
    return None if program is None else re.split(r"[/\\]", program)[-1]


def _split_words(command: str) -> list[str]:
    """The words of ``command``, split as a POSIX shell would, but for backslashes, which stay so
    a Windows path keeps its directories; none when its quotes are unbalanced."""
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    try:
        return list(lexer)
    except ValueError:
        return []
