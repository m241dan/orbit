import re
import shlex
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from orbit.agent.domain.mounts import HIDDEN_FOLDER
from orbit.agent.domain.proving import (
    MAX_PROOF_FILES,
    CopyFilesRefused,
    is_repository_path,
    pick_copy_files,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    ScenarioRefused,
    StoredScenario,
    is_retired,
    refuse_scenario_save,
)
from orbit.agent.domain.tool_arguments import (
    read_integer,
    read_optional_text,
    read_strings,
    read_text,
)
from orbit.protocol.scenarios import name_scenario
from orbit.wording import counted

MAX_SCENARIO_PROPOSALS: Final = 30
MAX_LIVE_SCENARIOS: Final = 300
MAX_TITLE_CHARACTERS: Final = 120
MAX_SENTENCE_CHARACTERS: Final = 500
MAX_WHY_CHARACTERS: Final = 200
MAX_INTERFACE_CHARACTERS: Final = 2000
LARGEST_SCENARIO_ID: Final = 2**63 - 1
HIDDEN_PREFIX: Final = f"{HIDDEN_FOLDER}/"
COPY_WORKSPACE: Final[Workspace] = "copy"

SENTENCE_SHAPE: Final = re.compile(r"\bgiven\b.*\bwhen\b.*\bthen\b", re.IGNORECASE)

NO_TITLE = f"Give the scenario a title: one line of at most {MAX_TITLE_CHARACTERS} characters."
BAD_SENTENCE = "Write the sentence as one line: Given …, When …, Then …."
NO_WITHOUT = (
    f"Say in one line of at most {MAX_WHY_CHARACTERS} characters what goes wrong without this"
    " behaviour."
)
BAD_ADDS = (
    f"Name in one line of at most {MAX_WHY_CHARACTERS} characters the rule your design doesn't"
    " state, or leave adds out."
)
NO_NEEDS = "Name the tasks that deliver the scenario in needs, as a list of their ids."
NO_INTERFACE = (
    "Say which declared interface the scenario calls, in at most"
    f" {MAX_INTERFACE_CHARACTERS} characters."
)
NO_SCENARIO_ID = "Name the scenario by its id, such as 1."
TOO_MANY_FILES = f"A scenario has at most {MAX_PROOF_FILES} files."
TOO_MANY_PROPOSALS = f"A task proposes at most {MAX_SCENARIO_PROPOSALS} scenarios."
TOO_MANY_LIVE = (
    f"A session keeps at most {MAX_LIVE_SCENARIOS} scenarios that aren't retired;"
    " retire one before proposing another."
)
NO_COPY = "Only an agent working in a copy can save a scenario's files."
NO_SCENARIO_TOOLS = "Orbit isn't keeping scenarios in this workspace."
NO_SCENARIOS_YET = "No scenarios yet."


@dataclass(frozen=True)
class ScenarioProposal:
    """A proposed scenario: its ``title``, ``sentence``, ``needs`` and ``interface``, what goes
    wrong ``without`` its behaviour and the rule it ``adds`` to the owner's design, if one."""

    title: str
    sentence: str
    needs: tuple[str, ...]
    interface: str
    without: str | None = None
    adds: str | None = None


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
    proposal = ScenarioProposal(
        title=read_text(arguments, "title").strip(),
        sentence=read_text(arguments, "sentence").strip(),
        needs=_read_needs(arguments),
        interface=read_text(arguments, "interface").strip(),
        without=_read_line(arguments, "without"),
        adds=_read_line(arguments, "adds"),
    )
    refusal = _refuse_proposal(proposal, tasks)
    return proposal if refusal is None else ArgumentsRefused(refusal)


def _refuse_proposal(proposal: ScenarioProposal, tasks: Collection[str]) -> str | None:
    return (
        _refuse_title(proposal.title)
        or _refuse_sentence(proposal.sentence)
        or _refuse_needs(proposal.needs, tasks)
        or _refuse_interface(proposal.interface)
        or _refuse_why(proposal.without, NO_WITHOUT)
        or _refuse_adds(proposal.adds)
    )


def _read_needs(arguments: Mapping[str, Any]) -> tuple[str, ...]:
    given = (need.strip() for need in read_strings(arguments, "needs"))
    return tuple(dict.fromkeys(need for need in given if need))


def _read_line(arguments: Mapping[str, Any], name: str) -> str | None:
    line = (read_optional_text(arguments, name) or "").strip()
    return line or None


def _is_one_line(text: str) -> bool:
    return text.splitlines() == [text]


def _refuse_why(line: str | None, refusal: str) -> str | None:
    fits = line is not None and _is_one_line(line) and len(line) <= MAX_WHY_CHARACTERS
    return None if fits else refusal


def _refuse_adds(adds: str | None) -> str | None:
    return None if adds is None else _refuse_why(adds, BAD_ADDS)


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


def read_scenario_id(arguments: Mapping[str, Any], name: str = "id") -> int | ArgumentsRefused:
    given = read_integer(arguments, name)
    if given is not None and 0 < given <= LARGEST_SCENARIO_ID:
        return given
    return ArgumentsRefused(NO_SCENARIO_ID)


def read_scenario_save(arguments: Mapping[str, Any]) -> ScenarioSave | ArgumentsRefused:
    scenario = read_scenario_id(arguments)
    if isinstance(scenario, ArgumentsRefused):
        return scenario
    files = read_strings(arguments, "files")
    command = read_strings(arguments, "command")
    refusal = _refuse_file_paths(files) or refuse_scenario_save(files, command)
    if refusal is not None:
        return ArgumentsRefused(refusal)
    return ScenarioSave(scenario, tuple(dict.fromkeys(files)), command)


def _refuse_file_paths(files: tuple[str, ...]) -> str | None:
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


def refuse_scenario_proposal(proposed: int) -> str | None:
    """Why a task run that has ``proposed`` scenarios already can't propose another, or none."""
    return TOO_MANY_PROPOSALS if proposed >= MAX_SCENARIO_PROPOSALS else None


def refuse_live_scenario(scenarios: Sequence[StoredScenario]) -> ScenarioRefused | None:
    """Why a session holding ``scenarios`` can't take on another, or none: it keeps at most
    :data:`MAX_LIVE_SCENARIOS` that aren't retired."""
    live = sum(1 for stored in scenarios if not is_retired(stored))
    return ScenarioRefused(TOO_MANY_LIVE) if live >= MAX_LIVE_SCENARIOS else None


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
    picked = pick_copy_files(files, changed, "scenario")
    if isinstance(picked, CopyFilesRefused):
        return ScenarioRefused(picked.reason)
    return {path.removeprefix(HIDDEN_PREFIX): text for path, text in picked.items()}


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


def word_scenario_unloaded(scenario_id: int, error: str) -> str:
    return f"Orbit couldn't read {name_scenario(scenario_id)}: {error}"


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


def word_scenario(loaded: LoadedScenario) -> str:
    stored, written = loaded.stored, loaded.written
    scenario = stored.scenario
    command = shlex.join(written.command) if written.command else "none yet"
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
    last = (*_word_last_seed(loaded.last_seed), *_word_last_output(loaded.last_output))
    return "\n".join((*head, *_word_files(written.files), *last))


def _word_last_seed(seed: int | None) -> tuple[str, ...]:
    return () if seed is None else (f"\nLast seed: {seed}",)


def _word_last_output(output: str | None) -> tuple[str, ...]:
    return () if output is None else (f"\nLast output:\n\n{output}",)


def _word_files(files: Mapping[str, str]) -> tuple[str, ...]:
    if not files:
        return ("Files: none yet.",)
    return tuple(f"\n## {HIDDEN_PREFIX}{path}\n\n{text}" for path, text in sorted(files.items()))
