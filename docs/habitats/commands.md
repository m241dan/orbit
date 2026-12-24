---
type: concept
title: The habitat commands
description: orbit habitat status, which prints each served workspace's habitat and any change awaiting confirmation, orbit habitat build, which asks the running orbit serve to build and prove one and follows its progress until it's proven or broken, and orbit habitat confirm, which confirms the change awaiting.
covers:
  - src/orbit/cli/habitat.py
  - src/orbit/headless/habitat_progress.py
  - src/orbit/headless/habitat_run.py
  - src/orbit/headless/exchange.py
  - src/orbit/headless/exchange_progress.py
  - src/orbit/cli/finding.py
  - src/orbit/cli/joined.py
---

# The habitat commands

```sh
uv run orbit habitat status                # the habitat of each workspace orbit serve serves
uv run orbit habitat status ~/code/project # one workspace's, by its path or id
uv run orbit habitat build                 # build the current directory's workspace's habitat
uv run orbit habitat build w1              # build another's, by its path or id
uv run orbit habitat confirm               # confirm the change awaiting in the current directory's
```

Each talks to the `orbit serve` running here, found and joined as `orbit batch` finds it (with
`--state-dir` and `--config-dir`), and speak only the protocol, as `orbit status` does: they're
headless workflows. A `WORKSPACE` that's a directory here names the project at it, its git top
level, matched against each served workspace's path; anything else is matched against their ids.

## orbit habitat status

Greets the control plane, picks the workspaces from its `Catalog` (every one served, or the one
named), and views each in turn through its open session (or the first it lists) with `Attach`,
reading the habitat its `Snapshot` carries. For each it prints the workspace's path (its label
when it has none), then its habitat:

```text
/home/me/code/project
  state: broken
  source: repository
  dockerfile: Dockerfile, last stage
  digest: 0123456789ab
  proven: 2026-12-13 12:00
  failure:
    Tests failed:
    …
```

`dockerfile` is the Dockerfile and its build stage (`target dev`, or `last stage`), or `none`; the
digest is shortened to 12 characters past its algorithm, the proven time is local, and the
failure's last 10 lines are printed. Each detail is printed only once the habitat has it. A
workspace whose snapshot carries no habitat prints `no habitat`.
When a change the habitat builder proposed awaits confirmation, two more lines name its new hosts
and verify steps (`none` for either it has none of), and how to confirm it:

```text
  awaiting confirmation: new hosts pypi.org; verify steps Tests (uv run pytest)
    confirm it with orbit habitat confirm
```

It exits 0 once printed, and 1 if no orbit serve is running, it can't be asked, or it serves no
workspace of the name given.

## orbit habitat build

Greets the control plane, finds the workspace (the current directory's by default), attaches to
it so its `HabitatProgress` and `HabitatChanged` reach it, then sends `BuildHabitat` (see
[Habitats on the wire](../protocol/habitats.md#buildhabitat)). A refusal prints its reason and
exits 1. Otherwise it prints each line of progress, its phase first (`build: STEP 1/4: FROM
debian`), and each change of state (`Habitat proving.`, `Habitat proven: 0123456789ab.`), until
the habitat ends `proven`, exiting 0, or `broken`, printing the failure's lines and exiting 1.
A build whose record the store can't save ends `broken` too, its failure saying so (see
[Building and proving habitats](building.md)). While it follows, removing the workspace from
another frontend is refused `busy`, as the command views one of its sessions (see
[Workspaces on the wire](../protocol/workspaces.md)). When the workspace's host closes, as when
`orbit serve` stops, the build is cancelled and the command's stream ends without a `Catalog`
saying so; the command takes it as its connection ending: once the connection ends for good it
exits 1, saying why (`The connection to orbit closed.` when its events end, or
`The connection to orbit at <url> ended: <reason>.`), and while the link reconnects it waits,
as for any lost connection. Ctrl+C stops following, printing
`Detached; the habitat's build carries on.`, and exits 130; the build isn't cancelled.

## orbit habitat confirm

Greets the control plane, finds the workspace (the current directory's by default) and views it,
as `orbit habitat build` does, reading the change its `Snapshot`'s habitat shows `awaiting`.
It prints that change, its Dockerfile and stage, new hosts, verify steps and notes:

```text
Confirming the waiting habitat change to Containerfile, last stage:
  new hosts pypi.org; verify steps Tests (uv run pytest)
notes:
  A wolfi base with pytest.
```

then sends `ConfirmHabitat` naming exactly those steps and hosts (see
[Habitats on the wire](../protocol/habitats.md#confirmhabitat)); with nothing awaiting it prints
nothing and sends one naming none, which is refused. Accepted, it prints `Confirmed; the
habitat's build has started.` and exits 0; follow the build with `orbit habitat status`. A
refusal, as when nothing awaits or the change was replaced meanwhile, prints its reason and exits
1, as does no orbit serve running.

## How it's built

`orbit.cli.habitat` is the Entry: it finds the running orbit serve, joins it and prints, through
`orbit.cli.finding` and `orbit.cli.joined`, which `orbit batch` shares.
`orbit.headless.habitat_run` holds the workflows over the `Connection` port, `read_habitats`,
`build_habitat` and `confirm_habitat`, greeting as `orbit-habitat <version>` and sending its
`Hello`, `Attach`es, `BuildHabitat` and `ConfirmHabitat` as `habitat-hello`, `habitat-attach`,
`habitat-build` and `habitat-confirm`. The greeting, the lost link and the pump's stopping are
`orbit.headless.exchange`'s, which `orbit batch` shares, as it does the rules of
`orbit.headless.exchange_progress`.
`orbit.headless.habitat_progress` holds the rules, which do no I/O: which workspaces to show
(`find_named_workspaces`) and the session to view each through (`find_viewed_session`), the lines
each habitat gets (`word_habitats`), what following a build makes of each event and when it has
ended (`follow_build`, giving `Proven`, `Broken`, or a `Failed` for the refusal), the lines a
change awaiting confirmation gets (`word_awaiting_line`, `word_confirming`), the confirmation
sent for it (`make_confirmation`) and its answer (`pick_confirmation`), and the exit code
(`exit_code`). All the server's text is printed without its control characters.
