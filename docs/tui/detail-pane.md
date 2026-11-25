---
type: concept
title: The detail pane
description: The pane under the conversation that shows a tool call's or request's full content, and copying it.
covers:
  - src/orbit/tui/detail.py
  - src/orbit/tui/view/detail.py
  - src/orbit/tui/view/detail_views.py
  - src/orbit/tui/view/diffs.py
  - src/orbit/tui/view/diff_numbers.py
---

# The detail pane

`enter` on a tool call or a request to orbit, with the conversation activated, opens a detail pane
below the conversation and its working row, taking 40% of the conversation's height and titled with
the entry's line and a hint (`Detail · Read src/x.py · y copy`). It shows a header in the form that
suits the call's tool, a rule, then the output or orbit's reply.

## What it shows

- Read: the file's path (with `offset` and `limit` if given), then its lines highlighted for the
  file's type, with their line numbers; a file type it doesn't know stays plain.
- Bash: `$ ` and the whole command, then the output in its own colours.
- Grep and Glob: the pattern (and `in` the path, if given), then the matches as plain lines.
- Edit, MultiEdit and Write: the file's path, a rule, then the change as a diff: removed lines `-`
  in red, added lines `+` in green and unchanged ones dim, after a space. A MultiEdit shows each
  edit's diff, a dim `⋯` between them, and a Write shows all its content as added. A change with no
  lines, such as a Write of an empty file or a MultiEdit without edits, shows a dim `no lines
  changed` instead. Line numbers are best effort, right-aligned in a dim column before the lines: a
  Write's count from 1, and an edit's unchanged and added lines are numbered where its new text
  fits, in just one place, in the snippet of the file its result shows (its first line may end a
  line of the file and its last start one, or a single line sit inside one); removed lines, edits
  it can't place and failed calls have none. Then the output, dim, or red if the call failed.
- Every other tool: the arguments as highlighted JSON, then the output, indented and highlighted
  too if it's a JSON object or array.
- A request to orbit: the arguments as highlighted JSON, then `orbit: ` and the reply, red if it's
  an error.

A call whose arguments don't fit its tool's view shows them as JSON instead. A call still running
shows a dim `waiting for output…` until its result arrives, and the pane updates in place. Output,
or an edit's diff, of more than 200 lines shows its first 100, a dim `… N lines omitted · y copies
all …`, and its last 100, cut before it's highlighted.

## Moving in it

While the pane is open it follows the cursor as `j`/`k` move, showing a dim `No details for this
entry` on other entries. The first `esc` closes it, staying in the list; the next leaves the list
as usual. Switching tabs closes it, and it stays closed when you come back; leaving the list any
other way than `tab` to the pane, such as activating the prompt, closes it too.

`J`/`K` scroll the open pane a line at a time from the conversation's list. To scroll it on its
own, `tab` from the list activates the pane, where `j`/`k` scroll it; `esc` leaves it selected and
still open, still following the conversation's held entry. While it's open, the pane is a window of
its own, between the conversation and the prompt: `j` from the conversation selects it, `enter`
activates it again, `k` goes back to the conversation, `j` on to the prompt and `l` to the task
list; the prompt's `k` still goes to the conversation. `esc` with the pane selected closes it.
Whenever the pane closes, the conversation is selected again. The pane starts at the top for each
entry it shows, and keeps its place as the same entry updates, such as when a running call
finishes. When the conversation is less than 20 rows high, the open pane covers all of it, the
entries and working row hidden, until it closes or the terminal grows; `j`/`k` still move between
entries underneath.

## Copying

`y`, from the conversation's list or the activated pane while the pane is open, copies the whole of
its call to the clipboard: all of the output or orbit's reply, lines omitted from the pane
included, or the arguments as JSON while the call still runs or when it has no output; for an Edit,
MultiEdit or Write, the whole diff instead, unless it has no lines; a toast says `Copied N lines`.
On an entry without details it does nothing. Copying uses the terminal's clipboard escape (OSC 52),
which most terminals support; inside tmux it needs `set -g set-clipboard on`.
