# Orbit's control plane, `orbit serve`, in a container: see docs/serving/container.md.
# Build it from the repository root, as deploy/compose.yaml does:
#   docker build -f deploy/Dockerfile -t orbit .
# The image holds no credential: Claude's login, the token and the certificates live in volumes.
#
# Three stages:
# - toolchain: the tools agents work with (Python 3.14, git, curl, Node.js LTS, Claude Code and
#   uv), the default base of the final stage.
# - orbit-bundle: orbit and its own Python, built with orbit's pinned uv into a self-contained
#   /opt/orbit, at the paths it has in the final image.
# - the final stage: BASE_IMAGE with /opt/orbit copied in, an `orbit` launcher on PATH and
#   orbit's user, directories and environment. BASE_IMAGE names the image that supplies the
#   toolchain: the toolchain stage by default, or your own glibc Linux developer image with
#   --build-arg BASE_IMAGE=...
ARG BASE_IMAGE=toolchain

FROM node:24-bookworm-slim AS node

FROM python:3.14-slim AS toolchain

# Claude Code's CLI, pinned so builds are reproducible; raise it with --build-arg.
ARG CLAUDE_CODE_VERSION=2.1.304

RUN apt-get update \
    && apt-get install -y --no-install-recommends git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Node.js LTS, for the Claude Code CLI.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
    && npm cache clean --force

COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv

FROM debian:bookworm-slim AS orbit-bundle

# Orbit's pinned uv, used only here: the final image doesn't need it.
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv

# Orbit from this checkout, with the versions uv.lock pins and its extras (the OpenTelemetry SDK
# and exporters, so [telemetry] can be turned on in the container), on a Python of its own that uv
# downloads. Everything lands under /opt/orbit: the venv's interpreter links to the Python
# there, and the venv holds orbit itself rather than pointing at the source.
ENV UV_PYTHON_DOWNLOADS=automatic \
    UV_PYTHON_INSTALL_DIR=/opt/orbit/python \
    UV_PYTHON_PREFERENCE=only-managed \
    UV_PROJECT_ENVIRONMENT=/opt/orbit/.venv \
    UV_COMPILE_BYTECODE=1
# The Python, then the locked dependencies, then orbit itself, each in its own layer: an edit to
# the checkout reinstalls only orbit, and the Python and the dependencies stay cached until
# pyproject.toml or uv.lock changes.
RUN uv python install 3.14 && rm -rf /root/.cache/uv
WORKDIR /opt/orbit/src
COPY pyproject.toml uv.lock /opt/orbit/src/
RUN uv sync --frozen --no-dev --all-extras --no-install-project --python 3.14 && rm -rf /root/.cache/uv
COPY . /opt/orbit/src
RUN uv sync --frozen --no-dev --all-extras --no-editable --python 3.14 && rm -rf /root/.cache/uv

FROM ${BASE_IMAGE}

# The orbit user's ids, which should match the owner of the mounted repository.
ARG UID=1000
ARG GID=1000

# The base may end as a user of its own: the setup runs as root. It installs nothing but orbit,
# and its shell steps are POSIX sh, as the base may have no bash.
USER root

# Only `orbit` goes on PATH: orbit's Python stays private, so it never shadows the base's. It
# runs isolated (-I), so the base's PYTHONPATH and PYTHONHOME can't reach it, while they stay in
# the environment of the agents orbit starts. The launcher replaces any orbit the base has.
COPY --from=orbit-bundle /opt/orbit /opt/orbit
RUN /opt/orbit/.venv/bin/python -I -c '' \
    || { echo "orbit's layer needs a glibc Linux base image" >&2; exit 1; }
RUN rm -f /usr/local/bin/orbit \
    && printf '#!/bin/sh\nexec /opt/orbit/.venv/bin/python -I -m orbit "$@"\n' > /usr/local/bin/orbit \
    && chmod 755 /usr/local/bin/orbit

# A user and a group the base already has with the build's ids are reused, or `orbit` is made.
# Either way HOME is /home/orbit, and a reused user's passwd entry is left as it is.
RUN { command -v groupadd && command -v useradd; } >/dev/null \
    || { echo "orbit's layer needs groupadd and useradd in the base image (shadow-utils or passwd)" >&2; exit 1; }
RUN { getent group "${GID}" >/dev/null || groupadd --gid "${GID}" orbit; } \
    && { getent passwd "${UID}" >/dev/null \
        || useradd --uid "${UID}" --gid "${GID}" --no-create-home --home-dir /home/orbit \
            --shell /bin/sh orbit; } \
    && install -d -o "${UID}" -g "${GID}" /home/orbit \
    && install -d -m 700 -o "${UID}" -g "${GID}" \
        /home/orbit/.config/orbit /home/orbit/.local/state/orbit /home/orbit/.claude

# The repository is bind-mounted, owned by the host's user rather than the container's, so git
# trusts it through the environment, which needs no git at build time.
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
# Cleared, so a base's own CMD isn't passed to orbit as arguments.
CMD []
