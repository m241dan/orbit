---
type: plan
title: Container lifecycle requirements
status: in-progress
date: 2026-12-14
---

# Container lifecycle requirements

The requirements for step 8 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code; this record stands without the design. Step 7 already starts a fresh container per turn and removes it however the turn ends (`orbit.agent.application.turn_containers`), and keeps a `needs_habitat` task's checkout for its rerun (step 6). This step adds memory limits, a memory gate that counts them, and clean-up after a previous orbit. Everything here runs only with `[habitats] enabled`.

## Goal

With every run in a container, memory is guarded by the container's limit rather than by the host's free memory (design decision 16). Lanes and memory stay the only caps: `max_coders`, `review_slots` and check slots keep their meaning, each running turn or step holds one container, and a turn waits at the memory gate before its container starts. A restarted orbit removes what its predecessor left.

## Definition of done

With `[habitats] enabled = true`:
- Every container orbit starts for a turn, a verification or check step, or a proof step carries `[habitats] memory_mb` as its memory limit.
- With limits filling what the runner can give, the next turn or step waits until one ends, its wait shown as memory waits are today.
- A coder's second turn runs in a new container and still sees its first turn's changes; a cancelled review leaves no container (`listed` by label is empty).
- A restart of orbit removes the run containers a previous orbit left.

## Limits

1. `[habitats] memory_mb` (default 4096; `0` for no limit): "The memory limit of each container a run or check starts, in MB; the memory gate counts it." Over per-role limits: one setting is enough until a role needs more.
2. Habitat builds aren't containers orbit sizes; Podman's build runs within the runner's own limit.

## The gate

3. The runner reports what it can give containers, a new `capacity` request: `orbit runner --memory-mb N` when given, else the smallest limit the `memory.max` of its own cgroup or of any cgroup above it sets, else the machine's `MemTotal`. Over a setting in orbit's config: the runner is the one that knows; the flag covers a runner reaching Podman remotely.
4. With habitats enabled, a turn or step waits, first come first served, until the runner's capacity minus the limits of the containers orbit has started and not yet removed is at least its own limit; it reserves its limit when it passes and gives it back when its container is removed, on every path. With `memory_mb = 0`, nothing waits. Over the host's free memory: from orbit's container it reads the wrong machine, or the right one with every container's usage folded in.
5. The waits show where memory waits show today (the check-slot and coder-slot waiting lines), with what's reserved and what's needed.
6. Turns and steps keep their lane and check slots first, then wait at the gate, as runs do today.

## Leftovers

7. Every run container orbit starts carries `orbit.started-by=serve`. When `orbit serve` starts with habitats enabled, before any run, it removes every container with that label through the runner (`prune`). The gateway doesn't carry it and is kept.

## How it will be built

1. Write this record.
2. Add `[habitats] memory_mb`, apply it to every run container, and add the runner's `capacity` (`--memory-mb`).
3. Gate turns and steps on container limits (`ContainerMemory` in `orbit.agent.application.container_memory`).
4. Label run containers and remove a previous orbit's at start, pin the lifecycle with tests, and mark this record done.
