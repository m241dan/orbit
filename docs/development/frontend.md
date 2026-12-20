---
type: concept
title: The frontend's code
description: How orbit.tui keeps the view's decisions, models and rules apart from Textual, and the widgets that show them.
covers:
  - src/orbit/tui/**/*.py
---

# The frontend's code

Sends commands and renders events. Imports only `orbit.protocol`; `orbit.tracing`, to trace
the user's actions with the `Telemetry` the app is given; `orbit.wording`, for the words it
shares with the backend's domain; `orbit.execution`, whose `stop` ends the event stream's
task and whose `ignore_change` is `SessionsHost`'s default for
hearing that the frontend moved; and `orbit`'s own `__version__`. The import contracts keep it apart from `orbit.agent`,
`orbit.headless`, `orbit.client`, `orbit.profiling` and `orbit.web`.
`view` holds its decisions and doesn't import Textual: `frontend` is the `Frontend` the app
hands everything but Textual's part to (what it shows of each event, what the keys and prompts
send, which window is selected), over `router`, which takes each event to the panes and hosts
that show it, `commands`, the `CommandDesk` that sends commands and follows their outcomes,
`actions`, which runs each user action as an `orbit.tui.action` span, started as it sends its
first command, whose trace context the envelopes it sends carry (`carrying`), and `feed`, the
`ConversationFeed` that turns events into the transcript's entries; `navigation`,
`place`, `opening` and `catalog`, with the pickers' models (`session_picker`, `workspace_list`,
`workspace_picker`, `explorer` and `typing_list`), are where the frontend is and how it moves;
each window and modal has a model (`conversation`, `log`, `tab_strip`, `prompt`, `tasks`,
`agents`, `panels`, `detail_views`, `working`, `history`, `task_editor`, `reason`,
`approvals`, `reports`, `batches`, `seats`, `settings`, `storage`, `takeover`, `link` and
`windows`); `attaching` holds the rules and controller for the prompt's `@path`
attachments, which asks the TUI's machine about the files through its `LocalFiles` port; and
the rest are the rules they share
for what each piece reads as (`events`, `transcript`, `tool_calls`, `tabs`, `detail`, `diffs`,
`diff_numbers`, `progress`, `rules`, `turns`, `sessions`, `workspaces`, `triggers`, `confirm`,
`outcomes`, `spend`, `usage`, `batch_end`, `auto_end` and `common`). The widgets and modals show those models (`transcript`,
`transcript_log`, `tabs`, `tasks`, `task_editor`, `reason`, `agents`, `panels`, `detail`,
`working`, `sessions`, `workspaces`, `explorer`, `link`, `storage_halt`, `approvals`,
`reports`, `batches`, `takeover` and `settings_pickers`), with `entries` for the renderables that draw an entry,
`list_pane` for the list pane the lists share, `modal` for the slot holding a host's one modal,
`footer` for the key footer and `widgets` for the building blocks they share; `batch_files`
reads a batch file and its repository list on the TUI's machine, as `orbit batch start` does;
`local_files` holds `DiskFiles`, the `LocalFiles` adapter reading the files the prompt's `@`
tokens attach, off the event loop;
`warning_capture` holds back orbit's and OpenTelemetry's warnings while the TUI draws on the
terminal; `event_stream` batches the backend's events so a flood still lets the screen repaint,
and `app` is the Textual
app that holds the widgets, does what only Textual does (focus, key bindings and screens) and
hands the rest to `Frontend`.
