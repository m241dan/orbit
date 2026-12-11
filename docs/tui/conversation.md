---
type: concept
title: The conversation
description: The conversation window's one timeline, how its entries render, thinking and final answers, and moving through it.
covers:
  - src/orbit/tui/transcript.py
  - src/orbit/tui/transcript_log.py
  - src/orbit/tui/entries.py
  - src/orbit/tui/view/conversation.py
  - src/orbit/tui/view/log.py
  - src/orbit/tui/view/transcript.py
  - src/orbit/tui/view/feed.py
---

# The conversation

The conversation window is one timeline per tab, with three levels of prominence: final answers
bright, thinking dim and filterable, and tool calls one line each (see [Tool calls](tool-calls.md)),
plus [a detail pane](detail-pane.md) for a call's full content. Separate windows for tool output,
thinking out loud and final answers were rejected: they lose causality (a turn reads "I'll check X
→ Read X → so change Y → Edit Y", and split across windows the reasoning no longer sits next to the
calls it explains), they cost screen space, multiplied by tabs, and the final answer is only known
when the turn ends, so nothing could go in its window until then. Which tab shows what is in
[The conversation's tabs](../tasks/tabs.md).

## Markdown

Assistant messages, the planner's and every agent's, and your own prompts render as markdown:
headings, emphasis, lists, tables, highlighted code and links shown as `text (url)`. Headings are
left-aligned and bold, an h1 also underlined, never centred or boxed, and code blocks are
highlighted with Rich's default theme, background included. Tool output, orbit's replies, notices
and task headers stay plain; task headers (`Task 128: …`, by the task's id) stay bold in the accent colour. Malformed
markdown, empty messages, wide tables and long code lines render without error and stay within the
gutter.

An agent's label (such as `agent-3`) is a muted row above its message, shown only when the speaker
changes from the previous entry in that tab's log. The planner's messages are never headed.

## Thinking and final answers

Assistant messages show dim while the agent works, as it thinks out loud between tool calls; when
its turn ends, however it ends, even by the agent being stopped or crashing, its final answer (the
messages after its last tool call) brightens, under All and its tab. A turn that ends on a tool call
brightens nothing.

Press `t` (with nothing being typed) to hide agents' dim messages, so only final answers, tool calls
and everything else show, in every tab at once, tabs opened later included; the window's title reads
`Conversation · thinking hidden` while they're hidden, and `t` again shows them. A message that
brightens at the end of its turn appears. If the marked entry is hidden, the mark moves to the
nearest entry still shown, the one before it first. Agents' label rows follow the entries shown,
and the setting isn't kept across restarts.

## Your prompts

Your own prompts stand out: each starts with `❯`, its following rows indented beneath it, on a faint
band across the conversation's width, at normal weight, and renders as markdown too. A prompt of
more than 15 lines starts collapsed (`❯ ▸ first line (+N lines)`), and an expanded one of several
lines is marked `❯ ▾`.

A prompt that carried files shows a `📎 spec.md · 12 KB` line under it for each, the file's name
and size, as its `MessageSent` names them, when sent and replayed alike; a message of files alone
shows just those lines. See [The prompt](prompt.md) for attaching them.

## Collapsing and moving through it

An entry of more than one line can be collapsed to its first line, plain, and a count of the rest
(`(+N lines)`), marked `▸` (`▾` when expanded); the marker hangs on the first row, and the rows
after it are indented. A one-line entry has no marker. Tool calls and requests to orbit can't be
expanded; `enter` on one opens its details instead.

Press `enter` on the conversation to move between entries with `j`/`k`, `enter` again to collapse
or expand the one marked `▌` in the left gutter, and `esc` to leave. Leaving holds the marked entry:
the mark stays, the conversation stops following new output, and `enter` picks up there again.
`esc` again with the Conversation window selected lets go, closing the detail pane if it's open, and
the conversation follows the latest output again. Each tab holds its own spot, kept while you switch
tabs. `k` on the first entry pages back through the session's history (see
[The conversation a session keeps](../sessions/event-log.md)): "Loading earlier messages…" shows at
the top while orbit reads the events before it, and they appear above, the mark staying on its
entry. When the event log can't be read, orbit refuses the page with the reason, and `k` asks
again.

## The title

The window's title names the tab shown unless it's All, marks hidden thinking, and ends with the
open session's name, cut to 30 characters (`Conversation · coder · thinking hidden — auth rework`),
following renames and switches.
