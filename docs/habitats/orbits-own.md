---
type: concept
title: Orbit's own habitat
description: The image Orbit's own agents and checks run in, built by .orbit/Containerfile apart from the images orbit ships as, what its toolchain stage holds, and who may change it.
covers:
  - .orbit/Containerfile
---

# Orbit's own habitat

`.orbit/Containerfile` builds the image Orbit's own agents and checks run in, as `[habitat]` in
[`.orbit/config.toml`](../configuration/project-config.md#the-habitat) names it. The images orbit
ships as are built by another file, `deploy/Containerfile` (see
[Hosting in a container](../serving/container.md)). Only the habitat builder may change a
habitat's Dockerfile (see [The role](builder.md#the-role)), so while one file built both, no coder
could change orbit's own images. A coder can change `deploy/Containerfile` now, and its landing
still rebuilds the habitat, as any file named `Containerfile` is one of its inputs (see
[Inputs and staleness](records.md#inputs-and-staleness)).

It has two stages:

- `node`, Node.js alone, on the base `deploy/Containerfile` builds the web app on (a test in
  `tests/test_deploy.py` holds the two equal).
- `toolchain`, the habitat's target. As root, it installs, or copies in:
  - Python 3.14, git, curl, and Node.js LTS with npm and npx, copied from `node`. Debian's
    packages come over `https`, the only scheme
    [the gateway's proxy](network.md#through-the-proxy) passes.
  - The system libraries Playwright's headless Chromium needs, for the web app's
    [browser tests](../development/web-frontend.md#browser-tests), with
    `npm exec --yes -- playwright@<version> install-deps chromium`, at the version
    `web/package.json` pins (a test holds the two equal). Only the libraries go in: the worktree
    setup fetches the browser itself, into the worktree's `web/node_modules`, as the stage sets
    `PLAYWRIGHT_BROWSERS_PATH=0`, so the checks find it though each runs in a container of its own.
  - uv's own build of Python 3.14, in `/opt/python`, with `UV_PYTHON_PREFERENCE=only-managed`, so
    `uv sync` makes each worktree's environment on it. The image's own Python, built with a shared
    library, ran orbit's unit tests about two thirds slower. Its library is compiled in the image,
    where no check can write, so no Python process a check starts compiles it again.
  - `podman-remote` at `/usr/local/bin/podman-remote`, for the tests that need a real Podman:
    Podman's static release, pinned by `PODMAN_REMOTE_VERSION` at the minor version of the runner's
    Podman, and checked against the sha256 the `PODMAN_REMOTE_SHA256_AMD64` or
    `PODMAN_REMOTE_SHA256_ARM64` build argument pins for this machine before it's installed, so a
    mismatch fails the build.

`toolchain` sets `PYTEST_XDIST_AUTO_NUM_WORKERS=5`: a check has 4 GB, of which the unit tests took
3.3 GB at their peak with five workers and 3.7 with six. An explicit `-n` above it is capped at it
([Developing orbit](../development/setup.md)).
