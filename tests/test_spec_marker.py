from dataclasses import replace
from datetime import UTC, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from orbit.agent.domain.changed_files import ChangedFiles
from orbit.agent.domain.proofs import (
    Proof,
    ProofKind,
    ProofRecordState,
    StoredProof,
    list_offered_commands,
)
from orbit.agent.domain.spec_folder import (
    NO_MARKER_STATE,
    SPEC_MARKER_HEADER,
    AddedSpecCommands,
    BaseMarker,
    MarkerState,
    SpecChange,
    SpecCommands,
    SpecFolderCopy,
    TrackedFile,
    build_spec_copy,
    build_spec_folder_copy,
    find_added_commands,
    find_cached_commands,
    find_marker_folders,
    find_marker_paths,
    find_spec_commands,
    find_tracked_marker,
    list_spec_steps,
    list_task_spec_steps,
    read_base_marker,
    read_spec_commands,
    refuse_spec_change,
    take_marker_read,
    word_added_commands,
    word_marker_unread,
    word_spec_refusal,
    write_spec_marker,
)

MARKER = "spec/orbit.toml"
TEST_FILE = "spec/bug-regression/test_parse.py"
RULE_FILE = "spec/lint/ruff.toml"
PYTEST = ("uv", "run", "pytest", "spec/bug-regression")
RUFF = ("ruff", "check", "--ignore-noqa", "--config", "spec/lint/ruff.toml")
TESTS_ONLY = '[bug-regression]\ncommand = ["uv", "run", "pytest", "spec/bug-regression"]\n'


def stored(
    number: int = 1,
    kind: ProofKind = "test",
    folder_command: tuple[str, ...] | None = PYTEST,
    state: ProofRecordState = "confirmed",
) -> StoredProof:
    path = TEST_FILE if kind == "test" else RULE_FILE
    proof = Proof(
        session_id="auth",
        batch="batch-1",
        finding=f"F{number}",
        commit="c1",
        kind=kind,
        files={path: f"proof {number}\n"},
        command=("uv", "run", "pytest", path),
        place=None if kind == "test" else "src/app.py",
        note="",
        output="",
        at=datetime(2026, 3, 14, tzinfo=UTC),
        state=state,
        folder_command=folder_command,
    )
    return StoredProof(number, proof)


def test_a_marker_with_a_command_per_subfolder_reads() -> None:
    text = f'{TESTS_ONLY}\n[lint]\ncommand = ["ruff", "check", "--ignore-noqa"]\n'
    assert read_spec_commands(text) == SpecCommands(
        {"bug-regression": PYTEST, "lint": ("ruff", "check", "--ignore-noqa")}
    )


def test_malformed_toml_says_why_it_cant_be_read() -> None:
    reason = read_spec_commands("[bug-regression\n")
    assert isinstance(reason, str)
    assert reason.startswith("orbit.toml isn't valid TOML: ")


@pytest.mark.parametrize(
    "text",
    [
        "[bug-regression]\ncommand = 'uv run pytest'\n",
        "[bug-regression]\ncommand = ['uv', 1]\n",
        "[bug-regression]\ncommand = []\n",
        "[bug-regression]\n",
        "[bug-regression]\ncommand = ['pytest']\nextra = 1\n",
        "bug-regression = ['pytest']\n",
    ],
)
def test_a_table_whose_command_isnt_a_list_of_strings_says_why(text: str) -> None:
    assert read_spec_commands(text) == (
        "[bug-regression] in orbit.toml must hold only command, a non-empty list of strings."
    )


def test_a_written_marker_opens_with_orbits_comment_and_holds_a_table_per_subfolder() -> None:
    text = write_spec_marker(SpecCommands({"bug-regression": PYTEST, "lint": RUFF}))
    assert text == (
        f"{SPEC_MARKER_HEADER}\n\n{TESTS_ONLY}\n[lint]\n"
        'command = ["ruff", "check", "--ignore-noqa", "--config", "spec/lint/ruff.toml"]\n'
    )


@given(
    st.dictionaries(
        st.text(min_size=1, max_size=12),
        st.lists(st.text(max_size=12), min_size=1, max_size=4).map(tuple),
        max_size=3,
    )
)
def test_a_written_marker_reads_back_as_the_commands_it_was_written_with(
    commands: dict[str, tuple[str, ...]],
) -> None:
    written = SpecCommands(commands)
    assert read_spec_commands(write_spec_marker(written)) == written


def test_the_copy_of_a_folder_without_a_marker_gains_one_from_the_proofs_folder_command() -> None:
    copy = build_spec_copy("spec", None, (stored(),), (), {})
    assert copy == {
        TEST_FILE: "proof 1\n",
        MARKER: write_spec_marker(SpecCommands({"bug-regression": PYTEST})),
    }


def test_the_copy_leaves_out_a_marker_that_already_runs_the_proofs_subfolder() -> None:
    assert build_spec_copy("spec", TESTS_ONLY, (stored(folder_command=None),), (), {}) == {
        TEST_FILE: "proof 1\n"
    }


def test_the_copy_adds_a_table_to_the_bases_marker_for_a_subfolder_it_lacks() -> None:
    copy = build_spec_copy("spec", TESTS_ONLY, (stored(kind="rule", folder_command=RUFF),), (), {})
    assert copy[MARKER] == (
        f"{TESTS_ONLY}\n[lint]\n"
        'command = ["ruff", "check", "--ignore-noqa", "--config", "spec/lint/ruff.toml"]\n'
    )
    assert read_spec_commands(copy[MARKER] or "") == SpecCommands(
        {"bug-regression": PYTEST, "lint": RUFF}
    )


CarriedCopy = tuple[tuple[StoredProof, ...], tuple[StoredProof, ...], dict[str, str | None]]


@pytest.mark.parametrize(
    ("base_marker", "carried", "expected"),
    [
        (
            TESTS_ONLY,
            ((stored(folder_command=None),), (), {}),
            SpecFolderCopy({TEST_FILE: "proof 1\n"}, {"bug-regression": PYTEST}),
        ),
        (
            TESTS_ONLY,
            ((stored(folder_command=None),), (), {TEST_FILE: "agreed\n"}),
            SpecFolderCopy({TEST_FILE: "agreed\n"}, {"bug-regression": PYTEST}),
        ),
        (
            TESTS_ONLY,
            ((stored(folder_command=None),), (), {TEST_FILE: None}),
            SpecFolderCopy({TEST_FILE: None}, {"bug-regression": PYTEST}),
        ),
        (
            TESTS_ONLY,
            ((stored(folder_command=None),), (), {"src/app.py": "x\n"}),
            SpecFolderCopy({TEST_FILE: "proof 1\n"}, {"bug-regression": PYTEST}),
        ),
        (TESTS_ONLY, ((), (), {}), SpecFolderCopy({}, {"bug-regression": PYTEST})),
        (
            None,
            ((), (stored(2, kind="rule", folder_command=RUFF),), {}),
            SpecFolderCopy({}, {"lint": RUFF}),
        ),
        (
            None,
            ((stored(3, folder_command=("pytest",)),), (stored(2),), {}),
            SpecFolderCopy(
                {
                    TEST_FILE: "proof 3\n",
                    MARKER: write_spec_marker(SpecCommands({"bug-regression": PYTEST})),
                },
                {"bug-regression": PYTEST},
            ),
        ),
    ],
    ids=[
        "carried files over the base",
        "agreed changes over carried files",
        "removed tests",
        "agreed changes outside the folder left out",
        "commands from the base marker",
        "commands from the session's proofs",
        "the oldest proof's command, session or carried",
    ],
)
def test_the_spec_folder_copy_lays_its_files_and_knows_its_commands(
    base_marker: str | None, carried: CarriedCopy, expected: SpecFolderCopy
) -> None:
    proofs, session, agreed = carried
    copy = build_spec_folder_copy(
        "spec", base_marker, proofs, list_offered_commands(session), agreed
    )
    assert copy == expected


def test_the_oldest_proof_giving_a_subfolders_command_writes_its_table() -> None:
    later = replace(stored(2).proof, folder_command=("pytest",))
    copy = build_spec_copy("spec", None, (stored(), StoredProof(2, later)), (), {})
    assert read_spec_commands(copy[MARKER] or "") == SpecCommands({"bug-regression": PYTEST})


@pytest.mark.parametrize(
    ("base_marker", "carried", "session", "commands"),
    [
        (None, (stored(2, folder_command=None),), (stored(1),), {"bug-regression": PYTEST}),
        (None, (stored(2, folder_command=None),), (stored(1, state="retired"),), None),
        (
            None,
            (stored(3, folder_command=("pytest",)),),
            (stored(1), stored(3, folder_command=("pytest",))),
            {"bug-regression": PYTEST},
        ),
        (
            None,
            (stored(2, folder_command=None),),
            (stored(1, kind="rule", folder_command=RUFF),),
            None,
        ),
        (
            TESTS_ONLY,
            (stored(2, folder_command=None),),
            (stored(1, folder_command=("pytest",)),),
            None,
        ),
    ],
)
def test_the_marker_takes_each_carried_subfolders_command_from_the_session(
    base_marker: str | None,
    carried: tuple[StoredProof, ...],
    session: tuple[StoredProof, ...],
    commands: dict[str, tuple[str, ...]] | None,
) -> None:
    copy = build_spec_copy("spec", base_marker, carried, list_offered_commands(session), {})
    marker = None if commands is None else write_spec_marker(SpecCommands(commands))
    assert copy.get(MARKER) == marker


@pytest.mark.parametrize(
    ("base_marker", "carried", "session"),
    [
        (None, (), ()),
        (TESTS_ONLY, (), ()),
        (None, (stored(),), ()),
        (TESTS_ONLY, (stored(2, kind="rule", folder_command=RUFF),), ()),
        (TESTS_ONLY, (stored(2, kind="rule", folder_command=None),), ()),
        (
            TESTS_ONLY,
            (stored(2, kind="rule", folder_command=None),),
            (stored(1, kind="rule", folder_command=RUFF),),
        ),
        (
            None,
            (stored(2, folder_command=None), stored(3, kind="rule", folder_command=None)),
            (stored(1), stored(4, kind="rule", folder_command=RUFF)),
        ),
        (
            None,
            (stored(2, kind="rule", folder_command=None),),
            (stored(1, kind="rule", folder_command=RUFF, state="retired"),),
        ),
        (None, (stored(2, kind="rule", folder_command=None),), (stored(1),)),
        (
            TESTS_ONLY,
            (stored(3, kind="rule", folder_command=("ruff", "check")),),
            (stored(1, kind="rule", folder_command=RUFF),),
        ),
    ],
)
def test_the_spec_steps_run_the_commands_of_the_marker_the_copy_writes(
    base_marker: str | None,
    carried: tuple[StoredProof, ...],
    session: tuple[StoredProof, ...],
) -> None:
    offered = list_offered_commands(session)
    marker = build_spec_copy("spec", base_marker, carried, offered, {}).get(MARKER, base_marker)
    written = read_base_marker(marker)
    assert not isinstance(written, str)

    steps = list_task_spec_steps(read_base_marker(base_marker), carried, offered)

    assert steps == list_spec_steps(written.commands)


def test_a_base_marker_that_doesnt_read_is_kept_as_it_is() -> None:
    assert build_spec_copy("spec", "[bug-regression]\n", (stored(),), (), {}) == {
        TEST_FILE: "proof 1\n"
    }


def test_a_copy_without_proofs_is_empty() -> None:
    assert build_spec_copy("spec", None, (), (), {}) == {}


def test_known_commands_come_from_the_base_then_the_confirmed_and_landed_proofs() -> None:
    proofs = (
        stored(1, folder_command=("pytest",)),
        stored(2, kind="rule", folder_command=RUFF, state="landed"),
    )
    assert find_spec_commands(TESTS_ONLY, list_offered_commands(proofs)) == {
        "bug-regression": PYTEST,
        "lint": RUFF,
    }


def test_a_retired_proofs_folder_command_isnt_known() -> None:
    assert find_spec_commands(None, list_offered_commands((stored(state="retired"),))) == {}


def test_an_unreadable_base_marker_gives_no_command() -> None:
    offered = list_offered_commands((stored(),))
    assert find_spec_commands("[lint\n", offered) == {"bug-regression": PYTEST}


TESTS_AND_LINT = (
    f"{TESTS_ONLY}\n[lint]\n"
    'command = ["ruff", "check", "--ignore-noqa", "--config", "spec/lint/ruff.toml"]\n'
)


@pytest.mark.parametrize(
    ("before", "after", "added"),
    [
        (
            {},
            {MARKER: TESTS_AND_LINT},
            AddedSpecCommands(
                MARKER, "created", SpecCommands({"bug-regression": PYTEST, "lint": RUFF})
            ),
        ),
        (
            {MARKER: TESTS_ONLY},
            {MARKER: TESTS_AND_LINT},
            AddedSpecCommands(MARKER, "added", SpecCommands({"lint": RUFF})),
        ),
        (
            {MARKER: "[lint\n"},
            {MARKER: TESTS_ONLY},
            AddedSpecCommands(MARKER, "added", SpecCommands({"bug-regression": PYTEST})),
        ),
        ({MARKER: TESTS_ONLY}, {MARKER: TESTS_ONLY}, None),
        ({MARKER: TESTS_AND_LINT}, {MARKER: TESTS_ONLY}, None),
        ({}, {}, None),
        ({MARKER: TESTS_ONLY}, {MARKER: "[lint\n"}, None),
    ],
)
def test_the_commands_a_landing_added_to_the_marker_are_found(
    before: dict[str, str], after: dict[str, str], added: AddedSpecCommands | None
) -> None:
    assert find_added_commands(find_marker_paths(None), before, after) == added


def test_a_command_changed_in_the_marker_counts_as_added() -> None:
    changed = TESTS_ONLY.replace("pytest", "pytest -x")
    assert find_added_commands((MARKER,), {MARKER: TESTS_ONLY}, {MARKER: changed}) == (
        AddedSpecCommands(
            MARKER,
            "added",
            SpecCommands({"bug-regression": ("uv", "run", "pytest -x", "spec/bug-regression")}),
        )
    )


def test_the_marker_paths_follow_the_configured_folder() -> None:
    assert find_marker_paths(None) == ("spec/orbit.toml", "orbit-spec/orbit.toml")
    assert find_marker_paths("checks") == ("checks/orbit.toml",)


@pytest.mark.parametrize(
    ("paths", "configured", "folders"),
    [
        (["orbit-spec/orbit.toml", "spec/orbit.toml"], None, ("spec", "orbit-spec")),
        (["spec/orbit.toml", "checks/orbit.toml"], "checks", ("checks",)),
        (["spec/lint/ruff.toml", "src/orbit.toml"], None, ()),
    ],
    ids=["both defaults, in the candidates' order", "only the configured", "no marker"],
)
def test_the_marker_folders_are_the_candidates_whose_marker_is_among_the_paths(
    paths: list[str], configured: str | None, folders: tuple[str, ...]
) -> None:
    assert find_marker_folders(paths, configured) == folders


def test_the_created_notice_names_the_folder_and_each_command() -> None:
    commands = SpecCommands({"bug-regression": PYTEST, "lint": ("ruff", "check", "a b")})
    assert word_added_commands(AddedSpecCommands(MARKER, "created", commands)) == (
        "Orbit created spec/ with the first proof of a review finding. Add its commands to your"
        " CI: uv run pytest spec/bug-regression; ruff check 'a b'."
    )


def test_the_added_notice_names_only_the_added_subfolder_and_its_command() -> None:
    added = AddedSpecCommands(MARKER, "added", SpecCommands({"lint": RUFF}))
    assert word_added_commands(added) == (
        "Orbit added lint to spec/. Add its command to your CI: ruff check --ignore-noqa --config"
        " spec/lint/ruff.toml."
    )


def test_the_added_notice_names_each_of_several_added_subfolders() -> None:
    added = AddedSpecCommands(
        MARKER, "added", SpecCommands({"bug-regression": PYTEST, "lint": ("ruff",)})
    )
    assert word_added_commands(added) == (
        "Orbit added bug-regression and lint to spec/. Add their commands to your CI: uv run"
        " pytest spec/bug-regression; ruff."
    )


@pytest.mark.parametrize(
    ("base", "found"),
    [
        ((TrackedFile(MARKER, "file", TESTS_ONLY.encode()),), TESTS_ONLY),
        ((TrackedFile(MARKER, "symlink", b"elsewhere"),), None),
        ((TrackedFile(MARKER, "file", b"\xff"),), None),
        ((TrackedFile(TEST_FILE, "file", b"x"),), None),
    ],
)
def test_the_tracked_marker_is_a_utf8_file_of_the_base(
    base: tuple[TrackedFile, ...], found: str | None
) -> None:
    assert find_tracked_marker("spec", base) == found


def test_a_landing_writing_the_marker_from_a_session_proofs_command_is_allowed() -> None:
    marker = write_spec_marker(SpecCommands({"bug-regression": PYTEST}))
    carried = (StoredProof(2, stored(folder_command=None).proof),)
    change = marker_change(marker)
    session = list_offered_commands((stored(1),))
    assert refuse_spec_change(change, None, carried, session, {}) is None
    assert refuse_spec_change(change, None, carried, (), {}) == word_spec_refusal(MARKER)


def marker_change(text: str) -> SpecChange:
    files: dict[str, str | None] = {TEST_FILE: "proof 1\n", MARKER: text}
    return SpecChange(ChangedFiles(tuple(files)), work=files)


def test_a_landing_writing_orbits_marker_beside_its_proof_is_allowed() -> None:
    marker = write_spec_marker(SpecCommands({"bug-regression": PYTEST}))
    assert refuse_spec_change(marker_change(marker), None, (stored(),), (), {}) is None


def test_a_landing_writing_another_marker_is_refused() -> None:
    assert refuse_spec_change(
        marker_change(TESTS_ONLY + "# mine\n"), None, (stored(),), (), {}
    ) == (word_spec_refusal(MARKER))


def test_a_landing_adding_a_table_to_the_bases_marker_is_allowed() -> None:
    marker = build_spec_copy(
        "spec", TESTS_ONLY, (stored(kind="rule", folder_command=RUFF),), (), {}
    )
    files: dict[str, str | None] = {RULE_FILE: "proof 1\n", MARKER: marker[MARKER]}
    change = SpecChange(
        ChangedFiles(tuple(files)), listed=(MARKER,), work=files, base={MARKER: TESTS_ONLY}
    )
    assert (
        refuse_spec_change(change, None, (stored(kind="rule", folder_command=RUFF),), (), {})
        is None
    )


BROKEN = "[lint"
BROKEN_AGAIN = "[bug-regression"
READABLE = '[bug-regression]\ncommand = ["pytest"]\n'


def take_marker_reads(reads: list[tuple[str, str]]) -> list[bool]:
    def take(state: MarkerState, remaining: list[tuple[str, str]]) -> list[bool]:
        if not remaining:
            return []
        (base, text), *rest = remaining
        reading = take_marker_read(state, base, BaseMarker(MARKER, text))
        return [reading.notice is not None, *take(reading.state, rest)]

    return take(NO_MARKER_STATE, reads)


@pytest.mark.parametrize(
    ("reads", "noticed"),
    [
        ([("b1", BROKEN)], [True]),
        ([("b1", BROKEN), ("b2", BROKEN)], [True, False]),
        ([("b1", BROKEN), ("b2", BROKEN_AGAIN)], [True, True]),
        ([("b1", BROKEN), ("b2", READABLE), ("b3", BROKEN)], [True, False, True]),
        ([("b1", READABLE), ("b2", READABLE)], [False, False]),
    ],
)
def test_an_unreadable_marker_is_noticed_once_per_change_of_its_text(
    reads: list[tuple[str, str]], noticed: list[bool]
) -> None:
    assert take_marker_reads(reads) == noticed


def test_the_notice_of_an_unreadable_marker_says_why() -> None:
    reading = take_marker_read(NO_MARKER_STATE, "b1", BaseMarker(MARKER, BROKEN))

    assert isinstance(reading.commands, str)
    assert reading.notice == word_marker_unread(MARKER, reading.commands)


def test_a_read_marker_gives_its_commands() -> None:
    reading = take_marker_read(NO_MARKER_STATE, "b1", BaseMarker(MARKER, READABLE))

    assert reading.commands == read_base_marker(READABLE)


def test_an_absent_marker_reads_as_no_commands_without_a_notice() -> None:
    reading = take_marker_read(NO_MARKER_STATE, "b1", BaseMarker(MARKER, None))

    assert (reading.commands, reading.notice) == (SpecCommands({}), None)


@pytest.mark.parametrize(
    ("read_at", "asked_at", "reused"),
    [("b1", "b1", True), ("b1", "b2", False), (None, "b1", False)],
)
def test_the_cached_marker_holds_only_for_the_base_it_was_read_at(
    read_at: str | None, asked_at: str, reused: bool
) -> None:
    state = (
        NO_MARKER_STATE
        if read_at is None
        else take_marker_read(NO_MARKER_STATE, read_at, BaseMarker(MARKER, READABLE)).state
    )

    assert (find_cached_commands(state, asked_at) is not None) is reused
