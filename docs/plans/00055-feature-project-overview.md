---
type: plan
title: Project overview requirements
status: in-progress
date: 2026-11-26
---

# Project overview requirements

The decisions and plan for an agent-written, interactive HTML overview of any project orbit works
on, and the ways to make it: a manual trigger from any frontend, and `orbit overview` from the
command line, even where orbit has never run.

## Goal

Someone presenting a project should be able to open one HTML file and have everything: what the
project does, its features, its architecture, how its code is laid out, a reference of its code,
and diagrams, screenshots and walkthroughs that explain how it works. An agent writes it for each
project, from the code and the docs bundle, and updates it when asked.

## The overview

1. Agent-written: orbit has an agent write a single interactive HTML overview of any project it
   works on, tailored to it, from the code and the docs bundle; over orbit rendering it from the
   bundle (generic) and rendering plus a presentation layer.
2. Committed at `docs/overview.html`: one self-contained file under 5 MB that loads nothing from
   the network; artifact sources in `docs/overview-assets/`, inlined when written. Over a folder
   with assets (not one file) and images only inline (sources lost).
3. Every overview has a required core (what the project does, features, architecture, code
   layout, code reference, getting started, a sidebar with search, and a full-screen
   presentation mode); beyond it the writer is creative: architecture, dataflow and sequence
   diagrams, screenshots, animated walkthroughs, whatever explains the project best. Over
   nothing required and presentation mode optional.
4. The code reference comes from the language's own doc tool (pdoc or Sphinx, rustdoc, javadoc,
   godoc, TypeDoc, Doxygen…): the first run writes `docs/overview-assets/build-reference.<ext>`,
   which runs it and condenses its output into one collapsible, searchable fragment; later runs
   rerun it and fix it only when it breaks. Over folding output in by hand each time and
   committing the tool's full output.
5. A missing doc tool is added to the project's dev dependencies in the writer's commit; where
   it can't be, the writer falls back to the language's basic means (Python's `ast` or `pydoc`,
   a file listing) and says so. Over a temporary install (network on every run).
6. By default only the writer's own CSS and JS, diagrams pre-rendered to inline SVG; pinned
   third-party libraries when a section needs one, within the cap, with the reason written in
   the page's source. Over own code only and libraries freely.
7. Screenshots and artifacts are captured however suits the project: Textual's pilot for TUIs, a
   headless browser, existing images; when one can't be, a placeholder, said in the summary.
   Over orbit-provided capture machinery and repo images only.
8. A shipped `overview` skill carries a checker script the writer must pass before completing:
   the file exists, is under 5 MB, parses, loads nothing over the network, and has the required
   section ids. Over role-specific verification machinery and review alone.

## Making it

9. A shipped manual trigger `overview`, `Update overview`, fired from the TUI, any frontend
   through `FireTrigger`, or `orbit overview`; on for every project. Over every 20 commits
   (cost), every coder updating it (each pays for a large file) and off by default.
10. The writer is a new role, `overview-writer`, working in the worktree like a coder, so its
    commit is verified and lands.
11. `orbit overview` works where orbit isn't running or never has: it finds a running orbit for
    the project and hands off to it, else runs orbit in-process with a new session named
    `overview`, kept like any session. Over a general `orbit trigger` needing a running orbit,
    refusing when one runs, a separate worktree, and throwaway sessions.
12. Work lands as orbit's tasks do; `--no-commit` writes into the working tree uncommitted, as a
    run outside git always does. Handing off, `--no-commit` is refused: `--no-commit can't be
    handed to the running orbit; stop it or drop --no-commit.` Over always or never committing.
13. Without a bundle, a standalone `orbit overview` bootstraps one first, unless `--no-bundle`,
    when the writer works from the code; it doesn't bootstrap when handing off: `An orbit is
    running on this project; plan the docs bundle there, or run orbit overview --no-bundle.` The
    `overview` trigger has no `bundle-present` guard. Over refusing without a bundle and a
    terminal prompt.
14. A headless bootstrap builds the bundle beside existing non-OKF docs; `--convert-docs`
    converts them. Over always converting (rewrites a stranger's docs).
15. The headless bootstrap is one planner turn at a new depth, `autonomous` (no questions, its
    own recommendations applied), its bootstrap drafts accepted automatically and run as
    ordinary verified tasks, then the overview. Over one bundle-writing task (context limits)
    and a new surveyor role (copies the planner).
16. One plan; over three or two phases.

## Edge cases

17. 1. First run, no `docs/overview.html`: the writer writes the whole page and its reference
       script.
    2. Later runs: the writer takes the commits and changed concepts since the last commit that
       touched the page, updates the affected sections, reruns the reference script and
       refreshes changed artifacts.
    3. The reference script fails: the writer fixes it in the same run.
    4. The doc tool can't be added: the basic fallback, said in the summary.
    5. An artifact can't be produced: a placeholder or another approach, said in the summary;
       the run doesn't fail.
    6. The checker fails: the writer fixes and reruns it; if it can't pass, it gives up with the
       checker's output.
    7. The page would pass 5 MB: the writer compresses, drops or simplifies artifacts.
    8. `Update overview` fired while an overview task is queued or running: nothing new queued.
    9. `orbit overview` outside a git repository: written in place, nothing committed.
    10. Work that can't land: it stays on `orbit/coder`; the command prints why and exits 1.
    11. Handed to a read-only orbit: the owning orbit queues and runs it; the command waits.
    12. Ctrl+C during `orbit overview`: the writer stops, its work is kept as a stopped task's,
        and the command exits 130.
    13. A usage limit or outage pauses the run: the command prints `Paused: <reason>; waiting.`
        and carries on when it lifts; Ctrl+C gives up.
    14. Progress: one line per step (bootstrap tasks, writer, verification, landing), then the
        page's path or why it failed.
    15. Exit codes: 0 landed or written, 1 failed or couldn't land, 130 interrupted.
    16. The project's config disables `overview-writer` or the `overview` trigger: refused,
        `The overview-writer role is disabled in this project's config.` (or the trigger).

## Decided for the user

18. "Since the last overview" is since the last commit that touched `docs/overview.html`, which
    the writer finds with `git log`; orbit stores nothing.
19. Duplicate firing (17.8) uses the `not-queued` guard and its notice.
20. `overview-writer`: the coder's model and runtime, the worktree, workspace level `shell`, web
    on (to add the doc tool), `verify = true`, `merge = true`, skills `code-style` and
    `overview`, a coder's orbit tools. The trigger's prompt `overview.md` names the page and the
    assets folder and says whether it's a first run.
21. `autonomous` is a fourth `PlannerDepth`, with instructions `planner-autonomous.md`, offered to
    frontends like the others, but the TUI's depth picker leaves it out. A wire change:
    regenerate the schema and bump the format version with its fixture.
22. `orbit overview` is a protocol client in `orbit.cli` (`orbit.cli.overview`), using the
    discovery and in-process backend `orbit chat` does; its steps are Domain and Application
    code a test drives with a fake connection. It sends existing commands only
    (`SetPlannerDepth`, `SendMessage`, `AcceptTask`, `RunTasks`, `FireTrigger`).
23. The README's quick start mentions `orbit overview`; the bundle gains concepts for the
    overview, its role and skill, the trigger, the command and the depth.

## How it will be built

1. Write this record.
2. Add the overview skill and its checker: `skills/overview/SKILL.md`,
   `skills/overview/scripts/check_overview.py` and the required section ids.
3. Add the overview writer and its trigger: the `overview-writer` role, the manual `overview`
   trigger with its `overview.md` prompt, and the docs.
4. Add `orbit overview`: discover or run in-process, hand off, fire and wait, progress, exit
   codes, pauses, Ctrl+C, refusals, in place outside git; `orbit.cli.overview`.
5. Add `orbit overview --no-commit`.
6. Add the autonomous planner depth: `PlannerDepth` gains `autonomous`, `planner-autonomous.md`,
   the schema and format bump, the picker leaving it out.
7. Bootstrap the bundle from `orbit overview`: the autonomous planner turn, auto-accepted drafts,
   the run, then the overview; `--no-bundle`, `--convert-docs`, the refusal when handing off;
   this record's `status: done`.
