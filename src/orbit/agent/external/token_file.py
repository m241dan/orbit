import secrets
from enum import Enum
from pathlib import Path

from orbit.agent.external.whole_files import create_private, write_private
from orbit.protocol.privacy import can_others_write, is_too_open
from orbit.wording import word_os_error

TOKEN_FILE = "token"
TOKEN_BYTES = 32


class TokenError(Exception):
    pass


class TokenOutcome(Enum):
    MADE = "made"
    KEPT = "kept"


class TokenFile:
    def __init__(self, config_dir: Path) -> None:
        self.path = config_dir / TOKEN_FILE

    def token(self) -> str:
        """Raises :class:`TokenError` if the directory can be written by others, the file can be
        read by others, is empty, or can't be read or written."""
        return self._read_or_create()[1]

    def ensure(self) -> TokenOutcome:
        """Make the token as :meth:`token` does; ``KEPT`` when another writer made it first.
        Raises :class:`TokenError` where :meth:`token` does."""
        return self._read_or_create()[0]

    def _read_or_create(self) -> tuple[TokenOutcome, str]:
        self._check_directory()
        try:
            mode = self.path.stat().st_mode
        except FileNotFoundError:
            return self._create()
        except OSError as exc:
            raise TokenError(_word_unreadable(self.path, word_os_error(exc))) from None
        if is_too_open(mode):
            raise TokenError(
                f"The token file {self.path} can be read by others; run chmod 600 {self.path}."
            )
        return TokenOutcome.KEPT, self._read()

    def _check_directory(self) -> None:
        directory = self.path.parent
        try:
            mode = directory.stat().st_mode
        except FileNotFoundError:
            return
        except OSError as exc:
            raise TokenError(_word_unreadable(self.path, word_os_error(exc))) from None
        if can_others_write(mode):
            raise TokenError(
                f"The token file's directory {directory} can be written by others;"
                f" run chmod 700 {directory}."
            )

    def _read(self) -> str:
        try:
            token = self.path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise TokenError(_word_unreadable(self.path, word_os_error(exc))) from None
        except UnicodeDecodeError:
            raise TokenError(_word_unreadable(self.path, "it isn't UTF-8")) from None
        if not token:
            raise TokenError(f"The token file {self.path} is empty; delete it to make a new one.")
        return token

    def rotate(self) -> None:
        """Replace the token, whole or not at all. Raises :class:`TokenError` if the directory can
        be written by others or the file can't be written."""
        self._check_directory()
        self._write_new()

    def _write_new(self) -> None:
        token = secrets.token_urlsafe(TOKEN_BYTES)
        try:
            write_private(self.path, token + "\n")
        except OSError as exc:
            raise TokenError(_word_unwritable(self.path, word_os_error(exc))) from None

    def _create(self) -> tuple[TokenOutcome, str]:
        try:
            create_private(self.path, secrets.token_urlsafe(TOKEN_BYTES) + "\n")
        except FileExistsError:
            return TokenOutcome.KEPT, self._read()
        except OSError as exc:
            raise TokenError(_word_unwritable(self.path, word_os_error(exc))) from None
        return TokenOutcome.MADE, self._read()


def _word_unreadable(path: Path, reason: str) -> str:
    return f"Can't read the token file {path}: {reason}"


def _word_unwritable(path: Path, reason: str) -> str:
    return f"Can't write the token file {path}: {reason}"
