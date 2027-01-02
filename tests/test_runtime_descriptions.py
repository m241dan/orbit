import pytest

from orbit.agent.domain.runtimes import (
    CLAUDE,
    KIRO,
    RUNTIME_NAMES,
    RuntimeDescription,
    describe_missing_executable,
    word_missing_program,
)
from orbit.agent.external import claude_cli, kiro_acp_runner
from orbit.agent.external.claude_cli import ClaudeCliRunner
from orbit.agent.external.kiro_acp_runner import KiroAcpRunner
from orbit.agent.external.runtimes import RUNNERS, describe_runtimes, list_runtime_names
from orbit.protocol import DEFAULT_RUNTIME
from tests.agent_fakes import agents_for


def test_the_runners_are_those_of_each_runtime_this_version_knows_in_order() -> None:
    assert tuple(RUNNERS) == RUNTIME_NAMES
    assert {CLAUDE: ClaudeCliRunner, KIRO: KiroAcpRunner} == RUNNERS


def test_each_runtimes_description_comes_from_its_launcher() -> None:
    assert describe_runtimes()[CLAUDE] is ClaudeCliRunner.description
    assert describe_runtimes()[KIRO] is KiroAcpRunner.description


@pytest.mark.parametrize(
    ("runtime", "description"),
    [
        (CLAUDE, RuntimeDescription("Claude", "claude")),
        (KIRO, RuntimeDescription("Kiro", "kiro-cli")),
    ],
)
def test_each_runtime_is_its_cli_under_the_name_the_notes_give_it(
    runtime: str, description: RuntimeDescription
) -> None:
    assert describe_runtimes()[runtime] == description


def test_the_notes_name_each_runtime_as_its_description_does() -> None:
    assert list_runtime_names() == {CLAUDE: "Claude", KIRO: "Kiro"}


@pytest.mark.parametrize(
    ("hint", "named"),
    [
        (kiro_acp_runner.MISSING_HINT, "Kiro CLI (kiro-cli)"),
        (claude_cli.MISSING_HINT, "Claude CLI (claude)"),
        (
            describe_missing_executable(RuntimeDescription("Claude", "claude-next")),
            "Claude CLI (claude-next)",
        ),
    ],
)
def test_a_missing_cli_hint_names_its_executable_and_the_tools_image_setting(
    hint: str, named: str
) -> None:
    assert hint == f"Is the {named} in the habitat's tools image ([habitats] tools_image)?"


@pytest.mark.parametrize(
    ("program", "executable", "named"),
    [
        ("the Kiro CLI", "kiro-cli", "the Kiro CLI (kiro-cli)"),
        ("busybox", "busybox", "busybox"),
    ],
    ids=["separate executable", "program is its executable"],
)
def test_a_missing_program_names_its_executable_only_when_it_differs(
    program: str, executable: str, named: str
) -> None:
    assert word_missing_program(program, executable) == (
        f"Is {named} in the habitat's tools image ([habitats] tools_image)?"
    )


def test_claude_is_the_protocols_default_runtime() -> None:
    assert CLAUDE == DEFAULT_RUNTIME


def test_agents_name_a_runtime_as_their_runtime_names_say() -> None:
    agents, _ = agents_for(runtime_names={KIRO: "Kiro"})
    assert agents.word_runtime(KIRO) == "Kiro"


def test_agents_name_a_runtime_without_a_name_of_its_own_by_its_name() -> None:
    agents, _ = agents_for(runtime_names={})
    assert agents.word_runtime(CLAUDE) == "claude"
