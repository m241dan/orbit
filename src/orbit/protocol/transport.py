import ipaddress
from collections.abc import Mapping

NORMAL = 1000

GOING_AWAY = 1001

POLICY_VIOLATION = 1008

MESSAGE_TOO_BIG = 1009

SHUTTING_DOWN = "orbit serve is shutting down"

UNAUTHORIZED = 401

FORBIDDEN = 403

UNAVAILABLE = 503

CERTIFICATE_CHALLENGE = "ClientCertificate"

DEFAULT_MAX_MESSAGE_MB = 64

LOCALHOST = "localhost"

KEY_READABLE = (
    "The private key can be read by others. {path} must be readable by you alone: run"
    " chmod 600 {path}."
)


def bearer_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def bearer_token(headers: Mapping[str, str] | None) -> str:
    scheme, _, token = (headers or {}).get("authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def is_loopback(host: str) -> bool:
    if host.lower() == LOCALHOST:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def netloc(host: str, port: int) -> str:
    return f"{wrap_host(host)}:{port}"


def wrap_host(host: str) -> str:
    return f"[{host}]" if ":" in host else host
