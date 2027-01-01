#!/usr/bin/env bash
# Sets the process limits of the stack's runner, ORBIT_RUNNER_PIDS in the environment or .env, or
# 4096, and of the test Podman (compose.habitat-dev.yaml's podman-test), 4096, when it's up.
# podman-compose 1.3.0 passes no form of a process limit to `podman run` (it ignores pids_limit and
# deploy.resources.limits.pids), so this applies them to the running containers with
# `podman update --pids-limit`; without it they'd have Podman's default of 2048. A restart keeps
# the limit; a container podman-compose recreates, as `up -d` does after a compose file changes or
# a rebuild, and `up --force-recreate` of any service depending on the runner does, loses it. Run
# it from anywhere after each `podman-compose up -d`; running it again does no harm:
#
#   deploy/limit-processes.sh
#
# See docs/serving/container.md.
set -euo pipefail

fail() {
    printf 'limit-processes.sh: %s\n' "$1" >&2
    shift
    printf '  %s\n' "$@" >&2
    exit 1
}

cd "$(dirname "$0")"
. ./process-limits.sh

project=${COMPOSE_PROJECT_NAME:-${PWD##*/}}

[ -n "$(service_containers "$project" runner)" ] \
    || fail "the runner isn't up, so there's no process limit to set: start the stack with" \
        "podman-compose up -d"

limit_runner "$project"
limit_service "$project" podman-test "$TEST_PODMAN_PIDS"
