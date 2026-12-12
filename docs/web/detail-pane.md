---
type: concept
title: The web app's detail pane
description: The web app's inspector, filling the right panel's column, or a drawer on a narrow window, that shows a tool call's or request's full content, highlighted, in a command's colours, or as a numbered diff, scrolling it, moving between it and the conversation, and copying its call through the browser's clipboard.
covers:
  - web/src/view/detail.ts
  - web/src/view/ansi.ts
  - web/src/view/highlight.ts
  - web/src/view/diffNumbers.ts
  - web/src/control/detail-keys.ts
  - web/src/link/clipboard.ts
  - web/src/ui/Inspector.tsx
  - web/src/control/scroller.ts
---

# The web app's detail pane

The web app's conversation (see [The web app's conversation](conversation.md)) opens a detail pane
as the TUI's does (see [The detail pane](../tui/detail-pane.md)): `enter` on a marked tool call or
request to orbit, with the conversation active, or a click on one, opens it. It's an inspector
that fills the right panel's column in place of its cards, the task list and the rest, until it
closes, when the panel shows what it showed again. It shows even while `ctrl+b` hides the sidebar,
and closing it then leaves the panel hidden. Below 1100px wide it opens as the panel's drawer over
the conversation (see [The web app's shell](shell.md)). Its region is named `Detail · ` and the
entry's line (`Detail · Read src/x.py`).

Its head, as the panel's head, shows the call's tool as a role tag, then the rest of the entry's
line as its title (`src/x.py`; `readDetailHead` in `web/src/view/detail.ts`), a Copy button, with its
key `y`, that copies as `y` does (see [Copying](#copying)), and a close button, titled `Close
(esc)`, that closes it as `esc` does. Under the head, its body shows who made the call: the
agent's role avatar, its id and, while it runs, its task as the agents pane names it (`task 8`,
`planning`; `findMaker`, `wordDetailMaker` and `findAgentTask`), and for an edit, the lines it adds and removes
(`+14 −2`) on the right. Then an edit's diff, and a header in the form that suits the call's
tool, a rule, then the output or orbit's reply.

## What it shows

What it shows is ported from the TUI's `detail` and `detail_views` to `web/src/view/detail.ts`, as
rows of text whose pieces each have a tone, which `web/src/ui/Inspector.tsx` draws:

- Read: the file's path, bold, with `offset` and `limit` dim if given, then its lines after their
  line numbers in a dim column, highlighted for the file's type: the language its extension names
  among those highlight.js's common set knows, through lowlight (`web/src/view/highlight.ts`), one highlighted
  line for each numbered one, a blank last line included. A file of a type it doesn't know, or without an extension, stays plain.
- Bash: `$ ` and the whole command, then the output in its own colours: its SGR escapes are read
  into runs (`parseAnsi` in `web/src/view/ansi.ts`), each drawn in its foreground and background,
  of the 16 colours, the 256 or truecolour, and bold, dim, italic or underlined, until a reset.
  Every other escape, such as a cursor move, a title or a link, is left out, and a malformed or
  cut-off one is dropped.
- Grep and Glob: the pattern (and `in` the path, if given), then the matches.
- Edit, MultiEdit and Write: the change as a diff (`readDetailDiff`), built as the TUI's `diffs`
  builds it (`fileDiff` in `web/src/view/diffs.ts`), in a box headed by the file's path: each line
  after its number and its marker, removed lines `−` on red, added lines `+` on green and unchanged
  ones plain. A MultiEdit shows each edit's diff, a `⋯` line between them, a Write all its content
  as added, and a change with no lines a `no lines changed` line. Each edit whose line numbers
  are found (below) opens with a unified diff's hunk header, `@@ -23,2 +23,3 @@`: where its old
  and new sides start and how many lines each has, unchanged lines included, a side with none
  starting at the line before (a Write's `@@ -0,0 +1,N @@`). A MultiEdit of more than one edit
  heads each edit with its new side alone, `@@ +40,1 @@`, since the snippet shows the file after
  every edit and the others may have moved where its old side starts, as they may its removed
  lines' numbers. A MultiEdit's edit with a header
  needs no `⋯` line before it; one it can't place keeps it. `y` still copies the diff without
  its headers. Line numbers are found as the
  TUI's `diff_numbers` finds them (`web/src/view/diffNumbers.ts`): a Write's from 1, an edit's
  where its new text fits, in just one place, in the snippet of the file its result shows. Unlike
  the TUI's, removed lines are numbered too, by their place in the old file, and the others by
  theirs in the new; a MultiEdit of more than one edit leaves every edit's removed lines
  unnumbered, since its edits may lie anywhere in the file and any of them may have moved the
  lines another removed; edits it can't place and failed calls have none. A call that passed
  shows nothing under its diff, since its result only repeats the edited file's numbered
  snippet; a failed call shows its output in red under it, and one with no result its output dim.
- Every other tool: the arguments as highlighted JSON, then the output, indented and highlighted if
  it's a JSON object or array, else plain.
- A request to orbit: the arguments as highlighted JSON, then `orbit: ` and the reply, red if it's
  an error.

A call whose arguments don't fit its tool's view shows them as JSON instead, and a call without
arguments begins with the rule. A call still running shows a dim `waiting for output…` until its
result arrives, and the pane follows it as it updates. Output, or an edit's diff, of more than 200
lines shows its first 100, a dim `… N lines omitted · y copies all …`, and its last 100, cut before
it's highlighted or coloured, each end on its own, as the TUI's is.

Highlighted code is plain data: lowlight's tree is flattened into pieces of text, each with the
highlight.js classes of the tokens it's in, which `Inspector` draws as spans styled by the
theme's `hljs-*` rules, and a command's runs as spans with their colours inline, never as HTML.

## Moving in it

The pane's state is the app's (`detail` in `web/src/state/app.ts`): closed, or open, active or not,
with the note copying left. It always shows the call of the entry the conversation's tab shown
marks, so it follows the mark as `j`/`k` move it, showing a dim `No details for this entry` on other
entries, and starts at the top for each call it shows, keeping its place as the same call updates. Its
head, diff and rows are built again only when its call changes (`OpenInspector` in
`web/src/app/App.tsx` memoises them on the call, and `Inspector` is a `React.memo`), so events
elsewhere while it's open don't rebuild a large edit's diff. Selected or active, its head turns the
accent colour, as it has no rows to show focus on.

- From the conversation, `J`/`K` scroll the open pane a line at a time, and `tab` selects and
  activates it, in place of showing the next tab; `j` selects it while the conversation isn't
  active.
- On the active pane, `j`/`k` scroll it, and `esc` leaves it, still selected and open, still
  following the conversation's mark.
- On the pane selected but not active, `enter` activates it again, `k` goes back to the
  conversation, `j` selects the [prompt](prompt.md), and `esc` closes it. `l` does nothing: the
  pane covers the [task list](task-list.md) and the rest of the sidebar, so `h`/`j`/`k`/`l` skip
  their windows while it's open, as they do while `ctrl+b` hides the sidebar. A click on the pane
  selects it.
- `esc` on the active conversation closes the open pane, staying active; `esc` on the conversation
  with nothing active lets go of its mark, which closes the pane too.
- Switching tabs closes it, and so does a new Snapshot. Whenever it closes while it's selected,
  the conversation is selected again; with another window selected, such as the prompt, that
  window stays selected.

`web/src/control/detail-keys.ts` binds these keys, ahead of the conversation's and the tabs', and
scrolls the pane through the `PaneScroller` port, declared in `web/src/control/scroller.ts`,
asking it for a line down or up. `bindScroller` in `web/src/ui/scrolling.ts` implements it over an
element, scrolling a line of the element's own height at a time, or 16px (`FALLBACK_LINE`) when
that height isn't known; the widget, `web/src/ui/Inspector.tsx`, binds it over the inspector's
body.

## Copying

`y`, from the conversation or the pane while the pane is open, copies the whole of its call, as the
TUI's does: all of the output or orbit's reply, a command's without its escapes, lines omitted from the pane included, or the
arguments as JSON while the call still runs or when it has no output; for an Edit, MultiEdit or
Write, the whole diff instead, unless it has no lines. On an entry without details it does nothing.

Copying goes through the browser's clipboard, `navigator.clipboard.writeText`
(`web/src/link/clipboard.ts`), rather than the terminal's OSC 52. Once the browser has written it,
the inspector's body says `Copied N lines` beside who made the call for two seconds; when the browser refuses, as it does on a
page served over plain HTTP from another host than `localhost`, or without permission, it says
`Couldn't copy: ` and the browser's error instead, for as long (`copiedNote` and `copyFailedNote`
in `web/src/view/detail.ts`). A page the browser offers no
clipboard at all, outside a secure context, is refused the same way, with `the browser offers no
clipboard on this page`.
