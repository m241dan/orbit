---
type: concept
title: Client certificates
description: Mutual TLS, what orbit serve asks of clients, orbit certs client, and chats showing a certificate.
covers:
  - src/orbit/cli/certs.py
  - src/orbit/agent/external/client_certs.py
  - src/orbit/agent/external/tls.py
  - src/orbit/client/tls.py
---

# Client certificates

With `tls = "mtls"` (`--tls mtls --client-ca <path>`), `orbit serve`
needs `client_ca` too, the CA that signs client certificates. The TLS handshake asks for a
certificate and refuses one that CA didn't sign before any WebSocket opens; a client that shows
none is let through the handshake, for the health checks, but turned away from the WebSocket,
and every other path, with HTTP 401. Either way `orbit serve` prints a line saying why. The
certificate is the client's identity: the token isn't asked for, and any sent is ignored, so
`orbit serve` neither reads nor makes the token file, and its directory's permissions don't matter. Each
connect line names the certificate's subject and SHA-256 fingerprint, such as `orbit-tui 0.1.0
connected from 192.168.1.30:51234 as CN=laptop (3F:A2:…:9C).`

`orbit certs client` issues a certificate for each client machine, signed by the CA `orbit certs
init` made, which `init`'s lines name as `client_ca` too:

```sh
orbit certs client laptop
```

It writes `clients/laptop.pem` and `clients/laptop-key.pem` in `certs/`, the key readable by you
alone: a certificate named `CN=laptop`, for client authentication, valid for a year or `--days`,
with `--key-type` as for `init`. It prints their paths and the certificate's SHA-256
fingerprint, as connect lines show it and `revoked` takes it. As the name names the files, it's
up to 64 letters, digits, dots, dashes and underscores, starting with a letter or digit and not
ending in `-key` in any case, as `laptop-key.pem` is `laptop`'s key, so a client named
`laptop-key` would share it; another stops it with status 2, writing nothing. Bundle them for the
client machine with `--bundle`, as [Bundles](bundles.md) says, or copy the pair and `ca.pem` there over a trusted
channel, such as `scp`, for `orbit-tui chat`'s `--cert`, `--key` and `--ca`. A missing `ca.pem` or CA
key stops it with status 2, as for `orbit certs server`.

A name that already has a certificate stops it with status 2, as a new one would leave the old
working. `--force` issues a new one anyway, moving the old pair to `certs/old-<UTC timestamp>/`
and printing the old certificate's fingerprint, to add to `revoked` (see [Revoking a client certificate](revoking.md)) to stop it
working:

```sh
orbit certs client laptop --force
```

`orbit-tui chat` with `--cert` and `--key` shows the certificate rather than the token, so they
don't go with `--token-file`; one without the other, a key others can read (`chmod 600`), or
files that can't be read or don't match stop it with status 2.

The [TLS, mTLS and named remotes plan](../plans/00011-feature-tls-and-remotes.md) records why clients
have certificates of their own, and the
[health checks and container hosting plan](../plans/00012-feature-health-and-container.md) why one
showing none passes the handshake.
