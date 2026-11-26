---
type: plan
title: Bundle reading requirements
status: in-progress
date: 2026-11-26
---

# Bundle reading requirements

The decisions and plan for phase 2 of the OKF bundle (`docs/plans/00052-feature-okf-bundle.md`):
how agents find what they need in the bundle, without a search server.

## Goal

Phase 1 planned a third-party OKF MCP search server for phase 2. Evaluation (orbit reports 6 and
7) and a measurement of agents' docs reading (orbit report 8) showed it wouldn't pay off.
Agents instead grep the concepts' front matter with the tools they already have, and lens
reviewers stop reading every concept that covers a change; only the fit reviewer, whose job the
bundle is, does.

## Search

1. No MCP search server: over `@mfdaves/okf-mcp` (its index is frozen at start, natural questions
   find nothing, about 3.8 KB of tool descriptions and 125 MB per agent) and over building
   orbit's own search (report 8 measured no saving to win).
2. Phase 2 is a grep recipe in the shipped instructions plus a narrower rule on which concepts
   lens reviewers read; over building the covers-list handover now (unproven, and it may invite
   more reading) and over no phase 2 (the every-lens rule stays a risk).

## Reading

3. Only the fit reviewer reads the concepts whose `covers` include the changed code; other lenses
   read a concept only when a finding depends on what the code is meant to do. Over every lens
   reading them (a median 14 concepts per ordinary commit) and fit and bugs (bugs keeps the risk).
4. The grep recipe goes to every agent that browses: planner, coder, experimenter, lens and super
   lens reviewers, the merge-pass reviewer and the knowledge reviewer. Grep the `title:` and
   `description:` lines under `docs/` with a case-insensitive regex of 2–3 alternative words,
   read only the hits, and fall back to the indexes when nothing matches. Over planner and super
   reviewers only, and over putting it in `code-style` (that skill is about writing code).

## How it will be built

1. Write this record, and point `00052`'s decision 1 and Deferred line at it.
2. Teach agents to grep the bundle and narrow lens reading: the recipe in `planner.md`,
   `coder.md`, `experimenter.md`, `lens-reviewer.md`, `reviewer.md` and `super-lens-reviewer.md`;
   fit-only covering concepts in `lens-reviewer.md` and `review-fit`; the docs concepts; this
   record's `status: done`.

## Deferred

- A list of the concepts covering a change in lens reviewers' and merge passes' prompts, until a
  second measurement after about 10 ordinary code commits shows a saving; if built, paths
  (perhaps with descriptions), never full text.
- External bundles, until there's one to reference.
