from collections.abc import Sequence
from typing import Literal

NO_STEPS_NOTE = "No verification steps — work with the planner to set them up."

_SPACED_CONTROLS = "\t\n\v\f\r"

_CLEANING = str.maketrans(
    {
        **{chr(code): None for code in (*range(0x20), 0x7F, *range(0x80, 0xA0))},
        **dict.fromkeys(_SPACED_CONTROLS, " "),
    }
)

SHORT_COMMIT_LENGTH = 7

Conjunction = Literal["and", "or"]


def join_in_words(words: Sequence[str], *, conjunction: Conjunction = "and") -> str:
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} {conjunction} {words[-1]}"


def word_unlisted(count: int) -> str:
    return f"and {count} more"


def list_capped(items: Sequence[str], limit: int) -> list[str]:
    unlisted = len(items) - limit
    return [*items[:limit], *([word_unlisted(unlisted)] if unlisted > 0 else [])]


def join_capped(items: Sequence[str], limit: int) -> str:
    listed = ", ".join(items[:limit])
    unlisted = len(items) - limit
    return f"{listed} {word_unlisted(unlisted)}" if unlisted > 0 else listed


def noun(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count == 1 else f"{singular}s" if plural is None else plural


def counted(count: int, singular: str, plural: str | None = None) -> str:
    return f"{count} {noun(count, singular, plural)}"


def word_unpassed(sets: Sequence[str]) -> str:
    return f"{join_in_words(sets)} {noun(len(sets), "hasn't", "haven't")} passed"


def word_unfixed(lenses: Sequence[str]) -> str:
    if len(lenses) == 1:
        return f"the finding from {lenses[0]} isn't fixed"
    return f"the findings from {join_in_words(lenses)} aren't fixed"


def word_undone(sets: Sequence[str], lenses: Sequence[str] = ()) -> str:
    clauses = [
        *([word_unpassed(sets)] if sets else []),
        *([word_unfixed(lenses)] if lenses else []),
    ]
    return " and ".join(clauses)


def shorten_commit(commit: str) -> str:
    return commit[:SHORT_COMMIT_LENGTH]


def strip_controls(text: str) -> str:
    """``text`` without its C0 and C1 control characters, so a terminal it's printed to takes no
    escape sequence from it: a tab or line break becomes a space."""
    return text.translate(_CLEANING)


ELLIPSIS = "…"

CUT_MARK = f"\n[{ELLIPSIS} cut]"

TAIL_CUT_MARK = f"{ELLIPSIS} "

DIFF_CUT_MARK = f"\n{ELLIPSIS} (diff trimmed)"

MESSAGES_CUT_MARK = f"\n{ELLIPSIS} (messages trimmed)"

OUTPUT_CUT_MARK = f"\n\n[{ELLIPSIS} output cut {ELLIPSIS}]\n\n"


def keep_head(text: str, limit: int, marker: str) -> str:
    if len(text) <= limit:
        return text
    return text[: max(limit - len(marker), 0)] + marker[:limit]


def keep_head_bytes(text: str, limit: int, marker: str) -> str:
    if len(text.encode()) <= limit:
        return text
    room = max(limit - len(marker.encode()), 0)
    return _cut_bytes(text, room) + _cut_bytes(marker, limit)


MAX_CLOSE_REASON_BYTES = 123


def cut_to_close_frame(reason: str) -> str:
    return keep_head_bytes(reason, MAX_CLOSE_REASON_BYTES, ELLIPSIS)


def _cut_bytes(text: str, limit: int) -> str:
    return text.encode()[:limit].decode(errors="ignore")


def keep_tail(text: str, limit: int, marker: str) -> str:
    if len(text) <= limit:
        return text
    return marker[:limit] + text[len(text) - max(limit - len(marker), 0) :]


def keep_head_and_tail(text: str, head: int, tail: int, marker: str) -> str:
    if len(text) <= head + tail:
        return text
    return text[:head] + marker + text[len(text) - tail :]


GIGABYTE = 10**9


def word_gigabytes(count: int) -> str:
    tenths = round(count * 10 / GIGABYTE)
    whole, tenth = divmod(tenths, 10)
    return f"{whole} GB" if tenth == 0 else f"{whole}.{tenth} GB"


def word_memory_wait(free: int, needed: int) -> str:
    return f"waiting for memory: {word_gigabytes(free)} free, needs {word_gigabytes(needed)}"


def _word_cut_size(count: int) -> str:
    if count < 1024:
        return f"{count} bytes"
    if count < 1024 * 1024:
        return f"{round(count / 1024)} KB"
    return f"{round(count / (1024 * 1024))} MB"


def join_ends(head: bytes, cut_bytes: int, tail: bytes, setting: str) -> str:
    return (
        f"{head.decode(errors='ignore')}\n{ELLIPSIS} {_word_cut_size(cut_bytes)} cut by orbit's "
        f"{setting} {ELLIPSIS}\n{tail.decode(errors='ignore')}"
    )


def keep_ends(text: str, limit: int, setting: str) -> str:
    encoded = text.encode()
    if len(encoded) <= limit:
        return text
    half = limit // 2
    return join_ends(
        encoded[:half], len(encoded) - 2 * half, encoded[len(encoded) - half :], setting
    )


def word_os_error(error: OSError) -> str:
    return error.strerror or str(error)


def word_error(error: Exception) -> str:
    return word_os_error(error) if isinstance(error, OSError) else str(error)


def word_unlistenable(where: str, error: OSError) -> str:
    return f"Can't listen on {where}: {word_os_error(error)}"
