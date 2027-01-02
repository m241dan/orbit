from collections.abc import Callable
from dataclasses import replace
from typing import Any, get_args

import pytest

from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.triggers import (
    FindingRound,
    Publishing,
    ReviewRound,
    TriggerEngine,
    TriggerHooks,
    note_triggers,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import (
    ConfiguredChecks,
    Setup,
    TestPathEntry,
    describe_configured_checks,
)
from orbit.agent.domain.file_patches import FilePatch
from orbit.agent.domain.machine import Bytes, Machine
from orbit.agent.domain.reviews import (
    DIFF_HELD,
    BatchReview,
    ReviewJob,
    ReviewTemplate,
    SuperReview,
    commit_review,
    review_values,
    set_review,
    word_unshown_diff,
)
from orbit.agent.domain.roles import Role
from orbit.agent.domain.skills import SkillMapping
from orbit.agent.domain.template_variables import TEST_CHANGES
from orbit.agent.domain.triggers import (
    SetOutcome,
    Trigger,
    TriggerEvent,
    reads_paths,
    render_template,
)
from orbit.agent.domain.verification import CheckSet, VerificationStep
from orbit.execution import ignore_change
from orbit.protocol import (
    BUGS_REVIEWER,
    CODER,
    DRIFT_REVIEWER,
    FIT_REVIEWER,
    LENS_REVIEWERS,
    PROVER,
    REVIEWER,
    SCALING_REVIEWER,
    SECURITY_REVIEWER,
    STYLE_REVIEWER,
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    TESTS_REVIEWER,
    ErrorOccurred,
    Event,
    Notice,
    TaskListChanged,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from orbit.tracing.names import AttributeKey
from tests.agent_fakes import ROLES, SHIPPED_TRIGGERS, TRIGGERS, FakeTree, desk_for
from tests.telemetry_helpers import Traced

COMMIT = "c1abcdef99"


class Engine:
    def __init__(
        self,
        triggers: dict[str, Trigger],
        tree: FakeTree | None = None,
        roles: dict[str, Role] | None = None,
        **agent_options: Any,
    ) -> None:
        self.events: list[Event] = []
        self.kicked: list[str] = []
        self.checks_run: list[str] = []
        self.landed: list[tuple[str, int]] = []
        self.ready = 0
        self.tree = tree or FakeTree()
        desk = desk_for(
            self.publish,
            tree=self.tree,
            triggers=triggers,
            roles=roles or ROLES,
            **agent_options,
        )
        self.desk = desk
        self.tasks = Tasks(TaskBoard(), self.publish)
        self.board = self.tasks.board
        hooks = TriggerHooks(self.kicked.append, self.run_checks, lambda: self.ready, self.hear)
        self.engine = TriggerEngine(desk, self.tasks, hooks)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    def run_checks(self, checks: str, trigger: str) -> None:
        self.checks_run.append(checks)

    async def hear(self, state: TaskState) -> None:
        self.landed.append((state.id, len(self.board.tasks)))

    def shown(self) -> list[tuple[str, str, str, str]]:
        return [(t.task.role, t.origin, t.status, t.task.prompt) for t in self.board.tasks]

    def errors(self) -> list[ErrorOccurred]:
        return [event for event in self.events if isinstance(event, ErrorOccurred)]

    def notices(self) -> list[str]:
        return [event.message for event in self.events if isinstance(event, Notice)]


def look(**fields: object) -> Trigger:
    return Trigger.model_validate(
        {
            "on": "task_landed",
            "role": REVIEWER,
            "prompt": "Look at {commit}",
            "when": {"role": CODER},
            **fields,
        }
    )


def ended(
    task_id: str = "1",
    role: str = CODER,
    origin: str = "manual",
    status: TaskStatus = "completed",
    skills: tuple[str, ...] = (),
) -> TaskState:
    task = TaskSpec(prompt=f"Task {task_id}", role=role, skills=skills)
    return TaskState(id=task_id, task=task, status=status, origin=origin)


async def _no_values() -> dict[str, str]:
    return {}


def disabled(*names: str) -> dict[str, Role]:
    return {**ROLES, **{name: ROLES[name].model_copy(update={"enabled": False}) for name in names}}


async def test_a_landing_is_heard_before_the_triggers_it_raises_queue_anything() -> None:
    engine = Engine({"look": look()})
    await engine.engine.landed(ended(), COMMIT)
    assert engine.landed == [(ended().id, 0)]
    assert len(engine.board.tasks) == 1


async def test_a_landing_queues_the_task_of_a_trigger_listening_from_its_template() -> None:
    engine = Engine({"look": look()})
    queued = await engine.engine.landed(ended(), COMMIT)
    assert engine.shown() == [(REVIEWER, "look", "pending", "Look at c1abcde")]
    assert queued == (engine.board.tasks[0].id,)
    assert isinstance(engine.events[-1], TaskListChanged)
    runs_left_to_what_raised_the_event = engine.kicked
    assert runs_left_to_what_raised_the_event == []


async def test_a_triggers_task_has_its_roles_settings_and_no_skills_of_its_own() -> None:
    engine = Engine({"look": look()})
    await engine.engine.landed(ended(skills=("python",)), COMMIT)
    [state] = engine.board.tasks
    assert state.task.settings == ROLES[REVIEWER].settings
    assert state.task.skills == ()


async def test_a_landing_no_trigger_takes_queues_nothing_and_shows_no_diff() -> None:
    engine = Engine({"look": look()})
    engine.tree.failures["show"] = TreeFailed("would be shown")
    assert await engine.engine.landed(ended(role=REVIEWER), COMMIT) == ()
    assert engine.board.tasks == ()
    assert engine.events == []


async def test_two_triggers_on_a_landing_each_fire_in_their_order() -> None:
    first = look(prompt="First at {commit}")
    engine = Engine({"second": look(prompt="Second {trigger}"), "first": first})
    await engine.engine.landed(ended(), COMMIT)
    assert [(origin, prompt) for _, origin, _, prompt in engine.shown()] == [
        ("second", "Second second"),
        ("first", "First at c1abcde"),
    ]


async def test_a_landing_gives_its_commit_task_skills_and_its_reviews_values() -> None:
    template = (
        "{title}\n\n{task}: {task_skills}\n\n{cap}\n\n{queued}\n\n{missing}{landed_since}\n\n{diff}"
    )
    engine = Engine({"look": look(prompt=template)})
    engine.board.add(TaskSpec(prompt="Add docs\n\nMore."))
    await engine.engine.landed(ended("3", skills=("python", "layers")), COMMIT)
    assert engine.board.tasks[-1].task.prompt == (
        "Review commit c1abcde\n\n3: python, layers\n\n5\n\n"
        "Tasks already queued (don't suggest these):\n- Add docs\n\n"
        f"diff of {COMMIT}"
    )


async def test_a_diff_git_cannot_show_at_landing_is_quoted_as_unshown_and_the_task_queued() -> None:
    engine = Engine({"look": look(prompt="Look at {commit}\n\n{diff}")})
    engine.tree.failures["show"] = TreeFailed("git show failed: bad object")
    [task_id] = await engine.engine.landed(ended(), COMMIT)
    unshown = word_unshown_diff("git show failed: bad object")
    assert engine.board.get(task_id).task.prompt == f"Look at c1abcde\n\n{unshown}"
    assert engine.errors() == []


def fixes(role: str) -> Trigger:
    return look(role=role, guards=["review-rounds"], prompt="Fix {commit}\n\n{diff}")


async def test_another_roles_task_booked_into_a_review_keeps_the_diff_in_its_prompt() -> None:
    booked: dict[str, ReviewTemplate] = {}
    engine = Engine({"fix": fixes(CODER)})
    review = ReviewRound(commit_review("1", COMMIT), booked.__setitem__)
    [task_id] = await engine.engine.landed(ended(), COMMIT, review)
    state = engine.board.get(task_id)
    assert (state.task.role, state.queued_as) == (CODER, "review")
    assert state.task.prompt == f"Fix c1abcde\n\ndiff of {COMMIT}"
    assert DIFF_HELD not in state.task.prompt
    assert "diff" not in booked[task_id].values


async def test_a_review_roles_task_booked_into_a_review_holds_its_diff_unread() -> None:
    booked: dict[str, ReviewTemplate] = {}
    engine = Engine({"fix": fixes(REVIEWER)})
    review = ReviewRound(commit_review("1", COMMIT), booked.__setitem__)
    [task_id] = await engine.engine.landed(ended(), COMMIT, review)
    assert engine.board.get(task_id).task.prompt == f"Fix c1abcde\n\n{DIFF_HELD}"
    assert "diff" not in booked[task_id].values
    diffs_left_for_the_review_lane_to_read = engine.tree.asked_shown
    assert diffs_left_for_the_review_lane_to_read == []


async def test_a_coder_and_a_reviewer_booked_by_one_trigger_keep_and_hold_the_diff() -> None:
    booked: dict[str, ReviewTemplate] = {}
    engine = Engine(
        {"fix": look(role=[CODER, REVIEWER], guards=["review-rounds"], prompt="{diff}")}
    )
    review = ReviewRound(commit_review("1", COMMIT), booked.__setitem__)
    await engine.engine.landed(ended(), COMMIT, review)
    assert [(role, prompt) for role, _, _, prompt in engine.shown()] == [
        (CODER, f"diff of {COMMIT}"),
        (REVIEWER, DIFF_HELD),
    ]
    assert engine.tree.asked_shown == [(COMMIT,)]


async def test_a_landing_whose_templates_quote_no_diff_asks_git_for_none() -> None:
    engine = Engine({"look": look()})
    await engine.engine.landed(ended(), COMMIT)
    assert engine.tree.asked_shown == []


async def test_a_landing_asks_git_for_the_diff_once_however_many_tasks_quote_it() -> None:
    engine = Engine({"look": look(prompt="{diff}"), "fix": fixes(CODER)})
    review = ReviewRound(commit_review("1", COMMIT), ignore_change)
    await engine.engine.landed(ended(), COMMIT, review)
    assert len(engine.board.tasks) == 2
    assert engine.tree.asked_shown == [(COMMIT,)]


async def test_a_draft_trigger_adds_its_task_as_a_draft_from_it() -> None:
    engine = Engine({"look": look(draft=True)})
    await engine.engine.landed(ended(), COMMIT)
    [state] = engine.board.tasks
    assert (state.status, state.origin, state.proposed_by) == ("draft", "look", None)
    queued_as_no_review_though_a_reviewers = state.queued_as
    assert queued_as_no_review_though_a_reviewers == "task"


def looks(**fields: object) -> Trigger:
    return look(role=list(SUPER_LENS_REVIEWERS), **fields)


async def test_a_trigger_listing_roles_queues_one_task_per_role_from_one_rendering() -> None:
    engine = Engine({"look": looks()})
    queued = await engine.engine.landed(ended(), COMMIT)
    assert engine.shown() == [
        (role, "look", "pending", "Look at c1abcde") for role in SUPER_LENS_REVIEWERS
    ]
    assert queued == tuple(state.id for state in engine.board.tasks)


async def test_a_trigger_listing_roles_queues_none_for_a_disabled_one() -> None:
    engine = Engine({"look": looks()}, roles=disabled(DRIFT_REVIEWER))
    await engine.engine.landed(ended(), COMMIT)
    assert [role for role, _, _, _ in engine.shown()] == [STYLE_REVIEWER, SCALING_REVIEWER]


async def test_a_trigger_listing_only_disabled_roles_queues_nothing() -> None:
    engine = Engine({"look": looks()}, roles=disabled(*SUPER_LENS_REVIEWERS))
    assert await engine.engine.landed(ended(), COMMIT) == ()


async def test_not_queued_holds_a_list_back_while_a_task_of_any_of_its_roles_waits() -> None:
    engine = Engine({"look": looks(guards=["not-queued"])})
    waiting = engine.board.add(TaskSpec(prompt="Look again.", role=SCALING_REVIEWER))
    assert await engine.engine.landed(ended(), COMMIT) == ()
    engine.board.remove(waiting)
    assert len(await engine.engine.landed(ended(), COMMIT)) == 3


async def test_dedupe_holds_a_list_back_by_the_tasks_waiting_before_it_fired() -> None:
    engine = Engine({"look": looks(prompt="Look at the code", guards=["dedupe"])})
    assert len(await engine.engine.landed(ended("1"), COMMIT)) == 3
    assert await engine.engine.landed(ended("2"), "c2") == ()


async def test_a_list_queuing_several_roles_is_guarded_by_the_board_before_the_firing() -> None:
    engine = Engine({"look": looks(prompt="Look at the code", guards=["not-queued", "dedupe"])})
    engine.board.add(TaskSpec(prompt="Make it faster."))
    review = ReviewRound(commit_review("1", COMMIT), ignore_change)
    queued = await engine.engine.landed(ended(skills=("python",)), COMMIT, review)
    assert [engine.board.get(task_id).task.role for task_id in queued] == list(SUPER_LENS_REVIEWERS)


async def test_a_later_trigger_of_a_firing_is_guarded_by_the_tasks_an_earlier_one_queued() -> None:
    engine = Engine({"look": look(), "again": look(prompt="Again", guards=["not-queued"])})
    assert len(await engine.engine.landed(ended(), COMMIT)) == 1
    assert [origin for _, origin, _, _ in engine.shown()] == ["look"]


async def test_a_list_reviewing_a_batch_queues_only_the_roles_that_raised_its_findings() -> None:
    booked: dict[str, ReviewTemplate] = {}
    guards = ["review-rounds", "raised-finding"]
    engine = Engine({"look": looks(when={}, guards=guards)})
    raised = frozenset({DRIFT_REVIEWER, CODER})
    queued = await engine.engine.reviewed(
        ReviewRound(BATCH, booked.__setitem__, raised), "published"
    )
    assert [role for role, _, _, _ in engine.shown()] == [DRIFT_REVIEWER]
    assert list(booked) == list(queued)


async def test_a_list_guarded_by_raised_finding_queues_every_role_on_a_landing() -> None:
    guards = ["review-rounds", "raised-finding"]
    engine = Engine({"look": looks(guards=guards)})
    review = ReviewRound(commit_review("1", COMMIT), ignore_change)
    assert len(await engine.engine.landed(ended(), COMMIT, review)) == 3


async def test_review_rounds_holds_its_trigger_back_without_a_review_due() -> None:
    engine = Engine({"review": TRIGGERS["review"], "look": look()})
    await engine.engine.landed(ended(), COMMIT)
    assert [origin for _, origin, _, _ in engine.shown()] == ["look"]


async def test_review_rounds_reviews_the_review_due_and_books_its_task() -> None:
    booked: dict[str, ReviewTemplate] = {}
    engine = Engine({"review": TRIGGERS["review"]})
    engine.board.add(TaskSpec(prompt="Make it faster.", skills=("python",)))
    job = commit_review("1", COMMIT)
    [task_id] = await engine.engine.landed(ended(), COMMIT, ReviewRound(job, booked.__setitem__))
    review = engine.board.get(task_id)
    assert (review.task.role, review.origin, review.queued_as) == (REVIEWER, "review", "review")
    assert review.task.prompt == (
        "Review commit c1abcde\n\nYou may make at most 5 suggestions.\n\n"
        f"Tasks already queued (don't suggest these):\n- Make it faster.\n\n{DIFF_HELD}"
    )
    skills_of_the_task_it_reviews = review.task.skills
    assert skills_of_the_task_it_reviews == ("python",)
    assert list(booked) == [task_id]
    assert "diff" not in booked[task_id].values


async def test_each_lens_task_booked_into_a_commits_review_names_the_task_that_landed_it() -> None:
    engine = Engine({"look": looks(guards=["review-rounds"])})
    review = ReviewRound(commit_review("7", "8e41c2a"), ignore_change)
    queued = await engine.engine.landed(ended("7"), "8e41c2a", review)
    assert len(queued) == len(SUPER_LENS_REVIEWERS)
    assert {engine.board.get(task_id).reviewed for task_id in queued} == {("7",)}
    assert isinstance(engine.events[-1], TaskListChanged)
    assert engine.events[-1].changed[0].reviewed == ("7",)


async def test_a_trigger_without_review_rounds_books_no_task_into_the_review_due() -> None:
    booked: dict[str, ReviewTemplate] = {}
    engine = Engine({"look": look()})
    review = ReviewRound(commit_review("7", COMMIT), booked.__setitem__)
    [task_id] = await engine.engine.landed(ended("7"), COMMIT, review)
    queued = engine.board.get(task_id)
    assert (queued.queued_as, queued.reviewed, booked) == ("task", (), {})


async def test_a_review_due_is_booked_with_the_template_and_values_its_prompt_renders_from() -> (
    None
):
    booked: dict[str, ReviewTemplate] = {}
    trigger = look(prompt="{trigger} at {commit}\n\n{landed_since}", guards=["review-rounds"])
    engine = Engine({"look": trigger})
    review = ReviewRound(commit_review("1", COMMIT), booked.__setitem__)
    [task_id] = await engine.engine.landed(ended(), COMMIT, review)
    kept = booked[task_id]
    assert kept.template == "{trigger} at {commit}\n\n{landed_since}"
    assert (kept.values["trigger"], kept.values["commit"]) == ("look", "c1abcde")
    assert render_template(kept.template, kept.values) == engine.board.get(task_id).task.prompt


def tidy() -> Trigger:
    return Trigger(on="task_finished", role=CODER, prompt="Tidy up after {trigger}")


async def test_a_task_finishing_queues_the_task_of_a_trigger_listening() -> None:
    engine = Engine({"tidy": tidy()})
    await engine.engine.finished(ended(status="gave_up"))
    assert engine.shown() == [(CODER, "tidy", "pending", "Tidy up after tidy")]


async def test_a_trigger_never_fires_on_the_end_of_a_task_it_queued() -> None:
    engine = Engine({"tidy": tidy()})
    assert await engine.engine.finished(ended(origin="tidy")) == ()
    assert engine.board.tasks == ()


SECURITY_PATHS = ("src/**/external/**", "pyproject.toml")


def security(**fields: object) -> Trigger:
    return look(role=SECURITY_REVIEWER, paths=SECURITY_PATHS, **fields)


@pytest.mark.parametrize(
    ("changed", "fired"),
    [
        (["src/orbit/agent/external/git.py"], True),
        (["README.md", "pyproject.toml"], True),
        (["README.md"], False),
    ],
)
async def test_a_trigger_with_paths_fires_only_for_a_commit_changing_one(
    changed: list[str], fired: bool
) -> None:
    engine = Engine({"security-review": security()})
    engine.tree.changed[f"{COMMIT}^"] = changed
    queued = await engine.engine.landed(ended(), COMMIT)
    assert bool(queued) is fired
    assert engine.tree.asked_changed == [(f"{COMMIT}^", COMMIT)]


async def test_a_trigger_with_paths_leaves_the_others_on_the_landing_firing() -> None:
    engine = Engine({"look": look(), "security-review": security()})
    engine.tree.changed[f"{COMMIT}^"] = ["README.md"]
    await engine.engine.landed(ended(), COMMIT)
    assert [origin for _, origin, _, _ in engine.shown()] == ["look"]


async def test_a_batchs_review_fires_a_trigger_with_paths_one_of_its_commits_matches() -> None:
    engine = Engine({"security-review": security(guards=("review-rounds",), when={})})
    engine.tree.changed |= {"c2^": ["README.md"], "c3^": ["pyproject.toml"]}
    queued = await engine.engine.reviewed(ReviewRound(BATCH, ignore_change), "published")
    assert [engine.board.get(task_id).origin for task_id in queued] == ["security-review"]
    assert engine.tree.asked_changed == [("c2^", "c2"), ("c3^", "c3")]


async def test_no_changed_paths_are_asked_for_while_no_trigger_listening_has_paths() -> None:
    engine = Engine({"look": look(), "security-review": security(when={"role": REVIEWER})})
    await engine.engine.landed(ended(), COMMIT)
    await engine.engine.reviewed(ReviewRound(BATCH, ignore_change), "published")
    assert engine.tree.asked_changed == []


async def test_changed_paths_git_cannot_list_fire_the_trigger_and_go_on_its_span() -> None:
    traced = Traced()
    engine = Engine({"look": look(), "security-review": security()})
    engine.tree.failures["changed_files"] = TreeFailed("git diff failed: bad revision")
    with traced.telemetry.span("landing"):
        queued = await engine.engine.landed(ended(), COMMIT)
    assert [engine.board.get(task_id).origin for task_id in queued] == ["look", "security-review"]
    [span] = traced.spans("landing")
    assert [(event.name, dict(event.attributes or {})) for event in span.events] == [
        (
            "orbit.trigger.paths_failed",
            {
                AttributeKey.TRIGGER: "security-review",
                AttributeKey.ERROR_MESSAGE: "git diff failed: bad revision",
            },
        )
    ]


def lens(role: str = BUGS_REVIEWER, **fields: object) -> Trigger:
    return look(**({"role": role, "guards": ("code-changed",)} | fields))


NO_CODE = 'Skipped the bugs reviews of "Task 1": it changed no code.'


async def test_a_landing_changing_no_code_holds_back_a_guarded_trigger_with_a_note() -> None:
    engine = Engine({"bugs-review": lens()})
    engine.tree.changed[f"{COMMIT}^"] = ["docs/x.md"]
    assert await engine.engine.landed(ended(), COMMIT) == ()
    assert engine.board.tasks == ()
    assert engine.notices() == [NO_CODE]


async def test_the_note_names_only_the_enabled_lenses_of_a_guarded_trigger() -> None:
    lenses = look(role=[BUGS_REVIEWER, TESTS_REVIEWER], guards=("code-changed",))
    engine = Engine({"lenses": lenses}, roles=disabled(TESTS_REVIEWER))
    engine.tree.changed[f"{COMMIT}^"] = ["docs/x.md"]
    assert await engine.engine.landed(ended(), COMMIT) == ()
    assert engine.notices() == [NO_CODE]


@pytest.mark.parametrize("changed", [["src/x.py"], ["uv.lock"], ["src/x.md"]])
async def test_a_landing_changing_code_fires_a_guarded_trigger_without_a_note(
    changed: list[str],
) -> None:
    engine = Engine(
        {"bugs-review": lens()}, skill_mappings=(SkillMapping(paths=("src",), use=("python",)),)
    )
    engine.tree.changed[f"{COMMIT}^"] = changed
    assert len(await engine.engine.landed(ended(), COMMIT)) == 1
    assert engine.notices() == []


def three_tasks(engine: Engine) -> ReviewJob:
    reviewed = tuple(
        engine.board.add(TaskSpec(prompt=prompt))
        for prompt in ("Fix the parser\n\nIt breaks.", "Two", "Three")
    )
    commits = ("c2", "c3", "c4")
    engine.tree.changed |= {f"{commit}^": ["docs/plan.md"] for commit in commits}
    return ReviewJob(commits=commits, round=1, kind=BatchReview("batch-1", reviewed=reviewed))


async def test_a_batchs_review_changing_no_code_notes_its_first_task_and_how_many_more() -> None:
    engine = Engine({"bugs-review": lens(guards=("review-rounds", "code-changed"), when={})})
    job = three_tasks(engine)
    assert await engine.engine.reviewed(ReviewRound(job, ignore_change), "published") == ()
    assert engine.notices() == [
        'Skipped the bugs reviews of "Fix the parser" and 2 more: it changed no code.'
    ]


async def test_a_batchs_review_changing_no_code_notes_only_the_lenses_that_raised() -> None:
    guards = ("review-rounds", "raised-finding", "code-changed")
    lenses = look(role=[BUGS_REVIEWER, TESTS_REVIEWER], guards=guards, when={})
    engine = Engine({"lenses": lenses})
    raised = frozenset({BUGS_REVIEWER})
    assert (
        await engine.engine.reviewed(
            ReviewRound(three_tasks(engine), ignore_change, raised), "published"
        )
        == ()
    )
    assert engine.notices() == [
        'Skipped the bugs reviews of "Fix the parser" and 2 more: it changed no code.'
    ]


async def test_a_batchs_review_raised_quietly_notes_nothing_it_holds_back() -> None:
    engine = Engine({"bugs-review": lens(guards=("review-rounds", "code-changed"), when={})})
    await engine.engine.reviewed(ReviewRound(three_tasks(engine), ignore_change), "quiet")
    assert len(engine.board.tasks) == 3
    assert engine.events == []


async def shipped_landing(changed: list[str], triggers: dict[str, Trigger]) -> Engine:
    engine = Engine(triggers)
    engine.tree.changed[f"{COMMIT}^"] = changed
    await engine.engine.landed(
        ended(), COMMIT, ReviewRound(commit_review("1", COMMIT), ignore_change)
    )
    return engine


async def test_the_shipped_triggers_review_a_docs_only_landing_with_the_fit_lens_alone() -> None:
    engine = await shipped_landing(["docs/x.md"], SHIPPED_TRIGGERS)
    assert [role for role, _, _, _ in engine.shown()] == [FIT_REVIEWER]
    assert engine.notices() == [
        'Skipped the bugs, tests, logic, security and performance reviews of "Task 1":'
        " it changed no code."
    ]


async def test_the_shipped_triggers_review_a_landing_changing_code_with_every_lens() -> None:
    engine = await shipped_landing(["src/x.py"], SHIPPED_TRIGGERS)
    assert [role for role, _, _, _ in engine.shown()] == list(LENS_REVIEWERS)
    assert engine.notices() == []


BATCH = ReviewJob(commits=("c2", "c3"), round=1, kind=BatchReview("batch-1", reviewed=("2", "3")))


async def test_a_batchs_review_task_names_the_tasks_that_landed_its_commits_in_order() -> None:
    engine = Engine({"review": TRIGGERS["review"]})
    [task_id] = await engine.engine.reviewed(ReviewRound(BATCH, ignore_change), "published")
    assert engine.board.get(task_id).reviewed == ("2", "3")


def merge_engine() -> Engine:
    return Engine({"merge": Trigger(on="reviews_finished", role=REVIEWER, prompt="Merge")})


MERGE_EVENT = TriggerEvent("reviews_finished", {"findings": "some", "review": "batch"})


@pytest.mark.parametrize("publishing", get_args(Publishing))
async def test_a_merge_pass_names_the_tasks_its_review_reviewed(publishing: Publishing) -> None:
    engine = merge_engine()
    await engine.engine.fan_in(
        MERGE_EVENT, _no_values, ReviewRound(BATCH, ignore_change), publishing
    )
    [merge] = engine.board.tasks
    assert (merge.queued_as, merge.reviewed) == ("review", ("2", "3"))


async def test_a_published_merge_pass_returns_its_task_and_publishes_the_board() -> None:
    engine = merge_engine()
    review = ReviewRound(BATCH, ignore_change)
    [task_id] = await engine.engine.fan_in(MERGE_EVENT, _no_values, review, "published")
    assert engine.board.get(task_id).origin == "merge"
    assert isinstance(engine.events[-1], TaskListChanged)


async def test_a_quiet_merge_pass_returns_nothing_and_publishes_nothing() -> None:
    engine = merge_engine()
    review = ReviewRound(BATCH, ignore_change)
    assert await engine.engine.fan_in(MERGE_EVENT, _no_values, review, "quiet") == ()
    assert len(engine.board.tasks) == 1
    assert engine.events == []


async def test_a_quiet_merge_pass_with_none_listening_adds_nothing() -> None:
    engine = Engine({})
    review = ReviewRound(BATCH, ignore_change)
    assert await engine.engine.fan_in(MERGE_EVENT, _no_values, review, "quiet") == ()
    assert engine.board.tasks == ()


VERDICT_ONLY = ReviewJob(
    commits=("c2", "c3"), round=2, kind=BatchReview("batch-2", ("2", "3"), scope="verdicts")
)


async def test_a_verdict_only_batchs_merge_pass_is_briefed_with_its_own_trigger_prompt() -> None:
    engine = merge_engine()
    review = ReviewRound(VERDICT_ONLY, ignore_change)
    [task_id] = await engine.engine.fan_in(MERGE_EVENT, _no_values, review, "published")
    assert engine.board.get(task_id).task.prompt == "Merge"


async def test_a_verdict_only_batchs_prover_is_briefed_with_its_own_trigger_prompt() -> None:
    engine = Engine({"prove": Trigger(on="findings_reported", role=PROVER, prompt="Prove {id}")})
    event = TriggerEvent("findings_reported", {"review": "batch"})
    finding = FindingRound({"id": "F1"}, ReviewRound(VERDICT_ONLY, ignore_change))
    [task_id] = await engine.engine.fan_out(event, [finding], "published")
    assert engine.board.get(task_id).task.prompt == "Prove F1"


async def test_a_set_reports_review_task_reviews_no_task() -> None:
    report = Trigger(on="set_finished", role=TESTS_REVIEWER, prompt="Look into {set}")
    engine = Engine({"report": report})
    outcome = SetOutcome("mutation", COMMIT, ("Mutation tests", "1 test failed"))
    review = ReviewRound(set_review("mutation", COMMIT), ignore_change)
    [task_id] = await engine.engine.set_finished(outcome, review)
    state = engine.board.get(task_id)
    assert (state.queued_as, state.reviewed) == ("review", ())


async def test_a_batchs_review_fires_only_the_triggers_review_rounds_guards() -> None:
    booked: dict[str, ReviewTemplate] = {}
    triggers = {"review": TRIGGERS["review"], "look": look(when={})}
    engine = Engine(triggers)
    engine.board.add(TaskSpec(prompt="Add tests", skills=("python",)))
    [task_id] = await engine.engine.reviewed(ReviewRound(BATCH, booked.__setitem__), "published")
    review = engine.board.get(task_id)
    assert review.origin == "review"
    assert review.task.prompt == (
        "Review the 2 commits made for review batch-1\n\nYou may make at most 5 suggestions.\n\n"
        f"Tasks already queued (don't suggest these):\n- Add tests\n\n{DIFF_HELD}"
    )
    assert list(booked) == [task_id]
    assert isinstance(engine.events[-1], TaskListChanged)


async def test_a_batchs_review_with_the_review_trigger_disabled_queues_nothing() -> None:
    off = TRIGGERS["review"].model_copy(update={"enabled": False})
    engine = Engine({"review": off})
    assert await engine.engine.reviewed(ReviewRound(BATCH, ignore_change), "published") == ()
    assert engine.board.tasks == ()


async def test_a_batchs_review_queued_quietly_is_not_published() -> None:
    engine = Engine({"review": TRIGGERS["review"]})
    assert await engine.engine.reviewed(ReviewRound(BATCH, ignore_change), "quiet") == ()
    assert [role for role, _, _, _ in engine.shown()] == [REVIEWER]
    assert engine.events == []


async def test_a_batchs_review_queued_quietly_with_none_listening_adds_nothing() -> None:
    engine = Engine({})
    await engine.engine.reviewed(ReviewRound(BATCH, ignore_change), "quiet")
    assert engine.board.tasks == ()


SUPER = TRIGGERS[SUPER_REVIEW]
WHOLE = ReviewJob(commits=(COMMIT,), round=0, kind=SuperReview())


def super_every(every: int) -> dict[str, Trigger]:
    return {SUPER_REVIEW: SUPER.model_copy(update={"every": every})}


KNOWLEDGE = TRIGGERS["knowledge-review"]


async def test_no_tracked_files_are_asked_for_while_bundle_present_guards_none_due() -> None:
    engine = Engine(super_every(1))
    sifted = await engine.engine.sift_bundle([(SUPER_REVIEW, SUPER)], COMMIT)
    assert (sifted.fire, sifted.held) == ([(SUPER_REVIEW, SUPER)], [])


async def test_bundle_present_holds_back_the_trigger_it_guards_without_the_index() -> None:
    engine = Engine({})
    engine.tree.tracked[COMMIT] = ["README.md"]
    due = [(SUPER_REVIEW, SUPER), ("knowledge-review", KNOWLEDGE)]
    sifted = await engine.engine.sift_bundle(due, COMMIT)
    assert (sifted.fire, sifted.held) == (due[:1], due[1:])


async def test_tracked_files_git_cannot_list_fire_the_guarded_trigger_and_go_on_its_span() -> None:
    traced = Traced()
    engine = Engine({})
    engine.tree.failures["tracked_files"] = TreeFailed("git ls-tree failed: bad revision")
    due = [(SUPER_REVIEW, SUPER), ("knowledge-review", KNOWLEDGE)]
    with traced.telemetry.span("landing"):
        sifted = await engine.engine.sift_bundle(due, COMMIT)
    assert (sifted.fire, sifted.held) == (due, [])
    [span] = traced.spans("landing")
    assert [(event.name, dict(event.attributes or {})) for event in span.events] == [
        (
            "orbit.trigger.bundle_failed",
            {
                AttributeKey.TRIGGER: "knowledge-review",
                AttributeKey.ERROR_MESSAGE: "git ls-tree failed: bad revision",
            },
        )
    ]


def test_noting_triggers_notes_only_those_the_predicate_selects_on_the_span_current() -> None:
    traced = Traced()
    fired = [("look", look()), ("security-review", security()), ("again", security())]
    with traced.telemetry.span("landing"):
        note_triggers("orbit.trigger.noted", fired, reads_paths, TreeFailed("git failed"))
    [span] = traced.spans("landing")
    assert [(event.name, dict(event.attributes or {})) for event in span.events] == [
        (
            "orbit.trigger.noted",
            {AttributeKey.TRIGGER: name, AttributeKey.ERROR_MESSAGE: "git failed"},
        )
        for name in ("security-review", "again")
    ]


async def test_a_landing_counts_toward_the_commits_triggers_taking_it() -> None:
    engine = Engine(super_every(2))
    first = engine.engine.count(ended("1", origin="planner"), {})
    assert (first.counts, first.fires) == ({SUPER_REVIEW: 1}, [])
    second = engine.engine.count(ended("2"), first.counts)
    assert (second.counts, second.fires) == (
        {SUPER_REVIEW: 0},
        [(SUPER_REVIEW, SUPER.model_copy(update={"every": 2}))],
    )
    queued_before_fire_counted = engine.board.tasks
    assert queued_before_fire_counted == ()


async def test_a_due_super_review_waits_while_a_review_on_the_board_waits() -> None:
    engine = Engine(super_every(1))
    review = TaskSpec(prompt="Review commit c0", role=REVIEWER)
    engine.board.add_triggered(review, "review", "review")
    counted = engine.engine.count(ended(), {})
    assert (counted.counts, counted.fires) == ({SUPER_REVIEW: 1}, [])


async def test_a_landing_counts_toward_no_trigger_whose_roles_are_all_disabled() -> None:
    engine = Engine(super_every(1), roles=disabled(*SUPER_LENS_REVIEWERS))
    assert engine.engine.count(ended(), {}).counts == {}


async def test_a_landing_counts_toward_a_trigger_with_one_of_its_roles_enabled() -> None:
    engine = Engine(super_every(1), roles=disabled(STYLE_REVIEWER, DRIFT_REVIEWER))
    assert [name for name, _ in engine.engine.count(ended(), {}).fires] == [SUPER_REVIEW]


async def test_a_trigger_fired_by_hand_is_found_by_its_name() -> None:
    engine = Engine({SUPER_REVIEW: SUPER})
    assert engine.engine.by_hand(SUPER_REVIEW) == [(SUPER_REVIEW, SUPER)]
    assert engine.engine.by_hand("nightly") == []


async def test_a_disabled_trigger_or_one_whose_role_is_disabled_does_not_fire_by_hand() -> None:
    off = Engine({SUPER_REVIEW: SUPER.model_copy(update={"enabled": False})})
    assert off.engine.by_hand(SUPER_REVIEW) == []
    unrolled = Engine({SUPER_REVIEW: SUPER}, roles=disabled(*SUPER_LENS_REVIEWERS))
    assert unrolled.engine.by_hand(SUPER_REVIEW) == []
    partly = Engine({SUPER_REVIEW: SUPER}, roles=disabled(DRIFT_REVIEWER))
    assert partly.engine.by_hand(SUPER_REVIEW) == [(SUPER_REVIEW, SUPER)]


async def test_a_trigger_off_manual_fired_by_hand_queues_its_task_whatever_its_event() -> None:
    tidy = look(on="commits", every=20, when={}, prompt="Tidy up, {trigger}")
    engine = Engine({"tidy": tidy})
    queued = await engine.engine.fire_by_hand("tidy")
    assert engine.shown() == [(REVIEWER, "tidy", "pending", "Tidy up, tidy")]
    assert queued == tuple(state.id for state in engine.board.tasks)
    assert engine.board.tasks[0].queued_as == "task"


async def test_a_trigger_off_manual_fired_by_hand_is_held_back_by_its_guards() -> None:
    tidy = look(on="commits", when={}, prompt="Tidy up", guards=("not-queued",))
    engine = Engine({"tidy": tidy})
    await engine.engine.fire_by_hand("tidy")
    assert await engine.engine.fire_by_hand("tidy") == ()
    assert len(engine.board.tasks) == 1


async def test_a_trigger_that_does_not_fire_by_hand_queues_nothing_fired_by_hand() -> None:
    engine = Engine({"tidy": look(enabled=False)})
    assert await engine.engine.fire_by_hand("tidy") == ()
    assert await engine.engine.fire_by_hand("nope") == ()
    assert engine.events == []


async def test_counted_triggers_queue_their_tasks_reviewing_the_codebase_and_booked() -> None:
    booked: dict[str, ReviewTemplate] = {}
    engine = Engine({SUPER_REVIEW: SUPER})
    engine.board.add(TaskSpec(prompt="Make it faster.", skills=("python",)))
    values = review_values(WHOLE, 10, ["Make it faster."])
    fired = [(SUPER_REVIEW, SUPER)]
    queued = await engine.engine.fire_counted(fired, values, ReviewRound(WHOLE, booked.__setitem__))
    reviews = [engine.board.get(task_id) for task_id in queued]
    assert [(t.task.role, t.origin, t.queued_as) for t in reviews] == [
        (role, SUPER_REVIEW, "review") for role in SUPER_LENS_REVIEWERS
    ]
    assert {review.task.prompt for review in reviews} == {
        "Super review of the codebase at c1abcde\n\n"
        "Tasks already queued (don't suggest these):\n- Make it faster."
    }
    skills_of_no_particular_task = {review.task.skills for review in reviews}
    assert skills_of_no_particular_task == {()}
    assert list(booked) == list(queued)
    one_rendering, *booked_with_the_others = booked.values()
    assert booked_with_the_others == [one_rendering, one_rendering]
    assert isinstance(engine.events[-1], TaskListChanged)
    assert engine.kicked == []


@pytest.mark.parametrize("draft", [False, True])
async def test_a_counted_trigger_of_another_role_queues_its_task_as_a_review(draft: bool) -> None:
    booked: dict[str, ReviewTemplate] = {}
    audit = Trigger(on="commits", role=CODER, prompt="Audit at {commit}.", draft=draft)
    engine = Engine({"audit": audit})
    values = review_values(WHOLE, 10, [])
    review = ReviewRound(WHOLE, booked.__setitem__)
    [task_id] = await engine.engine.fire_counted([("audit", audit)], values, review)
    state = engine.board.get(task_id)
    assert (state.task.role, state.origin, state.queued_as) == (CODER, "audit", "review")
    assert state.status == ("draft" if draft else "pending")
    assert list(booked) == [task_id]


async def test_counted_triggers_are_not_held_back_again_as_they_are_queued() -> None:
    engine = Engine({SUPER_REVIEW: SUPER})
    review_task = TaskSpec(prompt="Review commit c0", role=REVIEWER)
    engine.board.add_triggered(review_task, "review", "review")
    values = review_values(WHOLE, 10, [])
    review = ReviewRound(WHOLE, ignore_change)
    queued = await engine.engine.fire_counted([(SUPER_REVIEW, SUPER)], values, review)
    assert len(queued) == len(SUPER_LENS_REVIEWERS)


async def test_each_counted_trigger_renders_its_own_name_and_is_booked_apart() -> None:
    booked: dict[str, ReviewTemplate] = {}
    other = SUPER.model_copy(update={"prompt": "{trigger} at {commit}", "role": STYLE_REVIEWER})
    engine = Engine({SUPER_REVIEW: SUPER, "drift": other})
    fired = [(SUPER_REVIEW, SUPER), ("drift", other)]
    values = review_values(WHOLE, 10, [])
    queued = await engine.engine.fire_counted(fired, values, ReviewRound(WHOLE, booked.__setitem__))
    assert [(origin, prompt.split("\n", 1)[0]) for _, origin, _, prompt in engine.shown()] == [
        *[(SUPER_REVIEW, "Super review of the codebase at c1abcde")] * 3,
        ("drift", "drift at c1abcde"),
    ]
    assert list(booked) == list(queued)


LINT = VerificationStep("Lint", ("ruff", "check"))
SETUP = Setup(command=("uv", "sync"))
CHECKS_AT_OPEN = Trigger(on="session_started", checks="slow", when={"verification": "configured"})


def hello(**fields: object) -> Trigger:
    return Trigger.model_validate(
        {
            "on": "session_started",
            "role": CODER,
            "prompt": "Say hello",
            "when": {"verification": "configured"},
            **fields,
        }
    )


async def test_opening_with_steps_runs_the_set_of_a_trigger_running_one_queuing_nothing() -> None:
    engine = Engine({"checks-at-open": CHECKS_AT_OPEN}, task_checks=(LINT,))
    assert await engine.engine.started() == ()
    assert engine.checks_run == ["slow"]
    assert engine.board.tasks == ()
    assert engine.events == []


@pytest.mark.parametrize(("steps", "state"), [((LINT,), "configured"), ((), "missing")])
async def test_opening_fires_the_triggers_taking_its_verification(
    steps: tuple[VerificationStep, ...], state: str
) -> None:
    states = ("configured", "missing")
    triggers = {name: hello(when={"verification": name}) for name in states}
    engine = Engine(triggers, task_checks=steps)
    queued = await engine.engine.started()
    assert engine.shown() == [(CODER, state, "pending", "Say hello")]
    assert queued == (engine.board.tasks[0].id,)
    assert isinstance(engine.events[-1], TaskListChanged)
    assert engine.kicked == []


async def test_opening_gives_the_checks_configured_now() -> None:
    tree = FakeTree()
    tree.setup = SETUP
    engine = Engine({"hello": hello(prompt="Hello. {checks}")}, tree, task_checks=(LINT,))
    await engine.engine.started()
    assert (
        engine.shown()[0][3]
        == f"Hello. {describe_configured_checks(ConfiguredChecks((LINT,), setup=SETUP))}"
    )


@pytest.mark.parametrize("steps", [(), (LINT,)])
async def test_opening_with_the_shipped_triggers_queues_nothing_and_runs_no_checks(
    steps: tuple[VerificationStep, ...],
) -> None:
    engine = Engine(TRIGGERS, task_checks=steps)
    assert await engine.engine.started() == ()
    assert engine.board.tasks == ()
    assert engine.checks_run == []


async def test_opening_gives_the_machines_size_with_the_checks() -> None:
    machine = Machine(cpus=4, memory=Bytes(8 * 2**30))
    engine = Engine({"hello": hello(prompt="{checks}", when={})}, machine=machine)
    await engine.engine.started()
    assert engine.shown()[0][3] == describe_configured_checks(ConfiguredChecks(), machine)


async def test_the_triggers_on_opening_each_fire_in_their_order() -> None:
    engine = Engine(
        {"hello": hello(), "checks-at-open": CHECKS_AT_OPEN, "bye": hello(prompt="Bye")},
        task_checks=(LINT,),
    )
    await engine.engine.started()
    assert [prompt for _, _, _, prompt in engine.shown()] == ["Say hello", "Bye"]
    assert engine.checks_run == ["slow"]


async def test_a_guard_holds_back_a_trigger_running_the_checks() -> None:
    engine = Engine(
        {"checks-at-open": CHECKS_AT_OPEN.model_copy(update={"guards": ("suggestions-pending",)})},
        task_checks=(LINT,),
    )
    review = TaskSpec(prompt="Review commit c0", role=REVIEWER)
    engine.board.add_triggered(review, "review", "review")
    await engine.engine.started()
    assert engine.checks_run == []


async def test_running_kicks_the_lane_of_each_role_of_the_tasks_still_on_the_board() -> None:
    engine = Engine({})
    first = engine.board.add(TaskSpec(prompt="a", role=REVIEWER))
    second = engine.board.add(TaskSpec(prompt="b", role=REVIEWER))
    gone = engine.board.add(TaskSpec(prompt="c", role=CODER))
    engine.board.remove(gone)
    engine.engine.run((first, second, gone))
    assert engine.kicked == [REVIEWER]


async def test_opening_gives_the_sets_with_when_their_triggers_run_them() -> None:
    slow = CheckSet("slow", (VerificationStep("mutation", ("mutmut", "run"), "slow"),))
    mutation = Trigger(on="commits", every=10, checks="slow")
    triggers = {"hello": hello(prompt="{checks}", when={}), "mutation": mutation}
    engine = Engine(triggers, task_checks=(LINT,), sets=(slow,))
    await engine.engine.started()
    prompt = engine.shown()[0][3]
    assert prompt == describe_configured_checks(
        ConfiguredChecks((LINT,), (slow,), triggers=triggers)
    )
    assert "Set slow: every 10 commits, reports\n- mutation: mutmut run" in prompt


async def test_opening_after_the_checks_change_gives_the_new_ones() -> None:
    slow = CheckSet("slow", (VerificationStep("mutation", ("mutmut", "run"), "slow"),))
    triggers = {"hello": hello(prompt="{checks}", when={"verification": "missing"})}
    engine = Engine(triggers, task_checks=(LINT,))
    engine.desk.use_checks(ConfiguredChecks((), (slow,), SETUP, triggers))
    await engine.engine.started()
    assert [prompt for _, _, _, prompt in engine.shown()] == [
        describe_configured_checks(ConfiguredChecks((), (slow,), SETUP, triggers))
    ]


def slow(**fields: object) -> Trigger:
    return Trigger.model_validate(
        {"on": "task_landed", "checks": "slow", "when": {"role": CODER}, **fields}
    )


async def test_a_landing_runs_the_set_a_trigger_names_queuing_nothing() -> None:
    engine = Engine({"slow": slow()})
    assert await engine.engine.landed(ended(), COMMIT) == ()
    assert engine.checks_run == ["slow"]
    assert engine.board.tasks == ()
    assert engine.events == []


async def test_a_trigger_naming_a_set_fires_on_any_event_its_when_takes() -> None:
    engine = Engine(
        {"slow": slow(on="task_finished", when={"status": "completed"})}, task_checks=(LINT,)
    )
    await engine.engine.finished(ended(status="unverified"))
    await engine.engine.finished(ended())
    await engine.engine.started()
    assert engine.checks_run == ["slow"]


async def test_counted_triggers_naming_a_set_run_it_and_the_others_are_left_to_queue() -> None:
    every_two = slow(on="commits", every=2)
    engine = Engine({"slow": every_two, SUPER_REVIEW: SUPER})
    left = engine.engine.fire_checks([("slow", every_two), (SUPER_REVIEW, SUPER)])
    assert left == [(SUPER_REVIEW, SUPER)]
    assert engine.checks_run == ["slow"]
    assert engine.board.tasks == ()


async def test_a_trigger_naming_a_set_fired_by_hand_on_manual_runs_it() -> None:
    nightly = Trigger(on="manual", checks="slow", manual=True, label="Slow checks")
    engine = Engine({"nightly": nightly})
    assert engine.engine.fire_checks(engine.engine.by_hand("nightly")) == []
    assert engine.checks_run == ["slow"]
    assert engine.events == []


async def test_a_task_queued_without_steps_is_published_with_no_waiting_notice() -> None:
    engine = Engine({"look": look(), "peek": look(prompt="Peek")})
    await engine.engine.started()
    await engine.engine.landed(ended(), COMMIT)
    assert [origin for _, origin, _, _ in engine.shown()] == ["look", "peek"]
    assert isinstance(engine.events[-1], TaskListChanged)
    assert engine.notices() == []


def nightly(**fields: object) -> Trigger:
    return Trigger.model_validate(
        {"on": "schedule", "cron": "0 3 * * *", "checks": "slow", **fields}
    )


async def test_a_schedule_come_due_runs_the_set_its_trigger_names_queuing_nothing() -> None:
    engine = Engine({"nightly": nightly(), "weekly": nightly(checks="weekly")})
    assert await engine.engine.scheduled(("nightly",)) == ()
    assert engine.checks_run == ["slow"]
    assert engine.events == []


async def test_a_schedule_come_due_queues_its_roles_task_named_after_its_trigger() -> None:
    tidy = nightly(checks=None, role=CODER, prompt="Tidy up after {trigger}")
    engine = Engine(
        {"tidy": tidy, "slow": look(), "off": tidy.model_copy(update={"enabled": False})}
    )
    [task_id] = await engine.engine.scheduled(("tidy", "off", "slow"))
    assert engine.shown() == [(CODER, "tidy", "pending", "Tidy up after tidy")]
    assert engine.board.get(task_id).queued_as == "task"
    assert engine.events == [TaskListChanged(changed=engine.board.tasks, order=(task_id,))]


async def test_a_guard_holds_back_a_schedules_task_while_its_last_still_waits() -> None:
    tidy = nightly(checks=None, role=CODER, prompt="Tidy up", guards=("not-queued",))
    engine = Engine({"tidy": tidy})
    await engine.engine.scheduled(("tidy",))
    assert await engine.engine.scheduled(("tidy",)) == ()
    assert len(engine.board.tasks) == 1


TEST_CHANGES_PARAGRAPH = "This batch changed shared fixtures or test configuration:"


async def batch_lens_prompts(
    changed: dict[str, list[str]],
    job: ReviewJob = BATCH,
    book: Callable[[str, ReviewTemplate], None] = ignore_change,
) -> Engine:
    return await batch_lens_review(Engine(shipped_lenses()), changed, job, book)


def shipped_lenses() -> dict[str, Trigger]:
    return {name: SHIPPED_TRIGGERS[name] for name in ("bugs-review", "tests-review")}


async def batch_lens_review(
    engine: Engine,
    changed: dict[str, list[str]],
    job: ReviewJob = BATCH,
    book: Callable[[str, ReviewTemplate], None] = ignore_change,
) -> Engine:
    engine.tree.changed |= changed
    await engine.engine.reviewed(ReviewRound(job, book), "published")
    return engine


def prompt_of(engine: Engine, role: str) -> str:
    [prompt] = [prompt for shown, _, _, prompt in engine.shown() if shown == role]
    return prompt


async def test_a_batch_changing_a_shared_fixture_flags_it_to_the_tests_lens_alone() -> None:
    engine = await batch_lens_prompts({"c2^": ["tests/conftest.py"], "c3^": ["src/x.py"]})
    assert (
        f"{TEST_CHANGES_PARAGRAPH} tests/conftest.py. Check that no test was weakened to pass."
    ) in prompt_of(engine, TESTS_REVIEWER)
    assert TEST_CHANGES_PARAGRAPH not in prompt_of(engine, BUGS_REVIEWER)


async def test_a_batch_books_the_shared_fixtures_flagged_for_the_tests_lens_alone() -> None:
    booked: dict[str, ReviewTemplate] = {}
    engine = await batch_lens_prompts(
        {"c2^": ["tests/conftest.py"], "c3^": ["src/x.py"]}, book=booked.__setitem__
    )
    test_changes = {
        engine.board.get(task_id).task.role: template.values[TEST_CHANGES]
        for task_id, template in booked.items()
    }
    assert test_changes == {
        TESTS_REVIEWER: (
            f"{TEST_CHANGES_PARAGRAPH} tests/conftest.py. Check that no test was weakened to pass."
        ),
        BUGS_REVIEWER: "",
    }


async def test_a_batch_changing_no_shared_fixture_flags_nothing_to_the_tests_lens() -> None:
    engine = await batch_lens_prompts({"c2^": ["src/x.py"], "c3^": ["src/x.py"]})
    assert TEST_CHANGES_PARAGRAPH not in prompt_of(engine, TESTS_REVIEWER)


async def test_the_shared_fixtures_flagged_come_before_the_diff() -> None:
    engine = await batch_lens_prompts({"c2^": ["tests/conftest.py"], "c3^": ["src/x.py"]})
    prompt = prompt_of(engine, TESTS_REVIEWER)
    assert prompt.index(TEST_CHANGES_PARAGRAPH) < prompt.index(DIFF_HELD)


async def test_a_commit_changing_a_shared_fixture_flags_nothing_to_its_tests_lens() -> None:
    engine = await shipped_landing(["tests/conftest.py", "src/x.py"], SHIPPED_TRIGGERS)
    assert TEST_CHANGES_PARAGRAPH not in prompt_of(engine, TESTS_REVIEWER)


async def test_a_batch_without_the_tests_lens_asks_for_no_changed_paths() -> None:
    engine = Engine({"bugs-review": lens(guards=("review-rounds",), when={})})
    await engine.engine.reviewed(ReviewRound(BATCH, ignore_change), "published")
    assert engine.tree.asked_changed == []


async def test_changed_paths_git_cannot_list_brief_the_tests_lens_without_the_flag() -> None:
    traced = Traced()
    engine = Engine({"tests-review": lens(TESTS_REVIEWER, guards=("review-rounds",), when={})})
    engine.tree.failures["changed_files"] = TreeFailed("git diff failed: bad revision")
    with traced.telemetry.span("review"):
        [task_id] = await engine.engine.reviewed(ReviewRound(BATCH, ignore_change), "published")
    assert engine.board.get(task_id).task.role == TESTS_REVIEWER
    [span] = traced.spans("review")
    assert [(event.name, dict(event.attributes or {})) for event in span.events] == [
        (
            "orbit.trigger.test_changes_failed",
            {AttributeKey.ERROR_MESSAGE: "git diff failed: bad revision"},
        )
    ]


LOOSENED = "This batch removed assertions in: {path}."


def build_tested_engine(*globs: str, **agent_options: Any) -> Engine:
    engine = Engine(shipped_lenses(), **agent_options)
    entry = TestPathEntry(paths=globs, command=("uv", "run", "pytest"))
    engine.desk.use_checks(replace(engine.desk.agents.checks, test_paths=(entry,)))
    return engine


def loosen(engine: Engine, path: str) -> Engine:
    engine.tree.file_patches["c3"] = [FilePatch(path, path, "changed", removed=("    assert x",))]
    return engine


async def test_a_batch_removing_an_assertion_flags_it_to_the_tests_lens_alone() -> None:
    engine = loosen(build_tested_engine("tests/**/test_*.py"), "tests/test_a.py")
    await batch_lens_review(engine, {"c2^": ["src/x.py"], "c3^": ["tests/test_a.py"]})
    loosened = LOOSENED.format(path="tests/test_a.py")
    assert f"{loosened} Check that no test was weakened to pass." in prompt_of(
        engine, TESTS_REVIEWER
    )
    assert loosened not in prompt_of(engine, BUGS_REVIEWER)
    assert engine.tree.asked_patches == [("c2", "c3")]


async def test_shared_fixtures_and_weakened_tests_are_flagged_in_one_paragraph() -> None:
    engine = loosen(build_tested_engine("tests/**/test_*.py"), "tests/test_a.py")
    await batch_lens_review(engine, {"c2^": ["tests/conftest.py"], "c3^": ["tests/test_a.py"]})
    assert (
        f"{TEST_CHANGES_PARAGRAPH} tests/conftest.py. {LOOSENED.format(path='tests/test_a.py')}"
        " Check that no test was weakened to pass."
    ) in prompt_of(engine, TESTS_REVIEWER)


async def test_a_batch_without_test_paths_reads_no_patches_for_weakened_tests() -> None:
    engine = loosen(Engine(shipped_lenses()), "tests/test_a.py")
    await batch_lens_review(engine, {"c2^": ["tests/conftest.py"], "c3^": ["tests/test_a.py"]})
    assert engine.tree.asked_patches == []
    assert (
        f"{TEST_CHANGES_PARAGRAPH} tests/conftest.py. Check that no test was weakened to pass."
    ) in prompt_of(engine, TESTS_REVIEWER)


async def test_a_batch_of_no_commits_reads_no_patches_for_weakened_tests() -> None:
    engine = build_tested_engine("tests/**/test_*.py")
    await batch_lens_review(engine, {}, replace(BATCH, commits=()))
    assert engine.tree.asked_patches == []


async def test_the_test_paths_configured_reach_the_weakened_tests_flag() -> None:
    engine = loosen(build_tested_engine("spec/**/*_test.py"), "spec/unit/a_test.py")
    engine.tree.tracked["c3"] = ["spec/unit/a_test.py"]
    await batch_lens_review(engine, {"c3^": ["spec/unit/a_test.py"]})
    assert LOOSENED.format(path="spec/unit/a_test.py") in prompt_of(engine, TESTS_REVIEWER)


async def test_a_test_outside_the_test_paths_is_not_flagged() -> None:
    engine = loosen(build_tested_engine("spec/**/*_test.py"), "tests/test_a.py")
    await batch_lens_review(engine, {"c3^": ["tests/test_a.py"]})
    assert "removed assertions" not in prompt_of(engine, TESTS_REVIEWER)


async def test_a_test_in_the_configured_spec_folder_is_not_flagged() -> None:
    engine = loosen(build_tested_engine("**/test_*.py", spec_folder="proofs"), "proofs/test_a.py")
    await batch_lens_review(engine, {"c3^": ["proofs/test_a.py"]})
    assert "removed assertions" not in prompt_of(engine, TESTS_REVIEWER)
    assert engine.tree.asked_under == [("c3", frozenset({"proofs"}))]


async def test_a_test_in_the_default_spec_folder_is_not_flagged() -> None:
    engine = loosen(build_tested_engine("**/test_*.py"), "spec/test_a.py")
    await batch_lens_review(engine, {"c3^": ["spec/test_a.py"]})
    assert "removed assertions" not in prompt_of(engine, TESTS_REVIEWER)


@pytest.mark.parametrize("failing", ["read_patches", "list_tracked_under"])
async def test_a_diff_git_cannot_read_still_flags_the_shared_fixtures(failing: str) -> None:
    traced = Traced()
    engine = loosen(build_tested_engine("tests/**/test_*.py"), "tests/test_a.py")
    engine.tree.failures[failing] = TreeFailed("git show failed: bad revision")
    with traced.telemetry.span("review"):
        await batch_lens_review(engine, {"c2^": ["tests/conftest.py"], "c3^": ["tests/test_a.py"]})
    assert (
        f"{TEST_CHANGES_PARAGRAPH} tests/conftest.py. Check that no test was weakened to pass."
    ) in prompt_of(engine, TESTS_REVIEWER)
    [span] = traced.spans("review")
    assert [(event.name, dict(event.attributes or {})) for event in span.events] == [
        (
            "orbit.trigger.test_changes_failed",
            {AttributeKey.ERROR_MESSAGE: "git show failed: bad revision"},
        )
    ]


def guarded_and_not() -> dict[str, Trigger]:
    return {
        "lens": look(guards=["review-rounds"]),
        "note": look(role=CODER, prompt="Note {commit}"),
    }


async def test_held_work_fires_only_the_guarded_triggers_booked_into_its_review_unheard() -> None:
    booked: dict[str, ReviewTemplate] = {}
    engine = Engine(guarded_and_not())
    review = ReviewRound(commit_review("1", COMMIT), booked.__setitem__)
    queued = await engine.engine.book_held(ended(), COMMIT, review)
    assert [engine.board.get(task_id).task.role for task_id in queued] == [REVIEWER]
    assert list(booked) == list(queued)
    assert engine.board.get(queued[0]).queued_as == "review"
    assert engine.landed == []


async def test_booked_work_landing_fires_every_other_trigger_once_heard_first() -> None:
    engine = Engine(guarded_and_not())
    queued = await engine.engine.land_booked(ended(), COMMIT)
    assert [engine.shown()[0][0], engine.shown()[0][3]] == [CODER, "Note c1abcde"]
    assert len(queued) == 1
    assert engine.landed == [(ended().id, 0)]
