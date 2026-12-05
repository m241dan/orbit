"""Reading a batch file and its repository list on the TUI's machine, as ``orbit batch start``
reads them, with the list's paths made absolute from where the list is."""

import os
from pathlib import Path

from orbit.protocol.batches import BatchFileError, BatchSpec, read_batch


def read_batch_file(path: Path) -> BatchSpec | BatchFileError:
    """The batch the batch file at ``path`` describes, with its repository list's entries, or
    why it can't be read or is refused, as :func:`read_batch` reads it from the working
    directory."""
    return read_batch(str(path), os.getcwd(), _read_text, os.path.expanduser)


def _read_text(file: str) -> str:
    """The text of the file at ``file``."""
    return Path(file).read_text()
