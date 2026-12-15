---
type: concept
title: An identity's runtime state
description: Where each identity's runtime login and conversations live under orbit's state directory, what a container binds from it for Claude Code and for Kiro and why never Kiro's whole data directory, how it's seeded by copying your own login once, what it holds without one, and the home files written fresh into each container.
covers:
  - src/orbit/agent/domain/mounts.py
  - src/orbit/agent/external/identity_homes.py
  - src/orbit/agent/external/kiro_agents.py
  - src/orbit/agent/external/claude_cli.py
---

# An identity's runtime state

With [`[habitats] enabled`](settings.md), each agent turn runs in a fresh container (see
[How a turn runs in a container](runs.md)), as an identity: `orbit-agent` for now
(`AGENT_IDENTITY`), whose home in the container is `/home/orbit-agent` (`AGENT_HOME`). The only part of its home a container keeps
between turns is its runtime's login and conversations, kept in orbit's state directory. The
rest of the home is written fresh into each container and goes with it, so a compromised turn
can't plant something that runs on the next. With habitats off, agents use your own logins,
Claude Code settings and Kiro agent configs exactly as before.

## Where it lives

Each identity's state is `<state>/homes/<identity>/`, one directory per runtime below it
(`find_identity_root` in `orbit.agent.domain.mounts`), every directory mode 700 and every file
600:

```
<state>/homes/orbit-agent/
  claude/
    .credentials.json
    .seeded
    .seeding
    projects/
  kiro/
    .seeded
    .seeding
    kiro-cli-db/
      data.sqlite3
      data.sqlite3-wal
      data.sqlite3-shm
    sessions/
    session-index/
```

## What a container binds

`choose_state_binds(identity_root, runtime, container_home)` gives the binds, all writable,
from `<root>/<runtime>/` into the container's home:

| Runtime | From the state | At, under the home |
|---|---|---|
| `claude` | `.credentials.json` | `.claude/.credentials.json` |
| `claude` | `projects` | `.claude/projects` |
| `kiro` | `kiro-cli-db/data.sqlite3`, `-wal`, `-shm` | `.local/share/kiro-cli/data.sqlite3`, `-wal`, `-shm`, each file on its own |
| `kiro` | `sessions` | `.kiro/sessions` |
| `kiro` | `session-index` | `.kiro/session-index` |

A runtime orbit doesn't know gets none.

Kiro's `~/.local/share/kiro-cli` is never bound whole: besides its database it holds a `node`
executable and packages Kiro runs, which a turn could change for the next to run ([Spike
S4](../plans/00071-spike-s4-state-ownership-disk.md)). Kiro reads its database only from that
directory, with no setting to move it, so the three database files are bound one by one, the
write-ahead log and shared memory beside the database as SQLite needs. Kiro's conversations
aren't in that directory: they're in `~/.kiro/sessions` and `~/.kiro/session-index`, bound
apart from the rest of `~/.kiro`.

## Seeding

`IdentityHomes.prepare(identity, runtime)` (in `orbit.agent.external.identity_homes`) makes the
runtime's state and returns the identity's root. Until the state is seeded, it copies your own
login files for that runtime into it, leaving yours in place, so your login on the host keeps
working:

- Claude Code: `~/.claude/.credentials.json`. Your `~/.claude/projects` isn't copied: an
  identity's conversations start fresh.
- Kiro: `~/.local/share/kiro-cli/data.sqlite3`, copied with SQLite's backup API over a read-only
  connection, so the copy is the database at one moment with its `-wal` folded in, even while
  your Kiro is writing it. The state's own `-wal` and `-shm` are emptied before the copy
  replaces its database, so a stale log is never applied to it.

Every file is copied to a temporary file and then replaced whole, so a copy that fails, or one
racing another, never leaves half a login. Once every seed is copied, `prepare` makes an empty
`.seeded` file in the runtime's state, beside what's bound and never bound itself; from then on
nothing is copied again, even if yours changes. A seeding that fails partway leaves no
`.seeded`, so the next `prepare` copies everything again. The login file can't tell whether the
state is seeded: it's made empty when you have none, and Kiro writes its tables into an empty
database. Seedings of one state take turns, holding a lock on `.seeding` beside it, so one never
empties a database another has just seeded and a turn is using.

Every source a container binds exists after `prepare`, whether or not anything was copied: the
directories, and, while nothing is seeded, an empty `.credentials.json` for Claude Code and empty
`data.sqlite3`, `-wal` and `-shm` for Kiro. Without your login, the state holds none, and a run
fails to log in, which its runtime reports as it does today: Claude Code reads the empty
`.credentials.json` as not logged in (`Not logged in · Please run /login`), and Kiro reads the
empty file as an empty database (`Not logged in`), writing its tables into it. Once you log in,
the next `prepare` seeds the state, replacing those files. Directories and files that a racing
`prepare` made first are kept. A state that can't be made or copied raises
`IdentityStateFailed` naming the identity, runtime and root, never what a file holds; no file's
contents are logged or traced.

## Home files

Everything else a runtime reads from the home, Claude Code's settings, hooks and user
`CLAUDE.md`, every other file of `~/.kiro` and Kiro's agent configs, orbit writes fresh into
each container as its [home files](runner.md#home-files):

- Claude Code: `.claude/settings.json`, empty (`build_claude_home_files` in
  `orbit.agent.external.claude_cli`), so none of your settings or hooks comes along. Orbit
  gives the agent everything else through its flags and environment, on the host as in a
  container, and writes no settings file on the host.
- Kiro: `.kiro/agents/<name>.json`, the agent's config (`build_kiro_home_files` in
  `orbit.agent.external.kiro_agents`), the same text `KiroAgentFiles` writes under your own
  `~/.kiro/agents` with habitats off; and `.kiro/settings/cli.json`, holding only
  `"telemetry.enabled": false` and `"app.disableAutoupdates": true`, so your own Kiro settings
  don't come along and Kiro asks no host beyond those it needs.

The state binds land in directories the image usually lacks, `~/.claude`, `~/.kiro` and
`~/.local/share/kiro-cli`, which the OCI runtime makes owned by the container's root. The runner
gives them to the mapped user before it writes the home files, so `.claude/settings.json` and
`.kiro/agents/<name>.json` can be written beside the binds ([The runner](runner.md#home-files)).
