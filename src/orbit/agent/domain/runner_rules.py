"""The runner's rules: which container specs it accepts, which containers are its own, and the
Podman arguments it builds, so no argument comes from anywhere but the request."""

import math
import re
import signal
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import assert_never

from orbit.agent.domain.containers import RUNNER_LABEL, BindMount, ContainerSpec

_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
"""What an environment variable's name may be."""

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
    spec: ContainerSpec, roots: Sequence[str], real_sources: Mapping[str, str]
) -> SpecCheck:
    """Whether the runner, with the resolved root directories ``roots``, accepts ``spec``, each
    bind's source an absolute, normal path resolved to its real path in ``real_sources``, which
    is what :func:`build_run_arguments` mounts; refused, the reason names the first offender."""
    reasons = (
        *_check_names(spec),
        *_check_limits(spec),
        *(reason for bind in spec.binds for reason in _check_bind(bind, roots, real_sources)),
    )
    return SpecRefused(reasons[0]) if reasons else SpecAccepted()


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
        *(reason for reason in map(_check_label, spec.labels) if reason),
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


def _check_label(name: str) -> str:
    """Why a request's label ``name`` is refused, or nothing when it's allowed."""
    if name == RUNNER_LABEL:
        return f"the label {RUNNER_LABEL!r} is the runner's own"
    if not name or "=" in name:
        return f"the label name {name!r} is empty or holds '='"
    return ""


def _check_limits(spec: ContainerSpec) -> tuple[str, ...]:
    """Why ``spec``'s memory or CPU limit is refused, if it is."""
    return (
        *(
            (f"the memory limit {spec.memory_mb} MB isn't positive",)
            if spec.memory_mb is not None and spec.memory_mb <= 0
            else ()
        ),
        *(
            (f"the CPU limit {spec.cpus} isn't a positive number",)
            if spec.cpus is not None and not (math.isfinite(spec.cpus) and spec.cpus > 0)
            else ()
        ),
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
    spec: ContainerSpec, runner_id: str, real_sources: Mapping[str, str]
) -> tuple[str, ...]:
    """The arguments after the Podman program that start a container from ``spec``, accepted
    by :func:`check_spec` with ``real_sources``, idling under ``sleep infinity`` and labelled as
    runner ``runner_id``'s; each bind is mounted from the real path in ``real_sources`` that was
    checked, so Podman resolves no path of its own."""
    return (
        "run",
        "--detach",
        "--init",
        "--label",
        f"{RUNNER_LABEL}={runner_id}",
        *(
            argument
            for name, value in spec.labels.items()
            for argument in ("--label", f"{name}={value}")
        ),
        "--user",
        spec.user,
        *_build_env_arguments(spec.env),
        *(
            argument
            for bind in spec.binds
            for argument in _build_bind_arguments(bind, real_sources[bind.source])
        ),
        *_build_limit_arguments(spec),
        "--entrypoint",
        "sleep",
        spec.image,
        "infinity",
    )


def _build_limit_arguments(spec: ContainerSpec) -> tuple[str, ...]:
    """The Podman arguments that cut ``spec``'s network off and limit its memory and CPUs, as it
    asks."""
    return (
        *(("--network", "none") if spec.network == "none" else ()),
        *(("--memory", f"{spec.memory_mb}m") if spec.memory_mb is not None else ()),
        *(("--cpus", str(spec.cpus)) if spec.cpus is not None else ()),
    )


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
    """The runner may list its containers with the Podman ``arguments``."""

    arguments: tuple[str, ...]


@dataclass(frozen=True)
class ListRefused:
    """The runner won't list containers by the requested labels, for ``reason``."""

    reason: str


ListCheck = ListAccepted | ListRefused
"""Whether the runner accepts a request to list its containers, and how it lists them."""


def build_list_arguments(labels: Mapping[str, str], runner_id: str) -> ListCheck:
    """The arguments after the Podman program that list runner ``runner_id``'s containers
    carrying every one of ``labels``, or why a label is refused, worded as :func:`check_spec`
    words it, so a request can't name another runner's label."""
    reasons = tuple(reason for reason in map(_check_label, labels) if reason)
    if reasons:
        return ListRefused(reasons[0])
    return ListAccepted(
        (
            "ps",
            "--all",
            "--format",
            "json",
            *(
                argument
                for name, value in _add_runner_label(labels, runner_id).items()
                for argument in ("--filter", f"label={name}={value}")
            ),
        )
    )


def select_own[T](
    containers: Sequence[T],
    labels_of: Callable[[T], Mapping[str, str]],
    labels: Mapping[str, str],
    runner_id: str,
) -> list[T]:
    """Those of ``containers``, each labelled as ``labels_of`` says, that carry every one of
    ``labels`` and runner ``runner_id``'s label."""
    wanted = _add_runner_label(labels, runner_id).items()
    return [container for container in containers if wanted <= labels_of(container).items()]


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
