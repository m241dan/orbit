from orbit.headless.bundle_progress import Bundling

CONVERT_WITHOUT_BUNDLE = (
    "--convert-docs converts the existing docs into a bundle; drop --no-bundle."
)

HANDED_WITHOUT_BUNDLE = (
    "An orbit is running on this project; plan the docs bundle there, or run orbit overview"
    " --no-bundle."
)


def refuse_options(no_bundle: bool, convert_docs: bool) -> str | None:
    return CONVERT_WITHOUT_BUNDLE if no_bundle and convert_docs else None


def choose_bundling(has_bundle: bool, no_bundle: bool, convert_docs: bool) -> Bundling:
    if has_bundle or no_bundle:
        return "none"
    return "convert" if convert_docs else "beside"


def refuse_handing(bundling: Bundling) -> str | None:
    if bundling != "none":
        return HANDED_WITHOUT_BUNDLE
    return None
