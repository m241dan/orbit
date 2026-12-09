"""The workflows of ``orbit certs``: init, renewing the server certificate, issuing a client's,
each setting the old files aside before writing the new ones, key before certificate, and
listing them."""

from dataclasses import replace
from pathlib import Path

import pytest

from orbit.agent.application.certificate_issuing import (
    CaExists,
    ClientExists,
    ClientRequest,
    InitRequest,
    Issued,
    NamesHeld,
    NoCertificates,
    ServerRequest,
    init_certificates,
    issue_client_certificate,
    list_certificate_lines,
    renew_server,
)
from orbit.agent.application.ports import CertificateError
from orbit.agent.domain.bundle_target import BundleExists, UrlNotWss
from orbit.agent.domain.certificate_list import certificate_lines
from tests.certs_fakes import NOT_BEFORE, FakeBundle, FakeCerts

CONFIG = Path("/config")
LOCAL = ("localhost", "127.0.0.1")


INIT = InitRequest("box", ["box"], "ed25519", 30, False)
"""A CA of ``box`` and a server certificate for it, not replacing a CA there is."""


def _server(*names: str, keep: bool = False) -> ServerRequest:
    return ServerRequest(names, keep, "ed25519", 30, None)


def _client(
    name: str = "laptop", force: bool = False, bundle: Path | None = None, url: str | None = None
) -> ClientRequest:
    return ClientRequest(name, "ed25519", 30, None, force, bundle, url)


def _no_port() -> int:
    raise AssertionError("the port isn't needed")


@pytest.fixture
def certs() -> FakeCerts:
    """Files holding a CA and a server certificate for ``box``."""
    files = FakeCerts(CONFIG)
    assert isinstance(init_certificates(files, INIT), Issued)
    files.writes.clear()
    return files


def test_init_writes_a_ca_and_a_server_certificate_keys_first() -> None:
    files = FakeCerts(CONFIG)
    issued = init_certificates(files, replace(INIT, names=["box", "10.0.0.5"]))

    assert isinstance(issued, Issued)
    assert issued.files == (files.ca, files.ca_key, files.server, files.server_key)
    assert files.writes == [files.ca_key, files.ca, files.server_key, files.server]
    assert issued.set_aside is None and issued.replaced is None
    assert issued.names == ("box", "10.0.0.5", *LOCAL)
    assert issued.fingerprint == files.read_fingerprint(files.server)
    assert files.issuer(None).names == ("box",)


def test_init_over_a_ca_without_force_is_refused_and_writes_nothing(certs: FakeCerts) -> None:
    before = dict(certs.files)
    assert init_certificates(certs, INIT) == CaExists()
    assert certs.files == before and certs.writes == []


def test_init_over_existing_files_with_force_sets_them_aside_first(certs: FakeCerts) -> None:
    before = {path.name: certs.files[path] for path in (certs.ca, certs.server_key)}
    issued = init_certificates(certs, replace(INIT, force=True))

    assert isinstance(issued, Issued) and issued.set_aside is not None
    assert {name: certs.files[issued.set_aside / name] for name in before} == before
    assert certs.read_fingerprint(certs.ca) != before["ca.pem"].fingerprint


def test_server_without_keep_holds_only_the_names_given(certs: FakeCerts) -> None:
    old = certs.read_fingerprint(certs.server)
    issued = renew_server(certs, _server("orbit.example.com"))

    assert isinstance(issued, Issued)
    assert issued.names == ("orbit.example.com", *LOCAL)
    assert certs.read_server_names() == issued.names
    assert issued.files == (certs.server, certs.server_key)
    assert certs.writes == [certs.server_key, certs.server]
    assert issued.set_aside is not None
    assert certs.read_fingerprint(issued.set_aside / "server.pem") == old


def test_server_with_keep_adds_the_names_given_to_those_held(certs: FakeCerts) -> None:
    issued = renew_server(certs, _server("10.0.0.5", "box", keep=True))

    assert isinstance(issued, Issued)
    assert issued.names == ("box", *LOCAL, "10.0.0.5")
    assert certs.read_server_names() == issued.names


def test_server_with_keep_holding_every_name_already_is_left_as_it_is(certs: FakeCerts) -> None:
    before = dict(certs.files)
    assert renew_server(certs, _server("box", "localhost", keep=True)) == NamesHeld(
        ("box", "localhost")
    )
    assert certs.files == before and certs.writes == []


def test_server_with_keep_and_no_server_certificate_is_refused() -> None:
    files = FakeCerts(CONFIG)
    with pytest.raises(CertificateError):
        renew_server(files, _server("box", keep=True))


def test_a_failed_write_leaves_the_old_files_set_aside_whole(certs: FakeCerts) -> None:
    old = {path.name: certs.files[path] for path in (certs.server, certs.server_key)}
    failing = FakeCerts(CONFIG, fail_on=certs.server)
    failing.files = certs.files

    with pytest.raises(CertificateError):
        renew_server(failing, _server("orbit.example.com"))
    assert {path.name: failing.files[path] for path in failing.files if "old-" in str(path)} == old
    assert not failing.has_file(failing.server)


def test_a_new_client_certificate_replaces_none(certs: FakeCerts) -> None:
    issued = issue_client_certificate(certs, _client(), _no_port)

    assert isinstance(issued, Issued)
    assert issued.files == (certs.client("laptop"), certs.client_key("laptop"))
    assert certs.writes == [certs.client_key("laptop"), certs.client("laptop")]
    assert issued.names == ("laptop",)
    assert issued.fingerprint == certs.read_fingerprint(certs.client("laptop"))
    assert issued.set_aside is None and issued.replaced is None


def test_a_client_with_a_certificate_is_refused_without_force(certs: FakeCerts) -> None:
    issue_client_certificate(certs, _client(), _no_port)
    assert issue_client_certificate(certs, _client(url="ws://box"), _no_port) == ClientExists()


def test_a_client_reissue_names_the_fingerprint_it_replaces(certs: FakeCerts) -> None:
    first = issue_client_certificate(certs, _client(), _no_port)
    second = issue_client_certificate(certs, _client(force=True), _no_port)

    assert isinstance(first, Issued) and isinstance(second, Issued)
    assert second.replaced == first.fingerprint != second.fingerprint
    assert second.set_aside is not None
    assert certs.read_fingerprint(second.set_aside / "laptop.pem") == first.fingerprint


def test_a_bundle_connects_to_the_url_given(certs: FakeCerts) -> None:
    bundle = Path("/home/laptop.tar")
    issued = issue_client_certificate(certs, _client(bundle=bundle, url="wss://o:1"), _no_port)

    assert isinstance(issued, Issued)
    ca = certs.issuer(None)
    assert certs.bundles == {
        bundle: FakeBundle("laptop", ca, certs.files[issued.files[0]], "wss://o:1")
    }
    assert certs.writes[-1] == bundle


def test_a_bundle_connects_by_default_to_the_server_on_the_port_read(certs: FakeCerts) -> None:
    bundle = Path("/home/laptop.tar")
    issue_client_certificate(certs, _client(bundle=bundle), lambda: 9000)
    assert certs.bundles[bundle].url == "wss://box:9000"


def test_a_bundle_refusal_writes_nothing(certs: FakeCerts) -> None:
    bundle = Path("/home/laptop.tar")
    issue_client_certificate(certs, _client("phone", bundle=bundle, url="wss://o:1"), _no_port)
    certs.writes.clear()

    refused = issue_client_certificate(certs, _client(bundle=bundle), _no_port)
    assert refused == BundleExists(bundle)
    bad = issue_client_certificate(certs, _client(bundle=Path("/x.tar"), url="ws://o"), _no_port)
    assert bad == UrlNotWss("ws://o")
    assert certs.writes == []


def _no_revoked() -> tuple[str, ...]:
    raise AssertionError("[server] isn't read without certificates")


def test_listing_no_certificates_is_refused_without_reading_revoked() -> None:
    assert list_certificate_lines(FakeCerts(CONFIG), _no_revoked, NOT_BEFORE) == NoCertificates()


def test_listing_marks_a_revoked_client(certs: FakeCerts) -> None:
    for name in ("laptop", "phone"):
        issue_client_certificate(certs, _client(name), _no_port)
    revoked = certs.read_fingerprint(certs.client("phone"))

    lines = list_certificate_lines(certs, lambda: (revoked,), NOT_BEFORE)

    assert lines == certificate_lines(certs.listed(), (revoked,), NOT_BEFORE)
    assert isinstance(lines, tuple) and len(lines) == 4
    assert "revoked" in lines[3] and "revoked" not in lines[2]
