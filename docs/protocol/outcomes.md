---
type: concept
title: Command outcomes
description: The one CommandAccepted or CommandRefused every command gets, when it comes, and ErrorOccurred for errors no command caused.
covers:
  - src/orbit/protocol/events.py
  - src/orbit/agent/domain/refusals.py
---

# Command outcomes

The backend answers every command with exactly one outcome, `CommandAccepted` or
`CommandRefused`, carrying the command's `command_id` (`Hello` is answered with `Welcome` in
place of `CommandAccepted`). The outcome comes after the events the command's handling
published, such as a `TaskListChanged`, so when a frontend sees it, it has seen what the command
did. `Hello` is the exception: `Welcome` comes first, and the handshake's events follow it, so a
frontend that has seen `Welcome` hasn't yet seen the `Snapshot` (see
[The handshake](handshake.md)). If orbit fails to gather the catalog, `Hello` is refused as
`internal` with no `Welcome`; a step that fails after `Welcome` is reported as an `ErrorOccurred`
with code `internal`, not as a second outcome, and the handshake's remaining events still follow
it.

`CommandRefused` says why in `code`, one of the refusal codes or `internal` when orbit failed
handling the command, and `message`, for people; [Codes](codes.md) lists the codes.
A refused command changed nothing, except one refused as `internal`: orbit failed partway
through handling it, so it may have changed something. An answer that's a note rather than a
refusal, such as there being no conversation to reset, is a `Notice` followed by the command's
`CommandAccepted` (see [envelope and outcomes](../plans/00002-feature-envelope-and-outcomes.md)).

`CommandAccepted` says what came of the command in `disposition`: `handled`, or
`queued_until_owned` for work an orbit queued to run once it owns the repository, as it's
read-only or taking ownership (see [Read-only orbits](read-only-orbits.md)). An older peer sends
no `disposition`, which reads as `handled`, and a newer one may send values this orbit doesn't
know.

`ErrorOccurred` reports an error no command caused, such as an agent failing during a task
run, with `code`, one of the error codes or a refusal code where it fits, and `message`;
`url` names the repository whose clone failed, when that's the error (see
[Workspaces](workspaces.md)), and is `null` otherwise.
