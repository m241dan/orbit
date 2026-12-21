---
type: concept
title: Connecting
description: How orbit-tui chat --connect joins a running orbit serve, what it verifies, and how it reconnects when the connection drops.
covers:
  - src/orbit/cli/joining.py
  - src/orbit/cli/chat.py
  - src/orbit/client/session.py
  - src/orbit/client/upgrade.py
  - src/orbit/client/tls.py
  - src/orbit/tui/link.py
  - src/orbit/tui/view/link.py
---

# Connecting

`orbit-tui chat --connect <url>` joins a running `orbit serve`, starting with the
workspace picker (see [The workspace picker](../workspaces/workspace-picker.md)), then the session
picker, which offers to resume the session the workspace has active (see
[The session picker](../sessions/session-picker.md)), rather than running a control
plane of its own. It takes a `wss://` URL, to a server serving
TLS, or a `ws://` one to loopback (`127.0.0.1`, `::1`, `localhost`); a `ws://` URL to any other
host stops it with status 2 before connecting, as it would carry the token unencrypted. Over TLS
it always verifies the server: its certificate must be signed by the CA in the file `--ca <path>`
names, or by one the system trusts without `--ca`, and must name the host connected to. There's
no way to turn either check off. A CA file that can't be read stops it with status 2. It shows
the token in `token` in the config directory, or in the file `--token-file <path>` names; a token
file that can't be read stops it with status 2. To a server serving mTLS it shows the client
certificate `--cert <path>` and `--key <path>` give instead (see [Client certificates](client-certificates.md)). The backend flags
(`--model`, `--tools`, `--web` (see [Workspace levels and web access](../runtimes/workspace-levels.md)),
`--runtime`, `--worktree`, `--review`, `--usage`, `--profile`)
configure the control plane, so with `--connect` they stop it with status 2: give them to
`orbit serve`.
So does `--state-dir`, which says where a control plane run here keeps its state, and so finds
one running here, neither of which a chat joining by URL does.
`--new` and `--name` skip the session picker and open a new session in the workspace picked, as
picking `New session` does. Any
number of chats can connect at once, each showing what the others do; quitting one disconnects it
and leaves the server running.

If the connection is lost, the chat reconnects on its own, waiting half a second at first and
doubling the wait up to ten seconds, and catches up on what it missed. Meanwhile "Reconnecting to
<url>…" shows by the prompt, and a command is refused with "Not connected". After two minutes a
modal, "Lost the control plane at <url>", offers "Keep trying" or "Quit". When the server says
it's shutting down, "The control plane stopped" opens at once, with "Keep trying" preselected and
reconnecting going on behind it; either modal closes once it's connected again. A token the server
refuses shows a message naming the token file, and the chat quits once it's closed, without
retrying; so does a connection that can't be made safely as asked: a server certificate that
isn't trusted, doesn't name the host or fails verification otherwise, a server speaking TLS to
a `ws://` URL or plaintext to a `wss://` one, or under mTLS a client certificate missing,
rejected or revoked, each shown with its message from
[TLS and connection errors](connection-errors.md). A server closing the
connection before answering is taken as speaking TLS, or as refusing the client certificate, only
until the chat first connects; after that it's retried, as a server restarting, or a proxy whose
backend is down, closes connections that way too. Likewise "Disconnected", giving the reason, shows when the connection closes in a way
reconnecting would only repeat: a message over the size limit, sent either way, the server
refusing the chat's `Hello` as incompatible (a chat and a serve speaking different protocol
versions, as after upgrading one of them), or an event from the server the chat can't read.

The [serve and connect plan](../plans/00009-feature-serve-and-connect.md) records the requirements.
