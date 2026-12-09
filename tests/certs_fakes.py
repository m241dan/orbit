"""A stand-in for the certificate files ``orbit certs`` keeps, holding in memory what it issues
and writes, and the order it writes them in."""

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from orbit.agent.application.ports import CertificateError, KeyType
from orbit.agent.domain.certificate_list import CertificateKind, ListedCertificate
from orbit.agent.domain.certificate_names import list_server_names

NOT_BEFORE = datetime(2026, 1, 1, tzinfo=UTC)
"""When every certificate the fake issues becomes valid."""

NOT_AFTER = datetime(2027, 1, 1, tzinfo=UTC)
"""When every certificate the fake issues expires."""


@dataclass(frozen=True)
class FakePair:
    """A certificate with its key, with the fingerprint ``fingerprint``, holding ``names``, that
    the CA with the fingerprint ``issuer`` signed, or itself if that's ``None``."""

    fingerprint: str
    names: tuple[str, ...]
    issuer: str | None


@dataclass(frozen=True)
class FakeBundle:
    """A bundle of the client ``name``, carrying ``client`` and the CA ``ca``, connecting to
    ``url``."""

    name: str
    ca: FakePair
    client: FakePair
    url: str


class FakeCerts:
    """Certificate files in memory, in the directory ``certs`` in ``config_dir``, failing as
    a disk would when writing ``fail_on``, if given."""

    def __init__(self, config_dir: Path, fail_on: Path | None = None) -> None:
        self.path = config_dir / "certs"
        self.ca = self.path / "ca.pem"
        self.ca_key = self.path / "ca-key.pem"
        self.server = self.path / "server.pem"
        self.server_key = self.path / "server-key.pem"
        self.fail_on = fail_on
        self.files: dict[Path, FakePair] = {}
        self.bundles: dict[Path, FakeBundle] = {}
        self.writes: list[Path] = []
        self._fingerprints = (f"fingerprint-{n}" for n in itertools.count(1))
        self._olds = itertools.count(1)

    def client(self, name: str) -> Path:
        """Where the certificate of the client ``name`` is."""
        return self._client_file(name, f"{name}.pem")

    def client_key(self, name: str) -> Path:
        """Where the key of the client ``name`` is."""
        return self._client_file(name, f"{name}-key.pem")

    def _client_file(self, name: str, file_name: str) -> Path:
        """The file ``file_name`` of the client ``name``; refuses a name that isn't a file's."""
        if "/" in name or name.startswith(".") or name.lower().endswith("-key"):
            raise CertificateError(f"Can't name a client {name!r}")
        return self.path / "clients" / file_name

    def has_file(self, path: Path) -> bool:
        """Whether a file or a bundle was written at ``path``."""
        return path in self.files or path in self.bundles

    def read_server_name(self) -> str:
        """The first name the server's certificate holds."""
        return self.read_server_names()[0]

    def read_server_names(self) -> tuple[str, ...]:
        """The names the server's certificate holds."""
        return self._read(self.server).names

    def read_fingerprint(self, path: Path) -> str:
        """The fingerprint of the certificate at ``path``."""
        return self._read(path).fingerprint

    def _read(self, path: Path) -> FakePair:
        """What was written at ``path``; refuses if nothing was."""
        if path not in self.files:
            raise CertificateError(f"There's nothing at {path}")
        return self.files[path]

    def listed(self) -> tuple[ListedCertificate, ...]:
        """The CA's, the server's and each client's certificate written, clients by name."""
        found: list[tuple[CertificateKind, Path]] = [("CA", self.ca), ("server", self.server)]
        found += [("client", path) for path in self._client_certificates()]
        return tuple(self._listed(kind, path) for kind, path in found if path in self.files)

    def _client_certificates(self) -> list[Path]:
        """The client certificates written, by name, not their keys."""
        clients = (path for path in self.files if path.parent == self.path / "clients")
        return sorted(path for path in clients if not path.stem.endswith("-key"))

    def _listed(self, kind: CertificateKind, path: Path) -> ListedCertificate:
        """The certificate of ``kind`` at ``path``, a client's named by its file."""
        pair = self.files[path]
        name = path.stem if kind == "client" else pair.names[0]
        names = pair.names if kind == "server" else ()
        return ListedCertificate(kind, name, NOT_BEFORE, NOT_AFTER, pair.fingerprint, names)

    def make_ca(self, hostname: str, key_type: KeyType) -> FakePair:
        """A new CA of ``hostname``."""
        return FakePair(next(self._fingerprints), (hostname,), None)

    def issuer(self, key: Path | None) -> FakePair:
        """The CA written, refusing when it, or its key at ``key``, is missing or they differ."""
        ca = self._read(self.ca)
        if self._read(key or self.ca_key) != ca:
            raise CertificateError(f"{key} isn't the CA's key")
        return ca

    def issue_server(
        self, issuer: FakePair, names: Sequence[str], key_type: KeyType, days: int
    ) -> FakePair:
        """A new server certificate for ``names``, refusing one with a space or a slash."""
        if any(" " in name or "/" in name for name in names):
            raise CertificateError(f"Can't make a certificate for {names}")
        return FakePair(next(self._fingerprints), list_server_names(names), issuer.fingerprint)

    def issue_client(self, issuer: FakePair, name: str, key_type: KeyType, days: int) -> FakePair:
        """A new certificate for the client ``name``."""
        return FakePair(next(self._fingerprints), (name,), issuer.fingerprint)

    def fingerprint(self, issued: FakePair) -> str:
        """The fingerprint of ``issued``."""
        return issued.fingerprint

    def set_aside(self, paths: Sequence[Path]) -> Path:
        """Move the files at ``paths`` to a new directory ``old-<n>``; that directory."""
        old = self.path / f"old-{next(self._olds)}"
        for path in paths:
            self.files[old / path.name] = self._read(path)
            del self.files[path]
        return old

    def write_pair(self, certificate: Path, key: Path, issued: FakePair) -> None:
        """Write ``issued`` to ``key``, then to ``certificate``."""
        for path in (key, certificate):
            if path == self.fail_on:
                raise CertificateError(f"Can't write {path}")
            self.files[path] = issued
            self.writes.append(path)

    def write_client_bundle(
        self, path: Path, name: str, issuer: FakePair, issued: FakePair, url: str
    ) -> None:
        """Write the bundle of the client ``name`` to ``path``."""
        self.bundles[path] = FakeBundle(name, issuer, issued, url)
        self.writes.append(path)
