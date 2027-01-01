from collections.abc import Sequence
from typing import Final

from orbit.wording import ELLIPSIS, keep_head

CONCERN: Final = "Concern:"
MAX_CONCERNS: Final = 5
MAX_CONCERN_CHARACTERS: Final = 500


def find_marked_lines(summary: str, marker: str) -> tuple[str, ...]:
    """What each line of ``summary`` that starts with ``marker``, after any leading spaces,
    says; a line saying nothing after it is left out."""
    return tuple(
        said
        for line in summary.splitlines()
        if (stripped := line.lstrip()).startswith(marker)
        and (said := stripped.removeprefix(marker).strip())
    )


def drop_concerns(summary: str) -> str:
    return "\n".join(line for line in summary.splitlines() if not line.lstrip().startswith(CONCERN))


def find_concerns(summaries: Sequence[str]) -> tuple[str, ...]:
    """The first :data:`MAX_CONCERNS` different concerns of a task's ``summaries``, in order,
    each cut to :data:`MAX_CONCERN_CHARACTERS`."""
    cut = (
        keep_head(concern, MAX_CONCERN_CHARACTERS, ELLIPSIS)
        for concern in find_marked_lines("\n".join(summaries), CONCERN)
    )
    return tuple(dict.fromkeys(cut))[:MAX_CONCERNS]
