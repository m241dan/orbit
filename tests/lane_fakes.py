import asyncio
from collections.abc import Callable

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.reviews import LandingReview, ReviewLimits, ReviewPlanner, WaitingReview
from orbit.agent.domain.roles import Role
from orbit.agent.domain.usage_limits import RuntimeStop
from orbit.execution import ignore_change
from orbit.protocol import Event, TaskChanged, TaskListChanged, TaskSpec, TaskState
from orbit.tracing import Span
from tests.agent_fakes import ROLES, review_hooks_for

SECURITY = Role(instructions="Audit the code.", verify=False, lane="security", workspace="snapshot")
WITH_SECURITY = {**ROLES, "security": SECURITY}


def audit(prompt: str = "Audit it.") -> TaskSpec:
    return TaskSpec(prompt=prompt, role="security")


def running(event: Event) -> bool:
    match event:
        case TaskListChanged(changed=changed):
            return any(t.status == "running" for t in changed)
        case TaskChanged(task=task):
            return task.status == "running"
        case _:
            return False


class Hearing(ReviewLane):
    """A review lane on :attr:`tasks` that notes how it hears each task ended, as which state,
    the concerns each landed task came with in :attr:`concerns`, and whether its review was
    booked as it waited in :attr:`reviewed`, and reviews none."""

    def __init__(self, desk: AgentDesk, tasks: Tasks) -> None:
        hooks = review_hooks_for(desk, tasks)
        super().__init__(desk, tasks, ReviewPlanner(ReviewLimits()), hooks)
        self.tasks = tasks
        self.heard: list[tuple[str, ...]] = []
        self.concerns: dict[str, tuple[str, ...]] = {}
        self.reviewed: dict[str, LandingReview] = {}

    async def landed(
        self,
        state: TaskState,
        commit: str,
        span: Span,
        concerns: tuple[str, ...],
        reviewed: LandingReview,
    ) -> None:
        self.heard.append(("landed", state.id, commit))
        self.concerns[state.id] = concerns
        self.reviewed[state.id] = reviewed

    async def book_held(
        self,
        state: TaskState,
        commit: str,
        concerns: tuple[str, ...],
        record_booked: Callable[[], None] = ignore_change,
    ) -> WaitingReview:
        self.heard.append(("held", state.id, commit))
        return "at_landing"

    async def ended(self, state: TaskState, stop: RuntimeStop | None = None) -> None:
        self.heard.append(("ended", state.id, state.status))


class Gate:
    """Publishing that holds, once, the first event ``holds`` picks, until :attr:`released` is
    set; :attr:`reached` is set as it holds, and :attr:`events` keeps every event published."""

    def __init__(self, holds: Callable[[Event], bool]) -> None:
        self.holds = holds
        self.reached = asyncio.Event()
        self.released = asyncio.Event()
        self.events: list[Event] = []

    async def __call__(self, event: Event) -> None:
        self.events.append(event)
        if not self.reached.is_set() and self.holds(event):
            self.reached.set()
            await self.released.wait()
