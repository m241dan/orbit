---
type: plan
title: OKF bundle requirements
status: in-progress
date: 2026-11-25
---

# OKF bundle requirements

The decisions and plan for phase 1 of turning the project's documentation into an Open Knowledge
Format (OKF v0.2) bundle that agents read in pieces, kept in step with the code.

## Goal

The numbered requirements records only ever grow, and the 4,553-line README is read whole. Both
cost agents context, and stale records make drift findings wrong. `docs/` becomes an OKF bundle:
one concept per file saying what is true of the code now, grouped into areas with `index.md`
files, a `log.md`, and the plans kept as history in `docs/plans/`. Planners write plans there,
coders update the concepts their change affects, reviewers read the concepts they need, and
knowledge reviews keep the bundle in step with the code. Projects without a bundle get one
bootstrapped by their next plan.

## Scope

1. Phase 1 is the bundle, the instructions, the migration, bootstrap and knowledge reviews.
   Search is phase 2: a third-party OKF MCP server through the `[mcp]` proxy that also searches
   external bundles (`@mfdaves/okf-mcp` the leading candidate, orbit report 6). Over one plan for
   everything (search designed before real bundles exist) and search first.
2. It applies to every project orbit runs on; over opt-in per project (two paths kept) and a
   migration offer (not needed while orbit mainly builds itself).

## Data

3. Plans stay, as `type: plan` concepts in `docs/plans/` keeping their numbers; concept files
   hold what is true now. Over dropping plans (rationale and shared names lost) and keeping the
   records outside the bundle (two sources of truth).
4. Concepts describe only what's built: each task updates the concepts its behaviour changes,
   and a plan's last task sets its `status: done`. Over pending marks in concepts (future mixed
   with present, abandoned plans leave text) and a closing fold-in task (concepts lag mid-plan).
5. The bundle absorbs the README and the `docs/*.md` reference docs; the README keeps an intro,
   install and a quick start, then links to `docs/index.md`. Over the reference docs only (the
   README stays whole) and decisions only (not the documentation).
6. `docs/` itself is the bundle; over `docs/knowledge/` and `.orbit/knowledge/`.
7. `log.md` and the per-area `index.md` files are kept and edited by hand; tasks in a workspace
   run one at a time, so a conflict needs a commit from outside orbit's queue. Over regenerating
   them and over no log.
8. The areas, each a directory under `docs/` with an `index.md` and its concepts:
   `workspaces/`, `sessions/`, `tasks/`, `verification/`, `planning/`, `reviews/`,
   `configuration/`, `triggers/`, `skills/`, `runtimes/`, `serving/`, `storage/`, `tui/`,
   `protocol/`, `telemetry/`, `development/` and `plans/`.
9. Concepts list the code they describe in `covers:`, read with `pyyaml` (a new runtime
   dependency, `yaml.safe_load`, in Domain); over a hand-written subset parser (other valid
   front matter skipped) and the agent matching globs (unreliable, costly).

## Checks

10. `okflint==0.5.1` is a task check (a Python dev dependency) with an `okf-base.yaml` manifest,
    plus a repo test of the links in `index.md` and `log.md`, which okflint skips. Over the other
    Python linters (broken links don't fail them) and npm, Go or Rust tools (another toolchain).

## Keeping the bundle in step

11. All three of:
    - a `knowledge-review` trigger every 10 commits, reading the concepts whose `covers` match
      files changed since the last one plus a rotating sample of `knowledge_review_sample`
      (default 5);
    - a `knowledge-sweep` trigger every 50 commits, and by hand, reading every concept;
    - the fit lens checking each commit updated the concepts it affects.
    Their findings go through the merge pass to coder tasks, at the end of the queue. Over one
    of them alone.
12. When code and a concept disagree, the concept is the suspect, unless the code contradicts a
    plan's recorded decision (`done` or `in-progress`), when the code is. Over the concept always
    winning (never-accurate docs treated as specs) and asking the user (a full queue).

## Bootstrap

13. A project without `docs/index.md`: the planner's next plan opens with bootstrap tasks, a
    survey of the code, one task per area writing concepts from the code, then the index. Over a
    startup offer (new TUI action) and a manual trigger (forgotten).
14. Bootstrapping a project with non-OKF docs: the planner asks whether to convert them or build
    beside them; orbit's own are converted. Over always converting and always leaving them.

## Edge cases

15. 1. A task changes behaviour in an area with no concept yet: it writes the concept and adds
       it to the area's `index.md`.
    2. A task's change touches several concepts: it updates each, and adds a line to `log.md`.
    3. A concept's `covers` glob matches no file: the knowledge review reports it; the fix
       updates `covers`.
    4. Code changes under no concept's `covers`: the incremental review reports it only if it's
       behaviour users see; the fix adds a concept or extends `covers`.
    5. A plan's remaining tasks are removed: it stays `in-progress`; a sweep reports it, and the
       fix marks it `done` only if the code shows every decision built.
    6. Bootstrapping a project with no code: only the root `index.md` and `log.md`.
    7. `okflint` fails on the base at session start: the existing startup check and fix.
    8. A plan's number is taken in `docs/plans/`: the existing renumbering moves it.
    9. Docstrings, skills or instructions link to README sections or `docs/*.md` that move: the
       migration task for that area rewrites them; the link test covers `docs/` and the README.
    10. A new plan's number: one above the highest in `docs/plans/`.

## Decided for the user

16. Front matter. Concepts: `type: concept`, `title`, `description` (one line), optional
    `covers` (globs relative to the repository root). Plans: `type: plan`, `title`, `status`
    (`in-progress` or `done`), `date`. `log.md` uses `## YYYY-MM-DD` headings with list items.
17. The 50 old records and `docs/00051-feature-review-fix-placement.md` move to `docs/plans/`
    as `status: done`, their text otherwise unchanged; old `docs/000NN-…` paths are rewritten
    where code or docs name them.
18. The knowledge triggers mirror `super-review`: role `knowledge-reviewer` (instructions
    `super-lens-reviewer.md`, a new lens skill `review-knowledge`), `when = { origin =
    ["manual", "planner"] }`, guard `suggestions-pending`, tab `knowledge-review`, booked as
    super reviews, so `super-merge-pass` files their fixes at the end. A new guard
    `bundle-present` holds them back in a commit with no `docs/index.md`. Labels `Knowledge
    review` and `Knowledge sweep`.
19. New `commits` template variables `{touched_concepts}`, `{concept_sample}` and
    `{all_concepts}`. The concept rotation advances only for reviews whose template uses
    `{concept_sample}`, and is kept per repository as the super review's file sample is; a store
    change it needs is additive, with the version bump the orbit skill asks for.
20. Instructions and skills naming the README or numbered records point at the bundle:
    `planner.md`, `coder.md`, `lens-reviewer.md`, `reviewer.md`, `super-lens-reviewer.md`,
    `review-fit`, `review-bugs`, `code-style`'s `SKILL.md` and `writing.md`, and `CLAUDE.md`.
21. The migration is nine tasks by README position. Each moves its README sections and reference
    docs into its areas' concepts, folds in those areas' plan decisions checked against the code,
    writes `covers`, adds the area index and links it from the root index, moves the tests that
    read the moved text, and leaves a link in the README.

## How it will be built

1. Write this record.
2. Turn `docs/` into a checked OKF bundle: front matter on every doc, the records moved to
   `docs/plans/`, `docs/index.md`, `docs/log.md`, `okf-base.yaml`, `okflint` and a `Docs
   (okflint)` step, and `tests/test_docs_links.py`.
3. Point agents at the bundle: the instructions and skills in decision 20, bootstrap and the
   drift rule.
4. Migrate workspaces, sessions and TUI docs: `docs/workspaces/`, `docs/sessions/`, `docs/tui/`.
5. Migrate tasks and verification docs: `docs/tasks/`, `docs/verification/`.
6. Migrate storage, planning and review docs: `docs/storage/`, `docs/planning/`,
   `docs/reviews/`.
7. Migrate configuration docs: `docs/configuration/`.
8. Migrate trigger and skill docs: `docs/triggers/`, `docs/skills/`.
9. Migrate runtime and telemetry docs: `docs/runtimes/`, `docs/telemetry/`.
10. Migrate serving docs: `docs/serving/`.
11. Migrate the protocol doc: `docs/protocol/`.
12. Migrate development docs and slim the README: `docs/development/`, the README cut to intro,
    install and quick start, the root index completed.
13. Add incremental knowledge reviews: `pyyaml`; `orbit.agent.domain.knowledge` with
    `parse_front_matter`, `Concept`, `touched_concepts` and `sample_concepts`;
    `{touched_concepts}`, `{concept_sample}`, the `bundle-present` guard and
    `knowledge_review_sample`; the `knowledge-reviewer` role, the `review-knowledge` skill and
    the `knowledge-review` trigger.
14. Add the knowledge sweep: `{all_concepts}` and the `knowledge-sweep` trigger; set this
    record's `status: done`.

## Deferred

- Search over this bundle and external ones through a third-party OKF MCP server (phase 2).
