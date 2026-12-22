---
type: concept
title: Connecting
description: How a frontend joins a running orbit serve with --connect, what it verifies, and how its connection is retried when it drops.
covers:
  - src/orbit/cli/joining.py
  - src/orbit/client/session.py
  - src/orbit/client/upgrade.py
  - src/orbit/client/tls.py
---

# Connecting

`--connect <url>` has a frontend join a running `orbit serve` rather than the one found running
here (see [Finding the server](finding-the-server.md)): `orbit web` and `orbit status` take it,
as does a client built on `orbit.client` outside this repository, such as `orbit-tui chat`;
`orbit overview`, `orbit batch` and `orbit habitat` join the one found running here, showing it
the same files. It takes a `wss://` URL, to a
server serving
TLS, or a `ws://` one to loopback (`127.0.0.1`, `::1`, `localhost`); a `ws://` URL to any other
host stops it with status 2 before connecting, as it would carry the token unencrypted. Over TLS
it always verifies the server: its certificate must be signed by the CA in the file `--ca <path>`
names, or by one the system trusts without `--ca`, and must name the host connected to. There's
no way to turn either check off. A CA file that can't be read stops it with status 2. It shows
the token in `token` in the config directory, or in the file `--token-file <path>` names; a token
file that can't be read stops it with status 2. To a server serving mTLS it shows the client
certificate `--cert <path>` and `--key <path>` give instead (see [Client certificates](client-certificates.md)).
`--state-dir` says where a control plane run here keeps its state, and so finds
one running here, which a frontend joining by URL has no use for: with `--connect` it stops the
frontend with status 2. Any
number of frontends can connect at once, each showing what the others do; closing one disconnects
it and leaves the server running.

## Reconnecting

A frontend that stays connected, on `orbit.client`'s `WebSocketSession`, reconnects on its own if
the connection is lost, waiting half a second at first and
doubling the wait up to ten seconds, and catches up on what it missed. Meanwhile a command is
refused as not connected. A token the server
refuses ends the connection for good, with a message naming the token file,
without retrying; so does a connection that can't be made safely as asked: a server certificate that
isn't trusted, doesn't name the host or fails verification otherwise, a server speaking TLS to
a `ws://` URL or plaintext to a `wss://` one, or under mTLS a client certificate missing,
rejected or revoked, each with its message from
[TLS and connection errors](connection-errors.md). A server closing the
connection before answering is taken as speaking TLS, or as refusing the client certificate, only
until the frontend first connects; after that it's retried, as a server restarting, or a proxy whose
backend is down, closes connections that way too. Likewise the connection ends, with the reason, when it closes in a way
reconnecting would only repeat: a message over the size limit, sent either way, the server
refusing the frontend's `Hello` as incompatible (a frontend and a serve speaking different protocol
versions, as after upgrading one of them), or an event from the server the frontend can't read.
The web app reconnects from the browser by the same waits, and says how the link stands in its
banner and modals (see [Connecting the web app](../web/connection.md)).

The [serve and connect plan](../plans/00009-feature-serve-and-connect.md) records the requirements.
