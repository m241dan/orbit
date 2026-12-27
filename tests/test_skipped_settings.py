from typing import Any

import pytest

from orbit.agent.domain.skipped_settings import (
    Kept,
    SettingPath,
    drop_settings,
    drop_unknown_roles,
    find_held_server,
    find_unknown_names,
    hold_servers,
    join_skipped,
    skip_unknown_tables,
    word_dropped_names,
    word_held_calls,
    word_skipped,
)

GRANT_TOLS: SettingPath = ("roles", "coder", "tools", "mcp", 1, "tols")


def test_dropping_settings_builds_a_new_value_and_leaves_the_data_as_it_was() -> None:
    data = {"a": 1, "b": {"c": 2, "d": 3}, "e": [{"f": 4}, {"f": 5, "g": 6}]}
    kept = drop_settings(data, (("a",), ("b", "c"), ("e", 1, "g")))
    assert kept == {"b": {"d": 3}, "e": [{"f": 4}, {"f": 5}]}
    assert data == {"a": 1, "b": {"c": 2, "d": 3}, "e": [{"f": 4}, {"f": 5, "g": 6}]}


def test_a_path_below_a_plain_value_leaves_that_value() -> None:
    assert drop_settings({"a": 1}, (("a", "b"),)) == {"a": 1}


def test_the_warning_names_what_was_skipped() -> None:
    assert word_skipped("roles.coder.tools.mcp.1.tols") == (
        ".orbit/config.toml: Orbit doesn't know roles.coder.tools.mcp.1.tols, so it's skipped."
        " Check the spelling, or update Orbit if a newer version added it."
    )


GITHUB_AND_SEMGREP = {"mcp": {"github": {"command": ["gh"]}, "semgrep": {"command": ["sg"]}}}


def granting(entry: object) -> dict[str, object]:
    return {**GITHUB_AND_SEMGREP, "roles": {"coder": {"tools": {"mcp": ["semgrep", entry]}}}}


@pytest.mark.parametrize(
    ("data", "path", "server"),
    [
        (GITHUB_AND_SEMGREP, ("mcp", "github", "aprove"), "github"),
        (granting({"server": "github", "tols": ["x"]}), GRANT_TOLS, "github"),
        (granting({"server": "nope", "tols": ["x"]}), GRANT_TOLS, None),
        (granting({"tols": ["x"]}), GRANT_TOLS, None),
        (granting({"server": 1, "tols": ["x"]}), GRANT_TOLS, None),
        ({"roles": {"coder": {"tools": {"mcp": [{"server": "github"}]}}}}, GRANT_TOLS, None),
        (GITHUB_AND_SEMGREP, ("roles", "coder", "tools", "tols"), None),
        (GITHUB_AND_SEMGREP, ("colour",), None),
        ({"mcp": {"github": "gh"}}, ("mcp", "github", "aprove"), None),
        ({"mcp": "github"}, ("mcp", "github", "aprove"), None),
    ],
)
def test_a_skipped_key_holds_the_declared_server_its_table_or_grant_names(
    data: dict[str, Any], path: SettingPath, server: str | None
) -> None:
    assert find_held_server(data, path) == server


def test_holding_servers_sets_their_approve_and_leaves_the_others_and_the_data() -> None:
    data = {**GITHUB_AND_SEMGREP, "fix_attempts": 2}
    paths = (("mcp", "github", "aprove"), ("colour",))
    held = hold_servers(data, paths)
    assert held == {
        "mcp": {"github": {"command": ["gh"], "approve": True}, "semgrep": {"command": ["sg"]}},
        "fix_attempts": 2,
    }
    assert data == {**GITHUB_AND_SEMGREP, "fix_attempts": 2}


def test_holding_no_servers_leaves_the_data_as_it_is() -> None:
    assert hold_servers({"colour": 1}, (("colour",),)) == {"colour": 1}


def test_the_held_calls_sentence_names_the_server() -> None:
    assert word_held_calls("github") == (
        "Every call to github waits for your approval until this is fixed."
    )


def dropped(name: str, key: str) -> str:
    return word_skipped(f'"{name}" in {key}')


def test_skipping_tables_drops_unknown_roles_without_instructions_and_triggers_without_on() -> None:
    data = {
        "roles": {"coder": {}, "mine": {"instructions": "Go."}, "new": {"model": "opus"}},
        "triggers": {"shipped": {}, "mine": {"on": "manual"}, "new": {"role": "coder"}},
    }
    kept = skip_unknown_tables(data, {"coder"}, {"shipped"})
    assert kept == Kept(
        {
            "roles": {"coder": {}, "mine": {"instructions": "Go."}},
            "triggers": {"shipped": {}, "mine": {"on": "manual"}},
        },
        (word_skipped("roles.new"), word_skipped("triggers.new")),
    )


@pytest.mark.parametrize(
    "data",
    [
        {"roles": "coder", "triggers": 5},
        {"roles": {"new": "x"}, "triggers": {"new": ["x"]}},
        {},
    ],
)
def test_skipping_tables_leaves_what_isnt_a_table_for_validation(data: dict[str, Any]) -> None:
    assert skip_unknown_tables(data, (), ()) == Kept(data)
    assert drop_unknown_roles(data, ()) == Kept(data)


@pytest.mark.parametrize(
    "role",
    [{"consults": "nobody"}, {"model": "opus"}, "coder"],
)
def test_dropping_roles_leaves_consults_that_arent_a_list(role: object) -> None:
    data = {"roles": {"x": role}}
    assert drop_unknown_roles(data, ()) == Kept(data)


def test_dropping_roles_keeps_values_that_arent_names_for_validation() -> None:
    data = {"roles": {"x": {"consults": ["nobody", 1, "coder"]}}}
    kept = drop_unknown_roles(data, {"coder"})
    assert kept == Kept(
        {"roles": {"x": {"consults": [1, "coder"]}}}, (dropped("nobody", "roles.x.consults"),)
    )


def test_dropping_roles_counts_the_projects_own_roles_as_known() -> None:
    data = {"roles": {"x": {"consults": ["y"]}, "y": {}}}
    assert drop_unknown_roles(data, ()) == Kept(data)


def test_dropping_roles_warns_once_per_name() -> None:
    data = {"triggers": {"t": {"role": ["nobody", "coder", "nobody"]}}}
    kept = drop_unknown_roles(data, {"coder"})
    assert kept == Kept(
        {"triggers": {"t": {"role": ["coder"]}}}, (dropped("nobody", "triggers.t.role"),)
    )


def test_a_trigger_emptied_in_role_and_when_role_warns_for_both() -> None:
    data = {"triggers": {"t": {"role": "a", "when": {"role": ["b"]}}, "u": {"on": "manual"}}}
    kept = drop_unknown_roles(data, ())
    assert kept == Kept(
        {"triggers": {"u": {"on": "manual"}}},
        (dropped("a", "triggers.t.role"), dropped("b", "triggers.t.when.role")),
    )


def test_an_empty_role_list_as_written_is_left_for_validation() -> None:
    data = {"triggers": {"t": {"role": [], "when": {"status": "done"}}}}
    assert drop_unknown_roles(data, ()) == Kept(data)


def test_dropping_roles_leaves_the_data_as_it_was() -> None:
    data = {"roles": {"x": {"consults": ["nobody"]}}, "triggers": {"t": {"role": ["a", "b"]}}}
    drop_unknown_roles(data, {"a"})
    assert data == {
        "roles": {"x": {"consults": ["nobody"]}},
        "triggers": {"t": {"role": ["a", "b"]}},
    }


def test_unknown_names_are_found_once_each_in_first_seen_order() -> None:
    assert find_unknown_names(["b", "known", "a", "b"], {"known"}) == ("b", "a")


def test_finding_unknown_names_ignores_entries_that_arent_strings() -> None:
    assert find_unknown_names([1, None, "a"], set()) == ("a",)


def test_dropped_names_are_worded_one_warning_each_in_order_given() -> None:
    unknown = find_unknown_names(["b", "a", "b"], set())
    assert word_dropped_names(unknown, "roles.coder.consults") == (
        word_skipped('"b" in roles.coder.consults'),
        word_skipped('"a" in roles.coder.consults'),
    )


def test_joined_skipped_warnings_keep_each_kept_values_order() -> None:
    kept = (Kept(1, ("one", "two")), Kept(2), Kept(3, ("three",)))
    assert join_skipped(kept) == ("one", "two", "three")
