"""The runner's network and gateway rules: what it accepts, which networks it creates on which
subnets, what it does to have its gateway ready, and when it removes a run network."""

from ipaddress import IPv4Network

import pytest

from orbit.agent.domain.containers import (
    RUNNER_LABEL,
    STARTED_BY_LABEL,
    WORKSPACE_LABEL,
    RunNetwork,
)
from orbit.agent.domain.egress import MCP_LOOPBACK, MCP_PATH, Upstream, parse_upstream
from orbit.agent.domain.runner_checks import RunnerAccepted, RunnerRefused
from orbit.agent.domain.runner_networks import (
    GATEWAY_LABEL,
    NETWORK_LABEL,
    GatewayConnect,
    GatewayReady,
    GatewayStart,
    GatewayTarget,
    ListedGateway,
    ListedNetwork,
    NetworkClash,
    NetworkCreation,
    NetworkDetach,
    NetworkInUse,
    NetworkKind,
    NetworkRemoval,
    NetworkUser,
    SubnetsExhausted,
    build_gateway_run_arguments,
    build_gateway_url,
    check_gateway,
    check_run_network,
    choose_gateway_step,
    choose_network_creations,
    choose_network_detach,
    label_network,
    parse_run_subnets,
    read_network_removal,
)

POOL = IPv4Network("10.213.0.0/22")
TARGET = GatewayTarget("orbit", 18779, "w1")
EGRESS = ListedNetwork(
    "orbit-egress-r1", label_network(NetworkKind.EGRESS, "r1"), ("10.213.0.0/24",)
)


def test_a_pool_is_an_ipv4_cidr_of_two_slash_24s_or_more() -> None:
    assert parse_run_subnets("10.213.0.0/23") == IPv4Network("10.213.0.0/23")
    for pool in ("10.213.0.0/24", "fd00::/64", "10.213.0.1/16", "pool"):
        with pytest.raises(ValueError):
            parse_run_subnets(pool)


def test_runs_reach_the_gateway_by_its_container_name() -> None:
    assert build_gateway_url("ci.1") == "http://orbit-gateway-ci.1:8080/mcp"


def test_a_targets_upstream_brackets_an_ipv6_host() -> None:
    assert TARGET.upstream == "http://orbit:18779/mcp"
    assert GatewayTarget("fd00::3", 80, "w1").upstream == "http://[fd00::3]:80/mcp"


@pytest.mark.parametrize("workspace_id", ["", "../w", "-w", "w/1", "w 1"])
def test_a_run_network_no_workspace_id_names_is_refused(workspace_id: str) -> None:
    assert check_run_network(RunNetwork(workspace_id), "r1") != ()


@pytest.mark.parametrize("runner_id", ["", "a-b", "-a", "r/1", "r 1"])
def test_a_run_network_of_a_runner_whose_id_has_a_dash_or_names_nothing_is_refused(
    runner_id: str,
) -> None:
    assert check_run_network(RunNetwork("w"), runner_id) == (
        f"the runner's id {runner_id!r} isn't [A-Za-z0-9][A-Za-z0-9_.]*",
    )


def test_a_run_network_of_a_runner_and_workspace_id_is_accepted() -> None:
    assert check_run_network(RunNetwork("0123abcd"), "r_1.a") == ()
    assert check_run_network(RunNetwork("b-W"), "local") == ()


def test_runners_whose_ids_would_share_a_run_networks_name_are_refused_but_one() -> None:
    accepted = check_gateway(GatewayTarget("orbit", 18779, "b-W"), "img", "a")
    refused = check_gateway(GatewayTarget("orbit", 18779, "W"), "img", "a-b")
    assert accepted == RunnerAccepted()
    assert refused == RunnerRefused("the runner's id 'a-b' isn't [A-Za-z0-9][A-Za-z0-9_.]*")


@pytest.mark.parametrize(
    ("target", "image", "runner_id", "reason"),
    [
        (TARGET, None, "r1", "the runner was started without --gateway-image"),
        (TARGET, "-v", "r1", "the gateway image '-v' is empty or could be read as an option"),
        (TARGET, "", "r1", "the gateway image '' is empty"),
        (TARGET, "img", "r/1", "the runner's id 'r/1' isn't"),
        (TARGET, "img", "r-1", "the runner's id 'r-1' isn't"),
        (GatewayTarget("orbit", 18779, "../w"), "img", "r1", "the run network's workspace id"),
        (GatewayTarget("orbit;rm", 1, "w1"), "img", "r1", "the upstream host 'orbit;rm' isn't"),
        (GatewayTarget("-orbit", 1, "w1"), "img", "r1", "the upstream host '-orbit' isn't"),
        (GatewayTarget("orbit", 0, "w1"), "img", "r1", "the upstream port 0 isn't from 1"),
        (GatewayTarget("orbit", 65536, "w1"), "img", "r1", "the upstream port 65536 isn't"),
    ],
)
def test_a_gateway_request_is_refused_naming_the_first_offender(
    target: GatewayTarget, image: str | None, runner_id: str, reason: str
) -> None:
    check = check_gateway(target, image, runner_id)
    assert isinstance(check, RunnerRefused)
    assert check.reason.startswith(reason)


@pytest.mark.parametrize("host", ["orbit", "orbit.example.com", "10.89.0.3", "fd00::3"])
def test_a_gateway_request_for_a_host_name_or_address_is_accepted(host: str) -> None:
    assert check_gateway(GatewayTarget(host, 18779, "w1"), "img", "r1") == RunnerAccepted()


def test_with_no_networks_both_are_planned_on_the_pools_first_slash_24s() -> None:
    assert choose_network_creations(POOL, [], "r1", "w1") == (
        NetworkCreation(
            "orbit-egress-r1",
            NetworkKind.EGRESS,
            {RUNNER_LABEL: "r1", NETWORK_LABEL: "egress"},
            IPv4Network("10.213.0.0/24"),
        ),
        NetworkCreation(
            "orbit-run-r1-w1",
            NetworkKind.RUN,
            {RUNNER_LABEL: "r1", NETWORK_LABEL: "run", WORKSPACE_LABEL: "w1"},
            IPv4Network("10.213.1.0/24"),
        ),
    )


def test_a_run_network_takes_the_first_slash_24_no_network_overlaps() -> None:
    others = [
        EGRESS,
        ListedNetwork("theirs", {}, ("10.213.1.128/25", "fd00::/64")),
        ListedNetwork("w0", label_network(NetworkKind.RUN, "r1", "w0"), ("10.213.2.0/24",)),
    ]
    planned = choose_network_creations(POOL, others, "r1", "w1")
    assert isinstance(planned, tuple)
    assert [creation.subnet for creation in planned] == [IPv4Network("10.213.3.0/24")]


def test_networks_found_by_their_names_and_labels_are_reused() -> None:
    run = ListedNetwork("orbit-run-r1-w1", label_network(NetworkKind.RUN, "r1", "w1"), ())
    assert choose_network_creations(POOL, [EGRESS, run], "r1", "w1") == ()


def test_a_labelled_run_network_under_an_old_name_is_replaced_on_a_free_slash_24() -> None:
    old = ListedNetwork(
        "orbit-run-W", label_network(NetworkKind.RUN, "r1", "W"), ("10.213.1.0/24",)
    )
    assert choose_network_creations(POOL, [EGRESS, old], "r1", "W") == (
        NetworkCreation(
            "orbit-run-r1-W",
            NetworkKind.RUN,
            label_network(NetworkKind.RUN, "r1", "W"),
            IPv4Network("10.213.2.0/24"),
        ),
    )


def test_a_labelled_egress_network_under_another_name_is_replaced_on_a_free_slash_24() -> None:
    old = ListedNetwork("egress", label_network(NetworkKind.EGRESS, "r1"), ("10.213.0.0/24",))
    run = ListedNetwork("orbit-run-r1-w1", label_network(NetworkKind.RUN, "r1", "w1"), ())
    assert choose_network_creations(POOL, [old, run], "r1", "w1") == (
        NetworkCreation(
            "orbit-egress-r1",
            NetworkKind.EGRESS,
            label_network(NetworkKind.EGRESS, "r1"),
            IPv4Network("10.213.1.0/24"),
        ),
    )


def test_a_run_network_under_the_right_name_but_another_runners_labels_is_a_clash() -> None:
    run = ListedNetwork("orbit-run-r1-x-w", label_network(NetworkKind.RUN, "r1-x", "w"), ())
    clash = choose_network_creations(POOL, [EGRESS, run], "r1", "x-w")
    assert clash == NetworkClash("orbit-run-r1-x-w")
    assert clash.reason == (
        "the network orbit-run-r1-x-w is already there with labels other than this runner's,"
        " so it belongs to something else; remove it so the runner can create its own"
    )


def test_an_egress_network_under_the_right_name_but_without_labels_is_a_clash() -> None:
    egress = ListedNetwork("orbit-egress-r1", {}, ("10.213.0.0/24",))
    run = ListedNetwork("orbit-run-r1-w1", label_network(NetworkKind.RUN, "r1", "w1"), ())
    planned = choose_network_creations(POOL, [egress, run], "r1", "w1")
    assert planned == NetworkClash("orbit-egress-r1")


def test_another_runners_networks_arent_reused() -> None:
    theirs = ListedNetwork("x", label_network(NetworkKind.RUN, "r2", "w1"), ("10.213.1.0/24",))
    planned = choose_network_creations(POOL, [EGRESS, theirs], "r1", "w1")
    assert planned == (
        NetworkCreation(
            "orbit-run-r1-w1",
            NetworkKind.RUN,
            label_network(NetworkKind.RUN, "r1", "w1"),
            IPv4Network("10.213.2.0/24"),
        ),
    )


@pytest.mark.parametrize("networks", [[EGRESS], []])
def test_a_pool_other_networks_take_whole_is_exhausted(networks: list[ListedNetwork]) -> None:
    taken = ListedNetwork("all", {}, ("10.213.0.0/16",))
    exhausted = choose_network_creations(POOL, [*networks, taken], "r1", "w1")
    assert exhausted == SubnetsExhausted(POOL)
    assert exhausted.reason == "the run subnets 10.213.0.0/22 have no /24 left for a network"


def test_a_pool_with_one_slash_24_left_has_none_for_the_second_network() -> None:
    taken = ListedNetwork("most", {}, ("10.213.0.0/23", "10.213.2.0/24"))
    assert choose_network_creations(POOL, [taken], "r1", "w1") == SubnetsExhausted(POOL)


def test_a_new_runner_ids_networks_collide_with_no_earlier_runners() -> None:
    old = [
        ListedNetwork(
            "orbit-run-W", label_network(NetworkKind.RUN, "old", "W"), ("10.213.1.0/24",)
        ),
        ListedNetwork(
            "orbit-egress-old", label_network(NetworkKind.EGRESS, "old"), ("10.213.0.0/24",)
        ),
    ]
    planned = choose_network_creations(POOL, old, "new", "W")
    assert isinstance(planned, tuple)
    assert [(creation.name, creation.subnet) for creation in planned] == [
        ("orbit-egress-new", IPv4Network("10.213.2.0/24")),
        ("orbit-run-new-W", IPv4Network("10.213.3.0/24")),
    ]


def test_an_egress_network_takes_the_first_free_slash_24_and_the_run_network_the_next() -> None:
    theirs = ListedNetwork("theirs", {}, ("10.213.0.0/24", "10.213.2.0/24"))
    planned = choose_network_creations(POOL, [theirs], "r1", "w1")
    assert isinstance(planned, tuple)
    assert [creation.subnet for creation in planned] == [
        IPv4Network("10.213.1.0/24"),
        IPv4Network("10.213.3.0/24"),
    ]


def test_a_missing_egress_network_avoids_the_runners_own_run_network() -> None:
    run = ListedNetwork(
        "orbit-run-r1-w1", label_network(NetworkKind.RUN, "r1", "w1"), ("10.213.0.0/24",)
    )
    planned = choose_network_creations(POOL, [run], "r1", "w1")
    assert isinstance(planned, tuple)
    assert [(creation.kind, creation.subnet) for creation in planned] == [
        (NetworkKind.EGRESS, IPv4Network("10.213.1.0/24"))
    ]


def listed(
    upstream: str = TARGET.upstream,
    state: str = "running",
    networks: tuple[str, ...] = ("orbit-egress-r1", "orbit-run-r1-w1"),
    container_id: str = "gw",
) -> ListedGateway:
    return ListedGateway(container_id, upstream, state, networks)


def test_a_running_gateway_on_the_run_network_is_ready() -> None:
    assert choose_gateway_step([listed()], TARGET, "r1") == GatewayReady()


def test_a_running_gateway_off_the_run_network_is_connected() -> None:
    gateway = listed(networks=("orbit-egress-r1",))
    assert choose_gateway_step([gateway], TARGET, "r1") == GatewayConnect("gw")


def test_with_no_gateway_one_starts_on_the_egress_and_run_networks() -> None:
    assert choose_gateway_step([], TARGET, "r1") == GatewayStart(
        (), ("orbit-egress-r1", "orbit-run-r1-w1")
    )


@pytest.mark.parametrize(
    "networks",
    [
        ("orbit-egress-r1", "orbit-run-r2-w0", "orbit-run-w0"),
        ("orbit-egress-r1", "orbit-run-r10-w0", "orbit-run-r1.a-w0"),
    ],
)
def test_a_restarted_gateway_leaves_other_runners_and_unnamed_run_networks(
    networks: tuple[str, ...],
) -> None:
    step = choose_gateway_step([listed(state="exited", networks=networks)], TARGET, "r1")
    assert step == GatewayStart(("gw",), ("orbit-egress-r1", "orbit-run-r1-w1"))


@pytest.mark.parametrize(
    "gateways",
    [
        [listed(upstream="http://orbit:1/mcp", networks=("orbit-egress-r1", "orbit-run-r1-w0"))],
        [listed(state="exited", networks=("orbit-egress-r1", "orbit-run-r1-w0"))],
        [listed(networks=("orbit-run-r1-w0",)), listed(container_id="gw2", networks=("podman",))],
    ],
)
def test_a_gateway_relaying_elsewhere_stopped_or_doubled_is_replaced_on_its_run_networks(
    gateways: list[ListedGateway],
) -> None:
    step = choose_gateway_step(gateways, TARGET, "r1")
    assert step == GatewayStart(
        tuple(gateway.container_id for gateway in gateways),
        ("orbit-egress-r1", "orbit-run-r1-w0", "orbit-run-r1-w1"),
    )


@pytest.mark.parametrize("host", ["10.89.0.3", "fd00::3", "orbit-host.internal"])
def test_a_gateways_upstream_reads_back_as_the_mcp_hosts_path_and_loopback_host(
    host: str,
) -> None:
    upstream = parse_upstream(GatewayTarget(host, 18779, "ws-1").upstream)
    assert upstream == Upstream(host, 18779, MCP_PATH)
    assert upstream.host_header == f"{MCP_LOOPBACK}:18779"


def test_a_removed_run_networks_slash_24_is_chosen_again_for_a_later_workspace() -> None:
    run_w0 = ListedNetwork(
        "orbit-run-r1-w0", label_network(NetworkKind.RUN, "r1", "w0"), ("10.213.1.0/24",)
    )
    before = choose_network_creations(POOL, [EGRESS, run_w0], "r1", "w1")
    after = choose_network_creations(POOL, [EGRESS], "r1", "w1")

    assert isinstance(before, tuple) and isinstance(after, tuple)
    assert [creation.subnet for creation in before] == [IPv4Network("10.213.2.0/24")]
    assert [creation.subnet for creation in after] == [IPv4Network("10.213.1.0/24")]


GATEWAY_USER = NetworkUser("gw", {RUNNER_LABEL: "r1", GATEWAY_LABEL: "http://orbit:1/mcp"})
"""Runner ``r1``'s gateway on a run network."""


@pytest.mark.parametrize(
    ("users", "outcome"),
    [
        ([], NetworkDetach(())),
        ([GATEWAY_USER], NetworkDetach(("gw",))),
        ([GATEWAY_USER, NetworkUser("run", {RUNNER_LABEL: "r1"})], NetworkInUse()),
        ([NetworkUser("gw2", {RUNNER_LABEL: "r2", GATEWAY_LABEL: "u"})], NetworkInUse()),
        ([NetworkUser("hand", {})], NetworkInUse()),
    ],
)
def test_a_run_network_is_detached_from_the_runners_gateway_alone_and_kept_for_any_other(
    users: list[NetworkUser], outcome: NetworkDetach | NetworkInUse
) -> None:
    assert choose_network_detach(users, "r1") == outcome


@pytest.mark.parametrize(
    ("status", "errors", "removal"),
    [
        (0, "", NetworkRemoval.REMOVED),
        (
            1,
            "Error: unable to find network with name or ID n: network not found\n",
            NetworkRemoval.REMOVED,
        ),
        (
            2,
            "Error: n has associated containers with it: network is being used\n",
            NetworkRemoval.IN_USE,
        ),
        (1, "Error: something else\n", NetworkRemoval.FAILED),
        (125, "Error: network not found\n", NetworkRemoval.FAILED),
    ],
)
def test_read_network_removal_counts_a_network_gone_already_as_removed_and_no_other_failure(
    status: int, errors: str, removal: NetworkRemoval
) -> None:
    assert read_network_removal(status, errors) == removal


def test_the_gateway_is_not_labelled_as_a_run_so_a_restarted_orbit_keeps_it() -> None:
    arguments = build_gateway_run_arguments(TARGET, "img", "a", ("orbit-gateway",))
    assert not any(argument.startswith(STARTED_BY_LABEL) for argument in arguments)
    assert f"{GATEWAY_LABEL}={TARGET.upstream}" in arguments
