---
type: plan
title: Spike S4, Kiro state, file ownership and disk use
status: in-progress
date: 2026-12-13
---

# Spike S4, Kiro state, file ownership and disk use

Spike S4 of the Habitat Builder design (`.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`; this record stands without it): what Kiro keeps in its state directory, which user mapping lets Orbit commit files a run's container wrote, and what each mapping costs in disk. Steps 7 (runs in habitats) and 8 (container lifecycle) follow its result. It changes no code.

## Why

- **Decision 21.** Each turn's container mounts only a runtime's login and conversation files from a per-identity state volume; for Kiro that is `~/.local/share/kiro-cli`, mounted whole. Everything else in the container's home is written fresh each turn, so a compromised turn can't plant something that runs next turn. That holds only if that directory holds nothing that runs.
- **Decisions 18 and 30.** A run's checkout is a directory on a volume that `orbit` and the runner share at the same path. The coder's container writes into it as the identity user `orbit-agent`, and Orbit, as its own user, commits what it finds there, without sudo.
- **Decision 15.** Every turn gets a fresh container. On this host Podman makes a full ID-mapped copy of an image the first time a container runs from it under a user mapping other than the image's own (`storage-chown-by-maps`, seen in spike S1 under keep-id). If the mapping differs per container, as `--userns=auto` may choose a new range each time, every turn could copy its habitat image again.

## Questions

1. **Kiro state.** Beside login and conversations, does `~/.local/share/kiro-cli` hold anything that runs or changes how Kiro behaves next time: hooks, settings, agent configs, MCP server configs, scripts, or anything Kiro reads at start-up?
2. **File ownership.** In a container from the test Podman, a non-root user (a numeric uid such as 1000, standing in for `orbit-agent`) writes files and directories into a bind-mounted directory under `$ORBIT_TEST_SCRATCH`. Which uid and gid do they have as seen from Orbit's container, under each mapping: no user namespace (the rootful runner's default), `--userns=keep-id` (with `uid=` and `gid=` as needed), `--userns=auto`, and a fixed `--uidmap`/`--gidmap`? Can Orbit's user then `git add`, `git commit` and delete them in that checkout without sudo, including files a tool made owner-only (mode 600, directories 700)? Does git need `safe.directory`?
3. **Disk use.** Under each mapping of question 2, how much storage does the test Podman use after the first container from an image, after a second, and after ten, each a fresh container removed when it ends? Is the ID-mapped copy made once per image and mapping, or once per container? Is it reclaimed when the containers are removed, only by a prune, or never? Does `--userns=auto` reuse a mapping across containers, and can it be made to (`--userns=auto:size=…`, a fixed range)? Use an image of realistic size (a few hundred MB, such as a Debian image with a toolchain installed), and report both `podman system df` and the graph root's real use (`du`), since the copies may not show in `df`.

## Method

- Every test runs against the test Podman, `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, never plain `CONTAINER_HOST`, with `PODMAN_USERNS` unset and a `HOME` and `XDG_RUNTIME_DIR` the client owns (spike S1). Bind sources stay under `$ORBIT_TEST_SCRATCH`, the same path in Orbit's container and in the test Podman. Everything started is labelled `orbit.test=spike-s4` and removed at the end, images included; nothing is left running.
- Question 1 reads the directory's layout by file and table names only, from a kiro-cli install and Kiro's own documentation. It never copies a credential, token or conversation content into this record.
- Scripts used stay out of the repository; the commands that matter are quoted in the results.
- The test Podman runs rootful inside a rootless outer container with `fuse-overlayfs` storage, as the runner will (spike S1). The results say where a finding might differ on another host.

## Fallback

If no mapping lets Orbit's user commit what a run wrote, collect by `git diff --binary` run inside the container and applied by Orbit. If every mapping that works copies the image per container, choose one that copies once per image (one fixed range for all runs) and say what that gives up.

## Results

Not yet run.
