---
type: plan
title: Proven findings requirements
status: in-progress
date: 2026-12-26
---

# Proven findings requirements

The requirements and plan for the design "Proven findings" (`.orbit/uploads/2026-12-26-proven-findings.md`, checked against `302cb85b`), built in three phases with no stop between them: phase 1 is the design's steps 1 to 6, phase 2 its steps 7 to 12, phase 3 its step 13. This record stands without the upload. `PROTOCOL_VERSION` stays at 7: every message change is an optional field, a new name in an open list, or a new message older apps ignore. The session format goes up from 48.

## Goal

A review finding becomes a fix task only after an independent prover agent has reproduced it with a lint rule or a failing test that Orbit itself has run. The fix must pass that proof without being able to change it, and the proof is committed with the fix, in a spec folder that coders can read and run but not change. Fewer false findings hold merges, every bug fix is checked against a rule or test its coder didn't write, and test-first stays: when the proof is a test, the coder still writes and commits its own test.

## Definition of done

- Every finding of a provable lens reaches the merge pass marked `proven`, `unproven` or `not_applicable`, and only a `proven` one can be filed as blocking.
- Orbit, not the prover, runs each proof before it counts, and refuses one that passes, or fails for the wrong reason, at the reviewed commit.
- A fix lands only if its proofs pass, and the proofs land in the same commit, in the project's spec folder.
- No agent that lands work can change the spec folder, whether through its files or through git. A test against a real Podman shows the first, and a test of verification and landing shows the second.
- A coder that disagrees with a proof can appeal, and each answer (`keep`, `change`, `remove` and a repair) has a test.
- The lens that raised a finding gives the fix a verdict, and an unresolved one reopens it.
- A project with no proofs works exactly as it does today, and `docs/habitats/separation.md` says who the spec folder and hidden variants are kept from.
- The goal is done when every task below has landed with its tests. The checks under "Left to check in a live session" are the owner's, once Orbit is updated.

## Proving

1. A built-in `prover` role reproduces one finding with a lint rule or a failing test, in a writable copy at the reviewed commit: lane `review`, workspace `copy`, workspace level `shell`, `verify = false`, `merge = false`, `timeout_minutes = 30`, web allowed; over lenses proving their own findings (the claimant confirms its own claim) and over the merge pass doing it (one agent with too many jobs).
2. Provers run after every lens of a review has ended and before the merge pass, one task per finding, side by side in the review lane's slots; over proving after triage (the merge pass would rank without evidence).
3. Orbit confirms the proof, not the prover: it runs the proof's command at the reviewed commit, in a fresh checkout holding only the proof's files over that commit, after the project's setup, holding a check slot as every check run does; over trusting the agent's report, and over accepting import or collection errors.
4. Provable lenses carry the role field `provable = true`: bugs-, logic-, security- and tests-reviewer (default `false`). Fit, performance, style, drift, scaling and knowledge findings reach the merge pass `not_applicable`; over proving every lens (performance and taste can't fail a test; a benchmark with a threshold may later prove performance).
5. Findings of the kinds `misplaced_rule`, `duplicate_rule`, `stale_docs` and `weak_test` skip the prover as `not_applicable`, unless reported as blocking, which always go to a prover; over proving them (the code still behaves correctly, so no test can fail on it).
6. Only commit and batch reviews are proved; super, knowledge, own and set reviews are not (a failed set's review already has a failing check); over proving every review.
7. `proofs_per_review` (default 10; 0, none) caps the provers per review, blocking findings first, then in report order; the provable findings past it reach the merge pass `unproven`; over no cap (four lenses of ten findings is forty provers at worst).
8. When no prover is queued for a review, because no finding is provable, the prover role or the `prove` trigger is disabled, or the project configures no task checks (the `checks-configured` guard on the `prove` trigger), every finding keeps no proof state and the review runs exactly as today; over marking them unproven (a project with no proofs works as it does today).
9. A lint rule comes before a test: the prover first asks whether a linter the project already has can catch the bug, and writes a rule if so; a bug in behaviour gets a test (settled by the owner on 2026-12-25). Only linters the project already has: a new one is an ordinary task, suggested in the prover's note. The rule's settings live in the spec folder's `lint` subfolder and its command ignores suppression comments: Orbit refuses a Ruff command without `--ignore-noqa` and an ESLint command without `--no-inline-config`; a linter that can't ignore them gets a test instead.
10. Provers and lenses work alone and don't talk to each other; over a discussion step before filing (debate can lower accuracy).
11. A prover may run on a different model from the lens through its role's `model`; by default it's the same.

## What attach_proof checks

12. `attach_proof(finding, kind, files, command, place, note)`: `kind` is `test` or `rule`; `files` are relative paths, each new at the reviewed commit and in the spec folder's `bug-regression/` for a test or `lint/` for a rule, read from the prover's copy, at most 20 files and 256 KB in all; `command` is a non-empty list of arguments run from the checkout's root; `place`, for a rule only, is the path the rule must flag; `note` is optional, for the merge pass. Only the prover booked for that finding may attach, while its proof is pending.
13. A test's command runs three times; every run must fail on an assertion. A run that passes is refused (it doesn't show the bug), and so is a run that couldn't start, was killed, exited with a status other than its runner's tests-failed status (1 for pytest, vitest, jest, npm and go test; 101 for cargo test; any non-zero status for another program), or whose output says no test body ran (a collection, import or syntax error, or no tests found). Flaky proofs fail one of the three runs and are refused.
14. A rule's files include exactly one example it must flag, named `flag.<ext>`, and one it must accept, `accept.<ext>`. Its command run over the project must fail with output naming `place`; with the flag example's path appended it must fail, and with the accept example's path appended it must pass. Each runs once.
15. Accepted, the proof is stored, the finding is `proven` with a note naming the proof's kind and command, the end of its failing output and the prover's note, the prover's task ends completed and its copy is dropped. Refused, the prover is told why and may attach again until its time limit.
16. `cannot_prove(finding, reason)` ends the prover's task and makes the finding `unproven` with the reason. A prover that ends any other way (gives up, times out, crashes, is stopped or removed, or exits without either call) leaves its finding `unproven`, saying how it ended; one stopped by a usage limit or an outage runs again first, and its finding waits.

## Triage

17. The merge pass stays, after the provers, and groups and ranks with each finding's proof state and note in its prompt; one fix task can carry several proofs.
18. `suggest_task` refuses `blocking` unless a named blocking finding is `proven`, or has no proof state because proving didn't run for its review; an unproven one can be filed as normal or dismissed; over dismissing every unproven finding (races and environment bugs resist reproduction).

## Data

19. Each finding gains a proof state (`not_applicable`, `pending`, `proven`, `unproven`), a proof note and the id of its prover's task, saved with the session (format 49). The protocol's `FindingState` gains an optional `proof`, a `str` alias with its known values as constants, left out when none, so apps at protocol 7 ignore it.
20. Proofs whose fix hasn't landed live in a `finding_proofs` table of the SQLite store, each row belonging to one workspace and session (finding, review batch, commit, kind, files, command, place, note, state, output); rows are read and run only for their own workspace, and purging the workspace deletes them; over keeping them in the session record (they outlive the review that made them). Hidden variants join the table in phase 2.
21. Prover tasks set `reviewed` as the merge pass does, so the web app's Reviews tab and Trace pick them up; the web app shows each finding's proof state in the lens strip and the Reviews tab, and Flow gains a Prove station between the lenses and the merge pass.

## Fixing (phase 2)

22. Each project keeps its proofs in a spec folder at its top level, `spec`, or `orbit-spec` when the project already has a `spec` folder without Orbit's marker `spec/orbit.toml`; `folder` under `[spec]` in `.orbit/config.toml`, one folder name with no slash, changes it. `bug-regression/` holds one test per bug that needed one, `lint/` the rules with their examples. Until its fix lands, a proof waits in the store; no other project's agents or checks get it (settled by the owner on 2026-12-25), over file permissions inside the checkout and over keeping proofs only in the store.
23. A fix task carries the proofs of the findings it covers; `get_task` names each proof's path and command. Orbit runs the proofs as the fix task starts: if all pass, the findings close as `fixed`, naming the commits landed since, and no coder runs.
24. Orbit's own copy of the folder (the base's, plus the proofs the task carries and any changes agreed on appeal) is mounted read-only over the folder in every container with a writable checkout, except the prover's and the experimenter's throwaway copies, and in the containers that run the checks. A checkout with no folder yet gets an empty one, ignored by git, for the mount to sit on.
25. Verification of a task that carries proofs: (1) every file of the spec folder in the agent's work matches the base or Orbit's copy, and the `[spec]` setting is unchanged, or the claim fails with a message naming the file and `appeal_spec`; (2) Orbit's copy is mounted; (3) each proof, and its hidden variant, passes; (4) the coder's new test files alone, overlaid on the pre-fix commit, fail there; (5) "Spec lint", "Spec tests", then the task checks run, all fresh for a task that carries proofs or won an appeal (its check reuse is stopped with a `ReuseStop` of the new reason `proofs`); (6) the work is committed with the proofs and agreed test changes written into the folder by Orbit, and lands. A failure at steps 1 to 5 goes back to the same agent, as a failed check does. For a rule, step 3 runs the rule over the whole project, and step 4 is skipped if the coder added no test.
26. The landing refuses any other change to the spec folder or the `[spec]` setting, beside `refuse_habitat_change`, for every role that lands work; `LandingChange` carries the content of each changed spec file. Your own commits change the folder as any other file.
27. `test_paths`, globs of the project's test files under `[verification]` in `.orbit/config.toml` (default none), drives step 4; with none, the fail-before check is skipped and its result says so. Orbit's own `.orbit/config.toml` sets neither `test_paths` nor `[spec]` in this plan: the Orbit running this build refuses keys it doesn't know, so the owner adds them after updating Orbit.
28. `appeal_spec(test, kind, reason)`, offered when the task carries proofs or the project has a spec folder: kind `behaviour` (the task means to change what the test expects, or the test contradicts the task, the plan or the docs) goes to the planner; `repair` (the test means the right thing but can't run or fails a check, or a rule flags correct code) goes to the prover. The coder's run pauses as for `needs_habitat`, its changes kept, and a new agent carries on with the answer in its brief. The planner answers with `answer_appeal(appeal, verdict, note)`: `keep` (the code must meet the test), `change` (queues a prover task with the note), `remove` (retires the test, closing its finding as dismissed if the fix hasn't landed; a task left with nothing to do ends there). The prover edits only the appealed test, in a writable copy holding the coder's work so far, and passes a repair that would change the test's meaning to the planner. Orbit confirms the new version: a proof not yet landed still fails on an assertion three times at the reviewed commit; a test already in the folder passes on the coder's work, or fails there on an assertion, never failing to start; a rule still gets its two examples right. The edited test lands in the coder's commit, with a notice naming the test, who agreed and why. A task may appeal each test once per kind; appeals and answers are counted by lens and verdict. Over forcing the coder to satisfy a wrong test, and over the merge pass deciding, which knows the review but not the plan.
29. A prover may attach a hidden variant of the same case, a boundary or a paraphrase, which Orbit also runs. It stays in the store, is mounted only into the container that runs it, which has no network and no test Podman, and never goes in git, a prompt, a report, a finding or `list_findings`. A case that needs a network can't have one.
30. A proof lands in the spec folder in the same commit as its fix, so main never holds a failing spec test. The first proof to land creates the folder and `spec/orbit.toml`, which marks the folder as Orbit's and holds one command per subfolder, given by the first agent to add to it and checked by Orbit, and sends one notice with the commands to add to CI; Orbit edits no project's CI files.
31. Orbit runs the folder's commands itself as two checks, "Spec lint" then "Spec tests", before the task checks of every task that changes files, and a coder can run them with `run_check`; coverage doesn't count them; neither sets `narrows`, and proof runs pass no `changed_since`.
32. A fix that changes shared fixtures or test configuration is flagged to the tests lens in its batch review.
33. Telemetry counts proven, unproven and appealed findings per lens, rules and tests apart, appeals by verdict, and prover duration and cost.
34. In Orbit's own repository, `tests/test_config_file.py` accepts `spec/**`, `.github/workflows/ci.yml` runs the spec commands, and `tools/affected_tests.py` picks nothing for a change under `spec/`; each works with and without a `spec/` folder, and no `spec/` folder is committed by hand: Orbit creates it with the first proof that lands.

## Afterwards (phase 3)

35. Once a fix lands, Orbit runs its proofs first; if one still fails, the finding reopens for the batch's merge pass and no reviewer runs.
36. If they pass, the lens that raised the finding checks the fix in the batch's narrow review: a fresh agent whose prompt carries its own findings in full, the proof and its result, and any appeal and its answer. It gives each finding a verdict with `verify_finding(id, resolved | unresolved, note)`; an unresolved one reopens the finding for the batch's merge pass, and a resolved one is recorded `verified`, a lifecycle outcome kept apart from the proof state. Unprovable lenses give the same verdict without a proof. Over today's narrow review, which never tells the lens what it raised, and over resuming the original reviewer's conversation.
37. A blocking hold lifts only when the proof passes and the lens that raised the finding marks it resolved.
38. A fix at the last round (`review_rounds`) still gets its lens's verdict, by a verdict-only check that can reopen findings but not report new ones.

## Docs

39. Each concept is updated in the task whose behaviour makes it untrue; `docs/habitats/separation.md` gains rows for the spec folder and for hidden variants in phase 2.

## Decided for you

40. The prover's task ends when Orbit accepts an `attach_proof` or the prover calls `cannot_prove`, a task end of its own (`"proof"`) modelled on the habitat builder's `propose_habitat`; it has no attempt limit beyond its time limit.
41. Proving is a review stage, `proving`, between `reviewing` and `merging` of a `ReviewGroup`, whose prover tasks are its `provers`. As a review's lenses end, the review lane raises `findings_reported` (field `review`), and the `prove` trigger queues one prover task per chosen finding; `reviews_finished` follows once every prover has ended.
42. The rules of confirmation (exit statuses, markers that nothing ran, the rule's examples) are Domain functions of the runs' outcomes; running them is Application, modelled on the named sets' runs.
43. A finding's proof state is `None` when proving didn't run for it, which keeps today's behaviour, including blocking.

## How it will be built

Phase 1:

1. Write this record.
2. Add the provable role field and the finding's proof state: `Role.provable`; `ProofState`, `Finding.proof`, `Finding.proof_note`, `Finding.prover`; the `proving` stage and `ReviewGroup.provers`; `FindingState.proof` with `NOT_APPLICABLE_PROOF`, `PENDING_PROOF`, `PROVEN_PROOF`, `UNPROVEN_PROOF`; session format 49.
3. Open a review task's copy workspace at the commit it reviews: `enter_review_place`.
4. Keep proofs in the store: `orbit.agent.domain.proofs` (`Proof`, `StoredProof`, `ProofKind`, `ProofRecordState`, `find_spec_folder`, `build_kind_folder`), the `finding_proofs` table, `SessionStore.save_proof`, `load_proof`, `list_proofs` and `set_proof_state`.
5. Add the prover role and `cannot_prove`: `PROVER`, `prover.md`, `CANNOT_PROVE`, `read_cannot_prove` in `orbit.agent.domain.proving`, the `"proof"` task end, `AgentDesk.cannot_prove`.
6. Prove findings before the merge pass: `findings_reported`, the `checks-configured` guard, `[triggers.prove]` with `prove-finding.md`, `proofs_per_review`, `choose_findings_to_prove`, `TriggerEngine.fan_out`, `ReviewLane.cannot_prove`.
7. Confirm proofs with `attach_proof`: `ATTACH_PROOF`, `read_proof_attachment`, `check_proof_files`, `check_test_runs`, `check_rule_runs`, `ProofRuns`, `ReviewLane.attach_proof`, the `prove-finding` skill.
8. Show proof states to the merge pass and refuse blocking without a proven finding.
9. Show proof states in the web app.

Phase 2, planned once phase 1 has landed: carry proofs in fix tasks and mount Orbit's copy of the spec folder read-only, refusing other changes at the claim and the landing (design step 7); run each proof as its fix task starts (8); appeals (9); the fail-before check and `test_paths` (10); hidden variants (11); committing proofs to the spec folder, "Spec lint" and "Spec tests", the CI notice, telemetry and Orbit's own CI and tools (12). Phase 3: the raising lens's verdict with `verify_finding`, the proofs run before it (13). The last task sets this record's status to done.

## Out of scope

- Hidden scenarios, which have their own design and never go in the spec folder.
- The terminal app, `orbit-tui`, which follows in its own repository.
- Proofs for the super review, the knowledge review, a failed check set's review and the performance lens.
- Editing a project's CI files, but Orbit's own in phase 2.
- Adding a linter to a project that has none.

## Left to check in a live session

- A real finding goes the whole way: a lens reports a bug, the prover proves it, a coder fixes it, and the proof lands in `spec/` with the fix.
- How many findings get proved, by lens and by kind, and what a prover costs; a kind that nearly always ends `unproven` joins the kinds that skip the prover.
- The read-only folder on both runtimes: a coder on Claude and one on Kiro can read and run a spec test, and an edit is refused.
