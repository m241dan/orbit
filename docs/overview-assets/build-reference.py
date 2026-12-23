"""Build the code reference of the overview from pdoc's reading of orbit's modules.

Run from the project's root as ``uv run python docs/overview-assets/build-reference.py``. It walks
every module under ``src/orbit`` with pdoc (a dev dependency), keeps each public class,
function and constant with its signature and the first line of its own docstring, if it has
one, and writes ``docs/overview-assets/reference.html``: one collapsible fragment, grouped by
package, with which the page's search box filters by each entry's text.
"""

import dataclasses
import html
import inspect
import pkgutil
import warnings
from collections.abc import Iterable, Iterator
from itertools import groupby
from pathlib import Path

import pdoc.doc

import orbit

OUTPUT = Path("docs/overview-assets/reference.html")
"""Where the fragment goes."""

SKIPPED = frozenset({"orbit.__main__"})
"""Modules not documented: the entry-point shim, which runs the app on import."""

MAX_SIGNATURE = 220
"""The most characters of a signature shown; longer ones are cut with an ellipsis."""

MAX_SUMMARY = 240
"""The most characters of a docstring's summary shown."""


def list_module_names() -> list[str]:
    """The names of every orbit module to document, sorted."""
    walked = pkgutil.walk_packages(orbit.__path__, prefix="orbit.")
    return sorted({"orbit", *(info.name for info in walked)} - SKIPPED)


def summarize(docstring: str) -> str:
    """The first paragraph of ``docstring``, on one line."""
    paragraph = unescape_rich(docstring).strip().split("\n\n", 1)[0]
    return shorten(" ".join(paragraph.split()), MAX_SUMMARY)


def unescape_rich(docstring: str) -> str:
    """``docstring`` with rich's ``\\[`` escape, which typer's help strips from a command's
    docstring, turned back into ``[``."""
    return docstring.replace("\\[", "[")


def shorten(text: str, limit: int = MAX_SIGNATURE) -> str:
    """``text`` cut to ``limit`` characters, with an ellipsis when cut."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def is_shown(member: pdoc.doc.Doc, owner: str) -> bool:
    """Whether ``member`` of the module or class ``owner`` is shown: public and defined there."""
    public = not member.name.startswith("_")
    own = member.taken_from[0] == owner
    return public and own


def own_docstring(member: pdoc.doc.Doc) -> str:
    """The docstring ``member`` itself carries: none for a function or class that inherits one
    from a base, or for a dataclass whose ``__doc__`` Python made from its signature."""
    if not isinstance(member, pdoc.doc.Function | pdoc.doc.Class):
        return member.docstring
    docstring = inspect.cleandoc(getattr(member.obj, "__doc__", None) or "")
    return "" if is_generated_docstring(member.obj, docstring) else docstring


def is_generated_docstring(obj: object, docstring: str) -> bool:
    """Whether ``docstring`` is the one Python gives a dataclass ``obj`` written without one:
    its name and signature."""
    name = getattr(obj, "__name__", "")
    generated = docstring == name or (docstring.startswith(f"{name}(") and docstring.endswith(")"))
    return dataclasses.is_dataclass(obj) and generated


def render_entry(member: pdoc.doc.Doc) -> str:
    """One ``<li>`` for ``member``: its kind, name, signature and summary, if it has a docstring,
    with a class's own public methods and fields nested inside."""
    kind, signature = describe(member)
    summary = html.escape(summarize(own_docstring(member)))
    inner = render_class_members(member) if isinstance(member, pdoc.doc.Class) else ""
    return (
        f'<li class="ref-{kind}"><span class="ref-kind">{kind}</span> '
        f"<code><b>{html.escape(member.name)}</b>{html.escape(signature)}</code>"
        f"{f'<p>{summary}</p>' if summary else ''}{inner}</li>"
    )


def describe(member: pdoc.doc.Doc) -> tuple[str, str]:
    """The kind of ``member`` and the signature or annotation shown after its name."""
    if isinstance(member, pdoc.doc.Function):
        return ("def", shorten(str(member.signature_without_self)))
    if isinstance(member, pdoc.doc.Class):
        bases = ", ".join(base[2] for base in member.bases)
        return ("class", f"({bases})" if bases else "")
    if isinstance(member, pdoc.doc.Variable):
        return ("const", shorten(member.annotation_str))
    return ("doc", "")


def render_class_members(cls: pdoc.doc.Class) -> str:
    """The nested list of ``cls``'s own public members, or nothing when it has none."""
    shown = [m for m in cls.own_members if is_shown(m, cls.modulename)]
    return f"<ul>{''.join(render_entry(m) for m in shown)}</ul>" if shown else ""


def render_module(module: pdoc.doc.Module) -> str:
    """One collapsible ``<details>`` for ``module``, its summary and its shown members."""
    members = [m for m in module.members.values() if is_shown(m, module.modulename)]
    summary = html.escape(summarize(module.docstring))
    entries = "".join(render_entry(m) for m in members)
    return (
        f'<details class="ref-mod"><summary><code>'
        f"{html.escape(module.modulename)}</code> <span>{summary}</span>"
        f'<em>{len(members)}</em></summary><ul class="ref-list">{entries}</ul></details>'
    )


def package_of(name: str) -> str:
    """The package a module is grouped under: its parent, or itself for ``orbit``."""
    return name.rsplit(".", 1)[0] if "." in name else name


def render_packages(modules: Iterable[pdoc.doc.Module]) -> Iterator[str]:
    """One ``<details>`` per package, holding its modules' ``<details>``."""
    for package, grouped in groupby(modules, key=lambda m: package_of(m.modulename)):
        parts = list(grouped)
        body = "".join(render_module(m) for m in parts)
        yield (
            f'<details class="ref-pkg"><summary><code>{html.escape(package)}</code>'
            f"<em>{len(parts)} modules</em></summary>{body}</details>"
        )


def build_reference() -> str:
    """The reference fragment for every orbit module."""
    names = list_module_names()
    modules = sorted(
        (pdoc.doc.Module.from_name(name) for name in names),
        key=lambda m: (package_of(m.modulename), m.modulename),
    )
    packages = "".join(render_packages(modules))
    return (
        f"<!-- Generated by docs/overview-assets/build-reference.py from pdoc "
        f"{pdoc.__version__}; {len(names)} modules. -->\n"
        f'<div class="ref" data-modules="{len(names)}">{packages}</div>\n'
    )


def main() -> None:
    """Write the reference fragment, quiet about annotations pdoc can't resolve."""
    warnings.filterwarnings("ignore", category=UserWarning, module="pdoc")
    OUTPUT.write_text(build_reference())


if __name__ == "__main__":
    main()
