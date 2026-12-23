from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from orbit.agent.domain.habitat_settings import ImageSettings, NetworkMode, check_registry_names

DROP_IN_HEADER = (
    "# Orbit's registries, rendered from [images] in its user config as orbit serve starts;"
    " orbit replaces this file."
)

WELL_KNOWN_REGISTRIES = (
    "docker.io",
    "quay.io",
    "ghcr.io",
    "gcr.io",
    "registry.k8s.io",
    "mcr.microsoft.com",
    "public.ecr.aws",
    "cgr.dev",
)


@dataclass(frozen=True)
class RegistryPlan:
    mirrors: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    blocked: tuple[str, ...] = ()


def build_registry_plan(images: ImageSettings, mode: NetworkMode) -> RegistryPlan:
    blocked = find_blocked_registries(images) if mode == "mirrors-only" else ()
    return RegistryPlan(dict(images.mirrors), blocked)


def check_registry_plan(plan: RegistryPlan) -> RegistryPlan:
    """Raises ``ValueError`` naming the first registry or mirror in ``plan`` that isn't
    ``host[:port][/path]``, without a scheme."""
    check_registry_names(
        (
            *(name for registry, mirrors in plan.mirrors.items() for name in (registry, *mirrors)),
            *plan.blocked,
        )
    )
    return plan


def render_registry_plan(plan: RegistryPlan) -> str:
    tables = [
        *(_render_mirrored(registry, mirrors) for registry, mirrors in plan.mirrors.items()),
        *(_render_blocked(registry) for registry in plan.blocked),
    ]
    return "\n\n".join([DROP_IN_HEADER, *tables]) + "\n"


def find_blocked_registries(images: ImageSettings) -> tuple[str, ...]:
    named = {
        _find_host(location)
        for location in (
            *images.mirrors,
            *(mirror for mirrors in images.mirrors.values() for mirror in mirrors),
            *images.chainguard,
        )
    }
    return tuple(registry for registry in WELL_KNOWN_REGISTRIES if registry not in named)


def _find_host(location: str) -> str:
    return location.split("/", 1)[0].split(":", 1)[0]


def _render_mirrored(registry: str, mirrors: Iterable[str]) -> str:
    return "\n\n".join(
        [
            f"[[registry]]\nlocation = {_quote(registry)}",
            *(f"[[registry.mirror]]\nlocation = {_quote(mirror)}" for mirror in mirrors),
        ]
    )


def _render_blocked(registry: str) -> str:
    return f"[[registry]]\nlocation = {_quote(registry)}\nblocked = true"


def _quote(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
