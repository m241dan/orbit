"""The paths a batch names, on this machine: anchored where the batch file and its repository list
are, and what's at each, for the batch's rules to check."""

from pathlib import Path

from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.external.repository import git_top_level, workspace_fingerprint
from orbit.protocol.batches import BatchSpec
from orbit.protocol.clones import looks_like_url


def make_paths_absolute(spec: BatchSpec, batch_dir: Path, list_dir: Path) -> BatchSpec:
    """``spec`` with its relative entries made absolute from ``list_dir``, where its repository
    list is, and a relative hub from ``batch_dir``, where its batch file is; URLs, and
    entries with a scheme, stay as they are."""
    hub = None if spec.hub is None else str(_make_absolute(spec.hub, batch_dir))
    repos = tuple(
        entry if looks_like_url(entry) or "://" in entry else str(_make_absolute(entry, list_dir))
        for entry in spec.repos
    )
    return spec.model_copy(update={"repos": repos, "hub": hub})


def _make_absolute(path: str, base: Path) -> Path:
    """``path``, with ``~`` expanded, made absolute from ``base`` if it's relative."""
    return base.absolute() / Path(path).expanduser()


def read_path_facts(path: str) -> PathFacts:
    """What's at ``path``: nothing, something outside a git repository, or a repository, with
    its top level and fingerprint."""
    target = Path(path)
    resolved = str(target.resolve())
    if not target.exists():
        return PathFacts(kind="missing", resolved=resolved)
    top = git_top_level(path) if target.is_dir() else None
    if top is None:
        return PathFacts(kind="not_repository", resolved=resolved)
    return PathFacts(kind="repository", resolved=top, fingerprint=workspace_fingerprint(path))
