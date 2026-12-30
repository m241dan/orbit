import pytest

from orbit.agent.domain.command_targets import (
    find_decision,
    find_named_task,
    find_target_agent,
    find_target_consultation,
    find_target_tool_call,
    find_target_trigger,
)
from orbit.protocol import (
    AcceptTask,
    AddTask,
    AnswerScenario,
    ApproveScenarios,
    Attach,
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
    RunTasks,
    SendMessage,
    TaskSpec,
)

TASK = TaskSpec(prompt="Add a flag.")

_NAMING_NOTHING: list[Command] = [
    SendMessage(agent="planner", text="Hello"),
    Attach(workspace="w", session="s"),
    RunTasks(),
]


@pytest.mark.parametrize(
    ("command", "task_id"),
    [
        (AcceptTask(task_id="t3"), "t3"),
        (EditTask(task_id="t4", task=TASK), "t4"),
        (RemoveTask(task_id="t5"), "t5"),
        (AddTask(task=TASK), None),
        (CancelAgent(agent_id="agent-7"), None),
        *[(command, None) for command in _NAMING_NOTHING],
    ],
)
def test_a_command_names_the_task_it_accepts_edits_or_removes(
    command: Command, task_id: str | None
) -> None:
    assert find_named_task(command) == task_id


@pytest.mark.parametrize(
    ("command", "decision"),
    [
        (AddTask(task=TASK), "added"),
        (AcceptTask(task_id="t3"), "accepted"),
        (ApproveScenarios(scenario_ids=(1,)), "approved"),
        (RetireScenarios(scenario_ids=(1,)), "retired"),
        (AnswerScenario(scenario_id=1, answer="Both."), "answered"),
        (EditTask(task_id="t3", task=TASK), "edited"),
        (RemoveTask(task_id="t3"), "removed"),
        (CancelAgent(agent_id="agent-7"), "cancelled"),
        (CancelTurn(), "cancelled"),
        (ReleaseHold(), "released"),
        (DecideApproval(consultation=2, decision="allow"), "allow"),
        (DecideApproval(consultation=2, decision="allow_hour"), "allow_hour"),
        (DecideToolCall(call=4, decision="deny"), "deny"),
        (FireTrigger(trigger="nightly"), None),
        *[(command, None) for command in _NAMING_NOTHING],
    ],
)
def test_a_command_makes_its_decision(command: Command, decision: str | None) -> None:
    assert find_decision(command) == decision


@pytest.mark.parametrize(
    ("command", "targets"),
    [
        (CancelAgent(agent_id="agent-7"), ("agent-7", None, None, None)),
        (FireTrigger(trigger="nightly"), (None, "nightly", None, None)),
        (DecideApproval(consultation=2, decision="allow"), (None, None, 2, None)),
        (DecideToolCall(call=4, decision="deny"), (None, None, None, 4)),
        (AcceptTask(task_id="t3"), (None, None, None, None)),
        (CancelTurn(), (None, None, None, None)),
        *[(command, (None, None, None, None)) for command in _NAMING_NOTHING],
    ],
)
def test_a_command_targets_the_agent_trigger_consultation_or_tool_call_it_names(
    command: Command, targets: tuple[str | None, str | None, int | None, int | None]
) -> None:
    found = (
        find_target_agent(command),
        find_target_trigger(command),
        find_target_consultation(command),
        find_target_tool_call(command),
    )
    assert found == targets
