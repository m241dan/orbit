---
type: concept
title: An identity's runtime state
description: Where each identity's runtime login lives under orbit's state directory and where each conversational role keeps its conversations, per workspace, role and runtime, where every other run keeps its conversation until it ends, what a container binds from them for Claude Code and for Kiro and why never Kiro's whole data directory, how the login is seeded by copying your own once, what it holds without one, and the home files written fresh into each container.
covers:
  - src/orbit/agent/domain/mounts.py
  - src/orbit/agent/external/identity_homes.py
  - src/orbit/agent/external/kiro_agents.py
  - src/orbit/agent/external/claude_cli.py
  - src/orbit/agent/application/turn_containers.py
---

# An identity's runtime state

Each agent turn runs in a fresh container, as habitats are always on (see
[Habitat settings](settings.md) and
[How a turn runs in a container](runs.md)), as an identity: `orbit-agent` for now
(`AGENT_IDENTITY`), whose home in the container is `/home/orbit-agent` (`AGENT_HOME`). The only
parts of its home a container keeps between turns, in orbit's state directory, are its runtime's
login, shared by every role, and its conversations: a conversational role's own, and, until it
ends, each other run's. The rest of the home is written fresh into each container and goes with it, so a compromised turn
can't plant something that runs on the next. Agents never use your own Claude Code settings or
Kiro agent configs.

Roles are kept apart by what each container mounts, all under the one identity: they share one
login per runtime, but no role sees another's conversations. A task role (`conversation =
false`, such as the coder, the reviewers and `lessons-writer`) keeps its conversation for its run
only, whatever the role's `suggestions`: each run gets a private folder of its own, bound where a
conversational role's is, which every container of that run binds and no other run does, so a
next container of the run, such as the one the next task starts to carry on after a kill, finds
the conversation; the folder is deleted when the run ends, however it ends. A conversational role
(`conversation = true`, the planner and the experimenter) keeps one folder per workspace, role and
runtime, which two sessions in one workspace share. `find_conversation_keeping(role)` decides,
`"kept"` or `"run"`. What
else is kept from whom is in [Keeping agent roles apart](separation.md).

## Where it lives

Each identity's state is `<state>/homes/<identity>/` (`find_identity_root` in
`orbit.agent.domain.mounts`), with one directory per runtime for its login, and the conversation
folders under `conversations/<workspace-id>/<role>/<runtime>/` (`find_conversation_root`) and,
for every other run, `runs/<orbit-id>/<workspace-id>/<run-id>/<runtime>/`
(`find_run_conversation_root`, from a `RunKey` of the orbit's id, as
[runs](runs.md#a-previous-orbits-containers) says, the workspace's and the run's, the agent's id
such as `agent-3`), every directory mode 700 and every file 600. Agent ids start again at
`agent-1` in every process, so the orbit's id keeps two live orbits' runs of one workspace apart:

```
<state>/homes/orbit-agent/
  claude/
    .credentials.json
    .seeded
    .seeding
  kiro/
    .seeded
    .seeding
    kiro-cli-db/
      data.sqlite3
      data.sqlite3-wal
      data.sqlite3-shm
  conversations/
    <workspace-id>/
      planner/
        claude/
          projects/
        kiro/
          sessions/
          session-index/
      experimenter/
        ...
  run-holds/
    <orbit-id>
  runs/
    <orbit-id>/
      <workspace-id>/
        <run-id>/
          claude/
            projects/
          kiro/
            sessions/
            session-index/
```

An orbit before this layout kept every role's conversations in shared folders, `claude/projects`,
`kiro/sessions` and `kiro/session-index`. They're kept as they were for analysis: orbit neither
makes nor mounts them any more, and never deletes, moves or changes them. As no conversation is
looked for there, each conversational role starts fresh once, saying `Couldn't resume the
planner's conversation; starting fresh.` (see [The planner](../planning/planner.md)).

## What a container binds

Every turn binds its runtime's login, the paths `choose_state_binds(identity_root, runtime,
container_home)` gives, from `<root>/<runtime>/` into the container's home, writable:

| Runtime | From the runtime's state | At, under the home |
|---|---|---|
| `claude` | `.credentials.json` | `.claude/.credentials.json` |
| `kiro` | `kiro-cli-db/data.sqlite3`, `-wal`, `-shm` | `.local/share/kiro-cli/data.sqlite3`, `-wal`, `-shm`, each file on its own |

Every turn also binds its conversations, the paths
`choose_conversation_binds(conversation_root, runtime, container_home)` gives, writable: a
conversational role's from its workspace's, role's and runtime's folder, any other run's from its
own run's folder:

| Runtime | From the conversation folder | At, under the home |
|---|---|---|
| `claude` | `projects` | `.claude/projects` |
| `kiro` | `sessions` | `.kiro/sessions` |
| `kiro` | `session-index` | `.kiro/session-index` |

A runtime orbit doesn't know gets neither.

`choose_turn_binds(place_binds, identity_root, runtime, conversation_root)` combines them for a
turn, in this order: the place's binds, then the login binds, then the conversation binds. Both the turn's container
and the real-Podman separation tests build their binds through it.

Kiro's `~/.local/share/kiro-cli` is never bound whole: besides its database it holds a `node`
executable and packages Kiro runs, which a turn could change for the next to run ([Spike
S4](../plans/00071-spike-s4-state-ownership-disk.md)). Kiro reads its database only from that
directory, with no setting to move it, so the three database files are bound one by one, the
write-ahead log and shared memory beside the database as SQLite needs. Kiro's conversations
aren't in that directory: they're in `~/.kiro/sessions` and `~/.kiro/session-index`, bound,
for a conversational role, apart from the rest of `~/.kiro`.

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
  replaces its database, so a stale log is never applied to it. The copy leaves out your history:
  before it replaces the database, every row of the tables `history`, `conversations` and
  `conversations_v2` (the `left_out_tables` of Kiro's seed in `STATE_LAYOUTS`; no other seed
  leaves any out) that it has is deleted, and the copy is vacuumed, and
  checkpointed if it's in WAL mode, so no deleted row can be recovered from it or a log beside
  it. An agent then sees none of your commands or conversations; `auth_kv`, `state` and every
  other table keep their rows, and a database missing any of the three still seeds. Your own
  database is only read, and Orbit's own backups (`sqlite_backup.copy_to`) stay whole. A state
  seeded before this keeps the history it was copied with, as nothing is copied again; delete
  its rows by hand.

Every file is copied to an owner-only temporary file beside it and then replaced whole, through
`whole_files.replacing`, so a copy that fails, or one
racing another, never leaves half a login. Once every seed is copied, `prepare` makes an empty
`.seeded` file in the runtime's state, beside what's bound and never bound itself; from then on
nothing is copied again, even if yours changes. A seeding that fails partway leaves no
`.seeded`, so the next `prepare` copies everything again. The login file can't tell whether the
state is seeded: it's made empty when you have none, and Kiro writes its tables into an empty
database. Seedings of one state take turns, holding a lock on `.seeding` beside it, so one never
empties a database another has just seeded and a turn is using.

Every login source a container binds exists after `prepare`, whether or not anything was copied:
Kiro's `kiro-cli-db` directory, and, while nothing is seeded, an empty `.credentials.json` for Claude Code and empty
`data.sqlite3`, `-wal` and `-shm` for Kiro. Without your login, the state holds none, and a run
fails to log in, which its runtime reports as it does today: Claude Code reads the empty
`.credentials.json` as not logged in (`Not logged in · Please run /login`), and Kiro reads the
empty file as an empty database (`Not logged in`), writing its tables into it. Once you log in,
the next `prepare` seeds the state, replacing those files. Directories and files that a racing
`prepare` made first are kept. A state that can't be made or copied raises
`IdentityStateFailed` naming the identity, runtime and root, never what a file holds; no file's
contents are logged or traced.

## Conversation folders

`IdentityHomes.prepare_conversations(identity, runtime, workspace_id, role)` makes a
conversational role's folder, every directory below the state directory down to it mode 700,
`homes/<identity>/` included, with the
sources its conversation binds bind from inside it, and returns it; it never touches the
runtime's state or the old shared folders. A `workspace_id` or `role` that isn't one path segment
(`is_path_segment`), such as `../x`, `a/b` or `..`, is refused with `IdentityStateFailed`, making
nothing, as is a folder that can't be made, its message naming paths only. Directories a racing
call made first are kept, so two turns of one workspace's planner both get the folder.

`IdentityHomes.prepare_run_conversation(identity, runtime, run)` holds the run's orbit's runs,
with an exclusive `flock` on `run-holds/<orbit-id>` beside `runs/` (`find_run_hold`) that it keeps
until that orbit's last run's folder this process made is deleted or the process ends, and then
makes the run's folder the same
way, refusing a `RunKey` whose orbit, workspace or run id isn't one path segment
(`is_run_key_valid`) with `IdentityStateFailed`. `remove_run_conversation(identity, run)` deletes
the run's folder, `runs/<orbit-id>/<workspace-id>/<run-id>/` with every runtime's in it, and
`remove_run_conversations(identity, orbit_id)` that orbit's whole `runs/<orbit-id>/` folder,
leaving every other orbit's and refusing an orbit id that isn't one path segment, and
`remove_dead_run_conversations(identity)` every chat's `runs/<orbit-id>/` that no process holds,
with its hold file, each moving it
aside first as
purging does, so one that stops partway is finished by the next; a folder that isn't there is no
error, and one that can't be deleted raises `IdentityStateFailed` naming it. All of them run off
the event loop.

`enter_turn_container` calls `prepare` for every turn, then `prepare_conversations` for a turn
whose `ContainedTurn.conversation` is `"kept"` and `prepare_run_conversation`, under the agent's
id, for one whose is `"run"`, which `AgentDesk.enter_container` gives from the role; an
`IdentityStateFailed` from either fails the turn before any container starts. A second container
entered for the same run binds the same folder, with what the first left in it.

A run's folder is deleted when the run ends: `AgentRun.run` calls
`AgentDesk.remove_run_conversation` last in its `finally`, once its container is gone, whether it
completed, failed or was cancelled, and a deletion that fails is an
`orbit.habitat.cleanup_failed` event on the span current, the run's outcome as it was. As agent
ids start again at `agent-1` in each process and no run outlives a restart, the control plane's
`start`, where it prunes, deletes its own orbit's runs' folders and every dead chat's, through
each served workspace's `IdentityStates`, before it opens any session; one that fails marks its `orbit.habitat.run_conversations` span failed and
start-up goes on. None of this touches a conversational role's folder.

Purging a workspace deletes its folder, `conversations/<workspace-id>/`, with every role's and
runtime's conversations in it, and nothing else here (`find_conversations_dir`, `None` for an id
that isn't one path segment; see [Purging](../serving/purging.md)).

## Home files

Everything else a runtime reads from the home, Claude Code's settings, hooks and user
`CLAUDE.md`, every other file of `~/.kiro` and Kiro's agent configs, orbit writes fresh into
each container as its [home files](runner.md#home-files):

- Claude Code: `.claude/settings.json`, empty (`build_claude_home_files` in
  `orbit.agent.external.claude_cli`), so none of your settings or hooks comes along. Orbit
  gives the agent everything else through its flags and environment, and writes no settings file
  on the host.
- Kiro: `.kiro/agents/<name>.json`, the agent's config (`build_kiro_home_files` in
  `orbit.agent.external.kiro_agents`); and `.kiro/settings/cli.json`, holding only
  `"telemetry.enabled": false` and `"app.disableAutoupdates": true`, so your own Kiro settings
  don't come along and Kiro asks no host beyond those it needs.

The login and conversation binds land in directories the image usually lacks, `~/.claude`, `~/.kiro` and
`~/.local/share/kiro-cli`, which the OCI runtime makes owned by the container's root. The runner
gives them to the mapped user before it writes the home files, so `.claude/settings.json` and
`.kiro/agents/<name>.json` can be written beside the binds ([The runner](runner.md#home-files)).
