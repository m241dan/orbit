---
type: plan
title: Check slot and memory deadlock requirements
status: done
date: 2026-12-27
---

# Check slot and memory deadlock requirements

The decisions for fixing the deadlock where a proof held the only check slot while waiting for container memory, an agent's check held memory while waiting for the slot, and the prover's turn held memory while waiting for its proof.

## Goal

No check run, proof run or turn can wait on another forever because of the order check slots and container memory are taken, or because a proof's container doesn't borrow from the agent that asked for it.

## Behaviour

1. A proof's runs (test, rule and folder runs), its hidden variant's runs, and an appeal repair's runs borrow the memory of the turn container of the prover that asked for them, by naming that prover's task id as the asker, the id its turn container's memory is held under; over running with no asker: the proof then waits behind its own prover's memory.
2. Every check-seat holder takes container memory first, then the check slot, and never holds a slot while it waits for memory; over slot first: it deadlocks with borrowing checks; over waiting for both at once: no simpler and harder to keep first come, first served.
3. This covers runs with no agent to borrow from too: landed proofs before a batch review, proofs tried before a fix starts, named set runs, setup, the habitat's proof and pair parking; over changing only proof runs: the same trap stays for them.
4. A container whose asker lends memory passes the memory gate at once, holding what it borrows and any shortfall beyond it even past the capacity, so a check whose limit is above what its asker holds (as after `memory_mb` is raised mid-turn) can't wait forever; over waiting in line for the shortfall: two turns each short of it would wait on each other forever.

## Interactions

5. Both lines stay first come, first served; what is shown as waiting for memory (`waiting_for_memory`) and for a slot (a check's place in line) stays as it is, a run showing in whichever line it waits in.
6. A wait cancelled or dropped at either point (memory or slot) gives back everything it holds; every path that ends a wait today (ctrl+s, cancelling the task, removing the workspace, switching the session, a slot place dropped) ends it at either point.

## Done

7. Tests on the real `CheckSeat`, `Slots` and `ContainerMemory`, with a capacity of exactly two containers and one check slot: a coder's check while a prover's proof runs, both finishing; the same with a second prover waiting in the memory line; a run with no asker waiting for memory while an agent asks for a check, the check going first; and a cancel at each wait giving everything back. Each fails on the old code by timing out quickly, not by hanging.

## How it will be built

One task: reorder `CheckSeat.hold` to memory then slot, let a lending asker pass the memory gate at once, give `ProofRuns`' agent-asked runs an `asker` (the prover's task id) passed through `_Holding`, write the tests, and update the taking-turns, provers and proofs concepts.
