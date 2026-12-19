---
type: concept
title: The container smoke test
description: deploy/smoke.sh, which builds orbit's image and checks that orbit runs in it, or checks the running stack's web app through nginx.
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
count), else 8433. It prints `PASS stack` or `FAIL stack`. Any other argument is refused with
its usage and status 2.

The [layered image plan](../plans/00048-feature-layered-image.md) records the requirements, and
the [images and compose plan](../plans/00088-feature-images-and-compose.md) why the per-base
runs ended.
