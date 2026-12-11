---
type: concept
title: Forgetting a workspace
description: How orbit db forget deletes everything orbit keeps of a workspace, and when it refuses.
covers:
  - src/orbit/cli/maintenance.py
  - src/orbit/agent/application/purge.py
  - src/orbit/agent/domain/purging.py
  - src/orbit/agent/external/workspace_purge.py
---

# Forgetting a workspace

`orbit db forget PATH` deletes everything orbit keeps of the workspace at `PATH`, or the repository
`PATH` is in, as `orbit chat` finds it (or with the id `PATH`): its saved sessions and their
events, its review count, its record moves, its reports, its turns' usage, its session locks in
`locks/`, its fallback files, in the state directory and the repository, its uploads (the
workspace's `.orbit/uploads/`, and nothing else of its `.orbit/`; a symlinked `.orbit` or
`.orbit/uploads` isn't followed, and counts 0 uploads), and its entry, so orbit
starts afresh there next time; for a clone `orbit serve` made, it deletes the clone's directory
too, and never a directory orbit didn't clone into.

Files go before the records, so a file it can't delete leaves the workspace registered, and
running it again finishes the job. A clone's directory is first moved aside, to `.<name>.purging`
beside it, and deleted there, so one only partly deleted is finished off too. It says what it
deleted, such as `Forgot /home/me/code/old: deleted 3 sessions and 0 fallback files.`, naming
the uploads only when there were some (`… 0 fallback files and 2 uploads.`) and a clone's
directory last (`… and its clone /clones/old.`), worded by Domain's `word_forgotten` beside
`Purged`, and takes
`--state-dir` as `chat` does.

It refuses, with status 2 and deleting nothing:

- a path no workspace is registered at;
- a workspace the `orbit serve` running on the state directory serves (remove it there with
  `purge`, or stop the server);
- one whose lock another orbit holds (`Can't forget /home/me/code/old: an orbit chat, pid 4242
  holds its lock.`);
- a clone holding work that exists nowhere else, listing it, as a frontend's purge does.

The [clones, re-attaching and purging plan](../plans/00017-feature-clones-and-purging.md) records
the requirements.
