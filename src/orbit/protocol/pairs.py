"""The rules of a pair of tasks' contract that a server and its frontends both follow: why a
contract changed with ``EditContract`` is refused, the code it's refused with, and how that's
said."""

from typing import Final, Literal

from orbit.protocol.codes import INVALID, UNKNOWN

ContractEditRefusal = Literal["unknown_pair", "pair_not_draft", "contract_invalid"]
"""Why a change to a pair's contract is refused: there's no such pair, the pair is no longer a
draft, or the contract isn't valid."""

UNKNOWN_PAIR: Final = "unknown_pair"
PAIR_NOT_DRAFT: Final = "pair_not_draft"
CONTRACT_INVALID: Final = "contract_invalid"
"""The reasons a change to a pair's contract is refused."""

_EDIT_WORDS: dict[ContractEditRefusal, str] = {
    UNKNOWN_PAIR: "There's no such pair of tasks.",
    PAIR_NOT_DRAFT: "The pair is no longer a draft, so its contract can't be edited.",
    CONTRACT_INVALID: "The contract isn't valid.",
}

_EDIT_CODES: dict[ContractEditRefusal, str] = {
    UNKNOWN_PAIR: UNKNOWN,
    PAIR_NOT_DRAFT: INVALID,
    CONTRACT_INVALID: INVALID,
}


def word_contract_edit_refusal(reason: ContractEditRefusal, detail: str = "") -> str:
    """What says a change to a pair's contract was refused for ``reason``, followed by
    ``detail``, where in the contract and why, if given."""
    words = _EDIT_WORDS[reason]
    return f"{words.removesuffix('.')}: {detail}" if detail else words


def find_contract_edit_refusal_code(reason: ContractEditRefusal) -> str:
    """The code a change to a pair's contract refused for ``reason`` is refused with."""
    return _EDIT_CODES[reason]
