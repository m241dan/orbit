---
type: plan
title: Auto depth requirements
status: in-progress
date: 2026-11-28
---

# Auto depth requirements

The decisions and plan for a planner depth that works from one prompt: it plans, accepts and runs
its own tasks, and plans the next phase as each lands, until the goal is done.

## Goal

The planner proposes drafts and waits for you to accept them and press `ctrl+r`. The `autonomous`
depth already asks nothing, but only `orbit overview` uses it, and it accepts and runs the drafts
itself. A new depth, `auto`, makes the backend do that: you prompt once, the planner plans, orbit
accepts its tasks and runs them through the usual verification, landing and reviews, and as each
round lands the planner plans the next phase, until it says the goal is done. Later messages steer
it.

## Behaviour

1. One setting: a new planner depth, `auto`, offered in the `ctrl+e` picker; over a separate
   autopilot switch (its questions contradict prompt-once) and over reusing `autonomous` (which
   `orbit overview` accepts drafts for itself, and accepting a non-draft is refused).
   `autonomous` stays headless-only and unchanged.
2. Prompt once, then steer: at `auto` the planner asks nothing and waits for no confirmation,
   settles every question and edge case with the option it would recommend, preferring the least
   destructive, proposes the tasks in the same turn and closes with a line listing the decisions
   it made; later messages steer it. Over a summary before proposing (longer turns) and over a
   question for hard-to-undo choices (breaks no-approval).
3. Definition of done, the one question: when the first prompt doesn't say how you'll tell it's
   done, the planner asks exactly that before starting, with its own definition as the
   recommendation so "yes" accepts it, then asks nothing more; a prompt that states one is planned
   straight away. Over never asking (stops too early or runs on) and over also asking about
   hard-to-undo choices (more stops).
4. Accepting: when an `auto` turn completes, orbit accepts the drafts proposed in that turn and in
   the cut-off turns it resumed; over accepting each as it's proposed (it could run before the
   planner fixes it). Drafts from before, or from turns that failed otherwise, stay drafts; over
   every waiting draft.
5. Running: a completed `auto` turn that accepted drafts starts the work lane as `ctrl+r` does, or
   they join the run going; a turn with no drafts starts nothing. Over starting on any turn.
6. Paused lane: when the work lane is paused for a usage limit or outage, the drafts are accepted
   and the run starts on its own timer; over starting now (likely hits the limit again).
7. Failed turns: a turn ending cancelled, at its step limit or on an error that isn't a limit or
   outage accepts nothing, its drafts stay drafts, with a notice why; over running a possibly
   incomplete plan.
8. Limits resume: an `auto` turn cut off by a usage limit waits until the reset, by the rule runs
   use, and one cut off by an API outage waits on the runs' outage backoff; then it carries on in
   the same conversation with a note to carry on from where it stopped. Over sending the user's
   message again (duplicate drafts) and over a fresh conversation (loses context).
9. Phases: once every task the planner's auto turns accepted has ended and the session is idle,
   review fixes run and held work landed, orbit wakes the planner with a note listing what landed
   and what failed and why; it plans the next phase or says the goal is done. Over waking before
   the review fixes (duplicates them) and over waking only when asked (stops early). Failures are
   the planner's to handle: plan a fix, work around it, or name what it needs from you; over
   stopping at the first failure.
10. Ending: when the planner says the goal is done, orbit stops waking it and says `Auto: the goal
    is done after N phases.`
11. Stops: auto stops after 10 phases in a row with no message from you, after a phase that lands
    nothing, or after a wake-up turn that plans nothing without saying the goal is done; each with
    a notice naming why. Your next message carries on and resets the count. Over a cap alone or a
    no-progress check alone (each misses one runaway).
12. Telling you: a finish or a stop shows a toast and rings the terminal bell in every TUI viewing
    the session; over OSC 9/777 escapes (support varies) and `notify-send` (local only, an outside
    program).

## Edge cases

13. 1. A merge hold is on as a phase's tasks finish: no wake-up until the hold lifts, the held
       work lands and the session is idle.
    2. `ctrl+s` during a phase: the run stops and no wake-up is pending; your next message's
       completed turn starts the run again and arms the wake-up.
    3. A steering message mid-phase: the planner answers now, its drafts are accepted and join the
       run, and one wake-up comes once all of them and the phase's tasks are idle.
    4. A wake-up due while a planner turn runs: it waits for that turn to end and is sent only if
       the session is still idle.
    5. The depth changed away from `auto` mid-phase: no more accepting or waking; accepted tasks
       keep running; later drafts stay drafts.
    6. The depth changed to `auto` mid-conversation: the usual depth-change note; the next
       completed turn's drafts are accepted, not earlier ones.
    7. A turn, not a wake-up, completes with no drafts: nothing starts and no wake-up is pending.
    8. A wake-up turn proposes nothing and doesn't say done: auto stops, `Auto stopped: the
       planner planned nothing more without saying the goal is done.`
    9. A turn says done and proposes drafts: they're accepted and run, no further wake-up, and the
       done notice comes once they're idle.
    10. The 10-phase cap reached, or a phase that lands nothing: auto stops with a notice naming
        which; your next message carries on and resets the count.
    11. A message while a planner turn waits out a limit: the wait is cancelled and the message's
        turn runs now, waiting again if limited again; `ctrl+s` cancels the wait; `ctrl+x` ends
        it as a cancelled turn, accepting nothing.
    12. Switching sessions or quitting mid-phase: whether a wake-up is pending and the phase count
        are saved with the session; nothing starts on reopening; once it runs (`ctrl+r` or a
        message) and goes idle, the wake-up comes. Limit waits are dropped, as runs' are.
    13. Storage halted or a read-only orbit as a turn completes: accepting and starting go through
        the paths `AcceptTask` and `RunTasks` use, with their refusals or queueing; a refusal is a
        notice and the drafts stay drafts.
    14. Several TUIs view the session: the backend accepts and starts once; every TUI viewing it
        shows the toast and rings the bell.
    15. The first prompt states a definition of done: no question.

## Stored data

14. The `auto` depth, and the saved auto state, each bump the session format version; an older
    orbit can't open a session saved with them, as with `autonomous`.

## Decided for the user

15. Saying it's done is a `finish_goal(summary)` orbit tool, granted with `propose_task` as the
    draft tools are and refused in a role's `tools` like them, refused outside the planner at the
    `auto` depth (`finish_goal works only for the planner at the auto depth.`); its summary goes
    into the done notice. Over a marker in the reply (brittle).
16. The wake-up note tells the planner to check the goal against the definition of done agreed in
    the conversation and the plan record; orbit doesn't store the definition. Over a stored field
    just to quote it.
17. The TUIs react to a new event, `AutoEnded(outcome, phases, summary)`, its outcome `done`,
    `phase_cap`, `nothing_landed` or `planned_nothing`; over a flag on `Notice`.
18. The rules, what to accept, when to wake and when to stop, are Domain, in
    `orbit.agent.domain.autopilot`; the workflow is Application,
    `orbit.agent.application.autopilot.Autopilot`, called as every planner turn ends in
    `PlannerSeat._answer` and on the session's running-to-idle edge, accepting and running
    through `WorkCommands` and `WorkTurns` so their gates apply.
19. The concept `docs/planning/auto-depth.md` describes the depth and grows with each task.
20. Wording: `Accepted 3 tasks and started the run.`, or `Accepted 3 tasks; they run when the
    pause ends.`; the wake-up note `Phase 2 has finished. Landed: <titles>. Failed: <title>
    (<reason>). Check the goal against its definition of done: plan the next phase, or call
    finish_goal if it's done.`; stop notices in the same plain style.

## How it will be built

1. Write this record.
2. Add the `auto` planner depth: `auto` in `PlannerDepth`, `planner-auto.md` in `DEPTH_FILES`,
   offered by the depth picker, session format 37 with its fixture, the schema regenerated, and
   `docs/planning/auto-depth.md`.
3. Accept and run when an auto turn completes: `orbit.agent.domain.autopilot` and
   `orbit.agent.application.autopilot.Autopilot`, called at the end of `PlannerSeat._answer`.
4. Resume auto turns cut off by limits or outages: a planner wait in `Autopilot`, from
   `limit_resume_time` and `outage_resume_time`, cancelled by a message, `ctrl+s`, `ctrl+x`,
   switching sessions or a depth change.
5. Wake the planner for each phase: the idle edge, the phase note, the `FINISH_GOAL` tool
   (`finish_goal`) and the `AutoEnded` event with outcome `done`.
6. Stop runaway auto runs: the 10-phase cap, a phase landing nothing and a wake-up planning
   nothing, as `AutoEnded` outcomes `phase_cap`, `nothing_landed` and `planned_nothing`.
7. Save auto state with the session: the pending wake-up, the phase count and the cut-off turns'
   drafts, as `SessionRecord.autopilot`, session format 38 with its fixture.
8. Toast and bell on `AutoEnded` in the TUI, and set this record's `status: done`.

## Out of scope

- An autopilot switch at the questioning depths, and a config default for it.
- Desktop notifications beyond the terminal bell.
- Changing `autonomous` or `orbit overview`.
