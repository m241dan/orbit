import itertools
import posixpath
import re
import signal
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from typing import assert_never

from orbit.agent.domain.containers import (
    ENV_NAME,
    RUNNER_LABEL,
    WORKSPACE_LABEL,
    BindMount,
    BuildSpec,
    ContainerNetwork,
    ContainerSpec,
    Identity,
    Network,
    RunNetwork,
)
from orbit.agent.domain.memory import NO_MEMORY
from orbit.agent.domain.runner_checks import (
    RunnerAccepted,
    RunnerCheck,
    RunnerRefused,
    refuse_first,
)
from orbit.agent.domain.runner_networks import check_run_network, name_run_network
from orbit.agent.domain.stray_processes import ProcessIdentity

_IMAGE_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]*")

_IMAGE_USER = re.compile(r"[A-Za-z0-9._-]+(:[A-Za-z0-9._-]+)?")

_SYSTEM_DIRECTORIES = frozenset({"proc", "sys", "dev"})

RECORD_PID = 'echo $$ > "$0" && exec "$@"'

DELIVER_SIGNAL = (
    "for _ in 1 2 3 4 5 6 7 8 9 10; do"
    ' [ -s "$1" ] && { kill -"$0" "$(cat "$1")"; exit; }; sleep 0.1; done'
)

FORWARDED_SIGNALS = (
    signal.SIGTERM,
    signal.SIGINT,
    signal.SIGHUP,
    signal.SIGQUIT,
    signal.SIGUSR1,
    signal.SIGUSR2,
)

HOME_FILES_LIMIT = 512 * 1024

WRITE_HOME_FILE = 'umask 077 && cd && case "$0" in */*) mkdir -p -- "${0%/*}";; esac && cat > "$0"'

OWN_BIND_PARENTS = (
    "set -e; uid=$0; gid=$1; shift; for target; do stop=${target%/*};"
    ' while [ -n "$stop" ] && [ "$(stat -c %u -- "$stop")" = 0 ]; do stop=${stop%/*}; done;'
    ' [ -n "$stop" ] && [ "$(stat -c %u -- "$stop")" = "$uid" ] || continue; dir=${target%/*};'
    ' while [ "$dir" != "$stop" ]; do chown -h -- "$uid:$gid" "$dir"; dir=${dir%/*}; done; done'
)

_MOUNT_SEPARATORS = (",", ":")


def check_spec(
    spec: ContainerSpec, roots: Sequence[str], real_sources: Mapping[str, str], runner_id: str
) -> RunnerCheck:
    reasons = _find_spec_reasons(spec, roots, real_sources, runner_id)
    return refuse_first(reasons)


def _find_spec_reasons(
    spec: ContainerSpec, roots: Sequence[str], real_sources: Mapping[str, str], runner_id: str
) -> tuple[str, ...]:
    return (
        *_check_names(spec),
        *_check_network(spec.network, runner_id),
        *_check_memory(spec),
        *(reason for bind in spec.binds for reason in _check_bind(bind, roots, real_sources)),
        *_check_home_files(spec.home_files),
    )


@dataclass(frozen=True)
class PodmanForTests:
    socket: str
    scratch: str

    @property
    def socket_directory(self) -> str:
        return posixpath.dirname(self.socket)


def check_test_podman(test_podman: PodmanForTests) -> tuple[str, ...]:
    return tuple(
        reason
        for directory in (test_podman.socket_directory, test_podman.scratch)
        for reason in (*_check_source_shape(directory, directory), *_check_target(directory))
    )


def check_test_access(
    specs: Sequence[ContainerSpec], test_podman: PodmanForTests | None
) -> RunnerCheck:
    reasons = tuple(
        reason
        for spec in specs
        if spec.test_access == "test-podman"
        for reason in _check_test_access(spec, test_podman)
    )
    return refuse_first(reasons)


def _check_test_access(spec: ContainerSpec, test_podman: PodmanForTests | None) -> tuple[str, ...]:
    if spec.kind != "check":
        return (f"only a check's container may reach the test Podman, not a {spec.kind}'s",)
    if test_podman is None:
        return ("the runner has no test Podman (--test-socket and --test-scratch)",)
    return ()


def grant_test_access(spec: ContainerSpec, test_podman: PodmanForTests | None) -> ContainerSpec:
    if spec.test_access == "none" or test_podman is None:
        return spec
    return replace(
        spec,
        binds=(
            *spec.binds,
            *(BindMount(source, source, "writable") for source in list_test_sources(test_podman)),
        ),
        env={**spec.env, **build_test_env(test_podman)},
    )


def list_test_sources(test_podman: PodmanForTests | None) -> dict[str, str]:
    if test_podman is None:
        return {}
    directories = (test_podman.socket_directory, test_podman.scratch)
    return {directory: directory for directory in directories}


def build_test_env(test_podman: PodmanForTests) -> dict[str, str]:
    return {
        "ORBIT_TEST_CONTAINER_HOST": f"unix://{test_podman.socket}",
        "ORBIT_TEST_SCRATCH": test_podman.scratch,
        "ORBIT_PODMAN_TESTS": "1",
        "ORBIT_PODMAN_USERNS_TESTS": "1",
    }


MAX_POD_SPECS = 4


def check_pod(
    specs: Sequence[ContainerSpec],
    labels: Mapping[str, str],
    roots: Sequence[str],
    real_sources: Mapping[str, str],
    runner_id: str,
) -> RunnerCheck:
    reasons = (
        *_check_pod_shape(specs),
        *_check_labels(labels),
        *(
            reason
            for spec in specs
            for reason in (
                *_check_pod_network(spec.network),
                *_find_spec_reasons(spec, roots, real_sources, runner_id),
            )
        ),
    )
    return refuse_first(reasons)


def _check_pod_shape(specs: Sequence[ContainerSpec]) -> tuple[str, ...]:
    return (
        *(("the pod holds no containers",) if not specs else ()),
        *(
            (f"the pod holds {len(specs)} containers, more than {MAX_POD_SPECS}",)
            if len(specs) > MAX_POD_SPECS
            else ()
        ),
        *(
            ("the pod's containers share its user namespace, so they're all mapped or none",)
            if len({spec.identity for spec in specs}) > 1
            else ()
        ),
    )


def _check_pod_network(network: ContainerNetwork) -> tuple[str, ...]:
    match network:
        case "none":
            return ()
        case RunNetwork(workspace_id=workspace_id):
            return (
                "a pod's network is none, so its container can't join the run network of the"
                f" workspace {workspace_id!r}",
            )
        case _:
            assert_never(network)


def check_exec(command: Sequence[str], cwd: str, env: Mapping[str, str]) -> RunnerCheck:
    reasons = (
        *(("the command is empty",) if not command else ()),
        *(
            (f"the working directory {cwd!r} isn't an absolute, normal path",)
            if not _is_normal_absolute(cwd)
            else ()
        ),
        *_check_env_names(env),
    )
    return refuse_first(reasons)


def _check_names(spec: ContainerSpec) -> tuple[str, ...]:
    return (
        *_check_options(spec),
        *_check_env_names(spec.env),
        *_check_labels(spec.labels),
    )


def _check_env_names(env: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(
        f"the environment variable name {name!r} isn't [A-Za-z_][A-Za-z0-9_]*"
        for name in env
        if not ENV_NAME.fullmatch(name)
    )


def _check_options(spec: ContainerSpec) -> tuple[str, ...]:
    return (
        *(("the image is empty",) if not spec.image else ()),
        *(
            (f"the image {spec.image!r} could be read as an option",)
            if _is_option(spec.image)
            else ()
        ),
        *((f"the user {spec.user!r} could be read as an option",) if _is_option(spec.user) else ()),
    )


def _check_labels(labels: Iterable[str]) -> tuple[str, ...]:
    return tuple(reason for name in labels for reason in _check_label(name))


def _check_label(name: str) -> tuple[str, ...]:
    if name == RUNNER_LABEL:
        return (f"the label {RUNNER_LABEL!r} is the runner's own",)
    if not name or "=" in name:
        return (f"the label name {name!r} is empty or holds '='",)
    return ()


def _check_network(network: Network, runner_id: str) -> tuple[str, ...]:
    return check_run_network(network, runner_id) if isinstance(network, RunNetwork) else ()


def _check_memory(spec: ContainerSpec) -> tuple[str, ...]:
    if spec.memory is not None and spec.memory <= NO_MEMORY:
        return (f"the memory limit {spec.memory.megabytes} MB isn't positive",)
    return ()


def _check_home_files(home_files: Mapping[str, str]) -> tuple[str, ...]:
    size = sum(len(text.encode()) for text in home_files.values())
    return (
        *(
            f"the home file {path!r} isn't a relative path to a file without '..'"
            for path in home_files
            if not _is_home_file_path(path)
        ),
        *(
            (f"the home files hold {size} bytes, more than {HOME_FILES_LIMIT}",)
            if size > HOME_FILES_LIMIT
            else ()
        ),
    )


def _is_home_file_path(path: str) -> bool:
    parts = path.split("/")
    return (
        bool(path)
        and not path.startswith("/")
        and "\0" not in path
        and ".." not in parts
        and parts[-1] not in {"", "."}
    )


def _check_bind(
    bind: BindMount, roots: Sequence[str], real_sources: Mapping[str, str]
) -> tuple[str, ...]:
    if not roots:
        return (f"the runner has no roots, so the bind of {bind.source!r} is refused",)
    return (*_check_source(bind.source, roots, real_sources), *_check_target(bind.target))


def _check_source(
    source: str, roots: Sequence[str], real_sources: Mapping[str, str]
) -> tuple[str, ...]:
    real_source = real_sources.get(source)
    if real_source is None:
        return (f"the bind source {source!r} has no known real path",)
    shape = _check_source_shape(source, real_source)
    if shape:
        return shape
    if not any(_is_within(real_source, root) for root in roots):
        return (
            f"the bind source {source!r}, really {real_source!r}, is outside the runner's roots",
        )
    return ()


def _check_source_shape(source: str, real_source: str) -> tuple[str, ...]:
    if not _is_normal_absolute(source):
        return (f"the bind source {source!r} isn't an absolute, normal path",)
    if _has_separator(source):
        return (f"the bind source {source!r} holds ',' or ':'",)
    if _has_separator(real_source):
        return (f"the bind source {source!r}, really {real_source!r}, holds ',' or ':'",)
    return ()


def _check_target(target: str) -> tuple[str, ...]:
    if not _is_normal_absolute(target):
        return (f"the bind target {target!r} isn't an absolute, normal path",)
    if _has_separator(target):
        return (f"the bind target {target!r} holds ',' or ':'",)
    parts = _split_path(target)
    if not parts or parts[0] in _SYSTEM_DIRECTORIES:
        return (f"the bind target {target!r} is '/', '/proc', '/sys', '/dev' or under them",)
    return ()


def _is_within(path: str, root: str) -> bool:
    root_parts = _split_path(root)
    return (
        _is_normal_absolute(path)
        and root.startswith("/")
        and _split_path(path)[: len(root_parts)] == root_parts
    )


def _is_normal_absolute(path: str) -> bool:
    return path.startswith("/") and not {".", ".."} & set(_split_path(path))


def _split_path(path: str) -> tuple[str, ...]:
    return tuple(part for part in path.split("/") if part)


def _has_separator(path: str) -> bool:
    return any(separator in path for separator in _MOUNT_SEPARATORS)


def _is_option(value: str) -> bool:
    return value.startswith("-")


def build_run_arguments(
    spec: ContainerSpec, runner_id: str, real_sources: Mapping[str, str], owner_id: int
) -> tuple[str, ...]:
    return _build_run(
        spec,
        runner_id,
        real_sources,
        _build_identity_arguments(spec, owner_id),
        _build_network_arguments(spec.network, runner_id),
    )


def build_pod_run_arguments(
    spec: ContainerSpec, pod_id: str, runner_id: str, real_sources: Mapping[str, str]
) -> tuple[str, ...]:
    return _build_run(
        spec, runner_id, real_sources, ("--pod", pod_id, "--user", _name_user(spec)), ()
    )


def _build_run(
    spec: ContainerSpec,
    runner_id: str,
    real_sources: Mapping[str, str],
    placement: Sequence[str],
    network: Sequence[str],
) -> tuple[str, ...]:
    return (
        "run",
        "--detach",
        "--init",
        "--label",
        f"{RUNNER_LABEL}={runner_id}",
        *_build_label_arguments(spec.labels),
        *placement,
        *_build_env_arguments(spec.env),
        *(
            argument
            for bind in spec.binds
            for argument in _build_bind_arguments(bind, real_sources[bind.source])
        ),
        *network,
        *_build_memory_arguments(spec),
        "--entrypoint",
        "sleep",
        spec.image,
        "infinity",
    )


def build_pod_create_arguments(
    identity: Identity, labels: Mapping[str, str], runner_id: str, owner_id: int
) -> tuple[str, ...]:
    return (
        "pod",
        "create",
        "--network",
        "none",
        "--label",
        f"{RUNNER_LABEL}={runner_id}",
        *_build_label_arguments(labels),
        *(_build_map_arguments(owner_id) if identity == "mapped" else ()),
    )


MAPPED_ID = 1000

LAST_MAPPED_ID = 65536


@dataclass(frozen=True)
class IdMap:
    container: int
    host: int
    size: int


def build_id_maps(owner_id: int) -> tuple[IdMap, ...]:
    containers = _split_range(0, LAST_MAPPED_ID + 1, MAPPED_ID)
    hosts = _split_range(1, LAST_MAPPED_ID + 1, owner_id)
    return tuple(
        sorted(
            (IdMap(MAPPED_ID, owner_id, 1), *_map_ranges(containers, hosts)),
            key=lambda id_map: id_map.container,
        )
    )


IdRange = tuple[int, int]


def _split_range(start: int, end: int, left_out: int) -> tuple[IdRange, ...]:
    pieces = (
        ((start, left_out), (left_out + 1, end)) if start <= left_out < end else ((start, end),)
    )
    return tuple(piece for piece in pieces if piece[0] < piece[1])


def _map_ranges(containers: tuple[IdRange, ...], hosts: tuple[IdRange, ...]) -> tuple[IdMap, ...]:
    if not containers or not hosts:
        return ()
    container, host = containers[0], hosts[0]
    size = min(container[1] - container[0], host[1] - host[0])
    return (
        IdMap(container[0], host[0], size),
        *_map_ranges(_drop_ids(containers, size), _drop_ids(hosts, size)),
    )


def _drop_ids(ranges: tuple[IdRange, ...], count: int) -> tuple[IdRange, ...]:
    start, end = ranges[0]
    return ((start + count, end), *ranges[1:]) if start + count < end else ranges[1:]


def _build_identity_arguments(spec: ContainerSpec, owner_id: int) -> tuple[str, ...]:
    maps = _build_map_arguments(owner_id) if spec.identity == "mapped" else ()
    return ("--user", _name_user(spec), *maps)


def _name_user(spec: ContainerSpec) -> str:
    match spec.identity:
        case "image":
            return spec.user
        case "mapped":
            return f"{MAPPED_ID}:{MAPPED_ID}"
        case _:
            assert_never(spec.identity)


def _build_map_arguments(owner_id: int) -> tuple[str, ...]:
    maps = tuple(
        f"{id_map.container}:{id_map.host}:{id_map.size}" for id_map in build_id_maps(owner_id)
    )
    return tuple(
        argument
        for option in ("--uidmap", "--gidmap")
        for id_map in maps
        for argument in (option, id_map)
    )


def _build_memory_arguments(spec: ContainerSpec) -> tuple[str, ...]:
    return ("--memory", f"{spec.memory.megabytes}m") if spec.memory is not None else ()


def _build_network_arguments(network: Network, runner_id: str) -> tuple[str, ...]:
    match network:
        case "open":
            return ()
        case "none":
            return ("--network", "none")
        case RunNetwork(workspace_id=workspace_id):
            return ("--network", name_run_network(runner_id, workspace_id))
        case _:
            assert_never(network)


def _build_bind_arguments(bind: BindMount, real_source: str) -> tuple[str, ...]:
    match bind.mode:
        case "read-only":
            return ("--mount", f"type=bind,src={real_source},dst={bind.target},ro")
        case "writable":
            return ("--mount", f"type=bind,src={real_source},dst={bind.target}")
        case "overlay":
            return ("-v", f"{real_source}:{bind.target}:O")
        case _:
            assert_never(bind.mode)


def _build_label_arguments(labels: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(
        argument for name, value in labels.items() for argument in ("--label", f"{name}={value}")
    )


def _build_env_arguments(env: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(
        argument for name, value in env.items() for argument in ("--env", f"{name}={value}")
    )


def build_exec_arguments(
    container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
) -> tuple[str, ...]:
    return (
        "exec",
        "--interactive",
        "--workdir",
        cwd,
        *_build_env_arguments(env),
        container_id,
        *command,
    )


def build_home_file_arguments(container_id: str, path: str) -> tuple[str, ...]:
    return ("exec", "--interactive", container_id, "sh", "-c", WRITE_HOME_FILE, path)


def build_owner_arguments(container_id: str, spec: ContainerSpec) -> tuple[str, ...] | None:
    if spec.identity != "mapped" or not spec.binds:
        return None
    return (
        "exec",
        "--user",
        "0:0",
        container_id,
        "sh",
        "-c",
        OWN_BIND_PARENTS,
        str(MAPPED_ID),
        str(MAPPED_ID),
        *(bind.target for bind in spec.binds),
    )


def build_wrapped_command(pid_file: str, command: Sequence[str]) -> tuple[str, ...]:
    return ("sh", "-c", RECORD_PID, pid_file, *command)


@dataclass(frozen=True)
class SignalSlots:
    before: tuple[str, ...]
    after: tuple[str, ...]


def build_signal_slots(container_id: str, pid_file: str) -> SignalSlots:
    return SignalSlots(("exec", container_id, "sh", "-c", DELIVER_SIGNAL), (pid_file,))


def check_signal(number: int) -> int:
    """Raises ``ValueError`` when ``number`` isn't one of :data:`FORWARDED_SIGNALS`, naming
    those."""
    if number not in FORWARDED_SIGNALS:
        forwarded = ", ".join(str(int(caught)) for caught in sorted(FORWARDED_SIGNALS))
        raise ValueError(f"the signal {number} isn't one the runner forwards ({forwarded})")
    return number


def build_signal_arguments(container_id: str, signal_number: int, pid_file: str) -> tuple[str, ...]:
    slots = build_signal_slots(container_id, pid_file)
    return (*slots.before, str(signal_number), *slots.after)


@dataclass(frozen=True)
class ListAccepted:
    arguments: tuple[str, ...]


ListCheck = ListAccepted | RunnerRefused


def build_list_arguments(labels: Mapping[str, str], runner_id: str) -> ListCheck:
    reasons = _check_labels(labels)
    if reasons:
        return RunnerRefused(reasons[0])
    return ListAccepted(
        (
            "ps",
            "--all",
            "--format",
            "json",
            *_build_label_filters(labels, runner_id),
        )
    )


def build_own_arguments(container_id: str, runner_id: str) -> tuple[str, ...]:
    """Podman's id filter matches any id ``container_id`` begins, so the caller compares ids
    exactly."""
    return (
        "ps",
        "--all",
        "--format",
        "json",
        "--filter",
        f"id={container_id}",
        *_build_label_filters({}, runner_id),
    )


def _build_label_filters(labels: Mapping[str, str], runner_id: str) -> tuple[str, ...]:
    return tuple(
        argument
        for name, value in _add_runner_label(labels, runner_id).items()
        for argument in ("--filter", f"label={name}={value}")
    )


def select_own[T](
    items: Sequence[T],
    labels_of: Callable[[T], Mapping[str, str]],
    labels: Mapping[str, str],
    runner_id: str,
) -> list[T]:
    wanted = _add_runner_label(labels, runner_id).items()
    return [item for item in items if wanted <= labels_of(item).items()]


def _add_runner_label(labels: Mapping[str, str], runner_id: str) -> dict[str, str]:
    return {**labels, RUNNER_LABEL: runner_id}


def word_not_own(container_id: str, runner_id: str) -> str:
    return f"the container {container_id!r} isn't one of runner {runner_id!r}'s containers"


def build_remove_arguments(container_ids: Sequence[str]) -> tuple[str, ...]:
    return ("rm", "--force", *container_ids)


def build_pod_list_arguments(labels: Mapping[str, str], runner_id: str) -> ListCheck:
    reasons = _check_labels(labels)
    if reasons:
        return RunnerRefused(reasons[0])
    return ListAccepted(("pod", "ps", "--format", "json", *_build_label_filters(labels, runner_id)))


def build_own_pod_arguments(pod_id: str, runner_id: str) -> tuple[str, ...]:
    """Podman's id filter matches any id ``pod_id`` begins, so the caller compares ids exactly."""
    return (
        "pod",
        "ps",
        "--format",
        "json",
        "--filter",
        f"id={pod_id}",
        *_build_label_filters({}, runner_id),
    )


def word_not_own_pod(pod_id: str, runner_id: str) -> str:
    return f"the pod {pod_id!r} isn't one of runner {runner_id!r}'s pods"


def build_pod_remove_arguments(pod_ids: Sequence[str]) -> tuple[str, ...]:
    return ("pod", "rm", "--force", *pod_ids)


IMAGE_ID_PREFIX = "sha256:"

IMAGE_IN_USE = 2


@dataclass(frozen=True)
class ListedImage:
    id: str
    labels: Mapping[str, str]
    created: int
    parent: str = ""


class Parents(Enum):
    PRUNED = "pruned"

    KEPT = "kept"


@dataclass(frozen=True)
class RemovableImage:
    image_id: str
    parents: Parents


def build_image_list_arguments(workspace_id: str, runner_id: str) -> ListCheck:
    if not workspace_id:
        return RunnerRefused("the workspace id is empty")
    return ListAccepted(
        (
            "images",
            "--all",
            "--format",
            "json",
            *_build_label_filters({WORKSPACE_LABEL: workspace_id}, runner_id),
        )
    )


def choose_removable_images(
    images: Sequence[ListedImage], workspace_id: str, keep: Iterable[str], runner_id: str
) -> tuple[RemovableImage, ...]:
    """Each image comes before any it was built on, and newest first among those that leaves
    unordered."""
    kept = frozenset(_strip_image_id(image_id) for image_id in keep)
    own = select_own(images, _read_image_labels, {WORKSPACE_LABEL: workspace_id}, runner_id)
    parents = {_strip_image_id(image.id): _strip_image_id(image.parent) for image in own}
    under_kept = frozenset[str]().union(*(_find_ancestors(image_id, parents) for image_id in kept))
    descendants = _count_descendants(parents)
    return tuple(
        RemovableImage(image.id, _choose_parents(image_id, parents, kept))
        for image in sorted(
            own,
            key=lambda image: (descendants[_strip_image_id(image.id)], -image.created),
        )
        if (image_id := _strip_image_id(image.id)) not in kept | under_kept
    )


def _count_descendants(parents: Mapping[str, str]) -> Counter[str]:
    return Counter(
        itertools.chain.from_iterable(_find_ancestors(image_id, parents) for image_id in parents)
    )


def _choose_parents(image_id: str, parents: Mapping[str, str], kept: frozenset[str]) -> Parents:
    return Parents.KEPT if _find_ancestors(image_id, parents) & kept else Parents.PRUNED


def _strip_image_id(image_id: str) -> str:
    return image_id.removeprefix(IMAGE_ID_PREFIX)


def _find_ancestors(image_id: str, parents: Mapping[str, str]) -> frozenset[str]:
    chain = itertools.accumulate(
        range(len(parents)), lambda current, _: parents.get(current, ""), initial=image_id
    )
    return frozenset(itertools.takewhile(bool, itertools.islice(chain, 1, None)))


def _read_image_labels(image: ListedImage) -> Mapping[str, str]:
    return image.labels


def build_image_remove_arguments(image: RemovableImage) -> tuple[str, ...]:
    match image.parents:
        case Parents.PRUNED:
            return ("rmi", image.image_id)
        case Parents.KEPT:
            return ("rmi", "--no-prune", image.image_id)
        case _:
            assert_never(image.parents)


IMAGE_NOT_KNOWN = 1

IMAGE_NOT_KNOWN_MESSAGE = "image not known"


class ImageRemoval(Enum):
    REMOVED = "removed"

    IN_USE = "in use"

    FAILED = "failed"


def read_image_removal(status: int, errors: str) -> ImageRemoval:
    if status == 0:
        return ImageRemoval.REMOVED
    if status == IMAGE_IN_USE:
        return ImageRemoval.IN_USE
    if status == IMAGE_NOT_KNOWN and IMAGE_NOT_KNOWN_MESSAGE in errors:
        return ImageRemoval.REMOVED
    return ImageRemoval.FAILED


LIST_PROCESSES = (
    'for stat in /proc/[0-9]*/stat; do [ "$stat" = "/proc/$$/stat" ] ||'
    ' { read -r line < "$stat" && printf "%s\\n" "$line"; } 2>/dev/null; done; :'
)

STAT_START_FIELD = 22 - 3

MAX_PID = 2**22

MAX_START_TICKS = 2**63 - 1


def build_processes_arguments(container_id: str) -> tuple[str, ...]:
    return ("exec", container_id, "sh", "-c", LIST_PROCESSES)


@dataclass(frozen=True)
class StatsUnreadable:
    reason: str


def parse_process_stats(output: str) -> frozenset[ProcessIdentity] | StatsUnreadable:
    identities = [_parse_stat(line) for line in output.splitlines()]
    if None not in identities:
        return frozenset(identity for identity in identities if identity is not None)
    number = identities.index(None) + 1
    return StatsUnreadable(f"line {number} of the process listing isn't a stat line")


def _parse_stat(line: str) -> ProcessIdentity | None:
    head, closing, tail = line.rpartition(")")
    pid_text = head.partition(" (")[0]
    fields = tail.split()
    if not closing or len(fields) <= STAT_START_FIELD:
        return None
    pid = _parse_bounded(pid_text, 1, MAX_PID)
    start_ticks = _parse_bounded(fields[STAT_START_FIELD], 0, MAX_START_TICKS)
    if pid is None or start_ticks is None:
        return None
    return ProcessIdentity(pid, start_ticks)


def _parse_bounded(text: str, lowest: int, highest: int) -> int | None:
    if not (text.isascii() and text.isdecimal()) or len(text) > len(str(highest)):
        return None
    number = int(text)
    return number if lowest <= number <= highest else None


TOOLS_DIRECTORY = "/opt/orbit-tools/bin"

SLICE_USER_SCRIPT = (
    "set -e;"
    " entry() { if command -v getent >/dev/null 2>&1; then getent passwd 1000;"
    " else grep '^[^:]*:[^:]*:1000:' /etc/passwd; fi; };"
    " if ! entry >/dev/null; then"
    " useradd --create-home --uid 1000 --user-group orbit-agent 2>/dev/null"
    " || useradd --create-home --uid 1000 --gid 1000 orbit-agent 2>/dev/null"
    " || adduser -D -u 1000 orbit-agent 2>/dev/null"
    " || echo 'orbit-agent:x:1000:1000::/home/orbit-agent:/bin/sh' >> /etc/passwd;"
    " fi;"
    " home=$(entry | head -n 1 | cut -d: -f6);"
    ' mkdir -p "${home:-/home/orbit-agent}";'
    ' chown 1000:1000 "${home:-/home/orbit-agent}"'
)


FAILURE_LINES = 20

BUILD_ATTEMPTS = 3

PODMAN_ERROR_STATUS = 125

PODMAN_ERROR_PREFIX = "Error:"

STORE_RACE_MARKERS = ("layer not known",)


def check_image_build(
    spec: BuildSpec,
    roots: Sequence[str],
    real_context: str,
    real_dockerfile: str,
    runner_id: str,
) -> RunnerCheck:
    reasons = (
        *_check_context(spec.context, roots, real_context),
        *_check_dockerfile(spec.dockerfile, real_context, real_dockerfile),
        *_check_build_target(spec.target),
        *_check_labels(spec.labels),
        *_check_network(spec.network, runner_id),
        *_check_build_arg_names(spec.build_args),
    )
    return refuse_first(reasons)


def _check_build_arg_names(build_args: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(
        f"the build argument name {name!r} isn't [A-Za-z_][A-Za-z0-9_]*"
        for name in build_args
        if not ENV_NAME.fullmatch(name)
    )


def check_slice(habitat_image: str, tools_image: str, labels: Mapping[str, str]) -> RunnerCheck:
    reasons = (
        *_check_image_reference("habitat", habitat_image),
        *_check_image_reference("tools", tools_image),
        *_check_labels(labels),
    )
    return refuse_first(reasons)


def _check_context(context: str, roots: Sequence[str], real_context: str) -> tuple[str, ...]:
    if not roots:
        return (f"the runner has no roots, so the build context {context!r} is refused",)
    if not _is_normal_absolute(context):
        return (f"the build context {context!r} isn't an absolute, normal path",)
    if not any(_is_within(real_context, root) for root in roots):
        return (
            f"the build context {context!r}, really {real_context!r}, is outside the runner's"
            " roots",
        )
    return ()


def _check_dockerfile(dockerfile: str, real_context: str, real_dockerfile: str) -> tuple[str, ...]:
    if not dockerfile or dockerfile.startswith("/") or ".." in _split_path(dockerfile):
        return (f"the Dockerfile {dockerfile!r} isn't a relative path without '..'",)
    if not _is_within(real_dockerfile, real_context) or real_dockerfile == real_context:
        return (
            f"the Dockerfile {dockerfile!r}, really {real_dockerfile!r}, is outside the build"
            " context",
        )
    return ()


def _check_build_target(target: str | None) -> tuple[str, ...]:
    if target is not None and (not target or _is_option(target)):
        return (f"the target {target!r} is empty or could be read as an option",)
    return ()


def _check_image_reference(role: str, image: str) -> tuple[str, ...]:
    if _is_option(image):
        return (f"the {role} image {image!r} could be read as an option",)
    if not _IMAGE_REFERENCE.fullmatch(image):
        return (f"the {role} image {image!r} isn't an image reference",)
    return ()


def build_build_arguments(
    spec: BuildSpec,
    runner_id: str,
    real_context: str,
    real_dockerfile: str,
    image_id_file: str,
) -> tuple[str, ...]:
    return (
        "build",
        "--file",
        real_dockerfile,
        *(("--target", spec.target) if spec.target is not None else ()),
        "--label",
        f"{RUNNER_LABEL}={runner_id}",
        *_build_label_arguments(spec.labels),
        *_build_network_arguments(spec.network, runner_id),
        *(
            argument
            for name, value in spec.build_args.items()
            for argument in ("--build-arg", f"{name}={value}")
        ),
        "--iidfile",
        image_id_file,
        real_context,
    )


def build_user_arguments(image: str) -> tuple[str, ...]:
    return ("image", "inspect", "--format", "{{.Config.User}}", image)


def check_image_user(image: str, user: str) -> RunnerCheck:
    if not user or _IMAGE_USER.fullmatch(user):
        return RunnerAccepted()
    return RunnerRefused(
        f"the image {image!r} has the user {user!r}, more than a name or id and a group"
    )


def word_build_failure(command: str, status: int, output: bytes, errors: bytes) -> str:
    lines = (errors or output).decode(errors="replace").strip().splitlines()
    return f"podman {command} exited with {status}: " + "\n".join(lines[-FAILURE_LINES:])


def can_retry_build(status: int, errors: bytes) -> bool:
    lines = errors.decode(errors="replace").splitlines()
    return status == PODMAN_ERROR_STATUS and any(
        marker in line
        for line in lines
        if line.startswith(PODMAN_ERROR_PREFIX)
        for marker in STORE_RACE_MARKERS
    )


def word_build_retry(attempt: int) -> str:
    return (
        "orbit: an image was removed while podman build read its layers; "
        f"building again, attempt {attempt} of {BUILD_ATTEMPTS}\n"
    )


def build_slice_dockerfile(habitat_image: str, tools_image: str, user: str) -> str:
    as_root = (("USER root",), (f"USER {user}",)) if user else ((), ())
    lines = (
        f"FROM {habitat_image}",
        f"COPY --from={tools_image} {TOOLS_DIRECTORY}/ {TOOLS_DIRECTORY}/",
        f"ENV PATH={TOOLS_DIRECTORY}:$PATH",
        *as_root[0],
        f"RUN {SLICE_USER_SCRIPT}",
        *as_root[1],
    )
    return "".join(f"{line}\n" for line in lines)
