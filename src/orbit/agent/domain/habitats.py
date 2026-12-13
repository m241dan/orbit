"""Habitats, the trees and containers agents' work runs in: the user's habitat settings, a
project's ``[habitat]`` table, and the record kept of each workspace's habitat, as detected
when it opens."""

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from orbit.agent.domain.checks import check_relative_paths
from orbit.agent.domain.config_errors import ConfigError, validation_problems
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import HabitatChanged, HabitatSource, HabitatState

_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")
_HOST = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*")
_UNIX_SCHEME = "unix://"


class HabitatSettings(BaseModel):
    """The user config's ``[habitats]``: ``enabled``, whether agents' work runs in trees made
    from a mirror of each repository, the first step towards running it in containers, off by
    default and experimental; the ``runner`` socket ``orbit serve`` reaches ``orbit runner`` at;
    and the ``tools_image`` the agent slice copies the agents' runtimes from."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    enabled: bool = Field(
        default=False,
        description="Run agents' work in trees made from a mirror of each repository, towards"
        " containers. Experimental.",
    )
    runner: str = Field(
        default="unix:///run/orbit/runner.sock",
        description="Where orbit serve reaches orbit runner, a unix:// socket URL.",
    )
    tools_image: str = Field(
        default="localhost/orbit-tools:latest",
        min_length=1,
        description="The image the agent slice copies Claude Code, Kiro and uv from: the"
        " orbit-tools stage.",
    )

    @field_validator("runner")
    @classmethod
    def _check_runner(cls, runner: str) -> str:
        if not runner.startswith(_UNIX_SCHEME) or not find_runner_socket(runner).startswith("/"):
            raise ValueError(f"{runner!r} isn't a unix:// URL with an absolute socket path")
        return runner

    @field_validator("tools_image")
    @classmethod
    def _check_tools_image(cls, image: str) -> str:
        if image.startswith("-"):
            raise ValueError(f"{image!r} isn't an image name: it starts with '-'")
        return image


def find_runner_socket(runner: str) -> str:
    """The socket path of ``runner``, a ``unix://`` URL such as ``[habitats] runner``."""
    return runner.removeprefix(_UNIX_SCHEME)


class HabitatConfig(BaseModel):
    """A project's ``[habitat]`` table: its habitat's ``dockerfile`` and build stage,
    ``target``, the ``inputs`` whose changes mean a rebuild, and the ``allowed_hosts`` its
    builds and runs may reach."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dockerfile: str | None = Field(
        default=None,
        description="The habitat's Dockerfile, in the repository; by default a root Containerfile,"
        " then Dockerfile.",
    )
    target: str | None = Field(
        default=None, min_length=1, description="The build stage to use; by default the last."
    )
    inputs: tuple[str, ...] = Field(
        default=(),
        description="More paths whose changes rebuild the habitat, beside lockfiles, its"
        " Dockerfile and tool versions.",
    )
    allowed_hosts: tuple[str, ...] = Field(
        default=(),
        description="Hosts its builds and runs may reach beyond the public registries; each needs"
        " the owner's approval.",
    )

    @field_validator("dockerfile")
    @classmethod
    def _check_dockerfile(cls, dockerfile: str | None) -> str | None:
        return None if dockerfile is None else check_relative_paths((dockerfile,))[0]

    @field_validator("inputs")
    @classmethod
    def _check_inputs(cls, inputs: tuple[str, ...]) -> tuple[str, ...]:
        return check_relative_paths(inputs)

    @field_validator("allowed_hosts")
    @classmethod
    def _check_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        for host in hosts:
            if _HOST.fullmatch(host) is None:
                raise ValueError(f"{host!r} isn't a host name, without a scheme, port or path")
        return hosts


@dataclass(frozen=True)
class HabitatOrigin:
    """Where a habitat comes from: its ``source``, its Dockerfile, ``dockerfile_path``, if one
    was found, and its build stage, ``target``, by default the last."""

    source: HabitatSource
    dockerfile_path: str | None
    target: str | None


@dataclass(frozen=True)
class HabitatRecord:
    """The record of the workspace ``workspace_id``'s habitat: where it comes from
    (``source``, ``dockerfile_path`` and ``target``), the digests of its base image, its image
    and its slice, the ``inputs`` it was built from (repository path to blob id), its ``verify``
    steps, the ``allowed_hosts`` its builds and runs may reach, its ``state``, the commit it was
    built at, when it was last proven, and why it last failed."""

    workspace_id: str
    source: HabitatSource
    dockerfile_path: str | None
    target: str | None
    base_digest: str | None
    habitat_digest: str | None
    slice_digest: str | None
    inputs: Mapping[str, str] = field(hash=False)
    verify: tuple[VerificationStep, ...]
    allowed_hosts: tuple[str, ...]
    state: HabitatState
    built_at_commit: str | None
    proven_at: datetime | None
    last_failure: str | None


def start_habitat(
    workspace_id: str,
    origin: HabitatOrigin,
    allowed_hosts: tuple[str, ...],
    last_failure: str | None = None,
) -> HabitatRecord:
    """The fresh record of the workspace ``workspace_id``'s habitat from ``origin``, reaching
    ``allowed_hosts``: not built, with no digests, inputs, steps or proofs, and
    ``last_failure``, if any."""
    return HabitatRecord(
        workspace_id=workspace_id,
        source=origin.source,
        dockerfile_path=origin.dockerfile_path,
        target=origin.target,
        base_digest=None,
        habitat_digest=None,
        slice_digest=None,
        inputs={},
        verify=(),
        allowed_hosts=allowed_hosts,
        state="none",
        built_at_commit=None,
        proven_at=None,
        last_failure=last_failure,
    )


ROOT_DOCKERFILES = ("Containerfile", "Dockerfile")
"""The Dockerfiles a repository's root may hold its habitat in, in the order they're looked for."""


def find_dockerfile(files: Collection[str], configured: str | None) -> str | None:
    """The habitat's Dockerfile among ``files``, those tracked at the base commit: the
    ``configured`` one, if set and tracked; else, unless one is configured, the first of
    :data:`ROOT_DOCKERFILES` tracked at the root; none if none is."""
    if configured is not None:
        return configured if configured in files else None
    return next((name for name in ROOT_DOCKERFILES if name in files), None)


def detect_habitat(
    workspace_id: str,
    config: HabitatConfig | None,
    files: Collection[str],
    stored: HabitatRecord | None,
) -> HabitatRecord:
    """The record of the workspace ``workspace_id``'s habitat, as the project's ``[habitat]``
    table, ``config``, and ``files``, those tracked at the base commit, say: ``stored`` itself
    if it comes from the same source, Dockerfile and target, so its digests and proofs stand;
    else a fresh one, saying so if the configured Dockerfile isn't tracked."""
    config_found = config or HabitatConfig()
    origin = _find_origin(config_found, files)
    if stored is not None and _read_origin(stored) == origin:
        return stored
    failure = _word_missing_dockerfile(config_found.dockerfile, origin)
    return start_habitat(workspace_id, origin, config_found.allowed_hosts, failure)


def _find_origin(config: HabitatConfig, files: Collection[str]) -> HabitatOrigin:
    """Where the habitat ``config`` describes comes from, among ``files``, those tracked at
    the base commit."""
    return HabitatOrigin(
        source="repository" if config.dockerfile is None else "configured",
        dockerfile_path=find_dockerfile(files, config.dockerfile),
        target=config.target,
    )


def _read_origin(record: HabitatRecord) -> HabitatOrigin:
    """Where ``record``'s habitat comes from."""
    return HabitatOrigin(record.source, record.dockerfile_path, record.target)


def _word_missing_dockerfile(configured: str | None, origin: HabitatOrigin) -> str | None:
    """Why the habitat from ``origin`` has no Dockerfile, if the ``configured`` one isn't
    tracked; none otherwise."""
    if configured is None or origin.dockerfile_path is not None:
        return None
    return (
        f"The configured habitat Dockerfile {configured} isn't in the repository at the base"
        " commit."
    )


def show_habitat(record: HabitatRecord) -> HabitatChanged:
    """The event that sends ``record`` to frontends, carrying the digest of the slice runs
    use."""
    return HabitatChanged(
        workspace_id=record.workspace_id,
        state=record.state,
        source=record.source,
        dockerfile_path=record.dockerfile_path,
        target=record.target,
        digest=record.slice_digest,
        proven_at=record.proven_at,
        failure=record.last_failure,
    )


class _UserConfig(BaseModel):
    """The parts of the user config orbit reads; the rest is left for later orbits."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    habitats: HabitatSettings = HabitatSettings()


def load_habitats(data: dict[str, Any]) -> HabitatSettings:
    """The habitat settings in ``data``, a user config file's contents, over the defaults; its
    tables but ``[habitats]`` are ignored.

    Raises :class:`ConfigError` naming the key if ``[habitats]`` is invalid.
    """
    try:
        return _UserConfig.model_validate(data).habitats
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc)) from None


def is_path_segment(name: str) -> bool:
    """Whether ``name``, such as a workspace id or a checkout's name, can be one segment of a
    path and of a git ref: letters, digits, ``.``, ``_`` and ``-`` only, and not ``.`` or
    ``..``."""
    return _SEGMENT.fullmatch(name) is not None and name not in (".", "..")
