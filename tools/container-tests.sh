#!/bin/sh
# Runs the tests marked podman in the modules given, the user-namespace ones included, against the
# test Podman the runner gives check containers with `[habitat] test_podman`, on 4 workers and
# without coverage. Fails, naming what's missing, rather than skipping them all when it isn't there.
set -eu

missing=""
[ "${ORBIT_PODMAN_TESTS:-}" = 1 ] || missing="$missing ORBIT_PODMAN_TESTS=1"
[ "${ORBIT_PODMAN_USERNS_TESTS:-}" = 1 ] || missing="$missing ORBIT_PODMAN_USERNS_TESTS=1"
[ -n "${ORBIT_TEST_CONTAINER_HOST:-}" ] || missing="$missing ORBIT_TEST_CONTAINER_HOST"
[ -n "${ORBIT_TEST_SCRATCH:-}" ] || missing="$missing ORBIT_TEST_SCRATCH"

if [ -n "$missing" ]; then
    echo "container-tests.sh: the test Podman isn't there, as these are missing or wrong:$missing;" \
        "the runner gives it to check containers with [habitat] test_podman." >&2
    exit 1
fi

exec uv run pytest -m podman --no-cov -n 4 -q "$@"
