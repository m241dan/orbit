---
type: plan
title: Habitat-builder role requirements
status: in-progress
date: 2026-12-13
---

# Habitat-builder role requirements

The requirements for step 6 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code; this record stands without the design. Everything here runs only with `[habitats] enabled`; with it off, no role, tool, refusal or pause changes.

## Goal

A habitat's Dockerfile lives in the repository, and only one role changes it (design decisions 7, 11, 12, 27, 28). The `habitat-builder` writes a Dockerfile where there is none, fixes one that can't run the checks, and adds what coders find missing. It never lands its own edit: it proposes it, Orbit builds and proves it from the proposal, and lands it only when proven. Coders that need a system tool say so with `needs_habitat`; a check failing for a missing program does the same for them. Either way the coder's run pauses until the habitat has what it needs, then reruns the task with its work kept.

## Definition of done

With `[habitats] enabled = true`, each shown by a scenario test:
- A builder's proposal that fails, then passes, ends `proven` after two turns and lands with the proven digest, with no second rebuild; three failures end `broken`.
- A proposal adding a host waits for the owner's `ConfirmHabitat` before it's built; a proposal changing anything beyond the habitat Dockerfile, `.dockerignore` and `[habitat]`'s `dockerfile`, `target` and `inputs` is refused, `test_podman` and `allowed_hosts` in the config included.
- A coder's landing that changes the habitat Dockerfile is refused.
- A coder calling `needs_habitat` with two needs queues one `habitat-builder` task and pauses its run with the habitat reason; the run starts again by itself when the new digest is proven, and the rerun's tree still holds the first attempt's changes; a second ask from that task leaves the run paused for the owner; a habitat that ends `broken` leaves the run paused with the failure shown.
- A coder task whose check fails with exit status 127 produces a `habitat-builder` task, not a fix, and pauses its run with the habitat reason.

## The role

1. `habitat-builder`, a built-in role in its own lane, `habitat`, so it runs while the work lane waits for it. Its workspace is `copy`, a throwaway copy at the base, with shell tools and web access; it doesn't verify or merge itself. Its Orbit tools: `get_task`, `propose_habitat`, `report_progress`, `give_up`. Over a `worktree`: the coder's tree may hold a paused coder's kept work, and the builder must not touch it.
2. Its instructions say: read the repository's manifests, lockfiles, CI config, `devcontainer.json` and tool-version files; edit the habitat Dockerfile, or create a root `Containerfile` where there is none; when the repository's Dockerfile builds its production image, add a dev stage or a separate dev Dockerfile and point `[habitat]` at it rather than putting dev tools into production; prefer a Chainguard `-dev` image or `wolfi-base` as the base of a new Dockerfile, Debian slim when none fits; keep an existing Dockerfile's base; inline helper scripts as `RUN` steps rather than `COPY`ing new files; never put Orbit's runtimes, users or proxy settings in it (the slice adds them).
3. Until step 7 moves agents into containers, the builder runs on the host like every agent. The bootstrap image it will run in comes with step 7.
4. A project setting `habitat_attempts` (default 3, at least 1) beside `fix_attempts`.

## Proposals

5. `propose_habitat(dockerfile_path, target, verify, allowed_hosts, notes)` ends the builder's turn, as `complete_task` does. Orbit takes from the builder's copy only the files it changed, and refuses the proposal, listing the offenders, when it changes anything other than the habitat Dockerfile (the one `dockerfile_path` names), `.dockerignore`, or `.orbit/config.toml`; and in the config, when the parsed TOML differs in anything but `[habitat]`'s `dockerfile`, `target` and `inputs`. A refusal goes back to the same agent as its next turn and counts as an attempt.
6. `allowed_hosts` lists hosts beyond the configured ones the habitat needs; `verify` lists verification steps, used only when the repository configures no task checks. A proposal with new hosts, or with verify steps the owner hasn't confirmed, waits for `ConfirmHabitat` before it's built; the habitat shows the proposal meanwhile. Over building first: the owner sees what they approve before anything runs.
7. Orbit builds and proves a proposal from a checkout of the base with the proposal's files applied, with the habitat's `source` `builder`. A failed build or proof goes back to the same agent as its next turn with the failing phase or step and the end of its output, up to `habitat_attempts`; then the habitat ends `broken` and the task ends given up.
8. A proven proposal lands as one commit on the base branch, by the same fast-forward a coder's landing uses, refused as `blocked` when the user's checkout can't take it (the commit then waits on its ref and the owner sees why). The proven digests become the habitat's, with `inputs` read at the landed commit, so the landing doesn't trigger a rebuild unless another input changed with it. The builder's task then completes.
9. Orbit queues a `habitat-builder` task, with origin `habitat`, when a workspace opens with habitats enabled and no habitat Dockerfile; when a build Orbit started (not a builder's proposal) ends `broken`; and for each habitat need (decisions 15–18). Never a second while one is queued or running for that workspace: a new need is added to the queued task's prompt instead.

## Confirmation

10. `ConfirmHabitat(workspace_id, verify, allowed_hosts)` approves a waiting proposal's verify steps and hosts, which are then built; refused when no proposal waits, when habitats are off, or when what it names differs from what waits. `HabitatChanged` gains an optional `awaiting` with the waiting proposal's Dockerfile, target, verify steps, new hosts and notes.
11. Confirmed hosts join the record's `allowed_hosts`; confirmed verify steps become the record's `verify`, which proofs use while the repository configures no task checks.

## Coders and the habitat Dockerfile

12. A coder's landing whose changes include the habitat Dockerfile is refused, with the work kept as other refused landings keep it: "Only the habitat builder changes the habitat Dockerfile; ask for what you need with needs_habitat."

## Habitat needs

13. Coders get `needs_habitat(needs, reason)` while habitats are enabled: it ends the task, listing everything it needs at once.
14. A verification step failing with exit status 127, or whose output says a command wasn't found (`command not found`, `not found` after a program name, `No such file or directory` for the program itself), counts as the coder having asked for that program (`is_missing_tool`); the step's result carries its exit status for this. It takes the place of a fix.
15. A need ends the coder's run as a usage limit does, without failing the task: the task goes back to the front of the queue, its tree is kept for the rerun, and the work lane pauses with the new pause reason `habitat`, shown as "Run paused: waiting for the habitat to gain <needs>". The lane runs no other task meanwhile, so tasks keep their order.
16. When the habitat is proven with a new digest, the lane starts again by itself and the task reruns with a new agent, its tree kept, its prompt beginning "Your earlier attempt left these changes; the habitat now has <needs>."
17. A second need from the same task keeps the run paused and puts it in front of the owner with a notice; a habitat that ends `broken` keeps it paused with the builder's failure shown. Cancelling the waiting task lifts the pause; a later proven habitat (the owner's rebuild) starts it again.
18. The wait (the task, its needs, and how often it asked) is kept in the session record, so a restarted orbit is still paused for it; the session format version goes up with its fixture.

## How it will be built

1. Write this record.
2. Add the `habitat-builder` role, its instructions, the `habitat` lane and origin, `habitat_attempts`, and `propose_habitat`'s arguments and checks.
3. Build, prove and land a builder's proposal (`orbit.agent.application.habitat_proposals`), with its attempts, and queue builder tasks.
4. Add `ConfirmHabitat` and `HabitatChanged.awaiting`.
5. Refuse a coder's landing that changes the habitat Dockerfile.
6. Add `needs_habitat`, the `habitat` pause, the kept-tree rerun and the wait in the session record.
7. Give step results their exit status, add `is_missing_tool`, route missing programs to habitat needs, and mark this record done.

## Out of scope

- Running the builder in the bootstrap image, and agents in containers: step 7.
- Resuming the coder's own conversation instead of a new agent: a later optimisation.
