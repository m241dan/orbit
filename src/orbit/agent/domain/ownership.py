from pydantic import BaseModel, ConfigDict, Field, ValidationError

OWNED_NOTE = "This orbit now owns the repository; queued work is running."


class WorkspaceOwner(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True)

    pid: int | None = Field(default=None, gt=0)
    url: str | None = None

    @property
    def described(self) -> str:
        if self.url is not None:
            return f"an orbit serve at {self.url}"
        if self.pid is not None:
            return f"an orbit-tui chat, pid {self.pid}"
        return "another orbit"


def owner_text(owner: WorkspaceOwner) -> str:
    return owner.model_dump_json(exclude_none=True) + "\n"


def parse_owner(text: str) -> WorkspaceOwner:
    try:
        return WorkspaceOwner.model_validate_json(text)
    except ValidationError:
        return WorkspaceOwner()


def read_only_note(owner: WorkspaceOwner) -> str:
    return (
        f"Read-only: {owner.described} owns this repository. Tasks you run are queued until this"
        " orbit owns it."
    )


def queued_dropped_note(count: int) -> str:
    if count == 1:
        return "Switched sessions: 1 queued command was dropped. Ask for it again in this session."
    return (
        f"Switched sessions: {count} queued commands were dropped. Ask for them again in this"
        " session."
    )
