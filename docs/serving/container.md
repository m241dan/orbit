---
type: concept
title: Hosting in a container
description: The image deploy/Dockerfile builds, the compose file's services, networks and mounts, nginx in front, setting it up with deploy/setup.sh, connecting the TUI on the server or over SSH, its healthcheck, what it protects, and which repository to serve.
covers:
  - deploy/Dockerfile
  - deploy/compose.yaml
  - deploy/setup.sh
  - deploy/config.example.toml
  - deploy/.env.example
  - deploy/nginx/nginx.conf.template
---

# Hosting in a container

The recommended way to host the control plane is in a container, built from this repository's
own files: `deploy/Dockerfile` makes an image of `orbit serve`, `deploy/compose.yaml` runs it
over TLS behind nginx, beside the observability stack its telemetry goes to (see
[The observability stack](../telemetry/observability-stack.md)), and `deploy/setup.sh` makes
everything they need that the repository mustn't hold. It's supported on podman with
podman-compose 1.3 or later, rootless included (see [Running the stack on podman](podman.md));
Docker's compose plugin isn't, for now. The image holds no credential: Claude's
login, the token, the certificates and their keys live in volumes, and `.dockerignore` keeps
`.env`, `grafana.env`, `orbit-config`, keys and `.git` out of the build.

The Dockerfile has three stages:

- `toolchain`, the tools the agents work with: Python 3.14, git, curl, Node.js LTS, the Claude
  Code CLI pinned by the `CLAUDE_CODE_VERSION` build argument, and uv.
- `orbit-bundle`, orbit itself: orbit's pinned uv downloads a Python 3.14 of orbit's own and
  installs orbit from the checkout with `uv sync --frozen --no-dev --all-extras`, all into a
  self-contained `/opt/orbit`; the extras are the OpenTelemetry SDK and exporters, so
  `[telemetry]` can be turned on in the container (see [Turning telemetry on](../telemetry/turning-on.md)). The Python and the locked dependencies are installed in layers of their own
  before the checkout is copied, so a rebuild after an edit or a `git pull` reinstalls only
  orbit, until `pyproject.toml` or `uv.lock` changes.
- the final stage, built `FROM` the `BASE_IMAGE` build argument, which copies `/opt/orbit` in,
  writes `/usr/local/bin/orbit`, a `/bin/sh` launcher running `/opt/orbit/.venv/bin/python -I -m
  orbit`, and adds orbit's user, directories and environment.

`BASE_IMAGE` defaults to `toolchain`, so a plain build gives the same tools as before. Orbit runs
on its own private Python under `/opt/orbit`, whatever the base: only `orbit` goes on `PATH`, so
the agents' `python` and the tools their checks run are the base's, not orbit's. Orbit's Python
runs isolated (`-I`) in the launcher, the glibc check and the healthchecks, so a `PYTHONPATH` or
`PYTHONHOME` the base sets can't shadow orbit's locked packages or stop its interpreter, while
the agents orbit starts still see them. Compose passes
`BASE_IMAGE` from `ORBIT_BASE_IMAGE` (in `deploy/.env` or the shell), defaulting to `toolchain`;
setting it to a developer image of your own, one that supplies git and the agent CLI, puts orbit
on top of that toolchain instead.

The final stage works on any glibc Linux base, and installs nothing onto it but orbit: no git,
agent CLI, curl, Node or uv, and no package manager runs. It sets up as root, even when the base
ends as a user of its own, and ends as the build's `UID` and `GID`. A user the base already has
with that `UID` is reused, as is a group with that `GID`, with their entries left as they are;
otherwise it makes `orbit` for either. Either way `HOME` is `/home/orbit`, with orbit's
directories under it owned by those ids. Git trusts `/workspace` through the environment
(`GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_0` and `GIT_CONFIG_VALUE_0`), so a base without git still
builds. The base's own `ENTRYPOINT`, `CMD`, `HOME`, `ORBIT_*` variables and
`/usr/local/bin/orbit` are replaced by orbit's. The build stops with `orbit's layer needs a glibc
Linux base image` on a base orbit's Python can't run on, such as Alpine, and with `orbit's layer
needs groupadd and useradd in the base image (shadow-utils or passwd)` on one without those.

## Services and networks

The compose file runs:

- `nginx`, the stack's one way in and the only service publishing a port, each on the host's
  loopback alone: 7433, orbit's, passed through to `orbit` with its TLS untouched; 3000, Grafana
  (`GRAFANA_PORT` in `deploy/.env` moves it); and 4318, OTLP over HTTP, to the collector, taking
  only `/v1/` paths. It runs the unprivileged nginx image, as its own user.
- `orbit`, `orbit serve --add /workspace`, as your user (`user: "${UID:-1000}:${GID:-1000}"`, so
  the commits it makes in your checkout are yours).
- the observability stack: `otel-collector`, `tempo`, `prometheus`, `loki` and `grafana`.

Each image but orbit's is pinned to a release and named in full, `docker.io/...`, as podman
resolves no short name without a registry to search.

They're joined by four networks, every one internal but `edge`:

| Network | Services | What for |
| --- | --- | --- |
| `edge` | `nginx`, `orbit` | the one way out: orbit's agents reach Claude and git remotes, and nginx publishes its ports |
| `control` | `nginx`, `orbit`, `otel-collector` | nginx to orbit, and orbit's telemetry to the collector |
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

Its mounts:

| Mount | In the container | What |
| --- | --- | --- |
| the repository (`ORBIT_WORKSPACE` in `deploy/.env`, by default `..`, this checkout) | `/workspace` | the checkout `orbit serve --add /workspace` serves; git trusts it through `safe.directory` |
| `deploy/orbit-config` | `/home/orbit/.config/orbit` (`ORBIT_CONFIG_DIR`) | `config.toml`, the token and the certificates |
| the volume `orbit-state` | `/home/orbit/.local/state/orbit` (`ORBIT_STATE_DIR`) | the store and run files, and the clones of workspaces added by URL |
| the volume `claude-login` | `/home/orbit/.claude` (`CLAUDE_CONFIG_DIR`) | Claude Code's login |
| `${HOME}/.gitconfig`, read-only | `/home/orbit/.gitconfig` | your commit identity |

The `deploy/orbit-config` and gitconfig mounts are binds in compose's long syntax with
`create_host_path: false`, which asks compose to stop on a missing source rather than make it an
empty directory (which `orbit serve` can't write its token to, and which at `~/.gitconfig` breaks
git on the host too). podman-compose ignores it, so `setup.sh` makes `orbit-config` and checks
`~/.gitconfig` first; the gitconfig's source is `${HOME}/.gitconfig`, as podman-compose leaves a
`~` unexpanded (see [What podman-compose 1.3 does differently](podman.md#what-podman-compose-13-does-differently)).
If your identity lives elsewhere, such as in
`~/.config/git/config`, either make `~/.gitconfig` or point the mount's `source:` at another file,
such as one holding just your identity:

```ini
[user]
	name = Your Name
	email = you@example.com
```

`deploy/.env` holds compose's settings and is the `orbit` service's environment too, so a
credential for Claude goes there; `deploy/.env.example` lists every variable the compose file
reads. Grafana's admin password is in `deploy/grafana.env` instead, read by the `grafana` service
alone, so agents never see it. Both are kept out of git and the image.

## Setting it up

`deploy/setup.sh` sets it all up, from the repository's top level or anywhere. Decide first which
repository the stack serves (see [Which repository to serve](#which-repository-to-serve) below).
Give `setup.sh` the hostnames and IP addresses other machines reach this one by, if any; for SSH
tunnels, `localhost` is all a client needs, and it's always there:

```sh
deploy/setup.sh
```

It runs podman-compose when it's installed, else Docker's compose plugin, and `ORBIT_COMPOSE`
names another. It stops, writing nothing, without either
of them, or unless `~/.gitconfig` holds `user.name` and `user.email`, as `orbit serve` stops with
status 2 without them (see [Running orbit serve](orbit-serve.md)). Then it:

1. writes `deploy/.env` from `deploy/.env.example` with your user and group ids (`id -u`, `id -g`),
   readable by you alone, so the image is built and run with them, and under rootless podman adds
   `PODMAN_USERNS=keep-id` (see [Your user in the container](podman.md#your-user-in-the-container));
2. writes `deploy/grafana.env` with a random Grafana admin password, readable by you alone;
3. makes `deploy/orbit-config` (`chmod 700`), and its `config.toml` from
   `deploy/config.example.toml`: `[server]` serving TLS (`tls = "tls"`) on every address in the
   container with the certificates in `certs/`, `[telemetry]` sending OTLP to
   `http://otel-collector:4318`, and `[remotes.local]`, this orbit, for the TUI;
4. builds the image (`podman-compose build orbit`);
5. runs `orbit certs init` in it (see [Certificates](certificates.md)) for the machine's hostname
   and the names given, beside `localhost` and `127.0.0.1`, writing the CA and the server's
   certificate and key to `deploy/orbit-config/certs`;
6. asks `claude auth status` in the image whether Claude is logged in, unless `deploy/.env` sets
   `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`, and if it isn't, says how to log in.

Run again, it keeps every file it finds, so your edits stay, and makes only what's missing,
saying so when an older `config.toml` lacks `[telemetry]` or `[remotes.local]`; with
certificates already there, names given reissue the server's certificate with `orbit certs
server`, keeping the CA, so clients need nothing new.

Agents reach Claude in one of three ways: log in once, into the `claude-login` volume,

```sh
cd deploy
podman-compose run --rm --no-deps --entrypoint claude orbit auth login
```

or put `ANTHROPIC_API_KEY=...`, or `CLAUDE_CODE_OAUTH_TOKEN=...` from `claude setup-token` run on
any machine logged in to Claude, in `deploy/.env`.

Then start it, from `deploy/`: `podman-compose up -d`. `orbit serve`
makes the token in `deploy/orbit-config/token` on first start; `podman-compose logs orbit` shows
its line with the URL.

## Connecting the TUI

On the server, run the TUI inside the orbit container, joining by the remote `local` that
`config.toml` names (`wss://localhost:7433/`, trusting `certs/ca.pem` and showing `token`):

```sh
cd deploy
podman-compose exec orbit orbit chat --remote local
podman-compose exec orbit orbit chat --remote local --new --name review
```

From another machine, forward nginx's ports over SSH and connect by `localhost`, which the
certificate holds, so TLS checks out end to end through the tunnel and nginx:

```sh
ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000 server
orbit chat --connect wss://localhost:7433/ --ca server-ca.pem --token-file server-token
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

To back up the store, back it up inside the container and copy the backup out:

```sh
podman-compose exec orbit orbit db backup /home/orbit/.local/state/orbit/backup.db --force
podman cp deploy_orbit_1:/home/orbit/.local/state/orbit/backup.db ./orbit-backup.db
```

A manual smoke test, after the setup above:

```sh
cd deploy
podman-compose up -d --build
podman ps                                 # deploy_orbit_1 healthy, once it's serving
curl -fsk https://127.0.0.1:7433/readyz   # {"status": "pass"}, through nginx
podman-compose exec orbit orbit chat --remote local
```

## What it protects

- Nothing listens beyond the host's loopback: nginx alone publishes ports, each on `127.0.0.1`,
  and the tests hold it there. Reaching them takes a login to the host, as through an SSH tunnel.
- The control plane's TLS runs end to end: nginx passes it through and holds no key. Frontends
  show the token, or a client certificate under `mtls`; Grafana asks for its admin password;
  Grafana's sign-up and its own reporting are off, and nginx hides its version.
- orbit's agents can't reach the telemetry stores, which ask for no credential, and the stores
  can't reach beyond the stack (see [Services and networks](#services-and-networks)).
- Under rootless podman, a process escaping a container is you, unprivileged, not root.
- The repository holds no secret, and `.env`, `grafana.env` and `orbit-config/` are readable by
  you alone.

What it doesn't protect:

- Loopback is shared by every user of the host: on a host others log in to, they reach the same
  ports. orbit still wants the token and Grafana its password, but OTLP over HTTP asks for no
  credential, so anyone on the host can write telemetry; remove its `ports:` line from `nginx` if
  that matters.
- The agents run inside the orbit container as the same user as `orbit serve`, so they can read
  and change the control plane's own files, the token, the certificates' keys, the store, Claude's
  login and any credential in `deploy/.env`, like the rest of the container. The container keeps
  them from your host, not from orbit's agents.
- The agents can reach the internet through `edge`, as they need Claude and git remotes; what they
  can read, they could send.
- One container serves one repository: run workspaces that trust each other differently in stacks
  of their own, each with its own config, token and volumes.

## Which repository to serve

`ORBIT_WORKSPACE` in `deploy/.env` names the repository the stack serves, mounted at `/workspace`.
It defaults to `..`, the checkout `deploy/` is in, which suits a machine that does nothing but
host orbit. On a machine you also develop on, serve a clone of its own instead:

```sh
git clone ~/orbit ~/orbit-served
# in deploy/.env:
ORBIT_WORKSPACE=/home/you/orbit-served
```

and bring orbit's work back with `git pull ../orbit-served <branch>` in your checkout.

Git records a worktree by its absolute path, and the container sees the repository at
`/workspace`, not where it lives on the host, such as `/home/you/orbit`. So each side sees the
other's worktrees at paths it doesn't have:

- In the container, the worktrees orbit made under `.git/orbit` from the host, and any of yours
  elsewhere (`git worktree add ../experiment`), point at host paths. orbit's coder worktree from
  the host can't be used there, its git commands failing; and when there's none, orbit runs
  `git worktree prune` before making one, which in the container drops the record of every
  worktree at a host path, yours outside the repository included. Their files stay on disk, but
  git no longer knows them.
- On the host, the worktrees the container made point at `/workspace`, so git commands in them
  fail there, and a `git worktree prune` on the host drops their records while the container is
  using them.

A clone of its own has none of this. To serve the checkout itself, first finish or clean up
orbit's work from the host, with no tasks running and nothing left in `.git/orbit`, remove your
other worktrees of it, and don't run `git worktree prune` on the host while the container works.
The same holds for switching back.

The [health checks and container hosting plan](../plans/00012-feature-health-and-container.md) records
why the image holds no credential and what each mount is for, and the
[layered image plan](../plans/00048-feature-layered-image.md) why orbit is built in a stage of its
own and laid on a base you choose.
