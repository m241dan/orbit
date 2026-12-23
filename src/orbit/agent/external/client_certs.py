import asyncio
import ssl
from collections.abc import Callable
from typing import Any, cast

from cryptography import x509
from starlette.types import Receive, Scope, Send
from uvicorn.config import Config
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol
from websockets.http11 import Request

from orbit.agent.external import tls_messages

_OPENSSL_NO_TRUSTED_CA_ERRORS = frozenset({2, 18, 19, 20, 21})


class CertifiedHttpProtocol(H11Protocol):
    def __init__(self, config: Config, *args: Any, **kwargs: Any) -> None:
        super().__init__(config, *args, **kwargs)
        app = self.app

        async def certified(scope: Scope, receive: Receive, send: Send) -> None:
            _certify(scope, self.transport)
            await app(scope, receive, send)

        self.app = certified


class CertifiedWebSocketProtocol(WebSocketsSansIOProtocol):
    def handle_connect(self, event: Request) -> None:
        super().handle_connect(event)
        accepted_scope = getattr(self, "scope", None)
        if accepted_scope is not None:
            _certify(accepted_scope, self.transport)


def _certify(scope: Scope, transport: asyncio.Transport) -> None:
    der = _peer_certificate(transport)
    if der is not None:
        chain = [ssl.DER_cert_to_PEM_cert(der)]
        scope.setdefault("extensions", {})["tls"] = {"client_cert_chain": chain}


def _peer_certificate(transport: asyncio.Transport) -> bytes | None:
    ssl_object = transport.get_extra_info("ssl_object")
    if ssl_object is None:
        return None
    return cast(bytes | None, ssl_object.getpeercert(binary_form=True))


def client_certificate(scope: Scope) -> bytes | None:
    chain = scope.get("extensions", {}).get("tls", {}).get("client_cert_chain") or []
    return ssl.PEM_cert_to_DER_cert(chain[0]) if chain else None


def certificate_subject(der: bytes) -> str:
    return x509.load_der_x509_certificate(der).subject.rfc4514_string()


def refused_client(error: ssl.SSLError, client_ca: str) -> str | None:
    if (
        isinstance(error, ssl.SSLCertVerificationError)
        and error.verify_code in _OPENSSL_NO_TRUSTED_CA_ERRORS
    ):
        return tls_messages.CLIENT_CERT_UNTRUSTED.format(client_ca=client_ca)
    return None


def reporting_handshakes(say: Callable[[str], None], client_ca: str) -> type[ssl.SSLObject]:

    class Reporting(ssl.SSLObject):
        def do_handshake(self) -> None:
            try:
                super().do_handshake()
            except ssl.SSLWantReadError, ssl.SSLWantWriteError:
                raise
            except ssl.SSLError as error:
                message = refused_client(error, client_ca)
                if message is not None:
                    say(message)
                raise

    return Reporting
