"""A repository's git exclude file, read and written whole by the adapters that add lines to it."""

from collections.abc import Collection
from pathlib import Path

from orbit.agent.domain.exclude_lines import add_exclude_lines
from orbit.agent.external.whole_files import write_whole


class ExcludeFailed(Exception):
    """The exclude file couldn't be read or written; the message is the cause's."""


def add_excludes(exclude: Path, header: str, paths: Collection[str]) -> None:
    """Add ``paths`` to the git exclude file ``exclude``, once each, under ``header``, making it
    if it's missing and leaving it untouched when it holds them all.

    Raises ``ExcludeFailed`` when it can't be read or written.
    """
    try:
        exclude.parent.mkdir(exist_ok=True)
        lines = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
        updated = add_exclude_lines(lines, header, paths)
        if updated is not None:
            write_whole(exclude, "\n".join(updated) + "\n")
    except (OSError, UnicodeDecodeError) as error:
        raise ExcludeFailed(str(error)) from error
