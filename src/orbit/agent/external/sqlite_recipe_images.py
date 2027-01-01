import json
import sqlite3
from collections.abc import Collection
from typing import Any

from pydantic import TypeAdapter, ValidationError

from orbit.agent.domain.recipes import RecipeImage
from orbit.agent.external.sqlite_habitats import VERIFY_STEPS
from orbit.agent.external.sqlite_schema import transaction

_COLUMNS = (
    "name",
    "habitat_digest",
    "slice_digest",
    "allowed_hosts",
    "proof_id",
    "session_id",
    "task_id",
    "files",
    "base_recipe",
    "dockerfile_path",
    "target",
    "verify",
)
_JSON_COLUMNS = frozenset({"allowed_hosts", "files", "verify"})
_IMAGE = TypeAdapter(RecipeImage)


class UndecodableRecipeImage(Exception):
    def __init__(self, name: str, error: ValueError) -> None:
        super().__init__(f"the image of the recipe {name} isn't a valid record: {error}")


def save(connection: sqlite3.Connection, workspace_id: str, image: RecipeImage) -> None:
    """Keep ``image`` as the workspace ``workspace_id``'s newest, in place of the one kept for the
    same recipe."""
    with transaction(connection):
        connection.execute(
            "DELETE FROM recipe_images WHERE workspace_id = ? AND name = ?",
            (workspace_id, image.name),
        )
        connection.execute(
            f"INSERT INTO recipe_images (workspace_id, {', '.join(_COLUMNS)})"
            f" VALUES (?, {', '.join('?' for _ in _COLUMNS)})",
            (workspace_id, *_encode(image)),
        )


def delete(connection: sqlite3.Connection, workspace_id: str, names: Collection[str]) -> None:
    """Delete the workspace ``workspace_id``'s images of the recipes ``names``."""
    with transaction(connection):
        connection.executemany(
            "DELETE FROM recipe_images WHERE workspace_id = ? AND name = ?",
            [(workspace_id, name) for name in names],
        )


def list_images(connection: sqlite3.Connection, workspace_id: str) -> list[RecipeImage]:
    """The workspace ``workspace_id``'s recipe images, oldest kept first. Raises
    :class:`UndecodableRecipeImage` if a row isn't a valid one."""
    rows = connection.execute(
        f"SELECT {', '.join(_COLUMNS)} FROM recipe_images WHERE workspace_id = ? ORDER BY id",
        (workspace_id,),
    ).fetchall()
    return [_decode(dict(zip(_COLUMNS, row, strict=True))) for row in rows]


def _encode(image: RecipeImage) -> tuple[object, ...]:
    return (
        image.name,
        image.habitat_digest,
        image.slice_digest,
        json.dumps(list(image.allowed_hosts)),
        image.proof_id,
        image.session_id,
        image.task_id,
        json.dumps(dict(image.files)),
        image.base_recipe,
        image.dockerfile_path,
        image.target,
        None if image.verify is None else VERIFY_STEPS.dump_json(image.verify).decode(),
    )


def _decode(row: dict[str, Any]) -> RecipeImage:
    try:
        fields = {
            column: json.loads(value) if column in _JSON_COLUMNS and value is not None else value
            for column, value in row.items()
        }
        return _IMAGE.validate_python(fields)
    except (json.JSONDecodeError, ValidationError) as error:
        raise UndecodableRecipeImage(str(row["name"]), error) from error
