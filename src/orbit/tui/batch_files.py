"""Reading a batch file and its repository list on the TUI's machine, as ``orbit batch start``
reads them, with the list's paths made absolute from where the list is."""

from pathlib import Path

from orbit.protocol.batches import (
    BatchFileError,
    BatchProblem,
    BatchSpec,
    classify_entry,
    parse_batch_file,
    read_repos_path,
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
    list_file = _make_absolute(repos_path, file.parent)
    repos_text = _read_text(list_file, "repository list")
    if isinstance(repos_text, BatchFileError):
        return repos_text
    spec = parse_batch_file(text, repos_text)
    if isinstance(spec, BatchFileError):
        return spec
    return _make_paths_absolute(spec, file.parent, list_file.parent)


def _read_text(file: Path, what: str) -> str | BatchFileError:
    """The text of ``file``, the ``what`` named in the error saying why it can't be read."""
    try:
        return file.read_text()
    except (OSError, UnicodeDecodeError) as exc:
        problem = BatchProblem(severity="error", message=f"Can't read the {what} {file}: {exc}")
        return BatchFileError(kind="invalid", problems=(problem,))


def _make_paths_absolute(spec: BatchSpec, batch_dir: Path, list_dir: Path) -> BatchSpec:
    """``spec`` with its relative path entries made absolute from ``list_dir`` and a relative
    hub from ``batch_dir``; URLs, and entries with a scheme, stay as they are."""
    hub = None if spec.hub is None else str(_make_absolute(spec.hub, batch_dir))
    repos = tuple(
        str(_make_absolute(entry, list_dir)) if classify_entry(entry) == "path" else entry
        for entry in spec.repos
    )
    return spec.model_copy(update={"repos": repos, "hub": hub})


def _make_absolute(path: str, base: Path) -> Path:
    """``path``, with ``~`` expanded, made absolute from the absolute ``base`` if relative."""
    return base / Path(path).expanduser()
