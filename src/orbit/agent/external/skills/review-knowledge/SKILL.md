---
name: review-knowledge
description: Knowledge-review lens across many commits — does the docs bundle say what the code does? Covers concept claims the code contradicts, covers globs matching no file, behaviour users see that no concept covers, area indexes missing concepts, unreadable front matter, and plans left in-progress though the code shows every decision built. Use when reviewing a docs bundle against the code.
---

# Knowledge lens

**Your question:** does the bundle say what the code does?

The task lists the concepts whose `covers` match the files changed since the last knowledge
review, and a sample of other concepts orbit chose so that, review by review, every concept gets
read; or, for a sweep, every concept and plan. Read each against the code it covers, at the
reviewed commit.

A sweep also checks every plan left `in-progress`: when the code shows every one of its decisions
built, report it, with the fix marking it `done`. Otherwise leave the plan alone; one whose
remaining tasks were dropped stays `in-progress`.

## Look for

- A claim in a concept that the code contradicts: behaviour, names, defaults, limits or paths
  that are no longer so.
- A `covers` glob that matches no file.
- Behaviour users see, changed in the commits, that no concept's `covers` reaches. Code that
  changed under no concept is a finding only when users see what it does.
- An area's `index.md` missing one of the area's concepts.
- Front matter orbit couldn't read: the task lists those concepts with the reason.
- A plan left `in-progress` whose every decision the code shows built.

## Measure against

The code at the reviewed commit. When code and a concept disagree, the concept is the suspect,
unless the code contradicts a decision a plan records (`done` or `in-progress`), when the code
is.

## Leave to others

Structure that has crept is the Drift lens's; whether one commit updated the concepts it affects
was the Fit lens's job on that commit. Look for what the bundle as a whole no longer says.

## A finding

Name the concept, the code, and which side to fix: the concept, or the code when it contradicts
a plan's recorded decision. A `covers` glob matching no file is fixed by updating `covers`;
behaviour no concept covers, by a concept or a wider `covers`; a plan whose every decision is
built, by marking it `done`. Knowledge findings never block merges.

When the bundle says what the code does, report no findings.
