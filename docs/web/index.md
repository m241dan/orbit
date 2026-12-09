# The web app

- [The web app's shell](shell.md): the page in three columns, the nav with the brand, the
  connection pill and Reports, Theme and Disconnect, the conversation under its top bar and the
  sidebar under its header of the Work, Reviews and Checks tabs, the spend and Run; the light
  and dark themes, following the system or the Theme button; and the drawers below 1100px and
  760px.
- [Connecting the web app](connection.md): opening the app, what it shows while it connects and
  reconnects, the modals of a lost, stopped or refused control plane, and Disconnect and
  Reconnect.
- [The web app's pickers](pickers.md): the workspace and session pickers, quick switchers over the
  nav's lists whose rows do what theirs do, what they list and leave out for now, resuming,
  viewing, switching to or starting a session, adding workspaces from the explorer by path or URL,
  removing workspaces, renaming and deleting sessions, and where the app is.
- [The web app's conversation](conversation.md): the one timeline of the session viewed, how
  each entry looks, tool calls and requests to orbit, the working row and turn rules, thinking and
  final answers, your prompts, following the latest output, and where it differs from the TUI's.
- [The web app's Flow view](flow.md): `alt+v` or the top bar's switch putting Flow in the
  conversation's place, its tool row of the Orbital, Metro and Trace tabs and the All, Work,
  Review and Needs attention filters and the `2D · 3D` switch, 2D and 3D with `v`, the choice
  kept, WebGL missing or lost and reduced motion, Orbital's spokes and Landed card and its orrery
  in 3D, Metro's map
  and its time tunnel in 3D, Trace's gates and waterfall and its skyline in 3D, its keys
  `1`/`2`/`3`, `j`/`k`, `enter` and `v`, the selection it
  shares with the task list and the conversation, its empty state, dimming while the link is down,
  and working the same read-only.
- [The web app's detail pane](detail-pane.md): the inspector filling the right panel's column
  that shows a tool call's or request's full content, an edit's numbered diff, scrolling it,
  moving between it and the conversation, and copying its call through the browser's clipboard.
- [The web app's conversation tabs](tabs.md): the strip above the conversation, which tab each
  entry goes under, the running and unread marks, and switching between tabs.
- [The web app's prompt](prompt.md): the composer at the foot, its chips, whom it talks to, its title and
  placeholder, how it takes text, sending with `enter`, what happens to text it can't send, and the banners over it.
- [The web app's task list](task-list.md): the sidebar's task list on the Work and Reviews tabs,
  Reviews grouped by the tasks reviewed, the pipeline row, rows by task id with status icons, role
  tags and fix tasks on a tree line, the details line, a reviewed task's lens strip, the `New task`
  row, following the running task, holding and letting go, accepting, removing and editing tasks
  with `a`, `x`, `enter`, a click or a row's menu, narrowing to a lane, the "why it ended" modal,
  and hiding the sidebar with `ctrl+b`.
- [The web app's task editor](task-editor.md): the modal adding and editing a task, its seven
  fields, the defaults a new task and a picked role bring, its keys, and saving it with `AddTask`
  or `EditTask`, refused here as the backend would refuse it or by the control plane.
- [The web app's panels](panels.md): the sidebar's cards beside the task list on the Work, Reviews
  and Checks tabs, the verification steps with their status icons and a failed set's output, the
  usage limits as meters with the spend by role, the review status, the merge holds card with the
  work waiting to merge, the spend in the conversation's corner, and the viewing and paused
  banners.
- [The web app's agents pane](agents-pane.md): the sidebar's pane listing the agents running,
  what each is doing and has cost, kept current by the Snapshot and the agent events, reached with
  `h`/`j`/`k`/`l`, and cancelling an agent's work with `c` or its row's button.
- [Running, stopping and resetting from the web app](running.md): `ctrl+r`, `ctrl+s`, `ctrl+x`,
  `alt+n` and `ctrl+f`, their buttons in the top bar, its `⋯` menu and the panel header, the `y`/`n` confirms before resetting a
  role and releasing the merge hold, firing triggers with `ctrl+g`, `ctrl+d`, `ctrl+u`, `ctrl+a`
  or the top bar's Triggers menu, and where a refusal shows.
- [The web app's settings](settings.md): the settings chips in the composer, and the model, tool
  access, effort and depth pickers `ctrl+o`, `ctrl+l`, `ctrl+y`, `ctrl+e` or a click on a chip
  open as menus, sending `UpdateSettings` or `SetPlannerDepth`.
- [Approvals in the web app](approvals.md): the decision card at the end of the timeline asking
  about consultations past their asker's hourly limit and agents' tool calls held for approval,
  the modal as its fallback when the card is out of view, their `a`/`h`/`d` keys and buttons, the
  queue, and closing on another frontend's decision, an expiry or a withdrawal.
- [Reports in the web app](reports.md): the workspace's saved reports, opened by `ctrl+k` or the
  nav's Reports button, newest first, shown as markdown with `enter`, copied with `y`, deleted
  with `x` after a confirm, and `esc` stepping back.
- [Read-only views and orbits in the web app](read-only.md): `enter` on the prompt of a session
  viewed read-only asking to make it the active session, sending `ActivateSession`, and the
  takeover modal asking whether to take a freed repository, sending `TakeOwnership`.
- [Storage halts in the web app](storage-halt.md): the modal and the red banner over the composer while
  a failed write to the store halts the session, `enter` or Try again sending `ResumeStorage`,
  `j`/`k` scrolling the explanation, `esc` closing the modal, and the halt lifting.
- [Batches in the web app](batches.md): the batches in the workspace picker and the nav and the
  workspaces they hide, starting one from a batch file, the batch view of one batch's
  repositories, stopping, resuming and deleting it with `s`, `S`, `r` and `x` or its buttons,
  opening a repository's batch session, and the toast every tab shows as a batch finishes.
- [The web app's keys](keys.md): the keys bound, matching the TUI's but where browsers force a
  difference, Flow's among them, moving between windows with `h`/`j`/`k`/`l`, the `?` sheet
  listing every key by group, how a key pressed is named and bound, the `alt` keys in place of
  those browsers keep, and the parity test holding the table to the TUI's.
