---
type: plan
title: Mirrors and checkouts requirements
status: in-progress
date: 2026-12-13
---

# Mirrors and checkouts requirements

The requirements for step 3 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code and against spike S3 (`00072-spike-s3-shared-checkouts.md`); this record stands without the design. With `[habitats] enabled` off, the default, nothing changes.

## Goal

Containers must never mount a repository's real `.git` (design decisions 17 and 23). So Orbit keeps a bare mirror of each repository in its own state directory, and makes the trees agents work in as shared checkouts from that mirror, which a later step mounts into containers. This step builds the mirror, the checkouts, and a coder's tree over them that lands work on the base branch exactly as the worktree does today, chosen by a new switch.

## Definition of done

- With `[habitats] enabled = true`, a coder's tree is a checkout under Orbit's state directory with no path to the main `.git`: nothing in it names the main repository, and its objects resolve through the mirror.
- Collected work lands on the base branch exactly as worktree landing does today: the same merge results (`merged`, `rebased`, `conflict`, `blocked`, `detached`), the user's checkout updated the same way, and a failed merge keeps the work.
- With the switch off, every existing test passes unchanged.

## The switch

1. A new user-config table `[habitats]` with one setting, `enabled` (default `false`): "Run agents' work in trees made from a mirror of each repository, the first step towards running them in containers. Experimental." Further `[habitats]` settings join it in the steps that use them. It shows in `orbit config show` and the generated reference user config. Over a project setting: whether Orbit runs work in habitats is the machine's choice, as the design says.
2. The switch is read when `orbit serve` starts; changing it takes a restart, as other `[server]`-level settings do.

## The mirror

3. One bare mirror per workspace at `<state>/mirrors/<workspace-id>.git`, created on first use. Its fetch refspecs are `+refs/heads/*:refs/heads/*` and `+refs/tags/*:refs/tags/*` only, so `refs/orbit/*` stays Orbit's, and `gc.auto` is 0 (spike S3). Over `git clone --mirror`'s `+refs/*:refs/*`: a pruning fetch would delete the refs that keep checkouts' borrowed objects.
4. The mirror fetches, with `--prune`, from the workspace's main checkout: before a checkout is made from it and after each landing. Over also fetching `origin`: the base branch lands in the user's checkout, which is what runs start from, and `origin`'s branches would collide with local ones under `refs/heads/`. Fetching `origin` directly waits for the cloud design's logical workspace.
5. Orbit never runs `gc --prune=now` or `repack -a -d` in a mirror in this step.

## Checkouts

6. A `Checkouts` port: `make(workspace_id, commit, name) -> str`, `collect(path, message) -> str | None` and `drop(path)`. `make` writes `refs/orbit/checkouts/<name>` in the mirror at the commit, then `git clone --shared --no-checkout` into `<state>/checkouts/<workspace-id>/<name>` and checks the commit out; `collect` commits what the checkout holds as Orbit and fetches it into the mirror under `refs/orbit/runs/<name>`, returning the commit, or `None` when there's nothing to commit; `drop` removes the directory, then deletes its refs. Over the design's `make(mount: CheckoutMount)`: logical mounts are step 7's, and the port takes the same three facts.
7. Before handing a checkout out, Orbit checks its alternates path exists (`test -d` of the path in `.git/objects/info/alternates`), and treats a missing one as a tree failure naming it. Over `git status` as the probe: it passes without the mirror (spike S3).
8. A checkout's `origin` is the mirror's path; nothing in it names the main repository.

## The coder's tree

9. With the switch on, the coder's tree is a checkout named `coder` (`<state>/checkouts/<workspace-id>/coder`) on the branch `orbit/coder`, kept between tasks as today's worktree is, so held-back commits, leftovers and stashes behave as they do now. Over a checkout per run: today's single tree carries held-back work on one branch, and per-run checkouts would change how stacked work lands. Per-run checkouts for other roles come with step 7.
10. It implements `CoderTree` with today's behaviour: `prepare` catches up with the base and puts leftover changes aside, never deleting them; `commit`, `has_changes`, `head`, `untracked`, `ignore`, `leftovers` and the setup command work on the checkout; `integrate` brings the checkout's commits onto the base branch with today's merge plan (fast-forward, rebasing onto a moved base, `conflict` with the rebase aborted and the work kept on `orbit/coder`, `blocked` when the user's checkout can't fast-forward, `detached`), and on success the mirror fetches the new base. Reads of the main repository's history (`show`, `messages`, `landed_since`, `changed_files`, `list_commits`, `tracked_files`, `read_files`, `base_commit`) and snapshots and copies stay on the main repository as today; step 7 moves them.
11. The tree is built once the workspace id is known, as the copies are (`_with_copies` in `cli/backend.py`).

## Forgetting a workspace

12. Purging a workspace (`orbit db forget` and the purge command) also deletes its mirror and its checkouts. A coder checkout holding uncommitted changes, stashes or commits on `orbit/coder` that the main repository doesn't have counts as a loss, refusing the purge as a clone with unpushed work does today.

## How it will be built

1. Write this record.
2. Add the `[habitats]` table with `enabled` (`HabitatSettings`, `load_habitats`, `read_habitats`), read by the backend.
3. Add the mirror (`orbit.agent.external.git_mirror`, `GitMirror`) and the `Checkouts` port with its adapter (`orbit.agent.external.git_checkouts`, `GitCheckouts`).
4. Add the coder's tree over a checkout (`orbit.agent.external.checkout_tree`, `CheckoutCoderTree`), chosen by `[habitats] enabled`.
5. Delete mirrors and checkouts when a workspace is purged, counting a coder checkout's unlanded work as a loss, and mark this record done.

## Out of scope

- Mounting checkouts into containers, read-only and overlay checkouts for other roles, and snapshots and copies from the mirror: step 7.
- Fetching `origin` into the mirror, and mirror maintenance (gc, repack).
