"""A paired task's side of its pair: the brief its coder gets with the contract, the mail it
sends the other side and reads, and the line telling it mail waits."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal, TypeIs

from orbit.agent.domain.mounts import CONTRACT_TARGET
from orbit.agent.domain.pairs import (
    PEER_MESSAGE_BYTES,
    Contract,
    PeerMessage,
    TaskPair,
    TaskRef,
    cut_message,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_text
from orbit.protocol import PeerMessageSent
from orbit.wording import counted

PairSideName = Literal["provider", "consumer"]
"""Which side of its pair a task is: the ``provider``, which lands first, or the
``consumer``."""

NO_MAIL = "No peer messages."
"""What ``check_peer`` says when no message waits."""

NO_TEXT = "send_to_peer needs a text to send."
"""The refusal of a ``send_to_peer`` call with no text."""

PAIR_GONE = "Your task's pair no longer works, so the message wasn't sent."
"""The refusal of mail sent once the sender's pair stopped working."""


@dataclass(frozen=True)
class Pairing:
    """The task ``task``'s place in the working pair ``pair``: its ``side``, and its pair's
    contract at its latest version, ``contract``."""

    pair: TaskPair
    task: TaskRef
    side: PairSideName
    contract: Contract


def find_pairing(pair: TaskPair | None, task: TaskRef, contract: Contract) -> Pairing | None:
    """``task``'s place in ``pair``, bound by ``contract``, while the pair works; none for no
    pair or one that doesn't work."""
    if not _is_working(pair):
        return None
    side: PairSideName = "provider" if task == pair.provider else "consumer"
    return Pairing(pair, task, side, contract)


def _is_working(pair: TaskPair | None) -> TypeIs[TaskPair]:
    """Whether there's ``pair`` and it works, so its sides may mail each other."""
    return pair is not None and pair.state == "working"


def is_escalated(pair: TaskPair | None) -> TypeIs[TaskPair]:
    """Whether there's ``pair`` and it's escalated, so no fix of a side's task may run, as it
    would run unpaired."""
    return pair is not None and pair.state == "escalated"


def find_first_fixed(
    task_id: str, find_fixed: Callable[[str], str | None], seen: frozenset[str] = frozenset()
) -> str:
    """The task that task ``task_id``'s chain of fixes started from, as ``find_fixed`` gives
    the task each one fixes: ``task_id`` itself if it fixes none. A chain that loops back
    stops at the task it would revisit."""
    fixed = find_fixed(task_id)
    if fixed is None or fixed in seen:
        return task_id
    return find_first_fixed(fixed, find_fixed, seen | {task_id})


def word_pair_brief(contract: Contract, side: PairSideName) -> str:
    """The section of a paired coder's brief on its pair: the ``contract``'s text and version,
    where its files are, the peer tools, and how to use them, as the ``side`` it works on."""
    lands = "lands first" if side == "provider" else "lands after the provider's"
    return (
        f"This task is the {side} side of a pair with a task in another workspace; its work"
        f" {lands}, and both land only together. Both sides work to this contract, version"
        f" {contract.version}:\n\n{contract.text}\n\n"
        f"The contract's files are at {CONTRACT_TARGET}/, read-only; neither side can change"
        " them. Talk to the other side only through orbit: send_to_peer(text) sends it a"
        " message and check_peer() reads those it sent you; neither waits for an answer. Call"
        " check_peer before you call complete_task. Send questions about the interface itself"
        " to the planner with request_contract_change rather than settle them with the other"
        " side."
    )


def read_peer_text(arguments: Mapping[str, Any]) -> str | ArgumentsRefused:
    """The text a ``send_to_peer`` call's ``arguments`` send; or its refusal, when it's
    blank."""
    text = read_text(arguments, "text")
    return text if text.strip() else ArgumentsRefused(NO_TEXT)


def write_mail(
    pairing: Pairing, pair: TaskPair | None, text: str, message_id: str, sent_at: datetime
) -> tuple[PeerMessage, TaskPair] | ArgumentsRefused:
    """The mail ``message_id`` saying ``text``, cut as :func:`cut_message` cuts it, from
    ``pairing``'s task to the other side of ``pair``, its pair as just loaded, at ``sent_at``,
    and the pair counting it; or :data:`PAIR_GONE` when there's no pair or it no longer
    works."""
    if not _is_working(pair):
        return ArgumentsRefused(PAIR_GONE)
    other = pair.consumer if pairing.side == "provider" else pair.provider
    message = PeerMessage(
        message_id, pair.id, pairing.task, other, "mail", cut_message(text), sent_at
    )
    return message, replace(pair, messages_used=pair.messages_used + 1)


def describe_message(message: PeerMessage) -> PeerMessageSent:
    """The event telling both of its pair's workspaces of ``message``."""
    return PeerMessageSent(
        id=message.id,
        pair_id=message.pair_id,
        from_task=message.from_task.task_id,
        from_workspace=message.from_task.workspace_id,
        to_task=message.to_task.task_id,
        to_workspace=message.to_task.workspace_id,
        kind=message.kind,
        text=message.text,
    )


def word_sent(message: PeerMessage, text: str) -> str:
    """The reply to the ``send_to_peer`` call that sent ``text`` as ``message``, saying if it
    was cut."""
    cut = (
        f" It was over {PEER_MESSAGE_BYTES // 1024} KB, so only its start was kept."
        if message.text != text
        else ""
    )
    return f"Sent; the other side reads it with check_peer.{cut}"


def word_mail(messages: Sequence[PeerMessage], pair: TaskPair) -> str:
    """The reply to ``check_peer``: each of ``messages``, of ``pair``, oldest first, with when
    and from which side it was sent; :data:`NO_MAIL` for none."""
    if not messages:
        return NO_MAIL
    return "\n\n".join(_word_message(message, pair) for message in messages)


def _word_message(message: PeerMessage, pair: TaskPair) -> str:
    """``message``, of ``pair``, headed with when and from which side it was sent."""
    side = "provider" if message.from_task == pair.provider else "consumer"
    when = message.sent_at.strftime("%Y-%m-%d %H:%M:%S %Z").rstrip()
    return f"From the {side} side, at {when}:\n{message.text}"


def word_mail_waiting(count: int) -> str:
    """The line telling a paired agent ``count`` peer messages wait for its task."""
    return f"{counted(count, 'peer message')} waiting: call check_peer."


def add_mail_waiting(text: str, count: int) -> str:
    """``text``, a tool's reply, ending with :func:`word_mail_waiting` when ``count`` peer
    messages wait; as it is when none do."""
    return text if count == 0 else f"{text}\n\n{word_mail_waiting(count)}"
