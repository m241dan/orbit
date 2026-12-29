---
type: concept
title: Disabling a role
description: A role's enabled field, and what a disabled role takes out of the Catalog, the reviews, the planner and the task list.
covers:
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/domain/catalog.py
  - src/orbit/agent/application/review_lane.py
  - src/orbit/agent/application/merge_holds.py
  - src/orbit/agent/application/habitat_proposals.py
---

# Disabling a role

A role's `enabled` says whether it runs at all. A disabled role is left out of the Catalog's
agents, and its lane out of the Catalog's lanes and the Snapshot's `busy` unless an enabled role
shares it.

Where Orbit asks whether a role can take work, a disabled role counts as a missing one:
`find_enabled_role` finds a role only when it's configured and enabled, and `read_availability`
words that as `enabled` or `missing` (`RoleAvailability`), as the coder, the scenario writer, the
arbiter, the planner's chat and the scenario lane's slots all ask. So a verification set that
fails with the `coder` disabled holds merges but queues no set fix, as with no `coder` at all, and
a habitat to create or fix, or a need an agent names, queues no builder task while the
`habitat-builder` is disabled.

## Reviews

A disabled lens reviewer's trigger queues nothing, so the review waits only for the lenses queued;
reviews of the work that lands are queued only while some enabled trigger guarded by
`review-rounds` can fire, so with every lens reviewer disabled (and no trigger of your own) none
is. A disabled `reviewer` queues no merge pass, a disabled `prover` no prover, so findings go to the
merge pass with no proof state, and a disabled super-review lens is left out of
each super review, which queues the others; with all three disabled there are no super reviews,
however many commits land, and the `super-review` trigger leaves the Catalog, hiding `ctrl+g`, and
firing it is then refused as an unknown trigger. With every review role but the `prover` disabled,
there's no review lane at all (see [Provers](../reviews/provers.md)).

## The planner and tasks

A message to a disabled `planner`, or resetting its conversation, is refused (`planner is disabled
in this project's configuration.`), as are adding a task in a disabled role, editing one into it or
accepting a draft in it, naming the role, and `ctrl+r` while a task in one is still to run. Nothing
runs such a task, which stays on the task list until you edit or remove it. Nor can agents add
coder tasks while the `coder` is disabled: a
reviewer's `suggest_task` and a conversational role's `propose_task` get an error reply naming the
`coder` as disabled, adding nothing to the task list or the review's batch. A disabled `planner`'s
settings can still be picked with `ctrl+o`, `ctrl+l` and `ctrl+y`, as new tasks start with its
model, workspace level and web access.

## Other roles

A disabled role is left out of others' `consults` (so disabling the `experimenter` alone just
takes it out), and a disabled role's own consults aren't checked. A disabled role needn't share
the review lane or the worktree's lane (see [Lanes](lanes.md)), and a trigger whose role is
disabled loads, and never fires (see [Changing and adding triggers](../triggers/configuring.md)):
firing by hand a built-in trigger that raises `manual`, such as the overview, or a project's own
trigger with `manual = true`, while all its roles are disabled is refused, coded `not_configured`, naming them (`The overview-writer role is
disabled in this project's config.`), where a review's trigger is refused as unknown (see
[Commit-count triggers](../triggers/commits.md)). Orbit starts no
agents on a runtime only disabled roles run on (see [A role's runtime](runtime.md)).

The [lanes from roles plan](../plans/00028-feature-lanes-from-roles.md) records the requirements.
