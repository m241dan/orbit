"""The runner's Podman ``registries.conf.d`` drop-in, rendered from the user config's
``[images]``: each public registry's mirrors, and in ``mirrors-only`` the registries blocked.

It uses ``registries.conf`` version 2's keys alone: a ``[[registry]]`` table per registry, its
``location``, its ``blocked`` flag and its ``[[registry.mirror]]`` tables, each a ``location``
tried in order before the registry's own. Podman matches a ``[[registry]]`` by a prefix of the
image's name, the longest winning, and has no catch-all prefix, so ``mirrors-only`` blocks the
well-known public registries by name."""

from collections.abc import Iterable

from orbit.agent.domain.habitat_settings import ImageSettings, NetworkMode

DROP_IN_HEADER = (
    "# Orbit's registries, rendered from [images] in its user config as orbit serve starts;"
    " orbit replaces this file."
)
"""The comment the drop-in opens with."""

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
"""The public registries ``mirrors-only`` blocks unless ``[images]`` names them."""


def render_registries_conf(images: ImageSettings, mode: NetworkMode) -> str:
    """The drop-in for ``images``: a ``[[registry]]`` for each public registry with mirrors,
    its mirrors in order, and in ``mirrors-only`` ``mode`` one blocking each well-known public
    registry ``images`` doesn't name; just its header when there are none."""
    blocked = find_blocked_registries(images) if mode == "mirrors-only" else ()
    tables = [
        *(_render_mirrored(registry, mirrors) for registry, mirrors in images.mirrors.items()),
        *(_render_blocked(registry) for registry in blocked),
    ]
    return "\n\n".join([DROP_IN_HEADER, *tables]) + "\n"


def find_blocked_registries(images: ImageSettings) -> tuple[str, ...]:
    """The well-known public registries whose host no registry, mirror or Chainguard prefix in
    ``images`` is on, in :data:`WELL_KNOWN_REGISTRIES`' order."""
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
    """The host of ``location``, a registry with an optional port and path."""
    return location.split("/", 1)[0].split(":", 1)[0]


def _render_mirrored(registry: str, mirrors: Iterable[str]) -> str:
    """The ``[[registry]]`` table of ``registry`` with a ``[[registry.mirror]]`` for each of
    ``mirrors``, in order."""
    return "\n\n".join(
        [
            f"[[registry]]\nlocation = {_quote(registry)}",
            *(f"[[registry.mirror]]\nlocation = {_quote(mirror)}" for mirror in mirrors),
        ]
    )


def _render_blocked(registry: str) -> str:
    """The ``[[registry]]`` table blocking pulls from ``registry``."""
    return f"[[registry]]\nlocation = {_quote(registry)}\nblocked = true"


def _quote(text: str) -> str:
    """``text``, a registry ``[images]`` checked holds no control character, as a TOML basic
    string."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
