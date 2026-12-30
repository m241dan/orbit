---
type: concept
title: Image registries
description: The [images] table of your config.toml, chainguard and mirrors, and how orbit serve renders mirrors into the runner's Podman registries.conf.d drop-in as it starts, through the runner's configure_registries request, blocking the well-known public registries not named in mirrors-only; a runner reaching a remote Podman refuses it; the auth file compose mounts read-only into the runner as REGISTRY_AUTH_FILE, ORBIT_REGISTRIES_AUTH in .env being the one setting for it, refused unless owner-only.
covers:
  - src/orbit/agent/domain/registries_conf.py
  - src/orbit/agent/application/control_plane.py
  - src/orbit/agent/application/habitat_parts.py
---

# Image registries

The `[images]` table of your own `config.toml`, beside `[habitats]` (see
[Habitat settings](settings.md)), says where the runner's Podman pulls images from:

```toml
[images]
chainguard = ["cgr.dev/chainguard"]   # the registry prefixes holding Chainguard images, in order
mirrors = { "docker.io" = ["mirror.example.com/docker"] }   # each public registry's mirrors
```

Every registry it names, a `chainguard` prefix, a `mirrors` key or one of its mirrors, is
`host[:port][/path]`, a host name with an optional port (1 to 65535) and path, without a scheme;
anything else, or a registry listing no mirrors, is refused naming the key, as
`images.mirrors: …`, and the file, as is any other key. `orbit config show` lists the table.
Registry logins aren't set here but in `deploy/.env` (see [The auth file](#the-auth-file)).

## The drop-in

As `orbit serve` starts, once it has pruned its previous run's containers
(see [How a turn runs in a container](runs.md#a-previous-orbits-containers)), it renders
`[images]`, in `[habitats] network`'s mode (see [Network modes](network.md)), into a
`registries.conf.d` drop-in for the runner's Podman, with the functions of
`orbit.agent.domain.registries_conf`. It sends the runner not the drop-in but its plan,
`build_registry_plan`: each registry's mirrors and, in `mirrors-only`, the registries blocked, in a
`configure_registries` request (see [The runner](runner.md#the-wire)). An orbit
running its backend in-process and holding its workspace's lock does the same; one reading a workspace whose lock another
orbit holds neither prunes nor sends it. Both commands build these parts with one rule,
`build_habitat_parts` in `orbit.agent.application.habitat_parts`, from the runtime, the
`[habitats]` settings (whose memory gate, `memory_gate`, the control plane's memory line takes, see
[Room kept for a Forge pod](../tasks/taking-turns.md#room-kept-for-a-forge-pod)), the plan
and a `LockHold` (`held` or `read`), and hand them to the control plane as `PlaneParts.habitat`;
the runtime is required. `ControlPlane.start` sets the registries on a span of its own, after
the prune; a refusal or a runtime failure marks the span failed, and start-up goes on with the
registries the runtime had. The runner checks every name in it, renders
the same drop-in from it, `render_registry_plan`, and writes it, whole, to
`/etc/containers/registries.conf.d/90-orbit.conf`, replacing the one there, which Podman reads
on its next pull.

The drop-in uses `registries.conf` version 2's keys alone. For each public registry in
`mirrors`, in order, a `[[registry]]` with its `location`, and a `[[registry.mirror]]` for each
mirror, in order, which Podman tries before the registry itself:

```toml
# Orbit's registries, rendered from [images] in its user config as orbit serve starts; orbit replaces this file.

[[registry]]
location = "docker.io"

[[registry.mirror]]
location = "mirror.example.com/docker"
```

With no `[images]`, outside `mirrors-only`, the drop-in is that comment alone: it names nothing,
and pulls behave as Podman's own configuration says.

## Blocking in mirrors-only

In `mirrors-only`, the drop-in also blocks pulls from every public registry `[images]` doesn't
name, a `[[registry]]` with `blocked = true`. Podman matches a `[[registry]]` by a prefix of the
image's name and has no catch-all, so orbit blocks the well-known public registries by name:
`docker.io`, `quay.io`, `ghcr.io`, `gcr.io`, `registry.k8s.io`, `mcr.microsoft.com`,
`public.ecr.aws` and `cgr.dev`, leaving out each whose host a `mirrors` key, a mirror or a
`chainguard` prefix is on. By default `chainguard` names `cgr.dev/chainguard`, so `cgr.dev` stays
open; a registry not on the list isn't blocked by the drop-in, and the gateway's proxy keeps runs
from it as ever.

## A refusal

A runner reaching a remote Podman (`orbit runner --podman-url`) can't change that Podman's
configuration, so it refuses the request: `This runner reaches a remote Podman and can't change
its registries.` A refusal, a drop-in the runner can't write (`Can't write <path>: …`), or a
runner that doesn't answer is recorded on the `orbit.habitat.registries` span (see
[Spans](../telemetry/spans.md)), and start-up goes on, pulls going through the registries the
runner's Podman had.

## The auth file

The compose stack mounts `ORBIT_REGISTRIES_AUTH` from `deploy/.env`, a `containers-auth.json` of
registry logins on the host, read-only into the runner at `/run/orbit-auth/auth.json`, or
`/dev/null` when it's unset, and passes `--auth-file /run/orbit-auth/auth.json` to `orbit runner`
(see [Hosting in a container](../serving/container.md#the-runner-service)). When that file holds
something, the runner resolves its symlinks once and sets `REGISTRY_AUTH_FILE` to that resolved
path for every Podman call, so Podman reads exactly the file it checked; an empty file, as
`/dev/null` is, or a path that doesn't exist, sets nothing.

The file holds registry tokens, so keep it owner-only (`chmod 600`). A file holding something
that gives its group or others any permission, execute included, stops `orbit runner` with status 2, naming its path
and mode in octal. Like ssh with `authorized_keys`, the runner also checks every directory of the
file's real path from `/` down: one its group or others can write to stops it, naming that
directory and its mode, unless it has the sticky bit, as `/tmp` does (`chmod go-w` or
`chmod +t` it), since through it they could rename a directory below and put their own file in
its place; and the file or any of those directories owned by anyone but the runner's uid or root
stops it too, naming the owner's uid (`chown` it), since that user could rewrite it. A path the runner can't stat for any reason but its not
existing, such as one under a directory it can't search, stops it with status 2 too, naming the
path and the reason, rather than starting with no logins. `/dev/null`, an empty file and a
missing one are never checked. Inside compose that directory is the mount point `/run/orbit-auth`, which the container
runtime creates owned by root and not writable by others, and rootless Podman maps you, the
file's owner on the host, to the runner's root, so the check holds there; the host
directory holding `ORBIT_REGISTRIES_AUTH` isn't seen through a single-file bind mount, so keep it
writable by you alone too. `ORBIT_REGISTRIES_AUTH` is the one setting saying
where the logins are: the compose stack can't read orbit's user config, so `[images]` has no
`auth_file`, and a `config.toml` setting one is refused as an unknown key.
