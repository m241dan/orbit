from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.recipes import (
    MAX_REBASE_CHARACTERS,
    REBASE_NEEDS,
    UNPROVEN_RECIPE,
    HeldWorkStep,
    Recipe,
    RecipeAsker,
    RecipeImage,
    carry_recipe_files,
    choose_held_work_step,
    choose_recipe_asker,
    choose_work_image,
    drop_recipe_images,
    find_landed_image,
    find_moved_image,
    find_task_image,
    is_new_to_record,
    is_waiting_for_rebase,
    keep_recipe_image,
    list_ended_images,
    list_landable_recipes,
    list_recipe_carriers,
    list_recipe_digests,
    list_recipe_paths,
    list_task_images,
    make_rebase_need,
    name_recipe,
    read_recipe,
    take_recipe_image,
    word_recipe_files,
)
from orbit.agent.domain.step_images import StepsRefused
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import TaskSpec, TaskState

CONFIG = ".orbit/config.toml"
BASE_FILES: dict[str, str | None] = {
    "Containerfile": "FROM wolfi-base\n",
    ".dockerignore": ".venv\n",
    CONFIG: '[habitat]\ninputs = ["uv.lock"]\n',
}
BASE_RECIPE = name_recipe(read_recipe(BASE_FILES))
PROTOC = "FROM wolfi-base\nRUN apk add protoc\n"
PROVEN = replace(
    start_habitat("w1", HabitatOrigin("repository", "Containerfile", None), ()),
    state="proven",
    habitat_digest="sha256:habitat",
    slice_digest="sha256:slice",
)


def image_for(files: dict[str, str | None], task_id: str = "1") -> RecipeImage:
    return RecipeImage(
        name_recipe(read_recipe(files)),
        "sha256:habitat-2",
        "sha256:slice-2",
        (),
        7,
        "s1",
        task_id,
        files,
        BASE_RECIPE,
        "Dockerfile",
        None,
    )


def test_the_recipe_paths_are_the_config_dockerignore_and_every_dockerfile_detection_finds() -> (
    None
):
    assert list_recipe_paths(None) == (".dockerignore", CONFIG, "Containerfile", "Dockerfile")
    assert list_recipe_paths('[habitat]\ndockerfile = "docker/dev.Dockerfile"\n') == (
        ".dockerignore",
        CONFIG,
        "Containerfile",
        "Dockerfile",
        "docker/dev.Dockerfile",
    )


def test_a_recipe_reads_the_dockerfile_detection_finds_its_ignores_and_habitat_keys() -> None:
    files: dict[str, str | None] = {
        **BASE_FILES,
        "Dockerfile": "FROM debian\n",
        CONFIG: '[habitat]\ntarget = "dev"\ntest_podman = true\n',
    }

    assert read_recipe(files) == Recipe(
        "Containerfile", "FROM wolfi-base", ".venv", (("target", "'dev'"),)
    )


def test_a_configured_dockerfile_is_the_recipes_even_beside_a_root_one() -> None:
    files: dict[str, str | None] = {
        "Containerfile": "FROM wolfi-base\n",
        "docker/dev": "FROM debian\n",
        CONFIG: '[habitat]\ndockerfile = "docker/dev"\n',
    }

    recipe = read_recipe(files)

    assert (recipe.dockerfile_path, recipe.dockerfile) == ("docker/dev", "FROM debian")


@pytest.mark.parametrize(
    "config",
    ["[habitat", 'habitat = "x"'],
    ids=["not toml", "not a table"],
)
def test_a_config_whose_habitat_cant_be_read_has_a_recipe_of_its_own(config: str) -> None:
    unreadable = read_recipe({**BASE_FILES, CONFIG: config})

    assert unreadable.keys == (("habitat", "unreadable"),)
    assert unreadable != read_recipe(BASE_FILES)


def test_a_missing_or_deleted_file_reads_as_none() -> None:
    recipe = read_recipe({"Containerfile": None, ".dockerignore": None})

    assert recipe == Recipe(None, None, None, ())


@pytest.mark.parametrize(
    "changed",
    [
        {"Containerfile": PROTOC},
        {".dockerignore": ".venv\nnode_modules\n"},
        {CONFIG: '[habitat]\ninputs = ["uv.lock", "package-lock.json"]\n'},
        {"Containerfile": None, "Dockerfile": "FROM wolfi-base\n"},
    ],
    ids=["dockerfile", "dockerignore", "habitat key", "dockerfile moved"],
)
def test_a_recipe_file_changed_changes_the_recipes_name(changed: dict[str, str | None]) -> None:
    assert name_recipe(read_recipe({**BASE_FILES, **changed})) != name_recipe(
        read_recipe(BASE_FILES)
    )


@pytest.mark.parametrize(
    "changed",
    [
        {"Containerfile": "FROM wolfi-base"},
        {CONFIG: '[habitat]\ninputs = ["uv.lock"]\ncheck_tmp_mb = 512\n\n[spec]\nfolder = "s"\n'},
        {"src/main.py": "print()\n"},
    ],
    ids=["trailing newline", "other config keys", "other files"],
)
def test_what_isnt_the_recipe_keeps_its_name(changed: dict[str, str | None]) -> None:
    assert name_recipe(read_recipe({**BASE_FILES, **changed})) == name_recipe(
        read_recipe(BASE_FILES)
    )


def test_a_habitat_keys_table_is_named_the_same_whatever_its_order() -> None:
    first = read_recipe({**BASE_FILES, CONFIG: "[habitat]\ninputs = { a = 1, b = [2] }\n"})
    second = read_recipe({**BASE_FILES, CONFIG: "[habitat]\ninputs = { b = [2], a = 1 }\n"})

    assert name_recipe(first) == name_recipe(second)


def test_the_same_recipe_is_named_the_same_on_every_read() -> None:
    assert name_recipe(read_recipe(dict(BASE_FILES))) == name_recipe(read_recipe(BASE_FILES))
    assert name_recipe(read_recipe(BASE_FILES)).startswith("recipe:")


WITH_PROTOC: dict[str, str | None] = {**BASE_FILES, "Containerfile": PROTOC}


@pytest.mark.parametrize(
    ("work", "record", "images", "chosen"),
    [
        (BASE_FILES, PROVEN, (), "sha256:slice"),
        (BASE_FILES, PROVEN, (image_for(WITH_PROTOC),), "sha256:slice"),
        (WITH_PROTOC, PROVEN, (image_for(WITH_PROTOC),), "sha256:slice-2"),
        (
            WITH_PROTOC,
            PROVEN,
            (image_for(WITH_PROTOC), replace(image_for(WITH_PROTOC), slice_digest="sha256:new")),
            "sha256:new",
        ),
        (WITH_PROTOC, PROVEN, (), StepsRefused(UNPROVEN_RECIPE)),
        (WITH_PROTOC, PROVEN, (image_for(BASE_FILES),), StepsRefused(UNPROVEN_RECIPE)),
        (
            BASE_FILES,
            None,
            (),
            StepsRefused("This repository has no proven habitat yet; build one first."),
        ),
    ],
    ids=[
        "the base's recipe",
        "the base's recipe beside a proven one",
        "a proven recipe",
        "the newest proof of a recipe",
        "an unproven recipe",
        "another recipe proven",
        "no proven habitat",
    ],
)
def test_work_runs_on_the_image_proven_for_its_recipe(
    work: dict[str, str | None],
    record: HabitatRecord | None,
    images: tuple[RecipeImage, ...],
    chosen: str | StepsRefused,
) -> None:
    assert choose_work_image(read_recipe(work), read_recipe(BASE_FILES), record, images) == chosen


def test_an_unproven_recipe_is_refused_naming_needs_habitat() -> None:
    assert "needs_habitat" in UNPROVEN_RECIPE


PAUSED = HabitatWait("3", ("protoc",), 1, "sha256:slice")
LISTED = ("w1",)


@pytest.mark.parametrize(
    ("pod_commands", "record", "wait", "asker"),
    [
        (LISTED, PROVEN, PAUSED, RecipeAsker("s1", "3")),
        ((), PROVEN, PAUSED, None),
        (("w2",), PROVEN, PAUSED, None),
        (LISTED, replace(PROVEN, slice_digest=None, state="none"), PAUSED, None),
        (LISTED, replace(PROVEN, state="broken"), PAUSED, None),
        (LISTED, replace(PROVEN, state="stale"), PAUSED, None),
        (LISTED, None, PAUSED, None),
        (LISTED, PROVEN, None, None),
        (LISTED, PROVEN, replace(PAUSED, state="rerunning"), None),
    ],
    ids=[
        "a listed workspace's paused coder",
        "no listed workspace",
        "another workspace listed",
        "the repository's first recipe",
        "the repository's habitat broken",
        "the repository's habitat stale",
        "no habitat",
        "no task waiting",
        "the waiting task rerunning",
    ],
)
def test_a_proven_proposal_is_kept_only_for_a_coder_paused_in_a_listed_workspace(
    pod_commands: tuple[str, ...],
    record: HabitatRecord | None,
    wait: HabitatWait | None,
    asker: RecipeAsker | None,
) -> None:
    assert choose_recipe_asker("w1", pod_commands, record, ("s1", wait)) == asker


def test_a_tasks_image_is_its_sessions_newest() -> None:
    first = image_for(WITH_PROTOC, "3")
    other_session = replace(image_for(BASE_FILES, "3"), session_id="s2")
    newest = replace(image_for({**WITH_PROTOC, ".dockerignore": "x\n"}, "3"))

    images = (first, other_session, newest)

    assert find_task_image(images, "s1", "3") == newest
    assert find_task_image(images, "s2", "3") == other_session
    assert find_task_image(images, "s1", "4") is None


def test_a_recipe_proven_again_replaces_its_image_newest() -> None:
    first, other = image_for(WITH_PROTOC), image_for(BASE_FILES)
    again = replace(first, slice_digest="sha256:again")

    assert keep_recipe_image((first, other), again) == (other, again)


def test_the_digests_kept_are_each_images_habitat_and_slice() -> None:
    images = (image_for(WITH_PROTOC), replace(image_for(BASE_FILES), slice_digest="sha256:s3"))

    assert list_recipe_digests(images) == {"sha256:habitat-2", "sha256:slice-2", "sha256:s3"}


def test_recipe_files_without_the_config_are_written_as_they_are() -> None:
    files: dict[str, str | None] = {"Containerfile": PROTOC, ".dockerignore": None}

    assert carry_recipe_files(files, "[spec]\n") == files


def test_the_recipes_config_keeps_the_works_own_keys_and_sets_the_recipes() -> None:
    recipe = '[habitat]\ndockerfile = "docker/dev"\ntarget = "dev"\n'
    work = '# mine\n[habitat]\ntarget = "prod"\ninputs = ["uv.lock"]\ncheck_tmp_mb = 64\n'

    carried = carry_recipe_files({CONFIG: recipe}, work)

    assert carried == {
        CONFIG: '# mine\n[habitat]\ntarget = "dev"\ncheck_tmp_mb = 64\ndockerfile = "docker/dev"\n'
    }


def test_a_config_without_a_habitat_table_gains_none_from_a_recipe_setting_no_keys() -> None:
    carried = carry_recipe_files({CONFIG: '[spec]\nfolder = "s"\n'}, "[checks]\n")

    assert carried == {CONFIG: "[checks]\n"}


@pytest.mark.parametrize(
    ("recipe", "work"),
    [("[habitat", "[spec]\n"), ('[habitat]\ntarget = "dev"\n', "[spec")],
    ids=["recipe not toml", "work not toml"],
)
def test_a_config_that_isnt_toml_is_written_as_the_recipe_has_it(recipe: str, work: str) -> None:
    assert carry_recipe_files({CONFIG: recipe}, work) == {CONFIG: recipe}


def test_a_recipe_deleting_the_config_deletes_it() -> None:
    assert carry_recipe_files({CONFIG: None}, "[spec]\n") == {CONFIG: None}


def test_a_carried_config_ends_with_a_newline() -> None:
    carried = carry_recipe_files({CONFIG: '[habitat]\ntarget = "dev"'}, '[habitat]\ntarget = "a"')

    assert carried == {CONFIG: '[habitat]\ntarget = "dev"\n'}


MOVED_BASE: dict[str, str | None] = {**BASE_FILES, "Containerfile": "FROM wolfi-base:2\n"}


def board_of(*links: tuple[str, str | None]) -> dict[str, TaskState]:
    return {
        task_id: TaskState(id=task_id, task=TaskSpec(prompt="Add protoc."), fixes=fixes)
        for task_id, fixes in links
    }


def with_removed(tasks: dict[str, TaskState], task_id: str, *removed: str) -> dict[str, TaskState]:
    return tasks | {task_id: tasks[task_id].model_copy(update={"fixes_removed": removed})}


@pytest.mark.parametrize(
    ("task_ids", "tasks", "carriers"),
    [
        (("1",), board_of(("1", None)), {"1"}),
        (("2",), board_of(("1", None), ("2", "1")), {"2", "1"}),
        (("3",), board_of(("1", None), ("2", "1"), ("3", "2")), {"3", "2", "1"}),
        (("2", "4"), board_of(("1", None), ("2", "1"), ("4", None)), {"2", "1", "4"}),
        (("1",), board_of(("1", None), ("2", "1")), {"1"}),
        (("2",), board_of(("2", "1")), {"2"}),
        (("5",), board_of(), {"5"}),
        (("2",), board_of(("1", "2"), ("2", "1")), {"2", "1"}),
        ((), board_of(("1", None)), set()),
        (("2",), with_removed(board_of(("2", None)), "2", "1"), {"2", "1"}),
        (("3",), with_removed(board_of(("1", None), ("3", "1")), "3", "2"), {"3", "2", "1"}),
        (("3",), with_removed(board_of(("2", None), ("3", "2")), "2", "1"), {"3", "2", "1"}),
        (("3",), with_removed(board_of(("3", None)), "3", "2", "1"), {"3", "2", "1"}),
        (("4",), with_removed(board_of(("2", None), ("4", None)), "2", "1"), {"4"}),
        (("2",), with_removed(board_of(("1", None), ("2", "1")), "1", "0"), {"2", "1", "0"}),
    ],
    ids=[
        "a task alone",
        "a fix",
        "a fix of a fix",
        "a fix beside an unrelated task",
        "a root not carrying its fix's",
        "a fix whose root left the board",
        "a task not on the board",
        "a cycle",
        "no tasks",
        "a fix whose root was removed",
        "a fix of a fix whose middle was removed",
        "a fix of a fix whose root was removed",
        "a fix of a fix whose root and middle were removed",
        "a task beside a fix whose root was removed",
        "a fix whose root recorded a removed task",
    ],
)
def test_a_fix_carries_the_images_of_every_task_up_its_chain_to_the_root(
    task_ids: tuple[str, ...], tasks: dict[str, TaskState], carriers: set[str]
) -> None:
    assert list_recipe_carriers(task_ids, tasks.get) == carriers


def test_a_tasks_images_are_those_its_session_kept_for_it() -> None:
    mine, other_task = image_for(WITH_PROTOC, "3"), image_for(BASE_FILES, "4")
    other_session = replace(image_for(WITH_PROTOC, "3"), session_id="s2")

    images = (mine, other_task, other_session)

    assert list_task_images(images, "s1", ("3",)) == (mine,)
    assert list_task_images(images, "s1", ("3", "4")) == (mine, other_task)


def test_work_may_land_only_with_a_recipe_proven_over_the_bases_recipe() -> None:
    over_base = image_for(WITH_PROTOC)
    over_earlier = replace(image_for({"Dockerfile": PROTOC}), base_recipe="recipe:earlier")

    landable = list_landable_recipes((over_base, over_earlier), read_recipe(BASE_FILES))

    assert landable == {over_base.name}


def test_work_carrying_a_recipe_proven_over_an_earlier_base_recipe_has_moved() -> None:
    image = image_for(WITH_PROTOC)
    work = read_recipe(WITH_PROTOC)

    assert find_moved_image((image,), work, read_recipe(MOVED_BASE)) == image
    assert find_moved_image((image,), work, read_recipe(BASE_FILES)) is None
    assert find_moved_image((image,), read_recipe(MOVED_BASE), read_recipe(MOVED_BASE)) is None
    assert find_moved_image(
        (image,), read_recipe({"Dockerfile": "x"}), read_recipe(MOVED_BASE)
    ) is (None)


def test_the_landed_image_is_the_one_proven_for_the_bases_recipe_now() -> None:
    image, other = image_for(WITH_PROTOC), image_for({"Dockerfile": PROTOC})

    assert find_landed_image((other, image), read_recipe(WITH_PROTOC)) == image
    assert find_landed_image((other,), read_recipe(WITH_PROTOC)) is None


def test_a_moved_image_is_the_newest_proven_for_the_works_recipe() -> None:
    older = image_for(WITH_PROTOC)
    newer = replace(older, slice_digest="sha256:slice-3")

    assert (
        find_moved_image((older, newer), read_recipe(WITH_PROTOC), read_recipe(MOVED_BASE)) == newer
    )


def test_the_landed_image_is_the_newest_proven_for_the_bases_recipe() -> None:
    older = image_for(WITH_PROTOC)
    newer = replace(older, slice_digest="sha256:slice-3")

    assert find_landed_image((older, newer), read_recipe(WITH_PROTOC)) == newer


def test_a_landed_image_proves_the_record_with_its_digests_hosts_and_recipe() -> None:
    image = replace(image_for(WITH_PROTOC), allowed_hosts=("pypi.org",), target="test")
    now = datetime(2026, 12, 30, tzinfo=UTC)

    taken = take_recipe_image(replace(PROVEN, last_failure="old"), image, ("c9", {"a": "b"}), now)

    assert taken == replace(
        PROVEN,
        source="builder",
        dockerfile_path="Dockerfile",
        target="test",
        allowed_hosts=("pypi.org",),
        habitat_digest="sha256:habitat-2",
        slice_digest="sha256:slice-2",
        built_at_commit="c9",
        inputs={"a": "b"},
        state="proven",
        proven_at=now,
        last_failure=None,
    )


def test_a_landed_image_proves_the_record_with_the_verify_steps_confirmed_with_it() -> None:
    confirmed = (VerificationStep("Tool", ("tool", "--version")),)
    image = replace(image_for(WITH_PROTOC), verify=confirmed)
    record = replace(PROVEN, verify=(VerificationStep("Old", ("old",)),))

    taken = take_recipe_image(record, image, ("c9", {}), datetime(2026, 12, 30, tzinfo=UTC))

    assert taken.verify == confirmed


def test_an_image_kept_without_verify_steps_proves_the_record_with_its_own() -> None:
    own = (VerificationStep("Old", ("old",)),)
    record = replace(PROVEN, verify=own)

    taken = take_recipe_image(
        record, image_for(WITH_PROTOC), ("c9", {}), datetime(2026, 12, 30, tzinfo=UTC)
    )

    assert taken.verify == own


RECORDS_STEPS = (VerificationStep("Old", ("old",)),)
RECORDS_IMAGE = replace(image_for(WITH_PROTOC), slice_digest="sha256:slice")


@pytest.mark.parametrize(
    ("image", "is_new"),
    [
        (image_for(WITH_PROTOC), True),
        (replace(RECORDS_IMAGE, verify=(VerificationStep("New", ("new",)),)), True),
        (RECORDS_IMAGE, False),
        (replace(RECORDS_IMAGE, verify=RECORDS_STEPS), False),
        (replace(RECORDS_IMAGE, verify=RECORDS_STEPS, allowed_hosts=("pypi.org",)), True),
    ],
    ids=["slice differs", "verify differs", "verify none", "verify equal", "hosts differ"],
)
def test_a_landed_image_is_new_to_the_record_when_its_slice_steps_or_hosts_differ(
    image: RecipeImage, is_new: bool
) -> None:
    assert is_new_to_record(replace(PROVEN, verify=RECORDS_STEPS), image) is is_new


LIVE_IMAGE = image_for(WITH_PROTOC, "3")
ENDED_IMAGE = image_for(BASE_FILES, "4")
OTHER_SESSIONS_IMAGE = replace(image_for({"Dockerfile": PROTOC}, "5"), session_id="s2")
ENDED_PAIR = (ENDED_IMAGE, replace(ENDED_IMAGE, name="recipe:other"))


@pytest.mark.parametrize(
    ("images", "live", "ended"),
    [
        ((), ("3",), ()),
        ((LIVE_IMAGE,), ("3",), ()),
        ((LIVE_IMAGE, ENDED_IMAGE), ("3",), (ENDED_IMAGE,)),
        ((LIVE_IMAGE, ENDED_IMAGE), (), (LIVE_IMAGE, ENDED_IMAGE)),
        ((LIVE_IMAGE, ENDED_IMAGE), ("3", "4"), ()),
        ((OTHER_SESSIONS_IMAGE,), (), ()),
        (ENDED_PAIR, ("3",), ENDED_PAIR),
    ],
    ids=[
        "none kept",
        "task live",
        "task ended",
        "no task live",
        "every task live",
        "another session's",
        "every image of an ended task",
    ],
)
def test_the_images_ended_are_the_sessions_whose_task_isnt_live(
    images: tuple[RecipeImage, ...], live: tuple[str, ...], ended: tuple[RecipeImage, ...]
) -> None:
    assert list_ended_images(images, "s1", live) == ended


def test_dropped_recipes_leave_the_others_images() -> None:
    first, second = image_for(WITH_PROTOC), image_for(BASE_FILES)

    assert drop_recipe_images((first, second), {first.name, "recipe:none"}) == (second,)


def test_a_moved_recipes_need_asks_the_builder_to_rebase_its_files() -> None:
    need = make_rebase_need(image_for({"Dockerfile": PROTOC, ".dockerignore": None}))

    assert need.needs == REBASE_NEEDS
    assert need.rebase == (
        ".dockerignore: deleted\n\nDockerfile:\n```\nFROM wolfi-base\nRUN apk add protoc\n```"
    )


def test_recipe_files_worded_for_the_builder_are_cut_to_a_bound() -> None:
    worded = word_recipe_files({"Dockerfile": "x" * (MAX_REBASE_CHARACTERS * 2)})

    assert len(worded) <= MAX_REBASE_CHARACTERS


@pytest.mark.parametrize(
    ("wait", "rebasing"),
    [
        (None, False),
        (HabitatWait("1", ("protoc",), 1), False),
        (HabitatWait("1", REBASE_NEEDS, 1), True),
        (HabitatWait("1", REBASE_NEEDS, 1, state="rerunning"), True),
    ],
)
def test_only_a_wait_for_a_rebased_recipe_waits_for_a_rebase(
    wait: HabitatWait | None, rebasing: bool
) -> None:
    assert is_waiting_for_rebase(wait) is rebasing


@pytest.mark.parametrize(
    ("wait", "step"),
    [
        (None, "land_or_rebase"),
        (HabitatWait("2", ("protoc",), 1), "land_unmoved"),
        (HabitatWait("2", ("protoc",), 1, state="rerunning"), "land_unmoved"),
        (HabitatWait("2", REBASE_NEEDS, 1), "wait"),
        (HabitatWait("2", REBASE_NEEDS, 1, state="rerunning"), "wait"),
    ],
)
def test_held_work_asks_for_its_rebase_only_with_no_wait_kept(
    wait: HabitatWait | None, step: HeldWorkStep
) -> None:
    assert choose_held_work_step(wait) == step
