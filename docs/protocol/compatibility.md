---
type: concept
title: Compatibility
description: The additive rule that lets older and newer peers talk, the supported versions (a server's own PROTOCOL_VERSION and the one before it, never older than version 7, so today only 7), what needs a new version, and the deprecated messages.
covers:
  - src/orbit/protocol/wire.py
  - src/orbit/protocol/models.py
  - src/orbit/protocol/deprecated.py
  - src/orbit/protocol/codes.py
  - src/orbit/agent/domain/previous_version.py
  - src/orbit/agent/application/connection.py
---

# Compatibility

A peer may be older or newer than the one it talks to, so changes to the protocol are additive:

- Decoding from the wire is tolerant. Fields a decoder doesn't know are ignored, and event types
  it doesn't know are skipped (see [Wire format](wire-format.md)). Messages built in-process are
  strict, so a typo in a field name still fails there.
- Something is added only as a new field, with a default where older peers won't send it, or
  as a new message type.
- A new value in an existing `Literal` field, removing a field or a message, or changing what
  one means breaks older peers, and needs a new `PROTOCOL_VERSION`, raised only as
  [Supported versions](#supported-versions) says, with the previous version kept working.

Codes are plain strings rather than `Literal`s, so a new code doesn't break decoding; a
frontend should treat a code it doesn't know as a generic refusal or error (see
[Codes](codes.md)). The same goes for the open sets a newer peer may extend, such as a pause's
`paused_for` (see [Session state](session-state.md)), an `AutoEnded`'s `outcome` (see
[Conversations](conversations.md)), or a finding's `outcome` (see [Tasks](tasks.md)).

`ReasoningMessage` was added this way, within the same `PROTOCOL_VERSION`: an older frontend
skips it as an event type it doesn't know, which loses nothing it would show (see
[Conversations](conversations.md)).

## Supported versions

An Orbit server supports its own `PROTOCOL_VERSION` and the one before it, never older than
version 7 (`OLDEST_PROTOCOL_VERSION`), so today, at version 7, only 7
(`SUPPORTED_PROTOCOL_VERSIONS` in `orbit.protocol`, worked out from both; see
[The handshake](handshake.md)): a version 6 app is refused. From the next raise on, an app that
hasn't been updated yet keeps working for one more version after Orbit is. Every change keeps the previous version's apps working:

- Additions, as above, need no new version, so they're preferred.
- The version is raised only when the plan being built says so, never in a follow-up or fix
  task; a task that can't be done without raising it reports that instead. Version 7 came from a
  follow-up task Orbit wrote itself.
- A change that raises the version also keeps the previous version working, with its conversion
  of events to the previous version's form and its frozen files, in the same change.
- A review finding that a change breaks the previous version is blocking.

An app whose `Hello` named the previous version gets a replaced event in its old form. The rest
of the server knows only the new event: the connection turns it into the old one just before
sending it to that app, keeping its `seq`, and turns each event of a Snapshot's transcript and
of a `HistoryPage` the same way, so the app sees the old form live, replayed after `since`, in
the transcript on `Attach` and in history pages. One new event always becomes one old event.
The conversion is the control plane's `ProtocolSupport` (`orbit.agent.domain.previous_version`),
beside the version it speaks; today nothing is replaced, so its conversion, `keep_event`, sends
every event as it is.

## Raising the version

The version is raised only when the plan being built says so (see
[Supported versions](#supported-versions)). A change that raises `PROTOCOL_VERSION` does all of
this, in one change; beside each step is the test that fails when it's skipped, as the tests
stand:

1. Replace the outgoing version's frozen files, `schema/protocol-<N>.schema.json` and
   `schema/protocol-<N>.commands.json`, with its final schema and an example of every command,
   so they hold what came within the version after they were first frozen (see
   [The schema](schema.md)). No test fails when this is skipped, as `tests/test_protocol_versions.py`
   checks the frozen files against themselves and today's models, not against the outgoing
   version's last schema, so a review catches it.
2. Raise `PROTOCOL_VERSION`, regenerate `schema/protocol.schema.json` and freeze the new
   version's first files. `test_every_supported_version_has_its_frozen_files` fails without the
   frozen files, `tests/test_schema.py`'s `test_committed_schema_matches_the_models` without the
   regenerated schema, and `test_this_orbit_speaks_only_version_seven`, which pins today's
   supported versions, until it names the new ones.
3. Write the conversion from the new events to the old ones, the `convert` of `ProtocolSupport`
   in `orbit.agent.domain.previous_version`, and drop the conversion for the version that is no
   longer supported; `ProtocolSupport` holds one conversion, so the new one takes the old one's
   place. `test_every_event_example_validates_under_the_frozen_schema` fails for the outgoing
   version when an event it has is sent in a form its frozen schema refuses, though not when the
   replacement is a new event type, which that schema skips;
   `test_every_message_of_the_previous_version_is_still_in_the_schema` fails when the old event
   the conversion makes is removed; and `tests/test_previous_version.py`'s
   `test_a_server_speaks_this_protocol_version_and_converts_nothing_by_default`, which pins
   `keep_event`, until it names the new conversion.
4. Keep accepting the outgoing version's commands. `test_every_frozen_command_still_decodes`
   fails for the outgoing version when one of its commands no longer decodes, and
   `test_every_message_of_the_previous_version_is_still_in_the_schema` when one is removed.
5. Remove the messages now two versions past their deprecation, moving each entry from
   `DEPRECATED_MESSAGES` to `REMOVED_MESSAGES` (see [Deprecated](#deprecated)).
   `tests/test_deprecated.py`'s `test_no_deprecated_message_is_due_for_removal_at_this_version`
   fails while one is still in `Command` or `Event`.

## Deprecated

Deprecated messages are listed in `DEPRECATED_MESSAGES` in `orbit.protocol`, each with the
version that deprecated it. A message deprecated in version N stays through version N+1, because
a version N+1 server still has version N apps, and is removed in version N+2.
`is_due_for_removal` in `orbit.protocol` derives this from `list_supported_versions`: a message
is due once it was deprecated before every version the server speaks, so widening the supported
versions keeps it longer. Removing a message moves its entry from `DEPRECATED_MESSAGES` to
`REMOVED_MESSAGES`, a `RemovedMessage` of its name, wire type and the version that deprecated it,
which outlives the class, so the frozen files of a version still holding it stay exempt from the
checks of [The schema](schema.md). Messages removed before version 7, which no frozen file holds,
have no entry. Version 7
deprecated one, `TasksChanged`, which goes in version 9: nothing sends it since `TaskListChanged`
carries only what changed in the task list, and it stays in `Event` so a session's log holding
one still reads, and a frontend catching up on that log, a version 7 app included, replaces its
list with it (see [Tasks](tasks.md)).

Version 7 removed `StartupChecked`, which version 6 deprecated as the habitat's proof replaced
the startup check, and the `startup_check` kind of a session's `activity`. A `startup_checked`
event a session logged before is skipped, silently, whenever the log is read, as any event of a
type this orbit doesn't know is (see [Verification events](verification-events.md)). Version 7
also replaced `TasksChanged`, which carried the whole task list after every change to which
tasks it holds, their order or several of them, with `TaskListChanged`, carrying the tasks
changed, the ids removed and the order (see [Tasks](tasks.md)).

Version 2 removed `OpenSession`,
`ListSessions` and `SessionsListed`, which version 1 deprecated, along with the `"default"`
workspace id; `Attach` and `ActivateSession` replace `OpenSession`, and the `Catalog` and
`SessionStateChanged` say what `SessionsListed` did.

Version 4 removed `BatchesChanged`, which carried every batch kept whenever one changed; one
`BatchChanged` per change, carrying that batch alone, and `BatchDeleted` replace it (see
[Batches on the wire](batches.md)).

Version 5 added `reused` to a verification step's `status`, a new value in a `Literal` field (see
[Verification events](verification-events.md)). `VerificationFinished`'s `run` came within version
5, as a new field defaulting to `fresh`.

Version 6 replaced `VerificationFinished`'s `passed` and `run` with one `result`, `passed`,
`failed` or `reused`, so a reused step that failed can't be said. A finish a session logged
before still reads, its `passed` and `run` read as the `result` they meant (see
[Verification events](verification-events.md)).

`ToolCallStarted`'s `orbit_tool`, orbit's own name for the tool a call is to when it's one of
orbit's, came within version 6, as a new field defaulting to `null` (see
[Turns and agent runs](turns-and-agent-runs.md)).

`HabitatChanged`, a workspace's habitat record, and the Snapshot's `habitat`, defaulting to
`null`, came within version 6; an older frontend skips the event as one it doesn't know (see
[Habitats on the wire](habitats.md)). `HabitatProgress`, a habitat build's lines of progress,
came within version 6 likewise, and so did `BuildHabitat`, the command asking for a habitat's
build, which an older backend doesn't know. `HabitatChanged`'s `awaiting`, the proposal
awaiting the owner, defaulting to `null`, and `ConfirmHabitat`, the command confirming it, came
within version 6 too; an older backend doesn't know the command, and an older frontend ignores
the field.

`AgentContainer`, the container an agent's turn runs in, by its id and its
image's digest, came within version 6 as `TurnStarted`'s and `RunningAgent`'s `container`,
defaulting to `null`; an older frontend ignores the field (see
[Turns and agent runs](turns-and-agent-runs.md)).

`PairChanged`, `ContractChanged` and `PeerMessageSent`, a pair of tasks, its contract's changes
and its sides' messages, and the Snapshot's `pairs`, defaulting to empty, came within version 6;
an older frontend skips the events as ones it doesn't know, and ignores the field (see
[Pairs on the wire](pairs.md)). `EditContract`, the command changing a draft pair's contract,
came within version 6 too, which an older backend doesn't know.

`ScenarioChanged`, a hidden scenario as it now stands, and the Snapshot's `scenarios`,
defaulting to empty, came within version 7; an older frontend skips the event as one it doesn't
know, and ignores the field (see [Scenarios on the wire](scenarios.md)). `ApproveScenarios`, the
command approving scenarios' titles, came within version 7 too, which an older backend doesn't
know, and `RetireScenarios`, the command retiring scenarios, which an older backend doesn't know
either and an older frontend never sends. So did `ScenarioChanged`'s `question`, defaulting to none, which a frontend that doesn't
know it ignores, and `AnswerScenario`, the command answering it, which an older backend doesn't
know either.

The Catalog's background test state came within version 7: each `WorkspaceEntry`'s
`background_sets`, its `BackgroundSetEntry`s, defaulting to empty, and the Catalog's `background`,
its `BackgroundSettings`, defaulting to none, with `BackgroundSetState` an open set; an older
frontend ignores the fields, and a newer frontend joined to an older backend shows no background
sets (see [The handshake](handshake.md#welcome-and-the-catalog)).

`TaskState`'s `landed_fix`, the fix whose landed work completed the task, defaulting to `null`,
came within version 7; an older frontend ignores the field (see [Tasks](tasks.md)).

`TaskState`'s `fixes_removed`, the removed tasks its chain of fixes ran through, left out while
empty and defaulting to `[]`, came within version 7; an older frontend ignores the field (see
[Tasks](tasks.md)).

`TaskState`'s `scenarios`, the ids of the hidden scenarios the task works on, left out while
empty and defaulting to `[]`, and its `proves`, the `ProvedFinding` a prover's task proves, left
out while `null` and defaulting to `null`, came within version 7; an older frontend ignores the
fields (see [Tasks](tasks.md)).

`Activity`'s `work`, naming what waits for memory when it's neither a turn nor checks, such as
`command` for an agent's `run_command`, defaulting to `null`, came within version 7, an open set
a newer server may extend; an older frontend ignores the field, and shows a command's wait as a
check's (see [Session state](session-state.md)).

`Activity`'s `pod_places`, the `[habitats] local_pods` places a Forge pod waits for rather than
memory, defaulting to `null`, came within version 7; an older frontend ignores the field, and
shows the wait as a memory wait, from the `free_bytes` and `needed_bytes` still sent (see
[Session state](session-state.md)).

`ReadMemoryUse`, the command asking for a workspace's memory use per role, and `MemoryUse`, its
answer, came within version 7; an older backend doesn't know the command, and an older frontend
never gets the event, which goes only to the connection that sent the command (see
[Habitats on the wire](habitats.md#readmemoryuse)).

`ScenarioChanged`'s `written`, whether its test is saved, `unrecorded`, its
`UnrecordedRunsState` of runs in a row without a result with `UnrecordedReasonName` an open set,
and `blocked_by`, a needed task that ended without landing, each defaulting to none, came within
version 7; an older frontend ignores the fields, and a newer frontend joined to an older backend
reads them as none (see [Scenarios on the wire](scenarios.md)). The `unsent` reason, a run whose
commands couldn't be read or that found no set to run, came within version 7 in that open set; a
frontend that doesn't know it shows it as any reason it doesn't know.

`ScenarioChanged`'s `without`, what goes wrong if the scenario's behaviour doesn't hold, and
`adds`, the rule it adds to the owner's design, each defaulting to none, came within version 7
with `propose_scenario`'s arguments of the same names; an older frontend ignores the fields, and
a newer frontend joined to an older backend, or shown a scenario proposed before they were kept,
reads them as none (see [Scenarios on the wire](scenarios.md)).

`ScenarioChanged`'s `verdict`, the arbiter's latest verdict acted on as a `ScenarioVerdictState`
with `ScenarioVerdictName` an open set, `stopped`, why Orbit stopped working on the scenario,
`fix_attempts` and `fix_limit`, and `write_attempts` and `write_limit`, each defaulting to none,
came within version 7; an older frontend ignores the fields, and a newer frontend joined to an
older backend reads them as none (see [Scenarios on the wire](scenarios.md)).

`ApproveScenarios`' `standing`, whether the titles are approved under the owner's standing
permission, left out while false and defaulting to false, and `ScenarioChanged`'s `approved_by`,
who approved the scenario with `ScenarioApprover` an open set, defaulting to none, came within
version 7; an older backend drops `standing`, approving as the owner would, an older frontend
ignores `approved_by`, and a newer frontend joined to an older backend, or shown a scenario
approved before it was kept, reads it as none (see [Scenarios on the wire](scenarios.md)).

`ShowScenario`, the command asking for one scenario with its history and, on request, its hidden
test, and `ScenarioShown`, its answer, with its `ScenarioStepState` and `HiddenTest`, came within
version 7; an older backend doesn't know the command, and an older frontend never gets the
event, which goes only to the connection that sent the command (see
[Scenarios on the wire](scenarios.md#showing-a-scenario)).

`FindingState`'s `proof_kind` and `proof_reason`, with `proof_kind` an open set whose known values
are `TEST_PROOF` and `RULE_PROOF`, came within version 7, each left out when `null`; an older
frontend ignores them, and a newer frontend joined to an older backend reads them as `null` (see
[Tasks](tasks.md)). `ShowFinding`, the command asking for what a prover found of one finding, and
`FindingShown`, its answer, with its `FindingProofState`, came within version 7 too; an older
backend doesn't know the command, and an older frontend never gets the event, which goes only to
the connection that sent the command (see [Showing a finding](tasks.md#showing-a-finding)).

`RunningAgent`'s `note`, the note of the agent's last `ProgressNoted`, and `started_at`, when its
`AgentStarted` was published, each defaulting to `null`, came within version 7; an older frontend
ignores the fields, and a newer frontend joined to an older backend reads them as `null` (see
[Turns and agent runs](turns-and-agent-runs.md#open-requests-in-the-snapshot)).

`AutoEnded`'s `reason`, why auto stopped, set only for the outcome `planner_failed`, left out
when `null` and defaulting to `null`, came within version 7, and so did `planner_failed` in the
open set `AutoOutcome`; an older frontend ignores the field and shows the outcome as any it
doesn't know, and a newer frontend joined to an older backend reads `reason` as `null` (see
[Conversations](conversations.md#the-auto-depths-goal-ending-or-stopping)).
