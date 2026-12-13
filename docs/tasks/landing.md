---
type: concept
title: How work lands
description: How a verified task's work is committed and merged into your branch, why a merge can fail, and how work that didn't land is kept.
covers:
  - src/orbit/agent/application/landing.py
  - src/orbit/agent/domain/coder_tree.py
  - src/orbit/agent/external/git_tree.py
  - src/orbit/agent/external/checkout_tree.py
---

# How work lands

When a task passes verification, orbit commits its work in the coder's worktree (see
[Where tasks run](worktree.md)), the agent's summary as the subject and the task as the body, and
fast-forwards the base to it, so the commit appears on your branch and in your checkout
(`⇢ Merged into the base branch.`). If you committed to the base in the meantime, the work is
rebased onto your commits and, if its role is verified, verified again before merging; if that
fails, a fresh agent fixes it. Telling whether there's anything to commit runs no external diff
(`git diff --cached --quiet --no-ext-diff`), so a `diff.external` in your config can neither fail
the commit nor claim a change.

With [`[habitats] enabled`](../habitats/settings.md) on, the coder's tree is the mirror checkout
`<state>/checkouts/<workspace-id>/coder` (see [Where tasks run](worktree.md)). Landing first
catches the mirror up with your repository and fetches it into the checkout, so the checkout
sees the current base; rebases `orbit/coder` onto a moved base there; then fetches the
checkout's `orbit/coder` into your repository and fast-forwards the base exactly as above, and
once merged the mirror fetches the new base. The results are the same, and work that can't be
merged stays on `orbit/coder` in the checkout, and leftover changes in its stash.

## When it can't be merged

When it can't be merged, it stays committed on `orbit/coder` and the conversation says why
(`⚠ Not merged …`); orbit tries again after the next task:

- `conflict`: it conflicts with your commits. Merge `orbit/coder` yourself.
- `blocked`: uncommitted changes in your checkout are in the way. Commit or stash them.
- `detached`: you started orbit on a detached HEAD, so there's no branch to merge into.

With [`[habitats] enabled`](../habitats/settings.md), a landing whose changes, from the start
of the work to the tree's head, include the habitat's Dockerfile is refused before it merges:
only the habitat builder changes it (see [The habitat builder](../habitats/builder.md#the-role)).
The task ends unverified, `Only the habitat builder changes the habitat Dockerfile; ask for what
you need with needs_habitat.`, with no fix queued, and its commit stays on `orbit/coder`. Work
that waited under a merge hold is refused the same way as the hold lifts, told of as `blocked`
with that reason.

## Landing and review

A commit is reviewed, and counts toward a super review, only once it has merged into the base: work
that stays on `orbit/coder`, whether it couldn't be merged or its base kept moving, is reported to
review as ended without landing a commit. While a set holds merges (see
[Merge holds](../verification/merge-holds.md)), verified work waits on `orbit/coder` and is reviewed
once it lands. A landing that changes `.orbit/config.toml` can change the checks (see
[Checks reloaded on landing](../verification/reloading-checks.md)), and, with habitats enabled, one
that changes the habitat's inputs marks it stale and rebuilds it in the background (see
[Rebuilds after a landing](../habitats/building.md#rebuilds-after-a-landing)).

## Work is never thrown away

When a new task starts, changes a failed task left in the worktree are stashed (`git stash list`
shows them as `orbit: unverified work …`); a fallback fix carries on from the work it fixes instead
(see [Fixing failed checks](../verification/fixes.md)). At startup orbit mentions unmerged commits
on `orbit/coder` and stashes it left behind, and snapshot worktrees in `.git/orbit` that an earlier
run didn't remove (killed mid-review, say). It leaves those for you to remove with
`git worktree remove`, since another orbit session on the repository may still be reading them.
