---
name: orbit
description: Orbit's own rules — agents, tokens and held MCP calls; git, worktrees and the user's checkout; Orbit's modes; the protocol, sessions and schema; telemetry; test stand-ins; and how a plan's scenarios bring Orbit up. Use when writing or reviewing Orbit's code.
---

# Orbit

Orbit runs coding agents through its own MCP server, in git worktrees, and verifies their work.
These rules come with that job.

## Agents

- Revoke an agent's token when its run ends, on every path that ends it.
- Answer every MCP call Orbit holds, on every path, cancellation and shutdown included.
- Treat an agent's output and the arguments of its tool calls as untrusted input, and parse them
  as they arrive.

## Git and the user's checkout

- Leave worktrees and branches in a good state: read git's exit status, abort a failed rebase in
  `finally`, and check every linked worktree before deleting anything.
- Keep the work when a merge fails.
- Touch the user's own checkout only when that is the point of the command.

## Modes

- Before starting work or accepting a command, check every mode that can forbid it: halted,
  read-only, paused for usage or an outage, closing, a disabled role. When the mode lifts,
  restart or re-arm what it held.
- Keep each mode, such as whether this orbit is read-only, in one place, and derive the rest from
  it.

## Machine limits

- How much memory, CPU and disk Orbit may use, and how many agents, checks or containers run at
  once, depends on the machine. Never write such a number into the logic.
- Make it a setting with a stated default, as `[habitats] memory_mb` is, or work it out from what
  the machine reports, as the runner's capacity is. A default sits in one place, in the settings
  model.
- Work out a number that depends on another from that setting, and test it with a value other
  than the default.
- A review finding that a change writes such a number into the logic is worth fixing before
  anything builds on it.

## Protocol and sessions

- Give every command exactly one outcome, accepted or refused. Send each event to exactly the
  connections it concerns, and put in snapshots everything live events carry.
- Hand out ids and sequence numbers from a persisted high-water mark, so each is used once.
- After changing protocol models or the session record, regenerate the schema, and bump the
  format version with its fixture.
- An open set that a newer peer may extend (`TaskOrigin`, `PauseReason`) is a `str` alias, with
  its known values as constants in `orbit.protocol`.
- An Orbit server supports its own protocol version and the one before it, so every change keeps
  the previous version's apps working. Prefer additions, which need no new version.
- Raise `PROTOCOL_VERSION` only when the plan being built says so, never in a follow-up or fix
  task. If a task can't be done without raising it, report that instead.
- A change that raises it also keeps the previous version working, with its conversion of events
  and its frozen files, in the same change.
- A review finding that a change breaks the previous version is blocking.

## Telemetry

- Start long-lived background work with no current span, so it doesn't record on whatever
  started it.
- Record on a span the values actually used.
- Spans carry ids, titles, reasons and counts; transcript bodies stay out of them.

## Names in transition

Orbit is renaming its functions to verbs and its predicates to questions, package by package.
Write new and changed functions as verbs, and leave older noun names to the rename tasks. When a
task already changes a function's parameters, it also turns that function's bools into
enumerations and its unit-suffixed numbers into unit types.

A function's first word comes from `verbs` in `tests/function_names.toml`, or is a question word
(`is`, `has`, `can`). Add a verb there only when none on the list says what the function does.
Whoever renames or deletes a function listed in `nouns` or `web_nouns` removes its entry and
lowers `NOUN_BASELINE_SIZE` or `WEB_NOUN_BASELINE_SIZE` in `tests/test_contracts.py` to match;
those lists only shrink.

## Tests

- Agents are played by a stand-in `claude` on `PATH`, driven by JSON scenarios
  (`tests/fake_claude.py`); git by throwaway repositories (`tests/git_repo.py`).
- Every test runs with isolated state and config directories, from the autouse fixtures in
  `tests/conftest.py`.
- Tests wait on conditions (`tests/waiting.py`, `tests/loop_quiet.py`), not fixed sleeps; a
  wait for a set while goes through `pause_for` or `block_for` from `tests/waiting.py`, with its
  reason as `why`, and a contract in `tests/test_contracts.py` fails on any other sleep for a
  literal while. Don't wait out a window either: drive the clock or sleep port the code takes,
  or a gate, a function the test replaces to signal when the code reaches it. A real timeout
  stays only where its length is the point and can't race what it times.
- A table of cases goes at the Domain layer, with one wired case above it in Application or
  External, not the table again.
- One real process per real boundary (the launcher, git, the runner's shell scripts, sockets,
  interpreter start-up); the other cases test the pure rule behind it.
- Remove a test only when another named test fails for the same mistakes.

## Scenarios

A plan with hidden scenarios says in its declared interface how a test brings Orbit up and down.
Orbit's is a started `ControlPlane` over the workspace host, with a proven habitat:

- `session_for(*scripts, reviewers=(), usage=None, **options) -> tuple[WorkspaceHost, FakeHost,
  ScriptedLauncher]` (`tests/agent_fakes.py`) builds the workspace host, its agents playing
  `scripts`, on the habitat path with a proven habitat kept in its store, from
  `prove_habitat(workspace_id, config, files) -> HabitatRecord` (`tests/habitat_path.py`).
- `served(host, usage=None, parts=None) -> ControlPlane` (`tests/agent_fakes.py`) puts the
  control plane around that host; `await plane.start()` opens its sessions before any command,
  and `await plane.close()` brings it down.
- `greet(session)`, `send(session, command)` and `payloads(session)` (`tests/agent_fakes.py`)
  attach a frontend, send it commands and read the events it gets.

## Languages

Super reviews sample code files by their extension, from `CODE_EXTENSIONS` in
`orbit.agent.domain.mapped_paths`. When a plan brings in a language whose extension isn't on that
list, add the extension in the same plan.
