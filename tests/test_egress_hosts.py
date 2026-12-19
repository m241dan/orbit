"""The hosts a workspace's runs may reach: the remote's host, the network mode's choice, and
matching a host against the list and against the owner's blocked hosts."""

import pytest

from orbit.agent.domain.egress import (
    RUNTIME_HOSTS,
    EgressList,
    EgressOpen,
    choose_egress,
    find_remote_host,
    is_allowed,
    is_fetch_blocked,
    list_egress,
)
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.runtimes import CLAUDE, KIRO

WORKSPACE = "workspace-1"
REGISTRIES = ("pypi.org", "registry.npmjs.org")
CLAUDE_HOSTS = frozenset({"api.anthropic.com", "platform.claude.com"})


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("https://github.com/a/b.git", "github.com"),
        ("https://user@gitlab.example.com:8443/x", "gitlab.example.com"),
        ("https://user:token@GitHub.com/a/b", "github.com"),
        ("git@github.com:a/b.git", None),
        ("ssh://github.com/a", None),
        ("http://github.com/a", None),
        ("file:///srv/repo", None),
        ("/srv/repo", None),
        ("", None),
        ("https://", None),
        ("https://[::1/x", None),
        ("https://bad host/x", None),
    ],
)
def test_the_remote_host_is_an_https_urls_host_alone(url: str, host: str | None) -> None:
    assert find_remote_host(url) == host


def test_the_runtimes_hosts_are_those_the_spike_found() -> None:
    assert frozenset(RUNTIME_HOSTS[CLAUDE]) == CLAUDE_HOSTS
    assert "runtime.us-east-1.kiro.dev" in RUNTIME_HOSTS[KIRO]
    assert len(RUNTIME_HOSTS[KIRO]) == 7


def test_open_lets_everything_through() -> None:
    settings = HabitatSettings(network="open")
    assert choose_egress(settings, WORKSPACE, ("cdn.example.com",), None, (CLAUDE,)) == (
        EgressOpen()
    )


def test_an_allow_list_holds_the_registries_habitat_hosts_remote_and_runtime_hosts() -> None:
    settings = HabitatSettings(
        network="allow-list", public_registries=REGISTRIES, mirror_hosts=("mirror.lan",)
    )
    egress = choose_egress(settings, WORKSPACE, ("CDN.example.com",), "github.com", (CLAUDE,))
    assert egress == EgressList(
        frozenset({*REGISTRIES, "cdn.example.com", "github.com", *CLAUDE_HOSTS})
    )


def test_an_allow_list_without_an_https_remote_leaves_the_remote_out() -> None:
    settings = HabitatSettings(network="allow-list", public_registries=())
    assert choose_egress(settings, WORKSPACE, (), None, (CLAUDE,)) == EgressList(CLAUDE_HOSTS)


def test_mirrors_only_holds_the_mirrors_remote_and_runtime_hosts_alone() -> None:
    settings = HabitatSettings(
        network="mirrors-only", public_registries=REGISTRIES, mirror_hosts=("mirror.lan",)
    )
    egress = choose_egress(settings, WORKSPACE, ("cdn.example.com",), "github.com", (CLAUDE,))
    assert egress == EgressList(
        frozenset({"mirror.lan", "github.com", *CLAUDE_HOSTS}), frozenset({"mirror.lan"})
    )


def test_a_mirror_is_listed_as_one_folded_as_hosts_are_compared() -> None:
    assert list_egress(("Mirror.LAN.",), ("Mirror.LAN.",)) == EgressList(
        frozenset({"mirror.lan"}), frozenset({"mirror.lan"})
    )


def test_every_runtime_the_workspace_uses_brings_its_hosts() -> None:
    settings = HabitatSettings(network="mirrors-only")
    egress = choose_egress(settings, WORKSPACE, (), None, (CLAUDE, KIRO))
    assert egress == EgressList(frozenset({*CLAUDE_HOSTS, *RUNTIME_HOSTS[KIRO]}))


def test_an_unknown_runtime_brings_no_hosts() -> None:
    settings = HabitatSettings(network="mirrors-only")
    assert choose_egress(settings, WORKSPACE, (), None, ("other",)) == EgressList(frozenset())


def test_a_workspace_kept_open_is_open_in_an_allow_list() -> None:
    settings = HabitatSettings(network="allow-list", open_network=(WORKSPACE,))
    assert choose_egress(settings, WORKSPACE, (), None, (CLAUDE,)) == EgressOpen()


def test_the_default_network_is_an_allow_list() -> None:
    settings = HabitatSettings(public_registries=())
    assert settings.network == "allow-list"
    assert choose_egress(settings, WORKSPACE, (), None, (CLAUDE,)) == EgressList(CLAUDE_HOSTS)


def test_a_workspace_kept_open_by_default_is_open() -> None:
    settings = HabitatSettings(open_network=(WORKSPACE,))
    assert choose_egress(settings, WORKSPACE, (), None, (CLAUDE,)) == EgressOpen()


def test_a_workspace_kept_open_still_gets_a_list_in_mirrors_only() -> None:
    settings = HabitatSettings(network="mirrors-only", open_network=(WORKSPACE,))
    assert choose_egress(settings, WORKSPACE, (), None, (CLAUDE,)) == EgressList(CLAUDE_HOSTS)


def test_another_workspace_kept_open_leaves_this_one_on_its_list() -> None:
    settings = HabitatSettings(network="allow-list", public_registries=(), open_network=("x",))
    assert choose_egress(settings, WORKSPACE, (), None, (CLAUDE,)) == EgressList(CLAUDE_HOSTS)


@pytest.mark.parametrize(
    "host", ["api.anthropic.com", "API.anthropic.com.", "Api.Anthropic.Com", "api.anthropic.com."]
)
def test_a_listed_host_is_allowed_in_any_case_with_or_without_a_trailing_dot(host: str) -> None:
    assert is_allowed(EgressList(CLAUDE_HOSTS), host)


@pytest.mark.parametrize(
    "host", ["evil-api.anthropic.com", "x.api.anthropic.com", "anthropic.com", "", "."]
)
def test_any_other_host_is_refused_by_a_list(host: str) -> None:
    assert not is_allowed(EgressList(CLAUDE_HOSTS), host)


def test_an_open_network_allows_any_host() -> None:
    assert is_allowed(EgressOpen(), "evil.example.com")


@pytest.mark.parametrize("host", ["example.com", "docs.example.com", "A.Example.COM."])
def test_a_blocked_entry_blocks_its_host_and_every_host_under_it(host: str) -> None:
    assert is_fetch_blocked(["example.com"], host)


@pytest.mark.parametrize("entry", ["Example.COM", "example.com.", "Example.COM."])
@pytest.mark.parametrize("host", ["example.com", "docs.example.com"])
def test_a_blocked_entry_in_any_case_with_or_without_a_trailing_dot_blocks_its_hosts(
    entry: str, host: str
) -> None:
    assert is_fetch_blocked([entry], host)


@pytest.mark.parametrize("host", ["notexample.com", "example.com.evil.org", "example.org"])
def test_a_blocked_entry_leaves_other_hosts_alone(host: str) -> None:
    assert not is_fetch_blocked(["example.com"], host)


def test_nothing_is_blocked_without_entries() -> None:
    assert not is_fetch_blocked([], "example.com")


def test_a_listed_egress_holds_its_hosts_folded() -> None:
    assert list_egress(["PyPI.org.", "db.example"]) == EgressList(
        frozenset({"pypi.org", "db.example"})
    )
