---
type: concept
title: Wire format
description: How envelopes are written as JSON text, one message per frame, and read back by encode, decode_command and decode_event.
covers:
  - src/orbit/protocol/wire.py
  - src/orbit/protocol/models.py
  - src/orbit/protocol/commands.py
  - src/orbit/protocol/events.py
---

# Wire format

On the wire, each envelope is JSON text, one message per frame. `encode` writes every field,
nulls and defaults included, as compact JSON, so a reader needn't know any defaults, with these
exceptions, each left out at one value, which a reader must take the missing field as:

- `attachments`, on `SendMessage` and `MessageSent`, is left out when it's empty: missing means
  an empty list.
- `kind`, on `FindingState`, is left out when it's `null`: missing means `null`.
- `proof`, on `FindingState`, is left out when it's `null`: missing means `null`.
- `proof_kind` and `proof_reason`, on `FindingState`, are left out when they're `null`: missing
  means `null`.
- `brief`, on `TaskState`, is left out when it's `false`: missing means `false`.

`decode_command` and `decode_event` read it back. Both raise `ProtocolError` for text that
isn't JSON, isn't an object, or holds an invalid message; its `command_id` is the envelope's
when it could be read. `decode_event` returns `None` for an event type it doesn't know, to be
skipped, while `decode_command` raises a `ProtocolError` marked `unknown` for a command type it
doesn't know.

For a command it knows but can't read, `decode_command`'s message says what's wrong a line per
problem, `<field path>: <message>`, such as `spec.name: Field required` for a `StartBatch` whose
spec has no name: the path is counted from the command's own fields, without the envelope's
`payload` and the command type pydantic puts before them, while a problem outside the payload,
such as `session: Input should be a valid string`, keeps its whole path. It echoes no input and
carries no link, and the control plane sends it as the `invalid` refusal's message (see
[Transport](transport.md)). `describe_validation_error` in `orbit.protocol.models` words each line,
as it words a batch file's field problems for `orbit batch`. `decode_event`'s message is
pydantic's own.

Decoding is tolerant only here, from the wire: it drops fields it doesn't know, while messages
built in-process stay strict (see [Compatibility](compatibility.md)). A frontend running
the backend in-process, as `orbit overview` and a local `orbit-tui chat` do, passes the messages
themselves rather than their JSON; a
WebSocket carries the JSON (see [Transport](transport.md)).
