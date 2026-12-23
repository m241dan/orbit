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

_REQUIREMENTS_PREFIX = "requirements"
_REQUIREMENTS_SUFFIX = ".txt"

_DOCKERIGNORE = ".dockerignore"


def find_habitat_inputs(
    files: Collection[str],
    dockerfile_path: str | None,
    config: HabitatConfig | None,
    setup: Setup | None,
) -> frozenset[str]:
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
    return bool(find_habitat_inputs(changed, dockerfile_path, config, setup))


def _find_configured_inputs(config: HabitatConfig | None, setup: Setup | None) -> tuple[str, ...]:
    return (
        *(config.inputs if config is not None else ()),
        *(setup.watch if setup is not None else ()),
    )


def _find_dockerfile_paths(dockerfile_path: str | None) -> tuple[str, ...]:
    if dockerfile_path is None:
        return ()
    return (dockerfile_path, posixpath.join(posixpath.dirname(dockerfile_path), _DOCKERIGNORE))


def _is_input_name(name: str) -> bool:
    return name in HABITAT_INPUT_NAMES or (
        name.startswith(_REQUIREMENTS_PREFIX) and name.endswith(_REQUIREMENTS_SUFFIX)
    )


InputBaseline = Literal["proven", "landing"]

_PROVEN_FROM_INPUTS: frozenset[HabitatState] = frozenset({"proven", "stale"})


def choose_input_baseline(record: HabitatRecord) -> InputBaseline:
    return "proven" if record.state in _PROVEN_FROM_INPUTS else "landing"


def find_stale_inputs(
    record: HabitatRecord, before: Mapping[str, str], current: Mapping[str, str]
) -> tuple[str, ...]:
    """The input paths, sorted, whose blob ids in ``current`` differ from those of the baseline
    :func:`choose_input_baseline` chooses; ``before`` may be left empty when that's ``record``'s."""
    baseline = record.inputs if choose_input_baseline(record) == "proven" else before
    paths = baseline.keys() | current.keys()
    return tuple(sorted(path for path in paths if baseline.get(path) != current.get(path)))
