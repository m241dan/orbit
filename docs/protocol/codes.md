---
type: concept
title: Codes
description: The refusal codes a CommandRefused carries and the error codes an ErrorOccurred carries, and when each is used.
covers:
  - src/orbit/protocol/codes.py
---

# Codes

The codes are gathered in `orbit.protocol` as `REFUSAL_CODES` and `ERROR_CODES`. They're plain
strings, so a frontend treats a code it doesn't know as a generic refusal or error (see
[Compatibility](compatibility.md)), and a refusal may also carry `internal` (see
[Command outcomes](outcomes.md)).

Refusals, in `CommandRefused`:

| Code | When |
| --- | --- |
| `not_configured` | What the command needs isn't set up, such as agents or verification. |
| `unknown` | The command names something there's none of, such as a task, a lane, a workspace, a stream or a batch. |
| `busy` | What the command acts on is running, so it can't be done now, such as a URL `AddWorkspace` is cloning already, a running batch `DeleteBatch` names or a habitat `BuildHabitat` asks for that's being built. |
| `invalid` | The command can't be done as given, such as a command before `Hello`, a task's or a role's settings with a model its runtime doesn't take, a command for a workspace before the connection is attached, a relative path to `AddWorkspace` or `ListDirectory`, a directory outside a git repository to `AddWorkspace`, a path outside the server's `browse_root`, a directory the server can't read, or both or neither of its `path` and `url`, or a `url` that's neither a URL it clones nor an absolute path, adding, removing, browsing or starting, stopping, resuming or deleting a batch on a local orbit, a batch that breaks a batch file's rules or names a relative path, one outside `browse_root` or a hub that isn't a git repository, input to a trigger that takes none or `TakeOwnership` with no offer open. |
| `locked` | Another orbit holds what the command acts on, such as a session. |
| `wrong_session` | The command is for a session other than the one its connection views, or a workspace other than the one it's attached to. |
| `not_active` | The connection views a session that isn't the workspace's open one, and the command would change or run something there (see [Read-only views](read-only-views.md)). |
| `incompatible` | A `Hello` named a protocol version this orbit doesn't speak; nothing more is sent on that stream. |
| `storage_failed` | The session is halted because a write to the store failed; the message is the halt's explanation. Every command but `Hello` and `ResumeStorage` is refused so until storage is resumed; `ResumeStorage` is refused so while the writes still fail (see [Resuming storage](resuming-storage.md)). |

Errors, in `ErrorOccurred`:

| Code | When |
| --- | --- |
| `agent_failed` | An agent's run or turn failed, as when orbit's MCP server couldn't start, or it exited without doing its task. |
| `timed_out` | An agent ran out of time. |
| `git_failed` | A git command or a worktree failed, or cloning a repository `AddWorkspace` named by its URL did. |
| `save_failed` | Saving the session failed. |
| `storage_failed` | A write to the store (the event log, the session record, the review count, the turns' usage or the record moves) failed, so the session halted: its agents, the planner's turn and reviews are cancelled. The message explains which write failed, the database and its error, the likely cause and its fix, the unsaved events' `seq`s and the fallback file they were written to, and how to resume. |
| `checks_exhausted` | A check still failed after every fix attempt. |
| `internal` | Orbit itself failed unexpectedly. |
