# Orbit in a container

Everything to run orbit as a server with Docker's compose plugin or podman-compose, behind nginx,
beside a full observability stack:

- `Dockerfile` builds an image of `orbit serve` from this repository, on its own `toolchain` stage
  or on the image the `BASE_IMAGE` build argument names.
- `compose.yaml` runs it over TLS with the repository, orbit's config and state, Claude Code's
  login and your git identity mounted in; nginx, the one way in, publishing orbit, Grafana and
  OTLP over HTTP on the host's loopback alone; and the OpenTelemetry Collector, Tempo,
  Prometheus, Loki and Grafana its telemetry goes to, on internal networks orbit's agents can't
  reach the stores from.
- `nginx/nginx.conf.template` is nginx's configuration, and `observability/` the stack's.
- `setup.sh` makes what the repository mustn't hold: `.env` (from `.env.example`), `grafana.env`,
  `orbit-config/` (its `config.toml` from `config.example.toml`) and the certificates.

```sh
deploy/setup.sh                # once; runs podman-compose if it's installed, else docker compose
cd deploy && podman-compose up -d
podman-compose exec orbit orbit chat --remote local    # the TUI, on the server
ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000 server   # from your machine: orbit and Grafana
```

The README's [Deploying with Docker Compose or podman-compose](../README.md#deploying-with-docker-compose-or-podman-compose)
walks through it, and the docs say how it works: [Hosting in a container](../docs/serving/container.md)
and [The observability stack](../docs/telemetry/observability-stack.md).

`smoke.sh`, run by hand, builds the image on several bases and checks that orbit runs on each: see
[The container smoke test](../docs/serving/smoke-test.md).
