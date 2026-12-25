---
type: concept
title: The schema
description: The JSON Schema generated from the protocol's models, what it describes and leaves to the concepts, how to regenerate it, and the frozen files of each supported version.
covers:
  - src/orbit/protocol/schema/*.py
  - schema/protocol.schema.json
  - schema/protocol-*.json
---

# The schema

`schema/protocol.schema.json` is a JSON Schema (draft 2020-12) generated from the models by
`protocol_schema()` in `orbit.protocol.schema`. Its top level accepts a command envelope or an
event envelope, every message is under `$defs`, and `x-protocol-version` records the protocol
version.

It describes the wire: it keeps required fields, `Literal` value lists and the `type`
discriminator, and every object allows extra properties, so a message from a newer peer still
validates (see [Compatibility](compatibility.md)). It says what a message looks like, not how the
conversation goes: the order of messages, what each code means and which session an event
carries are described in this area's concepts.

A test fails when the file differs from the models. To regenerate it after changing them, run:

```
uv run python -m orbit.protocol.schema
```

Every message type has an example in `EXAMPLES` (`tests/protocol_examples.py`), which a test
holds to every member of `Command` and `Event`; each example is encoded, decoded back to an equal
value and validated against the schema file, so the schema and the encoder can't disagree
unnoticed.

## Frozen versions

Each protocol version the server supports (`SUPPORTED_PROTOCOL_VERSIONS`) has two frozen files
beside the generated schema: `schema/protocol-<N>.schema.json`, a copy of that version's schema,
and `schema/protocol-<N>.commands.json`, one encoded example of every command of that version.
Regenerating the schema never touches them; a change raising `PROTOCOL_VERSION` freezes the new
version's files, written once and committed.

`tests/test_protocol_versions.py` checks, for each supported version, that its frozen files exist;
that every command in its fixture still decodes with today's models, and that the fixture holds
every command type of its frozen schema; and that every event example of `EVENTS`, as an app on
that version receives it, is valid under its frozen schema, or is a type that schema doesn't have,
which apps skip. For the current version, every definition of its frozen schema is still in
today's schema, with every field it had, and no field allows a value its frozen counterpart didn't
(the values a field lists in `enum` or `const`; a field listing none is unconstrained). For the
version before it, when supported, every message type of its frozen schema is still in today's
schema. A message `DEPRECATED_MESSAGES` or, once removed, `REMOVED_MESSAGES` says was deprecated
in a version earlier than the frozen one is exempt from these checks, with its examples, as it is due to be removed (see
[Compatibility](compatibility.md)).
