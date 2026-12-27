---
type: plan
title: Backups share identical files requirements
status: done
date: 2026-12-27
---

# Backups share identical files requirements

The decisions for making `deploy/backup.sh` store an unchanged volume tar once, as a hard link to an earlier backup's copy. They come from the owner's approved design, `.orbit/uploads/2026-12-27-backups-share-identical-files.md`; this record stands without it.

## Goal

A new backup stops storing a second copy of a volume tar that hasn't changed since an earlier backup. Most of a backup is login volumes that rarely change, so this saves about half its size.

## Definition of done

- `deploy/backup.sh` stores a volume's tar as a hard link to an earlier backup's copy when the two are identical byte for byte, and in full otherwise.
- Every backup folder still looks complete, restores the same way, and can be removed without harming another.
- No existing backup's contents are ever changed.

## Behaviour

1. Which files: the volume tars only (over `orbit.db` too: it always differs and SQLite may open it; over `config.tar` too: it is tiny).
2. Compared with what: the same-named tar in the newest earlier backup folder that has one. An earlier folder is one directly in the backups folder, named by the script's time format, a directory and not a symlink, and named before the new backup. Only that newest one is compared; if it differs, the tar is stored in full and older folders are not searched (over searching every folder: more cost, and the owner chose the newest). `cmp` proves the two identical, so it doesn't matter whether that earlier backup finished.
3. How: write the new tar in full, compare it with `cmp`, then hard-link the earlier tar to a temporary name beside the new one and rename that over the new tar (over linking straight away: the full copy stays until the link has worked).
4. When: after the stopped stores are started again and before old backups are pruned (over sharing before the restart: comparing gigabytes must not lengthen the stop).
5. Output: one line for each tar shared, naming the tar and the earlier folder.

## Failure

6. A link that can't be made, such as across disks, or a rename that fails: keep the full copy, remove the temporary name, print one line saying so, and carry on (over failing the backup: the backup must not fail for this).
7. A `cmp` that can't read the earlier tar counts as a difference: the tar is stored in full.

## Data

8. Nothing in an existing backup folder is ever changed, linked to a new name inside that folder, or deleted by the sharing step. Linking adds a name in the new folder only.
9. A linked tar keeps its 0600 mode. Removing any backup folder, by hand or by pruning, leaves the others whole, since a hard-linked file lasts while any name for it does.
10. Restoring is unchanged: `podman volume import` and `deploy/import-state.sh` only read the files. Editing a linked tar in place would change it in every backup that shares it; the docs say to copy it first.

## Decided for you

11. An earlier tar that is a symlink or not a regular file is never linked to; the folder counts as not having the tar (over following it: a link could escape the backups folder).
12. The temporary name is `.<volume>.tar.sharing` in the new backup folder. Any leftover file with that name is removed before linking.
13. The listing of dated folders is one shell function, used both by pruning and by the search for an earlier tar (over two copies of the rule).
14. The stores are started explicitly once the exports finish, and the EXIT trap is cleared first, so a failed export still starts them through the trap as before.

## How it will be built

1. Share unchanged volume tars between backups: this record, `deploy/backup.sh`, its tests beside the existing ones in `tests/test_deploy_backup.py`, and "Backing up the stack" in `docs/serving/container.md`.

## Out of scope

- Linking, changing or deleting anything in existing backups, and changing how many backups are kept.
