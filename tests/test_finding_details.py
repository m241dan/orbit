from dataclasses import replace
from datetime import UTC, datetime
from typing import get_args

import pytest

from orbit.agent.application.finding_details import FindingDetails, show_stored_finding
from orbit.agent.domain.finding_details import (
    FindingDetail,
    KeptFinding,
    KeptProof,
    find_proof_path,
    list_finding_details,
    list_pending_details,
    show_kept_finding,
)
from orbit.agent.domain.proofs import Proof, ProofKind
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.reviews import (
    MAX_PROOF_REASON_CHARACTERS,
    CommitReview,
    Finding,
    ProofState,
    ReviewGroup,
    ReviewJob,
    show_finding,
)
from orbit.protocol import (
    INTERNAL,
    INVALID,
    RULE_PROOF,
    TEST_PROOF,
    FindingProofState,
    FindingShown,
    ShowFinding,
)
from orbit.tracing import AttributeKey, SpanEventName, use_span
from orbit.wording import ELLIPSIS
from tests.agent_fakes import FakeStore
from tests.habitat_fakes import EventSpan

AT = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)
JOB = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))
TEST_FILE = "spec/bug-regression/test_parse.py"
VARIANT_FILE = "spec/bug-regression/test_parse_boundary.py"
VARIANT_TEXT = "def test_parse_boundary(): assert 'zebra-quartz-7' != ''\n"
DETAIL = FindingDetail("s1", "batch-1", "2", "F1", "parse() crashes.", "Proved by a test.")


def finding(proof: ProofState | None, note: str | None = None, **fields: object) -> Finding:
    found = Finding(id="F1", role="bugs-reviewer", title="Crash", body="Why.", severity="normal")
    return replace(found, proof=proof, proof_note=note, **fields)  # type: ignore[arg-type]


def proof(**fields: object) -> Proof:
    made = Proof(
        session_id="s1",
        batch="batch-1",
        finding="F1",
        commit="c1",
        kind="test",
        files={TEST_FILE: "def test_parse(): ...\n"},
        command=("pytest", TEST_FILE),
        place=None,
        note="",
        output="E   assert 2 == 3",
        at=AT,
    )
    return replace(made, **fields)  # type: ignore[arg-type]


def test_the_protocols_proof_kinds_are_the_domains() -> None:
    assert get_args(ProofKind) == (TEST_PROOF, RULE_PROOF)


@pytest.mark.parametrize("kind", ["test", "rule"])
def test_a_proven_finding_is_shown_with_what_proved_it_and_no_reason(kind: ProofKind) -> None:
    shown = show_finding(finding("proven", "Proved.", proof_kind=kind))

    assert (shown.proof_kind, shown.proof_reason) == (kind, None)


def test_an_unproven_finding_is_shown_with_its_note_as_its_reason_and_no_kind() -> None:
    shown = show_finding(finding("unproven", "The case can't happen.", proof_kind="test"))

    assert (shown.proof_kind, shown.proof_reason) == (None, "The case can't happen.")


def test_an_unproven_findings_long_reason_is_cut_to_200_characters() -> None:
    shown = show_finding(finding("unproven", "x" * 500))

    assert shown.proof_reason == "x" * (MAX_PROOF_REASON_CHARACTERS - 1) + ELLIPSIS
    assert MAX_PROOF_REASON_CHARACTERS == 200


@pytest.mark.parametrize("proof_state", ["pending", "not_applicable", None])
def test_a_finding_neither_proven_nor_unproven_is_shown_with_neither(
    proof_state: ProofState | None,
) -> None:
    shown = show_finding(finding(proof_state, "A note.", proof_kind="test"))

    assert (shown.proof_kind, shown.proof_reason) == (None, None)


def test_a_finding_shown_without_either_leaves_both_off_the_wire() -> None:
    dumped = show_finding(finding(None)).model_dump()

    assert "proof_kind" not in dumped
    assert "proof_reason" not in dumped


def test_a_groups_findings_reported_by_a_lens_task_are_listed_by_session_task_and_id() -> None:
    reported = replace(finding("unproven", "No."), reported_in="2")
    unreported = replace(finding(None), id="F2")
    group = ReviewGroup(job=JOB, findings=(reported, unreported))

    details = list_finding_details("s1", {"batch-1": group})

    assert details == {("s1", "2", "F1"): FindingDetail("s1", "batch-1", "2", "F1", "Why.", "No.")}


NOTED = replace(DETAIL, note="A new note.")
OTHER = replace(DETAIL, finding="F2")
PRUNED = replace(DETAIL, review="batch-0", task_id="1")


def keyed(*details: FindingDetail) -> dict[tuple[str, str, str], FindingDetail]:
    return {(d.session_id, d.task_id, d.finding): d for d in details}


@pytest.mark.parametrize(
    ("pending", "saved", "details", "expected"),
    [
        ((), (), (), ()),
        ((), (), (DETAIL,), (DETAIL,)),
        ((), (DETAIL, OTHER), (DETAIL, OTHER), ()),
        ((), (DETAIL, OTHER), (NOTED, OTHER), (NOTED,)),
        ((PRUNED,), (), (DETAIL,), (PRUNED, DETAIL)),
        ((PRUNED,), (replace(PRUNED, note=None),), (), (PRUNED,)),
        ((NOTED,), (DETAIL,), (), (NOTED,)),
        ((DETAIL,), (), (NOTED,), (NOTED,)),
        ((NOTED,), (DETAIL,), (DETAIL,), ()),
    ],
    ids=[
        "nothing",
        "a new detail",
        "nothing changed",
        "a changed note",
        "a pending detail whose group is gone, beside a new one",
        "a pending detail saved before at another value",
        "a pending changed note with no groups",
        "a pending detail superseded by a newer one",
        "a pending change reverted to what's saved",
    ],
)
def test_the_details_to_save_are_the_pending_and_current_ones_saved_differently_or_not_at_all(
    pending: tuple[FindingDetail, ...],
    saved: tuple[FindingDetail, ...],
    details: tuple[FindingDetail, ...],
    expected: tuple[FindingDetail, ...],
) -> None:
    next_pending = list_pending_details(keyed(*pending), keyed(*saved), keyed(*details))

    assert next_pending == keyed(*expected)


@pytest.mark.parametrize(
    ("files", "path"),
    [
        ((TEST_FILE,), TEST_FILE),
        (("spec/lint/no_sleep/flag.py", "spec/lint/no_sleep/accept.py"), "spec/lint/no_sleep"),
        ((), ""),
    ],
    ids=["one file", "a folder", "none"],
)
def test_a_proofs_path_is_its_one_file_or_the_folder_its_files_share(
    files: tuple[str, ...], path: str
) -> None:
    assert find_proof_path(files) == path


def test_a_kept_finding_is_shown_with_its_proof_and_whether_it_has_a_hidden_variant() -> None:
    kept = KeptProof(
        "rule", {"spec/lint/x/flag.py": "a", "spec/lint/x/accept.py": "b"}, ("lint",), "o", "landed"
    )

    shown = show_kept_finding(KeptFinding(DETAIL, replace(kept, hidden="with_hidden_variant")))

    assert shown == FindingShown(
        task_id="2",
        finding="F1",
        body="parse() crashes.",
        note="Proved by a test.",
        proof=FindingProofState(
            kind="rule",
            files={"spec/lint/x/flag.py": "a", "spec/lint/x/accept.py": "b"},
            command=("lint",),
            output="o",
            state="landed",
            path="spec/lint/x",
        ),
        hidden_variant=True,
    )


def test_a_kept_finding_without_a_proof_is_shown_with_none() -> None:
    shown = show_kept_finding(KeptFinding(DETAIL))

    assert (shown.proof, shown.hidden_variant) == (None, False)


def group_of(*findings: Finding) -> dict[str, ReviewGroup]:
    return {"batch-1": ReviewGroup(job=JOB, findings=findings)}


REPORTED = replace(finding(None), reported_in="2")


async def test_keeping_saves_only_what_changed_since_the_last_keep_in_one_write() -> None:
    store = FakeStore()
    details = FindingDetails(store, lambda: "s1")
    second = replace(REPORTED, id="F2", body="Another.")

    await details.keep(group_of(REPORTED))
    await details.keep(group_of(REPORTED, second))
    await details.keep(group_of(replace(REPORTED, proof="unproven", proof_note="No."), second))
    await details.keep(group_of(replace(REPORTED, proof="unproven", proof_note="No."), second))

    assert [[(d.finding, d.note) for d in write] for write in store.finding_detail_writes] == [
        [("F1", None)],
        [("F2", None)],
        [("F1", "No.")],
    ]


async def test_a_failed_keep_is_noted_on_the_span_and_tried_again_at_the_next() -> None:
    store = FakeStore()
    details = FindingDetails(store, lambda: "s1")
    store.finding_details_failure = "disk full"

    with use_span(EventSpan("review")) as span:
        await details.keep(group_of(REPORTED))
    store.finding_details_failure = None
    await details.keep(group_of(REPORTED))

    assert span.events == [
        (SpanEventName.FINDING_DETAILS_UNSAVED, {AttributeKey.ERROR_MESSAGE: "disk full"})
    ]
    assert [[d.finding for d in write] for write in store.finding_detail_writes] == [["F1"]]


async def test_a_pending_detail_superseded_by_a_newer_one_saves_the_newer() -> None:
    store = FakeStore()
    details = FindingDetails(store, lambda: "s1")
    store.finding_details_failure = "database is locked"

    await details.keep(group_of(replace(REPORTED, proof="pending", proof_note="Proving.")))
    store.finding_details_failure = None
    await details.keep(group_of(replace(REPORTED, proof="unproven", proof_note="No.")))

    assert [[d.note for d in write] for write in store.finding_detail_writes] == [["No."]]


async def test_keeping_after_a_session_switch_saves_the_new_sessions_details() -> None:
    store, session = FakeStore(), ["s1"]
    details = FindingDetails(store, lambda: session[0])

    await details.keep(group_of(REPORTED))
    session[0] = "s2"
    await details.keep(group_of(REPORTED))

    assert sorted(store.finding_details) == [("s1", "2", "F1"), ("s2", "2", "F1")]


async def test_showing_a_kept_finding_gives_its_newest_proof_without_its_variants_files() -> None:
    store = FakeStore()
    store.finding_details[("s1", "2", "F1")] = DETAIL
    await store.save_proof(proof(output="first"))
    await store.save_proof(proof(output="newest", hidden={VARIANT_FILE: VARIANT_TEXT}))
    await store.save_proof(proof(finding="F2", output="another finding's"))

    shown = await show_stored_finding(store, "s1", ShowFinding(task_id="2", finding="F1"))

    assert shown.proof is not None
    assert (shown.proof.output, shown.proof.path, shown.hidden_variant) == (
        "newest",
        TEST_FILE,
        True,
    )
    assert "zebra-quartz-7" not in shown.model_dump_json()
    assert "test_parse_boundary" not in shown.model_dump_json()


async def test_a_finding_the_store_keeps_nothing_of_is_refused_as_invalid() -> None:
    with pytest.raises(Refused) as refused:
        await show_stored_finding(FakeStore(), "s1", ShowFinding(task_id="2", finding="F9"))

    assert (refused.value.code, str(refused.value)) == (INVALID, "No finding F9 of task 2.")


async def test_a_finding_the_store_cant_read_is_refused_as_internal() -> None:
    store = FakeStore()
    store.finding_read_failure = "database is locked"

    with pytest.raises(Refused) as refused:
        await show_stored_finding(store, "s1", ShowFinding(task_id="2", finding="F1"))

    assert (refused.value.code, str(refused.value)) == (
        INTERNAL,
        "Orbit couldn't read finding F1 of task 2: database is locked",
    )
