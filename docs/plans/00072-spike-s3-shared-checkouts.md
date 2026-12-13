---
type: plan
title: Spike S3, shared checkouts from a read-only mirror
status: in-progress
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

Not yet run.
