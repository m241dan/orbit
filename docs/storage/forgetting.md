---
type: concept
title: Forgetting a workspace
description: How orbit db forget deletes everything orbit keeps of a workspace, and when it refuses.
covers:
  - src/orbit/cli/maintenance.py
  - src/orbit/agent/application/purge.py
  - src/orbit/agent/domain/purging.py
  - src/orbit/agent/external/workspace_purge.py
  - src/orbit/agent/external/checkout_loss.py
---

# Forgetting a workspace

`orbit db forget PATH` deletes everything orbit keeps of the workspace at `PATH`, or the repository
`PATH` is in, as orbit finds it (or with the id `PATH`): its saved sessions and their
events, its review count, its record moves, its reports, its [finding proofs](../reviews/proofs.md), its turns' usage, its
[habitat record and its proofs](../habitats/records.md), the
[pairs of tasks](../habitats/pairs.md#storage) it owns or has a side in, with their contracts and
messages, its session locks in
`locks/`, its fallback files, in the state directory and the repository, its uploads (the
workspace's `.orbit/uploads/`, and nothing else of its `.orbit/`; a symlinked `.orbit` or
`.orbit/uploads` isn't followed, and counts 0 uploads), and its entry, so orbit
starts afresh there next time; for a clone `orbit serve` made, it deletes the clone's directory
too, and never a directory orbit didn't clone into. It also deletes the workspace's
[mirror and checkouts](../habitats/mirrors.md) in the state directory,
`mirrors/<workspace-id>.git` and `checkouts/<workspace-id>/`, the checkouts first, and, between
them, the conversations its conversational roles kept,
`homes/orbit-agent/conversations/<workspace-id>/` (`remove_conversations`, from
`find_conversations_dir`, which names none for an id that isn't one path segment); the login and
the old shared `claude/projects`, `kiro/sessions` and `kiro/session-index` stay. A workspace with
none of them is forgotten as before, and your own repository is never touched.

Once the records are gone, it asks the runner (from the [habitat settings](../habitats/settings.md)
in your config, read from `--config-dir` as `serve` reads it) to remove every image labelled
`orbit.workspace=<workspace-id>`, its habitat image, its slice and its bootstrap slices, keeping
none (`remove_images` with nothing kept), as workspace ids are never used again and nothing
else would ever remove them; an image a container uses stays. Then it asks the runner to remove
the workspace's run network, `orbit-run-<runner id>-<workspace id>` (`remove_network`, see [The
gateway](../habitats/gateway.md#networks)), disconnecting the gateway from it first, so its /24
of the runner's subnet pool is free for a later workspace; one already gone counts as removed,
and one a run container is still on stays. Each is a cleanup of its own: a runner that's down
or a removal that fails is recorded on the span current as `orbit.habitat.cleanup_failed`, the
network is still asked for when the images fail, and the workspace is forgotten all the same.
A server's purge (see
[Purging](../serving/purging.md)) does the same, while removing a workspace without `purge`, as
batches do, leaves its images and its run network, since adding it again rebuilds from its
record.

Files go before the records, so a file it can't delete leaves the workspace registered, and
running it again finishes the job. A clone's directory, the checkouts, the conversations and the mirror are each
first moved aside, to `.<name>.purging` beside them, and deleted there, so one only partly
deleted is finished off too. It says what it
deleted, such as `Forgot /home/me/code/old: deleted 3 sessions and 0 fallback files.`, naming
the uploads only when there were some (`… 0 fallback files and 2 uploads.`) and a clone's
directory last (`… and its clone /clones/old.`), worded by Domain's `word_forgotten` beside
`Purged`, and takes
`--state-dir` and `--config-dir` as `serve` does.

It refuses, with status 2 and deleting nothing:

- a path no workspace is registered at;
- a workspace the `orbit serve` running on the state directory serves (remove it there with
  `purge`, or stop the server);
- one whose lock another orbit holds (`Can't forget /home/me/code/old: an orbit-tui chat, pid 4242
  holds its lock.`);
- a clone holding work that exists nowhere else, listing it, as a frontend's purge does;
- a workspace whose coder's checkout holds work that hasn't landed: uncommitted changes,
  stashes, or commits on `orbit/coder` that your repository's branches, tags and remotes don't
  have (counted against the mirror once your repository is gone), one line each, worded by
  Domain's `word_checkout_losses` (`Can't purge /home/me/code/old: deleting its checkouts would lose
  1 stash in the coder's checkout.`), even for a clone whose own directory is clean; a clone
  holding work in both names each part, the clone first (`deleting its clone would lose …;
  deleting its checkouts would lose …`); one whose work can't be checked, such as one whose config
  orbit doesn't trust, is refused too.

The [clones, re-attaching and purging plan](../plans/00017-feature-clones-and-purging.md) records
the requirements.
