---
type: plan
title: Web feature removals requirements
status: in-progress
date: 2026-12-23
---

# Web feature removals requirements

The decisions and the build order agreed for removing three features of the web app (`web/`), from a review of an earlier commit.

## Goal

Remove three features completely, with their code, state, events, styles, tests, browser journeys, docs and shortcut listings: the Flow view's 3D drawings; the browser's own validation of batch files, which repeats what the server checks as a batch starts; and moving between panes with h, j, k and l, Enter to activate the selected pane, and the selected-pane outline. The aim is less code and fewer tests, with the behaviour, the wire protocol, stored data, the CLI's output and the configuration files as they are, except where a decision below names a change.

**Done** when the 3D drawings with the `three` dependency, the browser copy of the batch-file validation, and the pane movement with its outline are gone from code, styles, tests and docs; the 2D drawings, explorer Tab completion, j/k scrolling and the other shortcuts work as before; and every check passes, with coverage at 100%.

## How every task works

1. Read the code first: the items came from a review, so names are right where line numbers may have moved. An item that turns out wrong, saves next to nothing, or needs a behaviour change not named here is left, and the task's report says so.
2. Prefer the smallest form: delete, then reuse what exists, then write something new. Tests that pinned a removed thing go with it; behaviour that stays keeps its tests, moved if need be.
3. Each task updates the docs concepts covering the code it changes, and `docs/log.md`. `docs/plans`, older log entries and `design/` (with its screenshots) stay as history. Entries of `tests/function_names.toml` whose function goes are dropped, with `WEB_NOUN_BASELINE_SIZE` in `tests/test_contracts.py` lowered to match.

## The Flow view's 3D drawings

4. Removed: `view/flow/metro3d`, `trace3d`, `orbital3d`, `summary3d`, `space3d` and `framing` with their tests; all of `ui/flow/three/`; the 3D scene components, legends and cards and the `2D · 3D` switch in `ui/flow/FlowView.tsx`; `link/webgl.ts`; `link/frames.ts`, used only by the 3D host; `testing/three.ts`; `app/flow3d.test.tsx`; the 2D/3D dimension state, its events, the WebGL-lost note and the `v` key with its shortcut listing; the 3D styles in `app/app.css`; the 3D journeys and screen captures; `web/e2e/chunks.spec.ts`, which only checked that Three.js loaded lazily; `web/bench/flowScene.bench.ts`, `web/bench/framing.bench.ts` and the 3D cases of `web/bench/flow.bench.ts`; and the `three` and `@types/three` dependencies with their lock file entries.
5. Helpers only the 3D drawings used go too: the orbital strips in the Flow drawing state, Metro's axis end, the 3D label sizes in `labels.ts` and the 3D-only words in `words.ts`. Over keeping them: they would be dead code.
6. `AreaSize` and `ViewBox` move from `framing.ts` to a new 2D module, `web/src/view/flow/area.ts`. Over `orbital.ts`: Metro would import a type from Orbital; over `ui/flow/areaSize.ts`: nothing in `view/` imports from `ui/`.
7. The three 2D drawings (Metro, Trace, Orbital) stay exactly as they are.
8. The app stops reading the stored `orbit.flow3d` preference: a browser that kept `3d` opens the 2D drawing without an error, and the key is left in place. Over deleting the key: the preferences port has no removal, and adding one adds code for nothing.

## The browser's batch-file validation

9. The browser keeps only what it alone can explain: TOML syntax errors; `repos` naming the repository list file; reading the list; the refusal of relative paths (`view/batchStart.ts`); and the refusal of keys a batch file doesn't have, at the top and in each `[[stages]]` table. Over dropping the last: the server drops unknown fields from the wire silently, so a misspelt `handof` would start a batch without its handoff.
10. Every other check goes from `view/batchFile.ts`: required fields, types, ranges, empty names, the stage, handoff, placeholder, hub and URL rules, and the relative hub. The server's `find_spec_problems`, `check_batch` and `check_batch_path` give those messages as the batch starts.
11. The browser sends the batch file's table as the spec, with `repos` replaced by the list's entries and no defaults filled in; the server fills them.
12. The server words a command it can't read as one line per problem, `<field path>: <message>`, with the path counted from the command's own fields, such as `spec.name: Field required`. Over pydantic's raw text: it carries `payload.start_batch.`, the input echoed back, type tags and a URL; over rewording it in the browser: every client gets the readable message, from one place.
13. The dialog's ready line reads `Batch NAME: N repositories, M stages.` as today when `name` is a string, and `N repositories, M stages.` otherwise; M counts the stages when `stages` is a list, else 0.
14. Start is enabled once the file parses, the list is read, every entry is anchored and no unknown key is present. A refusal from the server shows in the dialog's alert, and the dialog stays open with the chosen files held, as today.

## Moving between panes

15. Removed: h, j, k and l between panes (`view/windows.ts`'s neighbours, `control/window-keys.ts`), the detail pane's `j` from the conversation and `k` back, and the selected-pane outline: the accent pane heads and the prompt's ring, with the classes that set them. Panes are reached by clicking them. On a held call `h` does nothing, where it moved between panes.
16. Then the selected pane (`selected`, `selectWindow` and its relatives in `state/app.ts`) and the panes' `focus: "left" | "active"` states go, with every Enter that only activated a pane.
17. With no selected pane, j and k (and the arrows) move through the conversation, the pane selected on load and the one a user sees them act on today once Enter has been pressed: the first press marks the newest entry, k at the top asks for earlier entries, Enter expands the marked entry or opens the detail pane for one to inspect, and Esc closes the detail pane when it is open, else clears the mark. Over the detail pane: it is open only some of the time; over the lists: they are side panes reached by a click. `docs/web/keys.md` says so.
18. J and K scroll the open detail pane and y copies from it, as from the conversation today; the detail pane's own activation (Tab, Enter) and its j/k go. Tab switches the tabs.
19. Clicking a task row highlights it and holds the list, as today; while it is held, j/k move the highlight, Enter edits, and a, x, f and L act; Esc lets go, back to following. Picking the row a held list highlights edits it.
20. Clicking an agent row highlights it; while one is highlighted, j/k move the highlight and c acts; Esc clears it.
21. A click in one list lets the other go, and a click on a conversation entry lets both go. A held list takes j/k before the conversation.
22. The prompt's Enter, shift+Enter and Esc act only while its field has the keyboard focus; `i` focuses it.
23. Flow's keys act whenever Flow is the centre view. Tab, shift+Tab, `t` and `u` are bound whenever nothing covers the page.
24. Kept as they are: j/k scrolling in the why, halt and usage modals and the reports page (`control/scroller.ts`, `ui/scrolling.ts`), the explorer's Tab completion and its own h/l, and every other shortcut.

## How it will be built

1. Write this record.
2. Remove the browser's copy of the batch-file validation, and word the server's refusal of a command it can't read per field (decisions 9–14).
3. Remove the 3D drawings, the dimension state and the `three` dependency, moving `AreaSize` and `ViewBox` to `view/flow/area.ts` (decisions 4–8).
4. Remove moving between panes and the selected-pane outline (decision 15).
5. Remove the selected pane and the panes' focus states, routing keys as decisions 16–24 say, and mark this record done.

## Out of scope

- Old screenshots and mockups in `design/`, and the plans and log entries that mention these features.
