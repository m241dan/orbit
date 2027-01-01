---
type: plan
title: Fewer repeated reviews requirements
status: in-progress
date: 2027-01-01
---

# Fewer repeated reviews requirements

The requirements for cutting the work reviews create without making reviewers less strict, from the owner's design `.orbit/uploads/2027-01-01-fewer-repeated-reviews.md` (checked against main at 25d98b6a7); this record stands without it.

## Goal

Each risky task says what should happen in the cases coders keep missing, coders can pass on a concern, small fixes from one review travel together, and finished work is reviewed while it waits to merge.

## Definition of done

- Every task that meets the case-table rule has a case table in its Done, whether the planner or a reviewer wrote it.
- Every concern a coder reports as it finishes is filed as a task or dismissed with a reason by that commit's review.
- One review files at most one task for its small test, docs and code-placement findings.
- A planned task whose work waits behind a merge hold gets its review as soon as its checks pass, and isn't reviewed again when it lands, unless its coder ran again in between.

## Why

In the habitats update's records (76 findings, 6 blocking): at least 7 of about 37 behaviour findings came from the task's own instructions, 3 of them blocking; about 14 came from work that moved and a feature that lost track of it; phase 2's ten tasks were all coded before its first review ended; 27 small fix tasks took about 3 hours; and four coders' closing messages named a gap or open decision that nothing passed on.

## Decisions

### Scope

1. Reviewers don't get less strict: the same findings, handled with less work (settled).
2. Phases 1 to 3 are built. A shared test for work that moves waits (settled).
3. No second agent checks the plan (settled): it would ask the case table's questions at the cost of a new role.
4. `PROTOCOL_VERSION` stays at 7; sessions and stores from before each step still open and keep all their data.

### Case tables (phase 1)

5. The planner's instructions (`src/orbit/agent/external/instructions/planner.md`, under "Done") give a task a case table when it stores something, waits for something, compares with the base branch, reads a file an agent wrote, or changes a message or who may use a tool. Each row gives the expected result, or "can't happen, because" and the reason, and the coder writes a test for each expected result. The rows: **Held or stacked** (the work waits behind a merge hold, or sits on work that does); **Fix chain** (a fix, or a fix of that fix, carries on from the work, also after the first task is removed from the board); **Base moved** (the base branch changes before the work lands; everywhere the prompt says "base", it names the commit it means); **Stopped at a wait** (the run is killed or cancelled, or Orbit restarts, at each point where the task waits); **Never comes** (what the task waits for never arrives, or the task is removed first); **Another user** (a second Orbit on the same machine, an older runner or app, a conversational role, or a workspace with the setting off); **Untrusted text** (the task reads something an agent wrote before anyone reviewed it).
6. In the same place: before proposing, look up the concept behind each row, and reread every "every", "only" and "never" in the task against the table; when a row contradicts a decision, change the decision in the plan record too.
7. The merge pass's instructions (`reviewer.md`, under "File") carry the same rule and rows for a fix that meets it. The existing rows for failure paths, wiring and benchmarks stay; a small task that doesn't meet the rule gets no table. Tests fail if the two files' lists differ.
8. Lesson 4 stays beside the "Fix chain" row: the planner fills in the row, the lesson reaches coders whose task has no table.

### Coders' concerns (phase 1)

9. A coder reports a concern as a line of its `complete_task` summary starting `Concern:`, one line each, when the finished work leaves a gap or its instructions look wrong (over the closing message: nothing reads it, and the summary's first line becomes a commit subject of about 60 characters). `coder.md`'s step 9 says so, and its last "Code" bullet points at the `Concern:` line, so there's one way to say it.
10. Concern lines are read the way `find_interface_changes` reads `Interface changed:` lines, by one shared rule.
11. A commit's concerns are shown to its lens reviewers, and to its merge pass as findings of the review, as the coder's claim to check and not as a fact; the merge pass files or dismisses each one as it does a finding.
12. A commit with a concern gets a merge pass even when no lens reviewer found anything.
13. Concerns are kept with work that waits behind a hold or is parked for its pair, as `interface_changes` are, so they outlive a restart; the session format version is raised with its fixture.
14. Concerns stay out of the commit message, so an unfixed problem isn't published with the code.
15. The planner doesn't get concerns: the review already files or dismisses what it's given.

### Small fixes (phase 2)

16. A small fix is a finding that isn't blocking and whose fix changes no behaviour: tests, docs, or moving a rule to its right place. A bug still travels with the test that would have caught it (proposed).
17. The merge pass puts all of one review's small findings into one task, with a Where, Change and Done entry for each, naming every finding it covers in `findings`. A test or docs finding about a bug goes with that bug; a blocking finding never goes into the small-fix task. "Keep each task as small as it logically can be" stays for findings that change behaviour. The limit on tasks per review, the proof rules, and that every finding is filed or dismissed stay.
18. Small fixes are grouped only within one review, not across reviews (assumption: grouping across commits would need Orbit to hold findings back).
19. When one part of a grouped fix fails, the whole task goes through the usual retries (assumption: no new way to split a task).

### Reviewing held work (phase 3)

20. Work of planned tasks and tasks the owner adds (origin `planner` or `manual`) held behind a merge hold is reviewed as soon as it's committed waiting: `WorkLane._commit_waiting` asks the review lane to book the commit's review at the held commit. Batches of fixes are still reviewed after they land (proposed: a batch's review reruns proofs on landed code).
21. Booking held work fires only the triggers the `review-rounds` guard covers; every other `task_landed` trigger, such as Orbit's `scenarios` set, waits for the landing. On landing, everything `ReviewLane.landed` does today happens except booking that review again: the landing is counted, findings are marked fixed and the remaining triggers fire.
22. Which held work has had its review booked is saved on `SavedWaiting`, with the session format version raised and its fixture; work saved before has none, so it's reviewed when it lands.
23. Held work isn't reviewed again after a rebase (assumption: the checks run again, and conflicting work doesn't land).
24. Held work dropped after its review: its queued fixes run, find nothing to fix and give up (assumption: no new rule).
25. Paired work isn't reviewed early: it's reviewed when it lands, as today (assumption: its hold is a different kind).
26. Held work that leaves the waiting list to run again because its recipe's base moved (`_ask_for_held_rebase`) loses its booking, and the rerun's commit is reviewed as new work (assumption). Work that only waits its turn to ask stays listed and keeps its booking.
27. Reviewers and provers read the held commit through the mirror, which fetches `refs/orbit/coder*`; when a landing rebased the work before a queued review started and the old commit can't be found, that review reads the landed commit.
28. A fix for held work is placed as today, its coder starting on top of the held work; a blocking finding on held work adds its hold as it does for landed work.

### Decided for you

29. A summary's commit subject is its first line that isn't a `Concern:` line, so a summary opening with a concern still gets a real subject (over the first line as is: it would publish the concern).
30. At most 5 concerns are kept per task, in order, duplicates across its claims dropped, each cut to 500 characters with the ellipsis; a `Concern:` line with nothing after it is ignored (over no limit: agent-written text reaches every lens prompt).
31. Concerns ride on the review job: `CommitReview.concerns` and `BatchReview.concerns`, each a tuple of `Concern(task, text)`, a batch gathering its landed tasks' concerns (over reading them again from elsewhere: nothing else keeps the summary).
32. Lens reviewers see concerns through a new `{concerns}` template variable of the `task_landed` event, placed in the shipped `lens-review.md`; a project's own template without it shows none.
33. In the review's group, each concern becomes a finding reported by `coder`, severity `normal`, no kind, its title the concern and its body saying it's the coder's claim to check, reported in the coder's task; numbered before the lenses' findings. It's never proved (its reporter isn't a provable lens), never blocking, and gets no lens verdict.
34. A landing that books no lens at all (reviews paused, lens roles disabled, `--no-review`) drops its concerns with the review, as it would drop findings.

## Declared interface

Orbit comes up as a started `ControlPlane` over the workspace host, with a proven habitat: `session_for(*scripts, reviewers=(), usage=None, **options) -> tuple[WorkspaceHost, FakeHost, ScriptedLauncher]` (`tests/agent_fakes.py`) builds the host, its agents playing `scripts`, from `prove_habitat(workspace_id, config, files) -> HabitatRecord` (`tests/habitat_path.py`); `served(host, usage=None, parts=None) -> ControlPlane` puts the control plane around it; `await plane.start()` opens its sessions before any command and `await plane.close()` brings it down; `greet(session)`, `send(session, command)` and `payloads(session)` attach a frontend, send commands and read its events. A restart is `await plane.close()` followed by a new host and control plane built the same way over the same state and config directories, and `await plane.start()`.

What scenarios call: the commands `AddTask(task)` and `ReleaseHold`; a coder agent's `complete_task(summary)` tool call; a merge pass's `suggest_task(title, prompt, findings, severity)` and `dismiss_finding(finding, reason)`; and the events `TaskListChanged`/`TaskChanged`, reading each `TaskState`'s `origin`, `task.role`, `task.prompt` and `findings` (`FindingState.lens`, `title`, `outcome`), the session state's `merge_holds` and `waiting_to_merge`, and `TaskMerged`.

## Scenarios

- **A coder's concern reaches its commit's merge pass**: Given a coder task whose `complete_task` summary carries a `Concern:` line and lens reviewers that report nothing, When its work lands and its lens reviews end, Then a merge pass is queued whose prompt lists the concern as a finding from coder.
- **Lens reviewers see the concern**: Given a coder task whose summary carries a `Concern:` line, When its work lands, Then each lens review queued for its commit carries the concern in its prompt.
- **A summary without concerns works as today**: Given a coder task whose summary has no `Concern:` line and lens reviewers that report nothing, When its review ends, Then no merge pass is queued.
- **A concern outlives a hold and a restart**: Given a coder task with a `Concern:` line whose work waits behind a merge hold, When Orbit restarts and the hold lifts, Then the merge pass of its review lists the concern.
- **One task fixes three small findings**: Given a merge pass that files one task naming three findings, When that task lands, Then all three findings are recorded fixed.
- **Held work is reviewed while it waits**: Given a planner task whose verified work waits behind a merge hold, When its work is committed waiting, Then its lens reviews are queued before the hold lifts, and none are added when it lands.
- **Nothing is reviewed twice after a restart**: Given held work whose review was booked, When Orbit restarts and the hold then lifts, Then its landing queues no second lens review.
- **Without a hold, reviews come at the landing**: Given no merge hold, When a planner task's work lands, Then its lens reviews are queued at the landing, as before.

## How it will be built

Phase 1: name the risky cases, and pass on coders' concerns.

1. Write this record.
2. Add the case table to the planner's and the merge pass's instructions.
3. Read `Concern:` lines and show them to lens reviewers: `find_concerns` and `CONCERN` in a shared `orbit.agent.domain.summary_lines` module beside `find_marked_lines`, `Concern` and the `concerns` fields on `CommitReview`/`BatchReview`, `ReviewLane.landed(..., concerns)`, the `{concerns}` variable.
4. Keep concerns with held and parked work: `SavedWaiting.concerns`, `SavedParked.concerns`.
5. Have the merge pass file or dismiss each concern: concern findings reported by `coder` (`CONCERN_REPORTER`).

Phase 2: one task for a review's small fixes.

6. Tell the merge pass to group a review's small findings into one task.

Phase 3: review held work while it waits.

7. Book the review of held planned work as it's committed waiting, and skip it at the landing (`SavedWaiting.reviewed`, `ReviewLane.held`).
8. Drop a held piece's booking when its task runs again, and cover dropped held work and blocking findings on held work.
9. Mark this record done.

## Out of scope

- Loosening reviewers, their limits or the number of review rounds.
- New lessons.
- Grouping fixes across reviews, a shared test for work that moves, and a second agent that checks plans.
- Lifting a merge hold without a verdict or the owner.

## Deferred

- The owner reads the design's "Verify in a live session" figures: whether tables are filled in with care, whether the shared test is needed, whether concerns are worth reading, whether small fixes are grouped, and whether fewer problems get through.
