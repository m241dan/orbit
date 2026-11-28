#!/usr/bin/env bash
# Builds orbit's image (deploy/Containerfile) with podman on each base image and checks that it
# works there: `orbit --help` succeeds, claude, kiro-cli and uv each run, the base's or orbit's,
# the base's own python3, if it has one, isn't orbit's private Python under /opt/orbit, and on a
# base without git `orbit serve --add /workspace` on a repository exits with status 2 and the hint
# to install git. It prints a PASS or FAIL line per
# base and exits non-zero if any base failed. Run it by hand from the repository root; it needs
# podman, and is not part of orbit's checks.
#
#   deploy/smoke.sh                     # the default base, Ubuntu 24.04 and a devcontainer image
#   deploy/smoke.sh default my-dev:latest
#   KEEP=1 deploy/smoke.sh              # keep the orbit-smoke:* images it builds
#
# "default" builds with no BASE_IMAGE, on the Containerfile's own toolchain stage. Name other bases
# in full, with their registry, as podman resolves a short name only through its aliases.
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
    if smoke "$image" "$base"; then
        RESULTS+=("PASS $base")
    else
        RESULTS+=("FAIL $base")
        FAILED=1
    fi
done

echo
printf '%s\n' "${RESULTS[@]}"
exit "$FAILED"
