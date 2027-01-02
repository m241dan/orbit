import itertools
import posixpath
import re
import signal
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from enum import Enum
from typing import assert_never

from orbit.agent.domain.cgroup_cpu import CPU_STAT
from orbit.agent.domain.cgroup_memory import MEMORY_EVENTS, MEMORY_SAMPLE_FILES, SECTION_MARK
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
from orbit.agent.domain.runner_networks import find_run_network_reasons, name_run_network
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.wording import ELLIPSIS, keep_head

_IMAGE_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]*")

_IMAGE_USER = re.compile(r"[A-Za-z0-9._-]+(:[A-Za-z0-9._-]+)?")

_SYSTEM_DIRECTORIES = frozenset({"proc", "sys", "dev"})

_TMP_MOUNT_OPTIONS = "/tmp:rw,exec,nosuid,nodev,mode=1777"

_SWAP_RATIO = 2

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

MAX_HOME_FILES_BYTES = 512 * 1024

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
    return refuse_first(_find_spec_reasons(spec, roots, real_sources, runner_id))


def _find_spec_reasons(
    spec: ContainerSpec, roots: Sequence[str], real_sources: Mapping[str, str], runner_id: str
) -> Iterator[str]:
    yield from _find_name_reasons(spec)
    yield from _find_network_reasons(spec.network, runner_id)
    yield from _find_memory_reasons(spec)
    yield from _find_tmp_reasons(spec)
    for bind in spec.binds:
        yield from _find_bind_reasons(bind, roots, real_sources)
    yield from _find_home_file_reasons(spec.home_files)


@dataclass(frozen=True)
class PodmanForTests:
    socket: str
    scratch: str

    @property
    def socket_directory(self) -> str:
        return posixpath.dirname(self.socket)


def find_test_podman_reasons(test_podman: PodmanForTests) -> Iterator[str]:
    for directory in (test_podman.socket_directory, test_podman.scratch):
        yield from _find_source_shape_reasons(directory, directory)
        yield from _find_target_reasons(directory)


def check_test_access(
    specs: Sequence[ContainerSpec], test_podman: PodmanForTests | None
) -> RunnerCheck:
    return refuse_first(
        reason
        for spec in specs
        if spec.test_access == "test-podman"
        for reason in _find_test_access_reasons(spec, test_podman)
    )


def _find_test_access_reasons(
    spec: ContainerSpec, test_podman: PodmanForTests | None
) -> Iterator[str]:
    if spec.kind != "check":
        yield f"only a check's container may reach the test Podman, not a {spec.kind}'s"
    elif test_podman is None:
        yield "the runner has no test Podman (--test-socket and --test-scratch)"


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
    return refuse_first(_find_pod_reasons(specs, labels, roots, real_sources, runner_id))


def build_pod_start(specs: Sequence[ContainerSpec], labels: Mapping[str, str]) -> PodStart:
    """``specs`` are a pod ``check_pod`` accepted, so they hold one identity between them."""
    return PodStart(labels, specs[0].identity)


def _find_pod_reasons(
    specs: Sequence[ContainerSpec],
    labels: Mapping[str, str],
    roots: Sequence[str],
    real_sources: Mapping[str, str],
    runner_id: str,
) -> Iterator[str]:
    yield from _find_pod_shape_reasons(specs)
    yield from _find_label_reasons(labels)
    for spec in specs:
        yield from _find_pod_network_reasons(spec.network)
        yield from _find_spec_reasons(spec, roots, real_sources, runner_id)


def _find_pod_shape_reasons(specs: Sequence[ContainerSpec]) -> Iterator[str]:
    if not specs:
        yield "the pod holds no containers"
    if len(specs) > MAX_POD_SPECS:
        yield f"the pod holds {len(specs)} containers, more than {MAX_POD_SPECS}"
    if len({spec.identity for spec in specs}) > 1:
        yield "the pod's containers share its user namespace, so they're all mapped or none"


def _find_pod_network_reasons(network: ContainerNetwork) -> Iterator[str]:
    match network:
        case "none":
            pass
        case RunNetwork(workspace_id=workspace_id):
            yield (
                "a pod's network is none, so its container can't join the run network of the"
                f" workspace {workspace_id!r}"
            )
        case _:
            assert_never(network)


def check_exec(command: Sequence[str], cwd: str, env: Mapping[str, str]) -> RunnerCheck:
    return refuse_first(_find_exec_reasons(command, cwd, env))


def _find_exec_reasons(command: Sequence[str], cwd: str, env: Mapping[str, str]) -> Iterator[str]:
    if not command:
        yield "the command is empty"
    if not _is_normal_absolute(cwd):
        yield f"the working directory {cwd!r} isn't an absolute, normal path"
    yield from _find_env_name_reasons(env)


def _find_name_reasons(spec: ContainerSpec) -> Iterator[str]:
    yield from _find_option_reasons(spec)
    yield from _find_env_name_reasons(spec.env)
    yield from _find_label_reasons(spec.labels)


def _find_env_name_reasons(env: Mapping[str, str]) -> Iterator[str]:
    for name in env:
        if not ENV_NAME.fullmatch(name):
            yield f"the environment variable name {name!r} isn't [A-Za-z_][A-Za-z0-9_]*"


def _find_option_reasons(spec: ContainerSpec) -> Iterator[str]:
    if not spec.image:
        yield "the image is empty"
    if _is_option(spec.image):
        yield f"the image {spec.image!r} could be read as an option"
    if _is_option(spec.user):
        yield f"the user {spec.user!r} could be read as an option"


def _find_label_reasons(labels: Iterable[str]) -> Iterator[str]:
    for name in labels:
        yield from _find_label_name_reasons(name)


def _find_label_name_reasons(name: str) -> Iterator[str]:
    if name == RUNNER_LABEL:
        yield f"the label {RUNNER_LABEL!r} is the runner's own"
    elif not name or "=" in name:
        yield f"the label name {name!r} is empty or holds '='"


def _find_network_reasons(network: Network, runner_id: str) -> Iterator[str]:
    if isinstance(network, RunNetwork):
        yield from find_run_network_reasons(network, runner_id)


def _find_memory_reasons(spec: ContainerSpec) -> Iterator[str]:
    if spec.memory is not None and spec.memory <= NO_MEMORY:
        yield f"the memory limit {spec.memory.megabytes} MB isn't positive"


def _find_tmp_reasons(spec: ContainerSpec) -> Iterator[str]:
    if spec.tmp_size is None:
        return
    if spec.kind != "check":
        yield f"only a check's container may have an in-memory /tmp, not a {spec.kind}'s"
    if spec.tmp_size <= NO_MEMORY:
        yield f"the in-memory /tmp of {spec.tmp_size.megabytes} MB isn't positive"
    if spec.memory is not None and spec.tmp_size >= spec.memory:
        yield (
            f"the in-memory /tmp of {spec.tmp_size.megabytes} MB isn't below"
            f" the memory limit of {spec.memory.megabytes} MB"
        )


def _find_home_file_reasons(home_files: Mapping[str, str]) -> Iterator[str]:
    for path in home_files:
        if not _is_home_file_path(path):
            yield f"the home file {path!r} isn't a relative path to a file without '..'"
    size = sum(len(text.encode()) for text in home_files.values())
    if size > MAX_HOME_FILES_BYTES:
        yield f"the home files hold {size} bytes, more than {MAX_HOME_FILES_BYTES}"


def _is_home_file_path(path: str) -> bool:
    parts = path.split("/")
    return (
        bool(path)
        and not path.startswith("/")
        and "\0" not in path
        and ".." not in parts
        and parts[-1] not in {"", "."}
    )


def _find_bind_reasons(
    bind: BindMount, roots: Sequence[str], real_sources: Mapping[str, str]
) -> Iterator[str]:
    if not roots:
        yield f"the runner has no roots, so the bind of {bind.source!r} is refused"
    else:
        yield from _find_source_reasons(bind.source, roots, real_sources)
        yield from _find_target_reasons(bind.target)


def _find_source_reasons(
    source: str, roots: Sequence[str], real_sources: Mapping[str, str]
) -> Iterator[str]:
    real_source = real_sources.get(source)
    if real_source is None:
        yield f"the bind source {source!r} has no known real path"
    elif shape := tuple(_find_source_shape_reasons(source, real_source)):
        yield from shape
    elif not any(_is_within(real_source, root) for root in roots):
        yield f"the bind source {source!r}, really {real_source!r}, is outside the runner's roots"


def _find_source_shape_reasons(source: str, real_source: str) -> Iterator[str]:
    if not _is_normal_absolute(source):
        yield f"the bind source {source!r} isn't an absolute, normal path"
    elif _has_separator(source):
        yield f"the bind source {source!r} holds ',' or ':'"
    elif _has_separator(real_source):
        yield f"the bind source {source!r}, really {real_source!r}, holds ',' or ':'"


def _find_target_reasons(target: str) -> Iterator[str]:
    parts = _split_path(target)
    if not _is_normal_absolute(target):
        yield f"the bind target {target!r} isn't an absolute, normal path"
    elif _has_separator(target):
        yield f"the bind target {target!r} holds ',' or ':'"
    elif not parts or parts[0] in _SYSTEM_DIRECTORIES:
        yield f"the bind target {target!r} is '/', '/proc', '/sys', '/dev' or under them"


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


@dataclass(frozen=True)
class ContainerStart:
    spec: ContainerSpec
    real_sources: Mapping[str, str]


@dataclass(frozen=True)
class PodMemberStart:
    spec: ContainerSpec
    real_sources: Mapping[str, str]
    pod_id: str


@dataclass(frozen=True)
class PodStart:
    labels: Mapping[str, str]
    identity: Identity


StartKind = ContainerStart | PodMemberStart | PodStart


@dataclass(frozen=True)
class StartPlace:
    runner_id: str
    owner_id: int


def build_start_arguments(kind: StartKind, place: StartPlace) -> tuple[str, ...]:
    match kind:
        case ContainerStart(spec=spec, real_sources=real_sources):
            return _build_run(
                spec,
                place,
                real_sources,
                ("--user", _name_user(spec), *_build_maps_for(spec.identity, place)),
                _build_network_arguments(spec.network, place.runner_id),
            )
        case PodMemberStart(spec=spec, real_sources=real_sources, pod_id=pod_id):
            return _build_run(
                spec, place, real_sources, ("--pod", pod_id, "--user", _name_user(spec)), ()
            )
        case PodStart(labels=labels, identity=identity):
            return (
                "pod",
                "create",
                "--network",
                "none",
                *_build_all_label_arguments(labels, place),
                *_build_maps_for(identity, place),
            )
        case _:
            assert_never(kind)


def _build_run(
    spec: ContainerSpec,
    place: StartPlace,
    real_sources: Mapping[str, str],
    identity: Sequence[str],
    network: Sequence[str],
) -> tuple[str, ...]:
    return (
        "run",
        "--detach",
        "--init",
        *_build_all_label_arguments(spec.labels, place),
        *identity,
        *_build_env_arguments(spec.env),
        *(
            argument
            for bind in spec.binds
            for argument in _build_bind_arguments(bind, real_sources[bind.source])
        ),
        *network,
        *_build_memory_arguments(spec),
        *_build_tmp_arguments(spec),
        "--entrypoint",
        "sleep",
        spec.image,
        "infinity",
    )


def _build_all_label_arguments(labels: Mapping[str, str], place: StartPlace) -> tuple[str, ...]:
    return ("--label", f"{RUNNER_LABEL}={place.runner_id}", *_build_label_arguments(labels))


def _build_maps_for(identity: Identity, place: StartPlace) -> tuple[str, ...]:
    return _build_map_arguments(place.owner_id) if identity == "mapped" else ()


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
    if spec.memory is None:
        return ()
    megabytes = spec.memory.megabytes
    return ("--memory", f"{megabytes}m", "--memory-swap", f"{megabytes * _SWAP_RATIO}m")


def _build_tmp_arguments(spec: ContainerSpec) -> tuple[str, ...]:
    return (
        ("--tmpfs", f"{_TMP_MOUNT_OPTIONS},size={spec.tmp_size.megabytes}m")
        if spec.tmp_size is not None
        else ()
    )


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


class OwnedKind(Enum):
    CONTAINER = "container"

    POD = "pod"


def _build_ps(kind: OwnedKind) -> tuple[str, ...]:
    match kind:
        case OwnedKind.CONTAINER:
            return ("ps", "--all", "--format", "json")
        case OwnedKind.POD:
            return ("pod", "ps", "--format", "json")
        case _:
            assert_never(kind)


def _name_prefix(kind: OwnedKind) -> tuple[str, ...]:
    return ("pod",) if kind is OwnedKind.POD else ()


def build_list_arguments(kind: OwnedKind, labels: Mapping[str, str], runner_id: str) -> ListCheck:
    check = refuse_first(_find_label_reasons(labels))
    if isinstance(check, RunnerRefused):
        return check
    return ListAccepted((*_build_ps(kind), *_build_label_filters(labels, runner_id)))


def build_own_arguments(kind: OwnedKind, owned_id: str, runner_id: str) -> tuple[str, ...]:
    """Podman's id filter matches any id ``owned_id`` begins, so the caller compares ids
    exactly."""
    return (
        *_build_ps(kind),
        "--filter",
        f"id={owned_id}",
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


def word_not_own(kind: OwnedKind, owned_id: str, runner_id: str) -> str:
    return f"the {kind.value} {owned_id!r} isn't one of runner {runner_id!r}'s {kind.value}s"


def build_remove_arguments(kind: OwnedKind, owned_ids: Sequence[str]) -> tuple[str, ...]:
    """The arguments after the Podman program that force-remove ``owned_ids`` with the anonymous
    volumes of their containers, never a named volume: ``podman rm`` needs ``--volumes`` for that,
    and ``podman pod rm`` does it unasked."""
    return (*_name_prefix(kind), "rm", *_build_remove_options(kind), *owned_ids)


def _build_remove_options(kind: OwnedKind) -> tuple[str, ...]:
    match kind:
        case OwnedKind.CONTAINER:
            return ("--force", "--volumes")
        case OwnedKind.POD:
            return ("--force",)
        case _:
            assert_never(kind)


IMAGE_ID_PREFIX = "sha256:"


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


IMAGE_NOT_KNOWN_MESSAGE = "image not known"


MAX_COMMAND_LINE_BYTES = 1024

MAX_COMMAND_CHARACTERS = MAX_COMMAND_LINE_BYTES

LIST_PROCESSES = (
    'for stat in /proc/[0-9]*/stat; do [ "$stat" = "/proc/$$/stat" ] ||'
    ' { read -r line < "$stat" && pid="${stat#/proc/}"'
    ' && printf "%s\\n%s\\n" "${pid%/stat}" "$line"'
    f' && {{ command -p head -c {MAX_COMMAND_LINE_BYTES} < "${{stat%stat}}cmdline"'
    ' | command -p tr "\\000\\n" "  " || :; } && printf "\\n"; }'
    " 2>/dev/null; done; :"
)

LISTING_SHELL = "/bin/sh"

READ_MEMORY_EVENTS = f'while IFS= read -r line; do printf "%s\\n" "$line"; done < {MEMORY_EVENTS}'

READ_CPU_STAT = f'while IFS= read -r line; do printf "%s\\n" "$line"; done < {CPU_STAT}'

READ_MEMORY_SAMPLE = (
    f"for file in {' '.join(MEMORY_SAMPLE_FILES)}; do printf '{SECTION_MARK}%s\\n' \"$file\";"
    ' while IFS= read -r line; do printf "%s\\n" "$line"; done 2>/dev/null < "$file"; done; :'
)

RECORD_LINES = 3

STAT_START_TIME_FIELD_NUMBER = 22

FIRST_STAT_FIELD_NUMBER = 1

STAT_FIELDS_THROUGH_NAME = 2

STAT_START_INDEX = STAT_START_TIME_FIELD_NUMBER - FIRST_STAT_FIELD_NUMBER - STAT_FIELDS_THROUGH_NAME

STAT_PARENT_FIELD_NUMBER = 4

STAT_PARENT_INDEX = STAT_PARENT_FIELD_NUMBER - FIRST_STAT_FIELD_NUMBER - STAT_FIELDS_THROUGH_NAME

MAX_QUOTED_STAT_FIELD_CHARACTERS = 24

MAX_PID = 2**22

MAX_START_TICKS = 2**63 - 1


def build_processes_arguments(container_id: str) -> tuple[str, ...]:
    return ("exec", container_id, LISTING_SHELL, "-c", LIST_PROCESSES)


def build_memory_events_arguments(container_id: str) -> tuple[str, ...]:
    return ("exec", container_id, LISTING_SHELL, "-c", READ_MEMORY_EVENTS)


def build_memory_sample_arguments(container_id: str) -> tuple[str, ...]:
    return ("exec", container_id, LISTING_SHELL, "-c", READ_MEMORY_SAMPLE)


def build_cpu_stat_arguments(container_id: str) -> tuple[str, ...]:
    return ("exec", container_id, LISTING_SHELL, "-c", READ_CPU_STAT)


@dataclass(frozen=True)
class StatsUnreadable:
    reason: str


def parse_process_stats(output: str) -> frozenset[ProcessIdentity] | StatsUnreadable:
    lines = _split_listing(output)
    if len(lines) % RECORD_LINES:
        return StatsUnreadable(
            f"the process listing's {len(lines)} lines aren't whole records"
            f" of {RECORD_LINES} lines each"
        )
    return _collect_records(
        [
            _parse_record(lines[start : start + RECORD_LINES], start + 1)
            for start in range(0, len(lines), RECORD_LINES)
        ]
    )


def _collect_records(
    records: Sequence[ProcessIdentity | StatsUnreadable],
) -> frozenset[ProcessIdentity] | StatsUnreadable:
    unreadable = [record for record in records if isinstance(record, StatsUnreadable)]
    return (
        unreadable[0]
        if unreadable
        else _check_distinct_pids(
            [record for record in records if isinstance(record, ProcessIdentity)]
        )
    )


def _check_distinct_pids(
    identities: Sequence[ProcessIdentity],
) -> frozenset[ProcessIdentity] | StatsUnreadable:
    repeated = _find_repeated_pid(identities)
    return (
        frozenset(identities)
        if repeated is None
        else StatsUnreadable(f"the process listing names process {repeated} more than once")
    )


def _find_repeated_pid(identities: Sequence[ProcessIdentity]) -> int | None:
    counts = Counter(identity.pid for identity in identities)
    return next((pid for pid, count in counts.items() if count > 1), None)


def _parse_record(record: Sequence[str], number: int) -> ProcessIdentity | StatsUnreadable:
    tag, stat, command_line = record
    pid = _parse_bounded(tag, 1, MAX_PID)
    if pid is None:
        return StatsUnreadable(f"line {number} of the process listing isn't a process id")
    identity = _parse_stat(stat, command_line)
    if isinstance(identity, StatsUnreadable):
        return _word_unreadable_stat(number + 1, pid, identity.reason)
    if identity.pid != pid:
        return _word_unreadable_stat(number + 1, pid, f"it names process {identity.pid}")
    return identity


def _word_unreadable_stat(number: int, pid: int, reason: str) -> StatsUnreadable:
    return StatsUnreadable(
        f"line {number} of the process listing isn't the stat line of process {pid}: {reason}"
    )


def _split_listing(output: str) -> list[str]:
    return output.removesuffix("\n").split("\n") if output else []


def _parse_stat(line: str, command_line: str) -> ProcessIdentity | StatsUnreadable:
    head, closing, tail = line.rpartition(")")
    if not closing:
        return StatsUnreadable("it has no ')' closing its name")
    pid_text, _, name = head.partition(" (")
    fields = tail.split()
    if len(fields) <= STAT_START_INDEX:
        return StatsUnreadable(
            f"it has {len(fields)} fields after its name,"
            f" too few to reach its start time, field {STAT_START_TIME_FIELD_NUMBER}"
        )
    numbers = _parse_stat_numbers(pid_text, fields)
    if isinstance(numbers, StatsUnreadable):
        return numbers
    pid, start_ticks, parent_pid = numbers
    command = command_line.rstrip(" ") or name
    return ProcessIdentity(pid, start_ticks, command[:MAX_COMMAND_CHARACTERS], parent_pid)


def _parse_stat_numbers(
    pid_text: str, fields: Sequence[str]
) -> tuple[int, int, int] | StatsUnreadable:
    numbers = [
        _parse_stat_number("process id", pid_text, 1, MAX_PID),
        _parse_stat_number("start time", fields[STAT_START_INDEX], 0, MAX_START_TICKS),
        _parse_stat_number("parent process id", fields[STAT_PARENT_INDEX], 0, MAX_PID),
    ]
    unreadable = [each for each in numbers if isinstance(each, StatsUnreadable)]
    if unreadable:
        return unreadable[0]
    pid, start_ticks, parent_pid = [each for each in numbers if isinstance(each, int)]
    return pid, start_ticks, parent_pid


def _parse_stat_number(
    field_name: str, text: str, lowest: int, highest: int
) -> int | StatsUnreadable:
    number = _parse_bounded(text, lowest, highest)
    if number is None:
        quoted = keep_head(text, MAX_QUOTED_STAT_FIELD_CHARACTERS, ELLIPSIS)
        return StatsUnreadable(
            f"its {field_name} {quoted!r} isn't a whole number from {lowest} to {highest}"
        )
    return number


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

BUILD_RETRY_WAIT = timedelta(seconds=2)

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
    return refuse_first(
        itertools.chain(
            _find_context_reasons(spec.context, roots, real_context),
            _find_dockerfile_reasons(spec.dockerfile, real_context, real_dockerfile),
            _find_build_target_reasons(spec.target),
            _find_label_reasons(spec.labels),
            _find_network_reasons(spec.network, runner_id),
            _find_build_arg_name_reasons(spec.build_args),
        )
    )


def _find_build_arg_name_reasons(build_args: Mapping[str, str]) -> Iterator[str]:
    for name in build_args:
        if not ENV_NAME.fullmatch(name):
            yield f"the build argument name {name!r} isn't [A-Za-z_][A-Za-z0-9_]*"


def check_slice(habitat_image: str, tools_image: str, labels: Mapping[str, str]) -> RunnerCheck:
    return refuse_first(
        itertools.chain(
            _find_image_reference_reasons("habitat", habitat_image),
            _find_image_reference_reasons("tools", tools_image),
            _find_label_reasons(labels),
        )
    )


def _find_context_reasons(context: str, roots: Sequence[str], real_context: str) -> Iterator[str]:
    if not roots:
        yield f"the runner has no roots, so the build context {context!r} is refused"
    elif not _is_normal_absolute(context):
        yield f"the build context {context!r} isn't an absolute, normal path"
    elif not any(_is_within(real_context, root) for root in roots):
        yield (
            f"the build context {context!r}, really {real_context!r}, is outside the runner's roots"
        )


def _find_dockerfile_reasons(
    dockerfile: str, real_context: str, real_dockerfile: str
) -> Iterator[str]:
    if not dockerfile or dockerfile.startswith("/") or ".." in _split_path(dockerfile):
        yield f"the Dockerfile {dockerfile!r} isn't a relative path without '..'"
    elif not _is_within(real_dockerfile, real_context) or real_dockerfile == real_context:
        yield (
            f"the Dockerfile {dockerfile!r}, really {real_dockerfile!r}, is outside the build"
            " context"
        )


def _find_build_target_reasons(target: str | None) -> Iterator[str]:
    if target is not None and (not target or _is_option(target)):
        yield f"the target {target!r} is empty or could be read as an option"


def _find_image_reference_reasons(role: str, image: str) -> Iterator[str]:
    if _is_option(image):
        yield f"the {role} image {image!r} could be read as an option"
    elif not _IMAGE_REFERENCE.fullmatch(image):
        yield f"the {role} image {image!r} isn't an image reference"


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


def find_build_retry_wait(failed_attempt: int) -> timedelta:
    return BUILD_RETRY_WAIT * failed_attempt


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
