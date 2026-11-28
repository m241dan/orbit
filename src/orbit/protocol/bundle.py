"""Where a project's docs bundle and its overview live, which the backend and ``orbit overview``
both use, and the rule of whether a project has a bundle."""

from collections.abc import Collection

BUNDLE_ROOT = "docs"
"""The directory of the docs bundle, from the repository's root."""

BUNDLE_FILES = f"{BUNDLE_ROOT}/**/*.md"
"""The glob of the docs bundle's files, from the repository's root."""

BUNDLE_INDEX = f"{BUNDLE_ROOT}/index.md"
"""The root of a project's docs bundle, whose presence says the project has one."""

OVERVIEW_PAGE = f"{BUNDLE_ROOT}/overview.html"
"""Where the overview writer writes the project's overview, from the repository's root."""


def has_bundle(tracked: Collection[str]) -> bool:
    """Whether a project whose git tracks the files ``tracked``, from its root, has a docs
    bundle: whether :data:`BUNDLE_INDEX` is among them."""
    return BUNDLE_INDEX in tracked
