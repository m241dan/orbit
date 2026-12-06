---
type: concept
title: The web app's conversation
description: The web app's one timeline of the session viewed, from each Snapshot's transcript and live events, how each entry looks, tool calls and requests to orbit, the working row and turn rules, thinking and final answers, your prompts, following the latest output, and where it differs from the TUI.
covers:
  - web/src/state/conversation.ts
  - web/src/view/transcript.ts
  - web/src/view/rules.ts
  - web/src/view/progress.ts
  - web/src/view/toolCalls.ts
  - web/src/view/diffs.ts
  - web/src/view/turns.ts
  - web/src/view/working.ts
  - web/src/view/following.ts
  - web/src/view/markdown.ts
  - web/src/ui/Conversation.tsx
  - web/src/ui/EntryView.tsx
  - web/src/ui/Markdown.tsx
  - web/src/ui/Spinner.tsx
  - web/src/ui/WorkingRow.tsx
---

# The web app's conversation

Below the conversation window's title (see [The web app's pickers](pickers.md)), the web app shows
the session it views as one timeline, as the TUI's does (see
[The conversation](../tui/conversation.md)), narrowed by the tabs above it (see
[The web app's conversation tabs](tabs.md)). Each `Snapshot` replaces it with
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
- Tool calls and requests to orbit, one line each (see below).

## How entries look

Entries are coloured by kind as the TUI's dark theme colours them: your prompts on a faint band,
agents' messages in the foreground colour, tool calls muted, verification and notices in the
warning colour, agents' activity and requests in the accent colour, errors in the error colour,
and task headers bold in the accent colour.

Agents' messages and your prompts render as markdown: headings left-aligned and bold, an h1 also
underlined, highlighted code, tables and lists. Raw HTML shows as the text it is, and a link whose
URL is unsafe, such as a `javascript:` one, shows as its text alone. An image shows as its alt
text and is never loaded, so a message can't make the browser fetch a URL that carries data away;
the relay's `Content-Security-Policy` also lets the page load images only from itself. Malformed markdown and empty
messages render without error, and wide tables and long code lines scroll inside their entry.

An agent's label (such as `agent-3`, or `bugs-reviewer 2` for an agent in a trigger's tab) is a
muted row above its message, shown only when the speaker changes from the entry before it in the
tab shown. The planner's messages are never headed.

## Tool calls and requests to orbit

A tool call and its result are one entry, as the TUI's (see
[Tool calls and requests to orbit](../tui/tool-calls.md)), matched by the call's id and updated in
place. While it runs, a spinner turns in front of the tool and its main argument
(`◜ Read src/x.py`, after `agent-3: ` for an agent's call); the spinner is animated by CSS, so
nothing redraws the entry. Once the call finishes, it says what it did, ticked `✓` or, in the error
colour, crossed `✗`: a read's lines (`→ Read src/x.py ✓ 12 lines`), an edit's lines added and
removed leaving out unchanged ones (`✓ +3 −1`, summed over a MultiEdit, counted as the TUI's
`difflib` diff counts them, in `web/src/view/diffs.ts`), a write's lines (`✓ +40`), a command's `✓`
or exit code (`✗ exit 1`), a search's matches (`✓ 4 matches`, `✓ 1 match`, `✓ 0 matches`), and
otherwise the output's lines. A call still running when its turn ends, or its agent exits, shows
`⊘ no result`. Output whose call isn't shown is an entry of its own.

An agent's request to orbit and orbit's reply are one line too: `◜ agent-3 → orbit complete_task Add
a flag` while the agent waits, then the reply's first line, clipped to 60 characters, ticked or, in
the error colour, crossed. A request still waiting when its agent exits shows `⊘ no reply`, muted. A
reply to no request shown gets an entry of its own (`orbit → agent-3: …`).

A Snapshot's transcript shows the calls and requests still open as running, while their agents are
among those it lists running; the calls of agents that aren't show `⊘ no result` or `⊘ no reply`.

## The working row and turn rules

Below the timeline, a muted working row shows what runs right now, as the TUI's (see
[The working row and turn rules](../tui/turn-endings.md)): a line for each agent whose turn has
started and not yet ended, oldest turn first, such as `◜ agent-3 · Bash uv run pytest 0:12 · 3:40`,
naming the planner `planner`, its latest call still running (`(+2 running)` when others run
alongside it), how long that call has run and how long the turn has; an agent between calls shows
just its turn's time. It shows at most three lines, then `+N more`, and takes no room while nothing
runs. The row isn't tracked apart: `workingIn` in `web/src/state/conversation.ts` derives it from
the conversation's running turns and tool calls, each holding when it started, so it can't drift
from the timeline, and requests to orbit stay out of it. A Snapshot runs the agents it lists, the
planner's only while the planner's lane is busy: at the end of its transcript, those agents' open
turns and calls keep running, so a call still open shows in the row as in the timeline, and an
agent with no open turn there runs one timed from the Snapshot, which gives way to its next turn.
An agent runs one turn at a time: as in the TUI, its turn starting ends any other it left open, since
a cancelled or failed turn sends no `TurnFinished`, and ends its open tool calls as unfinished,
leaving its requests to orbit and other agents' calls running. Its clocks move each second; the app times turns and calls by when their events arrive.

Every turn ends with a rule (`agent-3 done · 1m12s · ↑1.2k ↓30`), its time the usage's, else how
long since its `TurnStarted` arrived; an agent's run ends in one rule, as the TUI's, a rule an exit
draws of its own timed from the agent's last turn's start, or its own.

## Thinking and final answers

Agents' messages show dim while their turn runs. When the turn ends, however it ends, even by the
agent being stopped or crashing, the messages after its last tool call, its final answer,
brighten; a turn that ends on a tool call brightens nothing.

`t` hides the dim messages in every tab, and again shows them; while they're hidden, a message
that brightens at its turn's end appears.

## The title

The conversation window's title names the tab shown, unless it's All, then `thinking hidden`
while thinking is hidden, and ends with the session's name, cut to 30 characters:
`Conversation · coder · thinking hidden — auth rework`, then `· read-only` while the session is
viewed read-only.

## Your prompts

Each of your prompts starts with `❯`. One of more than 15 lines starts collapsed, as
`❯ ▸ first line (+N lines)`, and expands on a click; an expanded prompt of several lines is marked
`▾`, which collapses it on a click.

## Following the latest output

The timeline scrolls to the bottom as entries arrive, unless you've scrolled up; scrolling back to
the bottom follows again. It also scrolls to the bottom when the working row below it gains or
loses a line (`workingLineCount` in `web/src/view/working.ts`), which makes the timeline shorter or
taller without a new entry, so the newest entry stays in view; the row's clocks ticking don't
scroll it.

Each `Snapshot` starts the timeline afresh, as the TUI rebuilds its log: the conversation counts
the Snapshots that replaced it (its `generation`), and the window is keyed by that count, so a new
Snapshot follows the latest output again and shows its long prompts collapsed, whatever was
scrolled or expanded before. Live events keep both.

A live event re-renders only the entries it changed: entries keep their identity as the
conversation grows, and an entry is drawn again, its markdown parsed and highlighted again, only
when it is replaced, as when its turn ends and it brightens, or its label row changes.

## Where it differs from the TUI

- Links are real links, opening in a new tab, rather than `text (url)`.
- You move through the conversation by scrolling with the mouse; moving between entries with keys,
  collapsing with them, and the detail pane come later.
- The working row's latest call is cut to fit with an ellipsis by the browser, rather than clipped
  to a count of terminal cells, and the row shows every running agent, whichever tab is shown.
- Tool call lines can't be opened in a detail pane yet.
- Refused commands show where the app shows them now, under the picker's list, rather than in the
  conversation.
