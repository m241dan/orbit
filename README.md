# orbit

Orbit command-line tool.

## Install

Requires [uv](https://docs.astral.sh/uv/). Orbit runs on Python 3.14, which uv fetches if it isn't installed. Agents run in habitat containers, which get the [Claude Code CLI](https://docs.claude.com/en/docs/claude-code) (`claude`) and, for roles you put on Kiro, the Kiro CLI (`kiro-cli`) from the tools image `[habitats] tools_image` names, so orbit's own machine needs neither (see [Habitat settings](docs/habitats/settings.md) and [Running agents on Kiro](docs/runtimes/kiro.md)).

Install orbit once, from a clone or straight from git, and use it on any project:

```sh
uv tool install /path/to/orbit        # or: uv tool install git+<repository-url>
orbit serve --add ~/code/project      # serve a project
orbit serve --add ~/code/other        # or several, each added once
```

`orbit serve` runs orbit's backend, and you work with it through a frontend: the web app, which
`orbit web` serves to a browser (see [Running orbit web](docs/serving/orbit-web.md)), or the
terminal frontend, `orbit-tui chat`, from the `orbit-tui` repository. A coding
assistant can drive it for you through the `driving-orbit` skill (see
[Driving orbit from an assistant](docs/serving/driving-skill.md)). `--add` names a project's
directory. Inside a git repository,
orbit works from its top level, so a subdirectory picks the whole repository. Each project brings its own verification steps, setup,
roles and limits in its `.orbit/config.toml` (see [Verification steps](docs/verification/steps.md) and
[`.orbit/config.toml`](docs/configuration/project-config.md)); without one, nothing is verified and
no setup runs. `orbit init` starts one with every setting commented out at its default (see
[The reference config](docs/configuration/reference-config.md)), and
`orbit config show` prints every setting in effect and where it came from (see
[Seeing the configuration in effect](docs/configuration/config-show.md)).

### Agents run in habitats

Every agent and every check runs in a container, the repository's habitat, which orbit builds
and starts through `orbit runner`, the one process that talks to Podman (see
[Habitats](docs/habitats/index.md)). `orbit serve` and `orbit overview` ask the
runner at `[habitats] runner` in your own `config.toml` (by default
`unix:///run/orbit/runner.sock`) first, and refuse to start when none answers there. The
[compose stack](#deploying-with-podman-compose) runs one for you. Installed on your own machine,
start one against your rootless Podman, with the images agents run on built into it, and point
`[habitats] runner` at its socket:

```sh
podman build -f deploy/Containerfile --target orbit-tools -t localhost/orbit-tools:latest .
podman build -f deploy/Containerfile --target bootstrap -t localhost/orbit-bootstrap:latest .
podman build -f deploy/Containerfile -t localhost/orbit:latest .     # the gateway's image
state=~/.local/state/orbit && mkdir -p $state/{checkouts,homes,mirrors,contracts}
orbit runner --socket "$XDG_RUNTIME_DIR/orbit/runner.sock" --owner-id 0 \
    --gateway-image localhost/orbit:latest --checkouts $state/checkouts --homes $state/homes \
    --mirrors $state/mirrors --contracts $state/contracts
```

`mcp_listen` and `mcp_upstream_host` in `[habitats]` say how the runner's gateway reaches orbit
(see [Habitat settings](docs/habitats/settings.md) and [The runner](docs/habitats/runner.md)).

### Developing orbit

To develop orbit itself, work in a clone and run it with `uv run`:

```sh
uv sync
uv run pre-commit install
```

## Quick start

```sh
orbit serve --add ~/code/project
orbit web        # in another terminal, from a clone with the web app built; then open the URL it prints
```

Pick the project and a session, and orbit opens on it, with the planner. Press `i` to type in the prompt, tell the
planner what you want built and press `enter`: it asks what it needs to know, then proposes small
tasks as drafts in the task list (see [The planner](docs/planning/planner.md)). Read them, edit
them or accept them (click a task's row to hold the task list, then `enter` edits the highlighted task and `a` accepts a draft),
then press `ctrl+r` to let the tasks run: each is done by a coder agent in the project's habitat,
checked by the project's verification steps, and landed on your branch once it passes (see
[Tasks](docs/tasks/index.md)). `ctrl+s` stops the run; every key is in
[The web app's keys](docs/web/keys.md). The terminal frontend, `orbit-tui chat`, works the same
way from a terminal.

To write or update the project's interactive HTML overview, `docs/overview.html`, from the command line:

```sh
cd ~/code/project && orbit overview
```

It hands the work to the `orbit serve` running for the project, or else runs orbit itself in a new
session named `overview`, prints a line per step (`Writing the overview…`, `Verifying…`,
`Landing…`) and where the page landed, and exits with 0 once it landed (or was written in place
outside git), 1 if it failed or couldn't land, and 130 on Ctrl+C, which stops the writer, its work
kept.

In a project without a docs bundle (no `docs/index.md`), running on its own, it first has the
planner bootstrap one beside the existing docs and lands its tasks (`Planning the docs bundle…`,
`Running <n> bundle tasks…`, a `Done:` line per task), then writes the overview from it.
`--convert-docs` converts the existing docs into the bundle instead, and `--no-bundle` skips the
bootstrap, writing the overview from the code. Without a bundle it refuses to hand off to a
running `orbit serve`, exiting with 1, unless given `--no-bundle` (see [orbit
overview](docs/tasks/overview-command.md)).

## Deploying with podman-compose

`deploy/` holds everything to run orbit as a server in containers, behind nginx, with a full
observability backend: an OpenTelemetry Collector, Tempo for traces, Prometheus for metrics, Loki
for logs and Grafana over all three, with an Orbit dashboard. It runs under podman-compose on rootless
podman alone: setup.sh and the runner refuse rootful podman, where the runner would be root. nginx is the only way in, and it listens on the server's loopback alone, so you
reach the stack from your own machine through SSH. The repository
holds no secret: `deploy/setup.sh` makes the token's directory, the certificates and Grafana's
password on the server, in files git and the image both ignore.

You need git, your commit identity in `~/.gitconfig` (orbit commits as it), and podman with
podman-compose 1.3 or later (`podman-compose version`).

```sh
git config --file ~/.gitconfig user.name 'Your Name'
git config --file ~/.gitconfig user.email you@example.com
```

### 1. Set it up

```sh
git clone <repository-url> orbit && cd orbit/deploy
./setup.sh
```

`setup.sh` writes `deploy/.env` (your user and group ids, and `ORBIT_PROJECTS`, the folder of
projects orbit may serve, `~/orbit-projects`, which it makes), `deploy/grafana.env` (a random
Grafana admin password) and `deploy/orbit-config/config.toml` (TLS on port 7433, telemetry to the
collector, and the remote `local` a client such as orbit-tui joins by, from `config.example.toml`), all readable by you alone. It
also sets `PODMAN_USERNS=keep-id` in `.env`, so your user is the container's
and orbit can write your projects. Then it builds the images, starts the runner, which runs every
agent and check in a Podman of its own, makes a CA and the server's certificate in
`deploy/orbit-config/certs`, and loads the images agents run on into the runner with
`deploy/load-images.sh`. Run it again whenever you like: it keeps what's there
and makes only what's missing. The image is orbit alone on Wolfi, with no toolchain: agents run in
habitats. `ORBIT_CHAINGUARD_REGISTRY` in `.env` pulls its base from a registry carrying
Chainguard's images, such as a company mirror, instead of `cgr.dev/chainguard`.

### 2. Bring your projects, and your sessions

Clone each project orbit is to serve into the projects folder, from its usual origin. It's mounted
at the same path in the container, and agents see none of your other files:

```sh
git clone https://github.com/you/project ~/orbit-projects/project
```

If you've used orbit on this machine before, bring its sessions, tasks and reviews along, before
adding any project to the stack:

```sh
./import-state.sh       # copies ~/.local/state/orbit/orbit.db into the stack's volume
```

A project's sessions re-attach when you add it in step 5, as it has the same first commit and
origin as where they were made (see [Your projects](docs/serving/container.md#your-projects) and
[Bringing your state in, and out](docs/serving/container.md#bringing-your-state-in-and-out)).

### 3. Start it

```sh
podman-compose up -d
./limit-processes.sh                        # the runner's process limit, which podman-compose doesn't set
podman ps                                   # deploy_orbit_1 shows healthy once it's serving
curl -fsk https://127.0.0.1:7433/readyz     # {"status": "pass"}, through nginx
```

The `runner` service starts before `orbit`, as `orbit serve` refuses to start, and exits saying
where it looked, when no runner answers at `/run/orbit/runner.sock`. `orbit serve` makes the token
in `deploy/orbit-config/token` on first start. With podman-compose,
always start the whole stack with `podman-compose up -d`, never single services after changing a
file: podman-compose 1.3 takes the whole stack down when the services it's asked for differ from
those running, and starts only those it was given.

After each rebuild (`podman-compose build`), load the images agents run on into the runner again,
with the stack up:

```sh
./load-images.sh
```

### 4. Give the agents Claude

Log in once, with your Claude subscription; the login is kept in the `claude-login` volume. The
orbit image holds no `claude`, so it runs from the `orbit-tools` image setup.sh builds, as the
orbit service's user with its volume (setup.sh prints this command, fitted to your stack, when
Claude isn't logged in):

```sh
podman run --rm -it --user "$(id -u):$(id -g)" --userns keep-id --tmpfs /home/orbit \
    -e HOME=/home/orbit -e CLAUDE_CONFIG_DIR=/home/orbit/.claude \
    -v deploy_claude-login:/home/orbit/.claude \
    --entrypoint /opt/orbit-tools/bin/claude localhost/orbit-tools:latest auth login
```

It prints a URL and waits at `Paste code here if prompted >`: open the URL on your own machine,
sign in, and paste the code back. Or put `ANTHROPIC_API_KEY=...`, or `CLAUDE_CODE_OAUTH_TOKEN=...`
from `claude setup-token`, in `deploy/.env`, and run `podman-compose up -d && ./limit-processes.sh`
again.

### 5. Connect with orbit-tui, and add your projects

On the server, the terminal frontend runs from a checkout of `orbit-tui`, joining orbit through nginx on
loopback, from `deploy/`:

```sh
orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token    # flags after it go to orbit-tui chat, such as --new
```

From your own machine, forward the ports over SSH and connect to `localhost`, which the server's
certificate holds. Copy the CA and the token once, keeping the token readable by you alone:

```sh
scp server:orbit/deploy/orbit-config/certs/ca.pem ~/.config/orbit/server-ca.pem
scp server:orbit/deploy/orbit-config/token ~/.config/orbit/server-token && chmod 600 ~/.config/orbit/server-token
ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000 server      # leave it open
orbit-tui chat --connect wss://localhost:7433/ --ca ~/.config/orbit/server-ca.pem \
    --token-file ~/.config/orbit/server-token
```

or name them in a remote (see [Two machines](docs/serving/two-machines.md)). orbit on your machine
needs only the install below (see [Install](#install)).

Add each project once, on the server: run `orbit-tui chat` on it and pick `Add <path>`, the first row of
its workspace picker, or add it from the web app's explorer (see
[The web app's pickers](docs/web/pickers.md#adding-workspaces)). The stack remembers it from then on, and its sessions re-attach if you
imported them:

```sh
orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token -C ~/orbit-projects/project
```

Or use orbit in a browser: the stack's `orbit-web` container serves the web app through nginx,
on the server's loopback port 8433. Forward it too, from your own machine, and open
http://localhost:8433/:

```sh
ssh -L 8433:127.0.0.1:8433 server      # or add -L 8433:127.0.0.1:8433 to the tunnel above
```

It has no login, so anyone who reaches that port on the server drives orbit. After updating orbit, rebuild both, so the web app speaks the protocol orbit does:
`podman-compose build orbit orbit-web && podman-compose up -d orbit orbit-web && ./limit-processes.sh` (see
[Hosting in a container](docs/serving/container.md#connecting-from-a-browser)).

Or run `orbit web` on your own machine instead, through the 7433 tunnel: build the web app once in
a checkout of orbit, then run it from there, joining the stack's `orbit serve` with the CA and
token you copied:

```sh
npm --prefix web ci && npm --prefix web run build      # puts it in src/orbit/web/assets
orbit web --connect wss://localhost:7433/ --ca ~/.config/orbit/server-ca.pem \
    --token-file ~/.config/orbit/server-token --assets src/orbit/web/assets
```

and open http://localhost:8433/, with the 8433 tunnel closed, as `orbit web` listens there (see
[Running orbit web](docs/serving/orbit-web.md)).

### 6. Watch it

With the tunnel open, Grafana is at http://localhost:3000: sign in as `admin` with the password
in `deploy/grafana.env`, and open the Orbit dashboard. It shows agents running, the task queue,
task outcomes, verification and agent durations, cost and tokens by role and model, the agents'
own telemetry and log events, and orbit's traces.

### Running it

| Task | Command, from `deploy/` |
| --- | --- |
| orbit's log | `podman-compose logs -f orbit` |
| stop everything | `podman-compose down` (add `-v` only to delete every volume: the store, Claude's login and all telemetry) |
| update orbit | `git pull && podman-compose up -d --build && ./limit-processes.sh && ./load-images.sh` |
| back up the store | `podman-compose exec orbit orbit db backup /home/orbit/.local/state/orbit/backup.db --force && podman cp deploy_orbit_1:/home/orbit/.local/state/orbit/backup.db ./orbit-backup.db` |
| rotate the token | `podman-compose exec orbit orbit token rotate`, then copy it to your machine again |
| orbit without the stack | `exporter = "none"` in `orbit-config/config.toml`, then `podman-compose up -d runner orbit nginx && ./limit-processes.sh` (orbit serve needs its runner) |
| start again after a reboot (rootless podman) | `systemctl --user enable --now podman-restart.service` once, with `loginctl enable-linger` |

What's where, and which files are secret (never commit them; `.gitignore` and `.containerignore`
already leave them out):

| File | What | Secret |
| --- | --- | --- |
| `deploy/compose.yaml`, `deploy/Containerfile`, `deploy/nginx/`, `deploy/observability/` | the services, the image, nginx's and the stack's configuration | no |
| `deploy/.env.example`, `deploy/config.example.toml` | the templates `setup.sh` copies | no |
| `deploy/.env` | your settings, and any Claude credential | yes |
| `deploy/grafana.env` | Grafana's admin password | yes |
| `deploy/orbit-config/` | orbit's `config.toml`, the token, the CA and the server's key | yes |

[Hosting in a container](docs/serving/container.md) says how it all works and what it does and
doesn't protect, [Running the stack on podman](docs/serving/podman.md) covers podman's
differences, reboots and Ubuntu's `podman-compose down` error, and
[The observability stack](docs/telemetry/observability-stack.md) covers the telemetry.

## Documentation

[The docs bundle](docs/index.md) describes how orbit works, area by area:

- [Workspaces](docs/workspaces/index.md): the projects orbit works on, picking, adding and
  removing them, and which orbit owns a repository.
- [Sessions](docs/sessions/index.md): the work in progress orbit keeps, picking and switching
  sessions, and the usage panel.
- [Tasks](docs/tasks/index.md): the task list and its editor, how agents run tasks, pauses, taking
  turns, and where tasks run and how their work lands.
- [Verification](docs/verification/index.md): the verification steps, fixes, check sets and
  merge holds, and setting up verification.
- [Planning](docs/planning/index.md): the planner, how deep it asks, its drafts and plan records,
  consultants and reports.
- [Reviews](docs/reviews/index.md): lens reviews, the merge pass, findings and where their fixes
  go, batches and super reviews.
- [Configuration](docs/configuration/index.md): roles and their fields, `.orbit/config.toml`, your
  own `config.toml` and personal roles, the reference config and `orbit init`, and
  `orbit config show`.
- [Triggers](docs/triggers/index.md): the events that start agents and check runs, the built-in
  triggers, their fields, guards and variables, and schedules.
- [Skills](docs/skills/index.md): what a skill is, orbit's and the project's, mapping paths to
  skills, and how agents get and read them.
- [Runtimes](docs/runtimes/index.md): how agents reach orbit, running them on Claude Code or Kiro,
  what a role's agents may use, its workspace level and web access, and the MCP servers orbit
  proxies to them.
- [Serving](docs/serving/index.md): running the control plane with `orbit serve`, TLS and
  certificates, connecting to it from other machines, and hosting it in a container.
- [Habitats](docs/habitats/index.md): each repository's habitat, the containers every agent and
  check runs in, and `orbit runner`, the one process that talks to Podman.
- [Storage](docs/storage/index.md): where orbit keeps things, the SQLite store, backing it up and
  forgetting a workspace, and storage failures.
- The terminal frontend, `orbit-tui`, has its own repository and docs.
- [The orbit protocol](docs/protocol/index.md): how a frontend talks to orbit's backend: envelopes,
  the handshake, every command and event, the wire format, the transport and the codes.
- [Telemetry](docs/telemetry/index.md): turning it on, the exporters, the spans orbit records and
  how traces connect, its metrics and gauges, and agents' own telemetry.
- [Development](docs/development/index.md): developing orbit itself, its code types and
  architecture, and profiling it.
- [Plans](docs/plans/index.md): the requirements records, newest first.

## License

Orbit is source-available under the [PolyForm Noncommercial License 1.0.0](LICENSE.md): you may use,
change and share it for any noncommercial purpose the license permits, passing on the license and
the line in [NOTICE](NOTICE). Commercial use needs a separate license from the owner,
[Daniel R Koris](https://github.com/m241dan).

Third-party software keeps its own license, including the MIT-licensed Three.js in
`design/web-redesign/three-bundle.js`.
