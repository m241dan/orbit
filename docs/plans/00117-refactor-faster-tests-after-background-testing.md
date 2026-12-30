---
type: plan
title: Faster tests after background testing requirements
status: done
date: 2026-12-29
---

# Faster tests after background testing requirements

The decisions for bringing the unit test step back down after the property-based tests and the real mutation and fuzz rounds that constant background testing added.

## Goal

The unit test step grew from about 119 s to 135–139 s once the property-based tests over untrusted input and the real round tests landed. Bring it back to about 119 s with every gate kept: 100% coverage, no limit raised, nothing skipped, and no behaviour's only test deleted.

## Decisions

1. Property-based tests are quick checks in the ordinary run, and the fuzz set is what runs them long; each slow one keeps its rule and kinds of input but drops the cost of an example: trusted package data (built-in roles and triggers, the package a loader takes) is read once, not per example; strategies keep bounded sizes and depth; one project folder is rewritten per example instead of a fresh one; and the findings folder's rules are checked on generated names and bytes in memory, with a table of real folders for the External adapter. Over raising the step's time budget: the owner wants it fast. Over deleting the slow tests: they're the only tests of untrusted input.
2. The ordinary run's example count is set in one place, the Hypothesis profile `tests/conftest.py` registers and loads (`TESTS_EXAMPLES`, 25), and no test sets `max_examples` of its own; the fuzz round's plugin, `tools/fuzz_profile.py`, which its normal runs load through `-p`, registers its own profile with `FUZZ_EXAMPLES` (100), so a fuzz round isn't held to the ordinary count. Over per-test `@settings`: they drift apart and also bind the fuzz round's runs.
3. Each round script keeps one real-tool test, a sequence of rounds on a sample project that in turn survives being killed partway, finds the planted problem and deletes the finding once it's fixed; the fakes cover the other cases. Over a real round per behaviour: each starts the same processes again.

## How it will be built

1. This one task: the profile, the cheaper property tests, the merged real rounds, the concepts in `docs/development/setup.md` and `docs/development/mutation-round.md`, and this record.
