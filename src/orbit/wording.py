"""Wording both the backend and the frontends share, on the standard library alone."""

from collections.abc import Sequence
from typing import Literal

NO_STEPS_NOTE = "No verification steps — work with the planner to set them up."
"""What the verification panel and the greeting's notice say when no steps are configured."""

_SPACED_CONTROLS = "\t\n\v\f\r"
"""The control characters that break or space a line, each standing for a space once cleaned."""

_CLEANING = str.maketrans(
    {
        **{chr(code): None for code in (*range(0x20), 0x7F, *range(0x80, 0xA0))},
        **dict.fromkeys(_SPACED_CONTROLS, " "),
    }
)
"""What cleaning text of control characters makes of each C0 and C1 control character, and of
DEL: a space for one that breaks or spaces a line, nothing for the rest."""

SHORT_COMMIT_LENGTH = 7
"""The characters of a commit's hash shown wherever a commit is named."""

Conjunction = Literal["and", "or"]
"""The word that joins the last of a list to the rest: all of them, or any one."""


def join_in_words(words: Sequence[str], *, conjunction: Conjunction = "and") -> str:
    """``words`` joined in English with ``conjunction``, as ``a``, ``a and b`` or ``a, b and c``;
    empty for none."""
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} {conjunction} {words[-1]}"


def noun(count: int, singular: str, plural: str | None = None) -> str:
    """``singular``, or ``plural`` (``singular`` and an s by default) unless ``count`` is one:
    ``commit``, ``commits``."""
    return singular if count == 1 else plural or f"{singular}s"


def counted(count: int, singular: str, plural: str | None = None) -> str:
    """``count`` and its :func:`noun`: ``1 commit``, ``2 commits``."""
    return f"{count} {noun(count, singular, plural)}"


def word_unpassed(sets: Sequence[str]) -> str:
    """That the ``sets`` haven't passed: ``stress hasn't passed``, ``stress and soak haven't
    passed``."""
    verb = "hasn't" if len(sets) == 1 else "haven't"
    return f"{join_in_words(sets)} {verb} passed"


def word_unfixed(lenses: Sequence[str]) -> str:
    """That the findings the ``lenses`` raised aren't fixed: ``the finding from bugs-reviewer
    isn't fixed``, ``the findings from bugs-reviewer and security-reviewer aren't fixed``."""
    if len(lenses) == 1:
        return f"the finding from {lenses[0]} isn't fixed"
    return f"the findings from {join_in_words(lenses)} aren't fixed"


def word_undone(sets: Sequence[str], lenses: Sequence[str] = ()) -> str:
    """What releasing the holds on merges of the ``sets`` and of the findings the ``lenses``
    raised leaves undone: :func:`word_unpassed`, :func:`word_unfixed`, or both joined with
    ``and``."""
    clauses = [
        *([word_unpassed(sets)] if sets else []),
        *([word_unfixed(lenses)] if lenses else []),
    ]
    return " and ".join(clauses)


def shorten_commit(commit: str) -> str:
    """The short form of ``commit``, its first :data:`SHORT_COMMIT_LENGTH` characters, as a
    commit is shown in titles, prompts and messages; a hash already that short comes back
    unchanged."""
    return commit[:SHORT_COMMIT_LENGTH]


def strip_controls(text: str) -> str:
    """``text`` without its C0 and C1 control characters, so a terminal it's printed to takes no
    escape sequence from it: a tab or line break becomes a space, and the rest are dropped."""
    return text.translate(_CLEANING)


CUT_MARK = "\n[… cut]"
"""The marker ending text cut before an agent reads it, such as a peer's message or a reason."""


def keep_head(text: str, limit: int, marker: str) -> str:
    """``text`` whole if it's within ``limit`` characters, else its start and then ``marker``,
    ``limit`` characters in all; a ``marker`` longer than ``limit`` is cut to it."""
    if len(text) <= limit:
        return text
    return text[: max(limit - len(marker), 0)] + marker[:limit]


def keep_head_bytes(text: str, limit: int, marker: str) -> str:
    """``text`` whole if it takes at most ``limit`` bytes in UTF-8, else its start and then
    ``marker``, at most ``limit`` bytes in all and never splitting a character; a ``marker``
    longer than ``limit`` is cut to it."""
    if len(text.encode()) <= limit:
        return text
    room = max(limit - len(marker.encode()), 0)
    return _cut_bytes(text, room) + _cut_bytes(marker, limit)


def _cut_bytes(text: str, limit: int) -> str:
    """As much of the start of ``text`` as fits in ``limit`` bytes of UTF-8, cut between
    characters."""
    return text.encode()[:limit].decode(errors="ignore")  # Ignored: a character cut in two.


def keep_tail(text: str, limit: int, marker: str) -> str:
    """``text`` whole if it's within ``limit`` characters, else ``marker`` and then its end,
    ``limit`` characters in all; a ``marker`` longer than ``limit`` is cut to it."""
    if len(text) <= limit:
        return text
    return marker[:limit] + text[len(text) - max(limit - len(marker), 0) :]


GIGABYTE = 10**9
"""The bytes in a GB, as memory is worded."""


def word_gigabytes(count: int) -> str:
    """``count`` bytes in GB, to one decimal, dropped when it's 0: ``1.2 GB``, ``2 GB``."""
    tenths = round(count * 10 / GIGABYTE)
    whole, tenth = divmod(tenths, 10)
    return f"{whole} GB" if tenth == 0 else f"{whole}.{tenth} GB"


def word_memory_wait(free: int, needed: int) -> str:
    """A wait for memory while ``free`` bytes are free and ``needed`` are needed: ``waiting for
    memory: 1.2 GB free, needs 2 GB``."""
    return f"waiting for memory: {word_gigabytes(free)} free, needs {word_gigabytes(needed)}"


def _word_cut_size(count: int) -> str:
    """``count`` bytes as the cut marker words them: whole bytes under 1 KB, else whole KB,
    rounded, under 1 MB, else whole MB, rounded: ``512 bytes``, ``3 KB``, ``2 MB``. A KB here is
    1024 bytes, as in the ``*_kb`` settings the marker names; a size worded for users goes
    through ``orbit.protocol.attachments.word_size`` instead."""
    if count < 1024:
        return f"{count} bytes"
    if count < 1024 * 1024:
        return f"{round(count / 1024)} KB"
    return f"{round(count / (1024 * 1024))} MB"


def join_ends(head: bytes, cut_bytes: int, tail: bytes, setting: str) -> str:
    """``head`` and ``tail``, UTF-8, around a marker naming the ``cut_bytes`` cut by the
    ``setting`` orbit's user set: ``… 3 KB cut by orbit's tool_output_kb …`` on a line of its
    own; a character split at either end is dropped rather than garbled."""
    return (
        f"{head.decode(errors='ignore')}\n… {_word_cut_size(cut_bytes)} cut by orbit's {setting} …"
        f"\n{tail.decode(errors='ignore')}"
    )


def keep_ends(text: str, limit_bytes: int, setting: str) -> str:
    """``text`` whole if it's within ``limit_bytes`` in UTF-8, else its first and last half of
    the limit around the marker :func:`join_ends` says."""
    encoded = text.encode()
    if len(encoded) <= limit_bytes:
        return text
    half = limit_bytes // 2
    return join_ends(
        encoded[:half], len(encoded) - 2 * half, encoded[len(encoded) - half :], setting
    )
