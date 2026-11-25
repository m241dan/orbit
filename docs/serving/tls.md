---
type: concept
title: TLS
description: The three modes orbit serve serves in, and the checks its certificate and key pass before it listens.
covers:
  - src/orbit/agent/external/tls.py
  - src/orbit/agent/external/tls_messages.py
  - src/orbit/agent/domain/server.py
---

# TLS

`orbit serve` serves in one of three modes, set by `tls` in `[server]` or `--tls`:

| Mode | URL | Use it when |
| --- | --- | --- |
| `off` (the default) | `ws://` | every frontend is on the same machine, or reaches it through an SSH tunnel or a reverse proxy that terminates TLS; plaintext listens on loopback alone |
| `tls` | `wss://` | frontends on other machines connect directly: traffic is encrypted, the server is verified by its certificate, and frontends show the token |
| `mtls` | `wss://` | each frontend machine should have an identity of its own that can be revoked alone: frontends show a client certificate the client CA signed rather than the token |

With `tls`, `orbit serve` needs `cert`, the server certificate, and `key`, its private key, both
PEM files; a mode missing one stops it with status 2, naming the key and its flag (`mtls` also
needs `client_ca`). Before listening it checks them, stopping with status 2 and the fix if the key
can be read by anyone but you (`chmod 600 <path>`), a file can't be read or isn't PEM, the key
isn't the certificate's, or the certificate has expired or isn't valid yet (naming its dates). A
certificate expiring within 14 days starts it with a warning. In a container, mount the
certificate and key with the config directory (see [Hosting in a container](container.md)). The certificate is read once, at
start: to renew it, replace the files (`orbit certs server` does) and restart `orbit serve`;
frontends reconnect on their own.

The [TLS, mTLS and named remotes plan](../plans/00011-feature-tls-and-remotes.md) records why each
mode exists, and why neither check a chat makes can be turned off.
