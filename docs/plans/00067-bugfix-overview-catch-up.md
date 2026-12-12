---
type: plan
title: Overview catch-up requirements
status: in-progress
date: 2026-12-12
---

# Overview catch-up requirements

The requirements agreed for having the overview page record the commit it was built from, capture the web app beside the TUI, and set the page's starting point back so the next "Update overview" covers the web frontend. They come from `.orbit/uploads/2026-12-12-overview-catch-up-tweaks.md`, with its mistakes corrected against the code. The tasks below build them.

## Goal

`docs/overview.html` was last rebuilt by the overview-writer at `7a8be38077d78aa07c8ced72a5c62fa4b5505a9a` (Nov 28). The web frontend landed after that, so the page doesn't mention it. An update starts from `git log -1 -- docs/overview.html`, and one-line fixes that knowledge-sweep tasks make to the page (`c7319e9`, `18ba4f5`) count as touching it, so a rerun would start past the web frontend's landing and still leave it out.

## Definition of done

- The `overview` skill and the overview-writer's instructions say an update starts from the commit in the page's `<meta name="overview-built-from" content="<sha>">`, falling back to `git log -1 --format=%H -- docs/overview.html` only when the page has no such tag, and writing the whole page when there's neither.
- The skill tells the writer to set that tag to the commit its work starts from every time it writes or updates the page, and says other edits to the page leave it unchanged.
- The skill says each user-facing front end gets its own screenshot from its own capture script in `docs/overview-assets/`.
- `docs/overview-assets/capture_web.py` exists and produces a `web.html` fragment of the web app's screens from the existing screen-capture suite, which `build_overview.py` can include.
- `docs/overview-assets/page.html` and `docs/overview.html` carry `overview-built-from` = `7a8be38077d78aa07c8ced72a5c62fa4b5505a9a`, and `docs/overview.html` differs from before only by that line.
- The concepts describing the update rule and the skill (`docs/skills/overview.md`, `docs/tasks/project-overview.md`) match, and `docs/log.md` has lines for the changes.
- All of orbit's checks pass, and the overview checker (`src/orbit/agent/external/skills/overview/scripts/check_overview.py`) passes on the page.

## Decisions

### Behaviour

1. An update finds its starting commit in a `<meta name="overview-built-from">` tag in the `<head>` of `page.html`, which `build_overview.py` carries into `overview.html` unchanged; over the last commit touching the page: fix tasks that edit the page would keep moving the starting point.
2. The writer sets the tag to `git rev-parse HEAD` of its worktree, the commit its work starts from, on every write or update; over the commit its own work lands as: that isn't known until orbit commits it.
3. The rule is stated in both the skill's "Updating" section and step 2 of the overview-writer's instructions (`src/orbit/agent/external/instructions/overview-writer.md`), which today repeats the old rule; over the skill alone: the instructions would contradict it.
4. The tag joins the skill's Constraints list as a plain sentence, not the required-core id table; over the id table: it's a meta tag, not a section, and the checker stays unchanged.

### Web screenshots

5. Web screenshots come from the existing screen-capture suite (`npm --prefix web run screens`, `web/e2e-screens/screens.spec.ts`, which saves 1440×900 PNGs to `design/web-redesign/screenshots/actual/`); over a second scene: the suite already fixes the clock and animations.
6. The default screens, in order: `01-session-light`, `02-session-dark`, `12-flow-metro-light`, `06-batch-light`; over more: four show the session, both themes, Flow and batches.
7. PNGs are inlined as they are, with no image library; over adding Pillow: the overview-writer may only add a doc tool to dev dependencies.
8. Size guard: `capture_web.py` estimates the page with the new fragment, as the current `docs/overview.html` less the old `web.html` when `page.html` already includes it, plus the new fragment; while that's over 4,500,000 bytes it drops the last screen and prints its name; over adding the fragment to the whole current page: once the page includes `web.html`, its old copy would be counted twice.
9. A chosen screen the suite didn't produce, or a failed suite run, makes `capture_web.py` exit non-zero naming it, writing nothing; over skipping it: a silent gap in the page.
10. The suite's PNGs are tracked in git and meant to be identical run to run; after copying, `capture_web.py` prints any of them git reports changed and restores them with `git checkout -- design/web-redesign/screenshots/actual`; over leaving them: the writer's commit would carry unrelated image churn.
11. `capture_web.py`'s outputs (`docs/overview-assets/web/*.png`, `web.html`) aren't committed by this plan, and `page.html` gets no `web.html` include; the overview-writer runs it and places the include when it next updates the page; over committing them now: the planner doesn't write the page.

### Catch-up

12. The tag is seeded with `7a8be38077d78aa07c8ced72a5c62fa4b5505a9a`, the last overview-writer update ("Update overview for auto depth, podman stack and observability"), by inserting the same line by hand into both `page.html` and `overview.html`; over regenerating `overview.html` with `build_overview.py`: fixes made to `overview.html` directly, and artifacts changed since, would come out in the diff, so the tag wouldn't be the only change.
13. The user fires "Update overview" afterwards; the overview-writer, not a planner task, writes the web frontend's section.

## How it will be built

1. Write this record.
2. Record the build commit: the skill's "Updating" and Constraints, the overview-writer's step 2, `docs/skills/overview.md` and `docs/tasks/project-overview.md`, a log line. Introduces the tag name `overview-built-from`.
3. Add `docs/overview-assets/capture_web.py` (constants `SCREENS`, `OUTPUT`, `SIZE_LIMIT`), and list it in `build_overview.py`'s docstring.
4. Add the per-front-end screenshot rule to the skill's "Beyond the core", `docs/skills/overview.md` and a log line.
5. Seed the tag in `page.html` and `overview.html`, and mark this record done.

## Out of scope

- Rewriting the overview page by hand or through planner tasks.
- Changing the knowledge sweep or knowledge-reviewer; its fix tasks may keep editing the page.
- Changing `check_overview.py`, or making the tag a checked requirement.
- New screen-capture scenes, or changes to `web/e2e-screens/`.
- An image library to compress screenshots.

## Verify in a live session

- Fire "Update overview": the writer should start from `7a8be380`, add a section for the web frontend (`orbit web`, `orbit.web`, the `web/` app) with `capture_web.py`'s screens, and set the tag to its own starting commit.
- Check the page's size after that run; if it's near 5 MB and no screen was dropped, lower `SIZE_LIMIT`.
- After a knowledge sweep whose fix task edits the page, the tag is unchanged.
