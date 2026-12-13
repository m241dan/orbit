"""A repository's git exclude file, read and written whole by the adapters that add lines to it."""

from collections.abc import Collection
from pathlib import Path

from orbit.agent.domain.exclude_lines import add_exclude_text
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
        text = exclude.read_text(encoding="utf-8") if exclude.exists() else None
        updated = add_exclude_text(text, header, paths)
        if updated is not None:
            write_whole(exclude, updated)
    except (OSError, UnicodeDecodeError) as error:
        raise ExcludeFailed(str(error)) from error
