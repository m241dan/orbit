---
type: concept
title: Uploads
description: The files a message to the planner carries, stored in the workspace's .orbit/uploads/ under dated names, kept out of git, and named in the planner's turn, with a PDF's text beside it for a runtime that can't read PDFs.
covers:
  - src/orbit/agent/application/message_files.py
  - src/orbit/agent/domain/uploads.py
  - src/orbit/agent/external/file_uploads.py
  - src/orbit/agent/external/checkout_tree.py
  - src/orbit/agent/domain/exclude_lines.py
  - src/orbit/agent/external/pypdf_reader.py
---

# Uploads

Only the planner takes the files a `SendMessage` carries (see
[Conversations](../protocol/conversations.md) for the kinds, limits and refusals). The work
commands decode and check them as the message arrives (`decode_message`, recording
`orbit.attachments.count` and `orbit.attachments.bytes` on the command's span), and the planner's
seat stores them (`MessageFiles.store`) once it can take the turn, after the session is saved and
before the turn starts or joins the planner's line. A refusal at any step stores nothing and
sends no `MessageSent`; one while storing frees the prompt, as the seat's other refusals do. The
two refusals that can still follow the store, a switch from another connection replacing the
planner meanwhile and another role answering in the planner's lane, remove the files stored
(`MessageFiles.discard`, through `Uploads.remove`), a PDF's text with them; a failure to remove
them is recorded on the command's span, and the message is refused as before.

## Where they're stored

Each file is stored as it is, whole and created exclusively (`create_whole_bytes`), in the workspace's `.orbit/uploads/`,
the checkout the planner runs in, under `<date>-<slug><ext>`: the UTC day it arrived, from the
session's clock, the slug its name's stem lowercased with each run of other characters a `-`
(`upload` when nothing is left), and its extension lowercased. A clash with a stored file, or
another of the same message, numbers it on from `-2` (`2026-12-10-spec.md`,
`2026-12-10-spec-2.md`). A file is never overwritten: one that appears at the chosen name after
the directory is listed, such as from another message stored at the same time, is left alone and
the next free name used (for a PDF whose text name is taken, its PDF is removed again and both
move on). A file that fails to store removes only those its own message created, and the message
is refused, `internal`.

In a git repository, the first store adds `.orbit/uploads/` to the repository's
`.git/info/exclude` (in its shared git directory, for a linked worktree), under the comment
`# Files sent to orbit's planner:`, once, and a later store leaves the file as it is; the user's
`.gitignore` is left alone. It's written as the coder's checkout writes its own exclude file,
through `checkout_tree`'s `add_excludes`, never following a symlink: an `info` or `exclude` that
is one fails the store with `UploadFailed`, leaving what it points to alone. Nothing is committed, so coders' worktrees never see an upload.
Uploads stay until removed by hand, or until their workspace is purged: removing it with `purge`
or forgetting it with `orbit db forget` deletes `.orbit/uploads/` with what it holds (and nothing
else of `.orbit/`) before its records, counted in what the purge deleted, as its fallback files
are (see [Purging](../serving/purging.md)); removing it without `purge` keeps them.
A `.orbit` or `.orbit/uploads` that is a symlink, as a repository may commit, or anything else
that isn't a real directory, is never followed: storing an upload through it fails with
`UploadFailed` and writes nothing, removing one fails the same way, and a purge deletes nothing
there, not even the link, and counts 0 uploads.

## What the planner hears

The turn's prompt opens with a note naming each stored file by its path and kind, one line each,
ahead of the steps note and anything else orbit tells it:

```
Attached: .orbit/uploads/2026-12-10-web-ui-fixes.md (text)
```

The planner's turns run in containers, in a fresh checkout that doesn't have the uploads, so the
note names each file where the container mounts the uploads folder,
`Attached: /work/.orbit-uploads/2026-12-10-web-ui-fixes.md (text)` (see
[A run's mounts](../habitats/mounts.md#making-them)). The uploads folder is
made as the conversation's first turn starts, so this holds for files attached on any turn.

A message of files alone is prompted with no text of the user's. A message that waits in the planner's
line keeps its files until its turn runs. The planner reads them with its runtime's read tool;
its instructions say to plan from an attached doc as from a long prompt, at every depth, cite an
upload by its path in the plan's record, and write every task to stand alone.

## What each runtime reads

`Capabilities.attachments` says which kinds a runtime's agents read: Claude Code reads text,
PDFs and images; Kiro reads text only, until its reading of PDFs and images is probed. For a
runtime without PDFs, a PDF is stored with its text beside it, `<name>.pdf.txt`, and the note
names both (`… .pdf (pdf)`, then `… .pdf.txt (text)`); an image is refused, `Kiro can't read
images.` A PDF's pages are counted, and its text extracted, with pypdf (`PypdfReader`), the only
module that imports it; a PDF of more than 100 pages is refused before its text is extracted,
worded by `orbit.protocol.attachments`' `check_pages`.
