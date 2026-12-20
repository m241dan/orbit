"""What ``orbit overview`` may do with what it was asked: which options conflict, how it
bootstraps the docs bundle, and which hand-offs to the orbit running here it refuses."""

import pytest

from orbit.headless.bundle_progress import Bundling
from orbit.headless.overview_policy import (
    CONVERT_WITHOUT_BUNDLE,
    HANDED_WITHOUT_BUNDLE,
    choose_bundling,
    refuse_handing,
    refuse_options,
)


@pytest.mark.parametrize(
    ("no_bundle", "convert_docs", "refusal"),
    [
        (False, False, None),
        (False, True, None),
        (True, False, None),
        (True, True, CONVERT_WITHOUT_BUNDLE),
    ],
)
def test_options_conflict_only_when_converting_docs_without_a_bundle(
    no_bundle: bool, convert_docs: bool, refusal: str | None
) -> None:
    assert refuse_options(no_bundle, convert_docs) == refusal


@pytest.mark.parametrize(
    ("has_bundle", "no_bundle", "convert_docs", "bundling"),
    [
        (False, False, False, "beside"),
        (False, False, True, "convert"),
        (False, True, False, "none"),
        (False, True, True, "none"),
        (True, False, False, "none"),
        (True, False, True, "none"),
        (True, True, False, "none"),
        (True, True, True, "none"),
    ],
)
def test_the_bundle_is_bootstrapped_only_when_missing_and_wanted(
    has_bundle: bool, no_bundle: bool, convert_docs: bool, bundling: Bundling
) -> None:
    assert choose_bundling(has_bundle, no_bundle, convert_docs) == bundling


@pytest.mark.parametrize(
    ("bundling", "refusal"),
    [("none", None), ("beside", HANDED_WITHOUT_BUNDLE), ("convert", HANDED_WITHOUT_BUNDLE)],
)
def test_handing_off_is_refused_for_a_missing_bundle(
    bundling: Bundling, refusal: str | None
) -> None:
    assert refuse_handing(bundling) == refusal
