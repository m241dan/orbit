---
type: plan
title: Spike S1, nested Podman, results
status: done
date: 2026-12-13
---

# Spike S1, nested Podman, results

Spike S1 of the Habitat Builder design: which options let a rootful Podman run inside a rootless Podman container on the owner's host, and whether an overlay mount (`:O`) works there. The owner ran it by hand on 2026-12-13, before Orbit started on the design. Steps 2 and 11 use what it found.

## Result

Rootful Podman runs inside a rootless container on the owner's host, overlay mounts work, and memory, process and network limits hold, given the three things below. The fallback (the runner talking to the host user's rootless socket, a throwaway copy in place of overlay) isn't needed here.

## Host

- Ubuntu 25.10, kernel 6.17.0-41-generic, rootless Podman 5.4.2 for the outer container, cgroups v2 with the `systemd` manager, `cpu memory pids` delegated to the user, netavark, no SELinux or AppArmor confinement reported by `podman info`.
- Inner Podman: `quay.io/podman/stable:v5.6` (Podman 5.6.2), its `/var/lib/containers` on the image's anonymous volume, storage driver `overlay` through `fuse-overlayfs` 1.13.
- Ubuntu 24.04 wasn't tried, as no such host was at hand: run the same test there before relying on it.

## What it needs

1. **Outer container options.** The narrowest set that passed every test:

   ```sh
   --device /dev/fuse \
   --cap-add SYS_ADMIN,NET_ADMIN \
   --security-opt unmask=/sys/fs/cgroup \
   --security-opt unmask=/proc/sys
   ```

   Add `--security-opt label=disable` on SELinux hosts; this host has no SELinux, so it changed nothing here. `--privileged` in place of all of them passed the same tests. Dropping `/dev/fuse` fails every inner run (`fuse-overlayfs` can't mount). Dropping `NET_ADMIN` fails every inner run with its own network (`netavark: Netlink error: Operation not permitted`), and without `unmask=/proc/sys` netavark can't set its sysctls (`Read-only file system`). `NET_RAW` isn't needed. A colon-separated `unmask=/sys/fs/cgroup:/proc/sys` unmasks neither path: give one `--security-opt unmask=` per path, or `unmask=ALL`.

2. **An inner `containers.conf` with isolation turned back on.** `quay.io/podman/stable` ships `cgroups="disabled"` and host namespaces (`netns`, `userns`, `ipcns`, `utsns`, `cgroupns` all `"host"`). With them, `--memory` and `--pids-limit` are accepted and silently not applied, and inner containers share the outer container's network, so no network rule could hold. The runner's image overrides them, for example through `CONTAINERS_CONF_OVERRIDE`:

   ```toml
   [containers]
   netns = "bridge"
   userns = ""
   ipcns = "private"
   utsns = "private"
   cgroupns = "private"
   cgroups = "enabled"
   ```

3. **Its processes out of its cgroup's root, at start.** The outer container's processes sit in the root of its cgroup namespace, so controllers can't be enabled for children. Before the first inner run, as the outer container's root:

   ```sh
   mkdir -p /sys/fs/cgroup/init
   for p in $(cat /sys/fs/cgroup/cgroup.procs); do echo "$p" > /sys/fs/cgroup/init/cgroup.procs; done
   echo "+cpu +memory +pids" > /sys/fs/cgroup/cgroup.subtree_control
   ```

## Tests run

Each inside the outer container, with the options, the override and the cgroup step above; all passed with them, and with `--privileged` in place of the options.

| Test | Result |
| --- | --- |
| `podman run --rm alpine echo` | ran |
| `--memory 64m` | `memory.max` 67108864 |
| `--pids-limit 100` | `pids.max` 100 |
| `--memory 32m`, allocating 200 MB | killed, exit 137 |
| Own network namespace | `eth0` on 10.88.0.0/16, apart from the outer container's |
| Egress on the default network | `https://cgr.dev/` reached |
| `podman network create --internal` | egress refused (wget exit 1) |
| `-v <dir>:/w:O`, writing a file in `/w` | write seen inside, the lower directory untouched |
| `podman build` | built |

## With the stack's keep-id

The same tests then passed through the socket of the stack's `podman-test` service, from a one-off `orbit` container, which runs under `.env`'s `PODMAN_USERNS=keep-id`. Two things keep-id breaks:

- **The outer container can't run under keep-id.** Its root is then another id, not the host user who owns its cgroup, and the cgroup step is refused (`mkdir: cannot create directory '/sys/fs/cgroup/init': Permission denied`). It runs in the default rootless namespace (`userns_mode: host` in compose), where its root is the host user. That also makes the socket its Podman creates belong to the orbit container's user under keep-id, with no `chown`.
- **A client that inherits `PODMAN_USERNS=keep-id` sends it to the server.** The orbit service gets `.env` through `env_file`, so a Podman client in it asks for keep-id, and every run fails making an ID-mapped copy of the image (`storage-chown-by-maps: lchown etc/shadow: invalid argument`). Clients reaching the nested Podman run with `PODMAN_USERNS` unset (blank in compose).

A remote Podman client also needs a `HOME` and `XDG_RUNTIME_DIR` it owns: with the image's `/home/orbit/.config` owned by another id, it stops with `path "/home/orbit/.config" exists and it is not owned by the current user`.

Not covered: file ownership on the host side of a bind mount written by a non-root inner user (the identity spike's question).
