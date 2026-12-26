---
type: concept
title: Purging
description: Removing a served workspace with its records, and when a purge is refused or left for orbit db forget.
covers:
  - src/orbit/agent/application/purge.py
  - src/orbit/agent/domain/purging.py
  - src/orbit/agent/external/workspace_purge.py
  - src/orbit/agent/external/clone_loss.py
  - src/orbit/agent/external/checkout_loss.py
---

# Purging

A frontend removing a workspace can have its records deleted too, with
`RemoveWorkspace`'s `purge`: under the same refusals as removing, its sessions, their events, its
review count, record moves, reports, [finding proofs](../reviews/proofs.md), session locks, fallback files, uploads (its `.orbit/uploads/`,
and nothing else of its `.orbit/`, whose config and skills stay; a symlinked `.orbit` or
`.orbit/uploads` isn't followed, so nothing outside the workspace goes and 0 uploads are counted) and registry entry go, so adding
it again starts afresh, and so does a managed clone's directory, and its
[mirror and checkouts](../habitats/mirrors.md) in the state directory, and the conversations its
conversational roles kept, `<state>/homes/orbit-agent/conversations/<workspace-id>/` (see [An
identity's runtime state](../habitats/identity.md#conversation-folders)), though never the login
nor the old shared `claude/projects`, `kiro/sessions` and `kiro/session-index`, which hold every
workspace's old conversations and are kept for analysis, and,
last, its images and its run network in the runner, as [Forgetting a workspace](../storage/forgetting.md) says. A
directory orbit didn't
clone into is never deleted. A clone holding work that exists nowhere else, uncommitted changes, stashes or commits on
any branch, or on a detached HEAD, that its remote doesn't have, isn't purged: the refusal lists
what would be lost (`1 commit on main not on its remote`), and nothing is removed until it's pushed
or dropped. Nor is a workspace whose coder's checkout holds work that hasn't landed: uncommitted
changes, stashes or commits on `orbit/coder` the main repository doesn't have (`Can't purge
<path>: deleting its checkouts would lose 1 commit on orbit/coder in the coder's checkout not in
the repository.`), even when the workspace is a clone whose own directory is clean; when both
hold work the refusal names each part, the clone first (`deleting its clone would lose …;
deleting its checkouts would lose …`). Nor is a workspace another orbit owns, such as a local `orbit-tui chat` in its repository
holding its lock while the server serves it read-only: the purge is refused as `busy`, naming the
owner (`Can't purge <path>: an orbit-tui chat, pid 4242 owns its repository.`), before anything is
removed, though removing it without purging still works, and once the server takes the repository
over it's purged like any other. The server holds the workspace's lock until the purge is done, so
no local orbit starts on it meanwhile. Its files go before its records, so if one can't be deleted
the workspace is removed but stays registered, and the refusal says how to finish (`Removed <path>,
but couldn't purge it: …; run orbit db forget <path> to finish.`): the server no longer serves it,
so purging it there again can't, but `orbit db forget` on the server's machine finishes the job,
even while the server runs, and even for a clone's directory left partly deleted, which is moved
aside to `.<name>.purging` before it's deleted. A workspace no server serves, such as one only a
local `orbit-tui chat` used, is purged with `orbit db forget` too (see [Forgetting a
workspace](../storage/forgetting.md)). In the web app, `x` on a workspace's row in the workspace picker offers `Delete its
sessions too` beside keeping them (see [The pickers](../web/pickers.md#adding-workspaces)).

The [clones, re-attaching and purging plan](../plans/00017-feature-clones-and-purging.md) records what a
purge may delete.
