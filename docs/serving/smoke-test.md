---
type: concept
title: The container smoke test
description: deploy/smoke.sh, which builds orbit's image and checks that orbit runs in it, or checks the running stack's web app through nginx, proves Orbit's own habitat and runs one task in it.
covers:
  - deploy/smoke.sh
---

# The container smoke test

`deploy/smoke.sh`, run by hand from the repository's top level with podman, builds orbit's
image from `deploy/Containerfile` as `orbit-smoke:latest` and checks that `orbit --help` runs in
it. It prints `PASS image` or `FAIL image`, exits non-zero on a failure, and removes the image it
built unless `KEEP=1`:

```sh
deploy/smoke.sh
KEEP=1 deploy/smoke.sh
deploy/smoke.sh stack
```

`stack` builds nothing: it checks the stack `podman-compose up -d` started from `deploy/`. Once
its `orbit` and `orbit-web` containers both show healthy in `podman ps`, waiting up to two
minutes, it asks nginx for `http://127.0.0.1:<port>/healthz` with `Host: localhost`, which
must answer 200, and for `/config.json`, which must name `wss://orbit:7433/`, the control plane
the web app's container joins (see
[The web app's container](container.md#the-web-apps-container)). The port is the one compose
publishes the web app on: `ORBIT_WEB_PORT` from the environment, else the last
`ORBIT_WEB_PORT=` line of `deploy/.env` (read, not sourced, so a commented-out line doesn't
count), else 8433.

Then it proves the stack runs agents, stopping at the first check that fails with a line saying
what failed:

1. The `runner` service must be up in `podman ps`.
2. `orbit habitat build <repository>`, run in the orbit container, must exit 0: the
   repository's habitat built and proven, its own checks passing in it. The repository is
   `SMOKE_REPOSITORY`, by default `${ORBIT_PROJECTS}/orbit`, Orbit's own clone in the projects
   folder, with `ORBIT_PROJECTS` read from the environment or `deploy/.env` as the port is.
   Without either, it fails before running anything.
3. That workspace gets one small task through `orbit batch start --follow`, from a one-stage
   batch named `smoke-<time>` written under `/tmp` in the orbit container: add a line
   `smoke test` to `docs/log.md` under today's date, a change that lands cleanly and anyone can
   see in the log. It waits up to `SMOKE_TASK_TIMEOUT` seconds, 1800 (half an hour) by default,
   for the batch to finish, then requires `orbit batch status smoke-<time>` to say the
   repository is `done`. A timeout, a failed batch or a repository that isn't done fails it.
   Once the task has landed it deletes the batch (`orbit batch delete smoke-<time>`), whose
   session stays: while a batch exists, the web app lists it in place of the workspaces it
   holds, so a smoke batch left behind hid the workspace it ran in. A batch whose task didn't
   land is kept to look at; when the batch finished with the repository not `done`, the failure
   says how to delete it (`orbit batch delete smoke-<time>`), while a timeout or a failed
   `orbit batch start` says only that.
4. No container whose `orbit.started-by` label names an `orbit serve`, a value such as
   `serve-0123456789abcdef`, may be left running in the runner: it lists the runner's containers
   carrying the label (`podman ps --filter label=orbit.started-by`, with each one's id and
   label value) and fails naming those whose value starts with `serve-`. A `chat-…` container
   isn't counted.

The habitat's build and checks, the planner and the coder all run, so `stack` can take the
better part of an hour on a first run. It prints `PASS stack` or `FAIL stack`. Any other argument
is refused with its usage and status 2.

```sh
SMOKE_REPOSITORY=/home/you/orbit-projects/orbit SMOKE_TASK_TIMEOUT=3600 deploy/smoke.sh stack
```

The [layered image plan](../plans/00048-feature-layered-image.md) records the requirements, and
the [images and compose plan](../plans/00088-feature-images-and-compose.md) why the per-base
runs ended.
