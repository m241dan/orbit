---
type: concept
title: How the planner plans
description: How the planner asks in rounds, decides the implementation itself, and what orbit tells it about the checks and the machine.
covers:
  - src/orbit/agent/external/instructions/planner.md
  - src/orbit/agent/domain/machine.py
  - src/orbit/agent/external/machine.py
---

# How the planner plans

Tell the [planner](planner.md) what you want to build; it asks about behaviour, edge cases and
outcomes in rounds of a few questions, each offering options with a recommendation, with
clear-cut edge cases in a table you accept or override by row; decides the implementation itself,
listing what it decided for you beside the requirements and the outline for one confirm; and
breaks the goal into small tasks, proposing each with `propose_task` (see
[The planner's drafts](drafts.md)). How much it asks and how much it decides itself is its depth
(see [How deep the planner asks](depth.md)).

## Asking

The planner reads the project's docs bundle and then the code the goal touches before asking
anything (see [Plan records and the docs bundle](plan-records.md)). It opens with the goal
restated, then asks in rounds of at most five questions, the most upstream open ones first, each
with its options labelled A, B, C, a one-line trade-off for each, and a recommendation worded so
"yes" accepts it; "yes to all" makes each recommendation a decision. It puts to you what users see
or rely on: behaviour, edge cases, what happens on failure, interactions with existing features,
stored data and scope, including any new dependency, and implementation that is hard to undo: a
stored format or migration, a wire or protocol change, a public API. The rest is its own to
decide, following the project's guidance and skills: where code goes, its structure and names, how
the work splits into tasks, and user-visible wording.

Once a behaviour is settled, its edge cases come in a round of their own: a numbered table of
`Given … → outcome` rows, each with the outcome it proposes, which you accept whole or override by
row number; an edge case with two plausible outcomes and no obvious one is a full question
instead.

Before posting the requirements, it reads the code each likely task touches and walks each task as
its coder would; any behaviour a prompt would have to state that no answer settles is asked in a
last round, so a choice found while writing prompts goes back to you before anything is proposed.
It then posts, in one message, the requirements, **Decided for you** (the choices it made itself,
each with the option it rejected) and the outline, for one confirm; a change brings the revised
whole. It checks that no task's Keep forbids what its Done requires, and splits a task that would
change most of a layer's files at once into steps that each leave the checks passing.

Each task's prompt lists every user of a rule the task changes, each reader, caller and concept
found by searching the code, for the coder to confirm and change; names the layer that owns each
new rule, from the project's map of code types; names, for each path the task adds or changes
that runs often (on every event, agent turn, draw or run's results), how often it runs and over
how many items at the most, with its work kept in proportion to what changed; and gives its Done
a row for each failure path that applies (refusal, failure partway, cancel, restart, a second
call at once), for each setting or part the task wires in ("setting X, given a non-default
value, reaches Y"), and for each such frequent path, a benchmark at its largest size in the
project's benchmark set, beside the existing one for that path when there is one. The
[learning from reviews plan](../plans/00104-feature-learning-from-reviews.md) records why.
A task that stores something, waits for something, compares with the base branch, reads a file an
agent wrote, or changes a message or who may use a tool also gets a case table in its Done, and a
task that does none of these gets none. The table has seven rows, **Held or stacked**, **Fix
chain**, **Base moved**, **Stopped at a wait**, **Never comes**, **Another user** and **Untrusted
text**, each giving the expected result, or "can't happen, because" and the reason, and the coder
writes a test for each expected result. Before proposing, the planner looks up the concept behind
each row, rereads every "every", "only" and "never" in the task against the table, and when a row
contradicts a decision, changes the decision in the plan record too. The merge pass gives a fix
that meets the same rule the same rows (see
[Checking and filing](../reviews/merge-pass.md#checking-and-filing)), and the [fewer repeated
reviews plan](../plans/00125-feature-fewer-repeated-reviews.md) records why.
Its Done also cites the sentence of each hidden scenario the task helps deliver: after proposing a
phase's tasks, the planner proposes one Given/When/Then line per behaviour reachable through the
interface its record declares, with `propose_scenario`, never consulting the scenario writer (see
[The planner's scenario lines](../verification/scenarios.md#the-planners-scenario-lines)).

## What orbit tells it

Its first prompt, and the first after the verification steps change, tells it the steps each task
must pass and this machine's size, as orbit reads it when the workspace opens (`This machine: 4
CPUs and 7.6 GiB of memory.`), either fact left out when it can't be read and the line left out
when neither can, so it sets build and test parallelism to fit.

It sets up verification with you too: when you ask for checks, or orbit tells it none are
configured, it plans tasks that write the steps, setup and triggers into `.orbit/config.toml`, from
the checks the project already runs and the Suggested checks of its language skills, and orbit
picks them up as such a task lands (see [Setting up verification](../verification/setting-up.md)).

The [planner asks before proposing plan](../plans/00019-bugfix-planner-asks-before-proposing.md)
and the [planner decides implementation plan](../plans/00036-feature-planner-decides-implementation.md)
record why it asks what it asks.
