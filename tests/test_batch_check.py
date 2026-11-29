"""The rules about a batch that need facts about the paths it names."""

from orbit.agent.domain.batch_file import PathFacts, check_batch, list_named_paths
from orbit.protocol.batches import BatchProblem, BatchSpec, StageSpec

ROOT = "a" * 40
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
