---
type: concept
title: The web app's conversation
description: The web app's one timeline of the session viewed, from each Snapshot's transcript and live events, how each entry looks, thinking and final answers, your prompts, following the latest output, and where it differs from the TUI.
covers:
  - web/src/state/conversation.ts
  - web/src/view/transcript.ts
  - web/src/view/rules.ts
  - web/src/view/progress.ts
  - web/src/view/toolCalls.ts
  - web/src/view/following.ts
  - web/src/ui/Conversation.tsx
  - web/src/ui/EntryView.tsx
  - web/src/ui/Markdown.tsx
---

# The web app's conversation

Below the conversation window's title (see [The web app's pickers](pickers.md)), the web app shows
the session it views as one timeline, the TUI's All view (see
[The conversation](../tui/conversation.md)); its tabs come later. Each `Snapshot` replaces it with
the session's `transcript`, shown as it was when it happened, and the live events of the session
viewed, on the workspace the app is on, add to it; events of any other session or workspace are
ignored. The rules are the TUI's `ConversationFeed`'s, ported to `web/src/state/conversation.ts`,
which keeps the entries by id, and to the presentation rules in `web/src/view/`.

## What it shows

- Your prompts (`MessageSent`), and agents' and the planner's messages. Reasoning isn't shown.
- Task headers (`Task 3: Add login`, numbered as the task list numbers tasks), verification results
  (`🔍 Verifying: Lint…`, `✅ Verification passed: Lint`, `❌ Verification failed: Lint`,
  `⏩ Verification skipped: …`) and merges (`⇢ Merged into the base branch.`, `⚠ Not merged …`).
  The tasks and steps they name are the Snapshot's, then the live `TasksChanged`, `TaskChanged`
  and `VerificationChanged`.
- Agents starting (`▶ agent-3 (coder) started`) and giving up, their progress notes, orbit's
  replies to requests not shown, notices (`📌 …`), the startup check's result, events lost when
  storage failed, and errors (`ErrorOccurred`), labelled with their agent.
- Consultations: `→ Asked architect: …`, with its place in line while it waits, then the reply's
  first three lines, or why it was interrupted.
- The rule ending each turn (`agent-3 done · 1m12s · ↑1.2k ↓30`) and each agent's run, and where
  a conversation was reset (`planner reset`).
- Tool calls and requests to orbit, for now one plain line each naming the tool (`agent-3: Read`,
  `agent-3 → orbit complete_task`); a call's output shows only when its start wasn't shown.

## How entries look

Entries are coloured by kind as the TUI's dark theme colours them: your prompts on a faint band,
agents' messages in the foreground colour, tool calls muted, verification and notices in the
warning colour, agents' activity and requests in the accent colour, errors in the error colour,
and task headers bold in the accent colour.

Agents' messages and your prompts render as markdown: headings left-aligned and bold, an h1 also
underlined, highlighted code, tables and lists. Raw HTML shows as the text it is, and a link whose
URL is unsafe, such as a `javascript:` one, shows as its text alone. Malformed markdown and empty
messages render without error, and wide tables and long code lines scroll inside their entry.

An agent's label (such as `agent-3`) is a muted row above its message, shown only when the speaker
changes from the entry before it. The planner's messages are never headed.

## Thinking and final answers

Agents' messages show dim while their turn runs. When the turn ends, however it ends, even by the
agent being stopped or crashing, the messages after its last tool call, its final answer,
brighten; a turn that ends on a tool call brightens nothing.

## Your prompts

Each of your prompts starts with `❯`. One of more than 15 lines starts collapsed, as
`❯ ▸ first line (+N lines)`, and expands on a click; an expanded prompt of several lines is marked
`▾`, which collapses it on a click.

## Following the latest output

The timeline scrolls to the bottom as entries arrive, unless you've scrolled up; scrolling back to
the bottom follows again.

## Where it differs from the TUI

- Links are real links, opening in a new tab, rather than `text (url)`.
- You move through the conversation by scrolling with the mouse; moving between entries with keys,
  collapsing with them, hiding thinking and the detail pane come later.
- A rule's time is its turn's usage's; a turn without usage, and an agent's exit without a turn's
  rule to redraw, show none.
- An agent in a trigger's tab is labelled by its id rather than its numbered role.
- Refused commands show where the app shows them now, under the picker's list, rather than in the
  conversation.
