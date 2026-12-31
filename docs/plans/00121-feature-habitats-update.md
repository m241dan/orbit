---
type: plan
title: Habitats update requirements
status: done
date: 2026-12-30
---

# Habitats update requirements

The decisions for making the habitat one image every agent lives in, and running a repository's code in Forge pods, phases 1 and 2. It comes from the owner's design `.orbit/uploads/2026-12-30-habitats-update.md`, checked against main at 1a7efad3; its words stand without it.

## Goal

Make the habitat one image that every agent lives in, whatever the repository, with no toolchain in it. Anything that compiles, lints or tests runs in a Forge pod: a container made from that repository's own toolchain image, holding no login. On one machine this makes room for more agents, because an agent stops reserving memory for work it isn't doing. This plan builds phases 1 and 2. Phase 3 (making it the only way, removing what nothing then uses, slimming the forge image) waits for the owner's trial inside Orbit and is not planned here; nor is any preparation for it.

## Definition of done

Phases 1 and 2 meet their acceptance checks, each written as the Done of its task below, with the project's checks passing. In particular:

- With the default settings, a turn of a role at the `none` or `read` level holds 512 MB, one at the `write` level 1 GB, and one at the `shell` level `memory_mb`, as today.
- A turn killed for memory says so and names the setting, and carries on once in the same run.
- `orbit habitat memory` lists each role's real memory use.
- Every role at the `none`, `read` or `write` level starts from the bootstrap slice, and the forge smith (`habitat-builder`) is at the `write` level.
- With `pod_commands` empty, which it is by default and stays in Orbit's own config, commands and memory work as today, apart from what phase 1 changes everywhere and the last task of phase 2 (a new check must pass before it lands).
- In a workspace listed in `pod_commands`, a role at the `shell` level has `run_command` and no shell, its commands run in a fresh Forge pod, commands and checks always finish however many agents wait, a coder asking the forge smith for a tool carries on in the same run once it's proven, and the tool's recipe lands with the coder's change or not at all.

## Words

- **Habitat:** where agents live. One image for every repository. The code calls it the bootstrap image and its slice (`[habitats] bootstrap_image`, `tools_image`).
- **Forge image:** one repository's toolchain. Today's code calls this the habitat (`[habitat]` in `.orbit/config.toml`, the habitat records and proofs, `orbit habitat`).
- **Forge pod:** a container made from a forge image. It runs something and holds no login. A check step's container (`StepImages` in `application/container_steps.py`) is a Forge pod only Orbit uses.
- **Forge smith:** the agent that works out the recipe, a Dockerfile. The code calls it the `habitat-builder` role, its lane `habitat`, its tool `propose_habitat`.
- **The forge:** the part of Orbit that builds the image from the recipe; on one machine, the runner (`orbit runner`, `application/habitat_builder.py`).

New code uses the new words from the start. Settings, stored records, protocol messages and role names keep today's names until a later rename (decision 15). Docs, and what agents are told, use the new words now, each page saying once what the code still calls them.

## Decisions

These are the owner's design's decisions. Those marked Proposed or Assumption in the design are built as written.

1. A habitat is where agents live: one image for every repository, with no toolchain. This replaces the older rule that a coder on the owner's machine keeps its shell and toolchain.
2. The other parts are named Forge pod, forge smith and the forge, and a repository's toolchain image is its forge image.
3. An agent runs something with `run_command`, which takes any shell command line; it has no shell of its own; over a fixed list of commands: every unplanned need would become a stuck task.
4. Every role whose tools say `shell`, custom roles included, gets `run_command` (in a listed workspace, phase 2); the word now means "edit files and run commands in a Forge pod"; no role's configuration has to change. The forge smith is the exception (decision 11).
5. A local Forge pod is a fresh container for each command, sharing the agent's own files; `/tmp` is kept for the whole run; over a container kept open per run: nothing is copied or synced, and a fresh one added 0.23 s in the owner's test.
6. Processes a command leaves running end with the command; this is what lets the pod give its memory back.
7. Memory sizes are settings: `reader_memory_mb` (512 MB) for an agent that only reads, `agent_memory_mb` (1 GB) for one that changes files, and `memory_mb` (4 GB, as today) for a Forge pod, which holds it only while a command or check runs.
8. When memory is short, room for more agents comes first: a waiting agent goes before a waiting Forge pod, but room for one Forge pod is always kept; over no kept room: agents could fill the machine while every command waits forever.
9. `local_pods` limits how many Forge pods run at once, unset by default, meaning as many as memory allows; `max_checks` stays as it is and still limits check runs.
10. A coder that needs a missing tool asks the forge smith; in a listed workspace its call waits up to 25 minutes and the coder carries on in the same run; today's ending of the run stays the fallback when it takes longer or the owner must approve a new download host.
11. The forge smith reads and edits files and tests its recipe by proposing it; it has no `run_command`, since there may be no image to run anything in yet.
12. A recipe a coder's task asked for lands together with that coder's change, and the project's existing checks must pass on the new image before the coder gets it; a dropped change takes its tool with it; a recipe nobody's task asked for, such as a repository's first, lands on its own, as today.
13. Nobody waits while the image changes: a repository has one coder at a time, and any other agent, such as a prover, finishes on the image it started with.
14. A coder may add checks; a change that adds or edits a check must pass it, as well as every existing check, before it lands; reviewers still judge whether a change weakens a check.
15. The names in the code (settings, stored records, protocol messages, role names, commands) don't change in this plan; over renaming now: renaming twice would break apps and settings twice. Docs and what agents are told change now.
16. Images already proven keep working as forge images, with no rebuild.
17. Agents' effectiveness is checked in an experiment outside Orbit (passed on 2026-12-28) and a trial inside Orbit that the owner runs after phase 2 by listing one workspace in `pod_commands`; neither is a task.
18. Orbit's own tests that start real containers don't change: they run as checks on the owner's machine, and `run_command` can't reach the test Podman.
19. Background test rounds go last for memory and never use the room kept for a Forge pod; on a runner too small for both, a command starts anyway, past the capacity. Assumption: a short dip into swap on an 8 GB runner is better than a command waiting up to 31 minutes for a round.
20. `pod_commands` stays empty by default and is not set in Orbit's own config. With it empty, today's behaviour stays as it is, apart from phase 1 and the new-check rule (decision 47).
21. Stored data is converted without losing any: new stored facts are added in new columns or tables by migrations, and existing rows are kept.
22. No memory size or count is written into the code: each is a setting, or worked out from the runner's capacity.

## Phase 1: one habitat, and memory that fits

This phase takes effect in every workspace. It changes only how much memory each turn holds, not who waits for whom; the memory line works as it does today until phase 2. The new image is only for roles that can't run commands, so they lose nothing.

### Memory sizes

23. `HabitatSettings` gains `agent_memory_mb` (default 1024) and `reader_memory_mb` (default 512) beside `memory_mb`, each 0 for no limit. A turn of a role at the `none` or `read` level holds `reader_memory_mb`, one at the `write` level `agent_memory_mb`. Until phase 3 a turn at the `shell` level keeps `memory_mb`, and its checks still borrow it.
24. Each container with a memory limit may swap as much again as its limit: Podman's `--memory-swap` is set explicitly to twice the limit, which is Podman's own default, so checks behave as today. Swap isn't counted as held; a machine without swap kills the turn at its limit.
25. `RunSite` carries all three sizes as one value, still read from the settings in one place (`_make_run_site` in `application/workspace_host.py`).
26. A turn killed for memory says so in its outcome, naming its size and the setting that gave it (`reader_memory_mb`, `agent_memory_mb` or `memory_mb` under `[habitats]` in Orbit's `config.toml`). The runner tells a kill for memory from any other exit by the container's cgroup `memory.events` `oom_kill` count rising while the process ran.

### Keeping a run's conversation

27. Today only a conversational role's conversation is kept outside its container (`ConversationKeeping` in `domain/mounts.py`). Every other run gets a folder of its own for its conversation, private to Orbit's user (`PRIVATE_DIRECTORY`), bound in the container where the conversational roles' is, and deleted when the run ends, however it ends. Orbit deletes every such folder as it starts, before any run, since no run outlives a restart.

### Carrying on after a kill

28. When a turn is killed for memory, Orbit starts it again once at the same size, in the same run: same conversation, files, task, token and checks so far. First it stops any check the agent was waiting for (a `run_check` in flight or a claim being verified), answering that held call, so nothing still changes its files.
29. The resumed turn's prompt is: "You ran out of memory and were restarted. Your conversation and files are kept. The step you were on may have been done in part, so check it before you go on."
30. If it's killed again, or can't resume (no conversation to resume, or the runtime refuses it), the turn fails, and its outcome names the setting to raise. A fresh conversation never takes its place, because that would lose the context without saying so.

### Recording memory use

31. While a turn runs, the runner reads its container's own cgroup figures every 10 seconds: `anon` in `memory.stat`, the swap in use (`memory.swap.current`), and how often it hit its limit (`max` in `memory.events`). `memory.peak` isn't used, since it counts cached files that can be dropped.
32. When a turn ends, Orbit records its workspace, role, minutes, size held, highest `anon`, highest swap, times at the limit and whether it was killed for memory, on the turn's span and in a new table of the SQLite store, added by a migration. The table keeps the newest 1,000 turns of each workspace, dropping older ones as it adds, and purging a workspace deletes its rows.
33. `orbit habitat memory`, beside the other `orbit habitat` commands, asks the running Orbit, as `orbit habitat status` does, and lists for each role the number of turns, the typical (median) and highest use, the size it holds and the kills. It takes the same optional workspace name as `orbit habitat status`. The protocol only gains a command and an event, so `PROTOCOL_VERSION` stays the same. No prompts, commands or output are recorded.

### One image for those roles

34. `choose_run_start` in `domain/run_images.py` takes the role's workspace level too. A role at the `none`, `read` or `write` level always starts from the bootstrap slice, whether or not the repository's image is proven; a role at the `shell` level starts from the repository's slice as today. Work of other roles is still refused, or waits, before an image is proven, exactly as today (`check_habitat_ready`, `EXEMPT_ROLES`).

### The forge smith

35. The `habitat-builder` role's workspace level becomes `write`, since its container has no toolchain to run; its name, lane `habitat`, workspace `copy`, web access and `propose_habitat` stay. `habitat-builder.md` opens with "You are orbit's forge smith", tells it to test its recipe by proposing it, and always to install git.

## Phase 2: commands in a Forge pod

Commands and memory work as today until the owner lists a workspace in `pod_commands`. Only the last task, about new checks, takes effect everywhere at once.

### The switch

36. `HabitatSettings` gains `pod_commands`, a list of workspace ids as `open_network` is, empty by default. One Domain function, given a role's workspace level, the workspace and the settings, says how its commands run: none, its own shell, or `run_command` in a Forge pod; everything that asks uses it. In a listed workspace a role at the `shell` level is launched at the `write` level with the `run_command` tool, starts from the bootstrap slice and holds `agent_memory_mb`; that includes the scenario-writer and the arbiter. For Claude Code and Kiro alike, an unlisted workspace's launch is exactly as before.

### Who goes first when memory is short

37. `ContainerMemory` knows three kinds of holder, an agent, a Forge pod and a background round, with the rules in `domain/memory.py`. They apply once `pod_commands` lists a workspace; while it's empty, no agent waits for a Forge pod and today's line stays exactly as it is. With it set:
    - An agent starts only if `memory_mb` would still be free or held by a Forge pod afterwards.
    - A waiting agent goes before a waiting Forge pod, except that one Forge pod may always run; if no Forge pod is running, the first in line may start even while an agent waits.
    - If no agent is running, one may always start, and if no Forge pod is running, one may always start, whatever the sizes.
    - The three ranks `ahead`, `behind` and `last` stay, built on `find_passing`, `choose_turn_rank`, `choose_set_rank` and `choose_work_rank`: work takes its turn only while nothing of a higher rank waits, agent or Forge pod; the rules above hold within a rank; within a rank and a kind it's first come, first served.
    - A background round is its own kind, the only work ranked `last`, holding `memory_mb` for up to 31 minutes (`MachinePlace.run`). The room kept for a Forge pod is never a round's, a round doesn't count when asking whether a Forge pod is running, and it doesn't count towards `local_pods`. A round starts only if `memory_mb` would still be free or held by a Forge pod afterwards; on a runner too small for an agent, a Forge pod and a round together, one round may start whenever it fits, and a command arriving meanwhile starts at once, even past the capacity. A running round is never stopped to make room.
    - A running agent's command is always ranked `ahead`, whatever the agent's own rank: it joins `SeatedWork`.
    - Memory still comes before the check slot (plan 00110); nothing waits for memory while it holds a slot.
    - An agent without a shell lends nothing: its Forge pods wait as pods do. A turn at the `shell` level still lends to its own checks and proofs, which still pass at once, until phase 3.
    - A pair's integration check counts as one Forge pod, its one hold for both sides (`PairLandings._hold_place`) given that kind.
    - A forge smith that a running coder waits for starts at once, even past the capacity.
    - A turn at the `shell` level with its own toolchain counts as an agent of `memory_mb`.

### `local_pods`

38. `HabitatSettings` gains `local_pods`, the most Forge pods that run at once on this machine, unset by default. It limits commands and checks together, including a check that borrows its turn's memory; a pair counts as one; a background round doesn't count; `max_checks` still limits check runs.

### Running one command

39. `application/pod_commands.py` runs a command line with `sh -c` in a fresh container, through the same code as a check step (`StepImages.make_runner`), with the role's own checkout, writable, or read-only for a role whose checkout is. The container gets what a check's container gets: the mirror, a pair's contract, Orbit's copy of the spec folder, the run network and the proxy variables. It never gets a login, the agent's token or home folder, the test Podman, or a hidden test Orbit keeps. A scenario-writer or arbiter does run the scenario files it wrote in its own copy, under `.orbit-hidden/`, which no other agent's container can see. Orbit's own hidden runs stay as they are (`StepImages.enter_hidden`).
40. One folder made with `Checkouts.make_workroom` is bound at `/tmp`, mode 1777, for every command of the run, with `XDG_CACHE_HOME` inside it, and dropped when the run ends. The container is removed when the command's shell exits, however it ends, so nothing it started outlives it. It holds `memory_mb` as a Forge pod only from its start to its removal.

### The `run_command` tool

41. Arguments: `command`, and `timeout_minutes`, 10 unless given and at most 25. It holds the run's `_step_lock` (`application/agent_run.py`), so commands and checks take turns. The reply gives the exit status and the output, cut to 30,000 characters with `keep_ends`, and names a file under `/tmp` holding the whole output; it is an error reply when the command exited non-zero or didn't finish. Waiting for memory doesn't count against the timeout, but the call answers after 28 minutes in all, saying whether the command started. A command killed for memory says so. When a program isn't found, the reply names `needs_habitat`, if the role has it. Check reuse treats the call as a shell call, clearing the passes before it. It is in `ORBIT_TOOLS` (`domain/tools.py`) and granted in `AgentDesk.grant_tools`. A held call is answered when its run is cancelled or Orbit shuts down.
42. A role that has the tool is told, in place of any advice to use a shell: read, search and edit with your own tools; run everything else with `run_command`; what a command starts ends with it, so start a server and use it in the same command; only the project folder and `/tmp` are kept between commands; search with your own search tool, since the forge image may have no `rg`. An agent without the tool isn't told about it.
43. A `run_command` call appears in the conversation as a shell command does, with its output; while it waits for memory the session says so, as a check does; a span records the time spent waiting, starting and running, but no command text or output. Protocol additions only, so `PROTOCOL_VERSION` stays the same.

### Asking the forge smith without losing the run

44. In a listed workspace, `needs_habitat` holds its call for up to 25 minutes instead of ending the run. The forge smith gets a copy of the base with the recipe the coder's work already carries, if any. It ends one of three ways: the new image is proven, so Orbit writes the recipe's files into the coder's checkout, the reply says what was added and the run's next command uses the new image; the forge smith gave up or its last proposal failed, so the reply gives the reason and the repository's image stays as it was; or 25 minutes passed or the proposal waits for the owner, so the run ends and pauses and a new agent carries on later with the files kept, as today. A verification failing for want of a program keeps today's behaviour, but its recipe lands with the change too.

### Landing the recipe with the change

45. A proposal a coder's task asked for isn't landed after its proof: the image's digests, hosts and proof are stored under the recipe's own files (the Dockerfile, `.dockerignore` and the `[habitat]` keys a proposal may set). Any other proposal lands as today.
46. One Domain function picks the image for a piece of work: if its recipe differs from the base's, the image proven for that recipe, and otherwise the repository's. The coder's commands, checks, rechecks at landing, proofs and hidden tests all use it, so work held back, stacked, rebased or picked up after a restart finds its image from its own files. `refuse_habitat_change` lets a landing change the recipe only if it's exactly one Orbit proved for that task; a coder's own edit is refused, as today. When the work lands, the repository's record takes the new image; if the base's recipe changed meanwhile, the landing asks the forge smith again. A proven image is removed once no work carries its recipe. Every other run keeps the image it started with until it ends, as `HeldImages` does now.

### A new check must pass before it lands

47. When a coder's work changes the task checks in `.orbit/config.toml`, the claim is verified with the configured checks, as today, and then each step the work adds or edits is run as the work writes it; `run_check` offers those steps too. A step that names a set isn't run this way, and the reply says so. If the file no longer loads, the claim fails with the error. A step the work removes still runs for this claim. This applies in every workspace. `coder.md` says how to add a check, and that a tool it needs is asked for with `needs_habitat` first.

## Decided for the owner

48. The turn's memory size is chosen by one Domain function of the role's workspace level and the three sizes, beside a function wording the kill and naming the setting; over choosing it at each caller: one rule, one place.
49. `--memory-swap` is set on every container with a memory limit, not only turns, as twice the limit; over turns only: it's Podman's default either way, and one rule is simpler.
50. A run's conversation folder lives under the agent identity's root, per workspace and run, and is removed whole as Orbit starts; over cleaning up lazily on name reuse: agent ids restart at 1 each process.
51. A kill for memory is detected by the runner from the container's cgroup `memory.events` and carried on its exit frame; the same cgroup reading serves the memory samples.
52. The memory record keeps the newest 1,000 turns per workspace; over keeping every turn: everything that grows has a limit.
53. `run_command`'s reply is an error reply when the command exits non-zero, as a shell tool's is.

## Declared interface

Hidden scenarios may use only what's listed here. The steps to start and stop Orbit were run against main at `1a7efad` on 2026-12-30, with today's settings.

**What scenarios may call**

- **Settings:** the fields of `HabitatSettings`: `memory_mb`, `agent_memory_mb`, `reader_memory_mb` (phase 1), `pod_commands` and `local_pods` (phase 2).
- **The tool:** `run_command(command, timeout_minutes=10)`, called as any Orbit tool is. Its reply is a `Reply(text, is_error)` holding the exit status and the output. A role without the tool gets today's refusal.
- **What an agent was started with:** `launcher.launches[n].agent.role` and `launcher.launches[n].tools`.
- **What a container was allowed:** `spec.memory` and `spec.kind` of each `(id, spec)` in `runtime.started`. An agent's turn has the kind `turn`.
- **How a command is run:** through the same step runner as a check. It gets a `VerificationStep` whose `command` is `("sh", "-c", <the command line>)`.
- **Task results:** the events and commands of `orbit.protocol`, as today.
- **The work's files:** a coder script makes its work change a file by setting `checkouts.copy_changes[FakeTree.path] = {".orbit/config.toml": <text>}` on the `FakeCheckouts` it passed in `habitat_checkouts` (`FakeTree` from `tests/agent_fakes.py`), before `complete_task`; the claim loads that text as the project's config, its added task checks running after the configured ones.

**How a test starts Orbit, in this order**

1. `runtime = LocalRuntime()` from `tests/local_runtime.py`. To limit the runner's memory, subclass it so that `async def find_capacity(self) -> Memory` returns `convert_megabytes(<MB>)`.
2. `tree = FakeTree()` and `store = keep_proven("w1", {"store": FakeStore(workspace_id="w1"), "tree": tree})`, all from `tests/agent_fakes.py`. This is what must be true first: the store holds a proven image. Without it, Orbit starts the forge smith instead of the coder, because passing `habitats` turns off the helper's own proven image.
3. A step runner, `async def run_step(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome`. It records the step and returns `StepPassed(<output>)`, or for a failure `StepFailed(<output>, exit_status=1)`.
4. A script for each agent, `async def coder(call) -> TurnEndReason`. It calls tools with `await call("run_command", command="…")`, calling `get_task` first because Orbit refuses the rest until then, ends with `complete_task`, and returns `"completed"`.
5. The host:

```python
host, _, launcher = session_for(
    coder,
    workspace_id="w1",
    habitats=LOCAL_HABITATS.model_copy(update={"memory_mb": 3000}),
    habitat_runtime=runtime,
    habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
    store=store,
    tree=tree,
    verification=Verification(run_step),
    task_checks=(VerificationStep("Smoke", ("smoke",)),),
)
```

6. The server around it: `plane = served(host, parts=PlaneParts(habitat=replace(ROOMY_HABITAT, container_capacity=runtime.find_capacity)))`, then the start step, `await plane.start()`.
7. `await run(host)` adds one task, runs it and returns its events. For anything else, use `send(host, <command>)` and `payloads(host)`.
8. `await plane.close()` brings it down, on failure too.

`LOCAL_HABITATS` and `LOCAL_MIRROR` are in `tests/habitat_path.py`, and `FakeCheckouts` in `tests/habitat_fakes.py`. `session_for`, `served`, `run`, `send`, `payloads` and `ROOMY_HABITAT` are in `tests/agent_fakes.py`. In `src/orbit/agent`, `HabitatCheckouts` is in `application/habitat_builder.py`, `PlaneParts` in `application/control_plane.py`, `Verification` in `application/verifier.py`, `ContainerPlace` in `application/ports.py`, `Memory` and `convert_megabytes` in `domain/memory.py`, and `VerificationStep`, `StepOutcome`, `StepPassed` and `StepFailed` in `domain/verification.py`.

Checked against the code on 2026-12-30: `keep_proven`'s second parameter is an options mapping holding `store` and `tree`; `run(host, *tasks)` adds its one default task only when given none; `send` and `payloads` take a host or a session; `StepFailed`'s `exit_status` defaults to `None`, meaning the step couldn't start, so a failure passes `exit_status=1` as above.

**What scenarios can't cover.** A hidden run has no network and no Podman, and `LocalRuntime` only writes down what a container was given. So real memory limits, swap, kills, mounts, `/tmp` between commands and leftover processes belong to the real-Podman tests in the tasks. `LocalRuntime` also gives every image the same id, so a scenario can't tell the habitat from a forge image. Asking the forge smith for a tool, and landing its recipe, are tested by the coder's own tests.

A task that changes anything here, one of these helpers included, updates this section and adds an `Interface changed:` line to its summary.

## Scenarios

Phase 1:

- A reader's turn holds reader_memory_mb: Given reader_memory_mb = 700 and memory_mb = 3000, When a coder's task lands and its reviewer runs, Then the reviewer's turn container is allowed 700 MB.
- A shell turn keeps memory_mb: Given agent_memory_mb = 1500, reader_memory_mb = 700 and memory_mb = 3000, When a coder's task runs, Then the coder's turn container is allowed 3000 MB.
- Zero means no limit: Given reader_memory_mb = 0, When a coder's task lands and its reviewer runs, Then the reviewer's turn container has no memory limit.

Phase 2:

- An unlisted workspace is unchanged: Given pod_commands is empty, When a coder's task runs, Then the coder is launched without run_command and its turn is allowed memory_mb.
- A listed coder gets run_command: Given pod_commands lists the workspace and agent_memory_mb = 1500, When a coder's task runs, Then the coder is launched with run_command and its turn is allowed 1500 MB.
- A command runs through the step runner: Given pod_commands lists the workspace, When the coder calls run_command with a command line, Then the step runner gets a step whose command is sh -c with that line, and the reply holds its exit status and output.
- A failing command is an error reply: Given pod_commands lists the workspace and the step runner fails the command with exit status 1, When the coder calls run_command, Then the reply is an error holding exit status 1 and the output.
- No tool without the switch: Given pod_commands is empty, When the coder calls run_command, Then the call gets today's refusal of a tool the role lacks.
- A new failing check stops the landing: Given a coder's work adds a task check to .orbit/config.toml that fails, When the coder claims the task done, Then the claim fails on that check and the task doesn't land.

## How it will be built

Phase 1:

1. Write this record.
2. Three memory sizes: `HabitatSettings.agent_memory_mb` and `reader_memory_mb`, `MemorySizes` (fields `pod`, `agent`, `reader`) in `domain/memory.py` with `choose_turn_memory(level, sizes)` and `name_memory_setting(level)`, `find_memory_sizes(settings)` in `domain/habitat_settings.py`, `RunSite.memory` becoming a `MemorySizes`, turns holding their level's size, and `--memory-swap` at twice the limit.
3. Tell a kill for memory: the runner reads the container's cgroup `memory.events` (`orbit.agent.domain.cgroup_memory`, `parse_memory_events`), its exit frame says the process was killed for memory, the launchers raise `KilledForMemory`, and the turn's outcome says so through `word_memory_kill`.
4. Keep every run's conversation: `ConversationKeeping` gains `"run"` in place of `"dropped"`, `IdentityHomes.prepare_run_conversation`, `remove_run_conversation` and `remove_run_conversations`, the folder dropped with the run's place and all of them as Orbit starts.
5. Carry on after a kill: `AgentRun` resumes a turn killed for memory once with `RESUME_AFTER_KILL`, stopping held checks first, and fails naming the setting otherwise.
6. Record memory use: the runner samples a turn container's cgroup every 10 seconds (`parse_memory_stat`), its peaks read as the turn ends into `TurnMemory`, on the turn span and in the store's `turn_memory` table.
7. `orbit habitat memory`: the protocol command `ReadMemoryUse` and event `MemoryUse`, the rules in `orbit.headless.habitat_progress`, and the CLI command.
8. One image for roles that can't run commands: `choose_run_start(role, level, record)`.
9. The forge smith: `habitat-builder` at the `write` level, and `habitat-builder.md` rewritten.

Phase 2, as it landed, in this order:

1. The memory line's holder kinds: `[habitats] pod_commands` and a memory line keeping room for a Forge pod (`choose_memory_line`, `pod_room`), each hold naming its kind (`HolderKind`: `agent`, `pod` or `round`) and whether it lends (`MemoryHolding`).
2. `local_pods`: `[habitats] local_pods` capping the Forge pods running at once (`MemoryGate`, `pod_count`, `GateRules`).
3. Running one command: `PodCommands` in `application/pod_commands.py`, one command line with `sh -c` in a fresh Forge pod through the step runner, coming back as a `CommandRun`.
4. The `run_command` tool: shell-level roles in listed workspaces launched at `write` with `run_command` (`choose_command_place` and `choose_launch_level` in `orbit.agent.domain.command_places`).
5. Showing calls and waits: `run_command` drawn as a shell command, its memory wait labelled `command` (`COMMAND_WORK`), and the `orbit.pod_command` span (`trace_command`).
6. Telling the agents: `run-command.md` (`read_run_command_advice`, `Agents.run_command_advice`) for agents granted `run_command`.
7. Proving a coder's recipe without landing it: `Recipe` (`read_recipe`, `name_recipe`), `RecipeImage` in the store's `recipe_images` table, and `choose_work_image` choosing each piece of work's image from its own recipe.
8. Landing it with the change: `refuse_habitat_change` letting a proven recipe land (`RecipeLandings`, `take_recipe_image`), and asking the forge smith again when the base's recipe moved (`make_rebase_need`).
9. Holding `needs_habitat`: the call held while the forge smith works (`AgentRun._hold_need`, `HabitatWaits.hold`, `NEED_WAIT_LIMIT`).
10. A new check must pass before it lands: `find_added_checks` in `orbit.agent.domain.added_checks`, the work's config read by `WorkCheckReader` and loaded through `LoadChecks`, its added and edited task checks run on the claim, the recheck and `run_check`, and `coder.md`'s "Adding a check". This task also set this record's status to done.

## Out of scope

- Phase 3 of the design, and anything preparing for it, until the owner's trial passes.
- The experiment and the trial, which the owner runs.
- Forge pods and a forge on a cluster.
- Renaming settings, commands, stored records and messages.
- Limiting CPU, and separate network rules for agents and Forge pods in one repository.
- Several coders in one repository.
- Letting the forge smith run commands in a half-finished image.
