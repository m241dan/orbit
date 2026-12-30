---
type: concept
title: The web app's conversation tabs
description: The strip of tabs above the web app's conversation, as pills, which tab each agent's, trigger's and task's entries go under, their running and unread dots, the All tab's count of requests held for approval, and the separators between their groups, and switching between them with clicks, tab, shift+tab and alt+t.
covers:
  - web/src/view/tabs.ts
  - web/src/state/tabs.ts
  - web/src/control/tab-keys.ts
  - web/src/ui/TabStrip.tsx
---

# The web app's conversation tabs

Above the conversation's timeline (see [The web app's conversation](conversation.md)), a strip of
tabs narrows it. The rules
are in `web/src/view/tabs.ts`.

## The strip

The tabs are pills (`.tabs`, `role="tablist"`, each a `.tab` with `role="tab"` and
`aria-selected`), the one shown filled. The roles' tabs (`.tab.role`) show their names
capitalised, `Planner`, `Coder`, through CSS, their text left as the names are; the triggers' and
the temporary tabs show theirs as they are. The planner's tab carries the planner's avatar before
its name, as the mockup's does.

- **All**, showing everything.
- A pinned tab for each built-in role, **planner**, **experimenter**, **coder** and **reviewer**,
  but that of a role whose agents start only from triggers with a `tab` and which isn't
  conversational, which with the shipped triggers leaves out **reviewer**.
- One for each tab the Catalog's triggers name, in their order: with the shipped ones
  **review**, **super-review**, **knowledge-review**, **lessons** and **overview**.
- One for each other conversational role of the workspace the app is on, such as **architect**.
- A temporary tab for each agent of any other role, such as a named set's run's `checker`,
  named by role and numbered (`checker`, `checker 2`), in italics, which closes when the agent exits,
  showing All if it was shown; its entries stay under All.

A separator (`.tab-sep`) sits wherever the strip passes from one group to another: from All and
the roles' tabs to the triggers', from those to the other conversational roles', and from those
to the temporary tabs (`isGroupStart` in `web/src/view/tabs.ts`).

The pinned tabs follow the Catalog's triggers and the roles of the workspace the app is on, and are
rebuilt when it moves to another; entries already shown stay under the tabs they went under.

## Which tab an entry goes under

Every entry shows under All, and under the tab its agent writes into: its trigger's tab, when the
Catalog has one and the trigger queues the agent's role, else its role's pinned tab, else its own.
Your prompts go under the tab of the role they're to. A task's header, verification results and
merge notes go under its trigger's tab, if the trigger its origin names queues its role, else its
role's, so a fix a merge pass files for the coder reads under **coder**; those of a task in a role
with no pinned tab, or not listed, show under All only, as do notices. A consultation shows under
its asker's tab.

The one exception is an entry a page of one conversational role's events brought (see [Paging back
through history](conversation.md#paging-back-through-history)): it shows under that role's tab
alone, never under All, so All doesn't show the role's messages with the other agents' events
between them missing. Each entry's `scope` says which it is, `all` or `tab`.

Whether the speaker changed is judged within the tab shown, so under All, where agents interleave,
messages are headed more often. Agents of one role at work in the same trigger's tab at once are
named by their role, numbered in the order they started (`bugs-reviewer`, `bugs-reviewer 2`), a
name that heads their messages and prefixes their calls; once the first exits, the next takes the
bare role, and each keeps the name it had for its later entries, such as its exit rule.

## Dots

A tab shows a pulsing dot (`.live`) before its name while one of its agents runs, a conversational role's while its lane is busy
(the Snapshot's `busy`, then `BusyChanged`, and from the moment the prompt sends to it), and an amber dot (`.unread`) after it while it has output not yet seen: an
entry a live event added or changed under it while another tab was shown, but your prompts and
agents starting and exiting. Showing the tab clears it, and a new Snapshot clears them all. A tab with a dot says so in words in
its tooltip (`coder: at work, unread output`, `wordTabDots`).

While requests wait for your approval, the All tab carries an amber badge (`.count`) counting them;
the [decision card](approvals.md#the-decision-card) at the end of every tab's timeline speaks for
them, so the badge is hidden from assistive technology.

## Switching

Click a tab, or press `tab` and `shift+tab` to show the next tab and the one before, wrapping
round. `alt+t` (in place of `ctrl+t`, which browsers keep) shows the planner's tab, then each other
conversational role's in turn, then the tab you were on before the planner's, or All if it has
closed. These keys, bound by `bindTabKeys` in `web/src/control/tab-keys.ts`, work while the
conversation shows on a workspace (not [Flow](flow.md)), nothing covers the page and no picker is
open, and not while typing: `listPageLayers` in `web/src/control/key-layers.ts` adds their layer
while `isTabStripShown` holds, after the detail pane's, the task list's, the agents pane's, the
conversation's and the prompt's, so a key one of those takes comes first.
Each tab keeps its own scroll position: one scrolled up stays where it was when you come back, and
one at the bottom follows the latest output.

`t`, under the same conditions, hides agents' dim messages, still thinking
out loud, in every tab, and again shows them (see
[The web app's conversation](conversation.md#thinking-and-final-answers)).
