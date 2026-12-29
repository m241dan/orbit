---
type: concept
title: Stopping work
description: CancelTurn and CancelAgent, which stop the work in a lane or one agent's, and ReleaseHold, which releases the holds on merges by hand.
covers:
  - src/orbit/agent/application/work_commands.py
  - src/orbit/agent/application/workspace_host.py
---

# Stopping work

`CancelTurn(lane)` stops the work in `lane`, `work` unless given: in the work lane (the lane
whose roles merge their work, `work` for the built-in roles), the task run, or its wait to start
again, which holds the lane until the user asks for work again; in a conversational role's lane
(`planner` for the planner), the turn of the role answering there; in any other lane of the
roles' (such as `review`), whose tasks start by themselves, every task running there (the review
lane runs up to `review_slots` at once), and the lane goes on with the tasks still waiting;
`CancelAgent` stops just one of them. Stopping a lane with nothing running is accepted, and does
nothing more but in the work lane, which it holds all the same: work that would start by itself,
such as tasks a review queued, waits until the user asks for work again. It's refused with `unknown` for a lane there's none of, naming those there are: it
accepts the lanes the Catalog lists, so a disabled planner's only while an enabled conversational
role shares it.

`CancelAgent(agent_id)` stops agent `agent_id`'s work: a named set's run, a background test's
running round (`background-<set>`, which then waits until the branch moves; see [Background
sets](../verification/background-sets.md#the-rounds-agent)), or the task of an agent in a lane whose tasks start by themselves, such as a reviewer's review, on
its own; a conversational role's turn, such as the planner's, as `CancelTurn` does for its lane;
and any other agent's, the task run it's in, as `CancelTurn` does for the `work` lane. It's
refused with `unknown` for an agent that isn't running: `No running agent 'agent-9'.`

## Releasing holds on merges

`ReleaseHold()` releases every hold on merges into the user's branch by hand, the sets' and the
blocking findings', though the sets holding them haven't passed: the `merge_holds` in session
state (see [Session state](session-state.md)) go empty, a `Notice` says which sets haven't
passed and which findings aren't fixed (`Merges resumed by hand; stress hasn't passed.`, or
`stress and soak haven't passed` for several, `the finding from bugs-reviewer isn't fixed` for a
finding's, joined with `and`), and the work waiting (`waiting_to_merge`) lands, in order, as when
the last hold lifts by itself, a conflict handled as any merge's. A set that fails again
afterwards starts a new hold, with its notice and a fix of its own. It's refused with `invalid`
while no hold is on, as with no set that holds merges: `Merges aren't held.` A read-only orbit
queues it whether or not it knows of a hold, as the owner starts and lifts them, and runs it on
the holds the owner left once it takes the repository over (see
[Read-only orbits](read-only-orbits.md)). It was added to version 2; an older backend refuses it
as a command it doesn't know.
