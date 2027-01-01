# Orbit in a container

Everything to run orbit as a server with podman-compose, behind nginx, beside a full
observability stack:

- `Containerfile` builds an image of `orbit serve` from this repository: orbit alone on Chainguard's
  `wolfi-base`, from the registry the `CHAINGUARD_REGISTRY` build argument names.
- `compose.yaml` runs it over TLS with your projects folder, orbit's config and state, Claude
  Code's login and your git identity mounted in, beside `runner`, which runs every agent and check
  in a Podman of its own, sharing orbit's checkouts, homes, mirrors and contracts (`orbit serve`
  refuses to start when the runner doesn't answer); nginx, the one way in, publishing orbit (7433),
  Grafana (3000), OTLP over HTTP (4318) and the web app, `orbit-web` (8433), on the host's
  loopback alone; and the OpenTelemetry Collector, Tempo,
  Prometheus, Loki and Grafana its telemetry goes to, on internal networks orbit's agents can't
  reach the stores from.
- `compose.habitat-dev.yaml` is an override for Orbit's own development on rootless podman: it adds
  `podman-test`, a Podman apart from the stack's, for tests that need a real one, and has the
  runner mount it into Orbit's check containers alone.
- `nginx/nginx.conf.template` is nginx's configuration, and `observability/` the stack's.
- `setup.sh` makes what the repository mustn't hold: `.env` (from `.env.example`), `grafana.env`,
  `orbit-config/` (its `config.toml` from `config.example.toml`) and the certificates, and the
  projects folder, `~/orbit-projects`.
- `import-state.sh` copies the database of an orbit on this machine into the stack, so your
  sessions come along.
- `load-images.sh` builds the images agents run on and loads them, with orbit's, into the
  runner's own Podman: setup.sh runs it, and you run it again after each rebuild.
- `limit-processes.sh` sets the process limits of the runner and `podman-test` after
  `podman-compose up -d`, as podman-compose 1.3.0 passes none on; `setup.sh`, `backup.sh` and
  `import-state.sh` set the limit of a runner they start themselves.
- `backup.sh` backs the stack up into a new dated folder: orbit's database, each other volume, and
  orbit's config, `.env` and `grafana.env`.

```sh
deploy/setup.sh                # once; it prints how to log Claude in, from the orbit-tools image
git clone <url> ~/orbit-projects/<name>   # each project; then add it in the web app's workspace picker
deploy/import-state.sh         # optional: your own orbit's sessions, before adding projects
cd deploy && podman-compose up -d
./limit-processes.sh           # after each up: the runner's process limit, which podman-compose doesn't set
./load-images.sh               # after each rebuild: the images agents run on, into the runner
orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token    # the TUI, from an orbit-tui checkout
ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000 server   # from your machine: orbit and Grafana
```

The README's [Deploying with podman-compose](../README.md#deploying-with-podman-compose) walks
through it, and the docs say how it works: [Hosting in a container](../docs/serving/container.md),
[Running the stack on podman](../docs/serving/podman.md) and
[The observability stack](../docs/telemetry/observability-stack.md).

`smoke.sh`, run by hand, builds the image and checks that orbit runs in it, or, against the
running stack, proves Orbit's own habitat and runs one task in it: see
[The container smoke test](../docs/serving/smoke-test.md).
