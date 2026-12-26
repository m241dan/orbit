---
type: plan
title: Keeping agent roles apart requirements
status: in-progress
date: 2026-12-26
---

# Keeping agent roles apart requirements

The requirements and plan for phases 1 and 2 of the design "Keeping agent roles apart" (`.orbit/uploads/2026-12-26-keeping-agent-roles-apart.md`, checked against `e9bb8d8c`), planned together with no stop between them. This record stands without the upload. `PROTOCOL_VERSION` stays at 7; nothing here changes the protocol or the session format.

## Goal

No agent can read or change another role's saved conversations, or another workspace's. Every agent already runs in its own container, so the only change is what gets mounted into it. All agents keep one shared login per runtime.

## Definition of done

- A coder's, reviewer's or other task role's container holds no saved conversation from any earlier run, and leaves none behind.
- The planner, the experimenter and any other conversational role see only their own conversations in their own workspace, and still resume them after Orbit restarts.
- Purging a workspace deletes the conversations saved for it under this design. Nothing Orbit does deletes the old shared conversations saved before it.
- The Kiro login copied for agents carries none of the owner's shell history or conversations.
- A test against a real Podman shows each of the first two, and `docs/habitats/separation.md` says what is kept from whom.
- The goal is done when what can be checked before this Orbit is updated holds and every acceptance check below passes. The new mounts take effect only once the owner updates Orbit; the live checks under "Left to check in a live session" are theirs.

## Separation

1. Roles are kept apart by what is mounted into each container, under the one identity `orbit-agent`, over separate Unix users, groups and file modes: a container can't open what isn't mounted.
2. Roles share one login per runtime, as today, over a login per role: logins and conversations are already mounted separately, so only conversations need splitting.
3. Task roles (`conversation = false`) keep nothing: no conversation folder is mounted, so their runtime writes its conversation inside the container and it goes with it, over keeping them: Orbit never resumes a task role's conversation, and its own session log still records the run. A role's `suggestions` setting makes no difference.
4. Conversational roles (`conversation = true`) keep one folder per workspace, role and runtime, `<state>/homes/orbit-agent/conversations/<workspace-id>/<role>/<runtime>/`, made private to Orbit's user (directories 700) as the identity's state is, over one folder per session: two sessions in one workspace share the planner's folder, as they are the same role. It stays under `homes`, so the runner needs no new option.
5. Login paths (Claude's `.credentials.json`; Kiro's three `data.sqlite3` files) are mounted for every turn from where they are now, `<state>/homes/orbit-agent/<runtime>/`.
6. Conversation paths are Claude's `projects` (at `.claude/projects`) and Kiro's `sessions` and `session-index` (at `.kiro/sessions`, `.kiro/session-index`), bound from the role's folder.
7. Runs in one workspace may still reach each other over their shared run network, accepted for now: hidden checks get no network, so nothing secret crosses it.
8. No startup probes and no "guarded by convention only" notice, as there is no way to run without containers.

## Data

9. Conversations saved before this lands aren't moved: each conversational role starts fresh once, with the notice Orbit already shows (`Couldn't resume the planner's conversation; starting fresh.`), over migrating them: no extra code, at the cost of earlier chat context.
10. The old shared folders `claude/projects`, `kiro/sessions` and `kiro/session-index` under `<state>/homes/orbit-agent/` are kept for analysis: no code may delete, move or change them, and no agent can reach them, as they are no longer mounted. Orbit no longer creates them either.
11. Purging a workspace deletes `<state>/homes/orbit-agent/conversations/<workspace-id>/`, in `erase` beside `remove_checkouts`, before the records go, so a failure leaves the workspace registered to purge again; an id that isn't a single path segment is refused, as `find_checkouts_dir` does; a missing folder is not an error; the login and the old shared folders are untouched.
12. Seeding Kiro's login empties the tables `history`, `conversations` and `conversations_v2`, where they exist, on the temporary copy before it replaces the target, and runs `VACUUM` so deleted rows can't be recovered from the file; `auth_kv`, `state` and every other table keep their rows. The source is never changed, and `copy_to` in `external/sqlite_backup.py` stays whole for Orbit's own backups. A database missing any of the three tables still seeds.
13. A login already seeded isn't copied again, so today's file stays as it is: no code empties it. The owner clears it by hand later, outside this plan.

## Tests and docs

14. Unit tests in `tests/test_mounts.py`, `tests/test_identity_homes.py` and `tests/test_turn_containers.py` cover both runtimes; every built-in role with `conversation = false` in `roles.toml`, the coder and the `lessons-writer` included, gets no conversation mount; the planner and experimenter get different folders, and so does the planner in two workspaces; a resumed planner turn mounts the same folder as the turn before.
15. Tests touch only made-up files in temporary folders, never a real `<state>`.
16. `tests/test_podman_real.py` starts containers from the binds Orbit chooses for a coder, a planner and an experimenter on both runtimes' layouts, with a shell in place of the runtime: a file the planner writes among its conversations is there in its next container and can't be found from the coder's or experimenter's; a task role's container can create its runtime's conversation folder itself, and one it writes there is gone from the next.
17. `docs/habitats/separation.md` says what is kept from whom and the rules for later features; `docs/habitats/identity.md`, `docs/habitats/runs.md`, `docs/habitats/mounts.md`, `docs/serving/purging.md` and the part of `docs/serving/container.md` on carrying conversations are updated, and no page says all roles share conversations.

## Decided for you

18. The kind of keeping is a `Literal` alias, `ConversationKeeping = Literal["kept", "dropped"]` in `orbit.agent.domain.mounts`, carried in `ContainedTurn.conversation` with no default, over a bool, per the project's state rules.
19. The conversation folder is made by a new port method, `IdentityStates.prepare_conversations(identity, runtime, workspace_id, role) -> str`, implemented by `IdentityHomes`, raising `IdentityStateFailed` when the workspace id or role isn't a single path segment or the folder can't be made, over making it inside `prepare`: task roles never touch it.
20. `StateLayout` splits its `binds` into `logins` and `conversations`; `directories` keeps only the login directories (Kiro's `kiro-cli-db`), so the old shared folders are no longer made.
21. The Podman tests run as the mapped user from Orbit's agent image, marked `podman` and `podman_userns` like their siblings, since the "Container tests (real Podman)" step runs both; the mapped user is what proves a task role can create its own conversation folder.
22. Each concept is updated in the task whose behaviour makes it untrue; the last task adds `separation.md` and sweeps the rest.

## How it will be built

1. Write this record.
2. Mount only a role's own conversations: `StateLayout.logins` and `.conversations`, `CONVERSATIONS_DIRECTORY`, `find_workspace_conversations(identity_root, workspace_id)`, `find_conversation_root(identity_root, workspace_id, role, runtime)`, `choose_state_binds` (logins only) and `choose_conversation_binds(conversation_root, runtime, container_home)`, `ConversationKeeping` and `find_conversation_keeping(role)` in `domain/mounts.py`; `IdentityStates.prepare_conversations`; `ContainedTurn.conversation`, set by `AgentDesk.enter_container`; `docs/habitats/identity.md`.
3. Delete conversations when a workspace is purged: `WorkspaceDeletion.remove_conversations(workspace_id)`, called in `erase`, implemented in `external/workspace_purge.py`; `docs/serving/purging.md`.
4. Leave the owner's history out of the copied Kiro login, in `_copy_database` in `external/identity_homes.py`.
5. Test the separation against a real Podman in `tests/test_podman_real.py`.
6. Document what is kept from whom in `docs/habitats/separation.md`, update the remaining pages, and set this record's status to done.

## Out of scope

- Separate Unix users, groups, a run-as rule, `orbit identity setup` and a login per role.
- A network per run.
- Proof mounts, hidden check sets and the roles that use them.
- Deleting a conversation when its session is deleted.
- Clearing the Kiro login already seeded, and anything done with the old shared conversations: the owner does those by hand.

## Left to check in a live session

- Talk to the planner, restart Orbit and talk again, on Claude and on Kiro: it carries on without `Couldn't resume the planner's conversation; starting fresh.`
- One coder task on Kiro starts and finishes with its sessions kept only in the container.
- From one run, open a port another run in the same workspace listens on, and correct whichever of the code and `docs/habitats/gateway.md` is wrong; decision 7 holds either way.
