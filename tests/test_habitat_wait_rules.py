from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.domain.habitat_waits import (
    BUILDER_DONE_UNPROVEN,
    MAX_NEED_CHARACTERS,
    MAX_NEEDS,
    MAX_REASON_CHARACTERS,
    AskNoBuilder,
    BuilderAsk,
    BuilderDone,
    BuilderEnding,
    BuilderFailed,
    CoderAsking,
    HabitatNeed,
    HabitatWait,
    JoinBuilderTask,
    NeedAsk,
    NeedEnding,
    NeedProven,
    NeedRefused,
    QueueBuilderTask,
    Renewal,
    ask_habitat,
    choose_builder_ask,
    choose_builder_ending,
    choose_last_failure,
    choose_need_ask,
    choose_turn_start,
    find_failure,
    is_proven_anew,
    read_builder_ending,
    read_habitat_need,
    resume_for_recipe,
    resume_wait,
    word_asked_again,
    word_broken_wait,
    word_builder_ending,
    word_builder_need,
    word_need_proven,
    word_need_refused,
    word_recipe_unset,
    word_recipe_unwritten,
    word_rerun_prompt,
    word_waiting_reason,
    word_waiting_refusal,
)
from orbit.agent.domain.habitats import (
    HabitatOrigin,
    HabitatRecord,
    break_habitat,
    start_habitat,
)
from orbit.agent.domain.memory import MemoryStart
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import Role
from orbit.protocol import CODER, HABITAT_BUILDER, TaskSpec, TaskState, TaskStatus
from orbit.protocol.habitats import word_habitat_pause

NEEDS = ("protoc", "postgres")
WAIT = HabitatWait("3", NEEDS, 1, "sha256:slice-1")
ASKED_AT = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
REBUILT_AT = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)


def record(
    state: str, digest: str | None, failure: str | None = None, proven_at: datetime | None = None
) -> HabitatRecord:
    started = start_habitat("w1", HabitatOrigin("repository", "Containerfile", None), ())
    return replace(
        started,
        state=state,  # type: ignore[arg-type]
        slice_digest=digest,
        last_failure=failure,
        proven_at=proven_at,
    )


def test_a_need_reads_its_needs_once_each_in_order_and_its_reason() -> None:
    arguments = {"needs": [" protoc ", "postgres", "protoc"], "reason": " It compiles. "}
    assert read_habitat_need(arguments) == HabitatNeed(NEEDS, "It compiles.")


def test_a_need_without_a_reason_has_none() -> None:
    assert read_habitat_need({"needs": ["protoc"]}) == HabitatNeed(("protoc",), "")


def test_a_needs_long_reason_is_cut() -> None:
    need = read_habitat_need({"needs": ["protoc"], "reason": "x" * (MAX_REASON_CHARACTERS + 10)})
    assert isinstance(need, HabitatNeed) and need.reason.endswith("[… cut]")


@pytest.mark.parametrize(
    ("arguments", "refusal"),
    [
        ({"needs": []}, "needs_habitat refused: needs:"),
        ({"needs": ["  "]}, "needs_habitat refused: needs.1:"),
        ({"needs": ["x" * (MAX_NEED_CHARACTERS + 1)]}, "needs_habitat refused: needs.1:"),
        ({"needs": ["tool"] * (MAX_NEEDS + 1)}, "needs_habitat refused: needs:"),
        ({"reason": "why"}, "needs_habitat refused: needs:"),
        ({"needs": ["protoc"], "other": 1}, "needs_habitat refused: other:"),
    ],
)
def test_a_need_that_breaks_the_rules_is_refused_naming_the_argument(
    arguments: dict[str, Any], refusal: str
) -> None:
    refused = read_habitat_need(arguments)
    assert isinstance(refused, ArgumentsRefused) and refused.text.startswith(refusal)


def test_a_need_refused_is_said_in_full() -> None:
    refused = read_habitat_need({"reason": "why"})
    assert refused == ArgumentsRefused("needs_habitat refused: needs: Field required")


def test_a_tasks_first_ask_waits_paused_at_the_habitats_slice() -> None:
    assert ask_habitat(None, "3", NEEDS, "sha256:slice-1") == WAIT


def test_another_ask_from_the_same_task_counts_on_paused_at_the_slice_now() -> None:
    rerunning = replace(WAIT, state="rerunning")
    asked = ask_habitat(rerunning, "3", ("ffmpeg",), "sha256:slice-2")
    assert asked == HabitatWait("3", ("ffmpeg",), 2, "sha256:slice-2")


def test_an_ask_keeps_when_the_habitat_was_last_proven() -> None:
    asked = ask_habitat(WAIT, "3", NEEDS, "sha256:slice-1", ASKED_AT)
    assert asked == HabitatWait("3", NEEDS, 2, "sha256:slice-1", proven_at=ASKED_AT)


def test_an_ask_from_another_task_is_its_first() -> None:
    assert ask_habitat(WAIT, "4", ("ffmpeg",), None) == HabitatWait("4", ("ffmpeg",), 1, None)


def test_a_habitat_proven_with_a_new_slice_reruns_the_task() -> None:
    assert resume_wait(WAIT, record("proven", "sha256:slice-2")) == replace(WAIT, state="rerunning")


def test_a_wait_asked_with_no_slice_reruns_once_one_is_proven() -> None:
    wait = replace(WAIT, digest=None)
    assert resume_wait(wait, record("proven", "sha256:slice-1")) is not None


@pytest.mark.parametrize("asks", [1, 2])
def test_a_habitat_proven_again_after_an_ask_reruns_the_task_on_the_same_slice(asks: int) -> None:
    wait = replace(WAIT, asks=asks, proven_at=ASKED_AT)
    rebuilt = record("proven", "sha256:slice-1", proven_at=REBUILT_AT)
    assert resume_wait(wait, rebuilt) == replace(wait, state="rerunning")


def test_a_habitat_first_proven_after_a_second_ask_reruns_the_task() -> None:
    wait = replace(WAIT, asks=2)
    assert resume_wait(wait, record("proven", "sha256:slice-1", proven_at=REBUILT_AT)) is not None


@pytest.mark.parametrize(
    ("wait", "seen"),
    [
        (WAIT, record("proven", "sha256:slice-1")),
        (
            replace(WAIT, asks=2, proven_at=ASKED_AT),
            record("proven", "sha256:slice-1", proven_at=ASKED_AT),
        ),
        (replace(WAIT, asks=2), record("proven", "sha256:slice-1")),
        (
            replace(WAIT, asks=2, proven_at=ASKED_AT),
            record("building", "sha256:slice-1", proven_at=REBUILT_AT),
        ),
        (WAIT, record("proven", None)),
        (WAIT, record("building", "sha256:slice-2")),
        (replace(WAIT, state="rerunning"), record("proven", "sha256:slice-2")),
    ],
    ids=[
        "same-slice",
        "second-ask-same-proof",
        "second-ask-never-proven",
        "second-ask-not-proven",
        "no-slice",
        "not-proven",
        "rerunning",
    ],
)
def test_a_wait_stays_as_it_is_until_the_habitat_is_proven_anew(
    wait: HabitatWait, seen: HabitatRecord
) -> None:
    assert resume_wait(wait, seen) is None


@pytest.mark.parametrize(
    ("seen", "proven"),
    [
        (record("proven", "sha256:slice-2"), True),
        (record("proven", "sha256:slice-1"), False),
        (record("broken", "sha256:slice-2"), False),
    ],
    ids=["new-slice", "same-slice", "broken"],
)
def test_a_held_wait_is_proven_anew_only_by_a_habitat_proven_anew_for_it(
    seen: HabitatRecord, proven: bool
) -> None:
    assert is_proven_anew(WAIT, seen) is proven


DONE = BuilderDone()
FAILED = BuilderFailed("blocked")


@pytest.mark.parametrize(
    ("renewal", "seen", "ended", "ending"),
    [
        ("renewed", record("proven", "sha256:slice-1"), DONE, NeedProven()),
        ("unrenewed", record("proven", "sha256:slice-2"), DONE, NeedProven()),
        ("unrenewed", record("proven", "sha256:slice-1", proven_at=REBUILT_AT), DONE, NeedProven()),
        ("unrenewed", record("proven", "sha256:slice-1"), DONE, NeedRefused(BUILDER_DONE_UNPROVEN)),
        ("unrenewed", record("broken", "sha256:slice-2"), DONE, NeedRefused(BUILDER_DONE_UNPROVEN)),
        ("unrenewed", None, DONE, NeedRefused(BUILDER_DONE_UNPROVEN)),
        ("renewed", record("broken", "sha256:slice-2"), DONE, NeedRefused(BUILDER_DONE_UNPROVEN)),
        ("renewed", record("stale", "sha256:slice-2"), DONE, NeedRefused(BUILDER_DONE_UNPROVEN)),
        ("renewed", None, DONE, NeedRefused(BUILDER_DONE_UNPROVEN)),
        ("renewed", record("proven", "sha256:slice-2"), FAILED, NeedRefused("blocked")),
        ("unrenewed", record("proven", "sha256:slice-2"), FAILED, NeedRefused("blocked")),
        ("unrenewed", record("proven", "sha256:slice-1"), FAILED, NeedRefused("blocked")),
    ],
    ids=[
        "noted-then-same",
        "new-slice",
        "reproven",
        "same",
        "broken",
        "no-record",
        "noted-then-broken",
        "noted-then-stale",
        "noted-then-no-record",
        "failed-noted",
        "failed-new-slice",
        "failed-same",
    ],
)
def test_a_held_need_ends_proven_only_by_its_builder_done_with_the_habitat_proven_anew(
    renewal: Renewal, seen: HabitatRecord | None, ended: BuilderEnding, ending: NeedEnding
) -> None:
    assert choose_builder_ending(WAIT, renewal, seen, ended) == ending


def test_a_broken_habitat_tells_its_failure_to_a_paused_wait() -> None:
    assert find_failure(WAIT, record("broken", None, "no protoc")) == "no protoc"
    assert find_failure(WAIT, record("broken", None)) == "The habitat's build failed."


def test_a_habitat_that_isnt_broken_or_a_wait_not_paused_tells_no_failure() -> None:
    assert find_failure(WAIT, record("proven", "sha256:slice-1")) is None
    assert find_failure(replace(WAIT, state="rerunning"), record("broken", None, "x")) is None


def test_a_needs_wording() -> None:
    need = HabitatNeed(NEEDS, "It compiles.")
    assert word_habitat_pause(NEEDS) == (
        "Run paused: waiting for the habitat to gain protoc and postgres"
    )
    assert word_waiting_reason(need) == (word_habitat_pause(NEEDS), "It compiles.")
    assert word_builder_need("3", need) == (
        "Task 3 needs the habitat to gain protoc and postgres. Its reason: It compiles.\n\n"
        "Add what it needs to the habitat Dockerfile, and propose it with propose_habitat."
    )
    assert word_builder_need("3", HabitatNeed(("ffmpeg",), "")).startswith(
        "Task 3 needs the habitat to gain ffmpeg.\n\n"
    )
    assert word_builder_need("3", HabitatNeed(("x",), "", "Dockerfile: deleted")) == (
        "Task 3's habitat recipe was proven over an earlier base, whose recipe has changed since,"
        " so it can't land. Rebase it onto the base's new recipe and propose it with"
        " propose_habitat. The recipe proven:\n\nDockerfile: deleted"
    )
    assert word_asked_again("3", NEEDS) == (
        "Task 3 asked for the habitat again: protoc and postgres. Cancel it, or rebuild the"
        " habitat to let it try again."
    )
    assert word_broken_wait("boom").endswith("stays paused:\nboom")
    assert word_rerun_prompt("Do it.", NEEDS) == (
        "Your earlier attempt left these changes; the habitat now has protoc and postgres."
        "\n\nDo it."
    )
    assert "remove the task that asked" in word_waiting_refusal(NEEDS)


@pytest.mark.parametrize(
    ("wait", "task_id", "resumed"),
    [
        (WAIT, "3", replace(WAIT, state="rerunning")),
        (WAIT, "4", None),
        (replace(WAIT, state="rerunning"), "3", None),
    ],
    ids=["its task's recipe", "another task's recipe", "already rerunning"],
)
def test_a_recipe_proven_for_the_waiting_task_reruns_it(
    wait: HabitatWait, task_id: str, resumed: HabitatWait | None
) -> None:
    assert resume_for_recipe(wait, task_id) == resumed


def test_a_held_needs_endings_wording() -> None:
    assert word_need_proven(NEEDS, ("Dockerfile", ".orbit/config.toml")) == (
        "Orbit proved a habitat with protoc and postgres for your work and wrote its recipe into"
        " your checkout: Dockerfile and .orbit/config.toml. Your next run_command runs on it, and"
        " its recipe lands with your change; leave the recipe's files as they are."
    )
    assert word_need_proven(NEEDS, ()) == (
        "Orbit proved a habitat with protoc and postgres for your work. Your next run_command"
        " runs on it."
    )
    assert word_need_refused("No apk has it.") == (
        "The forge smith couldn't add what you need: No apk has it.\n\nThe habitat stays as it"
        " was: do without it, or give up with the reason."
    )
    assert word_recipe_unwritten("disk full").endswith("stay on the image they had: disk full")
    assert word_recipe_unset(NEEDS, ("Dockerfile",), "no network") == (
        f"{word_need_proven(NEEDS, ('Dockerfile',))} But setting your checkout up again on it"
        " failed, so what the setup installs may be missing: no network"
    )


@pytest.mark.parametrize(
    ("state", "ended"),
    [
        (TaskState(id="2", task=TaskSpec(prompt="p"), status="completed"), BuilderDone()),
        (None, BuilderFailed("The forge smith's task was removed.")),
        (
            TaskState(id="2", task=TaskSpec(prompt="p"), status="gave_up", reason="Gave up: x"),
            BuilderFailed("Gave up: x"),
        ),
        (
            TaskState(id="2", task=TaskSpec(prompt="p"), status="cancelled"),
            BuilderFailed("The forge smith's task ended cancelled without proving a habitat."),
        ),
    ],
    ids=["completed", "removed", "gave up", "cancelled"],
)
def test_a_forge_smiths_task_ends_done_only_once_completed(
    state: TaskState | None, ended: BuilderEnding
) -> None:
    assert read_builder_ending(state) == ended


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        (None, "The forge smith's task was removed."),
        (
            TaskState(
                id="2",
                task=TaskSpec(prompt="p"),
                status="gave_up",
                reason="Gave up: blocked",
                reason_detail="blocked\nfor good",
            ),
            "blocked\nfor good",
        ),
        (
            TaskState(id="2", task=TaskSpec(prompt="p"), status="error", reason="Error: x"),
            "Error: x",
        ),
        (
            TaskState(id="2", task=TaskSpec(prompt="p"), status="completed"),
            "The forge smith's task ended completed without proving a habitat.",
        ),
    ],
    ids=["removed", "its detail", "its reason", "nothing said"],
)
def test_a_forge_smith_ending_without_a_habitat_says_why(
    state: TaskState | None, reason: str
) -> None:
    assert word_builder_ending(state) == reason


@pytest.mark.parametrize(
    ("role", "asking", "start"),
    [
        (HABITAT_BUILDER, "asking", "at_once"),
        (HABITAT_BUILDER, "not_asking", "in_line"),
        (CODER, "asking", "in_line"),
    ],
)
def test_only_the_forge_smith_a_coder_waits_for_starts_at_once(
    role: str, asking: CoderAsking, start: MemoryStart
) -> None:
    assert choose_turn_start(role, asking) == start


@pytest.mark.parametrize(
    ("asks", "rebase", "ask"),
    [
        (1, None, "ask_builder"),
        (2, None, "notify_again"),
        (2, "FROM base", "ask_builder"),
        (1, "FROM base", "ask_builder"),
    ],
)
def test_a_need_asks_the_forge_smith_first_or_for_a_rebase_and_else_notifies_again(
    asks: int, rebase: str | None, ask: NeedAsk
) -> None:
    need = HabitatNeed(NEEDS, "It compiles.", rebase)
    assert choose_need_ask(replace(WAIT, asks=asks), need) == ask


PROVEN = record("proven", "sha256:slice-1")

BUILDER = Role(instructions="Build it.")


@pytest.mark.parametrize(
    ("stored", "asking", "kept"),
    [
        (PROVEN, "asking", None),
        (PROVEN, "not_asking", break_habitat(PROVEN, "boom")),
        (None, "asking", None),
        (None, "not_asking", None),
    ],
    ids=["asking leaves it", "not asking breaks it", "no record", "no record, not asking"],
)
def test_a_last_failure_breaks_the_habitat_unless_a_coder_waits_for_the_forge_smith(
    stored: HabitatRecord | None, asking: CoderAsking, kept: HabitatRecord | None
) -> None:
    assert choose_last_failure(stored, "boom", asking) == kept


def builder_task(status: TaskStatus) -> TaskState:
    return TaskState(id="7", task=TaskSpec(prompt="p", role=HABITAT_BUILDER), status=status)


@pytest.mark.parametrize(
    ("found", "role", "ask"),
    [
        (builder_task("pending"), BUILDER, JoinBuilderTask(builder_task("pending"))),
        (builder_task("pending"), None, JoinBuilderTask(builder_task("pending"))),
        (builder_task("running"), BUILDER, QueueBuilderTask(BUILDER)),
        (builder_task("verifying"), BUILDER, QueueBuilderTask(BUILDER)),
        (None, BUILDER, QueueBuilderTask(BUILDER)),
        (builder_task("running"), None, AskNoBuilder()),
        (None, None, AskNoBuilder()),
    ],
    ids=[
        "joins a task still to start",
        "joins it with the role disabled",
        "queues past a running task",
        "queues past a verifying task",
        "queues when there's no task",
        "asks none past a running task with the role disabled",
        "asks none with no task and the role disabled",
    ],
)
def test_a_held_need_joins_a_forge_smith_task_still_to_start_else_queues_one_if_enabled(
    found: TaskState | None, role: Role | None, ask: BuilderAsk
) -> None:
    assert choose_builder_ask(found, role) == ask
