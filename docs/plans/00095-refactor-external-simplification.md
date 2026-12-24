---
type: plan
title: External simplification requirements
status: in-progress
date: 2026-12-24
---

# External simplification requirements

The decisions and the build order agreed for simplifying `src/orbit/agent/external`, `src/orbit/telemetry` and the shared test helpers, from a review of an earlier commit, after [Backend simplification](00094-refactor-backend-simplification.md).

## Goal

Less code and fewer tests, with the behaviour, the wire protocol (the frontends' and the runner's), stored data, the CLI's output and the configuration files as they are, except for one removal: the import of session files from before SQLite, with the fallback file names from before they were scoped by workspace.

**Done** when each item below is done or the report of its task says why it stays, behaviour is unchanged but for that removal, and every check passes, with coverage at 100%.

## How every task works

1. Read the code first: names are right where line numbers may have moved. An item that turns out wrong, saves next to nothing, or needs a behaviour change not named here is left, and the task's report says so.
2. Prefer the smallest form: delete, then reuse what exists, then write something new. A shared helper earns its place by removing more than it adds. Tests that pinned a removed or merged thing go with it; behaviour that stays keeps its tests, moved if need be.
3. Each task updates the docs concepts covering the code it changes, and `docs/log.md`. `docs/plans`, older log entries and `design/` stay as history. Entries of `tests/function_names.toml` whose function goes are dropped; names `orbit.agent.api` re-exports follow.
4. Left as they are: the overview checker, the embedded server's loop, the database's migrations, the redaction of long text, the runner's directory options and `ThreadedSession`.

## Decisions

5. **Old session import goes.** Session files from before SQLite lived eight days in October 2026 and none are left. `session_import.py`, `session_files.py`, `_imported` in `store_startup.py`, `insert_new` with `NewRows` and the rows it writes in `sqlite_store.py`, the `committing` parameter of `transaction`, `ImportBlocked` (and its handling in `served_workspaces.py`), `imported_note` and `parse_review_count` (read only by the import) go. An old `sessions` folder is then left alone and ignored, with no note; the `storage/importing-old-sessions.md` concept goes. Over keeping a warning: no such folders are left, and a warning is code kept for nothing.
6. **Unscoped fallback names go.** `ParkedFile.legacy`, its reading in `fallback_files.py` and `_owned` in `recovery.py` go; a fallback file named in the old unscoped way is left alone and ignored, as one without a matching session already is today.
7. **Workspace store.** The per-workspace methods of `SqliteStore` (sessions, event log, locks, repository state, reports, habitat) move onto `WorkspaceStore`, which today only forwards to them. `SqliteStore` keeps the connection, `run`, `backup`, the sequence marks (`max_seq`, `latest_seq`, `reserve`), the usage ledger, batches, pairs and `remove_locks`.
8. **Runner wire models.** `WireBind`, `WireRunNetwork` and `WireContainer` give way to the dataclasses `BindMount`, `RunNetwork` and `ContainerInfo` as field types, with the same JSON. This is a security boundary: unknown keys and wrong types stay refused, with tests, and a test pins those dataclasses' field names, so that a new field can't silently become one a client may set. `WireProcess`, `WireSpec` and the dispatch's exhaustive matches stay. If pydantic can't hold a dataclass field to the same strictness, the item stays and the report says so.
9. **Telemetry file exporter.** One recursive walk turns the OTLP ids (`traceId`, `spanId`, `parentSpanId`) to hex in place of the four walkers around `_hex_ids`; it leaves attributes untouched, even one named `traceId`. One place writes a line or logs the "Telemetry couldn't write" warning, in place of the three exporters' copies.
10. **Podman runner.** One parse helper replaces `_parse_containers`, `_parse_pods`, `_parse_networks`, `_parse_gateways` and `_parse_images`, with their messages; one helper raises `ContainerRefused` for a refused check in place of the repeated raises. The line that raises `PodmanFailed` stays.
11. **Test helpers.** `FakeHabitatRuntime` (`tests/runtime_fakes.py`), half of which only refuses, is built on `FakeBuildRuntime` (`tests/habitat_fakes.py`) or a narrow protocol; one `EventSpan` replaces its three copies.

## How it will be built

1. Write this record.
2. One id walk and one line writer in the telemetry file exporter (9).
3. Share the test helpers (11).
4. Remove the old session import and the unscoped fallback names (5, 6).
5. Move the per-workspace methods onto `WorkspaceStore` (7).
6. One parse helper and one refusal helper in the podman runner (10).
7. The runner's wire models use the dataclasses, and mark this record done (8).
