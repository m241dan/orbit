import ssl
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from orbit.agent.domain.server import (
    CertificateDates,
    LocalTls,
    ServerSettings,
    certificate_dates,
    local_candidates,
    local_hostname,
    missing_tls_key,
)
from orbit.agent.external import tls_messages
from orbit.protocol.privacy import is_too_open
from orbit.protocol.transport import is_loopback
from orbit.wording import word_os_error


class TlsError(Exception):
    pass


class LocalDiscoveryUnavailable(Exception):
    pass


def tls_warnings(settings: ServerSettings, now: datetime | None = None) -> tuple[str, ...]:
    """Raises :class:`TlsError` if ``orbit serve`` can't serve as ``settings`` say."""
    if not settings.secure:
        _check_plaintext(settings.host)
        return ()
    cert, key = _files(settings)
    if settings.mutual:
        assert settings.client_ca is not None
        _certificate(Path(settings.client_ca))
    _check_key(key)
    warnings = _check_dates(cert, now or datetime.now(UTC))
    _check_pair(cert, key)
    return warnings


def _check_plaintext(host: str) -> None:
    if not is_loopback(host):
        raise TlsError(tls_messages.NOT_LOOPBACK.format(host=host))


def _files(settings: ServerSettings) -> tuple[Path, Path]:
    missing = missing_tls_key(settings)
    if missing is not None:
        flag = missing.replace("_", "-")
        raise TlsError(tls_messages.MISSING_FILE.format(mode=settings.tls, key=missing, flag=flag))
    assert settings.cert is not None and settings.key is not None
    return Path(settings.cert), Path(settings.key)


def _check_key(path: Path) -> None:
    try:
        mode = path.stat().st_mode
        data = path.read_bytes()
    except OSError as exc:
        raise TlsError(_unreadable(path, word_os_error(exc))) from None
    if is_too_open(mode):
        raise TlsError(tls_messages.KEY_READABLE.format(path=path))
    try:
        load_pem_private_key(data, password=None)
    except ValueError, TypeError:
        raise TlsError(_unreadable(path, "not an unencrypted PEM private key")) from None


def _check_dates(path: Path, now: datetime) -> tuple[str, ...]:
    certificate = _certificate(path)
    start, end = certificate.not_valid_before_utc, certificate.not_valid_after_utc
    dates = {"cert": path, "not_before": _date(start), "not_after": _date(end)}
    match certificate_dates(start, end, now):
        case CertificateDates.EXPIRED:
            raise TlsError(tls_messages.EXPIRED.format(**dates))
        case CertificateDates.NOT_YET_VALID:
            raise TlsError(tls_messages.NOT_YET_VALID.format(**dates))
        case CertificateDates.EXPIRING:
            return (tls_messages.EXPIRING.format(**dates),)
        case _:
            return ()


def _certificate(path: Path) -> x509.Certificate:
    try:
        return x509.load_pem_x509_certificate(path.read_bytes())
    except OSError as exc:
        raise TlsError(_unreadable(path, word_os_error(exc))) from None
    except ValueError:
        raise TlsError(_unreadable(path, "not a PEM certificate")) from None


def _check_pair(cert: Path, key: Path) -> None:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(cert, key)
    except ssl.SSLError:
        raise TlsError(tls_messages.KEY_MISMATCH.format(key=key, cert=cert)) from None


def _unreadable(path: Path, reason: str) -> str:
    return tls_messages.UNREADABLE.format(path=path, reason=reason)


def _date(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def local_tls(settings: ServerSettings, base: Path) -> LocalTls:
    """Raises :class:`LocalDiscoveryUnavailable` if neither CA is set, or the certificate gives
    no name for this machine."""
    assert settings.cert is not None
    ca = settings.ca or settings.client_ca
    if ca is None:
        raise LocalDiscoveryUnavailable(tls_messages.LOCAL_NO_CA.format(cert=settings.cert))
    cert = Path(settings.cert)
    hostname = local_hostname(settings.host, _certificate_names(_certificate(cert)))
    if hostname is None:
        names = ", ".join(local_candidates(settings.host))
        message = tls_messages.LOCAL_NO_HOSTNAME.format(cert=cert, names=names)
        raise LocalDiscoveryUnavailable(message)
    return LocalTls(mutual=settings.mutual, ca=str(base / ca), hostname=hostname)


def _certificate_names(certificate: x509.Certificate) -> tuple[str, ...]:
    try:
        names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return ()
    addresses = names.get_values_for_type(x509.IPAddress)
    return (*names.get_values_for_type(x509.DNSName), *(str(a) for a in addresses))
