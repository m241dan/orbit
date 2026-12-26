import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Literal

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, Merge
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.proofs import HiddenVariant, Proof
from orbit.agent.domain.turn_specs import ROLE_LABEL
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import CODER, ActivateSession, RunTasks, TaskSpec, TaskState, TurnEndReason
from tests.agent_fakes import (
    Call,
    FakeStore,
    FakeTree,
    board_of,
    checking,
    send,
    session_for,
)
from tests.habitat_fakes import (
    FakeBuildRuntime,
    FakeCheckouts,
    FakeSpecCopies,
    PlacedSteps,
    UnprovenAtBase,
)
from tests.habitat_hosts import LINT
from tests.habitat_path import LOCAL_MIRROR
from tests.merge_hold_helpers import Seen
from tests.session_builders import opened, saved, store_with
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

SESSION = "auth"
TEST_FILE = "spec/bug-regression/test_parse.py"
VARIANT_FILE = "spec/bug-regression/test_parse_boundary.py"
VARIANT_TEXT = "def test_parse_boundary():\n    assert parse('\\n\\n') == 4\n"
VARIANT_OUTPUT = f"FAILED {VARIANT_FILE}::test_parse_boundary - assert 3 == 4"
PROOF = Proof(
    session_id=SESSION,
    review="batch-1",
    finding="F1",
    commit="c1",
    kind="test",
    files={TEST_FILE: "def test_parse():\n    assert parse('') == 3\n"},
    command=("uv", "run", "pytest", "spec/bug-regression"),
    place=None,
    note="Why.",
    output="1 failed",
    at=datetime(2026, 3, 14, tzinfo=UTC),
    task="5",
    hidden={VARIANT_FILE: VARIANT_TEXT},
)
SPEC_COPY = "/state/checkouts/unregistered/spec-copy-1"
VARIANT_STEP = "Hidden variant of F1"
PROOF_STEP = "Proof F1 of batch-1"
FAILS = "A hidden variant of F1's proof fails: your fix may only handle the proof's own case."
SECRETS = (VARIANT_FILE, "test_parse_boundary", VARIANT_TEXT, "parse('\\n\\n')")


class VariantSteps(PlacedSteps):
    """Steps that pass, but for the hidden variant's run, which fails with its output naming its
    file while :attr:`broken` is set."""

    def __init__(self) -> None:
        super().__init__()
        self.broken = True

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        if step.name == VARIANT_STEP and self.broken:
            return StepFailed(VARIANT_OUTPUT, 1)
        return outcome


Base = Literal["unproven", "proven"]


class Fix:
    """A fix task ``5`` carrying ``proof``, its coder claiming done twice, the variant failing
    until its first claim; at the ``base`` the fix starts from, the proof fails or passes."""

    def __init__(self, proof: Proof = PROOF, base: Base = "unproven") -> None:
        self.proof = proof
        self.base = base
        self.runtime = FakeBuildRuntime()
        self.tree = FakeTree(Merge("merged"))
        self.checkouts = FakeCheckouts()
        self.spec_copies = FakeSpecCopies()
        self.steps = VariantSteps()
        self.traced = Traced()
        self.store: FakeStore = store_with(
            saved(SESSION, TaskState(id="5", task=TaskSpec(prompt="Fix the crash.")))
        )
        self.briefs: list[str] = []
        self.replies: list[str] = []
        self.seen: Seen | None = None
        self.mounted: list[str] = []
        self.puts: list[dict[str, str]] = []

    async def code(self, call: Call) -> TurnEndReason:
        self.briefs.append((await call("get_task")).text)
        self.replies.append((await call("complete_task", summary="Fixed")).text)
        self.steps.broken = False
        self.replies.append((await call("complete_task", summary="Fixed")).text)
        return "completed"

    async def run(self) -> None:
        await self.store.save_proof(self.proof)
        steps = UnprovenAtBase(self.steps) if self.base == "unproven" else self.steps
        session, _, _ = session_for(
            self.code,
            tree=self.tree,
            habitat_runtime=self.runtime,
            habitat_checkouts=HabitatCheckouts(self.checkouts, LOCAL_MIRROR, self.spec_copies),
            verification=checking((LINT,), steps),
            store=self.store,
            telemetry=self.traced.telemetry,
        )
        self.seen = Seen(session)
        await opened(session, ActivateSession(session=SESSION))
        await send(session, RunTasks())
        await eventually(lambda: board_of(session).get("5").status == "completed")
        mounts = session.agents.mounts
        assert mounts is not None
        copies = mounts._spec_copies
        assert isinstance(copies, FakeSpecCopies)
        self.mounted = [json.dumps(dict(spec.files)) for _, spec in copies.written]
        self.puts = [files for _, _, files in copies.puts]
        self.seen.close()
        await session.close()

    def specs(self) -> list[ContainerSpec]:
        return [spec for _, spec in self.runtime.started]

    def variant_specs(self) -> list[ContainerSpec]:
        return [spec for spec in self.specs() if self._binds_variant(spec)]

    def _binds_variant(self, spec: ContainerSpec) -> bool:
        copies = {directory for directory, _, _ in self.spec_copies.variants}
        return any(bind.source in copies for bind in spec.binds)


def assert_untold(text: str) -> None:
    assert all(secret not in text for secret in SECRETS), text


async def test_a_fix_passing_its_proof_but_not_its_variant_is_told_one_line_then_lands() -> None:
    fix = Fix()

    await fix.run()

    refused, passed = fix.replies
    assert FAILS in refused
    assert_untold(refused)
    assert VARIANT_OUTPUT not in refused
    assert "assert 3 == 4" not in refused
    assert FAILS not in passed
    assert [run.name for run in fix.steps.runs].count(VARIANT_STEP) >= 2


async def test_the_variant_runs_after_its_proof_and_before_the_task_checks() -> None:
    fix = Fix()

    await fix.run()

    names = [run.name for run in fix.steps.runs]
    first = names.index(VARIANT_STEP)
    assert names[first - 1] == PROOF_STEP
    assert names[first + 1 :].count(LINT.name) >= 1


async def test_the_variants_container_has_no_network_nor_test_podman_nor_variables() -> None:
    fix = Fix()

    await fix.run()

    sealed = fix.variant_specs()
    assert sealed
    assert {(spec.network, spec.test_access) for spec in sealed} == {("none", "none")}
    assert all(dict(spec.env) == {} for spec in sealed)
    assert all(ROLE_LABEL not in spec.labels for spec in sealed)


def list_sources(specs: list[ContainerSpec]) -> set[str]:
    return {bind.source for spec in specs for bind in spec.binds}


async def test_the_variants_files_are_bound_only_into_its_own_container() -> None:
    fix = Fix()

    await fix.run()

    copies = {directory for directory, _, _ in fix.spec_copies.variants}
    others = [spec for spec in fix.specs() if spec not in fix.variant_specs()]
    assert CODER in {spec.labels.get(ROLE_LABEL) for spec in others}
    assert list_sources(others) & copies == set()
    assert copies <= set(fix.checkouts.dropped)
    for mounted in fix.mounted:
        assert_untold(mounted)


async def test_the_variant_lies_over_orbits_copy_in_place_of_the_proofs_file() -> None:
    fix = Fix()

    await fix.run()

    expected = (SPEC_COPY, HiddenVariant("F1", "spec", PROOF.hidden, (TEST_FILE,)))
    written = [(source, variant) for _, source, variant in fix.spec_copies.variants]
    assert written
    assert all(each == expected for each in written)


def gather_told(fix: Fix) -> list[str]:
    assert fix.seen is not None
    return [
        *fix.briefs,
        *(event.model_dump_json() for event in fix.seen.events),
        *(json.dumps(files) for files in fix.puts),
        *(envelope.model_dump_json() for envelope in fix.store.logged),
    ]


def dump_spans(traced: Traced) -> list[str]:
    traced.close()
    spans = traced.exporter.get_finished_spans()
    return [
        json.dumps([dict(span.attributes or {}), *(dict(e.attributes or {}) for e in span.events)])
        for span in spans
    ]


async def test_the_variant_reaches_no_brief_event_span_or_landed_commit() -> None:
    fix = Fix()

    await fix.run()

    for text in (*gather_told(fix), *dump_spans(fix.traced)):
        assert_untold(text)
    assert fix.puts
    assert [files for files in fix.puts if VARIANT_FILE in files] == []


async def test_a_fix_whose_proof_passes_at_its_start_but_not_its_variant_runs_its_coder() -> None:
    fix = Fix(base="proven")

    await fix.run()

    refused, _ = fix.replies
    assert FAILS in refused
    assert [run.name for run in fix.steps.runs[:2]] == [PROOF_STEP, VARIANT_STEP]


async def test_a_proof_without_a_variant_runs_as_before() -> None:
    fix = Fix(replace(PROOF, hidden={}))

    await fix.run()

    assert VARIANT_STEP not in [run.name for run in fix.steps.runs]
    assert fix.spec_copies.variants == []
    assert all(FAILS not in reply for reply in fix.replies)
