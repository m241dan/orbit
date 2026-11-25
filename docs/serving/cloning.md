---
type: concept
title: Cloning
description: Adding a workspace by URL, where clones go, what a failed clone leaves, and the server account's git credentials.
covers:
  - src/orbit/agent/application/clones.py
  - src/orbit/agent/domain/clones.py
  - src/orbit/agent/external/cloner.py
---

# Cloning

A server can also be given a repository by URL, with no one touching its
filesystem: `orbit serve --add <url>` clones it before serving, and a frontend's `AddWorkspace`
with a `url` is accepted at once and cloned in the background, its progress (`Receiving objects
42%`) reported to every frontend, then served like any added workspace. It takes `https://`,
`ssh://` and `file://` URLs, scp-style `user@host:path`, and, from a frontend, an absolute path
on the server's host, which is cloned rather than served in place (`--add` serves a path in
place). Clones go to `clone_dir` in `[server]`, by default `workspaces` in the state directory,
each in a directory named after the URL's last part without `.git` (`proj` for
`git@github.com:o/proj.git`), or `proj-2`, `proj-3` and so on when that's taken; orbit marks
these workspaces as managed, clones it made. A clone that fails says git's message (`orbit serve
--add` stops with status 2), and one a frontend added that then can't be served says why,
both starting `Couldn't clone <url>: `; either leaves nothing behind, as does a clone `orbit serve --add` made
that it then can't serve, along with every other clone it made that run; one still under way
when the server stops is stopped and removed. The same URL can't be cloned twice at once.
`--add <url>` clones every time it's given, even a URL an earlier run cloned and still serves,
so after the first run start the server with a plain `orbit serve`, which serves its clones
again. In the TUI, the
workspace picker shows a clone's progress in a row of its own (see
[The workspace picker](../workspaces/workspace-picker.md)).

Git clones as the server's account, with its credential helpers and SSH agent, and never
prompts: `GIT_TERMINAL_PROMPT=0`, and SSH runs with `-o BatchMode=yes` added to any
`GIT_SSH_COMMAND` or `core.sshCommand` you set. Frontends never send credentials, so a private
repository needs the server's account to have access to it already: an SSH key (in its
`~/.ssh`, or its agent) or a git credential helper (`git config --global credential.helper
store`, say). A clone that fails for want of them says so: `The server's account needs access
to this repository: an SSH key or a git credential helper.`

The [clones, re-attaching and purging plan](../plans/00017-feature-clones-and-purging.md) records how
clones are named and what a failed one leaves.
