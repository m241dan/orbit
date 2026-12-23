import ssl
from datetime import timedelta

from orbit.client.upgrade import open_connection

PROBE_WAIT = timedelta(seconds=5)


async def accepts(url: str, token: str | None, ssl_context: ssl.SSLContext | None = None) -> bool:
    """Whether the control plane at ``url`` takes a connection showing ``token``, or else the client
    certificate in ``ssl_context``; ``False`` if it can't be reached. Raises
    :class:`TokenRejected` if it turns the token away, and :class:`HandshakeRefused` if it can't
    be reached safely."""
    websocket = await open_connection(
        url, token, ssl_context=ssl_context, open_timeout=PROBE_WAIT.total_seconds()
    )
    if websocket is None:
        return False
    async with websocket:
        return True
