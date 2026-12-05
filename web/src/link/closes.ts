/**
 * The close codes the relay closes the app's WebSocket with when the control plane can't be
 * joined, mirroring `orbit.web.closes`; `tests/test_web_closes.py` holds the two equal.
 */

/** The control plane turned the token away, or the relay can't read the token file. */
export const TOKEN_REFUSED_CLOSE = 4401;

/** The connection can't be made safely as asked, and retrying would fail the same way. */
export const HANDSHAKE_REFUSED_CLOSE = 4403;

/** The control plane couldn't be reached, or its WebSocket ended without a close frame. */
export const UNREACHABLE_CLOSE = 4502;
