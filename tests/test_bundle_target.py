"""Where ``orbit certs client`` writes a client's bundle, from ``--bundle``, ``--url`` and
``--force``, or which refusal says why it can't."""

import pytest

from orbit.agent.domain.bundle_target import (
    BundleChoice,
    BundleExists,
    BundleTarget,
    NoBundle,
    UrlNotWss,
    UrlWithoutBundle,
    choose_bundle_target,
)

URL = "wss://orbit.example.com:9000"


@pytest.mark.parametrize(
    ("bundle", "url", "bundle_exists", "force", "choice"),
    [
        (None, None, False, False, NoBundle()),
        (None, None, False, True, NoBundle()),
        (None, URL, False, False, UrlWithoutBundle()),
        (None, "ws://box:9000", False, True, UrlWithoutBundle()),
        ("laptop.tar", None, False, False, BundleTarget("laptop.tar", None)),
        ("laptop.tar", URL, False, False, BundleTarget("laptop.tar", URL)),
        ("laptop.tar", None, True, False, BundleExists("laptop.tar")),
        ("laptop.tar", "ws://box:9000", True, False, BundleExists("laptop.tar")),
        ("laptop.tar", URL, True, True, BundleTarget("laptop.tar", URL)),
        ("laptop.tar", "ws://box:9000", False, False, UrlNotWss("ws://box:9000")),
        ("laptop.tar", "https://box", True, True, UrlNotWss("https://box")),
    ],
)
def test_the_bundle_target_is_chosen_or_refused_by_the_options_given(
    bundle: str | None,
    url: str | None,
    bundle_exists: bool,
    force: bool,
    choice: BundleChoice[str],
) -> None:
    assert choose_bundle_target(bundle, url, bundle_exists, force) == choice
