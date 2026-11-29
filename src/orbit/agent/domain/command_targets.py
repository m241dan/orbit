"""What a command targets and what it decides: the task, agent, trigger, consultation or tool
call it names, and the decision it makes, as its ``orbit.command`` span records them."""

from orbit.protocol import (
    AcceptTask,
    AddTask,
    CancelAgent,
    CancelTurn,
    Command,
    DecideApproval,
    DecideToolCall,
    EditTask,
    FireTrigger,
    ReleaseHold,
    RemoveTask,
)

_DECISIONS: dict[type[Command], str] = {
    AddTask: "added",
    AcceptTask: "accepted",
    EditTask: "edited",
    RemoveTask: "removed",
    CancelAgent: "cancelled",
    CancelTurn: "cancelled",
    ReleaseHold: "released",
}


def find_named_task(command: Command) -> str | None:
    """The id of the task ``command`` names, if it names one."""
    return command.task_id if isinstance(command, AcceptTask | EditTask | RemoveTask) else None


def find_target_agent(command: Command) -> str | None:
    """The id of the agent ``command`` stops, if it stops one."""
    return command.agent_id if isinstance(command, CancelAgent) else None


def find_target_trigger(command: Command) -> str | None:
    """The name of the trigger ``command`` fires, if it fires one."""
    return command.trigger if isinstance(command, FireTrigger) else None


def find_target_consultation(command: Command) -> int | None:
    """The consultation ``command`` decides, if it decides one."""
    return command.consultation if isinstance(command, DecideApproval) else None


def find_target_tool_call(command: Command) -> int | None:
    """The tool call ``command`` decides, if it decides one."""
    return command.call if isinstance(command, DecideToolCall) else None


def find_decision(command: Command) -> str | None:
    """The decision ``command`` makes, if it makes one: the user's own for an approval or tool
    call, else what's done to the task, agent, turn or hold."""
    if isinstance(command, DecideApproval | DecideToolCall):
        return command.decision
    return _DECISIONS.get(type(command))
