#!/usr/bin/env bash
# Sets up deploy/ for `podman-compose up`, making every secret here rather than in the
# repository. Run it from anywhere, once, and again whenever you like: it keeps what's there.
#
#   deploy/setup.sh                                  # a certificate for this machine's name
#   deploy/setup.sh orbit.example.lan 192.168.1.20   # and the names other machines reach it by
#
# It stops, writing nothing, without podman-compose, under rootful podman (the stack is rootless
# only: rootful, the runner would be the host's root with SYS_ADMIN), or unless ~/.gitconfig holds
# your commit identity, which orbit commits as. Then it:
# 1. writes .env from .env.example with your user and group ids and ~/orbit-projects as the folder
#    of projects orbit may serve, readable by you alone, and PODMAN_USERNS=keep-id, so your user
#    is the container's; then makes the projects folder;
# 2. writes grafana.env with a random admin password for Grafana, readable by you alone;
# 3. makes orbit-config/ (chmod 700), and its config.toml from config.example.toml, and the
#    collector's log archive folder, ORBIT_TELEMETRY_ARCHIVE or telemetry-archive/ (chmod 700);
# 4. builds the orbit and orbit-runner images and starts the runner, unless it's up, as orbit's
#    one-off runs need it (podman-compose requires the services orbit depends on); then runs
#    `orbit token ensure` in orbit's image, making the token in
#    orbit-config/token unless there's one: orbit-web mounts it alone, so podman-compose mustn't
#    find it missing when the stack comes up and make a directory there;
# 5. runs `orbit certs init` in it, for this machine's hostname, `orbit` (the name orbit-web
#    joins orbit by inside the stack) and the names given, beside localhost and 127.0.0.1; once
#    the certificates are there, names given reissue the server's with `orbit certs server`,
#    keeping the CA, and with none given, `orbit certs server --keep orbit` reissues a server
#    certificate from before orbit-web, without `orbit` among its names, with every name it has
#    plus `orbit`, and leaves one that names `orbit` as it is;
# 6. runs load-images.sh, which builds the orbit-tools image, localhost/orbit-tools:latest,
#    holding Claude Code and the Kiro CLI, as the orbit image holds neither, and the
#    orbit-bootstrap image, and loads them and orbit's into the runner's own Podman;
# 7. checks with the orbit-tools image's claude, as orbit's user with the claude-login volume,
#    that Claude is logged in, unless .env holds a credential, and says how otherwise.
# See docs/serving/container.md.
set -euo pipefail

cd "$(dirname "$0")"

say() { printf '%s\n' "$@"; }
fail() {
    printf 'setup.sh: %s\n' "$1" >&2
    shift
    printf '  %s\n' "$@" >&2
    exit 1
}

command -v podman-compose >/dev/null \
    || fail "podman-compose isn't installed: install podman and podman-compose 1.3 or later, such as with" \
        "sudo apt install podman podman-compose"

# The stack runs under rootless podman alone. The runner's options (userns_mode: host, SYS_ADMIN,
# an unmasked /proc, --owner-id 0) make its root your user there; rootful, they'd make it the
# host's root, so an escape from an agent's container would be the host's root, and the volumes
# it shares with orbit would be root's, where orbit, as your user, can't make checkouts.
[ "$(podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null)" = true ] \
    || fail "podman isn't rootless: the stack runs under rootless podman alone, as a rootful runner would be the host's root." \
        "Run setup.sh as your own user, not with sudo, with rootless podman; see docs/serving/podman.md."

identity_fix=(
    "git config --file ~/.gitconfig user.name 'Your Name'"
    "git config --file ~/.gitconfig user.email you@example.com"
)
[ -f "$HOME/.gitconfig" ] \
    || fail "~/.gitconfig is missing: orbit commits as the identity in it, mounted read-only. Make it with" \
        "${identity_fix[@]}"
git config --file "$HOME/.gitconfig" user.name >/dev/null \
    && git config --file "$HOME/.gitconfig" user.email >/dev/null \
    || fail "~/.gitconfig lacks your name or email: orbit commits as the identity in it. Set them with" \
        "${identity_fix[@]}"

# Everything written from here is readable by you alone.
umask 077

if [ ! -f .env ]; then
    sed -e "s/^UID=.*/UID=$(id -u)/" -e "s/^GID=.*/GID=$(id -g)/" \
        -e "s|^ORBIT_PROJECTS=.*|ORBIT_PROJECTS=$HOME/orbit-projects|" .env.example > .env
    say "Wrote .env for $(id -un) ($(id -u):$(id -g))."
fi

# The projects folder, which an .env from before it lacks.
if ! grep -q '^ORBIT_PROJECTS=' .env; then
    printf '\n# The folder of projects orbit may serve (setup.sh).\nORBIT_PROJECTS=%s\n' "$HOME/orbit-projects" >> .env
    say "Set ORBIT_PROJECTS=$HOME/orbit-projects in .env, the folder of projects orbit may serve."
fi
projects=$(sed -n 's/^ORBIT_PROJECTS=//p' .env | tail -1)
case $projects in
    /*) mkdir -p "$projects" ;;
    *) fail "ORBIT_PROJECTS in deploy/.env must be an absolute path, as it's mounted at the same path in the container: it's '$projects'." ;;
esac

# Rootless podman maps the container's ids onto ids of your own that aren't you, so the
# repository and orbit-config, yours, would be root's in the container; keep-id makes your user
# the container's, as the image's orbit user is.
if ! grep -q '^PODMAN_USERNS=' .env; then
    printf '\n# Rootless podman: your user is the container'"'"'s (setup.sh).\nPODMAN_USERNS=keep-id\n' >> .env
    say "Set PODMAN_USERNS=keep-id in .env for rootless podman, so orbit owns the repository it serves."
fi

if [ ! -f grafana.env ]; then
    password=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
    printf 'GF_SECURITY_ADMIN_PASSWORD=%s\n' "$password" > grafana.env
    say "Wrote grafana.env with a random admin password for Grafana."
fi

mkdir -p orbit-config
chmod 700 orbit-config

# The collector's archive of every log, readable by you alone: podman-compose would make a missing
# one readable by all. A leading ~ is your home, as podman-compose reads it in the mount.
archive=$(sed -n 's/^ORBIT_TELEMETRY_ARCHIVE=//p' .env | tail -1)
archive=${archive:-telemetry-archive}
archive=${archive/#\~/$HOME}
mkdir -p "$archive"
chmod 700 "$archive"
if [ ! -f orbit-config/config.toml ]; then
    cp config.example.toml orbit-config/config.toml
    say "Wrote orbit-config/config.toml from config.example.toml."
else
    grep -q '^\[telemetry\]' orbit-config/config.toml \
        || say "orbit-config/config.toml has no [telemetry]: copy it from config.example.toml to send orbit's telemetry to the collector."
    grep -q '^\[remotes\.local\]' orbit-config/config.toml \
        || say "orbit-config/config.toml has no [remotes.local]: copy it from config.example.toml for the TUI to join by."
fi

# orbit-web mounts the token by itself: podman-compose would make a missing one as a directory,
# where orbit serve can't write it.
[ ! -d orbit-config/token ] \
    || fail "orbit-config/token is a directory, as podman-compose makes a missing bind source: remove it with" \
        "rmdir deploy/orbit-config/token"

# orbit-web mounts the CA by itself too: podman-compose, run before the certificates were made,
# would make it a directory, which orbit certs init would take for a CA already there.
[ ! -d orbit-config/certs/ca.pem ] \
    || fail "orbit-config/certs/ca.pem is a directory, as podman-compose makes a missing bind source: remove it with" \
        "rmdir deploy/orbit-config/certs/ca.pem"

say "Building the orbit and runner images…"
podman-compose build orbit runner

# The runner, which orbit depends on, so podman-compose lets the one-off runs below start.
project=${COMPOSE_PROJECT_NAME:-${PWD##*/}}
. ./start-runner.sh
start_runner "$project"

# The token orbit serve would make on first start, made now, before the stack first comes up, as
# orbit-web mounts it; --no-deps leaves orbit-web, and so its mount, alone.
podman-compose run --rm --no-deps --entrypoint orbit orbit token ensure

# orbit-web joins orbit as wss://orbit:7433/, so the server's certificate names orbit too.
names=("$(hostname)" orbit "$@")
if [ ! -f orbit-config/certs/server.pem ]; then
    podman-compose run --rm --no-deps --entrypoint orbit orbit certs init "${names[@]}"
elif [ "$#" -gt 0 ]; then
    podman-compose run --rm --no-deps --entrypoint orbit orbit certs server "${names[@]}"
else
    podman-compose run --rm --no-deps --entrypoint orbit orbit certs server --keep orbit \
        || say "orbit-web can't join orbit unless orbit-config/certs/server.pem names orbit;" \
            "reissue it with deploy/setup.sh and the names it should hold."
fi

# The images agents run on, built where they need building and loaded into the runner's Podman.
say "Building the orbit-tools and orbit-bootstrap images and loading them and orbit's into the runner…"
./load-images.sh

# The orbit image holds no claude: it runs from the orbit-tools image, which holds Claude Code and
# the Kiro CLI in /opt/orbit-tools/bin, as orbit's user, in orbit's user namespace, with the
# claude-login volume at the path the orbit service mounts it, so the login is the one agents use.
tools_image=localhost/orbit-tools:latest
user="$(sed -n 's/^UID=//p' .env | tail -1):$(sed -n 's/^GID=//p' .env | tail -1)"
userns=$(sed -n 's/^PODMAN_USERNS=//p' .env | tail -1)
claude_run=(--user "$user" ${userns:+--userns "$userns"} --tmpfs /home/orbit
    -e HOME=/home/orbit -e CLAUDE_CONFIG_DIR=/home/orbit/.claude
    -v "${project}_claude-login:/home/orbit/.claude"
    --entrypoint /opt/orbit-tools/bin/claude "$tools_image")
if ! grep -qE '^(ANTHROPIC_API_KEY|CLAUDE_CODE_OAUTH_TOKEN)=.' .env \
    && ! podman run --rm "${claude_run[@]}" auth status >/dev/null 2>&1; then
    say "" "Claude isn't logged in. Log in once, into the claude-login volume, with the orbit-tools image's claude:" \
        "  podman run --rm -it ${claude_run[*]} auth login" \
        "or put ANTHROPIC_API_KEY, or CLAUDE_CODE_OAUTH_TOKEN from \`claude setup-token\`, in deploy/.env."
fi

say "" "Clone each project orbit is to serve into $projects, such as" \
    "  git clone <url> $projects/<name>" \
    "then, with the stack up, add it: run the TUI on it and pick Add <path> in the Workspaces picker:" \
    "  orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token -C $projects/<name>" \
    "To bring your own orbit's sessions along, run deploy/import-state.sh before adding them."

say "" "Ready. From deploy/:" \
    "  podman-compose up -d          # nginx, orbit serve, its runner and the observability stack" \
    "  ./limit-processes.sh          # then the runner's process limit, which podman-compose doesn't set" \
    "  orbit-tui chat --connect wss://localhost:7433/ --ca orbit-config/certs/ca.pem --token-file orbit-config/token   # the TUI, from an orbit-tui checkout" \
    "nginx publishes orbit (7433), Grafana (3000), OTLP (4318) and the web app (8433) on this" \
    "machine's loopback alone. From another machine, forward them over SSH:" \
    "  ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000 -L 8433:127.0.0.1:8433 <this-machine>" \
    "Grafana is then at http://localhost:3000 (admin, with the password in deploy/grafana.env)," \
    "and the web app at http://localhost:8433/." \
    "" "After each rebuild (podman-compose build), load the images agents run on into the runner again:" \
    "  deploy/load-images.sh"
