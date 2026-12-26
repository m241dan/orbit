---
type: concept
title: Finding proofs
description: What a stored proof of a review finding holds, how the store keeps proofs per workspace, how a proof follows its finding into the fix task and its fallbacks, and how the spec folder proofs go in is named.
covers:
  - src/orbit/agent/domain/proofs.py
  - src/orbit/agent/application/proof_runs.py
  - src/orbit/agent/application/carried_proofs.py
  - src/orbit/agent/external/sqlite_proofs.py
---

# Finding proofs

A proof shows a review [finding](findings.md) is real: a failing test, or a lint rule that flags
the code the finding names. Orbit saves one when it confirms a prover's proof (see
[Provers](provers.md#attaching-a-proof)), and the task filed to fix its finding carries it (below,
[Carried by the fix task](#carried-by-the-fix-task)); nothing runs carried proofs yet, nor guards
the spec folder, which later steps of the plan
[Proven findings](../plans/00106-feature-proven-findings.md) add.

## What a proof holds

A `Proof` (`orbit.agent.domain.proofs`) names the session, the review (its batch id), the finding
(its id, such as `F2`) and the reviewed commit it was made at, and holds:

- `kind`: `test` or `rule`.
- `files`: the proof's files, each path from the repository root to its text.
- `command`: the command that runs it, as an argument list.
- `place`: for a rule, the path it must flag; none for a test.
- `note`: the prover's note.
- `output`: the end of the failing output.
- `at`: when it was confirmed, by the workflow's clock; the store keeps it as given, in UTC.
- `state`: `confirmed` when saved, then `landed` once its fix lands, or `retired`.
- `task`: the id of the task filed to fix its finding; none until the merge pass files one.

## Where proofs are kept

Proofs live in the `finding_proofs` table of the [SQLite store](../storage/sqlite-store.md), not
in the session record, since they outlive the review that made them. Each row belongs to one
workspace, which numbers its proofs from 1, after the highest it holds, apart from every other
workspace's. The session store's `save_proof`, `load_proof`, `list_proofs` (a session's proofs,
oldest first), `set_proof_state`, `set_proof_task` and `list_task_proofs` (a session's proofs
whose task is one of those given and whose state is `confirmed` or `landed`, oldest first) read
and write only their own workspace's rows: another workspace's proof isn't loaded, listed or
changed, and `set_proof_task` of one returns false. A row whose JSON or values aren't a valid
proof fails to read, naming the proof. [Purging](../serving/purging.md) or
[forgetting](../storage/forgetting.md) a workspace deletes its proofs with its other records.

## Carried by the fix task

When a [merge pass](merge-pass.md#deciding-every-finding) files a task naming findings, each named
finding that is `proven` has its stored proof, the session's `confirmed` proof of that review and
finding (`find_filed_proofs`), given the new task's id with `set_proof_task`
(`ProofRuns.give_task`). An unproven finding's task gets nothing, and nothing is written while the
session is halted. A store failure, reading or writing, halts the session as a failed proof save
does (`FailedWrite.PROOFS`, see [Storage failures](../storage/storage-failures.md)); the task stays
filed.

A task carries its own proofs and those of every task it fixes, up its `fixes` chain
(`find_carrying_tasks`, which stops at a task it has seen or can't find), so a fallback fix task
carries the same proofs as the task it took over. `collect_carried_proofs` reads them with
`list_task_proofs`; when they can't be read the task carries none, and the
`orbit.proofs.unread` event goes on the span current (see [Spans](../telemetry/spans.md)).

`get_task` of a task that carries proofs adds, after the task's prompt:

```text
This task carries proofs that must pass before it lands; Orbit runs them and they're read-only:
- F1 (test): spec/bug-regression/test_parse.py, run with uv run pytest spec/bug-regression/test_parse.py
- F2 (rule): spec/lint/no_eval.yml, spec/lint/flag.py, spec/lint/accept.py, run with semgrep --config spec/lint/no_eval.yml, flagging src/app.py
```

one line per proof, naming its finding, kind, files and command, and for a rule its place
(`word_carried_proofs`); its note and output never appear. A task carrying none gets the brief it
always did.

## The spec folder

A project's spec folder, at its top level, for its proofs, is named by `find_spec_folder`:
`spec`, unless the project tracks files under `spec/` without Orbit's marker `spec/orbit.toml`,
when it's `orbit-spec`; a configured folder name wins over both. Within it, `find_kind_folder` puts tests in `bug-regression/` and rules in `lint/`.
