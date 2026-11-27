#!/usr/bin/env bash
# Sets up deploy/ for `docker compose up` or `podman-compose up`, making every secret here rather
# than in the repository. Run it from anywhere, once, and again whenever you like: it keeps
# what's there.
#
#   deploy/setup.sh                                  # a certificate for this machine's name
#   deploy/setup.sh orbit.example.lan 192.168.1.20   # and the names other machines reach it by
#
# It runs podman-compose when that's installed, else Docker's compose plugin; ORBIT_COMPOSE names
# another, such as ORBIT_COMPOSE="docker compose". It stops, writing nothing, without one of them
# or unless ~/.gitconfig holds your commit identity, which orbit commits as. Then it:
# 1. writes .env from .env.example with your user and group ids, readable by you alone, and under
#    rootless podman PODMAN_USERNS=keep-id, so your user is the container's;
# 2. writes grafana.env with a random admin password for Grafana, readable by you alone;
# 3. makes orbit-config/ (chmod 700), and its config.toml from config.example.toml;
# 4. builds the orbit image;
# 5. runs `orbit certs init` in it, for this machine's hostname and the names given, beside
#    localhost and 127.0.0.1; once the certificates are there, names given reissue the server's
#    with `orbit certs server`, keeping the CA;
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

if [ -n "${ORBIT_COMPOSE:-}" ]; then
    read -r -a compose <<< "$ORBIT_COMPOSE"
elif command -v podman-compose >/dev/null; then
    compose=(podman-compose)
elif command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
    compose=(docker compose)
else
    fail "found neither podman-compose nor Docker's compose plugin: install one, or name yours in ORBIT_COMPOSE, such as" \
        "ORBIT_COMPOSE='docker compose' deploy/setup.sh"
fi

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
    sed -e "s/^UID=.*/UID=$(id -u)/" -e "s/^GID=.*/GID=$(id -g)/" .env.example > .env
    say "Wrote .env for $(id -un) ($(id -u):$(id -g)): set ORBIT_WORKSPACE there to serve another repository."
fi

# Rootless podman maps the container's ids onto ids of your own that aren't you, so the
# repository and orbit-config, yours, would be root's in the container; keep-id makes your user
# the container's, as the image's orbit user is.
if [ "${compose[0]}" = podman-compose ] \
    && [ "$(podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null)" = true ] \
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
if [ ! -f orbit-config/config.toml ]; then
    cp config.example.toml orbit-config/config.toml
    say "Wrote orbit-config/config.toml from config.example.toml."
else
    grep -q '^\[telemetry\]' orbit-config/config.toml \
        || say "orbit-config/config.toml has no [telemetry]: copy it from config.example.toml to send orbit's telemetry to the collector."
    grep -q '^\[remotes\.local\]' orbit-config/config.toml \
        || say "orbit-config/config.toml has no [remotes.local]: copy it from config.example.toml for the TUI to join by."
fi

say "Building the orbit image with ${compose[*]}…"
"${compose[@]}" build orbit

names=("$(hostname)" "$@")
if [ ! -f orbit-config/certs/server.pem ]; then
    "${compose[@]}" run --rm --no-deps --entrypoint orbit orbit certs init "${names[@]}"
elif [ "$#" -gt 0 ]; then
    "${compose[@]}" run --rm --no-deps --entrypoint orbit orbit certs server "${names[@]}"
fi

if ! grep -qE '^(ANTHROPIC_API_KEY|CLAUDE_CODE_OAUTH_TOKEN)=.' .env \
    && ! "${compose[@]}" run --rm --no-deps --entrypoint claude orbit auth status >/dev/null 2>&1; then
    say "" "Claude isn't logged in. Log in once, into the claude-login volume:" \
        "  ${compose[*]} run --rm --no-deps --entrypoint claude orbit auth login" \
        "or put ANTHROPIC_API_KEY, or CLAUDE_CODE_OAUTH_TOKEN from \`claude setup-token\`, in deploy/.env."
fi

say "" "Ready. From deploy/:" \
    "  ${compose[*]} up -d          # nginx, orbit serve and the observability stack" \
    "  ${compose[*]} exec orbit orbit chat --remote local   # the TUI, inside orbit's container" \
    "nginx publishes orbit (7433), Grafana (3000) and OTLP (4318) on this machine's loopback alone." \
    "From another machine, forward them over SSH:" \
    "  ssh -L 7433:127.0.0.1:7433 -L 3000:127.0.0.1:3000 <this-machine>" \
    "Grafana is then at http://localhost:3000 (admin, with the password in deploy/grafana.env)."
