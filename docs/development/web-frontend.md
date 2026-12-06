---
type: concept
title: The web app's code
description: The web app's toolchain in web/, where its code types live, its generated protocol types, its scripts and checks, and building it for orbit web.
covers:
  - web/**/*.ts
  - web/**/*.tsx
  - web/src/**/*.js
  - web/scripts/*.mjs
  - web/package.json
  - tools/setup-worktree.sh
---

# The web app's code

The web app, which [`orbit web`](../serving/orbit-web.md) serves and relays to a control plane,
lives in `web/`, with its own `package.json` and `package-lock.json`. It is TypeScript in strict
mode (`noUncheckedIndexedAccess` and `exactOptionalPropertyTypes` too), React 19 bundled by Vite,
tested by Vitest with Testing Library under jsdom, and linted and formatted by Biome (2-space
indent, lines of at most 100, cognitive complexity at most 6). Messages render as markdown with
react-markdown, remark-gfm and rehype-highlight. Every dependency is pinned exactly.
For now it connects to the control plane, lists the served workspaces, attaches to one picked
in the workspace picker, and shows the session's conversation (see
[Connecting the web app](../web/connection.md), [The web app's workspace picker](../web/pickers.md)
and [The web app's conversation](../web/conversation.md)).

## Where the code types live

The code types are those of the `application` skill (see [Code types](code-types.md)), in
`web/src`:

- **Domain**: `src/state/`, `src/view/`, which holds the presentation rules ported from
  `orbit.tui.view`, and other pure modules, such as the protocol types in `src/protocol/`.
- **Application**: the link to the control plane in `src/link/`, and the controllers in
  `src/control/`, such as the `CommandDesk` every command goes through and the workspace
  picker's `WorkspacePicking` (`src/control/picker.ts`), the session picker's `SessionPicking`
  (`src/control/sessions.ts`), the conversation's `ConversationBrowsing`
  (`src/control/conversation-keys.ts`) and its detail pane's `DetailPaneControl`
  (`src/control/detail-keys.ts`, which copies through the `Clipboard` port of
  `src/link/clipboard.ts` and scrolls through the `PaneScroller` port the pane's widget
  implements), which take the desk or the ports they need and a dispatch and
  return the `Binding`s (`src/control/bindings.ts`) they bind, and the app's own keys and when it
  watches the control-plane stream (`appKeys` and `isWatching` in `src/control/app-keys.ts`),
  apart from either picker; the page frame only wires them, and their scenario tests run against
  a fake link and dispatch without rendering React.
- **External**: the React components in `src/ui/` (with the page frame in `src/app/`), and the
  browser's WebSocket.
- **Entry**: `src/main.tsx`, which mounts `App` on the page's `#root`.

Tests sit beside the code they test, as `*.test.ts` or `*.test.tsx`, with hand-written fakes of
the ports in `src/testing/`, which coverage leaves out.

## The protocol's types

`src/protocol/generated.ts` is generated from `schema/protocol.schema.json` with
json-schema-to-typescript, and committed. The generating is `src/protocol/generate.js`, a pure
module that takes the schema as a value and returns the file's text; it is JavaScript typed with
JSDoc, which tsc checks (`allowJs` and `checkJs`), so plain `node` runs it, and its table tests in
`generate.test.ts` hold it to the 100% coverage. `scripts/protocol.mjs` is only the shell that
reads the schema, calls it, and writes or checks the file. `generated.ts` exports a type named for
every message the schema defines (`Hello`, `Welcome`, `Catalog`, `Snapshot`, `CommandEnvelope`,
`EventEnvelope` and the rest) and `PROTOCOL_VERSION`, read from the schema's `x-protocol-version`,
so neither can drift from the models; `exports.test.ts` holds that every `$defs` key of the schema
is exported as an interface or a type, and that nothing else is but `ProtocolMessages` and
`PROTOCOL_VERSION`. A test in `generate.test.ts` pins the whole text `generate` makes for a small
schema, so the options it passes json-schema-to-typescript (no index signatures, double quotes)
can't change unnoticed. `src/protocol/index.ts` re-exports what the app uses. After
changing the protocol's models, regenerate the schema, then the types:

```sh
uv run python -m orbit.protocol.schema
npm --prefix web run protocol
```

## Scripts

Run each with `npm --prefix web run <script>`:

- `dev`: Vite's dev server, proxying `/ws` and `/config.json` to an `orbit web` on
  `127.0.0.1:8433`; run it beside `orbit web` to work on the app with live reloading.
- `build`: type-checks, then builds into `src/orbit/web/assets/` (git-ignored), the
  directory `orbit web` serves, with hashed files under its `assets/`; `ORBIT_WEB_OUT` names
  another directory.
- `lint`: `biome ci .`.
- `typecheck`: `tsc --noEmit`.
- `protocol`: regenerates `src/protocol/generated.ts`; `protocol:check` fails, saying to run
  `protocol`, when the file differs from what the schema generates.
- `test`: Vitest on at most 4 workers, failing below 100% of lines, branches, functions and
  statements in `src` (its `.ts`, `.tsx` and `.js` files), leaving out `generated.ts`,
  `src/testing/` and the tests.

## Setup and checks

A fresh clone or worktree installs the packages with `npm --prefix web ci`.
`tools/setup-worktree.sh`, orbit's `[setup]` for its coders' worktrees, runs `uv sync --frozen`
and then that, whenever `uv.lock` or `web/package-lock.json` changes. Orbit verifies the app with
four task checks, run when a task changes `web/` or `schema/`: `Web lint (Biome)`,
`Web types (tsc)`, `Web protocol types` and `Web tests with 100% coverage`; the Lizard step also
holds `web/src`, but `generated.ts`, to its limits (see
[Verification steps](../verification/steps.md#orbits-own-steps)). A `[[skills]]` entry gives
agents working in `web` the `application` skill.
