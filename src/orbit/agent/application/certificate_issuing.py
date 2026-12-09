"""The workflows of ``orbit certs``: making a CA and a server certificate, renewing the server
certificate and issuing a client's, each setting the old files aside before it writes the new
ones, key before certificate, so a failure partway leaves the old ones set aside whole; and
listing them."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from orbit.agent.application.ports import (
    CertificateFiles,
    KeyType,
    ReadRevokedPort,
    ReadServerPort,
)
from orbit.agent.domain.bundle_target import (
    BundleExists,
    BundleTarget,
    NoBundle,
    UrlNotWss,
    UrlWithoutBundle,
    choose_bundle_target,
)
from orbit.agent.domain.certificate_list import certificate_lines
from orbit.agent.domain.certificate_names import list_server_names, merge_names
from orbit.agent.domain.client_bundle import bundle_url


@dataclass(frozen=True)
class Issued:
    """Certificates were written: ``files``, each certificate before its key, after the old
    ones were set aside in ``set_aside``, if there were any; the certificate issued, the
    server's or the client's, holds ``names`` and has the fingerprint ``fingerprint``, and
    replaced one with the fingerprint ``replaced``, if it replaced a client's."""

    files: tuple[Path, ...]
    set_aside: Path | None
    names: tuple[str, ...]
    fingerprint: str
    replaced: str | None = None


@dataclass(frozen=True)
class CaExists:
    """There's a CA already, and it wasn't to be replaced."""


@dataclass(frozen=True)
class NamesHeld:
    """The server certificate holds every one of ``names`` already, so it's left as it is."""

    names: tuple[str, ...]


@dataclass(frozen=True)
class ClientExists:
    """The client has a certificate already, and it wasn't to be replaced."""


@dataclass(frozen=True)
class NoCertificates:
    """There are no certificates to list."""


type ClientRefusal = ClientExists | UrlWithoutBundle | UrlNotWss | BundleExists[Path]
"""Why a client's certificate isn't issued."""


@dataclass(frozen=True)
class InitRequest:
    """A CA of the machine ``hostname`` and a server certificate for ``names``, valid for
    ``days``, with ``key_type`` keys, replacing a CA there is if ``force``."""

    hostname: str
    names: Sequence[str]
    key_type: KeyType
    days: int
    force: bool


@dataclass(frozen=True)
class ServerRequest:
    """A server certificate for ``names``, and those it holds if ``keep``, valid for ``days``,
    with a ``key_type`` key, that the CA signs with its key at ``ca_key``, if not its own."""

    names: Sequence[str]
    keep: bool
    key_type: KeyType
    days: int
    ca_key: Path | None


@dataclass(frozen=True)
class ClientRequest:
    """A certificate for the client ``name``, valid for ``days``, with a ``key_type`` key, that
    the CA signs with its key at ``ca_key``, if not its own, replacing the client's and the
    bundle if ``force``; bundled in ``bundle``, connecting to ``url``, if it's given."""

    name: str
    key_type: KeyType
    days: int
    ca_key: Path | None
    force: bool
    bundle: Path | None
    url: str | None


def init_certificates[P](files: CertificateFiles[P], request: InitRequest) -> Issued | CaExists:
    """Write the CA and server certificate of ``request`` to ``files``, setting aside those
    there are first; the refusal if there's a CA it isn't to replace."""
    if files.has_file(files.ca) and not request.force:
        return CaExists()
    ca = files.make_ca(request.hostname, request.key_type)
    server = files.issue_server(ca, request.names, request.key_type, request.days)
    written = (files.ca, files.ca_key, files.server, files.server_key)
    old = _set_aside(files, written)
    files.write_pair(files.ca, files.ca_key, ca)
    files.write_pair(files.server, files.server_key, server)
    names = list_server_names(request.names)
    return Issued(written, old, names, files.fingerprint(server))


def renew_server[P](files: CertificateFiles[P], request: ServerRequest) -> Issued | NamesHeld:
    """Write the server certificate of ``request`` to ``files``, setting aside the one there is
    first; the names it holds, when it's to keep them and holds every one asked for already."""
    given = tuple(request.names)
    chosen = merge_names(files.read_server_names(), given) if request.keep else given
    if chosen is None:
        return NamesHeld(given)
    issuer = files.issuer(request.ca_key)
    server = files.issue_server(issuer, chosen, request.key_type, request.days)
    written = (files.server, files.server_key)
    old = _set_aside(files, written)
    files.write_pair(files.server, files.server_key, server)
    return Issued(written, old, list_server_names(chosen), files.fingerprint(server))


def issue_client_certificate[P](
    files: CertificateFiles[P], request: ClientRequest, read_port: ReadServerPort
) -> Issued | ClientRefusal:
    """Write the client certificate of ``request`` to ``files``, setting aside the client's
    there is first, and its bundle, connecting by default to the server's first name on the
    port ``read_port`` reads; the refusal that says why not, if it's refused."""
    written = (files.client(request.name), files.client_key(request.name))
    replacing = files.has_file(written[0])
    if replacing and not request.force:
        return ClientExists()
    target = _choose_target(files, request, read_port)
    if not isinstance(target, _Bundle | NoBundle):
        return target
    issuer = files.issuer(request.ca_key)
    client = files.issue_client(issuer, request.name, request.key_type, request.days)
    replaced = files.read_fingerprint(written[0]) if replacing else None
    old = _set_aside(files, written)
    files.write_pair(*written, client)
    if isinstance(target, _Bundle):
        files.write_client_bundle(target.path, request.name, issuer, client, target.url)
    return Issued(written, old, (request.name,), files.fingerprint(client), replaced)


def list_certificate_lines[P](
    files: CertificateFiles[P], read_revoked: ReadRevokedPort, now: datetime
) -> tuple[str, ...] | NoCertificates:
    """A line for each certificate in ``files`` at ``now``, marking a client's among those
    ``read_revoked`` reads, which is read only when there are certificates; the refusal if
    there are none."""
    listed = files.listed()
    if not listed:
        return NoCertificates()
    return certificate_lines(listed, read_revoked(), now)


@dataclass(frozen=True)
class _Bundle:
    """A client's bundle goes to ``path``, its remote connecting to ``url``."""

    path: Path
    url: str


def _choose_target[P](
    files: CertificateFiles[P], request: ClientRequest, read_port: ReadServerPort
) -> _Bundle | NoBundle | UrlWithoutBundle | UrlNotWss | BundleExists[Path]:
    """Where the bundle of ``request`` goes, with the URL its remote connects to, given or
    by the first name of the server's certificate in ``files`` on the port ``read_port`` reads;
    or why it can't be written."""
    bundle = request.bundle
    exists = bundle is not None and files.has_file(bundle)
    choice = choose_bundle_target(bundle, request.url, exists, request.force)
    if not isinstance(choice, BundleTarget):
        return choice
    if choice.url is not None:
        return _Bundle(choice.path, choice.url)
    return _Bundle(choice.path, bundle_url(files.read_server_name(), read_port()))


def _set_aside[P](files: CertificateFiles[P], paths: Sequence[Path]) -> Path | None:
    """The directory the ones of ``paths`` in ``files`` that exist are set aside in, if any
    do."""
    there = [path for path in paths if files.has_file(path)]
    return files.set_aside(there) if there else None
