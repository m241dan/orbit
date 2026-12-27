from typing import Any

import pytest

from orbit.agent.domain.skipped_settings import (
    SettingPath,
    drop_settings,
    find_held_server,
    hold_servers,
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
