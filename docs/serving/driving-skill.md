---
type: concept
title: Driving orbit from an assistant
description: The driving-orbit skill in skills/driving-orbit/, with which a coding assistant outside orbit drives a running one from a terminal; installing it, how its drive command reaches orbit, and how watching ends.
covers:
  - skills/driving-orbit/SKILL.md
  - skills/driving-orbit/redeploying.md
  - skills/driving-orbit/scripts/*
  - src/orbit/headless/drive_progress.py
---

# Driving orbit from an assistant

The `driving-orbit` skill is a frontend for a coding assistant, such as Claude Code, that works
outside orbit: it hands orbit work, follows it and reports to you, over the same protocol the web
app speaks. It's apart from the [skills orbit ships](../skills/shipped.md), which orbit gives its
own agents.

## Installing it

Link or copy the folder to where the assistant looks for skills:

```sh
ln -s /path/to/orbit/skills/driving-orbit ~/.claude/skills/driving-orbit
```

Tell the assistant, in its own notes, how to reach your orbit, such as
`ORBIT_EXEC="podman exec -i deploy_orbit_1"` for the [compose stack](container.md).

## How it reaches orbit

`scripts/drive` hands `scripts/drive.py` to the Python orbit is installed in, which it reads from
the `orbit` command, or takes from `ORBIT_PYTHON`. With `ORBIT_EXEC` it does so through that
command, in a container, where nothing is copied. The driver uses orbit's own client, so it finds
the `orbit serve` running there as every frontend does ([Finding the server](finding-the-server.md)),
or joins the one `--connect` or `--remote` names ([Connecting](connecting.md)). Keep the skill at
the release orbit runs, as the driver imports orbit's modules.

A file goes to the planner through standard input, so its path needs to exist only where the
command is typed: `drive send WS "Build this." --attach spec.md < spec.md`.

Every line the driver prints from what orbit sends, such as a session's name, a workspace's label,
an agent's message or a task's title, goes through one printer, `say_text`, which prints the text
one line at a time with its control characters stripped, so none reaches your terminal as an
escape sequence; `say_lines` hands it each of several texts.

What the driver says of sessions, tasks and events, which sessions count as working, what waits
for the owner, in a snapshot or as an event comes, how a command's workspace and session are
found, how a watch follows a session and ends, what `idle` and `check` conclude and with which
exit code, where `log` says older events begin, which argument sets are wrong usage, and its exit
codes are Domain rules in
`orbit.headless.drive_progress`, inside the package, where the import contracts and unit tests
reach them. A watch is a frozen `Watch` value, whose `waiting` is `unattended` until something waits for
the owner and `waiting` from then on, and `step_watch` gives the next one for each event,
with the lines it says and whether the session started or stopped working or something began to
wait for the owner; `drive.py` keeps the workflow, replacing the watch, printing and timing. A
paused session is worded as `orbit status` words it, through the protocol's `word_pause`
(`run paused: usage limit on claude; starts again at 14:00`, in local time) and
`word_habitat_pause` (`Run paused: waiting for the habitat to gain podman`). `drive show` lists
every task but those ended for good (completed, unverified or gave up), the protocol's
`ENDED_FOR_GOOD_STATUSES`.

What waits for the owner, as `list_waiting` words a snapshot, is each held tool call, each held
consultation, then each [hidden scenario](../verification/scenarios.md) whose title is a draft
and isn't retired, as `WAITS FOR THE OWNER scenario <id>: approve the title "<title>"`
(`word_scenario_waiting`), then each scenario whose arbiter asks the owner a question, as `WAITS
FOR THE OWNER scenario <id>: answer "<question>"` (`word_scenario_question`), then a storage
halt. A `ScenarioChanged` for such a draft is worded the
same way; one approved or retired is worded `scenario <id> <approval>, <status>: "<title>"`. A
draft title holds no work, so it ends a watch only as it newly asks for approval: the watch's
`Teller` remembers in `drafts` the ids it has seen waiting, from the snapshot and from events, and
`is_for_owner` counts a `ScenarioChanged` for a draft, non-retired scenario only when its id isn't
among them. A draft approved or retired leaves `drafts`, so turning draft again asks anew. `drive decide WS scenario <id> allow` sends
`ApproveScenarios` for that one id and prints the reply as every action does; a title is only
approved, so `deny` or `allow_hour` for a scenario fails before anything is sent, with status 1
and `A scenario's title can only be approved: answer allow.` (`check_answer`). A `decide` number
below 1 fails the same way, before anything is sent, with `There is no <what> <n>: they count from
1.` (`check_number`). `drive decide WS scenario <id> allow --standing` sends it with `standing`
set, saying the title is approved under the owner's standing permission, so Orbit keeps it as
`approved_by` `standing` rather than `owner` (see
[Approving titles](../protocol/scenarios.md#approving-titles)); the skill tells the assistant to
add it only then, never when the owner approved that title themselves. `--standing` with a
tool-call or a consultation is wrong usage, exiting with status 2 and `--standing approves a
scenario, not a tool-call.` or `not a consultation.` (`find_usage_problem`); with `deny` or
`allow_hour` for a scenario it fails as those do without it.

A `ScenarioChanged` carrying a question is worded as `list_waiting` words it, and `is_for_owner`
counts every one, so a question ends a watch as it's asked; one answered carries none, and is
worded by its state again. `drive answer WS SCENARIO TEXT` sends `AnswerScenario` with the
scenario's id and the owner's text and prints the reply as every action does. An answer of no
characters or more than `MAX_SCENARIO_ANSWER_CHARACTERS` (2000) fails before anything is sent,
with status 1 and a line naming the limit, `An answer holds 1 to 2000 characters, not <n>.`
(`check_scenario_answer`); an answer of the right length naming a scenario below 1 fails the same
way, as `check_scenario_answer` hands the number to `check_number`, with `There is no scenario
<n>: they count from 1.`

`drive retire WS SCENARIO` sends `RetireScenarios` for that one id and prints the reply as every
action does; the skill tells the assistant to retire a scenario only when the owner asks. A
scenario below 1 fails before anything is sent, with `There is no scenario <n>: they count from
1.` (`check_number`).

## How watching ends

`drive watch` prints messages, tasks changing status, merges, errors and notices as they come,
and auto's end as `auto ended, <outcome>: <text>`, the text its `reason` when it has one, such as
`planner_failed`'s error, else its summary. It
ends with status 3 as soon as a tool call or a consultation is held for the owner, a scenario's
title newly asks for approval, a scenario's question is asked, or storage fails; a snapshot ends it only for a held tool call, a
held consultation or a storage halt (`is_holding_work`), and the drafts it holds are printed and
remembered but don't end it, nor do later changes to them, such as their status or files; with 0 once the session has been idle for `--quiet` seconds, 60 by default, as the planner's
auto depth pauses between phases; and with 4 when `--minutes` pass while it still works. A session
paused for a usage limit or its habitat counts as working, as it starts again by itself.
