---
type: concept
title: Revoking a client certificate
description: Adding a lost machine's fingerprint to revoked, and when orbit serve reads it.
covers:
  - src/orbit/agent/domain/server.py
  - src/orbit/agent/external/control_plane.py
---

# Revoking a client certificate

To revoke a lost machine's certificate, find its fingerprint on its line of `orbit certs list`
(or its connect line, or what `orbit certs client` printed) and add it (in either case, with or
without colons) to `revoked` in `[server]`; `orbit certs list` then marks it `revoked`. Each
entry must be a full SHA-256 fingerprint, all 64 hex digits, as the connect line or `openssl x509
-noout -fingerprint -sha256` shows it; one cut short, with a stray character or from SHA-1 could
never match, so it's refused as invalid, naming the entry:

```toml
[server]
revoked = ["3F:A2:…:9C"]
```

`orbit serve` reads `revoked` afresh for each new connection, so there's no restart: the next
connection with that certificate is refused at the upgrade with HTTP 403, naming its fingerprint,
while one already open stays open until it disconnects (restart `orbit serve` to drop it). While
the config file is invalid, it warns and keeps the fingerprints it read last.

The [TLS, mTLS and named remotes plan](../plans/00011-feature-tls-and-remotes.md) records why
revoking needs no restart.
