# Sourced from deploy/ by limit-processes.sh and start-runner.sh, rather than run: the process
# limits podman-compose 1.3.0 passes no form of to `podman run`, set on running containers with
# `podman update --pids-limit`. See docs/serving/container.md.

RUNNER_PIDS_DEFAULT=4096
TEST_PODMAN_PIDS=4096

# The setting $1 as compose finds it: the environment's, else the last $1= line of .env, read
# rather than sourced, without its quotes, else $2.
setting() {
    local line=''
    if [ -n "${!1:-}" ]; then
        printf '%s' "${!1}"
        return
    fi
    if [ -f .env ]; then
        line=$(grep -E "^[[:space:]]*$1=" .env | tail -n 1 || true)
    fi
    line=$(printf '%s' "${line#*=}" | tr -d "\"' \t\r")
    printf '%s' "${line:-$2}"
}

# The ids of the running containers of compose project $1's service $2.
service_containers() {
    podman ps -q --filter "label=io.podman.compose.project=$1" \
        --filter "label=com.docker.compose.service=$2"
}

# Sets the process limit of each running container of compose project $1's service $2 to $3.
limit_service() {
    local id
    for id in $(service_containers "$1" "$2"); do
        podman update --pids-limit "$3" "$id" >/dev/null
        printf 'Limited %s to %s processes.\n' "$2" "$3"
    done
}

# Sets the process limit of compose project $1's runner: ORBIT_RUNNER_PIDS, or 4096.
limit_runner() {
    limit_service "$1" runner "$(setting ORBIT_RUNNER_PIDS "$RUNNER_PIDS_DEFAULT")"
}
