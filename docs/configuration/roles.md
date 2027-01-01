---
type: concept
title: Roles
description: The kind of agent each task names, what a role sets, and the roles orbit ships.
covers:
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/external/built_in_roles.py
  - src/orbit/agent/external/instructions/roles.toml
  - src/orbit/agent/domain/deadlines.py
  - src/orbit/agent/application/turn_deadlines.py
---

# Roles

Every task names a **role**, the kind of agent that takes it (`coder` unless it says otherwise).
A role sets what the agent is told about its job (see [Role instructions](instructions.md)), the
skills it gets (see [Skills](../skills/index.md)), what it may use (which of orbit's tools it
may call, what it may do in its workspace and whether it has the web; see
[What a role's agents may use](../runtimes/role-tools.md)), whether its claims of being done are
verified, and an optional time limit. Its model, workspace level and web access are the defaults
for tasks orbit queues in that role, and for a task you queue without settings; a task you queue
with settings keeps them. A role also says
which lane runs it, where it works, whether you talk to it, whether its work merges, whether it's
enabled, how hard its agents think, what they run on and whether its agents' suggestions are queued
or drafted for you to accept (see [A role's fields](role-fields.md)).
Built in, every one but the `lessons-writer`, the `scenario-writer` and the `arbiter` with web
access:

| Role | Tools | Verified | Default model / workspace | Skills |
|---|---|---|---|---|
| `coder` | `get_task`, `complete_task`, `run_check`, `check_my_work`, `report_progress`, `give_up`, `needs_habitat`, `appeal_spec`, `send_to_peer`, `check_peer`, `request_contract_change` | yes | default / `shell` | `code-style`, `security` |
| `reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `suggest_task`, `dismiss_finding` | no | default / `read` | `code-style`, `security`, `review-fit`, `review-bugs`, `review-tests`, `review-logic`, `review-security`, `review-performance`, `review-style`, `review-drift`, `review-scaling` |
| `planner` | `propose_task`, `propose_paired_task`, `revise_contract`, `answer_appeal`, `report_progress`, `save_report`, `list_reports`, `read_report`, `list_tasks`, `read_task`, `propose_scenario`, `run_background_tests` | no | default / `read` | `code-style` |
| `experimenter` | `report_progress`, `save_report`, `list_reports`, `read_report` | no | `sonnet` / `shell` | none |
| `fit-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding`, `verify_finding` | no | default / `read` | `code-style`, `review-fit` |
| `bugs-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding`, `verify_finding` | no | default / `read` | `code-style`, `review-bugs` |
| `tests-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding`, `verify_finding` | no | default / `read` | `code-style`, `review-tests` |
| `logic-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding`, `verify_finding` | no | default / `read` | `code-style`, `review-logic` |
| `security-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding`, `verify_finding` | no | default / `read` | `code-style`, `security`, `review-security` |
| `performance-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding`, `verify_finding` | no | default / `read` | `code-style`, `review-performance` |
| `style-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding`, `verify_finding` | no | `opus` / `read` | `code-style`, `review-style` |
| `drift-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding`, `verify_finding` | no | `opus` / `read` | `code-style`, `review-drift` |
| `scaling-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding`, `verify_finding` | no | `opus` / `read` | `code-style`, `review-scaling` |
| `knowledge-reviewer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `report_finding` | no | `opus` / `read` | `code-style`, `review-knowledge` |
| `prover` | `get_task`, `report_progress`, `give_up`, `attach_proof`, `cannot_prove`, `repair_proof`, `refer_appeal` | no | default / `shell` | `code-style`, `prove-finding` |
| `lessons-writer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `list_findings`, `suggest_task` | no | default / `shell` | `code-style` |
| `overview-writer` | `get_task`, `complete_task`, `run_check`, `report_progress`, `give_up` | yes | default / `shell` | `code-style`, `overview` |
| `habitat-builder` | `get_task`, `propose_habitat`, `report_progress`, `give_up` | no | default / `write` | `code-style`, `security` |
| `scenario-writer` | `get_task`, `complete_task`, `report_progress`, `give_up`, `propose_scenario`, `save_scenario`, `list_scenarios`, `read_scenario` | no | default / `shell` | `code-style` |
| `arbiter` | `get_task`, `report_progress`, `give_up`, `read_scenario`, `judge_scenario` | no | default / `shell` | `code-style` |

In a workspace `[habitats] pod_commands` lists, every role at `shell`, the conversational
`experimenter` included, is launched at `write` and also gets `run_command`, which runs its
commands in a Forge pod (see
[What a role's agents may use](../runtimes/role-tools.md#running-commands-in-a-forge-pod)).

The `reviewer` is the merge pass of each review, and the six per-commit lens reviewers its lenses
(see [Lens reviews](../reviews/lens-reviews.md)); they share one instructions file,
`lens-reviewer.md`, each looking through its own lens skill, and only the `bugs-reviewer` and the
`security-reviewer` have `blocking_findings = true`, while the `bugs-reviewer`, `logic-reviewer`,
`security-reviewer` and `tests-reviewer` have `provable = true`, so a [prover](../reviews/provers.md)
reproduces their findings before the merge pass. The `style-reviewer`, `drift-reviewer` and
`scaling-reviewer` are the super review's lenses, sharing `super-lens-reviewer.md`: each reviews
the whole codebase through its one lens, and later the fixes of the findings it raised, reporting
findings for the merge pass. They replace the `super-reviewer` of earlier versions: a project file
that sets anything under `[roles.super-reviewer]` is refused at load (`super-reviewer is now
style-reviewer, drift-reviewer and scaling-reviewer.`). The `knowledge-reviewer` shares
`super-lens-reviewer.md` too, looking through `review-knowledge` at whether the docs bundle says
what the code does (see [Knowledge reviews](../reviews/knowledge-reviews.md)).

The `prover` reproduces one finding of a review with a lint rule or a failing test, alone, in a
throwaway writable `copy` of the project at the reviewed commit, in the `review` lane, unverified
and never merged, for at most 30 minutes, guided by the `prove-finding` skill; its task ends when
orbit confirms a proof it attaches with `attach_proof`, or when it says it can't with
`cannot_prove` (see [Provers](../reviews/provers.md)). A prover an appeal queues to repair a spec
test is granted `repair_proof` and `refer_appeal` instead of those two, and works in a copy holding
the appealing coder's work (see [Repairing an appeal](../reviews/provers.md#repairing-an-appeal)). The shipped `prove` trigger queues one for each finding
chosen to prove, for a commit's or a batch's review, before its merge pass, in a project with task
checks (see [When provers are queued](../reviews/provers.md#when-provers-are-queued)).

The `lessons-writer` reads what the reviewers found since its last run, with `list_findings`,
and drafts changes to the project's `lessons` skill as `suggest_task` suggestions. It works in the
`review` lane on a `snapshot`, with `shell` so it can read `git log` there, and without the web;
its `suggestions = "draft"` makes every suggestion a draft for you to accept (see
[The lessons writer](../reviews/lessons.md)).

The `overview-writer` writes and updates the project's interactive HTML overview,
`docs/overview.html`, following the `overview` skill and passing its checker before it completes.
It works as a coder does, in the coder's checkout, in the `work` lane, verified, its commit landing; the
`overview` trigger queues it by hand (see [The project overview](../tasks/project-overview.md)).

The `habitat-builder`, the forge smith, writes and fixes the habitat's Dockerfile at the `write`
level, in a throwaway `copy` of the project, in its own `habitat` lane, unverified and never
merged: it ends its task by proposing the habitat with `propose_habitat` (see [The habitat
builder](../habitats/builder.md)).

The `scenario-writer` writes a phase's hidden scenarios, the behaviour tests coders never see,
from the plan record, in a throwaway `copy` of the project, in its own `scenario` lane, for at
most 60 minutes, unverified, never merged and without the web; it runs on the coder's model
unless a project sets one. At the auto depth orbit queues one of its tasks beside each phase's
tasks, and no coder or phase waits for it (see [Hidden scenarios](../verification/scenarios.md)).
The `planner` proposes the scenario lines of its plan with `propose_scenario`, never consulting
the writer, and has none of `save_scenario`, `list_scenarios` and `read_scenario`, so it never
sees a scenario's files (see
[The planner's scenario lines](../verification/scenarios.md#the-planners-scenario-lines)).

The `arbiter` judges an approved hidden scenario whose failure a second run confirmed: it reads
the scenario with `read_scenario` and the code in a throwaway `copy` of the project, in the
`scenario` lane beside the writer, for at most 30 minutes, unverified, never merged and without
the web, and ends its task by judging with `judge_scenario` whether the code or the scenario is
wrong, or asking the owner when the requirement is unclear, in place of `complete_task` (see
[The arbiter](../verification/scenarios.md#the-arbiter)).

The coder's `needs_habitat`, `send_to_peer`, `check_peer` and `request_contract_change` and
the planner's `propose_paired_task` and `revise_contract` are habitats' tools (see [Habitat
needs](../habitats/needs.md) and [Paired tasks](../habitats/pairs.md)). Only the planner answers
`propose_paired_task` and `revise_contract`; another conversational role naming them can't use
them. `send_to_peer`, `check_peer` and `request_contract_change` are granted only to an agent
whose task is a side of a working pair, or fixes one; every other agent goes without them.

The coder's `appeal_spec` and the planner's `answer_appeal` settle a coder's appeal of a spec
test (see [Appeals](../reviews/appeals.md)). `appeal_spec` is granted only to an agent whose task
carries proofs or whose project's base has the spec folder.

The planner's `run_background_tests` runs background sets now, for a number of hours, even when
the project is idle or a set is switched off (see [Asking for a
run](../verification/background-sets.md#asking-for-a-run)). Only the planner answers it; another
conversational role naming it can't use it.

Every role also has `read_skill`, which reads the files of its agents' skills (see
[Reading a skill's files](../skills/read-skill.md)); a role's `tools.orbit` naming it is refused (`read_skill comes
with every role; leave it out of tools.`).

The `experimenter` is a conversational role the planner consults (see `consults` under
[A role's fields](role-fields.md)) and you can talk to on its own tab: it runs what it's asked to
learn, such as how a library behaves, in a throwaway `copy` of the project that's never merged,
with the network and packages it needs, and answers with what it observed; it saves a report when
a finding will matter later. Its turns run in its own `experimenter` lane, for at most 30 minutes
each. Rather than asking you to run code and paste the output, the planner asks the experimenter
and carries on meanwhile, asking you only about your own machine or accounts (see
[Consultants](../planning/consultants.md)).

The `coder` works in lane `work` in a `worktree` and merges; the `reviewer` and the lens reviewers
work in `review` on a `snapshot`; the `planner` works in `planner` in a `checkout`, a read-only checkout of
the base commit, in conversation; all are enabled and run on `claude`, and none sets an effort.

An agent still working when its role's time runs out (`timeout_minutes`) is stopped and the task
fails. The planner's limit applies to each of its turns: one that runs out of time is stopped and
ends in error, and the next prompt carries on the conversation. The time counts from the run's or
the turn's start, less every while its turn's container waits in the memory line (see
[Taking turns](../tasks/taking-turns.md)), so an agent kept waiting for memory past its limit
still gets its whole limit once it has its memory, and a turn resumed after a kill for memory that
waits again keeps the time it had left. `TurnDeadline` (in
`orbit.agent.application.turn_deadlines`) counts it, on `Agents.deadline_clock`, from the rules
in `orbit.agent.domain.deadlines`. That clock is monotonic (`read_monotonic_time`, in
`orbit.execution.sleeping`), so a step of the wall clock, forward or back, neither uses up nor
adds to a running limit; the turn's container tells it when its wait for memory begins
and ends (`MemoryLineWatch`, in `orbit.agent.application.turn_containers`), and `expire_when`
(in `orbit.execution.racing`) ends the run or turn with today's `… ran out of time (N minutes).`
once it's used up.

A project changes the built-in roles and adds its own in `.orbit/config.toml` (see
[A project's own roles](project-roles.md)), and your own `config.toml` sets their model, effort
and runtime on your machine (see [Your machine's model, effort and runtime](user-layer.md)) and
adds roles of your own (see [Your personal roles](personal-roles.md)).

Every role, built in or not, is described by the same data, so a project's own roles behave as
their configuration says; the [roles as data plan](../plans/00027-feature-roles-as-data.md) and the
[lanes from roles plan](../plans/00028-feature-lanes-from-roles.md) record the requirements.
