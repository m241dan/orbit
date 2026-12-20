"""The token a frontend shows ``orbit serve`` to connect: ``token`` in the config directory,
made on first use and readable by its owner alone."""

import secrets
from enum import Enum
from pathlib import Path

from orbit.agent.external.whole_files import create_private, write_private
from orbit.protocol.privacy import can_others_write, is_too_open

TOKEN_FILE = "token"
TOKEN_BYTES = 32


class TokenError(Exception):
    """The token file can't be used; the message names it and says why."""


class TokenOutcome(Enum):
    """What making sure of the token did: made a new one, or kept the one the file held."""

    MADE = "made"
    KEPT = "kept"


class TokenFile:
    """The token in ``config_dir``, which grants full control of the control plane."""

    def __init__(self, config_dir: Path) -> None:
        self.path = config_dir / TOKEN_FILE

    def token(self) -> str:
        """The token in the file, made with random bytes first if there's no file.

        Raises :class:`TokenError` if the directory can be written by others, the file can be
        read by others, is empty, or can't be read or written.
        """
        return self._read_or_create()[1]

    def ensure(self) -> TokenOutcome:
        """Make the token as :meth:`token` does, returning whether this call made it or kept
        the one the file held, another writer's included; raises :class:`TokenError` where
        :meth:`token` does."""
        return self._read_or_create()[0]

    def _read_or_create(self) -> tuple[TokenOutcome, str]:
        """Read the token in the file, or make one first if there's no file, returning whether
        it was made or kept, and the token; raises :class:`TokenError` as :meth:`token` says."""
        self._check_directory()
        try:
            mode = self.path.stat().st_mode
        except FileNotFoundError:
            return self._create()
        except OSError as exc:
            raise TokenError(f"Can't read the token file {self.path}: {exc}") from None
        if is_too_open(mode):
            raise TokenError(
                f"The token file {self.path} can be read by others; run chmod 600 {self.path}."
            )
        return TokenOutcome.KEPT, self._read()

    def _check_directory(self) -> None:
        """Raises :class:`TokenError` if others could replace the file, by writing its directory,
        or if the directory can't be looked at; a directory not made yet passes."""
        directory = self.path.parent
        try:
            mode = directory.stat().st_mode
        except FileNotFoundError:
            return
        except OSError as exc:
            raise TokenError(f"Can't read the token file {self.path}: {exc}") from None
        if can_others_write(mode):
            raise TokenError(
                f"The token file's directory {directory} can be written by others;"
                f" run chmod 700 {directory}."
            )

    def _read(self) -> str:
        """The token the file holds; raises :class:`TokenError` if it holds none."""
        try:
            token = self.path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as exc:
            raise TokenError(f"Can't read the token file {self.path}: {exc}") from None
        if not token:
            raise TokenError(f"The token file {self.path} is empty; delete it to make a new one.")
        return token

    def rotate(self) -> None:
        """Replace the token in the file with a new one, made with random bytes, whole or not at
        all; raises :class:`TokenError` if the directory can be written by others or the file
        can't be written."""
        self._check_directory()
        self._write_new()

    def _write_new(self) -> None:
        """Write a new token to the file, whole or not at all; raises :class:`TokenError` if it
        can't be."""
        token = secrets.token_urlsafe(TOKEN_BYTES)
        try:
            write_private(self.path, token + "\n")
        except OSError as exc:
            raise TokenError(f"Can't write the token file {self.path}: {exc}") from None

    def _create(self) -> tuple[TokenOutcome, str]:
        """Write a new token unless another writer made the file first; ``MADE`` and the token
        written, or ``KEPT`` and the token the file holds; raises :class:`TokenError` if neither
        can be."""
        try:
            create_private(self.path, secrets.token_urlsafe(TOKEN_BYTES) + "\n")
        except FileExistsError:
            return TokenOutcome.KEPT, self._read()
        except OSError as exc:
            raise TokenError(f"Can't write the token file {self.path}: {exc}") from None
        return TokenOutcome.MADE, self._read()
