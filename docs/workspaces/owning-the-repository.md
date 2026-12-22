---
type: concept
title: Owning the repository
description: The lock that makes one orbit own a repository, read-only orbits, their queue, and taking the repository over.
covers:
  - src/orbit/agent/external/workspace_lock.py
  - src/orbit/agent/domain/ownership.py
  - src/orbit/agent/application/takeover.py
---

# Owning the repository

The first orbit to reach a repository, an `orbit serve` or an `orbit-tui chat` running in-process,
owns it and runs its work; two orbits never both run work on one repository. It holds an
exclusive lock on `.git/orbit/workspace.lock` (`.orbit/workspace.lock` outside git), which names
its process id and, for `orbit serve`, its URL. The system lets go of the lock when the owner's
process ends, even in a crash, so the next orbit to start owns the repository. A lock that can't
be made stops orbit with status 2, naming the file. A frontend connected to an `orbit serve` takes
no lock of its own: the server does.

Any other orbit started on the repository meanwhile is read-only. It opens with a note naming the
owner, such as "Read-only: an orbit-tui chat, pid 4242 owns this repository. Tasks you run are queued
until this orbit owns it.", and a frontend marks it, as the web app's prompt title carries
`read-only`. `orbit serve`'s
first line says so too, for each workspace it's read-only in, and the workspace's entry in its
catalog is marked read-only. Running
tasks (`ctrl+r`) and the triggers (`ctrl+g`, `ctrl+d`, `ctrl+u`) are accepted and queued, in order, but
nothing runs: no task, review, habitat detection or `schedule` trigger. Those an owning orbit would refuse, such as a super
review with reviews off, are refused just the same. It notes no work left in the coder's checkout or in `.git/orbit` by
earlier runs, since what's there may be the owner's running work. The planner, the sessions, drafts
and settings work as usual. The queue is dropped when the orbit exits, and when you switch
sessions, with a note saying how many queued commands were dropped, so you ask for them again in
the session you want them run in.

A read-only orbit tries the lock every 5 seconds. Once the owner has gone, it takes the lock and
asks, once, whether to take the repository over, which the web app asks in a modal, "The
repository is free" (see
[Read-only views and orbits in the web app](../web/read-only.md)). Taking it over, the orbit owns the
repository from then on, the "read-only" mark goes, `orbit serve` names its URL in the lock, a
note says "This orbit now owns the repository; queued work is running." and the work queued runs, in order, then the
`schedule` triggers start as they would on opening, those that came due while no orbit fired them
firing once; the `session_started` triggers don't fire again. Declining stays
read-only: the orbit lets the lock go again, so another orbit can take it, and asks again once
another orbit has owned the repository and gone, or after 5 minutes if it's still free. Under `orbit serve`, every frontend connected asks, as does
one that connects while the question is open; once one answers, the others close the question. An
orbit that owns the repository never asks.

What a read-only orbit sends and is told on the wire is in
[Read-only orbits](../protocol/read-only-orbits.md); the locks that keep a session open in one orbit
alone are in [Session locks](../sessions/locks.md).
