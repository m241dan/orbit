"""What ``orbit overview`` may do with what it was asked: whether its options conflict, how it
bootstraps the docs bundle, and whether the overview can be handed to the orbit running here."""

from orbit.headless.bundle_progress import Bundling
from orbit.headless.overview_progress import Committing

CONVERT_WITHOUT_BUNDLE = (
    "--convert-docs converts the existing docs into a bundle; drop --no-bundle."
)
"""Why ``orbit overview --convert-docs --no-bundle`` is a usage error."""

NO_COMMIT_HANDED = "--no-commit can't be handed to the running orbit; stop it or drop --no-commit."
"""Why ``orbit overview --no-commit`` refused to hand the overview to the orbit running here."""

HANDED_WITHOUT_BUNDLE = (
    "An orbit is running on this project; plan the docs bundle there, or run orbit overview"
    " --no-bundle."
)
"""Why ``orbit overview`` refused to hand the overview of a project without a docs bundle to the
orbit running here."""


def refuse_options(no_bundle: bool, convert_docs: bool) -> str | None:
    """Why ``orbit overview`` given ``no_bundle`` and ``convert_docs`` is a usage error: converting
    the existing docs into a bundle it was told not to bootstrap; none if it isn't."""
    return CONVERT_WITHOUT_BUNDLE if no_bundle and convert_docs else None


def choose_bundling(has_bundle: bool, no_bundle: bool, convert_docs: bool) -> Bundling:
    """How ``orbit overview`` bootstraps the docs bundle: not at all if the project
    ``has_bundle`` or ``no_bundle`` says not to, else converting the existing docs with
    ``convert_docs``, or beside them."""
    if has_bundle or no_bundle:
        return "none"
    return "convert" if convert_docs else "beside"


def refuse_handing(committing: Committing, bundling: Bundling) -> str | None:
    """Why ``orbit overview``, keeping its work as ``committing`` says and bootstrapping the docs
    bundle as ``bundling`` says, can't hand the overview to the orbit running here: the work
    uncommitted, which comes first, or the bundle bootstrapped first; none if it can."""
    if committing == "no_commit":
        return NO_COMMIT_HANDED
    if bundling != "none":
        return HANDED_WITHOUT_BUNDLE
    return None
