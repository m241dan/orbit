import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from typing import Final, Literal

from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.roles import RoleAvailability
from orbit.agent.domain.scenarios import (
    LATE_SCENARIO,
    LISTED_SCENARIO,
    MAX_WRITE_ATTEMPTS,
    ON_TIME_SCENARIO,
    UNLISTED_SCENARIO,
    UNWRITTEN_SCENARIO,
    ScenarioListing,
    ScenarioRefused,
    StoredScenario,
    approve_draft,
    is_retired,
)
from orbit.protocol import (
    APPROVED_SCENARIO,
    OWNER_APPROVAL,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    UNSETTLED_STATUSES,
    ScenarioApprover,
    TaskState,
    extract_title,
)
from orbit.protocol.scenarios import name_scenario

PLAN_RECORD = re.compile(r"docs/plans/[0-9]{5}-[A-Za-z0-9-]+\.md")
PLAN_FRONT_MATTER = re.compile(
    r"^---[ \t]*\n(?:(?!---)[^\n]*\n)*?type:[ \t]*plan[ \t]*\n", re.MULTILINE
)
NO_PLAN_RECORD = (
    "No plan record is named; read docs/plans/index.md for the plan these tasks belong to."
)
NO_SCENARIO_LINES = (
    "No scenario line names these tasks yet; list_scenarios shows any proposed since."
)
NEEDS_REMINDER = (
    "Name in each scenario's needs the ids of the tasks above that deliver it; their prompts"
    " aren't yours to read."
)

HARNESS_ERROR = (
    "Its run couldn't start, so Orbit counts it as a harness error, not a failure of the code."
)

PROOF_SCENARIO_ASK = (
    "If the bug is behaviour a declared interface shows, propose one scenario for it with"
    " propose_scenario, needs naming task {task}, then write and save it. Use different values"
    " from the proof, drawn from ORBIT_SCENARIO_SEED, since agents can read the proof. If it"
    " isn't behaviour a declared interface shows, propose nothing."
)

REPAIRS_STOPPED = f"Orbit stopped repairing it after {MAX_WRITE_ATTEMPTS} tries to write it."
INTERFACE_CHANGE: Final = "Interface changed:"
REPAIR_HEAD_PREFIX: Final = "Repair hidden scenario "

type RepairNext = Literal["queue", "going", "capped", "no_writer"]


def is_background_task(task: TaskState) -> bool:
    return task.task.role == SCENARIO_WRITER


@dataclass(frozen=True)
class HeldPlan:
    """What the session holds of a phase's plan when the phase is queued: the texts of the
    plan ``records`` its tasks write, the record ``paths`` they name, and the scenario ``lines``
    proposed for them."""

    records: tuple[str, ...]
    paths: tuple[str, ...]
    lines: tuple[StoredScenario, ...]


def find_plan_records(prompts: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(path for prompt in prompts for path in PLAN_RECORD.findall(prompt)))


def find_plan_texts(prompts: Sequence[str]) -> tuple[str, ...]:
    """The plan records' texts the ``prompts`` carry, each from its ``type: plan`` front matter
    to the end of its prompt, as the task writing a record carries it."""
    found = (PLAN_FRONT_MATTER.search(prompt) for prompt in prompts)
    return tuple(dict.fromkeys(match.string[match.start() :].strip() for match in found if match))


def find_phase_lines(
    scenarios: Sequence[StoredScenario], task_ids: Collection[str]
) -> tuple[StoredScenario, ...]:
    return tuple(
        stored
        for stored in scenarios
        if not is_retired(stored) and any(need in task_ids for need in stored.scenario.needs)
    )


def approve_line(
    stored: StoredScenario,
    tasks: Sequence[TaskState],
    opening: Collection[str],
    approved_by: ScenarioApprover = OWNER_APPROVAL,
) -> StoredScenario | ScenarioRefused:
    """``stored`` approved by ``approved_by`` as :func:`approve_draft` approves it, its listing
    decided as it's approved by :func:`decide_listing` over ``tasks`` and the ``opening``
    phase's tasks; an approved line is left as it is."""
    approved = approve_draft(stored, approved_by)
    if not isinstance(approved, StoredScenario) or approved == stored:
        return approved
    return _decide_line(approved, tasks, opening)


def decide_undecided_lines(
    scenarios: Sequence[StoredScenario], tasks: Sequence[TaskState], opening: Collection[str]
) -> tuple[StoredScenario, ...]:
    """The approved lines of ``scenarios`` still unlisted, approved before their listing was
    decided as they were approved, each with the listing :func:`decide_listing` gives it over
    ``tasks`` and the ``opening`` phase's tasks."""
    return tuple(
        _decide_line(stored, tasks, opening) for stored in scenarios if _is_undecided(stored)
    )


def _is_undecided(stored: StoredScenario) -> bool:
    scenario = stored.scenario
    return scenario.approval == APPROVED_SCENARIO and scenario.listing == UNLISTED_SCENARIO


def _decide_line(
    stored: StoredScenario, tasks: Sequence[TaskState], opening: Collection[str]
) -> StoredScenario:
    listing = decide_listing(stored, tasks, opening)
    return replace(stored, scenario=replace(stored.scenario, listing=listing))


def decide_listing(
    stored: StoredScenario, tasks: Sequence[TaskState], opening: Collection[str]
) -> ScenarioListing:
    """The listing ``stored`` takes as it's approved: late when no phase's writer will list it,
    every need a task of ``tasks`` already queued, none among the ``opening`` phase's tasks,
    whose writer lists it, and no writer's task of ``tasks`` listing it, and on time, left to
    its phase's writer, otherwise; a line marked listed stays so."""
    if stored.scenario.listing == LISTED_SCENARIO:
        return LISTED_SCENARIO
    is_late = (
        _is_awaiting_writer(stored)
        and _has_needs_queued(stored, tasks, opening)
        and not _is_listed(stored, tasks)
    )
    return LATE_SCENARIO if is_late else ON_TIME_SCENARIO


def _has_needs_queued(
    stored: StoredScenario, tasks: Sequence[TaskState], opening: Collection[str]
) -> bool:
    queued = frozenset(state.id for state in tasks if state.status != "draft")
    needs = frozenset(stored.scenario.needs)
    return needs <= queued and needs.isdisjoint(opening)


def find_late_lines(
    scenarios: Sequence[StoredScenario], tasks: Sequence[TaskState]
) -> tuple[StoredScenario, ...]:
    """The lines of ``scenarios`` found late as they were approved that still wait for a
    writer: approved, live and never written, and no writer's task of ``tasks`` carrying them
    yet."""
    return tuple(stored for stored in scenarios if _is_late(stored, tasks))


def _is_late(stored: StoredScenario, tasks: Sequence[TaskState]) -> bool:
    return (
        stored.scenario.listing == LATE_SCENARIO
        and _is_awaiting_writer(stored)
        and not _is_listed(stored, tasks)
    )


def _is_listed(stored: StoredScenario, tasks: Sequence[TaskState]) -> bool:
    return any(is_listing_line(state, stored.id) for state in tasks)


def _is_awaiting_writer(stored: StoredScenario) -> bool:
    scenario = stored.scenario
    return (
        scenario.approval == APPROVED_SCENARIO
        and not is_retired(stored)
        and scenario.writing == UNWRITTEN_SCENARIO
        and scenario.write_attempts == 0
    )


def find_unmarked_lines(
    scenarios: Sequence[StoredScenario], tasks: Sequence[TaskState]
) -> tuple[StoredScenario, ...]:
    """The lines of ``scenarios`` a writer's task of ``tasks`` lists that aren't marked listed
    yet."""
    return tuple(
        stored
        for stored in scenarios
        if stored.scenario.listing != LISTED_SCENARIO and _is_listed(stored, tasks)
    )


def word_lines_unmarked(reason: str) -> str:
    return (
        "Orbit couldn't record which scenario lines a writer's task lists, so they're queued"
        f" again if that task is removed: {reason}"
    )


def word_listings_undecided(reason: str) -> str:
    return (
        "Orbit couldn't record which scenario lines approved before an upgrade are late, so"
        f" they're decided again when the session's scenarios are next read: {reason}"
    )


def list_affected_scenarios(
    scenarios: Sequence[StoredScenario], task_id: str
) -> tuple[StoredScenario, ...]:
    return find_phase_lines(scenarios, (task_id,))


def find_interface_changes(summary: str) -> tuple[str, ...]:
    """What each line of ``summary`` that starts with :data:`INTERFACE_CHANGE`, after any
    leading spaces, says changed; a line saying nothing after it is left out."""
    return tuple(
        change
        for line in summary.splitlines()
        if (stripped := line.lstrip()).startswith(INTERFACE_CHANGE)
        and (change := stripped.removeprefix(INTERFACE_CHANGE).strip())
    )


def word_phase_title(phase: int) -> str:
    return f"Write the hidden scenarios of phase {phase}"


def word_late_title(lines: Sequence[StoredScenario]) -> str:
    return f"Write hidden scenarios {', '.join(name_scenario(stored.id) for stored in lines)}"


def word_writer_prompt(title: str, tasks: Sequence[tuple[str, str]], plan: HeldPlan) -> str:
    """The scenario writer's prompt under ``title``, for the ``tasks`` its lines need, as ids and
    titles, carrying the requirements and scenario lines of ``plan``; it never carries a task's
    prompt nor a scenario's files."""
    return "\n\n".join(
        (
            title,
            _word_plan(plan),
            _word_lines(plan.lines),
            _word_tasks(tasks),
            NEEDS_REMINDER,
        )
    )


def _word_plan(plan: HeldPlan) -> str:
    if plan.records:
        return "\n\n".join(("The plan's requirements, as its record reads:", *plan.records))
    return word_plan_paths(plan.paths)


def word_plan_paths(paths: Sequence[str]) -> str:
    if not paths:
        return NO_PLAN_RECORD
    return "\n".join(("Read the plan records:", *(f"- {path}" for path in paths)))


def _word_lines(lines: Sequence[StoredScenario]) -> str:
    if not lines:
        return NO_SCENARIO_LINES
    return "\n".join(("The plan's scenario lines:", *map(_word_line, lines)))


def _word_line(stored: StoredScenario) -> str:
    scenario = stored.scenario
    needs = ", ".join(scenario.needs)
    return f"{_word_line_head(stored.id)} {scenario.title}: {scenario.sentence} (needs {needs})"


def _word_line_head(scenario_id: int) -> str:
    return f"- {name_scenario(scenario_id)}:"


def is_listing_line(state: TaskState, scenario_id: int) -> bool:
    """Whether ``state`` is a writer's task, in any status and not a repair, queued to list the
    line ``scenario_id``: its prompt lists it, and its ``scenarios``, unless saved before they
    were kept, hold it. A scenario the task proposed joins its ``scenarios`` but never its
    prompt, so the task doesn't list it."""
    if state.task.role != SCENARIO_WRITER or _is_repair(state):
        return False
    head = _word_line_head(scenario_id)
    is_queued = any(line.startswith(head) for line in state.task.prompt.splitlines())
    return is_queued and (not state.scenarios or scenario_id in state.scenarios)


def is_on_scenario(state: TaskState, scenario_id: int, head: str) -> bool:
    """Whether ``state`` works on the scenario ``scenario_id``: the first of its ``scenarios``,
    the one it was queued for, before any it proposed, or, for a task saved before they were
    kept, as its title starting with ``head`` says."""
    if state.scenarios:
        return state.scenarios[0] == scenario_id
    return extract_title(state.task.prompt).startswith(head)


def _word_tasks(tasks: Sequence[tuple[str, str]]) -> str:
    return "\n".join(("The phase's tasks:", *(f"- {task_id}: {title}" for task_id, title in tasks)))


def decide_repair(
    stored: StoredScenario, tasks: Sequence[TaskState], writer: RoleAvailability
) -> RepairNext:
    """Whether ``stored`` queues a writer to repair it: not once it has taken
    :data:`MAX_WRITE_ATTEMPTS` writes, nor while the ``writer`` role is missing or disabled, nor
    while one of ``tasks`` repairs it."""
    if stored.scenario.write_attempts >= MAX_WRITE_ATTEMPTS:
        return "capped"
    if writer == "missing":
        return "no_writer"
    going = any(is_repairing(state, stored.id) for state in tasks)
    return "going" if going else "queue"


def is_repairing(state: TaskState, scenario_id: int) -> bool:
    """Whether ``state`` is a writer's task, pending or running, repairing ``scenario_id``; a
    repair is told from a phase's writer by its title's :data:`REPAIR_HEAD_PREFIX`."""
    return (
        state.task.role == SCENARIO_WRITER
        and state.origin == SCENARIO_ORIGIN
        and state.status in UNSETTLED_STATUSES
        and _is_repair(state)
        and is_on_scenario(state, scenario_id, _word_repair_head(scenario_id))
    )


def _is_repair(state: TaskState) -> bool:
    return extract_title(state.task.prompt).startswith(REPAIR_HEAD_PREFIX)


def _word_repair_head(scenario_id: int) -> str:
    return f"{REPAIR_HEAD_PREFIX}{name_scenario(scenario_id)}:"


def word_scenario_repair(stored: StoredScenario) -> str:
    """The writer's prompt to repair ``stored``, whose run couldn't start; it never carries the
    scenario's files nor its output."""
    return _word_repair(stored, HARNESS_ERROR)


def word_disputed_repair(stored: StoredScenario, words: str) -> str:
    """The writer's prompt to repair ``stored``, which the arbiter found wrong in ``words``,
    checked to repeat none of its files or output."""
    return _word_repair(stored, f"The arbiter found the scenario wrong: {words}")


def _word_repair(stored: StoredScenario, cause: str) -> str:
    scenario = stored.scenario
    return "\n\n".join(
        (
            f"{_word_repair_head(stored.id)} {scenario.title}",
            f"{cause} Call read_scenario with id {stored.id} for its files, command and last"
            " output, fix them, and call save_scenario again.",
            f"Sentence: {scenario.sentence}",
            f"Interface: {scenario.interface}",
        )
    )


def word_interface_repair(stored: StoredScenario, task_id: str, changes: Sequence[str]) -> str:
    """The writer's prompt to check ``stored`` against the declared interface the task
    ``task_id`` said it changed in ``changes``; it carries only those, the scenario's id, title
    and sentence, never its files nor its output."""
    scenario = stored.scenario
    name = name_scenario(stored.id)
    said = "; ".join(change.rstrip(".") for change in changes)
    return "\n\n".join(
        (
            f"{_word_repair_head(stored.id)} {scenario.title}",
            f"Task {task_id} changed a declared interface this scenario may call: {said}. Check"
            f" that {name} still binds to the declared interface, and save it again. Call"
            f" read_scenario with id {stored.id} for its files and command.",
            f"Sentence: {scenario.sentence}",
        )
    )


def word_repair_capped(stored: StoredScenario) -> str:
    return (
        f"{name_scenario(stored.id)} couldn't run after {MAX_WRITE_ATTEMPTS} tries to write it,"
        f" so Orbit has stopped repairing it: {stored.scenario.title}."
    )


def is_starting_scenario(
    proof: Proof,
    finding_title: str,
    scenarios: Sequence[StoredScenario],
    tasks: Sequence[TaskState],
) -> bool:
    """Whether the confirmed ``proof`` of a finding titled ``finding_title``, just given its fix
    task, starts a writer's task: only a test proof does, in a session holding a scenario that
    isn't retired, while none of ``tasks`` is a writer's, pending or running, started from the
    same finding."""
    title = word_proof_scenario_title(proof.finding, finding_title)
    return (
        proof.kind == "test"
        and any(not is_retired(stored) for stored in scenarios)
        and not any(_is_starting_from(state, title) for state in tasks)
    )


def _is_starting_from(state: TaskState, title: str) -> bool:
    return (
        state.task.role == SCENARIO_WRITER
        and state.origin == SCENARIO_ORIGIN
        and state.status in UNSETTLED_STATUSES
        and extract_title(state.task.prompt) == title
    )


def word_proof_scenario_title(finding: str, finding_title: str) -> str:
    return f"Start a hidden scenario from finding {finding}: {finding_title}"


def word_proof_scenario(
    finding: str,
    finding_title: str,
    finding_body: str,
    proof_paths: Sequence[str],
    fix_task_id: str,
) -> str:
    """The writer's prompt to start a hidden scenario from ``finding``, whose proof's visible
    test lies at ``proof_paths`` and whose fix is task ``fix_task_id``; it names the proof's
    paths but carries none of its files, and never its hidden variant's."""
    parts = (
        word_proof_scenario_title(finding, finding_title),
        finding_body.strip(),
        f"The proof's visible test: {', '.join(proof_paths)}",
        f"The fix task: {fix_task_id}",
        PROOF_SCENARIO_ASK.format(task=fix_task_id),
    )
    return "\n\n".join(part for part in parts if part)


def word_proof_scenarios_unread(task_id: str, error: str) -> str:
    return (
        f"Orbit couldn't read the proofs given task {task_id}, so it starts no hidden scenario"
        f" from them: {error}"
    )
