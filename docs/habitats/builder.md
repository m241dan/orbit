---
type: concept
title: The habitat builder
description: The built-in habitat-builder role, its lane, workspace and instructions, the propose_habitat tool and how its arguments and files are checked, how a proposal is held for the owner's confirmation, built, proven, retried and landed, the habitat_attempts setting, and when builder tasks are queued.
covers:
  - src/orbit/agent/domain/habitat_proposals.py
  - src/orbit/agent/application/habitat_proposals.py
  - src/orbit/agent/external/instructions/habitat-builder.md
---

# The habitat builder

A habitat's Dockerfile lives in the repository (see [The project's habitat
table](../configuration/project-config.md#the-habitat)), and one built-in role changes it: the
forge smith, whose name in roles and code is `habitat-builder`. Its Dockerfile, the recipe,
builds the repository's forge image, the toolchain image Forge pods are made from; orbit's code
and tools still call it the habitat. It writes a Dockerfile where there is none, fixes one that can't run the
checks, and adds what coders find missing. Orbit queues its tasks (see [Builder
tasks](#builder-tasks)), and builds, proves and lands what it proposes (see [How a proposal is
taken](#how-a-proposal-is-taken)).

## The role

The `habitat-builder` (see [Roles](../configuration/roles.md)) runs in its own lane, `habitat`,
so it can run while the `work` lane waits for it. It works in a `copy`, a throwaway copy of the
project at the base, rather than the coder's checkout, which may hold a coder's work; while a
running coder's `needs_habitat` call waits for it, in a workspace `[habitats] pod_commands`
lists, the copy also carries the recipe Orbit proved for that coder's task, if any, written into
it once it's made (`HabitatWaits.prepare_builder_copy`, from `run_in_role_workspace` through
`AgentDesk.prepare_copy`), so a second need builds on the first. It is at
the `write` level, reading and editing files with no shell, since its container has no toolchain
to run, and has the web; it tests its recipe by proposing it, orbit building each proposal,
running the project's setup and checks on it and telling it what failed. It gets the coder's
skills, `code-style` and `security`, and neither verifies nor merges its own work. Its orbit tools are `get_task`, `propose_habitat`,
`report_progress` and `give_up`, with `read_skill` as every role has.

Only the builder changes the habitat Dockerfile. A coder's landing whose
changes include the habitat's Dockerfile (its record's `dockerfile_path`) is refused before it
merges (`refuse_habitat_change` in `orbit.agent.domain.habitats`), checked over everything that
would reach the base, the task ending unverified, `Only the habitat builder changes the habitat
Dockerfile; ask for what you need with needs_habitat.`, and its commits set aside: taken off
`orbit/coder` and kept under `refs/orbit/set-aside/<commit>`, so no later landing carries them to the
base. A coder can't choose another Dockerfile either: a landing that changes `[habitat]`'s
`dockerfile`, `target` or `allowed_hosts` (`HABITAT_CONFIG_KEYS`) between the work's start and head
is refused `Only the habitat builder changes [habitat]'s dockerfile, target and allowed_hosts in
.orbit/config.toml; ask for what you need with needs_habitat.`, as is a change to or from a config
that isn't TOML; and one whose own commits change which Dockerfile detection would pick is
refused with the Dockerfile refusal: `find_dockerfile` over the files tracked at the work's start
and at its head, under each commit's `[habitat] dockerfile`, and, for a habitat detected with a
`[habitat] dockerfile` the user's checkout names, under that one too, picks differently at the two
ends. That's a root `Containerfile` added beside a root `Dockerfile` habitat, which detection looks
for first, or a configured Dockerfile that wasn't tracked added, even when only the checkout's
uncommitted config names it. The rule asks what the landing's own commits changed, never how the
head compares with the record, so a record that differs from what the committed files would give
(a `[habitat] dockerfile` the checkout names but no commit does, or a change the user made on the
base) refuses nothing, and work beneath that made the change is the work set aside, not a task
landing on it. A Dockerfile detection wouldn't pick, such as a root one while another is
configured, lands. `Lander` reads the head's config for every landing, and the start's config
too when the landing changed it, and the rule compares their tables; a landing that changed the
config reads it once at each commit, into the `ChangedFiles` (in
`orbit.agent.domain.changed_files`: the paths changed and the config before and after) of the
`SpecChange` the spec refusal judges too. The landing's `LandingRead` holds that `SpecChange`
beside the Dockerfiles it finds, and hands the rule, `refuse_habitat_change`, a `LandingChange`
of only the `ChangedFiles` and the Dockerfiles, so the rule never reads the spec folder's state. It never lists the whole
tree: at the start and the head it asks git (`CoderTree.find_tracked`, one
`git ls-tree --full-tree -z <commit> -- <paths>` per batch of 500 paths, with every path taken
literally) which of a few
paths are tracked: the Dockerfiles `find_dockerfile` could pick under either config
(`list_dockerfile_candidates`: the root `Containerfile` and `Dockerfile` and each configured
one), `.orbit/config.toml`, and the files the landing changed, so a Dockerfile only the
checkout's config names is seen wherever the landing added or removed it. The verdict is the
one the whole tree would give.
Work waiting under a merge hold that made the change is told of as `blocked` with that reason
and set aside the same way, and a fix landing on it lands alone (see
[How work lands](../tasks/landing.md#when-it-cant-be-merged)). Another Dockerfile, other config
keys, `[habitat] inputs` among them, and the builder's own proposals, which land through `HabitatProposals` rather than the coder's
landing, are unaffected.

One recipe change lands with a coder's work: in a workspace `[habitats] pod_commands` lists, a
landing whose head carries exactly a recipe Orbit proved for one of the tasks landing (see
[Recipe images](records.md#recipe-images)), proven over the base's recipe as it is now, may change
the Dockerfile and `[habitat]`'s `dockerfile` and `target` (`refuse_habitat_change` given the
head's recipe name, `LandingChange.recipe`, and the names `RecipeLandings.list_landable` finds for
those tasks); it may still not change `allowed_hosts`, which the record, not the config, takes from
the proof. Any other change, a coder's own edit over its proven recipe among them, is refused as
above, with the same words. The head's recipe is read only for tasks Orbit proved a recipe for, so
every other landing reads what it read before.

Its instructions, `habitat-builder.md`, open with `You are orbit's forge smith.` and tell it to:

- read the repository's manifests, lockfiles, CI config, `devcontainer.json` and tool-version
  files, and install the versions they pin;
- edit the habitat Dockerfile, or create a root `Containerfile` where there is none;
- when the repository's Dockerfile builds its production image, add a dev stage or a separate dev
  Dockerfile and point `[habitat]` at it, rather than putting dev tools into production;
- keep an existing Dockerfile's base, and base a new one on a Chainguard `-dev` image or
  `wolfi-base`, or a Debian image that has certificates when none fits;
- always install git in the image;
- fetch packages as the [proxy](network.md#through-the-proxy) allows: from `packages.wolfi.dev` on
  Wolfi, whose own `apk.cgr.dev` isn't allowed, and over `https` on Debian, which
  `debian:trixie-slim` can't do for want of certificates; and name the hosts other downloads
  redirect to in `allowed_hosts`;
- install tools where user 1000 can run them, and keep what a setup step downloads inside the
  repository's directory, as each step runs in a container of its own;
- inline helper scripts as `RUN` steps rather than `COPY`ing new files;
- never put orbit's runtimes, users or proxy settings in it, as orbit adds them;
- propose its work with `propose_habitat`, which ends its turn.

It has no `complete_task`, so what `get_task` hands it asks for a proposal instead, and its task is
completed only once one lands. A builder that stops any other way, without giving up, as when it
can't reach orbit, fails its task: `Error: The agent stopped before finishing its task`.

## `propose_habitat`

`propose_habitat(dockerfile_path, target, verify, allowed_hosts, notes)` ends the builder's turn,
as `complete_task` ends a coder's:

- `dockerfile_path`: the habitat Dockerfile, relative to the repository's root.
- `target`: its build stage; left out for the last.
- `verify`: verification steps, each a `name` and a `command` (a list of arguments), used only
  when the repository configures no task checks, proposed from its CI config.
- `allowed_hosts`: hosts beyond the configured ones its builds and runs must reach.
- `notes`: a few lines for the owner, cut to 4000 characters.

Orbit reads the arguments as they arrive (`read_habitat_proposal` in
`orbit.agent.domain.habitat_proposals`) and refuses a call, as a tool error naming the argument,
with the agent's turn going on: a `dockerfile_path` that's absolute or has a `..` part
(`Proposal refused: dockerfile_path: Value error, '../x' isn't a relative path inside the
project`), an empty `target`, a host with a scheme, port or path, as `[habitat] allowed_hosts`
refuses it, and a verify step without a name, command or program, or with another's name. A
valid proposal is held on the agent's run, and the call waits while orbit takes it, as a
`complete_task` call waits for verification. Where habitats can't be built, as outside a git
repository, which leaves the habitat checkouts or the agents' tree missing, there's nothing to take it, so it ends the task unverified at once.
`AgentTask.propose` decides, returning `CallAccepted` or `CallRefused`: a second proposal made
while one is held, or after the task is finished, is a tool error (`This task is finished. End
your turn now.`) and is never taken, as a second `give_up` is.

## How a proposal is taken

`HabitatProposals` (`orbit.agent.application.habitat_proposals`), one per workspace, takes each
proposal through the agent desk's `take_proposal`. While `[habitats] network` is
`mirrors-only`, a proposal whose `allowed_hosts` names a host outside `mirror_hosts` is refused
first (`check_mirror_hosts`), naming each such host, rather than held for the owner, and goes
back to the builder as its next turn, counting as an attempt: `Orbit refused your proposal: Only
mirror hosts can be allowed while the network is mirrors-only: pypi.org.` (see
[Network modes and allowed hosts](network.md#through-the-proxy)). Any other is taken in turn:

1. **Its files.** Orbit reads the files the builder's copy changed since the commit it shares
   with the base, committed or not, untracked ones included, and that commit, its start
   (`read_changes` on the checkouts, see [Mirrors](mirrors.md)). Where the base has moved on since the start, the files are
   carried onto it first (`rebase_proposal_files`): a Dockerfile or `.dockerignore` the base
   changed too, other than to the copy's text, is refused rather than reverted, `Orbit refused
   your proposal: The base changed Containerfile since your copy was made from it; merge the
   base's latest commit, <sha>, into your copy, then propose again.`; and the config lands as
   the base has it, comments included, with only the keys the copy changed since the start set
   as the copy has them (`merge_config`), so a coder's config change landed meanwhile stays. A
   key the copy changed that the base changed too, to another value, is refused the same way,
   naming each such key: `The base changed habitat.inputs in .orbit/config.toml since your copy
   was made from it; …`.
   Files the base left alone land as the copy has them. Orbit then checks them with
   `check_proposal_files` (`orbit.agent.domain.habitat_proposals`). Only the Dockerfile
   `dockerfile_path` names, `.dockerignore` and `.orbit/config.toml` may change, and in the
   config, compared key by key after parsing the TOML at the base and as it lands, only
   `[habitat]`'s `dockerfile`, `target` and `inputs`: `test_podman`, `check_tmp_mb` and
   `allowed_hosts` are refused like any other key. Every offending path, or every offending dotted key, is named:
   `Orbit refused your proposal: Only the habitat Dockerfile (Containerfile), .dockerignore and
   .orbit/config.toml may change; you changed src/a.py.` The Dockerfile must be among the files
   written or already tracked at the base. Orbit asks git only of the paths these checks look
   at, never listing the tree: the files written and the config, as the base and the copy's
   start have them, and the Dockerfiles detection could find under the config the proposal
   leaves. And the config the proposal leaves must find the
   same habitat again when the workspace opens, so the landed record is kept: the Dockerfile
   detection would find there (the configured one, else a root `Containerfile` or
   `Dockerfile`) must be `dockerfile_path`, and `[habitat] target` must be the proposal's
   `target`, else the proposal is refused naming the key to set, as in `Orbit refused your
   proposal: [habitat] dockerfile in .orbit/config.toml must name docker/Dockerfile, so orbit
   finds your Dockerfile when the workspace opens again; it finds none.` A `[habitat]` key orbit
   doesn't know is skipped here as the workspace's opening skips it (see
   [Settings Orbit doesn't know](../configuration/project-config.md#settings-orbit-doesnt-know)),
   while a known key with a bad value refuses the proposal: `[habitat] in .orbit/config.toml is
   invalid: target: Input should be a valid string`. A Dockerfile inside the
   spec folder, while the base tracks it, is refused as any change to the folder through git is,
   `Orbit refused your proposal: spec/Containerfile is in the spec folder, which only Orbit
   changes; …` (`refuse_spec_change`, see [Finding proofs](../reviews/proofs.md#at-the-landing)).
2. **Confirmation.** A proposal naming hosts beyond the habitat record's, or verify steps other
   than the record's while the repository configures no task checks, waits for the owner
   (`choose_confirmation`): it's held as the workspace's awaiting proposal, with its files as
   read then, the habitat is published showing it, nothing is built, and the task ends
   unverified, `Not landed: Your proposal waits for the owner to confirm its new hosts or verify
   steps.` See [Confirmation](#confirmation) for what the owner does next.
3. **The build.** Any other is written into a fresh checkout of the base, `proposal-<n>`, and
   built, sliced and proven there by the `HabitatBuilder`'s `build_proposal`, with the record's
   source `builder`, its Dockerfile and target the proposal's, and the record's confirmed
   `verify` steps proving it only where there are no task checks (see [Building and proving habitats](building.md#builds-of-a-proposal)).
4. **The landing.** A proven proposal is committed in the checkout as `Update the habitat:
   <the notes' first line>` and landed on the base branch by the fast-forward a coder's landing
   uses (`land_commit` in `orbit.agent.external.git_tree`), the commit fetched into the
   repository under `refs/orbit/habitat-proposal`. Once it lands, the proven digests become the
   habitat's, its `inputs` read at the landed commit, so the landing starts no rebuild unless
   another input changed with it; the record is saved and published, and the builder's task
   completes. When the record can't be saved, the landed commit stands: the proven record is
   published unsaved, holding until orbit opens the workspace again, the store's failure is
   recorded on the span, and the task still completes, its reply adding `Orbit couldn't save
   the habitat's record, so it holds only until orbit opens the workspace again: <why>`. When the base moved past the checkout's start, or the user's checkout can't take
   the fast-forward, the landing is `blocked`: the habitat keeps its old record, and the task
   ends unverified, `Not landed: The proven habitat couldn't land: <why>`, the reason saying the
   commit waits on `refs/orbit/habitat-proposal`. A proposal that changes nothing at all is
   proven at the base, with nothing to land.

   In a workspace `[habitats] pod_commands` lists, a proposal made while a coder's run is
   paused for the habitat, or while a running coder's `needs_habitat` call waits for it, while
   the repository's own habitat is proven, is kept for that coder instead of landing (see
   [A recipe proven for the coder](needs.md#a-recipe-proven-for-the-coder)): its proven digests,
   hosts and proof are stored as a recipe image under the recipe's files, the habitat's record
   and images are left as they were, the recipe's files are written into the coder's work at once
   or when it reruns, and the builder's task completes, `Orbit proved your habitat and gave it to task 3,
   which asked for it; it lands with that task's change. End your turn now.` (`ProposalKept`).
   A recipe image that can't be stored, or whose images kept can't be read, keeps nothing: the
   proposal fails as a failed build does, `The proven habitat couldn't be kept for the task that
   asked for it: <why>` (`word_unkept`), retried or, on the last attempt, ended as above, its
   images removed with the other superseded ones (none while the images kept can't be read, as
   they can't say which to keep), and nothing is written into the coder's work. The coder's wait
   stays: a held `needs_habitat` call ends into the run's pause, as a proposal waiting for the
   owner does, so a later proposal kept for the task reruns it.
   Every other proposal, and every proposal of an unlisted workspace, lands as above.

The proposal's checkout is dropped however it ends, as a build's is (see
[Building and proving habitats](building.md#building-and-the-slice)): a checkout that won't
drop leaves the proposal's verdict as it was, and git's error is recorded on the span as an
`orbit.habitat.cleanup_failed` event.

A `propose_habitat` call is answered however the run ends. Its call may be cancelled, as when
the agent disconnects, and orbit still takes the proposal and moves the task on with its
verdict. A proposal still queued when the run is killed or times out is answered `The task
was cancelled.` and dropped (`AgentTask.drop_proposal`), so the task ends as the run did,
in error for a timeout, rather than unverified.

## Confirmation

While a proposal awaits, every `HabitatChanged` of the workspace, and its Snapshots' `habitat`,
carry it as `awaiting` (`show_awaiting`): its Dockerfile, target and notes, its verify steps
unless they're the record's already, and only the hosts beyond the record's (see
[Habitats on the wire](../protocol/habitats.md#confirmhabitat)). A later proposal held replaces
it. `orbit habitat status` shows it, and `orbit habitat confirm` confirms it (see
[The habitat commands](commands.md#orbit-habitat-confirm)).

The owner confirms it with `ConfirmHabitat`, naming exactly the verify steps and hosts it shows
(`check_confirmation`: the steps in order, the hosts in any; none for none). Then
(`HabitatProposals.confirm`) the proposal stops waiting, its new hosts join the record's
`allowed_hosts` and its verify steps, if it names any, become the record's `verify`
(`confirm_record`), saved and published (published unsaved when the store fails), the gateway
is told the workspace's new list, and the
proposal is built in the background from the files held, then proven and landed as any other
(steps 3 and 4 above). The record holds the confirmed hosts while the proposal builds, so its
build reaches them; a proposal kept as a coder's recipe instead of landing then gives the record
back the hosts and verify steps it had before the confirmation (`restore_unconfirmed`), saved and
published, its recipe image carrying the confirmed hosts and verify steps, which the record takes
when the recipe lands. Since the owner usually confirms after other work has landed, the files
held are first carried from the base they were read at onto the base's latest commit
(`rebase_proposal_files`, as for a fresh proposal) and checked again there
(`check_proposal_files`, against the files and config the base has now), and the checkout is
made there. A proposal held while a running coder's call waits for it ends that call into the run's pause
(see [Habitat needs](needs.md#asking-without-ending-the-run)). No builder's turn waits for it, so a failure breaks the habitat with its failure at
once, as a last attempt does, and queues no fix task: git failing, the base having changed the
same file or config key since, or its config no longer finding the proposal's Dockerfile or
target, or no longer tracking a Dockerfile the proposal relied on (each with the refusal's
wording), the build or the proof failing, or the landing being
blocked as the base moved again while it built (`The proven habitat couldn't land: <why>`).

A later proposal that needs no confirmation and lands drops the one awaiting, whose files were
read at an older base, and the habitat is published with nothing awaiting.

## Attempts

A refused proposal, files that can't be read, or a build or proof that fails goes back to the
same agent as the reply to its call, its turn going on: the failing phase or step and the end of
its output, then `Fix it, then call propose_habitat again. (Attempt 2 of 3.)`. A project's
`habitat_attempts` (default 3, at least 1), beside `fix_attempts` in `.orbit/config.toml`, is
how many proposals the builder may make for one task (`Limits.max_proposals`). The last failing
one breaks the habitat with its failure, saved and published (published unsaved when the store
fails), and the task ends given up; while a running coder's call waits for the proposal, the
habitat stays as it was, proven, and the coder is told the failure (`choose_last_failure` in
`orbit.agent.domain.habitat_waits`; see
[Habitat needs](needs.md#asking-without-ending-the-run)).

## Builder tasks

Orbit queues a `habitat-builder` task, with origin `habitat`, at the front of the board, and
kicks its lane:

- when a workspace opens with a builder, and its habitat has no Dockerfile:
  `Create the habitat: this repository has no habitat Dockerfile. …`;
- when a build orbit started (not a builder's proposal) ends `broken`: `Fix the habitat: its
  build failed.`, with the failure;
- when a coder first asks for what the habitat lacks with `needs_habitat`: `Task 3 needs the
  habitat to gain protoc and postgres. …` (see [Habitat needs](needs.md#asking-the-builder)).

Never a second while one is queued or running for the workspace, nor while the builder role is
disabled. `add_need` adds a need to the prompt of the task queued or running, `Also needed:
<need>`, or queues one asking for it. A running coder's held need (`ask_anew`) joins only a task
still to start, since one running doesn't read its prompt again, and otherwise queues a new one
first in line, behind the one running; with the role disabled it asks none, and the coder's run
pauses at once (`choose_builder_ask` in `orbit.agent.domain.habitat_waits`, a `JoinBuilderTask`,
`QueueBuilderTask` or `AskNoBuilder`).
