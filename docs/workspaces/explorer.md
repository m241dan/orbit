---
type: concept
title: The explorer
description: Browsing the server host's directories from the workspace picker, and adding a workspace by path or URL.
covers:
  - src/orbit/tui/explorer.py
  - src/orbit/tui/view/explorer.py
  - src/orbit/agent/application/browsing.py
  - src/orbit/agent/domain/listings.py
  - src/orbit/agent/external/directory_lister.py
---

# The explorer

The explorer browses the directories on the server's host, as the server lists them, so a frontend
on another machine can find a repository there; what can be browsed is the same as what can be
added. It opens from the workspace picker's `Add a path or URL…` (see
[The workspace picker](workspace-picker.md)).

## The listing

It fills the screen: the path or URL field at the top (below), the directory listed as its title,
and its directories below, repositories first, marked `⎇`, a workspace served marked `(served)` and
a symlink `→ <target>`. It starts in the directory holding the workspace added last, else the
server's `browse_root`, else its account's home (see Browsing in
[The server settings](../serving/server-settings.md)).

`j`/`k` move; `l` or `enter` lists the highlighted directory, and `h` the one above; `enter` on a
workspace served opens its session picker, as picking it in the list does; `a` adds the
highlighted directory, or a symlink's target, then opens the added workspace's session picker; `.`
shows or hides hidden directories (hidden at first), without asking the server again; `/` types in
the field; `esc` goes back to the list.

A listing that's refused, such as `Permission denied: <path>`, or an add that's refused, shows why
under the listing, which stays as it was. The explorer shows only the listing it last asked for,
ignoring late answers to earlier requests, refusals included, which show nowhere. A directory holding more than 2,000 directories lists
2,000, with a last line saying how many more there are, to be typed in the field instead.

## The field

In the field, `enter` adds what's typed: a repository's whole URL, without spaces, as the server
takes one (`https://…`, `ssh://…`, `file://…` or `user@host:path`), is cloned, back in the list,
where its `Cloning` row shows how it goes, and if it fails, why shows in the field's hint, with the
URL back in the field; anything else is added as a path on the server's host, then opens the added
workspace's session picker, as `a` does. A refusal shows in the field's hint.

`tab` completes the path's last directory name, from the listing shown when the path is in its
directory, else from a listing of the path's directory asked for alone, which the explorer doesn't
move to; hidden directories complete only while they're shown. One match completes with a
trailing `/`; several complete as far as they agree, listed under the field. `esc` returns to the
listing.

A local `orbit-tui chat` works on one repository, so it refuses browsing. The
[workspace explorer plan](../plans/00020-feature-workspace-explorer.md) records the explorer's
design.
