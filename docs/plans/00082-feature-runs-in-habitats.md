---
type: plan
title: Runs in habitats requirements
status: in-progress
date: 2026-12-14
---

# Runs in habitats requirements

The requirements for step 7 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code and spikes S1 (`00070-spike-s1-nested-podman.md`), S3 (`00072-spike-s3-shared-checkouts.md`), S4 (`00071-spike-s4-state-ownership-disk.md`) and S2 (`00079-spike-s2-mcp-through-gateway.md`); this record stands without the design. Everything here runs only with `[habitats] enabled`; with it off, agents and checks run on the host as today.

## Goal

Agents live in the habitat (design decisions 13–15, 17–19, 21, 29, 33, 36). With habitats enabled, every agent turn runs in a fresh container from its repository's proven slice image, as a mapped non-root user, with only its checkout, its runtime's login and conversation files, and (for the planner) the uploads folder mounted; it reaches Orbit only through the gateway's MCP relay. Every verification step and every agent `run_check` runs in a fresh container of its own from the same image with the checkout as an overlay. A repository whose habitat isn't proven refuses work, except the planner and the habitat builder, which run in a bootstrap image.

## Definition of done

With `[habitats] enabled = true`:
- An end-to-end test with a stand-in runtime inside a test image runs a coder task, verifies it in a second container and lands it.
- From inside a run's container, no `orbit.db`, config directory or main `.git` is visible; reviewers can't write their checkout; the agents pane shows the container.
- A turn that leaves a background process behind leaves no container running once it ends.
- The owner can chat with the planner of a repository whose habitat is `none`, and a coder task there is refused with `habitat-not-ready`.
- Files a run writes in its checkout belong to Orbit's user, who commits them without sudo.

## The test Podman's options and user mapping

1. The owner's check (2026-12-14) found that a user-namespaced container with its own pid and network namespaces runs in the test Podman only with `SYS_PTRACE` added and all of `/proc` unmasked: `cap_add: [SYS_ADMIN, NET_ADMIN, SYS_PTRACE]` and `security_opt: [unmask=/sys/fs/cgroup, unmask=/proc/*]`. `unmask=ALL` alone, or S1's options with `SYS_PTRACE`, still fail; `unmask=ALL` with `SYS_PTRACE`, or `privileged`, work but are wider than needed. `deploy/compose.habitat-dev.yaml` takes these options; the owner recreates `podman-test` by hand, and step 11 gives the runner service the same ones, not `privileged`.
2. Agents run as the mapped non-root user, uid and gid 1000 in the container, mapped to the owner of the runner's roots as the runner's Podman sees them (its root, uid 0, for the rootful runner): `--uidmap 0:1:1000 --uidmap 1000:<owner>:1 --uidmap 1001:1001:64536` and the same for gids. Over root in the container: a compromised turn would have root inside it. The runner computes the maps from `orbit runner --owner-id N` (default 0); clients can't send maps.
3. Real-Podman tests that start user-namespaced containers carry their own marker and run only when `ORBIT_PODMAN_USERNS_TESTS=1` is also set, which the owner sets once `podman-test` has the new options.

## Mounts

4. A Domain `choose_mounts(kind, commit, workspace_id, role)` maps each role workspace kind to logical mounts: `worktree` to the coder's writable checkout, `snapshot` to a read-only checkout at the reviewed commit, `copy` to a writable throwaway checkout, `checkout` to a read-only checkout of the base, `none` to no checkout (a working directory inside the container). The planner also gets the repository's `.orbit/uploads/` read-only at `/work/.orbit-uploads/`, named in its instructions.
5. Checkouts are mirror checkouts (`GitCheckouts`) mounted at their own paths, with the mirror read-only at its own path (their alternates need it). Snapshots, copies and read-only checkouts for runs come from the mirror, not from the main repository's worktrees.

## Runtime state and home

6. Each identity (`orbit-agent` for now) has a state directory under `<state>/homes/<identity>/`. A turn's container mounts from it only: for Claude Code, `.credentials.json` and `projects/`; for Kiro, a directory holding `data.sqlite3` with its `-wal` and `-shm` files, and `~/.kiro/sessions` and `~/.kiro/session-index`. Not Kiro's `~/.local/share/kiro-cli` whole: spike S4 found it holds a `node` executable and packages that run. Everything else in the container's home (Claude Code's settings, hooks and user `CLAUDE.md`, all other `~/.kiro` files, Kiro's agent configs) Orbit writes fresh each turn, and it goes with the container.
7. On first use, an empty identity state is seeded by copying Orbit's own user's login files for that runtime; Orbit's own copy is left in place. Over moving them: the owner's host login keeps working.

## Runs

8. Each agent turn starts a fresh container from the repository's proven slice digest (the bootstrap image for the planner before its habitat is proven and for every `habitat-builder` run), with the turn's mounts and home files, runs the runtime in it through `ContainerPlace`, and removes the container when the turn ends, on every path. Its environment is allow-listed: the runtime's own variables Orbit sets today, `HOME`, `PATH`, the MCP URL and token, and nothing else of Orbit's.
9. Verification steps and agents' `run_check` each run in a fresh container from the digest the run used, with its checkout as an overlay, and record that digest as the check's environment for check reuse (in place of `host`).
10. Check reuse's stray-process check lists every process in the turn's container through the runner's `processes` request (pid and start time), with the baseline retaken at the first tool call of each turn, of any kind, so whatever the agent starts in the turn is a stray: an Orbit call scans it before it's answered, while a foreign first call, or one starting while the scan runs, refuses it, as its tool may run before the scan lands, and the turn reuses nothing; as the stream and Orbit's tool calls arrive by separate channels, the baseline is trusted only once the stream reports the start of the call that took it, the turn's first start of one of Orbit's tools, and a foreign start the stream reports before that refuses it even when its scan has landed, while a claim's verification waits for that start as it does for its `complete_task` start, within the same five seconds, else reuses nothing; a failed scan or a missing container reads as unknown, and nothing is reused.
11. A command that starts work in a repository whose habitat isn't proven is refused with `habitat-not-ready`: "This repository has no proven habitat yet; build one first." The planner and the habitat builder are exempt.
12. The bootstrap image is a `bootstrap` stage in `deploy/Containerfile` on `cgr.dev/chainguard/wolfi-base` with git and CA certificates, built locally until step 11 publishes it, with the agent slice added like any habitat's; `[habitats] bootstrap_image` names it (default `localhost/orbit-bootstrap:latest`).

## Reaching Orbit

13. The runner starts and keeps one gateway container on its internal network and its own network, relaying MCP to `orbit serve`, as spike S2 recommends; run containers sit on the internal network alone. Orbit's MCP host also listens where the gateway can reach it, and contained agents get the gateway's URL with their bearer token. The relay's form and the networks' options follow S2's results and are settled in the gateway task.

## How it will be built

1. Write this record.
2. Give `podman-test` the user-mapping options and add the owner's check to spike S4's record.
3. Map the container's user to the roots' owner in the runner (`--owner-id`), with the user-namespace test marker.
4. Add `orbit.agent.domain.mounts` (`CheckoutMount`, `RuntimeStateMount`, `UploadsMount`, `choose_mounts`) and turn each role's workspace into mirror checkouts and binds when habitats are enabled.
5. Add identity state directories, seeding, and home files written fresh into each container.
6. Run verification steps and `run_check` in fresh containers from the run's digest, recorded for check reuse.
7. Add the runner's `processes` request and scan the turn's container for check reuse.
8. Add the `bootstrap` stage, `[habitats] bootstrap_image`, and refuse work with `habitat-not-ready`.
9. Start the runner's gateway and let Orbit's MCP host listen for it.
10. Run each agent turn in a fresh container through `ContainerPlace`, with the agents pane showing it.
11. Prove it end to end, and mark this record done.
