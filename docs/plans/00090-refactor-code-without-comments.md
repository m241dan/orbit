---
type: plan
title: Code without comments requirements
status: in-progress
date: 2026-12-23
---

# Code without comments requirements

The decisions and the build order agreed for this plan: the coding skills say code explains itself, then the code's comments are removed. A later plan removes the docstrings. Behaviour stays exactly as it is.

## Goal

The owner wants code that explains itself: written without comments, with a docstring only where it earns its place, and with the correct solution built instead of a shortcut and a TODO-style comment. This stage updates the coding skills and the role instructions to say so, then removes the code comments.

**Done** when the skills tell agents to write code without comments, to write a docstring only for program output or a contract the code leaves unclear, and to build the correct solution instead of a shortcut with a TODO-style comment; no skill or role instruction says otherwise; no comment of the kinds below is left; and every check passes, with coverage still at 100%.

## The rules (behaviour of agents)

1. Agents express the reason in the code itself: a precise name, a type, a named constant, a small function, or a test named for the behaviour. Code is written without comments. Over "comments are rare and explain why": the owner wants the reason carried by the code.
2. The default is a function, class, constant or module without a docstring. Write one when it is program output (a CLI command's help, a protocol type's description in the schema, a tool's description), or when it states a contract the name, types and body leave unclear: what happens on cancellation, who cleans up, which errors a caller must handle, what a port's implementations must do. Keep it to a sentence or two. The same rule holds for `/** */` blocks in the web app and `///` declaration docs in C++. Over a docstring on everything: most restate the name and types.
3. Agents build the correct solution now. When part of it is outside the task, they say so in their report (for orbit's coder, the message it finishes with), so it can become a task of its own, in place of a shortcut with a TODO, FIXME or "for now" comment. Over adding a new reporting tool: behaviour stays as it is.
4. Each rule is phrased positively, as an instruction of what to do.
5. The review lenses flag comments, docstrings that restate the code, and shortcuts left with a note: `review-style` across commits, and `review-fit` on each commit. Over leaving it to one lens: `review-style` runs only every few commits.
6. The format rules for a docstring that is written ("The …", "Whether …", an imperative, parameters in ``double backticks``, wrapping) stay, for those docstrings; the contract that holds the batch modules to them stays. Over dropping them: the docstrings that remain still need one form.
7. Module docstrings are no longer required. Existing docstrings stay in this stage; the next stage removes them.

## Where the rules are written

8. `src/orbit/agent/external/skills/`: `code-style/SKILL.md` ("Docs, comments and telemetry"), `code-style/writing.md`, `code-style/performance.md` (a measurement is written down in the plan's record or the report, not a docstring), `python/SKILL.md`, `python/docs.md`, `python/typing.md` (aliases), `python/tests.md` (test modules), `review-style/SKILL.md`, `review-fit/SKILL.md`, and `cpp/style.md`. Every other skill there, `.orbit/skills/`, and the role instructions in `src/orbit/agent/external/instructions/` are checked for the same advice and made to agree; `coder.md` gains the three rules among its code defaults.
9. The overview skill's HTML comment beside an inlined library stays: it is about the overview page, not code.
10. Tests that pin the changed text, and docs that quote it, are updated in the same task. The `review-style` question that `tests/test_built_in_roles.py` pins stays as it is.

## Which comments go, and which stay

11. Removed: `#` comments in Python under `src/`, `tests/`, `benchmarks/` and `scripts/`; `//` and non-documentation `/* */` comments in TypeScript, JavaScript and CSS under `web/`.
12. Each comment is read before it is deleted. Where it records a constraint or a surprise the code doesn't show, that is carried into a name, a type, a named constant, a test, or a contract docstring as rule 2 allows. Otherwise it is deleted. Statements stay as they are, apart from such renames and extractions.
13. Kept: directives a tool reads (`noqa`, `type: ignore`, `pragma: no cover`, `fmt: skip`/`off`/`on`, `#lizard forgives`, `biome-ignore`, `@ts-expect-error`, `@vitest-environment`, `/// <reference …>` and the like, with the reason a tool or its lint rule requires), shebangs, configuration files, shell scripts, Containerfiles, the reference config, any text inside string literals or test fixtures, and docstrings and `/** */` blocks (the next stage's). Python under `docs/overview-assets/` is outside the listed areas and stays as it is.
14. `tests/test_contracts.py`'s rule that a test sleeping for a fixed while says why stays enforced, carried by the code instead of a `# fixed wait:` comment: `tests/waiting.py` gains `pause_for(seconds, why)` (async) and `block_for(seconds, why)` (blocking), and the contract fails on any `asyncio.sleep` or `time.sleep` of a positive literal in a test module, with no comment escape. Over keeping the comment: it is the kind of comment this plan removes.
15. A contract keeps the code free of comments: `tests/test_contracts.py` fails on a Python comment in `src/`, `tests/`, `benchmarks/` or `scripts/` other than a kept directive, and a web test fails on a comment in the web app's TypeScript, JavaScript and CSS other than a kept directive or a `/** */` block. Over relying on review alone: comments would creep back.

## How it will be built

1. Write this record.
2. Update the skills and role instructions to rules 1–10, with the tests and docs that pin or quote them.
3. Replace `# fixed wait:` with `pause_for` and `block_for` in `tests/waiting.py`, convert their users, and tighten the contract (rule 14).
4. Remove the comments in `src/orbit/agent/domain`.
5. Remove the comments in `src/orbit/agent/application`, modules `a`–`k`.
6. Remove the comments in `src/orbit/agent/application`, modules `l`–`z`.
7. Remove the comments in `src/orbit/agent/external`.
8. Remove the comments in the rest of `src/orbit`, `benchmarks/` and `scripts/`.
9. Remove the comments in `tests/`' helper modules (not named `test_*.py`) and `tests/test_[a-c]*.py`.
10. Remove the comments in `tests/test_[d-l]*.py`.
11. Remove the comments in `tests/test_[m-r]*.py`.
12. Remove the comments in `tests/test_[s-z]*.py`.
13. Remove the comments in `web/`.
14. Add the contracts that keep code free of comments (rule 15), and mark this plan done.

## Out of scope

- Removing docstrings and `/** */` blocks: the next stage.
- Any change of behaviour.
