from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from orbit.agent.domain.mounts import CONTRACT_TARGET
from orbit.agent.domain.pairs import (
    MAX_PEER_MESSAGE_BYTES,
    Contract,
    PairSideName,
    PeerMessage,
    TaskPair,
    TaskRef,
    cut_message,
    find_other_side,
    is_working,
    name_side,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_text
from orbit.protocol import PeerMessageSent
from orbit.wording import counted

NO_MAIL = "No peer messages."

NO_TEXT = "send_to_peer needs a text to send."

PAIR_GONE = "Your task's pair no longer works, so the message wasn't sent."


@dataclass(frozen=True)
class Pairing:
    pair: TaskPair
    task: TaskRef
    side: PairSideName
    contract: Contract


def find_pairing(pair: TaskPair | None, task: TaskRef, contract: Contract) -> Pairing | None:
    if not is_working(pair):
        return None
    return Pairing(pair, task, name_side(pair, task), contract)


def find_first_fixed(
    task_id: str, find_fixed: Callable[[str], str | None], seen: frozenset[str] = frozenset()
) -> str:
    fixed = find_fixed(task_id)
    if fixed is None or fixed in seen:
        return task_id
    return find_first_fixed(fixed, find_fixed, seen | {task_id})


def word_pair_brief(contract: Contract, side: PairSideName) -> str:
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
    text = read_text(arguments, "text")
    return text if text.strip() else ArgumentsRefused(NO_TEXT)


def write_mail(
    pairing: Pairing, pair: TaskPair | None, text: str, message_id: str, sent_at: datetime
) -> tuple[PeerMessage, TaskPair] | ArgumentsRefused:
    if not is_working(pair):
        return ArgumentsRefused(PAIR_GONE)
    other = find_other_side(pair, pairing.task)
    message = PeerMessage(
        message_id, pair.id, pairing.task, other, "mail", cut_message(text), sent_at
    )
    return message, replace(pair, messages_used=pair.messages_used + 1)


def describe_message(message: PeerMessage) -> PeerMessageSent:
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
    cut = (
        f" It was over {MAX_PEER_MESSAGE_BYTES // 1024} KB, so only its start was kept."
        if message.text != text
        else ""
    )
    return f"Sent; the other side reads it with check_peer.{cut}"


def word_mail(messages: Sequence[PeerMessage], pair: TaskPair) -> str:
    if not messages:
        return NO_MAIL
    return "\n\n".join(_word_message(message, pair) for message in messages)


def _word_message(message: PeerMessage, pair: TaskPair) -> str:
    side = name_side(pair, message.from_task)
    when = message.sent_at.strftime("%Y-%m-%d %H:%M:%S %Z").rstrip()
    return f"From the {side} side, at {when}:\n{message.text}"


def word_mail_waiting(count: int) -> str:
    return f"{counted(count, 'peer message')} waiting: call check_peer."


def add_mail_waiting(text: str, count: int) -> str:
    return text if count == 0 else f"{text}\n\n{word_mail_waiting(count)}"
