import asyncio
from datetime import timedelta

import pytest

from orbit.agent.application.check_slots import CheckSlots
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import (
    FindingsUnread,
    RoundEnd,
    RoundRequest,
    RoundStart,
    StoreFailed,
    TreeFailed,
)
from orbit.agent.application.verifier import Verification
from orbit.agent.domain.background_findings import NO_FINDINGS, FindingsRead
from orbit.agent.domain.background_tests import ROUND_OVERTIME
from orbit.agent.domain.habitat_settings import DEFAULT_MEMORY_MB
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import Notice
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal
from orbit.tracing import AttributeKey, SpanName
from tests.agent_fakes import (
    NO_TREE,
    START,
    FakeTree,
    Steps,
    greeted,
    halt_of,
    queued,
    session_for,
)
from tests.background_fakes import background_set
from tests.habitat_fakes import CHECKOUTS, FakeCheckouts
from tests.habitat_hosts import detection_of
from tests.habitat_path import LOCAL_HABITATS, LOCAL_MIRROR
from tests.local_runtime import LocalRuntime
from tests.memory_fakes import RankedMemory
from tests.round_fakes import FakeSleep, Starts
from tests.telemetry_helpers import Traced

SKIPPING = FindingsRead((), ("a.txt",), "whole")
REQUEST = RoundRequest(
    "ws", "fast", (VerificationStep("Smoke", ("smoke",)),), timedelta(minutes=30)
)


async def test_a_round_starts_while_another_run_holds_the_only_check_slot() -> None:
    steps = Steps(True)
    sleep = FakeSleep()
    session, _, _ = session_for(verification=Verification(steps), clock=lambda: START, sleep=sleep)
    session.start_background()
    await detection_of(session).wait_detected()
    session.check_slots = CheckSlots(1)
    starts = Starts()

    assert await session.check_slots.acquire("other-workspace", "s", "t1")
    async with asyncio.timeout(5):
        ended = await session.run_background_round(REQUEST, starts)
    taken = session.check_slots.taken
    session.check_slots.release()
    await session.close()

    assert ended == RoundEnd("finished", "base")
    assert starts.heard == [RoundStart("base", START)]
    assert (steps.runs, taken) == (["Smoke"], 1)
    assert sleep.lengths == [REQUEST.length + ROUND_OVERTIME]


async def test_a_hosts_round_traces_its_steps_under_the_span_current_as_it_runs() -> None:
    traced = Traced()
    session, _, _ = session_for(
        verification=Verification(Steps(True)), sleep=FakeSleep(), telemetry=traced.telemetry
    )
    session.start_background()
    await detection_of(session).wait_detected()

    with traced.telemetry.span("round"):
        await session.run_background_round(REQUEST, Starts())
    await session.close()

    [parent] = traced.spans("round")
    [step] = traced.spans(SpanName.VERIFY_STEP)
    assert parent.context is not None
    assert step.parent is not None
    assert step.parent.span_id == parent.context.span_id
    assert (step.attributes or {})[AttributeKey.VERIFY_STEP_NAME] == "Smoke"


async def test_a_round_in_a_workspace_that_isnt_a_repository_is_broken_unstarted() -> None:
    session, _, _ = session_for(tree=NO_TREE)
    starts = Starts()

    ended = await session.run_background_round(REQUEST, starts)
    await session.close()

    assert ended == RoundEnd("broken", None, word_work_refusal(NOT_A_REPOSITORY))
    assert starts.heard == []


async def test_a_round_holds_the_configured_limit_last_on_the_hosts_shared_memory() -> None:
    memory_mb = DEFAULT_MEMORY_MB + 1024
    session, _, _ = session_for(
        habitats=LOCAL_HABITATS.model_copy(update={"memory_mb": memory_mb}),
        habitat_runtime=LocalRuntime(),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
        tree=FakeTree(),
    )
    memory = RankedMemory()
    session.container_memory = memory

    await session.run_background_round(REQUEST, Starts())
    await session.close()

    assert memory.holds == [("ws", "background-fast", convert_megabytes(memory_mb), "last")]


async def test_a_hosts_background_sets_are_those_that_say_background() -> None:
    on, off = background_set("mutation"), background_set("fuzz", "off")
    session, _, _ = session_for(sets=(on, off, background_set("bench", "none")))

    found = session.find_background_sets()
    await session.close()

    assert found == (on, off)


async def test_a_host_is_ready_for_background_rounds_once_its_habitat_is_proven() -> None:
    session, _, _ = session_for()
    unproven = session.find_background_readiness()
    session.start_background()
    await detection_of(session).wait_detected()

    ready = session.find_background_readiness()
    await session.close()

    assert (unproven, ready) == ("no_habitat", "ready")


async def test_a_read_only_host_isnt_ready_for_background_rounds() -> None:
    session, _, _ = session_for(owner=WorkspaceOwner(pid=42))

    readiness = session.find_background_readiness()
    await session.close()

    assert readiness == "read_only"


async def test_a_halted_host_isnt_ready_for_background_rounds() -> None:
    session, _, _ = session_for()
    halt_of(session).fail(FailedWrite.EVENT_LOG, StoreFailed("disk full"))

    readiness = session.find_background_readiness()
    await session.close()

    assert readiness == "halted"


async def test_a_hosts_branch_commit_is_its_trees_base() -> None:
    session, _, _ = session_for(tree=FakeTree())

    commit = await session.find_branch_commit()
    await session.close()

    assert commit == "base"


async def test_a_host_that_isnt_a_repository_has_no_branch_commit() -> None:
    session, _, _ = session_for(tree=NO_TREE)

    with pytest.raises(TreeFailed) as failed:
        await session.find_branch_commit()
    await session.close()

    assert str(failed.value) == word_work_refusal(NOT_A_REPOSITORY)


async def test_a_hosts_note_is_published_as_a_notice() -> None:
    session, _, _ = session_for()
    await greeted(session)
    queued(session)

    session.note("Background test mutation is broken.")
    heard = queued(session)
    await session.close()

    assert heard == [Notice(message="Background test mutation is broken.")]


async def test_a_host_no_plane_serves_has_no_background_agents_to_list_or_cancel() -> None:
    session, _, _ = session_for()

    session.background_tests.kick_for(session.workspace_id)
    listed = session.background_tests.find_agents(session.workspace_id)
    cancelled = session.background_tests.cancel(session.workspace_id, "background-fuzz")
    await session.close()

    assert (listed, cancelled) == ((), False)


async def test_a_hosts_findings_are_read_from_its_sets_kept_folder_by_the_given_reader() -> None:
    read_paths: list[str] = []

    def read_folder(path: str) -> FindingsRead:
        read_paths.append(path)
        return SKIPPING

    session, _, _ = session_for(
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR),
        read_findings_folder=read_folder,
        workspace_id="ws",
    )

    read = await session.read_findings("fuzz")
    await session.close()

    assert read == SKIPPING
    assert read_paths == [f"{CHECKOUTS}/ws/kept-fuzz/findings"]


async def test_a_hosts_findings_are_unread_when_its_kept_folder_cant_be_made() -> None:
    checkouts = FakeCheckouts()
    checkouts.keep_failure = "disk full"
    session, _, _ = session_for(habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR))

    with pytest.raises(FindingsUnread, match="disk full"):
        await session.read_findings("fuzz")
    await session.close()


async def test_a_host_of_a_plain_directory_has_no_findings() -> None:
    session, _, _ = session_for(tree=NO_TREE)

    read = await session.read_findings("fuzz")
    await session.close()

    assert read == NO_FINDINGS
