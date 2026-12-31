import asyncio
from dataclasses import replace

from orbit.agent.application.ports import Reply
from orbit.agent.domain.habitat_waits import word_need_proven
from tests.agent_fakes import Call, FakeTree
from tests.habitat_hosts import detection_of
from tests.held_needs import Coder, proposes_once, runs_protoc, start_asking, until_ended
from tests.recipe_hosts import NEW_SLICE, Rig


async def test_a_need_held_while_the_habitat_broke_is_proven_by_the_fix_landing_it() -> None:
    made: list[Rig] = []
    gate = asyncio.Event()

    async def breaks_habitat(call: Call, coder: Coder) -> None:
        rig = made[0]
        broken = replace(rig.record, state="broken", last_failure="the rebuild failed")
        await detection_of(rig.session).change(broken)
        gate.set()

    coder = Coder(runs_protoc, breaks_habitat)
    rig = await start_asking(coder, proposes_once(made, gate), made=made)
    await until_ended(rig)

    need, command = coder.replies
    assert need == Reply(word_need_proven(("protoc",), ()))
    assert (rig.record.state, rig.record.slice_digest) == ("proven", NEW_SLICE)
    assert command.text.startswith("Exit status 0.")
    assert rig.images_of("command") == [(FakeTree.path, NEW_SLICE)]
    assert rig.session._board.get("1").status == "completed"
    await rig.session.close()
