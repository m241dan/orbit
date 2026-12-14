"""The session's task list as agents read it through orbit's tools, changing nothing."""

from typing import Any

from orbit.agent.application.desk import refuse_arguments
from orbit.agent.application.ports import Reply, Tool
from orbit.agent.domain.board import (
    TaskBoard,
    read_page_number,
    read_task_id,
    word_task,
    word_task_list_page,
)
from orbit.agent.domain.refusals import ArgumentsRefused, Refused
from orbit.agent.domain.tools import LIST_TASKS, READ_TASK


def build_task_list_tools(board: TaskBoard) -> dict[str, Tool]:
    """The tools that read ``board``, the session's task list, as it is at each call."""

    async def list_tasks(arguments: dict[str, Any]) -> Reply:
        page = read_page_number(arguments)
        if isinstance(page, ArgumentsRefused):
            return refuse_arguments(page)
        return Reply(word_task_list_page(board.tasks, page))

    async def read_task(arguments: dict[str, Any]) -> Reply:
        try:
            state = board.get(read_task_id(arguments))
        except Refused as exc:
            return Reply(exc.message, is_error=True)
        return Reply(word_task(state))

    return {LIST_TASKS: list_tasks, READ_TASK: read_task}
