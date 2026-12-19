"""The runner's rules: which container specs, pods and image builds it accepts, which
containers, pods and images are its own and which images it removes, the Podman arguments it
builds, so no argument comes from anywhere but the request, how it reads the processes in a
container, and the Dockerfile that adds the agent slice to a habitat image."""

import itertools
import math
import posixpath
import re
import signal
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from typing import assert_never

from orbit.agent.domain.containers import (
    RUNNER_LABEL,
    WORKSPACE_LABEL,
    BindMount,
    BuildSpec,
    ContainerSpec,
    Identity,
    Network,
    RunNetwork,
)
from orbit.agent.domain.memory import NO_MEMORY
from orbit.agent.domain.runner_networks import check_run_network, name_run_network
from orbit.agent.domain.stray_processes import ProcessIdentity

_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
"""What an environment variable's name may be."""

_IMAGE_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:@-]*")
"""What an image reference the slice's Dockerfile names may be: one word, so it can't add a
line or an option to the Dockerfile."""

_IMAGE_USER = re.compile(r"[A-Za-z0-9._-]+(:[A-Za-z0-9._-]+)?")
"""What an image's default user may be for the slice's Dockerfile to restore it: a name or id,
and a group, so it can't add a line to the Dockerfile."""

_SYSTEM_DIRECTORIES = frozenset({"proc", "sys", "dev"})
"""The top-level directories no bind may be mounted at or under."""

RECORD_PID = 'echo $$ > "$0" && exec "$@"'
"""The ``sh`` script every command runs under, given the pid file as ``$0`` and the command as
its arguments: it records its pid, then becomes the command."""

DELIVER_SIGNAL = (
    "for _ in 1 2 3 4 5 6 7 8 9 10; do"
    ' [ -s "$1" ] && { kill -"$0" "$(cat "$1")"; exit; }; sleep 0.1; done'
)
"""The ``sh`` script that delivers the signal numbered ``$0`` to the command whose pid
:data:`RECORD_PID` recorded in the file ``$1``, waiting a second at most for that file to appear,
as a command just started may not have written it yet; it kills with the shell's builtin
``kill``, as slim images such as debian's ship no ``kill`` program."""

FORWARDED_SIGNALS = (
    signal.SIGTERM,
    signal.SIGINT,
    signal.SIGHUP,
    signal.SIGQUIT,
    signal.SIGUSR1,
    signal.SIGUSR2,
)
"""The signals the relay catches and delivers to the command; any other would act on the relay
itself, stopping or killing it while the command runs on, so a request for one is refused."""

HOME_FILES_LIMIT = 512 * 1024
"""The most bytes, encoded as UTF-8, a spec's home files may hold together: far below the most
a request's line may hold, so a refusal names them rather than the line."""

WRITE_HOME_FILE = 'umask 077 && cd && case "$0" in */*) mkdir -p -- "${0%/*}";; esac && cat > "$0"'
"""The ``sh`` script that writes its stdin to the file ``$0``, relative to the home of the
container's user, making the directories it lies in, owner-only, as a home file may hold a
token."""

OWN_BIND_PARENTS = (
    "set -e; uid=$0; gid=$1; shift; for target; do stop=${target%/*};"
    ' while [ -n "$stop" ] && [ "$(stat -c %u -- "$stop")" = 0 ]; do stop=${stop%/*}; done;'
    ' [ -n "$stop" ] && [ "$(stat -c %u -- "$stop")" = "$uid" ] || continue; dir=${target%/*};'
    ' while [ "$dir" != "$stop" ]; do chown -h -- "$uid:$gid" "$dir"; dir=${dir%/*}; done; done'
)
"""The ``sh`` script, run as the container's root, that gives the user with uid ``$0`` and gid
``$1`` the directories the OCI runtime made, owned by root, to mount each bind target after
them: walking up from each target's parent, the directories owned by root below the first that
isn't, when that one is the user's, such as its home; never the targets themselves, the root
directory, or a directory under none of the user's, and a symlink itself, not what it names."""

_MOUNT_SEPARATORS = (",", ":")
"""The characters that separate the fields of ``--mount`` and ``-v``, so a path holding one
could add a field of its own."""


@dataclass(frozen=True)
class SpecAccepted:
    """The runner may start a container from the spec."""


@dataclass(frozen=True)
class SpecRefused:
    """The runner won't start a container from the spec, for ``reason``."""

    reason: str


SpecCheck = SpecAccepted | SpecRefused
"""Whether the runner accepts a container spec."""


def check_spec(
    spec: ContainerSpec, roots: Sequence[str], real_sources: Mapping[str, str], runner_id: str
) -> SpecCheck:
    """Whether runner ``runner_id``, with the resolved root directories ``roots``, accepts
    ``spec``, each bind's source an absolute, normal path resolved to its real path in
    ``real_sources``, which is what :func:`build_run_arguments` mounts; refused, the reason
    names the first offender."""
    reasons = _find_spec_reasons(spec, roots, real_sources, runner_id)
    return SpecRefused(reasons[0]) if reasons else SpecAccepted()


def _find_spec_reasons(
    spec: ContainerSpec, roots: Sequence[str], real_sources: Mapping[str, str], runner_id: str
) -> tuple[str, ...]:
    """Why :func:`check_spec` refuses ``spec``, in order; none when it accepts it."""
    return (
        *_check_names(spec),
        *_check_network(spec.network, runner_id),
        *_check_limits(spec),
        *(reason for bind in spec.binds for reason in _check_bind(bind, roots, real_sources)),
        *_check_home_files(spec.home_files),
    )


@dataclass(frozen=True)
class PodmanForTests:
    """The runner's test Podman, for checks that need a real one: its API ``socket`` and the
    ``scratch`` directory its tests share with it, each a real, absolute path."""

    socket: str
    scratch: str

    @property
    def socket_directory(self) -> str:
        """The directory holding the socket, which a check's container mounts."""
        return posixpath.dirname(self.socket)


def check_test_podman(test_podman: PodmanForTests) -> tuple[str, ...]:
    """Why ``test_podman``'s socket and scratch can't be mounted into a check's container at
    their own paths, if they can't: each directory as a bind's source and target is checked."""
    return tuple(
        reason
        for directory in (test_podman.socket_directory, test_podman.scratch)
        for reason in (*_check_source_shape(directory, directory), *_check_target(directory))
    )


def check_test_access(
    specs: Sequence[ContainerSpec], test_podman: PodmanForTests | None
) -> SpecCheck:
    """Whether the runner, with ``test_podman`` (none without one), gives each of ``specs`` the
    test Podman it asks for: only a check's container may ask, and only of a runner that has
    one; refused, the reason names the first offender."""
    reasons = tuple(
        reason
        for spec in specs
        if spec.test_access == "test-podman"
        for reason in _check_test_access(spec, test_podman)
    )
    return SpecRefused(reasons[0]) if reasons else SpecAccepted()


def _check_test_access(spec: ContainerSpec, test_podman: PodmanForTests | None) -> tuple[str, ...]:
    """Why ``spec``, asking for the test Podman, is refused it, if it is."""
    if spec.kind != "check":
        return (f"only a check's container may reach the test Podman, not a {spec.kind}'s",)
    if test_podman is None:
        return ("the runner has no test Podman (--test-socket and --test-scratch)",)
    return ()


def grant_test_access(spec: ContainerSpec, test_podman: PodmanForTests | None) -> ContainerSpec:
    """``spec`` with the test Podman it asks for, accepted by :func:`check_test_access`: the
    socket's directory and the scratch mounted writable at their own paths, and the variables
    pointing the tests at them; ``spec`` itself when it asks for none."""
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
    """The directories of ``test_podman`` a check's container mounts, each its own real path;
    none without one."""
    if test_podman is None:
        return {}
    directories = (test_podman.socket_directory, test_podman.scratch)
    return {directory: directory for directory in directories}


def build_test_env(test_podman: PodmanForTests) -> dict[str, str]:
    """The variables pointing a check's tests at ``test_podman``, and turning on those that
    need a real Podman, user-namespaced containers included."""
    return {
        "ORBIT_TEST_CONTAINER_HOST": f"unix://{test_podman.socket}",
        "ORBIT_TEST_SCRATCH": test_podman.scratch,
        "ORBIT_PODMAN_TESTS": "1",
        "ORBIT_PODMAN_USERNS_TESTS": "1",
    }


MAX_POD_SPECS = 4
"""The most containers one pod may hold."""


def check_pod(
    specs: Sequence[ContainerSpec],
    labels: Mapping[str, str],
    roots: Sequence[str],
    real_sources: Mapping[str, str],
    runner_id: str,
) -> SpecCheck:
    """Whether runner ``runner_id``, with the resolved root directories ``roots``, accepts a pod
    labelled ``labels`` of the containers ``specs``: one to :data:`MAX_POD_SPECS` of them, each
    asking for no network, as the pod has none, all mapped or none, as they share the pod's user
    namespace, and each accepted as :func:`check_spec` accepts it with ``real_sources``;
    refused, the reason names the first offender."""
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
    return SpecRefused(reasons[0]) if reasons else SpecAccepted()


def _check_pod_shape(specs: Sequence[ContainerSpec]) -> tuple[str, ...]:
    """Why a pod of ``specs`` is refused for how many there are or whom they run as, if it
    is."""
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


def _check_pod_network(network: Network) -> tuple[str, ...]:
    """Why a container of a pod asking for ``network`` is refused, if it is: a pod's network is
    none, and its containers can join no other."""
    match network:
        case "none":
            return ()
        case "open":
            joined = "Podman's default network"
        case RunNetwork(workspace_id=workspace_id):
            joined = f"the run network of the workspace {workspace_id!r}"
        case _:
            assert_never(network)
    return (f"a pod's network is none, so its container can't join {joined}",)


@dataclass(frozen=True)
class ExecAccepted:
    """The runner may run the requested command."""


@dataclass(frozen=True)
class ExecRefused:
    """The runner won't run the requested command, for ``reason``."""

    reason: str


ExecCheck = ExecAccepted | ExecRefused
"""Whether the runner accepts an ``exec`` request."""


def check_exec(command: Sequence[str], cwd: str, env: Mapping[str, str]) -> ExecCheck:
    """Whether the runner accepts running ``command`` in ``cwd`` with the variables ``env``,
    which :func:`build_exec_arguments` then builds; refused, the reason names the first
    offender."""
    reasons = (
        *(("the command is empty",) if not command else ()),
        *(
            (f"the working directory {cwd!r} isn't an absolute, normal path",)
            if not _is_normal_absolute(cwd)
            else ()
        ),
        *_check_env_names(env),
    )
    return ExecRefused(reasons[0]) if reasons else ExecAccepted()


def _check_names(spec: ContainerSpec) -> tuple[str, ...]:
    """Why ``spec``'s image, user, variable names or labels are refused, if they are."""
    return (
        *_check_options(spec),
        *_check_env_names(spec.env),
        *_check_labels(spec.labels),
    )


def _check_env_names(env: Mapping[str, str]) -> tuple[str, ...]:
    """Why the names of ``env``'s variables are refused, if they are."""
    return tuple(
        f"the environment variable name {name!r} isn't [A-Za-z_][A-Za-z0-9_]*"
        for name in env
        if not _ENV_NAME.fullmatch(name)
    )


def _check_options(spec: ContainerSpec) -> tuple[str, ...]:
    """Why ``spec``'s image or user, each one argument to Podman, is refused, if it is."""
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
    """Why the request's label names ``labels`` are refused, in their order, if they are."""
    return tuple(reason for name in labels for reason in _check_label(name))


def _check_label(name: str) -> tuple[str, ...]:
    """Why a request's label ``name`` is refused, if it is."""
    if name == RUNNER_LABEL:
        return (f"the label {RUNNER_LABEL!r} is the runner's own",)
    if not name or "=" in name:
        return (f"the label name {name!r} is empty or holds '='",)
    return ()


def _check_network(network: Network, runner_id: str) -> tuple[str, ...]:
    """Why the network ``network`` is refused for runner ``runner_id``, if it is: a run network
    whose runner's or workspace's id names no network."""
    return check_run_network(network, runner_id) if isinstance(network, RunNetwork) else ()


def _check_limits(spec: ContainerSpec) -> tuple[str, ...]:
    """Why ``spec``'s memory or CPU limit is refused, if it is."""
    return (
        *(
            (f"the memory limit {spec.memory.megabytes} MB isn't positive",)
            if spec.memory is not None and spec.memory <= NO_MEMORY
            else ()
        ),
        *(
            (f"the CPU limit {spec.cpus} isn't a positive number",)
            if spec.cpus is not None and not (math.isfinite(spec.cpus) and spec.cpus > 0)
            else ()
        ),
    )


def _check_home_files(home_files: Mapping[str, str]) -> tuple[str, ...]:
    """Why ``home_files`` are refused, if they are: a path that isn't relative to the home or
    could leave it, or more than :data:`HOME_FILES_LIMIT` bytes together."""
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
    """Whether ``path`` names a file under a home: relative, with no ``..`` component or NUL,
    and not ending in a directory."""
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
    """Why ``bind`` is refused, given the runner's ``roots`` and the sources' real paths."""
    if not roots:
        return (f"the runner has no roots, so the bind of {bind.source!r} is refused",)
    return (*_check_source(bind.source, roots, real_sources), *_check_target(bind.target))


def _check_source(
    source: str, roots: Sequence[str], real_sources: Mapping[str, str]
) -> tuple[str, ...]:
    """Why the bind source ``source`` is refused, if it is."""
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
    """Why the bind source ``source``, really ``real_source``, can't be handed to Podman as a
    path, if it can't."""
    if not _is_normal_absolute(source):
        return (f"the bind source {source!r} isn't an absolute, normal path",)
    if _has_separator(source):
        return (f"the bind source {source!r} holds ',' or ':'",)
    if _has_separator(real_source):
        return (f"the bind source {source!r}, really {real_source!r}, holds ',' or ':'",)
    return ()


def _check_target(target: str) -> tuple[str, ...]:
    """Why the bind target ``target`` is refused, if it is."""
    if not _is_normal_absolute(target):
        return (f"the bind target {target!r} isn't an absolute, normal path",)
    if _has_separator(target):
        return (f"the bind target {target!r} holds ',' or ':'",)
    parts = _split_path(target)
    if not parts or parts[0] in _SYSTEM_DIRECTORIES:
        return (f"the bind target {target!r} is '/', '/proc', '/sys', '/dev' or under them",)
    return ()


def _is_within(path: str, root: str) -> bool:
    """Whether the absolute ``path`` is ``root`` or inside it, comparing whole components."""
    root_parts = _split_path(root)
    return (
        _is_normal_absolute(path)
        and root.startswith("/")
        and _split_path(path)[: len(root_parts)] == root_parts
    )


def _is_normal_absolute(path: str) -> bool:
    """Whether ``path`` is absolute, with no ``.`` or ``..`` component."""
    return path.startswith("/") and not {".", ".."} & set(_split_path(path))


def _split_path(path: str) -> tuple[str, ...]:
    """The non-empty components of ``path``."""
    return tuple(part for part in path.split("/") if part)


def _has_separator(path: str) -> bool:
    """Whether ``path`` holds a character that separates mount fields."""
    return any(separator in path for separator in _MOUNT_SEPARATORS)


def _is_option(value: str) -> bool:
    """Whether ``value`` could be read as an option."""
    return value.startswith("-")


def build_run_arguments(
    spec: ContainerSpec, runner_id: str, real_sources: Mapping[str, str], owner_id: int
) -> tuple[str, ...]:
    """The arguments after the Podman program that start a container from ``spec``, accepted
    by :func:`check_spec` with ``real_sources``, idling under ``sleep infinity`` and labelled as
    runner ``runner_id``'s; each bind is mounted from the real path in ``real_sources`` that was
    checked, so Podman resolves no path of its own, and a mapped spec runs as the mapped user,
    mapped to ``owner_id``, the id owning the runner's roots."""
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
    """The arguments after the Podman program that start a container from ``spec``, accepted
    by :func:`check_pod` with ``real_sources``, in the pod ``pod_id``, as
    :func:`build_run_arguments` starts one but for its network and a mapped spec's maps, which
    are the pod's."""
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
    """The arguments after the Podman program that start a container from ``spec``, labelled
    as runner ``runner_id``'s, its binds mounted from ``real_sources``, run where and as whom
    ``placement`` says, on ``network``."""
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
        *_build_limit_arguments(spec),
        "--entrypoint",
        "sleep",
        spec.image,
        "infinity",
    )


def build_pod_create_arguments(
    identity: Identity, labels: Mapping[str, str], runner_id: str, owner_id: int
) -> tuple[str, ...]:
    """The arguments after the Podman program that create a pod on no network, labelled
    ``labels`` and as runner ``runner_id``'s, for containers running as ``identity``: with the
    id maps to ``owner_id`` for mapped ones, which share the pod's user namespace."""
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
"""The uid and gid a mapped container's user has in it."""

LAST_MAPPED_ID = 65536
"""The highest id a mapped container's maps use on either side: Podman's usual range of 65,536
ids above the namespace's own root."""


@dataclass(frozen=True)
class IdMap:
    """The ``size`` container ids from ``container`` up, mapped to the ids from ``host`` up as
    the runner's Podman sees them."""

    container: int
    host: int
    size: int


def build_id_maps(owner_id: int) -> tuple[IdMap, ...]:
    """The id maps of a mapped container, in container id order: :data:`MAPPED_ID` to
    ``owner_id``, and every other container id up to :data:`LAST_MAPPED_ID`, in order, to the
    ids from 1 up to it that aren't ``owner_id``, so no id is mapped twice on either side and no
    other one to the runner's root; with ``owner_id`` among those ids, the last container id is
    left unmapped."""
    containers = _split_range(0, LAST_MAPPED_ID + 1, MAPPED_ID)
    hosts = _split_range(1, LAST_MAPPED_ID + 1, owner_id)
    return tuple(
        sorted(
            (IdMap(MAPPED_ID, owner_id, 1), *_map_ranges(containers, hosts)),
            key=lambda id_map: id_map.container,
        )
    )


IdRange = tuple[int, int]
"""The ids from the first up to, but not including, the second."""


def _split_range(start: int, end: int, left_out: int) -> tuple[IdRange, ...]:
    """The non-empty ranges of the ids from ``start`` up to ``end`` but ``left_out``."""
    pieces = (
        ((start, left_out), (left_out + 1, end)) if start <= left_out < end else ((start, end),)
    )
    return tuple(piece for piece in pieces if piece[0] < piece[1])


def _map_ranges(containers: tuple[IdRange, ...], hosts: tuple[IdRange, ...]) -> tuple[IdMap, ...]:
    """The maps of the ids of ``containers`` to those of ``hosts``, each in order, until either
    runs out."""
    if not containers or not hosts:
        return ()
    container, host = containers[0], hosts[0]
    size = min(container[1] - container[0], host[1] - host[0])
    return (
        IdMap(container[0], host[0], size),
        *_map_ranges(_drop_ids(containers, size), _drop_ids(hosts, size)),
    )


def _drop_ids(ranges: tuple[IdRange, ...], count: int) -> tuple[IdRange, ...]:
    """``ranges`` without the first ``count`` ids, which the first range holds."""
    start, end = ranges[0]
    return ((start + count, end), *ranges[1:]) if start + count < end else ranges[1:]


def _build_identity_arguments(spec: ContainerSpec, owner_id: int) -> tuple[str, ...]:
    """The Podman arguments that run ``spec``'s container as its user, or, when it's mapped, as
    the mapped user with its id maps to ``owner_id``."""
    maps = _build_map_arguments(owner_id) if spec.identity == "mapped" else ()
    return ("--user", _name_user(spec), *maps)


def _name_user(spec: ContainerSpec) -> str:
    """The user ``spec``'s container runs as: its own, or the mapped one when it's mapped."""
    match spec.identity:
        case "image":
            return spec.user
        case "mapped":
            return f"{MAPPED_ID}:{MAPPED_ID}"
        case _:
            assert_never(spec.identity)


def _build_map_arguments(owner_id: int) -> tuple[str, ...]:
    """The Podman arguments that give a mapped container :func:`build_id_maps`' maps to
    ``owner_id``, the same for uids and gids."""
    maps = tuple(
        f"{id_map.container}:{id_map.host}:{id_map.size}" for id_map in build_id_maps(owner_id)
    )
    return tuple(
        argument
        for option in ("--uidmap", "--gidmap")
        for id_map in maps
        for argument in (option, id_map)
    )


def _build_limit_arguments(spec: ContainerSpec) -> tuple[str, ...]:
    """The Podman arguments that limit ``spec``'s container's memory and CPUs, as it asks."""
    return (
        *(("--memory", f"{spec.memory.megabytes}m") if spec.memory is not None else ()),
        *(("--cpus", str(spec.cpus)) if spec.cpus is not None else ()),
    )


def _build_network_arguments(network: Network, runner_id: str) -> tuple[str, ...]:
    """The Podman arguments that put a container on ``network``: Podman's default one, none,
    or runner ``runner_id``'s run network for a workspace alone."""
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
    """The Podman arguments that mount ``bind`` from its source's real path ``real_source``."""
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
    """The Podman arguments that set each label of ``labels``."""
    return tuple(
        argument for name, value in labels.items() for argument in ("--label", f"{name}={value}")
    )


def _build_env_arguments(env: Mapping[str, str]) -> tuple[str, ...]:
    """The Podman arguments that set each variable of ``env``."""
    return tuple(
        argument for name, value in env.items() for argument in ("--env", f"{name}={value}")
    )


def build_exec_arguments(
    container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
) -> tuple[str, ...]:
    """The arguments after the Podman program that run ``command``, accepted by
    :func:`check_exec` with ``cwd`` and ``env``, in the container ``container_id``, in ``cwd``
    with the variables ``env``, its stdin kept open."""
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
    """The arguments after the Podman program that write their stdin to the home file ``path``,
    accepted by :func:`check_spec`, in the container ``container_id``, as its user, through
    :data:`WRITE_HOME_FILE`."""
    return ("exec", "--interactive", container_id, "sh", "-c", WRITE_HOME_FILE, path)


def build_owner_arguments(container_id: str, spec: ContainerSpec) -> tuple[str, ...] | None:
    """The arguments after the Podman program that give the mapped user of the container
    ``container_id``, started from ``spec``, the directories the runtime made to mount its
    binds, through :data:`OWN_BIND_PARENTS`, so it can write home files beside them; none for an
    image spec, whose user is the image's, or a spec without binds."""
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
    """``command`` run under :data:`RECORD_PID`, which records its pid in ``pid_file`` first."""
    return ("sh", "-c", RECORD_PID, pid_file, *command)


@dataclass(frozen=True)
class SignalSlots:
    """The arguments after the Podman program that deliver a signal: ``before`` and ``after``
    the slot its number fills."""

    before: tuple[str, ...]
    after: tuple[str, ...]


def build_signal_slots(container_id: str, pid_file: str) -> SignalSlots:
    """The arguments after the Podman program that deliver a signal, through
    :data:`DELIVER_SIGNAL`, to the command in the container ``container_id`` whose pid
    :func:`build_wrapped_command` recorded in ``pid_file``, around the slot the signal's number
    fills; the relay that forwards signals fills it with each signal it catches."""
    return SignalSlots(("exec", container_id, "sh", "-c", DELIVER_SIGNAL), (pid_file,))


def check_signal(number: int) -> int:
    """``number``, when it numbers one of :data:`FORWARDED_SIGNALS`.

    Raises ``ValueError`` when it doesn't, naming the signals that are.
    """
    if number not in FORWARDED_SIGNALS:
        forwarded = ", ".join(str(int(caught)) for caught in sorted(FORWARDED_SIGNALS))
        raise ValueError(f"the signal {number} isn't one the runner forwards ({forwarded})")
    return number


def build_signal_arguments(container_id: str, signal_number: int, pid_file: str) -> tuple[str, ...]:
    """The arguments after the Podman program that deliver the signal numbered
    ``signal_number``, through :data:`DELIVER_SIGNAL`, to the command in the container
    ``container_id`` whose pid :func:`build_wrapped_command` recorded in ``pid_file``: the
    :func:`build_signal_slots` with the number filled in."""
    slots = build_signal_slots(container_id, pid_file)
    return (*slots.before, str(signal_number), *slots.after)


@dataclass(frozen=True)
class ListAccepted:
    """The runner may list its containers or images with the Podman ``arguments``."""

    arguments: tuple[str, ...]


@dataclass(frozen=True)
class ListRefused:
    """The runner won't list containers or images by the requested labels, for ``reason``."""

    reason: str


ListCheck = ListAccepted | ListRefused
"""Whether the runner accepts a request to list its containers or images, and how it lists
them."""


def build_list_arguments(labels: Mapping[str, str], runner_id: str) -> ListCheck:
    """The arguments after the Podman program that list runner ``runner_id``'s containers
    carrying every one of ``labels``, or why a label is refused, worded as :func:`check_spec`
    words it, so a request can't name another runner's label."""
    reasons = _check_labels(labels)
    if reasons:
        return ListRefused(reasons[0])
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
    """The arguments after the Podman program that list the container ``container_id``, stopped
    or not, when it's runner ``runner_id``'s. Podman's id filter matches any id it begins, so
    other containers of the runner's may be listed too, and the caller compares ids exactly."""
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
    """The Podman ``--filter`` arguments that keep only what carries every one of ``labels``
    and runner ``runner_id``'s label."""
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
    """Those of ``items``, containers or images, each labelled as ``labels_of`` says, that
    carry every one of ``labels`` and runner ``runner_id``'s label."""
    wanted = _add_runner_label(labels, runner_id).items()
    return [item for item in items if wanted <= labels_of(item).items()]


def _add_runner_label(labels: Mapping[str, str], runner_id: str) -> dict[str, str]:
    """``labels`` with runner ``runner_id``'s label beside them."""
    return {**labels, RUNNER_LABEL: runner_id}


def word_not_own(container_id: str, runner_id: str) -> str:
    """Why the container ``container_id``, not one of runner ``runner_id``'s, is refused."""
    return f"the container {container_id!r} isn't one of runner {runner_id!r}'s containers"


def build_remove_arguments(container_ids: Sequence[str]) -> tuple[str, ...]:
    """The arguments after the Podman program that remove the containers ``container_ids``,
    killing what runs in them."""
    return ("rm", "--force", *container_ids)


def build_pod_list_arguments(labels: Mapping[str, str], runner_id: str) -> ListCheck:
    """The arguments after the Podman program that list runner ``runner_id``'s pods carrying
    every one of ``labels``, or why a label is refused, as :func:`build_list_arguments` says."""
    reasons = _check_labels(labels)
    if reasons:
        return ListRefused(reasons[0])
    return ListAccepted(("pod", "ps", "--format", "json", *_build_label_filters(labels, runner_id)))


def build_own_pod_arguments(pod_id: str, runner_id: str) -> tuple[str, ...]:
    """The arguments after the Podman program that list the pod ``pod_id`` when it's runner
    ``runner_id``'s; as with :func:`build_own_arguments`, others whose ids it begins may be
    listed too, and the caller compares ids exactly."""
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
    """Why the pod ``pod_id``, not one of runner ``runner_id``'s, is refused."""
    return f"the pod {pod_id!r} isn't one of runner {runner_id!r}'s pods"


def build_pod_remove_arguments(pod_ids: Sequence[str]) -> tuple[str, ...]:
    """The arguments after the Podman program that remove the pods ``pod_ids`` and their
    containers, killing what runs in them."""
    return ("pod", "rm", "--force", *pod_ids)


IMAGE_ID_PREFIX = "sha256:"
"""What may come before an image's id, left out when ids are compared."""

IMAGE_IN_USE = 2
"""The status ``podman rmi`` exits with when a container uses the image, which it then leaves
in place."""


@dataclass(frozen=True)
class ListedImage:
    """An image Podman lists: its ``id``, its ``labels``, when it was ``created``, in seconds
    since the epoch, and the id of its ``parent``, the image it was built on, empty for
    none."""

    id: str
    labels: Mapping[str, str]
    created: int
    parent: str = ""


class Parents(Enum):
    """What removing an image does with the untagged images it was built on."""

    PRUNED = "pruned"
    """Podman removes each the removal leaves with no image built on it, as it does unasked:
    every image the runner builds is untagged, and so are the steps of its build."""

    KEPT = "kept"
    """Podman leaves them in place, as it must when a kept image is among them."""


@dataclass(frozen=True)
class RemovableImage:
    """An image the runner removes, ``image_id``, and what its removal does with the
    ``parents`` it was built on."""

    image_id: str
    parents: Parents


def build_image_list_arguments(workspace_id: str, runner_id: str) -> ListCheck:
    """The arguments after the Podman program that list runner ``runner_id``'s images of the
    workspace ``workspace_id``, or why the workspace is refused: an empty id would name no
    workspace."""
    if not workspace_id:
        return ListRefused("the workspace id is empty")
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
    """Those of ``images`` that carry runner ``runner_id``'s label and the workspace
    ``workspace_id``'s, but are neither among ``keep`` nor built on by one of them, each before
    any it was built on, and newest first among those that leaves unordered, since Podman's
    creation times are whole seconds and a build's steps often share one; one built on a kept
    image keeps its parents, so that its removal never takes the kept one, and the others' are
    pruned, so that the untagged steps of their builds, which carry no label, go with them. Ids
    are compared without ``IMAGE_ID_PREFIX``."""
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
    """How many of the images ``parents``, each listed image's parent by id, holds were built,
    directly or through others, on each image: outside a loop of parents, an image has more
    than any built on it."""
    return Counter(
        itertools.chain.from_iterable(_find_ancestors(image_id, parents) for image_id in parents)
    )


def _choose_parents(image_id: str, parents: Mapping[str, str], kept: frozenset[str]) -> Parents:
    """What removing the image ``image_id`` does with the images it was built on, as far as
    ``parents``, each listed image's parent by id, follows them: keeps them when one is among
    ``kept``."""
    return Parents.KEPT if _find_ancestors(image_id, parents) & kept else Parents.PRUNED


def _strip_image_id(image_id: str) -> str:
    """``image_id`` without ``IMAGE_ID_PREFIX``."""
    return image_id.removeprefix(IMAGE_ID_PREFIX)


def _find_ancestors(image_id: str, parents: Mapping[str, str]) -> frozenset[str]:
    """The ids of the images ``image_id`` was built on, as far as ``parents``, each listed
    image's parent by id, follows them, in as many steps as it has images."""
    chain = itertools.accumulate(
        range(len(parents)), lambda current, _: parents.get(current, ""), initial=image_id
    )
    return frozenset(itertools.takewhile(bool, itertools.islice(chain, 1, None)))


def _read_image_labels(image: ListedImage) -> Mapping[str, str]:
    """The labels ``image`` carries."""
    return image.labels


def build_image_remove_arguments(image: RemovableImage) -> tuple[str, ...]:
    """The arguments after the Podman program that remove ``image``, unless a container uses
    it, doing with the images it was built on what it says."""
    match image.parents:
        case Parents.PRUNED:
            return ("rmi", image.image_id)
        case Parents.KEPT:
            return ("rmi", "--no-prune", image.image_id)
        case _:
            assert_never(image.parents)


IMAGE_NOT_KNOWN = 1
"""The status ``podman rmi`` exits with when the image is gone, as one another removal took."""

IMAGE_NOT_KNOWN_MESSAGE = "image not known"
"""What ``podman rmi`` says of an image that's gone."""


class ImageRemoval(Enum):
    """What ``podman rmi`` did with an image the runner listed."""

    REMOVED = "removed"
    """The image is gone: removed, or gone already."""

    IN_USE = "in use"
    """The image is left in place, as one a container uses."""

    FAILED = "failed"
    """Podman failed otherwise."""


def read_image_removal(status: int, errors: str) -> ImageRemoval:
    """What ``podman rmi`` of an image the runner listed did, having exited with ``status`` and
    said ``errors``: an image gone already, as another removal leaves one, counts as removed."""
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
"""The ``sh`` script that prints the ``/proc/<pid>/stat`` line of every process in the
container but itself, with the shell's builtins alone, so it starts no process of its own to
list; a process that ends while it reads is left out. Reading ``/proc`` in the container, rather
than ``podman top``'s elapsed time, gives each process's start time in clock ticks since boot,
which stays the same from one listing to the next, and needs only the ``sh`` every image the
runner runs commands in has, Debian's ``dash`` and Wolfi's busybox ``ash`` alike."""

STAT_START_FIELD = 22 - 3
"""Where a process's start time, in clock ticks since boot, is among the fields of its
``/proc/<pid>/stat`` line that follow its name: the 22nd field of all, the 3rd being the first
after it."""

MAX_PID = 2**22
"""The highest pid Linux hands out."""

MAX_START_TICKS = 2**63 - 1
"""The latest start time, in clock ticks since boot, a process may have."""


def build_processes_arguments(container_id: str) -> tuple[str, ...]:
    """The arguments after the Podman program that print the stat line of every process in the
    container ``container_id``, through :data:`LIST_PROCESSES`."""
    return ("exec", container_id, "sh", "-c", LIST_PROCESSES)


@dataclass(frozen=True)
class StatsUnreadable:
    """A listing of a container's processes that isn't one, for ``reason``."""

    reason: str


def parse_process_stats(output: str) -> frozenset[ProcessIdentity] | StatsUnreadable:
    """The processes whose ``/proc/<pid>/stat`` lines ``output`` holds, one a line, each by its
    pid and start time; or why it doesn't hold such lines alone, as a process hiding behind a
    name with a newline in it would make it, naming the line at fault but not what it holds."""
    identities = [_parse_stat(line) for line in output.splitlines()]
    if None not in identities:
        return frozenset(identity for identity in identities if identity is not None)
    number = identities.index(None) + 1
    return StatsUnreadable(f"line {number} of the process listing isn't a stat line")


def _parse_stat(line: str) -> ProcessIdentity | None:
    """The process whose stat line ``line`` is, by its pid and start time; none when it isn't
    one, or either is out of bounds."""
    # The name, in parentheses, may hold spaces and parentheses itself.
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
    """The number ``text`` holds in ASCII digits, when it's from ``lowest`` to ``highest``;
    none otherwise."""
    if not (text.isascii() and text.isdecimal()) or len(text) > len(str(highest)):
        return None
    number = int(text)
    return number if lowest <= number <= highest else None


TOOLS_DIRECTORY = "/opt/orbit-tools/bin"
"""Where the agent slice puts the runtimes it copies from the tools image, on ``PATH``."""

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
"""The ``sh`` script the slice runs as root to make sure a user with uid 1000 and a home it owns
exists: it adds ``orbit-agent`` when no user has uid 1000, with ``useradd`` (Debian's), BusyBox's
``adduser`` (Wolfi's, Alpine's) or, with neither, a line of ``/etc/passwd``, and reads users with
``getent``, or ``/etc/passwd`` where there's none."""


FAILURE_LINES = 20
"""The most lines at the end of a failed build's output its failure says."""


@dataclass(frozen=True)
class ImageBuildAccepted:
    """The runner may build the image."""


@dataclass(frozen=True)
class ImageBuildRefused:
    """The runner won't build the image, for ``reason``."""

    reason: str


ImageBuildCheck = ImageBuildAccepted | ImageBuildRefused
"""Whether the runner accepts a ``build`` or ``add_slice`` request."""


def check_image_build(
    spec: BuildSpec,
    roots: Sequence[str],
    real_context: str,
    real_dockerfile: str,
    runner_id: str,
) -> ImageBuildCheck:
    """Whether runner ``runner_id``, with the resolved root directories ``roots``, accepts
    building ``spec``, its context resolved to the real path ``real_context`` and its
    Dockerfile to ``real_dockerfile``, which is what :func:`build_build_arguments` builds from;
    refused, the reason names the first offender."""
    reasons = (
        *_check_context(spec.context, roots, real_context),
        *_check_dockerfile(spec.dockerfile, real_context, real_dockerfile),
        *_check_build_target(spec.target),
        *_check_labels(spec.labels),
        *_check_network(spec.network, runner_id),
        *_check_build_arg_names(spec.build_args),
    )
    return ImageBuildRefused(reasons[0]) if reasons else ImageBuildAccepted()


def _check_build_arg_names(build_args: Mapping[str, str]) -> tuple[str, ...]:
    """Why the names of ``build_args`` are refused, if they are: each must be an environment
    variable's name, which no option can be read from."""
    return tuple(
        f"the build argument name {name!r} isn't [A-Za-z_][A-Za-z0-9_]*"
        for name in build_args
        if not _ENV_NAME.fullmatch(name)
    )


def check_slice(habitat_image: str, tools_image: str, labels: Mapping[str, str]) -> ImageBuildCheck:
    """Whether the runner accepts adding the agent slice from ``tools_image`` to
    ``habitat_image``, labelled ``labels``; refused, the reason names the first offender."""
    reasons = (
        *_check_image_reference("habitat", habitat_image),
        *_check_image_reference("tools", tools_image),
        *_check_labels(labels),
    )
    return ImageBuildRefused(reasons[0]) if reasons else ImageBuildAccepted()


def _check_context(context: str, roots: Sequence[str], real_context: str) -> tuple[str, ...]:
    """Why the build context ``context``, really ``real_context``, is refused, if it is."""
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
    """Why the Dockerfile ``dockerfile``, really ``real_dockerfile``, is refused for the build
    context really at ``real_context``, if it is."""
    if not dockerfile or dockerfile.startswith("/") or ".." in _split_path(dockerfile):
        return (f"the Dockerfile {dockerfile!r} isn't a relative path without '..'",)
    if not _is_within(real_dockerfile, real_context) or real_dockerfile == real_context:
        return (
            f"the Dockerfile {dockerfile!r}, really {real_dockerfile!r}, is outside the build"
            " context",
        )
    return ()


def _check_build_target(target: str | None) -> tuple[str, ...]:
    """Why the build's ``target`` stage is refused, if it is."""
    if target is not None and (not target or _is_option(target)):
        return (f"the target {target!r} is empty or could be read as an option",)
    return ()


def _check_image_reference(role: str, image: str) -> tuple[str, ...]:
    """Why the ``role`` image ``image``, which the slice's Dockerfile names, is refused, if it
    is."""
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
    """The arguments after the Podman program that build ``spec``, accepted by
    :func:`check_image_build`, from the real paths ``real_context`` and ``real_dockerfile``
    that were checked, labelled as runner ``runner_id``'s, its steps run on its network, runner
    ``runner_id``'s when a run network, with its build arguments, writing the image's id to
    ``image_id_file``."""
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
    """The arguments after the Podman program that print the default user of the local image
    ``image``."""
    return ("image", "inspect", "--format", "{{.Config.User}}", image)


def check_image_user(image: str, user: str) -> ImageBuildCheck:
    """Whether the slice's Dockerfile can restore ``user``, the default user of the image
    ``image``, empty for root: a name or id, and optionally a group; refused, the reason names
    the user."""
    if not user or _IMAGE_USER.fullmatch(user):
        return ImageBuildAccepted()
    return ImageBuildRefused(
        f"the image {image!r} has the user {user!r}, more than a name or id and a group"
    )


def word_build_failure(command: str, status: int, output: bytes, errors: bytes) -> str:
    """The message of a Podman ``command`` that exited with ``status``: the last
    ``FAILURE_LINES`` lines of its stderr ``errors``, or of its stdout ``output`` when its stderr
    is empty."""
    lines = (errors or output).decode(errors="replace").strip().splitlines()
    return f"podman {command} exited with {status}: " + "\n".join(lines[-FAILURE_LINES:])


def build_slice_dockerfile(habitat_image: str, tools_image: str, user: str) -> str:
    """The Dockerfile adding the agent slice to ``habitat_image``, accepted by
    :func:`check_slice` with ``tools_image``: the runtimes of ``tools_image`` on ``PATH``, and a
    user with uid 1000 and a home it owns, made sure of as root before the image's default user
    ``user``, empty for root and accepted by :func:`check_image_user`, is restored."""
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
