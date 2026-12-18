"""Where ``orbit serve`` listens: the user's server settings, which hosts it may bind, how it
serves TLS, and what its run file says while it does."""

import hashlib
import ipaddress
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from orbit.agent.domain.config_errors import ConfigError, validation_problems
from orbit.agent.domain.hosts import HIGHEST_PORT
from orbit.protocol import DEFAULT_MAX_MESSAGE_MB
from orbit.protocol.transport import LOCALHOST, netloc
from orbit.protocol.transport import is_loopback as is_loopback

DEFAULT_MAX_CODERS = 4
"""How many coders ``orbit serve`` runs at once across its workspaces unless told otherwise."""

DEFAULT_MAX_CHECKS = 2
"""How many check runs ``orbit serve`` runs at once across its workspaces unless told otherwise."""

EXPIRY_WARNING = timedelta(days=14)
"""How long before a server certificate expires ``orbit serve`` warns of it."""

TlsMode = Literal["off", "tls", "mtls"]
"""How ``orbit serve`` serves: plaintext, TLS with a server certificate, or mutual TLS."""

_NEEDED: dict[TlsMode, tuple[str, ...]] = {
    "off": (),
    "tls": ("cert", "key"),
    "mtls": ("cert", "key", "client_ca"),
}


class TlsSettings(BaseModel):
    """How ``orbit serve`` serves TLS: its ``tls`` mode, the server certificate ``cert`` and its
    private ``key``, the ``client_ca`` that signs client certificates under mutual TLS, and the
    ``ca`` that signed ``cert``, each a path or ``None``."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    tls: TlsMode = Field(
        default="off",
        description="How orbit serve serves: off (plaintext), tls, or mtls (mutual TLS).",
    )
    cert: str | None = Field(default=None, description="The server certificate's file.")
    key: str | None = Field(default=None, description="The server certificate's private key.")
    client_ca: str | None = Field(
        default=None, description="The CA certificate that signs client certificates under mtls."
    )
    ca: str | None = Field(
        default=None, description="The CA certificate that signed the server certificate."
    )


def suggest_mtls_settings(cert: str, key: str, client_ca: str) -> dict[str, str]:
    """The ``[server]`` keys, in :class:`TlsSettings`' order, that serve mutual TLS with the
    server certificate ``cert``, its ``key`` and the ``client_ca`` that signs client
    certificates."""
    settings = TlsSettings(tls="mtls", cert=cert, key=key, client_ca=client_ca)
    return settings.model_dump(exclude_none=True)


def suggest_ca_setting(ca: str) -> dict[str, str]:
    """The ``[server]`` key naming ``ca`` as the CA that signed the server certificate."""
    return TlsSettings(ca=ca).model_dump(exclude_defaults=True)


def missing_tls_key(settings: TlsSettings) -> str | None:
    """The first key ``settings``' mode needs that isn't set; ``None`` if none is missing."""
    return next((key for key in _NEEDED[settings.tls] if getattr(settings, key) is None), None)


class CertificateDates(StrEnum):
    """Where now falls in a certificate's validity."""

    VALID = "valid"
    EXPIRING = "expiring"
    EXPIRED = "expired"
    NOT_YET_VALID = "not yet valid"


def certificate_dates(not_before: datetime, not_after: datetime, now: datetime) -> CertificateDates:
    """Where ``now`` falls in a certificate valid from ``not_before`` to ``not_after``:
    expiring if it ends within :data:`EXPIRY_WARNING`."""
    if now < not_before:
        return CertificateDates.NOT_YET_VALID
    if now > not_after:
        return CertificateDates.EXPIRED
    if not_after - now < EXPIRY_WARNING:
        return CertificateDates.EXPIRING
    return CertificateDates.VALID


SERVER_PATHS = (
    "cert",
    "key",
    "client_ca",
    "ca",
    "local_client_cert",
    "local_client_key",
    "clone_dir",
)
"""The server settings that name files."""


class ServerSettings(TlsSettings):
    """The user config's ``[server]``: the ``host`` and ``port`` ``orbit serve`` listens on (0
    lets the system choose one), ``max_message_mb``, the largest message either way, its TLS
    settings, the fingerprints of the client certificates ``revoked`` under mutual TLS, and the
    client certificate ``local_client_cert``, with its private key ``local_client_key``, that
    frontends on this machine show it under mutual TLS, and the ``clone_dir`` the repositories
    it's asked to serve by URL are cloned into, ``workspaces`` in the state directory if
    ``None``, and ``max_coders``, how many coders run at once across the workspaces it serves,
    any number if 0, ``max_checks``, how many check runs go at once across them, any number if 0,
    ``min_free_memory_gb``, the free memory below which no coder or check run starts across
    them, no such gate if ``None``, and ``browse_root``, the absolute directory frontends may
    browse and add workspaces within, anywhere the server's account can read if ``None``."""

    host: str = Field(
        default="127.0.0.1", min_length=1, description="The host orbit serve listens on."
    )
    port: int = Field(
        default=7433,
        ge=0,
        le=HIGHEST_PORT,
        description="The port orbit serve listens on; 0 lets the system choose one.",
    )
    max_message_mb: int = Field(
        default=DEFAULT_MAX_MESSAGE_MB,
        ge=1,
        description="The largest message, in MB, either way between orbit serve and a frontend.",
    )
    revoked: tuple[str, ...] = Field(
        default=(),
        strict=False,  # A TOML array is a list.
        description="The SHA-256 fingerprints of the client certificates refused under mtls.",
    )
    local_client_cert: str | None = Field(
        default=None,
        description="The client certificate frontends on this machine show under mtls.",
    )
    local_client_key: str | None = Field(
        default=None, description="The private key of the local client certificate."
    )
    clone_dir: str | None = Field(
        default=None,
        description="Where repositories served by URL are cloned; workspaces in the state dir if"
        " unset.",
    )
    max_coders: int = Field(
        default=DEFAULT_MAX_CODERS,
        ge=0,
        description="How many coders run at once across the workspaces served; 0 for any number.",
    )
    max_checks: int = Field(
        default=DEFAULT_MAX_CHECKS,
        ge=0,
        description="How many check runs go at once across the workspaces served; 0 for any"
        " number.",
    )
    min_free_memory_gb: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
        description="The free memory, in GB, below which no coder or check run starts; no gate"
        " if unset.",
    )
    browse_root: str | None = Field(
        default=None,
        description="The absolute directory frontends may browse and add workspaces within.",
    )

    @field_validator("revoked")
    @classmethod
    def _sha256_fingerprints(cls, revoked: tuple[str, ...]) -> tuple[str, ...]:
        for entry in revoked:
            if not _SHA256.fullmatch(_bare(entry)):
                raise ValueError(
                    f"{entry!r} isn't a SHA-256 fingerprint: give all 64 hex digits, as orbit "
                    "serve's connect line or `openssl x509 -noout -fingerprint -sha256` shows it"
                )
        return revoked

    @property
    def max_message_bytes(self) -> int:
        return self.max_message_mb * 1024 * 1024

    @property
    def secure(self) -> bool:
        """Whether the server serves over TLS."""
        return self.tls != "off"

    @property
    def mutual(self) -> bool:
        """Whether the server serves mutual TLS, requiring client certificates."""
        return self.tls == "mtls"

    @property
    def uses_token(self) -> bool:
        """Whether frontends show the bearer token: unless under mutual TLS, where the client
        certificate stands in for it."""
        return not self.mutual

    def with_flags(self, given: Mapping[str, object]) -> ServerSettings:
        """These settings with the command-line flags ``given``, by setting name, over them,
        ignoring those that are ``None`` and taking paths as strings.

        Raises :class:`ConfigError` naming the flag if one is invalid.
        """
        flags = {
            k: v.__fspath__() if isinstance(v, _PathLike) else v
            for k, v in given.items()
            if v is not None
        }
        try:
            return ServerSettings.model_validate({**self.model_dump(), **flags})
        except ValidationError as exc:
            raise ConfigError(_flag_problems(exc)) from None


@runtime_checkable
class _PathLike(Protocol):
    """A path, such as a flag's ``Path``; the domain leaves ``pathlib`` to the layers above."""

    def __fspath__(self) -> str: ...


def _flag_problems(error: ValidationError) -> str:
    """``error``'s problems, one per line, each naming the flag and saying why."""
    return "\n".join(f"{_flag(problem['loc'][0])}: {problem['msg']}" for problem in error.errors())


def _flag(setting: object) -> str:
    """The command-line flag that sets the server setting ``setting``."""
    return "--" + str(setting).replace("_", "-")


_SHA256 = re.compile(r"[0-9A-F]{64}")
"""A SHA-256 fingerprint without colons or spaces, in uppercase."""


def client_fingerprint(der: bytes) -> str:
    """The SHA-256 fingerprint of the certificate ``der``, in DER, as colon-separated
    uppercase hex."""
    return ":".join(f"{byte:02X}" for byte in hashlib.sha256(der).digest())


def is_revoked(fingerprint: str, revoked: Iterable[str]) -> bool:
    """Whether ``fingerprint`` is among the ``revoked`` ones, which may be written in either
    case and with or without colons."""
    return _bare(fingerprint) in {_bare(entry) for entry in revoked}


def _bare(fingerprint: str) -> str:
    """``fingerprint`` without colons or spaces, in uppercase."""
    return fingerprint.replace(":", "").replace(" ", "").upper()


class _UserConfig(BaseModel):
    """The part of the user config the server reads; the rest is left to others."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    server: ServerSettings = ServerSettings()


def load_server(data: dict[str, Any]) -> ServerSettings:
    """The server settings in ``data``, a user config file's contents, over the defaults; its
    tables but ``[server]`` are ignored.

    Raises :class:`ConfigError` naming the key if ``[server]`` is invalid.
    """
    try:
        return _UserConfig.model_validate(data).server
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc)) from None


_WILDCARDS = {"0.0.0.0": (LOCALHOST, "127.0.0.1"), "::": (LOCALHOST, "::1", "127.0.0.1")}
"""The hosts that listen on every address, each with the names reaching it here: ``0.0.0.0``
listens on IPv4 only, and ``::`` is dual-stack."""


def local_hostname(host: str, names: Iterable[str]) -> str | None:
    """The name a frontend on this machine connects by to a server listening on ``host`` whose
    certificate gives ``names``: one of :func:`local_candidates` the certificate covers; ``None``
    if it covers none."""
    return next((c for c in local_candidates(host) if _named(c, names)), None)


def local_candidates(host: str) -> tuple[str, ...]:
    """The names a frontend on this machine may reach a server listening on ``host`` by, the
    first preferred."""
    if host in _WILDCARDS:
        return _WILDCARDS[host]
    if is_loopback(host):
        return (host, LOCALHOST)
    return (host,)


def _named(candidate: str, names: Iterable[str]) -> bool:
    """Whether a certificate giving ``names`` covers ``candidate``, a hostname or address."""
    return any(_covers(name, candidate) for name in names)


def _covers(name: str, candidate: str) -> bool:
    """Whether the certificate name ``name`` covers ``candidate``: the same address, the same
    hostname in any case, or a wildcard ``*.`` standing for its first label."""
    address, wanted = _address(name), _address(candidate)
    if address is not None or wanted is not None:
        return address == wanted
    name, candidate = name.lower(), candidate.lower()
    if name.startswith("*."):
        return candidate.partition(".")[2] == name[2:]
    return name == candidate


def _address(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """``host`` as an IP address; ``None`` if it's a hostname."""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


class LocalTls(BaseModel):
    """How a frontend on this machine reaches a server serving TLS: showing a client
    certificate if ``mutual``, trusting the CA certificate at ``ca``, and connecting by
    ``hostname``, which the server's certificate gives."""

    model_config = ConfigDict(frozen=True, strict=True)

    mutual: bool
    ca: str
    hostname: str


class RunningServer(BaseModel):
    """A running ``orbit serve``, as its run file says: the ``url`` it listens at, in the
    process ``pid``, and, if it serves TLS, how a frontend on this machine reaches it."""

    model_config = ConfigDict(frozen=True, strict=True)

    url: str
    pid: int = Field(gt=0)
    tls: LocalTls | None = None

    @property
    def local_url(self) -> str:
        """The URL a frontend on this machine connects to: :attr:`url`, by the hostname its TLS
        certificate gives, if any."""
        if self.tls is None:
            return self.url
        parts = urlsplit(self.url)
        assert parts.port is not None  # The run file's URL is serve's, which has a port.
        return parts._replace(netloc=netloc(self.tls.hostname, parts.port)).geturl()


def parse_running(text: str) -> RunningServer | None:
    """The server a run file's JSON ``text`` names; ``None`` when it's unreadable."""
    try:
        return RunningServer.model_validate_json(text)
    except ValidationError:
        return None
