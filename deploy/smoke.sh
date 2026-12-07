#!/usr/bin/env bash
# Builds orbit's image (deploy/Containerfile) with podman on each base image and checks that it
# works there, or checks the running stack's web app: `orbit --help` succeeds, claude, kiro-cli and uv each run, the base's or orbit's,
# the base's own python3, if it has one, isn't orbit's private Python under /opt/orbit, and on a
# base without git `orbit serve --add /workspace` on a repository exits with status 2 and the hint
# to install git. It prints a PASS or FAIL line per
# base and exits non-zero if any base failed. Run it by hand from the repository root; it needs
# podman, and is not part of orbit's checks.
#
#   deploy/smoke.sh                     # the default base, Ubuntu 24.04 and a devcontainer image
#   deploy/smoke.sh default my-dev:latest
#   deploy/smoke.sh stack               # the stack that `podman-compose up -d` started
#   KEEP=1 deploy/smoke.sh              # keep the orbit-smoke:* images it builds
#
# "default" builds with no BASE_IMAGE, on the Containerfile's own toolchain stage. Name other bases
# in full, with their registry, as podman resolves a short name only through its aliases. "stack"
# builds nothing: it waits for the running stack's orbit and orbit-web to be healthy, then checks
# that nginx answers the web app's /healthz with 200 and that its /config.json names
# wss://orbit:7433/, on the port ORBIT_WEB_PORT names in the environment or deploy/.env, or 8433.
set -eu

cd "$(dirname "$0")/.."

DEFAULT_BASES=(default docker.io/library/ubuntu:24.04 mcr.microsoft.com/devcontainers/base:ubuntu)
if [ "$#" -gt 0 ]; then
    BASES=("$@")
else
    BASES=("${DEFAULT_BASES[@]}")
fi

SCRATCH=$(mktemp -d)
BUILT=()

cleanup() {
    rm -rf "$SCRATCH"
    if [ "${KEEP:-0}" != 1 ] && [ "${#BUILT[@]}" -gt 0 ]; then
        podman image rm "${BUILT[@]}" >/dev/null || true
    fi
}
trap cleanup EXIT

# The image tag for the base $2, the $1th on the list: a tag allows only these characters.
tag_for() {
    printf '%s-%s' "$1" "$(printf '%s' "$2" | tr -c 'A-Za-z0-9_.-' '-')"
}

build() {
    local base=$1 image=$2
    if [ "$base" = default ]; then
        podman build -f deploy/Containerfile -t "$image" .
    else
        podman build -f deploy/Containerfile --build-arg BASE_IMAGE="$base" -t "$image" .
    fi
}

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

# Fails unless each tool orbit brings, the base's own or orbit's, runs on PATH as orbit's user.
check_tools() {
    podman run --rm --entrypoint sh "$1" -c \
        'for tool in claude kiro-cli uv; do "$tool" --version || exit 1; done'
}

# Fails when the base's python3, as found on PATH or after resolving its links, is orbit's.
check_python() {
    podman run --rm --entrypoint sh "$1" -c '
        found=$(command -v python3) || { echo "no python3: skipped"; exit 0; }
        real=$(readlink -f "$found" 2>/dev/null || printf "%s" "$found")
        for path in "$found" "$real"; do
            case $path in
                /opt/orbit/*) echo "python3 is orbit'"'"'s: $found -> $real" >&2; exit 1 ;;
            esac
        done
        echo "python3 is the base'"'"'s: $found -> $real"'
}

# On a base without git, `orbit serve --add /workspace` on a repository must exit 2 with the hint.
check_missing_git() {
    local image=$1 repo status=0 output
    if podman run --rm --entrypoint sh "$image" -c 'command -v git' >/dev/null; then
        echo "the base has git: skipped the missing-git check"
        return 0
    fi
    repo=$(mktemp -d "$SCRATCH/repo.XXXXXX")
    git init -q "$repo" || return 1
    chmod -R a+rX "$repo"
    output=$(podman run --rm -v "$repo:/workspace" "$image" --add /workspace 2>&1) || status=$?
    printf '%s\n' "$output"
    if [ "$status" -ne 2 ]; then
        echo "orbit serve exited with $status without git, not 2" >&2
        return 1
    fi
    case $output in
        *"Install git"*) ;;
        *) echo "orbit serve didn't say to install git" >&2; return 1 ;;
    esac
}

# Builds the base $2 as the image $1 and runs every check on it; the first failure stops it.
smoke() {
    local image=$1 base=$2
    build "$base" "$image" || { echo "the build failed" >&2; return 1; }
    BUILT+=("$image")
    check_help "$image" || { echo "orbit --help failed" >&2; return 1; }
    check_tools "$image" || return 1
    check_python "$image" || return 1
    check_missing_git "$image" || return 1
}

RESULTS=()
FAILED=0
INDEX=0
for base in "${BASES[@]}"; do
    INDEX=$((INDEX + 1))
    image="orbit-smoke:$(tag_for "$INDEX" "$base")"
    echo "=== $base ($image)"
    if [ "$base" = stack ]; then
        check=(check_stack)
    else
        check=(smoke "$image" "$base")
    fi
    if "${check[@]}"; then
        RESULTS+=("PASS $base")
    else
        RESULTS+=("FAIL $base")
        FAILED=1
    fi
done

echo
printf '%s\n' "${RESULTS[@]}"
exit "$FAILED"
