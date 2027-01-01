---
type: concept
title: Hosting in a container
description: The images deploy/Containerfile builds, the compose file's services, networks and mounts, the runner service and the volumes it shares with orbit, loading images into it with deploy/load-images.sh, its process limit set by deploy/limit-processes.sh, nginx in front, setting it up with deploy/setup.sh, your projects folder, bringing your state in and out, logging Claude and Kiro in, connecting orbit-tui on the server or over SSH, the web app's orbit-web container and connecting from a browser, its healthcheck, and what it protects.
covers:
  - deploy/Containerfile
  - deploy/compose.yaml
  - deploy/setup.sh
  - deploy/import-state.sh
  - deploy/backup.sh
  - deploy/start-runner.sh
  - deploy/load-images.sh
  - deploy/limit-processes.sh
  - deploy/process-limits.sh
  - deploy/config.example.toml
  - deploy/.env.example
  - deploy/nginx/nginx.conf.template
---

# Hosting in a container

The recommended way to host the control plane is in a container, built from this repository's
own files: `deploy/Containerfile` makes an image of `orbit serve`, `deploy/compose.yaml` runs it
over TLS behind nginx, beside the observability stack its telemetry goes to (see
[The observability stack](../telemetry/observability-stack.md)), and `deploy/setup.sh` makes
everything they need that the repository mustn't hold. It runs on podman with podman-compose 1.3
or later, rootless only (see [Rootless only](podman.md#rootless-only)): rootful, its runner would be the host's root. The image holds no
credential: Claude's and Kiro's logins, the token, the certificates and their keys live in
volumes, and `.containerignore` keeps `.env`, `grafana.env`, `orbit-config`, keys and `.git` out
of the build, and the web app's `node_modules`, test output and local build
(`src/orbit/web/assets`) too.

The image Orbit's own agents and checks run in isn't among them: `.orbit/Containerfile` builds it
(see [Orbit's own habitat](../habitats/orbits-own.md)), so a coder can change
`deploy/Containerfile`. The Containerfile has eight stages:

- `node`, Node.js alone (`FROM node:24-bookworm-slim AS node`), which `web-assets` builds on.
- `orbit-tools`, the tools orbit brings to any habitat, in `/opt/orbit-tools/bin`, its Debian
  packages fetched over `https`, as the habitat's are: Claude Code's
  native build, pinned by the `CLAUDE_CODE_VERSION` build argument and checked against the sha256
  its release's manifest gives it, which needs no Node; the Kiro CLI (`kiro-cli`, with
  `kiro-cli-chat` and `kiro-cli-term`), pinned by `KIRO_CLI_VERSION` at the version orbit's Kiro
  runtime was built against, its release zip checked against the sha256 Kiro's index of releases
  gives it before it's unpacked, and Kiro's static musl build, so it runs on any base; the
  same uv orbit is built with; and busybox's static musl build alone, `busybox`, without its
  applet links, from the official busybox image pinned by version and digest, whose `tcpsvd` and
  `nc` a Kiro turn's forwarder to orbit's tools runs on, as the bootstrap image has no Python or
  Node (see [How agents reach orbit](../runtimes/reaching-orbit.md)).
- `bootstrap`, once the agent slice is added, the image every role at the `none`, `read` or
  `write` workspace level runs in, and every habitat-builder run, and the planner and any other
  exempt `shell`-level role before the repository's habitat is proven: `wolfi-base:latest` from the
  `CHAINGUARD_REGISTRY` registry with git, CA certificates, shadow's `useradd` and
  posix-libc-utils' `getent`, and `/usr/local/bin` made, nothing else. Build it with
  `podman build --target bootstrap -t localhost/orbit-bootstrap:latest deploy` (see
  [The bootstrap image](../habitats/bootstrap.md#the-bootstrap-stage)).
- `orbit-bundle`, orbit itself: orbit's pinned uv downloads a Python 3.14 of orbit's own and
  installs orbit from the checkout with `uv sync --frozen --no-dev --all-extras`, all into a
  self-contained `/opt/orbit`; the extras are the OpenTelemetry SDK and exporters, so
  `[telemetry]` can be turned on in the container (see [Turning telemetry on](../telemetry/turning-on.md)). The Python and the locked dependencies are installed in layers of their own
  before the checkout is copied, so a rebuild after an edit or a `git pull` reinstalls only
  orbit, until `pyproject.toml` or `uv.lock` changes.
- `orbit-runner`, the `orbit-runner` image: `orbit runner`, the one process holding Podman (see
  [The runner](../habitats/runner.md#packaging)), on `quay.io/podman/stable:v5.6`, the Podman image
  spike S1 proved, pinned as the test Podman's is. It copies `/opt/orbit` from `orbit-bundle` with
  the same `/usr/local/bin/orbit` launcher as the final stage, bakes in S1's isolation override
  as `/etc/containers/containers.conf.d/90-isolated.conf` (`netns="bridge"`, `userns=""`, and
  private IPC, UTS and cgroup namespaces with cgroups enabled), and starts with
  `/usr/local/bin/orbit-runner-start`, which refuses to start when its `/proc/self/uid_map` is
  the identity map of rootful podman (see [Rootless only](podman.md#rootless-only)), moves the
  container's processes out of its cgroup's root, enables the cpu, memory and pids controllers, and runs `orbit runner` with the
  container's command. Its Podman storage, `/var/lib/containers`, is a volume. The entry script
  chooses how that storage mounts a container's files (see
  [The runner's storage](#the-runners-storage)). It runs as root
  inside, the host's user in the default rootless namespace. Build it with
  `podman build -f deploy/Containerfile --target orbit-runner -t localhost/orbit-runner:latest .`.
- `web-assets`, the web app, built on the `node` stage: `npm ci` from
  `web/package.json` and `web/package-lock.json` alone, in a layer of its own that stays cached
  until they change, without Playwright's browser, which only the browser tests need; then `web/`
  and `schema/` are copied in and built with `ORBIT_WEB_OUT=/opt/orbit-web/assets`.
- `web`, the `orbit-web` image: `debian:bookworm-slim` with `/opt/orbit` from `orbit-bundle` and
  `/opt/orbit-web/assets` from `web-assets`, running as the build's `UID` and `GID` with `HOME`
  at `/home/orbit`, as the final stage does. Its entrypoint is `orbit web --listen 0.0.0.0:8433
  --assets /opt/orbit-web/assets` on orbit's private Python, exposing 8433, and the flags joining
  a control plane are its command (see [The web app's container](#the-web-apps-container)). Build
  it with `--target web`; it holds no credential either.
- the final stage, the default target, the `orbit` image: `wolfi-base:latest` from the registry
  the `CHAINGUARD_REGISTRY` build argument names, with git, shadow, posix-libc-utils and CA
  certificates from Wolfi, which copies `/opt/orbit` in, writes `/usr/local/bin/orbit`, a
  `/bin/sh` launcher running `/opt/orbit/.venv/bin/python -I -m orbit`, and adds orbit's user,
  directories and environment.

The `orbit` image is orbit alone: it holds no toolchain and none of the tools agents run on, no
`claude`, `kiro-cli` or `uv`, as agents and checks run in habitats (see
[Habitats](../habitats/index.md)). `CHAINGUARD_REGISTRY` defaults to `cgr.dev/chainguard`, as
does the `bootstrap` stage's, which pulls the same `wolfi-base`. Compose passes it from
`ORBIT_CHAINGUARD_REGISTRY` (in `deploy/.env` or the shell), so a registry carrying Chainguard's
images, such as a company mirror, can stand in for Chainguard's own. Chainguard's images pull
`:latest`; the Containerfile's other bases are pinned (`node:24-bookworm-slim`,
`python:3.14-slim`, `debian:bookworm-slim`).

Orbit runs on its own private Python under `/opt/orbit`: only its launcher goes on `PATH`. Orbit's
Python runs isolated (`-I`) in the launcher and the healthchecks, so a `PYTHONPATH` or
`PYTHONHOME` in the environment can't shadow orbit's locked packages or stop its interpreter. The
final stage makes `/usr/local/bin`, which `wolfi-base` lacks, uses shadow's `groupadd` and
`useradd` and posix-libc-utils' `getent` for its user step, and ends as the build's `UID` and
`GID`. A user the base already has with that `UID` is reused, as is a group with that `GID`, with
their entries left as they are; otherwise it makes `orbit` for either. Either way `HOME` is
`/home/orbit`, with orbit's directories under it owned by those ids, and the projects it's given
are owned by them too, so git trusts them as they are. Its entrypoint is a plain `orbit serve`,
serving every workspace its store remembers, and its `CMD` is cleared, so `wolfi-base`'s isn't
passed to orbit.

## Services and networks

The compose file runs:

- `nginx`, the stack's one way in and the only service publishing a port, each on the host's
  loopback alone: 7433, orbit's, passed through to `orbit` with its TLS untouched; 3000, Grafana
  (`GRAFANA_PORT` in `deploy/.env` moves it); and 4318, OTLP over HTTP, to the collector, taking
  only `/v1/` paths; and 8433, the web app, to `orbit-web` (`ORBIT_WEB_PORT` in `deploy/.env`
  moves it), keeping the browser's `Host` and upgrading `/ws`, its WebSocket, held open for up to
  an hour of quiet. It runs the unprivileged nginx image, as its own user.
- `orbit`, `orbit serve`, serving the projects you've added from your projects folder, as your
  user (`user: "${UID:-1000}:${GID:-1000}"`, so the commits it makes are yours).
- `runner`, `orbit runner` from the `orbit-runner` image, the one process holding Podman: every
  agent, check and habitat build runs in a container it starts, in a Podman of its own, and orbit
  reaches it on its socket (see [The runner service](#the-runner-service)). orbit depends on it:
  `orbit serve` asks it first and exits with status 1 when no runner answers (see
  [Running orbit serve](orbit-serve.md)).
- `orbit-web`, `orbit web` from the Containerfile's `web` stage, serving the web app to browsers
  through nginx and relaying their WebSockets to `orbit` at `wss://orbit:7433/`, as your user too
  (see [The web app's container](#the-web-apps-container)).
- the observability stack: `otel-collector`, `tempo`, `prometheus`, `loki` and `grafana`.

Each image but those built here and the collector's is pinned to a release and named in full,
`docker.io/...`, as podman resolves no short name without a registry to search. The collector runs
Chainguard's build, `cgr.dev/chainguard/opentelemetry-collector-contrib:latest`, on its latest tag
as images on a public base are, with `--config=/etc/otelcol-contrib/config.yaml` passed, as that
image names no config of its own; the stack's config is mounted there, beside the log archive.
nginx, Tempo, Loki, Prometheus and Grafana stay on their own images, as spike S6 found no free
Chainguard image to fit them.

They're joined by four networks, every one internal but `edge`:

| Network | Services | What for |
| --- | --- | --- |
| `edge` | `nginx`, `orbit`, `runner` | the one way out: agents, in the runner's containers, reach Claude and git remotes, each task's gateway reaches orbit's MCP server as `orbit`, and nginx publishes its ports |
| `control` | `nginx`, `orbit`, `orbit-web`, `otel-collector` | nginx to orbit and orbit-web, orbit-web to orbit, and orbit's telemetry to the collector |
| `ui` | `nginx`, `grafana` | nginx to Grafana |
| `stores` | `otel-collector`, `tempo`, `loki`, `prometheus`, `grafana` | the telemetry pipeline and Grafana's queries |

So orbit, and every agent it runs, reaches the collector and nginx but no store: neither
Prometheus, Loki and Tempo, which ask for no credential, nor Grafana but through nginx, where it
asks for its password. The stores and Grafana reach nothing beyond the stack, and Grafana fetches
no plugins (`GF_PLUGINS_PREINSTALL_DISABLED`).

nginx's configuration is `deploy/nginx/nginx.conf.template`, which the image's entrypoint renders
to `/etc/nginx/nginx.conf` at start, putting the container's DNS servers in place of
`${NGINX_LOCAL_RESOLVERS}` and filling in no other variable. Every `proxy_pass` names a variable,
so nginx looks each service up as it connects, at most 10 seconds stale: `up -d` recreating orbit
at a new address doesn't leave nginx pointing at the old one.

orbit's mounts:

| Mount | In the container | What |
| --- | --- | --- |
| your projects folder (`ORBIT_PROJECTS` in `deploy/.env`) | the same path | the projects orbit may serve, each added from a frontend (see [Your projects](#your-projects)) |
| `deploy/orbit-config` | `/home/orbit/.config/orbit` (`ORBIT_CONFIG_DIR`) | `config.toml`, the token and the certificates |
| the volume `orbit-state` | `/home/orbit/.local/state/orbit` (`ORBIT_STATE_DIR`) | the store and run files, and the clones of workspaces added by URL |
| the volumes `orbit-checkouts`, `orbit-homes`, `orbit-mirrors` and `orbit-contracts` | `checkouts`, `homes`, `mirrors` and `contracts` under `/home/orbit/.local/state/orbit` | what orbit shares with the runner, at the same paths in both: agents' checkouts, their homes (with the logins habitats use), the mirrors they fetch from, and contracts |
| the volume `runner-sock` | `/run/orbit` | the runner's socket, `runner.sock`, where `[habitats] runner` looks |
| the volume `claude-login` | `/home/orbit/.claude` (`CLAUDE_CONFIG_DIR`) | Claude Code's login |
| the volume `kiro-login` | `/home/orbit/.local/share/kiro-cli` | your Kiro CLI's login and conversations, which agents' Kiro login is seeded from, leaving out its history (see [An identity's runtime state](../habitats/identity.md#seeding)) |
| the volume `kiro-home` | `/home/orbit/.kiro` | your Kiro CLI's settings and sessions, never mounted into agents' containers, whose agent configs and settings are written fresh into each (see [An identity's runtime state](../habitats/identity.md#home-files)) |
| `~/.gitconfig`, read-only | `/home/orbit/.gitconfig` | your commit identity |

orbit-web's mounts, the two files of `deploy/orbit-config` it joins orbit with and nothing
else of it, so it never sees the CA's key, the server's, the clients' or `config.toml`:

| Mount | In the container | What |
| --- | --- | --- |
| `deploy/orbit-config/certs/ca.pem`, read-only | `/home/orbit/.config/orbit/certs/ca.pem` | the CA that signed orbit's certificate |
| `deploy/orbit-config/token`, read-only | `/home/orbit/.config/orbit/token` | the token, which setup.sh has `orbit token ensure` make; under `mtls`, `certs/clients/web.pem` and `web-key.pem` instead |

podman-compose makes a missing bind source as an empty directory of yours, which `orbit serve`
can't use as its config directory, and which at `~/.gitconfig` breaks git on the host. So
`setup.sh` makes `deploy/orbit-config` and stops without `~/.gitconfig`. If your identity lives
elsewhere, such as in `~/.config/git/config`, either make `~/.gitconfig` or point the mount at
another file, such as one holding just your identity:

```ini
[user]
	name = Your Name
	email = you@example.com
```

`deploy/.env` holds compose's settings and is the `orbit` service's environment too, so a
credential for Claude goes there; `deploy/.env.example` lists every variable the compose file
reads. Grafana's admin password is in `deploy/grafana.env` instead, read by the `grafana` service
alone, so agents never see it. Both are kept out of git and the image.

## The runner service

`runner` runs `orbit runner` (see [The runner](../habitats/runner.md)) from the `orbit-runner`
image, holding the one Podman the stack's agents run in, so orbit itself never runs repository
code. It runs with the options spike S1 and the owner's check proved, and not `privileged`:
`userns_mode: host`, the default rootless namespace rather than `.env`'s keep-id (see
[The runner outside keep-id](podman.md#the-runner-outside-keep-id)), `/dev/fuse`,
`cap_add: [SYS_ADMIN, NET_ADMIN, SYS_PTRACE]` and
`security_opt: [unmask=/sys/fs/cgroup, unmask=/proc/*]`. After changing them, recreate the
service by hand.

Its command is `orbit runner --socket /run/orbit/runner.sock` with orbit's roots, `--checkouts`,
`--homes`, `--mirrors` and `--contracts` under orbit's state directory and `--workspaces` the
projects folder, `--owner-id 0`, as its root is your user outside, and `--gateway-image
localhost/orbit:latest`, the image each task's gateway runs on, and `--auth-file
/run/orbit-auth/auth.json`, the registry logins mounted below. It reads no `.env`, and its
`PODMAN_USERNS` is blank, so its Podman gets no user namespace of `.env`'s.

Its mounts are its socket, `runner-sock` at `/run/orbit`, shared with orbit; its Podman's
storage, `runner-storage` at `/var/lib/containers`; orbit's four shared volumes at orbit's own
paths, as it binds them into containers by the paths orbit gives; and the projects folder,
read-only, at its own path, for the planner's uploads; and `ORBIT_REGISTRIES_AUTH` from
`deploy/.env`, a host file of registry logins, read-only at `/run/orbit-auth/auth.json`, or
`/dev/null` when it's unset, which its Podman reads only when it holds something (see
[Image registries](../habitats/images.md#the-auth-file)). Nothing else of orbit's: no
`orbit-state`, no `orbit-config` and no login volume.

It's on `edge` alone: it pulls base images over it, and the gateway it starts for each task
reaches orbit's MCP server as `orbit` there, as orbit is on `edge` too. Its memory and processes
are bounded by `ORBIT_RUNNER_MEMORY` (`8g` by default) and `ORBIT_RUNNER_PIDS` (4096) in
`deploy/.env`, and it restarts unless stopped. podman-compose 1.3.0 passes no process limit on
(neither `pids_limit` nor `deploy.resources.limits.pids`), so the compose files set none and
`deploy/limit-processes.sh` applies it to the running runner with
`podman update --pids-limit`: `ORBIT_RUNNER_PIDS` from the environment or `deploy/.env`, else
4096, and 4096 to the development stack's test Podman (`podman-test`) when it's up. It fails,
setting nothing, when the runner isn't up. A restart keeps the limit, but a container
podman-compose recreates, as `up -d` does after a compose file changes, gets Podman's default of
2048 again, so run it after each `podman-compose up -d`; running it again does no harm.
`setup.sh`, `backup.sh` and `import-state.sh`, which start the runner when it's down with the
`start_runner` of `deploy/start-runner.sh`, set the limit of the runner they start the same way,
sharing that step with `limit-processes.sh` through `deploy/process-limits.sh`; a runner already
up is left as it is. The service sets `init: true`, so
Podman's init is PID 1 and reaps the `conmon` each container the runner starts leaves behind.

### Loading images into the runner

The runner's Podman holds no image of the host's, so the images its containers run on must be
loaded into it: `localhost/orbit:latest`, the gateway's, `localhost/orbit-tools:latest`, the
tools orbit adds to every habitat, and `localhost/orbit-bootstrap:latest`, the planner's and the
habitat builder's. `deploy/load-images.sh` builds the last two, with
`--build-arg CHAINGUARD_REGISTRY=` the registry `ORBIT_CHAINGUARD_REGISTRY` in `deploy/.env`
names, or `cgr.dev/chainguard` when it's unset or blank, as `podman-compose build orbit` does, so
a host that reaches only a mirror builds them too; takes orbit's as
`podman-compose build orbit` left it; and loads each with
`podman save <image> | podman-compose exec -T runner podman load`, stopping on the first that
fails, and saying so first if the runner isn't up or orbit's image was never built. Each load
moves a `latest` tag, leaving the image it named behind in `runner-storage`, so before the loads
it asks the runner for the id each of the three tags names
(`podman image inspect --format '{{.Id}}'`, none on a first load), and once all three have loaded
it removes, with `podman-compose exec -T runner podman rmi`, each old id the tag no longer names,
so the runner's storage doesn't grow with each rebuild. An old image a container still uses fails
its `rmi` and stays, and the script carries on; a load that fails stops it before any removal.
Then it prunes the runner of the older images earlier runs left behind, with
`podman-compose exec -T runner podman image prune --force --filter label=io.orbit.stack=true --filter label!=orbit.runner --filter until=24h`:
Podman ANDs the filters, so it removes only untagged images (there's no `--all`) that carry
orbit's label, lack `orbit.runner`, are over a day old and that no container uses. It can never
remove an image the runner built, a habitat, a slice or a base: the habitat images and slice
bases are untagged too, but every build the runner runs labels its image
`orbit.runner=<runner id>`, so each one carries `orbit.runner`, even when a project's Dockerfile
builds `FROM localhost/orbit:latest` and so inherits `io.orbit.stack`, and the next task on that
habitat finds it. A runner prune that fails says
`Couldn't remove orbit's older images from the runner; carrying on.` and the script goes on.
Last, it removes from the host the images earlier
rebuilds left untagged: with `podman image prune`, only those the Containerfile labels
`io.orbit.stack=true`, over a day old and that no container uses, so another project's images
stay and the next build finds the layers of the last. A prune that fails is said and changes
nothing else. setup.sh runs it; run it again after each rebuild:

```sh
podman-compose build && podman-compose up -d && deploy/limit-processes.sh && deploy/load-images.sh
```

## The runner's storage

The Podman image's settings mount a container's files with fuse-overlayfs, a program every file
a container opens goes through. The kernel's own overlay is faster: orbit's unit tests ran in
171 s on it and 301 s on fuse-overlayfs, in the same container. So as the runner starts,
`orbit-runner-start` tries the kernel's overlay on the store, with a mount in a directory it then
removes, and where that works it takes `mount_program` and `fsync=0` out of
`/etc/containers/storage.conf` and marks the store with the file `.orbit-native-overlay`. It tries
only a store with no layers yet, a new one or one `podman system reset` emptied, or one it marked, as the kernel can't read the whiteouts
fuse-overlayfs wrote: a store fuse-overlayfs filled stays on it, and so does a host whose kernel
refuses the mount, which is why the service keeps `/dev/fuse`.

To move a filled store to the kernel's overlay, empty it and restart the stack: with nothing
running, `podman exec deploy_runner_1 podman system reset --force`, then recreate the services,
run `deploy/load-images.sh`, and build each project's habitat again (`orbit habitat build`).

The development stack's test Podman (`podman-test` in `deploy/compose.habitat-dev.yaml`) chooses
its storage with the same step, on its own store: empty that one with
`podman exec deploy_podman-test_1 podman system reset --force` and recreate the service.

## Setting it up

`deploy/setup.sh` sets it all up, from the repository's top level or anywhere. Give it the hostnames and IP addresses other machines reach this one by, if any; for SSH
tunnels, `localhost` is all a client needs, and it's always there:

```sh
deploy/setup.sh
```

It stops, writing nothing, without podman-compose, under podman that isn't rootless (see
[Rootless only](podman.md#rootless-only)), or unless `~/.gitconfig` holds `user.name` and `user.email`, as `orbit serve` stops with
status 2 without them (see [Running orbit serve](orbit-serve.md)). Then it:

1. writes `deploy/.env` from `deploy/.env.example` with your user and group ids (`id -u`, `id -g`),
   so the image is built and run with them, and `ORBIT_PROJECTS=~/orbit-projects`, readable by you
   alone, and adds `PODMAN_USERNS=keep-id` (see
   [Your user in the container](podman.md#your-user-in-the-container)); then makes the projects
   folder, readable by you alone, stopping if `ORBIT_PROJECTS` isn't an absolute path. An older
   `.env` without `ORBIT_PROJECTS` gets it added;
2. writes `deploy/grafana.env` with a random Grafana admin password, readable by you alone;
3. makes `deploy/orbit-config` (`chmod 700`), and its `config.toml` from
   `deploy/config.example.toml`: `[server]` serving TLS (`tls = "tls"`) on every address in the
   container with the certificates in `certs/`, `[telemetry]` sending OTLP to
   `http://otel-collector:4318`, and `[remotes.local]`, this orbit, for a client joining it by name. `orbit-web`
   mounts the token, `deploy/orbit-config/token`, by itself, and podman-compose would make a
   missing one as a directory, where `orbit serve` couldn't write it; setup.sh stops, before
   running any container, saying to `rmdir` it, if it finds one there. It stops the same way if
   `deploy/orbit-config/certs/ca.pem`, which `orbit-web` mounts by itself too, is a directory, as
   podman-compose makes it when the stack is brought up before the certificates are made;
4. builds the orbit and runner images (`podman-compose build orbit runner`) and starts the
   runner (`podman-compose up -d runner`) unless it's up, as podman-compose 1.3 requires the
   services orbit depends on even for `run --no-deps`, setting the process limit of the runner it
   starts (see [The runner service](#the-runner-service)); then runs `orbit token ensure` in orbit's
   image (see [The token](token.md)), which makes the token, readable by you alone, unless one is
   there, so it exists before the stack first comes up; `--no-deps` leaves `orbit-web` and its
   mount alone;
5. runs `orbit certs init` in it (see [Certificates](certificates.md)) for the machine's hostname,
   `orbit` and the names given, beside `localhost` and `127.0.0.1`, writing the CA and the
   server's certificate and key to `deploy/orbit-config/certs`. `orbit` is the name `orbit-web`
   joins orbit by inside the stack, `wss://orbit:7433/`, and checks the certificate against, so
   the certificate must hold it;
6. runs `deploy/load-images.sh`, which builds the `orbit-tools` image,
   `localhost/orbit-tools:latest` (its stage is above), which habitats copy the agents' tools
   from, and the `orbit-bootstrap` image, and loads them and orbit's into the runner (see
   [Loading images into the runner](#loading-images-into-the-runner));
7. unless `deploy/.env` sets `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`, asks the
   `orbit-tools` image's `claude auth status`, run as the orbit service's user
   with the `claude-login` volume at `/home/orbit/.claude`, whether Claude is logged in, and if it
   isn't, prints the command that logs in (see below). The `orbit` image has no `claude` to ask.

Run again, it keeps every file it finds, so your edits stay, and makes only what's missing,
saying so when an older `config.toml` lacks `[telemetry]` or `[remotes.local]`; with
certificates already there, names given reissue the server's certificate with `orbit certs
server`, for them, the hostname and `orbit`, keeping the CA, so clients need nothing new. With no
names given, it runs `orbit certs server --keep orbit` in the image, which reissues a server
certificate from before `orbit-web`, without `orbit` among its names, with every name it holds
plus `orbit`, the CA kept too, and leaves one that names `orbit` as it is; orbit reads the
certificate, so the host needs no openssl. If orbit can't read it, setup.sh shows orbit's error,
says `orbit-web` can't join orbit until the certificate names `orbit`, and carries on.

Agents reach Claude in one of three ways. Log in once, with your Claude subscription, into the
`claude-login` volume, which keeps it across restarts and rebuilds. The `orbit` image holds no
`claude`, so the login runs in the `orbit-tools` image setup.sh builds, as the orbit service's
user, with its `HOME` and the volume at the path the orbit service mounts it, with the stack up
or down:

```sh
cd deploy
podman run --rm -it --user "$(id -u):$(id -g)" --userns keep-id --tmpfs /home/orbit \
    -e HOME=/home/orbit -e CLAUDE_CONFIG_DIR=/home/orbit/.claude \
    -v deploy_claude-login:/home/orbit/.claude \
    --entrypoint /opt/orbit-tools/bin/claude localhost/orbit-tools:latest auth login
```

A stack whose compose project isn't `deploy` (`COMPOSE_PROJECT_NAME`) names its volume
`<project>_claude-login`. setup.sh prints this command, with your ids, user namespace and
project, when it finds Claude logged out. There's no browser on the server, so it prints
`If the browser didn't open, visit: https://…` and waits at `Paste code here if prompted >`: open
the URL on your own machine, sign in, and paste the code it shows back. `auth login --console`
bills an Anthropic Console account instead, and the same command with `auth status` says whether
it's logged in. Or put
`ANTHROPIC_API_KEY=...`, or `CLAUDE_CODE_OAUTH_TOKEN=...` from `claude setup-token` run on any
machine logged in to Claude, in `deploy/.env`.

Roles on Kiro (see [Running agents on Kiro](../runtimes/kiro.md)) need the Kiro CLI logged in
too, once, into the `kiro-login` volume, which keeps it across restarts and rebuilds; it runs from
the `orbit-tools` image the same way, with `kiro-login` and `kiro-home` at the orbit service's
paths:

```sh
cd deploy
podman run --rm -it --user "$(id -u):$(id -g)" --userns keep-id --tmpfs /home/orbit \
    -e HOME=/home/orbit \
    -v deploy_kiro-login:/home/orbit/.local/share/kiro-cli -v deploy_kiro-home:/home/orbit/.kiro \
    --entrypoint /opt/orbit-tools/bin/kiro-cli localhost/orbit-tools:latest login --use-device-flow
```

The device flow suits a server with no browser: it prints a URL and a code to enter there from
your own machine. The same command with `whoami` in place of `login --use-device-flow` says
whether it's logged in.

Then start it, from `deploy/`: `podman-compose up -d`, then `./limit-processes.sh` for the
runner's process limit (see [The runner service](#the-runner-service)). `orbit serve`
uses the token setup.sh made in `deploy/orbit-config/token`; `podman-compose logs orbit` shows
its line with the URL.

## Connecting orbit-tui

The terminal frontend lives in the orbit-tui repository and joins the stack from outside, as
any protocol client does. On the server, from an orbit-tui checkout, connect through nginx's
loopback port by `localhost`, trusting `certs/ca.pem` and showing `token`, as the remote `local`
that `config.toml` names does (`wss://localhost:7433/`):

```sh
cd deploy
orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token
orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token --new --name review
```

From another machine, forward nginx's ports over SSH and connect by `localhost`, which the
certificate holds, so TLS checks out end to end through the tunnel and nginx:

```sh
ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000 -L 8433:127.0.0.1:8433 server
orbit-tui chat --connect wss://localhost:7433/ --ca server-ca.pem --token-file server-token
```

having copied `deploy/orbit-config/certs/ca.pem` and `deploy/orbit-config/token` from the server
over SSH (`scp`), the token readable by you alone; or name them in a remote, as in
[Two machines](two-machines.md). Under `mtls` (`tls = "mtls"` and `client_ca` in
`deploy/orbit-config/config.toml`), nginx passes the client's certificate through untouched: make
each machine its bundle with `podman-compose exec orbit orbit certs client <name> --bundle
/home/orbit/.config/orbit/<name>.tar` (see [Bundles](bundles.md)); the `local` remote shows the
token, which `mtls` neither makes nor reads.

The healthcheck asks `/readyz` inside the container every 30 seconds with orbit's private Python
(`/opt/orbit/.venv/bin/python -I`, so the base needn't have curl), leaving the certificate unchecked
as it connects to `127.0.0.1`. So `podman ps` shows the container healthy
once `orbit serve` answers 200: `pass` when it's serving, or `warn` (`read_only`) when another
orbit owns the repository. A 503 (`starting`, `shutting_down` or `storage_halted`, see
[Health checks](health-checks.md)) marks it unhealthy; storage halted needs your attention, not a
restart.

The orbit service runs under podman's init (`init: true`, which starts catatonit as PID 1 with
`orbit serve` under it). It reaps the processes whose parent exits before they do: git's
auto-maintenance, which detaches after a commit, a merge or a fetch, and what agents' shells
leave. Without it they'd stay zombies on PID 1 until they filled the container's process limit,
2048 by default, and every check failed with "Resource temporarily unavailable". The init comes in
as the container's created, so `podman-compose up -d orbit` applies it, where a restart doesn't.

To back up the store, back it up inside the container and copy the backup out:

```sh
podman-compose exec orbit orbit db backup /home/orbit/.local/state/orbit/backup.db --force
podman cp deploy_orbit_1:/home/orbit/.local/state/orbit/backup.db ./orbit-backup.db
```

A manual smoke test, after the setup above:

```sh
cd deploy
podman-compose up -d --build
./limit-processes.sh                      # the runner's process limit, which podman-compose doesn't set
podman ps                                 # deploy_orbit_1 healthy, once it's serving
curl -fsk https://127.0.0.1:7433/readyz   # {"status": "pass"}, through nginx
curl -fs http://127.0.0.1:8433/healthz    # {"status": "pass"}, orbit-web through nginx
orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token
```

## The web app's container

`orbit-web` runs `orbit web` (see [Running orbit web](orbit-web.md)) beside orbit, joining it as
`--connect wss://orbit:7433/ --ca /home/orbit/.config/orbit/certs/ca.pem --token-file
/home/orbit/.config/orbit/token`, with those two files of `deploy/orbit-config` mounted alone,
read-only, at the same paths. It's on `control`
alone, so it reaches orbit and nginx reaches it, and it publishes no port: nginx publishes 8433.
Its healthcheck asks `http://127.0.0.1:8433/healthz` with orbit's private Python, as orbit's does.
Under `mtls`, make it a client certificate with `podman-compose exec orbit orbit certs client
web` and, in `deploy/compose.yaml`, replace `--token-file` and its path with `--cert
/home/orbit/.config/orbit/certs/clients/web.pem --key
/home/orbit/.config/orbit/certs/clients/web-key.pem`, and the token's mount with one of each of
those files, `./orbit-config/certs/clients/web.pem` and `./orbit-config/certs/clients/web-key.pem`
at those paths, read-only.

Each mount binds the file it found when the container started, and orbit writes a file anew by
replacing it, so after `orbit token rotate` (see [The token](token.md)) or reissuing the CA,
restart `orbit-web` (`podman-compose restart orbit-web`) for it to see the new one.

### Connecting from a browser

From your own machine, tunnel nginx's 8433 over SSH, then open `http://localhost:8433/`:

```sh
ssh -L 8433:127.0.0.1:8433 server
```

After updating the checkout, rebuild and restart both orbit and the web app, so the web app
speaks the protocol orbit does:

```sh
cd deploy
podman-compose build orbit orbit-web && podman-compose up -d orbit orbit-web && ./limit-processes.sh
```

A rebuilt image or a changed compose file makes that `up` recreate the runner too (see
[What podman-compose 1.3 does differently](podman.md#what-podman-compose-13-does-differently)),
so `./limit-processes.sh` sets its process limit again.

### Running the image alone

The image runs on its own too, joining any orbit serve its flags name, with the CA and the token
mounted from a directory of yours:

```sh
podman build -f deploy/Containerfile --target web -t orbit-web .
podman run --rm -p 127.0.0.1:8433:8433 -v <dir with ca.pem and token>:/client:ro orbit-web \
    --connect wss://<server>:7433/ --ca /client/ca.pem --token-file /client/token
```

Publish it on `127.0.0.1` alone: the web app has no login.

## What it protects

- Nothing listens beyond the host's loopback: nginx alone publishes ports, each on `127.0.0.1`,
  and the tests hold it there. Reaching them takes a login to the host, as through an SSH tunnel.
- The control plane's TLS runs end to end: nginx passes it through and holds no key. Frontends
  show the token, or a client certificate under `mtls`; Grafana asks for its admin password;
  Grafana's sign-up and its own reporting are off, and nginx hides its version.
- orbit's agents can't reach the telemetry stores, which ask for no credential, and the stores
  can't reach beyond the stack (see [Services and networks](#services-and-networks)).
- The stack runs under rootless podman alone, and refuses rootful podman in `setup.sh` and the
  runner's entrypoint (see [Rootless only](podman.md#rootless-only)), so a process escaping a
  container is you, unprivileged, not root.
- The repository holds no secret, and `.env`, `grafana.env` and `orbit-config/` are readable by
  you alone.

What it doesn't protect:

- The web app has no login: anyone who reaches the host's loopback port 8433 drives orbit, as
  anyone there holding the token could. Keep it to hosts whose users you'd trust
  with the token.
- `orbit-web` holds the token (or, under `mtls`, its client key), read-only: a flaw in it could
  read that and drive orbit, as anyone with the token can. It mounts nothing else of
  `deploy/orbit-config`, so it can't read the CA's key and mint certificates the stack trusts.
- Loopback is shared by every user of the host: on a host others log in to, they reach the same
  ports. orbit still wants the token and Grafana its password, but OTLP over HTTP asks for no
  credential, so anyone on the host can write telemetry; remove its `ports:` line from `nginx` if
  that matters.
- Agents and checks run in habitats, not in the orbit container (see
  [Habitats](../habitats/index.md)), but the orbit container holds what they're given: Claude's
  and Kiro's logins, which seed each identity's own (see
  [An identity's runtime state](../habitats/identity.md)), and any credential in `deploy/.env`, in its
  environment. A flaw in `orbit serve` reaches those, the token, the certificates' keys and the
  store, and an agent can read, and send, the login its run is given.
- The agents can reach the internet through `edge`, as they need Claude and git remotes; what they
  can read, they could send.
- The agents of every project the stack serves share the container, the store and Claude's login:
  serve projects that trust each other differently from stacks of their own, each with its own
  config, token and volumes. Of your files, they see only the projects folder.

## Your projects

`ORBIT_PROJECTS` in `deploy/.env` names the folder of projects the stack may serve, by default
`~/orbit-projects`. It's mounted at the same absolute path in the container, so the paths orbit
records, and those git records for worktrees, mean the same in the container as on the host.
Clone each project into it, from its usual origin, then add it to the stack: in the web app's
workspace picker, `Add a path or URL…` adds it by its path (see
[The pickers](../web/pickers.md#adding-workspaces)), or run orbit-tui on it,
with `-C`, and pick `Add <path>`, the first row of its workspace picker. The store remembers it,
so the stack serves it again after a restart, and removing it in a picker (`x`) can keep its
sessions for when it's added again:

```sh
git clone https://github.com/you/project ~/orbit-projects/project
cd deploy && orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token -C ~/orbit-projects/project
```

orbit-tui's picker offers to add the directory it runs in, as the server is on the same
machine. `Add a path or URL…` adds any other by its path in the container, which
is the same as on the host.

Clone on the host, where your git credentials are: the container has none, so a project added
from the dialog by URL, which orbit clones into its state volume, works only for a public one.
Keep a project's own worktrees inside the folder too. One elsewhere, such as made with
`git worktree add ../experiment`, isn't in the container, so git there takes it for gone, and a
`git worktree prune` run there would drop its record. Run one orbit at a time on a project, the stack's or one on
the host, as the first to take its lock owns it (see
[Owning the repository](../workspaces/owning-the-repository.md)).

## Bringing your state in, and out

The stack keeps its store, its database of every project's sessions, tasks, reviews and reports,
in the `orbit-state` volume, which `podman-compose down` and rebuilds keep; only
`podman-compose down -v` or `podman volume rm deploy_orbit-state` deletes it. To bring in what an
orbit on this machine has saved, run, before adding your projects:

```sh
deploy/import-state.sh                  # from ~/.local/state/orbit
deploy/import-state.sh /path/to/state   # or another state directory holding orbit.db
```

It copies `orbit.db` with `orbit db backup` in a one-off container of the image (see
[Backing up the store](../storage/backup.md)), so it's safe while that orbit runs. The state
directory is mounted writable, as SQLite makes a `-shm` file beside the database, but nothing in it
changes. The runner, which podman-compose requires for any run of orbit, is started first unless
it's up, and left running. The stack's orbit is stopped while it copies and started again after, and the stack's own
database, with its `-wal`, `-shm` and `fallback/`, is set aside in the volume as
`orbit.db.before-import-<time>` rather than lost; the import replaces it whole.

A project's sessions re-attach as you add it (see [Moved repositories](../storage/moved-repositories.md)):
its path is new to the imported store, and the one it was saved under, such as `/home/you/project`,
is gone as the container sees it, so the workspace with the same first commit and `origin` takes
the new path, and orbit says `Re-attached the sessions of <old path>, which moved to <new
path>.` A clone from another origin, or from a local path, doesn't match, and starts afresh.

The conversations of the planner and the other conversational roles aren't in the store: each is
its agent CLI's own, which the store names, kept in a folder of its own for each workspace, role
and runtime, `homes/orbit-agent/conversations/<workspace-id>/<role>/<runtime>/` under orbit's
state directory (see [An identity's runtime state](../habitats/identity.md)). A stack keeps them
in its `orbit-homes` volume, under `orbit-agent/conversations/`; an orbit on the host keeps them
in `~/.local/state/orbit/homes/orbit-agent/conversations/`. To carry them on in the stack, bring
them along with the store: from another stack, copy its `orbit-homes` volume whole, such as with
`podman volume export deploy_orbit-homes > orbit-homes.tar` where it ran and `podman volume
import deploy_orbit-homes orbit-homes.tar` here before starting the stack (`podman volume create
deploy_orbit-homes` first if it isn't there), which brings the agents' logins too; from the host,
copy the folders of `~/.local/state/orbit/homes/orbit-agent/conversations/` into the volume's
`orbit-agent/conversations/`. A conversation the stack can't find starts fresh, saying
`Couldn't resume the planner's conversation; starting fresh.` (see
[The planner](../planning/planner.md)).

To take the store out, back it up in the container and copy the backup out, or, with the stack's
orbit stopped, copy `orbit.db` from the volume's directory, which `podman volume inspect
deploy_orbit-state --format '{{.Mountpoint}}'` names; `podman volume export deploy_orbit-state`
writes the whole volume as a tar file. To carry on with it on the host, stop every orbit there and
put it in place of `~/.local/state/orbit/orbit.db`. Once copied, the two stores go their own ways:
work done on one side reaches the other only by copying again.

## Backing up the stack

`deploy/backup.sh` backs the stack up into a new folder named by the time, readable by you alone,
in `~/orbit-backups` or the folder given:

```sh
deploy/backup.sh                    # into ~/orbit-backups/<time>
deploy/backup.sh /path/to/backups   # into /path/to/backups/<time>
```

It writes orbit's database as `orbit.db`, with `orbit db backup` in a one-off container of the
image, so it's safe while orbit runs, starting the runner first unless it's up, as
podman-compose requires it for that run; each of the stack's other volumes as `<volume>.tar`, with
`podman volume export`, skipping, and saying so, any the stack never made; and `orbit-config/`,
`.env` and `grafana.env` as `config.tar`. The stores that are running, Grafana, Loki, Tempo and
Prometheus, stop while their volumes are written, so their files are whole, and start again after,
even when the backup fails; the collector holds what arrives meanwhile and sends it on.
`orbit-homes` is among the volumes, as agents' logins live there. The checkouts, mirrors and
contracts orbit shares with the runner, and the runner's storage, are left out: orbit makes them
again from the projects, and `deploy/load-images.sh` the images. The collector's log archive is plain files outside the volumes already (see
[The observability stack](../telemetry/observability-stack.md#data-and-retention)).

Once the stores have started again, so comparing doesn't lengthen their stop, each volume tar
identical byte for byte, by `cmp`, to the same tar in the newest earlier backup folder holding one
is stored as a hard link to that copy, and it says so. Only that newest copy is compared: when it
differs, the tar stays in full. An earlier folder is one directly in the backups folder, named by
the time, not a symlink, and an earlier tar a regular file, not a symlink. Each tar is written in
full first and replaced by the link only once the link is made, so when it can't be, such as
across disks, the full copy is kept, saying so, and the backup carries on. `orbit.db` and
`config.tar` are always stored in full, and nothing in an earlier backup is ever changed. A linked
tar is the same file in every backup that holds it, so never edit one in place: copy it first.
Removing any backup folder, by hand or by pruning, leaves the others whole, as a hard-linked file
lasts while any backup names it.

Run it on a timer from wherever the stack runs, such as a systemd user timer on the host, or a cron
job. Each backup still holds every volume whole, though an unchanged tar takes no extra space, and
the stack keeps its logs, traces and metrics for good by default, so backups grow as the stack
ages: once a backup has fully
succeeded, the script removes all but the newest `KEEP_BACKUPS` backups in the folder, 7 by
default, such as `KEEP_BACKUPS=14 deploy/backup.sh`, or none with `KEEP_BACKUPS=0`. It only ever
removes folders directly in it named by the time as its own are, never anything else or through a
symlink, and a backup that fails partway removes none. To restore, put the database back with `deploy/import-state.sh <the backup's folder>`, and a
volume, with the stack down, with `podman volume import deploy_<volume> <volume>.tar`, after
`podman volume create deploy_<volume>` if it isn't there. Restoring works the same whether a tar
is linked or not, as both only read the backup's files.

The [health checks and container hosting plan](../plans/00012-feature-health-and-container.md) records
why the image holds no credential and what each mount is for, and the
[layered image plan](../plans/00048-feature-layered-image.md) why orbit is built in a stage of its
own, and the [images and compose plan](../plans/00088-feature-images-and-compose.md) why the
`orbit` image is orbit alone on Wolfi.
