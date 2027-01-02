---
type: concept
title: A run's mounts
description: What each role workspace kind becomes, the mounts choose_mounts picks and their modes, the checkouts made from the mirror at their own paths, the mirror bound read-only, the workdir and binds place_mounts derives, the planner's uploads, a paired task's contract written once and bound read-only, Orbit's copy of the spec folder bound read-only over it, throwaway checkouts dropped after each run, and the binds of an agent's command's Forge pod.
covers:
  - src/orbit/agent/domain/mounts.py
  - src/orbit/agent/application/run_mounts.py
  - src/orbit/agent/application/role_workspace.py
  - src/orbit/agent/external/contract_files.py
  - src/orbit/agent/external/spec_copy_files.py
  - src/orbit/agent/application/pod_commands.py
---

# A run's mounts

As habitats are always on (see [Habitat settings](settings.md)), a run's
[role workspace](../configuration/role-workspaces.md) is never a directory of the main repository: it's a set of mounts for the container the run
works in, made from the workspace's [mirror](mirrors.md) (see
[How a turn runs in a container](runs.md)).

## Choosing the mounts

`choose_mounts` (in `orbit.agent.domain.mounts`) maps the role's workspace kind, a commit (the base
commit, or for a booked review the commit it reviews) and the workspace's id to logical mounts:

| Kind | Mount | Mode |
|---|---|---|
| `worktree` | the coder's checkout, kept between tasks | writable |
| `snapshot` | a checkout at the commit under review, the base commit | read-only |
| `copy` | a checkout at the base commit, or a booked review's commit, thrown away after the run | writable |
| `checkout` | a checkout at the base commit | read-only |
| `none` | no checkout: the run works in an empty workroom among the checkouts, bound at `/work` | writable |

A booked review's kind is `choose_review_checkout`'s: `copy` for a role whose workspace is `copy`,
and `snapshot`, read-only, for every other.

The planner's conversation also mounts the repository's uploads folder, `.orbit/uploads/`,
read-only at `/work/.orbit-uploads`, whatever its kind; no other conversational role's does. A
coder's run on a side of a working [paired task](pairs.md), or a fix of one, also mounts its
pair's contract (`ContractMount`), read-only at `/work/.orbit-contract` (`CONTRACT_TARGET`). A run
with a writable checkout (`worktree` or `copy`, `is_spec_mounted`), but for the `prover`'s and
the `experimenter`'s, whose throwaway copies stay writable, also mounts Orbit's copy of the
project's [spec folder](../reviews/proofs.md#the-spec-folder) (`SpecMount`), read-only over
`<checkout>/<folder>`, when the commit its checkout starts on has the folder or its task
carries proofs: that commit's files under the folder as git tracks them, read with
`read_tracked_under` as bytes with their kind (`TrackedFile`: a file, an executable or a
symlink; a submodule under the folder is left out), with each carried proof's files over those
of the same paths, and Orbit's marker `orbit.toml` with a table added for each subfolder a
carried proof brings that that commit's marker lacks, holding the folder command a carried proof or
one of the session's confirmed or landed proofs gives for it, as the landing writes it
(`build_spec_copy`, `find_tracked_marker`, `find_base_files`, in
`orbit.agent.domain.spec_folder`; the commands the session's proofs offer read through the desk's
`session_commands`,
the carried ones' commands alone when that read fails), and last the changes the task's own
appeals agreed. The commit is the one the run's own work starts on: for the coder's checkout,
the one Orbit vouches for once `CoderTree.prepare` has caught it up, the tip of the [work
waiting to merge](../verification/merge-holds.md#work-waits-while-merges-are-held) beneath the
task: the last of the earliest run of commits since the base as long as the waiting pieces
counted whose subjects are the pieces' own, in order, or else the base's tip
(`find_vouched_start`, in `run_mounts`, and `find_held_tip`, in
`orbit.agent.domain.merge_holds`, given the work lane's `held_pieces`, each piece's commit count
and subjects, through the desk), never its raw `HEAD`,
so a commit an agent made itself in a run that didn't land, which `prepare` keeps, is left out
of the copy even when it reuses a waiting commit's subject; work whose commits a rebase
reordered gets the base's tip; and for a checkout of its own, the commit it's made at.
`RunMounts.materialize` asks for the copy once the checkouts are made, handing the
`ReadSpecMounts` it's given that commit, and returns it as the place's `start`, which the work
lane records as the task's work start (`find_work_start`), so the copy, the spec steps' marker,
an appeal's copy and the fails-before check all start from the one commit; `place_for` and
`enter_review_place` read the copy there (`choose_spec_mounts`). So a repair
an appeal agreed, which the waiting work's commit holds, reaches every task stacked on that
work, while it waits and once it lands, and leaves with the work when it's set aside; a task on
a base with no work waiting gets the base's copy. The folder is found from a listing of the candidate folders
alone, `spec` and `orbit-spec`, or the configured one (`list_spec_candidates`,
`list_tracked_under`), never of the whole tree. The place reads them only for such a run, as `place_for` and `enter_review_place` are told the
run's task (`RunTask`: its role, its pair's contract, the proofs it carries and its shape, a
conversation or a task run); a
conversational role's place, opened once for its conversation (its own checkout, named by the
place's `checkout`, follows the coder's committed work when it's a read-only `checkout`,
moved before each later turn, its other mounts left as they were, and a `copy` is kept as it is;
a task run's `checkout` starts at the base; see [A conversation's directory](../configuration/role-workspaces.md#a-conversations-directory)),
is told `RunTask(<its name>)`, so
the planner, or a role of your own, on a `worktree` or `copy` workspace gets that copy too,
unless it's named `prover` or `experimenter`. A project with
no spec folder, and a task with no proofs, mount nothing more; a read-only checkout never mounts
the copy. Each turn's
container, once its runtime is known, also binds that runtime's login for the agent's identity,
the paths `choose_state_binds` gives, and its conversation folder, the paths
`choose_conversation_binds` gives: a conversational role's own for the workspace, role and
runtime, and any other run's own until the run ends (see
[An identity's runtime state](identity.md)).

## Making them

`RunMounts` (in `orbit.agent.application.run_mounts`) makes each mount real for a run:

- The coder's checkout is [the coder's checkout](mirrors.md#the-coders-checkout), readied for
  the task as [Where tasks run](../tasks/worktree.md) says.
- Every other checkout is the run's own, made from the mirror with `Checkouts.make` and named for
  its kind and numbered, as `snapshot-3`; one an earlier orbit left under that name is dropped
  first. It's dropped when the run's workspace ends, however the run ends, cancelled or failed
  included, and the drop is waited out even when the run is cancelled again meanwhile; a drop
  that fails is reported (`The checkout at … couldn't be dropped and is left
  over: …`) and the run's outcome stands.
- Each checkout is bound at its own path, as its mount's mode says, and the mirror is bound
  read-only at its own path beside them, as a shared checkout's alternates name it.
- The uploads folder is bound read-only at `/work/.orbit-uploads`, but only while it's a real
  directory in your checkout, looked at as each run's place is made (`make_uploads`, the same
  check that keeps orbit from storing uploads through a link). When `.orbit/uploads/` is
  missing, it's made first, empty, so a planner conversation whose first upload comes after its
  first turn reads that upload from the folder its place binds; a place is made once per
  conversation, and a container's binds can't change once it starts. When `.orbit/uploads/` is
  a symlink, or reached through a symlinked `.orbit/`, nothing is made, it isn't bound at all,
  rather than binding whatever the link points at, and the place names no uploads, so the
  planner's note names each file as `.orbit/uploads/…`, never through the link. The place also
  says where the run reads it: the folder's own path in your checkout, as the run's checkout,
  made from the mirror, never has the uploads, which git ignores; the planner, whose turns run
  in containers, reads it at the bind's target instead. So the planner's prompt names each file
  a message carries under `/work/.orbit-uploads`,
  `Attached: /work/.orbit-uploads/2026-12-14-spec.md (text)`, rather than `.orbit/uploads/…`.
- A run with no checkout gets a workroom: a new, empty directory among the workspace's
  checkouts, made with `Checkouts.make_workroom` and named and numbered as a run's checkout is,
  `workroom-3`, at `<state>/checkouts/<workspace-id>/workroom-3`, so under the runner's
  `--checkouts` root, which it binds from (the system's temporary directory is under none of its
  roots, and a runner in another container may not see it). One an earlier orbit left under
  that name is deleted first. It's bound writable at `/work`, where the run works inside the
  container, and dropped after it as a run's checkout is, however it ends, cancelled or failed
  included, a drop that fails reported the same way; the planner's uploads bind, at
  `/work/.orbit-uploads`, sits beneath it.

- A contract mount's files are written once per version, by `ContractFiles` (in
  `orbit.agent.external.contract_files`), to `<state>/contracts/<contract-id>/<version>/`, so
  under a runner's `--contracts` root: staged in a directory of their own beside it and moved in
  whole, never over a version already written, which is left as it is; a file path that would
  leave the directory, or a contract's directory that lies through a symlink, fails the run with
  `ContractFilesFailed`, as a checkout that can't be made does. The directory is bound read-only
  at `/work/.orbit-contract` in the turn's container, and the run's step containers bind it there
  too (`find_contract_binds`, `add_step_binds`), so its checks read the contract where its agent
  does. A `RunMounts` given nothing to write contracts with fails such a run.
- Orbit's copy of the spec folder is written to a fresh directory of its own among the
  workspace's checkouts, made with `Checkouts.make_workroom` and named and numbered as a run's
  checkout is, `spec-copy-3`, by `SpecCopyFiles` (in `orbit.agent.external.spec_copy_files`), each
  file at its path inside the folder: the base's byte for byte, an executable with mode
  `EXECUTABLE_FILE`, another file `READABLE_FILE` and a symlink as a symlink, then the proofs'
  text, leaving out a test an appeal removed; a path that would leave the directory, or pass through a symlink in it, fails the run
  with `SpecCopyFailed`. It's dropped with the run, as a workroom is. Then the checkout gets the
  folder for the copy to sit on, made empty when it has none. When the base tracks nothing under
  the folder, `/<folder>/` is added to that checkout's `.git/info/exclude`, so git there ignores
  what the copy shows, whatever the folder already holds: Domain's `choose_spec_exclusion` (in
  `orbit.agent.domain.spec_folder`) decides it from the base's listing, `SpecCopy` and
  `SpecMount` carry its answer, `excluded` or `tracked`, and `RunMounts` hands it to
  `SpecCopies.seat`, which only makes the folder and writes the line when told to. A folder
  that is a symlink or a file fails the run with `SpecCopyFailed`. The line lasts as long as the
  copy: as the run ends, passing, failing or cancelled, `RunMounts` hands the same answer to
  `SpecCopies.unseat` before dropping the copy, which removes `/<folder>/` from under orbit's
  comment (`drop_ignores_in`, over Domain's `remove_exclude_text`), and the comment once nothing is
  left under it, so the coder's checkout, kept for the next task, doesn't hide what a later run
  without a copy writes in the folder from its commit. An orbit killed before it unseats, as by
  `SIGKILL`, running out of memory or a reboot, leaves the line behind, so every run or recheck
  in the coder's checkout, with a copy or without, first clears what the checkout's state holds:
  Domain's `find_leftover_excludes` (in `orbit.agent.domain.mounts`) names `/<folder>/` for each
  folder the copy could have sat on, `spec` and `orbit-spec` or the configured one
  (`build_spec_excludes`), when the run mounts the coder's checkout, and none for a checkout of
  its own, and `RunMounts` hands them to `SpecCopies.clear`, which removes them from under orbit's
  comment as unseating does, before any copy is written or seated; a clearing that fails fails
  the run with `SpecCopyFailed`, rather than let a later commit leave files out. A line of your own for the folder, written
  above orbit's comment, stays, and seating then adds none; a failure to unseat is published, as
  a failed drop is, and the run's result stands. The copy is bound read-only at
  `<checkout>/<folder>`, after the checkout's own bind, and the run's step containers bind it
  there too, as they do the contract (`find_spec_binds`, `find_check_binds`), so verification
  and `run_check` run against Orbit's copy. The bind lies inside the working directory, so it
  needs no `HANDED_TARGETS` entry. A `RunMounts` given nothing to write copies with fails such a
  run; `HandedFiles` gives it the writers of contracts and copies. As a task carrying proofs is
  committed, or one holding a change its appeals agreed, `RunMounts.put_spec_files` hands Orbit's
  copy's files to `SpecCopies.put`, which drops the folder's line from git's ignores and writes
  them into the checkout's folder, over any there, deleting each the copy deletes, none leaving it nor passing through a symlink, so the commit holds them (see
  [Finding proofs](../reviews/proofs.md#landing-with-the-fix)).
  A proof's hidden variant is never written into the copy: the step running it gets a copy of
  its own, written by `SpecCopies.write_variant` from the folder that step's other binds would
  show, the proof's files left out and the variant's put in, and bound read-only over the folder
  in that step's container alone, in place of the run's copy (see
  [Finding proofs](../reviews/proofs.md#hidden-variants)).
  A hidden set's files are never written into a checkout or the copy either: each step of the set's
  run writes them with `SpecCopies.write_hidden` into a workroom of its own (`StepImages.enter_hidden`), bound read-only at
  `<checkout>/.orbit-hidden` in the set's sealed step containers alone, never its setup's (see
  [Check sets](../verification/check-sets.md#a-hidden-sets-run)).
- The recheck after a rebase, when a landing's work was rebased onto a moved base, doesn't use
  the run's copy, which is built from the commit the run started on and is dropped with the run.
  `enter_recheck_binds` (in `role_workspace`) builds a copy afresh from the base as it is after the
  rebase, with the proofs every task in the landing carries (each held-back task's, for work
  landed together or stacked beneath a task landing alone, as a hold's fix does, with that
  task's own). Work set aside as refused isn't in the landing any more, so its proofs aren't
  carried: when the stacked work beneath a task is set aside and the task lands alone, its
  rechecks, the one before it merges and those after a rebase, carry only its own proofs
  (`Lander` tells `enter_binds` whether the work beneath is `kept` or `set_aside`, and Domain's
  `choose_rechecked` picks the tasks). The copy holds too the latest contract of a pair the task is a side of, as the run's checks had it (found with
  `find_contract`, which, unlike `find_pairing`, answers from `working` until the pair has
  landed, so a paired side, landing once its pair has left `working`, gets it too), and `RunMounts.enter_check_binds` writes and seats
  it as a run's copy is, `spec-copy-<n>` from the same count, returns the binds `find_check_binds`
  finds for the coder's checkout, and unseats and drops the copy as the recheck ends, passing, failing or
  cancelled. Every landing builds it so, a task landing alone, held-back work landing as its hold
  lifts and a paired side alike; a landing that isn't rebased, or whose role isn't verified,
  rechecks nothing and builds nothing, and the `prover` and `experimenter` get no copy here
  either.
  When the copy can't be made (a `TreeFailed`, `SpecCopyFailed` among them, or a `StoreFailed`
  reading the proofs), `Lander` runs no recheck and the landing fails as `RecheckUnmade`, worded
  by `word_recheck_unmade`, with the work left on the coder's branch; whatever was made of the
  copy is still dropped.

`RunMounts` only makes and drops the checkouts, the workroom and the spec copies, seats and unseats the copies' folders, finds the
uploads folder and writes the contract's files. Which binds those give and where the run works are Domain rules:
`place_mounts` (in `orbit.agent.domain.mounts`) takes the logical mounts and the host paths
they were made at (`MountPaths`: the checkouts', the mirror's, the uploads folder's, for a
run without a checkout its workroom's, for a paired run its contract's, and Orbit's copy of the
spec folder's) and returns the container's workdir and
binds (`MountPlace`), and `name_checkout` names a run's own checkout, `<kind>-<n>`, and its workroom,
`workroom-<n>` (`WORKROOM`). The numbers come from one count, kept by the `NumberedCheckouts`
`RunMounts` holds (`NumberedCheckouts.number`), so no two of a workspace's runs share a name for
this orbit's life.

A run's place is rooted at its first checkout's path, so a `checkout` role reads a fresh
checkout of the base, not your checkout.

## A command's Forge pod

An agent's command runs in a fresh container of its own (see
[How a turn runs in a container](runs.md#a-command-in-a-forge-pod)), from the run's check image,
with a check's binds and one more:

- the role's own checkout at its own path, writable for a `worktree` or `copy` and read-only for
  a `snapshot` or `checkout`, as the run's own bind of it is (`choose_command_mode`), so a
  command sees the agent's edits and its changes appear in the agent's checkout;
- the mirror, read-only at its own path;
- a pair's contract at `/work/.orbit-contract` and Orbit's copy of the spec folder over the
  folder, read-only, as `find_check_binds` picks them from the run's binds; a scenario-writer's
  or arbiter's `.orbit-hidden/` is in its own copy, which no other agent's container binds;
- the run's `/tmp` workroom, `command-tmp-<run id>` among the workspace's checkouts, made with
  `Checkouts.make_tmp_workroom` with mode 1777, bound writable at `/tmp` for every command of the
  run and dropped when the run ends.

It binds no login, conversation folder or home, no uploads and no test Podman, and has no
in-memory `/tmp` (`strip_command_access` in `orbit.agent.domain.step_images`, which
`StepImages.make_command_images` applies to the site's).
