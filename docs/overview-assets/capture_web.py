"""Capture screenshots of orbit's web app for the overview, from its screen-capture suite.

Run from the project's root as ``uv run python docs/overview-assets/capture_web.py``, after
``npm --prefix web ci`` and ``npm --prefix web run e2e:browser``. It runs the suite
(``npm --prefix web run screens``), copies the chosen screens to ``docs/overview-assets/web/``
and writes ``docs/overview-assets/web.html``, a fragment of figures with the screens inlined as
data URIs, so the page that includes it loads nothing from the network. The suite's PNGs are
tracked in git; any it changed are reported as drift and restored.
"""

import base64
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from html import escape
from pathlib import Path

SCREENS = ("01-session-light", "02-session-dark", "12-flow-metro-light", "06-batch-light")
"""The screens the overview shows, in order; the size guard drops them from the end."""

CAPTIONS = {
    "01-session-light": "The session, light theme",
    "02-session-dark": "The session, dark theme",
    "12-flow-metro-light": "The task flow as a metro map",
    "06-batch-light": "A batch of tasks",
}
"""Each screen's caption, also its image's ``alt``."""

SUITE = ["npm", "--prefix", "web", "run", "screens"]
"""The command that runs the screen-capture suite."""

ACTUAL = Path("design/web-redesign/screenshots/actual")
"""Where the suite saves its screens."""

COPIES = Path("docs/overview-assets/web")
"""Where the chosen screens are copied."""

OUTPUT = Path("docs/overview-assets/web.html")
"""Where the fragment goes."""

PAGE = Path("docs/overview.html")
"""The built overview page, whose size the guard starts from."""

TEMPLATE = Path("docs/overview-assets/page.html")
"""The page's template, which may already include the fragment."""

INCLUDE = "<!-- @include web.html -->"
"""The marker that includes the fragment in the template."""

SIZE_LIMIT = 4_500_000
"""The most bytes the built page may hold."""


def render_figure(name: str, png: bytes) -> str:
    """The figure showing the screen ``name`` from its ``png``, inlined as a data URI."""
    caption = escape(CAPTIONS[name])
    data = base64.b64encode(png).decode("ascii")
    return (
        f'<figure class="web-screen">\n'
        f'  <img src="data:image/png;base64,{data}" alt="{caption}">\n'
        f"  <figcaption>{caption}</figcaption>\n"
        f"</figure>\n"
    )


def fit_screens(
    screens: Sequence[str], figure_sizes: Mapping[str, int], base_size: int
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The ``screens`` that keep the page within ``SIZE_LIMIT``, and a note for each dropped.

    The page is ``base_size`` plus the ``figure_sizes`` of the screens kept; screens drop from
    the end while it's over the limit.
    """
    page_size = base_size + sum(figure_sizes[name] for name in screens)
    if page_size <= SIZE_LIMIT or not screens:
        return tuple(screens), ()
    kept, notes = fit_screens(screens[:-1], figure_sizes, base_size)
    return kept, (f"dropped {screens[-1]}: page would be {page_size} bytes", *notes)


def measure_base_page() -> int:
    """The bytes of the current page, less the fragment it already includes."""
    page_size = PAGE.stat().st_size if PAGE.exists() else 0
    included = TEMPLATE.exists() and INCLUDE in TEMPLATE.read_text()
    old_size = OUTPUT.stat().st_size if included and OUTPUT.exists() else 0
    return page_size - old_size


def report_and_restore_drift() -> None:
    """Print each suite screen git reports changed, and restore them."""
    status = subprocess.run(
        ["git", "status", "--porcelain", "--", str(ACTUAL)],
        capture_output=True,
        text=True,
        check=True,
    )
    for line in status.stdout.splitlines():
        print(f"drift: {line[3:]}")
    subprocess.run(["git", "checkout", "--", str(ACTUAL)], check=True)


def write_screens(suite_status: int) -> int:
    """Write the chosen screens and their fragment after a suite run; the exit status.

    Writes nothing when the suite exited with a non-zero ``suite_status`` or missed a screen.
    """
    if suite_status != 0:
        print(f"the screen-capture suite failed with status {suite_status}", file=sys.stderr)
        return suite_status
    missing = [name for name in SCREENS if not (ACTUAL / f"{name}.png").exists()]
    if missing:
        print(f"the suite produced no {', '.join(missing)}", file=sys.stderr)
        return 1
    figures = {name: render_figure(name, (ACTUAL / f"{name}.png").read_bytes()) for name in SCREENS}
    figure_sizes = {name: len(figure.encode()) for name, figure in figures.items()}
    kept, notes = fit_screens(SCREENS, figure_sizes, measure_base_page())
    for note in notes:
        print(note)
    COPIES.mkdir(parents=True, exist_ok=True)
    for name in kept:
        shutil.copyfile(ACTUAL / f"{name}.png", COPIES / f"{name}.png")
    OUTPUT.write_text("".join(figures[name] for name in kept), encoding="utf-8")
    return 0


def main() -> int:
    """Run the suite, write its chosen screens and fragment, and restore drift; the exit status.

    The suite rewrites its tracked screens as it goes, so drift is restored however it
    ends, an interrupted run included.
    """
    try:
        return write_screens(subprocess.run(SUITE, check=False).returncode)
    finally:
        report_and_restore_drift()


if __name__ == "__main__":
    sys.exit(main())
