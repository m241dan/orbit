"""Shell commands agents run: which tools run them, and the program a command runs first, the one
hint of a command's arguments its tool call's span carries (the agent analysis telemetry plan's
decisions 20 and 29)."""

import re
import shlex
from collections.abc import Iterator, Mapping

_SHELL_TOOLS = frozenset({"Bash", "PowerShell", "Run Command"})
"""The tools that run a shell command, given in their ``command`` argument: Claude's ``Bash`` and
``PowerShell``, and Kiro's ``Run Command``, which its ACP updates name by their title, with no
``_meta.kiro.toolName``, as the recorded ``tests/fixtures/kiro/acp/shell.jsonl`` shows."""

_SHELL_COMMAND_ARGUMENT = "command"

_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")

_PROGRAM_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")
"""A program's name, at most 64 characters, so no secret or script written as the first word
travels on a span."""

_PATH = re.compile(r"[^\s;&|<>()$`'\"]*")
"""A path to a program, whose directories hold no whitespace or shell syntax, so a quoted script
can't pass for a program by the name after its last slash."""


def find_tool_program(name: str, arguments: Mapping[str, object]) -> str | None:
    """The program a call to the tool ``name`` with ``arguments`` runs first, when the tool runs a
    shell command and its ``command`` argument is a string whose program is found; ``None`` for
    any other tool or call."""
    command = arguments.get(_SHELL_COMMAND_ARGUMENT)
    if name not in _SHELL_TOOLS or not isinstance(command, str):
        return None
    return find_shell_program(command)


def find_shell_program(command: str) -> str | None:
    """The program ``command`` runs first: its first word, split as a POSIX shell would, after any
    leading ``NAME=value`` assignments, without its directory, when that looks like a program's
    name of at most 64 characters along a path free of whitespace and shell syntax; ``None`` when
    it's empty, only assignments, can't be split as far as that word, or isn't shaped like a
    program. Only the words up to the program are read, so a long command costs no more than its
    first words, and unbalanced quotes after them don't matter."""
    try:
        word = next((word for word in _split_words(command) if not _ASSIGNMENT.match(word)), None)
    except ValueError:
        return None
    return None if word is None else _find_program_name(word)


def _find_program_name(word: str) -> str | None:
    """The program ``word`` names, without its directory, when it's a path free of whitespace and
    shell syntax ending in a program's name; ``None`` otherwise."""
    program = re.split(r"[/\\]", word)[-1]
    return program if _PATH.fullmatch(word) and _PROGRAM_NAME.fullmatch(program) else None


def _split_words(command: str) -> Iterator[str]:
    """The words of ``command``, read lazily and split as a POSIX shell would, but for
    backslashes, which stay so a Windows path keeps its directories; raises ``ValueError`` on
    reaching an unbalanced quote."""
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    return iter(lexer)
