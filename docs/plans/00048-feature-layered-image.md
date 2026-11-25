---
type: plan
title: Layered image requirements
status: done
date: 2026-11-10
---

# Layered image requirements

This is the record of what was agreed for building orbit's container image as a layer over any developer image: the decisions, the options turned down, and how the work lands.

## Goal

`deploy/Dockerfile` builds an image of `orbit serve` on a fixed `python:3.14-slim` with orbit's own choice of tools. Orbit can't know a developer's toolchain in advance, so the image becomes a layer that can be put on top of almost any developer image, which supplies the toolchain (git, the agent CLI, compilers, uv and so on). A plain build with no arguments still gives today's image.

## Shape

1. `deploy/Dockerfile` takes `ARG BASE_IMAGE`, and its final stage is `FROM ${BASE_IMAGE}`. The default is a `toolchain` stage in the same Dockerfile. Over a fixed base: orbit can't know your toolchain.
2. The `toolchain` stage is today's base: `python:3.14-slim` with git, curl, ca-certificates, Node.js LTS, Claude Code pinned by `CLAUDE_CODE_VERSION`, and uv. A plain build gives the same tools as now. Over a bare default: that would change today's image.
3. Orbit is built in its own `orbit-bundle` stage, with orbit's pinned uv and a uv-downloaded Python 3.14, into a self-contained `/opt/orbit`, which the final stage copies in. Over using the base image's uv: an old uv, or none, would break the build.
4. `orbit-bundle` is documented as a stage a user's own Dockerfile can `COPY --from`. Over the build argument alone: it covers people who already maintain a Dockerfile.
5. With a user's own base, the layer installs nothing besides orbit: no git, agent CLI, curl, Node or uv. Over installing missing tools with apt or dnf: the user owns their toolchain.
6. Supported bases are any glibc Linux. Over apt-only bases: too narrow. Over Alpine too: it needs musl builds of everything.
7. Only `orbit` goes on `PATH`, as `/usr/local/bin/orbit`. Orbit's Python stays private, and `PATH` is no longer prefixed with orbit's venv. Over today's prefix: it shadows the user's `python` when agents run their checks.
8. Orbit always uses its own Python, the default image included. Over reusing a matching base Python: two build paths, and it breaks when the image upgrades its Python.

## User and environment

9. If a user with the build's UID exists in the base, it is reused; otherwise `orbit` is created. The same goes for a group with the GID. Over always creating one: that fails on images with `ubuntu` or `vscode` at UID 1000. Over creating none: tools that need a user entry in `/etc/passwd` complain.
10. `HOME` stays `/home/orbit`, and the `ORBIT_*` and `CLAUDE_CONFIG_DIR` variables, the entrypoint, the workdir and the port are unchanged. Over the reused user's own home: the mounts would vary per image.

## Compose

11. Compose passes `BASE_IMAGE: "${ORBIT_BASE_IMAGE:-toolchain}"`, set from `deploy/.env` or the shell. Over editing compose: this matches how `UID` and `GID` are passed.
12. The healthcheck asks `https://127.0.0.1:7433/readyz` with orbit's private Python, not curl. Over requiring curl: one fewer tool expected of the base. Over an `orbit health` command: more scope.

## Missing tools

13. When git can't be started because it's missing, the message gains a hint, "Install git or put it on PATH: orbit needs it to work in a repository.", on every path where orbit runs git, so `orbit serve --add` and the local TUI exit with status 2 saying so. Over an entrypoint script as well: the same check in two places.
14. Workspaces outside git keep working without git. While restoring served workspaces, each one in a repository is skipped with that warning, as today for any workspace that can't be opened. Over exiting before opening anything: duplicate checks, and it blocks non-git workspaces.
15. A missing agent CLI keeps today's runtime message and exit status 2.

## Edge cases

16. A base that ends with a non-root `USER`: the layer runs its setup as root and ends as the run user.
17. No `groupadd` or `useradd` in the base: the build fails with "orbit's layer needs groupadd and useradd in the base image (shadow-utils or passwd)".
18. A base that isn't glibc: the build fails at a check step with "orbit's layer needs a glibc Linux base image".
19. No git at build time: the build succeeds, as `safe.directory` is set through `GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_0` and `GIT_CONFIG_VALUE_0`, not `git config --system`.
20. The base's own `ENTRYPOINT`, `CMD`, `HOME`, `ORBIT_*` variables and `/usr/local/bin/orbit` are replaced by orbit's.

## Done

21. `tests/test_deploy.py` checks the new Dockerfile and compose text, and `deploy/smoke.sh`, run by hand, builds on the default base, `ubuntu:24.04` and a devcontainer image. Over text checks only: nothing would ever build the image. Over CI: there is no CI yet.

## Decided by the planner

22. The stages are named `toolchain` and `orbit-bundle`, and the compose variable `ORBIT_BASE_IMAGE`.
23. `orbit-bundle` builds on `debian:bookworm-slim` with orbit's pinned uv, the Python in `/opt/orbit/python` (`UV_PYTHON_INSTALL_DIR`, `UV_PYTHON_PREFERENCE=only-managed`) and the venv in `/opt/orbit/.venv`. `/usr/local/bin/orbit` is a POSIX sh launcher, `exec /opt/orbit/.venv/bin/python -I -m orbit "$@"`, written in the final stage with mode 755 over any orbit the base has. Over a symlink to the venv's `orbit` script: its shebang runs the private Python unisolated, so a base's `PYTHONPATH` shadows orbit's locked packages and a `PYTHONHOME` stops the interpreter. `-I` ignores them in orbit's Python alone, without clearing them from the environment of the agents orbit starts; the glibc check (24) and both healthchecks (12) run the private Python with `-I` too.
24. The glibc check runs `/opt/orbit/.venv/bin/python -I -c ''` in the final stage and prints the message of 18 if it fails.
25. `smoke.sh` uses `orbit --help`, as orbit has no `--version`, and checks that the base's `python3`, if any, isn't under `/opt/orbit`, and that a base without git makes `orbit serve --add /workspace` exit with status 2 and the git message.
26. The git hint is passed as `start_failure`'s `missing_hint` by the git wrapper in `orbit.agent.external.git`.

## How it will be built

1. Write this record.
2. Split the Dockerfile into `toolchain`, `orbit-bundle` and final stages: `BASE_IMAGE` defaulting to `toolchain`, the private Python under `/opt/orbit`, the `/usr/local/bin/orbit` symlink, no `PATH` prefix; in compose `ORBIT_BASE_IMAGE` and the Python healthcheck; text tests and README. The default build behaves as today.
3. Make the final stage work on any glibc base: switch to root for setup, reuse an existing user and group, the `useradd` and glibc messages, `safe.directory` through the environment; text tests and README.
4. Hint at installing git when it can't be started: `missing_hint` in `orbit.agent.external.git`, tested with a `PATH` without git, for a repository workspace and a non-git one.
5. Add `deploy/smoke.sh`, and README sections on `ORBIT_BASE_IMAGE` and on `COPY --from=orbit-bundle` in a user's own Dockerfile.

## Out of scope

- Alpine and other musl bases.
- Installing git, an agent CLI, curl, Node or uv onto a user's base.
- Running the image build in CI.
- An `orbit health` command.
