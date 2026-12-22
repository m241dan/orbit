---
type: concept
title: Wire format
description: How envelopes are written as JSON text, one message per frame, and read back by encode, decode_command and decode_event.
covers:
  - src/orbit/protocol/wire.py
---

# Wire format

On the wire, each envelope is JSON text, one message per frame. `encode` writes every field,
nulls and defaults included, as compact JSON, so a reader needn't know any defaults, with one
exception: `attachments`, on `SendMessage` and `MessageSent`, is left out when it's empty, so a
reader must take a missing `attachments` as an empty list.
`decode_command` and `decode_event` read it back. Both raise `ProtocolError` for text that
isn't JSON, isn't an object, or holds an invalid message; its `command_id` is the envelope's
when it could be read. `decode_event` returns `None` for an event type it doesn't know, to be
skipped, while `decode_command` raises a `ProtocolError` marked `unknown` for a command type it
doesn't know.

Decoding is tolerant only here, from the wire: it drops fields it doesn't know, while messages
built in-process stay strict (see [Compatibility](compatibility.md)). A frontend running
the backend in-process, as `orbit overview` and a local `orbit-tui chat` do, passes the messages
themselves rather than their JSON; a
WebSocket carries the JSON (see [Transport](transport.md)).
