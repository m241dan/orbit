from orbit.protocol import (
    AcceptTask,
    AddTask,
    AnswerScenario,
    ApproveScenarios,
    CancelAgent,
    CancelTurn,
    Command,
    DecideApproval,
    DecideToolCall,
    EditTask,
    FireTrigger,
    ReleaseHold,
    RemoveTask,
    RetireScenarios,
)

_DECISIONS: dict[type[Command], str] = {
    AddTask: "added",
    AcceptTask: "accepted",
    ApproveScenarios: "approved",
    RetireScenarios: "retired",
    AnswerScenario: "answered",
    EditTask: "edited",
    RemoveTask: "removed",
    CancelAgent: "cancelled",
    CancelTurn: "cancelled",
    ReleaseHold: "released",
}


def find_named_task(command: Command) -> str | None:
    return command.task_id if isinstance(command, AcceptTask | EditTask | RemoveTask) else None


def find_target_agent(command: Command) -> str | None:
    return command.agent_id if isinstance(command, CancelAgent) else None


def find_target_trigger(command: Command) -> str | None:
    return command.trigger if isinstance(command, FireTrigger) else None


def find_target_consultation(command: Command) -> int | None:
    return command.consultation if isinstance(command, DecideApproval) else None


def find_target_tool_call(command: Command) -> int | None:
    return command.call if isinstance(command, DecideToolCall) else None


def find_decision(command: Command) -> str | None:
    if isinstance(command, DecideApproval | DecideToolCall):
        return command.decision
    return _DECISIONS.get(type(command))
