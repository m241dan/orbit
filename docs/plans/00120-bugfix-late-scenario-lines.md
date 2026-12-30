---
type: plan
title: Late scenario lines requirements
status: done
date: 2026-12-30
---

# Late scenario lines requirements

The decisions for a hidden scenario line (plan 00112) that no writer would ever get.

## Goal

An approved scenario line proposed after the tasks it needs were queued gets a scenario writer's task of its own, once, so it's written rather than left `unwritten` for good.

Seen: scenario 32 was proposed after its only need, task 377, had already been queued. It was approved, its status `waiting`, its writing `unwritten` with no writes tried, and no writer would ever get it, since a phase's writer (`ScenarioWriting.queue_phase`) is queued only as its phase's tasks are, for the lines that name them then.

## Decisions

1. The phase's rule stays as it is: `queue_phase` lists every live line naming one of the phase's tasks, approved or not, under the same prompt; over listing only approved lines there: a writer starts on a draft line so it's ready when the owner approves it.
2. A line is late (`find_late_lines` in `orbit.agent.domain.scenario_writing`) when it's approved, not retired, `unwritten` with no writes tried, never marked `listed`, every need is a task on the board that's no longer a draft, so every need was queued before the line was proposed, and no scenario writer's task on the board, in any status, lists it; over reading proposal times: a line whose needs were queued in the same phase is listed by that phase's writer, and so is never late.
3. A writer's task carries a line when its prompt lists it as `- S<id>:`, matched by `is_listing_line` beside `word_writer_prompt`, which writes that form, so the format is written once, and a second call at once finds the first task carrying the line and queues none. The board alone doesn't record which lines were handed out, since removing a task deletes it, so every line a writer's task lists, by the phase path and the late path alike, is also marked on the stored scenario as `listing = listed` (`Scenarios.mark_listed`, `find_unmarked_lines`), and a marked line is never late; over reading the board alone: removing a writer's task would queue its lines again at the next approval, proposal or reread, leaving retiring the line the only way out.
4. `ScenarioWriting.queue_late_lines` queues one writer's task for all the late lines, titled `Write hidden scenarios S<id>, …`, its prompt from `word_writer_prompt` with those lines and their needs' tasks; with the writer role missing or disabled it queues nothing. Over one task per line: one writer reads the plan once for them all.
5. It's called when a line is approved, when a line is proposed, and when the host opens or rereads a session's scenarios, so a line already stored this way is picked up after a redeploy; a read-only or closing host queues none, and taking the repository over rereads the scenarios and queues it then. Over queuing on every board change: these three moments are when a line can become late.
6. A line a writer already has, a retired line and an unapproved line are left alone; repairs, the write cap and scenarios started from proofs are unchanged.

## Interface and scenarios

This plan declares no interface and has no hidden scenarios.

## How it will be built

1. One task: `find_late_lines` and `is_listing_line` with their table of cases, `ScenarioWriting.queue_late_lines`, its calls from the workspace host on approval, proposal and opening, and this record.
