---
type: plan
title: Images and compose requirements
status: in-progress
date: 2026-12-19
---

# Images and compose requirements

The requirements for step 11 of the Habitat Builder design, `.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`, checked against the code and spikes S1 (`00070-spike-s1-nested-podman.md`, with the owner's user-mapping check in `00071-spike-s4-state-ownership-disk.md`) and S6 (`00081-spike-s6-chainguard-images.md`); this record stands without the design. It's the last step: it ends at a checkpoint where the owner rebuilds and restarts the stack.

## Goal

Orbit becomes one container that never runs repository code, beside a runner container that alone holds Podman (design decisions 1, 4, 5, 31–35). Every agent and every check runs in a habitat; there is no host mode left.

## Definition of done

- `podman-compose up -d` on a rootless host starts the stack, and `deploy/smoke.sh` passes, building Orbit's own habitat and running one task in it.
- `orbit serve` with no runner reachable refuses to start and says why.
- The file-level tests in `tests/test_deploy.py` and every check in `.orbit/config.toml` pass.
- Then Orbit stops and asks the owner to rebuild (`podman-compose build`), restart (`podman-compose up -d`) and run `deploy/smoke.sh`. The rebuilt Orbit runs only in habitats, so its first job is proving its own. A failure the owner reports becomes the next task.

## Images

1. `orbit`, the final stage of `deploy/Containerfile`: `${ORBIT_CHAINGUARD_REGISTRY}/wolfi-base:latest` (default `cgr.dev/chainguard`) with `git`, `shadow` and `posix-libc-utils` from Wolfi, `/usr/local/bin` made, Orbit's bundle and its launcher, and the user and private directories as today; no toolchain, no runtimes, no `BASE_IMAGE`. Entrypoint `orbit serve`; the runner starts the gateway from it with `orbit egress`.
2. `orbit-runner`, its own target: `quay.io/podman/stable:v5.6` with Orbit's bundle and launcher, and an entry script that does S1's cgroup step and isolation override, then runs `orbit runner`. Over Wolfi's Podman (decision 34's preference): spike S6 found its builds need the host's network, which would let a habitat build bypass the gateway's allow-list (decision 20); the Podman image S1 proved builds on the run networks. Wolfi's Podman can replace it once that's solved.
3. `orbit-bootstrap`: the `bootstrap` stage (`wolfi-base` with `git`, `ca-certificates`, `shadow`, `posix-libc-utils`), its slice added by Orbit like any habitat's.
4. `orbit-tools` stays as the slice's source; `toolchain` stays on Debian as the source of Orbit's own habitat (Playwright's libraries install only on Debian and Ubuntu), and gains a pinned, checksum-checked `podman-remote` for the real-Podman tests.
5. Images on a public base pull `:latest`. Recording the digest each build got in the image's labels is left for later. Over recording it now: it needs a build wrapper compose doesn't have, and nothing reads it yet.
6. Running Orbit on a developer image of one's own (`ORBIT_BASE_IMAGE`, `docs/serving/own-image.md`) ends: toolchains come only from habitats.

## The stack

7. A `runner` service from `orbit-runner`, in the default rootless namespace (`userns_mode: host`), with `/dev/fuse`, `cap_add: [SYS_ADMIN, NET_ADMIN, SYS_PTRACE]` and `security_opt: [unmask=/sys/fs/cgroup, unmask=/proc/*]`, the options the owner's check proved, not `privileged`. Its inner storage is a volume of its own. It runs `orbit runner` with `--owner-id 0`, `--gateway-image localhost/orbit:latest` and its roots.
8. `orbit` and `runner` share the runner's socket volume (`/run/orbit`, `[habitats] runner` pointing there) and decision 30's directories as named volumes at the same paths in both: checkouts, homes, mirrors and contracts under Orbit's state directory, and the projects folder (read-only in the runner, for the planner's uploads). Nothing else of Orbit's is in the runner.
9. The images agents run on (`localhost/orbit:latest` for the gateway, `localhost/orbit-tools:latest`, `localhost/orbit-bootstrap:latest`) must be in the runner's own Podman: `deploy/setup.sh` builds them and loads them into the runner (`podman save | podman-compose exec -T runner podman load`), through a script of its own (`deploy/load-images.sh`) the owner runs after each rebuild.
10. The OpenTelemetry collector moves to `cgr.dev/chainguard/opentelemetry-collector-contrib:latest` with `--config` passed. nginx, Tempo, Loki, Prometheus and Grafana stay on their current images (S6: no free Chainguard image fits). `ORBIT_CHAINGUARD_REGISTRY` joins `deploy/.env.example`.
11. `[images]` in the user config (`chainguard`, `mirrors`): Orbit renders `mirrors` into the runner's Podman `registries.conf`, through a runner request, and in `mirrors-only` blocks registries not listed. Registry logins come from `ORBIT_REGISTRIES_AUTH` in `deploy/.env`, the one setting for them, which compose mounts read-only into the runner; `[images]` has no `auth_file`, as compose can't follow the user config. A runner reaching a remote Podman (`--podman-url`) refuses the request, as it can't change that Podman's configuration.

## The test Podman

12. `orbit runner --test-socket PATH --test-scratch DIR`: a repository whose `.orbit/config.toml` sets `[habitat] test_podman = true` (only Orbit's own does) gets that socket and scratch volume mounted into its check containers (verification steps, `run_check`, proofs) at the same paths, with `ORBIT_TEST_CONTAINER_HOST`, `ORBIT_TEST_SCRATCH`, `ORBIT_PODMAN_TESTS=1` and `ORBIT_PODMAN_USERNS_TESTS=1` set. Coders, reviewers and every other run never get it; the runner refuses those mounts on any container that isn't a check. The habitat builder can't set `test_podman` (decision 12, already refused).
13. `deploy/compose.habitat-dev.yaml` gives the `runner` service, not `orbit`, the test Podman's socket and scratch volumes and passes them to `orbit runner`.

## No host mode

14. `[habitats] enabled` goes; habitats are the only way to run. `HostPlace` and the host paths behind it go: the worktree coder tree (the main repository's history reads stay), host check steps and the host startup check. Agents and steps start only through the runner. `orbit serve` (and every command that runs agents in-process) refuses to start when no runner answers, saying where it looked and how to start one.
15. `[habitats] network` defaults to `allow-list`, with `open_network` for named repositories.
16. Tests that run agents and steps do so through a stand-in runtime that runs commands locally, a test double only; production has no host path.

## How it will be built

1. Write this record.
2. Make the final stage the minimal `orbit` image on Wolfi and end `BASE_IMAGE`.
3. Add the `orbit-runner` target and `podman-remote` in `toolchain`.
4. Add the `runner` service, the shared volumes, image loading and the Chainguard collector.
5. Add `--test-socket`, `--test-scratch`, `[habitat] test_podman` and the check-only mount rule, and move the test Podman to the runner.
6. Add `[images]` and the runner's `registries.conf`.
7. Make `allow-list` the default network.
8. Extend `deploy/smoke.sh` to build Orbit's own habitat and run one task in it.
9. Run the tests' agents and steps through a local stand-in runtime.
10. Remove `[habitats] enabled`, `HostPlace` and the host paths, and refuse to start without a runner.
11. Bring the docs in line, mark this record done, and stop at the owner's checkpoint.

## Out of scope

- Publishing images to a registry, and recording base digests in labels.
- Wolfi's Podman for the runner, and Chainguard images for Tempo, Loki, Prometheus and Grafana.
