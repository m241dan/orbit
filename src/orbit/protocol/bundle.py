from collections.abc import Collection

BUNDLE_ROOT = "docs"

BUNDLE_FILES = f"{BUNDLE_ROOT}/**/*.md"

BUNDLE_INDEX = f"{BUNDLE_ROOT}/index.md"

OVERVIEW_PAGE = f"{BUNDLE_ROOT}/overview.html"


def has_bundle(tracked: Collection[str]) -> bool:
    return BUNDLE_INDEX in tracked
