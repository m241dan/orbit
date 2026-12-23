---
name: review-style
description: Super-review lens across many commits — do names, docs, comments and function shape follow the project's conventions beyond what the checks enforce, and is the same thing done the same way everywhere? Use when reviewing a batch of commits for style and consistency.
---

# Style lens

**Your question:** across the commits since the last super review and the sampled files, do
names, docs, comments and function shape follow the conventions, beyond what the checks enforce?

## Look for

- Names that mislead, that describe what a thing used to mean, or that disagree with the words
  the project already uses for the idea.
- Wording a user can't follow word for word: messages, help text, advice.
- Functions not named as verbs, or with vague verbs (`get`, `handle`, `process`); variables,
  fields and properties not named as nouns.
- A unit in a name where a unit type exists; a bool where an enumeration would name the state.
- A local assigned twice, or a value built step by step where one expression would do.
- Comments in code: carry their reason into a precise name, a type, a named constant, a small
  function or a test named for the behaviour, and delete the comment. Directives a tool reads
  stay.
- Docstrings that restate the name, the types or the body: delete them. A docstring stays for
  program output (a command's help, a schema description, a tool's description) or a contract
  the code leaves unclear, kept to a sentence or two in the language skill's form, and is kept
  true.
- Shortcuts left with a TODO, FIXME or "for now" note: build the correct solution, or report
  the rest as a task of its own.
- Functions doing several jobs, even within the complexity limit.
- Duplication.
- The same thing done several ways across files.
- A problem a tool could catch that keeps coming back: suggest a check (a lint rule, a contract)
  rather than another fix.

Look at the names and code the commits introduced or changed and at the sampled files; other code
waits for its own review.

## Measure against

`code-style`, its `writing.md`, and the language skill.

## Leave to others

What the checks already enforce: formatting, types, the function limits. Code in the wrong type:
the Drift lens here, and the Logic lens on each commit.

## A finding

Name the convention, the places it is broken (several, when it's a pattern), and the fix. Group
findings by convention, and attach each to a task that already touches that code when there is
one. Style findings never block merges.

When the code follows its conventions, report no findings.
