---
type: concept
title: The web app's task list
description: The sidebar's task list in the web app, on the Work and Reviews tabs, Reviews grouped by the tasks reviewed with their findings and outcomes, else by origin, each group flat with a divider between, its rows folded under a disclosure until the highlight enters it, lens tasks titled by their lens, each finding's proof state, the tab counting reviews, the pipeline row counting Work's tasks by stage, a card of rows by task id with status icons, role tags and fix tasks on a tree line, an Accept button on drafts, the details line, a reviewed task's lens strip with its provers square, a landed task's commit, a filed fix's review, the New task row, the session's spend in the panel header, the merge holds in its title, following the running task, holding and letting go, accepting, removing and editing tasks by key, a click on a row or its menu, narrowing to a lane, the "why it ended" modal, and hiding the sidebar with ctrl+b.
covers:
  - web/src/view/tasks.ts
  - web/src/view/taskTabs.ts
  - web/src/view/reviews.ts
  - web/src/view/lensStrip.ts
  - web/src/state/taskList.ts
  - web/src/state/taskRows.ts
  - web/src/control/task-keys.ts
  - web/src/ui/TaskList.tsx
  - web/src/ui/Dropdown.tsx
  - web/src/ui/LensStrip.tsx
  - web/src/ui/TextDialog.tsx
  - web/src/ui/scrolling.ts
  - web/src/view/usage.ts
  - web/src/view/status.ts
  - web/src/ui/StatusIcon.tsx
---

# The web app's task list

The web app shows the task list of the session it views in a sidebar on the right of the
conversation and the prompt. Under it are the sidebar's
[panels](panels.md), the verification steps first, then its [agents pane](agents-pane.md) and the
usage limits. A click on a row gives the list its keys (see
[Which pane takes a key](keys.md#which-pane-takes-a-key)). While
the [detail pane](detail-pane.md) is open, its inspector covers the sidebar, the task list with
it, until it closes (see [The web app's shell](shell.md#the-centre-and-the-sidebar)).

## Tabs

The panel header's tabs split the list (see [The web app's panels](panels.md)), each keeping the
tasks' order (`web/src/view/taskTabs.ts`):

- **Work** shows the tasks orbit queued as tasks (`queued_as` `task`), and those that don't say,
  as older peers' don't (`listWorkRows`), then the `New task` row. Its head reads `Work`, and
  the verification steps, agents pane and usage limits follow it.
- **Reviews** shows the tasks orbit queued as reviews (`queued_as` `review`, `listReviewRows`),
  with no `New task` row, grouped by the tasks they reviewed, else by origin (see
  [Review groups](#review-groups)). Its head
  reads `Reviews`, with the review line beside it in place of the following note
  (`review: active · 2 open`, as the agents pane's head says).
- **Checks** shows no task list.

A fix task indents under the task its `fixes` field names when that task is on the same tab, and
shows at the top level when it isn't. The list's keys and clicks act on the rows of the tab shown:
the highlight moves among them, the list follows the running task among them, `enter`, `a`, `x`
and `f` act on the highlighted one, and `L` narrows by the lanes of the tab's tasks. The card's
region keeps its `Task list…` name on both tabs.

What sets Work and Reviews apart is described once per tab (`describeTab` in
`web/src/view/taskTabs.ts`): whether it ends with the `New task` row, which rows it lists, in
the order it draws them, the groups it draws them in, none on Work and one per review or origin on Reviews,
and whether the line under its head is the following note or the review line. The highlight's
keys, the drawn rows and groups and the card's head all read that description, and the card draws
the `New task` row only where it says so, so the `New task` row the highlight can land on is
always the one drawn. A tab's count shows on its button when the view
shows a task list (`findViewCount` in `web/src/view/panels.ts`), so Checks has none: Work counts
its tasks, and Reviews its reviews, the groups its tasks make (`countTabTasks` in
`web/src/view/taskTabs.ts`, with `countReviewGroups` in `web/src/view/reviews.ts`), so twenty
review tasks in three reviews count 3.

Switching tabs widens the list to every lane and puts its highlight on a row of the new tab: the
active task's, else the row it was on if the new tab shows it, else
the first, else none (`fitTaskListToTab` in `web/src/state/taskList.ts`); Checks, which shows no
list, leaves the highlight where it was. The list keeps following or held, so a highlight on
Work's `New task` row moves to a Reviews task rather than opening the editor from Reviews. While a
tab hides the list, or the agents pane, its keys aren't bound, and come back with it.

## Review groups

The Reviews tab groups its rows by the tasks their review tasks reviewed (`listReviewGroups` in
`web/src/view/reviews.ts`): the tasks whose `reviewed` names the same ids, in the same order, form
one group, a merge pass with its review, as it carries its review's `reviewed`. A task whose
`reviewed` is empty (a super review, a set report, or a review from before orbit filled
`reviewed`) groups by its `origin` instead: `fit-review`, `super-review` and the like, a task
naming none grouping as `review`. The groups sit flat in the task list's card, no card of their
own, each divided from the one above by a line (`.review-group + .review-group`), in the order
`alt-a-reviews.html` lays out a review's parts, headed by its status icon, its title and its state
muted beside it (`wordReviewGroup`):

- A reviewed group's title is `Review of #7`, with the reviewed task's short commit faint beside
  it when it reviewed one task that landed (`8e41c2a`, from the session's tasks), or
  `Review of #6, #7` for several. Its state reads `2 of 6 running` while any of its lenses runs
  or verifies, counting its lens tasks, never its provers; else `provers running` while any of
  its provers runs or verifies; else `merge pass running` while its merge pass runs;
  `merge pass done` once that completed; `clean · no merge pass` when every lens completed with
  no finding and there's no merge pass; and otherwise as a group by origin reads, `failed` when a
  lens or its merge pass failed and nothing runs.
- A group by origin's title is its origin in words (`Fit review`, `Super fix review`). It runs
  while any of its tasks runs or verifies (`2 of 6 running`), else has `failed` if any errored,
  gave up, was cancelled or went unverified, the statuses the lens strip draws as failed, else
  is `done` once all completed, and is otherwise `waiting`.

The icon shows how far the group has got by its rows (`findGroupStatus`). Under a reviewed
group's head come its lens strip, the one Work draws (see [The lens strip](#the-lens-strip)),
built from the group's own tasks for its first reviewed task, with no border or background of
its own there, then its findings
(`listGroupFindings`): every finding its review tasks reported, by id (`F2` before `F10`), each
with its id, its title, a `blocking` tag in red (`.sev-block`) when it's blocking, and a muted
line of its lens in words, its outcome and its proof state when it has one, `security · filed as
#14 · proven` (`wordFindingMeta`). The proof states read `proven`, `unproven`, `proving` (pending)
and `not proved` (not applicable), nothing for a finding with none, and a state orbit adds later as
itself. The outcomes read
`filed as #14`, `merged into #15`, `dismissed: <reason>` (`dismissed` with none), `undecided`
(also when a finding names none), `unanswered`, `fixed`, `given up`, `verified: <reason>`
(`verified` with none) when the raising lens accepted its fix, and `reopened: <reason>` (`reopened`
with none) when it didn't, and an outcome orbit adds
later as itself. The findings are no list items, so the group's rows stay its only ones. Then
come its rows, drawn as on Work, under a disclosure button counting them, `6 review tasks`
(`1 review task` for one; `wordGroupDisclosure`), so a group leads with its strip and findings, as
`alt-a-reviews.html` shows it (decision 64). Whether the rows show is `findGroupDisclosure`: as the
group's opening was last set, else closed, running or not. The highlight
moving onto one of the group's rows opens it (`followGroupMark`), so `j`/`k` open the group they
enter, and a click on the disclosure toggles it (`toggleGroupDisclosure`), its chevron pointing
down while open (`aria-expanded`). The click wins over the highlight: it closes a group holding
the highlighted row, whose row stays highlighted though hidden, and the next `j` or `k` opens the
group again whichever row it lands on in it, so the keys still reach every row. Only the
highlight's moving opens a group: the list let go, or Flow toggled, and held again with the
highlight where it was leaves a closed group closed. A group's rows keep the
list's order, and the groups go newest first, by where their newest task stands in the list. A
fix indents under the task it fixes only when that task is in its group.

A lens task's row is titled by its lens, by its role (`bugs-reviewer` as `Bugs`, from `LENSES` in
`web/src/view/lensStrip.ts`), rather than its prompt's `Review 3c19f0e` on every lens, and its tag
drops the role the title names, keeping its lane (`review`), or showing no tag for none; a merge
pass's row is titled `Merge pass`, and a prover's (origin `prove`) `prover`, keeping its lane in
its tag as a lens's does; every other row, a fix among them, keeps its prompt's title
and its tag.

The groups sit inside the task list card's region, so its name and keys stay as they are: the
keys move through every row across the groups in the order they're drawn (`listShownTasks` in
`web/src/state/taskRows.ts` takes the tasks of the rows the tab lists, with `orderTabTasks`, and on
Reviews those are its groups' rows flattened, closed groups' included), `j` from a group's last
row landing on the next group's first, opening that group's disclosure, and act on the
highlighted row as before. Keeping the highlighted or followed row in view finds it among the rows
drawn by its task; a followed row in a closed group isn't scrolled to.

## The pipeline row

Atop the Work tab, over its task list, a card named `Pipeline` counts Work's tasks by stage
(`countPipeline` in `web/src/view/taskTabs.ts`, drawn by `PipelinePanel` in
`web/src/ui/Panels.tsx` as `alt.css`'s `.pipeline`): Draft (drafts), Queued (pending tasks),
Coding (running ones), Verifying, Held (completed tasks waiting to merge, counted there and not
under Landed; a task of another status listed waiting counts by its status, as Flow places it) and Landed (completed ones), in that order with a chevron between each and the next, on the numbers'
line. A
task that gave up, failed, stopped or went unverified stands at no stage, and review tasks, on
Reviews, never count. Each stage shows its count over its label and reads `1 Coding`; Coding,
Verifying and Held, the stages of kind `current`, take the tone `active` while their count isn't
zero and show it in the running colour (`.pipe-stage.active`); every other stage is `idle`. Reviews and Checks show no pipeline row.

## Rows

The list is a card, as `orbit.css` draws the right panel's cards (`.card`), headed `Work` or
`Reviews` with a muted note beside it (`.sub`) saying what the list's title adds: the task it follows,
`following #8`, or `held`, then the lane it's narrowed to, `held · review` (`wordTaskListSub` in
`web/src/view/tasks.ts`); nothing while it follows no task and isn't narrowed. The card's region
keeps the list's title as its accessible name (`Task list · merges held: stress failed`, from
`titleTaskList`); the merge hold that title names shows in the
top bar's amber pill, and not in the visible head. On Work and Reviews the card takes the right
panel's spare height, at least 120px, and its rows scroll in its own body (`.card-body`), so the
cards under it, the agents pane among them, show whole at the panel's foot.
Each row is drawn as `orbit.css`'s `.task-row`, by the rules in `web/src/view/tasks.ts`:

- The task's status icon, then its bare id, dim and monospaced (`.tid`), and its title, the
  prompt's first line (`40 Review it`). The icon is one of `orbit.css`'s `.status` shapes, from one rule,
  `findStatusLook` in `web/src/view/status.ts`, which a verification step's status takes too:
  completed is `done` (a tick), error is `failed` (a `!`), and gave up `failed` too, named
  `gave up`; pending is `pending` (a dashed ring); running is `running`, and verifying `running`
  too, named `verifying`; cancelled is `stopped` (a square); unverified, a failed check's task, is `failed`
  as Flow shows it, named `unverified`; a draft is `draft` (a plain ring). Each shape differs as well as its colour, and
  `StatusIcon` (`web/src/ui/StatusIcon.tsx`) names it with its word (`role="img"`, `aria-label`),
  so status never relies on colour alone. A running icon turns by CSS alone, so nothing redraws
  its row to animate it, and `prefers-reduced-motion` stops it.
- A fix task sits under the task it fixes on a tree line (`.task-row.fix`), showing its own id
  (`13 Fix failing check: Unit tests`), when the task it fixes is on the same tab.
- Under the title, a role tag naming its role, then its lane when that isn't `work`
  (`reviewer · review`), then a dim details line: the task's model and tools, `fix 1/5` while its agent
  fixes a failed check, what it spent or `usage unknown`, that it waits for a coder, for its
  checks' slot or for memory, as the session's activity says (`waiting: 3 coders busy`), `edited by <role>` on a draft a role
  edited, every skill its agent gets (its role's, a `+`, then its own and the project's mapped
  ones), and `waiting to merge` while merges are held and its verified work waits for them, only on a
  completed task (`isWaitingToMerge` in `web/src/view/tasks.ts`, which the pipeline and Flow share). A
  task that landed reads `landed` and the first seven characters of its `commit`, then what it
  spent, alone (`landed 8e41c2a · $0.22`). A fix filed for findings, or one they were merged into,
  reads where it came from in place of its model and tools (`from review of #7`, or
  `from review of #6, #7` from a batch review), ending `blocking` in red (`.sev-block`) when one of
  its findings blocks, until it lands (`findIndexedFiledFrom` in `web/src/view/lensStrip.ts`).
- Under a reviewed task's details, its lens strip (see [The lens strip](#the-lens-strip)).
- Under a task that failed, gave up or stopped, why, in red (`↳ Unit tests failed`), cut to the
  list's width with an ellipsis, then a `why?` link, always in view, that highlights the row and
  opens the why modal as `f` does. Both show on exactly the rows `f` opens the modal for, those
  with a reason (`isExplained` in `web/src/view/tasks.ts`).
- At its right, on a draft, an `Accept` button (titled `Accept (a)`) doing what `a` does on it,
  at the row's right edge, and a `⋯` button opening the row's menu, for the mouse: `Accept`, disabled
  unless the task is a draft, `Remove` and `Edit`, each doing what `a`, `x` and `enter` do on it. On a
  draft the `⋯` sits under `Accept`, taking no room beside it, so the title wraps only at `Accept`;
  on other rows it ends the title's line. One menu is open at a time, the list holding which; the
  menu is the `Menu` the nav's rows and the top bar's menus share (`web/src/ui/Dropdown.tsx`).

The highlighted row carries `aria-current="true"` and the accent tint. On Work, the list ends with
a dim `New task` row beside its plus icon, which no task's
row is.

## The lens strip

A task some review task reviewed (one whose `reviewed` holds it, a batch review's giving every
task it reviewed the strip) carries a lens strip under its details on Work, as
`alt-a-work.html` draws it (`.review-strip`; `buildLensStrip` in `web/src/view/lensStrip.ts`,
drawn by `LensStrip` in `web/src/ui/LensStrip.tsx`):

- A square per lens, F B T L S P, from the review task of the `fit-reviewer`, `bugs-reviewer`,
  `tests-reviewer`, `logic-reviewer`, `security-reviewer` and `performance-reviewer` roles, in
  that order, its latest if a lens reviewed it again; a lens with no review task, disabled or
  skipped for a commit that changed no code, has no square. A square waits (`.lens.wait`, a
  dashed outline) while its task is pending, runs (`.lens.run`) while it runs or verifies, and
  once completed blocks (`.lens.block`, red) if it reported a blocking finding whose outcome is
  neither `undecided`, `dismissed` nor `verified` (a `reopened` one still blocks), shows a finding (`.lens.find`, amber) if it reported any
  finding not dismissed, an undecided or verified blocking one included, and is clean (`.lens.ok`) with none
  or only dismissed ones; a lens task that errored, gave up, was cancelled or went unverified has
  failed (`.lens.fail`, outlined in the error colour).
- Then, when prover tasks (origin `prove`, `PROVE_ORIGIN`) reviewed it, an arrow and a P square
  over all of them: running while any runs or verifies, waiting while any waits and none runs,
  and once all have ended failed when the last to end failed, else done (`.lens.ok`). A review
  with no provers has no P square, and a prover is never a lens.
- Then, when a merge pass (origin `merge-pass`) reviewed it, an arrow and an M square, by its
  status alone: waiting, running, done (`.lens.ok`) or failed.
- Each square shows its letter and is named, and titled, by its lens and how it looks
  (`role="img"`, `Security: blocking`, `Bugs: running`, `Provers: running`, `Merge pass: done`),
  so the strip never relies on colour alone. A lens square whose findings have proven or unproven
  ones names their counts after its look, `Bugs: blocking, 1 proven, 1 unproven`, and either count
  alone when the other is none.
- Then the count of findings its review reported, dismissed ones included, in amber
  (`3 findings`, `1 finding`, nothing for none), and the tasks filed for them, each once in the
  findings' order (`→ fixes #14, #15`), the task a finding was merged into among them.

A review that found nothing is all clean squares with no count; the strip follows the review
tasks' `TaskChanged`, and its row is drawn again only when what the strip draws changes.

Each rebuild of the rows indexes the session once (`buildReviewIndex` in `web/src/view/lensStrip.ts`,
called by `buildTaskRows`): one pass over its tasks and their findings maps each reviewed task to
its review tasks, in session order, under every id a review's `reviewed` names, and each filed
task to the findings filed as it or merged into it, so each row's strip and fix origin are looked
up by its id, and a rebuild costs the session's tasks and findings once rather than once per row.

## What the session has spent

In the right panel's header, between its tabs and its Run button, a dim line says
what the open session has spent (see
[The web app's shell](shell.md#the-top-bar-and-the-panel-header)), everything its
agents have spent, the planner's turns and tasks since removed included. The
total starts from the usage the session saved, which its `Snapshot`'s session carries, and adds
each `TurnFinished` of the session that comes live with a usage (`spent` in
`web/src/state/conversation.ts`, added to by `addSpent`); the turns the `Snapshot`'s transcript
and earlier pages replay are in the saved total already, so they add nothing, and attaching
another session starts afresh from what that one saved. It's worded (`subtitleTaskList` in
`web/src/view/tasks.ts`; see [What tasks spend](../tasks/spending.md)) as `1.2M tok · $0.84`,
only the cost with no tokens (`$0.22`, or `0.62 credits` for credits alone), or
`1.5k tok · $0.30 · 0.62 credits` for both,
cut with an ellipsis where the header leaves it no room.
A session that has spent nothing shows nothing there. It's the same whatever lane the list is
narrowed to.

While sets or blocking findings hold merges, the list's title, its region's name, names them first
(see [Merge holds](../verification/merge-holds.md)): `Task list · merges held: stress failed`,
several sets joined with commas, then `blocking finding` or `blocking findings`, before `held`
and the lane (`titleTaskList` and `wordMergesHeld` in `web/src/view/tasks.ts`).

The rows follow the session's `Snapshot`, then `TaskListChanged` and `TaskChanged` (see
[Tasks](../protocol/tasks.md)), and a `TasksChanged` a log replayed holds; a `TaskListChanged`
applies its changed tasks and order to the list (`applyListChange` in
`web/src/state/conversation.ts`), and a `TaskChanged` redraws its task's row alone. The waits come from
the session's activity in the `Catalog` and `SessionStateChanged`, the tasks waiting to merge from
the `Snapshot` and `SessionStateChanged`, and the roles' lanes and skills and the mapped skills
from the `Catalog`. The rows update while the sidebar is hidden, and are built again only when
these change: a transcript event that leaves the tasks alone builds no rows.

## Following and holding

The list follows the active task, the topmost running or verifying one of those it shows
(`buildShownTaskList` in `web/src/state/taskRows.ts`, through its private `findFollowed(following, shown)`, which names none while the list is held): it scrolls its
own body as little as brings that task's row into view, with the row above it where there's room, and only when it's out
of view. A click on a row holds the list, its title reading `Task list · held` and its head's note
`held`, and highlights that row, which shows only while the list is held; `j`/`k` (or the arrows)
then move the highlight, before the conversation's keys. A held list doesn't scroll by itself,
however the tasks change: it scrolls only to bring the highlight into view as the highlight moves,
so a list scrolled away from its highlight stays where it is. `esc` lets go: the list follows
again, scrolling to the active task at once, and `j`/`k` move through the conversation again. Scrolling the list's body yourself holds it too, by the mouse wheel over its rows,
its scrollbar, touch or the keyboard, so rows scrolled to stay put as the tasks change, its title
reading held, but gives it neither its keys nor a highlight: `j`/`k`, `enter` and `esc` still go
to the conversation, and only a click on a row picks one for the list's keys, the list's
`following` reading `held` after a scroll and `picked` after a click, which a scroll then leaves
picked (`findHeldTaskRow` in `web/src/state/app.ts`). The list
holds on each scroll of its body that something the user did backs, a wheel over it, a press on
its scrollbar, a touch on it or a key that scrolls it, within a second before (or while the press
or touch lasts), or a quarter of a second after, as Chrome may fire a wheel's scroll before the
wheel. The scrolls the browser makes by itself, clamping the list's body as its rows get fewer or
as it grows taller while scrolled to its end, hold nothing, and the list's body anchors no scroll
(`overflow-anchor: none`), since the list places the row it follows itself. The list's own
scrolls to keep a row in view don't hold it, as it notes where each left its body; nor does
scrolling the panel body or another card's own body, such as a long Verification or Agents
card's. The list's body is a different element on Work and on Reviews, so switching tabs moves
these listeners onto the body drawn, and scrolling it holds the list on either tab. A click on
the highlighted row of a list a click holds edits its task, or adds one on the `New task` row, so a double
click edits too (`pickTaskRow` in `web/src/state/app.ts`). A click on a row's `⋯` menu never
edits: it holds the list and highlights the row (`clickTaskRow`, handling its `taskClicked`). A
click on a task's row lets go of an agent's row clicked, and a click on a conversation entry lets
go of the list. The highlight moves onto the
`New task` row after the last task, and starts there on a list with no tasks. A new `Snapshot`
follows again, with all the lanes shown, keeping the highlight only on a task it still lists, as
the highlight is also [Flow](flow.md#selection)'s selection (`keepTaskList` in
`web/src/state/taskList.ts`).

## On the held list

These keys are bound while a click on a row holds the list, not while a scroll alone holds it.

- `f` on a task that failed, gave up or stopped opens a modal titled by its id, `Why task 40
  failed` (`stopped` for a cancelled task), with its reason, a blank line and its details in full.
  It shows the task as it was when opened; `j`/`k` scroll it, `y` copies its reason and details
  to the clipboard, a toast saying `Copied 3 lines` or why it couldn't, and
  `esc` or its `Close` button closes it. While it shows, only its keys are bound. A click on a row's
  `why?`, on the list held or not, opens it too, its row highlighted, rather than the editor.
- `L` narrows the list to each lane the tasks on its tab run in, in the order the catalog lists the roles,
  then shows them all again, the title naming the lane: `Task list · review`, or
  `Task list · held · review`.
- `enter` opens the [task editor](task-editor.md) on the highlighted task, or on a new task on the
  `New task` row. On a running or verifying task, or a review orbit queued, it opens nothing and
  says why under the list, as the backend would refuse it (`Task '12' can't be edited while it
  runs.`).
- `a` accepts the highlighted task, sending `AcceptTask`, if it's a draft, and does nothing
  otherwise. The rule is written once, `isAcceptable` in `web/src/view/tasks.ts`: the row menu's
  `Accept` is enabled by it, and `a` sends what `decideAccept` in `web/src/state/app.ts` returns.
- `x` removes the highlighted task, sending `RemoveTask` at once, with no confirmation asked.

A refusal of `AcceptTask` or `RemoveTask` shows in the conversation as an error, as every
refusal nothing awaits does. A refusal of an `AddTask` or `EditTask` whose [editor](task-editor.md)
has closed shows its reason under the list, until the next of these keys. The list changes when
the control plane sends the new tasks (see [Tasks](../protocol/tasks.md)).

## Hiding the sidebar

`ctrl+b`, or the top bar's `Toggle sidebar` button, hides the sidebar, in the right panel of
[the shell](shell.md), so the conversation takes its width, and again shows it as it was; it doesn't
work while typing, and the browser doesn't act on it. Below 1100px wide the sidebar starts
hidden, as resizing the window below 1100px hides it, and `ctrl+b` shows it as a drawer over the
conversation (see [The drawers](shell.md#the-drawers)). While it's hidden, a held list's keys
aren't bound, so `j`/`k` move through the conversation.
