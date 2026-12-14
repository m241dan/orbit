---
type: plan
title: Spike S6, Chainguard images
status: in-progress
date: 2026-12-14
---

# Spike S6, Chainguard images

Spike S6 of the Habitat Builder design (`.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`; this record stands without it): which Chainguard images Orbit can use for free, whether Wolfi's Podman can be the runner's, and whether Orbit and its runtimes run on `wolfi-base`. Step 11 (images and compose) follows its result. It changes no code.

## Why

- **Decision 34.** Every image Orbit chooses prefers a Chainguard image: Orbit's own `orbit`, `orbit-runner` and `orbit-bootstrap` on `cgr.dev/chainguard/wolfi-base`, adding git, Podman and the agent slice from Wolfi packages, and the stack's services (nginx, the OpenTelemetry collector, Tempo, Loki, Prometheus, Grafana). Builds pull `:latest` and record the digest. Only where no Chainguard image is available does Orbit use the upstream one.
- **Decision 4 and spike S1.** The runner holds a rootful Podman inside the rootless outer container, with the options S1 found (`docs/plans/00070-spike-s1-nested-podman.md`): today from `quay.io/podman/stable`.

## Questions

1. **Catalog.** Which of nginx, the OpenTelemetry collector, Tempo, Loki, Prometheus and Grafana are pullable from `cgr.dev/chainguard` without an account today, at `:latest`? For each: its image name, whether it's a drop-in for the stack's current image (entrypoint, user, config paths, ports, healthcheck tools such as `wget` or `curl`), and what the stack's files would have to change.
2. **Podman on Wolfi.** Does Wolfi package Podman (with `fuse-overlayfs`, `netavark`, `aardvark-dns`, `crun`, `conmon`), at which version, and does a `wolfi-base` image with it run rootful inside a rootless container with S1's options, including S1's inner `containers.conf` and cgroup steps: `podman run`, memory and pids limits, an `--internal` network, an overlay mount and `podman build`?
3. **Orbit on Wolfi.** On `wolfi-base` with git added, do Orbit's bundle (the `orbit-bundle` stage of `deploy/Containerfile`) and the runtimes from the `orbit-tools` stage (`claude`, `kiro-cli`, `uv`) run (`orbit --help`, `orbit serve --help`, `claude --version`, `kiro-cli --version`, `uv --version`)? What else does each need from Wolfi?

## Method

- Pulls, builds and runs go through the test Podman, `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, never plain `CONTAINER_HOST`, with `PODMAN_USERNS` unset and a `HOME` and `XDG_RUNTIME_DIR` the client owns (spike S1). Bind sources stay under `$ORBIT_TEST_SCRATCH`. Everything is labelled `orbit.test=spike-s6` and removed at the end, images included.
- The test Podman is itself a rootful Podman inside a rootless container, so question 2's test runs one level deeper than the runner will: say so, and say what the owner should check by putting the Wolfi image in place of `podman-test`'s `quay.io/podman/stable`.
- The catalog is read from Chainguard's own directory and confirmed by pulling each image anonymously.
- Scripts used stay out of the repository; the commands that matter are quoted in the results.

## Fallback

Debian slim for an image of Orbit's own where Wolfi falls short; today's image for a service with no free Chainguard image.

## Results

Not yet run.
