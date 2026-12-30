---
type: plan
title: Learning from reviews requirements
status: done
date: 2026-12-26
---

# Learning from reviews requirements

The requirements and plan for phases 1 to 4 of the design "Learning from reviews" (`.orbit/uploads/2026-12-26-learning-from-reviews.md`, checked against `ef2d5849`; main is now `b542e8df`, which changes nothing the design relies on). All four phases were planned together, with no stop between them. This record stands without the upload. `PROTOCOL_VERSION` stays at 7. The kind added to findings is an optional addition to the protocol, so older apps keep working. The session format goes from 46 to 47.

## Goal

Stop coders repeating the mistakes reviewers keep catching. Prevent them first, catch them before landing second, and carry each review's lessons into later tasks. Reviewers stay exactly as strict as they are. Every coder is a new agent that ends before its review starts, so today nothing it got wrong reaches the next one. Some mistakes will always get through, so the aim is fewer repeats, not none. Reviewers remain the safety net.

## Definition of done

Before this Orbit is updated on the owner's machine, the following must hold:

- Every new finding carries the kind of mistake behind it, and an agent granted `list_findings` can read past findings and their counts by kind.
- The planner's instructions say its prompts name every user of a changed rule, the layer that owns each new rule, the outcome of each failure path and the wiring to prove.
- The coder's instructions settle the same questions before its tests, and check its own diff against the project's lessons, with `check_my_work`, before its final check run.
- A `lessons` trigger queues a `lessons-writer` run every 10 planned commits. Its suggestions are added as drafts, each citing its findings, and nothing it drafts runs until it is accepted.
- Every acceptance check below passes in the tests.

What can only be checked once this Orbit is updated is left for a live session: the self-check showing in coder transcripts, the cost of an average planned task against $1.58, whether the `other` labels are usable, and whether the eight repeated kinds fall from about 1.1 per planned commit to 0.55 or less over the next 40 planned commits.

## The kinds of mistake

1. A finding's kind is one of eight, plus `other`, fixed in Orbit's code. It is an open set: a `str` alias with its values as constants in `orbit.protocol`. This was chosen over a closed `Literal`, which a newer peer couldn't extend.
   - `unhandled_failure`: stuck, leaking or racing after a failure, restart or cancel.
   - `untested_wiring`: no test that a setting or part is wired in.
   - `misplaced_rule`: a rule decided outside Domain.
   - `missed_user`: a rule changed and its other users missed.
   - `stale_docs`: docs left untrue.
   - `weak_test`: a test that can't fail.
   - `duplicate_rule`: the same rule written twice.
   - `unchecked_input`: an untrusted path, name, git config or tool argument used unchecked.
   - `other`: none of these fits.
2. Reviewers change only to label each finding's kind. They stay exactly as strict, over loosening anything: fewer findings can only come from better work. They pick the cause rather than the symptom, or `other` when none fits. Nobody rechecks a label; counts are for trends.
3. `report_finding` requires `kind`. A missing or unknown kind is refused with the list of kinds. This was chosen over a default of `other`, which would hide reviewers that never label.
4. A finding saved before kinds has none, and is counted apart.

## Prevention

5. The lessons live in a project skill, `.orbit/skills/lessons/SKILL.md`, mapped through both `[[skills]]` entries of `.orbit/config.toml`. Every agent on that code gets it, the planner included, and Orbit's shipped instructions stay general. This was chosen over Orbit's own skills, which every project would get.
6. The skill holds at most eight lessons, one question per kind, each with the action that answers it; a new lesson replaces the weakest. This keeps it short enough to act on. Lessons aren't matched to files: one list for all code, over file-matched reminders, which were right 20% of the time against 13% for showing every kind.
7. Before its tests, the coder settles three things:
   - For each step that waits or changes several things, what happens on refusal, failure partway, cancel, restart and a second call at once.
   - Every other reader, caller and concept of each rule being changed, and any function that already holds a new rule.
   - Which layer owns each new rule.
   Then it turns each answer into a test.
8. After the code works and before the final check run, the coder rereads the whole diff, goes through the project's `lessons` skill if it has one, and breaks each Done behaviour to see a test fail. It comes before the final checks because Orbit reuses those passes only when no other tool call comes between them.
9. Every user of a rule the task changes is part of the coder's task. Unrelated problems are the reviewer's.
10. The planner's prompts change in three places:
    - Where lists every user of a changed rule, found by search, and asks the coder to confirm the list.
    - Change names the layer that owns each new rule.
    - Done has a row for each failure path that applies, and one for wiring: "setting X, given a non-default value, reaches Y".
11. Python's `models.md` says an internal parameter carrying a setting or a port that Entry must supply has no default. Null-object defaults stay for parts that are truly optional, and real defaults for effects such as `now` and `new_id`. The rule applies only to new and changed code, over a sweep of old code.
12. The machine-limits rule the owner set on 2026-12-25 goes into the `orbit` skill and `docs/habitats/settings.md`. It is written down only; no existing code changes.

## Reading findings back

13. `list_findings` reads this workspace's past findings, from the open session's task list and every saved session's, changing nothing. It is modelled on `list_tasks`. It reads the findings kept on each review task's `TaskState.findings`, which keep no body. Each entry therefore shows:
    - the session;
    - the review task, the finding's id and title;
    - its lens, kind and outcome;
    - the reviewed commit;
    - the prompt of the task filed for it, cut to 1000 characters.
14. The reviewed commit is the `commit` of the first task in the review task's `reviewed` that has one. A whole-codebase review names no task, so it shows `—`.
15. `list_findings(kind, since, page)`:
    - `kind` filters by kind; an unknown kind is refused with the list of kinds.
    - `since` is a commit, given in full or as a prefix, that some task in this workspace landed as. Only findings from review tasks that started after that task ended count, as do only planned commits landed after it. A commit no task landed as, or a prefix matching more than one, is refused.
    - Pages are 20 findings, newest first, with a footer like `list_tasks`'.
16. Every page opens with the counts in its window: planned commits (planner-origin tasks with a commit), then each of the nine kinds with its count and its count per planned commit, then the findings without a kind, counted apart.
17. When the saved sessions can't be read, it answers from the open session alone and says so in a line. This was chosen over refusing, which would leave the agent with nothing.

## The lessons agent

18. The new built-in role `lessons-writer`:
    - It works in a read-only snapshot with `shell`, so it can read `git log` to see when a lesson landed. This was chosen over `read`, which can't find that commit.
    - It runs in the `review` lane and is granted `get_task`, `complete_task`, `report_progress`, `give_up`, `list_findings` and `suggest_task`.
    - Its skills are `code-style`.
19. A new role field, `suggestions`, is `"queued"` (the default, as today) or `"draft"`. A role set to `"draft"` has every `suggest_task` suggestion added as a draft, in the review's batch, for the user to accept. `lessons-writer` sets `"draft"`. This was chosen over a rule naming one role in the code, which a project's own role couldn't use. A draft doesn't hold back `suggestions-pending`. While a draft is unaccepted it keeps its batch open; removing it closes the batch as a removed suggestion does today.
20. Its instructions:
    - Read the findings since its last run and the current lessons.
    - Suggest a lesson when one cause appears in three or more tasks, quoting the exact text to write and the findings behind it.
    - When a mistake continues after its lesson (three or more tasks in the 20 commits after the lesson landed), suggest a check that replaces the lesson, with `tests/test_parameter_limit.py` as the model.
    - Suggest removing a lesson whose kind has had no findings for 30 commits.
      Replaced by [plan 00116](00116-feature-keep-quiet-lessons.md): a lesson isn't removed for a quiet spell of findings.
    - Suggest a planner change instead when the prompts behind the findings left the case out.
    - Suggest nothing when nothing repeats.
    Lessons aren't shared between workspaces: each project learns from its own reviews.
21. The `lessons` trigger:
    - `on = "commits"`, `every = 10`, `when = { origin = ["manual", "planner"] }`;
    - `guards = ["suggestions-pending"]`;
    - `manual = true`, `label = "Lessons"`, `tab = "lessons"`;
    - its own template, `lessons.md`.
22. A new template variable for `commits` triggers, `{last_commit}`, is the full commit this trigger last ran at, empty on its first run. A `commits` trigger whose template names it is a review of its own, as a knowledge review is:
    - It keeps its own last commit by trigger name, beside the knowledge reviews' in the repository's `reviews` record.
    - Its `{since_commits}` lists the commits since its own last run, under `Commits since the last <trigger> run:`.
    - It samples nothing, and leaves the super review's commit, count and sample alone.
    - Fired by hand, it fires at once at the base's latest commit, as the knowledge review does.
    This was chosen over joining the super review, which would move the super review's record on.

## The right reminder at the right moment

23. Coders get a new tool, `check_my_work`. It returns two parts:
    - the project's `lessons` skill;
    - the docs concepts whose `covers` match a file the task's work changed but which the work left unchanged, found with `touched_concepts`.
    A project with no lessons skill, or no docs bundle, gets the other part alone. With neither, it says so.
24. `coder.md`'s self-check step, and `task_brief` for an agent granted `check_my_work`, say to call it before the final check run.

## Out of scope

- Loosening reviewers, their limits or the number of review rounds.
- Changing instructions or skills without the user's approval: the lessons-writer only drafts.
- Resuming the original coder to fix its findings.
- Lessons shared between projects, dashboards, saved eval cases, and showing a finding's kind in the web app.
- Sweeping old code for defaults on settings and ports.
- Replaying old tasks: phase 5 belongs to the improvement agent's compare batches.
- The later measurement, after about 40 planned commits.

## How it will be built

1. Write this record.
2. Add the `lessons` skill, `.orbit/skills/lessons/SKILL.md`, and map it in both `[[skills]]` entries.
3. Have the coder settle the questions before its tests, check its own diff before the final check run, and take every user of a changed rule as in scope, in `coder.md`, with a new concept, `docs/tasks/coder.md`.
4. Have the planner's prompts name users, owning layers, failure paths and wiring, in `planner.md`.
5. Say in Python's `models.md` that a parameter carrying a setting or a port Entry must supply has no default.
6. Write the machine-limits rule into the `orbit` skill and `docs/habitats/settings.md`.
7. Add `kind` to findings:
   - `FindingKind` and `FINDING_KINDS` in `orbit.protocol`;
   - `Finding.kind`, `FindingReport.kind` and `read_finding_report`;
   - `report_finding`'s `kind`;
   - `FindingState.kind`;
   - session format 47;
   - the lens reviewers' instructions.
8. Add the `list_findings` tool:
   - the tool name `LIST_FINDINGS`;
   - wording in `orbit.agent.domain.finding_list`;
   - `build_finding_list_tools` in `orbit.agent.application.finding_list`.
9. Add the role field `suggestions` (`"queued"` or `"draft"`).
10. Add the `lessons-writer` role (`LESSONS_WRITER` in `orbit.protocol`) and its `lessons-writer.md`.
11. Add the `lessons` trigger, its `lessons.md` template and the `{last_commit}` variable.
12. Add the `check_my_work` tool (`CHECK_MY_WORK`) for coders, and mark this record done.
