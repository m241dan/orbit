---
type: concept
title: Conversations
description: SendMessage and its attachments, the MessageSent echo of what the user said, ResetConversation, for the planner and the other conversational roles, ReasoningMessage, an agent's reasoning kept but not shown, and AutoEnded, the auto depth's goal ending or auto stopping.
covers:
  - src/orbit/agent/application/work_commands.py
  - src/orbit/protocol/attachments.py
  - src/orbit/protocol/commands.py
  - src/orbit/protocol/events.py
  - web/src/link/attachments.ts
  - web/src/link/attachments.cases.json
---

# Conversations

`SendMessage(agent, text)` starts a turn of the conversational agent `agent`: the planner, or
any other enabled role with `conversation = true`. Each has a seat of its own: its own
conversation, saved with the session and carried on when it's opened again, its own settings
(see [Settings](settings.md)), and its turns in its role's lane, so roles in different lanes
answer at once. A lane runs one turn at a time: a message to a role while it, or another
conversational role in its lane, is still answering is refused with `busy`, naming the role
answering (`The planner is already answering.`), and the lane's `BusyChanged(busy=false)` comes
once no turn in it runs. It's refused with `unknown` for an agent that isn't conversational,
naming those that are (`Agent 'coder' can't be messaged; the agents you can message are planner
and architect.`), with `not_configured` for a disabled conversational role (`architect is
disabled in this project's configuration.`), for the planner, without a planner role
(`Planning needs a planner role.`), and with `invalid` for a role whose saved
conversation is from another runtime than the one it now runs on, until it's reset (`The
architect's saved conversation is from claude, and it now runs on kiro; reset the
architect to start one on kiro.`). A message to a role busy with a consultation joins its line instead
(see [Consultations](consultations.md)).

## The user's messages

When the backend accepts a `SendMessage`, it publishes `MessageSent(command_id, agent, text)`
before the agent's turn on it, before the command's `CommandAccepted`. It's logged, so a
Snapshot's transcript and `HistoryPage`s hold what the user said along with what was answered. A
refused message publishes none.

It carries the `command_id` of the command it accepts, so a frontend can tell its own from
another frontend's. The web app shows each `MessageSent`, live or in a transcript, as a prompt
under the agent's tab (see [The prompt](../web/prompt.md)); a frontend that shows its user's
prompt as soon as it's sent, as orbit-tui does, skips the echo of a command it sent itself.

## Attachments

`SendMessage` may carry `attachments`, each an `Attachment(name, media_type, content)` with the
file's content in base64; its `text` may then be empty, though a message with neither text nor
attachments, or only blank text, is invalid. `MessageSent` echoes them as `attachments`, each an
`AttachedFile(name, media_type, size)`: the stored name and the size in bytes, never the content,
so the event log and replays stay small. Both default to none and are left off the wire when
empty, so a message without files is sent as it was, an older peer drops the field, and
`PROTOCOL_VERSION` stays. The web composer sends them (see
[Attaching files](../web/prompt.md#attaching-files)); the backend takes them for the planner alone, stores them in its workspace and names them in its turn (see
[Uploads](../planning/uploads.md)).

`orbit.protocol.attachments` writes the rules down once, and the web app mirrors its kinds and
limits as plain constants in `web/src/link/attachments.ts`, which `tests/test_web_attachments.py`
holds equal to them, beside `wordSize`, `word_size`'s twin. The rules' cases are written once too,
in `web/src/link/attachments.cases.json`: sizes and their words, files and the refusal of each
(per kind, one at its limit and one a byte over), and roles and theirs. pytest checks
`word_size`, `check_names_and_sizes` and `check_role` against them, and vitest the web app's
`wordSize`, `checkAttaching` and `refuseAttaching`, so a rule or wording changed on one side
fails that side's tests:

| Kind | Extensions | Content | Most |
|---|---|---|---|
| `text` | `.md`, `.txt`, `.toml`, `.json`, `.yaml`, `.yml` | UTF-8 without NUL bytes | 5 MB |
| `pdf` | `.pdf` | starts `%PDF-` | 20 MB and 100 pages |
| `image` | `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp` | PNG, JPEG, GIF or WebP magic bytes | 5 MB |

A message carries at most 5 files and 40 MB in all, an MB being a million bytes. The extension,
ignoring case, names the kind (`find_kind_by_name`), and the content must show it (`sniff_kind`).
Frontends check names, sizes and counts before sending (`check_names_and_sizes`); the control plane
checks all of that and each file's content (`check_attachments`), and counts a PDF's pages itself,
wording a refusal with `check_pages`. Each returns `AttachmentsAccepted` or `AttachmentsRefused`,
whose `reason` names the first file at fault and why, checked in this order: the count, each
file's name and size, the total, then, by the control plane's `check_attachments` alone, each
file's content: `6 files: at most 5 per message`, `spec.docx: not a text file, PDF or image`,
`big.md: over 5 MB`, `5 files: over 40 MB per message`, `x.pdf: not a PDF`, and `check_pages`'s
`big.pdf: over 100 pages`. So three 15 MB `.pdf` files, one not really a PDF, are refused with
`3 files: over 40 MB per message`. `word_size` words a size for a file's chip: whole bytes under 1 KB, whole
KB under 1 MB, then MB to a tenth, rounding half up (`12 KB`, `3.4 MB`, `5 MB`).

The control plane refuses a message with files, whole, before any is stored and before the turn
starts, in this order: with `invalid` for any role but the planner, as `check_role` says
(`Architect can't take attachments; only the planner reads them.`, the role's first letter upper
case and the rest as it is), naming the first file whose content isn't base64
(`spec.md: not valid base64`) or that `check_attachments` refuses; then, once the planner can take
the turn, naming a kind its runtime can't read (`Kiro can't read images.`), a PDF it can't read
(`bad.pdf: not a readable PDF`) or one of more than 100 pages (`big.pdf: over 100 pages`); and with
`internal` when the files can't be stored. The `MessageSent` of an accepted message names each
file by the name it's stored under.

## Resetting a conversation

`ResetConversation(agent)` ends the conversation of the conversational agent `agent`, the
planner or another, so its next message starts a fresh one, leaving the others' as they are; a
saved conversation from another runtime than the agent's is dropped, so its next message starts
one on its runtime.
Resetting the planner also re-reads its role from the project's config, keeping the role it
has, with an `ErrorOccurred` coded `invalid` saying why, when the config is invalid or the role
read can't run: no launcher for its runtime in this session, or a model that doesn't resolve. It publishes
`ConversationReset(agent)` and saves the session; with no conversation yet, a `Notice` says
there's nothing to reset (`The planner has no conversation to reset.`). It's refused as
`SendMessage` to it is, and with `busy` while the agent answers: `The planner is answering;
press ctrl+x to stop it first.`

## The agent's reasoning

An agent's reasoning during a turn is published as `ReasoningMessage(turn_id, agent_id, text)`,
among the turn's other events in the order the agent produced them, such as before the
`AssistantMessage` and `ToolCallStarted` it led to. Like any agent event, it's stored in the
session log, its text cut by `tool_output_kb`, and sent to telemetry as an `orbit.event` record
(see [Content logs](../telemetry/content-logs.md)). It isn't shown: the web app adds no entry for it,
live, on opening a session or paging its history, and it leaves the turn's state and the busy
state as they are; `orbit overview` ignores it too. Claude Code's thinking becomes these events
(see [Running agents on Claude Code](../runtimes/claude.md)), and so do Kiro's thought chunks (see
[Kiro's ACP updates](../runtimes/kiro-acp-updates.md)).

## The auto depth's goal ending or stopping

At the `auto` depth (see [The auto depth](../planning/auto-depth.md)), when the planner has
marked the goal done with `finish_goal`, in a turn that completed, the session is idle and the
goal's approved scenarios all pass, the backend publishes `Notice`
(`Auto: the goal is done after 2 phases.`, then the planner's summary) and
`AutoEnded(outcome, phases, summary)` to the connections viewing the session: `outcome`, an
`AutoOutcome`, is `done`, `phases` how many phases ran, and `summary` what the planner said of
the goal. It's published once per goal, and never in a session at another depth.

When auto stops a runaway run instead, after 10 phases in a row with no message, after a phase
that landed nothing, after a wake-up turn that planned nothing without saying the goal is
done, or when an approved scenario holding a goal marked done can't get a result, the backend
publishes the stop's `Notice` and `AutoEnded` with `outcome` `phase_cap`, `nothing_landed`,
`planned_nothing` or `scenarios_stuck`, the phases so far, and an empty `summary`. When a
planner turn ends in an error that isn't a usage limit or an outage, which pause and carry on
instead, while the goal is live and not marked done, auto stops with `outcome` `planner_failed`, the phases so far, an empty `summary` and
`reason`, the turn's error made one line, cleaned of bearer tokens and known secrets and cut to
500 characters (`word_planner_failure`); `reason` is left out for every other outcome. The web app
shows the notice in the conversation, and accepts `AutoEnded` and takes no action on it; a
frontend may tell its user more from `AutoEnded`, as orbit-tui does with a toast wording the
outcome, and the driving-orbit skill's driver does with a line giving the `reason`, when set, or
else the `summary`.

`AutoOutcome` is an open set, a plain string: `orbit.protocol` names the known outcomes
`AUTO_DONE`, `AUTO_PHASE_CAP`, `AUTO_NOTHING_LANDED`, `AUTO_PLANNED_NOTHING`,
`AUTO_SCENARIOS_STUCK` and `AUTO_PLANNER_FAILED`, and a newer
peer may send others, which an older one decodes as they are rather than refusing the event.
