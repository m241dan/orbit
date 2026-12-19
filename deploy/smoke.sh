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

# The host port nginx publishes the web app on, as compose finds it: the environment's
# ORBIT_WEB_PORT, else the last ORBIT_WEB_PORT= line of deploy/.env, read rather than sourced,
# without its quotes, else 8433.
web_port() {
    local line=''
    if [ -n "${ORBIT_WEB_PORT:-}" ]; then
        printf '%s' "$ORBIT_WEB_PORT"
        return
    fi
    if [ -f deploy/.env ]; then
        line=$(grep -E '^[[:space:]]*ORBIT_WEB_PORT=' deploy/.env | tail -n 1)
    fi
    line=$(printf '%s' "${line#*=}" | tr -d "\"' \t\r")
    printf '%s' "${line:-8433}"
}

WEB_URL="http://127.0.0.1:$(web_port)"

# Whether the running stack's service $1 reports healthy, by podman-compose's label.
healthy() {
    podman ps --filter "label=io.podman.compose.service=$1" --format '{{.Status}}' \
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

case $MODE in
    stack) check=(check_stack) ;;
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
