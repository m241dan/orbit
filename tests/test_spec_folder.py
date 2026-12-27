import tomllib
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.changed_files import ChangedFiles
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.proofs import Proof, StoredProof, is_spec_path
from orbit.agent.domain.spec_folder import (
    SPEC_SETTING_REFUSAL,
    SpecChange,
    SpecExclusion,
    SpecFixTrees,
    SpecTrees,
    SpecTreesChosen,
    SpecUnstarted,
    TrackedFile,
    build_spec_exclude,
    build_spec_excludes,
    check_spec_folder,
    choose_guarded_folder,
    choose_spec_exclusion,
    choose_spec_trees,
    collect_carried_files,
    find_base_files,
    find_chain_changes,
    find_spec_changes,
    find_spec_refusal,
    find_spec_setting_refusal,
    refuse_spec_change,
    select_carried_files,
    select_folder_files,
    strip_spec_folder,
    word_config_syntax_refusal,
    word_spec_refusal,
)
from orbit.agent.domain.trees import ComparedTrees, GitFailed, NotTaken
from orbit.agent.domain.verification import FixTarget

TEST_FILE = "spec/bug-regression/test_parse.py"
NEW_FILE = "spec/bug-regression/test_other.py"


def stored(files: dict[str, str], number: int = 1) -> StoredProof:
    proof = Proof(
        session_id="auth",
        batch="batch-1",
        finding=f"F{number}",
        commit="c1",
        kind="test",
        files=files,
        command=("uv", "run", "pytest"),
        place=None,
        note="",
        output="",
        at=datetime(2026, 3, 14, tzinfo=UTC),
    )
    return StoredProof(number, proof)


def test_a_later_proof_lies_over_an_earlier_one() -> None:
    proofs = (stored({TEST_FILE: "first\n"}, 1), stored({TEST_FILE: "second\n"}, 2))

    assert collect_carried_files(proofs) == {TEST_FILE: "second\n"}


def test_each_proofs_files_are_carried() -> None:
    proofs = (stored({TEST_FILE: "a\n"}, 1), stored({"spec/lint/flag.py": "b\n"}, 2))

    assert collect_carried_files(proofs) == {TEST_FILE: "a\n", "spec/lint/flag.py": "b\n"}


def test_the_base_keeps_its_files_in_the_folder_but_those_a_proof_carries() -> None:
    kept = TrackedFile("spec/orbit.toml", "file", b"[bug-regression]\n")
    base = (
        TrackedFile(TEST_FILE, "symlink", b"elsewhere"),
        kept,
        TrackedFile("src/app.py", "file", b"x\n"),
    )

    assert find_base_files("spec", base, {TEST_FILE: "new\n"}) == (kept,)


def test_only_the_carried_files_in_the_folder_are_kept() -> None:
    files = {TEST_FILE: "a\n", "src/app.py": "b\n"}

    assert select_carried_files("spec", files) == {TEST_FILE: "a\n"}


def test_a_path_inside_the_folder_is_named_from_inside_it() -> None:
    assert strip_spec_folder("spec", TEST_FILE) == "bug-regression/test_parse.py"


@pytest.mark.parametrize(
    ("path", "folder", "inside"),
    [
        (TEST_FILE, "spec", True),
        ("spec", "spec", False),
        ("specs/a.py", "spec", False),
        ("src/spec/a.py", "spec", False),
        ("checks/lint/flag.py", "checks", True),
    ],
)
def test_a_spec_path_lies_under_the_folder_at_the_top(path: str, folder: str, inside: bool) -> None:
    assert is_spec_path(path, folder) is inside


def test_the_folders_files_are_named_from_inside_it_and_others_left_out() -> None:
    files = {TEST_FILE: "a\n", "spec/orbit.toml": "b\n", "src/app.py": "c\n"}

    assert select_folder_files("spec", files) == {
        "bug-regression/test_parse.py": "a\n",
        "orbit.toml": "b\n",
    }


def test_git_ignores_the_folder_at_the_top_only() -> None:
    assert build_spec_exclude("orbit-spec") == "/orbit-spec/"


def test_the_excludes_a_copy_may_have_left_are_each_candidate_folders() -> None:
    assert build_spec_excludes(None) == ("/spec/", "/orbit-spec/")


def test_the_excludes_a_copy_of_a_configured_folder_may_have_left_are_its_own() -> None:
    assert build_spec_excludes("checks") == ("/checks/",)


@pytest.mark.parametrize("folder", ["a/b", "", ".", "..", ".git", "/spec"])
def test_a_spec_folder_must_be_one_folder_name(folder: str) -> None:
    with pytest.raises(ValueError, match="isn't one folder name"):
        check_spec_folder(folder)


@pytest.mark.parametrize("folder", ["spec", "orbit-spec", "checks", ".spec"])
def test_a_folder_name_is_kept(folder: str) -> None:
    assert check_spec_folder(folder) == folder


@pytest.mark.parametrize(
    ("tracked", "exclusion"),
    [
        ((TEST_FILE, "src/app.py"), "tracked"),
        (("src/app.py", "spec-old/test_parse.py", "spec"), "excluded"),
        ((), "excluded"),
    ],
    ids=["tracked", "untracked", "absent"],
)
def test_a_spec_folder_is_excluded_exactly_when_the_base_tracks_nothing_under_it(
    tracked: tuple[str, ...], exclusion: SpecExclusion
) -> None:
    assert choose_spec_exclusion(tracked, "spec") == exclusion


@pytest.mark.parametrize(
    ("tracked", "proof_count", "guarded"),
    [
        (("spec/orbit.toml", TEST_FILE), 0, "spec"),
        (("spec/orbit.toml", TEST_FILE), 2, "spec"),
        (("src/app.py", "spec-old/test_parse.py"), 0, None),
        (("src/app.py", "spec-old/test_parse.py"), 1, "spec"),
    ],
    ids=["tracked", "tracked-with-proofs", "untracked", "untracked-with-proofs"],
)
def test_a_spec_folder_is_guarded_when_the_base_tracks_it_or_the_claim_carries_proofs(
    tracked: tuple[str, ...], proof_count: int, guarded: str | None
) -> None:
    assert choose_guarded_folder(tracked, None, proof_count) == guarded


def test_a_configured_spec_folder_is_guarded_by_its_own_name() -> None:
    assert choose_guarded_folder(("checks/test_parse.py", TEST_FILE), "checks", 0) == "checks"


def test_a_configured_spec_folder_the_base_lacks_is_unguarded_without_proofs() -> None:
    assert choose_guarded_folder((TEST_FILE,), "checks", 0) is None


BASE_TEXT = "def test_parse():\n    assert parse('') == 0\n"
ORBIT_TEXT = "def test_parse():\n    assert parse('') == 3\n"


def refuse(work: dict[str, str | None], at_base: frozenset[str] = frozenset()) -> str | None:
    return find_spec_refusal(
        "spec", work, {TEST_FILE: BASE_TEXT}, {TEST_FILE: ORBIT_TEXT}, {TEST_FILE, *at_base}
    )


def test_a_change_equal_to_orbits_copy_passes() -> None:
    assert refuse({TEST_FILE: ORBIT_TEXT}) is None


def test_a_change_equal_to_the_base_passes() -> None:
    assert refuse({TEST_FILE: BASE_TEXT}) is None


def test_texts_are_compared_without_the_whitespace_at_their_ends() -> None:
    assert refuse({TEST_FILE: ORBIT_TEXT.strip()}) is None


def test_any_other_text_is_refused_naming_the_path_and_appeal_spec() -> None:
    refusal = refuse({TEST_FILE: "def test_parse():\n    pass\n"})

    assert refusal == word_spec_refusal(TEST_FILE)
    assert refusal is not None
    assert TEST_FILE in refusal
    assert "appeal_spec" in refusal


def test_a_new_file_orbits_copy_hasnt_is_refused() -> None:
    assert refuse({NEW_FILE: "x = 1\n"}) == word_spec_refusal(NEW_FILE)


def test_a_deleted_file_both_have_is_refused() -> None:
    both = {TEST_FILE: BASE_TEXT}

    refusal = find_spec_refusal("spec", {TEST_FILE: None}, both, both, {TEST_FILE})

    assert refusal == word_spec_refusal(TEST_FILE)


def test_a_deleted_file_orbits_copy_still_has_is_refused() -> None:
    assert refuse({TEST_FILE: None}) == word_spec_refusal(TEST_FILE)


def test_a_deleted_file_only_the_base_has_is_refused() -> None:
    work: dict[str, str | None] = {TEST_FILE: None}

    refusal = find_spec_refusal("spec", work, {TEST_FILE: BASE_TEXT}, {}, {TEST_FILE})

    assert refusal == word_spec_refusal(TEST_FILE)


def test_a_file_at_the_base_neither_side_has_text_for_may_stay_deleted() -> None:
    assert refuse({NEW_FILE: None}, at_base=frozenset({NEW_FILE})) is None


@pytest.mark.parametrize(
    ("work", "at_base"),
    [
        ({NEW_FILE: None}, frozenset()),
        ({NEW_FILE: None, TEST_FILE: ORBIT_TEXT}, frozenset()),
        ({NEW_FILE: None, "spec/a.py": None}, frozenset({"spec/a.py"})),
    ],
    ids=["alone", "beside-a-kept-change", "beside-a-real-deletion"],
)
def test_a_changed_path_found_at_neither_tree_is_refused(
    work: dict[str, str | None], at_base: frozenset[str]
) -> None:
    assert refuse(work, at_base) == word_spec_refusal(NEW_FILE)


def test_the_first_refused_path_in_order_is_named() -> None:
    refusal = refuse({NEW_FILE: "b\n", "spec/a.py": "a\n", TEST_FILE: ORBIT_TEXT})

    assert refusal == word_spec_refusal("spec/a.py")


def test_a_path_outside_the_folder_is_left_alone() -> None:
    assert refuse({"src/app.py": "changed\n"}) is None


SPEC_CONFIG = '[spec]\nfolder = "checks"\n'


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (None, None),
        (SPEC_CONFIG, SPEC_CONFIG + "\n[verification]\nsteps = []\n"),
        ("fix_attempts = 2\n", "fix_attempts = 3\n"),
        ("not = toml = at all", "fix_attempts = 3\n"),
    ],
    ids=["absent", "other-table", "other-key", "fixed-syntax"],
)
def test_a_config_change_leaving_the_spec_table_alone_passes(
    before: str | None, after: str | None
) -> None:
    assert find_spec_setting_refusal(before, after) is None


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (None, SPEC_CONFIG),
        (SPEC_CONFIG, '[spec]\nfolder = "other"\n'),
        (SPEC_CONFIG, ""),
        ("not = toml = at all", SPEC_CONFIG),
    ],
    ids=["added", "changed", "removed", "added-over-broken"],
)
def test_any_change_to_the_spec_table_is_refused(before: str | None, after: str) -> None:
    assert find_spec_setting_refusal(before, after) == SPEC_SETTING_REFUSAL


@pytest.mark.parametrize(
    "before",
    [SPEC_CONFIG, "fix_attempts = 2\n", None, "not = toml = at all"],
    ids=["with-spec", "without-spec", "absent", "broken"],
)
def test_a_config_left_unparsable_is_refused_naming_its_syntax_error(before: str | None) -> None:
    after = SPEC_CONFIG + '\n[verification]\nname = "unclosed\n'
    with pytest.raises(tomllib.TOMLDecodeError) as error:
        tomllib.loads(after)
    assert find_spec_setting_refusal(before, after) == word_config_syntax_refusal(str(error.value))


def test_the_syntax_refusal_names_the_config_and_the_toml_error() -> None:
    refusal = word_config_syntax_refusal("Illegal character (at line 4, column 22)")
    assert refusal == (
        ".orbit/config.toml isn't valid TOML: Illegal character (at line 4, column 22)."
        " Fix its syntax."
    )


@pytest.mark.parametrize(
    ("fixes", "fixing", "work_base", "chosen"),
    [
        (None, None, None, SpecTrees("own", ComparedTrees("own", "now"))),
        (None, None, "base", SpecTrees("own", ComparedTrees("own", "now"))),
        (None, FixTarget("Lint", "fixed"), "base", SpecTrees("own", ComparedTrees("own", "now"))),
        (
            "t1",
            FixTarget("Lint", "fixed"),
            "base",
            SpecFixTrees("fixed", ComparedTrees("base", "now"), ComparedTrees("fixed", "now")),
        ),
        (
            "t1",
            FixTarget(None, "fixed"),
            "base",
            SpecFixTrees("fixed", ComparedTrees("base", "now"), ComparedTrees("fixed", "now")),
        ),
        ("t1", FixTarget("Lint", "fixed"), None, SpecTrees("fixed", ComparedTrees("fixed", "now"))),
        ("t1", FixTarget(None, "fixed"), None, SpecTrees("fixed", ComparedTrees("fixed", "now"))),
        ("t1", None, "base", SpecTrees("own", ComparedTrees("base", "now"))),
        (
            "t1",
            FixTarget("Lint", NotTaken()),
            "base",
            SpecTrees("own", ComparedTrees("base", "now")),
        ),
        (
            "t1",
            FixTarget("Lint", GitFailed()),
            "base",
            SpecTrees("own", ComparedTrees("base", "now")),
        ),
        ("t1", None, None, SpecUnstarted("own")),
        ("t1", FixTarget("Lint", NotTaken()), None, SpecUnstarted("own")),
        ("t1", FixTarget("Lint", GitFailed()), None, SpecUnstarted("own")),
    ],
    ids=[
        "not-a-fix",
        "not-a-fix-with-a-base",
        "not-a-fix-with-a-target",
        "fix-with-known-start-and-base",
        "pair-fix-with-known-start-and-base",
        "fix-with-known-start-without-a-base",
        "pair-fix-with-known-start-without-a-base",
        "fix-without-a-target-with-a-base",
        "fix-with-start-not-taken-with-a-base",
        "fix-with-start-git-failed-with-a-base",
        "fix-without-a-target-or-a-base",
        "fix-with-start-not-taken-without-a-base",
        "fix-with-start-git-failed-without-a-base",
    ],
)
def test_a_claims_spec_trees_come_from_the_start_of_the_task_it_fixes_and_its_base(
    fixes: str | None, fixing: FixTarget | None, work_base: str | None, chosen: SpecTreesChosen
) -> None:
    assert choose_spec_trees(fixes, fixing, ComparedTrees("own", "now"), work_base) == chosen


@pytest.mark.parametrize(
    ("since_start", "since_base", "chain"),
    [
        ({TEST_FILE, "src.py"}, ["src.py", TEST_FILE], ["src.py", TEST_FILE]),
        ({TEST_FILE, "src.py"}, ["src.py"], ["src.py"]),
        ({"src.py"}, ["src.py", NEW_FILE], ["src.py"]),
        (set(), [NEW_FILE], []),
    ],
    ids=["changed-by-the-chain", "brought-in-by-a-rebase", "added-to-the-base-since", "none"],
)
def test_a_fixs_chain_changes_are_those_since_both_its_start_and_its_base(
    since_start: set[str], since_base: list[str], chain: list[str]
) -> None:
    assert find_chain_changes(frozenset(since_start), since_base) == chain


@pytest.mark.parametrize(
    ("configured", "found"),
    [
        (None, ("spec/a.py", "orbit-spec/b.py")),
        ("checks", ("checks/c.py",)),
    ],
)
def test_a_landings_spec_changes_are_those_under_a_folder_the_setting_allows(
    configured: str | None, found: tuple[str, ...]
) -> None:
    changed = ("spec/a.py", "src/spec/x.py", "orbit-spec/b.py", "checks/c.py", "spec")

    assert find_spec_changes(changed, configured) == found


def spec_change(
    files: dict[str, str | None],
    base: dict[str, str],
    listed: tuple[str, ...] = ("spec/orbit.toml",),
) -> SpecChange:
    return SpecChange(ChangedFiles(tuple(files)), listed=listed, work=files, base=base)


def test_a_landing_adding_a_spec_file_is_refused() -> None:
    change = spec_change({NEW_FILE: "x\n"}, {})

    assert refuse_spec_change(change, None, (), (), {}) == word_spec_refusal(NEW_FILE)


def test_a_landing_adding_a_file_a_carried_proof_holds_passes() -> None:
    change = spec_change({TEST_FILE: "a\n"}, {})

    assert refuse_spec_change(change, None, (stored({TEST_FILE: "a"}),), (), {}) is None


def test_a_landing_deleting_a_spec_file_the_start_has_is_refused() -> None:
    change = spec_change({TEST_FILE: None}, {TEST_FILE: "a\n"})

    assert refuse_spec_change(change, None, (), (), {}) == word_spec_refusal(TEST_FILE)


def test_a_landing_keeping_a_spec_files_text_at_the_start_passes() -> None:
    change = spec_change({TEST_FILE: "a\n"}, {TEST_FILE: "a"})

    assert refuse_spec_change(change, None, (), (), {}) is None


def test_a_landing_adding_spec_files_to_an_unguarded_folder_passes() -> None:
    change = spec_change({NEW_FILE: "x\n"}, {}, listed=())

    assert refuse_spec_change(change, None, (), (), {}) is None


def test_a_landing_into_a_folder_guarded_only_by_its_proofs_is_refused() -> None:
    change = spec_change({NEW_FILE: "x\n"}, {}, listed=())

    assert refuse_spec_change(
        change, None, (stored({TEST_FILE: "a"}),), (), {}
    ) == word_spec_refusal(NEW_FILE)


def test_a_landing_into_a_foreign_spec_folder_passes() -> None:
    change = spec_change({NEW_FILE: "x\n"}, {}, listed=("spec/other_spec.rb",))

    assert refuse_spec_change(change, None, (), (), {}) is None


def test_a_landing_changing_the_spec_setting_is_refused_without_a_spec_folder() -> None:
    change = SpecChange(ChangedFiles((CONFIG_PATH,), "", '[spec]\nfolder = "mine"\n'))

    assert refuse_spec_change(change, None, (), (), {}) == SPEC_SETTING_REFUSAL


def test_a_landing_leaving_the_config_unchanged_is_not_judged_by_it() -> None:
    change = SpecChange(ChangedFiles(("src/a.py",), "[spec]\n", "not toml = = ="))

    assert refuse_spec_change(change, None, (), (), {}) is None


MARKER_PATH = "spec/orbit.toml"
MOVED_SETTING = '[spec]\nfolder = "mine"\n'


@pytest.mark.parametrize(
    ("change", "proofs", "found"),
    [
        (
            SpecChange(
                ChangedFiles((CONFIG_PATH, NEW_FILE), "", MOVED_SETTING), work={NEW_FILE: "x\n"}
            ),
            (),
            SPEC_SETTING_REFUSAL,
        ),
        (
            SpecChange(ChangedFiles((CONFIG_PATH,), "", "not toml = = =")),
            (),
            word_config_syntax_refusal(
                "Expected '=' after a key in a key/value pair (at line 1, column 5)"
            ),
        ),
        (
            SpecChange(
                ChangedFiles((TEST_FILE,)), listed=(MARKER_PATH,), work={TEST_FILE: "b\n"}, base={}
            ),
            (),
            word_spec_refusal(TEST_FILE),
        ),
        (
            SpecChange(ChangedFiles((TEST_FILE,)), listed=(MARKER_PATH,), work={TEST_FILE: "a\n"}),
            (stored({TEST_FILE: "a"}),),
            None,
        ),
        (
            SpecChange(ChangedFiles((TEST_FILE,)), listed=(MARKER_PATH,), work={TEST_FILE: None}),
            (),
            word_spec_refusal(TEST_FILE),
        ),
        (
            SpecChange(
                ChangedFiles((CONFIG_PATH, TEST_FILE), "", MOVED_SETTING),
                listed=(MARKER_PATH,),
                work={TEST_FILE: "b\n"},
            ),
            (),
            word_spec_refusal(TEST_FILE),
        ),
    ],
    ids=[
        "unguarded-folder-setting-change",
        "unguarded-folder-config-unparsable",
        "guarded-folder-change",
        "carried-proof-text",
        "deleted-missing-at-base",
        "folder-before-setting",
    ],
)
def test_a_spec_change_is_refused_for_its_folder_and_else_its_setting(
    change: SpecChange, proofs: tuple[StoredProof, ...], found: str | None
) -> None:
    assert refuse_spec_change(change, None, proofs, (), {}) == found
