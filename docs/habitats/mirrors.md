---
type: concept
title: Mirrors and checkouts
description: Each workspace's bare git mirror in orbit's state directory, the shared checkouts made from it, the coder's checkout, their refs under refs/orbit, when the mirror fetches, the alternates check, the mirror's object upkeep, why nothing in a checkout names the main repository, and why orbit never trusts a checkout's .git.
covers:
  - src/orbit/agent/external/git_mirror.py
  - src/orbit/agent/external/git_checkouts.py
  - src/orbit/agent/external/pinned_config.py
  - src/orbit/agent/external/checkout_tree.py
  - src/orbit/agent/external/confined_files.py
  - src/orbit/agent/external/moved_dirs.py
  - src/orbit/agent/domain/path_segments.py
  - src/orbit/agent/domain/mirror_upkeep.py
---

# Mirrors and checkouts

Containers must never mount a repository's real `.git`. So orbit keeps a bare mirror of each
workspace's repository in its own state directory, and makes the trees agents will work in as
shared checkouts from that mirror. The coder always works in one,
[the coder's checkout](#the-coders-checkout), as habitats are always on (see
[Habitat settings](settings.md)).

## The mirror

`GitMirror` (`orbit.agent.external.git_mirror`) keeps the mirror at
`<state>/mirrors/<workspace-id>.git`. Its `sync` makes it on first use, a bare repository whose
remote `origin` is the workspace's main checkout, and then runs
`git fetch --prune --atomic origin` with the refspecs below;
it's built under a name of its own beside that path and renamed into place, so a creation
that stops partway leaves nothing there and the next `sync` starts afresh. The mirror and the
checkouts below are both made through `moved_dirs.build_in_place`, the one owner of building
in a hidden directory, renaming it into place and deleting it, off the event loop, on every
path, cancellation included.

Its configured fetch refspecs are exactly `+refs/heads/*:refs/heads/*` and
`+refs/tags/*:refs/tags/*`, not `git clone --mirror`'s `+refs/*:refs/*`: a pruning fetch then
deletes only branches and tags the main checkout no longer has, and leaves the rest of
`refs/orbit/*` alone. Those are orbit's, and they keep every object a checkout borrows reachable.

`sync` passes its refspecs on the command line (`SYNCED`), the two above and one more,
`+refs/orbit/coder*:refs/orbit/held/coder*`, so a mirror made by an older orbit, whose config
names only the first two, fetches the same without being rebuilt. The third brings in the work
[the coder's checkout](#the-coders-checkout) published to your repository, `refs/orbit/coder`
and `refs/orbit/coder-head`, under `refs/orbit/held/coder` and `refs/orbit/held/coder-head`, a
namespace of the mirror's own that clashes with none of its other refs. While a set holds merges
(see [Merge holds](../verification/merge-holds.md)) a task's finished commit stays on
`orbit/coder`, on no branch of your repository, and the next task starts on it; with these refs
every checkout orbit makes or moves to that commit (a fails-before check's, a proof's, a
reviewer's snapshot, a set run's, a conversation's read-only checkout following the coder's
committed work) finds it in the mirror. The fetch is atomic, so one that can't fetch
them, or can't update any one ref, leaves every ref as it was and fails; the make then fails as
any make whose sync fails does. A ref the repository no longer publishes is pruned. `gc.auto` is 0, and orbit never runs
`gc`, `--prune=now`, `repack -a -d` or anything else that deletes an unreachable object in a
mirror, since the checkouts borrow its objects through their alternates.

### Upkeep

Each fetch leaves loose objects or a new pack behind, and every later read in the mirror, and in
each checkout borrowing from it, searches them all. So once the fetch is done, still holding the
mirror's lock, `sync` reads `git count-objects -v` (parsed by `parse_object_counts` into an
`ObjectCounts`), and when the loose objects or the packs pass their thresholds
(`is_upkeep_due` in `orbit.agent.domain.mirror_upkeep`) runs `git repack --geometric=2 -d`, which
rolls every loose object, reachable or not, and the smaller packs into one pack and deletes only
what that pack now holds, then `git multi-pack-index write`. No object is ever dropped, so a
checkout can still read a commit the mirror's refs no longer reach. The thresholds,
`UpkeepThresholds`, default to git's own automatic limits, 6700 loose objects (`gc.auto`) and 50
packs (`gc.autoPackLimit`); they don't depend on the machine, so they're constants, and
`GitMirror` takes others for tests. Upkeep that fails, or whose counts can't be read, adds an
`orbit.mirror.upkeep_failed` event to the span current, with git's `error`, and the sync returns
as it would have; the next sync tries again.

The mirror fetches before each checkout is made from it, and, for the coder's checkout, before
it catches up with the base, before its work lands and after it has landed.

The coder's work kept for an appeal's repair, committed through an index of its own without
touching the coder's checkout (`CoderTree.save_work`), is fetched from the coder's checkout into
the mirror, and into your repository, under `refs/orbit/appeals/<id>`, so the repair's copy can be
made at it, and deleted from both with `update-ref -d` once the appeal no longer waits on its
repair (`CoderTree.drop_work`; see [Repairing an appeal](../reviews/provers.md#repairing-an-appeal)).

Everything that makes the mirror or fetches into it, `sync`, `collect`'s fetch and the kept
work's fetch, holds a lock
kept per mirror path (`GitMirror.lock`), so two makes in a new workspace don't both build the
mirror and race to rename it into place, and overlapping fetches don't contend for its ref
locks. `sync` looks for the mirror again once it holds the lock.

## Checkouts

The `Checkouts` port (`orbit.agent.application.ports`) makes, collects, drops and finds
checkouts; `GitCheckouts` (`orbit.agent.external.git_checkouts`) implements it, keeping each at
`<state>/checkouts/<workspace-id>/<name>`. Workspace ids and names must be single path segments
(letters, digits, `.`, `_` and `-`, but not `.` or `..`), since both become paths and refs,
and a checkout's name can't start with a dot, since hidden names are those of checkouts being
built or deleted; any other is refused with `TreeFailed`, creating nothing. The two adapters own
these layouts: `find_mirror_path` (`git_mirror`), `find_checkouts_dir` and `find_checkout_path`
(`git_checkouts`) say where a workspace's mirror, checkouts and named checkout live, or none for
an id or name that can't name one, and purging asks them rather than rebuilding the paths.

- `make(workspace_id, commit, name)` syncs the mirror, writes `refs/orbit/checkouts/<name>` there
  at the commit, runs `git clone --shared --no-checkout` from the mirror and checks the commit
  out, detached, or on a new branch when the caller passes `branch`. It clones and checks out
  in a new hidden directory beside the checkout's path (`.<name>.<random>`), checks its
  alternates there and renames it into place last, so a make that fails or is cancelled
  partway, such as when orbit shuts down or a task is stopped, deletes that directory, puts
  the ref back as it was (deleting it when it wasn't there) and leaves nothing at the path for
  `find` to hand out. A name already in use is refused. Makes of one name take turns, holding a
  lock kept per checkout path from checking the name is free until the rename, and dropped
  once no make holds or waits on it, so each run's name leaves none behind; and the ref is
  written only if it still names what the make read, and put back only if it still names the
  make's commit; so a duplicated or retried make that loses never touches the ref of the
  checkout that landed, and every checkout's commit stays kept by its ref. Whatever stops a
  make, a sync that fails or a commit the mirror lacks (`The mirror … has no commit …`)
  included, raises `CheckoutFailed`, the `TreeFailed` of Orbit's own checkout, with the same
  message; checking a claim tells it apart from the work's own failure (see
  [How work lands](../tasks/landing.md#work-orbit-couldnt-check)).
- `move(path, commit)` brings an existing checkout to another commit in place, keeping its path,
  as a conversation's read-only checkout follows the coder's committed work between turns (see
  [A conversation's directory](../configuration/role-workspaces.md#a-conversations-directory)):
  it syncs the mirror, refuses a commit the mirror lacks (`The mirror … has no commit …`),
  points `refs/orbit/checkouts/<name>` at the commit, fetches that ref from the mirror only when
  the checkout can't already see the commit through its alternates, and runs
  `git checkout --detach`. Git checks for conflicts before touching a file, so a move it refuses,
  such as over an untracked file in the way, leaves the checkout, its files and its ref as they
  were; a move cancelled while git runs waits for git to finish, so the checkout ends at its old
  commit or the new one, never between. After a move that fails or is cancelled, the ref names
  the new commit when git finished checking it out, else the commit the ref named before the
  move (deleted when it named none), so the mirror keeps the objects the checkout uses. That
  holds when the checkout's HEAD is a commit only the checkout has, because its agent committed
  there: the mirror lacks it, and the old commit keeps reachable the history it borrows
  through its alternates. Moves take turns with makes of the same checkout, and
  any failure raises `TreeFailed`.
- `make_workroom(workspace_id, name)` makes an empty directory at the checkout path `name`, for
  a run that works in no checkout (see [A run's mounts](mounts.md#making-them)): it deletes what
  an earlier orbit left there as `drop` does, then makes the directory under a hidden name
  beside it and renames it into place, as `make` does, holding the same per-path lock. It writes
  no ref, and `drop` deletes it as it deletes a checkout.
- `make_tmp_workroom(workspace_id, name)` makes a workroom as `make_workroom` does, then gives
  it a /tmp's mode, `TMP_DIRECTORY` (`0o1777`), for a run's commands to share as `/tmp` (see
  [A run's mounts](mounts.md#a-commands-forge-pod)); a mode that can't be set raises `TreeFailed`.
- `read_file_ends(path, name, end_bytes)` reads at most `end_bytes` from the start of the file
  `name` in the directory at `path` and at most `end_bytes` after them from its end, with its
  size, never more, as a command's output file is read back from its `/tmp` workroom (see
  [How a turn runs in a container](runs.md#a-command-in-a-forge-pod)); a file that isn't there
  reads as `None`. It opens the file as the alternates file is opened (below, through
  `confined_files`' `read_confined_ends`), so one a command swapped for a symlink or a FIFO is
  refused with `TreeFailed` without being followed or waited on, as is one that can't be read.
- `collect(path, message)` stages everything (`git add -A`); with nothing staged it returns
  `None`, and otherwise commits as the coder's tree commits and fetches the commit into the
  mirror as `refs/orbit/runs/<name>`, returning it.
- `drop(path)` moves the directory aside, to `.<name>.purging`, and deletes it, then deletes
  both refs; a checkout that's already gone is fine, and one whose deletion stopped partway is
  finished. A tombstone an older orbit left as `.<name>.dropping` stays, hidden, until purging
  the workspace deletes its checkouts.
- `find(workspace_id, name)` returns an existing checkout, such as a tree kept between tasks,
  or `None`.

A shared checkout borrows the mirror's objects through `.git/objects/info/alternates`, and its
`origin` is the mirror's path, so nothing in it names the main repository. Because `git status`
passes even when the borrowed objects are gone, `make` and `find` check that each directory the
alternates file names exists, and raise `TreeFailed` naming the first that's missing, such as
after the mirror was moved away. They read the alternates file as the coder's checkout reads its
exclude file (below), through descriptors that follow no symlink and wait on no FIFO: one that's
a symlink or not a regular file, or under a `.git`, `.git/objects` or `.git/objects/info` that's
a symlink, is refused with `TreeFailed` without quoting what it points at, so a checkout can't
hang the backend or have a host file's first line shown in the refusal.

## The coder's checkout

`CheckoutCoderTree` (`orbit.agent.external.checkout_tree`) is the coder's
tree: the checkout `coder` (`<state>/checkouts/<workspace-id>/coder`), made by `make` on the
branch `orbit/coder` at the base's latest commit the first time it's prepared and found again
with `find` from then on, so it's kept between tasks with its commits and stashes. To catch up
with the base, and to land, it syncs the mirror and fetches into the checkout from the mirror's
path, with the explicit refspec `+refs/heads/*:refs/remotes/origin/*` and
`--no-recurse-submodules`, never from the
checkout's `origin`, which whatever works in the checkout could point at another host;
landing then fetches the checkout's `orbit/coder` into the main repository and fast-forwards the
base there, as [How work lands](../tasks/landing.md) says. History and copies are read
in the main repository, so whenever the checkout's `orbit/coder` moves (after a commit, a
prepare, or a rebase onto a moved base) it's fetched into the main repository under
`refs/orbit/coder`, and reading the commits of work not yet landed finds them there. The
checkout's `HEAD` is fetched beside it, under `refs/orbit/coder-head`, so the commits the agent
made on another branch or a detached `HEAD` read there too. A commit call fetches them even when there was nothing to commit, so commits the agent made itself, and a
fetch that failed before, still reach the main repository. Finding the base commit the work
sits on (`find_work_base`, which the [spec folder guard](../reviews/proofs.md#verifying-a-claim)
compares a fix from) fetches them too, then asks the main repository for the merge base of
`refs/orbit/coder-head` and the base's tip: the commit the checkout caught up to, even after the
base moved on. Every git
command it runs in the checkout goes through `pin_config`, as below.

Purging a workspace, with `orbit db forget` or a frontend's `purge`, deletes its mirror and
checkouts, and is refused while the coder's checkout holds uncommitted changes, stashes or
commits on `orbit/coder` the main repository doesn't have (see [Forgetting a
workspace](../storage/forgetting.md)).

The CLI wires it: `_place_tree` in `orbit.cli.backend` builds the workspace's `GitMirror` and
`GitCheckouts` in the store's state directory and hands them to `CheckoutCoderTree` with the
`GitCoderTree` over the main repository, which it reads history and copies through,
so each repository has one tree, whose setup the checkout runs, in the habitat (see
[Where tasks run](../tasks/worktree.md#the-base-and-the-setup-command)), and `use_setup` changes.

## A checkout's `.git` is untrusted

The habitat design relies on this: orbit never trusts a checkout's `.git` config or hooks,
because whatever works in the tree, such as an agent in a container it's mounted into
read-write, can change them, and orbit runs host git there. Anything that runs git in a
checkout goes through `pin_config` (`orbit.agent.external.git_checkouts`), as `make`'s
`git checkout` and every command of `collect` do:

- It refuses, with `TreeFailed`, a checkout whose `.git` isn't a directory of its own (a
  symlink, a `gitdir:` file, or one with a `commondir` file pointing git at another config).
- It refuses a checkout whose own config (`git config --local`, which doesn't follow includes)
  sets any key `git clone` doesn't write. Only `core.repositoryformatversion`, `core.filemode`,
  `core.bare`, `core.logallrefupdates`, `core.symlinks`, `core.ignorecase`,
  `core.precomposeunicode`, `extensions.objectformat`, `extensions.refstorage`,
  `remote.origin.url`, `remote.origin.fetch` and `branch.<name>.remote` and `.merge` pass, so
  `core.fsmonitor`, `core.hooksPath`, `core.sshCommand`, `filter.*`, `include.*`,
  `commit.gpgSign` with `gpg.program`, `core.pager` and the like are all refused, not just
  overridden.
- It runs git with command-line config (through `GIT_CONFIG_COUNT`, so any key can be named)
  that wins over every config file: `core.hooksPath=/dev/null`, so nothing in `.git/hooks`
  runs; `core.fsmonitor=false`; an empty `core.sshCommand`; `commit.gpgSign=false` and
  `tag.gpgSign=false`, with `gpg.program`, `gpg.ssh.program` and `gpg.x509.program` all
  `/dev/null`, so neither your own `commit.gpgSign=true` nor anything that turns signing on
  runs a signing program; `fetch.recurseSubmodules=false` and `submodule.recurse=false`, as
  the defaults that keep fetches, checkouts and rebases out of a submodule's git dir under
  `.git/modules/<name>`, whose own config (and `remote.origin.url`) the checkout's checks
  never read and whatever works in it could point at any server, even for a submodule that
  isn't checked out. A `.gitmodules` in the tree can set `fetchRecurseSubmodules` per
  submodule, which gitmodules(5) says only the command line overrides, so every fetch run
  with a checkout as the working repository (the coder's checkout's catch-up fetch) also
  passes `--no-recurse-submodules`; and, for each filter driver your
  own config defines (such as Git LFS's), empty `clean`, `smudge` and `process` commands and
  `required=false`. A `.gitattributes` in the tree, or `.git/info/attributes`, can then name a
  filter but leaves git nothing to run, so a checkout's files are checked out and committed
  as they're stored, unfiltered. `collect` commits as the coder's checkout does, whose
  `git diff --cached --quiet` also passes `--no-ext-diff`.

`collect`'s fetch runs in the mirror, but `git upload-pack` reads the checkout's config, which
`collect` has checked first. The checks are made once, as `collect` starts: a filter driver
defined after `pin_config` lists them, or a `.git` swapped for a symlink or a `gitdir:` file
after it checks, goes unseen. So `collect` assumes nothing else can write to the checkout while
it runs, and a step that mounts a checkout into a container must stop the container before
`collect`, and keep anything else from writing to it until `collect` returns; and `make` and
`find` check the alternates file, so a checkout can't borrow objects from elsewhere unseen.
Step 7 mustn't mount a checkout's `.git` read-write without these.

A habitat-builder's copy is one of these checkouts, and its agent is still running when orbit
reads it: `propose_habitat` waits for the answer. So `read_changes`, which tells the files a
checkout changed since the commit it shares with the base, can't rely on checking the config
once. It asks the checkout's `.git` for one thing, its `HEAD`, after the check above, so a copy
that merged a moved base starts from there. Everything else goes through the mirror, caught up
first: git runs with `GIT_DIR` set to the mirror, `GIT_WORK_TREE` to the checkout, an index of
its own in a temporary directory, read from the shared commit, and the checkout's objects
borrowed for the commits its agent made. A filter driver or `core.fsmonitor` set in the
checkout after the check is never read, its `.git/info/exclude` hides no file, and
`--ignore-submodules=dirty` keeps git from running `git status` in a submodule, whose own `.git`
is the agent's too. A changed file that isn't a regular file of the checkout's own, or isn't
UTF-8 text, fails with `TreeFailed`. `read_files`, which reads a prover's proof, reads the same
way, but git lists only the paths it's asked for, with `GIT_LITERAL_PATHSPECS` so a name is
never a pattern, and leaves out of that list any name that is a directory in the checkout (found
off the event loop without following a symlink or making anything, so a symlink stays a file)
or isn't a path inside the repository, so git can't walk what's under it and the name comes back
unchanged; each file's size is found before it's opened, and nothing is read past its byte
cap in all: past it, it returns the size (`FilesTooLarge`) instead of the files. A name it can't
look at, or a changed file it can't read, fails with `CopyFileReadFailed`, a `TreeFailed` kept
apart from git failing to sync the mirror or list the changes, so a caller can tell the work's
file from Orbit's own failure.
`read_files_since(path, start, names, max_bytes)` reads and bounds the same way against a
`start` the mirror already holds, such as the `start` of a `read_files` just made, without
syncing the mirror or finding the merge base again; a `start` the mirror lacks fails with
`TreeFailed`. `WorkRecipes.read_work_recipe` reads a work's recipe so: its config with
`read_files`, which syncs the mirror once, then the recipe paths that config names since the
start that read found, so choosing a work's image, or checking whether its recipe moved, costs one
fetch.
`read_committed_file(path, commit, name, max_bytes)` reads one file as a commit the mirror
already holds has it, such as the shared commit `read_files` returns as `start`, without touching
the checkout: `git ls-tree -l` in the mirror, its path literal, gives the file's kind and size, a
name that isn't a regular file there (absent, a directory, a symlink, a path outside the
repository) reads as `None`, one past `max_bytes` as its size (`FilesTooLarge`), and only then is
its blob read.

The coder's checkout also distrusts the files orbit reads and writes under its `.git`:
`ignore` and the spec folder's seating, unseating and clearing (`ignore_in`, `drop_ignores_in`), with
`.git/info/exclude`, and `prepare`, with the setup record `.git/coder.synced`,
refuse with `TreeFailed` unless the file is a regular file or missing and every directory
above it up to `.git` is a real directory or missing, none a symlink, so a symlink can't have
orbit copy a host file's lines into the checkout or write into a directory outside it. The
check is made as the file is opened, not beforehand (`orbit.agent.external.confined_files`):
`.git` and `.git/info` are opened one inside the other without following symlinks, a missing
one made first, and the file is read, and written whole through a temporary file renamed
over it, relative to its directory's descriptor. So something still running in the checkout,
such as a coder's background job, that swaps a directory or the file for a symlink after the
check can't redirect the read or the write: once the directory is open, orbit keeps working in
it wherever its name now points.
