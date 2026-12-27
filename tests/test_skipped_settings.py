from orbit.agent.domain.skipped_settings import drop_settings, word_skipped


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
