---
type: concept
title: Keeping the CA's key offline
description: Moving ca-key.pem off the server, and giving it to orbit certs with --ca-key.
covers:
  - src/orbit/cli/certs.py
  - src/orbit/agent/external/certificates.py
---

# Keeping the CA's key offline

`ca-key.pem` signs the certificates the server and its clients
trust, so whoever reads it can make their own. `orbit certs` leaves it in `certs/`, so the
server's account can renew the server certificate and issue client certificates unattended; to
keep it off the server, move it, once `init` is done, to a drive kept offline or another machine:

```sh
mv ~/.config/orbit/certs/ca-key.pem /media/offline/orbit-ca-key.pem
```

`orbit serve` never reads it (`client_ca` is `ca.pem`, which stays). Then `orbit certs server`
and `orbit certs client` take `--ca-key` with where it is, with the drive mounted; without it they
stop with status 2, saying the CA's key isn't in `certs/` and naming `--ca-key`:

```sh
orbit certs client laptop --ca-key /media/offline/orbit-ca-key.pem
```

A key that isn't the CA's in `ca.pem`, or isn't an Ed25519 or ECDSA key in PEM without a
passphrase, stops them with status 2 too.

The [orbit certs plan](../plans/00026-feature-orbit-certs.md) records why the key stays in `certs/`
unless you move it.
