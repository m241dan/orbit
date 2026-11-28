"""When an agent hears its model ignores its effort: only with an effort on a model taking none,
naming the model and role, once per role in each session."""

import pytest

from orbit.agent.domain.effort_notes import (
    EffortNotes,
    EffortTold,
    EffortUse,
    ModelEffort,
    note_ignored_effort,
)
from orbit.protocol import Effort, Notice

AUTO_CODER = "kiro's model auto ignores effort; coder runs without it."


def use_effort(
    effort: Effort | None = "high",
    model_effort: ModelEffort = "ignores effort",
    session_id: str = "s1",
    role: str = "coder",
) -> EffortUse:
    """An agent of ``role`` in ``session_id`` on ``auto``, given ``effort``."""
    return EffortUse(session_id, role, "auto", effort, model_effort)


@pytest.mark.parametrize(
    ("use", "told"),
    [
        (use_effort(effort=None), frozenset()),
        (use_effort(model_effort="takes effort"), frozenset()),
        (use_effort(), frozenset({("s1", "coder")})),
        (use_effort(effort=None), frozenset({("s2", "planner")})),
    ],
)
def test_no_notice_without_effort_on_a_model_taking_it_or_when_already_told(
    use: EffortUse, told: EffortTold
) -> None:
    assert note_ignored_effort(told, use) == EffortNotes((), told)


@pytest.mark.parametrize(
    ("use", "told", "message"),
    [
        (use_effort(), frozenset(), AUTO_CODER),
        (
            EffortUse("s1", "planner", "claude-haiku-4.5", "low", "ignores effort"),
            frozenset({("s1", "coder")}),
            "kiro's model claude-haiku-4.5 ignores effort; planner runs without it.",
        ),
        (use_effort(session_id="s2"), frozenset({("s1", "coder")}), AUTO_CODER),
    ],
)
def test_a_notice_naming_model_and_role_the_first_time_for_a_session_and_role(
    use: EffortUse, told: EffortTold, message: str
) -> None:
    expected = EffortNotes((Notice(message=message),), told | {(use.session_id, use.role)})
    assert note_ignored_effort(told, use) == expected
