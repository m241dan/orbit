---
type: concept
title: The token
description: The token frontends show orbit serve, who may read it, and rotating it.
covers:
  - src/orbit/agent/external/token_file.py
  - src/orbit/client/token.py
  - src/orbit/cli/maintenance.py
---

# The token

A frontend connects by showing the token in `token` in the config directory, sent
as `Authorization: Bearer <token>`; without it the connection is refused with HTTP 401. `orbit
serve` makes it on first start, 32 random bytes, in a file readable by you alone, and reuses it
after, making its directory readable by you alone if it has to make it. The directory must not
be writable by others, who could replace the token with one they know: a token file in a directory
others can write, or a token file others can read, stops it with status 2 and the `chmod 700` or
`chmod 600` that fixes it (under mTLS, which asks for no token, it's never read or made). Two `orbit serve`s making the token at once agree on it: the first to
write it wins, and the other uses that one. The
token grants full control of the control plane: anyone who has it can run agents in your
repository with the access you give them. It's never printed or logged; don't share it. To connect
from another machine, copy it over a trusted channel, such as `scp ~/.config/orbit/token
other:.config/orbit/token`, and reach the server over TLS (see [TLS](tls.md)), or through an SSH tunnel to
a loopback server, such as `ssh -L 7433:127.0.0.1:7433 server`. The token stays required over
TLS; under mTLS the client certificate replaces it (see [Client certificates](client-certificates.md)).

`orbit token ensure [--config-dir PATH]` makes the token as `orbit serve` would, unless there's
one, which it leaves as it is, and says which, naming the file but never the token; it stops with
status 2 and the reason where `orbit serve` would. `deploy/setup.sh` runs it so the token exists
before the container stack first mounts it (see [The container's setup](container.md)).

`orbit token rotate [--config-dir PATH]` replaces the token with a new one, written whole or not at
all and readable by you alone, and says so, naming the file but never the token. A running `orbit
serve` reads the token for each frontend that connects, so the new one takes effect at once:
frontends connecting with the old token are refused with HTTP 401, while those already connected
stay connected. If a token leaks, rotate it, then restart `orbit serve` to drop every connection
made with it. An `orbit-tui chat` reads its token file again each time it reconnects, so one connected
on the server's machine picks up the new token when it reconnects, while a frontend on another
machine needs the new copy first. Copy the new token to your other machines as before, over a
trusted channel.

The [serve and connect plan](../plans/00009-feature-serve-and-connect.md) records the token's
requirements.
