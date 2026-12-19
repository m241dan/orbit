"""The gateway's proxy's rules: which ``CONNECT`` it carries on, for which run network, to which
addresses; and the runner's rules for what it writes into the gateway."""

from dataclasses import replace
from ipaddress import IPv4Network

import pytest

from orbit.agent.domain.egress import (
    AddressReach,
    ConnectAllowed,
    ConnectRefused,
    EgressList,
    EgressOpen,
    GatewayAllowances,
    NetworkEgress,
    check_connect,
    find_client_network,
    is_public_address,
    is_reachable_address,
)
from orbit.agent.domain.runner_networks import (
    GatewayTarget,
    ListedNetwork,
    NetworkCreation,
    NetworkKind,
    add_gateway_host,
    allow_known_network,
    build_address_arguments,
    build_allow_write_arguments,
    drop_allowance,
    find_allowed_subnet,
    find_run_subnet,
    put_allowance,
    read_address,
)

W1 = NetworkEgress(IPv4Network("10.213.1.0/24"), "w1", EgressList(frozenset({"api.anthropic.com"})))
W2 = NetworkEgress(IPv4Network("10.213.2.0/24"), "w2", EgressOpen())
ALLOWANCES = GatewayAllowances("tok", (W1, W2))


def test_a_connect_to_a_listed_host_from_its_run_network_is_allowed() -> None:
    check = check_connect(ALLOWANCES, "10.213.1.5", "CONNECT API.anthropic.com.:443 HTTP/1.1")

    assert check == ConnectAllowed("api.anthropic.com")


def test_a_connect_to_a_mirror_may_reach_it_at_a_private_address() -> None:
    mirrored = EgressList(frozenset({"mirror.lan", "pypi.org"}), frozenset({"mirror.lan"}))
    allowances = GatewayAllowances("tok", (replace(W1, egress=mirrored),))

    assert check_connect(allowances, "10.213.1.5", "CONNECT mirror.lan:443 HTTP/1.1") == (
        ConnectAllowed("mirror.lan", AddressReach.PRIVATE)
    )
    assert check_connect(allowances, "10.213.1.5", "CONNECT pypi.org:443 HTTP/1.1") == (
        ConnectAllowed("pypi.org", AddressReach.PUBLIC)
    )


def test_a_connect_to_a_host_off_the_list_is_refused_and_reported() -> None:
    check = check_connect(ALLOWANCES, "10.213.1.5", "CONNECT evil.example:443 HTTP/1.1")

    assert check == ConnectRefused("evil.example")


def test_an_open_run_network_may_connect_to_any_host() -> None:
    check = check_connect(ALLOWANCES, "10.213.2.9", "CONNECT evil.example:443 HTTP/1.1")

    assert check == ConnectAllowed("evil.example")


@pytest.mark.parametrize("address", ["10.99.0.1", "not an address", "::1"])
def test_a_client_on_no_run_network_is_refused_and_reported(address: str) -> None:
    check = check_connect(ALLOWANCES, address, "CONNECT api.anthropic.com:443 HTTP/1.1")

    assert check == ConnectRefused("api.anthropic.com")


def test_before_any_allowances_everything_is_refused() -> None:
    check = check_connect(None, "10.213.2.9", "CONNECT api.anthropic.com:443 HTTP/1.1")

    assert check == ConnectRefused("api.anthropic.com")


@pytest.mark.parametrize(
    "line",
    [
        "CONNECT api.anthropic.com:22 HTTP/1.1",
        "CONNECT api.anthropic.com HTTP/1.1",
        "GET http://api.anthropic.com/ HTTP/1.1",
        "CONNECT [::1]:443 HTTP/1.1",
        "CONNECT ::1:443 HTTP/1.1",
        "CONNECT ::ffff:93.184.216.34:443 HTTP/1.1",
        "CONNECT 93.184.216.34:80 HTTP/1.1",
        "CONNECT bad_host!:443 HTTP/1.1",
        "CONNECT api.anthropic.com:443 SPDY/3",
        "CONNECT api.anthropic.com:443",
        "",
    ],
)
def test_anything_but_a_connect_to_a_host_on_443_is_refused_unreported(line: str) -> None:
    assert check_connect(ALLOWANCES, "10.213.2.9", line) == ConnectRefused(None)


def test_an_ipv4_address_may_be_connected_to_when_open() -> None:
    check = check_connect(ALLOWANCES, "10.213.2.9", "CONNECT 93.184.216.34:443 HTTP/1.1")

    assert check == ConnectAllowed("93.184.216.34")


def test_an_ipv4_mapped_client_is_found_on_its_run_network() -> None:
    assert find_client_network(ALLOWANCES, "::ffff:10.213.1.7") == W1


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.216.34", True),
        ("2606:4700::1111", True),
        ("::ffff:93.184.216.34", True),
        ("127.0.0.1", False),
        ("10.1.2.3", False),
        ("192.168.0.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("::1", False),
        ("fe80::1", False),
        ("::ffff:127.0.0.1", False),
        ("224.0.0.1", False),
        ("not an address", False),
    ],
)
def test_only_globally_reachable_addresses_are_public(address: str, public: bool) -> None:
    assert is_public_address(address) is public


@pytest.mark.parametrize(
    ("address", "reachable"),
    [
        ("93.184.216.34", True),
        ("10.1.2.3", True),
        ("192.168.0.1", True),
        ("fd00::1", True),
        ("::ffff:10.1.2.3", True),
        ("100.100.1.2", True),
        ("100.64.0.1", True),
        ("::ffff:100.100.1.2", True),
        ("127.0.0.1", False),
        ("::1", False),
        ("169.254.169.254", False),
        ("fe80::1", False),
        ("0.0.0.0", False),
        ("224.0.0.1", False),
        ("not an address", False),
    ],
)
def test_a_mirror_is_reachable_at_a_public_or_private_address_alone(
    address: str, reachable: bool
) -> None:
    assert is_reachable_address(address, AddressReach.PRIVATE) is reachable


def test_any_other_host_is_reachable_at_a_public_address_alone() -> None:
    assert is_reachable_address("93.184.216.34", AddressReach.PUBLIC)
    assert not is_reachable_address("10.1.2.3", AddressReach.PUBLIC)
    assert not is_reachable_address("100.100.1.2", AddressReach.PUBLIC)


def test_the_run_subnet_is_the_created_one_or_the_listed_one() -> None:
    created = NetworkCreation("orbit-run-r1-w1", NetworkKind.RUN, {}, IPv4Network("10.213.3.0/24"))
    listed = ListedNetwork("orbit-run-r1-w1", {}, ("fd00::/64", "10.213.4.0/24"))

    assert find_run_subnet([], [created], "r1", "w1") == IPv4Network("10.213.3.0/24")
    assert find_run_subnet([listed], [], "r1", "w1") == IPv4Network("10.213.4.0/24")
    assert find_run_subnet([listed], [], "r1", "w2") is None


def test_putting_an_allowance_replaces_its_workspace_and_its_subnet() -> None:
    moved = NetworkEgress(IPv4Network("10.213.2.0/24"), "w3", EgressOpen())
    renewed = NetworkEgress(IPv4Network("10.213.1.0/24"), "w1", EgressOpen())

    assert put_allowance(ALLOWANCES, "new", moved) == GatewayAllowances("new", (W1, moved))
    assert put_allowance(ALLOWANCES, "tok", renewed) == GatewayAllowances("tok", (W2, renewed))
    assert put_allowance(ALLOWANCES, "new", None) == GatewayAllowances("new", (W1, W2))


def test_dropping_an_allowance_keeps_the_others_and_the_token() -> None:
    assert drop_allowance(ALLOWANCES, "w1") == GatewayAllowances("tok", (W2,))


def test_the_allowed_subnet_is_the_one_held_for_the_workspace_if_any() -> None:
    assert find_allowed_subnet(ALLOWANCES, "w2") == IPv4Network("10.213.2.0/24")
    assert find_allowed_subnet(ALLOWANCES, "w3") is None


def test_a_known_network_is_allowed_its_egress_on_its_held_subnet() -> None:
    request = GatewayTarget("orbit", 18779, "w1", EgressOpen(), "new")
    renewed = NetworkEgress(IPv4Network("10.213.1.0/24"), "w1", EgressOpen())

    assert allow_known_network(ALLOWANCES, request) == GatewayAllowances("new", (W2, renewed))


def test_a_network_held_for_no_workspace_isnt_known() -> None:
    assert allow_known_network(ALLOWANCES, GatewayTarget("orbit", 18779, "w3")) is None


def test_the_allow_file_is_written_whole_into_the_gateway() -> None:
    assert build_allow_write_arguments("r1") == (
        "exec",
        "--interactive",
        "orbit-gateway-r1",
        "sh",
        "-c",
        'cat > "$1.new" && mv "$1.new" "$1"',
        "sh",
        "/tmp/orbit-gateway-allow.json",
    )


def test_a_containers_address_is_read_from_its_run_network() -> None:
    template = '{{(index .NetworkSettings.Networks "orbit-run-r1-w1").IPAddress}}'

    assert build_address_arguments("c1", "orbit-run-r1-w1") == (
        "inspect",
        "--format",
        template,
        "c1",
    )
    assert read_address("10.213.1.5\n") == "10.213.1.5"
    assert read_address("\n") is None
    assert read_address("<no value>") is None


def test_a_build_resolves_the_gateways_name_to_its_address_on_the_run_network() -> None:
    arguments = ("build", "--file", "/r/Dockerfile", "/r")

    assert add_gateway_host(arguments, "r1", "10.213.1.2") == (
        "build",
        "--add-host",
        "orbit-gateway-r1:10.213.1.2",
        "--file",
        "/r/Dockerfile",
        "/r",
    )


def test_a_build_without_a_gateway_address_is_left_as_it_is() -> None:
    arguments = ("build", "--file", "/r/Dockerfile", "/r")

    assert add_gateway_host(arguments, "r1", None) == arguments
