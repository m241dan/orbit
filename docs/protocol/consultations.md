---
type: concept
title: Consultations
description: How a conversational role consults others through the protocol's events, how replies and interruptions reach it, and the hourly limit with its approvals.
covers:
  - src/orbit/agent/application/consultations.py
  - src/orbit/agent/application/approvals.py
---

# Consultations

A conversational role whose role has `consults` can ask the roles named there through the orbit
tool `consult(role, message)`, which agents of other roles are refused, as for any tool their
role lacks. It returns at once: `Asked the experimenter (consultation 1); its reply will arrive
as a message.`, the number unique in the session. It's refused for a role it doesn't consult, a
disabled one, or an empty message.

The consultation waits in the consulted role's line, in order with the user's messages to it, and
runs as one of its turns, one at a time. As it's asked, and each time its place changes, the
backend publishes `ConsultationAsked(consultation, asker, consultant, title, position)`: `title`
is the message's first line, and `position` is 1 once it runs next, or runs. A `SendMessage` to
a role busy with a consultation or a reply, or with turns waiting, joins its line rather than
being refused.

When the consulted turn ends, its last assistant message is the reply: the backend publishes
`ConsultationAnswered(consultation, asker, consultant, title, reply, interrupted)` and delivers
it to the asking role as a message, `Experimenter's reply to 'Check X' (consultation 1):` and the
reply. The asking role hears it in a turn of its own: at once if it's idle, after its current
turn otherwise, after any message of the user's waiting for it, and several replies waiting
together in one turn. `interrupted` says why a consultation didn't run to its end; it's `null`
for one answered. Both events are logged.

A consultation that can't reply is still answered: `ConsultationAnswered` has an empty `reply`
and `interrupted` saying why, and the asking role hears `The experimenter's consultation 'Check
X' was interrupted: <why>.` the same way. `<why>` is `it was cancelled` (a `CancelTurn` of the
consulted role's lane), `it failed: <error>`, `Claude's usage limit was reached` or `Claude's
API wasn't answering` (naming the runtime), `the session was switched` or `orbit restarted`.
Consultations pending are saved in the session record; those still pending as the session is
switched away from or orbit stops are answered so as the session opens again.

## Approving consultations past the hourly limit

Each role's consultations count against its `consult_limit_per_hour` (6 by default; 0 means no
limit) over a rolling hour. One asked past it is held, rather than queued: `consult` returns
`Asked the experimenter (consultation 7), past your hourly limit, so it waits for the user's
approval; …`, and the backend publishes `ApprovalRequested(consultation, asker, consultant,
title, asked)`, `asked` counting the consultations the asker asked in the past hour. A frontend
asks the user about it, and answers with `DecideApproval(consultation, decision)`: `allow` queues
it; `allow_hour` queues it, and every other consultation held from the same asker, each with
its own `ApprovalDecided`, and lets its asker consult freely for an hour from then; `deny`
answers it as interrupted, `you declined it`. The first decision applies: the backend publishes
`ApprovalDecided(consultation, decision)`, at which every frontend still asking about it stops,
and refuses any later one with `unknown`. A consultation held for an hour with no frontend
viewing the session expires: it's answered as interrupted, `it expired waiting for approval`,
and `ApprovalDecided` says `deny`. The consultations held are in the `Snapshot`'s `approvals`;
they're saved with the session like any pending, and answered so as it opens again. As the
session is switched away from, the backend publishes `ApprovalDecided(consultation, deny)` for
each consultation held, so every frontend still viewing it stops asking; each is saved as pending,
interrupted by the switch, and its asker is told `the session was switched` as the session opens
again. The session switched to starts with no `approvals`. If the switch fails and the session
stays open, each consultation held is asked about again with its `ApprovalRequested`.
