"""Each workspace's habitat record, as the SQLite store and its fake keep it."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, StorageFailed, StoreFailed
from orbit.agent.domain.habitat_proofs import PROOFS_KEPT, HabitatProof
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from tests.agent_fakes import FakeStore
from tests.store_views import Opener, database, open_view

PROVEN = datetime(2026, 12, 13, 9, 30, 15, 250, tzinfo=timezone(timedelta(hours=2)))


def full_record(workspace_id: str) -> HabitatRecord:
    """A habitat record of the workspace ``workspace_id`` with every field set."""
    return HabitatRecord(
        workspace_id=workspace_id,
        source="configured",
        dockerfile_path="deploy/Containerfile",
        target="toolchain",
        base_digest="sha256:base",
        habitat_digest="sha256:habitat",
        slice_digest="sha256:slice",
        inputs={"uv.lock": "a1b2", "package-lock.json": "c3d4"},
        verify=(VerificationStep(name="Unit tests", command=("uv", "run", "pytest")),),
        allowed_hosts=("cdn.playwright.dev", "pypi.internal"),
        state="proven",
        built_at_commit="0123abcd",
        proven_at=PROVEN,
        last_failure="the last build ran out of disk",
    )


def test_a_started_habitat_is_not_built_with_no_digests_inputs_or_proofs() -> None:
    origin = HabitatOrigin("repository", "Dockerfile", None)
    assert start_habitat("w1", origin, ("pypi.internal",), "no Dockerfile") == HabitatRecord(
        workspace_id="w1",
        source="repository",
        dockerfile_path="Dockerfile",
        target=None,
        base_digest=None,
        habitat_digest=None,
        slice_digest=None,
        inputs={},
        verify=(),
        allowed_hosts=("pypi.internal",),
        state="none",
        built_at_commit=None,
        proven_at=None,
        last_failure="no Dockerfile",
    )


async def test_a_habitat_saved_is_loaded_whole_after_reopening(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    assert await store.load_habitat() is None
    record = full_record(store.workspace_id)
    await store.save_habitat(record)
    await store.close()
    assert await (await open_store(workspace)).load_habitat() == record


async def test_a_habitat_saved_again_replaces_the_one_saved(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save_habitat(full_record(store.workspace_id))
    fresh = start_habitat(store.workspace_id, HabitatOrigin("repository", None, None), ())
    await store.save_habitat(fresh)
    assert await store.load_habitat() == fresh


async def test_the_fake_store_keeps_the_habitat_saved_as_the_real_one_does() -> None:
    store = FakeStore()
    assert await store.load_habitat() is None
    await store.save_habitat(full_record("w1"))
    assert await store.load_habitat() == full_record("w1")


async def test_the_fake_store_refuses_a_habitat_of_another_workspace() -> None:
    store = FakeStore(workspace_id="w1")
    with pytest.raises(StoreFailed, match="the habitat of the workspace w2"):
        await store.save_habitat(full_record("w2"))
    assert await store.load_habitat() is None


async def test_a_habitat_of_another_workspace_is_refused_leaving_its_record(
    state: Path, workspace: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    store = await open_view(state, workspace)
    try:
        registry = WorkspaceRegistry(store.store)
        other_id = (await registry.find_or_register(str(other))).workspace_id
        kept = full_record(other_id)
        await store.store.save_habitat(other_id, kept)
        with pytest.raises(StoreFailed, match=f"the habitat of the workspace {other_id}"):
            await store.save_habitat(replace(kept, state="broken", allowed_hosts=()))
        assert await store.store.load_habitat(other_id) == kept
        assert await store.load_habitat() is None
    finally:
        await store.close()


async def test_a_habitat_of_an_unregistered_workspace_writes_no_row(
    state: Path, workspace: Path
) -> None:
    store = await open_view(state, workspace)
    try:
        with pytest.raises(StoreFailed, match="the habitat of the workspace nowhere"):
            await store.save_habitat(full_record("nowhere"))
    finally:
        await store.close()
    with database(state) as connection:
        assert connection.execute("SELECT count(*) FROM habitats").fetchone() == (0,)


async def test_another_workspaces_habitat_is_none(
    state: Path, workspace: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    store = await open_view(state, workspace)
    try:
        await store.save_habitat(full_record(store.workspace_id))
        registry = WorkspaceRegistry(store.store)
        other_id = (await registry.find_or_register(str(other))).workspace_id
        assert await store.store.load_habitat(other_id) is None
    finally:
        await store.close()


async def test_purging_a_workspace_deletes_its_habitat_and_proofs(
    state: Path, workspace: Path
) -> None:
    store = await open_view(state, workspace)
    try:
        await store.save_habitat(full_record(store.workspace_id))
        with database(state) as connection:
            connection.execute(
                "INSERT INTO habitat_proofs (workspace_id, id, digest, commit_id, started)"
                " VALUES (?, 1, 'sha256:slice', '0123abcd', '2026-12-13T07:30:00+00:00')",
                (store.workspace_id,),
            )
        await WorkspaceRegistry(store.store).purge(store.workspace_id)
        assert await store.load_habitat() is None
    finally:
        await store.close()
    with database(state) as connection:
        assert connection.execute("SELECT count(*) FROM habitat_proofs").fetchone() == (0,)


@pytest.mark.parametrize(
    ("column", "value"),
    [("inputs", "{oops"), ("verify", '[{"name": 1}]'), ("state", "gone")],
)
async def test_a_habitat_row_that_isnt_a_valid_record_fails_to_read(
    open_store: Opener, state: Path, workspace: Path, column: str, value: str
) -> None:
    store = await open_store(workspace)
    await store.save_habitat(full_record(store.workspace_id))
    with database(state) as connection:
        connection.execute(f"UPDATE habitats SET {column} = ?", (value,))
    with pytest.raises(ReadFailed, match=f"the habitat of the workspace {store.workspace_id}"):
        await store.load_habitat()


async def test_a_habitat_saved_once_the_store_is_closed_fails_as_storage(
    store: SqliteStore,
) -> None:
    await store.close()
    with pytest.raises(StorageFailed, match="Couldn't save the habitat to"):
        await store.save_habitat("w1", replace(full_record("w1"), state="stale"))


def proof_of(outcome: str, output: str) -> HabitatProof:
    """A habitat proof that came out as ``outcome``, printing ``output``."""
    return HabitatProof(
        digest="sha256:slice",
        commit="0123abcd",
        started=PROVEN,
        finished=PROVEN + timedelta(minutes=2),
        outcome="passed" if outcome == "passed" else "failed",
        output=output,
    )


async def test_habitat_proofs_are_numbered_in_each_workspace(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    store = await open_store(workspace)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    other = await open_store(other_dir)

    assert await store.save_habitat_proof(proof_of("passed", "")) == 1
    assert await store.save_habitat_proof(proof_of("failed", "Lint failed")) == 2
    assert await other.save_habitat_proof(proof_of("passed", "")) == 1

    with database(state) as connection:
        rows = connection.execute(
            "SELECT id, digest, commit_id, started, finished, outcome, output"
            " FROM habitat_proofs WHERE workspace_id = ? ORDER BY id",
            (store.workspace_id,),
        ).fetchall()
    assert rows == [
        (1, "sha256:slice", "0123abcd", STARTED, FINISHED, "passed", ""),
        (2, "sha256:slice", "0123abcd", STARTED, FINISHED, "failed", "Lint failed"),
    ]


STARTED = "2026-12-13T07:30:15.000250+00:00"
FINISHED = "2026-12-13T07:32:15.000250+00:00"


async def test_a_habitat_proof_saved_once_the_store_is_closed_fails_as_storage(
    store: SqliteStore,
) -> None:
    await store.close()
    with pytest.raises(StorageFailed, match="Couldn't save a habitat proof to"):
        await store.save_habitat_proof("w1", proof_of("passed", ""))


async def test_the_fake_store_keeps_the_proofs_in_order() -> None:
    store = FakeStore()
    assert await store.save_habitat_proof(proof_of("passed", "")) == 1
    assert store.proofs_kept == [proof_of("passed", "")]


async def test_the_store_keeps_only_the_newest_proofs_numbering_on(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    extra = 3
    numbers = [
        await store.save_habitat_proof(proof_of("failed", f"run {n}"))
        for n in range(1, PROOFS_KEPT + extra + 1)
    ]

    assert numbers == list(range(1, PROOFS_KEPT + extra + 1))
    with database(state) as connection:
        rows = connection.execute(
            "SELECT id, output FROM habitat_proofs WHERE workspace_id = ? ORDER BY id",
            (store.workspace_id,),
        ).fetchall()
    assert rows == [(n, f"run {n}") for n in range(extra + 1, PROOFS_KEPT + extra + 1)]
    assert await store.save_habitat_proof(proof_of("passed", "")) == PROOFS_KEPT + extra + 1


async def test_trimming_one_workspaces_proofs_leaves_another_workspaces_alone(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    store = await open_store(workspace)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    other = await open_store(other_dir)

    assert await other.save_habitat_proof(proof_of("passed", "other's")) == 1
    for n in range(1, PROOFS_KEPT + 2):
        await store.save_habitat_proof(proof_of("failed", f"run {n}"))

    with database(state) as connection:
        rows = connection.execute(
            "SELECT id, output FROM habitat_proofs WHERE workspace_id = ?",
            (other.workspace_id,),
        ).fetchall()
    assert rows == [(1, "other's")]
    assert await other.save_habitat_proof(proof_of("passed", "")) == 2


async def test_the_fake_store_keeps_only_the_newest_proofs_numbering_on() -> None:
    store = FakeStore()
    extra = 3
    numbers = [
        await store.save_habitat_proof(proof_of("failed", f"run {n}"))
        for n in range(1, PROOFS_KEPT + extra + 1)
    ]

    assert numbers == list(range(1, PROOFS_KEPT + extra + 1))
    assert store.proofs_kept == [
        proof_of("failed", f"run {n}") for n in range(extra + 1, PROOFS_KEPT + extra + 1)
    ]
    assert await store.save_habitat_proof(proof_of("passed", "")) == PROOFS_KEPT + extra + 1
