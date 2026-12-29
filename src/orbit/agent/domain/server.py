import hashlib
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from orbit.agent.domain.config_errors import ConfigError, load_section
from orbit.agent.domain.hosts import HIGHEST_PORT, parse_written_address
from orbit.protocol import DEFAULT_MAX_MESSAGE_MB
from orbit.protocol.transport import LOCALHOST, is_loopback, netloc

DEFAULT_MAX_CODERS = 4

DEFAULT_MAX_CHECKS = 2

DEFAULT_MAX_BACKGROUND_TESTS = 0

EXPIRY_WARNING = timedelta(days=14)

TlsMode = Literal["off", "tls", "mtls"]

_NEEDED: dict[TlsMode, tuple[str, ...]] = {
    "off": (),
    "tls": ("cert", "key"),
    "mtls": ("cert", "key", "client_ca"),
}


class TlsSettings(BaseModel):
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
    settings = TlsSettings(tls="mtls", cert=cert, key=key, client_ca=client_ca)
    return settings.model_dump(exclude_none=True)


def suggest_ca_setting(ca: str) -> dict[str, str]:
    return TlsSettings(ca=ca).model_dump(exclude_defaults=True)


def missing_tls_key(settings: TlsSettings) -> str | None:
    return next((key for key in _NEEDED[settings.tls] if getattr(settings, key) is None), None)


class CertificateDates(StrEnum):
    VALID = "valid"
    EXPIRING = "expiring"
    EXPIRED = "expired"
    NOT_YET_VALID = "not yet valid"


def certificate_dates(not_before: datetime, not_after: datetime, now: datetime) -> CertificateDates:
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


class ServerSettings(TlsSettings):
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
        strict=False,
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
    max_background_tests: int = Field(
        default=DEFAULT_MAX_BACKGROUND_TESTS,
        ge=0,
        description="How many background tests run at once across the workspaces served; 0 for"
        " any number.",
    )
    background_tests: bool = Field(
        default=True,
        description="Whether background tests run at all; false starts none anywhere and refuses"
        " every run asked for.",
    )
    min_free_memory_gb: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
        description="Accepted and ignored, so older config files still load.",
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
        return self.tls != "off"

    @property
    def mutual(self) -> bool:
        return self.tls == "mtls"

    @property
    def uses_token(self) -> bool:
        return not self.mutual

    def with_flags(self, given: Mapping[str, object]) -> ServerSettings:
        """Raises :class:`ConfigError` naming the flag if one of ``given`` is invalid."""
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
    def __fspath__(self) -> str: ...


def _flag_problems(error: ValidationError) -> str:
    return "\n".join(f"{_flag(problem['loc'][0])}: {problem['msg']}" for problem in error.errors())


def _flag(setting: object) -> str:
    return "--" + str(setting).replace("_", "-")


_SHA256 = re.compile(r"[0-9A-F]{64}")


def client_fingerprint(der: bytes) -> str:
    return ":".join(f"{byte:02X}" for byte in hashlib.sha256(der).digest())


def is_revoked(fingerprint: str, revoked: Iterable[str]) -> bool:
    return _bare(fingerprint) in {_bare(entry) for entry in revoked}


def _bare(fingerprint: str) -> str:
    return fingerprint.replace(":", "").replace(" ", "").upper()


def load_server(data: dict[str, Any]) -> ServerSettings:
    """Raises :class:`ConfigError` naming the key if ``[server]`` is invalid."""
    return load_section(data, "server", ServerSettings)


_WILDCARDS = {"0.0.0.0": (LOCALHOST, "127.0.0.1"), "::": (LOCALHOST, "::1", "127.0.0.1")}


def local_hostname(host: str, names: Iterable[str]) -> str | None:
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
    return any(_covers(name, candidate) for name in names)


def _covers(name: str, candidate: str) -> bool:
    address, wanted = parse_written_address(name), parse_written_address(candidate)
    if address is not None or wanted is not None:
        return address == wanted
    name, candidate = name.lower(), candidate.lower()
    if name.startswith("*."):
        return candidate.partition(".")[2] == name[2:]
    return name == candidate


class LocalTls(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True)

    mutual: bool
    ca: str
    hostname: str


class RunningServer(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True)

    url: str
    pid: int = Field(gt=0)
    tls: LocalTls | None = None

    @property
    def local_url(self) -> str:
        if self.tls is None:
            return self.url
        parts = urlsplit(self.url)
        assert parts.port is not None
        return parts._replace(netloc=netloc(self.tls.hostname, parts.port)).geturl()


def parse_running(text: str) -> RunningServer | None:
    try:
        return RunningServer.model_validate_json(text)
    except ValidationError:
        return None
