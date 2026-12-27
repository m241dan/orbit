import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import AgentLaunch, ProcessScanFailed, Reply
from orbit.agent.application.verifier import NO_CLAIM, Claim, Verifier
from orbit.agent.domain.check_reuse import Reuse, ReuseStop
from orbit.agent.domain.habitat_waits import MissingTool
from orbit.agent.domain.stray_processes import ProcessIdentity, ProcessScan, is_scanned
from orbit.agent.domain.trees import Tree
from orbit.agent.domain.verification import FixTarget, Killed, StepFailure
from orbit.protocol import Event, ToolCallStarted, TurnEndReason, TurnFinished
from tests.agent_fakes import FakeHost, ScriptedLauncher

RUNTIME = frozenset({ProcessIdentity(pid=10, start_ticks=1)})
"""The runtime and its MCP servers, up by the agent's first ``get_task``."""

BUILD = ProcessIdentity(pid=11, start_ticks=2)
"""A process the agent started and left running."""

Call = Callable[..., Coroutine[Any, Any, Reply]]

Feed = Callable[[Event], None]

FedScript = Callable[[Call, Feed, "Watch"], Coroutine[Any, Any, TurnEndReason]]


class Watch:
    def __init__(self) -> None:
        self.run: AgentRun | None = None

    def waiting(self) -> bool:
        run = self.run
        assert run is not None
        window = run._run_window.window
        unreported = any(
            count > window.completions.get(summary, 0) for summary, count in window.claims.items()
        )
        return unreported and run._inbox.empty()

    def reported(self, completions: int) -> bool:
        run = self.run
        assert run is not None
        return sum(run._run_window.window.completions.values()) == completions


class FedLauncher(ScriptedLauncher):
    """A launcher whose one launch plays ``script``, whose stream reports what it feeds, while
    the agent works."""

    def __init__(self, host: FakeHost, script: FedScript, watch: Watch) -> None:
        super().__init__(host)
        self.script = script
        self.watch = watch

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        agent = launch.agent
        fed: asyncio.Queue[Event | None] = asyncio.Queue()

        async def call(tool: str, **arguments: Any) -> Reply:
            return await self.host.call(agent.token, tool, **arguments)

        acting = asyncio.create_task(self.script(call, fed.put_nowait, self.watch))
        acting.add_done_callback(lambda _: fed.put_nowait(None))
        while (event := await fed.get()) is not None:
            yield event
        reason = await acting
        yield TurnFinished(turn_id=agent.id, reason=reason, agent_id=agent.id)


def started(call_id: str, tool: str, **arguments: object) -> ToolCallStarted:
    return ToolCallStarted(
        turn_id="agent-1",
        agent_id="agent-1",
        call_id=call_id,
        name=f"mcp__orbit__{tool}",
        arguments=dict(arguments),
    )


def completion(call_id: str = "done", summary: str = "done") -> ToolCallStarted:
    return started(call_id, "complete_task", summary=summary)


REJECTED = started("rejected", "complete_task")
"""A ``complete_task`` call without a summary, started; rejected for its arguments, it never
reaches orbit."""


FOREIGN = ToolCallStarted(
    turn_id="agent-1", agent_id="agent-1", call_id="bash", name="Bash", arguments={}
)

EDIT = ToolCallStarted(
    turn_id="agent-1", agent_id="agent-1", call_id="edit", name="Edit", arguments={}
)


class FakeLiveProcesses:
    """Live processes that answer each scan with the next of ``scans``, raising

    :class:`ProcessScanFailed` for :data:`UNSCANNED`, and ``RUNTIME`` once out."""

    def __init__(self, *scans: ProcessScan) -> None:
        self.scans = list(scans)

    async def __call__(self, tag: str) -> frozenset[ProcessIdentity]:
        scan = self.scans.pop(0) if self.scans else RUNTIME
        if not is_scanned(scan):
            raise ProcessScanFailed("No /proc.")
        return scan


class ClaimsVerifier(Verifier):
    """A verifier that records what each verification it makes may count passes from, its
    claim's ``reuse``, in ``reuses``."""

    reuses: tuple[Reuse | ReuseStop | None, ...] = ()

    async def check(
        self,
        task_id: str,
        before: Tree,
        root: str,
        claim: Claim = NO_CLAIM,
        fixing: FixTarget | None = None,
    ) -> StepFailure | Killed | MissingTool | None:
        self.reuses = (*self.reuses, claim.reuse)
        return await super().check(task_id, before, root, claim, fixing)
