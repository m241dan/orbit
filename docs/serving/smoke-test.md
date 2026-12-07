---
type: concept
title: The container smoke test
description: deploy/smoke.sh, which builds the image on several bases and checks that orbit runs on each, or checks the running stack's web app through nginx.
covers:
  - deploy/smoke.sh
---

# The container smoke test

`deploy/smoke.sh`, run by hand from the repository's top level with podman, builds the image on
the default base, `docker.io/library/ubuntu:24.04` and
`mcr.microsoft.com/devcontainers/base:ubuntu`, or on the bases you name (`default` meaning the
`toolchain` stage), each named in full with its registry, as podman resolves a short name only
through its aliases. On each it checks that `orbit --help`
runs, that `claude`, `kiro-cli` and `uv` each run (the base's own or the ones orbit adds), that the
base's `python3`, if any, isn't orbit's under `/opt/orbit`, and, on a base without
git, that `orbit serve --add /workspace` on a throwaway repository exits with status 2 and the hint
to install git. It prints `PASS` or `FAIL` per base, exits non-zero if any failed, and removes the
`orbit-smoke:*` images it built unless `KEEP=1`:

```sh
deploy/smoke.sh
deploy/smoke.sh default my-dev:latest
KEEP=1 deploy/smoke.sh docker.io/library/ubuntu:24.04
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
count), else 8433. It passes or fails on the same
`PASS`/`FAIL` line as a base.

The [layered image plan](../plans/00048-feature-layered-image.md) records the requirements.
