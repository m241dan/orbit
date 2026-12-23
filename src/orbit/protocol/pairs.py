from typing import Final, Literal

from orbit.protocol.codes import INVALID, UNKNOWN

ContractEditRefusal = Literal["unknown_pair", "pair_not_draft", "contract_invalid"]

UNKNOWN_PAIR: Final = "unknown_pair"
PAIR_NOT_DRAFT: Final = "pair_not_draft"
CONTRACT_INVALID: Final = "contract_invalid"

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
    words = _EDIT_WORDS[reason]
    return f"{words.removesuffix('.')}: {detail}" if detail else words


def find_contract_edit_refusal_code(reason: ContractEditRefusal) -> str:
    return _EDIT_CODES[reason]
