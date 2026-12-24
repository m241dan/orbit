---
type: concept
title: The project overview
description: The interactive HTML overview of a project at docs/overview.html, what it holds, and the Update overview trigger whose overview-writer task writes and updates it.
covers:
  - src/orbit/agent/external/instructions/overview-writer.md
  - src/orbit/agent/external/triggers/overview.md
  - src/orbit/agent/application/triggers.py
  - src/orbit/agent/application/work_commands.py
---

# The project overview

A project's **overview** is one self-contained, interactive HTML page, `docs/overview.html`, that
someone presenting the project opens to find everything: what the project does and for whom, its
features, its architecture, how its code is laid out, a reference of its code, how to start, a
sidebar with search and a full-screen presentation mode, with whatever diagrams, screenshots and
walkthroughs explain it best. It's at most 5 MB and loads nothing from the network; the sources of
its artifacts, such as a diagram's source, a capture script or the script that builds the code
reference, live in `docs/overview-assets/`. The [overview skill](../skills/overview.md) says how
it's written and holds the checker it must pass.

## Making it

The shipped `overview` trigger, labelled `Update overview`, fires on `manual`: a frontend fires it
with `FireTrigger` (see [Trigger tabs](../protocol/trigger-tabs.md)), on in every project. In the
web app, `ctrl+a` fires it, even while tasks run; the key does nothing while the Catalog doesn't
list the trigger (see
[Running, stopping and resetting from the web app](../web/running.md#firing-triggers)). Firing
it raises `manual` for it alone, whatever `on` a project gives it, queuing one `overview-writer`
task at the end of the task list, its prompt the text of `overview.md`:

> Update the project overview at docs/overview.html, with artifact sources in
> docs/overview-assets/, as the overview skill says.

Its origin is `overview` and its agents share the `overview` tab. The task waits in the work lane
like a coder's and runs with the run (see [Running the task list](runs.md)). Firing the trigger
again while an `overview-writer` task is still to run or running queues nothing, as its
`not-queued` guard says (see [Guards](../triggers/guards.md)). It has no `bundle-present` guard,
so a project without a docs bundle gets an overview written from its code.

The `overview-writer` (see [Roles](../configuration/roles.md)) works as a coder does, in the
coder's mirror checkout (see [Where tasks run](worktree.md)), verified, its commit landing (see [How work lands](landing.md)). It reads the skill first,
then works out from git where to start: from the commit in the page's `overview-built-from`
meta tag, else from the last commit that touched `docs/overview.html`, it updates the sections
the commits since then affect, and with neither it writes the whole page. A tag whose commit
isn't an ancestor of `HEAD`, so that `git merge-base --is-ancestor <sha> HEAD` fails, as it does
for a sha git can't resolve, counts as no tag. Every time it writes
the page it sets the tag to its checkout's `HEAD`, the commit its work starts from. It passes the skill's checker before completing, and its summary says what
changed and any fallback or placeholder it used.

Firing `overview` while the project's config disables the `overview-writer` is refused, coded
`not_configured`: `The overview-writer role is disabled in this project's config.` A disabled
`overview` trigger isn't offered, and firing it is refused as any trigger that can't be fired is
(`No trigger 'overview'; the triggers are …`).

From the command line, [`orbit overview`](overview-command.md) fires the trigger and waits for the
writer's work to land, handing it to the `orbit serve` running, or running orbit itself where none
is; run itself in a project without a docs bundle, it first has the planner bootstrap one, in one
turn at the `autonomous` depth whose drafts it accepts and runs, unless `--no-bundle`. The
[project overview plan](../plans/00055-feature-project-overview.md) records the requirements.
