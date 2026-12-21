---
type: concept
title: Importing older orbits' sessions
description: How sessions older orbits saved as JSON files in the repository are imported into the store, once.
covers:
  - src/orbit/agent/external/session_import.py
  - src/orbit/agent/external/session_files.py
  - src/orbit/agent/external/store_startup.py
---

# Importing older orbits' sessions

Older orbits saved sessions as JSON files in `.git/orbit/sessions` (`.orbit/sessions` outside a
git repository), with the super review count in `reviews.json`. The first time orbit starts on
such a repository it imports them into the store (see [The SQLite store](sqlite-store.md)), in one
go, keeping sessions it can't read as they are and never overwriting one the store already has;
then it renames the folder `sessions.imported` (and the count `reviews.json.imported`) and says so
in the conversation. Those files are of record formats older than this orbit reads (see
[Format versions](../sessions/what-a-session-holds.md#format-versions)), so the sessions they hold
are imported as they are and listed as unreadable, each with how to upgrade it: open it with an
orbit from before 2026-12-21.

If an older orbit saves sessions there again after that, a later import picks the next free name,
`sessions.imported-2`, `sessions.imported-3` and so on (and likewise for the count), and the note
names the folder it used. Nothing is deleted or replaced. If two orbits start at once, one imports
the files and the other finds nothing left to import.

If another orbit still has one of the old sessions open, or the files can't be read or renamed,
orbit stops before the app starts, with status 2 and a message naming the path and the cause,
having imported nothing; fix that and start orbit again.
