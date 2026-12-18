"""Pairs of tasks: a contract read from a call's arguments or refused naming the argument at
fault, when a pair's contract changes run out, the order its sides land in, how a peer message
is cut, and the diff between two versions of a contract."""

from typing import Any

import pytest

from orbit.agent.domain.pairs import (
    CONTRACT_BYTES,
    PEER_MESSAGE_BYTES,
    Contract,
    ContractRefused,
    ContractTerms,
    IntegrationStep,
    ServiceSide,
    TaskPair,
    TaskRef,
    choose_landing_order,
    cut_message,
    diff_contracts,
    is_spent,
    read_contract,
)

WORKSPACES = ("api", "client")

SERVICE = {
    "workspace": "api",
    "command": ["uv", "run", "serve"],
    "port": 8000,
    "ready": "http://localhost:8000/health",
}
STEP = {"workspace": "client", "command": ["npm", "test"], "env": {"API": "http://localhost:8000"}}
VALID: dict[str, Any] = {
    "text": "GET /items returns the items.",
    "files": {"api/openapi.yaml": "openapi: 3.1.0\n"},
    "services": [SERVICE],
    "steps": [STEP],
}

PROVIDER = TaskRef("api", "s1", "t1")
CONSUMER = TaskRef("client", "s1", "t7")


def make_pair(revisions_used: int) -> TaskPair:
    """A working pair of ``PROVIDER`` and ``CONSUMER`` that has used ``revisions_used``
    contract changes."""
    return TaskPair(
        id="p1",
        owner_workspace_id="api",
        provider=PROVIDER,
        consumer=CONSUMER,
        contract_id="c1",
        state="working",
        messages_used=0,
        revisions_used=revisions_used,
    )


def make_contract(version: int, text: str, files: dict[str, str]) -> Contract:
    """The ``version`` of the contract ``c1`` saying ``text`` with ``files``."""
    return Contract("c1", "p1", version, text, files, (), ())


def test_a_valid_contract_is_read_into_its_terms() -> None:
    assert read_contract(VALID, WORKSPACES) == ContractTerms(
        text="GET /items returns the items.",
        files={"api/openapi.yaml": "openapi: 3.1.0\n"},
        services=(
            ServiceSide("api", ("uv", "run", "serve"), 8000, "http://localhost:8000/health"),
        ),
        steps=(IntegrationStep("client", ("npm", "test"), {"API": "http://localhost:8000"}),),
    )


def test_a_contract_of_text_alone_has_no_files_services_or_steps() -> None:
    assert read_contract({"text": "Agree."}, WORKSPACES) == ContractTerms("Agree.", {}, (), ())


@pytest.mark.parametrize(
    ("change", "argument", "reason"),
    [
        (
            {"files": {f"f{n}": "" for n in range(65)}},
            "files",
            "files: Value error, 65 files are more than 64",
        ),
        (
            {"files": {"big": "x" * (300 * 1024)}},
            "files",
            f"files: Value error, {300 * 1024} bytes are more than {CONTRACT_BYTES}",
        ),
        (
            {"files": {"../x": ""}},
            "files",
            "files: Value error, '../x' isn't a relative path inside the project",
        ),
        (
            {"services": [SERVICE | {"port": 0}]},
            "services",
            "services.1.port: Input should be greater than or equal to 1",
        ),
        (
            {"services": [SERVICE | {"port": 65536}]},
            "services",
            "services.1.port: Input should be less than or equal to 65535",
        ),
        (
            {"services": [SERVICE | {"ready": "http://example.com:8000/health"}]},
            "services",
            "services.1: Value error, 'http://example.com:8000/health' isn't an"
            " http://localhost:8000/ URL for the service",
        ),
        (
            {"services": [SERVICE | {"ready": "http://localhost:9000/health"}]},
            "services",
            "services.1: Value error, 'http://localhost:9000/health' isn't an"
            " http://localhost:8000/ URL for the service",
        ),
        (
            {"services": [SERVICE | {"ready": "http://localhost:x/"}]},
            "services",
            "services.1: Value error, 'http://localhost:x/' isn't an http://localhost:8000/ URL"
            " for the service",
        ),
        (
            {"services": [SERVICE | {"workspace": "other"}]},
            "services",
            "services.1.workspace: 'other' isn't either workspace of the pair",
        ),
        (
            {"steps": [STEP, STEP | {"workspace": "third"}]},
            "steps",
            "steps.2.workspace: 'third' isn't either workspace of the pair",
        ),
        (
            {"steps": [STEP | {"command": []}]},
            "steps",
            "steps.1.command: Tuple should have at least 1 item after validation, not 0",
        ),
        ({"surprise": 1}, "surprise", "surprise: Extra inputs are not permitted"),
    ],
)
def test_a_bad_contract_is_refused_naming_its_argument(
    change: dict[str, Any], argument: str, reason: str
) -> None:
    assert read_contract(VALID | change, WORKSPACES) == ContractRefused(argument, reason)


def test_a_contract_without_text_is_refused_naming_it() -> None:
    assert read_contract({}, WORKSPACES) == ContractRefused("text", "text: Field required")


def test_a_contract_of_exactly_64_files_and_256_kb_is_read() -> None:
    files = {f"f{n}": "" for n in range(63)} | {"big": "x" * CONTRACT_BYTES}
    terms = read_contract({"text": "", "files": files}, WORKSPACES)
    assert isinstance(terms, ContractTerms)
    assert len(terms.files) == 64


@pytest.mark.parametrize(
    ("limit", "used", "spent"),
    [(3, 0, False), (3, 1, False), (3, 2, True), (1, 0, True)],
)
def test_a_pairs_contract_changes_run_out_at_the_change_that_reaches_the_limit(
    limit: int, used: int, spent: bool
) -> None:
    assert is_spent(make_pair(used), limit) is spent


def test_the_provider_lands_before_the_consumer() -> None:
    assert choose_landing_order(make_pair(0)) == (PROVIDER, CONSUMER)


@pytest.mark.parametrize(
    "text",
    ["", "hello", "x" * PEER_MESSAGE_BYTES, "é" * (PEER_MESSAGE_BYTES // 2)],
)
def test_a_message_within_8_kb_is_kept_whole(text: str) -> None:
    assert cut_message(text) == text


@pytest.mark.parametrize("text", ["x" * (PEER_MESSAGE_BYTES + 1), "é" * PEER_MESSAGE_BYTES])
def test_a_longer_message_is_cut_to_8_kb_with_a_mark(text: str) -> None:
    cut = cut_message(text)
    assert cut.endswith("\n[… cut]")
    assert text.startswith(cut.removesuffix("\n[… cut]"))
    assert PEER_MESSAGE_BYTES - 1 <= len(cut.encode()) <= PEER_MESSAGE_BYTES


@pytest.mark.parametrize(
    ("old", "new", "diff"),
    [
        (make_contract(1, "a\n", {}), make_contract(2, "a\n", {}), ""),
        (
            make_contract(1, "a\nb", {}),
            make_contract(2, "a\nc", {}),
            "--- contract v1\n+++ contract v2\n@@ -1,2 +1,2 @@\n a\n-b\n+c\n",
        ),
        (
            make_contract(1, "a", {"same": "s\n", "gone": "g\n"}),
            make_contract(2, "a", {"same": "s\n", "new": "n\n"}),
            "--- v1/gone\n+++ /dev/null\n@@ -1 +0,0 @@\n-g\n"
            "--- /dev/null\n+++ v2/new\n@@ -0,0 +1 @@\n+n\n",
        ),
        (
            make_contract(2, "a", {"f": "x\n"}),
            make_contract(3, "b", {"f": "y\n"}),
            "--- contract v2\n+++ contract v3\n@@ -1 +1 @@\n-a\n+b\n"
            "--- v2/f\n+++ v3/f\n@@ -1 +1 @@\n-x\n+y\n",
        ),
    ],
)
def test_a_contracts_diff_covers_its_text_and_each_changed_file(
    old: Contract, new: Contract, diff: str
) -> None:
    assert diff_contracts(old, new) == diff
