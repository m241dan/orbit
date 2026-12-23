---
name: overview
description: Writing a project's overview page — one self-contained, interactive HTML file at docs/overview.html, tailored to the project for someone presenting it. Covers its sources, the required core and its ids, diagrams, screenshots and walkthroughs, the 5 MB and no-network limits, a code reference built by the language's own doc tool, updating only what changed since the last overview, and the checker the page must pass. Use when writing or updating a project overview.
---

# Overview

**Your goal:** a clean, modern, professional, interactive overview of this project in one HTML
file, tailored to it, for someone presenting it. Open it and everything is there: what the
project does, its features, its architecture, how its code is laid out, a reference of its code,
and how to start.

## Sources

Read the code first; it's what the project does. Then the docs bundle where there is one,
`docs/index.md` and the concepts it leads to, then the README and the project's other docs. Say
what the code shows; where the docs disagree with it, follow the code.

## The required core

Every overview has these, each an element with its id:

| Id | What it holds |
|---|---|
| `overview-what` | What the project does, and for whom |
| `overview-features` | Its features |
| `overview-architecture` | Its architecture: the parts and how they meet |
| `overview-layout` | How its code is laid out |
| `overview-reference` | A reference of its code (see Code reference) |
| `overview-start` | Getting started: installing, running, a first use |
| `overview-nav` | A sidebar leading to every section, with a search |
| `overview-present` | A full-screen presentation mode stepping through the sections |

## Beyond the core

Be creative with whatever explains this project best: architecture, dataflow and sequence
diagrams, screenshots, animated walkthroughs, interactive feature maps. Capture screenshots the
way the project allows: Textual's pilot and `save_screenshot` for a TUI, a headless browser for a
web app, the images the project already has. Every user-facing front end the project has (a
TUI, a web app, a CLI, a desktop app) gets its own screenshot, made by its own capture script in
`docs/overview-assets/`. When the project already has a screen-capture or visual-test suite,
reuse its scenes rather than staging new ones. When a front end was added since the last
overview, add its capture script and a section for it.

## Constraints

- One self-contained file, `docs/overview.html`, of at most 5 MB, that loads nothing from the
  network. Links out are fine; fonts, scripts, styles and images from a CDN are not, and
  neither is a script that imports or fetches anything from the network at run time.
- Keep each artifact's source (a diagram's source, a capture script, a full-size screenshot) in
  `docs/overview-assets/`, and inline what it produces when writing the page.
- Use only your own CSS and JS by default, with diagrams pre-rendered to inline SVG. Use a
  pinned third-party library only when a section needs one, inlined within the cap, with the
  reason in an HTML comment beside it.
- Shrink artifacts to fit: compress images, crop screenshots, simplify or drop what costs most.
- The page's `<head>` carries the `overview-built-from` meta tag, naming the commit it was built
  from (see Updating).

## Code reference

On the first run, write `docs/overview-assets/build-reference.<ext>`, a script that runs the
language's own doc tool (pdoc or Sphinx, rustdoc, javadoc, godoc, TypeDoc, Doxygen…) and
condenses its output into one collapsible, searchable HTML fragment for `overview-reference`.
Later runs rerun it, fixing it only when it breaks.

When the doc tool is missing, add it to the project's dev dependencies. Where that can't be done,
fall back to the language's basic means, such as Python's `ast` or `pydoc`, or a file listing,
and say so in your summary.

## Updating

The page records the commit it was built from in
`<meta name="overview-built-from" content="<full sha>">`, in the `<head>` of its source page (the
page itself, when nothing builds it). An update reads that tag and starts from that commit: read
the commits and changed files since it, update only the sections they affect, rerun the reference
script and refresh the artifacts whose sources changed. Only a page without the tag falls back to
the last commit that touched it, `git log -1 --format=%H -- docs/overview.html`; with neither,
write the whole page. A tag whose commit isn't an ancestor of `HEAD`, so that
`git merge-base --is-ancestor <sha> HEAD` fails, as it does for a sha git can't resolve, counts
as no tag.

Whenever you write or update the page, set the tag to `git rev-parse HEAD` of your worktree, the
commit your work starts from. Other edits to the page, such as fix tasks, leave the tag as it is.

An artifact that can't be produced gets a placeholder or another approach, said in your summary;
it doesn't fail the run.

## Before completing

Run the skill's checker, `scripts/check_overview.py`: read it with `read_skill`, copy it outside
the project, and run it with `python check_overview.py docs/overview.html` from the project's root
(the path defaults to `docs/overview.html`; it needs only Python's standard library). It exits 0
when the page passes, and otherwise 1, printing one `<path>: <problem>` line per problem: a missing page, one over 5 MB, one without a `<title>` (one inside
an inline `<svg>`, or holding only whitespace, doesn't count), a missing required id, or anything
loaded from the network. A network load is a remote URL in a `src`, `poster`, `data` or
`background` attribute; in any candidate of a `srcset` or `imagesrcset`; in an `href` or
`xlink:href` on any element but `<a>` and `<area>`, inline SVG's `<image>`, `<use>` and `<feImage>`
included; in a meta refresh's URL; in a CSS `url(...)`, `@import` or string argument of
`image-set()`, escapes decoded, whether in a `<style>`, a `style` attribute or inline SVG's `fill`,
`stroke`, `filter`, `mask`, `clip-path`, `marker-start`, `marker-mid`, `marker-end` or `cursor`
attribute, so `<rect fill="url(https://…#g)">` counts; in a `<script>`'s static `import … from "<url>"`,
`import "<url>"`, `import("<url>")` or `export … from "<url>"`, in single or double quotes or
backticks without `${`, comments between the tokens and escapes such as `\x68` decoded, so
``import(/**/`\x68ttps://…`)`` counts; in a URL value of a
`<script type="importmap">`'s `imports` or `scopes`; or in the page an `<iframe srcdoc>` holds.
Only those static forms of a script are checked, so a URL a script builds or fetches at run time
passes the checker but still breaks the page offline: don't fetch from the network in scripts. A URL is judged
as a browser parses it: with C0 controls and spaces stripped from its ends, tabs and newlines
removed and `\` read as `/`, it's remote when it starts with `//` or its scheme is `http` or
`https`, slashes or not, so `ht&#9;tps://…`, `\\host/…` and `https:host/…` count. Local paths,
`data:` URIs and `#fragment` references, such as `<use href="#icon">` and `fill="url(#g)"`, pass.
Fix everything it reports and run it again until it passes. If it can't pass, give up with its
output.
