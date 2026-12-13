---
type: plan
title: Spike S3, shared checkouts from a read-only mirror
status: done
date: 2026-12-13
---

# Spike S3, shared checkouts from a read-only mirror

Spike S3 of the Habitat Builder design (`.orbit/uploads/2026-12-13-orbit-design-habitat-builder.md`; this record stands without it): whether run checkouts made with `git clone --shared` from a bare mirror work inside a container when the mirror is mounted read-only at the same path. Step 3 (mirrors and checkouts) follows its result. It changes no code.

## Why

- **Decision 23.** `orbit serve` keeps a bare mirror per repository under `<state>/mirrors/<workspace-id>.git`. Run checkouts are made from it, and the real `.git` is never mounted into a container.
- **Step 3.** `Checkouts.make` clones from the mirror with `--shared` into `<state>/checkouts/<run-id>` at a commit; `collect` commits there as Orbit and fetches the commit into the mirror.
- **Decision 19.** Coders get a writable checkout, reviewers a read-only one, check runs an overlay (`-v P:T:O`, writes discarded).

## Questions

1. **Writable.** With the checkout bind-mounted writable and the mirror read-only, both at their own paths, do `git status`, `git diff`, `git log`, `git show`, `git blame` and `git grep` work inside, run as a non-root user? Do `git add`, `git commit`, `git stash` and `git checkout -b`, which agents sometimes run, work, and where do new objects go?
2. **Read-only.** With the checkout mounted read-only (a reviewer), do the read commands work, and does `git status` fail or only skip refreshing the index?
3. **Overlay.** With the checkout as an overlay (`:O`, a check run), do the read commands and a write work, leaving the checkout on disk untouched?
4. **Mirror missing.** What fails, and with what message, when the mirror isn't mounted, so the checkout's alternates point nowhere? It tells step 3 what a wrong mount looks like.
5. **Collecting.** After the run, can Orbit's user, outside the container, commit the work in the checkout and `git fetch` it into the mirror, as `collect` will?
6. **Keeping the mirror safe.** What must the mirror never do while checkouts borrow its objects (`git gc --prune`, `git repack -a -d` without `-l`, a fetch that prunes refs whose objects a checkout needs), and what settings keep it safe (such as `gc.auto=0`, or a ref per live checkout)?

## Method

- Every test runs against the test Podman, `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, never plain `CONTAINER_HOST`, with `PODMAN_USERNS` unset and a `HOME` and `XDG_RUNTIME_DIR` the client owns (spike S1). The mirror and checkouts live under `$ORBIT_TEST_SCRATCH`, the same path in Orbit's container and in the test Podman. Everything started is labelled `orbit.test=spike-s3` and removed at the end; nothing is left running.
- The container image has git: `cgr.dev/chainguard/wolfi-base` with `apk add git`, the bootstrap image's base (decision 33), unless a ready image is simpler. The test repository has several commits, a branch and a file large enough to be packed.
- The container user is a non-root numeric uid. File ownership across user mappings is spike S4's question; this spike notes the mapping it used and any `safe.directory` it needed.
- Scripts used stay out of the repository; the commands that matter are quoted in the results.

## Fallback

`git clone --reference --dissociate` per run, copying the objects each checkout needs, with its cost in time and disk measured on Orbit's own repository.

## Results

Run by orbit's coder on 2026-12-13 against the test Podman.

### Result

Shared checkouts work everywhere step 3 needs them. **Writable:** with the checkout bound writable and the mirror read-only at their own paths, every read command and `git add`, `git commit`, `git stash` and `git checkout -b` work as a non-root container user; new objects go to the checkout's own `.git/objects`, and the mirror is never written. `git fetch origin` and `git gc` inside work too, and gc packs only the checkout's own objects. **Read-only:** the read commands work, and `git status` exits 0, only skipping the index refresh; writes fail with `Read-only file system` on `index.lock`. **Overlay:** reads and writes (commit, stash, branch, gc) all work inside, and the checkout on disk is byte-for-byte unchanged afterwards. **Mirror missing:** every git command prints `error: unable to normalize alternate object path: <mirror>/objects`; history commands then fail with exit 128 (`bad tree object`, `unable to read tree`, `cannot read commit object`), but `git status` and `git grep` still exit 0, so status isn't a probe. **Collecting:** outside the container, Orbit's user commits the work in the checkout and `git fetch`es the commit into the mirror under a ref, which copies only the new objects. **Mirror safety:** a borrowing checkout breaks (`fatal: bad object HEAD`) when the mirror drops the objects it borrows. That happens through `git gc --prune=now` or `git repack -a -d` after the commits stop being reachable, as when `fetch --prune` deletes a branch. Plain `git gc` keeps them under the default two-week expiry. A ref per live checkout keeps them, but only if it's outside the mirror's fetch refspec: a `--mirror` clone fetches `+refs/*:refs/*`, so `fetch --prune` deletes `refs/orbit/...` too. The `--reference --dissociate` fallback isn't needed; on Orbit's own repository it costs about 2.5 times the time and 55 MB more per checkout.

### Host

- Test Podman: server 5.6.2, rootful, storage `overlay` through fuse-overlayfs, reached from Orbit's container with `podman-remote` 5.8.6 client as `podman-remote --url "$ORBIT_TEST_CONTAINER_HOST"`, with `PODMAN_USERNS` and `CONTAINER_HOST` unset and `HOME` and `XDG_RUNTIME_DIR` in a temp directory. Every container was labelled `orbit.test=spike-s3`, and bind sources were under `$ORBIT_TEST_SCRATCH` (`/var/lib/orbit-test`, ext4), at the same path inside and out.
- Git 2.55.0 in Orbit's container (where the mirror, checkouts and collecting ran); git 2.56.1 in the container.
- Test image: `localhost/s3-git:1`, `cgr.dev/chainguard/wolfi-base` with `apk add --no-cache git`.
- User mapping: spike S4's recommendation, the container's uid 1000 mapped to the test Podman's root, which is Orbit's uid 1001. Like S4, it runs only with `--pid=host --network=host` on this host:

  ```sh
  --uidmap 0:1:1000 --uidmap 1000:0:1 --uidmap 1001:1001:64536 \
  --gidmap 0:1:1000 --gidmap 1000:0:1 --gidmap 1001:1001:64536 \
  --pid=host --network=host --user 1000:1000
  ```

  With it, no `safe.directory` was needed, and files the container wrote belong to Orbit. Two other runs were made for comparison: unmapped `--user 1000:1000` and unmapped root.
- Test repository: six commits on `main` (the last adding a 4 MB file), one on a `feature` branch, mirrored and repacked into one pack of 26 objects (3 MB). The mirror and checkout:

  ```sh
  git clone --mirror src mirror.git
  git -C mirror.git config gc.auto 0
  git -C mirror.git repack -a -d
  git clone --shared --no-checkout mirror.git co
  git -C co checkout --detach "$(git -C mirror.git rev-parse main)"
  # co/.git/objects/info/alternates: /var/lib/orbit-test/s3/mirror.git/objects
  ```

### 1. Writable

```sh
podman-remote --url "$ORBIT_TEST_CONTAINER_HOST" run --rm --label orbit.test=spike-s3 <map above> \
  -e HOME=/tmp -e GIT_AUTHOR_NAME=agent … \
  -v "$S/co:$S/co" -v "$S/mirror.git:$S/mirror.git:ro" localhost/s3-git:1 sh -c '…'
```

- `git status`, `git diff --stat HEAD~1`, `git log`, `git show`, `git blame` and `git grep` all exit 0 with the expected output. History reaches the mirror's objects through the alternates path, which resolves because the mirror is bound at the same path.
- `git add -A`, `git commit`, `git checkout -b agent-branch`, `git stash` and `git stash pop` all exit 0. The 8 new objects are loose in `co/.git/objects`, owned by Orbit (uid 1001, mode 755 directories). The mirror's `count-objects` is unchanged (26 in one pack, nothing loose). A write to the mirror fails: `touch: …/mirror.git/probe: Read-only file system`.
- `git fetch origin` (from the read-only mirror) and `git gc` exit 0. gc packs only the checkout's own objects (`in-pack: 8`, the alternate still listed), so it doesn't copy the mirror's.
- Branches of the mirror are remote-tracking refs in the checkout: `git log feature` fails (`unknown revision`), `git log origin/feature` works.
- **Unmapped `--user 1000:1000`:** git stops at once with `fatal: detected dubious ownership in repository at '/var/lib/orbit-test/s3/co'`, and the user can't create files in Orbit's 755 checkout (`Permission denied`). `-c safe.directory=<checkout>` lets git read. **Unmapped root** works like the mapping above.

### 2. Read-only

Same run, with `-v "$S/co:$S/co:ro"`, after `touch nums.txt` on the host so the index was stale.

- Every read command exits 0. `git status --porcelain=v2` exits 0 and lists only the real change (`a.txt`), not the touched file, without writing anything: `.git/index`'s mtime and every file's checksum are unchanged. So status skips refreshing the index quietly, with no warning.
- Writes fail cleanly: `can't create a.txt: Read-only file system`, and `git commit` / `git stash` fail with `fatal: Unable to create '…/co/.git/index.lock': Read-only file system`.

### 3. Overlay

Same run, with `-v "$S/co:$S/co:O"`.

- All the reads, then `git add`, `git commit`, `git stash`, `git stash pop`, `git fetch origin` and `git gc` exit 0. Inside, the files show as uid 1000 (the overlay's upper layer).
- Afterwards the checkout on disk is untouched: the checksum of every file under `co` (`.git` included) and the index's mtime are the same as before, and `git log -1` on the host is still the earlier commit.

### 4. Mirror missing

Without the mirror's `-v` (checkout read-only), and with the mirror bound at `/mirror.git` instead of its own path (checkout overlay). Both behave the same:

```text
error: unable to normalize alternate object path: /var/lib/orbit-test/s3/mirror.git/objects
```

- That line comes first from every git command. Then `git diff HEAD~1` fails `error: bad tree object HEAD~1`, `git show` and `git blame` fail `fatal: unable to read tree (6f99…)`, and `git log origin/feature` fails `fatal: cannot read commit object f48e…`, all exit 128. `git log` prints the commits whose objects are local, then exits 128.
- `git status` and `git grep` exit 0 (they need only the index and work tree), as does `git ls-tree -r HEAD` once the checkout's HEAD is a commit made in it, and `git commit` of a change in the overlay exits 0, writing a tree that names blobs the checkout doesn't have. A run with a wrong mount can look healthy at first.
- A reliable probe is `test -d "$(cat .git/objects/info/alternates)"` (exit 1 here) or `git fsck --connectivity-only` (`error: refs/heads/main: invalid sha1 pointer …`).

### 5. Collecting

On the host as Orbit's user, after the writable run left `a.txt` changed and `new.txt` committed by the agent:

```sh
git -C co add -A
git -C co -c user.name=Orbit -c user.email=o@o commit -m "collect run-1"
git -C mirror.git fetch co "$commit:refs/orbit/runs/run-1"
```

- Both exit 0. The agent's files belong to Orbit, so no sudo or `safe.directory` is needed. The mirror gains the 7 objects that weren't in it, loose beside its pack, and `git -C mirror.git log refs/orbit/runs/run-1` shows the Orbit commit over the agent's commit over `main`. `git fsck --connectivity-only` on the mirror passes, and `git status` in the checkout is clean.

### 6. Keeping the mirror safe

Each case copied the mirror, made a `--shared` checkout from the copy at `feature`'s commit, deleted `feature` in the source repository, then ran the steps below on the mirror. "Broken" means `git -C checkout log` fails with `fatal: bad object HEAD`.

```sh
git -C m fetch --prune origin                # deletes refs/heads/feature
git -C m gc --prune=now                      # checkout: fatal: bad object HEAD
```

- A plain `git fetch origin` in a `--mirror` clone doesn't prune (`feature` kept): pruning comes only from `--prune`, `fetch.prune` or `remote.origin.prune`.
- `fetch --prune` alone doesn't break anything; it makes the checkout's commit unreachable. What then breaks it is `git gc --prune=now` or `git repack -a -d` (which drops unreachable packed objects). `git gc` with the default expiry and `git repack -A -d` keep the objects, for now.
- `gc.pruneExpire=never` protects only against `git gc`. A later `git repack -a -d` still broke the checkout, and an explicit `--prune=now` overrides it.
- **A ref per live checkout** (`refs/orbit/checkouts/<run-id>` at its commit) kept the checkout working through `fetch --prune`, `gc --prune=now` and `repack -a -d`, *once the mirror's refspec was narrowed* to `+refs/heads/*:refs/heads/*` and `+refs/tags/*:refs/tags/*`. With the `--mirror` default, `+refs/*:refs/*` and `remote.origin.mirror=true`, `fetch --prune` deleted `refs/orbit/checkouts/...` along with `feature`, since the upstream has no such ref.
- `git repack -a -d` *inside a checkout*, without `-l`, copies every borrowed object into it (`in-pack` 0 → 26, the whole 3 MB), which is safe but makes the checkout as big as a full clone. `repack -a -d -l` and `git gc` (which passes `-l`) copy nothing. An agent running it costs disk, not safety.

### Fallback cost

Not needed, but measured for comparison on a mirror of Orbit's own repository (2 496 commits, 2 101 files, one 53.5 MiB pack), three runs each on the scratch disk (ext4, 6 cores), each a clone with `--no-checkout` then `checkout --detach`:

| Clone | Time | `.git` | `.git` and tree |
| --- | --- | --- | --- |
| `--shared` | 240–243 ms | 384 KiB | 40 668 KiB |
| `--reference --dissociate` | 599–622 ms | 55 724 KiB | 96 008 KiB |

### Tests run

| Test | Mounts | Outcome |
| --- | --- | --- |
| Reads (status, diff, log, show, blame, grep), mapped uid 1000 | checkout rw, mirror ro | all exit 0 |
| add, commit, checkout -b, stash, stash pop | checkout rw, mirror ro | all exit 0; 8 objects in the checkout, mirror unchanged |
| fetch origin, gc inside | checkout rw, mirror ro | exit 0; gc packs only the checkout's 8 objects |
| Write to the mirror | mirror ro | `Read-only file system` |
| Reads, unmapped `--user 1000:1000` | checkout rw, mirror ro | `fatal: detected dubious ownership`; can't create files |
| Reads, unmapped root | checkout rw, mirror ro | all exit 0 |
| Reads, stale index | checkout ro, mirror ro | all exit 0; index not refreshed, nothing written |
| commit, stash | checkout ro | `Unable to create '…/index.lock': Read-only file system` |
| Reads, writes, fetch, gc | checkout `:O`, mirror ro | all exit 0; checkout on disk unchanged |
| Reads | checkout ro, no mirror | `unable to normalize alternate object path`; history exit 128, status and grep exit 0 |
| Reads, commit | checkout `:O`, mirror at `/mirror.git` | same as no mirror; commit exits 0 |
| Collect: commit on host, fetch into the mirror | host | exit 0; 7 new objects in the mirror, fsck passes |
| Mirror: fetch without `--prune`, then `gc --prune=now` | host | checkout OK (branch kept) |
| Mirror: `fetch --prune` | host | checkout OK (commit unreachable) |
| Mirror: `fetch --prune`, `gc` | host | checkout OK |
| Mirror: `fetch --prune`, `gc --prune=now` | host | broken, `bad object HEAD` |
| Mirror: `fetch --prune`, `repack -a -d` | host | broken |
| Mirror: `fetch --prune`, `repack -A -d` | host | checkout OK |
| Mirror: `gc.pruneExpire=never`, `fetch --prune`, `gc`, then `repack -a -d` | host | OK after gc, broken after repack |
| Mirror: checkout ref, mirror refspec, `fetch --prune` | host | checkout ref deleted |
| Mirror: checkout ref, narrowed refspec, `fetch --prune`, `gc --prune=now`, `repack -a -d` | host | checkout OK, ref kept |
| Checkout: `repack -a -d` / `-a -d -l` / `gc` | host | copies all 26 objects / none / none |
| Clone time and disk, `--shared` vs `--reference --dissociate` | host | table above |

### Recommendation for step 3

- **Mirror.** Create it as a bare clone with `git clone --bare` (or `--mirror`, then narrow the refspec) so that its fetch refspecs are `+refs/heads/*:refs/heads/*` and `+refs/tags/*:refs/tags/*`, leaving `refs/orbit/*` Orbit's own. Set `gc.auto=0` so no fetch starts a gc on its own. Only Orbit's maintenance runs `gc` or `repack`, never `repack -a -d` without first checking that every live checkout has its ref.
- **A ref per live checkout.** `Checkouts.make` writes `refs/orbit/checkouts/<run-id>` at the checkout's commit before cloning, and Orbit deletes it only after the checkout directory is removed. Then `fetch --prune` and `gc --prune=now` are safe. `collect` fetches the run's commit into `refs/orbit/runs/<run-id>` (or moves the checkout's ref there), which keeps the collected commit's own objects reachable too.
- **Clone.** `git clone --shared --no-checkout <state>/mirrors/<id>.git <state>/checkouts/<run-id>`, then `git -C … checkout --detach <commit>` (or `-b` a run branch), as Orbit's user. The alternates file holds the mirror's absolute path, so the mirror must be mounted at that same path.
- **Mount.** Always the mirror read-only at its own path (`-v M:M:ro`), and the checkout at its own path: writable for coders (`-v C:C`), `:ro` for reviewers, `:O` for check runs. Map the container's user to the checkout's owner as spike S4 recommends, so git inside needs no `safe.directory` and `collect` needs no sudo. Otherwise set `safe.directory` to the checkout in the container's git config.
- **Check the mount.** Before handing a checkout to a run, or in the container's entry, check `test -d "$(cat .git/objects/info/alternates)"` (or `git fsck --connectivity-only`, slower). Don't use `git status` or `git ls-tree HEAD`, which passed here without the mirror once the checkout had its own commit. The signature of a wrong mount is `unable to normalize alternate object path`.
- **Fallback.** `--reference --dissociate` isn't needed; at about 2.5 times the time and 55 MB more per checkout on Orbit's own repository, keep it out.

### Not covered

- User-namespaced containers with their own pid and network namespaces, which don't start on this test Podman (spike S4); every mapped run used `--pid=host --network=host`. The unmapped runs, with their own namespaces, behaved the same for the read-only mirror.
- SELinux hosts (relabelling a shared read-only mirror, `:z`), and Podman with native overlay rather than fuse-overlayfs, where `:O` may behave differently.
- Concurrency: several runs reading the mirror while Orbit fetches into it or runs gc. Git's own locking should cover it, but that wasn't tested.
- A mirror's auto-gc firing on its own (`gc.auto`), which wasn't reproduced; the recommendation turns it off.
- Large repositories beyond Orbit's own, and `git worktree` as an alternative to clones.
