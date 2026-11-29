"""What the TUI tells the user as a batch finishes: the toast it shows."""

from orbit.protocol import BatchFinished
from orbit.tui.view.auto_end import Toast


def word_batch_finished(event: BatchFinished) -> Toast:
    """The toast saying the batch ``event`` names finished, with how many of its repositories
    are done, stuck and failed: news when none is stuck or failed, else a warning."""
    message = (
        f"Batch {event.name} finished: "
        f"{event.done} done, {event.stuck} stuck, {event.failed} failed."
    )
    return Toast(message, "warning" if event.stuck or event.failed else "information")
