"""The lines orbit adds to a repository's git exclude file, each block under its own header."""

from collections.abc import Collection, Sequence


def add_exclude_lines(
    lines: Sequence[str], header: str, paths: Collection[str]
) -> tuple[str, ...] | None:
    """The exclude file's ``lines`` with each of ``paths`` it lacks added, sorted, after them,
    under ``header`` unless it's already there; ``None`` when it holds every one, so nothing
    needs writing."""
    new = sorted(set(paths) - set(lines))
    if not new:
        return None
    heading = () if header in lines else (header,)
    return (*lines, *heading, *new)


def add_exclude_text(text: str | None, header: str, paths: Collection[str]) -> str | None:
    """The exclude file's ``text``, ``None`` for a missing file, with each of ``paths`` it lacks
    added as :func:`add_exclude_lines` adds them; ``None`` when nothing needs writing."""
    updated = add_exclude_lines(text.splitlines() if text is not None else [], header, paths)
    return None if updated is None else "\n".join(updated) + "\n"
