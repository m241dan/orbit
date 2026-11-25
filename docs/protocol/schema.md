---
type: concept
title: The schema
description: The JSON Schema generated from the protocol's models, what it describes and leaves to the concepts, and how to regenerate it.
covers:
  - src/orbit/protocol/schema/*.py
  - schema/protocol.schema.json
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
