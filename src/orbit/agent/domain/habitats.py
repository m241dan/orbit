"""Habitats, the trees and containers agents' work runs in: the user's habitat settings."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from orbit.agent.domain.config_errors import ConfigError, validation_problems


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
