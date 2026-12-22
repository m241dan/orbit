---
type: concept
title: Browsing the server's directories
description: ListDirectory and the DirectoryListing that answers it, and the browse_root that confines browsing and adding.
covers:
  - src/orbit/agent/domain/listings.py
  - src/orbit/agent/application/browsing.py
  - src/orbit/agent/application/control_plane.py
  - src/orbit/agent/external/directory_lister.py
---

# Browsing the server's directories

`ListDirectory(path)` lists the directories in the directory at `path`, an absolute path on the
server's host, as the server's account sees them, so a frontend can find a repository to add
(see [Workspaces](workspaces.md)). Without `path` (`null`, the default), it lists the server's
starting directory: the one holding the served workspace added last (by its `added_at`, stamped
each time a workspace is flagged served, by `AddWorkspace`, `orbit serve --add` or a clone), if
it's there and inside the `browse_root`; else the `browse_root` if set, else its account's home.
It's answered to the connection that asked alone with a `DirectoryListing`, then
`CommandAccepted`; the listing carries no workspace and no session, and isn't logged. Any
connection welcomed may send it, attached or not.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"d17a40","session":null,"payload":{"type":"list_directory","path":"/home/me/src"}}
```

`DirectoryListing(path, parent, entries, truncated, total)` gives the directory listed, `path`,
with its symlinks followed, and `parent`, the directory above it, `null` at the filesystem's root
or at `browse_root`. Its `entries` are the directories in it, files left out, symlinks to
directories included: repositories (those holding `.git`) first, then the rest by name, ignoring
case and a leading `.`. Each `DirectoryEntry` gives its `name`, whether it `is_repository`, the
id of the `workspace` served at it, if any, whether it's `hidden` (its name starts with `.`;
hidden entries are always listed, for the frontend to show or not) and, for a symlink, its
`target` as the link gives it. At most 2,000 entries are listed: with more, `truncated` is
`true`, and `total` counts them all.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"seq":61,"session":null,"payload":{"type":"directory_listing","path":"/home/me/src","parent":"/home/me","entries":[{"name":"orbit","is_repository":true,"workspace":"4f1c2a9e","hidden":false,"target":null},{"name":"notes","is_repository":false,"workspace":null,"hidden":false,"target":"/srv/notes"}],"truncated":false,"total":2}}
```

It's refused with `unknown` for a path there's nothing at, and with `invalid` for a relative
path, a file, or a directory the server's account can't read (`Permission denied: <path>`). A
local `orbit-tui chat` refuses it with `invalid`: `A local orbit works on one repository; run orbit
serve to browse for others.`

## The browsable root

`browse_root` in the server's `[server]` settings, an absolute directory, confines browsing and
adding to one tree: a `ListDirectory`, or an `AddWorkspace` with a `path`, whose path, with its
symlinks followed, is outside it is refused with `invalid`: `/srv/other is outside the browsable
root /srv/repos.` Symlinks are followed for the check, so a link inside the root leading out of
it is refused too, as is an `AddWorkspace` with a `path` inside it whose repository's top
level is outside it. So is an `AddWorkspace` whose `url` is an absolute path or a `file://` URL
to one outside it, before anything's cloned; remote URLs aren't confined. Clones are made in the
server's clone directory wherever that is. Without `browse_root`, the server's account browses
whatever it can read.
