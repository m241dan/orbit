"""The commands that make the certificates orbit serves TLS and mutual TLS with."""

import os
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, assert_never

import tomlkit
import typer

from orbit.agent.api import (
    CA_DAYS,
    CERTIFICATE_DAYS,
    REMOTE_FILE,
    USER_CONFIG_FILE,
    BundleExists,
    CaExists,
    CertificateError,
    CertsDir,
    ClientExists,
    ClientRefusal,
    ClientRequest,
    InitRequest,
    Issued,
    KeyType,
    NamesHeld,
    NoCertificates,
    ServerRequest,
    UrlNotWss,
    UrlWithoutBundle,
    bundle_directory,
    init_certificates,
    issue_client_certificate,
    list_certificate_lines,
    read_server,
    renew_server,
    resolve_config_dir,
    suggest_ca_setting,
    suggest_mtls_settings,
)
from orbit.cli.errors import exit_on, read_configured
from orbit.cli.options import ConfigDirOption
from orbit.wording import join_in_words

CA_EXISTS = (
    "A CA already exists in {directory}; a new one would invalidate every client certificate it"
    " signed. Use orbit certs server or orbit certs client, or --force to replace it."
)
CLIENT_EXISTS = (
    "A client certificate named {name} exists; use --force to issue a new one (the old one stays"
    " valid until you add its fingerprint to [server] revoked)."
)
REVOKE_OLD = "Add {fingerprint} to [server] revoked to stop the old certificate working."
BUNDLE_EXISTS = "{path} exists; use --force to replace it, or give --bundle another file."
URL_WITHOUT_BUNDLE = "--url sets the URL in the bundle's remote.toml, so it needs --bundle."
URL_NOT_WSS = (
    "--url {url} isn't a wss:// URL; the bundle's client certificate works over TLS alone, so"
    " give one such as wss://orbit.example.com:9000."
)
KEPT = "{path} already holds {names}; it's left as it is."
NO_CERTIFICATES = (
    "There are no certificates in {directory}; make a CA and a server certificate with orbit"
    " certs init."
)

NamesArgument = Annotated[
    list[str] | None,
    typer.Argument(
        metavar="NAMES...",
        help="The hostnames and IP addresses frontends reach the server by (default: this"
        " machine's hostname); localhost and 127.0.0.1 are added.",
        show_default=False,
    ),
]
KeyTypeOption = Annotated[
    KeyType,
    typer.Option(
        "--key-type",
        help="The keys to make: ed25519, or p256 (ECDSA) for a browser or load balancer in"
        " front that needs it.",
    ),
]
DaysOption = Annotated[
    int,
    typer.Option(
        "--days",
        min=1,
        max=CA_DAYS,
        help="How many days the server certificate is valid for; the CA is valid for 10 years.",
    ),
]
ForceOption = Annotated[
    bool,
    typer.Option(
        "--force",
        help="Replace the CA there is, and every certificate it signed, setting the old files"
        " aside in certs/old-<time>.",
    ),
]
CertificateDaysOption = Annotated[
    int,
    typer.Option("--days", min=1, max=CA_DAYS, help="How many days the certificate is valid for."),
]
KeepOption = Annotated[
    bool,
    typer.Option(
        "--keep",
        help="Keep the names the server certificate holds, adding NAMES; when it holds them all"
        " already, leave it as it is.",
    ),
]
CaKeyOption = Annotated[
    Path | None,
    typer.Option(
        "--ca-key",
        help="The CA's key, if it isn't ca-key.pem in certs in your config directory, such as"
        " on a drive kept offline.",
        show_default=False,
    ),
]
ClientNameArgument = Annotated[
    str,
    typer.Argument(
        metavar="NAME",
        help="The client's name: its certificate's CN, which orbit serve's connect lines show,"
        " and the name of its files.",
        show_default=False,
    ),
]
ReissueOption = Annotated[
    bool,
    typer.Option(
        "--force",
        help="Issue a new certificate for a client that has one, setting the old pair aside in"
        " certs/old-<time>; the old one stays valid until you revoke it. Replaces the --bundle"
        " file too.",
    ),
]
BundleOption = Annotated[
    Path | None,
    typer.Option(
        "--bundle",
        help="Also write the certificate, its key, the CA's certificate and a remote.toml naming"
        " them to this tar, readable by you alone, to unpack on the client in"
        " ~/.config/orbit/certs/NAME.",
        show_default=False,
    ),
]
UrlOption = Annotated[
    str | None,
    typer.Option(
        "--url",
        help="The wss:// URL the bundle's remote.toml connects to (default: wss://, the server"
        " certificate's first name and the port in \\[server]).",
        show_default=False,
    ),
]


def init(
    names: NamesArgument = None,
    key_type: KeyTypeOption = "ed25519",
    days: DaysOption = CERTIFICATE_DAYS,
    force: ForceOption = False,
    config_dir: ConfigDirOption = None,
) -> None:
    """Make a private CA and a server certificate it signs, in certs in your config directory,
    and print the config.toml lines that serve mutual TLS with them."""
    config = resolve_config_dir(config_dir, os.environ)
    certs = CertsDir(config)
    hostname = socket.gethostname()
    request = InitRequest(hostname, names or [hostname], key_type, days, force)
    with exit_on(CertificateError):
        issued = init_certificates(certs, request)
    if isinstance(issued, CaExists):
        typer.echo(CA_EXISTS.format(directory=certs.path), err=True)
        raise typer.Exit(2)
    _say_moved(issued.set_aside)
    typer.echo(_init_note(certs, issued, config / USER_CONFIG_FILE))


def server(
    # #lizard forgives(parameter_count): Typer takes each of the command's options as a parameter.
    names: NamesArgument = None,
    keep: KeepOption = False,
    key_type: KeyTypeOption = "ed25519",
    days: CertificateDaysOption = CERTIFICATE_DAYS,
    ca_key: CaKeyOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Renew the server certificate: set the one in certs in your config directory aside and
    write a new one the CA signs, which orbit serve uses once restarted; with --keep, for the
    names it holds and NAMES."""
    certs = CertsDir(resolve_config_dir(config_dir, os.environ))
    request = ServerRequest(names or [socket.gethostname()], keep, key_type, days, ca_key)
    with exit_on(CertificateError):
        issued = renew_server(certs, request)
    if isinstance(issued, NamesHeld):
        typer.echo(KEPT.format(path=certs.server, names=join_in_words(issued.names)))
        return
    _say_moved(issued.set_aside)
    typer.echo(_server_note(issued))


def client(
    # #lizard forgives(parameter_count): Typer takes each of the command's options as a parameter.
    name: ClientNameArgument,
    key_type: KeyTypeOption = "ed25519",
    days: CertificateDaysOption = CERTIFICATE_DAYS,
    ca_key: CaKeyOption = None,
    force: ReissueOption = False,
    bundle: BundleOption = None,
    url: UrlOption = None,
    config_dir: ConfigDirOption = None,
) -> None:
    """Issue a certificate the CA signs for the client NAME, in certs/clients in your config
    directory, and print its fingerprint; with --bundle, bundle it for the client too."""
    config = resolve_config_dir(config_dir, os.environ)
    certs = CertsDir(config)
    request = ClientRequest(name, key_type, days, ca_key, force, bundle, url)
    with exit_on(CertificateError):
        issued = issue_client_certificate(
            certs, request, lambda: read_configured(lambda: read_server(config)).port
        )
    if not isinstance(issued, Issued):
        typer.echo(_word_client_refusal(issued, name), err=True)
        raise typer.Exit(2)
    _say_moved(issued.set_aside)
    typer.echo(_client_note(certs, issued, bundle))
    if issued.replaced is not None:
        typer.echo("\n" + REVOKE_OLD.format(fingerprint=issued.replaced))


def list_certificates(config_dir: ConfigDirOption = None) -> None:
    """List the certificates in certs in your config directory: each one's kind, name, expiry
    and fingerprint, marking those expired, expiring soon or, a client's, in \\[server] revoked."""
    config = resolve_config_dir(config_dir, os.environ)
    certs = CertsDir(config)
    with exit_on(CertificateError):
        lines = list_certificate_lines(
            certs, lambda: read_configured(lambda: read_server(config)).revoked, datetime.now(UTC)
        )
    if isinstance(lines, NoCertificates):
        typer.echo(NO_CERTIFICATES.format(directory=certs.path))
        return
    for line in lines:
        typer.echo(line)


def _word_client_refusal(refusal: ClientRefusal, name: str) -> str:
    """What's said when the certificate of the client ``name`` is refused for ``refusal``."""
    match refusal:
        case ClientExists():
            return CLIENT_EXISTS.format(name=name)
        case UrlWithoutBundle():
            return URL_WITHOUT_BUNDLE
        case UrlNotWss(url=url):
            return URL_NOT_WSS.format(url=url)
        case BundleExists(path=path):
            return BUNDLE_EXISTS.format(path=path)
        case _:
            assert_never(refusal)


def _say_moved(old: Path | None) -> None:
    """Say the old files were moved to ``old``, if they were moved."""
    if old is not None:
        typer.echo(f"Moved the old files to {old}.")


def _init_note(certs: CertsDir, issued: Issued, config: Path) -> str:
    """What's said once ``certs`` holds the new CA and server certificate ``issued``: the
    files, and the lines of ``config`` that serve mutual TLS with them."""
    files = "".join(f"\n  {path}" for path in issued.files)
    server = suggest_mtls_settings(str(certs.server), str(certs.server_key), str(certs.ca))
    table = tomlkit.dumps({"server": server})
    ca = tomlkit.dumps(suggest_ca_setting(str(certs.ca))).strip()
    return (
        f"Wrote a CA and a server certificate for {join_in_words(issued.names)}:{files}\n\n"
        f"To serve mutual TLS with them, put these lines in {config}, in its [server] table if"
        f" it has one:\n\n{table}\n"
        f'For TLS without client certificates, use tls = "tls", with {ca} in place of client_ca.'
    )


def _server_note(issued: Issued) -> str:
    """What's said once the new server certificate ``issued`` is written."""
    files = "".join(f"\n  {path}" for path in issued.files)
    return (
        f"Wrote a server certificate for {join_in_words(issued.names)}:{files}\n\n"
        "Restart orbit serve for it to use them."
    )


def _client_note(certs: CertsDir, issued: Issued, bundle: Path | None) -> str:
    """What's said once ``certs`` holds the new client certificate ``issued``, and it's bundled
    in ``bundle`` if that's given."""
    [name] = issued.names
    files = "".join(f"\n  {path}" for path in issued.files)
    wrote = (
        f"Wrote a certificate for the client {name}, with the SHA-256 fingerprint"
        f" {issued.fingerprint}:{files}\n\n"
    )
    if bundle is not None:
        return wrote + _bundle_note(certs, name, bundle)
    return wrote + (
        f"Copy them and {certs.ca} to the client machine over a trusted channel, such as scp,"
        " for orbit-tui chat's --cert, --key and --ca."
    )


def _bundle_note(certs: CertsDir, name: str, bundle: Path) -> str:
    """What's said of the bundle ``bundle`` of the client ``name`` once it's written: how to
    use it on the client."""
    directory = bundle_directory(name)
    return (
        f"Bundled them with {certs.ca} and a {REMOTE_FILE} naming them in {bundle}, readable by"
        " you alone. Copy it to the client machine over a trusted channel, such as scp, and"
        " there unpack it and add the remote to orbit's config:\n\n"
        f"  mkdir -p -m 700 {directory}\n"
        f"  tar -xpf {bundle.name} -C {directory}\n"
        f"  cat {directory}/{REMOTE_FILE} >> ~/.config/orbit/config.toml\n\n"
        f"Then connect with orbit-tui chat --remote {name}."
    )
