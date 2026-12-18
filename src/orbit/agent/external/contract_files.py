"""The files of each version of a pair's contract, written once into orbit's state directory at
``<state>/contracts/<contract-id>/<version>/``, for the paired tasks' containers to mount
read-only."""

import asyncio
import errno
import os
import shutil
import tempfile
from pathlib import Path

from orbit.agent.application.ports import ContractFilesFailed
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.path_segments import is_path_segment
from orbit.agent.external.whole_files import create_whole

CONTRACTS_DIR = "contracts"
"""The directory of orbit's state directory holding the contracts' files."""


class ContractFiles:
    """Writes each version of a contract's files under ``root``, ``<state>/contracts``: once,
    into a directory of their own, never over one already written. Each write stages the files
    beside it and moves them in whole, so a reader never sees half of them."""

    def __init__(self, root: Path) -> None:
        self._root = root

    async def write(self, contract: Contract) -> str:
        """The directory holding ``contract``'s files, written now unless an earlier call
        wrote them, in which case they're left as they are. Raises
        :class:`ContractFilesFailed` when they can't be written, or a path would leave the
        directory, through a symlink or otherwise."""
        return await asyncio.to_thread(self._write, contract)

    def _write(self, contract: Contract) -> str:
        """Write ``contract``'s files as :meth:`write` does, on this thread."""
        directory = self._root / contract.id / str(contract.version)
        if not is_path_segment(contract.id):
            raise ContractFilesFailed(f"The contract id {contract.id!r} isn't a plain name.")
        try:
            parent = self._make_parent(contract.id)
            staging = Path(tempfile.mkdtemp(prefix=".writing-", dir=parent))
            try:
                _write_files(staging, contract)
                return _move_in(staging, directory)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
        except OSError as error:
            message = f"Couldn't write the contract's files in {directory}: {error}"
            raise ContractFilesFailed(message) from error

    def _make_parent(self, contract_id: str) -> Path:
        """The directory of the contract ``contract_id``'s versions, made if it's missing.
        Raises ``OSError`` when it lies through a symlink."""
        parent = self._root / contract_id
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if parent.resolve() != self._root.resolve() / contract_id:
            raise OSError(errno.ELOOP, "it lies through a symlink")
        return parent


def _write_files(staging: Path, contract: Contract) -> None:
    """Write ``contract``'s files into the new directory ``staging``. Raises ``OSError`` when
    one can't be written, or its path would leave ``staging``; as nothing but this writes
    there, no symlink inside it can lead out."""
    for path, text in contract.files.items():
        target = Path(os.path.normpath(staging / path))
        if not target.is_relative_to(staging) or target == staging:
            raise OSError(errno.EXDEV, f"{path!r} would leave the contract's directory")
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        create_whole(target, text)


def _move_in(staging: Path, directory: Path) -> str:
    """``directory``, ``staging`` moved there, or left where it is if an earlier write filled
    it. Raises ``OSError`` when it can't be moved for another reason."""
    try:
        staging.rename(directory)
    except OSError as error:
        if error.errno not in (errno.EEXIST, errno.ENOTEMPTY):
            raise
    return str(directory)
