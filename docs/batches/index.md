# Batches

- [Batch files](batch-files.md): the TOML file that describes a batch, its repository list, the
  rules a batch is checked by, and `orbit batch init` and `orbit batch check`.
- [Running batches](running-batches.md): starting a batch on `orbit serve` with
  `orbit batch start`, how its repositories' stages run in their `batch: <name>` sessions, the
  states of a batch and its repositories, and `orbit batch status` and `--follow`.
- [Handoffs to a batch's hub](handoffs.md): how a stage's `handoff` becomes a task in the hub's
  `batch: <name>` session when the stage ends `done`, how those tasks run, wait and fail, and the
  `handoffs` line of `orbit batch status`.
- [Batches in the web app](../web/batches.md): the batches in the web app's workspace picker, the
  workspaces they hide there, and the batch view of a batch's repositories, which opens a
  repository's batch session.
