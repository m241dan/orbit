from pathlib import Path

from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.external.repository import git_top_level, workspace_fingerprint


def read_path_facts(path: str) -> PathFacts:
    target = Path(path)
    resolved = str(target.resolve())
    if not target.exists():
        return PathFacts(kind="missing", resolved=resolved)
    top = git_top_level(path) if target.is_dir() else None
    if top is None:
        return PathFacts(kind="not_repository", resolved=resolved)
    return PathFacts(kind="repository", resolved=top, fingerprint=workspace_fingerprint(path))
