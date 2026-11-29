---
type: concept
title: The workspace picker
description: Picking, adding and removing the workspaces an orbit serve serves, from the picker a connected chat starts with, which lists the batches too.
covers:
  - src/orbit/tui/workspaces.py
  - src/orbit/tui/view/workspaces.py
  - src/orbit/tui/view/workspace_picker.py
  - src/orbit/tui/view/workspace_list.py
---

# The workspace picker

Connected to an `orbit serve` (see
[Running orbit serve](../serving/orbit-serve.md)), a chat starts with the
workspace picker, as one server serves many workspaces; `ctrl+w` opens it again later. A chat
running its own control plane works on its repository alone, so it has no workspace picker and
opens on that repository.

## What it lists

- `Add <path>` first, when the repository the chat runs in isn't among the workspaces served:
  `enter` adds it, then goes on as for a workspace served. Only a server on this machine is
  offered it: one the chat found running here, or one it joins by a URL whose host is loopback
  (`127.0.0.1`, `::1`, `localhost`). A path here means nothing to a server on another host, so
  joined by any other URL, with `--connect` or `--remote`, the picker neither offers it nor
  highlights the workspace at it.
- The workspaces served, each with its label, its path, its active session's name and whether
  that one is `running` or `idle`, the agents running in it by role (`2 coders · 1 reviewer`,
  nothing while none runs), where its active session waits in line for a coder (`waiting: 2nd`,
  `waiting: next`; see [Taking turns](../tasks/taking-turns.md)), and `read-only` while
  another orbit owns its repository. The picker watches the server's control-plane stream while
  it's open, so the agents stay current, and stops when it closes. The workspace of the
  repository the chat runs in, on a server on this machine, is highlighted, else the first.
- A row for each clone under way, `Cloning <name>… 42%` (or git's phase while it gives no
  percentage), until the clone is served and listed in its place. It goes if the clone fails, or
  the server refuses or fails to serve it, and every clone's row goes once a lost link to the
  server is back, as clones under way stop with the server.
- A row for each batch the server keeps, `Batch bug-sweep · running · 37/100 done · 4 running ·
  2 stuck`; `enter` opens its batch view (see [The batch view](../batches/batch-view.md)). While a
  batch exists, its repositories' workspaces and its hub's are left out of the list above, and
  deleting the batch brings them back.
- `Start a batch from a file…`: `enter` asks for a batch file's path on this machine and starts
  the batch it describes (see [The batch view](../batches/batch-view.md)).
- `Add a path or URL…`: `enter` opens [the explorer](explorer.md).

## Picking and removing

`enter` on a workspace opens its session picker, `Resume <name>` first (see
[The session picker](../sessions/session-picker.md)), and picking a session there moves the chat
to that workspace.

`x` on a batch's row does nothing. On a workspace, it asks whether to stop serving it: `Keep its sessions` (preselected) keeps
them for when it's added again, `Delete its sessions too` purges its records (see
[Purging](../serving/purging.md)) and, for a clone the server
made, names its directory, which goes too, and `Cancel` or `esc` removes nothing. It's refused,
saying why under the list, while the workspace runs work or another frontend views one of its
sessions, or, when purging, while another orbit owns its repository, naming it, or its clone holds
work its remote doesn't, listing what would be lost.

`esc` on the list quits orbit at startup, and later closes the picker. When the workspace this chat
is on is removed, the workspace picker opens, or stays open if it's removed from there, and from
then on it works as at startup: `esc` quits orbit, as there's no workspace left to go back to.
