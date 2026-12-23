import re
import shlex
from collections.abc import Iterator, Mapping

_SHELL_TOOLS = frozenset({"Bash", "PowerShell", "Run Command"})

_SHELL_COMMAND_ARGUMENT = "command"

_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")

_PROGRAM_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")

_PATH = re.compile(r"[^\s;&|<>()$`'\"]*")


def find_tool_program(name: str, arguments: Mapping[str, object]) -> str | None:
    command = arguments.get(_SHELL_COMMAND_ARGUMENT)
    if name not in _SHELL_TOOLS or not isinstance(command, str):
        return None
    return find_shell_program(command)


def find_shell_program(command: str) -> str | None:
    try:
        word = next((word for word in _split_words(command) if not _ASSIGNMENT.match(word)), None)
    except ValueError:
        return None
    return None if word is None else _find_program_name(word)


def _find_program_name(word: str) -> str | None:
    program = re.split(r"[/\\]", word)[-1]
    return program if _PATH.fullmatch(word) and _PROGRAM_NAME.fullmatch(program) else None


def _split_words(command: str) -> Iterator[str]:
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    return iter(lexer)
