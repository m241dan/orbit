"""The rule of whether a project has a docs bundle, which the backend and ``orbit overview``
share: whether git tracks its index."""

from orbit.protocol import BUNDLE_INDEX, has_bundle


def test_a_project_tracking_the_bundles_index_has_a_bundle() -> None:
    assert has_bundle({"README.md", BUNDLE_INDEX})


def test_a_project_tracking_bundle_files_but_not_its_index_has_none() -> None:
    assert not has_bundle({"README.md", "docs/area/index.md", "docs/log.md"})


def test_a_project_tracking_nothing_has_no_bundle() -> None:
    assert not has_bundle(frozenset())
