---
type: plan
title: Build and prove requirements
status: in-progress
date: 2026-12-13
---

# Build and prove requirements

The requirements for step 5 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code and spikes S1, S3 and S4 (`docs/plans/00070-…`, `00072-…`, `00071-…`); this record stands without the design. Everything here runs only with `[habitats] enabled`; with it off, nothing changes.

## Goal

A habitat is proven when the repository's own checks pass in it (design decision 8). This step builds each repository's habitat image through `orbit runner` from a checkout at the base, adds the agent slice on top, proves the result by running `[setup]` and the task checks in fresh containers, records the digests and the proof, and rebuilds when a landing changes one of the habitat's inputs. Agents still run on the host; step 7 moves them.

## Definition of done

- Orbit's own repository builds from `deploy/Containerfile` target `toolchain`, gets its slice and its proof passes (a real-Podman test, and by hand against the test Podman).
- A repository whose check calls a program the image lacks ends `broken`, with the failing step and its output in `last_failure`.
- A landing that edits `uv.lock` marks the habitat `stale` and runs a rebuild, while the record keeps the old proven digest until the new one is proven.
- With `[habitats] enabled` off, every existing test passes unchanged.

## Settings

1. `[habitats] runner` (default `unix:///run/orbit/runner.sock`): where `orbit serve` reaches `orbit runner`. `[habitats] tools_image` (default `localhost/orbit-tools:latest`): the image the slice copies the runtimes from, built from `deploy/Containerfile`'s `orbit-tools` stage until step 11 publishes it. Over a published default now: nothing is published before step 11.
2. A runner that doesn't answer makes the build fail with `broken` and a message naming the socket.

## Building

3. The runner gains `build` (a context directory inside its roots, a Dockerfile path inside the context, an optional target, labels) and `add_slice` (a habitat image and the tools image). Both stream the build's output and end with the image's id, which Orbit records as the digest. Images carry `orbit.runner=<id>`. Builds use the open network until step 9.
4. The build context is a checkout made from the mirror at the base commit (`GitCheckouts.make`), dropped when the build ends however it ends.
5. The slice is a generated Dockerfile, written by the runner in a directory of its own: `FROM <habitat>`, copy `/opt/orbit-tools/bin` from the tools image onto `PATH`, and make sure a user with uid 1000 and a writable home exists (add `orbit-agent` when no user has uid 1000). Runs use the numeric `1000:1000`. Over requiring the name `orbit-agent`: many dev images already have a uid-1000 user. `git` when missing and the identity's other setup come with step 7.
6. `base_digest` stays empty in this step. Over resolving the `FROM` image's digest now: it needs inspecting the build's stages, and nothing reads it before step 11.

## Proving

7. The proof runs on the slice image, the image runs and verification will use. It makes a proof checkout at the base, mounts the mirror read-only at its own path (the checkout's alternates need it), and:
   - runs `[setup]` once in a container with the checkout writable, so what it installs (a `.venv`, `node_modules`) stays in the checkout, as setup does in a worktree today;
   - runs each task check in a fresh container of its own with the checkout as an overlay, so no step sees another's writes (decision 14).
   Over setup as an overlay step: its installs would be thrown away before the checks that need them.
8. Until user namespaces land (step 7, after the owner confirms the runner can run them), build and proof containers run as the image's root user, so files setup writes stay Orbit's (spike S4). Proof containers get only `NO_COLOR=1` and the image's own environment, never Orbit's.
9. The proof holds one check slot for its whole run, as the startup check does, and while `[habitats] enabled` it replaces the startup check.
10. With no task checks configured, the habitat ends `broken` with "No task checks are configured to prove this habitat; add verification steps to .orbit/config.toml." Proposing checks for the owner to confirm comes with step 6.
11. Each proof is stored in `habitat_proofs` with its digest, commit, times, outcome and output (trimmed as `last_failure` is). On success the record gets the new digests, `built_at_commit`, the inputs' blob ids, the verify steps, `proven_at`, state `proven` and no `last_failure`. On failure it gets state `broken` and `last_failure`, the failing step's name and the end of its output, and keeps the digests of its last proven build.

## When it builds

12. When a workspace opens with a Dockerfile and its habitat is `none`, `stale`, or `building`/`proving` (left by a stopped orbit), Orbit builds and proves it. A `broken` habitat waits for a change of its inputs or the owner's rebuild.
13. One build per workspace at a time; a second request while one runs is refused.
14. The habitat's inputs are its Dockerfile, `.dockerignore`, the `[habitat] inputs` and `[setup] watch` paths, and these patterns at any depth: `uv.lock`, `poetry.lock`, `Pipfile.lock`, `requirements*.txt`, `package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `Cargo.lock`, `go.sum`, `Gemfile.lock`, `composer.lock`, `.tool-versions`, `mise.toml`, `rust-toolchain`, `rust-toolchain.toml`, `.python-version`, `.nvmrc`, `Containerfile`, `Dockerfile`.
15. After each landing, Orbit compares the inputs' blob ids at the new base with the record's (`find_stale_inputs`); any difference marks the habitat `stale` and queues a rebuild. The proven digests stay in the record until the rebuild is proven.

## Commands and events

16. `HabitatProgress` (`workspace_id`, `phase`: `build`, `slice` or `prove`, `line`), throttled to one line per 500 ms, the last line of a phase always sent.
17. `BuildHabitat` (`workspace_id`) asks for a build and proof; refused while one runs, when `[habitats] enabled` is off, or when the workspace has no Dockerfile, each with its reason.
18. `orbit habitat status [WORKSPACE]` prints the habitat of each served workspace (or the one named): state, source, Dockerfile and target, digest, proven time and failure. `orbit habitat build [WORKSPACE]` sends `BuildHabitat` and follows `HabitatProgress` and `HabitatChanged` until it ends `proven` (exit 0) or `broken` (exit 1). Both are headless workflows speaking only the protocol, as `orbit status` does.

## How it will be built

1. Write this record.
2. Add the runner's `build` and `add_slice`, and `HabitatRuntime.build` and `add_slice` on `RunnerClient`.
3. Add `[habitats] runner` and `tools_image`, a `ContainerSpawner` that starts steps in containers through `HabitatRuntime`, step environments by place, and wire `RunnerClient` into the backend when habitats are enabled.
4. Add the Domain rules: `HABITAT_INPUT_GLOBS`, `find_habitat_inputs`, `find_stale_inputs`, `choose_proof_steps` and the record's transitions.
5. Add `HabitatBuilder` (`orbit.agent.application.habitat_builder`): build, slice and prove, `HabitatProgress`, proofs stored, started when a workspace opens, in place of the startup check.
6. Mark habitats stale after a landing that changes an input, and rebuild.
7. Add `BuildHabitat`, `orbit habitat status` and `orbit habitat build`, and mark this record done.

## Out of scope

- Agents and task verification in containers: step 7. The `habitat-builder` role and `ConfirmHabitat`: step 6. Network filtering and build arguments: step 9. Memory limits on containers: step 8.
