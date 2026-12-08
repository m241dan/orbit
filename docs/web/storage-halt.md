---
type: concept
title: Storage halts in the web app
description: The web app's modal and red banner over the composer while the session viewed is halted because a write to the store failed; enter or either Try again button sends ResumeStorage, j/k and the arrows scroll the explanation, esc or Close closes the modal, and the halt lifting clears both.
covers:
  - web/src/view/storage.ts
  - web/src/state/halt.ts
  - web/src/control/halt-keys.ts
  - web/src/ui/HaltModal.tsx
---

# Storage halts in the web app

The web app shows a session halted because a write to the store failed as the TUI does (see
[Storage failures](../storage/storage-failures.md)), with its wording (`web/src/view/storage.ts`,
ported from `orbit.tui.view.storage`).

The session halts, here, when the session viewed sends the halting `ErrorOccurred` coded
`storage_failed`, when any command is refused coded `storage_failed` (see [Codes](../protocol/codes.md)),
and on joining a session whose Snapshot's `storage_halt` holds an explanation (see
[The handshake](../protocol/handshake.md)). Each opens a modal titled `Session stopped: storage
failed`, a dialog outlined in red, showing the whole explanation in its body, with its hint and its
buttons, `Try again` the primary one, at its foot, or shows the new explanation in it if
it's open, and shows a red banner over the composer (see [The banners](prompt.md#the-banners))
naming the write that failed as the
explanation's first line names it: `Session stopped: event log failed; see the transcript`, or
`session record failed`, or `review count failed`, else `storage failed` (`haltStatus`). The
`ErrorOccurred` also shows in the conversation, as any error does.

- **enter**, or the **Try again** button on the modal or the banner, sends `ResumeStorage` (see
  [Resuming storage](../protocol/resuming-storage.md)). The modal stays as it was; a refusal
  coded `storage_failed` shows its explanation, made afresh for the failure now, in the modal and
  the banner. Only the latest try counts.
- **j**/**k**, or the arrows, scroll a long explanation.
- **esc**, or the modal's **Close** button, closes the modal, leaving the banner. A later
  command refused for the halt opens it again.

The halt lifts, clearing both the modal and the banner, once the latest `ResumeStorage` is
accepted, or a Snapshot of the session comes with `storage_halt` null. While the modal shows, only
its keys are bound, over any other modal but those about the link (see
[The web app's keys](keys.md)). Whether the session is halted, and whether the modal is open, is
the app's state's `halt` (`web/src/state/halt.ts`); `HaltControl` in
`web/src/control/halt-keys.ts` drives the modal, `web/src/ui/HaltModal.tsx`.
