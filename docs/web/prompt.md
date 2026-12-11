---
type: concept
title: The web app's prompt
description: The composer at the foot of the web app's centre column, its recipient and settings chips, attach and send buttons, the files attached as chips, whom it talks to, its title and placeholder, how it grows with wrapped text and scrolls past 8 lines, sending with enter, the busy warning, what happens to text that's refused or sent while disconnected, and the banners over it.
covers:
  - web/src/control/prompt-keys.ts
  - web/src/state/prompt.ts
  - web/src/view/prompt.ts
  - web/src/view/attachments.ts
  - web/src/ui/Prompt.tsx
  - web/src/ui/fitHeight.ts
  - web/src/view/banners.ts
  - web/src/ui/Banners.tsx
---

# The web app's prompt

The prompt is the composer, a rounded box at the foot of the centre column, under the
conversation, while the app views a session, and works as the TUI's does (see
[The prompt](../tui/prompt.md)). `i` selects it and focuses its text box to type, and `esc` stops
typing; clicking the box selects it too. It's a window of its own, outlined in the accent colour
while it's selected (see [Moving between windows](keys.md#moving-between-windows)).

Under the text box, a row holds:

- the recipient chip, the avatar and label of the role it talks to; a click talks to the next
  conversational role, as `alt+t` does (see [The web app's tabs](tabs.md));
- the settings chips, `model <b>fable</b>`, `effort`, `depth` and `new tasks`, each opening its
  picker as a menu above it (see [The web app's settings](settings.md));
- the attach button, a paperclip titled `Attach files`, left of the send button (see
  [Attaching files](#attaching-files));
- the send button, titled `Send (enter)`, doing what `enter` does, its arrow centred in its circle.

Under the composer, a note says its title, `Prompt · planner · busy`, which labels the text box,
the prompt's refusal note, if there is one, and the hint `Press ? for shortcuts`, the `?` in a key
badge (`SHORTCUTS_HINT` in `web/src/view/shortcuts.ts`).

## Whom it talks to

It talks to the conversational role whose [tab](tabs.md) is shown, and to the planner on any other
tab (`findSeat` in `web/src/view/prompt.ts`). Its placeholder names the role by its label
(`Press i to talk to Planner, esc to stop typing`), the session viewed read-only or not, as the
TUI's does, and its title by name, `Prompt · <role>`,
marked `busy` while that role's lane is busy, from the Snapshot's busy lanes and `BusyChanged`,
and from the moment the prompt sends to it, as the TUI's is, so a second prompt can't race the
turn (a refusal other than `busy`, `Not connected` included, frees it again), and
`read-only` while another orbit owns the workspace's repository, until this orbit takes it over
(see [Read-only views and orbits in the web app](read-only.md#taking-over-the-repository)):
`Prompt · planner · busy`.

## Typing

The box starts a line high and grows a line at a time as its text wraps or holds pasted newlines,
up to 8 lines, then stays 8 lines high and scrolls, showing no scroll bar below that. It's measured
as the browser lays it out, its height set from its content's scroll height and capped at 8 lines
in CSS (`useFitHeight` in `web/src/ui/fitHeight.ts`); the box has no padding, so the cap holds 8 whole
lines whatever the browser's default padding, and refits when its width changes, as when
the window is resized or the side panel opens or closes; cleared, as an accepted prompt clears it,
it shrinks back to one line. Newlines can't be typed: `enter` sends, and `shift+enter` does nothing. An `enter` that confirms an input method's
conversion, as typing Japanese, Chinese or Korean does, only confirms it. Pasted text keeps its newlines, and is sent
with them.

## Sending

`enter` sends `SendMessage(agent=<role>, text)` through the desk, the text trimmed, with the files
attached as its `attachments` when there are some; a blank text with no files attached sends
nothing, and with files it sends `text: ""`. While the session viewed is read-only, `enter` asks whether to make it
the active session instead, sending nothing it holds (see
[Read-only views and orbits in the web app](read-only.md)). Whether it sends nothing, warns or sends is decided by `buildSubmission`
in `web/src/view/prompt.ts`, and `PromptControl` in `web/src/control/prompt-keys.ts` carries it
out.

- While the role is busy, `enter` sends nothing and warns `<role> is busy` by the prompt, naming
  the role answering in that lane, as the last accepted message to it says, or else the role
  itself; the text stays to send again once it's free.
- A refused prompt keeps its text and shows the refusal by the prompt; one sent while the link is
  down is refused with `Not connected` the same way.
- The box and its file chips clear once the prompt is accepted, and only if its text, trimmed, is
  still the text sent and its files are those sent, so text edited or files attached meanwhile
  stay (`acceptPrompt` in `web/src/state/prompt.ts`). Sending again clears the note.

An accepted prompt shows in the conversation as your prompt, once its `MessageSent` comes (see
[Your prompts](conversation.md#your-prompts)).

## Attaching files

Files reach the planner attached to a prompt (see [Uploads](../planning/uploads.md)). The paperclip
button opens the browser's file chooser, taking several files at once, and files dropped anywhere
on the composer are attached too; there's no key for it. Each file attached shows as a chip above
the text box, `name · size` (`spec.md · 12 KB`, sizes as `wordSize` in
`web/src/link/attachments.ts` words them), with a ✕ removing it.

Which files are attached is decided first, on their names and sizes alone, before any is read
(`choosePromptAttaching` in `web/src/state/app.ts`, over `chooseAttaching` in
`web/src/state/prompt.ts`): while the prompt talks to a role that takes no attachments, none is,
else each is checked, in turn, against the limits the control plane holds (see
[Attachments](../protocol/conversations.md#attachments)) with those already attached and those
taken before it in the same pick or drop (`checkAttaching`): a known extension, its kind's size,
at most 5 files and 40 MB in all. A file refused isn't attached, and the prompt's note says why,
naming the first refused (`spec.docx: not a text file, PDF or image`, `notes.md: over 5 MB`,
`6 files: at most 5 per message`); attaching clears the note otherwise. Only the files taken are
then read in the browser (`PromptControl.attachFiles` in `web/src/control/prompt-keys.ts`), so at
most a message's 40 MB is ever read, their content encoded in base64 and their media type taken
from the extension (`findMediaType` in `web/src/view/attachments.ts`). A file that can't be read is
left out, the others that read attached, and the note says `Can't read the files attached: …`
unless a refusal already holds it. The control plane checks the content again when the prompt is
sent, and its refusal shows in the note, the text and files staying.

Only the planner takes attachments: while the prompt talks to another role, the attach button is
disabled, titled with the reason the control plane's `check_role` gives (`refuseAttaching`), such as
`Architect can't take attachments; only the planner reads them.`, and files dropped on the
composer aren't read or attached, the note saying that reason.

A sent prompt shows its files as chips under its bubble (see
[Your prompts](conversation.md#your-prompts)).

## The banners

Over the composer, strips with an icon and words say what holds the session, in this order when
several apply (`listBanners` in `web/src/view/banners.ts`, `findBanners` in
`web/src/state/app.ts`, drawn by `web/src/ui/Banners.tsx`), each in the tone `BANNER_TONES` in
`web/src/view/banners.ts` gives it:

1. the link while it's retried, `Reconnecting to <url>…`, in amber, as a `status` (see
   [Connecting the web app](connection.md#reconnecting));
2. the storage halt, in red, with a Try again button doing what `enter` on the halt's modal does
   (see [Storage halts in the web app](storage-halt.md));
3. the read-only view, saying what the active session is doing, with a Make active button doing
   what `enter` on the prompt does there (see
   [Read-only views and orbits in the web app](read-only.md));
4. the usage pause, in amber (see [Pauses and waits](panels.md#pauses-and-waits)).

Before the control plane welcomes the app, and while no workspace is open, there's no composer,
and the banners sit at the foot of the centre column.
