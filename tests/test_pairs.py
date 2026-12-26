from dataclasses import replace
from typing import Any, get_args

import pytest

from orbit.agent.domain.pairs import (
    MAX_ARGUMENT_BYTES,
    MAX_COMMAND_ARGUMENTS,
    MAX_CONTRACT_BYTES,
    MAX_CONTRACT_SERVICES,
    MAX_CONTRACT_STEPS,
    MAX_CONTRACT_TEXT_BYTES,
    MAX_PEER_MESSAGE_BYTES,
    MAX_READY_URL_BYTES,
    MAX_STEP_ENV_BYTES,
    MAX_STEP_ENV_ENTRIES,
    MAX_WORKSPACE_BYTES,
    Contract,
    ContractRefused,
    ContractTerms,
    IntegrationService,
    IntegrationStep,
    PairSideName,
    TaskPair,
    TaskRef,
    choose_landing_order,
    cut_message,
    diff_contracts,
    find_other_side,
    find_owner_side,
    is_bound,
    is_escalated,
    is_spent,
    is_working,
    name_side,
    read_contract,
    write_contract_version,
)
from orbit.protocol import PairState

WORKSPACES = ("api", "client")

SERVICE = {
    "workspace": "api",
    "command": ["uv", "run", "serve"],
    "port": 8000,
    "ready": "http://localhost:8000/health",
}
READY = "http://localhost:8000/"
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
    return Contract("c1", "p1", version, text, files, (), ())


def test_a_valid_contract_is_read_into_its_terms() -> None:
    assert read_contract(VALID, WORKSPACES) == ContractTerms(
        text="GET /items returns the items.",
        files={"api/openapi.yaml": "openapi: 3.1.0\n"},
        services=(
            IntegrationService("api", ("uv", "run", "serve"), 8000, "http://localhost:8000/health"),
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
            f"files: Value error, {len('big') + 300 * 1024} bytes are"
            f" more than {MAX_CONTRACT_BYTES}",
        ),
        (
            {"files": {"p" * MAX_CONTRACT_BYTES + "q": ""}},
            "files",
            f"files: Value error, {MAX_CONTRACT_BYTES + 1} bytes are"
            f" more than {MAX_CONTRACT_BYTES}",
        ),
        (
            {"files": {"/" + "p" * MAX_CONTRACT_BYTES: ""}},
            "files",
            f"files: Value error, {MAX_CONTRACT_BYTES + 1} bytes are"
            f" more than {MAX_CONTRACT_BYTES}",
        ),
        (
            {"files": {"a": "x" * (MAX_CONTRACT_BYTES - 1), "b": ""}},
            "files",
            f"files: Value error, {MAX_CONTRACT_BYTES + 1} bytes are"
            f" more than {MAX_CONTRACT_BYTES}",
        ),
        (
            {
                "services": [
                    SERVICE | {"ready": READY + "x" * (MAX_READY_URL_BYTES - len(READY) + 1)}
                ]
            },
            "services",
            f"services.1.ready: Value error, {MAX_READY_URL_BYTES + 1} bytes are more than"
            f" {MAX_READY_URL_BYTES}",
        ),
        (
            {"services": [SERVICE, SERVICE | {"workspace": "w" * (MAX_WORKSPACE_BYTES + 1)}]},
            "services",
            f"services.2.workspace: Value error, {MAX_WORKSPACE_BYTES + 1} bytes are more than"
            f" {MAX_WORKSPACE_BYTES}",
        ),
        (
            {"steps": [STEP | {"workspace": "w" * (MAX_WORKSPACE_BYTES + 1)}]},
            "steps",
            f"steps.1.workspace: Value error, {MAX_WORKSPACE_BYTES + 1} bytes are more than"
            f" {MAX_WORKSPACE_BYTES}",
        ),
        (
            {"text": "é" * (MAX_CONTRACT_TEXT_BYTES // 2 + 1)},
            "text",
            f"text: Value error, {MAX_CONTRACT_TEXT_BYTES + 2} bytes are more than"
            f" {MAX_CONTRACT_TEXT_BYTES}",
        ),
        (
            {"steps": [STEP | {"command": ["npm", "é" * (MAX_ARGUMENT_BYTES // 2 + 1)]}]},
            "steps",
            f"steps.1.command: Value error, argument 2 has {MAX_ARGUMENT_BYTES + 2}"
            " bytes, more than"
            f" {MAX_ARGUMENT_BYTES}",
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
        (
            {"text": "x" * (MAX_CONTRACT_TEXT_BYTES + 1)},
            "text",
            f"text: Value error, {MAX_CONTRACT_TEXT_BYTES + 1} bytes are more than"
            f" {MAX_CONTRACT_TEXT_BYTES}",
        ),
        (
            {"services": [SERVICE] * (MAX_CONTRACT_SERVICES + 1)},
            "services",
            f"services: Value error, {MAX_CONTRACT_SERVICES + 1} services are more than"
            f" {MAX_CONTRACT_SERVICES}",
        ),
        (
            {"steps": [STEP] * (MAX_CONTRACT_STEPS + 1)},
            "steps",
            f"steps: Value error, {MAX_CONTRACT_STEPS + 1} steps are"
            f" more than {MAX_CONTRACT_STEPS}",
        ),
        (
            {"services": [SERVICE, SERVICE | {"command": ["x"] * (MAX_COMMAND_ARGUMENTS + 1)}]},
            "services",
            f"services.2.command: Value error, {MAX_COMMAND_ARGUMENTS + 1} arguments are more than"
            f" {MAX_COMMAND_ARGUMENTS}",
        ),
        (
            {"steps": [STEP | {"command": ["npm", "x" * (MAX_ARGUMENT_BYTES + 1)]}]},
            "steps",
            f"steps.1.command: Value error, argument 2 has {MAX_ARGUMENT_BYTES + 1}"
            " bytes, more than"
            f" {MAX_ARGUMENT_BYTES}",
        ),
        (
            {"steps": [STEP | {"env": {f"K{n}": "" for n in range(MAX_STEP_ENV_ENTRIES + 1)}}]},
            "steps",
            f"steps.1.env: Value error, {MAX_STEP_ENV_ENTRIES + 1} entries are more than"
            f" {MAX_STEP_ENV_ENTRIES}",
        ),
        (
            {"steps": [STEP, STEP | {"env": {"K": "x" * MAX_STEP_ENV_BYTES}}]},
            "steps",
            f"steps.2.env: Value error, {MAX_STEP_ENV_BYTES + 1} bytes are"
            f" more than {MAX_STEP_ENV_BYTES}",
        ),
    ],
)
def test_a_bad_contract_is_refused_naming_its_argument(
    change: dict[str, Any], argument: str, reason: str
) -> None:
    assert read_contract(VALID | change, WORKSPACES) == ContractRefused(argument, reason)


def test_a_contract_without_text_is_refused_naming_it() -> None:
    assert read_contract({}, WORKSPACES) == ContractRefused("text", "text: Field required")


def test_a_contract_of_exactly_64_files_and_256_kb_of_paths_and_contents_is_read() -> None:
    small = {f"f{n}": "" for n in range(63)}
    paths_size = sum(len(path) for path in small) + len("big")
    files = small | {"big": "x" * (MAX_CONTRACT_BYTES - paths_size)}
    terms = read_contract({"text": "", "files": files}, WORKSPACES)
    assert isinstance(terms, ContractTerms)
    assert len(terms.files) == 64


def test_a_contract_at_every_other_limit_is_read() -> None:
    command = ["x" * MAX_ARGUMENT_BYTES] * MAX_COMMAND_ARGUMENTS
    services = [SERVICE | {"command": command}] * MAX_CONTRACT_SERVICES
    many_entries = STEP | {"env": {f"K{n}": "" for n in range(MAX_STEP_ENV_ENTRIES)}}
    large_entry = STEP | {"env": {"K": "x" * (MAX_STEP_ENV_BYTES - 1)}}
    steps = [many_entries, large_entry] + [STEP] * (MAX_CONTRACT_STEPS - 2)
    contract = {"text": "x" * MAX_CONTRACT_TEXT_BYTES, "services": services, "steps": steps}
    terms = read_contract(contract, WORKSPACES)
    assert isinstance(terms, ContractTerms)
    assert (len(terms.services), len(terms.steps)) == (MAX_CONTRACT_SERVICES, MAX_CONTRACT_STEPS)


def test_a_contract_with_a_path_making_exactly_256_kb_is_read() -> None:
    terms = read_contract({"text": "", "files": {"p" * MAX_CONTRACT_BYTES: ""}}, WORKSPACES)
    assert isinstance(terms, ContractTerms)


def test_a_ready_url_of_exactly_its_cap_is_read() -> None:
    ready = READY + "é" * ((MAX_READY_URL_BYTES - len(READY)) // 2)
    assert len(ready.encode()) == MAX_READY_URL_BYTES
    terms = read_contract(VALID | {"services": [SERVICE | {"ready": ready}]}, WORKSPACES)
    assert isinstance(terms, ContractTerms)
    assert terms.services[0].ready == ready


def test_a_workspace_of_exactly_its_cap_is_checked_against_the_pair() -> None:
    workspace = "w" * MAX_WORKSPACE_BYTES
    service = SERVICE | {"workspace": workspace}
    step = STEP | {"workspace": workspace}
    contract = VALID | {"services": [service], "steps": [step]}
    terms = read_contract(contract, (workspace, "client"))
    assert isinstance(terms, ContractTerms)
    assert (terms.services[0].workspace_id, terms.steps[0].workspace_id) == (workspace, workspace)


@pytest.mark.parametrize(
    ("limit", "used", "spent"),
    [(3, 0, False), (3, 1, False), (3, 2, True), (1, 0, True)],
)
def test_a_pairs_contract_changes_run_out_at_the_change_that_reaches_the_limit(
    limit: int, used: int, spent: bool
) -> None:
    assert is_spent(make_pair(used), limit) is spent


SIDES = [
    (state, task, side, other)
    for state in get_args(PairState)
    for task, side, other in ((PROVIDER, "provider", CONSUMER), (CONSUMER, "consumer", PROVIDER))
]


@pytest.mark.parametrize(("state", "task", "side", "other"), SIDES)
def test_a_task_is_named_by_its_side_of_the_pair_in_any_state(
    state: PairState, task: TaskRef, side: PairSideName, other: TaskRef
) -> None:
    assert name_side(replace(make_pair(0), state=state), task) == side


@pytest.mark.parametrize(("state", "task", "side", "other"), SIDES)
def test_the_other_side_of_a_pair_is_the_side_not_given_in_any_state(
    state: PairState, task: TaskRef, side: PairSideName, other: TaskRef
) -> None:
    assert find_other_side(replace(make_pair(0), state=state), task) == other


@pytest.mark.parametrize(
    ("state", "working"), [(state, state == "working") for state in get_args(PairState)]
)
def test_a_pair_works_only_in_the_working_state(state: PairState, working: bool) -> None:
    assert is_working(replace(make_pair(0), state=state)) is working


def test_no_pair_isnt_working() -> None:
    assert not is_working(None)


@pytest.mark.parametrize(
    ("state", "escalated"), [(state, state == "escalated") for state in get_args(PairState)]
)
def test_a_pair_is_escalated_only_in_the_escalated_state(state: PairState, escalated: bool) -> None:
    assert is_escalated(replace(make_pair(0), state=state)) is escalated


@pytest.mark.parametrize(
    ("state", "bound"),
    [
        (state, state in {"working", "integrating", "ready", "landing"})
        for state in get_args(PairState)
    ],
)
def test_a_pairs_sides_are_bound_to_its_contract_from_working_until_landed(
    state: PairState, bound: bool
) -> None:
    assert is_bound(replace(make_pair(0), state=state)) is bound


def test_no_pair_binds() -> None:
    assert not is_bound(None)


def test_no_pair_isnt_escalated() -> None:
    assert not is_escalated(None)


@pytest.mark.parametrize(
    ("owner_workspace", "owner"),
    [("api", PROVIDER), ("client", CONSUMER)],
    ids=["provider", "consumer"],
)
def test_the_owner_side_of_a_pair_is_the_side_in_its_owner_workspace(
    owner_workspace: str, owner: TaskRef
) -> None:
    pair = replace(make_pair(0), owner_workspace_id=owner_workspace)

    assert find_owner_side(pair) == owner


def test_the_provider_lands_before_the_consumer() -> None:
    assert choose_landing_order(make_pair(0)) == (PROVIDER, CONSUMER)


@pytest.mark.parametrize(
    "text",
    ["", "hello", "x" * MAX_PEER_MESSAGE_BYTES, "é" * (MAX_PEER_MESSAGE_BYTES // 2)],
)
def test_a_message_within_8_kb_is_kept_whole(text: str) -> None:
    assert cut_message(text) == text


@pytest.mark.parametrize("text", ["x" * (MAX_PEER_MESSAGE_BYTES + 1), "é" * MAX_PEER_MESSAGE_BYTES])
def test_a_longer_message_is_cut_to_8_kb_with_a_mark(text: str) -> None:
    cut = cut_message(text)
    assert cut.endswith("\n[… cut]")
    assert text.startswith(cut.removesuffix("\n[… cut]"))
    assert MAX_PEER_MESSAGE_BYTES - 1 <= len(cut.encode()) <= MAX_PEER_MESSAGE_BYTES


@pytest.mark.parametrize(
    ("text", "dropped"),
    [
        ("x" + "é" * MAX_PEER_MESSAGE_BYTES, 1),
        ("€" * MAX_PEER_MESSAGE_BYTES, 1),
        ("xx" + "€" * MAX_PEER_MESSAGE_BYTES, 2),
        ("😀" * MAX_PEER_MESSAGE_BYTES, 2),
        ("xxx" + "😀" * MAX_PEER_MESSAGE_BYTES, 3),
    ],
    ids=["2-byte", "3-byte-1", "3-byte-2", "4-byte-2", "4-byte-3"],
)
def test_a_cut_that_falls_mid_character_drops_the_partial_character(
    text: str, dropped: int
) -> None:
    cut = cut_message(text)
    kept = cut.removesuffix("\n[… cut]")
    assert cut.endswith("\n[… cut]")
    assert text.startswith(kept)
    assert "\ufffd" not in cut
    assert len(cut.encode()) == MAX_PEER_MESSAGE_BYTES - dropped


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


@pytest.mark.parametrize("version", [1, 5])
def test_a_contract_version_says_its_terms_under_its_pairs_contract_id(version: int) -> None:
    terms = ContractTerms("GET /items.", {"api.md": "GET"}, (), ())

    assert write_contract_version(make_pair(0), version, terms) == Contract(
        "c1", "p1", version, "GET /items.", {"api.md": "GET"}, (), ()
    )
