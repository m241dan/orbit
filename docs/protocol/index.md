# The orbit protocol

- [The orbit protocol](overview.md): how a frontend talks to orbit's backend, where the messages
  are defined, and the plans behind it.
- [Envelopes](envelopes.md): the command and event envelopes, with their ids, `seq`, session,
  workspace and trace context.
- [The handshake](handshake.md): `Hello`, `Welcome`, the `Catalog`, the first `Attach`'s
  `Snapshot` and greeting, and switching sessions.
- [Trigger tabs](trigger-tabs.md): the Catalog's triggers and the conversation tab their agents
  share.
- [Attaching](attaching.md): viewing one session of a workspace, moving between workspaces, and
  attaching again on reconnecting.
- [Read-only views](read-only-views.md): viewing a saved session that isn't the open one, and
  deleting a session others view.
- [Workspaces](workspaces.md): adding a workspace by its path or as a clone, and removing and
  purging one.
- [Browsing the server's directories](browsing.md): `ListDirectory`, `DirectoryListing` and
  `browse_root`.
- [Batches on the wire](batches.md): `StartBatch`, `BatchChanged`, `BatchDeleted`, `BatchFinished` and the
  Catalog's batches.
- [The control-plane stream](control-plane-stream.md): `Watch`, `AgentsChanged` and
  `UsageTotals`.
- [Activation](activation.md): `ActivateSession` and `NewSession`, and what every connection gets.
- [Session state](session-state.md): what each session carries in the Catalog and
  `SessionStateChanged`.
- [Read-only orbits](read-only-orbits.md): what an orbit that doesn't own the repository queues,
  and taking it over.
- [Tasks](tasks.md): the task list's events and the commands that change it.
- [Settings](settings.md): a `Settings` and its workspace levels, `UpdateSettings` and
  `SetPlannerDepth`.
- [Stopping work](stopping-work.md): `CancelTurn`, `CancelAgent` and `ReleaseHold`.
- [Conversations](conversations.md): `SendMessage` and its attachments, `MessageSent` and `ResetConversation`.
- [Consultations](consultations.md): consulting another role, its replies, and approvals past the
  hourly limit.
- [Held tool calls](held-tool-calls.md): MCP tool calls held for the user's approval.
- [Turns and agent runs](turns-and-agent-runs.md): `TaskStarted`, `AgentStarted`, the turn and
  tool-call events, `AgentRequest`, `AgentReply`, `ProgressNoted`, `TaskGaveUp`, `AgentExited`,
  and the Snapshot's `OpenRequest`s.
- [Verification events](verification-events.md): `VerificationStarted`, `VerificationFinished`,
  and `VerificationSkipped`, beside `VerificationChanged`.
- [Review status](review-status.md): `ReviewStatus`, whether review is paused and how many
  batches are open.
- [Habitats on the wire](habitats.md): `HabitatChanged`, the Snapshot's `habitat`,
  `HabitatProgress`, and `BuildHabitat`, the command that asks for a habitat's build.
- [Pairs on the wire](pairs.md): `PairChanged`, `ContractChanged`, `PeerMessageSent` and the
  Snapshot's `pairs`.
- [Scenarios on the wire](scenarios.md): `ScenarioChanged` and the Snapshot's `scenarios`, never
  a scenario's files or command.
- [Reports](reports.md): listing, showing and deleting the workspace's reports.
- [Paging through history](history.md): `History` and `HistoryPage`.
- [Resuming storage](resuming-storage.md): `ResumeStorage` and `LogGap`.
- [Command outcomes](outcomes.md): the one outcome every command gets, and `ErrorOccurred`.
- [Sequencing and reconnecting](sequencing.md): `seq` order, and replay or a fresh Snapshot on
  reconnecting.
- [Compatibility](compatibility.md): the additive rule, major versions and the deprecated
  messages.
- [Wire format](wire-format.md): envelopes as JSON text, encoded and decoded.
- [Transport](transport.md): the WebSocket `orbit serve` serves, with TLS, authentication, limits,
  close codes and health checks.
- [The schema](schema.md): the generated JSON Schema and regenerating it.
- [Codes](codes.md): the refusal and error codes.
