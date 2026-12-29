---
type: concept
title: Workspaces
description: Adding a workspace by its path or as a clone of a URL, the clone's progress and failure, and removing and purging a workspace.
covers:
  - src/orbit/protocol/clones.py
  - src/orbit/agent/domain/clones.py
  - src/orbit/agent/application/control_plane.py
  - src/orbit/agent/application/served_set.py
  - src/orbit/agent/external/cloner.py
  - src/orbit/agent/external/workspace_purge.py
---

# Workspaces

An `orbit serve` serves the workspaces added to it, and any connection, attached or not, can add
and remove them; each answer is a `Catalog` of the workspaces served now, to every listening
connection and the one that asked, then `CommandAccepted`. The other workspaces carry on as they
were.

## Adding a workspace by its path

`AddWorkspace(path)` serves the workspace at `path`, an absolute path on the server's host to a
directory in a git repository, whose top level it stands for. It's registered, or found by its path with the sessions it had, opens its most
recently active session, takes its lock (or is read-only while another orbit holds it, see
[Read-only orbits](read-only-orbits.md)) and starts its background work, detecting its habitat. Adding a workspace already served is accepted with nothing more done. It's refused with
`invalid` for a relative path, a file, a path outside the server's `browse_root` (see
[Browsing the server's directories](browsing.md)), a directory outside a git repository (`Can't
add <path>: <path> isn't a git repository, and Orbit runs agents only in git repositories; run
git init there.`, with nothing written in it), or a workspace whose configuration is invalid
or whose repository git has no identity for commits in, with `unknown` for a path there's nothing
at, and with `internal` when git can't be run to say whether it's a repository, orbit fails to make its lock, or fails partway through opening it in
the store or recovering its fallback files, which may have changed
them.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"a71c03","session":null,"payload":{"type":"add_workspace","path":"/home/me/src/orbit","url":null}}
```

## Adding a clone

`AddWorkspace(url)` serves a clone of the repository at `url`, which the server makes: an
`https://`, `ssh://` or `file://` URL, a scp-style `user@host:path`, or an absolute path on the
server's host (cloned, not served in place). An `AddWorkspace` is given `path` or `url`, never
both; both, neither, or a `url` of any other kind, such as `ftp://x`, is refused with `invalid`,
as is an absolute path or `file://` URL outside the server's `browse_root`, if it has one.
It's accepted at once, and git clones the repository in the background, so other commands carry
on meanwhile; a second `AddWorkspace` with the same `url` while it's being cloned is refused with
`busy`. The clone goes to the server's clone directory (`clone_dir` in `[server]`, by default
`workspaces` in its state directory), in a directory named after the URL's last part without
`.git` (`proj` for `https://github.com/o/proj.git`), or `proj-2`, `proj-3` and so on when that's
taken. Git runs as the server's account, with its credential helpers and SSH agent, and never
prompts: frontends never send credentials.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"b52d10","session":null,"payload":{"type":"add_workspace","path":null,"url":"git@github.com:o/proj.git"}}
```

As git clones, `WorkspaceCloning(url, name, phase, percent, workspace)` events report its
progress: the `name` its directory is given (`proj`, unnumbered), the `phase` git is in, such as
`Receiving objects`, and how far through it it is, `percent`, when git says (`null` when it
doesn't), with `workspace` `null`. Once the clone is made, it's served as one added by its path
is, marked in the registry as managed, a clone orbit made, a `Catalog` listing it follows, and
then a last `WorkspaceCloning`, with `phase` `Done` and `percent` 100, gives in `workspace` the
id it's served as. If the clone fails, an `ErrorOccurred` whose `url` names the repository (the
`url` the `AddWorkspace` gave; `null` on every other error) coded `git_failed` gives git's last
lines, such as `Couldn't clone git@github.com:o/proj.git: ERROR: Repository not found.`, with,
when they look like git lacked credentials, the hint `The server's account needs access to this
repository: an SSH key or a git credential helper.`, and what was cloned is removed; if the
clone can't be served, the `ErrorOccurred` carries the code adding its path would be refused
with. Either way, frontends tell which clone ended by its `url`, never by a workspace's label or
the message's wording. The progress, the end and that `Catalog` reach every connection that's
listening and every one welcomed but attached to no workspace, as whichever asked may not be
attached yet; they carry no workspace and no session, and aren't logged. A clone still under way
when the server stops is stopped, and what it cloned removed.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"seq":57,"session":null,"payload":{"type":"workspace_cloning","url":"git@github.com:o/proj.git","name":"proj","phase":"Receiving objects","percent":42,"workspace":null}}
{"workspace":null,"traceparent":null,"tracestate":null,"seq":60,"session":null,"payload":{"type":"workspace_cloning","url":"git@github.com:o/proj.git","name":"proj","phase":"Done","percent":100,"workspace":"7d2e91b4"}}
```

## Removing and purging a workspace

`RemoveWorkspace(workspace)` stops serving the workspace whose id is `workspace`: its
background test rounds stop, its host closes, its lock is let go and its sessions are kept, so adding it again finds them. The
connection removing it, if it was attached there, is attached to no workspace again, and its
next `Attach` is answered as a first one is, with a snapshot, as the `since` its `Hello` gave
was of the workspace removed. It's refused with `unknown` for a workspace that isn't served, and
with `busy` while the workspace runs work, its message naming what runs, such as
`Can't remove /home/me/src/orbit: tasks are running.`, or while another connection views one of
its sessions, its message naming them. It's refused with `internal` if orbit fails to stop
flagging it as served in the store, before anything else is done, so it's still served, and
served again by a later `orbit serve`: `Can't remove /home/me/src/orbit, which is still served:
…`.

`RemoveWorkspace(workspace, purge=true)` (`purge` defaults to `false`) removes the workspace in
the same way, under the same refusals, then deletes everything orbit keeps of it: its sessions,
their events and logs, its review count, its record moves, its turns' usage, its session locks,
its fallback files, its uploads (its `.orbit/uploads/`, and nothing else of its `.orbit/`) and
its entry in the registry, so adding it again starts afresh, the conversations its
conversational roles kept (see [Purging](../serving/purging.md)), and, for a clone orbit made (see
[Adding a clone](#adding-a-clone)), the clone's directory. A directory orbit didn't clone into
is never deleted. Before anything is removed, a clone is checked for work that exists nowhere
else: uncommitted changes, stashes and commits on any branch that none of its remotes has. If
it holds any, the purge is refused with `invalid`, listing it, and nothing is removed: `Can't
purge /srv/orbit/workspaces/proj: deleting its clone would lose 1 commit on main not on its
remote.` The coder's checkout is checked too, and what it holds that hasn't landed is named
apart: `deleting its checkouts would lose 1 stash in the coder's checkout.`, after the clone's
lines, separated by `; `, when both hold work. Push the work, or drop it, and purge again. If deleting fails once the
workspace is removed, it's refused with `internal`: `Removed /home/me/src/orbit, but couldn't
purge it: …; run orbit db forget /home/me/src/orbit to finish.` The workspace is no longer
served, so purging it again can't finish the job, but `orbit db forget` on the server's machine
can.

```json
{"workspace":null,"traceparent":null,"tracestate":null,"command_id":"c83e52","session":null,"payload":{"type":"remove_workspace","workspace":"4f1c2a9e","purge":true}}
```

A local `orbit-tui chat` serves its own repository alone, and refuses both with `invalid`: `A local
orbit works on one repository; run orbit serve to work on several.`
