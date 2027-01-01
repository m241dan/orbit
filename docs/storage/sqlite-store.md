---
type: concept
title: The SQLite store
description: The one SQLite database per user that keeps every repository's sessions, event logs, counts, the memory its newest turns used and the images proven for a task's own recipe, and what stops orbit opening it.
covers:
  - src/orbit/agent/external/sqlite_store.py
  - src/orbit/agent/external/sqlite_schema.py
  - src/orbit/agent/external/sqlite_sessions.py
  - src/orbit/agent/external/sqlite_reviews.py
  - src/orbit/agent/external/sqlite_scenarios.py
  - src/orbit/agent/external/sqlite_finding_details.py
  - src/orbit/agent/external/sqlite_background_findings.py
  - src/orbit/agent/external/sqlite_turn_memory.py
  - src/orbit/agent/external/sqlite_recipe_images.py
  - src/orbit/agent/external/store_startup.py
  - src/orbit/agent/external/task_versions.py
  - src/orbit/agent/external/workspace_registry.py
---

# The SQLite store

Orbit keeps its saved sessions, their event logs, the super review count (the knowledge reviews'
among it), the record moves, the reports, the schedules' last-fired times and each workspace's
[habitat record](../habitats/records.md) with its proofs (the `habitats` and `habitat_proofs`
tables), each workspace's [finding proofs](../reviews/proofs.md) (the `finding_proofs` and
`proof_counters` tables) and its findings' bodies and proofs' notes (the `finding_details`
table), each workspace's [hidden scenarios](../verification/scenarios.md) (the
`scenarios` and `scenario_counters` tables) with their histories (the `scenario_history` table), the keys each workspace's
[background sets](../verification/background-sets.md#whats-remembered) reported (the
`background_findings` table), the memory each workspace's newest turns used (the `turn_memory`
table), the images each workspace proved for a task's own recipe (the `recipe_images` table, see
[Recipe images](../habitats/records.md#recipe-images)), and the [pairs of tasks](../habitats/pairs.md) with their contracts and messages (the
`task_pairs`, `contracts` and `peer_messages` tables, which belong to no single workspace) in
`orbit.db` in the state directory (see [Where orbit keeps things](where.md)): one SQLite database per user, the
account running the backend, which a local `orbit-tui chat` and an `orbit serve` of the same account
share; remote frontends never touch it. Each repository registers as a workspace in it, found by
its path, with its own sessions, so the checkout never sees them.

The database is in WAL mode, with a busy timeout. One connection serves it, owned by a single
thread through which every call to the store goes, a statement or a transaction at a time. Its
schema carries a version and is upgraded by forward-only migrations as orbit opens it, each in a
transaction of its own. In code, `SqliteStore` owns the connection, the highest `seq` across
workspaces, the usage ledger, batches, pairs, the background sets' reported keys and the turns'
memory, while each workspace's sessions, event log,
session locks, counts, reports, habitat, finding proofs and scenarios are reached through its `WorkspaceStore`, from
`SqliteStore.workspace_view`. The SQL of each table lives in a module of its own, as functions
of the connection (`sqlite_sessions` for the sessions and their tasks, `sqlite_reviews` for the
reviews row and the record moves, `sqlite_log`, `sqlite_reports`, `sqlite_habitats`, `sqlite_proofs`, `sqlite_scenarios`, `sqlite_background_findings` and the
rest), which `WorkspaceStore` runs on the store's thread through `SqliteStore`'s public calls:
`run_or_raise`, `read_or`, `on_connection`, its locks and its seq and log-size marks. A database that can't be opened, or whose schema is newer than this orbit,
stops orbit before the app starts, with status 2 and a message naming the file and the versions.

A scenario's row keeps, beside its state, files and command, a nullable `last_output` column: the
trimmed output of its last failed or unstarted step, cleared when it passes. It's read only with
the files, by id (`load_scenario`), and written only by id, a run's outputs at once
(`save_scenario_outputs`, one transaction updating only the rows whose output changes); status-only
writes leave it alone, a run's states too, saved at once (`update_scenarios`, one transaction
updating only the rows whose state changes), and listing states or reading commands never selects it. Stores from before
it upgrade with every scenario kept and no output. A nullable `question` column, one of the
state's, keeps the arbiter's question waiting for the owner; every state write keeps it as the
state holds it, and stores from before it upgrade with every scenario kept and no question. A
nullable `last_seed` column keeps the seed of the last failed or unstarted step, saved and
cleared with `last_output`, in the same writes, and kept by status-only writes; it's decimal
text, as SQLite's integers stop short of a 64-bit unsigned seed, and stores from before it
upgrade with every scenario kept and no seed. A `listing` column, one of the state's, keeps
whether a scenario writer's task has ever listed the scenario (`listed`), or, as it was
approved, it was found late and waits for a writer's task of its own (`late`) or left to its
phase's writer (`on_time`), `unlisted` while undecided; stores from before it upgrade with
every scenario `unlisted` (migration 42), and the workspace host decides each approved one once
as it next opens the session's scenarios. Three nullable columns of the state keep a scenario's runs in a row without a result (`unrecorded_count`, `unrecorded_since`
as ISO text in UTC, and `unrecorded_reason`), written with every state write and cleared to
none with it; stores from before them upgrade with every scenario kept and none counted
(migration 46, which changes only this table). Two more nullable columns keep what goes wrong
without a scenario's behaviour (`without`) and the rule it adds to the owner's design (`adds`),
written with every state write; stores from before them upgrade with every scenario kept and
both read as none (migration 47, which changes only this table). Three more nullable columns
keep the arbiter's latest verdict acted on (`verdict_kind` and `verdict_words`) and why Orbit
stopped working on the scenario (`stopped`), written with every state write and cleared to none
with it; stores from before them upgrade with every scenario kept and none of the three
(migration 48, which changes only this table). One more nullable column keeps who approved a
scenario (`approved_by`, `owner` or `standing`), written with every state write and cleared to
none as an edit makes it a draft again; stores from before it upgrade with every scenario kept,
approved ones as approved, and it read as none (migration 49, which changes only this table).

The `scenario_history` table (migration 50, which changes no other table or row) keeps a
scenario's [history](../verification/scenarios.md#history), a row per step numbered by SQLite:
its workspace, session and scenario, `at` as ISO text in UTC, `kind`, `task_id`, `words`,
`count` and `result`, indexed by workspace, session and scenario; never a test's files, command,
seed or output. `sqlite_scenarios` writes a change's steps in the transaction that writes the
scenario's state (`add`, `update`, `update_many` and `save_files`), a scenario it doesn't have
getting none, and `add_steps` adds steps alone, taking the session from the scenario's row. A
run repeating its scenario's last step folds into that row, moving its `at` and adding one to
its `count`; after each scenario's steps, one `DELETE` keeps its newest 100 rows. `list_steps`
reads a scenario's rows oldest first; one that isn't a valid step fails the read, naming the
scenario. Deleting a session deletes its rows in the transaction that deletes its scenarios, and
purging a workspace deletes them with every other table's that has a `workspace_id`; stores from
before it upgrade with every scenario kept and no history.

The `finding_details` table (migration 51, which changes no other table or row) keeps what a
review forgets of each finding once it's over (see
[Finding proofs](../reviews/proofs.md#whats-kept-of-a-finding-and-shown)): a row per finding,
keyed by its workspace, session, the lens review task that reported it and its id, holding its
review's batch (`review`), its `body` and its proof's nullable `note`. `sqlite_finding_details`'s
`save` writes given details in one transaction, each replacing the row of the same finding, and
`load` reads one finding's row with the newest `finding_proofs` row of its review and finding,
its kind, files, command, output and state, and only whether its `hidden` column is set, never
the variant's files; a proof row that isn't valid fails the read, naming the proof. Deleting a
session deletes its rows in the transaction that deletes its proofs, and purging a workspace
deletes them with every other table's that has a `workspace_id`; stores from before it upgrade
with every proof kept and no details.

The `turn_memory` table (migration 43, which changes no other table or row) keeps a row a turn
as it ends (see [How a turn runs in a container](../habitats/runs.md#the-memory-a-turn-used)):
its workspace, role, `started_at`, `seconds`, the size its container held in `held_bytes`
(null for no limit), `highest_anon_bytes`, `highest_swap_bytes`, `times_at_limit` and `killed`
(`killed` or `not_killed`); no prompt, command or output. `record_turn_memory(memory, kept)`
inserts a row and deletes its workspace's rows beyond the newest `kept`, which
`watch_turn_memory` passes as 1,000 (`TURN_MEMORY_KEPT`, in `orbit.agent.domain.turn_memory`), in
the same transaction, leaving other workspaces' alone;
`list_turn_memory(workspace_ids)` reads those workspaces' rows, oldest first, as `TurnMemory`
values (both in `sqlite_turn_memory`, on `SqliteStore`, which a `WorkspaceStore` passes them to).
Purging a workspace deletes its rows with every other table's that has a `workspace_id`.

The `recipe_images` table (migration 44, which changes no other table or row) keeps a row per
workspace and recipe name (see [Recipe images](../habitats/records.md#recipe-images)): its
habitat and slice digests, allowed hosts and files as JSON, the proof's id, the session and
task that asked, and, since migration 45, which changes only this table, the name of the base's
recipe it was proven over (empty for a row kept before), and the Dockerfile path and target its
record takes, and, since migration 52, which changes only this table, the confirmed `verify`
steps its record takes, as JSON in the habitat record's encoding (null for a row kept before). `save_recipe_image` replaces a recipe's row, numbered newest,
`delete_recipe_images` deletes a workspace's rows of the recipes named in one transaction, and
`list_recipe_images` reads a workspace's rows, oldest first, as `RecipeImage` values (all in
`sqlite_recipe_images`, on `WorkspaceStore`); a row that isn't one fails the read.

A `TaskListChanged` is logged as it is, its `json` holding the tasks that changed and the order,
with no `version_ids`. Each `TasksChanged`, which orbits before protocol version 7 logged, lists
every task of its session, so the log keeps a task's text once per
version of it, in `task_versions`, and the list's row in `events` holds the ids of its versions
in order, in `version_ids`, and an envelope with no task in its list. The log gives back each list
as it was logged, letter for letter; those logged before versions were kept have no `version_ids`
and hold their tasks in their `json`. A version goes
once no list left holds it, as when the log is trimmed. This reads the tasks of the list logged
as `seq` 42:

```sql
SELECT task_versions.json FROM events, json_each(events.version_ids) AS listed
JOIN task_versions ON task_versions.id = listed.value
WHERE events.seq = 42 ORDER BY listed.key
```

`orbit.db` can be read with `sqlite3`, but its schema isn't an API, and writing to it while orbit
may use it isn't supported. To copy it safely while orbit runs, back it up (see
[Backing up the store](backup.md)).

If a write to the store fails (a full disk, say), the session stops rather than carry on
unrecorded; see [Storage failures](storage-failures.md).

The [SQLite store plan](../plans/00006-feature-sqlite-store.md) records why sessions moved into
one store per user, and the [event log plan](../plans/00008-feature-event-log.md) how the events
came to be kept there too.
