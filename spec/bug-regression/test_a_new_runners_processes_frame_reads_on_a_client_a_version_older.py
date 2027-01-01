from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from orbit.agent.domain.runner_rules import (
    MAX_COMMAND_CHARACTERS,
    MAX_PID,
    MAX_START_TICKS,
    parse_process_stats,
)
from orbit.agent.external.runner_server import _build_processes_frame  # noqa: PLC2701
from orbit.agent.external.runner_wire import encode_frame


class _OlderClosed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class OlderWireProcess(_OlderClosed):
    pid: Annotated[int, Field(ge=1, le=MAX_PID)]
    start_ticks: Annotated[int, Field(ge=0, le=MAX_START_TICKS)]
    command: Annotated[str, Field(max_length=MAX_COMMAND_CHARACTERS)] = ""


class OlderProcessesFrame(_OlderClosed):
    frame: Literal["processes"] = "processes"
    processes: tuple[OlderWireProcess, ...]


def _stat_line(pid: int, name: str, parent: int, start_ticks: int) -> str:
    fields_before_start = " ".join(["0"] * 17)
    return f"{pid} ({name}) S {parent} {fields_before_start} {start_ticks} 0 0 0"


def _read_as_older_client(line: bytes) -> str:
    try:
        OlderProcessesFrame.model_validate_json(line, strict=False)
    except ValidationError as error:
        return str(error)
    return "read"


def test_a_new_runners_processes_frame_reads_on_a_client_a_version_older() -> None:
    listing = (
        f"1\n{_stat_line(1, 'catatonit', 0, 10)}\ncatatonit\n"
        f"7\n{_stat_line(7, 'sleep', 1, 4242)}\nsleep 100\n"
    )
    identities = parse_process_stats(listing)
    assert isinstance(identities, frozenset)

    line = encode_frame(_build_processes_frame(identities))

    assert _read_as_older_client(line) == "read"
