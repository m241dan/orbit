# Orbit in a container

`Dockerfile` builds an image of `orbit serve` from this repository, on its own `toolchain` stage
or on the image the `BASE_IMAGE` build argument names, and `compose.yaml` runs it over TLS with
the repository, orbit's config and state, Claude Code's login and your git identity mounted in.
How to set it up, start it and connect to it is in
[Hosting in a container](../docs/serving/container.md) in the docs.

`smoke.sh`, run by hand, builds the image on several bases and checks that orbit runs on each: see
[The container smoke test](../docs/serving/smoke-test.md).
