---
type: concept
title: The web app's prompt
description: The prompt box at the bottom of the web app, whom it talks to, its title and placeholder, how it wraps, grows and takes pasted newlines, sending with enter, the busy warning, and what happens to text that's refused or sent while disconnected.
covers:
  - web/src/control/prompt-keys.ts
  - web/src/state/prompt.ts
  - web/src/view/prompt.ts
  - web/src/ui/Prompt.tsx
---

# The web app's prompt

The prompt box sits at the bottom of the page, under the conversation and its detail pane, while
the app views a session, and works as the TUI's does (see [The prompt](../tui/prompt.md)). `i`
selects it and focuses it to type, and `esc` stops typing; clicking it selects it too. It's a
window of its own, outlined while it's selected (see
[Moving between windows](keys.md#moving-between-windows)).

## Whom it talks to

It talks to the conversational role whose [tab](tabs.md) is shown, and to the planner on any other
tab (`findSeat` in `web/src/view/prompt.ts`). Its placeholder names the role by its label
(`Press i to talk to Planner, esc to stop typing`), and its title by name, `Prompt · <role>`,
marked `busy` while that role's lane is busy, from the Snapshot's busy lanes and `BusyChanged`, and
`read-only` while another orbit owns the workspace's repository, until this orbit takes it over
(see [Read-only views and orbits in the web app](read-only.md#taking-over-the-repository)):
`Prompt · planner · busy`.

## Typing

The box wraps long text and grows a line at a time up to 8 lines, then scrolls. Newlines can't be
typed: `enter` sends, and `shift+enter` does nothing. An `enter` that confirms an input method's
conversion, as typing Japanese, Chinese or Korean does, only confirms it. Pasted text keeps its newlines, and is sent
with them.

## Sending

`enter` sends `SendMessage(agent=<role>, text)` through the desk, the text trimmed; an empty or
blank text sends nothing. While the session viewed is read-only, `enter` asks whether to make it
the active session instead, sending nothing it holds, and its footer entry says `Make active` (see
[Read-only views and orbits in the web app](read-only.md)). Whether it sends nothing, warns or sends is decided by `buildSubmission`
in `web/src/view/prompt.ts`, and `PromptControl` in `web/src/control/prompt-keys.ts` carries it
out.

- While the role is busy, `enter` sends nothing and warns `<role> is busy` by the prompt, naming
  the role answering in that lane, as the last accepted message to it says, or else the role
  itself; the text stays to send again once it's free.
- A refused prompt keeps its text and shows the refusal by the prompt; one sent while the link is
  down is refused with `Not connected` the same way.
- The box clears once the prompt is accepted, and only if its text, trimmed, is still the text
  sent, so text edited meanwhile stays (`acceptPrompt` in `web/src/state/prompt.ts`). Sending
  again clears the note.

An accepted prompt shows in the conversation as your prompt, once its `MessageSent` comes (see
[Your prompts](conversation.md#your-prompts)).

Under the box, the settings line shows the settings of the role it talks to, each part opening its
picker (see [The web app's settings](settings.md)).

## Where it differs from the TUI

- While the session viewed is read-only, the placeholder says `This session is read-only: enter
  to make it the active session`, where the TUI's names the role.
- The prompt doesn't mark its role busy from the moment it sends, only once the control plane says
  so.
