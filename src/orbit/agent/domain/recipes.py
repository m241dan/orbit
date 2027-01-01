import hashlib
import tomllib
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal

import tomlkit
from tomlkit.exceptions import ParseError

from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.command_places import is_pod_workspace
from orbit.agent.domain.fix_chains import list_fixed_chain
from orbit.agent.domain.habitat_proposals import DOCKERIGNORE, carry_key
from orbit.agent.domain.habitat_settings import HabitatTable, read_habitat_table
from orbit.agent.domain.habitat_waits import HabitatNeed, HabitatWait
from orbit.agent.domain.habitats import (
    HabitatRecord,
    ProvenBuild,
    find_dockerfile,
    find_proven_slice,
    list_dockerfile_candidates,
    prove,
    read_configured_dockerfile,
)
from orbit.agent.domain.step_images import StepsRefused
from orbit.agent.domain.tools import NEEDS_HABITAT
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import TaskState
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal
from orbit.wording import CUT_MARK, keep_head

RECIPE_KEYS = ("dockerfile", "target", "inputs")

UNREADABLE_CONFIG = "unreadable"

MAX_RECIPE_BYTES = 1_000_000

MAX_REBASE_CHARACTERS = 20_000

REBASE_NEEDS = ("its recipe rebased onto the base's new recipe",)

HeldWorkStep = Literal["land_or_rebase", "land_unmoved", "wait"]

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
    a path mapped to ``None`` deleted, the name of the base's recipe it was proven over,
    ``base_recipe``, and the ``dockerfile_path``, ``target`` and confirmed ``verify`` steps the
    repository's record takes when it lands, ``verify`` none for an image kept before images kept
    their steps."""

    name: str
    habitat_digest: str
    slice_digest: str
    allowed_hosts: tuple[str, ...]
    proof_id: int | None
    session_id: str
    task_id: str
    files: Mapping[str, str | None] = field(hash=False)
    base_recipe: str
    dockerfile_path: str | None
    target: str | None
    verify: tuple[VerificationStep, ...] | None = None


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
    ``base_recipe``, the recipe of the commit the work shares with the base, else the one proven
    for it among ``recipe_images``."""
    if work_recipe == base_recipe:
        proven_slice = find_proven_slice(record)
        return proven_slice or StepsRefused(word_work_refusal(HABITAT_NOT_READY))
    name = name_recipe(work_recipe)
    found = _find_newest(recipe_images, lambda image: image.name == name)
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
    if (
        not is_pod_workspace(workspace_id, pod_commands)
        or record is None
        or record.state != "proven"
    ):
        return None
    if waiting is None or waiting.state != "paused":
        return None
    return RecipeAsker(session_id, waiting.task_id)


def find_task_image(
    recipe_images: Sequence[RecipeImage], session_id: str, task_id: str
) -> RecipeImage | None:
    return _find_newest(
        recipe_images, lambda image: (image.session_id, image.task_id) == (session_id, task_id)
    )


def keep_recipe_image(
    recipe_images: Sequence[RecipeImage], image: RecipeImage
) -> tuple[RecipeImage, ...]:
    """``recipe_images`` with ``image`` newest, in place of one proven for the same recipe."""
    return (*(each for each in recipe_images if each.name != image.name), image)


def list_recipe_carriers(
    task_ids: Collection[str], find: Callable[[str], TaskState | None]
) -> frozenset[str]:
    """The ids of the tasks whose images the tasks ``task_ids`` carry: each of them, and every
    task up its chain of fixes to the root, those removed from the board included, as a fix runs
    on the work of the task it fixes."""
    return frozenset(
        carrier for task_id in task_ids for carrier in (task_id, *_list_chain(task_id, find))
    )


def _list_chain(task_id: str, find: Callable[[str], TaskState | None]) -> tuple[str, ...]:
    chain = list_fixed_chain(task_id, find)
    states = (state for state in map(find, chain) if state is not None)
    return (*chain, *(removed for state in states for removed in state.fixes_removed))


def list_task_images(
    recipe_images: Sequence[RecipeImage], session_id: str, task_ids: Collection[str]
) -> tuple[RecipeImage, ...]:
    return tuple(
        image
        for image in recipe_images
        if image.session_id == session_id and image.task_id in task_ids
    )


def list_landable_recipes(task_images: Sequence[RecipeImage], base: Recipe) -> frozenset[str]:
    """The names of the recipes among ``task_images`` a landing onto a base whose recipe is
    ``base`` may carry: those proven over that same recipe."""
    base_name = name_recipe(base)
    return frozenset(image.name for image in task_images if image.base_recipe == base_name)


def find_moved_image(
    task_images: Sequence[RecipeImage], work: Recipe, base: Recipe
) -> RecipeImage | None:
    """The image among ``task_images`` proven for ``work``'s recipe over a base whose recipe has
    since changed from it to ``base``; none while the work carries the base's recipe, or one it
    may land with."""
    if work == base:
        return None
    work_name, base_name = name_recipe(work), name_recipe(base)
    return _find_newest(
        task_images, lambda image: image.name == work_name and image.base_recipe != base_name
    )


def find_landed_image(recipe_images: Sequence[RecipeImage], base: Recipe) -> RecipeImage | None:
    """The image proven for ``base``, the recipe a landing left on the base."""
    name = name_recipe(base)
    return _find_newest(recipe_images, lambda image: image.name == name)


def _find_newest(
    images: Sequence[RecipeImage], is_wanted: Callable[[RecipeImage], bool]
) -> RecipeImage | None:
    return next((image for image in reversed(images) if is_wanted(image)), None)


def is_new_to_record(record: HabitatRecord, image: RecipeImage) -> bool:
    """Whether the landed ``image`` tells ``record`` something it lacks, and must be taken into it:
    another slice, verify steps confirmed with it other than ``record``'s, or other hosts."""
    return (
        image.slice_digest != record.slice_digest
        or (image.verify is not None and image.verify != record.verify)
        or image.allowed_hosts != record.allowed_hosts
    )


def take_recipe_image(
    record: HabitatRecord, image: RecipeImage, landed: tuple[str, Mapping[str, str]], now: datetime
) -> HabitatRecord:
    """``record`` proven with ``image``, which landed at the commit and with the inputs of
    ``landed``, as a landed proposal's is, with the verify steps confirmed with ``image``, or
    ``record``'s for an image kept without them."""
    commit, inputs = landed
    verify = record.verify if image.verify is None else image.verify
    candidate = replace(
        record,
        source="builder",
        dockerfile_path=image.dockerfile_path,
        target=image.target,
        allowed_hosts=image.allowed_hosts,
        verify=verify,
    )
    build = ProvenBuild(image.habitat_digest, image.slice_digest, commit, inputs, verify)
    return prove(candidate, build, now)


def list_ended_images(
    recipe_images: Sequence[RecipeImage], session_id: str, live: Collection[str]
) -> tuple[RecipeImage, ...]:
    """The images of the session ``session_id`` whose task has ended, as its id isn't among the
    ``live`` ones; another session's are left to it."""
    return tuple(
        image
        for image in recipe_images
        if image.session_id == session_id and image.task_id not in live
    )


def drop_recipe_images(
    recipe_images: Sequence[RecipeImage], names: Collection[str]
) -> tuple[RecipeImage, ...]:
    return tuple(image for image in recipe_images if image.name not in names)


def is_waiting_for_rebase(wait: HabitatWait | None) -> bool:
    """Whether ``wait`` is a task's, waiting for the forge smith to rebase its proven recipe onto
    the base's new recipe."""
    return wait is not None and wait.needs == REBASE_NEEDS


def choose_held_work_step(wait: HabitatWait | None) -> HeldWorkStep:
    """What work held in the coder's tree may do while the session keeps ``wait``: land, or ask
    for the rebase of a recipe whose base moved, with no wait kept; land only when no recipe
    moved while another task's wait is kept, its ask waiting for that wait to clear; and wait
    while a task waits for its rebase."""
    if wait is None:
        return "land_or_rebase"
    return "wait" if is_waiting_for_rebase(wait) else "land_unmoved"


def make_rebase_need(image: RecipeImage) -> HabitatNeed:
    """What a task whose proven recipe, ``image``'s, can't land over the base's new recipe waits
    for."""
    reason = (
        "The habitat recipe Orbit proved for this task was proven over an earlier base; the base's"
        " recipe has changed since, so the forge smith rebases it."
    )
    return HabitatNeed(REBASE_NEEDS, reason, word_recipe_files(image.files))


def word_recipe_files(files: Mapping[str, str | None]) -> str:
    text = "\n\n".join(_word_recipe_file(path, files[path]) for path in sorted(files))
    return keep_head(text, MAX_REBASE_CHARACTERS, CUT_MARK)


def _word_recipe_file(path: str, text: str | None) -> str:
    return f"{path}: deleted" if text is None else f"{path}:\n```\n{text.rstrip()}\n```"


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
