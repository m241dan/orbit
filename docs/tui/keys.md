---
type: concept
title: Keys
description: Every key the TUI answers to, window by window, and the keys of its pickers.
covers:
  - src/orbit/tui/app.py
  - src/orbit/tui/footer.py
  - src/orbit/tui/view/navigation.py
  - src/orbit/tui/view/settings.py
  - src/orbit/tui/view/triggers.py
  - src/orbit/tui/view/windows.py
---

# Keys

The keys the app answers to:

| Key | Action |
|---|---|
| `h` `j` `k` `l` | Move between windows (the selected one is highlighted); while the conversation's detail pane is open, `j` from the conversation selects the pane, and from the pane `k` goes back, `j` to the prompt and `l` to the task list |
| `i` | Jump to the prompt, which talks to the conversational role whose tab is shown, or the planner on any other tab, and start typing (vim-style insert mode): long text wraps and the box grows up to 8 lines, then scrolls; `enter` sends, pasted text keeps its newlines, `@path` attaches a file on this machine for the planner, `tab` after an `@` completes its path, `esc` stops typing (see [The prompt](prompt.md)) |
| `enter` | On the conversation: activate it (`j`/`k` move between entries, `k` on the first loading earlier ones, `enter` collapses or expands the one marked `▌` in the left gutter, or opens the detail pane on a tool call or request, `J`/`K` scroll the open detail pane, `y` copies its call's whole output, `tab` activates it, `esc` closes the detail pane if it's open, else leaves and holds the marked entry); again, resume at the held entry |
| `enter` | On the conversation's detail pane: activate it (`j`/`k` scroll it, `y` copies its call's whole output, `esc` leaves with the pane still open) |
| `enter` | On the task list: activate and hold it (`j`/`k` move, `enter` edits a task or adds one on `+ new task`, `a` accepts a draft, `x` removes a task, `f` shows why a task failed or stopped, `L` narrows it to each lane its tasks run in, in turn, then shows them all again, `esc` leaves, the list still held) |
| `enter` | On the agents pane: activate it (`j`/`k` move, `c` cancels the highlighted agent's work, `esc` leaves) |
| `enter` | On the prompt, while viewing a session read-only: ask whether to make it the active session (see [Read-only views](../sessions/read-only-views.md)) |
| `t` | Hide agents' dim messages, still thinking out loud, in every tab; again, show them (works with the conversation activated too) |
| `ctrl+b` | Hide the sidebar so the conversation takes the full width (`h`/`j`/`k`/`l` skip its windows meanwhile); again, show it as it was (not while typing) |
| `tab` / `shift+tab` | Show the next tab, or the previous one (see [The conversation's tabs](../tasks/tabs.md)); not while typing (where, after an `@`, it completes the path), with a window activated or with a picker open |
| `ctrl+t` | Jump to the **planner** tab; again, to each other conversational role's tab in turn, and from the last, back to the tab you were on (with the built-in roles alone, the planner tab, the experimenter's, and back) |
| `ctrl+r` | Run the tasks that haven't completed yet (without task checks, their work lands unverified; see [Verification steps](../verification/steps.md)) |
| `ctrl+g` | Ask for a super review of the whole codebase now (works while tasks run; hidden while the `style-reviewer`, `drift-reviewer` and `scaling-reviewer` are all disabled) |
| `ctrl+d` | Ask for a knowledge review of the docs bundle now (works while tasks run; hidden while the `knowledge-review` trigger or the `knowledge-reviewer` is disabled; not while typing, where it deletes the character after the cursor; see [Knowledge reviews](../reviews/knowledge-reviews.md)) |
| `ctrl+u` | Ask for a knowledge sweep of every concept and plan now (works while tasks run; hidden while the `knowledge-sweep` trigger or the `knowledge-reviewer` is disabled; not while typing, where it deletes to the start of the line; see [Knowledge sweeps](../reviews/knowledge-sweeps.md)) |
| `ctrl+a` | Ask for the project overview to be updated now, queuing an `overview-writer` task (works while tasks run; hidden while the `overview` trigger or the `overview-writer` is disabled; not while typing, where it moves to the start of the line; see [The project overview](../tasks/project-overview.md)) |
| `ctrl+f` | Release the merge hold by hand, though the sets holding it haven't passed: after you confirm (`y` to release, `n`/`esc` to cancel), the work waiting lands (see [Merge holds](../verification/merge-holds.md); shown only while merges are held) |
| `ctrl+o` | Pick the model of the conversational role whose tab is shown, or the planner's on any other tab (default, then its runtime's aliases: fable, opus, sonnet, haiku and those your `config.toml` adds, each with the id it resolves to muted beside it when that's another; see [Models and their aliases](../configuration/models.md); new tasks opened there default to it too) |
| `ctrl+l` | Pick the workspace level new tasks start with in the task editor (none, read, write, shell; see [Workspace levels and web access](../runtimes/workspace-levels.md)), keeping their web access, kept with the conversational role whose tab is shown, or the planner's on any other tab |
| `ctrl+y` | Pick the effort of the conversational role whose tab is shown, or the planner's on any other tab (unset, low, medium, high, xhigh, max; it's that role's own, so new tasks still start with effort unset); not while typing, where it's the prompt's redo |
| `ctrl+e` | Pick the planner's depth, on any tab (default, naming the depth it gives, then technical, behaviour, product, auto; see [How deep the planner asks](../planning/depth.md)); not while typing, where it moves to the end of the line |
| `ctrl+p` | Session picker: view or switch to a saved session, or start a new one (see [The session picker](../sessions/session-picker.md)) |
| `ctrl+w` | Workspace picker, connected to an `orbit serve`: move to another workspace it serves, add one or remove one (see [The workspace picker](../workspaces/workspace-picker.md)); not while typing |
| `ctrl+k` | Reports: the workspace's saved reports, newest first; `enter` shows one, `y` copies it there, `x` deletes the highlighted one after you confirm (see [Reports](../planning/reports.md)) |
| `u` | On a conversational role's tab: the usage breakdown by role, each role's own spend and what it caused each consultant to spend (`esc` closes; see [What tasks spend](../tasks/spending.md)) |
| `esc` | Stop typing, close the conversation's detail pane, leave a list or close a picker; with the conversation selected and nothing active, let go of its held entry, closing the detail pane, and follow the latest output again; with the detail pane selected, close it; with the Task list selected and nothing active, let go of the held list and follow the active task again |
| `ctrl+s` | Stop the task run (on any tab) |
| `ctrl+x` | Stop the turn of the conversational role whose tab is shown, or the planner's on any other tab, leaving the task run going |
| `ctrl+n` | Reset the conversational role whose tab is shown, or the planner on any other tab: after you confirm (`y` to go ahead, `n`/`esc` to cancel), end its conversation so the next prompt starts a fresh one, the planner's with its role read again from `.orbit/config.toml` and your `config.toml` (see [Resetting the planner](../planning/resetting.md)) |
| `enter` / `esc` | On a storage halt: try again, or close it; `j`/`k` (or the arrow keys) scroll a long explanation (see [Storage failures](../storage/storage-failures.md)) |
| `ctrl+c` | Quit |

In a picker, `j`/`k` (or the arrow keys) move and `enter` chooses. In the list of sessions, `r`
renames the highlighted session and `x` deletes it (see [The session picker](../sessions/session-picker.md)); in the list of
workspaces, `x` removes the highlighted workspace (see [The workspace picker](../workspaces/workspace-picker.md)); in the list of
reports, `x` deletes the highlighted report (see [Reports](../planning/reports.md)).
