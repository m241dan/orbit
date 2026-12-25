import io
import ipaddress
import os
import re
import tarfile
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from orbit.agent.application.ports import CertificateError, KeyType
from orbit.agent.domain.certificate_list import CertificateKind, ListedCertificate
from orbit.agent.domain.certificate_names import list_server_names
from orbit.agent.domain.client_bundle import BundledFile, client_bundle
from orbit.agent.domain.server import client_fingerprint
from orbit.agent.external.whole_files import replacing, write_whole
from orbit.protocol.privacy import PRIVATE_DIRECTORY, PRIVATE_FILE
from orbit.wording import ELLIPSIS, keep_head_bytes, word_os_error

type PrivateKey = ed25519.Ed25519PrivateKey | ec.EllipticCurvePrivateKey

type IssuedPair = tuple[x509.Certificate, PrivateKey]

CA_DAYS = 3650

CERTIFICATE_DAYS = 365

READABLE_BY_ALL = 0o644

NOT_A_NAME = (
    "Can't make a certificate for \"{name}\": it's neither a hostname nor an IP address. Give"
    " names such as orbit.example.com or 10.0.0.5, an internationalized name in its xn-- form."
)
CANT_WRITE = (
    "Can't write {path}: {reason}. Check that you can write to {directory}, or give another"
    " config directory with --config-dir."
)
CANT_MAKE = "Can't make {path}: {reason}. Check that you can write to {directory}."
CANT_MOVE = "Can't move {path} to {old}: {reason}. Check that you can write to {directory}."
CANT_READ = "Can't read {path}: {reason}. Check that you can read it."
NOT_A_CERTIFICATE = (
    "Can't read {path}: it isn't a certificate in PEM. Put back the one orbit certs wrote there,"
    " or move it away."
)
NOT_A_CA_KEY = (
    "Can't read {path}: it isn't an Ed25519 or ECDSA private key in PEM without a passphrase."
    " Pass --ca-key with the CA's key in that form."
)
NOT_THE_CA_KEY = "{key} isn't the key of the CA at {ca}; pass --ca-key with the CA's own key."
NO_CA = "There's no CA certificate at {path}; make a CA with orbit certs init."
NO_CA_KEY = "The CA's key isn't at {path}; pass --ca-key with where it is."
NO_SERVER = (
    "There's no server certificate at {path} to name the server in the bundle's URL; pass --url"
    " with the URL clients connect to, or make one with orbit certs server."
)
NO_SERVER_TO_KEEP = (
    "There's no server certificate at {path} to keep the names of; make one with orbit certs"
    " server and the names it should hold, without --keep."
)
CANT_WRITE_BUNDLE = "Can't write {path}: {reason}. Check that you can write to {directory}."
NOT_A_CLIENT_NAME = (
    'Can\'t name a client "{name}": its files are named for it, so give up to 64 letters,'
    " digits, dots, dashes and underscores, starting with a letter or digit and not ending in"
    " -key, such as laptop; laptop-key.pem is laptop's key, so a client named laptop-key would"
    " share it."
)

_DNS_LABEL = r"[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9_])?"
_HOSTNAME = re.compile(rf"(?:\*\.)?{_DNS_LABEL}(?:\.{_DNS_LABEL})*\.?")
_MAX_DNS_HOSTNAME_CHARACTERS = 253
_MAX_X509_COMMON_NAME_BYTES = 64
_CLIENT_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}(?<!-[Kk][Ee][Yy])")

_CA_USAGE_STRICT_VERIFICATION_WANTS = x509.KeyUsage(
    digital_signature=False,
    content_commitment=False,
    key_encipherment=False,
    data_encipherment=False,
    key_agreement=False,
    key_cert_sign=True,
    crl_sign=True,
    encipher_only=False,
    decipher_only=False,
)
_SIGNING_USAGE_STRICT_VERIFICATION_WANTS = x509.KeyUsage(
    digital_signature=True,
    content_commitment=False,
    key_encipherment=False,
    data_encipherment=False,
    key_agreement=False,
    key_cert_sign=False,
    crl_sign=False,
    encipher_only=False,
    decipher_only=False,
)


def make_ca(
    hostname: str, key_type: KeyType = "ed25519", days: int = CA_DAYS
) -> tuple[x509.Certificate, PrivateKey]:
    key = _new_key(key_type)
    name = _name(_ca_name(hostname))
    certificate = (
        _builder(name, name, key, days)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_CA_USAGE_STRICT_VERIFICATION_WANTS, critical=True)
        .sign(key, _hash(key))
    )
    return certificate, key


def issue_server(
    ca: x509.Certificate,
    ca_key: PrivateKey,
    names: Sequence[str],
    key_type: KeyType = "ed25519",
    days: int = CERTIFICATE_DAYS,
) -> tuple[x509.Certificate, PrivateKey]:
    """Raises :class:`CertificateError` if one of ``names`` is neither a hostname nor an IP
    address."""
    alternatives = x509.SubjectAlternativeName([_alternative(n) for n in list_server_names(names)])
    key = _new_key(key_type)
    certificate = (
        _leaf(ca, ca_key, key, names[0], days)
        .add_extension(alternatives, critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(ca_key, _hash(ca_key))
    )
    return certificate, key


def issue_client(
    ca: x509.Certificate,
    ca_key: PrivateKey,
    name: str,
    key_type: KeyType = "ed25519",
    days: int = CERTIFICATE_DAYS,
) -> tuple[x509.Certificate, PrivateKey]:
    key = _new_key(key_type)
    certificate = (
        _leaf(ca, ca_key, key, name, days)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .sign(ca_key, _hash(ca_key))
    )
    return certificate, key


def fingerprint(certificate: x509.Certificate) -> str:
    return client_fingerprint(certificate.public_bytes(serialization.Encoding.DER))


def certificate_pem(certificate: x509.Certificate) -> str:
    return certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


def key_pem(key: PrivateKey) -> str:
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return pem.decode("ascii")


def write_bundle(path: Path, files: Iterable[BundledFile]) -> None:
    """Write a tar of ``files`` to ``path``, whole or not at all, readable by its owner alone.
    Raises :class:`CertificateError` if it can't be written."""
    mtime = int(datetime.now(UTC).timestamp())
    try:
        with replacing(path, PRIVATE_FILE) as temporary, temporary.open("wb") as tar:
            with tarfile.open(fileobj=tar, mode="w") as archive:
                for file in files:
                    _add(archive, file, mtime)
            tar.flush()
            os.fsync(tar.fileno())
    except OSError as exc:
        reason = word_os_error(exc)
        directory = path.absolute().parent
        message = CANT_WRITE_BUNDLE.format(path=path, reason=reason, directory=directory)
        raise CertificateError(message) from None


def _add(archive: tarfile.TarFile, file: BundledFile, mtime: int) -> None:
    data = file.text.encode("utf-8")
    member = tarfile.TarInfo(file.name)
    member.size = len(data)
    member.mode = PRIVATE_FILE if file.private else READABLE_BY_ALL
    member.mtime = mtime
    archive.addfile(member, io.BytesIO(data))


def read_certificate(path: Path) -> x509.Certificate:
    """Raises :class:`CertificateError` if the file at ``path`` can't be read or isn't a
    certificate in PEM."""
    try:
        return x509.load_pem_x509_certificate(_read(path))
    except ValueError:
        raise CertificateError(NOT_A_CERTIFICATE.format(path=path)) from None


def _listed(kind: CertificateKind, path: Path) -> ListedCertificate:
    certificate = read_certificate(path)
    return ListedCertificate(
        kind=kind,
        name=path.stem if kind == "client" else _common_name(certificate),
        not_before=certificate.not_valid_before_utc,
        not_after=certificate.not_valid_after_utc,
        fingerprint=fingerprint(certificate),
        names=_alternative_names(certificate),
    )


def _common_name(certificate: x509.Certificate) -> str:
    common_names = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if not common_names:
        return certificate.subject.rfc4514_string()
    return str(common_names[0].value)


def _alternative_names(certificate: x509.Certificate) -> tuple[str, ...]:
    try:
        extension = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName)
    except x509.ExtensionNotFound:
        return ()
    return tuple(str(name.value) for name in extension.value)


def _read_ca_key(path: Path) -> PrivateKey:
    pem = _read(path)
    try:
        key = serialization.load_pem_private_key(pem, password=None)
    except ValueError, TypeError:
        raise CertificateError(NOT_A_CA_KEY.format(path=path)) from None
    if not isinstance(key, ed25519.Ed25519PrivateKey | ec.EllipticCurvePrivateKey):
        raise CertificateError(NOT_A_CA_KEY.format(path=path))
    return key


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        reason = word_os_error(exc)
        raise CertificateError(CANT_READ.format(path=path, reason=reason)) from None


def _alternative(name: str) -> x509.GeneralName:
    try:
        return x509.IPAddress(ipaddress.ip_address(name))
    except ValueError:
        pass
    if len(name.removesuffix(".")) > _MAX_DNS_HOSTNAME_CHARACTERS or not _HOSTNAME.fullmatch(name):
        raise CertificateError(NOT_A_NAME.format(name=name))
    return x509.DNSName(name)


def _new_key(key_type: KeyType) -> PrivateKey:
    if key_type == "p256":
        return ec.generate_private_key(ec.SECP256R1())
    return ed25519.Ed25519PrivateKey.generate()


def _hash(key: PrivateKey) -> hashes.SHA256 | None:
    return None if isinstance(key, ed25519.Ed25519PrivateKey) else hashes.SHA256()


def _ca_name(hostname: str) -> str:
    room = _MAX_X509_COMMON_NAME_BYTES - len("orbit CA ()")
    return f"orbit CA ({_shortened(hostname, room)})"


def _name(common_name: str) -> x509.Name:
    shortened = _shortened(common_name, _MAX_X509_COMMON_NAME_BYTES)
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, shortened)])


def _shortened(text: str, room: int) -> str:
    return keep_head_bytes(text, room, ELLIPSIS)


def _builder(
    subject: x509.Name, issuer: x509.Name, key: PrivateKey, days: int
) -> x509.CertificateBuilder:
    now = datetime.now(UTC).replace(microsecond=0)
    public_key = key.public_key()
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
    )


def _leaf(
    ca: x509.Certificate, ca_key: PrivateKey, key: PrivateKey, common_name: str, days: int
) -> x509.CertificateBuilder:
    issuer = x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key())
    return (
        _builder(_name(common_name), ca.subject, key, days)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(_SIGNING_USAGE_STRICT_VERIFICATION_WANTS, critical=True)
        .add_extension(issuer, critical=False)
    )


class CertsDir:
    def __init__(self, config_dir: Path) -> None:
        self.path = config_dir / "certs"
        self.ca = self.path / "ca.pem"
        self.ca_key = self.path / "ca-key.pem"
        self.server = self.path / "server.pem"
        self.server_key = self.path / "server-key.pem"

    def client(self, name: str) -> Path:
        """Raises :class:`CertificateError` if ``name`` isn't a safe file name."""
        return self._client_file(name, f"{name}.pem")

    def client_key(self, name: str) -> Path:
        """Raises :class:`CertificateError` if ``name`` isn't a safe file name."""
        return self._client_file(name, f"{name}-key.pem")

    def _client_file(self, name: str, file_name: str) -> Path:
        if not _CLIENT_FILE_NAME.fullmatch(name):
            raise CertificateError(NOT_A_CLIENT_NAME.format(name=name))
        return self.path / "clients" / file_name

    def listed(self) -> tuple[ListedCertificate, ...]:
        """The certificates in ``certs`` there are, not those set aside. Raises
        :class:`CertificateError` if one can't be read or isn't a certificate in PEM."""
        found: list[tuple[CertificateKind, Path]] = [("CA", self.ca), ("server", self.server)]
        found += [("client", path) for path in self._client_certificates()]
        return tuple(_listed(kind, path) for kind, path in found if path.exists())

    def _client_certificates(self) -> list[Path]:
        files = (self.path / "clients").glob("*.pem")
        return sorted(path for path in files if not path.name.endswith("-key.pem"))

    def read_server_name(self) -> str:
        """The first name the server certificate holds, whole where its common name may be cut
        short. Raises :class:`CertificateError` if there's none, or it can't be read or isn't a
        certificate in PEM."""
        certificate = self._read_server(NO_SERVER)
        names = _alternative_names(certificate)
        return names[0] if names else _common_name(certificate)

    def read_server_names(self) -> tuple[str, ...]:
        """Raises :class:`CertificateError` if there's no server certificate, or it can't be read or
        isn't a certificate in PEM."""
        return _alternative_names(self._read_server(NO_SERVER_TO_KEEP))

    def _read_server(self, missing: str) -> x509.Certificate:
        if not self.server.exists():
            raise CertificateError(missing.format(path=self.server))
        return read_certificate(self.server)

    def has_file(self, path: Path) -> bool:
        return path.exists()

    def read_fingerprint(self, path: Path) -> str:
        """Raises :class:`CertificateError` if the file at ``path`` can't be read or isn't a
        certificate in PEM."""
        return fingerprint(read_certificate(path))

    def make_ca(self, hostname: str, key_type: KeyType) -> IssuedPair:
        return make_ca(hostname, key_type)

    def issue_server(
        self, issuer: IssuedPair, names: Sequence[str], key_type: KeyType, days: int
    ) -> IssuedPair:
        return issue_server(*issuer, names, key_type, days)

    def issue_client(
        self, issuer: IssuedPair, name: str, key_type: KeyType, days: int
    ) -> IssuedPair:
        return issue_client(*issuer, name, key_type, days)

    def fingerprint(self, issued: IssuedPair) -> str:
        return fingerprint(issued[0])

    def write_pair(self, certificate: Path, key: Path, issued: IssuedPair) -> None:
        """Write the key of ``issued`` to ``key``, then its certificate to ``certificate``. Raises
        :class:`CertificateError` if either can't be written."""
        self.write_key(key, issued[1])
        self.write(certificate, issued[0])

    def write_client_bundle(
        self, path: Path, name: str, issuer: IssuedPair, issued: IssuedPair, url: str
    ) -> None:
        """Raises :class:`CertificateError` if the bundle can't be written."""
        pems = (certificate_pem(issuer[0]), certificate_pem(issued[0]), key_pem(issued[1]))
        write_bundle(path, client_bundle(name, *pems, url))

    def issuer(self, key: Path | None = None) -> IssuedPair:
        """The CA in ``certs`` and its key, read from ``key``, which may start with ``~``. Raises
        :class:`CertificateError` if either is missing or can't be read, or the key isn't the
        CA's."""
        key = (key or self.ca_key).expanduser()
        if not self.ca.exists():
            raise CertificateError(NO_CA.format(path=self.ca))
        if not key.exists():
            raise CertificateError(NO_CA_KEY.format(path=key))
        ca = read_certificate(self.ca)
        ca_key = _read_ca_key(key)
        if ca_key.public_key() != ca.public_key():
            raise CertificateError(NOT_THE_CA_KEY.format(key=key, ca=self.ca))
        return ca, ca_key

    def write(self, path: Path, certificate: x509.Certificate) -> None:
        """Write ``certificate`` to ``path``, whole or not at all. Raises
        :class:`CertificateError` if it can't be written."""
        self._write(path, certificate_pem(certificate), READABLE_BY_ALL)

    def write_key(self, path: Path, key: PrivateKey) -> None:
        """Write ``key`` to ``path``, unencrypted, whole or not at all, readable by its owner alone.
        Raises :class:`CertificateError` if it can't be written."""
        self._write(path, key_pem(key), PRIVATE_FILE)

    def _write(self, path: Path, pem: str, mode: int) -> None:
        try:
            self.path.mkdir(mode=PRIVATE_DIRECTORY, parents=True, exist_ok=True)
            path.parent.mkdir(mode=PRIVATE_DIRECTORY, exist_ok=True)
            write_whole(path, pem, mode)
        except OSError as exc:
            reason = word_os_error(exc)
            message = CANT_WRITE.format(path=path, reason=reason, directory=self.path)
            raise CertificateError(message) from None

    def set_aside(self, paths: Iterable[Path], now: datetime | None = None) -> Path:
        """The new owner-only directory in ``certs`` that the files at ``paths`` are moved to.
        Raises :class:`CertificateError` if it can't be made or a file can't be moved."""
        old = self._old_directory(now or datetime.now(UTC))
        for path in paths:
            try:
                os.replace(path, old / path.name)
            except OSError as exc:
                reason = word_os_error(exc)
                message = CANT_MOVE.format(path=path, old=old, reason=reason, directory=self.path)
                raise CertificateError(message) from None
        return old

    def _old_directory(self, now: datetime) -> Path:
        stamp = f"old-{now.astimezone(UTC):%Y%m%dT%H%M%SZ}"
        count = 1
        while True:
            old = self.path / (stamp if count == 1 else f"{stamp}-{count}")
            try:
                old.mkdir(mode=PRIVATE_DIRECTORY)
                return old
            except FileExistsError:
                count += 1
            except OSError as exc:
                reason = word_os_error(exc)
                message = CANT_MAKE.format(path=old, reason=reason, directory=self.path)
                raise CertificateError(message) from None
