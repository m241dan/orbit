"""The rules the certificate files ``orbit certs`` keeps follow, checked on the fake the workflow
tests use and on the real files in ``certs`` alike, so that tests built on the fake hold for the
real ones."""

from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import CertificateError, CertificateFiles
from orbit.agent.external.certificates import CertsDir
from tests.certs_fakes import FakeCerts

type AnyFiles = CertificateFiles[Any]


@pytest.fixture(params=["fake", "certs"])
def files(request: pytest.FixtureRequest, tmp_path: Path) -> AnyFiles:
    """Each kind of certificate files in turn, empty: the fake, and the real ones in
    ``tmp_path``."""
    return FakeCerts(tmp_path) if request.param == "fake" else CertsDir(tmp_path)


def _write_ca(files: AnyFiles) -> Any:
    """A new CA, written to ``files``."""
    ca = files.make_ca("box", "ed25519")
    files.write_pair(files.ca, files.ca_key, ca)
    return ca


def test_new_files_hold_nothing(files: AnyFiles) -> None:
    assert not any(files.has_file(path) for path in (files.ca, files.ca_key, files.server))


def test_the_files_live_in_the_certs_directory(files: AnyFiles) -> None:
    paths = (files.ca, files.ca_key, files.server, files.server_key, files.client("laptop"))
    assert all(path.parent in (files.path, files.path / "clients") for path in paths)
    assert len({*paths, files.client_key("laptop")}) == 6


def test_a_written_pair_exists_and_reads_back_its_fingerprint(files: AnyFiles) -> None:
    ca = _write_ca(files)
    assert files.has_file(files.ca) and files.has_file(files.ca_key)
    assert files.read_fingerprint(files.ca) == files.fingerprint(ca)


def test_the_ca_written_is_the_issuer(files: AnyFiles) -> None:
    ca = _write_ca(files)
    assert files.fingerprint(files.issuer(None)) == files.fingerprint(ca)
    assert files.fingerprint(files.issuer(files.ca_key)) == files.fingerprint(ca)


def test_there_is_no_issuer_without_a_ca(files: AnyFiles) -> None:
    with pytest.raises(CertificateError):
        files.issuer(None)


def test_a_key_that_isnt_the_cas_is_refused_as_the_issuers(files: AnyFiles) -> None:
    _write_ca(files)
    other = files.make_ca("other", "ed25519")
    files.write_pair(files.path / "other.pem", files.path / "other-key.pem", other)
    with pytest.raises(CertificateError):
        files.issuer(files.path / "other-key.pem")


def test_a_written_server_certificate_reads_back_its_names(files: AnyFiles) -> None:
    ca = _write_ca(files)
    server = files.issue_server(ca, ["orbit.example.com", "10.0.0.5"], "ed25519", 30)
    files.write_pair(files.server, files.server_key, server)
    held = ("orbit.example.com", "10.0.0.5", "localhost", "127.0.0.1")
    assert files.read_server_names() == held
    assert files.read_server_name() == "orbit.example.com"


def test_reading_a_missing_server_certificate_is_refused(files: AnyFiles) -> None:
    with pytest.raises(CertificateError):
        files.read_server_names()
    with pytest.raises(CertificateError):
        files.read_server_name()


def test_reading_a_missing_certificate_is_refused(files: AnyFiles) -> None:
    with pytest.raises(CertificateError):
        files.read_fingerprint(files.client("laptop"))


def test_a_server_name_that_isnt_a_hostname_is_refused(files: AnyFiles) -> None:
    ca = _write_ca(files)
    with pytest.raises(CertificateError):
        files.issue_server(ca, ["not a name"], "ed25519", 30)


def test_a_client_name_that_isnt_a_file_name_is_refused(files: AnyFiles) -> None:
    with pytest.raises(CertificateError):
        files.client("../laptop")
    with pytest.raises(CertificateError):
        files.client_key("laptop-key")


def test_a_client_certificate_reads_back_its_fingerprint(files: AnyFiles) -> None:
    client = files.issue_client(_write_ca(files), "laptop", "ed25519", 30)
    files.write_pair(files.client("laptop"), files.client_key("laptop"), client)
    assert files.read_fingerprint(files.client("laptop")) == files.fingerprint(client)


def test_files_set_aside_move_to_a_new_directory_in_certs(files: AnyFiles) -> None:
    ca = _write_ca(files)
    old = files.set_aside([files.ca, files.ca_key])
    assert old.parent == files.path
    assert not files.has_file(files.ca) and not files.has_file(files.ca_key)
    assert files.read_fingerprint(old / files.ca.name) == files.fingerprint(ca)
    assert files.set_aside([]) != old


def test_a_written_bundle_exists(files: AnyFiles, tmp_path: Path) -> None:
    ca = _write_ca(files)
    client = files.issue_client(ca, "laptop", "ed25519", 30)
    bundle = tmp_path / "laptop.tar"
    files.write_client_bundle(bundle, "laptop", ca, client, "wss://box:9000")
    assert files.has_file(bundle)


def test_new_files_list_no_certificates(files: AnyFiles) -> None:
    assert files.listed() == ()


def test_the_certificates_written_are_listed_but_not_those_set_aside(files: AnyFiles) -> None:
    ca = _write_ca(files)
    server = files.issue_server(ca, ["box"], "ed25519", 30)
    files.write_pair(files.server, files.server_key, server)
    client = files.issue_client(ca, "laptop", "ed25519", 30)
    files.write_pair(files.client("laptop"), files.client_key("laptop"), client)
    phone = files.issue_client(ca, "phone", "ed25519", 30)
    files.write_pair(files.client("phone"), files.client_key("phone"), phone)
    files.set_aside([files.client("phone"), files.client_key("phone")])

    listed = files.listed()

    assert [(entry.kind, entry.fingerprint) for entry in listed] == [
        ("CA", files.fingerprint(ca)),
        ("server", files.fingerprint(server)),
        ("client", files.fingerprint(client)),
    ]
    assert listed[1].names == ("box", "localhost", "127.0.0.1")
    assert listed[2].name == "laptop"
