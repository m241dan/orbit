---
type: concept
title: Approvals in the web app
description: The web app's decision card at the end of the timeline asking about consultations held past their asker's hourly limit and agents' MCP tool calls held for approval, in the TUI's words, with its a/h/d keys and buttons, the modal as its fallback when the card is less than half in view as a request arrives, queued one at a time with a count on the All tab, and closed by another frontend's decision, an expiry or a withdrawal.
covers:
  - web/src/view/approvals.ts
  - web/src/control/approval-keys.ts
  - web/src/ui/ApprovalModal.tsx
  - web/src/ui/DecisionCard.tsx
  - web/src/link/inView.ts
---

# Approvals in the web app

The web app asks about what waits for your approval as the TUI does (see
[Consultants](../planning/consultants.md) and [Approving calls](../runtimes/approving-calls.md)),
with the TUI's wording and choices (`web/src/view/approvals.ts`, ported from
`orbit.tui.view.approvals`):

- A consultation held past its asker's hourly limit (`ApprovalRequested`), titled
  `Consultation past the hourly limit`: `The planner wants to ask the experimenter: 'Check X'. It
  has asked 6 times this hour.`, with **a** Allow, **h** Allow for the rest of the hour and **d**
  Deny.
- An agent's call to an MCP tool its server holds (`ToolCallHeld`), titled `Tool call waiting for
  approval`: `The coder wants to call github__create_issue with {"title": "Flaky test"}.`, its
  arguments as JSON spaced as the TUI's, each value longer than 60 characters cut short with `…`,
  with **a** Allow and **d** Deny.

## The decision card

The request asked about shows first as a decision card at the end of the timeline, under every
[tab](tabs.md) (`DecisionCard` in `web/src/ui/DecisionCard.tsx`, the `.decision` card of
`orbit.css`): its title, its question (a call's as `The coder wants to call github__create_issue
with:`, its arguments in a block below, cut short as above; a consultation's as above), and a
button for each choice, by its label and its key's badge (`Allow a`, `Allow for the rest of the
hour h` on a consultation, `Deny d`), each doing what its key does. `+1 more` follows the buttons
while others wait, and the All tab carries a badge counting every request held. The timeline,
while it follows the latest output, scrolls to show the card as it arrives.

While the card shows without the modal, its `a`, `h` (on a consultation only) and `d` decide it
wherever the focus is, but not while typing, over the windows', lists' and conversation's keys that
share them; every other key keeps working, so on a held call, which offers no `h`, `h` still moves
between windows (see [The web app's keys](keys.md)).

## The modal as the fallback

So that a request can't go unseen, the modal opens over the card when the card is less than half in
view as the request arrives: the timeline scrolled up, a mark held, or the centre not showing the
conversation, as while a picker, a confirm or another modal covers it. The card measures its share
in view with an `IntersectionObserver` (`measureInBrowser` in `web/src/link/inView.ts`; a page without
one counts as nothing in view), and `placeHeld` decides, from that share and whether the
conversation shows (`isConversationOpen` in `web/src/state/app.ts`), whether it shows as a card
alone or with the modal too. The outcome is kept in the app's state per request (`heldPlace`,
`findHeldShow`), decided as each request reaches the card, so scrolling afterwards opens or
closes nothing; opening Flow is the one later change, turning a request shown as a card alone
into the card and the modal (`showCardModal` in `openFlow`), as Flow covers the conversation; the next one in the queue is placed anew as it takes the card. A placement
belongs to the session viewed, as a request's number counts only within its session: viewing
another session, or none, drops it, so that session's request is placed anew, while a fresh
`Snapshot` of the same session keeps it, and a reconnect opens or closes nothing. So too the
request asked first: a fresh `Snapshot` of the same session keeps it first, while another
session's queue starts afresh, consultations first, whatever the session left showed.

The modal (`ApprovalModal`, styled with `orbit.css`'s dialog classes) asks the same, with a button
for each choice, by its key and label, and its key decides it too; `esc` doesn't answer, as the
request waits for one. It takes the focus as it opens, so its keys work even if you were typing,
and no button is focused, so a stray `enter` decides nothing. While it shows, only its keys are
bound, over a confirm or any other modal but the link notice and the storage-halt modal: those
come first in `COVERS` (`web/src/state/app.ts`), the first cover that applies winning, so while
either shows, its keys are bound instead.

Deciding on the card or the modal removes both and sends `DecideApproval(consultation, decision)`
or `DecideToolCall(call, decision)` (see [Consultations](../protocol/consultations.md) and
[Held tool calls](../protocol/held-tool-calls.md)); a call is allowed only by **a**. The first
decision from any frontend applies; a refusal of yours, such as `unknown` for one another frontend
decided first, says nothing.

## Queued and settled

Several held at once are asked about one at a time, in the order they were held, each once: the
next shows as the one shown is decided or settled (`queueHeld`, `followHeld` and `dropHeld` in
`web/src/view/approvals.ts`, called on the queue the app's state keeps as `held` in
`web/src/state/app.ts`). Every tab of the app viewing the
session asks; `ApprovalDecided` or `ToolCallDecided`, whether another frontend decided, the request
expired or the agent's call was withdrawn, removes its card and modal here too, or drops it from
those waiting, without a note, as the TUI does. Only the session viewed's requests and decisions count.
Once the app views no session, as when the `Catalog` stops listing the workspace it was on,
every request held goes, since nothing more about them will come, and the workspace picker
opens without one asked about over it. A `Catalog` still listing the session viewed, as when
another workspace is added or a session renamed, keeps every request held, and the one shown
stays asked about.

On joining a session, its Snapshot's `approvals` and `tool_calls` are asked about, consultations
first; a Snapshot that no longer holds the one shown removes it, and one that still does keeps it
shown.
