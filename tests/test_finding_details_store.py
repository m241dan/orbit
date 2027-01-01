from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, SessionStore, StorageFailed
from orbit.agent.domain.finding_details import FindingDetail, KeptFinding, KeptProof
from orbit.agent.domain.proofs import Proof
from tests.agent_fakes import FakeStore
from tests.store_views import Opener, database

AT = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)
TEST_FILE = "spec/bug-regression/test_parse.py"
VARIANT = {"spec/bug-regression/test_parse_boundary.py": "assert 'zebra-quartz-7'\n"}
DETAIL = FindingDetail("s1", "batch-1", "2", "F1", "parse() crashes.")
PROOF = Proof(
    session_id="s1",
    batch="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={TEST_FILE: "def test_parse(): ...\n"},
    command=("pytest", TEST_FILE),
    place=None,
    note="",
    output="E   assert 2 == 3",
    at=AT,
)
KEPT = KeptProof("test", dict(PROOF.files), PROOF.command, PROOF.output, "confirmed")


@pytest.fixture(params=["fake", "sqlite"])
async def store(
    request: pytest.FixtureRequest, open_store: Opener, workspace: Path
) -> SessionStore:
    if request.param == "fake":
        return FakeStore()
    return await open_store(workspace)


async def test_a_saved_detail_loads_with_no_proof_before_one_is_kept(store: SessionStore) -> None:
    await store.save_finding_details((DETAIL,))

    assert await store.load_finding("s1", "2", "F1") == KeptFinding(DETAIL)


async def test_a_later_save_of_a_finding_replaces_its_note(store: SessionStore) -> None:
    noted = replace(DETAIL, note="Proved by a test.")
    other = replace(DETAIL, finding="F2", body="Another.")

    await store.save_finding_details((DETAIL, other))
    await store.save_finding_details((noted,))

    assert await store.load_finding("s1", "2", "F1") == KeptFinding(noted)
    assert await store.load_finding("s1", "2", "F2") == KeptFinding(other)


async def test_a_detail_loads_with_the_newest_proof_of_its_review_and_finding(
    store: SessionStore,
) -> None:
    await store.save_finding_details((DETAIL,))
    await store.save_proof(replace(PROOF, output="first"))
    await store.save_proof(replace(PROOF, state="landed"))
    await store.save_proof(replace(PROOF, batch="batch-2", output="another review's"))
    await store.save_proof(replace(PROOF, finding="F2", output="another finding's"))
    await store.save_proof(replace(PROOF, session_id="s2", output="another session's"))

    assert await store.load_finding("s1", "2", "F1") == KeptFinding(
        DETAIL, replace(KEPT, state="landed")
    )


async def test_a_proof_with_a_hidden_variant_loads_saying_so_without_its_files(
    store: SessionStore,
) -> None:
    await store.save_finding_details((DETAIL,))
    await store.save_proof(replace(PROOF, hidden=VARIANT))

    assert await store.load_finding("s1", "2", "F1") == KeptFinding(
        DETAIL, replace(KEPT, hidden="with_hidden_variant")
    )


async def test_a_finding_the_store_keeps_no_detail_of_loads_as_none(store: SessionStore) -> None:
    await store.save_finding_details((DETAIL,))
    await store.save_proof(replace(PROOF, finding="F2"))

    assert await store.load_finding("s1", "2", "F2") is None
    assert await store.load_finding("s1", "3", "F1") is None
    assert await store.load_finding("s2", "2", "F1") is None


async def test_deleting_the_session_deletes_its_details_and_keeps_anothers(
    store: SessionStore,
) -> None:
    kept = replace(DETAIL, session_id="s2")
    await store.save_finding_details((DETAIL, kept))

    await store.delete("s1")

    assert await store.load_finding("s1", "2", "F1") is None
    assert await store.load_finding("s2", "2", "F1") == KeptFinding(kept)


async def test_a_failed_save_of_a_fake_keeps_none_of_its_details() -> None:
    store = FakeStore()
    store.finding_details_failure = "disk full"

    with pytest.raises(StorageFailed):
        await store.save_finding_details((DETAIL,))

    assert await store.load_finding("s1", "2", "F1") is None


async def test_a_save_the_database_refuses_partway_keeps_none_of_its_details(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    with database(state) as connection:
        connection.execute(
            "CREATE TRIGGER refuse_second BEFORE INSERT ON finding_details"
            " WHEN NEW.finding = 'F2' BEGIN SELECT RAISE(ABORT, 'no room'); END"
        )

    with pytest.raises(StorageFailed):
        await store.save_finding_details((DETAIL, replace(DETAIL, finding="F2")))

    assert await store.load_finding("s1", "2", "F1") is None


async def test_details_survive_reopening_the_store(open_store: Opener, workspace: Path) -> None:
    store = await open_store(workspace)
    await store.save_finding_details((DETAIL,))
    await store.close()

    reopened = await open_store(workspace)

    assert await reopened.load_finding("s1", "2", "F1") == KeptFinding(DETAIL)


async def test_a_store_from_before_details_were_kept_opens_and_keeps_them_from_then_on(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    proof_id = await store.save_proof(PROOF)
    await store.close()
    with database(state) as connection:
        connection.execute("ALTER TABLE recipe_images DROP COLUMN verify")
        connection.execute("DROP TABLE finding_details")
        connection.execute(
            "DELETE FROM schema_version"
            " WHERE version > (SELECT max(version) - 2 FROM schema_version)"
        )

    reopened = await open_store(workspace)
    missing = await reopened.load_finding("s1", "2", "F1")
    await reopened.save_finding_details((DETAIL,))

    assert missing is None
    assert (await reopened.load_proof(proof_id)) is not None
    assert await reopened.load_finding("s1", "2", "F1") == KeptFinding(DETAIL, KEPT)


async def test_a_proof_row_that_isnt_a_valid_proof_is_read_as_a_failed_read(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save_finding_details((DETAIL,))
    await store.save_proof(PROOF)
    with database(state) as connection:
        connection.execute("UPDATE finding_proofs SET kind = 'danced'")

    with pytest.raises(ReadFailed, match="finding proof 1"):
        await store.load_finding("s1", "2", "F1")
