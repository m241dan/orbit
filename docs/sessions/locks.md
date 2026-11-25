---
type: concept
title: Session locks
description: How a session open in one orbit is kept from being opened, renamed or deleted in another.
covers:
  - src/orbit/agent/external/session_locks.py
  - src/orbit/agent/external/file_locks.py
---

# Session locks

Each session is locked while an orbit has it open: in another orbit's list it shows `open in
another orbit`, dimmed, and can't be opened. The lock is an OS lock on a `.lock` file in the state
directory's `locks/` folder, held while the orbit runs; when its process ends (orbit crashed, say)
the lock goes with it, and the next orbit to open the session takes it. Two orbits share these
locks when they use the same state directory.

An orbit locks a session from its first save until it closes or switches away, with an exclusive
`flock` on `<state dir>/locks/<workspace id>/<session id>.lock`, so two orbits can't both take it.
Another orbit lists the session as open elsewhere and won't open, rename or delete it. The kernel
drops the lock when its process ends, so a crash leaves no stale lock. Renaming or deleting a
session that isn't open takes its lock for as long as that takes.

Locks protect sessions only. Every orbit on a repository shares the coder's worktree,
`.git/orbit/coder`, and its branch `orbit/coder`; what keeps two orbits from running work in one
repository at once is the repository's own lock, held by the orbit that owns it (see
[Owning the repository](../workspaces/owning-the-repository.md)).
