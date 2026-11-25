---
type: plan
title: Planner depth requirements
status: done
date: 2026-11-24
---

# Planner depth requirements

The decisions and plan agreed for letting each user choose how deep the planner's questions go.

## Goal

Different users want different things from the planner. Some want a say in every technical decision, with the whole trade space laid out. Some care about the app's behaviour but not its implementation, which is what the planner asks about today. Some care only about the top-level behaviour and want to reach a plan quickly. The planner gets a depth, technical, behaviour or product, that sets which questions it puts to the user and which it decides itself.

## Behaviour

1. The planner asks at one of three depths: `technical`, `behaviour` or `product`. Depth applies to the planner only (over every conversational role: depth means little to a role that doesn't interrogate).
2. The depth is set in config as `[roles.planner] depth` and overridden per session with a TUI picker, the pick saved with the session (over a picker only: every session would start at the built-in default; over config only: switching means editing a file and resetting).
3. With nothing set, the depth is `behaviour` (over `product`: existing users would suddenly get fewer questions).
4. Changing the depth takes effect from the next prompt. The conversation carries on, and decisions already made stand (over requiring a `ctrl+n` reset: the conversation is lost; over locking it once started: rigid).
5. Behaviour depth is exactly today's planner.
6. Technical depth asks everything behaviour depth does. It also puts to the user the architecture and placement (which modules, new code or extending existing code), data structures and libraries, how the work splits into tasks, and the test strategy, each with its trade-offs. Names of functions, modules and fields stay the planner's (over leaving out the task split and test strategy: too little; over adding names: a naming poll on every task).
7. Product depth asks only about top-level behaviour, in as many rounds as that takes, with no cap on questions (over a single round: a vague goal would be planned on a guess).
8. Product depth posts no edge-case table. The planner decides edge cases, failure handling, interactions, data and wording itself.
9. Product depth still asks about hard-to-undo choices (a stored format or migration, a wire or protocol change, a public API, a new dependency), worded in product terms: what it locks in and what changing it later costs (over deciding them silently: they're expensive to reverse).
10. Product-depth questions list options A/B/C without trade-off lines, then a recommendation (over keeping trade-off lines: slower; over a single statement of intent: hides the alternatives).
11. Product depth's summary shows at most about five "Decided for you" items, the ones the user would most likely override. The plan's record keeps every decision (over showing all: long; over none: no chance to catch what matters).

## Interactions

12. When a project replaces the planner's instructions, the depth text is still appended after them (over not applying depth to custom instructions: the picker would sometimes do nothing; over letting projects replace the depth texts: more to build).
13. When both the project's `.orbit/config.toml` and the user's `config.toml` set the planner's depth, the user's wins. This is an exception to the rule that the project file is the most specific layer (over the project winning: a team setting overrides a personal preference every session; over the user config only: no team default).

## Edge cases

14. E1: The depth changes while the planner is answering → the change is saved at once, and the planner hears it as a note with the next prompt.
15. E2: The depth changes before the first prompt → the conversation simply starts at that depth, with no note.
16. E3: The depth picked is the one already in effect → nothing happens and no note is queued.
17. E4: The depth changes twice before the next prompt → the planner hears only the latest. Changing back to the depth it last heard drops the pending note.
18. E5: The picker offers `default` (the config's depth, otherwise behaviour), then technical, behaviour, product, as the model picker offers `default` first.
19. E6: `ctrl+n` resets the planner → the session's picked depth is kept. A depth from config is read again, as other role fields are.
20. E7: The config's depth is edited mid-session while the pick is `default` → the change takes effect at the next `ctrl+n`, as other role fields do.
21. E8: The config gives an invalid depth, such as `"deep"` → it's a config error, shown as other invalid role fields are, naming the allowed values.
22. E9: A session saved before this feature is opened → its depth is `default`.
23. E10: A session saved with a depth is opened by an older orbit → refused with its usual "written by a newer orbit" message, since the session format version goes up.
24. E11: `depth` is set on a role other than the planner, or for every role in the user config's `[roles]` → it's a config error: depth applies only to the planner.
25. E12: The planner is disabled, or this orbit is read-only → the depth is still picked: a depth is picked whenever the planner's settings can be set. A read-only view of a saved session → the depth change is refused, as a settings change is.

   Amended: this first said the change was refused while the planner is disabled or the orbit is read-only, on the premise that a settings change was. `UpdateSettings` for the planner is accepted in both and refused only in a read-only view of a saved session, so the depth now follows how settings behave.

26. E13: A second TUI is connected to the same session → it sees the change at once, on the prompt's settings line.

## Decided for the user

27. The config key is `depth`, with the values `technical`, `behaviour` and `product` (over `mode`: ambiguous with Claude Code's own modes).
28. The depth picker is on `ctrl+e`, shown as "Depth" in the footer. It always targets the planner, and doesn't work while typing, where `ctrl+e` moves to the end of the line (over a letter key: the settings pickers are all `ctrl` keys).
29. The prompt's settings line under the planner always shows the depth in effect, as in `planner's model: default · depth: behaviour · new tasks' tools: read + web`. The picker labels its first option `default (product)`, naming the depth it gives (over showing it only when picked: the user would have to guess the default).
30. Each depth's instructions are a Markdown file beside `planner.md`: `planner-technical.md`, `planner-behaviour.md` and `planner-product.md`. The current depth's file is appended to the planner's instructions, which are sent fresh every turn. `planner.md` stays as it is (over rewriting `planner.md` per depth: three copies would drift).
31. A depth change queues a note for the planner. A newer change replaces a pending depth note, and changing back to the depth last heard drops it (over a note per change: E4).
32. The session's depth has its own protocol command, `SetPlannerDepth`, and event, `PlannerDepthChanged`. It's carried in the snapshot and saved in the session record's `planner_depth` field, at format version 33 (over a field on `Settings`: tasks copy the planner's settings, so depth would leak into every task).

## How it will be built

1. Write this record.
2. Give the planner a depth from the project config: the three depth files; `PlannerDepth = Literal["technical", "behaviour", "product"]` in `orbit.protocol`; `Role.depth: PlannerDepth | None`, refused on any role but the planner; the depth's text appended to the planner's instructions at launch; the README.
3. Let the user config set the planner's depth, over the project's: `[roles.planner] depth` in the user config, refused in `[roles]`; the user's value wins over the project's; the reference user config, `orbit config show` and the README.
4. Pick the planner's depth per session: the `SetPlannerDepth` command and `PlannerDepthChanged` event; the snapshot's `planner_depth`; the session record's `planner_depth` at format version 33; the change note; refusals in the modes that refuse `UpdateSettings`.
5. Show and pick the planner's depth in the TUI: the `ctrl+e` picker, the depth on the prompt's settings line, and the README's keys table.

## Out of scope

- Depth for roles other than the planner.
- Projects replacing the depth texts.
