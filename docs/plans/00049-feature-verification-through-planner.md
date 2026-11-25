---
type: plan
title: Verification through the planner requirements
status: done
date: 2026-11-23
---

# Verification through the planner requirements

The decisions and plan agreed for making verification optional and setting it up through the planner instead of the configurator.

## Goal

Verification steps stop being required: with none, tasks run and land unverified, and the verification panel says how to get some. Steps are set up by working with the planner, whose tasks edit `.orbit/config.toml` like any other work, and orbit picks up the checks when such a change lands. The configurator, its proposal window, ctrl+e and `--no-verify` go away.

## Behaviour

1. With no task checks, tasks run and their work lands unverified (⏩, "no verification steps configured"); there's no refusal and triggered tasks don't wait. Over keeping the gate: verification is no longer required; over a saved opt-out: a key for something that should just work.
2. With no task checks, the verification panel shows `No verification steps — work with the planner to set them up.` Over the bare `No verification steps`: no next step.
3. The startup notice reads the same: `No verification steps — work with the planner to set them up.` Over dropping it: the one startup word that says so; over the ctrl+e text: ctrl+e goes away.
4. The startup check still runs at open when task checks exist. Over removing it: it catches a broken setup early.
5. Checks are set up through the planner: its tasks edit `.orbit/config.toml` like any other work. Over the configurator: one path.

## Reload on landing

6. When a landed commit changes `.orbit/config.toml`, orbit rereads `[verification]` steps and sets, `[setup]` and `[triggers]`, and uses them from the next task on. Over reopen-only: you'd reopen after every setup; over the whole config: swapping roles mid-session is its own problem.
7. When the task checks change on landing, they run once in the background against the new base, as the startup check does, with the same "Fix failing check" draft on failure. Over not running them: a broken setup shows only on the next task.
8. Edge cases:
   1. A landed config that can't be read (bad TOML, unknown key, a removed name) → the checks in use stay; error notice `.orbit/config.toml changed but couldn't be read: <error>. Still using the checks from before.`; the next landing that reads cleanly applies.
   2. A landing changes `.orbit/config.toml` but nothing in the reloaded parts → nothing changes, no notice.
   3. A landing removes every task check → tasks run unverified again, the panel shows the no-steps message; notice `Verification steps removed: tasks land unverified.`
   4. A landing adds or changes task checks → they verify from the next task on; a verification already running finishes with the old steps; notice `Verification steps updated: <names>.`
   5. A hand edit of `.orbit/config.toml` in the user's checkout, not landed by a task → picked up when the workspace opens again, as today.
   6. A workspace that isn't a git repository (nothing lands) → changes apply only when it opens again.
   7. The task that sets up the checks → lands unverified, as there were none when it ran; the background run then checks it.
   8. A landing changes the checks while a named set's run is in progress or its merge hold is held → that run finishes; removed sets' holds are released, as accepted checks do today.
   9. `--no-verify` passed after its removal → typer's usual "No such option" error, and orbit doesn't start.
   10. A trigger with `when = { verification = "missing" }` or `"configured"` → still valid; `missing` means no task checks.

## Removals

9. `--no-verify`/`--verify` are removed. Over keeping it: one path.
10. The configurator role, its `propose_checks` tool, the proposal trial and the proposal window, the `configure-checks` and `set-up-verification` triggers, ctrl+e and its "Set up checks" entry, and the config writer go away. Over keeping any: one path.
11. The trigger when-value `verification = "off"` is removed; `configured` and `missing` stay. Over keeping "off": nothing produces it.

## Data and config

12. A configurator task saved with a session is dropped on load, with a notice. Pending proposals were never saved with sessions, so there's none to drop; logged proposal events of saved sessions are skipped when the event log is read. The protocol and session format versions are bumped. Over ignoring silently: stale state hides; over keeping the name inert: dead weight.
13. Config naming `[roles.configurator]`, the `configure-checks` or `set-up-verification` triggers, or `verification = "off"` is a config error naming the key and saying it was removed. Same reasons.

## Planner

14. The planner's instructions gain a short "Setting up verification" section carrying the configurator's essentials (one program per step with no shell, check mode, quiet output, parallelism sized to the machine, task checks versus named sets, `holds_merges`, the setup command, `set_finished` reports to lenses), pointing at the language skills' `checks.md`, which now say "the planner". Over only rewording the skills: the know-how would be lost.

## Decided for the user

15. The background run after a reload is the startup check as it is: the same "Startup check" heading, `startup-check` entry and `startup-fix` draft, over naming it apart, which needs another protocol field. A startup check still running when the steps change is cancelled and started again over the new steps, over letting it finish with steps no longer in use.
16. Unreadable landed config notice: `.orbit/config.toml changed but couldn't be read: <error>. Still using the checks from before.`
17. Config error for removed names: `<key> was removed: set up verification with the planner.`
18. Dropped saved task notice, once per session: `Dropped a configurator task saved with this session: set up verification with the planner.` Skipped logged proposal events get no notice.
19. The startup-check failure hint "press ctrl+e to reconfigure them" becomes "work with the planner to change them".
20. The reload: a Domain value `ConfiguredChecks` (task checks, sets, setup, triggers); a port `ReadChecks` in `application/ports.py` with its exception `ChecksUnreadable`, reading it from a root, wired by the CLI over `read_config` as `Agents.read_checks`; the work lane compares `.orbit/config.toml` before and after each landing and applies a change through one method, `use_checks`, shared with the accept path until that path goes.
21. Docs land with their behaviour: each task updates the README sections and the reference config it touches.

## How it will be built

1. Write this record.
2. Reload checks when a landed commit changes `.orbit/config.toml`: `ConfiguredChecks`, `ReadChecks`, `ChecksUnreadable`, `Agents.read_checks`, `use_checks`, the notices and the background startup check.
3. Run tasks without verification steps: remove the setup-first gate and the `set-up-verification` trigger; the new panel text and startup notice.
4. Remove `--no-verify`: verification always present; "off" gone from `VerificationState` and trigger validation.
5. Teach the planner to set up verification: the planner.md section; the language skills' `checks.md` reworded.
6. Remove the configurator role and ctrl+e: the role, configurator.md, the `configure-checks` trigger, the catalog entry and the key; config errors for removed names; saved configurator tasks dropped.
7. Remove check proposals and the proposal window: `propose_checks`, `ProposalTrial`, `FrontendReview`, the protocol models, the modal and the config writer; logged proposal events skipped on read; schema and format versions bumped.

## Out of scope

- Rereading roles or any config outside `[verification]`, `[setup]` and `[triggers]` mid-session.
- Picking up hand edits to `.orbit/config.toml` that no task landed, before the workspace opens again.
