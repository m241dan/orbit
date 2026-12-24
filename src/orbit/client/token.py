from pathlib import Path

from orbit.client import messages
from orbit.wording import word_error


class TokenUnreadable(Exception):
    pass


def read_token(path: Path) -> str:
    """Raises :class:`TokenUnreadable` when the file at ``path`` can't be read or holds no token."""
    try:
        token = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise TokenUnreadable(
            messages.TOKEN_UNREADABLE.format(path=path, reason=word_error(exc))
        ) from None
    if not token:
        raise TokenUnreadable(messages.TOKEN_EMPTY.format(path=path))
    return token
