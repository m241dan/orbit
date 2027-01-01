import asyncio
import errno
import json
import os
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
from mcp.client.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolRequest, CallToolRequestParams, CallToolResult

from orbit.agent.application.ports import HostFailed, Reply, ToolListing
from orbit.agent.domain.board import FINISHED_PER_PAGE
from orbit.agent.domain.egress import parse_upstream
from orbit.agent.domain.finding_list import FINDINGS_PER_PAGE
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.mcp_proxy import ProxiedTool, UpstreamTool
from orbit.agent.domain.reviews import FINDING_KINDS_IN_WORDS
from orbit.agent.domain.tools import COMPLETE_TASK, GET_TASK, ORBIT_TOOLS
from orbit.agent.external import mcp_host
from orbit.agent.external.mcp_host import PROMPT_RECIPE, McpHost, build_server, list_every_tool
from tests.mcp_fakes import read_text
from tests.snapshots import check_snapshot
from tests.waiting import eventually

OK = Reply("ok")


class Sockets:
    def __init__(self) -> None:
        self.made: list[socket.socket] = []

    def socket(self) -> socket.socket:
        made = socket.socket()
        self.made.append(made)
        return made


class RecordingHandler:
    def __init__(self, reply: Reply = OK) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def __call__(self, token: str, tool: str, arguments: dict[str, Any]) -> Reply:
        self.calls.append((token, tool, arguments))
        return self.reply


GET_ISSUE = ProxiedTool(
    "github__get_issue_",
    "github",
    UpstreamTool(
        "get issue!",
        "Get an issue.",
        {"type": "object", "properties": {"number": {"type": "integer"}}, "required": ["number"]},
    ),
)


class Lister:
    """Lists each token's tools as ``listings`` say, and every orbit tool for others, noting the
    tokens asked for."""

    def __init__(self, listings: dict[str, ToolListing]) -> None:
        self.listings = listings
        self.asked: list[str] = []

    async def __call__(self, token: str) -> ToolListing:
        self.asked.append(token)
        return self.listings.get(token, ToolListing(ORBIT_TOOLS))


@asynccontextmanager
async def serving(handler: RecordingHandler, lister: Lister | None = None) -> AsyncIterator[str]:
    host = McpHost()
    url = await (host.start(handler) if lister is None else host.start(handler, lister))
    try:
        yield url
    finally:
        await host.stop()


@asynccontextmanager
async def connected(url: str, token: str | None = "tok-1") -> AsyncIterator[Client]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with (
        httpx2.AsyncClient(headers=headers) as http,
        Client(streamable_http_client(url, http_client=http)) as client,
    ):
        yield client


async def test_every_tools_name_description_and_input_schema_match_their_snapshot() -> None:
    async with Client(build_server(RecordingHandler(), list_every_tool)) as client:
        tools = (await client.list_tools()).tools

    described = [
        {"name": tool.name, "description": tool.description, "input_schema": tool.input_schema}
        for tool in sorted(tools, key=lambda tool: tool.name)
    ]
    check_snapshot("mcp-tools.json", json.dumps(described, indent=2, sort_keys=True) + "\n")


async def test_serves_on_a_random_local_port() -> None:
    async with serving(RecordingHandler()) as url:
        assert url.startswith("http://127.0.0.1:") and url.endswith("/mcp")
        assert int(url.split(":")[2].split("/")[0]) > 0


async def test_serves_where_the_gateway_relays_with_the_host_it_sends() -> None:
    async with serving(RecordingHandler()) as url:
        upstream = parse_upstream(url)
        assert url == upstream.url
        assert url.removeprefix("http://").startswith(upstream.host_header + "/")


async def test_offers_orbit_tools_with_their_arguments() -> None:
    async with serving(RecordingHandler()) as url, connected(url) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert set(tools) == set(ORBIT_TOOLS)
        assert tools["complete_task"].input_schema["required"] == ["summary"]
        assert "required" not in tools["run_check"].input_schema
        assert tools["suggest_task"].input_schema["required"] == ["title", "prompt"]
        assert tools["suggest_task"].input_schema["properties"]["severity"]["enum"] == [
            "blocking",
            "normal",
        ]
        assert tools["report_finding"].input_schema["required"] == [
            "title",
            "body",
            "severity",
            "kind",
        ]
        assert tools["dismiss_finding"].input_schema["required"] == ["finding", "reason"]
        severity = tools["report_finding"].input_schema["properties"]["severity"]
        assert severity["enum"] == ["blocking", "normal"]
        assert tools["propose_task"].input_schema["required"] == ["title", "prompt"]
        assert tools["read_skill"].input_schema["required"] == ["skill", "file"]
        assert tools["propose_habitat"].input_schema["required"] == ["dockerfile_path"]
        assert tools["needs_habitat"].input_schema["required"] == ["needs", "reason"]
        assert tools["fetch_page"].input_schema["required"] == ["url"]
        assert all(tool.description for tool in tools.values())


async def test_the_tools_that_take_a_coders_prompt_say_what_it_must_cover() -> None:
    async with serving(RecordingHandler()) as url, connected(url) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        for name in ("suggest_task", "propose_task"):
            assert (tools[name].description or "").endswith(PROMPT_RECIPE)
        assert all(part in PROMPT_RECIPE for part in ("Where", "Change", "Keep", "Done"))


async def test_propose_task_says_to_name_the_skills_the_tasks_coder_needs() -> None:
    async with serving(RecordingHandler()) as url, connected(url) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert (
        "Name in skills what the task's coder needs beyond its role's own: the language and kind"
        " of the code it changes, and the project's skills that bear on it."
    ) in (tools["propose_task"].description or "")


async def test_read_skill_says_it_reads_a_file_of_ones_skills_by_their_names() -> None:
    async with serving(RecordingHandler()) as url, connected(url) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert tools["read_skill"].description == (
        "Read a file of one of your skills, by the skill's name and the file's path in it, such"
        " as testing.md."
    )


async def test_the_task_list_tools_say_what_they_read_and_list_page_one_by_default() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        await client.call_tool("list_tasks", {})
    assert " ".join((tools["list_tasks"].description or "").split()) == (
        "The session's task list: unfinished tasks, then the 20 most recently finished;"
        " page=N for earlier finished tasks."
    )
    assert tools["read_task"].description == (
        "One task from the session's task list, with its full prompt."
    )
    assert tools["read_task"].input_schema["required"] == ["task_id"]
    assert handler.calls == [("tok-1", "list_tasks", {"page": 1})]


def test_the_list_descriptions_give_their_page_sizes_from_the_paging_constants() -> None:
    assert f" {FINISHED_PER_PAGE} most recently finished" in mcp_host.LIST_TASKS_DESCRIPTION
    assert f" {FINDINGS_PER_PAGE} a page," in mcp_host.LIST_FINDINGS_DESCRIPTION


async def test_list_findings_names_the_kinds_and_reads_every_kind_from_page_one_by_default() -> (
    None
):
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        await client.call_tool("list_findings", {})
    assert FINDING_KINDS_IN_WORDS in " ".join((tools["list_findings"].description or "").split())
    assert "required" not in tools["list_findings"].input_schema
    assert handler.calls == [("tok-1", "list_findings", {"kind": None, "since": None, "page": 1})]


async def test_passes_calls_with_the_token_to_the_handler_and_returns_its_text() -> None:
    handler = RecordingHandler(Reply("Checks passed. End your turn now."))
    async with serving(handler) as url, connected(url) as client:
        result = await client.call_tool("complete_task", {"summary": "did it"})
    assert handler.calls == [("tok-1", "complete_task", {"summary": "did it"})]
    assert not result.is_error
    assert read_text(result) == "Checks passed. End your turn now."
    assert result.structured_content is None


EVERY_TOOLS_CALL: tuple[tuple[str, dict[str, Any]], ...] = (
    ("get_task", {}),
    ("complete_task", {"summary": "done"}),
    ("run_check", {"step": "Unit tests"}),
    ("run_check", {}),
    ("check_my_work", {}),
    ("report_progress", {"note": "halfway"}),
    ("give_up", {"reason": "blocked"}),
    (
        "suggest_task",
        {
            "title": "Add tests",
            "prompt": "Cover parse().",
            "findings": ["F1", "F3"],
            "severity": "blocking",
        },
    ),
    (
        "report_finding",
        {"title": "Off by one", "body": "In parse().", "severity": "normal", "kind": "weak_test"},
    ),
    ("dismiss_finding", {"finding": "F2", "reason": "Already covered."}),
    ("verify_finding", {"id": "F2", "verdict": "unresolved", "note": "Only the tested case."}),
    ("cannot_prove", {"finding": "F2", "reason": "The case can't happen."}),
    (
        "attach_proof",
        {
            "finding": "F2",
            "kind": "rule",
            "files": ["spec/lint/flag.py", "spec/lint/accept.py"],
            "command": ["ruff", "check", "--ignore-noqa"],
            "place": "src/app.py",
            "note": "Ruff's B006.",
            "folder_command": ["ruff", "check", "--ignore-noqa", "spec/lint"],
            "hidden": None,
        },
    ),
    (
        "attach_proof",
        {
            "finding": "F3",
            "kind": "test",
            "files": ["spec/bug-regression/test_parse.py"],
            "command": ["pytest", "spec/bug-regression"],
            "place": None,
            "note": "",
            "folder_command": None,
            "hidden": ["spec/bug-regression/test_parse_edge.py"],
        },
    ),
    (
        "propose_task",
        {"title": "Add a CLI flag", "prompt": "Add --fast.", "skills": ["python", "cli"]},
    ),
    ("consult", {"role": "experimenter", "message": "Check X"}),
    ("save_report", {"title": "Timings", "body": "It took 3s."}),
    ("list_reports", {}),
    ("read_report", {"id": 2}),
    ("list_drafts", {}),
    ("read_draft", {"task_id": "5"}),
    ("edit_draft", {"task_id": "5", "title": "New title", "prompt": "Body"}),
    ("remove_draft", {"task_id": "5"}),
    ("move_draft", {"task_id": "5", "before": "3"}),
    ("move_draft", {"task_id": "5", "before": None}),
    ("finish_goal", {"summary": "The flag works."}),
    ("list_tasks", {"page": 2}),
    ("read_task", {"task_id": "5"}),
    ("list_findings", {"kind": "weak_test", "since": "abc1234", "page": 2}),
    ("read_skill", {"skill": "code-style", "file": "testing.md"}),
    ("run_background_tests", {"sets": ["fuzz", "mutation"], "hours": 2.5}),
    ("run_command", {"command": "make test", "timeout_minutes": 3}),
)


async def test_every_tool_passes_its_call_through() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        for tool, arguments in EVERY_TOOLS_CALL:
            await client.call_tool(tool, arguments)
    assert handler.calls == [("tok-1", *call) for call in EVERY_TOOLS_CALL]


async def test_run_command_asks_for_ten_minutes_unless_given() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("run_command", {"command": "ls"})
    assert handler.calls == [("tok-1", "run_command", {"command": "ls", "timeout_minutes": 10})]


async def test_run_background_tests_asks_for_eight_hours_unless_given() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("run_background_tests", {"sets": ["fuzz"]})
    assert handler.calls == [("tok-1", "run_background_tests", {"sets": ["fuzz"], "hours": 8.0})]


async def test_a_suggestion_without_findings_or_severity_passes_none_and_normal() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("suggest_task", {"title": "Add tests", "prompt": "Cover it."})
    assert handler.calls == [
        (
            "tok-1",
            "suggest_task",
            {"title": "Add tests", "prompt": "Cover it.", "findings": [], "severity": "normal"},
        )
    ]


async def test_a_proposed_task_without_skills_passes_none() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("propose_task", {"title": "Add a flag", "prompt": "Add --fast."})
    assert handler.calls == [
        ("tok-1", "propose_task", {"title": "Add a flag", "prompt": "Add --fast.", "skills": None})
    ]


async def test_a_habitat_proposal_passes_each_argument_with_defaults_for_those_left_out() -> None:
    handler = RecordingHandler()
    step = {"name": "Tests", "command": ["uv", "run", "pytest"]}
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("propose_habitat", {"dockerfile_path": "Containerfile"})
        await client.call_tool(
            "propose_habitat",
            {
                "dockerfile_path": "Containerfile",
                "target": "dev",
                "verify": [step],
                "allowed_hosts": ["pypi.example"],
                "notes": "Adds uv.",
            },
        )
    assert handler.calls == [
        (
            "tok-1",
            "propose_habitat",
            {
                "dockerfile_path": "Containerfile",
                "target": None,
                "verify": [],
                "allowed_hosts": [],
                "notes": "",
            },
        ),
        (
            "tok-1",
            "propose_habitat",
            {
                "dockerfile_path": "Containerfile",
                "target": "dev",
                "verify": [step],
                "allowed_hosts": ["pypi.example"],
                "notes": "Adds uv.",
            },
        ),
    ]


async def test_a_paired_proposal_passes_its_contract_and_both_tasks_providing_here_by_default() -> (
    None
):
    handler = RecordingHandler()
    contract = {
        "text": "GET /items returns a list.",
        "services": [
            {
                "workspace": "this",
                "command": ["uv", "run", "serve"],
                "port": 8000,
                "ready": "http://localhost:8000/health",
            }
        ],
        "steps": [{"workspace": "other", "command": ["npm", "test"]}],
    }
    api = {"title": "Serve the items", "prompt": "Add GET /items."}
    client = {"title": "List the items", "prompt": "Call GET /items."}
    arguments = {
        "other_workspace": "client",
        "contract": contract,
        "this_task": api,
        "other_task": client,
    }
    async with serving(handler) as url, connected(url) as client_session:
        tools = {tool.name: tool for tool in (await client_session.list_tools()).tools}
        await client_session.call_tool("propose_paired_task", arguments)
    assert tools["propose_paired_task"].input_schema["required"] == [
        "other_workspace",
        "contract",
        "this_task",
        "other_task",
    ]
    assert (tools["propose_paired_task"].description or "").endswith(PROMPT_RECIPE)
    assert handler.calls == [
        ("tok-1", "propose_paired_task", {**arguments, "provider": "this"}),
    ]


async def test_a_habitat_need_passes_its_needs_and_reason() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("needs_habitat", {"needs": ["protoc"], "reason": "It compiles."})
    assert handler.calls == [
        ("tok-1", "needs_habitat", {"needs": ["protoc"], "reason": "It compiles."})
    ]


async def test_peer_mail_passes_its_text_and_a_check_passes_nothing() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("send_to_peer", {"text": "Does /v1/items page?"})
        await client.call_tool("check_peer", {})
    assert handler.calls == [
        ("tok-1", "send_to_peer", {"text": "Does /v1/items page?"}),
        ("tok-1", "check_peer", {}),
    ]


async def test_a_contract_change_request_passes_its_change_and_reason() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("request_contract_change", {"change": "Page.", "reason": "Long."})
    assert handler.calls == [
        ("tok-1", "request_contract_change", {"change": "Page.", "reason": "Long."})
    ]


async def test_an_appeal_and_its_answer_pass_their_arguments() -> None:
    handler = RecordingHandler()
    appeal = {"test": "spec/bug-regression/test_x.py", "kind": "behaviour", "reason": "Old."}
    answer = {"appeal": "A1", "verdict": "remove", "note": "The plan drops it."}
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("appeal_spec", appeal)
        await client.call_tool("answer_appeal", answer)
    assert handler.calls == [
        ("tok-1", "appeal_spec", appeal),
        ("tok-1", "answer_appeal", answer),
    ]


async def test_a_contract_revision_passes_the_parts_given_and_requires_pair_and_text() -> None:
    handler = RecordingHandler()
    step = {"workspace": "other", "command": ["npm", "test"], "env": {}}
    async with serving(handler) as url, connected(url) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        await client.call_tool("revise_contract", {"pair_id": "p1", "text": "New."})
        await client.call_tool(
            "revise_contract",
            {"pair_id": "p1", "text": "New.", "files": {"a.txt": "a"}, "steps": [step]},
        )
    assert tools["revise_contract"].input_schema["required"] == ["pair_id", "text"]
    assert handler.calls == [
        ("tok-1", "revise_contract", {"pair_id": "p1", "text": "New."}),
        (
            "tok-1",
            "revise_contract",
            {"pair_id": "p1", "text": "New.", "files": {"a.txt": "a"}, "steps": [step]},
        ),
    ]


async def test_a_page_fetch_passes_its_url() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("fetch_page", {"url": "https://example.com/"})
    assert handler.calls == [("tok-1", "fetch_page", {"url": "https://example.com/"})]


async def test_error_replies_become_tool_errors() -> None:
    handler = RecordingHandler(Reply("Call get_task first.", is_error=True))
    async with serving(handler) as url, connected(url) as client:
        result = await client.call_tool("give_up", {"reason": "nah"})
    assert result.is_error
    assert "Call get_task first." in read_text(result)


async def test_a_call_without_a_token_reaches_the_handler_with_an_empty_one() -> None:
    handler = RecordingHandler()
    async with serving(handler) as url, connected(url, token=None) as client:
        await client.call_tool("report_progress", {"note": "hi"})
    assert handler.calls == [("", "report_progress", {"note": "hi"})]


async def test_stop_closes_the_port() -> None:
    host = McpHost()
    url = await host.start(RecordingHandler())
    await host.stop()
    async with httpx2.AsyncClient() as http:
        with pytest.raises(httpx2.ConnectError):
            await http.get(url)


async def test_stopping_a_host_that_never_started_is_harmless() -> None:
    await McpHost().stop()


async def test_a_server_that_fails_to_start_closes_its_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(self: object, sockets: object = None) -> None:
        raise OSError("no sockets for you")

    sockets = Sockets()
    monkeypatch.setattr(mcp_host, "socket", sockets)
    monkeypatch.setattr("uvicorn.Server.serve", broken)
    with pytest.raises(HostFailed, match=r"^Orbit's MCP server failed to start\.$") as raised:
        await McpHost().start(RecordingHandler())
    assert isinstance(raised.value.__cause__, OSError)
    [made] = sockets.made
    assert made.fileno() == -1


async def test_a_server_that_cant_be_built_closes_its_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unbuildable(handler: object, lister: object) -> None:
        raise ValueError("no server for you")

    sockets = Sockets()
    monkeypatch.setattr(mcp_host, "socket", sockets)
    monkeypatch.setattr(mcp_host, "build_server", unbuildable)
    with pytest.raises(ValueError, match="no server for you"):
        await McpHost().start(RecordingHandler())
    [made] = sockets.made
    assert made.fileno() == -1


async def test_starting_cancelled_leaves_nothing_serving(monkeypatch: pytest.MonkeyPatch) -> None:
    serving = asyncio.Event()

    async def hang(self: object, sockets: object = None) -> None:
        serving.set()
        await asyncio.Event().wait()

    sockets = Sockets()
    monkeypatch.setattr(mcp_host, "socket", sockets)
    monkeypatch.setattr("uvicorn.Server.serve", hang)
    host = McpHost()
    starting = asyncio.create_task(host.start(RecordingHandler()))
    await eventually(serving.is_set)
    starting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await starting
    assert asyncio.all_tasks() == {asyncio.current_task()}
    [made] = sockets.made
    assert made.fileno() == -1
    await host.stop()


LISTINGS = {
    "tok-1": ToolListing((GET_TASK, COMPLETE_TASK), (GET_ISSUE,)),
    "tok-2": ToolListing((GET_TASK,)),
}


async def test_each_token_lists_its_own_orbit_tools_and_proxied_ones() -> None:
    lister = Lister(LISTINGS)
    async with serving(RecordingHandler(), lister) as url:
        async with connected(url, "tok-1") as client:
            first = {tool.name: tool for tool in (await client.list_tools()).tools}
        async with connected(url, "tok-2") as client:
            second = [tool.name for tool in (await client.list_tools()).tools]
    assert list(first) == [GET_TASK, COMPLETE_TASK, "github__get_issue_"]
    assert first["github__get_issue_"].description == "Get an issue."
    assert first["github__get_issue_"].input_schema == GET_ISSUE.tool.input_schema
    assert second == [GET_TASK]
    assert lister.asked == ["tok-1", "tok-2"]


async def test_a_call_to_a_proxied_name_goes_to_the_handler_with_the_token() -> None:
    handler = RecordingHandler(Reply("Issue 7: it's broken."))
    async with serving(handler, Lister(LISTINGS)) as url, connected(url) as client:
        result = await client.call_tool("github__get_issue_", {"number": 7})
    assert handler.calls == [("tok-1", "github__get_issue_", {"number": 7})]
    assert not result.is_error
    assert read_text(result) == "Issue 7: it's broken."


async def test_a_proxied_call_the_handler_refuses_is_an_error() -> None:
    handler = RecordingHandler(Reply("roles.coder doesn't allow github__create_issue.", True))
    async with serving(handler, Lister(LISTINGS)) as url, connected(url, "tok-2") as client:
        result = await client.call_tool("github__create_issue", None)
    assert handler.calls == [("tok-2", "github__create_issue", {})]
    assert result.is_error
    assert read_text(result) == "roles.coder doesn't allow github__create_issue."


async def test_a_proxied_call_whose_arguments_arent_an_object_is_refused() -> None:
    handler = RecordingHandler()
    async with serving(handler, Lister(LISTINGS)) as url, connected(url) as client:
        params = CallToolRequestParams.model_construct(name="github__x", arguments=[1])
        with pytest.warns(UserWarning, match="serialized value may not be as expected"):
            result = await client.session.send_request(
                CallToolRequest(params=params), CallToolResult
            )
    assert handler.calls == []
    assert result.is_error
    assert read_text(result) == "A tool's arguments are an object."


async def test_a_call_to_an_orbit_tool_still_reaches_orbits_tool() -> None:
    handler = RecordingHandler()
    async with serving(handler, Lister(LISTINGS)) as url, connected(url) as client:
        result = await client.call_tool("complete_task", {"summary": "done"})
    assert handler.calls == [("tok-1", "complete_task", {"summary": "done"})]
    assert read_text(result) == "ok"


INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "gateway-test", "version": "1"},
    },
}


async def initialize(address: str, host: str, token: str | None = "tok-1") -> httpx2.Response:
    headers = {
        "Host": host,
        "Accept": "application/json, text/event-stream",
        **({"Authorization": f"Bearer {token}"} if token else {}),
    }
    async with httpx2.AsyncClient() as http:
        return await http.post(f"http://{address}/mcp", json=INITIALIZE, headers=headers)


@asynccontextmanager
async def listening(listen: str, issued: set[str] | None = None) -> AsyncIterator[int]:
    tokens = {"tok-1"} if issued is None else issued
    host = McpHost(listen)
    url = await host.start(RecordingHandler(), is_issued=tokens.__contains__)
    try:
        yield int(url.split(":")[2].split("/")[0])
    finally:
        await host.stop()


async def test_with_a_listen_address_it_answers_there_the_gateways_host_and_a_token() -> None:
    async with listening("127.0.0.2") as port:
        answer = await initialize(f"127.0.0.2:{port}", f"127.0.0.1:{port}")
    assert answer.status_code == 200
    assert answer.headers.get("mcp-session-id")


async def test_an_issued_tokens_call_there_reaches_the_handler_with_the_token() -> None:
    handler = RecordingHandler()
    host = McpHost("127.0.0.2")
    url = await host.start(handler, is_issued={"tok-1"}.__contains__)
    port = int(url.split(":")[2].split("/")[0])
    headers = {"Authorization": "Bearer tok-1", "Host": f"127.0.0.1:{port}"}
    try:
        async with (
            httpx2.AsyncClient(headers=headers) as http,
            Client(streamable_http_client(f"http://127.0.0.2:{port}/mcp", http_client=http)) as c,
        ):
            await c.call_tool(GET_TASK, {})
    finally:
        await host.stop()
    assert handler.calls == [("tok-1", GET_TASK, {})]


async def test_a_request_there_naming_another_host_is_misdirected() -> None:
    async with listening("127.0.0.2") as port:
        answer = await initialize(f"127.0.0.2:{port}", "evil:80")
    assert answer.status_code == 421


async def test_a_request_there_without_a_token_is_unauthorized() -> None:
    async with listening("127.0.0.2") as port:
        answer = await initialize(f"127.0.0.2:{port}", f"127.0.0.1:{port}", token=None)
    assert (answer.status_code, answer.text) == (401, mcp_host.UNISSUED_TOKEN)
    assert answer.headers["www-authenticate"] == "Bearer"


async def test_a_request_there_with_a_token_orbit_didnt_issue_opens_no_session() -> None:
    async with listening("127.0.0.2") as port:
        answer = await initialize(f"127.0.0.2:{port}", f"127.0.0.1:{port}", token="x")
    assert (answer.status_code, answer.text) == (401, mcp_host.UNISSUED_TOKEN)
    assert "mcp-session-id" not in answer.headers


async def test_a_request_there_with_a_revoked_token_is_unauthorized() -> None:
    issued = {"tok-1"}
    async with listening("127.0.0.2", issued) as port:
        served = await initialize(f"127.0.0.2:{port}", f"127.0.0.1:{port}")
        issued.discard("tok-1")
        revoked = await initialize(f"127.0.0.2:{port}", f"127.0.0.1:{port}")
    assert (served.status_code, revoked.status_code) == (200, 401)


async def test_a_host_started_without_a_check_takes_no_token_from_beyond_loopback() -> None:
    host = McpHost("127.0.0.2")
    url = await host.start(RecordingHandler())
    port = int(url.split(":")[2].split("/")[0])
    try:
        answer = await initialize(f"127.0.0.2:{port}", f"127.0.0.1:{port}")
    finally:
        await host.stop()
    assert answer.status_code == 401


async def test_with_a_listen_address_loopback_still_takes_requests_without_a_token() -> None:
    async with listening("127.0.0.2") as port:
        answer = await initialize(f"127.0.0.1:{port}", f"127.0.0.1:{port}", token=None)
    assert answer.status_code == 200


def has_ipv6() -> bool:
    try:
        with socket.socket(socket.AF_INET6) as probe:
            probe.bind(("::1", 0))
    except OSError:
        return False
    return True


@pytest.mark.parametrize("listen", ["0.0.0.0", "::"])
async def test_listening_on_every_address_takes_loopback_in_and_gates_the_rest(
    listen: str,
) -> None:
    async with listening(listen) as port:
        local = await initialize(f"127.0.0.1:{port}", f"127.0.0.1:{port}", token=None)
        beyond = await initialize(f"127.0.0.2:{port}", f"127.0.0.1:{port}", token="x")
    assert (local.status_code, beyond.status_code) == (200, 401)


@pytest.mark.skipif(not has_ipv6(), reason="this machine has no IPv6 loopback")
async def test_listening_on_every_ipv6_address_takes_ipv6_loopback_in_without_a_token() -> None:
    async with listening("::") as port:
        answer = await initialize(f"[::1]:{port}", f"127.0.0.1:{port}", token=None)
    assert answer.status_code == 200


async def test_listening_on_loopback_alone_serves_there_without_a_token() -> None:
    async with listening("127.0.0.1") as port:
        answer = await initialize(f"127.0.0.1:{port}", f"127.0.0.1:{port}", token=None)
    assert answer.status_code == 200


@pytest.mark.parametrize("listen", ["::0", "::ffff:127.0.0.1"])
async def test_another_spelling_of_every_address_or_loopback_serves_loopback_without_a_token(
    listen: str,
) -> None:
    canonical = HabitatSettings(mcp_listen=listen).mcp_listen
    assert canonical is not None
    async with listening(canonical) as port:
        answer = await initialize(f"127.0.0.1:{port}", f"127.0.0.1:{port}", token=None)
    assert answer.status_code == 200


async def test_an_ipv6_listen_address_is_listened_on() -> None:
    async with listening("::1") as port:
        answer = await initialize(f"[::1]:{port}", f"127.0.0.1:{port}")
    assert answer.status_code == 200


async def test_a_listen_address_that_cant_be_bound_closes_the_loopback_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sockets = Sockets()
    monkeypatch.setattr(mcp_host, "socket", sockets)
    with pytest.raises(HostFailed):
        await McpHost("192.0.2.1").start(RecordingHandler())
    assert [made.fileno() for made in sockets.made] == [-1, -1]


async def test_a_listen_address_that_cant_be_bound_fails_the_host_naming_it_and_why() -> None:
    with pytest.raises(HostFailed) as raised:
        await McpHost("192.0.2.1").start(RecordingHandler())
    assert isinstance(raised.value.__cause__, OSError)
    assert str(raised.value) == (
        f"Orbit's MCP server: Can't listen on 192.0.2.1: {os.strerror(errno.EADDRNOTAVAIL)}"
    )


async def test_a_repair_and_a_referral_pass_their_arguments_to_the_handler() -> None:
    handler = RecordingHandler()
    repair = {"appeal": "A1", "files": ["spec/bug-regression/test_x.py"], "note": "Imported it."}
    varied = repair | {"hidden": ["spec/bug-regression/test_y.py"]}
    referral = {"appeal": "A1", "reason": "It would assert another value."}
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("repair_proof", repair)
        await client.call_tool("repair_proof", varied)
        await client.call_tool("refer_appeal", referral)
    assert handler.calls == [
        ("tok-1", "repair_proof", repair),
        ("tok-1", "repair_proof", varied),
        ("tok-1", "refer_appeal", referral),
    ]


async def test_the_scenario_tools_pass_their_arguments_to_the_handler() -> None:
    handler = RecordingHandler()
    proposal = {
        "title": "A late login is refused",
        "sentence": "Given an expired token, When a user logs in, Then the login is refused.",
        "needs": ["3"],
        "interface": "POST /login",
        "without": "an expired token still logs in",
        "adds": "a token expires at the second it names",
    }
    save = {"id": 1, "files": [".orbit-hidden/test_x.py"], "command": ["pytest"]}
    judgement = {"scenario": 1, "verdict": "code", "words": "It lets the login in."}
    async with serving(handler) as url, connected(url) as client:
        await client.call_tool("propose_scenario", proposal)
        await client.call_tool("save_scenario", save)
        await client.call_tool("list_scenarios", {})
        await client.call_tool("read_scenario", {"id": 1})
        await client.call_tool("judge_scenario", judgement)
    assert handler.calls == [
        ("tok-1", "propose_scenario", proposal),
        ("tok-1", "save_scenario", save),
        ("tok-1", "list_scenarios", {}),
        ("tok-1", "read_scenario", {"id": 1}),
        ("tok-1", "judge_scenario", judgement),
    ]
