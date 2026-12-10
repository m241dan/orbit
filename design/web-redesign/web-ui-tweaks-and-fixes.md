# Web UI tweaks and fixes

Dec 10, 2026

The web app's open fixes and tweaks, from comparing the built screenshots in `design/web-redesign/screenshots/actual/` with the mockups. Tick a row's status as it lands.

## Goal and definition of done

The web app matches its mockups, Flow stays readable in sessions with many tasks, and the planner can take an uploaded doc as input. Done means:

1. Every row under Layout and alignment and Flow drawings is fixed, and the screen captures (`design/web-redesign/screenshots/actual/`, made by the web app's screens config) are recaptured and show it.
2. Every row under To check is either fixed in the app or traced to the capture fixture and fixed there, with the cause noted in its row.
3. Flow's Live window works on every tab as Tweaks describes, with tests for the window's pure rules.
4. A text file, PDF or image attached in the web composer or the TUI reaches the planner, which plans from it, as Features describes.
5. The checks in `.orbit/config.toml` pass, and `docs/web/` describes the new behaviour.

## Phases

Work in this order; each phase lands before the next starts.

1. **Fix what's broken:** Layout and alignment, then To check. Small, independent fixes; recapture the screens at the end.
2. **Fix the Flow drawings:** the Flow drawings table, 2D then 3D. Recapture.
3. **Flow moves with time:** the Live window and Metro 2D and Trace 2D on it, then Orbital and the 3D scenes.
4. **Upload a doc to the planner:** protocol, storage, web composer, TUI attaching, planner instructions; text, PDFs and images.

Where this doc leaves a choice open, take the default it names.

## Decisions

| Question | Decision |
| --- | --- |
| Live window length | A fixed 30 minutes. |
| When a task counts as landed | At its `ended_at`; tasks keep no merged time. |
| Flow's default window | Live, kept in the browser's storage like the 2D/3D choice. |
| Upload types and size | Text (`.md`, `.txt`, `.toml`, `.json`, `.yaml`), PDFs and images (`.png`, `.jpg`, `.gif`, `.webp`) in the first build. Text at most 5 MB, PDFs at most 20 MB and 100 pages, images at most 5 MB; at most 5 files and 40 MB per message. |
| Upload cleanup | Kept until removed by hand, or when the workspace is removed with purge. |
| Uploads in the TUI | Attach from the TUI too, by file path; attached files show as chips in both. |
| Reviews tab count | Counts reviews, not review tasks. |
| Focus once the blue box goes | The focused row is highlighted, as in the mockups. |
| Collapsed left nav | An icon rail, as the Flow mockups draw it, not hidden entirely; toggled by `alt+b`, since `ctrl+b` already hides the right panel. |

## Layout and alignment

| Area | Fix | Status |
| --- | --- | --- |
| Focus | Drop the 1px blue box drawn round the whole selected window (conversation, right panel tab strip, sidebar edge); it cuts across the top bar. Show focus on the row, as the mockups do. | Done |
| Task list | Pin `Accept` to the row's right edge, so the title stops wrapping early (`Document the limit in the / API guide`). | Done |
| Working rows | Line up the time columns: `agent-3` shows one time, `agent-4` two. `agent-3` also shows no activity text. | Done |
| Agents card | Align the avatar to the first line, keep `waiting on complete_task` to two lines, and stop the card being cut off at the panel's foot. | Done |
| Pipeline counter | Set the `›` separators on the numbers' line, not between number and label. | Done |
| Batch view | Run `Open session` to the right edge like `no session yet`; keep the toast clear of the last row; highlight the batch being viewed in the sidebar; add the mockup's filter chips and repository filter. | Done |
| Shortcut sheet | Keep each section whole in one column (no orphaned `SETTINGS AND LISTS` or `AGENTS` heading) and stop the sheet clipping at the bottom. | Done |
| Task editor | Keep Effort on one row (`max` wraps; the mockup has it too) and restore `Edit task 11` with its `Draft · edited by planner` subtitle. | Done |
| Reviews tab | Drop the card-in-card nesting; open the review collapsed, and title each review task by its lens, not `Review 3c19f0e` six times. | Done |
| Sidebar | Draw workspace activity spinners whole, not as clipped arcs. | Done |
| Top bar | Restore the `Stop run` and `Triggers` labels; make the Run button stop looking disabled. | Done |
| Left nav | Let the left nav collapse to a 56px icon rail (the brand, the workspace's badge, sessions, batches, new workspace, and Reports, Theme and the connection dot at its foot, as the Flow mockups draw it), the centre taking the width, the conversation's column staying centred in it with the tool-call groups indented 36px inside it at every width. A button at the nav's top toggles it, and `alt+b` does too, anywhere no modal or picker is open, not while typing; it's web only, so the keys parity test lists it as a difference from the TUI, and the shortcut sheet and `docs/web/keys.md` name it. The rail's icons keep their tooltips and clicks; `h`/`j`/`k`/`l` skip the nav's lists while collapsed. The choice is kept in the browser's storage, like the theme. Below 760px, where the nav is already a drawer, the toggle does nothing new. | Done |

## Flow drawings

| View | Fix | Status |
| --- | --- | --- |
| Orbital 2D | Move ring labels (`MERGE PASS`, `LENSES`, `VERIFY`, `CODE`) off the #7 spoke and the fix arcs; keep the legend clear of the bottom spoke labels; strengthen the rings and fill more of the area. | Done |
| Metro 2D | Start fix branches at Code beside their label, as the mockup does, instead of a dashed box back to Draft cutting through `#14` and `#15`; keep `3 findings → 2 fixes` clear of the branch. | Done |
| Trace 2D | Stick the time axis to the waterfall's top, not below the last row; match the Why card's height to the Gates card. | Done |
| Orbital 3D | Keep ring labels off the #7 spoke (`Merg●pass`); spread `#14`, `#11` and `#15` labels round the core. | Open (capture: `#4 Add the limiter's sett…` runs past the scene's left edge) |
| Metro 3D | Spread lines between Draft and Land; stop `#11` and `#9` labels overlapping. | Done |
| Skyline 3D | Give rows fixed depth so #14 and #8 don't overlap #7's review blocks; separate the two `merges held` labels and the `#14` and `#8` row labels. | Done |

## To check: app or test data

These look wrong in the captures but may come from the capture fixture rather than the app. For each, find the cause: fix the app if it's the app, else fix the fixture so the captures show real behaviour, and note which in the row.

| Detail | Status |
| --- | --- |
| The agent's message shows in grey italics with boxed inline code, and its header (avatar, name, role, time) and the pinned task card above it are missing. | Done (app: notices by the same agent carried the speaker on; fixture: message mid-turn, card scrolled out) |
| Many task rows say `0 tok`; zero would read better left out. | Done (app: usageLabel printed zero tokens) |
| Task #9 failed but shows a grey minus icon, not the red `!`, and its reason has no `why?` link. | Done (app: unverified mapped to skipped; no why link) |
| Tasks #8 and #14 say `waiting to merge` with a running spinner, while Metro draws them running at Checks and Code; the counter says 0 verifying while Metro's chip says `checks busy`. | Done (fixture: running and verifying tasks listed waiting; app hardened) |
| The Reviews tab counts 20 (review tasks) while three reviews show. | Done (app: counted review tasks) |
| Times read `0:00` and `0s` in the working rows and the verification card. | Done (fixture: frozen clock) |
| The inspector dumps the raw tool result (`Here's the result of running cat -n…`, with `→` markers) under the diff, and the diff lost its hunk header. | Done (app: output always drawn; no hunk headers were ever made) |

## Tweaks

| Tweak | Status |
| --- | --- |
| **Flow moves with time.** A Live window for every Flow tab: running work stays big, landed work fades and folds into a summary such as `24 landed earlier`, and the view follows now. Replaces the fixed caps of 15 spokes and 30 lines. Details below. | Open |

### Flow time window

Today no view lets finished work leave. Metro places a row per Work task in task order and keeps the latest 30 by task id (`MAX_METRO_LINES`); every landed line runs to Done for good. Orbital spaces spokes evenly in task order and folds landed spokes only past 15 (`MAX_SPOKES`). Trace's axis runs from the earliest kept start to now (`MAX_TRACE_TASKS` = 30), so long sessions squash every bar, and its axis sits under the last row. Metro's 3D tunnel uses the station index for `x` though its legend says time runs left to right.

- **The window:** a `Live · Session` switch in Flow's tool row, Live the default and kept in the browser's storage like the 2D/3D choice. Live shows the last 30 minutes plus anything still open and follows now; Session shows everything, as today.
- **Age:** each task is in flight (no `ended_at`), recent (ended inside the window) or history (ended before it). In flight and recent draw as now, recent fading with age; history folds into one summary per tab that opens the Landed card. Pure rules beside the filters in `web/src/view/flow/filters.ts`, moved by the 5-second clock Trace already uses.
- **Metro 2D:** order lines by last activity, newest at the top. A landed line slides into the trunk at Done and leaves its row when it falls out of the window; history is a `24 landed earlier` stub on the trunk.
- **Metro 3D:** `x` is real time: lines leave the trunk at `started_at` and rejoin at `ended_at`, a `now` plane leads, and in Live the camera follows it. Stations become markers along each line.
- **Orbital:** spokes by start time around the dial, newest at the top, so a new task doesn't move the others. Landed spokes shorten and fade with age and fold into the landed spoke when they leave the window.
- **Trace 2D:** in Live the axis spans the window; older work is one collapsed `earlier` row. Groups sort by start time and landed groups start collapsed. The time axis sticks to the top. Gates by landing shows the window's landings plus `Show all`.
- **Trace 3D:** the skyline uses the windowed axis, the camera tracks now, and rows get fixed depth spacing.
- **Landing time:** tasks have no merged time; use `ended_at` as landing.
- **Window length (default):** a fixed 30 minutes.

## Features

| Feature | Status |
| --- | --- |
| **Upload a doc to the planner chat.** Attach a file (a spec, a design doc like this one) in the web composer and send it with a message, so the planner can read and analyse it. Today a doc reaches the planner only by committing it to git and having orbit pull it, as auto runs did. | Open |

### How it would fit

- **The flow:** uploads work in any planner chat, at every depth: the planner reads the doc and plans from it as from a long prompt, asking its depth's usual questions. The main use is the `auto` depth: attach a doc in the composer, write `Build this` (or nothing more than a definition of done), and send. There the planner asks only for the definition of done when neither the doc nor the message gives one, then works through every phase the doc lays out, as auto already does for any large goal: it proposes a phase's tasks, orbit accepts and runs them, and as each phase lands orbit wakes the planner to plan the next, until the goal meets its definition of done. Each task's prompt carries everything its coder needs, written from the doc; coders never see the doc.
- **Planner only:** uploads are input for planning. Orbit hands them to no other role, so tasks stay self-contained and coders, reviewers and checks work from the task text alone.
- **Today:** the composer sends `SendMessage`, which carries only `agent` and `text` (`schema/protocol.schema.json`). There is no attachment field, and the planner reads files only from the workspace's checkout, which is why docs went through git.
- **Getting the file to orbit:** add an optional `attachments` list to `SendMessage`, each with a name, a media type and the content (base64), so it rides the existing WebSocket and needs no new HTTP endpoint. The transcript shows the file as a chip on the user's message.
- **Where it's stored:** in the workspace's `.orbit/uploads/`, gitignored, one file per upload under a stable name (`2026-12-10-web-ui-fixes.md`). Nothing is committed, so there is no separate keep-local choice. The name stays the same for good, which auto needs: it plans a large goal in phases, waking the planner as each phase ends, and each later turn re-reads the doc by that name. The plan's record cites the upload by name too.
- **Fit with isolation:** in the habitats design agents run as their own Unix users and orbit's user owns the store, config and main checkout. `.orbit/uploads/` belongs to orbit's user; orbit gives the planner's habitat a read-only copy of the session's uploads at each turn, and no other agent user can read them.
- **Types and how the planner reads them:** text (`.md`, `.txt`, `.toml`, `.json`, `.yaml`), PDFs and images (`.png`, `.jpg`, `.gif`, `.webp`) in the first build. The planner reads each with its runtime's own read tool: Claude Code's reads text, renders PDF pages (text and figures) and shows images to the model, so orbit stores the files as they are and converts nothing. A runtime whose read tool can't take PDFs or images (check the Kiro runtime) gets, for a PDF, its text extracted beside it (`name.pdf.txt`), and for an image, a refusal naming the runtime, before the message is sent. **Limits:** text at most 5 MB, PDFs at most 20 MB and 100 pages, images at most 5 MB; at most 5 files and 40 MB per message, under the control plane's message limit (`max_message_mb`, 64 MB by default) with base64's overhead. The type is checked by content, not only the extension. The composer and the TUI refuse bigger or unknown files before sending, and the control plane checks again.
- **Attaching from the TUI:** in the TUI's prompt, `@path` (completed like the explorer's paths) or an attach key adds a file by path; the TUI reads it on its own machine, checks it against the same limits and sends it in the same `attachments` list, so a TUI connected to a remote orbit works too. Attached files show as chips above the prompt, removable before sending, and on the sent message in both frontends. **Touches:** the protocol schema and its generated types, the web composer (an attach button, drag and drop, chips), the TUI's prompt (`@path`, the attach key, chips) and its keys' docs and parity test, the control plane's message handling and the copy into the planner's workspace, the planner's instructions (plan from attached docs; write tasks that stand alone).

**Cleanup (default):** uploads stay until removed by hand, and go when their workspace is removed with purge, along with its other records.
