#!/usr/bin/env bash
# Sets up deploy/ for `podman-compose up`, making every secret here rather than in the
# repository. Run it from anywhere, once, and again whenever you like: it keeps what's there.
#
#   deploy/setup.sh                                  # a certificate for this machine's name
#   deploy/setup.sh orbit.example.lan 192.168.1.20   # and the names other machines reach it by
#
# It stops, writing nothing, without podman-compose, or unless ~/.gitconfig holds your commit
# identity, which orbit commits as. Then it:
# 1. writes .env from .env.example with your user and group ids and ~/orbit-projects as the folder
#    of projects orbit may serve, readable by you alone, and under rootless podman
#    PODMAN_USERNS=keep-id, so your user is the container's; then makes the projects folder;
# 2. writes grafana.env with a random admin password for Grafana, readable by you alone;
# 3. makes orbit-config/ (chmod 700), and its config.toml from config.example.toml, and the
#    collector's log archive folder, ORBIT_TELEMETRY_ARCHIVE or telemetry-archive/ (chmod 700);
# 4. builds the orbit image;
# 5. runs `orbit certs init` in it, for this machine's hostname, `orbit` (the name orbit-web
#    joins orbit by inside the stack) and the names given, beside localhost and 127.0.0.1; once
#    the certificates are there, names given reissue the server's with `orbit certs server`,
#    keeping the CA, and with none given, a server certificate from before orbit-web, without
#    `orbit` among its names, is reissued with every name it has plus `orbit`, read with orbit's
#    Python in the image so this machine needs no openssl;
# 6. checks that Claude is logged in, unless .env holds a credential, and says how otherwise.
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
if [ "$(podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null)" = true ] \
    && ! grep -q '^PODMAN_USERNS=' .env; then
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

say "Building the orbit image…"
podman-compose build orbit

# The names the server certificate in orbit-config/certs holds, one per line, read in the image.
server_names() {
    podman-compose run --rm --no-deps --entrypoint /opt/orbit/.venv/bin/python orbit -I -c \
        'import ssl, sys; [print("name=" + value) for _, value in ssl._ssl._test_decode_cert(sys.argv[1]).get("subjectAltName", ())]' \
        /home/orbit/.config/orbit/certs/server.pem 2>/dev/null \
        | tr -d '\r' | sed -n 's/^name=//p'
}

# orbit-web joins orbit as wss://orbit:7433/, so the server's certificate names orbit too.
names=("$(hostname)" orbit "$@")
if [ ! -f orbit-config/certs/server.pem ]; then
    podman-compose run --rm --no-deps --entrypoint orbit orbit certs init "${names[@]}"
elif [ "$#" -gt 0 ]; then
    podman-compose run --rm --no-deps --entrypoint orbit orbit certs server "${names[@]}"
else
    held=()
    while IFS= read -r name; do held+=("$name"); done < <(server_names || true)
    if [ "${#held[@]}" -eq 0 ]; then
        say "Couldn't read the names in orbit-config/certs/server.pem: unless it names orbit, orbit-web" \
            "can't join orbit; reissue it with deploy/setup.sh and the names it should hold."
    elif ! grep -qx orbit <<<"$(printf '%s\n' "${held[@]}")"; then
        say "orbit-config/certs/server.pem doesn't name orbit, which orbit-web joins orbit by:" \
            "reissuing it for ${held[*]} and orbit, keeping the CA."
        podman-compose run --rm --no-deps --entrypoint orbit orbit certs server "${held[@]}" orbit
    fi
fi

if ! grep -qE '^(ANTHROPIC_API_KEY|CLAUDE_CODE_OAUTH_TOKEN)=.' .env \
    && ! podman-compose run --rm --no-deps --entrypoint claude orbit auth status >/dev/null 2>&1; then
    say "" "Claude isn't logged in. Log in once, into the claude-login volume:" \
        "  podman-compose run --rm --no-deps --entrypoint claude orbit auth login" \
        "or put ANTHROPIC_API_KEY, or CLAUDE_CODE_OAUTH_TOKEN from \`claude setup-token\`, in deploy/.env."
fi

say "" "Clone each project orbit is to serve into $projects, such as" \
    "  git clone <url> $projects/<name>" \
    "then, with the stack up, add it: run the TUI on it and pick Add <path> in the Workspaces picker:" \
    "  podman-compose exec orbit orbit chat --remote local -C $projects/<name>" \
    "To bring your own orbit's sessions along, run deploy/import-state.sh before adding them."

say "" "Ready. From deploy/:" \
    "  podman-compose up -d          # nginx, orbit serve and the observability stack" \
    "  podman-compose exec orbit orbit chat --remote local   # the TUI, inside orbit's container" \
    "nginx publishes orbit (7433), Grafana (3000), OTLP (4318) and the web app (8433) on this" \
    "machine's loopback alone. From another machine, forward them over SSH:" \
    "  ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000 -L 8433:127.0.0.1:8433 <this-machine>" \
    "Grafana is then at http://localhost:3000 (admin, with the password in deploy/grafana.env)," \
    "and the web app at http://localhost:8433/."
