---
type: concept
title: How deep the planner asks
description: The planner's depth, technical, behaviour, product, auto or autonomous, which sets the decisions it puts to you, set in config or picked per session.
covers:
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/domain/depth_notes.py
  - src/orbit/agent/external/instructions/planner-*.md
  - src/orbit/tui/settings_pickers.py
  - src/orbit/tui/view/settings.py
---

# How deep the planner asks

`[roles.planner] depth` sets how deep the planner's questions go, and so which decisions it puts
to you and which it makes itself. Set in your own `config.toml`, it's your preference in every
repository; set in the project's `.orbit/config.toml`, it's the team's default for anyone who
hasn't set their own, as yours wins over the project's (see
[Your machine's model, effort and runtime](../configuration/user-layer.md)):

- `technical`: everything `behaviour` asks, and the technical decisions too, each as a question
  with its options and their trade-offs: the architecture and where code goes, data structures
  and libraries, how the work splits into tasks, and the test strategy. Names of functions,
  modules and fields stay the planner's.
- `behaviour`, the default: what's built and how it behaves, edge cases and outcomes, as
  [How the planner plans](how-the-planner-plans.md) describes, with the implementation left to
  the planner.
- `product`: only the top-level behaviour, what you can do and see and what's in scope, in as many
  rounds as that takes, with no edge-case table. It still asks about choices that are hard to
  undo, such as a stored format, a protocol change, a public API or a new dependency, in terms of
  what each locks in and what changing it later would cost; its questions list their options
  without trade-offs, then its recommendation, and Decided for you shows only the few decisions
  you'd most likely override.
- `auto`: at most one question, the goal's definition of done, when your first message doesn't
  say how you'll tell it's done; then nothing more, and it proposes in the same turn, in phases
  for a large goal (see [The auto depth](auto-depth.md)). The depth picker offers it.
- `autonomous`: nothing at all. It's for orbit's own headless runs, where no one answers: the
  planner asks no questions and waits for no confirmation, settles each decision it would have
  asked with the option it would recommend, preferring the least destructive, and proposes the
  tasks in the same turn without posting the requirements first, closing with one line listing
  the decisions it made. It bypasses no refusal or limit: what can't be done without you, it says
  so in that closing line rather than guess. The TUI's depth picker doesn't offer it.

Depth is the planner's alone: `depth` on any other role, or for every role in your `config.toml`'s
`[roles]`, is a configuration error (`the role 'architect' can't set depth: depth applies only to
the planner`), and so is a value other than the five, shown as other invalid role fields are.

Each depth's text is a Markdown file shipped beside the planner's instructions
(`planner-technical.md`, `planner-behaviour.md`, `planner-product.md`,
`planner-auto.md` and `planner-autonomous.md`), and the planner is told
the one in effect after its instructions, its skills and its catalogue on every turn, even when
`[roles.planner] instructions` are the project's own. A change to `depth`, in either file, takes
effect at the next `ctrl+n`, as other changes to the planner's role do (see
[Resetting the planner](resetting.md)).

## Picking a depth for the session

A session can pick its own depth over the config's with `ctrl+e`, on any tab: the picker opens on
the session's pick and offers `default` first, which goes back to the config's depth and names the
depth it gives, as in `default (behaviour)`, then `technical`, `behaviour`, `product` and `auto` (the
protocol's `SetPlannerDepth`, none for `default`). It leaves `autonomous` out: a session set to it
over the protocol shows it by name on the planner's settings line, and the picker opens on no
option. The pick is saved with the session, so opening
it again asks at that depth; a `ctrl+n` keeps it. A session saved before depths were picked opens
at `default`. Under the prompt, the planner's settings line always shows the depth in effect, after
its effort, as in `planner's model: default · effort: high · depth: behaviour · new tasks' tools:
read + web`; another conversational role's shows none. A pick shows there once the backend
confirms it, in every TUI on the session, and a refused one is shown as a refused settings change
is.

A new depth takes effect from the next prompt: the conversation carries on, and the decisions
already made stand. Once the planner has had a prompt, the next one tells it of the change first,
such as "The user changed your depth from behaviour to product: from now on, ask as the Depth
section of your instructions says. Decisions already made stand.", one note from the depth it was
last prompted at to the latest, and none if you change back to that depth or pick the one already
in effect. This holds across a restart or a switch back to a session too, as a conversation opened
again remembers the depth it was last prompted at; a conversation that starts fresh, as when a
session is opened with no conversation saved, when a saved one can't be resumed, or after a
`ctrl+n`, hears no such note, as its instructions name its depth. The session saves which depth
the planner last heard and which of its notes is the pending one, so restoring and dropping it
don't depend on the note's wording (see [What a session holds](../sessions/what-a-session-holds.md)).

A depth is picked whenever the planner's settings can be set: also while the planner is disabled,
and in a read-only orbit, but not in a read-only view of another session.

The [planner depth plan](../plans/00050-feature-planner-depth.md) records the requirements.
