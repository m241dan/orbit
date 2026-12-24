---
type: concept
title: Finding the server
description: How a frontend started here finds the orbit serve running on its state directory, over TLS too, and what it does with none.
covers:
  - src/orbit/cli/finding.py
  - src/orbit/cli/joining.py
  - src/orbit/client/probe.py
  - src/orbit/agent/external/run_file.py
---

# Finding the server

Without `--connect` or `--remote`, a frontend started here looks for the `orbit serve` running on
its state directory, from the run file there, and connects to it as `--connect` does (see
[Connecting](connecting.md)): `orbit web`, `orbit status`, `orbit batch`, `orbit habitat` and
`orbit overview` do, and so does `orbit-tui chat`, outside this repository. A run file whose
process is gone, or a server that can't be reached at all, is ignored, and the frontend does what
it does with none: `orbit web`, `orbit status`, `orbit batch` and `orbit habitat` say none is
running, each as its own page says, while `orbit overview` and `orbit-tui chat` run their backend
in-process. A server found is never
bypassed: if it refuses the token, or the token file can't be read, the frontend stops with status 2,
naming the token file, and if it refuses the handshake, such as a revoked client certificate or
one its client CA didn't sign, or a client certificate it requires and wasn't shown, the frontend
stops with status 2 saying what's wrong, as listed in [TLS and connection errors](connection-errors.md); a
frontend that can run a backend of its own adds how, as `orbit-tui chat` adds that `--local` runs
one here instead. `--ca` given replaces the CA the run file records, and
`--token-file`, or `--cert` and `--key`, the token or the local client certificate, as they do
with `--remote`. Only servers of the same account on the same machine are found this way; for
any other, give `--connect` its URL, or name it in `[remotes]`. `orbit-tui chat --local` skips the
search and always runs in-process.

A server serving TLS is found too. Its run file records the CA to trust, `ca` in `[server]`, or
`client_ca` without one, and the hostname to connect by: one its certificate gives as a subject
alternative name, `localhost` first for a server listening on every address, then `127.0.0.1` for
`0.0.0.0`, or `::1` and then `127.0.0.1` for `::`; the host itself first for one on loopback,
then `localhost`; and the host itself otherwise. With no CA set, or a certificate that names none
of these, `orbit serve` starts anyway with a warning that local discovery won't work, saying why,
and frontends here find none unless given `--connect`. Under mTLS the frontend shows the client
certificate `local_client_cert` and `local_client_key` in `[server]` name, from the same
`config.toml`, rather than the token: make one with the client CA as in [Client certificates](client-certificates.md),
or the one `--cert` and `--key` give. Without either it stops with status 2, naming the two
keys, rather than taking the server for none;
a key others can read stops it with status 2 and the `chmod 600` that fixes it, as do files that
can't be read. A server found whose TLS handshake fails in a way that would fail again stops it with
status 2 too, saying why, rather than taking it for none: the recorded CA didn't sign its
certificate (as when `client_ca` stands in for a missing `ca`), the certificate has expired, or
under mTLS the local client certificate is revoked or wasn't signed by the client CA. Only a server
that can't be reached at all counts as none found.

The [serve and connect plan](../plans/00009-feature-serve-and-connect.md) records the requirements.
