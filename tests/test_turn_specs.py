"""The container an agent's turn runs in: from its image, as the mapped user with the
container's home and its variables, with its binds and home files, on its workspace's run network
alone, labelled with its workspace, task, role and turn."""

from dataclasses import replace

from orbit.agent.domain.containers import STARTED_BY_LABEL, WORKSPACE_LABEL, BindMount, RunNetwork
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.mounts import AGENT_HOME
from orbit.agent.domain.turn_specs import (
    ROLE_LABEL,
    TASK_LABEL,
    TURN_LABEL,
    TurnFacts,
    TurnSpecParts,
    build_turn_spec,
)

TURN = TurnFacts("ws1", "7", "coder", "agent-3", "serve-0123456789abcdef")
BIND = BindMount("/state/checkouts/ws1/coder", "/state/checkouts/ws1/coder", "writable")
PARTS = TurnSpecParts(
    "sha256:slice", (BIND,), {".claude/settings.json": "{}\n"}, TURN, convert_megabytes(4096)
)


def test_a_turns_container_runs_its_image_as_the_mapped_user_on_its_run_network() -> None:
    spec = build_turn_spec(PARTS)
    assert (spec.image, spec.identity, spec.network) == (
        "sha256:slice",
        "mapped",
        RunNetwork("ws1"),
    )
    assert (spec.binds, spec.env) == ((BIND,), {"HOME": AGENT_HOME})
    assert (spec.memory, spec.cpus) == (convert_megabytes(4096), None)


def test_a_turns_container_gets_its_variables_beside_its_home() -> None:
    env = {"HTTPS_PROXY": "http://orbit-gateway-r1:3128", "HOME": "/elsewhere"}

    spec = build_turn_spec(replace(PARTS, env=env))

    assert spec.env == {"HTTPS_PROXY": "http://orbit-gateway-r1:3128", "HOME": AGENT_HOME}


def test_a_turns_container_without_a_memory_limit_has_none() -> None:
    assert build_turn_spec(replace(PARTS, memory=None)).memory is None


def test_a_turns_container_gets_its_home_files() -> None:
    assert build_turn_spec(PARTS).home_files == {".claude/settings.json": "{}\n"}


def test_a_turns_container_is_labelled_with_its_workspace_task_role_turn_and_starter() -> None:
    assert build_turn_spec(PARTS).labels == {
        STARTED_BY_LABEL: "serve-0123456789abcdef",
        WORKSPACE_LABEL: "ws1",
        TASK_LABEL: "7",
        ROLE_LABEL: "coder",
        TURN_LABEL: "agent-3",
    }


def test_a_turns_container_is_a_turns_and_never_asks_for_the_test_podman() -> None:
    spec = build_turn_spec(PARTS)

    assert (spec.kind, spec.test_access) == ("turn", "none")
