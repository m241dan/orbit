---
type: concept
title: Transport
description: How orbit serve carries the protocol over a WebSocket, with its TLS modes, authentication, frames, message limit, slow clients, close codes and health checks.
covers:
  - src/orbit/protocol/transport.py
  - src/orbit/agent/external/control_plane.py
  - src/orbit/client/*.py
---

# Transport

`orbit serve` serves the protocol over a WebSocket, at the URL it prints and writes to its run
file (`ws://127.0.0.1:7433/` by default). Each WebSocket is a connection of its own, with
its own handshake and stream: it starts with `Hello` like any other, and what it's sent follows
the rules of this area's concepts, so every connection gets every event of the session it views
and of none, outcomes of other connections' commands included, but for the events answering one
connection (`CONNECTION_EVENTS`, listed in [Envelopes](envelopes.md)), which reach only it, or
the connections watching a stream.

- **TLS**: with `tls = "off"` (the default) the server speaks plaintext `ws://` and listens on
  loopback alone. With `tls = "tls"` (`--tls tls`) it terminates TLS itself with the server
  certificate and key in `[server]` (`cert`, `key`), at a `wss://` URL, on any address; clients
  verify the certificate and its hostname. With `tls = "mtls"` the handshake also asks for a
  client certificate, and drops the connection if it shows one the CA in `client_ca` didn't
  sign; one that shows none gets through the handshake, for the health checks, and is answered
  HTTP 401 on the upgrade and every other path, with `WWW-Authenticate: ClientCertificate`.
  TLS changes nothing above the WebSocket.
- **Authentication** is on the upgrade: the request must carry `Authorization: Bearer <token>`,
  the token in the token file of the server's config directory. Without it, or with another
  token, the server answers HTTP 401 and no WebSocket opens. Under mutual TLS the client
  certificate is the identity instead and any token is ignored; one whose SHA-256 fingerprint is
  in `[server] revoked` is answered HTTP 403, naming the fingerprint.
- **Frames**: each envelope is one text frame, in the wire format (see
  [Wire format](wire-format.md)). A frame that can't be decoded but has a `command_id` is
  answered with `CommandRefused` coded `unknown` for a command type the server doesn't know, else
  `invalid`; the connection stays open. One without a readable `command_id`, such as text that
  isn't JSON, or a binary frame, closes the WebSocket with code 1008 and the decoding error as
  the reason.
- **The message limit** is the server's: 64 MiB each way by default (`max_message_mb` in
  `[server]` of the server's `config.toml`), enforced by the server both on the frames it
  accepts and on the events it sends. A larger frame from the frontend, or an event too large to
  send to it, closes the WebSocket with code 1009 and a reason saying how large it was. The
  frontend sets no limit of its own, taking any event the server sends, so a server with a
  raised limit is followed. A frontend doesn't reconnect after a 1009, as replaying what it
  missed would send the same event again.
- **Slow clients**: the server holds at most 10,000 events unsent to one connection. One more
  closes the WebSocket with code 1008 and the reason `too far behind`, and the session and its
  other connections carry on; the frontend reconnects with `Hello`'s `since` to catch up (see
  [Sequencing and reconnecting](sequencing.md)).
- **Shutting down**: as the server stops, after cancelling the work in progress, it closes every
  WebSocket with code 1001 and the reason `orbit serve is shutting down`. An upgrade that
  arrives as it stops is answered HTTP 503, with that reason as the body, and no WebSocket opens.
- A stream that ends otherwise, as an incompatible `Hello`'s does, closes the WebSocket with code
  1000. A frontend doesn't reconnect after it, as the same `Hello` would be refused again.
- **Close reasons** hold at most 123 bytes, the limit RFC 6455 sets on a close frame's reason. A
  longer one, such as a long decoding error, is cut between characters to fit, ending in `…`, the
  same cut [orbit web](../serving/orbit-web.md) makes of the reasons it sends the browser.
- **Health checks**: `GET /healthz` and `GET /readyz` answer on the same port without the token,
  in `application/health+json`, the IETF health-check draft's minimal form; the status code is
  the contract. `/healthz` answers 200 `{"status": "pass"}` while the server runs. `/readyz`
  answers 200 `{"status": "pass"}` once the store is open, the workspaces loaded and frontends
  accepted, with storage working; 200 `{"status": "warn", "output": "read_only"}` while another
  orbit owns the repository of any workspace served; and otherwise 503 `{"status": "fail",
  "output": <reason>}`, the reason `starting`, `shutting_down` or `storage_halted`. Neither says
  more: no version, paths or checks. Under mutual TLS neither needs a client certificate.

Work doesn't depend on any frontend: queued work goes on to the end with none connected.
