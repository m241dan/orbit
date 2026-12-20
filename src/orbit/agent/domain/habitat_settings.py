"""Habitat settings: the user config's ``[habitats]`` and ``[images]``, and a project's
``[habitat]`` table."""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, Strict, ValidationError, field_validator

from orbit.agent.domain.checks import check_relative_paths
from orbit.agent.domain.config_errors import ConfigError, validation_problems
from orbit.agent.domain.hosts import (
    HIGHEST_PORT,
    is_host_name,
    is_host_or_address,
    parse_address,
)
from orbit.agent.domain.memory import Memory, convert_megabytes

_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_REGISTRY = re.compile(r"(?P<host>[^:/]+)(:(?P<port>[0-9]{1,5}))?(?P<path>(/[A-Za-z0-9._-]+)*)")
"""A registry as ``[images]`` names it: a host, an optional port and an optional path."""
_UNIX_SCHEME = "unix://"

type NetworkMode = Literal["open", "allow-list", "mirrors-only"]
"""What runs may reach while habitats are on: anything, the hosts their work needs, or only the
mirrors and the hosts orbit itself needs."""

PUBLIC_REGISTRIES = (
    "pypi.org",
    "files.pythonhosted.org",
    "registry.npmjs.org",
    "crates.io",
    "static.crates.io",
    "proxy.golang.org",
    "deb.debian.org",
    "packages.wolfi.dev",
)
"""The package registries runs may reach in ``allow-list``, unless the user config says
otherwise."""

DEFAULT_MEMORY_MB = 4096
"""The memory limit, in MB, of each container a run or check starts, unless the user config
says otherwise."""

DEFAULT_MEMORY = convert_megabytes(DEFAULT_MEMORY_MB)
"""The memory limit of each container a run or check starts, unless the user config says
otherwise."""


class HabitatSettings(BaseModel):
    """The user config's ``[habitats]``, where agents' work runs, always: the ``runner`` socket
    ``orbit serve`` reaches ``orbit runner`` at;
    the ``tools_image`` the agent slice copies the agents' runtimes from; the
    ``bootstrap_image`` the planner runs in before its repository's habitat is proven, and the
    habitat builder always, with the agent slice added; the address ``mcp_listen`` orbit's MCP
    host also listens on for the runner's gateway, none by default, when it listens on loopback
    alone and the gateway can't reach it; the ``mcp_upstream_host`` the gateway reaches
    ``orbit serve`` by; ``memory_mb``, the memory limit of each container a run or check
    starts, ``0`` for none; the ``network`` mode, what runs may reach; the
    ``public_registries`` runs may reach in ``allow-list``; the ``mirror_hosts`` they may reach
    in ``mirrors-only``, and the ``mirror_env`` builds there get, naming the mirrors; the
    workspaces, by id, kept ``open_network`` in ``allow-list``; and the hosts ``fetch_blocked``
    for fetching pages."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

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

    bootstrap_image: str = Field(
        default="localhost/orbit-bootstrap:latest",
        min_length=1,
        description="The image the planner runs in until its habitat is proven, and the habitat"
        " builder always.",
    )

    mcp_listen: str | None = Field(
        default=None,
        description="Where orbit serve's MCP server also listens for the runner's gateway;"
        " unset, nowhere.",
    )
    mcp_upstream_host: str = Field(
        default="orbit",
        description="The name or address the runner's gateway reaches orbit serve by.",
    )

    memory_mb: int = Field(
        default=DEFAULT_MEMORY_MB,
        ge=0,
        description="The memory limit of each container a run or check starts, in MB; the memory"
        " gate counts it.",
    )

    network: NetworkMode = Field(
        default="allow-list",
        description='What runs may reach: "allow-list" (default), "open" or "mirrors-only";'
        " open_network opens some.",
    )
    public_registries: tuple[str, ...] = Field(
        default=PUBLIC_REGISTRIES,
        strict=False,
        description="The package registries runs may reach in allow-list, host names.",
    )
    mirror_hosts: tuple[str, ...] = Field(
        default=(),
        strict=False,
        description="The mirrors runs may reach in mirrors-only, host names.",
    )
    mirror_env: Mapping[str, str] = Field(
        default_factory=dict,
        description="Variables naming the mirrors, such as PIP_INDEX_URL, which builds get in"
        " mirrors-only.",
    )
    open_network: tuple[str, ...] = Field(
        default=(),
        strict=False,
        description="The workspaces, by id, whose runs may reach anything in allow-list.",
    )
    fetch_blocked: tuple[str, ...] = Field(
        default=(),
        strict=False,
        description="Hosts fetch_page refuses, each with every host under it.",
    )

    @field_validator("mcp_listen")
    @classmethod
    def _check_listen(cls, listen: str) -> str:
        """The canonical spelling of ``listen``, an IPv4-mapped address as its IPv4 form, so
        ``::0`` reads as ``::`` and ``::ffff:127.0.0.1`` as ``127.0.0.1``."""
        address = parse_address(listen)
        if address is None:
            raise ValueError(f"{listen!r} isn't an IP address")
        return str(address)

    @field_validator("mcp_upstream_host")
    @classmethod
    def _check_upstream_host(cls, host: str) -> str:
        if not is_host_or_address(host):
            raise ValueError(f"{host!r} isn't a host name or IP address")
        return host

    @field_validator("public_registries", "mirror_hosts", "fetch_blocked")
    @classmethod
    def _check_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        return check_host_names(hosts)

    @field_validator("mirror_env")
    @classmethod
    def _check_mirror_env(cls, env: Mapping[str, str]) -> Mapping[str, str]:
        for name, value in env.items():
            if _ENV_NAME.fullmatch(name) is None:
                raise ValueError(f"{name!r} isn't an environment variable name")
            if not value:
                raise ValueError(f"{name!r} is empty")
        return env

    @field_validator("runner")
    @classmethod
    def _check_runner(cls, runner: str) -> str:
        if not runner.startswith(_UNIX_SCHEME) or not find_runner_socket(runner).startswith("/"):
            raise ValueError(f"{runner!r} isn't a unix:// URL with an absolute socket path")
        return runner

    @field_validator("tools_image", "bootstrap_image")
    @classmethod
    def _check_image(cls, image: str) -> str:
        if image.startswith("-"):
            raise ValueError(f"{image!r} isn't an image name: it starts with '-'")
        return image


class ImageSettings(BaseModel):
    """The user config's ``[images]``: the ``chainguard`` registry prefixes holding Chainguard
    images, in order; and the ``mirrors`` of each public registry, tried in order before it.

    Registry logins aren't here: the runner's compose service mounts ``ORBIT_REGISTRIES_AUTH``,
    the one setting saying where they are."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    chainguard: tuple[str, ...] = Field(
        default=("cgr.dev/chainguard",),
        strict=False,
        description="The registry prefixes holding Chainguard images, in order.",
    )
    mirrors: Mapping[str, Annotated[tuple[str, ...], Strict(False)]] = Field(
        default_factory=dict,
        description="Each public registry's mirrors, tried in order before it, such as"
        ' "docker.io" = ["m.example.com"].',
    )

    @field_validator("chainguard")
    @classmethod
    def _check_chainguard(cls, prefixes: tuple[str, ...]) -> tuple[str, ...]:
        return check_registry_names(prefixes)

    @field_validator("mirrors")
    @classmethod
    def _check_mirrors(
        cls, mirrors: Mapping[str, tuple[str, ...]]
    ) -> Mapping[str, tuple[str, ...]]:
        for registry, locations in mirrors.items():
            check_registry_names((registry, *locations))
            if not locations:
                raise ValueError(f"{registry!r} lists no mirrors")
        return mirrors


def check_registry_names(registries: tuple[str, ...]) -> tuple[str, ...]:
    """``registries``, if each is a host name with an optional port and path, without a scheme.

    Raises ``ValueError`` naming the first that isn't.
    """
    for registry in registries:
        if not is_registry_name(registry):
            raise ValueError(
                f"{registry!r} isn't a registry: a host name with an optional port and path,"
                " without a scheme"
            )
    return registries


def is_registry_name(registry: str) -> bool:
    """Whether ``registry`` is ``host[:port][/path]``, without a scheme."""
    parts = _REGISTRY.fullmatch(registry)
    if parts is None or not is_host_name(parts["host"]):
        return False
    port = parts["port"]
    return port is None or 1 <= int(port) <= HIGHEST_PORT


def find_memory_limit(settings: HabitatSettings) -> Memory | None:
    """The memory limit of each container a run or check starts, as ``settings`` say; none for
    ``0``, no limit."""
    return convert_megabytes(settings.memory_mb) if settings.memory_mb else None


def find_runner_socket(runner: str) -> str:
    """The socket path of ``runner``, a ``unix://`` URL such as ``[habitats] runner``."""
    return runner.removeprefix(_UNIX_SCHEME)


def word_no_runner(socket: str) -> str:
    """What says no orbit runner answers at the socket path ``socket``, and how to start one."""
    return (
        f"No orbit runner answers at {socket}. Start one (podman-compose up -d runner, or orbit"
        f" runner --socket {socket} …) and try again."
    )


class HabitatConfig(BaseModel):
    """A project's ``[habitat]`` table: its habitat's ``dockerfile`` and build stage,
    ``target``, the ``inputs`` whose changes mean a rebuild, the ``allowed_hosts`` its
    builds and runs may reach, and whether its check containers get the runner's test Podman,
    ``test_podman``."""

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
    test_podman: bool = Field(
        default=False,
        description="Mount the runner's test Podman into check containers, for tests needing a"
        " real one; Orbit's only.",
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
        return check_host_names(hosts)


@dataclass(frozen=True)
class HabitatTable:
    """A config's parsed ``document`` and its ``[habitat]`` ``table``, empty if it has none."""

    document: dict[str, Any] = field(hash=False)
    table: dict[str, Any] = field(hash=False)


@dataclass(frozen=True)
class ConfigNotToml:
    """A config that isn't TOML, for the parser's ``error``."""

    error: str


@dataclass(frozen=True)
class HabitatNotTable:
    """A config's parsed ``document`` whose ``habitat`` is the ``value``, not a table."""

    document: dict[str, Any] = field(hash=False)
    value: object


type HabitatTableRead = HabitatTable | ConfigNotToml | HabitatNotTable
"""What reading a config's ``[habitat]`` table finds: the table, or why there's none."""


def read_habitat_table(config: str | None) -> HabitatTableRead:
    """The ``[habitat]`` table of ``config``, TOML text or none for no config; or that it isn't
    TOML, or that its ``habitat`` isn't a table."""
    try:
        document = tomllib.loads(config or "")
    except tomllib.TOMLDecodeError as exc:
        return ConfigNotToml(str(exc))
    habitat = document.get("habitat", {})
    if not isinstance(habitat, dict):
        return HabitatNotTable(document, habitat)
    return HabitatTable(document, habitat)


def check_host_names(hosts: tuple[str, ...]) -> tuple[str, ...]:
    """``hosts``, if each is a host name, without a scheme, port or path.

    Raises ``ValueError`` naming the first that isn't.
    """
    for host in hosts:
        if not is_host_name(host):
            raise ValueError(f"{host!r} isn't a host name, without a scheme, port or path")
    return hosts


class _UserConfig(BaseModel):
    """The parts of the user config orbit reads; the rest is left for later orbits."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    habitats: HabitatSettings = HabitatSettings()


class _UserImages(BaseModel):
    """The user config's ``[images]``; the rest is read elsewhere."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    images: ImageSettings = ImageSettings()


def load_images(data: dict[str, Any]) -> ImageSettings:
    """The image settings in ``data``, a user config file's contents, over the defaults; its
    tables but ``[images]`` are ignored.

    Raises :class:`ConfigError` naming the key if ``[images]`` is invalid.
    """
    try:
        return _UserImages.model_validate(data).images
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc)) from None


ENABLED_REMOVED = (
    "habitats.enabled was removed: habitats are always on now; delete the key from your"
    " config.toml."
)
"""The config error for ``[habitats] enabled``, which orbit no longer takes."""


def load_habitats(data: dict[str, Any]) -> HabitatSettings:
    """The habitat settings in ``data``, a user config file's contents, over the defaults; its
    tables but ``[habitats]`` are ignored.

    Raises :class:`ConfigError` naming the key if ``[habitats]`` is invalid, and saying so, as
    :data:`ENABLED_REMOVED` does, if it sets ``enabled``.
    """
    habitats = data.get("habitats")
    if isinstance(habitats, Mapping) and "enabled" in habitats:
        raise ConfigError(ENABLED_REMOVED)
    try:
        return _UserConfig.model_validate(data).habitats
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc)) from None
