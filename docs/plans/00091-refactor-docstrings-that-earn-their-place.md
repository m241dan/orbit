---
type: plan
title: Docstrings that earn their place requirements
status: in-progress
date: 2026-12-23
---

# Docstrings that earn their place requirements

The decisions and the build order agreed for removing the docstrings and web documentation blocks that restate the code, the second stage after [Code without comments](00090-refactor-code-without-comments.md). Behaviour stays exactly as it is.

## Goal

Remove the docstrings that restate the code, by the rule the skills now give, in Python (`src/`, `tests/`, `benchmarks/`, `scripts/`) and the `/** */` blocks in the web app. `src/` has about 9,000 docstrings in 22,000 lines, `tests/` about 5,000 in 8,000 lines, and the web app about 4,900 blocks in 9,700 lines.

**Done** when every docstring and web documentation block left is program output or states a contract the code leaves unclear, the CLI's help and the generated protocol files are unchanged, and every check passes, with coverage still at 100%.

## What stays

1. Program output stays word for word: a CLI command's or callback's help (typer reads the command function's docstring), a protocol model's docstring that reaches `schema/protocol.schema.json` and `web/src/protocol/generated.ts` (pydantic puts a model's or enum's class docstring in its JSON Schema `description`), an MCP tool's description (the tool function's docstring, where no `description=` is passed), a pydantic model's docstring that reaches an MCP tool's input schema, and anything else read at run time. Each task finds how its area's docstrings are read before touching it.
2. A contract the name, types and body leave unclear stays, shortened to the sentence or two that state it: what happens on cancellation, who cleans up, ordering or locking a caller relies on, errors a caller must handle, what a port's implementations must do.
3. Everything else is deleted: module, constant, type-alias, private-function, class-restating-its-fields and test docstrings above all, whose names already say it. Over keeping short ones: the owner wants the code to explain itself.
4. When deleting one shows a name to be unclear, the name is improved. A rename prefers private names; a public one updates every user. Wire field names, span and attribute strings, CLI options and config keys never change.
5. Each docstring is judged by reading its function. A script may find docstrings and delete the ones judged; the judgement is the coder's.
6. A kept docstring keeps the form `python/docs.md` gives; the contract holding the batch modules to plain-English openings stays.

## Guarding program output

7. Before any docstring goes, tests pin the program output byte for byte, so a removal that changes it fails a check: every CLI command's and group's `--help`, hidden ones included, at a fixed width, against a snapshot file; and every MCP tool's name, description and input schema from `build_server`, against a snapshot file. `tests/test_schema.py` already pins the schema, and the `Web protocol types` check pins `generated.ts`. Over checking by hand: 9,000 docstrings is too many to watch. The reference configs, already pinned by their own tests, stay unchanged too.
8. `docs/overview-assets/build-reference.py`, which builds the overview's reference page from docstrings, copes with a definition that has none: it shows its signature alone, and lists a public constant without a docstring rather than leaving it out. Over leaving it: most definitions would vanish from the reference.

## How the code changes

9. A body left empty by a deletion gets `...` on its own line (coverage.py excludes a lone `...` line by default) or, for a class, `pass`. Statements stay as they are, apart from renames.
10. A concept under `docs/` (outside `plans/` and `log.md`) that says what a deleted docstring says is reworded in the same task.
11. In the web app, `web/src/protocol/generated.ts` is generated and stays as it is, and the blocks `web/src/protocol/generate.js` emits into it stay; other `/** */` blocks follow rules 1–3.

## How it will be built

1. Write this record.
2. Pin the CLI's help and the MCP tools in snapshot tests, and let `build-reference.py` cope with definitions without docstrings.
3. Remove restating docstrings in `src/orbit/protocol`.
4. In `src/orbit/cli` and `src/orbit/headless`.
5. In the rest of `src/orbit` outside `agent/` (`execution`, `client`, `tracing`, `telemetry`, `web`, `wording.py`, `profiling.py`, package `__init__`s), `benchmarks/` and `scripts/`.
6. In `src/orbit/agent/domain`, modules `a`–`c`.
7. Domain, `d`–`l`.
8. Domain, `m`–`q`.
9. Domain, `r`.
10. Domain, `s`–`z`, and the `agent` package's own modules.
11. In `src/orbit/agent/application`, modules `a`–`c`.
12. Application, `d`–`l`.
13. Application, `m`–`p`, `ports.py` included.
14. Application, `r`–`t`.
15. Application, `u`–`z`.
16. In `src/orbit/agent/external`, modules `a`–`f`.
17. External, `g`–`m`.
18. External, `n`–`r`.
19. External, `s`–`z`, and the skills' scripts.
20. In `tests/`' helper modules (not named `test_*.py`).
21. `tests/test_[a-c]*.py`.
22. `tests/test_[d-l]*.py`.
23. `tests/test_[m-r]*.py`.
24. `tests/test_[s-z]*.py`.
25. In the web app's `src/state`, `src/link`, `src/protocol` (but `generated.ts`), `src/testing` and `src/main*`.
26. In `web/src/view` outside `flow/`.
27. In `web/src/view/flow` and `web/src/ui`.
28. In `web/src/control`, `web/src/app`, `web/bench` and the browser-test directories, and mark this plan done.

## Out of scope

- Any change of behaviour, of the CLI's help, of the schema or of the generated protocol types.
- Regenerating `docs/overview.html`.
