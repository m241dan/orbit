import shlex
from typing import Literal

from orbit.wording import counted, noun

MergeStep = Literal["detached", "merged", "fast-forward", "rebase"]

CatchUpStep = Literal["stay", "fast-forward", "rebase"]


def merge_plan(has_base: bool, coder_in_base: bool, base_in_coder: bool) -> MergeStep:
    if not has_base:
        return "detached"
    if coder_in_base:
        return "merged"
    return "fast-forward" if base_in_coder else "rebase"


def catch_up_plan(ready: bool, base_in_coder: bool, coder_in_base: bool) -> CatchUpStep:
    if not ready or base_in_coder:
        return "stay"
    return "fast-forward" if coder_in_base else "rebase"


def unmerged_note(count: int, branch: str, base: str) -> str | None:
    if not count:
        return None
    return f"{counted(count, 'commit')} on {branch} not yet merged into {base}."


def stashed_note(count: int) -> str | None:
    if not count:
        return None
    return f"{counted(count, 'stash', 'stashes')} of unverified orbit work; see git stash list."


def word_unmerged_in_checkout(count: int, branch: str, base: str, path: str) -> str | None:
    if not count:
        return None
    return (
        f"{counted(count, 'commit')} on {branch} in the coder's checkout {path} "
        f"not yet merged into {base}."
    )


def word_not_own_file(tree: str, relative: str) -> str:
    return (
        f"The checkout {tree}'s {relative} isn't a file of its own: "
        "it, or a directory above it, is a symlink or isn't what it should be."
    )


def word_stashes_in_checkout(count: int, path: str) -> str | None:
    if not count:
        return None
    return (
        f"{counted(count, 'stash', 'stashes')} of unverified orbit work in the coder's checkout "
        f"{path}; see git -C {shlex.quote(path)} stash list."
    )


def word_conflict_set_aside(ref: str) -> str:
    return (
        "The work beneath this task's was refused, and this task's conflicts without it; both "
        f"are kept on {ref}."
    )


def stale_snapshots_note(count: int) -> str | None:
    if not count:
        return None
    return (
        f"{count} snapshot {noun(count, 'worktree')} left in .git/orbit by earlier runs; "
        "remove them with git worktree remove."
    )


def word_recheck_unmade(error: str, branch: str) -> str:
    return (
        "Orbit couldn't make its copy of the spec folder for the recheck after rebasing, "
        f"so the work didn't land; it is on {branch}: {error}"
    )


def word_recheck_unread(error: str, branch: str) -> str:
    return (
        "Orbit couldn't tell from git what the work changed for the recheck after rebasing, "
        f"so the work didn't land; it is on {branch}: {error}"
    )
