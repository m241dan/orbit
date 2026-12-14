"""Orbit's MCP host taking the refusals the gateway's proxy reports, at ``/egress/refused``,
with the token orbit gave the gateway alone, each recorded as the run at its address."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2

from orbit.agent.application.egress_refusals import RunAddresses, build_refusal_reports
from orbit.agent.application.ports import Reply, StartedContainer
from orbit.agent.domain.containers import WORKSPACE_LABEL
from orbit.agent.domain.turn_specs import ROLE_LABEL, TASK_LABEL
from orbit.agent.external import mcp_host
from orbit.agent.external.gateway_wire import MAX_REPORT
from orbit.agent.external.mcp_host import McpHost
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.telemetry_helpers import Traced

TOKEN = "gateway-token"
ADDRESS = "10.213.1.2"
REPORT = {"client_address": ADDRESS, "host": "evil.example"}


async def answer_nothing(token: str, tool: str, arguments: dict[str, Any]) -> Reply:
    return Reply("")


@asynccontextmanager
async def reporting(traced: Traced) -> AsyncIterator[str]:
    """The refusal URL of a host listening on ``127.0.0.2`` too, recording with ``traced`` the
    refusals of a turn of task ``T7`` at :data:`ADDRESS`."""
    addresses = RunAddresses()
    labels = {WORKSPACE_LABEL: "w1", TASK_LABEL: "T7", ROLE_LABEL: "coder"}
    addresses.note(StartedContainer("c1", ADDRESS), labels)
    host = McpHost("127.0.0.2", build_refusal_reports(TOKEN, traced.telemetry, addresses))
    url = await host.start(answer_nothing)
    port = int(url.split(":")[2].split("/")[0])
    try:
        yield f"http://127.0.0.2:{port}/egress/refused"
    finally:
        await host.stop()


async def post(url: str, token: str, body: Any = REPORT) -> httpx2.Response:
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient() as http:
        return await http.post(url, json=body, headers=headers)


async def test_a_report_with_a_wrong_token_is_unauthorized_and_unrecorded() -> None:
    traced = Traced()
    async with reporting(traced) as url:
        answer = await post(url, "wrong")

    assert (answer.status_code, answer.text) == (401, mcp_host.WRONG_REPORT_TOKEN)
    assert traced.spans(SpanName.EGRESS_REFUSAL) == []


async def test_a_report_of_a_known_runs_address_is_an_event_naming_its_task() -> None:
    traced = Traced()
    async with reporting(traced) as url:
        answer = await post(url, TOKEN)

    assert answer.status_code == 204
    [span] = traced.spans(SpanName.EGRESS_REFUSAL)
    [event] = span.events
    assert event.name == SpanEventName.EGRESS_REFUSED
    attributes = dict(event.attributes or {})
    assert attributes[AttributeKey.TASK_ID] == "T7"
    assert attributes[AttributeKey.ROLE] == "coder"
    assert attributes[AttributeKey.EGRESS_HOST] == "evil.example"


async def test_a_report_that_isnt_one_is_a_bad_request() -> None:
    traced = Traced()
    async with reporting(traced) as url:
        answer = await post(url, TOKEN, {"host": "evil.example"})

    assert (answer.status_code, answer.text) == (400, mcp_host.UNREADABLE_REPORT)


async def test_a_report_too_long_is_refused() -> None:
    traced = Traced()
    async with reporting(traced) as url:
        answer = await post(url, TOKEN, {**REPORT, "host": "x" * MAX_REPORT})

    assert answer.status_code == 413


async def test_only_a_post_is_taken() -> None:
    traced = Traced()
    async with reporting(traced) as url, httpx2.AsyncClient() as http:
        answer = await http.get(url, headers={"Authorization": f"Bearer {TOKEN}"})

    assert answer.status_code == 405


async def test_the_mcp_path_still_asks_for_an_agents_token() -> None:
    traced = Traced()
    async with reporting(traced) as url:
        answer = await post(url.replace("/egress/refused", "/mcp"), TOKEN)

    assert answer.status_code == 401
