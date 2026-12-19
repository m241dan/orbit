"""The Podman adapter's networks and gateway, against the stand-in ``podman`` of
``tests/fake_podman.py``: readying the gateway, and removing a workspace's run network."""

import asyncio
import json
import sys
from collections.abc import Callable
from ipaddress import IPv4Network
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.application.ports import StartedContainer
from orbit.agent.domain.containers import RUNNER_LABEL, WORKSPACE_LABEL, ContainerSpec, RunNetwork
from orbit.agent.domain.egress import EgressList, EgressOpen
from orbit.agent.domain.runner_networks import (
    GATEWAY_LABEL,
    NETWORK_LABEL,
    GatewaySettings,
    GatewayTarget,
    NetworkRemoval,
    build_allow_write_arguments,
)
from orbit.agent.external.podman_runner import (
    ContainerRefused,
    PodmanFailed,
    PodmanRunner,
    RunnerSettings,
)
from tests.waiting import eventually, never_awaited

FAKE_PODMAN = Path(__file__).parent / "fake_podman.py"

RUNNER_ID = "r1"
IMAGE = "localhost/orbit:latest"
POOL = IPv4Network("10.213.0.0/16")
TARGET = GatewayTarget("orbit", 18779, "w1")
UPSTREAM = "http://orbit:18779/mcp"
URL = "http://orbit-gateway-r1:8080/mcp"

EGRESS = {
    "name": "orbit-egress-r1",
    "labels": {RUNNER_LABEL: RUNNER_ID, NETWORK_LABEL: "egress"},
    "subnets": [{"subnet": "10.213.0.0/24", "gateway": "10.213.0.1"}],
}
RUN_W1 = {
    "name": "orbit-run-r1-w1",
    "labels": {RUNNER_LABEL: RUNNER_ID, NETWORK_LABEL: "run", WORKSPACE_LABEL: "w1"},
    "subnets": [{"subnet": "10.213.1.0/24"}],
    "internal": True,
}
RUN_W0 = {
    "name": "orbit-run-r1-w0",
    "labels": {RUNNER_LABEL: RUNNER_ID, NETWORK_LABEL: "run", WORKSPACE_LABEL: "w0"},
    "subnets": [{"subnet": "10.213.1.0/24"}],
}
PODMAN_DEFAULT = {"name": "podman", "subnets": [{"subnet": "10.88.0.0/16"}]}


def gateway(
    upstream: str = UPSTREAM, state: str = "running", networks: tuple[str, ...] = ()
) -> dict[str, Any]:
    """A gateway container as ``ps`` lists it."""
    return {
        "Id": "gw",
        "Image": IMAGE,
        "Labels": {RUNNER_LABEL: RUNNER_ID, GATEWAY_LABEL: upstream},
        "State": state,
        "Networks": list(networks),
    }


def make_runner(
    tmp_path: Path, scenario: dict[str, Any], image: str | None = IMAGE
) -> tuple[PodmanRunner, Path]:
    """A runner whose Podman is the stand-in answering ``scenario``, with the gateway image
    ``image``, and the scenario's path."""
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps(scenario))
    podman = (sys.executable, str(FAKE_PODMAN), str(scenario_path))
    return PodmanRunner(
        podman, RUNNER_ID, [], RunnerSettings(gateway=GatewaySettings(image, POOL))
    ), scenario_path


def argvs(scenario_path: Path) -> list[list[str]]:
    """The arguments of each call the stand-in recorded, oldest first."""
    path = Path(f"{scenario_path}.calls")
    if not path.exists():
        return []
    return [json.loads(line)["argv"] for line in path.read_text().splitlines()]


def find_indexes(calls: list[list[str]], matches: Callable[[list[str]], bool]) -> list[int]:
    """The positions in ``calls`` of the calls ``matches`` picks."""
    return [index for index, call in enumerate(calls) if matches(call)]


def answer(listed: list[dict[str, Any]]) -> dict[str, str]:
    return {"stdout": json.dumps(listed)}


NETWORK_LS = ["network", "ls", "--format", "json"]
GATEWAY_PS = [
    "ps",
    "--all",
    "--format",
    "json",
    "--filter",
    f"label={RUNNER_LABEL}={RUNNER_ID}",
    "--filter",
    f"label={GATEWAY_LABEL}",
]


def run_gateway(*networks: str) -> list[str]:
    """The arguments that start the gateway on ``networks``."""
    return [
        "run",
        "--detach",
        "--init",
        "--name",
        "orbit-gateway-r1",
        "--label",
        f"{RUNNER_LABEL}={RUNNER_ID}",
        "--label",
        f"{GATEWAY_LABEL}={UPSTREAM}",
        *(argument for network in networks for argument in ("--network", network)),
        "--entrypoint",
        "orbit",
        IMAGE,
        "egress",
        "--listen",
        "0.0.0.0:8080",
        "--upstream",
        UPSTREAM,
        "--proxy-listen",
        "0.0.0.0:3128",
        "--allow-file",
        "/tmp/orbit-gateway-allow.json",
    ]


WRITE_ALLOW = list(build_allow_write_arguments(RUNNER_ID))
"""The arguments that write the gateway's allow file."""


async def test_a_first_gateway_creates_both_networks_and_starts_on_them(tmp_path: Path) -> None:
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([PODMAN_DEFAULT]), "ps": answer([])}
    )

    assert await runner.ensure_gateway(TARGET) == URL

    assert argvs(scenario) == [
        GATEWAY_PS,
        GATEWAY_PS,
        NETWORK_LS,
        [
            "network",
            "create",
            "--label",
            f"{RUNNER_LABEL}={RUNNER_ID}",
            "--label",
            f"{NETWORK_LABEL}=egress",
            "--subnet",
            "10.213.0.0/24",
            "orbit-egress-r1",
        ],
        [
            "network",
            "create",
            "--label",
            f"{RUNNER_LABEL}={RUNNER_ID}",
            "--label",
            f"{NETWORK_LABEL}=run",
            "--label",
            f"{WORKSPACE_LABEL}=w1",
            "--internal",
            "--subnet",
            "10.213.1.0/24",
            "orbit-run-r1-w1",
        ],
        run_gateway("orbit-egress-r1", "orbit-run-r1-w1"),
        WRITE_ALLOW,
    ]


async def test_a_second_gateway_for_the_same_workspace_reuses_everything(tmp_path: Path) -> None:
    listed = gateway(networks=("orbit-egress-r1", "orbit-run-r1-w1"))
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([EGRESS, RUN_W1]), "ps": answer([listed])}
    )

    assert await runner.ensure_gateway(TARGET) == URL

    assert argvs(scenario) == [GATEWAY_PS, GATEWAY_PS, NETWORK_LS, WRITE_ALLOW]


async def test_a_new_workspace_gets_a_further_subnet_and_the_gateway_connected(
    tmp_path: Path,
) -> None:
    listed = gateway(networks=("orbit-egress-r1", "orbit-run-r1-w0"))
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([EGRESS, RUN_W0]), "ps": answer([listed])}
    )

    assert await runner.ensure_gateway(TARGET) == URL

    calls = argvs(scenario)
    assert calls[:3] == [GATEWAY_PS, GATEWAY_PS, NETWORK_LS]
    assert calls[3][-3:] == ["--subnet", "10.213.2.0/24", "orbit-run-r1-w1"]
    assert calls[4:] == [
        ["network", "connect", "orbit-run-r1-w1", "gw"],
        WRITE_ALLOW,
    ]


async def test_a_run_network_under_an_old_name_is_created_afresh_and_connected(
    tmp_path: Path,
) -> None:
    old = {**RUN_W1, "name": "orbit-run-w1"}
    listed = gateway(networks=("orbit-egress-r1", "orbit-run-w1"))
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([EGRESS, old]), "ps": answer([listed])}
    )

    assert await runner.ensure_gateway(TARGET) == URL

    calls = argvs(scenario)
    assert calls[:3] == [GATEWAY_PS, GATEWAY_PS, NETWORK_LS]
    assert calls[3][-3:] == ["--subnet", "10.213.2.0/24", "orbit-run-r1-w1"]
    assert calls[4:] == [
        ["network", "connect", "orbit-run-r1-w1", "gw"],
        WRITE_ALLOW,
    ]


async def test_a_changed_upstream_restarts_the_gateway_on_its_run_networks(tmp_path: Path) -> None:
    listed = gateway("http://10.89.0.3:4000/mcp", networks=("orbit-egress-r1", "orbit-run-r1-w0"))
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([EGRESS, RUN_W0, RUN_W1]), "ps": answer([listed])}
    )

    await runner.ensure_gateway(TARGET)

    assert argvs(scenario)[3:] == [
        ["rm", "--force", "gw"],
        run_gateway("orbit-egress-r1", "orbit-run-r1-w0", "orbit-run-r1-w1"),
        WRITE_ALLOW,
    ]


async def test_a_stopped_gateway_is_restarted(tmp_path: Path) -> None:
    listed = gateway(state="exited", networks=("orbit-egress-r1", "orbit-run-r1-w1"))
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([EGRESS, RUN_W1]), "ps": answer([listed])}
    )

    await runner.ensure_gateway(TARGET)

    assert argvs(scenario)[3:] == [
        ["rm", "--force", "gw"],
        run_gateway("orbit-egress-r1", "orbit-run-r1-w1"),
        WRITE_ALLOW,
    ]


async def test_without_a_gateway_image_a_gateway_is_refused_touching_nothing(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {}, image=None)

    with pytest.raises(ContainerRefused, match="without --gateway-image"):
        await runner.ensure_gateway(TARGET)

    assert argvs(scenario) == []


async def test_a_pool_with_no_subnet_left_is_refused(tmp_path: Path) -> None:
    taken = {"name": "other", "subnets": [{"subnet": "10.213.0.0/16"}]}
    runner, scenario = make_runner(tmp_path, {"network ls": answer([taken]), "ps": answer([])})

    with pytest.raises(ContainerRefused, match="no /24 left"):
        await runner.ensure_gateway(TARGET)

    assert argvs(scenario) == [GATEWAY_PS, GATEWAY_PS, NETWORK_LS]


async def test_a_run_network_name_held_by_another_runners_network_is_refused(
    tmp_path: Path,
) -> None:
    theirs = {**RUN_W1, "labels": {RUNNER_LABEL: "r2", NETWORK_LABEL: "run", WORKSPACE_LABEL: "w1"}}
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([EGRESS, theirs]), "ps": answer([])}
    )

    with pytest.raises(ContainerRefused, match="orbit-run-r1-w1 is already there"):
        await runner.ensure_gateway(TARGET)

    assert argvs(scenario) == [GATEWAY_PS, GATEWAY_PS, NETWORK_LS]


async def test_concurrent_gateways_are_set_up_one_after_the_other(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})
    Path(f"{scenario}.networks").write_text(json.dumps([PODMAN_DEFAULT]))
    Path(f"{scenario}.containers").write_text(json.dumps([]))

    await asyncio.gather(
        runner.ensure_gateway(TARGET), runner.ensure_gateway(GatewayTarget("orbit", 18779, "w2"))
    )

    calls = argvs(scenario)
    listings = find_indexes(calls, lambda call: call == NETWORK_LS)
    gateway_runs = find_indexes(calls, lambda call: call[0] == "run")
    run_creations = find_indexes(calls, lambda call: call[:2] == ["network", "create"])
    run_subnets = {calls[index][-2] for index in run_creations if "--internal" in calls[index]}
    assert len(listings) == 2
    assert len(gateway_runs) == 1
    assert listings[1] > gateway_runs[0]
    assert len(run_subnets) == 2


async def test_a_gateway_ready_with_its_list_written_costs_one_listing(tmp_path: Path) -> None:
    listed = gateway(networks=("orbit-egress-r1", "orbit-run-r1-w1"))
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([EGRESS, RUN_W1]), "ps": answer([listed])}
    )
    await runner.ensure_gateway(TARGET)
    Path(f"{scenario}.calls").unlink()

    assert await runner.ensure_gateway(TARGET) == URL

    assert argvs(scenario) == [GATEWAY_PS]


async def test_requests_finding_the_gateway_ready_dont_wait_on_each_other(tmp_path: Path) -> None:
    listed = gateway(networks=("orbit-egress-r1", "orbit-run-r1-w1"))
    ready = {"network ls": answer([EGRESS, RUN_W1]), "ps": answer([listed])}
    runner, scenario = make_runner(tmp_path, ready)
    await runner.ensure_gateway(TARGET)
    Path(f"{scenario}.calls").unlink()
    gate = tmp_path / "gate"
    scenario.write_text(json.dumps({**ready, "gates": {"ps": str(gate)}}))

    held = asyncio.create_task(runner.ensure_gateway(TARGET))
    await eventually(Path(f"{gate}.claimed").exists)
    assert await asyncio.wait_for(runner.ensure_gateway(TARGET), 5) == URL
    assert not held.done()
    gate.touch()

    assert await held == URL
    assert argvs(scenario) == [GATEWAY_PS, GATEWAY_PS]


async def test_a_request_that_waited_finds_the_gateway_readied_and_changes_nothing(
    tmp_path: Path,
) -> None:
    gate = tmp_path / "gate"
    runner, scenario = make_runner(tmp_path, {"gates": {"ps": str(gate)}})
    Path(f"{scenario}.networks").write_text(json.dumps([PODMAN_DEFAULT]))
    Path(f"{scenario}.containers").write_text(json.dumps([]))

    held = asyncio.create_task(runner.ensure_gateway(TARGET))
    await eventually(Path(f"{gate}.claimed").exists)
    await runner.ensure_gateway(TARGET)
    gate.touch()
    await held

    calls = argvs(scenario)
    assert [call[:2] for call in calls if call[0] != "ps"] == [
        NETWORK_LS[:2],
        ["network", "create"],
        ["network", "create"],
        ["run", "--detach"],
        WRITE_ALLOW[:2],
    ]
    assert len(calls) == 9


@pytest.mark.parametrize("command", ["network ls", "ps"])
async def test_a_listing_that_isnt_podmans_fails(tmp_path: Path, command: str) -> None:
    scenario = {"network ls": answer([EGRESS, RUN_W1]), "ps": answer([])}
    runner, _ = make_runner(tmp_path, {**scenario, command: {"stdout": "{"}})

    with pytest.raises(PodmanFailed, match="printed what isn't its list"):
        await runner.ensure_gateway(TARGET)


async def test_a_network_podman_fails_to_create_fails_the_gateway(tmp_path: Path) -> None:
    runner, _ = make_runner(
        tmp_path,
        {
            "network ls": answer([]),
            "ps": answer([]),
            "network create": {"stderr": "subnet already used", "exit": 125},
        },
    )

    with pytest.raises(PodmanFailed, match="subnet already used"):
        await runner.ensure_gateway(TARGET)


async def test_a_start_on_a_run_network_joins_it_alone(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "c1\n"}})
    spec = ContainerSpec("debian", "root", (), {}, RunNetwork("w1"), None, None, {})

    assert await runner.start(spec) == StartedContainer("c1")

    [argv, _] = argvs(scenario)
    assert argv[argv.index("--network") : argv.index("--network") + 2] == [
        "--network",
        "orbit-run-r1-w1",
    ]
    assert argv.count("--network") == 1
    assert "--cap-add" not in argv


RUN_SPEC = ContainerSpec("debian", "root", (), {}, RunNetwork("w1"), None, None, {})
"""A container on workspace ``w1``'s run network."""


async def test_a_start_on_a_run_network_answers_its_address_there(tmp_path: Path) -> None:
    scenario = {"run": {"stdout": "c1\n"}, "inspect": {"stdout": "10.213.1.5\n"}}
    runner, scenario_path = make_runner(tmp_path, scenario)

    assert await runner.start(RUN_SPEC) == StartedContainer("c1", "10.213.1.5")

    template = '{{(index .NetworkSettings.Networks "orbit-run-r1-w1").IPAddress}}'
    assert argvs(scenario_path)[1] == ["inspect", "--format", template, "c1"]


async def test_a_start_on_another_network_asks_no_address(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {"run": {"stdout": "c1\n"}})
    spec = ContainerSpec("debian", "root", (), {}, "none", None, None, {})

    assert await runner.start(spec) == StartedContainer("c1")
    assert [argv[0] for argv in argvs(scenario)] == ["run"]


async def test_a_start_whose_address_podman_cant_read_removes_the_container(
    tmp_path: Path,
) -> None:
    scenario = {"run": {"stdout": "c1\n"}, "inspect": {"stderr": "no such container", "exit": 125}}
    runner, scenario_path = make_runner(tmp_path, scenario)

    with pytest.raises(PodmanFailed, match="no such container"):
        await runner.start(RUN_SPEC)

    assert argvs(scenario_path)[-1] == ["rm", "--force", "c1"]


def allow_files(scenario_path: Path) -> list[dict[str, Any]]:
    """The allow files the runner wrote into the gateway, oldest first."""
    path = Path(f"{scenario_path}.stdin")
    if not path.exists():
        return []
    records = [json.loads(line) for line in path.read_text().splitlines()]
    return [json.loads(record["stdin"]) for record in records if record["argv"] == WRITE_ALLOW]


LISTED = GatewayTarget(
    "orbit", 18779, "w1", EgressList(frozenset({"api.anthropic.com", "pypi.org"})), "tok"
)
"""A gateway asked for with a list and a report token."""


async def test_the_allow_file_carries_each_run_networks_list_and_the_token(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([PODMAN_DEFAULT]), "ps": answer([])}
    )

    await runner.ensure_gateway(LISTED)

    assert allow_files(scenario) == [
        {
            "report_token": "tok",
            "networks": [
                {
                    "subnet": "10.213.1.0/24",
                    "workspace_id": "w1",
                    "allowed": ["api.anthropic.com", "pypi.org"],
                    "mirrors": [],
                }
            ],
        }
    ]


async def test_a_changed_list_reaches_the_running_gateway_without_restarting_it(
    tmp_path: Path,
) -> None:
    listed = gateway(networks=("orbit-egress-r1", "orbit-run-r1-w1"))
    runner, scenario = make_runner(
        tmp_path, {"network ls": answer([EGRESS, RUN_W1]), "ps": answer([listed])}
    )

    await runner.ensure_gateway(LISTED)
    await runner.ensure_gateway(LISTED)
    await runner.ensure_gateway(GatewayTarget("orbit", 18779, "w1", EgressOpen(), "tok"))

    assert [file["networks"][0]["allowed"] for file in allow_files(scenario)] == [
        ["api.anthropic.com", "pypi.org"],
        "open",
    ]
    assert not [argv for argv in argvs(scenario) if argv[0] in ("run", "rm")]


async def test_an_allow_file_podman_failed_to_write_is_written_at_the_next_request(
    tmp_path: Path,
) -> None:
    listed = gateway(networks=("orbit-egress-r1", "orbit-run-r1-w1"))
    scenario = {"network ls": answer([EGRESS, RUN_W1]), "ps": answer([listed])}
    runner, scenario_path = make_runner(
        tmp_path, {**scenario, "exec": {"stderr": "no such container", "exit": 125}}
    )

    with pytest.raises(PodmanFailed, match="no such container"):
        await runner.ensure_gateway(LISTED)
    scenario_path.write_text(json.dumps(scenario))
    await runner.ensure_gateway(LISTED)

    assert [file["networks"][0]["allowed"] for file in allow_files(scenario_path)] == [
        ["api.anthropic.com", "pypi.org"],
        ["api.anthropic.com", "pypi.org"],
    ]


async def test_a_restarted_gateway_is_given_every_run_networks_list_again(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {})
    Path(f"{scenario}.networks").write_text(json.dumps([PODMAN_DEFAULT]))
    Path(f"{scenario}.containers").write_text(json.dumps([]))

    await runner.ensure_gateway(LISTED)
    await runner.ensure_gateway(GatewayTarget("orbit", 18779, "w2", EgressOpen(), "tok"))
    Path(f"{scenario}.containers").write_text(json.dumps([]))
    await runner.ensure_gateway(GatewayTarget("orbit", 18779, "w2", EgressOpen(), "tok"))

    files = allow_files(scenario)
    assert [len(file["networks"]) for file in files] == [1, 2, 2]
    assert files[1] == files[2]


async def test_a_removed_run_network_leaves_the_allow_file(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})
    Path(f"{scenario}.networks").write_text(json.dumps([PODMAN_DEFAULT]))
    Path(f"{scenario}.containers").write_text(json.dumps([]))

    await runner.ensure_gateway(LISTED)
    await runner.remove_network("w1")
    await runner.ensure_gateway(GatewayTarget("orbit", 18779, "w2", EgressOpen(), "tok"))

    [_, file] = allow_files(scenario)
    assert [network["workspace_id"] for network in file["networks"]] == ["w2"]


async def test_a_start_naming_a_run_network_no_workspace_names_is_refused(tmp_path: Path) -> None:
    runner, scenario = make_runner(tmp_path, {})
    spec = ContainerSpec("debian", "root", (), {}, RunNetwork("../host"), None, None, {})

    with pytest.raises(ContainerRefused, match="run network's workspace id"):
        await runner.start(spec)

    assert argvs(scenario) == []


USERS_PS = ["ps", "--all", "--format", "json", "--filter", "network=orbit-run-r1-w1"]
"""The arguments that list the containers on workspace ``w1``'s run network."""

RUN_CONTAINER = {
    "Id": "run1",
    "Image": "slice",
    "Labels": {RUNNER_LABEL: RUNNER_ID},
    "State": "running",
    "Networks": ["orbit-run-r1-w1"],
}
"""A run container on workspace ``w1``'s run network."""


async def test_removing_a_run_network_disconnects_the_gateway_first(tmp_path: Path) -> None:
    listed = gateway(networks=("orbit-egress-r1", "orbit-run-r1-w1"))
    runner, scenario = make_runner(tmp_path, {"ps": answer([listed])})

    assert await runner.remove_network("w1") is NetworkRemoval.REMOVED

    assert argvs(scenario) == [
        USERS_PS,
        ["network", "disconnect", "orbit-run-r1-w1", "gw"],
        ["network", "rm", "orbit-run-r1-w1"],
    ]


async def test_a_run_network_already_gone_counts_as_removed(tmp_path: Path) -> None:
    gone = {"stderr": "Error: unable to find network: network not found", "exit": 1}
    runner, scenario = make_runner(tmp_path, {"ps": answer([]), "network rm": gone})

    assert await runner.remove_network("w1") is NetworkRemoval.REMOVED

    assert argvs(scenario) == [USERS_PS, ["network", "rm", "orbit-run-r1-w1"]]


async def test_a_run_network_a_run_container_uses_is_kept_with_the_gateway_on_it(
    tmp_path: Path,
) -> None:
    listed = gateway(networks=("orbit-egress-r1", "orbit-run-r1-w1"))
    runner, scenario = make_runner(tmp_path, {"ps": answer([listed, RUN_CONTAINER])})

    assert await runner.remove_network("w1") is NetworkRemoval.IN_USE

    assert argvs(scenario) == [USERS_PS]


async def test_a_run_network_podman_says_is_in_use_is_kept(tmp_path: Path) -> None:
    in_use = {"stderr": "Error: network is being used", "exit": 2}
    runner, _ = make_runner(tmp_path, {"ps": answer([]), "network rm": in_use})

    assert await runner.remove_network("w1") is NetworkRemoval.IN_USE


async def test_a_run_network_podman_fails_to_remove_fails(tmp_path: Path) -> None:
    broken = {"stderr": "Error: storage is broken", "exit": 125}
    runner, _ = make_runner(tmp_path, {"ps": answer([]), "network rm": broken})

    with pytest.raises(PodmanFailed, match="storage is broken"):
        await runner.remove_network("w1")


async def test_removing_a_run_network_no_workspace_names_is_refused_touching_nothing(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {})

    with pytest.raises(ContainerRefused, match="run network's workspace id"):
        await runner.remove_network("../host")

    assert argvs(scenario) == []


async def test_removing_a_run_network_waits_for_the_gateway_being_readied(tmp_path: Path) -> None:
    gate = tmp_path / "gate"
    runner, scenario = make_runner(tmp_path, {"gates": {"network create": str(gate)}})
    Path(f"{scenario}.networks").write_text(json.dumps([PODMAN_DEFAULT, RUN_W0]))
    Path(f"{scenario}.containers").write_text(json.dumps([]))

    readying = asyncio.create_task(runner.ensure_gateway(TARGET))
    await eventually(Path(f"{gate}.claimed").exists)
    removing = asyncio.create_task(runner.remove_network("w0"))

    async def is_removing() -> bool:
        return any(call[-1] == "network=orbit-run-r1-w0" for call in argvs(scenario))

    await never_awaited(is_removing, window=0.3)
    gate.touch()
    await readying
    assert await removing is NetworkRemoval.REMOVED
    calls = argvs(scenario)
    [users] = find_indexes(calls, lambda call: call[-1] == "network=orbit-run-r1-w0")
    assert users > find_indexes(calls, lambda call: call == WRITE_ALLOW)[0]


async def test_a_removed_run_networks_subnet_goes_to_a_later_workspace_the_gateway_kept_on(
    tmp_path: Path,
) -> None:
    runner, scenario = make_runner(tmp_path, {})
    Path(f"{scenario}.networks").write_text(json.dumps([EGRESS, RUN_W0]))
    on_both = gateway(networks=("orbit-egress-r1", "orbit-run-r1-w0"))
    Path(f"{scenario}.containers").write_text(json.dumps([on_both]))

    assert await runner.remove_network("w0") is NetworkRemoval.REMOVED
    await runner.ensure_gateway(TARGET)

    [creation] = [call for call in argvs(scenario) if call[:2] == ["network", "create"]]
    assert creation[-3:] == ["--subnet", "10.213.1.0/24", "orbit-run-r1-w1"]
    networks = json.loads(Path(f"{scenario}.networks").read_text())
    assert [network["name"] for network in networks] == ["orbit-egress-r1", "orbit-run-r1-w1"]
    [kept] = json.loads(Path(f"{scenario}.containers").read_text())
    assert kept["Networks"] == ["orbit-egress-r1", "orbit-run-r1-w1"]
