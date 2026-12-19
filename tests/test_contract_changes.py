"""The rules of a working pair's contract changes: a coder's request read, worded and kept for
the planner, a ``revise_contract`` call read, whether it may revise, the version it makes or the
escalation it meets, and how each is said."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.contract_changes import (
    NO_CHANGE,
    NO_PAIR_ID,
    PAIR_ESCALATED,
    PAIR_NOT_LIVE,
    REQUEST_GONE,
    UNKNOWN_PAIR,
    ChangeRequest,
    Escalated,
    EscalationEnds,
    Revised,
    Revision,
    RevisionRefusal,
    SideEnd,
    SideStop,
    add_contract_change,
    check_requestable,
    check_revisable,
    find_side_end,
    name_revision_workspaces,
    read_change_request,
    read_revision,
    revise_working_contract,
    word_change_request,
    word_contract_change,
    word_escalated,
    word_escalation_notice,
    word_fix_withheld,
    word_revised,
    word_revision_refusal,
    write_change_request,
)
from orbit.agent.domain.pairs import (
    PEER_MESSAGE_BYTES,
    Contract,
    ContractRefused,
    ContractTerms,
    TaskPair,
    TaskRef,
)
from orbit.agent.domain.peer_mail import Pairing
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.protocol import TaskSpec, TaskState, TaskStatus

API = TaskRef("api", "api-1", "3")
CLIENT = TaskRef("client", "client-1", "1")
PAIR = TaskPair("p1", "api", API, CLIENT, "c1", "working", 0, 0)
V1 = Contract("c1", "p1", 1, "GET /items returns a list.\n", {"api.yaml": "a: 1\n"}, (), ())
BOTH = EscalationEnds("given_up", "given_up")
TERMS = ContractTerms("GET /items returns a page.\n", {"api.yaml": "a: 2\n"}, (), ())
SENT_AT = datetime(2026, 12, 18, 9, 30, 5, tzinfo=UTC)
REQUEST = ChangeRequest("Page the items by cursor.", "The list is too long.")


def test_a_request_reads_its_change_and_reason_trimmed() -> None:
    arguments = {"change": "  Page them. ", "reason": " Too long.\n"}

    assert read_change_request(arguments) == ChangeRequest("Page them.", "Too long.")


@pytest.mark.parametrize(
    "arguments",
    [{"change": " ", "reason": "Too long."}, {"change": "Page them."}, {}],
)
def test_a_request_without_a_change_or_a_reason_is_refused(arguments: dict[str, str]) -> None:
    assert read_change_request(arguments) == ArgumentsRefused(NO_CHANGE)


def test_a_request_names_the_side_its_task_the_pair_and_its_version() -> None:
    pairing = Pairing(PAIR, CLIENT, "consumer", replace(V1, version=2))

    assert word_change_request(pairing, REQUEST) == (
        "The consumer side (task 1 in workspace 'client') asks to change the contract of pair p1"
        " (version 2): Page the items by cursor. Because: The list is too long. Answer with"
        " revise_contract, or tell the owner."
    )


def test_a_request_is_kept_as_a_contract_request_to_the_owner_and_no_task() -> None:
    pairing = Pairing(PAIR, API, "provider", V1)

    message = write_change_request(pairing, REQUEST, "m1", SENT_AT)

    assert (message.id, message.pair_id, message.kind, message.sent_at) == (
        "m1",
        "p1",
        "contract_request",
        SENT_AT,
    )
    assert (message.from_task, message.to_task) == (API, TaskRef("api", "", ""))
    assert message.text == word_change_request(pairing, REQUEST)


def test_an_over_long_request_is_cut_like_mail() -> None:
    pairing = Pairing(PAIR, API, "provider", V1)

    message = write_change_request(pairing, ChangeRequest("x" * 9000, "y"), "m1", SENT_AT)

    assert len(message.text.encode()) == PEER_MESSAGE_BYTES
    assert message.text.endswith("[… cut]")


def test_a_revision_reads_its_pair_and_the_contract_parts_given() -> None:
    arguments = {"pair_id": " p1 ", "text": "New.", "files": {}, "other": 1}

    assert read_revision(arguments) == Revision("p1", {"text": "New.", "files": {}})


def test_a_revision_without_a_pair_is_refused() -> None:
    assert read_revision({"text": "New."}) == ArgumentsRefused(NO_PAIR_ID)


@pytest.mark.parametrize("owner", ["api", "client"])
def test_this_and_other_name_the_owner_and_the_other_side(owner: str) -> None:
    pair = replace(PAIR, owner_workspace_id=owner)
    other = "client" if owner == "api" else "api"
    steps = [{"workspace": "this"}, {"workspace": "other"}, {"workspace": "api"}]

    named = name_revision_workspaces(Revision("p1", {"text": "", "steps": steps}), pair)

    assert [step["workspace"] for step in named["steps"]] == [owner, other, "api"]


@pytest.mark.parametrize(
    ("pair", "owner", "refusal"),
    [
        (None, "api", UNKNOWN_PAIR),
        (PAIR, "client", UNKNOWN_PAIR),
        (replace(PAIR, state="escalated"), "api", PAIR_ESCALATED),
        (replace(PAIR, state="draft"), "api", PAIR_NOT_LIVE),
        (replace(PAIR, state="landed"), "api", PAIR_NOT_LIVE),
        (replace(PAIR, state="given_up"), "api", PAIR_NOT_LIVE),
        (PAIR, "api", None),
        (replace(PAIR, state="integrating"), "api", None),
    ],
)
def test_only_the_owner_revises_a_working_or_integrating_pair(
    pair: TaskPair | None, owner: str, refusal: str | None
) -> None:
    assert check_revisable(pair, owner) == refusal


@pytest.mark.parametrize(
    ("pair", "refusal"),
    [
        (None, REQUEST_GONE),
        (PAIR, None),
        (replace(PAIR, state="draft"), REQUEST_GONE),
        (replace(PAIR, state="integrating"), REQUEST_GONE),
        (replace(PAIR, state="ready"), REQUEST_GONE),
        (replace(PAIR, state="landing"), REQUEST_GONE),
        (replace(PAIR, state="landed"), REQUEST_GONE),
        (replace(PAIR, state="escalated"), REQUEST_GONE),
        (replace(PAIR, state="given_up"), REQUEST_GONE),
    ],
)
def test_only_a_working_pair_takes_a_change_request(
    pair: TaskPair | None, refusal: str | None
) -> None:
    assert check_requestable(pair) == refusal


@pytest.mark.parametrize("version", [1, 4])
def test_a_revision_makes_the_next_version_and_counts_it(version: int) -> None:
    revised = revise_working_contract(PAIR, replace(V1, version=version), TERMS, 3)

    assert revised == Revised(
        Contract("c1", "p1", version + 1, TERMS.text, TERMS.files, (), ()),
        replace(PAIR, revisions_used=1),
    )


@pytest.mark.parametrize(("used", "limit"), [(2, 3), (0, 1), (4, 3)])
def test_a_revision_reaching_the_limit_escalates_the_pair_unapplied(used: int, limit: int) -> None:
    pair = replace(PAIR, revisions_used=used)

    assert revise_working_contract(pair, V1, TERMS, limit) == Escalated(
        replace(pair, state="escalated")
    )


def test_a_spent_pair_escalates_even_for_a_refused_contract() -> None:
    pair = replace(PAIR, revisions_used=2)
    refused = ContractRefused("text", "text: Field required")

    assert isinstance(revise_working_contract(pair, V1, refused, 3), Escalated)


def test_a_refused_contract_is_refused_while_changes_remain() -> None:
    refused = ContractRefused("text", "text: Field required")

    assert revise_working_contract(PAIR, V1, refused, 3) == refused


@pytest.mark.parametrize(
    ("reason", "words"),
    [
        (UNKNOWN_PAIR, "You own no pair 'p9'."),
        (
            PAIR_ESCALATED,
            "Pair p9 is escalated, so its contract can't be revised; the owner decides how to go"
            " on.",
        ),
        (
            PAIR_NOT_LIVE,
            "Pair p9 isn't being worked on or integrated, so its contract can't be revised.",
        ),
    ],
)
def test_each_refusal_says_why(reason: RevisionRefusal, words: str) -> None:
    assert word_revision_refusal(reason, "p9") == words


def test_a_revision_is_said_to_the_planner() -> None:
    assert word_revised(replace(V1, version=2)) == (
        "Revised the contract of pair p1 to version 2; each side is told the change on its next"
        " call to orbit."
    )


def chain_of(*statuses: TaskStatus) -> tuple[TaskState, ...]:
    """A side's task and its fixes, in run order, in ``statuses``."""
    task = TaskSpec(prompt="Add GET /items.")
    return tuple(
        TaskState(id=str(number), task=task, status=status)
        for number, status in enumerate(statuses, 1)
    )


@pytest.mark.parametrize(
    ("chain", "stop", "end"),
    [
        (chain_of("verifying"), "nothing_stopped", "verifying"),
        (chain_of("unverified", "verifying"), "stopped", "verifying"),
        (chain_of("completed", "verifying"), "nothing_stopped", "verifying"),
        (chain_of("unverified", "gave_up"), "stopped", "given_up"),
        (chain_of("gave_up"), "stopped", "given_up"),
        (chain_of("completed"), "nothing_stopped", "idle"),
        ((), "nothing_stopped", "idle"),
    ],
)
def test_a_served_sides_end_is_verifying_over_given_up_over_idle(
    chain: tuple[TaskState, ...], stop: SideStop, end: SideEnd
) -> None:
    assert find_side_end(chain, stop) == end


def test_a_fix_withheld_names_the_task_and_its_escalated_pair() -> None:
    assert word_fix_withheld("3", replace(PAIR, state="escalated")) == (
        "Task 3 failed its verification, but no fix of it is queued: pair p1 is escalated, so a"
        " fix would run without its contract. Decide how to go on."
    )


def test_an_escalation_giving_up_both_sides_says_so_to_the_planner() -> None:
    assert word_escalated(PAIR, BOTH) == (
        "Pair p1 is escalated: its contract changed too often, so this change wasn't applied."
        " Both sides' tasks are given up with their work kept, and the owner decides how to go"
        " on."
    )


def test_the_escalation_notice_giving_up_both_names_both_tasks_and_asks_the_owner() -> None:
    assert word_escalation_notice(replace(PAIR, state="escalated"), BOTH) == (
        "Pair p1's contract changed too often, so the pair is escalated: the provider's task 3 in"
        " workspace 'api' and the consumer's task 1 in workspace 'client' were given up with"
        " their work kept. Decide how to go on."
    )


@pytest.mark.parametrize(
    ("ends", "planner", "notice"),
    [
        (
            EscalationEnds("given_up", "verifying"),
            "The provider's task 3 in workspace 'api' is given up with its work kept; the"
            " consumer's task 1 in workspace 'client' isn't given up, as orbit is verifying its"
            " work.",
            "the provider's task 3 in workspace 'api' was given up with its work kept, and the"
            " consumer's task 1 in workspace 'client' wasn't given up, as orbit is verifying its"
            " work.",
        ),
        (
            EscalationEnds("not_served", "given_up"),
            "The provider's task 3 in workspace 'api' isn't given up, as its workspace isn't"
            " served with the pair's session open; the consumer's task 1 in workspace 'client'"
            " is given up with its work kept.",
            "the provider's task 3 in workspace 'api' wasn't given up, as its workspace isn't"
            " served with the pair's session open, and the consumer's task 1 in workspace"
            " 'client' was given up with its work kept.",
        ),
        (
            EscalationEnds("idle", "not_served"),
            "The provider's task 3 in workspace 'api' isn't given up, as it had nothing running"
            " or waiting to run; the consumer's task 1 in workspace 'client' isn't given up, as"
            " its workspace isn't served with the pair's session open.",
            "the provider's task 3 in workspace 'api' wasn't given up, as it had nothing running"
            " or waiting to run, and the consumer's task 1 in workspace 'client' wasn't given"
            " up, as its workspace isn't served with the pair's session open.",
        ),
    ],
)
def test_an_escalation_not_giving_up_both_names_each_side_and_why(
    ends: EscalationEnds, planner: str, notice: str
) -> None:
    assert word_escalated(PAIR, ends) == (
        "Pair p1 is escalated: its contract changed too often, so this change wasn't applied."
        f" {planner} The owner decides how to go on."
    )
    assert word_escalation_notice(PAIR, ends) == (
        f"Pair p1's contract changed too often, so the pair is escalated: {notice} Decide how to"
        " go on."
    )


def test_a_later_version_is_told_with_its_diff_from_the_one_known() -> None:
    v3 = Contract("c1", "p1", 3, TERMS.text, TERMS.files, (), ())

    change = word_contract_change(V1, v3)

    assert change is not None
    assert change.startswith("The contract changed to version 3:\n--- contract v1\n")
    assert "-GET /items returns a list.\n+GET /items returns a page.\n" in change
    assert "--- v1/api.yaml\n+++ v3/api.yaml\n" in change


@pytest.mark.parametrize("version", [1, 0])
def test_no_later_version_tells_nothing(version: int) -> None:
    assert word_contract_change(V1, replace(V1, version=version)) is None


def test_a_change_ends_a_reply_after_a_blank_line_and_none_leaves_it() -> None:
    assert add_contract_change("Noted.", "The contract changed:\n+x\n") == (
        "Noted.\n\nThe contract changed:\n+x"
    )
    assert add_contract_change("Noted.", None) == "Noted."
