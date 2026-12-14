"""Habitat inputs: the files whose changes mean a habitat's rebuild, and which changed."""

import posixpath
from collections.abc import Collection, Mapping
from typing import Literal

from orbit.agent.domain.checks import Setup
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import HabitatRecord
from orbit.protocol import HabitatState

HABITAT_INPUT_NAMES: frozenset[str] = frozenset(
    (
        "uv.lock",
        "poetry.lock",
        "Pipfile.lock",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "Cargo.lock",
        "go.sum",
        "Gemfile.lock",
        "composer.lock",
        ".tool-versions",
        "mise.toml",
        "rust-toolchain",
        "rust-toolchain.toml",
        ".python-version",
        ".nvmrc",
        "Containerfile",
        "Dockerfile",
    )
)
"""The names of the lockfiles, tool versions and Dockerfiles, at any depth, whose changes mean
a habitat's rebuild, beside the ``requirements*.txt`` files."""

_REQUIREMENTS_PREFIX = "requirements"
_REQUIREMENTS_SUFFIX = ".txt"

_DOCKERIGNORE = ".dockerignore"


def find_habitat_inputs(
    files: Collection[str],
    dockerfile_path: str | None,
    config: HabitatConfig | None,
    setup: Setup | None,
) -> frozenset[str]:
    """The habitat's inputs among ``files``, those tracked at the base commit: its Dockerfile,
    ``dockerfile_path``, the ``.dockerignore`` at the root and beside it, ``config``'s
    ``inputs``, ``setup``'s ``watch`` paths, and every file named as :func:`_is_input_name` says.
    Configured paths are normalized first, so ``./tools/x.sh`` names the git path
    ``tools/x.sh``."""
    named = {
        posixpath.normpath(path)
        for path in (
            _DOCKERIGNORE,
            *_find_dockerfile_paths(dockerfile_path),
            *_find_configured_inputs(config, setup),
        )
    }
    return frozenset(
        path for path in files if path in named or _is_input_name(posixpath.basename(path))
    )


def can_change_habitat_inputs(
    changed: Collection[str],
    dockerfile_path: str | None,
    config: HabitatConfig | None,
    setup: Setup | None,
) -> bool:
    """Whether any of the paths ``changed`` could be an input of the habitat built from
    ``dockerfile_path`` with ``config`` and ``setup``, as :func:`find_habitat_inputs` would
    find it were it tracked; if none could, the inputs are as they were, and need no
    listing."""
    return bool(find_habitat_inputs(changed, dockerfile_path, config, setup))


def _find_configured_inputs(config: HabitatConfig | None, setup: Setup | None) -> tuple[str, ...]:
    """The paths, as configured, of ``config``'s ``inputs`` and ``setup``'s ``watch``."""
    return (
        *(config.inputs if config is not None else ()),
        *(setup.watch if setup is not None else ()),
    )


def _find_dockerfile_paths(dockerfile_path: str | None) -> tuple[str, ...]:
    """The Dockerfile ``dockerfile_path`` and the ``.dockerignore`` beside it, if there is
    one."""
    if dockerfile_path is None:
        return ()
    return (dockerfile_path, posixpath.join(posixpath.dirname(dockerfile_path), _DOCKERIGNORE))


def _is_input_name(name: str) -> bool:
    """Whether a file called ``name`` is a habitat input wherever it is: one of
    :data:`HABITAT_INPUT_NAMES`, or a ``requirements*.txt``."""
    return name in HABITAT_INPUT_NAMES or (
        name.startswith(_REQUIREMENTS_PREFIX) and name.endswith(_REQUIREMENTS_SUFFIX)
    )


InputBaseline = Literal["proven", "landing"]
"""What a landing's inputs are compared with to tell whether a habitat went stale: the inputs it
was ``proven`` from, or those at the base before the ``landing``, the landing's own change."""

_PROVEN_FROM_INPUTS: frozenset[HabitatState] = frozenset({"proven", "stale"})
"""The states of a habitat whose record's inputs are those it was proven from and runs on."""


def choose_input_baseline(record: HabitatRecord) -> InputBaseline:
    """What a landing's inputs are compared with for ``record``: the inputs it was proven from
    while it's proven or stale; else, as a broken, never built or mid-build habitat isn't
    running on its record's inputs, the inputs before the landing, so only the landing's own
    change of them counts."""
    return "proven" if record.state in _PROVEN_FROM_INPUTS else "landing"


def find_stale_inputs(
    record: HabitatRecord, before: Mapping[str, str], current: Mapping[str, str]
) -> tuple[str, ...]:
    """The input paths, sorted, that make ``record``'s habitat stale after a landing: those
    whose blob id in ``current``, the inputs at the new base by path, differs from the one
    :func:`choose_input_baseline` chooses, ``record``'s own or ``before``'s, the inputs before
    the landing, those added or removed included. ``before`` is unused, and may be left empty,
    when ``record``'s own are chosen."""
    baseline = record.inputs if choose_input_baseline(record) == "proven" else before
    paths = baseline.keys() | current.keys()
    return tuple(sorted(path for path in paths if baseline.get(path) != current.get(path)))
