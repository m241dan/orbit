import ipaddress
import socket
import stat
from datetime import timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from typer.testing import CliRunner

from orbit.agent.external.certificates import CertsDir
from tests.certs_helpers import read_alternative_names, read_certificate, read_contents, run_certs

runner = CliRunner()


def test_server_sets_the_old_pair_aside_and_writes_one_for_the_names_given(
    certs: CertsDir, config_dir: Path
) -> None:
    ca = read_contents(certs.ca, certs.ca_key)
    before = read_contents(certs.server, certs.server_key)
    result = run_certs(config_dir, "server", "orbit.example.com")

    assert result.exit_code == 0, result.output
    [old] = certs.path.glob("old-*")
    assert read_contents(*old.iterdir()) == before
    assert read_alternative_names(certs.server) == [
        x509.DNSName("orbit.example.com"),
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    read_certificate(certs.server).verify_directly_issued_by(read_certificate(certs.ca))
    assert read_contents(certs.ca, certs.ca_key) == ca
    assert stat.S_IMODE(certs.server_key.stat().st_mode) == 0o600


def test_server_makes_a_certificate_for_server_authentication_of_its_first_name(
    certs: CertsDir, config_dir: Path
) -> None:
    run_certs(config_dir, "server", "orbit.example.com", "10.0.0.5")

    certificate = read_certificate(certs.server)
    [common_name] = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    assert common_name.value == "orbit.example.com"
    usage = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage)
    assert list(usage.value) == [ExtendedKeyUsageOID.SERVER_AUTH]
    key = load_pem_private_key(certs.server_key.read_bytes(), None)
    assert key.public_key() == certificate.public_key()


def test_server_names_the_files_and_says_orbit_serve_uses_them_after_a_restart(
    certs: CertsDir, config_dir: Path
) -> None:
    result = run_certs(config_dir, "server", "orbit.example.com", "10.0.0.5")

    [old] = certs.path.glob("old-*")
    assert result.stdout == (
        f"Moved the old files to {old}.\n"
        "Wrote a server certificate for orbit.example.com, 10.0.0.5, localhost and 127.0.0.1:\n"
        f"  {certs.server}\n  {certs.server_key}\n\n"
        "Restart orbit serve for it to use them.\n"
    )


def test_server_without_names_makes_the_certificate_for_the_machines_hostname(
    certs: CertsDir, config_dir: Path
) -> None:
    result = run_certs(config_dir, "server")

    assert result.exit_code == 0, result.output
    assert x509.DNSName(socket.gethostname()) in read_alternative_names(certs.server)


def test_server_without_a_server_certificate_writes_one_setting_nothing_aside(
    certs: CertsDir, config_dir: Path
) -> None:
    certs.server.unlink()
    certs.server_key.unlink()
    result = run_certs(config_dir, "server", "box")

    assert result.exit_code == 0, result.output
    assert not list(certs.path.glob("old-*"))
    assert result.stdout.startswith("Wrote a server certificate for box, localhost and")
    read_certificate(certs.server).verify_directly_issued_by(read_certificate(certs.ca))


def test_server_makes_the_key_type_and_lifetime_its_given(
    certs: CertsDir, config_dir: Path
) -> None:
    result = run_certs(config_dir, "server", "box", "--key-type", "p256", "--days", "30")

    assert result.exit_code == 0, result.output
    key = load_pem_private_key(certs.server_key.read_bytes(), None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    certificate = read_certificate(certs.server)
    assert certificate.not_valid_after_utc - certificate.not_valid_before_utc == timedelta(days=30)


def test_server_without_a_ca_is_refused_pointing_to_init(config_dir: Path) -> None:
    result = run_certs(config_dir, "server", "box")

    certs = CertsDir(config_dir)
    assert result.exit_code == 2
    assert result.stderr == (
        f"There's no CA certificate at {certs.ca}; make a CA with orbit certs init.\n"
    )
    assert not certs.path.exists()


def test_server_without_the_cas_key_is_refused_naming_ca_key_leaving_the_server_alone(
    certs: CertsDir, config_dir: Path, tmp_path: Path
) -> None:
    certs.ca_key.rename(tmp_path / "offline.pem")
    before = read_contents(certs.server, certs.server_key)
    result = run_certs(config_dir, "server", "box")

    assert result.exit_code == 2
    assert result.stderr == (
        f"The CA's key isn't at {certs.ca_key}; pass --ca-key with where it is.\n"
    )
    assert read_contents(certs.server, certs.server_key) == before
    assert not list(certs.path.glob("old-*"))


def test_server_signs_with_the_ca_key_where_its_given(
    certs: CertsDir, config_dir: Path, tmp_path: Path
) -> None:
    certs.ca_key.rename(tmp_path / "offline.pem")
    result = run_certs(config_dir, "server", "box", "--ca-key", str(tmp_path / "offline.pem"))

    assert result.exit_code == 0, result.output
    read_certificate(certs.server).verify_directly_issued_by(read_certificate(certs.ca))
    assert not certs.ca_key.exists()


def test_a_name_that_isnt_a_hostname_is_refused_setting_nothing_aside(
    certs: CertsDir, config_dir: Path
) -> None:
    before = read_contents(certs.server, certs.server_key)
    result = run_certs(config_dir, "server", "two words")

    assert result.exit_code == 2
    assert result.stderr.startswith('Can\'t make a certificate for "two words"')
    assert read_contents(certs.server, certs.server_key) == before
    assert not list(certs.path.glob("old-*"))


def test_keep_reissues_for_the_names_held_and_those_given_signed_by_the_same_ca(
    config_dir: Path,
) -> None:
    assert run_certs(config_dir, "init", "box", "127.0.0.1").exit_code == 0
    certs = CertsDir(config_dir)
    ca = read_contents(certs.ca, certs.ca_key)
    result = run_certs(config_dir, "server", "--keep", "orbit")

    assert result.exit_code == 0, result.output
    assert read_alternative_names(certs.server) == [
        x509.DNSName("box"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        x509.DNSName("localhost"),
        x509.DNSName("orbit"),
    ]
    read_certificate(certs.server).verify_directly_issued_by(read_certificate(certs.ca))
    assert read_contents(certs.ca, certs.ca_key) == ca
    [old] = certs.path.glob("old-*")
    assert result.stdout.startswith(
        f"Moved the old files to {old}.\n"
        "Wrote a server certificate for box, 127.0.0.1, localhost and orbit:\n"
    )


def test_keep_leaves_a_certificate_holding_every_name_given_alone_saying_so(
    certs: CertsDir, config_dir: Path
) -> None:
    assert run_certs(config_dir, "server", "--keep", "orbit").exit_code == 0
    before = read_contents(*certs.path.rglob("*.pem"))
    result = run_certs(config_dir, "server", "--keep", "orbit", "box")

    assert result.exit_code == 0, result.output
    assert read_contents(*certs.path.rglob("*.pem")) == before
    assert len(list(certs.path.glob("old-*"))) == 1
    assert result.stdout == (f"{certs.server} already holds orbit and box; it's left as it is.\n")


def test_keep_without_names_adds_the_machines_hostname(certs: CertsDir, config_dir: Path) -> None:
    result = run_certs(config_dir, "server", "--keep")

    assert result.exit_code == 0, result.output
    assert x509.DNSName(socket.gethostname()) in read_alternative_names(certs.server)
    assert x509.DNSName("box") in read_alternative_names(certs.server)


def test_keep_without_a_server_certificate_is_refused_naming_it(
    certs: CertsDir, config_dir: Path
) -> None:
    certs.server.unlink()
    result = run_certs(config_dir, "server", "--keep", "orbit")

    assert result.exit_code == 2
    assert result.stderr.startswith(f"There's no server certificate at {certs.server} to keep")
    assert not certs.server.exists()


def test_keep_with_an_unreadable_server_certificate_is_refused_leaving_it(
    certs: CertsDir, config_dir: Path
) -> None:
    certs.server.write_text("cert")
    result = run_certs(config_dir, "server", "--keep", "orbit")

    assert result.exit_code == 2
    assert result.stderr.startswith(f"Can't read {certs.server}: it isn't a certificate in PEM.")
    assert certs.server.read_text() == "cert"
    assert not list(certs.path.glob("old-*"))
