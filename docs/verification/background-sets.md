---
type: concept
title: Background sets
description: The switch that makes a check set a background set, run without a trigger, the server's background settings, and what's refused at load.
covers:
  - src/orbit/agent/domain/checks.py
  - src/orbit/agent/domain/server.py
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

These are the settings only; the runs that use them are still to be built. The
[constant background testing plan](../plans/00114-feature-constant-background-testing.md) records
the requirements.
