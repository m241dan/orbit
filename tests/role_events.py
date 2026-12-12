"""Envelopes of a session's events by role, for the tests of a role's history page."""

from orbit.protocol import (
    AgentStarted,
    ApprovalRequested,
    AssistantMessage,
    ConsultationAnswered,
    ConsultationAsked,
    ConversationReset,
    EventEnvelope,
    MessageSent,
    Notice,
    ReasoningMessage,
    TaskStarted,
    ToolCallStarted,
    TurnFinished,
)

PLANNER_AGENT = "agent-1"
CODER_AGENT = "agent-2"


def started(seq: int, agent_id: str, role: str, session: str = "a") -> EventEnvelope:
    """The ``AgentStarted`` of the agent ``agent_id`` in the role ``role``, at ``seq`` of
    ``session``."""
    payload = AgentStarted(agent_id=agent_id, role=role, task_id=f"t{seq}")
    return EventEnvelope(seq=seq, session=session, payload=payload)


def said(seq: int, agent_id: str, session: str = "a") -> EventEnvelope:
    """The agent ``agent_id``'s message ``m<seq>``, at ``seq`` of ``session``."""
    payload = AssistantMessage(turn_id="turn", agent_id=agent_id, text=f"m{seq}")
    return EventEnvelope(seq=seq, session=session, payload=payload)


def called(seq: int, agent_id: str) -> EventEnvelope:
    """The agent ``agent_id``'s tool call, at ``seq`` of the session ``a``."""
    payload = ToolCallStarted(
        turn_id="turn", agent_id=agent_id, call_id=f"c{seq}", name="Read", arguments={}
    )
    return EventEnvelope(seq=seq, session="a", payload=payload)


def finished(seq: int, agent_id: str) -> EventEnvelope:
    """The end of the agent ``agent_id``'s turn, at ``seq`` of the session ``a``."""
    payload = TurnFinished(turn_id="turn", agent_id=agent_id, reason="completed")
    return EventEnvelope(seq=seq, session="a", payload=payload)


def sent_to(seq: int, role: str) -> EventEnvelope:
    """The user's message to the role ``role``, at ``seq`` of the session ``a``."""
    payload = MessageSent(command_id=f"c{seq}", agent=role, text="hello")
    return EventEnvelope(seq=seq, session="a", payload=payload)


def reset(seq: int, role: str) -> EventEnvelope:
    """The role ``role``'s conversation reset, at ``seq`` of the session ``a``."""
    return EventEnvelope(seq=seq, session="a", payload=ConversationReset(agent=role))


def asked(seq: int, asker: str) -> EventEnvelope:
    """A consultation the role ``asker`` asked the reviewer, at ``seq`` of the session ``a``."""
    payload = ConsultationAsked(
        consultation=seq, asker=asker, consultant="reviewer", title="Is it right?", position=1
    )
    return EventEnvelope(seq=seq, session="a", payload=payload)


def answered(seq: int, asker: str) -> EventEnvelope:
    """The reviewer's answer to a consultation the role ``asker`` asked, at ``seq`` of the
    session ``a``."""
    payload = ConsultationAnswered(
        consultation=seq, asker=asker, consultant="reviewer", title="Is it right?", reply="Yes."
    )
    return EventEnvelope(seq=seq, session="a", payload=payload)


def approval_asked(seq: int, asker: str) -> EventEnvelope:
    """The user's approval asked for a consultation of the reviewer by the role ``asker``, past
    its hourly limit, at ``seq`` of the session ``a``."""
    payload = ApprovalRequested(
        consultation=seq, asker=asker, consultant="reviewer", title="Is it right?", asked=10
    )
    return EventEnvelope(seq=seq, session="a", payload=payload)


def task_started(seq: int) -> EventEnvelope:
    """A task's start, at ``seq`` of the session ``a``."""
    return EventEnvelope(seq=seq, session="a", payload=TaskStarted(task_id=f"t{seq}"))


def noticed(seq: int) -> EventEnvelope:
    """A notice, at ``seq`` of the session ``a``."""
    return EventEnvelope(seq=seq, session="a", payload=Notice(message=f"n{seq}"))


def thought(seq: int, agent_id: str, session: str = "a") -> EventEnvelope:
    """The agent ``agent_id``'s reasoning, an event no frontend shows, at ``seq`` of
    ``session``."""
    payload = ReasoningMessage(turn_id="turn", agent_id=agent_id, text=f"r{seq}")
    return EventEnvelope(seq=seq, session=session, payload=payload)
