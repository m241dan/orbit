"""Parsing a batch file and its repository list, and the rules about the batch alone."""

import pytest

from orbit.protocol.batches import (
    BatchFileError,
    BatchProblem,
    BatchSpec,
    EntryKind,
    StageSpec,
    anchor_path,
    anchor_spec_paths,
    classify_entry,
    find_spec_problems,
    name_batch_session,
    parse_batch_file,
    parse_repos_path,
    refuse_unreadable,
    word_problems,
)

EXAMPLE = """\
name = "bug-sweep"
repos = "repos.txt"
hub = "/home/me/code/findings"

[[stages]]
title = "Analyse"
goal = "Survey the repository: its languages, build, tests, and risky areas."
done = "A docs bundle describes the code and how it's checked."
handoff = "Add {repo} to the shared bundle from this summary: {summary}"
"""
REPOS = "/code/one\n\n# a comment\n/code/two\n"
STAGE = StageSpec(title="Analyse", goal="Survey it.", done="Surveyed.")


def _messages(result: object) -> list[str]:
    assert isinstance(result, BatchFileError)
    assert result.kind == "invalid"
    return [problem.message for problem in result.problems]


def _spec(**fields: object) -> BatchSpec:
    return BatchSpec.model_validate({"name": "sweep", "repos": ["/code/one"], **fields})


def test_parse_reads_the_example_skipping_blank_lines_and_comments() -> None:
    spec = parse_batch_file(EXAMPLE, REPOS)

    assert isinstance(spec, BatchSpec)
    assert spec.repos == ("/code/one", "/code/two")
    assert spec.parallel == 4
    assert spec.hub == "/home/me/code/findings"
    assert spec.stages[0].handoff is not None


def test_parse_refuses_a_stage_without_done_naming_it() -> None:
    text = EXAMPLE.replace('done = "A docs bundle describes the code and how it\'s checked."\n', "")

    assert _messages(parse_batch_file(text, REPOS)) == [
        "Stage Analyse has no done; say when its goal is met."
    ]


def test_parse_refuses_a_handoff_without_a_hub() -> None:
    text = EXAMPLE.replace('hub = "/home/me/code/findings"\n', "")

    assert _messages(parse_batch_file(text, REPOS)) == [
        "Stage Analyse has a handoff, but the batch has no hub to hand it to."
    ]


def test_parse_refuses_a_batch_without_stages() -> None:
    text = EXAMPLE.split("[[stages]]")[0]

    assert _messages(parse_batch_file(text, REPOS)) == [
        "The batch has no stages; add at least one [[stages]] table."
    ]


def test_parse_refuses_an_empty_repository_list() -> None:
    assert _messages(parse_batch_file(EXAMPLE, "# only a comment\n\n")) == [
        "The repository list is empty; add a path or URL per line."
    ]


def test_parse_refuses_the_hub_in_the_repository_list() -> None:
    result = parse_batch_file(EXAMPLE, "/code/one\n/home/me/code/findings/\n")

    assert _messages(result) == ["The hub /home/me/code/findings/ is in the repository list."]


def test_parse_leaves_relative_hub_and_entries_to_the_path_check() -> None:
    text = EXAMPLE.replace('"/home/me/code/findings"', '"findings"')

    assert isinstance(parse_batch_file(text, "findings\n"), BatchSpec)


def test_parse_refuses_an_unknown_handoff_placeholder_naming_it() -> None:
    text = EXAMPLE.replace("{summary}", "{summary} on {branch}")

    assert _messages(parse_batch_file(text, REPOS)) == [
        "Stage Analyse's handoff uses {branch}; it may use {repo}, {path} and {summary}."
    ]


def test_parse_refuses_a_handoff_brace_that_does_not_pair() -> None:
    text = EXAMPLE.replace("{summary}", "{summary")

    assert _messages(parse_batch_file(text, REPOS)) == [
        "Stage Analyse's handoff has a brace that doesn't pair; write {{ or }} for a brace itself."
    ]


def test_parse_accepts_doubled_braces_and_every_placeholder_in_a_handoff() -> None:
    text = EXAMPLE.replace("{summary}", "{summary} {path} {{literal}}")

    assert isinstance(parse_batch_file(text, REPOS), BatchSpec)


def test_parse_says_a_batch_file_that_is_not_toml_is_not_toml() -> None:
    result = parse_batch_file("name = ", REPOS)

    assert isinstance(result, BatchFileError)
    assert result.kind == "not_toml"
    assert result.problems[0].message.startswith("The batch file isn't TOML: ")


def test_parse_refuses_invalid_fields_saying_where() -> None:
    text = EXAMPLE.replace('repos = "repos.txt"', 'repos = "repos.txt"\nparallel = 0\ncolour = 1')

    assert _messages(parse_batch_file(text, REPOS)) == [
        "parallel: Input should be greater than or equal to 1",
        "colour: Extra inputs are not permitted",
    ]


def test_parse_refuses_a_non_table_document_without_a_location() -> None:
    result = parse_batch_file("", REPOS)

    assert "name: Field required" in _messages(result)


def test_read_repos_path_gives_the_named_list() -> None:
    assert parse_repos_path(EXAMPLE) == "repos.txt"


def test_read_repos_path_refuses_a_file_without_repos() -> None:
    assert _messages(parse_repos_path('name = "x"')) == [
        "repos must name the repository list file, such as repos.txt."
    ]


def test_read_repos_path_says_a_file_that_is_not_toml_is_not_toml() -> None:
    result = parse_repos_path("[")

    assert isinstance(result, BatchFileError)
    assert result.kind == "not_toml"


def test_spec_problems_refuses_a_url_orbit_cannot_clone() -> None:
    spec = _spec(repos=["http://example.com/a.git", "https://example.com/b.git"], stages=[STAGE])

    assert [problem.concerns for problem in find_spec_problems(spec)] == [
        "http://example.com/a.git"
    ]


def test_spec_problems_names_the_stage_each_concerns() -> None:
    spec = _spec(stages=[STAGE.model_copy(update={"done": " ", "handoff": "{x}"})])

    assert [(problem.severity, problem.concerns) for problem in find_spec_problems(spec)] == [
        ("error", "Analyse"),
        ("error", "Analyse"),
        ("error", "Analyse"),
    ]


def test_spec_problems_finds_nothing_wrong_with_a_sound_spec() -> None:
    assert find_spec_problems(_spec(stages=[STAGE])) == ()


@pytest.mark.parametrize(
    ("entry", "kind"),
    [
        ("https://example.com/a.git", "clone_url"),
        ("git@example.com:team/a.git", "clone_url"),
        ("ftp://x", "other_scheme"),
        ("../a", "path"),
        ("dir/x://y", "path"),
    ],
)
def test_classify_entry_tells_clone_urls_other_schemes_and_paths(
    entry: str, kind: EntryKind
) -> None:
    assert classify_entry(entry) == kind


def test_the_batch_session_is_named_for_the_batch() -> None:
    assert name_batch_session("bug-sweep") == "batch: bug-sweep"


def _expand_user(path: str) -> str:
    """``path`` with a leading ``~`` as the home ``/home/me``."""
    return "/home/me" + path[1:] if path.startswith("~") else path


@pytest.mark.parametrize(
    ("entry", "anchored"),
    [
        ("one", "/lists/one"),
        ("sub/../two", "/lists/sub/../two"),
        ("./dir//five/", "/lists/dir/five"),
        ("/abs/three", "/abs/three"),
        ("~/four", "/home/me/four"),
        ("https://example.com/a.git", "https://example.com/a.git"),
        ("ftp://example.com/b", "ftp://example.com/b"),
    ],
)
def test_anchor_spec_paths_anchors_path_entries_at_the_list_and_leaves_urls(
    entry: str, anchored: str
) -> None:
    spec = anchor_spec_paths(
        BatchSpec(name="sweep", repos=(entry,)), "/batch", "/lists", _expand_user
    )

    assert spec.repos == (anchored,)


@pytest.mark.parametrize(
    ("hub", "anchored"),
    [("hub", "/batch/hub"), ("/abs/hub", "/abs/hub"), ("~/hub", "/home/me/hub"), (None, None)],
)
def test_anchor_spec_paths_anchors_a_relative_hub_at_the_batch_file(
    hub: str | None, anchored: str | None
) -> None:
    spec = anchor_spec_paths(BatchSpec(name="sweep", hub=hub), "/batch", "/lists", _expand_user)

    assert spec.hub == anchored


def test_anchor_path_leaves_an_absolute_path_and_anchors_a_relative_one() -> None:
    paths = [anchor_path(path, "/batch", _expand_user) for path in ("repos.txt", "/r.txt")]

    assert paths == ["/batch/repos.txt", "/r.txt"]


def test_refuse_unreadable_names_what_could_not_be_read_where_and_why() -> None:
    error = refuse_unreadable("repository list", "/b/repos.txt", "gone")

    assert error == BatchFileError(
        kind="invalid",
        problems=(
            BatchProblem(
                severity="error", message="Can't read the repository list /b/repos.txt: gone"
            ),
        ),
    )


@pytest.mark.parametrize(
    ("problems", "worded"),
    [
        ((), ""),
        ((BatchProblem(severity="warning", message="B"),), "warning: B"),
        (
            (
                BatchProblem(severity="error", message="A"),
                BatchProblem(severity="warning", message="B"),
            ),
            "error: A\nwarning: B",
        ),
    ],
)
def test_word_problems_says_each_problem_on_its_own_line_severity_first(
    problems: tuple[BatchProblem, ...], worded: str
) -> None:
    assert word_problems(problems) == worded
