---
type: concept
title: Running orbit web
description: orbit web, the relay serving the web app and carrying its WebSockets to an orbit serve; its flags, how it finds the server, its Host and Origin rules, its close codes, and reaching it over an SSH tunnel.
covers:
  - src/orbit/cli/web.py
  - src/orbit/web/*.py
---

# Running orbit web

`orbit web` serves the web app to browsers and relays each browser WebSocket to a running
control plane. It never runs a control plane of its own:

```bash
orbit web                                    # relay to the orbit serve running here
orbit web --connect wss://orbit.example.lan:7433/ --ca ca.pem  # or the one at this URL
orbit web --remote work                      # or the one [remotes.work] names
```

Once listening it prints one line, such as
`orbit web serving http://127.0.0.1:8433/ for ws://127.0.0.1:7433/`, and serves until Ctrl+C,
which closes every connection and exits with status 0.

## What it serves

- `GET /ws`: the WebSocket, relayed frame for frame to a WebSocket of its own to the control
  plane, one upstream per browser connection. A browser that connected before asks
  `/ws?linked=1`.
- `GET /config.json`: `{"url": "<control plane URL>", "version": "<orbit version>"}`.
- `GET /healthz`: `{"status": "pass"}`.
- Any other `GET`: the file under the assets directory, `/` serving `index.html`; a path
  escaping the directory or naming no file is answered 404, and other methods 405.

## Flags

- `--connect URL`, `--remote NAME`, `--token-file`, `--ca`, `--cert`, `--key`, `--config-dir` and
  `--state-dir` join a control plane as any frontend does ([Connecting](connecting.md),
  [Named remotes](remotes.md)), refusing these combinations with
  status 2: `--connect` with `--remote`, a URL other than `ws://` or `wss://`, `--cert` and
  `--key` with `--token-file`, `--state-dir` with a target, and a `ws://` URL beyond loopback.
- `--listen HOST:PORT`, default `127.0.0.1:8433`, `[::1]:8433` for IPv6; port 0 lets the system
  choose. A value without a host and port from 0 to 65535 exits with status 2 naming `--listen`,
  and an address it can't bind, `Can't listen on <host>:<port>: <reason>`, with status 2.
- `--allow-host NAME`, repeatable: a host name, besides loopback's, that browsers may reach it by.
- `--assets DIR`, default `assets` inside the `orbit.web` package, where the web app's build puts
  it.

## Finding the server

With neither `--connect` nor `--remote`, it looks for the `orbit serve` running on its state
directory ([Finding the server](finding-the-server.md)), with the exits it gives
for a token that can't be read or is refused, a refused handshake and a missing local client
certificate; a refused token's message says to give it the token `orbit serve` uses. With none found it exits with status 2: `orbit web found no orbit serve running here; start one
with orbit serve, or pass --connect or --remote.` That covers `--token-file`, `--ca`, `--cert` and `--key` given
with nothing to join too.

The token, the CA and the client certificate are checked readable as it starts, exiting with
status 2 if they aren't; after that the token file is read afresh for each upstream connection,
so a rotated token is used from the next one on.

## Host and Origin

It answers only requests whose `Host` names loopback (`localhost`, `127.0.0.1` or `[::1]`, any
port) or a name given with `--allow-host`; any other gets HTTP 403. A WebSocket upgrade must also
carry an `Origin` of exactly its `Host`'s host and port, over HTTP or HTTPS, else HTTP 403, so no
other web page the browser opens can drive orbit through it, DNS rebinding included.

Every HTTP answer, a 403 or 404 too, carries `X-Frame-Options: DENY` and
`Content-Security-Policy: frame-ancestors 'none'; img-src 'self' data:`, so no other page can
frame the app and overlay it to trick clicks that drive orbit, and the app loads no image from
anywhere else, and `X-Content-Type-Options: nosniff`, so browsers take each
`Content-Type` as given.

## No login

The web app has no login. `--listen` may name any address, but beyond loopback anyone who can
reach the port, and send a loopback `Host`, drives orbit. To use it from another machine, keep it
on loopback and tunnel to it over SSH:

```bash
ssh -L 8433:127.0.0.1:8433 server
```

then open `http://localhost:8433/`. The container stack runs it for you, in its `orbit-web`
container behind nginx (see
[The web app's container](container.md#the-web-apps-container)).

## Close codes

When the control plane can't be joined, it closes the browser's WebSocket with a code of its own:

- **4401**: the control plane turned the token away, or the token file can't be read; the reason
  is the message of [TLS and connection errors](connection-errors.md), cut to fit.
- **4403**: the connection can't be made safely as asked, and retrying would fail the same way;
  the reason is the message of [TLS and connection errors](connection-errors.md), cut to fit.

A close frame's reason holds at most 123 bytes, and most of these messages are longer once their
path or URL is filled in, so the relay cuts them to fit, ending in `…`, as orbit serve cuts its
own (see [Transport](../protocol/transport.md)). The browser gets the
message's opening sentence; the fix it goes on to give is often lost, while `orbit status` with
the same flags prints it in full.
- **4502**: the control plane couldn't be reached, or its WebSocket ended without a close frame;
  the reason is `control plane unreachable`.

Any other close the control plane sends passes through to the browser with its code and reason.
The frames themselves are the protocol of [Transport](../protocol/transport.md), untouched.

## Building the assets

The web app is built from `web/` into `src/orbit/web/assets/`, which git ignores:

```bash
npm --prefix web ci
npm --prefix web run build
```

Without a built `index.html` in the assets directory, `orbit web` exits with status 2 saying to
run those two commands, or pass `--assets`.
