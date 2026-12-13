"""Habitats, the trees and containers agents' work runs in: the user's habitat settings and a
project's ``[habitat]`` table."""

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from orbit.agent.domain.checks import check_relative_paths
from orbit.agent.domain.config_errors import ConfigError, validation_problems

_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")
_HOST = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*")


class HabitatSettings(BaseModel):
    """The user config's ``[habitats]``: ``enabled``, whether agents' work runs in trees made
    from a mirror of each repository, the first step towards running it in containers; off by
    default, and experimental."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    enabled: bool = Field(
        default=False,
        description="Run agents' work in trees made from a mirror of each repository, towards"
        " containers. Experimental.",
    )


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
