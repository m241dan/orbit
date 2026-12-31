---
type: concept
title: The web app's conversation
description: The web app's one timeline of the session viewed, from each Snapshot's transcript and live events, how each entry looks, tool calls and requests to orbit in groups, the working row and turn rules, thinking and final answers, your prompts, moving through it, collapsing, holding and paging back through history, the cap on the entries it keeps, and following the latest output.
covers:
  - web/src/state/conversation.ts
  - web/src/view/transcript.ts
  - web/src/view/timeline.ts
  - web/src/view/rules.ts
  - web/src/view/progress.ts
  - web/src/view/toolCalls.ts
  - web/src/link/commandReplies.ts
  - web/src/view/toolGroups.ts
  - web/src/view/diffs.ts
  - web/src/view/turns.ts
  - web/src/view/working.ts
  - web/src/view/following.ts
  - web/src/view/browsing.ts
  - web/src/view/history.ts
  - web/src/control/conversation-keys.ts
  - web/src/view/markdown.ts
  - web/src/ui/Conversation.tsx
  - web/src/ui/EntryView.tsx
  - web/src/ui/ToolGroupView.tsx
  - web/src/ui/Markdown.tsx
  - web/src/ui/WorkingRow.tsx
---

# The web app's conversation

In the conversation window, named by its visually hidden title (see [The title](#the-title)), the
web app shows
the session it views as one timeline, narrowed by the tabs above it (see
[The web app's conversation tabs](tabs.md)). Each `Snapshot` replaces it with
the session's `transcript`, shown as it was when it happened, and the live events of the session
viewed, on the workspace the app is on, add to it; events of any other session or workspace are
ignored. The rules are in `web/src/state/conversation.ts`,
which keeps the entries by id, and the presentation rules in `web/src/view/`.

## What it shows

- Your prompts (`MessageSent`), and agents' and the planner's messages. Reasoning isn't shown.
- Task headers (`Task 128: Add login`, named by the task's id), verification results
  (`🔍 Verifying: Lint…`, `✅ Verification passed: Lint`, `❌ Verification failed: Lint`,
  `🔁 Verification reused: Lint`, `⏩ Verification skipped: …`) and merges
  (`⇢ Merged into the base branch.`, `⚠ Not merged …`).
  The tasks and steps they name are the Snapshot's, then the live `TaskListChanged`, `TaskChanged`
  and `VerificationChanged`.
- Agents starting (`▶ agent-3 (coder) started`) and giving up, their progress notes, orbit's
  replies to requests not shown, notices (`📌 …`), events lost when
  storage failed, and errors (`ErrorOccurred`), labelled with their agent.
- Refusals no other part of the app shows, as error notices: those of commands
  sent without saying where their refusal goes, such as a `Watch`, or that the app didn't send.
  Before a workspace is open no conversation shows, and the next Snapshot would drop the entry, so
  such a refusal shows under the workspace list or the session picker's list instead, whichever
  is open; with neither open, as while an Attach awaits its answer, it shows as a warning toast,
  leaving the Attach be (`placeRefusal` in `web/src/state/app.ts`).
- Consultations: `→ Asked architect: …`, with its place in line while it waits, then the reply's
  first three lines, or why it was interrupted.
- The rule ending each turn (`agent-3 done · 1m12s · ↑1.2k ↓30`) and each agent's run, and where
  a conversation was reset (`planner reset`).
- Tool calls and requests to orbit, gathered into groups of one line per call (see below).

## How entries look

The timeline is a reading column, `orbit.css`'s `.timeline`: its entries centred at
`--reading-w` (760px), body text 15px in the sans stack, monospace only for code, paths, commands
and ids. Each kind of entry takes its look from the design's `session.html`, as
`findLook` in `web/src/view/timeline.ts` says:

- Your prompts are bubbles on the right (`.user-msg`), rendered as markdown.
- Agents' and the planner's messages are rows (`.entry`) rendered as markdown, a message thinking
  out loud dim and italic (`.entry.dim`). A heading (`.entry-name`) and an avatar head a message
  when its speaker changes from the entry before it in the tab shown: the agent's name (such as
  `agent-3`, or `bugs-reviewer 2` for an agent in a trigger's tab), followed by its role tag
  (`.role-tag`, such as `coder`) while its role is known, or `Planner` for the planner, with no
  tag, beside an avatar of its role's initial on the role's hue (`pickRoleHue` in
  `web/src/view/roles.ts`; `findRoleTag` in `timeline.ts`). Events carry no times, so the heading
  shows none. A message under the same speaker keeps the avatar's room. Only messages and call
  lines carry their speaker on: your prompts, notices (even an agent's own, such as
  `agent-3 (coder) started`), task cards and rules change the speaker, so the message after them
  is headed; the planner's calls don't (`nameHeadings`).
- A task's header is a card (`.task-card`): the task's `StatusIcon` as the task list stands now,
  following the task as it runs, its id (`Task 128`), its prompt and its role tag. The entry notes
  the task it heads; a header of a task the list doesn't hold shows its id alone. Its title is
  the header's `parts`, which `progress.ts` gives beside its text (`readTaskCard`).
- Verification results, merges, agents starting and giving up, progress notes, orbit's replies,
  notices, consultations, lost events and errors are notices (`.notice`): a passed, failed,
  merged, gave-up or skipped one leads with its `StatusIcon`, errors and refusals in the error
  colour (`.notice.error`) and warnings in the warning colour. The function making each entry
  decides this, as `showNotice` in `transcript.ts` does, giving the entry `parts` beside its
  text, which is its words: those words, the status its icon shows, if any, and its tone;
  `readNotice` draws those parts and never reads the text.
- The rule ending a turn or a run runs across the column (`.rule`, `.rule.error` for an error's),
  its tokens set apart in monospace, as its `parts` in `rules.ts` give its words and tokens
  apart (`readRule`).
- Tool calls and requests to orbit show in groups (`.tools`), one line per call (see below).
  Tool output whose call isn't shown is plain muted text (`.output`), indented under its
  speaker's messages as the groups are.

Agents' messages and your prompts render as markdown: headings left-aligned and bold, an h1 also
underlined, highlighted code, tables and lists. Raw HTML shows as the text it is, a link opens in a new tab, and a link whose
URL is unsafe, such as a `javascript:` one, shows as its text alone. An image shows as its alt
text and is never loaded, so a message can't make the browser fetch a URL that carries data away;
the relay's `Content-Security-Policy` also lets the page load images only from itself. Malformed markdown and empty
messages render without error, and wide tables and long code lines scroll inside their entry.

## Tool calls and requests to orbit

A tool call and its result are one entry, matched by the call's id and updated in
place. The timeline gathers each run of consecutive calls and requests by one agent, such as those
after one of its messages, into a group (`groupToolCalls` in `web/src/view/toolGroups.ts`, drawn by
`web/src/ui/ToolGroupView.tsx`), `orbit.css`'s `.tools`; a call with no message before it starts
a group of its own, and calls by two agents interleaved split by agent. A group's head reads how
many tool calls it holds and its tools by count (`4 tool calls`, `1 tool call`; `Read ×3 · Grep`),
counting its requests to orbit apart (decision 49): five calls and a request read `5 tool calls`.

Each call is one `.tool` line: the tool's name, its main argument in monospace (`src/x.py`,
`uv run pytest`, a search's pattern and where it searched), and what it did, marked `✓` when the
call succeeded and `✗` when it failed (`✓ 88 lines`, `✗ exit 1`; the tones `ok` and `err` of
`web/src/view/toolCalls.ts`, drawn by `web/src/app/orbit.css`), a result without a tone unmarked:
a read's lines (`88 lines`), an edit's lines added and removed leaving out unchanged
ones (`+14 −2`, in the diff colours, summed over a MultiEdit, counted as Python's `difflib` diff
counts them, in `web/src/view/diffs.ts`), a write's lines (`+41`), a search's matches
(`4 matches`, `1 match`, `0 matches`), a Bash command's no words, only its `✓`, and otherwise
the output's lines; a failed Bash command's exit code (`exit 1`), or nothing past its `✗` when
the output names none, never its lines, and another failed call's lines, in the error colour
(`.result.err`). A call to orbit's `run_command`, by any runtime, is a shell command as a Bash
command is (`findShell`): its command line's first line as its argument (`run_command uv run
pytest`), its `✓` alone, and when it fails the exit status its reply opens with (`Exit status
1.` reads `exit 1`, read by `readExitStatus` in `web/src/link/commandReplies.ts`, which
mirrors the backend's `word_exit_status`), or nothing past its `✗` when the reply names none, as for a timeout. While it runs, a
running `StatusIcon` stands in for the result, turned by CSS, so nothing redraws the line. A call
still running when its turn ends, or its agent exits, shows `no result`. The words come from
`readCallResult` in `web/src/view/toolCalls.ts`, an edit's and a write's counts from the
`+` and `-` lines of the diff `fileDiff` builds (`diffChange`), the count the detail pane shows.
A call's entry has no text of its own: it holds the call, which the group's line draws, and its
kind (`tool`, `request`, or `error` once it fails; `readCallKind`).

An agent's request to orbit is a `.request` line under its group's box, outside its collapse, so a
request still waiting stays in view while the group is collapsed; a run of requests alone draws no
box. Each is worded by `readRequestLine` in
`timeline.ts`: the agent's avatar, `agent-3 asked orbit`, its asker named as headings name its
speaker, so the planner's requests read `Planner asked orbit`, the tool as `.orbit-tool` (`complete_task`), then `waiting…` behind a running
`StatusIcon` while the agent waits, and then the first line of orbit's reply, clipped to 60
characters, in the error colour if it failed; one still waiting when its agent exits shows
`no reply` (`readRequestReply`). A `run_command` request is a shell command as its call is
(`findShell`): past the tool, its command line's first line in monospace (`.arg`) and the result
`readCallResult` gives its call, `✓` alone, `✗ exit 2` when the reply opens `Exit status 2.`, or
the running `StatusIcon`, in place of the reply's line (`agent-3 asked orbit run_command make
test ✗ exit 2`). A reply to no request shown gets an entry of its own
(`orbit → agent-3: …`).

A group starts expanded while any call in it runs, and collapsed to its head once all have
finished, as when it arrives finished in a Snapshot's transcript or a page of history. A click on
its head collapses or expands it, and the choice is kept per group, by its first call's id, until
the next Snapshot, as entries' collapses are. A group that ran expanded stays expanded as its
calls finish, unless it was collapsed, so it doesn't fold away under the reader. `j`/`k` still
step through every call, in the order they're drawn (`orderAsDrawn`): a group's tool calls, then
its requests below the box, then what follows it. The mark landing on a tool call of a collapsed
group, or the first `j`/`k` marking the latest entry when that's one, expands it; landing on a request
leaves the group as it is, the request sitting outside its collapse. `enter` on a marked call, or a click on one, opens the
[detail pane](detail-pane.md) on it, and the call shown has `aria-selected="true"`.

Output whose call isn't shown is an entry of its own, which starts collapsed to its first line
when it has several, being long and rarely read (`startsCollapsed`
in `web/src/view/transcript.ts`).

A Snapshot's transcript shows the calls and requests still open as running, while their agents are
among those it lists running; the calls of agents that aren't show `no result` or `no reply`.

## The working row and turn rules

Below the timeline, above the prompt, the working strip (`.working`) shows what runs right now: a line
(`.working-row`) for each agent under the tab shown, every one under All, whose turn has started
and not yet ended, oldest turn first, such as `agent-3 Bash uv run pytest 0:12 3:40` after a
running `StatusIcon`, the agent's name in bold, naming the planner `planner`, its latest call still
running (`+2 running` when others run alongside it), how long that call has run and how long the
turn has, the call cut to fit with an ellipsis by the browser. The two times are fixed-width, right-aligned columns (`.call-clock` and `.turn-clock`,
from `WorkingLine`'s `callClock` and `turnClock`), so lines with one time and lines with two line
up; an agent between calls leaves the call's column empty and shows just its turn's time, and, with
a request to orbit open, says what it waits on as the agents card does (`waiting on complete_task`,
`wordWaitingOn` in `web/src/view/agents.ts`). It shows at most three lines, then `+N more`, and
takes no room while nothing runs. The row isn't tracked apart: `workingIn` in
`web/src/state/conversation.ts` derives it from the conversation's running turns, tool calls and
requests to orbit, each holding when it started, so it can't drift from the timeline;
`listTabWorking` keeps those whose entries
go under the tab shown. A Snapshot runs the agents it lists, the
planner's only while the planner's lane is busy: at the end of its transcript, those agents' open
turns and calls keep running, so a call still open shows in the row as in the timeline, and an
agent with no open turn there runs one timed from the Snapshot, which gives way to its next turn.
An agent runs one turn at a time: its turn starting ends any other it left open, since
a cancelled or failed turn sends no `TurnFinished`, and ends its open tool calls as unfinished,
leaving its requests to orbit and other agents' calls running. Its clocks move each second; the app times turns and calls by when their events arrive.

Every turn ends with a rule (`agent-3 done · 1m12s · ↑1.2k ↓30`), its time the usage's, else how
long since its `TurnStarted` arrived; an agent's run ends in one rule, a rule an exit
draws of its own timed from the agent's last turn's start, or its own.

## Thinking and final answers

Agents' messages show dim while their turn runs. When the turn ends, however it ends, even by the
agent being stopped or crashing, the messages after its last tool call, its final answer,
brighten; a turn that ends on a tool call brightens nothing. A running turn notes its messages by
their entries' ids as they come (`TurnStep` in `web/src/view/rules.ts`), so the entries that
brighten are those the turn saw live or in the Snapshot's transcript; a message of the same turn
that a page of history brings above them stays dim.

`t` hides the dim messages in every tab, and again shows them; while they're hidden, a message
that brightens at its turn's end appears. A tab's mark on a message hidden moves to the nearest
entry still shown, the one before it first.

## The title

The conversation window's title names the tab shown, unless it's All, then `thinking hidden`
while thinking is hidden, and ends with the session's name, cut to 30 characters:
`Conversation · coder · thinking hidden — auth rework`, then `· read-only` while the session is
viewed read-only. It isn't drawn (decision 51): it stays the region's accessible name, visually
hidden, so the tab strip sits right under the top bar, as the mockup has it.

## Your prompts

Each of your prompts is a bubble on the right, with no marker before it. The files it carried,
as its `MessageSent` names them, live and replayed, show as chips under the bubble, `name · size`
(`spec.md · 12 KB`, `showPrompt` in `web/src/view/attachments.ts`); a prompt of only files shows
just the chips (see [Attaching files](prompt.md#attaching-files)). One of more than 15
lines starts collapsed, behind a caret, as `first line (+N lines)`; an expanded prompt of several
lines has a caret turned down. Like any entry of several lines, it collapses and expands as below.

## Moving through it

Its keys work while it shows and no picker is open, but while typing, kept in
`web/src/view/browsing.ts` and bound by `web/src/control/conversation-keys.ts`; a task list held
on a row clicked, or an agent's row clicked, takes `j`, `k`, `enter` and `esc` before it, until
`esc` lets go of the list (see [Which pane takes a key](keys.md#which-pane-takes-a-key)):

- `j`/`k` (or the arrow keys) move the mark. The first press marks the latest entry with the
  accent bar down its left side (`aria-current="true"`), unless the tab shown already marks one.
- `enter` on the marked entry collapses or expands it. An entry of more than one line collapses
  to its first line, plain, and a count of the rest (`first line (+4 lines)`), behind a caret
  button, and has a caret turned down, named `Collapse`, while expanded; a one-line entry has no
  caret. A tool call or request isn't expanded:
  `enter` on one opens the [detail pane](detail-pane.md) on it. A group of calls collapses and
  expands by a click on its head (see [above](#tool-calls-and-requests-to-orbit)).
- While an entry is marked, the conversation holds it: the mark stays, and the conversation stops
  following new output, which neither scrolls it nor moves the mark.
- `esc` closes the detail pane if it's open; else it lets go of the mark, and the conversation
  follows the latest output again.
- Each tab holds its own mark, kept while you switch tabs.
- Clicking an entry marks it, letting go of a held task list and of an agent's row clicked, and
  clicking its caret collapses or expands it.

Moving the mark scrolls the timeline just enough to bring the marked entry into view.

## Paging back through history

A Snapshot's transcript holds the session's latest events; `k` on the first entry pages back
through earlier ones (see [The conversation a session keeps](../sessions/event-log.md)), by the rules
in `web/src/view/history.ts`. It sends `History` with `before_seq` the
seq of the oldest event shown and `limit` 200 (see [Paging through history](../protocol/history.md)),
and `Loading earlier messages…` shows at the top of the conversation until the `HistoryPage`
comes. Its events go above the entries as the timeline would have shown them when they happened,
under ids not yet taken, their calls still open showing `no result`, since their results are
shown already; every mark stays on its entry. The next page asks from the oldest event of that
page, and once a page says no more remain, or holds none, `k` on the first entry asks no more.
The backend cuts a transcript or page at 4 MiB of events, so either may hold fewer events than
asked, as few as one, while older ones remain; only a page saying no more remain ends the paging. A
refused `History`, or one sent while the link is down, shows its reason at the top in place of
`Loading earlier messages…`, and `k` asks again. Only one page is asked for at a time. When the
last page says earlier events were trimmed from the log, past `session_log_mb`, `Older events were
removed (session_log_mb)` shows at the top instead, so the oldest event kept isn't taken for the
session's start, and nothing earlier is asked for, by key or by scrolling.

While earlier events may remain, a `Load earlier messages` button heads the timeline
(`findEarlier` in `web/src/view/history.ts`), so a phone, or a tab too short to scroll, reaches the
session's start too: it asks for the page as `k` does, after a refusal as well, and waits, disabled,
while one loads.

Scrolling the timeline to its top asks for the page too, once per page: not while
one loads, nor after a refusal, which `k` or the button asks again; the timeline's own scrolling, such as
bringing a mark on the first entry into view, doesn't ask. In a tab showing no entries, `k` asks
for that tab's page as it does on a first entry. Each Snapshot starts the paging afresh from its
transcript, forgetting a page still loading and the line saying events were trimmed.

### A conversational role's tab

A conversational role's tab, such as the planner's, pages back through its role's events alone,
with a paging of its own (`AppState.rolePaging`, by role); All and every other tab, the coder's,
the reviewer's, the triggers' and the temporary ones, share the unfiltered paging above. `k` on
the role's tab's first entry, or scrolling it to its top, sends `History` with `role` set, and
`before_seq` where its paging asks from: the oldest entry the tab shows, when that's earlier,
else the first event of the last page it received, so a page that brought none of its entries,
as from an older backend ignoring `role` or a page of turn events alone, still moves the next
page back past it (`rebasePaging` in `web/src/view/history.ts` only ever lowers it). The rules are All's: one page at a time per paging, a refusal
showing at the top of that tab alone with `k` asking again, and scrolling asking once per page.
Pagings load side by side: a `History` supersedes only an earlier one of its own paging asked
since the same Snapshot (the `scope` it's awaited under, the conversation's `generation` and the
role or none), so a refusal of All's page still reaches All while a role's page loads, and the
other way round. A `HistoryPage` goes to the paging its `role` names, none naming the unfiltered one, and is ignored
when that paging isn't loading.

The entries a role's page brings show under the role's tab alone, never under All (their
`scope` is `tab`; see [Which tab an entry goes under](tabs.md#which-tab-an-entry-goes-under)),
above every entry the transcript and unfiltered pages brought, in the order of their seqs. Those
of its events the tab rule puts under another tab, as from an older backend ignoring `role`, show
nowhere, and so do those of events the conversation shows already: at or after the oldest event
it shows under All, as when an unfiltered page answered first, or confined to a tab. An
unfiltered page reaching back over them replaces them: those with a seq at or after the
page's oldest event go, and the page's entries, which show under All and their tab, go below the
rest of them and above every other entry, so no event shows twice in a tab.

Each tab shows its own paging's note at the top: `Loading earlier messages…`, the refusal's reason,
or `Older events were removed (session_log_mb)`; and once a role's paging ends with nothing
trimmed, `No earlier <role> messages`, such as `No earlier planner messages` (`wordNoEarlier` in
`web/src/view/history.ts`). All and the other tabs show nothing once their paging ends. Each
Snapshot drops the entries role pages brought, and starts each conversational role's paging from
the oldest entry its tab shows, or its transcript's oldest event when the tab shows none.

Reopening a session fills each conversational role's empty tab with its role's last page, so the
planner's earlier messages show though the transcript's last 500 events are all other agents'
work. After each Snapshot, the app sends one `History` with `role` set, `before_seq` the oldest
event the transcript holds and `limit` 200, for each conversational role whose tab shows no
entries (`listUnfilledRoles` in `web/src/state/app.ts`), its tab showing `Loading earlier
messages…` until the page comes; a role whose tab shows entries asks for nothing, nor does any
after an empty transcript. It does so once per Snapshot, keyed on the conversation's
`generation`, not again as live events come (`useFillRoles` in `web/src/app/App.tsx`). Each role's
request stands alone: a refusal shows at the top of that role's tab, and `k` asks again. A
Snapshot of the same session arriving while a page loads starts its paging afresh and the page
asked before it is ignored when it comes (`AppState.latePages` counts those still due, by
paging), and a refusal of it refuses nothing. A page asked on a connection that drops isn't
awaited: once the link leaves `connected`, `latePages` empties and each paging still loading may
ask again, so the Snapshot answering the re-sent `Attach` counts nothing late and the page asked
after it shows.

### The cap on its entries

The conversation keeps at most 3,000 entries (`MAX_ENTRIES` in `web/src/state/conversation.ts`),
so following a session for hours, or paging far back, doesn't slow typing or streaming. Each entry
notes the `seq` of the event that added it.

- A live entry past the cap drops the oldest. Paging back then asks again from the oldest event
  still shown, the dropped ones among the next page; a page loading as entries drop is ignored
  when it comes, since it would leave a gap, and `k` asks again. A tab's mark on a dropped entry
  moves to the oldest entry the tab still shows, a dropped entry's collapse is forgotten, and a
  call or consultation whose entry was dropped is no longer updated in place: the call leaves
  the working row, and finishing later shows its output as an entry of its own, and a consultation's new place in line shows
  afresh. While the timeline is scrolled up or holds a mark, it scrolls up by as much as the
  dropped entries took, so what you read stays in place.
- Entries a role's page brought count against the cap like any other. When entries of a
  conversational role's tab drop, that role's paging asks again from the oldest entry its tab
  still shows, or the oldest the conversation holds when it shows none, as All's does.
- A page prepended past the cap drops the newest entries instead, so the entries you page back to
  stay where you read them, at the top, and the page isn't dropped as soon as it comes; marks on
  dropped entries move to the newest entry their tab still shows. Live entries then come after
  the newest kept, the dropped ones missing between them until the next Snapshot starts afresh.

A page added above scrolls the timeline down by as much as it took, so what you were reading stays
in place and the page is there to scroll up through; the browser's own scroll anchoring, which
Safari lacks and others skip at the very top, is off.

## Following the latest output

The timeline scrolls to the bottom as entries arrive, unless you've scrolled up or the tab shown
holds a mark; scrolling back to the bottom follows again, as does letting go of the mark. It also scrolls to the bottom when the working row below it gains or
loses a line (`workingLineCount` in `web/src/view/working.ts`), which makes the timeline shorter or
taller without a new entry, so the newest entry stays in view; the strip's clocks ticking don't
scroll it.

Each `Snapshot` starts the timeline afresh: the conversation counts
the Snapshots that replaced it (its `generation`), and the window is keyed by that count, so a new
Snapshot follows the latest output again, lets go of every tab's mark and shows its long prompts
collapsed, whatever was scrolled, marked or expanded before. Live events keep all three.

A live event re-renders only the entries it changed: entries keep their identity as the
conversation grows, and an entry is drawn again, its markdown parsed and highlighted again, only
when it is replaced, as when its turn ends and it brightens, its heading changes, or, for a
task's header, its task does. A call finishing draws again only its own line in its group: a group
renders again only when one of its entries is replaced, it collapses or expands, or the mark enters
or leaves it. Typing in
the [prompt](prompt.md) doesn't render the conversation again at all: the window is a `React.memo`
whose tabs, working row and callbacks keep their identity while the parts of the app's state they
come from do (`ConversationBox` in `web/src/app/App.tsx`).
