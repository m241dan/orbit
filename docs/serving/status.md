---
type: concept
title: Checking on a server
description: What orbit status says a running control plane is doing, as text or JSON, and the control-plane stream it watches.
covers:
  - src/orbit/cli/status.py
  - src/orbit/cli/finding.py
  - src/orbit/headless/status_progress.py
  - src/orbit/headless/status_report.py
  - src/orbit/headless/status_run.py
  - src/orbit/agent/application/control_stream.py
---

# Checking on a server

`orbit status` prints what a running control plane is doing, then exits: the
server's URL and version; each workspace it serves, by label and path, with its sessions, the
active one marked `active`, each `running` or `idle`, or `waiting for a coder: 2nd in line`
while its run waits for a coder's slot, and `run paused: usage limit on claude; starts again at
18:01` while its run is paused; the agents running, by workspace, role and task; its background tests (see [Background
sets](../verification/background-sets.md#whats-shown)): how many may run at once (`At most 2 at
once.`, `Any number at once.` for 0), then each workspace with background sets, by label, with a
line per set giving its switch, `on` or `off`, its state (`running`, `waiting for a place`, `not
in use`, `off`, `finished at this commit`, `broken at this commit`, `cancelled at this commit`,
`workspace not ready`, `between rounds`, or a state it doesn't know as given) and, for a set asked
for, the time left, in whole hours and minutes, or `none` when no workspace has any; only
`Background tests are turned off for this Orbit.` when the server's `background_tests` is false,
and no section at all from a server whose Catalog carries no background settings; and what turns have
cost in all, today and over the lifetime, in tokens and dollars, with credits beside them once any
were spent (`15,301,112 tokens · $12.10 · 0.62 credits`), and credits alone, without a token count, when no tokens were (`2.00 credits`):

```
orbit serve 0.1.0 at ws://127.0.0.1:7433/

Workspaces
  orbit  /home/me/code/orbit
    Oct 25 09:12 · active · running
    docs · idle · run paused: usage limit on claude; starts again at 18:01

Agents
  orbit · coder · task 3

Background tests
  At most 2 at once.
  orbit
    fuzz · on · running · 5 h 20 min left
    mutation · off · off

Usage
  today     1,204,880 tokens · $0.84
  lifetime  15,301,112 tokens · $12.10
```

It asks the `orbit serve` running here (see [Finding the
server](finding-the-server.md)), or the one `--connect <url>` or `--remote <name>` names, showing it the token or
client certificate a frontend shows (see [Connecting](connecting.md)), with `--token-file`, `--ca`, `--cert`, `--key`,
`--state-dir` and `--config-dir` (`--state-dir` can't go with `--connect` or `--remote`). It
connects as a frontend, says `Hello` as `orbit-status`, watches the control-plane stream (see
[Watching what runs](#watching-what-runs) below), prints what it's told and disconnects. `--json` prints the same as
one JSON object instead: `url`, `server_version`, `workspaces` (each with `id`, `label`, `path`
and `sessions`, each with `id`, `name`, `active`, `state`, `waiting_for_coder`,
`coder_position`, `paused_until`, `paused_for`, `paused_runtime` and `paused_needs`), `agents` (each with `workspace`,
`workspace_label`, `session`, `agent_id`, `role` and `task_id`), `usage` (`today` and
`lifetime`, each with `tokens`, `cost_usd` and `credits`) and `background` (`enabled` and
`max_at_once`, or `null` from a server that sends none), with each workspace's
`background_sets` (each with `name`, `switch`, `state` and `asked_until`, when an asked-for run
ends). It exits with status 0 once it has printed; 1
when no `orbit serve` is running here, saying `orbit status found no orbit serve running here; start one with orbit serve, or pass
--connect or --remote.`; and
2 when the control plane can't be asked, saying why: a connection, TLS or credential error, with
its message from [TLS and connection errors](connection-errors.md) (a token refused says `The control plane
refused the token.`), a server that can't be reached (`Can't reach orbit at <url>.`), is shutting
down (`Orbit at <url> is shutting down.`), ends the connection (`The connection to orbit at <url>
ended.`, with the reason when there is one) or closes it (`The connection to orbit closed.`), or
refuses its `Hello` or `Watch`, saying why; usage totals it can't read, saying `The control plane
couldn't read its usage totals:` and the server's reason; or no answer within 10 seconds. It gives
up rather than waiting while the link reconnects, and passes over refusals of commands other than
its own. It runs on the exchange `orbit batch` and `orbit habitat` share, with their wording for
a link that ends or closes.

## Watching what runs

A frontend that shows more than one workspace at a time can watch
the control-plane stream, with the protocol's `Watch(["control_plane"])` (see
[The control-plane stream](../protocol/control-plane-stream.md)): it's told every agent running in
any workspace served (its workspace, session, role and task), again whenever one starts or
exits, and what turns have cost in each workspace and in all, today (since midnight in the
server's local time) and over its lifetime, again after each turn finishes. `Watch([])` stops
it; a frontend that never watches is sent neither.

The [coder cap and control-plane stream plan](../plans/00018-feature-coder-cap-and-control-plane-stream.md)
records the requirements.
