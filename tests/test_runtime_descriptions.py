"""What each runtime is, as its launcher describes it: the executable start-up looks for, what to
do to install it, the oldest version orbit accepts, and the name the notes give it."""

from orbit.agent.domain.runtimes import (
    CLAUDE,
    KIRO,
    RUNTIME_NAMES,
    MinimumVersion,
    RuntimeDescription,
    describe_missing_executable,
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


def test_claude_is_claude_codes_cli_of_any_version() -> None:
    expected = RuntimeDescription("Claude", "claude", "Install Claude Code")
    assert describe_runtimes()[CLAUDE] == expected


def test_kiro_is_kiros_cli_at_2_32_0_or_later() -> None:
    expected = RuntimeDescription(
        "Kiro",
        "kiro-cli",
        "Install the Kiro CLI and log in",
        MinimumVersion((2, 32, 0), "--version", "Update the Kiro CLI"),
    )
    assert describe_runtimes()[KIRO] == expected


def test_the_notes_name_each_runtime_as_its_description_does() -> None:
    assert list_runtime_names() == {CLAUDE: "Claude", KIRO: "Kiro"}


def test_kiros_missing_cli_hint_names_its_executable() -> None:
    assert kiro_acp_runner.MISSING_HINT == "Is the Kiro CLI (kiro-cli) installed and on PATH?"


def test_claudes_missing_cli_hint_names_its_executable() -> None:
    assert claude_cli.MISSING_HINT == "Is the Claude CLI (claude) installed and on PATH?"


def test_a_missing_cli_hint_follows_its_descriptions_executable() -> None:
    description = RuntimeDescription("Claude", "claude-next", "Install Claude Code")
    assert describe_missing_executable(description) == (
        "Is the Claude CLI (claude-next) installed and on PATH?"
    )


def test_claude_is_the_protocols_default_runtime() -> None:
    assert CLAUDE == DEFAULT_RUNTIME


def test_agents_name_a_runtime_as_their_runtime_names_say() -> None:
    agents, _ = agents_for(runtime_names={KIRO: "Kiro"})
    assert agents.word_runtime(KIRO) == "Kiro"


def test_agents_name_a_runtime_without_a_name_of_its_own_by_its_name() -> None:
    agents, _ = agents_for(runtime_names={})
    assert agents.word_runtime(CLAUDE) == "claude"
