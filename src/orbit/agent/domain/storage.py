from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from orbit.agent.domain.config_errors import load_section
from orbit.protocol import Event
from orbit.wording import keep_ends


class StorageSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    tool_output_kb: int = Field(
        default=64,
        ge=0,
        description="The longest text field, in KB, a stored event keeps whole; 0 keeps every one.",
    )
    session_log_mb: int = Field(
        default=200,
        ge=0,
        description="The most of a session's event log kept, in MB; 0 keeps all of it.",
    )

    @property
    def tool_output_bytes(self) -> int:
        return self.tool_output_kb * 1024

    @property
    def session_log_bytes(self) -> int:
        return self.session_log_mb * 1024 * 1024


def trim_target(limit_bytes: int) -> int:
    return limit_bytes * 9 // 10


def load_storage(data: dict[str, Any]) -> StorageSettings:
    """Raises :class:`ConfigError` naming the key if ``[storage]`` is invalid."""
    return load_section(data, "storage", StorageSettings)


def cut_fields(event: Event, limit_bytes: int) -> Event:
    if limit_bytes == 0:
        return event
    cut: Event = _cut(event, limit_bytes)
    return cut


def _cut(value: Any, limit: int) -> Any:
    if isinstance(value, str):
        return _cut_text(value, limit)
    if isinstance(value, BaseModel):
        return _cut_model(value, limit)
    return _cut_items(value, limit)


def _cut_model(model: BaseModel, limit: int) -> BaseModel:
    fields = {name: getattr(model, name) for name in type(model).model_fields}
    cut = {name: _cut(field, limit) for name, field in fields.items()}
    changed = {name: field for name, field in cut.items() if field is not fields[name]}
    return model.model_copy(update=changed) if changed else model


def _cut_items(value: Any, limit: int) -> Any:
    if isinstance(value, dict):
        return {key: _cut(item, limit) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return _cut_sequence(value, limit)
    return value


def _cut_sequence(value: list[Any] | tuple[Any, ...], limit: int) -> list[Any] | tuple[Any, ...]:
    items = [_cut(item, limit) for item in value]
    same = all(new is old for new, old in zip(items, value, strict=True))
    return value if same else type(value)(items)


def _cut_text(text: str, limit: int) -> str:
    return keep_ends(text, limit, "tool_output_kb")
