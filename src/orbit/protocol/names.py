"""The protocol's names: its version, the default runtime, and the lanes, task checks, triggers,
roles, task origins, finding outcomes, pause reasons, dispositions, auto outcomes and
pseudo-tasks both sides refer to."""

PROTOCOL_VERSION = 6
"""The protocol's major version, which a ``Hello`` must name to be welcomed."""


DEFAULT_RUNTIME = "claude"
"""The runtime a message naming none means, such as a ``UsageChanged`` or an ``AgentEntry``
without a ``runtime``, or a session paused without a ``paused_runtime``: Claude, the only one
before messages named their runtime."""


WORK_LANE = "work"
PLANNER_LANE = "planner"
"""The lanes' names: task runs in the work lane, the planner's turns in its own."""


TASK_CHECKS = "task-checks"
"""The task checks' name: the steps in no set, which every task runs. No set takes the name,
and a trigger's ``checks`` naming it, which once ran them as the startup check, is refused as
removed."""


SUPER_REVIEW = "super-review"
"""The built-in trigger's name: a super review now. The super review's tasks, and those it
suggests, take its name as their origin."""

KNOWLEDGE_REVIEW = "knowledge-review"
"""The built-in trigger's name: a knowledge review of the docs bundle now."""

KNOWLEDGE_SWEEP = "knowledge-sweep"
"""The built-in trigger's name: a knowledge sweep of every concept and plan now."""

OVERVIEW = "overview"
"""The built-in trigger's name: the overview writer updating the project's overview now."""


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
OVERVIEW_WRITER = "overview-writer"
HABITAT_BUILDER = "habitat-builder"
"""The built-in roles' names."""

LENS_REVIEWERS = (
    FIT_REVIEWER,
    BUGS_REVIEWER,
    TESTS_REVIEWER,
    LOGIC_REVIEWER,
    SECURITY_REVIEWER,
    PERFORMANCE_REVIEWER,
)
"""The per-commit lens reviewers' names, in order: each reviews a landed commit through one
review lens, reporting findings for the ``reviewer``, the merge pass, to file."""

SUPER_LENS_REVIEWERS = (STYLE_REVIEWER, DRIFT_REVIEWER, SCALING_REVIEWER)
"""The super review's lens reviewers' names, in order: each reviews the whole codebase now and
then through one review lens, and the fixes of the findings it raised, reporting findings for
the merge pass to file."""

KNOWLEDGE_REVIEWERS = (KNOWLEDGE_REVIEWER,)
"""The knowledge reviews' lens reviewers' names: each reviews, every so many commits, whether the
docs bundle still says what the code does, reporting findings for the merge pass to file."""

PINNED_ROLE_NAMES = (PLANNER, EXPERIMENTER, CODER, REVIEWER)
"""The built-in roles with a pinned tab, in the order a frontend's tab strip shows them; a lens
reviewer's agents each get a tab of their own, as other roles' do."""

BUILT_IN_ROLE_NAMES = (
    *PINNED_ROLE_NAMES,
    *LENS_REVIEWERS,
    *SUPER_LENS_REVIEWERS,
    *KNOWLEDGE_REVIEWERS,
    OVERVIEW_WRITER,
    HABITAT_BUILDER,
)
"""The built-in roles' names, in order: those with a pinned tab, then the per-commit lens
reviewers, then the super review's, then the knowledge review's, then the overview writer, then
the habitat builder."""

REVIEW_ROLES = frozenset({REVIEWER, *LENS_REVIEWERS, *SUPER_LENS_REVIEWERS, *KNOWLEDGE_REVIEWERS})
"""The roles that review work rather than do it: the lens reviewers, per-commit, the super
review's and the knowledge review's, and the merge pass, whose tasks orbit queues as reviews in
the review lane."""


BusyLane = str
"""Where work runs, by name: the planner's turns in ``planner``, and tasks in their roles' lanes,
such as ``work``, where task runs start on the user's asking, and ``review``."""


TaskOrigin = str
"""Who queued a task: ``manual`` (the user), ``planner``, or the trigger that queued it, by
name, such as ``bugs-review``, ``merge-pass`` or ``super-review``, as the tasks a review
suggests take its trigger's name too."""

MANUAL_ORIGIN = "manual"
PLANNER_ORIGIN = "planner"
REVIEW_ORIGIN = "review"
HABITAT_ORIGIN = "habitat"
PAIRED_ORIGIN = "paired"
"""The task origins' names: the user, the planner, a batch's review, which no one task causes,
as its landing is raised, the habitat, whose builder's tasks orbit queues, and the other side of
a pair of tasks another workspace's planner proposed; the super review's is its trigger's,
:data:`SUPER_REVIEW`."""


FindingOutcome = str
"""What became of a finding: ``undecided``, none yet; ``filed`` as a task; ``merged`` into
another finding's task; ``dismissed``; ``unanswered``, left undecided by a merge pass that ended;
``fixed`` by its task landing; or ``given_up`` on by its task. A peer may send others."""

UNDECIDED_OUTCOME = "undecided"
FILED_OUTCOME = "filed"
MERGED_OUTCOME = "merged"
DISMISSED_OUTCOME = "dismissed"
UNANSWERED_OUTCOME = "unanswered"
FIXED_OUTCOME = "fixed"
GIVEN_UP_OUTCOME = "given_up"
"""The finding outcomes' names."""


PauseReason = str
"""Why a session's run waits to start again by itself: ``usage_limit``, Claude's usage limit
stopped it, ``api_unavailable``, Claude's API not answering did, or ``habitat``, a coder asked
for what the habitat lacks, and the run waits for the habitat to gain it; a peer may send
others."""

PAUSED_FOR_USAGE_LIMIT = "usage_limit"
PAUSED_FOR_API_UNAVAILABLE = "api_unavailable"
PAUSED_FOR_HABITAT = "habitat"
"""The pause reasons' names: Claude's usage limit, Claude's API not answering, and the habitat
lacking what a coder needs."""


PAIR_INTEGRATION = "pair-integration"
"""The reason of the hold on a paired task's landing, until its pair's integration check
passes: a :class:`~orbit.protocol.models.MergeHold` whose ``set`` is the pair's id. Unlike a
set's or a finding's, it holds only its pair's work, and no release lifts it."""


Disposition = str
"""What came of a command orbit accepted: ``handled``, it was handled; or ``queued_until_owned``,
it starts work this orbit queued to run once it owns the repository, as it's read-only or
taking ownership; a peer may send others."""

HANDLED = "handled"
QUEUED_UNTIL_OWNED = "queued_until_owned"
"""The dispositions' names: handled, and queued to run once this orbit owns the repository."""


AutoOutcome = str
"""How the planner's auto depth ended its goal: ``done``, as the planner said with
``finish_goal``, or stopped: at the ``phase_cap``, after phases in a row with no message from the
user, after a phase that landed nothing (``nothing_landed``), or after a wake-up turn that
``planned_nothing`` without saying the goal is done; a peer may send others."""

AUTO_DONE = "done"
AUTO_PHASE_CAP = "phase_cap"
AUTO_NOTHING_LANDED = "nothing_landed"
AUTO_PLANNED_NOTHING = "planned_nothing"
"""The auto outcomes' names: the goal done, and auto stopped at the phase cap, after a phase that
landed nothing, and after a wake-up turn that planned nothing."""


STARTUP_TASK = "startup"
"""The task the ``AgentStarted`` of a named set's run names, as the startup check's once did:
the base commit it checks; no task on the list has this id."""

PLAN_TASK = "plan"
"""The task the planner's ``AgentStarted`` names; it works on no task of the list."""


CONTROL_PLANE_STREAM = "control_plane"
"""The optional stream of the agents running across the workspaces and what turns have cost,
which ``Watch`` turns on."""

STREAMS = (CONTROL_PLANE_STREAM,)
"""The optional streams' names, which ``Watch`` chooses among."""
