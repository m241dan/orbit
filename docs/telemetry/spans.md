---
type: concept
title: Spans
description: What orbit records as OpenTelemetry spans once telemetry is turned on, how they're named, what they never hold, and which concept lists each.
covers:
  - src/orbit/tracing/*.py
  - src/orbit/agent/application/*_trace.py
---

# Spans

What orbit records as OpenTelemetry spans, the metrics it records from them, the live gauges it
reports, and what its agents send of their own, once telemetry is turned on (see
[Turning telemetry on](turning-on.md)). Span names are low-cardinality and start with
`orbit.`; metric and attribute names follow OpenTelemetry's GenAI conventions where one fits
(`gen_ai.*`) and start with `orbit.` otherwise.

Orbit's span, log record and span event names, its attribute keys, the OpenTelemetry keys it writes
or reads (`gen_ai.request.model`, `gen_ai.operation.name`, `gen_ai.tool.name`,
`gen_ai.tool.call.id`, `gen_ai.token.type`, the `gen_ai.usage.*_tokens` counts and `error.type`) and
the values of `orbit.command.outcome` are written once, in `orbit.tracing.names` (`SpanName`,
`RecordName`, `SpanEventName`, `AttributeKey` and `CommandOutcomeValue`). Every module that writes
them, from the trace modules, batches, triggers, the MCP proxy and the Kiro adapter to orbit's own
log lines, and orbit-tui for its `orbit.tui.action` span, and the metrics that read them back (see [Metrics](metrics.md))
take them from there, so a rename renames both sides rather than silently zeroing a metric. A
contract in `tests/test_contracts.py` scans every module under `src/orbit` but `orbit.tracing.names`
and fails on an `orbit.` or `gen_ai.` name, or `error.type`, spelled as a literal, apart from metric
instruments' names and a short, commented list of strings that start `orbit.` without naming
telemetry (the SQLite store's `orbit.db`, the spec folder marker `orbit.toml` in
`orbit.agent.domain.proofs`, `orbit.runner`,
`orbit.workspace` and `orbit.pair`, the runner's, the workspace's and a pair's integration check pod's Podman labels in `orbit.agent.domain.containers`,
`orbit.network` and `orbit.gateway`, the labels on a runner's networks and gateway container in
`orbit.agent.domain.runner_networks`, and `orbit.task`, `orbit.role` and `orbit.turn`, the labels
on an agent turn's container in `orbit.agent.domain.turn_specs`); another fails when
`orbit.telemetry.metrics` compares with a bare `"accepted"` or `"refused"` rather than
`CommandOutcomeValue`. Metric instruments' names, such as `orbit.tasks` and
`gen_ai.client.token.usage`, stay where each instrument is created.
The keys of span events' and spans' attributes are
`AttributeKey` members too, the short ones included (`error`, `proof`, `appeal`, the
`orbit.verify.step` event's `name`, `result` and `duration_ms`, and the connection's `since`,
`gap`, `code` and `reason`): a third contract fails on a string literal keying a dict passed to
`.event(`, `set_attribute(` or `set_attributes(` under `src/orbit`, directly or through a local
name.

Nothing a person or an agent wrote travels on a span beyond what is listed in these concepts: no
prompt, agent message, tool arguments or replies, diff or check output. The one exception from a
tool's arguments is a shell call's program, `orbit.tool.program`, the first word of its command
without its directory (see [Agent spans](agent-spans.md)), on spans only, and only when that word
is shaped like a program's name: letters, digits, `.`, `_`, `+` and `-`, starting with a letter
or digit, at most 64 characters, along a path free of whitespace and shell syntax. Anything else,
such as a PowerShell `$env:KEY="secret"` or a quoted script, leaves it off. A task's title is its
prompt's first line, and its reason the one line the task list shows. Content never goes on a
span: it goes to log records tied to spans by trace and span id (see
[Content logs](content-logs.md)).

## The spans

- Each task the work lane runs is one span, `orbit.task`, starting its own trace: who the task is
  (workspace, session, id, title, role, model and who queued it), what its turns cost in tokens,
  dollars and credits, how long it waited for a coder's slot, its fix attempts and the checks its
  agent ran, how verification and merging came out, and its final status and reason, with each
  verification step, a give-up and a merge conflict as events, and its wait and run as child
  spans (see [Task spans](task-spans.md)).
- Each command a frontend sends is one span, `orbit.command`: its type, the workspace and session
  it's for, the client that sent it and whether it was accepted or refused, with the code; it's a
  child of the span whose trace context its envelope carries, if any, else it starts its own
  trace, and the events it publishes carry its own (see [Command spans](command-spans.md)).
- A frontend may trace what its user does and send each command with that span's trace context,
  so their `orbit.command` spans are its children and one trace reads from what the user did to
  what its commands did: orbit-tui records an `orbit.tui.action` span for each action that sends
  commands, named in `orbit.tracing.names`. The web app sends its commands without a trace
  context.
- Each planner turn is one span, `orbit.planner.turn`, a child of the `SendMessage` command's:
  the workspace, session and model, what the turn cost, the drafts it proposed and how it ended.
  Each consulted turn runs in an `orbit.consultation` span, starting its own trace linked to the
  asking turn's: who asked whom, how long it waited in line and how it ended. The asker's turn
  hearing the replies starts its own trace too, linked to each consultation's span (see
  [Planner and consultation spans](planner-spans.md)).
- Each review, a reviewer's, a super reviewer's or a prover's, is one span, `orbit.review`,
  starting its own trace: who queued it, the commits, round and batch it reviewed, its cap, the
  suggestions it made and had refused, for a prover its finding's lens and kind and how its proof
  ended, for a merge pass its review's proofs counted by lens, and what it cost (see
  [Review spans](review-spans.md)).
- Each agent process is one span, `orbit.agent.process`, under the task's run, the planner's turn
  or the review it works for: its role, the skills its instructions delivered, how it exited, its
  turns, the tools it called, as sorted names with their counts, and the skills' files it read
  with `read_skill`; each turn it reports is a child span, `orbit.agent.turn`, with the turn's id,
  how it ended (or `unfinished`) and what it cost; each tool call it reports is a child of its
  turn, `orbit.tool.call`, with the tool's name, the call's id and how it came out (`ok`, `error`
  or `unfinished`), never its arguments or output; each call it makes to orbit's tools is a child
  span, `orbit.agent.request`,
  with the tool and whether the reply was an error (a `read_skill` call's with the skill and file
  asked for, `orbit.skill.name` and `orbit.skill.file`, refused or not), and each verification
  step a call runs, verifying a `complete_task` claim or for `run_check` (a step it names, or each step a
  `run_check` with no step runs), is a child of that call,
  `orbit.verify.step`, with its name and result; each command a `run_command` call runs is a
  child of that call, `orbit.pod_command`, with the times it waited for memory, took to start
  and ran, how it ended, its exit status and its output's size, never the command or its output;
  a call to a proxied MCP tool is a child
  `orbit.mcp.call`, linked to the agent's process, with the server, the tool and how it came out,
  never its arguments or result (see [Agent spans](agent-spans.md)).
- Each run of a named set is one span, `orbit.check_set`, starting its own trace: the workspace, the set
  (`orbit.verify.set`), how it came out and the step that failed, with each step it ran a child
  `orbit.verify.step` (see [Check spans](check-spans.md)). Each background round is one too,
  from its request to the end of its findings report, marked `orbit.verify.background`, with how
  long it waited and ran, why it ended and how many new problems it reported (see
  [Check spans](check-spans.md#background-rounds)).
- Each read of a background set's findings folder after a round, with the report of its new
  problems, is one span, `orbit.background.findings`, starting its own trace: the workspace and
  the set (`orbit.verify.set`); a folder that can't be listed or a store that fails marks it
  failed (see [Background sets](../verification/background-sets.md#reading-findings)).
- Each detection of a workspace's habitat, as it opens, is one span,
  `orbit.habitat.detection`, starting its own trace: the workspace, the record's source
  (`orbit.habitat.source`) and state (`orbit.habitat.state`), and whether it changed
  (`orbit.habitat.changed`); a tree or store that fails marks it failed, with neither (see
  [Habitat records](../habitats/records.md#detection)). Each build of a workspace's habitat is
  one span, `orbit.habitat.build`, starting its own trace: the workspace, why it ran
  (`orbit.habitat.build.reason`: `opened` as the workspace opens, `asked by the owner` for
  `BuildHabitat` or `orbit habitat build`, or `inputs changed: <paths>` after a landing changes
  the habitat's inputs), each phase's outcome
  (`orbit.habitat.build.outcome`, `orbit.habitat.slice.outcome` and
  `orbit.habitat.proof.outcome`: `passed` or `failed`, each phase that ran), the image's and the
  slice's ids (`orbit.habitat.digest` and `orbit.habitat.slice_digest`) once built, and the state
  it left the record in (`orbit.habitat.state`); a container that won't stop or a checkout
  that won't drop adds an `orbit.habitat.cleanup_failed` event, its `error` the runtime's or
  git's, without failing the span; a store that fails marks it failed (see
  [Building and proving habitats](../habitats/building.md)). The build of the habitat builder's
  proposal is an `orbit.habitat.build` span too, its reason `proposed by the builder`, but nested
  under the span current as it starts rather than starting its own trace; it records the
  workspace, each phase's outcome and the state the build reached (`orbit.habitat.state`:
  `proven` or `broken`), not the image's or the slice's digests.
- Telling a workspace's gateway what its runs may reach as the workspace opens is one
  span, `orbit.habitat.gateway`, starting its own trace, with the workspace; a gateway
  the runtime refuses or fails, or orbit's MCP host not starting, marks it failed, `Orbit
  couldn't tell the gateway what runs may reach: …`, and opening goes on (see
  [Network modes and allowed hosts](../habitats/network.md#through-the-proxy)).
- When `orbit serve` starts, removing the run containers its own previous
  run left is one span, `orbit.habitat.prune`, starting its own trace; a prune the runner fails or
  doesn't answer marks it failed, with the runtime's error, and start-up goes on (see
  [How a turn runs in a container](../habitats/runs.md#a-previous-orbits-containers)).
- Then, deleting its own orbit's run conversation folders, those a run killed with its previous
  process left, other orbits' kept, and the runs' folders of every chat that no live process
  holds, as a killed read-only chat leaves them, is one
  span, `orbit.habitat.run_conversations`, starting its own trace; a deletion that fails marks it
  failed, with the error naming the folder, and start-up goes on (see
  [An identity's runtime state](../habitats/identity.md#conversation-folders)). A run's own folder
  that can't be deleted as the run ends adds an `orbit.habitat.cleanup_failed` event to the span
  current.
- Then, making the registries `[images]` names the runner's is one span,
  `orbit.habitat.registries`, starting its own trace; a runner that refuses it, as one reaching
  a remote Podman does, fails it or doesn't answer marks it failed, with the runtime's error, and
  start-up goes on (see [Image registries](../habitats/images.md#a-refusal)).
- A turn or check run whose container's memory limit is the first to
  reach the gate on containers' limits while the runner's capacity can't be found adds an
  `orbit.habitat.capacity_unread` event to the span current, its `error` the runtime's; it then
  starts without waiting (see [Taking turns](../tasks/taking-turns.md#containers-memory-limits)).
- In the runner, a read of a container's cgroup `memory.events` that fails, as a watched `exec` starts
  or once it has exited, adds an `orbit.habitat.memory_events_unread` event to the span current,
  its `error` Podman's; the command's ending then counts as `exited` (see
  [The runner](../habitats/runner.md#a-kill-for-memory)).
- A read of a container's CPU use that fails, as a check step or an agent's turn starts or ends,
  or an end reading below the start, adds an `orbit.cpu.unread` event to the step's
  `orbit.verify.step` or the turn's `orbit.agent.turn` span, its `error` the runner's or the
  reason, in place of `orbit.verify.step.cpu_seconds` or `orbit.turn.cpu_seconds`; the step or
  turn goes on (see [Agent spans](agent-spans.md)).
- A mirror's upkeep after a sync that fails, or whose object counts can't be read, adds an
  `orbit.mirror.upkeep_failed` event to the span current, with git's `error`; the sync still
  succeeds (see [Mirrors and checkouts](../habitats/mirrors.md#upkeep)).
- As an agent's turn ends, before its container is removed, the span current, the task's for a
  task's run and the conversational turn's for a conversation, gets the memory the turn used:
  `orbit.role`, `orbit.turn_memory.minutes` (a float), `orbit.turn_memory.held_mb` (the size its
  container held, left out for no limit), `orbit.turn_memory.highest_anon_mb`,
  `orbit.turn_memory.highest_swap_mb`, `orbit.turn_memory.times_at_limit` and
  `orbit.turn_memory.killed` (`killed` or `not_killed`); no prompt, command or output. A read of
  the runner's peaks that fails adds an `orbit.habitat.turn_memory_unread` event instead, and a
  record in the store that fails an `orbit.habitat.turn_memory_unrecorded` event, each with the
  `error`; neither fails the turn (see
  [How a turn runs in a container](../habitats/runs.md#the-memory-a-turn-used)).
- A read of a task's carried proofs that fails, as for a `get_task`, marks the span current
  failed with `Orbit couldn't read the proofs task <id> carries: <error>`
  (`word_carried_proofs_unread`), the store's error recorded on it; the task's brief then lists no
  proofs (see [Finding proofs](../reviews/proofs.md#carried-by-the-fix-task)). A batch review
  round whose newest proofs can't be read marks it failed the same way, with
  `word_review_proofs_unread` (see [Lens reviews](../reviews/lens-reviews.md)).
- A proof run before a fix task's coder starts that can't start, as with no habitat or a container
  that won't start, adds an `orbit.proofs.unrun` event to the task's span, its `proof` the proof's
  step name and its `error` the runtime's message; the coder then runs (see
  [Finding proofs](../reviews/proofs.md#already-fixed)). A landed proof run again before its
  batch's review that can't run, for want of a habitat, a container that won't start, git
  failing to make its checkout or Orbit stopping before its run finished, adds the same event to the span current as the review is queued,
  the task whose landing made it due; its lens then reviews as if it passed (see
  [Finding proofs](../reviews/proofs.md#after-the-batch-lands)).
- A save of findings' bodies and proofs' notes that fails adds an
  `orbit.findings.details_unsaved` event to the span current, its `error` the store's message; the
  review carries on, and the next save tries them again (see
  [Finding proofs](../reviews/proofs.md#whats-kept-of-a-finding-and-shown)).
- A fix's new tests that can't start before it, as with no habitat or a project's setup that
  fails in their fresh checkout, add an `orbit.fails_before.unrun` event to the span current, its
  `error` the notice saying why; verification then goes on (see
  [Finding proofs](../reviews/proofs.md#new-tests-fail-before-the-fix)).
- Each host the gateway's proxy refuses a run, as the gateway reports it,
  is one span, `orbit.egress.refusal`, starting its own trace, with an `orbit.egress.refused`
  event: the workspace (`orbit.workspace.id`), task (`orbit.task.id`) and role (`orbit.role`) of
  the container orbit started at the refused address, each left out that its labels don't name,
  as a step's or a proof's name no task, and all three left out for an address orbit didn't
  start; the host (`orbit.egress.host`) and the address (`orbit.egress.client_address`) always
  (see [The gateway](../habitats/gateway.md#refusal-reports)).
- Each `fetch_page` call adds an `orbit.fetch_page` event to its call's
  span: the agent's task (`orbit.task.id`), the URL asked for (`orbit.fetch.url`), whether the
  page was `fetched` or `refused` (`orbit.fetch.outcome`) and the bytes of it read
  (`orbit.fetch.bytes`, 0 when refused) (see
  [Fetching pages](../habitats/network.md#fetching-pages)).
- Each frontend's WebSocket to `orbit serve` is one span, `orbit.connection`, starting its own
  trace, from when it's accepted until it's closed: where it connected from, the client and
  protocol version its `Hello` gave, and, as events, that `hello`, a `reconnect` with the `seq` it
  catches up from and how many were stamped since, each `attach` (with the workspace and session)
  and `detach`, and the `close`, with its code and reason (see
  [Connection spans](connection-spans.md)).
- Each stage a batch's repository runs is one span, `orbit.batch.stage`, starting its own trace:
  the batch's name (`orbit.batch.name`), the workspace (`orbit.workspace.id`), the stage's index
  (`orbit.batch.stage`) and how it ended (`orbit.batch.outcome`: the auto ending once saved;
  `refused` when a command sent for the stage was refused; `failed` when starting it failed
  partway; `stopped` when the batch stopped while its commands were being sent; `stuck` when its
  batch session left `auto` or was lost; or `deleted` when its batch was deleted) (see
  [Running batches](../batches/running-batches.md)).
- Each [paired task](../habitats/pairs.md#failures-and-restarts)'s integration check and
  landing, its retries included, is one span, `orbit.pair.integration`, starting its own trace,
  with the pair's id (`orbit.pair.id`); a check or landing that fails in git or the store marks
  it failed, with the notice both sides get, and a pod whose removal fails marks it failed too,
  `Couldn't remove the integration pod: …`.
- Having the pairs a restart left integrating, ready or landing work again as `orbit serve`
  starts is one span, `orbit.pair.reopen`; a store that can't read the pairs marks it failed,
  `Couldn't set working again the pairs a restart left integrating: …`, and leaves them as they
  are.

Work that runs on in the background links to what started it rather than nesting under it: each
task's span links to the `RunTasks` command that started its run, or to the review whose
suggestions it runs, and keeps that link when a run the usage limit or an API outage stopped
starts again; each review's links to the task whose landing made it due, or, for a super review,
to the `FireTrigger` command or the landing that called for it (see
[How traces connect](traces.md)).

The [telemetry pipeline plan](../plans/00021-feature-telemetry-pipeline.md) and the
[remaining spans plan](../plans/00022-feature-remaining-spans.md) record the requirements.
