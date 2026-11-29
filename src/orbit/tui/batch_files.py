"""Reading a batch file and its repository list on the TUI's machine, as ``orbit batch start``
reads them, with the list's paths made absolute from where the list is."""

import os
from pathlib import Path

from orbit.protocol.batches import (
    BatchFileError,
    BatchSpec,
    anchor_path,
    anchor_spec_paths,
    parse_batch_file,
    read_repos_path,
    refuse_unreadable,
)


def read_batch_file(path: Path) -> BatchSpec | BatchFileError:
    """The batch the batch file at ``path`` describes, with its repository list's entries, or
    why it can't be read or is refused; relative entries are made absolute from the list's
    directory, and a relative hub from the batch file's, ``~`` expanded in each."""
    file = path.expanduser().absolute()
    text = _read_text(file, "batch file")
    if isinstance(text, BatchFileError):
        return text
    repos_path = read_repos_path(text)
    if isinstance(repos_path, BatchFileError):
        return repos_path
    list_file = Path(anchor_path(repos_path, str(file.parent), os.path.expanduser))
    repos_text = _read_text(list_file, "repository list")
    if isinstance(repos_text, BatchFileError):
        return repos_text
    spec = parse_batch_file(text, repos_text)
    if isinstance(spec, BatchFileError):
        return spec
    return anchor_spec_paths(spec, str(file.parent), str(list_file.parent), os.path.expanduser)


def _read_text(file: Path, what: str) -> str | BatchFileError:
    """The text of ``file``, the ``what`` named in the error saying why it can't be read."""
    try:
        return file.read_text()
    except (OSError, UnicodeDecodeError) as exc:
        return refuse_unreadable(what, str(file), str(exc))
