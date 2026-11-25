---
type: concept
title: Taking turns
description: The cap on coders running at once across the workspaces a server serves, the line tasks wait in, and how a waiting run shows.
covers:
  - src/orbit/agent/application/coder_slots.py
  - src/orbit/agent/domain/server.py
  - src/orbit/tui/view/common.py
---

# Taking turns

`max_coders` (4 unless set; 0 for no cap), in the `[server]` table of your `config.toml` (see
[Serving the control plane](../../README.md#serving-the-control-plane)), caps how many tasks whose
roles have `workspace = "worktree"`, the coder's among the built-in roles, run at once across every
workspace the server serves: tasks, fixes and startup-check fixes alike. Reviews, super reviews, the
planner and tasks of roles working elsewhere don't count and never wait, and a run stopped at the
usage limit or an API outage holds no slot until it starts again (see [Pauses](pauses.md)). A local
`orbit chat` serves one workspace and has no cap.

## The line

Each task takes a coder's slot as its agent starts and gives it back once it has ended, its
verification and merge included, however it ends. While every slot is taken, it waits in line
behind those that asked before it, and a workspace's next task joins the back, so workspaces take
turns.

A run waiting stays running. `ctrl+s` takes it out of line and holds it, as it stops any run, and
removing its workspace or switching its session drops its place. A run waiting follows its board:
it leaves the line as soon as its next task no longer takes a slot (removed, or one taking none put
ahead), running that task or finishing, and keeps its place, and then its slot, for a coder task
put ahead of the one it waited for.

## Showing the wait

The session's state says where a waiting run is in line (`waiting_for_coder`, see
[the orbit protocol](../protocol.md#session-state)), which the session picker, the line above the
prompt of a session viewed read-only, the task list and the workspace picker show (`waiting for a
coder: 2nd in line`, `⏳ waiting: 4 coders busy`, `waiting: 2nd`). On the task list, the task about
to run says so after its settings, with how many coders hold the slots: `⏳ waiting: 3 coders busy`,
or `⏳ waiting for a coder` if that isn't known; it goes once the task gets a coder.

The [coder cap and control-plane stream plan](../plans/00018-feature-coder-cap-and-control-plane-stream.md)
records the requirements.
