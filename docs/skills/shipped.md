---
type: concept
title: Orbit's skills
description: The 21 skills orbit ships, and the skills each built-in role's agents get.
covers:
  - src/orbit/agent/external/skills/*/SKILL.md
  - src/orbit/agent/external/skill_files.py
  - src/orbit/agent/external/instructions/roles.toml
  - src/orbit/agent/external/reference_config.py
---

# Orbit's skills

Orbit ships 21 skills, in
[`src/orbit/agent/external/skills/`](../../src/orbit/agent/external/skills/): `code-style`, the
languages `python` and `cpp`, the kinds of project `application`, `pure-library`, `io-library`,
`execution-library` and `library-api`, `security`, and the review lenses `review-fit`,
`review-bugs`, `review-tests`, `review-logic`, `review-security`, `review-performance`,
`review-style`, `review-drift`, `review-scaling` and `review-knowledge`, `prove-finding`, for
proving one review finding with a lint rule or a failing test (see
[Provers](../reviews/provers.md)), and `overview`, for writing a project's overview page (see
[The overview skill](overview.md)). They're read with the
configuration as a workspace opens; agents' instructions deliver those they're given (see
[Delivering skills](delivery.md)), and they read the skills' other files with `read_skill` (see
[Reading a skill's files](read-skill.md)).

## Roles' skills

Each role names the skills its agents get in its `skills` (see
[A role's fields](../configuration/role-fields.md)): the `planner` gets `code-style`, the `coder`
`code-style` and `security`, the `reviewer` those and the review lenses `review-fit`,
`review-bugs`, `review-tests`, `review-logic`, `review-security`, `review-performance`,
`review-style`, `review-drift` and `review-scaling`, each lens reviewer `code-style` and its own
lens (the `security-reviewer` `security` too), the `knowledge-reviewer` `code-style` and
`review-knowledge`, the `prover` `code-style` and `prove-finding`, the `lessons-writer` `code-style`, the `overview-writer` `code-style` and `overview`, the `habitat-builder`
`code-style` and `security`, the `scenario-writer` and the `arbiter` `code-style`, and the `experimenter` none. A project's `skills`
for a role replaces orbit's list whole, so it can drop a default as well as add a skill, orbit's
or its own.

The reference config shows each built-in role's list, or, for one too long for its line, how many
it holds and the command that lists them (`# skills: 11 of orbit's own; orbit config show
roles.reviewer.skills lists them`).
