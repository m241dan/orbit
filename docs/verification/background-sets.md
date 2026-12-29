---
type: concept
title: Background sets
description: The switch that makes a check set a background set, run without a trigger, the server's background settings, and what's refused at load.
covers:
  - src/orbit/agent/domain/checks.py
  - src/orbit/agent/domain/server.py
  - src/orbit/agent/domain/background_tests.py
---

# Background sets

A background set is a [check set](check-sets.md) meant to run as a background test while the
project is in use, rather than when a trigger fires. Its `[verification.sets.<name>]` table says
so with `background`:

```toml
[verification.sets.mutation]
background = true
```

- `true`: the set is a background set, switched on. Its `CheckSet.background` is `"on"`.
- `false`: a background set that's off, kept configured. `"off"`.
- left out: an ordinary set a trigger runs, as before. `"none"`.

A landed change to the switch reaches the sets in use as any change to `[verification]` does (see
[Checks reloaded on landing](reloading-checks.md)). In the `{checks}` description a background
set's line says `background on` or `background off` where an ordinary set's names its triggers,
such as `Set mutation: background on, reports`.

## What's refused

Each of these is refused at load, naming the setting, every problem on a line of its own:

- a set that says `background`, on or off, and also has `hidden = true`
  (`verification.sets.mutation.background: a background set's findings are shown to reviewers and
  coders, so it can't be hidden.`);
- a set with `background = true` and `holds_merges = true`
  (`verification.sets.mutation.background: a background set only reports, so it can't hold
  merges.`); a set that's off may still say `holds_merges`;
- a trigger whose `checks` names a set that says `background`
  (`triggers.nightly.checks: mutation is a background set, which runs without a trigger.`).

A background set has no trigger, so it gets no "has no trigger, so it never runs" notice.

## The server's settings

Two `[server]` settings of the user config (see [Server settings](../serving/server-settings.md))
govern background tests across the workspaces served: `max_background_tests`, how many run at
once, 0 by default for any number; and `background_tests`, true by default, whose `false` starts
none in any workspace and refuses every run asked for.

## When a workspace is in use

Background tests are to run only while their workspace is in use. A workspace is in use while a
task with the origin `manual` or `planner` is running (or verifying), and for one hour
(`IN_USE_WINDOW`) after the last one ended or the person's last message to it, whichever is
later. Tasks filed by reviews, triggers, the hidden scenarios' writer, arbiter and fixes, and the
background tests themselves don't count, running or ended.

After a restart a workspace isn't in use until one of those happens: tasks that ended before Orbit
opened the workspace don't count. `find_use_state` in `orbit.agent.domain.background_tests`
decides it, as `Working`, `RecentlyUsed` (with the time it lasts until) or `NotInUse`, and
`WorkspaceHost.find_use_state()` asks it with when the workspace was opened and when it last
accepted a message to one of its agents, both kept in memory only; a refused message counts for
nothing, and before the workspace is opened it's never in use.

These are the settings and the rule only; the runs that use them are still to be built. The
[constant background testing plan](../plans/00114-feature-constant-background-testing.md) records
the requirements.
