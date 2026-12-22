---
type: concept
title: Resetting the planner
description: How a reset ends the planner's conversation so the next prompt starts a fresh one with its role read again, and why a runtime change needs one.
covers:
  - src/orbit/agent/application/planner.py
  - src/orbit/agent/application/conversation_seats.py
  - src/orbit/agent/domain/sessions.py
---

# Resetting the planner

The planner's conversation is kept with its session, so it carries on across restarts and session
switches. `ResetConversation` resets it, which the web app sends on `alt+n`, after you confirm
(see [Running, stopping and resetting from the web app](../web/running.md)): to pick up
a change to the planner's role, or to clear a conversation grown too long. Orbit ends the planner's
conversation, and its access to orbit, so the next prompt starts a fresh one, told the verification
steps again, and saves the session without it.

It reads `[roles.planner]` from `.orbit/config.toml` again, with the model, effort, runtime and
depth your `config.toml` sets for it (and the run's `--runtime`), so a change to the planner's
instructions, skills, tools, workspace level, web access, model, effort or depth takes effect;
other roles and settings stay as they were. If either file is invalid as it is now, aliases
included, the planner keeps its role and orbit shows the problem, but still resets the
conversation; so it does, too, if the role names a runtime no role ran on when orbit started, or a
model the aliases orbit started with don't resolve (see
[Models and their aliases](../configuration/models.md)), both of which take
restarting orbit.

Draft tasks stay on the task list, the planner tab keeps its history, and the conversation shows a
dim `── planner reset ──` rule under the planner tab and All. The reset is refused while the
planner answers (stop it with `ctrl+x` first), and before its first prompt there's nothing to
reset. The same key resets another conversational role whose tab is shown.

## A conversation from another runtime

The session keeps the planner's conversation with the runtime it ran on (see
[A role's runtime](../configuration/runtime.md)), as another runtime
couldn't carry it on. A session opened while the planner runs on another runtime than its saved
conversation's opens as usual, its conversation kept but not carried on, and a prompt to the
planner is refused: `The planner's saved conversation is from claude, and it now runs on kiro;
reset it (ctrl+n on its tab) to start one on kiro.`, the key being `alt+n` in the web app. A reset drops that conversation, and the
next prompt starts one on the planner's runtime. Another conversational role's conversation works
the same way, and each role's is its own: one whose runtime changed leaves the others carrying on
theirs.
