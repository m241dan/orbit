#!/usr/bin/env bash
# Backs the stack up into a new folder named by the time, readable by you alone: orbit's database,
# with `orbit db backup` in a one-off container of the orbit image, so it's safe while orbit runs;
# each of the stack's other volumes as a tar file, with `podman volume export`, the stores that
# are running stopped while they're written, so their files are whole, and started again after,
# however it ends; and orbit's config directory, .env and grafana.env. It starts the runner first,
# unless it's up, as podman-compose requires it for the one-off run. Run it from anywhere, after
# setup.sh, by hand or on a timer:
#
#   deploy/backup.sh                    # into ~/orbit-backups/<time>
#   deploy/backup.sh /path/to/backups   # into /path/to/backups/<time>
#
# Once the stores are started again, each volume tar identical byte for byte to the same tar in the
# newest earlier backup folder holding one is stored as a hard link to that copy, so it takes no
# extra space; when the link can't be made, the full copy is kept. A linked tar is shared by every
# backup holding it, so never edit one in place: copy it first. Removing any one backup folder is
# safe, as the others keep their names for it.
#
# Once a backup has fully succeeded, it removes all but the newest KEEP_BACKUPS backup folders
# there, 7 by default, or none with KEEP_BACKUPS=0; only folders named by its own time format are
# ever removed, and never through a symlink.
#
# The collector's log archive is plain files already, outside the volumes: copy it as you like.
# Restore orbit's database with `deploy/import-state.sh <the backup's folder>`, and a volume with
# `podman volume import deploy_<volume> <volume>.tar` with the stack down. See "Backing up the
# stack" in docs/serving/container.md.
set -euo pipefail

fail() {
    printf 'backup.sh: %s\n' "$1" >&2
    exit 1
}

# The folders directly under the backups folder named by the time, oldest first, as the glob sorts
# them, into dated. A symlink is never one of them.
find_dated() {
    local folder
    dated=()
    for folder in "$backups"/*; do
        if [[ ${folder##*/} =~ ^[0-9]{8}T[0-9]{6}$ ]] && [ -d "$folder" ] && [ ! -L "$folder" ]; then
            dated+=("$folder")
        fi
    done
}

# The newest dated folder named before this backup that holds the volume's tar as a regular file,
# not a symlink, into earlier, or nothing.
find_earlier() {
    local volume=$1 at folder
    earlier=""
    for ((at = ${#dated[@]} - 1; at >= 0; at--)); do
        folder=${dated[at]}
        if [[ ${folder##*/} < ${backup##*/} ]] && [ -f "$folder/$volume.tar" ] \
            && [ ! -L "$folder/$volume.tar" ]; then
            earlier=$folder
            return
        fi
    done
}

# The volume's tar in this backup, replaced by a hard link to the earlier backup's when the two are
# identical, through a temporary name, so the full copy stays until the link has worked.
share_tar() {
    local volume=$1 sharing="$backup/.$1.tar.sharing"
    find_earlier "$volume"
    if [ -z "$earlier" ] || ! cmp -s -- "$earlier/$volume.tar" "$backup/$volume.tar"; then
        return
    fi
    rm -f -- "$sharing"
    if ln -- "$earlier/$volume.tar" "$sharing" 2>/dev/null \
        && mv -f -- "$sharing" "$backup/$volume.tar" 2>/dev/null; then
        printf '%s\n' "Shared $volume.tar with the earlier backup $earlier, as it hasn't changed."
    else
        rm -f -- "$sharing"
        printf '%s\n' "Kept $volume.tar in full, as it couldn't be linked to the earlier backup $earlier."
    fi
}

command -v podman-compose >/dev/null || fail "podman-compose isn't installed: see deploy/setup.sh."

keep=${KEEP_BACKUPS:-7}
[[ $keep =~ ^[0-9]+$ ]] || fail "KEEP_BACKUPS must be a count of backups, or 0 to keep them all."
keep=$((10#$keep))  # So 08 counts eight rather than failing as octal.

# Each volume of the stack but orbit-state, whose database is backed up on its own, and the
# services that write to them while they run. orbit-homes holds agents' homes, and the logins in
# them. The checkouts, mirrors and contracts orbit shares with the runner, and the runner's own
# storage, are left out: orbit rebuilds them from the projects, and load-images.sh the images.
VOLUMES=(claude-login kiro-login kiro-home orbit-homes grafana-data loki-data tempo-data prometheus-data)
STORES=(grafana loki tempo prometheus)

backups=${1:-$HOME/orbit-backups}
mkdir -p "$backups"
backups=$(cd "$backups" && pwd)
cd "$(dirname "$0")"
project=${COMPOSE_PROJECT_NAME:-${PWD##*/}}
backup="$backups/$(date +%Y%m%dT%H%M%S)"
mkdir -m 700 "$backup"
# Every file it writes is yours alone too, as the logins, keys and store in them are secret.
umask 077

# The runner, which orbit depends on, so podman-compose lets the one-off run below start.
. ./start-runner.sh
start_runner "$project"

# orbit's database, written by orbit's user, which is yours, into the backup folder.
podman-compose run --rm --no-deps -v "$backup:/backup" --entrypoint orbit orbit \
    db backup /backup/orbit.db

running=()
for store in "${STORES[@]}"; do
    if [ -n "$(podman ps -q --filter "label=io.podman.compose.project=$project" \
        --filter "label=com.docker.compose.service=$store")" ]; then
        running+=("$store")
    fi
done
if [ "${#running[@]}" -gt 0 ]; then
    podman-compose stop "${running[@]}"
    trap 'podman-compose start "${running[@]}"' EXIT
fi

# Written through the shell rather than with --output, so the files are yours even where podman
# runs as root.
for volume in "${VOLUMES[@]}"; do
    if podman volume exists "${project}_$volume"; then
        podman volume export "${project}_$volume" > "$backup/$volume.tar"
    else
        printf 'Skipped %s, which the stack never made.\n' "${project}_$volume"
    fi
done

config=(orbit-config .env)
if [ -f grafana.env ]; then
    config+=(grafana.env)
fi
tar -cf "$backup/config.tar" "${config[@]}"

# The exports are done, so the stores start again now rather than through the trap, before the
# tars are compared.
trap - EXIT
if [ "${#running[@]}" -gt 0 ]; then
    podman-compose start "${running[@]}"
fi

find_dated
for volume in "${VOLUMES[@]}"; do
    if [ -f "$backup/$volume.tar" ]; then
        share_tar "$volume"
    fi
done

printf '%s\n' "Backed the stack up to $backup."

# Only now the backup is whole: the dated folders, this one among them, less the newest $keep.
if [ "$keep" -gt 0 ]; then
    find_dated
    for ((at = 0; at < ${#dated[@]} - keep; at++)); do
        rm -rf -- "${dated[at]}"
        printf '%s\n' "Removed the older backup ${dated[at]}."
    done
fi
