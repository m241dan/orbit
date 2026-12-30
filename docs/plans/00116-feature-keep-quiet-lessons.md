---
type: plan
title: Keep quiet lessons requirements
status: done
date: 2026-12-29
---

# Keep quiet lessons requirements

The owner's decision that the lessons writer stops suggesting a lesson's removal for a quiet spell of findings, replacing plan 00104's 30-commit removal rule.

## Goal

A lesson stays in the project's `lessons` skill while it's true and useful, even when its kind has had no findings for a while, because a lesson that works looks the same as one nobody needs.

## Decisions

1. A lesson goes only when the list is full (eight) and a new, more useful lesson needs its place, when an automatic check now catches its mistake (the check-in-place rule, unchanged), or when it's no longer true of the code; over removing a lesson after 30 commits with no findings of its kind: a working lesson is quiet too.
2. With eight lessons, the one a new lesson replaces is still the one whose kind has had the fewest findings lately, and the suggestion says few findings may mean that lesson is working, giving the counts of its kind's findings from before and after it landed, where they exist; over replacing it on its recent count alone: the owner who accepts the draft can't tell a working lesson from an unneeded one without the counts before it landed.
3. A first run still reads the findings on the latest 50 commits, and the check rule still looks 20 commits back; over shortening the window now the removal rule's 30 commits are gone: the window serves the check rule and the new lessons as well.

## How it will be built

1. Change the lessons writer's instructions, `lessons-writer.md`, and its concept, [The lessons writer](../reviews/lessons.md), with the tests that pin its rules, and write this record.

## Out of scope

- Testing agents with and without a lesson to measure whether it works, which the owner plans for a later improvement agent.
