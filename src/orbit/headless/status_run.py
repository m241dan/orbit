import asyncio

from orbit.headless.exchange import Connection, Greeting, converse, send_command
from orbit.headless.exchange_progress import Failed, Item
from orbit.headless.status_progress import HELLO_ID, WATCH_ID, StatusAnswers, StatusStep, take_item
from orbit.headless.status_report import StatusReport
from orbit.protocol import CONTROL_PLANE_STREAM, Link, Watch


async def read_status(
    connection: Connection, link: Link | None, client: str, url: str
) -> StatusReport | Failed:
    async def answer(items: asyncio.Queue[Item]) -> StatusReport | Failed:
        await send_command(connection, WATCH_ID, Watch(streams=(CONTROL_PLANE_STREAM,)))
        return await _wait_for_report(items, url)

    return await converse(connection, link, Greeting(client, HELLO_ID), answer)


async def _wait_for_report(items: asyncio.Queue[Item], url: str) -> StatusReport | Failed:
    step: StatusStep = StatusAnswers()
    while isinstance(step, StatusAnswers):
        step = take_item(step, await items.get(), url)
    return step
