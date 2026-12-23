---
type: concept
title: Running orbit serve
description: What orbit serve serves, its flags, the commit identity it needs, what it prints, the one serve per state directory and how it stops.
covers:
  - src/orbit/cli/serve.py
  - src/orbit/cli/served.py
  - src/orbit/cli/backend.py
  - src/orbit/agent/external/control_plane.py
  - src/orbit/agent/external/embedded_server.py
  - src/orbit/agent/external/run_file.py
  - src/orbit/agent/external/served_workspaces.py
---

# Running orbit serve

`orbit serve` runs orbit's backend, the control plane, on its own: it serves the protocol (see
[Transport](../protocol/transport.md)) over a WebSocket, and the work goes on with no
frontend connected (to host it in a container, see
[Hosting in a container](container.md)). One server serves many projects, its
workspaces, each with its own sessions, open session, work and lock, and it isn't tied to the
directory it starts in: it serves every workspace added with `--add PATH` (repeatable), now or by
an earlier `orbit serve` on the same state directory, so a plain `orbit serve` serves them all
again, and with none added yet it starts empty and says so. `--add` takes any directory in a git
repository, for the repository's top level; a path that doesn't exist, or
isn't a directory, stops it with status 2, as does one added now that can't be served (a
directory outside a git repository, refused with
`<path> isn't a git repository, and Orbit runs agents only in git repositories; run git init there.`
and nothing written in it, an
invalid `.orbit/config.toml`, no git identity for commits, a lock that can't be made or sessions
that can't be opened or imported, or no git on `PATH`, whose message ends
`Install git or put it on PATH: orbit needs it to work in a repository.`), which is left as it was rather than added, as are those added with it. A workspace added
earlier whose directory has gone since, or that can't be served for any of those reasons, is
skipped, with a warning naming it and why, and the rest are served; the warning of one that's no
git repository any more also says how to drop it: `Or run orbit db forget <path> to drop its
records.` Before it listens, each
workspace served opens its latest session and starts its habitat's detection and its tries of the
lock, with no frontend needed; a store that fails as one opens stops it with status 2. Frontends add and remove workspaces as it runs, with the protocol's
`AddWorkspace` and `RemoveWorkspace` (see
[Workspaces](../protocol/workspaces.md)): adding takes an absolute path on the server's
host, a repository's top level stands for any directory in it, and the workspace opens its
latest session, takes its lock and detects its habitat, as at start; adding one already
served changes nothing. Removing one lets its lock go and keeps its sessions for when it's added
again; it's refused while the workspace runs work or another frontend views one of its
sessions, and if the store fails to record that it's removed, it stays served. A plain `orbit
serve` later serves those added, not those removed. An orbit
running its backend in-process works on its own repository alone and refuses both.

It takes the backend flags `chat` has (`--model`, `--tools`, `--web` (see [Workspace levels and web
access](../runtimes/workspace-levels.md)), `--runtime`,
`--review`, `--usage`, `--profile`, which writes `serve.prof` and
`serve-blocked.log`), which apply to every workspace it serves, each reading its own
`.orbit/config.toml`, `--state-dir` and `--config-dir`, and:

- `--add`: a workspace to serve, by its path or a URL to clone (see [Cloning](cloning.md)),
  repeatable.
- `--host`: the address to listen on, by default `127.0.0.1`. Without TLS only loopback is
  allowed (`127.0.0.1`, `::1`, `localhost`); another host stops it with status 2, pointing at
  `--tls`. With TLS any address is.
- `--port`: the port, by default 7433; 0 lets the system choose one. A port in use stops it with
  status 2, naming the port.
- `--tls`, `--cert`, `--key` and `--client-ca`: how it serves TLS (see [TLS](tls.md)).

Before anything else, `orbit serve` asks the runner at `[habitats] runner` what it can give
containers and exits with status 1 when it doesn't answer, saying where it looked and how to
start one (see [Habitat settings](../habitats/settings.md)), as every agent and check runs in a
habitat through it.

In a git repository orbit commits the coder's work, so `orbit serve` checks as it starts that git has an identity for commits in each workspace's repository: `user.name` and
`user.email` from the repository's, your global or the system git config, or the
`GIT_AUTHOR_*` and `GIT_COMMITTER_*` environment variables. Without one it stops with status 2
for a workspace added with `--add`, and skips one added earlier with a warning, saying `Git has no identity for commits in <root>: set user.name and
user.email (git config --global user.name "…"), or mount your ~/.gitconfig into the
container.`

Each workspace opens its most recently active saved session that no other orbit has open, or a
new one when there's none; frontends pick another in their session picker. Once listening it
prints one line with its URL, each workspace it serves and whether it owns its repository or is
read-only there (naming the owner), or that it serves none yet, and the token file (under mTLS,
the client CA), such as `Serving at ws://127.0.0.1:7433/: /home/me/code/orbit as its owner;
/home/me/code/other read-only, as an orbit-tui chat, pid 4242 owns it. Frontends show the token in
/home/me/.config/orbit/token.`, then one line as each frontend connects (with the name its
`Hello` gives and its address, and under mTLS its certificate's subject and SHA-256 fingerprint)
and disconnects, and one as it stops; a connection closed without a `Hello`, like the probe a
frontend makes to find a server, gets no line. Warnings and errors go to stderr.

One `orbit serve` runs per account and machine, or rather per state directory: while it runs,
`run/server.json` in the state directory, readable by you alone, holds its URL and process id,
and over TLS the CA a frontend on the same machine trusts and the hostname it connects by (see
[Finding the server](finding-the-server.md)); it's removed as it stops. From its start it also holds
`run/serve.lock` there, so that of two started together one alone serves. A second `orbit serve`
on the same state directory stops with status 2, saying `orbit serve is already running at <url>
(pid N); use --state-dir for a separate one.` (or `running on <state directory>` before the first
has written its run file); a run file left by a serve that didn't stop cleanly, whose process is
gone or is the new serve itself (as pid 1 in a container always is), is replaced.

The first `ctrl+c` (or SIGTERM) stops it: it stops accepting frontends (one that arrives then is
refused with HTTP 503), cancels the work in progress (stopping the agents and revoking their
tokens), writes the event log, closes every frontend's connection saying the server is shutting
down, and exits. A second `ctrl+c` exits at once.

The [serve and connect plan](../plans/00009-feature-serve-and-connect.md) records why the control plane
runs on its own, the [attach and session lifecycle plan](../plans/00010-feature-attach-and-lifecycle.md)
how sessions open and stop under it, and the [many workspaces plan](../plans/00015-feature-many-workspaces.md)
why one server serves many workspaces.
