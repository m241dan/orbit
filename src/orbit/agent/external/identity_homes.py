"""Each identity's runtime state, under ``<state>/homes/<identity>/<runtime>/``: the directories
and empty files its binds need, owner-only, and, while it holds no login, a copy of orbit's own
user's login files for the runtime, left in place where they are. What a file holds is never
logged, traced or put in an error."""

import asyncio
import os
import shutil
import tempfile
from pathlib import Path

from orbit.agent.application.ports import IdentityStateFailed
from orbit.agent.domain.mounts import StateLayout, find_identity_root, find_state_layout

PRIVATE_FILE = 0o600
"""The mode of every file in an identity's state."""

PRIVATE_DIRECTORY = 0o700
"""The mode of every directory of an identity's state."""


class IdentityHomes:
    """The runtime states of identities under orbit's state directory ``state_dir``, seeded from
    the home of orbit's own user, ``own_home``."""

    def __init__(self, state_dir: Path, own_home: Path) -> None:
        self._state_dir = state_dir
        self._own_home = own_home

    async def prepare(self, identity: str, runtime: str) -> str:
        """The root of ``identity``'s runtime state, with what ``runtime`` keeps there made and,
        while it holds no login, seeded from orbit's own user's; a login file orbit's user
        doesn't have stays missing.

        Raises :class:`IdentityStateFailed` when it can't be made or seeded.
        """
        return await asyncio.to_thread(self._prepare, identity, runtime)

    def _prepare(self, identity: str, runtime: str) -> str:
        """What :meth:`prepare` returns, made in this thread."""
        root = Path(find_identity_root(str(self._state_dir), identity))
        layout = find_state_layout(runtime)
        try:
            state = _make_private_directories(self._state_dir, root / runtime)
            if not (state / layout.login).exists():
                _copy_seeds(self._own_home, state, layout)
            _make_bind_sources(state, layout)
        except OSError as error:
            raise IdentityStateFailed(
                f"Couldn't prepare {identity}'s {runtime} state in {root}: {error.strerror}"
            ) from None
        return str(root)


def _make_private_directories(base: Path, path: Path) -> Path:
    """``path``, under the existing ``base``, with each directory from ``base`` down made
    owner-only if it has to be made."""
    parts = path.relative_to(base).parts
    for directory in (base.joinpath(*parts[:end]) for end in range(1, len(parts) + 1)):
        if not directory.is_dir():
            directory.mkdir(mode=PRIVATE_DIRECTORY)
            os.chmod(directory, PRIVATE_DIRECTORY)
    return path


def _copy_seeds(own_home: Path, state: Path, layout: StateLayout) -> None:
    """Copy into ``state`` each of ``layout``'s seeds that ``own_home`` has, owner-only."""
    for seed in layout.seeds:
        source = own_home / seed.source
        if source.is_file():
            target = state / seed.target
            _make_private_directories(state, target.parent)
            _copy_private(source, target)


def _copy_private(source: Path, target: Path) -> None:
    """Copy the file ``source`` to ``target``, owner-only, replacing it once whole."""
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with open(descriptor, "wb") as copy, open(source, "rb") as original:
            shutil.copyfileobj(original, copy)
        os.chmod(temporary, PRIVATE_FILE)
        os.replace(temporary, target)
    finally:
        # Gone once it has replaced the target; left only by a copy that failed.
        Path(temporary).unlink(missing_ok=True)


def _make_bind_sources(state: Path, layout: StateLayout) -> None:
    """Make ``layout``'s directories and empty placeholder files in ``state`` that aren't there
    yet, owner-only."""
    for directory in layout.directories:
        _make_private_directories(state, state / directory)
    for placeholder in layout.placeholders:
        path = state / placeholder
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, PRIVATE_FILE))
            os.chmod(path, PRIVATE_FILE)
