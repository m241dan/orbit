---
type: concept
title: Certificates
description: The private CA and server certificate orbit certs init makes, renewing it with orbit certs server, and orbit certs list.
covers:
  - src/orbit/cli/certs.py
  - src/orbit/agent/application/certificate_issuing.py
  - src/orbit/agent/external/certificates.py
  - src/orbit/agent/domain/certificate_list.py
  - src/orbit/agent/domain/certificate_names.py
  - src/orbit/agent/domain/server.py
---

# Certificates

`orbit certs` makes them all: a private CA, the server's certificate, and one
for each client machine under mutual TLS, bundled to copy to it; it renews them, lists them for
revoking, and leaves the CA's key wherever you keep it. (Or make them with openssl, as in
[Certificates with openssl](openssl.md).) To set up, `orbit certs init` makes a private CA and a
server certificate it signs, for the hostnames and IP addresses frontends reach the server by
(here `orbit.example.lan` and its address):

```sh
orbit certs init orbit.example.lan 192.168.1.20
```

It writes them to `certs/` in the config directory (`--config-dir` applies): `ca.pem` and
`ca-key.pem`, the CA, and `server.pem` and `server-key.pem`, the server's certificate and key, the
keys and `certs/` readable by you alone. The server certificate holds the names given, IP addresses
as such, then `localhost` and `127.0.0.1`, so chats on the server's machine reach it too; with no
names, it's for the machine's hostname. Keys are Ed25519; `--key-type p256` makes ECDSA P-256 keys
instead, for a browser or load balancer in front that needs them. The CA is valid for 10 years and
the server certificate for one, or `--days` (up to 3650; the CA stays 10 years). It leaves your
`config.toml` alone, printing the `[server]` lines to put there for mutual TLS (`tls = "mtls"`, and
`cert`, `key` and `client_ca` naming the files); for TLS without client certificates, use `tls =
"tls"`, with `ca` in place of `client_ca`. `ca-key.pem` signs certificates the server trusts, so
keep it secret (see [Keeping the CA's key offline](ca-key-offline.md)).

A second `init` stops with status 2, as a new CA would invalidate every client certificate the
old one signed; `--force` replaces it. Any of the four files already there are first moved to
`certs/old-<UTC timestamp>/`, so nothing is lost. A name that's neither a hostname (dot-separated
labels of up to 63 letters, digits, `-` and `_`, none starting or ending with `-`, the first maybe
`*`, as in `*.example.com`, and maybe a dot at the end, up to 253 characters in all without it) nor
an IP address stops it with status 2 before anything is moved, and files that can't be moved or
written stop it with status 2, naming the file and the fix. The CA is named `orbit CA (<hostname>)`
and the server certificate for its first name; a name past the 64 bytes a certificate's name holds
is cut short there with `…`, while the names the certificate holds, which clients check, stay
whole.

Under `tls`, `server.pem` and `server-key.pem` stay on the server; copy `ca.pem` and the token to
each client machine over a trusted channel, such as `scp`. Then connect by a name the certificate
gives, trusting the CA (see [Connecting](connecting.md)):

```sh
orbit-tui chat --connect wss://orbit.example.lan:7433/ --ca ~/.config/orbit/tls/work-ca.pem
```

To renew the server certificate, before it expires (`orbit certs list` shows when) or to change
its names, run `orbit certs server` with the names (none for the machine's hostname, as for
`init`):

```sh
orbit certs server orbit.example.lan 192.168.1.20
```

It moves `server.pem` and `server-key.pem` to `certs/old-<UTC timestamp>/` and writes new ones
the CA signs, holding the names, `localhost` and `127.0.0.1`; `--key-type` and `--days` work as
for `init`. `orbit serve` uses them once restarted. The CA stays, so clients need nothing new.
Without `ca.pem` it stops with status 2, pointing to `orbit certs init`, and without the CA's key
it stops with status 2, naming `--ca-key` (see [Keeping the CA's key offline](ca-key-offline.md)).

With `--keep`, it keeps the names the server certificate holds, in order, and adds those given
that it lacks (the machine's hostname, given none):

```sh
orbit certs server --keep orbit
```

When the certificate holds every name given already, it writes nothing and says so, so it can be
run again and again, as `deploy/setup.sh` does to have the certificate name `orbit`. Without a
`server.pem`, or with one it can't read, it stops with status 2, saying which.

## Listing them

`orbit certs list` shows each certificate in `certs/`, one per line, leaving out those moved to
`old-<UTC timestamp>/`: its kind (`CA`, `server` or `client`), its name (its CN, or a client's
file name), the names a server certificate holds, the date it expires and the days left, and its
SHA-256 fingerprint. It marks one past its expiry date `expired`, one expiring within 14 days
`expires soon` (renew it before then), one whose validity hasn't started `not yet valid`, and a
client certificate whose fingerprint is in `revoked` (see [Revoking a client certificate](revoking.md)) `revoked`:

```text
CA      orbit CA (box)                   2036-10-22  3650 days left              E4:53:…:1C
server  box (box, localhost, 127.0.0.1)  2027-10-25  365 days left               CF:75:…:B1
client  laptop                           2027-10-25  365 days left, revoked      FE:01:…:DE
client  phone                            2026-11-04  10 days left, expires soon  F7:4D:…:89
```

Without `certs/` it says there are no certificates, pointing to `orbit certs init`. A file there
that isn't a certificate in PEM, or an invalid `config.toml`, stops it with status 2.

## Where the code is

The `orbit certs` commands in `src/orbit/cli/certs.py` parse their options, call a workflow and
print what it returns. The workflows, `init_certificates`, `renew_server` and
`issue_client_certificate` in `orbit.agent.application.certificate_issuing`, decide and sequence
the work against the `CertificateFiles` port in `application/ports.py`, which `CertsDir` in
`orbit.agent.external.certificates` implements: each sets the old files aside, then writes each
key before its certificate, so a failure partway leaves the old files whole in
`certs/old-<UTC timestamp>/`. Each returns the files written, the directory set aside, if any,
and the fingerprint of a client certificate it replaced, or a refusal (`CaExists`, `NamesHeld`,
`ClientExists`, or why a bundle can't be written, from `choose_bundle_target` in
`orbit.agent.domain.bundle_target`) that the CLI words and exits with status 2 on, but for
`NamesHeld`. A fourth, `list_certificate_lines`, takes the port's `listed()`, a reader of
`[server]`'s `revoked`, read only when there are certificates, and the time now, and returns the
lines `certificate_lines` words or `NoCertificates`; the CLI passes in `datetime.now(UTC)`. The
`[server]` table `orbit certs init` suggests comes from `TlsSettings` itself, through
`suggest_mtls_settings` and `suggest_ca_setting` beside it in `orbit.agent.domain.server`, so it
names the keys `orbit serve` reads. The workflow tests run on a fake in `tests/certs_fakes.py`, which passes the same
contract tests as `CertsDir` (`tests/test_certificate_files_contract.py`).

The [orbit certs plan](../plans/00026-feature-orbit-certs.md) records the requirements.
