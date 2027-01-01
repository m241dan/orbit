---
type: concept
title: Reading past findings
description: The read-only list_findings tool, which shows an agent this workspace's past review findings from every session, with counts by kind per planned commit, a page at a time.
covers:
  - src/orbit/agent/domain/finding_list.py
  - src/orbit/agent/domain/paging.py
  - src/orbit/agent/application/finding_list.py
  - benchmarks/test_finding_list_page.py
---

# Reading past findings

`list_findings(kind, since, page)` reads this workspace's past [findings](findings.md), from the
open session's task list and every saved session's, as they are at each call, and changes
nothing. It's granted through a role's `tools` like any other orbit tool (see
[What a role's agents may use](../runtimes/role-tools.md)); the built-in `lessons-writer` has it (see
[The lessons writer](lessons.md)), and a role without it is refused (`Your role (coder) can't use list_findings.`).

The findings are those kept on each review task's `TaskState.findings`, and on each coder task's
for its coders' concerns, which keep no body. Each is one entry:

- `<session id> · task <review task id> · <finding id> · <title> · <lens> · <kind> · <outcome> ·
  commit <reviewed commit>`, the kind reading `no kind` for a finding reported before kinds were
  kept. The reviewed commit is the first 7 characters of the `commit` of the first task in the
  review task's `reviewed`, in the same session, that has one; a whole-codebase review names no
  task, so it shows `—`.
  A coder's concern (a finding by `coder`, `CONCERN_REPORTER`; see
  [Coders' concerns](findings.md#coders-concerns)) is kept on the coder task it was raised on, so
  its entry names that task and that task's own `commit`.
- When the task filed for the finding is in the same session, a line `Filed as task <id>:` and
  that task's prompt, indented four spaces and cut to 1000 characters, ending `[… cut]` when cut.

## Counts

Every page opens with the counts over the whole window, `since` applied and `kind` not:
`Planned commits: N`, the tasks of origin `planner` with a commit; then each of the nine kinds, in
order and zero included, with its count per planned commit (`missed_user: 2 (0.50 per planned
commit)`, `—` with no planned commits); then `No kind (reported before kinds were kept): N`, the
lens findings without a kind; then `Coders' concerns: N`, counted apart from the kinds. The
entries follow after a blank line, or `No findings yet.` (`No weak_test findings yet.` for a
kind).

## Arguments

- `kind` lists only that kind's findings. An unknown kind is refused as `report_finding` refuses
  it, listing the kinds.
- `since` is a commit, in full or as a prefix. When some task in this workspace's sessions landed
  as it, only lens findings from review tasks started after that task ended count, coders'
  concerns whose coder task landed (ended) after it, as that is when a concern reaches its review,
  though the coder may have started before, and only planned commits that ended after it; a task
  without the time needed is left out. A prefix of more than
  one landing commit is refused (`abc1 matches more than one commit; give more of it.`). When no
  task landed as it, as for the base's head a hand-fired lessons run records after a commit made
  outside orbit, the cutoff is instead when git committed it: the handler asks the coder tree's
  `find_commit_time`, but only for 4 to 64 hexadecimal characters. A commit neither a task nor git
  knows, or one git can't single out, is refused naming it (`No task in this workspace landed as
  abc1234, and git knows no commit abc1234.`), as it is in a workspace without a git tree, and a
  git failure is refused with git's message (`Couldn't look abc1234 up in git: …`).
- `page` pages 20 entries at a time, newest first by the moment that windows each finding, a
  lens finding's review task's start or a concern's coder task's end (none last), then by
  finding id. A footer names the page as [`list_tasks`](../planning/task-list-tools.md)' does
  (`Findings: page 1 of 2; list_findings(kind="weak_test", page=2) shows the next 20.`), and a bad
  or past-the-end page is answered as there (`There are only 2 pages of findings.`).

It reads only the other saved sessions' tasks, through the session store's `list_task_states`,
which selects their task rows alone: neither the sessions' records nor the open session's saved
copy, whose tasks come from the open session's board. Without `since` it reads every saved
session. With `since`, it first resolves the cutoff with the store's `list_landings`, which
returns only the commit and end time of the saved tasks that landed as a commit starting with
`since` (SQLite reads them from the task rows' JSON, leaving out rows that aren't JSON or lack
either), then the open session's landings, then git; and it then asks `list_task_states` for the
task rows of only the sessions last active after the cutoff, along with any last active in the
cutoff's millisecond, such as the one whose landing set it (SQLite compares `last_active` by
`julianday`, and the tests' in-memory store cuts both times to the millisecond). A session last
active before the cutoff can hold no task that started or ended after it, so the reply is the
same as reading every session. When those can't be listed, or one session's tasks among those
read can't be read, it answers from the open session alone, its cutoff found from the open
session's landings or git, with a line under the counts: `Saved sessions couldn't be read, so
this covers the open session only.` A listing failure is reported as any other is; a session
outside the window is never read, so one that can't be read there doesn't bring the note.

The picking, ordering, counting and wording are pure functions in
`orbit.agent.domain.finding_list`, over the sessions' tasks as `(session id, tasks)` pairs and
their landings as `Landing`s (`find_landed_since`); `orbit.agent.application.finding_list`
gathers them, with `SessionKeeper.read_saved_landings` and `read_saved_tasks`, and looks a
`since` no task landed as up in git, after the landing lookup, which needs no git. The benchmark
`benchmarks/test_finding_list_page.py` times a page since a recent landing over 300 saved
sessions.
The paging rules and their wording are `orbit.agent.domain.paging`'s, shared with `list_tasks`,
and the tool's description gives its page size from `FINDINGS_PER_PAGE`.
The [Learning from reviews plan](../plans/00104-feature-learning-from-reviews.md) records the
tool's requirements.
