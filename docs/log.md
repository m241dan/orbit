# Log

## 2026-12-06

- [The web app's code](development/web-frontend.md): `web/src/view/tabs.ts` imports `without` from `web/src/view/turns.ts` instead of keeping its own copy, and a table test in `web/src/state/app.test.ts` pins `isPicking`, the one rule every key set and `isWatching` use for whether a picker is open, for neither, either and both pickers. Behaviour is unchanged.
- [The web app's code](development/web-frontend.md), [verification steps](verification/steps.md), [`.orbit/config.toml`](configuration/project-config.md) and [the reference config](configuration/reference-config.md): the web app has Vitest benchmarks, `npm --prefix web run bench` (`web/bench/conversation.bench.ts`), timing `conversationAfter` then `markOutput` on a conversation of 5,000 entries for a tool call starting and finishing, a turn ending with 5 calls open, and a new text entry. Orbit runs them as the step `Web benchmarks` in the `bench` set beside the Python benchmarks; `npm run test` leaves them out. Behaviour is unchanged.
- [The web app's code](development/web-frontend.md), [verification steps](verification/steps.md), [`.orbit/config.toml`](configuration/project-config.md) and [the reference config](configuration/reference-config.md): orbit's browser journeys, `Web browser tests (Playwright)`, are a task check for changes under `web/` or `schema/`, after `Web tests with 100% coverage`, now that Chromium's system libraries are on the checking machine; the `browser` set and its `browser` and `browser-report` triggers are gone. The web frontend plan records the decision.
- [Hosting in a container](serving/container.md), [Orbit on your own image](serving/own-image.md) and [the web app's code](development/web-frontend.md): the image's `toolchain` stage also installs the system libraries Playwright's headless Chromium needs, for the web app's browser tests, with `npm exec --yes -- playwright@1.65.2 install-deps chromium`, cleaning apt's lists and npm's cache in the same layer; the browser itself stays in each user's `~/.cache/ms-playwright`. A test in `tests/test_deploy.py` holds that version equal to the `@playwright/test` `web/package.json` pins. A developer image of your own needs the libraries too for orbit's browser checks: `npx -y playwright@<version> install-deps chromium` as root, or with `sudo` on a running container.
- [The web app's keys](web/keys.md): which binding runs while typing is written once, as `worksWhileTyping` in `web/src/view/footer.ts`, which both `findBinding` (`web/src/app/keys.ts`) and `footerKeys` call, so the footer can't drift from the keys that run. A table test in `web/src/view/footer.test.ts` pins it. Behaviour is unchanged.
- [The web app's keys](web/keys.md): the footer no longer keeps hiding the keys that don't work while typing after the session picker's name box closes on `esc` or `enter`: an input removed while focused fires no `focusout`, so `useTyping` in `web/src/app/App.tsx` now also asks `isTyping(document.activeElement)` again after each render. App tests in `web/src/app/App.test.tsx` pin both cases.
- [The web app's code](development/web-frontend.md), [verification steps](verification/steps.md), [`.orbit/config.toml`](configuration/project-config.md) and [the reference config](configuration/reference-config.md): the web app has a full-stack test, `npm --prefix web run e2e:stack` (`web/playwright.stack.config.ts`, `web/e2e-stack/`): its global setup starts a real `orbit serve` on a throwaway repository, its agents played by `tests/fake_claude.py`, and a real `orbit web` serving a fresh build of the app, and its teardown stops both and removes the temp dir, pass or fail; the journey starts a session, gets the stand-in planner's reply to `hi`, and sees it come back after a reload. Orbit runs it as the step `Web full-stack test (Playwright)` in a new `stack` set, every 10 landings and by hand (`Full-stack test`), not holding merges, with failures reported to the `tests-reviewer` by the `stack-report` trigger; Biome, tsc and Lizard cover `web/e2e-stack`, and Vitest leaves it out.
- [The web app's conversation](web/conversation.md): typing in the prompt no longer renders the conversation again. `Conversation` (`web/src/ui/Conversation.tsx`) is a `React.memo`, and `ConversationBox` in `web/src/app/App.tsx` memoises its tabs (`tabsOf`, now taking only the parts of the state it reads) and working row on the state they come from and keeps its `onTab` and `onTop` callbacks stable, so a `promptTyped` no longer lays out one element per shown entry. With 3000 entries in jsdom, a keystroke took about 26 ms before and 8.6 ms after. An app test in `web/src/app/prompt.test.tsx` pins it. Behaviour is unchanged.
- [The web app's prompt](web/prompt.md): what sending the prompt does, nothing, a busy warning or a `SendMessage`, is decided by the pure `submissionOf` in `web/src/view/prompt.ts` (through `promptSubmission` in `web/src/state/app.ts`), which `PromptControl.submit` only carries out, and `promptPlaceholder` takes `readOnly` and picks the read-only placeholder itself. Tests now use roles whose labels differ from their names. Behaviour is unchanged.
- [The web app's keys](web/keys.md): while the user is typing, the web app's footer lists only the keys that work in an input (`whileTyping`), picked as `findBinding` picks them, so after `i` it shows `enter Send` and `esc Stop typing` and no longer `i Type`, `tab Next tab` or `t Thinking`; the app follows focus to know (`useTyping` in `web/src/app/App.tsx`). `footerKeys` (`web/src/view/footer.ts`) takes its own `BoundKey` shape, which `Binding` satisfies, so `web/src/view/` imports nothing from `web/src/control/`.
- [The web app's keys](web/keys.md) and [the web app's prompt](web/prompt.md): a key an input method is composing with (`isComposing`, or key code 229) runs no binding and is left to the input method (`pressKey` in `web/src/app/keys.ts`), so the `enter` confirming a Japanese, Chinese or Korean conversion in the prompt no longer cancels it and sends the unconverted text.
- [The web app's code](development/web-frontend.md), [verification steps](verification/steps.md), [`.orbit/config.toml`](configuration/project-config.md) and [the reference config](configuration/reference-config.md): the web app has Playwright browser tests (`@playwright/test` 1.65.2, headless Chromium), seven user journeys in `web/e2e/` against a scripted control plane (`web/e2e/support/controlPlane.ts`) that answers `/config.json` and the WebSocket as the protocol says, records the page's commands and refuses or closes on cue. `npm --prefix web run e2e` runs them, `e2e:browser` fetches Chromium, which `tools/setup-worktree.sh` now does too. Orbit runs them as the step `Web browser tests (Playwright)` in a new `browser` set, every 5 landings and by hand (`Browser tests`), not holding merges, with failures reported to the `tests-reviewer` by the `browser-report` trigger; Biome, tsc and Lizard cover `web/e2e`, and Vitest leaves it out. The web frontend plan records the decision.
- [The web app's prompt](web/prompt.md), [the web app's keys](web/keys.md), [the web app's conversation](web/conversation.md) and [the web app's detail pane](web/detail-pane.md): the web app has a prompt box at the bottom, ported from the TUI's `ChatPrompt`, `PromptMarks`, `Seats` and `Frontend.submit` (`web/src/view/prompt.ts`, `web/src/state/prompt.ts`, `web/src/control/prompt-keys.ts`, `web/src/ui/Prompt.tsx`): it talks to the shown tab's conversational role or the planner, titled `Prompt · <role>` with `busy` and `read-only`, wraps and grows to 8 lines, keeps pasted newlines, and `enter` sends `SendMessage`, warning `<role> is busy`, keeping refused text and clearing only once accepted and unedited. `i` jumps to it, `esc` stops typing, `h`/`j`/`k`/`l` move between the conversation, the detail pane and the prompt (`web/src/view/windows.ts`, `web/src/control/window-keys.ts`), and a footer lists the described keys in force (`web/src/view/footer.ts`, `web/src/ui/KeyFooter.tsx`). Closing the detail pane or a new Snapshot now keeps the prompt selected.
- [The web app's detail pane](web/detail-pane.md): an app test in `web/src/app/detail.test.tsx` pins that the pane keeps its scroll position as the running call it shows finishes, so `DetailPane`'s reset to the top (`web/src/ui/DetailPane.tsx`) stays tied to the call shown rather than its rows. Behaviour is unchanged.
- [The web app's detail pane](web/detail-pane.md): a state test in `web/src/state/detail.test.ts` pins that a new Snapshot closes the open, selected pane and selects the conversation (`viewing` in `web/src/state/app.ts`). Behaviour is unchanged.
- [The web app's detail pane](web/detail-pane.md): the open pane's title and rows are memoised on its call (`OpenDetail` in `web/src/app/App.tsx`) and `DetailPane` is a `React.memo`, so a live event elsewhere no longer rebuilds an Edit's diff and redraws its rows on every render. Behaviour is unchanged.
- [The web app's detail pane](web/detail-pane.md): `DetailPaneControl` no longer touches the DOM: it scrolls through a `PaneScroller` port (`web/src/control/detail-keys.ts`) that `DetailPane` (`web/src/ui/DetailPane.tsx`) implements over its element, measuring the line height with its 16px fallback, and the refused-copy note is `copyFailedNote` in `web/src/view/detail.ts`, beside `copiedNote`. Behaviour is unchanged.
- [The web app's detail pane](web/detail-pane.md): `y` on a page without `navigator.clipboard`, as one served over plain HTTP from another host than `localhost` is, says `Couldn't copy: Error: the browser offers no clipboard on this page` in the pane's title: `browserClipboard.writeText` (`web/src/link/clipboard.ts`) now rejects on any throw, a missing clipboard included, rather than throwing out of the key handler.
- [The web app's conversation](web/conversation.md): whether an entry is collapsible, and whether a prompt starts collapsed, is decided without splitting its text (`isCollapsible` and `startsCollapsed` in `web/src/view/transcript.ts`): the first asks for any newline, the second counts newlines only until a prompt passes 15 lines, so each timeline render no longer does work in proportion to the whole transcript. Behaviour is unchanged.
- [The web app's conversation](web/conversation.md): paging back says when it reaches events trimmed from the log, as the TUI does: a last `HistoryPage` with `trimmed` leaves the paging trimmed (`TRIMMED_EARLIER` in `web/src/view/history.ts`), showing `Older events were removed (session_log_mb)` at the top of the conversation and asking nothing more, until a new Snapshot starts the paging afresh.
- [The web app's conversation](web/conversation.md): a turn's final answer is brightened by entry id, not by its place among the turn's messages: each running turn notes its messages by their entries' ids (`TurnStep` in `web/src/view/rules.ts`, `finalAnswer` returning ids), so a `HistoryPage` bringing an earlier message of a still-running turn no longer makes its end, or its agent exiting, brighten that paged message and leave the real answer dim.
- [The web app's detail pane](web/detail-pane.md), [the web app's keys](web/keys.md) and [the web app's conversation](web/conversation.md): `enter` on a marked tool call or request, or a click on one, opens a detail pane below the web app's conversation, ported from the TUI's `detail`, `detail_views`, `diffs` and `diff_numbers` to `web/src/view/detail.ts`, `diffNumbers.ts` and `diffs.ts` (`lineDiff`, `fileDiff`): each tool's header, a rule and the output, capped at 200 lines, an edit's diff coloured by line and numbered where its result shows it, and a request's arguments and orbit's reply. Entries keep their call (`Entry.call`), the pane follows the conversation's mark, and the app's state holds it (`detail`, and `selected` may be `"detail"`). `J`/`K` scroll it from the conversation, `tab` activates it, `j`/`k` scroll it there and `esc` leaves it open, `j` and `k` move between it and the conversation, `esc` from the conversation closes it, and `y` copies its call through `navigator.clipboard.writeText` (`web/src/link/clipboard.ts`), saying `Copied N lines`, or the browser's error, for two seconds (`web/src/control/detail-keys.ts`).
- [The web app's conversation](web/conversation.md) and [the web app's keys](web/keys.md): the web app moves through its conversation by key, as the TUI does. The app has a selected window (`selected` in `web/src/state/app.ts`, only the conversation so far), outlined and selected by a click; on it `enter` marks the latest entry `▌`, `j`/`k` move the mark, `enter` collapses or expands the marked entry (any entry of several lines, to `▸ first (+N lines)`, marked `▾` when expanded; tool calls and requests do nothing yet), and `esc` leaves holding the mark, so new output no longer scrolls the timeline, then lets go. Each tab keeps its own mark, hiding thinking moves a hidden mark to the nearest entry shown, the one before first, and clicks mark and toggle entries (`web/src/view/browsing.ts`, `web/src/control/conversation-keys.ts`). `k` on the first entry, or scrolling to the top with the mouse once per page, sends `History(before_seq, limit=200)`, shows `Loading earlier messages…` or a refusal's reason at the top, and puts the `HistoryPage`'s events above the entries as the feed made them (`web/src/view/history.ts`, `conversationWithEarlier` in `web/src/state/conversation.ts`). Collapsing a prompt is app state, so a click on its marker and `enter` agree, and entries carry what choosing them does (`Entry.action`).
- [The web app's conversation tabs](web/tabs.md): app-level tests in `web/src/app/tabs.test.tsx` pin that a review lens (live, with `tab: "review"`, or running in a Snapshot) writes under review and an architect under architect, opening no tab of their own, live and in a Snapshot received on attaching from no workspace, so the layouts `followed` and `viewing` pass to routing are checked. Behaviour is unchanged.
- [The web app's conversation](web/conversation.md): an agent's turn starting also ends the tool calls its turns left open as unfinished (`turnStarted` in `web/src/state/conversation.ts`), as the TUI's working row does, so a cancelled turn's call no longer shows in the working row, counts in its `(+n running)`, or draws as running in the timeline while the agent's next turn runs.
- [The web app's conversation tabs](web/tabs.md): the tab layout (the triggers and the workspace's roles) is derived from the app's state by `layoutOf` in `web/src/state/app.ts` and passed to `conversationAfter` and `conversationOf`, in place of a `layout` field of the conversation kept in step by `laidOut`, so the strip can't go stale when the triggers or the workspace change by another path. Behaviour is unchanged.
- [The web app's conversation tabs](web/tabs.md) and [the web app's conversation](web/conversation.md): tests pin which events mark tabs unread (a table test of `markOutput` in `web/src/state/tabs.test.ts`: prompts, agents starting and agents exiting are quiet; other output marks its tabs but All and the tab shown) and that speaker headings are judged within the tab shown. Behaviour is unchanged.
- [The web app's conversation](web/conversation.md): an agent's turn starting drops its other open turns from the running turns (`turnStarted` in `web/src/view/turns.ts`), as the TUI's working row does, so a turn cancelled or failed without a `TurnFinished` no longer keeps the agent in the working row, timed from that turn, after its next turn finished.
- [The web app's conversation tabs](web/tabs.md), [the web app's keys](web/keys.md) and [the web app's conversation](web/conversation.md): a strip of tabs above the web app's conversation, ported from the TUI's `tabs` and `tab_strip` to `web/src/view/tabs.ts`: All, the built-in roles' pinned tabs but those only tabbed triggers queue, the triggers' tabs, the workspace's other conversational roles', and temporary tabs for other roles' agents; each entry goes under its agent's, trigger's or task's tab (`Entry.tab`), agents in a trigger's tab are named by numbered role (`bugs-reviewer 2`), tabs are marked `●` while running and `*` with output not yet seen, and `tab`, `shift+tab`, `alt+t` and clicks switch between them, each keeping its scroll position. `t` hides agents' thinking, and the title names the tab shown and `thinking hidden`.
- [The web app's conversation](web/conversation.md): the working row is derived from the conversation's running turns and tool calls (`workingIn`), each holding when it started, in place of a `working` field a second reducer kept in step, so a Snapshot whose transcript holds an open tool call of an agent mid-turn names that call in the row rather than reading `0:00` with no call.
- [The web app's conversation](web/conversation.md): while following the latest output, the timeline also scrolls to the bottom when the working row gains or loses a line (`workingLineCount` in `web/src/view/working.ts`), so a `turn_started` that shows the row no longer leaves the newest entry's last lines under the fold until the next entry arrives.
- [The web app's conversation](web/conversation.md): the rule making raw HTML text is `htmlAsText` in `web/src/view/markdown.ts`, leaving only its remark plugin in `Markdown.tsx`, and whether a prompt has a collapse toggle is `isCollapsible` in `web/src/view/transcript.ts`, beside `startsCollapsed`, so both have table tests. Behaviour is unchanged.
- [The web app's conversation](web/conversation.md): a live event, or any other re-render of the page, re-renders only the conversation's entries it changed: `EntryView` is memoised on its `entry` and `heading`, `Markdown`'s plugin lists are module constants, and `Conversation` derives its label rows once per `entries`, so an event no longer re-parses and re-highlights every entry's markdown. Rendering is unchanged.
- [The web app's conversation](web/conversation.md): each `Snapshot` remounts the conversation window, keyed by a `generation` the conversation counts, so a new Snapshot follows the latest output again and shows its long prompts collapsed rather than keeping the scroll and expanded prompts of the timeline it replaced; live events keep both.
- [The web app's conversation](web/conversation.md) and [running orbit web](serving/orbit-web.md): a markdown image in a message shows as its alt text and is never loaded (an `img` override in `web/src/ui/Markdown.tsx`), so an agent's message can't make the browser fetch a URL carrying data away; the relay's `Content-Security-Policy` adds `img-src 'self' data:` beside `frame-ancestors 'none'`.
- [The web app's conversation](web/conversation.md): a tool call and its result, or a request to orbit and its reply, are one entry updated in place, with a CSS spinner while it runs and the TUI's result summaries after (`✓ 12 lines`, `✓ +2 −0`, `✓ +40`, `✗ exit 1`, `✓ 0 matches`, `⊘ no result`, a reply clipped to 60 characters, `⊘ no reply`), ported from `orbit.tui.view.tool_calls` and `diffs` to `web/src/view/toolCalls.ts` and `diffs.ts`; a Snapshot's open calls run while their agents do. A working row below the timeline shows who runs and their latest call with moving clocks (`web/src/view/working.ts`, `web/src/ui/WorkingRow.tsx`), and turn rules without usage are timed from their turn's start (`web/src/view/turns.ts`): the reducer's `received` event carries when it arrived.

- [The web app's conversation](web/conversation.md): the conversation window shows the session viewed as one timeline, replaced by each `Snapshot`'s transcript and extended by the session's live events (`web/src/state/conversation.ts`, ported from `ConversationFeed`, with its rules in `web/src/view/transcript.ts`, `rules.ts`, `progress.ts` and `toolCalls.ts`): prompts, messages rendered as markdown (react-markdown, remark-gfm and rehype-highlight, pinned), task headers, verification, merges, notices, errors, consultations and rules, dim thinking brightened at a turn's end, label rows, prompts of over 15 lines collapsed, links opening in a new tab, and following the latest output unless scrolled up. Tool calls are one plain line each for now.
- [The web app's connection](web/connection.md) and [the web app's pickers](web/pickers.md): while the link is reported down, a command other than `Hello`, `Watch` or `Attach` is refused with "Not connected" even on a retry's socket the relay has opened, until the control plane speaks on it (`isSendable` in `web/src/link/rules.ts`), so a `New session` the relay would lose with that socket, unreported, is no longer awaited forever, leaving the app on no workspace with both pickers closed; the session picker reopens saying `Not connected`. An `Attach` still goes out and is sent again on reconnecting.
- [The web app's pickers](web/pickers.md): a session picker row clicked or focused takes the highlight through `SessionPicking.highlight`, which `click` calls, and the name box's text goes through `SessionPicking.name`, in `web/src/control/sessions.ts`, rather than dispatches inline in `App.tsx`, so the controller's scenario tests reach them; `Sessions` and `Live` no longer take `dispatch`. Behaviour is unchanged.
- [The web app's pickers](web/pickers.md): the session picker's rows are derived once, by `sessionRows` in `web/src/state/app.ts`, which both the reducer's highlight-keeping (`rowKeys`) and `showSessions` in `web/src/control/sessions.ts` use, so the highlight and the row `enter` picks can't come to index different orders. Behaviour is unchanged.
- [The web app's pickers](web/pickers.md): a `New session` awaited when the link drops is no longer awaited (`placeLost` in `web/src/state/place.ts`, applied when the link leaves `connected`), since nothing sends it again on reconnecting; the new connection's `Catalog` opens the workspace picker again instead of leaving the app on no workspace with both pickers closed. An awaited `Attach` is still sent again and awaited.
- [The web app's pickers](web/pickers.md) and [the web app's code](development/web-frontend.md): the app's own keys (`alt+w`, `ctrl+p`) and when it watches the control-plane stream are `appKeys` and `isWatching` in `web/src/control/app-keys.ts`, apart from the workspace picker's `WorkspacePicking`, which no longer has `appKeys`; `layersFor` in `App.tsx` wires the app layer from there. Behaviour is unchanged.
- [The web app's pickers](web/pickers.md): a workspace picker row clicked or focused takes the highlight through `WorkspacePicking.highlight` in `web/src/control/picker.ts`, which `click` calls, rather than a dispatch inline in `App.tsx`, so the controller's scenario tests reach it. Behaviour is unchanged.
- [The web app's pickers](web/pickers.md) and [the web app's keys](web/keys.md): while a picker's row has focus, focus follows the highlight as `j`/`k` or the arrows move it (`useFocusFollowingHighlight` in `web/src/ui/rowFocus.ts`), so `enter` and `space` pick the same row; focus in the session picker's name box stays put.
- [The web app's pickers](web/pickers.md): the session picker's times (`localTime`, `clockTime` in `web/src/view/sessions.ts`) reuse one `Intl.DateTimeFormat` per time zone, cached at module level, instead of building one or two per row on every render. Wording is unchanged.
- [The web app's pickers](web/pickers.md) and [the web app's code](development/web-frontend.md): the session picker's workflow, closing the picker, sending a pick's or a new session's commands until one fails to send, turning a refusal into `pickRefused`, and binding its keys, is a controller, `SessionPicking` in `web/src/control/sessions.ts`, replacing `web/src/app/sessions.ts`, with tests that render no React. A pick's commands name the picked workspace and the session viewed there through a `spot` option of `CommandDesk.send`, in place of a ref the page frame aimed ahead of its state, so where they go no longer depends on render timing. `pickerRows` ends with a `New session` row. Behaviour is unchanged.
- [The web app's pickers](web/pickers.md): a `New session` started at startup, from a workspace with no active session, is awaited as an `Attach` is (`Place.starting`, set by the reducer's `startSent`): a `Catalog` before its `Snapshot` no longer reopens the workspace picker, the `Snapshot` closes both pickers and views the new session, and a refusal reopens the session picker saying why, awaiting nothing.
- [The web app's pickers](web/pickers.md): when a `Catalog` or `SessionStateChanged` reorders the session picker's rows, the highlight stays on the session it was on, so `enter` no longer opens a session that moved under it; once that session is gone it stays where it was, within the sessions, and `New session` stays highlighted. The rule is `keptHighlight` in `web/src/view/sessions.ts`, ported from `orbit.tui.view.common.kept_highlight`, applied by the reducer to every event it receives.

## 2026-12-05

- [The web app's pickers](web/pickers.md) and [the web app's code](development/web-frontend.md): the workspace picker's workflow, picking a row, the picker's and the app's keys, and watching the control-plane stream while a picker is open, is a controller, `WorkspacePicking` in `web/src/control/picker.ts`, with scenario tests that render no React; `App.tsx` only wires it, and the `Binding` type lives in `web/src/control/bindings.ts`. Behaviour is unchanged.
- [The web app's pickers](web/pickers.md) and [the web app's keys](web/keys.md): a row of the workspace or session picker that is clicked, or focused with `tab`, takes the highlight (the reducer's `pickerHighlighted` and `sessionsHighlighted`), so `enter` picks the row focused rather than another highlighted one. App tests pin `ArrowDown`, `k` and `ArrowUp` in the workspace picker.
- [The web app's pickers](web/pickers.md) and [the web app's keys](web/keys.md): picking a workspace in the web app opens its session picker, listing `Resume <name>` first and highlighted, the other saved sessions, then `New session`, each row with when it was last active, `active`, `running` or its wait, `run paused: …`, `viewed by N`, task counts by icon and cost, `●` on the session viewed, and `open in another orbit` or `unreadable: …` dimmed and unopenable, live with `Catalog` and `SessionStateChanged`. Picking sends `Attach`, then `ActivateSession` while the active session is idle and unviewed, else views read-only (the conversation's title then says `read-only`); `New session` asks for a name and sends `NewSession`; a refusal reopens the picker saying why. `ctrl+p` opens it later with the session viewed first; `esc` closes it, or at startup goes back to the workspace picker. Rename and delete come later. The rules are in `web/src/view/sessions.ts` and `web/src/view/usage.ts`, the workflow in `web/src/app/sessions.ts`, the modal in `web/src/ui/SessionPicker.tsx`.
- [The web app's workspace picker](web/pickers.md) and [the web app's keys](web/keys.md): the web app opens a workspace picker once `Welcome` and the `Catalog` arrive, listing each workspace's label, path, active session and its state, agents by role, wait and `read-only`, watching the control-plane stream while open; `j`/`k`/arrows and `enter` or a click attach to the workspace's active session, whose `Snapshot` shows the conversation window's frame, and `alt+w` opens it again. Commands go through a `CommandDesk` (`web/src/control/desk.ts`) that stamps ids and envelopes and matches outcomes; `web/src/view/` holds rules ported from `orbit.tui.view`, `web/src/state/place.ts` where the app is, and `web/src/app/keys.ts` the key names and bindings. The app also checks `AgentsChanged`, `SessionStateChanged`, catalog sessions and a snapshot's session name as they arrive.
- [The batch view](batches/batch-view.md): the six `orbit.headless.batch_status` wording functions that opened "That the batch …" and `find_batch_session` in `orbit.tui.view.batches`, which opened "Attaching to …", now open "The line saying …" and "The attach to …". The plain-docstring contract in `tests/test_contracts.py` also fails on a docstring that opens "That", and on a function docstring that opens with a gerund (a word ending in "ing" with a vowel before it, so "Bring" passes); module docstrings, which name a subject, may still open with one. Behaviour is unchanged.
- [Batches on the wire](protocol/batches.md): `tests/test_batch_starts.py` pins the owed `Catalog`: one comes right after the first batch change following a greeting without batches and none after the next, it follows a `BatchDeleted` without the batch deleted and comes between `BatchChanged` and `BatchFinished`, and a `Catalog` whose own read fails is owed again to the next change. Behaviour is unchanged.
- [Running batches](batches/running-batches.md): the runner's `_SessionPlace` and the hub's `HubPlace` are one frozen `SessionPlace(workspace_id, session)` in `orbit.agent.domain.batches`, beside `RepoKey`, built with keyword fields everywhere. Behaviour is unchanged.
- [The batch view](batches/batch-view.md): the tail of a repository's line, its stage, state and phase, is built once by `word_repo_parts` in `orbit.protocol.batches`; `orbit batch status`'s and the TUI's `word_repo` add only the leading name. The plain-docstring contract in `tests/test_contracts.py` also covers `orbit.protocol.batches`, `orbit.headless.batch_status`, `orbit.headless.batch_progress`, `orbit.tui.view.batches`, `orbit.agent.application.batch_hub` and `orbit.agent.application.check_run`, whose docstrings now open "The …", "Whether …" or with an imperative, and the layers map says `orbit.protocol.batches` holds shared rules and wording and where a new shared word goes. Behaviour is unchanged.
- [Running batches](batches/running-batches.md): the batch domain lists the repositories other batches hold as `RepoKey(batch, entry)` values, in place of `(entry, batch)` tuples, the runner lists its running repositories' batch sessions as `_SessionPlace(workspace_id, session)`, and the hub notes the tasks whose merge left their work off the base as `HubTask(workspace_id, task_id)`. Behaviour is unchanged.
- The TUI's batch view names the commands it sends `BatchCommand` (`StopBatch | ResumeBatch | DeleteBatch`) and the callable that sends them `SendBatchCommand`, in `orbit.tui.view.batches`, so they no longer share names with `orbit.tui.view.events.BatchChange` and the protocol's `BatchChanged` event. Behaviour is unchanged.
- [Batches on the wire](protocol/batches.md): when the store couldn't read the batches for a `Catalog`, the next batch change is followed by a fresh `Catalog` listing them all, so a frontend greeted meanwhile no longer lists only the batches changed since. `Batches` tells its changes through an awaited callback; the control plane's `_tell_batches` announces each and, while one is owed, the `Catalog`. The protocol is unchanged.

- [Running batches](batches/running-batches.md): every docstring in `orbit.agent.domain.batches` and `orbit.agent.application.batches` opens in plain English, "The …", "Whether …" or an imperative, in a sentence or two, with the rule details in a paragraph below it; `tests/test_contracts.py` fails on one in those modules that opens with a backticked name or a question word. Behaviour is unchanged.
- [Batch files](batches/batch-files.md) and [Running batches](batches/running-batches.md): `orbit batch` counts with `orbit.wording.counted`, so `check` on a one-repository, one-stage batch says `Batch bug-sweep: 1 repository, 1 stage.` (worded by the new `word_checked` in `orbit.headless.batch_status`) and `start` says `Started batch bug-sweep: 1 repository.` The `orbit batch` commands' `--help` opens with a short sentence, then a sentence per option and exit status, and `status`'s NAME reads "The batch to show, with a line per repository."
- [Running batches](batches/running-batches.md): the batch runner keys each repository by a frozen `RepoKey(batch, entry)` from `orbit.agent.domain.batches` (also taken and returned by `pick_ended`, `pick_lost` and `find_batch_sessions`), and the hub each batch's hub session by a `HubPlace(workspace_id, session)`, in place of bare `(str, str)` tuples; the runner's freed-or-held outcome of a start is `_Freeing`. Behaviour is unchanged.
- [Taking turns](tasks/taking-turns.md): the memory gate reads `/proc/meminfo` once every 5 seconds for all the runs waiting, in one loop that stops when the last leaves, rather than once per run, and says the state changed at most once per reading; the free bytes a `waiting_for_memory` carries are rounded to the tenth of a GB the TUI shows (`convert_to_shown_memory` in `orbit.agent.domain.memory`), so a steady machine publishes no `SessionStateChanged`. Twenty runs waiting cost one read and at most one rebuild of the sessions' state every 5 seconds, where they cost twenty reads and about 400 rebuilds.
- [Batches on the wire](protocol/batches.md): each change to a batch is told as one `BatchChanged(batch)` carrying that batch alone, and a deletion as `BatchDeleted(name)`, in place of `BatchesChanged`, which carried every batch kept on every repository move; only the `Catalog` carries them all. The TUI and `orbit batch` apply them with `put_batch` and `drop_batch`, now in `orbit.protocol.batches`, so batches list in first-saved order on every side. `PROTOCOL_VERSION` is 4, as removing a message needs (see [Compatibility](protocol/compatibility.md)).
- [Batch files](batches/batch-files.md): the CLI and the TUI read a batch file and its repository list through one pure function, `read_batch` in `orbit.protocol.batches`, given the working directory and how to read a file and expand `~`; a batch file that can't be read is a `BatchFileError` of the new kind `unreadable`, which `orbit batch check` and `start` still exit 2 for. `make_path_absolute` and `make_paths_absolute` are gone. Behaviour is unchanged.
- [Running batches](batches/running-batches.md) and [the batch view](batches/batch-view.md): the words `orbit batch status` and the TUI share for a batch and its repositories are written once, in `orbit.protocol.batches`: `word_batch_parts` (state, `done/total done` and the running, waiting, stuck and failed counts), `word_stage`, `word_repo_state` (the reason for one stuck, failed or waiting), `find_batch` and `SEPARATOR`. `orbit.headless.batch_status` and `orbit.tui.view` use them in place of their own copies. Behaviour is unchanged.
- [The startup check](verification/startup-check.md) and [check sets](verification/check-sets.md): the check-run workflow they shared line for line (start and exit as a `checker`, the exit reason when cancelled, broken by git or finished, the running step marked cancelled with the cancel notice, the setup and steps in one hold of a check slot with killed steps retried, and the steps' progress) lives once in `CheckRun`, `orbit.agent.application.check_run`; `StartupCheck` and `SetRun` keep only their own reporting and wording. Behaviour is unchanged.
- [Connecting the web app](web/connection.md): the Reconnecting section no longer says every command is refused while `Reconnecting to <url>…` shows: commands are refused with "Not connected" only while no socket is open, and once a retry's socket opens they go out to wait at the relay and are lost if it then closes, such as with `4502`. `LinkSession.send`'s and `NotConnected`'s docstrings say the same. Behaviour is unchanged.
- [The web app's code](development/web-frontend.md): `generate.test.ts` asserts the exact text `generate` returns for a small schema with a `const`, a `$ref` with a `default` and a nested titled object, so dropping `additionalProperties: false` or flipping `singleQuote` fails it. `generate.js` and `generated.ts` are unchanged.
- [Connecting the web app](web/connection.md): `LinkSession`'s reconnect rules moved into `web/src/link/rules.ts`, pure functions of one immutable `LinkSessionState` returning the next state and the effects to carry out, with unions in place of paired flags (the last `Attach`'s answer is `unanswered`, `accepted` or `settled`); `LinkSession` only owns the socket, the timer and the watchers. Behaviour is unchanged.
- [Connecting the web app](web/connection.md): `decodeEvent` checks the fields the app acts on in `Welcome`, `Catalog`, `Snapshot`, `CommandAccepted` and `CommandRefused`, and the envelope's `workspace`, so a malformed one, such as a `Catalog` whose workspaces aren't a list, ends the link with `An event can't be read: …` instead of throwing in the reducer and blanking the tab.
- [Connecting the web app](web/connection.md): command ids are made from `crypto.getRandomValues` by `web/src/link/ids.ts` in place of `crypto.randomUUID`, which browsers leave undefined outside secure contexts, so a page opened over plain HTTP through `orbit web --allow-host` no longer goes blank.
- [Connecting the web app](web/connection.md): the app counts as connected only once the control plane sends a frame on a connection, not when the relay's WebSocket opens, so a control plane the relay can't reach (`4502` on repeat) no longer flickers `Connected to <url>`, clears the stopped modal, or keeps the lost modal from showing after two minutes; `?linked=1` is asked only once the control plane has spoken. The concept's `covers` add `web/src/state/`, `web/src/ui/` and `web/src/app/*.ts`.
- [The web app's code](development/web-frontend.md): the protocol type generator's logic moved from `web/scripts/protocol.mjs` into `web/src/protocol/generate.js`, a pure JSDoc-typed module under the 100% coverage with table tests; the script only reads, writes and checks. `simplify` now keeps a `$defs` entry's own title, as its doc said, and a test holds that `generated.ts` exports every message the schema defines and nothing else but `ProtocolMessages` and `PROTOCOL_VERSION`. `generated.ts` is unchanged.
- [Connecting the web app](web/connection.md), in the new [web app](web/index.md) area: the web app links to the control plane through `orbit web`'s `/ws`, sending `Hello` as `orbit-web <version>`, lists the served workspaces from the `Catalog`, reconnects as `orbit chat --connect` does (backoff, `?linked=1`, `Hello` with `since`, the last `Attach` and `Watch`), shows `Connected to`/`Reconnecting to <url>…`, and the lost, stopped, `Can't connect` and `Disconnected` modals, with `Disconnect` and `Reconnect` in place of the TUI's `Quit`. `web/src/link/closes.ts` mirrors `orbit.web.closes`, held equal by `tests/test_web_closes.py`. [The web app's code](development/web-frontend.md) is no longer a placeholder.
- [The web app's code](development/web-frontend.md): the web app's toolchain in `web/` (TypeScript, React 19, Vite, Vitest with Testing Library, Biome), a placeholder page showing `orbit` and `Connecting…`, and `src/protocol/generated.ts`, generated from the protocol schema with `PROTOCOL_VERSION`. `tools/setup-worktree.sh` is orbit's worktree setup, adding `npm --prefix web ci`; four new task checks for `web/**` and `schema/**` (`Web lint (Biome)`, `Web types (tsc)`, `Web protocol types`, `Web tests with 100% coverage`), Lizard over `web/src` and a `[[skills]]` entry for `web` are in [Verification steps](verification/steps.md#orbits-own-steps).
- [Code types](development/code-types.md): `orbit.web.closes`, the web relay's close codes shared with the web app, is filed under Domain rather than External, since Domain `orbit.web.rules` imports it, and has its own import contract holding it to no orbit package and no I/O. Behaviour is unchanged.
- [Architecture](development/architecture.md): the web relay asks `orbit.web.rules`' `choose_refusal_close` for the close when no upstream opens, turning `orbit.client`'s errors into a `TokenRefusal`, `HandshakeRefusal` or `Unreachable` first. Behaviour is unchanged.
- [Running orbit web](serving/orbit-web.md): `orbit chat` and `orbit web` check a joining before starting through one helper, `check_joining` in `orbit.cli.joining`, so both refuse plaintext beyond loopback, an unreadable token, CA or client certificate with the same message and status 2; `orbit chat` now refuses plaintext beyond loopback before reading the token, as `orbit web` did.
- [Running orbit web](serving/orbit-web.md) and [TLS and connection errors](serving/connection-errors.md): `orbit web` and `orbit overview` no longer advise passing `--local`, which neither takes, when the orbit serve running here refuses the token; they name the token file and say to give it the token orbit serve uses. `orbit chat` still offers `--local`.
- [Web frontend](plans/00060-feature-web-frontend.md) and [Running orbit web](serving/orbit-web.md): the 4401 and 4403 closes' reason is said to be the message cut to fit a close frame's 123 bytes, ending in `…`, not the full message; the plan's web app shows its own fixed advice beside it on those codes: check the token file `orbit web` reads, or the URL and TLS options given to `orbit web`. Behaviour is unchanged.
- [Architecture](development/architecture.md): the web relay's decisions are in `orbit.web.rules`: `decide_request` says what each request gets, `choose_browser_close` how the browser closes after the upstream did, and `pick_content_type` reads a fixed suffix table instead of the machine's mime tables, so `.woff2`, `.map` and `.webmanifest` files get the same `Content-Type` on every host. Behaviour is otherwise unchanged.
- [Running orbit web](serving/orbit-web.md): every HTTP answer of the relay carries `X-Frame-Options: DENY`, `Content-Security-Policy: frame-ancestors 'none'` and `X-Content-Type-Options: nosniff`, so no other site can frame its pages to trick clicks that drive orbit.
- [Running orbit web](serving/orbit-web.md): the new `orbit web` command serves the web app and relays its WebSockets to the control plane `--connect` or `--remote` names, or the `orbit serve` running here, taking `orbit chat`'s joining flags with its refusals, plus `--listen` (default `127.0.0.1:8433`), `--allow-host` and `--assets`; it exits with status 2 when no server is found, the assets aren't built, or it can't listen. [The command line](tui/commands.md) lists it; `src/orbit/web/assets/` is git-ignored.
- [Architecture](development/architecture.md) and [Code types](development/code-types.md): the new `orbit.web` package is the [web frontend](plans/00060-feature-web-frontend.md)'s relay: `serve_web` serves the built app, `/healthz` and `/config.json` to a loopback or allowed `Host`, and carries each `/ws` from the host's own `Origin` to an upstream WebSocket `open_upstream_for` opens through `orbit.client`, reading the token afresh each time, closing the browser with `orbit.web.closes`' 4401, 4403 or 4502 when the control plane can't be joined. Its rules are in `orbit.web.rules`; import contracts keep it to the client, the protocol and execution, and only the CLI imports it. No command uses it yet.
- Recorded the [web frontend](plans/00060-feature-web-frontend.md)'s plan: a browser app with everything the TUI does, served by `orbit web`, a relay to `orbit serve`, in its own container.
- [Transport](protocol/transport.md): the events answering one connection are no longer listed there, short of `ReportsListed` and `ReportShown`; it links `CONNECTION_EVENTS` in [Envelopes](protocol/envelopes.md), which lists all nine. Behaviour is unchanged.
- [Running orbit serve](serving/orbit-serve.md) and [Connecting](serving/connecting.md): the backend flags list `--web`, which `orbit serve` takes and `--connect` refuses, linking [Workspace levels and web access](runtimes/workspace-levels.md). Behaviour is unchanged.
- [The conversation's tabs](tasks/tabs.md): the shipped triggers' tabs are listed in full, adding **knowledge-review**, shared by the knowledge review's and the knowledge sweep's agents, and **overview**, shared by the overview's agents. Behaviour is unchanged.
- [Keys](tui/keys.md) and [What a role's agents may use](runtimes/role-tools.md): the keys list `tab`/`shift+tab`, the next and previous tab, and the depth picker's `auto`; the `overview-writer` is named among the roles with `shell`. Behaviour is unchanged.
- [The command line](tui/commands.md): `orbit overview`, with `-C`, `--no-commit`, `--no-bundle` and `--convert-docs`, and `orbit batch`'s `init`, `check`, `start`, `status`, `stop`, `resume` and `delete` are listed, linking [orbit overview](tasks/overview-command.md), [Batch files](batches/batch-files.md) and [Running batches](batches/running-batches.md). Behaviour is unchanged.
- [Storage failures](storage/storage-failures.md): the halting writes are listed in full, adding the turns' usage and the merge holds, and the status line by the prompt is said to name only the event log, the session record and the review count, saying "Session stopped: storage failed; see the transcript" for any other write. Behaviour is unchanged.
- [What a task's row shows](tasks/task-rows.md), [What tasks spend](tasks/spending.md) and [Drafts](planning/drafts.md): the details line's order is described once, as it is: settings, fix, spent, waiting for a coder, edited by a role, skills, then waiting to merge; spend and `edited by` no longer claim to end the row. Behaviour is unchanged.
- [Verification steps](verification/steps.md), [`.orbit/config.toml`](configuration/project-config.md), [The reference config](configuration/reference-config.md) and [A role's fields](configuration/role-fields.md): orbit's own `.orbit/config.toml` is described as seven task checks plus the Benchmarks step in the `bench` check set, which its trigger runs every 10 commits, and an unknown planner `depth` is refused listing the five allowed values. Behaviour is unchanged.
- [Turns and agent runs](protocol/turns-and-agent-runs.md), [Verification events](protocol/verification-events.md) and [Review status](protocol/review-status.md): the protocol area describes the events a frontend reads through a run: `TaskStarted`, `AgentStarted`, `TurnStarted`, `ToolCallStarted`, `ToolCallFinished`, `TurnFinished`, `AgentRequest`, `AgentReply`, `ProgressNoted`, `TaskGaveUp` and `AgentExited`, with the Snapshot's `RunningAgent` and `OpenRequest`; `VerificationStarted`, `VerificationFinished`, `VerificationSkipped` and `StartupChecked`; and `ReviewStatus`, with what each carries and the order they come in. Behaviour is unchanged.

## 2026-11-30

- [Command spans](telemetry/command-spans.md): a refusal carries the failure that refused it, as `RefusedOutcome.failure` (left out of equality and of every attribute), so `record_outcome(span, outcome)` takes the outcome alone and can no longer be handed an accepted command with a failure or a refusal without one; `_is_refusal` gives way to `_is_orbits_failure`, whether a failure is orbit's own rather than a `Refused`. Every attribute, error and record is unchanged.
- [Spans](telemetry/spans.md): the task, planner and review traces build the attributes their spans start with in one expression, the zero counters and identity as a base and the runtime, model, fixes and lens through `drop_unknown`, a queued review's job from `review_trace._describe_queued`. The trace modules' constants that only renamed a `SpanName`, `AttributeKey`, `SpanEventName` or `RecordName` member (`TASK_SPAN`, `FIX_ATTEMPTS`, `VERIFY_STEP_EVENT`, `COMMAND_SPAN`, `EVENT_RECORD` and the like) are gone; code and tests use the shared constants. Every emitted name and attribute is unchanged.
- [Spans](telemetry/spans.md): the OpenTelemetry keys orbit writes or reads are written once in `orbit.tracing.names` too: `AttributeKey.GEN_AI_REQUEST_MODEL`, `GEN_AI_OPERATION_NAME`, `GEN_AI_TOOL_NAME`, `GEN_AI_TOOL_CALL_ID`, `GEN_AI_TOKEN_TYPE`, the `GEN_AI_*_TOKENS` usage counts and `ERROR_TYPE`. `span_usage`, the task, planner, review, agent and content trace modules and `orbit.telemetry.metrics` use them, and the contract in `tests/test_contracts.py` now also fails on a `gen_ai.` or `error.type` literal, metric instruments' names such as `gen_ai.client.token.usage` aside. Every emitted key and value is unchanged.
- [Spans](telemetry/spans.md), [Redacting and cutting telemetry text](telemetry/redaction.md) and [Architecture](development/architecture.md): every remaining `orbit.` telemetry name is written once in `orbit.tracing.names`: the batch stage span and its attributes (`SpanName.BATCH_STAGE`, `AttributeKey.BATCH_*`, and `AttributeKey.WORKSPACE_ID` in place of an inline key), the MCP proxy's call span, attributes and refusal event (`SpanName.MCP_CALL`, `AttributeKey.MCP_*`, `SpanEventName.MCP_REFUSED`), `AttributeKey.CONSULTATION_OUTCOME`, the trigger events (`SpanEventName.TRIGGER_*`), `AttributeKey.PERMISSION_REJECTED`, the TUI's `SpanName.TUI_ACTION` and `AttributeKey.ACTION`, and log lines' and oversize records' names and keys (`RecordName.LOG_LINE`, `RecordName.OVERSIZE`, `AttributeKey.LOGGER`, `LOG_NAME`, `LOG_SIZE`). The module-local constants (`STAGE_SPAN`, `CALL_SPAN`, `ACTION_SPAN`, `OVERSIZE` and the like) are gone. The contract in `tests/test_contracts.py` now scans every module under `src/orbit` but `orbit.tracing.names`, with a commented allowlist for `orbit.db` and the `orbit.telemetry` logger, and a new one fails when the metrics compare with a bare `"accepted"` or `"refused"`. Every emitted name and value is unchanged.
- [Fixing failed checks](verification/fixes.md): how a task ends unverified for a failed or killed step is decided once, by `end_unverified` in `orbit.agent.domain.endings`, given whether the checks were the agent's (`first_run`) or the recheck `after_rebase`; it returns the reason, the detail and the failure carried for a fix (none for a kill). `_explain_failure` and the work lane's `_fail_rebased` both use it. Every ending's text is unchanged.
- [The startup check](verification/startup-check.md), [Check sets](verification/check-sets.md), [Verification steps](verification/steps.md), [Fixing failed checks](verification/fixes.md) and [Check spans](telemetry/check-spans.md): a startup check or a set's run whose step the system killed every time still fails, showing `<step> was killed, likely out of memory`, but raises no `startup_check_failed` or `set_finished`, so no task is queued to "fix" sound code; a holding set still holds and a reporting set adds its notice. `StartupCheck` and `SetRun` carry `Killed` through to their reports, `SetResult` holds what the run `found` (its `failure` converted from it), the Domain's new `can_raise_triggers` decides, and both record `killed` as `orbit.verify.result`.
- [Content logs](telemetry/content-logs.md): the `Telemetry` port gains `keeps_records`, false for `NoTelemetry` and for `OtelTelemetry` without a log pipeline, and `record_event`, `record_command` and `record_launch` return before building a record's body or looking up its agent when it's false, so with telemetry off or `content_logs = false` a published event is no longer dumped and thrown away. The new `benchmarks/test_stamp_board.py` stamps a `TasksChanged` of 50 and 500 finished tasks through `Outbox.stamp` with content logs on and off (on this machine, off about 6µs at either size; on about 18ms and 174ms). Records are unchanged when content logs are on.
- [A role's runtime](configuration/runtime.md) and [Running Kiro over ACP](runtimes/kiro-acp-runner.md): every launcher class builds its launcher through one classmethod, `build(RunnerWiring)`, whose `RunnerWiring` (`orbit.agent.external.cli_turns`, exported by `orbit.agent`) carries the collector's endpoint and protocol and a clock. `ClaudeCliRunner.build` passes the collector on; `KiroAcpRunner.build` sweeps stale agent configs as of the clock's time before any agent starts. The CLI's `build_launcher` is `RUNNERS[name].build(...)`, with no Kiro branch and no clock of its own. Behaviour is unchanged.
- [Spans](telemetry/spans.md): the telemetry builders take one verb per job, renamed only: `content_trace`'s `tell_severity` and `tell_command_severity` are `decide_event_severity` and `decide_command_severity`, `describe_told` is `compose_launch_body` and `_text` is `_find_text`; `agent_trace.name_program` is `describe_program`, the Claude adapter's `agent_resource` is `describe_agent_resource`, and `orbit.telemetry.metrics`' recorders are `_record_task`, `_record_step`, `_record_agent`, `_record_turn`, `_record_review` and `_record_usage`, with `_pick` for `_picked`. Every emitted name, value, severity and body is unchanged.
- [Exporting and warnings](telemetry/exporting.md): spans and log records are counted with one `ExportCounts` (`count_produced`, `count_exported`, `dropped`) in place of `SpanCounts` and `RecordCounts`, and `OtelTelemetry` warns of drops by looping over each signal's counts; `OtelLogs.dropped` gives way to `OtelLogs.counts`. The warnings are unchanged.
- [Command spans](telemetry/command-spans.md): a command's outcome is stated once, as the `CommandOutcome` union now in `command_trace`; `record_outcome(span, outcome, failure)` replaces `accepted` and `refused`, sharing `describe_outcome` with the `orbit.command` record, and `RefusedOutcome` carries the refusal's message for the span's error. The span and the record build their command type, workspace, session and client with one `describe_scope`, and the drop-`None` comprehension of the trace modules and the Claude adapter is `orbit.tracing.drop_unknown`. Every attribute, error and severity is unchanged.
- [Spans](telemetry/spans.md) and [Architecture](development/architecture.md): span names, log record and span event names, attribute keys and the command outcome values are written once, in the new `orbit.tracing.names` (`SpanName`, `RecordName`, `SpanEventName`, `AttributeKey`, `CommandOutcomeValue`, re-exported from `orbit.tracing`). The trace modules, `span_usage`, `plane_gauges`, the Claude adapter's resource attributes and `orbit.telemetry.metrics` use its constants instead of literals; `command_trace`'s and `plane_gauges`' own key constants and `agent_trace`'s `REQUEST_ERROR`, `TOOL_PROGRAM`, `SKILL_NAME` and `SKILL_FILE` are gone, and the trace modules' span name constants are aliases of the shared ones. A contract in `tests/test_contracts.py` fails on an `orbit.` name spelled as a literal in those modules, metric instruments' names aside. Every emitted name and value is unchanged.
- [Verification steps](verification/steps.md) and [Fixing failed checks](verification/fixes.md): a step ended by SIGKILL, whoever sent it, is the machine's failure. The `StepRunner` port returns `StepOutcome` (`StepPassed`, `StepFailed`, `StepKilled`), `run_step` giving `StepKilled` for a return code of `-SIGKILL`. A killed step isn't sent to the agent: the conversation says `<step> was killed, likely out of memory; it runs again once no other check runs (retry 1 of 2).`, and `retry_kills` runs it again inside the new `Slots.alone`/`Seat.alone`, which waits, keeping the run's own slot and granting no other, until no other check run holds one. After 2 killed retries a task's verification (or its recheck after a rebase) ends it unverified with the reason `<step> was killed, likely out of memory` and no fix; `run_check` replies with that line, and the startup check and a set's run report it as their failure. Telemetry records `killed` on the step's span and event and as the verification's result. The [batches plan](plans/00059-feature-batches.md) is done.
- [The server settings](serving/server-settings.md): a started program's `oom_score_adj` of 1000 is set in the child before the program runs, by a short script on orbit's interpreter (`python -I -S -c`) that writes `/proc/self/oom_score_adj` and execs the program, reporting a failed exec's errno back through a pipe, so missing programs and directories raise as before. What a program forks at once no longer escapes the score, and orbit never writes to a pid that may have been reused; `mark_first_to_kill` is gone. It costs about 9ms a process (git `--version`: 1.3ms alone, 10.4ms wrapped); `preexec_fn` was passed over as unsafe in a threaded process. The script restores the signals Python ignores and the `LC_CTYPE` its C-locale coercion sets, so the program sees what it did.
- [The server settings](serving/server-settings.md): on Linux, every process orbit starts through `processes.py` (agents, git, cloning, MCP stdio servers, verification steps) gets `oom_score_adj` 1000 from the new `mark_first_to_kill`, so the OOM killer takes a build or an agent, which pass it on to what they start, before `orbit serve`. Where `/proc/<pid>/oom_score_adj` is missing or can't be written, nothing happens.
- [Execution](development/execution.md): `orbit.execution.racing` gains `run_unless(work, interrupt)`, which runs two coroutines, gives `Finished(result)` or `Interrupted()` and stops the loser. Cancelled from outside, it now stops both before it re-raises. `MemoryGate` races its recheck sleep against a drop with it, and `WorkLane._wait_for_memory` races the memory wait against the board moving on, neither racing tasks inline any more. Behaviour is unchanged.
- [Taking turns](tasks/taking-turns.md): `ctrl+s` on the work lane, or cancelling its agent, ends only the stopped task's wait for free memory, through `MemoryGate.drop` and `MemorySeat.drop` taking the asker, so the session's other check runs waiting for memory keep waiting and run once enough is free; switching sessions and removing a workspace still end all its waits.
- [Taking turns](tasks/taking-turns.md) and [Session state](protocol/session-state.md): correct the claim that a custom role's lane agent's or a reviewer's `run_check` waits for a check slot and shows on its own task's row. Neither has a verifier, so its `run_check` is refused with `no_steps` before reaching the line; only a task's verification and a work-lane agent's `run_check` wait, shown on the verified task's or the work-lane agent's task's row. `WAITS_FOR_CHECKS`'s docstring says the same. Behaviour is unchanged.
- [Taking turns](tasks/taking-turns.md), [The server settings](serving/server-settings.md) and [Session state](protocol/session-state.md): `[server] min_free_memory_gb` (unset: no gate; negative refused) gates coders and check runs on free memory: holding its slot, a coder's task's agent or a check run waits at the control plane's new `MemoryGate` (`memory_gate.py`, set with `ControlPlane.gate_memory`) while `MemAvailable` in `/proc/meminfo` (read by the new `meminfo.py`) is below it, reading it again every 5 seconds with no timeout. The session's activity is the new `waiting_for_memory`, with `free_bytes` and `needed_bytes`; the task list shows `⏳ waiting for memory: 1.2 GB free, needs 2 GB`, the session picker the same words and the workspace picker `waiting: memory`. `ctrl+s`, cancelling the task, removing its workspace or switching its session ends the wait, giving the slot back. Schema regenerated.
- [Execution](development/execution.md): the capped first-come, first-served line and its seat move into `orbit.execution.slots` as `Slots` and `Seat` (acquire, release, hold, drop, busy, position, waiting, open), keyed by a group and its member. `CoderSlots`, `CheckSlots` and `CoderSeat` are aliases of them, and `CheckSeat` a `Seat` adding its places in line; the work lane still acquires and releases its coder's slot by hand, as it keeps one across tasks. Behaviour is unchanged.
- [Taking turns](tasks/taking-turns.md) and [Session state](protocol/session-state.md): a wait for a check run's slot knows the task that asked, the task verified or the task of the agent calling `run_check`, and `waiting_for_checks` carries its `task_id`, one entry per waiting task, so the task list shows `⏳ waiting for checks` on that task's own row rather than on the first task run's. Schema regenerated.
- [Taking turns](tasks/taking-turns.md), [The server settings](serving/server-settings.md), [Verification steps](verification/steps.md) and [Session state](protocol/session-state.md): `[server] max_checks` (2 unless set, 0 for no cap) caps the check runs going at once across every workspace a server serves: tasks' verifications, agents' `run_check` calls, startup checks and check-set runs, each holding a slot of the control plane's new `CheckSlots` (`check_slots.py`, set with `ControlPlane.cap_checks`) from its setup to its last step, and waiting in line, first come, first served, while every slot is taken. While a task's verification or `run_check` waits, the session's activity is the new `waiting_for_checks`, with its position and how many check runs hold the slots; the task list shows `⏳ waiting for checks: 2nd in line` on the task, the session picker `waiting for checks: 2nd in line` and the workspace picker `waiting: 2nd`. Cancelling the task or `ctrl+s` takes it out of line; removing its workspace or switching its session drops its places. A local `orbit chat` has no cap. Schema regenerated.
- [Verification steps](verification/steps.md): `FallbackFixes.record` decides a fix chain's start tree wholly in Domain: it takes the failed task's `before` and its board `fixes` value, and gives the new fix the recorded chain start when the failed task is a fix recorded there, `before` when it's the user's own task, and `None` (unknown, so every step runs) for a fix it has no record of, as after `WorkLane.reset`, rather than that fix's own mid-chain start. `WorkLane._queue_fix` passes both along without branching.
- [Verification steps](verification/steps.md): the rules for which steps verify a task move from the `Verifier` into Domain, in `orbit.agent.domain.verification`: `is_picking_by_changes` says whether the configured steps need the paths a task changed (only when one has `paths`), `find_comparable_trees` whether both fingerprints are tree ids whose difference can be told, and `pick_steps` takes the steps, the changed paths (or `None`) and the task's `FixState` (`NotAFix`, `FixOfStep`, `FixOfUnknownStep`) and returns the `PickedSteps` with their `StepsPicked` classification. The verifier asks `ChangedPaths` only when those say so. Behaviour is unchanged.
- [Verification steps](verification/steps.md): tests pin that the git adapter's `git` sets `env` over orbit's own environment, its values winning over inherited ones, and runs with orbit's environment when `env` is `None`. Behaviour is unchanged.
- [Verification steps](verification/steps.md): a fix task's steps are picked by the paths changed since the start tree of the user's task at the head of its chain of fixes, not only by the fix's own edits, so a step that task's changes called for but that never ran, as an earlier step failed, runs before its work lands. `WorkLane` records the fixed step and that start as it queues the fix, in `FallbackFixes` (`FixTarget`, `find_target`), carried along chains of fixes, and hands it through `AgentRun` to `Verifier.check`'s new `fixing`; the verifier no longer remembers failed steps itself. A fix whose step or start isn't known runs every step.
- [Verification steps](verification/steps.md): `write_workspace_tree` copies the index with its timestamps (`shutil.copy2`), so git rehashes racily clean entries as it would reading the index itself; a file rewritten with the same size within the index's timestamp tick no longer skips verification with `no_changes`. Tests pin that the copy's source is the repository's index, and a linked worktree's own.
- [Verification steps](verification/steps.md) and [Setting up verification](verification/setting-up.md): a verification step may set `paths`, globs matched as a trigger's are, and a task's verification then runs it only when the task changed a file one of them matches; a step without `paths` always runs. What changed comes from the new `ChangedPaths` port, `list_changed_paths` running `git diff-tree` between the task's start and end trees; when it can't be told, every step runs. A fix task runs the step it fixes, which the verifier remembers from the failed task's verification, besides those its changes pick. When steps exist but none is picked, verification is skipped with the new reason `no_matching_steps`, shown as `⏩ Verification skipped: no step checks the files changed`. A glob no git path can match is refused at load, naming the step. The startup check, sets and `run_check` run every step as before. The planner's setup guidance mentions `paths`. `skip_reason` takes `verified_as` and `picked` in place of its bools. Schema regenerated.
- [Verification steps](verification/steps.md): orbit tells whether a task changed any files by their content rather than sizes and modification times. `write_workspace_tree` (replacing `workspace_state`) writes the working tree as a git tree through a temporary copy of the index, which it removes afterwards, and returns the tree's id; so a file rewritten unchanged or only touched skips verification with `no_changes`, while a changed mode, a new untracked file or a deleted one still counts. The repository's own index is never touched. The git adapter's `git` takes an `env` of variables set over orbit's environment.

## 2026-11-29

- [The batch view](batches/batch-view.md): batch tests now drive the real `Place` at startup with a batch attach that isn't sent: one that fails to send, and one for the batch session already viewed, each holding the command orbit was started with until a plain workspace is picked, which sends it once. Behaviour is unchanged.
- [Batch files](batches/batch-files.md): the rules for anchoring a batch file's paths and wording its problems are written once, in `orbit.protocol.batches`: `anchor_path` and `anchor_spec_paths` make relative entries absolute from the list's directory and a relative hub from the batch file's, `~` expanded by a function each side passes in; `refuse_unreadable` words a file that can't be read; `word_problem` and `word_problems` say problems a line each, severity first. The CLI (`batch_paths`, `orbit batch`) and the TUI (`read_batch_file`, `word_file_error`) use them in place of their own copies. Behaviour is unchanged.
- [The batch view](batches/batch-view.md): a batch file's problems show under the workspace picker as written, never as markup, so a stage titled `[WIP] Map` or a path such as `~/batches/[old]/batch.toml` keeps its brackets; `word_file_error` drops control characters from each message. `NoteLine` (and so `StatusLine`, the pickers' notes and server refusals shown there) now shows every note as plain text.
- [Batches on the wire](protocol/batches.md) and [The batch view](batches/batch-view.md): a batch's `batch: <name>` session name is written once, by `name_batch_session`, which moves from `orbit.agent.domain.batches` to `orbit.protocol.batches`; the batch view's `find_batch_session` uses it, and its `SESSION_PREFIX` is gone. Behaviour is unchanged.
- [The batch view](batches/batch-view.md): a batch session picked from the workspace picker at startup (over a link, or after the chat lost its workspace) keeps the startup handling a workspace pick has. The attach now goes through `OpeningHost.attach_session`, which sends the command orbit was started with once the attach is sent, only once, and `Place.attach_session` takes the `StartupPick` a refusal reopens the session picker with (`resume` at startup), so `esc` there quits. Outside startup nothing changes.
- [The batch view](batches/batch-view.md) and [The workspace picker](workspaces/workspace-picker.md): the TUI starts, stops, resumes and deletes batches. The workspace picker gains a `Start a batch from a file…` row after the batch rows: `enter` asks for a batch file's path on this machine, reads it and its repository list (`read_batch_file` in the new `orbit.tui.batch_files`, off the event loop), shows its problems under the list as `orbit batch check` words them (`word_file_error`) and sends nothing, or sends `StartBatch` and opens the batch's view once accepted and listed. In the batch view, `s` stops the batch, `S` stops it now and `x` deletes it, each of those two after a `y`/`n` confirm, and `r` resumes it, each only in the states it applies to (`can_act`); a refusal shows under the list, and the view's hint lists the keys. The picker's `Change` port now carries the batch commands too (`WorkspaceChange`).
- [The batch view](batches/batch-view.md) and [The workspace picker](workspaces/workspace-picker.md): the TUI shows batches. The workspace picker lists one row per batch, `Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck`, after the clones and before `Add a path or URL…`, and leaves out the workspaces of the batch's repositories and its hub while the batch exists. `enter` on it opens the new `BatchScreen` (`orbit.tui.batches`, with the `BatchList` controller and its rules in `orbit.tui.view.batches`): the batch's line, then a row per repository with its label, stage, state, reason and phase, following `BatchesChanged`, which the router now hands to the navigation (`CatalogState.batches`). `enter` on a repository with a `batch: <name>` session moves the chat there and attaches to it (`Place.attach_session`); on one without, the line under the list says `Not started yet.`; `esc` goes back to the picker.
- [Handoffs to a batch's hub](batches/handoffs.md): a completed hub task whose last merge left its work `rebased` off the base, as when held work's recheck after the rebase failed before the hub heard its state, or the base kept moving on the direct path, now counts failed when read from the hub's snapshot too, not landed. `settle_completed` counts a task's own `merge` landed only if it's `merged`, and the transcript fallback uses the merges `is_unmerged` says, as the held release does; `is_unlanded` and `Hub`'s separate unlanded set are retired.
- [Handoffs to a batch's hub](batches/handoffs.md), [Tasks](protocol/tasks.md), [The handshake](protocol/handshake.md) and [What a session holds](sessions/what-a-session-holds.md): a held hub task whose landing failed is no longer counted landed when the hub's log couldn't be read or its `TaskMerged` had dropped out of the snapshot's 500-event transcript. `TaskState` gains `merge`, the result of its latest `TaskMerged`, which the work lane notes on the task (`TaskBoard.note_merge`, `Tasks.note_merge`) right after publishing each merge, and the session format goes to version 39 (`session-v39.json`; older tasks read with none). The new Domain rule `settle_completed` counts a completed hub task by its own `merge`, and only for one without it by the merges heard; `Snapshot.transcript_unread` says why a transcript couldn't be read, and while it couldn't, `Hub` leaves such tasks in `handoff_tasks` and opens the hub's session again after `RETRY_WAIT`. `MergeResult` moves to `orbit.protocol.models`. Schema regenerated.
- [Handoffs to a batch's hub](batches/handoffs.md) and [Merge holds](verification/merge-holds.md): stacked work released from a hold that fails to land now counts failed for every piece. `WorkLane._report_unmerged` publishes each piece's `TaskMerged` before taking the pieces out of the work waiting, so a `SessionStateChanged` posted meanwhile (a viewer attaching, activity changing) no longer shows pieces released before their merge is heard, which counted all but the first `landed`. Waiting work whose recheck after a rebase fails is now told of as `TaskMerged(result="rebased")`, its detail the failure's reason, where nothing was published before, and `Hub` counts a released task failed when the last merge heard for it didn't merge (the new Domain rule `is_unmerged`), `rebased` included.
- [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): every TUI is told when a batch finishes. The new control-plane event `BatchFinished(name, done, stuck, failed)` goes to every connection welcomed, once each time a batch becomes `finished` (the Domain rule `find_finish`, asked by `Batches` as it keeps a change, after its `BatchesChanged`), so a batch that runs again and finishes again is told again. Every TUI, read-only ones included and whatever session it views, shows a toast and rings the bell once, `Batch bug-sweep finished: 90 done, 7 stuck, 3 failed.`, as news with none stuck or failed and as a warning otherwise (`word_batch_finished` in the new `orbit.tui.view.batch_end`). Schema regenerated.
- [Execution](development/execution.md): the new `orbit.execution.keyed_jobs.KeyedJobs` runs at most one task per key, forgets each as it ends, passes its result to an on-ended callback unless cancelled, reports a job that raises to the event loop's exception handler, and stops all on close. `BatchRunner` and `Hub` use it for their repository and hub jobs rather than creating tasks and done callbacks themselves. Behaviour is unchanged.
- [Handoffs to a batch's hub](batches/handoffs.md): a hub whose open session goes idle while `Hub` is still serving it or attaching to its batch session no longer leaves the batch waiting with its handoffs stalled until another idle in the hub. `Hub.free` notes each batch whose hub job is in flight, and once that job ends, if it left the batch waiting, `Hub` clears that and wakes the runner to drive the hub again, as `BatchRunner._retry_freed` does for repositories. `Hub.forget` now cancels and disowns a deleted batch's hub job, so it can't note the hub waiting or opened for a new batch of the same name.
- [Handoffs to a batch's hub](batches/handoffs.md): a hub task that completes while a named set holds the hub's merges is no longer counted landed at once. `settle_hub_task` and `settle_handoffs` now take the ids of the work `waiting_to_merge` and leave such a task noted; `Hub` tracks that list from the hub's open session's `SessionStateChanged` and its snapshot, and once a task's work no longer waits it is counted by the new `settle_released`: failed if the `TaskMerged` heard for it last didn't land, landed otherwise. As it opens the hub's session, `Hub` also reads the merges the snapshot's transcript logged (the batch runner's driver now notes `waiting` and `merges`), so a held landing that failed while the server was down counts failed. `BatchRunner.observe` now hands a hub session's state change to both the hub and its own hearing.
- [Running batches](batches/running-batches.md): batch tests now pin that `BatchRunner.resume` asks which repositories are being started inside `Batches.change`'s lock: a clone that fails while a resume waits behind another change to its batch is queued again by the resume and cloned anew, not left `failed` as a stale starting set would leave it. Behaviour is unchanged.
- [Handoffs to a batch's hub](batches/handoffs.md) (new), [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): a batch with a `hub` hands stage results to it. When a stage with `handoff` ends `done`, `end_handing_off` queues the filled text (`{repo}`, `{path}`, `{summary}`) in the record (`BatchSummary.handoff_queue`) as the repository moves on; `Hub` in the new `orbit.agent.application.batch_hub` serves the hub, opens its `batch: <name>` session as a repository's is (waiting while its open session is busy or another orbit owns it), adds each queued handoff with `AddTask` and starts the run. It counts each task landed or failed from the hub session's task events and snapshots (`settle_handoffs`) in `BatchSummary.handoffs` (`HandoffCounts(queued, landed, failed)`, zero for records without it). `StopBatch` holds handoffs (`now` cancels the hub's run), `ResumeBatch` adds them, and `orbit batch status <name>` prints `handoffs: 12 landed · 1 failed · 3 queued` for a batch with a hub. The batch runner's driver now notes `TasksChanged` and `TaskChanged`. Schema regenerated.
- [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): the counts `orbit batch start` prints for an update now come from the server: `update_batch` and `start_batch` return a `StartedBatch` whose `update` (`BatchUpdate(added, dropped, kept)` in `orbit.protocol.batches`) the control plane sends as `CommandAccepted.batch_update`. The client's snapshot diff (`tell_start_outcome`) is gone, so a change between greeting and start no longer skews the counts, and an entry the update matched to a held one under another spelling (`is_same_entry`) isn't counted as kept though removed. Schema regenerated.
- [Codes](protocol/codes.md): the `busy` row no longer gives a kept batch's name sent to `StartBatch` as an example, since starting a kept name updates that batch.
- [Running batches](batches/running-batches.md): updating a batch no longer drops a `queued` repository that holds a workspace, such as a URL's clone kept when the batch was stopped mid-start (`hold_stopped`), which left the workspace served for good once the batch was deleted (`list_added` no longer saw it). `update_batch` counts one holding a workspace as started (`_is_started`), so it stays and `orbit batch start` counts it as kept though removed.
- [Running batches](batches/running-batches.md): updating a batch no longer drops a repository the batch runner started while the update read the file's paths. `Batches.start` now takes a callable for the entries being started (the control plane passes `BatchRunner.list_starting`) and asks it inside its lock, just before `start_batch`, rather than taking a snapshot from before the paths were read; `BatchRunner.resume` likewise asks inside `Batches.change`.
- [Running batches](batches/running-batches.md): batch tests now pin that a connection going unanswered as the batch runner carries the batches on at start counts the recovery done (`_recover_owed`): a carried running repository's planner is resumed once, not again when the loop next wakes, and a later batch still starts. Behaviour is unchanged.
- [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): starting a kept batch's name again updates it rather than being refused `busy`. `start_batch` hands it to the new Domain rule `update_batch`: entries it lacks are appended (`queued`, or `failed` `in batch <name>`), queued ones no longer listed and not being started are dropped, started ones stay, `parallel`, `hub` and stages are taken, and once a repository has passed a stage, stages may only be added at the end (`invalid`: `Stages can only be added at the end once a repository has passed one.`), a `done` repository queued again at the first one added. A stopped batch stays stopped; a finished one runs again if anything is left. `Batches.start` takes the entries the runner is starting (`BatchRunner.list_starting`) and reads the facts of the batch's own paths (`list_known_paths`). `orbit batch start` prints `Updated batch <name>: <a> added, <d> dropped, <k> kept though removed (already started).` (`tell_start_outcome`, `word_accepted`). Schema regenerated for `StartBatch`'s description.

- [Running batches](batches/running-batches.md): `BatchRunner` takes its sleep port at construction, in its new `RunnerParts` (`telemetry`, and `sleep: Sleep = sleep_for`), as the other workflows that sleep do, rather than a public attribute tests swap; `PlaneParts.sleep` carries it to the runner the control plane builds, and the runner tests pass their held or failing sleeps in that way. Behaviour and `RETRY_WAIT` are unchanged.
- [Running batches](batches/running-batches.md): runner tests now pin that a repository whose first save fails as it starts is started again by the retry wake alone (`_guarded`'s `_retry_later`), and that a `waiting` repository whose failed start couldn't be saved `queued`, started again before the retry, isn't then saved `queued` or `stuck` under its new start (`_launch` forgetting it from `_unfreed`). Behaviour is unchanged.
- [Running batches](batches/running-batches.md): what the batch runner heard but couldn't save no longer goes undone for good. `BatchRunner` keeps each heard event whose handling raised `StoreFailed`, with those heard after it (`_note_owed`, `_hear_owed`), and handles them again on the retry pass, so a batch session leaving `auto` while saves fail still has its repository `stuck` and its batch finished, and a freed workspace still starts the repositories waiting there. Carrying the batches on at start (`_recover_owed`) is now retried after `RETRY_WAIT` when the store can't save it, before anything heard is handled, and runs just once when it succeeds, so repositories left `cloning` or `waiting` no longer hold their places for good.
- [Running batches](batches/running-batches.md): deleting a stopped batch while the batch runner saves the auto endings it kept of it, after a failed save, no longer kills the runner's loop, which left every batch on the server unmoved until it closed. `BatchRunner._end_noted` now saves a repository's kept endings through `_end_kept`, which stops once its batch's endings are forgotten, and starts no next stage for it.
- [Running batches](batches/running-batches.md): batch tests now pin that `orbit batch stop --now` cancels a coder running in a batch session and leaves its wake-up held `until_message`, and that deleting a batch tells every connection `BatchesChanged` before accepting, ends its running repositories' `orbit.batch.stage` spans `deleted`, and forgets their batch sessions, so an `AutoEnded` from the old session doesn't move a new batch of the same name. Behaviour is unchanged.
- [Running batches](batches/running-batches.md): after `orbit serve` restarts, a `stuck` repository, or a `running` one of a stopped batch, is moved on again once its stage's goal ends `done` in its batch session, rather than its `AutoEnded` being dropped. `BatchRunner._recover` now notes those repositories' batch sessions, found by name in the catalog (`pick_noted`, `find_batch_sessions`), without carrying them on; a connection that goes unanswered while recovering is logged as a failed save is.
- [Running batches](batches/running-batches.md): a batch stopped while one of its repositories' batch session is being opened no longer has that session sent its stage or its carry message afterwards. `BatchRunner._send_or_stick` checks the batch is running just before each command it sends; a stage held back so leaves its repository `queued` (`hold_stopped`), a carried one stays `running`, and the stage's span ends `stopped`.
- [Running batches](batches/running-batches.md) and [The auto depth](planning/auto-depth.md): stopping a batch (`finish`) no longer lets a planner turn running in a batch session re-arm the wake-up as its drafts are accepted, which woke the planner for the next phase. `WorkspaceHost.hold_auto` now calls the new `Autopilot.stop`, which holds the goal `until_message` (`stop_goal`): `arm_goal` arms nothing while it's held, `run_goal` keeps it, and the planner hearing a message, such as the batch's resume, releases it (`hear_message`). `ctrl+s` is unchanged.
- [Running batches](batches/running-batches.md): resuming a batch now requeues its `waiting` and `cloning` repositories, as a restart does (`resume_repo` uses `restart_repo`; a URL keeps its clone), so one left waiting when its open session went idle while the batch was stopped, or cloning across a restart while stopped, no longer holds a place for good; `resume_batch` takes the entries being started and leaves them to their starts. A repository carried on and served just as its batch stops (`_carry_repo`) is `queued` as `hold_stopped` says, rather than left `cloning`.
- [Running batches](batches/running-batches.md): the batch runner's last inline decisions are Domain rules: `pick_freed` (the repositories being started that a freed workspace may affect), `is_waiting`, and `free_start` (how a failed start moves a repository, or none when it isn't in flight and holds no place); `BatchRunner` only asks them, its behaviour unchanged.
- [Running batches](batches/running-batches.md): a repository with several auto endings kept while the store failed now starts its next stage only once all are saved: `BatchRunner._end_noted` relaunches it after its last kept ending, so a stage started by an earlier `done` no longer sets it `running` over the `stuck` a later ending saved. Runner tests now pin that kept endings apply in the order heard, once each when a save fails partway, and that a stage's span ends only once its ending is saved.
- [Running batches](batches/running-batches.md): `orbit batch start --follow` of a batch finished at start, such as one whose only repository another running batch lists, now prints the summary and ends rather than hanging. `start_and_follow` keeps the batch as the last `BatchesChanged` before the server's answer lists it (the new rule `pick_start` in `orbit.headless.batch_progress`) and follows on from it, so it doesn't repeat changes already told.
- [Running batches](batches/running-batches.md): a URL repository whose clone is served but whose start then fails partway, such as its connection ending while its batch session opens, is now `queued` again and starts over from its served workspace, rather than `failed` for good: `fail_start` tells a `cloning` repository with a `workspace_id` from one still cloning.
- [Running batches](batches/running-batches.md): when the store can't save a change, `BatchRunner` now waits `RETRY_WAIT` (10 seconds, through its replaceable `sleep`) and tries again what that left undone, rather than waiting for something more to be heard: a repository whose move as `fail_start` says couldn't be saved is noted and moved so again, freeing its place, and an auto ending that couldn't be saved moves its repository on, so a quiet batch whose last save failed still finishes.
- [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): batches can be stopped, resumed and deleted, and carry on after a restart. The control-plane commands `StopBatch(name, mode)` (`finish` or `now`), `ResumeBatch(name)` and `DeleteBatch(name)` (schema regenerated, with examples) back `orbit batch stop <name> [--now]`, `resume <name>` and `delete <name>`. Stopping starts nothing more and disarms each running repository's auto wake-up through the new backend-only `WorkspaceHost.hold_auto`, leaving its work to finish (`--now` also sends `CancelTurn` for the work and planner lanes); a stage done while stopped queues its next stage. Resuming requeues `failed` repositories, re-adds those `stuck: workspace removed`, reopens those `stuck: switched to another session` once the open session is idle, and sends each running planner the resume message. Deleting refuses a running batch (`busy`: `Stop the batch first.`), drops the record through the new `BatchStore.delete_batch`, keeps the sessions and removes the workspaces the batch added, skipping those the server refuses. A running repository whose batch session leaves `auto`, whose workspace is removed or whose workspace opens another session is `stuck` with that reason. On start, `BatchRunner` restarts running batches' `queued`, `cloning` and `waiting` repositories from adding and has each running one's batch session run its tasks or hear the resume message; stopped batches stay stopped. The rules are in `orbit.agent.domain.batches`.
- [Spans](telemetry/spans.md): "The spans" now lists `orbit.batch.stage`, each stage a batch's repository runs, starting its own trace, with its attributes, linking to [Running batches](batches/running-batches.md), which now says the span starts its own trace.
- [Running batches](batches/running-batches.md): runner tests now pin that auto ending in another session of a repository's workspace, such as the user's own, leaves a `running` or `stuck` repository where it is. Which repositories an `AutoEnded` moves (`pick_ended`), whether a moved one starts its next stage (`is_relaunched`) and why adding a path fails (`find_add_failure`) are now Domain rules in `orbit.agent.domain.batches`, with table tests.
- [Running batches](batches/running-batches.md): a repository whose workspace is freed (its open session going idle, or `OwnershipTaken`) while its start is in flight no longer waits for good once that start saves `waiting` from what it read before: `BatchRunner` notes the repositories in flight in that workspace and starts each again once its start ends, if it's left `waiting`. Which events free a waiting repository and which repositories they start again are now the Domain rules `can_free_waiting` and `pick_waiting` in `orbit.agent.domain.batches`.
- [Running batches](batches/running-batches.md): a repository whose start fails partway, such as its connection to the control plane ending while it clones or once its stage is set, no longer holds its place for good. `BatchRunner` ends its stage's span (`failed`) and moves it as the new Domain rule `fail_start` says (`cloning` to `failed`, `running` to `stuck`, with the error's message; `waiting` back to `queued`), then fills the places free once the job is forgotten. An `AutoEnded` the store can't save is kept per repository and applied, in order, once anything more is heard, its span ended only after it's saved.
- [Running batches](batches/running-batches.md): `start_batch` settles the batch it starts as `put_repo` does, so a batch whose every repository fails `in batch <name>` at start is `finished` at once rather than `running` forever; `orbit batch status` shows it finished, `--follow` ends, and it no longer holds its entries against later batches.
- [Code types](development/code-types.md): the Domain row and the headless rules contract now list `orbit.headless.batch_status` and `orbit.headless.batch_progress`, as the `layers` skill and `pyproject.toml` do.
- [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): `StartBatch` confines `file://` entries to `browse_root` as `AddWorkspace` does: `Batches._read_facts` confines each URL entry's `local_clone_source` (percent-decoded, host ignored), refusing `invalid` outside the root. Remote URLs are accepted as before.
- [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): `start_batch` fails an entry `in batch <name>` when an unfinished batch lists the same repository by another path (inside it, with a trailing slash, through a symlink, or a copy with a matching fingerprint), not only the same text. The rule `is_same_entry` in `orbit.agent.domain.batch_file`, which `drop_repeats` now uses too, decides it; `Batches.start` reads the facts of the paths `list_held_paths` names of the kept unfinished batches inside its start lock. URLs still match by text.
- [Running batches](batches/running-batches.md): `orbit serve` runs batches. `BatchRunner` in `orbit.agent.application.batches` keeps at most `parallel` repositories of each in flight, adds each workspace as its turn comes (cloning a URL; `added` when the batch served it), waits while another orbit owns it or its open session is busy, opens the `batch: <name>` session, sets the planner to `auto` and sends each stage's goal and definition of done, moving on as `AutoEnded` says: the next stage, `done`, or `stuck` with the ending in words, picked up again at the front of the line once its stage ends `done`; a batch is `finished` once every repository is settled. It drives the hosts through in-process connections (`orbit.agent.application.batch_frontend`) and hears them at `ControlPlane._deliver`; its rules are in `orbit.agent.domain.batches`, and each stage is an `orbit.batch.stage` span. `orbit batch start --follow` and `orbit batch status <name> --follow` print each change and a summary line, exit 130 on Ctrl+C and 1 on a lost connection.
- [Batches on the wire](protocol/batches.md): the server's in-memory list of batches, which `BatchesChanged` and the Catalog carry, is now computed by the domain rule `put_batch` in `orbit.agent.domain.batches` (a batch with a kept name replaces it in place, a new one is appended), the order the SQLite store lists them in; `Batches.start` saves, then applies it. A store contract test pins that the store lists batches as `put_batch` puts them.
- [Running batches](batches/running-batches.md): what `orbit batch` makes of the control plane's events (the catalog, the answer to `StartBatch`, refusals of its own commands, links failing) moved from `orbit.headless.batch_run` into the rules module `orbit.headless.batch_progress`, in the headless rules contract; `batch_run` and `overview_run` share one `pump_events`. What `orbit batch start` prints is unchanged.
- [Running batches](batches/running-batches.md) and [Batch files](batches/batch-files.md): a repository listed twice, word for word or as the same repository by top level or fingerprint, is queued once. The new `drop_repeats` in `orbit.agent.domain.batch_file` drops the later entries; `orbit batch start` sends the batch without them, and `start_batch` drops them from the kept batch rather than failing them. Tests now pin that a `stopped` batch holds its repositories, that the reason names the earlier of two unfinished owners, and that of two same-name starts at once the second is refused `busy`.
- [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): the server confines `StartBatch`'s paths as it does `AddWorkspace`'s. A path entry or hub that isn't absolute, or that resolves outside `browse_root` (through `..` or a symlink, or by its repository's top level), is refused `invalid` before anything is kept or told. The server then reads each path's facts through the new `WorkspaceSource.read_path_facts` (which `ServedWorkspaces` runs off the loop) and applies `check_batch`'s errors, so a hub that isn't a git repository is refused `invalid`. [Batch files](batches/batch-files.md) now points to the messages that carry `BatchSpec`.

- [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): one `batches` row that isn't a valid `BatchSummary`, such as a newer orbit's or a corrupt one, no longer refuses every `Hello` and catalog: `orbit.agent.external.sqlite_batches.listed` logs and skips it, keeping the others in their order, while loading it by name still raises `ReadFailed`. When the store can't be read at all, the control plane's catalog lists no batches (logged, and not cached, so the next read tries again) and `StartBatch` is refused `internal`. `FakeBatchStore` takes `list_fails`, and the store contract tests check that an unreadable store refuses the list with `ReadFailed`.
- [Batch files](batches/batch-files.md): one classifier, `classify_entry` in `orbit.protocol.batches`, tells a repository-list entry's kind (`clone_url`, `other_scheme` or `path`) for the protocol's bad-URL rule, `list_named_paths`, `check_batch` and `make_paths_absolute`, so an entry like `dir/x://y` is a path everywhere and is anchored at the list's directory. The CLI anchors the list's file with `make_path_absolute` from `orbit.agent.external.batch_paths` rather than its own copy.
- [Batch files](batches/batch-files.md): `orbit batch check` reports a batch file or repository list that isn't text in the expected encoding, such as a binary file, as it does one it can't read (exit 2 with `Can't read the batch file …`, and exit 1 with `Can't read the repository list …`), rather than dying with a `UnicodeDecodeError` traceback.
- [Batch files](batches/batch-files.md): `find_spec_problems` refuses the hub in the repository list only when the hub and the entry are both absolute paths, so a relative hub (anchored at the batch file) and a relative entry (anchored at the list) of the same text, such as `findings` with `repos = "lists/repos.txt"`, no longer refuse a valid batch; `check_batch` still flags an entry that resolves to the hub. CLI tests now pin anchoring entries at the list and the hub at the batch file, and `~` expansion.
- [Running batches](batches/running-batches.md) and [Batches on the wire](protocol/batches.md): `orbit serve` keeps batches. `StartBatch` (a control-plane command) is checked by the batch file's rules and kept, by `orbit.agent.application.batches.Batches` over the new `BatchStore` port, as a `BatchSummary` in state `running` with each repository `queued` (or `failed: in batch <name>` when an unfinished batch has it), in the `batches` table of store migration 19 (`orbit.agent.external.sqlite_batches`; the plan's migration 20, but the schema stood at 18); `BatchesChanged` reaches every connection and the `Catalog` lists `batches`. `orbit batch start <file>` and `orbit batch status [name]` join the running `orbit serve`, with status lines from `orbit.headless.batch_status`; a local orbit refuses batches. The TUI ignores `BatchesChanged` for now.
- [Batch files](batches/batch-files.md): the new Batches area. A batch file is TOML (`name`, `repos`, `parallel`, `hub`, `[[stages]]` with `title`, `goal`, `done` and `handoff`) with a repository list beside it; `orbit.protocol.batches` holds `BatchSpec`, `StageSpec`, `BatchProblem`, `parse_batch_file` and `find_spec_problems`, `orbit.agent.domain.batch_file` the path rules in `check_batch`, and `orbit batch init` and `orbit batch check` write a template and check one.
- [Batches requirements](plans/00059-feature-batches.md): planned batch work across many repositories, and verification that runs only the checks a change needs within the machine's limits.
- [A role's runtime](configuration/runtime.md): the page, `RUNNERS`' docstring and the test helper `know_runtime` say that adding a runtime takes two entries, its name in the domain's `RUNTIME_NAMES`, which config and role validation read, and its launcher in `RUNNERS`, in the same order, rather than one. Behaviour is unchanged.
- [Exporters](telemetry/exporters.md): `orbit.telemetry.exporters`' `_exporters`, `_http` and `_grpc` take the `flush_wait` `timedelta` rather than a float of seconds, which they convert with `.total_seconds()` only in the OTLP exporters' constructor calls. A test checks that the OTLP span exporter over HTTP and over gRPC built by `started` stores the flush wait's seconds as its timeout. Values and behaviour are unchanged.
- [A role's runtime](configuration/runtime.md): `orbit.agent.external.runtimes.RUNNERS` maps each runtime to its launcher class once, and `describe_runtimes`, `list_runtime_capabilities` and `list_full_model_ids` derive the descriptions, capabilities and full-id rules from it, in place of the parallel tables `RUNTIME_DESCRIPTIONS`, `RUNTIME_CAPABILITIES` and `FULL_MODEL_IDS`. The CLI's `RUNTIMES` table gives way to `build_launcher`, which builds a runtime's launcher from its class in `RUNNERS`; the tests register a fake runtime by naming it in the domain's `RUNTIME_NAMES` and giving it a launcher there. Wording, checks and their order are unchanged.
- [A role's runtime](configuration/runtime.md): both runners build the hint for a missing executable from their `RuntimeDescription` with `describe_missing_executable`, so Claude's now names `claude` (`Is the Claude CLI (claude) installed and on PATH?`) and follows a changed executable, as Kiro's did. `orbit.cli.runtimes`' start-up checks call the description they read `description`.
- [Exporting and warnings](telemetry/exporting.md) and [Usage limits](tasks/usage-limits.md): the flush wait and the usage monitor's delays travel as `timedelta`s rather than unit-named floats: `start_telemetry`, `started`, `otel_telemetry`, `OtelTelemetry` and `OtelLogs` take `flush_wait`, converted to the SDK's milliseconds once each by `convert_to_millis` in `orbit.telemetry.otel`; `next_delay` returns a `timedelta`, `refresh_due` takes `since_last_fetch`, and `UsageRateLimited.retry_after` is a `timedelta`, which `usage_api` builds from `Retry-After`, clamped to `MAX_RETRY_WAIT` and dropped when it isn't a finite, positive number. Values and behaviour are unchanged.
- [The observability stack](telemetry/observability-stack.md): the Agent analysis panels' tests now tie each panel to what orbit records: every label in a tool-call panel's `by (...)` clauses and matchers must be one of `TOOL_CALL_KEYS` with dots as underscores, the decisions panel's must be `DECISION_KEYS`, the logs panel's severities must be the names of the severity numbers orbit writes for warnings and errors (`orbit.telemetry.otel.SEVERITIES`, now public), and its logger label the attribute `log_lines` writes (`LOGGER_KEY`). The dashboard is unchanged.
- [Running agents on Claude Code](runtimes/claude.md): a Claude turn keeps only the last 64 KiB of the CLI's stderr, drained by `StderrTail` in `orbit.agent.external.cli_turns`, rather than all of it, so a crash message carries only that tail. The [ACP client](runtimes/acp-client.md) uses the same `StderrTail` in place of its own drain; `STDERR_TAIL` moves to `cli_turns`. Kiro's tail and its empty string when stderr isn't piped are unchanged.
- [A role's runtime](configuration/runtime.md): each runner class carries a static `description` (`RuntimeDescription`: its name in the notes, executable, install hint and, for Kiro only, minimum version), and `orbit.agent.external.runtimes.RUNTIME_DESCRIPTIONS` builds one table from them. The CLI's `RUNTIMES` keeps only the launcher factories, the runners use their declared executable as their default command and crash name, and the pause and outage notes take the runtime's name from `Agents.runtime_names`, which the CLI fills from the table, in place of `usage_limits`'s own copy; a `RuntimeStop` carries that name. `CLAUDE` is the protocol's `DEFAULT_RUNTIME`. Wording, checks and their order are unchanged.
- [Code types](development/code-types.md): module-level duration constants are `timedelta`s named for what they are, not for their unit: `VERSION_WAIT`, `PROBE_WAIT`, `PING_INTERVAL`, `FLUSH_WAIT`, `SHUTDOWN_GRACE`, `FETCH_TIMEOUT`, `TICK_INTERVAL`, `SETTLE_WAIT`, `POLL_INTERVAL`, `STOP_GRACE`, `STATUS_WAIT`, `REFRESH_INTERVAL`, `MIN_REFRESH_INTERVAL` and `MAX_RETRY_WAIT`, each passing `.total_seconds()` where a library takes a float. A new contract in `tests/test_contracts.py` fails on a module-level `*_SECONDS` or `*_MS` constant unless it's on a short allow-list of values crossing a boundary, such as `TOOL_TIMEOUT_MS`. Values and behaviour are unchanged.
- [Code types](development/code-types.md): the noun baseline's size is pinned by `NOUN_BASELINE_SIZE` in `tests/test_contracts.py`, so adding a name to `nouns` fails a test, as does removing one without lowering the constant. The ACP and Kiro adapters' functions are renamed as verbs: `AcpConnection.read_messages` ([ACP client](runtimes/acp-client.md)), `build_kiro_acp_agent_config`, `build_kiro_env`, `_start_call`, `_end_call` and `_translate_update`, and the CLI's `_check_on_path`; behaviour is unchanged.
- [The observability stack](telemetry/observability-stack.md): the Orbit dashboard has a new "Agent analysis" row: tool-call failure rate over the time range by tool, role and runtime, the top 10 failing tools by error count, tool-call duration p95 by tool with exemplars on, the user's decisions by command and decision, and orbit's recent warnings and errors from its `orbit.log` records in Loki. The concept gives TraceQL and LogQL examples for finding failing tool calls. The other rows and panels are unchanged.
- [Metrics](telemetry/metrics.md): a test now checks that every point of each of the ten metrics recorded from spans carries exactly one exemplar naming the trace and span id of the span it was recorded from, so a recording that drops its context fails a test. Metrics and their exemplars are unchanged.
- [The observability stack](telemetry/observability-stack.md): Prometheus runs with `--enable-feature=exemplar-storage`, so the exemplars orbit's metrics carry over OTLP are kept, and Grafana's Prometheus data source links an exemplar's `trace_id` to the Tempo data source, so an exemplar opens its trace (turn on Exemplars in a panel's query options). The collector's metrics pipeline already passes exemplars through. Retention, networks and the other data sources are unchanged.
- [Metrics](telemetry/metrics.md): metrics recorded from spans carry exemplars, the meter provider sampling them with a trace-based filter: `MetricsFromSpans` records each point in a context holding the span it comes from, so its exemplar names that span's trace and span id (an `orbit.tasks` point its `orbit.task` span, an `orbit.tool.calls` point its `orbit.tool.call` span). The live gauges carry none. The file exporter writes exemplars' trace and span ids in hex, as OTLP JSON does. Metric names, attributes, buckets and values are unchanged.
- [Metrics](telemetry/metrics.md): each ended `orbit.command` span that was accepted and carries an `orbit.decision` adds 1 to `orbit.decisions`, a counter in `{decision}`, by `orbit.command.type` and `orbit.decision` (`orbit_decisions_total` in Prometheus); refused commands and commands that decide nothing, such as `SendMessage`, count none. Other metrics are unchanged.
- [Command spans](telemetry/command-spans.md): which task, agent, trigger, consultation or tool call a command targets, and the decision it makes, are decided by `find_named_task`, `find_decision` and the `find_target_*` lookups in the new Domain module `orbit.agent.domain.command_targets`, with their own table tests, rather than in `command_trace`, which only maps them onto the `orbit.*` attributes; the control plane reads the named task from Domain. Span attributes are unchanged.
- [Command spans](telemetry/command-spans.md): `orbit.task.status` is read only from the session the command is for, or from the open session when the command names none and its connection views none, so a command for a saved session or any other no longer carries the status of the open session's task of the same id; `WorkspaceHost.find_task_status` takes the session. Other attributes, outcomes and handling are unchanged.
- [Metrics](telemetry/metrics.md): each ended `orbit.tool.call` span records `orbit.tool.calls`, a counter in `{call}`, and `orbit.tool.call.duration`, a histogram in `s` with buckets from 0.05 to 600 seconds, both by `gen_ai.tool.name`, `orbit.tool.outcome` (`unfinished` calls included), `orbit.role` and `orbit.runtime`; `orbit.tool.program` is never their attribute. In Prometheus they are `orbit_tool_calls_total` and `orbit_tool_call_duration_seconds` ([The observability stack](telemetry/observability-stack.md)). Other metrics and their buckets are unchanged.
- [Command spans](telemetry/command-spans.md): each `orbit.command` span names what its command targets, refused or not: `orbit.task.id` (`AcceptTask`, `EditTask`, `RemoveTask`), with `orbit.task.status` as the task stood just before the command, absent when there's no such task; `orbit.agent.id` (`CancelAgent`), `orbit.trigger` (`FireTrigger`), `orbit.consultation.id` (`DecideApproval`) and `orbit.tool_call.id` (`DecideToolCall`); and `orbit.decision`: `added`, `accepted`, `edited`, `removed`, `cancelled` (`CancelAgent`, `CancelTurn`), `released`, or the user's own `allow`, `allow_hour` or `deny`. They're decided by `name_targets` in `command_trace`, with table tests; no message text or prompt goes on the span.
- [Agent spans](telemetry/agent-spans.md): which tool calls carry `orbit.tool.program`, a shell tool's call with a string `command`, is decided by `find_tool_program` in `orbit.agent.domain.shell_commands`, with its own table tests, rather than in the tracing workflow; the shell tools and the argument's key are private to that module. Span attributes are unchanged.
- [Kiro fixtures](development/kiro-fixtures.md): `shell.jsonl` records a real Kiro V3 shell call, which confirms that Kiro's ACP updates name its shell tool by the title `Run Command`, with no `_meta.kiro.toolName`, and carry the command as a string in `command`; the Kiro test of `orbit.tool.program` ([Agent spans](telemetry/agent-spans.md)) now feeds that recorded call rather than a hand-written one. The capture script captures only the fixtures named as its arguments.
- [Agent spans](telemetry/agent-spans.md): `orbit.tool.program` is kept only when the command's first word is shaped like a program's name, at most 64 characters of letters, digits, `.`, `_`, `+` and `-` along a path free of whitespace and shell syntax ([Spans](telemetry/spans.md)), so a PowerShell `$env:KEY="secret"` or a quoted script no longer reaches a span; `find_shell_program` reads only the words up to the program, so a long heredoc isn't tokenised whole and unbalanced quotes after the program no longer drop it (`echo "unterminated` gives `echo`).
- [Agent spans](telemetry/agent-spans.md): a `ToolCallStarted` repeating the id of a call still open ends the earlier `orbit.tool.call` span as `unfinished` before it opens a new one, as a repeated `TurnStarted` does for turns, so the earlier span is no longer left open and unexported.
- [Agent spans](telemetry/agent-spans.md): a tool call to a shell tool (Claude's `Bash` or `PowerShell`, Kiro's `Run Command`) with a string `command` argument carries `orbit.tool.program` on its `orbit.tool.call` span: the program its command runs first, leading `NAME=value` assignments skipped and any directory stripped (`FOO=1 uv run pytest` → `uv`), absent when it can't be found, decided by `find_shell_program` in `orbit.agent.domain.shell_commands`. It's the one thing of a tool's arguments on any span ([Spans](telemetry/spans.md)), and never a metric label. Other tools' spans are unchanged.

- [Agent spans](telemetry/agent-spans.md): each tool call an agent's process reports, on every runtime, is an `orbit.tool.call` span, a child of the open turn's `orbit.agent.turn` span (else of its `orbit.agent.process`), with `gen_ai.operation.name = "execute_tool"`, `gen_ai.tool.name`, `gen_ai.tool.call.id`, the agent's id, role and runtime, and `orbit.tool.outcome`: `ok`, `error` (with `error.type = "tool_error"` and the span failed) or `unfinished` when its turn or process ends first. A `ToolCallFinished` with no open call makes no span. Both tool events are published with the call's span current, so their envelopes and `orbit.event` records point at it. No arguments or output go on the span.
- [Agent spans](telemetry/agent-spans.md): a planner turn started fresh after its saved conversation couldn't be resumed opens an `orbit.agent.turn` span in the fresh process too, on the `TurnStarted` it doesn't publish again, so that process's events and `TurnFinished` point at a turn span carrying `orbit.turn.reason` and the turn's usage, rather than the bare process span.
- [The conversation a session keeps](sessions/event-log.md): the hidden events are named once, as `HiddenEvent` and `HIDDEN_EVENTS` in `orbit.protocol`, which the TUI's routing now reads, and `HIDDEN_EVENT_TYPES` is derived from their `type` names, so a new hidden event can't be left out of history reads while rendered live, or the reverse. Its value, `reasoning_message`, is unchanged.
- [Agent spans](telemetry/agent-spans.md): each turn an agent's process reports, on every runtime, is an `orbit.agent.turn` span, a child of its `orbit.agent.process`, with the turn's id, the agent's id, role and runtime, `orbit.turn.reason` (its `TurnFinished`'s, or `unfinished` when the process ends first) and, when the turn reports usage, the `gen_ai.usage.*` and `orbit.cost.*` attributes task spans carry; a turn ending in `error` is failed. A turn's events are published with its span current, so their envelopes and `orbit.event` records point at it rather than the process span ([How traces connect](telemetry/traces.md)).
- [The conversation a session keeps](sessions/event-log.md): the transcript read on opening a session and each `HistoryPage` leave out the events no frontend shows, named once as `HIDDEN_EVENT_TYPES` in `orbit.protocol` (`reasoning_message`), so their 500 and 200 count only events shown, and `more` is false when only hidden events lie earlier ([Paging through history](protocol/history.md)). Reasoning stays in the event log, its size and trimming, and telemetry; reads after a `seq` are unchanged.
- [Kiro's ACP updates](runtimes/kiro-acp-updates.md): Kiro's joined `agent_thought_chunk`s are released as `ReasoningMessage`s instead of `AssistantMessage`s, so its thoughts are stored and sent to telemetry as reasoning, like Claude's, and no longer show in the TUI as answer text. Joining, ordering and message chunks are unchanged.
- [Conversations](protocol/conversations.md): an agent's reasoning is published as a new `ReasoningMessage(turn_id, agent_id, text)` event, stored in the session log and sent as an `orbit.event` record ([Content logs](telemetry/content-logs.md)), but shown nowhere in the TUI and ignored by `orbit overview`. Claude Code's thinking blocks with text become one each, in stream order; blank and redacted thinking make none ([Running agents on Claude Code](runtimes/claude.md)). Additive: older frontends skip it, and `PROTOCOL_VERSION` stays ([Compatibility](protocol/compatibility.md)).
- [Content logs](telemetry/content-logs.md): each launch an agent is handed, a task agent's run or a planner turn, on any runtime, is sent as an `orbit.agent.launch` log record under its `orbit.agent.process` span, its body the prompt, the instructions the desk built, the model, effort, workspace level, web access, the skills delivered and the orbit tools it may call, with the agent's id, task (never the planner's), role, runtime, workspace and session. Log-only: no event, nothing stored. `AgentDesk.carry_trace` is now `give_launch`.
- [Redacting and cutting telemetry text](telemetry/redaction.md): bounded slicing no longer cuts at a `,` or `;` in a URL password longer than 4096 characters on either side of it, such as `https://u:` and 5000 `p`s, a comma and 5000 `q`s before `@host`, which used to leave the password unredacted in a slice; when 4096 characters before or after hold only userinfo characters, the check counts the `://` or `@` as beyond them, and the string is redacted whole.
- [Redacting and cutting telemetry text](telemetry/redaction.md): a URL's userinfo ends at a quote, `<`, `>`, a bracket or a backslash as well as at `/`, whitespace, `?` or `#`, so a password-bearing URL with no path in compact JSON or markup, such as `{"url":"https://u:p@h","email":"me@x.org"}`, keeps its host and the text after it, where the redaction used to run on to a later `@`.
- [Redacting and cutting telemetry text](telemetry/redaction.md): a URL password holding `,`, `;` or an unencoded `@`, such as `https://alice:pa,ss@host/r`, and a user holding `,` or `;`, are redacted whole as `[redacted:url-credential]`, where they used to reach records unredacted or partly kept; bounded slicing no longer cuts at a `,` or `;` inside a URL's userinfo.
- [Content logs](telemetry/content-logs.md): orbit's own warning and error log lines, on the `orbit` logger, are also sent as `orbit.log` log records under orbit's current span, `WARN` or `ERROR`, with the message and any traceback in the body, redacted and cut, and the logger's name as `orbit.logger`; by `orbit serve` and `orbit chat` alike, whenever a log pipeline runs. Info and debug lines, the `opentelemetry` logger's, and lines logged while records are exported are never sent, so a failing export can't loop ([Exporting and warnings](telemetry/exporting.md)).

- [Redacting and cutting telemetry text](telemetry/redaction.md): the userinfo of a URL with a password, `scheme://user:password@`, is redacted as `[redacted:url-credential]`, anchored on the `://` and `@` around it, so an `AddWorkspace` URL holding a credential no longer reaches `orbit.command` or `orbit.event` records with its password, whether the command is accepted or refused. URLs without a password, such as `ssh://git@host/repo` and `git@host:path`, stay as they are.
- [Agent telemetry](telemetry/agent-telemetry.md): the rule that the planner's `plan` task id is no task, left out as `orbit.task.id`, is decided once, by `attribute_task` in `orbit.agent.domain.agents`, for both the Claude CLI's resource attributes and orbit's `orbit.event` records ([Content logs](telemetry/content-logs.md)), so Grafana's Tempo→Loki link joins them on the same task ids.
- [Content logs](telemetry/content-logs.md): every command the control plane handles, connection plumbing included, is sent whole as an `orbit.command` log record under its command span once its outcome is known, with its type, command id, workspace, session, client, outcome and, when refused, code; `INFO` when accepted, `WARN` when refused, `ERROR` when refused as `internal` ([Command spans](telemetry/command-spans.md)).
- [Content logs](telemetry/content-logs.md): every event orbit publishes, but for those answering one connection, greetings and re-sends for a viewer, is also sent whole as an `orbit.event` log record, from a workspace's outbox and the control plane's, with its type, `seq`, workspace, session, agent, turn and tool-call ids, and the task, role and runtime the agent desk knows of the agent; `WARN` for a failed tool call, `ERROR` for an `ErrorOccurred`. An agent's own events now publish with its `orbit.agent.process` span current, so their envelopes and records point at it ([How traces connect](telemetry/traces.md)). Loki takes lines up to 1 MB with raised ingestion limits, and Tempo's logs link also finds orbit's records by trace id ([The observability stack](telemetry/observability-stack.md)).

- [Exporting and warnings](telemetry/exporting.md): log records redact every running agent's token as `[redacted:orbit-token]`. `Telemetry` gains `hide(value, kind)` and `forget(value)`; `OtelTelemetry` redacts the values hidden beside the OTLP header values, and the agent desk hides each agent's token when it opens the agent and forgets it when it closes it, so only live agents' tokens are held. `NoTelemetry` ignores both.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `prepare_body` leaves a dataclass's `field(repr=False)` fields out, as its repr did, so a hidden token no longer reaches a log body, and marks a value met again inside itself, such as a self-referencing dataclass, dict or list, as `[cycle: <type>]` where it used to recurse until `RecursionError`.
- [Exporters](telemetry/exporters.md): with `exporter = "file"` and `content_logs` on, log records go to `telemetry/logs-*.jsonl` in the state directory, one OTLP JSON `ExportLogsServiceRequest` per line, readable by you alone and rotated as the span and metrics files are (`OtlpJsonLogsFileExporter`); cutting, redaction, the oversize record and the dropped-records warning behave as over OTLP. `"console"` still writes none.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `prepare_body` no longer loses values when dict keys JSON can't hold collide: a marker already taken, by an earlier key of the same type or a string key equal to it, is numbered, such as `[unserialisable: tuple #2]`, so two tuple keys keep both values and a string key equal to a marker stays as it is.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `prepare_body` prepares a `set` or `frozenset` item by item, as a list sorted by each item's JSON text, and a dataclass instance as a mapping of its fields, so bytes they hold become `[unserialisable: bytes]` rather than a repr whose escapes hid a secret from redaction. Other objects still become their redacted, cut `str`.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `prepare_body` redacts every structured authorization header shape: `proxy-authorization` as well as `authorization`, header names and values as `bytes` (ASGI raw headers), multi-valued headers as a list or tuple, leading whitespace, and any scheme: `Bearer` credentials become `[redacted:bearer-token]`, `Basic` and other schemes' credentials, and a bare credential, `[redacted:authorization-credential]`, keeping the scheme word as written.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `prepare_body` redacts only a head and a tail slice of a string far longer than `log_field_kb`, at edges no secret can straddle, so it gives the same cut as redacting the whole string, but the marker counts the middle unredacted. A 5 MB field takes 31 ms instead of 1,066 ms (`benchmarks/test_prepare_body.py`). Text with a `-----BEGIN` line before its tail is still redacted whole. Known secrets are compiled once for each set of secrets, not for every string.
- [Exporters](telemetry/exporters.md): startup tests over the collector pin that `started` passes `log_field_kb` in KB to the log pipeline: at 1 a text field arrives cut to a 512-byte head and tail around the marker, and at 0 a field of 4 KB or 200 KB arrives whole.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `Telemetry.record` over OTLP no longer raises on a body JSON can't hold: `prepare_body` turns `bytes` and `bytearray` values, and dict keys other than strings, numbers, bools and `None`, into a marker naming the type, such as `[unserialisable: bytes]`, never the repr, and `prepare_record` serialises with that marker as its fallback.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `prepare_record` in `orbit.tracing.redaction` decides a log record's body text, its size and its `orbit.log.oversize` replacement, which `OtelLogs.emit` now only sends; the replacement keeps only the attributes that are ids (bools, numbers, strings of at most 256 bytes), `orbit.log.name` and `orbit.log.size`, so a record made too large by a big attribute no longer has an equally large replacement ([Exporting and warnings](telemetry/exporting.md)).
- [Redacting and cutting telemetry text](telemetry/redaction.md): `prepare_body` fails closed: the bearer token of a string under an `authorization` key, or in an `("authorization", …)` pair, any case, is redacted, and any value but a string, number, bool, `None`, mapping or sequence, `bytes`, sets and dataclasses included, becomes its `str` and is redacted and cut, where it used to pass through untouched.
- [Redacting and cutting telemetry text](telemetry/redaction.md): secrets inside escaped text are redacted too: a token after an escape such as `\n`, `\t`, `\"` or `%3D`, a bearer token in `{\"Authorization\": \"Bearer …\"}`, and the body of a private key whose line breaks are literal `\n` escapes, as in a JSON `private_key` field.
- [Exporting and warnings](telemetry/exporting.md): `Telemetry.record` emits OpenTelemetry log records, their bodies JSON redacted and cut, tied to `parent` or the current span, an `orbit.log.oversize` record in place of one over 1 MB; over OTLP only, while the new `[telemetry] content_logs` is on, each text field cut past `log_field_kb` ([Turning telemetry on](telemetry/turning-on.md), [Exporters](telemetry/exporters.md)); closing flushes them and warns `Telemetry dropped N log records it couldn't export.`; `OTEL_EXPORTER_OTLP_LOGS_ENDPOINT` and `_HEADERS` apply. Nothing records any yet.
- [Code types](development/code-types.md): the layers map and [Architecture](development/architecture.md) name `orbit.tracing.redaction` as pure Domain rules for what telemetry text may carry, and note that its cut marker shares its shape with `orbit.agent.domain.storage._cut_text`'s, kept in step by hand.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `prepare_body` now walks tuples and every other mapping and sequence, not only dicts and lists, so a tuple argv holding a bearer token or an `sk-` key no longer keeps it; it returns a tuple for a tuple, a dict for a mapping and a list for another sequence, and leaves `bytes` as they are.
- [Redacting and cutting telemetry text](telemetry/redaction.md): bearer tokens in `Authorization` headers printed as JSON (`{"Authorization": "Bearer …"}`), as a Python repr, or with `=` are now redacted too, keeping the header and its quotes as written.
- [Redacting and cutting telemetry text](telemetry/redaction.md): a private key without its END line, as a head-and-tail cut or `head id_rsa` leaves it, has its body redacted to the end of its base64 lines, and END lines are found once, so many BEGIN lines without one no longer cost a rescan of the text each; tests pin that a key stops at its first END line and a bearer token before a quote, comma or semicolon.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `redact_text`'s secret patterns match only where their prefix starts a token, so kebab-case names such as `risk-assessment-framework-v2` or `task-management-service-api` are no longer partly redacted; tests pin the 8-character known-secret threshold and the bytes, KB and MB boundaries of `cut_text`'s marker.
- [Agents' own telemetry](telemetry/agent-telemetry.md): Claude Code agents sending telemetry no longer inherit `OTEL_LOG_RAW_API_BODIES`, `ENABLE_BETA_TRACING_DETAILED` or `BETA_TRACING_ENDPOINT` from orbit's environment, which would send whole API bodies, tools' inputs and model output past orbit's redaction, or to another endpoint; a test pins that an inherited `TRACEPARENT` or `TRACESTATE` never reaches them.
- [Redacting and cutting telemetry text](telemetry/redaction.md): `orbit.tracing` gains `redact_text`, `cut_text` and `prepare_body`, pure functions that replace known secrets and prefix-anchored secret patterns with `[redacted:<kind>]` and cut long text to its head and tail around `… N KB cut by orbit's <setting> …`; nothing calls them yet.
- [Agents' own telemetry](telemetry/agent-telemetry.md): Claude Code agents sending telemetry also send the CLI's beta traces (`CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`, `OTEL_TRACES_EXPORTER=otlp`), their spans nested under the agent's `orbit.agent.process` through `TRACEPARENT`, which `AgentLaunch` now carries; they never get the content opt-ins `OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_TOOL_DETAILS` or `OTEL_LOG_TOOL_CONTENT`, even from orbit's environment.
- [Agent-analysis telemetry requirements](plans/00058-feature-agent-analysis-telemetry.md): the plan for sending the conversation, agents' tool calls and reasoning, and the user's decisions to Loki, with turn and tool-call spans and metrics beside them.
- [Guards](triggers/guards.md): `TaskBoard.list_waiting` is now `list_unsettled`, and the docs beside each use of `UNSETTLED_STATUSES` call it the tasks yet to settle: pending, running or verifying. Which tasks count, and their order, are unchanged.
- [Architecture](development/architecture.md): `check_removable` names the sessions other frontends view with `noun`, and a contract fails on any wording picked by whether a count is one outside its allow-list of ones that also inflect a verb or pronoun; every message reads as before.
- [Architecture](development/architecture.md): the backend and `orbit overview` use `UNSETTLED_STATUSES` from `orbit.protocol` directly; the aliases `board.WAITING` and `task_landing.UNFINISHED` are gone, and `bundle_progress`'s own set is `_UNSETTLED_OR_DRAFT`. Which statuses count is unchanged.
- [Running agents on Kiro](runtimes/kiro.md): `read_version` in `orbit.agent.external.runtimes` asks for a runtime's version with one blocking `subprocess.run` call and its timeout, in place of an event loop on a thread of its own; what it returns is unchanged.
- [Running agents on Kiro](runtimes/kiro.md): whether an outdated `kiro-cli` is refused is decided by one Domain function, `refuse_outdated` in `orbit.agent.domain.runtimes`, from what `kiro-cli --version` printed; the CLI only reads the version and raises on the message it returns. `parse_version`, `is_older` and `describe_outdated` are no longer exported through `orbit.agent`. The refusal and what's let be are unchanged.

## 2026-11-28

- [Hosting in a container](serving/container.md#backing-up-the-stack): `deploy/backup.sh` removes all but the newest `KEEP_BACKUPS` backup folders (7 by default, 0 keeps them all) once a backup has fully succeeded, touching only folders named by its own time format and never following symlinks; a failed backup prunes nothing.
- [The auto depth](planning/auto-depth.md): every part of `AutopilotParts` is required, with no do-nothing defaults, so a builder that leaves one out fails to type-check; `WorkspaceHost` passes them by name, and the tests build theirs with `autopilot_parts` in `tests/autopilot_fakes.py`. Nothing changes in how auto behaves.
- [Architecture](development/architecture.md): which task statuses haven't settled yet (running, verifying, pending) is defined once, as `UNSETTLED_STATUSES` in `orbit.protocol`; the backend's `board.WAITING` and `orbit overview`'s `task_landing.UNFINISHED` are now that set, so the two sides can't disagree.
- [The conversation's tabs](tasks/tabs.md): the tab bar's labels and the feed's speaker names number their roles with one rule, `number_by_role` in `orbit.tui.view.tabs`, in place of a copy each; every label reads as before.
- [Architecture](development/architecture.md): `noun` and `counted` move into `orbit.wording`, replacing the copies in `orbit.agent.domain.wording` (gone) and `orbit.tui.view.common`, and the hand-written plurals of phases, bundle tasks, CPUs, days left, accepted tasks and blocking findings use them; every message reads as before.
- [The auto depth](planning/auto-depth.md): the wake-up note names each task by `extract_title`, the first line of its prompt that isn't blank, stripped, as the board does, so a prompt opening with a blank line no longer reads "Landed: ."; a test ties `StopOutcome` to the protocol's `AUTO_*` stop outcomes.
- [Running agents on Kiro](runtimes/kiro.md): orbit refuses kiro-cli older than 2.32.0: when an enabled role runs on Kiro, it runs `kiro-cli --version` and `orbit chat` exits with status 2 on an older version, naming the roles and the version; a version it can't tell is let be. `Runtime` gains an optional `MinimumVersion`, and the rules are `parse_version`, `is_older` and `describe_outdated` in `orbit.agent.domain.runtimes`, with `read_version` in `orbit.agent.external.runtimes`.
- [Running Kiro over ACP](runtimes/kiro-acp-runner.md): a prompt that fails with `AcpError` or `AcpClosed` no longer also makes asyncio log "Future exception was never retrieved": the runner reads the error the prompt's shield copies.
- [Running agents on Kiro](runtimes/kiro.md): Kiro's agents now run over ACP on Kiro's V3 engine: `runtime = "kiro"` builds `KiroAcpRunner`, which `orbit.agent` exports in place of `KiroCliRunner`, and the `kiro-cli chat` runner, its stream parser, V2 configs, fixtures, capture script and stand-in are gone. Nothing changes in your config.
- [Running Kiro over ACP](runtimes/kiro-acp-runner.md): a turn cancelled mid-prompt sends `session/cancel` and gives Kiro up to `CANCEL_GRACE` (5 s), shielded, to end the prompt before the process is stopped, the config removed and the cancellation re-raised; cancelled before the prompt, Kiro is stopped at once, and a conversation still remembers its session.
- [Running Kiro over ACP](runtimes/kiro-acp-runner.md): tests pin the effort notice on a resumed session, naming the model of the new config's `config_option_update`, or of the `session/load` result when no update follows, and none without an effort.
- [Kiro's models and effort](runtimes/kiro-models.md): when an agent hears its model ignores its effort, and the notice's wording, is now the Domain function `orbit.agent.domain.effort_notes.note_ignored_effort`, over a `frozenset` of the sessions and roles told that each Kiro runner replaces whole; `_EffortNotes`, and `kiro_cli`'s import of it, are gone.
- Added `orbit.execution.racing.read_next_before` ([Execution](development/execution.md)): the race of an async iterator's next item against a pending future moves there from the [Kiro ACP runner](runtimes/kiro-acp-runner.md), which now also waits for orbit's MCP server with `sleep_for` and stops that wait with `stop`.
- [Running Kiro over ACP](runtimes/kiro-acp-runner.md): `KiroAcpRunner.converse` carries a remembered session on, with `session/load` then `session/set_mode` to the turn's new config, raising `ResumeFailed` before any prompt when Kiro replays no history, in place of `NotImplementedError`.
- Added [Running Kiro over ACP](runtimes/kiro-acp-runner.md): `orbit.agent.external.kiro_acp_runner.KiroAcpRunner` runs a turn as a new `kiro-cli acp --agent-engine v3` session, prompting only once orbit's MCP server is connected and stopping Kiro once the turn ends; it isn't wired in yet. Kiro's capabilities, model ids, rules, default model and environment move there from `kiro_cli`, which imports them.
- [Kiro's ACP updates](runtimes/kiro-acp-updates.md) translate errors and status: `KiroAcpTranslation.fail(error)` ends the turn in error with Kiro's message and its `errorType` and `retryErrorType`, `mcp_state` follows orbit's MCP server through `_kiro/mcp/status` and `mcp_connection_error`, `replayed` says whether any replayed update arrived, and `note_session` with `config_option_update` gives the session's `model` and whether it `ignores_effort`; `kiro_failure` treats `SERVER_ERROR` as an outage before the limit wording ([Kiro's limits and errors](runtimes/kiro-errors.md)).
- Added [Kiro's ACP updates](runtimes/kiro-acp-updates.md): `orbit.agent.external.kiro_acp_updates.KiroAcpTranslation` turns Kiro's V3 `session/update` notifications and `session/prompt` result into orbit's events, joining chunks, unwrapping MCP arguments, skipping replayed updates and summing `turn_completion` credits; nothing uses it yet.
- The [ACP client](runtimes/acp-client.md)'s `AcpConnection.cancel` returns `None` when the prompt it waits for was cancelled, as it is when the caller awaiting it is cancelled, rather than raising `CancelledError`; callers who want the agent's `{"stopReason": "cancelled"}` await the prompt through `asyncio.shield`.
- The [ACP client](runtimes/acp-client.md)'s `choose_rejection` ignores permission options whose `kind` or `optionId` isn't a string, so a malformed option (such as a list as its `kind`) no longer raises in the reader and closes the connection.
- The [ACP client](runtimes/acp-client.md) cancels a turn with a grace period: `AcpConnection.cancel(session_id, pending, grace)` sends `session/cancel` and returns the in-flight prompt's result if it finishes within `grace`, else `None` (also when it ends in `AcpError` or `AcpClosed`), never stopping the process, and works shielded while its caller is being cancelled.
- The [ACP client](runtimes/acp-client.md) answers the agent's requests: it rejects `session/request_permission`, selecting the `reject_once` option (failing that `reject_always`, else cancelling) and putting the request on `messages()`, and answers any other method with JSON-RPC error `-32601`.
- The [ACP client](runtimes/acp-client.md) drains the agent's piped stderr while the connection is open, keeping its last 64 KiB for `AcpConnection.read_stderr()`, so an agent that writes more than a pipe holds to stderr no longer blocks and leaves `request` waiting forever.
- The [ACP client](runtimes/acp-client.md)'s `request` and `notify` raise `AcpClosed`, in place of `BrokenPipeError` or `ConnectionResetError`, when the agent can no longer be written to, such as after it has exited, and `notify` raises it once stdout has ended, as `request` does.
- `tests/fake_acp.py` records each run's call in a file of its own, `SCENARIO.json.calls.<start>-<pid>`, so runs on one scenario that overlap no longer overwrite each other's records; `read_calls` gives them in start order, and tests pin the recorded argv, pid, cwd and environment (see [Kiro fixtures](development/kiro-fixtures.md#replaying-them)).
- Added the [ACP client](runtimes/acp-client.md): `orbit.agent.external.acp_client.AcpConnection` sends JSON-RPC requests and notifications over an agent process's stdio and yields its notifications, raising `AcpError` for error responses and `AcpClosed` when stdout ends first.
- Added `tests/fake_acp.py`, a stand-in ACP agent that replays the Kiro ACP fixtures to a client, exits 99 when the client strays from the transcript, and records what it received and the agent configs it was given (see [Kiro fixtures](development/kiro-fixtures.md#replaying-them)).
- `scripts/capture_kiro_acp_fixtures.py` checks a resumed turn's model by the model option's `currentValue` (`is_on_model`), since Kiro's `config_option_update` lists every model whichever is current, and anonymises `request id: <uuid>` in free text too, with tests for both (see [Kiro fixtures](development/kiro-fixtures.md)).
- Captured Kiro's ACP transcripts for the failures: `scripts/capture_kiro_acp_fixtures.py` also saves `tests/fixtures/kiro/acp/{permission-rejected,cancel,outage,bad-model,mcp-unreachable,unknown-session}.jsonl`, rejecting Kiro's permission requests with their `reject_once` option (see [Kiro fixtures](development/kiro-fixtures.md)).
- Captured Kiro's ACP transcripts for the normal turns: `scripts/capture_kiro_acp_fixtures.py` drives `kiro-cli acp --agent-engine v3` with orbit's MCP host and saves `tests/fixtures/kiro/acp/{plain,orbit-tools,resume-first,resume-second}.jsonl`, anonymised, for the [ACP runtime](plans/00057-feature-acp-runtime.md) to be tested against (see [Kiro fixtures](development/kiro-fixtures.md)).
- Recorded the [ACP runtime](plans/00057-feature-acp-runtime.md): Kiro's agents move from kiro-cli chat to the Agent Client Protocol on Kiro's V3 engine, through a shared ACP client other agents can later use.
- The observability stack keeps its data for longer, each period a setting in `deploy/.env`: Loki's
  logs forever (`LOKI_RETENTION=0s`), Tempo's spans for 30 days (`TEMPO_RETENTION=720h`) and
  Prometheus' metrics for a year (`PROMETHEUS_RETENTION=1y`), up from 7, 7 and 15 days. The
  collector also archives every log as plain JSON lines it never deletes, in a folder of yours
  outside the volumes (`ORBIT_TELEMETRY_ARCHIVE`, `deploy/telemetry-archive/` by default, which
  `setup.sh` makes), and `deploy/backup.sh` backs the stack up into a dated folder: orbit's
  database, each other volume and orbit's config
  ([The observability stack](telemetry/observability-stack.md),
  [Hosting in a container](serving/container.md#backing-up-the-stack)).
- A conversational role whose saved Claude Code conversation is gone starts a fresh one again,
  with its notice, rather than failing each prompt with `error_during_execution`: Claude Code 2.1
  reports such a turn as an error result after no turns, giving no reason, and orbit now reads
  that as the CLI exiting before the turn began, with its stderr (`No conversation found with
  session ID: …`) as the reason. A new turn that never started fails with that stderr too. The
  container docs say where the conversations live and how to bring them into a stack
  ([The planner](planning/planner.md), [Hosting in a container](serving/container.md)).
- Orbit's image brings its own tools to any base: a new `orbit-tools` stage holds Claude Code's
  native build (pinned by `CLAUDE_CODE_VERSION`, checked against its release manifest's sha256,
  needing no Node), the Kiro CLI's static musl build (pinned by `KIRO_CLI_VERSION`, checked
  against Kiro's index) and orbit's uv, and the final stage puts each in `/usr/local/bin` only
  where the base has none of its own on `PATH`, so a base's own copy wins whatever its version.
  A developer image with your toolchains is enough as `ORBIT_BASE_IMAGE`; git is still the base's
  to supply. The `toolchain` stage keeps only the toolchains, and `deploy/smoke.sh` checks that
  each tool runs on every base ([Hosting in a container](serving/container.md),
  [Orbit on your own image](serving/own-image.md)).
- The compose stack's orbit service runs under podman's init (`init: true`), which reaps the
  processes left to PID 1: git 2.47's auto-maintenance detaches after each commit, merge or
  fetch, and under `orbit serve` as PID 1 each one stayed a zombie, until about 2,000 of them
  filled the container's 2048 process slots and every check failed to start
  ([Hosting in a container](serving/container.md)).
- The image's toolchain has the Kiro CLI, `kiro-cli` 2.32.0, the version orbit's Kiro runtime was
  built against, pinned by the `KIRO_CLI_VERSION` build argument and checked against the sha256
  Kiro's index of releases gives it; the compose stack keeps Kiro's login in the `kiro-login`
  volume and the agent configs orbit writes for it in `kiro-home`, so roles can run on Kiro in
  the container after `podman-compose exec orbit kiro-cli login --use-device-flow`
  ([Hosting in a container](serving/container.md)).
- The task list's tool functions are named as verbs: `parse_page_number`, `word_task_line`,
  `word_task`, `word_task_list_page` in `orbit.agent.domain.board` and `build_task_list_tools`
  in `orbit.agent.application.task_list`. The tools and their replies are unchanged.

- Where the docs bundle and the overview live, and whether a project has a bundle, have one
  owner in `orbit.protocol` (`BUNDLE_INDEX`, `OVERVIEW_PAGE`, `has_bundle`). `orbit overview`
  now decides it from the files git tracks, as the `bundle-present` guard does, so an untracked
  `docs/index.md` no longer stops it bootstrapping a bundle; outside git it still looks on disk
  ([orbit overview](tasks/overview-command.md), [The orbit protocol](protocol/overview.md)).

- `orbit overview`'s writer and its bundle tasks share one set of rules for when a task has
  settled, `orbit.headless.task_landing`: the unfinished statuses, where a completed task's work
  stands as it merges, waits for a merge hold or is written in place, and the wording of an
  ending without its work done. What `orbit overview` prints is unchanged
  ([Code types](development/code-types.md)).
- The TUI shows toasts and warnings as plain text rather than Textual markup, so a planner's
  summary such as `list[int]` or `[@click=app.quit]` shows literally instead of being garbled,
  linked or raising ([The auto depth](planning/auto-depth.md)).
- A task's title has one owner, `extract_title` in `orbit.protocol`: its prompt's first line that
  isn't blank, stripped. The TUI's task rows, `list_tasks` and `read_task`, and the note of
  skipped reviews now title a prompt starting with a blank line or spaces by its stripped first
  line, as commit subjects already did, and a blank consultation message has an empty title
  ([Tasks](protocol/tasks.md)).
- As the `auto` depth's goal ends, every TUI viewing the session shows a toast, news for a goal
  done with its summary and a warning for each stop, and rings the terminal bell once
  ([The auto depth](planning/auto-depth.md)).
- The session is saved after the `auto` depth's goal changes as the session goes idle, after
  `ctrl+s` disarms the wake-up, and once more as orbit quits, after the work has stopped, so a
  goal that ended or stopped while idle no longer reopens and ends a second time
  ([The auto depth](planning/auto-depth.md)).
- The `auto` depth asks the planner's seat whether a turn carrying on a cut-off turn waits in its
  line or runs, instead of keeping its own copy, so a halt that drops that turn no longer leaves
  auto holding forever: the first idle after the halt lifts wakes the planner, ends the goal or
  stops auto, and the remembered drafts and summary go to the next planner turn that completes.
- The `auto` depth's goal is saved with the session, as `SessionRecord.autopilot` in session
  format 38: the phase count, the count toward the cap, the tasks the wake-up waits for, whether
  the goal was marked done and the cut-off turns' drafts. Reopening starts nothing; once the
  session runs again and goes idle, the wake-up comes as it would have. Waits to carry on are
  dropped, as runs' are ([The auto depth](planning/auto-depth.md),
  [What a session holds](sessions/what-a-session-holds.md)).

- The `auto` depth's pending carry-on now has one Domain owner, `CarriedTurns`: the cut-off
  turns' drafts, the summary one marked the goal done with, and where carrying them on stands,
  changed only by Domain rules. A message to the planner now keeps the held summary along with
  the remembered drafts, so the turn answering it marks the goal done if it completes, as `ctrl+s`
  already did ([The auto depth](planning/auto-depth.md)).

- In `auto`, a cut-off planner turn now holds the session's idle decisions until the turn
  carrying it on ends, not just until its wait ends, so a carry-on turn a halt keeps in the
  planner's line no longer lets a wake-up, or a stop, come before it
  ([The auto depth](planning/auto-depth.md)).

- `AutoEnded`'s `outcome`, an `AutoOutcome`, is now an open string with the known outcomes as
  constants (`AUTO_DONE`, `AUTO_PHASE_CAP`, `AUTO_NOTHING_LANDED`, `AUTO_PLANNED_NOTHING`), so a
  peer that doesn't know an outcome decodes it rather than refusing the event; the protocol
  version stays 3 ([Conversations](protocol/conversations.md),
  [Compatibility](protocol/compatibility.md)).

- `ctrl+s` disarming the `auto` goal's wake-up is now the Domain rule `disarm_goal`, which
  `Autopilot.hold` applies; behaviour is unchanged ([The auto depth](planning/auto-depth.md)).

- At the `auto` depth, a planner turn that calls `finish_goal` marks the goal done only if it
  completes: one cut off by a usage limit or an outage holds the summary until the turn carrying
  it on completes, and one that ends otherwise marks nothing. While a cut-off turn waits to carry
  on, the session going idle neither wakes the planner nor ends the goal (`mark_done`,
  `decide_idle`, `Autopilot.note_idle`; [The auto depth](planning/auto-depth.md),
  [Conversations](protocol/conversations.md)).

- At the `auto` depth, orbit now stops a runaway run instead of waking the planner: after 10
  phases in a row with no message from you, after a phase that landed nothing, and after a
  wake-up turn that planned nothing without calling `finish_goal`, each with a notice naming why
  and `AutoEnded` with the new outcomes `phase_cap`, `nothing_landed` and `planned_nothing`; your
  next message carries on and resets the count (`decide_idle`, `end_turn`, `Autopilot`;
  [The auto depth](planning/auto-depth.md), [Conversations](protocol/conversations.md)).

- At the `auto` depth, orbit now wakes the planner for each phase: once the tasks its turns
  accepted have ended and the session is idle, with review fixes run and held work landed, the
  planner hears `Phase 1 has finished. Landed: …. Failed: … (…). …`; the new `finish_goal`
  tool, granted with `propose_task`, marks the goal done, and orbit then says `Auto: the goal is
  done after N phases.` and publishes the new `AutoEnded` event (`Autopilot.note_idle`,
  `SessionStates.check`; [The auto depth](planning/auto-depth.md),
  [The planner's drafts](planning/drafts.md), [Conversations](protocol/conversations.md)).

- A planner reset now drops the carry-on turns waiting before its first await, not after its
  last, so the planner's lane freeing while the reset closes the old planner or saves no longer
  starts the carry-on on the fresh conversation (`PlannerSeat.reset`;
  [The auto depth](planning/auto-depth.md)).

- At the `auto` depth, a planner turn that ends without being cut off now also drops a carry-on
  turn already waiting in the planner's line, such as one queued behind the turn hearing
  consultation replies, saying `The planner won't carry on after all: a turn of its ended
  first.`, so the planner is no longer told to carry on a turn already taken over
  (`Autopilot.turn_ended`, `PlannerSeat.drop_carry_ons`; [The auto depth](planning/auto-depth.md)).

- At the `auto` depth, resetting the planner's conversation now also drops a carry-on turn
  already waiting in its line, such as behind another conversational role's turn in its lane,
  so the fresh conversation is no longer told to carry on the discarded one's turn
  (`PlannerSeat.reset`; [The auto depth](planning/auto-depth.md)).

- At the `auto` depth, a planner turn that ends without being cut off while the planner waits
  to carry on, such as its turn hearing consultation replies, now ends the wait, so the planner
  is no longer told to carry on a turn already taken over (`Autopilot.turn_ended`;
  [The auto depth](planning/auto-depth.md)).

- Whether a stopped run or planner turn waits for the usage limit's reset or the outage
  backoff is now one Domain rule, `choose_resume_time`, which `Autopilot` and `WorkTurns` both
  use; every wait stays as it was ([API outages](tasks/api-outages.md)).

- A planner turn that completes now starts its runtime's shared outage backoff over, as a run
  that finishes does, so later planner and run outages wait 2 minutes again rather than climbing
  to 30; a planner turn failing without a stop leaves the backoff (`Autopilot.turn_ended`,
  `find_answering_runtime`; [The auto depth](planning/auto-depth.md),
  [API outages](tasks/api-outages.md)).

- At the `auto` depth, resetting the planner's conversation now ends its wait to carry on a
  cut-off turn and drops the remembered drafts, so the fresh conversation is never told to carry
  on, nor accepts the discarded conversation's drafts (`Autopilot.reset`;
  [The auto depth](planning/auto-depth.md)).

- At the `auto` depth, a refusal partway through accepting a turn's drafts, or of the run after
  them, now says how many were accepted with the refusal, and the run still starts for those
  accepted; a draft taken off the drafts while others are accepted is skipped. The start
  decision is the domain's `decide_start` and `decide_started` (`Autopilot`;
  [The auto depth](planning/auto-depth.md)).

- At the `auto` depth, the planner's turn hearing the replies to its consultations accepts and
  runs its drafts as a message turn does, so a planner that consults and carries on no longer
  stalls; turns answering a consultation asked of the planner still accept nothing
  (`PlannerSeat`; [The auto depth](planning/auto-depth.md)).

- At the `auto` depth, a planner turn cut off by a usage limit waits until the reset, and one
  cut off by an API outage on the runs' backoff, then carries on in the same conversation; the
  turn that completes accepts its drafts with the cut-off turns'. A message cancels the wait and
  runs now, `ctrl+s` cancels it, `ctrl+x` ends it as a cancelled turn, and switching sessions,
  quitting or a depth change drop it (`Autopilot`; [The auto depth](planning/auto-depth.md),
  [API outages](tasks/api-outages.md)).

- At the `auto` depth, a planner turn you prompted that completes has its drafts accepted, those
  it proposed that are still drafts, and the work lane started as `ctrl+r` does; they join a run
  going, wait out a paused lane, and are queued by a read-only orbit. A turn that didn't complete
  leaves its drafts with a notice why; refusals, such as a halted session's, are notices
  (`orbit.agent.domain.autopilot`, `Autopilot`; [The auto depth](planning/auto-depth.md),
  [The planner's drafts](planning/drafts.md)).

- The planner has a fifth depth, `auto`, which the TUI's depth picker offers after `product`:
  you prompt once and later messages steer; it asks at most one question, the goal's definition
  of done, settles everything else with its own recommendation, proposes in the same turn, in
  phases for a large goal, and closes each turn with the decisions it made (`planner-auto.md`).
  Orbit doesn't yet accept or run its drafts itself. `SetPlannerDepth` and `[roles.planner]
  depth` accept it; the schema is regenerated and the session format is version 37
  ([The auto depth](planning/auto-depth.md), [How deep the planner asks](planning/depth.md)).

- Recorded the [auto depth](plans/00056-feature-auto-depth.md): a planner depth that, from one
  prompt, plans, accepts its own tasks, runs them and plans the next phase as each lands,
  until the goal is done.

## 2026-11-27

- The compose stack serves a folder of projects, `ORBIT_PROJECTS` (by default `~/orbit-projects`,
  which `deploy/setup.sh` makes and adds to an older `.env`), mounted at the same path as on the
  host, in place of one repository at `/workspace`: the image runs a plain `orbit serve`, serving
  the projects added from the TUI's Workspaces dialog, which the store remembers, and no longer
  trusts a directory through `safe.directory`, as orbit's user owns its projects.
  `deploy/import-state.sh` copies an orbit's database from the host into the stack's volume with
  `orbit db backup`, setting the stack's own aside, so a project's sessions re-attach as it's
  added; and logging Claude in is `podman-compose exec orbit claude auth login`, pasting back the
  code the URL it prints gives ([Hosting in a container](serving/container.md)).

- The TUI run in the orbit container with `podman-compose exec` draws in full colour: the orbit
  service sets `TERM=xterm-256color` and `COLORTERM=truecolor`, where podman's `exec` set
  `TERM=xterm` and Textual fell back to 16 colours. They're fixed, as podman-compose 1.3 can't
  default a variable a service names in its own environment
  ([Hosting in a container](serving/container.md),
  [Running the stack on podman](serving/podman.md)).

- The compose stack runs under podman-compose, rootless podman included, as well as Docker's
  compose plugin, behind nginx: nginx alone publishes ports, orbit's TLS passed through, Grafana
  and OTLP over HTTP, each on the host's loopback, for SSH tunnels; internal networks keep orbit's
  agents from the telemetry stores and the stores from the internet. `deploy/setup.sh` runs
  podman-compose when it's installed (`ORBIT_COMPOSE` names another) and sets
  `PODMAN_USERNS=keep-id` under rootless podman; images are named in full; orbit's healthcheck is
  one shell command and `orbit` depends on no service, around podman-compose 1.3's quirks; and
  the TUI runs in the orbit container by the `local` remote `config.toml` names, rather than a
  `tui` service ([Hosting in a container](serving/container.md),
  [The observability stack](telemetry/observability-stack.md)).

- [Running the stack on podman](serving/podman.md) covers podman, the supported runtime for the
  compose stack: keep-id under rootless podman, what podman-compose 1.3 does differently, reboots,
  and the AppArmor rule that quiets Ubuntu's `rootless netns: kill network process` error on
  `podman-compose down`. [Hosting in a container](serving/container.md) says which repository to
  serve: a clone of its own on a machine you also develop on, as worktrees made on one side point
  at paths the other doesn't have.

- The container files are podman's alone: `deploy/Dockerfile` is `deploy/Containerfile` and
  `.dockerignore` is `.containerignore`; `deploy/setup.sh` runs podman-compose, with no Docker
  fallback or `ORBIT_COMPOSE`; orbit's config and gitconfig mounts are short-syntax binds, as
  `create_host_path` was Docker's; and `deploy/smoke.sh` builds and runs with podman
  ([Running the stack on podman](serving/podman.md), [Orbit on your own image](serving/own-image.md),
  [The container smoke test](serving/smoke-test.md)).

## 2026-11-26

- `deploy/compose.yaml` runs the observability stack beside `orbit serve`: an OpenTelemetry
  Collector, Tempo, Prometheus, Loki and Grafana, with the data sources and an Orbit dashboard
  provisioned, Grafana and OTLP published on loopback alone; `deploy/setup.sh` writes `.env`,
  a random Grafana password in `grafana.env`, `orbit-config/config.toml` (TLS, and telemetry to
  the collector) and the certificates, keeping what's there; `ORBIT_WORKSPACE` names the
  repository served; and the image installs orbit's telemetry extras ([Hosting in a container](serving/container.md),
  [The observability stack](telemetry/observability-stack.md)).

- A skill's `__pycache__` folders are left out of it, as hidden folders are: orbit's container
  image compiles bytecode, which wrote one beside the cpp skill's script, and `orbit serve` then
  refused to start with `…check_includes.cpython-314.pyc: isn't UTF-8 text.`
  ([Skills](skills/skills.md)).

- `orbit.headless.bundle_progress` is named Domain in the code-types map and checked directly by
  the "Headless rules do no I/O" import contract, which each new headless rules module joins
  ([Code types](development/code-types.md)).

- `orbit overview`'s rules for conflicting options, bootstrapping the docs bundle and refusing a
  hand-off move from the CLI into the Domain module `orbit.headless.overview_policy`
  (`refuse_options`, `choose_bundling`, `refuse_handing`), with their messages; the CLI keeps
  only the `docs/index.md` probe and the exit, and every message and exit status stays the same
  ([Architecture](development/architecture.md), [Code types](development/code-types.md)).

- The README's quick start says a standalone `orbit overview` in a project without a docs bundle
  bootstraps and lands one first, that `--convert-docs` converts the existing docs and
  `--no-bundle` skips it, and that handing off without a bundle is refused
  ([orbit overview](tasks/overview-command.md)).

- `orbit overview` fails the docs bundle bootstrap when the planner's turn ends uncompleted
  (`error`, `max_steps` or `cancelled`), saying `The planner's turn ended (<reason>) before it
  finished planning the bundle.`, rather than running the drafts it got to
  ([orbit overview](tasks/overview-command.md)).

- The configuration concepts list `autonomous` among the depths `[roles.planner] depth` takes,
  and say a refused value lists the four ([A role's fields](configuration/role-fields.md),
  [Your machine's model, effort and runtime](configuration/user-layer.md)).

- A standalone `orbit overview` in a project without a docs bundle bootstraps one first: it sets
  the `overview` session's planner to the `autonomous` depth, asks it to build the bundle beside
  the existing docs (or, with `--convert-docs`, to convert them), accepts every draft its turn
  proposed, runs them as ordinary verified tasks, printing `Planning the docs bundle…`,
  `Running <n> bundle tasks…` and `Done: <title>` for each, then writes the overview. A bundle
  task that fails, or a turn that proposes nothing, exits 1 without writing it. `--no-bundle`
  skips the bootstrap; handing off to a running orbit without a bundle is refused, and
  `--convert-docs --no-bundle` is a usage error. The project overview plan is done
  ([orbit overview](tasks/overview-command.md)).

- The planner has a fourth depth, `autonomous`, for orbit's own headless runs: it asks nothing,
  settles each decision with its own recommendation, preferring the least destructive, proposes
  in the same turn and closes with one line listing the decisions it made
  (`planner-autonomous.md`). `SetPlannerDepth` and `[roles.planner] depth` accept it; the TUI's
  depth picker leaves it out, and shows a session at it by name. The schema is regenerated and
  the session format is version 36 ([How deep the planner asks](planning/depth.md),
  [Settings](protocol/settings.md)).

- `CommandAccepted` carries a `disposition`: `handled`, or `queued_until_owned` for `RunTasks`,
  `FireTrigger` or `ReleaseHold` queued while the orbit is read-only or taking ownership;
  older peers' acceptances read as `handled`. `orbit overview` waits for the writer's task when
  its trigger is accepted as queued, and fails with `Orbit queued no overview-writer task.` when
  it's handled with none, rather than guessing from the snapshot's `read_only`, which was wrong
  during a takeover and after one ([orbit overview](tasks/overview-command.md),
  [Command outcomes](protocol/outcomes.md)).

- Ctrl+C on `orbit overview` while the writer's completed work waits for a merge hold to lift
  no longer sends `CancelAgent` for the agent that already ended or says the writer was
  stopped: it sends nothing and prints `Interrupted: the overview's work stays waiting and lands
  when the merge hold lifts.`; it still exits 130 ([orbit overview](tasks/overview-command.md)).

- `orbit overview` prints text from the control plane, such as the reason the writer gave up
  with, a merge's detail, a refusal's message or why the link ended, without its control
  characters: tabs and line breaks become spaces and the rest, ESC and BEL among them, are
  dropped, through `strip_controls` in `orbit.wording`
  ([orbit overview](tasks/overview-command.md)).

- Ctrl+C on `orbit overview` while the writer's task is still pending, as on a busy `orbit
  serve`, now takes the task off the list with `RemoveTask` and prints `Interrupted before the
  overview writer started; its task was taken off the list.`, rather than leaving it queued to
  write and land the overview later anyway; it still exits 130
  ([orbit overview](tasks/overview-command.md)).

- `orbit overview` handed to a read-only `orbit serve` no longer fails with `Orbit queued no
  overview-writer task.` when its trigger is queued: it prints `Queued: the overview waits for
  the orbit that owns the repository.` once, keeps waiting, and follows the writer's task once
  the task list shows it; an owning orbit that queues nothing still fails it (1)
  ([orbit overview](tasks/overview-command.md)).

- `orbit overview` no longer says `Wrote docs/overview.html.` for work a merge hold keeps
  waiting on `orbit/coder`: it follows `waiting_to_merge`, prints `Waiting to land: a merge hold
  is on.` once, and ends `Landed …` (0) once the work merges, or fails (1) with `The overview's
  work stopped waiting on the merge hold without landing.` if it stops waiting unmerged
  ([orbit overview](tasks/overview-command.md)).

- `orbit overview --no-commit` runs orbit in-process without a worktree, so the writer writes
  `docs/overview.html` and `docs/overview-assets/` into the working tree uncommitted, and ends
  `Wrote docs/overview.html (not committed).`; with an `orbit serve` running here it sends
  nothing, prints `--no-commit can't be handed to the running orbit; stop it or drop
  --no-commit.` and exits 1 ([orbit overview](tasks/overview-command.md)).

- `orbit overview` writes or updates `docs/overview.html` from the command line: it hands the
  `overview` trigger to the `orbit serve` running for the project, in its open session, or else
  runs orbit in-process in a new session named `overview`, starting the run; it prints
  `Writing the overview…`, `Verifying…` and `Landing…` as the writer's task goes, `Paused:
  <reason>; waiting.` once per pause, then `Landed docs/overview.html in <sha>.`, `Wrote
  docs/overview.html.` outside git, or why it failed, and exits 0, 1, or 130 on Ctrl+C, which
  stops the writer's agent. Its rules and workflow live in the new `orbit.headless` package,
  which speaks only the protocol, with its import contracts
  ([orbit overview](tasks/overview-command.md), [Architecture](development/architecture.md)).

- `check_overview.py` reads inline SVG's `cursor` attribute as CSS too, so
  `<rect cursor="url(https://…), auto">` fails as `CSS in <rect cursor> loads https://… from the
  network` while `cursor="pointer"` passes ([The overview skill](skills/overview.md)).

- `check_overview.py` finds an `image-set()`'s string arguments past functions nested to any
  depth, so `image-set(linear-gradient(rgb(0 0 0), red) 1x, "https://…" 2x)` fails as `CSS in
  <style> loads https://… from the network` ([The overview skill](skills/overview.md)).

- `check_overview.py` reads more static script loads: `export … from "<url>"` re-exports,
  specifiers in backticks without `${`, comments between the tokens, and a specifier's `\xXX`,
  `\uXXXX`, `\u{…}`, legacy octal escapes and line continuations, decoded before the remoteness
  test and in the problem, so `import /*x*/ "\x68ttps://…"` fails as `<script> imports https://…
  from the network` ([The overview skill](skills/overview.md)).

- `tests/test_trigger_keys.py` holds that while typing, `ctrl+a`, `ctrl+d` and `ctrl+u` edit the
  prompt and fire no trigger, and that in normal mode each fires its own ([Keys](tui/keys.md)).

- A built-in trigger fired by hand has its prompt checked against the event it fires with by
  hand, `commits` for `super-review` and the knowledge triggers and `manual` for the overview, as
  well as its `on`: `[triggers.overview] on = "commits"` with `{changed_files}`, or
  `[triggers.super-review] on = "manual"` with `{checks}`, is refused as the config loads instead
  of failing when fired ([The built-in triggers](triggers/built-in.md)).

- `check_overview.py` reads `<script>` text: a static `import … from "<url>"`, `import "<url>"`
  or `import("<url>")` of a remote URL, or one mapped in a `<script type="importmap">`'s
  `imports` or `scopes`, fails as `<script> imports … from the network`, after the CSS loads;
  the skill tells writers not to fetch from the network in scripts
  ([The overview skill](skills/overview.md)).

- `check_overview.py` reads inline SVG's `fill`, `stroke`, `filter`, `mask`, `clip-path`,
  `marker-start`, `marker-mid` and `marker-end` attributes as CSS, after the `style` attributes,
  so `<rect fill="url(https://…)">` fails as `CSS in <rect fill> loads … from the network`
  ([The overview skill](skills/overview.md)).

- `check_overview.py` judges a URL as a browser parses it, stripping C0 controls and spaces from
  its ends, removing tabs and newlines and reading `\` as `/`, so `ht&#9;tps://`, `\\host/` and
  `https:host/` fail as remote; it also checks the page an `<iframe srcdoc>` holds and the string
  arguments of CSS `image-set()` ([The overview skill](skills/overview.md)).

- `check_overview.py` reads a meta refresh's URL after whitespace as well as `;` or `,`, so
  `content="0 https://example.com/"` fails as loading from the network
  ([The overview skill](skills/overview.md)).

- [Commit-count triggers](triggers/commits.md) names all four built-ins fired by hand, the overview
  (`Update overview`, `ctrl+a`) among them, which, unlike the reviews, still obeys its
  `not-queued` guard and is refused coded `not_configured` while the `overview-writer` is
  disabled; [Disabling a role](configuration/enabled.md) gives that refusal.

- The TUI fires the `overview` trigger with `ctrl+a`, even while tasks run, its footer label
  `Update overview` from the Catalog and hidden while the trigger isn't offered; while typing,
  the prompt's own `ctrl+a` comes first ([Keys](tui/keys.md),
  [The project overview](tasks/project-overview.md)).

- `tests/test_overview_trigger.py` holds that the overview fired by hand for a role whose lane
  starts by itself runs at once, with no `RunTasks`, and that its `{checks}` renders to the
  checks configured now and the machine's size ([Events](triggers/events.md)).

- A built-in trigger fired by hand goes by its name, not its configured `on`: only `super-review`
  and the knowledge triggers run through the review lane and need reviews turned on, and the
  overview raises `manual` for it alone, so a project's `[triggers.overview] on = "commits"`
  still queues its `overview-writer` task by hand, reviews on or off, never booked as a
  knowledge review, and `[triggers.super-review] on = "manual"` keeps `ctrl+g` a super review
  ([Commit-count triggers](triggers/commits.md)).

- The overview checker, `scripts/check_overview.py`, counts only a `<title>` outside inline SVG
  whose text isn't blank, so a page whose only title labels an SVG diagram, or whose title is
  empty, reports `has no <title>` ([The overview skill](skills/overview.md)).

- The overview checker, `scripts/check_overview.py`, catches every network load, not just `src`
  and `<link href>`: `poster`, `data` and `background`, each `srcset` and `imagesrcset`
  candidate, `href` and `xlink:href` on everything but `<a>` and `<area>` (inline SVG's
  `<image>`, `<use>` and `<feImage>` included), a meta refresh's URL, and CSS URLs with their
  escapes decoded ([The overview skill](skills/overview.md)).

- Orbit ships a 15th role, `overview-writer`, and a manual trigger, `overview`, labelled
  `Update overview`: firing it with `FireTrigger` raises `manual` for it, queuing one
  `overview-writer` task that writes or updates `docs/overview.html` in the worktree, verified and
  landed like a coder's, unless one is still to run or running (`not-queued`). Firing it with the
  role disabled is refused, `The overview-writer role is disabled in this project's config.` The
  overview writer shares the coder's `work` lane, so a project moving the coder to another lane
  moves it too ([The project overview](tasks/project-overview.md), [Roles](configuration/roles.md),
  [The built-in triggers](triggers/built-in.md),
  [plan](plans/00055-feature-project-overview.md)).

- Orbit ships a 20th skill, `overview`, telling an agent how to write a project's
  self-contained HTML overview page at `docs/overview.html`, with its required core of section
  ids, and a standard-library checker, `scripts/check_overview.py`, that the page must pass. No
  role uses it yet ([The overview skill](skills/overview.md), [Orbit's skills](skills/shipped.md)).

- Recorded the [project overview](plans/00055-feature-project-overview.md): an agent-written,
  interactive HTML overview of any project at `docs/overview.html`, made by a new
  `overview-writer` role through the manual `Update overview` trigger or `orbit overview`, which
  works even where orbit has never run.

- A Hypothesis property test holds the compiled glob matcher, and the any-match over sorted
  paths, to the old reading of a glob: split at `/`, `**` as any number of parts, and every
  other part matched by `fnmatchcase`. Hypothesis is a new dev dependency
  ([Path filters](triggers/paths.md), [Developing orbit](development/setup.md)).

- The knowledge review words the concepts the changes touched with `word_concepts` directly;
  its alias `list_touched` is gone.
- Trigger path filters and the knowledge review's touched concepts share one helper,
  `is_any_matched` in `orbit.agent.domain.path_globs`, so a trigger's globs are now also tried
  only on the changed paths that start with what comes before each one's first wildcard
  ([Path filters](triggers/paths.md)).
- The docs bundle's location has one owner: `orbit.agent.domain.knowledge` derives both
  `BUNDLE_FILES` and `BUNDLE_INDEX` from `BUNDLE_ROOT`, and the `bundle-present` guard imports
  the index from there. The `orbit.trigger.paths_failed`, `orbit.trigger.bundle_failed` and
  `orbit.trigger.bundle_unread` span events are noted by one helper, `note_triggers`, and
  `BUNDLE_UNREAD_EVENT` lives in the review lane, which records it.
- The verifier asks the desk's agents for the task checks as each verification starts, rather
  than keeping its own copy seeded at start-up; `Verification` no longer carries steps, and a
  reload has the verifier report the new checks. A verification already going finishes with the
  checks it started with, its progress its own ([Checks reloaded on
  landing](verification/reloading-checks.md)).
- A saved session keeps what the planner has heard of its depth, the depth it last heard and its
  pending note of a change, in `planner_depth_notes` (format version 35), and restoring that note,
  replacing it and dropping it for a fresh conversation work on that typed value rather than
  matching notes against the note's wording; an older session's is found once from its notes as
  it loads ([What a session holds](sessions/what-a-session-holds.md),
  [How deep the planner asks](planning/depth.md)).
- The planner's depth functions are named with verbs (`find_depth_problems`, `resolve_depth`,
  `word_depth_note`, `restore_depth_notes`, `label_depths`, `find_depth_choice`,
  `pick_depth_option`, `SessionSettings.resolve_depth`), and `depth_changed` takes the depth in
  effect and the default from the session's settings' one path. A ratchet contract fails on a new
  function under `src/orbit` whose name starts with no verb, against a baseline of today's noun
  names that only shrinks ([code types](development/code-types.md)).
- The planner's default depth, `behaviour`, has one owner, `DEFAULT_PLANNER_DEPTH` in
  `orbit.protocol`, which the events' and snapshots' defaults and the roles' depth use, and the
  depth's config description lists the depths from `PlannerDepth`
  ([How deep the planner asks](planning/depth.md)); the wire, the saved session and the reference
  config are unchanged.
- The [knowledge review](reviews/knowledge-reviews.md) and [sweep](reviews/knowledge-sweeps.md)
  word their concept lists with one helper, and name each list once across layers
  (`touched_concepts`, `sampled_concepts`, `every_concept`); the prompts and the trigger
  placeholders are unchanged.
- The [knowledge review](reviews/knowledge-reviews.md) matches the concepts' `covers` against the
  changed files once, not twice, and parses and matches off the event loop; each glob is compiled
  once into a regular expression, tried only on the paths starting with its literal lead
  ([path filters](triggers/paths.md)), so ~200 concepts against ~500 changed files take about
  34 ms rather than 400. The first benchmark, in `benchmarks/`, runs as the `bench` set every 10
  landings ([developing orbit](development/setup.md)).
- The planner reads the session's whole task list with the read-only `list_tasks` and
  `read_task` tools, any role may be granted: unfinished tasks in run order, then the 20 most
  recently finished, a page of older ones at a time, and one task's full prompt
  ([reading the task list](planning/task-list-tools.md)); its instructions say to check the list
  before planning and when asked where things stand.
- Recorded the [planner task list](plans/00054-feature-planner-task-list.md): read-only
  `list_tasks` and `read_task` tools, so the planner sees the session's whole task list, not
  just its own drafts.
- Agents find concepts by grepping the `title:` and `description:` lines of the bundle's front
  matter with a case-insensitive regex of two or three words, reading only the hits and browsing
  the indexes only when nothing matches ([finding concepts](planning/plan-records.md)); of the
  per-commit [lens reviewers](reviews/lens-reviews.md) only the fit lens reads the concepts
  covering the change, the others one only when a finding depends on what the code is meant to
  do.
- Recorded [bundle reading](plans/00053-feature-bundle-reading.md), phase 2 of the OKF bundle:
  no search server, a grep recipe and fit-only concept reading instead; the
  [OKF bundle plan](plans/00052-feature-okf-bundle.md) now points at it.
- A list pane measures its rows afresh when its scrollbar comes or goes, so rows shown in a list
  that had no scrollbar no longer keep the heights of the wider width, and the task list's
  active task no longer slips out of view on the next spinner turn
  ([hiding the sidebar](tui/sidebar.md)).

## 2026-11-25

- The [knowledge review](reviews/knowledge-reviews.md) reads the docs bundle with
  `git cat-file --batch` fed a name a line, without `-z`, which git before 2.38 lacks, and a
  bundle git can't read goes on the span current as an `orbit.trigger.bundle_unread` event.

- The [knowledge review](reviews/knowledge-reviews.md) and the
  [knowledge sweep](reviews/knowledge-sweeps.md) can be fired by hand, with `ctrl+d` and `ctrl+u`
  or `FireTrigger`: each reviews the base branch's latest commit and restarts only its own
  trigger's count.

- Turned `docs/` into an OKF bundle checked by `okflint validate`, with `okf-base.yaml` at the
  repository root and a `Docs (okflint)` verification step.
- Moved the numbered requirements records into [plans](plans/index.md) as `type: plan`, with
  their old `docs/000NN-` paths rewritten.
- Gave the reference docs `type: concept` front matter and listed them in the
  [root index](index.md).
- Added `tests/test_docs_links.py`, which checks the relative links in the README and every doc,
  indexes and this log included.
- Pointed the planner, coder and reviewers at the bundle: plans go in [plans](plans/index.md)
  with `type: plan` front matter and a `status`, coders keep the concepts true and add to this
  log, reviewers read the concepts whose `covers` include the change, and a project without
  `docs/index.md` gets its bundle bootstrapped by its next plan.
- Migrated the workspace, session and TUI docs into the [workspaces](workspaces/index.md),
  [sessions](sessions/index.md) and [TUI](tui/index.md) areas: README's Workspaces, Sessions and
  Usage limits sections, and `docs/sessions.md`, `docs/task-list.md` and
  `docs/conversation-window.md`, split into concepts with the still-true decisions of those areas'
  plans folded in; the requirements docs' deferred lists were dropped, as concepts describe only
  what's built. The README links each area under a new Documentation section.
- Migrated the task and verification docs into the [tasks](tasks/index.md) and
  [verification](verification/index.md) areas: README's Tasks, Verification steps, Setting up
  verification and Where tasks run sections, split into concepts with the still-true decisions of
  those areas' plans folded in. The Tasks section's conversation-window text the [TUI](tui/index.md)
  concepts already held was dropped, and its tabs went to [the conversation's tabs](tasks/tabs.md);
  orbit's own steps now list `Docs (okflint)`, and reviews pausing their runtime at an outage
  follows the code. The planner's instructions point at
  [verification steps](verification/steps.md) for the checks' format.
- Migrated the storage, planning and review docs into the [storage](storage/index.md),
  [planning](planning/index.md) and [reviews](reviews/index.md) areas: README's Where orbit keeps
  things, Storage failures, Planning with the planner (with How deep the planner asks), Reports and
  Reviews sections, split into concepts with the still-true decisions of those areas' plans folded
  in. [Consultants](planning/consultants.md) describes consulting from the asking role's side,
  beside the README's `consults` field, and the moved single-reviewer example is checked for the
  old way of giving tools as the README's examples are.
- Migrated the configuration docs into the [configuration](configuration/index.md) and
  [runtimes](runtimes/index.md) areas: README's Roles and `.orbit/config.toml` (with its MCP
  servers, Proxied tools, Approving calls, Your machine's model, effort and runtime, Models and
  their aliases and Your personal roles), Starting from the reference config and Seeing the
  configuration in effect sections, split into concepts with the still-true decisions of those
  areas' plans folded in. Role tools, workspace levels, web access and MCP servers went to
  runtimes; [A role's fields](configuration/role-fields.md) also lists `model`, `verify` and
  `timeout_minutes`, which the README's list left out. The built-in roles table the tests read is
  now in [Roles](configuration/roles.md).
- Migrated the trigger and skill docs into the [triggers](triggers/index.md) and
  [skills](skills/index.md) areas: README's Triggers and Skills sections, split into concepts with
  the still-true decisions of those areas' plans folded in. The built-in triggers table the tests
  read is now [The built-in triggers](triggers/built-in.md), and the reference config's short form
  of the reviewer's skills follows the code, `11 of orbit's own`.
- Migrated the runtime and telemetry docs into the [runtimes](runtimes/index.md) and
  [telemetry](telemetry/index.md) areas: README's How agents reach orbit, Running agents on Kiro
  and Telemetry sections, and `docs/telemetry.md`, split into concepts with the still-true
  decisions of those areas' plans folded in. The workspace levels have their own concept,
  [Workspace levels and web access](runtimes/workspace-levels.md); Kiro's stream and stop reasons
  are described from the code; the TUI's action names follow the code, adding `release_hold`,
  `pick_effort` and `pick_depth`; and `orbit.agent.request` lists the `orbit.skill.name` and
  `orbit.skill.file` its `read_skill` calls carry.
- Migrated the protocol doc into the [protocol](protocol/index.md) area, one concept per topic,
  every fact and table kept, with the still-true decisions of the protocol's plans folded in:
  the TUI's `uuid4().hex` command ids, `SEQ_BLOCK`, notes answered with a `Notice` then
  `CommandAccepted`, trimmed events not counting as another session's, and the schema's examples.
  `tests/test_protocol_doc.py` and `tests/test_deprecated.py` read the concepts now, and a
  fixture shows the doc test failing when a message's concept stops naming it.
- Migrated the README's remaining sections and slimmed it to its intro, Install, a Quick start and
  a Documentation section linking [the root index](index.md) and every area index. Serving the
  control plane, which no earlier task had moved, became the [serving](serving/index.md) area, a
  concept per topic from `orbit serve` to TLS, certificates, connecting, `orbit status` and the
  container; Owning the repository went to [workspaces](workspaces/owning-the-repository.md); the
  Usage section's commands and keys to [The command line](tui/commands.md) and [Keys](tui/keys.md);
  and Development and Architecture to the new [development](development/index.md) area, with
  [Code types](development/code-types.md) from the `layers` skill and
  [Execution](development/execution.md) from the execution and cancel sweep plans.
  `tests/test_tls_messages.py` reads the [connection errors](serving/connection-errors.md) table and
  `tests/test_deploy.py` the container concepts, and the root index now introduces the bundle and
  links all 17 areas.
- Added [knowledge reviews](reviews/knowledge-reviews.md): the `knowledge-review` trigger, every 10
  commits, queues the new `knowledge-reviewer` role with the `review-knowledge` skill, told of the
  concepts whose `covers` match the files changed since its last review (`{touched_concepts}`,
  unreadable front matter listed too) and a rotating sample of `knowledge_review_sample` others
  (`{concept_sample}`), read at the commit with `pyyaml`. It's booked as a super review, so
  `super-merge-pass` files its fixes, but keeps its own commit and concept rotation in the store, so
  the super review's count and sample are untouched. The new [`bundle-present`](triggers/guards.md)
  guard holds it back in a commit without `docs/index.md`.
- Added [knowledge sweeps](reviews/knowledge-sweeps.md): the `knowledge-sweep` trigger, every 50
  commits, queues a `knowledge-reviewer` task told of every concept and plan at the commit
  (`{all_concepts}`, unreadable ones flagged), booked as a super review, and checking each plan
  left `in-progress`, whose fix marks it `done` once the code shows every decision built. It keeps
  its own commit and samples nothing, so the knowledge review's commit and rotation don't move.
  The [OKF bundle plan](plans/00052-feature-okf-bundle.md) is `done`.
- The planner now closes every plan: its last task sets the record's `status: done`, or the
  replacement plan's last task when the plan is replaced, and the record's task alone creates
  `docs/log.md`, so the bootstrap ends with only the root index (see
  [Plan records](planning/plan-records.md)).
- `tests/test_docs_links.py` now checks anchors too: an anchor on a Markdown file, or a bare
  `#anchor` on its own document, must be the GitHub slug of one of that file's headings, outside
  fenced blocks, so a link into a removed section fails (see [Setup](development/setup.md)).
- A [knowledge review](reviews/knowledge-reviews.md) now reads the docs bundle with one
  `git cat-file --batch` for every file, through the git port's new `read_files`, in place of
  one `git cat-file blob` per file, which stalled the review lane for seconds on a large bundle.
