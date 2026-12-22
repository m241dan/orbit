---
type: concept
title: Read-only orbits
description: What an orbit that doesn't own a workspace's repository accepts and queues, and how it's offered the repository and takes it over.
covers:
  - src/orbit/agent/application/takeover.py
  - src/orbit/agent/external/workspace_lock.py
---

# Read-only orbits

The first orbit to reach a repository, an `orbit serve` or an `orbit-tui chat` running in-process,
owns it, and runs its work. Any other orbit on it is read-only: the workspace's entry in its
`Catalog`, and its `Snapshot`, have `read_only` true, and a `Notice` after the Snapshot names the
owner. A read-only orbit accepts `RunTasks`, `FireTrigger` and `ReleaseHold` with a
`CommandAccepted` whose `disposition` is `queued_until_owned` and queues them, in order, rather than running them, after refusing, as an
owning orbit would, those that couldn't run here (an unknown trigger, input to one, a run with a
task still to run whose role is disabled, refused with `not_configured` naming the role, a
release with no set that holds merges, or work without the agents, reviews or verification it
needs), and starts no work by itself, such as reviews or detecting the habitat; the planner,
sessions, drafts and settings work as usual. The queue is dropped when the orbit exits.

## Taking the repository over

A read-only orbit tries the repository's lock every 5 seconds from its first `Welcome`. Once the
owner has gone, it takes the lock, holds it and publishes `OwnershipOffered()`, logged in the
open session, once until it's answered. `TakeOwnership(take)` answers it: with `take` true this
orbit owns the repository from then on, publishing `OwnershipTaken()` and a `Notice` ("This orbit
now owns the repository; queued work is running."), then a `Catalog` to every listening
connection, whatever workspace it's attached to, whose entry for the workspace has `read_only`
false, then reading again the super review count and the holds on merges the owner left, a hold
it lifted gone and one it started on, the session state re-sent, then running the work queued,
in order, a command refused now reported as an `ErrorOccurred` with the refusal's code, such as a
`ReleaseHold` once the owner left no hold on, then starting what only an owner does in the
background: dropping the copies an earlier orbit left in `.git/orbit/copies` (see
[Where tasks run](../tasks/worktree.md)) and detecting the workspace's habitat, which publishes `HabitatChanged` and fills in `Snapshot.habitat` (see
[Habitat records](../habitats/records.md#detection)). Until that queued work has run, work sent meanwhile
queues behind it, accepted as `queued_until_owned` too, though `read_only` is false already;
the workspace's entry in later `Catalog`s, and later
`Snapshot`s, have `read_only` false too. Declining sends no `Catalog`, as nothing in it changes.
With `take` false it lets the lock go, so another orbit can take it, publishing
`OwnershipDeclined()`, stays read-only and offers the repository again once it has found another
orbit holding the lock since and then finds it free, or, if it stays free, after 5 minutes. While
an offer is open, a `Snapshot` has `ownership_offered` true, so a frontend that connects after
`OwnershipOffered` went out can still answer it; once `OwnershipTaken` or `OwnershipDeclined`
settles it, from whichever frontend answered, the others close the offer they show.
`TakeOwnership` is refused with `invalid` when no offer is open, as it always is for an owner.
