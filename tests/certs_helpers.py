from pathlib import Path

import pytest
from cryptography import x509
from typer.testing import CliRunner, Result

from orbit.agent.external.certificates import CertsDir
from orbit.cli import app

runner = CliRunner()


def run_certs(config_dir: Path, *args: str) -> Result:
    return runner.invoke(app, ["certs", *args, "--config-dir", str(config_dir)])


def read_certificate(path: Path) -> x509.Certificate:
    return x509.load_pem_x509_certificate(path.read_bytes())


def read_alternative_names(path: Path) -> list[x509.GeneralName]:
    extension = read_certificate(path).extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    )
    return list(extension.value)


def read_contents(*paths: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in paths}


@pytest.fixture
def certs(config_dir: Path) -> CertsDir:
    result = run_certs(config_dir, "init", "box")
    assert result.exit_code == 0, result.output
    return CertsDir(config_dir)
