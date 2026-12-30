import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner, Result

from orbit.agent.external.run_file import RunFile
from orbit.cli import app
from orbit.cli.habitat import NO_SERVE
from orbit.headless.exchange_progress import CLOSED
from orbit.headless.habitat_progress import CONFIRMED, DETACHED, Proven
from orbit.protocol import (
    INVALID,
    NOT_CONFIGURED,
    UNKNOWN,
    Attach,
    BuildHabitat,
    CommandAccepted,
    ConfirmHabitat,
    Event,
    HabitatAwaiting,
    HabitatChanged,
    HabitatProgress,
    HabitatState,
    HabitatStep,
    Hello,
    MemoryUse,
    ReadMemoryUse,
    RoleMemoryUse,
)
from orbit.protocol.habitats import (
    NO_HABITAT_DOCKERFILE,
    NOTHING_AWAITING,
    word_confirm_refusal,
    word_habitat_refusal,
)
from tests.cli_fakes import Joined
from tests.overview_fakes import (
    REPOSITORY,
    WORKSPACE,
    FakeConnection,
    greeting_at,
    refusing,
    snapshot,
)
from tests.server_fakes import URL

runner = CliRunner()

DIGEST = "sha256:0123456789abcdef0123"


def habitat(state: HabitatState, **fields: Any) -> HabitatChanged:
    return HabitatChanged(
        workspace_id=WORKSPACE,
        state=state,
        source="repository",
        dockerfile_path="Dockerfile",
        **fields,
    )


PROVEN = habitat("proven", digest=DIGEST, proven_at=datetime(2026, 12, 13, 12, 0, tzinfo=UTC))


def viewing_habitat(shown: HabitatChanged | None) -> Any:
    return lambda command_id: (snapshot().model_copy(update={"habitat": shown}),)


def _habitat(*args: str) -> Result:
    return runner.invoke(app, ["habitat", *args])


@pytest.fixture
def joined(monkeypatch: pytest.MonkeyPatch, state: Path, token_file: Path) -> Joined:
    fake = Joined(FakeConnection({Attach: viewing_habitat(PROVEN)}))
    monkeypatch.setattr("orbit.cli.finding.accepts", fake.accepts)
    monkeypatch.setattr("orbit.cli.joined.open_session", fake.open_session)
    RunFile(state).write(URL, os.getpid(), None)
    return fake


def test_status_says_a_proven_habitats_state_and_short_digest(joined: Joined) -> None:
    result = _habitat("status")

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == REPOSITORY
    assert "  state: proven" in lines
    assert "  digest: 0123456789ab" in lines
    assert joined.connection.closed


def test_status_says_no_habitat_for_a_snapshot_without_one(joined: Joined) -> None:
    joined.connection.answers[Attach] = viewing_habitat(None)

    result = _habitat("status", WORKSPACE)

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [REPOSITORY, "  no habitat"]


def test_status_of_a_workspace_not_served_exits_1(joined: Joined) -> None:
    result = _habitat("status", "elsewhere")

    assert result.exit_code == 1
    assert "No workspace elsewhere is served" in result.stderr


def test_status_without_a_running_orbit_serve_exits_1_saying_so() -> None:
    result = _habitat("status")

    assert result.exit_code == 1
    assert result.stderr.strip() == NO_SERVE


def test_build_refused_says_why_and_exits_1(joined: Joined) -> None:
    reason = word_habitat_refusal(NO_HABITAT_DOCKERFILE)
    joined.connection.answers[BuildHabitat] = refusing(NOT_CONFIGURED, reason)

    result = _habitat("build", WORKSPACE)

    assert result.exit_code == 1
    assert result.stderr.strip() == reason


def building(*events: Event) -> Any:
    return lambda command_id: (CommandAccepted(command_id=command_id), *events)


def test_build_says_each_line_and_change_then_exits_0_once_proven(joined: Joined) -> None:
    joined.connection.answers[BuildHabitat] = building(
        habitat("building"),
        HabitatProgress(workspace_id=WORKSPACE, phase="build", line="step 1"),
        PROVEN,
    )

    result = _habitat("build", WORKSPACE)

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "Habitat building.",
        "build: step 1",
        "Habitat proven: 0123456789ab.",
    ]
    assert BuildHabitat(workspace_id=WORKSPACE) in joined.connection.commands
    assert joined.connection.closed


def test_build_broken_says_its_failure_and_exits_1(joined: Joined) -> None:
    joined.connection.answers[BuildHabitat] = building(habitat("broken", failure="Lint failed."))

    result = _habitat("build", WORKSPACE)

    assert result.exit_code == 1
    assert result.stdout.splitlines() == ["Habitat broken.", "  Lint failed."]


def test_build_of_the_current_directory_builds_its_workspace(
    joined: Joined, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    joined.connection.answers[Hello] = greeting_at(str(tmp_path.resolve()))
    joined.connection.answers[BuildHabitat] = building(PROVEN)

    result = _habitat("build")

    assert result.exit_code == 0, result.output
    assert BuildHabitat(workspace_id=WORKSPACE) in joined.connection.commands


def test_build_losing_the_connection_while_following_exits_1(joined: Joined) -> None:
    def accept_then_end(command_id: str) -> Sequence[Event]:
        joined.connection.end()
        return (CommandAccepted(command_id=command_id),)

    joined.connection.answers[BuildHabitat] = accept_then_end

    result = _habitat("build", WORKSPACE)

    assert result.exit_code == 1
    assert result.stderr.strip() == CLOSED


def test_ctrl_c_while_following_detaches_and_exits_130(
    joined: Joined, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def interrupted(*args: object) -> Proven:
        raise KeyboardInterrupt

    monkeypatch.setattr("orbit.cli.habitat.build_habitat", interrupted)

    result = _habitat("build", WORKSPACE)

    assert result.exit_code == 130
    assert result.stdout.strip() == DETACHED
    assert joined.connection.closed


AWAITING = HabitatAwaiting(
    dockerfile_path="Containerfile",
    verify=(HabitatStep(name="Tests", command=("pytest",)),),
    allowed_hosts=("pypi.org",),
    notes="Wolfi.",
)


def test_status_says_a_change_awaiting_confirmation_and_how_to_confirm_it(joined: Joined) -> None:
    joined.connection.answers[Attach] = viewing_habitat(habitat("none", awaiting=AWAITING))

    result = _habitat("status", WORKSPACE)

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[-2:] == [
        "  awaiting confirmation: new hosts pypi.org; verify steps Tests (pytest)",
        "    confirm it with orbit habitat confirm",
    ]


def test_confirm_says_the_change_awaiting_then_confirms_exactly_it(joined: Joined) -> None:
    joined.connection.answers[Attach] = viewing_habitat(habitat("none", awaiting=AWAITING))

    result = _habitat("confirm", WORKSPACE)

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "Confirming the waiting habitat change to Containerfile, last stage:",
        "  new hosts pypi.org; verify steps Tests (pytest)",
        "notes:",
        "  Wolfi.",
        CONFIRMED,
    ]
    assert joined.connection.commands[-1] == ConfirmHabitat(
        workspace_id=WORKSPACE, verify=AWAITING.verify, allowed_hosts=AWAITING.allowed_hosts
    )
    assert joined.connection.closed


def test_confirm_with_nothing_awaiting_says_the_refusal_and_exits_1(joined: Joined) -> None:
    reason = word_confirm_refusal(NOTHING_AWAITING)
    joined.connection.answers[ConfirmHabitat] = refusing(INVALID, reason)

    result = _habitat("confirm", WORKSPACE)

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.strip() == reason
    assert joined.connection.commands[-1] == ConfirmHabitat(workspace_id=WORKSPACE)


def answering_memory(*roles: RoleMemoryUse) -> Any:
    return lambda command_id: (
        MemoryUse(workspace_id=WORKSPACE, roles=roles),
        CommandAccepted(command_id=command_id),
    )


def test_memory_lists_each_roles_turns_typical_and_highest_use_size_and_kills(
    joined: Joined,
) -> None:
    joined.connection.answers[ReadMemoryUse] = answering_memory(
        RoleMemoryUse(
            role="coder", turns=12, typical_mb=640, highest_mb=980, held_mb=1024, kills=1
        ),
        RoleMemoryUse(role="reviewer", turns=3, typical_mb=210, highest_mb=260, kills=0),
    )

    result = _habitat("memory")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        REPOSITORY,
        "  role      turns  typical  highest      held  kills",
        "  coder        12   640 MB   980 MB   1024 MB      1",
        "  reviewer      3   210 MB   260 MB  no limit      0",
    ]
    assert joined.connection.commands[-1] == ReadMemoryUse(workspace_id=WORKSPACE)
    assert not any(isinstance(command, Attach) for command in joined.connection.commands)
    assert joined.connection.closed


def test_memory_of_a_named_workspace_with_no_turns_says_so(joined: Joined) -> None:
    joined.connection.answers[ReadMemoryUse] = answering_memory()

    result = _habitat("memory", WORKSPACE)

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [REPOSITORY, "  no turns recorded"]


def test_memory_of_a_workspace_not_served_exits_1_asking_nothing(joined: Joined) -> None:
    result = _habitat("memory", "elsewhere")

    assert result.exit_code == 1
    assert "No workspace elsewhere is served" in result.stderr
    assert not any(isinstance(command, ReadMemoryUse) for command in joined.connection.commands)


def test_memory_refused_says_why_and_exits_1(joined: Joined) -> None:
    joined.connection.answers[ReadMemoryUse] = refusing(UNKNOWN, "No workspace.")

    result = _habitat("memory", WORKSPACE)

    assert result.exit_code == 1
    assert result.stderr.strip() == "No workspace."


def test_memory_without_a_running_orbit_serve_exits_1_saying_so() -> None:
    result = _habitat("memory")

    assert result.exit_code == 1
    assert result.stderr.strip() == NO_SERVE
