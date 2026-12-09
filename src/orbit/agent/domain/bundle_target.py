"""Where ``orbit certs client`` writes a client's bundle, from its ``--bundle``, ``--url`` and
``--force``, or why it refuses to."""

from dataclasses import dataclass

from orbit.agent.domain.client_bundle import is_bundle_url


@dataclass(frozen=True)
class NoBundle:
    """No bundle is to be written."""


@dataclass(frozen=True)
class BundleTarget[P]:
    """The bundle goes to ``path``, its remote connecting to ``url``, or, when that's
    ``None``, to the server by the first name of its certificate on the port in ``[server]``."""

    path: P
    url: str | None


@dataclass(frozen=True)
class UrlWithoutBundle:
    """``--url`` was given without ``--bundle``, whose remote it sets."""


@dataclass(frozen=True)
class UrlNotWss:
    """``--url`` gave ``url``, which isn't a ``wss://`` one."""

    url: str


@dataclass(frozen=True)
class BundleExists[P]:
    """The bundle's ``path`` exists, and ``--force`` wasn't given to replace it."""

    path: P


type BundleRefusal[P] = UrlWithoutBundle | UrlNotWss | BundleExists[P]
"""Why no bundle can be written as asked."""

type BundleChoice[P] = NoBundle | BundleTarget[P] | BundleRefusal[P]
"""Whether and where a bundle is written, or why it can't be."""


def choose_bundle_target[P](
    bundle: P | None, url: str | None, bundle_exists: bool, force: bool
) -> BundleChoice[P]:
    """Where the bundle goes: to ``bundle``, connecting to ``url``, if it's given, a
    ``wss://`` one if any, and, when ``bundle_exists``, ``force`` replaces it; no bundle when
    neither ``bundle`` nor ``url`` is given; else the refusal that says why not."""
    if bundle is None:
        return NoBundle() if url is None else UrlWithoutBundle()
    refusal = _refuse_bundle(bundle, url, bundle_exists, force)
    return BundleTarget(bundle, url) if refusal is None else refusal


def _refuse_bundle[P](
    bundle: P, url: str | None, bundle_exists: bool, force: bool
) -> BundleExists[P] | UrlNotWss | None:
    """Why the bundle can't go to ``bundle``, connecting to ``url``: it exists, and ``force``
    doesn't replace it, or ``url`` isn't a ``wss://`` one; nothing if it can."""
    if bundle_exists and not force:
        return BundleExists(bundle)
    if url is not None and not is_bundle_url(url):
        return UrlNotWss(url)
    return None
