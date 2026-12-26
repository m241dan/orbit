from collections.abc import Sequence
from datetime import datetime
from typing import Any

from orbit.agent.application.desk import refuse_arguments
from orbit.agent.application.keeper import SessionKeeper
from orbit.agent.application.ports import CoderTree, Reply, Tool, TreeFailed
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.finding_list import (
    FindingQuery,
    NotLanded,
    SessionReach,
    SessionTasks,
    find_since,
    is_commit_name,
    read_finding_query,
    refuse_unknown_commit,
    word_finding_page,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tools import LIST_FINDINGS


def build_finding_list_tools(
    board: TaskBoard, keeper: SessionKeeper, tree: CoderTree | None
) -> dict[str, Tool]:

    async def list_findings(arguments: dict[str, Any]) -> Reply:
        query = read_finding_query(arguments)
        if isinstance(query, ArgumentsRefused):
            return refuse_arguments(query)
        page = await _read_finding_page(board, keeper, tree, query)
        if isinstance(page, ArgumentsRefused):
            return refuse_arguments(page)
        return Reply(page)

    return {LIST_FINDINGS: list_findings}


async def _read_finding_page(
    board: TaskBoard, keeper: SessionKeeper, tree: CoderTree | None, query: FindingQuery
) -> str | ArgumentsRefused:
    saved = await keeper.read_saved_tasks()
    open_session = (keeper.id, board.tasks)
    sessions: Sequence[SessionTasks] = (open_session,) if saved is None else (open_session, *saved)
    reach: SessionReach = "open_session_only" if saved is None else "every_session"
    cutoff = await _find_cutoff(sessions, tree, query.since)
    if isinstance(cutoff, ArgumentsRefused):
        return cutoff
    return word_finding_page(sessions, query, reach, cutoff)


async def _find_cutoff(
    sessions: Sequence[SessionTasks], tree: CoderTree | None, since: str | None
) -> datetime | ArgumentsRefused | None:
    landed = find_since(sessions, since)
    if not isinstance(landed, NotLanded):
        return landed
    if tree is None or not is_commit_name(landed.since):
        return refuse_unknown_commit(landed.since)
    return await _find_commit_time(tree, landed.since)


async def _find_commit_time(tree: CoderTree, since: str) -> datetime | ArgumentsRefused:
    try:
        committed_at = await tree.find_commit_time(since)
    except TreeFailed as error:
        return ArgumentsRefused(f"Couldn't look {since} up in git: {error}")
    return refuse_unknown_commit(since) if committed_at is None else committed_at
