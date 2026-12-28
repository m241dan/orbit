import re
import shlex
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from orbit.agent.domain.mounts import HIDDEN_FOLDER
from orbit.agent.domain.proving import MAX_PROOF_BYTES, MAX_PROOF_FILES, is_repository_path
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.scenarios import (
    NO_COMMAND,
    NO_FILES,
    ScenarioRefused,
    StoredScenario,
    name_scenario,
)
from orbit.agent.domain.tool_arguments import read_integer, read_strings, read_text
from orbit.protocol.attachments import word_size
from orbit.wording import counted

MAX_SCENARIO_PROPOSALS: Final = 30
MAX_TITLE_CHARACTERS: Final = 120
MAX_SENTENCE_CHARACTERS: Final = 500
MAX_INTERFACE_CHARACTERS: Final = 2000
LARGEST_SCENARIO_ID: Final = 2**63 - 1
HIDDEN_PREFIX: Final = f"{HIDDEN_FOLDER}/"
COPY_WORKSPACE: Final[Workspace] = "copy"

SENTENCE_SHAPE: Final = re.compile(r"\bgiven\b.*\bwhen\b.*\bthen\b", re.IGNORECASE)

NO_TITLE = f"Give the scenario a title: one line of at most {MAX_TITLE_CHARACTERS} characters."
BAD_SENTENCE = "Write the sentence as one line: Given …, When …, Then …."
NO_NEEDS = "Name the tasks that deliver the scenario in needs, as a list of their ids."
NO_INTERFACE = (
    "Say which declared interface the scenario calls, in at most"
    f" {MAX_INTERFACE_CHARACTERS} characters."
)
NO_SCENARIO_ID = "Name the scenario by its id, such as 1."
TOO_MANY_FILES = f"A scenario has at most {MAX_PROOF_FILES} files."
TOO_MANY_PROPOSALS = f"A task proposes at most {MAX_SCENARIO_PROPOSALS} scenarios."
NO_COPY = "Only an agent working in a copy can save a scenario's files."
NO_SCENARIO_TOOLS = "Orbit isn't keeping scenarios in this workspace."
NO_SCENARIOS_YET = "No scenarios yet."


@dataclass(frozen=True)
class ScenarioProposal:
    title: str
    sentence: str
    needs: tuple[str, ...]
    interface: str


@dataclass(frozen=True)
class ScenarioSave:
    """The scenario ``scenario``'s ``files``, by their paths from the repository's root, each
    under the hidden folder, and the ``command`` that runs them."""

    scenario: int
    files: tuple[str, ...]
    command: tuple[str, ...]


def read_scenario_proposal(
    arguments: Mapping[str, Any], tasks: Collection[str]
) -> ScenarioProposal | ArgumentsRefused:
    """The proposal ``arguments`` make, whose needs are among ``tasks``, the ids of the tasks on
    the board, or why it's refused."""
    title = read_text(arguments, "title").strip()
    sentence = read_text(arguments, "sentence").strip()
    needs = _read_needs(arguments)
    interface = read_text(arguments, "interface").strip()
    refusal = (
        _refuse_title(title)
        or _refuse_sentence(sentence)
        or _refuse_needs(needs, tasks)
        or _refuse_interface(interface)
    )
    if refusal is not None:
        return ArgumentsRefused(refusal)
    return ScenarioProposal(title, sentence, needs, interface)


def _read_needs(arguments: Mapping[str, Any]) -> tuple[str, ...]:
    given = (need.strip() for need in read_strings(arguments, "needs"))
    return tuple(dict.fromkeys(need for need in given if need))


def _is_one_line(text: str) -> bool:
    return text.splitlines() == [text]


def _refuse_title(title: str) -> str | None:
    fits = _is_one_line(title) and len(title) <= MAX_TITLE_CHARACTERS
    return None if fits else NO_TITLE


def _refuse_sentence(sentence: str) -> str | None:
    fits = _is_one_line(sentence) and len(sentence) <= MAX_SENTENCE_CHARACTERS
    return None if fits and SENTENCE_SHAPE.search(sentence) else BAD_SENTENCE


def _refuse_needs(needs: tuple[str, ...], tasks: Collection[str]) -> str | None:
    if not needs:
        return NO_NEEDS
    unknown = next((need for need in needs if need not in tasks), None)
    return None if unknown is None else f"Task {unknown} isn't on the board; needs names its tasks."


def _refuse_interface(interface: str) -> str | None:
    fits = bool(interface) and len(interface) <= MAX_INTERFACE_CHARACTERS
    return None if fits else NO_INTERFACE


def read_scenario_id(arguments: Mapping[str, Any]) -> int | ArgumentsRefused:
    given = read_integer(arguments, "id")
    if given is not None and 0 < given <= LARGEST_SCENARIO_ID:
        return given
    return ArgumentsRefused(NO_SCENARIO_ID)


def read_scenario_save(arguments: Mapping[str, Any]) -> ScenarioSave | ArgumentsRefused:
    scenario = read_scenario_id(arguments)
    if isinstance(scenario, ArgumentsRefused):
        return scenario
    files = read_strings(arguments, "files")
    command = read_strings(arguments, "command")
    refusal = _refuse_files(files) or _refuse_command(command)
    if refusal is not None:
        return ArgumentsRefused(refusal)
    return ScenarioSave(scenario, tuple(dict.fromkeys(files)), command)


def _refuse_files(files: tuple[str, ...]) -> str | None:
    if not files:
        return NO_FILES
    if len(files) > MAX_PROOF_FILES:
        return TOO_MANY_FILES
    outside = next((path for path in files if not is_hidden_path(path)), None)
    return (
        None
        if outside is None
        else f"{outside} isn't under {HIDDEN_PREFIX}; write the scenario's files there."
    )


def is_hidden_path(path: str) -> bool:
    """Whether ``path`` names a file inside the hidden folder by its parts from the repository's
    root, with no ``..`` to leave it."""
    return path.startswith(HIDDEN_PREFIX) and is_repository_path(path)


def _refuse_command(command: tuple[str, ...]) -> str | None:
    return NO_COMMAND if not command or not command[0].strip() else None


def refuse_scenario_proposal(proposed: int) -> str | None:
    """Why a task run that has ``proposed`` scenarios already can't propose another, or none."""
    return TOO_MANY_PROPOSALS if proposed >= MAX_SCENARIO_PROPOSALS else None


def refuse_copyless(workspace: Workspace) -> str | None:
    """Why an agent working in ``workspace`` can't save a scenario's files, or none: only a copy,
    which is never committed, may hold them."""
    return None if workspace == COPY_WORKSPACE else NO_COPY


def key_scenario_files(
    files: Sequence[str], changed: Mapping[str, str | None]
) -> dict[str, str] | ScenarioRefused:
    """The text of each of ``files`` among the copy's ``changed`` files, keyed by its path inside
    the hidden folder; refused when one isn't among them or they hold more than
    :data:`MAX_PROOF_BYTES` in all."""
    texts = _read_texts(files, changed)
    refusal = _refuse_missing(files, texts) or _refuse_size(texts)
    if refusal is not None:
        return ScenarioRefused(refusal)
    return {path.removeprefix(HIDDEN_PREFIX): text for path, text in texts.items()}


def _read_texts(files: Sequence[str], changed: Mapping[str, str | None]) -> dict[str, str]:
    return {path: text for path in files if (text := changed.get(path)) is not None}


def _refuse_missing(files: Sequence[str], texts: Mapping[str, str]) -> str | None:
    missing = next((path for path in files if path not in texts), None)
    return None if missing is None else f"{missing} isn't among your copy's new files."


def _refuse_size(texts: Mapping[str, str]) -> str | None:
    size = sum(len(text.encode()) for text in texts.values())
    return None if size <= MAX_PROOF_BYTES else word_scenario_size(size)


def word_scenario_size(size: int) -> str:
    return (
        f"Your scenario's files hold {word_size(size)}, over the {word_size(MAX_PROOF_BYTES)} a"
        " scenario may hold."
    )


def word_scenario_unread(error: str) -> str:
    return f"Git failed reading your scenario's files: {error}"


def word_scenario_proposed(stored: StoredScenario) -> str:
    return (
        f"Proposed {name_scenario(stored.id)}: {stored.scenario.title}. It counts once the owner"
        " approves its title."
    )


def word_scenario_unproposed(error: str) -> str:
    return f"Orbit couldn't save the scenario: {error}"


def word_scenario_saved(scenario_id: int, files: int) -> str:
    return (
        f"Saved {name_scenario(scenario_id)}: {counted(files, 'file')}. It runs once it's written"
        " and the tasks it needs have landed."
    )


def word_scenario_unsaved(scenario_id: int, error: str) -> str:
    return f"Orbit couldn't save {name_scenario(scenario_id)}: {error}"


def word_scenario_list(scenarios: Sequence[StoredScenario]) -> str:
    if not scenarios:
        return NO_SCENARIOS_YET
    return "\n".join(_word_scenario_line(stored) for stored in scenarios)


def _word_scenario_line(stored: StoredScenario) -> str:
    scenario = stored.scenario
    state = f"[{scenario.approval}, {scenario.status}]"
    needs = ", ".join(scenario.needs)
    return f"{name_scenario(stored.id)} {state} {scenario.title} (needs {needs})"


def word_scenario(stored: StoredScenario) -> str:
    scenario = stored.scenario
    command = shlex.join(scenario.command) if scenario.command else "none yet"
    head = (
        f"{name_scenario(stored.id)}: {scenario.title}",
        f"Sentence: {scenario.sentence}",
        f"Interface: {scenario.interface}",
        f"Needs: {', '.join(scenario.needs)}",
        f"Approval: {scenario.approval}",
        f"Status: {scenario.status}",
        f"Write attempts: {scenario.write_attempts}",
        f"Fix attempts: {scenario.fix_attempts}",
        f"Command: {command}",
    )
    return "\n".join((*head, *_word_files(scenario.files)))


def _word_files(files: Mapping[str, str]) -> tuple[str, ...]:
    if not files:
        return ("Files: none yet.",)
    return tuple(f"\n## {HIDDEN_PREFIX}{path}\n\n{text}" for path, text in sorted(files.items()))
