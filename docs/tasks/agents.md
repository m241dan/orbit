---
type: concept
title: How an agent runs a task
description: The fresh agent each task gets, the calls it makes to orbit from get_task to complete_task, and the edge cases of calls out of order.
covers:
  - src/orbit/agent/domain/agent_task.py
  - src/orbit/agent/application/agent_run.py
  - src/orbit/agent/domain/self_check.py
---

# How an agent runs a task

`ctrl+r` runs the tasks one after another (see [Running the task list](runs.md)), each through a
fresh **agent**: a new session of its role's [runtime](../configuration/runtime.md), connected to
orbit's MCP server, so tasks don't share context with each other or with the planner.
With no task checks configured, it runs them all the same, and their work lands unverified (see
[Verification steps](../verification/steps.md#without-task-checks)). The agent is told only who it
is (`agent-1`, `agent-2`, …) and to fetch its task:

1. It calls orbit's `get_task` tool and gets the task's prompt, followed, for a task filed to fix
   a proven finding or a fallback fix of one, by the proofs it carries (see
   [Finding proofs](../reviews/proofs.md#carried-by-the-fix-task)).
2. When it thinks it's done, it calls `complete_task` with a one-line summary. Orbit runs the
   verification steps while that call waits, and replies with the result.
3. If a step failed, the reply quotes the start and end of its output and asks the same agent to
   fix the cause without weakening the check, then call `complete_task` again. The row shows
   `fix 1/5`, `fix 2/5`, … (see [Fixing failed checks](../verification/fixes.md)).
4. Once verification passes, the agent is told to stop. It gets a few seconds to exit on its own
   before orbit stops it.

`get_task`'s reply names the steps that will verify the agent's work, the spec steps `Spec lint`
and `Spec tests` first when its task has them (see
[Finding proofs](../reviews/proofs.md#spec-lint-and-spec-tests)). An agent may also run a
single step itself with `run_check` (up to 20 times per task), which replies with the step's output
if it failed and just its last line if it passed. Called with no step, or an empty one, `run_check`
runs every check verification would run now, its spec steps then the task checks in config order, stopping at the first that doesn't
pass, as one of those 20 runs, and replies with each step's result and `<step>: not run` for each
after the stop (see [Verification steps](../verification/steps.md#steps-for-some-paths)); in a
workspace `[habitats] pod_commands` lists, run a command line with `run_command`, which takes
turns with `run_check` (see
[Running commands in a Forge pod](../runtimes/role-tools.md#running-commands-in-a-forge-pod));
note what it's doing with `report_progress`; or
call `give_up` with a reason when the task can't be done. Every list of step names an agent sees,
in `get_task`'s reply and in `run_check`'s refusal of a name that isn't a step (`No step by that
name; the steps are: …`), quotes each name in backticks (`` `Ruff lint`, `Unit tests` ``), so a
name with a comma in it still reads as one name. When the agent may run checks, the reply also
tells it to run single checks with `run_check`, naming one, while it works, and to make a
`run_check` with no step its last call before `complete_task`, telling it that this runs every
check verification would run, in order, as one run, and that orbit then counts those passes and
doesn't run those checks again: only an unbroken, ordered run at the end shows the passes belong
to the work being verified. Verification then reuses them, showing each such step reused (see
[Reused steps](../verification/steps.md#reused-steps)). A fix reply to such an agent asks it to
run the failed step with `run_check` once it's fixed it, then `run_check` with no step, then
`complete_task` again; when the failed step is one `run_check` doesn't run, such as Orbit's
refusal of a spec folder change or a carried proof (see
[Finding proofs](../reviews/proofs.md#verifying-a-claim)), it asks only for `complete_task`
again.

## Checking its own work

An agent granted `check_my_work` (the coder is) can call it, with no arguments, for what to check
its diff against before its final check run. It changes nothing, and isn't one of `run_check`'s
runs. Its reply has up to two parts, in this order:

1. `The project's lessons; go through each against your diff:`, then the body of the project's
   `lessons` skill without its front matter (see [The lessons writer](../reviews/lessons.md)).
   It's left out when the project has no `lessons` skill.
2. `Concepts covering files you changed that your change leaves as they were; check each is still
   true, and update it if not:`, then one `- docs/x.md (Title)` line per concept, by path: the
   concepts whose `covers` match a path the task's work changed since its run started, less those
   the work changed itself. Orbit compares the tree it writes of the work now with the one it took
   at the start, as `run_check` does to pick steps, and reads the bundle's front matter from git at
   that tree, as [knowledge reviews](../reviews/knowledge-reviews.md) do at their commit; an
   unreadable concept is left out. With none, the part reads `No concept covers a file you changed
   without being changed too.` It's left out when the task's tree has no `docs/index.md`. When git
   can't give the changed files or the bundle, it reads `Orbit couldn't list your changes: <why>`,
   and the lessons are still given.

With neither part, it replies `This project has no lessons skill and no docs bundle; reread your
whole diff against the task's Done.` A role without the tool is refused (`Your role (reviewer)
can't use check_my_work.`). When such an agent may run checks, `get_task`'s reply ends the
`run_check` sentences with `Before that last run_check, call check_my_work and go through what it
returns.`; every other agent's brief is as above.

When a scenario of the session that isn't retired names the task in its `needs`, the brief ends
with one more sentence: `Hidden scenarios check this task's behaviour through the interface its
plan declares: build to the scenario sentences in your Done part. If you change a declared
interface, add a line to your complete_task summary starting "Interface changed:" and saying what
changed.` (see
[What the coder is told](../verification/scenarios.md#what-the-coder-is-told)).

## Edge cases

- An agent that ends its turn normally without calling `complete_task` is taken to have finished,
  and its work is verified, but for the [habitat builder](../habitats/builder.md), whose task fails
  unless a proposal of its landed, and the [prover](../reviews/provers.md), whose task fails
  unless orbit confirmed a proof it attached with `attach_proof`, or a repair it handed in with
  `repair_proof`, or `cannot_prove` or `refer_appeal` ended it, and the
  [arbiter](../verification/scenarios.md#the-arbiter), whose task fails unless `judge_scenario`
  ended it. If it stops after being asked for a fix without changing anything, it
  isn't verified again; the task falls back straight away (see
  [Fixing failed checks](../verification/fixes.md)).
- An agent whose process ends in an error, its turn ending in error or its CLI failing, fails its
  task with that error (❌, the error under it) rather than being taken to have finished; its work
  isn't verified, and what it changed stays in the coder's tree, put aside as the next task starts.
  The run goes on to the next task. An agent its container's memory killed is restarted once in
  the same run, its conversation and files kept; killed again, or not resumable, it fails the
  same way, its error naming the turn's memory size and the setting that gave it (see
  [How a turn runs in a container](../habitats/runs.md#a-turn-killed-for-memory)). An error that says the agent hit its runtime's
  [usage limit](usage-limits.md), or that its [API isn't answering](api-outages.md), stops the run
  instead, and the task runs again first when it starts again. A crash after its work passed
  verification leaves the task completed.
- A task's agent that exits without ever calling `get_task`, or can't reach orbit's MCP server,
  fails the task with an error. (The planner runs no task, so it has no `get_task`.)
- Calls out of order (claiming done before fetching the task, or twice while verification runs) get
  an error reply and change nothing.

The [step names in lists plan](../plans/00007-bugfix-step-names-in-lists.md) records why step names
are quoted.
