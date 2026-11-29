"""The rules about a batch that need facts about the paths it names."""

import pytest

from orbit.agent.domain.batch_file import PathFacts, check_batch, drop_repeats, list_named_paths
from orbit.protocol.batches import BatchProblem, BatchSpec, StageSpec

ROOT = "a" * 40
OTHER_ROOT = "b" * 40
HUB_ROOT = "c" * 40
STAGE = StageSpec(title="Analyse", goal="Survey it.", done="Surveyed.")


def _spec(*repos: str, hub: str | None = None) -> BatchSpec:
    return BatchSpec(name="sweep", repos=repos, hub=hub, stages=(STAGE,))


def _repository(resolved: str, fingerprint: str | None = None) -> PathFacts:
    return PathFacts(kind="repository", resolved=resolved, fingerprint=fingerprint)


def _summary(problems: tuple[BatchProblem, ...]) -> list[tuple[str, str | None]]:
    return [(problem.severity, problem.concerns) for problem in problems]


def test_the_same_path_twice_warns_once_about_the_second() -> None:
    facts = {"/a": _repository("/a"), "/b/../a": _repository("/a"), "/c": _repository("/c")}

    problems = check_batch(_spec("/a", "/b/../a", "/c"), facts)

    assert _summary(problems) == [("warning", "/b/../a")]
    assert problems[0].message == "/b/../a is the same repository as /a; it's ignored."


def test_two_paths_with_the_same_fingerprint_warn_once_about_the_second() -> None:
    fingerprint = f"{ROOT} https://example.com/a.git"
    facts = {
        "/a": _repository("/a", fingerprint),
        "/copy": _repository("/copy", f"{ROOT} git@example.com:a"),
    }

    assert _summary(check_batch(_spec("/a", "/copy"), facts)) == [("warning", "/copy")]


def test_repositories_without_fingerprints_differ_by_path() -> None:
    facts = {"/a": _repository("/a"), "/b": _repository("/b", f"{ROOT} ")}

    assert check_batch(_spec("/a", "/b"), facts) == ()


def test_a_missing_path_and_a_plain_directory_are_warnings() -> None:
    facts = {
        "/gone": PathFacts(kind="missing", resolved="/gone"),
        "/plain": PathFacts(kind="not_repository", resolved="/plain"),
    }

    problems = check_batch(_spec("/gone", "/plain"), facts)

    assert [problem.message for problem in problems] == [
        "/gone doesn't exist; it will fail and the others run.",
        "/plain isn't a git repository; it will fail and the others run.",
    ]
    assert {problem.severity for problem in problems} == {"warning"}


def test_a_hub_that_is_not_a_repository_is_an_error() -> None:
    facts = {"/a": _repository("/a"), "/hub": PathFacts(kind="not_repository", resolved="/hub")}

    problems = check_batch(_spec("/a", hub="/hub"), facts)

    assert _summary(problems) == [("error", "/hub")]
    assert problems[0].message == "The hub /hub isn't a git repository."


def test_a_hub_resolving_to_a_listed_repository_is_an_error() -> None:
    facts = {"/a": _repository("/a"), "/link": _repository("/a")}

    assert _summary(check_batch(_spec("/a", hub="/link"), facts)) == [("error", "/a")]


def test_url_entries_need_no_facts() -> None:
    facts = {"/hub": _repository("/hub")}

    assert check_batch(_spec("https://example.com/a.git", hub="/hub"), facts) == ()


def test_named_paths_are_the_entries_that_are_not_urls_then_the_hub() -> None:
    spec = _spec("/a", "https://example.com/b.git", hub="/hub")

    assert list_named_paths(spec) == ("/a", "/hub")


def test_an_entry_with_a_scheme_after_a_slash_is_a_path() -> None:
    spec = _spec("dir/x://y", "ftp://x")
    facts = {"dir/x://y": PathFacts(kind="missing", resolved="dir/x://y")}

    assert (list_named_paths(spec), _summary(check_batch(spec, facts))) == (
        ("dir/x://y",),
        [("warning", "dir/x://y")],
    )


@pytest.mark.parametrize(
    ("fingerprint_a", "fingerprint_b"),
    [
        (f"{ROOT} https://example.com/a.git", f"{OTHER_ROOT} https://example.com/b.git"),
        (f"{ROOT} https://example.com/a.git", f"{OTHER_ROOT} https://example.com/a.git"),
        (f"{ROOT} ", f"{OTHER_ROOT} "),
    ],
)
def test_repositories_with_different_paths_and_root_commits_are_not_repeats(
    fingerprint_a: str, fingerprint_b: str
) -> None:
    facts = {"/a": _repository("/a", fingerprint_a), "/b": _repository("/b", fingerprint_b)}

    assert check_batch(_spec("/a", "/b"), facts) == ()


def _distinct_facts() -> dict[str, PathFacts]:
    return {
        "/a": _repository("/a", f"{ROOT} https://example.com/a.git"),
        "/b": _repository("/b", f"{OTHER_ROOT} https://example.com/b.git"),
        "/hub": _repository("/hub", f"{HUB_ROOT} https://example.com/hub.git"),
    }


def test_a_hub_apart_from_the_listed_repositories_is_sound() -> None:
    assert check_batch(_spec("/a", "/b", hub="/hub"), _distinct_facts()) == ()


def test_only_the_entry_resolving_to_the_hub_is_flagged() -> None:
    facts = {**_distinct_facts(), "/hub/.": _repository("/hub", f"{HUB_ROOT} ")}

    problems = check_batch(_spec("/a", "/b", "/hub/.", hub="/hub"), facts)

    assert _summary(problems) == [("error", "/hub/.")]
    assert problems[0].message == "The hub /hub is in the repository list."


def test_dropping_repeats_keeps_the_first_of_each_repository_and_url() -> None:
    url = "https://example.com/b.git"
    facts = {
        "/a": _repository("/a"),
        "/link": _repository("/a"),
        "/copy": _repository("/copy", f"{ROOT} "),
        "/same": _repository("/same", f"{ROOT} "),
    }
    spec = _spec("/a", url, "/a", "/link", url, "/copy", "/same")

    assert drop_repeats(spec, facts).repos == ("/a", url, "/copy")


def test_dropping_repeats_drops_a_missing_path_listed_twice_but_keeps_distinct_ones() -> None:
    facts = {
        "/gone": PathFacts(kind="missing", resolved="/x"),
        "/also": PathFacts(kind="missing", resolved="/x"),
    }

    assert drop_repeats(_spec("/gone", "/also", "/gone"), facts).repos == ("/gone", "/also")
