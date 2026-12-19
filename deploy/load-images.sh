#!/usr/bin/env bash
# Loads the images agents run on into the runner's own Podman, which holds no image of the host's:
# localhost/orbit:latest, which each task's gateway runs on; localhost/orbit-tools:latest, the
# tools orbit adds to every habitat; and localhost/orbit-bootstrap:latest, which the planner and
# the habitat builder run on. It builds the last two first, pulling Chainguard's images from the
# registry ORBIT_CHAINGUARD_REGISTRY in .env names, or cgr.dev/chainguard, as compose.yaml builds
# orbit's, and takes orbit's as `podman-compose build orbit` left it. Run it from anywhere, with
# the runner up, after setup.sh and after each rebuild; it then prunes the images the loads left
# dangling in the runner:
#
#   deploy/load-images.sh
#
# See "Loading images into the runner" in docs/serving/container.md.
set -euo pipefail

fail() {
    printf 'load-images.sh: %s\n' "$1" >&2
    shift
    printf '  %s\n' "$@" >&2
    exit 1
}

command -v podman-compose >/dev/null || fail "podman-compose isn't installed: see deploy/setup.sh."

cd "$(dirname "$0")"

# Asked through the runner itself, as each load is.
podman-compose exec -T runner podman version >/dev/null 2>&1 \
    || fail "the runner isn't up, so there's no Podman to load the images into: start the stack with" \
        "podman-compose up -d"

podman image exists localhost/orbit:latest \
    || fail "there's no localhost/orbit:latest to load: build it with" "podman-compose build orbit"

# The registry the Wolfi stages pull Chainguard's images from, as compose.yaml passes it to orbit's.
registry=""
if [ -f .env ]; then
    registry=$(sed -n 's/^ORBIT_CHAINGUARD_REGISTRY=//p' .env | tail -1)
fi
registry_arg="CHAINGUARD_REGISTRY=${registry:-cgr.dev/chainguard}"

podman build --target orbit-tools -t localhost/orbit-tools:latest --build-arg "$registry_arg" \
    -f Containerfile ..
podman build --target bootstrap -t localhost/orbit-bootstrap:latest --build-arg "$registry_arg" \
    -f Containerfile ..

for image in localhost/orbit:latest localhost/orbit-tools:latest localhost/orbit-bootstrap:latest; do
    printf 'Loading %s into the runner…\n' "$image"
    podman save "$image" | podman-compose exec -T runner podman load
done
# Each load moves the latest tags, leaving the images they named dangling in runner-storage; prune
# only those, so images that containers or kept habitats use stay.
podman-compose exec -T runner podman image prune -f
printf '%s\n' "Loaded orbit's images into the runner."
