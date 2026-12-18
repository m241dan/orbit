---
type: concept
title: Orbit on your own image
description: Building orbit on a developer image of your own, or adding its layer to your own Containerfile.
covers:
  - deploy/Containerfile
  - deploy/compose.yaml
---

# Orbit on your own image

## Building on your own image

To run orbit on top of your own developer image, name it in `ORBIT_BASE_IMAGE`, in `deploy/.env`
or the shell, and build as in [Hosting in a container](container.md); with `podman build`
directly, pass it as `--build-arg BASE_IMAGE=`:

```sh
echo 'ORBIT_BASE_IMAGE=my-dev:latest' >> deploy/.env
cd deploy && podman-compose build
# or, from the repository's top level:
podman build -f deploy/Containerfile --build-arg BASE_IMAGE=my-dev:latest -t orbit .
```

The base must be glibc Linux, and must provide git, `groupadd` and `useradd` (from shadow-utils
or passwd), and every tool your verification steps need, such as compilers and linters. Orbit's
layer runs `groupadd` and `useradd` to make its `orbit` user, or reuses a user the base already
has with the build's ids; when either is missing, the build stops, saying `orbit's layer needs
groupadd and useradd in the base image (shadow-utils or passwd)`.

Orbit adds itself, and each of its tools the base has none of its own of on `PATH`: the Claude
Code CLI (`claude`), the Kiro CLI (`kiro-cli`, with `kiro-cli-chat` and `kiro-cli-term`) and uv,
at the versions `deploy/Containerfile` pins (see [Hosting in a container](container.md)). Where
the base has its own, the base's copy is used, whatever its version. It runs no package manager
on your base, so it can't add git: when git is missing, `orbit serve --add /workspace` exits with
status 2, saying `Install git or put it on PATH: orbit needs it to work in a repository.` Logging
Claude in with `podman-compose run --rm --no-deps --entrypoint claude orbit auth login` works on
any base, or put `ANTHROPIC_API_KEY=...` in `deploy/.env` (see
[Hosting in a container](container.md)).

Orbit's own browser checks, the web app's Playwright tests (see
[Browser tests](../development/web-frontend.md#browser-tests)), also need the system libraries
headless Chromium runs on, which the `toolchain` stage installs and your image may lack. Add them
as root in your image, where `<version>` is the `@playwright/test` version `web/package.json`
pins:

```containerfile
RUN npx -y playwright@<version> install-deps chromium
```

or on a running container, with `sudo npx -y playwright@<version> install-deps chromium`. They're
only the libraries: the browser itself goes in `~/.cache/ms-playwright`, which the worktree setup
fills.

## Adding orbit in your own Containerfile

If you maintain a Containerfile (or Dockerfile) of your own, copy orbit in from the
`orbit-bundle` stage, and its tools from the `orbit-tools` stage, instead. Build those stages
once, from the repository's top level, each under its own name:

```sh
podman build -f deploy/Containerfile --target orbit-bundle -t orbit-bundle .
podman build -f deploy/Containerfile --target orbit-tools -t orbit-tools .
```

and add orbit's layer to yours, with the same values as `deploy/Containerfile`'s final stage,
so `deploy/compose.yaml`'s mounts still fit:

```containerfile
FROM my-dev:latest

ARG UID=1000
ARG GID=1000
USER root

COPY --from=orbit-bundle /opt/orbit /opt/orbit
RUN rm -f /usr/local/bin/orbit \
    && printf '#!/bin/sh\nexec /opt/orbit/.venv/bin/python -I -m orbit "$@"\n' > /usr/local/bin/orbit \
    && chmod 755 /usr/local/bin/orbit
RUN --mount=type=bind,from=orbit-tools,source=/opt/orbit-tools/bin,target=/tmp/orbit-tools \
    { command -v claude >/dev/null || cp /tmp/orbit-tools/claude /usr/local/bin/; } \
    && { command -v kiro-cli >/dev/null || cp /tmp/orbit-tools/kiro-cli \
        /tmp/orbit-tools/kiro-cli-chat /tmp/orbit-tools/kiro-cli-term /usr/local/bin/; } \
    && { command -v uv >/dev/null || cp /tmp/orbit-tools/uv /usr/local/bin/; }

RUN { getent group "${GID}" >/dev/null || groupadd --gid "${GID}" orbit; } \
    && { getent passwd "${UID}" >/dev/null \
        || useradd --uid "${UID}" --gid "${GID}" --no-create-home --home-dir /home/orbit \
            --shell /bin/sh orbit; } \
    && install -d -o "${UID}" -g "${GID}" /home/orbit \
    && install -d -m 700 -o "${UID}" -g "${GID}" \
        /home/orbit/.config/orbit /home/orbit/.local/state/orbit \
        /home/orbit/.kiro /home/orbit/.local/share/kiro-cli /home/orbit/.claude

ENV HOME=/home/orbit \
    ORBIT_CONFIG_DIR=/home/orbit/.config/orbit \
    ORBIT_STATE_DIR=/home/orbit/.local/state/orbit \
    CLAUDE_CONFIG_DIR=/home/orbit/.claude

USER ${UID}:${GID}
WORKDIR /home/orbit
EXPOSE 7433
ENTRYPOINT ["orbit", "serve"]
CMD []
```

Rebuild `orbit-bundle` to update orbit, and `orbit-tools` to update its tools; the same
requirements on the base hold as above.

The [layered image plan](../plans/00048-feature-layered-image.md) records why orbit is a layer on a
base you choose; since then, orbit brings its agent CLIs and uv to a base that lacks them.
