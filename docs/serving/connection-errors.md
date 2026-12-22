---
type: concept
title: TLS and connection errors
description: Each message orbit serve and a frontend joining it give for TLS and connection problems, and its fix.
covers:
  - src/orbit/agent/external/tls_messages.py
  - src/orbit/client/messages.py
---

# TLS and connection errors

Each message `orbit serve` stops (or warns) with, and each one
a frontend stops with or shows when it can't connect, starts with what's wrong, then names the
setting, file or URL:

| Message | Fix |
| --- | --- |
| The TLS mode is missing a file. | Set the key it names in `[server]`, or pass its flag (`--cert`, `--key`, `--client-ca`). |
| Plaintext is for loopback alone. | Serve with `--tls tls`, a certificate and key, or listen on `127.0.0.1` and reach it through an SSH tunnel. |
| A TLS file can't be read. | Check the path it names, in `[server]` or the flag, and that the file is PEM (an unencrypted key). |
| The private key can be read by others. | Run the `chmod 600 <path>` it gives. |
| The certificate and key don't match. | Give the key the certificate was made for, or make a new certificate for the key. |
| The server certificate has expired. | Renew it, with `orbit certs server` or by replacing the file, and restart `orbit serve`. |
| The server certificate isn't valid yet. | Check the machine's clock, or make a certificate valid from now. |
| The server certificate expires soon. | A warning: renew it and restart `orbit serve` before the date it names. |
| A client showed no certificate. | Printed by `orbit serve` under mTLS, and the body of the HTTP 401: make the client a certificate the client CA signs, and connect with `--cert` and `--key`. |
| A client's certificate isn't signed by the client CA. | Printed by `orbit serve` under mTLS: sign the client's certificate with the CA in `client_ca`, or set `client_ca` to the CA that signed it. |
| The client's certificate is revoked. | The body of the HTTP 403: give the client a new certificate, or remove its fingerprint from `revoked` to admit it again. |
| The server's certificate isn't signed by a trusted CA. | Pass `--ca` with the CA file that signed the server's certificate (the server's `ca.pem`), or set the remote's `ca`. |
| The hostname doesn't match the server's certificate. | Connect by a name the certificate gives as a subject alternative name, or reissue it with the name you connect by. |
| The server's certificate can't be used. | It fails verification for the reason given, such as having expired: renew it on the server, or check the client machine's clock. |
| The server isn't speaking TLS. | Connect with `ws://` to a server on loopback, or serve it with `--tls tls`. |
| The server is speaking TLS. | Connect with `wss://` rather than `ws://`. |
| Plaintext is refused beyond loopback. | Connect with `wss://` to a server serving TLS, or through an SSH tunnel to a loopback address. |
| The CA file can't be read. | Check the path given to `--ca`, or the remote's `ca`, and that the file is a PEM certificate. |
| The token file can't be read. | Check the path given to `--token-file`, or the remote's `token_file`, and that it holds the token `orbit serve` uses. |
| The token file is empty. | Copy into it the token `orbit serve` uses, or name another with `--token-file`. |
| The control plane refused the token. | Give it the token `orbit serve` uses: copy it to the file named, or name another with `--token-file`. |
| The orbit serve running here refused the token. | Give it the token `orbit serve` uses; `orbit-tui chat` adds: or pass `--local` to run one here. |
| The server requires a client certificate. | The server serves mTLS: pass `--cert` and `--key` with a certificate its client CA signed. |
| The server rejected the client certificate. | Use a certificate signed by the CA the server has as `client_ca`. |
| The server has revoked the client certificate. | Ask the server's operator for a new certificate, or to remove its fingerprint from `revoked`. |
| The server wants a token, not a client certificate. | The server doesn't serve mTLS: pass `--token-file` (or nothing, for the default) rather than `--cert` and `--key`. |
| The client certificate can't be used. | Check the paths given to `--cert` and `--key`, and that the key is the certificate's. |
| A client certificate goes with its key. | Pass `--cert` and `--key` together. |
| Local discovery won't work without a CA. | A warning from `orbit serve` over TLS: set `ca` (or, under mTLS, `client_ca`) in `[server]`, or join with `orbit-tui chat --connect` and `--ca`. |
| Local discovery won't work with this certificate. | A warning from `orbit serve` over TLS: add `localhost` (or the host it listens on) to the certificate as a subject alternative name, or join with `orbit-tui chat --connect` by a name it gives. |
| Local discovery under mutual TLS needs a client certificate. | Set `local_client_cert` and `local_client_key` in `[server]` to a certificate the client CA signed and its key. |
