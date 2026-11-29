"""The program a shell command runs first, as shell tool calls' spans name it."""

import pytest

from orbit.agent.domain.shell_commands import find_shell_program


@pytest.mark.parametrize(
    ("command", "program"),
    [
        ("FOO=1 uv run pytest", "uv"),
        ("/usr/bin/git status", "git"),
        ("cd src && pytest", "cd"),
        ("A=1 B=2 make", "make"),
        ("C:\\tools\\rg.exe x", "rg.exe"),
        ("'my tool' --flag", None),
        ("", None),
        ("   ", None),
        ("X=1", None),
        ('echo "unterminated', "echo"),
        ('"unterminated', None),
        ('$env:K="v"; x', None),
        ('$token="ghp_x"; gh api', None),
        ('"export T=1; ./d"', None),
        ("a" * 65, None),
        ("a" * 64 + " --flag", "a" * 64),
    ],
)
def test_shell_program_is_the_first_word_after_assignments_without_its_directory(
    command: str, program: str | None
) -> None:
    assert find_shell_program(command) == program


def test_shell_program_of_a_long_heredoc_reads_only_its_leading_words() -> None:
    command = "cat > f <<'EOF'\n" + "x" * 100_000 + ' "unterminated\nEOF'

    assert find_shell_program(command) == "cat"
