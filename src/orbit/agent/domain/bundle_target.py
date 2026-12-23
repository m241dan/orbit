from dataclasses import dataclass

from orbit.agent.domain.client_bundle import is_bundle_url


@dataclass(frozen=True)
class NoBundle:
    pass


@dataclass(frozen=True)
class BundleTarget[P]:
    """A ``url`` of ``None`` connects the bundle's remote to the server by its certificate's
    first name, on the port in ``[server]``."""

    path: P
    url: str | None


@dataclass(frozen=True)
class UrlWithoutBundle:
    pass


@dataclass(frozen=True)
class UrlNotWss:
    url: str


@dataclass(frozen=True)
class BundleExists[P]:
    path: P


type BundleRefusal[P] = UrlWithoutBundle | UrlNotWss | BundleExists[P]

type BundleChoice[P] = NoBundle | BundleTarget[P] | BundleRefusal[P]


def choose_bundle_target[P](
    bundle: P | None, url: str | None, bundle_exists: bool, force: bool
) -> BundleChoice[P]:
    if bundle is None:
        return NoBundle() if url is None else UrlWithoutBundle()
    refusal = _refuse_bundle(bundle, url, bundle_exists, force)
    return BundleTarget(bundle, url) if refusal is None else refusal


def _refuse_bundle[P](
    bundle: P, url: str | None, bundle_exists: bool, force: bool
) -> BundleExists[P] | UrlNotWss | None:
    if bundle_exists and not force:
        return BundleExists(bundle)
    if url is not None and not is_bundle_url(url):
        return UrlNotWss(url)
    return None
