"""A task's title: its prompt's first line that isn't blank, stripped."""

import pytest

from orbit.protocol import extract_title


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("Fix the parser", "Fix the parser"),
        ("Fix the parser\nbody", "Fix the parser"),
        ("\n\nFix the parser\nbody", "Fix the parser"),
        ("   Fix the parser  \nbody", "Fix the parser"),
        ("\n  Fix the parser\nbody", "Fix the parser"),
        ("", ""),
        (" \n\t\n", ""),
    ],
)
def test_a_title_is_the_texts_first_line_that_isnt_blank_stripped(text: str, title: str) -> None:
    assert extract_title(text) == title
