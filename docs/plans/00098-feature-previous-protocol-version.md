---
type: plan
title: Previous protocol version requirements
status: in-progress
date: 2026-12-25
---

# Previous protocol version requirements

The requirements and plan for letting an Orbit server accept apps on its own protocol version and on the one before it, from the design "support the previous protocol version" (`.orbit/uploads/2026-12-25-support-the-previous-protocol-version.md`, checked against `b41cc5eb`).

## Goal

An Orbit server accepts apps on its own protocol version and on the one before it. When Orbit is updated, an app that hasn't been updated yet keeps working for one more version. A test fails when a change would break that, and the rule is written where Orbit's own agents read it. Before this plan the server refused every version but its own. `PROTOCOL_VERSION` stays 7 throughout; moving to version 8 is out of scope.

## Definition of done

- The server accepts its own protocol version and the one before it, starting from version 7. It refuses any other version, and names the versions it speaks.
- Until version 8 exists, only version 7 is accepted.
- A test shows an app on version 7 working against a pretend version 8 server in which one event was replaced: it connects, loads the session, follows live changes and reconnects.
- A test fails when a change breaks version 7 apps, and another fails when the version is raised without support for the one before.
- Orbit's planner, coders and reviewers have the rule in their instructions (`.orbit/skills/orbit/SKILL.md`).
- Every task's acceptance check below passes.

## Behaviour

1. A server accepts its own version and the one before it; over only its own: an app not yet updated breaks the moment Orbit is; over two back: more conversions to keep for little gain.
2. Version 7 is the oldest supported (`OLDEST_PROTOCOL_VERSION = 7`); version 6 isn't brought back; over bringing it back: its events are gone from the models.
3. `SUPPORTED_PROTOCOL_VERSIONS` is worked out from `PROTOCOL_VERSION`, as it and the one before, never older than the oldest; over a hand-written list: someone raising the version could forget it.
4. A refused `Hello` is refused `incompatible`, naming every supported version: "Protocol version 6 isn't supported; this orbit speaks version 7." today, and "… speaks versions 7 and 8." once there are two; over naming only the current one: an app can't tell the older one would do.
5. A newer app on an older server is refused, as before; over accepting it: the server can't know what the newer app expects. Letting an app name several versions is left to a later design.
6. An app on the previous version gets the old form of a replaced event, made from the new one just before it's sent to that app, keeping its `seq`, live, replayed after `since`, in a Snapshot's transcript and in a history page; the rest of the server knows only the new event; over keeping both events server-wide: every part of the server would have to know both.
7. One new event always turns into one old event (an assumption). If a change can't, the server keeps sending the old event as well, and the version isn't raised for it.

## Rules for changes

8. Prefer additions, which need no new version.
9. Raise `PROTOCOL_VERSION` only when the plan being built says so, never in a follow-up or fix task; a task that can't be done without raising it reports that instead; over letting any task raise it: version 7 came from a follow-up task Orbit wrote itself.
10. A change that raises it also keeps the previous version working, with its conversion and its frozen files, in the same change.
11. A review finding that a change breaks the previous version is blocking.
12. A message deprecated in version N stays through version N+1 and is removed in version N+2; over the next version: a version N+1 server still has version N apps. `DEPRECATED_MESSAGES` records the version beside each message; `TasksChanged` is recorded as 7, because a version 7 app can still be sent one from an old session's log.

## Tests

13. Each supported version has frozen files committed beside the generated schema: `schema/protocol-<N>.schema.json`, a copy of that version's schema, and `schema/protocol-<N>.commands.json`, one example of every command of that version, encoded, taken from `tests/protocol_examples.py`. Regenerating the schema never touches them; over generating them: a frozen file that regenerates freezes nothing.
14. For each supported version, `tests/test_protocol_versions.py` checks that its frozen files exist; that every command in its fixture still decodes with today's models; that every event example, as an app on that version would receive it, is valid under its frozen schema or is a type that schema doesn't have, which apps skip; that every message type and field in the current version's frozen schema is still in today's schema, with no new value in a field listing its allowed values; and that every type in the previous version's frozen schema still is too. A message deprecated in an earlier version than the frozen one is exempt, and so are its examples.
15. A test with a pretend version 8 server, in which one event was replaced, shows a version 7 app getting only the old event, live, in a snapshot, in a history page and after reconnecting with `since`, and a version 8 app getting only the new one.

## Raising the version

16. `docs/protocol/compatibility.md` lists what a change raising the version does, in one change: replace the outgoing version's frozen files with its final schema and examples; raise `PROTOCOL_VERSION` and freeze the new version's first files; write the conversion from the new events to the old ones, and drop the conversion for the version no longer supported; keep accepting the outgoing version's commands; remove messages now two versions past their deprecation.

## Decided for you

17. The supported versions come from a pure function, `list_supported_versions(current)` in `orbit.protocol.names`, so a test can work them out for a pretend version 8; `SUPPORTED_PROTOCOL_VERSIONS = list_supported_versions(PROTOCOL_VERSION)`; over a constant alone: tests couldn't try version 8 without patching.
18. `HandshakeParts` gains `current_version`, defaulting to `PROTOCOL_VERSION`, and `Handshake` remembers the version the app named as `protocol_version`; over reading the global: a pretend version 8 server couldn't be built.
19. The conversion lives in `orbit.agent.domain.previous_version`: `EventConversion`, `keep_event` (today's conversion, which changes nothing), `convert_for_previous_version(event, convert)` (applies `convert` to an event and to the events inside a `Snapshot`'s transcript and a `HistoryPage`), and `ProtocolSupport(current_version, convert)`, which `PlaneParts` carries as `protocol`, defaulting to version `PROTOCOL_VERSION` and `keep_event`; over a module-level conversion: a test couldn't supply its own.
20. `DEPRECATED_MESSAGES` becomes a read-only mapping from each message to the version that deprecated it; over a tuple of pairs: lookups by message are what the tests do.
21. The rule's docs land with the behaviour they describe: the refusal's wording in `docs/protocol/handshake.md` with the change to the handshake, the rule in the skill and both docs once acceptance is built.

## How it will be built

1. Write this record.
2. Accept the previous version: `OLDEST_PROTOCOL_VERSION`, `list_supported_versions`, `SUPPORTED_PROTOCOL_VERSIONS`; `Handshake.hello` accepts any supported version, remembers it as `protocol_version`, and names every supported version when refusing; `HandshakeParts.current_version`.
3. Write the rule down in `.orbit/skills/orbit/SKILL.md`, `docs/protocol/compatibility.md` and `docs/protocol/handshake.md`.
4. Record the deprecating version beside each of `DEPRECATED_MESSAGES` and remove messages two versions on.
5. Freeze version 7 (`schema/protocol-7.schema.json`, `schema/protocol-7.commands.json`) and test every supported version against its frozen files in `tests/test_protocol_versions.py`.
6. Send the old form to an app on the previous version: `orbit.agent.domain.previous_version`, `ConnectionParts.convert`, `PlaneParts.protocol`, applied in `SessionConnection.receive`, with the pretend version 8 test.
7. Write the steps for raising the version in `docs/protocol/compatibility.md`, and mark this record done.

## Out of scope

- Moving to version 8; the Redesign and Station design does that, by the steps above.
- Version 6, or supporting two versions back.
- A newer app on an older server.
- The terminal app, `orbit-tui`, which has its own repository.
- Messages between Orbit's own parts, such as the runner, which are updated together.
