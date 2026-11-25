---
type: concept
title: Reading a skill's files
description: The read_skill tool every role has, which reads a file of a skill the agent was given, and what it refuses.
covers:
  - src/orbit/agent/domain/skills.py
  - src/orbit/agent/domain/tools.py
  - src/orbit/agent/application/skill_delivery.py
  - src/orbit/agent/application/agent_trace.py
  - src/orbit/agent/external/mcp_host.py
---

# Reading a skill's files

An agent reads the rest of its skills' files, which their `SKILL.md`s point to, with orbit's
`read_skill(skill, file)` tool, which every role has (see [Roles](../configuration/roles.md)): it
gives the text of the file at `file`, a path in the skill's folder such as `testing.md`, `SKILL.md`
included, of a skill the agent was given, whether by its role, its task or the `[[skills]]`
entries (see [Delivering skills](delivery.md)).

It's refused, in this order, to an agent given no skills (`You weren't given any skills.`), for a
skill it wasn't given (`You weren't given the skill pyton; your skills are code-style, security,
python.`), and for a file the skill doesn't have, as a path with `..` or an absolute one never is
(`code-style has no file nope.md; its files are SKILL.md, testing.md.`). Keeping agents to their
own skills keeps them out of guidance meant for other roles.

Each call's request span carries `orbit.skill.name` and `orbit.skill.file`, as asked, refused or
not, and the process span lists the files read as `orbit.agent.skill_files` (see
[Agent spans](../telemetry/agent-spans.md)).
