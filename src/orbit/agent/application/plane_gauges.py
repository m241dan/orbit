from collections.abc import Callable, Sequence
from dataclasses import dataclass

from orbit.agent.application.coder_slots import CoderSlots
from orbit.agent.application.connection import Connections
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.gauges import agents_by_role
from orbit.protocol import AgentRef
from orbit.tracing import AttributeKey, Gauges, Reading


@dataclass(frozen=True)
class PlaneGauges:
    """Metrics may be collected on another thread while the control plane changes what they read,
    so each read only takes copies, made at once, and counts what they hold."""

    hosts: Callable[[], Sequence[WorkspaceHost]]
    agents: Callable[[], Sequence[AgentRef]]
    coders: CoderSlots
    lobby: Connections

    def register(self, gauges: Gauges) -> None:
        gauges.register(
            "orbit.agents.active",
            "{agent}",
            "Agents running, by role and workspace.",
            self.agents_active,
        )
        gauges.register(
            "orbit.queue.depth", "{task}", "Tasks waiting for a coder's slot.", self.queue_depth
        )
        gauges.register(
            "orbit.tasks.pending",
            "{task}",
            "Pending tasks in each workspace's open session.",
            self.tasks_pending,
        )
        gauges.register(
            "orbit.frontends.connected",
            "{connection}",
            "Frontends connected whose Hello was welcomed.",
            self.frontends_connected,
        )
        gauges.register(
            "orbit.event_log.size",
            "By",
            "Bytes the logs of each workspace's sessions hold in the store.",
            self.event_log_size,
        )

    def agents_active(self) -> list[Reading]:
        roles = {host.workspace_id: host.roles for host in self.hosts()}
        running = ((agent.workspace, agent.role) for agent in self.agents())
        counts = agents_by_role(roles, running).items()
        return [
            (count, {AttributeKey.ROLE: role, AttributeKey.WORKSPACE_ID: workspace})
            for (workspace, role), count in counts
        ]

    def queue_depth(self) -> list[Reading]:
        return [(self.coders.waiting, {})]

    def tasks_pending(self) -> list[Reading]:
        return [
            (host.pending_tasks, {AttributeKey.WORKSPACE_ID: host.workspace_id})
            for host in self.hosts()
        ]

    def frontends_connected(self) -> list[Reading]:
        places = [self.lobby, *(host.connections for host in self.hosts())]
        return [(sum(place.welcomed for place in places), {})]

    def event_log_size(self) -> list[Reading]:
        return [
            (host.log_size, {AttributeKey.WORKSPACE_ID: host.workspace_id}) for host in self.hosts()
        ]
