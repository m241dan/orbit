import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, SessionStore, StorageFailed
from orbit.agent.domain.proofs import OfferedCommand, Proof, ProofFiling, StoredProof
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from tests.agent_fakes import FakeStore
from tests.store_views import Opener, database

PROOF = Proof(
    session_id="s1",
    batch="b3",
    finding="F2",
    commit="0123abcd",
    kind="rule",
    files={"spec/lint/no_eval.yml": "rule: no-eval\n", "spec/lint/bad.py": "eval(x)\n"},
    command=("semgrep", "--config", "spec/lint/no_eval.yml"),
    place="src/app.py",
    note="eval of user input",
    output="src/app.py:3: no-eval",
    at=datetime(2026, 3, 14, 9, 26, 53, 589793, tzinfo=UTC),
)

RULE_FILE = "spec/lint/bad.py"
TEST_FILE = "spec/bug-regression/test_parse.py"

TEST_PROOF = replace(
    PROOF,
    finding="F3",
    kind="test",
    files={"spec/bug-regression/test_parse.py": "def test_parse(): ...\n"},
    command=("pytest", "spec/bug-regression/test_parse.py"),
    place=None,
    note="parse drops the last line",
)


@dataclass(frozen=True)
class Stores:
    """The store of workspace A and the store of workspace B, kept in the same place."""

    store: SessionStore
    other: SessionStore


async def sqlite_stores(open_store: Opener, workspace: Path, tmp_path: Path) -> Stores:
    store = await open_store(workspace)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    other_id = (await WorkspaceRegistry(store.store).find_or_register(str(other_dir))).workspace_id
    return Stores(store, store.store.workspace_view(other_id))


@pytest.fixture(params=["fake", "sqlite"])
async def stores(
    request: pytest.FixtureRequest, open_store: Opener, workspace: Path, tmp_path: Path
) -> Stores:
    if request.param == "fake":
        return Stores(FakeStore(), FakeStore(workspace_id="w2"))
    return await sqlite_stores(open_store, workspace, tmp_path)


async def test_a_saved_proof_is_loaded_and_listed_as_saved(stores: Stores) -> None:
    proof_id = await stores.store.save_proof(PROOF)

    assert await stores.store.load_proof(proof_id) == StoredProof(id=proof_id, proof=PROOF)
    assert await stores.store.list_path_proofs("s1", RULE_FILE) == [
        StoredProof(id=proof_id, proof=PROOF)
    ]


async def test_a_proofs_folder_command_is_saved_and_loaded_with_it(stores: Stores) -> None:
    given = replace(TEST_PROOF, folder_command=("pytest", "spec/bug-regression"))
    proof_id = await stores.store.save_proof(given)

    assert await stores.store.load_proof(proof_id) == StoredProof(id=proof_id, proof=given)


async def test_a_proofs_hidden_variant_is_saved_and_loaded_with_it(stores: Stores) -> None:
    given = replace(
        TEST_PROOF, hidden={"spec/bug-regression/test_edge.py": "def test_edge(): ...\n"}
    )
    proof_id = await stores.store.save_proof(given)

    assert await stores.store.load_proof(proof_id) == StoredProof(id=proof_id, proof=given)
    assert await stores.store.list_path_proofs("s1", TEST_FILE) == [
        StoredProof(id=proof_id, proof=given)
    ]


async def test_a_proof_without_a_hidden_variant_loads_with_none(stores: Stores) -> None:
    proof_id = await stores.store.save_proof(TEST_PROOF)

    loaded = await stores.store.load_proof(proof_id)

    assert loaded is not None
    assert loaded.proof.hidden == {}


async def test_a_proof_loads_and_lists_with_the_time_it_was_saved_with(stores: Stores) -> None:
    at = datetime(2025, 11, 2, 7, 30, 5, 120, tzinfo=timezone(timedelta(hours=2)))
    proof_id = await stores.store.save_proof(replace(PROOF, at=at))

    loaded = await stores.store.load_proof(proof_id)
    listed = await stores.store.list_path_proofs("s1", RULE_FILE)

    assert loaded is not None
    assert loaded.proof.at == at
    assert [stored.proof.at for stored in listed] == [at]


async def test_another_workspace_neither_loads_lists_nor_changes_a_proof(stores: Stores) -> None:
    proof_id = await stores.store.save_proof(PROOF)

    assert await stores.other.load_proof(proof_id) is None
    assert await stores.other.list_path_proofs("s1", RULE_FILE) == []
    assert await stores.other.list_kept_proof_paths("s1") == []
    assert await stores.other.set_proof_state(proof_id, "retired") is False
    assert await stores.store.load_proof(proof_id) == StoredProof(id=proof_id, proof=PROOF)


async def test_proofs_are_numbered_in_each_workspace(stores: Stores) -> None:
    assert await stores.store.save_proof(PROOF) == 1
    assert await stores.store.save_proof(TEST_PROOF) == 2
    assert await stores.other.save_proof(PROOF) == 1
    assert await stores.store.save_proof(PROOF) == 3


async def test_a_sessions_proofs_holding_a_path_are_listed_in_any_state_oldest_first(
    stores: Stores,
) -> None:
    store = stores.store
    first = await store.save_proof(PROOF)
    await store.save_proof(replace(PROOF, session_id="s2"))
    await store.save_proof(TEST_PROOF)
    await store.save_proof(replace(PROOF, files={"spec/lint/other.yml": "rule: other\n"}))
    retired = await store.save_proof(replace(PROOF, state="retired"))
    landed = await store.save_proof(replace(PROOF, state="landed"))
    await stores.other.save_proof(PROOF)

    assert await store.list_path_proofs("s1", RULE_FILE) == [
        StoredProof(id=first, proof=PROOF),
        StoredProof(id=retired, proof=replace(PROOF, state="retired")),
        StoredProof(id=landed, proof=replace(PROOF, state="landed")),
    ]
    assert await store.list_path_proofs("s1", "spec/lint") == []


async def test_a_sessions_kept_paths_are_its_confirmed_and_landed_proofs_files_oldest_first(
    stores: Stores,
) -> None:
    store = stores.store
    await store.save_proof(replace(TEST_PROOF, hidden={"spec/bug-regression/edge.py": ""}))
    await store.save_proof(replace(PROOF, state="retired", files={"spec/lint/old.yml": ""}))
    await store.save_proof(replace(PROOF, session_id="s2", files={"spec/lint/s2.yml": ""}))
    await store.save_proof(replace(PROOF, state="landed"))
    await stores.other.save_proof(replace(PROOF, files={"spec/lint/other.yml": ""}))

    assert await store.list_kept_proof_paths("s1") == [
        TEST_FILE,
        "spec/lint/no_eval.yml",
        RULE_FILE,
    ]
    assert await store.list_kept_proof_paths("s3") == []


EDGE = {"spec/bug-regression/test_edge.py": "def test_edge(): ...\n"}
NEW_EDGE = {"spec/bug-regression/test_new_edge.py": "def test_new_edge(): ...\n"}


async def test_setting_a_proofs_hidden_variant_replaces_its_old_one_alone(stores: Stores) -> None:
    first = await stores.store.save_proof(replace(TEST_PROOF, hidden=EDGE))
    second = await stores.store.save_proof(replace(TEST_PROOF, finding="F4", hidden=EDGE))

    assert await stores.store.set_proof_hidden(first, NEW_EDGE) is True

    replaced = await stores.store.load_proof(first)
    untouched = await stores.store.load_proof(second)
    assert replaced is not None and replaced.proof == replace(TEST_PROOF, hidden=NEW_EDGE)
    assert untouched is not None and untouched.proof.hidden == EDGE


async def test_setting_no_hidden_variant_drops_a_proofs_old_one(stores: Stores) -> None:
    proof_id = await stores.store.save_proof(replace(TEST_PROOF, hidden=EDGE))

    assert await stores.store.set_proof_hidden(proof_id, {}) is True

    assert await stores.store.load_proof(proof_id) == StoredProof(id=proof_id, proof=TEST_PROOF)


async def test_setting_the_hidden_variant_of_another_workspaces_proof_returns_false(
    stores: Stores,
) -> None:
    proof_id = await stores.store.save_proof(replace(TEST_PROOF, hidden=EDGE))

    assert await stores.other.set_proof_hidden(proof_id, NEW_EDGE) is False

    loaded = await stores.store.load_proof(proof_id)
    assert loaded is not None and loaded.proof.hidden == EDGE


async def test_a_replaced_or_dropped_hidden_variant_survives_closing(
    open_store: Opener, workspace: Path
) -> None:
    store = await open_store(workspace)
    replaced = await store.save_proof(replace(TEST_PROOF, hidden=EDGE))
    dropped = await store.save_proof(replace(TEST_PROOF, finding="F4", hidden=EDGE))
    await store.set_proof_hidden(replaced, NEW_EDGE)
    await store.set_proof_hidden(dropped, {})
    await store.close()

    reopened = await open_store(workspace)

    kept = await reopened.load_proof(replaced)
    gone = await reopened.load_proof(dropped)
    assert kept is not None and kept.proof.hidden == NEW_EDGE
    assert gone is not None and gone.proof.hidden == {}


async def test_setting_a_proofs_state_changes_only_that_proof(stores: Stores) -> None:
    first = await stores.store.save_proof(PROOF)
    second = await stores.store.save_proof(TEST_PROOF)

    assert await stores.store.set_proof_state(first, "landed") is True

    assert await stores.store.load_proof(first) == StoredProof(
        id=first, proof=replace(PROOF, state="landed")
    )
    assert await stores.store.load_proof(second) == StoredProof(id=second, proof=TEST_PROOF)


async def test_setting_the_state_of_a_proof_never_saved_returns_false(stores: Stores) -> None:
    assert await stores.store.set_proof_state(1, "landed") is False
    assert await stores.store.load_proof(1) is None


async def test_a_task_is_given_only_the_confirmed_proofs_of_its_findings_in_that_batch(
    stores: Stores,
) -> None:
    store = stores.store
    given = await store.save_proof(PROOF)
    also = await store.save_proof(TEST_PROOF)
    await store.save_proof(replace(PROOF, finding="F4"))
    await store.save_proof(replace(PROOF, batch="b2"))
    await store.save_proof(replace(PROOF, session_id="s2"))
    await store.save_proof(replace(PROOF, state="retired"))
    await store.save_proof(replace(TEST_PROOF, state="landed"))

    assert await store.give_proofs_task(ProofFiling("s1", "b3", ("F2", "F3"), "5")) == 2

    loaded = [await store.load_proof(proof_id) for proof_id in range(1, 8)]
    assert [(stored.id, stored.proof.task) for stored in loaded if stored is not None] == [
        (given, "5"),
        (also, "5"),
        (3, None),
        (4, None),
        (5, None),
        (6, None),
        (7, None),
    ]


async def test_another_workspace_neither_gives_a_proof_a_task_nor_lists_it(
    stores: Stores,
) -> None:
    proof_id = await stores.store.save_proof(PROOF)
    other_id = await stores.other.save_proof(PROOF)

    assert await stores.store.give_proofs_task(ProofFiling("s1", "b3", ("F2",), "5")) == 1

    assert await stores.other.list_task_proofs("s1", ("5",)) == []
    assert await stores.other.load_proof(other_id) == StoredProof(id=other_id, proof=PROOF)
    assert await stores.store.load_proof(proof_id) == StoredProof(
        id=proof_id, proof=replace(PROOF, task="5")
    )


async def test_giving_a_task_proofs_none_match_gives_none(stores: Stores) -> None:
    await stores.store.save_proof(PROOF)

    assert await stores.store.give_proofs_task(ProofFiling("s1", "b3", ("F9",), "5")) == 0
    assert await stores.store.give_proofs_task(ProofFiling("s1", "b3", (), "5")) == 0


async def test_a_tasks_proofs_are_its_sessions_confirmed_and_landed_ones_of_those_tasks(
    stores: Stores,
) -> None:
    store = stores.store
    confirmed = await store.save_proof(replace(PROOF, task="5"))
    await store.save_proof(replace(PROOF, task="6"))
    await store.save_proof(replace(PROOF, task="5", session_id="s2"))
    await store.save_proof(replace(TEST_PROOF, task="5", state="retired"))
    await store.save_proof(TEST_PROOF)
    landed = await store.save_proof(replace(TEST_PROOF, task="7", state="landed"))

    assert await store.list_task_proofs("s1", ("5", "7")) == [
        StoredProof(id=confirmed, proof=replace(PROOF, task="5")),
        StoredProof(id=landed, proof=replace(TEST_PROOF, task="7", state="landed")),
    ]
    assert await store.list_task_proofs("s1", ()) == []


async def test_a_sessions_offered_commands_are_its_confirmed_and_landed_proofs_oldest_first(
    stores: Stores,
) -> None:
    store = stores.store
    confirmed = await store.save_proof(replace(TEST_PROOF, folder_command=("pytest", "spec")))
    await store.save_proof(replace(PROOF, state="retired", folder_command=("semgrep",)))
    await store.save_proof(replace(PROOF, session_id="s2", folder_command=("semgrep",)))
    landed = await store.save_proof(replace(PROOF, state="landed"))
    await stores.other.save_proof(PROOF)

    assert await store.list_offered_commands("s1") == [
        OfferedCommand(confirmed, "test", "confirmed", ("pytest", "spec")),
        OfferedCommand(landed, "rule", "landed", None),
    ]
    assert await stores.other.list_offered_commands("s2") == []


async def test_the_newest_proof_of_each_finding_asked_is_read_oldest_first(
    stores: Stores,
) -> None:
    store = stores.store
    await store.save_proof(PROOF)
    tested = await store.save_proof(TEST_PROOF)
    await store.save_proof(replace(PROOF, batch="b2"))
    retired = await store.save_proof(replace(PROOF, state="retired"))
    await store.save_proof(replace(PROOF, session_id="s2"))
    await stores.other.save_proof(replace(PROOF, finding="F3"))

    newest = await store.list_newest_proofs("s1", {("b3", "F2"), ("b3", "F3"), ("b9", "F2")})

    assert newest == [
        StoredProof(id=tested, proof=TEST_PROOF),
        StoredProof(id=retired, proof=replace(PROOF, state="retired")),
    ]


async def test_no_proof_is_read_for_findings_without_one(stores: Stores) -> None:
    await stores.store.save_proof(PROOF)
    await stores.other.save_proof(TEST_PROOF)

    assert await stores.store.list_newest_proofs("s1", {("b3", "F3"), ("F2", "b3")}) == []
    assert await stores.store.list_newest_proofs("s1", ()) == []
    assert await stores.other.list_newest_proofs("s1", {("b3", "F2")}) == []


async def test_deleting_a_session_deletes_its_proofs_leaving_another_sessions_and_workspaces(
    stores: Stores,
) -> None:
    store = stores.store
    await store.save_proof(replace(PROOF, task="5"))
    await store.save_proof(replace(TEST_PROOF, task="5", state="landed"))
    kept = await store.save_proof(replace(PROOF, session_id="s2", task="5"))
    other_id = await stores.other.save_proof(replace(PROOF, task="5"))

    await store.delete("s1")

    assert await store.list_path_proofs("s1", RULE_FILE) == []
    assert await store.list_kept_proof_paths("s1") == []
    assert await store.list_task_proofs("s1", ("5",)) == []
    assert await store.load_proof(1) is None
    remaining = [StoredProof(id=kept, proof=replace(PROOF, session_id="s2", task="5"))]
    assert await store.list_path_proofs("s2", RULE_FILE) == remaining
    assert await store.list_task_proofs("s2", ("5",)) == remaining
    others = [StoredProof(id=other_id, proof=replace(PROOF, task="5"))]
    assert await stores.other.list_path_proofs("s1", RULE_FILE) == others
    assert await stores.other.list_task_proofs("s1", ("5",)) == others


async def test_a_proof_saved_after_its_sessions_newest_proofs_are_deleted_takes_a_new_id(
    stores: Stores,
) -> None:
    await stores.store.save_proof(replace(PROOF, session_id="s2"))
    await stores.store.save_proof(PROOF)
    await stores.store.save_proof(TEST_PROOF)

    await stores.store.delete("s1")

    assert await stores.store.save_proof(PROOF) == 4


async def test_purging_a_workspace_deletes_its_proofs_and_leaves_anothers(
    open_store: Opener, state: Path, workspace: Path, tmp_path: Path
) -> None:
    store = await open_store(workspace)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    registry = WorkspaceRegistry(store.store)
    other = store.store.workspace_view(
        (await registry.find_or_register(str(other_dir))).workspace_id
    )
    await store.save_proof(PROOF)
    other_id = await other.save_proof(TEST_PROOF)

    await registry.purge(store.workspace_id)

    assert await other.load_proof(other_id) == StoredProof(id=other_id, proof=TEST_PROOF)
    with database(state) as connection:
        assert connection.execute(
            "SELECT count(*) FROM finding_proofs WHERE workspace_id = ?", (store.workspace_id,)
        ).fetchone() == (0,)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("files", '["spec/lint/no_eval.yml"]'),
        ("files", "{oops"),
        ("files", '{"spec/a.py": 1}'),
        ("command", '"pytest"'),
        ("kind", "hunch"),
        ("state", "gone"),
        ("at", "yesterday"),
    ],
)
async def test_a_proof_row_that_isnt_a_valid_proof_fails_to_read_naming_it(
    open_store: Opener, state: Path, workspace: Path, column: str, value: str
) -> None:
    store = await open_store(workspace)
    proof_id = await store.save_proof(PROOF)
    with database(state) as connection:
        connection.execute(f"UPDATE finding_proofs SET {column} = ?", (value,))

    with pytest.raises(ReadFailed, match=f"the finding proof {proof_id} isn't a valid proof"):
        await store.load_proof(proof_id)
    with pytest.raises(ReadFailed, match=f"the finding proof {proof_id} isn't a valid proof"):
        await store.list_newest_proofs("s1", {("b3", "F2")})


@pytest.mark.parametrize(
    ("column", "value"),
    [("command", '"pytest"'), ("kind", "hunch"), ("state", "gone"), ("at", "yesterday")],
)
async def test_a_proof_row_holding_a_path_that_isnt_a_valid_proof_fails_to_read_naming_it(
    open_store: Opener, state: Path, workspace: Path, column: str, value: str
) -> None:
    store = await open_store(workspace)
    proof_id = await store.save_proof(PROOF)
    with database(state) as connection:
        connection.execute(f"UPDATE finding_proofs SET {column} = ?", (value,))

    with pytest.raises(ReadFailed, match=f"the finding proof {proof_id} isn't a valid proof"):
        await store.list_path_proofs("s1", RULE_FILE)


async def test_a_kept_proof_row_whose_files_arent_an_object_fails_to_read_naming_it(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    proof_id = await store.save_proof(PROOF)
    with database(state) as connection:
        connection.execute("UPDATE finding_proofs SET files = ?", ('["spec/lint/bad.py"]',))

    with pytest.raises(ReadFailed, match=f"the finding proof {proof_id} isn't a valid proof"):
        await store.list_kept_proof_paths("s1")


async def test_a_kept_proof_row_whose_files_arent_json_fails_to_read(
    open_store: Opener, state: Path, workspace: Path
) -> None:
    store = await open_store(workspace)
    await store.save_proof(PROOF)
    with database(state) as connection:
        connection.execute("UPDATE finding_proofs SET files = ?", ("{oops",))

    with pytest.raises(ReadFailed, match="Couldn't list the files of the session s1's proofs in"):
        await store.list_kept_proof_paths("s1")


@pytest.mark.parametrize(
    ("column", "value"),
    [("kind", "hunch"), ("folder_command", "{oops"), ("folder_command", '"pytest"')],
)
async def test_a_proof_row_offering_no_valid_command_fails_to_read_naming_it(
    open_store: Opener, state: Path, workspace: Path, column: str, value: str
) -> None:
    store = await open_store(workspace)
    proof_id = await store.save_proof(PROOF)
    with database(state) as connection:
        connection.execute(f"UPDATE finding_proofs SET {column} = ?", (value,))

    with pytest.raises(ReadFailed, match=f"the finding proof {proof_id} isn't a valid proof"):
        await store.list_offered_commands("s1")


async def test_a_proof_saved_once_the_store_is_closed_fails_as_storage(
    store: SqliteStore,
) -> None:
    await store.close()
    view = store.workspace_view("w1")
    with pytest.raises(StorageFailed, match="Couldn't save a finding proof to"):
        await view.save_proof(PROOF)
    with pytest.raises(StorageFailed, match="Couldn't set the state of the finding proof 1 in"):
        await view.set_proof_state(1, "landed")
    with pytest.raises(
        StorageFailed, match="Couldn't set the hidden variant of the finding proof 1 in"
    ):
        await view.set_proof_hidden(1, NEW_EDGE)
    with pytest.raises(
        StorageFailed, match="Couldn't give the finding proofs of batch b3 their task in"
    ):
        await view.give_proofs_task(ProofFiling("s1", "b3", ("F2",), "5"))


async def test_proofs_read_once_the_store_is_closed_fail_as_reads(store: SqliteStore) -> None:
    await store.close()
    view = store.workspace_view("w1")
    with pytest.raises(ReadFailed, match="Couldn't read the finding proof 1 from"):
        await view.load_proof(1)
    with pytest.raises(ReadFailed, match="Couldn't list the files of the session s1's proofs in"):
        await view.list_kept_proof_paths("s1")
    with pytest.raises(
        ReadFailed,
        match=re.escape(
            f"Couldn't list the finding proofs of the session s1 holding {RULE_FILE} in"
        ),
    ):
        await view.list_path_proofs("s1", RULE_FILE)
    with pytest.raises(
        ReadFailed, match="Couldn't list the finding proofs of the session s1's tasks in"
    ):
        await view.list_task_proofs("s1", ("5",))
    with pytest.raises(
        ReadFailed, match="Couldn't list the folder commands of the session s1's proofs in"
    ):
        await view.list_offered_commands("s1")
    with pytest.raises(
        ReadFailed, match="Couldn't list the finding proofs of the session s1's findings in"
    ):
        await view.list_newest_proofs("s1", {("b3", "F2")})
