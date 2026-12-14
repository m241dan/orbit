---
type: concept
title: An identity's runtime state
description: Where each identity's runtime login and conversations live under orbit's state directory, what a container binds from it for Claude Code and for Kiro and why never Kiro's whole data directory, how it's seeded by copying your own login once, and the home files written fresh into each container.
covers:
  - src/orbit/agent/domain/mounts.py
  - src/orbit/agent/external/identity_homes.py
  - src/orbit/agent/external/kiro_agents.py
  - src/orbit/agent/external/claude_cli.py
---

# An identity's runtime state

With [`[habitats] enabled`](settings.md), each agent turn will run in a fresh container, as an
identity: `orbit-agent` for now (`AGENT_IDENTITY`). The only part of its home a container keeps
between turns is its runtime's login and conversations, kept in orbit's state directory. The
rest of the home is written fresh into each container and goes with it, so a compromised turn
can't plant something that runs on the next. Nothing starts agent containers yet; with habitats
off, agents use your own logins, Claude Code settings and Kiro agent configs exactly as before.

## Where it lives

Each identity's state is `<state>/homes/<identity>/`, one directory per runtime below it
(`find_identity_root` in `orbit.agent.domain.mounts`), every directory mode 700 and every file
600:

```
<state>/homes/orbit-agent/
  claude/
    .credentials.json
    projects/
  kiro/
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
runtime's state and returns the identity's root. While the state holds no login (Claude Code's
`.credentials.json`, Kiro's `data.sqlite3`), it copies your own login files for that runtime
into it, leaving yours in place, so your login on the host keeps working:

- Claude Code: `~/.claude/.credentials.json`. Your `~/.claude/projects` isn't copied: an
  identity's conversations start fresh.
- Kiro: `~/.local/share/kiro-cli/data.sqlite3`, with its `-wal` and `-shm` when they're there.

Once the state holds a login, nothing is copied again, even if yours changes. A file you don't
have is left out, so the state holds no login, and a run will fail to log in, which its runtime
reports as it does today; the next `prepare` tries again. The directories the binds need, and
empty `-wal` and `-shm` files for Kiro, are made whether or not anything was copied. A state
that can't be made or copied raises `IdentityStateFailed` naming the identity, runtime and root,
never what a file holds; no file's contents are logged or traced.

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
  `~/.kiro/agents` with habitats off.
