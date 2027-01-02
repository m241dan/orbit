---
type: concept
title: Habitat needs
description: The coder's needs_habitat tool, its call held in a workspace whose commands run in Forge pods while the forge smith works and how it ends, a coder's check failing for want of a program, the work lane's habitat pause it starts, the builder task it queues, the rerun on the work kept once the habitat is proven anew or, in a workspace whose commands run in Forge pods, once a recipe is proven for the coder and written into its work, that recipe landing with the coder's change or asked for again when the base's recipe moved, second asks, a broken habitat, removing the waiting task or retiring its scenario, and the wait kept across a restart.
covers:
  - src/orbit/agent/domain/habitat_waits.py
  - src/orbit/agent/application/recipe_landings.py
  - src/orbit/agent/application/habitat_waits.py
  - src/orbit/agent/application/agent_run.py
  - src/orbit/agent/application/verifier.py
---

# Habitat needs

A coder that finds the environment lacks a system tool or service the
task needs, such as `protoc` or `postgres`, says so with `needs_habitat`, listing everything at
once, rather than working around it or giving up. Language dependencies go in the project's
lockfile instead; the coder's instructions say both.

## The tool

`needs_habitat(needs, reason)` is granted to the `coder`; a role not granted it is neither
listed it nor answered (`Your role (reviewer) can't use needs_habitat.`). `needs` is a list of 1 to 20
names, each 1 to 200 characters once trimmed, each kept once, in order; `reason`, cut at 2000
characters, says why. A call breaking these is refused as a tool error naming the argument, such
as `needs_habitat refused: needs: Tuple should have at least 1 item after validation, not 0`.

In a workspace `[habitats] pod_commands` lists, the call is held while the forge smith works,
and the coder carries on in the same run (see
[Asking without ending the run](#asking-without-ending-the-run)). Elsewhere, an accepted call
ends the agent's work, as `give_up` does, in the phase `habitat`, telling it:
`Orbit pauses the run until the habitat has what you need; a new agent then runs the task again,
with your changes kept. End your turn now.` A later orbit tool call is refused: `This task waits
for the habitat. End your turn now.` The task's span gets the event `orbit.task.habitat_needed`.

## Asking without ending the run

In a workspace `pod_commands` lists, a coder's run whose commands run in Forge pods holds its
`needs_habitat` call (`AgentRun._hold_need`) for up to 25 minutes (`NEED_WAIT_LIMIT`, timed
through the sleep its commands wait through), rather than ending the run. Holding it, the session
keeps the wait the run would pause for (`HabitatWaits.hold`; its `wait` is the held one meanwhile,
saved with the session, though the run isn't paused), and the forge smith is asked for the need
as above, every time (`HabitatProposals.ask_anew`): the need joins the prompt of a builder task
still to start, or else is the prompt of a new one, first in line, since a builder already running
doesn't read its prompt again. The forge smith's copy carries the recipe the coder's work already
carries, if Orbit proved one for the task (see [The habitat builder](builder.md#the-role)), and its
turn starts at once, even past the memory capacity (see
[Taking turns](../tasks/taking-turns.md#room-kept-for-a-forge-pod)). The call ends one of three
ways:

- **Proven.** The forge smith's proposal is proven and kept for the task as a recipe image (see
  [below](#a-recipe-proven-for-the-coder)). Orbit writes the recipe's files into the coder's
  checkout (`WorkRecipes.write_task_recipe`), chooses the run's image again from its files, so
  its next `run_command`, its checks and its claim run on the new image, and answers `Orbit proved
  a habitat with protoc for your work and wrote its recipe into your checkout: Dockerfile. Your
  next run_command runs on it, and its recipe lands with your change; leave the recipe's files as
  they are.` The coder's tree is then set up again on the new image (`CoderTree.set_up`), as
  its setup's record names the image too (see
  [Where tasks run](../tasks/worktree.md#the-base-and-the-setup-command)); a setup that fails
  there leaves the run on the new image, its reply an error adding `But setting your checkout up
  again on it failed, so what the setup installs may be missing: <why>` (`word_recipe_unset`).
  The writing takes turns with the run's checks and commands. Files that can't be written leave
  the run on the image it had, its reply an error saying why.
  The repository's own habitat proven anew while the call is held, with a slice other than the
  one the call asked at or again since (the same rule `resume_wait` reruns a paused wait by,
  `is_proven_anew`), proves it too once the forge smith's task ends done (`HabitatWaits.see`, and
  `recheck`, note it; `choose_builder_ending` decides when the task ends, from how it ended,
  `read_builder_ending`, and the record as it stands then, a renewal noted counting only while
  that record is still proven): as when the habitat was `broken`, `stale` or `none` as the coder asked, or
  broke while it waited, and the forge smith's proposal landed as the repository's habitat. While
  the forge smith still works, a habitat proven anew by another task's landing or an ordinary
  rebuild doesn't end the call, so the proposal it's making can still be kept for the task. No
  recipe is written; the run chooses its image
  again from the new record, so its next `run_command`, its checks and its claim run on it, and
  the reply is `Orbit proved a habitat with protoc for your work. Your next run_command runs on
  it.`
- **Refused.** The forge smith's task ends without a habitat for the task, none kept for it: it
  gave up, its last proposal failed, it failed, or it was cancelled or removed, even when the
  repository's habitat was proven anew meanwhile by another task's landing or an ordinary
  rebuild; or it ended done with the repository's habitat not proven anew, or proven anew then
  broken or stale again, as it stands then (`The forge smith's task ended without proving a
  habitat for your work.`). The reply, an error, gives its
  reason, `The forge smith couldn't add what you need: <reason>`, then `The habitat stays as it
  was: do without it, or give up with the reason.` A last proposal failing while a coder's call
  waits leaves the repository's habitat proven, rather than breaking it.
- **Paused.** The 25 minutes pass, the proposal waits for the owner to confirm new hosts or
  verify steps (see [Confirmation](builder.md#confirmation)), or its recipe image proven can't be
  kept (see [The habitat builder](builder.md#how-a-proposal-is-taken)): the reply is today's,
  `word_need_reply`, and the run ends into the pause above with the wait the call held, its
  builder asked already (so the lane's ask for that same need doesn't ask it again), and a new
  agent carries on later with the files kept, as a rerun does.

A second `needs_habitat` while one is held is refused, `Orbit is still asking the forge smith for
what your last needs_habitat call listed; wait for that reply.`; one after an ending starts a new
wait, whose copy carries the work's current recipe. The run ending meanwhile answers the held call
`The run ended before the forge smith answered.` and keeps the wait as the run's pause, which
the run drops as it ends unless it was cut short: cancelled or shut down, the run is paused for
it, after a restart too, and the task runs again with its files once a habitat is proven for it,
while the forge smith's task finishes or is removed as any other. Only the lane's ask for the
need kept is skipped, once: an ask for another need, such as a claim the run made meanwhile
failing for want of a program, pauses the run with that one, and once the kept wait reruns (a
recipe proven for it, or the habitat proven anew), its rerun's asks count as a second ask, a
rebase still asking the forge smith. The session closing stops the
forge smith's task too, which the coder isn't told as a refusal. Its agent restarting after a kill for memory answers `You ran out of memory and were
restarted before the forge smith answered; call needs_habitat again if you still need it.` and
lets go of the wait. Unlisted workspaces keep the call ending the run, as above.

## A missing program

A coder's verification that fails at a step lacking a program counts as
the coder asking for it, in place of a fix in the session or a fix task. `find_missing_program` (in
`orbit.agent.domain.habitat_waits`) names the program from the step's result: for a step that
couldn't start for want of its program, that program, which the step runner carries in
`StepFailed.unstarted_program` rather than in its output's wording (`Could not start 'protoc': no
such program.`); else the program its last output lines say a shell couldn't find (`sh: 1:
protoc: not found`, `bash: cargo: command not found`, `zsh: command not found: node`), or the
step's own program saying so of itself (`make: not found`, or a shell's `bash: line 1: make: No
such file or directory`); failing those, the step's first command word when it exited 127, which a test that
ran a missing program itself does too. A name is taken only of 1 to 100 printable characters
without spaces, so a longer name or one with a control character takes nothing from its line, and
the need it makes is cut to 200 characters, as every need is. A shell's `No such file or
directory` naming a file other than the step's program, such as a redirect's target (`pytest >
build/report.txt`), a sourced file or a script it was given (`bash scripts/check.sh`), is the
coder's to fix: the step is a failure like any other, even when it exited 127. So is a name
with a `/` in it, relative or absolute (`./scripts/gen.sh`, `/usr/local/bin/protoc`), by
whichever rule it's found: it's a path run as a file, not a command looked up, so a shell's
`sh: 1: ./gen.sh: not found`, a step whose own program is a path that couldn't start (the file
gone, or its shebang's interpreter missing), or such a step exiting 127 names no program. So is
a step failing otherwise, such as an assertion that says `user not found`.

The task then ends as an unheld `needs_habitat` call ends it, in every workspace, with the same
pause, builder task, rerun and second ask, its need `the program protoc, used by Tests` and its reason the step's last
output lines. The coder is told `Verification failed at 'Tests': the habitat lacks the program
protoc.`, then what `needs_habitat` tells it. For a role that can't ask the habitat, the failure goes back for a fix as before (see
[Fixing failed checks](../verification/fixes.md)); so does a recheck after a rebase.

## The pause

The task doesn't fail: it goes back to pending, its reason `Run paused: waiting for the habitat
to gain protoc and postgres`, first in line, and the work lane's run ends there, paused with the
reason `habitat` (see [Pauses](../tasks/pauses.md#waiting-for-the-habitat)). The lane runs no
other task meanwhile, so tasks keep their order, and the user's run (`RunTasks`, `ctrl+r`) is
refused, saying what the run waits for. The lanes that start by themselves run on, the builder's
`habitat` lane among them, and the review lane isn't told the task ended.

The wait, the task, its needs, how often it asked, the habitat's slice digest and when it was
last proven as it asked, and whether it's paused or rerunning, is kept with the session (see
[What a session holds](../sessions/what-a-session-holds.md)), so a restarted orbit, or a switch
back to the session, is paused for it again and never runs the waiting task early. Once the
session is open and its work lane ready, as a switch ends or, as orbit starts, once the habitat is
detected (a habitat stored proven anew while orbit was stopped publishes no change), the wait is
held against the habitat as it stands, which another session or an earlier run may have changed: proven anew for the wait (with a slice other
than the one the task asked at, or again since it asked), the task reruns as
below; broken, its failure is noted; unchanged, the run stays paused.

## Asking the builder

On a task's first ask, the habitat builder is asked for what it needs (see
[The habitat builder](builder.md#builder-tasks)): `Task 3 needs the habitat to gain protoc and
postgres. Its reason: …`, followed by what to do, joins the prompt of the builder task queued or
running as `Also needed: …`, or else is the prompt of a new one, with origin `habitat`. Without a
builder (no checkouts to build in), nothing is asked, and the run stays paused until the owner
acts.

## The rerun

When the habitat is next proven, whether the builder's proposal landed or the owner rebuilt it,
or a recipe is proven for the task (see [below](#a-recipe-proven-for-the-coder)), the
work lane starts again by itself, saying
`Starting the run again: the habitat changed.`, unless the user held it. Proven while the session
is halted, the run starts once the halt lifts; proven while the work lane's turn that asked still
runs, it starts once that turn ends.
The task reruns first, with a new agent, on the work its first attempt left in the coder's tree,
as a fix does, and its prompt begins `Your earlier attempt left these changes; the habitat now
has protoc and postgres.` The owner's rebuild reruns it even when the
Dockerfile is unchanged and the slice is the same, so `orbit habitat build` lets the task try
again once the builder gave up: the wait keeps when the habitat was last proven as the task asked,
and a later proof is told from that one; the same record published again changes nothing. The wait is
dropped once the rerun ends other than cut short (completed, unverified or given up); a rerun
cancelled or ended in error keeps it, so it runs on its work again, a recipe proven for the task
kept with it (see [Recipe images](records.md#recipe-images)).

## A recipe proven for the coder

In a workspace `[habitats] pod_commands` lists, while the repository's own habitat is proven
(not `none`, `broken` or `stale`, whose fix lands as before), the forge smith's recipe for a coder's need isn't landed (`choose_recipe_asker`: the task
the session's paused wait names, or the held one while a coder's call waits). Orbit builds and proves the proposal as any other, with the
project's existing checks at the base, then keeps its image for the coder's task, under the
recipe's own files (see [Recipe images](records.md#recipe-images)), in place of landing it: the
repository's record and image stay as they were, so every other run goes on with the image it
has. Keeping it answers the held call of the coder waiting (see
[Asking without ending the run](#asking-without-ending-the-run)), or else reruns the waiting task
at once (`HabitatWaits.see_recipe`), as a proof of the habitat would, for the session that asked
only.

Before the rerun's tree is set up, and again before its agent starts
(`HabitatWaits.prepare_tree`, armed for the task by the work lane while it holds the tree, and
`HabitatWaits.prepare_rerun`), the recipe's files are written into the coder's checkout
(`WorkRecipes.write_task_recipe`), so its setup runs on the image kept for the recipe, its
proofs read the files and its work carries them: the Dockerfile and `.dockerignore` as the proposal wrote them, and the config as
the work has it with only `[habitat]`'s `dockerfile`, `target` and `inputs` set as the recipe
has them (`carry_recipe_files`). As the record of the tree's last setup names the image it ran
on, a setup recorded on the repository's slice runs again on the recipe's; a failure there ends
the run in error with the wait kept, as one writing the recipe does: files that can't be written,
or images kept that can't be read, end the task in error with git's or the store's reason before
its agent starts, and the wait kept runs it again on the next run. Its prompt is the rerun's
above. The coder's run then picks its
image from its own files (`choose_work_image`): its check image, its `run_command` Forge pods,
its claim's checks, fails-before and hidden tests, the proofs it carries and its tree's setup all
use the recipe's image, and so do the rechecks at its landing, read from the work as it stands
then, so held, stacked or rebased work, or work picked up after a restart, finds its image from
its own files. A run of another role, a prover's or a reviewer's, keeps the image it started
with, the repository's.

The recipe lands with the coder's change (see [Landing the recipe](#landing-the-recipe)).

## Landing the recipe

When the coder's work lands carrying the recipe proven for its task, the landing may change the
recipe (see [The habitat builder](builder.md#the-role)); a recipe of the coder's own is refused as
any other change to the habitat's Dockerfile or keys. Once the merge succeeds, the repository's
record takes the recipe's image (`RecipeLandings.take`, from the work lane right after the
landing): the record proven with its digests, hosts, Dockerfile, target and the verify steps
confirmed with it (the record's own for an image kept without them), the landing's commit
and the inputs there (`take_recipe_image`), saved when the image's slice, confirmed steps or hosts
differ from the record's (`is_new_to_record`), and then the recipe image deleted, so the next
coder's work, carrying the base's recipe again, runs on it, and the landing's input check finds
nothing stale to rebuild. Runs that started before, a prover's or a reviewer's, keep the image
they hold until they end (`HeldImages`), and the images no one holds then go (see
[Recipe images](records.md#recipe-images)). A failure saving the record leaves the recipe image,
which the next landing or the next check of ended tasks takes.

A fix carries the recipe of the task it fixes, as it runs on that task's work kept in the tree:
when the recheck at a recipe-carrying task's landing fails, say for lint, the task settles
`unverified` and its fix runs on the same work, its claim checks and `run_command` pods on the
proven image. The recipes a landing may carry, and the one `find_moved` checks, are those proven
for any task of the landing up its chain of fixes to the root (`list_recipe_carriers`, following
`TaskState.fixes`), so a fix, or a fix of a fix, lands the root's recipe with its change and the
record takes its image. A task outside the chain still can't land another task's recipe.

If the base's recipe changed since the proof (the base's `name_recipe` differs from the one the
image was proven over, `RecipeImage.base_recipe`), the landing doesn't take the image: before it
puts the spec copy or commits anything, the work lane asks `RecipeLandings.find_moved`, and the
task waits for the forge smith again, as a need does, pausing the run with `Run paused: waiting
for the habitat to gain its recipe rebased onto the base's new recipe` (`make_rebase_need`), its
work kept in the checkout. The builder is asked even on a second ask (`HabitatNeed.rebase`):
`Task 3's habitat recipe was proven over an earlier base, whose recipe has changed since, so it
can't land. Rebase it onto the base's new recipe and propose it with propose_habitat. The recipe
proven:` and the recipe's files, each fenced or `deleted`, cut to 20,000 characters
(`MAX_REBASE_CHARACTERS`). Its proven proposal is kept for the task and reruns it as above.

Work that waits under a merge hold asks the same once the base's recipe has moved under it: as the
hold lifts (`WorkLane._land_waiting`), or as another task's work would land on top of it with no
hold on, the work lane asks `RecipeLandings.find_first_moved` of the pieces waiting, in the
coder's tree, before anything lands: pieces with no recipe image proven for them, or a task up
their chain, are passed over without reading anything, and the work's recipe and the base's are
read once for the rest, one mirror sync for the whole landing attempt, the first piece in order
whose recipe moved being the one asked for. The piece
whose proven recipe moved leaves the work waiting and its task goes back to `pending` with the
rebase need's reason, its commits left on `orbit/coder` and its image kept, and the forge smith is
asked to rebase the recipe; the work landing on top waits in the tree. The review booked for the
piece as it waited goes with it: the first review runs its course at the commit it read, and the
rerun's commit is reviewed once as new work (see
[Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)). While the run waits for a
rebase (`is_waiting_for_rebase`), no held work lands, so nothing refuses the recipe meanwhile, and
a run still going stops before its next task. While the session keeps a wait for another task,
paused for its need or rerunning, or a running coder's call holds one, the ask waits too
(`choose_held_work_step`): the piece stays waiting in the tree with its image kept, so the kept
wait isn't replaced, and once that wait clears, as its task reruns, is removed or its call ends,
the work lane tries the work waiting again and asks then. The task's rerun writes the rebased recipe into the
tree and lands it with the work waiting above and beneath it. Removing the task lets the wait go,
and the work waiting then lands as any would, refused as above while it carries the recipe no
image is proven for. A hold's fix landing on such work still lands alone, so the hold can lift,
but the work lane first asks `find_first_moved` of the pieces waiting beneath it: the piece whose proven
recipe moved goes back to `pending` with the rebase need's reason, its image kept and the forge
smith asked, rather than being told of as `blocked`. Its commits, found among the work beneath by
each waiting piece's commit count and subjects within the earliest run that matches them, as
`find_held_tip` finds it, pieces without known subjects left out of it (`find_piece_span`), so
the fix's own commits above are left out even when they reuse a held subject, are set aside with the rest of that work as the fix lands
alone, then brought back onto the tree with `restore_aside` once the landing settles, so its
rerun finds them as the hold-lift path's does and lands them with its own; where the fix's own
commits are refused instead, they never leave the tree. Commits that can't be brought back are
told of with `Task 1's held work, waiting for its recipe's rebase, couldn't be brought back onto
the coder's tree after a hold's fix landed over it; it's kept at <commit>.`
(`word_asked_work_kept`) (see
[Merge holds](../verification/merge-holds.md#work-waits-while-merges-are-held)). While another
task's wait is kept, that ask waits as above: the piece is left out of the fix's landing, so it
isn't refused as a coder's own Dockerfile edit, its commits are set aside with the work beneath
and brought back the same way, and it stays waiting in the tree, its task `completed` and its
image kept. Once that wait clears, the work lane asks for its rebase as it tries the work waiting
again, even while the hold is still on (`WorkLane._land_waiting`).

A [paired task](pairs.md#landing)'s parked work asks the same as its pair lands it: once
`WorkLane.land_parked` has brought the work back onto the tree, it asks `find_moved`, and if the
base's recipe moved since the proof the work doesn't land. It's parked again under a new ref,
its image kept, its task goes back to `pending` with the rebase need's reason and the forge smith
is asked, and the pair's landing is refused with `The base's habitat recipe changed since the
recipe the paired work carries was proven, so the work stays parked while the forge smith rebases
its recipe.` (`LANDING_REBASING`), which needs no fix: the pair is held until the side parks
again, as its rerun's work does. The rerun brings the parked work back onto the tree with
`restore_aside` before its place is made, so it starts with its earlier commits, as
`word_rerun_prompt` tells it, and parks them again with its own; a rerun that ends without parking
parks the work again on the way out. Work that can't be brought back ends the rerun given up with
`Its parked work couldn't be brought back onto the coder's tree to run again over the rebased
recipe; it stays parked, kept on <ref>.` (`word_rebased_work_kept`), the work staying parked.
While another task's wait is kept, the work is parked again the
same way but asks nothing, its task staying `completed`, and once that wait clears the lane's
release tells the pair again, so its landing tries again and asks then.

If the coder's change is dropped, its recipe goes with it: a task that ended without its recipe
landing, given up, cancelled, removed or refused, with no fix of its chain still to settle and
no wait kept for its rerun (a removed task's fixes still carry its image, through their
`fixes_removed`, until they settle), has its recipe image deleted and the images no
one holds removed, leaving the repository's record and image as they were (see
[Recipe images](records.md#recipe-images)).

## A second ask

A task that asks again after its rerun (a second `needs_habitat`) pauses the run again, counting
the ask, but asks the builder nothing: a notice puts it in front of the owner, `Task 3 asked for
the habitat again: protoc and postgres. Cancel it, or rebuild the habitat to let it try again.`
Any proof after that ask reruns it as above.

## A broken habitat

A habitat that ends `broken` while the run waits keeps it paused, with a notice of the builder's
failure, said once for each failure: `The habitat the run waits for broke, so the run stays
paused:` and the failure.

## Removing the waiting task

Removing the waiting task (`RemoveTask`) drops the wait and lifts the pause; the run starts again
by itself with the next task, saying `Starting the run again: the task waiting for the habitat
was removed.`, if there's one. Removing any other task leaves the pause as it is. Retiring the
hidden scenario whose pending fix or arbiter is the waiting task does the same as it cancels that
task, once every scenario the command names is retired, so the restarted run doesn't start
another of their fixes (see [Retiring](../verification/scenarios.md#retiring)); retiring one whose tasks the run
doesn't wait on leaves the pause as it is.

The plan's decisions 13–18 are in
[Habitat-builder role](../plans/00078-feature-habitat-builder-role.md).
