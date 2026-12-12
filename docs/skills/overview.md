---
type: concept
title: The overview skill
description: The shipped overview skill, which tells an agent how to write a project's self-contained HTML overview page, and its checker script.
covers:
  - src/orbit/agent/external/skills/overview/**
---

# The overview skill

Orbit ships an `overview` skill, in
[`src/orbit/agent/external/skills/overview/`](../../src/orbit/agent/external/skills/overview/),
for writing a project's overview page: one clean, interactive HTML file at `docs/overview.html`,
tailored to the project, for someone presenting it. The `overview-writer` role is given it (see
[The project overview](../tasks/project-overview.md)).

Its `SKILL.md` tells the writer:

- to work from the code, then the docs bundle where there is one, then the README and other
  docs;
- the required core, each an element with its id: `overview-what`, `overview-features`,
  `overview-architecture`, `overview-layout`, `overview-reference`, `overview-start`,
  `overview-nav` (a sidebar with search) and `overview-present` (a full-screen presentation
  mode), and to be creative beyond it, with diagrams, screenshots and walkthroughs, each
  user-facing front end getting its own screenshot from its own capture script in
  `docs/overview-assets/`, reusing an existing capture suite's scenes where there is one;
- the constraints: one self-contained file of at most 5 MB that loads nothing from the network,
  with no script importing or fetching anything from it at run time, artifact sources kept in `docs/overview-assets/` and inlined, its own CSS and JS with diagrams
  as inline SVG, and a pinned third-party library only where a section needs one, with the reason
  in an HTML comment;
- to build the code reference with a project-local `docs/overview-assets/build-reference.<ext>`,
  which runs the language's own doc tool and condenses its output into one collapsible,
  searchable fragment, falling back to the language's basic means when the tool can't be added;
- to update only the sections the commits since the one in the page's
  `<meta name="overview-built-from">` tag affect, falling back to the last commit touching
  `docs/overview.html` when the page has no tag or its commit isn't an ancestor of `HEAD`
  (`git merge-base --is-ancestor <sha> HEAD` fails, as it does for a sha git can't resolve), and writing the whole page with neither; and on
  every write to set the tag to `git rev-parse HEAD` of its worktree, while other edits to the
  page leave it as it is;
- to pass the checker before completing, or give up with its output.

## The checker

`scripts/check_overview.py [path]`, the path defaulting to `docs/overview.html`, uses Python's
standard library alone, so the writer reads it with `read_skill`, copies it and runs it with
`python`. It exits 0 when the page passes, and otherwise 1, printing one `<path>: <problem>` line
per problem:

| Problem | Line |
|---|---|
| The page is missing | `not found` |
| It can't be read | `couldn't be read: <why>` |
| It's over 5,000,000 bytes | `is 5,000,001 bytes, over the 5,000,000-byte cap` |
| It isn't UTF-8 | `isn't UTF-8 text` |
| It has no `<title>` outside inline SVG holding more than whitespace | `has no <title>` |
| An attribute loads a remote URL (see below) | `<script src> loads https://cdn… from the network` |
| A CSS `url(...)`, `@import` or string argument of `image-set()` or `-webkit-image-set()`, found past functions nested to any depth such as `linear-gradient(rgb(…), red)`, in a `<style>` or `style` attribute does, read with its escapes decoded, so `url(\68ttps://…)` counts | `CSS in <style> loads https://… from the network` |
| An SVG presentation attribute that may name a resource, `fill`, `stroke`, `filter`, `mask`, `clip-path`, `marker-start`, `marker-mid`, `marker-end` or `cursor`, does, its value read as CSS after the `style` attributes; `fill="url(#g)"`, `fill="red"` and `cursor="pointer"` pass | `CSS in <rect fill> loads https://… from the network` |
| A `<script>` imports a remote URL by a static `import … from "<url>"`, `import "<url>"`, `import("<url>")` or re-export `export … from "<url>"`, in single or double quotes or backticks without `${`, with comments between the tokens allowed and the specifier's `\xXX`, `\uXXXX`, `\u{…}`, legacy octal escapes and line continuations decoded, so `import /*x*/ "\x68ttps://…"` counts and is reported decoded, or a `<script type="importmap">` maps a name to one under `imports` or in one of its `scopes`, after the CSS loads; `import x from "./x.js"` passes | `<script> imports https://cdn… from the network` |
| The page an `<iframe srcdoc>` holds loads one, checked the same way | `in <iframe srcdoc>, <img src> loads https://… from the network` |
| A required id is missing | `has no element with id overview-reference` |

The attributes that load are:

- `src`, `poster`, `data` and `background`, on any element;
- `srcset` and `imagesrcset`, each comma-separated candidate's URL checked on its own, named
  `<img srcset>`;
- `href` and `xlink:href` on every element but `<a>` and `<area>`, so `<link href>` and inline
  SVG's `<image href>`, `<use href>` and `<feImage href>` (named `<feimage href>`);
- the URL after the delay in a `<meta http-equiv="refresh">`'s `content`, separated from it by
  `;`, `,` or whitespace as browsers accept, with or without `url=`, named `<meta content>`.

A URL is judged as a browser's URL parser reads it: stripped of C0 controls and spaces at either
end, with tabs and newlines removed anywhere and each `\` read as `/`, it's remote when it starts
with `//` or its scheme is `http` or `https`, with or without slashes. So `ht&#9;tps://…`,
`\\host/…`, `https:\\host/…`, `https:host/…` and a leading `&#1;` all count. A problem names
the URL as written, less the controls, spaces, tabs and newlines a browser ignores in it.

Links out, `<a href="https://…">` and `<area href>`, are allowed, and so are local paths,
`data:` URIs and `#fragment` references such as `<use href="#icon">`.

Only those static forms of a script are checked: a URL a script builds, decodes or fetches at run
time isn't found, so the skill tells the writer not to fetch from the network in scripts at all.
