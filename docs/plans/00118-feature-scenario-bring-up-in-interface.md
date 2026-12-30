---
type: plan
title: Scenario bring-up in the interface requirements
status: done
date: 2026-12-30
---

# Scenario bring-up in the interface requirements

The decisions for making a plan's declared interface say how hidden scenarios bring the system up and down.

## Goal

In one build, 16 of the 27 hidden scenarios tried had to be rewritten, and none found a real bug. Several failed because the plan's interface didn't say how a test brings the system up, so the scenario writer guessed: its scenarios never started the control plane, or built a part with an out-of-date signature. Make the plan say it, and the writer use it rather than guess, for any project Orbit builds.

## Decisions

1. When a plan has scenarios, `planner.md` has its **Declared interface** also say how a test brings the system under test up to the state the scenarios start from, and down again: the entry point to call, every part it needs, their order with any start step, what must be true first, the project's existing test helpers that build them, and the signatures a scenario calls. Over leaving bring-up to the writer: it guessed, and most scenarios needed rewriting.
2. A task that changes any of that updates the interface in the plan's record in the same task, as well as adding its `Interface changed:` line, and its prompt's Done says both; it's the one task besides the first and the last that touches the record. Over the `Interface changed:` line alone: the next writer would read a stale record.
3. `scenario-writer.md` has the writer bring the system up and down exactly as the interface says, checked against the code in its copy, and, when that part is missing or doesn't match the code, write no scenario that depends on a guess and say what's missing or wrong, naming the plan, in its `complete_task` summary, or in `give_up`'s reason when no scenario of the phase can be written, with no scenario code or values; a repair the same. Over guessing: a guessed bring-up fails for the scenario's own reasons, not the code's.
4. The rule's text in both instruction files names nothing of Orbit; Orbit's own case, a started control plane over the workspace host with a proven habitat and the test helpers that build them, is the example in `.orbit/skills/orbit/SKILL.md`. Over Orbit's details in the rule: the rule is for every project.

## Declared interface

This plan has no component boundary of its own, so it declares no interface and has no scenarios.

## How it will be built

1. This one task: the two instruction files, Orbit's skill, the tests pinning their texts, the [Hidden scenarios](../verification/scenarios.md) and [Plan records](../planning/plan-records.md) concepts, and this record.
