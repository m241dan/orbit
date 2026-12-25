import os
import sqlite3
from contextlib import closing
from pathlib import Path

from orbit.agent.external.whole_files import replacing
from orbit.protocol.privacy import PRIVATE_FILE

WAL_FILE_ENDINGS = ("-wal", "-shm")


def is_database_file(target: Path, database: Path) -> bool:
    files = (database, *(database.with_name(database.name + end) for end in WAL_FILE_ENDINGS))
    return any(_same_file(target, path) for path in files)


def _same_file(target: Path, path: Path) -> bool:
    if target.resolve() == path.resolve():
        return True
    return target.exists() and path.exists() and os.path.samefile(target, path)


def copy_to(source: sqlite3.Connection, target: Path) -> None:
    """Back ``source`` up to ``target`` through a temporary file beside it, which replaces
    ``target`` only once the copy is whole and is removed if the copy fails."""
    with replacing(target, PRIVATE_FILE) as temporary, closing(sqlite3.connect(temporary)) as copy:
        source.backup(copy)
