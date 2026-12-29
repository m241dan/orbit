---
name: lessons
description: The questions to settle before writing tests, and to check a diff against before the final check run, one for each kind of mistake Orbit's reviewers keep finding. Use when planning, writing or checking a change in Orbit.
---

# Lessons

Each lesson is a kind of mistake reviewers keep finding in this project, asked as a question, with the action that answers it. Settle them before writing the tests. Go through them again, against the whole diff, before the final check run.

1. **unhandled_failure**: for each step that waits or changes several things, what happens on refusal, failure partway, cancel, restart and a second call at once? Decide each outcome, and write a test for each that applies before writing the code.
2. **untested_wiring**: which settings and parts does the change wire in, and which test fails if one isn't wired? Give the internal parameter that carries a setting or a port no default. Write a test that a non-default value reaches the place that uses it.
3. **unhandled_failure**: what does each new hold wait for (a goal kept open, an id held to confirm, a verdict kept, a status waiting for its writer or fixer), and what if that never comes: the run is killed, cancelled or never heard, the task ends without landing, the role that would answer is disabled or missing, or the condition clears first? Name what lets go of each hold on every one of those paths, ask `read_availability` before handing work to a role and tell the owner once when no role can take it, and write a test per path that the hold is let go.
4. **missed_user**: who else reads, calls or describes each rule the change touches? Search for every reader, caller and concept, and change them with it.
5. **stale_docs**: which concepts and help does the change make untrue? Find the concepts whose `covers` match the changed files, then search `docs` and the commands' help for every name, value and example the change renames, moves or retires, a set named as an example or a protocol field added within a version (`docs/protocol/compatibility.md`) among them. Update each in the same change, and regenerate the help snapshot when a command's help changes.
6. **weak_test**: would each test fail if its behaviour broke? Break each Done behaviour in the code, watch a test fail, then put the code back.
7. **duplicate_rule**: does a function, field or value already hold this rule or fact? Search before writing one, and call it or derive from it rather than writing it again. When the change adds or uses a shared rule, search `src` and `web` for every inline copy of it and refactor them into that one piece of code in the same change. Do this only where the code is truly the same rule, one that would change everywhere at once: leave code that only looks alike apart. When the change adds a field, check that no other field already holds the fact, and derive one from the other.
8. **other**: which commit does each read or comparison use, and can a rebase, a checkout's catch-up, a restore of parked work or a fallback fix move it before it is used? Name that commit on every path: a first run, a fix, the recheck after a rebase, parked work restored onto a moved base. Write a test that moves the base between recording the commit and using it.
