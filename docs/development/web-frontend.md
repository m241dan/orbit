---
type: concept
title: The web app's code
description: The web app's toolchain in web/, where its code types live, Three.js loaded lazily for Flow's 3D, its generated protocol types, its scripts and checks, its Playwright browser tests, the build's chunk check and how 3D is tested, its full-stack test and screen captures, its benchmarks, and building it for orbit web.
covers:
  - web/**/*.ts
  - web/**/*.tsx
  - web/src/**/*.js
  - web/scripts/*.mjs
  - web/package.json
  - web/playwright.config.ts
  - web/playwright.stack.config.ts
  - web/playwright.screens.config.ts
  - tools/setup-worktree.sh
---

# The web app's code

The web app, which [`orbit web`](../serving/orbit-web.md) serves and relays to a control plane,
lives in `web/`, with its own `package.json` and `package-lock.json`. It is TypeScript in strict
mode (`noUncheckedIndexedAccess` and `exactOptionalPropertyTypes` too), React 19 bundled by Vite,
tested by Vitest with Testing Library under jsdom, and linted and formatted by Biome (2-space
indent, lines of at most 100, cognitive complexity at most 6). Messages render as markdown with
react-markdown, remark-gfm and rehype-highlight, the detail pane highlights code with lowlight,
and batch files are read as TOML with smol-toml.
Flow's 3D draws with Three.js (`three`, its types from `@types/three`), loaded lazily: only
`loadThreeKit` in `src/ui/flow/three/load.ts` imports it, through a dynamic `import()` of
`src/ui/flow/three/kit.ts`, so Vite puts it in a chunk of its own that the first page load
doesn't fetch, and the rest of the app imports only its types (see
[2D and 3D](../web/flow.md#2d-and-3d)).
Every dependency is pinned exactly. Its look comes from the redesign's stylesheets,
`web/src/app/orbit.css` and `alt.css`, copied verbatim from `design/web-redesign/` and left out of
Biome's checks, then `shell.css`, the columns' drawers and the nav's buttons, then `app.css`,
the rules of the app's components that those lack, on `orbit.css`'s variables (see
[The web app's shell](../web/shell.md#the-code)). No font files are bundled.
It connects to the control plane, lists the served workspaces, attaches to one picked in the
workspace picker, and shows the session's conversation (see
[Connecting the web app](../web/connection.md), [The web app's pickers](../web/pickers.md)
and [The web app's conversation](../web/conversation.md)). Beside it are the
[task list](../web/task-list.md), the [agents pane](../web/agents-pane.md) and the
[panels](../web/panels.md); [running, stopping and firing triggers](../web/running.md);
[settings](../web/settings.md); [approvals](../web/approvals.md); [reports](../web/reports.md);
[storage halts](../web/storage-halt.md); adding workspaces through the explorer and removing them;
[batches](../web/batches.md); renaming and deleting sessions in the session picker; and
[viewing a session read-only and taking it over](../web/read-only.md). Its keys are audited:
`web/src/keys-journeys.test.ts` checks that a browser journey presses each of
[the web app's keys](../web/keys.md) (see [Tagging a journey with its keys](#tagging-a-journey-with-its-keys)).

## Where the code types live

The code types are those of the `application` skill (see [Code types](code-types.md)), in
`web/src`:

- **Domain**: `src/state/`, `src/view/`, which holds the presentation rules, and other pure
  modules, such as the protocol types in `src/protocol/`.
  Wording many views share lives in `src/view/wording.ts`, ported from `orbit.wording`:
  `countNoun(count, singular, plural)` counts with an s, or with the plural given (`2 fixes`),
  `wordByCount(count, one, many)` gives a word's form for a count, noun or verb, and
  `joinInWords` joins a list in English, and `cutText(text, limit)` cuts text longer than
  `limit` characters, counted in code points, to `limit - 1` and an ellipsis. Views count and
  cut with these rather than writing their own plurals and cuts. Clock times live in `src/view/clock.ts`: `findFormat` builds one
  `Intl.DateTimeFormat` per time zone and format, `readParts` reads a time's parts by type,
  `findOffset` and `findUtc` turn a zone's wall clock to UTC and back, across changes of clocks,
  and `localTime` (`Oct 16 18:02`), `clockTime` (`18:02`) and `wordDate` (`Nov 28, 2025`) are
  the shared time words, each in an optional zone that defaults to the local one; no other
  module keeps its own formatter cache. Where a list's highlight goes when its rows change, for
  the session picker, the explorer and the batches, is `keptHighlight` in
  `src/view/keptHighlight.ts`. `src/state/app.ts` holds no module-level mutable state: what
  Flow draws of the state, and the single-entry caches that build each tab once per equal
  source, live in `src/state/flow-view.ts`; besides its caches, the only other changing variable
  in the state modules is `src/state/ids.ts`' id index, a pure memo keyed by the immutable
  arrays `findById` searches, built once per array and dropped with it.
- **Application**: the link to the control plane in `src/link/`, and the controllers in
  `src/control/`, such as the `CommandDesk` every command goes through and the workspace
  picker's `WorkspacePicking` (`src/control/picker.ts`), the session picker's `SessionPicking`
  (`src/control/sessions.ts`), the conversation's `ConversationBrowsing`
  (`src/control/conversation-keys.ts`) and its detail pane's `DetailPaneControl`
  (`src/control/detail-keys.ts`, which copies through the `Clipboard` port of
  `src/link/clipboard.ts` and scrolls through the `PaneScroller` port the pane's widget
  implements, held, as the task list's and the usage breakdown's are, in a `HeldScroller` of
  `src/control/scroller.ts`), which take the desk or the ports they need and a dispatch and
  return the `Binding`s (`src/control/bindings.ts`, beside the pure rules naming a key pressed,
  `nameKey`, telling whether focus takes typing, `isTyping`, and finding the binding a key runs,
  `findBinding`) they bind; the conversation's tab keys (`bindTabKeys` in
  `src/control/tab-keys.ts`), moving between windows (`bindWindowKeys` in `src/control/window-keys.ts`), and the app's own keys
  and when it watches the control-plane stream (`bindAppKeys` and `isWatching` in
  `src/control/app-keys.ts`), apart from either picker; which of those layers are live and in
  what order, a picker open or no session viewed shutting layers out there alone, so each
  controller checks only its own condition (`listKeyLayers` in `src/control/key-layers.ts`); and where each event received goes,
  the desk first for a command's outcome, then the state (`receiveEnvelope` in
  `src/control/received.ts`). The browser's storage and media queries are ports too: the theme
  chosen is kept through `Preferences` (`src/link/preferences.ts`, with `browserPreferences`
  over `localStorage`, storage that throws reading as empty), and the system's theme and the
  window's width are watched through `Media` (`src/link/media.ts`, with `browserMedia` over
  `matchMedia`); `App` takes each as an optional prop, as it does the `Clipboard`, and the tests
  pass `FakePreferences` and `FakeMedia`. What picking a link modal's choice does is the pure `chooseEvent`
  in `src/state/link.ts`. The page frame only wires them, running the bindings on the page's keys
  (`pressKey` in `src/app/keys.ts`) and carrying out each choice, and their scenario and table
  tests run against a fake link and dispatch without rendering React.
- **External**: the React components in `src/ui/` (with the page frame in `src/app/`), and the
  browser's WebSocket. The components spell no words of their own: every label, title,
  placeholder and line of text they show comes from the screen's module in `src/view/`
  (`ACCEPT_LABEL` and `wordTaskActions` in `src/view/tasks.ts`, `PIPELINE_LABEL` in
  `src/view/panels.ts`, `TRIGGERS_LABEL` in `src/view/triggers.ts`, …). A contract test in
  `tests/test_contracts.py` fails on a string or template literal with words in an
  `aria-label`, `title` or `placeholder` attribute, or on JSX text with words (beside
  `{…}` children, brackets, quotes and semicolons included) or a `{"…"}` child that is one
  whole string or template literal with words, in nested elements and elements given as an
  attribute's `{…}` value too, in a `src/ui/*.tsx` component other than a test. Their line icons all come from `Icon` in `src/ui/Icon.tsx`, by a name
  in its one table of paths (`ICON_PATHS`), so no component draws its own `<svg>` or keeps a path.
- **Entry**: `src/main.tsx`, which mounts `App` on the page's `#root`.

Tests sit beside the code they test, as `*.test.ts` or `*.test.tsx`, with hand-written fakes of
the ports in `src/testing/`, which coverage leaves out. The browser tests live apart, in `e2e/`
(see [Browser tests](#browser-tests)), which Vitest leaves out.

## Names

The TypeScript follows the `code-style` skill's names. A function is a verb saying what it
returns or does: a state transition says what it does to the state it takes (`stepTab`,
`seatAgent`, `askEarlier`, `openLink`, `losePlace`), and a function deriving a value says how it
gets it (`listTabs`, `findShownKey`, `readPaging`, `bindAppKeys`, `computeDelay`), never a noun
(`…Of`) or the event it handles in the past tense (`…Started`). A predicate is a question,
`is…` (`isPicking`, `isWatching`). A React component is CapWords (`Conversation`, `TabStrip`).
Variables, fields and props are nouns. The `kind` and `type` strings of the protocol's events and
the reducer's actions (`tabCycled`, `earlierAsked`) name events, not functions, and stay as they
are. Contract tests in `tests/test_contracts.py` hold the rule under `src/` and `bench/`,
outside output directories such as `node_modules/` and `dist/` and symlinked directories, which
the comment contract skips too. One
fails on a function declared (`function name(` or `const name = (`) with a name ending in `Of`,
`After`, `Started`, `Finished` or `Exited`. The other holds every module-level function, a
`function` declaration or a `const` bound to an arrow function or a function expression,
exported or not, to a name whose first camelCase word is one of the verbs in
`tests/function_names.toml`, or `is`, `has` or `can`; React components and hooks (`use…`) are
exempt. That file's `web_nouns` are the baseline of the noun names the web app's functions had
when that ratchet began, each keyed by its file, relative to `web/`, and name, as
`src/view/workspaces.ts:workspaceLabel`, so a name baselined in one file lets no function of that
name in another file through: a new noun-named function fails, and so does a baseline key no
noun-named function has any more, so the list only shrinks as functions are renamed, and
`WEB_NOUN_BASELINE_SIZE` pins its length. Either check passes a function listed in
`WEB_NAMES_KEPT`, beside the checks, keyed by its file and name like `web_nouns` and saying why
its name stays; an entry no function either check would report has any more fails. The browser
tests' helpers, in
`e2e/` and `e2e-stack/`, stay out of both.

## The protocol's types

`src/protocol/generated.ts` is generated from `schema/protocol.schema.json` with
json-schema-to-typescript, and committed. The generating is `src/protocol/generate.js`, a pure
module that takes the schema as a value and returns the file's text, dropping every schema's
`title` but a definition's, so only definitions get types, while keeping a property named `title`,
such as `VerificationChanged`'s; it is JavaScript typed with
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

`python -m orbit.protocol.schema [path]` writes to `schema/protocol.schema.json` unless given
another path; `--help` prints its usage, and an option or a second path is refused with it.

## Scripts

Run each with `npm --prefix web run <script>`:

- `dev`: Vite's dev server, proxying `/ws` and `/config.json` to an `orbit web` on
  `127.0.0.1:8433`; run it beside `orbit web` to work on the app with live reloading.
- `build`: type-checks, then builds into `src/orbit/web/assets/` (git-ignored), the
  directory `orbit web` serves, with hashed files under its `assets/` and Vite's manifest of its
  chunks in `.vite/manifest.json`; `ORBIT_WEB_OUT` names another directory.
- `lint`: `biome ci .`.
- `typecheck`: `tsc --noEmit`.
- `protocol`: regenerates `src/protocol/generated.ts`; `protocol:check` fails, saying to run
  `protocol`, when the file differs from what the schema generates.
- `test`: Vitest on at most 4 workers, failing below 100% of lines, branches, functions and
  statements in `src` (its `.ts`, `.tsx` and `.js` files), leaving out `generated.ts`,
  `src/testing/` and the tests.
- `e2e`: the browser tests, `playwright test` (see [Browser tests](#browser-tests)).
- `e2e:browser`: fetches the headless Chromium they run in, `playwright install --only-shell
  chromium`, into `web/node_modules` in Orbit's habitat, which sets
  `PLAYWRIGHT_BROWSERS_PATH=0`, and into `~/.cache/ms-playwright` elsewhere.
- `bench`: the benchmarks, `vitest bench --run --reporter=verbose` (see [Benchmarks](#benchmarks)).
- `e2e:stack`: the full-stack test, `playwright test -c playwright.stack.config.ts` (see
  [The full-stack test](#the-full-stack-test)).
- `screens`: the screen captures, `playwright test -c playwright.screens.config.ts` (see
  [Screen captures](#screen-captures)).

## Setup and checks

A fresh clone or worktree installs the packages with `npm --prefix web ci`.
`tools/setup-worktree.sh`, orbit's `[setup]` for its coders' worktrees, runs `uv sync --frozen --compile-bytecode` and compiles `src` and `tests`, as a check's container drops what it writes,
then that, then `npm --prefix web run e2e:browser`, whenever `uv.lock` or `web/package-lock.json`
changes; in Orbit's habitat each worktree downloads its own Chromium, as its setup and its checks run
in containers that share only the worktree. Orbit verifies the app with
three task checks, run when a task changes `web/` or `schema/`: `Web quick checks` (Biome, tsc and
the protocol types, side by side), `Web tests with 100% coverage` and
`Web browser tests (Playwright)`; Biome and tsc cover
`e2e/`, `e2e-stack/`, `e2e-screens/`, `bench/` and all three Playwright configs
(`playwright.config.ts`, `playwright.stack.config.ts` and `playwright.screens.config.ts`) too, and the Lizard step also holds `web/src`,
but `generated.ts`, `web/e2e` and `web/e2e-stack` to its limits (see
[Verification steps](../verification/steps.md#orbits-own-steps)). The full-stack test is no task
check but the `stack` set (see below). A `[[skills]]` entry gives agents working in `web` the
`application` skill.

## Browser tests

The browser tests are Playwright's (`@playwright/test`, pinned), in `web/e2e/`, run in headless
Chromium only. `web/playwright.config.ts` runs them on 2 workers, with no retries and `test.only`
refused, keeping a trace and a screenshot of each failure under `web/test-results/`
(git-ignored). Its `webServer` builds the app into `web/.e2e-dist/` (git-ignored, through
`ORBIT_WEB_OUT`) and serves it with `vite preview` on `127.0.0.1:4873`. `web/e2e/chunks.spec.ts`
reads that build's manifest, failing when the entry chunk, or a chunk it imports statically,
holds Three.js, or when the first page load fetches its chunk.

### Testing 3D

Flow's 3D is tested in three layers. `layoutMetro3d` has table tests of where each line's work,
review and fix run, `layoutTrace3d` of each span's block, the path and the token shares, and
`layoutOrbital3d` of each spoke's angle and reach, the lens towers, the fix arcs and the fold, as
plain data. The stage and its host (`stage.test.ts` and
`FlowScene.test.tsx` in `src/ui/flow/three/`, and `src/app/flow3d.test.tsx` through the app)
run the real Three.js code under jsdom, with the fakes of `src/testing/three.ts`: a
`FakeRenderer` in place of the WebGL renderer, which jsdom can't give a context, counting its
renders and keeping its sizes, `FakeFrames` run by hand at the times a test names, and a loader
counting its imports; the app takes them as its `three` prop, and `webgl` saying whether the
browser has WebGL. `stage.test.ts` builds a known tree, some of it shared, to see every geometry, material, texture
and label freed once when a new scene shows and when the stage goes, and the glow's texture kept
across scenes and recolours until the stage goes, and `metroScene.test.ts` draws a
tunnel in a palette of distinct colours to see each token reach its tube's or marker's material,
each marker kind's shape, the glow only on running heads, and lines of one token sharing one
material and markers of one kind one geometry; `parts.test.ts` pins the helpers the scenes share: a task label's
class by its tone and its `data-task`, a pinned label's text, title and place, and a material's
glow, opacity, see-through below 1, and side; `FlowScene.test.tsx` also sees Orbital's agent dots
pulse on each frame and stay still under reduced motion. Last, a journey in `web/e2e/flow.spec.ts` switches Metro to 3D with `v` in
Chromium, whose WebGL is real, and sees the canvas and a `#7` label, and others open Trace and
Orbital in 3D, seeing Orbital's core read `Plan · 2 tasks`.

### The scripted control plane

No `orbit web` or orbit runs: `e2e/support/controlPlane.ts` stands in for both, typed with the
generated protocol types. `ControlPlane.attach(page, served)` answers the page's `/config.json`
(`page.route`) with `{"url": "wss://orbit.test:7433/", "version": "0.0.0-test"}` and its
WebSocket (`page.routeWebSocket`), on every connection the page opens, serving the workspaces,
triggers and session transcripts `served` names. It answers as the protocol says:

- `Hello` with `Welcome`, then the `Catalog`;
- `Attach`, `ActivateSession` and `NewSession` with the session's `Snapshot`, its transcript the
  one served and `active` as the workspace lists it, then `CommandAccepted`, `ActivateSession`
  first making the session the workspace's active one and listing it so in a `Catalog`;
- `SendMessage` with `MessageSent`, then `CommandAccepted`;
- `Watch` with `AgentsChanged`, listing the agents `served` names (none by default), and
  `UsageTotals` as it starts watching the control-plane stream,
  then `CommandAccepted`, and `History` with an empty last `HistoryPage`, then `CommandAccepted`.
- `RenameSession` and `DeleteSession` by renaming or deleting the session in the workspaces it
  serves from then on, listing them again in a `Catalog`, then `CommandAccepted`;
- `AddTask`, `EditTask`, `AcceptTask`, `RemoveTask`, `FireTrigger` and `CancelAgent` with
  `CommandAccepted` alone;
- `UpdateSettings` with `SettingsChanged` and `SetPlannerDepth` with `PlannerDepthChanged`, then
  `CommandAccepted`;
- `DecideApproval` with `ApprovalDecided` and `DecideToolCall` with `ToolCallDecided`, then
  `CommandAccepted`;
- `ListReports` with `ReportsListed`, newest first, `ShowReport` with the report shown (refusing
  a report it doesn't serve), and `DeleteReport` by dropping the report, then `CommandAccepted`;
- `ResumeStorage` with `CommandRefused`, coded `storage_failed`, while the journey keeps storage
  halted (`haltStorage`, until `liftStorage`), else `CommandAccepted`;
- `ListDirectory` with the listing the journey serves for the path (refusing one it doesn't),
  `AddWorkspace` with a path by serving it and listing it in a `Catalog` (one with a URL alone
  leaves the clone to the journey, which reports it with `reportClone` and `serveClone`), and
  `RemoveWorkspace` by listing the workspaces left, each then `CommandAccepted`;
- `StartBatch`, `StopBatch` and `ResumeBatch` with the batch's `BatchChanged`, and `DeleteBatch`
  with `BatchDeleted`, then `CommandAccepted`; `finishBatch` sends `BatchFinished`;
- `TakeOwnership` with `OwnershipTaken`, the workspace viewed no longer `read_only`, listed so in
  a `Catalog`, or with `OwnershipDeclined`, then `CommandAccepted`; `offerOwnership` sends
  `OwnershipOffered`.

It records every command the page sent (`commands`, `sent(type)`, and `next(type)` to wait for
one) and the URL of each connection (`urls`), and lets a journey `push` any event, `hold` a type
of command to `accept` or `refuse` it by id, and `close` the socket with a code and reason, as
the relay would.

### Writing a journey

A journey is a test of what a user does and sees, written against roles, labels and text
(`getByRole("dialog", { name: "Workspaces" })`, `getByLabel(/^Prompt/)`), not components. It
opens the page on a control plane (`openApp` or `viewSession` in `e2e/support/journey.ts`, the
second picking the workspace `orbit` and its session `auth rework` by keys), presses keys and
clicks, pushes events, and waits on locators and expectations (`expect(...)`, `expect.poll`),
never on fixed sleeps; a journey about timers installs Playwright's clock and moves it with
`page.clock.runFor`. The journeys so far, a spec each:

- `picking`: pick a workspace and its session, by keys and by clicks;
- `sidebar`: pick a session and a workspace from the nav's lists, by clicks;
- `conversation`: render a reply as markdown and a tool call finishing in place;
- `tabs`: show a coder's message under its tab, hide thinking, and go back a tab with
  `shift+tab`, focus left where it was;
- `detail`: open the detail pane on a tool call and copy from it, and scroll it with `J`/`K`
  from the conversation;
- `prompt`: send a prompt, cleared once accepted, kept when refused, `shift+enter` doing nothing;
- `reconnecting`: reconnect from the last `seq`, and stop on a refused token;
- `windows`: reopen the pickers by key, leaving `ctrl+w`, `ctrl+t` and `ctrl+c` to the browser,
  and move among the sidebar's windows and back to the prompt with `h`/`j`/`k`/`l`;
- `tasks`: move through the task list, read why a task failed, and hide the sidebar with
  `ctrl+b`, which the browser is kept from acting on, and narrow the list by lane with `L`;
- `editing`: add a task with the keyboard, edit it by a click on the active list, accept it and
  see its refusal in the conversation, and remove it;
- `agents`: reach the agents pane and cancel an agent's work;
- `panels`: follow the verification steps, scroll a long failing output, show a merge hold in
  the task list's title until it lifts, and the review line under the agents pane;
- `usage`: read the usage, the session's total in the panel header, and the breakdown by role
  by `u` and the usage panel's button, and see the run pause;
- `running`: run, stop the run and the turn, reset the planner after cancelling once, and
  release a merge hold, without the browser acting on the keys;
- `triggers`: fire triggers by key and from the Triggers menu;
- `settings`: pick a model, tools, effort and depth by key and by click, with `ctrl+l` and
  `ctrl+o` the app's;
- `sessions`: rename and delete sessions in the session picker;
- `approvals`: allow a held call, see another frontend's decision close a consultation, and deny
  one;
- `reports`: list, show, copy and delete reports;
- `storage`: retry a storage halt, be refused, close it and see it lift;
- `read-only`: view a session read-only, make it the active one from the prompt, then take over
  the freed repository; and see a pick held back while the active session ran offered again
  once it's idle;
- `adding`: browse into a directory, show its hidden ones, go up and back, add it, and add a URL
  whose clone becomes its workspace;
- `removing`: remove a workspace keeping its sessions, and see a purge refused;
- `batches`: open a batch, stop it, stop it now after answering no once, resume it, open a
  repository's session and see its toast;
- `starting`: start a batch from a batch file and its list, and see a relative entry refused;
- `shortcuts`: open the shortcut sheet with `?`, narrow it to `ctrl+r` in its filter box, and
  close it with `esc`;
- `flow`: show Flow in place of the composer and pick its tabs by key, select a task in it,
  draw Metro's lines, Trace's Why card and Orbital's spokes, list a landed spoke's tasks, and
  open Metro, Trace and Orbital in 3D;
- `layout`: measure the nav, the conversation and the sidebar at 1440×900 in both themes, check
  the headings' bold weight and that their font stack lists `Liberation Sans` before
  `system-ui`, as `shell.css` puts it, the sidebar's drawer at 1000px and the nav's at 700px, and the theme following the system's until
  the Theme button picks one;
- `navRail`: at 1440×900 collapse the nav with `alt+b` to a 56px rail, the centre taking the
  width, and see it kept across a reload; and at 700px wide, where the nav is a drawer, see
  `alt+b` change nothing.

Each later task brings journeys for what it builds.

### Tagging a journey with its keys

Every journey is tagged with each key it presses, named as the first column of
[the web app's keys](../web/keys.md) names it, the presses of `viewSession` and the other helpers
included: `test("title", { tag: ["@key:enter", "@key:alt+w"] }, async ({ page }) => …)`. A key
Playwright presses as `Escape` or `ArrowDown` is tagged `@key:esc` or `@key:down`; keys the table
doesn't list, such as `End` in the task editor or `ctrl+w` left to the browser, and text typed,
aren't tagged. `npx playwright test --grep @key:ctrl+k` runs the journeys pressing a key.
`web/src/keys-journeys.test.ts`, a Vitest test, reads the table's keys (through
`src/testing/keys-table.ts`, which `src/view/shortcuts.test.ts` shares) and every `@key:` tag in
`web/e2e/**/*.spec.ts`, and fails naming each key of the table no journey is tagged with, and
each tag naming a key the table doesn't have, so a key added to the table fails until a journey
presses it.

### Running them

```sh
npm --prefix web run e2e:browser   # once: the headless Chromium
npm --prefix web run e2e
```

Chromium needs system libraries (libnss3, libnspr4, libgbm and others) that a fresh machine may
lack; `sudo npx --prefix web playwright install-deps chromium` lists and installs them. Without
them, the browser doesn't launch and every journey fails saying so. The container image's
`toolchain` stage installs them (see [Hosting in a container](../serving/container.md)).

### As a task check

Orbit runs the journeys as the task check `Web browser tests (Playwright)`, after
`Web tests with 100% coverage`, for every task that changes `web/` or `schema/`, so a broken
journey fails the task that broke it. A machine that checks orbit's tasks needs Chromium's
system libraries, as above.

## The full-stack test

The browser journeys stand in for orbit; the full-stack test, in `web/e2e-stack/`, runs the app
against the real thing. `web/playwright.stack.config.ts` runs it in headless Chromium on one
worker, with no retries and `test.only` refused, keeping a trace and a screenshot of a failure
under `web/test-results/stack/`. Vitest leaves `e2e-stack/` out.

Its global setup (`e2e-stack/support/stack.ts`, through `globalSetup.ts`) starts the stack in a
new temp dir, `orbit-e2e-stack-*`:

- a throwaway git repository, `project`, with one commit, and a state and a config directory,
  with a commit identity in `GIT_AUTHOR_*` and `GIT_COMMITTER_*`;
- a `claude` first on `PATH` that runs `tests/fake_claude.py` with a scenario whose every turn
  replies `Hello from the stand-in planner.` in `claude`'s stream-json shapes;
- a `config.toml` in the config directory whose `[habitats] runner` is
  `unix://<temp dir>/runner.sock`;
- a build of the app in its own assets dir (`vite build` with `ORBIT_WEB_OUT`);
- the stand-in runner, `uv run python -m tests.local_runner <temp dir>/runner.sock`: the runner's
  own server answering through `LocalRuntime` (see
  [Tests on the habitat path](habitat-path-tests.md#the-full-stack-tests-runner)), so the
  planner's turn runs the stand-in `claude` here, waited on until it says it's listening;
- `uv run orbit serve --no-usage --add <repo> --port 0` with `--state-dir` and `--config-dir`
  (and `ORBIT_STATE_DIR` and `ORBIT_CONFIG_DIR`), its URL read from its `Serving at` line, then
  waited on until `/readyz` passes;
- `uv run orbit web --connect <that URL> --token-file <config>/token --listen 127.0.0.1:0 --assets
  <dir>`, the URL the journey opens read from its `orbit web serving` line.

Each server runs in its own process group with its output in a log in the temp dir, and each
wait is bounded (90 seconds to be ready). Its global teardown (`globalTeardown.ts`) stops `orbit
web`, then `orbit serve`, then the runner, with SIGINT, kills a group still running after 15 seconds, and removes
the temp dir, pass or fail. A setup that fails stops what it started and removes the temp dir
too, failing with each started server's output; a journey that fails gets that output attached to its
report.

The journey, `e2e-stack/stack.spec.ts`, picks the workspace, starts a `New session` named `e2e`,
sends `hi` to the planner, sees `❯ hi` and the stand-in's reply, then reloads the page and picks
the session again to see the conversation come back from its Snapshot.

### Running it

```sh
npm --prefix web run e2e:browser   # once: the headless Chromium
npm --prefix web run e2e:stack
```

It needs uv and orbit's Python environment (`uv sync`), as well as Chromium's system libraries
(see [Running them](#running-them)), and takes a few seconds once those are in place.

### The `stack` set

Orbit runs it as the step `Web full-stack test (Playwright)` in the named set `stack`: the `stack` trigger runs it every 10 landings, and you can fire it by hand
(`Full-stack test`). Its failure doesn't hold merges; the `stack-report` trigger asks the
`tests-reviewer` to report what in the stack broke as findings.

## Screen captures

`npm --prefix web run screens` renders the redesigned screens beside the mockups in
`design/web-redesign/`, for comparing by eye. `web/playwright.screens.config.ts` builds and serves
the app as the browser journeys do and runs `web/e2e-screens/screens.spec.ts` in headless Chromium
at 1440×900, in the UTC time zone, on one worker with no retries. Each test serves, through
[the scripted control plane](#the-scripted-control-plane), the mockups' moment
(`e2e-screens/support/scene.ts`: the workspace `auth-service`, its session `auth rework` mid-run,
with the planner's exchange, task 8's card, agent-3's five calls (an Edit of
`src/auth/routes.py` removing 2 lines and adding 14, its result Claude Code's numbered snippet
from line 21, a Write of 41 lines, a Bash exiting with code 1 and one passing), its
`complete_task` request, the held call and the session's spend; agents running in
`billing-worker`; and the batch `bug-sweep` at 37/100, whose repositories the batch page counts
as `batch.html` does: 4 running, 55 waiting, 2 stuck and 2 failed, each opened one served with
its batch session). The page's clock runs rather than stands still, since the app times open
turns, calls and the running check from when their events reach it: it's installed paused 4m05s
before the moment (`page.clock.install` and `pauseAt`), so the Snapshot arrives then; agent-4's
review turn (`REVIEW_STARTED`) is pushed live 3m40s before the moment and its Read
(`REVIEW_READ`) 12s before, the clock fast-forwarded between them, each push checked to have
reached the working row; then the clock stops at the moment (`setFixedTime`, its timers running),
so the working rows read `4:05` for agent-3 and `0:12 · 3:40` for agent-4, the running check
`4m05s`. Every scene checks those four clock readings
once the clock stops, so a clock that stood still again, saving `0:00` and `0s`, fails it. Every scene emulates
`prefers-reduced-motion: reduce` and each screenshot stops the page's animations, so each run
saves the same images. Each test sets the theme by the stored `orbit.theme` choice, opens its
screen by the keys a user presses (or, for the panel's tabs, by clicking them), and saves it to
`design/web-redesign/screenshots/actual/` under its target's name:
`01-session-light.png`, `02-session-dark.png`, `03-inspector-dark.png`,
`04-task-editor-light.png`, `05-shortcuts-dark.png`, `06-batch-light.png`,
`07-alt-a-work-list-light.png`, `08-alt-a-reviews-tab-dark.png`, `11-flow-orbital-dark.png`,
`12-flow-metro-light.png`, `14-flow-trace-light.png`, `15-flow-trace-session-light.png`,
Flow's Trace in the Session window in the light theme, `18-3d-1-orrery.png`,
`19-3d-2-tunnel.png`, `21-3d-4-skyline.png` and `23-nav-rail-dark.png`, the session with the nav
collapsed to its rail by `alt+b`; the batch's capture shows the
toast of the batch `nightly-docs` finishing 12 of 12. Captures 07 and 08 serve the same moment with the
tasks of `alt-a-work.html` and `alt-a-reviews.html` (`WORK_SCENE`), queued as tasks: #5–#9 and
#11, with #5, #6 and #7 landed as `a77d2b1`, `3c19f0e` and `8e41c2a`, and fixes #14 (running, and
blocking by its finding) and #15 (pending) naming #7 in `fixes`; then the review tasks, on their
lens roles (`fit-reviewer`, `bugs-reviewer`, `tests-reviewer`, `logic-reviewer`,
`security-reviewer`, `performance-reviewer`) from the triggers named for their lenses: #7's six
done, its security review reporting F1 (blocking, filed as #14) and F3 (dismissed `covered by
task 12`) and its bugs review F2 (merged into #15), and its `merge-pass` done; #6's with fit done,
bugs and tests running and the other three pending; #5's six all clean with no merge pass; and a
`super-review` task pending. The four 2D Flow captures, 11, 12, 14 and 15, opened through `openFlow` by `alt+v` and the tab's key (`1`
Orbital, `2` Metro, `3` Trace), serve those tasks again (`FLOW_SCENE`) with #4 landed as
`19be4c0` and #1–#3 landed as `e09a6d2`, `b81c3f4` and `5d20e7a`, each task that ran given its
start, checks, end and tokens: #1–#3 between 09:40 and 10:12, before Live's 30-minute window, so
Live folds them into its summary, and the others between 10:20 and the moment, 10:53; agent-3 on #8 and agent-5 on #14; #8 completed, its checks ended at 10:52, and
waiting to merge while `stress` holds merges; and no held call, whose modal would cover Flow. Before each Flow capture `openFlow` pushes
`FOLLOW_AGAIN`, #14 changed to what the scene already shows it as, once the page has settled, so
the task list follows #14 again with its rows laid out, where its first follow can run before the
list is tall enough to scroll, and checks #14's row in view, so each run scrolls the list alike.
Capture 15 stores the window choice `orbit.flowWindow` as `session` before opening Trace. The three 3D captures serve the same
scene in the dark theme with `orbit.flow3d` stored as `3d`, reduced motion holding the camera
still so the frames repeat, open Orbital, Metro and Trace by their
keys, and wait for the 3D host's `data-drawn`, which it sets once the stage has rendered its first
frame. Every capture runs Chromium with `--disable-partial-raster`, since a repaint of part of a
tile, as after a tab's label changes width, can smooth a rounded corner a shade apart from a whole
one, and repainting whole tiles saves the same image. The pieces the Flow mockups show that the
client defers (Hidden scenarios, Prove and its provers, #16, ETA chips) are absent.
A capture fails only when its scene can't be reached, its data
drifts from the mockup's or a geometry check fails: the session's tool-call groups leave their
column, capture 01's panel head (`expectPanelHead`) shows other than its tabs `Work N`,
`Reviews N` and `Checks`, then only the whole spend and Run, or a 3D scene's labels leave its
drawing area (`expectInside`) or span less than 60% of its width or height together
(`expectSpread`, `LEAST_SPAN`); it never fails on other looks: the session's failed Bash line must read `exit 1` in the
error tone, the Edit's `+14` and `−2`, and the panel head the spend; in captures 01 and 23 every
tool-call group must lie inside the task card's column, its left edge right of the card's and its
right edge no further right than the card's; the inspector's diff must
number the first removed and the first added line 23; the batch's count cards must match; the
Work tab must show the pipeline row, #7's lens strip with `3 findings` and `→ fixes #14, #15`, and
no review row, and the Reviews tab the group `Review of #7` with F1 reading `filed as #14`; Orbital the `Plan` core and a
spoke labelled `#7`, Metro #7's line reaching Done and the fix branches of #14 and #15, and Trace
the sentence saying why merges are held and rows for #7 and #6, and Orbital, Metro and Trace each
`3 landed earlier`; capture 15 must show `Session` pressed, no `earlier` row and labels for #1, #2
and #3. Each 3D scene must show its
canvas, drawn, and a label: the orrery its `Plan` core and `#7`, the tunnel and the skyline `#7`;
every scene's task labels must lie inside its drawing area and spread across it, and the
skyline's rows and at least two of its time ticks inside it too.
Pieces the client doesn't draw yet are simply
absent. It is no task check, and Vitest leaves `e2e-screens/` out.

## Benchmarks

`web/bench/` holds Vitest's benchmarks of the app's hot paths, as `*.bench.ts`.
`conversation.bench.ts` times the real path of a live event of the session viewed: `reduce` in
`src/state/app.ts` receiving it, so `followEvent` runs `applyToConversation`, `markOutput`,
`keepEndedGroupsShown`, `followAnswering` and `followAgents`, on an app whose conversation is at its
cap of 3,000 entries with headers of 300 tasks, for a tool call finishing inside its expanded group
of 4; and what `ConversationWindow` in `src/ui/Conversation.tsx` derives again from those entries
on every event, without rendering: `filterTabEntries`, `nameHeadingsById`, `groupToolCalls` and
`findHeadedTask` for each entry standing alone. It then times the conversation alone,
`applyToConversation` and then `markOutput`, on a conversation filled with 5,000 entries and so held at its cap of 3,000, for a tool call starting and then finishing, a turn
ending with 5 calls open, and a new text entry; and building the conversation, from a Snapshot's
transcript of 3,000 events and of 15,000, and with a page of 500 earlier events at the cap, so
building's cost, linear in the events, shows. `taskRows.bench.ts` times `buildTaskRows` in
`src/view/tasks.ts`, which runs on every task change and task-list key, over a session of 200
reviewed tasks, each with its six lens tasks, a merge pass and a filed fix, so 1,800 tasks: for
Work's 400 rows and for all 1,800; `reviewGroups.bench.ts` times `listGroupedReviews` in
`src/view/taskTabs.ts`, which groups the Reviews tab's rows on every rebuild of the tab, over the
same session, so 200 groups of seven review tasks. `flow.bench.ts` times Flow on a task event
over the same session, its tasks timed: `drawFlow` in `src/state/flow-view.ts` on each tab, Trace's
moving state with its drawing, as `FlowBox` works them out, Orbital's drawing with its open
Landed card, and `layoutMetro3d` over Metro's map; each run hands Flow a fresh copy of the tasks,
so nothing remembered from the last build is reused. Beside them it times Live's quiet tick, as
`useClockedDrawing` in `src/ui/ticking.ts` redraws every `TRACE_TICK_MS`: on Orbital, Metro in 2D
and 3D, and Trace, the same source drawn again five seconds on, which takes `rememberTimed`'s
same-source path rather than rebuilding the filtered tasks. `flowScene.bench.ts` times Flow's 3D stage
over that session's Metro tunnel, in jsdom as the stage pins labels to the page: showing a
tunnel with one line changed, which keeps every other line, against recolouring, which draws every
part afresh. `flow.bench.ts`, `flowScene.bench.ts`, `reviewGroups.bench.ts` and `taskRows.bench.ts` build that session with `reviewedSession.ts`, and `conversation.bench.ts`, `framing.bench.ts`, `orbital.bench.ts`, `batchRepos.bench.ts` and `navLists.bench.ts` don't; `batchRepos.bench.ts` times the batch page's rows, as each render works them out: `filterRepos` in `src/view/batches.ts`, then `nameRepo` and `findBatchSession` for each row kept, over a batch of 400 repositories each served as its own workspace, the workspaces a fresh array each run, with no filter and filtered by text; `navLists.bench.ts` times `describeNavLists` in `src/view/nav.ts`, which the nav runs whenever a slice it reads changes, over a workspace of 300 sessions viewed among 40 workspaces, a few with agents running, beside 10 batches of 20 repositories each served as its own workspace; `framing.bench.ts` times `fitScene` in `src/view/flow/framing.ts`, which `ThreeStage.show` runs on every refit, over a skyline-like outline of 5,000 points, the corners of 625 blocks, with no cards and with a card covering part of the band beside it; `orbital.bench.ts` times `layOrbitalArea` in `src/view/flow/orbital.ts`, which `OrbitalDrawing` runs whenever Orbital's spokes change, as they do on every task event, over the spokes Orbital draws of sessions of 15, 60 and 150 unlanded tasks, half running and half queued, each keeping a spoke of its own, in an area of 1200×800 beside the legend's box. Each is a test that takes `bench` from its context; Vitest runs them only under
`vitest bench`, in a project of their own, so `npm run test` neither runs them nor counts them in
its coverage.

```sh
npm --prefix web run bench
```

It prints each benchmark's rate, mean and percentiles in milliseconds. Orbit runs it as the step
`Web benchmarks` in the `bench` set, beside the Python benchmarks, which the `bench` trigger runs
every 10 landings (see [Verification steps](../verification/steps.md)); it reports timings and
fails only when a benchmark throws.
