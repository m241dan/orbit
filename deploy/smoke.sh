#!/usr/bin/env bash
# Builds orbit's image (deploy/Containerfile) with podman and checks that `orbit --help` succeeds
# in it, or checks the running stack's web app. It prints a PASS or FAIL line and exits non-zero on
# a failure. Run it by hand from the repository root; it needs podman, and is not part of orbit's
# checks.
#
#   deploy/smoke.sh          # build the image and check it
#   deploy/smoke.sh stack    # the stack that `podman-compose up -d` started
#   KEEP=1 deploy/smoke.sh   # keep the orbit-smoke:latest image it builds
#
# "stack" builds nothing: it waits for the running stack's orbit and orbit-web to be healthy, then
# checks that nginx answers the web app's /healthz with 200 and that its /config.json names
# wss://orbit:7433/, on the port ORBIT_WEB_PORT names in the environment or deploy/.env, or 8433.
# Then it checks the runner is up, builds and proves the habitat of SMOKE_REPOSITORY (default
# ${ORBIT_PROJECTS}/orbit, Orbit's own clone in the projects folder) with `orbit habitat build`,
# gives that workspace one small task through a one-stage batch, adding a line "smoke test" to
# docs/log.md under today's date, waits up to SMOKE_TASK_TIMEOUT seconds (default 1800) for it to
# land, and checks that no container orbit serve started is left running in the runner. That part
# can take a long while: the habitat's build and checks, then a planner and a coder.
set -eu

cd "$(dirname "$0")/.."

MODE=${1:-image}
IMAGE=orbit-smoke:latest
BUILT=()

cleanup() {
    if [ "${KEEP:-0}" != 1 ] && [ "${#BUILT[@]}" -gt 0 ]; then
        podman image rm "${BUILT[@]}" >/dev/null || true
    fi
}
trap cleanup EXIT

# The setting $1 as compose finds it: the environment's, else the last $1= line of deploy/.env,
# read rather than sourced, without its quotes, else $2.
setting() {
    local line=''
    if [ -n "${!1:-}" ]; then
        printf '%s' "${!1}"
        return
    fi
    if [ -f deploy/.env ]; then
        line=$(grep -E "^[[:space:]]*$1=" deploy/.env | tail -n 1 || true)
    fi
    line=$(printf '%s' "${line#*=}" | tr -d "\"' \t\r")
    printf '%s' "${line:-$2}"
}

# The host port nginx publishes the web app on: ORBIT_WEB_PORT, else 8433.
web_port() {
    setting ORBIT_WEB_PORT 8433
}

WEB_URL="http://127.0.0.1:$(web_port)"

# Whether the running stack's service $1 reports healthy, by podman-compose's label.
healthy() {
    podman ps --filter "label=com.docker.compose.service=$1" --format '{{.Status}}' \
        | grep -q '(healthy)'
}

# Waits up to two minutes for orbit and orbit-web to be healthy, then checks the web app through
# nginx, with the loopback Host orbit web answers.
check_stack() {
    local tries=0 config
    until healthy orbit && healthy orbit-web; do
        tries=$((tries + 1))
        if [ "$tries" -gt 24 ]; then
            echo "orbit and orbit-web weren't both healthy within two minutes" >&2
            return 1
        fi
        sleep 5
    done
    curl -fsS -o /dev/null -H 'Host: localhost' "$WEB_URL/healthz" \
        || { echo "nginx didn't answer the web app's /healthz with 200" >&2; return 1; }
    config=$(curl -fsS -H 'Host: localhost' "$WEB_URL/config.json") \
        || { echo "nginx didn't answer the web app's /config.json" >&2; return 1; }
    printf '%s\n' "$config"
    case $config in
        *'"wss://orbit:7433/"'*) ;;
        *) echo "the web app's /config.json doesn't name wss://orbit:7433/" >&2; return 1 ;;
    esac
}

# podman-compose, run on the stack in deploy/.
compose() {
    (cd deploy && podman-compose "$@")
}

# Whether the running stack's service $1 is up, by podman-compose's label.
running() {
    podman ps --filter "label=com.docker.compose.service=$1" --format '{{.Status}}' | grep -q '^Up'
}

# The batch file named $1 giving the workspace in repos.txt its one task, a line anyone reading
# docs/log.md can see.
smoke_batch() {
    cat <<EOF
name = "$1"
repos = "repos.txt"
parallel = 1

[[stages]]
title = "Smoke test"
goal = "As one small task, add a line 'smoke test' to docs/log.md under today's date."
done = "docs/log.md has a line 'smoke test' under today's date, and it has landed."
EOF
}

# Writes standard input to the file $2 in the directory $1 of the orbit container, making it.
write_in_orbit() {
    compose exec -T orbit sh -c 'mkdir -p "$1" && cat > "$1/$2"' sh "$1" "$2"
}

# Gives the workspace $1 one task, through a one-stage batch run in the orbit container, and waits
# up to SMOKE_TASK_TIMEOUT seconds for the batch to finish with its repository done, then deletes
# the batch, whose session stays, so frontends list the workspace again; a batch whose task didn't
# land is kept.
run_task() {
    local repository=$1 limit=${SMOKE_TASK_TIMEOUT:-1800} name dir status
    case $limit in
        '' | *[!0-9]* | 0)
            echo "SMOKE_TASK_TIMEOUT must be a whole number of seconds: it's '$limit'" >&2
            return 1
            ;;
    esac
    name="smoke-$(date +%Y%m%d%H%M%S)"
    dir="/tmp/orbit-$name"
    write_in_orbit "$dir" repos.txt <<<"$repository" \
        || { echo "couldn't write the batch's repository list in the orbit container" >&2; return 1; }
    write_in_orbit "$dir" batch.toml <<<"$(smoke_batch "$name")" \
        || { echo "couldn't write the batch file in the orbit container" >&2; return 1; }
    (cd deploy && timeout "$limit" podman-compose exec -T orbit \
        orbit batch start "$dir/batch.toml" --follow) && status=0 || status=$?
    case $status in
        0) ;;
        124)
            echo "the task in $repository didn't land within $limit seconds" \
                "(SMOKE_TASK_TIMEOUT)" >&2
            return 1
            ;;
        *) echo "orbit batch start $name --follow failed with status $status" >&2; return 1 ;;
    esac
    compose exec -T orbit orbit batch status "$name" | grep -Eq ' · done( · |$)' || {
        echo "the task in $repository didn't land: orbit batch status $name doesn't say" \
            "done; the batch is kept to look at, and frontends list it in the workspace's" \
            "place until orbit batch delete $name" >&2
        return 1
    }
    compose exec -T orbit orbit batch delete "$name" > /dev/null || {
        echo "couldn't delete the batch $name, which frontends list in the workspace's place" \
            "until orbit batch delete $name" >&2
        return 1
    }
}

# Checks the runner is up, proves the habitat of SMOKE_REPOSITORY, runs one task in it and checks
# nothing orbit serve started is left running in the runner.
check_habitat() {
    local projects repository listed leftover
    projects=$(setting ORBIT_PROJECTS '')
    repository=${SMOKE_REPOSITORY:-${projects:+$projects/orbit}}
    case $repository in
        /*) ;;
        *)
            echo "set SMOKE_REPOSITORY, or ORBIT_PROJECTS in deploy/.env, to an absolute path:" \
                "it's '$repository'" >&2
            return 1
            ;;
    esac
    running runner || { echo "the runner isn't up" >&2; return 1; }
    compose exec -T orbit orbit habitat build "$repository" \
        || { echo "orbit habitat build $repository didn't prove its habitat" >&2; return 1; }
    run_task "$repository" || return 1
    # orbit serve's id is serve-<hash>, and a label=key=value filter matches the whole value.
    listed=$(compose exec -T runner podman ps --filter label=orbit.started-by \
        --format '{{.ID}} {{index .Labels "orbit.started-by"}}') \
        || { echo "couldn't list the runner's containers" >&2; return 1; }
    leftover=$(printf '%s\n' "$listed" \
        | awk '$2 ~ /^serve-/ { printf "%s%s", separator, $1; separator = " " }')
    if [ -n "$leftover" ]; then
        echo "containers orbit serve started are left running in the runner: $leftover" >&2
        return 1
    fi
}

check_help() {
    podman run --rm --entrypoint orbit "$1" --help >/dev/null
}

# Builds the image $1 and checks that orbit runs in it; the first failure stops it.
smoke() {
    local image=$1
    podman build -f deploy/Containerfile -t "$image" . || { echo "the build failed" >&2; return 1; }
    BUILT+=("$image")
    check_help "$image" || { echo "orbit --help failed" >&2; return 1; }
}

# Checks the web app, then the habitat and a task, stopping at the first failure.
check_whole_stack() {
    check_stack && check_habitat
}

case $MODE in
    stack) check=(check_whole_stack) ;;
    image) check=(smoke "$IMAGE") ;;
    *) echo "usage: deploy/smoke.sh [stack]" >&2; exit 2 ;;
esac

echo "=== $MODE"
if "${check[@]}"; then
    echo "PASS $MODE"
else
    echo "FAIL $MODE"
    exit 1
fi
