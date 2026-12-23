from collections.abc import Mapping
from dataclasses import dataclass

from orbit.agent.domain.mcp_proxy import UnsetVariable

CREDENTIALS_FILE = "credentials.toml"


@dataclass(frozen=True)
class NonStringCredential:
    key: str


def parse_credentials(table: Mapping[str, object]) -> dict[str, str] | NonStringCredential:
    values = {key: value for key, value in table.items() if isinstance(value, str)}
    wrong = next((key for key in table if key not in values), None)
    return values if wrong is None else NonStringCredential(wrong)


def word_too_open(path: str) -> str:
    return f"{path} must be private: chmod 600 it."


def word_directory_too_open(directory: str) -> str:
    return f"{directory} holds {CREDENTIALS_FILE}, so others mustn't write to it: chmod 700 it."


def word_invalid_toml(path: str, detail: str) -> str:
    return f"{path} isn't valid TOML: {detail}."


def word_not_a_string(path: str, wrong: NonStringCredential) -> str:
    return f"{wrong.key} in {path} isn't a string."


def word_unreadable(path: str, detail: str) -> str:
    return f"Can't read {path}: {detail}."


def word_unset_because(name: str, reason: str) -> str:
    return f"{UnsetVariable(name).message} {reason}"
