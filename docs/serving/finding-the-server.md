---
type: concept
title: Finding the server
description: How orbit-tui chat finds the orbit serve running on its state directory, over TLS too, and --local.
covers:
  - src/orbit/cli/joining.py
  - src/orbit/client/probe.py
  - src/orbit/agent/external/run_file.py
---

# Finding the server

Without `--connect`, `orbit-tui chat` looks for the `orbit serve` running on
its state directory, from the run file there, and connects to it as `--connect` does, the
workspace picker highlighting the workspace of the repository it runs in, or offering to add it,
printing nothing extra: the backend flags stop
it with status 2, saying they belong on `orbit serve` or call for `--local`, and `--new` and
`--name` open a new session in the workspace picked. A run file whose process is gone, or a server that
can't be reached at all, is ignored, and the chat runs in-process as usual. A server found is never
bypassed: if it refuses the token, or the token file can't be read, the chat stops with status 2,
naming the token file, and if it refuses the handshake, such as a revoked client certificate or
one its client CA didn't sign, or a client certificate it requires and wasn't shown, the chat
stops with status 2 saying what's wrong, as listed in [TLS and connection errors](connection-errors.md), and that
`--local` runs one here instead. `--ca` given replaces the CA the run file records, and
`--token-file`, or `--cert` and `--key`, the token or the local client certificate, as they do
with `--remote`. Only servers of the same account on the same machine are found this way; for
any other, give `--connect` its URL, or name it in `[remotes]`. `--local` skips the search and
always runs in-process, taking the backend flags; it can't go with `--connect` or `--remote`.
A chat running in-process, with `--local` or with no server found, has nothing to show
`--token-file`, `--ca`, `--cert` or `--key`, so they stop it with status 2 rather than being
ignored. `--state-dir`, which it finds a server by, and the backend flags work as ever.

A server serving TLS is found too. Its run file records the CA to trust, `ca` in `[server]`, or
`client_ca` without one, and the hostname to connect by: one its certificate gives as a subject
alternative name, `localhost` first for a server listening on every address, then `127.0.0.1` for
`0.0.0.0`, or `::1` and then `127.0.0.1` for `::`; the host itself first for one on loopback,
then `localhost`; and the host itself otherwise. With no CA set, or a certificate that names none
of these, `orbit serve` starts anyway with a warning that local discovery won't work, saying why,
and chats here run in-process unless given `--connect`. Under mTLS the chat shows the client
certificate `local_client_cert` and `local_client_key` in `[server]` name, from the same
`config.toml`, rather than the token: make one with the client CA as in [Client certificates](client-certificates.md),
or the one `--cert` and `--key` give. Without either it stops with status 2, naming the two
keys, rather than running in-process;
a key others can read stops it with status 2 and the `chmod 600` that fixes it, as do files that
can't be read. A server found whose TLS handshake fails in a way that would fail again stops it with
status 2 too, saying why, rather than running in-process: the recorded CA didn't sign its
certificate (as when `client_ca` stands in for a missing `ca`), the certificate has expired, or
under mTLS the local client certificate is revoked or wasn't signed by the client CA. Only a server
that can't be reached at all leaves the chat in-process.

The [serve and connect plan](../plans/00009-feature-serve-and-connect.md) records the requirements.
