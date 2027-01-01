from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.domain.proving import MAX_PROOF_BYTES
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.scenario_tools import (
    BAD_ADDS,
    BAD_SENTENCE,
    MAX_LIVE_SCENARIOS,
    MAX_SCENARIO_PROPOSALS,
    NO_COPY,
    NO_INTERFACE,
    NO_NEEDS,
    NO_SCENARIO_ID,
    NO_TITLE,
    NO_WITHOUT,
    TOO_MANY_FILES,
    TOO_MANY_LIVE,
    TOO_MANY_PROPOSALS,
    ScenarioProposal,
    ScenarioSave,
    key_scenario_files,
    read_scenario_id,
    read_scenario_proposal,
    read_scenario_save,
    refuse_copyless,
    refuse_live_scenario,
    refuse_scenario_proposal,
    word_scenario,
    word_scenario_list,
    word_scenario_saved,
    word_scenario_unloaded,
)
from orbit.agent.domain.scenarios import (
    NO_COMMAND,
    NO_FILES,
    LoadedScenario,
    Scenario,
    ScenarioFiles,
    ScenarioRefused,
    StoredScenario,
)
from tests.scenario_helpers import SCENARIO as LATE_LOGIN

TASKS = ("1", "2", "3")

PROPOSAL: dict[str, Any] = {
    "title": "A late login is refused",
    "sentence": "Given an expired token, When a user logs in, Then the login is refused.",
    "needs": ["2", "3"],
    "interface": "POST /login",
    "without": "someone types 10,000 hours and one test runs for over a year",
}

SAVE: dict[str, Any] = {
    "id": 1,
    "files": [".orbit-hidden/test_x.py"],
    "command": ["uv", "run", "pytest", ".orbit-hidden/test_x.py"],
}

SCENARIO = replace(
    LATE_LOGIN,
    sentence="Given an expired token, When a user logs in, Then the login is refused.",
    interface="POST /login",
    needs=("2", "3"),
    at=datetime(2026, 12, 28, 9, 30, tzinfo=UTC),
)


def test_a_valid_proposal_parses() -> None:
    assert read_scenario_proposal(PROPOSAL, TASKS) == ScenarioProposal(
        "A late login is refused",
        "Given an expired token, When a user logs in, Then the login is refused.",
        ("2", "3"),
        "POST /login",
        "someone types 10,000 hours and one test runs for over a year",
    )


def test_a_proposal_keeps_the_rule_it_adds_stripped() -> None:
    proposal = read_scenario_proposal({**PROPOSAL, "adds": "  a limit of one week "}, TASKS)
    assert isinstance(proposal, ScenarioProposal)
    assert proposal.adds == "a limit of one week"


@pytest.mark.parametrize("adds", [None, "", "   "])
def test_a_proposal_with_an_empty_or_blank_adds_adds_none(adds: str | None) -> None:
    proposal = read_scenario_proposal({**PROPOSAL, "adds": adds}, TASKS)
    assert isinstance(proposal, ScenarioProposal)
    assert proposal.adds is None


def test_a_proposal_takes_the_sentences_words_in_any_case() -> None:
    sentence = "Given an expired token, when a user logs in, then the login is refused."
    proposal = read_scenario_proposal({**PROPOSAL, "sentence": sentence}, TASKS)
    assert isinstance(proposal, ScenarioProposal)


def test_a_proposal_names_each_needed_task_once() -> None:
    proposal = read_scenario_proposal({**PROPOSAL, "needs": ["2", " 2", "3"]}, TASKS)
    assert isinstance(proposal, ScenarioProposal)
    assert proposal.needs == ("2", "3")


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"title": ""}, NO_TITLE),
        ({"title": "   "}, NO_TITLE),
        ({"title": "A late login\nis refused"}, NO_TITLE),
        ({"title": "x" * 121}, NO_TITLE),
        ({"sentence": "Given an expired token, Then the login is refused."}, BAD_SENTENCE),
        ({"sentence": "Given a token, Then it's refused, When a user logs in."}, BAD_SENTENCE),
        ({"sentence": "When a user logs in, Given a token, Then it's refused."}, BAD_SENTENCE),
        ({"sentence": "Given a token,\nWhen a user logs in, Then it's refused."}, BAD_SENTENCE),
        ({"sentence": "Given a token, When it logs in, Then " + "x" * 500}, BAD_SENTENCE),
        ({"sentence": "Givenness, Whenever, Thence."}, BAD_SENTENCE),
        ({"needs": ["2", "9"]}, "Task 9 isn't on the board; needs names its tasks."),
        ({"needs": []}, NO_NEEDS),
        ({"needs": ["  "]}, NO_NEEDS),
        ({"needs": "2"}, NO_NEEDS),
        ({"interface": ""}, NO_INTERFACE),
        ({"interface": "x" * 2001}, NO_INTERFACE),
        ({"without": None}, NO_WITHOUT),
        ({"without": ""}, NO_WITHOUT),
        ({"without": "   "}, NO_WITHOUT),
        ({"without": "one test\nruns for a year"}, NO_WITHOUT),
        ({"without": "x" * 201}, NO_WITHOUT),
        ({"adds": "a limit\nof one week"}, BAD_ADDS),
        ({"adds": "x" * 201}, BAD_ADDS),
    ],
)
def test_a_proposal_is_refused(change: dict[str, Any], refusal: str) -> None:
    assert read_scenario_proposal({**PROPOSAL, **change}, TASKS) == ArgumentsRefused(refusal)


def test_a_proposal_left_without_its_without_line_is_refused() -> None:
    unexplained = {key: value for key, value in PROPOSAL.items() if key != "without"}
    assert read_scenario_proposal(unexplained, TASKS) == ArgumentsRefused(NO_WITHOUT)


def test_the_why_refusals_name_their_limit() -> None:
    assert NO_WITHOUT == (
        "Say in one line of at most 200 characters what goes wrong without this behaviour."
    )
    assert BAD_ADDS == (
        "Name in one line of at most 200 characters the rule your design doesn't state, or leave"
        " adds out."
    )


def test_a_proposal_at_the_limits_parses() -> None:
    sentence = "Given a token, When it logs in, Then " + "x" * (500 - 37)
    limits = {
        "title": "x" * 120,
        "sentence": sentence,
        "interface": "x" * 2000,
        "without": "x" * 200,
        "adds": "x" * 200,
    }
    assert len(sentence) == 500
    assert isinstance(read_scenario_proposal({**PROPOSAL, **limits}, TASKS), ScenarioProposal)


def test_a_valid_save_parses() -> None:
    assert read_scenario_save(SAVE) == ScenarioSave(
        1,
        (".orbit-hidden/test_x.py",),
        ("uv", "run", "pytest", ".orbit-hidden/test_x.py"),
    )


def test_a_save_names_each_file_once() -> None:
    files = [".orbit-hidden/test_x.py", ".orbit-hidden/test_x.py"]
    save = read_scenario_save({**SAVE, "files": files})
    assert isinstance(save, ScenarioSave)
    assert save.files == (".orbit-hidden/test_x.py",)


def word_outside(path: str) -> str:
    return f"{path} isn't under .orbit-hidden/; write the scenario's files there."


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"files": ["../x"]}, word_outside("../x")),
        ({"files": [".orbit-hidden/../x"]}, word_outside(".orbit-hidden/../x")),
        ({"files": ["tests/test_x.py"]}, word_outside("tests/test_x.py")),
        ({"files": ["/abs/.orbit-hidden/x"]}, word_outside("/abs/.orbit-hidden/x")),
        ({"files": [".orbit-hidden/"]}, word_outside(".orbit-hidden/")),
        ({"files": [".orbit-hidden"]}, word_outside(".orbit-hidden")),
        ({"files": [f".orbit-hidden/test_{n}.py" for n in range(21)]}, TOO_MANY_FILES),
        ({"files": []}, NO_FILES),
        ({"files": [], "command": []}, NO_FILES),
        (
            {"files": [f".orbit-hidden/test_{n}.py" for n in range(21)], "command": []},
            TOO_MANY_FILES,
        ),
        ({"command": []}, NO_COMMAND),
        ({"command": ["  ", "x"]}, NO_COMMAND),
        ({"id": "1"}, NO_SCENARIO_ID),
        ({"id": True}, NO_SCENARIO_ID),
        ({"id": 0}, NO_SCENARIO_ID),
        ({"id": 2**63}, NO_SCENARIO_ID),
    ],
)
def test_a_save_is_refused(change: dict[str, Any], refusal: str) -> None:
    assert read_scenario_save({**SAVE, **change}) == ArgumentsRefused(refusal)


def test_a_save_takes_twenty_files() -> None:
    files = [f".orbit-hidden/test_{n}.py" for n in range(20)]
    assert isinstance(read_scenario_save({**SAVE, "files": files}), ScenarioSave)


def test_a_scenario_id_is_read_from_id() -> None:
    assert read_scenario_id({"id": 4}) == 4
    assert read_scenario_id({}) == ArgumentsRefused(NO_SCENARIO_ID)


def test_the_thirty_first_proposal_of_a_run_is_refused() -> None:
    assert refuse_scenario_proposal(MAX_SCENARIO_PROPOSALS - 1) is None
    assert refuse_scenario_proposal(MAX_SCENARIO_PROPOSALS) == TOO_MANY_PROPOSALS
    assert TOO_MANY_PROPOSALS == "A task proposes at most 30 scenarios."


def test_only_an_agent_working_in_a_copy_may_save_files() -> None:
    assert refuse_copyless("copy") is None
    assert [refuse_copyless(kind) for kind in ("worktree", "snapshot", "checkout", "none")] == [
        NO_COPY
    ] * 4


def test_files_are_keyed_by_their_path_inside_the_hidden_folder() -> None:
    changed = {".orbit-hidden/test_x.py": "x", ".orbit-hidden/sub/y.py": "y", "other.py": "z"}
    keyed = key_scenario_files([".orbit-hidden/test_x.py", ".orbit-hidden/sub/y.py"], changed)
    assert keyed == {"test_x.py": "x", "sub/y.py": "y"}


@pytest.mark.parametrize(
    ("changed", "refusal"),
    [
        ({}, ".orbit-hidden/test_x.py isn't among your copy's new files."),
        (
            {".orbit-hidden/test_x.py": None},
            ".orbit-hidden/test_x.py isn't among your copy's new files.",
        ),
    ],
)
def test_a_file_the_copy_didnt_add_is_refused(changed: dict[str, str | None], refusal: str) -> None:
    assert key_scenario_files([".orbit-hidden/test_x.py"], changed) == ScenarioRefused(refusal)


def test_files_over_the_cap_are_refused_naming_the_sizes() -> None:
    changed = {".orbit-hidden/a.py": "x" * MAX_PROOF_BYTES, ".orbit-hidden/b.py": "x" * 100_000}
    keyed = key_scenario_files([".orbit-hidden/a.py", ".orbit-hidden/b.py"], changed)
    assert keyed == ScenarioRefused(
        "Your scenario's files hold 362 KB, over the 262 KB a scenario may hold."
    )


def test_files_one_byte_over_the_cap_are_refused_as_a_scenarios() -> None:
    changed = {".orbit-hidden/a.py": "x" * MAX_PROOF_BYTES, ".orbit-hidden/b.py": "x"}
    keyed = key_scenario_files([".orbit-hidden/a.py", ".orbit-hidden/b.py"], changed)
    assert keyed == ScenarioRefused(
        "Your scenario's files hold 262 KB, over the 262 KB a scenario may hold."
    )


def test_files_filling_the_cap_are_kept() -> None:
    changed = {".orbit-hidden/test_x.py": "x" * MAX_PROOF_BYTES}
    assert key_scenario_files([".orbit-hidden/test_x.py"], changed) == {
        "test_x.py": "x" * MAX_PROOF_BYTES
    }


def test_a_saved_reply_counts_the_files() -> None:
    assert word_scenario_saved(2, 1) == (
        "Saved S2: 1 file. It runs once it's written and the tasks it needs have landed."
    )
    assert word_scenario_saved(2, 3).startswith("Saved S2: 3 files.")


def test_the_list_has_a_line_per_scenario_with_its_state() -> None:
    second = StoredScenario(
        2, Scenario(**{**SCENARIO.__dict__, "title": "A fresh login is let in", "needs": ("1",)})
    )
    first = StoredScenario(1, SCENARIO)
    assert word_scenario_list([first, second]) == (
        "S1 [draft, waiting] A late login is refused (needs 2, 3)\n"
        "S2 [draft, waiting] A fresh login is let in (needs 1)"
    )


def test_an_empty_list_says_there_are_none() -> None:
    assert word_scenario_list([]) == "No scenarios yet."


def test_a_scenario_reads_with_its_state_attempts_command_and_files() -> None:
    written = Scenario(
        **{
            **SCENARIO.__dict__,
            "writing": "written",
            "write_attempts": 2,
            "fix_attempts": 1,
            "approval": "approved",
            "status": "failing",
        }
    )
    files = ScenarioFiles(
        {"test_x.py": "def test_x(): ...", "a/b.py": "B = 1"},
        ("uv", "run", "pytest", ".orbit-hidden/test x.py"),
    )
    assert word_scenario(LoadedScenario(StoredScenario(3, written), files)) == (
        "S3: A late login is refused\n"
        "Sentence: Given an expired token, When a user logs in, Then the login is refused.\n"
        "Interface: POST /login\n"
        "Needs: 2, 3\n"
        "Approval: approved\n"
        "Status: failing\n"
        "Write attempts: 2\n"
        "Fix attempts: 1\n"
        "Command: uv run pytest '.orbit-hidden/test x.py'\n"
        "\n## .orbit-hidden/a/b.py\n\nB = 1\n"
        "\n## .orbit-hidden/test_x.py\n\ndef test_x(): ..."
    )


def test_an_unwritten_scenario_reads_with_no_command_or_files() -> None:
    text = word_scenario(LoadedScenario(StoredScenario(1, SCENARIO), ScenarioFiles({}, ())))
    assert text.endswith("Command: none yet\nFiles: none yet.")


def test_a_scenario_with_a_last_output_reads_with_it_after_its_files() -> None:
    files = ScenarioFiles({"test_x.py": "def test_x(): ..."}, ("pytest",))
    loaded = LoadedScenario(StoredScenario(1, SCENARIO), files, "E   ImportError: no module x")
    assert word_scenario(loaded).endswith(
        "\n## .orbit-hidden/test_x.py\n\ndef test_x(): ...\n"
        "\nLast output:\n\nE   ImportError: no module x"
    )


def test_a_loaded_scenarios_repr_leaves_out_its_last_output() -> None:
    loaded = LoadedScenario(StoredScenario(1, SCENARIO), ScenarioFiles({}, ()), "secret-out")
    assert "secret-out" not in repr(loaded)


def test_an_unread_scenario_is_worded_by_its_name_and_the_error() -> None:
    assert word_scenario_unloaded(4, "disk I/O error") == "Orbit couldn't read S4: disk I/O error"


def make_live_scenarios(count: int, status: str = "waiting") -> list[StoredScenario]:
    scenario = Scenario(**{**SCENARIO.__dict__, "status": status})
    return [StoredScenario(number, scenario) for number in range(1, count + 1)]


def test_a_session_below_the_live_cap_may_take_another_scenario() -> None:
    assert refuse_live_scenario(make_live_scenarios(MAX_LIVE_SCENARIOS - 1)) is None


def test_a_session_at_the_live_cap_is_refused_another_scenario_with_its_wording() -> None:
    refusal = refuse_live_scenario(make_live_scenarios(MAX_LIVE_SCENARIOS))
    assert refusal == ScenarioRefused(TOO_MANY_LIVE)
    assert (
        f"A session keeps at most {MAX_LIVE_SCENARIOS} scenarios that aren't retired;"
        " retire one before proposing another."
    ) == TOO_MANY_LIVE


def test_retired_scenarios_dont_count_toward_the_live_cap() -> None:
    held = [*make_live_scenarios(MAX_LIVE_SCENARIOS - 1), *make_live_scenarios(5, "retired")]
    assert refuse_live_scenario(held) is None
