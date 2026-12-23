import ssl
from urllib.parse import urlsplit

from websockets.exceptions import InvalidMessage

from orbit.client import messages

_UNTRUSTED_CHAIN_VERIFY_CODES = frozenset({2, 18, 19, 20, 21})
_HOST_MISMATCH_VERIFY_CODES = frozenset({62, 64})
_PLAINTEXT_READ_AS_TLS_REASONS = frozenset(
    {"WRONG_VERSION_NUMBER", "RECORD_LAYER_FAILURE", "HTTP_REQUEST"}
)


def handshake_failure(
    url: str, error: Exception, certified: bool = False, linked: bool = False
) -> str | None:
    """What to tell the user about ``error``, raised opening a connection to ``url``, if it would
    recur on retrying; none if it may pass."""
    if isinstance(error, ssl.SSLCertVerificationError):
        return _unverified(url, error)
    if isinstance(error, ssl.SSLError):
        return (
            messages.NOT_TLS.format(url=url)
            if error.reason in _PLAINTEXT_READ_AS_TLS_REASONS
            else None
        )
    return _unanswered(url, certified, linked) if _closed_unanswered(error) else None


def _unverified(url: str, error: ssl.SSLCertVerificationError) -> str:
    if error.verify_code in _HOST_MISMATCH_VERIFY_CODES:
        return messages.HOSTNAME_MISMATCH.format(url=url, host=urlsplit(url).hostname)
    if error.verify_code in _UNTRUSTED_CHAIN_VERIFY_CODES:
        return messages.UNKNOWN_CA.format(url=url)
    return messages.CERTIFICATE_INVALID.format(url=url, reason=error.verify_message)


def _unanswered(url: str, certified: bool, linked: bool) -> str | None:
    if linked:
        return None
    if urlsplit(url).scheme == "ws":
        return messages.SPEAKS_TLS.format(url=url)
    refused = messages.CLIENT_CERT_REJECTED if certified else messages.CLIENT_CERT_REQUIRED
    return refused.format(url=url)


def _closed_unanswered(error: Exception) -> bool:
    return isinstance(error, InvalidMessage) and isinstance(error.__cause__, EOFError)
