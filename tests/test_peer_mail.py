"""A paired task's side of its pair: its place found, its brief's section on the contract, the
mail it sends cut and counted, the mail it reads worded, and the line saying mail waits."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.agent_task import task_brief
from orbit.agent.domain.pairs import Contract, PeerMessage, TaskPair, TaskRef
from orbit.agent.domain.peer_mail import (
    NO_MAIL,
    NO_TEXT,
    PAIR_GONE,
    Pairing,
    PairSideName,
    add_mail_waiting,
    describe_message,
    find_first_fixed,
    find_pairing,
    is_escalated,
    read_peer_text,
    word_mail,
    word_mail_waiting,
    word_pair_brief,
    word_sent,
    write_mail,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.protocol import PairState, PeerMessageSent, TaskSpec

PROVIDER = TaskRef("api", "api-1", "3")
CONSUMER = TaskRef("client", "client-1", "1")
SENT_AT = datetime(2026, 12, 18, 9, 30, 5, tzinfo=UTC)
CONTRACT = Contract("c1", "p1", 2, "GET /items returns a page.", {}, (), ())


def make_pair(state: PairState = "working") -> TaskPair:
    """A pair of :data:`PROVIDER` and :data:`CONSUMER` in ``state``, one message used."""
    return TaskPair("p1", "api", PROVIDER, CONSUMER, "c1", state, 1, 0)


def make_message(from_task: TaskRef, to_task: TaskRef, text: str) -> PeerMessage:
    """The mail ``m1`` of ``p1`` from ``from_task`` to ``to_task`` saying ``text``, sent at
    :data:`SENT_AT`."""
    return PeerMessage("m1", "p1", from_task, to_task, "mail", text, SENT_AT)


@pytest.mark.parametrize(("task", "side"), [(PROVIDER, "provider"), (CONSUMER, "consumer")])
def test_a_task_of_a_working_pair_finds_its_side_and_contract(
    task: TaskRef, side: PairSideName
) -> None:
    pairing = find_pairing(make_pair(), task, CONTRACT)

    assert pairing == Pairing(make_pair(), task, side, CONTRACT)


@pytest.mark.parametrize("state", ["draft", "integrating", "given_up", "escalated"])
def test_a_task_of_a_pair_that_doesnt_work_has_no_pairing(state: PairState) -> None:
    assert find_pairing(make_pair(state), PROVIDER, CONTRACT) is None


def test_a_task_of_no_pair_has_no_pairing() -> None:
    assert find_pairing(None, PROVIDER, CONTRACT) is None


@pytest.mark.parametrize(
    ("pair", "escalated"),
    [
        (make_pair("escalated"), True),
        (make_pair("working"), False),
        (make_pair("given_up"), False),
        (None, False),
    ],
)
def test_only_an_escalated_pair_is_escalated(pair: TaskPair | None, escalated: bool) -> None:
    assert is_escalated(pair) is escalated


@pytest.mark.parametrize(
    ("task_id", "fixes", "first"),
    [
        ("1", {}, "1"),
        ("3", {"3": "2", "2": "1"}, "1"),
        ("2", {"2": "1", "1": "2"}, "1"),
    ],
    ids=["fixes none", "a chain", "a loop"],
)
def test_a_task_finds_the_first_task_of_its_chain_of_fixes(
    task_id: str, fixes: dict[str, str], first: str
) -> None:
    assert find_first_fixed(task_id, fixes.get) == first


def test_the_pair_brief_holds_the_contract_its_version_its_mount_and_the_peer_tools() -> None:
    brief = word_pair_brief(CONTRACT, "provider")

    assert "the provider side" in brief
    assert "lands first" in brief
    assert "version 2:\n\nGET /items returns a page.\n\n" in brief
    assert "/work/.orbit-contract/, read-only" in brief
    for told in ("send_to_peer(text)", "check_peer()", "before you call complete_task"):
        assert told in brief
    assert "to the planner with request_contract_change" in brief


def test_the_consumers_pair_brief_says_it_lands_after_the_provider() -> None:
    brief = word_pair_brief(CONTRACT, "consumer")

    assert "the consumer side" in brief
    assert "lands after the provider's" in brief


def test_a_paired_tasks_brief_ends_with_the_pair_brief() -> None:
    task = TaskSpec(prompt="Add GET /items.")
    pairing = Pairing(make_pair(), PROVIDER, "provider", CONTRACT)

    brief = task_brief(task, ("lint",), 3, pairing)

    assert brief == f"{task_brief(task, ('lint',), 3)}\n\n{word_pair_brief(CONTRACT, 'provider')}"


@pytest.mark.parametrize("arguments", [{}, {"text": "  \n"}], ids=["none", "blank"])
def test_send_to_peer_without_text_is_refused(arguments: dict[str, str]) -> None:
    assert read_peer_text(arguments) == ArgumentsRefused(NO_TEXT)


def test_send_to_peer_reads_its_text_as_given() -> None:
    assert read_peer_text({"text": " Does it page? "}) == " Does it page? "


@pytest.mark.parametrize(("sender", "other"), [(PROVIDER, CONSUMER), (CONSUMER, PROVIDER)])
def test_mail_goes_to_the_other_side_and_is_counted(sender: TaskRef, other: TaskRef) -> None:
    pair = make_pair()
    side: PairSideName = "provider" if sender == PROVIDER else "consumer"
    pairing = Pairing(pair, sender, side, CONTRACT)

    written = write_mail(pairing, pair, "Does it page?", "m1", SENT_AT)

    assert not isinstance(written, ArgumentsRefused)
    message, counted = written
    assert message == make_message(sender, other, "Does it page?")
    assert counted == replace(pair, messages_used=2)


def test_mail_counts_on_the_pair_as_just_loaded() -> None:
    pairing = Pairing(make_pair(), PROVIDER, "provider", CONTRACT)
    loaded = replace(make_pair(), messages_used=5)

    written = write_mail(pairing, loaded, "Does it page?", "m1", SENT_AT)

    assert not isinstance(written, ArgumentsRefused)
    assert written[1] == replace(loaded, messages_used=6)


@pytest.mark.parametrize("state", ["draft", "integrating", "given_up", "escalated"])
def test_mail_to_a_pair_that_no_longer_works_is_refused(state: PairState) -> None:
    pairing = Pairing(make_pair(), PROVIDER, "provider", CONTRACT)

    refused = write_mail(pairing, make_pair(state), "Does it page?", "m1", SENT_AT)

    assert refused == ArgumentsRefused(PAIR_GONE)


def test_mail_to_a_pair_no_longer_kept_is_refused() -> None:
    pairing = Pairing(make_pair(), PROVIDER, "provider", CONTRACT)

    assert write_mail(pairing, None, "Does it page?", "m1", SENT_AT) == ArgumentsRefused(PAIR_GONE)


def test_mail_over_8_kb_is_cut_and_its_sender_told() -> None:
    pairing = Pairing(make_pair(), PROVIDER, "provider", CONTRACT)
    text = "é" * 5000

    written = write_mail(pairing, make_pair(), text, "m1", SENT_AT)

    assert not isinstance(written, ArgumentsRefused)
    message, _ = written

    assert len(message.text.encode()) == 8 * 1024
    assert message.text.endswith("[… cut]")
    assert word_sent(message, text) == (
        "Sent; the other side reads it with check_peer. It was over 8 KB, so only its start was"
        " kept."
    )


def test_mail_within_8_kb_is_sent_whole() -> None:
    message = make_message(PROVIDER, CONSUMER, "Does it page?")

    assert word_sent(message, "Does it page?") == "Sent; the other side reads it with check_peer."


def test_mail_is_told_to_both_workspaces_as_peer_message_sent() -> None:
    message = make_message(PROVIDER, CONSUMER, "Does it page?")

    assert describe_message(message) == PeerMessageSent(
        id="m1",
        pair_id="p1",
        from_task="3",
        from_workspace="api",
        to_task="1",
        to_workspace="client",
        kind="mail",
        text="Does it page?",
    )


def test_no_mail_reads_as_none() -> None:
    assert word_mail((), make_pair()) == NO_MAIL == "No peer messages."


def test_mail_reads_oldest_first_each_with_when_and_from_which_side() -> None:
    messages = (
        make_message(PROVIDER, CONSUMER, "Does it page?"),
        make_message(CONSUMER, PROVIDER, "By cursor."),
    )

    assert word_mail(messages, make_pair()) == (
        "From the provider side, at 2026-12-18 09:30:05 UTC:\nDoes it page?\n\n"
        "From the consumer side, at 2026-12-18 09:30:05 UTC:\nBy cursor."
    )


@pytest.mark.parametrize(
    ("count", "line"),
    [
        (1, "1 peer message waiting: call check_peer."),
        (2, "2 peer messages waiting: call check_peer."),
    ],
)
def test_the_waiting_line_counts_the_messages_in_words(count: int, line: str) -> None:
    assert word_mail_waiting(count) == line
    assert add_mail_waiting("Noted.", count) == f"Noted.\n\n{line}"


def test_a_reply_with_no_mail_waiting_is_left_as_it_is() -> None:
    assert add_mail_waiting("Noted.", 0) == "Noted."
