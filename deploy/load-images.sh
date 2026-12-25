#!/usr/bin/env bash
# Loads the images agents run on into the runner's own Podman, which holds no image of the host's:
# localhost/orbit:latest, which each task's gateway runs on; localhost/orbit-tools:latest, the
# tools orbit adds to every habitat; and localhost/orbit-bootstrap:latest, which the planner and
# the habitat builder run on. It builds the last two first, pulling Chainguard's images from the
# registry ORBIT_CHAINGUARD_REGISTRY in .env names, or cgr.dev/chainguard, as compose.yaml builds
# orbit's, and takes orbit's as `podman-compose build orbit` left it. Run it from anywhere, with
# the runner up, after setup.sh and after each rebuild; it then removes from the runner the images
# the loads replaced and orbit's own untagged images over a day old, never one the runner built,
# and from the host orbit's own untagged images over a day old:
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

# The id of the image a tag names in the runner, or nothing when it names none yet.
runner_image_id() {
    podman-compose exec -T runner podman image inspect --format '{{.Id}}' "$1" 2>/dev/null || true
}

images=(localhost/orbit:latest localhost/orbit-tools:latest localhost/orbit-bootstrap:latest)
declare -A previous=()
for image in "${images[@]}"; do
    previous[$image]=$(runner_image_id "$image")
done

for image in "${images[@]}"; do
    printf 'Loading %s into the runner…\n' "$image"
    podman save "$image" | podman-compose exec -T runner podman load
done

# Each load moves a latest tag, leaving the image it named behind in runner-storage; remove those
# first. An old image a container still uses fails its rmi and stays.
for image in "${images[@]}"; do
    old=${previous[$image]}
    if [ -n "$old" ] && [ "$old" != "$(runner_image_id "$image")" ]; then
        podman-compose exec -T runner podman rmi "$old" >/dev/null 2>&1 || true
    fi
done

# Then the older ones earlier runs left behind, by orbit's label. The habitat images and slice bases
# the runner builds are untagged too, but each carries orbit.runner, even one built FROM orbit's
# image, so label!=orbit.runner keeps them all. Like any prune without --all, this takes only
# untagged images, those of the last day stay, and none a container uses is removed.
podman-compose exec -T runner podman image prune --force --filter label=io.orbit.stack=true \
    --filter label!=orbit.runner --filter until=24h >/dev/null \
    || printf '%s\n' "load-images.sh: Couldn't remove orbit's older images from the runner; carrying on." >&2
printf '%s\n' "Loaded orbit's images into the runner."

# Each rebuild leaves the images it replaced on the host too, and those of its build's stages,
# untagged. Only the Containerfile's own, by their label, are removed, and none a container uses;
# those of the last day stay, so the next build still finds its layers.
podman image prune --force --filter label=io.orbit.stack=true --filter until=24h >/dev/null \
    || printf '%s\n' "load-images.sh: Couldn't remove orbit's older images; carrying on." >&2
