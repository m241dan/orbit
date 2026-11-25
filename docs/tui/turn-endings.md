---
type: concept
title: The working row and turn rules
description: The live row showing what runs right now, and the rule that ends every turn and agent's run.
covers:
  - src/orbit/tui/working.py
  - src/orbit/tui/view/working.py
  - src/orbit/tui/view/turns.py
  - src/orbit/tui/view/rules.py
---

# The working row and turn rules

The conversation gives a clear signal while the planner or an agent is working, and when it's done.

## The working row

A muted working row, pinned below the conversation, shows what runs right now: a line for each
agent whose turn has started and not yet ended, oldest turn first, such as
`◜ agent-3 · Bash uv run pytest 0:12 · 3:40`. That's the spinner, the agent (`planner` for the
planner), its latest tool call still running, clipped to fit (`Read src/x.py (+2 running)` when
others run alongside it), how long that call has run, and how long the turn has; an agent between
tool calls shows just its turn's time (`◜ agent-3 · 3:40`). Times read `0:12`, `3:40`, or
`1:02:05` from an hour.

All shows every running agent, a role's tab only that role's agents, and the planner tab only the
planner. It shows at most three lines, then `+2 more`, isn't an entry and can't be selected, and
takes no room while nothing in the shown tab runs.

## Turn rules

Every turn, the planner's and each agent's, ends with a muted rule across the conversation's width,
under All and the agent's tab: `── done · 1m12s · ↑1.2M ↓8k ──`. It says how the turn ended
(`done`, `stopped`, `out of steps`, or `error` in red, even when the error itself was already
shown), how long it took (`42s`, `1m12s`, `1h03m`), and, when the turn reports its usage, the
tokens it read (`↑`, input including cache writes and reads) and wrote (`↓`), rounded down (`812`,
`8.4k`, `14k`, `1.2M`). An agent's rule starts with its id (`── agent-3 done · 4m10s ──`); the
planner's doesn't.

An agent's run ends in exactly one rule, with no separate exit line. When the agent exits after its
last turn's rule, that rule stays, except that a `done` rule turns `stopped` if the agent was
killed, or `crashed` in red if it crashed. When it exits with no rule since its last turn started,
say crashing mid-turn, the exit draws its own: `── agent-3 crashed · 42s ──` in red, or `stopped`
or `done` muted, timed from its last turn's start (or the agent's, if no turn started), without
tokens. It lands under All and the agent's tab, a temporary tab included.
