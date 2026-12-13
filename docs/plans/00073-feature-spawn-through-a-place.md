---
type: plan
title: Spawn through a place requirements
status: in-progress
date: 2026-12-13
---

# Spawn through a place requirements

The requirements for step 1 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code; this record stands without it. Step 1 changes nothing a user sees: it puts every agent and check-step process start behind one port that a later step can point at a container.

## Goal

Every agent and verification step runs today as a host process of Orbit's own user: agents through `processes.spawned` (by way of `cli_turns.started`), steps through `run_process` (by way of `checks.run_step`), each with Orbit's whole environment minus a few variables. The Habitat Builder will run them in containers instead. This step makes the seam: a place each process runs in, a spawner that starts a command in a place, and an agent environment built by an explicit rule, with today's behaviour the only one wired.

## Definition of done

- The existing suite passes, with only the test fakes of the changed signatures updated.
- A test shows a fake spawner receives every agent command (Claude Code runs and conversations, Kiro turns) and every verification step command, each with its place, cwd and environment.
- `lint-imports` passes.

## Places

1. `HostPlace` (no fields) and `ContainerPlace(container_id: str, cwd: str)`, frozen dataclasses in `orbit/agent/application/ports.py`, with `Place = HostPlace | ContainerPlace`. Over a `cwd` on `HostPlace`: on the host, the launch's `cwd` and the step's root already say where.
2. `AgentLaunch` gains `place: Place = HostPlace()`. Nothing sets another place yet, so every agent runs on the host.
3. `StepRunner` gains the place as a third argument: `Callable[[VerificationStep, str, Place], Awaitable[StepOutcome]]`. Every caller passes `HostPlace()` where it picks the step's root. Over a default argument: a `Callable` alias can't have one, and an explicit argument makes every caller say where its steps run.

## Spawning

4. A `Spawner` Protocol in `ports.py` with one method, `spawn(command, place, *, cwd, env, tag, stdin, stdout, stderr, limit)`, returning an async context manager over an `asyncio.subprocess.Process`, and raising `OSError` when the program can't start, as `spawned` does. Over a bare `Callable`: keyword options read better on a method.
5. `HostSpawner` in `orbit/agent/external/processes.py` implements it over `spawned` with `Reach.EVERYTHING_STARTED`, so everything a run starts is still killed when it ends. Given a `ContainerPlace` it raises `OSError` saying no habitat runtime can start it, so it shows as today's start failure. Over running it on the host anyway, which would hide a wrong place.
6. `cli_turns.started`, `ClaudeCliRunner` and `KiroAcpRunner` take the spawner through `RunnerWiring`, which gains `spawner: Spawner`, and spawn in `launch.place`. `checks.run_step` becomes `build_step_runner(spawner) -> StepRunner`, starting each step through the spawner with today's environment (Orbit's plus `NO_COLOR=1`) and today's outcomes. The CLI's composition root (`cli/backend.py`, through `cli/runtimes.py` for the launchers) builds one `HostSpawner` and passes it to both. Over a module-level default spawner: the composition root is the one place that chooses.
7. `run_process` and `spawned` stay for git, cloning and MCP stdio servers, which run on Orbit's side in every design.

## Agent environment

8. `build_agent_env(environ, allowed, dropped) -> dict[str, str]` in a new Domain module, `orbit/agent/domain/agent_env.py`: the variables of `environ` that `allowed` names, minus those in `dropped`. `allowed` is a collection of names or `EVERY_VARIABLE`, the one member of an enum `InheritedVariables`, meaning all of them; both runtimes pass `EVERY_VARIABLE` for now, so behaviour is unchanged. Over a bool or `None` for "all": a named value says what it means. Over the design's one-argument form: Domain receives the environment as a parameter, and the runtimes drop different sets today.
9. Claude Code's `agent_env` builds its inherited part with it, dropping what it drops today (the effort variable, Orbit's OTLP header variables, and the content opt-ins and trace variables it never passes on), then adds what it adds today. `build_kiro_env` is replaced by a call dropping only the OTLP header variables, as today.

## How it will be built

1. Write this record.
2. Add `build_agent_env` and move both runtimes' environments onto it.
3. Add the places, the `Spawner` port and `HostSpawner`, and start agents through them.
4. Give `StepRunner` its place, start steps through the spawner with `build_step_runner`, and mark this record done.

Names later steps use: `HostPlace`, `ContainerPlace`, `Place`, `Spawner`, `HostSpawner`, `RunnerWiring.spawner`, `build_step_runner`, `build_agent_env`, `InheritedVariables.EVERY_VARIABLE`.

## Out of scope

- Any container: `ContainerPlace` has no spawner until the runner exists (Habitat Builder step 2) and runs move into habitats (step 7).
- An allow-list narrower than today's environment: step 7 builds one per run.
