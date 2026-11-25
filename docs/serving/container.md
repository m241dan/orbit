---
type: concept
title: Hosting in a container
description: The image deploy/Dockerfile builds, the compose file's mounts, setting it up, its healthcheck, and switching between host and container.
covers:
  - deploy/Dockerfile
  - deploy/compose.yaml
---

# Hosting in a container

The recommended way to host the control plane is in a container, built from this repository's
own files: `deploy/Dockerfile` makes an image of `orbit serve`, and `deploy/compose.yaml` runs it
over TLS. The image holds no credential: Claude's login, the token, the certificates and their
keys live in volumes, and `.dockerignore` keeps `.env`, `orbit-config`, keys and `.git` out of the
build.

The Dockerfile has three stages:

- `toolchain`, the tools the agents work with: Python 3.14, git, curl, Node.js LTS, the Claude
  Code CLI pinned by the `CLAUDE_CODE_VERSION` build argument, and uv.
- `orbit-bundle`, orbit itself: orbit's pinned uv downloads a Python 3.14 of orbit's own and
  installs orbit from the checkout with `uv sync --frozen --no-dev`, all into a self-contained
  `/opt/orbit`. The Python and the locked dependencies are installed in layers of their own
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

The compose file runs one service, `orbit`, as your user (`user: "${UID:-1000}:${GID:-1000}"`,
so the commits it makes in your checkout are yours), with these mounts:

| Mount | In the container | What |
| --- | --- | --- |
| the repository (`..`) | `/workspace` | the checkout `orbit serve --add /workspace` serves; git trusts it through `safe.directory` |
| `deploy/orbit-config` | `/home/orbit/.config/orbit` (`ORBIT_CONFIG_DIR`) | `config.toml`, the token and the certificates |
| the volume `orbit-state` | `/home/orbit/.local/state/orbit` (`ORBIT_STATE_DIR`) | the store and run files |
| the volume `claude-login` | `/home/orbit/.claude` (`CLAUDE_CONFIG_DIR`) | Claude Code's login |
| `~/.gitconfig`, read-only | `/home/orbit/.gitconfig` | your commit identity |

The `deploy/orbit-config` and `~/.gitconfig` mounts are binds in compose's long syntax with
`create_host_path: false`, so a missing source stops `docker compose up` with an error, rather
than Docker making it an empty root-owned directory on the host (which `orbit serve` can't write
its token to, and which at `~/.gitconfig` breaks git on the host too). So make
`deploy/orbit-config` before you start (step 1 below), and have a file at `~/.gitconfig`. If your
identity lives elsewhere, such as in `~/.config/git/config`, either make `~/.gitconfig` or point
the gitconfig mount's `source:` at another file, such as one holding just your identity:

```ini
[user]
	name = Your Name
	email = you@example.com
```

Bash doesn't export `UID` or `GID`, so unless your ids are 1000, run `export UID; export GID=$(id
-g)` first, or put both in `deploy/.env`; the image is built with the same ids.

To set it up, from the repository's top level, with no orbit work left from the host (see
[Switching between host and container](#switching-between-host-and-container) below):

1. Make the CA and the server's certificate as in [TLS](tls.md), naming the host clients reach
   the server by, and put `server.pem` and `server-key.pem` in `deploy/orbit-config/tls`:

   ```sh
   mkdir -p deploy/orbit-config/tls && chmod 700 deploy/orbit-config
   cp server.pem server-key.pem deploy/orbit-config/tls/ && chmod 600 deploy/orbit-config/tls/server-key.pem
   ```

2. Write `deploy/orbit-config/config.toml`, serving TLS on every address inside the container with
   the paths as the container sees them:

   ```toml
   [server]
   host = "0.0.0.0"
   tls = "tls"   # or "mtls", with client_ca
   cert = "/home/orbit/.config/orbit/tls/server.pem"
   key = "/home/orbit/.config/orbit/tls/server-key.pem"
   ```

3. Log Claude in once, into the `claude-login` volume, or put `ANTHROPIC_API_KEY=...` in
   `deploy/.env` (kept out of git and the image) instead:

   ```sh
   cd deploy
   docker compose build
   docker compose run --rm --entrypoint claude orbit login
   ```

4. Start it: `docker compose up -d`. `orbit serve` takes the commit identity from your
   `~/.gitconfig`, and stops with status 2 if it has none (see [Running orbit serve](orbit-serve.md)). It makes the token in `deploy/orbit-config/token` on first start; `docker compose
   logs orbit` shows its line with the URL.

To connect from another machine, copy `ca.pem` and the token (under `mtls`, make the client its
certificate instead) as in [Two machines](two-machines.md), name the server in `[remotes]`, and run
`orbit chat --remote work`.

The healthcheck asks `/readyz` inside the container every 30 seconds with orbit's private Python
(`/opt/orbit/.venv/bin/python -I`, so the base needn't have curl), leaving the certificate unchecked
as it connects to `127.0.0.1`. So `docker compose ps` shows the container healthy once `orbit
serve` answers 200: `pass` when it's serving, or `warn` (`read_only`) when another orbit owns the
repository. A 503 (`starting`, `shutting_down` or `storage_halted`, see [Health checks](health-checks.md))
marks it unhealthy; storage halted needs your attention, not a restart.

To back up the store, back it up inside the container and copy the backup out:

```sh
docker compose exec orbit orbit db backup /home/orbit/.local/state/orbit/backup.db --force
docker compose cp orbit:/home/orbit/.local/state/orbit/backup.db ./orbit-backup.db
```

On a single Linux machine you can skip TLS: the compose file's commented variant uses the host's
network (`network_mode: host`, no `ports:`), with `host = "127.0.0.1"` and `tls = "off"` in
`config.toml`, and a healthcheck over `http://`. Frontends on the same machine then connect to
`ws://127.0.0.1:7433/` with the token in `deploy/orbit-config/token`.

A manual smoke test, after the setup above:

```sh
cd deploy
docker compose up -d --build
docker compose ps                     # healthy, once it's serving
curl -fsk https://127.0.0.1:7433/readyz   # {"status": "pass"}
orbit chat --connect wss://orbit.example.lan:7433/ --ca ca.pem --token-file orbit-config/token
```

What the container doesn't protect: the agents run inside it as the same user as `orbit serve`, so
they can read and change the control plane's own files, the token, the certificates' keys, the
store and Claude's login, like the rest of the container; the container keeps them from your host,
not from orbit's agents. And one container serves one repository: run workspaces that trust each
other differently in containers of their own, each with its own config, token and volumes.

## Switching between host and container

Git records a worktree by its absolute path, and the
container sees your checkout at `/workspace`, not where it lives on the host, such as
`/home/me/code/orbit`. So the worktrees an `orbit chat` or `orbit serve` on the host made under
`.git/orbit` point at host paths the container doesn't have, and those the container makes point
at `/workspace`, which the host doesn't have: on the other side, git commands in them fail, and
a `git worktree prune` there drops their records as stale. Before you switch, either way, finish
or clean up orbit's work: no tasks running and nothing left in `.git/orbit`. And while the
container is working, don't run `git worktree prune` on the host, which would delete the records
of the container's live worktrees.

The [health checks and container hosting plan](../plans/00012-feature-health-and-container.md) records
why the image holds no credential and what each mount is for, and the
[layered image plan](../plans/00048-feature-layered-image.md) why orbit is built in a stage of its
own and laid on a base you choose.
