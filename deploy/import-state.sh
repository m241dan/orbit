#!/usr/bin/env bash
# Copies orbit's database from a state directory on this machine into the stack's orbit-state
# volume, so the served orbit has your sessions, tasks, reviews and reports. Run it from anywhere,
# after setup.sh:
#
#   deploy/import-state.sh                  # from ~/.local/state/orbit, your own orbit's
#   deploy/import-state.sh /path/to/state   # from another state directory
#
# It copies with `orbit db backup` in a one-off container of the orbit image, so it's safe while
# an orbit on this machine is using the database, and that orbit's version reads it as it stands.
# The state directory is mounted writable, as SQLite makes its -shm file beside the database, but
# nothing in it is changed. The stack's orbit is stopped while it copies and started again after,
# and the stack's own database, if any, is set aside in the volume as
# orbit.db.before-import-<time>, with its -wal and -shm files and its fallback/ directory.
# It starts the runner first, unless it's up, as podman-compose requires it for the one-off run,
# so with the stack down the runner is left running.
# See docs/serving/container.md.
set -euo pipefail

fail() {
    printf 'import-state.sh: %s\n' "$1" >&2
    exit 1
}

command -v podman-compose >/dev/null || fail "podman-compose isn't installed: see deploy/setup.sh."

given=${1:-$HOME/.local/state/orbit}
source_dir=$(cd "$given" 2>/dev/null && pwd) || fail "$given isn't a directory."
[ -f "$source_dir/orbit.db" ] || fail "$source_dir/orbit.db isn't there: name the state directory that holds orbit.db."

cd "$(dirname "$0")"

# In the container, as the image's orbit user: set aside what's in the volume, then copy.
step='set -eu
state=$ORBIT_STATE_DIR
if [ -e "$state/orbit.db" ]; then
    kept="$state/orbit.db.before-import-$(date +%Y%m%dT%H%M%S)"
    for part in "" -wal -shm -fallback; do
        from="$state/orbit.db$part"
        [ "$part" = -fallback ] && from="$state/fallback"
        if [ -e "$from" ]; then mv "$from" "$kept$part"; fi
    done
    echo "Set the stack'"'"'s own database aside in the orbit-state volume as ${kept##*/}."
fi
orbit db backup --state-dir "$1" "$state/orbit.db"'

project=${COMPOSE_PROJECT_NAME:-${PWD##*/}}
running=$(podman ps -q --filter "label=io.podman.compose.project=$project" \
    --filter label=com.docker.compose.service=orbit)
if [ -n "$running" ]; then
    podman-compose stop orbit
    trap 'podman-compose start orbit' EXIT
fi

# The runner, which orbit depends on, so podman-compose lets the one-off run below start, even
# with the stack down.
. ./start-runner.sh
start_runner "$project"

podman-compose run --rm --no-deps -v "$source_dir:/import" --entrypoint sh orbit -c "$step" sh /import

printf '%s\n' "" "Imported $source_dir/orbit.db." \
    "A project's sessions re-attach as you add it in the web app's workspace picker, if it has the same" \
    "first commit and origin as the repository they were made in, such as a clone of it from the" \
    "same origin: see Bringing your state in, and out in docs/serving/container.md."
[ -n "$running" ] || printf '%s\n' "The stack's orbit isn't running: start the stack with podman-compose up -d."
