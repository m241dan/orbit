---
type: concept
title: Consultants
description: How the planner, or any conversational role given consults, asks another conversational role such as the experimenter, and hears its reply later.
covers:
  - src/orbit/agent/application/consultations.py
  - src/orbit/agent/domain/consultations.py
  - src/orbit/agent/domain/consult_limits.py
  - src/orbit/agent/application/approvals.py
  - src/orbit/agent/external/instructions/experimenter.md
---

# Consultants

When a fact can only be found by running code, such as how a library behaves, the planner asks a
consultant rather than you: rather than asking you to run code and paste the output, the planner
asks the experimenter, saying in the same message what it's finding out and why, and carries on
meanwhile, asking you only about your own machine or accounts. Any conversational role can
consult the roles its `consults` field names (see `consults` under
[A role's fields](../configuration/role-fields.md)); the built-in
`planner` consults the `experimenter`.

## The experimenter

The `experimenter` is a conversational role the planner consults and you can talk to on its own
tab: it runs what it's asked to learn, such as how a library behaves, in a throwaway `copy` of the
project that's never merged, with the network and packages it needs, and answers with what it
observed; it saves a report when a finding will matter later (see [Reports](reports.md)). In a
project with a docs bundle it first reads the concepts about what it's asked, found by searching
their `title:` and `description:` lines (see
[Finding concepts](plan-records.md#finding-concepts)). Its
turns run in its own `experimenter` lane, for at most 30 minutes each.

Its copy is a writable checkout of the workspace's mirror, made at its conversation's first turn,
kept for the turns after it as each left it, never moved to a newer commit, so its experiments
carry on, and dropped when the
conversation ends or is reset (see [Copies](../configuration/role-workspaces.md#copies) and
[A conversation's directory](../configuration/role-workspaces.md#a-conversations-directory)). It's never your checkout, and never
merged.

## Asking and hearing back

A role with `consults` gets the orbit tool `consult(role, message)`, which returns at once (`Asked
the experimenter (consultation 1); its reply will arrive as a message.`); the consultation waits in
the consulted role's line, in order with your own messages to it, and runs as one of its turns.
That turn's last message is the reply: it reaches the asking role as a message (`Experimenter's
reply to '<first line>' (consultation 1):` and the reply), starting its turn at once if it's idle,
or after its turn and any message of yours waiting for it, several replies waiting together in one
turn.

The asking role always hears back: a consultation that can't reply reaches it the same way as
`The experimenter's consultation '<first line>' was interrupted: <why>.`, `<why>` being `it was
cancelled` (ctrl+x on the consulted role's tab), `it failed: <error>`, `Claude's usage limit was
reached` or `Claude's API wasn't answering` (naming the role's runtime), `the session was
switched` or `orbit restarted`. Consultations pending are saved with the session, and those a
switch or orbit stopping interrupted are answered so when the session opens again. A message you
send to a role busy with a consultation or a reply, or with one waiting, waits its turn too,
rather than being refused.

## In the conversation

The asking role's tab (and All) shows each consultation: `→ Asked Experimenter: <first line>` once
asked, ending in ` (2nd in line)` while it waits behind others, updated in place as it moves up;
then, once answered, `↩ Experimenter's reply to '<first line>' · N lines` with the reply's first
three lines, where enter opens the whole reply in the detail pane, or, for one interrupted, the
line `↩ Experimenter's consultation '<first line>' was interrupted: <why>`. The consulted role's
own tab shows its turn like any other. What a consultation costs counts for the consultant and is
shown as caused by the role that asked (see [What tasks spend](../tasks/spending.md)).

## The hourly limit

`consult_limit_per_hour` caps how many consultations a role may start in a rolling hour, 6 by
default; 0 means no limit. Past it, a consultation is held and every frontend viewing the session
asks: `The planner wants to ask the experimenter: '<first line>'. It has asked 6 times this
hour.`, with **a** Allow, **h** Allow for the rest of the hour (the role then consults freely for
an hour from your approval, and its other consultations held start too, closing their questions)
and **d** Deny. The first answer from any frontend applies and closes the others'. A denied
consultation reaches the asker as interrupted (`you declined it`); one held for an hour with no
frontend connected expires the same way (`it expired waiting for approval`).

The [consultants plan](../plans/00033-feature-consultants.md) records the requirements.
