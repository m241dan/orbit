import hashlib
import tomllib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

import tomlkit
from tomlkit.exceptions import ParseError

from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.habitat_proposals import DOCKERIGNORE, carry_key
from orbit.agent.domain.habitat_settings import HabitatTable, read_habitat_table
from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.habitats import (
    HabitatRecord,
    find_dockerfile,
    find_proven_slice,
    list_dockerfile_candidates,
    read_configured_dockerfile,
)
from orbit.agent.domain.step_images import StepsRefused
from orbit.agent.domain.tools import NEEDS_HABITAT
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal

RECIPE_KEYS = ("dockerfile", "target", "inputs")

UNREADABLE_CONFIG = "unreadable"

MAX_RECIPE_BYTES = 1_000_000

UNPROVEN_RECIPE = (
    "Orbit has proven no habitat for the recipe this work carries: its Dockerfile, .dockerignore"
    f" or [habitat] keys differ from the base's. Ask for what you need with {NEEDS_HABITAT}"
    " rather than changing the recipe yourself."
)


@dataclass(frozen=True)
class Recipe:
    """The files a tree builds its habitat from: the Dockerfile detection finds and its text,
    ``.dockerignore``'s text, and each of :data:`RECIPE_KEYS` ``[habitat]`` sets, written out
    the same whatever its tables' order."""

    dockerfile_path: str | None
    dockerfile: str | None
    dockerignore: str | None
    keys: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class RecipeImage:
    """The habitat proven for the recipe ``name``, asked for by the task ``task_id`` of the
    session ``session_id``, with the recipe's ``files`` as its proposal wrote them over the base,
    a path mapped to ``None`` deleted."""

    name: str
    habitat_digest: str
    slice_digest: str
    allowed_hosts: tuple[str, ...]
    proof_id: int | None
    session_id: str
    task_id: str
    files: Mapping[str, str | None] = field(hash=False)


@dataclass(frozen=True)
class RecipeAsker:
    session_id: str
    task_id: str


def list_recipe_paths(config: str | None) -> tuple[str, ...]:
    """The paths a tree's recipe is read from, given its ``config``: the config itself,
    ``.dockerignore`` and every Dockerfile detection may find under it."""
    dockerfiles = list_dockerfile_candidates((read_configured_dockerfile(config),))
    return tuple(sorted({CONFIG_PATH, DOCKERIGNORE, *dockerfiles}))


def read_recipe(files: Mapping[str, str | None]) -> Recipe:
    """The recipe of a tree holding ``files``, read at :func:`list_recipe_paths`, a path absent
    or mapped to ``None`` not in the tree."""
    config = files.get(CONFIG_PATH)
    present = frozenset(path for path, text in files.items() if text is not None)
    path = find_dockerfile(present, read_configured_dockerfile(config))
    return Recipe(
        path,
        None if path is None else _strip(files.get(path)),
        _strip(files.get(DOCKERIGNORE)),
        _read_keys(config),
    )


def _strip(text: str | None) -> str | None:
    return None if text is None else text.strip()


def _read_keys(config: str | None) -> tuple[tuple[str, str], ...]:
    habitat = read_habitat_table(config)
    if not isinstance(habitat, HabitatTable):
        return (("habitat", UNREADABLE_CONFIG),)
    table = habitat.table
    return tuple((key, repr(_order(table[key]))) for key in RECIPE_KEYS if key in table)


def _order(value: object) -> object:
    if isinstance(value, dict):
        return tuple(sorted((str(key), _order(item)) for key, item in value.items()))
    if isinstance(value, list):
        return tuple(_order(item) for item in value)
    return value


def name_recipe(recipe: Recipe) -> str:
    """A name only ``recipe``, and a recipe equal to it, has."""
    text = repr((recipe.dockerfile_path, recipe.dockerfile, recipe.dockerignore, recipe.keys))
    return f"recipe:{hashlib.sha256(text.encode()).hexdigest()}"


def choose_work_image(
    work_recipe: Recipe,
    base_recipe: Recipe,
    record: HabitatRecord | None,
    recipe_images: Sequence[RecipeImage],
) -> str | StepsRefused:
    """The slice work carrying ``work_recipe`` runs on: the repository's, ``record``'s, while it's
    the base's recipe, else the one proven for it among ``recipe_images``."""
    if work_recipe == base_recipe:
        proven_slice = find_proven_slice(record)
        return proven_slice or StepsRefused(word_work_refusal(HABITAT_NOT_READY))
    name = name_recipe(work_recipe)
    found = next((image for image in reversed(recipe_images) if image.name == name), None)
    return StepsRefused(UNPROVEN_RECIPE) if found is None else found.slice_digest


def choose_recipe_asker(
    workspace_id: str,
    pod_commands: Collection[str],
    record: HabitatRecord | None,
    wait: tuple[str, HabitatWait | None],
) -> RecipeAsker | None:
    """The task a proven proposal is kept for, rather than landed: the one whose run the session
    ``wait`` names pauses for, in a workspace ``pod_commands`` lists, while the repository's own
    habitat is proven."""
    session_id, waiting = wait
    if workspace_id not in pod_commands or record is None or record.state != "proven":
        return None
    if waiting is None or waiting.state != "paused":
        return None
    return RecipeAsker(session_id, waiting.task_id)


def find_task_image(
    recipe_images: Sequence[RecipeImage], session_id: str, task_id: str
) -> RecipeImage | None:
    return next(
        (
            image
            for image in reversed(recipe_images)
            if (image.session_id, image.task_id) == (session_id, task_id)
        ),
        None,
    )


def keep_recipe_image(
    recipe_images: Sequence[RecipeImage], image: RecipeImage
) -> tuple[RecipeImage, ...]:
    """``recipe_images`` with ``image`` newest, in place of one proven for the same recipe."""
    return (*(each for each in recipe_images if each.name != image.name), image)


def list_recipe_digests(recipe_images: Sequence[RecipeImage]) -> frozenset[str]:
    return frozenset(
        digest for image in recipe_images for digest in (image.habitat_digest, image.slice_digest)
    )


def carry_recipe_files(
    files: Mapping[str, str | None], work_config: str | None
) -> dict[str, str | None]:
    """The recipe ``files`` to write into work whose config is ``work_config``: each as it is,
    but for the config, which keeps the work's own text with only the recipe's
    :data:`RECIPE_KEYS` set as the recipe has them."""
    if CONFIG_PATH not in files:
        return dict(files)
    return {**files, CONFIG_PATH: _carry_keys(files[CONFIG_PATH], work_config)}


def _carry_keys(recipe_config: str | None, work_config: str | None) -> str | None:
    if recipe_config is None:
        return None
    try:
        return _set_keys(tomlkit.parse(work_config or ""), tomllib.loads(recipe_config))
    except ParseError, tomllib.TOMLDecodeError:
        return recipe_config


def _set_keys(document: tomlkit.TOMLDocument, source: dict[str, object]) -> str:
    for key in _list_carried(document, source):
        carry_key(document, ("habitat", key), source)
    text = document.as_string()
    return text if not text or text.endswith("\n") else f"{text}\n"


def _list_carried(document: Mapping[str, object], source: Mapping[str, object]) -> list[str]:
    named = {*_list_keys(document.get("habitat")), *_list_keys(source.get("habitat"))}
    return [key for key in RECIPE_KEYS if key in named]


def _list_keys(table: object) -> tuple[str, ...]:
    return tuple(table) if isinstance(table, dict) else ()
