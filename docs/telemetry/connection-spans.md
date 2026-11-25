---
type: concept
title: Connection spans
description: The orbit.connection span of each WebSocket orbit serve accepts, with its hello, reconnect, attach, detach and close events.
covers:
  - src/orbit/agent/application/connection_trace.py
---

# Connection spans

## `orbit.connection`

One span for each WebSocket `orbit serve` accepts from a frontend, from when it's accepted until
it's closed, by either side: one that never says `Hello`, or that arrives as the server stops,
has one too. Each starts its own trace, and is never current: the commands sent over the
connection have `orbit.command` spans of their own, which aren't its children.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `network.peer.address` | string | The address the frontend connected from; absent when the server can't tell. |
| `network.peer.port` | int | The port it connected from; absent when the server can't tell. |
| `orbit.client` | string | The client's name, as the frontend's first `Hello` gives it; absent before one. |
| `orbit.protocol_version` | int | The protocol version that `Hello` speaks, even one this orbit doesn't, which ends the connection. |

Events:

| Event | Attributes | Meaning |
| --- | --- | --- |
| `hello` | | The frontend sent its first `Hello`; a second, which is refused, isn't one. |
| `reconnect` | `since` (int), `gap` (int) | That `Hello` gave `since`, the last `seq` the frontend saw, to catch up from; `gap` is how many `seq` had been stamped after it as the `Hello` arrived, negative when the frontend's is ahead of this orbit's, which sends it a snapshot instead. |
| `attach` | `orbit.workspace.id` (string), `orbit.session.id` (string) | An `Attach` was accepted: the frontend views that session of that workspace. |
| `detach` | | The frontend left the workspace it was attached to, as it attached to another or the workspace stopped being served. |
| `close` | `code` (int), `reason` (string) | The WebSocket closed with that code and reason: the frontend's, if it closed it, else the server's, such as `1001` as the server shuts down or `1008` for a frame it couldn't read; `1006` when the frontend went without a close frame. |

The [remaining spans plan](../plans/00022-feature-remaining-spans.md) records the requirements.
