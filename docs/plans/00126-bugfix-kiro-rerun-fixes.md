---
type: plan
title: Kiro rerun fixes requirements
status: done
date: 2027-01-01
---

# Kiro rerun fixes requirements

The requirements for fixing the faults the real Kiro run of 2027-01-01 found (Orbit at 25d98b6a7, `kiro-cli` 2.32.0), from the owner's notes `.orbit/uploads/2027-01-01-kiro-rerun-fixes.md`, and for recording the CPU each check step and agent turn uses; this record stands without them.

## Goal

Kiro's other models get as far as its automatic choice did: a failed tool call doesn't end a turn, the planner sees what has landed, and Orbit's own forwarder doesn't stop check reuse. Smaller faults and a gap in telemetry are closed too.

## Definition of done

- A failed Kiro tool call never ends a turn, whatever shape its output has.
- The planner sees the work that has landed, and the work waiting to merge, when it reviews a phase.
- Orbit's own Kiro forwarder never counts as a process an agent left running.
- Each fix lands with a test that failed before it; a fault whose test passes at the current code is reported as not real and skipped.

## Decisions

### Rules for every task

1. Each fault is confirmed in the code with a failing test before it's fixed; a fault that isn't real is reported and skipped.
2. No test uses a real Kiro login or contacts Kiro's service. A recording of a Kiro message holds nothing private: no server paths, account details, tokens or session ids.
3. `PROTOCOL_VERSION` stays at 7.

### The planner's checkout (phase 1)

4. The planner's checkout follows the coder's latest committed work, not the base's commit: the commit Orbit vouches for in the coder's tree, as `find_vouched_start` (`orbit.agent.application.run_mounts`) finds it, the tip of the work waiting to merge when any waits, else the base's commit. Uncommitted changes in the coder's checkout, and commits an agent made itself above the waiting work, stay out. The mirror already fetches the coder's published `refs/orbit/coder` and `refs/orbit/coder-head` under `refs/orbit/held/coder*`, so the checkout is made or moved at that commit from the mirror (over the base's commit: while a merge is held, the planner wouldn't see the work it's reviewing).
5. The first turn starts at the same commit, so a conversation opened during a hold sees the held work too. Before each later turn the checkout moves to it, keeping its path, so the conversation resumes in the same directory; it moves only between turns, never during one.
6. When moving the checkout fails, the turn runs on the checkout as it was, a notice says the planner's files may be out of date and why, and the next turn tries again (over failing the turn: the conversation would stop for a git hiccup).

Decisions 14 to 17 below complete this section.

### Kiro tool output (phase 1)

7. A `tool_call_update`'s `rawOutput` of any shape is taken: an object as today, text as it is, nothing as empty, and any other JSON value as JSON. A failed call is a finished call marked as an error, and the turn carries on.
8. An unexpected Kiro message's error always names its shape: key names and value types, no values, so the type of `rawOutput` can be read; the whole message goes to a log record only where content logs are on (`[telemetry] content_logs`), never to stderr or the stored error (over the 200-character cut: it hid the cause, and may hold values).

### The Kiro forwarder (phase 1)

9. The processes Orbit started for a Kiro turn's forwarder, and every process under them, are left out of the stray-process scan, identified by the process Orbit started and its descendants, never by program name, so an `nc` an agent started still counts.

### Credits (phase 2)

10. Credits Kiro reported before its turn crashed, failed to parse or was stopped are counted in Orbit's totals, as Claude's uncounted turns already are.
11. Such a turn's cost is marked incomplete on its span, `orbit.turn.usage_incomplete = true`, for Kiro and Claude alike (over a protocol field: frontends would need to show it, and the span is where cost is analysed).

### CPU seconds (phase 2)

12. Each check step's `orbit.verify.step` span and each agent turn's `orbit.agent.turn` span carries the CPU seconds its container used over it, the difference of the container cgroup's `cpu.stat` `usage_usec` between its start and end, read the way memory is read, in the attributes `orbit.verify.step.cpu_seconds` and `orbit.turn.cpu_seconds`, documented in `docs/telemetry/`.
13. When the CPU use can't be read, as from an older runner, the attribute is left off and the reason is noted on the span; the step or turn is unaffected.

### The planner's checkout, continued

14. When `orbit/coder` is behind the base, as after the owner's own commits, or conflicts with it: with nothing waiting to merge, the checkout follows the base; with work waiting, it follows the waiting work's tip as it stands, and nothing is merged in the planner's checkout. With no coder branch yet, nothing waits, so it follows the base.
15. Work parked off `orbit/coder`, a paired task's work parked for its pair or work set aside as refused, stays out: it isn't among the pieces waiting in the coder's tree, and nothing in the code gives a reason to show it.
16. The planner is told which tasks haven't landed. Before this plan it wasn't: a task whose work waits to merge is `completed` on the board, so `list_tasks` shows it as completed and the auto-depth wake-up's `word_phase` (`orbit.agent.domain.autopilot`) listed it under "Landed:". So each planner turn whose checkout holds waiting work carries one line naming the waiting tasks by id and title, and `word_phase` lists them under "Waiting to merge:" rather than "Landed:".
17. Only the planner and the other conversational roles whose workspace is the read-only `checkout` follow the coder's committed work. A role with a writable `copy`, such as the built-in `experimenter`, keeps its copy untouched between turns, so its experiments carry on from one turn to the next (over moving every conversational role's place: moving a kept copy would throw away or collide with the role's own changes).

## Declared interface

None: each fix is inside an adapter or a lane, pinned by its own tests, so this plan has no hidden scenarios.

## Scenarios

None.

## How it will be built

Phase 1: the faults.

1. Write this record.
2. Bring conversational roles' checkouts up to date before each turn (`_enter_place` in `orbit.agent.application.planner`, a move operation on the checkouts port).
3. Have read-only conversational checkouts follow the coder's committed work, keep copies untouched, and tell the planner what hasn't landed (`find_vouched_start`, `word_phase`); this rewrites the record.
4. Take a Kiro tool output of any shape (`_tool_output`, `_reports_error` in `orbit.agent.external.kiro_acp_updates`).
5. Name an unexpected Kiro message by its shape, logging it whole only with content logs on (`describe_json_shape` in a Domain module `orbit.agent.domain.json_shapes`).
6. Leave Orbit's own Kiro forwarder out of the stray-process scan.

Phase 2: smaller faults.

7. Count the credits of Kiro turns that don't finish, and mark them incomplete (`AttributeKey.TURN_USAGE_INCOMPLETE`).
8. Record CPU seconds on check step and agent turn spans (`AttributeKey.VERIFY_STEP_CPU_SECONDS`, `AttributeKey.TURN_CPU_SECONDS`), and mark this record done.

## Out of scope

- Judging how good each model is.
- Kiro's own waits.

## Deferred

- Whether a model committed to `.orbit/config.toml` should take effect without reopening the workspace: the owner checks it in a live session.
