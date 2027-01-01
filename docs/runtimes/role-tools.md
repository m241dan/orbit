---
type: concept
title: What a role's agents may use
description: A role's [roles.<name>.tools] table, orbit's tools, the workspace level, web access and MCP servers, merged across the layers field by field, and run_command, which a shell-level agent gets in a workspace pod_commands lists.
covers:
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/domain/tools.py
  - src/orbit/agent/application/desk.py
  - src/orbit/agent/application/agent_run.py
  - src/orbit/agent/domain/command_places.py
  - src/orbit/agent/domain/verification.py
  - src/orbit/cli/options.py
---

# What a role's agents may use

What a role's agents may use is its `[roles.<name>.tools]` table:

- `orbit`: the orbit tools its agents may call, the Tools column of the built-in roles' table (see
  [Roles](../configuration/roles.md)); left out of a role of your own, `get_task`,
  `complete_task`, `report_progress` and `give_up`. Every role also has `read_skill`, which it
  mustn't list. The coder has `needs_habitat` (see [Habitat needs](../habitats/needs.md)). Its
  `send_to_peer`, `check_peer` and `request_contract_change` are granted only to an agent whose
  task is a side of a working pair, or fixes one (see
  [Paired tasks](../habitats/pairs.md#peer-mail)). Its `appeal_spec` is granted only to an agent
  whose task carries proofs or whose project's base has the spec folder, and the planner answers
  it with `answer_appeal` (see [Appeals](../reviews/appeals.md)). The `prover` has `attach_proof` and `cannot_prove`
  in place of `complete_task` (see [Provers](../reviews/provers.md)), and `repair_proof` and
  `refer_appeal`, each pair granted only where it fits (`withhold_prover_tools`, in
  `orbit.agent.domain.tools`): a task an appeal queued, of origin `appeal`, gets the repair tools
  and not the finding's, and every other prover the finding's and not the repair tools; a call to
  one withheld is refused (see [Repairing an appeal](../reviews/provers.md#repairing-an-appeal)). The planner has `propose_paired_task` and
  `revise_contract` (see [Proposing a pair](../habitats/pairs.md#proposing-a-pair)), and
  `run_background_tests`, which runs background sets now for a number of hours (see [Asking for a
  run](../verification/background-sets.md#asking-for-a-run)); only the planner answers these three.
  `propose_scenario`, `save_scenario`, `list_scenarios` and `read_scenario` propose, save, list
  and read hidden scenarios; of the built-in roles the `scenario-writer` is granted all four,
  beside `get_task`, `complete_task`, `report_progress` and `give_up`, and the planner only
  `propose_scenario`, which it answers in its conversation as a task's agent does. A role listing
  `save_scenario` saves files only from a copy, `workspace = "copy"` (see
  [The scenario tools](../verification/scenarios.md#the-scenario-tools)). The `arbiter` has
  `read_scenario` and `judge_scenario`, beside `get_task`, `report_progress` and `give_up`:
  `judge_scenario` ends its task in place of `complete_task`, as `attach_proof` ends a prover's
  (see [The arbiter](../verification/scenarios.md#the-arbiter)).
  `fetch_page` comes with `web`: every role with web access is granted it, in place of its
  runtime's own page fetching (see [Fetching pages](../habitats/network.md#fetching-pages)); a
  role mustn't list it either. `run_command` comes with the `shell` level in a workspace
  `[habitats] pod_commands` lists (see [Running commands in a Forge pod](#running-commands-in-a-forge-pod));
  a role mustn't list it either.
- `workspace`: what its agents may do in their workspace, its **workspace level**: `none`, `read`
  (the default), `write` or `shell` (see the levels under
  [Workspace levels and web access](workspace-levels.md)). The `coder`, the
  `experimenter`, the `prover`, the `lessons-writer`, the `overview-writer`, the
  `scenario-writer` and the `arbiter` have `shell`, the `habitat-builder` `write`, and every
  other built-in role `read`.
- `web`: whether its agents may search and fetch the web, `true` by default, as it is for every
  built-in role but the `lessons-writer`, the `scenario-writer` and the `arbiter`, which have
  none: hidden scenarios run with no network, so the writer writes and the arbiter judges without
  one too. The roles with web fetch pages with orbit's `fetch_page` alone, never `WebFetch`.
- `mcp`: the external MCP servers its agents may use, none by default, each declared in an
  `[mcp.<name>]` table (see [MCP servers](mcp-servers.md)): a server's name for all its tools, or
  `{ server = "github", tools = ["get_issue", "list_issues"] }` for the tools it lists.

The workspace level and web access are set apart, so an agent at any level may have the web or
not, and `workspace = "none"` may still have the web or MCP servers. Each is merged across the
layers on its own, as a role's other fields are, so a project can set one and keep the rest: this
keeps the reviewer's orbit tools and web access, and takes away its workspace:

```toml
[roles.reviewer.tools]
workspace = "none"
```

## The old forms

The `tool_access` and the list of orbit's tools in `tools` that roles had before are refused as
the configuration loads, in the project's `.orbit/config.toml` or your `config.toml`, a line for
each showing the new form: `roles.coder.tool_access is gone; write [roles.coder.tools] workspace
= "shell", web = true.` (`off` was `workspace = "none", web = false`, `restricted` was `workspace
= "read", web = true` and `full` was `workspace = "shell", web = true`), and `roles.coder.tools
is now a table; write [roles.coder.tools] orbit = ["get_task", "complete_task"].`

## Tasks and sessions

A role's workspace level and web access are the defaults for tasks orbit queues in it, and for an
`AddTask` whose task leaves its settings out, such as a batch's hub handoff. `--tools`
on `orbit serve` sets the level new tasks start with, `none`, `read`, `write` or `shell`, and
`--web` or `--no-web` their web access; in the web app `ctrl+l` picks the level, keeping their
web access. It shows a task's or a conversational role's as the level followed by ` + web` with
web access, as in `read + web`. A task at the level `none` can't change files, so it isn't verified.

## Running commands in a Forge pod

In a workspace `[habitats] pod_commands` lists, every agent whose task is at the `shell` level,
of a built-in role or one of your own, has no shell of its own and is granted `run_command` by
its launch (`AgentDesk.grant_tools`), at the `write` level (see
[Workspace levels and web access](workspace-levels.md)); no role's configuration changes. A
conversational role at `shell`, the `experimenter`, or the planner or a role of your own set to
`shell`, gets it the same way: each of its turns has its own commands (`PlannerChat` enters
`AgentDesk.enter_commands` around the turn's container), and its calls are dispatched against its
launch's grant. The
forge smith, at `write`, never gets it. `run_command` takes `command`, any shell command line,
and `timeout_minutes`, 10 unless given and at most 25 (`RUN_COMMAND_MAX_TIMEOUT`); a command
that isn't a non-empty string, or a timeout that isn't a whole number from 1 to 25, is refused
without running anything. The command runs with `sh -c` in a fresh Forge pod, through the step
runner a check goes through (see
[How a turn runs in a container](../habitats/runs.md#a-command-in-a-forge-pod)), holding the
run's step lock, so a command and a check called at once take turns. The reply gives the exit
status and the output, cut to 30,000 bytes (`MAX_COMMAND_OUTPUT_BYTES`) with both ends kept, and
names the file under `/tmp` holding the whole output, which the container writes and orbit reads
back only those ends of. It's an error reply when the command
exited non-zero, ran out of memory (it says so, naming `memory_mb`), passed its timeout, or
couldn't start. When a program wasn't found (exit status 127, or the shell saying `not found`),
the reply names `needs_habitat`, if the role has it. Waiting for memory, or for a check, doesn't
count against the timeout, but the call answers after 28 minutes in all
(`RUN_COMMAND_ANSWER_LIMIT`), the command stopped, saying whether it had started. A held call is
answered when the run ends, is cancelled or orbit shuts down (`The run ended before the command
finished.`), or its agent is restarted after running out of memory; a conversational role's held
call is answered so when its turn ends, is cancelled or fails. As any call but `get_task`,
`report_progress`, `complete_task` and `run_check`, it clears the check passes recorded before it
(see [Reused steps](../verification/steps.md#reused-steps)). The wording lives in
`orbit.agent.domain.command_places`. Such an agent is also told how to work without a shell (see
[Role instructions](../configuration/instructions.md#working-with-run_command)). The session
shows the call as a shell command, and its wait for memory as a command's (see
[A command in a Forge pod](../habitats/runs.md#a-command-in-a-forge-pod)).

## Calls a role doesn't allow

An agent calling a tool its role doesn't have gets an error reply, `Your role (coder) can't use
run_command.` for `run_command` called by an agent whose launch didn't grant it (the CLI only allows its role's
tools, too, and orbit's others are disallowed so the agent doesn't see them). A role asking for a
workspace level or web access its runtime can't give is refused as the configuration loads (see
[A role's runtime](../configuration/runtime.md)), and `workspace = "checkout"` can't have a level
that edits files (see [Rules across a role's fields](../configuration/role-rules.md)).

The [tools and MCP servers plan](../plans/00043-feature-tools-and-mcp-servers.md) records the
requirements.
