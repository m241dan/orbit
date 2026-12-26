from typing import Any

from orbit.agent.application.desk import refuse_arguments
from orbit.agent.application.keeper import SessionKeeper
from orbit.agent.application.ports import Reply, Tool
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.finding_list import FindingQuery, read_finding_query, word_finding_page
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tools import LIST_FINDINGS


def build_finding_list_tools(board: TaskBoard, keeper: SessionKeeper) -> dict[str, Tool]:

    async def list_findings(arguments: dict[str, Any]) -> Reply:
        query = read_finding_query(arguments)
        if isinstance(query, ArgumentsRefused):
            return refuse_arguments(query)
        page = await _read_finding_page(board, keeper, query)
        if isinstance(page, ArgumentsRefused):
            return refuse_arguments(page)
        return Reply(page)

    return {LIST_FINDINGS: list_findings}


async def _read_finding_page(
    board: TaskBoard, keeper: SessionKeeper, query: FindingQuery
) -> str | ArgumentsRefused:
    saved = await keeper.read_saved_records()
    open_session = (keeper.id, board.tasks)
    if saved is None:
        return word_finding_page((open_session,), query, "open_session_only")
    others = tuple((record.id, record.tasks) for record in saved if record.id != keeper.id)
    return word_finding_page((open_session, *others), query, "every_session")
