---
type: plan
title: Pair check place requirements
status: in-progress
date: 2026-12-27
---

# Pair check place requirements

The decisions for fixing a pair's integration check that can wait forever, because its first side holds a check slot and container memory while its second side still waits for its own. Planned from the bug report `.orbit/uploads/2026-12-27-pair-check-hang.md`; what it settles is restated here.

## Goal

A pair's integration check never waits on itself, or on another pair, for check slots or container memory: with `max_checks = 1` one pair finishes; with `max_checks = 2` two pairs checked at once both finish; with no slot limit and memory for exactly two containers two pairs both finish; and a pair larger than the whole capacity runs alone.

## Cause

`PairLandings._check` (`orbit.agent.application.pair_landings`) enters both sides with `PairLane.enter_pod_side`, provider then consumer, keeping both until the check ends. Each side's `PairParking.enter_pod_side` calls `CheckSeat.hold`, which takes one container's memory and then one check slot. So the first side holds a slot and memory while the second waits for its own: with `max_checks = 1` a pair waits for itself; with `max_checks = 2` two pairs each hold one slot and wait for the other's; with no slot limit and memory for two containers two pairs do the same with memory. It also breaks plan 00110's decision 2, that nothing holds a slot while it waits for memory.

## Behaviour

1. A pair's check takes its place once, before either side enters the pod: the memory of both sides' containers as one hold, then one check slot, both kept until the check ends, however it ends; over one hold per side (the bug) and over taking both sides' holds in a fixed order (two pairs could still each hold memory or a slot the other needs).
2. This replaces plan 00086's decision 12, "one check slot per side and the container memory for both": a pair's check holds one check slot for the pair, and the memory of both containers; over keeping a slot per side: two slots taken one by one is what deadlocks, and taking two at once would need a new kind of hold in `Slots`.
3. The memory held is the sum of each side's container limit (its workspace's `[habitats] memory_mb`, as its `CheckSeat.limit` says); a side with no limit adds nothing, and with neither limited no memory is held; over holding the larger of the two: both containers run at once.
4. A pair whose summed memory exceeds the runner's whole capacity still runs, alone, once nothing else holds memory, as `can_take_memory` already lets one oversized hold through; over refusing it: a pair the capacity can't fit at once would never run.
5. `PairParking.enter_pod_side` takes no slot and no memory of its own any more: it holds its image and makes the copy of the work, as before.

## Failure

6. A wait that is cancelled, as when the pair's check is stopped or orbit closes, gives back everything it held, memory and slot, as does a check cancelled while it runs.
7. Removing the provider's workspace, or switching its session, while the pair waits drops the wait, and the check ends refused as for a side that isn't served (`word_side_gone`, the same `IntegrationFailed` at `POD_START` a missing side gives today), so the pair goes back to working rather than being stuck; over letting the drop end the job cancelled: the pair would stay `integrating` with nothing to move it.
8. Removing the consumer's workspace while the pair waits doesn't end the wait; once the place is granted, entering the consumer's side finds it gone and the check ends refused the same way, giving the place back at once; over dropping from both groups: the hold has one owner, and the outcome is the same a moment later.
9. A side whose workspace isn't served, or that runs no steps in containers, is refused before anything is waited for, as today, with `word_side_gone` or `word_no_pod_side`.

## Interactions

10. The wait shows on the provider's task row, as one memory wait (`waiting_for_memory`, needing the summed memory) and then one place in the check slots' line, asked for as the provider's task id; the consumer's row shows no wait; over showing it on both rows: one hold has one asker, and a second row would show a wait that isn't its own.
11. Memory before slot, first come first served, borrowing and `drop` all stay as `CheckSeat.hold` and `ContainerMemory` already do them; the pair's hold goes through the provider workspace's session `CheckSeat`, with its limit replaced by the summed memory.
12. `PROTOCOL_VERSION` stays at 7; nothing on the wire or in the session record changes.

## Done

13. Tests with the real `CheckSlots` and `ContainerMemory` driving `PairLandings`, each with a short timeout so the old code fails rather than hangs: one pair finishes with `max_checks = 1`; two pairs at once both finish with `max_checks = 2`; two pairs at once both finish with no slot limit and memory for exactly two containers; one pair finishes on a capacity smaller than two containers; while a pair waits for memory it holds no check slot; cancelling a pair's check while it waits, and while it runs, gives back all its memory and its slot. The first three fail on the code before the fix.

## How it will be built

1. Write this record.
2. Take the pair's place once in `PairLandings._check`: a new `PairLane.find_pod_seat()` returns a side's `CheckSeat` (none when it runs no steps in containers), a new Domain function `count_pod_memory` in `orbit.agent.domain.memory` sums the sides' limits, and `PairLandings` holds the provider's seat with that limit around entering both sides; `PairParking.enter_pod_side` stops holding a seat; the tests above; `docs/habitats/pairs.md` and `docs/tasks/taking-turns.md` updated; this record's status set to done.
