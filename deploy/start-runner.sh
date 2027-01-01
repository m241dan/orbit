# Sourced from deploy/ by setup.sh, backup.sh and import-state.sh, rather than run: start_runner
# starts the runner, which orbit depends on, so podman-compose 1.3 lets their one-off runs of orbit
# start, as it requires the services orbit depends on even with --no-deps.

. ./process-limits.sh

# Starts the runner of the compose project named $1, only when it isn't up: podman-compose 1.3's
# `up` of one service takes down a stack whose compose file has changed since it started. Then
# sets the process limit of the runner it started, which podman-compose 1.3.0 doesn't.
start_runner() {
    if [ -z "$(service_containers "$1" runner)" ]; then
        podman-compose up -d runner
        limit_runner "$1"
    fi
}
