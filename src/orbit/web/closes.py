"""The close codes the relay closes a browser's WebSocket with when the control plane can't be
joined, mirrored in the web app's ``web/src/link/closes.ts``."""

TOKEN_REFUSED_CLOSE = 4401
"""The control plane turned the token away, or the token file can't be read; the reason is the
refusal's message, as any frontend shows it, cut to fit a close frame and then ending in ``…``."""

HANDSHAKE_REFUSED_CLOSE = 4403
"""The connection can't be made safely as asked, and retrying would fail the same way; the
reason is ``orbit.client``'s message saying why and the fix, cut to fit a close frame and then
ending in ``…``, which often loses the fix."""

UNREACHABLE_CLOSE = 4502
"""The control plane couldn't be reached, or its WebSocket ended without a close frame."""

UNREACHABLE_REASON = "control plane unreachable"
"""The reason sent with :data:`UNREACHABLE_CLOSE`."""
