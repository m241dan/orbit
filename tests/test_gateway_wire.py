"""The gateway's wire: what a run network may reach as the runner carries it, the allow file it
writes into the gateway, and the refusal report the gateway sends orbit serve."""

from ipaddress import IPv4Network

import pytest

from orbit.agent.domain.egress import (
    EgressList,
    EgressOpen,
    GatewayAllowances,
    NetworkEgress,
    is_allowed,
)
from orbit.agent.external.gateway_wire import (
    MAX_REPORT,
    RefusalReport,
    decode_egress,
    encode_allowances,
    encode_egress,
    encode_mirrors,
    parse_allowances,
    parse_report,
)


def test_an_open_egress_and_a_list_survive_the_wire() -> None:
    listed = EgressList(frozenset({"pypi.org", "api.anthropic.com"}))

    assert encode_egress(listed) == ("api.anthropic.com", "pypi.org")
    assert decode_egress(encode_egress(listed)) == listed
    assert decode_egress(encode_egress(EgressOpen())) == EgressOpen()


def test_a_lists_mirrors_survive_the_wire() -> None:
    listed = EgressList(frozenset({"pypi.org", "mirror.lan"}), frozenset({"mirror.lan"}))

    assert encode_mirrors(listed) == ("mirror.lan",)
    assert encode_mirrors(EgressOpen()) == ()
    assert decode_egress(encode_egress(listed), encode_mirrors(listed)) == listed
    assert decode_egress("open", ("mirror.lan",)) == EgressOpen()


def test_a_mirror_that_isnt_a_host_name_is_refused() -> None:
    with pytest.raises(ValueError, match="isn't a host name"):
        decode_egress(("pypi.org",), ("https://evil/",))


def test_a_listed_host_that_isnt_a_host_name_is_refused() -> None:
    with pytest.raises(ValueError, match="isn't a host name"):
        decode_egress(("api.anthropic.com", "https://evil/"))


def test_a_decoded_host_is_folded_as_hosts_are_compared() -> None:
    egress = decode_egress(("PyPI.org.",))

    assert is_allowed(egress, "pypi.org")


def test_allowances_survive_the_allow_file() -> None:
    allowances = GatewayAllowances(
        "tok",
        (
            NetworkEgress(IPv4Network("10.213.1.0/24"), "w1", EgressList(frozenset({"a.dev"}))),
            NetworkEgress(
                IPv4Network("10.213.3.0/24"),
                "w3",
                EgressList(frozenset({"a.dev", "m.lan"}), frozenset({"m.lan"})),
            ),
            NetworkEgress(IPv4Network("10.213.2.0/24"), "w2", EgressOpen()),
        ),
    )

    assert parse_allowances(encode_allowances(allowances)) == allowances


@pytest.mark.parametrize(
    "text",
    [
        b"{",
        b'{"report_token": "t", "networks": [], "extra": 1}',
        b'{"report_token": "t", "networks": [{"subnet": "x", "workspace_id": "w",'
        b' "allowed": "open"}]}',
        b'{"report_token": "t", "networks": [{"subnet": "10.0.0.0/24", "workspace_id": "w",'
        b' "allowed": "closed"}]}',
    ],
)
def test_an_allow_file_that_isnt_one_is_refused(text: bytes) -> None:
    with pytest.raises(ValueError):
        parse_allowances(text)


def test_a_refusal_report_is_read_back() -> None:
    report = RefusalReport(client_address="10.213.1.5", host="evil.example")

    assert parse_report(report.model_dump_json().encode()) == report


@pytest.mark.parametrize(
    "body",
    [b"{}", b'{"client_address": "a", "host": "h", "body": "x"}', b" " * (MAX_REPORT + 1)],
)
def test_a_refusal_report_that_isnt_one_is_refused(body: bytes) -> None:
    with pytest.raises(ValueError):
        parse_report(body)
