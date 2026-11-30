---
type: plan
title: Batches requirements
status: in-progress
date: 2026-11-29
---

# Batches requirements

The requirements agreed for batches, and the verification and resource changes that let many
repositories share one server; the tasks below build them.

## Goal

Write one generic, staged goal once and run it across many git repositories. Each repository gets
its own session whose planner, at the `auto` depth, turns each stage into small tasks specific to
that repository, which independent agents do and orbit verifies and reviews as it does any task.
Verification runs only the checks a change needs, and heavy work stays within the machine's
memory, so many repositories can share one `orbit serve`.

## Shape and interface

1. One plan holds batches, handoffs, the TUI and the verification and resource work (over
   phases: chosen as one plan).
2. The backend owns a batch: `orbit serve` keeps its record in the store, and the CLI and the
   TUI are frontends to it (over a CLI driver: it stalls when the driver exits and the TUI can't
   see batches).
3. A batch is a TOML file you write: `name`, `repos` (a list file), `parallel`, optional `hub`,
   and ordered `[[stages]]`, each with `title`, `goal`, `done` and optional `handoff`; the TUI can
   start one from a file (over designing it with a planner: later).
4. The CLI: `orbit batch init <file>`, `check <file>`, `start <file> [--follow]`,
   `status [name] [--follow]`, `stop <name> [--now]`, `resume <name>`, `delete <name>`, with the
   same actions in the TUI's batch view (over the TUI alone: scripting fits the CLI).
5. `start` returns once the server accepts the batch; `--follow` stays, printing a line per change
   until the batch finishes (over always following: it ties up a terminal).
6. Batches need a running `orbit serve`; without one: `orbit batch needs a running orbit serve;
   start one with orbit serve.` A local `orbit chat` refuses batches (over an in-process server:
   the batch dies with the command).

## Running a batch

7. Each repository gets its own session named `batch: <name>`, with the planner at `auto`; each
   stage goes to that planner as a new goal, `<goal>` then `Definition of done: <done>`, once the
   one before ends `done` (over fixed task templates: they can't become repository-specific
   tasks).
8. Every stage needs `done`; a file with a stage missing it is refused, naming the stage (over
   the goal text alone: an unattended planner would ask a question nobody answers).
9. At most `parallel` repositories (default 4) are in flight; the rest wait in line; coders still
   share `max_coders` (over all at once: 100 planners planning together).
10. A repository's workspace is added, and cloned for a URL, when its turn comes, and stays served
    after (over adding all at the start: 100 startup checks at once).
11. A repository busy in another session shows `waiting` until that session is idle, then its
    batch session opens there (over refusing or skipping it: rerunning by hand).
12. A stage whose `auto` run stops without its goal done leaves the repository `stuck`; its place
    goes to the next repository; you steer it in its session, and when that stage later ends
    `done` the batch picks it up again (over retrying or skipping: wasted usage, or later stages
    built on unfinished work).
13. `stop` starts nothing new and disarms the wake-ups, letting running phases finish;
    `stop --now` also cancels running work; `resume` re-arms them and fills up to `parallel`
    again.
14. `start` on a running batch's name updates it: new repositories join the line, removed ones are
    dropped only if not started, changed stage text applies to stages not yet started, and stages
    may only be appended once any repository has passed one (over freezing it: no fixing a stage
    midway).
15. A repository is `done` after its last stage; the batch is finished once every repository is
    `done`, `stuck` or `failed`; every TUI shows a toast and rings the bell, and the sessions are
    kept (over deleting them: the history is lost).
16. Handoffs are optional: with a `hub`, a stage with `handoff` adds that text, filled with
    `{repo}`, `{path}` and `{summary}`, as a task in the hub's batch session when the stage ends
    `done` for a repository; hub tasks run one at a time and are verified (over a `hand_off` tool
    or shared writes: forgotten, or racing).

## The TUI

17. The workspace picker shows one row per batch (`Batch bug-sweep · 37/100 done · 4 running ·
    2 stuck`) and hides its repositories from the plain list; `enter` opens the batch view, one row
    per repository with its stage, state and phase; `enter` there opens that repository's batch
    session; deleting the batch brings the repositories back (over listing them too, or a separate
    picker: the list floods, or one more key).

## Verification and resources

18. "Changed nothing" compares content through git, not modification times (over timestamps: a
    file rewritten unchanged set off verification).
19. `[[verification.steps]]` takes optional `paths` globs: a step runs only when the task changed a
    file they match; a step without `paths` always runs; the planner is told of `paths` when it
    sets up checks (over every step every time: a docs-only change ran the test suite).
20. `max_checks` in `[server]` (default 2, 0 for no cap) caps verification runs, startup checks,
    check-set runs and agents' `run_check` across the server; they wait in line, shown on the task
    (over `max_coders` alone: checks weren't capped).
21. `min_free_memory_gb` in `[server]` (unset: no gate): no coder or check starts while free memory
    is below it, and the wait is shown (over the cap alone: memory per check varies).
22. On Linux every process orbit starts gets `oom_score_adj = 1000`, so the OOM killer takes a
    build before `orbit serve` (over a systemd-run cgroup: a systemd dependency).
23. A check ended by SIGKILL is the machine's failure, not the code's: it isn't sent to the agent,
    it waits until no other check runs and retries, up to 2 retries, then the task fails with
    `<step> was killed, likely out of memory` (over an ordinary failure: the agent "fixes" sound
    code).

## Edge cases

| # | Given … | → outcome |
|---|---|---|
| 1 | blank lines and `#` comments in the repository list | ignored |
| 2 | the same repository twice (same path, or same root commits and origin) | the second is ignored; `check` warns |
| 3 | a path that doesn't exist or isn't a git repository | that repository is `failed` with the reason; the others run; `check` reports it |
| 4 | an empty list, no stages, or a `handoff` without `hub` | the batch is refused, saying which |
| 5 | the hub is in the repository list, or isn't a git repository | the batch is refused |
| 6 | a repository already in another unfinished batch | `failed: in batch <name>`; the others run |
| 7 | a clone fails | `failed` with git's message; `resume` retries failed repositories |
| 8 | another orbit owns a repository | `waiting: another orbit owns it`, until it can take over as today |
| 9 | you message a running repository's planner | it steers, as in `auto`; the stage still moves on when its goal is done |
| 10 | you change a batch session's depth away from `auto` | `stuck: depth changed`; setting `auto` again and messaging carries on |
| 11 | you remove a batch repository's workspace, or switch it to another session | `stuck` with that reason; `resume` re-adds it or reopens the batch session once idle |
| 12 | a usage limit or an API outage | nothing special: each session pauses and carries on as `auto` does |
| 13 | `orbit serve` restarts mid-batch | an unstopped batch carries on: repositories mid-stage have their runs started and wake-ups re-armed |
| 14 | a hub handoff task fails | it shows failed in the hub; the repository goes on; `status` counts failed handoffs |
| 15 | the hub's open session is busy with other work | handoffs wait until it's idle |
| 16 | `delete` on a running batch | refused: `Stop the batch first.`; deleting keeps the sessions and stops serving the repositories the batch added, except busy or viewed ones |
| 17 | a stage's text changes while a repository is in it | that repository finishes the old text; the next stage uses the new |
| 18 | a file rewritten with the same content | not a change |
| 19 | only a file's mode changed, a new untracked file, or a deleted file | a change |
| 20 | a task changed only files no step's `paths` match | verification skipped: `⏩ no step checks the files changed` |
| 21 | a fix task | runs the step it fixes plus every step whose `paths` match |
| 22 | an agent's `run_check` | counts toward `max_checks` and waits its turn |
| 23 | `ctrl+s` while waiting for a check slot or memory | it leaves the line, as a run waiting for a coder does |
| 24 | free memory stays below the gate | it waits with no timeout, showing `⏳ waiting for memory: 1.2 GB free, needs 2 GB` |
| 25 | a step SIGKILLed for another reason, such as by you | treated as in 23; orbit can't tell the difference |

## Decided for the user

24. The batch file and the protocol share one model, `BatchSpec` in `orbit.protocol.batches`; the
    CLI reads the batch file and the repository list and sends their contents, so the list's paths
    are on the server's host (over sending file paths: a remote server can't read them).
25. Batches are stored in one new table, `batches`, a JSON record per batch, by store migration 20
    (over a file under `.orbit/`: a second source of truth).
26. Wire: control-plane commands `StartBatch`, `StopBatch`, `ResumeBatch`, `DeleteBatch`; a
    control-plane event `BatchesChanged`; `Catalog.batches`; a `BatchFinished` event; the schema
    regenerated with examples (over the Catalog alone: `status --follow` needs live changes).
27. The batch runner drives each repository's host through `ControlPlane.connect()`, sending only
    what a frontend would, and hears `AutoEnded` through an observer at `ControlPlane._deliver`,
    as `ControlStream` does (over the hosts' private handlers: it would bypass their refusals and
    modes).
28. "Changed nothing" compares the working tree's tree id written through a temporary index
    (`git add -A`, `git write-tree`); the files changed for `paths` come from `git diff-tree`
    between the two (over hashing every file: the index's stat cache keeps it fast).
29. The memory gate reads `MemAvailable` from `/proc/meminfo`; elsewhere there's no gate (over
    psutil: a dependency for one number).
30. The new docs area is `docs/batches/`; the verification and serving concepts are updated by the
    tasks that change them.

## How it will be built

1. Write this record.
2. Batch files, `orbit batch init` and `orbit batch check`: `orbit.protocol.batches` (`BatchSpec`,
   `StageSpec`), `orbit.agent.domain.batch_file` (`parse_batch_file`, `check_batch`,
   `BatchProblem`), the `orbit batch` group in `orbit/cli/batch.py`.
3. Record batches on the server, with `orbit batch start` and `status`: `StartBatch`,
   `BatchesChanged`, `Catalog.batches`, `RepoState`, `BatchState`, `RepoProgress`, `BatchSummary`
   in `orbit.protocol.batches`, migration 20 with `orbit.agent.external.sqlite_batches`,
   `orbit.headless.batch_status` for status lines; repositories show `queued`.
4. Run stages in each repository's auto session: `orbit.agent.domain.batches` (the rules) and
   `orbit.agent.application.batches.BatchRunner`, the line, adding and cloning, `waiting`, the
   `batch: <name>` session, `stuck`, `done`, `failed`, and `status --follow`.
5. Stop, resume and delete, and carry on after a restart: `StopBatch` (`mode` `finish` or `now`),
   `ResumeBatch`, `DeleteBatch`, and the stuck reasons of edge cases 10 and 11.
6. Update a running batch started again (requirement 14).
7. Hand stage results to a hub (requirement 16).
8. Tell every TUI a batch finished: `BatchFinished`, a toast and the bell.
9. Batches in the workspace picker and the batch view: `BatchScreen`.
10. Start, stop and resume batches from the batch view.
11. Tell changes by content: `workspace_tree` replaces `workspace_state`.
12. Run only the steps whose `paths` a task changed: `VerificationStep.paths`,
    `pick_steps_for_changes`.
13. Cap checks with `max_checks`: `CheckSlots`, `ServerSettings.max_checks`,
    `Activity(kind="waiting_for_checks")`.
14. Hold coders and checks while memory is low: `ServerSettings.min_free_memory_gb`, `MemoryGate`,
    `read_available_memory`, `Activity(kind="waiting_for_memory")`.
15. Make orbit's processes the OOM killer's first choice: `mark_first_to_kill`.
16. Retry checks the system killed, and mark this record done: `StepOutcome`.

## Out of scope

- Batches over plain directories that aren't git repositories.
- Designing a batch's stages with a planner.
