---
type: concept
title: Running the stack on podman
description: How the compose stack runs under rootless podman and podman-compose 1.3, its supported runtime, why it refuses rootful podman, keep-id, the podman-compose quirks the files work around, healthchecks and reboots, and Ubuntu's AppArmor profile for pasta.
covers:
  - deploy/compose.yaml
  - deploy/setup.sh
  - deploy/start-runner.sh
  - deploy/.env.example
  - deploy/limit-processes.sh
  - deploy/process-limits.sh
---

# Running the stack on podman

The compose stack in `deploy/` (see [Hosting in a container](container.md)) is supported on
rootless podman with podman-compose 1.3 or later, and only there: `setup.sh` runs
podman-compose, and the image builds from `deploy/Containerfile`, with `.containerignore`
keeping secrets out of its context.

## Rootless only

The `runner` service's options are safe and correct only where its root is your user:
`userns_mode: host`, `SYS_ADMIN`, `NET_ADMIN` and `SYS_PTRACE`, an unmasked, writable `/proc`, and
`orbit runner --owner-id 0`. Under rootful podman its root would be the host's root, with those
capabilities and a writable `/proc/sys`, so a process escaping an agent's container would be the
host's root; the volumes it shares with orbit (`orbit-checkouts`, `orbit-homes`, `orbit-mirrors`
and `orbit-contracts`), which it mounts first, would be root's, where orbit, running as your
`UID`, can't make checkouts; and `--owner-id 0` would run agents as the real root.

So the stack refuses rootful podman twice. `setup.sh` asks `podman info` whether podman is
rootless and, unless it is, stops before writing, building or starting anything, saying
`podman isn't rootless` and to run it as your own user rather than with `sudo`. And the runner's
entrypoint, `/usr/local/bin/orbit-runner-start`, refuses to start when its `/proc/self/uid_map` is
the identity map, `0 0 4294967295`, which only a rootful container has, so a `podman-compose up`
run by hand under rootful podman stops there too, saying `refusing to start under rootful
podman`.

## Your user in the container

Rootless podman maps the container's user ids onto subordinate ids of yours that aren't you. The
repository and `deploy/orbit-config`, both yours, would then be root's in the container, and orbit,
running as your `UID`, couldn't write its state or its token there. So `setup.sh` adds
`PODMAN_USERNS=keep-id` to `deploy/.env`, once. podman-compose hands podman every `PODMAN_` variable in `.env`, and keep-id
maps your user onto the same id in the container, the one the image's orbit user was built with.
Files orbit writes, in your projects or `orbit-config`, are then yours on the host.

### The runner outside keep-id

The `runner` service sets `userns_mode: host`, the default rootless namespace, rather than
`.env`'s keep-id. Spike S1 (`docs/plans/00070-spike-s1-nested-podman.md`) found its root must be
your user, who owns the container's cgroup and can move processes in it, for the runner's start
to move them out of the cgroup's root and enable the controllers its containers' limits need;
under keep-id its root is another id, and that step is refused. It runs as root inside, which is
your user outside, so it passes `orbit runner --owner-id 0`, and what it makes in the volumes it
shares with orbit is yours, as orbit's own files are under keep-id. It reads no `.env`, and its
`PODMAN_USERNS` is blank, so keep-id never reaches its own Podman either. Nor do the Podman
commands it runs inherit `PODMAN_USERNS` or `CONTAINER_HOST` from its environment
(`PODMAN_DROPPED_VARIABLES`): a client inheriting keep-id asks the server for it and every run
then fails, and the command always names the server.

`x-podman: in_pod: false` in `compose.yaml` runs each service in a container of its own rather
than all in one pod.

## What podman-compose 1.3 does differently

podman-compose 1.3 departs from the Compose specification in ways the files work around:

- `run --no-deps` still requires the services in `depends_on`, so `orbit` depends on the runner
  alone, and `setup.sh`, `backup.sh` and `import-state.sh` start the runner, unless it's up,
  before their one-off runs of orbit, such as `orbit token` and `orbit db backup`, with the
  `start_runner` they share from `deploy/start-runner.sh`, which also sets the process limit of
  the runner it starts; with the stack down, the runner is left running. orbit's exporter retries until the collector is up.
- `up --force-recreate <service>` takes down and recreates the services `<service>` depends on
  too, `--no-deps` or not: its `down` leaves out only the services the one named doesn't depend
  on. So `up -d --force-recreate --no-deps orbit-web` restarts orbit and the runner with it, and
  ends what they were running; recreate the web app alone while no task runs, or expect all
  three to restart. The recreated runner has Podman's default of 2048 processes again, so run
  `deploy/limit-processes.sh` afterwards.
- It mangles the quoting of a healthcheck's `CMD` list, so orbit's healthcheck is one
  `CMD-SHELL` command, which the image's `/bin/sh` runs.
- It makes a missing bind source as an empty directory of yours, so `setup.sh` makes
  `orbit-config` and checks for `~/.gitconfig` first. Both are binds in the short syntax, as
  podman-compose expands a `~` there and not in the long one.
- It resolves no short image name without a registry to search, so every image is named in full,
  `docker.io/...`.
- Its `up` compares a hash of the whole compose file with the running containers', and when they
  differ, takes the whole stack down and starts only the services it was given. A file changed
  since the last `up`, or a profile turned on, makes them differ. So:
  - start the stack whole, with `podman-compose up -d`, never single services after changing a
    file;
  - no service is in a profile, and a terminal client such as orbit-tui joins from outside the stack,
    `orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token`, rather than running in a service of its own.
- It can't default a variable a service names in its own `environment:`: with `COLORTERM` unset
  in the shell, `COLORTERM: ${COLORTERM:-truecolor}` reaches the container as that very text. So
  a service's own variable is given a fixed value.
- It passes no process limit to `podman run`, neither `pids_limit` nor
  `deploy.resources.limits.pids`, so the compose files set none and `deploy/limit-processes.sh`,
  run after `podman-compose up -d`, sets the runner's and the test Podman's with
  `podman update --pids-limit`, as `start_runner` sets the runner's after its `up -d runner`
  (see [The runner service](container.md#the-runner-service)).
- It has no `cp`: copy a file out of a container with `podman cp deploy_orbit_1:<path> <file>`.

## Healthchecks and reboots

Rootless podman runs healthchecks on systemd timers in your user session, so `podman ps` shows
`deploy_orbit_1` healthy only where your user has a systemd session. Containers with
`restart: unless-stopped` come back after a reboot only through podman's own service, and only
with your user's session lingering:

```sh
loginctl enable-linger
systemctl --user enable --now podman-restart.service
```

## Ubuntu's AppArmor profile for pasta

On Ubuntu 25.10, `podman-compose down` ends with:

```text
Error: removing container …: network: 1 error occurred:
        * rootless netns: kill network process: permission denied
```

Rootless podman's networking runs in `pasta`, which Ubuntu confines with the AppArmor profile in
`/etc/apparmor.d/usr.bin.pasta`, and that profile doesn't let pasta receive a signal from podman.
So podman can't stop it as the last container leaves. The containers and networks are still
removed, pasta exits on its own, and the next `up` works: the error is noise. To let pasta take
podman's signals, add a rule to the profile itself, as it includes no local file, and reload it:

```sh
sudo sed -i '/include <abstractions\/pasta>/a\  signal (receive) peer=podman,' /etc/apparmor.d/usr.bin.pasta
sudo apparmor_parser -r /etc/apparmor.d/usr.bin.pasta
```

Then `podman-compose down` should end without the error; if it doesn't, `sudo journalctl -k |
grep DENIED` names the label the signal came from, in place of `podman`. An upgrade of the
`passt` package may restore the profile and the error with it.
