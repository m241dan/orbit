---
type: concept
title: A role's fields
description: Every field of a [roles.<name>] table, what each sets and its default, with the smaller fields described in full.
covers:
  - src/orbit/agent/domain/roles.py
  - src/orbit/agent/domain/role_lanes.py
  - src/orbit/agent/domain/consult_limits.py
  - src/orbit/agent/domain/suggestions.py
  - src/orbit/agent/domain/known_skills.py
---

# A role's fields

A `[roles.<name>]` table, in `roles.toml`, the project's `.orbit/config.toml` or your
`config.toml`, sets these fields. A role says what it's told, what it may use, which lane runs it,
where it works, whether you talk to it, whether its work merges, whether it's enabled, whether it
may report blocking findings, how hard its agents think, what they run on and what becomes of their
suggestions:

- `instructions`: what its agents are told about their job (see
  [Role instructions](instructions.md)).
- `model`: its tasks' model, an alias such as `opus` or a full id; left out, your `config.toml`'s,
  else the CLI's (see [Models and their aliases](models.md)).
- `verify`: whether its agents' claims of being done are verified, `true` by default.
- `timeout_minutes`: how long its agents may take, in minutes, not counting time their turns spend
  waiting for memory; left out, no limit (see [Roles](roles.md)).
- `tools`: what its agents may use, a `[roles.<name>.tools]` table (see
  [What a role's agents may use](../runtimes/role-tools.md)).
- `lane`: the lane that runs the role's agents, but for the `prover`'s, which run in the review lane
  (see [Lanes](lanes.md)).
- `workspace`: where its agent works, in whichever lane runs it (see
  [Where a role works](role-workspaces.md)).
- `conversation`: whether you talk to it, as you do the planner, rather than it taking tasks (see
  [Conversational roles](conversational-roles.md)).
- `merge`: whether its finished work is committed and merged. Left out, it merges if it can,
  being verified and in a worktree (see [Rules across a role's fields](role-rules.md)).
- `enabled`: whether it runs at all (see [Disabling a role](enabled.md)).
- `blocking_findings`: whether its agents may report a finding as `blocking` with
  `report_finding` (see [Findings](../reviews/findings.md)); left out, they may report only
  `normal` ones.
- `provable`: whether a prover reproduces its agents' findings before the merge pass; left out,
  false. The shipped `bugs-reviewer`, `logic-reviewer`, `security-reviewer` and `tests-reviewer`
  set it. In a project with task checks, the findings of a commit's or a batch's review it
  reported go to a prover (see [Provers](../reviews/provers.md#when-provers-are-queued) and
  [Findings](../reviews/findings.md#proof)).
- `effort`: how hard its agents think (see [Effort](effort.md)).
- `depth`: how deep the planner's questions go: `technical`, `behaviour`, `product`,
  `auto`, at which it asks at most for the goal's definition of done, or `autonomous`, at which it asks nothing and applies its own recommendations (see
  [How deep the planner asks](../planning/depth.md)); left out, `behaviour`, and your own
  `config.toml`'s `[roles.planner] depth` wins over it. Only `[roles.planner]` may set it: on any
  other role, built in or your own, it's refused (`roles: the role 'coder' can't set depth: depth
  applies only to the planner`), and any other value is refused, listing those five.
- `runtime`: the runtime its agents run on (see [A role's runtime](runtime.md)).
- `consults`: the other conversational roles a conversational role may consult, by name; none by
  default, but the built-in `planner` consults the `experimenter` (see
  [Consultants](../planning/consultants.md)). A disabled role is left out of others' consults (so
  disabling the `experimenter` alone just takes it out), and a disabled role's own consults aren't
  checked. It's refused on a role that isn't conversational, naming a role that isn't another
  conversational role, and in a cycle (`architect` consulting the `planner` while the `planner`
  consults `architect`), naming the roles. In the project's `.orbit/config.toml`, a name that
  isn't a role at all, neither Orbit's, a personal one nor the project's own left after skipping
  (see [A project's own roles](project-roles.md#a-role-orbit-doesnt-know)), is dropped from the
  list with a warning per name, such as
  `.orbit/config.toml: Orbit doesn't know "made-up" in roles.coder.consults, so it's skipped. Check the spelling, or update Orbit if a newer version added it.`,
  and a list left empty consults no one; a personal role's is still refused. A role with
  `consults` gets the orbit tool `consult(role, message)`.
- `consult_limit_per_hour`: how many consultations it may start in a rolling hour, 6 by default;
  0 means no limit, and a negative number is refused. Past it, a consultation is held for your
  approval (see [Consultants](../planning/consultants.md)).
- `skills`: the skills its agents get, by name, orbit's own or the project's in `.orbit/skills/`
  (see [Orbit's skills](../skills/shipped.md)); none by default, but the built-in roles get those in the
  table of [Roles](roles.md). A project's list replaces a built-in role's whole, so
  `[roles.reviewer] skills = ["code-style"]` gives the reviewer just `code-style`, and `skills = []`
  none. A name that isn't a skill in a list the project's `.orbit/config.toml` sets, for a role
  built in or the project's own, enabled or not, is dropped with a warning among the workspace's
  startup notes (`.orbit/config.toml: Orbit doesn't know "pyton" in roles.coder.skills, so it's
  skipped. …`), and the role keeps the rest. Every skill a personal role names in your user config
  must be one, as must a shipped role's: a name that isn't stops the workspace from opening with a
  configuration error naming the file that set the list, the role and the name, and listing the
  skills (`roles.helper.skills names pyton, which isn't a skill; the skills are application,
  code-style, …`).
- `suggestions`: what becomes of its agents' `suggest_task` suggestions: `"queued"`, the default
  and every built-in role's but the `lessons-writer`'s, runs each in turn, replying `Queued as task 12.`; `"draft"` adds each
  as a draft task for you to accept, replying `Added as draft task 12 for the user to accept.`,
  and nothing runs until you do (see [Reviews orbit queued](../reviews/booked-reviews.md)); a
  merge pass's blocking fix is drafted first on the list and holds merges all the same (see
  [Blocking findings](../reviews/blocking-findings.md#the-fix)). Any
  other value is refused, naming the key and the two values
  (`roles.reviewer.suggestions: Input should be 'queued' or 'draft'`). It's apart from a
  trigger's `draft = true`, which drafts the trigger's own task.

Every field is optional but a new role's `instructions` (see
[A project's own roles](project-roles.md)). The reference config lists every field of every
built-in role at its shipped value (see [The reference config](reference-config.md)).
