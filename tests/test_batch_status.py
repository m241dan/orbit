"""What ``orbit batch status`` says of a server's batches: a line per batch with its counts, and
a line per repository with its stage, state, reason and phase, without control characters."""

from orbit.headless.batch_status import (
    NO_BATCHES,
    word_batch,
    word_batch_detail,
    word_batches,
    word_changes,
    word_checked,
    word_finished,
    word_handoffs,
    word_repo,
    word_started,
    word_unknown_batch,
)
from orbit.protocol.batches import HandoffCounts, RepoProgress
from tests.batch_fakes import STAGES, progress, summary


def test_a_batch_line_counts_done_running_stuck_and_failed() -> None:
    batch = summary(
        "bug-sweep",
        progress("/a", "done", stage=1),
        progress("/b", "running", phase=3),
        progress("/c", "cloning"),
        progress("/d", "stuck", "goal not met"),
        progress("/e", "failed", "in batch other"),
        progress("/f"),
    )
    assert word_batch(batch) == "bug-sweep · running · 1/6 done · 2 running · 1 stuck · 1 failed"


def test_a_batch_line_counts_waiting_and_leaves_out_counts_of_none() -> None:
    batch = summary("bug-sweep", progress("/a", "waiting", "busy"), progress("/b"))
    assert word_batch(batch) == "bug-sweep · running · 0/2 done · 1 waiting"


def test_every_batch_has_a_line_and_none_says_so() -> None:
    first, second = summary("a", progress("/a")), summary("b", progress("/b"))
    assert word_batches([first, second]) == (word_batch(first), word_batch(second))
    assert word_batches([]) == (NO_BATCHES,)


def test_a_running_repository_says_its_stage_counted_from_one_and_its_phase() -> None:
    line = word_repo(progress("/code/one", "running", stage=1, phase=3), STAGES)
    assert line == "/code/one · stage 2/2 Find bugs · running · phase 3"


def test_a_queued_repository_says_no_phase() -> None:
    assert word_repo(progress("/code/one"), STAGES) == "/code/one · stage 1/2 Analyse · queued"


def test_stuck_failed_and_waiting_repositories_say_their_reasons() -> None:
    lines = [
        word_repo(progress("/a", state, "why"), STAGES).split(" · ")[2]
        for state in ("stuck", "failed", "waiting")
    ]
    assert lines == ["stuck: why", "failed: why", "waiting: why"]


def test_a_repository_past_its_last_stage_says_the_last() -> None:
    assert word_repo(progress("/a", "done", stage=2), STAGES) == "/a · stage 2/2 Find bugs · done"


def test_a_repository_of_a_batch_without_stages_says_none() -> None:
    assert word_repo(progress("/a"), ()) == "/a · stage 0/0 · queued"


def test_a_batch_in_detail_has_its_line_then_one_per_repository() -> None:
    batch = summary("bug-sweep", progress("/a"), progress("/b", "failed", "gone"))
    assert word_batch_detail(batch) == (
        word_batch(batch),
        "/a · stage 1/2 Analyse · queued",
        "/b · stage 1/2 Analyse · failed: gone",
    )


def test_a_batch_with_a_hub_in_detail_says_its_handoffs_after_its_line() -> None:
    batch = summary("bug-sweep", progress("/a"))
    hubbed = batch.model_copy(
        update={
            "spec": batch.spec.model_copy(update={"hub": "/hub"}),
            "handoffs": HandoffCounts(queued=3, landed=12, failed=1),
        }
    )
    assert word_batch_detail(hubbed) == (
        word_batch(hubbed),
        "handoffs: 12 landed · 1 failed · 3 queued",
        "/a · stage 1/2 Analyse · queued",
    )


def test_handoffs_with_none_yet_say_zero_counts() -> None:
    assert word_handoffs(HandoffCounts()) == "handoffs: 0 landed · 0 failed · 0 queued"


def test_the_servers_text_is_said_without_control_characters() -> None:
    sneaky = RepoProgress(
        repo="/a\x1b[2J", workspace_id=None, stage=0, state="stuck", reason="no\x07pe", phase=0
    )
    batch = summary("bug\x1b]0;x\x07-sweep", sneaky)
    stages = (STAGES[0].model_copy(update={"title": "Ana\x1blyse"}),)
    assert "\x1b" not in word_batch(batch)
    assert word_repo(sneaky, stages) == "/a[2J · stage 1/1 Analyse · stuck: nope"
    assert word_unknown_batch("x\x1by") == "No batch named xy."


def test_the_changes_said_are_the_repositories_not_as_they_were() -> None:
    before = summary("bug-sweep", progress("/a"), progress("/b"))
    after = summary("bug-sweep", progress("/a", "running"), progress("/b"))
    assert word_changes(before, after) == ("/a · stage 1/2 Analyse · running",)


def test_without_a_batch_before_every_repository_is_a_change() -> None:
    after = summary("bug-sweep", progress("/a"), progress("/b", "stuck", "a phase landed nothing"))
    assert word_changes(None, after) == (
        "/a · stage 1/2 Analyse · queued",
        "/b · stage 1/2 Analyse · stuck: a phase landed nothing",
    )


def test_a_finished_batch_counts_done_stuck_and_failed() -> None:
    batch = summary(
        "bug\x1b-sweep",
        progress("/a", "done", stage=1),
        progress("/b", "done", stage=1),
        progress("/c", "stuck", "x"),
    )
    assert word_finished(batch) == "Batch bug-sweep finished: 2 done, 1 stuck, 0 failed."


def test_a_batch_started_is_said_with_its_repositories() -> None:
    assert word_started("bug-sweep", 3) == "Started batch bug-sweep: 3 repositories."


def test_a_batch_started_over_one_repository_says_it_in_the_singular() -> None:
    assert word_started("bug-sweep", 1) == "Started batch bug-sweep: 1 repository."


def test_a_batch_checked_is_said_with_its_repositories_and_stages() -> None:
    assert word_checked("bug-sweep", 2, 3) == "Batch bug-sweep: 2 repositories, 3 stages."


def test_a_batch_checked_with_one_of_each_says_them_in_the_singular() -> None:
    assert word_checked("bug-sweep", 1, 1) == "Batch bug-sweep: 1 repository, 1 stage."
