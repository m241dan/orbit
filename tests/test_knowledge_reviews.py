"""Knowledge reviews: every so many landings, or fired by hand, a review of whether the docs
bundle says what the code does, told of the concepts the changes since its trigger's last review
touched and a rotating sample of the rest, booked as a super review but counted apart from it;
and the knowledge sweep, told of every concept, which leaves the knowledge review's rotation and
commit as they are."""

import asyncio
from collections.abc import Mapping
from typing import Any

from orbit.agent.api import WorkspaceHost
from orbit.agent.application.ports import Merge, TreeFailed
from orbit.agent.domain.reviews import KnowledgeCount, ReviewLimits, SuperReviewCount
from orbit.agent.domain.triggers import Trigger
from orbit.protocol import (
    GIT_FAILED,
    KNOWLEDGE_REVIEWER,
    NOT_CONFIGURED,
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    UNKNOWN,
    CommandRefused,
    ErrorOccurred,
    Event,
    FireTrigger,
    TaskState,
)
from orbit.tracing import SpanEventName, SpanName
from tests.agent_fakes import (
    SHIPPED_TRIGGERS,
    WORKSPACE,
    FakeStore,
    FakeTree,
    board,
    claims_done,
    counted_on,
    events_until,
    files,
    lane_of,
    of_type,
    refused,
    reports,
    send,
    session_for,
    settle,
    settled,
    start,
)
from tests.telemetry_helpers import Traced

KNOWLEDGE = "knowledge-review"
SWEEP = "knowledge-sweep"
EVERY = "Every concept (read each):"
TOUCHED = "Concepts the changes touched (read these):"
CONCEPTS = "Sampled concepts (read these too):"
SINCE = "Commits since the last knowledge review:"
FILES = "Files they changed:"
BUNDLE = {
    "docs/index.md": "# The bundle\n",
    "docs/a.md": "---\ntype: concept\ntitle: A\ncovers: [src/a.py]\n---\n",
    "docs/b.md": "---\ntype: concept\ntitle: B\ncovers:\n  - src/b.py\n---\n",
    "docs/c.md": "---\ntype: concept\ntitle: C\n---\n",
    "docs/plans/00001.md": "---\ntype: plan\ntitle: P\nstatus: done\n---\n",
    "docs/bad.md": "---\ntitle: No type\n---\n",
}
"""A docs bundle: three concepts, a plan, an unreadable file and the index."""
UNREADABLE = "- docs/bad.md (unreadable: its front matter has no type)"
SAMPLED = {"docs/a.md": 1, "docs/b.md": 2}
"""The concepts sampled before, by the number of the review that last sampled each."""


def knowledge_every(every: int, **others: Trigger) -> dict[str, Trigger]:
    """The shipped knowledge-review trigger, due every ``every`` landings, with ``others``."""
    shipped = SHIPPED_TRIGGERS[KNOWLEDGE]
    return {KNOWLEDGE: shipped.model_copy(update={"every": every}), **others}


def sweep_every(every: int) -> Trigger:
    """The shipped knowledge-sweep trigger, due every ``every`` landings."""
    return SHIPPED_TRIGGERS[SWEEP].model_copy(update={"every": every})


def bundled(tree: FakeTree, commit: str, bundle: Mapping[str, str] = BUNDLE) -> None:
    """Have ``commit`` in ``tree`` track ``bundle``, its texts by path, the code and the
    habitat's Dockerfile, which a repository whose habitat is proven tracks."""
    tree.tracked[commit] = [*bundle, "src/a.py", "src/b.py", "Dockerfile"]
    tree.files |= {(commit, path): text for path, text in bundle.items()}


async def land(session: WorkspaceHost, events: list[Event], prompt: str) -> list[Event]:
    """Run a task with ``prompt`` to its landing in ``session``, and what that queues to its
    end; returns ``events`` with those it published."""
    await start(session, prompt)
    return await asyncio.wait_for(settle(session, events), 10)


def knowledge_tasks(events: list[Event]) -> list[TaskState]:
    """The knowledge reviews' tasks on the board ``events`` leave."""
    return [t for t in board(events) if t.task.role == KNOWLEDGE_REVIEWER]


def of_role(events: list[Event], role: str) -> list[TaskState]:
    """The tasks of ``role`` on the board ``events`` leave, in order."""
    return [t for t in board(events) if t.task.role == role]


def session(*scripts: Any, triggers: Mapping[str, Trigger], **options: Any) -> WorkspaceHost:
    """A session reviewing with ``triggers``, its agents playing ``scripts``."""
    host, _, _ = session_for(*scripts, review=True, triggers=triggers, **options)
    return host


def stored(count: SuperReviewCount) -> FakeStore:
    """A store keeping ``count`` as the repository's, which a session counts on from as it
    starts."""
    store = FakeStore(workspace_id=WORKSPACE)
    store.count = count
    return store


async def test_knowledge_reviews_list_the_concepts_touched_and_sample_the_rest_in_turn() -> None:
    tree = FakeTree()
    bundled(tree, "c1")
    bundled(tree, "c2")
    tree.since["c1"] = ["Change A"]
    tree.changed["c1"] = ["src/a.py"]
    host = session(
        *[claims_done] * 4,
        tree=tree,
        triggers=knowledge_every(1),
        review_limits=ReviewLimits(knowledge_sample=1),
        store=stored(SuperReviewCount(knowledge=KnowledgeCount({}, 3, SAMPLED))),
    )
    events = await land(host, [], "one")
    [first] = knowledge_tasks(events)
    assert first.origin == KNOWLEDGE and first.task.prompt == (
        "Knowledge review of the docs bundle at c1\n\n"
        f"{TOUCHED}\n{UNREADABLE}\n\n{CONCEPTS}\n- docs/c.md"
    )
    events = await land(host, events, "two")
    second = knowledge_tasks(events)[-1]
    assert second.task.prompt == (
        "Knowledge review of the docs bundle at c2\n\n"
        f"{SINCE}\n- Change A\n\n{FILES}\n- src/a.py\n\n"
        f"{TOUCHED}\n- docs/a.md\n{UNREADABLE}\n\n{CONCEPTS}\n- docs/b.md"
    )
    # Each landing's habitat check asks what it changed since the base (docs/habitats/records.md).
    assert tree.asked_changed == [("base", "c1"), ("base", "c2"), ("c1", "c2")]
    assert tree.asked_read == [("c1", tuple(BUNDLE)), ("c2", tuple(BUNDLE))]
    knowledge = lane_of(host).planner.knowledge
    assert knowledge == KnowledgeCount(
        {KNOWLEDGE: "c2"}, 5, {"docs/a.md": 1, "docs/b.md": 5, "docs/c.md": 4}
    )


GLOBBED = {
    "docs/index.md": "# The bundle\n",
    "docs/tree.md": "---\ntype: concept\ncovers: [src/**]\n---\n",
    "docs/top.md": "---\ntype: concept\ncovers: [src/*.py]\n---\n",
    "docs/anywhere.md": "---\ntype: concept\ncovers: [lib/x.py, '**/b.py']\n---\n",
    "docs/deep.md": "---\ntype: concept\ncovers: ['src/**/pkg/**']\n---\n",
    "docs/other.md": "---\ntype: concept\ncovers: [tests/*]\n---\n",
    "docs/bad.md": "---\ntitle: No type\n---\n",
}
"""A docs bundle whose concepts cover globs, with ``*`` and ``**``, and an unreadable file."""


async def test_a_knowledge_review_lists_the_concepts_whose_globs_match_a_changed_path() -> None:
    tree = FakeTree()
    bundled(tree, "c1", GLOBBED)
    bundled(tree, "c2", GLOBBED)
    tree.since["c1"] = ["Change B"]
    tree.changed["c1"] = ["src/pkg/b.py", "docs/tree.md"]
    host = session(
        *[claims_done] * 4,
        tree=tree,
        triggers=knowledge_every(1),
        review_limits=ReviewLimits(knowledge_sample=0),
    )
    events = await land(host, await land(host, [], "one"), "two")
    assert knowledge_tasks(events)[-1].task.prompt == (
        "Knowledge review of the docs bundle at c2\n\n"
        f"{SINCE}\n- Change B\n\n{FILES}\n- docs/tree.md\n- src/pkg/b.py\n\n"
        f"{TOUCHED}\n- docs/anywhere.md\n{UNREADABLE}\n- docs/deep.md\n- docs/tree.md"
    )


async def test_a_knowledge_review_moves_none_of_the_super_reviews_count() -> None:
    tree = FakeTree()
    bundled(tree, "c1")
    host = session(
        claims_done,
        claims_done,
        tree=tree,
        triggers=knowledge_every(1),
        store=stored(SuperReviewCount(last_super_commit="s0")),
    )
    await land(host, [], "one")
    count = lane_of(host).planner.super_count
    assert (count.last_super_commit, count.super_reviews, count.sampled) == ("s0", 0, {})
    assert count.knowledge.commits == {KNOWLEDGE: "c1"}


async def test_a_super_review_after_knowledge_reviews_lists_every_commit_since_its_last() -> None:
    tree = FakeTree()
    for commit in ("c1", "c2"):
        bundled(tree, commit)
    tree.since["s0"] = ["Add A", "Add B"]
    tree.changed["s0"] = ["src/a.py"]
    super_review = SHIPPED_TRIGGERS[SUPER_REVIEW].model_copy(update={"every": 2})
    lenses = [claims_done] * len(SUPER_LENS_REVIEWERS)
    host = session(
        *[claims_done] * 4,
        *lenses,
        tree=tree,
        triggers=knowledge_every(1, **{SUPER_REVIEW: super_review}),
        review_limits=ReviewLimits(super_sample=5, knowledge_sample=1),
    )
    await counted_on(host)
    planner = lane_of(host).planner
    planner.last_super_commit = "s0"
    events = await land(host, [], "one")
    events = await land(host, events, "two")
    [review] = {t.task.prompt for t in board(events) if t.task.role in SUPER_LENS_REVIEWERS}
    assert review == (
        "Super review of the codebase at c2\n\n"
        "Commits since the last super review:\n- Add A\n- Add B\n\n"
        f"{FILES}\n- src/a.py\n\nSampled files (read these too):\n- src/b.py"
    )
    assert ("s0", "c2") in tree.asked_changed
    assert (planner.last_super_commit, planner.super_reviews) == ("c2", 1)
    assert planner.sampled == {"src/b.py": 1}
    assert planner.knowledge.commits == {KNOWLEDGE: "c2"}


async def test_bundle_present_holds_a_knowledge_review_back_until_the_commit_has_an_index() -> None:
    tree = FakeTree()
    without_index = {path: text for path, text in BUNDLE.items() if path != "docs/index.md"}
    bundled(tree, "c1", without_index)
    bundled(tree, "c2")
    host = session(*[claims_done] * 3, tree=tree, triggers=knowledge_every(2))
    await counted_on(host)
    lane_of(host).planner.counts = {KNOWLEDGE: 1}
    events = await land(host, [], "one")
    assert knowledge_tasks(events) == []
    assert lane_of(host).planner.counts == {KNOWLEDGE: 2}  # Held back, it stays due.
    events = await land(host, events, "two")
    assert [t.task.prompt.split("\n")[0] for t in knowledge_tasks(events)] == [
        "Knowledge review of the docs bundle at c2"
    ]
    assert lane_of(host).planner.counts == {KNOWLEDGE: 0}


class UnlistedOnceMerged(FakeTree):
    """A tree whose files git can't list once its work has merged: what a landing's habitat
    check lists before it merges is listed (docs/habitats/records.md)."""

    async def integrate(self) -> Merge:
        self.failures["tracked_files"] = TreeFailed("git ls-tree failed: bad revision")
        return await super().integrate()


async def test_a_knowledge_review_fires_though_git_cannot_list_what_its_commit_tracks() -> None:
    tree = UnlistedOnceMerged()
    host = session(claims_done, claims_done, tree=tree, triggers=knowledge_every(1))
    events = await land(host, [], "one")
    [review] = knowledge_tasks(events)
    assert review.task.prompt == "Knowledge review of the docs bundle at c1"


async def test_a_bundle_git_cannot_read_lists_no_concepts() -> None:
    tree = FakeTree()
    bundled(tree, "c1")
    del tree.files["c1", "docs/c.md"]
    host = session(claims_done, claims_done, tree=tree, triggers=knowledge_every(1))
    events = await land(host, [], "one")
    [review] = knowledge_tasks(events)
    assert review.task.prompt == "Knowledge review of the docs bundle at c1"


async def test_a_bundle_git_fails_to_read_queues_the_review_and_goes_on_the_span() -> None:
    traced = Traced()
    tree = FakeTree()
    bundled(tree, "c1")
    tree.failures["read_files"] = TreeFailed("git cat-file failed: unknown switch `z'")
    host = session(
        claims_done, claims_done, tree=tree, triggers=knowledge_every(1), telemetry=traced.telemetry
    )
    events = await land(host, [], "one")
    [review] = knowledge_tasks(events)
    assert review.task.prompt == "Knowledge review of the docs bundle at c1"
    noted = [
        (event.name, dict(event.attributes or {}))
        for span in traced.spans(SpanName.TASK)
        for event in span.events
        if event.name == SpanEventName.TRIGGER_BUNDLE_UNREAD
    ]
    assert noted == [
        (
            SpanEventName.TRIGGER_BUNDLE_UNREAD,
            {"orbit.trigger": KNOWLEDGE, "error": "git cat-file failed: unknown switch `z'"},
        )
    ]


async def test_a_knowledge_review_sample_of_zero_lists_no_sampled_concepts() -> None:
    tree = FakeTree()
    bundled(tree, "c1")
    host = session(
        claims_done,
        claims_done,
        tree=tree,
        triggers=knowledge_every(1),
        review_limits=ReviewLimits(knowledge_sample=0),
    )
    events = await land(host, [], "one")
    [review] = knowledge_tasks(events)
    assert review.task.prompt == (
        f"Knowledge review of the docs bundle at c1\n\n{TOUCHED}\n{UNREADABLE}"
    )


async def test_a_template_without_the_concept_sample_leaves_the_rotation_alone() -> None:
    tree = FakeTree()
    bundled(tree, "c1")
    touched_only = SHIPPED_TRIGGERS[KNOWLEDGE].model_copy(
        update={"every": 1, "prompt": "Check the concepts at {commit}\n\n{touched_concepts}"}
    )
    host = session(claims_done, claims_done, tree=tree, triggers={KNOWLEDGE: touched_only})
    events = await land(host, [], "one")
    [review] = knowledge_tasks(events)
    assert review.task.prompt == f"Check the concepts at c1\n\n{TOUCHED}\n{UNREADABLE}"
    assert lane_of(host).planner.knowledge == KnowledgeCount({KNOWLEDGE: "c1"})


async def test_a_knowledge_reviews_findings_are_filed_by_the_super_merge_pass_at_the_end() -> None:
    tree = FakeTree()
    bundled(tree, "c1")
    host = session(
        claims_done,
        reports(("Concept A says the wrong default", "normal")),
        claims_done,  # The fix, which the merge pass files.
        reviewers=(files("Update concept A", ["F1"], []),),
        tree=tree,
        triggers=knowledge_every(1, **{"super-merge-pass": SHIPPED_TRIGGERS["super-merge-pass"]}),
    )
    events = await land(host, [], "one")
    [merge] = of_role(events, "reviewer")
    [_, fix] = of_role(events, "coder")
    assert (merge.origin, merge.status) == ("super-merge-pass", "completed")
    assert (fix.origin, fix.round) == ("super-merge-pass", 1)
    assert fix.task.prompt.startswith("Update concept A")


async def test_a_knowledge_sweep_fires_after_fifty_landings_listing_every_concept() -> None:
    tree = FakeTree()
    bundled(tree, "c1")
    host = session(claims_done, claims_done, tree=tree, triggers={SWEEP: SHIPPED_TRIGGERS[SWEEP]})
    await counted_on(host)
    planner = lane_of(host).planner
    planner.counts = {SWEEP: 49}
    events = await land(host, [], "one")
    [sweep] = knowledge_tasks(events)
    assert sweep.origin == SWEEP and sweep.task.prompt == (
        f"Knowledge sweep of the docs bundle at c1\n\n{EVERY}\n- docs/a.md\n- docs/b.md\n"
        f"{UNREADABLE}\n- docs/c.md\n- docs/plans/00001.md"
    )
    assert planner.counts == {SWEEP: 0}
    assert planner.knowledge == KnowledgeCount({SWEEP: "c1"})


async def test_bundle_present_holds_a_knowledge_sweep_back_without_the_index() -> None:
    tree = FakeTree()
    bundled(tree, "c1", {path: text for path, text in BUNDLE.items() if path != "docs/index.md"})
    host = session(claims_done, tree=tree, triggers={SWEEP: sweep_every(1)})
    events = await land(host, [], "one")
    assert knowledge_tasks(events) == []
    # Held back, it stays due; the count the store keeps, read as the session opened, counts
    # no super review (docs/habitats/records.md: the habitat path keeps a store).
    assert lane_of(host).planner.counts == {SWEEP: 1, SUPER_REVIEW: 0}


async def test_after_a_sweep_the_next_knowledge_review_samples_and_lists_as_without_it() -> None:
    tree = FakeTree()
    bundled(tree, "c1")
    bundled(tree, "c2")
    tree.since["c0"] = ["Change A"]
    tree.changed["c0"] = ["src/a.py"]
    host = session(
        *[claims_done] * 5,
        tree=tree,
        triggers=knowledge_every(2, **{SWEEP: sweep_every(1)}),
        review_limits=ReviewLimits(knowledge_sample=1),
        store=stored(SuperReviewCount(knowledge=KnowledgeCount({KNOWLEDGE: "c0"}, 3, SAMPLED))),
    )
    await counted_on(host)
    planner = lane_of(host).planner
    planner.counts = {KNOWLEDGE: 0, SWEEP: 0}
    events = await land(host, [], "one")
    assert planner.knowledge == KnowledgeCount(
        {KNOWLEDGE: "c0", SWEEP: "c1"}, 3, {"docs/a.md": 1, "docs/b.md": 2}
    )
    events = await land(host, events, "two")
    [review] = [t for t in knowledge_tasks(events) if t.origin == KNOWLEDGE]
    assert review.task.prompt == (
        "Knowledge review of the docs bundle at c2\n\n"
        f"{SINCE}\n- Change A\n\n{FILES}\n- src/a.py\n\n"
        f"{TOUCHED}\n- docs/a.md\n{UNREADABLE}\n\n{CONCEPTS}\n- docs/c.md"
    )
    assert ("c0", "c2") in tree.asked_changed
    assert planner.knowledge == KnowledgeCount(
        {KNOWLEDGE: "c2", SWEEP: "c2"}, 4, {"docs/a.md": 1, "docs/b.md": 2, "docs/c.md": 4}
    )


async def test_a_knowledge_review_fired_by_hand_reviews_the_base_and_restarts_only_its_count() -> (
    None
):
    tree = FakeTree()
    bundled(tree, tree.base)
    host = session(claims_done, tree=tree, triggers=SHIPPED_TRIGGERS)
    await counted_on(host)
    planner = lane_of(host).planner
    planner.counts = {KNOWLEDGE: 4, SWEEP: 7, SUPER_REVIEW: 3}
    planner.super_count = SuperReviewCount(3, "s0", 2, {"src/a.py": 1})
    await send(host, FireTrigger(trigger=KNOWLEDGE))
    events = await asyncio.wait_for(settle(host), 10)
    [review] = knowledge_tasks(events)
    assert review.origin == KNOWLEDGE
    assert review.task.prompt.startswith("Knowledge review of the docs bundle at base\n\n")
    assert not of_role(events, SUPER_LENS_REVIEWERS[0])
    assert planner.counts == {KNOWLEDGE: 0, SWEEP: 7, SUPER_REVIEW: 3}
    count = planner.super_count
    assert (count.last_super_commit, count.super_reviews, count.sampled) == (
        "s0",
        2,
        {"src/a.py": 1},
    )
    assert count.knowledge.commits == {KNOWLEDGE: "base"}


async def test_a_knowledge_sweep_fired_by_hand_lists_every_concept_at_the_base() -> None:
    tree = FakeTree()
    bundled(tree, tree.base)
    host = session(claims_done, tree=tree, triggers={SWEEP: SHIPPED_TRIGGERS[SWEEP]})
    await counted_on(host)
    planner = lane_of(host).planner
    planner.counts = {SWEEP: 12}
    await send(host, FireTrigger(trigger=SWEEP))
    events = await asyncio.wait_for(settle(host), 10)
    [sweep] = knowledge_tasks(events)
    assert sweep.origin == SWEEP and sweep.task.prompt.startswith(
        f"Knowledge sweep of the docs bundle at base\n\n{EVERY}\n- docs/a.md"
    )
    assert planner.counts == {SWEEP: 0}
    assert planner.knowledge == KnowledgeCount({SWEEP: "base"})


async def test_a_disabled_knowledge_review_fired_by_hand_is_refused_and_queues_nothing() -> None:
    off = SHIPPED_TRIGGERS[KNOWLEDGE].model_copy(update={"enabled": False})
    host = session(tree=FakeTree(), triggers={KNOWLEDGE: off})
    await counted_on(host)
    lane_of(host).planner.counts = {KNOWLEDGE: 4}
    await send(host, FireTrigger(trigger=KNOWLEDGE))
    events = await events_until(host, of_type(CommandRefused))
    await settled()
    await host.close()
    assert events[-1] == refused(UNKNOWN, "No trigger 'knowledge-review'; there are none.")
    assert host._board.tasks == ()
    assert lane_of(host).planner.counts == {KNOWLEDGE: 4}


async def test_a_knowledge_review_asked_of_the_lane_with_its_trigger_disabled_queues_nothing() -> (
    None
):
    off = SHIPPED_TRIGGERS[KNOWLEDGE].model_copy(update={"enabled": False})
    tree = FakeTree()
    host = session(tree=tree, triggers={KNOWLEDGE: off})
    await counted_on(host)
    lane_of(host).planner.counts = {KNOWLEDGE: 4}
    await lane_of(host).knowledge_review(KNOWLEDGE)
    await settled()
    await host.close()
    assert host._board.tasks == ()
    assert lane_of(host).planner.counts == {KNOWLEDGE: 4}
    assert tree.snapshots == []


async def test_without_reviews_a_knowledge_review_is_refused() -> None:
    host, _, _ = session_for(tree=FakeTree(), triggers={KNOWLEDGE: SHIPPED_TRIGGERS[KNOWLEDGE]})
    await send(host, FireTrigger(trigger=KNOWLEDGE))
    events = await events_until(host, of_type(CommandRefused))
    await host.close()
    message = "Knowledge reviews need reviews turned on, inside a git repository."
    assert events[-1] == refused(NOT_CONFIGURED, message)


async def test_a_knowledge_review_by_hand_is_skipped_when_the_base_commit_cannot_be_read() -> None:
    tree = FakeTree()
    host = session(tree=tree, triggers={KNOWLEDGE: SHIPPED_TRIGGERS[KNOWLEDGE]})
    await counted_on(host)
    tree.failures["base_commit"] = TreeFailed("git rev-parse failed: unknown revision")
    lane_of(host).planner.counts = {KNOWLEDGE: 4}
    await send(host, FireTrigger(trigger=KNOWLEDGE))
    events = await events_until(host, of_type(ErrorOccurred))
    await host.close()
    message = "Knowledge review skipped: git rev-parse failed: unknown revision"
    assert events[-1] == ErrorOccurred(code=GIT_FAILED, message=message)
    assert host._board.tasks == ()
    assert lane_of(host).planner.counts == {KNOWLEDGE: 4}
