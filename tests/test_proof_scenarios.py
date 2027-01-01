from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from orbit.agent.application.carried_proofs import ProofStore, ProofStoreSite
from orbit.agent.application.scenario_writing import ProofScenarios, ScenarioWriting
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proofs import Proof
from orbit.agent.domain.reviews import Finding
from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_writing import (
    is_starting_scenario,
    word_proof_scenario,
    word_proof_scenarios_unread,
)
from orbit.agent.domain.scenarios import ScenarioStatus, StoredScenario
from orbit.execution.pending import PendingWrites
from orbit.protocol import (
    CODER,
    OTHER_KIND,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    Event,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from orbit.tracing import use_span
from tests.agent_fakes import ROLES, FakeHalt, FakeStore
from tests.habitat_fakes import EventSpan
from tests.scenario_helpers import SCENARIO

READS = ["docs/plans/00112-feature-hidden-scenarios.md"]

MARKER = "obsidian-heron-5512"
SESSION = "session-1"
BATCH = "batch-3"
TEST_FILE = "spec/bug-regression/test_parse.py"
HIDDEN_FILE = "spec/bug-regression/test_parse_hidden.py"
PROOF = Proof(
    session_id=SESSION,
    batch=BATCH,
    finding="F2",
    commit="c0ffee",
    kind="test",
    files={TEST_FILE: "def test_parse():\n    assert parse('') == 3\n"},
    command=("uv", "run", "pytest", TEST_FILE),
    place=None,
    note="The empty line.",
    output="1 failed",
    at=datetime(2026, 12, 29, 9, tzinfo=UTC),
    hidden={HIDDEN_FILE: f"def test_parse():\n    assert parse('{MARKER}') == 3\n"},
)
FINDING = Finding(
    id="F2",
    role="bugs-reviewer",
    title="Crash on empty input",
    body="Parsing an empty line raises.",
    severity="blocking",
    kind=OTHER_KIND,
    proof="proven",
)
TITLE = "Start a hidden scenario from finding F2: Crash on empty input"
ASK = (
    "If the bug is behaviour a declared interface shows, propose one scenario for it with"
    " propose_scenario, needs naming task 9, then write and save it. Use different values from"
    " the proof, drawn from ORBIT_SCENARIO_SEED, since agents can read the proof. If it isn't"
    " behaviour a declared interface shows, propose nothing."
)


def stored_scenario(status: ScenarioStatus = "waiting") -> StoredScenario:
    return StoredScenario(1, replace(SCENARIO, session_id=SESSION, status=status))


def writer_state(title: str, status: TaskStatus, role: str = SCENARIO_WRITER) -> TaskState:
    task = TaskSpec(prompt=f"{title}\n\nWrite it.", role=role)
    return TaskState(id="12", task=task, status=status, origin=SCENARIO_ORIGIN)


def test_the_prompt_carries_the_finding_the_proofs_paths_and_the_fix_task() -> None:
    prompt = word_proof_scenario("F2", FINDING.title, FINDING.body, (TEST_FILE,), "9")

    assert prompt == (
        f"{TITLE}\n\n"
        "Parsing an empty line raises.\n\n"
        f"The proof's visible test: {TEST_FILE}\n\n"
        "The fix task: 9\n\n"
        f"{ASK}"
    )


def test_a_finding_without_a_body_leaves_it_out_of_the_prompt() -> None:
    prompt = word_proof_scenario("F2", FINDING.title, "  ", (TEST_FILE, "spec/b.py"), "9")

    assert prompt.split("\n\n")[:2] == [TITLE, f"The proof's visible test: {TEST_FILE}, spec/b.py"]


@pytest.mark.parametrize(
    ("proof", "scenarios", "tasks", "starting"),
    [
        (PROOF, (stored_scenario(),), (), True),
        (replace(PROOF, kind="rule"), (stored_scenario(),), (), False),
        (PROOF, (), (), False),
        (PROOF, (stored_scenario("retired"),), (), False),
        (PROOF, (stored_scenario("retired"), stored_scenario("passing")), (), True),
        (PROOF, (stored_scenario(),), (writer_state(TITLE, "pending"),), False),
        (PROOF, (stored_scenario(),), (writer_state(TITLE, "running"),), False),
        (PROOF, (stored_scenario(),), (writer_state(TITLE, "completed"),), True),
        (PROOF, (stored_scenario(),), (writer_state(TITLE, "pending", CODER),), True),
        (
            PROOF,
            (stored_scenario(),),
            (writer_state("Start a hidden scenario from finding F2: Slow", "pending"),),
            True,
        ),
    ],
    ids=[
        "a test proof",
        "a rule proof",
        "no scenarios",
        "only retired scenarios",
        "one scenario not retired",
        "a writer pending for the finding",
        "a writer running for the finding",
        "a writer done for the finding",
        "a coder's task so titled",
        "another finding's writer",
    ],
)
def test_a_proof_starts_a_scenario_only_when_every_condition_holds(
    proof: Proof,
    scenarios: Sequence[StoredScenario],
    tasks: Sequence[TaskState],
    starting: bool,
) -> None:
    assert is_starting_scenario(proof, FINDING.title, scenarios, tasks) is starting


def with_writer(**fields: object) -> dict[str, Role]:
    return {**ROLES, SCENARIO_WRITER: ROLES[SCENARIO_WRITER].model_copy(update=fields)}


class Filing:
    """A session whose proofs, kept in a fake store, start hidden scenarios through a writer
    with ``roles``, among ``scenarios``, finding their findings in ``findings``."""

    def __init__(
        self,
        roles: Mapping[str, Role] = ROLES,
        scenarios: Sequence[StoredScenario] = (stored_scenario(),),
        findings: Sequence[Finding] = (FINDING,),
    ) -> None:
        self.store = FakeStore()
        self.board = TaskBoard()
        self.events: list[Event] = []
        self.kicked: list[str] = []
        tasks = Tasks(self.board, self.publish)
        writing = ScenarioWriting(tasks, lambda: roles, self.kicked.append, lambda: scenarios)
        heard = ProofScenarios(writing, self.store.list_task_proofs, self.find_finding)
        self._findings = findings
        site = ProofStoreSite(
            self.store,
            FakeHalt(),
            lambda: PROOF.at,
            lambda: SESSION,
            PendingWrites[str](),
            heard.hear_given,
        )
        self.proofs = ProofStore(site)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    def find_finding(self, batch: str, finding_id: str) -> Finding | None:
        found = (each for each in self._findings if batch == BATCH and each.id == finding_id)
        return next(found, None)

    async def file(self, proof: Proof = PROOF, task_id: str = "9") -> None:
        await self.store.save_proof(proof)
        await self.proofs.give_task(BATCH, (proof.finding,), task_id)

    @property
    def writers(self) -> list[TaskState]:
        return [state for state in self.board.tasks if state.task.role == SCENARIO_WRITER]


async def test_a_test_proof_given_its_fix_task_queues_one_writer_naming_it_and_the_proof() -> None:
    filing = Filing()

    await filing.file()

    [writer] = filing.writers
    assert (writer.origin, writer.status) == (SCENARIO_ORIGIN, "pending")
    assert writer.task.prompt.startswith(f"{TITLE}\n\n")
    assert "needs naming task 9" in writer.task.prompt
    assert TEST_FILE in writer.task.prompt
    assert filing.kicked == [SCENARIO_WRITER]
    assert writer.scenarios == ()


async def test_nothing_of_the_proofs_hidden_variant_reaches_a_prompt_title_or_event() -> None:
    filing = Filing()

    await filing.file()

    [writer] = filing.writers
    assert filing.events
    assert all(MARKER not in repr(event) for event in filing.events)
    assert HIDDEN_FILE not in writer.task.prompt
    assert MARKER not in writer.task.prompt


async def test_a_rule_proof_queues_no_writer() -> None:
    filing = Filing()

    await filing.file(replace(PROOF, kind="rule", hidden={}))

    assert filing.writers == []


async def test_a_session_with_no_scenarios_queues_no_writer() -> None:
    filing = Filing(scenarios=())

    await filing.file()

    assert filing.writers == []


async def test_a_disabled_writer_queues_nothing() -> None:
    filing = Filing(roles=with_writer(enabled=False))

    await filing.file()

    assert filing.writers == []
    assert filing.kicked == []


async def test_a_missing_writer_role_queues_nothing() -> None:
    roles = {name: role for name, role in ROLES.items() if name != SCENARIO_WRITER}
    filing = Filing(roles=roles)

    await filing.file()

    assert filing.writers == []


async def test_a_second_filing_of_the_finding_while_its_writer_is_pending_queues_no_other() -> None:
    filing = Filing()

    await filing.file()
    await filing.file(task_id="10")

    assert len(filing.writers) == 1


async def test_a_finding_its_review_no_longer_holds_queues_no_writer() -> None:
    filing = Filing(findings=())

    await filing.file()

    assert filing.writers == []


async def test_proofs_of_other_findings_given_the_same_task_start_nothing_again() -> None:
    filing = Filing()
    await filing.file()
    filing.board.finish(filing.writers[0].id, "completed", PROOF.at)

    await filing.file(replace(PROOF, finding="F3", hidden={}))

    assert len(filing.writers) == 1


async def test_proofs_that_cant_be_read_queue_no_writer_and_are_noted_on_the_span() -> None:
    filing = Filing()
    filing.store.proof_task_read_failure = "database is locked"

    with use_span(EventSpan("request")) as span:
        await filing.file()

    assert filing.writers == []
    assert span.errors == [word_proof_scenarios_unread("9", "database is locked")]


PLAN_RECORD = Path(__file__).parent.parent / "docs" / "plans" / "00112-feature-hidden-scenarios.md"
LAST_DECISIONS = (
    "45. The arbiter shares the scenario lane, works in a throwaway copy without web access, and"
    " waits behind coders for memory.",
    "46. Which first failures await confirmation is kept only in memory; after a restart, the"
    " next landing runs them again.",
    "47. A scenario waiting on the owner's question is held as disputed until it's answered"
    " (`AnswerScenario`).",
    "48. Each scenario step gets a fresh seed, `ORBIT_SCENARIO_SEED`, and a confirmation run"
    " reuses the seed it confirms.",
    "49. A goal records every task it armed (`delivered`), which bumped the session format by"
    " one; auto stops with `scenarios_stuck` when an approved scenario of the goal can't get a"
    " result.",
    "50. A landed task's `Interface changed:` lines dispute the scenarios that need it and send"
    " each to its writer before it runs again.",
    "51. A confirmed test proof starts a scenario only in a session that already has scenarios.",
)


def test_the_hidden_scenarios_plan_record_is_done_and_holds_its_last_decisions() -> None:
    text = PLAN_RECORD.read_text()
    decided = text.split("## Decided for you", 1)[1].split("\n## ", 1)[0]

    assert "\nstatus: done\n" in text.split("---", 2)[1]
    assert decided.strip().splitlines()[-len(LAST_DECISIONS) :] == list(LAST_DECISIONS)
