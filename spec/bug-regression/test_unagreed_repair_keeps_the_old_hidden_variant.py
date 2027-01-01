from orbit.protocol import TurnEndReason
from tests.agent_fakes import Call, FakeStore, Script
from tests.habitat_fakes import FakeCheckouts
from tests.test_appeal_repairs import (
    NEW_VARIANT_FILE,
    OLD_VARIANT_FILE,
    OLD_VARIANT_TEXT,
    VARIANT_EDITS,
    VARIANT_PROOF,
    Heard,
    appeals,
    completes,
    open_rig,
    place_rig,
    read_stored_variant,
    repairs,
    with_variant,
)
from tests.waiting import eventually

REFERRING = {"appeal": "A1", "reason": "It would assert another value."}


async def test_a_repair_referred_after_its_variants_proofs_went_unread_keeps_the_old_variant() -> (
    None
):
    stores: list[FakeStore] = []

    def cast(heard: Heard, checkouts: FakeCheckouts) -> tuple[Script, ...]:
        repair = repairs(heard, checkouts, VARIANT_EDITS, with_variant(NEW_VARIANT_FILE), REFERRING)

        async def unreadable_then_repairs(call: Call) -> TurnEndReason:
            stores[0].proofs_read_failure = "disk gone"
            return await repair(call)

        return appeals(heard, "repair"), unreadable_then_repairs, completes(heard)

    placed = await place_rig(cast, VARIANT_PROOF)
    stores.append(placed.store)
    rig = await open_rig(placed)
    await eventually(lambda: len(rig.heard.planner) == 1)
    placed.store.proofs_read_failure = None

    refused, referred = rig.heard.repaired
    assert refused.is_error and not referred.is_error
    assert (rig.appeal().state, rig.appeal().agreed) == ("open", {})
    assert await read_stored_variant(rig) == {OLD_VARIANT_FILE: OLD_VARIANT_TEXT}
    await rig.close()
