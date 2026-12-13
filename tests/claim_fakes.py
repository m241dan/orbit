"""Agents that play a script against orbit's tools while their stream reports what the script
feeds it, and the live processes they leave, for tests of reusing an agent's check passes."""

import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import AgentLaunch, ProcessScanFailed, Reply
from orbit.agent.application.verifier import NO_CLAIM, Claim, Failure, Verifier
from orbit.agent.domain.check_reuse import Reuse
from orbit.agent.domain.habitat_waits import MissingTool
from orbit.agent.domain.stray_processes import ProcessIdentity, ProcessScan, is_scanned
from orbit.agent.domain.verification import FixTarget, Killed
from orbit.protocol import Event, ToolCallStarted, TurnEndReason, TurnFinished
from tests.agent_fakes import FakeHost, ScriptedLauncher

RUNTIME = frozenset({ProcessIdentity(pid=10, start_ticks=1)})
"""The runtime and its MCP servers, up by the agent's first ``get_task``."""

BUILD = ProcessIdentity(pid=11, start_ticks=2)
"""A process the agent started and left running."""

Call = Callable[..., Coroutine[Any, Any, Reply]]
"""Calls one of orbit's tools as the agent."""

Feed = Callable[[Event], None]
"""Has the agent's stream report an event."""

FedScript = Callable[[Call, Feed, "Watch"], Coroutine[Any, Any, TurnEndReason]]
"""Plays the agent, calling orbit's tools and feeding its stream events, watching its run."""


class Watch:
    """The run the agent is in, ``run``, once it's made."""

    def __init__(self) -> None:
        self.run: AgentRun | None = None

    def waiting(self) -> bool:
        """Whether the run has taken a claim and waits for its ``complete_task`` start."""
        run = self.run
        assert run is not None
        window = run._run_window.window
        unreported = any(
            count > window.completions.get(summary, 0) for summary, count in window.claims.items()
        )
        return unreported and run._inbox.empty()

    def reported(self, completions: int) -> bool:
        """Whether the stream has reported ``completions`` ``complete_task`` starts."""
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
    """The agent's call ``call_id`` of orbit's ``tool`` with ``arguments``, started."""
    return ToolCallStarted(
        turn_id="agent-1",
        agent_id="agent-1",
        call_id=call_id,
        name=f"mcp__orbit__{tool}",
        arguments=dict(arguments),
    )


def completion(call_id: str = "done", summary: str = "done") -> ToolCallStarted:
    """The agent's ``complete_task`` call ``call_id`` with ``summary``, started."""
    return started(call_id, "complete_task", summary=summary)


REJECTED = started("rejected", "complete_task")
"""A ``complete_task`` call without a summary, started; rejected for its arguments, it never
reaches orbit."""


FOREIGN = ToolCallStarted(
    turn_id="agent-1", agent_id="agent-1", call_id="read", name="Read", arguments={}
)
"""A foreign call, started."""

EDIT = ToolCallStarted(
    turn_id="agent-1", agent_id="agent-1", call_id="edit", name="Edit", arguments={}
)
"""Another foreign call, started."""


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

    reuses: tuple[Reuse | None, ...] = ()

    async def check(
        self,
        task_id: str,
        before: object,
        root: str,
        claim: Claim = NO_CLAIM,
        fixing: FixTarget | None = None,
    ) -> Failure | Killed | MissingTool | None:
        self.reuses = (*self.reuses, claim.reuse)
        return await super().check(task_id, before, root, claim, fixing)
