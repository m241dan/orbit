# Storage

- [Where orbit keeps things](where.md): every place orbit keeps files, and the state and config
  directories.
- [The SQLite store](sqlite-store.md): the one database per user, its schema and what stops orbit
  opening it.
- [Moved repositories](moved-repositories.md): how a repository that moved keeps its sessions.
- [Importing older orbits' sessions](importing-old-sessions.md): the one-time import of sessions
  saved as files.
- [How much the store keeps](storage-settings.md): the `[storage]` settings that cut long fields
  and trim session logs.
- [Backing up the store](backup.md): `orbit db backup`, and restoring a backup.
- [Forgetting a workspace](forgetting.md): `orbit db forget`, and when it refuses.
- [Storage failures](storage-failures.md): how a failed write halts the session, and the
  explanation and modal.
- [Recovering unsaved events](recovering.md): fallback files, "Try again" and recovery on restart.
