import ssl
from pathlib import Path
from urllib.parse import urlsplit

from orbit.client import messages
from orbit.protocol.privacy import is_too_open
from orbit.protocol.transport import is_loopback
from orbit.wording import word_os_error


class CaUnreadable(Exception):
    pass


class ClientCertUnusable(Exception):
    pass


class PlaintextRefused(Exception):
    pass


def client_ssl_context(
    ca: Path | None, cert: Path | None = None, key: Path | None = None
) -> ssl.SSLContext:
    """A context that always verifies the control plane, trusting ``ca`` or else the system's CAs,
    and shows the client certificate at ``cert`` with ``key``, if given. Raises
    :class:`CaUnreadable` if ``ca`` can't be used, and :class:`ClientCertUnusable` if only one of
    ``cert`` and ``key`` is given, others can read the key, or they can't be read or don't match."""
    try:
        context = ssl.create_default_context(cafile=ca)
    except OSError as exc:
        reason = word_os_error(exc)
        raise CaUnreadable(messages.CA_UNREADABLE.format(path=ca, reason=reason)) from None
    if cert is not None or key is not None:
        _load_client_certificate(context, cert, key)
    return context


def _load_client_certificate(context: ssl.SSLContext, cert: Path | None, key: Path | None) -> None:
    if cert is None or key is None:
        given = "--cert" if key is None else "--key"
        raise ClientCertUnusable(messages.CERT_WITHOUT_KEY.format(given=given))
    try:
        _check_key(key)
        context.load_cert_chain(cert, key)
    except OSError as exc:
        reason = word_os_error(exc)
        message = messages.CLIENT_CERT_UNREADABLE.format(cert=cert, key=key, reason=reason)
        raise ClientCertUnusable(message) from None


def _check_key(path: Path) -> None:
    if is_too_open(path.stat().st_mode):
        raise ClientCertUnusable(messages.KEY_READABLE.format(path=path))


def refuse_plaintext(url: str) -> None:
    """Raises :class:`PlaintextRefused` when ``url`` is a ``ws://`` URL to a host beyond loopback,
    which would carry the token unencrypted."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme == "ws" and not is_loopback(host):
        raise PlaintextRefused(messages.PLAINTEXT_NOT_LOOPBACK.format(url=url, host=host))
