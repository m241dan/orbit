"""What the TUI tells the user as the auto depth's goal ends: the toast it shows."""

from dataclasses import dataclass
from typing import Literal

from orbit.protocol import (
    AUTO_DONE,
    AUTO_NOTHING_LANDED,
    AUTO_PHASE_CAP,
    AUTO_PLANNED_NOTHING,
    AutoEnded,
)
from orbit.tui.view.common import counted

ToastSeverity = Literal["information", "warning"]
"""How a toast shows: as news, or as a warning."""


@dataclass(frozen=True)
class Toast:
    """A toast saying ``message``, shown with ``severity``."""

    message: str
    severity: ToastSeverity


_STOPPED = {
    AUTO_PHASE_CAP: "Auto stopped after {phases}; send a message to carry on.",
    AUTO_NOTHING_LANDED: "Auto stopped: a phase landed nothing.",
    AUTO_PLANNED_NOTHING: "Auto stopped: the planner planned nothing more.",
}
"""The toast's wording for each way auto stops, by outcome."""

_STOPPED_OTHERWISE = "Auto stopped."
"""The toast's wording for a way of stopping a newer backend names that this TUI doesn't know."""


def word_auto_ended(event: AutoEnded) -> Toast:
    """The toast saying the auto depth's goal ended as ``event`` says: news that it's done, with
    the planner's summary, or a warning that auto stopped and why."""
    phases = counted(event.phases, "phase")
    if event.outcome == AUTO_DONE:
        said = f"Auto: the goal is done after {phases}."
        return Toast(f"{said}\n{event.summary}" if event.summary else said, "information")
    wording = _STOPPED.get(event.outcome, _STOPPED_OTHERWISE)
    return Toast(wording.format(phases=phases), "warning")
