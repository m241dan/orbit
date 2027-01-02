---
type: concept
title: The auto depth
description: The planner's auto depth, where you prompt once and steer after, it asks only for the goal's definition of done, proposes its tasks in the same turn, in phases, and orbit accepts and runs them, carrying on turns cut off by limits or outages, waking the planner as each phase ends until it marks the goal done, which ends once the goal's approved scenarios pass, or auto stops a runaway run.
covers:
  - src/orbit/agent/external/instructions/planner-auto.md
  - src/orbit/agent/domain/autopilot.py
  - src/orbit/agent/application/autopilot.py
  - src/orbit/agent/application/session_state.py
---

# The auto depth

At the `auto` depth you prompt once, and your later messages steer. It's one of the planner's
depths (see [How deep the planner asks](depth.md)): set it as `[roles.planner] depth = "auto"`,
or pick it for the session with `ctrl+e`, whose picker offers it after `product`. Its text is
`planner-auto.md`, which the planner is told after its instructions as with every depth.

At `auto` the planner:

- asks no questions and waits for no confirmation, with one exception: when your first message
  for a goal doesn't say how you'll tell it's done, it asks exactly one question first, the
  definition of done, with its own proposed definition as the recommendation, worded so "yes"
  accepts it. Then it asks nothing more. A goal that states its definition of done is planned
  straight away;
- settles every question and edge case it would have asked with the option it would recommend,
  preferring the least destructive;
- posts no requirements or outline for confirmation: once it has nothing left to settle, it
  proposes the tasks in the same turn, and the plan's record lists every decision and the
  definition of done;
- plans a large goal in phases, proposing only the first phase's tasks, and plans the next phase,
  checks the goal against its definition of done, or handles the tasks that failed, as it hears
  what landed;
- ends each turn with one line listing the decisions it made, and names there what can't be done
  without you, as it never bypasses a refusal or a limit.

## Accepting and running its drafts

When a planner turn you prompted ends, orbit acts on the drafts it proposed in that turn, once,
in the backend, however many frontends view the session, if the depth in effect then is `auto`:

- A turn that completed has its drafts accepted, those still drafts: one you accepted, edited or
  removed during the turn is skipped, and drafts from earlier turns stay drafts, so a depth
  changed to `auto` mid-conversation accepts only the next completed turn's. Then the work lane
  starts as `ctrl+r` starts it, saying `Accepted 2 tasks and started the run.`; while a run is
  going they join it (`Accepted 2 tasks; they join the run going.`), and while the lane is paused
  for a usage limit or an outage the run starts on its own timer (`Accepted 2 tasks; they run
  when the pause ends.`). A read-only orbit queues the run as it queues `ctrl+r`'s (`Accepted 2
  tasks; they run once this orbit owns the repository.`).
- A turn that ended `cancelled`, `max_steps` or `error` accepts nothing, and says so: `The
  planner's turn ended (error), so its 2 drafts weren't accepted.` A turn cut off by a usage
  limit or an API outage is the exception: it carries on, as below.
- A turn with no drafts left starts nothing and says nothing.

Accepting and starting go the way the `AcceptTask` and `RunTasks` commands go, so their refusals
apply: in a halted session, or with a disabled role, the refusal's message is a notice, and the
drafts not accepted stay drafts. Each draft is checked again just before it's accepted, so one
you accept, edit or remove while orbit is accepting the others is skipped. A refusal after some
were accepted still counts them, and the run still starts for them: `Accepted 1 task and started
the run. The others weren't accepted: …`; a refused run is said with the drafts accepted before
it: `Accepted 2 tasks, but the run didn't start: …`. The planner's turn hearing the replies to its consultations
accepts its drafts as a message turn does, so an `auto` planner that consults and carries on still
runs what it proposes once the replies arrive. The planner's turns answering a consultation asked
of it, and other conversational roles' turns, accept nothing, and at every other depth, including
`autonomous`, drafts are only ever accepted by hand (or, for `orbit overview`, by the overview).
The rules are `orbit.agent.domain.autopilot`'s, and `Autopilot`, in
`orbit.agent.application.autopilot`, carries them out as each turn ends.

## Carrying on after a limit or an outage

A turn you prompted that ends in error at its runtime's usage limit, or with its API not
answering, as the planner's launcher tells the error, accepts nothing yet. It waits, as runs do
(see [Pauses](../tasks/pauses.md)): until the limit resets, by the rule runs use, or on the runs'
outage backoff, which it shares, so a planner outage counts in a row with the runs' and a second
waits 5 minutes after a first's 2. A planner turn that completes heard from its runtime's API, so
the backoff starts over, as when a run finishes: the next outage, the planner's or a run's, waits 2
minutes again; a turn that fails without such a stop leaves the backoff as it is. Orbit says `The planner hit Claude's usage limit; it carries on
by itself at Wed 21 Oct 18:01 UTC.`, or `Claude's API isn't answering; the planner carries on by
itself at …`, naming the runtime. When the wait ends it says `The planner is carrying on now.`
and starts a planner turn in the same conversation, at the end of the planner's line and with
its role's settings, on `Your last turn was cut off by the usage limit; carry on from where you
stopped.` (or `by an API outage`); in a halted session that turn waits for the halt to lift.

The cut-off turns' drafts that are still drafts are remembered, and accepted, with the drafts
of the turn that completes, before the run starts; a turn carrying on that's cut off again waits
again, in place of the wait before. Meanwhile there's one wait at a time, and:

- a planner turn that ends without being cut off, such as the turn hearing the replies to its
  consultations, ends the wait: it accepts the remembered drafts if it completes, or leaves
  them if it fails, and nothing carries on after it. If the wait had already ended while that
  turn ran, or during a halt, so the carry-on turn is waiting in the planner's line, that turn
  is dropped too, and orbit, having said `The planner is carrying on now.`, says `The planner
  won't carry on after all: a turn of its ended first.`; the messages and other turns waiting
  stay. A turn cut off again drops nothing, and waits again in place of the wait before;
- a message to the planner cancels the wait, and runs now; its turn takes up the cut-off turns
  as the turn carrying them on would: when it completes it accepts the remembered drafts and,
  if a cut-off turn called `finish_goal`, marks the goal done with its held summary, unless it
  calls `finish_goal` itself. The drafts and the summary always go together: what keeps one
  keeps the other, and what drops one drops the other;
- `ctrl+s` stops the run as ever, and cancels the wait: `The planner won't carry on by itself.`;
  the remembered drafts and held summary stay, as after a message;
- `ctrl+x` ends the wait as a cancelled turn, which accepts nothing and says so; once the wait
  has ended, neither `ctrl+s` nor `ctrl+x` says anything of it, and the remembered drafts and
  held summary stay for the next planner turn that completes;
- a halt that stops the turns drops a carry-on turn waiting in the planner's line with the
  rest of the line, saying nothing more; the remembered drafts and held summary stay, as after a
  message, and the next planner turn that completes, such as a wake-up's or one answering your
  message, takes them up;
- resetting the planner's conversation ends the wait and drops the remembered drafts and the
  held summary, along
  with a carry-on turn already waiting for the planner's lane, such as behind another role's
  turn in it, so nothing carries on the discarded conversation's turn in the fresh one; it's
  dropped as the reset starts, so the lane freeing while the reset is under way starts it on
  neither conversation; the messages and other turns waiting stay, and start after the reset,
  in their places; resetting another role's
  conversation leaves the wait as it is;
- switching sessions or quitting drops the wait, as runs' waits are dropped, and saves the
  remembered drafts and the held summary with the session (see [Switching sessions and
  quitting](#switching-sessions-and-quitting)); changing the depth away from `auto` drops the
  wait, the remembered drafts and the held summary.

At every other depth a cut-off turn ends in error as before, and nothing carries on.

## Phases

Each `auto` turn that has drafts accepted arms a wake-up for the tasks it accepted; the tasks a
later turn accepts, such as one answering a steering message mid-phase, join them, and one
wake-up covers them all. Once every task on the board has ended, so none is pending, running or
verifying, and the session is idle, with nothing running in any lane, no review, no planner
turn and no verified work waiting on a merge hold, orbit wakes the planner. A scenario writer's
task is the exception: orbit queues one as an accept opens a phase, none for the tasks that later join it, unarmed, and neither
it waiting nor it running in its own lane holds the wake-up or the goal's end (see
[Hidden scenarios](../verification/scenarios.md#the-scenario-writer)). The fixes reviews
queue and the work a merge hold kept waiting land first, as they keep the session busy; a
wake-up due while a planner turn runs waits for that turn to end, and comes only if the session
is still idle then. While a turn cut off by a limit or an outage waits to carry on, its wait not
ended or the turn carrying it on waiting in the planner's line or running, the session going
idle decides nothing, neither a wake-up nor the goal's end nor a stop: the turn carrying it on
comes first, and the first idle after it ends decides as usual. The planner's seat says whether
that turn waits or runs, so once a halt drops it from the line, the first idle after the halt
lifts decides as usual too. The planner hears, in a turn of its own at the end of its line, as a
carried-on turn does:

`Phase 1 has finished. Landed: Add the flag; Document it. Failed: Add tests (Gave up: blocked).
Check the goal against its definition of done: plan the next phase, or call finish_goal if it's
done.`

Each task is named by its title, the first line of its prompt that isn't blank, stripped; a task that landed completed,
a completed task whose work still waits to merge is listed under `Waiting to merge:` rather than
`Landed:` (`word_phase`, given the waiting tasks' ids by `AutopilotParts.waiting`), though the
wake-up comes only once work on a merge hold has landed, and every other is failed, with its
reason, or its status without one. The `Landed`, `Waiting to merge` or `Failed`
part is left out when it's empty, and tasks removed from the list are left out. The phase count
starts at 1 with the first `auto` turn's tasks and goes up with each wake-up. The wake-up's
turn is an `auto` turn like any other: its drafts are accepted and run, and arm the next
wake-up; one that proposes nothing without marking the goal done stops auto (see [Stopping a
runaway run](#stopping-a-runaway-run)).

- `ctrl+s` disarms the wake-up; the next `auto` turn that accepts drafts arms it again, and the
  phase count carries on.
- Stopping the [batch](../batches/running-batches.md) the session runs in disarms the wake-up
  until the planner hears a message, such as the batch's resume: drafts accepted meanwhile, such
  as those of a planner turn running as the batch stopped, still run but arm nothing. The hold
  isn't saved, and nothing it kept from being armed is either.
- Changing the depth away from `auto` and resetting the planner's conversation forget the goal:
  nothing is armed, and phases count from 1 again. Switching sessions and quitting save it with
  the session instead.

### Ending the goal

The planner marks the goal done with `finish_goal(summary)` (see [The planner's
drafts](drafts.md)), in a turn that completes. A turn that calls it and ends `cancelled`,
`max_steps` or `error` marks nothing, as its drafts aren't accepted; one cut off by a usage
limit or an outage holds the summary, with its drafts, until the next planner turn that isn't
cut off ends, the turn carrying it on or one answering your message, which marks the goal done
if it completes and drops the summary otherwise. From then on orbit doesn't wake it. Once
the session is idle, with the drafts accepted from the same turn run and ended, orbit says `Auto: the goal is done after 2
phases.`, followed by the summary, and publishes `AutoEnded(outcome="done", phases=2,
summary=…)` to the connections viewing the session (see [Conversations](../protocol/conversations.md)).
The phases counted include the one the done turn's own drafts make. A message to the planner
after it marked the goal done starts a new goal: the pending end is dropped, and phases count
from 1 again.

#### Holding the goal open on its scenarios

The goal remembers every task auto accepted for it, across its phases (`Goal.delivered`): its
[hidden scenarios](../verification/scenarios.md) are the approved, unretired ones that need at
least one of them (`find_goal_scenarios`); drafts hold nothing. `finish_goal` answers from them
(`decide_finish_goal`):

- while one of them needs a task that ended without landing, still on the board with a final
  status and no landed work (`find_blocking_need`, the rule a scenario's `blocked_by` comes
  from), the call is refused, `S1 covers task 4, which didn't land; deal with that task before
  finishing the goal.`, and the goal isn't marked done;
- while some don't pass yet, the goal is marked done and the reply names them: `Marked the goal
  done. Orbit keeps it open until these approved scenarios pass: S1 (A late login is refused).`;
- with none waiting, the reply is `Marked the goal done.` as before.

Once the session is idle, a goal marked done ends only when every one of its scenarios passes,
with the planner's summary and no further planner turn. Until then idle decides nothing: no
wake-up, no phase counted. While the goal is held open, each change to a scenario and the end of
each `scenarios` run decide afresh (`Autopilot.note_scenarios`, wired in `WorkspaceHost`), so the
goal ends as soon as the last one passes. A scenario a run is going or due for, or whose command
is being read to run, isn't judged yet (`ScenarioRuns.running`). One that can't get a result stops
auto instead of holding the goal without end (`find_stuck_scenarios`):

- it needs a task that ended without landing (`error`, `gave_up`, `unverified`, `cancelled`, or
  completed with no landed work), as a draft of the done turn accepted after `finish_goal` was
  answered may, by the same `find_blocking_need` rule: `covers task 5, which didn't land`;
- an arbiter's question waits for your answer: `waits for your answer`;
- it fails after as many fixes as `fallback_fixes` allows, with no arbiter or fix going for it:
  `still fails after 3 fixes`;
- it doesn't pass after three writes, with no repair going: `couldn't be written in 3 tries`;
- it has no files, with no `scenario-writer` task going: `was never written`;
- its last `STUCK_RUNS` (3) runs or more in a row gave no result, as the count kept with it
  says (`Scenario.unrecorded`: a failure still to confirm, a changed version, a failed save, a
  step killed, unprepared or unable to start, or a run never sent to a set, its commands unread
  or no set to run them), with no writer, repair, arbiter or fix going for it: `gave no result
  in its last 3 runs`. The count outlives a restart, and a run that leaves a scenario killed,
  unprepared or unsent below `STUCK_RUNS` fires one more run for it, fired again when the
  session's scenarios open after a restart if it was lost, so auto never waits on a run nothing
  would fire again. A scenario merely waiting between steps, its failure just
  confirmed and its arbiter not yet queued, or reopened as its fix lands and its rerun not yet
  fired, isn't stuck.

Orbit then says `Auto stopped: approved scenarios can't pass: S1 (A late login is refused) still
fails after 3 fixes. Send a message to carry on.` and publishes `AutoEnded` with the outcome
`scenarios_stuck`. A stop keeps the tasks the goal delivered, so the goal a message carries on
is still held by its scenarios; the goal's end, or a message after it, forgets them. Approving a
scenario's title after the goal ended queues its fix as an ordinary task and doesn't open the
goal again. In a [batch](../batches/running-batches.md), a stage's or app's goal ends the same
way, once its approved scenarios pass.

### Stopping a runaway run

Auto stops instead of waking the planner in three cases, besides a goal marked done whose
scenarios can't pass (see [Holding the goal open on its
scenarios](#holding-the-goal-open-on-its-scenarios)) and a planner turn that fails:

- Ten phases in a row have finished with no message from you: once the 10th phase's tasks have
  ended and the session is idle, orbit says `Auto stopped after 10 phases without a message from
  you; send one to carry on.` Each message to the planner starts the count in a row afresh, so
  after a message at phase 6 the cap comes at phase 16.
- A phase landed nothing: every task auto accepted for it ended without landing, as it failed
  verification, gave up, failed or was stopped. Orbit says `Auto stopped: phase 2 landed nothing;
  send a message to carry on.` A phase where some tasks landed and others failed wakes the planner
  as usual, with its `Failed` list.
- A wake-up turn completed with no drafts and without calling `finish_goal`: `Auto stopped: the
  planner planned nothing more without saying the goal is done.` A turn you prompted that
  completes with no drafts still just starts nothing; a wake-up turn cut off by a limit or an
  outage is judged by the turn carrying it on; and one that ends with a consultation unanswered, or
  its reply still to hear, is judged by the turn hearing the last reply, which
  `ConversationSeats.is_awaiting_reply` tells.

A planner turn that ends in an error that isn't a usage limit or an outage, on Claude or Kiro
alike, whether you prompted it or orbit woke it, also stops auto, at once rather than once the
session is idle (`end_turn`): orbit says its drafts weren't accepted, then `Auto stopped: the
planner's turn failed (Kiro couldn't connect to orbit's MCP server at …: fetch failed). Send a
message to carry on.`, and publishes `AutoEnded` with the outcome `planner_failed` and the error
as its `reason`, made one line, cleaned of bearer tokens and known secrets and cut to 500
characters (`word_planner_failure`, `LONGEST_PLANNER_FAILURE`). A turn cut off by a usage limit
or an outage still waits and carries on, and a turn you cancel isn't an error. Only a live goal
not yet marked done stops this way: once the planner has called `finish_goal`, a later turn
that fails, such as one hearing a consultation's reply, leaves the goal to end as done once its
approved scenarios pass, and once auto has stopped or ended, a failing turn says nothing more
and publishes no second `AutoEnded`, until a message carries the goal on, even once the session
is switched away from and back or orbit restarts.

A goal marked done ends as done even if its last phase landed nothing. Each stop publishes
`AutoEnded` with its outcome, `phase_cap`, `nothing_landed`, `planned_nothing`,
`scenarios_stuck` or `planner_failed`, the phases so far and an empty summary, and nothing is armed, so orbit doesn't wake the planner again by
itself. A stop, like a goal ending as done, leaves the goal held as ended (`ENDED_GOAL`) until a
message, drafts accepted or `finish_goal` takes it up again. Your next message carries on: its
turn's drafts are accepted and run and arm the wake-up again, the phase count going on from
where it was and the count toward the cap starting afresh.
The cap, `MAX_PHASES`, is in `orbit.agent.domain.autopilot`.

### Telling you

The backend sends `AutoEnded` beside the notice to every connection viewing the session,
read-only ones included, and to no other. The notice is what the web app shows, in the
conversation; it accepts `AutoEnded` and takes no action on it. A frontend may tell its user
more from `AutoEnded`, as orbit-tui does with a toast wording the outcome: a goal done with its
summary, or a stop by its outcome, `phase_cap`, `nothing_landed`, `planned_nothing`,
`scenarios_stuck` or `planner_failed`, with its `reason`, or one a newer backend names.

## Switching sessions and quitting

The goal is saved with the session, as its record's `autopilot` (see [What a session
holds](../sessions/what-a-session-holds.md)): the phase count and the count toward the cap, the
tasks the wake-up waits for, the tasks the goal delivered, whether the planner marked the goal
done, whether the goal has ended, by a stop or as done (`hold`), and the cut-off turns' drafts
and held summary. A stop leaves nothing armed, so a session saved after auto stopped
reopens stopped, and its goal stays ended, through the session closing, reopening and running,
until a message, drafts accepted or `finish_goal` takes it up again (`hold_goal` and
`find_reopened_hold` in `orbit.agent.domain.autopilot`). A wake-up stopped to wait for a message
(`stop_goal`, as `orbit batch stop` does) isn't kept that way: the reopened session holds it, as
any other goal, until the session runs. The session is saved after each `auto` planner turn, after each change the
session going idle makes to the goal (a wake-up, a goal done, auto stopping), after `ctrl+s`
disarms the wake-up, and as it's switched away from or orbit quits, once the work has stopped;
at any other depth there's no goal, and nothing is saved for it. So a goal that ended as the
session went idle reopens ended, and doesn't end again.

Reopening the session starts nothing, as with runs: the wake-up is held until the session runs
again, by `ctrl+r`, by an `auto` turn, such as one answering your message, having drafts
accepted, or by a run Orbit starts itself, such as the rerun once a usage limit, an outage or a
habitat's pause lifts; a goal marked done is held the same, or until the planner calls
`finish_goal` again. Once it runs and goes idle with the tasks the
wake-up waits for ended, the wake-up comes as it would have, counting on from the saved phases:
`Phase 2 has finished. …`. A task the wake-up waited for that's since been removed counts as
ended. A wait to carry on a cut-off turn isn't saved: the next planner turn that completes, such
as one answering your message, accepts the remembered drafts.

The [auto depth plan](../plans/00056-feature-auto-depth.md) records the requirements.
