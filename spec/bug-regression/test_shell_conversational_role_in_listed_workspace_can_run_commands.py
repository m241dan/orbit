import inspect
from collections.abc import AsyncIterator, Callable

from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.ports import Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.execution import ignore_awaited
from orbit.protocol import EXPERIMENTER, Event, Settings, TurnEndReason
from tests.agent_fakes import ROLES, WORKSPACE, Call, build_desk


class QuietLine:
    def begin_wait(self) -> None:
        pass

    def end_wait(self) -> None:
        pass


def run_turn(chat: PlannerChat, prompt: str) -> AsyncIterator[Event]:
    takes_line = "line" in inspect.signature(chat.run_turn).parameters
    extra = (QuietLine(),) if takes_line else ()
    start: Callable[..., AsyncIterator[Event]] = chat.run_turn
    return start("turn", prompt, Settings(), *extra)


async def test_a_shell_experimenter_in_a_listed_workspace_keeps_a_way_to_run_commands() -> None:
    heard: list[Reply] = []

    async def runs(call: Call) -> TurnEndReason:
        heard.append(await call("run_command", command="ls"))
        return "completed"

    desk, launcher = build_desk(ignore_awaited)
    desk.pod_commands = (WORKSPACE,)
    launcher.planner_turns = [runs]
    chat = PlannerChat(desk, Tasks(TaskBoard(), ignore_awaited), lambda: (), EXPERIMENTER)
    async for _ in run_turn(chat, "Try it."):
        pass
    await chat.close()
    await desk.stop()

    assert ROLES[EXPERIMENTER].workspace_level == "shell"
    level = launcher.launches[-1].settings.workspace_level
    refusal = f"Your role ({EXPERIMENTER}) can't use run_command."
    refused = [reply.text for reply in heard] == [refusal]
    assert level == "shell" or not refused, (
        f"the shell experimenter is launched at {level}, without a shell, and its run_command "
        f"is refused: {heard}"
    )
