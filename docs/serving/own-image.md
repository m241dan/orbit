---
type: concept
title: Orbit on your own image
description: Building orbit on a developer image of your own, or adding its layer to your own Dockerfile.
covers:
  - deploy/Dockerfile
  - deploy/compose.yaml
---

# Orbit on your own image

## Building on your own image

To run orbit on top of your own developer image, name it in `ORBIT_BASE_IMAGE`, in `deploy/.env`
or the shell, and build as in [Hosting in a container](container.md); with `docker build` directly, pass it as `--build-arg
BASE_IMAGE=`:

```sh
echo 'ORBIT_BASE_IMAGE=my-dev:latest' >> deploy/.env
cd deploy && docker compose build    # or podman-compose build
# or, from the repository's top level:
docker build -f deploy/Dockerfile --build-arg BASE_IMAGE=my-dev:latest -t orbit .
```

The base must be glibc Linux, and must provide git, the agent CLI your roles run on (such as
`claude`) and every tool your verification steps need, such as uv, compilers and linters: orbit
adds nothing but itself. When git is missing, `orbit serve --add /workspace` exits with status 2,
saying `Install git or put it on PATH: orbit needs it to work in a repository.`; when the agent
CLI is missing, it exits with status 2 saying which roles' runtime isn't on `PATH`. Logging Claude
in with `docker compose run --rm --no-deps --entrypoint claude orbit auth login` (or
`podman-compose run ...`, see [Hosting in a container](container.md)) works only on a
base that has `claude`; otherwise put `ANTHROPIC_API_KEY=...` in `deploy/.env`, or log in however
your image's agent CLI does.

## Adding orbit in your own Dockerfile

If you maintain a Dockerfile of your own, copy orbit in from the `orbit-bundle` stage instead.
Build that stage once, from the repository's top level:

```sh
docker build -f deploy/Dockerfile --target orbit-bundle -t orbit-bundle .
```

and add orbit's layer to your Dockerfile, with the same values as `deploy/Dockerfile`'s final
stage, so `deploy/compose.yaml`'s mounts still fit:

```dockerfile
FROM my-dev:latest

ARG UID=1000
ARG GID=1000
USER root

COPY --from=orbit-bundle /opt/orbit /opt/orbit
RUN rm -f /usr/local/bin/orbit \
    && printf '#!/bin/sh\nexec /opt/orbit/.venv/bin/python -I -m orbit "$@"\n' > /usr/local/bin/orbit \
    && chmod 755 /usr/local/bin/orbit

RUN { getent group "${GID}" >/dev/null || groupadd --gid "${GID}" orbit; } \
    && { getent passwd "${UID}" >/dev/null \
        || useradd --uid "${UID}" --gid "${GID}" --no-create-home --home-dir /home/orbit \
            --shell /bin/sh orbit; } \
    && install -d -o "${UID}" -g "${GID}" /home/orbit \
    && install -d -m 700 -o "${UID}" -g "${GID}" \
        /home/orbit/.config/orbit /home/orbit/.local/state/orbit /home/orbit/.claude

ENV HOME=/home/orbit \
    ORBIT_CONFIG_DIR=/home/orbit/.config/orbit \
    ORBIT_STATE_DIR=/home/orbit/.local/state/orbit \
    CLAUDE_CONFIG_DIR=/home/orbit/.claude \
    GIT_CONFIG_COUNT=1 \
    GIT_CONFIG_KEY_0=safe.directory \
    GIT_CONFIG_VALUE_0=/workspace

USER ${UID}:${GID}
WORKDIR /workspace
EXPOSE 7433
ENTRYPOINT ["orbit", "serve", "--add", "/workspace"]
CMD []
```

Rebuild `orbit-bundle` to update orbit; the same requirements on the base hold as above.

The [layered image plan](../plans/00048-feature-layered-image.md) records the requirements.
