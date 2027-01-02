---
type: concept
title: The planner
description: The one planner agent of a session, whom the prompt talks to, its tab and lane, and what it may read and use.
covers:
  - src/orbit/agent/application/planner.py
  - src/orbit/agent/application/planner_seat.py
  - src/orbit/agent/external/instructions/planner.md
---

# The planner

On any tab but another conversational role's, the prompt talks to the planner (its title reads
`Prompt · planner`; see [The web app's prompt](../web/prompt.md)). Orbit is for planning, tasks
and reviews, with no free-form chat
besides. The **planner** tab, always second in the strip, shows just the planner conversation:
your prompts, and the planner's messages, tool calls and exchanges with orbit (in the web app,
`alt+t` jumps
there, and pressed again goes on to any other conversational role's tab, then back to the tab you
were on; see [The web app's conversation tabs](../web/tabs.md)). Tell it what you want to build, and it plans it with you (see
[How the planner plans](how-the-planner-plans.md)).

## Its own lane

The planner answers in a lane of its own, so you can plan while tasks run (and press `ctrl+r`
while it answers). While the planner answers, its tab shows `●` and the prompt's title reads
`Prompt · planner · busy`; you can still type in the prompt, but `enter` only says `Planner is
busy` and keeps your text, to send with `enter` once the planner is free. `ctrl+x` stops only the
planner's turn and leaves the task run going, as does `[roles.planner] timeout_minutes`, if set,
once a turn runs that long, not counting its wait for memory (the turn ends in error); `ctrl+s` stops the task run, whichever tab is
shown. The task list beside it fills with drafts as the planner proposes them (see
[The planner's drafts](drafts.md)); when it says something while you're on another tab, the
planner tab gets a `*`.

## One agent for the session

The planner is one agent for the whole session: each prompt resumes its conversation, so it
remembers what you discussed. The conversation is its runtime's own, which the session names; when
the runtime can't find it any more, as after moving orbit to another machine or container without
its agent CLI's files, the prompt goes to a fresh conversation, saying `Couldn't resume the
planner's conversation; starting fresh.` It reads your checkout and can search the web but can't edit your
checkout; its own checkout follows the coder's committed work, made at it on the first turn and
moved to it before each turn after, so it reads what has landed since its conversation began and
the work waiting behind a merge hold, each turn whose checkout holds waiting work naming those
tasks, and a turn whose checkout can't be brought up runs on it as it was, after a notice saying
its files may be out of date (see
[A conversation's directory](../configuration/role-workspaces.md#a-conversations-directory)). It uses the model you picked with `ctrl+o`, which is saved with the session; with
`default` picked, it uses the planner role's model, if `.orbit/config.toml` or your `config.toml`
sets one (see
[Your machine's model, effort and runtime](../configuration/user-layer.md)).
A message may carry files, which orbit stores in your checkout's `.orbit/uploads/` and names
at the top of the planner's turn, for it to read and plan from (see [Uploads](uploads.md)).
When a fact can only be found by running code, it asks a consultant rather than you (see
[Consultants](consultants.md)). Before planning, and when you ask where things stand, it reads the
session's whole task list, queued, running and landed, so it doesn't propose work that's already
there (see [Reading the task list](task-list-tools.md)).

The planner's conversation is kept with its session, so it carries on across restarts and session
switches, until you reset it (see [Resetting the planner](resetting.md)).
