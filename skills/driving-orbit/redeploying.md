# Redeploying Orbit

For an Orbit run by its compose stack. Its `docs/serving/container.md` is the full account; follow
the host's own notes where they differ, such as the compose files it starts with.

1. **Get the owner's yes** for the push and for the restart.
2. **Check the work.** Run every check in `.orbit/config.toml` on the exact commit, in a clone of
   its own, while `drive idle` says nothing runs.
3. **Push that commit by its id**, once `git merge-base --is-ancestor origin/main <commit>` says
   it follows what's published. Orbit may have landed more since you checked.
4. **Update the checkout Orbit is deployed from** with `git pull --ff-only`. If this skill is
   linked from that checkout, copy its `scripts/` folder elsewhere first, and use the copy until
   the restart: the pull brings the new release's `drive`, and the old Orbit is still running.
5. **Back up** with `KEEP_BACKUPS=0 deploy/backup.sh <folder>`, which keeps every earlier backup.
   It stops the telemetry stores for a moment.
6. **Tag the running images** for a way back, then build the new ones.
7. **Run `drive idle` again**, from that copy, right before the restart. It counts a
   planner's turn too, where a look at the tasks alone misses one.
8. **Restart** with every compose file the stack was started with, then run
   `deploy/load-images.sh`.
9. **Confirm it**, with the new `drive`. The containers are healthy, the web app answers,
   `drive check` opens every session, and the session count is what it was.
10. **Wake what was waiting.** A restart in the middle of a goal may leave its planner unwoken:
    tell it with `drive send` what finished meanwhile, then use `drive run` if tasks are pending.

After a new release changes the database, going back needs the backup as well as the old images,
and loses what came since. Take that choice to the owner.
