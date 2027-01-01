from collections.abc import Sequence
from typing import Final

from orbit.wording import join_in_words, noun

PROTOCOL_VERSION = 7

OLDEST_PROTOCOL_VERSION = 7


def list_supported_versions(current: int) -> tuple[int, ...]:
    return tuple(
        version for version in (current - 1, current) if version >= OLDEST_PROTOCOL_VERSION
    )


def is_due_for_removal(deprecated_in: int, version: int) -> bool:
    return all(deprecated_in < supported for supported in list_supported_versions(version))


def word_unsupported_version(version: int, supported: Sequence[int]) -> str:
    speaks = join_in_words([str(each) for each in supported])
    return (
        f"Protocol version {version} isn't supported; "
        f"this orbit speaks {noun(len(supported), 'version')} {speaks}."
    )


SUPPORTED_PROTOCOL_VERSIONS = list_supported_versions(PROTOCOL_VERSION)


DEFAULT_RUNTIME = "claude"


WORK_LANE = "work"
PLANNER_LANE = "planner"


TASK_CHECKS = "task-checks"


SUPER_REVIEW = "super-review"

KNOWLEDGE_REVIEW = "knowledge-review"

KNOWLEDGE_SWEEP = "knowledge-sweep"

LESSONS = "lessons"

OVERVIEW = "overview"


PLANNER = "planner"
CODER = "coder"
REVIEWER = "reviewer"
EXPERIMENTER = "experimenter"
FIT_REVIEWER = "fit-reviewer"
BUGS_REVIEWER = "bugs-reviewer"
TESTS_REVIEWER = "tests-reviewer"
LOGIC_REVIEWER = "logic-reviewer"
SECURITY_REVIEWER = "security-reviewer"
PERFORMANCE_REVIEWER = "performance-reviewer"
STYLE_REVIEWER = "style-reviewer"
DRIFT_REVIEWER = "drift-reviewer"
SCALING_REVIEWER = "scaling-reviewer"
KNOWLEDGE_REVIEWER = "knowledge-reviewer"
PROVER = "prover"
OVERVIEW_WRITER = "overview-writer"
HABITAT_BUILDER = "habitat-builder"
LESSONS_WRITER = "lessons-writer"
SCENARIO_WRITER = "scenario-writer"
ARBITER = "arbiter"

LENS_REVIEWERS = (
    FIT_REVIEWER,
    BUGS_REVIEWER,
    TESTS_REVIEWER,
    LOGIC_REVIEWER,
    SECURITY_REVIEWER,
    PERFORMANCE_REVIEWER,
)

SUPER_LENS_REVIEWERS = (STYLE_REVIEWER, DRIFT_REVIEWER, SCALING_REVIEWER)

KNOWLEDGE_REVIEWERS = (KNOWLEDGE_REVIEWER,)

PINNED_ROLE_NAMES = (PLANNER, EXPERIMENTER, CODER, REVIEWER)

BUILT_IN_ROLE_NAMES = (
    *PINNED_ROLE_NAMES,
    *LENS_REVIEWERS,
    *SUPER_LENS_REVIEWERS,
    *KNOWLEDGE_REVIEWERS,
    PROVER,
    LESSONS_WRITER,
    OVERVIEW_WRITER,
    HABITAT_BUILDER,
    SCENARIO_WRITER,
    ARBITER,
)

REVIEW_ROLES = frozenset(
    {REVIEWER, *LENS_REVIEWERS, *SUPER_LENS_REVIEWERS, *KNOWLEDGE_REVIEWERS, PROVER}
)


BusyLane = str


TaskOrigin = str

MANUAL_ORIGIN = "manual"
PLANNER_ORIGIN = "planner"
REVIEW_ORIGIN = "review"
HABITAT_ORIGIN = "habitat"
PAIRED_ORIGIN = "paired"
APPEAL_ORIGIN = "appeal"
SCENARIO_ORIGIN = "scenarios"
SCENARIO_FIX_ORIGIN = "scenario-fix"


BackgroundSetState = str

BACKGROUND_RUNNING = "running"
BACKGROUND_WAITING = "waiting"
BACKGROUND_NOT_IN_USE = "not_in_use"
BACKGROUND_OFF = "off"
BACKGROUND_FINISHED = "finished"
BACKGROUND_BROKEN = "broken"
BACKGROUND_CANCELLED = "cancelled"
BACKGROUND_NOT_READY = "not_ready"
BACKGROUND_RESTING = "resting"


FindingOutcome = str

UNDECIDED_OUTCOME = "undecided"
FILED_OUTCOME = "filed"
MERGED_OUTCOME = "merged"
DISMISSED_OUTCOME = "dismissed"
UNANSWERED_OUTCOME = "unanswered"
FIXED_OUTCOME = "fixed"
GIVEN_UP_OUTCOME = "given_up"
VERIFIED_OUTCOME = "verified"
REOPENED_OUTCOME = "reopened"


FindingKind = str

UNHANDLED_FAILURE_KIND = "unhandled_failure"
UNTESTED_WIRING_KIND = "untested_wiring"
MISPLACED_RULE_KIND = "misplaced_rule"
MISSED_USER_KIND = "missed_user"
STALE_DOCS_KIND = "stale_docs"
WEAK_TEST_KIND = "weak_test"
DUPLICATE_RULE_KIND = "duplicate_rule"
UNCHECKED_INPUT_KIND = "unchecked_input"
OTHER_KIND = "other"

FINDING_KINDS: tuple[str, ...] = (
    UNHANDLED_FAILURE_KIND,
    UNTESTED_WIRING_KIND,
    MISPLACED_RULE_KIND,
    MISSED_USER_KIND,
    STALE_DOCS_KIND,
    WEAK_TEST_KIND,
    DUPLICATE_RULE_KIND,
    UNCHECKED_INPUT_KIND,
    OTHER_KIND,
)


ProofState = str

NOT_APPLICABLE_PROOF = "not_applicable"
PENDING_PROOF = "pending"
PROVEN_PROOF = "proven"
UNPROVEN_PROOF = "unproven"

PROOF_STATES: tuple[str, ...] = (
    NOT_APPLICABLE_PROOF,
    PENDING_PROOF,
    PROVEN_PROOF,
    UNPROVEN_PROOF,
)


ProofKindName = str

TEST_PROOF: Final = "test"
RULE_PROOF: Final = "rule"


PauseReason = str

PAUSED_FOR_USAGE_LIMIT = "usage_limit"
PAUSED_FOR_API_UNAVAILABLE = "api_unavailable"
PAUSED_FOR_HABITAT = "habitat"


WaitingWork = str

COMMAND_WORK = "command"


ScenarioAuthor = str

PLANNER_SCENARIO_AUTHOR: Final = "planner"
WRITER_SCENARIO_AUTHOR: Final = SCENARIO_WRITER


ScenarioApprovalName = str

DRAFT_SCENARIO: Final = "draft"
APPROVED_SCENARIO: Final = "approved"


ScenarioApprover = str

OWNER_APPROVAL: Final = "owner"
STANDING_APPROVAL: Final = "standing"


ScenarioStatusName = str

WAITING_SCENARIO: Final = "waiting"
FAILING_SCENARIO: Final = "failing"
PASSING_SCENARIO: Final = "passing"
DISPUTED_SCENARIO: Final = "disputed"
RETIRED_SCENARIO: Final = "retired"


ScenarioVerdictName = str

CODE_VERDICT: Final = "code"
SCENARIO_VERDICT: Final = "scenario"
UNCLEAR_VERDICT: Final = "unclear"


UnrecordedReasonName = str

UNCONFIRMED_RUN: Final = "unconfirmed"
CHANGED_RUN: Final = "changed"
UNSAVED_RUN: Final = "unsaved"
KILLED_RUN: Final = "killed"
UNPREPARED_RUN: Final = "unprepared"
UNSTARTED_RUN: Final = "unstarted"
UNSENT_RUN: Final = "unsent"


PAIR_INTEGRATION = "pair-integration"


Disposition = str

HANDLED = "handled"
QUEUED_UNTIL_OWNED = "queued_until_owned"


AutoOutcome = str

AUTO_DONE = "done"
AUTO_PHASE_CAP = "phase_cap"
AUTO_NOTHING_LANDED = "nothing_landed"
AUTO_PLANNED_NOTHING = "planned_nothing"
AUTO_SCENARIOS_STUCK = "scenarios_stuck"
AUTO_PLANNER_FAILED = "planner_failed"


STARTUP_TASK = "startup"

PLAN_TASK = "plan"


CONTROL_PLANE_STREAM = "control_plane"

STREAMS = (CONTROL_PLANE_STREAM,)
