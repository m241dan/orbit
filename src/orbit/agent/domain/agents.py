import itertools
from collections.abc import Callable
from dataclasses import dataclass

from orbit.protocol import PLAN_TASK


@dataclass(frozen=True)
class Agent:
    id: str
    role: str
    task_id: str
    token: str
    tab: str | None = None


def attribute_task(task_id: str) -> str | None:
    return None if task_id == PLAN_TASK else task_id


class AgentRegistry:
    """Hands out agent ids and one-time tokens from ``new_token``, which must make them
    unguessable."""

    def __init__(self, new_token: Callable[[], str]) -> None:
        self._new_token = new_token
        self._ids = itertools.count(1)
        self._by_token: dict[str, Agent] = {}
        self._used: set[str] = set()

    @property
    def live(self) -> tuple[Agent, ...]:
        """The agents whose tokens still resolve, oldest first."""
        return tuple(self._by_token.values())

    def register(self, role: str, task_id: str, tab: str | None = None) -> Agent:
        """Raises :class:`RuntimeError` when ``new_token`` repeats a token."""
        token = self._new_token()
        if token in self._used:
            raise RuntimeError("The token factory repeated a token.")
        self._used.add(token)
        agent_id = f"agent-{next(self._ids)}"
        agent = Agent(id=agent_id, role=role, task_id=task_id, token=token, tab=tab)
        self._by_token[token] = agent
        return agent

    def by_token(self, token: str) -> Agent | None:
        return self._by_token.get(token)

    def is_issued(self, token: str) -> bool:
        return token in self._by_token

    def revoke(self, agent_id: str) -> None:
        self._by_token = {t: a for t, a in self._by_token.items() if a.id != agent_id}


def bootstrap_prompt(agent: Agent) -> str:
    return (
        f"You are {agent.id}, orbit's {agent.role}. Call orbit's get_task tool to get your"
        " task, then follow the instructions in its reply."
    )


RESUME_AFTER_KILL = (
    "You ran out of memory and were restarted. Your conversation and files are kept. The step"
    " you were on may have been done in part, so check it before you go on."
)
