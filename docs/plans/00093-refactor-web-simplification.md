---
type: plan
title: Web simplification requirements
status: in-progress
date: 2026-12-24
---

# Web simplification requirements

The decisions and the build order agreed for simplifying the web app (`web/src`), from a review of an earlier commit, after [Web feature removals](00092-refactor-web-feature-removals.md).

## Goal

Less code and fewer tests in the web app, with its behaviour, its look, the wire protocol, stored data, the CLI's output and the configuration files as they are.

**Done** when each item below is done or the report of its task says why it stays, the web app looks and behaves as before, and every check passes, with coverage at 100%.

## How every task works

1. Read the code first: names are right where line numbers may have moved. An item that turns out wrong, saves next to nothing, or needs a behaviour change not named here is left, and the task's report says so.
2. Prefer the smallest form: delete, then reuse what exists, then write something new. A shared helper earns its place by removing more than it adds. Tests that pinned a removed or merged thing go with it; behaviour that stays keeps its tests, moved if need be.
3. Each task updates the docs concepts covering the code it changes, and `docs/log.md`. `docs/plans`, older log entries and `design/` stay as history. Entries of `tests/function_names.toml` whose function goes are dropped, with `WEB_NOUN_BASELINE_SIZE` in `tests/test_contracts.py` lowered to match.
4. The way lists keep their highlighted row stays as it is.

## Decisions

5. **Call text.** The terminal-style text built for tool calls and notices, which nothing draws, goes: `markResult`, `toolResultSummary`, `CallLine`, `toolLine`, `addReply`, `requestLine` and `callLine` in `view/toolCalls.ts`; `Entry.spinner`, `describeCall` and `describeRunning` in `state/conversation.ts`; and the `glyph` option of `showNotice`. A call entry keeps its `call`; a notice's text is its words. `clipReplyLine` and `readRequestReply` stay. Conversation tests assert the call instead of the text. Helpers left without readers go with them, and if the diff counts are still read, they are taken from `diffLines` rather than a second walk of the edits.
6. **Open-state helpers.** One "change it if it is open" helper per state (picker, sessions, batch view and start, explorer, reports, settings) replaces the closed-or-open guard repeated about 66 times in `state/app.ts`, `explorer.ts`, `batches.ts`, `reports.ts` and `settings.ts`.
7. **One confirmation.** Batch stop-now and delete, deleting a report and deleting a session use `state.confirm` (`view/confirm.ts`, `control/run-keys.ts`) with its title, message, yes-word and command, in place of their own state, events, keys and modals. Their words stay as they are. A batch confirmation closes if its batch vanishes; the confirmation sits above the pickers for keys, as a cover; a refusal shows where it does today (the batch view's note, the conversation or toast through `refusalShown`, the sessions note). Workspace removal, with three choices, and the takeover offer stay as they are.
8. **One dialog shell.** A plain `Dialog` component holds the overlay, role, `aria-modal`, title id and focus on opening that the dialog components in `ui/` repeat; one `TextDialog` replaces `WhyModal`, `SpendingModal` and `HaltModal`. Over the native `<dialog>` element: its top layer and focus handling would change behaviour.
9. **One row menu.** The task list's `RowMenu`, the nav lists' `RowMenu` and `Dropdown` become one menu component, with the same markup, classes and keys as each has today.
10. **Controllers read the state.** Controllers take `read: () => AppState` once in their dependencies, in place of a state argument on each call, so `App.tsx` and `app/nav.ts` lose their refs and memos for the latest state. `wrapClosingDrawer` maps over the actions rather than listing ten.
11. **Small ones.** `protocol/index.ts` uses `export type * from "./generated"` beside the explicit `PROTOCOL_VERSION` export; the `app/alt.css` rules no component uses go, each searched for first, class names built from parts included; the shortcut sheet's columns are laid out by CSS rather than split in code; refusal callbacks that repeat what `CommandDesk.answer` already shows go (`ignoreRefusal` stays); exports only tests use are deleted or moved into the tests.

## How it will be built

1. Write this record.
2. Remove the unused call and notice text (decision 5).
3. Add the open-state helpers (decision 6).
4. Route the batch, report and session confirmations through `state.confirm` (decision 7).
5. Share one `Dialog` shell and one `TextDialog` (decision 8).
6. Share one row menu (decision 9).
7. Give controllers `read` and drop the latest-state refs (decision 10).
8. Export the protocol types with `export type *`, drop unused `alt.css` rules, and lay out the shortcut sheet's columns by CSS (decision 11).
9. Drop repeated refusal callbacks and exports only tests use, and mark this record done (decision 11).
