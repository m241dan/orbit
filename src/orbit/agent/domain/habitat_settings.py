import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, Strict, field_validator

from orbit.agent.domain.checks import check_relative_paths
from orbit.agent.domain.config_errors import ConfigError, load_section
from orbit.agent.domain.containers import ENV_NAME
from orbit.agent.domain.hosts import (
    HIGHEST_PORT,
    is_host_name,
    is_host_or_address,
    parse_address,
)
from orbit.agent.domain.memory import (
    Memory,
    MemoryGate,
    MemorySizes,
    choose_memory_line,
    convert_megabytes,
)

_REGISTRY = re.compile(r"(?P<host>[^:/]+)(:(?P<port>[0-9]{1,5}))?(?P<path>(/[A-Za-z0-9._-]+)*)")
_UNIX_SCHEME = "unix://"

type NetworkMode = Literal["open", "allow-list", "mirrors-only"]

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

DEFAULT_MEMORY_MB = 4096

DEFAULT_AGENT_MEMORY_MB = 1024

DEFAULT_READER_MEMORY_MB = 512

DEFAULT_MEMORY_SIZES = MemorySizes(
    pod=convert_megabytes(DEFAULT_MEMORY_MB),
    agent=convert_megabytes(DEFAULT_AGENT_MEMORY_MB),
    reader=convert_megabytes(DEFAULT_READER_MEMORY_MB),
)


class HabitatSettings(BaseModel):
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
        description="The image of none, read and write roles, the habitat builder, and exempt roles"
        " before a proof.",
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
        description="The memory limit of each check's container and of a shell-level turn's, in"
        " MB; 0 for none.",
    )
    agent_memory_mb: int = Field(
        default=DEFAULT_AGENT_MEMORY_MB,
        ge=0,
        description="The memory limit of a write-level turn's container, in MB; 0 for none.",
    )
    reader_memory_mb: int = Field(
        default=DEFAULT_READER_MEMORY_MB,
        ge=0,
        description="The memory limit of a none- or read-level turn's container, in MB; 0 for"
        " none.",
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
    pod_commands: tuple[str, ...] = Field(
        default=(),
        strict=False,
        description="The workspaces, by id, running commands in Forge pods; listing any keeps room"
        " for one.",
    )
    local_pods: int | None = Field(
        default=None,
        ge=1,
        description="The most Forge pods, commands and checks alike, running at once here; unset,"
        " as memory allows.",
    )

    @field_validator("mcp_listen")
    @classmethod
    def _check_listen(cls, listen: str) -> str:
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
            if ENV_NAME.fullmatch(name) is None:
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
    """Raises :class:`ValueError` naming the first of ``registries`` that isn't
    ``host[:port][/path]``."""
    for registry in registries:
        if not is_registry_name(registry):
            raise ValueError(
                f"{registry!r} isn't a registry: a host name with an optional port and path,"
                " without a scheme"
            )
    return registries


def is_registry_name(registry: str) -> bool:
    parts = _REGISTRY.fullmatch(registry)
    if parts is None or not is_host_name(parts["host"]):
        return False
    port = parts["port"]
    return port is None or 1 <= int(port) <= HIGHEST_PORT


def find_memory_sizes(settings: HabitatSettings) -> MemorySizes:
    return MemorySizes(
        pod=_convert_limit(settings.memory_mb),
        agent=_convert_limit(settings.agent_memory_mb),
        reader=_convert_limit(settings.reader_memory_mb),
    )


def find_memory_gate(settings: HabitatSettings) -> MemoryGate:
    return MemoryGate(
        choose_memory_line(settings.pod_commands), find_memory_sizes(settings), settings.local_pods
    )


def _convert_limit(megabytes: int) -> Memory | None:
    return convert_megabytes(megabytes) if megabytes else None


def find_runner_socket(runner: str) -> str:
    return runner.removeprefix(_UNIX_SCHEME)


def word_no_runner(socket: str) -> str:
    return (
        f"No orbit runner answers at {socket}. Start one (podman-compose up -d runner, or orbit"
        f" runner --socket {socket} …) and try again."
    )


class HabitatConfig(BaseModel):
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
    check_tmp_mb: int | None = Field(
        default=None,
        strict=True,
        gt=0,
        description="The size, in MB, of an in-memory /tmp in check containers; it counts towards"
        " [habitats] memory_mb.",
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


def check_tmp_size(config: HabitatConfig | None, settings: HabitatSettings) -> None:
    """Raises :class:`ConfigError` naming both keys when ``config``'s in-memory /tmp isn't below
    ``settings``' memory limit."""
    tmp_mb = None if config is None else config.check_tmp_mb
    if tmp_mb is None or not settings.memory_mb or tmp_mb < settings.memory_mb:
        return
    raise ConfigError(
        f"habitat.check_tmp_mb: {tmp_mb} MB isn't below habitats.memory_mb,"
        f" {settings.memory_mb} MB, the memory limit the checks run with; files in the in-memory"
        " /tmp count towards it"
    )


@dataclass(frozen=True)
class HabitatTable:
    document: dict[str, Any] = field(hash=False)
    table: dict[str, Any] = field(hash=False)


@dataclass(frozen=True)
class ConfigNotToml:
    error: str


@dataclass(frozen=True)
class HabitatNotTable:
    document: dict[str, Any] = field(hash=False)
    value: object


type HabitatTableRead = HabitatTable | ConfigNotToml | HabitatNotTable


def read_habitat_table(config: str | None) -> HabitatTableRead:
    try:
        document = tomllib.loads(config or "")
    except tomllib.TOMLDecodeError as exc:
        return ConfigNotToml(str(exc))
    habitat = document.get("habitat", {})
    if not isinstance(habitat, dict):
        return HabitatNotTable(document, habitat)
    return HabitatTable(document, habitat)


def check_host_names(hosts: tuple[str, ...]) -> tuple[str, ...]:
    """Raises :class:`ValueError` naming the first of ``hosts`` that isn't a host name."""
    for host in hosts:
        if not is_host_name(host):
            raise ValueError(f"{host!r} isn't a host name, without a scheme, port or path")
    return hosts


def load_images(data: dict[str, Any]) -> ImageSettings:
    """Raises :class:`ConfigError` naming the key when ``[images]`` is invalid."""
    return load_section(data, "images", ImageSettings)


ENABLED_REMOVED = (
    "habitats.enabled was removed: habitats are always on now; delete the key from your"
    " config.toml."
)


def load_habitats(data: dict[str, Any]) -> HabitatSettings:
    """Raises :class:`ConfigError` naming the key when ``[habitats]`` is invalid, and with
    :data:`ENABLED_REMOVED` when it sets ``enabled``."""
    habitats = data.get("habitats")
    if isinstance(habitats, Mapping) and "enabled" in habitats:
        raise ConfigError(ENABLED_REMOVED)
    return load_section(data, "habitats", HabitatSettings)
