"""The words ``orbit batch`` and its clients share for a batch and its repositories: the parts of a
batch's line, a repository's stage, state and line, and finding a batch by its name."""

import pytest

from orbit.protocol.batches import (
    BatchSummary,
    RepoProgress,
    RepoState,
    find_batch,
    word_batch_parts,
    word_repo_parts,
    word_repo_state,
    word_stage,
)
from tests.batch_fakes import STAGES, progress, summary


@pytest.mark.parametrize(
    ("batch", "parts"),
    [
        (summary("empty"), ("running", "0/0 done")),
        (
            summary(
                "sweep",
                progress("/a", "done"),
                progress("/b", "running"),
                progress("/c", "cloning"),
                progress("/d", "waiting"),
                progress("/e", "stuck"),
                progress("/f", "failed"),
                progress("/g", "queued"),
            ),
            ("running", "1/7 done", "2 running", "1 waiting", "1 stuck", "1 failed"),
        ),
        (
            summary("calm", progress("/a", "done"), progress("/b", "queued")),
            ("running", "1/2 done"),
        ),
    ],
)
def test_a_batchs_parts_are_its_state_its_done_and_the_counts_it_has(
    batch: BatchSummary, parts: tuple[str, ...]
) -> None:
    assert word_batch_parts(batch) == parts


@pytest.mark.parametrize(
    ("stage", "worded"),
    [
        (0, "stage 1/2 Analyse"),
        (1, "stage 2/2 Find bugs"),
        (5, "stage 2/2 Find bugs"),
    ],
)
def test_a_stage_is_counted_from_one_with_its_title_and_the_last_past_them(
    stage: int, worded: str
) -> None:
    assert word_stage(stage, STAGES) == worded


def test_a_stage_without_stages_has_no_title_and_its_title_no_control_characters() -> None:
    sneaky = (STAGES[0].model_copy(update={"title": "Ana\x1blyse"}),)
    assert word_stage(0, ()) == "stage 0/0"
    assert word_stage(0, sneaky) == "stage 1/1 Analyse"


@pytest.mark.parametrize(
    ("state", "reason", "worded"),
    [
        ("stuck", "no tests", "stuck: no tests"),
        ("failed", "clone\x07 failed", "failed: clone failed"),
        ("waiting", "a session is busy", "waiting: a session is busy"),
        ("stuck", "", "stuck"),
        ("running", "ignored", "running"),
        ("done", "", "done"),
    ],
)
def test_a_state_gives_its_reason_only_when_stuck_failed_or_waiting_with_one(
    state: RepoState, reason: str, worded: str
) -> None:
    assert word_repo_state(progress("/a", state, reason)) == worded


@pytest.mark.parametrize(
    ("repo", "parts"),
    [
        (
            progress("/a", "running", stage=1, phase=3),
            ("stage 2/2 Find bugs", "running", "phase 3"),
        ),
        (progress("/a", "running", stage=1), ("stage 2/2 Find bugs", "running")),
        (progress("/a", "stuck", "no tests"), ("stage 1/2 Analyse", "stuck: no tests")),
    ],
)
def test_a_repositorys_parts_are_its_stage_its_state_and_its_phase_once_it_has_one(
    repo: RepoProgress, parts: tuple[str, ...]
) -> None:
    assert word_repo_parts(repo, STAGES) == parts


@pytest.mark.parametrize(("name", "found"), [("b", 1), ("c", None)])
def test_a_batch_is_found_by_its_name_or_none_is(name: str, found: int | None) -> None:
    batches = (summary("a", progress("/a")), summary("b", progress("/b")))
    assert find_batch(batches, name) == (None if found is None else batches[found])
