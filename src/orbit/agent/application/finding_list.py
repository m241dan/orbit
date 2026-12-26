from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from orbit.agent.application.desk import refuse_arguments
from orbit.agent.application.keeper import SessionKeeper
from orbit.agent.application.ports import CoderTree, Reply, Tool, TreeFailed
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.finding_list import (
    FindingQuery,
    Landing,
    NotLanded,
    SessionReach,
    SessionTasks,
    collect_landings,
    find_landed_since,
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


@dataclass(frozen=True)
class _Window:
    sessions: Sequence[SessionTasks]
    reach: SessionReach
    cutoff: datetime | None


async def _read_finding_page(
    board: TaskBoard, keeper: SessionKeeper, tree: CoderTree | None, query: FindingQuery
) -> str | ArgumentsRefused:
    window = await _read_window(board, keeper, tree, query.since)
    if isinstance(window, ArgumentsRefused):
        return window
    return word_finding_page(window.sessions, query, window.reach, window.cutoff)


async def _read_window(
    board: TaskBoard, keeper: SessionKeeper, tree: CoderTree | None, since: str | None
) -> _Window | ArgumentsRefused:
    open_session = (keeper.id, board.tasks)
    saved_landings = () if since is None else await keeper.read_saved_landings(since)
    if saved_landings is None:
        return await _read_open_window(open_session, tree, since)
    landings = (*collect_landings((open_session,)), *saved_landings)
    cutoff = await _find_cutoff(landings, tree, since)
    if isinstance(cutoff, ArgumentsRefused):
        return cutoff
    saved = await keeper.read_saved_tasks(cutoff)
    if saved is None:
        return await _read_open_window(open_session, tree, since)
    return _Window((open_session, *saved), "every_session", cutoff)


async def _read_open_window(
    open_session: SessionTasks, tree: CoderTree | None, since: str | None
) -> _Window | ArgumentsRefused:
    cutoff = await _find_cutoff(collect_landings((open_session,)), tree, since)
    if isinstance(cutoff, ArgumentsRefused):
        return cutoff
    return _Window((open_session,), "open_session_only", cutoff)


async def _find_cutoff(
    landings: Sequence[Landing], tree: CoderTree | None, since: str | None
) -> datetime | ArgumentsRefused | None:
    landed = find_landed_since(landings, since)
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
