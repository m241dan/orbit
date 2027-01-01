#!/usr/bin/env bash
# Sets the process limits of the stack's runner, ORBIT_RUNNER_PIDS in the environment or .env, or
# 4096, and of the test Podman (compose.habitat-dev.yaml's podman-test), 4096, when it's up.
# podman-compose 1.3.0 passes no form of a process limit to `podman run` (it ignores pids_limit and
# deploy.resources.limits.pids), so this applies them to the running containers with
# `podman update --pids-limit`; without it they'd have Podman's default of 2048. A restart keeps
# the limit; a container podman-compose recreates, as `up -d` does after a compose file changes,
# loses it. Run it from anywhere after each `podman-compose up -d`; running it again does no harm:
#
#   deploy/limit-processes.sh
#
# See docs/serving/container.md.
set -euo pipefail

RUNNER_PIDS_DEFAULT=4096
TEST_PODMAN_PIDS=4096

fail() {
    printf 'limit-processes.sh: %s\n' "$1" >&2
    shift
    printf '  %s\n' "$@" >&2
    exit 1
}

cd "$(dirname "$0")"

project=${COMPOSE_PROJECT_NAME:-${PWD##*/}}

# The setting $1 as compose finds it: the environment's, else the last $1= line of .env, read
# rather than sourced, without its quotes, else $2.
setting() {
    local line=''
    if [ -n "${!1:-}" ]; then
        printf '%s' "${!1}"
        return
    fi
    if [ -f .env ]; then
        line=$(grep -E "^[[:space:]]*$1=" .env | tail -n 1 || true)
    fi
    line=$(printf '%s' "${line#*=}" | tr -d "\"' \t\r")
    printf '%s' "${line:-$2}"
}

# The ids of the running containers of this project's service $1.
service_containers() {
    podman ps -q --filter "label=io.podman.compose.project=$project" \
        --filter "label=com.docker.compose.service=$1"
}

# Sets the process limit of each running container of service $1 to $2.
limit_service() {
    local id
    for id in $(service_containers "$1"); do
        podman update --pids-limit "$2" "$id" >/dev/null
        printf 'Limited %s to %s processes.\n' "$1" "$2"
    done
}

[ -n "$(service_containers runner)" ] \
    || fail "the runner isn't up, so there's no process limit to set: start the stack with" \
        "podman-compose up -d"

limit_service runner "$(setting ORBIT_RUNNER_PIDS "$RUNNER_PIDS_DEFAULT")"
limit_service podman-test "$TEST_PODMAN_PIDS"
