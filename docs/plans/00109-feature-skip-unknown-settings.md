---
type: plan
title: Skip unknown settings requirements
status: in-progress
date: 2026-12-27
---

# Skip unknown settings requirements

The decisions for letting Orbit open a project whose `.orbit/config.toml` holds a setting, skill, role or trigger this Orbit doesn't know: it skips each, warns about it, and uses the rest. They come from the owner's design, `.orbit/uploads/2026-12-27-skip-unknown-settings.md` (uploaded as `/work/.orbit-uploads/2026-12-27-skip-unknown-settings.md`); this record stands without it.

## Goal

Today Orbit refuses the whole project file when it holds anything it doesn't know. That blocks Orbit from building itself: a task that adds a new setting to Orbit's own config lands before the running Orbit knows that setting, the running Orbit keeps its old checks, and the workspace can't open after a restart. Orbit should instead skip what it doesn't know, warn about it in the workspace, and apply everything else.

## Definition of done

- A workspace opens when its config has an unknown setting at any level, an unknown skill, an unknown role or an unknown trigger. Everything else in the file applies.
- Each skipped item gives one warning in the workspace, naming its key. It shows on every connect, and also when a landing adds it.
- `orbit config show` prints the same warnings, on stderr, and still exits with status 0.
- A known setting with a bad value is still refused, with today's message. So is a removed setting or a retired role.
- A landing that skips something and would leave the project with no task checks keeps the checks from before. A misspelled setting on an MCP server never lets a call skip the owner's approval.
- A test fails if Orbit's own `.orbit/config.toml` has anything the code being tested would skip.

## Behaviour

1. Something Orbit doesn't know is skipped with a warning (over refusing the file, today's behaviour, which blocks Orbit building itself). The cost: a misspelled setting no longer stops Orbit; it doesn't apply, and only the warning says so.
2. A known setting with a bad value is still refused, including a tool, guard, event or runtime name Orbit doesn't know (over skipping those: skipping a guard, for example, would make a trigger fire more often than asked).
3. Only the project's `.orbit/config.toml` is covered (over skipping in the machine's own `config.toml` too: tasks never change that file, and a misspelled server or habitat setting there could leave something less protected than the owner thinks). Orbit's shipped roles and triggers and the personal roles stay strict.
4. An unknown role is a `[roles.<name>]` table for a role that is neither Orbit's nor a personal one, with no `instructions` (over treating every new name as unknown: a project's own role must have instructions, so a table without them is meant for a role another version ships).
5. An unknown trigger is a `[triggers.<name>]` table for a trigger Orbit doesn't ship, with no `on`, for the same reason.
6. Removed settings and retired roles are still refused, with today's message saying what to do instead (over skipping them: Orbit knows these names).
7. `[models]`, refused today as a later version's setting, is skipped and warned about like any other unknown setting (over keeping its special case). `LATER_TABLES`, `LATER_VERSION` and `_refuse_later_settings` go.
8. The warning doesn't suggest a spelling (over suggesting one: naming the key is enough to spot a typo).
9. An unknown name in a role's `consults`, a trigger's `role` or its `when.role` is dropped with a warning naming the key and the role; an empty `consults` is fine. A trigger whose `role` or `when.role` has no name left is skipped whole, so a shipped trigger runs as shipped (over dropping only `when.role`, which would make the trigger fire for every role). Known roles are Orbit's, the personal ones and the project's own that weren't skipped.
10. An unknown skill name in a `[[skills]]` entry's `use` or in the project's `roles.<name>.skills` is dropped with a warning; an entry with no skill left is dropped. Entries' paths are checked first, on the entries as written, so an error still numbers entries as the file does, and a path that doesn't exist is still refused. A personal role's unknown skill is still refused, as is a task proposed with an unknown skill.

## Safety

11. When a key is skipped in an `[mcp.<name>]` table, or in an entry of a project role's `tools.mcp` that names that server, every call to that server waits for the owner's approval until it's fixed: Orbit sets the server's `approve = true` (over leaving `approve` as written: a misspelled `approve` would let calls run without asking, and a misspelled `tools` in a role's grant would open all the server's tools). A setting from a newer version has the same effect until Orbit is updated. The machine's file can't set `approve`, so it can't undo this.
12. Other settings that are less safe when misspelled are covered only by the warning: a role's `web`, `workspace`, `suggestions`, `timeout_minutes` and `enabled`; a trigger's `draft`, `enabled`, `guards` and filters; a check set's `holds_merges`. The role, trigger or set then works as if the setting weren't written (over holding them back, which could stop the coder or the reviews whenever a new setting lands).
13. When a landing changes the config so that something is skipped, there were task checks before and now there are none, Orbit keeps the checks from before and publishes an error naming what was skipped (over taking the empty checks, which would let later tasks land unverified). A file that removes its steps with nothing skipped works as today.

## Wording

14. The warning, the same everywhere, one per skipped item, naming its key as today's errors do (list entries counted from 1):
    `.orbit/config.toml: Orbit doesn't know verification.new_setting, so it's skipped. Check the spelling, or update Orbit if a newer version added it.`
    A skipped table is named by its key (`roles.made-up`, `triggers.made-up`); a dropped name in a list as `"<name>" in <key>`, such as `"made-up" in roles.coder.consults` or `"made-up" in skills.2.use`.
15. A held server's warning adds: `Every call to <name> waits for your approval until this is fixed.`
16. Decision 13's error: `.orbit/config.toml changed and now has no task checks, but Orbit skipped what it doesn't know, so it's still using the checks from before:` followed by each skipped item's warning on its own line, published as an `ErrorOccurred` coded `invalid`, as an unreadable config is.

## Protocol and data

17. Protocol version stays 7: warnings are the existing `Notice` events (on connect, through the startup notes, and at a landing) and the decision 13 error an existing `ErrorOccurred`, so the web app and `orbit-tui` need no change. Nothing stored changes.
18. Orbit's own `.orbit/config.toml` gets no unknown or made-up setting while this is built (the Orbit running the build still refuses them); the tests use configs they make.

## How it will be built

1. **Skip unknown settings.** `load_layered` (`orbit.agent.domain.config`) validates the project data against `_FileConfig` after the removed and retired checks, reads the `extra_forbidden` and `unexpected_keyword_argument` error locations, drops those keys and goes on with the rest. The rules live in the new Domain module `orbit.agent.domain.skipped_settings`: `find_unknown_keys`, `drop_settings` and `word_skipped`. Warnings go into the new `OrbitConfig.skipped` and into `notices`. The later-version special case goes.
2. **Hold an MCP server's calls when its settings aren't all known.** Before `merge_servers`, set `approve = true` for each server a skipped key concerns, adding `word_held_calls` to its warning.
3. **Skip unknown roles and triggers.** Skip the role and trigger tables decisions 4 and 5 describe before finding unknown keys, then drop unknown role names from `consults`, a trigger's `role` and `when.role` per decision 9.
4. **Skip unknown skills.** Replace the refusals of `check_role_skills` and `check_skill_mappings` in `_read_layered` (`orbit.agent.external.config_file`) for project skills with a Domain rule in `orbit.agent.domain.skills` that drops unknown names and warns.
5. **Warn when a landing adds one.** `ConfiguredChecks.skipped`, filled from `OrbitConfig.checks`; `_take_checks` (`orbit.agent.application.work_lane`) publishes a `Notice` for each warning not in the checks in use, and keeps the old checks per decision 13.
6. **Show it in `orbit config show`, and guard Orbit's own file.** The warnings go to stderr, with and without `--skills` and `--json`, status 0; a test asserts Orbit's own config skips nothing. This task sets this record's status to done.

## Out of scope

- The machine's own `config.toml` (decision 3).
- Applying a landed setting without a restart: roles, skills and limits still wait for the workspace to open again.
- Making a new setting work before Orbit is updated; it's skipped until then.
- Changing the designs that already add their config lines after an update.

## Deferred

- Checking it in a live session: a scratch project with `[made-up]` holding one key and a `[[skills]]` entry naming a made-up skill should open after a restart with two warnings and its checks in place; landing a task that adds an unknown setting should show its warning once, and the next task should run its checks.
