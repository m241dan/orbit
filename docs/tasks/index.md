# Tasks

- [The web app's task editor](../web/task-editor.md): a task's seven fields, its defaults, and
  when saving it is refused.
- [The web app's task list](../web/task-list.md): what a task's row shows, its status, role and
  lane tags and details line, and narrowing the list to a lane.
- [Why a task ended](why-a-task-ended.md): the reason under a failed or stopped task, and the modal
  showing it in full.
- [What tasks spend](spending.md): tokens, dollars and credits per task, role and session, and the
  breakdown by role.
- [Running the task list](runs.md): what `ctrl+r` runs, which failures stop a run, and stopping,
  rerunning and editing.
- [How an agent runs a task](agents.md): the fresh agent each task gets and its calls to orbit.
- [How the coder works](coder.md): what the coder's instructions ask, from reading first to the
  self-check before its final check run.
- [The web app's agents pane](../web/agents-pane.md): the agents running now, and cancelling
  one's work.
- [The web app's conversation tabs](../web/tabs.md): which tab shows each role's, trigger's and
  agent's work.
- [Usage limits](usage-limits.md): how a run stops at a usage limit and when it starts again.
- [API outages](api-outages.md): how a run stops while the API isn't answering, and its backoff.
- [Pauses](pauses.md): which runtime a pause stops, what each lane does meanwhile, and the paused
  line.
- [Taking turns](taking-turns.md): the caps on coders, check runs and background tests across
  workspaces, and the line tasks wait in.
- [Where tasks run](worktree.md): the coder's checkout of the mirror, the base and the setup command.
- [How work lands](landing.md): committing and merging verified work, and keeping work that didn't
  land.
- [The project overview](project-overview.md): the interactive HTML overview at
  `docs/overview.html`, and the `Update overview` trigger whose `overview-writer` task writes it.
- [orbit overview](overview-command.md): writing the overview from the command line, handed to
  the orbit serve running or run in-process, its progress lines, Ctrl+C and exit codes.
