from dataclasses import replace
from typing import Any

import pytest

from orbit.agent.domain.habitat_proposals import (
    CREATE_PROMPT,
    MAX_NOTES_CHARACTERS,
    HabitatProposal,
    ProposalBases,
    ProposalFiles,
    ProposalRefused,
    _read_habitat_table,
    add_need,
    check_confirmation,
    check_mirror_hosts,
    check_proposal_files,
    choose_confirmation,
    confirm_record,
    find_config_changes,
    merge_config,
    propose_record,
    read_habitat_proposal,
    rebase_proposal_files,
    restore_unconfirmed,
    show_awaiting,
    word_fix_prompt,
    word_invalid_proposal,
    word_landing,
)
from orbit.agent.domain.habitat_settings import HabitatSettings, NetworkMode
from orbit.agent.domain.habitats import HabitatOrigin, start_habitat
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import HabitatAwaiting, HabitatStep
from orbit.protocol.habitats import CONFIRMATION_DIFFERS, NOTHING_AWAITING, ConfirmRefusal

VALID: dict[str, Any] = {
    "dockerfile_path": "docker/dev.Dockerfile",
    "target": "dev",
    "verify": [{"name": "Tests", "command": ["uv", "run", "pytest"]}],
    "allowed_hosts": ["pypi.internal.example"],
    "notes": "  Adds uv.\n",
}


def test_valid_arguments_read_as_a_proposal_with_its_notes_stripped() -> None:
    assert read_habitat_proposal(VALID) == HabitatProposal(
        dockerfile_path="docker/dev.Dockerfile",
        target="dev",
        verify=(VerificationStep("Tests", ("uv", "run", "pytest")),),
        allowed_hosts=("pypi.internal.example",),
        notes="Adds uv.",
    )


def test_only_the_dockerfile_path_is_needed() -> None:
    assert read_habitat_proposal({"dockerfile_path": "Containerfile"}) == HabitatProposal(
        "Containerfile", None, (), (), ""
    )


@pytest.mark.parametrize(
    ("change", "argument", "reason"),
    [
        (
            {"dockerfile_path": "../x"},
            "dockerfile_path",
            "dockerfile_path: Value error, '../x' isn't a relative path inside the project",
        ),
        (
            {"dockerfile_path": "/x"},
            "dockerfile_path",
            "dockerfile_path: Value error, '/x' isn't a relative path inside the project",
        ),
        (
            {"dockerfile_path": ""},
            "dockerfile_path",
            "dockerfile_path: Value error, '' isn't a relative path inside the project",
        ),
        ({"target": ""}, "target", "target: String should have at least 1 character"),
        (
            {"allowed_hosts": ["https://x"]},
            "allowed_hosts",
            "allowed_hosts: Value error, 'https://x' isn't a host name, without a scheme, port"
            " or path",
        ),
        (
            {"verify": [{"name": "Tests", "command": []}]},
            "verify",
            "verify: Value error, step 1 has no command",
        ),
        (
            {"verify": [{"name": "Tests", "command": [" "]}]},
            "verify",
            "verify: Value error, step 1 has no program",
        ),
        (
            {"verify": [{"name": "A", "command": ["a"]}, {"name": "A", "command": ["b"]}]},
            "verify",
            "verify: Value error, step 2 has the same name as step 1",
        ),
        ({"verify": [{"name": "Tests"}]}, "verify", "verify.1.command: Field required"),
        ({"notes": 3}, "notes", "notes: Input should be a valid string"),
    ],
)
def test_bad_arguments_are_refused_naming_the_argument(
    change: dict[str, Any], argument: str, reason: str
) -> None:
    assert read_habitat_proposal(VALID | change) == ProposalRefused(argument, reason)


def test_a_call_without_a_dockerfile_path_is_refused_naming_it() -> None:
    assert read_habitat_proposal({}) == ProposalRefused(
        "dockerfile_path", "dockerfile_path: Field required"
    )


def test_an_invalid_proposal_is_worded_with_its_reason() -> None:
    refused = ProposalRefused("stage", "stage: Extra inputs are not permitted")
    assert word_invalid_proposal(refused) == (
        "Proposal refused: stage: Extra inputs are not permitted"
    )


def test_an_unknown_argument_is_refused_naming_it() -> None:
    refused = read_habitat_proposal(VALID | {"stage": "dev"})
    assert refused == ProposalRefused("stage", "stage: Extra inputs are not permitted")


def test_long_notes_are_cut_to_the_limit() -> None:
    proposal = read_habitat_proposal(VALID | {"notes": "x" * (MAX_NOTES_CHARACTERS + 10)})
    assert isinstance(proposal, HabitatProposal)
    assert len(proposal.notes) == MAX_NOTES_CHARACTERS
    assert proposal.notes.endswith("[… cut]")


def test_notes_within_the_limit_stay_whole() -> None:
    proposal = read_habitat_proposal(VALID | {"notes": "x" * MAX_NOTES_CHARACTERS})
    assert isinstance(proposal, HabitatProposal)
    assert proposal.notes == "x" * MAX_NOTES_CHARACTERS


PROPOSED = HabitatProposal("Containerfile", None, (), (), "Adds uv.\nAnd ruff.")
CONFIG = '[habitat]\nallowed_hosts = ["pypi.org"]\n\n[checks]\nsetup = "uv sync"\n'
TESTS_STEP = VerificationStep("Tests", ("pytest",))


def test_a_changed_dockerfile_and_dockerignore_are_the_proposals_files() -> None:
    changed = {"Containerfile": "FROM wolfi-base\n", ".dockerignore": None}
    assert check_proposal_files(changed, PROPOSED, None, None) == ProposalFiles(changed)


def test_other_changed_files_are_refused_every_one_named() -> None:
    changed = {"Containerfile": "FROM x\n", "src/a.py": "", "README.md": None}
    refused = check_proposal_files(changed, PROPOSED, None, None)
    assert refused == ProposalRefused(
        "files",
        "Only the habitat Dockerfile (Containerfile), .dockerignore and .orbit/config.toml may"
        " change; you changed README.md, src/a.py.",
    )


def test_the_habitat_tables_dockerfile_target_and_inputs_may_change() -> None:
    after = CONFIG.replace(
        "[habitat]\n", '[habitat]\ndockerfile = "dev.Dockerfile"\ntarget = "dev"\ninputs = ["a"]\n'
    )
    proposal = HabitatProposal("dev.Dockerfile", "dev", (), (), "")
    changed = {"dev.Dockerfile": "FROM x\n", ".orbit/config.toml": after}
    assert check_proposal_files(changed, proposal, CONFIG, after) == ProposalFiles(changed)


@pytest.mark.parametrize(
    ("after", "keys"),
    [
        (CONFIG.replace("[habitat]\n", "[habitat]\ntest_podman = true\n"), "habitat.test_podman"),
        (CONFIG.replace("[habitat]\n", "[habitat]\ncheck_tmp_mb = 512\n"), "habitat.check_tmp_mb"),
        (CONFIG.replace('"pypi.org"', '"pypi.org", "x.org"'), "habitat.allowed_hosts"),
        (CONFIG.replace("uv sync", "pip install"), "checks.setup"),
        ("fix_attempts = 2\n", "checks.setup, fix_attempts, habitat.allowed_hosts"),
    ],
)
def test_other_config_changes_are_refused_naming_each_key(after: str, keys: str) -> None:
    changed = {".orbit/config.toml": after}
    refused = check_proposal_files(changed, PROPOSED, CONFIG, after, ("Containerfile",))
    assert refused == ProposalRefused(
        "config",
        "In .orbit/config.toml only [habitat]'s dockerfile, target and inputs may change; you"
        f" changed {keys}.",
    )


def test_a_config_that_isnt_toml_is_refused() -> None:
    changed = {".orbit/config.toml": "[habitat"}
    refused = check_proposal_files(changed, PROPOSED, CONFIG, "[habitat", ("Containerfile",))
    assert isinstance(refused, ProposalRefused)
    assert refused.argument == "config"
    assert refused.reason.startswith(".orbit/config.toml isn't valid TOML:")


def test_reading_the_habitat_table_of_a_config_that_isnt_toml_refuses_it() -> None:
    refused = _read_habitat_table("[habitat")
    assert isinstance(refused, ProposalRefused)
    assert refused.argument == "config"
    assert refused.reason.startswith(".orbit/config.toml isn't valid TOML:")


def test_reading_a_habitat_that_isnt_a_table_refuses_it_as_invalid() -> None:
    refused = _read_habitat_table("habitat = 3\n")
    assert isinstance(refused, ProposalRefused)
    assert refused.reason.startswith("[habitat] in .orbit/config.toml is invalid:")


def test_a_config_added_whole_differs_in_each_of_its_keys() -> None:
    assert find_config_changes(None, '[habitat]\ntarget = "dev"\n') == ["habitat.target"]


@pytest.mark.parametrize(
    ("changed", "tracked"),
    [({".dockerignore": "x"}, ()), ({"Containerfile": None}, ("Containerfile",))],
)
def test_a_dockerfile_neither_written_nor_tracked_is_refused(
    changed: dict[str, str | None], tracked: tuple[str, ...]
) -> None:
    assert check_proposal_files(changed, PROPOSED, None, None, tracked) == ProposalRefused(
        "dockerfile_path", "Containerfile isn't in the repository, nor among the files you changed."
    )


def test_a_tracked_dockerfile_left_unchanged_is_accepted() -> None:
    changed = {".dockerignore": "x"}
    accepted = check_proposal_files(changed, PROPOSED, None, None, ("Containerfile",))
    assert accepted == ProposalFiles(changed)


RECORD = start_habitat("w1", HabitatOrigin("repository", "Containerfile", None), ("pypi.org",))


@pytest.mark.parametrize(
    ("proposal", "checks", "confirmation"),
    [
        (PROPOSED, (), "build"),
        (HabitatProposal("Containerfile", None, (), ("pypi.org",), ""), (), "build"),
        (HabitatProposal("Containerfile", None, (), ("x.org",), ""), (TESTS_STEP,), "confirm"),
        (HabitatProposal("Containerfile", None, (TESTS_STEP,), (), ""), (), "confirm"),
        (HabitatProposal("Containerfile", None, (TESTS_STEP,), (), ""), (TESTS_STEP,), "build"),
    ],
)
def test_new_hosts_or_unconfirmed_verify_steps_wait_for_the_owner(
    proposal: HabitatProposal, checks: tuple[VerificationStep, ...], confirmation: str
) -> None:
    assert choose_confirmation(proposal, RECORD, checks) == confirmation


WAITING = HabitatProposal("dev.Dockerfile", "dev", (TESTS_STEP,), ("pypi.org", "x.org"), "Why.")
SHOWN_STEP = HabitatStep(name=TESTS_STEP.name, command=TESTS_STEP.command)


def test_a_waiting_proposal_shows_only_its_new_hosts_and_its_unconfirmed_steps() -> None:
    assert show_awaiting(WAITING, RECORD) == HabitatAwaiting(
        dockerfile_path="dev.Dockerfile",
        target="dev",
        verify=(SHOWN_STEP,),
        allowed_hosts=("x.org",),
        notes="Why.",
    )
    confirmed = replace(RECORD, verify=(TESTS_STEP,))
    assert show_awaiting(WAITING, confirmed).verify == ()


@pytest.mark.parametrize(
    ("verify", "hosts", "refusal"),
    [
        ((SHOWN_STEP,), ("x.org",), None),
        ([SHOWN_STEP], ["x.org"], None),
        (None, ("x.org",), CONFIRMATION_DIFFERS),
        ((SHOWN_STEP,), None, CONFIRMATION_DIFFERS),
        ((SHOWN_STEP,), ("x.org", "y.org"), CONFIRMATION_DIFFERS),
    ],
)
def test_a_confirmation_must_name_exactly_what_waits(
    verify: tuple[HabitatStep, ...] | None,
    hosts: tuple[str, ...] | None,
    refusal: ConfirmRefusal | None,
) -> None:
    assert check_confirmation(show_awaiting(WAITING, RECORD), verify, hosts) == refusal


def test_confirming_what_nothing_waits_with_is_refused_and_none_names_none() -> None:
    nothing_new = show_awaiting(HabitatProposal("Containerfile", None, (), (), ""), RECORD)
    assert check_confirmation(None, None, None) == NOTHING_AWAITING
    assert check_confirmation(nothing_new, None, None) is None


def test_a_confirmed_proposal_adds_its_new_hosts_and_makes_its_steps_the_records() -> None:
    confirmed = confirm_record(RECORD, WAITING)
    assert (confirmed.allowed_hosts, confirmed.verify) == (("pypi.org", "x.org"), (TESTS_STEP,))


def test_a_confirmed_proposal_naming_no_steps_keeps_the_records() -> None:
    record = replace(RECORD, verify=(TESTS_STEP,))
    confirmed = confirm_record(record, HabitatProposal("Containerfile", None, (), ("x.org",), ""))
    assert confirmed.verify == (TESTS_STEP,)


def test_an_unconfirmed_record_takes_back_its_hosts_and_steps_and_keeps_the_rest() -> None:
    confirmed = replace(confirm_record(RECORD, WAITING), last_failure="Earlier.")
    unconfirmed = restore_unconfirmed(confirmed, RECORD)
    assert unconfirmed == replace(RECORD, last_failure="Earlier.")


def test_a_proposed_record_comes_from_the_builder_with_its_dockerfile_and_target() -> None:
    proposed = propose_record(RECORD, HabitatProposal("dev.Dockerfile", "dev", (), (), ""))
    assert (proposed.source, proposed.dockerfile_path, proposed.target) == (
        "builder",
        "dev.Dockerfile",
        "dev",
    )


def test_a_landing_is_titled_by_the_notes_first_line() -> None:
    assert word_landing(PROPOSED) == "Update the habitat: Adds uv."
    assert word_landing(HabitatProposal("Containerfile", None, (), (), "")) == "Update the habitat"


def test_the_builders_prompts_say_whats_needed() -> None:
    assert "no habitat Dockerfile" in CREATE_PROMPT
    assert "Build failed:\nboom" in word_fix_prompt("Build failed:\nboom")
    assert add_need("Fix it.", "ffmpeg") == "Fix it.\n\nAlso needed: ffmpeg"


@pytest.mark.parametrize(
    ("proposal", "after", "reason"),
    [
        (
            HabitatProposal("docker/Dockerfile", None, (), (), ""),
            CONFIG,
            "[habitat] dockerfile in .orbit/config.toml must name docker/Dockerfile, so orbit"
            " finds your Dockerfile when the workspace opens again; it finds Containerfile.",
        ),
        (
            HabitatProposal("Dockerfile", None, (), (), ""),
            CONFIG,
            "[habitat] dockerfile in .orbit/config.toml must name Dockerfile, so orbit finds"
            " your Dockerfile when the workspace opens again; it finds Containerfile.",
        ),
        (
            HabitatProposal("Containerfile", "dev", (), (), ""),
            CONFIG,
            "[habitat] target in .orbit/config.toml must be dev, as your proposal's is, so orbit"
            " builds the same stage when the workspace opens again; it's unset.",
        ),
        (
            PROPOSED,
            CONFIG.replace("[habitat]\n", '[habitat]\ntarget = "dev"\n'),
            "[habitat] target in .orbit/config.toml must be unset, as your proposal's is, so"
            " orbit builds the same stage when the workspace opens again; it's dev.",
        ),
    ],
)
def test_a_proposal_the_config_wouldnt_find_again_is_refused_naming_the_key(
    proposal: HabitatProposal, after: str, reason: str
) -> None:
    changed = {proposal.dockerfile_path: "FROM x\n", ".orbit/config.toml": after}
    refused = check_proposal_files(changed, proposal, CONFIG, after, ("Containerfile",))
    assert refused == ProposalRefused("config", reason)


def test_a_proposal_with_an_invalid_habitat_table_is_refused() -> None:
    after = CONFIG.replace("[habitat]\n", "[habitat]\ntarget = 3\n")
    changed = {"Containerfile": "FROM x\n", ".orbit/config.toml": after}
    refused = check_proposal_files(changed, PROPOSED, CONFIG, after)
    assert refused == ProposalRefused(
        "config",
        "[habitat] in .orbit/config.toml is invalid: target: Input should be a valid string",
    )


UNKNOWN_KEY_CONFIG = CONFIG.replace("[habitat]\n", '[habitat]\nalowed_hosts = ["x.example"]\n')


def test_a_proposal_beside_an_unknown_habitat_key_is_accepted() -> None:
    changed = {"Containerfile": "FROM x\n"}
    files = check_proposal_files(changed, PROPOSED, UNKNOWN_KEY_CONFIG, UNKNOWN_KEY_CONFIG)
    assert files == ProposalFiles(changed)


def test_a_known_habitat_key_with_a_bad_value_beside_an_unknown_one_is_refused() -> None:
    after = UNKNOWN_KEY_CONFIG.replace("[habitat]\n", "[habitat]\ntarget = 3\n")
    changed = {"Containerfile": "FROM x\n", ".orbit/config.toml": after}
    refused = check_proposal_files(changed, PROPOSED, UNKNOWN_KEY_CONFIG, after)
    assert refused == ProposalRefused(
        "config",
        "[habitat] in .orbit/config.toml is invalid: target: Input should be a valid string",
    )


def test_the_dockerfile_named_beside_an_unknown_habitat_key_is_still_checked() -> None:
    after = UNKNOWN_KEY_CONFIG.replace("[habitat]\n", '[habitat]\ndockerfile = "Dockerfile"\n')
    changed = {"Containerfile": "FROM x\n", ".orbit/config.toml": after}
    refused = check_proposal_files(changed, PROPOSED, UNKNOWN_KEY_CONFIG, after, ("Dockerfile",))
    assert refused == ProposalRefused(
        "config",
        "[habitat] dockerfile in .orbit/config.toml must name Containerfile, so orbit finds"
        " your Dockerfile when the workspace opens again; it finds Dockerfile.",
    )


def test_a_configured_dockerfile_thats_gone_is_found_as_none() -> None:
    proposal = HabitatProposal("docker/Dockerfile", None, (), (), "")
    after = CONFIG.replace("[habitat]\n", '[habitat]\ndockerfile = "deploy/Dockerfile"\n')
    changed = {"docker/Dockerfile": "FROM x\n", ".orbit/config.toml": after}
    refused = check_proposal_files(changed, proposal, CONFIG, after, ("Containerfile",))
    assert isinstance(refused, ProposalRefused)
    assert refused.reason.endswith("it finds none.")


BASE = "0123456789abcdef"
FROM_START = ProposalBases(BASE, {"Containerfile": "FROM a"}, {"Containerfile": "FROM a"})


def test_files_the_base_left_alone_since_the_copys_start_land_as_the_copy_has_them() -> None:
    changed = {"Containerfile": "FROM b\n", ".dockerignore": None}
    assert rebase_proposal_files(changed, FROM_START) == changed


@pytest.mark.parametrize(
    "start",
    [{"Containerfile": "FROM a", ".dockerignore": "x"}, {".dockerignore": "x"}],
)
def test_files_the_base_changed_since_the_copys_start_are_refused_every_one_named(
    start: dict[str, str | None],
) -> None:
    bases = ProposalBases(BASE, start, {"Containerfile": "FROM c", ".dockerignore": "y"})
    changed = {"Containerfile": "FROM b\n", ".dockerignore": "z\n"}
    assert rebase_proposal_files(changed, bases) == ProposalRefused(
        "files",
        "The base changed .dockerignore, Containerfile since your copy was made from it; merge"
        " the base's latest commit, 0123456789ab, into your copy, then propose again.",
    )


def test_a_file_the_copy_changed_as_the_base_did_lands() -> None:
    bases = ProposalBases(BASE, {"Containerfile": "FROM a"}, {"Containerfile": "FROM b"})
    assert rebase_proposal_files({"Containerfile": "FROM b\n"}, bases) == {
        "Containerfile": "FROM b\n"
    }


def test_a_config_the_base_changed_takes_the_keys_the_copy_changed() -> None:
    config = ".orbit/config.toml"
    bases = ProposalBases(BASE, {config: "fix_attempts = 2"}, {config: "fix_attempts = 5"})
    changed = {config: 'fix_attempts = 2\n[habitat]\ntarget = "dev"\n'}
    assert rebase_proposal_files(changed, bases) == {
        config: 'fix_attempts = 5\n[habitat]\ntarget = "dev"\n'
    }


def test_a_config_the_base_left_alone_lands_as_the_copy_has_it() -> None:
    config = ".orbit/config.toml"
    bases = ProposalBases(BASE, {config: "a = 1"}, {config: "a = 1"})
    assert rebase_proposal_files({config: "a = 2\n"}, bases) == {config: "a = 2\n"}


def test_a_merged_config_keeps_the_bases_comments_and_drops_keys_the_copy_removed() -> None:
    start = '[habitat]\ntarget = "dev"\ninputs = ["a"]'
    copy = '[habitat]\ntarget = "prod"\n'
    base = '# Ours.\nfix_attempts = 5\n\n[habitat]\ntarget = "dev"\ninputs = ["a"]'
    assert merge_config(start, copy, base) == (
        '# Ours.\nfix_attempts = 5\n\n[habitat]\ntarget = "prod"\n'
    )


def test_a_merged_config_makes_the_tables_the_copy_added() -> None:
    assert merge_config(None, '[habitat]\ntarget = "dev"\n', "fix_attempts = 5") == (
        'fix_attempts = 5\n[habitat]\ntarget = "dev"\n'
    )


def test_a_merged_config_of_nothing_is_empty() -> None:
    assert merge_config("a = 1", None, None) == ""


def test_a_base_config_that_isnt_toml_refuses_the_merge() -> None:
    config = ".orbit/config.toml"
    bases = ProposalBases(BASE, {config: None}, {config: "a = ["})
    merged = rebase_proposal_files({config: "a = 1"}, bases)
    assert isinstance(merged, ProposalRefused)
    assert merged.reason.startswith(".orbit/config.toml isn't valid TOML:")


def _rebase_config(start: str, copy: str, base: str) -> dict[str, str | None] | ProposalRefused:
    config = ".orbit/config.toml"
    return rebase_proposal_files(
        {config: copy}, ProposalBases(BASE, {config: start}, {config: base})
    )


def test_a_config_key_the_base_changed_otherwise_is_refused_naming_it() -> None:
    refused = _rebase_config(
        '[habitat]\ninputs = ["a"]',
        '[habitat]\ninputs = ["a", "c"]\n',
        '[habitat]\ninputs = ["a", "b"]',
    )
    assert refused == ProposalRefused(
        "config",
        "The base changed habitat.inputs in .orbit/config.toml since your copy was made from"
        " it; merge the base's latest commit, 0123456789ab, into your copy, then propose again.",
    )


def test_config_keys_the_base_changed_otherwise_are_refused_every_one_named() -> None:
    refused = _rebase_config(
        '[habitat]\ninputs = ["a"]\ntarget = "dev"',
        '[habitat]\ninputs = ["c"]\ntarget = "prod"\n',
        '[habitat]\ninputs = ["b"]\ntarget = "test"',
    )
    assert isinstance(refused, ProposalRefused)
    assert refused.reason.startswith("The base changed habitat.inputs, habitat.target in ")


def test_a_config_key_the_base_changed_to_the_copys_value_lands() -> None:
    merged = _rebase_config(
        '[habitat]\ninputs = ["a"]',
        '[habitat]\ninputs = ["a", "c"]\n',
        '[habitat]\ninputs = ["a", "c"]',
    )
    assert merged == {".orbit/config.toml": '[habitat]\ninputs = ["a", "c"]\n'}


def test_a_config_key_the_base_changed_beside_the_copys_lands_with_both() -> None:
    merged = _rebase_config(
        '[habitat]\ninputs = ["a"]\ntarget = "dev"',
        '[habitat]\ninputs = ["a", "c"]\ntarget = "dev"\n',
        '[habitat]\ninputs = ["a"]\ntarget = "prod"',
    )
    assert merged == {".orbit/config.toml": '[habitat]\ninputs = ["a", "c"]\ntarget = "prod"\n'}


def test_a_config_key_the_copy_removed_and_the_base_changed_is_refused() -> None:
    refused = _rebase_config(
        '[habitat]\ninputs = ["a"]\ntarget = "dev"',
        '[habitat]\ntarget = "dev"\n',
        '[habitat]\ninputs = ["a", "b"]\ntarget = "dev"',
    )
    assert isinstance(refused, ProposalRefused)
    assert refused.reason.startswith("The base changed habitat.inputs in ")


def test_a_merge_of_a_config_that_isnt_toml_is_refused() -> None:
    merged = merge_config(None, "a = [", None)
    assert isinstance(merged, ProposalRefused)
    assert merged.reason.startswith(".orbit/config.toml isn't valid TOML:")


MIRRORS = HabitatSettings(network="mirrors-only", mirror_hosts=("pypi.example.com",))


def test_a_mirrors_only_proposal_naming_public_hosts_is_refused_naming_each() -> None:
    proposal = replace(PROPOSED, allowed_hosts=("pypi.org", "PyPI.example.com.", "npmjs.org"))

    assert check_mirror_hosts(proposal, MIRRORS) == ProposalRefused(
        "allowed_hosts",
        "Only mirror hosts can be allowed while the network is mirrors-only: pypi.org, npmjs.org.",
    )


def test_a_mirrors_only_proposal_naming_only_mirrors_is_not_refused() -> None:
    proposal = replace(PROPOSED, allowed_hosts=("PyPI.example.com.",))

    assert check_mirror_hosts(proposal, MIRRORS) is None


@pytest.mark.parametrize("network", ["open", "allow-list"])
def test_a_proposal_may_name_any_host_outside_mirrors_only(network: NetworkMode) -> None:
    proposal = replace(PROPOSED, allowed_hosts=("pypi.org",))
    settings = MIRRORS.model_copy(update={"network": network})

    assert check_mirror_hosts(proposal, settings) is None
